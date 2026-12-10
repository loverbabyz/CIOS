"""Start an isolated two-member model workspace or verify it across devices."""
import argparse
import json
import os
import re
import secrets
import select
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from urllib.error import HTTPError

from mission_demo import ROOT, manage
from private_note import LocalClient


GOAL = "请两人各自审核自己的运动会物资清单，分别报告物品名称和库存数量，供我汇总验收。"
NOTES = ["合成物资清单：饮用水 36 瓶，已清点。", "合成物资清单：号码布 28 件，已清点。"]
JOINT_NOTES = ["合成库存清单：现有饮用水 36 瓶。", "合成领用清单：活动需要饮用水 48 瓶。", "合成到货清单：活动前将到货饮用水 8 瓶。"]


class DeviceClient:
    def __init__(self, process):
        self.process = process
        self.device = self.read()
        if "system" not in self.device:
            raise RuntimeError("第二台设备未就绪")

    def read(self):
        if not select.select([self.process.stdout], [], [], 535)[0]:
            raise RuntimeError("等待设备响应超时")
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("设备客户端已断开")
        return json.loads(line)

    def request(self, path, data=None):
        packet = {"path": path}
        if data is not None:
            packet["body"] = data
        self.process.stdin.write(json.dumps(packet) + "\n")
        self.process.stdin.flush()
        result = self.read()
        if result["status"] >= 400:
            raise HTTPError(path, result["status"], "CIOS", None, None)
        if result["status"] not in (200, 201):
            raise RuntimeError("设备未连接验收实例")
        return result["reply"]

    def login(self, name, password):
        self.request("/api/session")
        self.request("/api/login", {"username": name, "password": password})


@contextmanager
def remote_member(args, port, temp):
    if args.ios_simulator:
        # Require a concrete booted simulator, never select an arbitrary personal device.
        udid = str(uuid.UUID(args.ios_simulator))
        binary = str(Path(temp) / "ios-member")
        subprocess.run(["xcrun", "--sdk", "iphonesimulator", "clang", "-fobjc-arc", "-Wno-incompatible-pointer-types",
                        "-target", "arm64-apple-ios17.0-simulator", "-framework", "Foundation", "-framework", "UIKit",
                        str(ROOT / "tests/ios_member.m"), "-o", binary], check=True)
        command = ["xcrun", "simctl", "spawn", udid, binary, str(port)]
    elif args.ssh_peer:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@-]*", args.ssh_peer):
            raise ValueError("请输入受信任的 SSH 别名或 user@host")
        code = (ROOT / "examples/private_note.py").read_text()
        command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10",
                   "-o", "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{port}:127.0.0.1:{port}",
                   "--", args.ssh_peer, shlex.join(["python3", "-I", "-u", "-c", code, "--device-worker", str(port)])]
    else:
        yield LocalClient(port, timeout=530)
        return
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            yield DeviceClient(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)


def expect_denial(fn, status):
    try:
        fn()
    except HTTPError as exc:
        if exc.code == status:
            return
        raise
    raise AssertionError(f"操作应返回 {status}")


