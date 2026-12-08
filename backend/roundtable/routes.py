# -*- coding: utf-8 -*-
"""议事厅薄路由：管理配置、会议 REST 与 SSE；业务逻辑下沉域包。"""
from __future__ import annotations

import json
import time
from typing import Any, Dict

from flask import Blueprint, Response, jsonify, redirect, request, send_from_directory

from auth import admin_required, current_owner_id, is_admin, login_required
from config import PROJECT_ROOT

from . import db
from .engine import MeetingError, MeetingNotFound, get_manager
from .providers import get_provider, validate_slot

bp = Blueprint("roundtable", __name__, url_prefix="/api/roundtable")
pages_bp = Blueprint("roundtable_pages", __name__)
_FRONTEND = PROJECT_ROOT / "frontend" / "roundtable"
_MAX_BODY_BYTES = 64 * 1024


@bp.before_request
def _guard_writes() -> Any:
    """写接口要求同源自定义头，阻断跨站表单；同时限制请求体大小。"""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    if request.headers.get("X-Roundtable-CSRF") != "1":
        return _err("请求校验失败，请刷新页面后重试", 403)
    if request.content_length and request.content_length > _MAX_BODY_BYTES:
        return _err("请求体不能超过 64KB", 413)
    return None


def _ok(data: Any = None, message: str = "ok") -> Any:
    return jsonify({"code": 0, "message": message, "data": data})


def _err(message: str, code: int = 400) -> Any:
    return jsonify({"code": code, "message": message, "data": None}), code


def _body() -> Dict[str, Any]:
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("请求体必须是 JSON 对象")
    return value


def _participant_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    if not str(data.get("name") or "").strip():
        raise ValueError("请填写席位名称")
    slot_id = str(data.get("provider_slot_id") or "").strip()
    if slot_id and not db.get_provider(slot_id):
        raise ValueError("绑定的 API 槽口不存在")
    return data


# ---------------------------- 管理员配置 ----------------------------

@bp.route("/admin/providers", methods=["GET"])
@admin_required
def providers() -> Any:
    return _ok({"providers": db.list_providers(), "protocols": ["openai_compatible", "anthropic_messages"]})


@bp.route("/admin/providers", methods=["POST"])
@admin_required
def create_provider() -> Any:
    try:
        item = validate_slot(_body())
        saved = db.save_provider(item)
    except ValueError as exc:
        return _err(str(exc))
    return _ok(saved, "API 槽口已保存")


@bp.route("/admin/providers/<slot_id>", methods=["PUT"])
@admin_required
def update_provider(slot_id: str) -> Any:
    if not db.get_provider(slot_id):
        return _err("API 槽口不存在", 404)
    try:
        item = validate_slot(_body(), require_key=False)
        saved = db.save_provider(item, slot_id=slot_id)
    except ValueError as exc:
        return _err(str(exc))
    return _ok(saved, "API 槽口已更新")


@bp.route("/admin/providers/<slot_id>/test", methods=["POST"])
@admin_required
def test_provider(slot_id: str) -> Any:
    slot = db.get_provider(slot_id, include_secret=True)
    if not slot:
        return _err("API 槽口不存在", 404)
    try:
        message = get_provider(slot["protocol"]).test_connection(slot)
        db.record_provider_test(slot_id, True, message)
        return _ok({"ok": True, "message": message}, message)
    except Exception as exc:
        message = str(exc).replace(slot.get("api_key", ""), "****")[:500]
        db.record_provider_test(slot_id, False, message)
        return _err(message)


@bp.route("/admin/providers/<slot_id>", methods=["DELETE"])
@admin_required
def delete_provider(slot_id: str) -> Any:
    try:
        if not db.delete_provider(slot_id):
            return _err("API 槽口不存在", 404)
    except ValueError as exc:
        return _err(str(exc))
    return _ok({"id": slot_id}, "API 槽口已删除")


@bp.route("/admin/participants", methods=["GET"])
@admin_required
def participants() -> Any:
    return _ok({"participants": db.list_participants(), "host_provider_slot_id": db.get_setting("host_provider_slot_id")})


@bp.route("/admin/participants", methods=["POST"])
@admin_required
def create_participant() -> Any:
    try:
        saved = db.save_participant(_participant_payload(_body()))
    except ValueError as exc:
        return _err(str(exc))
    return _ok(saved, "席位已创建")


@bp.route("/admin/participants/<participant_id>", methods=["PUT"])
@admin_required
def update_participant(participant_id: str) -> Any:
    if not db.get_participant(participant_id):
        return _err("席位不存在", 404)
    try:
        saved = db.save_participant(_participant_payload(_body()), participant_id=participant_id)
    except ValueError as exc:
        return _err(str(exc))
    return _ok(saved, "席位已更新")


@bp.route("/admin/participants/<participant_id>", methods=["DELETE"])
@admin_required
def delete_participant(participant_id: str) -> Any:
    if not db.delete_participant(participant_id):
        return _err("席位不存在", 404)
    return _ok({"id": participant_id}, "席位已删除")


