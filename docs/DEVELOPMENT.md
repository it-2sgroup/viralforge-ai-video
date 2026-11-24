# DEVELOPMENT — sửa chính toolkit (vai trò DEVELOPER)

Đọc file này khi bạn **thêm tính năng hoặc sửa lỗi của toolkit**. Khi chỉ tạo video, bạn là OPERATOR: đọc `AGENTS.md` và **không sửa repo**.

## Nguyên tắc
1. Repo là **toolkit cố định**: chỉ đổi khi có tính năng hoặc sửa lỗi có chủ đích. Dữ liệu chạy (dự án, DB, cookie, `.env`, hồ sơ Chrome, video) nằm trong **workspace** ngoài repo; code không bao giờ ghi vào repo.
2. Mọi đường dẫn dữ liệu đi qua `vforge/core/paths.py` (`data_root()`, `kit_root()`, `debug_path()`, `safe_join()`); không dùng `Path(__file__)` cho dữ liệu.
3. Không hai phiên agent dùng chung một thư mục: phiên **dev** làm trong repo trên nhánh riêng, phiên **operator** làm trong workspace.
4. Không đổi hành vi khi refactor. Hành vi chỉ đổi trong commit riêng, có test, có dòng trong `CHANGELOG.md`.

## Quy trình
```powershell
git switch -c feat/<tên>            # hoặc fix/<tên>
$env:PYTHONUTF8 = "1"
python -m unittest discover -s tests -t . -v      # bộ test đầy đủ (khoảng 40 giây, không cần Google Flow)
```
`tests/__init__.py` đặt `VF_DEV=1` (cho phép chạy lệnh vận hành khi cây làm việc đang sửa dở) và `VF_ALLOW_LEGACY=1` (test dùng cách xác định đường dẫn cũ, đã chuyển hướng sang thư mục tạm). Người vận hành không bao giờ cần hai biến này. Khi chạy tay lệnh `gen`/`edit`/`retry`/`batch` trong lúc repo đang sửa dở, dùng `--allow-dirty` hoặc `$env:VF_DEV = "1"`.

Viết lỗi → viết **test tái hiện trước** (phải đỏ trên code cũ) → sửa → xanh → commit. Test không bao giờ được chạm dữ liệu thật hoặc ghi vào repo: dùng `sandbox()` trong `tests/parity/harness.py` (thư mục tạm; nó cố tình báo lỗi nếu một đường dẫn cần chuyển hướng không tồn tại).

## Các lớp bằng chứng
| Lớp | Ở đâu | Bắt được gì |
|---|---|---|
| Unit/integration | `tests/test_*.py` | logic từng phần, kể cả server FastAPI thật qua HTTP |
| Parity golden | `tests/parity/` | thay đổi ngoài ý muốn của: văn bản `-h` mọi lệnh, route/model Studio, schema DB, luồng dự án, ghép ffmpeg |
| Repo sạch | `tests/parity/test_repo_stays_clean.py`, `tests/test_workspace.py` | code vận hành ghi vào repo (kể cả bytecode) |
| Không tên chưa định nghĩa | `tests/test_undefined_names.py` | sót tên khi chuyển code giữa module |
| Hợp đồng | `tests/test_p7_examples_schemas.py` + `tests/contract/fingerprint.json` | đổi CLI/Studio/schema/layout mà không tăng `VERSION` |

Phần Playwright điều khiển Google Flow **không** kiểm thử tự động được: sau thay đổi ở `vforge/flow/{ui,render,chrome}.py` hãy render thử 1 cảnh thật (cần `vf flow-login`; tốn tín dụng).

## Khi nào đổi golden
- Commit refactor: golden **không được** đổi.
- Thay đổi có chủ ý: chụp lại đúng bộ golden bị ảnh hưởng và ghi lý do trong commit và `CHANGELOG.md`:
```powershell
python tests/parity/capture_golden.py --check            # xem lệch ở đâu
python tests/parity/capture_golden.py --only cli_help    # ghi lại một bộ
```
- Plan thật của bạn (không đưa vào repo vì có thể chứa thương hiệu): `python tests/parity/capture_real_plans.py --projects <thư-mục-projects> --out <file-ngoài-repo>.json [--check]`.

## Thay đổi hợp đồng công khai
Hợp đồng = tên lệnh/cờ, endpoint/model Studio, `schemas/*.json`, `layout_version`. Quy trình: sửa code → cập nhật golden → tăng `VERSION` (semver: sửa lỗi = PATCH, thêm lệnh/cờ/trường = MINOR, đổi/xoá = MAJOR) → thêm mục `## [x.y.z]` trong `CHANGELOG.md` → `python tests/contract/update_fingerprint.py` (từ chối chạy nếu quên tăng `VERSION`).

## Thêm một thứ mới
- **Lệnh CLI:** tạo `vforge/cli/commands/<họ>.py` (hàm `cmd_x(args) -> int`), đăng ký parser và `handlers` trong `vforge/cli/main.py`. Truy cập dịch vụ dùng chung qua `C.<tên>` (`from vforge.cli import common as C`) để test patch được một chỗ. Trả mã thoát `0/1/2`; hỗ trợ `--json`.
- **Endpoint Studio:** `vforge/studio/server.py`; ghi dữ liệu phải qua kiểm tra quyền (`_require_project_write`, `_require_scene_write`).
- **Selector Google Flow:** chỉ trong `vforge/flow/ui.py` (và `common.py` cho phần dò DOM dùng chung).
- **Dữ liệu ngách:** JSON trong `examples/niches/` (ví dụ) hoặc `<workspace>/niches/` (của bạn), không viết vào code.

## Kiểm tra tay trước khi merge
`python vf.py -h`, `python viralforge.py -h`, `python vf.py workspace doctor`, `python flow_web_studio.py --workspace <ws>` đăng nhập và xem một dự án. Không push nhánh hay merge `main` nếu người sở hữu repo chưa yêu cầu.
