"""Compare the recorded findings in two immutable, same-input reports, including 0.8.1 Markdown."""
import re

SECTION = re.compile(r"^## 按次回放\n(.*?)(?=^## |\Z)", re.M | re.S)
RUN = re.compile(r"^### 第 \d+ 段 · L(\d+)–L(\d+)$", re.M)
FINDINGS = ("首个可见偏差：","所选正常步骤按顺序出现。","现有步骤与样本一致，","停止依据：","终点回调：",
            "直到下一段启动未见","到文件末尾未见","取消调用见 L")


def recorded(markdown):
    section = SECTION.search(markdown)
    if not section:
        return {}
    body = section[1]
    headings = list(RUN.finditer(body))
    records = {}
    for i, heading in enumerate(headings):
        stop = headings[i+1].start() if i+1<len(headings) else len(body)
        findings = [s for s in body[heading.end():stop].splitlines() if s.startswith(FINDINGS)]
        if not any(s.startswith(FINDINGS[:3]) for s in findings) or not any(s.startswith(FINDINGS[3:7]) for s in findings):
            continue
        records[int(heading[1])] = (heading[2], findings)
    return records


def brief(record):
    if not record:
        return "未找到对应片段"
    _, findings = record
    details = []
    for line in findings:
        if line.startswith("首个可见偏差："):
            details.append("首偏 " + line.split("：",1)[1].split(" · ")[0])
        elif line.startswith("停止依据："):
            details.append("停止 " + line.split("：",1)[1].split(" · ")[0])
        elif line.startswith("终点回调："):
            details.append("结束 " + line.split("：",1)[1].split(" · ")[0])
        elif line.startswith("取消调用见"):
            details.append(line.split("。确认")[0].rstrip("。"))
        else:
            details.append(line.rstrip("。"))
        codes = [code+(" "+meaning if meaning else "") for code,meaning in
                 re.findall(r"code=(-?\d+)\b(?: · ([^（。·/]{1,160})(?=（))?",line)]
        if codes:
            details[-1] += "（" + "、".join(codes) + "）"
    return " · ".join(details)


def append(markdown, previous, directory, current):
    snapshot = directory / "report.md"
    old = recorded(snapshot.read_text(encoding="utf-8")) if snapshot.is_file() else {}
    new = recorded(markdown)
    parts = ["", "## 前后诊断结论", "",
             f"已核对相同文件 SHA-256。前次为{'草案' if previous.get('draftId') else '已保存流程'} v{previous['sceneRevision']}，"
             f"本次为{'草案' if current.get('draftId') else '已保存流程'} v{current['revision']}。"
             "按片段起始物理行配对，核对首偏、停止或完成、取消返回和缺证边界。", ""]
    if not old or not new:
        return markdown+"\n".join(parts+["至少一份报告缺少可识别的逐段结论，无法判断是否变化。",""])
    parts += ["| 前次结论 | 核对结果 | 本次结论 |","|---|:---:|---|"]
    for start in sorted(old.keys() | new.keys()):
        before, after = old.get(start), new.get(start)
        if not before or not after:
            status = "分段变化"
        elif before == after:
            status = "一致"
        else:
            status = "有变化"
        left, right = brief(before), brief(after)
        if before and after and before!=after and left==right:
            # Preserve the exact changed judgment (e.g. expected node or SDK interpretation).
            left = " / ".join(s for s in before[1] if s not in after[1]) or "截至 L"+before[0]
            right = " / ".join(s for s in after[1] if s not in before[1]) or "截至 L"+after[0]
        parts.append(f"| L{start} · {left} | **{status}** | {right} |")
    if len(old)!=previous.get("attemptCount") or len(new)!=current["attemptCount"]:
        parts += ["","仅核对两份报告实际展开且可识别的片段。"]
    return markdown+"\n".join(parts+[""])
