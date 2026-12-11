import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, TestCase, override_settings

from cios import dkra
from cios.models import AuditEvent, ComponentVersion, InvocationPermit
from cios.scenario_replay import scan
from cios.tests import provision
from cios_app.diagnostics import scene_catalog, scene_report
from cios_app.diagnostics.files import choose_input

FLOW = dict(id=str(uuid4()), name="合成制品核验", platform="HarmonyOS", module="SyntheticReview",
            steps=[dict(label="接收完成",event="onReceived"),dict(label="核验结束",event="onReviewed")],
            agent=scene_catalog.AGENT, missing="需要对应构建的复核记录", enabled=True, revision=0)


def source(name, text):
    return {"name":name, "data":base64.b64encode(text.encode()).decode()}


def refs():
    return [source("Review.ts",'log();\nICSLog.i(TAG,\n  `onReviewed, result: ${result}`)'),
            source("Reason.h","enum Test {\n SYNTHETIC_INCOMPLETE = 741,\n};"),
            source("Text.cpp",'{Test::SYNTHETIC_INCOMPLETE, u8"缺少清单"}')]


class Replay(SimpleTestCase):
    def test_new_flow_changes_evidence_without_changing_parser(self):
        index = scene_catalog.index_sources(refs(), FLOW["steps"], "fixture")
        flow = {**FLOW, "reference":index}
        p = "73: 2030/11/01 12:34:56:123 [I]: [ SyntheticReview ] "
        line = p + 'onReviewed, errorOptions: [{"errorCode":741,"errorMsg":"缺少清单"}]'
        raw = "\n".join(["truncated","",p+"onReceived",line,line.replace("缺少清单","其他"),line.replace("741","999")])
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/"arbitrary.log"
            file.write_text(raw)
            self.assertEqual(choose_input("another.txt", raw.encode(), [flow]), "input.log")
            self.assertIsNone(choose_input("another.txt", raw.encode(), []))
            groups = scan(file, [flow])
        rows = groups[flow["id"]]["onReviewed"]["rows"]
        self.assertEqual([(r["line"],r["codes"][0]["status"]) for r in rows], [(4,"confirmed"),(5,"conflict"),(6,"unindexed")])
        class User: pk = 1
        with patch("cios.local_model.selected") as selected:
            selected.return_value.dsh = False
            selected.return_value.infer.return_value = "S1_2"
            selected.return_value.name = "合成模型"
            report = scene_report.select("制品为何未通过？",[flow],groups,User(),lambda:True)
        text = "\n".join(scene_report.sections(report))
        for evidence in ("L4","L5","L6","冲突","未","Review.ts:L3","Reason.h:L2","Text.cpp:L1","构建"):
            self.assertIn(evidence, text)
        self.assertEqual(scene_report.summary(report)["steps"], {"onReceived":1,"onReviewed":3})
        self.assertNotIn("其他", text)

    def test_no_anchor_no_match_and_ambiguous_scenes_do_not_guess(self):
        question = scene_report.select("问题", [], {}, None, lambda:True)
        self.assertNotIn("scene", question)
        other = {**FLOW,"id":str(uuid4()),"name":"另一个场景"}
        report = scene_report.select("", [FLOW,other], {FLOW["id"]:{},other["id"]:{}}, None, lambda:True)
        self.assertEqual(len(report["candidates"]),2)
        self.assertNotIn("scene",report)


@override_settings(ENTERPRISE=True, ALLOWED_HOSTS=["testserver"])
class PrivateScenarios(TestCase):
    def test_ownership_permission_revision_and_disable(self):
        a,b = [provision("scenario-"+s) for s in ("a","b")]
        from json import loads
        manifest=loads(dkra.MANIFESTS["0.5.0"].read_bytes())
        component=ComponentVersion.objects.create(name="digital-key-reliability",version="0.5.0",manifest=manifest,digest=manifest["spec"]["packageSha256"])
        route=lambda s:f"/api/spaces/{s.pk}/file-scenarios"
        for x,y in ((a,b),(b,a)):
            self.client.force_login(x.owner)
            self.assertEqual(self.client.get(route(x)).status_code,403)
            for response in (self.client.get(route(y)), self.client.post(route(y),FLOW,content_type="application/json")):
                self.assertEqual((response.status_code,response.json()),(404,{"error":"not_found"}))
                self.assertEqual(AuditEvent.objects.get(pk=response["X-Audit-ID"]).actor,x.owner)
            InvocationPermit.objects.create(component=component,user=x.owner)
        self.client.force_login(a.owner)
        def post(doc):
            return self.client.post(route(a),doc,content_type="application/json")
        self.assertEqual(post({**FLOW,"sources":refs(),"version":"synthetic"}).json()["revision"],1)
        self.assertEqual(post(FLOW).status_code,409)
        self.assertEqual(post({**FLOW,"revision":1,"enabled":False}).status_code,200)
        rows=self.client.get(route(a)).json()["scenes"]
        row=next(r for r in rows if r["id"]==FLOW["id"])
        self.assertFalse(row["enabled"])
        self.assertEqual(row["sourceVersion"],"synthetic")
        self.assertNotIn("reference",row)
        self.client.force_login(b.owner)
        self.assertEqual([s["id"] for s in self.client.get(route(b)).json()["scenes"]],[scene_catalog.BUILTIN["id"]])
