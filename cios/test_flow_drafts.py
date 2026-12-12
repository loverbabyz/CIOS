from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json

from django.test import SimpleTestCase, TestCase, override_settings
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
            for target in ("file-scenarios/extract","file-scenarios/drafts/"+d["draftId"],
                           "file-scenarios/drafts/"+d["draftId"]+"/check","file-reports"):
                r=self.post(f"/api/spaces/{other.pk}/"+target,{})
                self.assertEqual((r.status_code,r.json()),(404,{"error":"not_found"}))
                self.assertEqual(AuditEvent.objects.get(pk=r["X-Audit-ID"]).actor,own.owner)
        self.client.force_login(self.b.owner)
        r=self.post(f"/api/spaces/{self.b.pk}/file-scenarios/drafts/"+d["draftId"],{"decision":"discard"})
        self.assertEqual(r.status_code,404)
        self.client.force_login(self.a.owner)
        InvocationPermit.objects.filter(user=self.a.owner).update(revoked_at=timezone.now())
        self.assertEqual(self.post(self.route+"/drafts/"+d["draftId"],{"decision":"discard"}).status_code,403)
        self.assertEqual(self.post(self.route+"/drafts/"+d["draftId"]+"/check",{}).status_code,403)

    def test_rejects_faulty_samples_or_unsupported_sources(self):
        for sample in (self.sample+"\n"+self.stamp+"onStop",self.sample.replace(self.stamp,""),self.sample.replace("result:true","result:false")):
            r=self.post(self.route+"/extract",{**self.body,"sample":source("",sample)["data"]})
            self.assertIn("issue",r.json())
        self.assertEqual(self.client.get(self.route).json()["drafts"],[])

    def test_supplement_checks_nodes_version_and_single_successful_run(self):
        d=self.create()
        path=self.route+"/drafts/"+d["draftId"]
        roles={r["event"]:r["role"] for r in d["candidates"]}
        sample=dict(sampleName="field.txt",sampleKind="synthetic",sample=source("",self.stamp+"onBegin result:true")["data"],
            version="fixture",versionBasis="synthetic build record",evidenceRevision=0,roles=roles)
        def check(**changes):
            return self.post(path+"/check", {**sample,**changes})
        self.assertIn("issue",check(version="mismatch").json())
        self.assertIn("issue",check(sample=self.body["sample"]).json())
        broken=self.sample.replace("onDone","onDone errorOptions:[")
        self.assertIn("L4",check(sample=source("",broken)["data"]).json()["issue"])
        partial=check().json()
        self.assertEqual(partial["check"]["nodes"],{"onBegin":{"line":1,"status":"observed"}})
        self.assertIsNone(partial["check"]["anchors"])
        self.assertEqual(check().status_code,409)
        decision={"decision":"confirm","roles":roles,"evidenceRevision":1}
        self.assertIn("issue",self.post(path,decision).json())
        mixed=self.sample.replace("onChecked result:0","onStop\n"+self.stamp+"onBegin result:true\n"+self.stamp+"onChecked result:0").replace("onDone","onPause\n"+self.stamp+"onDone")
        conflict=check(evidenceRevision=1,sample=source("",mixed)["data"]).json()
        self.assertIsNone(conflict["check"]["anchors"])
        false_finish=check(evidenceRevision=2,sample=source("",self.sample.replace("onDone","onDone result:false"))["data"]).json()
        self.assertIsNone(false_finish["check"]["anchors"])
        self.assertEqual(false_finish["check"]["nodes"]["onDone"]["status"],"conflict")
        ready=check(evidenceRevision=3,sample=source("","context\n"+self.sample)["data"]).json()
        self.assertEqual(ready["check"]["anchors"],{"onBegin":2,"onChecked":4,"onDone":5})
        self.assertNotIn("onStop",ready["check"]["nodes"])
        self.client.force_login(self.b.owner)
        response=check(evidenceRevision=4)
        self.assertEqual((response.status_code,response.json()),(404,{"error":"not_found"}))
        self.client.force_login(self.a.owner)
        self.assertEqual(self.post(path,decision).status_code,409)
        self.assertEqual(self.post(path,{**decision,"evidenceRevision":4}).json()["revision"],1)
        flow=next(s for s in scene_catalog.catalog(self.a) if s["id"]==self.body["id"])
        self.assertEqual(flow["baseline"]["sample"]["name"],"field.txt")
        self.assertEqual(flow["baseline"]["extractionSample"]["name"],"normal.txt")

    def test_before_and_after_compare_evidence_not_just_count(self):
        from cios_app.diagnostics import replay_comparison
        old="## 按次回放\n\n### 第 1 段 · L1–L5\n\n首个可见偏差：L2 · 时间 · 暂停。code=2。\n\n停止依据：L5 · 时间 · onStop · code=12。\n"
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/"report.md").write_text(old)
            summary={"attemptCount":1,"sceneRevision":2}
            current={"attemptCount":1,"revision":3}
            same=replay_comparison.append(old,summary,path,current)
            self.assertIn("**一致**",same)
            changed=replay_comparison.append(old.replace("code=12","code=13"),summary,path,current)
            self.assertIn("**有变化**",changed)
            self.assertIn("停止 L5（12）",changed)
            missing=replay_comparison.append(old.replace("停止依据：","无"),summary,path,current)
            self.assertIn("无法判断",missing)

class ReplayTimeline(SimpleTestCase):
    def test_repeated_step_after_trail_limit_keeps_its_line_and_reason(self):
        from cios.attempt_replay import Attempts
        from cios_app.diagnostics.scene_report import alignment
        base = {"path":["start", "check", "end"], "anchors":{"start":1, "check":2, "end":3},
                "branches":{"pause":"pause", "cancel":"cancel"}, "values":{}}
        tracker = Attempts(base)
        events = ["start", "check"] + ["pause"]*26 + ["check", "cancel", "cancel"]
        for n, event in enumerate(events, 1):
            # Equal timestamps and a clock regression still preserve physical file order.
            row = dict(line=n, time="10:00:00" if n<29 else "09:59:00", codes=[],
                       result="0" if n==31 else None)
            tracker.add(event, row, event+" enter")
        run = tracker.finish()["runs"][0]
        labels = {k:k for k in [*base["path"], *base["branches"]]}
        rows = alignment(base, run, labels, {})
        observed = [r for r in rows if " | " in r and "`L" in r]
        self.assertEqual([int(r.split("`L")[1].split(" · ")[0]) for r in observed],
                         [*range(1,25),29,30,31])
        self.assertEqual(sum("首次偏差" in r for r in observed), 1)
        self.assertIn("重复或回退", observed[-3])
        self.assertIn("取消调用", observed[-2])
        self.assertIn("取消返回", observed[-1])
        self.assertIn("end · 样本 L3 | 缺证 | 未见此回调", rows)
