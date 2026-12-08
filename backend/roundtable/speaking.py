# -*- coding: utf-8 -*-
"""议事厅口语化表达规则，复用写作域“去 AI 味 / 说人话”标准。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

SPEAKING_GUIDE = """说人话，把事讲明白：
1. 先给判断，再讲原因；每句只承担一个意思。
2. 用具体名词、动作和结果，不用“推进、优化、提升、赋能、闭环、抓手、颗粒度、底层逻辑”等空话。
3. speech 控制在 80-180 个中文字符；claim 不超过 30 字；advance 不超过 40 字。
4. 像会议室里真人口述，不写文章摘要，不做三段式汇报，不堆排比。
5. 术语第一次出现就用一句大白话解释；能不用术语就不用。
6. 反对时直接指出哪一条不成立、会卡在哪里、用什么办法验证。
7. 不知道就明确说不知道，不编造来源、数据、案例或已完成验证。
8. 保留“可能、通常、尚无证据”等限定词，不把推测说成事实。"""

LOCAL_AI_TELLS = (
    "综上所述", "值得一提的是", "从某种意义上说", "深度解析", "一文看懂",
    "赋能", "抓手", "闭环", "颗粒度", "底层逻辑", "进一步提升",
    "系统性提升", "核心价值", "重要意义", "首先，其次，最后",
)

ADVISORY_SYMPTOMS = {
    "flat_sentence_rhythm", "over_questioning", "parallel_sentence_shape", "thin_material",
}


def human_voice_problems(text: str) -> List[str]:
    """优先调用写作域检测器；独立部署时退回本地词表。"""
    value = str(text or "").strip()
    if not value:
        return []
    try:
        from writing.quality import detect_ai_voice_symptoms

        report = detect_ai_voice_symptoms(value, register="narrative")
        return [
            item for item in (report.get("symptoms") or [])
            if item not in ADVISORY_SYMPTOMS
        ][:8]
    except Exception:
        return [phrase for phrase in LOCAL_AI_TELLS if phrase in value][:8]


def needs_plain_pass(result: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    for key in ("speech", "claim", "advance"):
        problems.extend(human_voice_problems(result.get(key, "")))
    decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
    problems.extend(human_voice_problems(decision.get("recommendation", "")))
    return list(dict.fromkeys(problems))


def polish_messages(original: Dict[str, Any], problems: List[str]) -> List[Dict[str, str]]:
    return [
        {
            "role": "system",
            "content": "你是中文议事记录编辑。只修改表达方式，不新增事实，不删观点，不改变结论。只返回一个合法 JSON 对象。",
        },
        {
            "role": "user",
            "content": (
                SPEAKING_GUIDE
                + "\n\n检测到的问题：" + "、".join(problems)
                + "\n\n把下面 JSON 中 speech、claim、advance 以及 decision.recommendation 改得更像真人口语，同时保持原意和证据边界："
                + json.dumps(original, ensure_ascii=False)
                + "\n\n严格返回原 JSON 的全部字段，不得新增字段。"
            ),
        },
    ]
