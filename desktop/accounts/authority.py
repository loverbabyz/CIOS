"""Authenticate desktop unlocks against the selected CIOS domain. Secrets travel on stdin."""
import json
import secrets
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
    from django.contrib.sessions.models import Session
    from django.utils import timezone
    from django.utils.crypto import salted_hmac
    from cios.models import Space
    data = json.load(sys.stdin)
    def device_lookup(token):
        return salted_hmac("cios.desktop.remember", data["binding"] + ":" + token,
                           algorithm="sha256").hexdigest()[:32]

    device_token = None
    if action == "login":
        remember = data.pop("remember", False) is True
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
            credentials = {name: data[name] for name in ("username", "password")}
            req = Request(origin + "/api/login", json.dumps(credentials).encode(), headers={
                "Content-Type": "application/json", "X-CSRFToken": token, "Origin": origin})
            try:
                client.open(req).close()
            except HTTPError as exc:
                if exc.code in (400, 401, 403):
                    return {"ok": False}
                raise
            key = next(c.value for c in cookies if c.name == settings.SESSION_COOKIE_NAME)
    elif action == "resume":
        token = data.get("device_token")
        if not isinstance(token, str) or len(token) != 64:
            return {"ok": False}
        registration = SessionStore(session_key=device_lookup(token))
        key = registration.get("remembered_key")
        if not key:
            return {"ok": False}
    elif action == "claim":
        from django.db import transaction
        with transaction.atomic():
            handoff = Session.objects.select_for_update().filter(
                session_key=data["ticket"], expire_date__gt=timezone.now()).first()
            grant = handoff.get_decoded() if handoff else {}
            if not grant.get("desktop_key"):
                return {"ok": False}
            key = grant["desktop_key"]
            handoff.delete()
    elif action in {"verify", "logout", "handoff"}:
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
            registration = session.get("desktop_registration")
            if registration:
                Session.objects.filter(pk=registration).delete()
            if user.is_authenticated:
                AuditEvent.objects.create(actor=user, action="session.logout", method="SYSTEM", status=200)
            logout(request)
        return {"ok": True}
    if not user.is_authenticated or not user.is_active:
        return {"ok": False}
    if action == "login" and remember:
        from datetime import timedelta
        from django.db import transaction
        expires = timezone.now() + timedelta(days=7)
        device_token = secrets.token_hex(32)
        registration = device_lookup(device_token)
        with transaction.atomic():
            Session.objects.create(session_key=registration, session_data=session.encode({"remembered_key": key}),
                                   expire_date=expires)
            session["desktop_registration"] = registration
            session.set_expiry(expires)
            session.save()
    if action == "handoff":
        handoff = SessionStore()
        handoff["desktop_key"] = key
        handoff["remember"] = data.get("remember") is True
        handoff.set_expiry(60)
        handoff.create()
        return {"ok": True, "ticket": handoff.session_key}
    space = Space.objects.get(owner=user)
    return {"ok": True, "username": user.get_username(), "space": str(space.pk), "key": key,
            "device_token": device_token, "remember": action == "claim" and grant.get("remember") is True}


if __name__ == "__main__":
    print(json.dumps(main()))
