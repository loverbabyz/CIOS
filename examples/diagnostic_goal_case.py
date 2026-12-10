"""Exercise the complete natural-language route over authenticated HTTP."""
import json
import uuid

from mission_demo import ROOT
from model_demo import expect_denial


RECHECK_GOAL = "请核对手机钥匙的连接记录，确认日志是否包含超时事件并交给我复核。"
CONSENT = "analyze-and-share-findings-v1"


def partial_log(analyst):
    first_line = (ROOT / "components/digital-key/example.jsonl").read_text().splitlines()[0]
    root = "/api/spaces/" + analyst.request("/api/me")["space"]
    return analyst.request(root + "/resources", {"text": first_line})["id"]


def prepare_recheck(reviewer, analyst, team, member):
    draft = reviewer.request(team + "/diagnoses/preview", {"goal": RECHECK_GOAL, "analyst": member})
    assert draft.get("capability") == "analyze-events"
    mission = reviewer.request(team + "/diagnoses/publish", {"ticket": draft["ticket"], "requestId": str(uuid.uuid4())})
    path = team + "/missions/" + mission["id"]
    run = analyst.request(path + "/diagnosis/authorize", {"revision": "1", "input": partial_log(analyst), "consent": CONSENT})
    assert run["status"] == "succeeded"
    return path


def prepare_followup(reviewer, analyst, team, member, goal=RECHECK_GOAL, request_id=None):
    draft = reviewer.request(team + "/diagnoses/preview", {"goal": goal, "analyst": member})
    assert draft.get("capability") == "analyze-events"
    mission = reviewer.request(team + "/diagnoses/publish", {"ticket": draft["ticket"], "requestId": str(request_id or uuid.uuid4())})
    path = team + "/missions/" + mission["id"]
    mine = next(p for p in analyst.request(path)["participants"] if p["mine"])
    if mine["state"] == "pending" and mine["revision"] == "1":
        run = analyst.request(path + "/diagnosis/authorize", {"revision": "1", "input": "example", "consent": CONSENT})
        assert run["status"] == "succeeded"
    report = reviewer.request(path)
    assert report["outcome"] == "complete"
    reviewer.request(path + "/accept-report", {"reportVersion": report["reportVersion"]})
    return path


def verify_action(reviewer, analyst, path, member, receipt):
    decision = path + "/decision/"
    proposal = {"text": "请逐项核对两条合成事件和候选规则，记录对应关系。", "round": "0", "reportVersion": receipt["version"]}
    ballot = reviewer.request(decision + "propose", proposal)
    reviewer.request(decision + "vote", dict(ballot, choice="agree"))
    expect_denial(lambda: reviewer.request(decision + "task/convert", dict(ballot, candidate=member)), 409)
    analyst.request(decision + "vote", dict(ballot, choice="agree"))
    version = ballot["version"]
    task = reviewer.request(decision + "task/convert", dict(ballot, candidate=member))
    result = "已核对两条合成事件。超时记录对应候选规则 DKRA-IOS-001，根因仍需独立证据。"
    for actor, action, extra in ((analyst, "claim", {}), (analyst, "start", {}),
                                 (analyst, "submit", {"result": result, "evidence": "none"}), (reviewer, "accept", {})):
        task = actor.request(decision + "task/" + action, {"version": version, "revision": task["revision"], **extra})
    for actor in (reviewer, analyst):
        report = actor.request(path)
        d = report["decision"]
        assert report["receipt"] == receipt and d["receipt"]["reportVersion"] == receipt["version"]
        assert d["receipt"]["version"] == version != receipt["version"]
        assert d["task"]["state"] == "done" and d["task"]["result"] == result
    return version


