# demo-product — dự án mẫu trung tính

Dự án 4 cảnh (khoảng 15 giây) về một sản phẩm giả định, không thương hiệu thật. Dùng để thử quy trình mà không cần dữ liệu của bạn.

```text
examples/demo-product/
  project/                      → được chép vào <workspace>/projects/demo-product/
    project.json  01_research/brief.json  02_plan/plan.json
  reference/demo_product_front.png   → được chép vào <workspace>/reference/  (ảnh giả 64x64; thay bằng ảnh thật khi làm sản phẩm thật)
```

## Dùng
```powershell
python vf.py workspace init D:\project\viralforge-workspace --with-example
cd D:\project\viralforge-workspace
.\vf brief-validate demo-product
.\vf plan-validate demo-product --json      # hợp lệ, 0 lỗi, 0 cảnh báo
```
Muốn render thật cần phiên Google Flow (`.\vf flow-login`) và có thể tốn tín dụng: hỏi người dùng trước.

Khi viết `plan.json` cho sản phẩm của bạn: giữ nguyên **tiền tố `[CONSISTENCY LOCK: ...]` giống hệt ở mọi cảnh**, mỗi cảnh một `ref_image_relpath` tồn tại, lời thoại có thẻ cảm xúc `[excited gasp]`... Xem `schemas/plan.schema.json`.
