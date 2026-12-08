# -*- coding: utf-8 -*-
"""议事厅 Provider 接口：会议引擎只依赖结构化生成，不依赖具体厂商。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List


class BaseProvider(ABC):
    protocol = ""
    last_usage: Dict[str, int] = {}

    @abstractmethod
    def generate_json(self, messages: List[Dict[str, str]], slot: Dict[str, Any]) -> Dict[str, Any]:
        """返回 JSON 对象；调用失败必须抛出异常，由会议引擎转成链路错误。"""

    def test_connection(self, slot: Dict[str, Any]) -> str:
        result = self.generate_json([
            {"role": "system", "content": "你是连通性测试器。只返回 JSON 对象，不要 Markdown。"},
            {"role": "user", "content": '返回 {"ok": true}'},
        ], slot)
        if not isinstance(result, dict):
            raise ValueError("接口未返回 JSON 对象")
        return "连接成功"
