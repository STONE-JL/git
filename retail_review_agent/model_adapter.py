"""OpenAI-compatible Chat Completions transport. Never log request headers or error bodies."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests

CONFIG_PATH = Path(__file__).with_name(".env")
REQUIRED = ("RETAILPILOT_API_BASE", "RETAILPILOT_MODEL", "RETAILPILOT_API_KEY")


class ModelError(Exception):
    """Only locally authored messages may cross the UI boundary."""


@dataclass(frozen=True)
class Settings:
    endpoint: str
    model: str
    key: str = field(repr=False)


def settings(path=None):
    """Read project settings on demand. Do not export secrets into the process."""
    path = CONFIG_PATH if path is None else Path(path)
    values = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    except (OSError, UnicodeError):
        raise ModelError("无法读取本机 .env，请检查文件权限及 UTF-8 编码。") from None
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() in REQUIRED:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1].strip()
            values[key.strip()] = value
    # Never combine a credential from one profile with another profile's server.
    env = {key: os.getenv(key, "").strip() for key in REQUIRED}
    if any(env.values()):
        values = env
    missing = [name for name in REQUIRED if not values.get(name)]
    if missing:
        raise ModelError("请在同一份 .env 或环境变量中配置 " + "、".join(missing) + "。")
    base, model, token = (values[name] for name in REQUIRED)
    base = base.rstrip("/")
    try:
        url = urlsplit(base)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        valid = (url.scheme == "https" or (local and url.scheme == "http"))
        if (not valid or not url.hostname or url.username is not None or url.password is not None
                or url.query or url.fragment or url.port == 0 or any(c.isspace() for c in base)):
            raise ValueError
    except ValueError:
        raise ModelError("服务地址需要使用 HTTPS，不能包含账号、查询参数或片段。本机回环地址可使用 HTTP。") from None
    if any(c.isspace() for c in token) or not token.isascii():
        raise ModelError("密钥格式异常，请检查是否有空格或多余字符。")
    endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    return Settings(endpoint, model, token)


def _unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _auth_hint(response):
    # Provider messages may echo parts of a credential. Only match fixed codes.
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError, RecursionError):
        code = None
    if code == "invalid_api_key":
        return ("服务拒绝了当前密钥（invalid_api_key）。请确认 API 地址、模型名和密钥"
                "来自同一服务商，再在本机更换完整有效的密钥。")
    if code == "ip_not_authorized":
        return "当前请求 IP 未获授权，请检查服务商的项目 IP 白名单。"
    return "模型身份验证失败，请检查服务地址、密钥和项目权限。"


def call_model(config, instruction, question, tools):
    payload = {
        "model": config.model,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": question}],
        "tools": tools, "tool_choice": "auto", "stream": False,
    }
    try:
        response = requests.post(
            config.endpoint, headers={"Authorization": "Bearer " + config.key},
            json=payload, timeout=(8, 40), allow_redirects=False,
        )
    except requests.Timeout:
        raise ModelError("模型请求超时，请稍后重试。") from None
    except (requests.RequestException, UnicodeError, ValueError):
        raise ModelError("模型连接失败，请检查服务地址、网络及证书。") from None

    errors = {
        400: "请核对模型是否支持 Chat Completions 的 tools 参数。",
        403: "当前账号没有使用该模型的权限。",
        404: "请检查服务地址的版本路径和模型名称。",
        429: "服务限流或额度不足，请核对后再试。",
    }
    if response.status_code != 200:
        detail = (_auth_hint(response) if response.status_code == 401 else
                  errors.get(response.status_code, "服务暂不可用，请检查接口配置。"))
        raise ModelError(f"模型接口 HTTP {response.status_code}。{detail}")
    try:
        message = response.json()["choices"][0]["message"]
        calls = message["tool_calls"]
        if not isinstance(calls, list) or len(calls) != 1:
            raise ValueError
        call = calls[0]
        if call["type"] != "function":
            raise ValueError
        name = call["function"]["name"]
        raw = call["function"]["arguments"]
        if not isinstance(raw, str) or len(raw) > 2048:
            raise ValueError
        args = json.loads(raw, object_pairs_hook=_unique_keys)
        schema = next(t["function"]["parameters"] for t in tools if t["function"]["name"] == name)
        fields = schema["properties"]
        if (not isinstance(args, dict) or not set(schema["required"]) <= args.keys()
                or args.keys() - fields.keys()):
            raise ValueError
        for field_name, value in args.items():
            spec = fields[field_name]
            if spec["type"] == "integer":
                if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
                    raise ValueError
            elif not isinstance(value, str) or ("enum" in spec and value not in spec["enum"]):
                raise ValueError
        return name, args
    except (ValueError, KeyError, IndexError, TypeError, StopIteration, RecursionError):
        raise ModelError("没有收到唯一且合规的工具调用，已停止。请检查模型的工具调用能力或调整提问。") from None
