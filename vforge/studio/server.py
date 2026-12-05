"""FastAPI Multi-User Server for Google Flow AI Video Production Platform."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from vforge.config import defaults
from vforge.core.database import (
    MEDIA_STORAGE_DIR,
    PROJECT_ROOT,
    create_session,
    get_db,
    get_user_by_token,
    hash_password,
    init_db,
    verify_password,
)
from vforge.flow.worker import (
    assemble_project_video,
    get_active_flow_account_for_user,
    get_cookie_rotation_state,
    get_user_tracker,
    refresh_flow_cookie_session_once,
    tracker_key,
    run_elevenlabs_voice_worker,
    run_project_scenes_worker,
    run_quick_playground_worker,
    start_cookie_keepalive_daemon,
)
from vforge.flow.cleanup import run_cleanup_flow_cloud_worker
from vforge.core import campaigns as campaign_helpers
from vforge.core import research as research_core
from vforge.studio import campaigns as campaign_store
from vforge.studio import research_content
from vforge.studio.genre_templates import VIDEO_GENRES, build_default_style_bible, build_dynamic_scenes
from vforge.flow.common import parse_cookies_any_format
from vforge.flow import image_models, video_models
from vforge.media import upscale as media_upscale
from vforge.studio import editor_bridge
from vforge.core import edit_requests
from vforge.core import livesync
from vforge.research.harvester import collect_videos_from_inputs
from vforge.research.deconstructor import deconstruct_single_video


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    start_cookie_keepalive_daemon(interval_sec=900)
    yield


app = FastAPI(title="Google Flow ULTRA Multi-User AI Video Studio", version="2.2.1", lifespan=lifespan)
# The external editor (OpenCut on this machine, another port) reads the clip manifest and the media with a Bearer token.
# Only its own origin is allowed, GET only, no cookies.
app.add_middleware(CORSMiddleware, allow_origins=editor_bridge.origins(), allow_methods=["GET"], allow_headers=["Authorization"], allow_credentials=False)
STATIC_DIR = Path(__file__).resolve().parent / "static"
TEMPLATE_PATH = STATIC_DIR / "index.html"


class NoCacheStaticFiles(StaticFiles):
    """Static UI files are revalidated on every load (ETag still allows cheap 304s),
    so a UI update never mixes new HTML with stale cached CSS/JS."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", NoCacheStaticFiles(directory=str(STATIC_DIR)), name="static")

SESSION_COOKIE = "vf_session"  # only sent to /media (the <img>/<video> tags cannot send an Authorization header)
UPLOAD_MAX_BYTES = 25 * 1024 * 1024
UPLOAD_ALLOWED_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")
LOGIN_MAX_FAILURES, LOGIN_WINDOW_SEC = 5, 300
_LOGIN_FAILURES: Dict[str, List[float]] = {}
_LOGIN_LOCK = threading.Lock()


def get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    token = ""
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để tiếp tục.")
    return user


def _token_from_request(request) -> str:
    """Bearer token of the API calls, or the session cookie that `/media` relies on."""
    if request is None:
        return ""
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return (request.cookies.get(SESSION_COOKIE) or "").strip()


def _set_session_cookie(response, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=30 * 24 * 3600, httponly=True, samesite="strict", path="/media")


def _login_key(request, username: str) -> str:
    host = request.client.host if request is not None and request.client else "local"
    return f"{host}|{username.strip().lower()}"


def _login_throttled(key: str) -> bool:
    now = time.time()
    with _LOGIN_LOCK:
        recent = [t for t in _LOGIN_FAILURES.get(key, []) if now - t < LOGIN_WINDOW_SEC]
        _LOGIN_FAILURES[key] = recent
        return len(recent) >= LOGIN_MAX_FAILURES


def _can_modify(user: dict, owner_user_id) -> bool:
    return user.get("role") == "admin" or int(owner_user_id or 0) == int(user.get("id") or -1)


def _require_project_write(project_id: int, user: dict) -> None:
    conn = get_db()
    try:
        row = conn.execute("SELECT user_id FROM projects WHERE id = ?", (project_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
    if not _can_modify(user, row["user_id"]):
        raise HTTPException(status_code=403, detail="Chỉ chủ dự án hoặc Admin mới được thay đổi dự án này.")


def _require_campaign_write(campaign_id: int, user: dict) -> None:
    conn = get_db()
    try:
        row = conn.execute("SELECT user_id FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy chiến dịch.")
    if not _can_modify(user, row["user_id"]):
        raise HTTPException(status_code=403, detail="Chỉ chủ chiến dịch hoặc Admin mới được thay đổi chiến dịch này.")


def _require_scene_write(scene_id: int, user: dict) -> None:
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT p.user_id FROM scenes s JOIN projects p ON p.id = s.project_id WHERE s.id = ?", (scene_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
    if not _can_modify(user, row["user_id"]):
        raise HTTPException(status_code=403, detail="Chỉ chủ dự án hoặc Admin mới được thay đổi cảnh này.")


# --- Pydantic Schemas ---
class LoginReq(BaseModel):
    username: str
    password: str


class RegisterReq(BaseModel):
    username: str
    display_name: str
    password: str
    role: str = "member"


class FlowAccountReq(BaseModel):
    id: Optional[int] = None
    label: str
    project_url: str
    cookies_raw: str
    is_shared: bool = True
    headless: bool = True


class CreateCampaignReq(BaseModel):
    title: str
    topic_or_product: str = ""
    notes: str = ""


class UpdateCampaignReq(BaseModel):
    title: Optional[str] = None
    topic_or_product: Optional[str] = None
    notes: Optional[str] = None


class DuplicateVideoReq(BaseModel):
    title: str = ""


class CreateProjectReq(BaseModel):
    campaign_id: Optional[int] = None  # the campaign this video belongs to; None = a new single-video campaign
    title: str
    video_genre: str = "viral-url-clone"
    aspect_ratio: str = "9:16"
    scene_count: int = 9
    target_duration: float = 0.0  # 0 = the configured default
    speed_multiplier: float = 0.0  # 0 = the configured default
    topic_or_product: str = ""
    custom_script: str = ""
    viral_url: str = ""


class UpdateProjectReq(BaseModel):
    campaign_id: Optional[int] = None  # move this video to another campaign
    title: Optional[str] = None
    aspect_ratio: Optional[str] = None
    speed_multiplier: Optional[float] = None
    topic_or_product: Optional[str] = None
    style_bible: Optional[dict] = None


class AddSceneReq(BaseModel):
    after_order: Optional[int] = None
    phase_label: str = "SCENE"
    duration_sec: float = 3.0
    framing: str = "MEDIUM / POV"
    camera_move: str = "push 1.00>1.10"
    description_vi: str = ""
    voiceover_vi: str = ""
    on_screen_text: str = ""
    image_prompt: str = ""
    video_prompt: str = ""


class UpdateSceneReq(BaseModel):
    phase_label: Optional[str] = None
    duration_sec: Optional[float] = None
    framing: Optional[str] = None
    camera_move: Optional[str] = None
    transition_type: Optional[str] = None
    description_vi: Optional[str] = None
    voiceover_vi: Optional[str] = None
    on_screen_text: Optional[str] = None
    image_prompt: Optional[str] = None
    video_prompt: Optional[str] = None
    end_image_prompt: Optional[str] = None
    ref_image_relpath: Optional[str] = None
    start_frame_relpath: Optional[str] = None
    end_frame_relpath: Optional[str] = None
    image_model: Optional[str] = None  # `auto` | `nano-banana-2.1` | `nano-banana-pro` | `nano-banana-lite`
    video_model: Optional[str] = None  # `auto` | `omni-flash` | `veo3-quality`
    video_input_mode: Optional[str] = None  # `auto` | `ingredients` | `frames`
    key_scene: Optional[bool] = None
    key_reason: Optional[str] = None


class MoveSceneReq(BaseModel):
    direction: str  # 'up' | 'down'


class GenerateProjectReq(BaseModel):
    scene_ids: List[int]
    gen_mode: str = "video"  # 'image' | 'video' | 'both'
    use_first_frame: bool = True
    force_regenerate: bool = False
    account_id: Optional[int] = None  # render with this Google Flow account (own Chrome profile); None = default


class QuickCreateReq(BaseModel):
    media_type: str = "video"  # 'image' | 'video'
    aspect_ratio: str = "9:16"
    prompt: str
    image_model: str = ""  # optional override when media_type == 'image'


# --- Frontend SPA Route ---
@app.get("/", response_class=HTMLResponse)
def serve_spa() -> HTMLResponse:
    return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))


