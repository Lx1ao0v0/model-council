# -*- coding: utf-8 -*-
"""会议引擎：独立链路、阶段状态机、暂停/结束与持久化 SSE 事件。"""
from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import db
from .defaults import HOST_PROFILE
from .limits import estimate_tokens
from .prompts import challenge_messages, independent_messages, require_text, string_list, synthesis_messages
from .providers import get_provider
from .speaking import needs_plain_pass, polish_messages


class MeetingError(RuntimeError):
    pass


class MeetingNotFound(MeetingError):
    """会议不存在或不属于当前用户；对外统一 404，避免泄露会议是否存在。"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _safe(message: Any, slot: Dict[str, Any]) -> str:
    text = str(message)
    key = str(slot.get("api_key") or "")
    return (text.replace(key, "****") if key else text)[:500]


class _Runtime:
    def __init__(self, snapshot: Dict[str, Any]):
        self.snapshot = snapshot
        self.condition = threading.Condition(threading.RLock())
        self.paused = False
        self.stopping = False
        self.skip_phase = False
        self.budget_exceeded = False
        self.bypass_user_limits = False
        self.limits: Dict[str, int] = {}
        self.thread: Optional[threading.Thread] = None


class MeetingManager:
    def __init__(self):
        self._runtimes: Dict[str, _Runtime] = {}
        self._create_lock = threading.Lock()

    def _check_quota(self, owner_id: int, limits: Dict[str, int], participant_count: int, max_rounds: int) -> None:
        if participant_count > limits["max_participants"]:
            raise MeetingError(f"单次会议最多 {limits['max_participants']} 个席位")
        if max_rounds > limits["max_rounds"]:
            raise MeetingError(f"当前最多进行 {limits['max_rounds']} 轮，请联系管理员调整限额")
        if db.count_active_meetings(owner_id) >= limits["max_active_meetings"]:
            raise MeetingError("你已有正在进行的会议，请先结束或等待完成")
        if db.count_user_meetings_today(owner_id) >= limits["daily_meetings"]:
            raise MeetingError(f"今日会议次数已用完（每日 {limits['daily_meetings']} 次），明天再来")

    def create(self, owner_id: int, body: Dict[str, Any], *, start: bool = True, bypass_limits: bool = False) -> Dict[str, Any]:
        topic = str(body.get("topic") or "").strip()
        participant_ids = body.get("participants")
        if not topic:
            raise MeetingError("请填写会议议题")
        if len(topic) > 500:
            raise MeetingError("会议议题不能超过 500 字")
        if not isinstance(participant_ids, list) or len(participant_ids) < 2 or not all(isinstance(item, str) and item.strip() for item in participant_ids):
            raise MeetingError("至少选择两个不同席位")
        participant_ids = [item.strip() for item in participant_ids]
        if len(set(participant_ids)) < 2:
            raise MeetingError("至少选择两个不同席位")
        if len(participant_ids) > 12:
            raise MeetingError("单次会议最多 12 个席位")
        try:
            max_rounds = int(body.get("max_rounds", db.get_limits()["max_rounds"]))
        except (TypeError, ValueError) as exc:
            raise MeetingError("max_rounds 必须是整数") from exc
        if not 1 <= max_rounds <= 6:
            raise MeetingError("max_rounds 必须在 1-6 之间")
        limits = db.get_limits()
        if not bypass_limits:
            self._check_quota(owner_id, limits, len(participant_ids), max_rounds)
        try:
            token_budget = int(body.get("token_budget", limits["token_budget"]))
        except (TypeError, ValueError) as exc:
            raise MeetingError("token_budget 必须是整数") from exc
        token_budget = max(1000, min(token_budget, limits["token_budget"]))
        constraints = string_list(body.get("constraints"))[:10]
        success = string_list(body.get("success_criteria"))[:10]
        goal = str(body.get("goal") or "").strip()
        if len(goal) > 1000 or any(len(item) > 300 for item in constraints + success):
            raise MeetingError("目标或约束过长，请精简后再创建会议")
        profiles: List[Dict[str, Any]] = []
        participants: List[Dict[str, Any]] = []
        chains: List[Dict[str, Any]] = []
        slots: Dict[str, Dict[str, Any]] = {}
        for participant_id in participant_ids:
            profile = db.get_participant(str(participant_id))
            if not profile or not profile["enabled"]:
                raise MeetingError(f"席位不存在或已停用：{participant_id}")
            slot = db.get_provider(profile["provider_slot_id"], include_secret=True) if profile["provider_slot_id"] else None
            if not slot or not slot["enabled"] or not slot.get("api_key"):
                raise MeetingError(f"席位 {profile['name']} 尚未绑定可用的 API 槽口")
            profiles.append(profile)
            slots[profile["id"]] = slot
            participants.append({
                "id": profile["id"], "name": profile["name"],
                # 铭牌固定显示席位档案的展示名，真实型号另存 model_id，避免开会前后名字跳变
                "model": profile["model_label"] or slot["model"], "model_id": slot["model"],
                "model_label": profile["model_label"], "role": profile["role"], "avatar": profile["avatar"],
                "color": profile["color"], "status": "idle", "stance": "未表态",
                "persona": profile["persona"], "capabilities": profile["capabilities"],
            })
            chains.append({"id": "chain-" + profile["id"], "participant_id": profile["id"],
                           "provider": slot["name"], "status": "idle", "isolated": True, "detail": ""})
        host_slot_id = db.get_setting("host_provider_slot_id")
        host_slot = db.get_provider(host_slot_id, include_secret=True) if host_slot_id else None
        if host_slot and host_slot["enabled"] and host_slot.get("api_key"):
            slots["host"] = host_slot
        meeting_id = "RT-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        snapshot = {
            "id": meeting_id, "owner_id": owner_id, "topic": topic,
            "goal": goal, "constraints": constraints,
            "success_criteria": success, "max_rounds": max_rounds, "current_round": 0,
            "phase": "lobby", "status": "running", "seq": 0, "participants": participants,
            "chains": chains, "user_messages": [], "created_at": _now(),
            "token_budget": token_budget, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
        }
        # 最终落库前在进程内原子复核，避免并发请求同时穿过次数检查。
        with self._create_lock:
            if not bypass_limits:
                self._check_quota(owner_id, limits, len(participant_ids), max_rounds)
            db.create_meeting(snapshot)
        runtime = _Runtime(copy.deepcopy(snapshot))
        runtime.slots = slots  # type: ignore[attr-defined]
        runtime.profiles = {p["id"]: p for p in profiles}  # type: ignore[attr-defined]
        runtime.limits = limits
        runtime.bypass_user_limits = bypass_limits
        self._runtimes[meeting_id] = runtime
        runtime._emit = lambda *args, **kwargs: self._emit(runtime, *args, **kwargs)  # type: ignore[attr-defined]
        runtime._emit("meeting.created", "lobby", {"meeting": copy.deepcopy(runtime.snapshot)})
        if start:
            self.start(runtime)
        return copy.deepcopy(runtime.snapshot)

    def start(self, runtime: _Runtime) -> None:
        runtime.thread = threading.Thread(target=self._run, args=(runtime,), name=f"roundtable-{runtime.snapshot['id']}", daemon=True)
        runtime.thread.start()

    def get(self, meeting_id: str, owner_id: int) -> Optional[Dict[str, Any]]:
        row = db.get_meeting(meeting_id, owner_id=owner_id)
        if not row:
            return None
        row["snapshot"]["seq"] = row["seq"]
        return row["snapshot"]

    def events(self, meeting_id: str, owner_id: int, after_seq: int = 0) -> Optional[List[Dict[str, Any]]]:
        if not db.get_meeting(meeting_id, owner_id=owner_id):
            return None
        return db.list_events(meeting_id, after_seq)

    def list_meetings(self, owner_id: int) -> List[Dict[str, Any]]:
        return db.list_meetings(owner_id)

    def control(self, meeting_id: str, owner_id: int, action: str) -> Dict[str, Any]:
        if not db.get_meeting(meeting_id, owner_id=owner_id):
            raise MeetingNotFound("会议不存在")
        runtime = self._runtimes.get(meeting_id)
        if not runtime:
            raise MeetingError("该历史会议已结束，不能继续控制")
        with runtime.condition:
            if action == "pause":
                runtime.paused = True
                runtime.snapshot["status"] = "paused"
            elif action == "resume":
                runtime.paused = False
                runtime.snapshot["status"] = "running"
            elif action == "advance":
                runtime.skip_phase = True
            elif action == "end":
                runtime.stopping = True
                runtime.end_reason = "ended"  # type: ignore[attr-defined]
                runtime.snapshot["status"] = "completed"
            else:
                raise MeetingError("未知控制动作")
            db.save_meeting_snapshot(meeting_id, runtime.snapshot)
            runtime.condition.notify_all()
        return {"accepted": True, "request_id": uuid.uuid4().hex}

    def send_message(self, meeting_id: str, owner_id: int, text: str) -> Dict[str, Any]:
        text = str(text or "").strip()
        if not text or len(text) > 240:
            raise MeetingError("插话内容需为 1-240 字")
        if not db.get_meeting(meeting_id, owner_id=owner_id):
            raise MeetingNotFound("会议不存在")
        runtime = self._runtimes.get(meeting_id)
        if not runtime or runtime.stopping:
            raise MeetingError("会议已结束")
        with runtime.condition:
            message_id = "S-USER-" + uuid.uuid4().hex[:10]
            runtime.snapshot.setdefault("user_messages", []).append({"at": _now(), "text": text})
            self._emit(runtime, "speech.started", runtime.snapshot["phase"], {
                "speech_id": message_id, "chain_id": None,
                "participant_id": "user", "action": "user", "target_claim_id": None,
            })
            self._emit(runtime, "speech.completed", runtime.snapshot["phase"], {
                "speech_id": message_id, "chain_id": None, "claim": text,
                "advance": "插话已纳入后续提示词，作为本轮硬约束。", "evidence_ids": [],
                "target_claim_id": None, "resolution": None,
            })
        return {"accepted": True, "request_id": uuid.uuid4().hex}

    def _emit(self, runtime: _Runtime, event_type: str, phase: str, payload: Dict[str, Any]) -> None:
        with runtime.condition:
            runtime.snapshot["seq"] += 1
            event = {"meeting_id": runtime.snapshot["id"], "seq": runtime.snapshot["seq"],
                     "type": event_type, "at": _now(), "phase": phase, "payload": payload}
            db.append_event(runtime.snapshot["id"], event, runtime.snapshot)
            runtime.condition.notify_all()

    def _participant(self, runtime: _Runtime, participant_id: str) -> Dict[str, Any]:
        return next(p for p in runtime.snapshot["participants"] if p["id"] == participant_id)

    def _chain(self, runtime: _Runtime, participant_id: str) -> Dict[str, Any]:
        return next(c for c in runtime.snapshot["chains"] if c["participant_id"] == participant_id)

    def _status(self, runtime: _Runtime, participant_id: str, status: str) -> None:
        target = self._participant(runtime, participant_id) if participant_id != "host" else None
        if target:
            target["status"] = status
        self._emit(runtime, "participant.status", runtime.snapshot["phase"], {"participant_id": participant_id, "status": status})

    def _chain_status(self, runtime: _Runtime, participant_id: str, status: str, detail: str = "") -> None:
        chain = self._chain(runtime, participant_id)
        chain["status"], chain["detail"] = status, detail
        self._emit(runtime, "chain.updated", runtime.snapshot["phase"], {"chain_id": chain["id"], "status": status, "detail": detail})

    def _wait(self, runtime: _Runtime) -> bool:
        with runtime.condition:
            while runtime.paused and not runtime.stopping:
                runtime.condition.wait(timeout=1)
            return not runtime.stopping

    def _phase(self, runtime: _Runtime, phase: str, round_no: int) -> bool:
        if not self._wait(runtime):
            return False
        runtime.snapshot["phase"], runtime.snapshot["current_round"] = phase, round_no
        runtime.skip_phase = False
        self._emit(runtime, "phase.changed", phase, {"phase": phase, "round": round_no})
        return True

    def _reserve_budget(self, runtime: _Runtime, messages: List[Dict[str, str]], slot: Dict[str, Any]) -> tuple[Dict[str, Any], int, str, int]:
        remaining = int(runtime.snapshot["token_budget"]) - int(runtime.snapshot["total_tokens"])
        input_estimate = estimate_tokens(json.dumps(messages, ensure_ascii=False))
        output_cap = min(int(slot.get("max_tokens") or 2048), int(runtime.limits["max_output_tokens_per_call"]))
        if remaining - input_estimate < min(64, output_cap):
            runtime.budget_exceeded = True
            raise MeetingError("本次会议 Token 预算已耗尽，已停止后续模型调用")
        output_cap = min(output_cap, remaining - input_estimate)
        reservation = input_estimate + output_cap
        reason, day = db.reserve_daily_tokens(
            int(runtime.snapshot["owner_id"]), reservation, runtime.limits,
            bypass_user=runtime.bypass_user_limits,
        )
        if reason:
            runtime.budget_exceeded = True
            raise MeetingError(reason)
        limited_slot = dict(slot)
        limited_slot["max_tokens"] = max(64, output_cap)
        return limited_slot, input_estimate, day, reservation

    def _record_usage(self, runtime: _Runtime, usage: Dict[str, int], input_estimate: int, output: str) -> tuple[int, int, int]:
        prompt_tokens = int(usage.get("prompt_tokens") or input_estimate)
        completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(output))
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        runtime.snapshot["prompt_tokens"] += prompt_tokens
        runtime.snapshot["completion_tokens"] += completion_tokens
        runtime.snapshot["total_tokens"] += total_tokens
        if runtime.snapshot["total_tokens"] >= runtime.snapshot["token_budget"]:
            runtime.budget_exceeded = True
        return prompt_tokens, completion_tokens, total_tokens

    def _call(self, runtime: _Runtime, participant_id: str, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        slot = runtime.slots[participant_id]  # type: ignore[attr-defined]
        profile = HOST_PROFILE if participant_id == "host" else runtime.profiles[participant_id]  # type: ignore[attr-defined]
        limited_slot, input_estimate, ledger_day, reservation = self._reserve_budget(runtime, messages, slot)
        try:
            # 状态事件也可能写库失败：必须留在 try 内，否则已预留额度无法对账。
            self._status(runtime, participant_id, "thinking")
            if participant_id != "host":
                self._chain_status(runtime, participant_id, "active", "独立会话调用中")
            provider = get_provider(limited_slot["protocol"])
            result = provider.generate_json(messages, limited_slot)
        except Exception as exc:
            _prompt, _completion, total = self._record_usage(runtime, {}, input_estimate, "")
            db.reconcile_daily_tokens(ledger_day, int(runtime.snapshot["owner_id"]), reservation, total, bypass_user=runtime.bypass_user_limits)
            message = _safe(exc, slot)
            if participant_id != "host":
                self._chain_status(runtime, participant_id, "error", message)
                self._status(runtime, participant_id, "offline")
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": f"{profile['name']} 调用失败：{message}"})
            raise
        _prompt, _completion, total = self._record_usage(runtime, getattr(provider, "last_usage", {}), input_estimate, json.dumps(result, ensure_ascii=False))
        db.reconcile_daily_tokens(ledger_day, int(runtime.snapshot["owner_id"]), reservation, total, bypass_user=runtime.bypass_user_limits)
        if runtime.budget_exceeded:
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": "本次会议 Token 预算已耗尽，将在当前发言后停止"})
        return result

    def _plain_pass(self, runtime: _Runtime, participant_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
        """命中写作域症状时做一次有界润色；失败则保留原输出。"""
        problems = needs_plain_pass(result)
        if not problems:
            return result
        try:
            polished = self._call(runtime, participant_id, polish_messages(result, problems))
        except Exception:
            return result
        return polished if isinstance(polished, dict) else result

    def _speech(self, runtime: _Runtime, participant_id: str, result: Dict[str, Any], *, action: str,
                claim_id: str = "", target_claim_id: str = "", verification: str = "", missing: str = "") -> None:
        speech = require_text(result, "speech")
        claim = require_text(result, "claim", max_length=500)
        advance = require_text(result, "advance", max_length=500)
        speech_id = "S-" + uuid.uuid4().hex[:12]
        chain_id = None if participant_id == "host" else self._chain(runtime, participant_id)["id"]
        self._status(runtime, participant_id, "speaking")
        self._emit(runtime, "speech.started", runtime.snapshot["phase"], {
            "speech_id": speech_id, "chain_id": chain_id, "participant_id": participant_id,
            "action": action, "target_claim_id": target_claim_id or None,
        })
        for index in range(0, len(speech), 36):
            self._emit(runtime, "speech.delta", runtime.snapshot["phase"], {"speech_id": speech_id, "chain_id": chain_id, "delta": speech[index:index + 36]})
        payload = {"speech_id": speech_id, "chain_id": chain_id, "claim_id": claim_id or None,
                   "claim": claim, "advance": advance, "evidence_ids": [], "target_claim_id": target_claim_id or None,
                   "resolution": "reserved" if action == "challenge" and missing else None}
        self._emit(runtime, "speech.completed", runtime.snapshot["phase"], payload)
        if action == "challenge":
            self._emit(runtime, "challenge.created", runtime.snapshot["phase"], {
                "challenge_id": "CH-" + uuid.uuid4().hex[:10], "challenger_id": participant_id,
                "target_claim_id": target_claim_id, "reason": claim,
                "verification": verification or "暂未给出验证办法", "evidence_ids": [], "missing_evidence": missing,
            })
        if participant_id != "host":
            self._chain_status(runtime, participant_id, "idle", "本轮调用完成")
            self._status(runtime, participant_id, "idle")
            stance = str(result.get("stance") or "").strip()[:100]
            if stance:
                self._participant(runtime, participant_id)["stance"] = stance
                self._emit(runtime, "stance.updated", runtime.snapshot["phase"], {"participant_id": participant_id, "stance": stance})

    def _independent(self, runtime: _Runtime, profile: Dict[str, Any], history: List[Dict[str, Any]]) -> None:
        slot = runtime.slots[profile["id"]]  # type: ignore[attr-defined]
        round_no = runtime.snapshot["current_round"]
        try:
            result = self._call(runtime, profile["id"], independent_messages(profile, runtime.snapshot, history, round_no))
            result = self._plain_pass(runtime, profile["id"], result)
            claim_id = "C-" + profile["id"] + "-" + str(round_no)
            self._speech(runtime, profile["id"], result, action="proposal", claim_id=claim_id)
            history.append({"round": round_no, "participant_id": profile["id"], "claim_id": claim_id,
                            "claim": result["claim"], "advance": result["advance"]})
            return history[-1]
        except Exception as exc:
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": _safe(exc, slot)})
        return None

    def _challenge(self, runtime: _Runtime, profile: Dict[str, Any], history: List[Dict[str, Any]]) -> bool:
        targets = [item for item in history if item["participant_id"] != profile["id"]]
        if not targets or not self._wait(runtime) or runtime.skip_phase:
            return False
        target = targets[-1]
        slot = runtime.slots[profile["id"]]  # type: ignore[attr-defined]
        try:
            result = self._call(runtime, profile["id"], challenge_messages(profile, runtime.snapshot, history, runtime.snapshot["current_round"], target))
            result = self._plain_pass(runtime, profile["id"], result)
            verification = str(result.get("verification") or "").strip()[:500]
            missing = str(result.get("missing_evidence") or "").strip()[:500] or "缺少可核验的原始证据"
            self._speech(runtime, profile["id"], result, action="challenge", claim_id="C-" + profile["id"] + "-CH-" + str(runtime.snapshot["current_round"]),
                         target_claim_id=target["claim_id"], verification=verification, missing=missing)
            self._status(runtime, target["participant_id"], "challenged")
            return True
        except Exception as exc:
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": _safe(exc, slot)})
            return False

    def _synthesis(self, runtime: _Runtime, history: List[Dict[str, Any]]) -> bool:
        participant_id = "host" if "host" in runtime.slots else runtime.snapshot["participants"][0]["id"]  # type: ignore[attr-defined]
        profile = HOST_PROFILE if participant_id == "host" else runtime.profiles[participant_id]  # type: ignore[attr-defined]
        slot = runtime.slots[participant_id]  # type: ignore[attr-defined]
        try:
            result = self._call(runtime, participant_id, synthesis_messages(profile, runtime.snapshot, history))
            result = self._plain_pass(runtime, participant_id, result)
            decision = result.get("decision") if isinstance(result.get("decision"), dict) else {}
            recommendation = require_text(decision, "recommendation", max_length=500)
            decision = {"status": "proposed", "recommendation": recommendation,
                        "rationale": str(decision.get("rationale") or "")[:1000], "consensus": string_list(decision.get("consensus")),
                        "dissent": string_list(decision.get("dissent")), "unknowns": string_list(decision.get("unknowns")),
                        "revisit_conditions": string_list(decision.get("revisit_conditions")),
                        "next_actions": string_list(decision.get("next_actions"))}
            self._emit(runtime, "decision.updated", runtime.snapshot["phase"], {"decision": decision})
            self._speech(runtime, participant_id, result, action="decision")
            return True
        except Exception as exc:
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": "收敛裁定失败：" + _safe(exc, slot)})
            return False

    def _run(self, runtime: _Runtime) -> None:
        history: List[Dict[str, Any]] = []
        successes = 0
        decision_ok = False
        try:
            if self._phase(runtime, "opening", 0) and "host" in runtime.slots and self._wait(runtime):  # type: ignore[attr-defined]
                result = self._call(runtime, "host", independent_messages(HOST_PROFILE, runtime.snapshot, [], 0))
                self._speech(runtime, "host", self._plain_pass(runtime, "host", result), action="opening")
                successes += 1
            for round_no in range(1, runtime.snapshot["max_rounds"] + 1):
                if runtime.budget_exceeded:
                    break
                if not self._phase(runtime, "independent", round_no):
                    break
                prior = copy.deepcopy(history)
                round_history: List[Dict[str, Any]] = []
                for profile in list(runtime.profiles.values()):  # type: ignore[attr-defined]
                    if runtime.stopping or runtime.skip_phase or runtime.budget_exceeded:
                        break
                    item = self._independent(runtime, profile, copy.deepcopy(prior))
                    if item:
                        round_history.append(item)
                history.extend(round_history)
                successes += len(round_history)
                if runtime.budget_exceeded:
                    break
                if not self._phase(runtime, "cross_exam", round_no):
                    break
                for profile in list(runtime.profiles.values()):  # type: ignore[attr-defined]
                    if runtime.stopping or runtime.skip_phase or runtime.budget_exceeded:
                        break
                    if self._challenge(runtime, profile, history):
                        successes += 1
                # 同轮独立输出此时才进入公共历史；下轮才能看到。
                if runtime.stopping:
                    break
            if not runtime.stopping and not runtime.budget_exceeded and self._phase(runtime, "synthesis", runtime.snapshot["current_round"]):
                if not runtime.stopping and not runtime.budget_exceeded and self._phase(runtime, "decision", runtime.snapshot["current_round"]):
                    decision_ok = self._synthesis(runtime, history)
        except Exception as exc:
            self._emit(runtime, "error", runtime.snapshot["phase"], {"message": _safe(exc, {})})
        finally:
            with runtime.condition:
                runtime.stopping = True
                runtime.snapshot["status"] = "completed"
                reason = "budget_exhausted" if runtime.budget_exceeded else (
                    getattr(runtime, "end_reason", "") or (
                        "completed" if decision_ok else "error" if successes == 0 else "decision_failed"
                    )
                )
                runtime.snapshot["completed_reason"] = reason
                self._emit(runtime, "meeting.completed", runtime.snapshot["phase"], {"reason": reason})
                runtime.condition.notify_all()


_manager: Optional[MeetingManager] = None


def get_manager() -> MeetingManager:
    global _manager
    if _manager is None:
        _manager = MeetingManager()
    return _manager
