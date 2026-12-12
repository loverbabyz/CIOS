"""Build a private, unapproved standard from log/source intersections. Source files are never executed."""
import base64
import hashlib
import io
import re
import uuid
from pathlib import Path

from django.db import transaction

from cios import local_model
from cios.models import FileScenario, FileScenarioDraft
from cios.scenario_replay import event, observations
from . import scene_catalog as catalog

ROLES = {"start", "step", "success", "pause", "resume", "stop", "cancel", "ignore"}
BRANCHES = {"pause", "resume", "stop", "cancel"}


def suggest_role(symbol):
    words = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", symbol)
    tokens = {w.lower() for w in words}
    for role, names in (("pause", {"pause","paused"}), ("resume", {"resume","resumed"}),
                        ("stop", {"stop","stopped","abort","aborted","fail","failed"}),
                        ("cancel", {"cancel","cancelled"}), ("success", {"complete","completed","success","done","end","finish","finished"})):
        if names & tokens:
            return role
    return "step"


def extract(space, body, user, allowed):
    key = str(uuid.UUID(body["id"]))
    previous = next((s for s in catalog.catalog(space) if s["id"] == key), None)
    revision = (previous or {}).get("revision",0)
    if type(body["revision"]) is not int or body["revision"] < 0:
        raise ValueError()
    if body["revision"] != revision:
        return 409, {}
    name = catalog.string(body["name"],64)
    sample_name = catalog.string(body["sampleName"],160)
    if Path(sample_name).name != sample_name or body["sampleKind"] not in ("normal","synthetic"):
        raise ValueError()
    raw = base64.b64decode(body["sample"],validate=True)
    if not 0 < len(raw) <= 16 << 20:
        raise ValueError()
    reference = catalog.index_sources(body["sources"], None, body["version"])
    sites = reference["events"]
    groups = {}
    for line, text in enumerate(io.StringIO(raw.decode("utf-8-sig")),1):
        if not (record := event(text.rstrip("\r\n"))):
            continue
        (platform,module,symbol), _, payload = record
        if symbol not in sites or len(module)>80 or not module.isprintable():
            continue
        group = groups.setdefault((platform,module), {})
        if len(groups)>64:
            raise ValueError()
        item = group.setdefault(symbol, dict(first=line,last=line,count=0,values=set(),abnormal=False))
        item.update(last=line,count=item["count"]+1)
        codes, value = observations(payload)
        item["abnormal"] |= any(code != "0" for code,_ in codes) or value == "false"
        if len(item["values"]) < 2:
            item["values"].add(value)
    if not groups:
        return 200, {"issue":"正常样本与源码没有共同调用点，请核对 SDK 日志格式和参考实现。"}
    group_key = (body.get("platform"),body.get("module"))
    if group_key not in groups:
        expected = (previous or {}).get("platform"), (previous or {}).get("module")
        if expected in groups:
            group_key = expected
        elif len(groups)==1:
            group_key = next(iter(groups))
        else:
            return 200, {"modules":[{"platform":p,"module":m} for p,m in groups]}
    platform,module = group_key
    observed = groups[group_key]
    template = catalog.BUILTIN if (platform,module)==(catalog.BUILTIN["platform"],catalog.BUILTIN["module"]) else {}
    labels = {s["event"]:s["label"] for s in (previous or template).get("steps",[])}
    implementation = {hit["ref"].rsplit(":L",1)[0] for symbol in observed for hit in sites[symbol]}
    branch_types = dict(template.get("branchRoles",{}))
    if not template:
        for symbol, hits in sites.items():
            role = suggest_role(symbol)
            if role in BRANCHES and any(hit["ref"].rsplit(":L",1)[0] in implementation for hit in hits):
                branch_types[symbol] = role
    symbols = list(observed) + [k for k in branch_types if k in sites and k not in observed]
    if len(observed)<2 or len(symbols)>32:
        return 200, {"issue":"请提供同一业务的一段完整正常样本，至少两个源码可核对的步骤，最多 32 种调用点。"}
    if any(item["abnormal"] or branch_types.get(k, suggest_role(k)) in ("stop","cancel") for k,item in observed.items()):
        return 200, {"issue":"样本含停止、取消或失败观测，请选取已确认正常完成的一段日志。"}
    model = ""
    try:
        route = local_model.selected(user.pk)
        if route.dsh:
            route = local_model.OFFLINE
        generated = route.infer("flow-labels", {"scene":name,"events":{k:k for k in symbols}}, authorized=allowed)
        model = route.name
    except local_model.ModelError:
        generated = {}
    candidates = []
    for symbol in symbols:
        item = observed.get(symbol)
        role = branch_types.get(symbol, suggest_role(symbol))
        if symbol == next(iter(observed)) and role == "step":
            role = "start"
        values = item["values"] if item else set()
        candidates.append(dict(event=symbol,label=labels.get(symbol) or ({"cancel":"取消调用"}.get(role)) or generated.get(symbol) or symbol,
            role=role,first=item["first"] if item else None,count=item["count"] if item else 0,
            result=next(iter(values)) if len(values)==1 else None,refs=sites[symbol]))
    reference["events"] = {k:sites[k] for k in symbols}
    needed = {hit["ref"] for hits in reference["events"].values() for hit in hits}
    needed.update(ref for entry in reference["codes"].values() for ref in entry["refs"])
    reference["excerpts"] = {ref:reference["excerpts"][ref] for ref in needed}
    definition = dict(id=key,revision=revision,name=name,platform=platform,module=module,agent=catalog.AGENT,
        reference=reference, candidates=candidates, enabled=(previous or {}).get("enabled",True), model=model,
        missing=(previous or template).get("missing","需要同一时段的对端记录、尝试标识和现场构建版本。"),
        sample={"name":sample_name,"digest":hashlib.sha256(raw).hexdigest(),"kind":body["sampleKind"]})
    with transaction.atomic():
        if not allowed():
            return 403, {}
        if FileScenarioDraft.objects.filter(space_id=space).count() >= 12:
            return 200, {"issue":"已有 12 份待确认草案，请先确认或丢弃旧草案。"}
        draft = FileScenarioDraft.objects.create(space_id=space, definition=definition)
    return 201, public(draft)


