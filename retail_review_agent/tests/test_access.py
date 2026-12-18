"""Offline transport checks. Nothing may leave the process."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest.mock import patch

import requests

import live_check
from model_adapter import ModelError, Settings, call_model, check_model_access


FAKE = Settings("https://api.openai.com/v1/chat/completions", "demo-model", "private-test-value")


class AccessCases(unittest.TestCase):
    def setUp(self):
        self.send = self.enterContext(patch.object(requests.adapters.HTTPAdapter, "send"))
        self.enterContext(patch.dict(os.environ, {
            "HTTPS_PROXY": "http://127.0.0.1:12345",
            "NO_PROXY": "",
        }, clear=True))
        self.enterContext(patch("requests.sessions.get_netrc_auth", return_value=None))

    @staticmethod
    def response(status, body):
        response = requests.Response()
        response.status_code = status
        response._content = body.encode()
        response._content_consumed = True
        return response

    def test_read_only_uses_same_proxy_as_post_without_reading_data(self):
        self.send.return_value = self.response(200, '{"object":"model","id":"demo-model"}')
        with patch("live_check.settings", return_value=FAKE), patch("live_check.load_snapshot") as load:
            with redirect_stdout(io.StringIO()):
                live_check.main(auth_only=True)
            load.assert_not_called()
        self.assertEqual(self.send.call_count, 1)
        probe = self.send.call_args
        request = probe.args[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url, "https://api.openai.com/v1/models/demo-model")
        self.assertIsNone(request.body)
        self.assertEqual(request.headers["Authorization"], "Bearer " + FAKE.key)
        self.send.return_value = self.response(401, '{"error":{"code":"invalid_api_key"}}')
        with self.assertRaises(ModelError):
            call_model(FAKE, "test", "test", [])
        for call in (probe, self.send.call_args):
            self.assertEqual(call.kwargs["proxies"]["https"], "http://127.0.0.1:12345")
            self.assertIs(call.kwargs["verify"], True)

    def test_failure_cannot_redirect_retry_or_expose_secret(self):
        redirect = self.response(302, "")
        # Requests prepares a potential next request even when redirects are off.
        redirect.url = "https://api.openai.com/v1/models/demo-model"
        redirect.request = requests.Request("GET", redirect.url).prepare()
        redirect.headers["Location"] = "https://elsewhere.invalid/"
        for response in [redirect, self.response(401, '{"error":{"code":"invalid_api_key","message":"private-test-value"}}'),
                         self.response(200, '{"object":"model","id":"wrong"}'), self.response(200, "<html>")]:
            with self.subTest(status=response.status_code):
                self.send.reset_mock()
                self.send.return_value = response
                with self.assertRaises(ModelError) as err:
                    check_model_access(FAKE)
                self.assertEqual(self.send.call_count, 1)
                self.assertNotIn(FAKE.key, str(err.exception))
                if response.status_code == 401:
                    self.assertIn("invalid_api_key", str(err.exception))

    def test_network_failures_are_distinguished_and_redacted(self):
        for error, hint in ((requests.exceptions.ProxyError, "代理"),
                            (requests.exceptions.SSLError, "TLS"),
                            (requests.ConnectTimeout, "连接超时"), (requests.ReadTimeout, "响应超时")):
            with self.subTest(error=error):
                self.send.reset_mock()
                self.send.side_effect = error(FAKE.key)
                with self.assertRaisesRegex(ModelError, hint) as err:
                    check_model_access(FAKE)
                self.assertNotIn(FAKE.key, str(err.exception))
                self.assertEqual(self.send.call_count, 1)

    def test_reject_unrelated_host_or_unsafe_model_before_request(self):
        for config in [replace(FAKE, endpoint="https://other.invalid/v1/chat/completions"),
                       replace(FAKE, model="../models"), replace(FAKE, model=FAKE.key)]:
            with self.assertRaises(ModelError):
                check_model_access(config)
        self.send.assert_not_called()

    def test_429_quota_and_spend_limits_are_specific_and_redacted(self):
        for code, hint in [
            ("insufficient_quota", "额度不足"),
            ("credit_balance_exhausted", "预付额度"),
            ("organization_spend_limit_exceeded", "组织已达到支出上限"),
            ("project_spend_limit_exceeded", "项目已达到支出上限"),
            ("api_key_spend_limit_exceeded", "密钥已达到支出上限"),
            ("organization_usage_limit_exceeded", "用量上限"),
            (None, "额度不足"),
        ]:
            with self.subTest(code=code):
                self.send.reset_mock()
                body = {"error": {"code": code, "type": "insufficient_quota", "message": FAKE.key}}
                self.send.return_value = self.response(429, json.dumps(body))
                with self.assertRaisesRegex(ModelError, hint) as err:
                    call_model(FAKE, "test", "test", [])
                self.assertIn("429", str(err.exception))
                self.assertNotIn(FAKE.key, str(err.exception))
                self.assertEqual(self.send.call_count, 1)

    def test_429_rate_limit_and_unrecognized_errors_are_safe(self):
        for body, delay, hint in [
            ('{"error":{"code":"rate_limit_exceeded"}}', "45", "45 秒"),
            ('{"error":{"code":"slow_down"}}', FAKE.key, "降低请求频率"),
            ('{"error":{"type":"rate_limit_error"}}', "999999999999", "降低请求频率"),
            ('{"error":{"code":"private-test-value"}}', "30", "未识别"),
            ('{"error":null}', "1", "未识别"),
            ("<html>private-test-value</html>", "1", "未识别"),
        ]:
            with self.subTest(hint=hint):
                self.send.reset_mock()
                response = self.response(429, body)
                response.headers["Retry-After"] = delay
                self.send.return_value = response
                with self.assertRaisesRegex(ModelError, hint) as err:
                    call_model(FAKE, "test", "test", [])
                self.assertNotIn(FAKE.key, str(err.exception))
                self.assertEqual(self.send.call_count, 1)
