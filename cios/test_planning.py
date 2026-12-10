import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import local_model
from .agent_runner import advance_due
from .models import AgentStep, AuditEvent, JointDecision, Membership, Mission, Resource, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class PlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-plan-" + i) for i in "abc"]
        cls.team = SharedWorkspace.objects.create(owner=cls.spaces[0].owner, name="Synthetic")
        cls.seats = [Membership.objects.create(workspace=cls.team, user=s.owner, accepted_at=timezone.now())
                     for s in cls.spaces]
        cls.notes = [Resource.objects.create(space=s, text=f"private-note-{i}") for i, s in enumerate(cls.spaces)]

    def setUp(self):
        self.clients = []
        for s in self.spaces:
            client = Client(enforce_csrf_checks=True)
            client.force_login(s.owner)
            client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
            self.clients.append(client)
        self.model = self.enterContext(patch("cios.local_model.infer"))
        self.model.return_value = [{"task": "提取件数", "criterion": "给出整数"}, {"task": "整理名称", "criterion": "列出品种"}]
        self.group = f"/api/groups/{self.team.pk}"
        self.planning = {"goal": "核对库存", "participants": [str(self.seats[1].pk)]}
        self.draft = self.post(0, self.group + "/plans/preview", self.planning)["ticket"]
        self.model.assert_called_once_with("plan", {"goal": "核对库存", "members": 2})
        self.publish = {"days": "7", "ticket": self.draft, "requestId": str(uuid4())}
        self.item = self.post(0, self.group + "/plans/publish", self.publish, 201)["id"]
        self.path = self.group + "/missions/" + self.item
        self.model.reset_mock()
        self.model.return_value = "private-preview"

    def post(self, i, path, data, status=200):
        response = self.clients[i].post(path, data, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(AuditEvent.objects.get(pk=response["X-Audit-ID"]).status, status)
        return response.json()

    def own(self, i):
        return next(p for p in self.clients[i].get(self.path).json()["participants"] if p["mine"])

    def act(self, i, name, status=200, **data):
        return self.post(i, self.path + "/agent/" + name, {"revision": self.own(i)["revision"], **data}, status)

    def approve(self, i):
        self.act(i, "authorize", source=str(self.notes[i].pk))

    def test_draft_binding_and_publish_replay(self):
        where = self.group + "/plans/publish"
        self.assertEqual(self.post(0, where, self.publish)["id"], self.item)
        self.post(0, where, dict(self.publish, ticket=self.draft + "x"), 400)
        self.post(1, where, self.publish, 404)
        self.post(0, where, dict(self.publish, days="2"), 409)
        self.post(0, self.group + "/missions", dict(requestId=self.publish["requestId"], title="核对库存",
                  participants=self.planning["participants"], days="7"), 409)
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 901):
            self.post(0, where, self.publish, 400)
        self.post(0, self.group + "/plans/preview", dict(self.planning, participants=[str(uuid4())]), 404)
        self.model.assert_not_called()
        membership = self.seats[1]
        self.post(1, self.group + f"/members/{membership.pk}/remove", {})
        self.post(0, where, self.publish, 404)

    def test_access_and_no_legacy_submission(self):
        self.post(2, self.path + "/agent/execute", {"revision": "1"}, 404)
        self.assertEqual(self.clients[2].get(self.path).json(), {"error": "not_found"})
        self.post(0, self.path + "/contribute", dict(revision="1", state="ready", summary="fake", evidence="none"), 409)
        for i in (0, 1):
            self.act(i, "authorize", 404, source=str(self.notes[1-i].pk))
        self.approve(0)
        self.act(0, "execute", 409)
        self.model.assert_not_called()
        self.approve(1)
        self.act(0, "execute")
        self.model.assert_called_once_with("execute", dict(task="提取件数", criterion="给出整数", source="private-note-0"))
        self.assertEqual(self.own(0)["preview"], "private-preview")
        self.assertNotIn("private-preview", self.clients[1].get(self.path).content.decode())
        self.act(0, "execute", 409)
        self.assertEqual(self.model.call_count, 1)
        self.act(0, "share", state="blocked")
        self.assertEqual(self.clients[1].get(self.path).json()["outcome"], "blocked")
        self.post(0, f"/api/spaces/{self.spaces[0].pk}/resources/{self.notes[0].pk}/delete", {})
        self.assertEqual(self.own(0)["phase"], "pending")
        self.assertNotIn("private-preview", self.clients[1].get(self.path).content.decode())
        self.assertFalse(AgentStep.objects.filter(source=self.notes[0]).exists())
        self.assertNotIn("private-", json.dumps(list(AuditEvent.objects.values()), default=str))

    def test_peer_revocation_and_regrant_during_inference(self):
        self.approve(0)
        self.approve(1)
        def revoke(*args):
            self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
            self.approve(1)
            return "stale-output"
        self.model.side_effect = revoke
        self.act(0, "execute", 409)
        self.assertFalse(AgentStep.objects.filter(output="stale-output").exists())
        self.assertEqual(self.own(0)["phase"], "approved")

    def test_failure_expiration_and_recovery(self):
        self.approve(0)
        self.approve(1)
        self.model.side_effect = local_model.ModelError()
        self.act(0, "execute", 503)
        self.assertEqual(self.own(0)["phase"], "approved")
        self.model.side_effect = None
        self.act(0, "execute")
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.post(0, self.path + "/agent/share", {"revision": "5", "state": "ready"}, 409)
        report = self.clients[0].get(self.path).json()
        self.assertEqual((report["state"], report["participants"]), ("expired", []))

    def test_close_during_inference(self):
        self.approve(0)
        self.approve(1)
        def close(*args):
            self.post(0, self.path + "/close", {})
            return "late-output"
        self.model.side_effect = close
        self.act(1, "execute", 409)
        self.assertFalse(AgentStep.objects.exclude(output="").exists())
        self.assertFalse(AgentStep.objects.exclude(grant=None).exists())

    def test_team_dispatch_needs_live_grants_and_binds_sources(self):
        dispatch = self.path + "/agent/dispatch"
        def version():
            return {"reportVersion": self.clients[0].get(self.path).json()["reportVersion"]}
        stale = version()
        self.approve(0)
        self.post(0, dispatch, version(), 409)
        self.approve(1)
        self.post(1, dispatch, stale, 409)
        self.post(2, dispatch, version(), 404)
        self.model.assert_not_called()
        self.model.side_effect = lambda mode, payload: payload["source"] + "-result"
        self.post(1, dispatch, version())
        self.assertEqual(self.model.call_count, 2)
        for i in (0, 1):
            self.assertEqual(self.own(i)["preview"], self.notes[i].text + "-result")
            self.assertNotIn(self.notes[1-i].text, self.clients[i].get(self.path).content.decode())
        self.post(1, dispatch, version())
        self.assertEqual(self.model.call_count, 2)

    def test_review_requires_separate_consent_and_stays_private(self):
        self.act(0, "authorize", source=str(self.notes[0].pk), review="yes")
        self.approve(1)
        assessment = {"verdict": "supported", "quote": self.notes[0].text, "reason": "核对原文"}
        self.model.side_effect = ["我的草稿", assessment, "对方草稿"]
        self.act(0, "execute")
        self.act(1, "execute")
        self.assertEqual([call.args[0] for call in self.model.call_args_list], ["execute", "review", "execute"])
        self.assertEqual(self.own(0)["assessment"], assessment)
        self.assertNotIn("assessment", self.own(1))
        for phase in ("done", "shared"):
            if phase == "shared":
                self.act(0, "share", state="ready")
            report = self.clients[1].get(self.path).json()
            self.assertNotIn("核对原文", str(report))
            self.assertNotIn(self.notes[0].text, str(report))
        self.post(0, self.path + "/withdraw", {"revision": self.own(0)["revision"]})
        self.assertFalse(AgentStep.objects.exclude(assessment=None).exists())

    def test_withdraw_while_model_reviews_discards_all_output(self):
        self.act(0, "authorize", source=str(self.notes[0].pk), review="yes")
        self.approve(1)
        def inference(mode, payload):
            if mode == "execute":
                return "private-draft"
            self.post(0, self.path + "/withdraw", {"revision": self.own(0)["revision"]})
            return {"quote": "stale", "verdict": "supported", "reason": "stale"}
        self.model.side_effect = inference
        self.act(0, "execute", 409)
        self.assertEqual(self.own(0)["phase"], "pending")
        self.assertFalse(AgentStep.objects.exclude(assessment=None).exists())
        self.assertFalse(AgentStep.objects.exclude(output="").exists())


    def test_invalid_evidence_reference_downgrades_model_verdict(self):
        passages = {"1": "库存 28 件"}
        result = {"passage": "2", "verdict": "supported", "reason": "足够"}
        self.assertEqual(local_model.checked_review(result, passages, "库存 28")["verdict"], "needs_review")
        self.assertEqual(local_model.checked_review(result, passages, "库存 28")["quote"], "")
        self.assertEqual(local_model.checked_review(dict(result, passage="1"), passages, "库存 28")["quote"], "库存 28 件")
        with self.assertRaises(local_model.ModelError):
            local_model.checked_review(dict(result, tool="unexpected"), passages, "库存 28")

    def test_unsupported_numeric_claim_requires_human_review(self):
        result = {"passage": "1", "verdict": "supported", "reason": "模型认为数量相同"}
        checked = local_model.checked_review(result, {"1": "号码布 28 件"}, "号码布 99 件")
        self.assertEqual(checked["verdict"], "needs_review")
        self.assertIn("数值", checked["reason"])

    def test_background_is_explicit_and_preserves_mixed_grants(self):
        self.act(0, "authorize", 400, source=str(self.notes[0].pk), schedule="unknown")
        self.act(0, "authorize", source=str(self.notes[0].pk), schedule="background")
        self.assertFalse(advance_due())
        self.approve(1)
        self.assertTrue(advance_due())
        self.assertFalse(advance_due())
        self.assertEqual(self.own(0)["phase"], "done")
        self.assertEqual(self.own(1)["phase"], "approved")
        self.assertNotIn("background", self.own(1))
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(AuditEvent.objects.filter(action="plan.start", method="SYSTEM", actor=None,
                                                  member_ref=self.seats[0].pk).count(), 1)
        self.act(1, "execute")
        self.assertEqual(self.own(1)["phase"], "done")

    def test_withdrawn_or_deleted_source_never_runs_queued_task(self):
        for i in (0, 1):
            self.act(i, "authorize", source=str(self.notes[i].pk), schedule="background")
        self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
        self.assertTrue(advance_due())
        self.assertFalse(advance_due())
        self.assertEqual(self.own(0)["attempts"], 0)
        self.act(1, "authorize", source=str(self.notes[1].pk), schedule="background")
        self.post(0, f"/api/spaces/{self.spaces[0].pk}/resources/{self.notes[0].pk}/delete", {})
        self.assertTrue(advance_due())
        self.assertFalse(advance_due())
        self.model.assert_not_called()
        self.assertFalse(AgentStep.objects.exclude(wake_at=None).exists())

    def test_background_budget_and_owner_resume(self):
        self.act(0, "authorize", source=str(self.notes[0].pk), schedule="background")
        self.approve(1)
        managed = AgentStep.objects.filter(seat__member=self.seats[0])
        self.model.side_effect = local_model.ModelError()
        for i in range(3):
            managed.update(wake_at=timezone.now() - timedelta(seconds=1))
            self.assertTrue(advance_due())
            self.assertFalse(advance_due())
            self.assertEqual(self.own(0)["attempts"], i + 1)
        self.assertEqual(self.own(0)["phase"], "paused")
        self.assertIsNone(managed.get().wake_at)
        self.act(1, "resume", 409)
        self.post(2, self.path + "/agent/resume", {"revision": self.own(0)["revision"]}, 404)
        self.post(0, self.path + "/agent/resume", {"revision": "1"}, 409)
        self.act(0, "resume")
        self.model.side_effect = None
        self.assertTrue(advance_due())
        self.assertEqual((self.own(0)["phase"], self.own(0)["attempts"]), ("done", 1))

    def test_superseded_worker_cannot_overwrite_recovered_result(self):
        self.act(0, "authorize", source=str(self.notes[0].pk), schedule="background")
        self.approve(1)
        step = AgentStep.objects.filter(seat__member=self.seats[0])
        def expired_attempt(*args):
            step.update(wake_at=timezone.now() - timedelta(seconds=1))
            self.assertTrue(advance_due())  # lease recovery
            step.update(wake_at=timezone.now() - timedelta(seconds=1))
            self.model.side_effect = None
            self.model.return_value = "current draft"
            self.assertTrue(advance_due())
            return "late obsolete draft"
        self.model.side_effect = expired_attempt
        self.assertTrue(advance_due())
        self.assertEqual(AuditEvent.objects.filter(action="plan.discard", method="SYSTEM", status=409).count(), 1)
        self.assertEqual(self.own(0)["preview"], "current draft")
        self.assertEqual(self.own(0)["attempts"], 2)
        self.assertEqual(AuditEvent.objects.filter(action="plan.finish", status=200).count(), 1)
        self.assertFalse(advance_due())

    def test_background_rechecks_expiration_and_frozen_model(self):
        self.approve(0)
        self.act(1, "authorize", source=str(self.notes[1].pk), schedule="background")
        mission = Mission.objects.filter(pk=self.item)
        mission.update(model_digest="unexpected")
        self.assertTrue(advance_due())
        self.model.assert_not_called()
        mission.update(model_digest=local_model.DIGEST, expires_at=timezone.now() - timedelta(seconds=1))
        AgentStep.objects.filter(background=True).update(wake_at=timezone.now())
        self.assertTrue(advance_due())
        self.model.assert_not_called()

    def test_inbox_tracks_actions_without_exposing_private_drafts(self):
        inbox = f"/api/spaces/{self.spaces[0].pk}/mission-inbox"
        def items():
            return self.clients[0].get(inbox).json()["items"]
        self.assertEqual(items()[0]["action"], "authorize")
        self.act(0, "authorize", source=str(self.notes[0].pk), schedule="background")
        self.assertEqual(items(), [])
        self.approve(1)
        self.assertTrue(advance_due())
        self.assertEqual(items()[0]["action"], "review-draft")
        self.assertNotIn("private-preview", str(items()))
        self.assertEqual(self.clients[1].get(inbox).status_code, 404)

    def shared_report(self):
        for i in (0, 1):
            self.approve(i)
        for i in (0, 1):
            self.act(i, "execute")
            self.act(i, "share", state="ready")
        self.model.reset_mock()
        return self.clients[0].get(self.path).json()

    def correction_payload(self, version):
        return {"member": str(self.seats[1].pk), "reason": "请补上号码布的单位", "reportVersion": version}

    def test_correction_invalidates_stale_review_and_keeps_other_seat_and_grants(self):
        initial = self.shared_report()
        original = self.own(0)
        initial_grants = list(AgentStep.objects.order_by("pk").values_list("grant", flat=True))
        payload = self.correction_payload(initial["reportVersion"])
        revise = self.path + "/agent/request-changes"
        self.post(0, revise, payload)
        self.post(0, revise, payload, 409)
        self.post(0, self.path + "/accept-report", {"reportVersion": initial["reportVersion"]}, 409)
        self.assertEqual(self.own(0), original)
        self.assertEqual((self.own(1)["changeRequest"], self.own(1)["phase"]), (payload["reason"], "changes"))
        self.assertNotIn("summary", self.own(1))
        inbox = self.clients[1].get(f"/api/spaces/{self.spaces[1].pk}/mission-inbox").json()
        self.assertEqual(inbox["items"][0]["action"], "revise")
        self.assertNotIn(payload["reason"], str(inbox))
        self.act(1, "execute", 409)
        self.act(1, "share", 409, state="ready")
        self.act(1, "share", 409, state="ready", summary="private-preview")
        self.act(1, "share", 400, state="ready", summary="  ")
        self.act(1, "share", 400, state="ready", summary="a" * 321)
        self.act(1, "share", state="ready", summary="我已核对号码布 28 件")
        current = self.clients[0].get(self.path).json()
        self.assertNotEqual(initial["reportVersion"], current["reportVersion"])
        self.assertTrue(self.own(1)["editedByMember"])
        self.assertNotIn("changeRequest", self.own(1))
        self.post(0, self.path + "/accept-report", {"reportVersion": initial["reportVersion"]}, 409)
        receipt = self.post(0, self.path + "/accept-report", {"reportVersion": current["reportVersion"]})
        self.assertEqual(self.clients[1].get(self.path).json()["receipt"], receipt)
        self.post(0, revise, dict(payload, reportVersion=current["reportVersion"]), 409)
        self.assertEqual(list(AgentStep.objects.order_by("pk").values_list("grant", flat=True)), initial_grants)
        event = AuditEvent.objects.get(action="plan.request-changes", status=200)
        self.assertEqual((event.actor_id, event.member_ref, event.report_version),
                         (self.spaces[0].owner_id, self.seats[1].pk, initial["reportVersion"]))
        self.model.assert_not_called()

    def test_only_organizer_can_return_a_current_shared_named_seat(self):
        version = self.shared_report()["reportVersion"]
        payload = self.correction_payload(version)
        revise = self.path + "/agent/request-changes"
        self.post(1, revise, payload, 403)
        self.assertEqual(self.post(2, revise, payload, 404), {"error": "not_found"})
        self.assertEqual(self.post(0, revise, dict(payload, member=str(self.seats[2].pk)), 404),
                         self.post(0, revise, dict(payload, member=str(uuid4())), 404))
        self.post(0, revise, dict(payload, reason="  "), 400)
        self.post(0, revise, dict(payload, reportVersion="old"), 409)
        self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
        self.post(0, revise, payload, 409)
        self.assertFalse(AgentStep.objects.exclude(change_request="").exists())

    def test_other_participant_cannot_read_feedback_source_or_previous_member_edit(self):
        self.model.return_value = [{"task": "核对", "criterion": "标注数量"}] * 3
        draft = self.post(0, self.group + "/plans/preview", dict(self.planning,
                          participants=[str(s.pk) for s in self.seats[1:]]))
        self.item = self.post(0, self.group + "/plans/publish", dict(self.publish, ticket=draft["ticket"],
                              requestId=str(uuid4())), 201)["id"]
        self.path = self.group + "/missions/" + self.item
        for i in range(3):
            self.approve(i)
        self.model.return_value = "未分享的模型原稿"
        self.act(1, "execute")
        self.act(1, "share", state="blocked", summary="待核实的个人结论")
        version = self.clients[0].get(self.path).json()["reportVersion"]
        self.post(0, self.path + "/agent/request-changes", self.correction_payload(version))
        for i in (0, 2):
            report = self.clients[i].get(self.path).json()
            target = next(p for p in report["participants"] if p["username"] == self.spaces[1].owner.username)
            for key in ("previousSummary", "summary", "preview", "sourceId", "assessment"):
                self.assertNotIn(key, target)
            self.assertEqual("changeRequest" in target, i == 0)
        self.assertEqual(self.own(1)["previousSummary"], "待核实的个人结论")
        self.assertEqual(self.own(1)["preview"], "未分享的模型原稿")
        self.assertEqual(self.own(1)["sourceId"], str(self.notes[1].pk))
        self.post(1, f"/api/spaces/{self.spaces[1].pk}/resources/{self.notes[1].pk}/delete", {})
        step = AgentStep.objects.get(seat__mission_id=self.item, seat__member=self.seats[1])
        self.assertEqual((step.phase, step.change_request, step.member_summary, step.output), ("pending", "", "", ""))
        self.act(1, "share", 409, state="ready", summary="迟到结果")

    def new_joint(self):
        config = dict(self.publish, acceptance="unanimous", requestId=str(uuid4()))
        self.item = self.post(0, self.group + "/plans/publish", config, 201)["id"]
        self.path = self.group + "/missions/" + self.item
        return config

    def joint_proposal(self, text="补充饮用水 4 瓶。"):
        self.new_joint()
        basis = self.shared_report()["reportVersion"]
        proposal = {"round": "0", "reportVersion": basis, "text": text}
        token = self.post(0, self.path + "/decision/propose", proposal)["version"]
        return proposal, token

    def test_joint_terms_are_fixed_and_do_not_convert_existing_reports(self):
        self.assertNotIn("decision", self.clients[0].get(self.path).json())
        self.post(0, self.group + "/plans/publish", dict(self.publish, acceptance="unanimous"), 409)
        self.post(0, self.path + "/decision/vote", {"version": "x", "choice": "agree"}, 404)
        config = self.new_joint()
        self.post(0, self.group + "/plans/publish", config)
        self.post(0, self.group + "/plans/publish", {k: v for k, v in config.items() if k != "acceptance"}, 409)
        self.assertEqual(JointDecision.objects.count(), 1)
        self.post(0, self.path + "/decision/propose", {"round": "0", "reportVersion": "x", "text": "提前会签"}, 409)

    def signed_task(self, candidate="any"):
        _, token = self.joint_proposal()
        self.task_url = self.path + "/decision/task/"
        for i in (0, 1):
            self.post(i, self.path + "/decision/vote", {"version": token, "choice": "agree"})
        self.version = token
        return self.post(0, self.task_url + "convert", {"version": token, "candidate": candidate}, 201)

    def task_change(self, i, op, record, status=200, **data):
        return self.post(i, self.task_url + op, {"version": self.version, "revision": record["revision"], **data}, status)

    def parallel_draft(self):
        proposal, self.version = self.joint_proposal("核对库存。核对配送。")
        self.parallel = self.path + "/decision/parallel/"
        args = {"version": self.version, "count": "2"}
        self.post(0, self.parallel + "preview", args, 409)
        for i in (0, 1):
            self.post(i, self.path + "/decision/vote", {"version": self.version, "choice": "agree"})
        self.model.return_value = [{"task": "核对库存", "criterion": "提交库存条数"}, {"task": "核对配送", "criterion": "提交配送条数"}]
        self.model.side_effect = lambda mode, args: self.model.return_value if mode == "split" else {
            k: "missing" for k in args["requirements"]}
        draft = self.post(0, self.parallel + "preview", args)
        self.model.assert_any_call("split", {"proposal": proposal["text"], "members": 2})
        self.assertTrue(draft["complete"])
        return {"version": self.version, "ticket": draft["ticket"]}

    def test_only_organizer_can_recheck_and_publish_exact_covered_steps(self):
        parent = self.parallel_draft()
        url = self.parallel + "recheck"
        values = dict(parent, tasks=["核对库存", "清点货架"], criteria=["提交库存条数", "提交货架条数"])
        self.post(1, url, values, 403)
        self.assertEqual(self.post(2, url, values, 404), {"error": "not_found"})
        self.post(0, url, dict(values, ticket=parent["ticket"] + "x"), 400)
        missed = self.post(0, url, values)
        self.assertEqual([c["source"] for c in missed["checks"] if not c["target"]], ["核对配送"])
        regenerated = self.post(0, self.parallel + "preview", dict(parent, ticket=missed["ticket"], count="2"))
        self.model.assert_any_call("split", {"proposal": "核对库存。核对配送。", "members": 2, "上次漏项": ["核对配送"]})
        self.assertTrue(regenerated["complete"])
        denied = dict(parent, ticket=missed["ticket"])
        self.post(0, self.parallel + "publish", dict(denied, complete=True), 400)
        self.post(0, self.parallel + "publish", denied, 409)
        self.assertNotIn("parallel", self.clients[0].get(self.path).json()["decision"])
        self.post(0, url, dict(values, tasks=["核对库存", "核对库存"]), 400)
        fixed = self.post(0, url, dict(values, ticket=missed["ticket"], tasks=["核对库存", "核对配送条数"]))
        self.assertTrue(fixed["complete"] and fixed["edited"])
        self.post(0, self.parallel + "publish", denied, 409)
        self.post(0, self.parallel + "publish", dict(parent, ticket=fixed["ticket"]), 201)
        self.post(0, self.parallel + "publish", parent, 409)
        self.post(0, url, values, 409)
        result = self.clients[0].get(self.path).json()["decision"]["parallel"]
        self.assertEqual([s["title"] for s in result["items"]], ["核对库存", "核对配送条数"])
        self.assertIn("发起人补正", result["model"])

    def test_withdrawal_during_coverage_prevents_new_ticket(self):
        parent = self.parallel_draft()
        def withdraw(mode, args):
            self.assertEqual(mode, "coverage")
            self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
            return {k: "missing" for k in args["requirements"]}
        self.model.side_effect = withdraw
        self.post(0, self.parallel + "recheck", dict(parent, tasks=["核对库存", "核对配送"], criteria=["查验", "查验"]), 409)
        self.post(0, self.parallel + "publish", parent, 409)

    def test_parallel_draft_bound_to_live_consent_and_mode(self):
        publish = self.parallel_draft()
        preview = {"version": self.version, "count": "2"}
        self.post(0, self.parallel + "preview", dict(preview, count="3"), 400)
        self.post(1, self.parallel + "preview", preview, 403)
        self.post(2, self.parallel + "publish", publish, 404)
        self.post(1, self.parallel + "publish", publish, 403)
        self.post(0, self.parallel + "publish", dict(publish, ticket=publish["ticket"] + "modified"), 400)
        self.post(0, self.parallel + "publish", dict(publish, version="old"), 409)
        self.post(0, self.path + "/decision/task/convert", {"version": self.version, "candidate": "any"}, 201)
        self.post(0, self.parallel + "publish", publish, 409)
        self.post(0, self.parallel + "preview", preview, 409)
        self.assertNotIn("parallel", self.clients[0].get(self.path).json()["decision"])

    def test_parallel_rechecks_scope_after_inference_and_before_publication(self):
        publish = self.parallel_draft()
        steps = self.model.return_value
        def revoke(mode, args):
            self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
            return steps
        self.model.side_effect = revoke
        self.post(0, self.parallel + "preview", {"version": self.version, "count": "2"}, 409)
        self.post(0, self.parallel + "publish", publish, 409)

    def test_parallel_claims_and_review_are_bound_to_member_task_and_snapshot(self):
        publish = self.parallel_draft()
        def batch(i=0):
            return self.clients[i].get(self.path).json()["decision"]["parallel"]
        self.post(0, self.parallel + "publish", publish, 201)
        a, b = batch()["items"]
        self.post(0, self.parallel + "publish", publish)
        self.assertEqual(batch()["items"], [a, b])
        self.post(0, self.path + "/decision/task/convert", {"version": self.version, "candidate": "any"}, 409)
        args = {"version": self.version, "revision": "1"}
        self.post(0, self.path + "/decision/task/claim", args, 404)
        def change(i, item, op, rev, status=200, **extra):
            return self.post(i, self.parallel + item["id"] + "/" + op, dict(args, revision=rev, **extra), status)
        for i in (0, 1):
            self.post(i, self.parallel + str(uuid4()) + "/claim", args, 404)
        self.assertEqual(change(2, a, "claim", "1", 404), {"error": "not_found"})
        claim = change(1, a, "claim", "1")
        change(1, b, "claim", "1", 409)
        change(0, a, "start", claim["revision"], 403)
        released = change(1, a, "release", claim["revision"])
        change(0, a, "claim", "1", 409)
        ca = change(0, a, "claim", released["revision"])
        cb = change(1, b, "claim", "1")
        ra = change(0, a, "start", ca["revision"])
        rb = change(1, b, "start", cb["revision"])
        for i, other in [(0, b), (1, a)]:
            response = self.clients[i].get(self.parallel + other["id"] + "/evidence")
            self.assertEqual((response.status_code, response.json()), (404, {"error": "not_found"}))
        change(0, a, "submit", ra["revision"], result="库存 4 条", evidence="none")
        review = {"version": self.version, "snapshot": batch()["snapshot"], "summary": "已核对两项。"}
        self.post(0, self.parallel + "review", review, 409)
        change(1, b, "submit", rb["revision"], result="配送 2 条", evidence="none")
        self.post(0, self.parallel + "review", review, 409)
        review["snapshot"] = batch()["snapshot"]
        self.post(1, self.parallel + "review", review, 403)
        self.post(0, self.parallel + "review", dict(review, summary="   "), 400)
        receipt = self.post(0, self.parallel + "review", review)
        self.assertEqual(self.post(0, self.parallel + "review", review), receipt)
        self.post(0, self.parallel + "review", dict(review, summary="覆盖已签收结论"), 409)
        self.assertEqual(batch(1)["review"]["version"], receipt["version"])
        event = AuditEvent.objects.filter(action="split.review", status=200).last()
        self.assertEqual((event.member_ref, event.report_version), (self.seats[0].pk, receipt["version"]))
        self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
        self.assertNotIn("parallel", self.clients[0].get(self.path).json()["decision"])
        self.post(0, self.parallel + "review", review, 409)
        self.assertFalse(JointDecision.objects.filter(pk=self.item).exclude(summary="").exists())

    def test_task_requires_current_quorum_and_original_audience(self):
        _, token = self.joint_proposal()
        path = self.path + "/decision/task/"
        create = {"version": token, "candidate": "any"}
        self.post(0, self.path + "/decision/vote", {"version": token, "choice": "agree"})
        self.post(0, path + "convert", create, 409)
        self.post(1, self.path + "/decision/vote", {"version": token, "choice": "agree"})
        self.post(1, path + "convert", create, 403)
        self.post(0, path + "convert", dict(create, candidate=str(self.seats[2].pk)), 404)
        self.post(0, path + "convert", dict(create, version="stale"), 409)
        first = self.post(0, path + "convert", create, 201)
        self.assertEqual(first, self.post(0, path + "convert", create))
        for operation in ("convert", "claim", "start", "release", "submit", "accept"):
            self.assertEqual(self.post(2, path + operation, {}, 404), {"error": "not_found"})
        self.assertEqual(self.clients[2].get(path + "evidence").json(), {"error": "not_found"})
        self.assertEqual(self.post(0, path.replace(str(self.team.pk), str(uuid4())) + "convert", create, 404), {"error": "not_found"})
        self.post(0, path + "convert", dict(create, candidate=str(self.seats[1].pk)), 409)

    def test_nominated_member_releases_and_reclaims_with_fresh_revision(self):
        t = self.signed_task(str(self.seats[1].pk))
        self.task_change(0, "claim", t, 403)
        claimed = self.task_change(1, "claim", t)
        self.task_change(0, "start", claimed, 403)
        self.task_change(0, "release", claimed, 403)
        running = self.task_change(1, "start", claimed)
        reopened = self.task_change(1, "release", running)
        self.task_change(1, "claim", t, 409)
        claimed = self.task_change(1, "claim", reopened)
        self.task_change(1, "submit", claimed, 409, result="提前提交", evidence="none")
        running = self.task_change(1, "start", claimed)
        for text in (" ", "测" * 801):
            self.task_change(1, "submit", running, 400, result=text, evidence="none")
        self.task_change(0, "submit", running, 403, result="代提交", evidence="none")
        submitted = self.task_change(1, "submit", running, result="完成核对", evidence="none")
        self.task_change(1, "submit", running, 409, result="重复提交", evidence="none")
        self.task_change(1, "accept", submitted, 403)
        done = self.task_change(0, "accept", submitted)
        log = AuditEvent.objects.get(action="decision.task.accept", status=200)
        self.assertEqual((str(log.item_ref), str(log.member_ref), log.report_version, str(log.activity_revision)),
                         (t["id"], str(self.seats[0].pk), self.version, done["revision"]))
        self.post(1, self.path + "/withdraw", {"revision": self.own(1)["revision"]})
        self.assertNotIn("task", self.clients[0].get(self.path).json()["decision"])
        self.task_change(0, "accept", submitted, 409)

    def test_task_evidence_is_private_fresh_and_revocable_after_acceptance(self):
        from .test_execution import admin, MANIFEST, MODULE
        from .models import ComponentVersion
        t = self.signed_task()
        admin("register", MANIFEST, MODULE)
        component = ComponentVersion.objects.get()
        for s in self.spaces[:2]:
            admin("allow", component.pk, s.owner.username)
        notes = [Resource.objects.create(space=s, text="私有输入\n两行") for s in self.spaces[:2]]
        def invoke(i):
            return self.post(i, f"/api/spaces/{self.spaces[i].pk}/components/{component.pk}/runs",
                             {"resource": str(notes[i].pk), "requestId": str(uuid4())}, 201)["id"]
        old = invoke(1)
        claimed = self.task_change(1, "claim", t)
        live = self.task_change(1, "start", claimed)
        foreign, mine = invoke(0), invoke(1)
        endpoint = self.task_url + "evidence"
        self.assertEqual(self.clients[0].get(endpoint).status_code, 404)
        self.assertEqual([r["id"] for r in self.clients[1].get(endpoint).json()["runs"]], [mine])
        for wrong in (old, foreign, str(uuid4())):
            self.task_change(1, "submit", live, 404, result="合成执行结果", evidence=wrong)
        submitted = self.task_change(1, "submit", live, result="合成执行结果", evidence=mine)
        self.task_change(0, "accept", submitted)
        view = self.clients[0].get(self.path).json()["decision"]["task"]
        self.assertEqual(view["evidence"]["metrics"], {"value": 2})
        for private in ("私有输入", mine, str(notes[1].pk)):
            self.assertNotIn(private, str(view))
        self.post(1, f"/api/spaces/{self.spaces[1].pk}/resources/{notes[1].pk}/delete", {})
        report = self.clients[0].get(self.path).json()
        self.assertEqual(report["receipt"]["version"], self.version)
        self.assertEqual(report["decision"]["task"]["state"], "running")
        for key in ("result", "evidence", "acceptedAt", "submittedAt"):
            self.assertNotIn(key, report["decision"]["task"])
        self.task_change(0, "accept", submitted, 409)

    def test_task_expiry_and_departure_close_every_read_and_write(self):
        t = self.signed_task()
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.task_change(1, "claim", t, 409)
        self.assertNotIn("decision", self.clients[0].get(self.path).json())
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() + timedelta(days=1))
        self.post(1, self.group + f"/members/{self.seats[1].pk}/remove", {})
        self.task_change(1, "claim", t, 404)
        self.task_change(0, "claim", t, 409)
        self.assertNotIn("task", self.clients[0].get(self.path).json()["decision"])
        self.post(0, self.path + "/close", {})
        self.assertNotIn("decision", self.clients[0].get(self.path).json())

    def test_joint_quorum_retry_receipt_and_subject_isolation(self):
        p, token = self.joint_proposal()
        submit, vote = self.path + "/decision/propose", self.path + "/decision/vote"
        agree = {"version": token, "choice": "agree"}
        self.assertEqual(self.post(0, submit, p)["version"], token)
        self.post(1, submit, p, 403)
        for url, body in ((submit, p), (vote, agree)):
            self.assertEqual(self.post(2, url, body, 404), {"error": "not_found"})
        self.post(0, vote, dict(agree, member=str(self.seats[1].pk)), 400)
        self.post(0, self.path + "/accept-report", {"reportVersion": p["reportVersion"]}, 409)
        self.post(0, vote, agree)
        self.post(0, vote, agree)
        self.assertIsNone(self.clients[0].get(self.path).json()["receipt"])
        inbox = self.clients[1].get(f"/api/spaces/{self.spaces[1].pk}/mission-inbox").json()["items"]
        self.assertEqual(next(v["action"] for v in inbox if v["mission"] == self.item), "vote")
        self.assertNotIn(p["text"], str(inbox))
        self.post(1, vote, agree)
        receipt = self.clients[0].get(self.path).json()["receipt"]
        self.post(1, vote, agree)
        self.assertEqual(self.clients[1].get(self.path).json()["receipt"], receipt)
        self.assertEqual((token, p["reportVersion"]), (receipt["version"], receipt["reportVersion"]))
        self.assertCountEqual(receipt["reviewers"], [s.owner.username for s in self.spaces[:2]])
        self.post(1, vote, dict(agree, choice="revise", reason="晚到"), 409)
        event = AuditEvent.objects.filter(action="decision.agree", actor=self.spaces[1].owner, status=200).last()
        self.assertEqual((str(event.member_ref), event.report_version, event.activity_revision),
                         (str(self.seats[1].pk), token, 1))

    def test_joint_objection_fences_old_votes_and_requires_new_text(self):
        p, old = self.joint_proposal()
        submit, vote = self.path + "/decision/propose", self.path + "/decision/vote"
        self.post(0, vote, {"version": old, "choice": "agree"})
        objection = {"version": old, "choice": "revise", "reason": "指定负责人"}
        self.post(0, vote, objection)
        self.post(0, vote, objection)
        view = self.clients[1].get(self.path).json()["decision"]
        self.assertEqual(view["state"], "changes")
        self.assertFalse(any(b["choice"] == "agree" for b in view["votes"]))
        self.post(1, vote, {"version": old, "choice": "agree"}, 409)
        self.post(0, submit, dict(p, round="1"), 409)
        new = self.post(0, submit, dict(p, round="1", text="由 Alice 补齐 4 瓶。"))["version"]
        self.assertNotEqual(old, new)
        self.post(1, vote, {"version": old, "choice": "agree"}, 409)
        self.post(1, vote, {"version": new, "choice": "agree"})
        self.assertIsNone(self.clients[0].get(self.path).json()["receipt"])
        self.assertNotIn("指定负责人", str(self.clients[0].get(self.path).json()))

    def test_joint_correction_then_source_deletion_purges_derivatives(self):
        p, old = self.joint_proposal()
        vote = self.path + "/decision/vote"
        self.post(1, vote, {"version": old, "choice": "agree"})
        self.post(0, self.path + "/agent/request-changes", self.correction_payload(p["reportVersion"]))
        self.assertNotIn("proposal", self.clients[1].get(self.path).json()["decision"])
        self.assertEqual(JointDecision.objects.get(pk=self.item).ballots, {})
        self.act(1, "share", state="ready", summary="28 件，已核实")
        info = self.clients[0].get(self.path).json()
        self.assertEqual(info["decision"]["state"], "draft")
        new = self.post(0, self.path + "/decision/propose", dict(p, reportVersion=info["reportVersion"], round="1"))["version"]
        self.post(1, vote, {"version": old, "choice": "agree"}, 409)
        for i in (0, 1):
            self.post(i, vote, {"version": new, "choice": "agree"})
        self.post(1, f"/api/spaces/{self.spaces[1].pk}/resources/{self.notes[1].pk}/delete", {})
        row = JointDecision.objects.get(pk=self.item)
        self.assertEqual((row.proposal, row.basis, row.ballots, row.accepted_at), ("", "", {}, None))
        self.assertIsNone(self.clients[0].get(self.path).json()["receipt"])
        self.post(0, vote, {"version": new, "choice": "agree"}, 409)

    def test_joint_inactive_member_and_expired_or_closed_goal_cannot_vote(self):
        _, token = self.joint_proposal()
        vote = {"version": token, "choice": "agree"}
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.post(0, self.path + "/decision/vote", vote, 409)
        self.assertNotIn("decision", self.clients[1].get(self.path).json())
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() + timedelta(days=1))
        self.post(1, self.group + f"/members/{self.seats[1].pk}/remove", {})
        self.post(1, self.path + "/decision/vote", vote, 404)
        self.post(0, self.path + "/decision/vote", vote, 409)
        self.post(0, self.path + "/close", {})
        self.post(0, self.path + "/decision/vote", vote, 409)
