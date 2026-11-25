"""`campaign`: group the final videos (`projects/<slug>/`) of one product / ad push into a campaign.

A campaign lives in the Studio DB (and shows up as the first level of the Web Studio). Each `projects/<slug>/` folder is
ONE final video; `project.json` -> `"campaign": "<campaign slug>"` says which campaign it belongs to, and the link is
written to the DB the next time `plan-validate` syncs the plan (or right away by `campaign add` for synced videos).
"""
from __future__ import annotations

import argparse
import json
import time

from vforge.cli import common as C
from vforge.core import campaigns as campaign_helpers
from vforge.flow import accounts as flow_accounts
from vforge.flow import campaign_project
from vforge.studio import campaigns as campaign_store


def local_slugs_by_db_id() -> dict:
    """{db_project_id: slug} for every `projects/<slug>/project.json` of the workspace."""
    out: dict = {}
    if not C.PROJECTS_DIR.is_dir():
        return out
    for pdir in sorted(C.PROJECTS_DIR.iterdir()):
        mp = pdir / "project.json"
        if not mp.is_file():
            continue
        try:
            pid = int(C.read_json(mp).get("db_project_id") or 0)
        except Exception:
            continue
        if pid > 0:
            out[pid] = pdir.name
    return out


def campaign_video_slugs(conn, campaign_id: int, include_done: bool = True) -> tuple:
    """(slugs of the campaign's videos that have a local project folder, ids of videos without one)."""
    data = campaign_store.get_campaign(conn, campaign_id) or {"videos": []}
    local = local_slugs_by_db_id()
    slugs, web_only = [], []
    for v in data["videos"]:
        if v["id"] not in local:
            web_only.append(v["id"])
        elif include_done or v["status"] != "done":
            slugs.append(local[v["id"]])
    return slugs, web_only


def _require_campaign(conn, ref: str) -> dict:
    row = campaign_helpers.resolve(conn, ref)
    if not row:
        raise C.InputError(f"Không tìm thấy chiến dịch `{ref}`. Xem `vf campaign list`, hoặc tạo bằng `vf campaign new <slug> --title \"...\"`.")
    return row


def _stage_text(stage: dict) -> str:
    if stage["state"] == "skipped":
        return "—"
    if stage["key"] in ("research", "script", "images", "videos"):
        return f"{stage['done']}/{stage['total']}"
    return "xong" if stage["state"] == "done" else "chờ"


