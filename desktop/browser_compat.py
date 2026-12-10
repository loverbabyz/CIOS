"""Standalone browser client. Only service requests are delegated to Django."""
import json
import re
from pathlib import Path

DESKTOP = Path(__file__).resolve().parent
ASSETS = {
    "/": "browser-compat/home.html", "/workbench/": "browser-compat/home.html",
    "/client/start.js": "browser-compat/start.js", "/client/account.js": "accounts/assets/bootstrap.js",
    "/workbench/style.css": "dsh-plugin/assets/workbench.css",
    "/workbench/cases.js": "features/cios-diagnostic-cases/assets/cases.js",
    "/web/style.css": "dsh-plugin/assets/style.css",
    **{f"/web/{name}.js": f"features/cios-family-notebook/assets/{name}.js" for name in ("personal","availability","app")},
}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
          "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def browser_client(service, *, enterprise):
    files = {url: (DESKTOP / file).read_bytes() for url, file in ASSETS.items()
             if not (url.startswith("/web/") and enterprise)}
    sources = []
    for entry in json.loads((DESKTOP / "distribution.json").read_text()):
        path = entry.get("source", "")
        if path.startswith("features/"):
            plugin = DESKTOP / path
            descriptor = json.loads((plugin / "descriptor.json").read_text())
            sources.append((descriptor["order"], plugin, descriptor["workbench"]))
    scripts = [(DESKTOP / "dsh-plugin/assets/navigation.js").read_bytes()]
    for _, plugin, names in sorted(sources):
        scripts.extend((plugin / name).read_bytes() for name in names)
    files["/workbench/app.js"] = b"\n".join([*scripts, b"startWorkbench().catch(err => announce(err.message));"])
    files["/workbench/session.js"] = b"\n".join((DESKTOP / "accounts/assets" / name).read_bytes()
                                                for name in ("view-controls.js", "session.js"))

    def application(environ, start_response):
        url = environ.get("PATH_INFO", "")
        if url not in files:
            return service(environ, start_response)
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", environ.get("HTTP_HOST", "")):
            start_response("400 Bad Request", [("Cache-Control", "no-store")])
            return [b""]
        mime = "text/javascript" if url.endswith(".js") else "text/css" if url.endswith(".css") else "text/html"
        headers = [("Content-Type", mime + "; charset=utf-8"), ("Cache-Control", "private, no-store"),
                   ("Content-Security-Policy", POLICY), ("Referrer-Policy", "no-referrer"),
                   ("X-Content-Type-Options", "nosniff")]
        if environ["REQUEST_METHOD"] not in {"GET", "HEAD"}:
            start_response("405 Method Not Allowed", [*headers, ("Allow", "GET, HEAD")])
            return [b""]
        start_response("200 OK", [*headers, ("Content-Length", str(len(files[url])))])
        return [b"" if environ["REQUEST_METHOD"] == "HEAD" else files[url]]

    return application


def demo_server(*, background=False):
    from django.conf import settings
    from django.core.wsgi import get_wsgi_application
    from cios.loopback import demo_server as listen
    return listen(background=background, application=browser_client(get_wsgi_application(), enterprise=settings.ENTERPRISE))


def main():
    import argparse
    import os
    import django
    from django.conf import settings
    from django.core.management import call_command

    parser = argparse.ArgumentParser(description="Open the standalone CIOS client on loopback.")
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Invalid loopback port")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cios.settings")
    django.setup()
    if settings.ENTERPRISE:
        from cios.management.commands.runserver import Command
    else:
        from cios.management.commands.runfamily import Command

    class BrowserServer(Command):
        def get_handler(self, *args, **options):
            return browser_client(super().get_handler(*args, **options), enterprise=settings.ENTERPRISE)

    call_command(BrowserServer(), f"127.0.0.1:{args.port}", use_reloader=False)


if __name__ == "__main__":
    main()
