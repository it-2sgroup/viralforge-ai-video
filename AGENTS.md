# AGENTS.md — Hướng dẫn chuẩn cho mọi AI Agent (Claude Code, Antigravity, Cursor, Codex…)

> Đây là **nguồn chỉ dẫn duy nhất** cho AI Agent (`CLAUDE.md` và các skill trong `.claude/skills/` & `.agents/skills/` đều trỏ về đây).
> Triết lý thiết kế: **"AI Agent là Bộ Não Sáng Tạo & Chuyên Gia Phân Tích Thị Giác; Code (`vf.py` & `viralforge.py`) là Tay Chân Thực Thi & Bộ Kiểm Tra Schema"** — hoàn toàn **KHÔNG cần mua hay gọi LLM API ngoài**.

---

## 🏗️ 1. Kiến Trúc Thư Mục Dự Án Chuẩn (`projects/<slug>/`) & CLI `vf.py`

Mọi dự án mới đều được quản lý tập trung trong một thư mục chuẩn `projects/<slug>/` và đồng bộ hai chiều với Web Studio (`http://localhost:8765/`):

```text
projects/<slug>/
  project.json            # Manifest trạng thái: bước hiện tại, db_project_id, locked_models, speed_multiplier (1.55x)
  01_research/
    sources.jsonl         # Danh sách nguồn video/web thu thập được (URL, nền tảng, thời lượng, transcript gốc)
    refs/
      keyframes/          # Khung hình khóa trích xuất tự động (keyframe_01.jpg .. keyframe_NN.jpg) để Agent nhìn bằng read_file
    brief.json            # AGENT VIẾT: Sản phẩm, USPs, nỗi đau, điểm nổ thị giác, visual_anchors, reference_images
  02_plan/
    plan.json             # AGENT VIẾT: Danh sách cảnh (duration_sec, image_prompt, video_prompt, voiceover_vi, ref_image_relpath)
    edit-plan.md          # Tự động sinh từ plan.json theo chuẩn short-video-kit
  03_assets/
    state.json            # Trạng thái hoàn thành từng cảnh (image_ready, video_ready, voice_ready)
    images/               # scene_01_first_frame.jpg .. scene_NN_first_frame.jpg
    videos/               # scene_01_clip.mp4 .. scene_NN_clip.mp4
    voice/                # scene_01_raw.mp3 .. scene_NN_raw.mp3, full_voiceover.mp3
  04_edit/
    merged_master.mp4     # Video hoàn chỉnh đã tăng tốc 1.55x + lồng tiếng biểu cảm ElevenLabs v3 (-14 LUFS)
    clips/                # shot_01.mp4 .. shot_NN.mp4 chuẩn short-video-kit
    project.json          # Dự án Remotion biên dịch từ edit-plan.md
```

---

## 🔄 2. Luồng 4 Giai Đoạn Tối Ưu Do AI Agent Điều Khiển

### 🟢 GIAI ĐOẠN 1: Nghiên Cứu & Giải Phẫu Content Viral (2 Luồng)

Trước tiên, khởi tạo khung dự án mới:
```powershell
python vf.py new <slug> --title "<Tên Dự Án>" --product "<Tên Sản Phẩm>" --scenes 9 --duration 37.5
```

#### 🔹 Luồng 1A — Khi CHƯA có ý tưởng / chưa có video mẫu (Discover Flow):
1. Chạy công cụ mở rộng từ khóa & tạo link tìm kiếm trên 6 nền tảng (TikTok VN, Douyin 抖音, Facebook Reels, YouTube Shorts, Xiaohongshu, Google Web):
   ```powershell
   python viralforge.py research-niche --idea "<ngành hàng / sản phẩm>" --out projects/<slug>/01_research
   ```
2. Agent dùng công cụ tìm kiếm web / trình duyệt của mình để khảo sát thêm bài viết, xu hướng, hoặc video nổi bật, ghi nhận vào `projects/<slug>/01_research/sources.jsonl`.
3. Agent tổng hợp và viết **`projects/<slug>/01_research/brief.json`**, sau đó kiểm tra hợp lệ:
   ```powershell
   python vf.py brief-validate <slug> --json
   ```