# --- Media File Serving ---
_MEDIA_TOP_LEVEL = ("projects", "reference")  # plus work_* and studio_storage/<proj_*|quick_playground|viral_refs_*>
_MEDIA_STORAGE_SUBDIRS = ("proj_", "viral_refs_")


def _media_path_allowed(parts: tuple) -> bool:
    """Only project media may be served. Secrets (.env, cookies, DB, Chrome profiles) and any dot-folder are refused."""
    if not parts:
        return False
    for part in parts:
        low = part.lower()
        if part.startswith("."):
            return False
        if low.endswith((".db", ".db-wal", ".db-shm", ".db-journal")):
            return False
        if low.startswith(("flow_cookies", "chrome_flow_profile")):
            return False
    top = parts[0]
    if top in _MEDIA_TOP_LEVEL or top.startswith("work_"):
        return len(parts) > 1
    if top == "studio_storage" and len(parts) > 2:
        sub = parts[1]
        return sub == "quick_playground" or sub.startswith(_MEDIA_STORAGE_SUBDIRS)
    return False


def serve_media_file(file_path: str):
    root = PROJECT_ROOT.resolve()
    try:
        target = (root / file_path).resolve()
        rel = target.relative_to(root)  # real containment check (a prefix-sharing sibling folder is not "inside")
    except (ValueError, OSError):
        raise HTTPException(status_code=404, detail="Media file not found")
    if not target.is_file() or not _media_path_allowed(rel.parts):
        raise HTTPException(status_code=404, detail="Media file not found")
    return FileResponse(str(target), headers={"X-Content-Type-Options": "nosniff"})


@app.get("/media/{file_path:path}")
def serve_media(file_path: str, request: Request):
    # Media needs a logged-in session: the session cookie (set at login, only sent to /media) or a Bearer token.
    if not get_user_by_token(_token_from_request(request)):
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để xem media.")
    return serve_media_file(file_path)


# --- Auth & Multi-User Endpoints ---
@app.post("/api/auth/login")
def api_login(req: LoginReq, request: Request = None, response: Response = None):
    key = _login_key(request, req.username)
    if _login_throttled(key):
        raise HTTPException(status_code=429, detail="Đăng nhập sai quá nhiều lần. Hãy thử lại sau vài phút.")
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
    conn.close()
    if not row or not verify_password(req.password, row["password_hash"], row["salt"]):
        with _LOGIN_LOCK:
            _LOGIN_FAILURES.setdefault(key, []).append(time.time())
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu!")
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop(key, None)
    purge = get_db()
    purge.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
    purge.commit()
    purge.close()
    token = create_session(row["id"])
    if response is not None:
        _set_session_cookie(response, token)
    return {
        "ok": True,
        "token": token,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
        },
    }


def _create_user(username: str, display_name: str, password: str, role: str) -> dict:
    uname = username.strip().lower()
    if len(uname) < 3 or len(password) < 4:
        raise HTTPException(status_code=400, detail="Tên đăng nhập >= 3 ký tự và mật khẩu >= 4 ký tự.")
    role = role if role in ("admin", "member") else "member"
    conn = get_db()
    exists = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
    if exists:
        conn.close()
        raise HTTPException(status_code=400, detail="Tên đăng nhập này đã tồn tại!")
    ph, salt = hash_password(password)
    now = time.time()
    cur = conn.execute(
        "INSERT INTO users (username, display_name, role, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (uname, display_name.strip() or uname, role, ph, salt, now),
    )
    uid = cur.lastrowid
    conn.commit()
    conn.close()
    token = create_session(uid)
    return {
        "ok": True,
        "token": token,
        "user": {"id": uid, "username": uname, "display_name": display_name.strip() or uname, "role": role},
    }


@app.post("/api/auth/register")
def api_register(req: RegisterReq, response: Response = None):
    # Public self-registration can only ever create a regular member, whatever role the client asks for.
    result = _create_user(req.username, req.display_name, req.password, "member")
    if response is not None:
        _set_session_cookie(response, result["token"])
    return result


@app.get("/api/auth/me")
def api_me(request: Request = None, response: Response = None, user: dict = Depends(get_current_user)):
    token = _token_from_request(request)
    if token and response is not None:
        _set_session_cookie(response, token)  # keeps /media working for tokens issued before the cookie existed
    acc = get_active_flow_account_for_user(user["id"])
    return {
        "ok": True,
        "user": user,
        "flow_account": {
            "id": acc["id"],
            "label": acc["label"],
            "project_url": acc["project_url"],
            "cookie_count": acc["cookie_count"],
            "is_shared": bool(acc["is_shared"]),
            "headless": bool(acc["headless"]),
        } if acc else None,
    }


@app.post("/api/auth/logout")
def api_logout(request: Request = None, response: Response = None, user: dict = Depends(get_current_user)):
    token = _token_from_request(request)
    conn = get_db()
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()
    conn.close()
    if response is not None:
        response.delete_cookie(SESSION_COOKIE, path="/media")
    return {"ok": True}


class ChangePasswordReq(BaseModel):
    old_password: str
    new_password: str


