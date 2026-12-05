# ARCHITECTURE

## Tổng quan
```text
 AI agent (bộ não) ──viết──▶ brief.json, plan.json ──▶ vf (CLI) ──▶ Google Flow (Playwright + Chrome cố định)
                                                         │              ElevenLabs v3 (requests)
                                                         ▼              ffmpeg (tăng tốc, ghép)
                                         workspace: projects/, flow_studio.db, studio_storage/ ...
                                                         ▲
                                              Web Studio (FastAPI) đọc/ghi cùng DB và thư mục
```

## Ba nơi, ba vai trò
| | Repo phát triển | Core đã cài (`$VF_HOME`) | Workspace (`$VF_WORKSPACE`) |
|---|---|---|---|
| Là gì | bản clone để sửa toolkit | bản clone ghim theo tag/commit do `setup` tạo | mọi dữ liệu của một người / một nhóm |
| Mặc định | do bạn chọn | `~/.viralforge/core` | `~/viralforge-workspaces/<tên>` (`vf new-workspace`) |
| Ghi | chỉ người phát triển, trên nhánh riêng | **không ai** (chỉ đọc; chỉ `setup` cập nhật) | lệnh `vf`, Web Studio, agent làm video |
| Kiểm tra sạch | git (kể cả tệp lạ, tệp bị ignore không hợp lệ) | SHA-256 trong `.vf-install.json`, không cần git | — |

Môi trường Python nằm ngoài Core (`~/.viralforge/venv`). `vforge/core/paths.py` là cửa duy nhất xác định "dữ liệu nằm đâu"; `vforge/core/integrity.py` quyết định "Core có còn nguyên không".

## Workspace
Tìm theo thứ tự: `--workspace`, `VF_WORKSPACE`, `workspace.json` ở thư mục hiện tại hoặc cha, `~/.viralforge/workspace`. Không có workspace (hoặc workspace hỏng, nằm trong Core, hoặc chứa Core) thì lệnh **từ chối chạy** kèm hướng dẫn. Chế độ cũ (dữ liệu cạnh code) chỉ còn cho bộ test của repo phát triển (`VF_ALLOW_LEGACY=1`); Core đã cài bỏ qua biến này. Bố cục (layout 2):
```text
workspace.json  config.json  AGENTS.md  CLAUDE.md  .claude/settings.json  vf.cmd  vf.ps1  vf  .env  flow_cookies.txt  flow_studio.db
projects/<slug>/{project.json, 01_research, 02_plan, 03_assets, 04_edit}    reference/   niches/
studio_storage/{chrome_flow_profile[_<id>], proj_<N>, quick_playground, .flow_browser*.lock}
downloads/  debug/  issues/  edit_requests/  backups/  tools/short-video-kit/  SAVED_GOOGLE_FLOW_MEDIA/  .cache/pycache
```
`vf_boot.py` (nạp đầu tiên bởi `vf.py`, `flow_web_studio.py`) đọc `paths.py` bằng đường dẫn tệp trước khi import package, để hướng bytecode vào `<workspace>/.cache/pycache` (hoặc không ghi bytecode): Core không bao giờ có `__pycache__` khi vận hành.

## Bảo vệ Core (nhiều lớp)
1. **Luật cho agent:** `AGENTS.md` của Core và của workspace (sinh từ `templates/workspace/`).
2. **Hệ thống tệp:** `setup` đặt Core chỉ đọc (`attrib +R` trên Windows, `chmod -R a-w` trên macOS/Linux).
3. **Một cổng trong `vf`:** `main()` gọi `integrity.operating_block()` trước mọi lệnh (trừ `check-clean`, `verify`, `workspace`, `new-workspace`, `guard-hook`). Core đã cài mà khác bản niêm phong ⇒ chặn, không cờ nào mở được. Repo phát triển bẩn hoặc không có git ⇒ chặn, trừ khi `VF_DEV=1` (Core đã cài bỏ qua `VF_DEV`).
4. **Code tự kiểm tra:** mọi đường dẫn do người dùng hoặc DB đưa vào đi qua `paths.ensure_in_workspace()` / `paths.safe_join()`.
5. **Claude Code:** `.claude/settings.json` của workspace chặn Edit/Write vào Core, chặn đọc `.env`/cookie/DB, và gọi hook `vf guard-hook` (`vforge/core/guard_hook.py`) trước mỗi lệnh shell để chặn lệnh ghi vào Core, lệnh tắt bảo vệ, lệnh in bí mật. Hook phân tích từng lệnh con (dấu nháy, `;`, `&&`, `|`, `$( )`, chuyển hướng) và chỉ chặn khi lệnh thật sự đọc bí mật hoặc ghi vào Core; nó vẫn chỉ là heuristic; lớp 2 và 3 mới là lớp chặn thật.
6. **Git:** `.gitignore` chặn dữ liệu, bí mật, media; `vf check-clean` và `tests/parity/test_repo_stays_clean.py` bắt việc ghi vào repo.

