"""Standalone trusted bootstrap. Constrain the current process before importing DKRA."""
import ctypes
# DKRA imports these trusted stdlib modules after the process can read only its job.
import _strptime
import dataclasses
import datetime
import encodings.utf_8_sig
import hashlib
import hmac
import importlib.readers
import importlib.resources
import json
import os
import resource
import secrets
import subprocess
import sys
from pathlib import Path

def confine(directory):
    if sys.platform != "darwin":
        raise RuntimeError("ISOLATION_UNAVAILABLE")
    lib = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
    init = lib.sandbox_init_with_parameters
    init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p),
                     ctypes.POINTER(ctypes.c_char_p)]
    init.restype = ctypes.c_int
    params = (ctypes.c_char_p * 3)(b"JOB", os.fsencode(directory), None)
    profile = b'(version 1)(deny default)(allow file-read* (subpath (param "JOB")))'
    error = ctypes.c_char_p()
    if init(profile, 0, params, ctypes.byref(error)) != 0:
        raise RuntimeError("ISOLATION_UNAVAILABLE")


def summarize(report):
    if report["schema"] != 1:
        raise ValueError("schema")
    # Keep bounded evidence from the actual report; exclude free text and device aliases.
    refs, rules = [], []
    for session in report["sessions"]:
        for event in session["events"]:
            ref = event["raw_log_ref"]
            if len(refs) < 8 and ref not in refs:
                refs.append(ref)
        for candidate in session["candidates"]:
            evidence = {"id": candidate["id"], "level": candidate["level"]}
            if len(rules) < 4 and evidence not in rules:
                rules.append(evidence)
    return {"schema": "cios.dkra-summary/v1", "reportSchema": 1, "result": report["result"],
            "logSha256": report["log_sha256"], "rulesSha256": report["rules_sha256"],
            "lineCount": report["line_count"], "eventCount": report["event_count"],
            "sessionCount": len(report["sessions"]), "evidenceLines": refs,
            "candidateRules": rules}


def main():
    directory = Path.cwd().resolve()
    key = secrets.token_bytes(32)
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (8192, 8192))
        confine(directory)
    except (OSError, AttributeError, RuntimeError, ValueError):
        return {"error": "ISOLATION_UNAVAILABLE"}
    sys.path.insert(0, str(directory / "package"))
    from dkra.engine import analyze
    try:
        report = analyze(directory / "input.jsonl", key)
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return {"error": "INVALID_INPUT"}
    return summarize(report)


if __name__ == "__main__":
    try:
        result = main()
    except Exception:
        result = {"error": "COMPONENT_FAILURE"}
    print(json.dumps(result, separators=(",", ":")))
