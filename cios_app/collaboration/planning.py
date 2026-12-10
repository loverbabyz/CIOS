"""Member-scoped natural language planning and local text analysis."""
import hashlib
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from cios import host_model, local_model
from cios.api import endpoint, fields, reply
from cios_app.collaboration.missions import assemble, brief, lookup
from cios.models import AgentStep, AuditEvent, JointDecision, Mission, MissionSeat, Resource
from cios_app.spaces.sharing import active_members, identifier


SALT = "cios.mission.plan.v1"
MAX_ATTEMPTS = 3
LEASE = timedelta(seconds=local_model.LIMIT + 30)


def roster(group, user, peers):
    members = active_members().filter(workspace_id=group)
    owner = members.filter(user=user).first()
    if not owner or owner.pk in peers or members.filter(pk__in=peers).count() != len(peers):
        return None
    return owner


@endpoint("plan.preview", ["POST"])
def preview(request, space_id):
    data = fields(request, ("goal", "participants"), string_lists=("participants",))
    if not data:
        return reply(request, "plan.preview", 400)
    goal = data["goal"].strip()
    peers = [identifier(p) for p in data["participants"]]
    if not goal or len(goal) > 160 or not 1 <= len(peers) <= 3 or None in peers or len(set(peers)) != len(peers):
        return reply(request, "plan.preview", 400)
    owner = roster(space_id, request.user, peers)
    if not owner:
        return reply(request, "plan.preview", 404)
    try:
        route = local_model.selected(request.user.pk)
        steps = route.infer("plan", {"goal": goal, "members": len(peers) + 1}, lambda: roster(space_id, request.user, peers) == owner)
    except local_model.ModelError as error:
        return reply(request, "plan.preview", error.status)
    with transaction.atomic():
        current = roster(space_id, request.user, peers)
        if current != owner:
            return reply(request, "plan.preview", 404)
        if not route.choice_active():
            return reply(request, "plan.preview", 409)
        plan = {"goal": goal, "group": str(space_id), "seats": [str(p) for p in [owner.pk, *peers]],
                "model": route.name, "digest": route.digest, "domain": settings.CIOS_TRUST_DOMAIN,
                "steps": steps, **({"modelGrant": route.consent} if route.consent else {})}
        return reply(request, "plan.preview", 200, {"steps": steps, "model": route.name,
                     "ticket": signing.dumps(plan, salt=SALT, compress=True)}, member_id=owner.pk)


@endpoint("plan.publish", ["POST"])
@transaction.atomic
def publish(request, space_id):
    data = fields(request, ("ticket", "requestId", "days"), optional=("acceptance",))
    if not data or not (key := identifier(data["requestId"])) or data["days"] not in {str(i) for i in range(1, 31)}:
        return reply(request, "plan.publish", 400)
    if "acceptance" in data and data["acceptance"] != "unanimous":
        return reply(request, "plan.publish", 400)
    try:
        plan = signing.loads(data["ticket"], salt=SALT, max_age=900)
    except signing.BadSignature:
        return reply(request, "plan.publish", 400)
    ids = [uuid.UUID(s) for s in plan["seats"]]
    owner = roster(space_id, request.user, ids[1:])
    if (not owner or owner.pk != ids[0] or plan["group"] != str(space_id)
            or plan["domain"] != settings.CIOS_TRUST_DOMAIN):
        return reply(request, "plan.publish", 404)
    if not local_model.Route(plan["model"], plan["digest"]).supported:
        return reply(request, "plan.publish", 409)
    terms = [plan, data["days"]]
    if "acceptance" in data:
        terms.append(data["acceptance"])
    digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
    if not Mission.objects.filter(creator=owner, request_key=key).exists():
        status = local_model.ticket_status(owner.user_id, local_model.Route(plan["model"], plan["digest"]), plan.get("modelGrant", ""))
        if status != 200:
            return reply(request, "plan.publish", status)
    now = timezone.now()
    mission, created = Mission.objects.get_or_create(creator=owner, request_key=key, defaults={
        "title": plan["goal"], "created_at": now, "expires_at": now + timedelta(days=int(data["days"])),
        "plan_digest": digest, "model_name": plan["model"], "model_digest": plan["digest"]})
    if created:
        if "acceptance" in data:
            JointDecision.objects.create(mission=mission)
        assign_steps(mission, ids, plan["steps"])
    elif mission.plan_digest != digest:
        return reply(request, "plan.publish", 409)
    return reply(request, "plan.publish", 201 if created else 200, brief(mission), item_id=mission.pk, member_id=owner.pk)


