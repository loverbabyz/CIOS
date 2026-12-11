"""Exercise a new persistent enterprise installation and a stopped-instance restore."""
import argparse
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import URLError

from smoke import LocalClient, ROOT

WHEEL = None
ACCOUNT = "synthetic-analyst"


class EnterpriseInstall(unittest.TestCase):
    def test_generic_cli_creates_two_members_without_component_or_permit(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "new"
            subprocess.run([sys.executable, "examples/enterprise_instance.py", "init"], cwd=ROOT,
                           env=dict(os.environ, CIOS_STATE_DIR=str(state)), check=True, timeout=60)
            domain = state / "enterprise"
            self.assertFalse((domain / "packages").exists())
            with sqlite3.connect((domain / "cios.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cios_membership").fetchone(), (2,))
                self.assertEqual(db.execute("SELECT count(*) FROM cios_invocationpermit").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM cios_componentversion").fetchone(), (0,))

    def test_fresh_install_restore_revoke_and_reinit(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "original"
            env = dict(os.environ, CIOS_STATE_DIR=str(state))

            def run(*args, check=True):
                return subprocess.run(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, check=check, timeout=60)

            init = [sys.executable, "examples/enterprise_instance.py", "init", "--wheel"]
            self.assertNotEqual(run(*init, "components/digital-key/example.jsonl", check=False).returncode, 0)
            self.assertFalse(state.exists())
            run(*init, str(WHEEL))
            demo = run(str(ROOT / "体验 Digital Key.command"), check=False)
            self.assertEqual(demo.returncode, 0, demo.stderr.strip())
            original = state / "enterprise"
            receipt = json.loads((original / "最近一次合成诊断.json").read_text())
            self.assertEqual((receipt["status"], receipt["version"]), ("succeeded", "0.5.0"))
            self.assertEqual(receipt["output"]["logSha256"],
                             hashlib.sha256((ROOT / "components/digital-key/example.jsonl").read_bytes()).hexdigest())

            # No service is running. Restore a complete synthetic instance into a new private directory.
            restored = Path(tmp) / "restored" / "enterprise"
            shutil.copytree(original, restored)
            self.assertTrue(all((p.stat().st_mode & 0o077) == 0 for p in restored.rglob("*")))
            env["CIOS_STATE_DIR"] = str(restored.parent)
            env.update(CIOS_TRUST_DOMAIN="enterprise",
                       CIOS_ENTERPRISE_SECRET_KEY=(restored / "config/django.key").read_text().strip())
            run(sys.executable, "manage.py", "component", "revoke", receipt["component"], ACCOUNT)
            self.assertNotEqual(run(*init, str(WHEEL), check=False).returncode, 0)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            service = subprocess.Popen([str(ROOT / "启动企业域.command"), "--port", str(port)], cwd=ROOT, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                client = LocalClient(port)
                for _ in range(100):
                    self.assertIsNone(service.poll(), "Restored service exited")
                    try:
                        self.assertEqual(client.request("/api/session")["trustDomain"], "enterprise")
                        break
                    except URLError:
                        time.sleep(0.1)
                else:
                    self.fail("Restored service did not start")
                client.login(ACCOUNT, (restored / "config/analyst.password").read_text().strip())
                self.assertEqual(client.request("/api/components"), {"components": []})
                space = client.request("/api/me")["space"]
                base = f"/api/spaces/{space}"
                historical = client.request(f"{base}/runs/{receipt['id']}")
                self.assertEqual(historical["artifact"], receipt["artifact"])
                saved = client.request(f"{base}/resources/{receipt['artifact']}")["text"]
                self.assertEqual(json.loads(saved), receipt["output"])
                client.request("/api/logout", {})
            finally:
                service.terminate()
                service.wait(timeout=10)
            with sqlite3.connect((restored / "cios.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cios_execution").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT count(*) FROM cios_auditevent WHERE action='permit.revoke'").fetchone(), (1,))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    WHEEL = parser.parse_args().wheel.resolve(strict=True)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
