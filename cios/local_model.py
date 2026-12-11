"""Pinned inference routes share the same constrained outputs and checks."""
import hashlib
import json
import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import offline_models
from .offline_models import DIGEST, FILENAME, MODEL

LIMIT = 120
SLOT = threading.BoundedSemaphore(1)


class ModelError(Exception):
    def __init__(self, status=503):
        self.status = status


def directory():
    return Path(os.getenv("CIOS_MODEL_DIR", Path(__file__).resolve().parents[1] / ".local/inference")).resolve()


def library():
    from django.conf import settings
    state = settings.STATE_DIR.parent if settings.ENTERPRISE else settings.STATE_DIR
    return Path(os.environ.get("CIOS_MODEL_LIBRARY", state / "offline-models"))


@lru_cache(maxsize=16)
def verified(path, inode, size, modified, changed, digest):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def valid(value, cap):
    if not isinstance(value, str) or not value.strip() or len(value) > cap or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def checked_review(result, passages, answer):
    if (not isinstance(result, dict) or set(result) != {"passage", "verdict", "reason"}
            or result["verdict"] not in ("supported", "needs_review") or not valid(result["reason"], 240)
            or not isinstance(result["passage"], str)):
        raise ModelError()
    quote = passages.get(result["passage"], "")
    if not quote.strip():
        return {"quote": "", "verdict": "needs_review", "reason": "未定位到可佐证结论的原文，请本人核对。"}
    # A model can affirm a contradictory quantity. Derived or differently formatted numbers
    # also need human review when they cannot be read directly from the cited passage.
    numeric_literal = r"[+−-]?\d+(?:[.,]\d+)*"
    if set(re.findall(numeric_literal, answer)) - set(re.findall(numeric_literal, quote)):
        return {"quote": quote, "verdict": "needs_review", "reason": "草稿中有数值未在引文中直接出现，请核对原文或计算依据。"}
    return {"quote": quote, "verdict": result["verdict"], "reason": result["reason"]}


@dataclass(frozen=True)
class Route:
    name: str
    digest: str
    user_id: int | None = field(default=None, compare=False)
    consent: str = field(default="", compare=False)

    platform_default: bool = field(default=False, compare=False)

    @property
    def dsh(self):
        return (self.name.startswith("DSH · ") and " / " in self.name and self.digest != DIGEST
                and bool(re.fullmatch("[0-9a-f]{64}", self.digest)))

    @property
    def imported(self):
        return self.name.startswith(offline_models.PREFIX) and bool(re.fullmatch("[0-9a-f]{64}", self.digest))

    @property
    def supported(self):
        return self == OFFLINE or self.dsh or self.imported

    def choice_active(self):
        if self.platform_default:
            from .host_model import exchange
            try:
                return exchange("status", offlineOnly=True).get("offlineDigest") == self.digest
            except ModelError:
                return False
        if self.user_id is None:
            return True
        from .models import Space
        return Space.objects.filter(owner_id=self.user_id, model_preference={
            "name": self.name, "digest": self.digest, "consent": self.consent}).exists()

    def infer(self, mode, payload, authorized=None):
        if self == OFFLINE and not self.platform_default:
            return infer(mode, payload)
        if not self.supported:
            raise ModelError(409)
        def allowed():
            return self.choice_active() and (authorized is None or authorized())
        return infer(mode, payload, route=self, authorized=allowed)


OFFLINE = Route(MODEL, DIGEST)


def selected(user_id):
    from .models import Space
    saved = Space.objects.values_list("model_preference", flat=True).get(owner_id=user_id)
    from . import host_model
    status = None
    if host_model.attached.is_set():
        external = saved and saved["name"].startswith("DSH · ")
        status = host_model.exchange("status", offlineOnly=not external)
        digest = status.get("offlineDigest")
        if digest is not None:
            if digest == DIGEST:
                return Route(MODEL, DIGEST, platform_default=True)
            entry = offline_models.entry(library(), digest)
            if not entry:
                raise ModelError()
            return Route(entry["name"], digest, platform_default=True)
    if not saved:
        return OFFLINE
    route = Route(saved["name"], saved["digest"])
    if route.imported:
        if offline_models.entry(library(), route.digest) != {"name": route.name, "digest": route.digest}:
            raise ModelError()
    else:
        if status is None or status.get("available") is not True:
            raise ModelError()
        if host_model.identity(status) != route:
            raise ModelError(409)
    if not saved.get("consent"):
        raise ModelError(409)
    return Route(route.name, route.digest, user_id, saved["consent"])


