"""Browser compatibility endpoints for the App plugin assets."""
import json
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from . import host_model


@require_safe
def home(request, workbench=False):
    username = request.user.get_username() if request.user.is_authenticated else ""
    response = render(request, "home.html", {"username": username, "workbench": workbench,
                                                  "model_bridge": host_model.attached.is_set(),
                                                  "native_chat": settings.CIOS_NATIVE_CHAT, "enterprise": settings.ENTERPRISE})
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response["Referrer-Policy"] = "no-referrer"
    return response


DESKTOP = Path(__file__).resolve().parent.parent / "desktop"
ASSETS = {
    "session.js": "accounts/assets/session.js",
    "workbench.css": "dsh-plugin/assets/workbench.css",
    "style.css": "dsh-plugin/assets/style.css",
    "cases.js": "features/cios-diagnostic-cases/assets/cases.js",
    **{name: f"features/cios-family-notebook/assets/{name}"
       for name in ("app.js", "personal.js", "availability.js")},
}


def workbench_scripts():
    scripts = [(DESKTOP / "dsh-plugin/assets/navigation.js").read_bytes()]
    descriptors = []
    for source in (DESKTOP / "features").glob("*/descriptor.json"):
        definition = json.loads(source.read_text(encoding="utf8"))
        descriptors.append((definition["order"], source.parent, definition["workbench"]))
    for _, package, files in sorted(descriptors):
        scripts.extend((package / name).read_bytes() for name in files)
    scripts.append(b"startWorkbench().catch(err => announce(err.message));")
    return b"\n".join(scripts)


@require_safe
def asset(request, name, mime):
    # Name and MIME type come from fixed compatibility routes.
    content = workbench_scripts() if name == "workbench.js" else (DESKTOP / ASSETS[name]).read_bytes()
    return HttpResponse(content, content_type=f"{mime}; charset=utf-8")
