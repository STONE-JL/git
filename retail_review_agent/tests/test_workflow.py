"""Stage 5 offline scenarios use local CSV data and a disposable SQLite database."""
from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

import brief
from data import CATALOG, DataError, HERE, load_snapshot
import events
from model_adapter import ModelError, REQUIRED, call_model
from tools import get_monthly
from workflow import Conversation

if __package__:
    from .test_agent import FAKE, QUESTION, plan, reply
else:
    from test_agent import FAKE, QUESTION, plan, reply


def review(month, focus="large_orders"):
    return reply("monthly_review", {"month": month, "focus": focus})


class WorkflowCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_snapshot(HERE.parent / "online_retail_project")

    def setUp(self):
        self.chat = Conversation()
        self.db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "events.db"
        self.enterContext(patch("events.DB_PATH", self.db))
        self.post = self.enterContext(patch("model_adapter.requests.post"))

    def submit(self, question, *responses, data=None):
        self.post.side_effect = list(responses)
        turn = self.chat.submit(question, snapshot=data or self.data, config=FAKE)
        self.assertEqual(turn.run.calls, len(responses))
        self.assertTrue(turn.run.saved)
        return turn

    def test_handoff_scenario_no_old_references(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        old = self.chat.active["citations"]["F09"]
        self.submit("那 8 月呢？", review("2011-08"), reply("explain_large_orders", {}))
        book = self.chat.active["book"]
        with self.assertRaises(DataError):
            book.resolve(old)
        self.assertEqual(book.context["previous_month"], "2011-07")
        self.assertIn("方向反转", self.chat.active["answer"].splitlines()[0])
        question = self.post.call_args_list[2].kwargs["json"]["messages"][-1]["content"]
        self.assertIn("2011-08", question)
        self.assertNotIn("2011-11", question)
        guard = self.submit("能写成促销有效吗？利润涨了多少？")
        self.assertEqual(guard.run.status, "blocked")
        self.assertIn("对照", guard.message)
        self.assertIn("成本", guard.message)
        self.submit("生成一份给主管的月报")
        output, count = brief.render(book, self.chat.report)
        self.assertEqual(count, 0)
        for part in ("已观察变化", "待核实假设", "建议补充的数据", "方向反转", book.facts["F09"].ref):
            self.assertIn(part, output)
        self.assertNotIn(old, output)
        self.assertEqual(self.post.call_count, 4)

    def test_single_month_metric_inherited_but_requeried(self):
        for month, text in [("2011-11", "十一月平均订单金额"), ("2011-08", "那八月呢")]:
            answer = reply("get_monthly", {"month": month, "metric": "aov"})
            turn = self.submit(text, answer)
            self.assertEqual(turn.run.month, month)
            self.assertEqual(set(self.chat.active["citations"]), {"F03"})
            self.assertEqual(self.chat.context["metric"], "aov")

    def test_country_rank_and_name_survive_month_change(self):
        self.submit("11月各国贡献前3名", plan("countries"), reply("rank_countries", {"limit": 3}))
        self.submit("那8月呢", review("2011-08", "countries"), reply("rank_countries", {"limit": 3}))
        self.assertEqual(self.chat.context["limit"], 3)
        self.submit("那英国呢？", review("2011-08", "countries"), reply("rank_countries", {"limit": 1}))
        self.assertEqual(self.chat.context["country"], "United Kingdom")
        self.submit("那11月呢", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.assertIn("108.99%", self.chat.active["answer"])

    def test_explicit_exclusion_is_not_inherited_from_a_comparison(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        self.assertFalse(self.chat.context["trimmed"])
        self.submit("英国贡献呢", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.assertEqual(self.chat.context["country"], "United Kingdom")

    def test_explicit_exclusion_blocks_unsupported_cross_filter(self):
        self.submit("11月剔除大单后增长多少", plan(), reply("explain_large_orders", {}))
        self.submit("那8月呢", review("2011-08"), reply("explain_large_orders", {}))
        self.assertTrue(self.chat.context["trimmed"])
        turn = self.submit("那英国呢")
        self.assertIn("按国家剔除", turn.message)
        self.assertIsNone(self.chat.active)

    def test_explicit_full_scope_can_replace_exclusion(self):
        self.submit("11月剔除大单后增长多少", plan(), reply("explain_large_orders", {}))
        self.submit("按全量查看英国贡献", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.assertFalse(self.chat.context["trimmed"])
        self.assertEqual(self.chat.context["country"], "United Kingdom")

    def test_monthly_brief_caution_preserves_current_facts(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        ref = self.chat.active["citations"]["F09"]
        self.assertEqual(self.submit("月报里能写成促销有效吗？").run.status, "blocked")
        self.assertEqual(self.chat.active["citations"]["F09"], ref)
        self.submit("生成月报")
        self.assertIsNotNone(self.chat.report)

    def test_country_contribution_pronoun_keeps_filter(self):
        self.submit("11月英国贡献", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.submit("贡献率呢？", plan("countries"), reply("rank_countries", {"limit": 1}))
        self.assertEqual(self.chat.context["country"], "United Kingdom")

    def test_snapshot_change_drops_context_and_draft(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        self.chat.make_report()
        previous = self.chat.task_id
        self.submit("那8月呢", data=replace(self.data, version="updated"))
        self.assertNotEqual(previous, self.chat.task_id)
        self.assertIsNone(self.chat.active)
        self.assertIsNone(self.chat.report)
        self.assertEqual(len(self.chat.history), 1)

    def test_invalid_month_and_failed_request_cannot_reuse_report(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        self.chat.make_report()
        turn = self.submit("那12月呢")
        self.assertIn("2011-12-09", turn.message)
        for prompt in ("12 月比 11 月暴跌多少？", "11 月与 12 月相比呢？"):
            refusal = self.submit(prompt)
            self.assertIn("2011-12-09", refusal.message)
            self.assertIn("可选月份", refusal.message)
        self.assertIsNone(self.chat.report)
        self.assertIsNone(self.chat.active)
        self.submit(QUESTION, requests.Timeout())
        self.assertEqual(self.submit("生成一份月报").run.status, "clarify")
        self.assertIsNone(self.chat.report)

    def test_edit_review_and_stale_report_rejection(self):
        self.submit(QUESTION, plan(), reply("explain_large_orders", {}))
        self.chat.make_report()
        original = self.chat.report
        changed = replace(original, observations="促销带动增长 90% [F09]\n" + original.observations,
                          hypotheses="利润增加", next_steps="投放预算翻倍")
        text, count = brief.render(self.chat.active["book"], changed)
        self.assertEqual(count, 3)
        self.assertIn("【待复核】促销带动增长", text)
        self.assertIn("【待复核】利润增加", text)
        self.submit("那8月呢", review("2011-08"), reply("explain_large_orders", {}))
        self.assertIsNone(self.chat.report)
        with self.assertRaises(DataError):
            brief.render(self.chat.active["book"], changed)

    def test_partial_report_does_not_restore_failed_followup(self):
        self.submit(QUESTION, plan(), requests.Timeout())
        self.chat.make_report()
        text, _ = brief.render(self.chat.active["book"], self.chat.report)
        self.assertNotIn("[F09]", text)
        self.assertIn("部分分析未完成", text)

    def test_log_privacy_feedback_and_token_accounting(self):
        answer = reply("get_monthly", {"month": "2011-11", "metric": "orders"})
        answer.json.return_value["usage"] = {"total_tokens": 182}
        run = self.submit("11月多少单？内部标识禁止入库", answer).run
        self.assertFalse(events.feedback(run, "自由输入禁止入库"))
        self.assertTrue(events.feedback(run, "有帮助"))
        self.assertTrue(events.feedback(run, "数字有误"))
        self.assertFalse(events.feedback(replace(run, task_id="other"), "有帮助"))
        with closing(sqlite3.connect(self.db)) as conn:
            rows = conn.execute("SELECT model_calls,total_tokens,tools,status,feedback FROM turns").fetchall()
        self.assertEqual(rows, [(1, 182, json.dumps(["get_monthly"]), "verified", "数字有误")])
        for forbidden in ("禁止入库", FAKE.key, FAKE.endpoint, "2,769"):
            self.assertNotIn(forbidden.encode(), self.db.read_bytes())

    def test_database_failure_preserves_verified_answer(self):
        self.post.return_value = reply("get_monthly", {"month": "2011-11", "metric": "orders"})
        turn = self.chat.submit("11月多少单", snapshot=self.data, config=FAKE, path=self.db.parent)
        self.assertFalse(turn.run.saved)
        self.assertIsNone(turn.run.tokens)
        self.assertIn("2,769", self.chat.active["answer"])

    def test_turn_limits_and_cleanup(self):
        run = events.Run("demo", "api", self.data.version, CATALOG["version"])
        with events.measure(run, self.db):
            get_monthly("2011-11", snapshot=self.data)
            with self.assertRaises(events.BudgetError):
                get_monthly("2011-11", snapshot=self.data)
            run.calls = 2
            with self.assertRaises(ModelError):
                call_model(FAKE, "test", "hello", [])
            self.post.assert_not_called()
        self.assertIsNone(events.current_run())

    def test_page_followup_report_editor_reset_and_feedback(self):
        env = dict(zip(REQUIRED, [FAKE.endpoint, FAKE.model, FAKE.key]))
        self.enterContext(patch.dict(os.environ, {**env, "RETAILPILOT_PROVIDER": "api"}))
        self.post.side_effect = [plan(), reply("explain_large_orders", {}), review("2011-08"),
                                 reply("explain_large_orders", {})]
        page = AppTest.from_file(str(HERE / "app.py"), default_timeout=20).run()
        for question in [QUESTION, "那8月呢", "能写成促销有效吗？", "生成月报"]:
            page.text_input[0].input(question)
            page.button[0].click().run()
            self.assertFalse(page.exception)
        self.assertEqual(len(page.text_area), 3)
        self.assertIn("方向反转", page.text_area[0].value)
        original = [area.value for area in page.text_area]
        page.text_area[0].input("活动使利润增长").run()
        page.text_area[1].input("假设被改写").run()
        page.text_area[2].input("需要更多数据").run()
        self.assertTrue(any("待复核" in w.value for w in page.warning))
        next(b for b in page.button if "恢复草稿" == b.label).click().run()
        self.assertEqual([area.value for area in page.text_area], original)
        self.assertFalse(any("待复核" in w.value for w in page.warning))
        self.assertEqual(self.post.call_count, 4)
        next(b for b in page.button if "清空对话" in b.label).click().run()
        self.assertFalse(page.text_area)
        self.assertEqual(page.text_input[0].value, "")
        self.assertNotIn("latest_query", page.session_state)
        self.assertFalse(page.exception)
