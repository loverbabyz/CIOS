import hashlib
import io
import json
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import wasmtime
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import (AuditEvent, ComponentVersion, Execution, InvocationPermit, Membership,
                     ReadGrant, Resource, SharedWorkspace)
from .runtime import run_module
from .tests import provision
from .wasm_worker import compile_module, evaluate

FIXTURE = Path(__file__).resolve().parents[1] / "components" / "line-count"
MANIFEST = FIXTURE / "manifest.json"
MODULE = FIXTURE / "module.wat"


def admin(action, *args):
    call_command("component", action, *map(str, args), stdout=io.StringIO())


@override_settings(ALLOWED_HOSTS=["testserver"])
class ComponentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = provision("synthetic-alice")
        cls.b = provision("synthetic-bob")
        admin("register", MANIFEST, MODULE)
        cls.component = ComponentVersion.objects.get()
        cls.note = Resource.objects.create(space=cls.a, text="合成\n两行")

    def setUp(self):
        self.alice = self.client
        self.bob = Client()
        self.alice.force_login(self.a.owner)
        self.bob.force_login(self.b.owner)

    def allow(self, space):
        admin("allow", self.component.pk, space.owner.username)

    def invoke(self, client=None, space=None, resource=None, key=None):
        space = space or self.a
        url = f"/api/spaces/{space.pk}/components/{self.component.pk}/runs"
        return (client or self.alice).post(url, {"resource": str(resource or self.note.pk),
                                                "requestId": str(key or uuid.uuid4())},
                                          content_type="application/json")

    def test_registry_retries_and_rejects_replacement_or_broader_authority(self):
        admin("register", MANIFEST, MODULE)
        self.assertEqual(ComponentVersion.objects.count(), 1)
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "version.wat"
            other.write_text('(module (memory (export "memory") 1 2) '
                             '(func (export "run") (param i32) (result i32) i32.const 7))')
            with self.assertRaises(CommandError):
                admin("register", MANIFEST, other)
            altered = json.loads(MANIFEST.read_text())
            altered["spec"]["execution"]["network"] = "allow"
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps(altered))
            with self.assertRaises(CommandError):
                admin("register", manifest, MODULE)
        self.assertEqual(bytes(ComponentVersion.objects.get().wasm), bytes(wasmtime.wat2wasm(MODULE.read_text())))

    def test_host_interfaces_and_excess_memory_are_rejected(self):
        for interface in ("path_open", "sock_open", "environ_get"):
            module = f'(module (import "wasi_snapshot_preview1" "{interface}" (func)) ' \
                     '(memory (export "memory") 1 2) (func (export "run") (param i32) (result i32) i32.const 0))'
            with self.subTest(interface=interface), self.assertRaises(ValueError):
                compile_module(bytes(wasmtime.wat2wasm(module)))
        oversized = MODULE.read_text().replace('1 2)', '1 4)')
        with self.assertRaises(ValueError):
            compile_module(bytes(wasmtime.wat2wasm(oversized)))

    def test_instances_have_separate_memory_and_bounded_growth(self):
        memory = '(module (memory (export "memory") 1 2) '
        def calc(body):
            return bytes(wasmtime.wat2wasm(memory + '(func (export "run") (param i32) (result i32) ' + body + '))'))
        binary = calc('(i32.load8_u (i32.const 50000)) (i32.store8 (i32.const 50000) (i32.const 7))')
        self.assertEqual([evaluate(binary, "fixture") for _ in range(2)], [0, 0])
        self.assertEqual(evaluate(calc('(memory.grow (i32.const 2))'), "fixture"), -1)

    def test_private_data_and_invocation_are_separate(self):
        self.assertEqual(self.alice.get("/api/components").json(), {"components": []})
        self.assertEqual(self.invoke().status_code, 404)
        self.allow(self.b)
        g = SharedWorkspace.objects.create(name="synthetic household", owner=self.a.owner)
        now = timezone.now()
        m1, m2 = [Membership.objects.create(workspace=g, user=s.owner, accepted_at=now)
                  for s in (self.a, self.b)]
        grant = ReadGrant.objects.create(issuer=m1, recipient=m2, resource=self.note, expires_at=now+timedelta(days=1))
        self.assertEqual(self.bob.get(f"/api/groups/{g.pk}/grants/{grant.pk}").status_code, 200)
        for scope in (self.a, self.b):
            self.assertEqual(self.invoke(self.bob, scope).status_code, 404)
        self.assertFalse(Execution.objects.exists())
        self.assertEqual(self.invoke(Client()).status_code, 401)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.b.owner)
        self.assertEqual(self.invoke(protected, self.b).status_code, 403)

    def test_real_run_idempotency_artifact_and_audit(self):
        self.allow(self.a)
        key = uuid.uuid4()
        response = self.invoke(key=key)
        self.assertEqual(response.status_code, 201)
        job = response.json()
        self.assertEqual(job["status"], "succeeded", job)
        run = Execution.objects.get(pk=job["id"])
        self.assertEqual(json.loads(run.artifact.text), {"value": 2})
        self.assertEqual(run.artifact.space_id, self.a.pk)
        self.assertEqual(self.invoke(key=key).json(), job)
        other = Resource.objects.create(space=self.a, text="synthetic second")
        self.assertEqual(self.invoke(resource=other.pk, key=key).status_code, 409)
        for space in (self.a, self.b):
            self.assertEqual(self.bob.get(f"/api/spaces/{space.pk}/runs/{run.pk}").status_code, 404)
            self.assertEqual(self.bob.get(f"/api/spaces/{space.pk}/resources/{run.artifact_id}").status_code, 404)
        events = AuditEvent.objects.filter(run_ref=run.pk, actor=self.a.owner, component_ref=self.component.pk)
        self.assertTrue(events.filter(action="run.start", resource_ref=self.note.pk).exists())
        self.assertTrue(events.filter(action="run.finish", resource_ref=run.artifact_id).exists())
        self.assertEqual(Execution.objects.count(), 1)

    def test_deleted_source_hides_descendants_and_cancels_inflight_output(self):
        self.allow(self.a)
        first = self.invoke().json()
        second = self.invoke(resource=first["artifact"]).json()
        self.assertEqual(second["status"], "succeeded")
        private = f"/api/spaces/{self.a.pk}"
        def delete_during_run(component, text, authorized):
            self.assertTrue(authorized())
            deleted = self.alice.post(f"{private}/resources/{self.note.pk}/delete", {}, content_type="application/json")
            self.assertEqual(deleted.status_code, 200)
            self.assertFalse(authorized())
            return {"value": 2}
        with patch("cios.execution.run_module", side_effect=delete_during_run):
            result = self.invoke().json()
        self.assertEqual((result["status"], result["error"], result["artifact"]), ("cancelled", "ACCESS_REVOKED", None))
        for artifact in (first["artifact"], second["artifact"]):
            self.assertEqual(self.alice.get(f"{private}/resources/{artifact}").status_code, 404)
            self.assertEqual(self.invoke(resource=artifact).status_code, 404)
        self.assertFalse(Resource.objects.exclude(text="").exists())
        self.assertEqual(self.alice.get(f"{private}/runs/{first['id']}").json()["status"], "succeeded")

    def test_permission_revoked_during_work_discards_result_after_regrant(self):
        self.allow(self.a)
        def during_run(component, text, authorized):
            self.assertTrue(authorized())
            admin("revoke", component.pk, self.a.owner.username)
            self.allow(self.a)
            self.assertFalse(authorized())
            return {"value": 2}
        with patch("cios.execution.run_module", side_effect=during_run):
            job = self.invoke().json()
        self.assertEqual((job["status"], job["error"], job["artifact"]), ("cancelled", "ACCESS_REVOKED", None))
        self.assertEqual(Resource.objects.count(), 1)
        self.assertEqual(InvocationPermit.objects.filter(revoked_at=None).count(), 1)

    def test_digest_mismatch_fails_closed(self):
        self.allow(self.a)
        ComponentVersion.objects.update(digest="0" * 64)
        job = self.invoke().json()
        self.assertEqual((job["error"], job["artifact"]), ("INTEGRITY_FAILURE", None))

    def test_instruction_and_wall_limits(self):
        binary = bytes(wasmtime.wat2wasm('(module (memory (export "memory") 1 2) '
            '(func (export "run") (param i32) (result i32) (loop $again (br $again)) i32.const 0))'))
        self.component.wasm = binary
        self.component.digest = hashlib.sha256(binary).hexdigest()
        self.assertEqual(run_module(self.component, "", lambda: True), {"error": "FUEL_EXHAUSTED"})
        with patch("cios.runtime.TIMEOUT", 0.001):
            self.assertEqual(run_module(self.component, "", lambda: True), {"error": "TIMEOUT"})

    def test_expired_incomplete_run_is_closed_and_not_reexecuted(self):
        self.allow(self.a)
        key = uuid.uuid4()
        old = Execution.objects.create(space=self.a, request_key=key, source=self.note,
                                       permit=InvocationPermit.objects.get(), deadline=timezone.now())
        response = self.invoke(key=key)
        self.assertEqual(response.json()["error"], "TIMEOUT")
        self.assertEqual(response.json()["id"], str(old.pk))
        self.assertTrue(AuditEvent.objects.filter(action="run.expire", run_ref=old.pk).exists())

    def test_final_audit_failure_rolls_back_artifact(self):
        self.allow(self.a)
        create = AuditEvent.objects.create

        def record(**values):
            if values["action"] == "run.finish":
                raise IntegrityError("synthetic audit failure")
            return create(**values)

        with patch.object(AuditEvent.objects, "create", side_effect=record):
            with self.assertRaises(IntegrityError):
                self.invoke()
        self.assertIsNone(Execution.objects.get().artifact_id)
        self.assertEqual(Resource.objects.count(), 1)

    def test_concurrent_capacity_is_bounded_before_dispatch(self):
        self.allow(self.a)
        permit = InvocationPermit.objects.get()
        for _ in range(4):
            Execution.objects.create(space=self.a, request_key=uuid.uuid4(), source=self.note,
                                     permit=permit, deadline=timezone.now() + timedelta(seconds=10))
        self.assertEqual(self.invoke().status_code, 429)
        self.assertEqual(Execution.objects.count(), 4)
