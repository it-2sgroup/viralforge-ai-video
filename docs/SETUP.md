# Hướng Dẫn Cài Đặt (Setup) Trên Máy Mới — Giữ Repo Luôn Sạch 100%

Tài liệu này hướng dẫn chi tiết cách clone và thiết lập **ViralForge AI Video** trên một máy tính mới để tạo video thương mại AI (Google Flow Veo/Omni song song + giọng đọc biểu cảm ElevenLabs v3 + hậu kỳ `1.55x`) mà **không bao giờ làm bẩn thư mục mã nguồn (Toolkit)**.

---

## 1. Nguyên Tắc Cốt Lõi: Hai Thư Mục Tách Biệt

Khi cài đặt trên máy mới, hệ thống luôn tách thành **2 thư mục nằm cạnh nhau**:

```text
D:\project\
  ├── viralforge-ai-video\      <-- 1. TOOLKIT (chỉ đọc, chứa code chuẩn từ GitHub, luôn sạch 100%)
  │     ├── setup.ps1 / setup.bat
  │     ├── vf.py / flow_web_studio.py / run_web_studio.bat
  │     └── .venv\              <-- môi trường ảo Python (đã nằm trong .gitignore)
  │
  └── viralforge-workspace\     <-- 2. WORKSPACE (nơi mở AI Agent & lưu toàn bộ dự án, video, khóa)
        ├── workspace.json      <-- đánh dấu đây là Workspace hợp lệ
        ├── vf.cmd              <-- lệnh tắt gọi thẳng Python của `.venv` và `vf.py`
        ├── AGENTS.md           <-- hướng dẫn tự động cho AI Agent (Claude Code, Antigravity, Cursor...)
        ├── .env                <-- nơi duy nhất điền khóa API (ElevenLabs, cấu hình mặc định)
        ├── flow_cookies.txt    <-- cookie dự phòng của tài khoản Flow #1
        ├── flow_studio.db      <-- cơ sở dữ liệu dự án & tài khoản
        ├── reference\          <-- ảnh sản phẩm thật dùng chung
        ├── projects\<slug>\    <-- các dự án video AI
        └── studio_storage\     <-- hồ sơ Chrome cố định (`chrome_flow_profile`) + file render
```

> **Quy tắc vàng:** Chỉ clone và chạy setup trong `viralforge-ai-video` đúng 1 lần đầu tiên. Khi làm video hằng ngày, **luôn mở AI Agent (Antigravity / Claude Code / Cursor) tại thư mục `viralforge-workspace`**.

---

## 2. Phần Mềm Cần Cài Trước Trên Máy Mới (Prerequisites)

Trước khi clone repo, máy mới cần cài sẵn 4 công cụ nền tảng sau:

1. **Git**: tải tại https://git-scm.com/downloads (hoặc `winget install Git.Git`).
2. **Python 3.12 trở lên**: tải tại https://www.python.org/downloads/
   - **Quan trọng trên Windows:** Tích chọn ô **`Add python.exe to PATH`** ở màn hình cài đặt đầu tiên.
3. **FFmpeg & FFprobe** (bắt buộc để ghép video `1.55x`, trích khung hình khóa và xử lý âm thanh `-14 LUFS`):
   ```powershell
   winget install Gyan.FFmpeg
   ```
   *(Sau khi cài xong `ffmpeg`, hãy tắt cửa sổ PowerShell cũ và mở cửa sổ mới để cập nhật `PATH`, kiểm tra bằng `ffmpeg -version`).*
4. **Google Chrome** hoặc **Microsoft Edge** bản chính thức cài trên máy:
   - Hệ thống điều khiển trực tiếp Chrome/Edge thật với hồ sơ cố định để giữ phiên Google Flow bền vững (**không** cần chạy `playwright install chromium`).

*(Tuỳ chọn nâng cao)* Nếu muốn dùng thêm tính năng phân tích nhịp cắt tự động hoặc biên dịch sang dự án đồ họa chuyển động Remotion, sau khi tạo Workspace xong bạn có thể clone riêng bộ `short-video-kit` vào `<workspace>\tools\short-video-kit`, hoặc dùng bản đã có sẵn trên máy: `cmd /c mklink /J <workspace>\tools\short-video-kit D:\project\short-video-kit` (hoặc đặt biến môi trường `SVK_ROOT`). Khi có kit, `vf edit` tự biên dịch `project.json` cho Remotion.

---

## 3. Cách 1: Cài Đặt Tự Động Bằng 1 Lệnh (`setup.ps1` / `setup.bat` — Khuyên Dùng)

Mở **PowerShell** tại thư mục bạn muốn đặt dự án (ví dụ `D:\project`) và chạy:

