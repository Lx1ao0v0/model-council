# -*- coding: utf-8 -*-
"""模型议事厅独立版 Flask 入口。"""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from auth import auth_enabled, current_user
from config import PROJECT_ROOT
from roundtable import db
from roundtable.routes import bp as roundtable_bp, pages_bp as roundtable_pages_bp


def _secret_key() -> str:
    configured = os.environ.get("COUNCIL_SECRET_KEY", "").strip()
    if configured:
        return configured
    path = PROJECT_ROOT / "config" / "session.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    value = secrets.token_hex(32)
    path.write_text(value + "\n", encoding="utf-8")
    return value


def create_app() -> Flask:
    app = Flask(__name__, template_folder=str(PROJECT_ROOT / "templates"))
    app.config.update(
        SECRET_KEY=_secret_key(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COUNCIL_COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    db.init_db()
    db.recover_interrupted_meetings()
    app.register_blueprint(roundtable_bp)
    app.register_blueprint(roundtable_pages_bp)

    @app.get("/")
    def index():
        return redirect("/roundtable/")

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not auth_enabled():
            return redirect("/roundtable/")
        error = ""
        if request.method == "POST":
            expected = os.environ.get("COUNCIL_ADMIN_PASSWORD", "")
            supplied = str(request.form.get("password") or "")
            origin = request.headers.get("Origin", "")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                return jsonify({"error": "请求来源无效"}), 403
            if hmac.compare_digest(supplied, expected):
                session.clear()
                session["council_admin"] = True
                return redirect("/admin/roundtable")
            error = "密码不正确"
        return render_template("login.html", error=error)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.get("/admin/roundtable")
    def admin_page():
        if current_user() is None:
            return redirect("/login")
        return render_template("admin_roundtable.html")

    @app.get("/static/admin_roundtable.js")
    def admin_js():
        return send_from_directory(PROJECT_ROOT / "backend" / "js", "admin_roundtable.js", mimetype="application/javascript")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(Exception)
    def handle_error(error):
        from werkzeug.exceptions import HTTPException
        if isinstance(error, HTTPException):
            return jsonify({"code": error.code, "message": error.description, "data": None}), error.code
        app.logger.exception("议事厅请求失败")
        return jsonify({"code": 500, "message": "服务器内部错误", "data": None}), 500

    return app


if __name__ == "__main__":
    create_app().run(
        host=os.environ.get("COUNCIL_HOST", "127.0.0.1"),
        port=int(os.environ.get("COUNCIL_PORT", "8787")),
        debug=False,
    )
