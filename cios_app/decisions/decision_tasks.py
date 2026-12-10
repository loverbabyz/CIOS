"""Execution of an accepted proposal within its original audience."""
import hashlib
import json

from django.db import transaction
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios.models import DecisionTask
from cios_app.spaces.sharing import identifier


def task_info(task, member, organizer, content, can_claim=True):
    mine = task.assignee_id == member.pk
    action = None
    if task.state == "open" and can_claim and task.candidate_id in (None, member.pk):
        action = "claim-task"
    elif mine and task.state in ("claimed", "running"):
        action = "start-task" if task.state == "claimed" else "submit-task"
    elif task.state == "submitted" and organizer and task.position == 0:
        action = "accept-task"
    data = {"id": task.pk, "state": task.state, "revision": str(task.revision), "mine": mine, "myAction": action}
    if content:
        if task.position:
            data.update(position=task.position, title=task.title, criterion=task.criterion)
        data.update(candidate=task.candidate.user.username if task.candidate_id else None,
                    assignee=task.assignee.user.username if task.assignee_id else None, startedAt=task.started_at)
        if task.submitted_at:
            data.update(result=task.result, evidence=task.proof, submittedAt=task.submitted_at, acceptedAt=task.accepted_at)
    return data


def execution_info(decision, version, member, content):
    rows = decision.action_tasks.filter(version=version).order_by("position")
    rows = rows.select_related("candidate__user", "assignee__user") if content else rows.defer("result", "proof", "title", "criterion")
    tasks = list(rows)
    organizer = decision.mission.creator_id == member.pk
    if not tasks or tasks[0].position == 0:
        return {"task": task_info(tasks[0], member, organizer, content) if tasks else None}
    available = all(t.assignee_id != member.pk for t in tasks)
    items = [task_info(t, member, organizer, content, available) for t in tasks]
    submitted = sum(t.state == "submitted" for t in tasks)
    vector = [[str(t.pk), t.revision] for t in tasks]
    snapshot = hashlib.sha256(json.dumps([version, vector]).encode()).hexdigest()
    complete = submitted == len(tasks)
    accepted = complete and decision.summary_version == snapshot and decision.summarized_at is not None
    action = next((t["myAction"] for t in items if t["myAction"]), None)
    if complete and organizer and not accepted:
        action = "review-parallel"
    parallel = {"submitted": submitted, "count": len(tasks), "myAction": action, "snapshot": snapshot,
                "state": "accepted" if accepted else ("ready" if complete else "open")}
    if content:
        parallel.update(items=items, model=decision.split_model)
        if accepted:
            parallel["review"] = {"version": snapshot, "summary": decision.summary,
                                  "reviewer": decision.mission.creator.user.username, "acceptedAt": decision.summarized_at}
    return {"task": None, "parallel": parallel}


def current(request, space_id, item_id):
    from cios_app.collaboration.missions import assemble, lookup
    member, mission = lookup(request, space_id, item_id)
    if getattr(mission, "joint_decision", None) is None:
        return member, None, None
    return member, mission, assemble(mission, member, content=False).get("decision", {}).get("receipt")


def private_runs(user, task):
    from cios_app.collaboration.missions import eligible_runs
    return eligible_runs().filter(space__owner=user, started_at__gte=task.started_at)


@endpoint("decision.task.evidence", ["GET"])
@transaction.atomic
def evidence(request, space_id, item_id, task_id=None):
    from cios_app.collaboration.missions import evidence_list
    member, mission, receipt = current(request, space_id, item_id)
    if receipt:
        task = scoped_tasks(item_id, receipt["version"], task_id).filter(assignee=member, state="running").first()
        if task:
            return reply(request, "decision.task.evidence", 200, evidence_list(private_runs(request.user, task)), item_id=task.pk)
    return reply(request, "decision.task.evidence", 404)


def scoped_tasks(decision_id, version, task_id):
    rows = DecisionTask.objects.filter(decision_id=decision_id, version=version)
    return rows.filter(pk=task_id, position__gt=0) if task_id else rows.filter(position=0)


@endpoint("decision.task", ["POST"])
@transaction.atomic
def change(request, space_id, item_id, operation, task_id=None):
    from cios_app.collaboration.missions import proof_for
    event = "decision.task." + operation
    member, mission, receipt = current(request, space_id, item_id)
    if mission is None:
        return reply(request, event, 404)
    data = fields(request, {"convert": ("version", "candidate"), "submit": ("version", "revision", "result", "evidence")
                            }.get(operation, ("version", "revision")))
    if not data:
        return reply(request, event, 400)
    if not receipt or data["version"] != receipt["version"]:
        return reply(request, event, 409)
    if operation in ("convert", "accept") and member.pk != mission.creator_id:
        return reply(request, event, 403)
    version = receipt["version"]
    status = 200
    if operation == "convert":
        if mission.joint_decision.split_model:
            return reply(request, event, 409)
        candidate = None
        if data["candidate"] != "any":
            candidate = identifier(data["candidate"])
            if not candidate or not mission.seats.filter(member_id=candidate).exists():
                return reply(request, event, 404)
        task, created = DecisionTask.objects.get_or_create(decision_id=item_id, position=0, defaults={"version": version, "candidate_id": candidate})
        if task.version != version or task.candidate_id != candidate:
            return reply(request, event, 409)
        status = 201 if created else 200
    else:
        task = scoped_tasks(item_id, version, task_id).first()
        if not task:
            return reply(request, event, 404)
        if operation == "claim" and task.candidate_id not in (None, member.pk):
            return reply(request, event, 403)
        if operation in ("start", "release", "submit") and task.assignee_id != member.pk:
            return reply(request, event, 403)
        states = {"claim": ("open",), "start": ("claimed",), "release": ("claimed", "running"),
                  "submit": ("running",), "accept": ("submitted",)}
        if str(task.revision) != data["revision"] or task.state not in states[operation]:
            return reply(request, event, 409)
        if operation == "claim":
            if task.position and DecisionTask.objects.filter(decision_id=item_id, assignee=member).exists():
                return reply(request, event, 409)
            task.assignee, task.state = member, "claimed"
        elif operation == "start":
            task.started_at, task.state = timezone.now(), "running"
        elif operation == "release":
            task.assignee, task.started_at, task.state = None, None, "open"
        elif operation == "submit":
            text = data["result"].strip()
            if not 0 < len(text) <= 800:
                return reply(request, event, 400)
            if data["evidence"] != "none":
                run = private_runs(request.user, task).filter(pk=identifier(data["evidence"])).select_related("permit__component", "artifact").first()
                if not run:
                    return reply(request, event, 404)
                task.run, task.proof = run, proof_for(run)
            task.result, task.submitted_at, task.state = text, timezone.now(), "submitted"
        else:
            task.accepted_at, task.state = timezone.now(), "done"
        task.revision += 1
        task.save()
    return reply(request, event, status, {"id": task.pk, "revision": str(task.revision), "state": task.state},
                 member_id=member.pk, item_id=task.pk, activity_revision=task.revision, report_version=version)