def verify_goal(reviewer, analyst, team, member):
    def preview(text):
        return reviewer.request(team + "/diagnoses/preview", {"goal": text, "analyst": member})

    for unrelated in ("核对下周聚餐的餐费", "请立即打开车门"):
        assert preview(unrelated) == {"match": False, "reason": "unsupported"}
    assert preview("离线分析 BLE 会话日志")["capability"] == "analyze-events"
    draft = preview("请从这份手机钥匙连接记录里找出超时线索，交给我复核。")
    assert draft["match"] and draft["version"] == "0.5.0"
    args = {"ticket": draft["ticket"], "requestId": str(uuid.uuid4())}
    path = team + "/missions/" + reviewer.request(team + "/diagnoses/publish", args)["id"]
    assert reviewer.request(team + "/diagnoses/publish", args)["id"] == path.split("/")[-1]
    root = "/api/spaces/" + analyst.request("/api/me")["space"]
    assert not analyst.request(root + "/evidence")["runs"]
    assert analyst.request(root + "/mission-inbox")["items"][0]["action"] == "authorize-diagnosis"
    before = reviewer.request(path)
    accept = lambda c, version: c.request(path + "/accept-report", {"reportVersion": version})
    expect_denial(lambda: accept(reviewer, before["reportVersion"]), 409)
    grant = {"input": partial_log(analyst), "revision": "1", "consent": CONSENT}
    issue = lambda c: c.request(path + "/diagnosis/authorize", grant)
    expect_denial(lambda: issue(reviewer), 403)
    run = issue(analyst)
    assert run["status"] == "succeeded" and issue(analyst) == run
    first = reviewer.request(path)
    initial = next(p for p in first["participants"] if not p["mine"])
    assert initial["evidence"]["metrics"] == {"eventCount": 1, "sessionCount": 1}
    feedback = {"reportVersion": first["reportVersion"], "reason": "请补充连接开始后的超时事件。"}
    send_back = lambda c: c.request(path + "/diagnosis/request-recheck", feedback)
    expect_denial(lambda: send_back(analyst), 403)
    send_back(reviewer)
    expect_denial(lambda: send_back(reviewer), 409)
    expect_denial(lambda: accept(reviewer, first["reportVersion"]), 409)
    expect_denial(lambda: issue(analyst), 409)
    correction = analyst.request(path)
    mine = next(p for p in correction["participants"] if p["mine"])
    assert mine["recheckRequest"] == feedback["reason"] and not mine.get("evidence")
    assert len(analyst.request(root + "/evidence")["runs"]) == 1
    assert analyst.request(root + "/mission-inbox")["items"][0]["action"] == "recheck-diagnosis"
    original_run = run
    grant = {"input": "example", "revision": mine["revision"], "consent": CONSENT}
    run = issue(analyst)
    assert issue(analyst) == run and run["status"] == "succeeded" and run["id"] != original_run["id"]
    report = reviewer.request(path)
    result = next(p for p in report["participants"] if not p["mine"])
    assert result["evidence"]["metrics"] == {"eventCount": 2, "sessionCount": 1}
    assert "DKRA-IOS-001（L1）" in result["summary"]
    for private in (run["input"], run["artifact"], run["id"], "connect_timeout", "evidenceLines"):
        assert private not in json.dumps(report)
    for resource in (run["input"], run["artifact"]):
        expect_denial(lambda: reviewer.request(root + "/resources/" + resource), 404)
    expect_denial(lambda: accept(analyst, report["reportVersion"]), 403)
    expect_denial(lambda: accept(reviewer, before["reportVersion"]), 409)
    receipt = accept(reviewer, report["reportVersion"])
    assert receipt == analyst.request(path)["receipt"] == reviewer.request(path)["receipt"]
    action_version = verify_action(reviewer, analyst, path, member, receipt)
    retest_args = {"version": reviewer.request(path)["retestAction"]["version"], "requestId": str(uuid.uuid4())}
    retry = reviewer.request(path + "/diagnosis/retest", retest_args)
    assert reviewer.request(path + "/diagnosis/retest", retest_args) == retry
    new_path = team + "/missions/" + retry["id"]
    assert not reviewer.request(new_path)["receipt"]
    assert analyst.request(new_path)["retest"]["state"] == "awaiting-signature"
    second = analyst.request(new_path + "/diagnosis/authorize", {"input": "example-start", "revision": "1", "consent": CONSENT})
    assert second["status"] == "succeeded" and second["id"] != run["id"]
    new_report = reviewer.request(new_path)
    assert "before" not in new_report["retest"]
    signed = reviewer.request(new_path + "/accept-report", {"reportVersion": new_report["reportVersion"]})
    delta = reviewer.request(new_path)["retest"]
    assert delta == analyst.request(new_path)["retest"] and delta["state"] == "compared"
    assert delta["before"]["version"] == receipt["version"] and delta["after"]["version"] == signed["version"]
    assert (delta["before"]["eventCount"], delta["after"]["eventCount"]) == (2, 1)
    assert "DKRA-IOS-001" in delta["before"]["findings"] and "未匹配" in delta["after"]["findings"]
    case_path = team + "/diagnoses/cases/"
    question = {"question": "DKRA-IOS-001 在复测中还匹配吗？"}
    hit, = analyst.request(case_path + "search", question)["cases"]
    assert hit["mission"] == retry["id"] and hit["answer"] == "DKRA-IOS-001 行动前匹配（L1），复测未匹配。"
    citation = case_path + hit["mission"] + "/" + hit["citation"]
    facts = reviewer.request(citation)
    assert analyst.request(citation) == facts and facts["before"] == delta["before"] and facts["after"] == delta["after"]
    assert facts["result"] == reviewer.request(path)["decision"]["task"]["result"]
    expect_denial(lambda: reviewer.request(path + "/diagnosis/request-recheck", dict(feedback, reportVersion=receipt["version"])), 409)
    analyst.request(root + "/resources/" + original_run["input"] + "/delete", {})
    assert reviewer.request(path)["receipt"] == receipt
    analyst.request(root + "/resources/" + run["input"] + "/delete", {})
    assert reviewer.request(path)["receipt"] is None
    assert reviewer.request(new_path)["retest"] == {"state": "unavailable"}
    assert analyst.request(new_path)["receipt"] == signed
    expect_denial(lambda: analyst.request(citation), 404)
    assert not reviewer.request(case_path + "search", {"question": "两轮各有多少事件？"})["cases"]
    assert "decision" not in reviewer.request(path)
    expect_denial(lambda: reviewer.request(path + "/decision/task/convert", {"version": action_version, "candidate": member}), 409)
    expect_denial(lambda: issue(analyst), 409)
    print("补证和行动验收后重新授权复测，2 个事件对照 1 个事件。两人对照相同，删去行动前输入后撤下对照，复测签收独立有效。", flush=True)
    verify_agents(reviewer, analyst, team)


