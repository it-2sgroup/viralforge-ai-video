"""`autonomy`: show what the person pre-approved in `<workspace>/autonomy.json` (the agent reads it instead of asking)."""
from __future__ import annotations

import argparse

from vforge.cli import common as C
from vforge.core import autonomy


def cmd_autonomy(args: argparse.Namespace) -> int:
    """Read-only on purpose: the file is written by the person, never by the toolkit or the agent."""
    present = autonomy.exists()
    data = autonomy.load()
    C.emit_output(
        {
            "ok": True,
            "command": "autonomy",
            "summary": (
                "Đã đọc autonomy.json của workspace (do người dùng viết, agent không được sửa)."
                if present else "Workspace chưa có autonomy.json: mọi việc cần hỏi (tải file, bỏ cổng nghiên cứu...) vẫn phải hỏi người dùng."
            ),
            "file_present": present,
            "settings": data,
        },
        as_json=args.json,
    )
    return 0
