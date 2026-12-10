"""Verify a reviewed DKRA wheel over loopback HTTP, optionally alongside the previous release."""
import argparse
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from smoke import LocalClient, ROOT, server

LEGACY_PROFILE = ROOT / "components/digital-key/manifest.json"
CURRENT_PROFILE = LEGACY_PROFILE.parent / "0.5.0" / "manifest.json"
EXAMPLE = LEGACY_PROFILE.with_name("example.jsonl")
PROFILE = None
WHEEL = None
PREVIOUS_WHEEL = None


class NativeIntegration(unittest.TestCase):
    def denied(self, call, status=404):
        with self.assertRaises(HTTPError) as error:
            call()
        with error.exception as response:
            self.assertEqual(response.code, status)

    def test_real_wheel_http_domains_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            common = dict(os.environ, CIOS_STATE_DIR=tmp, CIOS_SECRET_KEY=secrets.token_urlsafe(48),
                          PYTHONDONTWRITEBYTECODE="1")
            personal = dict(common, CIOS_TRUST_DOMAIN="local")
            enterprise = dict(common, CIOS_TRUST_DOMAIN="enterprise", CIOS_DKRA_WHEEL=str(WHEEL),
                              CIOS_ENTERPRISE_SECRET_KEY=secrets.token_urlsafe(48))
            if PREVIOUS_WHEEL:
                packages = Path(tmp) / "wheels"
                packages.mkdir()
                for wheel in (PREVIOUS_WHEEL, WHEEL):
                    (packages / wheel.name).symlink_to(wheel)
                enterprise["CIOS_DKRA_WHEEL"] = str(packages)

            def manage(env, *args, password=None):
                stdin = f"{password}\n{password}\n" if password else None
                return subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env,
                                      text=True, input=stdin, capture_output=True, start_new_session=True,
                                      timeout=30, check=True).stdout.strip()

            for env in (personal, enterprise):
                manage(env, "migrate", "--noinput")
            local_password, a_password, b_password = [secrets.token_urlsafe(20) for _ in range(3)]
            manage(personal, "provision", "synthetic-alice", password=local_password)
            manage(enterprise, "provision", "synthetic-alice", password=a_password)
            manage(enterprise, "provision", "synthetic-bob", password=b_password)
            component = manage(enterprise, "component", "register", str(PROFILE), str(WHEEL))
            self.assertEqual(component, manage(enterprise, "component", "register", str(PROFILE), str(WHEEL)))
            self.assertEqual(json.loads(PROFILE.read_text())["spec"]["packageSha256"],
                             hashlib.sha256(WHEEL.read_bytes()).hexdigest())
            manage(enterprise, "component", "allow", component, "synthetic-alice")
            if PREVIOUS_WHEEL:
                previous = manage(enterprise, "component", "register", str(LEGACY_PROFILE), str(PREVIOUS_WHEEL))
                for user in ("synthetic-alice", "synthetic-bob"):
                    manage(enterprise, "component", "allow", previous, user)
                manage(enterprise, "release", "publish", previous, "--expect", "0")
            else:
                manage(enterprise, "component", "allow", component, "synthetic-bob")
            with server(personal) as lp, server(enterprise) as ep:
                local, alice, bob = LocalClient(lp), LocalClient(ep), LocalClient(ep)
                self.assertEqual(local.request("/api/session")["trustDomain"], "local")
                self.assertEqual(alice.request("/api/session")["trustDomain"], "enterprise")
                self.denied(lambda: alice.login("synthetic-alice", local_password), 401)
                local.login("synthetic-alice", local_password)
                alice.login("synthetic-alice", a_password)
                bob.login("synthetic-bob", b_password)
                jar = next(h.cookiejar for h in local.opener.handlers if hasattr(h, "cookiejar"))
                token = next(c.value for c in jar if c.name == "cios_session")
                forged = Request(alice.base + "/api/me", headers={"Cookie": "cios_enterprise_session=" + token})
                self.denied(lambda: build_opener(ProxyHandler({})).open(forged, timeout=5), 401)
                self.assertEqual(local.request("/api/components"), {"components": []})
                demo = subprocess.run([sys.executable, "examples/dkra_demo.py", "synthetic-alice",
                                       "--port", str(ep)], cwd=ROOT, env=enterprise, text=True,
                                      input=a_password + "\n", capture_output=True, start_new_session=True,
                                      timeout=20)
                self.assertEqual(demo.returncode, 0, demo.stdout + demo.stderr)
                run = json.loads(demo.stdout)
                output = run["output"]
                self.assertEqual(run["status"], "succeeded")
                self.assertEqual(run["component"], component)
                self.assertEqual(run["version"], json.loads(PROFILE.read_text())["metadata"]["version"])
                self.assertEqual(run["sha256"], hashlib.sha256(WHEEL.read_bytes()).hexdigest())
                self.assertEqual(output["logSha256"], hashlib.sha256(EXAMPLE.read_bytes()).hexdigest())
                self.assertEqual((output["lineCount"], output["eventCount"], output["sessionCount"]), (2, 2, 1))
                self.assertEqual(output["evidenceLines"], ["L1", "L2"])
                self.assertEqual(output["candidateRules"], [{"id": "DKRA-IOS-001", "level": "L1"}])
                group = alice.request("/api/groups", {"name": "合成发布验收"})["id"]
                team = f"/api/groups/{group}"
                member = alice.request(team + "/members", {"address": bob.request("/api/me")["space"]})["membership"]
                bob.request(team + "/members/" + member + "/accept", {})
                created = alice.request(team + "/missions", {"requestId": str(uuid.uuid4()), "title": "合成诊断验收",
                    "days": "7", "participants": [member]})
                mission = team + "/missions/" + created["id"]
                alice.request(mission + "/contribute", {"revision": "1", "state": "ready",
                    "summary": "已运行合成样例", "evidence": run["id"]})
                report = bob.request(mission)
                verified = next(p["evidence"] for p in report["participants"] if p["state"] == "ready")
                self.assertEqual(verified["metrics"], {"eventCount": 2, "sessionCount": 1})
                self.assertEqual((verified["sha256"], verified["version"]), (run["sha256"], run["version"]))
                for private in (run["id"], run["input"], run["artifact"], output["logSha256"], "DKRA-IOS-001"):
                    self.assertNotIn(private, json.dumps(report))
                self.denied(lambda: local.request(mission))
                alice.request(mission + "/withdraw", {"revision": "2"})
                self.assertEqual(bob.request(mission)["counts"]["pending"], 2)
                custom = Path(tmp) / "synthetic-crlf.jsonl"
                custom.write_bytes(EXAMPLE.read_text().replace("\n", "\r\n").encode("utf-8"))
                supplied = subprocess.run([sys.executable, "examples/dkra_demo.py", "synthetic-alice",
                                           "--port", str(ep), "--version", run["version"], "--input", str(custom)],
                                          cwd=ROOT, env=enterprise, text=True, input=a_password + "\n",
                                          capture_output=True, start_new_session=True, check=True, timeout=20)
                supplied_run = json.loads(supplied.stdout)
                self.assertEqual(supplied_run["component"], component)
                self.assertEqual(supplied_run["output"]["logSha256"], hashlib.sha256(custom.read_bytes()).hexdigest())
                space = alice.request("/api/me")["space"]
                root = f"/api/spaces/{space}"
                invoke = f"{root}/components/{component}/runs"
                job = root + "/runs/" + run["id"]
                artifact = root + "/resources/" + run["artifact"]
                self.assertEqual(json.loads(alice.request(artifact)["text"]), output)
                self.assertEqual(alice.request(invoke, {"requestId": run["requestId"], "resource": run["input"]})
                                 ["artifact"], run["artifact"])
                if PREVIOUS_WHEEL:
                    release_path = root + "/releases/digital-key-reliability/runs"
                    def via_release(key):
                        return alice.request(release_path, {"resource": run["input"], "requestId": key})

                    old_key = str(uuid.uuid4())
                    old = via_release(old_key)
                    old_digest = json.loads(LEGACY_PROFILE.read_text())["spec"]["packageSha256"]
                    self.assertEqual((old["status"], old["component"], old["sha256"]),
                                     ("succeeded", previous, old_digest))
                    manage(enterprise, "release", "publish", component, "--expect", "1")
                    self.assertEqual(bob.request("/api/releases")["releases"], [])
                    bob_space = bob.request("/api/me")["space"]
                    own_root = f"/api/spaces/{bob_space}"
                    own_input = bob.request(own_root + "/resources", {"text": EXAMPLE.read_text()})["id"]
                    self.denied(lambda: bob.request(own_root + "/releases/digital-key-reliability/runs",
                                                    {"resource": own_input, "requestId": str(uuid.uuid4())}))
                    manage(enterprise, "component", "allow", component, "synthetic-bob")
                    current = via_release(str(uuid.uuid4()))
                    self.assertEqual((current["status"], current["component"], current["sha256"]),
                                     ("succeeded", component, run["sha256"]))
                    self.assertEqual(via_release(old_key)["artifact"], old["artifact"])
                    manage(enterprise, "release", "rollback", "digital-key-reliability", "--to", "1", "--expect", "2")
                    restored = via_release(str(uuid.uuid4()))
                    self.assertEqual((restored["status"], restored["component"], restored["sha256"]),
                                     ("succeeded", previous, old_digest))
                for client in (bob, local):
                    self.denied(lambda: client.request(job))
                    self.denied(lambda: client.request(artifact))
                    self.denied(lambda: client.request(invoke, {"requestId": str(uuid.uuid4()), "resource": run["input"]}))
                bob_root = "/api/spaces/" + bob.request("/api/me")["space"]
                self.denied(lambda: bob.request(bob_root + f"/components/{component}/runs",
                                                {"requestId": str(uuid.uuid4()), "resource": run["input"]}))
                bad = alice.request(root + "/resources", {"text": "synthetic invalid JSONL"})["id"]
                failure = alice.request(invoke, {"requestId": str(uuid.uuid4()), "resource": bad})
                self.assertEqual((failure["error"], failure["status"], failure["artifact"]),
                                 ("INVALID_INPUT", "failed", None))
                manage(enterprise, "component", "revoke", component, "synthetic-alice")
                self.denied(lambda: alice.request(invoke, {"requestId": str(uuid.uuid4()), "resource": run["input"]}))
            with server(enterprise) as ep:
                alice = LocalClient(ep)
                alice.login("synthetic-alice", a_password)
                self.assertEqual(alice.request(job)["artifact"], run["artifact"])
                self.assertEqual(json.loads(alice.request(artifact)["text"]), output)
            with sqlite3.connect(Path(tmp) / "enterprise/cios.sqlite3") as db:
                queried = db.execute("SELECT action, resource_ref FROM cios_auditevent "
                                     "WHERE component_ref=? AND run_ref=?", (component.replace("-", ""),
                                     run["id"].replace("-", ""))).fetchall()
                self.assertIn(("run.start", run["input"].replace("-", "")), queried)
                self.assertIn(("run.finish", run["artifact"].replace("-", "")), queried)

    def test_native_deadline(self):
        sys.path.insert(0, str(ROOT))
        from cios import dkra, runtime
        contract = json.loads(PROFILE.read_text())
        component = SimpleNamespace(manifest=contract, digest=contract["spec"]["packageSha256"])
        config = SimpleNamespace(CIOS_TRUST_DOMAIN="enterprise", CIOS_DKRA_WHEEL=str(WHEEL))
        with patch.object(dkra, "settings", config), patch.object(runtime, "TIMEOUT", 0.001):
            result = runtime.run_module(component, EXAMPLE.read_text(), lambda: True)
        self.assertEqual(result, {"error": "TIMEOUT"})

    def test_os_policy_with_synthetic_canaries(self):
        # Exercise the same OS policy used by the worker against resources we create for this test.
        probe = """
import errno, os, socket, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from dkra_worker import confine
root = Path.cwd().resolve()
confine(root)
assert (root / 'allowed').read_text() == 'synthetic'
def connect():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        sock.connect(('127.0.0.1', int(sys.argv[2])))
actions = [lambda: (root.parent / 'sibling').read_text(), lambda: (root / 'new').write_text('test'),
           connect,
           lambda: subprocess.run(['/usr/bin/true'], check=True)]
for action in actions:
    try:
        action()
    except OSError as error:
        assert error.errno in (errno.EACCES, errno.EPERM), error
    else:
        raise RuntimeError('Expected OS denial')
"""
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
            job = Path(tmp) / "job"
            job.mkdir()
            (job / "allowed").write_text("synthetic")
            (job.parent / "sibling").write_text("synthetic")
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            process = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", probe, str(ROOT / "cios"),
                                      str(listener.getsockname()[1])], cwd=job, env={}, capture_output=True,
                                     text=True, timeout=5)
            self.assertEqual(process.returncode, 0, process.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--previous-wheel", type=Path, help="Also exercise the 0.2.0 to 0.5.0 release transition")
    args = parser.parse_args()
    WHEEL = args.wheel.resolve(strict=True)
    digest = hashlib.sha256(WHEEL.read_bytes()).hexdigest()
    PROFILE = next((p for p in (LEGACY_PROFILE, CURRENT_PROFILE)
                    if json.loads(p.read_text())["spec"]["packageSha256"] == digest), None)
    if not PROFILE:
        parser.error("The wheel does not match a reviewed DKRA release")
    if args.previous_wheel:
        if PROFILE != CURRENT_PROFILE:
            parser.error("--previous-wheel requires the current release as --wheel")
        PREVIOUS_WHEEL = args.previous_wheel.resolve(strict=True)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
