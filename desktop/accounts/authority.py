"""Authenticate desktop unlocks against the selected CIOS domain. Secrets travel on stdin."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace


def main():
    engine, state, domain, action = sys.argv[1:]
    if domain not in {"family", "enterprise"}:
        raise ValueError("无效域")
    sys.path.insert(0, engine)
    from desktop.host import check_schema, environment
    environment(Path(state), domain)
    import django
    django.setup()
    check_schema()
    from django.contrib.auth import get_user
    from django.contrib.sessions.backends.db import SessionStore
    from cios.models import Space
    data = json.load(sys.stdin)
    if action == "login":
        from http.cookiejar import CookieJar
        from urllib.request import build_opener, HTTPCookieProcessor, Request
        from urllib.error import HTTPError
        from django.conf import settings
        from cios.loopback import demo_server
        with demo_server() as port:
            origin = f"http://127.0.0.1:{port}"
            cookies = CookieJar()
            client = build_opener(HTTPCookieProcessor(cookies))
            token = json.load(client.open(origin + "/api/session"))["csrfToken"]
            req = Request(origin + "/api/login", json.dumps(data).encode(), headers={
                "Content-Type": "application/json", "X-CSRFToken": token, "Origin": origin})
            try:
                client.open(req).close()
            except HTTPError as exc:
                if exc.code in (400, 401, 403):
                    return {"ok": False}
                raise
            key = next(c.value for c in cookies if c.name == settings.SESSION_COOKIE_NAME)
    elif action in {"verify", "logout"}:
        key = data["key"]
    else:
        raise ValueError("无效操作")
    session = SessionStore(session_key=key)
    request = SimpleNamespace(session=session)
    user = get_user(request)
    if action == "logout":
        from django.contrib.auth import logout
        from django.db import transaction
        from cios.models import AuditEvent
        request.user = user
        with transaction.atomic():
            if user.is_authenticated:
                AuditEvent.objects.create(actor=user, action="session.logout", method="SYSTEM", status=200)
            logout(request)
        return {"ok": True}
    if not user.is_authenticated or not user.is_active:
        return {"ok": False}
    space = Space.objects.get(owner=user)
    return {"ok": True, "username": user.get_username(), "space": str(space.pk), "key": key}


if __name__ == "__main__":
    print(json.dumps(main()))
