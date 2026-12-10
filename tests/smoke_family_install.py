"""Check first-launch provisioning, private logins and reopening the packaged family app."""
import fcntl
import hashlib
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError

from smoke import LocalClient, ROOT


LAUNCH = [str(ROOT / "启动家庭域服务.command")]


@contextmanager
def family_server(env, answers=""):
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(LAUNCH, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=log,
                                   stderr=log, text=True, start_new_session=True)
        try:
            process.stdin.write(answers)
            process.stdin.close()
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                # pread keeps the child and parent from moving each other's file offset.
                transcript = os.pread(log.fileno(), 32768, 0)
                if process.poll() is not None:
                    raise RuntimeError("Family launcher exited before binding its loopback port")
                bound = re.search(rb"Starting development server at http://127\.0\.0\.1:(\d+)/", transcript)
                if bound:
                    yield int(bound[1])
                    return
                time.sleep(0.05)
            raise TimeoutError("Family launcher did not announce a bound port")
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)


class FamilyInstall(unittest.TestCase):
    def test_domain_and_concurrent_initialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            def launch(directory):
                return subprocess.run(LAUNCH, cwd=ROOT, env=dict(os.environ, CIOS_STATE_DIR=str(directory)),
                                      input="", text=True, capture_output=True, start_new_session=True, timeout=10)

            enterprise = state / "enterprise"
            refused = launch(enterprise)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("企业域", refused.stderr)
            self.assertFalse(enterprise.exists())
            with (state / ".family-start.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                busy = launch(state)
            self.assertNotEqual(busy.returncode, 0)
            self.assertIn("另一个家庭启动器", busy.stderr)
            self.assertEqual({p.name for p in state.iterdir()}, {".family-start.lock"})

    def test_clean_start_and_persistent_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            env = dict(os.environ, CIOS_STATE_DIR=str(state), PYTHONUNBUFFERED="1")
            env.pop("CIOS_SECRET_KEY", None)
            names = ["synthetic-alice", "synthetic-bob"]
            passwords = [secrets.token_urlsafe(24), secrets.token_urlsafe(24)]
            def launch_once(answers):
                return subprocess.run(LAUNCH, cwd=ROOT, env=env, input=answers, capture_output=True,
                                      text=True, start_new_session=True, timeout=25)

            a, b = passwords
            failure = launch_once(f"{a}\n{a}\n{b}\nmismatch\n")
            self.assertNotEqual(failure.returncode, 0)
            self.assertIn("开户未完成", failure.stderr)
            database = state / "cios.sqlite3"
            keyfile = state / "personal.key"
            self.assertFalse(database.exists())
            self.assertFalse(keyfile.exists())

            urls = []
            with family_server(env, f"{a}\n{a}\n{b}\n{b}\n") as port:
                for name, password in zip(names, passwords):
                    client = LocalClient(port)
                    self.assertEqual(client.request("/api/session")["trustDomain"], "local")
                    client.login(name, password)
                    space = client.request("/api/me")["space"]
                    collection = f"/api/spaces/{space}/resources"
                    resource = client.request(collection, {"text": name + " synthetic note"})["id"]
                    urls.append(f"{collection}/{resource}")
                    client.request("/api/logout", {})
            original_key = keyfile.read_bytes()
            with family_server(env) as port:
                for i, (name, password) in enumerate(zip(names, passwords)):
                    client = LocalClient(port)
                    client.login(name, password)
                    self.assertEqual(client.request(urls[i])["text"], name + " synthetic note")
                    with self.assertRaises(HTTPError) as failure:
                        client.request(urls[1 - i])
                    with failure.exception as denied:
                        self.assertEqual(denied.code, 404)
                    client.request("/api/logout", {})
            self.assertEqual(keyfile.read_bytes(), original_key)
            for path in (state, database, keyfile):
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM auth_user WHERE is_staff=0 AND is_superuser=0").fetchone(), (2,))
                self.assertEqual(db.execute("SELECT count(*) FROM cios_auditevent WHERE action='account.provision'").fetchone(), (2,))
            keyfile.rename(state / "held-for-test.key")
            digest = hashlib.sha256(database.read_bytes()).digest()
            self.assertIn("原签名密钥", launch_once("").stderr)
            self.assertFalse(keyfile.exists())
            self.assertEqual(hashlib.sha256(database.read_bytes()).digest(), digest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