def assign_steps(mission, member_ids, steps):
    for member, step in zip(member_ids, steps, strict=True):
        seat = MissionSeat.objects.create(mission=mission, member_id=member)
        AgentStep.objects.create(seat=seat, **step)


def consent_vector(mission):
    # Read metadata only. A peer's source text never enters another member's prompt.
    members = active_members().filter(workspace_id=mission.creator.workspace_id)
    rows = list(AgentStep.objects.filter(seat__mission=mission).order_by("pk").values_list(
        "seat__member_id", "seat__member__user_id", "grant", "source__space__owner_id", "source__deleted_at", "provider_consent"))
    active = set(members.values_list("pk", flat=True))
    route = local_model.mission_route(mission)
    consent = route.digest if route.dsh else ""
    if not rows or any(m not in active or g is None or u != owner or deleted is not None or provider != consent
                       for m, u, g, owner, deleted, provider in rows):
        return None
    return tuple(row[2] for row in rows)


def live_vector(mission):
    if (not mission or mission.closed or mission.expires_at <= timezone.now()
            or not mission.plan_digest or not local_model.mission_route(mission).supported):
        return None
    return consent_vector(mission)


def enqueue_ready(mission):
    AgentStep.objects.filter(seat__mission=mission, background=True, phase="approved",
                             wake_at__isnull=True).update(wake_at=timezone.now())


def set_phase(step, phase):
    step.phase = phase
    step.save(update_fields=["phase", "grant", "provider_consent", "source", "output", "assessment", "background", "attempts", "wake_at",
                             "member_summary", "change_request"])
    seat = step.seat
    seat.revision += 1
    seat.save(update_fields=["revision", "state", "summary"])


