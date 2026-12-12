"""Account-owned standard flows and narrowly indexed references from selected SDK files."""
import base64
import hashlib
import json
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.db import transaction
from cios.models import FileScenario

BUILTIN = json.loads((settings.BASE_DIR / "components/diagnostic-scenarios/harmony-park/manifest.json").read_bytes())
AGENT = BUILTIN["agent"]
MAX_SCENES = 12
EVENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
SOURCE_LIMIT = 3 << 20


def catalog(space):
    rows = {str(row.key): {**row.definition, "revision": row.revision} for row in FileScenario.objects.filter(space_id=space)}
    rows.setdefault(BUILTIN["id"], BUILTIN)
    return list(rows.values())


def string(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError()
    return value.strip()


def check_flow(body):
    platform = body["platform"]
    steps = body["steps"]
    if platform not in ("Android", "HarmonyOS") or not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError()
    result = []
    for row in steps:
        if not isinstance(row, dict) or not EVENT.fullmatch(string(row["event"], 64)):
            raise ValueError()
        result.append(dict(label=string(row["label"], 64), event=row["event"].strip()))
    if len({r["event"] for r in result}) != len(result) or type(body["enabled"]) is not bool:
        raise ValueError()
    return dict(name=string(body["name"], 64), module=string(body["module"], 80), platform=platform,
                steps=result, enabled=body["enabled"], missing=string(body["missing"], 260), agent=AGENT)


# Only capture a logging statement's literal event name, explicit enum values, and code/message bindings.
LOG = re.compile(r"(?:ICSLog|Log|logger)\.(?:[diwe]|info|debug|error|warn)\(\s*(?:\w+\s*,\s*)?[\"`]([A-Za-z_]\w{0,63})(?=[\s,:\"`])")
ENUM = re.compile(r"^\s*(?:static\s+final\s+int\s+|const\s+)?([A-Z][A-Z0-9_]{2,100})\s*=\s*(-?\d{1,9})\s*[,;]?", re.M)
MESSAGE = re.compile(r'\{\s*(?:\w+::)?([A-Z][A-Z0-9_]{2,100})\s*,\s*(?:\(const char\s*\*\)\s*)?(?:u8)?"([^"\r\n]{1,160})"\s*\}')
USE = re.compile(r"\b(?:return\s+|\w+\s*=\s*)(?:\w+::)([A-Z][A-Z0-9_]{2,100})\s*;")


def excerpt(text):
    return text if len(text) <= 1024 else text[:1024] + " …〔该行已截短〕"


def index_sources(files, steps, version):
    if not isinstance(files, list) or not 1 <= len(files) <= 6:
        raise ValueError()
    from bisect import bisect_right
    names, documents, events, enums, messages, uses = set(), [], {}, {}, {}, {}
    excerpts = {}
    symbols = None if steps is None else {row["event"] for row in steps}
    for item in files:
        name = string(item["name"], 120)
        if not re.fullmatch(r"[\w.-]+\.(?:h|hpp|cpp|cc|c|ets|ts|java|kt|swift|m|mm)", name) or name in names:
            raise ValueError()
        names.add(name)
        raw = base64.b64decode(item["data"], validate=True)
        if not 0 < len(raw) <= 512 * 1024:
            raise ValueError()
        src = raw.decode("utf-8-sig")
        documents.append(dict(name=name, sha256=hashlib.sha256(raw).hexdigest()))
        lines = src.split("\n")
        breaks = [i for i, c in enumerate(src) if c == "\n"]
        for pattern, target in ((LOG, events), (ENUM, enums), (MESSAGE, messages), (USE, uses)):
            for m in pattern.finditer(src):
                key = m[1]
                if target is events and symbols is not None and key not in symbols:
                    continue
                number = 1 + bisect_right(breaks, m.start(1))
                hit = {"ref": f"{name}:L{number}"}
                if pattern in (ENUM, MESSAGE):
                    hit["value"] = m[2]
                bucket = target.setdefault(key, [])
                if len(bucket) < 16:
                    bucket.append(hit)
                    excerpts[hit["ref"]] = excerpt(lines[number-1].rstrip("\r"))
    codes = {}
    for key, defs in enums.items():
        texts = messages.get(key, [])
        if len(defs) == len(texts) == 1:
            codes.setdefault(defs[0]["value"], []).append(dict(symbol=key, meaning=texts[0]["value"],
                refs=[defs[0]["ref"], texts[0]["ref"]]+[u["ref"] for u in uses.get(key, [])[:2]]))
    unique = {k: v[0] for k, v in codes.items() if len(v) == 1}
    if (not events and not unique) or len(unique) > 4096 or len(events) > 2048:
        raise ValueError()
    refs = {hit["ref"] for hits in events.values() for hit in hits}
    refs.update(ref for entry in unique.values() for ref in entry["refs"])
    return dict(version=string(version, 128), files=documents, events=events, codes=unique,
                excerpts={ref:excerpts[ref] for ref in refs})


@transaction.atomic
def save(space, body):
    flow = check_flow(body)
    key = str(uuid.UUID(body["id"]))
    revision = body["revision"]
    if type(revision) is not int or revision < 0:
        raise ValueError()
    rows = catalog(space)
    before = next((s for s in rows if s["id"] == key), None)
    if revision != (before or {}).get("revision", 0) or (before is None and len(rows) >= MAX_SCENES):
        return 409, {}
    if "sources" in body:
        flow["reference"] = index_sources(body["sources"], flow["steps"], body["version"])
    elif before and "reference" in before and all(flow[k] == before[k] for k in ("module", "platform", "steps")):
        flow["reference"] = before["reference"]
    if (before and "baseline" in before and "sources" not in body
            and all(flow[k] == before[k] for k in ("module", "platform", "steps"))):
        flow["baseline"] = before["baseline"]
    flow["id"] = key
    FileScenario.objects.update_or_create(space_id=space, key=key, defaults={"definition":flow,"revision":revision + 1})
    return 200, {"id":key, "revision":revision + 1}


def public(flow):
    out = {k:v for k,v in flow.items() if k != "reference"}
    if ref := flow.get("reference"):
        out["sourceVersion"] = ref["version"]
        out["sourceFiles"] = ref["files"]
    return out
