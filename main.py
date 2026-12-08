# -*- coding: utf-8 -*-
"""开发启动入口；生产环境请使用 gunicorn 或 Docker。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("COUNCIL_HOST", "127.0.0.1"),
        port=int(os.environ.get("COUNCIL_PORT", "8787")),
        debug=False,
    )
