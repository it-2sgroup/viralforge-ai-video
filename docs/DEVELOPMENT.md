# DEVELOPMENT — sửa chính toolkit (vai trò DEVELOPER)

Đọc file này khi bạn **thêm tính năng hoặc sửa lỗi của toolkit**. Khi chỉ tạo video, bạn là OPERATOR: đọc `AGENTS.md` và **không sửa Core**.

## Nguyên tắc
1. Có hai bản code: **repo phát triển** (bản clone để sửa, trên nhánh riêng) và **Core đã cài** (`$VF_HOME`, chỉ đọc, do `setup` tạo). Không bao giờ sửa Core đã cài; sửa ở repo phát triển rồi cài lại bằng `setup`.
2. Dữ liệu chạy (dự án, DB, cookie, `.env`, hồ sơ Chrome, video) nằm trong **workspace**; code không bao giờ ghi vào Core. Mọi đường dẫn dữ liệu đi qua `vforge/core/paths.py` (`data_root()`, `kit_root()`, `safe_join()`, `ensure_in_workspace()`); không dùng `Path(__file__)` cho dữ liệu.
3. Mọi giá trị mặc định nằm trong `vforge/config/defaults.py`. Không viết tên sản phẩm, thương hiệu, ngành, thị trường hay đường dẫn tuyệt đối vào code, test, tài liệu; dữ liệu ngách là JSON (`examples/niches/` hoặc `<workspace>/niches/`).
4. Không hai phiên agent dùng chung một thư mục: phiên **dev** làm trong repo phát triển, phiên **operator** làm trong workspace.
5. Không đổi hành vi khi refactor. Hành vi chỉ đổi trong commit riêng, có test, có dòng trong `CHANGELOG.md`.

## Quy trình
```powershell
git switch -c feat/<tên>            # hoặc fix/<tên>
$env:PYTHONUTF8 = "1"
python -m unittest discover -s tests -t . -v      # bộ test đầy đủ (khoảng 1 phút, không cần Google Flow)
python vf.py check-clean                          # trước khi commit: không có tệp lạ trong repo
```
`tests/__init__.py` đặt `VF_DEV=1` (cho phép lệnh vận hành chạy khi cây làm việc đang sửa dở) và `VF_ALLOW_LEGACY=1` (test dùng cách xác định đường dẫn cũ, đã chuyển hướng sang thư mục tạm). Hai biến này chỉ có tác dụng trong repo phát triển; Core đã cài bỏ qua chúng. Khi chạy tay lệnh vận hành trong repo phát triển đang sửa dở: `$env:VF_DEV = "1"`.

Viết lỗi → viết **test tái hiện trước** (phải đỏ trên code cũ) → sửa → xanh → commit. Test không bao giờ chạm dữ liệu thật hoặc ghi vào repo: dùng `sandbox()` trong `tests/parity/harness.py`.

## Thử như máy mới
```powershell
$T = "$env:TEMP\vf-try"
.\setup.ps1 -CoreHome "$T\core" -Venv "$T\venv" -Workspace "$T\ws" -WithExample -SkipDeps   # dùng Python đang có, không cài gì
& "$T\ws\vf.cmd" plan-validate demo-product --json
& "$T\ws\vf.cmd" check-clean
```
Trên macOS/Linux: `./setup.sh --core-home /tmp/vf-try/core --venv /tmp/vf-try/venv --workspace /tmp/vf-try/ws --with-example --skip-deps`. `setup` chỉ cài những gì đã **commit**. Xoá thư mục thử: gỡ chỉ đọc trước (`attrib -R "$T\*" /S /D` hoặc `chmod -R u+w`).

## Các lớp bằng chứng
| Lớp | Ở đâu | Bắt được gì |
|---|---|---|
| Unit/integration | `tests/test_*.py` | logic từng phần, kể cả server FastAPI thật qua HTTP |
| Parity golden | `tests/parity/` | thay đổi ngoài ý muốn của: văn bản `-h` mọi lệnh, route/model Studio, schema DB, luồng dự án, ghép ffmpeg |
| Repo sạch | `tests/parity/test_repo_stays_clean.py`, `tests/test_workspace.py`, `vf check-clean` | code vận hành ghi vào repo (kể cả bytecode) |
| Bảo vệ Core | `tests/test_core_protection.py` | niêm phong, cổng toàn vẹn, hook, `ensure_in_workspace`, cấu hình |
| Không tên chưa định nghĩa | `tests/test_undefined_names.py` | sót tên khi chuyển code giữa module |
| Hợp đồng | `tests/test_examples_contract.py` + `tests/contract/fingerprint.json` | đổi CLI/Studio/schema/layout mà không tăng `VERSION` |

