# ViralForge AI Video

[English](README.md) | **Tiếng Việt**

Biến một ý tưởng thành video dọc ngắn hoàn chỉnh (TikTok Shop / Reels / Shorts) bằng AI: nghiên cứu nội dung đã viral, dựng lại từng cảnh, tạo clip bằng Google Flow (Veo / Omni), lồng giọng ElevenLabs, ghép video chính.

AI agent là bộ não sáng tạo (viết `brief.json` và `plan.json`); toolkit này là đôi tay chính xác: kiểm tra, render, thử lại, ghép. **Không cần API LLM bên ngoài.**

## Hai thư mục, hai vai trò

| | Toolkit (repo này) | Workspace |
|---|---|---|
| Chứa | code, schema, template, ví dụ, tài liệu, test | dự án, ảnh sản phẩm, database, `.env`, cookie, hồ sơ Chrome, video |
| Khi tạo video | chỉ đọc, luôn sạch | nơi duy nhất được ghi |
| Đổi khi nào | có tính năng mới / sửa lỗi (nhánh riêng + test + `CHANGELOG.md`) | liên tục |

Agent vận hành được dặn không sửa toolkit (`AGENTS.md` của workspace, cộng luật quyền trong `.claude/settings.json`); các lệnh vận hành từ chối chạy nếu file đã commit của toolkit bị sửa.

## Cài đặt (máy mới)

Cần Python 3.12+, `ffmpeg`/`ffprobe` trong PATH và đã cài Chrome hoặc Edge. Xem hướng dẫn đầy đủ từng bước tại [docs/SETUP.md](docs/SETUP.md) (hoặc chạy tự động bằng `setup.ps1` / `setup.bat`):

```powershell
git clone https://github.com/it-2sgroup/viralforge-ai-video.git
cd viralforge-ai-video
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # tự tạo .venv, cài gói và khởi tạo ..\viralforge-workspace
```

Hoặc cài thủ công từng lệnh:

```powershell
python -m venv .venv ; .venv\Scripts\activate
pip install -r requirements.txt

python vf.py workspace init D:\project\viralforge-workspace --with-example --set-default
notepad D:\project\viralforge-workspace\.env                                  # tự điền khoá vào đây
cd D:\project\viralforge-workspace                                            # mở agent tại đây
.\vf workspace doctor                                                         # kiểm tra workspace, ffmpeg, Chrome, .env (không in bí mật)
.\vf plan-validate demo-product                                               # thử dự án mẫu
```
Bộ dựng `short-video-kit` clone riêng vào `<workspace>\tools\short-video-kit` (tuỳ chọn; cần cho đồ hoạ chuyển động và phân tích nhịp cắt).

## Dùng hằng ngày

```powershell
.\vf new video-cua-toi --title "Video của tôi" --product "Sản phẩm"   # khung dự án
# agent viết projects\video-cua-toi\01_research\brief.json và 02_plan\plan.json (schemas\*.json)
.\vf plan-validate video-cua-toi --json
.\vf flow-login                                                       # 1 lần: đăng nhập Google Flow trong hồ sơ Chrome cố định
.\vf gen video-cua-toi --step videos                                  # render (nhiều cảnh song song; hỗ trợ nhiều tài khoản Flow)
.\vf edit video-cua-toi --speed 1.55 --json                           # video chính 04_edit\merged_master.mp4
.\vf retry video-cua-toi --scenes 3 --ref reference\mat-truoc.png     # tạo lại cảnh lỗi
python flow_web_studio.py --workspace D:\project\viralforge-workspace # Web Studio tại http://localhost:8765
```
`vf -h` liệt kê mọi lệnh; tất cả hỗ trợ `--json` và thoát với `0` ổn, `1` lỗi đầu vào, `2` lỗi lúc chạy. Dữ liệu của bố cục cũ (nằm trong repo) chuyển bằng `vf workspace migrate --from <repo cũ> --dry-run` (chỉ sao chép, không xoá).

## Cấu trúc toolkit

```text
vf.py, viralforge.py     entrypoint mỏng           vforge/cli      lệnh (mỗi họ lệnh một module)
vforge/core              paths/workspace, database vforge/flow     Google Flow: accounts, lock, chrome, ui, render ...
vforge/media             ghép ffmpeg, giọng nói    vforge/studio   Web Studio (FastAPI)
vforge/research          từ khoá, harvester, deconstructor, tiktok
schemas/  examples/  templates/workspace/  tests/  docs/  VERSION  CHANGELOG.md
```
Chi tiết: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Làm việc trên chính toolkit: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Cho AI agent: [AGENTS.md](AGENTS.md).

## Bảo mật

`.env`, `flow_cookies.txt`, `*.db`, hồ sơ Chrome và media nằm trong workspace và bị git bỏ qua; **không bao giờ commit cookie hay khoá API**. Web Studio chỉ bind `127.0.0.1`, cần đăng nhập, chỉ phục vụ media cho phiên đã đăng nhập và chỉ từ thư mục dự án.

## Tuyên bố miễn trừ

Dự án tự động hoá dịch vụ web của bên thứ ba bằng cookie tài khoản của chính bạn; hãy bảo đảm việc dùng tuân thủ điều khoản của họ. TikTok, Google Flow/Veo và ElevenLabs là nhãn hiệu của chủ sở hữu và dự án này không liên kết với họ.

## Giấy phép

[MIT](LICENSE)
