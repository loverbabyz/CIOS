"""Verify consent, local dispatch, competing workers, revocation and a cold restart."""
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError
from uuid import uuid4

from smoke import LocalClient, ROOT, server


class ReminderHTTP(unittest.TestCase):
    def test_private_reminder_lifecycle_and_restart(self):
        users = ["synthetic-reminder-owner", "synthetic-neighbour"]
        passwords = [secrets.token_urlsafe(24) for _ in users]
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            env = dict(os.environ, CIOS_STATE_DIR=str(state), CIOS_TRUST_DOMAIN="local",
                       CIOS_SECRET_KEY=secrets.token_urlsafe(48))

            def run(*args, stdin=None):
                return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, input=stdin, text=True,
                                      capture_output=True, check=True, start_new_session=True, timeout=30).stdout
            def logins(port):
                clients = [LocalClient(port) for _ in users]
                for client, user, password in zip(clients, users, passwords):
                    client.login(user, password)
                return clients
            def tick():
                return int(run("manage.py", "dispatch_reminders"))

            run("manage.py", "migrate", "--noinput")
            for user, password in zip(users, passwords):
                run("manage.py", "provision", user, stdin=f"{password}\n{password}\n")
            with server(env) as port:
                alice, bob = logins(port)
                a, b = ["/api/spaces/" + c.request("/api/me")["space"] for c in (alice, bob)]
                task = alice.request(a + "/tasks", {"title": "合成私有待办"})["id"]
                drafts = f"{a}/tasks/{task}/reminders"
                plans = a + "/reminders"
                now = datetime.now(timezone.utc)
                body = {"firstAt": (now - timedelta(minutes=1)).isoformat(),
                        "expiresAt": (now + timedelta(hours=1)).isoformat(), "maxRuns": "1",
                        "intervalMinutes": "1", "requestId": str(uuid4())}
                cli = ["examples/reminders.py", "--port", str(port), users[0]]
                draft_args = ["draft", task, "--first-at", body["firstAt"], "--until", body["expiresAt"],
                              "--interval-minutes", "1", "--max-runs", "1", "--request-id", body["requestId"]]
                draft = json.loads(run(*cli, *draft_args, stdin=passwords[0] + "\n"))
                self.assertEqual(alice.request(drafts, body), draft)
                path = plans + "/" + draft["id"]
                run(*cli, "confirm", draft["id"], stdin=passwords[0] + "\n取消\n")
                self.assertEqual((tick(), alice.request(path)["state"]), (0, "draft"))
                active = json.loads(run(*cli, "confirm", draft["id"], stdin=passwords[0] + "\n确认\n"))
                self.assertEqual(active["state"], "active")

                barrier = Barrier(2, timeout=10)
                def competing_tick():
                    barrier.wait()
                    return tick()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = [pool.submit(competing_tick) for _ in range(2)]
                    self.assertEqual(sorted(f.result() for f in results), [0, 1])
                self.assertEqual(alice.request(path)["state"], "exhausted")
                self.assertEqual(bob.request(b + "/reminders/inbox"), {"notices": []})
                with self.assertRaises(HTTPError) as denied:
                    bob.request(path + "/revoke", {})
                with denied.exception as response:
                    self.assertEqual((response.code, json.load(response)), (404, {"error": "not_found"}))

                other = alice.request(drafts, {**body, "requestId": str(uuid4()), "maxRuns": "3"})
                other_url = plans + "/" + other["id"]
                enabled = alice.request(other_url + "/confirm", {"revision": other["revision"]})
                paused = alice.request(other_url + "/pause", {"revision": enabled["revision"]})
                self.assertEqual(tick(), 0)
                resumed = alice.request(other_url + "/resume", {"revision": paused["revision"]})
                self.assertEqual(resumed["used"], 0)
                self.assertEqual(alice.request(other_url + "/revoke", {})["state"], "revoked")

                later = datetime.now(timezone.utc) + timedelta(seconds=2)
                planned = alice.request(drafts, {**body, "firstAt": later.isoformat(), "requestId": str(uuid4())})
                alice.request(plans + "/" + planned["id"] + "/confirm", {"revision": planned["revision"]})
                watcher = subprocess.Popen([sys.executable, "manage.py", "dispatch_reminders", "--watch"],
                                           cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        if watcher.poll() is not None:
                            self.fail(watcher.stderr.read())
                        if len(alice.request(plans + "/inbox")["notices"]) == 2:
                            break
                        time.sleep(0.25)
                    else:
                        self.fail("Foreground worker did not deliver the confirmed future notice")
                finally:
                    watcher.terminate()
                    try:
                        watcher.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        watcher.kill()
                        watcher.wait()
                    watcher.stderr.close()
                receipts = alice.request(plans + "/inbox")["notices"]
                notice = next(n for n in receipts if n["reminder"] == planned["id"])
                self.assertGreaterEqual(datetime.fromisoformat(notice["issuedAt"]), later)

                race = alice.request(drafts, {**body, "requestId": str(uuid4()), "maxRuns": "3"})
                race_url = plans + "/" + race["id"]
                alice.request(race_url + "/confirm", {"revision": race["revision"]})
                start = Barrier(2, timeout=10)
                def dispatch():
                    start.wait()
                    return tick()
                def revoke():
                    start.wait()
                    return alice.request(race_url + "/revoke", {})
                with ThreadPoolExecutor(max_workers=2) as pool:
                    sending, withdrawing = pool.submit(dispatch), pool.submit(revoke)
                    count, stopped = sending.result(), withdrawing.result()
                self.assertIn(count, (0, 1))
                self.assertEqual((stopped["state"], stopped["used"]), ("revoked", count))
                self.assertEqual(tick(), 0)
                receipts = alice.request(plans + "/inbox")["notices"]
                self.assertEqual(sum(n["reminder"] == race["id"] for n in receipts), count)

            with server(env) as port:
                alice, bob = logins(port)
                self.assertEqual(tick(), 0)
                self.assertEqual(alice.request(plans + "/inbox")["notices"], receipts)
                self.assertEqual(bob.request(b + "/reminders/inbox")["notices"], [])
                self.assertEqual(alice.request(other_url)["state"], "revoked")
                alice.request(f"{a}/tasks/{task}/forget", {})
                self.assertEqual(alice.request(plans + "/inbox")["notices"], [])
            with sqlite3.connect(state / "cios.sqlite3") as db:
                rows = db.execute("SELECT id, method FROM cios_auditevent WHERE action='reminder.deliver'").fetchall()
                self.assertEqual(set(rows), {(n["id"].replace("-", ""), "SYSTEM") for n in receipts})


if __name__ == "__main__":
    unittest.main(verbosity=2)
