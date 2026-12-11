from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json

from django.test import TestCase, override_settings
from django.utils import timezone

from cios import dkra
from cios.models import AuditEvent, ComponentVersion, InvocationPermit
from cios.scenario_replay import scan
from cios.tests import provision
from cios.test_file_scenarios import source
from cios_app.diagnostics import scene_catalog


@override_settings(ENTERPRISE=True, ALLOWED_HOSTS=["testserver"])
class FlowDrafts(TestCase):
    stamp = "2030-01-01 12:34:56.100 I Fixture: "

    def setUp(self):
        self.a, self.b = [provision("flow-"+suffix) for suffix in ("a","b")]
        manifest = json.loads(dkra.MANIFESTS["0.5.0"].read_bytes())
        component = ComponentVersion.objects.create(name="digital-key-reliability", version="0.5.0",
            manifest=manifest,digest=manifest["spec"]["packageSha256"])
        for space in (self.a,self.b):
            InvocationPermit.objects.create(component=component,user=space.owner)
        self.client.force_login(self.a.owner)
        self.events = ["onBegin","onChecked","onDone","onPause","onStop","cancelTask"]
        self.sample = "\n".join(self.stamp+s for s in ("onBegin result:true","ignored","onChecked result:0","onDone"))
        self.body = dict(id=str(uuid4()),revision=0,name="合成核验",version="fixture",sampleKind="synthetic",
            sampleName="normal.txt",sample=source("",self.sample)["data"],
            sources=[source("Fixture.kt","\n".join('Log.i(TAG,"'+s+'")' for s in self.events))])
        self.route = f"/api/spaces/{self.a.pk}/file-scenarios"
        model = patch("cios.local_model.selected")
        route = model.start().return_value
        route.dsh=False
        route.name="fixture"
        route.infer.return_value={}
        self.addCleanup(model.stop)

    def post(self, route, body):
        return self.client.post(route,body,content_type="application/json")

    def create(self):
        r=self.post(self.route+"/extract",self.body)
        self.assertEqual(r.status_code,201,r.content)
        return r.json()

    def test_draft_requires_evidence_and_confirmation_then_replays_all_lines(self):
        draft=self.create()
        self.assertEqual([r["first"] for r in draft["candidates"]],[1,3,4,None,None,None])
        self.assertFalse(any(s["id"]==self.body["id"] for s in scene_catalog.catalog(self.a)))
        route=self.route+"/drafts/"+draft["draftId"]
        roles={r["event"]:r["role"] for r in draft["candidates"]}
        invalid=self.post(route,dict(decision="confirm",roles={**roles,"onStop":"step"}))
        self.assertIn("issue",invalid.json())
        stale=self.create()
        self.assertEqual(self.post(route,dict(decision="confirm",roles=roles)).json()["revision"],1)
        response=self.post(self.route+"/drafts/"+stale["draftId"],dict(decision="confirm",roles=roles))
        self.assertEqual(response.status_code,409)
        self.assertTrue(self.post(self.route+"/drafts/"+stale["draftId"],{"decision":"discard"}).json()["discarded"])
        flow=next(s for s in scene_catalog.catalog(self.a) if s["id"]==self.body["id"])
        events=["onPause code:71","onStop code:99","cancelTask res:0","onBegin result:true","onChecked result:0",
                *(["onPause"]*40),"onStop code:88","onBegin result:true","onChecked result:0","cancelTask enter",
                "cancelTask res:0","onBegin result:false","onDone"]
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/"attempts.txt"
            file.write_text("\n".join(self.stamp+e for e in events))
            report=scan(file,[flow])[flow["id"]]["$attempts"]
        runs=report["runs"]
        self.assertEqual(report["total"],4)
        self.assertTrue(runs[0]["partial"])
        self.assertEqual([r["outcome"] for r in runs],["stop","stop","next-start","complete"])
        self.assertEqual(runs[1]["deviation"]["point"]["line"],6)
        self.assertEqual(runs[1]["terminal"]["line"],46)
        self.assertEqual(runs[2]["cancelResult"]["result"],"0")
        self.assertEqual(runs[3]["deviation"]["reason"],"result")

    def test_foreign_space_is_opaque_and_permit_required(self):
        d=self.create()
        for own,other in ((self.b,self.a),(self.a,self.b)):
            self.client.force_login(own.owner)
            for target in ("file-scenarios/extract","file-scenarios/drafts/"+d["draftId"],"file-reports"):
                r=self.post(f"/api/spaces/{other.pk}/"+target,{})
                self.assertEqual((r.status_code,r.json()),(404,{"error":"not_found"}))
                self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).actor,own.owner)
        self.client.force_login(self.b.owner)
        r=self.post(f"/api/spaces/{self.b.pk}/file-scenarios/drafts/"+d["draftId"],{"decision":"discard"})
        self.assertEqual(r.status_code,404)
        self.client.force_login(self.a.owner)
        InvocationPermit.objects.filter(user=self.a.owner).update(revoked_at=timezone.now())
        self.assertEqual(self.post(self.route+"/drafts/"+d["draftId"],{"decision":"discard"}).status_code,403)

    def test_rejects_faulty_samples_or_unsupported_sources(self):
        for sample in (self.sample+"\n"+self.stamp+"onStop",self.sample.replace(self.stamp,""),self.sample.replace("result:true","result:false")):
            r=self.post(self.route+"/extract",{**self.body,"sample":source("",sample)["data"]})
            self.assertIn("issue",r.json())
        self.assertEqual(self.client.get(self.route).json()["drafts"],[])