def public(draft):
    d = draft.definition
    return {k:d[k] for k in ("id","revision","name","platform","module","sample","candidates","model")} | {
        "draftId":str(draft.pk),"version":d["reference"]["version"],"check":d.get("check"),"evidenceRevision":d.get("evidenceRevision",0)}


def materialize(draft, roles=None, *, include_check=True):
    d = draft.definition
    rows = d["candidates"]
    checked = d.get("check") if include_check else None
    if roles is None:
        roles = checked["roles"] if checked else {r["event"]:r["role"] for r in rows}
    if not isinstance(roles,dict) or set(roles)!={r["event"] for r in rows} or any(v not in ROLES for v in roles.values()):
        raise ValueError()
    path, branches, steps, values = [], {}, [], {}
    sequence = []
    for row in rows:
        symbol = row["event"]
        role = roles[symbol]
        if role == "ignore":
            continue
        steps.append(dict(event=symbol,label=row["label"]))
        if role in BRANCHES:
            branches[symbol] = role
        else:
            if not row["first"] or row["role"] in BRANCHES:
                raise ValueError()
            if row["count"] != 1:
                raise ValueError("正常路径包含重复步骤，请选取一次完整尝试的样本。")
            sequence.append(role)
            path.append(symbol)
            if row["result"] is not None:
                values[symbol] = row["result"]
    if len(steps)>12 or len(path)<2 or sequence != ["start", *(["step"]*(len(path)-2)), "success"]:
        raise ValueError()
    base = {k:d[k] for k in ("id","name","platform","module","enabled","reference","agent","missing","revision")}
    base["steps"] = steps
    base["baseline"] = dict(path=path,branches=branches,values=values,sample=d["sample"],
                            anchors={r["event"]:r["first"] for r in rows if r["event"] in path})
    if checked:
        if checked["roles"] != roles:
            raise ValueError("步骤作用已更改，请重新核对正常样本。")
        base["baseline"]["check"] = checked
        if checked["anchors"]:
            base["baseline"].update(sample=checked["sample"],anchors=checked["anchors"],extractionSample=d["sample"])
    return base


@transaction.atomic
def decide(space, key, body):
    row = FileScenarioDraft.objects.filter(pk=key,space_id=space).first()
    if not row:
        return 404, {}
    if row.definition.get("evidenceRevision",0) != body.get("evidenceRevision",0):
        return 409, {}
    if body.get("decision")=="discard":
        row.delete()
        return 200, {"discarded":True}
    if body.get("decision")!="confirm" or "roles" not in body:
        raise ValueError()
    try:
        flow = materialize(row, body["roles"])
    except ValueError as error:
        return 200, {"issue":str(error) or "需要按样本顺序选择起点、正常步骤和完成回调；仅源码中的分支不能作为正常步骤。"}
    if (checked := row.definition.get("check")) and not checked["anchors"]:
        return 200, {"issue":"尚缺一次从起点到正常完成的连续证据，请补充完整正常样本后确认。"}
    existing = catalog.catalog(space)
    prev = next((s for s in existing if s["id"]==flow["id"]),None)
    revision = flow.pop("revision")
    if (prev or {}).get("revision",0)!=revision or (not prev and len(existing)>=catalog.MAX_SCENES):
        return 409, {}
    FileScenario.objects.update_or_create(space_id=space,key=flow["id"],defaults={"definition":flow,"revision":revision+1})
    row.delete()
    return 200, {"id":flow["id"],"revision":revision+1}
