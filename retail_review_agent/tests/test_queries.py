"""End-to-end routing through the real HTTP parser with mocked provider responses."""
import json
import os
import re
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

from agent import ask, example
from data import DataError, HERE, load_snapshot
from facts import evidence_from_report
from model_adapter import REQUIRED
from review import review_month

if __package__:
    from .test_agent import FAKE, QUESTION, plan, reply
else:
    from test_agent import FAKE, QUESTION, plan, reply


class QueryCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_snapshot(HERE.parent / "online_retail_project")

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("events.DB_PATH", Path(temp) / "offline.sqlite3"))
        self.post = self.enterContext(patch("model_adapter.requests.post"))

    def query(self, text, *responses):
        self.post.side_effect = list(responses)
        result = ask(text, snapshot=self.data, config=FAKE)
        book = result["book"]
        used = set(re.findall(r"\[([FC]\d+)\]", result["answer"]))
        self.assertEqual(used, set(result["citations"]))
        self.assertTrue(used)
        self.assertNotIn("999999999", result["answer"])
        self.assertNotIn(FAKE.key, book.to_json())
        for code, ref in result["citations"].items():
            self.assertIs(book.resolve(ref), book.facts[code])
        return result

    def test_single_metric_only_exports_requested_fact(self):
        for metric, question, expected in [
            ("orders", "十一月订单量是多少", {"F02"}),
            ("positive_amount", "11月销售额", {"F01"}),
            ("aov", "2011-11 平均订单金额", {"F03"}),
            ("all", "11月看交易额和订单数", {"F01", "F02", "F03"}),
        ]:
            with self.subTest(metric=metric):
                response = reply("get_monthly", {"month": "2011-11", "metric": metric})
                result = self.query(question, response)
                document = json.loads(result["book"].to_json())
                self.assertIsNone(document["context"]["previous_month"])
                self.assertEqual(set(document["facts"]), expected)
                self.assertEqual(result["calls"], 1)
                if metric == "aov":
                    self.assertIn("orders", document["facts"]["F03"]["rows"][0])

    def test_model_cannot_change_metric_or_ask_for_unneeded_review(self):
        for response in (reply("get_monthly", {"month": "2011-11", "metric": "orders"}), plan()):
            with self.assertRaises(DataError):
                self.query("11月平均订单金额是多少", response)

    def test_followup_can_select_only_available_lead(self):
        good = self.query(QUESTION, plan(), reply("explain_large_orders", {"lead": "F05"}))
        self.assertIn("F09", good["citations"])
        self.assertLess(good["answer"].index("[F05]"), good["answer"].index("[F04]"))
        sent = self.post.call_args.kwargs["json"]["messages"][-1]["content"]
        payload = json.loads(sent)
        self.assertIn("F07", payload["facts"])
        self.assertNotIn("rows", sent)
        self.assertNotIn(self.data.version, sent)
        bad = self.query(QUESTION, plan(), reply("explain_large_orders", {"lead": "F09"}))
        self.assertIn("followup", bad["errors"])
        self.assertNotIn("F09", bad["book"].facts)

    def test_reversal_always_leads_even_if_model_prefers_another_fact(self):
        first = reply("monthly_review", {"month": "2011-08", "focus": "general"})
        out = self.query("八月为何增长", first, reply("finish", {"lead": "F04"}))
        line = out["answer"].splitlines()[0]
        for token in ("方向反转", "+5.55%", "-4.75%", "[F06]", "[F07]"):
            self.assertIn(token, line)
        self.assertEqual(out["book"].context["previous_month"], "2011-07")

    def test_target_is_not_silently_replaced_by_top_country(self):
        refs = []
        for name, label in (("英国", "United Kingdom"), ("德国", "Germany")):
            out = self.query(f"11月{name}贡献率", plan("countries"), reply("rank_countries", {"limit": 1}))
            self.assertEqual(out["book"].context["country"], label)
            self.assertIn(label, out["book"].facts["C01"].title)
            self.assertIn("C00", out["citations"])
            refs.append(out["citations"]["C01"])
        self.assertNotEqual(*refs)

    def test_explicit_rank_limit_cannot_change(self):
        out = self.query("11月各国贡献前3名", plan("countries"), reply("rank_countries", {"limit": 5}))
        self.assertIn("followup", out["errors"])
        self.assertNotIn("rank_countries", out["results"])
        self.assertNotIn("C01", out["citations"])

    def test_unsupported_scopes_and_clarification_never_trigger_followup(self):
        for question in ["11月剔除大单后德国增长了多少", "11月国家订单数排名", "11月各国贡献前0名",
                         "11月剔除大单后有多少笔订单", "11月每位客户平均金额", "11月5日销售额",
                         "11月按超过5000英镑的大单分析", "订单数多少", "上个月多少单"]:
            with self.subTest(question=question), self.assertRaises(DataError):
                ask(question, snapshot=self.data, config=FAKE)
        self.post.assert_not_called()
        with self.assertRaises(DataError):
            self.query("11月想看看经营数据", reply("clarify", {"reason": "unsupported"}))
        self.assertEqual(self.post.call_count, 1)

    def test_partial_results_contain_no_unavailable_facts(self):
        result = self.query(QUESTION, plan(), requests.Timeout())
        self.assertIn("followup", result["errors"])
        self.assertNotIn("F08", result["book"].facts)
        self.assertNotIn("F09", result["citations"])
        self.assertEqual(result["calls"], 2)
        first = reply("monthly_review", {"month": "2011-01", "focus": "general"})
        out = self.query("1月为什么增长", first)
        self.assertIn("previous_month", out["errors"])
        self.assertEqual(out["calls"], 1)
        self.assertEqual(set(out["citations"]), {"F01", "F02", "F03"})

    def test_no_context_is_inherited_from_month_only_text(self):
        for text in ["那8月呢？", "2011-11", "十一月", "11月各国贡献前十二名"]:
            with self.subTest(text=text), self.assertRaises(DataError):
                ask(text, snapshot=self.data, config=FAKE)
        self.post.assert_not_called()

    def test_requested_country_must_exist_in_the_selected_periods(self):
        out = self.query("11月中国贡献率", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.assertIn("followup", out["errors"])
        self.assertNotIn("C01", out["citations"])
        self.assertNotIn("United Kingdom", out["answer"])

    def test_orders_only_live_check_stops_at_f02(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import live_check

        self.post.return_value = reply("get_monthly", {"month": "2011-11", "metric": "orders"})
        output = StringIO()
        with patch("live_check.settings", return_value=FAKE), patch("live_check.load_snapshot", return_value=self.data):
            with redirect_stdout(output):
                live_check.main(orders_only=True)
        self.assertEqual(self.post.call_count, 1)
        self.assertIn("[F02]", output.getvalue())
        self.assertNotIn("[F09]", output.getvalue())
        self.assertNotIn("amount_change", str(self.post.call_args.kwargs["json"]))

    def test_live_check_contract_with_fake_service(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import live_check

        self.post.side_effect = [reply("get_monthly", {"month": "2011-11", "metric": "orders"}),
                                 plan(), reply("explain_large_orders", {})]
        output = StringIO()
        with patch("live_check.settings", return_value=FAKE), patch("live_check.load_snapshot", return_value=self.data):
            with redirect_stdout(output):
                live_check.main()
        self.assertEqual(self.post.call_count, 3)
        self.assertIn("[F02]", output.getvalue())
        self.assertIn("[F09]", output.getvalue())

    def test_stale_tool_results_cannot_be_bound(self):
        report = review_month("2011-11", snapshot=self.data)
        report["results"]["get_monthly"]["snapshot"] = "stale"
        with self.assertRaises(DataError):
            evidence_from_report(self.data, report, focus="large_orders", mode="model")

    def test_local_examples_are_explicit_and_offline(self):
        for task in ["large_orders", "orders", "countries", "base"]:
            result = example(task, snapshot=self.data, month="2011-08")
            self.assertEqual(result["calls"], 0)
            self.assertEqual(result["book"].context["mode"], "example")
            self.assertIn("2011-08", result["answer"])
        self.post.assert_not_called()

    def test_evidence_selection_keeps_answer_without_model_replay(self):
        self.post.side_effect = [plan(), reply("explain_large_orders", {})]
        fake_env = dict(zip(REQUIRED, [FAKE.endpoint, FAKE.model, FAKE.key]))
        with patch.dict(os.environ, {**fake_env, "RETAILPILOT_PROVIDER": "api"}):
            page = AppTest.from_file(str(HERE / "app.py"), default_timeout=20).run()
            page.text_input[0].input(QUESTION)
            page.button[0].click().run()
            self.assertFalse(page.exception)
            result = page.session_state["latest_query"][1]
            ref = result["citations"]["F04"]
            picker = next(p for p in page.selectbox if (p.key or "").startswith("query_evidence_"))
            picker.set_value(ref).run()
            self.assertFalse(page.exception)
            self.assertTrue(any("61.27%" in t.value for t in page.text))
            self.assertEqual(self.post.call_count, 2)
            page.selectbox[0].select("2011-08").run()
            self.assertFalse(page.exception)
            self.assertNotIn("latest_query", page.session_state)
            self.assertEqual(self.post.call_count, 2)
