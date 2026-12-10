import json
from functools import wraps

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token

from .models import AuditEvent, Resource, Space


class PrivateResponseMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.get_host()
        response = self.get_response(request)
        response["Cache-Control"] = "private, no-store"
        return response


ERRORS = {
    400: "invalid_request", 401: "authentication_required",
    403: "forbidden", 404: "not_found", 405: "method_not_allowed",
    409: "request_conflict", 429: "busy", 503: "model_unavailable",
}


def reply(request, action, status, data=None, *, resource_id=None, space_id=None,
          member_id=None, grant_id=None, component_id=None, run_id=None, item_id=None, reminder_id=None,
          activity_revision=None, report_version=None):
    route = request.resolver_match
    params = route.kwargs if route else {}
    actor = request.user if request.user.is_authenticated else None
    methods = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
    event = AuditEvent.objects.create(
        actor=actor, action=action, status=status, activity_revision=activity_revision, report_version=report_version,
        method=request.method if request.method in methods else "OTHER",
        space_ref=space_id or params.get("space_id"),
        resource_ref=resource_id or params.get("resource_id"),
        member_ref=member_id or params.get("member_id"),
        grant_ref=grant_id or params.get("grant_id"),
        component_ref=component_id or params.get("component_id"),
        run_ref=run_id or params.get("run_id"),
        item_ref=item_id or params.get("item_id"),
        reminder_ref=reminder_id or params.get("reminder_id"),
    )
    payload = {"error": ERRORS[status]} if data is None else data
    response = JsonResponse(payload, status=status)
    response["X-Audit-ID"] = str(event.pk)
    return response


def endpoint(action, methods, *, public=False):
    def decorate(view):
        @wraps(view)
        def wrapped(request, **params):
            if not public and not request.user.is_authenticated:
                return reply(request, action, 401)
            if request.method not in methods:
                response = reply(request, action, 405)
                response["Allow"] = ", ".join(methods)
                return response
            if request.GET:
                return reply(request, action, 400)
            return view(request, **params)
        return wrapped
    return decorate


def fields(request, names, *, string_lists=(), optional=()):
    if request.content_type != "application/json":
        return None
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (ValueError, RequestDataTooBig, RecursionError):
        return None
    if not isinstance(data, dict) or not set(names) <= data.keys() or data.keys() - set(names) - set(optional):
        return None
    for name, value in data.items():
        if name in string_lists and not isinstance(value, list):
            return None
        for item in value if name in string_lists else [value]:
            if not isinstance(item, str) or not item or "\x00" in item:
                return None
            try:
                item.encode("utf-8")
            except UnicodeEncodeError:
                return None
    return data


def csrf_denied(request, reason=""):
    return reply(request, "csrf.deny", 403)


def not_found(request, exception):
    return reply(request, "route.unknown", 404)


@endpoint("session.csrf", ["GET"], public=True)
def session(request):
    from . import host_model
    return reply(request, "session.csrf", 200, {"csrfToken": get_token(request),
                                               "trustDomain": settings.CIOS_TRUST_DOMAIN,
                                               "username": request.user.get_username() if request.user.is_authenticated else "",
                                               "nativeChat": settings.CIOS_NATIVE_CHAT,
                                               "modelBridge": host_model.attached.is_set()})


@endpoint("session.login", ["POST"], public=True)
def sign_in(request):
    data = fields(request, ("username", "password"))
    if data is None:
        return reply(request, "session.login", 400)
    user = authenticate(request, **data)
    if user is None:
        return reply(request, "session.login", 401)
    login(request, user)
    return reply(request, "session.login", 200, {"csrfToken": get_token(request)})


@endpoint("session.logout", ["POST"])
@transaction.atomic
def sign_out(request):
    response = reply(request, "session.logout", 200, {"ok": True})
    logout(request)
    return response


@endpoint("space.me", ["GET"])
def me(request):
    space = Space.objects.filter(owner=request.user).first()
    if space is None:
        return reply(request, "space.me", 404)
    return reply(request, "space.me", 200, {"space": str(space.pk)})


@endpoint("resources", ["GET", "POST"])
@transaction.atomic
def resources(request, space_id):
    creating = request.method == "POST"
    action = "resource.create" if creating else "resource.list"
    space = Space.objects.filter(owner=request.user, pk=space_id).first()
    if space is None:
        return reply(request, action, 404)
    if creating:
        data = fields(request, ("text",))
        if data is None or len(data["text"]) > 2000:
            return reply(request, action, 400)
        item = Resource.objects.create(space=space, text=data["text"])
        return reply(request, action, 201, {"id": str(item.pk)}, resource_id=item.pk)
    ids = Resource.objects.filter(space=space, deleted_at=None).order_by("pk").values_list("pk", flat=True)
    return reply(request, action, 200, {"ids": list(ids)})


@endpoint("resource.read", ["GET"])
def resource(request, space_id, resource_id):
    item = Resource.objects.filter(pk=resource_id, space_id=space_id, space__owner=request.user,
                                   deleted_at=None).first()
    if item is None:
        return reply(request, "resource.read", 404)
    return reply(request, "resource.read", 200, {"id": str(item.pk), "text": item.text})
