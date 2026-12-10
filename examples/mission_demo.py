"""Start a disposable local workbench with synthetic users and a genuine private Wasm result."""
import argparse
import os
import secrets
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from threading import Event
from urllib.error import HTTPError

from private_note import LocalClient


ROOT = Path(__file__).resolve().parents[1]


def manage(*args, password=None):
    result = subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, capture_output=True, text=True,
                            input=(password + "\n") * 2 if password else "", timeout=45, start_new_session=True)
    if result.returncode:
        raise RuntimeError("演示初始化失败：" + args[0])
    return result.stdout.strip()


def prepare(port, accounts, component):
    alice, bob, peer = users = [LocalClient(port) for _ in accounts]
    for user, (name, password) in zip(users, accounts.items()):
        user.login(name, password)
    group = alice.request("/api/groups", {"name": "合成协作组"})["id"]
    team = "/api/groups/" + group
    members = []
    for client in (bob, peer):
        member = alice.request(team + "/members", {"address": client.request("/api/me")["space"]})["membership"]
        client.request(team + "/members/" + member + "/accept", {})
        members.append(member)
    goal = alice.request(team + "/missions", {"requestId": str(uuid.uuid4()), "participants": members[:1],
                         "title": "两份合成材料的交付验收", "days": "7"})["id"]
    runs = []
    for index, client in enumerate((alice, bob), 1):
        private = "/api/spaces/" + client.request("/api/me")["space"]
        note = client.request(private + "/resources", {"text": "\n".join(["合成材料"] * index)})["id"]
        run = client.request(private + "/components/" + component + "/runs",
                             {"resource": note, "requestId": str(uuid.uuid4())})
        if run["status"] != "succeeded":
            raise RuntimeError("合成组件未完成。")
        runs.append(run["id"])
    return users, runs, group, goal


def verify(users, runs, group, goal):
    alice, bob, peer = users
    path = f"/api/groups/{group}/missions/{goal}"
    assert alice.request(path)["counts"]["pending"] == 2
    try:
        peer.request(path)
    except HTTPError as exc:
        assert exc.code == 404
    else:
        raise AssertionError("未受邀者能读取目标")
    for client, run in zip((alice, bob), runs):
        client.request(path + "/contribute", {"revision": "1", "state": "ready", "evidence": run, "summary": "完成合成验收"})
    report = alice.request(path)
    assert sorted(p["evidence"]["metrics"]["value"] for p in report["participants"]) == [1, 2]
    receipt = alice.request(path + "/accept-report", {"reportVersion": report["reportVersion"]})
    assert bob.request(path)["receipt"] == receipt
    bob.request(path + "/withdraw", {"revision": "2"})
    assert alice.request(path)["receipt"] is None
    print("演示自验通过：两份真实 Wasm 证据、定向报告、第三人拒绝、验收与撤回。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Exercise the actual HTTP workflow and exit")
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="cios-workbench-demo-") as state:
        os.environ.update(CIOS_STATE_DIR=state, CIOS_TRUST_DOMAIN="local", CIOS_SECRET_KEY=secrets.token_urlsafe(48),
                          DJANGO_SETTINGS_MODULE="cios.settings")
        sys.path.insert(0, str(ROOT))
        manage("migrate", "--noinput")
        accounts = {name: secrets.token_urlsafe(16) for name in ("demo-alice", "demo-bob", "demo-peer")}
        for name, password in accounts.items():
            manage("provision", name, password=password)
        component = manage("component", "register", "components/line-count/manifest.json", "components/line-count/module.wat")
        for name in ("demo-alice", "demo-bob"):
            manage("component", "allow", component, name)
        from django.conf import settings
        from desktop.browser_compat import demo_server
        settings.SESSION_COOKIE_NAME = "cios_workbench_demo_session"
        settings.CSRF_COOKIE_NAME = "cios_workbench_demo_csrf"
        with demo_server() as port:
            users, runs, group, goal = prepare(port, accounts, component)
            if args.verify:
                verify(users, runs, group, goal)
                return
            print(f"临时协作演示  http://127.0.0.1:{port}/workbench/#mission/{group}/{goal}")
            print("请在不同浏览器个人资料中分别登录。Alice 与 Bob 各自提交证据，Alice 验收。第三位同组成员无权读取本目标。")
            for name, password in accounts.items():
                print(f"{name}  {password}")
            print("以上均为本次临时演示账号。按 Control-C 停止并清理本次数据。", flush=True)
            try:
                Event().wait()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
