"""Compare explicitly shared change IDs and test outcomes in an enterprise mission."""
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios_app.agent_manager.agent_plugins import builtin_enabled
from cios.models import Mission, MissionSeat, ReleaseSheet, Resource
from cios_app.spaces.sharing import active_members, identifier


LABELS = {"changes": "发布变更清单", "tests": "测试结果清单"}
CONSENT = "share-release-ids-status-lines-v1"
SAMPLES = {"changes": "CHG-101 登录页排版\nCHG-102 收件箱筛选",
           "tests": "CHG-101 PASS", "supplement": "CHG-101 PASS\nCHG-102 PASS"}


def matches(goal):
    return (re.search(r"发布|版本|变更|release|change", goal, re.I) and
            re.search(r"测试|验证|覆盖|test|coverage", goal, re.I) and
            re.search(r"核对|核查|检查|对照|缺|覆盖|check|compar|miss|verif|coverage", goal, re.I))


def entries(text, kind):
    result = {}
    for line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        match = re.fullmatch(r"([A-Z][A-Z0-9_]{0,15}-[0-9]{1,10})(?:\s+(.+))?", raw.strip())
        if not match or match[1] in result:
            raise ValueError
        label, value = match.groups()
        status = (value or "").strip().upper() if kind == "tests" else ""
        if kind == "tests" and status not in {"PASS", "FAIL", "SKIP"}:
            raise ValueError
        result[label] = {"line": line, "status": status}
    if not 1 <= len(result) <= 50:
        raise ValueError
    return result


@endpoint("release.role", ["GET", "POST"])
@transaction.atomic
def role(request, space_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).first() if settings.ENTERPRISE else None
    if not member:
        return reply(request, "release.role", 404)
    if request.method == "POST":
        data = fields(request, ("role",))
        if not data or data["role"] not in {*LABELS, "both", "none"}:
            return reply(request, "release.role", 400)
        member.release_role = "" if data["role"] == "none" else data["role"]
        member.save(update_fields=["release_role"])
    return reply(request, "release.role", 200, {"role": member.release_role or "none"}, member_id=member.pk)


@transaction.atomic
def dispatch_goal(owner, key, goal, authorized, *, mission_id=None):
    roster = active_members().filter(workspace_id=owner.workspace_id)
    if not settings.ENTERPRISE or not authorized() or not roster.filter(pk=owner.pk).exists():
        return 404, None
    previous = Mission.objects.filter(creator=owner, request_key=key).first()
    if previous:
        if previous.title != goal or not ReleaseSheet.objects.filter(seat__mission=previous).exists():
            return 409, None
        return 200, previous
    if not builtin_enabled(owner.workspace_id, "release-check"):
        return 200, {"match": False, "reason": "disabled"}
    holders = {}
    for kind in LABELS:
        candidates = roster.filter(release_role__in=[kind, "both"]).order_by("accepted_at", "pk")
        holders[kind] = candidates.filter(pk=owner.pk).first() or candidates.first()
        if not holders[kind]:
            return 200, {"match": False, "reason": "holder-" + kind}
    mission = Mission.objects.create(pk=mission_id, creator=owner, request_key=key, title=goal,
                                     expires_at=timezone.now() + timedelta(days=7))
    seats = {member.pk: MissionSeat.objects.create(mission=mission, member=member)
             for member in {owner, *holders.values()}}
    for kind, holder in holders.items():
        ReleaseSheet.objects.create(seat=seats[holder.pk], kind=kind)
    return 201, mission


def projection(sheets, active, member, content):
    """Join only live, consented projections. Exclude original text and all private resource IDs."""
    if not sheets:
        return None, {}
    mine, by_role, states = [], {}, {}
    for sheet in sheets:
        owner = sheet.seat.member
        live = (owner.pk in active and sheet.source_id is not None and sheet.source.deleted_at is None
                and sheet.source.space.owner_id == owner.user_id)
        if live:
            by_role[sheet.kind] = sheet.entries
        states.setdefault(owner.pk, "ready")
        if not live:
            states[owner.pk] = "pending" if owner.pk in active else "unavailable"
        if owner.pk == member.pk:
            mine.append({"kind": sheet.kind, "authorized": live})
    result = {"tool": "发布变更与测试核对", "version": "1.0", "mine": mine, "stage": "awaiting"}
    if set(by_role) == LABELS.keys():
        rows = []
        for key, change in by_role["changes"].items():
            test = by_role["tests"].get(key, {})
            rows.append({"change": key, "changeLine": change["line"], "testLine": test.get("line"),
                         "status": test.get("status", "MISSING")})
        gaps = sum(row["status"] != "PASS" for row in rows)
        result.update(stage="gaps" if gaps else "verified", total=len(rows), gaps=gaps)
        if content:
            result["rows"] = rows
            result["examples"] = [LABELS[s.kind] for s in sheets if s.example]
        if gaps:
            states[next(s.seat.member_id for s in sheets if s.kind == "tests")] = "blocked"
    return result, states


@endpoint("release.authorize", ["POST"])
@transaction.atomic
def authorize(request, space_id, item_id):
    from cios_app.collaboration.missions import lookup
    member, mission = lookup(request, space_id, item_id) if settings.ENTERPRISE else (None, None)
    if not mission:
        return reply(request, "release.authorize", 404)
    data = fields(request, ("kind", "source", "revision", "consent"))
    if not data or data["kind"] not in LABELS or data["consent"] != CONSENT:
        return reply(request, "release.authorize", 400)
    sheet = ReleaseSheet.objects.select_related("seat").filter(seat__mission=mission, seat__member=member,
                                                                kind=data["kind"]).first()
    if not sheet:
        return reply(request, "release.authorize", 404)
    if mission.closed or mission.expires_at <= timezone.now() or str(sheet.seat.revision) != data["revision"]:
        return reply(request, "release.authorize", 409)
    ref = data["source"]
    sample = ref.removeprefix("sample:") if ref.startswith("sample:") else None
    if sample is not None:
        if sample != sheet.kind and not (sheet.kind == "tests" and sample == "supplement"):
            return reply(request, "release.authorize", 400)
        source = Resource.objects.create(space=request.user.space, text=SAMPLES[sample])
    else:
        source = Resource.objects.filter(pk=identifier(ref), space__owner=request.user, deleted_at=None).first()
        if not source:
            return reply(request, "release.authorize", 404)
    try:
        sheet.entries = entries(source.text, sheet.kind)
    except ValueError:
        return reply(request, "release.authorize", 400, {"error": "清单格式有误或编号重复，请按格式填写 1 至 50 项。"})
    sheet.source = source
    sheet.example = sample is not None
    sheet.save(update_fields=["entries", "source", "example"])
    sheet.seat.revision += 1
    sheet.seat.save(update_fields=["revision"])
    return reply(request, "release.authorize", 200, {"ok": True}, member_id=member.pk, item_id=mission.pk,
                 activity_revision=sheet.seat.revision)
