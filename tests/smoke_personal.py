"""Exercise personal tasks, saved entries and withdrawal across real local sessions."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from smoke import LocalClient, ROOT, server


class PersonalHTTP(unittest.TestCase):
    def test_personal_library_restart_revocation_and_erasure(self):
        names = ["synthetic-m5-owner", "synthetic-m5-reader"]
        passwords = [secrets.token_urlsafe(24) for _ in names]
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CIOS_STATE_DIR=str(Path(tmp) / "state"), CIOS_TRUST_DOMAIN="local",
                       CIOS_SECRET_KEY=secrets.token_urlsafe(48))
            def run(*args, stdin=None):
                return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, input=stdin, text=True,
                                      capture_output=True, check=True, start_new_session=True, timeout=30).stdout
            run("manage.py", "migrate", "--noinput")
            for name, password in zip(names, passwords):
                run("manage.py", "provision", name, stdin=f"{password}\n{password}\n")

            def login(port):
                clients = [LocalClient(port), LocalClient(port)]
                for client, name, password in zip(clients, names, passwords):
                    client.login(name, password)
                return clients

            with server(env) as port:
                alice, bob = login(port)
                a, b = [c.request("/api/me")["space"] for c in (alice, bob)]
                aroot, broot = [f"/api/spaces/{space}" for space in (a, b)]
                task = bob.request(broot + "/tasks", {"title": "合成事项"})["id"]
                bob.request(f"{broot}/tasks/{task}/complete", {})
                note = alice.request(aroot + "/resources", {"text": "合成会议速记"})["id"]
                alice.request(aroot + "/library", {"kind": "knowledge", "via": "resource", "source": note})
                group = "/api/groups/" + alice.request("/api/groups", {"name": "synthetic"})["id"]
                member = alice.request(group + "/members", {"address": b})["membership"]
                bob.request(f"{group}/members/{member}/accept", {})
                grant = alice.request(group + "/grants", {"resource": note, "recipient": member})["id"]
                bookmark = bob.request(broot + "/library", {"kind": "memory", "via": "grant", "source": grant})["id"]
                cli_hits = json.loads(run("examples/personal.py", "--port", str(port), names[1], "search",
                                          stdin=f"{passwords[1]}\n会议\n"))["results"]
                self.assertEqual([(r["id"], r["excerpt"]) for r in cli_hits], [(bookmark, "合成会议速记")])

            with server(env) as port:
                alice, bob = login(port)
                self.assertEqual(bob.request(broot + "/tasks")["tasks"], [{"id": task, "title": "合成事项", "done": True}])
                read = f"{broot}/library/{bookmark}"
                self.assertEqual(bob.request(read)["text"], "合成会议速记")
                alice.request(f"{group}/grants/{grant}/revoke", {})
                self.assertEqual(bob.request(broot + "/library/search", {"query": "会议"}), {"results": []})
                with self.assertRaises(HTTPError) as error:
                    bob.request(read)
                with error.exception as denied:
                    self.assertEqual((denied.code, json.load(denied)), (404, {"error": "not_found"}))
                self.assertEqual(len(alice.request(aroot + "/library/search", {"query": "会议"})["results"]), 1)
                alice.request(f"{aroot}/resources/{note}/delete", {})
                self.assertEqual(alice.request(aroot + "/library"), {"entries": []})

            with server(env) as port:
                alice, bob = login(port)
                self.assertEqual(alice.request(aroot + "/resources"), {"ids": []})
                self.assertEqual(bob.request(broot + "/library"), {"entries": []})


if __name__ == "__main__":
    unittest.main(verbosity=2)
