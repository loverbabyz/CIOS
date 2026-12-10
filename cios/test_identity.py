from uuid import uuid4

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AuditEvent, Membership, SharedWorkspace
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class IdentityTests(TestCase):
    def setUp(self):
        self.people = [provision("synthetic-identity-" + word).owner for word in ("owner", "member", "other")]
        self.team = SharedWorkspace.objects.create(name="合成空间", owner=self.people[0])
        self.other = SharedWorkspace.objects.create(name="第二空间", owner=self.people[2])
        self.members = [Membership.objects.create(user=u, workspace=self.team, accepted_at=timezone.now())
                        for u in self.people[:2]]
        Membership.objects.create(user=self.people[2], workspace=self.other, accepted_at=timezone.now())
        self.clients = []
        for user in self.people:
            c = Client(enforce_csrf_checks=True)
            c.force_login(user)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
            self.clients.append(c)
        self.url = f"/api/groups/{self.team.pk}/members/{self.members[1].pk}/role"
        self.catalog = f"/api/groups/{self.team.pk}/agent-plugins"

    def post(self, client, url, body, status):
        response = client.post(url, body, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(AuditEvent.objects.get(pk=response["X-Audit-ID"]).status, status)
        return response.json()

    def test_self_only_active_roles_and_scopes(self):
        self.assertEqual(self.client.get("/api/identity").status_code, 401)
        for index, role in enumerate(("owner", "member", "owner")):
            data = self.clients[index].get("/api/identity").json()
            self.assertEqual(data["username"], self.people[index].username)
            self.assertEqual(len(data["spaces"]), 1)
            current, = data["spaces"]
            self.assertEqual(current["role"], role)
            self.assertEqual("roles.assign" in current["permissions"], role == "owner")
            self.assertEqual(current["id"], str((self.team, self.team, self.other)[index].pk))
        pending = Membership.objects.create(user=self.people[1], workspace=self.other)
        self.assertNotIn(str(pending.workspace_id), str(self.clients[1].get("/api/identity").json()))
        self.assertEqual(self.clients[1].get("/api/identity?user=other").status_code, 400)

    def test_delegate_then_revoke_without_new_login(self):
        owner, member, _ = self.clients
        args = {"id": "scenario-scheduler", "version": "1.0.0", "enabled": "no"}
        self.post(member, self.catalog, args, 403)
        self.post(owner, self.url, {"role": "agent-manager"}, 200)
        self.assertTrue(member.get(self.catalog).json()["canManage"])
        self.assertIn("agents.manage", member.get("/api/identity").json()["spaces"][0]["permissions"])
        self.post(member, self.catalog, args, 200)
        self.post(member, self.url, {"role": "member"}, 403)
        self.post(owner, self.url, {"role": "member"}, 200)
        self.assertFalse(member.get(self.catalog).json()["canManage"])
        self.post(member, self.catalog, args, 403)
        self.assertEqual(member.get(f"/api/spaces/{self.people[0].space.pk}/resources").status_code, 404)

    def test_cross_space_impersonation_inactive_members_and_audit(self):
        owner, member, other = self.clients
        self.assertEqual(self.post(other, self.url, {"role": "agent-manager"}, 404), {"error": "not_found"})
        reverse = f"/api/groups/{self.other.pk}/members/{self.members[0].pk}/role"
        self.assertEqual(self.post(owner, reverse, {"role": "agent-manager"}, 404), {"error": "not_found"})
        self.assertEqual(self.post(other, reverse, {"role": "agent-manager"}, 404), {"error": "not_found"})
        self.post(owner, self.url.replace(str(self.members[1].pk), str(self.members[0].pk)), {"role": "member"}, 403)
        self.post(owner, self.url, {"role": "owner"}, 400)
        self.post(member, self.url, {"role": "agent-manager", "username": self.people[0].username}, 403)
        self.post(owner, self.url.replace(str(self.members[1].pk), str(uuid4())), {"role": "member"}, 404)
        m = self.members[1]
        m.ended_at = timezone.now()
        m.save(update_fields=["ended_at"])
        self.post(owner, self.url, {"role": "agent-manager"}, 404)
        self.assertEqual(member.get("/api/identity").json()["spaces"], [])
        self.assertEqual(member.get(self.catalog).status_code, 404)
