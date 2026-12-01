"""SQLite Database & Multi-User Authentication / Project / Scene CRUD Layer."""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from typing import Dict, Optional


from vforge.core import campaigns as campaign_helpers, paths, research as research_helpers

# Root of all runtime DATA: the workspace (outside the repo) or, in legacy mode, the repo itself. Nothing is created
# at import time; init_db() creates the folders it needs.
PROJECT_ROOT = paths.data_root()
DB_PATH = PROJECT_ROOT / "flow_studio.db"
MEDIA_STORAGE_DIR = PROJECT_ROOT / "studio_storage"


def load_dotenv_file() -> Dict[str, str]:
    """Load key=value pairs from .env into os.environ automatically."""
    env_path = PROJECT_ROOT / ".env"
    loaded: Dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                loaded[k] = v
                if k not in os.environ or not os.environ[k]:
                    os.environ[k] = v
    return loaded


load_dotenv_file()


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


def _migrate_campaigns(conn: sqlite3.Connection, flag_existing_auto: bool = False) -> None:
    """Give every video (`projects` row) a campaign.

    * Existing videos without one get their own single-video campaign (nothing is guessed or merged).
    * A trigger does the same for rows created later by code that does not know about campaigns (the `vf` CLI, plan
      import), so `projects.campaign_id` is never NULL in practice and the render/assemble/CLI code needs no change.
    * Those campaigns are flagged `auto = 1` (nobody chose them): moving their only video elsewhere deletes them.
      `flag_existing_auto` (first run after the `auto` column was added) flags the ones made before the column existed:
      one video, same title, no notes, created at the very same instant as the video.
    Idempotent: safe to run on every start.
    """
    cur = conn.cursor()
    for row in cur.execute(
        "SELECT id, user_id, title, topic_or_product, created_at, updated_at FROM projects WHERE campaign_id IS NULL"
    ).fetchall():
        c = conn.execute(
            "INSERT INTO campaigns (user_id, title, topic_or_product, created_at, updated_at, auto) VALUES (?, ?, ?, ?, ?, 1)",
            (row["user_id"], row["title"], row["topic_or_product"], row["created_at"], row["updated_at"]),
        )
        conn.execute("UPDATE projects SET campaign_id = ? WHERE id = ?", (c.lastrowid, row["id"]))
    if flag_existing_auto:
        conn.execute(
            """UPDATE campaigns SET auto = 1
               WHERE auto = 0 AND notes = ''
                 AND (SELECT COUNT(*) FROM projects p WHERE p.campaign_id = campaigns.id) = 1
                 AND EXISTS (SELECT 1 FROM projects p WHERE p.campaign_id = campaigns.id
                             AND p.title = campaigns.title AND p.created_at = campaigns.created_at)"""
        )
    cur.executescript("""
    DROP TRIGGER IF EXISTS trg_projects_default_campaign;
    CREATE TRIGGER trg_projects_default_campaign
    AFTER INSERT ON projects
    WHEN NEW.campaign_id IS NULL
    BEGIN
        INSERT INTO campaigns (user_id, title, topic_or_product, created_at, updated_at, auto)
        VALUES (NEW.user_id, NEW.title, NEW.topic_or_product, NEW.created_at, NEW.updated_at, 1);
        UPDATE projects SET campaign_id = last_insert_rowid() WHERE id = NEW.id;
    END;
    CREATE INDEX IF NOT EXISTS idx_projects_campaign ON projects(campaign_id);
    """)
    conn.commit()
    campaign_helpers.backfill_slugs(conn)  # rows made by the trigger / older versions have no slug yet


