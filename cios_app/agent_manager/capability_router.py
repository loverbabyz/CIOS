"""Enterprise goal routing. A capability owns its eligibility rules, dispatch and receipt."""
from django.conf import settings

from cios_app.agent_manager import agent_plugins, scenario_scheduler
from cios_app.diagnostics import diagnostic_agents, diagnostic_goals
from cios_app.components import release_checks
from cios.api import endpoint, fields, reply
from cios.local_model import valid
from cios.models import Mission, ReleaseSheet, WorkspaceAgent
from cios_app.spaces.sharing import active_members, identifier


class DigitalKey:
    slug = "digital-key-diagnosis"
    prepare = staticmethod(diagnostic_agents.prepare_dispatch)
    matches = staticmethod(diagnostic_goals.supported_goal)
    dispatch = staticmethod(diagnostic_agents.dispatch_goal)

    @staticmethod
    def plan(mission):
        if mission.diagnostic_component_id:
            return ["分析员授权指定日志后，分析 Agent 调用 Digital Key 0.5.0。",
                    "验证 Agent 独立核对证据并复算。", "复核人签收报告。"]


class ReleaseCheck:
    slug = "release-check"
    matches = staticmethod(release_checks.matches)
    dispatch = staticmethod(release_checks.dispatch_goal)

    @staticmethod
    def plan(mission):
        sheets = ReleaseSheet.objects.filter(seat__mission=mission).select_related("seat__member__user").order_by("kind")
        if lines := [f"{s.seat.member.user.username} · 授权{release_checks.LABELS[s.kind]}" for s in sheets]:
            return ["发布变更与测试核对 1.0", *lines, "核对变更编号与测试结果，缺项交给测试清单负责人补证。"]


CAPABILITIES = (DigitalKey, ReleaseCheck)
REASONS = {"scheduler-disabled": "本空间的场景调度 Agent 已停用，请由空间创建者在「Agent 插件」启用。",
           "coordination": "请明确本次要并行执行的分工；有前置条件的任务可在前一项完成后单独发起。",
           "incomplete": "部分分工没有匹配的 Agent，请补充或改写目标。",
           "unsupported": "当前没有匹配的已登记工具。", "ambiguous": "目标同时匹配多个 Agent，请明确目标。",
           "disabled": "匹配的 Agent 已停用，请在本空间的「Agent 插件」核对启用状态。",
           "plugin-members": "当前已加入空间的成员不足以承担此 Agent 声明的全部分工。",
           "unavailable": "请先在企业域登记 Digital Key。", "no-analyst": "当前空间缺少有 Digital Key 调用许可的分析员。",
           **{"holder-" + k: "缺少" + v + "提供者。请由资料持有人在「我的能力」登记本空间职责。"
              for k, v in release_checks.LABELS.items()}}


def route(goal, workspace=None, preferred=None):
    candidates = [cap for cap in CAPABILITIES if cap.matches(goal)] if settings.ENTERPRISE else []
    if preferred:
        candidates = [cap for cap in candidates if (cap.slug, agent_plugins.BUILTINS[cap.slug][0]) == preferred]
    if workspace is None:
        return candidates
    enabled = [cap for cap in candidates if agent_plugins.builtin_enabled(workspace, cap.slug)]
    # Disabled matches stay recognizable so the generic model never takes over a paused scenario.
    for row in WorkspaceAgent.objects.filter(workspace_id=workspace).exclude(slug__in=agent_plugins.BUILTINS):
        if preferred and (row.slug, row.version) != preferred:
            continue
        plugin = agent_plugins.InstalledAgent(row)
        if plugin.matches(goal):
            candidates.append(plugin)
            if row.enabled:
                enabled.append(plugin)
    return enabled or candidates[:1]


def schedule(owner, key, goal, authorized, *, mission_id=None, preferred=None):
    """Return None only when the caller may offer open-ended collaboration for an unmatched goal."""
    if not authorized() or not active_members().filter(pk=owner.pk).exists():
        return 404, None
    scheduler = (agent_plugins.SCHEDULER_ID, agent_plugins.SCHEDULER["version"])
    if preferred == scheduler:
        preferred = None
    previous = Mission.objects.filter(creator=owner, request_key=key).first()
    if previous:
        if previous.scheduler_version:
            identity = (agent_plugins.SCHEDULER_ID, previous.scheduler_version)
        elif previous.agent_plugin_id:
            identity = (previous.agent_plugin.slug, previous.agent_plugin.version)
        elif hasattr(previous, "agent_flow"):
            identity = (DigitalKey.slug, agent_plugins.BUILTINS[DigitalKey.slug][0])
        elif previous.seats.filter(release_sheets__isnull=False).exists():
            identity = (ReleaseCheck.slug, agent_plugins.BUILTINS[ReleaseCheck.slug][0])
        else:
            return 409, None
        return (200, previous) if previous.title == goal and preferred in (None, identity) else (409, None)
    if preferred is None:
        return scenario_scheduler.run(owner, key, goal, authorized, mission_id, route)
    options = route(goal, owner.workspace_id, preferred)
    if options:
        return options[0].dispatch(owner, key, goal, authorized, mission_id=mission_id)
    return 200, {"reason": "unsupported"}


def plan(mission):
    if mission.scheduler_version:
        return [f"{branch.name} · {branch.child.title}" for branch in mission.branches.select_related("child").order_by("pk")]
    if mission.agent_plugin_id:
        package = mission.agent_plugin
        return [f'{package.manifest["name"]} · {package.version}', *[s["task"] for s in package.manifest["steps"]]]
    for capability in CAPABILITIES:
        if lines := capability.plan(mission):
            return lines


@endpoint("capability.dispatch", ["POST"])
def dispatch(request, space_id):
    from cios_app.collaboration.missions import brief
    owner = active_members().filter(workspace_id=space_id, user=request.user).first()
    if not owner:
        return reply(request, "capability.dispatch", 404)
    data = fields(request, ("goal", "requestId"), optional=("agentId", "agentVersion"))
    if not data or not valid(data["goal"], 160) or not (key := identifier(data["requestId"])):
        return reply(request, "capability.dispatch", 400)
    goal = data["goal"].strip()
    if ("agentId" in data) != ("agentVersion" in data):
        return reply(request, "capability.dispatch", 400)
    preferred = (data["agentId"], data["agentVersion"]) if "agentId" in data else None
    status, item = schedule(owner, key, goal, lambda: True, preferred=preferred) or (200, {"reason": "unsupported"})
    if isinstance(item, Mission):
        return reply(request, "capability.dispatch", status, brief(item), item_id=item.pk, member_id=owner.pk)
    if item and item.get("reason") in REASONS:
        item = {**item, "message": REASONS[item["reason"]]}
        if item.get("matches"):
            item["message"] += " " + "、".join(item["matches"])
    return reply(request, "capability.dispatch", status, item)
