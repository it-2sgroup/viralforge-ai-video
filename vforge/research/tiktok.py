import re
import sys
import json
import time
import urllib.request
import urllib.parse
from pathlib import Path

from vforge.core import paths as _paths

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}

def clean_filename(filename: str, max_length: int = 80) -> str:
    """Loại bỏ ký tự cấm trên Windows và rút gọn độ dài."""
    cleaned = re.sub(r'[\\/*?:"<>|]', "", filename)
    cleaned = re.sub(r'\s+', " ", cleaned).strip()
    if not cleaned:
        cleaned = "tiktok_video"
    return cleaned[:max_length].rstrip(". ")

def download_file(url: str, output_path: Path):
    """Tải file từ URL và hiển thị tiến trình %."""
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as response, open(output_path, "wb") as out_file:
        total_size = int(response.info().get("Content-Length", 0))
        downloaded = 0
        chunk_size = 1024 * 64

        while True:
            chunk = response.read(chunk_size)
            if not chunk:
                break
            out_file.write(chunk)
            downloaded += len(chunk)
            if total_size > 0:
                percent = downloaded / total_size * 100
                mb_done = downloaded / (1024 * 1024)
                mb_total = total_size / (1024 * 1024)
                sys.stdout.write(f"\r   ⏳ Đang tải: {percent:5.1f}% ({mb_done:.1f}/{mb_total:.1f} MB)")
                sys.stdout.flush()
        if total_size > 0:
            sys.stdout.write("\n")

def fetch_single_video(tiktok_url: str) -> dict:
    """Lấy thông tin 1 video qua TikWM API."""
    api_url = "https://www.tikwm.com/api/"
    data = urllib.parse.urlencode({"url": tiktok_url, "hd": 1}).encode("utf-8")
    req = urllib.request.Request(api_url, data=data, headers=HEADERS)

    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))

def fetch_channel_videos(unique_id: str) -> list:
    """Lấy toàn bộ danh sách video của một kênh TikTok."""
    unique_id = unique_id.lstrip("@").strip()
    print(f"\n🔍 Đang quét toàn bộ video của kênh: @{unique_id}...")
    api_url = "https://www.tikwm.com/api/user/posts"
    cursor = 0
    all_videos = []

    while True:
        data = urllib.parse.urlencode({
            "unique_id": unique_id,
            "count": 33,
            "cursor": cursor
        }).encode("utf-8")
        req = urllib.request.Request(api_url, data=data, headers=HEADERS)

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                res = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            print(f"   ❌ Lỗi kết nối khi quét kênh: {e}")
            break

        if res.get("code") != 0:
            print(f"   ⚠️ Phản hồi từ server: {res.get('msg', 'Không tìm thấy kênh hoặc kênh riêng tư')}")
            break

        data_obj = res.get("data", {})
        videos = data_obj.get("videos", [])
        if not videos:
            break

        all_videos.extend(videos)
        print(f"   Đã tìm thấy: {len(all_videos)} video...", end="\r")

        if not data_obj.get("hasMore", False):
            break

        cursor = data_obj.get("cursor", 0)
        time.sleep(1)

    print(f"\n   🎯 Tổng cộng tìm thấy {len(all_videos)} video từ kênh @{unique_id}.")
    return all_videos

