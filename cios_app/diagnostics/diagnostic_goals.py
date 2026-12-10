"""Route an enterprise goal to a pinned offline capability, subject to its analyst's consent."""
import json
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from cios_app.diagnostics import diagnostic_agents
from cios import dkra, local_model
from cios.api import endpoint, fields, reply
from cios_app.agent_manager.agent_plugins import builtin_enabled
from cios.execution import invoke_data, run_data
from cios_app.collaboration.missions import assemble, brief, eligible_runs, lookup, proof_for
from cios.models import AuditEvent, ComponentVersion, Mission, MissionSeat, Space
from cios_app.collaboration.planning import roster
from cios_app.spaces.sharing import active_members, identifier


SALT = "cios.enterprise.diagnostic-goal.v1"
SCOPE = "analyze-and-share-findings-v1"


def supported_goal(goal):
    # The small model can suggest this tool for unrelated work. Require both parts of its contract.
    domain = r"蓝牙|数[字位]钥匙|手机(?:车)?钥匙|车钥匙|(?:digital|phone|car)[ -]?key|bluetooth|(?<![a-z])ble(?![a-z])|无感解锁"
    analysis = r"日志|记录|事件|会话|超时|断开|断连|失败|故障|连不上|诊断|排查|异常|log|event|session|timeout|disconnect|fail"
    outside = r"(?:立即|远程|直接|实际)(?:解锁|开锁|开门|打开车门|控制)|(?:实时|在线)(?:采集|扫描)|广告|文案"
    return bool(re.search(domain, goal, re.I) and re.search(analysis, goal, re.I) and not re.search(outside, goal, re.I))


def available():
    profile = json.loads(dkra.MANIFESTS["0.5.0"].read_text(encoding="utf-8"))
    component = ComponentVersion.objects.filter(name=profile["metadata"]["id"], version="0.5.0",
        digest=profile["spec"]["packageSha256"]).first()
    return component if component and dkra.reviewed_manifest(component.manifest) else None


@endpoint("diagnosis.preview", ["POST"])
def preview(request, space_id):
    event = "diagnosis.preview"
    if not settings.ENTERPRISE:
        return reply(request, event, 404)
    data = fields(request, ("goal", "analyst"))
    if not data or not local_model.valid(data["goal"], 160) or not (peer := identifier(data["analyst"])):
        return reply(request, event, 400)
    owner = roster(space_id, request.user, [peer])
    if not owner:
        return reply(request, event, 404)
    if not builtin_enabled(space_id, "digital-key-diagnosis"):
        return reply(request, event, 409)
    goal = data["goal"].strip()
    try:
        route = local_model.selected(request.user.pk)
        capability = route.infer("diagnostic-route", {"goal": goal}, lambda: roster(space_id, request.user, [peer]) == owner)
    except local_model.ModelError as error:
        return reply(request, event, error.status)
    with transaction.atomic():
        if roster(space_id, request.user, [peer]) != owner:
            return reply(request, event, 404)
        if not route.choice_active():
            return reply(request, event, 409)
        if capability != "analyze-events" or not supported_goal(goal):
            return reply(request, event, 200, {"match": False, "reason": "unsupported"})
        component = available()
        if not component:
            return reply(request, event, 200, {"match": False, "reason": "unavailable"})
        plan = {"goal": goal, "group": str(space_id), "owner": str(owner.pk), "analyst": str(peer),
                **({"modelGrant": route.consent} if route.consent else {}),
                "component": str(component.pk), "sha256": component.digest, "model": route.name, "modelDigest": route.digest}
        return reply(request, event, 200, {"match": True, "model": route.name, "version": component.version,
                     "capability": capability, "sha256": component.digest, "ticket": signing.dumps(plan, salt=SALT)})


@endpoint("diagnosis.publish", ["POST"])
@transaction.atomic
def publish(request, space_id):
    event = "diagnosis.publish"
    if not settings.ENTERPRISE:
        return reply(request, event, 404)
    data = fields(request, ("ticket", "requestId"))
    if not data or not (key := identifier(data["requestId"])):
        return reply(request, event, 400)
    try:
        plan = signing.loads(data["ticket"], salt=SALT, max_age=900)
    except signing.BadSignature:
        return reply(request, event, 400)
    peer = uuid.UUID(plan["analyst"])
    owner = roster(space_id, request.user, [peer])
    if not owner or str(owner.pk) != plan["owner"] or str(space_id) != plan["group"]:
        return reply(request, event, 404)
    component = available()
    route = local_model.Route(plan.get("model", local_model.MODEL), plan["modelDigest"])
    if (not component or str(component.pk) != plan["component"] or component.digest != plan["sha256"]
            or not route.supported):
        return reply(request, event, 409)
    if not Mission.objects.filter(creator=owner, request_key=key).exists():
        if not builtin_enabled(space_id, "digital-key-diagnosis"):
            return reply(request, event, 409)
        status = local_model.ticket_status(owner.user_id, route, plan.get("modelGrant", ""))
        if status != 200:
            return reply(request, event, status)
    now = timezone.now()
    mission, created = Mission.objects.get_or_create(creator=owner, request_key=key, defaults={
        "title": plan["goal"], "created_at": now, "expires_at": now + timedelta(days=7),
        "diagnostic_component": component, "model_name": route.name, "model_digest": route.digest})
    if created:
        MissionSeat.objects.create(mission=mission, member=owner, state="ready", summary="已确认诊断目标，负责复核。")
        MissionSeat.objects.create(mission=mission, member_id=peer)
    elif (mission.diagnostic_component_id != component.pk or local_model.mission_route(mission) != route or mission.title != plan["goal"] or hasattr(mission, "retest") or hasattr(mission, "agent_flow")
          or not mission.seats.filter(member_id=peer).exists()):
        return reply(request, event, 409)
    return reply(request, event, 201 if created else 200, brief(mission), member_id=owner.pk, item_id=mission.pk)


