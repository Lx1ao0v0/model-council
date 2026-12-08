# -*- coding: utf-8 -*-
"""议事厅回归：BYOK 密钥保护、Provider 协议、会议状态机与 SSE 重放。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from roundtable import db, engine  # noqa: E402
from roundtable.providers.anthropic_messages import AnthropicMessagesProvider, messages_endpoint, normalize_messages_url  # noqa: E402
from roundtable.providers.openai_compatible import OpenAICompatibleProvider, chat_endpoint, normalize_base_url  # noqa: E402


@pytest.fixture()
def rt_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(db, "DB_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "roundtable.db")
    monkeypatch.setattr(db, "KEY_PATH", tmp_path / "roundtable.key")
    monkeypatch.delenv("ROUNDTABLE_CREDENTIAL_KEY", raising=False)
    db.init_db()
    return db


def _slot(rt_db, name="造梦线路"):
    return db.save_provider({
        "name": name, "base_url": "https://example.com/v1", "api_key": "sk-test-secret-123456",
        "model": "dream-model", "temperature": 0.6, "max_tokens": 1024, "timeout": 30,
    })


def _bind_two(rt_db):
    slot = _slot(rt_db)
    for participant in db.list_participants()[:2]:
        db.save_participant({"provider_slot_id": slot["id"]}, participant_id=participant["id"])
    return slot


def test_key_encrypted_masked_and_preserved(rt_db):
    slot = _slot(rt_db)
    raw = rt_db.DB_PATH.read_bytes()
    assert b"sk-test-secret-123456" not in raw
    public = db.get_provider(slot["id"])
    assert public["api_key"] == ""
    assert public["has_api_key"] is True
    assert public["api_key_hint"].endswith("3456")
    updated = db.save_provider({"name": "新名字", "base_url": "https://new.example/v1", "model": "m2", "api_key": ""}, slot_id=slot["id"])
    assert updated["name"] == "新名字"
    assert db.get_provider(slot["id"], include_secret=True)["api_key"] == "sk-test-secret-123456"


def test_defaults_and_provider_binding_guard(rt_db):
    assert len(db.list_participants()) == 6
    slot = _slot(rt_db)
    db.save_participant({"provider_slot_id": slot["id"]}, participant_id="deepseek")
    with pytest.raises(ValueError, match="仍被角色绑定"):
        db.delete_provider(slot["id"])


@pytest.mark.parametrize("raw,expected", [
    ("https://api.example.com", "https://api.example.com/v1"),
    ("https://api.example.com/v1/", "https://api.example.com/v1"),
    ("https://api.example.com/v1/chat/completions", "https://api.example.com/v1/chat/completions"),
    ("api.example.com/openai", "https://api.example.com/openai/v1"),
])
def test_url_normalization(raw, expected):
    assert normalize_base_url(raw) == expected
    expected_endpoint = expected if expected.endswith("/chat/completions") else expected + "/chat/completions"
    assert chat_endpoint(raw) == expected_endpoint


def test_url_rejects_credentials_and_query():
    with pytest.raises(ValueError):
        normalize_base_url("https://user:pass@example.com/v1")
    with pytest.raises(ValueError):
        normalize_base_url("https://example.com/v1?key=secret")


def test_provider_request_and_json_mode_fallback(monkeypatch):
    calls = []

    class Response:
        def __init__(self, status_code, body):
            self.status_code, self.body = status_code, body
            self.text = json.dumps(body, ensure_ascii=False)

        def json(self):
            return self.body

    def post(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            return Response(400, {"error": "response_format json_object unsupported"})
        return Response(200, {"choices": [{"message": {"content": '```json\n{"ok":true}\n```'}}], "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}})

    monkeypatch.setattr("roundtable.providers.openai_compatible.httpx.post", post)
    provider = OpenAICompatibleProvider()
    slot = {"base_url": "https://example.com", "api_key": "sk-safe", "model": "m", "max_tokens": 100, "timeout": 5}
    assert provider.generate_json([{"role": "user", "content": "test"}], slot) == {"ok": True}
    assert provider.last_usage["total_tokens"] == 15
    assert calls[0][0] == "https://example.com/v1/chat/completions"
    assert calls[0][1]["headers"]["Authorization"] == "Bearer sk-safe"
    assert "response_format" not in calls[1][1]["json"]


def test_anthropic_messages_provider(monkeypatch):
    captured = {}

    class Response:
        status_code = 200
        text = ""

        def json(self):
            return {"content": [{"type": "text", "text": '{"ok":true}'}],
                    "usage": {"input_tokens": 10, "cache_read_input_tokens": 2,
                              "cache_creation_input_tokens": 3, "output_tokens": 4}}

    def post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr("roundtable.providers.openai_compatible.httpx.post", post)
    provider = AnthropicMessagesProvider()
    slot = {"base_url": "https://api.example.com", "api_key": "sk-a", "model": "claude-opus-5-5",
            "max_tokens": 800, "timeout": 10, "temperature": 0.4}
    result = provider.generate_json([
        {"role": "system", "content": "系统规则"}, {"role": "user", "content": "返回 JSON"},
    ], slot)
    assert result == {"ok": True}
    assert captured["url"] == "https://api.example.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-a"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["json"]["system"] == "系统规则"
    assert captured["json"]["messages"] == [{"role": "user", "content": "返回 JSON"}]
    assert provider.last_usage == {"prompt_tokens": 15, "completion_tokens": 4, "total_tokens": 19}
    assert messages_endpoint("https://api.example.com/v1/messages") == "https://api.example.com/v1/messages"
    assert normalize_messages_url("https://api.example.com/api") == "https://api.example.com/api/v1"


class FakeProvider:
    def __init__(self):
        self.calls = []
        self.last_usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}

    def generate_json(self, messages, slot):
        self.calls.append((messages, slot))
        prompt = messages[-1]["content"]
        if "交叉质询" in prompt:
            return {"speech": "质询发言", "claim": "需要验证", "advance": "补充验证", "verification": "做对照实验", "missing_evidence": "缺少原始数据"}
        if "收敛与裁定" in prompt:
            return {"speech": "总结发言", "claim": "形成建议", "advance": "执行试验", "decision": {
                "status": "proposed", "recommendation": "先做小范围试验", "rationale": "控制风险",
                "consensus": ["保留分歧"], "dissent": [], "unknowns": ["真实效果"], "revisit_conditions": ["指标失控"], "next_actions": ["记录指标"],
            }}
        return {"speech": "独立发言", "claim": "我的主张", "advance": "推进一步", "stance": "支持试验"}


def test_meeting_isolated_chain_phases_and_replay(rt_db, monkeypatch):
    _bind_two(rt_db)
    fake = FakeProvider()
    monkeypatch.setattr(engine, "get_provider", lambda protocol: fake)
    manager = engine.MeetingManager()
    meeting = manager.create(7, {"topic": "测试议题", "participants": ["deepseek", "claude"], "max_rounds": 2}, start=False)
    assert len({c["id"] for c in meeting["chains"]}) == 2
    manager._run(manager._runtimes[meeting["id"]])
    row = db.get_meeting(meeting["id"])
    assert row["status"] == "completed"
    assert row["current_round"] == 2
    events = db.list_events(meeting["id"])
    phases = [e["payload"]["phase"] for e in events if e["type"] == "phase.changed"]
    assert phases == ["opening", "independent", "cross_exam", "independent", "cross_exam", "synthesis", "decision"]
    assert events[-1]["type"] == "meeting.completed"
    chains = {c["participant_id"]: c["id"] for c in meeting["chains"]}
    speech_owners = {e["payload"]["speech_id"]: e["payload"]["participant_id"] for e in events if e["type"] == "speech.started"}
    for event in events:
        payload = event["payload"]
        if event["type"] == "speech.completed" and speech_owners.get(payload["speech_id"]) in chains:
            assert payload["chain_id"] == chains[speech_owners[payload["speech_id"]]]
    # 同轮独立立论看不到另一个席位刚产生的主张。
    independent = [call[0] for call in fake.calls if "独立立论" in call[0][-1]["content"]]
    assert "我的主张" not in independent[1][-1]["content"]
    assert row["total_tokens"] > 0
    assert db.get_daily_token_usage()["used_tokens"] == row["total_tokens"]
    assert all(call[1]["max_tokens"] <= 2048 for call in fake.calls)
    assert manager.events(meeting["id"], 7, after_seq=events[2]["seq"])[0]["seq"] == events[3]["seq"]
    assert manager.get(meeting["id"], 8) is None


def test_user_message_uses_same_speech_id(rt_db):
    _bind_two(rt_db)
    manager = engine.MeetingManager()
    meeting = manager.create(0, {"topic": "x", "participants": ["deepseek", "claude"]}, start=False)
    manager.send_message(meeting["id"], 0, "补充约束")
    events = db.list_events(meeting["id"])
    started = [e for e in events if e["type"] == "speech.started"][-1]
    completed = [e for e in events if e["type"] == "speech.completed"][-1]
    assert started["payload"]["speech_id"] == completed["payload"]["speech_id"]
    assert db.get_meeting(meeting["id"])["snapshot"]["user_messages"][0]["text"] == "补充约束"


def test_missing_slot_is_actionable_error(rt_db):
    with pytest.raises(engine.MeetingError, match="尚未绑定"):
        engine.MeetingManager().create(0, {"topic": "x", "participants": ["deepseek", "claude"]}, start=False)


class _CSRFClient:
    """测试客户端自动携带写接口校验头；需要验证拦截时用 ._client 绕过。"""

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        return getattr(self._client, name)

    def _write(self, method, *args, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["X-Roundtable-CSRF"] = "1"
        return getattr(self._client, method)(*args, headers=headers, **kwargs)

    def post(self, *args, **kwargs):
        return self._write("post", *args, **kwargs)

    def put(self, *args, **kwargs):
        return self._write("put", *args, **kwargs)

    def delete(self, *args, **kwargs):
        return self._write("delete", *args, **kwargs)


def _client(rt_db):
    from roundtable.routes import bp, pages_bp

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(bp)
    app.register_blueprint(pages_bp)
    return _CSRFClient(app.test_client())


def test_admin_api_masks_key_and_preserves_on_update(rt_db):
    client = _client(rt_db)
    response = client.post("/api/roundtable/admin/providers", json={
        "name": "线路", "protocol": "anthropic_messages", "base_url": "https://example.com", "api_key": "sk-secret-123456", "model": "m",
    })
    assert response.status_code == 200
    created = response.get_json()["data"]
    assert created["protocol"] == "anthropic_messages"
    assert "sk-secret" not in response.get_data(as_text=True)
    slot_id = created["id"]
    updated = client.put(f"/api/roundtable/admin/providers/{slot_id}", json={
        "name": "线路2", "base_url": "https://example.com/v1", "api_key": "", "model": "m2",
    })
    assert updated.status_code == 200
    assert db.get_provider(slot_id, include_secret=True)["api_key"] == "sk-secret-123456"
    assert client.get("/api/roundtable/admin/providers").get_json()["data"]["providers"][0]["api_key"] == ""


def test_page_and_static_routes(rt_db):
    client = _client(rt_db)
    assert client.get("/roundtable", follow_redirects=False).status_code == 302
    page = client.get("/roundtable/")
    assert page.status_code == 200
    assert "模型议事厅".encode() in page.data
    assert client.get("/roundtable/js/api.js").status_code == 200


def test_seats_only_include_ready_providers(rt_db):
    client = _client(rt_db)
    assert client.get("/api/roundtable/seats").get_json()["data"]["participant_ids"] == []
    _bind_two(rt_db)
    data = client.get("/api/roundtable/seats").get_json()["data"]
    assert set(data["participant_ids"]) == {"deepseek", "claude"}
    assert {item["id"] for item in data["participants"]} == {"deepseek", "claude"}
    assert all("api_key" not in item and "provider_slot_id" not in item for item in data["participants"])


def test_seat_display_name_stays_stable_across_meetings(rt_db):
    """铭牌用席位展示名，真实型号另走 model_id，避免开会前后名字跳变。"""
    _bind_two(rt_db)
    seats = _client(rt_db).get("/api/roundtable/seats").get_json()["data"]["participants"]
    assert {item["model"] for item in seats} == {"DeepSeek", "Claude"}
    assert {item["model_id"] for item in seats} == {"dream-model"}

    meeting = engine.MeetingManager().create(
        0, {"topic": "名字会不会跳", "participants": ["deepseek", "claude"]}, start=False)
    by_id = {item["id"]: item for item in meeting["participants"]}
    assert by_id["claude"]["model"] == "Claude"
    assert by_id["claude"]["model_id"] == "dream-model"
    assert by_id["claude"]["model_label"] == "Claude"


def test_seat_falls_back_to_real_model_when_label_empty(rt_db):
    """席位没填展示名时退回真实型号，不能出现空铭牌。"""
    slot = _slot(rt_db)
    db.save_participant({"name": "小克", "model_label": "", "provider_slot_id": slot["id"]}, participant_id="claude")
    db.save_participant({"name": "大肥鱼", "model_label": "", "provider_slot_id": slot["id"]}, participant_id="deepseek")
    meeting = engine.MeetingManager().create(
        0, {"topic": "没填展示名", "participants": ["deepseek", "claude"]}, start=False)
    assert {item["model"] for item in meeting["participants"]} == {"dream-model"}


def test_binding_slot_alone_does_not_wipe_seat_profile(rt_db):
    """只改绑定时，席位名字、展示名、人格与能力声明必须保留。"""
    before = db.get_participant("claude")
    slot = _slot(rt_db)
    saved = db.save_participant({"provider_slot_id": slot["id"]}, participant_id="claude")
    assert saved["name"] == before["name"]
    assert saved["model_label"] == before["model_label"]
    assert saved["persona"] == before["persona"]
    assert saved["capabilities"] == before["capabilities"]
    assert saved["provider_slot_id"] == slot["id"]


def test_provider_retries_transient_network_and_rate_limit(monkeypatch):
    import httpx
    from roundtable.providers import openai_compatible

    class Response:
        def __init__(self, status_code, body, headers=None):
            self.status_code, self.body = status_code, body
            self.headers = headers or {}
            self.text = json.dumps(body, ensure_ascii=False)

        def json(self):
            return self.body

    calls = []
    sleeps = []

    def post(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise httpx.ConnectError("connection reset")
        if len(calls) == 2:
            return Response(429, {"error": "busy"}, headers={"Retry-After": "1"})
        return Response(200, {"choices": [{"message": {"content": '{"ok":true}'}}], "usage": {"total_tokens": 9}})

    monkeypatch.setattr(openai_compatible.httpx, "post", post)
    monkeypatch.setattr(openai_compatible.time, "sleep", lambda seconds: sleeps.append(seconds))
    result = OpenAICompatibleProvider().generate_json([{"role": "user", "content": "test"}], {
        "base_url": "https://example.com", "api_key": "sk-test", "model": "m", "max_tokens": 100, "timeout": 5,
    })
    assert result == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [1.0, 1.0]


def test_sse_replay_respects_last_event_id(rt_db):
    _bind_two(rt_db)
    manager = engine.MeetingManager()
    meeting = manager.create(0, {"topic": "x", "participants": ["deepseek", "claude"]}, start=False)
    manager.control(meeting["id"], 0, "end")
    client = _client(rt_db)
    response = client.get(f"/api/roundtable/meetings/{meeting['id']}/events")
    assert response.status_code == 200
    assert response.mimetype == "text/event-stream"
    assert b"id: 1" in response.data
    replay = client.get(f"/api/roundtable/meetings/{meeting['id']}/events", headers={"Last-Event-ID": "1"})
    assert b"id: 1" not in replay.data
    assert b"event: close" in replay.data


def test_malformed_participants_return_400(rt_db):
    response = _client(rt_db).post("/api/roundtable/meetings", json={"topic": "x", "participants": ["deepseek", {}]})
    assert response.status_code == 400


def test_meeting_routes_enforce_owner_isolation(rt_db, monkeypatch):
    _bind_two(rt_db)
    from roundtable import routes

    manager = engine.MeetingManager()
    meeting = manager.create(7, {"topic": "用户甲的私密议题", "participants": ["deepseek", "claude"]}, start=False)
    monkeypatch.setattr(routes, "get_manager", lambda: manager)
    monkeypatch.setattr(routes, "current_owner_id", lambda: 8)
    client = _client(rt_db)
    meeting_id = meeting["id"]
    assert client.get("/api/roundtable/meetings").get_json()["data"]["meetings"] == []
    assert client.get(f"/api/roundtable/meetings/{meeting_id}").status_code == 404
    assert client.get(f"/api/roundtable/meetings/{meeting_id}/events").status_code == 404
    assert client.post(f"/api/roundtable/meetings/{meeting_id}/messages", json={"text": "越权插话"}).status_code == 404
    assert client.post(f"/api/roundtable/meetings/{meeting_id}/controls", json={"action": "end"}).status_code == 404
    assert db.get_meeting(meeting_id)["snapshot"]["user_messages"] == []
    monkeypatch.setattr(routes, "current_owner_id", lambda: 7)
    assert client.get(f"/api/roundtable/meetings/{meeting_id}").status_code == 200
    listed = client.get("/api/roundtable/meetings").get_json()["data"]["meetings"]
    assert [item["id"] for item in listed] == [meeting_id]


def test_non_admin_cannot_read_provider_configuration(rt_db, monkeypatch):
    import auth

    _slot(rt_db)
    monkeypatch.setattr(auth, "auth_enabled", lambda: True)
    monkeypatch.setattr(auth, "current_user", lambda: {"id": 8, "role": "user"})
    response = _client(rt_db).get("/api/roundtable/admin/providers")
    assert response.status_code == 403
    assert b"sk-test" not in response.data


def test_daily_and_active_meeting_limits(rt_db):
    _bind_two(rt_db)
    db.set_limits({"daily_meetings": 2, "max_active_meetings": 10})
    manager = engine.MeetingManager()
    body = {"topic": "限额测试", "participants": ["deepseek", "claude"]}
    manager.create(1, body, start=False)
    manager.create(1, body, start=False)
    with pytest.raises(engine.MeetingError, match="今日会议次数"):
        manager.create(1, body, start=False)
    db.set_limits({"daily_meetings": 10, "max_active_meetings": 1})
    with pytest.raises(engine.MeetingError, match="正在进行的会议"):
        manager.create(1, body, start=False)


def test_round_limit_and_admin_bypass(rt_db):
    _bind_two(rt_db)
    db.set_limits({"daily_meetings": 1, "max_active_meetings": 1, "max_rounds": 1})
    manager = engine.MeetingManager()
    body = {"topic": "限额测试", "participants": ["deepseek", "claude"], "max_rounds": 2}
    with pytest.raises(engine.MeetingError, match="最多进行 1 轮"):
        manager.create(1, body, start=False)
    manager.create(1, {**body, "max_rounds": 1}, start=False)
    manager.create(1, body, start=False, bypass_limits=True)


def test_token_budget_stops_before_provider_call(rt_db, monkeypatch):
    _bind_two(rt_db)
    db.set_limits({"token_budget": 1000})
    fake = FakeProvider()
    monkeypatch.setattr(engine, "get_provider", lambda protocol: fake)
    manager = engine.MeetingManager()
    meeting = manager.create(1, {"topic": "超长议题" * 80, "constraints": ["约" * 300] * 10, "participants": ["deepseek", "claude"]}, start=False)
    manager._run(manager._runtimes[meeting["id"]])
    row = db.get_meeting(meeting["id"])
    assert fake.calls == []
    assert row["snapshot"]["completed_reason"] == "budget_exhausted"
    assert db.list_events(meeting["id"])[-1]["payload"]["reason"] == "budget_exhausted"


def test_limits_api_validates_and_persists(rt_db):
    client = _client(rt_db)
    response = client.put("/api/roundtable/admin/limits", json={"daily_meetings": 7, "token_budget": 50000, "daily_token_budget": 800000})
    assert response.status_code == 200
    assert db.get_limits()["daily_meetings"] == 7
    assert db.get_limits()["token_budget"] == 50000
    assert db.get_limits()["daily_token_budget"] == 800000
    current = client.get("/api/roundtable/admin/limits").get_json()["data"]
    assert current["daily_tokens_used"] == 0
    assert client.put("/api/roundtable/admin/limits", json={"max_rounds": 99}).status_code == 400


def test_recover_interrupted_meetings_releases_active_slot(rt_db):
    _bind_two(rt_db)
    manager = engine.MeetingManager()
    manager.create(1, {"topic": "中断测试", "participants": ["deepseek", "claude"]}, start=False)
    assert db.count_active_meetings(1) == 1
    assert db.recover_interrupted_meetings() == 1
    assert db.count_active_meetings(1) == 0
    meeting_id = db.list_meetings(1)[0]["id"]
    assert db.list_events(meeting_id)[-1]["type"] == "meeting.completed"


def test_daily_token_reservation_and_reconciliation(rt_db):
    limits = {**db.get_limits(), "daily_token_budget_per_user": 1000, "daily_token_budget": 5000}
    reason, day = db.reserve_daily_tokens(1, 600, limits)
    assert reason == ""
    assert db.get_daily_token_usage()["reserved_tokens"] == 600
    reason, _ = db.reserve_daily_tokens(1, 500, limits)
    assert "你的" in reason
    db.reconcile_daily_tokens(day, 1, 600, 100)
    usage = db.get_daily_token_usage()
    assert usage["reserved_tokens"] == 0
    assert usage["used_tokens"] == 100


def test_global_daily_token_cap_and_admin_user_bypass(rt_db):
    limits = {**db.get_limits(), "daily_token_budget_per_user": 1000, "daily_token_budget": 1000}
    reason, day = db.reserve_daily_tokens(1, 600, limits)
    assert reason == ""
    reason, _ = db.reserve_daily_tokens(2, 500, limits)
    assert "全站" in reason
    db.reconcile_daily_tokens(day, 1, 600, 10)
    # 管理员免用户额度，但仍占用全站总闸。
    reason, day = db.reserve_daily_tokens(1, 600, limits, bypass_user=True)
    assert reason == ""
    reason, _ = db.reserve_daily_tokens(2, 500, limits, bypass_user=True)
    assert "全站" in reason
    db.reconcile_daily_tokens(day, 1, 600, 10, bypass_user=True)


def test_compact_history_single_round_does_not_crash():
    from roundtable.prompts import _compact_history

    history = [{"round": 1, "participant_id": "a", "claim_id": "C-a-1", "claim": "主张", "advance": "推进"}]
    assert _compact_history(history) == history


def test_model_output_fields_are_truncated():
    from roundtable.prompts import require_text, string_list

    assert len(require_text({"speech": "甲" * 5000}, "speech")) == 4000
    assert len(require_text({"claim": "乙" * 1000}, "claim", max_length=500)) == 500
    assert all(len(item) <= 300 for item in string_list(["丙" * 1000] * 30))
    assert len(string_list(["x"] * 30)) == 20


def test_write_routes_require_csrf_header(rt_db):
    raw = _client(rt_db)._client
    response = raw.post("/api/roundtable/admin/providers", json={
        "name": "线路", "base_url": "https://example.com", "api_key": "sk-x", "model": "m",
    })
    assert response.status_code == 403
    assert "请求校验失败" in response.get_json()["message"]
    assert raw.get("/api/roundtable/admin/providers").status_code == 200


def test_roundtable_write_body_size_limit(rt_db):
    raw = _client(rt_db)._client
    response = raw.post(
        "/api/roundtable/meetings",
        data="x" * (64 * 1024 + 1),
        content_type="application/json",
        headers={"X-Roundtable-CSRF": "1"},
    )
    assert response.status_code == 413


def test_status_event_failure_still_reconciles_reservation(rt_db, monkeypatch):
    _bind_two(rt_db)
    monkeypatch.setattr(engine, "get_provider", lambda protocol: FakeProvider())
    manager = engine.MeetingManager()
    meeting = manager.create(0, {"topic": "x", "participants": ["deepseek", "claude"]}, start=False)
    runtime = manager._runtimes[meeting["id"]]

    def failing_status(*_args, **_kwargs):
        raise RuntimeError("status event failed")

    monkeypatch.setattr(manager, "_status", failing_status)
    with pytest.raises(RuntimeError, match="status event failed"):
        manager._call(runtime, "deepseek", [{"role": "user", "content": "x"}])
    usage = db.get_daily_token_usage()
    assert usage["reserved_tokens"] == 0
    assert usage["used_tokens"] > 0


def test_decision_failure_is_not_reported_as_completed(rt_db, monkeypatch):
    _bind_two(rt_db)

    class FailDecisionProvider(FakeProvider):
        def generate_json(self, messages, slot):
            if "收敛与裁定" in messages[-1]["content"]:
                raise RuntimeError("decision unavailable")
            return super().generate_json(messages, slot)

    monkeypatch.setattr(engine, "get_provider", lambda protocol: FailDecisionProvider())
    manager = engine.MeetingManager()
    meeting = manager.create(0, {"topic": "x", "participants": ["deepseek", "claude"]}, start=False)
    manager._run(manager._runtimes[meeting["id"]])
    snapshot = db.get_meeting(meeting["id"])["snapshot"]
    assert snapshot["completed_reason"] == "decision_failed"


def test_ai_tone_speech_gets_plain_rewrite_pass(rt_db, monkeypatch):
    _bind_two(rt_db)

    class PlainProvider:
        def __init__(self):
            self.last_usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}

        def generate_json(self, messages, slot):
            if messages[0]["content"].startswith("你是中文议事记录编辑"):
                return {"speech": "我建议先做小范围验证。", "claim": "先验证再推广", "advance": "本周完成验证", "stance": "支持验证"}
            return {"speech": "综上所述，我们需要形成闭环。", "claim": "系统性提升核心价值", "advance": "持续推进", "stance": "支持"}

    monkeypatch.setattr(engine, "get_provider", lambda protocol: PlainProvider())
    manager = engine.MeetingManager()
    meeting = manager.create(0, {"topic": "x", "participants": ["deepseek", "claude"], "max_rounds": 1}, start=False)
    manager._run(manager._runtimes[meeting["id"]])
    completed = [event["payload"]["claim"] for event in db.list_events(meeting["id"]) if event["type"] == "speech.completed"]
    assert completed
    assert all("综上所述" not in claim and "闭环" not in claim for claim in completed)