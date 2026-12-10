import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings

from .models import AuditEvent, PersonalTask, ReminderNotice, TaskReminder
from cios_app.family.reminders import deliver, deliver_due
from .tests import provision


@override_settings(ALLOWED_HOSTS=["testserver"])
class ReminderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.spaces = [provision("synthetic-reminder-" + who) for who in ("a", "b")]
        cls.tasks = [PersonalTask.objects.create(space=s, title="合成私事-" + str(i))
                     for i, s in enumerate(cls.spaces)]

    def setUp(self):
        self.clients = []
        for s in self.spaces:
            client = Client(enforce_csrf_checks=True)
            client.force_login(s.owner)
            client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/session").json()["csrfToken"]
            self.clients.append(client)
        self.root = [f"/api/spaces/{s.pk}" for s in self.spaces]
        self.t = datetime(2030, 1, 1, 9, tzinfo=timezone.utc)
        self.clock = self.enterContext(patch("cios_app.family.reminders.timezone"))
        self.clock.now.return_value = self.t
        self.data = {"requestId": str(uuid4()), "firstAt": self.t.isoformat(),
                     "expiresAt": (self.t + timedelta(hours=2)).isoformat(), "intervalMinutes": "10", "maxRuns": "2"}

    def post(self, c, url, body, status):
        res = c.post(url, body, content_type="application/json")
        self.assertEqual(res.status_code, status, res.content)
        self.assertEqual(AuditEvent.objects.get(pk=res["X-Audit-ID"]).status, status)
        self.assertIn("no-store", res["Cache-Control"])
        return res.json()

    def create(self, i=0, status=201, **changes):
        return self.post(self.clients[i], self.root[i] + f"/tasks/{self.tasks[i].pk}/reminders",
                         {**self.data, **changes}, status)

    def action(self, item, verb, status=200, i=0):
        body = {} if verb == "revoke" else {"revision": item["revision"]}
        return self.post(self.clients[i], self.root[i] + "/reminders/" + item["id"] + "/" + verb, body, status)

    def test_confirmation_due_time_budget_and_correlated_receipts(self):
        first = self.t + timedelta(minutes=1)
        draft = self.create(firstAt=first.isoformat())
        self.assertEqual(draft["state"], "draft")
        self.assertEqual(self.create(status=200, firstAt=first.isoformat()), draft)
        self.assertEqual(deliver_due(), 0)
        active = self.action(draft, "confirm")
        self.assertEqual((active["state"], active["nextDue"]), ("active", first.isoformat()))
        self.assertEqual(deliver_due(), 0)
        self.clock.now.return_value = first
        self.assertEqual([deliver_due(), deliver_due()], [1, 0])
        self.clock.now.return_value = first + timedelta(minutes=10)
        self.assertEqual([deliver_due(), deliver_due()], [1, 0])
        plan = TaskReminder.objects.get()
        self.assertEqual((plan.state, plan.used, plan.max_runs), ("exhausted", 2, 2))
        self.action(active, "resume", 409)
        inbox = self.clients[0].get(self.root[0] + "/reminders/inbox").json()["notices"]
        self.assertEqual(len(inbox), 2)
        for receipt in inbox:
            event = AuditEvent.objects.get(pk=receipt["id"])
            self.assertEqual((event.action, event.method, event.actor, event.item_ref, event.reminder_ref),
                             ("reminder.deliver", "SYSTEM", None, plan.task_id, plan.pk))
        self.assertNotIn(self.tasks[0].title, json.dumps(list(AuditEvent.objects.values()), default=str, ensure_ascii=False))

    def test_pause_resume_revoke_and_stale_decisions(self):
        active = self.action(self.create(), "confirm")
        paused = self.action(active, "pause")
        self.assertFalse(deliver(active["id"]))
        self.clock.now.return_value = self.t + timedelta(minutes=30)
        self.action(active, "resume", 409)
        resumed = self.action(paused, "resume")
        self.assertEqual(resumed["nextDue"], (self.t + timedelta(minutes=40)).isoformat())
        self.assertEqual(deliver_due(), 0)
        self.clock.now.return_value = self.t + timedelta(minutes=40)
        self.assertEqual(deliver_due(), 1)
        revoked = self.action(resumed, "revoke")
        self.assertEqual(self.action(resumed, "revoke"), revoked)
        self.action(resumed, "resume", 409)
        self.action(revoked, "confirm", 409)
        self.clock.now.return_value += timedelta(minutes=11)
        self.assertFalse(deliver(active["id"]))
        self.assertEqual(ReminderNotice.objects.count(), 1)

    def test_late_confirmation_downtime_expiry_and_no_backfill(self):
        draft = self.create(maxRuns="10")
        self.clock.now.return_value += timedelta(minutes=21)
        active = self.action(draft, "confirm")
        self.assertEqual(active["nextDue"], self.clock.now.return_value.isoformat())
        self.clock.now.return_value += timedelta(minutes=41)
        self.assertEqual([deliver_due(), deliver_due()], [1, 0])
        plan = TaskReminder.objects.get()
        self.assertEqual(plan.next_due, self.clock.now.return_value + timedelta(minutes=10))
        self.clock.now.return_value = plan.expires_at
        self.assertEqual(deliver_due(), 0)
        self.assertEqual(self.clients[0].get(self.root[0] + "/reminders/" + active["id"]).json()["state"], "expired")
        self.action(active, "pause", 409)

    def test_two_accounts_no_cross_space_reads_delivery_or_controls(self):
        for i in (0, 1):
            peer = self.clients[1-i]
            plan = self.create(i=i)
            self.action(plan, "confirm", i=i)
            self.assertTrue(deliver(plan["id"]))
            for root in self.root:
                route = root + "/reminders/" + plan["id"]
                self.assertEqual(peer.get(route).content, peer.get(root + "/reminders/" + str(uuid4())).content)
                for verb in ("confirm", "pause", "resume", "revoke"):
                    body = {} if verb == "revoke" else {"revision": plan["revision"]}
                    self.assertEqual(self.post(peer, route + "/" + verb, body, 404), {"error": "not_found"})
                self.post(peer, root + f"/tasks/{self.tasks[i].pk}/reminders", self.data, 404)
            for suffix in ("/reminders", "/reminders/inbox"):
                self.assertEqual(peer.get(self.root[i] + suffix).status_code, 404)
                self.assertNotIn(self.tasks[i].title, str(peer.get(self.root[1-i] + suffix).json()))
        client = Client()
        self.assertEqual(client.get(self.root[0] + "/reminders/inbox").status_code, 401)
        self.clients[0].defaults.pop("HTTP_X_CSRFTOKEN")
        self.post(self.clients[0], self.root[0] + f"/tasks/{self.tasks[0].pk}/reminders", self.data, 403)

    def test_task_completion_deletion_and_owner_scope_change(self):
        plan = self.action(self.create(), "confirm")
        owner = self.spaces[0].owner
        owner.is_active = False
        owner.save(update_fields=["is_active"])
        self.assertFalse(deliver(plan["id"]))
        owner.is_active = True
        owner.save(update_fields=["is_active"])
        task = self.tasks[0]
        PersonalTask.objects.filter(pk=task.pk).update(space=self.spaces[1])
        self.assertFalse(deliver(plan["id"]))
        for c, root in zip(self.clients, self.root):
            self.assertEqual(c.get(root + "/reminders/" + plan["id"]).status_code, 404)
        PersonalTask.objects.filter(pk=task.pk).update(space=self.spaces[0])
        self.assertEqual(deliver_due(), 1)
        self.post(self.clients[0], self.root[0] + f"/tasks/{task.pk}/complete", {}, 200)
        self.clock.now.return_value += timedelta(minutes=30)
        self.assertFalse(deliver(plan["id"]))
        self.assertEqual(self.clients[0].get(self.root[0] + "/reminders/" + plan["id"]).json()["state"], "task_done")
        self.post(self.clients[0], self.root[0] + f"/tasks/{task.pk}/forget", {}, 200)
        self.assertEqual((TaskReminder.objects.count(), ReminderNotice.objects.count()), (0, 0))
        self.assertTrue(AuditEvent.objects.filter(action="reminder.deliver", reminder_ref=plan["id"]).exists())

    def test_invalid_scope_limits_replay_and_database_constraints(self):
        for changes in ({"maxRuns": "0"}, {"maxRuns": "101"}, {"intervalMinutes": "0"}, {"intervalMinutes": "43201"},
                        {"firstAt": "2030-01-01"}, {"expiresAt": self.t.isoformat()}, {"recipient": "peer"},
                        {"action": "component"}, {"requestId": "bad"}):
            with self.subTest(changes=changes):
                self.create(status=400, **changes)
        self.create()
        self.create(status=409, maxRuns="3")
        other = PersonalTask.objects.create(space=self.spaces[0], title="synthetic other")
        self.post(self.clients[0], self.root[0] + f"/tasks/{other.pk}/reminders", self.data, 409)
        for updates in ({"used": 3}, {"max_runs": 0}, {"state": "other"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                TaskReminder.objects.update(**updates)

    def test_delivery_budget_and_state_rollback_with_audit(self):
        draft = self.create()
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic audit")):
            with self.assertRaises(IntegrityError):
                self.action(draft, "confirm")
        self.assertEqual(TaskReminder.objects.get().state, "draft")
        self.action(draft, "confirm")
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic audit")):
            with self.assertRaises(IntegrityError):
                deliver_due()
        self.assertEqual((TaskReminder.objects.get().used, ReminderNotice.objects.count()), (0, 0))
        self.assertEqual([deliver_due(), deliver_due()], [1, 0])
