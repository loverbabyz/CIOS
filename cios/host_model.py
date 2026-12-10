"""Request bounded inference over the desktop-owned pipe. No provider configuration is read here."""
import json
import os
import re
import threading
import time
import uuid

from django.conf import settings
from django.db import transaction

from . import local_model, offline_models
from .api import endpoint, fields, reply
from .models import Space
from .model_worker import specification


# Only desktop.host.serve attaches this process to a private pipe.
attached = threading.Event()
write_lock = threading.Lock()
pending_lock = threading.Lock()
pending = {}


def send(event):
    data = (json.dumps(event, ensure_ascii=False) + "\n").encode()
    with write_lock:
        while data:
            data = data[os.write(1, data):]


def deliver(data):
    with pending_lock:
        call = pending.get(data.get("modelReply"))
        if call:
            event, result = call
            result.update(data)
            event.set()


def disconnected():
    attached.clear()
    with pending_lock:
        for event, result in pending.values():
            result.update(ok=False, error="unavailable")
            event.set()


def exchange(op, *, authorized=None, **body):
    if not settings.CIOS_NATIVE_CHAT or not attached.is_set():
        raise local_model.ModelError()
    key = str(uuid.uuid4())
    event, result = threading.Event(), {}
    with pending_lock:
        pending[key] = event, result
    try:
        send({"modelRequest": key, "op": op, **body})
        deadline = time.monotonic() + (local_model.LIMIT if op == "generate" else 5)
        while not event.wait(min(1, max(0, deadline - time.monotonic()))):
            if time.monotonic() >= deadline or (authorized is not None and not authorized()):
                send({"modelCancel": key})
                raise local_model.ModelError(409 if time.monotonic() < deadline else 503)
        if result.get("ok") is not True:
            raise local_model.ModelError({"busy": 429, "changed": 409}.get(result.get("error"), 503))
        return result
    except OSError as error:
        raise local_model.ModelError() from error
    finally:
        with pending_lock:
            pending.pop(key, None)


def identity(data):
    ids = (data.get("provider"), data.get("model"))
    digest = data.get("routeDigest")
    if (not all(isinstance(v, str) and 0 < len(v) <= cap and v == v.strip()
                and " / " not in v and all(c.isprintable() for c in v) for v, cap in zip(ids, (160, 256)))
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
            or digest == local_model.DIGEST):
        raise local_model.ModelError()
    return local_model.Route("DSH · " + " / ".join(ids), digest)


def current():
    data = exchange("status")
    if data.get("available") is not True:
        raise local_model.ModelError()
    return identity(data)


def generate(route, mode, payload, authorized=None):
    system, schema = specification(mode, payload)
    system += "\n请只输出一个符合以下 JSON Schema 的 JSON 对象。\n" + json.dumps(schema, ensure_ascii=False)
    provider, model = route.name.removeprefix("DSH · ").split(" / ", 1)
    if authorized is not None and not authorized():
        raise local_model.ModelError(409)
    result = exchange("generate", provider=provider, model=model, routeDigest=route.digest, system=system,
                      prompt=json.dumps(payload, ensure_ascii=False), maxTokens=1024, authorized=authorized)
    if authorized is not None and not authorized():
        raise local_model.ModelError(409)
    if identity(result) != route or not isinstance(result.get("text"), str) or len(result["text"]) > 16000:
        raise local_model.ModelError()
    return json.loads(result["text"])


@endpoint("model.catalog", ["GET"])
def offline_catalog(request, space_id):
    space = Space.objects.filter(pk=space_id, owner=request.user).first()
    if not space:
        return reply(request, "model.catalog", 404)
    selected = space.model_preference
    return reply(request, "model.catalog", 200, {
        "selected": {k: selected[k] for k in ("name", "digest")} if selected else None,
        "offline": local_model.MODEL, "offlineModels": [{"name": local_model.MODEL, "digest": local_model.DIGEST},
            *offline_models.catalog(local_model.library())]})


@endpoint("model.preference", ["GET", "POST"])
def preference(request, space_id):
    space = Space.objects.filter(pk=space_id, owner=request.user).first()
    desktop = settings.CIOS_NATIVE_CHAT and attached.is_set()
    if not space or (request.method == "GET" and not desktop):
        return reply(request, "model.preference", 404)
    if request.method == "POST":
        data = fields(request, ("use",), optional=("routeDigest",))
        if not data or data["use"] not in ("dsh", "offline"):
            return reply(request, "model.preference", 400)
        before = space.model_preference
        if data["use"] == "dsh":
            if not desktop:
                return reply(request, "model.preference", 404)
            try:
                route = current()
            except local_model.ModelError as error:
                return reply(request, "model.preference", error.status)
            if route.digest != data.get("routeDigest"):
                return reply(request, "model.preference", 409)
            choice = {"name": route.name, "digest": route.digest}
        elif data.get("routeDigest", local_model.DIGEST) != local_model.DIGEST:
            choice = offline_models.entry(local_model.library(), data["routeDigest"])
            if choice is None:
                return reply(request, "model.preference", 409)
        else:
            choice = None
        space.model_preference = {**choice, "consent": str(uuid.uuid4())} if choice else None
        with transaction.atomic():
            current_preference = Space.objects.values_list("model_preference", flat=True).get(pk=space.pk)
            if current_preference != before:
                return reply(request, "model.preference", 409)
            space.save(update_fields=["model_preference"])
        return reply(request, "model.preference", 200, {"ok": True})
    try:
        route = current()
    except local_model.ModelError:
        route = None
    selected = space.model_preference
    return reply(request, "model.preference", 200, {"selected": {k: selected[k] for k in ("name", "digest")} if selected else None,
        "offline": local_model.MODEL, "available": {"name": route.name, "digest": route.digest} if route else None})
