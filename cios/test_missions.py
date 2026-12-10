import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, ComponentVersion, Membership, Mission, MissionSeat, Resource, SharedWorkspace
from .test_execution import MANIFEST, MODULE, admin
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class MissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-mission-" + s) for s in "abcd"]
        cls.group = SharedWorkspace.objects.create(owner=cls.spaces[2].owner, name="synthetic")
        cls.roster = [Membership.objects.create(workspace=cls.group, user=s.owner, accepted_at=timezone.now())
                      for s in cls.spaces[:3]]
        admin("register", MANIFEST, MODULE)
        cls.component = ComponentVersion.objects.get()

    def setUp(self):
        self.clients = []
        for s in self.spaces:
            c = Client(enforce_csrf_checks=True)
            c.force_login(s.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
            self.clients.append(c)
        self.base = f"/api/groups/{self.group.pk}/missions"
        self.payload = {"requestId": str(uuid.uuid4()), "title": "合成验证目标",
                        "participants": [str(self.roster[1].pk)], "days": "7"}
        self.item = self.post(0, self.base, self.payload, 201)["id"]
        self.url = self.base + "/" + self.item

    def post(self, user, path, data, status):
        r = self.clients[user].post(path, data, content_type="application/json")
        self.assertEqual(r.status_code, status, r.content)
        self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).status, status)
        return r.json()

    def submit(self, user, rev="1", evidence="none", state="ready", summary="合成结论", status=200):
        return self.post(user, self.url + "/contribute", {
            "revision": rev, "evidence": evidence, "state": state, "summary": summary}, status)

    def details(self, user=0):
        r = self.clients[user].get(self.url)
        self.assertEqual(r.status_code, 200)
        return r.json()

    def run_evidence(self, i):
        s = self.spaces[i]
        admin("allow", self.component.pk, s.owner.username)
        source = Resource.objects.create(space=s, text="秘密合成行一\n秘密合成行二")
        run = self.post(i, f"/api/spaces/{s.pk}/components/{self.component.pk}/runs",
                        {"resource": str(source.pk), "requestId": str(uuid.uuid4())}, 201)
        return run, source

    def test_fixed_audience_creation_replay_and_validation(self):
        self.assertEqual(self.post(0, self.base, self.payload, 200)["id"], self.item)
        self.post(0, self.base, dict(self.payload, days="9"), 409)
        self.post(0, self.base, dict(self.payload, participants=[]), 400)
        self.post(0, self.base, dict(self.payload, participants=self.payload["participants"] * 2), 400)
        self.post(0, self.base, dict(self.payload, participants=[str(self.roster[0].pk)]), 400)
        self.post(0, self.base, dict(self.payload, participants=[str(uuid.uuid4())]), 404)
        self.post(0, self.base, dict(self.payload, participants={"a": 1}), 400)
        for i in (2, 3):
            r = self.clients[i].get(self.url)
            self.assertEqual(r.content, self.clients[i].get(self.base + "/" + str(uuid.uuid4())).content)
            self.assertEqual(r.status_code, 404)
            self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).actor, self.spaces[i].owner)
            self.assertNotIn(self.item, self.clients[i].get(self.base).content.decode())
            self.submit(i, status=404)
            self.post(i, self.url + "/close", {}, 404)
        self.assertEqual(Client().get(self.url).status_code, 401)
        self.assertEqual(self.clients[0].get(self.url + "?debug=1").status_code, 400)
        self.clients[0].defaults.pop("HTTP_X_CSRFTOKEN")
        self.assertEqual(self.clients[0].post(self.url + "/close", {}, content_type="application/json").status_code, 403)

    def test_two_way_evidence_isolation_and_live_report(self):
        for i in (0, 1):
            run, source = self.run_evidence(i)
            root = f"/api/spaces/{self.spaces[i].pk}"
            receipts = self.clients[i].get(root + "/evidence").json()["runs"]
            self.assertEqual(receipts[0]["proof"]["metrics"], {"value": 2})
            self.assertEqual(self.clients[1-i].get(root + "/evidence").json(), {"error": "not_found"})
            viewer_revision = next(p["revision"] for p in self.details(1-i)["participants"] if p["mine"])
            self.submit(1-i, rev=viewer_revision, evidence=run["id"], status=404)
            self.submit(i, evidence=run["id"])
            report = self.details(1-i)
            shared = next(p for p in report["participants"] if p["username"] == self.spaces[i].owner.username)
            self.assertEqual(shared["evidence"], receipts[0]["proof"])
            packed = json.dumps(report, ensure_ascii=False)
            for forbidden in (str(source.pk), run["artifact"], run["id"], "秘密合成行"):
                self.assertNotIn(forbidden, packed)
            self.post(i, root + "/resources/" + str(source.pk) + "/delete", {}, 200)
            self.assertNotIn("合成结论", str(self.details(1-i)))
            self.assertFalse(MissionSeat.objects.filter(mission_id=self.item, run_id=run["id"]).exists())
        self.assertNotIn("合成结论", json.dumps(list(AuditEvent.objects.values()), default=str, ensure_ascii=False))

    def test_revisions_blockers_and_withdrawal(self):
        self.submit(0)
        self.submit(1, state="blocked", summary="合成阻碍")
        self.assertEqual(self.details()["outcome"], "blocked")
        self.submit(1, rev="2")
        self.assertEqual(self.details()["outcome"], "complete")
        self.post(1, self.url + "/withdraw", {"revision": "1"}, 409)
        self.post(1, self.url + "/withdraw", {"revision": "3"}, 200)
        self.submit(1, rev="3", status=409)
        self.assertEqual(self.details()["counts"]["pending"], 1)
        self.assertEqual(self.details()["outcome"], "collecting")

    def test_end_membership_and_rejoin_cannot_restore(self):
        self.submit(1)
        member = self.roster[1]
        self.post(1, f"/api/groups/{self.group.pk}/members/{member.pk}/remove", {}, 200)
        Membership.objects.create(workspace=self.group, user=member.user, accepted_at=timezone.now())
        self.assertEqual(self.clients[1].get(self.url).status_code, 404)
        self.assertEqual(self.details()["counts"]["unavailable"], 1)
        self.assertNotIn("合成结论", str(self.details()))
        self.assertFalse(MissionSeat.objects.filter(member=member).exclude(summary="").exists())

    def test_expiry_and_closure(self):
        self.submit(0)
        self.post(1, self.url + "/close", {}, 403)
        Mission.objects.filter(pk=self.item).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.details()["state"], "expired")
        self.assertEqual(self.details()["participants"], [])
        self.submit(1, status=409)
        self.post(0, self.url + "/close", {}, 200)
        self.post(0, self.url + "/close", {}, 200)
        self.assertEqual(self.details()["state"], "closed")
        self.assertFalse(MissionSeat.objects.exclude(summary="").exists())

    def test_failure_to_write_audit_rolls_back_submission(self):
        with patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("test audit")), self.assertRaises(RuntimeError):
            self.submit(0)
        self.assertEqual(self.details()["counts"]["pending"], 2)

    def test_review_binds_current_report_and_inbox_is_private(self):
        inbox = f"/api/spaces/{self.spaces[0].pk}/mission-inbox"
        self.assertEqual(self.clients[1].get(inbox).json(), {"error": "not_found"})
        self.assertEqual(self.clients[0].get(inbox).json()["items"][0]["action"], "contribute")
        self.submit(0)
        self.submit(1, state="blocked")
        self.assertEqual(self.clients[0].get(inbox).json()["items"][0]["action"], "resolve")
        old = self.details()["reportVersion"]
        url = self.url + "/accept-report"
        self.post(0, url, {"reportVersion": old}, 409)
        self.submit(1, rev="2")
        self.assertEqual(self.clients[0].get(inbox).json()["items"][0]["action"], "review")
        self.assertNotIn("合成结论", str(self.clients[0].get(inbox).json()))
        data = {"reportVersion": self.details()["reportVersion"]}
        self.post(0, url, {"reportVersion": old}, 409)
        self.post(1, url, data, 403)
        self.post(2, url, data, 404)
        receipt = self.post(0, url, data, 200)
        self.assertTrue(AuditEvent.objects.filter(actor=self.spaces[0].owner, item_ref=self.item,
                        action="mission.accept-report", report_version=receipt["version"]).exists())
        self.assertEqual(self.post(0, url, data, 200), receipt)
        self.assertEqual(self.details(1)["receipt"], receipt)
        self.assertEqual(self.clients[0].get(inbox).json()["items"], [])
        self.post(1, self.url + "/withdraw", {"revision": "3"}, 200)
        self.assertIsNone(self.details()["receipt"])
        self.submit(1, rev="4")
        self.assertIsNone(self.details()["receipt"])
        self.post(0, url, data, 409)
