---
name: viralforge-video
description: End-to-end AI commercial video production workflow using Google Flow ULTRA (Omni 1.2 Flash / Veo 720p + Nano Banana 2.1 with locked model & product reference image attachment), 1.55x speed acceleration, and ElevenLabs v3 expressive voiceover muxing.
---

# ViralForge AI Video Production Skill

Xem hướng dẫn đầy đủ tại file `CLAUDE.md` và `AGENT_GUIDE.md` ở thư mục gốc của repo.

1. **Cấu hình tự động (`.env` & `flow_cookies.txt`):**
   - Mọi thông số API và URL đã có trong `.env` (`ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID=FGY2WhTYpPnrIDTdsKH5`, `ELEVENLABS_MODEL_ID=eleven_v3`, `FLOW_PROJECT_URL`, `DEFAULT_SPEED_MULTIPLIER=1.55`) và `flow_cookies.txt`.
2. **Khởi chạy hệ thống Web Studio (`http://localhost:8765`):**
   - Chạy `python prepare_fixed_model_project5.py` để đảm bảo database `flow_studio.db` và các ảnh tham chiếu sản phẩm đã sẵn sàng.
   - Chạy `python flow_web_studio.py --port 8765`.
3. **Khóa cố định Model & Đồng nhất Nhân vật/Bối cảnh/Sản phẩm qua từng cảnh:**
   - Đặt tiền tố `[CONSISTENCY LOCK: ...]` giống hệt nhau ở đầu `image_prompt` và `video_prompt` của tất cả các cảnh.
   - Luôn đính kèm ảnh tham chiếu sản phẩm (`ref_image_relpath`) vào từng cảnh ở chế độ `Video · Thành phần · 9:16 · 720p · x1` với model cố định `Omni 1.2 Flash`.
4. **Tạo giọng đọc biểu cảm ElevenLabs v3 (`eleven_v3`) & ghép khớp thời lượng:**
   - Sử dụng các thẻ cảm xúc `[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]` trong `voiceover_vi` của từng cảnh.
   - Chạy `python generate_elevenlabs_voice_and_mux.py --project-id <id>` (hoặc bấm nút **`🎙️ 3. Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 & Ghép Video`** trên giao diện `http://localhost:8765/`).
