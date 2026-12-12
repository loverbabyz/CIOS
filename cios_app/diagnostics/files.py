"""Private desktop file reports. No mission, member assignment or shared resource is created."""
import base64
import binascii
import fcntl
import hashlib
import io
import json
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from django.conf import settings
from django.urls import path
from django.utils import timezone

from cios import dkra, runtime
from cios.mobile_file_evidence import recognized
from cios.scenario_replay import matches
from cios.api import endpoint, reply
from cios.models import FileScenarioDraft, InvocationPermit, Space
from . import file_report_html, scene_catalog, scene_report, flow_drafts, normal_evidence, replay_comparison, node_evidence

MAX_FILE = 16 * 1024 * 1024
MAX_BODY = 4 * ((MAX_FILE + 2) // 3) + 4096


def owned(request, space_id):
    return settings.ENTERPRISE and Space.objects.filter(pk=space_id, owner=request.user).exists()


def folder(space_id):
    return Path(settings.STATE_DIR) / "file-reports" / str(space_id)


def permit(request):
    return InvocationPermit.objects.filter(user=request.user, user__is_active=True, revoked_at=None,
        component__name="digital-key-reliability", component__version="0.5.0",
        component__manifest__spec__trustDomain="enterprise").select_related("component")


def choose_input(name, raw, flows=()):
    suffix = Path(name).suffix.lower()
    if suffix not in (".log", ".txt", ".jsonl", ".ndjson"):
        return None
    text = raw.decode("utf-8-sig")
    if "\x00" in text:
        return None
    first = next((line for line in text.splitlines() if line.strip()), "")
    if first.lstrip().startswith("{"):
        try:
            if json.loads(first).get("format") == "dkra-event/1":
                return "input.jsonl"
        except (ValueError, AttributeError, RecursionError):
            pass
    if any(marker in text for marker in ("[BK]", "(CarkeyAdapter)", "(Bluetooth50Controller)",
            "(BaseBluetoothController)", "#CarKey#", "ICSKeyFactory", "perform pid:", "onConnect pid:",
            "BLECharacteristicChange:", "Status data:")):
        return "input.log"
    return "input.log" if recognized(io.StringIO(text)) or (flows and matches(io.StringIO(text), flows)) else None


def saved(directory):
    return json.loads((directory / "summary.json").read_text(encoding="utf-8"))


@endpoint("file.access", ["GET"])
def access(request, space_id):
    if not owned(request, space_id):
        return reply(request, "file.access", 404)
    allowed = permit(request).exists()
    history = any(folder(space_id).glob("[0-9a-f]*-*/summary.json"))
    return reply(request, "file.access", 200, {"canAnalyze": allowed, "hasReports": history})


@endpoint("file.scenarios", ["GET", "POST"])
def scenarios(request, space_id):
    if not owned(request, space_id):
        return reply(request, "file.scenarios", 404)
    if not permit(request).exists():
        return reply(request, "file.scenarios", 403)
    if request.method == "GET":
        return reply(request, "file.scenarios", 200, {"scenes":[scene_catalog.public(s) for s in scene_catalog.catalog(space_id)],
            "drafts":[flow_drafts.public(d) for d in FileScenarioDraft.objects.filter(space_id=space_id)]})
    try:
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or 0) > scene_catalog.SOURCE_LIMIT:
            raise ValueError()
        body = json.loads(request.read(scene_catalog.SOURCE_LIMIT + 1))
        if not isinstance(body, dict):
            raise ValueError()
        status, result = scene_catalog.save(space_id, body)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return reply(request, "file.scenarios", 400)
    return reply(request, "file.scenarios", status, result)


@endpoint("file.flow-draft", ["POST"])
def draft_action(request, space_id, draft_id=None, supplement=False):
    if not owned(request, space_id):
        return reply(request, "file.flow-draft", 404)
    if not permit(request).exists():
        return reply(request, "file.flow-draft", 403)
    def allowed():
        return permit(request).exists() and request.session.exists(request.session.session_key)
    try:
        limit = MAX_BODY + scene_catalog.SOURCE_LIMIT if not draft_id or supplement else 16384
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or 0)>limit:
            raise ValueError()
        raw = request.read(limit+1)
        if len(raw)>limit:
            raise ValueError()
        body = json.loads(raw)
        if not isinstance(body,dict):
            raise ValueError()
        if supplement:
            status, result = normal_evidence.supplement(space_id,draft_id,body,allowed)
        elif draft_id:
            status, result = flow_drafts.decide(space_id,draft_id,body)
        else:
            status, result = flow_drafts.extract(space_id,body,request.user,allowed)
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        return reply(request, "file.flow-draft", 400)
    return reply(request, "file.flow-draft", status, result)


