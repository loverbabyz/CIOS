"""Fixed-audience collaborative goals. Every report is assembled from current consent."""
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from cios_app.components import release_checks
from cios_app.agent_manager import scenario_scheduler
from cios.api import endpoint, fields, reply
from cios_app.diagnostics.diagnostic_agents import attestation
from cios_app.decisions.decisions import decision_view
from cios_app.decisions.decision_tasks import execution_info
from cios.models import AgentStep, Execution, Mission, MissionSeat, ReleaseSheet, Space
from cios.runtime import shared_metrics
from cios_app.spaces.sharing import active_members, identifier


def eligible_runs():
    # Historical execution and present ownership of the source and artifact are separate checks.
    return Execution.objects.filter(
        status="succeeded", finished_at__isnull=False, artifact__isnull=False,
        source__space_id=F("space_id"), artifact__space_id=F("space_id"),
        source__deleted_at=None, artifact__deleted_at=None,
        permit__user_id=F("space__owner_id"), space__owner__is_active=True,
        permit__component__manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN,
    )


def proof_for(run):
    # Only this owner-side path reads the private artifact. Project a fixed set of integers.
    component = run.permit.component
    payload = json.loads(run.artifact.text)
    return {"component": component.name, "version": component.version, "sha256": component.digest,
            "finishedAt": run.finished_at.isoformat(), "metrics": shared_metrics(component, payload)}


@endpoint("mission.evidence", ["GET"])
@transaction.atomic
def evidence(request, space_id):
    if not Space.objects.filter(pk=space_id, owner=request.user).exists():
        return reply(request, "mission.evidence", 404)
    return reply(request, "mission.evidence", 200, evidence_list(eligible_runs().filter(space_id=space_id, space__owner=request.user)))


def evidence_list(rows):
    rows = rows.select_related("permit__component", "artifact").order_by("-finished_at", "pk")
    return {"runs": [{"id": run.pk, "proof": proof_for(run)} for run in rows[:50]]}


def for_member(member):
    return Mission.objects.filter(creator__in=active_members().filter(workspace_id=member.workspace_id),
                                  seats__member=member).select_related("creator__user", "joint_decision", "scheduled_branch")


def brief(mission):
    return {"id": mission.pk, "title": mission.title, "expiresAt": mission.expires_at,
            "organizer": mission.creator.user.username,
            "state": "closed" if mission.closed else "expired" if mission.expires_at <= timezone.now() else "open"}


@endpoint("mission.collection", ["GET", "POST"])
@transaction.atomic
def collection(request, space_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).first()
    if not member:
        return reply(request, "mission.collection", 404)
    if request.method == "GET":
        return reply(request, "mission.list", 200, {"missions": [
            brief(m) for m in for_member(member).order_by("-created_at", "pk")]})
    data = fields(request, ("title", "participants", "days", "requestId"), string_lists=("participants",))
    if not data or not (key := identifier(data["requestId"])):
        return reply(request, "mission.create", 400)
    title = data["title"].strip()
    peers = {identifier(value) for value in data["participants"]}
    if (not title or len(title) > 160 or data["days"] not in {str(i) for i in range(1, 31)} or
            not 1 <= len(peers) <= 11 or len(peers) != len(data["participants"]) or None in peers or member.pk in peers):
        return reply(request, "mission.create", 400)
    if active_members().filter(workspace_id=space_id, pk__in=peers).count() != len(peers):
        return reply(request, "mission.create", 404)
    audience = peers | {member.pk}
    duration = timedelta(days=int(data["days"]))
    now = timezone.now()
    mission, created = Mission.objects.get_or_create(creator=member, request_key=key,
        defaults={"title": title, "created_at": now, "expires_at": now + duration})
    if created:
        MissionSeat.objects.bulk_create([MissionSeat(mission=mission, member_id=m) for m in audience])
    elif (mission.scheduler_version or mission.plan_digest or mission.diagnostic_component_id or ReleaseSheet.objects.filter(seat__mission=mission).exists() or mission.title != title or mission.expires_at - mission.created_at != duration or
          set(mission.seats.values_list("member_id", flat=True)) != audience):
        return reply(request, "mission.create", 409)
    return reply(request, "mission.create", 201 if created else 200, brief(mission),
                 item_id=mission.pk, member_id=member.pk)


def lookup(request, space_id, item_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).first()
    return member, for_member(member).filter(pk=item_id).first() if member else None


