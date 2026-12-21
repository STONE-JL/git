"""The default suite never sends traffic or uses a developer's API key."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from streamlit.testing.v1 import AppTest

from agent import ask
from data import DataError, HERE, load_snapshot
from model_adapter import ModelError, PROVIDER, REQUIRED, Settings, settings

FAKE = Settings("https://model.invalid/v1/chat/completions", "demo", "test-only")
QUESTION = "2011 年 11 月增长全靠大单吗？"


def reply(name, args):
    fn = {"name": name, "arguments": json.dumps(args) if isinstance(args, dict) else args}
    return Mock(status_code=200, **{"json.return_value": {
        "choices": [{"message": {"content": "销售额是 £999999999", "tool_calls": [
            {"type": "function", "function": fn}
        ]}}]}})


def plan(focus="large_orders"):
    return reply("monthly_review", {"month": "2011-11", "focus": focus})


class AgentCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_snapshot(HERE.parent / "online_retail_project")

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("events.DB_PATH", Path(temp) / "offline.sqlite3"))
        self.post = self.enterContext(patch("model_adapter.requests.post"))
        self.enterContext(patch.dict(os.environ, {key: "" for key in (*REQUIRED, PROVIDER)}))

    def ask(self, question=QUESTION):
        return ask(question, snapshot=self.data, config=FAKE)

    def test_missing_and_local_profile(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "temp.env"
            with self.assertRaises(ModelError):
                settings(p)
            p.write_text("RETAILPILOT_API_BASE=https://model.invalid/v1/\n"
                         "RETAILPILOT_MODEL=demo\nRETAILPILOT_API_KEY=test-only\n", encoding="utf-8-sig")
            self.assertEqual(settings(p), FAKE)
            self.assertNotIn(FAKE.key, repr(settings(p)))
            os.environ[REQUIRED[0]] = "https://other.invalid"
            with self.assertRaises(ModelError):
                settings(p)
        self.post.assert_not_called()

    def test_insecure_remote_rejected(self):
        for base in ["http://model.invalid", "https://x.invalid/?token=123", "https://u:p@host.invalid"]:
            with patch.dict(os.environ, dict(zip(REQUIRED, [base, "demo", "test-only"]))):
                with self.assertRaises(ModelError):
                    settings("no-such-env")

    def test_single_call_uses_local_value(self):
        self.post.return_value = reply("get_monthly", {"month": "2011-11", "metric": "orders"})
        out = self.ask("11 月多少单？")
        self.assertIn("2,769", out["answer"])
        self.assertNotIn("999999999", out["answer"])
        self.assertEqual(self.post.call_count, 1)
        self.assertFalse(self.post.call_args.kwargs["allow_redirects"])
        self.assertNotIn(FAKE.key, str(out))

    def test_two_round_limit_and_minimal_payload(self):
        self.post.side_effect = [plan(), reply("explain_large_orders", {})]
        out = self.ask()
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(len(out["results"]), 4)
        self.assertIn("61.27%", out["answer"])
        sent = self.post.call_args.kwargs["json"]["messages"][-1]["content"]
        self.assertIn("trimmed_rate", sent)
        for label in ["customer_id", "invoice_no", "positive_amount_without_p99", "b_monthly.csv", FAKE.key]:
            self.assertNotIn(label, sent)

    def test_country_and_finish(self):
        self.post.side_effect = [plan("countries"), reply("rank_countries", {"limit": 1}),
                                 plan("general"), reply("finish", {})]
        self.assertIn("108.99%", self.ask("11月各国贡献排名第一是谁")["answer"])
        self.assertEqual(len(self.ask("11月为什么增长")["results"]), 3)

    def test_wrong_month_and_unsafe_calls(self):
        for response in [
            reply("get_monthly", {"month": "2011-11", "metric": "aov"}),
            reply("get_monthly", {"month": "2011-10", "metric": "orders"}),
            reply("run_sql", {}), reply("get_monthly", {"month": "2011-11", "metric": "profit"}),
            reply("get_monthly", {"month": "2011-11", "metric": "orders", "snapshot": "secret"}),
            reply("get_monthly", '{"metric":"aov","metric":"orders","month":"2011-11"}'),
            reply("get_monthly", "not JSON"), reply("get_monthly", {}),
        ]:
            self.post.return_value = response
            with self.assertRaises((DataError, ModelError)):
                self.ask("11月多少单")

    def test_multiple_and_missing_calls(self):
        for n in (0, 2):
            response = plan()
            response.json()["choices"][0]["message"]["tool_calls"] *= n
            self.post.return_value = response
            with self.assertRaises(ModelError):
                self.ask()

    def test_offline_guards(self):
        for question in ["", "11月利润", "2011年12月下跌多少", "上个月多少单", "8月促销有效吗",
                         "今年11月订单数", "11月美国多少单", "十一月剔除大单后 Japan 销售额",
                         "11月去掉大单后只看英国", "8月和11月比较", "今年销售", "11月同比"]:
            with self.subTest(question=question), self.assertRaises(DataError):
                self.ask(question)
        self.post.assert_not_called()

    def test_misrouted_focus_and_chinese_month(self):
        self.post.return_value = plan("countries")
        with self.assertRaisesRegex(DataError, "范围"):
            self.ask("十一月大单贡献率")
        self.post.side_effect = [plan("general"), reply("finish", {})]
        result = self.ask("十一月大单贡献率")
        self.assertIn("followup", result["errors"])
        self.assertNotIn("explain_large_orders", result["results"])

    def test_bad_limits_are_not_executed(self):
        for bad in [False, "1", 0, -1, 101]:
            self.post.side_effect = [plan("countries"), reply("rank_countries", {"limit": bad})]
            result = self.ask("11月各国贡献排名")
            self.assertIn("followup", result["errors"])
            self.assertNotIn("rank_countries", result["results"])

    def test_bad_response_and_http_errors(self):
        for code in [301, 400, 401, 403, 404, 429, 503]:
            self.post.return_value = Mock(status_code=code, text=FAKE.key)
            with self.assertRaisesRegex(ModelError, str(code)) as err:
                self.ask()
            self.assertNotIn(FAKE.key, str(err.exception))
        self.post.return_value = Mock(status_code=200, **{"json.side_effect": ValueError(FAKE.key)})
        with self.assertRaises(ModelError):
            self.ask()

    def test_auth_error_uses_only_known_codes(self):
        for code, hint in (("invalid_api_key", "同一服务商"), ("ip_not_authorized", "IP"),
                           ("unknown-" + FAKE.key, "身份验证失败"), (None, "身份验证失败")):
            with self.subTest(code=code):
                response = Mock(status_code=401)
                response.json.return_value = {"error": {"code": code, "message": FAKE.key}}
                self.post.return_value = response
                with self.assertRaisesRegex(ModelError, hint) as exc:
                    self.ask()
                self.assertNotIn(FAKE.key, str(exc.exception))

    def test_network_errors_and_partial_answer(self):
        for fault in (requests.Timeout(FAKE.key), requests.ConnectionError(FAKE.key)):
            self.post.side_effect = fault
            with self.assertRaises(ModelError) as err:
                self.ask()
            self.assertNotIn(FAKE.key, str(err.exception))
        for second in (requests.Timeout(), reply("rank_countries", {"limit": 0}), reply("finish", {})):
            self.post.side_effect = [plan(), second]
            out = self.ask()
            self.assertIn("followup", out["errors"])
            self.assertEqual(len(out["results"]), 3)
            self.assertNotIn("61.27%", out["answer"])

    def test_form_uses_model_only_on_submit(self):
        self.post.return_value = reply("get_monthly", {"month": "2011-11", "metric": "orders"})
        fake_env = dict(zip(REQUIRED, [FAKE.endpoint, FAKE.model, FAKE.key]))
        with patch.dict(os.environ, {**fake_env, PROVIDER: "api"}):
            page = AppTest.from_file(str(HERE / "app.py"), default_timeout=20).run()
            self.assertFalse(page.exception)
            self.post.assert_not_called()
            page.text_input[0].input("11月多少单")
            page.button[0].click().run()
            self.assertFalse(page.exception)
            self.assertEqual(self.post.call_count, 1)
            self.assertTrue(any("2,769" in t.value for t in page.text))
            self.post.side_effect = requests.Timeout()
            page.button[0].click().run()
            self.assertTrue(any("超时" in w.value for w in page.warning))
            self.assertFalse(any("2,769" in t.value for t in page.text))
            self.assertTrue(page.metric)

    def test_form_unconfigured(self):
        with patch("model_adapter.CONFIG_PATH", HERE / "tests" / "nonexistent.env"):
            page = AppTest.from_file(str(HERE / "app.py"), default_timeout=20).run()
            self.assertFalse(page.exception)
            self.assertTrue(any("本地模式" in x.value for x in page.info))
            self.assertFalse(page.text_input)
            self.post.assert_not_called()
