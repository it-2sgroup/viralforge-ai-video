"""`batch`: render many projects across several Flow accounts."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

from vforge.cli import common as C


def _last_json(text: str) -> dict:
    """The last top-level JSON object printed by a `vf.py ... --json` subprocess (progress lines precede it)."""
    idx = text.rfind("\n{\n")
    for cand in ([text[idx + 1:]] if idx >= 0 else []) + [text]:
        try:
            data = json.loads(cand)
            return data if isinstance(data, dict) else {}
        except Exception:
            continue
    return {}


def cmd_batch(args: argparse.Namespace) -> int:
    blocked = C.toolkit_guard(args, "batch")
    if blocked is not None:
        return blocked
    C.load_dotenv_file()
    C.init_db()
    slugs = [s.strip().lower() for s in args.slugs if s.strip()]
    skipped_web_only: list = []
    if getattr(args, "campaign", ""):
        from vforge.cli.commands.campaign import _require_campaign, campaign_video_slugs

        conn = C.get_db()
        try:
            row = _require_campaign(conn, args.campaign)
            camp_slugs, skipped_web_only = campaign_video_slugs(conn, row["id"], include_done=bool(args.include_done))
        finally:
            conn.close()
        slugs += [s for s in camp_slugs if s not in slugs]
    if not slugs:
        raise C.InputError("Không có video nào để chạy: nêu tên dự án, hoặc dùng `--campaign <chiến dịch>` (video đã xong bị bỏ qua, thêm `--include-done` để chạy lại).")
    missing_plans = [s for s in slugs if not (C.get_project_dir(s) / "02_plan" / "plan.json").exists()]
    if missing_plans:
        C.emit_output({"ok": False, "command": "batch", "summary": f"Thiếu `02_plan/plan.json` cho: {missing_plans}"}, as_json=args.json)
        return 1

    wanted = [int(x) for x in args.accounts.split(",") if x.strip().isdigit()]
    usable = C.list_flow_account_ids()
    accounts = [a for a in wanted if a in usable] if wanted else usable
    if not accounts:
        C.emit_output(
            {"ok": False, "command": "batch", "summary": "Không có tài khoản Google Flow khả dụng (cần cookie). Chạy `vf.py flow-accounts list` / `flow-login --account N`."},
            as_json=args.json,
        )
        return 1

    if args.dry_run:
        plan = {str(a): slugs[i::len(accounts)] for i, a in enumerate(accounts)}
        C.emit_output({"ok": True, "command": "batch", "summary": f"{len(slugs)} dự án trên {len(accounts)} tài khoản (dry-run).", "initial_assignment": plan, "skipped_web_only_video_ids": skipped_web_only}, as_json=args.json)
        return 0

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if C.vf_paths.get_resolution().mode == "workspace":
        env[C.vf_paths.ENV_WORKSPACE] = str(C.PROJECT_ROOT)  # children must use the same workspace

    def runner(slug: str, acc_id: int) -> dict:
        t0 = time.time()
        print(f"▶️  [batch] `{slug}` bắt đầu trên tài khoản #{acc_id}", flush=True)
        gen = subprocess.run(
            [sys.executable, str(C.TOOLKIT_ROOT / "vf.py"), "gen", slug, "--step", args.step, "--account", str(acc_id),
             "--batch-size", str(args.batch_size), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(C.PROJECT_ROOT), env=env,
        )
        info = _last_json(gen.stdout)
        res: dict = {"ok": gen.returncode == 0, "summary": info.get("summary", ""), "missing_scenes": info.get("missing_scenes", [])}
        if res["ok"] and args.step == "videos" and not args.no_edit:
            ed = subprocess.run(
                [sys.executable, str(C.TOOLKIT_ROOT / "vf.py"), "edit", slug, "--speed", str(args.speed), "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(C.PROJECT_ROOT), env=env,
            )
            res["ok"] = ed.returncode == 0
            res["master"] = str(C.get_project_dir(slug) / "04_edit" / "merged_master.mp4") if res["ok"] else ""
        res["seconds"] = int(time.time() - t0)
        print(f"{'✅' if res['ok'] else '❌'} [batch] `{slug}` trên tài khoản #{acc_id}: {res['seconds']}s {res.get('summary', '')}", flush=True)
        return res

    t_all = time.time()
    results = C.run_batch(slugs, accounts, runner)
    done = [s for s, r in results.items() if r.get("ok")]
    failed = [s for s, r in results.items() if not r.get("ok")]
    C.emit_output(
        {
            "ok": not failed,
            "command": "batch",
            "summary": f"Xong {len(done)}/{len(slugs)} dự án trên {len(accounts)} tài khoản trong {int(time.time() - t_all)}s." + (f" Lỗi: {failed}" if failed else ""),
            "results": results,
            "skipped_web_only_video_ids": skipped_web_only,
        },
        as_json=args.json,
    )
    return 0 if not failed else 2
