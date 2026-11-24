"""`flow-doctor`, `flow-login`, `flow-rotate`: Google Flow session checks."""
from __future__ import annotations

import argparse
import os
import time
from typing import Optional

from vforge.cli import common as C


def _rotate_via_server_or_local(account_id: Optional[int] = None) -> dict:
    """Rotate/check one account's cookies from the CLI. The per-account cross-process lock makes this safe next
    to the Web Studio keep-alive daemon and next to renders; if that account's profile is busy (rotating or
    rendering) wait up to ~2 minutes for it, then report `busy` instead of fighting for the browser."""
    res: dict = {}
    for _ in range(6):
        res = C.refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=account_id)
        if not res.get("skipped"):
            return res
        time.sleep(20)
    res["busy"] = True
    return res


def _doctor_one(account_id: Optional[int]) -> dict:
    res = _rotate_via_server_or_local(account_id)
    acc = C.get_active_flow_account_for_user(1, account_id)
    cookie_count = int(res.get("cookie_count") or 0) or (acc["cookie_count"] if acc else 0)
    return {
        "account_id": acc["id"] if acc else account_id,
        "account_label": acc["label"] if acc else "",
        "google_flow_cookie_alive": bool(res.get("alive")),
        "google_flow_cookie_count": cookie_count,
        "google_flow_psidts_rotated": bool(res.get("psidts_rotated")),
        "google_flow_landed_url": res.get("landed_url", ""),
        "google_flow_title": res.get("title", ""),
        "busy": bool(res.get("busy")),
        "error": res.get("error", ""),
        "chrome_profile_dir": res.get("chrome_profile_dir") or str(C.profile_dir_for(acc)),
    }


def cmd_flow_doctor(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()

    el_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    elevenlabs = {
        "elevenlabs_api_key_configured": bool(el_key),
        "elevenlabs_model": os.environ.get("ELEVENLABS_MODEL_ID", "eleven_v3"),
        "elevenlabs_voice_id": os.environ.get("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB"),
    }
    login_hint = (
        "Nếu `google_flow_cookie_alive=false`, hãy chạy `python vf.py flow-login [--account N]` để đăng nhập 1 lần trong cửa sổ "
        "Chrome cố định của tài khoản đó, hoặc dán JSON Cookie mới từ Cookie-Editor vào `flow_cookies.txt` (chỉ tài khoản mặc định) "
        "rồi chạy lại `python vf.py flow-doctor`."
    )

    if getattr(args, "all", False):
        ids = C.list_flow_account_ids() or [None]
        accounts = [_doctor_one(i) for i in ids]
        alive_n = sum(1 for a in accounts if a["google_flow_cookie_alive"])
        ok = alive_n > 0 and bool(el_key)
        C.emit_output(
            {
                "ok": ok,
                "command": "flow-doctor",
                "summary": f"{alive_n}/{len(accounts)} tài khoản Google Flow đang sống.",
                "accounts": accounts,
                **elevenlabs,
                "remediation": "Sẵn sàng chạy hàng loạt." if ok else login_hint,
            },
            as_json=args.json,
        )
        return 0 if ok else 2

    one = _doctor_one(getattr(args, "account", None))
    ok = one["google_flow_cookie_alive"] and bool(el_key)
    C.emit_output(
        {
            "ok": ok,
            "command": "flow-doctor",
            "summary": "Khám sức khỏe Hồ Sơ Chrome Cố Định (Persistent Profile), Cookie Xoay Vòng Tự Động & ElevenLabs v3 API",
            **one,
            **elevenlabs,
            "remediation": (
                "Sẵn sàng tạo Ảnh, Video & Voice! Cookie đã được xoay vòng & lưu vào Hồ sơ cố định."
                if ok
                else ("Tài khoản đang render/bận, hãy thử lại sau." if one["busy"] else login_hint)
            ),
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_flow_login(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    wait_sec = int(getattr(args, "timeout", 240) or 240)
    account_id = getattr(args, "account", None)
    login_acc = C.get_active_flow_account_for_user(1, account_id)
    profile_dir = C.profile_dir_for(login_acc)
    if not args.json:
        print(f"🌐 Đang mở cửa sổ Chrome Hồ Sơ Cố Định tại `{profile_dir}`...")
        print(f"👉 Bạn hãy đăng nhập Google Flow (hoặc nếu đã dán Cookie mới trong `flow_cookies.txt`, hệ thống sẽ tự nạp vào hồ sơ này). Thời gian chờ tối đa: {wait_sec}s...")
    res = C.refresh_flow_cookie_session_once(user_id=1, interactive_login=True, wait_login_sec=wait_sec, account_id=account_id)
    ok = bool(res.get("alive"))
    C.emit_output(
        {
            "ok": ok,
            "command": "flow-login",
            "summary": (
                f"Đã lưu phiên đăng nhập cố định vào `{profile_dir}` và trích xuất {res.get('cookie_count', 0)} cookie xoay vòng!"
                if ok
                else "Chưa phát hiện phiên đăng nhập hợp lệ trên flow.google.com."
            ),
            "result": res,
        },
        as_json=args.json,
    )
    return 0 if ok else 2


def cmd_flow_rotate(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    interval = int(getattr(args, "daemon_interval", 0) or 0)
    if interval > 0:
        if not args.json:
            print(f"🔄 Bắt đầu chạy tiến trình xoay vòng Cookie tự động mỗi {interval} giây (Ctrl+C để dừng)...")
        try:
            while True:
                only = getattr(args, "account", None)
                for acc_id in ([only] if only else (C.list_flow_account_ids() or [None])):
                    res = C.refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=acc_id)
                    print(
                        f"[{res.get('checked_at', '')}] account={acc_id or 'default'} alive={res.get('alive')} | "
                        f"cookies={res.get('cookie_count', 0)} | PSIDTS={res.get('psidts_rotated', False)}"
                    )
                time.sleep(max(60, interval))
        except KeyboardInterrupt:
            return 0

    res = _rotate_via_server_or_local(getattr(args, "account", None))
    ok = bool(res.get("alive"))
    C.emit_output(
        {
            "ok": ok,
            "command": "flow-rotate",
            "summary": (
                f"Đã xoay vòng và làm mới {res.get('cookie_count', 0)} Cookie Google Flow lúc {res.get('checked_at', '')}!"
                if ok
                else "Không thể xoay vòng vì phiên hiện tại chưa đăng nhập hoặc đã hết hạn."
            ),
            "result": res,
        },
        as_json=args.json,
    )
    return 0 if ok else 2
