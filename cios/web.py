from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from . import host_model


@require_safe
def home(request, workbench=False):
    username = request.user.get_username() if request.user.is_authenticated else ""
    response = render(request, "cios/home.html", {"username": username, "workbench": workbench,
                                                  "model_bridge": host_model.attached.is_set(),
                                                  "native_chat": settings.CIOS_NATIVE_CHAT, "enterprise": settings.ENTERPRISE})
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response["Referrer-Policy"] = "no-referrer"
    return response


@require_safe
def asset(request, name, mime):
    # Both arguments come from fixed routes in urls.py.
    content = (Path(__file__).parent / "web_assets" / name).read_bytes()
    return HttpResponse(content, content_type=f"{mime}; charset=utf-8")
