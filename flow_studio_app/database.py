"""SQLite Database & Multi-User Authentication / Project / Scene CRUD Layer."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "flow_studio.db"
MEDIA_STORAGE_DIR = PROJECT_ROOT / "studio_storage"
MEDIA_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    if not salt:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return dk.hex(), salt


def verify_password(password: str, password_hash: str, salt: str) -> bool:
    calc_hash, _ = hash_password(password, salt)
    return secrets.compare_digest(calc_hash, password_hash)


def init_db() -> None:
    """Create tables and seed default multi-user accounts + existing projects."""
    conn = get_db()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        display_name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        created_at REAL NOT NULL
    );

    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        created_at REAL NOT NULL,
        expires_at REAL NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS flow_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_user_id INTEGER NOT NULL,
        label TEXT NOT NULL,
        project_url TEXT NOT NULL,
        cookies_raw TEXT NOT NULL,
        cookie_count INTEGER NOT NULL DEFAULT 0,
        is_shared INTEGER NOT NULL DEFAULT 1,
        headless INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'active',
        updated_at REAL NOT NULL,
        FOREIGN KEY (owner_user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        video_genre TEXT NOT NULL DEFAULT 'custom-freeform',
        aspect_ratio TEXT NOT NULL DEFAULT '9:16',
        target_duration REAL NOT NULL DEFAULT 30.0,
        topic_or_product TEXT NOT NULL DEFAULT '',
        style_bible_json TEXT NOT NULL DEFAULT '{}',
        reference_assets_json TEXT NOT NULL DEFAULT '[]',
        merged_video_relpath TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS scenes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        scene_order INTEGER NOT NULL,
        phase_label TEXT NOT NULL DEFAULT 'SCENE',
        duration_sec REAL NOT NULL DEFAULT 3.0,
        framing TEXT NOT NULL DEFAULT 'MEDIUM / POV',
        camera_move TEXT NOT NULL DEFAULT 'push 1.00>1.10',
        transition_type TEXT NOT NULL DEFAULT 'pushCut',
        description_vi TEXT NOT NULL DEFAULT '',
        voiceover_vi TEXT NOT NULL DEFAULT '',
        on_screen_text TEXT NOT NULL DEFAULT '',
        image_prompt TEXT NOT NULL DEFAULT '',
        video_prompt TEXT NOT NULL DEFAULT '',
        ref_image_relpath TEXT NOT NULL DEFAULT '',
        first_frame_relpath TEXT NOT NULL DEFAULT '',
        video_clip_relpath TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'draft',
        updated_at REAL NOT NULL,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS quick_creations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        media_type TEXT NOT NULL,
        aspect_ratio TEXT NOT NULL DEFAULT '9:16',
        prompt TEXT NOT NULL,
        ref_image_relpath TEXT NOT NULL DEFAULT '',
        output_relpath TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        created_at REAL NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    );
    """)

    # Safe column migrations for v2.1 (Speed Multiplier 1.5x-1.6x + Reference Video Keyframe Deconstruction)
    for alter_sql in [
        "ALTER TABLE projects ADD COLUMN speed_multiplier REAL NOT NULL DEFAULT 1.55;",
        "ALTER TABLE projects ADD COLUMN ref_video_url TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN ref_keyframe_relpath TEXT NOT NULL DEFAULT '';",
    ]:
        try:
            cur.execute(alter_sql)
            conn.commit()
        except Exception:
            pass

    # Seed default users if empty
    user_count = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    now = time.time()
    if user_count == 0:
        default_users = [
            ("admin", "Quản Trị Viên (Admin)", "admin", "admin123"),
            ("editor1", "Biên Tập Viên Video #1", "member", "123456"),
            ("creator2", "Sáng Tạo Nội Dung #2", "member", "123456"),
        ]
        for uname, dname, role, pwd in default_users:
            ph, salt = hash_password(pwd)
            cur.execute(
                "INSERT INTO users (username, display_name, role, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (uname, dname, role, ph, salt, now),
            )
        conn.commit()

    # Seed default Google Flow account from flow_cookies.txt if flow_accounts is empty
    acc_count = cur.execute("SELECT COUNT(*) FROM flow_accounts").fetchone()[0]
    admin_row = cur.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
    admin_id = admin_row["id"] if admin_row else 1

    if acc_count == 0:
        cookie_file = PROJECT_ROOT / "flow_cookies.txt"
        raw_cookies = ""
        c_count = 0
        if cookie_file.exists():
            raw_cookies = cookie_file.read_text(encoding="utf-8", errors="ignore")
            from viral_cloner.flow_generator import parse_cookies_any_format
            _, pw_list = parse_cookies_any_format(raw_cookies)
            c_count = len(pw_list)
        cur.execute(
            """INSERT INTO flow_accounts
               (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                admin_id,
                "Google Flow ULTRA #1 (Tài khoản chung Team)",
                "https://flow.google.com/u/3/project/acc2e54a-127e-43cc-a851-2b1ee56e7b91",
                raw_cookies,
                c_count,
                1,
                1,
                "active" if c_count > 0 else "empty",
                now,
            ),
        )
        conn.commit()

    # Import existing projects from disk if projects table is empty
    proj_count = cur.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    if proj_count == 0:
        _seed_existing_projects_into_db(conn, admin_id)

    conn.close()


def _seed_existing_projects_into_db(conn: sqlite3.Connection, admin_id: int) -> None:
    """Import existing SAIZA and PapaCart packs so the user still has their previous work plus full dynamic editing."""
    cur = conn.cursor()
    now = time.time()

    # 1. Import PapaCart 4-scene short AI Reverse Loop project (to show a 4-scene project!)
    papa_json = (
        PROJECT_ROOT
        / "work_papacart_fb_reel"
        / "05_production_packs"
        / "reference-exact-clone"
        / "production_pack.json"
    )
    if papa_json.exists():
        _import_pack_json_to_db(
            cur,
            admin_id,
            papa_json,
            title="Clone Kênh Ngoại PapaCart (4 Cảnh Ngắn 13s - Reverse Loop)",
            genre="ai-reverse-loop",
            work_dir_name="work_papacart_fb_reel",
            motif_name="reference-exact-clone",
        )

    # 2. Import SAIZA MAX-KLEEN ULTRA project
    saiza_json = (
        PROJECT_ROOT
        / "work_saiza_max_kleen_30s"
        / "05_production_packs"
        / "extreme-stain-transformation"
        / "production_pack.json"
    )
    if saiza_json.exists():
        _import_pack_json_to_db(
            cur,
            admin_id,
            saiza_json,
            title="Miếng Lau Sàn Hòa Tan SAIZA MAX-KLEEN ULTRA (Tùy chỉnh tự do)",
            genre="product-demo",
            work_dir_name="work_saiza_max_kleen_30s",
            motif_name="extreme-stain-transformation",
        )

    conn.commit()


def _import_pack_json_to_db(
    cur: sqlite3.Cursor,
    user_id: int,
    pack_json_path: Path,
    title: str,
    genre: str,
    work_dir_name: str,
    motif_name: str,
) -> int:
    now = time.time()
    data = json.loads(pack_json_path.read_text(encoding="utf-8"))
    pack_dir = pack_json_path.parent
    w_dir = PROJECT_ROOT / work_dir_name

    ref_assets = []
    for fn in ("saiza_pouch_ref.png", "saiza_sheets_ref.png", "saiza_max_kleen_product_ref.jpg"):
        if (w_dir / fn).exists():
            ref_assets.append(f"{work_dir_name}/{fn}")

    merged_rel = ""
    if (pack_dir / "preview_merged.mp4").exists():
        merged_rel = f"{work_dir_name}/05_production_packs/{motif_name}/preview_merged.mp4"

    cur.execute(
        """INSERT INTO projects
           (user_id, title, video_genre, aspect_ratio, target_duration, topic_or_product,
            style_bible_json, reference_assets_json, merged_video_relpath, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id,
            title,
            genre,
            "9:16",
            float(data.get("target_duration", 30.0)),
            data.get("product_name_vi", title),
            json.dumps(data.get("visual_anchors", {}), ensure_ascii=False),
            json.dumps(ref_assets, ensure_ascii=False),
            merged_rel,
            now,
            now,
        ),
    )
    project_id = cur.lastrowid

    for s in data.get("shots", []):
        s_num = int(s["shot_number"])
        ff_rel = ""
        for ext in ("jpg", "png"):
            cand = pack_dir / f"shot_{s_num:02d}_first_frame.{ext}"
            if cand.exists():
                ff_rel = f"{work_dir_name}/05_production_packs/{motif_name}/{cand.name}"
                break
        vc_rel = ""
        clip_cand = pack_dir / "clips" / f"shot_{s_num:02d}.mp4"
        if clip_cand.exists() and clip_cand.stat().st_size > 5000:
            vc_rel = f"{work_dir_name}/05_production_packs/{motif_name}/clips/{clip_cand.name}"

        st = "completed" if vc_rel else ("image_ready" if ff_rel else "draft")
        cur.execute(
            """INSERT INTO scenes
               (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
                transition_type, description_vi, voiceover_vi, on_screen_text,
                image_prompt, video_prompt, ref_image_relpath, first_frame_relpath,
                video_clip_relpath, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                s_num,
                s.get("phase", "SCENE"),
                float(s.get("duration", 3.0)),
                s.get("framing", "MEDIUM / POV"),
                s.get("camera", "push 1.00>1.10"),
                s.get("transition", "pushCut"),
                s.get("scene_description_vi", ""),
                s.get("voiceover_vi", ""),
                s.get("on_screen_text_vi", ""),
                s.get("image_prompt_en", "").split("--ar")[0].strip(),
                s.get("video_motion_prompt_en", ""),
                "",
                ff_rel,
                vc_rel,
                st,
                now,
            ),
        )
    return project_id


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    expires = now + 86400 * 30  # 30 days
    conn = get_db()
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token, user_id, now, expires),
    )
    conn.commit()
    conn.close()
    return token


def get_user_by_token(token: str) -> Optional[dict]:
    if not token:
        return None
    conn = get_db()
    row = conn.execute(
        """SELECT u.id, u.username, u.display_name, u.role, u.created_at
           FROM sessions s JOIN users u ON s.user_id = u.id
           WHERE s.token = ? AND s.expires_at > ?""",
        (token, time.time()),
    ).fetchone()
    conn.close()
    return dict(row) if row else None