```powershell
git clone https://github.com/it-2sgroup/viralforge-ai-video.git
cd viralforge-ai-video
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

*(Hoặc mở File Explorer vào thư mục `viralforge-ai-video` vừa clone về và bấm đúp file `setup.bat`).*

Nếu muốn đặt Workspace ở đường dẫn tuỳ chọn (ví dụ ổ `E:\my-video-workspace`):
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Workspace "E:\my-video-workspace"
```

Script `setup.ps1` sẽ tự động thực hiện tuần tự 5 bước sạch sẽ:
1. Kiểm tra phiên bản Python (`>= 3.12`), `ffmpeg`/`ffprobe` và Chrome/Edge.
2. Tạo môi trường ảo `.venv` và cài toàn bộ thư viện trong `requirements.txt`.
3. Khởi tạo thư mục `..\viralforge-workspace` ngoài repo kèm dự án mẫu trung tính (`demo-product`) và ghi con trỏ mặc định toàn máy (`~/.viralforge/workspace`).
4. Chạy `.\vf workspace doctor` và `.\vf plan-validate demo-product` để xác nhận hệ thống hoạt động chuẩn.
5. Giữ thư mục `viralforge-ai-video` sạch 100% (`toolkit_clean: true`).

---

## 4. Cách 2: Cài Đặt Thủ Công Từng Lệnh

Nếu bạn muốn tự chạy từng bước trên PowerShell (hoặc trên macOS / Linux):

```powershell
# 1. Clone toolkit và tạo môi trường ảo Python
git clone https://github.com/it-2sgroup/viralforge-ai-video.git
cd viralforge-ai-video
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt

# 2. Khởi tạo Workspace ở NGOÀI thư mục repo (+ dự án mẫu + đặt làm mặc định toàn máy)
python vf.py workspace init D:\project\viralforge-workspace --with-example --set-default

# 3. Chuyển sang Workspace và kiểm tra sức khỏe hệ thống
cd D:\project\viralforge-workspace
.\vf workspace doctor
.\vf plan-validate demo-product --no-sync-db
```

---

## 5. Cấu Hình Khóa API (`.env`) & Đăng Nhập Google Flow Lần Đầu

### Bước 5.1 — Điền khóa vào `<workspace>\.env`

Mở file `.env` bên trong Workspace (tuyệt đối **không** tạo `.env` trong thư mục Toolkit và **không** dán API key vào khung chat với AI Agent):

```powershell
notepad D:\project\viralforge-workspace\.env
```

Các biến quan trọng trong `.env` (kế thừa từ `.env.example`):

| Biến | Ý nghĩa |
|---|---|
| `ELEVENLABS_API_KEY` | Khóa API ElevenLabs để tạo giọng đọc biểu cảm (`eleven_v3`) |
| `ELEVENLABS_VOICE_ID` | ID giọng đọc mặc định (mặc định: `pNInz6obpgDQGcFmaJgB`) |
| `ELEVENLABS_MODEL_ID` | Model giọng đọc (giữ cố định `eleven_v3`) |
| `FLOW_PROJECT_URL` | Link project trên `https://flow.google.com` (để nguyên `YOUR_PROJECT_ID` hệ thống sẽ tự nhận/tạo) |
| `FLOW_VIDEO_MODEL` | Model tạo video cố định (mặc định: `Omni 1.2 Flash`) |
| `FLOW_IMAGE_MODEL` | Model tạo ảnh cố định (mặc định: `Nano Banana`) |
| `DEFAULT_SPEED_MULTIPLIER` | Tốc độ hậu kỳ mặc định (`1.55`) |
| `VF_ADMIN_PASSWORD` | *(Tuỳ chọn)* Đặt mật khẩu cố định cho tài khoản `admin` của Web Studio khi khởi tạo lần đầu |

### Bước 5.2 — Đăng nhập Google Flow 1 lần duy nhất (`flow-login`)

Tại thư mục Workspace (`D:\project\viralforge-workspace`), chạy:

```powershell
.\vf flow-login
```

- Một cửa sổ Google Chrome riêng biệt (lưu hồ sơ tại `<workspace>\studio_storage\chrome_flow_profile`) sẽ mở trang `https://labs.google/fx/vi/tools/flow`.
- Bạn đăng nhập tài khoản Google (có gói Google AI Ultra / Flow) trực tiếp trên cửa sổ đó. Ngay khi vào được giao diện Flow, công cụ sẽ tự trích xuất cookie, lưu vào DB + `flow_cookies.txt` và đóng trình duyệt.
- Kiểm tra lại trạng thái phiên đăng nhập và khóa ElevenLabs:
  ```powershell
  .\vf flow-doctor --json
  ```
  Kết quả báo `"google_flow_cookie_alive": true` và `"elevenlabs_key_present": true` là sẵn sàng 100%!