def save_video_item(data: dict, save_dir: Path, index: int, total: int):
    """Lưu 1 video từ dữ liệu đã phân tích."""
    video_id = data.get("video_id") or data.get("id") or str(int(time.time()))
    title = data.get("title", f"video_{video_id}")
    safe_title = clean_filename(title)
    author = data.get("author", {}).get("unique_id", "author")

    print(f"\n[{index}/{total}] 🎬 {safe_title}")
    print(f"   👤 Kênh: @{author} (ID: {video_id})")

    # Kiểm tra slideshow ảnh
    images = data.get("images")
    if images and isinstance(images, list) and len(images) > 0:
        album_dir = save_dir / f"album_{author}_{safe_title}_{video_id}"
        album_dir.mkdir(parents=True, exist_ok=True)
        print(f"   📸 Bài viết dạng album ({len(images)} ảnh)...")
        for img_idx, img_url in enumerate(images, 1):
            img_path = album_dir / f"image_{img_idx:02d}.jpg"
            if not img_path.exists():
                download_file(img_url, img_path)
        print(f"   ✅ Đã lưu album vào: {album_dir.name}")
        return

    # Video không watermark
    video_url = data.get("hdplay") or data.get("play")
    if not video_url:
        print("   ❌ Không tìm thấy link tải video.")
        return

    if video_url.startswith("/"):
        video_url = "https://www.tikwm.com" + video_url

    file_name = f"[{author}] {safe_title}_{video_id}.mp4"
    file_path = save_dir / file_name

    if file_path.exists():
        print(f"   ℹ️ Video đã tải trước đó (bỏ qua): {file_name}")
        return

    try:
        download_file(video_url, file_path)
        print(f"   ✅ Đã tải xong: {file_name}")
    except Exception as e:
        print(f"   ❌ Lỗi khi tải file: {e}")

def is_profile_target(text: str) -> str:
    """Kiểm tra xem chuỗi có phải là link kênh hoặc username không. Trả về username nếu đúng."""
    text = text.strip()
    # Dạng link profile: https://www.tiktok.com/@username
    match = re.match(r'https?://(?:www\.)?tiktok\.com/@([a-zA-Z0-9_.-]+)/?$', text)
    if match:
        return match.group(1)
    # Dạng @username
    if text.startswith("@") and "/video/" not in text:
        return text[1:]
    return ""

def main():
    base_dir = _paths.data_root()  # links.txt and downloads/ live in the workspace, not in the repo
    save_dir = base_dir / "downloads"
    save_dir.mkdir(exist_ok=True)

    links_file = base_dir / "links.txt"

    print("=" * 60)
    print("      🎬 TOOL TẢI VIDEO TIKTOK HÀNG LOẠT (KHÔNG LOGO) 🎬")
    print("=" * 60)

    raw_inputs = []

    # Nhận từ tham số dòng lệnh
    if len(sys.argv) > 1:
        raw_inputs = [arg.strip() for arg in sys.argv[1:] if arg.strip()]

    # Đọc từ file links.txt
    if not raw_inputs and links_file.exists():
        with open(links_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    raw_inputs.append(line)

    # Nếu vẫn trống, cho nhập trực tiếp
    if not raw_inputs:
        print(f"\n📌 Cách 1: Dán link vào file '{links_file.name}'")
        print("📌 Cách 2: Dán link hoặc @tên_kênh trực tiếp vào đây (Enter 2 lần khi xong):\n")
        while True:
            try:
                line = input().strip()
                if not line:
                    break
                raw_inputs.append(line)
            except EOFError:
                break

    if not raw_inputs:
        print("\n⚠️ Không có link hoặc kênh nào được nhập. Đang thoát...")
        return

    # Xử lý các đầu vào
    for item in raw_inputs:
        username = is_profile_target(item)
        if username:
            # Tải theo kênh
            videos = fetch_channel_videos(username)
            if videos:
                for idx, vdata in enumerate(videos, 1):
                    save_video_item(vdata, save_dir, idx, len(videos))
                    time.sleep(1)
        else:
            # Tải từng link video
            print(f"\n🔍 Đang xử lý: {item}")
            try:
                res = fetch_single_video(item)
                if res.get("code") == 0:
                    save_video_item(res.get("data", {}), save_dir, 1, 1)
                else:
                    print(f"   ❌ Lỗi: {res.get('msg', 'Không lấy được video')}")
            except Exception as e:
                print(f"   ❌ Lỗi kết nối: {e}")
            time.sleep(1)

    print("\n" + "=" * 60)
    print(f"🎉 Hoàn tất! Video đã được lưu tại: {save_dir}")
    print("=" * 60)

if __name__ == "__main__":
    main()
