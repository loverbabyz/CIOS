"""Enterprise dispatch, capability execution and independently reproduced evidence."""
import hashlib
import json
from collections import Counter
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import local_model, runtime
from .api import endpoint, fields, reply
from .models import DiagnosticAgentFlow, InvocationPermit, Mission, MissionSeat
from .sharing import active_members, identifier


CONSENT = "analyze-replay-and-share-v1"
# Required original observations for the four rules in the pinned 0.5.0 profile.
REQUIRED_EVENTS = {"DKRA-IOS-001": ("ios", "connect_timeout", 1),
                   "DKRA-IOS-002": ("ios", "already_connecting", 1),
                   "DKRA-IOS-003": ("ios", "scan_failed", 2),
                   "DKRA-HOS-001": ("harmonyos", "harmony_vehicle_action_timeout", 1)}


@endpoint("agent.dispatch", ["POST"])
def dispatch(request, space_id):
    from .diagnostic_goals import available, supported_goal
    from .missions import brief

    event = "agent.dispatch"
    roster = active_members().filter(workspace_id=space_id)
    owner = roster.filter(user=request.user).first() if settings.ENTERPRISE else None
    if not owner:
        return reply(request, event, 404)
    data = fields(request, ("goal", "requestId"))
    if not data or not local_model.valid(data["goal"], 160) or not (key := identifier(data["requestId"])):
        return reply(request, event, 400)
    goal = data["goal"].strip()

    def existing():
        mission = Mission.objects.filter(creator=owner, creator__in=roster, request_key=key).first()
        if mission:
            if mission.title != goal or not hasattr(mission, "agent_flow"):
                return reply(request, event, 409)
            return reply(request, event, 200, brief(mission), member_id=owner.pk, item_id=mission.pk)

    repeat = existing()
    if repeat is not None:
        return repeat
    try:
        capability = local_model.infer("diagnostic-route", {"goal": goal})
    except local_model.ModelError as error:
        return reply(request, event, error.status)
    with transaction.atomic():
        if not roster.filter(pk=owner.pk).exists():
            return reply(request, event, 404)
        repeat = existing()
        if repeat is not None:
            return repeat
        if capability != "analyze-events" or not supported_goal(goal):
            return reply(request, event, 200, {"match": False, "reason": "unsupported"})
        component = available()
        if not component:
            return reply(request, event, 200, {"match": False, "reason": "unavailable"})
        permitted = InvocationPermit.objects.filter(component=component, revoked_at=None).values("user_id")
        analyst = roster.exclude(pk=owner.pk).filter(user_id__in=permitted).order_by("accepted_at", "pk").first()
        if not analyst:
            return reply(request, event, 200, {"match": False, "reason": "no-analyst"})
        now = timezone.now()
        mission = Mission.objects.create(creator=owner, request_key=key, title=goal, created_at=now,
            expires_at=now + timedelta(days=7), diagnostic_component=component, model_name=local_model.MODEL,
            model_digest=local_model.DIGEST)
        MissionSeat.objects.create(mission=mission, member=owner, state="ready", summary="已提交诊断目标，负责签收。")
        MissionSeat.objects.create(mission=mission, member=analyst)
        DiagnosticAgentFlow.objects.create(mission=mission)
        return reply(request, event, 201, brief(mission), member_id=owner.pk, item_id=mission.pk, component_id=component.pk)


def verify_evidence(component, source, findings, authorized):
    """Recount JSONL independently, then reproduce the pinned component output in a fresh sandbox."""
    if not authorized():
        return {"error": "ACCESS_REVOKED"}
    lines = source.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    events = {}
    try:
        for index, line in enumerate(lines, 1):
            line = line.removeprefix("\ufeff") if index == 1 else line
            if line.strip():
                event = json.loads(line)
                if not isinstance(event, dict) or event.get("format") != "dkra-event/1":
                    return {"error": "EVIDENCE_MISMATCH"}
                events[f"L{index}"] = event
        refs = findings["evidenceLines"]
        if (not events or findings["logSha256"] != hashlib.sha256(source.encode()).hexdigest()
                or type(findings["lineCount"]) is not int or findings["lineCount"] != len(lines)
                or type(findings["eventCount"]) is not int or findings["eventCount"] != len(events)
                or not isinstance(refs, list) or len(set(refs)) != min(8, len(events))
                or len(refs) != len(set(refs)) or any(ref not in events for ref in refs)):
            return {"error": "EVIDENCE_MISMATCH"}
        observed = Counter((e["platform"], e["event_type"]) for e in events.values())
        for candidate in findings["candidateRules"]:
            platform, event, minimum = REQUIRED_EVENTS[candidate["id"]]
            if observed[platform, event] < minimum:
                return {"error": "EVIDENCE_MISMATCH"}
    except (KeyError, ValueError, TypeError, RecursionError):
        return {"error": "EVIDENCE_MISMATCH"}
    replay = runtime.run_module(component, source, authorized)
    if "error" in replay:
        return replay
    # A fresh execution uses a new private aliasing key. Presentation order is immaterial.
    def canonical(report):
        return json.dumps({**report, "evidenceLines": sorted(report["evidenceLines"]),
            "candidateRules": sorted(report["candidateRules"], key=lambda rule: (rule["id"], rule["level"]))},
            sort_keys=True)
    try:
        if canonical(replay) != canonical(findings):
            return {"error": "EVIDENCE_MISMATCH"}
    except (KeyError, TypeError, ValueError):
        return {"error": "EVIDENCE_MISMATCH"}
    return findings


def analyze(component, source, authorized):
    result = runtime.run_module(component, source, authorized)
    return result if "error" in result else verify_evidence(component, source, result, authorized)


def attestation(seat):
    data = [str(seat.mission_id), str(seat.member_id), str(seat.run_id), seat.revision, seat.summary, seat.proof]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
