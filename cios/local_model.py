"""Narrow, offline interface to the pinned local instruction model."""
import hashlib
import json
import os
import re
import subprocess
import threading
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
    return isinstance(value, str) and 0 < len(value.strip()) <= cap and "\0" not in value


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


def infer(mode, payload):
    if not SLOT.acquire(blocking=False):
        raise ModelError(429)
    try:
        base = directory()
        path = base / FILENAME
        s = path.stat()
        if not verified(path, s.st_ino, s.st_size, s.st_mtime_ns):
            raise ModelError()
        if mode == "review":
            payload = payload.copy()
            source = payload.pop("source")
            payload["passages"] = {str(i // 128 + 1): source[i:i + 128] for i in range(0, len(source), 128)}
        interpreter = os.environ.get("CIOS_MODEL_PYTHON") or str(base / "venv/bin/python")
        child = subprocess.run([interpreter, "-I", "-B",
                                str(Path(__file__).with_name("model_worker.py")), str(path), mode],
                               input=json.dumps(payload, ensure_ascii=False).encode(), stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=LIMIT, check=True,
                               env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})
        result = json.loads(child.stdout)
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
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ModelError() from exc
    finally:
        SLOT.release()
