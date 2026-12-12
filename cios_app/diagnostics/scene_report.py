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
        groups = matches[scene["id"]].copy()
        attempts = groups.pop("$attempts", None)
        report.update(scene=scene, groups=groups, focus=focus, attempts=attempts)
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


def alignment(base, run, labels, ref):
    path = base["path"]
    branches = base["branches"]
    nodes = run["nodes"]
    lines = ["| 标准流程 | 差异或异常 | 实际回放 |","|---|:---:|---|"]
    by_position = {key:[] for key in path}
    # Retain branch evidence beyond the short chronological trail too.
    points = {p["line"]:p for p in run["trail"]}
    for node in nodes.values():
        points[node["first"]["line"]] = node["first"]
    for point in (run["terminal"],run["cancelResult"],(run["deviation"] or {}).get("point")):
        if point:
            points[point["line"]] = point
    for _, point in sorted(points.items()):
        if point["event"] in branches:
            position = point.get("expected") or path[-1]
            if run["partial"] and position==path[0]:
                position = path[-1]
            by_position[position].append(point)
    branch_labels = {"pause":"暂停","resume":"恢复","stop":"提前停止","cancel":"取消调用"}
    def actual(point):
        details = []
        for c in point["codes"]:
            known = ref.get("codes",{}).get(c["code"])
            meaning = " "+plain(known["meaning"]) if known and c["status"] in ("confirmed","code") else ""
            details.append(c["code"]+meaning)
        codes = "、".join(details)
        result = " · 返回 "+point["result"] if point["result"] is not None else ""
        return f"L{point['line']} · {labels[point['event']]}" + (" · 原因码 "+codes if codes else "") + result
    first = (run["deviation"] or {}).get("point",{}).get("line")
    for symbol in path:
        for p in by_position[symbol]:
            role = branches[p["event"]]
            marker = "🟠 首次偏差 · " if p["line"]==first else ("⛔ " if role=="stop" else "↳ ")
            badge = marker + branch_labels[role]
            context = "起点缺失，阶段待核" if run["partial"] else "等待"+labels[symbol]
            lines.append(f"| {context} | **{badge}** | {actual(p)} |")
        node = nodes.get(symbol)
        left = f"{labels[symbol]} · 样本 L{base['anchors'][symbol]}"
        if not node:
            status = "提前停止" if symbol==path[-1] and run["outcome"]=="stop" else "缺证"
            right = "未见此回调"
        elif node["issue"]:
            problem = node["issue"]
            status = {"gap":"前序缺失","repeat":"重复或回退","code":"非零原因码","result":"返回不符"}.get(problem["reason"],"偏差")
            if problem["point"]["line"]==first:
                status = "🟠 首次偏差 · "+status
            right = actual(problem["point"])
        else:
            status, right = "✓ 对齐", actual(node["first"])
        lines.append(f"| {left} | **{status}** | {right} |")
    return lines + [""]


