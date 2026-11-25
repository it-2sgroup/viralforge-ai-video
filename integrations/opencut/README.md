# Editor OpenCut cho Web Studio

Nút **Mở editor** của Web Studio (trang video, và dòng video đã xong trong trang chiến dịch) mở [OpenCut](https://github.com/OpenCut-app/OpenCut)
(trình chỉnh sửa video mã nguồn mở, MIT) chạy trên máy bạn. Trang `/studio-import` thêm vào OpenCut tải các clip của video theo thứ tự
cảnh, đặt nối tiếp trên timeline của một dự án mới rồi mở editor. Chỉnh xong thì xuất mp4 ngay trong OpenCut.

- Clip nạp vào là các cảnh đã **tăng tốc và cắt theo kịch bản** (`studio_storage/proj_<id>/_trimmed/`, thứ tự và độ dài đúng bản master);
  cảnh nào chưa có thì dùng clip gốc 8 giây. Giọng đọc không đi theo (bản master hiện chưa có giọng).
- Dự án OpenCut nằm trong **trình duyệt** (IndexedDB), không ghi ngược về Studio.
- Nút chỉ bật khi **mọi cảnh đã có clip**.

## Cài một lần

OpenCut có hai nhánh: nhánh chính đang viết lại bằng Rust (chưa dùng được), nên dùng **`opencut-classic`** (nhánh README của OpenCut khuyên dùng).
Cần Node.js. Hỏi người dùng trước khi tải về và cài (quy tắc của toolkit).

```powershell
git clone --depth 1 https://github.com/opencut-app/opencut-classic.git D:\tools\opencut-classic
cd D:\tools\opencut-classic
npm install --ignore-scripts --no-audit --no-fund --legacy-peer-deps
npm install onnxruntime-web@1.22.0-dev.20250409-89f8206ba4 onnxruntime-common@1.22.0-dev.20250409-89f8206ba4 --workspace @opencut/web --legacy-peer-deps --ignore-scripts
npm install drizzle-orm@0.44.2 postgres@3.4.5 pg@8.16.2 --legacy-peer-deps --ignore-scripts
git apply --ignore-whitespace <toolkit>\integrations\opencut\opencut-classic-build.patch
```

(OpenCut dùng `bun`; các lệnh trên dùng `npm` nên cần cài thêm vài gói thủ công. Bản `opencut-classic` hiện tại có sẵn lỗi:
hai hàm `isShortcutKey` và `isActionWithOptionalArgs` được import mà không tồn tại (lưu phím tắt sẽ lỗi khi chạy) và vài lỗi kiểu
khiến `next build` không qua. `opencut-classic-build.patch` bổ sung hai hàm đó và cho phép build bỏ qua các lỗi kiểu còn lại ở phần
editor không dùng tới: xác thực, nhãn dán, hàm hỗ trợ lưu trữ.)

Tạo `apps\web\.env.local` với giá trị giả cho máy cục bộ (phần soạn video không dùng cơ sở dữ liệu):

```text
NODE_ENV=development
NEXT_PUBLIC_SITE_URL=http://localhost:3100
NEXT_PUBLIC_MARBLE_API_URL=https://api.marblecms.com
DATABASE_URL="postgresql://opencut:opencut@localhost:5432/opencut"
BETTER_AUTH_SECRET=local_only_not_a_secret
UPSTASH_REDIS_REST_URL=http://localhost:8079
UPSTASH_REDIS_REST_TOKEN=local
MARBLE_WORKSPACE_KEY=local
FREESOUND_CLIENT_ID=local
FREESOUND_API_KEY=local
```

Chép trang nhập clip vào OpenCut:

```powershell
New-Item -ItemType Directory -Force D:\tools\opencut-classic\apps\web\src\app\studio-import | Out-Null
Copy-Item <toolkit>\integrations\opencut\studio-import-page.tsx D:\tools\opencut-classic\apps\web\src\app\studio-import\page.tsx
```

Khai báo đường dẫn trong workspace (file này không chứa bí mật; **không** ghi vào `.env`), tạo `<workspace>\editor.json`:

```json
{"opencut_dir": "D:/tools/opencut-classic", "port": 3100, "mode": "build"}
```

Khởi động lại Web Studio một lần (CORS chỉ cho phép đúng địa chỉ của editor). Từ đó bấm **Mở editor**: nếu OpenCut chưa chạy, Studio tự khởi động
rồi mở tab mới.

- **`mode: "build"` (mặc định):** chạy bản build sản xuất (`next build` một lần, sau đó `next start`): mở trong chưa đến 2 giây, ít lỗi vặt hơn.
  Lần đầu, hoặc sau khi `studio-import-page.tsx` / `next.config.ts` đổi, Studio tự build lại (khoảng 30 giây đến 3 phút, toast báo trước).
  Nhật ký ở `<workspace>\debug\opencut-build.log` (build) và `opencut.log` (server).
- **`mode: "dev"`:** chạy `next dev`, chỉ dùng khi cần sửa OpenCut. Dev và build dùng chung thư mục `.next`: không chạy cả hai cùng lúc.
- Cập nhật trang nhập clip: chép lại `studio-import-page.tsx` vào OpenCut, lần bấm nút tiếp theo sẽ tự build lại.

## Giới hạn đã biết

- Nút bấm → trang `/studio-import` dùng phiên đăng nhập Studio qua phần `#fragment` của địa chỉ (không gửi lên máy chủ, bị xoá khỏi thanh địa chỉ ngay).
- Bản xuất của OpenCut: H.264 + AAC, ví dụ video 9:16 dài 2 phút xuất khoảng 48 giây ở 720x1280.
- `opencut-classic` không còn được phát triển thêm; nếu OpenCut đổi API nội bộ, trang `studio-import-page.tsx` cần chỉnh theo.
