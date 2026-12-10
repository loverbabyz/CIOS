"""Model-proposed parallel work, published and reviewed by the original organizer."""
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from cios_app.decisions import coverage
from cios import local_model
from cios.api import endpoint, fields, reply
from cios_app.decisions.decision_tasks import current, execution_info
from cios.models import DecisionTask


SALT = "cios.decision.split.checked.v2"


def organizer_scope(request, space_id, item_id, version):
    member, mission, receipt = current(request, space_id, item_id)
    if not mission:
        return None, 404
    if mission.creator_id != member.pk:
        return None, 403
    if not receipt or receipt["version"] != version:
        return None, 409
    return mission, None


def binding(mission, version):
    route = local_model.mission_route(mission)
    return {"decision": str(mission.pk), "version": version, "organizer": str(mission.creator_id),
            "domain": settings.CIOS_TRUST_DOMAIN, "model": route.name, "digest": route.digest}


def read_ticket(data, mission):
    try:
        plan = signing.loads(data["ticket"], salt=SALT, max_age=900)
    except signing.BadSignature:
        return None, 400
    if any(plan.get(k) != v for k, v in binding(mission, data["version"]).items()):
        return None, 409
    return plan, None


def draft_scope(request, space_id, item_id, version):
    mission, error = organizer_scope(request, space_id, item_id, version)
    if not error and mission.joint_decision.action_tasks.exists():
        return None, 409
    return mission, error


@endpoint("split.preview", ["POST"])
def preview(request, space_id, item_id):
    return checked_draft(request, space_id, item_id, edit=False)


@endpoint("split.recheck", ["POST"])
def recheck(request, space_id, item_id):
    return checked_draft(request, space_id, item_id, edit=True)


def checked_draft(request, space_id, item_id, edit):
    event = "split.recheck" if edit else "split.preview"
    previous = {}
    if edit:
        data = fields(request, ("version", "ticket", "tasks", "criteria"), string_lists=("tasks", "criteria"), optional=("providerConsent",))
        if not data or not 2 <= len(data["tasks"]) == len(data["criteria"]) <= 4:
            return reply(request, event, 400)
        steps = [{"task": t.strip(), "criterion": c.strip()} for t, c in zip(data["tasks"], data["criteria"])]
        if (not all(local_model.valid(v, 240) for s in steps for v in s.values()) or
                len({s["task"].casefold() for s in steps}) != len(steps)):
            return reply(request, event, 400)
        count = len(steps)
    else:
        data = fields(request, ("version", "count"), optional=("ticket", "providerConsent"))
        if not data or data["count"] not in ("2", "3", "4"):
            return reply(request, event, 400)
        count = int(data["count"])
    with transaction.atomic():
        mission, error = draft_scope(request, space_id, item_id, data["version"])
        if error:
            return reply(request, event, error)
        if "ticket" in data:
            previous, error = read_ticket(data, mission)
            if error:
                return reply(request, event, error)
        if count > mission.seats.count():
            return reply(request, event, 400)
        route = local_model.mission_route(mission)
        if route.dsh and data.get("providerConsent") != route.digest:
            return reply(request, event, 403)
        proposal = mission.joint_decision.proposal
    def authorized():
        with transaction.atomic():
            _, error = draft_scope(request, space_id, item_id, data["version"])
            return not error
    try:
        if not edit:
            prompt = {"proposal": proposal, "members": count}
            if previous.get("missing"):
                prompt["上次漏项"] = previous["missing"]
            steps = route.infer("split", prompt, authorized)
            with transaction.atomic():
                _, error = draft_scope(request, space_id, item_id, data["version"])
                if error:
                    return reply(request, event, error)
        checks = coverage.audit(proposal, steps, route, authorized)
    except local_model.ModelError as exc:
        return reply(request, event, exc.status)
    with transaction.atomic():
        mission, error = draft_scope(request, space_id, item_id, data["version"])
        if error:
            return reply(request, event, error)
        missing = [c["source"] for c in checks if not c["target"]]
        complete = bool(checks) and not missing
        ticket = signing.dumps({**binding(mission, data["version"]), "steps": steps,
                                "missing": missing, "complete": complete, "edited": edit}, salt=SALT, compress=True)
        return reply(request, event, 200, {"steps": steps, "ticket": ticket, "model": route.name,
                     "checks": checks, "complete": complete, "edited": edit},
                     member_id=mission.creator_id, report_version=data["version"])


@endpoint("split.publish", ["POST"])
@transaction.atomic
def publish(request, space_id, item_id):
    data = fields(request, ("version", "ticket"))
    if not data:
        return reply(request, "split.publish", 400)
    mission, error = organizer_scope(request, space_id, item_id, data["version"])
    if error:
        return reply(request, "split.publish", error)
    plan, error = read_ticket(data, mission)
    if error or plan.get("complete") is not True:
        return reply(request, "split.publish", error or 409)
    decision = mission.joint_decision
    terms = [(i, s["task"], s["criterion"]) for i, s in enumerate(plan["steps"], 1)]
    existing = list(decision.action_tasks.order_by("position").values_list("position", "title", "criterion"))
    if existing and existing != terms:
        return reply(request, "split.publish", 409)
    if not existing:
        DecisionTask.objects.bulk_create([DecisionTask(decision=decision, version=data["version"], position=i,
            title=title, criterion=criterion) for i, title, criterion in terms])
        decision.split_model = plan["model"] + (" · 发起人补正" if plan["edited"] else "")
        decision.save(update_fields=["split_model"])
    return reply(request, "split.publish", 200 if existing else 201, {"count": len(terms), "version": data["version"]},
                 member_id=mission.creator_id, report_version=data["version"])


@endpoint("split.review", ["POST"])
@transaction.atomic
def review(request, space_id, item_id):
    data = fields(request, ("version", "snapshot", "summary"))
    if not data or not 0 < len(data["summary"].strip()) <= 800:
        return reply(request, "split.review", 400)
    mission, error = organizer_scope(request, space_id, item_id, data["version"])
    if error:
        return reply(request, "split.review", error)
    decision = mission.joint_decision
    batch = execution_info(decision, data["version"], mission.creator, False).get("parallel")
    if not batch or batch["state"] == "open" or data["snapshot"] != batch["snapshot"]:
        return reply(request, "split.review", 409)
    summary = data["summary"].strip()
    if batch["state"] == "accepted" and decision.summary != summary:
        return reply(request, "split.review", 409)
    if batch["state"] == "ready":
        decision.summary, decision.summary_version, decision.summarized_at = summary, batch["snapshot"], timezone.now()
        decision.save(update_fields=["summary", "summary_version", "summarized_at"])
    return reply(request, "split.review", 200, {"version": batch["snapshot"], "acceptedAt": decision.summarized_at},
                 member_id=mission.creator_id, report_version=batch["snapshot"])
