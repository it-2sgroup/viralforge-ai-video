"""
Prepare or reset the 9-scene 37.5s (1.55x) TikTok Clone SAIZA MAX-KLEEN ULTRA project
with Fixed Model & Character/Environment/Product Continuity Lock ([CONSISTENCY LOCK])
and repo-native reference images (work_saiza_max_kleen_30s/*.png, reference/saiza_ref_2_dissolve.jpg).
Works on a fresh clone of the repository or any existing flow_studio.db!
"""
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from flow_studio_app.database import init_db, load_dotenv_file, _seed_tiktok_clone_9_scenes_project


def main() -> None:
    load_dotenv_file()
    init_db()

    conn = sqlite3.connect(str(PROJECT_ROOT / "flow_studio.db"))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    row = cur.execute(
        "SELECT id, title FROM projects WHERE video_genre = 'viral-url-clone' OR title LIKE '%CLONE MẪU TIKTOK%' ORDER BY id DESC LIMIT 1"
    ).fetchone()

    if row:
        pid = row["id"]
        print(f"✅ Found existing 9-scene TikTok Clone project #{pid}: {row['title']}")
    else:
        pid = _seed_tiktok_clone_9_scenes_project(cur, user_id=1)
        conn.commit()
        print(f"✨ Created new 9-scene TikTok Clone project #{pid}")

    # Copy reference product images from repo folders into studio_storage/proj_<pid>/
    proj_dir = PROJECT_ROOT / "studio_storage" / f"proj_{pid}"
    proj_dir.mkdir(parents=True, exist_ok=True)

    repo_refs = [
        (PROJECT_ROOT / "work_saiza_max_kleen_30s" / "saiza_pouch_ref.png", proj_dir / "saiza_pouch_ref.png"),
        (PROJECT_ROOT / "work_saiza_max_kleen_30s" / "saiza_sheets_ref.png", proj_dir / "saiza_sheets_ref.png"),
        (PROJECT_ROOT / "reference" / "saiza_ref_2_dissolve.jpg", proj_dir / "saiza_ref_2_dissolve.jpg"),
    ]
    restored_rels = []
    for src, dst in repo_refs:
        if src.exists():
            shutil.copy2(src, dst)
            restored_rels.append(dst.relative_to(PROJECT_ROOT).as_posix())
            print(f"  📎 Staged reference image: {dst.relative_to(PROJECT_ROOT).as_posix()}")

    if restored_rels:
        cur.execute(
            "UPDATE projects SET reference_assets_json = ?, speed_multiplier = 1.55, updated_at = ? WHERE id = ?",
            (json.dumps(restored_rels, ensure_ascii=False), time.time(), pid),
        )
        conn.commit()

    # Auto-link existing generated clips & voiced master video if present in studio_storage/proj_<pid>/
    scs = cur.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order ASC", (pid,)).fetchall()
    for sc in scs:
        sid, od = sc["id"], sc["scene_order"]
        old_clip = proj_dir / f"scene_{25 + od}_clip.mp4"
        new_clip = proj_dir / f"scene_{sid}_clip.mp4"
        if old_clip.exists() and not new_clip.exists():
            shutil.copy2(old_clip, new_clip)
        old_ff = proj_dir / f"scene_{25 + od}_first_frame.jpg"
        new_ff = proj_dir / f"scene_{sid}_first_frame.jpg"
        if old_ff.exists() and not new_ff.exists():
            shutil.copy2(old_ff, new_ff)

        kf_rel = f"studio_storage/viral_refs/tiktok_sample_1/keyframes/keyframe_{od:02d}.jpg"
        has_kf = (PROJECT_ROOT / kf_rel).exists()
        if new_clip.exists() and new_ff.exists():
            cur.execute(
                """UPDATE scenes
                   SET first_frame_relpath = ?, video_clip_relpath = ?, ref_keyframe_relpath = ?,
                       status = 'completed', updated_at = ?
                   WHERE id = ?""",
                (
                    f"studio_storage/proj_{pid}/scene_{sid}_first_frame.jpg",
                    f"studio_storage/proj_{pid}/scene_{sid}_clip.mp4",
                    kf_rel if has_kf else "",
                    time.time(),
                    sid,
                ),
            )
    merged_mp4 = proj_dir / "merged_master.mp4"
    if merged_mp4.exists():
        cur.execute(
            "UPDATE projects SET merged_video_relpath = ?, updated_at = ? WHERE id = ?",
            (f"studio_storage/proj_{pid}/merged_master.mp4", time.time(), pid),
        )
    conn.commit()
    conn.close()
    print(f"🎉 Project #{pid} is ready with Fixed Model & Continuity Lock across all 9 scenes.")


if __name__ == "__main__":
    main()
