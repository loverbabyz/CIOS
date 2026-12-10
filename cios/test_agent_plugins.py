import json
import threading
from uuid import UUID, uuid4
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import agent_plugins, native_chat
from .models import AgentStep, AuditEvent, Membership, Mission, SharedWorkspace
from .tests import provision


@override_settings(CIOS_NATIVE_CHAT=True, ENTERPRISE=True, ALLOWED_HOSTS=["testserver"])
class AgentPluginTests(TestCase):
    def setUp(self):
        self.clients = []
        self.groups = []
        for pair in (("a", "b"), ("c", "d")):
            users = [provision("synthetic-plugin-" + s).owner for s in pair]
            group = SharedWorkspace.objects.create(owner=users[0], name="合成交接")
            self.groups.append("/api/groups/" + str(group.pk))
            for user in users:
                Membership.objects.create(workspace=group, user=user, accepted_at=timezone.now())
                client = Client(enforce_csrf_checks=True)
                client.force_login(user)
                client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
                self.clients.append(client)
        self.doc = json.loads(agent_plugins.EXAMPLE.read_text())

    def call(self, actor, data=None, *, group=0, route="/agent-plugins"):
        url = self.groups[group] + route
        return self.clients[actor].get(url) if data is None else self.clients[actor].post(url, data, content_type="application/json")

    def install(self, **changes):
        return self.call(0, {"manifest": json.dumps({**self.doc, **changes}, ensure_ascii=False)})

    def toggle(self, enabled="yes", **changes):
        return self.call(0, {"id": self.doc["id"], "version": self.doc["version"], "enabled": enabled, **changes})

    def dispatch(self, goal="请做交接核验", key=None):
        return self.call(0, {"goal": goal, "requestId": str(key or uuid4())}, route="/capabilities/dispatch").json()

    def test_owner_and_workspace_boundaries(self):
        for outsider, other in ((0, 1), (2, 0)):
            for data in (None, {"manifest": json.dumps(self.doc)}):
                r = self.call(outsider, data, group=other)
                self.assertEqual((r.status_code, r.json()), (404, {"error": "not_found"}))
                self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).status, 404)
        self.assertEqual(self.call(1, {"manifest": json.dumps(self.doc)}).status_code, 403)
        self.assertEqual(self.install().status_code, 201)
        self.assertEqual(self.install().status_code, 200)
        self.assertEqual(self.install(name="替换同一版本").status_code, 409)
        self.assertFalse(self.call(1).json()["canManage"])
        self.assertFalse(any(p["id"] == self.doc["id"] for p in self.call(2, group=1).json()["plugins"]))
        self.assertEqual(self.call(1, {"id": self.doc["id"], "version": "1.0.0", "enabled": "yes"}).status_code, 403)

    def test_plugin_versions_routing_and_existing_report(self):
        self.install()
        self.assertEqual(self.dispatch()["reason"], "disabled")
        self.toggle()
        key = uuid4()
        report = self.dispatch(key=key)
        self.assertEqual(self.dispatch(key=key)["id"], report["id"])
        self.assertEqual(Mission.objects.count(), 1)
        self.assertEqual(AgentStep.objects.filter(source=None, grant=None).count(), 2)
        self.assertEqual(self.install(version="1.1.0").status_code, 201)
        self.assertEqual(self.toggle(version="1.1.0").status_code, 200)
        self.assertNotEqual(self.dispatch()["id"], report["id"])
        self.assertEqual(self.toggle("no", version="1.1.0").status_code, 200)
        self.assertEqual(self.dispatch()["reason"], "disabled")
        self.assertEqual(self.dispatch(key=key)["id"], report["id"])
        self.assertEqual(self.call(1, route="/missions/"+report["id"]).json()["agentPlugin"]["version"], "1.0.0")

    def test_validation_match_conflicts_members_and_native_dispatch(self):
        for changes in ({"runtime":"python"}, {"command":"example"}, {"id":"release-check"}, {"triggers":[""]},
                        {"version":[]}, {"steps":[self.doc["steps"][0]]}):
            self.assertEqual(self.install(**changes).status_code, 400)
        self.install()
        self.toggle()
        self.install(id="second-agent", name="第二个合成 Agent")
        self.toggle(id="second-agent")
        self.assertEqual(set(self.dispatch()["matches"]), {self.doc["name"], "第二个合成 Agent"})
        selection = {"goal":"请做交接核验", "requestId":str(uuid4()), "agentId":"second-agent", "agentVersion":"1.0.0"}
        picked = self.call(0, selection, route="/capabilities/dispatch")
        self.assertEqual(picked.status_code, 201)
        self.assertEqual(Mission.objects.get(pk=picked.json()["id"]).agent_plugin.slug, "second-agent")
        self.assertEqual(self.call(0, {**selection, "agentId":self.doc["id"]}, route="/capabilities/dispatch").status_code, 409)
        self.toggle("no", id="second-agent")
        self.install(version="2.0.0", steps=self.doc["steps"]+[self.doc["steps"][0]])
        self.toggle(version="2.0.0")
        self.assertEqual(self.dispatch()["reason"], "plugin-members")
        self.toggle(version="1.0.0")
        with patch.object(native_chat, "send_to_host"):
            chat = UUID(self.call(0, {}, route="/desktop-chats").json()["chat"])
        response = native_chat.dispatch(chat, uuid4(), "请做交接核验", threading.Event())
        self.assertIn(self.doc["name"], response)
        self.assertIn("已分发至 2 位", response)
        self.assertEqual(Mission.objects.get(agent_plugin__slug=self.doc["id"]).seats.count(), 2)

    def test_stopped_builtin_is_recognized_without_model_fallback(self):
        self.assertEqual(self.toggle("no", id="digital-key-diagnosis", version="0.5.0").status_code, 200)
        with patch("cios.local_model.selected") as selected:
            self.assertEqual(self.dispatch("从数字钥匙日志找超时线索")["reason"], "disabled")
            self.assertEqual(self.call(0, {"goal":"从数字钥匙日志找超时线索", "requestId":str(uuid4())},
                                       route="/diagnoses/dispatch").json()["reason"], "disabled")
            selected.assert_not_called()
