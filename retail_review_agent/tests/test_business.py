"""Offline acceptance of RetailPilot data, policies, calculations and fallback."""
import csv
import shutil
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from data import DataError, HERE, TABLES, check_amount, load_snapshot
from policy import ratio, reversal
from review import headline, review_month
from tools import (compare_large_orders, decompose_change, explain_large_orders,
                   get_monthly, rank_countries)

SOURCE = HERE.parent / "online_retail_project"


class BusinessCases(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        shutil.copyfile(SOURCE / "config.json", self.root / "config.json")
        self.tables = self.root / "outputs" / "tables"
        self.tables.mkdir(parents=True)
        for table in TABLES.values():
            shutil.copyfile(SOURCE / "outputs" / "tables" / table["file"], self.tables / table["file"])

    def load(self):
        return load_snapshot(self.root)

    def edit(self, name, transform):
        path = self.tables / TABLES[name]["file"]
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        transform(rows)
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def test_all_months_both_routes(self):
        data = self.load()
        self.assertEqual((len(data.months), len(data.comparable)), (11, 10))
        for month in data.comparable:
            for focus in ("large_orders", "countries"):
                with self.subTest(month=month, focus=focus):
                    report = review_month(month, snapshot=data, focus=focus)
                    self.assertFalse(report["errors"])
                    self.assertEqual(len(report["results"]), 4)
                    for result in report["results"].values():
                        self.assertEqual(result["snapshot"], data.version)
                        self.assertTrue(result["sources"])

    def test_november_decomposition(self):
        d = self.load()
        out = decompose_change("2011-11", snapshot=d)
        self.assertEqual(round(out["order_count_effect"], 2), D("405071.64"))
        self.assertEqual(round(out["aov_effect"], 2), D("-50554.61"))
        e = explain_large_orders("2011-11", snapshot=d)
        self.assertEqual(round(e["large_orders"]["change"], 2), D("217200.56"))
        self.assertEqual(round(e["contribution_rate"], 4), D("0.6127"))

    def test_both_reversals_and_no_false_reversal(self):
        d = self.load()
        for month, a, b in [("2011-07", "-5.58%", "+5.79%"), ("2011-08", "+5.55%", "-4.75%")]:
            sentence = headline(review_month(month, snapshot=d)).split("。")[0]
            for token in ("方向反转", a, b):
                self.assertIn(token, sentence)
        self.assertFalse(compare_large_orders("2011-11", snapshot=d)["direction_reversed"])
        self.assertFalse(reversal(D(0), D(1)))

    def test_first_month_and_incomplete_month(self):
        d = self.load()
        self.assertEqual(list(review_month("2011-01", snapshot=d)["results"]), ["get_monthly"])
        with self.assertRaisesRegex(DataError, "2010-12"):
            decompose_change("2011-01", snapshot=d)
        with self.assertRaisesRegex(DataError, "2011-12-09"):
            get_monthly("2011-12", snapshot=d)

    def test_month_ambiguity_and_invalid_formats(self):
        d = self.load()
        with self.assertRaisesRegex(DataError, "确认"):
            get_monthly("上个月", snapshot=d)
        for bad in ("2011-13", "2011-8", "2010-12", "", None, 11):
            with self.subTest(month=bad), self.assertRaises(DataError):
                get_monthly(bad, snapshot=d)

    def test_alias_and_unsupported_metrics(self):
        d = self.load()
        self.assertEqual(get_monthly("2011-11", metric="订单量", snapshot=d)["orders"], 2769)
        for metric in ("利润", "ROI", "净收入", "促销有效", "unknown"):
            with self.subTest(metric=metric), self.assertRaises(DataError):
                get_monthly("2011-11", metric=metric, snapshot=d)

    def test_country_scope_and_limit(self):
        d = self.load()
        with self.assertRaisesRegex(DataError, "交叉数据"):
            rank_countries("2011-11", scope="without_p99", snapshot=d)
        for limit in (False, 0, -1, 1.5, "2"):
            with self.subTest(limit=limit), self.assertRaises(DataError):
                rank_countries("2011-11", limit, snapshot=d)

    def test_country_above_100_and_remainder(self):
        out = rank_countries("2011-11", 1, snapshot=self.load())
        leader = out["countries"][0]
        self.assertEqual(leader["country"], "United Kingdom")
        self.assertEqual(round(leader["contribution_rate"], 4), D("1.0899"))
        self.assertEqual(round(out["other"]["change"], 2), D("-31854.17"))

    def test_zero_denominators(self):
        self.assertIsNone(ratio(1, 0))
        self.assertIsNone(reversal(None, D(1)))
        d = self.load()
        for frame, field in ((d.monthly, "positive_amount"), (d.p99, "positive_amount_full")):
            frame.at["2011-11", field] = frame.at["2011-10", field]
        self.assertIsNone(explain_large_orders("2011-11", snapshot=d)["contribution_rate"])

    def test_zero_trimmed_base(self):
        self.edit("p99", lambda r: r[-2].update(positive_amount_without_p99="0",
                  orders_without_p99="0", aov_without_p99=""))
        report = review_month("2011-11", snapshot=self.load())
        pair = report["results"]["compare_large_orders"]
        self.assertIsNone(pair["without_p99"]["rate"])
        self.assertIsNone(pair["direction_reversed"])
        self.assertIn("上期为零", headline(report))

    def test_exact_penny_boundary(self):
        check_amount(D("1.00999"), D(1), "测试")
        with self.assertRaises(DataError):
            check_amount(D("0.99"), D(1), "测试")

    def test_gap_never_uses_nearest_month(self):
        self.edit("monthly", lambda r: r.pop(-2))
        out = review_month("2011-11", snapshot=self.load())
        self.assertEqual(list(out["results"]), ["get_monthly"])
        self.assertIn("previous_month", out["errors"])

    def test_duplicate_normalized_month(self):
        self.edit("monthly", lambda r: r.append(dict(r[-1], month="2011-11-28")))
        with self.assertRaisesRegex(DataError, "主键重复"):
            self.load()

    def test_header_collision(self):
        path = self.tables / TABLES["monthly"]["file"]
        text = path.read_text(encoding="utf-8-sig").replace(",quantity,", ",orders,", 1)
        path.write_text(text, encoding="utf-8-sig")
        with self.assertRaisesRegex(DataError, "重复"):
            self.load()

    def test_bad_monthly_values(self):
        for field, value in (("orders", "0.5"), ("orders", "-1"), ("orders", "NaN"),
                             ("positive_amount", ""), ("positive_amount", "Inf"),
                             ("month", "bad-date"), ("aov", "0")):
            with self.subTest(field=field, value=value):
                shutil.copyfile(SOURCE / "outputs/tables/b_monthly.csv", self.tables / "b_monthly.csv")
                self.edit("monthly", lambda r: r[-1].update({field: value}))
                with self.assertRaises(DataError):
                    self.load()

    def test_missing_main_or_column(self):
        self.edit("monthly", lambda rows: [row.pop("orders") for row in rows])
        with self.assertRaisesRegex(DataError, "缺少字段"):
            self.load()
        (self.tables / "b_monthly.csv").unlink()
        with self.assertRaisesRegex(DataError, "无法读取"):
            self.load()

    def test_bad_config(self):
        for raw in ('{"analysis_start":"2011-01-01","analysis_end":"2012-01-01","focal_month":"2011-11-01"}',
                    "not json", "{}"):
            (self.root / "config.json").write_text(raw, encoding="utf-8")
            with self.assertRaises(DataError):
                self.load()

    def test_missing_auxiliary_table(self):
        (self.tables / "b_p99_sensitivity.csv").unlink()
        d = self.load()
        out = review_month("2011-11", focus="countries", snapshot=d)
        self.assertIn("compare_large_orders", out["errors"])
        self.assertIn("rank_countries", out["results"])
        self.assertNotIn("explain_large_orders", out["results"])
        self.assertEqual(d.comparable, [])

    def test_threshold_drift(self):
        self.edit("p99", lambda r: r[-1].update(fixed_p99_threshold="100"))
        d = self.load()
        self.assertTrue(d.p99.empty)
        self.assertIn("固定 P99", " ".join(d.warnings))

    def test_p99_mismatch_and_invalid_subset(self):
        def corrupt(rows):
            rows[2]["orders_full"] = "1"
            rows[4]["positive_amount_without_p99"] = "99999999"
            rows[6]["positive_amount_full"] = "1"
        self.edit("p99", corrupt)
        d = self.load()
        self.assertEqual(set(d.months) - set(d.p99.index), {"2011-03", "2011-05", "2011-07"})
        self.assertIn("2011-11", d.comparable)

    def test_missing_or_wrong_breakdown_is_isolated(self):
        self.edit("monthly", lambda r: r[-1].update(order_count_effect=""))
        self.edit("monthly", lambda r: r[-2].update(amount_change="10"))
        d = self.load()
        for month in ("2011-10", "2011-11"):
            out = review_month(month, snapshot=d)
            self.assertIn("decompose_change", out["errors"])
            self.assertIn("explain_large_orders", out["results"])

    def test_incomplete_country_month(self):
        self.edit("country", lambda r: r.pop(-1))
        d = self.load()
        with self.assertRaises(DataError):
            rank_countries("2011-11", snapshot=d)
        self.assertIn("2011-10", d.country.index)

    def test_country_duplicate(self):
        self.edit("country", lambda r: r.append(r[-1].copy()))
        self.assertTrue(self.load().country.empty)

    def test_full_union_only_after_reconciliation(self):
        out = rank_countries("2011-11", 1000, snapshot=self.load())
        self.assertEqual(out["other"]["count"], 0)
        self.assertTrue(any(r["zero_filled_months"] for r in out["countries"]))
        for item in out["countries"]:
            for key in item["zero_filled_months"]:
                self.assertEqual(item["current" if key == "2011-11" else "previous"], 0)

    def test_changed_snapshot_updates_calculations(self):
        d = self.load()
        self.edit("p99", lambda rows: rows[-1].update(
            positive_amount_without_p99="900000", orders_without_p99="2000", aov_without_p99="450"))
        new = self.load()
        self.assertNotEqual(new.version, d.version)
        self.assertTrue(compare_large_orders("2011-11", snapshot=new)["direction_reversed"])
