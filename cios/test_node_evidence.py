from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from cios.scenario_replay import scan
from cios.test_file_scenarios import source
from cios_app.diagnostics import file_report_html, node_evidence, scene_catalog, scene_report


class NodeEvidence(SimpleTestCase):
    def test_business_flows_use_their_own_sources_and_physical_lines(self):
        for module, prefix in (("连接","connect"), ("RKE","rke"), ("激活数字钥匙","activate")):
            with self.subTest(module=module):
                start, end, cancel = [prefix + suffix for suffix in ("Begin","Done","Cancel")]
                steps = [dict(event=k,label=k) for k in (start,end,cancel)]
                items = [source("Fixture.kt", f'Log.i(TAG,"{cancel} enter")\r\nLog.i(TAG,"{cancel} res: " + result)')]
                index = scene_catalog.index_sources(items,steps,"fixture-v1")
                base = dict(path=[start,end],branches={cancel:"cancel"},values={},anchors={start:1,end:2})
                flow = dict(id=prefix,platform="Android",module=module,baseline=base,steps=steps,reference=index)
                stamp = "2030-11-09 15:10:00.100 I "+module+": "
                raw = "\r\n".join([stamp+start,"",stamp+cancel+" enter","<literal>&",stamp+cancel+" res: 0"])
                with TemporaryDirectory() as td:
                    file = Path(td)/"synthetic.txt"
                    file.write_bytes(raw.encode())
                    matches = scan(file,[flow])[prefix]
                attempts = matches.pop("$attempts")
                scenario = dict(scene=flow, groups=matches, attempts=attempts)
                nodes, _ = node_evidence.collect(raw.encode(),scenario,{}, {})
                self.assertEqual(list(nodes),[3,5])
                self.assertEqual(nodes[3]["log"],list(enumerate(raw.split("\r\n"),1)))
                self.assertEqual(nodes[3]["sites"],[("Fixture.kt:L1",f'Log.i(TAG,"{cancel} enter")')])
                self.assertEqual(nodes[5]["sites"],[("Fixture.kt:L2",f'Log.i(TAG,"{cancel} res: " + result)')])
                self.assertEqual(nodes[5]["log"][-1][0],5)
                self.assertIn("返回 0",nodes[5]["codes"][0][0])

                del index["excerpts"]
                historical,_ = node_evidence.collect(raw.encode(),scenario,{},node_evidence.source_files(items))
                self.assertEqual(nodes,historical)
                with self.assertRaises(node_evidence.ReferenceMismatch):
                    node_evidence.collect(raw.encode(),scenario,{},node_evidence.source_files([source("Fixture.kt","changed")]))
                md = "\n".join(["---","title: 合成节点验收","template: doc","---","## 观测","",
                      *scene_report.alignment(base,attempts["runs"][0],{s["event"]:s["label"] for s in steps},index)])
                html = file_report_html.render(md,"<article>fixture</article>",nodes)
                self.assertEqual(html.count('<details class="node-evidence">'),2)
                self.assertIn("&lt;literal&gt;&amp;",html)
                self.assertNotIn("<literal>",html)

    def test_source_code_conflict_and_missing_index_are_explicit(self):
        from cios.test_file_scenarios import refs
        index = scene_catalog.index_sources(refs(),None,"test")
        issue = dict(line=1,time="10:00",result=None,codes=[dict(code="741",status="conflict")])
        scenario = dict(scene={"reference":index},groups={"onReviewed":{"firstIssue":issue}})
        nodes, _ = node_evidence.collect(b"onReviewed",scenario,{}, {})
        meaning, refs = nodes[1]["codes"][0]
        self.assertIn("日志文字与参考码表冲突",meaning)
        self.assertEqual([ref for ref,_ in refs],["Reason.h:L2","Text.cpp:L1"])
        nodes, points = node_evidence.collect(b"connection timeout",{},{"first":dict(line=1,time="10:00",label="连接超时",detail="timeout")},{})
        self.assertIn("连接超时",node_evidence.observed_timeline(points))
        self.assertEqual(nodes[1]["sites"],[])
        self.assertEqual(nodes[1]["log"],[(1,"connection timeout")])
