import uuid
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, Membership, ReadGrant, Resource, SharedWorkspace
from .tests import collection, provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class SharingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-" + name) for name in ("alice", "bob", "cam")]

    def setUp(self):
        self.a, self.b, self.c = self.spaces
        self.alice, self.bob, self.cam = [self.session(s) for s in self.spaces]
        group = self.post(self.alice, "/api/groups", {"name": "synthetic household"}, 201)
        self.root = "/api/groups/" + group["id"]
        self.owner = group["membership"]
        self.item = Resource.objects.create(space=self.a, text="synthetic shared")
        self.member = self.invite(self.b)

    def session(self, space):
        client = Client(enforce_csrf_checks=True)
        client.force_login(space.owner)
        client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
        return client

    def post(self, client, path, body, status=200):
        response = client.post(path, body, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(AuditEvent.objects.get(pk=response["X-Audit-ID"]).status, status)
        self.assertIn("no-store", response["Cache-Control"])
        return response.json()

    def invite(self, space):
        return self.post(self.alice, self.root + "/members", {"address": str(space.pk)}, 201)["membership"]

    def accept(self, client, member):
        return self.post(client, f"{self.root}/members/{member}/accept", {})

    def grant(self, status=201):
        return self.post(self.alice, self.root + "/grants",
                         {"resource": str(self.item.pk), "recipient": self.member}, status)

    def test_invitation_requires_consent_and_is_bound_to_account(self):
        self.assertEqual(self.bob.get("/api/groups").json(), {"groups": []})
        self.assertEqual(self.bob.get("/api/invitations").json()["invitations"][0]["membership"], self.member)
        self.assertEqual(self.cam.get("/api/invitations").json(), {"invitations": []})
        self.post(self.cam, f"{self.root}/members/{self.member}/accept", {}, 404)
        self.grant(404)
        self.assertEqual(self.bob.get(self.root + "/members").status_code, 404)
        self.accept(self.bob, self.member)
        self.accept(self.bob, self.member)
        self.assertEqual(len(self.bob.get("/api/groups").json()["groups"]), 1)
        self.assertEqual(self.bob.get(self.root + "/grants").json(), {"grants": []})
        self.post(self.bob, self.root + "/members", {"address": str(self.c.pk)}, 403)
        self.assertEqual(self.post(self.alice, self.root + "/members", {"address": str(self.b.pk)}),
                         {"membership": self.member})

    def test_single_recipient_read_and_immediate_revocation(self):
        self.accept(self.bob, self.member)
        self.accept(self.cam, self.invite(self.c))
        grant = self.grant()
        self.assertEqual(self.grant(200), grant)
        self.assertEqual(ReadGrant.objects.count(), 1)
        url = self.root + "/grants/" + grant["id"]
        self.assertEqual(self.bob.get(url).json()["text"], self.item.text)
        self.assertEqual(self.bob.get(collection(self.a.pk)).status_code, 404)
        self.assertEqual(self.cam.get(self.root + "/grants").json(), {"grants": []})
        self.assertEqual(self.cam.get(url).content, self.cam.get(self.root + "/grants/" + str(uuid.uuid4())).content)
        self.post(self.bob, url + "/revoke", {}, 404)
        self.post(self.alice, url + "/revoke", {})
        self.post(self.alice, url + "/revoke", {})
        self.assertEqual(self.bob.get(url).status_code, 404)
        self.assertEqual(self.bob.get(self.root + "/grants").json(), {"grants": []})
        self.assertEqual(self.bob.get(url).json(), {"error": "not_found"})
        self.assertEqual(self.alice.get(f"{collection(self.a.pk)}/{self.item.pk}").status_code, 200)
        events = AuditEvent.objects.filter(grant_ref=grant["id"])
        self.assertTrue(events.filter(action="grant.revoke", member_ref=self.member,
                                      actor=self.a.owner, resource_ref=self.item.pk).exists())
        self.assertTrue(events.filter(action="grant.read", actor=self.b.owner, status=404).exists())

    def test_reader_cannot_edit_reshare_or_spoof_scope(self):
        self.accept(self.bob, self.member)
        grant = self.grant()
        url = self.root + "/grants/" + grant["id"]
        self.post(self.bob, url, {"text": "overwrite"}, 405)
        self.post(self.bob, self.root + "/grants", {"resource": str(self.item.pk), "recipient": self.owner}, 404)
        other = self.post(self.bob, "/api/groups", {"name": "other group"}, 201)
        self.post(self.alice, self.root + "/grants", {"resource": str(self.item.pk),
                                                      "recipient": other["membership"]}, 404)
        self.assertEqual(self.bob.get(f"/api/groups/{other['id']}/grants/{grant['id']}").status_code, 404)
        self.assertEqual(self.cam.get(url, HTTP_X_USER_ID=str(self.b.owner_id)).status_code, 404)
        self.assertEqual(self.bob.get(url, {"space": str(self.a.pk)}).status_code, 400)
        self.assertEqual(Resource.objects.get(pk=self.item.pk).text, self.item.text)
        self.assertEqual(Client().get(url).status_code, 401)
        del self.alice.defaults["HTTP_X_CSRFTOKEN"]
        self.post(self.alice, url + "/revoke", {}, 403)
        self.assertEqual(self.bob.get(url).status_code, 200)

    def test_membership_removal_ends_both_directions_and_rejoin_starts_empty(self):
        self.accept(self.bob, self.member)
        first = self.grant()["id"]
        theirs = Resource.objects.create(space=self.b, text="synthetic bob")
        second = self.post(self.bob, self.root + "/grants", {
            "resource": str(theirs.pk), "recipient": self.owner}, 201)["id"]
        self.assertEqual(self.alice.get(self.root + "/grants/" + second).json()["text"], theirs.text)
        self.post(self.bob, f"{self.root}/members/{self.owner}/remove", {}, 404)
        self.post(self.alice, f"{self.root}/members/{self.member}/remove", {})
        self.assertFalse(ReadGrant.objects.filter(revoked_at__isnull=True).exists())
        self.assertEqual(self.bob.get(self.root + "/grants/" + first).status_code, 404)
        self.assertEqual(self.alice.get(self.root + "/grants/" + second).status_code, 404)
        new_member = self.invite(self.b)
        self.assertNotEqual(self.member, new_member)
        self.accept(self.bob, new_member)
        self.assertEqual(self.bob.get(self.root + "/grants").json(), {"grants": []})
        self.post(self.bob, f"{self.root}/members/{new_member}/remove", {})
        self.assertEqual(self.bob.get("/api/groups").json(), {"groups": []})

    def test_expiry_and_unique_live_relationships(self):
        self.accept(self.bob, self.member)
        first = self.grant()["id"]
        with self.assertRaises(IntegrityError), transaction.atomic():
            Membership.objects.create(workspace=SharedWorkspace.objects.get(), user=self.b.owner)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReadGrant.objects.create(issuer_id=self.owner, recipient_id=self.member,
                                     resource=self.item, expires_at=timezone.now())
        ReadGrant.objects.filter(pk=first).update(expires_at=timezone.now())
        self.assertEqual(self.bob.get(self.root + "/grants/" + first).status_code, 404)
        self.assertEqual(self.bob.get(self.root + "/grants").json(), {"grants": []})
        self.assertNotEqual(first, self.grant()["id"])
        self.assertEqual(self.bob.get(self.root + "/grants/" + first).status_code, 404)

    def test_audit_failure_rolls_back_revocation(self):
        self.accept(self.bob, self.member)
        url = self.root + "/grants/" + self.grant()["id"]
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                self.alice.post(url + "/revoke", {}, content_type="application/json")
        self.assertEqual(self.bob.get(url).status_code, 200)