def findings(run):
    raw = json.loads(run.artifact.text)
    rules = [r["id"] + "（" + r["level"] + "）" for r in raw["candidateRules"]
             if re.fullmatch(r"DKRA-[A-Z0-9-]{1,32}", r["id"]) and re.fullmatch(r"L[0-9]", r["level"])]
    return "离线诊断候选规则：" + ("、".join(rules) if rules else "未匹配") + "。"


@endpoint("diagnosis.recheck", ["POST"])
@transaction.atomic
def request_recheck(request, space_id, item_id):
    event = "diagnosis.recheck"
    if not settings.ENTERPRISE:
        return reply(request, event, 404)
    member, mission = lookup(request, space_id, item_id)
    if not mission or not mission.diagnostic_component_id:
        return reply(request, event, 404)
    if member.pk != mission.creator_id:
        return reply(request, event, 403)
    data = fields(request, ("reportVersion", "reason"))
    if not data or not local_model.valid(data["reason"], 320):
        return reply(request, event, 400)
    report = assemble(mission, member, content=False)
    if (report.get("outcome") != "complete" or report["receipt"]
            or report["reportVersion"] != data["reportVersion"]):
        return reply(request, event, 409)
    analyst = mission.seats.exclude(member=member).get()
    previous = analyst.run_id
    analyst.state, analyst.summary = "blocked", data["reason"].strip()
    analyst.run, analyst.proof = None, None
    analyst.revision += 1
    analyst.save(update_fields=["state", "summary", "run", "proof", "revision"])
    return reply(request, event, 200, {"ok": True}, member_id=member.pk, run_id=previous,
                 activity_revision=analyst.revision, report_version=data["reportVersion"])


@endpoint("diagnosis.authorize", ["POST"])
def authorize(request, space_id, item_id):
    event = "diagnosis.authorize"
    if not settings.ENTERPRISE:
        return reply(request, event, 404)
    data = fields(request, ("revision", "input", "consent"))
    if (not data or not re.fullmatch(r"[1-9][0-9]{0,9}", data["revision"])
            or (data["input"] not in dkra.SAMPLE_NAMES and not identifier(data["input"]))):
        return reply(request, event, 400)
    with transaction.atomic():
        member, mission = lookup(request, space_id, item_id)
        if not mission or not mission.diagnostic_component_id:
            return reply(request, event, 404)
        flow = getattr(mission, "agent_flow", None)
        if data["consent"] != (diagnostic_agents.CONSENT if flow else SCOPE):
            return reply(request, event, 400)
        if member.pk == mission.creator_id:
            return reply(request, event, 403)
        revision = int(data["revision"])
        seat = mission.seats.get(member=member)
        if mission.closed or mission.expires_at <= timezone.now():
            return reply(request, event, 409)
        # One operation per seat revision, including competing attempts to choose different logs.
        key = uuid.UUID(bytes=salted_hmac(SALT, f"{item_id}/{seat.pk}/{revision}", algorithm="sha256").digest()[:16])
        sample = dkra.SAMPLE_NAMES.get(data["input"])
        if seat.state == "ready" and seat.run_id and seat.revision == revision + 1:
            run = seat.run
            if flow and not eligible_runs().filter(pk=run.pk, space__owner=request.user,
                    permit__component_id=mission.diagnostic_component_id, permit__revoked_at=None).exists():
                return reply(request, event, 409)
            if run.request_key == key and (str(run.source_id) == data["input"] or
                    (sample and run.source.text == dkra.sample_text(sample))):
                return reply(request, event, 200, run_data(run), run_id=run.pk)
        if seat.revision != revision or seat.state not in ("pending", "blocked"):
            return reply(request, event, 409)
        private_space = Space.objects.get(owner=request.user)

    def scope():
        members = active_members().filter(workspace_id=space_id)
        return MissionSeat.objects.filter(pk=seat.pk, state=seat.state, revision=revision, member__in=members,
            mission__creator__in=members, mission__closed=False, mission__expires_at__gt=timezone.now()).exists()

    def finish(run):
        if run.status == "succeeded":
            seat.run, seat.state, seat.proof, seat.summary = run, "ready", proof_for(run), findings(run)
        elif flow and run.error == "EVIDENCE_MISMATCH":
            seat.run, seat.state, seat.proof = None, "blocked", None
            seat.summary = "验证 Agent 未能从所选日志复现证据。请核对输入后重新授权。"
        seat.revision += 1
        seat.save(update_fields=["revision", "state", "run", "proof", "summary"])
        if flow:
            flow.verification = diagnostic_agents.attestation(seat) if seat.run_id else ""
            flow.failed_revision = seat.revision if run.error == "EVIDENCE_MISMATCH" else None
            flow.save(update_fields=["verification", "failed_revision"])
            if flow.verification or flow.failed_revision:
                AuditEvent.objects.create(action="agent.verify", method="SYSTEM", status=200 if flow.verification else 409,
                    item_ref=item_id, member_ref=member.pk, run_ref=run.pk, activity_revision=seat.revision)
        AuditEvent.objects.create(actor=request.user, action="diagnosis.share" if seat.run_id else "diagnosis.failed",
            method="POST", status=200, item_ref=item_id, member_ref=member.pk, run_ref=run.pk,
            grant_ref=run.permit_id, activity_revision=revision)

    args = {"requestId": str(key), **({"example": sample} if sample else {"resource": data["input"]})}
    return invoke_data(request, private_space.pk, mission.diagnostic_component_id, None, args, scope=scope,
                       on_finish=finish, runner=diagnostic_agents.analyze if flow else None)
