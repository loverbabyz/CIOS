"""Only a live, authenticated desktop seat can open a goal-writing conversation."""
import hashlib
import json
import os
import re
import uuid
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import get_user
from django.contrib.sessions.backends.db import SessionStore
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import local_model
from .api import endpoint, fields, reply
from .diagnostic_agents import dispatch_goal
from .diagnostic_goals import supported_goal
from .missions import ACTION_LABELS, assemble, for_member, next_action
from .models import AuditEvent, Mission
from .planning import assign_steps
from .sharing import active_members, identifier


def send_to_host(event):
    os.write(1, (json.dumps(event, ensure_ascii=False) + "\n").encode())


def cache_key(chat):
    return f"desktop-chat:{settings.CIOS_TRUST_DOMAIN}:{chat}"


@endpoint("chat.open", ["POST"])
def open_chat(request, space_id):
    if not settings.CIOS_NATIVE_CHAT:
        return reply(request, "chat.open", 404)
    data = fields(request, (), optional=("mission",))
    if data is None or ("mission" in data and not identifier(data["mission"])):
        return reply(request, "chat.open", 400)
    team = active_members().filter(workspace_id=space_id)
    owner = team.filter(user=request.user).first()
    if not owner:
        return reply(request, "chat.open", 404)
    tracking = "mission" in data
    target = identifier(data["mission"]) if tracking else uuid.uuid4()
    if tracking and not for_member(owner).filter(pk=target).exists():
        return reply(request, "chat.open", 404)
    if not tracking and not team.exclude(pk=owner.pk).exists():
        return reply(request, "chat.open", 409)
    chat = uuid.uuid4()
    cache.set(cache_key(chat), (request.session.session_key, owner.pk, target, tracking), timeout=settings.SESSION_COOKIE_AGE)
    send_to_host({"openChat": str(chat), "tracking": tracking})
    return reply(request, "chat.open", 201, {"chat": str(chat)}, member_id=owner.pk,
                 item_id=target if tracking else None)


def active_owner(binding):
    if not binding:
        return None
    key, member = binding[:2]
    user = get_user(SimpleNamespace(session=SessionStore(session_key=key)))
    if user.is_authenticated:
        return active_members().filter(pk=member, user=user).first()
    return None


def progress_summary(mission, member):
    info = assemble(mission, member, content=False)
    if info["state"] != "open":
        return "目标已关闭。" if info["state"] == "closed" else "目标已到期。"
    counts = info["counts"]
    result = [f"已完成 {counts['ready']} / {sum(counts.values())} 个席位，待提交 {counts['pending']}，"
              f"有阻碍 {counts['blocked']}，已失效 {counts['unavailable']}。"]
    if mission.plan_digest:
        phases = Counter(row.get("phase") for row in info["participants"])
        labels = {"pending": "待授权", "approved": "已授权", "running": "执行中", "done": "待本人复核",
                  "changes": "待补正", "paused": "已暂停", "shared": "已分享"}
        stages = [f"{label} {phases[phase]}" for phase, label in labels.items() if phases[phase]]
        if stages:
            result.append("成员分工：" + "，".join(stages) + "。")
    agents = info.get("diagnosis", {}).get("agents")
    if agents:
        result.append({"awaiting": "正在等待本次日志授权或验证结果。", "verified": "验证 Agent 已独立核对证据。",
                       "unavailable": "本轮证据已失效。", "mismatch": "证据核对未通过，等待补证。"}[agents["status"]])
    receipt = info["receipt"]
    if receipt:
        label = "会签版本" if "reviewers" in receipt else "签收版本"
        result.append(f"当前{label} {receipt['version']}")
    else:
        result.append("当前没有有效签收回执。")
    action = next_action(mission, member, info)
    result.append(f"你在工作台的下一步是「{ACTION_LABELS[action]}」。" if action else "你当前没有待处理事项。")
    return "\n\n".join(result)