@bp.route("/admin/limits", methods=["GET"])
@admin_required
def limits() -> Any:
    data = db.get_limits()
    usage = db.get_daily_token_usage()
    data["daily_tokens_used"] = usage["used_tokens"]
    data["daily_tokens_reserved"] = usage["reserved_tokens"]
    return _ok(data)


@bp.route("/admin/limits", methods=["PUT"])
@admin_required
def update_limits() -> Any:
    try:
        saved = db.set_limits(_body())
    except ValueError as exc:
        return _err(str(exc))
    return _ok(saved, "限额配置已更新")


@bp.route("/admin/host", methods=["PUT"])
@admin_required
def update_host() -> Any:
    try:
        slot_id = str(_body().get("provider_slot_id") or "").strip()
    except ValueError as exc:
        return _err(str(exc))
    if slot_id and not db.get_provider(slot_id):
        return _err("主持人 API 槽口不存在")
    db.set_setting("host_provider_slot_id", slot_id)
    return _ok({"host_provider_slot_id": slot_id}, "主持人配置已更新")


# ---------------------------- 会议 ----------------------------

@bp.route("/seats", methods=["GET"])
@login_required
def seats() -> Any:
    providers = {item["id"]: item for item in db.list_providers()}
    items = [
        item for item in db.list_participants()
        if item["enabled"] and item["provider_slot_id"] in providers
        and providers[item["provider_slot_id"]]["enabled"]
        and providers[item["provider_slot_id"]]["has_api_key"]
    ]
    return _ok({
        "participant_ids": [item["id"] for item in items],
        "participants": [{
            "id": item["id"], "name": item["name"],
            # model 给人看的展示名，model_id 是实际调用的型号，两者分开展示
            "model": item["model_label"] or providers[item["provider_slot_id"]]["model"],
            "model_id": providers[item["provider_slot_id"]]["model"],
            "role": item["role"], "avatar": item["avatar"], "color": item["color"],
            "persona": item["persona"], "capabilities": item["capabilities"],
        } for item in items],
    })


@bp.route("/meetings", methods=["GET"])
@login_required
def meetings() -> Any:
    return _ok({"meetings": get_manager().list_meetings(current_owner_id())})


@bp.route("/meetings", methods=["POST"])
@login_required
def create_meeting() -> Any:
    try:
        meeting = get_manager().create(current_owner_id(), _body(), bypass_limits=is_admin())
    except ValueError as exc:
        return _err(str(exc))
    except MeetingError as exc:
        return _err(str(exc))
    return _ok(meeting, "会议已创建"), 201


@bp.route("/meetings/<meeting_id>", methods=["GET"])
@login_required
def meeting(meeting_id: str) -> Any:
    snapshot = get_manager().get(meeting_id, current_owner_id())
    if not snapshot:
        return _err("会议不存在", 404)
    return _ok(snapshot)


@bp.route("/meetings/<meeting_id>/events", methods=["GET"])
@login_required
def meeting_events(meeting_id: str) -> Response:
    owner_id = current_owner_id()
    manager = get_manager()
    if not manager.get(meeting_id, owner_id):
        return _err("会议不存在", 404)
    try:
        cursor = int(request.headers.get("Last-Event-ID") or 0)
    except ValueError:
        cursor = 0

    def stream():
        nonlocal cursor
        while True:
            events = manager.events(meeting_id, owner_id, cursor) or []
            for event in events:
                cursor = event["seq"]
                yield f"id: {cursor}\nevent: message\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            snapshot = manager.get(meeting_id, owner_id) or {}
            if snapshot.get("status") == "completed" and cursor >= int(snapshot.get("seq") or 0):
                break
            time.sleep(0.4)
        yield "event: close\ndata: {}\n\n"

    return Response(stream(), mimetype="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive",
    })


@bp.route("/meetings/<meeting_id>/messages", methods=["POST"])
@login_required
def send_message(meeting_id: str) -> Any:
    try:
        body = _body()
        result = get_manager().send_message(meeting_id, current_owner_id(), str(body.get("text") or ""))
    except ValueError as exc:
        return _err(str(exc))
    except MeetingNotFound as exc:
        return _err(str(exc), 404)
    except MeetingError as exc:
        return _err(str(exc), 409)
    return _ok(result, "插话已接收"), 202


@bp.route("/meetings/<meeting_id>/controls", methods=["POST"])
@login_required
def control(meeting_id: str) -> Any:
    try:
        result = get_manager().control(meeting_id, current_owner_id(), str((_body()).get("action") or ""))
    except ValueError as exc:
        return _err(str(exc))
    except MeetingNotFound as exc:
        return _err(str(exc), 404)
    except MeetingError as exc:
        return _err(str(exc), 409)
    return _ok(result, "控制动作已接收"), 202


@pages_bp.route("/roundtable", methods=["GET"])
@login_required
def page_redirect() -> Any:
    return redirect("/roundtable/")


@pages_bp.route("/roundtable/", methods=["GET"])
@login_required
def page() -> Any:
    return send_from_directory(str(_FRONTEND), "index.html")


@pages_bp.route("/roundtable/<path:filename>", methods=["GET"])
@login_required
def assets(filename: str) -> Any:
    return send_from_directory(str(_FRONTEND), filename)
