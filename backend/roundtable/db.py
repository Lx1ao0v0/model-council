# -*- coding: utf-8 -*-
"""议事厅独立数据层：API 槽口、角色、会议快照与可重放事件。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken

from .defaults import DEFAULT_PARTICIPANTS
from .limits import DEFAULT_LIMITS, normalize_limits

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_DIR = PROJECT_ROOT / "config"
DB_PATH = DB_DIR / "roundtable.db"
KEY_PATH = DB_DIR / "roundtable.key"
_ENV_KEY = "ROUNDTABLE_CREDENTIAL_KEY"
_lock = threading.RLock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS provider_slots (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, protocol TEXT NOT NULL DEFAULT 'openai_compatible',
    base_url TEXT NOT NULL, api_key_cipher TEXT NOT NULL DEFAULT '', model TEXT NOT NULL,
    temperature REAL NOT NULL DEFAULT 0.7, max_tokens INTEGER NOT NULL DEFAULT 2048,
    timeout INTEGER NOT NULL DEFAULT 60, enabled INTEGER NOT NULL DEFAULT 1,
    last_test_status TEXT NOT NULL DEFAULT '', last_test_message TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS participants (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, model_label TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '', avatar TEXT NOT NULL DEFAULT '', color TEXT NOT NULL DEFAULT '',
    persona_json TEXT NOT NULL DEFAULT '{}', capabilities_json TEXT NOT NULL DEFAULT '[]',
    provider_slot_id TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL DEFAULT 0, topic TEXT NOT NULL,
    goal TEXT NOT NULL DEFAULT '', constraints_json TEXT NOT NULL DEFAULT '[]',
    success_json TEXT NOT NULL DEFAULT '[]', max_rounds INTEGER NOT NULL DEFAULT 3,
    current_round INTEGER NOT NULL DEFAULT 0, phase TEXT NOT NULL DEFAULT 'lobby',
    status TEXT NOT NULL DEFAULT 'running', seq INTEGER NOT NULL DEFAULT 0,
    token_budget INTEGER NOT NULL DEFAULT 0, prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0, total_tokens INTEGER NOT NULL DEFAULT 0,
    snapshot_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rt_meetings_owner ON meetings(owner_id, created_at DESC);
CREATE TABLE IF NOT EXISTS meeting_events (
    meeting_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL,
    at TEXT NOT NULL, phase TEXT NOT NULL, payload_json TEXT NOT NULL,
    PRIMARY KEY(meeting_id, seq), FOREIGN KEY(meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS token_ledger (
    day TEXT NOT NULL, scope TEXT NOT NULL, owner_id INTEGER NOT NULL DEFAULT 0,
    reserved_tokens INTEGER NOT NULL DEFAULT 0, used_tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(day, scope, owner_id)
);
"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db() -> None:
    with _lock, _connect() as conn:
        conn.executescript(_SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(meetings)").fetchall()}
        for name, definition in {
            "token_budget": "INTEGER NOT NULL DEFAULT 0",
            "prompt_tokens": "INTEGER NOT NULL DEFAULT 0",
            "completion_tokens": "INTEGER NOT NULL DEFAULT 0",
            "total_tokens": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE meetings ADD COLUMN {name} {definition}")
        existing = conn.execute("SELECT COUNT(*) FROM participants").fetchone()[0]
        if not existing:
            stamp = _now()
            conn.executemany(
                "INSERT INTO participants(id,name,model_label,role,avatar,color,persona_json,"
                "capabilities_json,sort_order,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(p["id"], p["name"], p["model_label"], p["role"], p["avatar"], p["color"],
                  json.dumps(p["persona"], ensure_ascii=False), json.dumps(p["capabilities"], ensure_ascii=False),
                  index, stamp, stamp) for index, p in enumerate(DEFAULT_PARTICIPANTS)],
            )


def _fernet() -> Fernet:
    env = os.environ.get(_ENV_KEY, "").strip()
    if env:
        try:
            return Fernet(env.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise RuntimeError(f"{_ENV_KEY} 格式无效") from exc
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if KEY_PATH.is_file():
        raw = KEY_PATH.read_text(encoding="utf-8").strip()
    else:
        raw = Fernet.generate_key().decode("ascii")
        try:
            with KEY_PATH.open("x", encoding="utf-8") as handle:
                handle.write(raw + "\n")
            os.chmod(KEY_PATH, 0o600)
        except FileExistsError:
            raw = KEY_PATH.read_text(encoding="utf-8").strip()
    try:
        return Fernet(raw.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise RuntimeError("议事厅密钥文件格式无效") from exc


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii") if value else ""


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("议事厅 API Key 无法解密，请重新填写") from exc


def _key_hint(cipher: str) -> str:
    if not cipher:
        return ""
    try:
        raw = decrypt_secret(cipher)
    except RuntimeError:
        return "已配置（需重新填写）"
    return raw[:2] + "****" + raw[-4:] if len(raw) > 6 else "****"


def _provider(row: sqlite3.Row, *, secret: bool = False) -> Dict[str, Any]:
    item = dict(row)
    cipher = item.pop("api_key_cipher", "")
    item["api_key"] = decrypt_secret(cipher) if secret else ""
    item["has_api_key"] = bool(cipher)
    item["api_key_hint"] = _key_hint(cipher)
    item["enabled"] = bool(item["enabled"])
    return item


def _participant(row: sqlite3.Row) -> Dict[str, Any]:
    item = dict(row)
    item["persona"] = json.loads(item.pop("persona_json") or "{}")
    item["capabilities"] = json.loads(item.pop("capabilities_json") or "[]")
    item["enabled"] = bool(item["enabled"])
    return item


def list_providers(*, include_secrets: bool = False) -> List[Dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT * FROM provider_slots ORDER BY created_at,id").fetchall()
    return [_provider(row, secret=include_secrets) for row in rows]


def get_provider(slot_id: str, *, include_secret: bool = False) -> Optional[Dict[str, Any]]:
    with _lock, _connect() as conn:
        row = conn.execute("SELECT * FROM provider_slots WHERE id=?", (slot_id,)).fetchone()
    return _provider(row, secret=include_secret) if row else None


def save_provider(data: Dict[str, Any], *, slot_id: str = "") -> Dict[str, Any]:
    slot_id = slot_id or "slot-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
    old = get_provider(slot_id, include_secret=True) or {}
    key = str(data.get("api_key") or "")
    cipher = encrypt_secret(key or old.get("api_key", ""))
    # 新槽口必须有 KEY；已存在槽口允许只更新地址或模型。
    if not cipher:
        raise ValueError("请填写 API Key")
    stamp = _now()
    values = (
        str(data.get("name") or slot_id).strip(), str(data.get("protocol") or "openai_compatible"),
        str(data.get("base_url") or "").strip(), cipher, str(data.get("model") or "").strip(),
        float(data.get("temperature", 0.7)), int(data.get("max_tokens", 2048)),
        int(data.get("timeout", 60)), int(bool(data.get("enabled", True))), stamp, slot_id,
    )
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO provider_slots(id,name,protocol,base_url,api_key_cipher,model,temperature,"
            "max_tokens,timeout,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name,protocol=excluded.protocol,"
            "base_url=excluded.base_url,api_key_cipher=excluded.api_key_cipher,model=excluded.model,"
            "temperature=excluded.temperature,max_tokens=excluded.max_tokens,timeout=excluded.timeout,"
            "enabled=excluded.enabled,updated_at=excluded.updated_at",
            (slot_id, *values[:-1], values[-1]),
        )
    return get_provider(slot_id) or {}


def delete_provider(slot_id: str) -> bool:
    with _lock, _connect() as conn:
        used = conn.execute("SELECT COUNT(*) FROM participants WHERE provider_slot_id=?", (slot_id,)).fetchone()[0]
        if used:
            raise ValueError("该槽口仍被角色绑定，请先改绑或删除角色")
        cur = conn.execute("DELETE FROM provider_slots WHERE id=?", (slot_id,))
    return bool(cur.rowcount)


def record_provider_test(slot_id: str, ok: bool, message: str) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE provider_slots SET last_test_status=?,last_test_message=?,last_tested_at=? WHERE id=?",
            ("ok" if ok else "error", message[:500], _now(), slot_id),
        )


def list_participants() -> List[Dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT * FROM participants ORDER BY sort_order,id").fetchall()
    return [_participant(row) for row in rows]


_PARTICIPANT_FIELDS = (
    "name", "model_label", "role", "avatar", "color",
    "persona", "capabilities", "provider_slot_id", "enabled", "sort_order",
)


def get_participant(participant_id: str) -> Optional[Dict[str, Any]]:
    with _lock, _connect() as conn:
        row = conn.execute("SELECT * FROM participants WHERE id=?", (participant_id,)).fetchone()
    return _participant(row) if row else None


def save_participant(data: Dict[str, Any], *, participant_id: str = "") -> Dict[str, Any]:
    participant_id = participant_id or "seat-" + datetime.now().strftime("%Y%m%d%H%M%S%f")
    # 与 save_provider 保持一致：只覆盖本次提交的字段，避免只改绑定时抹空席位档案
    merged = dict(get_participant(participant_id) or {})
    merged.update({key: value for key, value in data.items() if key in _PARTICIPANT_FIELDS})
    persona = merged.get("persona") if isinstance(merged.get("persona"), dict) else {}
    capabilities = merged.get("capabilities") if isinstance(merged.get("capabilities"), list) else []
    stamp = _now()
    values = (
        str(merged.get("name") or "").strip(), str(merged.get("model_label") or "").strip(),
        str(merged.get("role") or "").strip(), str(merged.get("avatar") or "").strip(),
        str(merged.get("color") or "").strip(), json.dumps(persona, ensure_ascii=False),
        json.dumps([str(x) for x in capabilities if str(x).strip()], ensure_ascii=False),
        str(merged.get("provider_slot_id") or "").strip(), int(bool(merged.get("enabled", True))),
        int(merged.get("sort_order", 0)), stamp, participant_id,
    )
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO participants(id,name,model_label,role,avatar,color,persona_json,capabilities_json,"
            "provider_slot_id,enabled,sort_order,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name,model_label=excluded.model_label,"
            "role=excluded.role,avatar=excluded.avatar,color=excluded.color,persona_json=excluded.persona_json,"
            "capabilities_json=excluded.capabilities_json,provider_slot_id=excluded.provider_slot_id,"
            "enabled=excluded.enabled,sort_order=excluded.sort_order,updated_at=excluded.updated_at",
            (participant_id, *values[:-1], values[-1]),
        )
    return get_participant(participant_id) or {}


def delete_participant(participant_id: str) -> bool:
    with _lock, _connect() as conn:
        cur = conn.execute("DELETE FROM participants WHERE id=?", (participant_id,))
    return bool(cur.rowcount)


def get_setting(key: str) -> str:
    with _lock, _connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else ""


def set_setting(key: str, value: str) -> None:
    with _lock, _connect() as conn:
        conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def get_limits() -> Dict[str, int]:
    raw = get_setting("limits_json")
    if not raw:
        return dict(DEFAULT_LIMITS)
    try:
        return normalize_limits(json.loads(raw))
    except (ValueError, TypeError, json.JSONDecodeError):
        return dict(DEFAULT_LIMITS)


def set_limits(data: Dict[str, Any]) -> Dict[str, int]:
    limits = normalize_limits(data, base=get_limits())
    set_setting("limits_json", json.dumps(limits, ensure_ascii=False))
    return limits


def create_meeting(meeting: Dict[str, Any]) -> None:
    stamp = _now()
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO meetings(id,owner_id,topic,goal,constraints_json,success_json,max_rounds,"
            "current_round,phase,status,seq,token_budget,prompt_tokens,completion_tokens,total_tokens,"
            "snapshot_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (meeting["id"], meeting["owner_id"], meeting["topic"], meeting.get("goal", ""),
             json.dumps(meeting.get("constraints", []), ensure_ascii=False),
             json.dumps(meeting.get("success_criteria", []), ensure_ascii=False), meeting["max_rounds"],
             meeting.get("current_round", 0), meeting.get("phase", "lobby"), "running", 0,
             int(meeting.get("token_budget", 0)), int(meeting.get("prompt_tokens", 0)),
             int(meeting.get("completion_tokens", 0)), int(meeting.get("total_tokens", 0)),
             json.dumps(meeting, ensure_ascii=False), stamp, stamp),
        )


def get_meeting(meeting_id: str, owner_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    with _lock, _connect() as conn:
        if owner_id is None:
            row = conn.execute("SELECT * FROM meetings WHERE id=?", (meeting_id,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM meetings WHERE id=? AND owner_id=?", (meeting_id, owner_id)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["snapshot"] = json.loads(item.pop("snapshot_json"))
    item["constraints"] = json.loads(item.pop("constraints_json"))
    item["success_criteria"] = json.loads(item.pop("success_json"))
    return item


def append_event(meeting_id: str, event: Dict[str, Any], snapshot: Dict[str, Any]) -> None:
    """同一事务写事件和快照，避免 SSE 重放出半截状态。"""
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO meeting_events(meeting_id,seq,type,at,phase,payload_json) VALUES(?,?,?,?,?,?)",
            (meeting_id, event["seq"], event["type"], event["at"], event["phase"], json.dumps(event["payload"], ensure_ascii=False)),
        )
        conn.execute(
            "UPDATE meetings SET phase=?,current_round=?,status=?,seq=?,token_budget=?,prompt_tokens=?,"
            "completion_tokens=?,total_tokens=?,snapshot_json=?,updated_at=? WHERE id=?",
            (snapshot.get("phase", "lobby"), snapshot.get("current_round", 0), snapshot.get("status", "running"),
             event["seq"], int(snapshot.get("token_budget", 0)), int(snapshot.get("prompt_tokens", 0)),
             int(snapshot.get("completion_tokens", 0)), int(snapshot.get("total_tokens", 0)),
             json.dumps(snapshot, ensure_ascii=False), _now(), meeting_id),
        )


def save_meeting_snapshot(meeting_id: str, snapshot: Dict[str, Any]) -> None:
    with _lock, _connect() as conn:
        conn.execute(
            "UPDATE meetings SET phase=?,current_round=?,status=?,seq=?,token_budget=?,prompt_tokens=?,"
            "completion_tokens=?,total_tokens=?,snapshot_json=?,updated_at=? WHERE id=?",
            (snapshot.get("phase", "lobby"), snapshot.get("current_round", 0), snapshot.get("status", "running"),
             snapshot.get("seq", 0), int(snapshot.get("token_budget", 0)), int(snapshot.get("prompt_tokens", 0)),
             int(snapshot.get("completion_tokens", 0)), int(snapshot.get("total_tokens", 0)),
             json.dumps(snapshot, ensure_ascii=False), _now(), meeting_id),
        )


def list_events(meeting_id: str, after_seq: int = 0) -> List[Dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM meeting_events WHERE meeting_id=? AND seq>? ORDER BY seq", (meeting_id, after_seq)
        ).fetchall()
    return [{"meeting_id": r["meeting_id"], "seq": r["seq"], "type": r["type"], "at": r["at"],
             "phase": r["phase"], "payload": json.loads(r["payload_json"])} for r in rows]


def _today() -> str:
    return datetime.now().astimezone().date().isoformat()


def reserve_daily_tokens(owner_id: int, amount: int, limits: Dict[str, int], *, bypass_user: bool = False) -> tuple[str, str]:
    """原子预留全站与用户当日 Token；返回 (拒绝原因, 账期日)。"""
    amount = max(0, int(amount))
    day = _today()
    if not amount:
        return "", day
    scopes = [("global", 0, int(limits["daily_token_budget"]))]
    if not bypass_user:
        scopes.append(("user", owner_id, int(limits["daily_token_budget_per_user"])))
    with _lock, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for scope, scope_owner, budget in scopes:
            row = conn.execute(
                "SELECT reserved_tokens,used_tokens FROM token_ledger WHERE day=? AND scope=? AND owner_id=?",
                (day, scope, scope_owner),
            ).fetchone()
            reserved = int(row["reserved_tokens"] or 0) if row else 0
            used = int(row["used_tokens"] or 0) if row else 0
            if used + reserved + amount > budget:
                label = "全站" if scope == "global" else "你的"
                return f"{label}今日 Token 预算不足，已停止本次调用", day
        for scope, scope_owner, _budget in scopes:
            conn.execute(
                "INSERT INTO token_ledger(day,scope,owner_id,reserved_tokens,used_tokens) VALUES(?,?,?,?,0) "
                "ON CONFLICT(day,scope,owner_id) DO UPDATE SET reserved_tokens=reserved_tokens+excluded.reserved_tokens",
                (day, scope, scope_owner, amount),
            )
    return "", day


def reconcile_daily_tokens(day: str, owner_id: int, reserved: int, actual: int, *, bypass_user: bool = False) -> None:
    scopes = [("global", 0)]
    if not bypass_user:
        scopes.append(("user", owner_id))
    with _lock, _connect() as conn:
        for scope, scope_owner in scopes:
            conn.execute(
                "UPDATE token_ledger SET reserved_tokens=CASE WHEN reserved_tokens>? THEN reserved_tokens-? ELSE 0 END, "
                "used_tokens=used_tokens+? WHERE day=? AND scope=? AND owner_id=?",
                (reserved, reserved, max(0, int(actual)), day, scope, scope_owner),
            )


def get_daily_token_usage() -> Dict[str, Any]:
    day = _today()
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(reserved_tokens),0) AS reserved,COALESCE(SUM(used_tokens),0) AS used "
            "FROM token_ledger WHERE day=? AND scope='global'",
            (day,),
        ).fetchone()
    return {"day": day, "reserved_tokens": int(row["reserved"] or 0), "used_tokens": int(row["used"] or 0)}


def count_user_meetings_today(owner_id: int) -> int:
    with _lock, _connect() as conn:
        return int(conn.execute(
            "SELECT COUNT(*) FROM meetings WHERE owner_id=? AND substr(created_at,1,10)=date('now','localtime')",
            (owner_id,),
        ).fetchone()[0])


def count_active_meetings(owner_id: int) -> int:
    with _lock, _connect() as conn:
        return int(conn.execute(
            "SELECT COUNT(*) FROM meetings WHERE owner_id=? AND status IN ('running','paused')",
            (owner_id,),
        ).fetchone()[0])


def recover_interrupted_meetings() -> int:
    """服务重启后不自动续跑，释放遗留运行态占用的并发额度。"""
    with _lock, _connect() as conn:
        rows = conn.execute("SELECT id,snapshot_json FROM meetings WHERE status IN ('running','paused')").fetchall()
        for row in rows:
            snapshot = json.loads(row["snapshot_json"])
            snapshot["status"] = "completed"
            snapshot["completed_reason"] = "error"
            seq = int(snapshot.get("seq") or 0) + 1
            snapshot["seq"] = seq
            event = {"meeting_id": row["id"], "seq": seq, "type": "meeting.completed",
                     "at": _now(), "phase": snapshot.get("phase", "lobby"),
                     "payload_json": json.dumps({"reason": "error"}, ensure_ascii=False)}
            conn.execute(
                "INSERT INTO meeting_events(meeting_id,seq,type,at,phase,payload_json) VALUES(?,?,?,?,?,?)",
                (event["meeting_id"], seq, event["type"], event["at"], event["phase"], event["payload_json"]),
            )
            conn.execute(
                "UPDATE meetings SET status='completed',seq=?,snapshot_json=?,updated_at=? WHERE id=?",
                (seq, json.dumps(snapshot, ensure_ascii=False), _now(), row["id"]),
            )
    return len(rows)


def list_meetings(owner_id: int, limit: int = 30) -> List[Dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT id,topic,phase,status,current_round,seq,total_tokens,created_at,updated_at FROM meetings "
            "WHERE owner_id=? ORDER BY created_at DESC LIMIT ?", (owner_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]
