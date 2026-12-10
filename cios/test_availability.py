from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils.timezone import now

from cios_app.family.availability import today
from .models import AuditEvent, AvailabilityActivity, FirstSlotDelegation, Membership, Resource, SharedWorkspace
from .tests import provision


def slots(*selected):
    return "".join("1" if i in selected else "0" for i in range(48))


@override_settings(ALLOWED_HOSTS=["testserver"])
class AvailabilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-time-" + n) for n in ("admin", "alice", "bob")]
        cls.family = SharedWorkspace.objects.create(name="synthetic", owner=cls.spaces[0].owner)
        cls.members = [Membership.objects.create(workspace=cls.family, user=s.owner, accepted_at=now())
                       for s in cls.spaces]
        cls.base = f"/api/groups/{cls.family.pk}"

    def setUp(self):
        clients = []
        for s in self.spaces:
            c = Client(enforce_csrf_checks=True)
            c.force_login(s.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
            clients.append(c)
        self.admin, self.alice, self.bob = clients
        self.collection = self.base + "/activities"
        self.data = {"title": "合成活动", "day": str(today() + timedelta(days=1)),
                     "partner": str(self.members[2].pk), "requestId": str(uuid4())}
        self.item = self.post(self.alice, self.collection, self.data, 201)
        self.url = self.collection + "/" + self.item["id"]

    def post(self, client, url, data, status=200):
        response = client.post(url, data, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        self.assertIn("no-store", response["Cache-Control"])
        event = AuditEvent.objects.get(pk=response["X-Audit-ID"])
        self.assertEqual(event.status, status)
        return response.json()

    def change(self, client, action, status=200, **data):
        if "revision" not in data:
            data["revision"] = client.get(self.url).json()["revision"]
        return self.post(client, self.url + "/" + action, data, status)

    def select_pair(self):
        self.change(self.alice, "select", slots=slots(0, 1, 2, 47))
        return self.change(self.bob, "select", slots=slots(1, 2, 3, 47))["revision"]

    def consent_pair(self):
        for c in (self.alice, self.bob):
            self.change(c, "consent")

    def agent(self, client, verb, rev, status=200, **extra):
        return self.post(client, self.url + "/first-slot/" + verb, {"revision": rev, **extra}, status)

    def test_delegation_in_both_directions_executes_once_and_returns_one_slot(self):
        self.agent(self.alice, "offer", self.item["revision"], 409)
        rev = self.select_pair()
        for sender, receiver, name in ((self.alice, self.bob, 1), (self.bob, self.alice, 2)):
            msg = self.agent(sender, "offer", rev, 201)
            self.assertEqual((msg["sender"], msg["recipient"], msg["capability"]),
                             (str(self.members[name].pk), str(self.members[3-name].pk),
                              "availability.first-half-hour/v1"))
            self.assertEqual(self.agent(sender, "offer", rev), msg)
            self.agent(receiver, "offer", rev, 409)
            self.agent(sender, "accept", rev, 403)
            for c in (sender, receiver):
                self.agent(c, "result", rev, 409)
            answer = self.agent(receiver, "accept", rev, 201)
            self.assertEqual(self.agent(receiver, "accept", rev), answer)
            for c in (sender, receiver):
                self.assertEqual(self.agent(c, "result", rev), {"id": msg["id"], "firstSlot": 1})
                self.change(c, "compute", 409)
            receipts = AuditEvent.objects.filter(action="agent.accept", grant_ref=msg["id"], status=201)
            self.assertEqual(list(receipts.values_list("member_ref", flat=True)), [self.members[3-name].pk])
            self.agent(receiver, "revoke", rev)
            self.agent(sender, "revoke", rev)
            self.assertIsNone(FirstSlotDelegation.objects.get().answer_slot)
            for c in (sender, receiver):
                self.agent(c, "result", rev, 409)
            self.agent(receiver, "accept", rev, 409)
            self.agent(sender, "offer", rev, 409)
            if sender is self.alice:
                rev = self.change(self.alice, "select", slots=slots(1, 2, 47))["revision"]

    def test_delegation_empty_midnight_last_slot_and_input_change(self):
        self.change(self.alice, "select", slots=slots(0, 47))
        for selected, first in (((), None), ((0, 47), 0), ((47,), 47)):
            rev = self.change(self.bob, "select", slots=slots(*selected))["revision"]
            self.assertFalse(FirstSlotDelegation.objects.exists())
            self.agent(self.bob, "offer", rev, 201)
            self.agent(self.alice, "accept", rev, 201)
            self.assertEqual(self.agent(self.bob, "result", rev)["firstSlot"], first)
        self.change(self.alice, "withdraw")
        self.assertFalse(FirstSlotDelegation.objects.exists())
        for c in (self.alice, self.bob):
            self.agent(c, "result", rev, 409)

    def test_delegation_subject_scope_expiry_and_non_disclosure(self):
        rev = self.select_pair()
        self.consent_pair()
        self.agent(self.bob, "result", rev, 404)
        msg = self.agent(self.alice, "offer", rev, 201)
        self.agent(self.bob, "accept", rev, 400, sender=msg["sender"])
        other = self.post(self.alice, "/api/groups", {"name": "synthetic other"}, 201)
        for verb in ("offer", "accept", "revoke", "result"):
            url = self.url + "/first-slot/" + verb
            for client, target in ((self.admin, url), (self.admin, url.replace(self.item["id"], str(uuid4()))),
                                   (self.alice, url.replace(str(self.family.pk), other["id"]))):
                self.assertEqual(self.post(client, target, {"revision": rev}, 404), {"error": "not_found"})
        url = self.url + "/first-slot/accept"
        self.post(Client(), url, {"revision": rev}, 401)
        no_csrf = Client(enforce_csrf_checks=True)
        no_csrf.force_login(self.spaces[2].owner)
        self.post(no_csrf, url, {"revision": rev}, 403)
        # A broader manual permission does not auto-accept an agent request.
        self.agent(self.alice, "result", rev, 409)
        self.agent(self.bob, "accept", rev, 201)
        AvailabilityActivity.objects.update(day=today()-timedelta(days=1))
        self.agent(self.alice, "result", rev, 409)
        self.agent(self.bob, "revoke", rev)
        self.post(self.admin, self.base + f"/members/{self.members[2].pk}/remove", {})
        self.assertFalse(FirstSlotDelegation.objects.exists())
        self.agent(self.alice, "result", rev, 404)
        audit = str(list(AuditEvent.objects.filter(action__startswith="agent.").values()))
        for private in (self.data["title"], slots(0, 1, 2, 47), slots(1, 2, 3, 47), "firstSlot"):
            self.assertNotIn(private, audit)

    def test_delegation_accept_rollback_and_cancellation_before_delivery(self):
        rev = self.select_pair()
        self.agent(self.alice, "offer", rev, 201)
        with patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("synthetic audit outage")):
            with self.assertRaises(RuntimeError):
                self.bob.post(self.url + "/first-slot/accept", {"revision": rev}, content_type="application/json")
        self.assertEqual(FirstSlotDelegation.objects.get().state, "offered")
        self.agent(self.alice, "revoke", rev)
        self.agent(self.bob, "accept", rev, 409)
        self.agent(self.alice, "result", rev, 409)

    def test_intersection_only_and_auditable_consent(self):
        rev = self.select_pair()
        self.assertEqual(self.change(self.alice, "compute", 409), {"error": "authorization_required"})
        self.change(self.bob, "consent")
        self.change(self.bob, "compute", 409)
        self.change(self.alice, "consent")
        for c in (self.alice, self.bob):
            self.assertEqual(self.change(c, "compute"), {"overlap": slots(1, 2, 47)})
        events = AuditEvent.objects.filter(item_ref=self.item["id"], activity_revision=rev, status=200)
        self.assertEqual(set(events.filter(action="activity.consent").values_list("member_ref", flat=True)),
                         {self.members[1].pk, self.members[2].pk})
        self.assertEqual(events.filter(action="activity.compute").count(), 2)
        audit = str(list(AuditEvent.objects.values()))
        for private in (self.data["title"], slots(0, 1, 2, 47), slots(1, 2, 3, 47), slots(1, 2, 47)):
            self.assertNotIn(private, audit)
        self.assertNotIn("ownSlots", self.bob.get(self.collection).json()["activities"][0])
        self.assertNotIn(slots(0, 1, 2, 47), str(self.bob.get(self.url).json()))
        self.assertNotIn(slots(1, 2, 3, 47), str(self.alice.get(self.url).json()))

    def test_changed_inputs_and_withdrawal_invalidate_old_decisions(self):
        old = self.select_pair()
        self.consent_pair()
        changed = self.change(self.alice, "select", slots=slots(20))
        self.assertFalse(changed["partnerConsented"])
        self.change(self.bob, "consent", 409, revision=old)
        self.change(self.alice, "consent")
        self.change(self.alice, "compute", 409)
        self.change(self.bob, "consent")
        self.assertEqual(self.change(self.bob, "compute"), {"overlap": slots()})
        self.change(self.bob, "withdraw")
        self.change(self.alice, "compute", 409, revision=changed["revision"])
        self.change(self.bob, "compute", 409)
        self.change(self.alice, "consent", 409)
        self.assertIsNone(AvailabilityActivity.objects.get().partner_slots)
        self.assertFalse(self.alice.get(self.url).json()["consented"])
        self.change(self.bob, "select", slots=slots())
        self.consent_pair()
        self.assertEqual(self.change(self.alice, "compute"), {"overlap": slots()})

    def test_read_grant_has_no_compute_authority(self):
        source = Resource.objects.create(space=self.spaces[1], text="synthetic note")
        grant = self.post(self.alice, self.base + "/grants",
                          {"resource": str(source.pk), "recipient": str(self.members[2].pk)}, 201)
        self.assertEqual(self.bob.get(self.base + "/grants/" + grant["id"]).json()["text"], source.text)
        self.select_pair()
        self.change(self.bob, "compute", 409)
        self.change(self.alice, "consent")
        self.change(self.bob, "compute", 409)
        self.change(self.bob, "compute", 400, resource=str(source.pk))

    def test_third_member_including_group_owner_and_wrong_group(self):
        self.assertEqual(self.admin.get(self.collection).json(), {"activities": []})
        missing = self.collection + "/" + str(uuid4())
        for path in (self.url, missing):
            self.assertEqual(self.admin.get(path).json(), {"error": "not_found"})
            for action in ("select", "consent", "compute", "withdraw"):
                self.assertEqual(self.post(self.admin, path + "/" + action, {"revision": "1"}, 404),
                                 {"error": "not_found"})
        other = self.post(self.alice, "/api/groups", {"name": "other"}, 201)
        wrong = self.url.replace(str(self.family.pk), other["id"])
        self.assertEqual(self.alice.get(wrong).status_code, 404)
        self.post(self.alice, wrong + "/compute", {"revision": "1"}, 404)
        self.assertEqual(Client().get(self.url).status_code, 401)
        no_csrf = Client(enforce_csrf_checks=True)
        no_csrf.force_login(self.spaces[1].owner)
        self.post(no_csrf, self.url + "/consent", {"revision": "1"}, 403)

    def test_membership_end_rejoin_and_account_disable(self):
        self.select_pair()
        self.consent_pair()
        user = self.spaces[2].owner
        user.is_active = False
        user.save(update_fields=["is_active"])
        self.assertEqual(self.alice.get(self.url).status_code, 404)
        self.post(self.alice, self.url + "/compute", {"revision": "3"}, 404)
        user.is_active = True
        user.save(update_fields=["is_active"])
        self.post(self.admin, self.base + f"/members/{self.members[2].pk}/remove", {})
        self.assertFalse(AvailabilityActivity.objects.exists())
        m = self.post(self.admin, self.base + "/members", {"address": str(self.spaces[2].pk)}, 201)
        self.post(self.bob, self.base + "/members/" + m["membership"] + "/accept", {})
        for c in (self.alice, self.bob):
            self.assertEqual(c.get(self.url).status_code, 404)
            self.assertEqual(c.get(self.collection).json(), {"activities": []})

    def test_retry_and_input_boundaries(self):
        self.assertEqual(self.post(self.alice, self.collection, self.data), self.item)
        self.post(self.alice, self.collection, {**self.data, "title": "changed"}, 409)
        for data, status in (({"partner": str(self.members[1].pk)}, 404),
                             ({"day": "2030-02-30"}, 400), ({"day": str(today()-timedelta(days=1))}, 400)):
            self.post(self.alice, self.collection, {**self.data, **data}, status)
        self.change(self.alice, "consent", 409)
        for invalid in ("1", "2" * 48, 12, [2, 4], "0" * 49):
            self.change(self.alice, "select", 400, slots=invalid)
        self.change(self.alice, "select", 400, slots=slots(2), member=str(self.members[2].pk))
        self.assertEqual(self.alice.get(self.url + "?member=x").status_code, 400)
        self.select_pair()
        self.consent_pair()
        AvailabilityActivity.objects.update(day=today()-timedelta(days=1))
        self.change(self.alice, "compute", 409)
        self.change(self.bob, "select", 409, slots=slots(12))
        self.change(self.bob, "withdraw")
        self.assertIsNone(AvailabilityActivity.objects.get().partner_slots)

    def test_database_constraints_and_fail_closed_audit(self):
        activity = AvailabilityActivity.objects.get()
        for values in ({"partner": activity.creator}, {"creator_slots": 2**48},
                       {"partner_slots": -1}, {"partner_consent": True}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                AvailabilityActivity.objects.filter(pk=activity.pk).update(**values)
        rev = self.select_pair()
        with patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("synthetic audit outage")):
            with self.assertRaises(RuntimeError):
                self.alice.post(self.url + "/consent", {"revision": rev}, content_type="application/json")
        self.assertFalse(AvailabilityActivity.objects.get().creator_consent)
        self.change(self.bob, "consent")
        self.change(self.bob, "compute", 409)
