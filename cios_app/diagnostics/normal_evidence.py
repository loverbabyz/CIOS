"""Corroborate a saved draft using its immutable SDK index and one member-supplied sample."""
import base64
import hashlib
import io
import json
import re
from pathlib import Path

from django.db import transaction

from cios.attempt_replay import Attempts
from cios.models import FileScenarioDraft
from cios.scenario_replay import event, observations
from . import flow_drafts, scene_catalog


def check_sample(raw, flow):
    baseline = flow["baseline"]
    path = baseline["path"]
    sites = flow["reference"]["events"]
    seen = {}
    witness = None
    observed = False

    def collect(run):
        nonlocal witness
        if witness is None and run["outcome"] == "complete" and not run["partial"] and not run["deviation"]:
            witness = {symbol:run["nodes"][symbol]["first"]["line"] for symbol in path}
        for symbol, node in run["nodes"].items():
            problem = node["issue"]
            point = problem["point"] if problem else node["first"]
            status = "conflict" if problem else "observed" if symbol in path else "branch"
            # Prefer direct positive evidence for each step. Only a complete run can certify the path.
            if symbol not in seen or (seen[symbol]["status"] == "conflict" and not problem):
                seen[symbol] = {"line":point["line"],"status":status}

    attempts = Attempts(baseline, on_close=collect)
    text = raw.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError()
    for n, line in enumerate(io.StringIO(text), 1):
        record = event(line.rstrip("\r\n"))
        if not record:
            continue
        (platform, module, symbol), stamp, payload = record
        if (platform,module)!=(flow["platform"],flow["module"]) or not sites.get(symbol):
            continue
        observed = True
        # An unreadable explicit error list cannot corroborate a normal outcome.
        options = re.search(r"\berrorOptions:\s*",payload)
        if options:
            try:
                values, _ = json.JSONDecoder().raw_decode(payload[options.end():])
                if not isinstance(values,list) or len(values)>12 or any(
                    not isinstance(v,dict) or type(v.get("errorCode")) is not int or abs(v["errorCode"])>=10**9 for v in values
                ):
                    raise ValueError()
            except (ValueError, RecursionError):
                raise ValueError(f"L{n} 的错误码列表无法完整核对，请提供完整记录。") from None
        codes, result = observations(payload)
        attempts.add(symbol, {"line":n,"time":stamp,"result":result,"codes":[{"code":code} for code,_ in codes]},payload)
    attempts.finish()
    if witness:
        seen.update({symbol:{"line":line,"status":"verified"} for symbol,line in witness.items()})
    return observed, seen, witness


def supplement(space, key, body, allowed):
    row = FileScenarioDraft.objects.filter(pk=key,space_id=space).first()
    if not row:
        return 404, {}
    d = row.definition
    token = body.get("evidenceRevision")
    if type(token) is not int or token != d.get("evidenceRevision",0):
        return 409, {}
    version = scene_catalog.string(body["version"],128)
    if version != d["reference"]["version"]:
        return 200, {"issue":"填写的样本版本与草案的 SDK 参考版本不同。请核对构建记录。"}
    basis = scene_catalog.string(body["versionBasis"],240)
    kind = body["sampleKind"]
    name = scene_catalog.string(body["sampleName"],160)
    if kind not in ("normal","synthetic") or Path(name).name!=name:
        raise ValueError()
    raw = base64.b64decode(body["sample"],validate=True)
    if not 0<len(raw)<=16<<20:
        raise ValueError()
    digest = hashlib.sha256(raw).hexdigest()
    if digest == d["sample"]["digest"]:
        return 200, {"issue":"该文件与提取草案的样本完全相同，请提供独立采集的正常日志。"}
    try:
        flow = flow_drafts.materialize(row, body["roles"], include_check=False)
    except ValueError:
        return 200, {"issue":"请先在草案中选好起点、正常步骤和完成回调，再核对样本。"}
    try:
        observed, seen, witness = check_sample(raw,flow)
    except UnicodeError:
        return 200, {"issue":"请提供 UTF-8 文本日志。"}
    except ValueError as error:
        return 200, {"issue":str(error) or "请提供完整的文本记录。"}
    if not observed:
        return 200, {"issue":"样本中没有与本草案的平台、模块和 SDK 索引同时匹配的调用点。"}
    check = {"sample":{"name":name,"kind":kind,"digest":digest},"version":version,"basis":basis,
             "nodes":seen,"anchors":witness,"roles":body["roles"]}
    with transaction.atomic():
        if not allowed():
            return 403, {}
        row = FileScenarioDraft.objects.filter(pk=key,space_id=space).first()
        if not row:
            return 404, {}
        if row.definition.get("evidenceRevision",0)!=token:
            return 409, {}
        row.definition.update(check=check,evidenceRevision=token+1)
        row.save(update_fields=["definition"])
    return 200, flow_drafts.public(row)
