"""Replay declarative event signatures against physical SDK records. No user regex or code."""
import json
import re

if __package__:
    from .attempt_replay import Attempts
else:  # loaded by the isolated file worker
    from attempt_replay import Attempts

HARMONY = re.compile(r"^(?:\d{1,12}: )?(\d{4}/\d\d/\d\d \d{1,2}:\d\d:\d\d:\d{1,3}) [^\w\s\[]{0,4}\[[DIWETF]\]: \[ (.{1,80}?) \] (.+)")
ANDROID = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) [VDIWEF] ([^:]{1,80}): (.+)")
SYMBOL = re.compile(r"([A-Za-z_]\w{0,63})(?=[\s,:(]|$)")


def event(line):
    match = HARMONY.match(line)
    if match:
        platform = "HarmonyOS"
    else:
        match = ANDROID.match(line)
        if not match:
            return None
        platform = "Android"
    stamp, module, body = match.groups()
    if platform == "Android":
        body = body.removeprefix(f"[{module}] ")
    token = SYMBOL.match(body)
    if token:
        return (platform, module, token[1]), stamp, body


def signatures(flows):
    keys = {}
    for flow in flows:
        for step in flow["steps"]:
            key = (flow["platform"], flow["module"], step["event"])
            keys.setdefault(key, []).append(flow["id"])
    return keys


def matches(lines, flows):
    keys = signatures(flows)
    return any(r and r[0] in keys for r in map(event, lines))


def observations(body):
    codes = []
    if options := re.search(r"\berrorOptions:\s*(?=\[)", body):
        try:
            data, _ = json.JSONDecoder().raw_decode(body[options.end():])
            if isinstance(data, list):
                for o in data[:12]:
                    if isinstance(o, dict) and type(o.get("errorCode")) is int and abs(o["errorCode"]) < 10**9:
                        codes.append((str(o["errorCode"]), o.get("errorMsg")))
        except (ValueError, RecursionError):
            pass
    if not codes:
        m = re.search(r'\b(?:errorCode|code)"?\s*[:=]\s*(-?\d{1,9})(?=[\s,;}\]]|$)', body)
        if m:
            codes.append((m[1], None))
    result = re.search(r"\b(?:result|res):\s*(true|false|-?\d{1,9})(?=,|\s|$)", body)
    return codes, result[1] if result else None


def scan(source, flows):
    keys = signatures(flows)
    refs = {s["id"]: s.get("reference", {}).get("codes", {}) for s in flows}
    found = {}
    attempts = {s["id"]:Attempts(s["baseline"]) for s in flows if s.get("baseline")}
    if not keys:
        return found
    with source.open(encoding="utf-8-sig") as stream:
        for n, line in enumerate(stream, 1):
            r = event(line.rstrip("\r\n"))
            if not r or r[0] not in keys:
                continue
            key, time, body = r
            codes, result = observations(body)
            for sid in keys[key]:
                group = found.setdefault(sid, {}).setdefault(key[2], {"count":0, "rows":[]})
                group["count"] += 1
                evidence = []
                for code, message in codes:
                    known = refs[sid].get(code)
                    status = "unindexed" if not known else ("code" if message is None else
                             "confirmed" if message == known["meaning"] else "conflict")
                    evidence.append({"code":code, "status":status})
                row = dict(line=n, time=time, codes=evidence, result=result)
                if sid not in attempts and "firstIssue" not in group and (
                        any(field["code"] != "0" for field in evidence) or result == "false"):
                    group["firstIssue"] = row
                if sid in attempts:
                    attempts[sid].add(key[2], row, body)
                if len(group["rows"]) < 32:
                    group["rows"].append(row)
    for sid, tracker in attempts.items():
        if sid in found:
            found[sid]["$attempts"] = tracker.finish()
    return found
