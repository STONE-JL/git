"""OpenAI-compatible Chat Completions transport. Never log request headers or error bodies."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

if __package__:
    from .events import current_run
else:
    from events import current_run

CONFIG_PATH = Path(__file__).with_name(".env")
REQUIRED = ("RETAILPILOT_API_BASE", "RETAILPILOT_MODEL", "RETAILPILOT_API_KEY")


class ModelError(Exception):
    """Only locally authored messages may cross the UI boundary."""


@dataclass(frozen=True)
class Settings:
    endpoint: str
    model: str
    key: str = field(repr=False)
    local: bool = False


PROVIDER = "RETAILPILOT_PROVIDER"
LOCAL = Settings("http://127.0.0.1:18081/v1/chat/completions", "qwen3-4b-instruct-2507", "", local=True)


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
        if sep and key.strip() in (*REQUIRED, PROVIDER):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1].strip()
            values[key.strip()] = value
    provider = (os.getenv(PROVIDER, "").strip() or values.get(PROVIDER, "api")).lower()
    if provider == "local":
        return LOCAL
    if provider != "api":
        raise ModelError("RETAILPILOT_PROVIDER 仅支持 local 或 api，已停止请求。")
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


def _limit_hint(response):
    """Classify HTTP 429 without exposing raw provider messages, IDs or headers."""
    unknown = "未识别具体限制，请核对 API 额度和请求速率。"
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return unknown
    if not isinstance(error, dict):
        return unknown
    code, kind = error.get("code"), error.get("type")
    limits = {
        "credit_balance_exhausted": "组织的预付额度已用完，请核对 API 余额。",
        "organization_spend_limit_exceeded": "组织已达到支出上限。",
        "project_spend_limit_exceeded": "项目已达到支出上限。",
        "api_key_spend_limit_exceeded": "当前 API 密钥已达到支出上限。",
        "organization_usage_limit_exceeded": "组织已达到 API 用量上限。",
    }
    if isinstance(code, str) and code in limits:
        return f"（{code}）{limits[code]}"
    if code in ("rate_limit_exceeded", "slow_down") or kind == "rate_limit_error":
        delay = response.headers.get("Retry-After")
        if isinstance(delay, str) and re.fullmatch(r"[0-9]{1,6}", delay):
            return f"请求速率受限，请至少等待 {int(delay)} 秒后再试。"
        return "请求速率受限，请降低请求频率后再试。"
    if code == "insufficient_quota" or kind == "insufficient_quota":
        return "（insufficient_quota）API 可用额度不足，请核对所属组织的余额和用量限制。"
    return unknown


def _local_request(config, payload):
    """Never forward credentials, use the system proxy or fail over to a paid provider."""
    # Streamlit can reload a module while another still holds the previous
    # Settings class. Compare the entire local profile across class versions.
    if (config.local is not True or config.endpoint != LOCAL.endpoint
            or config.model != LOCAL.model or config.key != ""):
        raise ModelError("本地模型配置不匹配，未发送请求。")
    if payload is None:
        raise ModelError("本地模式不需要云端鉴权。可运行 live_check.py --orders-only 验证工具调用。")
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(LOCAL.endpoint, json=payload, timeout=(3, 120),
                                    allow_redirects=False)
    except requests.Timeout:
        raise ModelError("本地模型响应超时，请检查电脑负载后再试。") from None
    except requests.RequestException:
        raise ModelError("本机 Qwen 服务未连接。请在项目目录运行 .\\start_local.ps1。") from None
    if response.status_code != 200:
        raise ModelError(f"本地推理服务 HTTP {response.status_code}，请确认模型已加载并支持工具调用。")
    return response


def _request(config, *, payload=None):
    """Local calls never inherit remote transport settings."""
    if config.local:
        return _local_request(config, payload)
    headers = {"Authorization": "Bearer " + config.key}
    try:
        if payload is None:
            if config.endpoint != "https://api.openai.com/v1/chat/completions":
                raise ModelError("只读模型检查仅支持 OpenAI 官方接口，未发送请求。")
            if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", config.model)
                    or config.model.startswith("sk-") or config.key == config.model):
                raise ModelError("请核对模型标识，未发送请求。")
            response = requests.get(
                "https://api.openai.com/v1/models/" + config.model, headers=headers,
                timeout=(8, 20), allow_redirects=False,
            )
        else:
            response = requests.post(
                config.endpoint, headers=headers, json=payload, timeout=(8, 40), allow_redirects=False,
            )
    except requests.exceptions.ProxyError:
        raise ModelError("代理连接失败，请检查当前进程的代理设置和本机代理服务。") from None
    except requests.exceptions.SSLError:
        raise ModelError("TLS 证书校验或握手失败，请检查证书和网络配置。") from None
    except requests.ConnectTimeout:
        raise ModelError("建立连接超时，未能确认鉴权结果。") from None
    except requests.ReadTimeout:
        raise ModelError("等待响应超时，未能确认请求结果。") from None
    except requests.Timeout:
        raise ModelError("模型请求超时，请稍后重试。") from None
    except (requests.RequestException, UnicodeError, ValueError):
        raise ModelError("模型连接失败，请检查服务地址、网络及证书。") from None

    errors = {
        400: "请核对模型是否支持 Chat Completions 的 tools 参数。",
        403: "服务拒绝访问，请检查当前项目的接口和模型权限。",
        404: "请检查服务地址的版本路径和模型名称。",
    }
    if response.status_code != 200:
        if response.status_code == 401:
            detail = _auth_hint(response)
        elif response.status_code == 429:
            detail = _limit_hint(response)
        else:
            detail = errors.get(response.status_code, "服务暂不可用，请检查接口配置。")
        raise ModelError(f"模型接口 HTTP {response.status_code}。{detail}")
    return response


def check_model_access(config):
    """Fetch metadata once. Success does not imply permission to generate answers."""
    response = _request(config)
    try:
        data = response.json()
        if not isinstance(data, dict) or data.get("object") != "model" or data.get("id") != config.model:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise ModelError("模型信息与配置不匹配或响应异常，无法确认模型访问权限。") from None


def call_model(config, instruction, question, tools):
    payload = {
        "model": config.model,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": question}],
        "tools": tools, "tool_choice": "auto", "stream": False,
    }
    if config.local:
        payload.update(temperature=0, max_tokens=256, tool_choice="required",
                       parallel_tool_calls=False)
    run = current_run()
    if run is not None:
        if run.calls >= 2:
            raise ModelError("已达到本轮模型请求上限。")
        run.calls += 1
    try:
        response = _request(config, payload=payload)
        body = response.json()
    except (ModelError, ValueError, RecursionError) as exc:
        if run is not None:
            run.tokens = None
        if isinstance(exc, ModelError):
            raise
        raise ModelError("模型响应无法解析，已停止。") from None
    if run is not None:
        run.usage(body)
    try:
        message = body["choices"][0]["message"]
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
