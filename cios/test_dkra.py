import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings

from . import dkra, dkra_worker
from .models import AuditEvent, ComponentVersion, Execution, InvocationPermit, Resource
from .test_execution import MANIFEST, MODULE, admin
from .tests import provision


class AdapterPolicyTests(TestCase):
    def setUp(self):
        self.manifest = json.loads(dkra.MANIFEST_PATH.read_text())
        self.component = SimpleNamespace(manifest=self.manifest, digest=self.manifest["spec"]["packageSha256"])
        self.native_manifest = dkra.MANIFEST_PATH

    def test_local_registry_denies_native(self):
        with self.assertRaises(CommandError):
            admin("register", self.native_manifest, MODULE)
        self.assertFalse(ComponentVersion.objects.exists())

    @override_settings(CIOS_TRUST_DOMAIN="enterprise")
    def test_enterprise_registry_pins_profile_and_package(self):
        with self.assertRaises(CommandError):
            admin("register", self.native_manifest, MODULE)
        with self.assertRaises(CommandError):
            admin("register", MANIFEST, MODULE)
        self.assertFalse(ComponentVersion.objects.exists())

    def test_reviewed_profiles_bind_version_permissions_and_digest(self):
        current = json.loads(dkra.MANIFESTS["0.5.0"].read_text())
        self.assertEqual(dkra.reviewed_manifest(current), current)
        current["spec"]["packageSha256"] = self.component.digest
        self.assertIsNone(dkra.reviewed_manifest(current))
        for version in (None, {}, "../../manifest", "0.5.1"):
            self.assertIsNone(dkra.reviewed_manifest({"metadata": {"version": version}}))
        current = json.loads(dkra.MANIFESTS["0.5.0"].read_text())
        current["spec"]["execution"]["inheritSecrets"] = 0
        self.assertIsNone(dkra.reviewed_manifest(current))

    @override_settings(CIOS_TRUST_DOMAIN="enterprise", CIOS_DKRA_WHEEL=None)
    def test_missing_package_or_changed_bytes_never_launch(self):
        def unexpected(*args):
            self.fail("A worker was launched")
        with patch("cios.dkra.sys.platform", "darwin"):
            self.assertEqual(dkra.run(self.component, "fixture", lambda: True, unexpected),
                             {"error": "PACKAGE_UNAVAILABLE"})
            with override_settings(CIOS_DKRA_WHEEL=str(MODULE)):
                self.assertEqual(dkra.run(self.component, "fixture", lambda: True, unexpected),
                                 {"error": "INTEGRITY_FAILURE"})

    def test_native_worker_requires_supported_domain_and_platform(self):
        with override_settings(CIOS_TRUST_DOMAIN="local"):
            self.assertEqual(dkra.run(self.component, "fixture", None, None), {"error": "PROFILE_UNAVAILABLE"})
        with override_settings(CIOS_TRUST_DOMAIN="enterprise"), patch("cios.dkra.sys.platform", "linux"):
            self.assertEqual(dkra.run(self.component, "fixture", None, None), {"error": "PROFILE_UNAVAILABLE"})

    def test_isolation_unavailable_stops_before_component_load(self):
        with patch.object(dkra_worker, "resource") as limits, patch.object(
                dkra_worker, "confine", side_effect=RuntimeError("disabled")):
            self.assertEqual(dkra_worker.main(), {"error": "ISOLATION_UNAVAILABLE"})
            self.assertEqual(limits.setrlimit.call_count, 2)

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_other_domain_version_is_not_discoverable_or_runnable(self):
        space = provision("synthetic-domain-check")
        self.client.force_login(space.owner)
        row = ComponentVersion.objects.create(name="digital-key", version="0.2.0",
            manifest=self.manifest, wasm=b"", digest=self.component.digest)
        InvocationPermit.objects.create(component=row, user=space.owner)
        self.assertEqual(self.client.get("/api/components").json(), {"components": []})
        item = self.client.post(f"/api/spaces/{space.pk}/resources", {"text": "fixture"},
                                content_type="application/json").json()["id"]
        response = self.client.post(f"/api/spaces/{space.pk}/components/{row.pk}/runs", {
            "resource": item, "requestId": "d7d0cd41-5818-4c68-b850-ba75ca63a85d"}, content_type="application/json")
        self.assertEqual(response.status_code, 404)


