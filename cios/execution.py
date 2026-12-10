import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import dkra
from .api import endpoint, fields, reply
from .models import AuditEvent, Execution, InvocationPermit, Resource, Space
from cios_app.components.releases import history
from .runtime import run_module
from cios_app.spaces.sharing import identifier
from .wasm_worker import TIMEOUT


def run_data(run):
    component = run.permit.component
    return {"id": run.pk, "requestId": run.request_key, "status": run.status,
            "component": component.pk, "version": component.version, "sha256": component.digest,
            "release": run.release_id, "input": run.source_id,
            "artifact": run.artifact_id, "error": run.error or None}


def expire_stale(now):
    stale = Execution.objects.filter(status="running", deadline__lte=now)
    for run in stale.select_related("permit"):
        AuditEvent.objects.create(action="run.expire", method="SYSTEM", status=408,
                                  run_ref=run.pk, space_ref=run.space_id, resource_ref=run.source_id,
                                  component_ref=run.permit.component_id, grant_ref=run.permit_id, item_ref=run.release_id)
    stale.update(status="failed", error="TIMEOUT", finished_at=now)


def permitted_components(user):
    return InvocationPermit.objects.filter(
        user=user, revoked_at=None, component__manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN,
    ).select_related("component").order_by("component__name", "component__version")


@endpoint("component.list", ["GET"])
def catalog(request):
    return reply(request, "component.list", 200, {"components": [
        {"id": p.component_id, "manifest": p.component.manifest, "sha256": p.component.digest}
        for p in permitted_components(request.user)]})


@endpoint("run.inspect", ["GET"])
@transaction.atomic
def inspect_run(request, space_id, run_id):
    expire_stale(timezone.now())
    run = Execution.objects.filter(pk=run_id, space_id=space_id, space__owner=request.user).first()
    if run is None:
        return reply(request, "run.inspect", 404)
    return reply(request, "run.inspect", 200, run_data(run), component_id=run.permit.component_id, item_id=run.release_id)


@endpoint("run.invoke", ["POST"])
def invoke(request, space_id, component_id=None, release_name=None):
    data = fields(request, ("requestId",), optional=("resource", "example"))
    return invoke_data(request, space_id, component_id, release_name, data)


def invoke_data(request, space_id, component_id, release_name, data, *, scope=None, on_finish=None, runner=None):
    def respond(action, status, data=None, **refs):
        return reply(request, action, status, data, space_id=space_id, **refs)

    if (not data or ("example" in data) == ("resource" in data) or not (key := identifier(data["requestId"]))
            or ("example" in data and (data["example"] not in dkra.SAMPLE_NAMES.values() or component_id is None))):
        return respond("run.invoke", 400)
    requested_resource = identifier(data["resource"]) if "resource" in data else None
    with transaction.atomic():
        if scope is not None and not scope():
            return respond("run.invoke", 409)
        now = timezone.now()
        inputs = Resource.objects.filter(space_id=space_id, space__owner=request.user, deleted_at=None)
        source = inputs.filter(pk=requested_resource).first() if "resource" in data else None
        if "resource" in data and source is None:
            return respond("run.invoke", 404, resource_id=requested_resource)
        previous = Execution.objects.filter(space_id=space_id, request_key=key).select_related("release").first()
        release = None
        if release_name is not None:
            # A retry uses the original release even after the channel moves. The
            # original permit must still be live; regranting creates a different permit.
            if previous and previous.release_id and previous.release.name == release_name:
                release = previous.release
            else:
                release = history().filter(name=release_name).order_by("-revision").first()
            if release is None:
                return respond("run.invoke", 404, resource_id=source.pk)
            component_id = release.component_id
        permit = InvocationPermit.objects.filter(
            component_id=component_id, user=request.user, revoked_at=None,
            component__manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN,
        ).select_related("component").first()
        if permit is None:
            return respond("run.invoke", 404, resource_id=requested_resource,
                         component_id=component_id, item_id=release.pk if release else None)
        if "example" in data:
            if (settings.CIOS_TRUST_DOMAIN != "enterprise" or permit.component.manifest["spec"]["adapter"] != dkra.ADAPTER
                    or permit.component.version != "0.5.0" or not Space.objects.filter(pk=space_id, owner=request.user).exists()):
                return respond("run.invoke", 404)
            sample = dkra.sample_text(data["example"])
            matching = inputs.filter(text=sample)
            source = (matching.filter(pk=previous.source_id) if previous else matching).order_by("pk").first()
        expire_stale(now)
        if previous:
            if (source is None or previous.source_id != source.pk or previous.permit_id != permit.pk
                    or previous.release_id != (release.pk if release else None)):
                return respond("run.invoke", 409)
            if previous.status == "running":
                previous.refresh_from_db()
            if on_finish is not None and previous.status in ("failed", "cancelled"):
                on_finish(previous)
            return respond("run.replay", 200, run_data(previous), run_id=previous.pk,
                         component_id=component_id, item_id=previous.release_id)
        if Execution.objects.filter(status="running").count() >= 4:
            return respond("run.invoke", 429)
        if source is None:
            source = Resource.objects.create(space_id=space_id, text=sample)
        run = Execution.objects.create(space_id=space_id, permit=permit, source=source, request_key=key, release=release,
                                       deadline=now + timedelta(seconds=TIMEOUT + 5))
        AuditEvent.objects.create(actor=request.user, action="run.start", method="POST", status=202,
                                  space_ref=space_id, resource_ref=source.pk, grant_ref=permit.pk,
                                  component_ref=component_id, run_ref=run.pk, item_ref=run.release_id)
        if scope is not None:
            AuditEvent.objects.create(actor=request.user, action="diagnosis.authorize", method="POST", status=202,
                space_ref=space_id, resource_ref=source.pk, grant_ref=permit.pk, component_ref=component_id,
                run_ref=run.pk, item_ref=request.resolver_match.kwargs["item_id"])

    def authorized():
        return (scope is None or scope()) and Execution.objects.filter(
            pk=run.pk, status="running", deadline__gt=timezone.now(), permit__revoked_at=None,
            permit__user_id=request.user.pk, permit__user__is_active=True,
            source__space_id=space_id, source__deleted_at=None, space__owner_id=request.user.pk).exists()

    try:
        result = (runner or run_module)(permit.component, source.text, authorized)
    except OSError:
        result = {"error": "RUNTIME_FAILURE"}
    with transaction.atomic():
        run.refresh_from_db()
        if run.status == "running":
            if run.deadline <= timezone.now():
                result = {"error": "TIMEOUT"}
            elif not authorized():
                result = {"error": "ACCESS_REVOKED"}
            run.error = result.get("error", "")
            if run.error:
                run.status = "cancelled" if run.error == "ACCESS_REVOKED" else "failed"
            else:
                run.artifact = Resource.objects.create(space_id=space_id, text=json.dumps(result))
                run.status = "succeeded"
            run.finished_at = timezone.now()
            run.save(update_fields=["error", "status", "artifact", "finished_at"])
            if on_finish is not None and scope():
                on_finish(run)
        return respond("run.finish", 201, run_data(run), resource_id=run.artifact_id, component_id=component_id,
                     grant_id=permit.pk, run_id=run.pk, item_id=run.release_id)