def assemble(mission, member, *, content=True):
    result = {**brief(mission), "isOrganizer": member.pk == mission.creator_id, "participants": []}
    if result["state"] != "open":
        return result
    if mission.scheduler_version:
        return scenario_scheduler.project(mission, member, result)
    if mission.plan_digest:
        result["model"] = mission.model_name
    if mission.agent_plugin_id:
        package = mission.agent_plugin
        result["agentPlugin"] = {"id": package.slug, "version": package.version, "name": package.manifest["name"]}
    if mission.model_name.startswith("DSH · "):
        result["providerConsent"] = mission.model_digest
    if mission.diagnostic_component_id:
        result["diagnosis"] = {"model": mission.model_name, "version": mission.diagnostic_component.version}
    flow = getattr(mission, "agent_flow", None) if mission.diagnostic_component_id else None
    rows = mission.seats.select_related("member__user").order_by("member_id")
    if mission.plan_digest:
        rows = rows.select_related("agent_step").defer("agent_step__output", "agent_step__assessment",
                                                      "agent_step__member_summary", "agent_step__change_request")
    seats = list(rows if content or flow else rows.defer("summary", "proof"))
    decision = getattr(mission, "joint_decision", None)
    shared_seats = set()
    needs_shared_steps = (decision is not None or mission.agent_plugin_id is not None) and not mission.diagnostic_component_id
    if needs_shared_steps:
        shared_seats = set(AgentStep.objects.filter(seat__mission=mission, phase="shared", grant__isnull=False,
            source__deleted_at__isnull=True, source__space__owner_id=F("seat__member__user_id")
        ).values_list("seat_id", flat=True))
    active = set(active_members().filter(workspace_id=member.workspace_id).values_list("pk", flat=True))
    sheets = ReleaseSheet.objects.filter(seat__mission=mission).select_related("seat__member", "source__space").defer("source__text")
    release, sheet_states = release_checks.projection(list(sheets), active, member, content)
    if release:
        result["releaseCheck"] = release
    # The team-side assembler checks live evidence metadata without reading private resource bodies.
    runs = eligible_runs().filter(pk__in=[s.run_id for s in seats if s.run_id])
    if flow:
        runs = runs.filter(permit__revoked_at=None, permit__component_id=mission.diagnostic_component_id)
    proofs = set(runs.values_list("pk", "space__owner_id"))
    counts = {"ready": 0, "blocked": 0, "pending": 0, "unavailable": 0}
    revisions = []
    for seat in seats:
        live = seat.member_id in active and (seat.run_id is None or (seat.run_id, seat.member.user_id) in proofs)
        if flow and seat.member_id != mission.creator_id:
            verified = seat.state == "ready" and seat.run_id and flow.verification == attestation(seat)
            if seat.state == "ready":
                live = live and bool(verified)
            status = ("unavailable" if not live else "verified" if verified else
                      "mismatch" if seat.revision == flow.failed_revision else "awaiting")
            result["diagnosis"]["agents"] = {"analyst": seat.member.user.username, "status": status}
            if live and verified:
                revisions.append(("verification", flow.verification))
        if needs_shared_steps and seat.state in ("ready", "blocked"):
            live = live and seat.pk in shared_seats
        state = seat.state if live else "unavailable"
        if release and live:
            state = sheet_states.get(seat.member_id, "ready")
        counts[state] += 1
        revisions.append((str(seat.member_id), seat.revision, state))
        row = {"username": seat.member.user.username, "state": state, "mine": seat.member_id == member.pk}
        if mission.diagnostic_component_id and decision is not None and live and content and result["isOrganizer"]:
            row["member"] = seat.member_id
        if mission.plan_digest and live:
            row["phase"] = seat.agent_step.phase
        if mission.plan_digest and content and live:
            step = seat.agent_step
            row.update(task=step.task, criterion=step.criterion)
            if row["mine"] and step.background:
                row.update(background=True, attempts=step.attempts)
            if step.phase == "shared":
                row["editedByMember"] = bool(step.member_summary)
                if result["isOrganizer"]:
                    row["member"] = seat.member_id
            if step.phase == "changes" and (row["mine"] or result["isOrganizer"]):
                row["changeRequest"] = step.change_request
            if row["mine"] and step.phase in ("done", "changes"):
                row["preview"] = step.output
                row["sourceId"] = step.source_id
                if step.member_summary:
                    row["previousSummary"] = step.member_summary
                if step.assessment:
                    row["assessment"] = step.assessment
        if content and mission.diagnostic_component_id and state == "blocked":
            row["recheckRequest"] = seat.summary
        elif content and state in ("ready", "blocked"):
            row.update(summary=seat.summary, evidence=seat.proof)
        if row["mine"]:
            row["revision"] = str(seat.revision)
            if mission.diagnostic_component_id and seat.run_id and live and content:
                row["privateRun"] = seat.run_id
        result["participants"].append(row)
    result["counts"] = counts
    result["outcome"] = ("blocked" if counts["blocked"] else
                         "complete" if counts["ready"] == len(seats) else "collecting")
    # Only the server derives this version. Bind the decision to every seat and current source validity.
    version = hashlib.sha256(json.dumps([str(mission.pk), revisions]).encode()).hexdigest()
    result["reportVersion"] = version
    result["receipt"] = ({"version": version, "acceptedAt": mission.accepted_at,
                          "reviewer": mission.creator.user.username}
                         if result["outcome"] == "complete" and mission.accepted_version == version else None)
    if decision is not None and (not mission.diagnostic_component_id or result["receipt"]):
        view, assent = decision_view(decision, result, seats, member, content)
        view["receipt"] = assent
        result["decision"] = view
        if not mission.diagnostic_component_id:
            result["receipt"] = assent
        if assent:
            view.update(execution_info(decision, assent["version"], member, content))
    return result