def dispatch(chat, message, goal, cancelled):
    """Called only by the parent pipe. Take no member, workspace, operation or evidence from chat."""
    binding = cache.get(cache_key(chat))
    owner = active_owner(binding)

    def record(status, text, mission=None, *, event="chat.dispatch"):
        AuditEvent.objects.create(actor_id=owner.user_id if owner else None, method="SYSTEM", action=event,
                                  status=status, member_ref=owner.pk if owner else None,
                                  space_ref=owner.workspace_id if owner else None, item_ref=mission.pk if mission else None)
        return text

    expired = "请登录工作台，从目标所属空间重新打开原生协作对话。"
    if not owner:
        return record(403, expired, event="chat.progress" if binding and binding[3] else "chat.dispatch")
    if not local_model.valid(goal, 160):
        return record(400, "请用 1 至 160 个字描述一个协作目标。")
    goal = goal.strip()
    key = uuid.uuid5(chat, str(message))
    target, tracking = binding[2:]

    def authorized():
        return not cancelled.is_set() and active_owner(cache.get(cache_key(chat))) == owner

    def participants():
        peers = active_members().filter(workspace_id=owner.workspace_id).exclude(pk=owner.pk)
        return [owner.pk, *peers.order_by("accepted_at", "pk").values_list("pk", flat=True)[:3]]

    def receipt(mission, status):
        if mission.title != goal:
            return record(409, "消息已用于另一个目标，请重新发送。")
        count = mission.seats.count()
        if mission.diagnostic_component_id:
            plan = ["分析员授权指定日志后，分析 Agent 调用 Digital Key 0.5.0。",
                    "验证 Agent 独立核对证据并复算。", "复核人签收报告。"]
        else:
            # Only newly assigned tasks may enter chat; even on replay never read grants or results.
            rows = mission.seats.order_by("pk").values_list("member_id", "agent_step__task")
            plan = []
            for index, (member, task) in enumerate(rows, 1):
                label = "发起人" if member == owner.pk else f"成员 {index}"
                summary = task if len(task) <= 100 else task[:99] + "…"
                plan.append(f"{label} · {summary}")
        lines = [f"已分发至 {count} 位成员的工作台。", *[f"- {step}" for step in plan],
                 "可继续问“进展如何”或“签收了吗”。成员在「CIOS 工作台」查看分工并授权。"]
        return record(status, "\n\n".join(lines), mission)

    with transaction.atomic():
        if not authorized():
            return record(409, "登录、成员或发送状态已变化，请从工作台重新发起。", event="chat.progress")
        current = for_member(owner).filter(pk=target).first()
        if current:
            if not tracking and current.request_key == key and current.title != goal:
                return record(409, "消息已用于另一个目标，请重新发送。")
            if not tracking and current.request_key == key and not current.closed and current.expires_at > timezone.now():
                return receipt(current, 200)
            return record(200, progress_summary(current, owner), current, event="chat.progress")
        if tracking or Mission.objects.filter(pk=target).exists():
            return record(404, "当前目标不可用，请返回工作台。", event="chat.progress")
        if re.fullmatch(r"(?:请问|看看|查看)?(?:现在|当前|目标|任务|报告)?(?:进展如何|进度如何|进度|进展|"
                        r"签收了吗|是否已签收|轮到谁了|我该做什么|我的下一步)[？?。！! ]*", goal):
            return record(200, "这条对话还没有目标。请先描述要协作完成的事，或从已有报告打开进度对话。",
                          event="chat.progress")
    if settings.ENTERPRISE and supported_goal(goal):
        status, item = dispatch_goal(owner, key, goal, authorized, mission_id=target)
        if isinstance(item, Mission):
            return receipt(item, status)
        reason = item.get("reason") if item else None
        return record(status, {"unavailable": "请先在企业域登记 Digital Key。",
                               "no-analyst": "当前空间缺少有 Digital Key 调用许可的分析员。",
                               "unsupported": "该目标超出了 Digital Key 的日志诊断范围。"}
                      .get(reason, expired if status == 404 else "诊断计划暂未发布，请稍后重试。"))
    seats = participants()
    if len(seats) < 2:
        return record(409, "协作空间还需要一位已加入的成员。")
    try:
        steps = local_model.infer("plan", {"goal": goal, "members": len(seats)})
    except local_model.ModelError as error:
        return record(error.status, "本机模型暂时无法完成拆解，请稍后重试。")
    with transaction.atomic():
        if not authorized() or participants() != seats:
            return record(409, "登录、成员或发送状态已变化，请从工作台重新发起。")
        if item := for_member(owner).filter(pk=target).first():
            return receipt(item, 200) if item.request_key == key else record(409, "本对话已关联一个目标。")
        digest = hashlib.sha256(json.dumps([str(key), goal, steps, list(map(str, seats))],
                                           ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        mission = Mission.objects.create(pk=target, creator=owner, request_key=key, title=goal, plan_digest=digest,
                                         model_name=local_model.MODEL, model_digest=local_model.DIGEST,
                                         expires_at=timezone.now() + timedelta(days=7))
        assign_steps(mission, seats, steps)
        return receipt(mission, 201)
