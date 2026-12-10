import hashlib
from pathlib import Path
import tempfile
from unittest.mock import patch
from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from . import host_model, local_model, offline_models
from .models import AuditEvent, Membership, Mission, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"], ENTERPRISE=False)
class OfflineModelTests(TestCase):
    def setUp(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(STATE_DIR=state))
        self.file = state / "合成模型.gguf"
        self.file.write_bytes(b"GGUF test-only fixture")
        self.sha = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.spaces = [provision("synthetic-offline-" + i) for i in ("alice", "bob")]
        self.clients = []
        for space in self.spaces:
            c = Client(enforce_csrf_checks=True)
            c.force_login(space.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
            self.clients.append(c)
        self.prefs = [f"/api/spaces/{s.pk}/model-preference" for s in self.spaces]
        self.catalogs = [f"/api/spaces/{s.pk}/offline-models" for s in self.spaces]
        self.send = self.enterContext(patch.object(host_model, "send", side_effect=AssertionError("unexpected provider")))

    def install(self):
        return offline_models.import_model(local_model.library(), self.file, "test-interpreter", self.file.parent / "bundled")

    def choose(self, who=0, digest=None):
        return self.clients[who].post(self.prefs[who], {"use": "offline", "routeDigest": digest or self.sha},
                                      content_type="application/json")

    def test_import_validation_atomicity_deduplication_and_integrity(self):
        with patch.object(offline_models, "worker", return_value={}) as probe:
            with self.assertRaises(ValueError):
                self.install()
            self.assertTrue(probe.call_args.kwargs["offline_only"])
        self.assertEqual(list(local_model.library().iterdir()), [])
        with patch.object(offline_models, "worker", return_value={"intent": "counts"}) as probe:
            model = self.install()
            self.assertEqual(self.install(), model)
            self.assertEqual(probe.call_count, 1)
        self.assertEqual(self.choose().status_code, 200)
        original = local_model.selected(self.spaces[0].owner_id)
        file = local_model.library() / self.sha / "model.gguf"
        with patch.object(offline_models, "worker", return_value={"intent": "counts"}) as worker:
            self.assertEqual(original.infer("case-question", {"question": "合成"}), "counts")
            self.assertEqual(worker.call_args.args[1], file)
            self.assertTrue(worker.call_args.kwargs["offline_only"])
            file.chmod(0o600)
            file.write_bytes(b"GGUF different payload")
            with self.assertRaises(local_model.ModelError):
                original.infer("case-question", {"question": "合成"})
            self.assertEqual(worker.call_count, 1)
            file.unlink()
            with self.assertRaises(local_model.ModelError):
                local_model.selected(self.spaces[0].owner_id)
        self.send.assert_not_called()

    def test_offline_catalog_and_preferences_are_member_scoped(self):
        with patch.object(offline_models, "worker", return_value={"intent": "counts"}):
            item = self.install()
        with patch.object(host_model.attached, "is_set", return_value=True), override_settings(CIOS_NATIVE_CHAT=True):
            data = self.clients[0].get(self.catalogs[0]).json()
        self.assertEqual(data["offlineModels"][1:], [item])
        self.assertNotIn(str(self.file.parent), str(data))
        for i, other in ((0, 1), (1, 0)):
            self.assertEqual(self.clients[i].get(self.catalogs[other]).json(), {"error": "not_found"})
            self.assertTrue(AuditEvent.objects.filter(actor=self.spaces[i].owner, action="model.catalog", status=404).exists())
            self.assertEqual(self.clients[i].post(self.prefs[other], {"use": "offline", "routeDigest": self.sha},
                                                content_type="application/json").status_code, 404)
            self.assertTrue(AuditEvent.objects.filter(actor=self.spaces[i].owner, action="model.preference", status=404).exists())
        self.assertEqual(self.choose(digest="../private").status_code, 409)
        self.assertEqual(self.choose().status_code, 200)
        self.assertEqual(local_model.selected(self.spaces[1].owner_id), local_model.OFFLINE)
        self.assertEqual(self.clients[0].get(self.catalogs[0]).json()["selected"], item)
        self.send.assert_not_called()

    def test_published_task_pins_file_but_unpublished_ticket_requires_current_choice(self):
        with patch.object(offline_models, "worker", return_value={"intent": "counts"}):
            self.install()
        group = SharedWorkspace.objects.create(name="合成协作", owner=self.spaces[0].owner)
        people = [Membership.objects.create(user=s.owner, workspace=group, accepted_at=timezone.now()) for s in self.spaces]
        root = f"/api/groups/{group.pk}/plans/"
        self.assertEqual(self.choose().status_code, 200)
        client = self.clients[0]
        result = {"step1": {"task": "核对甲", "criterion": "读数量"}, "step2": {"task": "核对乙", "criterion": "读数量"}}
        with patch.object(offline_models, "worker", return_value=result):
            ticket = client.post(root + "preview", {"goal": "核对合成库存", "participants": [str(people[1].pk)]},
                                 content_type="application/json").json()["ticket"]
        def publish():
            return client.post(root + "publish", {"ticket": ticket, "requestId": str(uuid4()), "days": "1"},
                               content_type="application/json")
        self.assertEqual(publish().status_code, 201)
        original = local_model.mission_route(Mission.objects.get(creator=people[0]))
        self.assertEqual(self.choose(digest=local_model.DIGEST).status_code, 200)
        self.assertEqual(publish().status_code, 409)
        with patch.object(offline_models, "worker", return_value={"summary": "合成库存为 2 件"}) as run:
            self.assertEqual(original.infer("execute", {"source": "合成库存为 2 件"}), "合成库存为 2 件")
            self.assertEqual(run.call_args.args[1].parent.name, self.sha)
        self.send.assert_not_called()