### Bước 5.3 — *(Tuỳ chọn)* Thêm nhiều tài khoản Google Flow để render siêu tốc song song

Khi có từ 2 tài khoản Google Flow trở lên, hệ thống tự động chia cảnh của 1 dự án qua tất cả tài khoản rảnh cùng lúc (mỗi tài khoản đồng thời bắn 5 cảnh song song `Fire-and-Collect`):

```powershell
.\vf flow-accounts add --label "Flow #2"
.\vf flow-login --account 2
.\vf flow-doctor --all --json
```

---

## 6. Khởi Chạy Giao Diện Web Studio (`http://127.0.0.1:8765`)

Nhờ đã bật `--set-default` khi khởi tạo Workspace, bạn có thể bật Web Studio bằng 1 trong 2 cách:

- **Cách nhanh (bấm đúp):** Bấm đúp file `run_web_studio.bat` trong thư mục `viralforge-ai-video`.
- **Cách dòng lệnh:**
  ```powershell
  D:\project\viralforge-ai-video\.venv\Scripts\python.exe D:\project\viralforge-ai-video\flow_web_studio.py --port 8765
  ```

**Thông tin đăng nhập lần đầu trên máy mới:**
- Tên đăng nhập: `admin`
- Mật khẩu: Nếu bạn không đặt sẵn `VF_ADMIN_PASSWORD` trong `.env`, hệ thống tự sinh mật khẩu ngẫu nhiên an toàn và lưu tại file `<workspace>\.initial_admin_password`. Mở file đó để lấy mật khẩu đăng nhập rồi đổi mật khẩu ngay trên Web Studio (và xoá file `.initial_admin_password`).
- Khi Web Studio đang chạy nền, luồng tự động xoay cookie (`keep-alive daemon`) sẽ đánh thức hồ sơ Chrome ngầm mỗi 15 phút để giữ phiên Google Flow luôn sống.

---

## 7. Mở AI Agent & Bắt Đầu Sản Xuất Video Hằng Ngày

1. Mở **Antigravity / Claude Code / Cursor** và chọn **Open Folder** vào đúng thư mục **`D:\project\viralforge-workspace`** (không mở vào `viralforge-ai-video`).
2. Bỏ ảnh chụp thật của sản phẩm (rõ bao bì mặt trước, phụ kiện...) vào thư mục `D:\project\viralforge-workspace\reference\`.
3. Giao yêu cầu cho AI Agent bằng tiếng Việt (ví dụ: *"Tạo video 15 cảnh 38s cho sản phẩm trong thư mục reference theo kịch bản..."* hoặc đưa link TikTok mẫu). Agent sẽ tự đọc `AGENTS.md` và điều khiển lệnh `.\vf` theo chuẩn 5 giai đoạn:
   ```powershell
   .\vf new ten-du-an --title "Tên Dự Án" --product "Tên Sản Phẩm" --scenes 12 --duration 36
   .\vf brief-validate ten-du-an --json
   .\vf plan-validate ten-du-an --json
   .\vf gen ten-du-an --step videos --parallel-window 5
   .\vf gen ten-du-an --step voice
   .\vf edit ten-du-an --speed 1.55 --json
   ```

---

## 8. Xử Lý Nhanh Các Tình Huống Thường Gặp Trên Máy Mới

| Triệu chứng | Nguyên nhân & Cách xử lý |
|---|---|
| `Workspace ... nằm trong thư mục toolkit` | Bạn đặt đường dẫn Workspace nằm bên trong `viralforge-ai-video`. Hãy chọn thư mục nằm ngoài repo (ví dụ `D:\project\viralforge-workspace`). |
| `Toolkit đang có file bị sửa` khi chạy `gen`/`edit` | Bạn lỡ sửa một file đã commit trong `viralforge-ai-video`. Chạy `git -C D:\project\viralforge-ai-video checkout -- .` để khôi phục repo về trạng thái sạch. |
| `google_flow_cookie_alive: false` | Phiên đăng nhập hết hạn hoặc chưa đăng nhập. Chạy `.\vf flow-login` trong Workspace để làm mới phiên. |
| Báo thiếu `ffmpeg` dù vừa chạy `winget install` | Cửa sổ PowerShell/IDE chưa nạp lại biến `PATH` mới. Hãy đóng hẳn Terminal / IDE rồi mở lại. |
| Lần đầu chạy `research-add` hơi lâu (~1–2 phút) | Thư viện `faster-whisper` tự tải model nhận diện giọng nói về cache máy trong lần chạy đầu tiên; các lần sau chạy tức thì. |
