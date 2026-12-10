import threading
from unittest.mock import patch
from uuid import UUID, uuid4

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import native_chat
from .models import AgentStep, AuditEvent, Membership, Mission, SharedWorkspace
from .tests import provision


@override_settings(CIOS_NATIVE_CHAT=True, ALLOWED_HOSTS=["testserver"])
class NativeChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.people = [provision("synthetic-chat-" + suffix).owner for suffix in "abcd"]
        cls.teams = []
        for first, second in (cls.people[:2], cls.people[2:]):
            team = SharedWorkspace.objects.create(owner=first, name="Synthetic")
            for member in (first, second):
                Membership.objects.create(workspace=team, user=member, accepted_at=timezone.now())
            cls.teams.append(team)

    def setUp(self):
        cache.clear()
        self.clients = []
        for user in self.people:
            client = Client(enforce_csrf_checks=True)
            client.force_login(user)
            client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
            self.clients.append(client)
        self.send = self.enterContext(patch.object(native_chat, "send_to_host"))
        self.infer = self.enterContext(patch("cios.local_model.infer", return_value=[
            {"task": "清点水杯", "criterion": "记录件数"}, {"task": "核对清单", "criterion": "记录差异"}]))

    def open(self, actor=0, team=0, body=None):
        return self.clients[actor].post(f"/api/groups/{self.teams[team].pk}/desktop-chats",
                                       {} if body is None else body, content_type="application/json")

    def submit(self, chat, key=None, goal="核对物资"):
        return native_chat.dispatch(chat, key or uuid4(), goal, threading.Event())

    def test_scope_and_audit(self):
        for actor, team in ((0, 1), (2, 0)):
            response = self.open(actor, team)
            self.assertEqual((response.status_code, response.json()), (404, {"error": "not_found"}))
            self.assertEqual(AuditEvent.objects.get(pk=response["X-Audit-ID"]).actor, self.people[actor])
        self.assertEqual(self.open(body={"user": "synthetic-chat-b"}).status_code, 400)
        self.send.assert_not_called()
        with override_settings(CIOS_NATIVE_CHAT=False):
            self.assertEqual(self.open().status_code, 404)
        chat = UUID(self.open().json()["chat"])
        with override_settings(CIOS_TRUST_DOMAIN="enterprise"):
            self.assertIn("登录", self.submit(chat))
        self.assertFalse(Mission.objects.exists())
        self.infer.assert_not_called()

    def test_idempotent_dispatch_without_evidence_authority(self):
        chat, message = UUID(self.open().json()["chat"]), uuid4()
        for _ in range(2):
            text = self.submit(chat, message)
            self.assertIn("已分发至 2 位", text)
            self.assertIn("发起人 · 清点水杯", text)
            self.assertIn("核对清单", text)
        self.infer.assert_called_once()
        mission = Mission.objects.get()
        self.assertEqual(mission.creator.user, self.people[0])
        self.assertSetEqual(set(mission.seats.values_list("member__user_id", flat=True)),
                            set(u.pk for u in self.people[:2]))
        self.assertTrue(all(s.source_id is None and s.grant is None for s in AgentStep.objects.all()))
        self.assertIn("另一个目标", self.submit(chat, message, "另一目标"))
        self.clients[0].post("/api/logout", {}, content_type="application/json")
        self.assertIn("登录", self.submit(chat))
        self.assertEqual(Mission.objects.count(), 1)

    def test_recheck_before_publish_and_cancellation(self):
        chat = UUID(self.open().json()["chat"])
        steps = self.infer.return_value
        def revoke(*args):
            Membership.objects.filter(workspace=self.teams[0], user=self.people[1]).update(ended_at=timezone.now())
            return steps
        self.infer.side_effect = revoke
        self.assertIn("已变化", self.submit(chat))
        self.assertFalse(Mission.objects.exists())
        Membership.objects.filter(workspace=self.teams[0]).update(ended_at=None)
        self.infer.side_effect = None
        event = threading.Event()
        event.set()
        self.assertIn("已变化", native_chat.dispatch(chat, uuid4(), "合成目标", event))
        self.assertFalse(Mission.objects.exists())