def workflow(left, right, outsider, team, peer, sources, *, stop_at_correction=False):
    draft = left.request(team + "/plans/preview", {"goal": GOAL, "participants": [peer]})
    assert len(draft["steps"]) == 2 and all(s["criterion"] and s["task"] for s in draft["steps"])
    print("规划模型", draft["model"], "分工", json.dumps(draft["steps"], ensure_ascii=False), flush=True)
    item = left.request(team + "/plans/publish", {"ticket": draft["ticket"], "days": "1",
                                                   "requestId": str(uuid.uuid4())})
    path = team + "/missions/" + item["id"]
    expect_denial(lambda: outsider.request(path), 404)

    def mine(client):
        return next(p for p in client.request(path)["participants"] if p["mine"])

    def act(client, op, **values):
        return client.request(path + "/agent/" + op, {"revision": mine(client)["revision"], **values})

    act(left, "authorize", source=sources[0], review="yes", schedule="background")
    expect_denial(lambda: act(left, "execute"), 409)
    expect_denial(lambda: act(right, "authorize", source=sources[0]), 404)
    act(right, "authorize", source=sources[1], review="yes", schedule="background")
    deadline = time.monotonic() + 530
    while time.monotonic() < deadline:
        phases = [p["phase"] for p in left.request(path)["participants"]]
        if phases == ["done", "done"]:
            break
        if "paused" in phases:
            raise RuntimeError("后台分工已暂停")
        time.sleep(1)
    else:
        raise TimeoutError("后台分工超时")
    for index, (client, other, token) in enumerate(((left, right, "36"), (right, left, "28"))):
        own_result = mine(client)
        preview = own_result["preview"]
        review = own_result["assessment"]
        assert review["verdict"] == "supported" and review["quote"] and review["quote"] in NOTES[index], review
        assert token in preview and ("饮用水", "号码布")[index] in preview, "合成材料的物品或数量未通过验收：" + preview
        remote_view = next(p for p in other.request(path)["participants"] if not p["mine"])
        assert "preview" not in remote_view and "summary" not in remote_view and "assessment" not in remote_view
        print("复核通过", preview, "｜已匹配原文", review["quote"], flush=True)
        if index == 1:
            act(client, "share", state="ready", summary="号码布已清点。")
        else:
            act(client, "share", state="ready")
    old = left.request(path)["reportVersion"]
    reason = "请根据清单补上号码布的数量和单位。"
    left.request(path + "/agent/request-changes", {"reportVersion": old, "member": peer, "reason": reason})
    expect_denial(lambda: left.request(path + "/accept-report", {"reportVersion": old}), 409)
    returned = mine(right)
    assert returned["changeRequest"] == reason and returned["previousSummary"] == "号码布已清点。"
    if stop_at_correction:
        return item["id"]
    space = right.request("/api/me")["space"]
    original = right.request(f"/api/spaces/{space}/resources/{returned['sourceId']}")["text"]
    assert original == NOTES[1]
    act(right, "share", state="ready", summary="本人已核对清单，号码布共 28 件。")
    version = left.request(path)["reportVersion"]
    assert old != version and mine(right)["editedByMember"]
    expect_denial(lambda: left.request(path + "/accept-report", {"reportVersion": old}), 409)
    print("定向退回后，Bob 核对了私人原文并补正为 28 件。旧报告两次签收均被拒绝。", flush=True)
    receipt = left.request(path + "/accept-report", {"reportVersion": version})
    assert right.request(path)["receipt"] == receipt
    right.request(path + "/withdraw", {"revision": mine(right)["revision"]})
    assert not left.request(path)["receipt"]
    expect_denial(lambda: left.request(path + "/accept-report", {"reportVersion": version}), 409)
    print("双方已读取同一回执，撤回后旧版验收被拒绝。报告版本", version, flush=True)


