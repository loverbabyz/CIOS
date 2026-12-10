"""Private tasks and live, single-source references to knowledge and memory."""
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce, StrIndex
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios.models import DecisionTask, JointDecision, LibraryEntry, MissionSeat, PersonalTask, ReadGrant, Resource, Space
from cios_app.spaces.sharing import accessible_grants, identifier


def own_space(user, space_id):
    return Space.objects.filter(owner=user, pk=space_id).first()


@endpoint("task.collection", ["GET", "POST"])
@transaction.atomic
def tasks(request, space_id):
    space = own_space(request.user, space_id)
    if space is None:
        return reply(request, "task.collection", 404)
    if request.method == "GET":
        rows = PersonalTask.objects.filter(space=space).order_by("pk").values("id", "title", "done")
        return reply(request, "task.list", 200, {"tasks": list(rows)})
    data = fields(request, ("title",))
    if not data or not data["title"].strip() or len(data["title"]) > 200:
        return reply(request, "task.create", 400)
    task = PersonalTask.objects.create(space=space, title=data["title"].strip())
    return reply(request, "task.create", 201, {"id": task.pk, "done": False}, item_id=task.pk)


@endpoint("task.complete", ["POST"])
@transaction.atomic
def complete_task(request, space_id, item_id):
    if fields(request, ()) is None:
        return reply(request, "task.complete", 400)
    updated = PersonalTask.objects.filter(space__owner=request.user, space_id=space_id, pk=item_id).update(done=True)
    if not updated:
        return reply(request, "task.complete", 404)
    return reply(request, "task.complete", 200, {"id": item_id, "done": True})


@endpoint("task.forget", ["POST"])
@transaction.atomic
def forget_task(request, space_id, item_id):
    if fields(request, ()) is None:
        return reply(request, "task.forget", 400)
    count, _ = PersonalTask.objects.filter(space__owner=request.user, space_id=space_id, pk=item_id).delete()
    if not count:
        return reply(request, "task.forget", 404)
    return reply(request, "task.forget", 200, {"ok": True})


def received_grants(user):
    return accessible_grants(user).filter(recipient__user=user)


def visible_entries(space, user):
    allowed = Q(resource__space=space, resource__deleted_at=None) | Q(grant__in=received_grants(user))
    retained = Q(expires_at=None) | Q(expires_at__gt=timezone.now())
    return LibraryEntry.objects.filter(allowed, retained, space=space, space__owner=user)


def entry_info(entry):
    expires = entry.expires_at
    if entry.grant_id and (expires is None or entry.grant.expires_at < expires):
        expires = entry.grant.expires_at
    return {"id": entry.pk, "kind": entry.kind, "via": "grant" if entry.grant_id else "resource",
            "source": entry.grant_id or entry.resource_id, "expires": expires}


@endpoint("library.collection", ["GET", "POST"])
@transaction.atomic
def library(request, space_id):
    space = own_space(request.user, space_id)
    if space is None:
        return reply(request, "library.collection", 404)
    if request.method == "GET":
        rows = visible_entries(space, request.user).select_related("grant").order_by("pk")
        return reply(request, "library.list", 200, {"entries": [entry_info(entry) for entry in rows]})
    data = fields(request, ("kind", "via", "source"))
    if not data or data["kind"] not in {"knowledge", "memory"} or data["via"] not in {"resource", "grant"}:
        return reply(request, "library.save", 400)
    sources = (Resource.objects.filter(space=space, deleted_at=None) if data["via"] == "resource"
               else received_grants(request.user))
    source = sources.filter(pk=identifier(data["source"])).first()
    if source is None:
        return reply(request, "library.save", 404)
    lookup = {"space": space, "kind": data["kind"], data["via"]: source}
    now = timezone.now()
    LibraryEntry.objects.filter(**lookup, expires_at__lte=now).delete()
    expires = now + timedelta(days=30) if data["kind"] == "memory" else None
    entry, created = LibraryEntry.objects.get_or_create(**lookup, defaults={"expires_at": expires})
    return reply(request, "library.save", 201 if created else 200, entry_info(entry), item_id=entry.pk,
                 grant_id=entry.grant_id, resource_id=entry.resource_id or source.resource_id)


def with_text(rows):
    return rows.annotate(body=Coalesce("resource__text", "grant__resource__text")).select_related("grant")


@endpoint("library.search", ["POST"])
@transaction.atomic
def search(request, space_id):
    space = own_space(request.user, space_id)
    if space is None:
        return reply(request, "library.search", 404)
    data = fields(request, ("query",))
    if not data or not data["query"].strip() or len(data["query"]) > 128:
        return reply(request, "library.search", 400)
    rows = with_text(visible_entries(space, request.user)).annotate(
        position=StrIndex("body", Value(data["query"]))).filter(position__gt=0).order_by("pk")
    results = []
    for entry in rows[:50]:
        start = max(0, entry.position - 1 - 32)
        results.append({**entry_info(entry), "excerpt": entry.body[start:start + 160]})
    return reply(request, "library.search", 200, {"results": results})


@endpoint("library.read", ["GET"])
@transaction.atomic
def read_entry(request, space_id, item_id):
    rows = visible_entries(space_id, request.user)
    entry = with_text(rows).filter(pk=item_id).first()
    if entry is None:
        return reply(request, "library.read", 404)
    return reply(request, "library.read", 200, {**entry_info(entry), "text": entry.body},
                 grant_id=entry.grant_id, resource_id=entry.resource_id or entry.grant.resource_id)


@endpoint("library.forget", ["POST"])
@transaction.atomic
def forget_entry(request, space_id, item_id):
    if fields(request, ()) is None:
        return reply(request, "library.forget", 400)
    count, _ = visible_entries(space_id, request.user).filter(pk=item_id).delete()
    if not count:
        return reply(request, "library.forget", 404)
    return reply(request, "library.forget", 200, {"ok": True})


@endpoint("resource.delete", ["POST"])
@transaction.atomic
def delete_source(request, space_id, resource_id):
    if fields(request, ()) is None:
        return reply(request, "resource.delete", 400)
    live = Resource.objects.filter(space__owner=request.user, space_id=space_id, deleted_at=None)
    if not live.filter(pk=resource_id).exists():
        return reply(request, "resource.delete", 404)

    # Retain empty provenance rows for execution history. Clear every same-space
    # descendant before committing, including artifacts which were themselves shared.
    now = timezone.now()
    pending = [resource_id]
    while pending:
        batch, pending = pending[:300], pending[300:]
        live.filter(pk__in=batch).update(text="", deleted_at=now)
        MissionSeat.withdraw_where(Q(run__source_id__in=batch) | Q(run__artifact_id__in=batch)
                                   | Q(agent_step__source_id__in=batch) | Q(release_sheets__source_id__in=batch))
        affected = DecisionTask.objects.filter(Q(run__source_id__in=batch) | Q(run__artifact_id__in=batch))
        JointDecision.objects.filter(pk__in=affected.filter(position__gt=0).values("decision_id")).update(
            summary="", summary_version="", summarized_at=None)
        affected.update(
            result="", proof=None, run=None, state="running", submitted_at=None, accepted_at=None, revision=F("revision") + 1)
        grants = ReadGrant.objects.filter(resource_id__in=batch)
        LibraryEntry.objects.filter(Q(resource_id__in=batch) | Q(grant__in=grants)).delete()
        grants.filter(revoked_at=None).update(revoked_at=now)
        children = live.filter(origin__source_id__in=batch).values_list("pk", flat=True)
        pending.extend(children)
    return reply(request, "resource.delete", 200, {"ok": True})