#### 🔹 Luồng 1B — Khi ĐÃ CÓ 1 hoặc nhiều link video viral mẫu (TikTok, FB Reels, Douyin, Shorts) kèm ảnh sản phẩm (Clone Flow):
1. Chạy lệnh tải video mẫu không logo, phân tích nhịp cắt (`analyze_reference`), bóc băng lời thoại gốc (`faster-whisper`) và trích xuất **Khung Hình Khóa (Golden Keyframes)**:
   ```powershell
   python vf.py research-add <slug> --urls "<link_1>" "<link_2>" --scenes 9 --target-duration 37.5 --speed 1.55
   ```
2. **BƯỚC QUAN TRỌNG NHẤT CỦA AGENT:** Dùng công cụ đọc file ảnh (`read_file`) để **nhìn trực tiếp từng ảnh** `projects/<slug>/01_research/refs/keyframes/keyframe_01.jpg` .. `keyframe_09.jpg` cùng với các ảnh sản phẩm thật của người dùng.
3. Điền đầy đủ thông tin quan sát được vào `projects/<slug>/01_research/brief.json` và kiểm tra bằng `python vf.py brief-validate <slug> --json`.

---

### 🟡 GIAI ĐOẠN 2: Thiết Kế Plan Dự Án (`02_plan/plan.json`) & Kiểm Tra Tự Động

Agent dựa trên `brief.json` và các ảnh Keyframe đã nhìn thấy ở Giai đoạn 1 để viết file **`projects/<slug>/02_plan/plan.json`** (có thể tham khảo mẫu chuẩn tại `projects/saiza-tiktok-37s/02_plan/plan.json`).

#### 3 Quy Tắc Bắt Buộc Khi Agent Viết `plan.json`:
1. **Khóa Đồng Nhất (`[CONSISTENCY LOCK]`):**
   Mọi `image_prompt` và `video_prompt` từ Cảnh #01 đến Cảnh cuối **BẮT BUỘC** bắt đầu bằng cùng một tiền tố:
   `[CONSISTENCY LOCK: Same character (...); same environment (...); same product (...)] `
2. **Đính Kèm Hình Ảnh Sản Phẩm Thật (`ref_image_relpath`):**
   Mỗi cảnh phải chỉ định `ref_image_relpath` trỏ tới file ảnh sản phẩm phù hợp với cảnh đó (ví dụ: cảnh cầm túi dùng ảnh túi, cảnh xòe giấy dùng ảnh xấp giấy, cảnh thả nước dùng ảnh hòa tan). Không dùng từ `"stroke"` trong `video_prompt` (dùng `"pass"` hoặc `"glides smoothly forward"`).
3. **Lời Thoại Biểu Cảm ElevenLabs v3 (`voiceover_vi`):**
   Mỗi câu thoại phải có các thẻ cảm xúc bằng tiếng Anh trong ngoặc vuông:
   `[excited gasp]`, `[exclaims]`, `[chuckles]`, `[excitedly]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`.

Sau khi viết xong `plan.json`, Agent chạy bộ kiểm tra và đồng bộ vào Database Web Studio:
```powershell
python vf.py plan-validate <slug> --sync-db --json
```

---

### 🔵 GIAI ĐOẠN 3: Tạo Hình Ảnh → Tạo Video → Tạo Giọng Nói (`vf.py gen`)

