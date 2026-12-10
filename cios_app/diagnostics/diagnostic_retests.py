"""Compare independently signed diagnostics for the same two enterprise members."""
import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios_app.diagnostics.diagnostic_goals import available
from cios_app.collaboration.missions import assemble, brief, for_member, lookup
from cios.models import DiagnosticAgentFlow, DiagnosticRetest, Mission, MissionSeat
from cios_app.spaces.sharing import identifier


def action_version(report):
    decision = report.get("decision", {})
    assent = decision.get("receipt")
    if not assent or not report.get("receipt"):
        return None
    parallel = decision.get("parallel", {})
    if parallel.get("state") == "accepted":
        return parallel["snapshot"]
    task = decision.get("task")
    if task and task["state"] == "done":
        return hashlib.sha256(f'{assent["version"]}/{task["id"]}/{task["revision"]}'.encode()).hexdigest()
    return None


def shared_result(report):
    seat = next(p for p in report["participants"] if p.get("evidence"))
    metrics = seat["evidence"]["metrics"]
    return {"eventCount": metrics["eventCount"], "sessionCount": metrics["sessionCount"],
            "findings": seat["summary"], "version": report["receipt"]["version"]}


def current_baseline(mission, member, link):
    baseline = for_member(member).filter(pk=link.baseline_id, creator_id=mission.creator_id,
        diagnostic_component_id=mission.diagnostic_component_id).first()
    prior = assemble(baseline, member) if baseline else {}
    return prior if action_version(prior) == link.baseline_version else None


def add_to_report(mission, member, report):
    if not settings.ENTERPRISE or not mission.diagnostic_component_id or report["state"] != "open":
        return
    version = action_version(report)
    if version:
        children = for_member(member).filter(retest__baseline=mission, retest__baseline_version=version,
            closed=False, expires_at__gt=timezone.now()).order_by("-created_at")
        report["retestAction"] = {"version": version, "rounds": list(children.values("id", "created_at"))}
    link = getattr(mission, "retest", None)
    if link is None:
        return
    # Read the baseline with the same membership that opened the second report.
    # assemble() reads only the mission itself, including when it was also a retest.
    prior = current_baseline(mission, member, link)
    if not prior:
        report["retest"] = {"state": "unavailable"}
        return
    detail = {"state": "awaiting-signature", "baseline": link.baseline_id}
    if report["receipt"]:
        detail.update(state="compared", before=shared_result(prior), after=shared_result(report))
    report["retest"] = detail


@endpoint("diagnosis.retest", ["POST"])
@transaction.atomic
def create(request, space_id, item_id):
    event = "diagnosis.retest"
    member, baseline = lookup(request, space_id, item_id)
    if not settings.ENTERPRISE or not baseline or not baseline.diagnostic_component_id:
        return reply(request, event, 404)
    if baseline.creator_id != member.pk:
        return reply(request, event, 403)
    data = fields(request, ("version", "requestId"))
    if not data or not (key := identifier(data["requestId"])):
        return reply(request, event, 400)
    version = action_version(assemble(baseline, member, content=False))
    if not version or version != data["version"] or available() != baseline.diagnostic_component:
        return reply(request, event, 409)
    now = timezone.now()
    mission, created = Mission.objects.get_or_create(creator=member, request_key=key, defaults={
        "title": "复测数字钥匙连接日志，核对两轮诊断结果", "created_at": now, "expires_at": now + timedelta(days=7),
        "diagnostic_component": baseline.diagnostic_component,
        "model_digest": baseline.model_digest, "model_name": baseline.model_name})
    if created:
        analyst = baseline.seats.exclude(member=member).get()
        MissionSeat.objects.create(mission=mission, member=member, state="ready", summary="已发起复测，负责复核。")
        MissionSeat.objects.create(mission=mission, member_id=analyst.member_id)
        DiagnosticRetest.objects.create(mission=mission, baseline=baseline, baseline_version=version)
        if hasattr(baseline, "agent_flow"):
            DiagnosticAgentFlow.objects.create(mission=mission)
    elif not DiagnosticRetest.objects.filter(mission=mission, baseline=baseline, baseline_version=version).exists():
        return reply(request, event, 409)
    return reply(request, event, 201 if created else 200, brief(mission), item_id=mission.pk,
                 member_id=member.pk, report_version=version)
