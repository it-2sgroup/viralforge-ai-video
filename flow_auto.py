#!/usr/bin/env python3
"""Google Flow (Veo) Automated Video Generator CLI for Viral Cloner Production Packs.

Usage:
  1. Dán cookie tài khoản Google Flow (`https://labs.google/fx/tools/flow`) vào file `d:\\project\\flow_cookies.txt`
  2. Kiểm tra kết nối Cookie & lấy Access Token:
     python flow_auto.py --check
  3. Tạo tự động thử nghiệm Shot #01 của Mô-típ #1 (SAIZA MAX-KLEEN ULTRA):
     python flow_auto.py --shots 1
  4. Tạo tự động toàn bộ 12 cảnh (Shot 01 -> Shot 12):
     python flow_auto.py --all
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from viral_cloner.flow_generator import (
    load_cookies_from_file,
    verify_flow_session,
    GoogleFlowAPIClient,
    run_browser_flow_automation,
)


DEFAULT_COOKIE_FILE = Path(__file__).resolve().parent / "flow_cookies.txt"
DEFAULT_PACK_JSON = (
    Path(__file__).resolve().parent
    / "examples"
    / "saiza_max_kleen_30s"
    / "extreme-stain-transformation"
    / "production_pack.json"
)


def run_auto_generation(
    cookie_file: Path,
    pack_json: Path,
    shots_to_run: Optional[List[int]] = None,
    mode: str = "auto",
    check_only: bool = False,
) -> int:
    print("=" * 76)
    print("🤖 GOOGLE FLOW (VEO) AUTOMATED VIDEO GENERATOR")
    print("=" * 76)

    if not cookie_file.exists():
        print(f"❌ Chưa tìm thấy file cookie: {cookie_file}")
        print("👉 Hãy dán cookie trang https://labs.google/fx/tools/flow vào file flow_cookies.txt.")
        return 1

    simple_cookies, pw_cookies = load_cookies_from_file(cookie_file)
    if not simple_cookies:
        print(f"⚠️ File `{cookie_file.name}` hiện đang trống hoặc chưa có cookie.")
        print("👉 Hãy mở file `d:\\project\\flow_cookies.txt`, dán cookie Google Flow của bạn vào rồi chạy lại!")
        return 1

    print(f"🔑 Đã nạp {len(simple_cookies)} trường cookie từ `{cookie_file.name}`.")
    print("🔍 Đang xác thực phiên đăng nhập với `https://labs.google/fx/api/auth/session` ...")

    sess = verify_flow_session(simple_cookies)
    if sess.get("ok"):
        print(f"   ✅ Đăng nhập thành công!")
        print(f"   👤 Tài khoản : {sess.get('name')} ({sess.get('email')})")
        print(f"   ⏳ Hết hạn   : {sess.get('expires')}")
        has_token = bool(sess.get("access_token"))
        print(f"   🎟️ Bearer Token: {'Đã lấy thành công (ya29...)' if has_token else 'Không có trong JSON session'}")
    else:
        print(f"   ⚠️ Cảnh báo xác thực API session: {sess.get('error')}")

    if check_only:
        return 0 if sess.get("ok") else 1

    if not pack_json.exists():
        print(f"❌ Không tìm thấy file hồ sơ sản xuất: {pack_json}")
        return 1

    pack = json.loads(pack_json.read_text(encoding="utf-8"))
    pack_dir = Path(pack["pack_dir"])
    clips_dir = pack_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    all_shots = pack.get("shots", [])
    target_shots = (
        [s for s in all_shots if int(s["shot_number"]) in shots_to_run]
        if shots_to_run
        else all_shots
    )

    print(f"\n📂 Hồ sơ sản xuất : {pack.get('product_name_vi')} ({pack.get('motif_id')})")
    print(f"🎬 Số cảnh sẽ tạo : {len(target_shots)} cảnh -> lưu vào `{clips_dir}`")

    # Try API Direct Mode first if access_token is present and mode in ('auto', 'api')
    access_token = sess.get("access_token")
    if access_token and mode in ("auto", "api"):
        client = GoogleFlowAPIClient(access_token=access_token, cookies_dict=simple_cookies)
        project_id = None

        for s in target_shots:
            s_num = int(s["shot_number"])
            out_mp4 = clips_dir / f"shot_{s_num:02d}.mp4"
            if out_mp4.exists() and out_mp4.stat().st_size > 10000:
                print(f"\n⏭️ [Shot #{s_num:02d}] Đã có sẵn file `{out_mp4.name}`, bỏ qua.")
                continue

            print(f"\n🚀 [Shot #{s_num:02d} | {s['start']:.2f}s - {s['end']:.2f}s | {s['phase']}]")
            print(f"   📝 Prompt: {s['video_motion_prompt_en'][:95]}...")

            # Check if a First-Frame keyframe image exists for this shot
            first_frame_candidates = [
                pack_dir / f"shot_{s_num:02d}_first_frame.jpg",
                pack_dir / f"shot_{s_num:02d}_first_frame.png",
                pack_dir / f"shot_{s_num:02d}.jpg",
                pack_dir / f"shot_{s_num:02d}.png",
            ]
            start_img_path = next((p for p in first_frame_candidates if p.exists()), None)
            media_id = None
            if start_img_path:
                print(f"   🖼️ Phát hiện ảnh First-Frame `{start_img_path.name}` -> Đang tải lên Google Flow...")
                media_id = client.upload_start_image(start_img_path)
                if media_id:
                    print(f"   ✅ Đã upload First-Frame (mediaId: {media_id[:24]}...)")

            gen_res = client.start_video_generation(
                prompt=s["video_motion_prompt_en"],
                project_id=project_id,
                start_image_media_id=media_id,
            )
            if not gen_res.get("ok"):
                print(f"   ⚠️ Gọi API trực tiếp bị từ chối ({gen_res.get('status_code')}): {gen_res.get('error')}")
                if mode == "auto":
                    print("   🔄 Đang tự động chuyển sang Chế độ Trình duyệt Playwright (Browser Automation)...")
                    run_browser_flow_automation(pw_cookies, pack_json, shots_to_run)
                    return 0
                return 1

            project_id = gen_res.get("project_id")
            ok = client.poll_and_download_video(gen_res["data"], out_mp4)
            if ok:
                mb = out_mp4.stat().st_size / (1024 * 1024)
                print(f"\n   🎉 Đã tải thành công `{out_mp4.name}` ({mb:.2f} MB)!")
            else:
                print(f"\n   ❌ Không thể tải `{out_mp4.name}`.")

        return 0

    # Otherwise use Playwright Browser Mode
    run_browser_flow_automation(pw_cookies, pack_json, shots_to_run)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Tự động tạo video trên Google Flow (Veo) từ Cookie.")
    parser.add_argument("--cookies", type=Path, default=DEFAULT_COOKIE_FILE, help="Đường dẫn file chứa Cookie Google Flow")
    parser.add_argument("--pack", type=Path, default=DEFAULT_PACK_JSON, help="Đường dẫn file production_pack.json")
    parser.add_argument("--check", action="store_true", help="Chỉ kiểm tra trạng thái đăng nhập của Cookie")
    parser.add_argument("--shots", type=int, nargs="*", help="Số thứ tự các cảnh muốn tạo (VD: --shots 1 2)")
    parser.add_argument("--all", action="store_true", help="Tạo tự động toàn bộ 12 cảnh trong hồ sơ sản xuất")
    parser.add_argument("--mode", choices=["auto", "api", "browser"], default="auto", help="Chế độ chạy: auto, api, hoặc browser")

    args = parser.parse_args()
    shots = None if args.all else (args.shots or [1])

    return run_auto_generation(
        cookie_file=args.cookies,
        pack_json=args.pack,
        shots_to_run=shots,
        mode=args.mode,
        check_only=args.check,
    )


if __name__ == "__main__":
    sys.exit(main())