@override_settings(CIOS_TRUST_DOMAIN="enterprise", ALLOWED_HOSTS=["testserver"])
class SyntheticDiagnosticInputTests(TestCase):
    def setUp(self):
        self.spaces = [provision("synthetic-ble-" + n) for n in ("first", "second")]
        self.clients = [Client(enforce_csrf_checks=True) for _ in self.spaces]
        manifest = json.loads(dkra.MANIFESTS["0.5.0"].read_text())
        self.component = ComponentVersion.objects.create(name=manifest["metadata"]["id"], version="0.5.0",
            manifest=manifest, digest=manifest["spec"]["packageSha256"], wasm=b"")
        for c, space in zip(self.clients, self.spaces):
            c.force_login(space.owner)
            c.defaults["HTTP_X_CSRFTOKEN"] = c.get("/api/session").json()["csrfToken"]
        self.args = {"example": "synthetic-ble", "requestId": str(uuid4())}

    def invoke(self, caller, owner, data, status=404):
        path = f"/api/spaces/{self.spaces[owner].pk}/components/{self.component.pk}/runs"
        response = self.clients[caller].post(path, data, content_type="application/json")
        self.assertEqual(response.status_code, status, response.content)
        event = AuditEvent.objects.get(pk=response["X-Audit-ID"])
        self.assertEqual((event.status, event.actor, event.space_ref), (status, self.spaces[caller].owner, self.spaces[owner].pk))
        if status == 404:
            self.assertEqual(response.json(), {"error": "not_found"})
        return response.json()

    def test_example_needs_current_version_permission_and_own_space_before_any_write(self):
        for i in range(2):
            self.invoke(i, i, self.args)
            InvocationPermit.objects.create(user=self.spaces[i].owner, component=self.component)
            self.invoke(i, 1-i, self.args)
            self.invoke(i, i, dict(self.args, example="unknown"), 400)
            self.invoke(i, i, dict(self.args, resource=str(uuid4())), 400)
        with override_settings(CIOS_TRUST_DOMAIN="local"):
            self.invoke(0, 0, self.args)
        self.assertFalse(Resource.objects.exists())
        self.assertFalse(Execution.objects.exists())

    @patch("cios.execution.run_module", return_value={"schema": "cios.dkra-summary/v1"})
    def test_example_reuses_live_private_input_and_fences_old_requests(self, execute):
        InvocationPermit.objects.create(user=self.spaces[0].owner, component=self.component)
        original = self.invoke(0, 0, self.args, 201)
        self.assertEqual(self.invoke(0, 0, self.args, 200), original)
        second = self.invoke(0, 0, dict(self.args, requestId=str(uuid4())), 201)
        self.assertEqual(original["input"], second["input"])
        self.assertNotEqual(original["artifact"], second["artifact"])
        self.assertEqual(execute.call_count, 2)
        source = Resource.objects.get(pk=original["input"])
        self.assertEqual(source.text, (dkra.MANIFEST_PATH.parent / "example.jsonl").read_text())
        self.clients[0].post(f"/api/spaces/{self.spaces[0].pk}/resources/{source.pk}/delete", {}, content_type="application/json")
        self.invoke(0, 0, self.args, 409)
        renewed = self.invoke(0, 0, dict(self.args, requestId=str(uuid4())), 201)
        self.assertNotEqual(renewed["input"], original["input"])
        admin("revoke", self.component.pk, self.spaces[0].owner.username)
        self.invoke(0, 0, dict(self.args, requestId=renewed["requestId"]))
