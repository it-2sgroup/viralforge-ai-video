> Nguồn chính cho agent là [AGENTS.md](AGENTS.md). File này là hướng dẫn chi tiết bổ sung.

# 🤖 AGENT_GUIDE.md — Hướng Dẫn Chuẩn Cho AI Agent Vận Hành ViralForge AI Video

Tài liệu này giúp bất kỳ AI Agent nào (Antigravity, Claude Code, Cursor, Codex...) khi mở repo `viralforge-ai-video` đều có thể **tái tạo chính xác 100% quy trình sản xuất video AI thương mại (TikTok / Reels / Shorts)** với:
1. **Giải phẫu Keyframe từ link video mẫu** (`download_tiktok.py` / `viral_cloner.py` / Web Studio).
2. **Khóa Model AI cố định qua từng cảnh** (`Omni 1.2 Flash` / Veo 720p cho Video, `Nano Banana 2.1` 0đ cho Hình ảnh).
3. **Khóa đồng nhất Nhân vật + Bối cảnh + Sản phẩm (`[CONSISTENCY LOCK]`)** và **luôn đính kèm Hình ảnh tham chiếu sản phẩm thật** ở chế độ `Video · Thành phần · 9:16 · 720p · x1`.
4. **Tăng tốc độ phát video AI lên `1.55x` (`1.5x–1.6x`)** để nhịp video nhanh, cuốn hút chuẩn TikTok Shop.
5. **Tạo giọng đọc biểu cảm bằng ElevenLabs v3 (`eleven_v3`)** có đầy đủ thẻ cảm xúc (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`), tự động khớp thời lượng từng cảnh và ghép chuẩn âm lượng `-14 LUFS` vào video tổng hợp.

---

## ⚙️ 1. Cấu Hình Môi Trường (`.env` & `flow_cookies.txt`)

1. **File `.env` (Tự động được nạp bởi `flow_studio_app.database.load_dotenv_file()`):**
   ```env
   ELEVENLABS_API_KEY=your_elevenlabs_api_key_here
   ELEVENLABS_VOICE_ID=FGY2WhTYpPnrIDTdsKH5
   ELEVENLABS_MODEL_ID=eleven_v3
   FLOW_PROJECT_URL=https://flow.google.com/u/0/project/YOUR_PROJECT_ID
   FLOW_VIDEO_MODEL=Omni 1.2 Flash
   FLOW_IMAGE_MODEL=Nano Banana
   DEFAULT_SPEED_MULTIPLIER=1.55
   DEFAULT_ASPECT_RATIO=9:16
   PORT=8765
   ```
2. **File `flow_cookies.txt`:**
   - Chứa JSON cookie xuất từ extension **Cookie-Editor** trên trang `https://flow.google.com`.
   - Hệ thống tự động đồng bộ 2 chiều giữa `flow_cookies.txt` và bảng `flow_accounts` trong `flow_studio.db`, đồng thời tự lưu lại cookie xoay vòng (`__Secure-1PSIDTS`) sau mỗi lần chạy.
   - Nếu cookie hết hạn sau 2 tiếng (bị chuyển hướng về `/about` hoặc `accounts.google.com`), hãy nhắc người dùng xuất lại JSON từ Cookie-Editor và dán vào `flow_cookies.txt` hoặc mục **`🔑 3. Tài Khoản Google Flow`** trên giao diện Web.

---

## 🚀 2. Quy Trình 5 Bước Để Agent Tạo Video Hoàn Chỉnh

### Bước 1: Khởi động Web Studio & Khởi tạo Database
```powershell
python prepare_fixed_model_project5.py
python flow_web_studio.py --port 8765
```
- Khi chạy lần đầu trên máy mới, `init_db()` sẽ tự động tạo `flow_studio.db`, nạp `.env`, nạp `flow_cookies.txt` và khởi tạo sẵn 3 dự án mẫu (bao gồm **Dự án 9 cảnh TikTok Clone 37.5s · 1.55x có khóa `[CONSISTENCY LOCK]` và ảnh tham chiếu sản phẩm**).

### Bước 2: Phân tích Video Mẫu & Đính Kèm Ảnh Sản Phẩm (Khi tạo dự án mới)
- Trên giao diện `http://localhost:8765/`, bấm **`➕ Tạo Dự Án Mới`**:
  - Dán 1 hoặc nhiều link video mẫu (TikTok / Facebook Reel / Shorts) vào ô **Link Video Viral**.
  - Hệ thống tự động tải video không logo, giải phẫu từng cảnh quay, trích xuất **Khung hình khóa (`kf_scene_01.jpg`..)** và tải ảnh tham chiếu sản phẩm vào mục **`📦 Ảnh Mẫu Tham Chiếu`**.
- **Quy tắc viết Prompt bắt buộc cho Agent:**
  - Mọi cảnh từ Cảnh #01 đến Cảnh cuối phải mở đầu bằng cùng một khối **`[CONSISTENCY LOCK: ...]`** mô tả cố định cùng 1 nhân vật (tuổi, trang phục, làn da), cùng 1 không gian bối cảnh, và cùng 1 bao bì sản phẩm.
  - Không dùng từ tiếng Anh `"stroke"` trong prompt Veo (dễ bị bộ lọc Google Flow treo ngầm); hãy thay bằng `"pass"` hoặc `"glides smoothly forward"`.

### Bước 3: Tạo Video AI Với Model Cố Định & Ảnh Tham Chiếu (`Omni 1.2 Flash`)
- Trên giao diện `http://localhost:8765/` (hoặc gọi `POST /api/projects/{project_id}/generate`):
  - Giữ tích chọn **`Luôn gửi kèm Ảnh Tham Chiếu / First-Frame cùng Prompt`**.
  - Bấm **`🎬 2. Tạo Video Tất Cả Các Cảnh (Veo)`**.
  - Worker (`flow_worker.py`) sẽ tự động khóa model **`Omni 1.2 Flash`** ở chế độ **`Video · Thành phần · 9:16 · 720p · x1`**, đính kèm ảnh tham chiếu sản phẩm vào từng câu lệnh của từng cảnh, đợi render xong 8s/cảnh, tải về `studio_storage/proj_<id>/scene_<sc_id>_clip.mp4` và trích xuất `scene_<sc_id>_first_frame.jpg`.

### Bước 4: Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 & Ghép Khớp Vào Video (`1.55x`)
- Sau khi có đủ video các cảnh, tạo giọng đọc biểu cảm bằng 1 trong 2 cách:
  - **Cách A (Trên giao diện Web):** Bấm nút **`🎙️ 3. Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 & Ghép Video`**.
  - **Cách B (Bằng lệnh CLI):**
    ```powershell
    python generate_elevenlabs_voice_and_mux.py --project-id 3
    ```
- Hệ thống tự động:
  1. Đảm bảo lời thoại mỗi cảnh đều có thẻ biểu cảm ElevenLabs v3 (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`).
  2. Gọi API `https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}` với `model_id="eleven_v3"` (`stability=0.30`, `similarity_boost=0.80`, `style=0.65`).
  3. Cắt khoảng lặng thừa ở đầu câu, tự động tính hệ số `atempo` để lời thoại vừa khít `duration_sec` của cảnh mà không bao giờ bị cắt cụt chữ, chuẩn hóa âm lượng `-14 LUFS`.
  4. Tăng tốc hình ảnh từng cảnh lên `1.55x` (`setpts=PTS/1.55`), lồng tiếng khớp từng cảnh và nối thành file hoàn chỉnh `studio_storage/proj_<id>/merged_master.mp4`.

### Bước 5: Sao Lưu Về Máy & Xóa Sạch Trên Google Flow Cloud (Khi người dùng yêu cầu)
- Chạy lệnh CLI hoặc bấm nút **`🗑️ Sao Lưu & Xóa Sạch Toàn Bộ Ảnh/Video Trên Google Flow Web`** trên Tab `🔑 3. Tài Khoản Google Flow`:
  ```powershell
  python cleanup_flow_cloud.py
  ```
- Script sẽ tải sao lưu toàn bộ ảnh/video còn trên đám mây về `SAVED_GOOGLE_FLOW_MEDIA/Tat_Ca_Tu_Google_Flow_Cloud/`, sau đó xóa sạch toàn bộ thẻ trong `Tất cả nội dung nghe nhìn`, `Tệp tải lên` và dọn sạch vĩnh viễn `Thùng rác`.
