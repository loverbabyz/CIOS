"""Verify the parallel demo using independent authenticated clients and genuine private Wasm runs."""
import uuid
from concurrent.futures import ThreadPoolExecutor


def verify_parallel(clients, path, version, component, inputs, deny):
    alice, bob, chen, other = clients
    prefix = path + "/decision/parallel/"
    request = {"version": version, "count": "2"}
    deny(lambda: other.request(prefix + "preview", request), 404)
    deny(lambda: bob.request(prefix + "preview", request), 403)
    preview = alice.request(prefix + "preview", request)
    assert len(preview["steps"]) == 2 and all(s["criterion"] for s in preview["steps"])
    print("拆分模型", preview["model"], "分工", [s["task"] for s in preview["steps"]], flush=True)
    publish = {"version": version, "ticket": preview["ticket"]}
    alice.request(prefix + "publish", publish)
    def plan(c=alice):
        return c.request(path)["decision"]["parallel"]
    tasks = plan()["items"]
    alice.request(prefix + "publish", publish)
    assert plan()["items"] == tasks
    def matching(keyword):
        found = [t for t in tasks if keyword in t["title"]]
        assert len(found) == 1
        return found[0]
    supply, arrival = matching("补货"), matching("到货")
    assert supply["id"] != arrival["id"]
    def action(client, task, op, revision, **data):
        return client.request(prefix + task["id"] + "/" + op, {"version": version, "revision": revision, **data})
    def begin(client, task):
        claim = action(client, task, "claim", task["revision"])
        return action(client, task, "start", claim["revision"])
    def run(client, task, count):
        private, source = inputs[client]
        result = client.request(private + "/components/" + component + "/runs",
                                 {"resource": source, "requestId": str(uuid.uuid4())})
        proof = client.request(prefix + task["id"] + "/evidence")["runs"][0]
        assert result["status"] == "succeeded" and proof["id"] == result["id"] and proof["proof"]["metrics"]["value"] == count
        return result["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        starts = [pool.submit(begin, c, t) for c, t in ((bob, supply), (chen, arrival))]
        left, right = (f.result() for f in starts)
        assert all(t["state"] == "running" for t in plan()["items"])
        executions = [pool.submit(run, c, t, n) for c, t, n in ((bob, supply, 4), (chen, arrival, 2))]
        first, second = (f.result() for f in executions)
    deny(lambda: bob.request(prefix + arrival["id"] + "/evidence"), 404)
    action(bob, supply, "submit", left["revision"], result="补货登记 4 条。", evidence=first)
    half = plan()
    review = {"version": version, "snapshot": half["snapshot"], "summary": "补货 4 条，到货 2 条，已分别核对。"}
    assert half["submitted"] == 1
    deny(lambda: alice.request(prefix + "review", review), 409)
    action(chen, arrival, "submit", right["revision"], result="到货登记 2 条。", evidence=second)
    deny(lambda: alice.request(prefix + "review", review), 409)
    review["snapshot"] = plan()["snapshot"]
    deny(lambda: chen.request(prefix + "review", review), 403)
    receipt = alice.request(prefix + "review", review)
    assert alice.request(prefix + "review", review) == receipt
    for client in clients[:3]:
        result = plan(client)
        assert result["state"] == "accepted" and result["review"]["version"] == receipt["version"]
        assert result["review"]["summary"] == review["summary"] and result["review"]["reviewer"] == "demo-alice"
        assert sorted(t["evidence"]["metrics"]["value"] for t in result["items"]) == [2, 4]
        assert all(s not in str(result) for s in (first, second, inputs[bob][1], inputs[chen][1], "合成到货登记 A"))
    private, source = inputs[bob]
    bob.request(private + "/resources/" + source + "/delete", {})
    after = plan()
    assert after["submitted"] == 1 and "review" not in after
    assert next(t for t in after["items"] if t["id"] == arrival["id"])["result"] == "到货登记 2 条。"
    deny(lambda: alice.request(prefix + "review", review), 409)
    print("两位成员同时处于执行中，分别运行组件得到 4、2。提前汇总和旧快照被拒，三人读取同版回执，删除一份证据仅退回对应项。", flush=True)