@endpoint("file.report", ["GET"])
def report(request, space_id, item_id):
    if owned(request, space_id):
        directory = folder(space_id) / str(item_id)
        if directory.is_dir():
            return reply(request, "file.report", 200, {**saved(directory),
                         "html": (directory / "report.html").read_text(encoding="utf-8")})
    return reply(request, "file.report", 404)


@endpoint("file.diagnose", ["GET", "POST"])
def reports(request, space_id):
    if not owned(request, space_id):
        return reply(request, "file.diagnose", 404)
    root = folder(space_id)
    grants = permit(request)
    if request.method == "GET":
        items = [saved(p.parent) for p in root.glob("[0-9a-f]*-*/summary.json")]
        return reply(request, "file.list", 200, {"available": grants.exists(),
                     "reports": sorted(items, key=lambda item: item["finished"], reverse=True)})
    grant = grants.first()
    if not grant:
        return reply(request, "file.diagnose", 403)
    try:
        limit = MAX_BODY + scene_catalog.SOURCE_LIMIT
        if request.content_type != "application/json" or int(request.META.get("CONTENT_LENGTH") or 0) > limit:
            raise ValueError()
        payload = request.read(limit + 1)
        if len(payload) > limit:
            raise ValueError()
        body = json.loads(payload)
        if not isinstance(body, dict) or not isinstance(body.get("requestId"), str):
            raise ValueError()
        include_nodes = body.get("includeNodeEvidence", False)
        if type(include_nodes) is not bool:
            raise ValueError()
        sources = node_evidence.source_files(body.get("evidenceSources", []))
        if sources and not include_nodes:
            raise ValueError()
        digests = {name:item[0] for name,item in sources.items()}
        key, name = uuid.UUID(body["requestId"]), body["name"]
        if not isinstance(name, str) or not name.isprintable() or len(name) > 255 or Path(name).name != name:
            raise ValueError()
        raw = base64.b64decode(body["data"], validate=True)
        if not 0 < len(raw) <= MAX_FILE:
            raise ValueError()
        question = body.get("question", "")
        if not isinstance(question, str) or len(question) > 500:
            raise ValueError()
        question = " ".join(question.split())
        if question and not question.isprintable():
            raise ValueError()
        flows = [s for s in scene_catalog.catalog(space_id) if s["enabled"] and s["agent"] == scene_catalog.AGENT]
        prior_id = body.get("priorReportId")
        prior = None
        if prior_id is not None:
            if not isinstance(prior_id,str):
                raise ValueError()
            prior_id = str(uuid.UUID(prior_id))
            directory = root / prior_id
            if not (directory / "summary.json").is_file():
                return reply(request, "file.diagnose", 404)
            prior = saved(directory)
            if not prior.get("attemptCount") or prior["digest"]!=hashlib.sha256(raw).hexdigest():
                return reply(request,"file.diagnose",200,{"state":"failed","error":"DIFFERENT_INPUT"})
        draft_id = body.get("draftId")
        if draft_id is not None:
            if not isinstance(draft_id, str):
                raise ValueError()
            draft_id = str(uuid.UUID(draft_id))
            pending = FileScenarioDraft.objects.filter(space_id=space_id,pk=draft_id).first()
            if not pending:
                return reply(request, "file.diagnose", 404)
            try:
                preview = flow_drafts.materialize(pending)
            except ValueError:
                return reply(request, "file.diagnose", 200, {"state":"failed","error":"DRAFT_NEEDS_REVIEW"})
            flows = [{**preview, "draftId":draft_id}]
        filename = choose_input(name, raw, flows)
    except (ValueError, TypeError, KeyError, binascii.Error, RecursionError):
        return reply(request, "file.diagnose", 400)
    if not filename:
        return reply(request, "file.match", 200, {"state": "unmatched"})
    digest = hashlib.sha256(raw).hexdigest()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = root / str(key)
    with (root / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return reply(request, "file.diagnose", 429)
        if destination.exists():
            previous = saved(destination)
            if (previous["digest"] != digest or previous["name"] != name or previous.get("question", "") != question
                    or previous.get("draftId") != draft_id or previous.get("priorReportId") != prior_id
                    or previous.get("includeNodeEvidence", False) != include_nodes or previous.get("evidenceSources", {}) != digests):
                return reply(request, "file.diagnose", 409)
            return reply(request, "file.replay", 200, previous)
        wheel = dkra.checked_wheel(grant.component)
        if isinstance(wheel, dict):
            return reply(request, "file.diagnose", 200, {"state": "failed", **wheel})
        def prepare(job):
            dkra.unpack(job, wheel)
            (job / filename).write_bytes(raw)
            worker_flows = [{**flow, "reference":{"codes":flow.get("reference", {}).get("codes", {})}} for flow in flows]
            (job / "scenarios.json").write_text(json.dumps(worker_flows, ensure_ascii=False), encoding="utf-8")
        def allowed():
            return grants.filter(pk=grant.pk).exists() and request.session.exists(request.session.session_key)
        result = runtime.supervise(Path(runtime.__file__).with_name("file_worker.py"), b"", allowed, prepare,
                                   timeout=35, output_limit=7 << 20)
        if not allowed():
            return reply(request, "file.diagnose", 403)
        if result.get("state") != "complete":
            return reply(request, "file.diagnose", 200, {"state": "failed", **result})
        if result["digest"] != digest:
            return reply(request, "file.diagnose", 200, {"state": "mismatch"})
        details = result.pop("html")
        matches_by_scene = result["evidence"].pop("scenarioMatches", {})
        scenario = None
        if question or matches_by_scene:
            scenario = scene_report.select(question, flows, matches_by_scene, request.user, allowed)
        draft = file_report_html.markdown(name, result, scenario)
        if prior:
            scene = (scenario or {}).get("scene",{})
            attempts = (scenario or {}).get("attempts")
            if scene.get("id")!=prior.get("sceneId") or not attempts:
                return reply(request,"file.diagnose",200,{"state":"failed","error":"DIFFERENT_SCENE"})
            draft = replay_comparison.append(draft,prior,root/prior_id,{**scene,"attemptCount":attempts["total"]})
        try:
            nodes = {}
            if include_nodes:
                nodes, points = node_evidence.collect(raw, scenario or {}, result["evidence"], sources)
                if not (scenario or {}).get("attempts"):
                    draft += node_evidence.observed_timeline(points)
            document = file_report_html.render(draft, details, nodes) if nodes else file_report_html.render(draft, details)
            draft += node_evidence.markdown(nodes)
        except node_evidence.ReferenceMismatch:
            return reply(request, "file.diagnose", 200, {"state":"failed","error":"REFERENCE_MISMATCH"})
        except node_evidence.EvidenceTooLarge:
            return reply(request, "file.diagnose", 200, {"state":"failed","error":"INVALID_OUTPUT"})
        except (OSError, ValueError, subprocess.SubprocessError):
            return reply(request, "file.diagnose", 200, {"state": "failed", "error": "REPORT_RENDER_FAILED"})
        if not allowed():
            return reply(request, "file.diagnose", 403)
        evidence = result.pop("evidence")
        first = evidence["first"]
        summary = {**result, "id": str(key), "name": name, "agent": "Digital Key 0.5.0",
                   "first": first, "finished": timezone.now().isoformat()}
        if include_nodes:
            summary.update(includeNodeEvidence=True, evidenceSources=digests, evidenceNodeCount=len(nodes))
        if prior_id:
            summary["priorReportId"] = prior_id
        if draft_id:
            summary["draftId"] = draft_id
        if scenario:
            summary.update(scene_report.summary(scenario))
        if mobile := evidence.get("mobile"):
            summary["sdkPlatforms"] = mobile["platforms"]
            summary["sdkRecordCount"] = mobile["records"]
        with tempfile.TemporaryDirectory(dir=root, prefix=".pending-") as temp:
            stage = Path(temp) / "result"
            stage.mkdir(mode=0o700)
            (stage / "report.html").write_text(document, encoding="utf-8")
            (stage / "report.md").write_text(draft, encoding="utf-8")
            (stage / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            os.rename(stage, destination)
        return reply(request, "file.diagnose", 201, summary, component_id=grant.component_id, grant_id=grant.pk,
                     item_id=key)


urlpatterns = [
    path("api/spaces/<uuid:space_id>/file-scenarios/drafts/<uuid:draft_id>/check", draft_action, {"supplement":True}),
    path("api/spaces/<uuid:space_id>/file-scenarios/extract", draft_action),
    path("api/spaces/<uuid:space_id>/file-scenarios/drafts/<uuid:draft_id>", draft_action),
    path("api/spaces/<uuid:space_id>/file-scenarios", scenarios),
    path("api/spaces/<uuid:space_id>/file-reports/access", access),
    path("api/spaces/<uuid:space_id>/file-reports", reports),
    path("api/spaces/<uuid:space_id>/file-reports/<uuid:item_id>", report),
]
