"""Supervise one import-free Wasm invocation. No credentials or DB path enter the child."""
import base64
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .wasm_worker import TIMEOUT
from . import dkra


def shared_metrics(component, payload):
    """Project only reviewable fields from the registered adapter's private output."""
    if component.manifest["spec"]["adapter"] == dkra.ADAPTER:
        return dkra.shared_metrics(payload)
    return {"value": payload["value"]} if type(payload.get("value")) is int else {}


def run_module(component, text, authorized):
    if component.manifest["spec"]["adapter"] == dkra.ADAPTER:
        return dkra.run(component, text, authorized, supervise)
    binary = bytes(component.wasm)
    if hashlib.sha256(binary).hexdigest() != component.digest:
        return {"error": "INTEGRITY_FAILURE"}
    payload = json.dumps({"wasm": base64.b64encode(binary).decode("ascii"), "text": text}).encode()
    result = supervise(Path(__file__).with_name("wasm_worker.py"), payload, authorized)
    if "error" in result or type(result.get("value")) is int:
        return result
    return {"error": "RUNTIME_FAILURE"}


def supervise(worker, payload, authorized, prepare=None, *, timeout=None, output_limit=8192):
    timeout = TIMEOUT if timeout is None else timeout
    worker = worker.resolve()
    flags = ["-I", "-B"]
    if prepare is not None:
        flags.append("-S")  # Native adapter uses stdlib only, with no site hooks.
    with tempfile.TemporaryDirectory() as directory:
        if prepare is not None:
            prepare(Path(directory))
        if not authorized():
            return {"error": "ACCESS_REVOKED"}
        with tempfile.TemporaryFile() as output, subprocess.Popen(
                              [sys.executable, *flags, str(worker)], cwd=directory,
                              env={}, close_fds=True, stdin=subprocess.PIPE, stdout=output,
                              stderr=subprocess.DEVNULL) as child:
            deadline = time.monotonic() + timeout
            timed_out = threading.Event()

            def stop_on_timeout():
                if child.poll() is None:
                    timed_out.set()
                    child.kill()

            watchdog = threading.Timer(timeout, stop_on_timeout)
            watchdog.start()
            try:
                while True:
                    if not authorized():
                        return {"error": "ACCESS_REVOKED"}
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return {"error": "TIMEOUT"}
                    try:
                        child.communicate(payload, timeout=min(0.1, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        payload = None
                if timed_out.is_set():
                    return {"error": "TIMEOUT"}
                if child.returncode == 0:
                    output.seek(0)
                    stdout = output.read(output_limit + 1)
                    if len(stdout) > output_limit:
                        return {"error": "INVALID_OUTPUT"}
                    try:
                        result = json.loads(stdout)
                    except ValueError:
                        result = None
                    if isinstance(result, dict):
                        if "error" not in result:
                            return result
                        if result.get("error") in ("FUEL_EXHAUSTED", "TRAP", "INVALID_MODULE",
                                                   "ISOLATION_UNAVAILABLE", "COMPONENT_FAILURE", "INVALID_INPUT"):
                            return result
                return {"error": "RUNTIME_FAILURE"}
            finally:
                watchdog.cancel()
                watchdog.join()
                if child.poll() is None:
                    child.kill()
                child.wait()
