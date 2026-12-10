"""Prepare a signed enterprise task for a permitted analyst and a separate reviewer."""
import argparse
import json
import os
import secrets
import sys
import tempfile
import uuid
from pathlib import Path
from threading import Event

from enterprise_instance import PROFILE, WHEEL
from mission_demo import ROOT, manage
from model_demo import DeviceClient, LocalClient, expect_denial, remote_member


def team_members(reviewer, analyst):
    group = reviewer.request("/api/groups", {"name": "合成数字钥匙复核组"})["id"]
    team = "/api/groups/" + group
    member = reviewer.request(team + "/members", {"address": analyst.request("/api/me")["space"]})["membership"]
    analyst.request(team + "/members/" + member + "/accept", {})
    return team, member


def prepare(reviewer, analyst):
    team, member = team_members(reviewer, analyst)
    draft = reviewer.request(team + "/plans/preview", {
        "goal": "请两人核对合成蓝牙诊断的输入与验收要求，决定怎样提交诊断证据。", "participants": [member]})
    mission = reviewer.request(team + "/plans/publish", {"ticket": draft["ticket"], "days": "7",
                               "requestId": str(uuid.uuid4()), "acceptance": "unanimous"})["id"]
    path = team + "/missions/" + mission
    def mine(c):
        return next(s for s in c.request(path)["participants"] if s["mine"])
    for c, note in ((reviewer, "复核要求：核对事件数与会话数后签收。"),
                    (analyst, "执行要求：用 Digital Key 0.5.0 核对合成连接事件。")):
        root = "/api/spaces/" + c.request("/api/me")["space"]
        source = c.request(root + "/resources", {"text": note})["id"]
        c.request(path + "/agent/authorize", {"source": source, "revision": mine(c)["revision"]})
    reviewer.request(path + "/agent/dispatch", {"reportVersion": reviewer.request(path)["reportVersion"]})
    for c in (reviewer, analyst):
        seat = mine(c)
        assert seat["phase"] == "done" and seat["preview"]
        c.request(path + "/agent/share", {"state": "ready", "revision": seat["revision"]})
    version = reviewer.request(path + "/decision/propose", {"round": "0",
        "reportVersion": reviewer.request(path)["reportVersion"],
        "text": "分析员使用 Digital Key 0.5.0 诊断合成 BLE 连接日志，核对证据行后提交事件数和会话数，由复核人验收。"})["version"]
    for c in (reviewer, analyst):
        c.request(path + "/decision/vote", {"version": version, "choice": "agree"})
    reviewer.request(path + "/decision/task/convert", {"candidate": member, "version": version})
    return path, version


