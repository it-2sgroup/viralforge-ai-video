# AGENTS.md — Hướng dẫn chung cho mọi AI agent (Claude Code, Antigravity, Cursor, Codex…)

> Đây là **nguồn chính duy nhất** cho agent. `CLAUDE.md` và các skill chỉ trỏ về đây.
> Chi tiết bổ sung: [AGENT_GUIDE.md](AGENT_GUIDE.md). Phân tích và lộ trình tối ưu: [docs/ANALYSIS-AND-ROADMAP.md](docs/ANALYSIS-AND-ROADMAP.md).
> Lưu ý: quy trình dưới đây hiện gắn với dự án mẫu SAIZA 9 cảnh; sẽ được tổng quát hóa theo lộ trình.

Bạn đang làm việc trên dự án **ViralForge AI Video Studio** (`FLOW ULTRA STUDIO v2.1`), hệ thống tự động phân tích video viral mẫu (TikTok / Facebook Reels / Shorts), trích xuất Khung Hình Khóa (Keyframes), tạo hình ảnh First-Frame (`Nano Banana 2.1`, 0 tín dụng) và Video AI (`Omni 1.2 Flash` / Veo 720p) trực tiếp qua phiên Cookie Google Flow ULTRA của người dùng (kèm ảnh tham chiếu sản phẩm), tăng tốc nhịp video lên `1.55x` (`1.5x–1.6x`) và lồng tiếng biểu cảm bằng **ElevenLabs v3 (`eleven_v3`)**.

Khi người dùng yêu cầu tạo video mới, tạo lại video theo mẫu, hoặc lồng tiếng, **BẮT BUỘC** tuân thủ đúng quy trình chuẩn dưới đây để chất lượng đầu ra đạt 100% như bản gốc:

---

## 🔑 1. Cấu Hình & Thông Số Đã Được Chuẩn Hóa (Trong `.env` & `flow_cookies.txt`)

- **Tự động nạp `.env`:** Module `flow_studio_app.database.load_dotenv_file()` tự động nạp toàn bộ biến môi trường từ file `.env` ở thư mục gốc:
  - `ELEVENLABS_API_KEY`: API Key gọi TTS của ElevenLabs.
  - `ELEVENLABS_VOICE_ID=FGY2WhTYpPnrIDTdsKH5` (Giọng nữ review năng lượng, tự nhiên).
  - `ELEVENLABS_MODEL_ID=eleven_v3` (Bắt buộc dùng `eleven_v3` để hỗ trợ thẻ biểu cảm cảm xúc trong ngoặc vuông `[...]`).
  - `FLOW_PROJECT_URL`: URL dự án trên `https://flow.google.com/...`.
  - `FLOW_VIDEO_MODEL=Omni 1.2 Flash` (Model video cố định xuyên suốt các cảnh).
  - `FLOW_IMAGE_MODEL=Nano Banana` (Model tạo ảnh 0 tín dụng).
  - `DEFAULT_SPEED_MULTIPLIER=1.55` (Tốc độ phát video AI đề xuất `1.5x–1.6x`).
- **Tự động đồng bộ Cookie (`flow_cookies.txt` <-> `flow_studio.db`):**
  - Hàm `get_active_flow_account_for_user()` tự động kiểm tra thời gian sửa đổi của `flow_cookies.txt`. Nếu người dùng vừa dán cookie mới vào `flow_cookies.txt`, hệ thống tự nạp ngay vào SQLite DB.
  - Sau mỗi phiên kết nối Google Flow thành công, worker tự động lưu cookie xoay vòng mới (`__Secure-1PSIDTS`) ngược lại vào `flow_cookies.txt` và DB.
  - **Lưu ý quan trọng:** Cookie `__Secure-1PSIDTS` của Google có hạn xoay vòng khoảng **2 tiếng** nếu để nghỉ. Nếu Playwright mở `FLOW_PROJECT_URL` mà bị chuyển hướng về `/about?returnUrl=` hoặc `accounts.google.com`, hãy báo ngay cho người dùng mở trang `flow.google.com`, xuất JSON từ extension **Cookie-Editor** và dán vào `flow_cookies.txt` (hoặc Tab `🔑 3. Tài Khoản Google Flow` trên `http://localhost:8765/`).

