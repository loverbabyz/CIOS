"""Enterprise goal routing. A capability owns its eligibility rules, dispatch and receipt."""
from django.conf import settings

from . import diagnostic_agents, diagnostic_goals, release_checks
from .api import endpoint, fields, reply
from .local_model import valid
from .models import Mission, ReleaseSheet
from .sharing import active_members, identifier


class DigitalKey:
    matches = staticmethod(diagnostic_goals.supported_goal)
    dispatch = staticmethod(diagnostic_agents.dispatch_goal)

    @staticmethod
    def plan(mission):
        if mission.diagnostic_component_id:
            return ["分析员授权指定日志后，分析 Agent 调用 Digital Key 0.5.0。",
                    "验证 Agent 独立核对证据并复算。", "复核人签收报告。"]


class ReleaseCheck:
    matches = staticmethod(release_checks.matches)
    dispatch = staticmethod(release_checks.dispatch_goal)

    @staticmethod
    def plan(mission):
        sheets = ReleaseSheet.objects.filter(seat__mission=mission).select_related("seat__member__user").order_by("kind")
        if lines := [f"{s.seat.member.user.username} · 授权{release_checks.LABELS[s.kind]}" for s in sheets]:
            return ["发布变更与测试核对 1.0", *lines, "核对变更编号与测试结果，缺项交给测试清单负责人补证。"]


CAPABILITIES = (DigitalKey, ReleaseCheck)
REASONS = {"unsupported": "当前没有匹配的已登记工具。", "ambiguous": "目标同时匹配两项能力，请明确要核对发布清单还是诊断日志。",
           "unavailable": "请先在企业域登记 Digital Key。", "no-analyst": "当前空间缺少有 Digital Key 调用许可的分析员。",
           **{"holder-" + k: "缺少" + v + "提供者。请由资料持有人在「我的能力」登记本空间职责。"
              for k, v in release_checks.LABELS.items()}}


def route(goal):
    return [cap for cap in CAPABILITIES if cap.matches(goal)] if settings.ENTERPRISE else []


def plan(mission):
    for capability in CAPABILITIES:
        if lines := capability.plan(mission):
            return lines


@endpoint("capability.dispatch", ["POST"])
def dispatch(request, space_id):
    from .missions import brief
    owner = active_members().filter(workspace_id=space_id, user=request.user).first() if settings.ENTERPRISE else None
    if not owner:
        return reply(request, "capability.dispatch", 404)
    data = fields(request, ("goal", "requestId"))
    if not data or not valid(data["goal"], 160) or not (key := identifier(data["requestId"])):
        return reply(request, "capability.dispatch", 400)
    goal = data["goal"].strip()
    options = route(goal)
    if len(options) == 1:
        status, item = options[0].dispatch(owner, key, goal, lambda: True)
    else:
        status, item = 200, {"reason": "ambiguous" if options else "unsupported"}
    if isinstance(item, Mission):
        return reply(request, "capability.dispatch", status, brief(item), item_id=item.pk, member_id=owner.pk)
    if item and item.get("reason") in REASONS:
        item = {**item, "message": REASONS[item["reason"]]}
    return reply(request, "capability.dispatch", status, item)