def _cmd_new(args: argparse.Namespace) -> int:
    slug = campaign_helpers.slugify(args.slug)
    if not slug:
        raise C.InputError(f"Tên chiến dịch không hợp lệ: `{args.slug}` (chỉ dùng chữ, số, '-' và '_').")
    conn = C.get_db()
    try:
        if conn.execute("SELECT 1 FROM campaigns WHERE slug = ?", (slug,)).fetchone():
            raise C.InputError(f"Chiến dịch `{slug}` đã tồn tại. Dùng `vf campaign show {slug}` hoặc chọn tên khác.")
        owner = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
        cid = campaign_helpers.create(conn, int(owner["id"]) if owner else 1, args.title or args.slug, args.product or "", args.notes or "", slug=slug)
        conn.commit()
    finally:
        conn.close()
    C.emit_output(
        {
            "ok": True,
            "command": "campaign",
            "summary": f"Đã tạo chiến dịch `{slug}` (id {cid}).",
            "campaign_id": cid,
            "slug": slug,
            "next_step": f"vf new <video-slug> --campaign {slug}   (mỗi video final là một thư mục projects/<slug>/)",
        },
        as_json=args.json,
    )
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    conn = C.get_db()
    try:
        rows = campaign_store.list_campaigns(conn, "all")
    finally:
        conn.close()
    items = [
        {
            "id": c["id"], "slug": c["slug"], "title": c["title"], "product": c["topic_or_product"],
            "videos": c["video_count"], "videos_done": c["videos_done"], "progress_pct": c["progress_pct"],
        }
        for c in rows
    ]
    C.emit_output({"ok": True, "command": "campaign", "summary": f"{len(items)} chiến dịch.", "campaigns": items}, as_json=args.json)
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    conn = C.get_db()
    try:
        row = _require_campaign(conn, args.ref)
        data = campaign_store.get_campaign(conn, row["id"])
    finally:
        conn.close()
    local = local_slugs_by_db_id()
    videos = [
        {
            "id": v["id"], "slug": local.get(v["id"]), "title": v["title"], "status": v["status"], "progress_pct": v["progress_pct"],
            "scenes": v["scene_total"], "stages": {s["key"]: _stage_text(s) for s in v["stages"]},
            "master": v["merged_video_url"] is not None,
        }
        for v in data["videos"]
    ]
    C.emit_output(
        {
            "ok": True,
            "command": "campaign",
            "summary": f"Chiến dịch `{data['slug']}` — {data['title']}: {data['video_count']} video, {data['videos_done']} hoàn tất, {data['progress_pct']}% chung.",
            "campaign": {"id": data["id"], "slug": data["slug"], "title": data["title"], "product": data["topic_or_product"], "notes": data["notes"]},
            "videos": videos,
        },
        as_json=args.json,
    )
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    conn = C.get_db()
    try:
        row = _require_campaign(conn, args.ref)
        slugs = [C.normalize_slug(s) for s in args.slugs]
        missing = [s for s in slugs if not (C.get_project_dir(s) / "project.json").is_file()]
        if missing:
            raise C.InputError(f"Không có dự án (video) nào tên: {missing}. Tạo bằng `vf new <slug> --campaign {row['slug']}`.")
        moved, pending = [], []
        for s in slugs:
            mp = C.get_project_dir(s) / "project.json"
            m = C.read_json(mp)
            m["campaign"] = row["slug"]
            m["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
            pid = int(m.get("db_project_id") or 0)
            if pid > 0:
                campaign_helpers.link_project(conn, pid, row["id"])
                moved.append(s)
            else:
                pending.append(s)  # not synced yet: linked by the next `plan-validate`
        conn.commit()
    finally:
        conn.close()
    C.emit_output(
        {
            "ok": True,
            "command": "campaign",
            "summary": f"Đã đưa {len(slugs)} video vào chiến dịch `{row['slug']}`." + (f" {len(pending)} video chưa đồng bộ DB sẽ được gắn khi chạy `plan-validate`." if pending else ""),
            "linked_now": moved,
            "linked_on_plan_validate": pending,
        },
        as_json=args.json,
    )
    return 0


def _cmd_flow_project(args: argparse.Namespace) -> int:
    conn = C.get_db()
    try:
        row = _require_campaign(conn, args.ref)
        account_id = int(args.account or 0) or flow_accounts.default_account_id() or 0
        if args.set_url and args.forget:
            raise C.InputError("Chọn một trong hai: --set <url> hoặc --forget.")
        if args.set_url:
            try:
                saved = campaign_project.save(conn, row["id"], account_id, args.set_url, campaign_project.project_title(row))
            except ValueError as exc:
                raise C.InputError(str(exc))
            summary = f"Đã gắn chiến dịch `{row['slug']}` với dự án Flow {saved['project_url']} (tài khoản #{account_id})."
        elif args.forget:
            n = campaign_project.forget(conn, row["id"], account_id)
            summary = f"Đã bỏ liên kết dự án Flow của chiến dịch `{row['slug']}` (tài khoản #{account_id})." if n else f"Chiến dịch `{row['slug']}` chưa có dự án Flow nào trên tài khoản #{account_id}."
        else:
            summary = ""
        items = campaign_project.list_for_campaign(conn, row["id"])
    finally:
        conn.close()
    if not summary:
        summary = (
            f"Chiến dịch `{row['slug']}` có {len(items)} dự án Flow riêng." if items
            else f"Chiến dịch `{row['slug']}` chưa có dự án Flow riêng: sẽ tự tạo khi chạy `vf gen` lần đầu (mỗi chiến dịch một dự án Flow, không dùng chung)."
        )
    C.emit_output(
        {
            "ok": True,
            "command": "campaign",
            "summary": summary,
            "campaign": row["slug"],
            "flow_projects": [{"account_id": i["account_id"], "account": i.get("account_label") or "", "url": i["project_url"], "title": i["project_title"]} for i in items],
        },
        as_json=args.json,
    )
    return 0


def cmd_campaign(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    return {"new": _cmd_new, "list": _cmd_list, "show": _cmd_show, "add": _cmd_add, "flow-project": _cmd_flow_project}[args.cp_cmd](args)
