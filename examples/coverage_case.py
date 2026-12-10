"""Four signers verify and repair a real model omission before publishing the work."""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor


TOPICS = ("补货", "到货", "领用", "退库")
NOTES = [f"合成{topic}清单：本期共有 {i} 条{topic}登记。" for i, topic in enumerate(TOPICS, 1)]
PROPOSAL = "四项分别统计：补货登记条数、到货登记条数、领用登记条数、退库登记条数。每份清单独立核对和提交。"


def coverage_case(clients, team, peers, sources, verify, expect_denial):
    owner = clients[0]
    plan = owner.request(team + "/plans/preview", {"goal": "四位成员分别核对自己的合成登记，报告清单种类及条数。", "participants": peers})
    item = owner.request(team + "/plans/publish", {"ticket": plan["ticket"], "days": "1",
                         "requestId": str(uuid.uuid4()), "acceptance": "unanimous"})["id"]
    path = team + "/missions/" + item
    def mine(c):
        return next(s for s in c.request(path)["participants"] if s["mine"])
    for c, source in zip(clients, sources, strict=True):
        c.request(path + "/agent/authorize", {"revision": mine(c)["revision"], "source": source, "schedule": "background"})
    deadline = time.monotonic() + 530
    for c in clients:
        seat = mine(c)
        while seat["phase"] not in ("done", "paused") and time.monotonic() < deadline:
            time.sleep(1)
            seat = mine(c)
        assert seat["phase"] == "done" and seat["preview"]
        c.request(path + "/agent/share", {"revision": seat["revision"], "state": "ready"})
    version = owner.request(path + "/decision/propose", {"text": PROPOSAL, "round": "0",
                            "reportVersion": owner.request(path)["reportVersion"]})["version"]
    for c in clients:
        c.request(path + "/decision/vote", {"version": version, "choice": "agree"})
    if verify:
        verify_correction(clients, path, version, expect_denial)
    return item


def verify_correction(clients, path, version, expect_denial):
    owner = clients[0]
    endpoint = path + "/decision/parallel/"
    def act(op, **data):
        return owner.request(endpoint + op, {"version": version, **data})
    draft = act("preview", count="3")
    assert not draft["complete"] and [c["source"] for c in draft["checks"] if not c["target"]] == ["退库登记条数"], draft["checks"]
    expect_denial(lambda: act("publish", ticket=draft["ticket"]), 409)
    assert "parallel" not in owner.request(path)["decision"]
    steps = draft["steps"] + [{"task": "统计退库登记条数", "criterion": "逐行核对退库登记条数并提交计数结果。"}]
    changes = {"ticket": draft["ticket"], "tasks": [s["task"] for s in steps], "criteria": [s["criterion"] for s in steps]}
    expect_denial(lambda: clients[1].request(endpoint + "recheck", {"version": version, **changes}), 403)
    corrected = act("recheck", **changes)
    assert corrected["complete"] and corrected["edited"] and all(c["target"] for c in corrected["checks"])
    expect_denial(lambda: act("publish", ticket=draft["ticket"]), 409)
    act("publish", ticket=corrected["ticket"])
    def batch(c):
        return c.request(path)["decision"]["parallel"]
    tasks = batch(owner)["items"]
    def execute(entry):
        i, (c, topic) = entry
        task = next(t for t in tasks if topic in t["title"])
        route = endpoint + task["id"] + "/"
        def change(op, record, **values):
            return c.request(route + op, {"version": version, "revision": record["revision"], **values})
        running = change("start", change("claim", task))
        change("submit", running, result=f"已核对{topic}登记 {i} 条。", evidence="none")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(execute, enumerate(zip(clients, TOPICS, strict=True), 1)))
    submitted = batch(owner)
    assert submitted["submitted"] == 4 and len({t["assignee"] for t in submitted["items"]}) == 4
    assert {t["result"] for t in submitted["items"]} == {f"已核对{t}登记 {i} 条。" for i, t in enumerate(TOPICS, 1)}
    act("review", snapshot=submitted["snapshot"], summary="四份清单已核对，共十条登记。")
    assert all(batch(c)["review"]["version"] == submitted["snapshot"] for c in clients)
    print("原议案五项核对，三项草案唯一漏项为退库登记条数。已拒绝发布，原发起人补正复核，四人分别提交并取得同一汇总回执。", flush=True)
