"""Render a private evidence summary using the pinned, offline answer-me-with-html CLI."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2]
SKILL = Path.home() / ".codex/skills/answer-me-with-html/scripts/am.mjs"
BUNDLED = ENGINE / "desktop/report-renderer/am.mjs"


def mobile_sections(mobile):
    parts = ["", "## SDK 业务与连接证据", "",
             "识别平台为 " + "、".join(mobile["platforms"]) + "。行号从原文件第一行起算，保留日志自身的时间精度。"]
    rows = mobile["findings"]
    if not rows:
        parts += ["", "已识别 SDK 记录格式。当前支持的业务回调和返回值在这份文件中没有命中。"]
    wallet = [r for r in rows if r["area"] == "钱包" and r["kind"] in ("异常", "非零返回")]
    if wallet and "HarmonyOS" in mobile["platforms"]:
        parts += ["", "钱包调用记录按原始行排列。"
                  + " → ".join(f"L{r['line']} {r['detail']}" for r in wallet if r["platform"] == "HarmonyOS") + "。"]
    areas = sorted(dict.fromkeys(row["area"] for row in rows), key=lambda area: area != "遥控泊车")
    for area in areas:
        parts += ["", "### " + area, "", "| 观测 | 调用与返回依据 | 首次原始行与时间 | 末次原始行 | 记录数 |",
                  "|---|---|---|---|---|"]
        for row in rows:
            if row["area"] == area:
                parts.append(f"| {row['label']}（{row['kind']}） | {row['detail']} | L{row['line']} · {row['time']} "
                             f"| L{row['lastLine']} | {row['count']} |")
    if mobile["omitted"]:
        parts += ["", f"已列出前 128 类证据，另有 {mobile['omitted']} 条记录属于其他类型。"]
    parts += ["", "发送接口的返回码与泊车回调各自计数。一个操作可能产生多层记录；非零码的具体含义需要对应版本的接口定义。"
              if "HarmonyOS" in mobile["platforms"] else "同一次操作可能产生多层回调。判断错误是否同源，需要请求或连接尝试标识。"]
    return parts


def markdown(name, result, scenario=None):
    evidence = result["evidence"]
    first = evidence["first"]
    safe_name = name if re.fullmatch(r"[\w. -]{1,128}", name) else "本次选定的文件"
    mobile = evidence.get("mobile")
    title = "数字钥匙 SDK 诊断报告" if mobile or (scenario and scenario.get("scene")) else "数字钥匙 BLE 诊断报告"
    lines = ["---", "title: " + title, "theme: blueprint", "template: doc", "lang: zh", "---", "",
             "## 首条匹配的异常或业务中断" if mobile else "## 首次连接异常", ""]
    if scenario:
        from .scene_report import sections
        lines = lines[:-2] + sections(scenario) + lines[-2:]
    if scenario and scenario.get("scene"):
        return "\n".join(lines[:-2] + ["## 文件核对", "", f"{safe_name} · {evidence['lines']} 行。", "",
                f"SHA-256：{result['digest']}", "", "本机已按原始字节重放核对。"]) + "\n"
    if first:
        lines += [f"原始行 L{first['line']} · {first['time']} · {first['label']}。", "",
                  f"判断依据为 {first['detail']}。时间沿用输入日志的时钟。"]
    else:
        lines.append("本次覆盖的 SDK 记录中没有匹配到异常或业务中断。" if mobile else "本次识别范围内没有定位到可引用的连接异常。")
    if mobile:
        lines.extend(mobile_sections(mobile))
    observations = evidence["observations"]
    if observations:
        lines += ["", "## 原始日志证据", "",
                  "每类记录列出第一次出现的位置和全文出现次数。不同层可记录同一次失败，各行计数不可相加作为连接次数。", "",
                  "| 首次原始行 | 日志时间 | 观测 | 判断依据 | 全文记录数 |", "|---|---|---|---|---|"]
        for row in observations:
            lines.append(f"| L{row['line']} | {row['time']} | {row['label']} | {row['detail']} | {row['count']} |")
        observed = {row["label"]: row for row in observations}
        if {"扫描失败", "扫描器超时", "连接池计时器超时"} <= observed.keys():
            lines += ["", "扫描器等待扫描结果超时，与匹配到外设后等待连接超时，发生在不同阶段。"]
        for name in ("外设已连接", "链路已就绪"):
            success = observed.get(name)
            if first and success and success["line"] > first["line"]:
                lines += ["", f"后段 L{success['line']} 已记录「{name}」。文件同时包含失败和成功观测。"]
                break
    lines += ["", "## 分析范围与归属", "", f"{safe_name}，{evidence['lines']} 行，SHA-256 如下。", "",
              f"`{result['digest']}`", "", f"Digital Key 0.5.0 识别 {result['events']} 个事件、{result['sessions']} 个观测分组。"
              "原始字节已重放核对。", "",
              "附录保留 Digital Key 的 BLE 规则与逐组依据。缺少请求或尝试标识时，相邻的接口、钱包和连接错误需分别解释。",
              "", "CIOS 已在原文件上重读核对 SDK 证据。业务中断原因沿用 SDK 回调。确认车辆侧的具体故障需要同一时段的车端记录。"
              if mobile else "手机端记录可定位失败阶段。确认当时的广播、无线链路或车端状态，还需同一时段的对应证据。"]
    return "\n".join(lines) + "\n"


def render(draft, agent_html, nodes=None):
    bundled = BUNDLED.is_file()
    cli = BUNDLED if bundled else SKILL
    node = ENGINE.parent / "runtime/arm64/primary-runtime/dependencies/node/bin/node" if bundled else shutil.which("node")
    if not node or not cli.is_file():
        raise OSError("Missing report renderer")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "config.json").write_text(json.dumps({"colophon": False, "update_check": False}))
        page = root / "result.html"
        subprocess.run([node, cli, "render", "-", "--no-open", "-o", page], cwd=root, input=draft.encode(),
                       env={"HOME": temp, "AM_HOME": temp, "AM_NO_UPDATE_CHECK": "1"},
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=15)
        document = page.read_text(encoding="utf-8")
    # The annex is the wheel's already escaped and replay-checked HTML, never raw SDK text.
    article = re.search(r"<article>(.*?)</article>", agent_html, re.S)
    if not article or "</main>" not in document:
        raise ValueError("Missing report body")
    annex = '<details class="am-panel"><summary>Digital Key 规则与观测分组明细</summary><div class="am-md">' + article[1] + "</div></details>"
    # Keep the standalone export local even when opened outside the desktop iframe.
    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'">"""
    head, body = document.split("<body>", 1)
    main = re.search(r'<main class="am-doc">.*?</main>', body, re.S)
    if not main:
        raise ValueError("Missing rendered overview")
    overview = main[0][:-7]
    timeline = '<ol class="am-timeline am-timeline--v">'
    if timeline in overview:
        # Keep the official renderer’s list, nodes and highlight. Lay out its three fields
        # on the same tracks as the legend, including in the sandboxed and exported views.
        styles = Path(__file__).with_name("replay_timeline.css").read_text(encoding="utf-8")
        head = head.replace("</head>", "<style>" + styles + "</style></head>", 1)
        overview = overview.replace(timeline, '<ol class="am-timeline am-timeline--v cios-replay" aria-label="逐节点回放时间线">')
        overview = overview.replace("<p><strong>标准流程</strong>　<strong>差异或异常</strong>　<strong>实际回放</strong></p>",
                                    '<p class="cios-replay-legend"><strong>标准流程</strong><strong>差异或异常</strong><strong>实际回放</strong></p>')
        for label, kind in (("缺证", "missing"), ("提前停止", "stop"), ("首次偏差 · 提前停止", "stop")):
            overview = overview.replace(f'<span class="am-tl-title">{label}</span>',
                                        f'<span class="am-tl-title {kind}">{label}</span>')
        if nodes:
            from .node_evidence import decorate
            overview = decorate(overview, nodes)
    return head.replace("<head>", "<head>" + policy, 1) + "<body>" + overview + annex + "</main></body></html>"
