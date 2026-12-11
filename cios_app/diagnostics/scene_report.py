"""Select the question's focus from observed scenes, then cite only replayed facts."""
import re
from collections import Counter

from cios import local_model


def select(question, flows, matches, user, allowed):
    available = [s for s in flows if s["id"] in matches]
    msg = ""
    model = ""
    focus = None
    scene = None
    if question and available:
        options = {}
        lookup = {}
        for i, s in enumerate(available, 1):
            for j, step in enumerate(s["steps"], 1):
                k = f"S{i}_{j}"
                options[k] = s["name"] + " · " + step["label"] + " · " + step["event"]
                lookup[k] = (s, step)
        try:
            route = local_model.selected(user.pk)
            # The upload surface is explicitly local-only, including the question and scene names.
            if route.dsh:
                route = local_model.OFFLINE
            choice = route.infer("file-focus", {"question":question, "options":options}, authorized=allowed)
            model = route.name
            if choice in lookup:
                scene, focus = lookup[choice]
            else:
                msg = "问题未能匹配已识别场景中的标准步骤。"
        except local_model.ModelError:
            msg = "本地模型未能完成问题匹配。保留已识别的回放，不推断提问意图。"
    elif question:
        msg = "文件中未发现已启用场景的调用点。需要对应平台、模块和调用点的标准流程或更多日志。"
    if not scene and len(available) == 1:
        scene = available[0]
    if not scene and len(available) > 1:
        msg = msg or "同一文件命中多个场景，请描述遇到的问题以选择对应步骤。"
    report = dict(question=question, model=model, note=msg, candidates=[s["name"] for s in available])
    if scene:
        report.update(scene=scene, groups=matches[scene["id"]], focus=focus)
    return report


def plain(value):
    # Keep user-supplied and indexed source text literal in Markdown, including tables.
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@/ -]*", str(value)):
        return str(value)
    return str(value).translate(str.maketrans({c:chr(ord(c) + 65248) for c in '<>&|`[]*_#!\\~'})).replace("\n", " ")


def evidence_text(row, ref):
    details = []
    for field in row["codes"]:
        code = field["code"]
        known = ref.get("codes", {}).get(code)
        text = "code=" + code
        if known and field["status"] in ("confirmed","code"):
            text += " · " + plain(known["meaning"]) + "（" + plain(known["symbol"]) + "）"
            text += " · " + "、".join(plain(x) for x in known["refs"])
        elif field["status"] == "conflict":
            text += " · 日志消息与参考码表冲突，释义待核"
        else:
            text += " · 本版参考索引缺少唯一码义"
        details.append(text)
    if row["result"] is not None:
        details.append("result=" + row["result"])
    return " / ".join(details) or "已记录回调，无可核对的结构化原因码"


def sections(report):
    parts = ["## 问题与场景", ""]
    if report["question"]:
        parts += ["你的问题是「" + plain(report["question"]) + "」。", ""]
    if report["note"]:
        parts += [report["note"], ""]
    s = report.get("scene")
    if not s:
        return parts + ["命中场景：" + ("、".join(map(plain, report["candidates"])) or "无"), ""]
    ref = s.get("reference", {})
    groups = report["groups"]
    focus = report["focus"]
    parts += [f"匹配场景为 **{plain(s['name'])}**（流程版本 {s['revision']}）。平台 {s['platform']}，模块 {plain(s['module'])}。"
              f" 分析工具为 {plain(s['agent'])}。", ""]
    if report["model"]:
        parts += ["问题匹配模型：" + plain(report["model"]) + "。", ""]
    if focus:
        group = groups.get(focus["event"], {"count":0, "rows":[]})
        parts += ["## " + plain(focus["label"]) + "的直接证据", "",
                  f"原文件中有 {group['count']} 条 {focus['event']} 记录。", ""]
        reasons = Counter(field["code"] for row in group["rows"] for field in row["codes"]
                          if field["status"] == "confirmed")
        if reasons:
            parts += ["日志中的原因码和文字均与参考源码一致：" + "；".join(
                f"{plain(ref['codes'][code]['meaning'])}（{code}，展示记录中 {count} 条）"
                for code, count in reasons.items()) + "。", ""]
        for row in group["rows"]:
            parts.append(f"- L{row['line']} · {row['time']} · {evidence_text(row, ref)}")
        if not group["count"]:
            parts.append("缺少该步骤的回调记录，当前文件无法回答该步骤的原因。")
        parts.append("")
    parts += ["## 标准流程与实际回放", "", "标准流程按配置顺序列出。回调可能重复，暂停、恢复与不同终点按分支出现。", "",
              "| 标准步骤 | SDK 调用点 | 记录数 | 首次物理行 |", "|---|---|---|---|"]
    timeline = []
    for step in s["steps"]:
        item = groups.get(step["event"], {"count":0, "rows":[]})
        first = "L"+str(item["rows"][0]["line"]) if item["count"] else "未观测"
        parts.append(f"| {plain(step['label'])} | {step['event']} | {item['count']} | {first} |")
        timeline.extend((r["line"],r,step) for r in item["rows"])
    parts += ["", "### 按原始行回放", "", "| 原始行 | 日志时间 | 步骤 | 判断依据 |", "|---|---|---|---|"]
    for n, row, step in sorted(timeline, key=lambda item:item[0]):
        parts.append(f"| L{n} | {row['time']} | {plain(step['label'])} | {evidence_text(row,ref)} |")
    if any(g["count"] > len(g["rows"]) for g in groups.values()):
        parts += ["", "每步最多展示前 32 条，记录数覆盖全文件。"]
    parts += ["", "## SDK 源码与错误码依据", ""]
    if ref:
        parts += ["参考版本：" + plain(ref["version"]) + "。", ""]
        for step in s["steps"]:
            refs = ref["events"].get(step["event"], [])
            if refs:
                parts.append("- " + step["event"] + " 的日志调用点：" + "、".join(plain(i["ref"]) for i in refs))
        parts += ["", "输入源码文件及 SHA-256", ""]
        parts += [f"- {plain(f['name'])} · {f['sha256']}" for f in ref["files"]]
    else:
        parts.append("此场景尚未绑定 SDK 参考源码和错误码表。")
    parts += ["", "## 还缺的证据", "", plain(s["missing"]),
              "", "要将参考源码确认为现场实现，仍需核对手机安装包的构建标识与对应提交。"
              "回调次数按原始行统计，跨行归为同一次业务尝试还需会话标识。", ""]
    return parts


def summary(report):
    scene = report.get("scene")
    result = {"question":report["question"], "matchNote":report["note"]}
    if scene:
        focus = report["focus"]
        focus_rows = report["groups"].get(focus["event"], {}).get("rows", []) if focus else []
        if focus_rows:
            result["focusFirst"] = {k:focus_rows[0][k] for k in ("line", "time")}
        result.update(sceneId=scene["id"], sceneName=scene["name"], sceneRevision=scene["revision"],
                      focus=report["focus"]["event"] if report["focus"] else "",
                      steps={s["event"]:report["groups"].get(s["event"], {}).get("count", 0) for s in scene["steps"]})
    return result
