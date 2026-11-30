"""Edit requests: the "Nhờ AI dựng" button of the Web Studio asks an AI agent to plan and run the edit of a finished
video with `short-video-kit`.

The Studio only records the request (a row in `edit_requests` plus a Markdown brief in `<workspace>/edit_requests/`);
an agent picks it up with `vf edit-request watch|list|show|claim|done|fail`. No LLM runs inside the toolkit: the agent
is the brain, this is the mailbox. Statuses: pending -> claimed -> done | failed, or cancelled (only while pending).
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

from vforge.config import defaults
from vforge.core import database as core_db
from vforge.core import paths as core_paths

OPEN_STATUSES = ("pending", "claimed")
ALL_STATUSES = ("pending", "claimed", "done", "failed", "cancelled")


class EditRequestError(Exception):
    """A request that cannot be made or changed (message is meant for people)."""


def requests_dir() -> Path:
    d = core_db.PROJECT_ROOT / "edit_requests"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _row(conn, request_id: int) -> Optional[dict]:
    r = conn.execute(
        """SELECT e.*, p.title AS project_title, p.slug AS project_slug FROM edit_requests e
           JOIN projects p ON p.id = e.project_id WHERE e.id = ?""",
        (int(request_id),),
    ).fetchone()
    return dict(r) if r else None


def get(conn, request_id: int) -> Optional[dict]:
    return _row(conn, request_id)


def latest_for_project(conn, project_id: int) -> Optional[dict]:
    r = conn.execute("SELECT id FROM edit_requests WHERE project_id = ? ORDER BY id DESC LIMIT 1", (int(project_id),)).fetchone()
    return _row(conn, r["id"]) if r else None


def list_requests(conn, status: str = "") -> List[dict]:
    """Requests, oldest first. `status` may be one status, `open` (pending + claimed) or empty (all)."""
    if status == "open":
        where, params = "WHERE e.status IN ('pending', 'claimed')", ()
    elif status:
        where, params = "WHERE e.status = ?", (status,)
    else:
        where, params = "", ()
    rows = conn.execute(
        f"""SELECT e.*, p.title AS project_title, p.slug AS project_slug FROM edit_requests e
            JOIN projects p ON p.id = e.project_id {where} ORDER BY e.id ASC""",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def readiness(conn, project_id: int) -> dict:
    """{'ok': bool, 'scenes': n, 'clips': n}: a video can be edited once every scene has its clip."""
    scenes = conn.execute("SELECT video_clip_relpath FROM scenes WHERE project_id = ?", (int(project_id),)).fetchall()
    clips = sum(1 for s in scenes if s["video_clip_relpath"] and (core_db.PROJECT_ROOT / s["video_clip_relpath"]).is_file())
    return {"ok": bool(scenes) and clips == len(scenes), "scenes": len(scenes), "clips": clips}


def create(conn, project_id: int, note: str = "", requested_by: str = "") -> dict:
    proj = conn.execute("SELECT id FROM projects WHERE id = ?", (int(project_id),)).fetchone()
    if not proj:
        raise EditRequestError("Không tìm thấy video.")
    ready = readiness(conn, project_id)
    if not ready["ok"]:
        raise EditRequestError(f"Video chưa đủ clip để dựng (có {ready['clips']}/{ready['scenes']} cảnh).")
    open_one = conn.execute(
        "SELECT id, status FROM edit_requests WHERE project_id = ? AND status IN ('pending', 'claimed') ORDER BY id DESC LIMIT 1", (int(project_id),)
    ).fetchone()
    if open_one:
        state = "đang chờ Agent" if open_one["status"] == "pending" else "đang được Agent dựng"
        raise EditRequestError(f"Video này đã có yêu cầu dựng #{open_one['id']} ({state}).")
    cur = conn.execute(
        "INSERT INTO edit_requests (project_id, status, note, requested_by, created_at) VALUES (?, 'pending', ?, ?, ?)",
        (int(project_id), (note or "").strip()[:2000], (requested_by or "")[:80], time.time()),
    )
    request_id = cur.lastrowid
    conn.commit()
    brief_rel = write_brief(conn, request_id)
    conn.execute("UPDATE edit_requests SET brief_relpath = ? WHERE id = ?", (brief_rel, request_id))
    conn.commit()
    return _row(conn, request_id) or {}


def claim(conn, request_id: int, agent: str = "") -> dict:
    req = _row(conn, request_id)
    if not req:
        raise EditRequestError(f"Không có yêu cầu #{request_id}.")
    if req["status"] == "claimed" and (not agent or req["agent"] == agent):
        return req  # claiming again by the same agent is fine
    if req["status"] != "pending":
        raise EditRequestError(f"Yêu cầu #{request_id} đang ở trạng thái `{req['status']}`, không nhận được nữa.")
    conn.execute("UPDATE edit_requests SET status = 'claimed', agent = ?, claimed_at = ? WHERE id = ? AND status = 'pending'", ((agent or "agent")[:80], time.time(), int(request_id)))
    conn.commit()
    return _row(conn, request_id) or {}


def finish(conn, request_id: int, ok: bool, note: str = "") -> dict:
    req = _row(conn, request_id)
    if not req:
        raise EditRequestError(f"Không có yêu cầu #{request_id}.")
    if req["status"] not in OPEN_STATUSES:
        raise EditRequestError(f"Yêu cầu #{request_id} đã ở trạng thái `{req['status']}`.")
    conn.execute(
        "UPDATE edit_requests SET status = ?, result_note = ?, finished_at = ? WHERE id = ?",
        ("done" if ok else "failed", (note or "").strip()[:2000], time.time(), int(request_id)),
    )
    conn.commit()
    return _row(conn, request_id) or {}


def cancel(conn, request_id: int) -> dict:
    req = _row(conn, request_id)
    if not req:
        raise EditRequestError(f"Không có yêu cầu #{request_id}.")
    if req["status"] != "pending":
        raise EditRequestError("Chỉ hủy được yêu cầu chưa có Agent nhận.")
    conn.execute("UPDATE edit_requests SET status = 'cancelled', finished_at = ? WHERE id = ?", (time.time(), int(request_id)))
    conn.commit()
    return _row(conn, request_id) or {}


# --- the brief an agent reads ---
def _kit_state() -> tuple:
    kit = core_paths.kit_root()
    skill = kit / "skill" / "short-video-editing" / "SKILL.md"
    return kit, skill.is_file()


def _cell(text: str) -> str:
    return " ".join(str(text or "").replace("|", "/").split())


def brief_markdown(conn, request_id: int) -> str:
    req = _row(conn, request_id)
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (req["project_id"],)).fetchone()
    scenes = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order, id", (req["project_id"],)).fetchall()]
    camp = conn.execute("SELECT title, slug FROM campaigns WHERE id = ?", (proj["campaign_id"],)).fetchone()
    kit, kit_ok = _kit_state()
    slug = proj["slug"] or ""
    total = sum(float(s["duration_sec"] or 0) for s in scenes)
    proj_dir = core_db.MEDIA_STORAGE_DIR / f"proj_{proj['id']}"
    has_voice = (proj_dir / "full_voiceover_elevenlabs_v3.mp3").exists()
    master = proj["merged_video_relpath"] or ""
    key_scenes = [str(i) for i, s in enumerate(scenes, 1) if s.get("key_scene")]
    lines = [
        f"# Yêu cầu dựng video #{req['id']}: {proj['title']}",
        "",
        f"- **Người yêu cầu:** {req['requested_by'] or 'không rõ'} · lúc {time.strftime('%Y-%m-%d %H:%M', time.localtime(req['created_at']))}",
        f"- **Chiến dịch:** {camp['title'] if camp else '-'}",
        f"- **Video:** `{slug or 'không có thư mục dự án (tạo trên Web Studio)'}` (id {proj['id']}) · {len(scenes)} cảnh · {total:.1f}s sau tăng tốc · {proj['aspect_ratio']} · tốc độ {defaults.speed(proj['speed_multiplier']):g}x",
        f"- **Giọng đọc:** {'có' if has_voice else 'chưa có (bản master không tiếng)'} · **bản master hiện tại:** `{master or 'chưa có'}`",
        f"- **Cảnh quan trọng (Veo 3 Quality):** {', '.join(key_scenes) if key_scenes else 'chưa đánh dấu'}",
        f"- **short-video-kit:** `{kit}` ({'tìm thấy' if kit_ok else 'KHÔNG tìm thấy, báo người dùng rồi dừng'})",
        "",
        "## Yêu cầu thêm của người dùng",
        "",
        req["note"] or "_Không có. Hãy chọn thể loại, phong cách, nhạc và phụ đề theo playbook phù hợp với video này._",
        "",
        "## Việc cần làm",
        "",
        f"1. Nhận việc: `vf edit-request claim {req['id']} --agent <tên của bạn>`.",
        f"2. Đọc `{kit / 'skill' / 'short-video-editing' / 'SKILL.md'}` và `{kit / 'CLAUDE.md'}`; làm theo quy trình của skill (phân tích, chọn playbook, kế hoạch dựng, kiểm tra bằng các checker).",
        f"3. Xuất gói dựng của video: `vf edit {slug or '<slug>'}` (tạo `04_edit/`, `edit-plan.md` theo định dạng kit, `clips/shot_NN.mp4`, `project.json`). Đừng tạo lại ảnh hoặc clip trên Google Flow.",
        "4. Viết kế hoạch dựng và kết quả vào `projects/<slug>/04_edit/svk/` (không sửa file nào trong toolkit).",
        "5. **Hỏi người dùng trước** khi cài npm/Chromium cho Remotion, tải file hoặc đụng tới giọng đọc ElevenLabs.",
        f"6. Xong: `vf edit-request done {req['id']} --note \"đã làm gì, file kết quả nằm đâu\"`; không làm được: `vf edit-request fail {req['id']} --note \"lý do\"`.",
        "",
        "Trả lời người dùng bằng tiếng Việt; không đọc hay in khoá API, cookie, mật khẩu.",
        "",
        "## Các cảnh (theo thứ tự, thời lượng sau tăng tốc)",
        "",
        "| # | Giây | Nhãn | Mô tả | Lời thoại | Chữ nổi | Quan trọng |",
        "|---|------|------|-------|-----------|---------|------------|",
    ]
    for i, s in enumerate(scenes, 1):
        lines.append(
            f"| {i} | {float(s['duration_sec'] or 0):.1f} | {_cell(s['phase_label'])} | {_cell(s['description_vi'])} | "
            f"{_cell(s['voiceover_vi'])} | {_cell(s['on_screen_text'])} | {'có' if s.get('key_scene') else ''} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_brief(conn, request_id: int) -> str:
    """Write the brief to `<workspace>/edit_requests/request_<id>_<slug>.md`; returns its path relative to the workspace."""
    req = _row(conn, request_id)
    slug = req["project_slug"] or f"video-{req['project_id']}"
    path = requests_dir() / f"request_{request_id}_{slug}.md"
    path.write_text(brief_markdown(conn, request_id), encoding="utf-8")
    return path.relative_to(core_db.PROJECT_ROOT).as_posix()
