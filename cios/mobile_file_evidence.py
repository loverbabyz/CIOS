"""Project typed Android and Harmony SDK records into bounded, private evidence."""
import json
import re


ANDROID = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) [VDIWEF] "
                     r"(ICSBleManager|ICS\w{0,30}CarKeyImpl|ICSHonorWalletICCEKey|IngeekCarKey|"
                     r"DKS_ICSConnector|Hub5TicketRequiredInterceptor|\[CON\]\[ICS\w{1,40}->\w{1,64}\]): ")
HARMONY = re.compile(r"^(?:\d{1,12}: )?(\d{4}/\d\d/\d\d \d{1,2}:\d\d:\d\d:\d{1,3}) "
                     r"[^\w\s\[]{0,4}\[[DIWEF]\]: \[ (\[DK\] RpaClient|@ics\.bluetooth\.device|"
                     r"LegacyCarKeyImpl|WalletKeyImpl|IDKBluetoothClient|getVehicleInfoWithRefresh_3_0|"
                     r"API-EXIT|WALLET-API-EXIT) \] ")
GENERIC = {"API-EXIT", "WALLET-API-EXIT"}


def record(line):
    match = ANDROID.match(line)
    if match:
        clock, tag = match.groups()
        prefix = tag if tag.startswith("[CON]") else "[" + tag + "]"
        payload = line[match.end():]
        if payload.startswith(prefix + " "):
            return "Android", clock, tag, payload[len(prefix) + 1:]
    match = HARMONY.match(line)
    if match:
        return "HarmonyOS", match[1], match[2], line[match.end():]
    return None


def recognized(lines):
    return any(item and item[2] not in GENERIC for item in map(record, lines))


def object_value(value):
    try:
        return json.loads(value)
    except (ValueError, RecursionError):
        return None


def code_value(value):
    return type(value) is int and abs(value) <= 999999999


def android_signals(tag, body):
    if tag == "Hub5TicketRequiredInterceptor" and re.fullmatch(
            r"checkAsyncResponse fail: java\.lang\.IllegalStateException: Expected BEGIN_OBJECT but was BEGIN_ARRAY "
            r"at line \d+ column \d+ path \$\.data", body):
        yield "接口响应", "异常", "响应结构不匹配", "checkAsyncResponse 读取 $.data 时期望对象，实际为数组"
    elif tag.startswith("ICS") and tag.endswith("CarKeyImpl") and body == "key sync fail can not find key":
        yield "钥匙同步", "异常", "同步时找不到钥匙", tag + " 记录 key sync fail can not find key"
    elif tag == "ICSICCECarKeyImpl" and body == "keySync ble not connected":
        yield "连接", "状态", "同步时 BLE 未连接", "keySync 记录 ble not connected"
    elif tag.startswith("[CON][ICS") and tag.endswith("->updateVehicleDidUpdateReport]"):
        match = re.match(r"updateVehicleDidUpdateReport isConnected = false\s+errorCode = (-?\d{1,9})(?:,|$)", body)
        if match and int(match[1]):
            yield "连接", "异常", "连接状态上报", "isConnected=false，errorCode=" + match[1]
    elif tag.startswith("ICS") and tag.endswith("CarKeyImpl"):
        match = re.fullmatch(r"didInvalidateWithError error code = (-?\d{1,9})", body)
        if match and int(match[1]):
            yield "连接", "异常", "连接失效回调", "didInvalidateWithError，code=" + match[1]
        match = re.fullmatch(r"notifyConnectFailed, macAddress = [^,]{1,80}, errorCode = (-?\d{1,9})", body)
        if match and int(match[1]):
            yield "连接", "异常", "连接失败通知", "notifyConnectFailed，errorCode=" + match[1]
    elif tag == "ICSHonorWalletICCEKey":
        match = re.fullmatch(r"onError\[macAddress:[^;]{1,80};errorCode:(-?\d{1,9})\]", body)
        if match and int(match[1]):
            yield "钱包", "异常", "钱包错误回调", "onError，errorCode=" + match[1]