---

## 🎬 2. Quy Trình 5 Bước Tạo Video AI Chuẩn Thương Mại (End-to-End)

### Bước 1: Khởi tạo Database & Chạy Web Studio (`http://localhost:8765/`)
```powershell
python prepare_fixed_model_project5.py
python flow_web_studio.py --port 8765
```
- Lệnh `prepare_fixed_model_project5.py` đảm bảo database `flow_studio.db` đã có sẵn Dự án 9 cảnh TikTok Clone (`37.5s · 1.55x`) cùng 3 ảnh tham chiếu sản phẩm (`work_saiza_max_kleen_30s/saiza_pouch_ref.png`, `work_saiza_max_kleen_30s/saiza_sheets_ref.png`, `reference/saiza_ref_2_dissolve.jpg`).

### Bước 2: Phân Tích Video Mẫu & Giải Phẫu Khung Hình Khóa (Khi có Link TikTok / Reels mới)
- Khi người dùng gửi 1 hoặc nhiều link video mẫu kèm ảnh sản phẩm:
  1. Tải video mẫu về bằng `download_tiktok.py "<url>"` hoặc tạo dự án mới qua `POST /api/projects` với trường `viral_url`.
  2. Trích xuất các **Khung Hình Khóa (Golden Keyframes)** tại các mốc chuyển cảnh đắt giá bằng `ffmpeg -ss <timestamp> -i <video.mp4> -frames:v 1 -q:v 2 keyframe_XX.jpg`.
  3. Quan sát kỹ từng Keyframe để lấy đúng góc máy (`TOP-DOWN POV`, `WIDE LOW-ANGLE`, `MACRO TOP-DOWN`, `WIDE LIFESTYLE`), chuyển động camera và hành động thực tế trong video mẫu.

### Bước 3: Viết Prompt Với Khóa Đồng Nhất `[CONSISTENCY LOCK]` & Đính Kèm Ảnh Sản Phẩm
- **Quy tắc 1 — Khóa Đồng Nhất (`[CONSISTENCY LOCK]`):**
  Mọi `image_prompt` và `video_prompt` từ Cảnh #01 đến Cảnh cuối cùng **BẮT BUỘC** phải bắt đầu bằng cùng một tiền tố `[CONSISTENCY LOCK: ...]` cố định:
  - Cùng 1 nhân vật (ví dụ: `Same 28-year-old Vietnamese woman with fair skin, tied-back dark hair, wearing matching dark-navy short-sleeve home loungewear, barefoot`).
  - Cùng 1 không gian bối cảnh (ví dụ: `same spacious sunlit Vietnamese living room with 80x80cm mirror-glossy white marble-veined porcelain floor tiles bordered by a black tile strip, 4-panel glass-and-iron front door, blue-and-white striped curtains, and the same elongated oval white-and-gray plastic mop bucket`).
  - Cùng 1 sản phẩm (ví dụ: `same horizontal light-blue-and-white SAIZA MAX-KLEEN ULTRA resealable zip pouch with pink camellia & blue cornflower flowers and sky-blue rectangular paper sheets`).
- **Quy tắc 2 — Luôn Đính Kèm Hình Ảnh Tham Chiếu (`ref_image_relpath`):**
  Mỗi cảnh trong bảng `scenes` phải có `ref_image_relpath` trỏ tới ảnh thật của sản phẩm phù hợp với cảnh đó (ví dụ: cảnh cầm túi dùng ảnh túi `saiza_pouch_ref.png`, cảnh xòe giấy dùng `saiza_sheets_ref.png`, cảnh thả nước hòa tan dùng `saiza_ref_2_dissolve.jpg`).
- **Quy tắc 3 — Từ vựng an toàn trên Google Flow Veo:**
  Tránh dùng từ tiếng Anh `"stroke"` trong prompt video (dễ làm bộ lọc Veo treo không trả kết quả); luôn dùng `"pass"` hoặc `"glides smoothly forward"`.

