"""A `plan.json` carries the id of the database project it was synced with. Copying a plan to another video folder kept
that id, so the next sync overwrote the OTHER video's scenes. The folder (slug) is the truth: its `project.json` names
the database project, and a plan that disagrees is corrected (with a warning) before anything is synced.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional


def conflict(slug: str, manifest: dict, plan: dict, conn) -> Optional[dict]:
    """None when the plan's `project_id` is consistent with the folder, else
    `{plan_pid, folder_pid, other_slug, message}` (`folder_pid` 0 = this folder has no database project yet)."""
    try:
        plan_pid = int(plan.get("project_id") or 0)
        folder_pid = int((manifest or {}).get("db_project_id") or 0)
    except (TypeError, ValueError):
        return None
    if plan_pid <= 0 or plan_pid == folder_pid:
        return None
    row = conn.execute("SELECT id, slug, title FROM projects WHERE id = ?", (plan_pid,)).fetchone()
    other = (row["slug"] or "").strip() if row else ""
    if folder_pid <= 0:
        if row is None or not other or other == slug:
            return None  # an id of a project that is gone, or one that is this very video: harmless
        message = f"plan.json mang project_id #{plan_pid} của video `{other}` (được chép sang `{slug}`); sẽ đồng bộ vào một dự án riêng thay vì ghi đè `{other}`."
    else:
        owner = f" (video `{other}`)" if other else ""
        message = f"plan.json mang project_id #{plan_pid}{owner} nhưng thư mục `{slug}` là dự án #{folder_pid}; đã đặt lại theo thư mục."
    return {"plan_pid": plan_pid, "folder_pid": folder_pid, "other_slug": other, "message": message}


def fix_plan_file(slug: str, plan_path: Path, manifest: dict, conn) -> List[str]:
    """Rewrite `project_id` of `plan_path` to match the folder when it conflicts; returns the warnings to show."""
    try:
        plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = conflict(slug, manifest, plan, conn)
    if not found:
        return []
    plan["project_id"] = found["folder_pid"]
    Path(plan_path).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return [found["message"]]
