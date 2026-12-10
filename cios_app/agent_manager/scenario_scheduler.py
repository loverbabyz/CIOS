"""Trusted scenario-scheduler/v1 runtime. Only dispatch plans; member runtimes own data access."""
import hashlib
import json
import re
import uuid

from django.db import transaction

from cios_app.agent_manager import agent_plugins
from cios import local_model
from cios.models import Mission, MissionSeat, ScheduledBranch
from cios_app.spaces.sharing import active_members


def enabled(workspace):
    return agent_plugins.builtin_enabled(workspace, agent_plugins.SCHEDULER_ID)


def identity(capability):
    if isinstance(capability, agent_plugins.InstalledAgent):
        package = capability.row
        return package.slug, package.version, package.manifest["name"]
    return (capability.slug, *agent_plugins.BUILTINS[capability.slug][:2])


def select(goal, workspace, route):
    """A conjunction requests multiple jobs. Competing agents for one job require clarification."""
    join = r"并且|同时|另外|以及|并(?=请|做|核|检|诊|排|对|从)|还要|还需"
    clauses = [s.strip(" ，,。；;") for s in re.split(r"[；;，,]|" + join, goal) if s.strip(" ，,。；;")]
    selected, missing = {}, []
    for clause in clauses:
        options = route(clause, workspace)
        if len(options) > 1:
            return [], {"reason": "ambiguous", "matches": [identity(cap)[2] for cap in options]}
        if options:
            cap = options[0]
            slug = identity(cap)[0]
            selected.setdefault(slug, (cap, []))[1].append(clause)
        elif not re.fullmatch(r"(?:最后|然后|请|再)?(?:汇总|统一)?(?:签收|验收|报告|提交结果|交给我(?:签收|验收))"
                              r"(?:回执|结果)?[。！!]?", clause):
            missing.append(clause)
    if selected and missing and (len(selected) > 1 or re.search(join + r"|[；;]", goal)):
        return [], {"reason": "incomplete", "matches": missing}
    if len(selected) > 1:
        if re.search(r"或者|还是|二选一|任选|不必|不要|无需|不用|取决于|根据.{0,12}结果再|完成后再", goal):
            return [], {"reason": "coordination", "matches": [identity(cap)[2] for cap, _ in selected.values()]}
        return [(cap, "，".join(parts)) for cap, parts in selected.values()], None
    options = route(goal, workspace)
    if len(options) > 1:
        return [], {"reason": "ambiguous", "matches": [identity(cap)[2] for cap in options]}
    return [(cap, goal) for cap in options], None


def run(owner, key, goal, authorized, mission_id, route):
    workspace = owner.workspace_id
    if not enabled(workspace):
        return 200, {"reason": "scheduler-disabled"}
    jobs, issue = select(goal, workspace, route)
    if issue:
        return 200, issue
    if not jobs:
        return None

    def live():
        return authorized() and enabled(workspace) and active_members().filter(pk=owner.pk, workspace_id=workspace).exists()

    if len(jobs) == 1:
        return jobs[0][0].dispatch(owner, key, goal, live, mission_id=mission_id)

    # An inference may take seconds. Finish tool selection before opening the publication transaction.
    prepared = {}
    for cap, clause in jobs:
        slug, _, _ = identity(cap)
        if not (cap.row.enabled if isinstance(cap, agent_plugins.InstalledAgent)
                else agent_plugins.builtin_enabled(workspace, slug)):
            return 200, {"reason": "disabled", "matches": [identity(cap)[2]]}
        if prepare := getattr(cap, "prepare", None):
            try:
                prepared[slug] = prepare(owner, clause, live)
            except local_model.ModelError as error:
                return error.status, None

    with transaction.atomic():
        if not live():
            return 409, None
        previous = Mission.objects.filter(creator=owner, request_key=key).first()
        if previous:
            return (200, previous) if previous.title == goal and previous.scheduler_version else (409, None)
        current, issue = select(goal, workspace, route)
        if issue or [(identity(c), g) for c, g in current] != [(identity(c), g) for c, g in jobs]:
            return 409, None
        children = []
        for cap, clause in current:
            slug, version, name = identity(cap)
            child_key = uuid.uuid5(key, f"cios.scheduler/{slug}/{version}")
            options = {"prepared": prepared[slug]} if slug in prepared else {}
            status, child = cap.dispatch(owner, child_key, clause, live, **options)
            if status != 201 or not isinstance(child, Mission):
                transaction.set_rollback(True)
                return (409, None) if isinstance(child, Mission) else (status, child)
            children.append((child, slug, version, name))
        parent = Mission.objects.create(pk=mission_id, creator=owner, request_key=key, title=goal,
            scheduler_version=agent_plugins.SCHEDULER["version"], expires_at=min(child.expires_at for child, *_ in children))
        # Only members already on every branch may see the combined report.
        audiences = [set(child.seats.values_list("member_id", flat=True)) for child, *_ in children]
        MissionSeat.objects.bulk_create([MissionSeat(mission=parent, member_id=m) for m in set.intersection(*audiences)])
        ScheduledBranch.objects.bulk_create([ScheduledBranch(parent=parent, child=child, slug=slug, version=version, name=name)
                                            for child, slug, version, name in children])
        return 201, parent


def project(mission, member, result):
    from cios_app.collaboration.missions import assemble, for_member
    branches, revisions = [], []
    counts = dict(ready=0, blocked=0, pending=0, unavailable=0)
    for link in mission.branches.order_by("pk"):
        child = for_member(member).filter(pk=link.child_id, creator_id=mission.creator_id).first()
        view = assemble(child, member, content=False) if child else {}
        state = view.get("outcome", "unavailable")
        if view.get("counts", {}).get("unavailable"):
            state = "unavailable"
        counts[{"complete":"ready", "collecting":"pending"}.get(state, state)] += 1
        item = {"name": link.name, "version": link.version, "agent": link.slug, "state": state}
        if child:
            item.update(id=child.pk, goal=child.title, members=[p["username"] for p in view["participants"]])
        if release := view.get("releaseCheck"):
            if "total" in release:
                item["evidence"] = f'已核对 {release["total"]} 项变更，缺失或未通过 {release["gaps"]} 项'
        elif diag := view.get("diagnosis"):
            if diag.get("agents", {}).get("status") == "verified":
                item["evidence"] = "验证 Agent 已独立复算日志证据"
        elif state == "complete":
            item["evidence"] = f'成员已复核并分享 {view["counts"]["ready"]} 份结果'
        branches.append(item)
        revisions.append([str(link.child_id), link.slug, link.version, state, view.get("reportVersion")])
    version = hashlib.sha256(json.dumps([str(mission.pk), mission.scheduler_version, revisions]).encode()).hexdigest()
    outcome = ("complete" if branches and counts["ready"] == len(branches) else
               "blocked" if counts["blocked"] or counts["unavailable"] else "collecting")
    result.update(branches=branches, counts=counts, outcome=outcome, reportVersion=version,
                  agentPlugin={"id": agent_plugins.SCHEDULER_ID, "version": mission.scheduler_version,
                               "name": agent_plugins.SCHEDULER["name"]},
                  receipt={"version": version, "acceptedAt": mission.accepted_at, "reviewer": mission.creator.user.username}
                  if outcome == "complete" and version == mission.accepted_version else None)
    return result
