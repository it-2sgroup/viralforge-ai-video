# 📋 2 MẪU PROMPT TỰ NHIÊN CHO NGƯỜI DÙNG (COPY, ĐIỀN `[...]`, GỬI CHO AGENT)

> Mở agent **trong thư mục workspace** của bạn (xem `AGENTS.md`, mục 0). Điền tên sản phẩm (hoặc dán link video mẫu và đính kèm ảnh sản phẩm) rồi gửi. Agent tự đọc `AGENTS.md` và chạy các bước kỹ thuật. Đây là **mẫu trung tính**: thay `[...]` bằng sản phẩm của bạn.
> Khuyến nghị đặt ảnh sản phẩm vào `reference/` của workspace trước khi gửi. Agent sẽ hỏi bạn trước khi tải video mẫu hoặc cài đặt phần mềm.

---

## 🟢 MẪU 1: TỰ NGHIÊN CỨU VÀ TẠO VIDEO MỚI (chưa có video mẫu)

```text
Hãy nghiên cứu xu hướng và nội dung viral trên các nền tảng cho sản phẩm [TÊN SẢN PHẨM] (ảnh sản phẩm thật tôi đã đặt trong thư mục reference/) để tạo cho tôi một video AI quảng cáo hoàn chỉnh dài khoảng [35 đến 40] giây. Trước khi lên kịch bản, hãy áp dụng các kỹ thuật quay thương mại có điểm nhấn thị giác mạnh (cận cảnh Macro bắt chi tiết bề mặt và kết cấu sản phẩm, góc nhìn thứ nhất POV thao tác chân thực, góc thấp tôn chất liệu, chuyển động máy mượt như push-in, pan, tracking). Nhịp cắt nhanh, khoảng [15] phân cảnh, mỗi cảnh không quá 3 đến 4 giây, tăng tốc độ phát video AI lên khoảng 1.5 đến 1.6 lần. Bố cục chuẩn: 3 giây đầu có Hook thị giác và câu hỏi đánh trúng tâm lý; phần giữa triển khai nỗi đau thực tế, giới thiệu sản phẩm, màn trình diễn [CƠ CHẾ HOẠT ĐỘNG CỦA SẢN PHẨM] rồi các cảnh kiểm chứng kết quả; kết thúc bằng CTA chốt đơn. Xuyên suốt mọi cảnh phải khóa cố định cùng một model tạo video, cùng một người mẫu, cùng một bối cảnh và luôn đính kèm ảnh sản phẩm thật để đúng 100% bao bì và hiệu ứng vật lý thực tế (không để AI tự sáng tạo bao bì khác hay hiệu ứng giả). Sau đó tạo giọng đọc ElevenLabs [TÊN GIỌNG] truyền cảm, nhất quán, có nhấn nhá và biểu cảm tự nhiên (excited gasp, exclaims, chuckles, cheerfully, sighs, giggles, laughs, shouting...) rồi lồng khớp vào từng cảnh. Khi tạo xong, hãy tự kiểm tra hình ảnh tất cả các cảnh; cảnh nào sai bao bì hoặc sai hiệu ứng thì tự retry riêng cảnh đó cho đến khi chuẩn rồi mới gửi tôi. Chạy server để tôi xem quá trình tạo video.
```

---

## 🔵 MẪU 2: BẮT CHƯỚC VÀ PHÂN TÍCH VIDEO VIRAL MẪU (đã có link TikTok / Reels / video mẫu)

```text
Đây là link video mẫu [DÁN 1 HOẶC NHIỀU LINK] cùng ảnh sản phẩm thật của tôi trong reference/. Hãy hỏi tôi xác nhận rồi tải video mẫu về, phân tích kỹ từng khung hình đắt giá, học các góc quay, chuyển động camera, ánh sáng và soi chi tiết đoạn hiệu ứng sản phẩm hoạt động thực tế (ví dụ từ giây [X] đến giây [Y]) để viết prompt mô tả đúng cơ chế vật lý thật đó, tránh hiệu ứng giả. Từ đó tạo cho tôi một video AI mới tương tự bố cục, góc quay, chuyển động và hiệu ứng nổi bật của video mẫu (Hook bắt mắt, demo thuyết phục, CTA chốt đơn), dài khoảng [35 đến 40] giây, chia khoảng [15] phân cảnh mỗi cảnh không quá 3 đến 4 giây, tăng tốc video lên khoảng 1.5 đến 1.6 lần. Có thể tái dùng các cảnh đã tạo tốt ở lần gần nhất, nhưng mọi cảnh phải khóa cố định model tạo video, đồng nhất người mẫu và bối cảnh, luôn đính kèm ảnh sản phẩm thật. Tạo giọng đọc ElevenLabs [TÊN GIỌNG] hay, nhất quán, có biểu cảm rồi ghép khớp vào video. Tạo xong hãy tự kiểm tra toàn bộ các cảnh, cảnh nào AI vẽ sai bao bì hoặc sai hiệu ứng thì tự retry sửa ngay để trả bản hoàn thiện nhất. Chạy server để tôi xem quá trình tạo video.
```

---

## Mẹo
- Bài học từ luồng cũ: cấu trúc **Hook → Vấn đề → CTA sớm → Re-hook → Demo → Kết quả → CTA cuối**; với sản phẩm cần chứng minh bằng hình, quay "thử thách thật" ngay trước ống kính thay vì chia đôi màn hình TRƯỚC/SAU (dễ bị quét vi phạm khi chạy Ads).
- Dự án mẫu để thử quy trình không tốn tín dụng: `vf workspace init <thư-mục> --with-example`.
