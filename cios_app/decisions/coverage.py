"""Account for the signed proposal before a parallel draft can be published."""
import os
import re
import unicodedata

from cios import local_model


def normalized(text):
    return re.sub(r"[\W_的]+", "", unicodedata.normalize("NFKC", text).casefold())


def item_key(text):
    return re.sub(r"^(?:请)?分别", "", normalized(text))


def subject_phrase(text):
    return re.sub(r"^(?:请|应当|需要|必须)?(?:统计|检查|核查|核对|清点|整理|汇总|计算|提交|登记|记录|收集|审核|确认)",
                  "", text) or text


def workflow_covers(source, steps):
    """Credit only guarantees that the published parallel-task state machine enforces."""
    clause = normalized(source)
    if re.fullmatch(r"(?:全部提交后)?(?:再)?(?:由)?发起人(?:统一)?汇总(?:验收|结果|各项结果)?", clause):
        return True
    if re.fullmatch(r"(?:每份清单|每个子任务|各子任务|各成员)(?:由不同成员)?(?:独立|分别)(?:核对(?:并|和))?提交(?:结果)?", clause):
        return True
    counted = re.fullmatch(r"提交([两二三四234])份独立(计数)?结果", clause)
    if counted:
        amount = {"两": 2, "二": 2, "三": 3, "四": 4}.get(counted[1], counted[1])
        return int(amount) == len(steps) and (not counted[2] or all(
            re.search(r"条数|计数|数量", s["task"] + s["criterion"]) for s in steps))
    return False


def source_items(proposal):
    """Keep the original clauses. Enumerated deliverables get separate, source-bound rows."""
    items = []
    proposal = re.sub(r"(^|[\s。；;])(?:[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十\d]+(?:[、）)]|\.(?!\d)))\s*", r"\1", proposal)
    for sentence in re.split(r"[。；;！？!?\n]+|(?<=\w)\.\s+", proposal):
        for clause in re.split(r"，|(?<!\d),|,(?!\d)", sentence):
            clause = clause.strip()
            if not clause:
                continue
            context = ""
            body = clause
            if ("、" in clause or "分别" in clause) and re.search(r"[:：]", clause):
                context, body = re.split(r"[:：]", clause, maxsplit=1)
                if not re.fullmatch(r"(?:[共计一二两三四五六七八九十\d]+项)?(?:请)?(?:分别)?(?:统计|核对|检查|处理|如下|包括|涉及|清单|项目)", context.strip()):
                    items.append({"source": context.strip(), "anchor": "", "group": None})
            parts = [s.strip() for s in body.split("、") if s.strip()]
            if parts and ("、" in body or "分别" in clause):
                parts[-1:] = [p.strip() for p in re.split(r"以及|和|与", parts[-1]) if p.strip()]
            if len(parts) < 2:
                items.append({"source": clause, "anchor": "", "group": None})
                continue
            group = len(items)
            keys = [item_key(p) for p in parts]
            start = os.path.commonprefix(keys)
            ends = os.path.commonprefix([p[len(start):][::-1] for p in keys])
            for source, key in zip(parts, keys):
                core = key[len(start):len(key)-len(ends)]
                anchor = core if len(core) >= 2 else key
                items.append({"source": source, "context": context, "anchor": anchor, "group": group})
    return items


def audit(proposal, steps, route=local_model.OFFLINE, authorized=None):
    items = source_items(proposal)
    if not items:
        raise local_model.ModelError()
    numbers = "零一二三四"
    flow = f"各子任务由不同成员独立核对并分别提交，共{numbers[len(steps)]}份结果。全部提交后由发起人汇总验收。"
    choices = {str(i): s["task"] + " ｜ " + s["criterion"] for i, s in enumerate(steps, 1)}
    separate = re.search(r"(每[项份类个种]|各[项份类自]).{0,14}(独立|单独|分别)|分别.{0,6}提交|份独立的?.{0,6}结果", proposal)
    result = []
    claimed = set()
    for offset in range(0, len(items), 8):
        chunk = items[offset:offset+8]
        checks = {str(i): item["source"] for i, item in enumerate(chunk, 1)}
        targets = route.infer("coverage", {"proposal": proposal, "requirements": checks, "steps": choices, "workflow": flow}, authorized)
        for i, item in enumerate(chunk, 1):
            target = targets[str(i)]
            anchor = item["anchor"]
            key = item_key(item["source"])
            matches = [str(n) for n, s in enumerate(steps, 1)
                       if key and any(key in normalized(v) for v in s.values())]
            if workflow_covers(item["source"], steps):
                target = "flow"
            elif matches:
                available = [ref for ref in matches if not separate or (item["group"], ref) not in claimed]
                candidates = available or matches
                target = target if target in candidates else candidates[0]
            elif target == "flow":
                target = "missing"
            evidence = flow if target == "flow" else choices.get(target, "")
            reason = ""
            if not evidence:
                reason = "草案缺少对应的执行内容或验收标准"
            elif anchor and (target == "flow" or anchor not in normalized(evidence)):
                reason = "子任务中没有可核对的原文对象"
            elif target != "flow" and not matches and subject_phrase(key) not in normalized(evidence):
                reason = "无法核实这项原文要求，请在执行内容或验收标准写明"
            elif target != "flow" and excluded(anchor or subject_phrase(key), evidence):
                reason = "子任务排除了该事项"
            elif not set(re.findall(r"\d+(?:\.\d+)?", item["source"])) <= set(re.findall(r"\d+(?:\.\d+)?", evidence + (str(len(steps)) if target == "flow" else ""))):
                reason = "草案依据未保留原文数值"
            elif separate and item["group"] is not None and (item["group"], target) in claimed:
                reason = "原议案要求独立提交，此项尚无独立子任务"
            if not reason and item["group"] is not None:
                claimed.add((item["group"], target))
            result.append({"source": item["source"], "context": item.get("context", ""), "target": None if reason else target,
                           "evidence": "" if reason else evidence, "reason": reason})
    return result


def excluded(subject, evidence):
    skip = r"(?:无需|无须|不要|不必|不再|不予|暂缓|排除|忽略|跳过|不(?:统计|核对|处理|含|包括|提交))"
    obj = re.escape(subject)
    for part in evidence.split(" ｜ "):
        if re.search(skip + r".{0,5}" + obj + "|" + obj + r"(?:登记条数|登记|条数|此次|本次|暂时)?" + skip, normalized(part)):
            return True
    return False
