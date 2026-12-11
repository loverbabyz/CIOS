"""Workspace-owned declarative agents. A package describes work and receives no host privileges."""
import hashlib
import json
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cios import local_model
from cios.api import endpoint, fields, reply
from cios.models import Mission, WorkspaceAgent
from cios_app.spaces.sharing import active_members


EXAMPLE = settings.BASE_DIR / "components/agents/handoff-review/manifest.json"
SCHEDULER = json.loads((EXAMPLE.parents[1] / "scenario-scheduler/manifest.json").read_text())
SCHEDULER_ID = SCHEDULER["id"]
BUILTINS = {
    SCHEDULER_ID: (SCHEDULER["version"], SCHEDULER["name"], SCHEDULER["description"]),
    "digital-key-diagnosis": ("0.5.0", "Digital Key 诊断", "分发、分析与验证角色协作，分析员授权日志后调用 Digital Key。"),
    "release-check": ("1.0", "发布核对", "按成员职责收集两份清单，对照变更编号与测试状态。"),
}


def valid_manifest(doc):
    keys = {"apiVersion", "kind", "id", "version", "name", "description", "triggers", "runtime", "steps"}
    if not isinstance(doc, dict) or set(doc) != keys or doc["apiVersion"] != "cios.agent/v1" or doc["kind"] != "Agent":
        return False
    if not local_model.valid(doc["id"], 64) or not re.fullmatch(r"[a-z][a-z0-9-]*", doc["id"]) or doc["id"] in BUILTINS:
        return False
    if not local_model.valid(doc["version"], 32) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", doc["version"]):
        return False
    if doc["runtime"] != "member-model/v1" or not local_model.valid(doc["name"], 64) or not local_model.valid(doc["description"], 240):
        return False
    words = doc["triggers"]
    if not isinstance(words, list) or not 1 <= len(words) <= 8 or not all(
            local_model.valid(w, 40) and len(w.strip()) >= 2 and w == w.strip() for w in words):
        return False
    steps = doc["steps"]
    return isinstance(steps, list) and 2 <= len(steps) <= 4 and all(
        isinstance(s, dict) and set(s) == {"task", "criterion"} and
        all(local_model.valid(v, 240) for v in s.values()) for s in steps)


def builtin_enabled(workspace, slug):
    return not WorkspaceAgent.objects.filter(workspace_id=workspace, slug=slug, enabled=False,
                                             version=BUILTINS[slug][0]).exists()


def describe(member):
    from cios_app.diagnostics.diagnostic_agents import eligible_analysts
    from cios_app.diagnostics.diagnostic_goals import available
    rows = list(WorkspaceAgent.objects.filter(workspace_id=member.workspace_id).order_by("slug", "version"))
    state = {(row.slug, row.version): row.enabled for row in rows}
    result = []
    for slug, (version, name, description) in BUILTINS.items():
        if not settings.ENTERPRISE and slug != SCHEDULER_ID:
            continue
        item = {"id": slug, "version": version, "name": name, "description": description,
                "builtin": True, "enabled": state.get((slug, version), True)}
        if slug == "digital-key-diagnosis":
            component = available()
            if component is None:
                continue
            item["canDispatch"] = eligible_analysts(member, component).exists()
        result.append(item)
    result.extend({**row.manifest, "enabled": row.enabled, "builtin": False} for row in rows if row.slug not in BUILTINS)
    return result


@endpoint("agent.plugin", ["GET", "POST"])
@transaction.atomic
def catalog(request, space_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).select_related("workspace").first()
    if not member:
        return reply(request, "agent.plugin", 404)
    can_manage = "agents.manage" in member.permissions
    if request.method == "GET":
        project = EXAMPLE.parents[1] / "project-review/manifest.json"
        return reply(request, "agent.plugin", 200, {"plugins": describe(member), "canManage": can_manage,
                     "example": json.loads(EXAMPLE.read_text()) if can_manage else None,
                     "projectExample": json.loads(project.read_text()) if settings.ENTERPRISE and can_manage else None},
                     member_id=member.pk)
    if not can_manage:
        return reply(request, "agent.plugin", 403, member_id=member.pk)
    install = fields(request, ("manifest",))
    if install:
        try:
            doc = json.loads(install["manifest"])
        except (ValueError, RecursionError):
            doc = None
        if len(install["manifest"].encode()) > 8192 or not valid_manifest(doc):
            return reply(request, "agent.plugin.install", 400, member_id=member.pk)
        row, created = WorkspaceAgent.objects.get_or_create(workspace_id=space_id, slug=doc["id"],
            version=doc["version"], defaults={"manifest": doc})
        if row.manifest != doc:
            return reply(request, "agent.plugin.install", 409, member_id=member.pk)
        return reply(request, "agent.plugin.install", 201 if created else 200, {"id": row.slug, "enabled": row.enabled}, member_id=member.pk)
    data = fields(request, ("id", "version", "enabled"))
    if not data or data["enabled"] not in ("yes", "no"):
        return reply(request, "agent.plugin.toggle", 400, member_id=member.pk)
    slug, version = data["id"], data["version"]
    rows = WorkspaceAgent.objects.filter(workspace_id=space_id, slug=slug)
    if slug in BUILTINS and (settings.ENTERPRISE or slug == SCHEDULER_ID) and version == BUILTINS[slug][0]:
        row, _ = rows.get_or_create(version=version, defaults={"workspace_id": space_id, "slug": slug, "manifest": {}})
    else:
        row = rows.filter(version=version).first()
        if row is None:
            return reply(request, "agent.plugin.toggle", 404, member_id=member.pk)
    row.enabled = data["enabled"] == "yes"
    if row.enabled:
        rows.filter(enabled=True).exclude(pk=row.pk).update(enabled=False)
    row.save(update_fields=["enabled"])
    return reply(request, "agent.plugin.toggle", 200, {"enabled": row.enabled}, member_id=member.pk)


class InstalledAgent:
    def __init__(self, row):
        self.row = row

    def matches(self, goal):
        return any(word.casefold() in goal.casefold() for word in self.row.manifest["triggers"])

    @transaction.atomic
    def dispatch(self, owner, key, goal, authorized, *, mission_id=None):
        from cios_app.collaboration.planning import assign_steps
        workspace = owner.workspace_id
        roster = active_members().filter(workspace_id=workspace)
        if not authorized() or not roster.filter(pk=owner.pk).exists():
            return 404, None
        previous = Mission.objects.filter(creator=owner, request_key=key).first()
        if previous:
            return (200, previous) if previous.title == goal and previous.agent_plugin_id == self.row.pk else (409, None)
        package = WorkspaceAgent.objects.filter(pk=self.row.pk, workspace_id=workspace, enabled=True).first()
        if not package:
            return 200, {"reason": "disabled"}
        steps = package.manifest["steps"]
        peers = roster.exclude(pk=owner.pk).order_by("accepted_at", "pk").values_list("pk", flat=True)
        seats = [owner.pk, *peers[:len(steps)-1]]
        if len(seats) != len(steps):
            return 200, {"reason": "plugin-members"}
        try:
            model = local_model.selected(owner.user_id)
        except local_model.ModelError as error:
            return error.status, None
        digest = hashlib.sha256(json.dumps([package.manifest, goal, seats], default=str, sort_keys=True).encode()).hexdigest()
        mission = Mission.objects.create(creator=owner, request_key=key, title=goal, plan_digest=digest, agent_plugin=package,
            expires_at=timezone.now()+timedelta(days=7), model_name=model.name, model_digest=model.digest,
            **({"pk": mission_id} if mission_id else {}))
        assign_steps(mission, seats, steps)
        return 201, mission