1. **Kiểm tra sức khỏe phiên Cookie Google Flow (Persistent Chrome Profile + Auto Rotation) & Khóa ElevenLabs trước khi chạy:**
   ```powershell
   python vf.py flow-doctor --json
   ```
   - Hệ thống đã được trang bị **Cơ chế Xoay Vòng Cookie Kép (Dual Cookie Auto-Rotation)**:
     - **Giải pháp 1 (`Persistent Chrome Profile`):** Lưu toàn bộ Hồ sơ Chrome cố định tại `studio_storage/chrome_flow_profile` (bao gồm IndexedDB, LocalStorage, Device Bound Session Credentials và token dài hạn `SID`/`__Secure-1PSID`) để Google tự cấp lại `__Secure-1PSIDTS` mới mỗi khi mở trình duyệt.
     - **Giải pháp 2 (`Background Cookie Keep-Alive Daemon 25 phút/lần`):** Khi chạy `flow_web_studio.py` (hoặc `python vf.py flow-rotate --daemon-interval 1500`), tiến trình ngầm tự động đánh thức hồ sơ Chrome mỗi 25 phút để xoay vòng `__Secure-1PSIDTS` và ghi ngược vào `flow_cookies.txt` + `flow_studio.db`.
   - *(Nếu `google_flow_cookie_alive: false` lần đầu tiên, chỉ cần chạy `python vf.py flow-login` để đăng nhập 1 lần duy nhất trong cửa sổ Chrome cố định, hoặc dán JSON Cookie-Editor mới vào `flow_cookies.txt` rồi chạy `python vf.py flow-doctor`)*.

