"""`preflight`: everything that can go wrong BEFORE credits are spent, reported once, from the start.

`flow-doctor` only said an ElevenLabs key was "configured" (a key that is rejected still counts) and checked a single
account. Here the services are actually called: the ElevenLabs key and voice (and its gender and quota), the Flow
cookie session, the accounts that are disabled, ffmpeg, short-video-kit, the plan (same checks as `plan-validate`).
Secrets are never printed; only "ok / rejected / missing".
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple

from vforge.cli import common as C
from vforge.config import defaults
from vforge.core import autonomy, paths as vf_paths

ELEVEN_API = "https://api.elevenlabs.io/v1"
OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skipped"


def _http_get(url: str, headers: Dict[str, str]) -> Tuple[Optional[int], Any, str]:
    """(status, parsed JSON or None, error text). Never raises; this is the one place tests replace."""
    try:
        import requests

        resp = requests.get(url, headers=headers, timeout=15)
        try:
            body = resp.json()
        except ValueError:
            body = None
        return resp.status_code, body, ""
    except Exception as exc:  # no network, DNS, TLS...
        return None, None, type(exc).__name__


def _check(name: str, status: str, detail: str, fix: str = "") -> dict:
    row = {"name": name, "status": status, "detail": detail}
    if fix:
        row["fix"] = fix
    return row


def check_elevenlabs(required_gender: str, chars_needed: int, offline: bool) -> List[dict]:
    key = (os.environ.get("ELEVENLABS_API_KEY") or "").strip()
    voice_id = defaults.get("voice_id")
    fallback = autonomy.get("fallback_voice_id")
    if not key:
        return [_check("elevenlabs_key", FAIL, "Thiếu ELEVENLABS_API_KEY trong .env của workspace.", "Người dùng tự điền khoá vào .env (agent không đọc, không in khoá).")]
    if offline:
        return [_check("elevenlabs_key", SKIP, "Có khoá nhưng chưa gọi thử (đang chạy --offline).")]
    headers = {"xi-api-key": key}
    out: List[dict] = []
    status, body, err = _http_get(f"{ELEVEN_API}/user", headers)
    if status == 200:
        sub = (body or {}).get("subscription") or {}
        used, limit = int(sub.get("character_count") or 0), int(sub.get("character_limit") or 0)
        remaining = max(0, limit - used) if limit else None
        detail = "Khoá được ElevenLabs chấp nhận" + (f"; còn khoảng {remaining} ký tự" if remaining is not None else "") + "."
        out.append(_check("elevenlabs_key", OK, detail))
        if remaining is not None and chars_needed and remaining < chars_needed:
            out.append(_check("elevenlabs_quota", FAIL, f"Lời thoại cần khoảng {chars_needed} ký tự nhưng gói chỉ còn {remaining}.", "Nạp thêm ký tự hoặc rút gọn lời thoại."))
    elif status in (401, 403):
        out.append(_check("elevenlabs_key", FAIL, f"ElevenLabs TỪ CHỐI khoá ({status}). `flow-doctor` vẫn báo 'configured' vì chỉ kiểm tra có khoá hay không.", "Người dùng tạo/dán lại khoá hợp lệ vào .env."))
        return out  # the voice check would fail for the same reason
    elif status is None:
        out.append(_check("elevenlabs_key", WARN, f"Không gọi được ElevenLabs ({err}); chưa xác minh được khoá.", "Kiểm tra mạng rồi chạy lại preflight."))
        return out
    else:
        out.append(_check("elevenlabs_key", WARN, f"ElevenLabs trả mã {status}; chưa xác minh được khoá."))

    vs, vbody, _ = _http_get(f"{ELEVEN_API}/voices/{voice_id}", headers)
    if vs == 200:
        labels = (vbody or {}).get("labels") or {}
        gender = str(labels.get("gender") or "").lower()
        name = (vbody or {}).get("name") or voice_id
        if required_gender and gender and gender != required_gender:
            out.append(_check("voice", FAIL, f"Giọng `{name}` là giọng {gender}, yêu cầu là {required_gender}.",
                              "Đổi ELEVENLABS_VOICE_ID trong .env (hoặc `voice_id` trong config.json) sang một giọng " + required_gender + "."))
        elif required_gender and not gender:
            out.append(_check("voice", WARN, f"Giọng `{name}` không ghi giới tính, không xác minh được yêu cầu {required_gender}."))
        else:
            out.append(_check("voice", OK, f"Giọng `{name}`" + (f" ({gender})" if gender else "") + " dùng được."))
    elif vs in (401, 403, 404, 400):
        hint = f"Có `fallback_voice_id` trong autonomy.json, gen sẽ tự dùng giọng đó." if fallback else "Đặt giọng khác (ELEVENLABS_VOICE_ID) hoặc người dùng khai `fallback_voice_id` trong autonomy.json."
        out.append(_check("voice", FAIL if not fallback else WARN, f"Giọng `{voice_id}` không dùng được ({vs}).", hint))
    elif vs is None:
        out.append(_check("voice", WARN, "Không gọi được ElevenLabs để kiểm tra giọng."))
    return out


def check_plan(slug: str) -> Tuple[List[dict], int]:
    """Same verdict as `plan-validate` (no database sync). Returns the checks and the characters of voiceover."""
    from vforge.cli.commands.validate import cmd_plan_validate

    pdir = C.get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"
    if not plan_path.exists():
        return [_check("plan", FAIL, f"Thiếu `projects/{slug}/02_plan/plan.json`.", f"Viết plan.json rồi `vf plan-validate {slug}`.")], 0
    chars = 0
    try:
        for sc in C.read_json(plan_path).get("scenes") or []:
            chars += len(re.sub(r"\[[^\]]+\]", "", str(sc.get("voiceover_vi") or "")).strip())
    except C.InputError:
        pass
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cmd_plan_validate(argparse.Namespace(slug=slug, sync_db=False, skip_depth_check=False, script_provided=False, reason="", json=True))
    try:
        report = json.loads(buf.getvalue())
    except ValueError:
        return [_check("plan", WARN, "Không đọc được kết quả plan-validate.")], chars
    errors, warns = report.get("errors") or [], report.get("warnings") or []
    if code != 0:
        return [_check("plan", FAIL, f"plan.json có {len(errors)} lỗi: " + " | ".join(errors[:3]), f"Sửa rồi `vf plan-validate {slug}`.")], chars
    return [_check("plan", OK, f"{report.get('total_scenes')} cảnh, {report.get('total_duration_sec')}s" + (f"; {len(warns)} cảnh báo (xem plan-validate)." if warns else "."))], chars


def check_flow(account: Optional[int], skip_session: bool) -> List[dict]:
    conn = C.get_db()
    try:
        rows = [dict(r) for r in conn.execute("SELECT id, label, status, cookie_count FROM flow_accounts ORDER BY id").fetchall()]
    finally:
        conn.close()
    if not rows:
        return [_check("flow_accounts", FAIL, "Chưa có tài khoản Google Flow nào.", "`vf flow-accounts add` rồi `vf flow-login --account N`.")]
    out: List[dict] = []
    usable = [r for r in rows if r["status"] != "disabled" and int(r["cookie_count"] or 0) > 0]
    for r in rows:
        if r["status"] == "disabled":
            out.append(_check(f"flow_account_{r['id']}", WARN, f"Tài khoản #{r['id']} ({r['label']}) đang bị tắt; sẽ không được dùng.", f"`vf flow-accounts enable {r['id']}` nếu muốn dùng."))
    if account is not None:
        chosen = next((r for r in rows if r["id"] == account), None)
        if chosen is None or chosen["status"] == "disabled":
            return out + [_check("flow_accounts", FAIL, f"Tài khoản Flow #{account} không tồn tại hoặc đã bị tắt.", "Xem `vf flow-accounts list`.")]
        usable = [chosen]
    if not usable:
        return out + [_check("flow_accounts", FAIL, "Không có tài khoản Flow nào đang bật và có cookie.", "`vf flow-login --account N` hoặc dán cookie mới.")]
    out.append(_check("flow_accounts", OK, f"{len(usable)} tài khoản dùng được: " + ", ".join(f"#{r['id']}" for r in usable) + "."))
    if skip_session:
        return out + [_check("flow_session", SKIP, "Chưa gọi thử phiên Flow (--skip-flow-session).")]
    target = usable[0]
    try:
        res = C.refresh_flow_cookie_session_once(user_id=1, interactive_login=False, account_id=target["id"])
    except Exception as exc:
        return out + [_check("flow_session", WARN, f"Không kiểm tra được phiên Flow của tài khoản #{target['id']}: {exc}")]
    if res.get("skipped"):
        out.append(_check("flow_session", WARN, f"Tài khoản #{target['id']} đang bận (render hoặc xoay cookie); chưa kiểm tra được."))
    elif res.get("alive"):
        out.append(_check("flow_session", OK, f"Phiên Google Flow của tài khoản #{target['id']} còn sống."))
    else:
        out.append(_check("flow_session", FAIL, f"Phiên Google Flow của tài khoản #{target['id']} đã hết hạn.", f"`vf flow-login --account {target['id']}` hoặc dán cookie mới."))
    return out


def cmd_preflight(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug) if args.slug else ""
    gender = (args.voice_gender or defaults.get("voice_gender") or "").strip().lower()
    if gender not in ("", "male", "female"):
        raise C.InputError("`--voice-gender` chỉ nhận male hoặc female.")
    checks: List[dict] = []

    for tool in ("ffmpeg", "ffprobe"):
        checks.append(_check(tool, OK, "có trong PATH.") if shutil.which(tool) else _check(tool, FAIL, "không tìm thấy trong PATH.", "Người dùng cài ffmpeg (agent phải hỏi trước khi cài)."))
    kit = vf_paths.kit_root()
    p2p = kit / "skill" / "short-video-editing" / "scripts" / "plan_to_project.py"
    if p2p.is_file():
        checks.append(_check("short_video_kit", OK, f"có tại {kit}."))
    else:
        checks.append(_check("short_video_kit", FAIL if args.need_kit else WARN, f"không thấy short-video-kit tại {kit}: `vf edit` vẫn ghép master nhưng không biên dịch được project.json.",
                             "Hỏi người dùng rồi clone short-video-kit vào <workspace>/tools/short-video-kit (hoặc đặt SVK_ROOT)."))

    chars = 0
    if slug:
        plan_checks, chars = check_plan(slug)
        checks += plan_checks
    if not args.skip_voice:
        checks += check_elevenlabs(gender, chars, args.offline)
    if not args.skip_flow:
        checks += check_flow(args.account, args.offline or args.skip_flow_session)

    ap = autonomy.load()
    checks.append(_check("autonomy", OK if autonomy.exists() else SKIP,
                         "autonomy.json: " + ", ".join(f"{k}={v}" for k, v in ap.items() if k != "notes") if autonomy.exists() else "Không có autonomy.json: agent phải hỏi trước khi tải file hay bỏ cổng nghiên cứu."))

    failing = [c for c in checks if c["status"] == FAIL]
    warned = [c for c in checks if c["status"] == WARN]
    C.emit_output(
        {
            "ok": not failing,
            "command": "preflight",
            "summary": (f"Sẵn sàng chạy" + (f" (còn {len(warned)} cảnh báo)." if warned else ".")) if not failing
            else f"Chưa sẵn sàng: {len(failing)} vấn đề cần xử lý trước khi tốn credit: " + "; ".join(c["name"] for c in failing),
            "checks": checks,
            "blocking": [c["name"] for c in failing],
            "next_actions": [c["fix"] for c in failing + warned if c.get("fix")],
        },
        as_json=args.json,
    )
    return 0 if not failing else C.EXIT_INPUT