def action_case(clients, path, version, verify, parallel=False):
    alice, bob, chen, other = clients
    endpoint = path + "/decision/task/"
    convert = {"version": version, "candidate": "any"}
    expect_denial(lambda: alice.request(endpoint + "convert", convert), 409)
    for member in clients[:3]:
        member.request(path + "/decision/vote", {"version": version, "choice": "agree"})
    component = manage("component", "register", "components/line-count/manifest.json", "components/line-count/module.wat")
    inputs = {}
    for member, name in zip(clients[:3], ("demo-alice", "demo-bob", "demo-chen"), strict=True):
        manage("component", "allow", component, name)
        private = "/api/spaces/" + member.request("/api/me")["space"]
        lines = ["合成补货登记 " + letter for letter in "ABCD"]
        if parallel and member is chen:
            lines = ["合成到货登记 " + letter for letter in "AB"]
        note = member.request(private + "/resources", {"text": "\n".join(lines)})
        inputs[member] = (private, note["id"])
    if not verify:
        return
    if parallel:
        from parallel_case import verify_parallel
        verify_parallel(clients, path, version, component, inputs, expect_denial)
        return
    expect_denial(lambda: other.request(endpoint + "convert", convert), 404)
    expect_denial(lambda: bob.request(endpoint + "convert", convert), 403)
    task = alice.request(endpoint + "convert", convert)
    assert alice.request(endpoint + "convert", convert) == task
    def change(member, operation, record, **data):
        return member.request(endpoint + operation, {"version": version, "revision": record["revision"], **data})
    def claim(member):
        try:
            return change(member, "claim", task)
        except HTTPError as exc:
            if exc.code != 409:
                raise
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, (bob, chen)))
    assert sum(c is not None for c in claims) == 1
    index = next(i for i, c in enumerate(claims) if c)
    holder = (bob, chen)[index]
    claimed = claims[index]
    # Exercise the actual second-device client even when Chen won the contention.
    if isinstance(bob, DeviceClient) and holder is chen:
        reopened = change(chen, "release", claimed)
        holder, claimed = bob, change(bob, "claim", reopened)
    running = change(holder, "start", claimed)
    private, source = inputs[holder]
    run = holder.request(private + "/components/" + component + "/runs", {"resource": source, "requestId": str(uuid.uuid4())})
    proofs = holder.request(endpoint + "evidence")["runs"]
    assert run["status"] == "succeeded" and proofs[0]["id"] == run["id"] and proofs[0]["proof"]["metrics"] == {"value": 4}
    expect_denial(lambda: alice.request(endpoint + "evidence"), 404)
    submitted = change(holder, "submit", running, result="已核对四条合成登记。", evidence=run["id"])
    done = change(alice, "accept", submitted)
    assert done["id"] == task["id"] and done["state"] == "done"
    for member in clients[:3]:
        report = member.request(path)
        outcome = report["decision"]["task"]
        assert report["receipt"]["version"] == version and outcome["acceptedAt"] and outcome["evidence"] == proofs[0]["proof"]
        assert run["id"] not in str(outcome) and source not in str(outcome) and "合成补货登记 A" not in str(outcome)
    seat = next(p for p in chen.request(path)["participants"] if p["mine"])
    chen.request(path + "/withdraw", {"revision": seat["revision"]})
    assert "task" not in alice.request(path)["decision"]
    expect_denial(lambda: change(alice, "accept", submitted), 409)
    print("三人会签、重复建单、双人并发认领、本人执行和提交、发起人验收及撤回均已核对。实际组件统计为 4 条。", flush=True)