# Quote a business reason only when both its code and the recorded message agree.
PARK_REASONS = {
    10034: ("点击屏幕，可继续泊车！", "等待用户继续"),
    10036: ("蓝牙信号弱,请靠近车辆！", "回调提示蓝牙信号弱"),
    10037: ("车门打开，泊车暂停，请关闭车门后继续泊车！", "回调提示车门打开"),
    10039: ("关联系统故障，请上车接管！", "回调提示关联系统故障"),
    10046: ("挡位被干预，请上车接管！", "回调提示挡位被干预"),
}


def harmony_signals(tag, body):
    if tag == "[DK] RpaClient":
        match = re.match(r"(onParkPause|onParkStop), errorOptions: (\[.*)", body)
        if match:
            options = object_value(match[2])
            if isinstance(options, list):
                for option in options:
                    if not isinstance(option, dict) or not code_value(code := option.get("errorCode")) or not code:
                        continue
                    reason = PARK_REASONS.get(code)
                    detail = f"{match[1]}，errorCode={code}"
                    if reason and option.get("errorMsg") == reason[0]:
                        detail += "，" + reason[1]
                    yield "遥控泊车", "业务状态", "泊车暂停" if match[1] == "onParkPause" else "泊车停止", detail
    elif tag in GENERIC:
        match = re.fullmatch(r"(send|getKey|perform|getConnectionState) result: (\{.*\})", body)
        if match:
            result = object_value(match[2])
            if isinstance(result, dict) and code_value(code := result.get("code")):
                yield ("钱包" if tag == "WALLET-API-EXIT" else "业务接口",
                       "非零返回" if code else "成功返回", match[1] + " 返回", f"{tag} {match[1]}，code={code}")
    elif tag == "getVehicleInfoWithRefresh_3_0" and body == "Not support unHUB server platform":
        yield "钱包", "异常", "车辆信息查询平台不受支持", "getVehicleInfoWithRefresh_3_0 记录 Not support unHUB server platform"
    elif tag == "WalletKeyImpl":
        match = re.fullmatch(r"getKeyType3_0 failed: (-?\d{1,9})", body)
        if match and int(match[1]):
            yield "钱包", "异常", "查询钥匙类型失败", "getKeyType3_0 failed，code=" + match[1]
    elif tag == "LegacyCarKeyImpl":
        match = re.fullmatch(r"enter send result: (-?\d{1,9})", body)
        if match and int(match[1]):
            yield "业务接口", "非零返回", "send 内部返回", "LegacyCarKeyImpl enter send result=" + match[1]
        match = re.fullmatch(r"unknown msgID: (\d{1,5})", body)
        if match:
            yield "协议处理", "异常", "未识别的消息", "LegacyCarKeyImpl 报告 unknown msgID=" + match[1]


def mobile_evidence(source):
    platforms = set()
    records = {}
    rows = {}
    omitted = 0
    with source.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            item = record(line.rstrip("\r\n"))
            if not item:
                continue
            platform, stamp, tag, body = item
            records[platform] = records.get(platform, 0) + 1
            if tag not in GENERIC:
                platforms.add(platform)
            signals = android_signals if platform == "Android" else harmony_signals
            for area, kind, label, detail in signals(tag, body):
                key = (platform, area, kind, label, detail)
                if key not in rows:
                    if len(rows) >= 128:
                        omitted += 1
                        continue
                    rows[key] = dict(platform=platform, area=area, kind=kind, label=label, detail=detail,
                                     line=number, time=stamp, count=0)
                rows[key].update(lastLine=number, lastTime=stamp, count=rows[key]["count"] + 1)
    if not platforms:
        return None
    findings = [row for row in rows.values() if row["platform"] in platforms]
    return {"platforms": sorted(platforms), "records": sum(records[p] for p in platforms),
            "findings": findings, "omitted": omitted}
