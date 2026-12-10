import json
import uuid
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, GroupTask, Membership, PersonalTask, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class GroupTaskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-group-" + n) for n in ("owner", "member", "peer")]
        cls.group = SharedWorkspace.objects.create(owner=cls.spaces[0].owner, name="synthetic")
        cls.members = [Membership.objects.create(workspace=cls.group, user=s.owner, accepted_at=timezone.now())
                       for s in cls.spaces]
        cls.root = f"/api/groups/{cls.group.pk}"
        cls.tasks = cls.root + "/tasks"

    def setUp(self):
        self.owner, self.member, self.peer = [self.session(s) for s in self.spaces]
        self.title = "合成群组待办"
        self.key = str(uuid.uuid4())
        self.task = self.post(self.owner, self.tasks, {"requestId": self.key, "title": self.title}, 201)
        self.item = self.tasks + "/" + self.task["id"]

    def session(self, space):
        client = Client(enforce_csrf_checks=True)
        client.force_login(space.owner)
        client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
        return client

    def post(self, client, url, body, status=200):
        response = client.post(url, body, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        event = AuditEvent.objects.get(pk=response["X-Audit-ID"])
        self.assertEqual(event.status, status)
        return response.json()

    def assign(self, task=None, member=None):
        task = task or self.task
        return self.post(self.owner, self.tasks + "/" + task["id"] + "/assign",
                         {"revision": task["revision"], "member": str((member or self.members[1]).pk)})

    def test_offer_requires_personal_acceptance_and_is_private(self):
        for client in (self.member, self.peer):
            self.assertEqual(client.get(self.tasks).json(), {"tasks": []})
            self.assertEqual(client.get(self.item).content, client.get(self.tasks + "/" + str(uuid.uuid4())).content)
        offer = self.assign()
        self.assertEqual(offer["state"], "offered")
        self.assertEqual(self.member.get(self.tasks).json()["tasks"], [offer])
        self.assertEqual(self.peer.get(self.item).status_code, 404)
        self.post(self.owner, self.item + "/accept", {"revision": offer["revision"]}, 403)
        self.post(self.member, self.item + "/complete", {"revision": offer["revision"]}, 409)
        self.post(self.peer, self.item + "/accept", {"revision": offer["revision"]}, 404)
        accepted = self.post(self.member, self.item + "/accept", {"revision": offer["revision"]})
        self.post(self.owner, self.item + "/complete", {"revision": accepted["revision"]}, 403)
        done = self.post(self.member, self.item + "/complete", {"revision": accepted["revision"]})
        self.assertEqual((done["state"], done["assignee"]), ("done", str(self.members[1].pk)))
        self.post(self.owner, self.item + "/return", {"revision": done["revision"]}, 409)
        event = AuditEvent.objects.get(action="group.task.complete", status=200)
        self.assertEqual((event.actor, event.member_ref, event.space_ref, str(event.item_ref)),
                         (self.spaces[1].owner, self.members[1].pk, self.group.pk, done["id"]))
        self.assertNotIn(self.title, json.dumps(list(AuditEvent.objects.values()), default=str, ensure_ascii=False))

    def test_archive_revokes_one_completed_record_without_ending_membership(self):
        offer = self.assign()
        accepted = self.post(self.member, self.item + "/accept", {"revision": offer["revision"]})
        done = self.post(self.member, self.item + "/complete", {"revision": accepted["revision"]})
        another = self.post(self.owner, self.tasks, {"title": "other task", "requestId": str(uuid.uuid4())}, 201)
        second_offer = self.assign(another)
        self.post(self.member, self.item + "/archive", {"revision": done["revision"]}, 403)
        archived = self.post(self.owner, self.item + "/archive", {"revision": done["revision"]})
        self.assertEqual((archived["state"], archived["assignee"]), ("archived", str(self.members[1].pk)))
        self.assertEqual(self.owner.get(self.item).json(), archived)
        self.assertEqual(self.member.get(self.item).json(), {"error": "not_found"})
        self.assertEqual(self.member.get(self.tasks).json(), {"tasks": [second_offer]})

    def test_retries_and_reoffer_reject_old_decisions(self):
        self.assertEqual(self.post(self.owner, self.tasks, {"requestId": self.key, "title": self.title}), self.task)
        self.post(self.owner, self.tasks, {"requestId": self.key, "title": "another title"}, 409)
        self.assertEqual(GroupTask.objects.count(), 1)
        first = self.assign()
        self.post(self.member, self.item + "/return", {"revision": first["revision"]})
        self.assertEqual(self.member.get(self.item).status_code, 404)
        second = self.assign(self.owner.get(self.item).json())
        self.post(self.member, self.item + "/accept", {"revision": first["revision"]}, 409)
        self.post(self.owner, self.item + "/return", {"revision": first["revision"]}, 409)
        self.assertEqual(self.member.get(self.item).json(), second)
        accepted = self.post(self.member, self.item + "/accept", {"revision": second["revision"]})
        self.post(self.owner, self.item + "/return", {"revision": accepted["revision"]})
        third = self.assign(self.owner.get(self.item).json(), self.members[2])
        self.assertEqual(self.peer.get(self.item).json(), third)
        self.post(self.member, self.item + "/complete", {"revision": accepted["revision"]}, 404)

    def test_member_exit_releases_pending_work_and_preserves_completion(self):
        records = [self.task]
        for name in ("already accepted", "completed"):
            records.append(self.post(self.owner, self.tasks, {"title": name, "requestId": str(uuid.uuid4())}, 201))
        offered, active, finished = [self.assign(t) for t in records]
        for item in (active, finished):
            item.update(self.post(self.member, self.tasks + "/" + item["id"] + "/accept", {"revision": item["revision"]}))
        path = self.tasks + "/" + finished["id"]
        done = self.post(self.member, path + "/complete", {"revision": finished["revision"]})
        remove = self.root + f"/members/{self.members[1].pk}/remove"
        self.post(self.member, remove, {})
        self.post(self.owner, remove, {})
        self.assertEqual(self.member.get(self.tasks).json(), {"error": "not_found"})
        self.assertEqual(self.owner.get(path).json(), done)
        for t in (offered, active):
            row = self.owner.get(self.tasks + "/" + t["id"]).json()
            self.assertEqual((row["state"], row["assignee"], int(row["revision"])), ("open", None, int(t["revision"]) + 1))
        released = AuditEvent.objects.filter(action="group.task.unassign", member_ref=self.members[1].pk)
        self.assertEqual({str(e.item_ref) for e in released}, {offered["id"], active["id"]})
        new_member = self.post(self.owner, self.root + "/members", {"address": str(self.spaces[1].pk)}, 201)["membership"]
        self.post(self.member, self.root + "/members/" + new_member + "/accept", {})
        self.assertNotEqual(new_member, str(self.members[1].pk))
        self.assertEqual(self.member.get(self.tasks).json(), {"tasks": []})
        self.assertEqual(self.member.get(path).status_code, 404)

    def test_two_groups_remain_separate_even_with_overlapping_people(self):
        other = self.post(self.member, "/api/groups", {"name": "synthetic other"}, 201)
        root = "/api/groups/" + other["id"]
        new = self.post(self.member, root + "/tasks", {"title": "synthetic other", "requestId": self.key}, 201)
        wrong = root + "/tasks/" + self.task["id"]
        self.assertEqual(self.member.get(wrong).status_code, 404)
        self.assertEqual(self.owner.get(self.tasks + "/" + new["id"]).status_code, 404)
        self.post(self.member, wrong + "/assign", {"revision": "1", "member": other["membership"]}, 404)
        self.post(self.owner, self.item + "/assign", {"revision": "1", "member": other["membership"]}, 404)
        self.post(self.member, self.tasks, {"title": self.title, "requestId": str(uuid.uuid4())}, 403)
        self.assertEqual(self.owner.get(root + "/tasks").json(), {"error": "not_found"})
        self.assertEqual(self.owner.get(self.item).json(), self.task)

    def test_invitation_private_tasks_and_membership_revocation(self):
        Membership.objects.filter(pk=self.members[1].pk).update(accepted_at=None)
        self.assertEqual(self.member.get(self.tasks).status_code, 404)
        self.post(self.owner, self.item + "/assign", {"revision": "1", "member": str(self.members[1].pk)}, 404)
        self.post(self.member, self.root + f"/members/{self.members[1].pk}/accept", {})
        offer = self.assign()
        private = PersonalTask.objects.create(space=self.spaces[1], title="synthetic personal only")
        self.assertNotIn(private.title, self.owner.get(self.tasks).content.decode())
        self.assertEqual(self.member.get(self.tasks + "/" + str(private.pk)).status_code, 404)
        self.post(self.owner, self.root + f"/members/{self.members[1].pk}/remove", {})
        self.post(self.member, self.item + "/accept", {"revision": offer["revision"]}, 404)
        self.assertTrue(PersonalTask.objects.filter(pk=private.pk, space=self.spaces[1]).exists())

    def test_validation_storage_constraint_and_audit_rollback(self):
        self.assertEqual(Client().get(self.tasks).status_code, 401)
        self.post(self.owner, self.tasks, {"requestId": self.key, "title": " "}, 400)
        self.post(self.owner, self.tasks, {"requestId": self.key, "title": self.title, "owner": "other"}, 400)
        with self.assertRaises(IntegrityError), transaction.atomic():
            GroupTask.objects.filter(pk=self.task["id"]).update(state="done")
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic")):
            with self.assertRaises(IntegrityError):
                self.assign()
        self.assertEqual(self.owner.get(self.item).json(), self.task)
        offer = self.assign()
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic")):
            with self.assertRaises(IntegrityError):
                self.post(self.owner, self.root + f"/members/{self.members[1].pk}/remove", {})
        self.assertEqual(self.member.get(self.item).json(), offer)
        self.assertFalse(AuditEvent.objects.filter(action="group.task.unassign").exists())
        del self.member.defaults["HTTP_X_CSRFTOKEN"]
        self.post(self.member, self.item + "/accept", {"revision": offer["revision"]}, 403)
        self.assertEqual(self.owner.get(self.item).json(), offer)
