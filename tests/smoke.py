"""Exercise the documented CLI, loopback HTTP and a real temporary SQLite file."""
import json
import os
import secrets
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from private_note import LocalClient


@contextmanager
def server(env):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
        env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(process.stderr.read())
            try:
                LocalClient(port).request("/api/session")
                break
            except URLError:
                time.sleep(0.1)
        else:
            raise TimeoutError("Local server did not start")
        yield port
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stderr.close()


class DiskAndHTTP(unittest.TestCase):
    def test_two_users_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "private"
            env = dict(os.environ, CIOS_TRUST_DOMAIN="local", CIOS_STATE_DIR=str(state),
                       CIOS_SECRET_KEY=secrets.token_urlsafe(48))
            def manage(*args, stdin=None):
                return subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT,
                                      env=env, input=stdin, text=True, capture_output=True,
                                      start_new_session=True, check=True, timeout=30)

            manage("migrate", "--noinput")
            names = ("synthetic-alice", "synthetic-bob")
            credentials = [secrets.token_urlsafe(24) for _ in names]
            for name, password in zip(names, credentials):
                manage("provision", name, stdin=f"{password}\n{password}\n")
            component = manage("component", "register", "components/line-count/manifest.json",
                               "components/line-count/module.wat").stdout.strip()
            manage("component", "allow", component, names[0])
            db = state / "cios.sqlite3"
            for path in (state, db):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0)
            saved = []
            with server(env) as port:
                clients = [LocalClient(port), LocalClient(port)]
                for name, password, client in zip(names, credentials, clients):
                    client.login(name, password)
                    space = client.request("/api/me")["space"]
                    collection = f"/api/spaces/{space}/resources"
                    item = client.request(collection, {"text": "fixture " + name})["id"]
                    saved.append(f"{collection}/{item}")
                alice, bob = clients
                group = alice.request("/api/groups", {"name": "synthetic household"})["id"]
                group_path = f"/api/groups/{group}"
                address = bob.request("/api/me")["space"]
                member = alice.request(group_path + "/members", {"address": address})["membership"]
                self.assertEqual(bob.request("/api/invitations")["invitations"][0]["membership"], member)
                bob.request(f"{group_path}/members/{member}/accept", {})
                grant = alice.request(group_path + "/grants", {
                    "recipient": member, "resource": saved[0].rsplit("/", 1)[1]})["id"]
                share_url = f"{group_path}/grants/{grant}"
                self.assertEqual(bob.request(share_url)["text"], "fixture " + names[0])
                self.assertEqual(bob.request("/api/components")["components"], [])
                self.assertEqual(alice.request("/api/components")["components"][0]["id"], component)
                source_id = saved[0].rsplit("/", 1)[1]
                key = str(uuid.uuid4())
                run_cli = subprocess.run(
                    [sys.executable, "examples/run_component.py", "--port", str(port),
                     names[0], component, source_id, "--request-id", key],
                    cwd=ROOT, env=env, input=credentials[0] + "\n", text=True,
                    capture_output=True, start_new_session=True, check=True, timeout=20,
                )
                job = json.loads(run_cli.stdout)
                self.assertEqual((job["status"], job["output"]), ("succeeded", {"value": 1}))
                private_root = saved[0].split("/resources/")[0]
                run_url = f"{private_root}/runs/{job['id']}"
                invoke_url = f"{private_root}/components/{component}/runs"
                repeat = alice.request(invoke_url, {"requestId": key, "resource": source_id})
                self.assertEqual(repeat["artifact"], job["artifact"])
                with self.assertRaises(HTTPError) as hidden:
                    bob.request(run_url)
                with hidden.exception as denied:
                    self.assertEqual(denied.code, 404)
                manage("component", "revoke", component, names[0])
                with self.assertRaises(HTTPError) as stopped:
                    alice.request(invoke_url, {"requestId": str(uuid.uuid4()), "resource": source_id})
                with stopped.exception as denied:
                    self.assertEqual(denied.code, 404)
                cli = subprocess.run(
                    [sys.executable, "examples/sharing.py", "--port", str(port),
                     names[1], "read", group, grant],
                    cwd=ROOT, env=env, input=credentials[1] + "\n", text=True,
                    capture_output=True, start_new_session=True, check=True, timeout=15,
                )
                self.assertEqual(json.loads(cli.stdout)["text"], "fixture " + names[0])
                alice.request(share_url + "/revoke", {})
                self.assertEqual(bob.request(group_path + "/grants")["grants"], [])
                with self.assertRaises(HTTPError) as revoked:
                    bob.request(share_url)
                with revoked.exception as denied:
                    self.assertEqual((denied.code, json.load(denied)), (404, {"error": "not_found"}))
                for i, client in enumerate(clients):
                    with self.assertRaises(HTTPError) as error:
                        client.request(saved[1-i])
                    with error.exception as denied:
                        self.assertEqual(denied.code, 404)
                        self.assertEqual(json.load(denied), {"error": "not_found"})
                        audit_id = denied.headers["X-Audit-ID"].replace("-", "")
                    with sqlite3.connect(db) as conn:
                        row = conn.execute(
                            "SELECT a.action, a.status, u.username FROM cios_auditevent a "
                            "JOIN auth_user u ON u.id=a.actor_id WHERE a.id=?", (audit_id,)
                        ).fetchone()
                    self.assertEqual(row, ("resource.read", 404, names[i]))
                    client.request("/api/logout", {})
            with server(env) as port:
                for name, password, url in zip(names, credentials, saved):
                    client = LocalClient(port)
                    client.login(name, password)
                    self.assertEqual(client.request(url)["text"], "fixture " + name)
                    if name == names[0]:
                        self.assertEqual(client.request(run_url)["artifact"], job["artifact"])
                        artifact = client.request(f"{private_root}/resources/{job['artifact']}")
                        self.assertEqual(json.loads(artifact["text"]), {"value": 1})
                    self.assertEqual(client.request(group_path + "/grants")["grants"], [])
                    client.request("/api/logout", {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
