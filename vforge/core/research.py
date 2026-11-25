"""Research phase of a video (before any image / video is generated): ordered steps, their live status and an
activity feed, shared by the `vf` CLI (writes) and the Web Studio (reads).

The AI agent reports what it is doing with `vf step <slug> <step> --status running|done|error --note "..."`; the vf
commands that do research work (`new`, `research-add`, `brief-validate`, `plan-validate`) report their own step. When
nothing was reported for a step but its artifact already exists on disk (brief.json, plan.json, sources.jsonl ...),
the step is *inferred* as done, so the screen stays truthful even if the agent forgets to report.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

# (key, label, description, optional)
STEPS = [
    ("init", "Khởi tạo video", "Tạo thư mục dự án và đăng ký video vào Studio.", False),
    ("strategy", "Lập kế hoạch nghiên cứu", "Chọn mức độ sâu và các đợt tìm kiếm (`vf research-plan`): thị trường, video viral, giọng khách hàng, xu hướng, ý tưởng.", False),
    ("sources", "Khảo sát nguồn", "Tìm và giải phẫu video viral, đối thủ, review; ghi từng nguồn vào sổ chứng cứ (`vf source add`).", False),
    ("analysis", "Giải phẫu video mẫu", "Tải video mẫu, tách nhịp cắt, bóc lời thoại, trích khung hình khóa. Chỉ dùng khi có video mẫu.", True),
    ("insights", "Phân tích khán giả và thị trường", "Nỗi đau (có bằng chứng), mong muốn, phản đối, câu chữ khách dùng, đối thủ và khoảng trống (insights.json).", False),
    ("concepts", "Ý tưởng đột biến", "Nghĩ nhiều ý tưởng, áp dụng kỹ thuật sáng tạo, chấm điểm, loại ý tầm thường, chọn ý đột biến nhất (concepts.json).", False),
    ("brief", "Viết brief nội dung", "Sản phẩm, điểm mạnh, nỗi đau, điểm nổ thị giác và neo hình ảnh (nhân vật, bối cảnh, sản phẩm).", False),
    ("plan", "Thiết kế kịch bản và prompt", "Danh sách cảnh: mô tả, lời thoại, prompt ảnh và prompt video cho từng cảnh.", False),
    ("validate", "Kiểm tra và đồng bộ vào Studio", "Kiểm tra độ sâu nghiên cứu, khóa đồng nhất, bộ lọc Veo, tốc độ thoại; ghi kịch bản vào Studio.", False),
]
STEP_KEYS = [s[0] for s in STEPS]
OPTIONAL_STEPS = {s[0] for s in STEPS if s[3]}
STATUSES = ("pending", "running", "done", "error", "skipped")
STALE_RUNNING_SEC = 30 * 60  # a step "running" with no news for this long is shown as stalled

# stages of the pipeline strip that come from research steps
RESEARCH_STAGE_STEPS = ("init", "strategy", "sources", "insights", "concepts", "brief")
SCRIPT_STAGE_STEPS = ("plan", "validate")

BRIEF_TEMPLATE_MARKERS = ("(USP 1)", "(USP 2)", "Nỗi đau khách hàng #1")


class ResearchError(ValueError):
    """Unknown step or status."""


def step_label(key: str) -> str:
    return next((s[1] for s in STEPS if s[0] == key), key)


def report(conn, project_id: int, step: str, status: str = "running", note: str = "") -> dict:
    """Record the live status of one research step (and an entry in the activity feed). Caller commits."""
    step = (step or "").strip().lower()
    status = (status or "running").strip().lower()
    if step not in STEP_KEYS:
        raise ResearchError(f"Bước không hợp lệ: `{step}`. Các bước: {', '.join(STEP_KEYS)}.")
    if status not in STATUSES:
        raise ResearchError(f"Trạng thái không hợp lệ: `{status}`. Dùng một trong: {', '.join(STATUSES)}.")
    note = (note or "").strip()[:2000]
    now = time.time()
    row = conn.execute("SELECT status, started_at FROM research_steps WHERE project_id = ? AND step_key = ?", (project_id, step)).fetchone()
    started = row["started_at"] if row and row["started_at"] else None
    if status == "running" and (row is None or row["status"] != "running" or not started):
        started = now
    if row is None:
        conn.execute(
            "INSERT INTO research_steps (project_id, step_key, status, note, started_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, step, status, note, started, now),
        )
    else:
        conn.execute(
            "UPDATE research_steps SET status = ?, note = CASE WHEN ? != '' THEN ? ELSE note END, started_at = ?, updated_at = ? WHERE project_id = ? AND step_key = ?",
            (status, note, note, started, now, project_id, step),
        )
    message = note or f"{step_label(step)}: {status}"
    conn.execute(
        "INSERT INTO research_events (project_id, step_key, status, message, created_at) VALUES (?, ?, ?, ?, ?)",
        (project_id, step, status, message, now),
    )
    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))
    return {"step": step, "status": status, "note": note}


def log_event(conn, project_id: int, step: str, message: str, status: str = "") -> None:
    """A line in the activity feed without changing any step status (e.g. each source added, each depth check). Caller commits."""
    now = time.time()
    conn.execute(
        "INSERT INTO research_events (project_id, step_key, status, message, created_at) VALUES (?, ?, ?, ?, ?)",
        (project_id, step if step in STEP_KEYS else "", status, (message or "")[:2000], now),
    )
    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))


def feed(conn, project_id: int, limit: int = 60) -> List[dict]:
    rows = conn.execute(
        "SELECT id, step_key, status, message, created_at FROM research_events WHERE project_id = ? ORDER BY id DESC LIMIT ?",
        (project_id, limit),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


def running_project_ids(conn) -> set:
    """Videos with a research step reported `running` recently (not stalled)."""
    rows = conn.execute(
        "SELECT DISTINCT project_id FROM research_steps WHERE status = 'running' AND updated_at > ?", (time.time() - STALE_RUNNING_SEC,)
    ).fetchall()
    return {r["project_id"] for r in rows}


# --- artifacts on disk ------------------------------------------------------------------------------------------
_SLUG_RE = re.compile(r"^[a-z0-9_-]+$")


def project_dir(root: Path, slug: str) -> Optional[Path]:
    slug = (slug or "").strip()
    if not slug or not _SLUG_RE.match(slug):
        return None
    return Path(root) / "projects" / slug


def brief_state(path: Path) -> str:
    """`missing` | `template` (still the placeholder `vf new` seeded) | `written`."""
    if not path.is_file():
        return "missing"
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
        json.loads(text)
    except Exception:
        return "written"  # being written / invalid JSON: surfaced by brief-validate, still counts as touched
    return "template" if any(m in text for m in BRIEF_TEMPLATE_MARKERS) else "written"


def _json_has(path: Path, keys) -> bool:
    """The file parses as a JSON object and has at least one non-empty value under `keys`."""
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return False
    return isinstance(data, dict) and any(data.get(k) for k in keys)


def artifacts(root: Path, slug: str, db_scene_count: int) -> Dict[str, bool]:
    """Cheap existence checks used to infer step status."""
    pdir = project_dir(root, slug)
    out = {"strategy": False, "sources": False, "analysis": False, "insights": False, "concepts": False, "brief": False, "plan": False, "validate": db_scene_count > 0}
    if pdir is None:
        out["plan"] = db_scene_count > 0
        return out
    res = pdir / "01_research"
    out["strategy"] = (res / "research_plan.json").is_file()
    out["insights"] = _json_has(res / "insights.json", ("audience", "market"))
    out["concepts"] = _json_has(res / "concepts.json", ("candidates",))
    sources = res / "sources.jsonl"
    out["sources"] = (sources.is_file() and sources.stat().st_size > 0) or any(res.glob("*viral_content_brief.json"))
    out["analysis"] = (res / "refs" / "01_video_keyframe_analysis.json").is_file()
    out["brief"] = brief_state(res / "brief.json") == "written"
    out["plan"] = (pdir / "02_plan" / "plan.json").is_file() or db_scene_count > 0
    return out


def steps_for_project(conn, project_id: int, found: Dict[str, bool]) -> List[dict]:
    """Every step with its effective status: reported status wins, otherwise inferred from the artifacts."""
    explicit = {r["step_key"]: dict(r) for r in conn.execute("SELECT * FROM research_steps WHERE project_id = ?", (project_id,)).fetchall()}
    now = time.time()
    out: List[dict] = []
    for key, label, desc, optional in STEPS:
        row = explicit.get(key)
        status, note, inferred, updated, started = "pending", "", False, None, None
        if row:
            status, note, updated, started = row["status"], row["note"], row["updated_at"], row["started_at"]
            if status == "running" and updated and now - updated > STALE_RUNNING_SEC:
                status = "stale"
        if (not row or status == "pending") and key == "init":
            status, inferred = "done", True
        elif (not row or status == "pending") and found.get(key):
            status, inferred = "done", True
        elif (not row or status == "pending") and key == "analysis" and found.get("plan"):
            status, inferred = "skipped", True  # the plan exists without a sample video: the optional step was not used
        out.append({
            "key": key, "label": label, "description": desc, "optional": optional, "status": status,
            "note": note, "inferred": inferred, "updated_at": updated, "started_at": started,
        })
    if next((s for s in out if s["key"] == "validate"), {}).get("status") == "done":
        # the plan is validated and synced: a step nobody reported and with no artifact was simply not recorded
        for s in out:
            if s["status"] == "pending" and not explicit.get(s["key"]):
                s["status"], s["inferred"] = "skipped", True
    return out


def current_step(steps: List[dict]) -> Optional[dict]:
    """The step being worked on: a running one, else the first required step not finished."""
    for s in steps:
        if s["status"] == "running":
            return s
    for s in steps:
        if s["status"] in ("pending", "error", "stale") and not (s["optional"] and s["status"] == "pending"):
            return s
    return None


def phase(steps: List[dict]) -> str:
    """`ready` once the plan is validated and synced; `error` if a required step failed; otherwise `research`."""
    by = {s["key"]: s["status"] for s in steps}
    if by.get("validate") == "done":
        return "ready"
    if any(s["status"] == "error" for s in steps):
        return "error"
    return "research"


def backfill_project_slugs(conn, root: Path) -> int:
    """Give videos made before `projects.slug` existed their slug, read from `projects/<slug>/project.json`."""
    pdir = Path(root) / "projects"
    if not pdir.is_dir():
        return 0
    changed = 0
    for folder in sorted(pdir.iterdir()):
        mp = folder / "project.json"
        if not mp.is_file() or not _SLUG_RE.match(folder.name):
            continue
        try:
            pid = int(json.loads(mp.read_text(encoding="utf-8")).get("db_project_id") or 0)
        except Exception:
            continue
        if pid > 0:
            cur = conn.execute("UPDATE projects SET slug = ? WHERE id = ? AND slug = ''", (folder.name, pid))
            changed += cur.rowcount or 0
    if changed:
        conn.commit()
    return changed