@endpoint("mission.report", ["GET"])
@transaction.atomic
def report(request, space_id, item_id):
    from cios_app.diagnostics.diagnostic_retests import add_to_report
    member, mission = lookup(request, space_id, item_id)
    if not mission:
        return reply(request, "mission.report", 404)
    result = assemble(mission, member)
    if hasattr(mission, "scheduled_branch"):
        result["scheduled"] = True
        parent = for_member(member).filter(branches__child=mission).first()
        if parent:
            result["schedulerParent"] = parent.pk
    add_to_report(mission, member, result)
    return reply(request, "mission.report", 200, result, member_id=member.pk)


ACTION_LABELS = {
    "release-authorize": "授权发布核对清单", "release-supplement": "补充测试结果",
    "contribute": "提交我的进展", "resolve": "查看成员报告的阻碍", "review": "验收这版报告",
    "authorize": "授权我的分工", "review-draft": "复核我的私人草稿", "retry": "检查并重试我的分工", "revise": "补正我的结论",
    "propose": "拟定本轮行动议案", "vote": "会签当前议案", "convert": "将议案转为任务",
    "claim-task": "认领议案任务", "start-task": "开始执行任务", "submit-task": "提交执行结果", "accept-task": "验收执行结果",
    "review-parallel": "汇总验收子任务", "authorize-diagnosis": "选择日志并授权诊断", "recheck-diagnosis": "补充日志并重新授权",
}


def next_action(mission, member, info):
    if mission.scheduler_version:
        return "review" if info["isOrganizer"] and info["outcome"] == "complete" and not info["receipt"] else None
    mine = next(p["state"] for p in info["participants"] if p["mine"])
    release = info.get("releaseCheck")
    if release:
        if any(not item["authorized"] for item in release["mine"]):
            return "release-authorize"
        if release["stage"] == "gaps" and any(item["kind"] == "tests" for item in release["mine"]):
            return "release-supplement"
        if info["isOrganizer"] and info["outcome"] == "complete" and not info["receipt"] and not hasattr(mission, "scheduled_branch"):
            return "review"
        return None
    reason = None
    if mine in ("pending", "unavailable"):
        if mission.plan_digest:
            phase, background = AgentStep.objects.filter(seat__mission=mission, seat__member=member
                                                        ).values_list("phase", "background").get()
            reason = {"pending": "authorize", "done": "review-draft", "paused": "retry",
                      "changes": "revise"}.get(phase)
            if phase == "approved" and not background:
                reason = "contribute"
        else:
            reason = "authorize-diagnosis" if mission.diagnostic_component_id else "contribute"
    elif mission.diagnostic_component_id and info["outcome"] == "blocked":
        if mine == "blocked":
            reason = "recheck-diagnosis"
    elif info["isOrganizer"] and info["outcome"] == "blocked":
        reason = "resolve"
    elif info.get("decision", {}).get("receipt"):
        task = info["decision"]["task"]
        if "parallel" in info["decision"]:
            reason = info["decision"]["parallel"]["myAction"]
        elif task is None and info["isOrganizer"]:
            reason = "convert"
        elif task:
            reason = task["myAction"]
    elif info["outcome"] == "complete":
        decision = info.get("decision")
        if decision and decision["state"] == "voting" and not decision["myChoice"]:
            reason = "vote"
        elif info["isOrganizer"] and decision and decision["state"] in ("draft", "changes"):
            reason = "propose"
        elif info["isOrganizer"] and not decision and not info["receipt"] and not hasattr(mission, "scheduled_branch"):
            reason = "review"
    return reason