def init_db() -> None:
    """Create tables and seed default multi-user accounts + existing projects."""
    paths.require_workspace()
    MEDIA_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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

    CREATE TABLE IF NOT EXISTS campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        topic_or_product TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        slug TEXT NOT NULL DEFAULT '',
        auto INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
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

    -- Research phase of a video: live status per step + activity feed (see vforge/core/research.py)
    CREATE TABLE IF NOT EXISTS research_steps (
        project_id INTEGER NOT NULL,
        step_key TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        note TEXT NOT NULL DEFAULT '',
        started_at REAL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (project_id, step_key),
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS campaign_flow_projects (
        campaign_id INTEGER NOT NULL,
        account_id INTEGER NOT NULL,
        project_url TEXT NOT NULL,
        project_title TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        PRIMARY KEY (campaign_id, account_id),
        FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS edit_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        note TEXT NOT NULL DEFAULT '',
        requested_by TEXT NOT NULL DEFAULT '',
        agent TEXT NOT NULL DEFAULT '',
        result_note TEXT NOT NULL DEFAULT '',
        brief_relpath TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        claimed_at REAL,
        finished_at REAL,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS research_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        step_key TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT '',
        message TEXT NOT NULL,
        created_at REAL NOT NULL,
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_research_events_project ON research_events(project_id, id);
    """)

    had_auto_column = any(r[1] == "auto" for r in cur.execute("PRAGMA table_info(campaigns)").fetchall())

    # Safe column migrations for v2.1 (Speed Multiplier 1.5x-1.6x + Reference Video Keyframe Deconstruction)
    for alter_sql in [
        "ALTER TABLE projects ADD COLUMN speed_multiplier REAL NOT NULL DEFAULT 1.55;",
        "ALTER TABLE projects ADD COLUMN ref_video_url TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN ref_keyframe_relpath TEXT NOT NULL DEFAULT '';",
        # v2.2: one persistent Chrome profile per Google Flow account (empty = derive `chrome_flow_profile[_<id>]`)
        "ALTER TABLE flow_accounts ADD COLUMN profile_dir TEXT NOT NULL DEFAULT '';",
        # v2.3: campaign -> video hierarchy. A `projects` row is ONE final video; `campaign_id` groups the videos of a campaign.
        "ALTER TABLE projects ADD COLUMN campaign_id INTEGER REFERENCES campaigns(id) ON DELETE CASCADE;",
        # v2.4: human handle of a campaign for the `vf campaign ...` commands
        "ALTER TABLE campaigns ADD COLUMN slug TEXT NOT NULL DEFAULT '';",
        # v2.5: 1 = made automatically for a video nobody put in a campaign (deleted when its only video moves away)
        "ALTER TABLE campaigns ADD COLUMN auto INTEGER NOT NULL DEFAULT 0;",
        # v2.6: folder name `projects/<slug>/` of a video made with `vf` (research content is read from there)
        "ALTER TABLE projects ADD COLUMN slug TEXT NOT NULL DEFAULT '';",
        # v2.7: video model per scene (`auto` = by key_scene) and the premium "key scene" flag; `video_model_used` = what Flow really rendered with
        "ALTER TABLE scenes ADD COLUMN video_model TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN key_scene INTEGER NOT NULL DEFAULT 0;",
        "ALTER TABLE scenes ADD COLUMN key_reason TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN video_model_used TEXT NOT NULL DEFAULT '';",
        # v2.8: per-scene image model (`Nano Banana Pro` / `Nano Banana 2.1`) and Start->End `frames` input mode for hard physical scenes
        "ALTER TABLE scenes ADD COLUMN image_model TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN image_model_used TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN video_input_mode TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN start_frame_relpath TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN end_frame_relpath TEXT NOT NULL DEFAULT '';",
        "ALTER TABLE scenes ADD COLUMN end_image_prompt TEXT NOT NULL DEFAULT '';",
    ]:
        try:
            cur.execute(alter_sql)
            conn.commit()
        except Exception:
            pass

    _migrate_campaigns(conn, flag_existing_auto=not had_auto_column)
    research_helpers.backfill_project_slugs(conn, PROJECT_ROOT)

    # Seed default users if empty
    user_count = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    now = time.time()
    if user_count == 0:
        # No built-in default passwords: take it from VF_ADMIN_PASSWORD, otherwise generate one and store it in a
        # file next to the DB (never printed).
        admin_pwd = (os.environ.get("VF_ADMIN_PASSWORD") or "").strip()
        generated = not admin_pwd
        if generated:
            admin_pwd = secrets.token_urlsafe(12)
        ph, salt = hash_password(admin_pwd)
        cur.execute(
            "INSERT INTO users (username, display_name, role, password_hash, salt, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("admin", "Quản Trị Viên (Admin)", "admin", ph, salt, now),
        )
        conn.commit()
        if generated:
            pwd_file = DB_PATH.parent / ".initial_admin_password"
            pwd_file.write_text(admin_pwd + "\n", encoding="utf-8")
            print(f"[studio] Đã tạo tài khoản `admin`. Mật khẩu ban đầu nằm trong file: {pwd_file} (hãy đổi/xoá sau khi đăng nhập).")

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
            from vforge.flow.common import parse_cookies_any_format
            _, pw_list = parse_cookies_any_format(raw_cookies)
            c_count = len(pw_list)
        default_flow_url = os.environ.get("FLOW_PROJECT_URL") or "https://flow.google.com/u/0/project/YOUR_PROJECT_ID"
        cur.execute(
            """INSERT INTO flow_accounts
               (owner_user_id, label, project_url, cookies_raw, cookie_count, is_shared, headless, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                admin_id,
                "Google Flow ULTRA #1 (Tài khoản chung Team)",
                default_flow_url,
                raw_cookies,
                c_count,
                1,
                1,
                "active" if c_count > 0 else "empty",
                now,
            ),
        )
        conn.commit()

    conn.close()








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