def ticket_status(user_id, route, consent):
    """A new publication requires the still-current choice. Existing runs keep their original route."""
    try:
        choice = selected(user_id)
    except ModelError as error:
        return error.status
    return 200 if choice == route and choice.consent == consent else 409


def mission_route(mission):
    if not mission.plan_digest and not mission.model_name and not mission.model_digest:
        return OFFLINE
    return Route(mission.model_name, mission.model_digest)


def infer(mode, payload, *, route=OFFLINE, authorized=None):
    if not SLOT.acquire(blocking=False):
        raise ModelError(429)
    try:
        if mode == "review":
            payload = payload.copy()
            source = payload.pop("source")
            payload["passages"] = {str(i // 128 + 1): source[i:i + 128] for i in range(0, len(source), 128)}
        if route == OFFLINE or route.imported:
            if os.getenv("CIOS_DSH_MODEL_BRIDGE") == "1":
                from .host_model import exchange
                if exchange("offline-check").get("available") is not True:
                    raise ModelError()
            base = directory()
            if route.imported:
                if offline_models.entry(library(), route.digest) != {"name": route.name, "digest": route.digest}:
                    raise ModelError()
                path = library() / route.digest / "model.gguf"
            else:
                path = base / FILENAME
            s = path.stat()
            if not verified(path, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, route.digest):
                raise ModelError()
            interpreter = os.environ.get("CIOS_MODEL_PYTHON") or str(base / "venv/bin/python")
            if authorized is not None and not authorized():
                raise ModelError(409)
            result = offline_models.worker(interpreter, path, mode, payload, LIMIT, offline_only=route.imported)
            if authorized is not None and not authorized():
                raise ModelError(409)
        else:
            from .host_model import generate
            result = generate(route, mode, payload, authorized)
        if mode == "flow-labels":
            if (not isinstance(result, dict) or result.keys() != payload["events"].keys()
                    or not all(valid(v, 48) and v.isprintable() for v in result.values())):
                raise ModelError()
            return result
        if mode == "file-focus":
            if not isinstance(result, dict) or set(result) != {"focus"} or result["focus"] not in [*payload["options"], "none"]:
                raise ModelError()
            return result["focus"]
        if mode == "case-question":
            if result not in ({"intent": k} for k in ("rules", "counts", "action", "unsupported")):
                raise ModelError()
            return result["intent"]
        if mode == "diagnostic-route":
            if result not in ({"capability": "unsupported"}, {"capability": "analyze-events"}):
                raise ModelError()
            return result["capability"]
        if mode == "coverage":
            allowed = {"missing", "flow", *payload["steps"]}
            if (not isinstance(result, dict) or result.keys() != payload["requirements"].keys() or
                    any(not isinstance(v, str) or v not in allowed for v in result.values())):
                raise ModelError()
            return result
        if mode in ("plan", "split"):
            keys = ["step" + str(i + 1) for i in range(payload["members"])]
            if not isinstance(result, dict) or set(result) != set(keys):
                raise ModelError()
            steps = [result[k] for k in keys]
            if not all(isinstance(s, dict) and set(s) == {"task", "criterion"}
                       and all(valid(v, 240) for v in s.values()) for s in steps):
                raise ModelError()
            if mode == "split" and len({step["task"].strip().casefold() for step in steps}) != len(steps):
                raise ModelError()
            return steps
        if mode == "review":
            return checked_review(result, payload["passages"], payload["answer"])
        if not isinstance(result, dict) or set(result) != {"summary"} or not valid(result["summary"], 320):
            raise ModelError()
        return result["summary"].strip()
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        raise ModelError() from exc
    finally:
        SLOT.release()
