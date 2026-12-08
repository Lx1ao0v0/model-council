# -*- coding: utf-8 -*-
"""议事厅提示词与结构化输出校验；能力声明不等于授予工具权限。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from .speaking import SPEAKING_GUIDE

PERSONA_KEYS = ("trait", "quirk", "habit", "duty")
COMMON_RULES = """你是模型议事厅的一名正式席位，不是聊天助手。
始终使用中文。保持自己的性格、口吻、癖好和思维习惯，但必须履行推进义务。
只能声称使用自己档案中列出的能力；能力声明不是工具权限。你没有联网、检索或执行代码能力，不得编造来源、数据、引用或已完成的验证。
反对他人时必须指向具体主张，并给出可以执行的验证办法；没有证据时明确写出缺失证据。
每次发言都要提出一个能推进会议的下一步。只返回一个合法 JSON 对象，不要 Markdown。
""" + SPEAKING_GUIDE


def system_prompt(profile: Dict[str, Any]) -> str:
    persona = profile.get("persona") if isinstance(profile.get("persona"), dict) else {}
    lines = [COMMON_RULES, f"你的名字：{profile.get('name', '')}", f"你的职责：{profile.get('role', '')}"]
    lines += [f"{key}：{persona.get(key, '')}" for key in PERSONA_KEYS]
    lines.append("能力声明：" + "、".join(profile.get("capabilities") or []) or "无")
    return "\n".join(lines)


def _compact_history(history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """只保留最近两轮、每个席位最新主张，避免历史无限膨胀。"""
    if not history:
        return []
    rounds = sorted({int(item.get("round", 0)) for item in history})
    # 只剩一轮时没有「倒数第二轮」，退化为保留全部，避免越界。
    cutoff = rounds[-2] if len(rounds) >= 2 else 0
    latest: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for item in history:
        if int(item.get("round", 0)) < cutoff:
            continue
        participant_id = str(item.get("participant_id") or "")
        if participant_id not in latest:
            order.append(participant_id)
        latest[participant_id] = item
    return [latest[participant_id] for participant_id in order]


def _context(meeting: Dict[str, Any], history: List[Dict[str, Any]]) -> str:
    payload = {
        "topic": meeting["topic"], "goal": meeting.get("goal", ""),
        "constraints": meeting.get("constraints", []), "success_criteria": meeting.get("success_criteria", []),
        "user_messages": meeting.get("user_messages", []), "previous_rounds": _compact_history(history),
    }
    return json.dumps(payload, ensure_ascii=False)


def independent_messages(profile: Dict[str, Any], meeting: Dict[str, Any], history: List[Dict[str, Any]], round_no: int) -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt(profile)},
        {"role": "user", "content": _context(meeting, history) + f"\n现在是第 {round_no} 轮独立立论。你不能看到同轮其他席位的输出。用 80-180 个中文字符把判断、原因和下一步讲明白。\n"
         '严格返回：{"speech":"完整口语化发言","claim":"可被引用和质询的核心主张","advance":"明确的推进动作","stance":"当前立场"}'},
    ]


def challenge_messages(profile: Dict[str, Any], meeting: Dict[str, Any], history: List[Dict[str, Any]], round_no: int, target: Dict[str, Any]) -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt(profile)},
        {"role": "user", "content": _context(meeting, history) + f"\n现在是第 {round_no} 轮交叉质询。直接指出对方哪一条主张不成立、会卡在哪里，并给出可执行验证办法。不要泛泛而谈：\n"
         + json.dumps(target, ensure_ascii=False) + '\n严格返回：{"speech":"完整质询发言","claim":"你的质询主张","advance":"推进动作","verification":"可执行的验证办法","missing_evidence":"没有证据时填写缺失内容，有证据可留空"}'},
    ]


def synthesis_messages(profile: Dict[str, Any], meeting: Dict[str, Any], history: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt(profile)},
        {"role": "user", "content": _context(meeting, history) + "\n现在进入收敛与裁定。请用常人能直接听懂的话给出建议，保留分歧和未知，不得把未验证内容写成事实。\n"
         '严格返回：{"speech":"完整总结发言","claim":"结论摘要","advance":"下一步动作","decision":{"status":"proposed","recommendation":"建议","rationale":"理由","consensus":["共识"],"dissent":["分歧"],"unknowns":["未知"],"revisit_conditions":["重审条件"],"next_actions":["下一步"]}}'},
    ]


def require_text(result: Dict[str, Any], *keys: str, max_length: int = 4000) -> str:
    for key in keys:
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            # 模型输出不可信：超长字段截断，避免单条发言撑爆事件库与前端。
            return value.strip()[:max_length]
    raise ValueError("模型输出缺少必要字段：" + "/".join(keys))


def string_list(value: Any, *, max_items: int = 20, max_length: int = 300) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip()[:max_length] for item in value if str(item).strip()][:max_items]
