"""Exercise the Django workflow against the Host's bounded, credential-free pipe contract."""
import json
from unittest.mock import patch
from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import host_model, local_model
from .models import AgentStep, AuditEvent, Membership, Mission, Resource, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"], CIOS_NATIVE_CHAT=True)
class HostModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-host-" + name) for name in ("alice", "bob")]
        cls.group = SharedWorkspace.objects.create(owner=cls.spaces[0].owner, name="合成协作空间")
        cls.members = [Membership.objects.create(workspace=cls.group, user=s.owner, accepted_at=timezone.now())
                       for s in cls.spaces]
        cls.notes = [Resource.objects.create(space=s, text="合成私人资料-" + str(i)) for i, s in enumerate(cls.spaces)]

    def setUp(self):
        self.enterContext(patch.object(host_model.attached, "is_set", return_value=True))
        self.clients = []
        for space in self.spaces:
            client = Client(enforce_csrf_checks=True)
            client.force_login(space.owner)
            client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
            self.clients.append(client)
        self.first = {"provider": "fixture", "model": "model-one", "routeDigest": "1" * 64}
        self.default = self.first.copy()
        self.available = True
        self.sent = []
        self.reply_override = None
        self.goal = {"goal": "核对合成清单", "participants": [str(self.members[1].pk)]}
        self.root = f"/api/groups/{self.group.pk}"
        self.enterContext(patch("cios.host_model.send", side_effect=self.host))

    def host(self, event):
        key = event["modelRequest"]
        if event["op"] == "status":
            host_model.deliver({"modelReply": key, "ok": True, "available": self.available, **self.default})
            return
        self.assertEqual(set(event), {"modelRequest", "op", "provider", "model", "routeDigest",
                                     "system", "prompt", "maxTokens"})
        if any(event[k] != v for k, v in self.first.items()) or not self.available:
            host_model.deliver({"modelReply": key, "ok": False, "error": "changed"})
            return
        self.sent.append(event)
        payload = json.loads(event["prompt"])
        if "members" in payload:
            result = {f"step{i}": {"task": f"清点第{i}份资料", "criterion": "列出数量"} for i in (1, 2)}
        elif "passages" in payload:
            result = {"passage": "1", "verdict": "supported", "reason": "原文可核对"}
        else:
            result = {"summary": "合成结果"}
        host_model.deliver({"modelReply": key, "ok": True, **self.first,
                            "text": self.reply_override if self.reply_override is not None else json.dumps(result)})

    def pref(self, i):
        return f"/api/spaces/{self.spaces[i].pk}/model-preference"

    def post(self, actor, url, data, status=200):
        response = self.clients[actor].post(url, data, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def enable(self):
        route = self.clients[0].get(self.pref(0)).json()["available"]
        self.post(0, self.pref(0), {"use": "dsh", "routeDigest": route["digest"]})

    def test_preferences_only_self_and_exact_consented_default(self):
        for actor, other in ((0, 1), (1, 0)):
            self.assertEqual(self.clients[actor].get(self.pref(other)).json(), {"error": "not_found"})
            self.post(actor, self.pref(other), {"use": "dsh", "routeDigest": self.first["routeDigest"]}, 404)
            self.assertIsNone(self.clients[actor].get(self.pref(actor)).json()["selected"])
        self.post(0, self.pref(0), {"use": "dsh", "routeDigest": "0" * 64}, 409)
        self.enable()
        self.default.update(model="model-two", routeDigest="2" * 64)
        self.post(0, self.root + "/plans/preview", self.goal, 409)
        self.assertFalse(self.sent)
        self.post(0, self.pref(0), {"use": "offline"})
        self.assertEqual(local_model.selected(self.spaces[0].owner_id), local_model.OFFLINE)
        with self.settings(CIOS_NATIVE_CHAT=False):
            self.assertEqual(self.clients[0].get(self.pref(0)).status_code, 404)

    def test_malformed_model_data_and_unavailable_default_fail_closed(self):
        self.enable()
        self.reply_override = '{"unexpected":true}'
        self.post(0, self.root + "/plans/preview", self.goal, 503)
        self.reply_override = "invalid json"
        self.post(0, self.root + "/plans/preview", self.goal, 503)
        self.available = False
        self.post(0, self.root + "/plans/preview", self.goal, 503)
        self.assertFalse(Mission.objects.exists())
        self.assertEqual(len(self.sent), 2)

    def test_existing_mission_uses_granted_provider_after_default_changes(self):
        self.enable()
        plan = self.post(0, self.root + "/plans/preview", self.goal)
        result = self.post(0, self.root + "/plans/publish", {"ticket": plan["ticket"], "requestId": str(uuid4()),
                                                             "days": "7"}, 201)
        path = self.root + "/missions/" + result["id"]
        report = self.clients[1].get(path).json()
        self.assertEqual((report["model"], report["providerConsent"]), ("DSH · fixture / model-one", "1" * 64))
        self.default.update(model="model-two", routeDigest="2" * 64)
        for actor in (0, 1):
            scope = {"revision": "1", "source": str(self.notes[actor].pk), "review": "yes"}
            self.post(actor, path + "/agent/authorize", scope, 403)
            self.post(actor, path + "/agent/authorize", {**scope, "providerConsent": "2" * 64}, 403)
            self.post(actor, path + "/agent/authorize", {**scope, "providerConsent": report["providerConsent"]})
        self.assertEqual(len(self.sent), 1)
        self.available = False
        self.post(1, path + "/agent/execute", {"revision": "2"}, 409)
        self.assertEqual(len(self.sent), 1)
        self.available = True
        mine = next(s for s in self.clients[1].get(path).json()["participants"] if s["mine"])
        self.post(1, path + "/agent/execute", {"revision": mine["revision"]})
        self.assertEqual(len(self.sent), 3)
        for event in self.sent[1:]:
            self.assertEqual(event["routeDigest"], self.first["routeDigest"])
            self.assertIn(self.notes[1].text, event["prompt"])
            self.assertNotIn(self.notes[0].text, event["prompt"])
        self.assertEqual(self.sent[1]["provider"], "fixture")
        mine = next(s for s in self.clients[1].get(path).json()["participants"] if s["mine"])
        self.post(1, path + "/withdraw", {"revision": mine["revision"]})
        self.assertFalse(AgentStep.objects.get(seat__member=self.members[1]).provider_consent)
        self.assertNotIn("合成私人资料", str(list(AuditEvent.objects.values())))

    def test_draft_revocation_regrant_and_idempotent_published_replay(self):
        self.enable()
        preview = self.root + "/plans/preview"
        publish = self.root + "/plans/publish"
        params = {"ticket": self.post(0, preview, self.goal)["ticket"], "requestId": str(uuid4()), "days": "7"}
        self.default.update(model="other", routeDigest="2" * 64)
        self.post(0, publish, params, 409)
        self.default = self.first.copy()
        self.post(0, self.pref(0), {"use": "offline"})
        self.post(0, publish, params, 409)
        self.enable()
        self.post(0, publish, params, 409)
        self.assertFalse(Mission.objects.exists())
        params["ticket"] = self.post(0, preview, self.goal)["ticket"]
        mission = self.post(0, publish, params, 201)
        self.post(0, self.pref(0), {"use": "offline"})
        self.assertEqual(self.post(0, publish, params)["id"], mission["id"])

    def test_web_without_parent_pipe_never_sends_payload(self):
        self.enable()
        with patch.object(host_model.attached, "is_set", return_value=False), patch("cios.host_model.send") as send:
            self.post(0, self.root + "/plans/preview", self.goal, 503)
            self.post(0, self.pref(0), {"use": "dsh", "routeDigest": self.first["routeDigest"]}, 404)
            send.assert_not_called()
            self.assertNotIn(b"data-model-bridge", self.clients[0].get("/workbench/").content)

    def test_revocation_while_resolving_provider_prevents_goal_from_being_sent(self):
        self.enable()
        def change_during_status(event):
            self.assertEqual(event["op"], "status")
            self.post(0, self.pref(0), {"use": "offline"})
            self.host(event)
        with patch("cios.host_model.send", side_effect=change_during_status):
            self.post(0, self.root + "/plans/preview", self.goal, 409)
        self.assertEqual(self.sent, [])

    def test_revoke_in_flight_cancels_call_without_creating_a_draft(self):
        self.enable()
        cancelled = []
        def host(event):
            if "modelCancel" in event:
                cancelled.append(event["modelCancel"])
            elif event["op"] == "status":
                self.host(event)
            else:
                self.post(0, self.pref(0), {"use": "offline"})
        with patch("cios.host_model.send", side_effect=host):
            result = self.post(0, self.root + "/plans/preview", self.goal, 409)
        self.assertEqual(result, {"error": "request_conflict"})
        self.assertEqual(len(cancelled), 1)
        self.assertFalse(Mission.objects.exists())

    def test_long_published_route_fits_database_and_invalid_text_is_rejected(self):
        self.first.update(provider="p" * 160, model="m" * 256)
        self.default = self.first.copy()
        self.enable()
        preview = self.root + "/plans/preview"
        draft = self.post(0, preview, self.goal)
        mission = self.post(0, self.root + "/plans/publish", {"ticket": draft["ticket"],
                            "requestId": str(uuid4()), "days": "7"}, 201)
        saved = Mission.objects.get(pk=mission["id"])
        self.assertEqual(saved.model_name, "DSH · " + self.first["provider"] + " / " + self.first["model"])
        self.assertLessEqual(len(saved.model_name), Mission._meta.get_field("model_name").max_length)
        self.reply_override = json.dumps({f"step{i}": {"task": chr(0xD800), "criterion": "合成"} for i in (1, 2)})
        self.post(0, preview, self.goal, 503)

    def test_web_runner_leaves_pinned_background_steps_for_desktop(self):
        from .agent_runner import advance_due
        self.enable()
        draft = self.post(0, self.root + "/plans/preview", self.goal)
        result = self.post(0, self.root + "/plans/publish", {"ticket": draft["ticket"],
                           "requestId": str(uuid4()), "days": "7"}, 201)
        path = self.root + "/missions/" + result["id"]
        for actor in (0, 1):
            self.post(actor, path + "/agent/authorize", {"revision": "1", "schedule": "background",
                      "source": str(self.notes[actor].pk), "providerConsent": self.first["routeDigest"]})
        with patch.object(host_model.attached, "is_set", return_value=False):
            self.assertFalse(advance_due())
        self.assertEqual(list(AgentStep.objects.values_list("phase", "attempts")), [("approved", 0), ("approved", 0)])
        self.assertTrue(advance_due())
        self.assertEqual(AgentStep.objects.filter(phase="done", attempts=1).count(), 1)