@endpoint("plan.step", ["POST"])
def action(request, space_id, item_id, operation):
    event = "plan." + operation
    if operation == "authorize":
        # Older clients granted synchronous execution only. Background and review are separate scopes.
        data = fields(request, ("revision", "source"), optional=("review", "schedule", "providerConsent"))
        if data and (data.get("review", "yes") != "yes" or data.get("schedule", "background") != "background"):
            return reply(request, event, 400)
    elif operation == "share":
        data = fields(request, ("revision", "state"), optional=("summary",))
        if data and "summary" in data and not local_model.valid(data["summary"], 320):
            return reply(request, event, 400)
    else:
        data = fields(request, ("revision",))
    if not data:
        return reply(request, event, 400)
    with transaction.atomic():
        member, mission = lookup(request, space_id, item_id)
        if not mission or not mission.plan_digest:
            return reply(request, event, 404)
        step = AgentStep.objects.select_related("seat").get(seat__mission=mission, seat__member=member)
        if (mission.closed or mission.expires_at <= timezone.now() or str(step.seat.revision) != data["revision"]
                or not local_model.mission_route(mission).supported):
            return reply(request, event, 409)
        if operation == "authorize":
            if step.phase != "pending":
                return reply(request, event, 409)
            source = Resource.objects.filter(pk=identifier(data["source"]), space__owner=request.user, deleted_at=None).first()
            if not source:
                return reply(request, event, 404)
            route = local_model.mission_route(mission)
            consent = route.digest if route.dsh else ""
            if data.get("providerConsent", "") != consent:
                return reply(request, event, 403)
            step.provider_consent = consent
            step.source, step.grant = source, uuid.uuid4()
            step.background = data.get("schedule") == "background"
            step.assessment = {"requested": True} if data.get("review") == "yes" else None
            set_phase(step, "approved")
            version = assemble(mission, member, content=False)["reportVersion"] if consent_vector(mission) else None
            if version:
                enqueue_ready(mission)
            return reply(request, event, 200, {"ok": True, "startVersion": version}, member_id=member.pk, grant_id=step.grant)
        vector = consent_vector(mission)
        if not vector:
            return reply(request, event, 409)
        if operation == "resume":
            if not step.background or step.phase != "paused":
                return reply(request, event, 409)
            step.attempts, step.wake_at = 0, timezone.now()
            set_phase(step, "approved")
            return reply(request, event, 200, {"ok": True}, member_id=member.pk, grant_id=step.grant)
        if operation == "share":
            if step.phase not in ("done", "changes") or data["state"] not in ("ready", "blocked"):
                return reply(request, event, 409)
            summary = data.get("summary", step.output).strip()
            if step.phase == "changes" and ("summary" not in data or summary == (step.member_summary or step.output)):
                return reply(request, event, 409)
            step.seat.state, step.seat.summary = data["state"], summary
            step.member_summary = summary if summary != step.output else ""
            step.change_request = ""
            set_phase(step, "shared")
            return reply(request, event, 200, {"ok": True}, member_id=member.pk, grant_id=step.grant,
                         activity_revision=step.seat.revision)
        target, revision = member.pk, step.seat.revision
    status = run_one(request, space_id, item_id, target, vector, revision)
    return reply(request, event, status, {"ok": True} if status == 200 else None, member_id=target)


@endpoint("plan.request-changes", ["POST"])
@transaction.atomic
def request_changes(request, space_id, item_id):
    event = "plan.request-changes"
    member, mission = lookup(request, space_id, item_id)
    if not mission or not mission.plan_digest:
        return reply(request, event, 404)
    if member.pk != mission.creator_id:
        return reply(request, event, 403)
    data = fields(request, ("reportVersion", "member", "reason"))
    if not data or not (target := identifier(data["member"])) or not local_model.valid(data["reason"], 320):
        return reply(request, event, 400)
    step = AgentStep.objects.select_related("seat").filter(seat__mission=mission, seat__member_id=target).first()
    if not step:
        return reply(request, event, 404)
    if not live_vector(mission) or step.phase != "shared":
        return reply(request, event, 409)
    report = assemble(mission, member, content=False)
    if report["receipt"] or report["reportVersion"] != data["reportVersion"]:
        return reply(request, event, 409)
    step.seat.state, step.seat.summary = "pending", ""
    step.change_request = data["reason"].strip()
    set_phase(step, "changes")
    JointDecision.clear_for([mission.pk])
    return reply(request, event, 200, {"ok": True}, member_id=target, grant_id=step.grant,
                 report_version=data["reportVersion"], activity_revision=step.seat.revision)


def execution_mission(request, space_id, item_id):
    if request is not None:
        return lookup(request, space_id, item_id)[1]
    return Mission.objects.filter(pk=item_id, creator__in=active_members().filter(workspace_id=space_id)).first()


def step_event(request, event, status, step, space_id, *, grant=None, revision=None):
    AuditEvent.objects.create(actor=request.user if request else None, method="POST" if request else "SYSTEM",
                              action=event, status=status, item_ref=step.seat.mission_id,
                              member_ref=step.seat.member_id, grant_ref=grant or step.grant, space_ref=space_id,
                              activity_revision=revision or step.seat.revision)


def claim_status(request, space_id, item_id, step, grant, revision, vector):
    step.refresh_from_db()
    if step.grant != grant or step.phase != "running" or step.seat.revision != revision:
        return 409
    mission = execution_mission(request, space_id, item_id)
    if not mission:
        return 404
    if live_vector(mission) != vector or (step.wake_at and step.wake_at <= timezone.now()):
        return 409
    return 200


