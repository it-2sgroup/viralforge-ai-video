"""`time`: how long each step of a video really took (recorded in `projects/<slug>/project.json`)."""
from __future__ import annotations

import argparse

from vforge.cli import common as C
from vforge.core import timing


def cmd_time(args: argparse.Namespace) -> int:
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    if not (pdir / "project.json").is_file():
        raise C.InputError(f"Không có dự án `{slug}` (thiếu project.json).")
    if args.reset:
        timing.clear(pdir)
    data = timing.summary(pdir)
    lines = [f"{row['step']}: {timing.fmt(row['seconds'])} ({row['runs']} lần" + (f", {row['failed']} lỗi" if row["failed"] else "") + ")" for row in data["steps"]]
    C.emit_output(
        {
            "ok": True,
            "command": "time",
            "summary": (
                f"`{slug}`: {timing.fmt(data['active_seconds'])} làm việc thực tế"
                + (f", {timing.fmt(data['wall_seconds'])} từ lúc bắt đầu tới lúc xong" if data["wall_seconds"] else "")
                + "." if data["events"] else f"`{slug}` chưa có mốc thời gian nào (các lệnh `gen`, `retry`, `edit`... tự ghi từ bản này)."
            ),
            "by_step": lines,
            **data,
        },
        as_json=args.json,
    )
    return 0
