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


def markdown(name, result):
    evidence = result["evidence"]
    first = evidence["first"]
    safe_name = name if re.fullmatch(r"[\w. -]{1,128}", name) else "本次选定的文件"
    lines = ["---", "title: 数字钥匙 BLE 诊断报告", "theme: blueprint", "template: doc", "lang: zh", "---", "",
             "## 首次连接异常", ""]
    if first:
        lines += [f"原始行 L{first['line']} · {first['time']} · {first['label']}。", "",
                  f"判断依据为 {first['detail']}。时间沿用输入日志的时钟。"]
    else:
        lines.append("本次识别范围内没有定位到可引用的连接异常。")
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
              "上表按 SDK 调用点和消息匹配。附录保留 Agent 的逐组规则依据。缺少尝试标识时，不能把相邻记录自动归为同一连接。",
              "", "手机端记录可定位失败阶段。确认当时的广播、无线链路或车端状态，还需同一时段的对应证据。"]
    return "\n".join(lines) + "\n"


def render(draft, agent_html):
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
    return head.replace("<head>", "<head>" + policy, 1) + "<body>" + main[0][:-7] + annex + "</main></body></html>"
