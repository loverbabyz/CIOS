import io
import json
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings

from .models import AuditEvent, ComponentRelease, ComponentVersion, Execution, InvocationPermit, Resource
from cios_app.components.releases import compatible
from .test_execution import FIXTURE, admin
from .tests import provision
from .wasm_worker import evaluate


def release(*args):
    output = io.StringIO()
    call_command("release", *map(str, args), stdout=output)
    return json.loads(output.getvalue())


@override_settings(ALLOWED_HOSTS=["testserver"])
class ReleaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a, cls.b = [provision("synthetic-release-" + n) for n in ("alice", "bob")]
        for folder in (FIXTURE, FIXTURE / "1.1.0"):
            admin("register", folder / "manifest.json", folder / "module.wat")
        cls.old, cls.new = ComponentVersion.objects.order_by("version")
        cls.notes = [Resource.objects.create(space=s, text="甲\r乙\r\n丙") for s in (cls.a, cls.b)]

    def setUp(self):
        self.alice, self.bob = self.client, Client()
        self.alice.force_login(self.a.owner)
        self.bob.force_login(self.b.owner)

    def permit(self, item, person, action="allow"):
        admin(action, item.pk, person.owner.username)

    def run_as(self, client=None, space=None, note=None, key=None, name="synthetic-lines", fixed=None):
        route = f"components/{fixed.pk}" if fixed else f"releases/{name}"
        return (client or self.alice).post(f"/api/spaces/{(space or self.a).pk}/{route}/runs",
                    {"resource": str((note or self.notes[0]).pk), "requestId": str(key or uuid.uuid4())},
                    content_type="application/json")

    def test_release_choice_and_version_permission_are_independent(self):
        self.permit(self.old, self.a)
        self.permit(self.new, self.b)
        self.assertEqual(self.alice.get("/api/releases").json(), {"releases": []})
        first = release("publish", self.old.pk, "--expect", 0)
        self.assertEqual(self.alice.get("/api/releases").json(), {"releases": [first]})
        self.assertEqual(self.bob.get("/api/releases").json(), {"releases": []})
        second = release("publish", self.new.pk, "--expect", 1)
        self.assertEqual(self.bob.get("/api/releases").json(), {"releases": [second]})
        self.assertEqual(self.alice.get("/api/releases").json(), {"releases": []})
        denied = self.run_as()
        self.assertEqual((denied.status_code, denied.content), (404, self.run_as(name="synthetic-absent").content))
        event = AuditEvent.objects.get(pk=denied["X-Audit-ID"])
        self.assertEqual((event.component_ref, str(event.item_ref), event.actor),
                         (self.new.pk, second["id"], self.a.owner))
        for space, note in ((self.b, self.notes[0]), (self.a, self.notes[0]), (self.a, self.notes[1])):
            attempt = self.run_as(self.bob, space, note)
            self.assertEqual((attempt.status_code, attempt.json()), (404, {"error": "not_found"}))
        self.assertEqual(self.run_as(Client()).status_code, 401)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.b.owner)
        self.assertEqual(self.run_as(protected, self.b, self.notes[1]).status_code, 403)
        self.assertFalse(Execution.objects.exists())
        self.assertEqual(self.run_as(fixed=self.old).json()["version"], "1.0.0")

    def test_retries_follow_original_release_through_upgrade_and_rollback(self):
        for item in (self.old, self.new):
            self.permit(item, self.a)
        key = uuid.uuid4()
        first = release("publish", self.old.pk, "--expect", 0)
        original = self.run_as(key=key).json()
        self.assertEqual((original["release"], original["sha256"]), (first["id"], self.old.digest))
        second = release("publish", self.new.pk, "--expect", 1)
        replay = self.run_as(key=key)
        self.assertEqual((replay.status_code, replay.json()), (200, original))
        update = self.run_as().json()
        self.assertEqual((update["release"], update["component"]), (second["id"], str(self.new.pk)))
        restored = release("rollback", self.old.name, "--to", 1, "--expect", 2)
        latest = self.run_as().json()
        self.assertEqual((restored["restoredFrom"], latest["release"]), (first["id"], restored["id"]))
        self.assertEqual([json.loads(Resource.objects.get(pk=r["artifact"]).text)["value"]
                          for r in (original, update, latest)], [2, 3, 2])
        self.assertEqual(self.run_as(key=key, fixed=self.old).status_code, 409)
        keys = [r["id"] for r in release("history", self.old.name)]
        self.assertEqual(keys, [first["id"], second["id"], restored["id"]])
        self.assertEqual(Execution.objects.count(), 3)
        event = AuditEvent.objects.get(action="release.rollback")
        self.assertEqual((str(event.item_ref), event.component_ref), (restored["id"], self.old.pk))

    def test_switch_during_execution_keeps_binding_and_revoked_permit_cannot_resume(self):
        self.permit(self.old, self.a)
        first = release("publish", self.old.pk, "--expect", 0)
        def switch(component, text, authorized):
            release("publish", self.new.pk, "--expect", 1)
            self.assertTrue(authorized())
            return {"value": 2}
        with patch("cios.execution.run_module", side_effect=switch):
            job = self.run_as().json()
        self.assertEqual((job["status"], job["release"]), ("succeeded", first["id"]))
        self.permit(self.old, self.a, "revoke")
        self.assertEqual(self.run_as(key=job["requestId"]).status_code, 404)
        self.permit(self.old, self.a)
        self.assertEqual(self.run_as(key=job["requestId"]).status_code, 409)
        self.assertEqual(Execution.objects.count(), 1)
        inspect = self.alice.get(f"/api/spaces/{self.a.pk}/runs/{job['id']}")
        self.assertEqual(inspect.json(), job)

    def test_conflict_incompatible_version_and_audit_failure_leave_channel_intact(self):
        release("publish", self.old.pk, "--expect", 0)
        with self.assertRaises(CommandError):
            release("publish", self.new.pk, "--expect", 0)
        with self.assertRaises(CommandError):
            release("rollback", self.old.name, "--to", 9, "--expect", 1)
        with self.assertRaises(CommandError):
            release("publish", self.old.pk, "--expect", 1)
        with tempfile.TemporaryDirectory() as tmp:
            for version, capability in (("2.0.0", "count-lines"), ("1.2.0", "other-counter")):
                manifest = json.loads((FIXTURE / "manifest.json").read_text())
                manifest["metadata"]["version"] = version
                manifest["spec"]["capabilities"][0]["id"] = capability
                path = Path(tmp) / "manifest.json"
                path.write_text(json.dumps(manifest))
                admin("register", path, FIXTURE / "module.wat")
                with self.assertRaises(CommandError):
                    release("publish", ComponentVersion.objects.get(version=version).pk, "--expect", 1)
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("synthetic audit")):
            with self.assertRaises(IntegrityError):
                release("publish", self.new.pk, "--expect", 1)
        self.assertEqual(ComponentRelease.objects.count(), 1)
        self.assertFalse(InvocationPermit.objects.exists())

    def test_compatibility_checks_domain_permissions_budget_and_schemas(self):
        for section, key, value in (("spec", "trustDomain", "enterprise"), ("spec", "adapter", "another/v1"),
                                    ("execution", "fuel", 2000), ("capability", "permissions", []),
                                    ("capability", "inputSchema", "other/v1"), ("capability", "outputSchema", "other/v1")):
            item = ComponentVersion.objects.get(pk=self.new.pk)
            spec = item.manifest["spec"]
            target = {"spec": spec, "execution": spec["execution"], "capability": spec["capabilities"][0]}[section]
            target[key] = value
            with self.subTest(key=key):
                self.assertFalse(compatible(self.old, item))

    def test_domain_scoped_release_and_versioned_line_endings(self):
        release("publish", self.old.pk, "--expect", 0)
        self.permit(self.old, self.a)
        with override_settings(CIOS_TRUST_DOMAIN="enterprise"):
            self.assertEqual(release("history", self.old.name), [])
            self.assertEqual(self.alice.get("/api/releases").json(), {"releases": []})
            self.assertEqual(self.run_as().status_code, 404)
            with self.assertRaises(CommandError):
                release("publish", self.new.pk, "--expect", 0)
        for text, count in (("", 0), ("单行", 1), ("a\n", 2), ("a\r\n", 2), ("甲\r乙", 2),
                            ("\r\r\n\n", 4), ("文" * 1999 + "\r", 2)):
            self.assertEqual(evaluate(bytes(self.new.wasm), text), count)
