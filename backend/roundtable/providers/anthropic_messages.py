# -*- coding: utf-8 -*-
"""Anthropic Messages 兼容 Provider，用于 Claude 及兼容中转接口。"""
from __future__ import annotations

from typing import Any, Dict, List
from urllib.parse import urlsplit, urlunsplit

import httpx

from .base import BaseProvider
from .openai_compatible import ProviderError, _extract_json, post_with_retry


def normalize_messages_url(value: str) -> str:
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
    elif not path.endswith(("/v1", "/messages")):
        path += "/v1"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def messages_endpoint(base_url: str) -> str:
    url = normalize_messages_url(base_url)
    return url if url.endswith("/messages") else url + "/messages"


class AnthropicMessagesProvider(BaseProvider):
    protocol = "anthropic_messages"

    def generate_json(self, messages: List[Dict[str, str]], slot: Dict[str, Any]) -> Dict[str, Any]:
        api_key = str(slot.get("api_key") or "").strip()
        model = str(slot.get("model") or "").strip()
        if not api_key or not model:
            raise ProviderError("API Key 和模型名不能为空")
        system_parts = [str(item.get("content") or "") for item in messages if item.get("role") == "system"]
        conversation = [{"role": item.get("role"), "content": str(item.get("content") or "")}
                        for item in messages if item.get("role") in {"user", "assistant"}]
        if not conversation:
            raise ProviderError("Messages 接口至少需要一条用户消息")
        payload: Dict[str, Any] = {
            "model": model, "messages": conversation, "stream": False,
            "temperature": float(slot.get("temperature", 0.7)),
            "max_tokens": int(slot.get("max_tokens", 2048)),
        }
        if system_parts:
            payload["system"] = "\n".join(system_parts)
        headers = {
            "x-api-key": api_key, "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        self.last_usage = {}
        try:
            response = post_with_retry(messages_endpoint(slot.get("base_url", "")), payload, headers,
                                       float(slot.get("timeout") or 60))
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
            blocks = body["content"]
            content = "".join(str(block.get("text") or "") for block in blocks if isinstance(block, dict))
            usage = body.get("usage") if isinstance(body, dict) else None
            if isinstance(usage, dict):
                prompt = int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0)
                completion = int(usage.get("output_tokens") or 0)
                self.last_usage = {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("API 响应缺少 content 文本块") from exc
        if not content.strip():
            raise ProviderError("API 返回空内容，可能是模型推理耗尽 token，请调大输出上限")
        return _extract_json(content)