def joint_case(clients, team, peers, sources, verify, action=False, parallel=False):
    alice, bob, chen, other = clients
    goal = "三人各自核对清单中的饮用水数量和单位，汇总库存、需求和到货情况，决定需要补充多少。"
    preview = {"goal": goal, "participants": peers[:2]}
    try:
        plan = alice.request(team + "/plans/preview", preview)
    except HTTPError as exc:
        if exc.code not in (429, 503):
            raise
        print("本机模型暂未返回可用分工，稍后重新生成一次。", flush=True)
        time.sleep(3)
        plan = alice.request(team + "/plans/preview", preview)
    assert len(plan["steps"]) == 3
    item = alice.request(team + "/plans/publish", {"ticket": plan["ticket"], "days": "1",
                         "requestId": str(uuid.uuid4()), "acceptance": "unanimous"})
    path = team + "/missions/" + item["id"]
    def mine(client):
        return next(p for p in client.request(path)["participants"] if p["mine"])
    expect_denial(lambda: other.request(path), 404)
    for c, source in zip(clients[:3], sources, strict=True):
        c.request(path + "/agent/authorize", {"revision": mine(c)["revision"], "source": source, "schedule": "background"})
    deadline = time.monotonic() + 530
    for c, quantity in zip(clients, ("36", "48", "8")):
        seat = mine(c)
        while seat["phase"] not in ("done", "paused") and time.monotonic() < deadline:
            time.sleep(1)
            seat = mine(c)
        assert seat["phase"] == "done" and quantity + "瓶" in seat["preview"].replace(" ", ""), seat
        c.request(path + "/agent/share", {"revision": seat["revision"], "state": "ready"})
    report = alice.request(path)
    basis = report["reportVersion"]
    def propose(text, round_number):
        return alice.request(path + "/decision/propose", {"text": text, "reportVersion": basis,
                            "round": str(round_number)})["version"]
    def vote(client, version, choice="agree", **data):
        return client.request(path + "/decision/vote", {"version": version, "choice": choice, **data})
    proposal = "核对四条合成补货登记，并提交登记条数和核对结果。" if action else "在活动前补充饮用水 4 瓶。"
    if parallel:
        proposal = "分别统计补货登记和到货登记的条数。提交两份独立的计数结果，由发起人汇总。"
    first = propose(proposal, 0)
    print("三份实际模型草稿已按本人身份核对并分享。库存 36 瓶、需求 48 瓶、预计到货 8 瓶。", flush=True)
    if action or parallel:
        action_case(clients, path, first, verify, parallel)
        return item["id"]
    if not verify:
        return item["id"]
    expect_denial(lambda: alice.request(path + "/accept-report", {"reportVersion": basis}), 409)
    vote(alice, first)
    vote(bob, first)
    assert not chen.request(path)["receipt"]
    vote(chen, first, "revise", reason="请写明谁负责补货。")
    changed = alice.request(path)["decision"]
    assert changed["state"] == "changes" and not any(v["choice"] == "agree" for v in changed["votes"])
    second = propose("由 Alice 在活动前补充饮用水 4 瓶，并向筹备组登记。", 1)
    expect_denial(lambda: vote(bob, first), 409)
    vote(chen, second)
    # Two independent sessions deliver the final approvals concurrently.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(vote, c, second) for c in (alice, bob)]
        for result in results:
            assert result.result()["version"] == second
    receipt = alice.request(path)["receipt"]
    assert receipt["version"] == second and receipt["reportVersion"] == basis
    assert set(receipt["reviewers"]) == {"demo-alice", "demo-bob", "demo-chen"}
    assert all(c.request(path)["receipt"] == receipt for c in (bob, chen))
    chen.request(path + "/withdraw", {"revision": mine(chen)["revision"]})
    after = bob.request(path)
    assert after["receipt"] is None and "proposal" not in after["decision"]
    expect_denial(lambda: vote(alice, second), 409)
    print("两票待签，异议清票，旧票被拒。三人读取同一新版回执，撤回后回执失效。议案版本", second, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    case = parser.add_mutually_exclusive_group()
    case.add_argument("--prepare-correction", action="store_true", help="Open an isolated synthetic case ready for Bob to revise")
    case.add_argument("--joint", action="store_true", help="Open a three-person unanimous decision")
    case.add_argument("--action", action="store_true", help="Open a signed proposal ready for task conversion")
    case.add_argument("--parallel", action="store_true", help="Open a signed proposal ready for local Agent decomposition")
    case.add_argument("--coverage", action="store_true", help="Open the four-person missing-return example")
    peers = parser.add_mutually_exclusive_group()
    peers.add_argument("--ios-simulator", metavar="UDID", help="Booted iPhone simulator on this Apple Silicon Mac")
    peers.add_argument("--ssh-peer", metavar="HOST", help="Authorized second computer with Python 3 and trusted SSH")
    args = parser.parse_args()
    joint = args.joint or args.action or args.parallel or args.coverage
    verify = args.verify or args.ios_simulator or args.ssh_peer
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="cios-model-demo-") as temp:
        os.environ.update(CIOS_STATE_DIR=temp, CIOS_TRUST_DOMAIN="local", CIOS_SECRET_KEY=secrets.token_urlsafe(48),
                          DJANGO_SETTINGS_MODULE="cios.settings")
        sys.path.insert(0, str(ROOT))
        manage("migrate", "--noinput")
        names = ("demo-alice", "demo-bob", "demo-chen", "demo-peer") if joint else ("demo-alice", "demo-bob", "demo-peer")
        if args.coverage:
            from coverage_case import NOTES as coverage_notes, coverage_case
            names = ("demo-alice", "demo-bob", "demo-chen", "demo-dai")
        passwords = [secrets.token_urlsafe(16) for _ in names]
        for name, password in zip(names, passwords):
            manage("provision", name, password=password)
        from django.conf import settings
        from desktop.browser_compat import demo_server
        prefix = "cios_action" if args.action else ("cios_joint" if joint else "cios_model")
        if args.parallel:
            prefix = "cios_parallel"
        if args.coverage:
            prefix = "cios_coverage"
        settings.CSRF_COOKIE_NAME, settings.SESSION_COOKIE_NAME = prefix + "_csrf", prefix + "_session"
        with demo_server(background=True) as port, remote_member(args, port, temp) as right:
            left, outsider = LocalClient(port, timeout=530), LocalClient(port)
            clients = (left, right, LocalClient(port), outsider) if joint else (left, right, outsider)
            for client, name, password in zip(clients, names, passwords, strict=True):
                client.login(name, password)
            if isinstance(right, DeviceClient):
                print("第二端", json.dumps(right.device, ensure_ascii=False), flush=True)
            team = "/api/groups/" + left.request("/api/groups", {"name": "合成运动会筹备组"})["id"]
            peers, sources = [], []
            for client in clients[1:]:
                address = client.request("/api/me")["space"]
                member = left.request(team + "/members", {"address": address})["membership"]
                client.request(team + "/members/" + member + "/accept", {})
                peers.append(member)
            for client, note in zip(clients, coverage_notes if args.coverage else (JOINT_NOTES if joint else NOTES)):
                private = "/api/spaces/" + client.request("/api/me")["space"]
                sources.append(client.request(private + "/resources", {"text": note})["id"])
            if args.coverage:
                item = coverage_case(clients, team, peers, sources, verify, expect_denial)
                if verify:
                    return
            elif joint:
                print("正在临时空间以三名合成成员身份准备模型报告与待签议案。", flush=True)
                item = joint_case(clients, team, peers, sources, verify, args.action, args.parallel)
                if verify:
                    return
            elif verify:
                workflow(left, right, outsider, team, peers[0], sources)
                return
            if not verify:
                address = f"http://127.0.0.1:{port}/workbench/"
                if joint:
                    address += "#mission/" + team.rsplit("/", 1)[-1] + "/" + item
                    if args.coverage:
                        print("Alice 点「让 Agent 拆分」选 3 项，查看缺失的退库登记。补正第 4 项或重新拆成 4 项，通过核对后发布。")
                    elif args.parallel:
                        print("Alice 点「让 Agent 拆分」，核对并发布两项分工。Bob 认领补货统计，Chen 认领到货统计，各自运行组件提交结果。Alice 汇总验收。")
                    elif args.action:
                        print("Alice 点「转为执行任务」。Bob 或 Chen 认领、开始执行，运行 synthetic-lines 核对四条合成补货登记，提交后由 Alice 验收。")
                    else:
                        print("使用三个浏览器个人资料打开同一地址。Alice、Bob 可先同意，Chen 可要求写明补货负责人。")
                elif args.prepare_correction:
                    print("正在临时空间模拟初次授权、分享和退回，使用本机模型准备合成案例。", flush=True)
                    item = workflow(left, right, outsider, team, peers[0], sources, stop_at_correction=True)
                    address += "#mission/" + team.rsplit("/", 1)[-1] + "/" + item
                    print("用两个浏览器个人资料分别登录。Bob 点「补正我的结论」，Alice 验收重新分享的报告。")
                else:
                    print("两份合成材料已就绪。Alice 点「用大模型拆解目标」，仅勾选 Bob。建议输入：", GOAL)
                print("模型协作工作台 ", address)
                for name, password in zip(names if args.coverage else names[:-1], passwords):
                    print(name, password)
                print("Control-C 清理本次演示。", flush=True)
                try:
                    Event().wait()
                except KeyboardInterrupt:
                    pass


if __name__ == "__main__":
    main()