@app.post("/api/auth/change-password")
def api_change_password(req: ChangePasswordReq, request: Request = None, user: dict = Depends(get_current_user)):
    conn = get_db()
    row = conn.execute("SELECT password_hash, salt FROM users WHERE id = ?", (user["id"],)).fetchone()
    if not row or not verify_password(req.old_password, row["password_hash"], row["salt"]):
        conn.close()
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng.")
    if len(req.new_password) < 8:
        conn.close()
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải có ít nhất 8 ký tự.")
    ph, salt = hash_password(req.new_password)
    current = _token_from_request(request)
    conn.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (ph, salt, user["id"]))
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user["id"], current))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.get("/api/users")
def api_list_users(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.execute(
        """SELECT u.id, u.username, u.display_name, u.role, u.created_at,
                  (SELECT COUNT(*) FROM projects p WHERE p.user_id = u.id) AS project_count
           FROM users u ORDER BY u.id ASC"""
    ).fetchall()
    conn.close()
    return {"ok": True, "users": [dict(r) for r in rows]}


@app.post("/api/users")
def api_create_user(req: RegisterReq, user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Chỉ Admin mới được tạo tài khoản mới.")
    created = _create_user(req.username, req.display_name, req.password, req.role)
    created.pop("token", None)  # the new user logs in themselves
    return created


@app.delete("/api/users/{target_uid}")
def api_delete_user(target_uid: int, user: dict = Depends(get_current_user)):
    if user["role"] != "admin" and user["id"] != target_uid:
        raise HTTPException(status_code=403, detail="Chỉ Admin mới có quyền xóa tài khoản khác.")
    if target_uid == 1:
        raise HTTPException(status_code=400, detail="Không thể xóa tài khoản Admin gốc.")
    conn = get_db()
    conn.execute("DELETE FROM users WHERE id = ?", (target_uid,))
    conn.commit()
    conn.close()
    return {"ok": True}


# --- Google Flow Accounts Pool Endpoints ---
@app.get("/api/flow-accounts")
def api_list_flow_accounts(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.execute(
        """SELECT f.id, f.owner_user_id, f.label, f.project_url, f.cookie_count,
                  f.is_shared, f.headless, f.status, f.updated_at, u.display_name AS owner_name
           FROM flow_accounts f JOIN users u ON f.owner_user_id = u.id
           WHERE f.owner_user_id = ? OR f.is_shared = 1
           ORDER BY f.id ASC""",
        (user["id"],),
    ).fetchall()
    conn.close()
    return {"ok": True, "accounts": [dict(r) for r in rows]}


@app.post("/api/flow-accounts")
def api_save_flow_account(req: FlowAccountReq, user: dict = Depends(get_current_user)):
    conn = get_db()
    now = time.time()
    raw_cookies = req.cookies_raw.strip()
    cur_ins = None

    if req.id:
        existing = conn.execute("SELECT * FROM flow_accounts WHERE id = ?", (req.id,)).fetchone()
        if not existing:
            conn.close()
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản Flow.")
        if not _can_modify(user, existing["owner_user_id"]):
            conn.close()
            raise HTTPException(status_code=403, detail="Chỉ chủ tài khoản hoặc Admin mới được cập nhật tài khoản Flow này.")
        if not raw_cookies:
            raw_cookies = existing["cookies_raw"]
        _, pw = parse_cookies_any_format(raw_cookies)
        conn.execute(
            """UPDATE flow_accounts
               SET label = ?, project_url = ?, cookies_raw = ?, cookie_count = ?,
                   is_shared = ?, headless = ?, status = ?, updated_at = ?
               WHERE id = ?""",
            (
                req.label.strip(),
                req.project_url.strip(),
                raw_cookies,
                len(pw),
                1 if req.is_shared else 0,
                1 if req.headless else 0,
                "active" if len(pw) > 0 else "empty",
                now,
                req.id,
            ),
        )
    else:
        _, pw = parse_cookies_any_format(raw_cookies)
        cur_ins = conn.execute(
            """INSERT INTO flow_accounts
               (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user["id"],
                req.label.strip() or f"Google Flow ULTRA ({user['display_name']})",
                req.project_url.strip() or "https://flow.google.com",
                raw_cookies,
                len(pw),
                1 if req.is_shared else 0,
                1 if req.headless else 0,
                "active" if len(pw) > 0 else "empty",
                now,
            ),
        )
    saved_id = req.id or (cur_ins.lastrowid if cur_ins is not None else None)
    default_id = conn.execute("SELECT MIN(id) FROM flow_accounts").fetchone()[0]
    # `flow_cookies.txt` is the single-account paste file: only the default account may mirror into it,
    # otherwise saving account #2 would overwrite account #1's cookies on the next sync.
    if raw_cookies and saved_id == default_id:
        (PROJECT_ROOT / "flow_cookies.txt").write_text(raw_cookies + "\n", encoding="utf-8")
    conn.commit()
    conn.close()
    return {"ok": True, "id": saved_id}


@app.post("/api/flow-accounts/cleanup-cloud")
def api_cleanup_flow_cloud(user: dict = Depends(get_current_user)):
    tracker = get_user_tracker(user["id"])
    if tracker.status == "running":
        raise HTTPException(status_code=409, detail="Đang có tiến trình Google Flow đang chạy. Vui lòng đợi!")
    t = threading.Thread(target=run_cleanup_flow_cloud_worker, args=(user["id"],), daemon=True)
    t.start()
    return {"ok": True, "started": True}


@app.get("/api/flow-accounts/rotation-status")
def api_cookie_rotation_status(user: dict = Depends(get_current_user)):
    return {"ok": True, "rotation": get_cookie_rotation_state()}


@app.post("/api/flow-accounts/rotate-now")
def api_rotate_cookie_now(account_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    res = refresh_flow_cookie_session_once(user_id=user["id"], interactive_login=False, account_id=account_id)
    return {"ok": res.get("ok", False), "result": res, "rotation": get_cookie_rotation_state()}


@app.post("/api/flow-accounts/interactive-login")
def api_interactive_flow_login(account_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    tracker = get_user_tracker(user["id"])
    if tracker.status == "running":
        raise HTTPException(status_code=409, detail="Đang mở cửa sổ Chrome đăng nhập hoặc tiến trình khác đang chạy. Hãy kiểm tra thanh Taskbar!")

    def _bg():
        tracker.start("🌐 Mở Cửa Sổ Chrome Hồ Sơ Cố Định — Đăng nhập Google Flow 1 lần", 1)
        tracker.log("🖥️ Cửa sổ Google Chrome thật đã bật lên màn hình — Hãy đăng nhập tài khoản Google của bạn. Khi vào tới trang dự án Flow, hệ thống tự động lưu Cookie & đóng cửa sổ...")
        res = refresh_flow_cookie_session_once(user_id=user["id"], interactive_login=True, wait_login_sec=300, account_id=account_id)
        if res.get("alive"):
            tracker.completed_steps = 1
            tracker.finish(True, f"✅ Đã lưu Hồ Sơ Chrome Cố Định & {res.get('cookie_count', 0)} Cookie xoay vòng tự động!")
        elif res.get("error"):
            tracker.finish(False, f"❌ Không mở được cửa sổ Chrome đăng nhập: {res.get('error')}")
        else:
            tracker.finish(False, f"⚠️ Chưa hoàn tất đăng nhập Google Flow ({res.get('landed_url', 'đã đóng cửa sổ')}).")

    t = threading.Thread(target=_bg, daemon=True)
    t.start()
    return {"ok": True, "started": True}


# --- Genres & Dynamic Projects Endpoints ---
@app.get("/api/genres")
def api_get_genres():
    return {"ok": True, "genres": VIDEO_GENRES}


@app.get("/api/projects")
def api_list_projects(scope: str = "all", user: dict = Depends(get_current_user)):
    conn = get_db()
    if scope == "mine":
        rows = conn.execute(
            """SELECT p.*, u.display_name AS author_name, c.title AS campaign_title,
                      (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id) AS scene_count,
                      (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id AND s.video_clip_relpath != '') AS done_clips
               FROM projects p JOIN users u ON p.user_id = u.id LEFT JOIN campaigns c ON c.id = p.campaign_id
               WHERE p.user_id = ? ORDER BY p.updated_at DESC""",
            (user["id"],),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT p.*, u.display_name AS author_name, c.title AS campaign_title,
                      (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id) AS scene_count,
                      (SELECT COUNT(*) FROM scenes s WHERE s.project_id = p.id AND s.video_clip_relpath != '') AS done_clips
               FROM projects p JOIN users u ON p.user_id = u.id LEFT JOIN campaigns c ON c.id = p.campaign_id
               ORDER BY p.updated_at DESC"""
        ).fetchall()
    conn.close()
    return {"ok": True, "projects": [dict(r) for r in rows]}


@app.post("/api/projects")
def api_create_project(req: CreateProjectReq, user: dict = Depends(get_current_user)):
    if req.campaign_id is not None:  # validate before any download / expensive work
        _require_campaign_write(req.campaign_id, user)
    now = time.time()
    title = req.title.strip() or req.topic_or_product.strip() or "Dự Án Video Mới"
    topic = req.topic_or_product.strip() or title
    genre = req.video_genre or "freeform-script"
    ar = req.aspect_ratio or "9:16"
    bible = build_default_style_bible(topic, genre, ar)

    tracker = get_user_tracker(user["id"])

    # If the user passed 1 or more viral video URLs (TikTok / Facebook Reel / Shorts), download & extract keyframes!
    dynamic_scenes = []
    raw_urls = [u.strip() for u in (req.viral_url or "").replace("\n", " ").split(" ") if u.strip().startswith("http")]
    if raw_urls:
        try:
            url_str = raw_urls[0]
            tracker.start(f"Tải & Giải phẫu Khung Hình Khóa (Keyframes) từ {len(raw_urls)} link video...", total_steps=3)
            dl_dir = MEDIA_STORAGE_DIR / f"viral_refs_{int(now)}"
            cands = collect_videos_from_inputs(urls=raw_urls, download_dir=dl_dir, top_k=len(raw_urls))
            if cands:
                tracker.log(f"✅ Đã tải video mẫu ({cands[0].duration_sec}s). Đang giải phẫu khung hình & Whisper STT...")
                dec = deconstruct_single_video(cands[0], out_dir=dl_dir, whisper_lang="auto")
                merged = []
                for s in dec.shots:
                    sd = s.to_dict()
                    if merged and (sd["duration"] < 1.2 or merged[-1]["duration"] < 1.2) and (sd["end"] - merged[-1]["start"] <= 5.5):
                        merged[-1]["end"] = sd["end"]
                        merged[-1]["duration"] = round(merged[-1]["end"] - merged[-1]["start"], 2)
                        if sd["spoken_text"]:
                            merged[-1]["spoken_text"] = (merged[-1]["spoken_text"] + " " + sd["spoken_text"]).strip()
                        continue
                    merged.append(sd)

                # Extract high-res Keyframe image for every merged scene via ffmpeg
                import subprocess
                kf_dir = dl_dir / "keyframes"
                kf_dir.mkdir(parents=True, exist_ok=True)
                src_mp4 = Path(cands[0].file_path)

                built = build_dynamic_scenes(
                    topic=topic,
                    genre="product-demo",
                    aspect_ratio=ar,
                    scene_count=len(merged),
                    target_duration=req.target_duration or defaults.get("target_duration_sec"),
                    style_bible=bible,
                )
                scale_factor = (req.target_duration or defaults.get("target_duration_sec")) / max(dec.duration, 1.0)
                for idx, (m_shot, b_sc) in enumerate(zip(merged, built), 1):
                    mid_t = round((float(m_shot["start"]) + float(m_shot["end"])) / 2.0, 2)
                    kf_path = kf_dir / f"kf_scene_{idx:02d}.jpg"
                    try:
                        subprocess.run(
                            ["ffmpeg", "-y", "-ss", str(mid_t), "-i", str(src_mp4), "-frames:v", "1", "-q:v", "2", str(kf_path)],
                            capture_output=True, check=True, timeout=15,
                        )
                        if kf_path.exists():
                            b_sc["ref_keyframe_relpath"] = kf_path.relative_to(PROJECT_ROOT).as_posix()
                    except Exception:
                        b_sc["ref_keyframe_relpath"] = ""

                    b_sc["duration_sec"] = defaults.clamp_scene_duration(max(2.5, float(m_shot["duration"]) * scale_factor))
                    b_sc["camera_move"] = m_shot.get("svk_camera") or b_sc["camera_move"]
                    b_sc["framing"] = m_shot.get("framing_scale") or b_sc["framing"]
                    if m_shot.get("spoken_text"):
                        b_sc["description_vi"] = f"[Khung mẫu {m_shot['start']:.1f}s-{m_shot['end']:.1f}s] {b_sc['description_vi']} | Thoại gốc: \"{m_shot['spoken_text']}\""
                dynamic_scenes = built
                tracker.finish(True, f"🎉 Đã trích xuất {len(dynamic_scenes)} Khung Hình Khóa (Keyframes) & Prompt AI!")
        except Exception as exc:
            tracker.finish(False, f"❌ Không xử lý được video mẫu: {exc}")
            raise HTTPException(status_code=502, detail=f"Không xử lý được link video mẫu: {exc}")
        if tracker.status == "running":  # nothing could be downloaded: never leave the tracker "running" (it blocks later renders with a 409)
            tracker.finish(False, "❌ Không tải được video mẫu từ link đã nhập; tạo dự án bằng kịch bản mặc định.")

    if not dynamic_scenes:
        dynamic_scenes = build_dynamic_scenes(
            topic=topic,
            genre=genre,
            aspect_ratio=ar,
            scene_count=req.scene_count,
            target_duration=req.target_duration,
            custom_script=req.custom_script,
            style_bible=bible,
        )

    total_dur = round(sum(float(s["duration_sec"]) for s in dynamic_scenes), 2)
    spd = defaults.speed(req.speed_multiplier)

    default_refs: list = []  # product images come from the user (upload-asset), never from built-in brand files

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO projects
           (user_id, campaign_id, title, video_genre, aspect_ratio, target_duration, topic_or_product,
            style_bible_json, reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)""",
        (
            user["id"],
            req.campaign_id,  # NULL -> the DB trigger creates a single-video campaign
            title,
            genre,
            ar,
            total_dur,
            topic,
            json.dumps(bible, ensure_ascii=False),
            json.dumps(default_refs, ensure_ascii=False),
            spd,
            req.viral_url.strip() if req.viral_url else "",
            now,
            now,
        ),
    )
    proj_id = cur.lastrowid

    for s in dynamic_scenes:
        ref_img_rel = s.get("ref_image_relpath") or (default_refs[0] if default_refs else "")
        cur.execute(
            """INSERT INTO scenes
               (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
                transition_type, description_vi, voiceover_vi, on_screen_text,
                image_prompt, video_prompt, ref_image_relpath, ref_keyframe_relpath, first_frame_relpath,
                video_clip_relpath, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', 'draft', ?)""",
            (
                proj_id,
                s["scene_order"],
                s["phase_label"],
                s["duration_sec"],
                s["framing"],
                s["camera_move"],
                s["transition_type"],
                s["description_vi"],
                s["voiceover_vi"],
                s["on_screen_text"],
                s["image_prompt"],
                s["video_prompt"],
                ref_img_rel,
                s.get("ref_keyframe_relpath", ""),
                now,
            ),
        )
    if req.campaign_id is not None:
        cur.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, req.campaign_id))
    campaign_helpers.backfill_slugs(conn)  # the automatic one-video campaign (campaign_id=None) gets its slug now
    conn.commit()
    conn.close()
    return {"ok": True, "project_id": proj_id}


@app.get("/api/projects/{project_id}")
def api_get_project_detail(project_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    proj = conn.execute(
        """SELECT p.*, u.display_name AS author_name
           FROM projects p JOIN users u ON p.user_id = u.id WHERE p.id = ?""",
        (project_id,),
    ).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    scenes_rows = conn.execute(
        "SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC",
        (project_id,),
    ).fetchall()

    p_dict = dict(proj)
    camp = conn.execute("SELECT id, title FROM campaigns WHERE id = ?", (p_dict.get("campaign_id"),)).fetchone()
    p_dict["campaign"] = {"id": camp["id"], "title": camp["title"]} if camp else None
    rs = campaign_store.research_summary(conn, p_dict, len(scenes_rows))
    p_dict["research"] = {"tracked": rs["tracked"], "phase": rs["phase"], "running": rs["running"], "current": rs["current"]}
    p_dict["edit_request"] = edit_requests.latest_for_project(conn, project_id)
    conn.close()
    pipe = campaign_store.video_pipeline(p_dict, [dict(r) for r in scenes_rows], rs)
    p_dict["pipeline"] = {"stages": pipe["stages"], "timing": pipe["timing"], "status": pipe["status"], "progress_pct": pipe["progress_pct"]}
    p_dict["style_bible"] = json.loads(p_dict.get("style_bible_json") or "{}")
    ref_list = json.loads(p_dict.get("reference_assets_json") or "[]")
    p_dict["reference_assets"] = [f"/media/{r}" for r in ref_list if (PROJECT_ROOT / r).exists()]

    merged_rel = p_dict.get("merged_video_relpath") or ""
    if merged_rel and (PROJECT_ROOT / merged_rel).exists():
        mtime = int((PROJECT_ROOT / merged_rel).stat().st_mtime)
        p_dict["merged_video_url"] = f"/media/{merged_rel}?t={mtime}"
    else:
        p_dict["merged_video_url"] = None

    m1080_path = MEDIA_STORAGE_DIR / f"proj_{project_id}" / "merged_master_1080p.mp4"
    if m1080_path.is_file():
        rel_1080 = m1080_path.relative_to(PROJECT_ROOT).as_posix()
        p_dict["merged_1080p_url"] = f"/media/{rel_1080}?t={int(m1080_path.stat().st_mtime)}"
    else:
        p_dict["merged_1080p_url"] = None

    scenes_out = []
    t_cursor = 0.0
    for idx, r in enumerate(scenes_rows, 1):
        sc = dict(r)
        dur = defaults.clamp_scene_duration(sc["duration_sec"])
        sc["duration_sec"] = dur
        sc["scene_order"] = idx
        sc["start_time"] = round(t_cursor, 2)
        sc["end_time"] = round(t_cursor + dur, 2)
        t_cursor += dur

        ff = sc.get("first_frame_relpath") or ""
        if ff and (PROJECT_ROOT / ff).exists():
            mt = int((PROJECT_ROOT / ff).stat().st_mtime)
            sc["first_frame_url"] = f"/media/{ff}?t={mt}"
            sc["first_frame_at"] = (PROJECT_ROOT / ff).stat().st_mtime
        else:
            sc["first_frame_url"] = None
            sc["first_frame_at"] = None

        sf = sc.get("start_frame_relpath") or ""
        if sf and (PROJECT_ROOT / sf).exists():
            mt_sf = int((PROJECT_ROOT / sf).stat().st_mtime)
            sc["start_frame_url"] = f"/media/{sf}?t={mt_sf}"
        else:
            sc["start_frame_url"] = None

        ef = sc.get("end_frame_relpath") or ""
        if ef and (PROJECT_ROOT / ef).exists():
            mt_ef = int((PROJECT_ROOT / ef).stat().st_mtime)
            sc["end_frame_url"] = f"/media/{ef}?t={mt_ef}"
        else:
            sc["end_frame_url"] = None

        rk = sc.get("ref_keyframe_relpath") or ""
        if rk and (PROJECT_ROOT / rk).exists():
            sc["ref_keyframe_url"] = f"/media/{rk}"
        else:
            sc["ref_keyframe_url"] = None

        ri = sc.get("ref_image_relpath") or ""
        ri_parts = [p.strip() for p in ri.split("|") if p.strip() and (PROJECT_ROOT / p.strip()).exists()]
        sc["ref_image_relpaths"] = ri_parts
        sc["ref_image_urls"] = [f"/media/{p}" for p in ri_parts]
        sc["ref_image_url"] = sc["ref_image_urls"][0] if sc["ref_image_urls"] else None

        vc = sc.get("video_clip_relpath") or ""
        if vc and (PROJECT_ROOT / vc).exists():
            vp = PROJECT_ROOT / vc
            mt = int(vp.stat().st_mtime)
            sc["video_clip_url"] = f"/media/{vc}?t={mt}"
            sc["video_size_kb"] = round(vp.stat().st_size / 1024, 1)
            sc["video_clip_at"] = vp.stat().st_mtime
        else:
            sc["video_clip_url"] = None
            sc["video_size_kb"] = 0
            sc["video_clip_at"] = None

        sc["image_model"] = image_models.normalize(sc.get("image_model"))
        sc["image_model_effective"] = image_models.resolve(sc)
        sc["image_model_effective_label"] = image_models.label(sc["image_model_effective"])
        sc["video_model"] = video_models.normalize(sc.get("video_model"))
        sc["video_input_mode"] = video_models.normalize_input_mode(sc.get("video_input_mode"))
        sc["uses_frames_mode"] = video_models.uses_frames_mode(sc)
        sc["start_frame_relpath"] = sc.get("start_frame_relpath") or ""
        sc["end_frame_relpath"] = sc.get("end_frame_relpath") or ""
        sc["end_image_prompt"] = sc.get("end_image_prompt") or ""
        sc["key_scene"] = bool(sc.get("key_scene"))
        sc["video_model_effective"] = video_models.resolve(sc)
        sc["video_model_effective_label"] = video_models.label(sc["video_model_effective"])
        scenes_out.append(sc)

    p_dict["image_models"] = image_models.catalog()
    p_dict["video_models"] = video_models.catalog()
    p_dict["video_input_modes"] = video_models.input_mode_catalog()
    p_dict["upscale_presets"] = media_upscale.preset_catalog()
    p_dict["max_scene_duration_sec"] = float(defaults.get("max_scene_duration_sec"))
    p_dict["max_ref_images"] = int(defaults.get("max_ref_images"))
    p_dict["premium_budget"] = video_models.premium_budget(len(scenes_out))
    p_dict["target_duration"] = round(t_cursor, 2)
    p_dict["scenes"] = scenes_out
    p_dict["full_voiceover"] = " ".join(s["voiceover_vi"] for s in scenes_out if s.get("voiceover_vi"))
    return {"ok": True, "project": p_dict}


@app.get("/api/projects/{project_id}/media-state")
def api_project_media_state(project_id: int, user: dict = Depends(get_current_user)):
    """Cheap signature of a video's pictures, clips and master, polled about once a second by the open video page. It
    changes whenever ANY process (this server, a `vf gen` of an agent, `vf flow-collect`) saves something, so the page
    refreshes at once instead of waiting for the end of the step."""
    conn = get_db()
    try:
        if not conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        return {"ok": True, **livesync.media_state(conn, project_id)}
    finally:
        conn.close()


@app.get("/api/projects/{project_id}/editor-manifest")
def api_editor_manifest(project_id: int, user: dict = Depends(get_current_user)):
    """Ordered clips of a video for the external editor (see `editor_bridge`). `ready` is false until every scene has a clip."""
    conn = get_db()
    try:
        manifest = editor_bridge.build_manifest(conn, project_id)
    finally:
        conn.close()
    if manifest is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy video.")
    return {"ok": True, "manifest": manifest}


class EditRequestReq(BaseModel):
    note: str = ""


@app.post("/api/projects/{project_id}/edit-request")
def api_create_edit_request(project_id: int, req: EditRequestReq, user: dict = Depends(get_current_user)):
    """The "Nhờ AI dựng" button: record a request for an agent to plan and run the edit of this video with short-video-kit."""
    _require_project_write(project_id, user)
    conn = get_db()
    try:
        created = edit_requests.create(conn, project_id, req.note, user.get("display_name") or user.get("username") or "")
    except edit_requests.EditRequestError as exc:
        conn.close()
        raise HTTPException(status_code=409, detail=str(exc))
    conn.close()
    return {"ok": True, "request": created}


@app.get("/api/projects/{project_id}/edit-request")
def api_get_edit_request(project_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        latest = edit_requests.latest_for_project(conn, project_id)
        ready = edit_requests.readiness(conn, project_id)
    finally:
        conn.close()
    return {"ok": True, "request": latest, "ready": ready["ok"], "clips": ready["clips"], "scenes": ready["scenes"]}


@app.post("/api/edit-requests/{request_id}/cancel")
def api_cancel_edit_request(request_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        req = edit_requests.get(conn, request_id)
        if not req:
            raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu.")
        _require_project_write(req["project_id"], user)
        try:
            res = edit_requests.cancel(conn, request_id)
        except edit_requests.EditRequestError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
    finally:
        conn.close()
    return {"ok": True, "request": res}


@app.get("/api/editor/status")
def api_editor_status(user: dict = Depends(get_current_user)):
    return {"ok": True, **editor_bridge.status()}


@app.post("/api/editor/start")
def api_editor_start(user: dict = Depends(get_current_user)):
    """Start the editor's dev server in the background when it is configured but not running."""
    res = editor_bridge.start()
    return {"ok": not res.get("error"), **res}


@app.get("/api/projects/{project_id}/research")
def api_project_research(project_id: int, user: dict = Depends(get_current_user)):
    """Research phase of one video: live step statuses, activity feed and everything the agent wrote so far (sources,
    sample-video analysis, keyframes, brief, plan with every prompt). Polled by the UI while the agent works."""
    conn = get_db()
    try:
        proj = conn.execute(
            """SELECT p.*, u.display_name AS author_name, c.title AS campaign_title, c.slug AS campaign_slug
               FROM projects p JOIN users u ON u.id = p.user_id LEFT JOIN campaigns c ON c.id = p.campaign_id WHERE p.id = ?""",
            (project_id,),
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy video.")
        scenes = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC", (project_id,)).fetchall()]
        pdict = dict(proj)
        summary = campaign_store.research_summary(conn, pdict, len(scenes))
        feed = research_core.feed(conn, project_id)
        first = conn.execute("SELECT MIN(created_at) FROM research_events WHERE project_id = ?", (project_id,)).fetchone()
        started_at = float(first[0]) if first and first[0] else None
    finally:
        conn.close()
    return {
        "ok": True,
        "research": {
            "project": {
                "id": pdict["id"], "title": pdict["title"], "slug": pdict.get("slug") or "", "topic": pdict["topic_or_product"],
                "aspect_ratio": pdict["aspect_ratio"], "author_name": pdict["author_name"],
                "campaign": {"id": pdict["campaign_id"], "title": pdict["campaign_title"], "slug": pdict["campaign_slug"]} if pdict.get("campaign_id") else None,
            },
            "tracked": summary["tracked"],
            "phase": summary["phase"],
            "current": summary["current"],
            "running": summary["running"],
            "steps": summary["steps"],
            "feed": feed,
            "content": research_content.build(PROJECT_ROOT, pdict, scenes, started_at),
            "generated_at": time.time(),
        },
    }


@app.put("/api/projects/{project_id}")
def api_update_project(project_id: int, req: UpdateProjectReq, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    p_dict = dict(proj)
    title = req.title.strip() if req.title else proj["title"]
    ar = req.aspect_ratio if req.aspect_ratio else proj["aspect_ratio"]
    spd = defaults.speed(req.speed_multiplier if req.speed_multiplier is not None else p_dict.get("speed_multiplier"))
    topic = req.topic_or_product.strip() if req.topic_or_product is not None else proj["topic_or_product"]
    bible_str = json.dumps(req.style_bible, ensure_ascii=False) if req.style_bible is not None else proj["style_bible_json"]
    move_to = None
    if req.campaign_id is not None and req.campaign_id != proj["campaign_id"]:  # move the video to another campaign
        conn.close()
        _require_campaign_write(req.campaign_id, user)
        conn = get_db()
        move_to = req.campaign_id

    conn.execute(
        "UPDATE projects SET title = ?, aspect_ratio = ?, speed_multiplier = ?, topic_or_product = ?, style_bible_json = ?, updated_at = ? WHERE id = ?",
        (title, ar, spd, topic, bible_str, time.time(), project_id),
    )
    if move_to is not None:
        campaign_helpers.link_project(conn, project_id, move_to)  # also drops the emptied automatic campaign it left
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: int, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    conn = get_db()
    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/projects/{project_id}/duplicate")
def api_duplicate_video(project_id: int, req: Optional[DuplicateVideoReq] = None, user: dict = Depends(get_current_user)):
    """Copy a video (settings + scene texts/prompts, no media) inside its campaign: the quick way to make a variant."""
    _require_project_write(project_id, user)
    conn = get_db()
    try:
        new_id = campaign_store.duplicate_video(conn, project_id, user["id"], req.title if req else "")
        conn.commit()
    finally:
        conn.close()
    if not new_id:
        raise HTTPException(status_code=404, detail="Không tìm thấy video.")
    return {"ok": True, "project_id": new_id}


# --- Campaigns: a campaign groups the final videos (`projects` rows) made for it ---
@app.get("/api/campaigns")
def api_list_campaigns(scope: str = "all", user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        return {"ok": True, "campaigns": campaign_store.list_campaigns(conn, scope, user["id"])}
    finally:
        conn.close()


@app.post("/api/campaigns")
def api_create_campaign(req: CreateCampaignReq, user: dict = Depends(get_current_user)):
    title = req.title.strip() or req.topic_or_product.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Vui lòng nhập tên chiến dịch.")
    conn = get_db()
    try:
        cid = campaign_helpers.create(conn, user["id"], title, req.topic_or_product.strip(), req.notes.strip())
        conn.commit()
        return {"ok": True, "campaign_id": cid}
    finally:
        conn.close()


@app.get("/api/campaigns/{campaign_id}")
def api_get_campaign(campaign_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        data = campaign_store.get_campaign(conn, campaign_id)
    finally:
        conn.close()
    if not data:
        raise HTTPException(status_code=404, detail="Không tìm thấy chiến dịch.")
    return {"ok": True, "campaign": data}


@app.put("/api/campaigns/{campaign_id}")
def api_update_campaign(campaign_id: int, req: UpdateCampaignReq, user: dict = Depends(get_current_user)):
    _require_campaign_write(campaign_id, user)
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        title = req.title.strip() if req.title is not None and req.title.strip() else row["title"]
        topic = req.topic_or_product.strip() if req.topic_or_product is not None else row["topic_or_product"]
        notes = req.notes.strip() if req.notes is not None else row["notes"]
        conn.execute(
            "UPDATE campaigns SET title = ?, topic_or_product = ?, notes = ?, auto = 0, updated_at = ? WHERE id = ?",
            (title, topic, notes, time.time(), campaign_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@app.delete("/api/campaigns/{campaign_id}")
def api_delete_campaign(campaign_id: int, user: dict = Depends(get_current_user)):
    """Deletes the campaign AND every video (and scene) in it."""
    _require_campaign_write(campaign_id, user)
    if campaign_store.active_project_ids():
        conn = get_db()
        try:
            busy = [r["id"] for r in conn.execute("SELECT id FROM projects WHERE campaign_id = ?", (campaign_id,)).fetchall()]
        finally:
            conn.close()
        if any(pid in campaign_store.active_project_ids() for pid in busy):
            raise HTTPException(status_code=409, detail="Chiến dịch có video đang chạy. Vui lòng đợi hoàn tất rồi xóa.")
    conn = get_db()
    try:
        conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@app.post("/api/projects/{project_id}/upload-asset")
def api_upload_project_asset(project_id: int, file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    proj_dir = MEDIA_STORAGE_DIR / f"proj_{project_id}" / "assets"
    proj_dir.mkdir(parents=True, exist_ok=True)
    original = Path(file.filename or "asset.png").name
    ext = Path(original).suffix.lower()
    if ext not in UPLOAD_ALLOWED_EXT:
        conn.close()
        raise HTTPException(status_code=400, detail=f"Chỉ nhận ảnh tham chiếu: {', '.join(UPLOAD_ALLOWED_EXT)}.")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(original).stem).strip("_")[:60] or "asset"
    dest = proj_dir / f"ref_{int(time.time())}_{stem}{ext}"
    written, too_big = 0, False
    with open(dest, "wb") as f:
        while True:
            chunk = file.file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > UPLOAD_MAX_BYTES:
                too_big = True
                break
            f.write(chunk)
    if too_big:
        dest.unlink(missing_ok=True)
        conn.close()
        raise HTTPException(status_code=413, detail=f"Ảnh quá lớn (tối đa {UPLOAD_MAX_BYTES // (1024 * 1024)} MB).")

    rel = dest.relative_to(PROJECT_ROOT).as_posix()
    assets = json.loads(proj["reference_assets_json"] or "[]")
    assets.insert(0, rel)
    conn.execute(
        "UPDATE projects SET reference_assets_json = ?, updated_at = ? WHERE id = ?",
        (json.dumps(assets, ensure_ascii=False), time.time(), project_id),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "url": f"/media/{rel}"}


# --- Dynamic Scene CRUD Endpoints (Add, Edit, Reorder, Duplicate, Delete) ---
def _renumber_project_scenes(conn, project_id: int) -> None:
    rows = conn.execute(
        "SELECT id, duration_sec FROM scenes WHERE project_id = ? ORDER BY scene_order ASC, id ASC",
        (project_id,),
    ).fetchall()
    total_dur = 0.0
    for idx, r in enumerate(rows, 1):
        conn.execute("UPDATE scenes SET scene_order = ? WHERE id = ?", (idx, r["id"]))
        total_dur += float(r["duration_sec"] or 3.0)
    conn.execute("UPDATE projects SET target_duration = ?, updated_at = ? WHERE id = ?", (round(total_dur, 2), time.time(), project_id))


@app.post("/api/projects/{project_id}/scenes")
def api_add_scene(project_id: int, req: AddSceneReq, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    conn = get_db()
    proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not proj:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

    bible = json.loads(proj["style_bible_json"] or "{}")
    prod = bible.get("product_anchor", proj["topic_or_product"])
    env = bible.get("environment_anchor", "bright modern interior")
    cam_style = bible.get("camera_style", f"{proj['aspect_ratio']} video")

    max_order_row = conn.execute("SELECT COALESCE(MAX(scene_order), 0) AS m FROM scenes WHERE project_id = ?", (project_id,)).fetchone()
    new_order = (max_order_row["m"] or 0) + 1

    dur_sec = defaults.clamp_scene_duration(req.duration_sec)
    desc = req.description_vi.strip() or f"Cảnh quay mới #{new_order} cho {proj['topic_or_product']}"
    img_p = req.image_prompt.strip() or f"{req.framing} shot in {env}: {desc}. Featuring {prod}. Style: {cam_style}"
    vid_p = req.video_prompt.strip() or f"Camera performs {req.camera_move} in {proj['aspect_ratio']} format. Action: {desc}. Duration {dur_sec:.1f}s."

    conn.execute(
        """INSERT INTO scenes
           (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
            transition_type, description_vi, voiceover_vi, on_screen_text,
            image_prompt, video_prompt, status, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 'pushCut', ?, ?, ?, ?, ?, 'draft', ?)""",
        (
            project_id,
            new_order,
            req.phase_label or f"SCENE-{new_order:02d}",
            dur_sec,
            req.framing,
            req.camera_move,
            desc,
            req.voiceover_vi.strip(),
            req.on_screen_text.strip(),
            img_p,
            vid_p,
            time.time(),
        ),
    )
    _renumber_project_scenes(conn, project_id)
    conn.commit()
    conn.close()
    return {"ok": True}


@app.put("/api/scenes/{scene_id}")
def api_update_scene(scene_id: int, req: UpdateSceneReq, user: dict = Depends(get_current_user)):
    _require_scene_write(scene_id, user)
    conn = get_db()
    sc = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
    if not sc:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")

    sc_dict = dict(sc)
    if req.video_model is not None and not video_models.is_valid(req.video_model):
        conn.close()
        raise HTTPException(status_code=400, detail=f"Model video không hợp lệ: {req.video_model}. Chọn một trong: auto, {', '.join(video_models.MODELS)}.")
    if req.image_model is not None and not image_models.is_valid(req.image_model):
        conn.close()
        raise HTTPException(status_code=400, detail=f"Model tạo ảnh không hợp lệ: {req.image_model}. Chọn một trong: auto, {', '.join(image_models.MODELS)}.")
    if req.video_input_mode is not None and not video_models.is_valid_input_mode(req.video_input_mode):
        conn.close()
        raise HTTPException(status_code=400, detail=f"Chế độ đầu vào không hợp lệ: {req.video_input_mode}. Chọn một trong: {', '.join(video_models.INPUT_MODES)}.")

    max_refs = int(defaults.get("max_ref_images"))
    if req.ref_image_relpath is not None:
        ref_parts = [p.strip() for p in req.ref_image_relpath.split("|") if p.strip()]
        if len(ref_parts) > max_refs:
            conn.close()
            raise HTTPException(status_code=400, detail=f"Tối đa {max_refs} ảnh tham chiếu mỗi cảnh (đang chọn {len(ref_parts)} ảnh).")
        new_ref_rel = "|".join(ref_parts)
    else:
        new_ref_rel = sc["ref_image_relpath"]

    new_model = sc["video_model"] if req.video_model is None else ("" if video_models.normalize(req.video_model) == video_models.AUTO else video_models.normalize(req.video_model))
    new_img_model = sc_dict.get("image_model", "") if req.image_model is None else ("" if image_models.normalize(req.image_model) == image_models.AUTO else image_models.normalize(req.image_model))
    new_input_mode = sc_dict.get("video_input_mode", "") if req.video_input_mode is None else ("" if video_models.normalize_input_mode(req.video_input_mode) == video_models.MODE_AUTO else video_models.normalize_input_mode(req.video_input_mode))
    new_dur = defaults.clamp_scene_duration(req.duration_sec) if req.duration_sec is not None else defaults.clamp_scene_duration(sc["duration_sec"])

    fields = {
        "phase_label": req.phase_label if req.phase_label is not None else sc["phase_label"],
        "duration_sec": new_dur,
        "framing": req.framing if req.framing is not None else sc["framing"],
        "camera_move": req.camera_move if req.camera_move is not None else sc["camera_move"],
        "transition_type": req.transition_type if req.transition_type is not None else sc["transition_type"],
        "description_vi": req.description_vi if req.description_vi is not None else sc["description_vi"],
        "voiceover_vi": req.voiceover_vi if req.voiceover_vi is not None else sc["voiceover_vi"],
        "on_screen_text": req.on_screen_text if req.on_screen_text is not None else sc["on_screen_text"],
        "image_prompt": req.image_prompt if req.image_prompt is not None else sc["image_prompt"],
        "video_prompt": req.video_prompt if req.video_prompt is not None else sc["video_prompt"],
        "end_image_prompt": req.end_image_prompt if req.end_image_prompt is not None else sc_dict.get("end_image_prompt", ""),
        "ref_image_relpath": new_ref_rel,
        "start_frame_relpath": req.start_frame_relpath.strip() if req.start_frame_relpath is not None else sc_dict.get("start_frame_relpath", ""),
        "end_frame_relpath": req.end_frame_relpath.strip() if req.end_frame_relpath is not None else sc_dict.get("end_frame_relpath", ""),
        "image_model": new_img_model,
        "video_model": new_model,
        "video_input_mode": new_input_mode,
        "key_scene": (1 if req.key_scene else 0) if req.key_scene is not None else sc["key_scene"],
        "key_reason": req.key_reason.strip() if req.key_reason is not None else sc["key_reason"],
    }
    conn.execute(
        """UPDATE scenes
           SET phase_label = ?, duration_sec = ?, framing = ?, camera_move = ?,
               transition_type = ?, description_vi = ?, voiceover_vi = ?,
               on_screen_text = ?, image_prompt = ?, video_prompt = ?, end_image_prompt = ?,
               ref_image_relpath = ?, start_frame_relpath = ?, end_frame_relpath = ?,
               image_model = ?, video_model = ?, video_input_mode = ?,
               key_scene = ?, key_reason = ?, updated_at = ?
           WHERE id = ?""",
        (*fields.values(), time.time(), scene_id),
    )
    _renumber_project_scenes(conn, sc["project_id"])
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/scenes/{scene_id}/move")
def api_move_scene(scene_id: int, req: MoveSceneReq, user: dict = Depends(get_current_user)):
    _require_scene_write(scene_id, user)
    conn = get_db()
    sc = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
    if not sc:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")

    pid = sc["project_id"]
    cur_order = sc["scene_order"]
    target_order = cur_order - 1 if req.direction == "up" else cur_order + 1

    neighbor = conn.execute(
        "SELECT id, scene_order FROM scenes WHERE project_id = ? AND scene_order = ?",
        (pid, target_order),
    ).fetchone()
    if neighbor:
        conn.execute("UPDATE scenes SET scene_order = ? WHERE id = ?", (target_order, scene_id))
        conn.execute("UPDATE scenes SET scene_order = ? WHERE id = ?", (cur_order, neighbor["id"]))
        _renumber_project_scenes(conn, pid)
        conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/scenes/{scene_id}/duplicate")
def api_duplicate_scene(scene_id: int, user: dict = Depends(get_current_user)):
    _require_scene_write(scene_id, user)
    conn = get_db()
    sc = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
    if not sc:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")

    # make room first, otherwise the copy ties with the next scene and is renumbered after it
    conn.execute(
        "UPDATE scenes SET scene_order = scene_order + 1 WHERE project_id = ? AND scene_order > ?",
        (sc["project_id"], sc["scene_order"]),
    )
    sc_dict = dict(sc)
    conn.execute(
        """INSERT INTO scenes
           (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
            transition_type, description_vi, voiceover_vi, on_screen_text,
            image_prompt, video_prompt, end_image_prompt, ref_image_relpath, ref_keyframe_relpath,
            first_frame_relpath, start_frame_relpath, end_frame_relpath, video_clip_relpath, status,
            image_model, video_model, video_input_mode, key_scene, key_reason, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'draft', ?, ?, ?, ?, ?, ?)""",
        (
            sc["project_id"],
            sc["scene_order"] + 1,
            sc["phase_label"] + "-COPY",
            sc["duration_sec"],
            sc["framing"],
            sc["camera_move"],
            sc["transition_type"],
            sc["description_vi"],
            sc["voiceover_vi"],
            sc["on_screen_text"],
            sc["image_prompt"],
            sc["video_prompt"],
            sc_dict.get("end_image_prompt", ""),
            sc["ref_image_relpath"],
            sc["ref_keyframe_relpath"],
            sc["first_frame_relpath"],
            sc_dict.get("start_frame_relpath", ""),
            sc_dict.get("end_frame_relpath", ""),
            sc_dict.get("image_model", ""),
            sc["video_model"],
            sc_dict.get("video_input_mode", ""),
            sc["key_scene"],
            sc["key_reason"],
            time.time(),
        ),
    )
    _renumber_project_scenes(conn, sc["project_id"])
    conn.commit()
    conn.close()
    return {"ok": True}


@app.delete("/api/scenes/{scene_id}")
def api_delete_scene(scene_id: int, user: dict = Depends(get_current_user)):
    _require_scene_write(scene_id, user)
    conn = get_db()
    sc = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
    if not sc:
        conn.close()
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
    pid = sc["project_id"]
    conn.execute("DELETE FROM scenes WHERE id = ?", (scene_id,))
    _renumber_project_scenes(conn, pid)
    conn.commit()
    conn.close()
    return {"ok": True}


# --- Google Flow Generation & Assembly Endpoints ---
@app.post("/api/projects/{project_id}/generate")
def api_generate_project_scenes(project_id: int, req: GenerateProjectReq, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    tracker = get_user_tracker(tracker_key(user["id"], req.account_id))
    if tracker.status == "running":
        raise HTTPException(status_code=409, detail="Đang có tiến trình Google Flow đang chạy. Vui lòng đợi hoàn tất!")

    stage = req.gen_mode if req.gen_mode in ("image", "video", "both") else "both"
    t = threading.Thread(
        target=campaign_store.run_tracked,
        args=(
            project_id,
            {"image": "images", "video": "videos", "both": "both"}[stage],
            run_project_scenes_worker,
            user["id"], project_id, req.scene_ids, req.gen_mode, req.use_first_frame, req.force_regenerate, req.account_id,
        ),
        daemon=True,
    )
    t.start()
    return {"ok": True, "started": True}


class AssembleReq(BaseModel):
    speed_multiplier: Optional[float] = None
    resolution: Optional[str] = None  # '720p' | '1080p'


class UpscaleProjectReq(BaseModel):
    preset: str = "crisp"  # 'crisp' | 'ultra' | 'fast' | 'realesrgan'
    include_scenes: bool = False
    fps: Optional[int] = None


class ElevenLabsVoiceReq(BaseModel):
    api_key: Optional[str] = ""
    voice_id: Optional[str] = ""


@app.post("/api/projects/{project_id}/assemble")
def api_assemble_project(project_id: int, req: Optional[AssembleReq] = None, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    tracker = get_user_tracker(user["id"])
    spd = req.speed_multiplier if req and req.speed_multiplier else None
    res_arg = req.resolution if req and req.resolution else None
    if res_arg:
        try:
            res_arg = media_upscale.normalize_resolution(res_arg)
        except media_upscale.UpscaleError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    rel = campaign_store.run_tracked(
        project_id, "merge", assemble_project_video, project_id, tracker=tracker, speed_override=spd, resolution=res_arg
    )
    return {"ok": bool(rel), "resolution": res_arg or "720p", "merged_video_url": f"/media/{rel}?t={int(time.time())}" if rel else None}


@app.post("/api/projects/{project_id}/upscale")
def api_upscale_project(project_id: int, req: Optional[UpscaleProjectReq] = None, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    try:
        chosen_preset = media_upscale.normalize_preset(req.preset if req else None)
    except media_upscale.UpscaleError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    fps = req.fps if req and req.fps else None
    if fps is not None and not (12 <= int(fps) <= 120):
        raise HTTPException(status_code=400, detail="FPS phải nằm trong khoảng 12..120.")
    tracker = get_user_tracker(user["id"])
    if tracker.status == "running":
        raise HTTPException(status_code=409, detail="Đang có tiến trình đang chạy. Vui lòng đợi hoàn tất!")
    inc_scenes = bool(req.include_scenes) if req else False
    t = threading.Thread(
        target=campaign_store.run_tracked,
        args=(project_id, "merge", media_upscale.run_upscale_project_worker, user["id"], project_id, chosen_preset, inc_scenes, fps),
        daemon=True,
    )
    t.start()
    return {"ok": True, "started": True, "preset": chosen_preset}


@app.post("/api/scenes/{scene_id}/upscale")
def api_upscale_scene(scene_id: int, preset: str = "crisp", user: dict = Depends(get_current_user)):
    _require_scene_write(scene_id, user)
    try:
        chosen_preset = media_upscale.normalize_preset(preset)
    except media_upscale.UpscaleError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    conn = get_db()
    try:
        sc = conn.execute(
            "SELECT s.*, p.aspect_ratio FROM scenes s JOIN projects p ON p.id = s.project_id WHERE s.id = ?",
            (scene_id,),
        ).fetchone()
    finally:
        conn.close()
    if not sc:
        raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
    rel = (sc["video_clip_relpath"] or "").strip()
    proj_dir = MEDIA_STORAGE_DIR / f"proj_{sc['project_id']}"
    clip_path = (PROJECT_ROOT / rel).resolve() if rel and (PROJECT_ROOT / rel).is_file() else (proj_dir / f"scene_{scene_id}_clip.mp4")
    if not clip_path.is_file():
        raise HTTPException(status_code=400, detail="Cảnh này chưa có video clip 720p để nâng lên 1080p.")
    try:
        backup_720 = proj_dir / f"scene_{scene_id}_clip_720p.mp4"
        before = media_upscale.probe_video(clip_path)
        if min(before["width"], before["height"]) < 1080 and not backup_720.exists():
            shutil.copy2(clip_path, backup_720)
        src = backup_720 if backup_720.is_file() else clip_path
        rep = media_upscale.upscale_video_file(src, clip_path, aspect_ratio=sc["aspect_ratio"] or "9:16", preset=chosen_preset)
    except media_upscale.UpscaleError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"ok": True, "scene_id": scene_id, **rep}


@app.post("/api/projects/{project_id}/elevenlabs-voice")
def api_generate_elevenlabs_voice(project_id: int, req: Optional[ElevenLabsVoiceReq] = None, user: dict = Depends(get_current_user)):
    _require_project_write(project_id, user)
    tracker = get_user_tracker(user["id"])
    if tracker.status == "running":
        raise HTTPException(status_code=409, detail="Đang có tiến trình đang chạy. Vui lòng đợi hoàn tất!")
    api_k = (req.api_key if req else "") or ""
    v_id = (req.voice_id if req else "") or ""
    t = threading.Thread(
        target=campaign_store.run_tracked,
        args=(project_id, "voice", run_elevenlabs_voice_worker, user["id"], project_id, api_k, v_id),
        daemon=True,
    )
    t.start()
    return {"ok": True, "started": True}


@app.get("/api/job-status")
def api_get_job_status(user: dict = Depends(get_current_user)):
    return get_user_tracker(user["id"]).to_dict()


# --- Quick Single-Prompt Playground Endpoints ---
@app.get("/api/quick")
def api_list_quick_creations(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.execute(
        """SELECT q.*, u.display_name AS author_name
           FROM quick_creations q JOIN users u ON q.user_id = u.id
           ORDER BY q.id DESC LIMIT 30"""
    ).fetchall()
    conn.close()
    items = []
    for r in rows:
        d = dict(r)
        rel = d.get("output_relpath") or ""
        d["output_url"] = f"/media/{rel}" if rel and (PROJECT_ROOT / rel).exists() else None
        items.append(d)
    return {"ok": True, "items": items}


@app.post("/api/quick")
def api_create_quick(req: QuickCreateReq, user: dict = Depends(get_current_user)):
    if req.image_model and not image_models.is_valid(req.image_model):
        raise HTTPException(status_code=400, detail=f"Model tạo ảnh không hợp lệ: {req.image_model}")
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO quick_creations (user_id, media_type, aspect_ratio, prompt, status, created_at)
           VALUES (?, ?, ?, ?, 'running', ?)""",
        (user["id"], req.media_type, req.aspect_ratio, req.prompt.strip(), time.time()),
    )
    cid = cur.lastrowid
    conn.commit()
    conn.close()

    t = threading.Thread(target=run_quick_playground_worker, args=(user["id"], cid, req.image_model), daemon=True)
    t.start()
    return {"ok": True, "creation_id": cid}
