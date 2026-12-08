# -*- coding: utf-8 -*-
"""Provider 注册表：新增协议只需注册实现类。"""
from __future__ import annotations

from typing import Any, Dict

from .anthropic_messages import AnthropicMessagesProvider
from .base import BaseProvider
from .openai_compatible import OpenAICompatibleProvider

PROVIDERS = {"openai_compatible": OpenAICompatibleProvider, "anthropic_messages": AnthropicMessagesProvider}


def get_provider(protocol: str) -> BaseProvider:
    key = str(protocol or "openai_compatible")
    if key not in PROVIDERS:
        raise ValueError(f"不支持的 API 协议：{key}")
    return PROVIDERS[key]()


def validate_slot(data: Any, *, require_key: bool = True) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("请求体必须是 JSON 对象")
    item = dict(data)
    item["name"] = str(item.get("name") or "").strip()
    item["base_url"] = str(item.get("base_url") or "").strip()
    item["model"] = str(item.get("model") or "").strip()
    if not item["name"]:
        raise ValueError("请填写槽口名称")
    if not item["base_url"] or not item["model"]:
        raise ValueError("请填写服务地址和模型名")
    protocol = str(item.get("protocol") or "openai_compatible")
    get_provider(protocol)
    item["protocol"] = protocol
    if require_key and not str(item.get("api_key") or "").strip():
        raise ValueError("请填写 API Key")
    try:
        item["temperature"] = max(0.0, min(2.0, float(item.get("temperature", 0.7))))
        item["max_tokens"] = max(64, min(32768, int(item.get("max_tokens", 2048))))
        item["timeout"] = max(5, min(300, int(item.get("timeout", 60))))
    except (TypeError, ValueError) as exc:
        raise ValueError("温度、输出上限或超时参数不合法") from exc
    return item
