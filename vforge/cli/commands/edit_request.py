"""`edit-request`: the mailbox between the "Nhờ AI dựng" button of the Web Studio and an AI agent.

    vf edit-request list [--status open|pending|claimed|done|failed|cancelled]
    vf edit-request watch [--once] [--interval 3]      print one line per NEW pending request, until stopped
    vf edit-request show <id>                          the request and its brief (what to do, the scenes)
    vf edit-request claim <id> --agent "Claude"        take the job (shows "Agent đang dựng" on the Studio)
    vf edit-request done <id> --note "..."             finished: what was made and where
    vf edit-request fail <id> --note "..."             could not do it, and why

The brief of a request is a Markdown file in `<workspace>/edit_requests/`. `watch` is meant to be run by the agent's
session as a background monitor, so a click on the button wakes it up.
"""
from __future__ import annotations

import argparse
import time
from typing import List

from vforge.cli import common as C
from vforge.core import edit_requests as er

STATUS_TEXT = {"pending": "chờ Agent", "claimed": "Agent đang dựng", "done": "xong", "failed": "lỗi", "cancelled": "đã hủy"}


def _summary(r: dict) -> dict:
    return {
        "id": r["id"], "status": r["status"], "video": r.get("project_slug") or "", "video_id": r["project_id"], "title": r.get("project_title") or "",
        "agent": r.get("agent") or "", "requested_by": r.get("requested_by") or "", "note": r.get("note") or "",
        "result_note": r.get("result_note") or "", "brief": r.get("brief_relpath") or "",
    }


def _line(r: dict) -> str:
    who = f" · {r['requested_by']}" if r.get("requested_by") else ""
    return f"EDIT-REQUEST #{r['id']} · {r.get('project_slug') or 'video ' + str(r['project_id'])} · {r.get('project_title') or ''}{who} · brief: {r.get('brief_relpath') or '-'}"


def _need(conn, raw: str) -> int:
    if not str(raw).isdigit():
        raise C.InputError(f"Mã yêu cầu không hợp lệ: `{raw}` (cần số, xem `vf edit-request list`).")
    return int(raw)


def cmd_edit_request(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    action = args.er_cmd
    conn = C.get_db()
    try:
        if action == "list":
            rows = er.list_requests(conn, args.status or "")
            items = [_summary(r) for r in rows]
            recent = ", ".join("#{} {}".format(i["id"], STATUS_TEXT[i["status"]]) for i in items[-5:])
            C.emit_output({"ok": True, "command": "edit-request", "summary": f"{len(items)} yêu cầu dựng." + (f" ({recent})" if items else ""), "requests": items}, as_json=args.json)
            return 0

        if action == "watch":
            seen: set = set()
            deadline = time.time() + float(args.timeout) if args.timeout else None
            while True:
                new = [r for r in er.list_requests(conn, "pending") if r["id"] not in seen]
                for r in new:
                    seen.add(r["id"])
                    print(_line(r), flush=True)
                if new and args.once:
                    return 0
                if deadline is not None and time.time() >= deadline:
                    print("Hết thời gian chờ: chưa có yêu cầu dựng mới.", flush=True)
                    return 0
                time.sleep(max(1.0, float(args.interval)))
                conn.close()
                conn = C.get_db()  # see the rows the Studio process wrote meanwhile

        req_id = _need(conn, args.id)
        if action == "show":
            req = er.get(conn, req_id)
            if not req:
                raise C.InputError(f"Không có yêu cầu #{req_id}.")
            brief = ""
            if req.get("brief_relpath") and (C.PROJECT_ROOT / req["brief_relpath"]).is_file():
                brief = (C.PROJECT_ROOT / req["brief_relpath"]).read_text(encoding="utf-8")
            else:
                brief = er.brief_markdown(conn, req_id)
            C.emit_output({"ok": True, "command": "edit-request", "summary": f"Yêu cầu #{req_id} ({STATUS_TEXT[req['status']]}): {req.get('project_title')}", "request": _summary(req), "brief_markdown": brief}, as_json=args.json)
            if not args.json:
                print("\n" + brief)
            return 0

        try:
            if action == "claim":
                req = er.claim(conn, req_id, args.agent or "")
                msg = f"Đã nhận yêu cầu #{req_id}. Đọc brief `{req.get('brief_relpath')}` rồi làm theo."
            elif action == "done":
                req = er.finish(conn, req_id, True, args.note or "")
                msg = f"Đã đánh dấu xong yêu cầu #{req_id}."
            elif action == "fail":
                req = er.finish(conn, req_id, False, args.note or "")
                msg = f"Đã báo lỗi yêu cầu #{req_id}."
            else:
                raise C.InputError(f"Lệnh không hợp lệ: {action}")
        except er.EditRequestError as exc:
            raise C.InputError(str(exc))
        C.emit_output({"ok": True, "command": "edit-request", "summary": msg, "request": _summary(req)}, as_json=args.json)
        return 0
    finally:
        try:
            conn.close()
        except Exception:
            pass
