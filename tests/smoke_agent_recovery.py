"""Kill only a disposable CIOS process group, then recover with the production lease and real GGUF."""
import os
import re
import secrets
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from smoke import LocalClient, ROOT
from mission_demo import manage
from model_demo import GOAL, NOTES


@contextmanager
def instance():
    proc = subprocess.Popen([sys.executable, "-u", "manage.py", "runserver", "127.0.0.1:0", "--noreload"],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output = b""
        until = time.monotonic() + 20
        while time.monotonic() < until:
            if not select.select([proc.stdout], [], [], 1)[0]:
                continue
            block = os.read(proc.stdout.fileno(), 4096)
            if not block:
                raise RuntimeError("临时服务未启动：" + output[-500:].decode(errors="replace"))
            output += block
            match = re.search(rb"Starting development server at http://127\.0\.0\.1:(\d+)/", output)
            if match:
                yield proc, int(match[1])
                return
        raise TimeoutError("临时服务未绑定回环端口")
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
        proc.stdout.close()


def await_value(read, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read()
        if value:
            return value
        time.sleep(0.05)
    raise TimeoutError("后台恢复验收未在规定时间完成")


def run():
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="cios-agent-recovery-") as temp:
        os.environ.update(CIOS_STATE_DIR=temp, CIOS_TRUST_DOMAIN="enterprise",
                          CIOS_ENTERPRISE_SECRET_KEY=secrets.token_urlsafe(45))
        manage("migrate", "--noinput")
        passwords = {name: secrets.token_urlsafe(18) for name in ("synthetic-lead", "synthetic-partner")}
        for name, password in passwords.items():
            manage("provision", name, password=password)

        def clients(*ports):
            result = [LocalClient(port, timeout=150) for port in ports]
            for client, (name, password) in zip(result, passwords.items()):
                client.login(name, password)
            return result

        with sqlite3.connect((Path(temp) / "enterprise/cios.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
            def scalar(query):
                return db.execute(query).fetchone()[0]
            with instance() as (proc, port):
                alice, bob = clients(port, port)
                team = "/api/groups/" + alice.request("/api/groups", {"name": "合成离线组"})["id"]
                peer = alice.request(team + "/members", {"address": bob.request("/api/me")["space"]})["membership"]
                bob.request(team + "/members/" + peer + "/accept", {})
                draft = alice.request(team + "/plans/preview", {"goal": GOAL, "participants": [peer]})
                mission = alice.request(team + "/plans/publish", {"ticket": draft["ticket"], "days": "1",
                                                                   "requestId": str(uuid.uuid4())})
                path = team + "/missions/" + mission["id"]
                for client, note in zip((alice, bob), NOTES):
                    source = client.request("/api/spaces/" + client.request("/api/me")["space"] +
                                            "/resources", {"text": note})["id"]
                    client.request(path + "/agent/authorize", {"revision": "1", "source": source,
                                   "schedule": "background", "review": "yes"})
                    client.request("/api/logout", {})
                assert scalar("select count(*) from django_session") == 0
                await_value(lambda: scalar("select count(*) from cios_agentstep where phase='running'"), 10)
                # The process group was created for this fixture only, including its inference child.
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=10)
                before = list(db.execute("select id,grant from cios_agentstep order by id"))
                assert scalar("select count(*) from cios_agentstep where phase='running'") == 1
                print("两人已登出。已中断本次临时企业服务及模型进程，保留原始授权。", flush=True)

            with instance() as (_, port), instance() as (_, second_port):
                await_value(lambda: scalar("select count(*) from cios_agentstep where phase='done'") == 2, 540)
                assert list(db.execute("select id,grant from cios_agentstep order by id")) == before
                assert sorted(row[0] for row in db.execute("select attempts from cios_agentstep")) == [1, 2]
                assert scalar("select count(*) from cios_auditevent where action='plan.finish' and status=200 and method='SYSTEM' and actor_id is null") == 2
                assert scalar("select count(*) from cios_auditevent where action='plan.recover' and method='SYSTEM'") == 1
                assert scalar("select count(*) from django_session") == 0
                alice, bob = clients(port, second_port)
                for client, note in zip((alice, bob), NOTES):
                    mine = next(p for p in client.request(path)["participants"] if p["mine"])
                    assert mine["assessment"]["quote"] and mine["assessment"]["quote"] in note
                    expected = "36" if client is alice else "28"
                    assert expected in mine["preview"], mine["preview"]
                    client.request(path + "/agent/share", {"revision": mine["revision"], "state": "ready"})
                report = alice.request(path)
                receipt = alice.request(path + "/accept-report", {"reportVersion": report["reportVersion"]})
                assert bob.request(path)["receipt"] == receipt
                print("同库两台服务进程重启后无人登录，两份私人草稿均只提交一次。两人重新登录核对原文及数值，读取同一回执。", flush=True)


if __name__ == "__main__":
    run()
