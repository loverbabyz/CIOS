from unittest import TestCase
from unittest.mock import patch

from cios_app.decisions.coverage import audit


class ProposalCoverageTests(TestCase):
    def check(self, proposal, titles, label):
        steps = [{"task": title, "criterion": "按清单逐行复核"} for title in titles]
        with patch("cios.local_model.infer", side_effect=lambda mode, data: {
                k: label for k in data["requirements"]}):
            return {c["source"]: c["target"] for c in audit(proposal, steps)}

    def test_separate_each_object_and_reject_invented_workflow_credit(self):
        results = self.check("分别检查：照明线路、消防线路、供电线路。由发起人汇总。",
                             ["检查照明线路", "检查消防线路"], "flow")
        self.assertEqual(results, {"照明线路": "1", "消防线路": "2", "供电线路": None, "由发起人汇总": "flow"})

    def test_exclusion_and_independent_delivery_override_model_match(self):
        result = self.check("分别统计：补货登记条数、到货登记条数、退库登记条数。每份清单独立核对和提交。",
                            ["统计补货登记条数和到货登记条数", "无需统计退库登记条数"], "1")
        self.assertEqual(list(result.values()), ["1", None, None, "flow"])

    def test_substantive_prefix_and_numbers_cannot_disappear(self):
        result = self.check("明日备案：仓库甲、仓库乙。核算 12 瓶物资。", ["巡查仓库甲", "巡查仓库乙并核算 2 瓶物资"], "2")
        self.assertEqual(list(result.values()), [None, "1", "2", None])

    def test_numbered_list_and_postfixed_exclusion(self):
        result = self.check("1. 核对归档；（二）核对交接。", ["归档本次不统计", "核对交接"], "1")
        self.assertEqual(result, {"核对归档": None, "核对交接": "2"})

    def test_coordinated_clause_and_specific_workflow_count(self):
        result = self.check("分别统计补货登记和到货登记的条数。提交两份独立的计数结果，由发起人汇总。",
                            ["统计补货登记的条数", "统计到货登记的条数"], "missing")
        self.assertEqual(list(result.values()), ["1", "2", "flow", "flow"])
        self.assertIsNone(self.check("提交三份独立的计数结果。", ["甲条数", "乙条数"], "flow").popitem()[1])
