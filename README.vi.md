# ViralForge AI Video

[English](README.md) | **Tiếng Việt**

Biến một ý tưởng về bất kỳ chủ đề nào thành video dọc ngắn hoàn chỉnh (TikTok Shop / Reels / Shorts) bằng AI: nghiên cứu video đã viral, dựng lại từng cảnh, tạo clip bằng Google Flow (Veo / Omni), thêm giọng đọc ElevenLabs, ghép video hoàn chỉnh.

AI agent là bộ não sáng tạo (viết `brief.json` và `plan.json`); toolkit này là tay chân thực thi: kiểm tra, render, làm lại cảnh lỗi và ghép video. **Không cần API LLM bên ngoài.** Code không gắn với sản phẩm, thương hiệu hay ngách nào: kiến thức ngách là dữ liệu JSON, giá trị mặc định nằm ở `vforge/config/defaults.py`.

## Core và workspace

| | Core (repo này, cài chỉ đọc) | Workspace |
|---|---|---|
| Ở đâu | `~/.viralforge/core` (hoặc `$VF_HOME`) | thư mục bất kỳ, ví dụ `~/viralforge-workspaces/<tên>` |
| Chứa | code, schema, template, ví dụ, tài liệu, test | dự án, ảnh sản phẩm, DB, `.env`, cookie, hồ sơ Chrome, video |
| Khi làm video | chỉ đọc, niêm phong SHA-256 | nơi duy nhất được ghi |
| Thay đổi khi | cài bản phát hành mới bằng `setup` | liên tục |

Nhiều lớp ngăn agent sửa Core: luật trong `AGENTS.md`, cài chỉ đọc, một cổng kiểm tra toàn vẹn trước mọi lệnh `vf`, kiểm tra đường dẫn trước mọi lần ghi, luật chặn và hook `PreToolUse` của Claude Code trong mỗi workspace. Xem [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Cài đặt (máy mới)

Cần Python 3.10+, git, `ffmpeg`/`ffprobe` trong PATH và Chrome, Edge hoặc Chromium. Hướng dẫn đầy đủ: [docs/SETUP.md](docs/SETUP.md).

```powershell
git clone <url-repo> viralforge-ai-video ; cd viralforge-ai-video
.\setup.ps1 -Workspace "$HOME\viralforge-workspaces\main" -WithExample -SetDefault      # Windows
```
```bash
git clone <url-repo> viralforge-ai-video && cd viralforge-ai-video
./setup.sh --workspace ~/viralforge-workspaces/main --with-example --set-default        # macOS / Linux
```
`setup` cài Core vào `~/.viralforge/core`, môi trường Python vào `~/.viralforge/venv`, niêm phong Core và đặt chỉ đọc, tạo workspace rồi chạy `vf verify`. Chạy lại bất cứ lúc nào để cập nhật (`-Ref <tag>` / `--ref <tag>`) hoặc sửa lành. Sau đó tự điền khoá vào `<workspace>/.env` và mở agent trong thư mục workspace.

## Dùng hằng ngày (trong workspace: `.\vf` trên Windows, `./vf` trên macOS/Linux)

```powershell
.\vf new video-cua-toi --title "Video của tôi" --product "Sản phẩm của tôi"   # thư mục projects/video-cua-toi/
# agent nghiên cứu rồi viết 01_research/brief.json và 02_plan/plan.json (schemas/*.json)
.\vf plan-validate video-cua-toi --json
.\vf flow-login                                                    # một lần: đăng nhập Google Flow trong hồ sơ Chrome riêng
.\vf gen video-cua-toi --step videos                               # render (nhiều cảnh song song, hỗ trợ nhiều tài khoản Flow)
.\vf edit video-cua-toi --json                                     # video hoàn chỉnh 04_edit/merged_master.mp4
.\vf retry video-cua-toi --scenes 3 --ref reference/mat-truoc.png  # tạo lại một cảnh lỗi
.\vf studio                                                        # Web Studio tại http://127.0.0.1:8765
.\vf verify ; .\vf check-clean ; .\vf new-workspace khach-hang-b   # kiểm tra cài đặt, thêm workspace
```
`vf -h` liệt kê mọi lệnh; mọi lệnh hỗ trợ `--json` và thoát với `0` thành công, `1` lỗi đầu vào, `2` lỗi lúc chạy.

## Bố cục Core

```text
vf.py, flow_web_studio.py   entrypoint mỏng         vforge/cli      lệnh (mỗi họ lệnh một module)
vforge/config               giá trị mặc định        vforge/core     paths, integrity, workspace, database ...
vforge/flow                 tự động hoá Google Flow vforge/media    ghép ffmpeg, giọng đọc
vforge/studio               Web Studio (FastAPI)    vforge/research playbook, evidence, keywords ...
schemas/  examples/  templates/workspace/  integrations/  tests/  docs/  setup.ps1  setup.sh  VERSION  CHANGELOG.md
```
Sửa chính toolkit: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Dành cho AI agent: [AGENTS.md](AGENTS.md). Nâng cấp từ 1.x: xem `CHANGELOG.md` (2.0.0, mục "Chuyển đổi").

## Bảo mật

`.env`, `flow_cookies.txt`, `*.db`, hồ sơ Chrome và media sinh ra nằm trong workspace và bị git bỏ qua; **không bao giờ commit cookie hay API key**. Web Studio chỉ nghe `127.0.0.1`, cần đăng nhập, chỉ phục vụ media cho phiên đã đăng nhập và chỉ từ thư mục dự án.

## Miễn trừ trách nhiệm

Dự án tự động hoá các dịch vụ web bên thứ ba bằng cookie tài khoản của chính bạn; hãy bảo đảm việc sử dụng tuân thủ điều khoản của các dịch vụ đó. TikTok, Google Flow/Veo và ElevenLabs là thương hiệu của chủ sở hữu tương ứng; dự án này không liên kết với họ.

## Giấy phép

[MIT](LICENSE)
