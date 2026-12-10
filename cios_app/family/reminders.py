"""User-approved, budgeted delivery of private task reminders to the same owner's inbox."""
from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios.models import AuditEvent, PersonalTask, ReminderNotice, Space, TaskReminder
from cios_app.spaces.sharing import identifier


def state_at(plan, now):
    if plan.state in {"revoked", "exhausted"}:
        return plan.state
    if plan.task.done:
        return "task_done"
    if now >= plan.expires_at:
        return "expired"
    return plan.state


def info(plan):
    state = state_at(plan, timezone.now())
    return {"id": plan.pk, "task": plan.task_id, "title": plan.task.title, "action": "private_inbox_notice",
            "space": plan.space_id, "firstAt": plan.first_at.isoformat(), "expiresAt": plan.expires_at.isoformat(),
            "intervalMinutes": plan.interval_minutes, "maxRuns": plan.max_runs, "used": plan.used,
            "nextDue": plan.next_due.isoformat() if state == "active" and plan.next_due < plan.expires_at else None,
            "state": state, "revision": str(plan.revision)}


def own_plans(user, space_id):
    return TaskReminder.objects.select_related("task").filter(space_id=space_id, space__owner=user,
                                                              task__space_id=space_id)


def timestamp(value):
    when = datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("Expected a UTC offset")
    return when.astimezone(dt_timezone.utc)


@endpoint("reminder.draft", ["POST"])
@transaction.atomic
def draft(request, space_id, item_id):
    task = PersonalTask.objects.filter(pk=item_id, space_id=space_id, space__owner=request.user).first()
    if task is None:
        return reply(request, "reminder.draft", 404)
    data = fields(request, ("firstAt", "expiresAt", "intervalMinutes", "maxRuns", "requestId"))
    if not data or not (key := identifier(data["requestId"])):
        return reply(request, "reminder.draft", 400)
    try:
        first, end = timestamp(data["firstAt"]), timestamp(data["expiresAt"])
        minutes, budget = int(data["intervalMinutes"]), int(data["maxRuns"])
    except (ValueError, OverflowError):
        return reply(request, "reminder.draft", 400)
    if not (first < end and 1 <= minutes <= 43200 and 1 <= budget <= 100):
        return reply(request, "reminder.draft", 400)
    plan = TaskReminder.objects.filter(space_id=space_id, request_key=key).first()
    if plan:
        if (plan.task_id, plan.first_at, plan.expires_at, plan.interval_minutes, plan.max_runs) != (
                task.pk, first, end, minutes, budget):
            return reply(request, "reminder.draft", 409)
        return reply(request, "reminder.draft", 200, info(plan), reminder_id=plan.pk)
    if task.done or end <= timezone.now():
        return reply(request, "reminder.draft", 409)
    plan = TaskReminder.objects.create(task=task, space_id=space_id, request_key=key, first_at=first, expires_at=end,
                                       interval_minutes=minutes, max_runs=budget, next_due=first)
    return reply(request, "reminder.draft", 201, info(plan), reminder_id=plan.pk)


@endpoint("reminder.list", ["GET"])
@transaction.atomic
def collection(request, space_id):
    if not Space.objects.filter(pk=space_id, owner=request.user).exists():
        return reply(request, "reminder.list", 404)
    rows = own_plans(request.user, space_id).order_by("pk")
    return reply(request, "reminder.list", 200, {"reminders": [info(plan) for plan in rows]})


@endpoint("reminder.read", ["GET"])
@transaction.atomic
def detail(request, space_id, reminder_id):
    plan = own_plans(request.user, space_id).filter(pk=reminder_id).first()
    if plan is None:
        return reply(request, "reminder.read", 404)
    return reply(request, "reminder.read", 200, info(plan), item_id=plan.task_id)


def next_slot(plan, now):
    # After a late delivery or a resume, allow a full interval before another notice.
    if now < plan.first_at:
        return plan.first_at
    interval = timedelta(minutes=plan.interval_minutes)
    return plan.expires_at if plan.expires_at - now <= interval else now + interval


@endpoint("reminder.change", ["POST"])
@transaction.atomic
def change(request, space_id, reminder_id, action):
    event = "reminder." + action
    plan = own_plans(request.user, space_id).filter(pk=reminder_id).first()
    if plan is None:
        return reply(request, event, 404)
    data = fields(request, () if action == "revoke" else ("revision",))
    if data is None:
        return reply(request, event, 400, item_id=plan.task_id)
    now = timezone.now()
    if action == "revoke":
        if plan.state == "revoked":
            return reply(request, event, 200, info(plan), item_id=plan.task_id)
        plan.state = "revoked"
    else:
        expected, target = {"confirm": ("draft", "active"), "pause": ("active", "paused"),
                            "resume": ("paused", "active")}[action]
        if str(plan.revision) != data["revision"] or state_at(plan, now) != expected:
            return reply(request, event, 409, item_id=plan.task_id)
        plan.state = target
        if action == "resume":
            plan.next_due = next_slot(plan, now)
        elif action == "confirm" and plan.next_due <= now:
            # A late confirmation permits one immediate delivery, never a pre-consent receipt.
            plan.next_due = now
    plan.revision += 1
    plan.save(update_fields=["state", "revision", "next_due"])
    return reply(request, event, 200, info(plan), item_id=plan.task_id)


@endpoint("reminder.inbox", ["GET"])
@transaction.atomic
def inbox(request, space_id):
    if not Space.objects.filter(pk=space_id, owner=request.user).exists():
        return reply(request, "reminder.inbox", 404)
    rows = ReminderNotice.objects.filter(reminder__in=own_plans(request.user, space_id)).select_related(
        "reminder__task").order_by("-issued_at", "pk")
    return reply(request, "reminder.inbox", 200, {"notices": [
        {"id": n.pk, "reminder": n.reminder_id, "task": n.reminder.task_id, "title": n.reminder.task.title,
         "scheduledFor": n.scheduled_for.isoformat(), "issuedAt": n.issued_at.isoformat()} for n in rows]})


def due(now):
    return TaskReminder.objects.filter(state="active", task__done=False, task__space_id=F("space_id"),
                                       space__owner__is_active=True,
                                       first_at__lte=now, next_due__lte=now, expires_at__gt=now,
                                       used__lt=F("max_runs"))


@transaction.atomic
def deliver(reminder_id):
    now = timezone.now()
    plan = due(now).filter(pk=reminder_id).first()
    if plan is None:
        return False
    notice = ReminderNotice.objects.create(reminder=plan, scheduled_for=plan.next_due, issued_at=now)
    plan.used += 1
    plan.next_due = next_slot(plan, now)
    if plan.used == plan.max_runs:
        plan.state = "exhausted"
    plan.save(update_fields=["used", "next_due", "state"])
    AuditEvent.objects.create(id=notice.pk, action="reminder.deliver", method="SYSTEM", status=201,
                              space_ref=plan.space_id, item_ref=plan.task_id, reminder_ref=plan.pk)
    return True


def deliver_due():
    ids = list(due(timezone.now()).order_by("next_due", "pk").values_list("pk", flat=True)[:100])
    return sum(deliver(pk) for pk in ids)
