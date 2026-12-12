import base64
import hashlib
import json
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase, override_settings
from . import dkra
from .file_evidence import file_evidence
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

    def test_scan_failure_precedes_pool_rule_and_keeps_source_lines(self):
        source = Path(self.dir.name) / "input.log"
        stamp = "[2030-01-02 13:05:06.789]-[DEBUG]: "
        failed = stamp + "scan(handler:) [10] [BK] scan failed, prefer identifier on next connect"
        timeout = stamp + "toErrorCode(error:) [11] [BK] BKError: internalError(underlyingError: BKScanner.BKError.timeout)"
        source.write_text("\n".join(["unrelated text: " + failed, "", failed, timeout, failed]))
        pool = {"candidates": [{"id": "DKRA-IOS-001", "first_abnormal": "L4"}],
                "events": [{"raw_log_ref": "L4"}]}
        result = file_evidence(source, {"line_count": 5, "sessions": [pool]})
        self.assertEqual((result["first"]["line"], result["first"]["time"], result["first"]["count"]),
                         (3, "2030-01-02 13:05:06.789", 2))
        self.assertEqual(result["observations"][1]["detail"], "BKScanner.BKError.timeout")

    def test_ownership_in_both_directions(self):
        for actor, other in ((self.a, self.b), (self.b, self.a)):
            self.client.force_login(actor.owner)
            for suffix in ("", "/access", "/" + self.data["requestId"]):
                r = self.client.get(self.route(other) + suffix)
                self.assertEqual((r.status_code, r.json()), (404, {"error": "not_found"}))
                self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).actor, actor.owner)
            r = self.client.post(self.route(other), self.data, content_type="application/json")
            self.assertEqual(r.status_code, 404)
            self.assertTrue(AuditEvent.objects.filter(actor=actor.owner, space_ref=other.pk, action="file.diagnose", status=404).exists())
        self.assertEqual(self.client.post(self.route(self.b), self.data, content_type="application/json").status_code, 403)

    def test_report_access_tracks_permit_and_private_history_independently(self):
        from django.utils import timezone
        url = self.route(self.a)
        self.assertEqual(self.client.get(url + "/access").json(), {"canAnalyze": True, "hasReports": False})
        output = {"state": "complete", "digest": hashlib.sha256(b"[BK] synthetic").hexdigest(),
                  "events": 1, "sessions": 1, "rules": [], "evidence": {"lines": 1, "first": None, "observations": []},
                  "html": "<!doctype html><article><p>synthetic</p></article>"}
        with patch("cios.dkra.checked_wheel", return_value=b"fixture"), patch("cios.runtime.supervise", return_value=output):
            self.assertEqual(self.client.post(url, self.data, content_type="application/json").status_code, 201)
        InvocationPermit.objects.filter(user=self.a.owner).update(revoked_at=timezone.now())
        self.assertEqual(self.client.get(url + "/access").json(), {"canAnalyze": False, "hasReports": True})
        self.assertEqual(self.client.get(url + "/" + self.data["requestId"]).status_code, 200)
        self.assertEqual(self.client.post(url, self.data, content_type="application/json").status_code, 403)
        self.client.force_login(self.b.owner)
        self.assertEqual(self.client.get(self.route(self.b) + "/access").json(), {"canAnalyze": False, "hasReports": False})

    def test_prior_report_must_be_private_and_same_bytes(self):
        key = str(uuid.uuid4())
        request = {**self.data,"priorReportId":key}
        for space, expected in ((self.b,404),(self.a,200)):
            directory = Path(self.dir.name)/"file-reports"/str(space.pk)/key
            directory.mkdir(parents=True)
            (directory/"summary.json").write_text(json.dumps({"attemptCount":1,"digest":"0"*64}))
            response = self.client.post(self.route(self.a),request,content_type="application/json")
            self.assertEqual(response.status_code,expected)
            if expected==404:
                self.assertEqual(response.json(),{"error":"not_found"})
            else:
                self.assertEqual(response.json()["error"],"DIFFERENT_INPUT")

    def test_irrelevant_file_and_replay(self):
        url = self.route(self.a)
        self.assertEqual(self.client.post(url, {**self.data, "requestId": 3}, content_type="application/json").status_code, 400)
        result = self.client.post(url, {**self.data, "data": "YWJj"}, content_type="application/json")
        self.assertEqual(result.json()["state"], "unmatched")
        output = {"state": "complete", "digest": hashlib.sha256(b"[BK] synthetic").hexdigest(),
                  "events": 1, "sessions": 1, "rules": [], "evidence": {"lines": 1, "first": None, "observations": []},
                  "html": "<!doctype html><article><p>fixture</p></article>"}
        with patch("cios.dkra.checked_wheel", return_value=b"fixture"), patch("cios.runtime.supervise", return_value=output) as run:
            for code in (201, 200):
                self.assertEqual(self.client.post(url, self.data, content_type="application/json").status_code, code)
            self.assertEqual(run.call_count, 1)
        self.assertFalse(Mission.objects.exists())
        self.assertEqual(len(self.client.get(url).json()["reports"]), 1)
        self.client.force_login(self.b.owner)
        self.assertEqual(self.client.get(self.route(self.b)).json()["reports"], [])
        self.assertEqual(self.client.get(url+"/"+self.data["requestId"]).status_code, 404)
