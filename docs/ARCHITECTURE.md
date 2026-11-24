# ARCHITECTURE

## Tổng quan
```text
 AI agent (bộ não) ──viết──▶ brief.json, plan.json ──▶ vf (CLI) ──▶ Google Flow (Playwright + Chrome cố định)
                                                         │              ElevenLabs v3 (requests)
                                                         ▼              ffmpeg (tăng tốc 1.55x, ghép)
                                         workspace: projects/, flow_studio.db, studio_storage/ ...
                                                         ▲
                                              Web Studio (FastAPI) đọc/ghi cùng DB và thư mục
```
Toolkit (repo) và dữ liệu (workspace) tách rời. `vforge/core/paths.py` là cửa duy nhất xác định "dữ liệu nằm đâu".

## Workspace
Tìm theo thứ tự: `--workspace`, `VF_WORKSPACE`, `workspace.json` ở thư mục hiện tại hoặc cha, `~/.viralforge/workspace`. Không có workspace (hoặc workspace hỏng, hoặc nằm trong repo) thì lệnh **từ chối chạy** kèm hướng dẫn; chế độ cũ (dữ liệu cạnh code) chỉ còn cho dev/test sau `VF_ALLOW_LEGACY=1`. Bố cục (giữ nguyên bố cục tương đối của chế độ cũ nên đường dẫn trong DB vẫn đúng sau khi migrate):
```text
workspace.json  AGENTS.md  CLAUDE.md  .claude/settings.json  vf.cmd  .env  flow_cookies.txt  flow_studio.db
projects/<slug>/{project.json, 01_research, 02_plan, 03_assets, 04_edit}    reference/   niches/
studio_storage/{chrome_flow_profile[_<id>], proj_<N>, quick_playground, .flow_browser*.lock}
downloads/  debug/  issues/  tools/short-video-kit/  SAVED_GOOGLE_FLOW_MEDIA/  .cache/pycache
```
`vf_boot.py` (nạp đầu tiên bởi `vf.py`, `viralforge.py`, `flow_web_studio.py`) đọc `paths.py` bằng đường dẫn tệp trước khi import package, để hướng bytecode vào `<workspace>/.cache/pycache` (hoặc không ghi bytecode) — repo không bị ghi `__pycache__` khi vận hành.

## Module
| Package | Vai trò | Ghi chú |
|---|---|---|
| `vforge/core` | `paths`, `workspace` (init/doctor/migrate), `database` (SQLite, người dùng, phiên), `console` (UTF-8 an toàn) | `database.PROJECT_ROOT/DB_PATH/MEDIA_STORAGE_DIR` lấy từ `paths` lúc import |
| `vforge/flow` | `tracker` (log/tiến độ), `lock` (khoá liên tiến trình theo tài khoản), `accounts`, `chrome` (hồ sơ cố định, xoay cookie, daemon), `ui` (mọi selector Flow), `matching` (3 tầng định danh cảnh, chia cảnh theo tài khoản), `render` (worker cảnh và quick playground), `cloud_cleanup`, `batch` (lập lịch nhiều dự án), `common`, `cleanup_tool`, `worker` (facade) | tham chiếu chéo đi qua tên module (`flow_lock.flow_browser_busy(...)`), tra lúc chạy nên test patch được ở module định nghĩa |
| `vforge/media` | `assemble` (tăng tốc, cắt, ghép), `voice` (ElevenLabs, khớp thời lượng) | mọi lệnh ffmpeg có timeout; lỗi từng cảnh được báo |
| `vforge/studio` | `server` (FastAPI, 34 route), `genre_templates`, `static/` (`index.html`, `styles.css`, `js/{api,dom,studio}.js`) | media cần phiên (cookie `vf_session` chỉ gửi tới `/media`); sửa dữ liệu cần là chủ hoặc admin |
| `vforge/research` | `keywords` (ngách là JSON), `harvester` (tải/chấm điểm video), `deconstructor` (nhịp cắt, Whisper, OpenCV, cần short-video-kit), `tiktok` | |
| `vforge/cli` | `common`, `commands/*`, `main`, `legacy` | `vf.py` và `viralforge.py` chỉ nạp boot rồi gọi `main()`/`legacy_main()` |

## Google Flow: các cơ chế đáng biết
- **Hồ sơ Chrome cố định** theo tài khoản (`chrome_flow_profile` cho tài khoản #1, `chrome_flow_profile_<id>` cho các tài khoản khác) + **khoá liên tiến trình** `*.lock` (JSON `{pid, owner, key, ts}`; khoá mồ côi của PID đã chết được thu hồi). Nhờ vậy CLI, Web Studio và daemon xoay cookie không bao giờ cùng mở một hồ sơ.
- **Fire-and-Collect:** bắn tối đa `--parallel-window` cảnh liên tiếp rồi thu kết quả; đối chiếu cảnh ↔ clip bằng (1) `FlowNetworkSniffer` (`operation.name → scene_id`), (2) chữ ký prompt sau khi cắt `[CONSISTENCY LOCK]`, (3) chỉ số thẻ.
- **Đa tài khoản:** `shard_scenes_across_accounts` chia cảnh của một dự án cho các tài khoản rảnh; `batch` chia nhiều dự án; một nhánh lỗi làm cả lượt báo lỗi.
- **Cookie:** `flow_cookies.txt` chỉ đồng bộ vào tài khoản mặc định (id nhỏ nhất); tài khoản khác lưu trong DB.

## Quyết định thiết kế
- Bố cục tương đối giữ nguyên khi đổi từ "dữ liệu trong repo" sang workspace ⇒ `migrate` chỉ sao chép, không viết lại DB.
- Chế độ cũ chỉ còn để dev/test (`VF_ALLOW_LEGACY=1`): bộ test dùng nó vì sandbox chuyển hướng các đường dẫn dữ liệu sang thư mục tạm.
- Lớp parity (`tests/parity`) chụp hành vi ở commit gốc; mọi thay đổi có chủ ý đều có dòng trong `CHANGELOG.md`.

## Giới hạn đã biết
- Không có test tự động cho phần điều khiển trang Google Flow (Playwright): cần render thử thật.
- Cookie Google lưu dạng văn bản thường trong DB và `flow_cookies.txt` của workspace (mã hoá lúc nghỉ chưa làm).
- `flow-cleanup` dùng trình duyệt riêng không qua khoá hồ sơ; Studio có bản riêng trong `cloud_cleanup.py` (hai cài đặt).
