"""Verify the group-task CLI, membership withdrawal and restart on loopback HTTP."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError

from smoke import LocalClient, ROOT, server


class GroupHTTP(unittest.TestCase):
    def test_group_handoff_departure_and_restart(self):
        names = ["synthetic-coordinator", "synthetic-first", "synthetic-next"]
        passwords = [secrets.token_urlsafe(24) for _ in names]
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CIOS_STATE_DIR=str(Path(tmp) / "state"), CIOS_TRUST_DOMAIN="local",
                       CIOS_SECRET_KEY=secrets.token_urlsafe(48))

            def run(*args, stdin=None):
                return subprocess.run([sys.executable, *args], cwd=ROOT, env=env, input=stdin, text=True,
                                      capture_output=True, check=True, start_new_session=True, timeout=30).stdout

            def login(port, index):
                client = LocalClient(port)
                client.login(names[index], passwords[index])
                return client

            run("manage.py", "migrate", "--noinput")
            for name, password in zip(names, passwords):
                run("manage.py", "provision", name, stdin=f"{password}\n{password}\n")

            with server(env) as port:
                owner, first, next_person = [login(port, i) for i in range(3)]
                group = owner.request("/api/groups", {"name": "synthetic household"})["id"]
                root = f"/api/groups/{group}"
                tasks = root + "/tasks"

                def join(client):
                    addr = client.request("/api/me")["space"]
                    member = owner.request(root + "/members", {"address": addr})["membership"]
                    client.request(f"{root}/members/{member}/accept", {})
                    return member

                first_id, next_id = [join(c) for c in (first, next_person)]
                key = str(uuid.uuid4())
                create = ["examples/sharing.py", "--port", str(port), names[0], "task-new", group, "--request-id", key]
                submission = passwords[0] + "\n合成家庭交接\n"
                task = json.loads(run(*create, stdin=submission))
                self.assertEqual(json.loads(run(*create, stdin=submission)), task)
                path = tasks + "/" + task["id"]
                offer = owner.request(path + "/assign", {"revision": task["revision"], "member": first_id})
                accepted = first.request(path + "/accept", {"revision": offer["revision"]})
                self.assertEqual(accepted["state"], "accepted")
                self.assertEqual(next_person.request(tasks), {"tasks": []})

                # This second task races completion against withdrawal. Either serial
                # order is valid; the visible result must agree with the HTTP outcome.
                contested = owner.request(tasks, {"title": "synthetic race", "requestId": str(uuid.uuid4())})
                race_path = tasks + "/" + contested["id"]
                offered = owner.request(race_path + "/assign", {"revision": contested["revision"], "member": first_id})
                active = first.request(race_path + "/accept", {"revision": offered["revision"]})
                barrier = Barrier(2, timeout=10)
                def finish():
                    barrier.wait()
                    try:
                        return first.request(race_path + "/complete", {"revision": active["revision"]})["state"]
                    except HTTPError as error:
                        with error:
                            self.assertEqual((error.code, json.load(error)), (404, {"error": "not_found"}))
                        return "open"
                def remove():
                    barrier.wait()
                    return owner.request(f"{root}/members/{first_id}/remove", {})

                with ThreadPoolExecutor(max_workers=2) as pool:
                    completion, removal = pool.submit(finish), pool.submit(remove)
                    observed = completion.result()
                    self.assertEqual(removal.result(), {"ok": True})
                self.assertEqual(owner.request(race_path)["state"], observed)
                with self.assertRaises(HTTPError) as denied:
                    first.request(path)
                with denied.exception as response:
                    self.assertEqual((response.code, json.load(response)), (404, {"error": "not_found"}))
                self.assertNotEqual(join(first), first_id)
                self.assertEqual(first.request(tasks), {"tasks": []})
                released = owner.request(path)
                self.assertEqual((released["state"], released["assignee"]), ("open", None))
                offer = owner.request(path + "/assign", {"revision": released["revision"], "member": next_id})
                args = ["examples/sharing.py", "--port", str(port), names[2]]
                accepted = json.loads(run(*args, "task-accept", group, task["id"], offer["revision"],
                                          stdin=passwords[2] + "\n"))
                done = json.loads(run(*args, "task-complete", group, task["id"], accepted["revision"],
                                      stdin=passwords[2] + "\n"))
                self.assertEqual((done["state"], done["assignee"]), ("done", next_id))

            with server(env) as port:
                owner, first, next_person = [login(port, i) for i in range(3)]
                self.assertEqual(owner.request(path), done)
                self.assertEqual(next_person.request(tasks), {"tasks": [done]})
                self.assertEqual(first.request(tasks), {"tasks": []})
                archived = owner.request(path + "/archive", {"revision": done["revision"]})
                self.assertEqual((archived["state"], archived["assignee"]), ("archived", next_id))
                self.assertEqual(next_person.request(tasks), {"tasks": []})
                self.assertEqual(owner.request(path), archived)


if __name__ == "__main__":
    unittest.main(verbosity=2)
