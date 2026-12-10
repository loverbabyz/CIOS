"""Domain session service for the CIOS accounts plugin."""
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.middleware.csrf import get_token

from cios.api import endpoint, fields, reply


@endpoint("session.csrf", ["GET"], public=True)
def session(request):
    from cios import host_model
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
