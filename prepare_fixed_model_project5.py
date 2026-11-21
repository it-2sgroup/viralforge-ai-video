"""
Prepare Project #5 for the new Locked-Model & Locked-Subject/Product/Character Continuity run:
1. Restore reference product images (saiza_pouch_ref.png, saiza_sheets_ref.png, saiza_ref_2_dissolve.jpg)
   and the 9 TikTok sample keyframes into studio_storage/proj_5/ so the Web Studio UI has all references ready.
2. Upgrade all 9 scenes' Image Prompts and Video Prompts with a strict FIXED MODEL & CHARACTER/ENVIRONMENT
   CONTINUITY LOCK so the exact same character, hands, outfit, living room, oval mop bucket, and SAIZA MAX-KLEEN ULTRA
   product stay 100% consistent across every single scene (Scene 01 -> Scene 09).
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
BACKUP_RUN2 = PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "Lan_2_Video_37s_9_Canh_SAIZA"
PROJ5_DIR = PROJECT_ROOT / "studio_storage" / "proj_5"
KEYFRAMES_DIR = PROJECT_ROOT / "studio_storage" / "viral_refs" / "tiktok_sample_1" / "keyframes"

PROJ5_DIR.mkdir(parents=True, exist_ok=True)
KEYFRAMES_DIR.mkdir(parents=True, exist_ok=True)

# 1. Copy reference product images back into proj_5
ref_files = ["saiza_pouch_ref.png", "saiza_sheets_ref.png", "saiza_ref_2_dissolve.jpg"]
restored_refs = []
for rf in ref_files:
    src = BACKUP_RUN2 / rf
    dst = PROJ5_DIR / rf
    if src.exists():
        shutil.copy2(src, dst)
        restored_refs.append(dst.relative_to(PROJECT_ROOT).as_posix())
        print(f"Restored reference image: {dst}")

# 2. Re-extract the 9 golden keyframes from the downloaded TikTok sample video if present
tiktok_vids = list((PROJECT_ROOT / "input_videos").glob("*7678194550904573192*.mp4"))
timestamps = [1.5, 6.4, 7.8, 10.5, 17.0, 25.0, 32.0, 41.5, 46.0]
if tiktok_vids:
    vid_path = tiktok_vids[0]
    for idx, ts in enumerate(timestamps, start=1):
        kf_out = KEYFRAMES_DIR / f"keyframe_{idx:02d}.jpg"
        if not kf_out.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(ts), "-i", str(vid_path), "-frames:v", "1", "-q:v", "2", str(kf_out)],
                capture_output=True,
            )
    print(f"Restored 9 sample keyframes in {KEYFRAMES_DIR}")

# 3. Define the Fixed Continuity Anchor & per-scene prompts + reference image assignment
FIXED_CONTINUITY_LOCK = (
    "[CONSISTENCY LOCK: Same 28-year-old Vietnamese woman with fair skin, tied-back dark hair, "
    "wearing matching dark-navy short-sleeve home loungewear, barefoot; same spacious sunlit Vietnamese living room "
    "with 80x80cm mirror-glossy white marble-veined porcelain floor tiles bordered by a black tile strip, "
    "4-panel glass-and-iron front door, blue-and-white striped curtains, and the same elongated oval white-and-gray plastic mop bucket; "
    "same horizontal light-blue-and-white SAIZA MAX-KLEEN ULTRA resealable zip pouch with pink camellia & blue cornflower flowers and sky-blue rectangular paper sheets] "
)

SCENES_UPDATE = [
    (
        1,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Wide low-angle 9:16 vertical shot inside the bright Vietnamese living room: the large glossy white marble-veined porcelain floor tiles with a black border strip shine like a crystal mirror reflecting the 4-panel glass front door and sunny courtyard outside as the same 28-year-old Vietnamese woman in dark-navy home loungewear walks barefoot across the gleaming tiles.",
        FIXED_CONTINUITY_LOCK
        + "Wide low-angle 9:16 vertical video in the same bright Vietnamese living room: the mirror-glossy white porcelain tile floor with a black border strip reflects the open 4-panel glass front door while the same Vietnamese woman in dark-navy loungewear walks barefoot smoothly across the gleaming floor. Camera pushes in gently.",
    ),
    (
        2,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV 9:16 vertical shot looking down at the same elongated oval white-and-gray plastic mop bucket filled with clear water on the white porcelain tile floor: the same woman's fair-skinned hands hold the exact reference wide light-blue-and-white resealable zip pouch of SAIZA MAX-KLEEN ULTRA floor cleaning sheets above the bucket and open the top zip seal.",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV 9:16 vertical video above the same oval white-and-gray mop bucket of clear water on the white tile floor: the same woman's hands hold the light-blue SAIZA MAX-KLEEN ULTRA resealable pouch clearly toward the camera and pull open the top zip seal to reveal the sky-blue sheets inside.",
    ),
    (
        3,
        "studio_storage/proj_5/saiza_sheets_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV close-up 9:16 vertical shot above the same oval white-and-gray water bucket on the white tile floor: the same woman's hands hold and fan out a thick stack of 30 rectangular vibrant sky-blue dissolvable floor cleaning sheets like a fan of cards under bright natural indoor daylight.",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV 9:16 vertical video above the same oval white-and-gray water bucket on the white tile floor: the same woman's clean hands fan out the stack of 30 rectangular sky-blue dissolvable floor cleaning sheets to showcase their thin paper-like texture.",
    ),
    (
        4,
        "studio_storage/proj_5/saiza_ref_2_dissolve.jpg",
        FIXED_CONTINUITY_LOCK
        + "Top-down close-up 9:16 vertical shot of the same elongated oval white-and-gray plastic mop bucket filled with clear water on the white tile floor: the same woman's hand drops one rectangular sky-blue dissolvable floor cleaning sheet onto the water surface, and it rapidly dissolves into a clear pale-blue fragrant solution within 5 seconds.",
        FIXED_CONTINUITY_LOCK
        + "Top-down close-up 9:16 vertical video looking straight into the same oval white-and-gray mop bucket of clear water: the same woman's hand drops one rectangular sky-blue cleaning sheet onto the water; the blue sheet immediately softens and dissolves completely into the water, turning it a clean pale-blue tint.",
    ),
    (
        5,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Wide low-angle 9:16 vertical shot inside the same sunlit Vietnamese living room with blue-and-white striped curtains and the 4-panel glass door in the background: the same woman in dark-navy loungewear pushes a long-handled flat rectangular white microfiber mop effortlessly across the mirror-glossy white porcelain floor tiles.",
        FIXED_CONTINUITY_LOCK
        + "Wide low-angle 9:16 vertical video in the same sunlit Vietnamese living room with striped curtains and 4-panel glass doors: the same woman in dark-navy loungewear pushes the long-handled flat rectangular white mop smoothly back and forth across the gleaming mirror-bright white porcelain tile floor.",
    ),
    (
        6,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV 9:16 vertical shot above the same oval white-and-gray mop bucket on the white tile floor: the same woman's hands open the light-blue SAIZA MAX-KLEEN ULTRA resealable pouch and neatly pull out a single rectangular sky-blue floor cleaning sheet.",
        FIXED_CONTINUITY_LOCK
        + "Top-down POV 9:16 vertical video above the same oval white-and-gray mop bucket: one hand holds the open light-blue SAIZA MAX-KLEEN ULTRA pouch while the other hand smoothly pulls out one rectangular sky-blue cleaning sheet.",
    ),
    (
        7,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Wide 9:16 vertical shot in the same bright Vietnamese living room with glossy white porcelain tiles and a black border tile strip: the same woman in dark-navy loungewear walks barefoot comfortably across the mirror-bright tile floor while gliding the flat white microfiber mop in a single effortless pass.",
        FIXED_CONTINUITY_LOCK
        + "Wide 9:16 vertical video in the same bright Vietnamese living room: the same woman in dark-navy home loungewear walks barefoot comfortably on the mirror-glossy white porcelain floor tiles while gliding the flat white microfiber mop smoothly forward in one pass.",
    ),
    (
        8,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Close-up top-down POV 9:16 vertical hero shot above the same oval white-and-gray water bucket on the white tile floor: the same woman's hands hold the exact reference light-blue-and-white SAIZA MAX-KLEEN ULTRA resealable pouch front-facing to the camera, showing the pink camellia, blue cornflower flowers, and 30 TỜ badge clearly.",
        FIXED_CONTINUITY_LOCK
        + "Close-up top-down POV 9:16 vertical video above the same oval white-and-gray water bucket: the same woman's hands hold the light-blue SAIZA MAX-KLEEN ULTRA 30-sheet pouch clearly in focus, tilting it slightly under natural daylight.",
    ),
    (
        9,
        "studio_storage/proj_5/saiza_pouch_ref.png",
        FIXED_CONTINUITY_LOCK
        + "Wide high-angle 9:16 vertical lifestyle shot in the same sunlit Vietnamese living room with mirror-glossy white porcelain floor tiles and open 4-panel glass front doors: the same woman in dark-navy loungewear lies happily on the spotless gleaming white tile floor playing with a cute small black cat.",
        FIXED_CONTINUITY_LOCK
        + "Wide high-angle 9:16 vertical video in the same sunlit Vietnamese living room: the same woman in dark-navy loungewear lies comfortably on the mirror-glossy white porcelain tile floor, playfully petting a small black cat on the spotless floor while sunlight reflects off the tiles.",
    ),
]

conn = sqlite3.connect(str(PROJECT_ROOT / "flow_studio.db"))
conn.execute(
    "UPDATE projects SET reference_assets_json = ?, speed_multiplier = 1.55, updated_at = ? WHERE id = 5",
    (json.dumps(restored_refs, ensure_ascii=False), time.time()),
)

for order, ref_rel, img_p, vid_p in SCENES_UPDATE:
    conn.execute(
        """UPDATE scenes
           SET ref_image_relpath = ?, image_prompt = ?, video_prompt = ?,
               first_frame_relpath = '', video_clip_relpath = '', status = 'draft', updated_at = ?
           WHERE project_id = 5 AND scene_order = ?""",
        (ref_rel, img_p, vid_p, time.time(), order),
    )

conn.commit()
conn.close()
print("Updated all 9 scenes in Project #5 with Fixed Continuity Lock and reference product attachments.")
