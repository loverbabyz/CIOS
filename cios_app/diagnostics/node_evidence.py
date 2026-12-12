"""Join a replayed physical line to its private input window and versioned source index."""
import base64
import hashlib
import io
import re
from html import escape

from cios.scenario_replay import event
from . import scene_catalog, scene_report


class ReferenceMismatch(ValueError):
    pass


class EvidenceTooLarge(ValueError):
    pass


def source_files(items):
    if not isinstance(items, list) or len(items) > 6:
        raise ValueError()
    files = {}
    for item in items:
        name = scene_catalog.string(item["name"], 120)
        data = base64.b64decode(item["data"], validate=True)
        if name in files or not 0 < len(data) <= 512*1024:
            raise ValueError()
        files[name] = (hashlib.sha256(data).hexdigest(), data)
    return files


def source_lines(index, files):
    excerpts = dict(index.get("excerpts", {}))
    expected = {f["name"]:f["sha256"] for f in index.get("files", [])}
    if any(expected.get(name) != digest for name, (digest, _) in files.items()):
        raise ReferenceMismatch()
    if files:
        refs = {hit["ref"] for hits in index["events"].values() for hit in hits}
        refs.update(ref for code in index["codes"].values() for ref in code["refs"])
        for name, (_, data) in files.items():
            lines = data.decode("utf-8-sig").split("\n")
            for ref in refs:
                filename, number = ref.rsplit(":L", 1)
                if filename == name:
                    excerpts[ref] = scene_catalog.excerpt(lines[int(number)-1].rstrip("\r"))
    return excerpts


def points_for(scenario, evidence):
    scene = scenario.get("scene")
    points = {}
    if scenario.get("attempts"):
        for run in scenario["attempts"]["runs"]:
            first = (run["deviation"] or {}).get("point")
            for n, point in scene_report.timeline_points(run):
                if (first and n == first["line"]) or point["reason"] in ("stop","cancel"):
                    points[n] = point
    elif scene:
        for symbol, group in scenario["groups"].items():
            if row := group.get("firstIssue"):
                points[row["line"]] = dict(row,event=symbol,label=symbol,kind="异常回调")
    else:
        for row in (evidence.get("mobile") or {}).get("findings", []):
            if row["kind"] in ("异常","非零返回","业务状态"):
                points[row["line"]] = row
        if first := evidence.get("first"):
            points[first["line"]] = dict(first,kind="首条异常")
    return dict(sorted(points.items()))


def callsites(symbol, refs, excerpts, raw):
    # A single method can log both entry and return. Match its literal message prefix.
    parsed = event(raw)
    matches = []
    for ref in refs:
        literal = re.search(r'["`](' + re.escape(symbol) + r'(?=[\s,:"`])[^"`$\n]*)', excerpts.get(ref, ""))
        if literal and parsed and parsed[2].startswith(literal[1]):
            matches.append((len(literal[1]), ref))
    if matches:
        best = max(n for n, _ in matches)
        return [ref for n, ref in matches if n == best], True
    return refs, False


def collect(raw, scenario, evidence, files):
    index = (scenario.get("scene") or {}).get("reference", {})
    excerpts = source_lines(index, files)
    points = points_for(scenario, evidence)
    wanted = {i for n in points for i in range(max(n-2,1),n+3)}
    windows = {}
    if wanted:
        with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig", newline=None) as stream:
            for n, line in enumerate(stream, 1):
                if n in wanted:
                    windows[n] = scene_catalog.excerpt(line.removesuffix("\n"))
    nodes = {}
    size = 0
    for n, point in points.items():
        symbol = point.get("event", "")
        refs = [hit["ref"] for hit in index.get("events", {}).get(symbol, [])]
        sites, matched = callsites(symbol, refs, excerpts, windows[n]) if refs else ([], False)
        def cited(ref):
            return (ref, excerpts.get(ref, "旧索引仅保存行号，请在分析时补选同版本 SDK 文件。"))
        codes = []
        for field in point.get("codes", []):
            code = field["code"]
            known = index.get("codes", {}).get(code)
            if known:
                match = {"confirmed":"日志文字与码表一致","code":"按日志数值匹配",
                         "conflict":"日志文字与参考码表冲突，原因待核"}[field["status"]]
                codes.append((f"{code} · {known['symbol']} · {known['meaning']} · {match}",
                              [cited(ref) for ref in known["refs"]]))
            else:
                codes.append((f"{code} · 对应版本缺少唯一码义", []))
        if not codes:
            message = point.get("detail") or "此回调未记录结构化原因码。"
            if point.get("result") is not None:
                message = "调用返回 " + point["result"] + "。本行没有单独的原因码。"
            codes.append((message, []))
        nodes[n] = dict(log=[(i,windows[i]) for i in range(n-2,n+3) if i in windows],
                        version=index.get("version", ""), matched=matched, sites=[cited(ref) for ref in sites], codes=codes)
        size += sum(len(title) + sum(len(ref) + len(text) for ref, text in rows)
                    for title, rows in sections(n, nodes[n]))
        if size > 2_000_000:
            raise EvidenceTooLarge()
    return nodes, points


def observed_timeline(points):
    if not points:
        return ""
    rows = ["", "## 异常观测时间线", "", "按物理行显示各类已识别异常的首次观测。", "",
            "**标准流程**　**差异或异常**　**实际回放**", "", "```timeline v"]
    for n, point in points.items():
        rows.append(f"未绑定按次基线 | {scene_report.plain(point['kind'])} | "
                    f"**{scene_report.plain(point['label'])}** `L{n} · {point['time']}`")
    return "\n".join(rows+["```",""])


def sections(n, node):
    yield "原始日志 · 前后各两行", [(f"L{i}", text) for i,text in node["log"]]
    label = "SDK 源码" + (" · " + node["version"] if node["version"] else "")
    if node["sites"]:
        label += " · 日志语句匹配" if node["matched"] and len(node["sites"]) == 1 else " · 同名候选调用点"
    yield label, node["sites"] or [("", "缺少与此回调匹配的 SDK 源码引用。")]
    for meaning, refs in node["codes"]:
        yield "错误码依据 · " + meaning, refs


def decorate(overview, nodes):
    def expand(match):
        row = match[2]
        anchor = re.search(r'<span class="am-tl-text"><strong>.*?</strong> <code>L(\d+) · ', row)
        if not anchor or (n := int(anchor[1])) not in nodes:
            return match[0]
        parts = []
        for title, lines in sections(n, nodes[n]):
            parts.append("<h4>" + escape(title) + "</h4>")
            for ref, text in lines:
                current = ' class="cited-line"' if ref == f"L{n}" else ""
                parts.append(f'<pre{current}><b>{escape(ref)}</b> <samp>{escape(text)}</samp></pre>')
        return (match[1] + f'<details class="node-evidence"><summary aria-label="查看 L{n} 节点证据">' +
                row + '</summary><div class="node-excerpts">' + "".join(parts) + "</div></details></li>")
    return re.sub(r'(<li class="am-tl-item(?: am-tl-item--hi)?">)(.*?)</li>', expand, overview, flags=re.S)


def markdown(nodes):
    if not nodes:
        return ""
    rows = ["", "## 节点证据原文", ""]
    for n, node in nodes.items():
        rows.extend([f"### L{n}", ""])
        for title, lines in sections(n, node):
            rows.extend([scene_report.plain(title), ""])
            rows.extend("    "+ref+" "+text for ref,text in lines)
            rows.append("")
    return "\n".join(rows)
