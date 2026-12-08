# -*- coding: utf-8 -*-
"""OpenAI 兼容 Chat Completions Provider，供任意中转站复用。"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Dict, List
from urllib.parse import urlsplit, urlunsplit

import httpx

from .base import BaseProvider


class ProviderError(RuntimeError):
    """可安全展示给管理员的调用错误（不包含密钥）。"""


def normalize_base_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("请填写 API 服务地址")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("API 服务地址必须是有效的 HTTP/HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("API 服务地址不能包含账号、查询参数或片段")
    try:
        _ = parts.port
    except ValueError as exc:
        raise ValueError("API 服务地址端口不合法") from exc
    path = parts.path.rstrip("/")
    if not path:
        path = "/v1"
    elif not path.endswith(("/v1", "/chat/completions")):
        path += "/v1"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def chat_endpoint(base_url: str) -> str:
    url = normalize_base_url(base_url)
    return url if url.endswith("/chat/completions") else url + "/chat/completions"


def _safe_error(exc: Exception, api_key: str) -> str:
    text = str(exc)
    if api_key:
        text = text.replace(api_key, "****")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:400] or exc.__class__.__name__


TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


def post_with_retry(endpoint: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: float,
                    *, attempts: int = 3, sleeper: Callable[[float], None] | None = None) -> Any:
    """对超时、连接失败和常见限流/网关错误自动退避重试。"""
    wait = sleeper or time.sleep
    last_error: Exception | None = None
    last_response = None
    for attempt in range(1, attempts + 1):
        try:
            response = httpx.post(endpoint, headers=headers, json=payload, timeout=timeout)
            if response.status_code in TRANSIENT_STATUS and attempt < attempts:
                retry_after = str(response.headers.get("Retry-After") or "").strip()
                try:
                    delay = float(retry_after)
                except ValueError:
                    delay = float(attempt)
                wait(min(8.0, max(0.5, delay)))
                last_response = response
                continue
            return response
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt >= attempts:
                raise ProviderError(f"API 暂时不可用，已自动重试 {attempts} 次：{_safe_error(exc, '')}") from exc
            wait(float(attempt))
    if last_response is not None:
        raise ProviderError(f"API 暂时不可用，已自动重试 {attempts} 次：HTTP {last_response.status_code}")
    raise ProviderError(f"API 暂时不可用，已自动重试 {attempts} 次：{last_error or '未知网络错误'}")


def _extract_json(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise ProviderError("模型没有返回 JSON，请检查模型是否遵循输出格式") from None
        try:
            value = json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise ProviderError("模型返回的 JSON 无法解析") from exc
    if not isinstance(value, dict):
        raise ProviderError("模型返回的 JSON 不是对象")
    return value


class OpenAICompatibleProvider(BaseProvider):
    protocol = "openai_compatible"

    def _post(self, endpoint: str, payload: Dict[str, Any], slot: Dict[str, Any], api_key: str) -> str:
        self.last_usage = {}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        try:
            response = post_with_retry(endpoint, payload, headers, float(slot.get("timeout") or 60))
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise ProviderError("无法连接 API：请检查服务地址、网络或超时设置") from exc
        if response.status_code >= 400:
            detail = response.text[:300]
            if api_key:
                detail = detail.replace(api_key, "****")
            raise ProviderError(f"API 返回 HTTP {response.status_code}：{detail}")
        try:
            body = response.json()
            usage = body.get("usage") if isinstance(body, dict) else None
            if isinstance(usage, dict):
                self.last_usage = {key: int(usage.get(key) or 0) for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("API 响应缺少 choices[0].message.content") from exc
        if isinstance(content, list):
            content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("API 返回空内容，可能是模型推理耗尽 token，请调大输出上限")
        return content

    def generate_json(self, messages: List[Dict[str, str]], slot: Dict[str, Any]) -> Dict[str, Any]:
        api_key = str(slot.get("api_key") or "").strip()
        model = str(slot.get("model") or "").strip()
        if not api_key or not model:
            raise ProviderError("API Key 和模型名不能为空")
        endpoint = chat_endpoint(slot.get("base_url", ""))
        base: Dict[str, Any] = {
            "model": model, "messages": messages, "stream": False,
            "temperature": float(slot.get("temperature", 0.7)),
            "max_tokens": int(slot.get("max_tokens", 2048)),
        }
        try:
            content = self._post(endpoint, {**base, "response_format": {"type": "json_object"}}, slot, api_key)
            return _extract_json(content)
        except ProviderError as exc:
            # 部分中转站不支持 response_format；仅在该参数被拒时降级重试一次。
            if "response_format" not in str(exc) and "json_object" not in str(exc):
                raise
            try:
                content = self._post(endpoint, base, slot, api_key)
                return _extract_json(content)
            except ProviderError as fallback:
                raise ProviderError(_safe_error(fallback, api_key)) from fallback

    def test_connection(self, slot: Dict[str, Any]) -> str:
        # 兼容只支持文本、不支持 JSON 模式的低成本中转站。
        api_key = str(slot.get("api_key") or "").strip()
        model = str(slot.get("model") or "").strip()
        if not api_key or not model:
            raise ProviderError("API Key 和模型名不能为空")
        content = self._post(chat_endpoint(slot.get("base_url", "")), {
            "model": model, "messages": [{"role": "user", "content": "请只回复 OK"}],
            "max_tokens": min(64, int(slot.get("max_tokens") or 64)), "temperature": 0, "stream": False,
        }, slot, api_key)
        if not content.strip():
            raise ProviderError("接口返回空内容")
        return "连接成功"