## Cấu hình
`vforge/config/defaults.py` chứa mọi giá trị mặc định (tốc độ, thời lượng, số cảnh, model, giọng, âm lượng, cổng, ngôn ngữ, thị trường). Thứ tự ưu tiên: biến môi trường (kể cả trong `<workspace>/.env`) → `<workspace>/config.json` → mặc định. Không viết hằng số nghiệp vụ ở nơi khác.

## Module
| Package | Vai trò | Ghi chú |
|---|---|---|
| `vforge/config` | `defaults` | nguồn duy nhất của giá trị mặc định |
| `vforge/core` | `paths`, `integrity` (niêm phong, kiểm tra sạch, cổng), `guard_hook`, `browsers` (tìm Chrome/Edge/Chromium mọi OS), `workspace` (init/new/upgrade/doctor/verify/migrate), `database` (SQLite, người dùng, phiên), `campaigns`, `research`, `edit_requests`, `console`, `autonomy` (đọc `autonomy.json` do người dùng viết), `timing` (mốc thời gian trong `project.json`), `plan_identity` (khớp `project_id` của plan theo thư mục), `scene_media` (xoá và kiểm tra ảnh/clip của cảnh), `livesync` (chép từng tệp sang thư mục dự án ngay khi lưu, chữ ký `media-state` cho Studio, ghép master ở nền) | `database.PROJECT_ROOT/DB_PATH/MEDIA_STORAGE_DIR` lấy từ `paths` lúc import |
| `vforge/flow` | `tracker`, `lock` (khoá liên tiến trình theo tài khoản), `accounts`, `chrome` (hồ sơ cố định, xoay cookie, daemon), `ui` + `ui_labels` (selector và nhãn Flow tiếng Việt/Anh), `matching` (định danh cảnh theo 3 tầng, bỏ qua thẻ không chắc chắn; khớp cho `flow-collect`), `imaging` (chuẩn hoá và kiểm tra ảnh lưu từ Flow), `waits` (thời gian chờ thích ứng), `render`, `cleanup` (sao lưu rồi dọn Flow cloud), `campaign_project`, `video_models`, `batch`, `common`, `worker` (facade) | tham chiếu chéo đi qua tên module nên test patch được ở module định nghĩa |
| `vforge/media` | `assemble` (tăng tốc, cắt, ghép), `voice` (ElevenLabs, khớp thời lượng) | mọi lệnh ffmpeg có timeout; lỗi từng cảnh được báo |
| `vforge/studio` | `server` (FastAPI), `campaigns`, `editor_bridge` (OpenCut), `research_content`, `genre_templates`, `static/` | media cần phiên (cookie `vf_session` chỉ gửi tới `/media`); sửa dữ liệu cần là chủ hoặc admin |
| `vforge/research` | `playbook`, `evidence`, `keywords` (ngách là JSON), `harvester`, `deconstructor` (cần short-video-kit), `tiktok` | |
| `vforge/cli` | `main` (cây lệnh + cổng toàn vẹn), `common`, `svk_plan`, `commands/*` | `vf.py` chỉ nạp boot rồi gọi `main()` |

## Google Flow: các cơ chế đáng biết
- **Hồ sơ Chrome cố định** theo tài khoản (`chrome_flow_profile` cho tài khoản #1, `chrome_flow_profile_<id>` cho các tài khoản khác) + **khoá liên tiến trình** `*.lock` (JSON `{pid, owner, key, ts}`; khoá mồ côi được thu hồi). CLI, Web Studio và daemon xoay cookie không bao giờ cùng mở một hồ sơ.
- **Fire-and-Collect:** bắn tối đa `--parallel-window` cảnh rồi thu kết quả; đối chiếu cảnh ↔ clip bằng (1) `FlowNetworkSniffer` (`operation.name → scene_id`), (2) chữ ký prompt sau khi cắt `[CONSISTENCY LOCK]`, (3) chỉ số thẻ.
- **Đa tài khoản:** `shard_scenes_across_accounts` chia cảnh của một dự án cho các tài khoản rảnh; `batch` chia nhiều dự án; một nhánh lỗi làm cả lượt báo lỗi.
- **Mỗi chiến dịch một dự án Flow** (`campaign_project`), để ảnh tải lên của sản phẩm này không lọt sang video của sản phẩm khác.
- **Trình duyệt:** Chrome, rồi Edge, rồi Chromium đi kèm Playwright; nhãn nút có bản tiếng Việt và tiếng Anh (`ui_labels`).

## Giới hạn đã biết
- Không có test tự động cho phần điều khiển trang Google Flow (Playwright): cần render thử thật. Nhãn tiếng Anh trong `ui_labels.py` chưa được kiểm chứng trên Flow thật.
- Cookie Google lưu dạng văn bản thường trong DB và `flow_cookies.txt` của workspace (mã hoá lúc nghỉ chưa làm).
- `setup.sh` (macOS/Linux) mới được kiểm tra cú pháp; chưa chạy thật trên macOS/Linux.
- Thuộc tính chỉ đọc và hook không ngăn được một agent cố ý gỡ chúng bằng shell; khi đó niêm phong SHA-256 phát hiện và mọi lệnh `vf` bị chặn cho tới khi chạy lại `setup`.
