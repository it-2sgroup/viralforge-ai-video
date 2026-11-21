"""
CLI & Library tool to generate Expressive ElevenLabs v3 Voiceovers
(with rich emotional audio tags: [excited gasp], [exclaims], [chuckles], [shouting],
[sighs], [laughs], [giggles], [cheerfully]) for any Project in flow_studio.db
(defaults to the latest 9-scene TikTok Clone SAIZA project if --project-id is omitted),
fit each voiceover track to its exact scene duration, and mux the expressive voiceover
into all scene clips and the final merged_master.mp4.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from flow_studio_app.database import init_db, load_dotenv_file
from flow_studio_app.flow_worker import run_elevenlabs_voice_worker


def main() -> None:
    load_dotenv_file()
    init_db()

    parser = argparse.ArgumentParser(description="Generate ElevenLabs v3 expressive voiceover and mux into project video.")
    parser.add_argument("--project-id", type=int, default=0, help="Project ID in flow_studio.db (0 = auto-select latest project)")
    parser.add_argument("--api-key", type=str, default="", help="Optional ElevenLabs API key override (defaults to .env ELEVENLABS_API_KEY)")
    parser.add_argument("--voice-id", type=str, default="", help="Optional ElevenLabs Voice ID override")
    args = parser.parse_args()

    conn = sqlite3.connect(str(PROJECT_ROOT / "flow_studio.db"))
    if args.project_id > 0:
        row = conn.execute("SELECT id, title FROM projects WHERE id = ?", (args.project_id,)).fetchone()
    else:
        row = conn.execute("SELECT id, title FROM projects ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()

    if not row:
        print("❌ Không tìm thấy dự án nào trong flow_studio.db")
        sys.exit(1)

    pid, ptitle = row[0], row[1]
    print(f"🎙️ Đang tạo Giọng Đọc Biểu Cảm ElevenLabs v3 cho Dự án #{pid}: {ptitle}")
    run_elevenlabs_voice_worker(
        user_id=1,
        project_id=pid,
        api_key_override=args.api_key,
        voice_id_override=args.voice_id,
    )


if __name__ == "__main__":
    main()
