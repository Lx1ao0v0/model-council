# -*- coding: utf-8 -*-
"""独立版会话认证：默认仅监听本机；设置管理员密码后启用登录。"""
from __future__ import annotations

import os
from functools import wraps
from typing import Any, Dict, Optional

from flask import jsonify, redirect, request, session

LOCAL_ADMIN: Dict[str, Any] = {"id": 0, "role": "admin", "name": "admin"}


def auth_enabled() -> bool:
    return bool(os.environ.get("COUNCIL_ADMIN_PASSWORD", "").strip())


def current_user() -> Optional[Dict[str, Any]]:
    if not auth_enabled():
        return dict(LOCAL_ADMIN)
    if session.get("council_admin") is True:
        return dict(LOCAL_ADMIN)
    return None


def is_admin() -> bool:
    user = current_user()
    return bool(user and user.get("role") == "admin")


def current_owner_id() -> int:
    user = current_user()
    return int(user.get("id") or 0) if user else 0


def _unauthorized():
    if request.path and not request.path.startswith("/api/") and "text/html" in request.headers.get("Accept", ""):
        return redirect("/login")
    return jsonify({"code": 401, "message": "请先登录", "data": None}), 401


def _forbidden(message: str = "需要管理员权限"):
    return jsonify({"code": 403, "message": message, "data": None}), 403


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return _unauthorized()
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            return _unauthorized()
        if str(user.get("role") or "") != "admin":
            return _forbidden()
        return fn(*args, **kwargs)
    return wrapper
