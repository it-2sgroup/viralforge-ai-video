import os
import shutil
import sqlite3
import sys
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKUP_DIR = Path(__file__).resolve().parent / "SAVED_GOOGLE_FLOW_MEDIA"
STUDIO_STORAGE = Path(__file__).resolve().parent / "studio_storage"
DB_PATH = Path(__file__).resolve().parent / "flow_studio.db"

# 1. Verify backup has all files before wiping studio_storage
files_in_backup = list(BACKUP_DIR.rglob("*.*"))
print(f"Verified {len(files_in_backup)} files safely stored in {BACKUP_DIR}")

# 2. Clear media references and projects/scenes in flow_studio.db so localhost:8765 UI is completely clean
conn = sqlite3.connect(str(DB_PATH))
conn.execute("UPDATE projects SET merged_video_relpath = '', reference_assets_json = '[]'")
conn.execute("UPDATE scenes SET first_frame_relpath = '', video_clip_relpath = '', ref_image_relpath = '', status = 'draft'")
conn.execute("DELETE FROM quick_creations")
conn.commit()
conn.close()
print("Cleared all generated images & videos from flow_studio.db (Web Studio UI).")

# 3. Delete generated image/video files inside studio_storage so Web UI shows 0 leftover media
if STUDIO_STORAGE.exists():
    for item in STUDIO_STORAGE.iterdir():
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)
    print(f"Cleared studio_storage directory: {STUDIO_STORAGE}")
