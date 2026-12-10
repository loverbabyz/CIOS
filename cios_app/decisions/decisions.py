"""A unanimous decision binds every named member to one proposal and one complete report."""
import hashlib
import json

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios.models import JointDecision


def decision_version(decision):
    basis = [str(decision.pk), decision.basis, decision.round, decision.proposal]
    return hashlib.sha256(json.dumps(basis, ensure_ascii=False).encode()).hexdigest()


def decision_view(decision, report, seats, member, content):
    view = {"state": "collecting", "round": str(decision.round), "myChoice": None}
    if report["outcome"] != "complete":
        return view, None
    if decision.basis != report["reportVersion"]:
        view["state"] = "draft"
        return view, None
    ballot = decision.ballots
    ids = [str(s.member_id) for s in seats]
    unanimous = all(ballot.get(k, {}).get("choice") == "agree" for k in ids)
    objected = any(b.get("choice") == "revise" for b in ballot.values())
    state = "voting"
    if objected:
        state = "changes"
    elif unanimous and decision.accepted_at:
        state = "accepted"
    view.update(state=state, version=decision_version(decision), myChoice=ballot.get(str(member.pk), {}).get("choice"))
    if content:
        view["proposal"] = decision.proposal
        view["votes"] = [{"username": s.member.user.username, **ballot.get(k, {"choice": "pending"})}
                         for s, k in zip(seats, ids, strict=True)]
    receipt = None
    if view["state"] == "accepted":
        receipt = {"version": view["version"], "reportVersion": report["reportVersion"],
                   "acceptedAt": decision.accepted_at, "reviewers": [s.member.user.username for s in seats]}
    return view, receipt


@endpoint("decision.change", ["POST"])
@transaction.atomic
def change(request, space_id, item_id, operation):
    from cios_app.collaboration.missions import assemble, lookup
    event = "decision." + operation
    member, mission = lookup(request, space_id, item_id)
    decision = getattr(mission, "joint_decision", None)
    diagnostic = mission is not None and bool(mission.diagnostic_component_id)
    if diagnostic and not settings.ENTERPRISE:
        return reply(request, event, 404)
    if decision is None and not (diagnostic and operation == "propose"):
        return reply(request, event, 404)
    if operation == "propose" and member.pk != mission.creator_id:
        return reply(request, event, 403)
    if operation == "propose":
        data = fields(request, ("reportVersion", "round", "text"))
    else:
        data = fields(request, ("version", "choice"), optional=("reason",))
    if not data:
        return reply(request, event, 400)
    report = assemble(mission, member, content=False)
    if report.get("outcome") != "complete" or (diagnostic and not report["receipt"]):
        return reply(request, event, 409)
    if decision is None:
        decision = JointDecision(mission=mission)
    view = report.get("decision", {"state": "draft"})
    if operation == "propose":
        text = data["text"].strip()
        if not 0 < len(text) <= 320:
            return reply(request, event, 400)
        if data["reportVersion"] != report["reportVersion"]:
            return reply(request, event, 409)
        # A lost response may be replayed. Never start another round on retry.
        if not (decision.basis == data["reportVersion"] and decision.proposal == text
                and data["round"] == str(decision.round - 1)):
            if (view["state"] not in ("draft", "changes") or data["round"] != str(decision.round)
                    or text == decision.proposal):
                return reply(request, event, 409)
            decision.round += 1
            decision.basis, decision.proposal = report["reportVersion"], text
            decision.ballots, decision.accepted_at = {}, None
            decision.save()
    else:
        choice, reason = data["choice"], data.get("reason", "").strip()
        if (choice not in ("agree", "revise") or (choice == "revise" and not 0 < len(reason) <= 320)
                or (choice == "agree" and "reason" in data)):
            return reply(request, event, 400)
        if not view.get("version") or data["version"] != view["version"]:
            return reply(request, event, 409)
        event = "decision." + choice
        key = str(member.pk)
        previous = decision.ballots.get(key, {})
        if (previous.get("choice"), previous.get("reason", "")) != (choice, reason):
            if view["state"] != "voting":
                return reply(request, event, 409)
            now = timezone.now()
            record = {"choice": choice, "at": now.isoformat()}
            if choice == "revise":
                record["reason"] = reason
                decision.ballots = {}
            decision.ballots[key] = record
            if choice == "agree" and len(decision.ballots) == len(report["participants"]):
                decision.accepted_at = now
            decision.save(update_fields=["ballots", "accepted_at"])
    version = decision_version(decision)
    return reply(request, event, 200, {"version": version}, member_id=member.pk,
                 activity_revision=decision.round, report_version=version)
