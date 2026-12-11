import base64
import hashlib
import json
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase, override_settings
from . import dkra
from .models import AuditEvent, ComponentVersion, InvocationPermit, Mission
from .tests import provision


@override_settings(ENTERPRISE=True, ALLOWED_HOSTS=["testserver"])
class PrivateFileReports(TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.enterContext(override_settings(STATE_DIR=Path(self.dir.name)))
        self.a, self.b = (provision("synthetic-" + n) for n in ("a", "b"))
        self.client.force_login(self.a.owner)
        manifest = json.loads(dkra.MANIFESTS["0.5.0"].read_bytes())
        component = ComponentVersion.objects.create(name="digital-key-reliability", version="0.5.0",
                          manifest=manifest, digest=manifest["spec"]["packageSha256"])
        InvocationPermit.objects.create(component=component, user=self.a.owner)
        self.data = {"name": "case.log", "requestId": str(uuid.uuid4()),
                     "data": base64.b64encode(b"[BK] synthetic").decode()}

    def route(self, space):
        return f"/api/spaces/{space.pk}/file-reports"

    def test_ownership_in_both_directions(self):
        for actor, other in ((self.a, self.b), (self.b, self.a)):
            self.client.force_login(actor.owner)
            for suffix in ("", "/" + self.data["requestId"]):
                r = self.client.get(self.route(other) + suffix)
                self.assertEqual((r.status_code, r.json()), (404, {"error": "not_found"}))
            r = self.client.post(self.route(other), self.data, content_type="application/json")
            self.assertEqual(r.status_code, 404)
            self.assertTrue(AuditEvent.objects.filter(actor=actor.owner, space_ref=other.pk, action="file.diagnose", status=404).exists())
        self.assertEqual(self.client.post(self.route(self.b), self.data, content_type="application/json").status_code, 403)

    def test_irrelevant_file_and_replay(self):
        url = self.route(self.a)
        self.assertEqual(self.client.post(url, {**self.data, "requestId": 3}, content_type="application/json").status_code, 400)
        result = self.client.post(url, {**self.data, "data": "YWJj"}, content_type="application/json")
        self.assertEqual(result.json()["state"], "unmatched")
        output = {"state": "complete", "digest": hashlib.sha256(b"[BK] synthetic").hexdigest(),
                  "events": 1, "sessions": 1, "rules": [], "html": "<!doctype html><p>fixture</p>"}
        with patch("cios.dkra.checked_wheel", return_value=b"fixture"), patch("cios.runtime.supervise", return_value=output) as run:
            for code in (201, 200):
                self.assertEqual(self.client.post(url, self.data, content_type="application/json").status_code, code)
            self.assertEqual(run.call_count, 1)
        self.assertFalse(Mission.objects.exists())
        self.assertEqual(len(self.client.get(url).json()["reports"]), 1)
        self.client.force_login(self.b.owner)
        self.assertEqual(self.client.get(self.route(self.b)).json()["reports"], [])
        self.assertEqual(self.client.get(url+"/"+self.data["requestId"]).status_code, 404)
