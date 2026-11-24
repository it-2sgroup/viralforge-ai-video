"""SQLite Database & Multi-User Authentication / Project / Scene CRUD Layer."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


from . import paths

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
        # v2.2: one persistent Chrome profile per Google Flow account (empty = derive `chrome_flow_profile[_<id>]`)
        "ALTER TABLE flow_accounts ADD COLUMN profile_dir TEXT NOT NULL DEFAULT '';",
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
            from viral_cloner.flow_generator import parse_cookies_any_format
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

    # 3. Seed the 9-scene TikTok Clone SAIZA 37.5s (1.55x) Locked-Model & Expressive ElevenLabs v3 Project
    _seed_tiktok_clone_9_scenes_project(cur, admin_id)

    conn.commit()


def _seed_tiktok_clone_9_scenes_project(cur: sqlite3.Cursor, user_id: int) -> int:
    """Seed the 9-scene 37.5s 1.55x SAIZA TikTok clone project with Fixed Continuity Lock and ElevenLabs v3 expressive tags."""
    now = time.time()
    ref_assets = []
    for cand in (
        "work_saiza_max_kleen_30s/saiza_pouch_ref.png",
        "work_saiza_max_kleen_30s/saiza_sheets_ref.png",
        "reference/saiza_ref_2_dissolve.jpg",
    ):
        if (PROJECT_ROOT / cand).exists():
            ref_assets.append(cand)

    style_bible = {
        "product_anchor": "a rectangular sky-blue dissolvable floor cleaning sheet (11cm x 15cm, matte porous paper-like texture) and a wide horizontal light-blue-and-white resealable zip pouch printed with SAIZA MAX-KLEEN ULTRA navy logo with pink outline, pink camellia and blue cornflower flowers, and a 30 TỜ pink badge",
        "environment_anchor": "a spacious bright Vietnamese living room with large 80x80cm glossy white marble-veined porcelain floor tiles, a black border tile strip, a 4-panel glass-and-iron front door opening to a sunny courtyard, blue-and-white striped curtains, and an elongated oval white-and-gray plastic mop bucket",
        "character_anchor": "Same 28-year-old Vietnamese woman with fair skin, tied-back dark hair, wearing matching dark-navy short-sleeve home loungewear, walking barefoot comfortably on the mirror-glossy tile floor",
        "camera_style": "9:16 vertical TikTok UGC review video aesthetic, iPhone 16 Pro 4K 60fps, bright natural daylight reflecting like a mirror on the glossy white porcelain floor tiles, playback speed 1.55x",
    }

    cur.execute(
        """INSERT INTO projects
           (user_id, title, video_genre, aspect_ratio, target_duration, topic_or_product,
            style_bible_json, reference_assets_json, merged_video_relpath, speed_multiplier, ref_video_url, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 1.55, 'https://vt.tiktok.com/ZSpE2Qhup/', ?, ?)""",
        (
            user_id,
            "🔥 [CLONE MẪU TIKTOK 37.5s · 1.55x] SAIZA MAX-KLEEN ULTRA (@loanbinhthuan1 - 9 Cảnh Keyframe + Ảnh Sản Phẩm)",
            "viral-url-clone",
            "9:16",
            37.5,
            "Miếng Lau Sàn Hòa Tan SAIZA MAX-KLEEN ULTRA (30 tờ)",
            json.dumps(style_bible, ensure_ascii=False),
            json.dumps(ref_assets, ensure_ascii=False),
            now,
            now,
        ),
    )
    project_id = cur.lastrowid

    lock = (
        "[CONSISTENCY LOCK: Same 28-year-old Vietnamese woman with fair skin, tied-back dark hair, "
        "wearing matching dark-navy short-sleeve home loungewear, barefoot; same spacious sunlit Vietnamese living room "
        "with 80x80cm mirror-glossy white marble-veined porcelain floor tiles bordered by a black tile strip, "
        "4-panel glass-and-iron front door, blue-and-white striped curtains, and the same elongated oval white-and-gray plastic mop bucket; "
        "same horizontal light-blue-and-white SAIZA MAX-KLEEN ULTRA resealable zip pouch with pink camellia & blue cornflower flowers and sky-blue rectangular paper sheets] "
    )

    pouch_ref = "work_saiza_max_kleen_30s/saiza_pouch_ref.png" if (PROJECT_ROOT / "work_saiza_max_kleen_30s/saiza_pouch_ref.png").exists() else ""
    sheets_ref = "work_saiza_max_kleen_30s/saiza_sheets_ref.png" if (PROJECT_ROOT / "work_saiza_max_kleen_30s/saiza_sheets_ref.png").exists() else pouch_ref
    dissolve_ref = "reference/saiza_ref_2_dissolve.jpg" if (PROJECT_ROOT / "reference/saiza_ref_2_dissolve.jpg").exists() else pouch_ref

    scenes_data = [
        (1, "HOOK-MIRROR-FLOOR", 4.0, "WIDE LOW-ANGLE", "push 1.00>1.12",
         "[Khung mẫu 0.0s-5.8s] Góc rộng phòng khách gạch men trắng vân mây có đường viền gạch đen bóng loáng như soi gương, phản chiếu cửa chính 4 cánh và rèm cửa; bước chân trần đi qua sàn bóng",
         "[excited gasp] [exclaims] Đâu phải tự nhiên mà nhà ba ngày chưa lau, sàn vẫn bóng loáng như soi gương cỡ này đâu!",
         "SÀN BÓNG NHƯ SOI GƯƠNG ✨", pouch_ref,
         lock + "Wide low-angle 9:16 vertical shot inside the bright Vietnamese living room: the large glossy white marble-veined porcelain floor tiles with a black border strip shine like a crystal mirror reflecting the 4-panel glass front door and sunny courtyard outside as the same 28-year-old Vietnamese woman in dark-navy home loungewear walks barefoot across the gleaming tiles.",
         lock + "Wide low-angle 9:16 vertical video in the same bright Vietnamese living room: the mirror-glossy white porcelain tile floor with a black border strip reflects the open 4-panel glass front door while the same Vietnamese woman in dark-navy loungewear walks barefoot smoothly across the gleaming floor. Camera pushes in gently."),
        (2, "PRODUCT-POUCH-REVEAL", 4.0, "TOP-DOWN POV", "push 1.00>1.10",
         "[Khung mẫu 5.9s-7.3s] Góc POV nhìn thẳng xuống chậu nước bầu dục dài màu trắng-xám: hai tay giơ túi zip ngang SAIZA MAX-KLEEN ULTRA (30 tờ) và mở miệng túi zip",
         "[chuckles] Thay vì vác chai lọ lỉnh kỉnh, [excitedly] tôi chuyển qua giấy lau sàn hòa tan SAIZA này nè!",
         "GIẤY LAU SÀN HÒA TAN SAIZA 💙", pouch_ref,
         lock + "Top-down POV 9:16 vertical shot looking down at the same elongated oval white-and-gray plastic mop bucket filled with clear water on the white porcelain tile floor: the same woman's fair-skinned hands hold the exact reference wide light-blue-and-white resealable zip pouch of SAIZA MAX-KLEEN ULTRA floor cleaning sheets above the bucket and open the top zip seal.",
         lock + "Top-down POV 9:16 vertical video above the same oval white-and-gray mop bucket of clear water on the white tile floor: the same woman's hands hold the light-blue SAIZA MAX-KLEEN ULTRA resealable pouch clearly toward the camera and pull open the top zip seal to reveal the sky-blue sheets inside."),
        (3, "FAN-30-BLUE-SHEETS", 4.0, "TOP-DOWN CLOSE-UP", "hold 1.05",
         "[Khung mẫu 7.3s-8.5s] Góc POV nhìn xuống chậu nước bầu dục trắng-xám: hai bàn tay cầm cả xấp 30 miếng giấy lau sàn màu xanh dương tươi xòe rộng ra như xấp bài",
         "[cheerfully] Một túi có tận ba mươi tờ mỏng gọn, [chuckles] mỗi lần lau chỉ rút đúng một tờ thôi!",
         "1 TÚI = 30 TỜ TIẾT KIỆM 📄", sheets_ref,
         lock + "Top-down POV close-up 9:16 vertical shot above the same oval white-and-gray water bucket on the white tile floor: the same woman's hands hold and fan out a thick stack of 30 rectangular vibrant sky-blue dissolvable floor cleaning sheets like a fan of cards under bright natural indoor daylight.",
         lock + "Top-down POV 9:16 vertical video above the same oval white-and-gray water bucket on the white tile floor: the same woman's clean hands fan out the stack of 30 rectangular sky-blue dissolvable floor cleaning sheets to showcase their thin paper-like texture."),
        (4, "DISSOLVE-IN-5-SEC", 4.5, "MACRO TOP-DOWN", "push 1.00>1.15",
         "[Khung mẫu 8.5s-14.1s] Góc POV nhìn thẳng vào lòng chậu nước bầu dục trắng-xám: thả 1 tờ giấy màu xanh dương vào mặt nước trong suốt -> tờ giấy tự tan hoàn toàn trong 5 giây",
         "[excited gasp] Thả vô nước là tự tan sạch trong năm giây! [exclaims] Hương hoa tỏa ra thơm ngát cả phòng luôn!",
         "HÒA TAN TRONG 5 GIÂY ⏱️", dissolve_ref,
         lock + "Top-down close-up 9:16 vertical shot of the same elongated oval white-and-gray plastic mop bucket filled with clear water on the white tile floor: the same woman's hand drops one rectangular sky-blue dissolvable floor cleaning sheet onto the water surface, and it rapidly dissolves into a clear pale-blue fragrant solution within 5 seconds.",
         lock + "Top-down close-up 9:16 vertical video looking straight into the same oval white-and-gray mop bucket of clear water: the same woman's hand drops one rectangular sky-blue cleaning sheet onto the water; the blue sheet immediately softens and dissolves completely into the water, turning it a clean pale-blue tint."),
        (5, "WIDE-FLAT-MOP-GLIDE", 4.5, "WIDE LIVING ROOM", "pan L>R",
         "[Khung mẫu 14.1s-21.8s] Góc rộng phòng khách có rèm sọc xanh trắng và cửa chính 4 cánh: đẩy cây lau sàn bàn phẳng cán dài lướt nhẹ nhàng trên nền gạch men trắng bóng loáng",
         "[cheerfully] Đẩy nhẹ một đường là sàn vừa sạch, vừa thơm, [chuckles] khô ráo ngay không lo trơn trượt!",
         "SẠCH BÓNG · KHÔ NHANH · THƠM NGÁT 🌸", pouch_ref,
         lock + "Wide low-angle 9:16 vertical shot inside the same sunlit Vietnamese living room with blue-and-white striped curtains and the 4-panel glass door in the background: the same woman in dark-navy loungewear pushes a long-handled flat rectangular white microfiber mop effortlessly across the mirror-glossy white porcelain floor tiles.",
         lock + "Wide low-angle 9:16 vertical video in the same sunlit Vietnamese living room with striped curtains and 4-panel glass doors: the same woman in dark-navy loungewear pushes the long-handled flat rectangular white mop smoothly back and forth across the gleaming mirror-bright white porcelain tile floor."),
        (6, "PULL-1-SHEET-FROM-ZIP", 4.0, "TOP-DOWN POV", "push 1.00>1.10",
         "[Khung mẫu 23.6s-27.3s] Góc POV trên chậu nước bầu dục: mở miệng túi zip SAIZA rút nhẹ 1 tờ giấy màu xanh dương ra cực kỳ gọn gàng, không lo đổ quá tay",
         "[sighs] Ngày xưa lau hoài vẫn tanh, [exclaims] giờ xài SAIZA hai ba ngày mới phải lau một lần!",
         "RÚT 1 TỜ GỌN NHẸ · KHÔNG ĐỔ QUÁ TAY 👌", pouch_ref,
         lock + "Top-down POV 9:16 vertical shot above the same oval white-and-gray mop bucket on the white tile floor: the same woman's hands open the light-blue SAIZA MAX-KLEEN ULTRA resealable pouch and neatly pull out a single rectangular sky-blue floor cleaning sheet.",
         lock + "Top-down POV 9:16 vertical video above the same oval white-and-gray mop bucket: one hand holds the open light-blue SAIZA MAX-KLEEN ULTRA pouch while the other hand smoothly pulls out one rectangular sky-blue cleaning sheet."),
        (7, "BAREFOOT-NO-STICKY", 4.5, "LOW-ANGLE TRACKING", "push 1.00>1.12",
         "[Khung mẫu 27.3s-39.5s] Bước chân trần đi êm ái trên mặt gạch trắng viền đen bóng như gương không hề bết rít, đẩy cây lau phẳng nhẹ nhàng đúng 1 lượt sạch bóng",
         "[giggles] Đi chân trần êm ru không hề bết rít! [excitedly] Lướt nhẹ đúng một lượt là sạch bong!",
         "KHÔNG BẾT RÍT · KHÁNG KHUẨN 99% 🛡️", pouch_ref,
         lock + "Wide 9:16 vertical shot in the same bright Vietnamese living room with glossy white porcelain tiles and a black border tile strip: the same woman in dark-navy loungewear walks barefoot comfortably across the mirror-bright tile floor while gliding the flat white microfiber mop in a single effortless pass.",
         lock + "Wide 9:16 vertical video in the same bright Vietnamese living room: the same woman in dark-navy home loungewear walks barefoot comfortably on the mirror-glossy white porcelain floor tiles while gliding the flat white microfiber mop smoothly forward in one pass."),
        (8, "HERO-30-SHEETS-POUCH", 4.0, "CLOSE-UP HERO", "push 1.00>1.08",
         "[Khung mẫu 39.5s-44.1s] Góc POV cận cảnh giơ rõ mặt trước túi zip SAIZA MAX-KLEEN ULTRA (30 tờ) phía trên chậu nước bầu dục trắng-xám",
         "[exclaims] Một túi ba mươi tờ xài cực kỳ tiết kiệm, [chuckles] nhàn tênh cho chị em mình luôn!",
         "SAIZA MAX-KLEEN ULTRA (30 TỜ) 🏆", pouch_ref,
         lock + "Close-up top-down POV 9:16 vertical hero shot above the same oval white-and-gray water bucket on the white tile floor: the same woman's hands hold the exact reference light-blue-and-white SAIZA MAX-KLEEN ULTRA resealable pouch front-facing to the camera, showing the pink camellia, blue cornflower flowers, and 30 TỜ badge clearly.",
         lock + "Close-up top-down POV 9:16 vertical video above the same oval white-and-gray water bucket: the same woman's hands hold the light-blue SAIZA MAX-KLEEN ULTRA 30-sheet pouch clearly in focus, tilting it slightly under natural daylight."),
        (9, "CAT-PLAY-MIRROR-FLOOR", 4.0, "WIDE LIFESTYLE", "hold 1.00",
         "[Khung mẫu 44.1s-48.7s] Góc rộng phòng khách nắng đẹp: nằm dài thoải mái trên sàn gạch men trắng bóng loáng như gương vui đùa cùng chú mèo đen nhỏ + chốt đơn",
         "[laughs] Sàn sạch bóng nằm chơi với mèo luôn nè! [shouting] Bấm giỏ hàng chốt đơn ngay nha!",
         "BẤM GIỎ HÀNG MUA NGAY 🛒", pouch_ref,
         lock + "Wide high-angle 9:16 vertical lifestyle shot in the same sunlit Vietnamese living room with mirror-glossy white porcelain floor tiles and open 4-panel glass front doors: the same woman in dark-navy loungewear lies happily on the spotless gleaming white tile floor playing with a cute small black cat.",
         lock + "Wide high-angle 9:16 vertical video in the same sunlit Vietnamese living room: the same woman in dark-navy loungewear lies comfortably on the mirror-glossy white porcelain tile floor, playfully petting a small black cat on the spotless floor while sunlight reflects off the tiles."),
    ]

    for s_order, phase, dur, framing, cam, desc, vo, ost, ref_rel, img_p, vid_p in scenes_data:
        cur.execute(
            """INSERT INTO scenes
               (project_id, scene_order, phase_label, duration_sec, framing, camera_move,
                transition_type, description_vi, voiceover_vi, on_screen_text,
                image_prompt, video_prompt, ref_image_relpath, first_frame_relpath,
                video_clip_relpath, status, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'pushCut', ?, ?, ?, ?, ?, ?, '', '', 'draft', ?)""",
            (project_id, s_order, phase, dur, framing, cam, desc, vo, ost, img_p, vid_p, ref_rel, now),
        )
    return project_id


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
