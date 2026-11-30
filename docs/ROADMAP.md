# ROADMAP

Bản phân tích cũ (viết ở commit `5d98ba9`) đã được thay bằng file này. Trạng thái theo từng mục:

## Đã xong
- CLI duy nhất `vf` không tương tác, có `--json` và mã thoát `0/1/2`; cấu trúc dự án `projects/<slug>/`; `vf status`, `vf flow-doctor`.
- Schema `brief.json`, `plan.json` và `plan-validate` (khoá đồng nhất, bộ lọc Veo, tốc độ thoại, ảnh tham chiếu tồn tại, bao bì).
- Agent viết nội dung, code chỉ kiểm tra/thực thi: template cứng theo sản phẩm (`generator`, `motif_synthesizer`, dữ liệu thương hiệu trong code) đã bỏ; dữ liệu ngách là JSON.
- Một bộ điều khiển Google Flow (`vforge/flow`), có khoá hồ sơ Chrome, đa tài khoản, render song song, `doctor`.
- Test: khoá, đa tài khoản, song song, parity golden, workspace, Studio qua HTTP, hợp đồng.
- Dữ liệu tách khỏi repo (workspace), repo luôn sạch khi vận hành; chuyển dữ liệu cũ bằng `workspace migrate`.
- 2.0.0: Core cài cố định và chỉ đọc (`setup.ps1` / `setup.sh`, Windows/macOS/Linux), niêm phong SHA-256 + một cổng toàn vẹn cho mọi lệnh, hook Claude Code, cấu hình mặc định tập trung (`vforge/config/defaults.py`), gỡ nội dung gắn ngách khỏi code, nhãn Flow tiếng Việt/Anh, gộp hai bộ dọn cloud.
- Web Studio có xác thực media, phân quyền chủ dự án/admin, chống dò mật khẩu; giao diện tách gọn thành tệp tĩnh ES Modules (`vforge/studio/static/`) với cơ chế cập nhật từng thẻ cảnh không giật (Keyed DOM Reconciler).

## Còn lại (chưa làm, theo mức ưu tiên đề xuất)
1. **Kiểm thử phần Playwright** của Google Flow bằng trang giả hoặc ghi/phát lại, để đổi giao diện Flow không phải phát hiện bằng render thật.
2. **Giai đoạn 1 "khám phá" thật:** chấm điểm viral bằng số liệu thật, nguồn Douyin/Facebook Reels/YouTube Shorts/web ổn định; hiện `research-plan` chỉ sinh từ khoá và link tìm kiếm, `research-add` phụ thuộc API bên thứ ba (TikWM).
3. **Phương án dự phòng không dùng cookie** (Veo/Imagen qua API chính thức) cho độ ổn định lâu dài; cách hiện tại (cookie + Playwright) mong manh và có thể trái điều khoản của Google.
4. **Mã hoá cookie lúc nghỉ** và quản lý khoá.
5. Kiểm chứng nhãn tiếng Anh của `vforge/flow/ui_labels.py` và bộ dọn cloud gộp (`vforge/flow/cleanup.py`) trên Flow thật.
6. Web Studio: tách `vforge/studio/server.py` thành routers; dùng `PRAGMA user_version` cho migration; khi cần dựng timeline kéo-thả hoặc nhúng `@remotion/player` mới nâng cấp lên `React + Vite`.
7. Gỡ hẳn `VF_ALLOW_LEGACY` khỏi mã khi sandbox test chuyển sang workspace thật (hiện Core đã cài đã bỏ qua biến này).
8. Bảo mật Web Studio: tắt `POST /api/auth/register` mặc định, chỉ admin được dọn Flow cloud, token ngắn hạn chỉ-đọc cho OpenCut, escape các trường số trong `research.js`.
9. `research/deconstructor.py` trả `unknown` thay vì giá trị bịa khi OpenCV lỗi; `research-check` bắt đủ 6 điểm của ý tưởng.
10. Chạy thử `setup.sh` trên macOS và Linux thật.

## Rủi ro cần nhớ
- Cào dữ liệu TikTok/Douyin/Facebook trái điều khoản của nền tảng; chỉ dùng cho nghiên cứu, không đăng lại nguyên video.
- Ảnh sản phẩm và nội dung thương hiệu là của chủ sở hữu thương hiệu; không đưa vào repo (ví dụ trong repo đều trung tính).
