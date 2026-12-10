import hashlib
import json
from unittest.mock import patch
from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from cios_app.diagnostics import diagnostic_agents
from . import dkra
from cios_app.diagnostics.diagnostic_goals import SCOPE
from .models import AuditEvent, ComponentVersion, Execution, InvocationPermit, Membership, Mission, Resource, SharedWorkspace
from .tests import provision


@override_settings(ENTERPRISE=True, CIOS_TRUST_DOMAIN="enterprise", ALLOWED_HOSTS=["testserver"])
class DiagnosticGoalsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-diagnosis-" + n) for n in ("review", "analyze", "third")]
        cls.group = SharedWorkspace.objects.create(owner=cls.spaces[0].owner, name="合成协作组")
        cls.members = [Membership.objects.create(workspace=cls.group, user=s.owner, accepted_at=timezone.now())
                       for s in cls.spaces]
        profile = json.loads(dkra.MANIFESTS["0.5.0"].read_text())
        cls.component = ComponentVersion.objects.create(name=profile["metadata"]["id"], version="0.5.0",
            digest=profile["spec"]["packageSha256"], manifest=profile, wasm=b"")

    def setUp(self):
        self.clients = [Client(enforce_csrf_checks=True) for _ in self.spaces]
        for c, s in zip(self.clients, self.spaces):
            c.force_login(s.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
        self.team = f"/api/groups/{self.group.pk}"
        self.goal = {"goal": "诊断 BLE连接超时", "analyst": str(self.members[1].pk)}
        self.grant = {"revision": "1", "input": "example", "consent": SCOPE}

    def post(self, actor, path, data, status):
        r = self.clients[actor].post(path, data, content_type="application/json")
        self.assertEqual(r.status_code, status, r.content)
        event = AuditEvent.objects.get(pk=r["X-Audit-ID"])
        self.assertEqual((event.actor, event.status), (self.spaces[actor].owner, status))
        if status == 404:
            self.assertEqual(r.json(), {"error": "not_found"})
        return r.json()

    def publish(self):
        with patch("cios.local_model.infer", return_value="analyze-events") as model:
            draft = self.post(0, self.team + "/diagnoses/preview", self.goal, 200)
        model.assert_called_once_with("diagnostic-route", {"goal": self.goal["goal"]})
        args = {"requestId": str(uuid4()), "ticket": draft["ticket"]}
        endpoint = self.team + "/diagnoses/publish"
        self.post(2, endpoint, args, 404)
        self.post(0, endpoint, dict(args, ticket=args["ticket"] + "x"), 400)
        mission = self.post(0, endpoint, args, 201)["id"]
        self.assertEqual(self.post(0, endpoint, args, 200)["id"], mission)
        return self.team + "/missions/" + mission

    def test_no_match_unavailable_domain_and_inference_failure(self):
        path = self.team + "/diagnoses/preview"
        with patch("cios.local_model.infer", return_value="analyze-events"):
            for goal in ("核对聚餐费用", "请为蓝牙耳机写故障宣传文案", "请立即打开车门"):
                self.assertEqual(self.post(0, path, dict(self.goal, goal=goal), 200),
                                 {"match": False, "reason": "unsupported"})
            with override_settings(ENTERPRISE=False, CIOS_TRUST_DOMAIN="local"):
                self.post(0, path, self.goal, 404)
            ComponentVersion.objects.all().delete()
            self.assertEqual(self.post(0, path, self.goal, 200)["reason"], "unavailable")
        from .local_model import ModelError
        with patch("cios.local_model.infer", side_effect=ModelError()):
            self.post(0, path, self.goal, 503)
        self.assertFalse(Mission.objects.exists())
        self.assertFalse(Execution.objects.exists())

    def test_three_agents_route_verify_reject_mismatch_and_sign_current_version(self):
        route = self.team + "/diagnoses/dispatch"
        args = {"goal": self.goal["goal"], "requestId": str(uuid4())}
        with patch("cios.local_model.infer", return_value="analyze-events") as model:
            with override_settings(ENTERPRISE=False):
                self.post(0, route, args, 404)
            self.post(0, route, dict(args, analyst=str(self.members[2].pk)), 400)
            self.assertEqual(self.post(0, route, args, 200)["reason"], "no-analyst")
            permit = InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
            mission = self.post(0, route, args, 201)
            self.assertEqual(self.post(0, route, args, 200), mission)
            self.post(0, route, dict(args, goal="另一个目标"), 409)
            self.assertEqual(model.call_count, 2)
        path = self.team + "/missions/" + mission["id"]
        auth = path + "/diagnosis/authorize"
        info = lambda: self.clients[0].get(path).json()
        version = {"reportVersion": info()["reportVersion"]}
        self.assertEqual(info()["diagnosis"]["agents"]["analyst"], self.spaces[1].owner.username)
        self.post(0, path + "/accept-report", version, 409)
        self.assertEqual(self.clients[2].get(path).json(), {"error": "not_found"})
        grant = dict(self.grant, consent=diagnostic_agents.CONSENT)
        self.post(2, auth, grant, 404)
        self.post(0, auth, grant, 403)
        self.post(1, auth, self.grant, 400)
        self.assertFalse(Execution.objects.exists())
        output = {"logSha256": hashlib.sha256(dkra.sample_text("synthetic-ble").encode()).hexdigest(),
            "lineCount": 2, "eventCount": 2, "sessionCount": 1, "evidenceLines": ["L1", "L2"],
            "candidateRules": [{"id": "DKRA-IOS-001", "level": "L1"}]}
        with patch("cios.runtime.run_module", side_effect=[output, dict(output, candidateRules=[])]):
            self.assertEqual(self.post(1, auth, grant, 201)["error"], "EVIDENCE_MISMATCH")
        self.assertEqual(info()["diagnosis"]["agents"]["status"], "mismatch")
        self.assertNotIn("DKRA-IOS-001", str(info()))
        self.post(0, path + "/accept-report", {"reportVersion": info()["reportVersion"]}, 409)
        with patch("cios.runtime.run_module", return_value=output) as runs:
            retry = dict(grant, revision="2")
            run = self.post(1, auth, retry, 201)
            self.assertEqual(self.post(1, auth, retry, 200), run)
            self.assertEqual(runs.call_count, 2)
        self.assertEqual(info()["diagnosis"]["agents"]["status"], "verified")
        for secret in (run["input"], run["artifact"], run["id"], "evidenceLines", output["logSha256"]):
            self.assertNotIn(secret, str(info()))
        self.post(0, path + "/accept-report", version, 409)
        version = {"reportVersion": info()["reportVersion"]}
        self.post(1, path + "/accept-report", version, 403)
        self.post(2, path + "/accept-report", version, 404)
        self.post(0, path + "/accept-report", version, 200)
        self.assertEqual(info()["receipt"]["version"], version["reportVersion"])
        self.assertEqual(list(AuditEvent.objects.filter(action="agent.verify").order_by("activity_revision").values_list("status", flat=True)), [409, 200])
        permit.revoked_at = timezone.now()
        permit.save()
        self.assertIsNone(info()["receipt"])
        self.assertEqual(info()["diagnosis"]["agents"]["status"], "unavailable")
        self.post(1, auth, retry, 409)

    def test_scheduler_receipt_tracks_grants_and_shared_audience(self):
        from cios_app.components.release_checks import CONSENT
        goal = "核对发布变更和测试结果，同时诊断手机钥匙连接超时"
        self.post(0, self.team + "/release-role", {"role": "changes"}, 200)
        self.post(2, self.team + "/release-role", {"role": "tests"}, 200)
        permit = InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        with patch("cios.local_model.infer", return_value="analyze-events"):
            root = self.post(0, self.team + "/capabilities/dispatch", {"goal":goal, "requestId":str(uuid4())}, 201)
        base = self.team + "/missions/"
        path = base + root["id"]
        info = lambda: self.clients[0].get(path).json()
        initial = info()
        release, diagnosis = [base + b["id"] for b in initial["branches"]]
        for actor, private in ((1, release), (2, diagnosis)):
            for url in (path, private):
                denied = self.clients[actor].get(url)
                self.assertEqual((denied.status_code, denied.json()), (404, {"error":"not_found"}))
        self.assertNotIn("schedulerParent", self.clients[2].get(release).json())
        for actor, kind, sample in ((0, "changes", "changes"), (2, "tests", "supplement")):
            self.post(actor, release + "/release/authorize",
                      {"revision":"1", "source":"sample:"+sample, "kind":kind, "consent":CONSENT}, 200)
        output = {"logSha256":hashlib.sha256(dkra.sample_text("synthetic-ble").encode()).hexdigest(),
                  "lineCount":2, "eventCount":2, "sessionCount":1, "evidenceLines":["L1", "L2"],
                  "candidateRules":[{"id":"DKRA-IOS-001", "level":"L1"}]}
        with patch("cios.runtime.run_module", return_value=output):
            self.post(1, diagnosis + "/diagnosis/authorize", dict(self.grant, consent=diagnostic_agents.CONSENT), 201)
        self.post(0, path + "/accept-report", {"reportVersion":initial["reportVersion"]}, 409)
        for child in (release, diagnosis):
            child_version = self.clients[0].get(child).json()["reportVersion"]
            self.post(0, child + "/accept-report", {"reportVersion":child_version}, 409)
        signed = self.post(0, path + "/accept-report", {"reportVersion":info()["reportVersion"]}, 200)
        self.assertEqual(signed, info()["receipt"])
        self.assertNotIn(output["logSha256"], str(info()))
        permit.revoked_at = timezone.now()
        permit.save()
        self.assertIsNone(info()["receipt"])
        self.assertEqual(info()["counts"]["unavailable"], 1)
        self.post(0, path + "/accept-report", {"reportVersion":signed["version"]}, 409)

    def test_verifier_checks_original_even_when_identical_outputs_agree(self):
        src = dkra.sample_text("synthetic-ble")
        good = {"logSha256": hashlib.sha256(src.encode()).hexdigest(), "lineCount": 2, "eventCount": 2,
            "sessionCount": 1, "evidenceLines": ["L1", "L2"], "candidateRules": []}
        for changes in ({"logSha256": "0"*64}, {"lineCount": 1}, {"eventCount": 1},
                        {"evidenceLines": ["L2", "L2"]}, {"evidenceLines": ["L1", "L3"]},
                        {"candidateRules": [{"id": "DKRA-IOS-003", "level": "L1"}]}):
            data = {**good, **changes}
            with patch("cios.runtime.run_module", return_value=data) as replay:
                self.assertEqual(diagnostic_agents.verify_evidence(self.component, src, data, lambda: True),
                                 {"error": "EVIDENCE_MISMATCH"})
                replay.assert_not_called()

    def test_dispatch_rechecks_membership_and_separates_reviewer_from_analyst(self):
        route = self.team + "/diagnoses/dispatch"
        args = {"goal": self.goal["goal"], "requestId": str(uuid4())}
        InvocationPermit.objects.create(user=self.spaces[0].owner, component=self.component)
        InvocationPermit.objects.create(user=self.spaces[2].owner, component=self.component)
        with patch("cios.local_model.infer", return_value="analyze-events"):
            m = self.post(0, route, args, 201)
        path = self.team + "/missions/" + m["id"]
        self.assertEqual(self.clients[0].get(path).json()["diagnosis"]["agents"]["analyst"], self.spaces[2].owner.username)
        self.assertEqual(self.clients[1].get(path).json(), {"error": "not_found"})
        def leave(mode, data):
            Membership.objects.filter(pk=self.members[0].pk).update(ended_at=timezone.now())
            return "analyze-events"
        with patch("cios.local_model.infer", side_effect=leave):
            self.post(0, route, dict(args, requestId=str(uuid4())), 404)
        self.assertEqual(Mission.objects.count(), 1)

    def test_withdraw_during_independent_replay_discards_verdict(self):
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        with patch("cios.local_model.infer", return_value="analyze-events"):
            m = self.post(0, self.team + "/diagnoses/dispatch", {"goal": self.goal["goal"], "requestId": str(uuid4())}, 201)
        path = self.team + "/missions/" + m["id"]
        output = {"logSha256": hashlib.sha256(dkra.sample_text("synthetic-ble").encode()).hexdigest(),
                  "lineCount": 2, "eventCount": 2, "sessionCount": 1, "evidenceLines": ["L1", "L2"], "candidateRules": []}
        calls = []
        def replay(component, text, authorized):
            calls.append(component.pk)
            self.assertTrue(authorized())
            if len(calls) == 2:
                self.post(1, path + "/withdraw", {"revision": "1"}, 200)
                self.assertFalse(authorized())
            return output
        with patch("cios.runtime.run_module", side_effect=replay):
            run = self.post(1, path + "/diagnosis/authorize", dict(self.grant, consent=diagnostic_agents.CONSENT), 201)
        self.assertEqual(calls, [self.component.pk, self.component.pk])
        self.assertEqual((run["status"], run["artifact"]), ("cancelled", None))
        self.assertFalse(AuditEvent.objects.filter(action="agent.verify").exists())

    def test_fixed_audience_and_permit_required_before_read_or_run(self):
        path = self.publish()
        authorize = path + "/diagnosis/authorize"
        self.post(2, authorize, self.grant, 404)
        self.assertEqual(self.clients[2].get(path).json(), {"error": "not_found"})
        self.post(0, authorize, self.grant, 403)
        self.post(1, authorize, dict(self.grant, consent="run-only"), 400)
        self.post(1, authorize, self.grant, 404)
        self.assertFalse(Resource.objects.exists())
        permit = InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        private = Resource.objects.create(space=self.spaces[0], text="另一位成员的合成资料")
        self.post(1, authorize, dict(self.grant, input=str(private.pk)), 404)
        self.post(1, path + "/contribute", {"revision": "1", "state": "ready", "summary": "手填", "evidence": "none"}, 409)
        permit.revoked_at = timezone.now()
        permit.save()
        self.post(1, authorize, self.grant, 404)
        self.assertFalse(Execution.objects.exists())

    def test_withdraw_during_execution_cancels_and_fences_old_consent(self):
        path = self.publish()
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        def interrupt(component, text, authorized):
            self.assertTrue(authorized())
            self.post(1, path + "/withdraw", {"revision": "1"}, 200)
            self.assertFalse(authorized())
            return {"candidateRules": [], "eventCount": 2, "sessionCount": 1}
        with patch("cios.execution.run_module", side_effect=interrupt):
            run = self.post(1, path + "/diagnosis/authorize", self.grant, 201)
        self.assertEqual(run["status"], "cancelled")
        self.assertIsNone(run["artifact"])
        self.post(1, path + "/diagnosis/authorize", self.grant, 409)
        self.assertFalse(AuditEvent.objects.filter(action="diagnosis.share").exists())
        self.assertIsNone(self.clients[0].get(path).json()["receipt"])

    def test_failed_input_retry_and_explicit_result_projection(self):
        path = self.publish()
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        private = Resource.objects.create(space=self.spaces[1], text="合成输入")
        output = {"candidateRules": [{"id": "DKRA-IOS-001", "level": "L1"}], "eventCount": 2,
                  "sessionCount": 1, "privateText": "PRIVATE_SENTINEL"}
        with patch("cios.execution.run_module", side_effect=[{"error": "INVALID_INPUT"}, output]) as execute:
            self.assertEqual(self.post(1, path + "/diagnosis/authorize", self.grant, 201)["status"], "failed")
            self.assertIsNone(self.clients[0].get(path).json()["receipt"])
            retry = dict(self.grant, revision="2", input=str(private.pk))
            run = self.post(1, path + "/diagnosis/authorize", retry, 201)
            self.assertEqual(self.post(1, path + "/diagnosis/authorize", retry, 200), run)
            self.assertEqual(execute.call_count, 2)
        report = self.clients[0].get(path).json()
        self.assertIn("DKRA-IOS-001", str(report))
        for sentinel in ("PRIVATE_SENTINEL", run["id"], str(private.pk), run["artifact"]):
            self.assertNotIn(sentinel, str(report))
        self.post(0, path + "/accept-report", {"reportVersion": report["reportVersion"]}, 200)
        self.post(1, path + "/withdraw", {"revision": "3"}, 200)
        self.assertIsNone(self.clients[0].get(path).json()["receipt"])
        self.post(1, path + "/diagnosis/authorize", retry, 409)

    def test_only_active_reviewer_can_return_current_unsigned_evidence(self):
        path = self.publish()
        send_back = path + "/diagnosis/request-recheck"
        feedback = {"reportVersion": self.clients[0].get(path).json()["reportVersion"], "reason": "请补充超时记录"}
        self.post(0, send_back, feedback, 409)
        self.post(1, send_back, feedback, 403)
        self.post(2, send_back, feedback, 404)
        with override_settings(ENTERPRISE=False, CIOS_TRUST_DOMAIN="local"):
            self.post(0, send_back, feedback, 404)
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        output = {"candidateRules": [], "eventCount": 1, "sessionCount": 1}
        with patch("cios.execution.run_module", return_value=output):
            self.post(1, path + "/diagnosis/authorize", self.grant, 201)
        self.post(0, send_back, feedback, 409)
        version = self.clients[0].get(path).json()["reportVersion"]
        self.post(0, send_back, dict(feedback, reportVersion=version, reason="   "), 400)
        self.post(0, path + "/accept-report", {"reportVersion": version}, 200)
        self.post(0, send_back, dict(feedback, reportVersion=version), 409)
        self.assertEqual(self.clients[1].get(path).json()["receipt"]["version"], version)

    def test_recheck_removes_proof_and_keeps_request_through_failed_retry(self):
        path = self.publish()
        authorize = path + "/diagnosis/authorize"
        send_back = path + "/diagnosis/request-recheck"
        permit = InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        initial = {"candidateRules": [], "eventCount": 1, "sessionCount": 1}
        with patch("cios.execution.run_module", return_value=initial):
            run = self.post(1, authorize, self.grant, 201)
        version = self.clients[0].get(path).json()["reportVersion"]
        feedback = {"reportVersion": version, "reason": "请补充第二条事件。"}
        self.post(0, send_back, feedback, 200)
        self.post(0, send_back, feedback, 409)
        self.post(0, path + "/accept-report", {"reportVersion": version}, 409)
        self.post(1, authorize, self.grant, 409)
        audit = AuditEvent.objects.get(action="diagnosis.recheck", status=200)
        self.assertEqual((str(audit.run_ref), audit.report_version, audit.actor), (run["id"], version, self.spaces[0].owner))
        self.assertEqual(self.clients[2].get(path).json(), {"error": "not_found"})
        def mine():
            return next(p for p in self.clients[1].get(path).json()["participants"] if p["mine"])
        self.assertEqual(mine(), {"mine": True, "state": "blocked", "username": self.spaces[1].owner.username,
                                  "revision": "3", "recheckRequest": feedback["reason"]})
        permit.revoked_at = timezone.now()
        permit.save()
        self.post(1, authorize, dict(self.grant, revision="3"), 404)
        self.assertEqual(Execution.objects.count(), 1)
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        with patch("cios.execution.run_module", return_value={"error":"INVALID_INPUT"}):
            self.assertEqual(self.post(1, authorize, dict(self.grant, revision="3"), 201)["status"], "failed")
        self.assertEqual((mine()["revision"], mine()["recheckRequest"]), ("4", feedback["reason"]))
        self.post(1, path + "/withdraw", {"revision": "4"}, 200)
        self.assertNotIn("recheckRequest", mine())
        self.post(1, authorize, dict(self.grant, revision="4"), 409)

    def test_followup_requires_two_signatures_and_loses_authority_on_withdrawal(self):
        path = self.publish()
        propose = path + "/decision/propose"
        report = lambda actor=0: self.clients[actor].get(path).json()
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        output = {"candidateRules": [], "eventCount": 2, "sessionCount": 1}
        with patch("cios.execution.run_module", return_value=output):
            self.post(1, path + "/diagnosis/authorize", self.grant, 201)
        version = report()["reportVersion"]
        proposal = {"round": "0", "text": "核对合成事件统计", "reportVersion": version}
        self.post(0, propose, proposal, 409)
        self.post(2, propose, proposal, 404)
        signed = self.post(0, path + "/accept-report", {"reportVersion": version}, 200)
        self.post(1, propose, proposal, 403)
        self.post(0, propose, dict(proposal, reportVersion="stale"), 409)
        with override_settings(ENTERPRISE=False):
            self.post(0, propose, proposal, 404)
        self.assertNotIn("decision", report())
        ballot = self.post(0, propose, proposal, 200)
        self.assertEqual(self.post(0, propose, proposal, 200), ballot)
        self.assertNotEqual(ballot["version"], version)
        self.assertEqual(report(1)["receipt"], signed)
        inbox = f"/api/spaces/{self.spaces[1].pk}/mission-inbox"
        self.assertEqual([item["action"] for item in self.clients[1].get(inbox).json()["items"]], ["vote"])
        self.post(2, path + "/decision/vote", dict(ballot, choice="agree"), 404)
        self.post(0, path + "/decision/vote", dict(ballot, choice="agree"), 200)
        convert = path + "/decision/task/convert"
        self.post(0, convert, dict(ballot, candidate="any"), 409)
        self.post(0, path + "/decision/parallel/preview", {"version": version, "count": "2"}, 409)
        self.post(1, path + "/decision/vote", dict(ballot, choice="agree"), 200)
        self.assertEqual(report()["decision"]["receipt"]["reportVersion"], signed["version"])
        self.post(0, convert, {"version": version, "candidate": "any"}, 409)
        self.post(0, convert, dict(ballot, candidate=str(self.members[1].pk)), 201)
        self.assertEqual([item["action"] for item in self.clients[1].get(inbox).json()["items"]], ["claim-task"])
        self.post(0, path + "/decision/task/claim", dict(ballot, revision="1"), 403)
        self.assertEqual(self.clients[2].get(path).json(), {"error": "not_found"})
        self.assertEqual(self.post(0, path + "/accept-report", {"reportVersion": version}, 200), signed)
        self.post(1, path + "/withdraw", {"revision": "2"}, 200)
        self.assertNotIn("decision", report())
        self.assertIsNone(report()["receipt"])
        self.post(1, path + "/decision/task/claim", dict(ballot, revision="1"), 409)
        with patch("cios.execution.run_module", return_value=output):
            self.post(1, path + "/diagnosis/authorize", dict(self.grant, revision="3"), 201)
        new_version = report()["reportVersion"]
        self.assertNotEqual(version, new_version)
        self.post(0, propose, dict(proposal, reportVersion=new_version, round="1"), 409)
        self.post(0, path + "/accept-report", {"reportVersion": new_version}, 200)
        self.assertEqual(report()["decision"]["state"], "draft")
        self.post(0, propose, proposal, 409)
        second = self.post(0, propose, dict(proposal, reportVersion=new_version, round="1"), 200)
        self.assertNotEqual(ballot, second)
        self.post(1, path + "/decision/vote", dict(ballot, choice="agree"), 409)

    def test_retest_requires_accepted_action_and_fresh_consent_from_the_original_pair(self):
        path = self.publish()
        actor0, actor1, third = self.clients
        route = path + "/diagnosis/retest"
        args = {"requestId": str(uuid4()), "version": "stale"}
        self.post(0, route, args, 409)
        self.post(1, route, args, 403)
        self.post(2, route, args, 404)
        InvocationPermit.objects.create(user=self.spaces[1].owner, component=self.component)
        output = {"candidateRules": [], "eventCount": 2, "sessionCount": 1}
        with patch("cios.execution.run_module", return_value=output):
            self.post(1, path + "/diagnosis/authorize", self.grant, 201)
        base = actor0.get(path).json()["reportVersion"]
        self.post(0, path + "/accept-report", {"reportVersion": base}, 200)
        ballot = self.post(0, path + "/decision/propose", {"text": "核对当前记录", "round": "0", "reportVersion": base}, 200)
        for actor in (0, 1):
            self.post(actor, path + "/decision/vote", dict(ballot, choice="agree"), 200)
        task = self.post(0, path + "/decision/task/convert", dict(ballot, candidate="any"), 201)
        for action in ("claim", "start", "submit"):
            values = {"result": "核对完毕", "evidence": "none"} if action == "submit" else {}
            task = self.post(1, path + "/decision/task/" + action, dict(ballot, revision=task["revision"], **values), 200)
        self.assertNotIn("retestAction", actor0.get(path).json())
        self.post(0, path + "/decision/task/accept", dict(ballot, revision=task["revision"]), 200)
        self.post(0, route, args, 409)
        args["version"] = actor0.get(path).json()["retestAction"]["version"]
        with override_settings(ENTERPRISE=False):
            self.post(0, route, args, 404)
        made = self.post(0, route, args, 201)
        self.assertEqual(self.post(0, route, args, 200), made)
        child = self.team + "/missions/" + made["id"]
        self.assertEqual(third.get(child).json(), {"error": "not_found"})
        self.post(2, child + "/diagnosis/authorize", self.grant, 404)
        self.post(0, child + "/diagnosis/authorize", self.grant, 403)
        self.assertEqual(Execution.objects.count(), 1)
        self.assertEqual(actor1.get(child).json()["retest"], {"state": "awaiting-signature", "baseline": path.split("/")[-1]})
        with patch("cios.execution.run_module", return_value={**output, "eventCount": 1}):
            new = self.post(1, child + "/diagnosis/authorize", dict(self.grant, input="example-start"), 201)
        self.assertNotIn("before", actor0.get(child).json()["retest"])
        search = self.team + "/diagnoses/cases/search"
        query = {"question": "两轮各有多少事件？"}
        self.assertEqual(self.post(0, search, query, 200)["cases"], [])
        version = actor0.get(child).json()["reportVersion"]
        self.post(0, child + "/accept-report", {"reportVersion": base}, 409)
        self.post(0, child + "/accept-report", {"reportVersion": version}, 200)
        result = actor0.get(child).json()["retest"]
        self.assertEqual(actor1.get(child).json()["retest"], result)
        self.assertEqual((result["before"]["eventCount"], result["after"]["eventCount"]), (2, 1))
        for ref in (new["input"], new["id"], new["artifact"]):
            self.assertNotIn(ref, str(result))
        hit, = self.post(1, search, query, 200)["cases"]
        citation = self.team + "/diagnoses/cases/" + made["id"] + "/" + hit["citation"]
        facts = actor0.get(citation).json()
        self.assertEqual(facts["result"], "核对完毕")
        self.assertEqual(facts["before"], result["before"])
        self.assertEqual(facts["after"], result["after"])
        self.assertEqual(self.post(2, search, query, 200)["cases"], [])
        denied = third.get(citation)
        self.assertEqual((denied.status_code, denied.json()), (404, {"error": "not_found"}))
        self.assertEqual(AuditEvent.objects.get(pk=denied["X-Audit-ID"]).action, "case.source")
        self.assertEqual(actor0.get(citation[:-64] + "0"*64).status_code, 404)
        for ref in (new["input"], new["id"], new["artifact"]):
            self.assertNotIn(ref, str(facts))
        self.assertEqual(self.post(0, search, {"question": "DKRA-IOS-002 两轮各有多少事件？"}, 200)["cases"], [])
        self.post(1, child + "/withdraw", {"revision": "2"}, 200)
        self.assertEqual(actor0.get(citation).status_code, 404)
        self.assertEqual(self.post(0, search, query, 200)["cases"], [])
        self.assertNotIn("after", actor0.get(child).json()["retest"])
        self.assertEqual(actor0.get(path).json()["receipt"]["version"], base)
        self.post(1, path + "/withdraw", {"revision": "2"}, 200)
        self.assertEqual(actor1.get(child).json()["retest"], {"state": "unavailable"})
        self.post(0, route, args, 409)

    def test_case_question_checks_domain_scope_and_membership_after_inference(self):
        path = self.team + "/diagnoses/cases/search"
        query = {"question": "以前采取了什么行动？"}
        self.post(0, path, {"question": "DKRA-IOS-001 和 DKRA-IOS-002"}, 400)
        self.post(0, path, {"question": "查 DKRA-"}, 400)
        with override_settings(ENTERPRISE=False):
            self.post(0, path, query, 404)
        def leave(mode, payload):
            Membership.objects.filter(pk=self.members[0].pk).update(ended_at=timezone.now())
            return "action"
        with patch("cios.local_model.infer", side_effect=leave) as model:
            self.post(0, path, query, 404)
        model.assert_called_once_with("case-question", query)
        with patch("cios.local_model.infer") as model:
            self.post(0, path, query, 404)
            self.assertEqual(self.post(1, path, {"question": "这辆车已经修好了吗？"}, 200)["intent"], "unsupported")
        model.assert_not_called()
