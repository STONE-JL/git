"""Offline tests for local inference. The adapter never reaches a live service here."""
from dataclasses import replace
import json
import os
import runpy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests

from agent import ask
from data import HERE, load_snapshot
from model_adapter import (LOCAL, PROVIDER, REQUIRED, ModelError, call_model,
                           check_model_access, settings)


class LocalModelCases(unittest.TestCase):
    def setUp(self):
        self.send = self.enterContext(patch.object(requests.adapters.HTTPAdapter, "send"))
        self.enterContext(patch.dict(os.environ, {"HTTP_PROXY": "http://localhost:1222",
                                                "ALL_PROXY": "http://localhost:1222"}, clear=True))

    def test_profile_isolated_from_remote_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text(f"{PROVIDER}=local\nRETAILPILOT_API_KEY=old-key\n", encoding="utf-8")
            env = dict(zip(REQUIRED, ["https://remote.invalid/v1", "demo", "private-value"]))
            with patch.dict(os.environ, env):
                self.assertEqual(settings(path), LOCAL)
                self.assertFalse(settings(path).key)
                os.environ[PROVIDER] = "typo"
                with self.assertRaises(ModelError):
                    settings(path)
                os.environ[PROVIDER] = "api"
                self.assertFalse(settings(path).local)
        self.send.assert_not_called()

    def test_local_call_omits_bearer_and_proxy_and_requires_tool(self):
        response = requests.Response()
        response.status_code = 200
        tool = {"type": "function", "function": {"name": "finish", "arguments": "{}"}}
        response._content = json.dumps({"choices": [{"message": {"tool_calls": [tool]}}]}).encode()
        self.send.return_value = response
        schema = {"type": "function", "function": {"name": "finish", "parameters": {
            "properties": {}, "required": []}}}
        result = call_model(LOCAL, "test", "test", [schema])
        self.assertEqual(result, ("finish", {}))
        self.send.assert_called_once()
        sent = self.send.call_args
        request = sent.args[0]
        self.assertEqual(request.url, "http://127.0.0.1:18081/v1/chat/completions")
        self.assertNotIn("Authorization", request.headers)
        self.assertFalse(sent.kwargs.get("proxies"))
        payload = json.loads(request.body)
        self.assertEqual(payload["tool_choice"], "required")
        self.assertFalse(payload["parallel_tool_calls"])
        self.assertEqual(payload["model"], LOCAL.model)
        self.assertEqual(payload["temperature"], 0)

        self.send.reset_mock()
        response.status_code = 302
        response.request = request
        response.url = request.url
        response.headers["Location"] = "https://remote.invalid/"
        with self.assertRaisesRegex(ModelError, "302"):
            call_model(LOCAL, "test", "test", [schema])
        self.send.assert_called_once()

    def test_local_profile_after_streamlit_module_reload(self):
        other = runpy.run_path(str(HERE / "model_adapter.py"))["LOCAL"]
        self.assertIsNot(type(other), type(LOCAL))
        for bad in (replace(other, key="secret"), replace(other, model="wrong"),
                    replace(other, endpoint="https://remote.invalid/")):
            with self.assertRaisesRegex(ModelError, "配置不匹配"):
                call_model(bad, "test", "test", [])
        self.send.assert_not_called()
        self.send.side_effect = requests.ConnectionError()
        with self.assertRaisesRegex(ModelError, "本机 Qwen"):
            call_model(other, "test", "test", [])
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0].url, LOCAL.endpoint)

    def test_local_service_down_does_not_fall_back_to_cloud(self):
        self.send.side_effect = requests.ConnectionError("do not print")
        with self.assertRaisesRegex(ModelError, "本机") as exc:
            call_model(LOCAL, "test", "test", [])
        self.assertNotIn("do not print", str(exc.exception))
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0].url, LOCAL.endpoint)

    def test_local_general_review_stops_after_verified_decomposition(self):
        data = load_snapshot(HERE.parent / "online_retail_project")
        for month in ("2011-08", "2011-11"):
            self.send.reset_mock()
            response = requests.Response()
            response.status_code = 200
            args = {"month": month, "focus": "general"}
            fn = {"name": "monthly_review", "arguments": json.dumps(args)}
            call = {"type": "function", "function": fn}
            response._content = json.dumps({"choices": [{"message": {"tool_calls": [call]}}]}).encode()
            self.send.return_value = response
            result = ask(f"{month} 的金额变化如何拆解？", snapshot=data, config=LOCAL)
            self.send.assert_called_once()
            self.assertEqual(result["calls"], 1)
            self.assertFalse(result["errors"])
            self.assertEqual(list(result["results"]),
                             ["get_monthly", "decompose_change", "compare_large_orders"])
            self.assertTrue({"F04", "F05"} <= result["citations"].keys())

    def test_cloud_auth_check_and_mixed_settings_fail_closed(self):
        with self.assertRaises(ModelError):
            check_model_access(LOCAL)
        for bad in (replace(LOCAL, key="unexpected"), replace(LOCAL, endpoint="https://remote.invalid/")):
            with self.assertRaises(ModelError):
                call_model(bad, "test", "test", [])
        self.send.assert_not_called()
