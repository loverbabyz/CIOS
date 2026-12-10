"""Exercise real Wasm releases, per-user distribution, safe retries and rollback on disk."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError
from uuid import uuid4

from smoke import LocalClient, ROOT, server


class ReleaseHTTP(unittest.TestCase):
    def test_two_versions_upgrade_and_rollback(self):
        name = "synthetic-lines"
        users = ["synthetic-release-owner", "synthetic-release-reader"]
        passwords = [secrets.token_urlsafe(24) for _ in users]
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CIOS_STATE_DIR=str(Path(tmp) / "state"), CIOS_TRUST_DOMAIN="local",
                       CIOS_SECRET_KEY=secrets.token_urlsafe(48))
            def run(*args, stdin=None, check=True):
                return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, input=stdin, text=True,
                                      capture_output=True, check=check, start_new_session=True, timeout=30)
            def manage(*args):
                return run("manage.py", *args).stdout.strip()
            def logins(port):
                clients = [LocalClient(port) for _ in users]
                for client, user, password in zip(clients, users, passwords):
                    client.login(user, password)
                return clients
            def denied(client, path, data):
                with self.assertRaises(HTTPError) as caught:
                    client.request(path, data)
                with caught.exception as response:
                    self.assertEqual((response.code, json.load(response)), (404, {"error": "not_found"}))

            manage("migrate", "--noinput")
            for user, password in zip(users, passwords):
                run("manage.py", "provision", user, stdin=f"{password}\n{password}\n")
            old, new = [manage("component", "register", folder + "/manifest.json", folder + "/module.wat")
                        for folder in ("components/line-count", "components/line-count/1.1.0")]
            for component, user in zip((old, new), users):
                manage("component", "allow", component, user)
            initial = json.loads(manage("release", "publish", old, "--expect", "0"))
            key = str(uuid4())
            with server(env) as port:
                alice, bob = logins(port)
                a, b = [c.request("/api/me")["space"] for c in (alice, bob)]
                aroot, broot = [f"/api/spaces/{s}" for s in (a, b)]
                aurl, burl = [root + f"/releases/{name}/runs" for root in (aroot, broot)]
                source, own = [c.request(root + "/resources", {"text": "甲\r乙\r\n丙"})["id"]
                               for c, root in ((alice, aroot), (bob, broot))]
                first = json.loads(run("examples/run_component.py", "--port", str(port), "--release",
                                       users[0], name, source, "--request-id", key, stdin=passwords[0] + "\n").stdout)
                self.assertEqual((first["release"], first["version"], first["output"]), (initial["id"], "1.0.0", {"value": 2}))
                self.assertEqual(bob.request("/api/releases"), {"releases": []})

                # Two operators saw revision 1. Exactly one may advance it.
                barrier = Barrier(2, timeout=10)
                def publish():
                    barrier.wait()
                    return run("manage.py", "release", "publish", new, "--expect", "1", check=False)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda _: publish(), range(2)))
                self.assertEqual(sorted(r.returncode for r in results), [0, 1])
                self.assertIn("Release changed", next(r.stderr for r in results if r.returncode))
                current = bob.request("/api/releases")["releases"][0]
                self.assertEqual((current["version"], current["revision"]), ("1.1.0", 2))
                self.assertEqual(alice.request("/api/releases"), {"releases": []})
                denied(alice, aurl, {"resource": source, "requestId": str(uuid4())})
                self.assertEqual(alice.request(aurl, {"resource": source, "requestId": key})["id"], first["id"])
                group = "/api/groups/" + alice.request("/api/groups", {"name": "synthetic"})["id"]
                member = alice.request(group + "/members", {"address": b})["membership"]
                bob.request(group + f"/members/{member}/accept", {})
                grant = alice.request(group + "/grants", {"resource": source, "recipient": member})["id"]
                self.assertEqual(bob.request(group + "/grants/" + grant)["id"], source)
                denied(bob, burl, {"resource": source, "requestId": str(uuid4())})
                second = bob.request(burl, {"resource": own, "requestId": str(uuid4())})
                self.assertEqual((second["component"], second["sha256"]), (new, current["sha256"]))
                self.assertEqual(json.loads(bob.request(broot + "/resources/" + second["artifact"])["text"]), {"value": 3})
                restored = json.loads(manage("release", "rollback", name, "--to", "1", "--expect", "2"))
                self.assertEqual(restored["restoredFrom"], initial["id"])

            with server(env) as port:
                alice, bob = logins(port)
                self.assertEqual(alice.request("/api/releases"), {"releases": [restored]})
                self.assertEqual(bob.request("/api/releases"), {"releases": []})
                denied(bob, burl, {"resource": own, "requestId": str(uuid4())})
                third = alice.request(aurl, {"resource": source, "requestId": str(uuid4())})
                self.assertEqual((third["component"], third["release"]), (old, restored["id"]))
                self.assertEqual(json.loads(alice.request(aroot + "/resources/" + third["artifact"])["text"]), {"value": 2})
                self.assertEqual(bob.request(broot + "/runs/" + second["id"]), second)
                self.assertEqual(bob.request(burl, {"resource": own, "requestId": second["requestId"]}), second)
                manage("component", "revoke", new, users[1])
                denied(bob, burl, {"resource": own, "requestId": second["requestId"]})
                self.assertEqual(len(json.loads(manage("release", "history", name))), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
