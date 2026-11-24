#!/usr/bin/env python3
"""Launcher for FLOW ULTRA STUDIO v2.0 (FastAPI + SQLite Multi-User AI Video Platform)."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # until vf_boot has pointed the bytecode cache at the workspace

import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vf_boot  # noqa: E402

vf_boot.configure(sys.argv)  # honours --workspace / VF_WORKSPACE

import uvicorn  # noqa: E402

from vforge.core.console import ensure_utf8_streams  # noqa: E402
from vforge.core.paths import WorkspaceError  # noqa: E402
from vforge.core.database import init_db  # noqa: E402

ensure_utf8_streams()


def main() -> int:
    parser = argparse.ArgumentParser(description="Khởi chạy FLOW ULTRA STUDIO v2.0 (FastAPI + SQLite Multi-User).")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port number (default: 8765)")
    parser.add_argument("--workspace", type=str, default=None, help="Workspace folder holding all data (default: $VF_WORKSPACE or workspace.json found upwards)")
    args = parser.parse_args()

    try:
        init_db()
    except WorkspaceError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    print("=" * 78)
    print("🚀 FLOW ULTRA STUDIO v2.0 (MULTI-USER · MULTI-GENRE · SQLITE + FASTAPI)")
    print(f"🌐 Truy cập hệ thống tại: http://{args.host}:{args.port}")
    print("👤 Tài khoản quản trị  : `admin` (mật khẩu: biến VF_ADMIN_PASSWORD hoặc file .initial_admin_password cạnh flow_studio.db)")
    print("=" * 78)

    uvicorn.run("vforge.studio.server:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