def verify_agents(reviewer, analyst, team):
    goal = {"goal": "请从这份手机钥匙连接记录里找出超时线索，交给我复核。", "requestId": str(uuid.uuid4())}
    mission = reviewer.request(team + "/diagnoses/dispatch", goal)
    path = team + "/missions/" + mission["id"]
    first = analyst.request(path)
    assert first["diagnosis"]["agents"] == {"analyst": "demo-analyst", "status": "awaiting"}
    expect_denial(lambda: reviewer.request(path + "/accept-report", {"reportVersion": first["reportVersion"]}), 409)
    grant = {"input": "example", "revision": "1", "consent": "analyze-replay-and-share-v1"}
    run = analyst.request(path + "/diagnosis/authorize", grant)
    report = reviewer.request(path)
    assert run["status"] == "succeeded" and report["diagnosis"]["agents"]["status"] == "verified"
    seat = next(p for p in report["participants"] if p["evidence"])
    assert "DKRA-IOS-001（L1）" in seat["summary"] and seat["evidence"]["metrics"] == {"eventCount": 2, "sessionCount": 1}
    receipt = reviewer.request(path + "/accept-report", {"reportVersion": report["reportVersion"]})
    assert analyst.request(path)["receipt"] == receipt
    analyst.request(path + "/withdraw", {"revision": "2"})
    assert not reviewer.request(path)["receipt"]
    print("三个 Agent 通过：目标自动分发、所选成员授权、双进程证据复算、复核人签收与撤回。", flush=True)
