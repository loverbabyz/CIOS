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

MODEL = "Qwen2.5-1.5B-Instruct Q4_K_M"
FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DIGEST = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
LIMIT = 120
SLOT = threading.BoundedSemaphore(1)


class ModelError(Exception):
    def __init__(self, status=503):
        self.status = status


def directory():
    return Path(os.getenv("CIOS_MODEL_DIR", Path(__file__).resolve().parents[1] / ".local/inference")).resolve()


@lru_cache(maxsize=2)
def verified(path, inode, size, modified):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == DIGEST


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

    @property
    def dsh(self):
        return (self.name.startswith("DSH · ") and " / " in self.name and self.digest != DIGEST
                and bool(re.fullmatch("[0-9a-f]{64}", self.digest)))

    @property
    def supported(self):
        return self == OFFLINE or self.dsh

    def choice_active(self):
        if self.user_id is None:
            return True
        from .models import Space
        return Space.objects.filter(owner_id=self.user_id, model_preference={
            "name": self.name, "digest": self.digest, "consent": self.consent}).exists()

    def infer(self, mode, payload, authorized=None):
        if self == OFFLINE:
            return infer(mode, payload)
        if not self.dsh:
            raise ModelError(409)
        def allowed():
            return self.choice_active() and (authorized is None or authorized())
        return infer(mode, payload, route=self, authorized=allowed)


OFFLINE = Route(MODEL, DIGEST)


def selected(user_id):
    from .models import Space
    saved = Space.objects.values_list("model_preference", flat=True).get(owner_id=user_id)
    if not saved:
        return OFFLINE
    from .host_model import current
    route = current()
    if route != Route(saved["name"], saved["digest"]) or not saved.get("consent"):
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
        if route == OFFLINE:
            base = directory()
            path = base / FILENAME
            s = path.stat()
            if not verified(path, s.st_ino, s.st_size, s.st_mtime_ns):
                raise ModelError()
            interpreter = os.environ.get("CIOS_MODEL_PYTHON") or str(base / "venv/bin/python")
            child = subprocess.run([interpreter, "-I", "-B",
                                    str(Path(__file__).with_name("model_worker.py")), str(path), mode],
                                   input=json.dumps(payload, ensure_ascii=False).encode(), stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=LIMIT, check=True,
                                   env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})
            result = json.loads(child.stdout)
        else:
            from .host_model import generate
            result = generate(route, mode, payload, authorized)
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