def retry_step(step):
    if step.attempts >= MAX_ATTEMPTS:
        step.wake_at = None
        set_phase(step, "paused")
    else:
        step.wake_at = timezone.now() + timedelta(seconds=5 * step.attempts)
        set_phase(step, "approved")


def run_one(request, space_id, item_id, target, vector, revision=None):
    with transaction.atomic():
        mission = execution_mission(request, space_id, item_id)
        if not mission:
            return 404
        if not vector or live_vector(mission) != vector:
            return 409
        step = AgentStep.objects.select_related("seat").get(seat__mission=mission, seat__member_id=target)
        if revision is not None and step.seat.revision != revision:
            return 409
        if step.phase != "approved":
            return 200 if revision is None and step.phase in ("done", "shared") else 409
        if step.background != (request is None):
            return 409
        route = local_model.mission_route(mission)
        if route.dsh and not host_model.attached.is_set():
            return 503
        if step.background:
            if step.wake_at is None or step.wake_at > timezone.now() or step.attempts >= MAX_ATTEMPTS:
                return 409
            step.attempts += 1
            step.wake_at = timezone.now() + LEASE
        grant, review = step.grant, step.assessment is not None
        payload = {"task": step.task, "criterion": step.criterion, "source": step.source.text}
        set_phase(step, "running")
        claim_revision = step.seat.revision
        step_event(request, "plan.start", 200, step, space_id)
    assessment = None
    try:
        def authorized():
            with transaction.atomic():
                return claim_status(request, space_id, item_id, step, grant, claim_revision, vector) == 200
        output = route.infer("execute", payload, authorized)
        status = 200
        if review:
            with transaction.atomic():
                status = claim_status(request, space_id, item_id, step, grant, claim_revision, vector)
                if status == 200:
                    if step.background:
                        step.wake_at = timezone.now() + LEASE
                        step.save(update_fields=["wake_at"])
                    step_event(request, "plan.review", 200, step, space_id)
            if status == 200:
                assessment = route.infer("review", {**payload, "answer": output}, authorized)
    except local_model.ModelError as error:
        output, status = "", error.status
    with transaction.atomic():
        current_status = claim_status(request, space_id, item_id, step, grant, claim_revision, vector)
        if step.grant != grant or step.phase != "running" or step.seat.revision != claim_revision:
            step_event(request, "plan.discard", 409, step, space_id, grant=grant, revision=claim_revision)
            return 409
        if current_status != 200:
            status = current_status
        step.output = output if status == 200 else ""
        if status == 200:
            step.assessment, step.wake_at = assessment, None
            set_phase(step, "done")
        elif step.background:
            retry_step(step)
        else:
            set_phase(step, "approved")
        step_event(request, "plan.finish", status, step, space_id, revision=claim_revision)
        return status


@endpoint("plan.dispatch", ["POST"])
def dispatch(request, space_id, item_id):
    data = fields(request, ("reportVersion",))
    if not data:
        return reply(request, "plan.dispatch", 400)
    with transaction.atomic():
        member, mission = lookup(request, space_id, item_id)
        if not mission or not mission.plan_digest:
            return reply(request, "plan.dispatch", 404)
        report = assemble(mission, member, content=False)
        vector = consent_vector(mission)
        if not vector or report.get("reportVersion") != data["reportVersion"]:
            return reply(request, "plan.dispatch", 409)
        targets = list(AgentStep.objects.filter(seat__mission=mission, phase="approved", background=False).order_by("pk")
                       .values_list("seat__member_id", flat=True))
    for target in targets:
        status = run_one(request, space_id, item_id, target, vector)
        if status != 200:
            return reply(request, "plan.dispatch", status)
    return reply(request, "plan.dispatch", 200, {"ok": True}, member_id=member.pk)
