# ViralForge AI Video

[English](README.md) | **Tiếng Việt**

Luồng tạo video ngắn bằng AI (TikTok Shop / Reels) từ ý tưởng đến video hoàn chỉnh:

```
Ý tưởng → Tìm video viral → Giải phẫu video mẫu → Mô-típ viral → Production pack
        → Sinh clip bằng Google Flow (Veo) → Giọng đọc ElevenLabs → Dựng bằng short-video-kit
```

## Thành phần

| Thành phần | Vai trò |
|---|---|
| `download_tiktok.py` | Tải video TikTok không logo (đọc `links.txt` hoặc tham số) để làm video mẫu |
| `viral_cloner.py` + `viral_cloner/` | Mở rộng từ khóa, chấm điểm video viral, giải phẫu (shot/cut/âm thanh/STT), tổng hợp mô-típ, sinh storyboard + prompt ảnh/video + `edit-plan.md` |
| `flow_auto.py` | CLI tự động sinh các cảnh trên Google Flow (Veo) từ `production_pack.json` |
| `flow_web_studio.py` + `flow_studio_app/` | Web Studio (FastAPI + SQLite, nhiều người dùng) quản lý dự án, cảnh, hàng đợi sinh clip |
| `generate_elevenlabs_voice_and_mux.py` | Sinh giọng đọc ElevenLabs v3 theo từng cảnh, khớp thời lượng và ghép vào clip |
| `prepare_fixed_model_project5.py` | Khóa nhân vật/bối cảnh/sản phẩm đồng nhất giữa các cảnh |
| `cleanup_flow_cloud.py`, `clear_studio_media.py` | Sao lưu và dọn media trên Flow cloud / studio cục bộ |
| `examples/` | Ví dụ đầu ra (production pack SAIZA MAX-KLEEN 30s) |

Dựng video cuối dùng repo riêng [`short-video-kit`](https://github.com/it-2sgroup/short-video-kit) — clone vào thư mục `short-video-kit/` cạnh các file này.

## Cài đặt

```powershell
git clone https://github.com/it-2sgroup/short-video-kit.git short-video-kit
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
copy .env.example .env   # rồi điền ELEVENLABS_API_KEY
```

Cần `ffmpeg` trong PATH.

## Sử dụng

```powershell
# 1. Tải video mẫu
python download_tiktok.py "https://www.tiktok.com/@user/video/..."

# 2. Nghiên cứu + giải phẫu + sinh production pack
python viral_cloner.py --idea "miếng lau sàn" --video-dir downloads --top 1 --out work_mieng_lau_san

# 3. Sinh clip trên Google Flow (dán cookie vào flow_cookies.txt trước)
python flow_auto.py --check
python flow_auto.py --all

# Hoặc dùng Web Studio
python flow_web_studio.py --port 8765

# 4. Giọng đọc (đặt ELEVENLABS_API_KEY trong môi trường)
python generate_elevenlabs_voice_and_mux.py
```

## Dữ liệu mẫu

`work_saiza_max_kleen_30s/` và `work_papacart_fb_reel/` chứa bộ nghiên cứu và production pack mẫu (chỉ text và ảnh tham chiếu, không có video). Web studio dùng chúng để tạo dự án demo. Thay `YOUR_PROJECT_ID` trong URL Flow bằng URL project Google Flow của bạn.

## Dành cho AI agent

Đọc [AGENTS.md](AGENTS.md) trước. Lộ trình: [docs/ANALYSIS-AND-ROADMAP.md](docs/ANALYSIS-AND-ROADMAP.md).

## Bảo mật

`flow_cookies.txt`, `.env`, `*.db`, media sinh ra đều nằm trong `.gitignore`. **Không commit cookie hoặc API key.**
