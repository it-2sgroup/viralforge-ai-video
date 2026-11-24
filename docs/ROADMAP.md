# ROADMAP

Bản phân tích cũ (viết ở commit `5d98ba9`) đã được thay bằng file này. Trạng thái theo từng mục:

## Đã xong
- CLI duy nhất `vf` không tương tác, có `--json` và mã thoát `0/1/2`; cấu trúc dự án `projects/<slug>/`; `vf status`, `vf flow-doctor`.
- Schema `brief.json`, `plan.json` và `plan-validate` (khoá đồng nhất, bộ lọc Veo, tốc độ thoại, ảnh tham chiếu tồn tại, bao bì).
- Agent viết nội dung, code chỉ kiểm tra/thực thi: template cứng theo sản phẩm (`generator`, `motif_synthesizer`, dữ liệu SAIZA trong code) đã bỏ; dữ liệu ngách là JSON.
- Một bộ điều khiển Google Flow (`vforge/flow`), có khoá hồ sơ Chrome, đa tài khoản, render song song, `doctor`.
- Test: khoá, đa tài khoản, song song, parity golden, workspace, Studio qua HTTP, hợp đồng.
- Dữ liệu tách khỏi repo (workspace), repo luôn sạch khi vận hành; chuyển dữ liệu cũ bằng `workspace migrate`.
- Web Studio có xác thực media, phân quyền chủ dự án/admin, chống dò mật khẩu; giao diện tách gọn thành tệp tĩnh ES Modules (`vforge/studio/static/`) với cơ chế cập nhật từng thẻ cảnh không giật (Keyed DOM Reconciler).

## Còn lại (chưa làm, theo mức ưu tiên đề xuất)
1. **Kiểm thử phần Playwright** của Google Flow bằng trang giả hoặc ghi/phát lại, để đổi giao diện Flow không phải phát hiện bằng render thật.
2. **Giai đoạn 1 "khám phá" thật:** chấm điểm viral bằng số liệu thật, nguồn Douyin/Facebook Reels/YouTube Shorts/web ổn định; hiện `research-niche` chỉ sinh từ khoá và link tìm kiếm, `research-add` phụ thuộc API bên thứ ba (TikWM).
3. **Phương án dự phòng không dùng cookie** (Veo/Imagen qua API chính thức) cho độ ổn định lâu dài; cách hiện tại (cookie + Playwright) mong manh và có thể trái điều khoản của Google.
4. **Mã hoá cookie lúc nghỉ** và quản lý khoá.
5. Gộp hai cài đặt dọn cloud (`flow-cleanup` và `flow/cloud_cleanup.py`) sau khi có cách kiểm thử với Flow thật.
6. Web Studio: tách `vforge/studio/server.py` thành routers; dùng `PRAGMA user_version` cho migration; khi cần dựng timeline kéo-thả hoặc nhúng `@remotion/player` mới nâng cấp lên `React + Vite`.
7. Gỡ hẳn `VF_ALLOW_LEGACY` khỏi mã khi sandbox test chuyển sang workspace thật.

## Rủi ro cần nhớ
- Cào dữ liệu TikTok/Douyin/Facebook trái điều khoản của nền tảng; chỉ dùng cho nghiên cứu, không đăng lại nguyên video.
- Ảnh sản phẩm và nội dung thương hiệu là của chủ sở hữu thương hiệu; không đưa vào repo (ví dụ trong repo đều trung tính).