def attempt_sections(scene, comparison, ref):
    base = scene["baseline"]
    labels = {s["event"]:plain(s["label"]) for s in scene["steps"]}
    path = " → ".join(labels[k] for k in base["path"])
    sample = base["sample"]
    verification = "待成员确认的草案预览" if scene.get("draftId") else "已确认的标准流程"
    sample_type = "合成正常样本" if sample["kind"]=="synthetic" else "成员提供的正常样本"
    parts = ["## 按次回放", "", f"{verification} · {sample_type} {plain(sample['name'])}。", "",
             f"对照路径：{path}。样本原始行：" + " → ".join("L"+str(base["anchors"][k]) for k in base["path"])+"。",
             "", f"共识别 {comparison['total']} 段。按同一模块内的起点和终点分段；缺起点或终点时保留片段。"
             "这些是日志边界，跨设备或并发操作仍需尝试标识。", ""]
    checked = base.get("check")
    if checked:
        sample = checked["sample"]
        parts += ["补充核对样本："+plain(sample["name"])+"（"+("成员提供的真实日志" if sample["kind"]=="normal" else "合成验收样本")+"） · "+plain(checked["version"])+"。",
                  "", "成员提供的版本依据："+plain(checked["basis"])+"。", "", "样本 SHA-256 · "+sample["digest"], ""]
        names = {"verified":"已验证","observed":"已观测，完整链待证","conflict":"不符","branch":"观测到分支"}
        parts += ["| 草案步骤 | 样本核对 | SDK 源码 |","|---|:---:|---|"]
        for step in scene["steps"]:
            key=step["event"]
            item=checked["nodes"].get(key)
            status=names[item["status"]]+" · L"+str(item["line"]) if item else "缺少日志证据"
            refs="、".join(plain(v["ref"]) for v in ref["events"].get(key,[]))
            parts.append(f"| {labels[key]} | {status} | {refs} |")
        parts.append("")
    elif sample["kind"]=="synthetic":
        parts += ["尚待补充同版本真实正常日志。左栏依据合成样本，右栏引用本次上传的原文件。",""]
    parts += ["### 标准流程与实际回放",""]
    reason_names = {"pause":"出现暂停分支","resume":"出现恢复分支","stop":"提前停止","cancel":"出现取消调用",
                    "gap":"缺少前序观测","repeat":"步骤重复或顺序回退","code":"出现非零原因码","result":"返回值与正常样本不符或缺失"}
    for a in comparison["runs"]:
        start = a["start"]
        parts += [f"### 第 {a['index']} 段 · L{start['line']}–L{a['last']['line']}", "",
                  ("采集从流程中途开始，起点缺失。以下为最早可见偏差。" if a["partial"] else
                   f"从 L{start['line']} 的{labels[start['event']]}开始。"), ""]
        parts.extend(alignment(base,a,labels,ref))
        if dev := a["deviation"]:
            point=dev["point"]
            expected=labels.get(dev["expected"],"正常终点")
            parts.append(f"首个可见偏差：L{point['line']} · {point['time']} · {labels[point['event']]}。"
                         f"{reason_names[dev['reason']]}，对照步骤为「{expected}」。{evidence_text(point,ref)}。")
        elif a["outcome"]=="complete":
            parts.append("所选正常步骤按顺序出现。")
        else:
            parts.append("现有步骤与样本一致，后续证据不足以确定首次偏差。")
        end = a["terminal"]
        if a["outcome"]=="stop":
            parts += ["", f"停止依据：L{end['line']} · {end['time']} · {end['event']} · {evidence_text(end,ref)}。"]
        elif end:
            parts += ["", f"终点回调：L{end['line']} · {end['event']} · {evidence_text(end,ref)}。"]
        else:
            bound = "到文件末尾" if a["outcome"]=="eof" else "直到下一段启动"
            parts += ["",bound+"未见停止或完成回调。"]
        if a["cancel"]:
            msg=f"取消调用见 L{a['cancel']['line']}。"
            if a["cancelResult"]:
                cr=a["cancelResult"];msg+=f"L{cr['line']} 记录调用返回 {cr['result']}。"
            parts += ["",msg+"确认车辆最终状态仍需对应的车端记录。"]
        parts += ["", "步骤轨迹："+" → ".join(f"L{r['line']} {labels[r['event']]}" for r in a["trail"])+"。",""]
        if a["count"]>len(a["trail"]):
            parts += ["轨迹仅展开前 24 条，偏差和终点按完整片段计算。",""]
    if comparison["total"]>len(comparison["runs"]):
        parts += ["报告仅展开前 128 段。",""]
    return parts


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
    version = f"待确认草案，基于 v{s['revision']}" if s.get("draftId") else f"流程版本 {s['revision']}"
    parts += [f"匹配场景为 **{plain(s['name'])}**（{version}）。平台 {s['platform']}，模块 {plain(s['module'])}。"
              f" 分析工具为 {plain(s['agent'])}。", ""]
    if report["model"]:
        parts += ["问题匹配模型：" + plain(report["model"]) + "。", ""]
    if report.get("attempts"):
        parts.extend(attempt_sections(s, report["attempts"], ref))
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
    parts += ["## 调用点索引" if report.get("attempts") else "## 标准流程与实际回放", "",
              "| 标准步骤与调用点 | 核对状态 | 实际观测 |", "|---|:---:|---|"]
    timeline = []
    for step in s["steps"]:
        item = groups.get(step["event"], {"count":0, "rows":[]})
        first = "L"+str(item["rows"][0]["line"]) if item["count"] else "未观测"
        status = "已观测" if item["count"] else "缺少记录"
        parts.append(f"| {plain(step['label'])} · {step['event']} | **{status}** | {item['count']} 条 · {first} |")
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
        if report.get("attempts"):
            result["attemptCount"] = report["attempts"]["total"]
        result.update(sceneId=scene["id"], sceneName=scene["name"], sceneRevision=scene["revision"],
                      focus=report["focus"]["event"] if report["focus"] else "",
                      steps={s["event"]:report["groups"].get(s["event"], {}).get("count", 0) for s in scene["steps"]})
    return result