### Bước 4: Render Video Trên Google Flow Với Model Cố Định (`Omni 1.2 Flash`) & Tăng Tốc `1.55x`
- Kích hoạt render toàn bộ các cảnh qua giao diện `http://localhost:8765/` (nút **`🎬 2. Tạo Video Tất Cả Các Cảnh (Veo)`**) hoặc gọi `POST /api/projects/{project_id}/generate` với `{"scene_ids": [...], "gen_mode": "video", "use_first_frame": true}`.
- Worker (`flow_worker.py`) sẽ:
  1. Khóa cố định cài đặt: **`Video · Thành phần · 9:16 · 720p · x1`** và khóa cố định model **`Omni 1.2 Flash`** qua từng cảnh.
  2. Tự động tải ảnh tham chiếu lên Google Flow (hoặc chọn từ `Tệp tải lên` nếu đã có), đính kèm ảnh vào ô nhập lệnh rồi điền `video_prompt` và bấm `Bắt đầu tạo`.
  3. Tải từng video 8s về `studio_storage/proj_<id>/scene_<sc_id>_clip.mp4`, trích xuất ảnh `scene_<sc_id>_first_frame.jpg`.
  4. Tăng tốc hình ảnh lên **`1.55x`** (`setpts=PTS/1.55`), cắt đúng `duration_sec` của từng cảnh (tổng `35s–40s`, chuẩn `37.5s`) và ghép thành `merged_master.mp4`.

### Bước 5: Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 (`eleven_v3`) & Chèn Khớp Vào Video
- Chạy lệnh CLI hoặc bấm nút **`🎙️ 3. Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 & Ghép Video`** trên giao diện Web:
  ```powershell
  python generate_elevenlabs_voice_and_mux.py --project-id <id>
  ```
- Quy tắc tạo giọng đọc ElevenLabs v3:
  1. Mỗi câu thoại `voiceover_vi` phải chứa các thẻ biểu cảm cảm xúc bằng tiếng Anh trong ngoặc vuông ở đầu câu và giữa câu nghỉ:
     - `[excited gasp]`, `[exclaims]`, `[chuckles]`, `[excitedly]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`.
  2. Gọi API `POST https://api.elevenlabs.io/v1/text-to-speech/FGY2WhTYpPnrIDTdsKH5` với `model_id: "eleven_v3"` và `voice_settings: {"stability": 0.30, "similarity_boost": 0.80, "style": 0.65, "use_speaker_boost": true}` (Lưu ý: API key có thể chỉ cấp quyền `text_to_speech` mà không cấp quyền `voices_read` hay `models_read`, nên luôn gọi thẳng endpoint `/v1/text-to-speech/{voice_id}`).
  3. Dùng `ffmpeg` cắt khoảng lặng đầu câu (`silenceremove`), tự động tính hệ số `atempo` để toàn bộ câu thoại nằm gọn trong `duration_sec - 0.12s` của cảnh đó (tuyệt đối không để giọng đọc bị cắt cụt chữ khi chuyển cảnh), chuẩn hóa âm lượng `-14 LUFS`, rồi mux vào từng clip cảnh và xuất file tổng hợp `studio_storage/proj_<id>/merged_master.mp4`.

---

## 🧹 3. Sao Lưu Về Máy & Dọn Sạch Google Flow Cloud (Khi được yêu cầu)

- Khi người dùng yêu cầu lưu toàn bộ ảnh/video về máy và xóa sạch trên Google Flow Web:
  ```powershell
  python cleanup_flow_cloud.py
  ```
- Lưu ý kỹ thuật khi xóa trên Google Flow DOM:
  - Nút menu 3 chấm trên mỗi thẻ là `button[aria-label="Tuỳ chọn khác"]` (chỉ hiện khi hover, nên cần gọi `.click(force=True)`).
  - Chỉ tìm mục xóa bên trong `.cdk-overlay-container [role="menuitem"]` (lọc chữ `"chuyển vào thùng rác"`, `"xoá"`, `"delete"` và loại trừ `"xem trong"` để không bấm nhầm vào nút `"Xem trong thùng rác"` của thanh thông báo snackbar!).
  - Sau khi xóa hết trong `Tất cả nội dung nghe nhìn` và `Tệp tải lên`, mở mục `Thùng rác` ở góc trái bên dưới và bấm `Xoá tất cả` / dọn sạch thùng rác.
