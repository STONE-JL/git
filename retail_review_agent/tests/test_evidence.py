"""Traceability regressions use the shipped snapshot or a temporary copy."""
import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from data import DataError, HERE, load_snapshot
from facts import build_evidence

SOURCE = HERE.parent / "online_retail_project"


class EvidenceCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_snapshot(SOURCE)

    def test_month_scope_and_rank_change_invalidate_refs(self):
        nov = build_evidence(self.data, "2011-11")
        aug = build_evidence(self.data, "2011-08")
        countries = build_evidence(self.data, "2011-11", focus="countries")
        first = build_evidence(self.data, "2011-11", focus="countries", limit=1)
        for older, newer in [(nov, aug), (nov, countries), (countries, first)]:
            ref = older.facts["F01"].ref
            self.assertIs(older.resolve(ref), older.facts["F01"])
            with self.assertRaises(DataError):
                newer.resolve(ref)
        self.assertEqual({r["month"] for r in aug.facts["F09"].rows}, {"2011-07", "2011-08"})
        self.assertNotIn("F09", countries.facts)
        with self.assertRaises(DataError):
            aug.resolve("F09")

    def test_file_change_invalidates_ref_even_with_same_month(self):
        old = build_evidence(self.data, "2011-11")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(SOURCE / "config.json", root / "config.json")
            shutil.copytree(SOURCE / "outputs" / "tables", root / "outputs" / "tables")
            path = root / "config.json"
            path.write_bytes(path.read_bytes() + b"\n")
            new = build_evidence(load_snapshot(root), "2011-11")
        self.assertNotEqual(old.context["snapshot"], new.context["snapshot"])
        with self.assertRaises(DataError):
            new.resolve(old.facts["F09"].ref)

    def test_export_recomputes_large_order_share_from_source_rows(self):
        for month in self.data.comparable:
            with self.subTest(month=month):
                book = build_evidence(self.data, month)
                doc = json.loads(book.to_json())
                item = doc["facts"]["F09"]
                p99 = [r for r in item["rows"] if r["table"] == "b_p99_sensitivity.csv"]
                self.assertEqual([r["month"] for r in p99], self.data.period(month))
                full = [Decimal(r["positive_amount_full"]) for r in p99]
                large = [a - Decimal(r["positive_amount_without_p99"]) for a, r in zip(full, p99)]
                actual = (large[1] - large[0]) / (full[1] - full[0])
                self.assertEqual(str(actual), item["values"]["contribution_rate"])
                self.assertEqual(book.resolve(item["ref"]).ref, item["ref"])
                self.assertNotIn(str(self.data.root), book.to_json())

    def test_country_export_distinguishes_missing_rows(self):
        book = build_evidence(self.data, "2011-11", focus="countries", limit=1)
        rest = json.loads(book.to_json())["facts"]["C00"]
        rows = [r for r in rest["rows"] if "country" in r]
        self.assertTrue(any(r["zero_filled"] for r in rows))
        for month, key in zip(self.data.period("2011-11"), ("previous", "current")):
            total = sum(Decimal(r["positive_amount"]) for r in rows
                        if r["month"] == month and not r["zero_filled"])
            self.assertEqual(total, Decimal(rest["values"][key]))
        self.assertTrue(all(r["zero_filled"] == (r["positive_amount"] is None) for r in rows))

    def test_first_month_exports_no_comparisons(self):
        doc = json.loads(build_evidence(self.data, "2011-01").to_json())
        self.assertEqual(set(doc["facts"]), {"F01", "F02", "F03"})
        self.assertIsNone(doc["context"]["previous_month"])
        self.assertIn("previous_month", doc["unavailable"])
        for fact in doc["facts"].values():
            self.assertEqual(list(fact["values"]), ["current"])

    def test_zero_change_exports_null_share(self):
        data = load_snapshot(SOURCE)
        for frame, field in ((data.monthly, "positive_amount"), (data.p99, "positive_amount_full")):
            frame.at["2011-11", field] = frame.at["2011-10", field]
        doc = json.loads(build_evidence(data, "2011-11").to_json())
        self.assertIsNone(doc["facts"]["F09"]["values"]["contribution_rate"])
        self.assertIn("无定义", doc["facts"]["F09"]["formulas"][-1])
        self.assertNotIn("F04", doc["facts"])
