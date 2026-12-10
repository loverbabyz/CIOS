"""Answers from currently authorized, signed enterprise retests."""
import hashlib
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cios import local_model
from cios.api import endpoint, fields, reply
from cios_app.diagnostics.diagnostic_retests import current_baseline, shared_result
from cios_app.collaboration.missions import assemble, for_member
from cios_app.spaces.sharing import active_members


RULE_ID = r"DKRA-[A-Z0-9]+(?:-[A-Z0-9]+)*"


def question_intent(question, member=None):
    # A change in sampled events cannot establish a physical repair or a root cause.
    if re.search(r"根因|根本原因|修好|修复了吗|是否修复|已[经]?修复|是否恢复|恢复正常|故障消除|故障排除了吗", question):
        return "unsupported"
    if re.search(r"事件|会话", question) and re.search(r"多少|几[个条次]|总数|数量", question):
        return "counts"
    route = local_model.selected(member.user_id) if member else local_model.OFFLINE
    return route.infer("case-question", {"question": question}, lambda: active_members().filter(pk=member.pk).exists())


def membership(request, space_id):
    if settings.ENTERPRISE:
        return active_members().filter(workspace_id=space_id, user=request.user).first()
    return None


def candidates(member):
    now = timezone.now()
    return for_member(member).filter(retest__isnull=False, closed=False, expires_at__gt=now,
        accepted_at__isnull=False, diagnostic_component__isnull=False, retest__baseline__closed=False,
        retest__baseline__expires_at__gt=now).select_related("retest", "diagnostic_component").order_by("-accepted_at", "pk")


def case_data(mission, member):
    current = assemble(mission, member)
    if not current.get("receipt"):
        return None
    link = mission.retest
    prior = current_baseline(mission, member, link)
    if not prior:
        return None
    decision = prior["decision"]
    task = decision.get("task")
    result = task["result"] if task else decision["parallel"]["review"]["summary"]
    version = f'{mission.pk}/{link.baseline_version}/{current["receipt"]["version"]}'
    return {"mission": mission.pk, "baseline": link.baseline_id, "title": prior["title"],
            "citation": hashlib.sha256(version.encode()).hexdigest(), "acceptedAt": mission.accepted_at,
            "before": shared_result(prior), "after": shared_result(current),
            "proposal": decision["proposal"], "result": result}


def answer(case, intent, rule):
    before, after = case["before"], case["after"]
    if rule:
        levels = [dict(re.findall(f"({RULE_ID})（(L[0-9])）", side["findings"])).get(rule) for side in (before, after)]
        if not any(levels):
            return None
    if intent == "action":
        return f'会签行动：{case["proposal"]}\n验收结果：{case["result"]}'
    if intent == "counts":
        return (f'行动前 {before["eventCount"]} 个事件、{before["sessionCount"]} 个会话；'
                f'复测 {after["eventCount"]} 个事件、{after["sessionCount"]} 个会话。')
    if rule:
        first, second = [f"匹配（{level}）" if level else "未匹配" for level in levels]
        return f"{rule} 行动前{first}，复测{second}。"
    return f'行动前 · {before["findings"]}\n复测 · {after["findings"]}'


@endpoint("case.search", ["POST"])
def search(request, space_id):
    member = membership(request, space_id)
    if not member:
        return reply(request, "case.search", 404)
    data = fields(request, ("question",))
    if not data or not local_model.valid(data["question"], 160):
        return reply(request, "case.search", 400)
    question = data["question"].strip()
    codes = re.findall(r"(?<![A-Z0-9_-])DKRA[A-Z0-9_-]*", question.upper(), re.ASCII)
    if len(set(codes)) > 1 or any(not re.fullmatch(RULE_ID, c) or len(c) > 37 for c in codes):
        return reply(request, "case.search", 400)
    rule = codes[0] if codes else ""
    try:
        intent = question_intent(question, member)
    except local_model.ModelError as error:
        return reply(request, "case.search", error.status)
    with transaction.atomic():
        if membership(request, space_id) != member:
            return reply(request, "case.search", 404)
        items = []
        if intent != "unsupported":
            for mission in candidates(member).iterator(chunk_size=25):
                case = case_data(mission, member)
                if case and (text := answer(case, intent, rule)) is not None:
                    items.append({**{k: case[k] for k in ("mission", "citation", "title", "acceptedAt")}, "answer": text})
                    if len(items) == 5:
                        break
        return reply(request, "case.search", 200, {"intent": intent, "rule": rule, "cases": items}, member_id=member.pk)


@endpoint("case.source", ["GET"])
@transaction.atomic
def source(request, space_id, item_id, citation):
    member = membership(request, space_id)
    mission = candidates(member).filter(pk=item_id).first() if member else None
    case = case_data(mission, member) if mission else None
    if not case or case["citation"] != citation:
        return reply(request, "case.source", 404)
    return reply(request, "case.source", 200, case, member_id=member.pk, report_version=citation)
