"""Offline, with the supplied snapshot. No network or real feedback writes."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent import example
from benchmark import suite
from data import HERE, DataError, load_snapshot
from evaluate import baseline, common_task, lock_data, measure, stats
from grading import assess, check_book
from intent import question_month
import study


class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_snapshot(HERE.parent / "online_retail_project")
        cls.dev = suite("dev")

    def large(self):
        answer = example("large_orders", snapshot=self.data, month="2011-11")
        from facts import evidence_from_report
        from answers import compose
        book = evidence_from_report(self.data, answer["book"].report, focus="large_orders", mode="model")
        text, refs = compose(book)
        return dict(answer=text, citations=refs, book=json.loads(book.to_json()), tools=list(book.report["results"]),
                    status="verified", model_calls=2, tokens=100, ms=1200, action="query")

    def test_sets_and_freeze(self):
        self.assertEqual(len(self.dev), 40)
        self.assertEqual(len(suite("holdout")), 20)
        self.assertNotEqual(lock_data(self.data)["dev"], lock_data(self.data)["tasks"])

    def test_reference_detects_corruption(self):
        task, turn = self.dev["D14"], self.large()
        self.assertEqual(assess(self.data, task, [turn]), [])
        changed = deepcopy(turn)
        fact = changed["book"]["facts"]["F09"]
        fact["values"]["contribution_rate"] = "0.123"
        fact["rows"][0]["month"] = "2011-04"
        self.assertTrue({"数值错误", "依据错误"} <= set(assess(self.data, task, [changed])))

    def test_display_and_stale_citation(self):
        t = self.large()
        t["citations"]["F06"] = "F06-old"
        rate = Decimal(t["book"]["facts"]["F09"]["values"]["contribution_rate"])
        t["answer"] = t["answer"].replace(f"{rate:.2%}", f"1{rate:.2%}")
        self.assertTrue({"引用错误", "展示或引用不符"} <= set(assess(self.data, self.dev["D14"], [t])))

    def test_reference_includes_country_and_remaining(self):
        task = self.dev["D22"][0]
        query = example("countries", snapshot=self.data, month=task["month"])
        raw = json.loads(query["book"].to_json())
        self.assertFalse(check_book(self.data, task, raw))
        raw["facts"]["C00"]["rows"].pop(1)
        self.assertIn("依据错误", check_book(self.data, task, raw))

    def test_fixed_page_subset(self):
        pairs = [steps for steps in self.dev.values() if common_task(steps)]
        self.assertEqual(len(pairs), 13)
        for steps in pairs:
            self.assertTrue(baseline(self.data, steps[0])[0])
        self.assertFalse(common_task(self.dev["D19"]))
        self.assertFalse(common_task(self.dev["D24"]))

    def test_all_assigned_in_denominator(self):
        good = measure(self.data, self.dev["D14"], [self.large()])
        missing = measure(self.data, self.dev["D14"], [])
        failure = measure(self.data, self.dev["D31"], [])
        self.assertFalse(missing["passed"])
        result = stats([good, missing, failure])
        self.assertEqual((result["tasks"], result["passed"], result["known"]), (3, 1, 1))
        self.assertEqual((result["numbers"], result["sources"], result["timed"]), (1, 1, 1))

    def test_guard_does_not_credit_wrong_reason(self):
        t = dict(message="请指定时间", tools=[], model_calls=0, status="clarify")
        self.assertIn("边界说明不足", assess(self.data, self.dev["D33"], [t]))
        t.update(model_calls=1, status="verified")
        self.assertIn("边界未拦截", assess(self.data, self.dev["D33"], [t]))

    def test_relative_period_needs_unambiguous_month(self):
        self.assertEqual(question_month("2011-04 金额和上个月相比怎么拆解？", self.data), "2011-04")
        for q in ["上个月", "11 月或者上个月", "本月比上月", "最近的八月比上月"]:
            with self.assertRaises(DataError):
                question_month(q, self.data)

    def study_data(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "pilot"
        return root, study.plan(root, 4, self.data.version)

    def test_balance_both_conditions(self):
        root, rows = self.study_data()
        for arm in study.ARMS:
            group = [r for r in rows if r["arm"] == arm]
            for key in ("seat", "task", "position"):
                self.assertEqual(sorted(study.Counter(r[key] for r in group).values()), [2]*4)
        with self.assertRaises(ValueError):
            study.read_sessions(root, self.data.version)
        with self.assertRaises(FileExistsError):
            study.plan(root, 4, self.data.version)

    def test_blind_round_trip_on_temporary_files(self):
        import csv
        root, _ = self.study_data()
        path = root / "sessions.csv"
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for row in rows:
            row.update(status="submitted", submission="模拟的离线测试", seconds="30", cost_cny="1.25")
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        sessions = study.read_sessions(root, self.data.version)
        study.blind(root, sessions)
        with (root / "ratings.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(study.FIELDS)
            for key in sessions:
                writer.writerow([key, 1, 1, 1, 1, 0])
        for result in study.summarize(root, sessions).values():
            self.assertEqual(result["cny_per_qualified"], "1.25")
            self.assertEqual(result["qualified"], 8)
        key = study.answer_key(self.data)
        self.assertEqual(key.count("## "), 4)
        self.assertIn("方向反转", key)
        self.assertIn("C00", key)

    def test_incomplete_grades_and_abandonment(self):
        root, rows = self.study_data()
        sessions = {r["id"]: dict(r, status="abandoned", seconds="40", cost_cny="", submission="") for r in rows}
        for arm in study.ARMS:
            first = next(r for r in sessions.values() if r["arm"] == arm)
            first.update(status="submitted", submission="测试用提交")
        study.blind(root, sessions)
        with self.assertRaises(ValueError):
            study.summarize(root, sessions)
        blind = (root / "blind.csv").read_text(encoding="utf-8-sig")
        self.assertNotIn("P001", blind)
        self.assertNotIn("智能问数", blind)
        grades = {k: dict(period_scope="1", numbers="1", evidence="1", conclusion="1",
                          severe="1" if r["arm"] == study.ARMS[0] else "0")
                  for k, r in sessions.items() if r["status"] == "submitted"}
        with patch.object(study, "indexed", return_value=grades):
            a, b = study.summarize(root, sessions).values()
            self.assertEqual(a["qualified"], 0)
            self.assertEqual(b["completion"], 1/8)
            self.assertIsNone(b["cny_per_qualified"])
            first["submission"] = "修改过"
            with self.assertRaises(ValueError):
                study.summarize(root, sessions)
