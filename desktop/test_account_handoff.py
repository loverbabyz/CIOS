"""Verify one-time desktop handoff and seven-day opt-in in an isolated CIOS domain."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AccountHandoffTest(unittest.TestCase):
    def test_expiry_revocation_and_single_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "workspace"
            subprocess.run([sys.executable, ROOT / "desktop/host.py", "init", "family", state],
                           stdout=subprocess.DEVNULL, check=True)

            def authority(action, **payload):
                raw = subprocess.check_output([sys.executable, ROOT / "desktop/accounts/authority.py",
                                               ROOT, state, "family", action], input=json.dumps(payload).encode())
                return json.loads(raw)

            login = {"username": "synthetic-alice", "password": (state / "config/alice.password").read_text().strip()}
            for remember, days in [(False, 1 / 24), (True, 7)]:
                member = authority("login", **login, remember=remember, binding="test-mac-a")
                self.assertTrue(member["ok"])
                with sqlite3.connect(state / "cios.sqlite3") as db:
                    remaining, = db.execute("SELECT julianday(expire_date)-julianday('now') FROM django_session "
                                            "WHERE session_key=?", (member["key"],)).fetchone()
                self.assertAlmostEqual(remaining, days, delta=1 / 1440)
                token = member["device_token"]
                if remember:
                    self.assertNotEqual(token, member["key"])
                    self.assertEqual(authority("resume", device_token=token, binding="test-mac-a")["key"], member["key"])
                    self.assertFalse(authority("resume", device_token=token, binding="other-mac")["ok"])
                else:
                    self.assertIsNone(token)

                def issue():
                    return authority("handoff", key=member["key"], remember=remember)["ticket"]
                ticket = issue()
                self.assertFalse(authority("verify", key=ticket)["ok"])
                claim = authority("claim", ticket=ticket)
                self.assertEqual((claim["space"], claim["remember"]), (member["space"], remember))
                self.assertFalse(authority("claim", ticket=ticket)["ok"])
                expired = issue()
                with sqlite3.connect(state / "cios.sqlite3") as db:
                    db.execute("UPDATE django_session SET expire_date='2000-01-01' WHERE session_key=?", (expired,))
                self.assertFalse(authority("claim", ticket=expired)["ok"])
                outstanding = issue()
                self.assertTrue(authority("logout", key=member["key"])["ok"])
                if remember:
                    self.assertFalse(authority("resume", device_token=token, binding="test-mac-a")["ok"])
                self.assertFalse(authority("claim", ticket=outstanding)["ok"])
                self.assertFalse(authority("verify", key=member["key"])["ok"])

            restored = authority("login", **login, remember=True, binding="test-mac-a")
            with sqlite3.connect(state / "cios.sqlite3") as db:
                db.execute("UPDATE django_session SET expire_date='2000-01-01' WHERE session_key=?", (restored["key"],))
            self.assertFalse(authority("resume", device_token=restored["device_token"], binding="test-mac-a")["ok"])
