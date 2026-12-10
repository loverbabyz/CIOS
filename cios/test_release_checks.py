import threading
import uuid
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from cios_app.agent_manager import capability_router
from cios_app.collaboration import native_chat
from cios_app.components import release_checks
from .models import AuditEvent, Membership, Mission, Resource, SharedWorkspace
from .tests import provision


@override_settings(ENTERPRISE=True, CIOS_NATIVE_CHAT=True, ALLOWED_HOSTS=["testserver"])
class ReleaseChecks(TestCase):
    goal = "核对本次发布变更和测试结果，告诉我哪项缺验证"

    def setUp(self):
        self.people = [provision(f"synthetic-release-{i}").owner for i in range(4)]
        self.team = SharedWorkspace.objects.create(owner=self.people[0], name="合成发布")
        self.members = [Membership.objects.create(workspace=self.team, user=p, accepted_at=timezone.now())
                        for p in self.people[:3]]
        self.clients = []
        self.base = f"/api/groups/{self.team.pk}"
        for p in self.people:
            c = Client(enforce_csrf_checks=True)
            c.force_login(p)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
            self.clients.append(c)

    def post(self, who, path, data):
        return self.clients[who].post(self.base + path, data, content_type="application/json")

    def start(self):
        self.assertEqual(self.post(1, "/release-role", {"role": "changes"}).status_code, 200)
        self.assertEqual(self.post(2, "/release-role", {"role": "tests"}).status_code, 200)
        data = {"goal": self.goal, "requestId": str(uuid.uuid4())}
        resp = self.post(0, "/capabilities/dispatch", data)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.post(0, "/capabilities/dispatch", data).json()["id"], resp.json()["id"])
        self.path = "/missions/" + resp.json()["id"]

    def view(self, who=0):
        return self.clients[who].get(self.base + self.path).json()

    def grant(self, who, kind, source, rev=None):
        mine = next(p for p in self.view(who)["participants"] if p["mine"])
        return self.post(who, self.path + "/release/authorize", {"kind": kind, "source": source,
            "consent": release_checks.CONSENT, "revision": rev or mine["revision"]})

    def test_gap_supplement_accept_and_withdrawal(self):
        self.start()
        self.assertEqual(self.grant(1, "changes", "sample:changes").status_code, 200)
        self.assertNotIn("CHG-101", str(self.view()))
        self.assertEqual(self.grant(2, "tests", "sample:tests").status_code, 200)
        report = self.view()
        self.assertEqual(report["outcome"], "blocked")
        self.assertEqual(report["releaseCheck"]["rows"][-1], {"change": "CHG-102", "changeLine": 2,
                                                             "testLine": None, "status": "MISSING"})
        self.assertNotIn("收件箱筛选", str(report))
        accept = self.path + "/accept-report"
        self.assertEqual(self.post(0, accept, {"reportVersion": report["reportVersion"]}).status_code, 409)
        self.assertEqual(self.grant(2, "tests", "sample:supplement", "1").status_code, 409)
        self.assertEqual(self.grant(2, "tests", "sample:supplement").status_code, 200)
        report = self.view()
        self.assertEqual(report["releaseCheck"]["gaps"], 0)
        self.assertEqual(self.post(1, accept, {"reportVersion": report["reportVersion"]}).status_code, 403)
        self.assertEqual(self.post(0, accept, {"reportVersion": report["reportVersion"]}).status_code, 200)
        self.assertEqual(self.view(2)["receipt"]["version"], report["reportVersion"])
        self.assertEqual(self.post(2, self.path+"/withdraw", {"revision": "3"}).status_code, 200)
        self.assertIsNone(self.view()["receipt"])
        self.assertNotIn("CHG-10", str(self.view()))

    def test_boundary_bypass_role_and_source_deletion(self):
        self.start()
        self.assertEqual(self.clients[3].get(self.base+self.path).status_code, 404)
        self.assertEqual(self.post(3, "/release-role", {"role": "both"}).status_code, 404)
        self.assertEqual(self.grant(2,"changes","sample:changes").status_code, 404)
        secret = Resource.objects.create(space=self.people[1].space, text="CHG-101 synthetic-private")
        self.assertEqual(self.grant(2,"tests",str(secret.pk)).status_code, 404)
        self.assertEqual(self.grant(1,"changes",str(secret.pk)).status_code, 200)
        self.assertEqual(self.grant(2,"tests","sample:tests").status_code, 200)
        self.assertEqual(self.post(2,self.path+"/contribute", {"revision":"2","state":"ready","summary":"fake","evidence":"none"}).status_code,409)
        self.assertEqual(self.view()["outcome"],"complete")
        response=self.clients[1].post(f"/api/spaces/{secret.space_id}/resources/{secret.pk}/delete",{},content_type="application/json")
        self.assertEqual(response.status_code,200)
        self.assertNotIn("CHG-101", str(self.view()))
        self.assertTrue(AuditEvent.objects.filter(action="release.authorize",status=404,actor=self.people[2]).exists())

    def test_dispatch_catalog_scope_and_native_replay(self):
        receipt=self.post(0,"/capabilities/dispatch",{"goal":self.goal,"requestId":str(uuid.uuid4())})
        self.assertEqual(receipt.json()["reason"],"holder-changes")
        self.assertEqual(capability_router.route("从数字钥匙日志找超时线索"),[capability_router.DigitalKey])
        self.assertEqual(capability_router.route(self.goal),[capability_router.ReleaseCheck])
        self.assertEqual(capability_router.route("编写宣传文案"),[])
        self.post(1,"/release-role",{"role":"both"})
        with patch("cios_app.collaboration.native_chat.send_to_host"):
            chat=uuid.UUID(self.post(0,"/desktop-chats",{}).json()["chat"])
        message=uuid.uuid4()
        for _ in range(2):
            text=native_chat.dispatch(chat,message,self.goal,threading.Event())
            self.assertIn("发布变更与测试核对 1.0",text)
        self.assertEqual(Mission.objects.count(),1)
        self.assertEqual(Mission.objects.get().seats.count(),2)
        self.assertNotIn("CHG-",native_chat.dispatch(chat,uuid.uuid4(),"签收了吗？",threading.Event()))
        with override_settings(ENTERPRISE=False):
            self.assertEqual(capability_router.route(self.goal),[])
            self.assertEqual(self.post(1,"/release-role",{"role":"tests"}).status_code,404)

    def test_reject_duplicate_or_malformed_rows(self):
        for src in ("CHG-1 PASS\nCHG-1 FAIL", "CHG-1", "CHG-2 maybe", "PASS", ""):
            with self.assertRaises(ValueError):
                release_checks.entries(src,"tests")
        self.assertEqual(release_checks.entries("CHG-001 SKIP", "tests")["CHG-001"]["status"], "SKIP")