Phần Playwright điều khiển Google Flow **không** kiểm thử tự động được: sau thay đổi ở `vforge/flow/{ui,ui_labels,render,chrome,cleanup}.py` hãy render thử 1 cảnh thật (cần `vf flow-login`; tốn tín dụng).

Từ 2.3.0 các quyết định quanh trình duyệt đã có test bằng bản giả (`tests/test_toolkit_reliability_230.py`: tải ảnh đủ độ phân giải, thu lại clip, khớp thẻ, thời gian chờ), nhưng việc Flow thật có trả đúng thẻ, URL kích thước đầy đủ (`=s0`) và prompt trên thẻ hay không chỉ kiểm được bằng một lượt render thật: sau khi sửa `imaging.full_res_candidates`, `matching.match_cards_for_collect` hoặc `render.collect_rendered_videos`, chạy thử `vf gen` 2 cảnh rồi `vf flow-collect`.

Máy dev macOS/Linux: dùng Python 3.12 đã cài đủ `requirements.txt` (ví dụ venv của Core: `~/.viralforge/venv/bin/python -m unittest discover -s tests -t .`). Bốn test phụ thuộc môi trường (`PIL` chưa cài, `/tmp` là liên kết tượng trưng tới `/private/tmp` trên macOS) có thể đỏ ngoài Windows mà không liên quan tới thay đổi của bạn: so với kết quả trước khi sửa.

## Khi nào đổi golden
- Commit refactor: golden **không được** đổi.
- Thay đổi có chủ ý: chụp lại đúng bộ golden bị ảnh hưởng và ghi lý do trong commit và `CHANGELOG.md`:
```powershell
python tests/parity/capture_golden.py --check            # xem lệch ở đâu
python tests/parity/capture_golden.py --only cli_help    # ghi lại một bộ
```

## Thay đổi hợp đồng công khai và phát hành
Hợp đồng = tên lệnh/cờ, endpoint/model Studio, `schemas/*.json`, `layout_version`, danh sách tệp sinh ra trong workspace. Quy trình: sửa code → cập nhật golden → tăng `VERSION` (semver: sửa lỗi = PATCH, thêm lệnh/cờ/trường = MINOR, đổi/xoá = MAJOR) → thêm mục `## [x.y.z]` trong `CHANGELOG.md` → `python tests/contract/update_fingerprint.py`. Phát hành: merge vào `main`, gắn tag `vX.Y.Z`; mỗi máy cập nhật bằng `setup.ps1 -Ref vX.Y.Z` (hoặc `./setup.sh --ref vX.Y.Z`) rồi `vf workspace upgrade` cho từng workspace.

## Thêm một thứ mới
- **Lệnh CLI:** tạo `vforge/cli/commands/<họ>.py` (hàm `cmd_x(args) -> int`), đăng ký parser và `handlers` trong `vforge/cli/main.py`. Truy cập dịch vụ dùng chung qua `C.<tên>` (`from vforge.cli import common as C`). Trả mã thoát `0/1/2`; hỗ trợ `--json`. Lệnh mới tự đi qua cổng toàn vẹn; chỉ thêm vào `integrity.EXEMPT_COMMANDS` nếu lệnh chỉ kiểm tra hoặc sửa chính bản cài.
- **Ghi tệp:** đường dẫn đến từ người dùng hoặc DB phải qua `paths.ensure_in_workspace()` (ghi) hoặc `paths.safe_join()` (đọc).
- **Giá trị mặc định mới:** thêm vào `DEFAULTS` (và `ENV_OVERRIDES` nếu cần) trong `vforge/config/defaults.py`.
- **Endpoint Studio:** `vforge/studio/server.py`; ghi dữ liệu phải qua kiểm tra quyền (`_require_project_write`, `_require_scene_write`).
- **Selector Google Flow:** chỉ trong `vforge/flow/ui.py` / `common.py`; chữ trên nút đặt trong `vforge/flow/ui_labels.py` (đủ tiếng Việt và tiếng Anh).
- **Tệp sinh ra trong workspace:** template trong `templates/workspace/`, khai báo ở `RENDERED_FILES` (làm mới được bằng `vf workspace upgrade`) hoặc `USER_FILES` (tạo một lần); tăng `LAYOUT_VERSION` khi bố cục đổi.

## Kiểm tra tay trước khi merge
`python vf.py -h`, `python vf.py check-clean`, thử cài như máy mới (mục trên), `vf studio` đăng nhập và xem một dự án. Không push nhánh hay merge `main` nếu người sở hữu repo chưa yêu cầu.