def verify(reviewer, analyst, path, version, component):
    prefix = path + "/decision/task/"
    def task(c):
        return c.request(path)["decision"]["task"]
    def act(c, op, **data):
        return c.request(prefix + op, {"version": version, "revision": task(c)["revision"], **data})
    expect_denial(lambda: act(reviewer, "claim"), 403)
    act(analyst, "claim")
    act(analyst, "start")
    root = "/api/spaces/" + analyst.request("/api/me")["space"]
    other = "/api/spaces/" + reviewer.request("/api/me")["space"]
    suffix = "/components/" + component + "/runs"
    args = {"example": "synthetic-ble", "requestId": str(uuid.uuid4())}
    expect_denial(lambda: reviewer.request(other + suffix, args), 404)
    expect_denial(lambda: analyst.request(other + suffix, args), 404)
    expect_denial(lambda: reviewer.request(root + suffix, args), 404)
    assert not reviewer.request(other + "/evidence")["runs"]
    run = analyst.request(root + suffix, args)
    assert run["status"] == "succeeded" and run["version"] == "0.5.0"
    assert analyst.request(root + suffix, args) == run
    for resource in (run["input"], run["artifact"]):
        expect_denial(lambda: reviewer.request(root + "/resources/" + resource), 404)
    raw = json.loads(analyst.request(root + "/resources/" + run["artifact"])["text"])
    assert raw["evidenceLines"] == ["L1", "L2"] and raw["candidateRules"] == [{"id": "DKRA-IOS-001", "level": "L1"}]
    assert task(reviewer)["state"] == "running"
    act(analyst, "submit", result="已复核 2 个事件，1 个会话。", evidence=run["id"])
    act(reviewer, "accept")
    done = task(reviewer)
    assert done["state"] == "done" and done["acceptedAt"] == task(analyst)["acceptedAt"]
    assert done["evidence"]["metrics"] == {"eventCount": 2, "sessionCount": 1}
    for private in (run["input"], run["artifact"], run["id"], raw["logSha256"], "DKRA-IOS-001", "connect_timeout"):
        assert private not in json.dumps(reviewer.request(path))
    analyst.request(root + "/resources/" + run["input"] + "/delete", {})
    reopened = task(reviewer)
    assert reopened["state"] == "running" and "acceptedAt" not in reopened and "evidence" not in reopened
    print("0.5.0 合成诊断通过：两行证据、一个候选规则。两人确认同一签收记录，删源后任务退回执行中。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, default=ROOT / ".local/enterprise/packages" / WHEEL)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--goal", action="store_true", help="由复核人用自然语言发起诊断")
    scenario = parser.add_mutually_exclusive_group()
    scenario.add_argument("--recheck", action="store_true", help="从一份待复核的单事件诊断开始体验补证")
    scenario.add_argument("--follow-up", action="store_true", help="从一份已签收的双事件诊断开始拟定后续行动")
    scenario.add_argument("--retest", action="store_true", help="从已验收的行动开始独立复测")
    scenario.add_argument("--cases", action="store_true", help="用自然语言查询一个已签收的合成复测案例")
    peer = parser.add_mutually_exclusive_group()
    peer.add_argument("--ios-simulator")
    peer.add_argument("--ssh-peer")
    args = parser.parse_args()
    if args.recheck or args.follow_up or args.retest or args.cases:
        args.goal = True
    if not args.wheel.is_file():
        parser.error("请用 --wheel 指定 Digital Key 0.5.0 离线 wheel，或先初始化本机企业域。")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="cios-ble-task-") as temp:
        os.environ.update(CIOS_STATE_DIR=temp, CIOS_TRUST_DOMAIN="enterprise", CIOS_DKRA_WHEEL=str(args.wheel.resolve()),
                          CIOS_ENTERPRISE_SECRET_KEY=secrets.token_urlsafe(48), DJANGO_SETTINGS_MODULE="cios.settings")
        sys.path.insert(0, str(ROOT))
        manage("migrate", "--noinput")
        accounts = {name: secrets.token_urlsafe(18) for name in ("demo-reviewer", "demo-analyst")}
        for name, password in accounts.items():
            manage("provision", name, password=password)
        component = manage("component", "register", str(PROFILE), str(args.wheel.resolve()))
        manage("component", "allow", component, "demo-analyst")
        from django.conf import settings
        from desktop.browser_compat import demo_server
        kind = "goal" if args.goal else "task"
        settings.SESSION_COOKIE_NAME = "cios_ble_" + kind + "_session"
        settings.CSRF_COOKIE_NAME = "cios_ble_" + kind + "_csrf"
        with demo_server() as port, remote_member(args, port, temp) as analyst:
            reviewer = LocalClient(port, timeout=530)
            for c, (name, password) in zip((reviewer, analyst), accounts.items(), strict=True):
                c.login(name, password)
            if isinstance(analyst, DeviceClient):
                print("分析员第二端", json.dumps(analyst.device, ensure_ascii=False), flush=True)
            checking = args.verify or args.ios_simulator or args.ssh_peer
            if args.goal:
                team, member = team_members(reviewer, analyst)
                if checking:
                    from diagnostic_goal_case import verify_goal
                    verify_goal(reviewer, analyst, team, member)
                    return
                if args.recheck or args.follow_up or args.retest or args.cases:
                    from diagnostic_goal_case import prepare_followup, prepare_recheck, verify_action
                    prepare_case = prepare_recheck if args.recheck else prepare_followup
                    path = prepare_case(reviewer, analyst, team, member)
                    if args.retest or args.cases:
                        verify_action(reviewer, analyst, path, member, reviewer.request(path)["receipt"])
                    _, _, _, group, _, mission = path.split("/")
                    route = f"mission/{group}/{mission}"
                    if args.cases:
                        from diagnostic_goal_case import CONSENT
                        again = reviewer.request(path + "/diagnosis/retest", {
                            "requestId": str(uuid.uuid4()), "version": reviewer.request(path)["retestAction"]["version"]})
                        second = team + "/missions/" + again["id"]
                        run = analyst.request(second + "/diagnosis/authorize", {"revision": "1", "input": "example-start", "consent": CONSENT})
                        assert run["status"] == "succeeded"
                        reviewer.request(second + "/accept-report", {"reportVersion": reviewer.request(second)["reportVersion"]})
                        route = f"cases/{group}"
                else:
                    route = "goals"
            else:
                path, version = prepare(reviewer, analyst)
                if checking:
                    verify(reviewer, analyst, path, version, component)
                    return
                _, _, _, group, _, mission = path.split("/")
                route = f"mission/{group}/{mission}"
            print(f"企业诊断工作台  http://127.0.0.1:{port}/workbench/#{route}")
            for name, password in accounts.items():
                print(name, password)
            start = "复核人先点「用自然语言发起诊断」。" if args.goal else "分析员认领任务后运行组件。"
            if args.recheck:
                start = "复核人先查看单事件摘要，点「退回补充日志」。"
            if args.follow_up:
                start = "复核人先点「拟定诊断后续行动」。"
            if args.retest:
                start = "复核人先点「发起行动后复测」。"
            if args.cases:
                start = "任选一位成员登录，在「诊断经验」选择问题即可查询。"
            print("Control-C 关闭本轮演示。" + start + "两人用独立浏览器个人资料登录。", flush=True)
            try:
                Event().wait()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
