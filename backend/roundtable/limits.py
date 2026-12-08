# -*- coding: utf-8 -*-
"""议事厅成本与防滥用限额：管理员统一配置，普通用户不能提升。"""
from __future__ import annotations

import math
from typing import Any, Dict

DEFAULT_LIMITS: Dict[str, int] = {
    "daily_meetings": 3,
    "max_active_meetings": 1,
    "max_participants": 6,
    "max_rounds": 2,
    "token_budget": 40000,
    "max_output_tokens_per_call": 2048,
    "daily_token_budget_per_user": 120000,
    "daily_token_budget": 300000,
}

_RANGES = {
    "daily_meetings": (1, 100),
    "max_active_meetings": (1, 10),
    "max_participants": (2, 12),
    "max_rounds": (1, 6),
    "token_budget": (1000, 1000000),
    "max_output_tokens_per_call": (256, 32768),
    "daily_token_budget_per_user": (1000, 10000000),
    "daily_token_budget": (1000, 100000000),
}


def normalize_limits(data: Any, *, base: Dict[str, int] | None = None) -> Dict[str, int]:
    if not isinstance(data, dict):
        raise ValueError("限额配置必须是 JSON 对象")
    result = dict(DEFAULT_LIMITS)
    if base:
        result.update({key: int(base.get(key, value)) for key, value in DEFAULT_LIMITS.items()})
    for key, (minimum, maximum) in _RANGES.items():
        if key not in data:
            continue
        try:
            value = int(data[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} 必须是整数") from exc
        if not minimum <= value <= maximum:
            raise ValueError(f"{key} 必须在 {minimum}-{maximum} 之间")
        result[key] = value
    return result


def estimate_tokens(value: Any) -> int:
    """保守估算：中日韩字符按 1 token，其余字符按 4 字符 1 token。"""
    text = value if isinstance(value, str) else str(value or "")
    cjk = sum(1 for char in text if ord(char) > 127)
    ascii_count = len(text) - cjk
    return max(1, math.ceil(cjk + ascii_count / 4))