@endpoint("mission.inbox", ["GET"])
@transaction.atomic
def inbox(request, space_id):
    if not Space.objects.filter(pk=space_id, owner=request.user).exists():
        return reply(request, "mission.inbox", 404)
    items = []
    for member in active_members().filter(user=request.user):
        for mission in for_member(member).filter(closed=False, expires_at__gt=timezone.now()):
            info = assemble(mission, member, content=False)
            if info["state"] != "open":
                continue
            reason = next_action(mission, member, info)
            if reason:
                items.append({"mission": mission.pk, "group": member.workspace_id, "title": mission.title,
                              "expiresAt": mission.expires_at, "action": reason, "actionLabel": ACTION_LABELS[reason]})
    return reply(request, "mission.inbox", 200, {"items": sorted(items, key=lambda x: (x["expiresAt"], x["mission"]))})


@endpoint("mission.change", ["POST"])
@transaction.atomic
def change(request, space_id, item_id, action):
    event = "mission." + action
    member, mission = lookup(request, space_id, item_id)
    if not mission:
        return reply(request, event, 404)
    if action == "accept-report":
        data = fields(request, ("reportVersion",))
        if not data:
            return reply(request, event, 400)
        if member.pk != mission.creator_id:
            return reply(request, event, 403)
        if hasattr(mission, "scheduled_branch") or (not mission.diagnostic_component_id and getattr(mission, "joint_decision", None) is not None):
            return reply(request, event, 409)
        info = assemble(mission, member, content=False)
        if info.get("outcome") != "complete" or info["reportVersion"] != data["reportVersion"]:
            return reply(request, event, 409)
        if mission.accepted_version != info["reportVersion"]:
            mission.accepted_version, mission.accepted_at = info["reportVersion"], timezone.now()
            mission.save(update_fields=["accepted_version", "accepted_at"])
        return reply(request, event, 200, {"version": mission.accepted_version, "acceptedAt": mission.accepted_at,
                                          "reviewer": member.user.username}, member_id=member.pk,
                     report_version=mission.accepted_version)
    if action == "close":
        if fields(request, ()) is None:
            return reply(request, event, 400)
        if mission.creator_id != member.pk:
            return reply(request, event, 403)
        if not mission.closed:
            mission.closed = True
            mission.save(update_fields=["closed"])
            if mission.scheduler_version:
                branches = Mission.objects.filter(scheduled_branch__parent=mission, closed=False)
                MissionSeat.withdraw_where(mission__in=branches)
                branches.update(closed=True)
            MissionSeat.withdraw_where(mission=mission)
        return reply(request, event, 200, {"ok": True}, member_id=member.pk)
    if mission.scheduler_version:
        return reply(request, event, 409)
    seat = mission.seats.get(member=member)
    data = fields(request, ("revision",) if action == "withdraw" else ("revision", "state", "summary", "evidence"))
    if not data:
        return reply(request, event, 400)
    if str(seat.revision) != data["revision"]:
        return reply(request, event, 409)
    if mission.diagnostic_component_id and (action != "withdraw" or member.pk == mission.creator_id):
        return reply(request, event, 409)
    if action == "withdraw":
        MissionSeat.withdraw_where(pk=seat.pk)
        return reply(request, event, 200, {"ok": True}, member_id=member.pk)
    if (mission.plan_digest or mission.closed or mission.expires_at <= timezone.now()
            or ReleaseSheet.objects.filter(seat__mission=mission).exists()):
        return reply(request, event, 409)
    summary = data["summary"].strip()
    if data["state"] not in ("ready", "blocked") or not summary or len(summary) > 320:
        return reply(request, event, 400)
    run = None
    if data["evidence"] != "none":
        run = eligible_runs().filter(pk=identifier(data["evidence"]), space__owner=request.user).select_related(
            "permit__component", "artifact").first()
        if not run:
            return reply(request, event, 404)
    seat.state, seat.summary = data["state"], summary
    seat.run, seat.proof = run, proof_for(run) if run else None
    seat.revision += 1
    seat.save(update_fields=["state", "summary", "run", "proof", "revision"])
    return reply(request, event, 200, {"ok": True}, member_id=member.pk, run_id=run.pk if run else None)
