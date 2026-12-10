import io
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, LibraryEntry, Membership, ReadGrant, Resource, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class PersonalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a, cls.b = [provision("synthetic-personal-" + n) for n in ("a", "b")]
        cls.note = Resource.objects.create(space=cls.a, text="合成私有" + "甲" * 170 + "复诊%时间")
        cls.other = Resource.objects.create(space=cls.b, text="合成私有乙")
        group = SharedWorkspace.objects.create(owner=cls.a.owner, name="synthetic")
        cls.group_url = f"/api/groups/{group.pk}"
        cls.issuer, cls.recipient = [Membership.objects.create(
            workspace=group, user=s.owner, accepted_at=timezone.now()) for s in (cls.a, cls.b)]
        cls.a_url, cls.b_url = [f"/api/spaces/{s.pk}" for s in (cls.a, cls.b)]

    def setUp(self):
        self.alice, self.bob = [Client(enforce_csrf_checks=True) for _ in range(2)]
        for c, s in ((self.alice, self.a), (self.bob, self.b)):
            c.force_login(s.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]

    def post(self, client, url, body, status=200):
        res = client.post(url, body, content_type="application/json")
        self.assertEqual(res.status_code, status, res.content)
        self.assertEqual(AuditEvent.objects.get(pk=res["X-Audit-ID"]).status, status)
        self.assertIn("no-store", res["Cache-Control"])
        return res.json()

    def save(self, client, root, source, via="resource", kind="knowledge", status=201):
        return self.post(client, root + "/library", {"via": via, "kind": kind, "source": str(source)}, status)

    def grant(self):
        return self.post(self.alice, self.group_url + "/grants", {
            "resource": str(self.note.pk), "recipient": str(self.recipient.pk)}, 201)["id"]

    def test_tasks_completion_forgetting_and_bidirectional_isolation(self):
        users = [(self.alice, self.a_url), (self.bob, self.b_url)]
        for i, (client, root) in enumerate(users):
            peer, peer_root = users[1-i]
            title = "合成私有事项" + str(i)
            task = self.post(client, root + "/tasks", {"title": title}, 201)["id"]
            self.assertEqual(peer.get(root + "/tasks").json(), {"error": "not_found"})
            self.assertEqual(peer.get(peer_root + "/tasks").json(), {"tasks": []})
            for url in (root, peer_root):
                for action in ("complete", "forget"):
                    self.assertEqual(self.post(peer, f"{url}/tasks/{task}/{action}", {}, 404), {"error": "not_found"})
            for _ in range(2):
                self.assertTrue(self.post(client, f"{root}/tasks/{task}/complete", {})["done"])
            self.assertEqual(client.get(root + "/tasks").json()["tasks"], [{"id": task, "title": title, "done": True}])
            self.post(client, f"{root}/tasks/{task}/forget", {})
            self.assertEqual(client.get(root + "/tasks").json(), {"tasks": []})
            self.assertNotIn(title, json.dumps(list(AuditEvent.objects.values()), default=str, ensure_ascii=False))

    def test_private_search_and_read_limit_scope_in_both_directions(self):
        users = [(self.alice, self.a_url, self.note), (self.bob, self.b_url, self.other)]
        for i, (client, root, note) in enumerate(users):
            peer, other_root, _ = users[1-i]
            entry = self.save(client, root, note.pk)
            self.assertEqual(self.save(client, root, note.pk, status=200), entry)
            self.assertEqual(client.get(f"{root}/library/{entry['id']}").json()["text"], note.text)
            self.save(peer, other_root, note.pk, status=404)
            self.save(peer, root, note.pk, status=404)
            for base in (root, other_root):
                path = f"{base}/library/{entry['id']}"
                self.assertEqual(peer.get(path).content, peer.get(f"{base}/library/{uuid.uuid4()}").content)
                self.post(peer, path + "/forget", {}, 404)
            self.post(peer, root + "/library/search", {"query": "合成"}, 404)
            self.assertNotIn(entry["id"], str(peer.get(other_root + "/library").json()))
            results = self.post(peer, other_root + "/library/search", {"query": "合成"})["results"]
            self.assertNotIn(entry["id"], str(results))
        hits = self.post(self.alice, self.a_url + "/library/search", {"query": "复诊%"})["results"]
        self.assertEqual(len(hits), 1)
        self.assertIn("复诊%", hits[0]["excerpt"])
        self.assertLessEqual(len(hits[0]["excerpt"]), 160)
        self.assertEqual(self.post(self.alice, self.a_url + "/library/search", {"query": "_"})["results"], [])
        self.assertNotIn("复诊", json.dumps(list(AuditEvent.objects.values()), ensure_ascii=False, default=str))

    def test_revocation_regrant_and_membership_end_do_not_revive_bookmarks(self):
        grant = self.grant()
        entry = self.save(self.bob, self.b_url, grant, "grant", "memory")
        library = self.b_url + "/library"
        read = library + "/" + entry["id"]
        self.assertEqual(self.bob.get(read).json()["text"], self.note.text)
        self.save(self.alice, self.a_url, grant, "grant", status=404)
        self.post(self.alice, f"{self.group_url}/grants/{grant}/revoke", {})
        self.assertEqual(self.bob.get(read).json(), {"error": "not_found"})
        self.assertEqual(self.bob.get(library).json(), {"entries": []})
        self.assertEqual(self.post(self.bob, library + "/search", {"query": "合成"}), {"results": []})
        new_grant = self.grant()
        self.assertNotEqual(new_grant, grant)
        self.assertEqual(self.bob.get(read).status_code, 404)
        new_entry = self.save(self.bob, self.b_url, new_grant, "grant")
        self.post(self.bob, f"{self.group_url}/members/{self.recipient.pk}/remove", {})
        self.assertEqual(self.bob.get(library + "/" + new_entry["id"]).status_code, 404)
        self.assertEqual(self.bob.get(library).json(), {"entries": []})
        self.assertTrue(AuditEvent.objects.filter(action="library.read", actor=self.b.owner,
                                                item_ref=entry["id"], status=404).exists())

    def test_memory_and_grant_expiry_prune_and_explicit_resave(self):
        start = timezone.now()
        grant = self.grant()
        memory = self.save(self.alice, self.a_url, self.note.pk, kind="memory")
        knowledge = self.save(self.alice, self.a_url, self.note.pk)
        shared = self.save(self.bob, self.b_url, grant, "grant")
        with patch("django.utils.timezone.now", return_value=start + timedelta(days=31)):
            # The one-hour HTTP sessions also expired during the simulated month.
            for client, space in ((self.alice, self.a), (self.bob, self.b)):
                client.force_login(space.owner)
                client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
            self.assertEqual(self.alice.get(self.a_url + "/library").json()["entries"], [knowledge])
            self.assertEqual(self.bob.get(self.b_url + "/library").json(), {"entries": []})
            for client, url, item in [(self.alice, self.a_url, memory), (self.bob, self.b_url, shared)]:
                self.assertEqual(client.get(f"{url}/library/{item['id']}").status_code, 404)
            # An explicit new save after expiry gets its own ID and retention window.
            new = self.save(self.alice, self.a_url, self.note.pk, kind="memory")
            self.assertNotEqual(new["id"], memory["id"])
            expired = LibraryEntry.objects.create(space=self.b, resource=self.other, kind="memory", expires_at=start)
            call_command("prune_library", stdout=io.StringIO())
            self.assertFalse(LibraryEntry.objects.filter(pk=expired.pk).exists())
            self.assertFalse(LibraryEntry.objects.filter(pk=shared["id"]).exists())
            self.assertEqual(LibraryEntry.objects.count(), 2)
            self.post(self.alice, f"{self.a_url}/library/{new['id']}/forget", {})
            self.assertEqual(self.alice.get(f"{self.a_url}/resources/{self.note.pk}").json()["text"], self.note.text)

    def test_deletion_source_grant_library_and_audit_are_atomic(self):
        grant = self.grant()
        own = self.save(self.alice, self.a_url, self.note.pk)
        shared = self.save(self.bob, self.b_url, grant, "grant")
        source = f"{self.a_url}/resources/{self.note.pk}"
        for root in (self.a_url, self.b_url):
            self.post(self.bob, f"{root}/resources/{self.note.pk}/delete", {}, 404)
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic")):
            with self.assertRaises(IntegrityError):
                self.alice.post(source + "/delete", {}, content_type="application/json")
        self.assertEqual(self.bob.get(f"{self.b_url}/library/{shared['id']}").json()["text"], self.note.text)
        self.post(self.alice, source + "/delete", {})
        self.assertEqual(self.alice.get(source).status_code, 404)
        self.assertEqual(self.alice.get(self.a_url + "/resources").json(), {"ids": []})
        self.assertEqual(self.bob.get(f"{self.group_url}/grants/{grant}").status_code, 404)
        self.assertEqual(self.alice.get(f"{self.a_url}/library/{own['id']}").status_code, 404)
        self.assertEqual(self.post(self.bob, self.b_url + "/library/search", {"query": "合成"}), {"results": []})
        self.note.refresh_from_db()
        self.assertEqual(self.note.text, "")
        self.assertFalse(LibraryEntry.objects.exists())
        self.assertIsNotNone(ReadGrant.objects.get(pk=grant).revoked_at)
        self.assertTrue(AuditEvent.objects.filter(actor=self.a.owner, action="resource.delete",
                                                resource_ref=self.note.pk, status=200).exists())

    def test_read_rechecks_source_ownership_and_grant_recipient_in_storage(self):
        grant = self.grant()
        wrong_owner = LibraryEntry.objects.create(space=self.b, kind="knowledge", resource=self.note)
        wrong_reader = LibraryEntry.objects.create(space=self.a, kind="knowledge", grant_id=grant)
        for client, root, entry in ((self.bob, self.b_url, wrong_owner), (self.alice, self.a_url, wrong_reader)):
            self.assertEqual(client.get(root + "/library").json(), {"entries": []})
            self.assertEqual(client.get(f"{root}/library/{entry.pk}").json(), {"error": "not_found"})
            self.assertEqual(self.post(client, root + "/library/search", {"query": "合成"}), {"results": []})

    def test_explicit_source_only_csrf_and_storage_constraints(self):
        root = self.a_url
        bad = {"via": "resource", "kind": "knowledge", "source": str(self.note.pk), "text": "copy"}
        self.post(self.alice, root + "/library", bad, 400)
        self.post(self.alice, root + "/tasks", {"title": " "}, 400)
        self.post(self.alice, root + "/library/search", {"query": " "}, 400)
        self.assertEqual(Client().get(root + "/library").status_code, 401)
        anonymous = Client()
        self.post(anonymous, root + "/library/search", {"query": "合成"}, 401)
        del self.alice.defaults["HTTP_X_CSRFTOKEN"]
        self.post(self.alice, root + "/tasks", {"title": "synthetic"}, 403)
        self.post(self.alice, f"{root}/resources/{self.note.pk}/delete", {}, 403)
        for spec in ({"kind": "knowledge"}, {"kind": "memory", "resource": self.note},
                     {"kind": "invalid", "resource": self.note}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                LibraryEntry.objects.create(space=self.a, **spec)
