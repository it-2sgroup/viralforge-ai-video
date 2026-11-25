"""`step`: report what the AI agent is doing in the research phase, live on the Web Studio.

    vf step <slug>                                              list the steps and their status
    vf step <slug> sources --status running --note "Đang khảo sát TikTok VN"
    vf step <slug> sources --status done --note "Đã ghi 5 nguồn vào sources.jsonl"

Steps: init, sources, analysis (optional), brief, plan, validate. `new`, `research-add`, `brief-validate` and
`plan-validate` report their own step automatically; use this command for the work only the agent does (surveying,
reading keyframes, writing the brief / plan) so the person watching the screen sees each step as it happens.
"""
from __future__ import annotations

import argparse

from vforge.cli import common as C
from vforge.core import research as research_core


def cmd_step(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    if not slug:
        raise C.InputError(f"Tên dự án không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
    if args.step:
        pid = C.report_step(slug, args.step, args.status, args.note or "")
        done_msg = f"Đã ghi bước `{args.step.lower()}` = {args.status} cho `{slug}`; Web Studio cập nhật ngay."
    else:
        pid = C.register_video(slug)
        done_msg = ""

    conn = C.get_db()
    try:
        scene_count = conn.execute("SELECT COUNT(*) FROM scenes WHERE project_id = ?", (pid,)).fetchone()[0]
        steps = research_core.steps_for_project(conn, pid, research_core.artifacts(C.PROJECT_ROOT, slug, scene_count))
    finally:
        conn.close()
    listing = [{"step": s["key"], "label": s["label"], "status": s["status"], "inferred": s["inferred"], "note": s["note"]} for s in steps]
    cur = research_core.current_step(steps)
    C.emit_output(
        {
            "ok": True,
            "command": "step",
            "summary": done_msg or f"Các bước nghiên cứu của `{slug}`" + (f" — đang ở: {cur['label']}" if cur else " — đã sẵn sàng tạo ảnh và video."),
            "db_project_id": pid,
            "steps": listing,
        },
        as_json=args.json,
    )
    return 0