2. **Chạy tạo tuần tự Hình ảnh → Video → Giọng nói:**
   ```powershell
   # Bước 3.1 (Tùy chọn): Tạo ảnh First-Frame với model cố định Nano Banana 2.1 (0 tín dụng)
   python vf.py gen <slug> --step images

   # Bước 3.2: Tạo Video AI 9:16 với model cố định Omni 1.2 Flash (Chế độ Thành phần + Đính kèm Ảnh Sản Phẩm)
   python vf.py gen <slug> --step videos

   # Bước 3.3: Tạo Giọng Đọc Biểu Cảm ElevenLabs v3 (eleven_v3) & Khớp Thời Lượng Từng Cảnh (-14 LUFS)
   python vf.py gen <slug> --step voice
   ```
   *(Nếu chỉ muốn tạo lại một vài cảnh cụ thể, thêm `--scenes 3,4`)*.

   **Render Song Song `Fire-and-Collect` (`--parallel-window 5`) & Độ bền khi render:** `gen --step images|videos` và `retry` mặc định bắn liên tiếp 5 cảnh lên hàng đợi GPU của Google Flow trong mỗi đợt (`--parallel-window 5`, mỗi lệnh cách nhau ~2.5s) để Google Flow render đồng thời 5 cảnh cùng lúc (nhanh gấp ~4 lần so với tuần tự), và đối chiếu kết quả bằng **3 tầng định danh chính xác** (`FlowNetworkSniffer` bắt `operation.name -> scene_id` + chữ ký prompt sau khi cắt bỏ `[CONSISTENCY LOCK]` + thứ tự `card_index` trên Gallery) nên không bao giờ bị nhầm cảnh kể cả khi cảnh sau xong trước cảnh đầu. Nếu có nhiều tài khoản Google Flow đang rảnh, `vf.py gen` tự động chia cảnh của 1 dự án qua tất cả các tài khoản chạy song song (`shard_scenes_across_accounts`). Mọi tiến trình dùng hồ sơ Chrome cố định đều qua khoá liên tiến trình `studio_storage/.flow_browser.lock`. Kiểm thử: `python -m unittest tests.test_flow_browser_lock tests.test_flow_multi_account tests.test_flow_parallel_generation`.

   **Nhiều tài khoản Flow chạy song song (làm video hàng loạt):** mỗi tài khoản có hồ sơ Chrome riêng (`chrome_flow_profile` cho tài khoản #1, `chrome_flow_profile_<id>` cho các tài khoản khác) và khoá riêng, nên mỗi tài khoản chỉ render một dự án tại một thời điểm nhưng các tài khoản chạy cùng lúc. File `flow_cookies.txt` chỉ dành cho tài khoản mặc định (id nhỏ nhất); tài khoản khác lưu cookie trong DB.
   ```powershell
   python vf.py flow-accounts add --label "Flow #2"      # tạo tài khoản mới (chưa có cookie)
   python vf.py flow-login --account 2                    # đăng nhập 1 lần trong Chrome riêng của tài khoản 2
   python vf.py flow-doctor --all --json                  # kiểm tra mọi tài khoản
   python vf.py batch <slug1> <slug2> <slug3> --json      # chia dự án cho các tài khoản, gen videos + edit
   python vf.py gen <slug> --step videos --account 2      # hoặc chỉ định tài khoản cho từng lệnh (cũng có ở retry)
   ```
   `batch` chạy mỗi dự án trong tiến trình `vf.py gen` riêng; dự án lỗi được thử lại một lần trên tài khoản khác, tài khoản lỗi 2 lần liên tiếp sẽ bị loại khỏi lượt chạy. Mỗi dự án cần `plan.json` đã `plan-validate`. Kiểm thử: `python -m unittest tests.test_flow_multi_account`.

---

### 🟣 GIAI ĐOẠN 4: Hậu Kỳ Tăng Tốc `1.55x` & Bộ Kit Edit Video (`vf.py edit`)

```powershell
python vf.py edit <slug> --speed 1.55 --json
```
- Lệnh này thực hiện:
  1. Tăng tốc hình ảnh từng cảnh lên **`1.55x`** (`1.5x–1.6x`), ghép khớp hoàn hảo với giọng đọc biểu cảm ElevenLabs v3 thành `projects/<slug>/04_edit/merged_master.mp4` (đồng thời hiển thị trực tiếp trên Web Studio `http://localhost:8765/`).
  2. Xuất trọn bộ gói dựng **`short-video-kit`** (`edit-plan.md`, `clips/shot_01.mp4..shot_NN.mp4`, `voice.mp3`, và biên dịch `project.json` qua `plan_to_project.py` để render chữ động / hiệu ứng bằng Remotion).

---

### 🔄 GIAI ĐOẠN 5 (Kiểm Tra Chất Lượng Thị Giác & Retry Cảnh Lỗi Bao Bì Sản Phẩm — `vf.py retry`)

Sau khi tạo xong video ở Giai đoạn 3 & 4, **BẮT BUỘC** Agent dùng công cụ đọc ảnh (`read_file`) kiểm tra nhanh toàn bộ các ảnh `projects/<slug>/03_assets/images/scene_01_first_frame.jpg` .. `scene_NN_first_frame.jpg`:
- Nếu phát hiện **bất kỳ cảnh nào bị sai lệch bao bì sản phẩm** (ví dụ: AI tự vẽ bao bì khác vì ảnh đính kèm của cảnh đó chỉ chụp phụ kiện/xấp giấy mà không có mặt trước của túi bao bì thật):
  1. Chạy ngay lệnh **Retry Cảnh Lỗi** kèm ảnh mặt trước bao bì chuẩn (`--ref`):
     ```powershell
     python vf.py retry <slug> --scenes <số_thứ_tự_cảnh> --ref "work_saiza_max_kleen_30s/saiza_pouch_ref.png" --json
     ```
  2. Lệnh `vf.py retry` sẽ tự động: cập nhật `ref_image_relpath` trong `02_plan/plan.json` & Database, xóa sạch cache clip/ảnh cũ của cảnh đó, gọi Google Flow ULTRA (`Omni 1.2 Flash`) render lại riêng cảnh đó với ảnh bao bì thật (`use_first_frame=False, force_regenerate=True`), tự động lồng lại giọng đọc ElevenLabs v3 của cảnh đó và ghép lại file `04_edit/merged_master.mp4`!
  3. Dùng `read_file` kiểm tra lại `scene_<NN>_first_frame.jpg` mới để xác nhận bao bì đã đúng 100%.

---

## 🧹 3. Tiện Ích Sao Lưu & Dọn Sạch Google Flow Cloud
- Kiểm tra tiến độ bất kỳ dự án nào: `python vf.py status <slug> --json`
- Sao lưu toàn bộ media từ Google Flow về máy và xóa sạch trên `flow.google.com` (kể cả `Tệp tải lên` & `Thùng rác`): `python cleanup_flow_cloud.py`
