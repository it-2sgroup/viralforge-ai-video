# SETUP — cài trên một máy mới (Windows, macOS, Linux)

Sau khi cài, máy có ba thứ tách biệt:

| | Vị trí mặc định | Ghi chú |
|---|---|---|
| **Core** (code, chỉ đọc) | `~/.viralforge/core` | đổi bằng biến `VF_HOME` hoặc `-CoreHome` / `--core-home` |
| **Môi trường Python** | `~/.viralforge/venv` | nằm ngoài Core |
| **Workspace** (mọi dữ liệu) | do bạn chọn, ví dụ `~/viralforge-workspaces/<tên>` | `.env`, cookie, DB, dự án, video |

## 1. Chuẩn bị
- **Python 3.10+** (đã kiểm thử với 3.12) và **git**: bắt buộc.
- **ffmpeg + ffprobe** trong `PATH`: cần cho bước ghép video. Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`; Debian/Ubuntu: `sudo apt install ffmpeg`.
- **Google Chrome** hoặc **Microsoft Edge** (hoặc Chromium trên Linux): cần cho Google Flow. Đăng nhập Flow cần màn hình (không chạy trên máy chủ không giao diện).
- *(Tuỳ chọn)* **short-video-kit** clone riêng vào `<workspace>/tools/short-video-kit` (hoặc đặt biến `SVK_ROOT`) để `vf edit` biên dịch dự án Remotion.

## 2. Cài Core và tạo workspace
Clone repo về một chỗ bất kỳ (đây là bản để lấy setup; Core sẽ được cài sang chỗ cố định), rồi chạy:

**Windows (PowerShell)**
```powershell
git clone <url-repo> viralforge-ai-video
cd viralforge-ai-video
.\setup.ps1 -Workspace "$HOME\viralforge-workspaces\main" -WithExample -SetDefault
```
**macOS / Linux**
```bash
git clone <url-repo> viralforge-ai-video
cd viralforge-ai-video
./setup.sh --workspace ~/viralforge-workspaces/main --with-example --set-default
```
`setup` làm, theo thứ tự (chạy lại bao nhiêu lần cũng được):
1. kiểm tra Python, git, ffmpeg, trình duyệt;
2. clone (hoặc cập nhật) Core vào `~/.viralforge/core`, ghim theo `-Ref` / `--ref` (tag, nhánh hoặc commit; mặc định nhánh chính của nguồn);
3. tạo `~/.viralforge/venv` và cài `requirements.txt`;
4. niêm phong Core (`.vf-install.json` chứa SHA-256 từng tệp) và đặt Core **chỉ đọc**;
5. tạo workspace (hoặc làm mới launcher của workspace có sẵn);
6. chạy `vf verify`.

`setup` không đổi cài đặt hệ thống và không ghi biến môi trường. Muốn đặt Core chỗ khác: `-CoreHome <thư-mục>` / `--core-home <thư-mục>`, hoặc đặt biến `VF_HOME` trước khi chạy.

## 3. Điền khoá (người dùng tự làm)
Mở `<workspace>/.env` bằng trình soạn thảo và điền khoá. **Không** dán khoá vào khung chat với agent, **không** tạo `.env` trong Core.

| Biến | Ý nghĩa |
|---|---|
| `ELEVENLABS_API_KEY` | khoá ElevenLabs cho bước giọng đọc |
| `ELEVENLABS_VOICE_ID`, `ELEVENLABS_MODEL_ID` | giọng và model (mặc định trong `vforge/config/defaults.py`) |
| `FLOW_VIDEO_MODEL` | model video mặc định cho cảnh thường |
| `DEFAULT_SPEED_MULTIPLIER`, `DEFAULT_ASPECT_RATIO` | tốc độ hậu kỳ và khung hình mặc định |
| `VF_LANGUAGE`, `VF_MARKET` | ngôn ngữ và thị trường mặc định cho nghiên cứu và khung kịch bản |
| `VF_STUDIO_PORT` | cổng Web Studio (mặc định 8765) |
| `VF_ADMIN_PASSWORD` | *(tuỳ chọn)* mật khẩu ban đầu của tài khoản `admin` trên Web Studio |

Các giá trị không bí mật cũng đặt được trong `<workspace>/config.json` (ví dụ `{"speed_multiplier": 1.4, "language": "en", "market": "US"}`).

## 4. Đăng nhập Google Flow một lần
Trong thư mục workspace (Windows: `.\vf`, macOS/Linux: `./vf`):
```powershell
.\vf flow-login
.\vf flow-doctor --json
```
Một cửa sổ Chrome riêng (hồ sơ ở `<workspace>/studio_storage/chrome_flow_profile`) mở trang Flow; đăng nhập tài khoản Google có gói Flow. `flow-doctor` báo `"google_flow_cookie_alive": true` và `"elevenlabs_api_key_configured": true` là sẵn sàng. Nhiều tài khoản: `.\vf flow-accounts add --label "Flow #2"` rồi `.\vf flow-login --account 2`.

## 5. Web Studio
```powershell
.\vf studio            # http://127.0.0.1:8765
```
Đăng nhập lần đầu: tài khoản `admin`, mật khẩu là `VF_ADMIN_PASSWORD` hoặc nằm trong `<workspace>/.initial_admin_password` (đổi mật khẩu rồi xoá tệp đó). Khi Studio chạy, tiến trình nền giữ phiên Flow sống mỗi 15 phút.

## 6. Làm việc với agent
1. Mở Claude Code / Cursor / Antigravity **trong thư mục workspace** (không mở trong Core). Workspace đã có `AGENTS.md`, `CLAUDE.md` và `.claude/settings.json` (chặn ghi vào Core, chặn đọc bí mật).
2. Bỏ ảnh sản phẩm thật vào `<workspace>/reference/`.
3. Giao việc bằng tiếng Việt; agent làm theo 5 giai đoạn trong `AGENTS.md` của Core.

## 7. Cập nhật và kiểm tra
```powershell
.\setup.ps1 -Ref v2.0.0                  # cập nhật Core (macOS/Linux: ./setup.sh --ref v2.0.0)
.\vf workspace upgrade                   # làm mới launcher và luật agent của workspace hiện tại
.\vf verify                              # Python, thư viện, ffmpeg, trình duyệt, Core, workspace
.\vf check-clean                         # Core có còn đúng bản đã niêm phong không
.\vf new-workspace khach-hang-b          # thêm một workspace (ở ~/viralforge-workspaces/ hoặc $VF_WORKSPACES)
```

## 8. Xử lý nhanh
| Triệu chứng | Cách xử lý |
|---|---|
| `Core đã cài bị thay đổi ... bị chặn` | Có tệp trong Core bị sửa, xoá hoặc thêm (`vf check-clean` liệt kê). Chạy lại `setup` để khôi phục. |
| `Workspace ... nằm trong thư mục toolkit` / `chứa cả thư mục toolkit` | Chọn workspace là thư mục riêng, không lồng với Core. |
| `Chưa cấu hình workspace` | Chạy lệnh trong thư mục workspace, hoặc dùng `--workspace <thư-mục>` / biến `VF_WORKSPACE`. |
| `google_flow_cookie_alive: false` | Phiên hết hạn: `vf flow-login`. |
| Thiếu `ffmpeg` dù vừa cài | Mở lại terminal / IDE để nạp `PATH` mới. |
| Lần đầu `research-add` chậm | `faster-whisper` tải model nhận dạng giọng nói về máy ở lần đầu (hỏi người dùng trước khi chạy). |
| Không xoá được thư mục Core cũ | Core chỉ đọc: gỡ trước bằng `attrib -R <core>\* /S /D` (Windows) hoặc `chmod -R u+w <core>`. |
