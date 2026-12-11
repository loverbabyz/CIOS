"""Match typed BluetoothKit records by their complete SDK callsite and message."""
import re

STAMP = r"\d{4}-\d{2}-\d{2} (?:上午|下午)?\d{1,2}:\d{2}:\d{2}(?:\.\d{1,6})?"
RECORD = re.compile(rf"^\[({STAMP})\]-[^\w\[\]]{{0,4}}\[(?:DEBUG|INFO|WARN|WARNING|ERROR)\]: "
                    r"(.{1,160}?) \[\d+\] (.*)$")
ERROR = r"\[BK\] BKError: internalError\(underlyingError: (?:\w+\.)?"
SIGNALS = [
    ("scan(handler:)", r"\[BK\]\[CALL\] duration: (\d+(?:\.\d+)?)", "开始扫描", "扫描时限 {0} 秒", False),
    ("scan(handler:)", r"\[BK\] scan failed, prefer identifier on next connect", "扫描失败",
     "scan failed，下一次连接优先按标识符查找", True),
    ("toErrorCode(error:)", ERROR + r"BKScanner\.BKError\.timeout\)", "扫描器超时", "BKScanner.BKError.timeout", True),
    ("toErrorCode(error:)", r"\[BK\] BluetoothError: (16|17)", "蓝牙错误 {0}", "BluetoothError {0}", True),
    ("ICS_CVCD", r"\[DK\] ORC: (16), CEC: (4012)", "错误映射 {0} → {1}", "ORC {0}，CEC {1}", True),
    ("ICS_CVCD", r"\[DK\] ORC: (17), CEC: (4013)", "错误映射 {0} → {1}", "ORC {0}，CEC {1}", True),
    ("-[ICSICCEClient _connect:]_block_invoke_2", r"\[BLE\] connection result: (4012|4013)\.",
     "业务返回 {0}", "connection result {0}", True),
    ("handleRetrievedPeripherals(peripherals:)", r"\[BK\]\[CALL\] Matched peripheral: .{1,248}, state: disconnected",
     "按标识符匹配到外设", "匹配时外设状态为 disconnected", False),
    ("connectWithTimeout(_:remotePeripheral:completionHandler:)",
     r"\[BK\]\[CALL\] connectWithTimeout: (\d+(?:\.\d+)?), remotePeripheral: disconnected",
     "发起限时连接", "connectWithTimeout，时限 {0} 秒", False),
    ("toErrorCode(error:)", ERROR + r"BKConnectionPool\.BKError\.timeoutElapsed\)",
     "连接池计时器超时", "BKConnectionPool.BKError.timeoutElapsed", True),
    ("doConnect(peripheral:handler:preferScanAfterIdentifierFailure:)",
     r"\[BK\] identifier connect failed \(code: 17\), prefer scan on next connect",
     "标识符连接失败", "错误 17，下一次优先扫描", True),
    ("succeedConnectionAttempt(_:)", r"\[BK\] .{1,248} connected\.", "外设已连接", "succeedConnectionAttempt 记录 connected", False),
    ("remotePeripheralIsReady(_:)", r"\[BK\]\[CALL\] .{1,248} is ready, wx=[\w-]* rx=[\w-]*",
     "链路已就绪", "remotePeripheralIsReady 返回 is ready", False),
]
BY_CALL = {}
for call, pattern, label, evidence, abnormal in SIGNALS:
    BY_CALL.setdefault(call, []).append((re.compile(pattern), label, evidence, abnormal))


def file_evidence(source, report):
    """Keep only known labels, numeric fields, source line numbers and clocks."""
    rows = {}
    first = None
    if source.suffix == ".log":
        with source.open(encoding="utf-8-sig") as stream:
            for number, line in enumerate(stream, 1):
                match = RECORD.fullmatch(line.rstrip("\r\n"))
                if not match:
                    continue
                stamp, call, body = match.groups()
                for pattern, title, detail, abnormal in BY_CALL.get(call, ()):
                    fields = pattern.fullmatch(body)
                    if fields:
                        label = title.format(*fields.groups())
                        row = rows.setdefault(label, dict(line=number, time=stamp, label=label,
                                              detail=detail.format(*fields.groups()), count=0))
                        row["count"] += 1
                        if abnormal and first is None:
                            first = row
                        break
    # A DKRA rule can cover another platform or an earlier failure than these SDK records.
    for group in report["sessions"]:
        events = {e["raw_log_ref"]: e for e in group["events"]}
        for candidate in group["candidates"]:
            ref = candidate["first_abnormal"]
            number = int(ref[1:])
            if first is None or number < first["line"]:
                event = events[ref]
                stamp = event.get("timestamp_raw") or event.get("timestamp") or ""
                stamp = stamp if re.fullmatch(r"[\d./: T+Z上午下午-]{8,40}", stamp) else "原文时间未识别"
                first = dict(line=number, time=stamp, label="Agent 规则命中", detail=candidate["id"])
    return {"first": first, "observations": list(rows.values()), "lines": report["line_count"]}
