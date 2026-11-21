# 📋 BỘ 2 TEMPLATE PROMPT CHUẨN ĐỂ GIAO VIỆC CHO AI AGENT (CLAUDE CODE / ANTIGRAVITY)

> Tài liệu này đúc kết **toàn bộ các yêu cầu thực chiến khắt khe nhất** đã được kiểm chứng để sản xuất video bán hàng/affiliate chất lượng cao bằng repo `viralforge-ai-video` (`vf.py`):
> - Thời lượng chuẩn TikTok/Reels (`30s–35s`), nhịp cắt nhanh dồn dập (`12–15+ cảnh`, mỗi phân cảnh `2.0s–2.5s`, tuyệt đối không cảnh nào quá `3.5s`).
> - Tốc độ phát hình ảnh tăng tốc **`1.55x` (`1.5x–1.6x`)**.
> - Khóa cố định Model AI trên Google Flow (**`Omni 1.2 Flash`** ở chế độ `Video · Thành phần · 9:16 · 720p · x1`) và khóa đồng nhất **`[CONSISTENCY LOCK]`** (cùng 1 người mẫu, cùng 1 bối cảnh, cùng 1 bao bì sản phẩm thật xuyên suốt mọi cảnh).
> - Phân tích chuẩn xác **vật lý thực tế của sản phẩm** (ví dụ: cơ chế hòa tan phẳng trong nước tĩnh, cơ chế tạo bọt, cơ chế làm sạch...) mà không bị AI vẽ hiệu ứng giả tạo.
> - Giọng đọc chính **Adam (Dominant, Firm — `pNInz6obpgDQGcFmaJgB`)** trên model **ElevenLabs v3 (`eleven_v3`)** có đầy đủ nhấn nhá và thẻ biểu cảm (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`), khớp thời lượng từng cảnh không cắt chữ.
> - Bắt buộc kiểm tra thị giác (`read_file`) toàn bộ ảnh First-Frame sau khi tạo và tự động chạy **`vf.py retry`** nếu có bất kỳ cảnh nào bị AI vẽ sai bao bì sản phẩm.

---

## 🟢 TEMPLATE 1: HƯỚNG NGHIÊN CỨU ĐA NỀN TẢNG & TỰ LÊN KỊCH BẢN (Khi CHƯA có link video mẫu)

*(Copy khung dưới đây, chỉ cần thay thông tin trong ngoặc vuông `[...]` rồi gửi cho Claude Code hoặc Antigravity)*:

```markdown
Hãy sử dụng bộ công cụ `vf.py` và `viralforge.py` trong repo `viralforge-ai-video` (đọc kỹ `AGENTS.md`) để nghiên cứu content viral đa nền tảng và sản xuất cho tôi một video AI thương mại hoàn chỉnh theo đúng thông số và quy trình 5 giai đoạn sau:

### 1. Thông tin sản phẩm & Đầu vào:
- **Slug dự án:** `[ví dụ: san-pham-moi-33s]`
- **Tên sản phẩm / Ngành hàng:** `[Nhập tên sản phẩm và công dụng chính]`
- **Điểm mạnh cốt lõi (USPs):** `[Nhập 3-4 điểm mạnh nổi bật nhất của sản phẩm]`
- **Hình ảnh sản phẩm tham chiếu đính kèm:**
  - Ảnh mặt trước bao bì chính (bắt buộc ưu tiên gắn cho các cảnh có xuất hiện bao bì): `[Đường dẫn ảnh 1, ví dụ: reference/pouch_front.png]`
  - Ảnh chi tiết sản phẩm bên trong / kết cấu: `[Đường dẫn ảnh 2]`
  - Ảnh cơ chế hoạt động của sản phẩm: `[Đường dẫn ảnh 3]`
- **Thời lượng video mục tiêu:** `30 – 35 giây` (chuẩn `33.5 giây`).
- **Số lượng phân cảnh:** `15 cảnh` (nhịp cắt nhanh, mỗi cảnh dài từ `2.0s – 2.5s`, tuyệt đối không có cảnh nào dài quá `3.5s`).
- **Tốc độ phát hình ảnh AI:** `1.55x` (trong khoảng `1.5x – 1.6x`).
- **Giọng đọc chính (ElevenLabs v3):** Giọng nam **Adam (Dominant, Firm — `pNInz6obpgDQGcFmaJgB`)** trên model `eleven_v3`.

### 2. Yêu cầu thực thi bắt buộc qua 5 giai đoạn (Làm tuần tự, không bỏ bước):

1. **Giai đoạn 1 (Nghiên cứu Content Viral đa nền tảng & Viết Brief):**
   - Khởi tạo dự án: `python vf.py new <slug> --scenes 15 --duration 33.5`
   - Chạy `python viralforge.py research-niche --idea "<tên sản phẩm>" --out projects/<slug>/01_research` và kết hợp tìm kiếm xu hướng viral trên các nền tảng (TikTok, Douyin, Facebook Reels, Shorts, Web) để tìm ra: Nỗi đau khách hàng đắt nhất, Hook thị giác 3 giây đầu (Mở đầu bằng kết quả hoàn hảo hoặc tương phản mạnh Trước/Sau), và Cơ chế vật lý đặc trưng nhất của sản phẩm.
   - Dùng `read_file` nhìn trực tiếp các ảnh sản phẩm thật của tôi để mô tả chính xác từng chi tiết bao bì (màu sắc, hình dáng, logo, họa tiết) vào `projects/<slug>/01_research/brief.json`, rồi kiểm tra bằng `python vf.py brief-validate <slug> --json`.

2. **Giai đoạn 2 (Thiết kế Plan 15 Cảnh Đồng Nhất Tuyệt Đối — `02_plan/plan.json`):**
   - Viết file `projects/<slug>/02_plan/plan.json` với đúng 15 phân cảnh nhịp nhanh (`2.0s – 2.5s/cảnh`), tuân thủ 4 quy tắc:
     * **Khóa đồng nhất (`[CONSISTENCY LOCK]`):** Mọi `image_prompt` và `video_prompt` từ Cảnh #01 đến Cảnh #15 BẮT BUỘC mở đầu bằng cùng một khối `[CONSISTENCY LOCK: Same character (...); same environment (...); same exact reference product (...)]` để giữ cố định 100% cùng 1 người mẫu (khuôn mặt, làn da, trang phục), cùng 1 bối cảnh không gian và cùng 1 bao bì sản phẩm xuyên suốt 15 cảnh.
     * **Đính kèm đúng ảnh sản phẩm (`ref_image_relpath`):** Mọi cảnh có nhắc tới bao bì/túi/hộp sản phẩm trong prompt BẮT BUỘC phải gắn `ref_image_relpath` là ảnh chụp mặt trước bao bì chính (tuyệt đối không gắn ảnh chỉ chụp phụ kiện rời làm AI tự bịa ra bao bì khác).
     * **Mô tả đúng vật lý thực tế của sản phẩm:** Mô tả rõ ràng cơ chế vật lý thật của sản phẩm (ví dụ: nếu là giấy tan phẳng trong nước tĩnh thì phải ghi rõ `floats flat on still clear water, edges soften and disperse into a translucent watercolor cloud with ZERO foam, ZERO bubbles, ZERO fizzing`). Không dùng từ `"stroke"` trong `video_prompt` (thay bằng `"pass"` hoặc `"glides smoothly forward"`).
     * **Lời thoại giọng Adam biểu cảm (`voiceover_vi`):** Mỗi câu thoại phải ngắn gọn súc tích khớp đúng `2.2s – 2.3s` (`<= 4.5 chữ/giây`) và bắt buộc có các thẻ nhấn nhá cảm xúc của ElevenLabs v3 (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`).
   - Chạy `python vf.py plan-validate <slug> --sync-db --json` và chỉnh sửa đến khi đạt `0 errors, 0 warnings`.

3. **Giai đoạn 3 (Tạo Video với Model Cố Định & Lồng Tiếng Adam ElevenLabs v3):**
   - Kiểm tra kết nối bằng `python vf.py flow-doctor --json` (nếu cookie Google Flow hết hạn 2h thì báo tôi dán lại ngay).
   - Chạy tạo video với model khóa cố định **`Omni 1.2 Flash`** (chế độ `Thành phần · 9:16 · 720p · x1` kèm ảnh tham chiếu sản phẩm): `python vf.py gen <slug> --step videos`.
   - Chạy tạo giọng đọc **Adam (`pNInz6obpgDQGcFmaJgB`)** trên `eleven_v3` và khớp thời lượng từng cảnh: `python vf.py gen <slug> --step voice`.

4. **Giai đoạn 4 (Hậu kỳ tăng tốc `1.55x` & Xuất gói `short-video-kit`):**
   - Chạy `python vf.py edit <slug> --speed 1.55 --json` để tăng tốc hình ảnh lên `1.55x`, ghép khớp với giọng đọc Adam chuẩn `-14 LUFS` thành `projects/<slug>/04_edit/merged_master.mp4` và xuất gói `edit-plan.md`.

5. **Giai đoạn 5 (BẮT BUỘC — Kiểm tra chất lượng thị giác & Retry cảnh lỗi bao bì):**
   - Dùng `read_file` xem trực tiếp toàn bộ 15 ảnh `projects/<slug>/03_assets/images/scene_01_first_frame.jpg` .. `scene_15_first_frame.jpg`.
   - Nếu phát hiện bất kỳ cảnh nào bị AI vẽ sai bao bì sản phẩm hoặc sai hiệu ứng vật lý, BẮT BUỘC chạy ngay lệnh:
     `python vf.py retry <slug> --scenes <số_cảnh_lỗi> --ref "<đường_dẫn_ảnh_bao_bì_mặt_trước>" --json`
     để render lại riêng cảnh đó với ảnh bao bì thật và tự động ghép lại vào `merged_master.mp4` đến khi cả 15/15 cảnh đều chuẩn 100%!
```

---

## 🔵 TEMPLATE 2: HƯỚNG PHÂN TÍCH & CLONE VIDEO VIRAL MẪU (Khi ĐÃ CÓ 1 hoặc nhiều link TikTok / Reels / 파일 `.mp4` mẫu)

*(Copy khung dưới đây khi bạn có 1 hoặc nhiều link video TikTok / Facebook Reels / Douyin mẫu muốn bắt chước góc quay, chuyển động và hiệu ứng)*:

```markdown
Hãy sử dụng bộ công cụ `vf.py` trong repo `viralforge-ai-video` (đọc kỹ `AGENTS.md`) để tải, giải phẫu từng khung hình của video mẫu dưới đây và tạo ra một video AI mới hoàn chỉnh tương tự bối cảnh, góc máy, chuyển động và hiệu ứng của video mẫu nhưng mang đúng sản phẩm và người mẫu đồng nhất của tôi:

### 1. Nguồn Video Mẫu & Hình Ảnh Sản Phẩm Thật:
- **Slug dự án:** `[ví dụ: clone-viral-15scenes-33s]`
- **Link Video Viral Mẫu (hoặc đường dẫn file .mp4):**
  - `[Dán 1 hoặc nhiều link TikTok / Facebook Reels / Douyin / Shorts vào đây]`
- **Mốc hiệu ứng đặc biệt cần soi kỹ từng khung hình (nếu có):** `[Ví dụ: Hãy cắt dày từng 0.5 giây ở đoạn từ giây thứ 10.0s đến 14.0s của video mẫu để xem chính xác cách sản phẩm tan/hoạt động thực tế rồi viết prompt mô tả đúng vật lý đó, không để AI tạo hiệu ứng sủi bọt giả]`
- **Hình ảnh sản phẩm thật của tôi (Bắt buộc đính kèm vào từng cảnh):**
  - Ảnh mặt trước bao bì chính: `[Ví dụ: work_saiza_max_kleen_30s/saiza_pouch_ref.png]`
  - Ảnh chi tiết bên trong / xấp sản phẩm: `[Ví dụ: work_saiza_max_kleen_30s/saiza_sheets_ref.png]`
  - Ảnh cơ chế hòa tan / sử dụng: `[Ví dụ: reference/saiza_ref_2_dissolve.jpg]`
- **Thông số đầu ra bắt buộc:**
  - **Tổng thời lượng:** `30 – 35 giây` (chuẩn `33.5 giây`).
  - **Số lượng cảnh:** Mở rộng và chia nhỏ thành **`15 cảnh`** (chuyển cảnh nhanh, mỗi phân cảnh chỉ từ `2.0s – 2.5s`, tuyệt đối không quá `3.5s/cảnh`).
  - **Tốc độ phát video AI:** Tăng tốc lên **`1.55x`** (`1.5x – 1.6x`).
  - **Giọng đọc chính:** Giọng nam **Adam (Dominant, Firm — `pNInz6obpgDQGcFmaJgB`)** trên model **ElevenLabs v3 (`eleven_v3`)**, nhất quán, có nhấn nhá và đầy đủ biểu cảm.
  - **Tái sử dụng source có sẵn (Tùy chọn):** `[Nếu có các cảnh đã tạo tốt từ dự án gần nhất, hãy kết hợp và chèn thêm các cảnh mới mà không cần render lại từ đầu các cảnh đã chuẩn]`.

### 2. Quy trình thực thi 5 giai đoạn bắt buộc:

1. **Giai đoạn 1B (Tải Video Mẫu, Bóc Băng Whisper STT & Trích Xuất Khung Hình Khóa):**
   - Chạy lệnh:
     `python vf.py research-add <slug> --urls "<link_video_mẫu>" --scenes 15 --target-duration 33.5 --speed 1.55`
   - Đối với đoạn có hiệu ứng vật lý quan trọng (như cảnh sản phẩm tan trong nước từ giây `10s–14s`), hãy dùng `ffmpeg` trích xuất thêm các frame cách nhau `0.5s` và dùng công cụ `read_file` **nhìn trực tiếp bằng mắt toàn bộ các ảnh Keyframe** cùng ảnh sản phẩm thật của tôi.
   - Ghi nhận đầy đủ góc máy, chuyển động camera, ánh sáng và cơ chế vật lý thật vào `projects/<slug>/01_research/brief.json`, sau đó chạy `python vf.py brief-validate <slug> --json`.

2. **Giai đoạn 2 (Lập Plan 15 Cảnh Bám Sát Video Mẫu & Khóa Đồng Nhất — `02_plan/plan.json`):**
   - Viết file `projects/<slug>/02_plan/plan.json` gồm 15 cảnh nhịp nhanh (`2.0s – 2.5s/cảnh`, tổng `33.5s`):
     * **Khóa đồng nhất Nhân vật + Bối cảnh + Sản phẩm (`[CONSISTENCY LOCK]`):** Mọi `image_prompt` và `video_prompt` của cả 15 cảnh phải có cùng tiền tố `[CONSISTENCY LOCK: ...]` ở đầu câu để khóa cố định cùng 1 người mẫu, cùng 1 trang phục, cùng 1 căn phòng và cùng 1 bao bì sản phẩm thật.
     * **Gắn chuẩn ảnh sản phẩm (`ref_image_relpath`):** Cảnh nào trong prompt có xuất hiện túi/bao bì sản phẩm thì BẮT BUỘC gắn ảnh mặt trước bao bì chính (`saiza_pouch_ref.png`) để AI không bao giờ tự sáng tạo ra bao bì khác.
     * **Viết lời thoại giọng Adam có nhấn nhá (`voiceover_vi`):** Bám sát nội dung viral của video mẫu nhưng viết bằng tiếng Việt tự nhiên, súc tích (`<= 4.5 chữ/giây`) và đính kèm các thẻ biểu cảm ElevenLabs v3 (`[excited gasp]`, `[exclaims]`, `[chuckles]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`).
   - Kiểm tra bằng `python vf.py plan-validate <slug> --sync-db --json` cho tới khi đạt `0 errors, 0 warnings`.

3. **Giai đoạn 3 (Render Video với Model Cố Định `Omni 1.2 Flash` & Tạo Giọng Adam `eleven_v3`):**
   - Kiểm tra `python vf.py flow-doctor --json`.
   - Chạy tạo video (khóa cố định model `Omni 1.2 Flash` + đính kèm ảnh tham chiếu sản phẩm từng cảnh): `python vf.py gen <slug> --step videos`.
   - Chạy tạo giọng đọc **Adam (`pNInz6obpgDQGcFmaJgB`)** và khớp thời lượng từng cảnh: `python vf.py gen <slug> --step voice`.

4. **Giai đoạn 4 (Hậu kỳ Tăng Tốc `1.55x` & Xuất Bộ Kit Edit Video):**
   - Chạy `python vf.py edit <slug> --speed 1.55 --json` để ghép 15 cảnh ở tốc độ `1.55x` khớp hoàn hảo với giọng đọc Adam (`-14 LUFS`) ra file `projects/<slug>/04_edit/merged_master.mp4` và xuất `edit-plan.md`.

5. **Giai đoạn 5 (BẮT BUỘC — Kiểm Tra Từng Ảnh First-Frame & Retry Cảnh Lỗi Bao Bì):**
   - Dùng `read_file` kiểm tra trực tiếp toàn bộ 15 ảnh `projects/<slug>/03_assets/images/scene_01_first_frame.jpg` .. `scene_15_first_frame.jpg`.
   - Nếu có bất kỳ cảnh nào bị sai lệch hình ảnh bao bì sản phẩm hoặc sai hiệu ứng vật lý so với ảnh mẫu và video mẫu, hãy chạy ngay:
     `python vf.py retry <slug> --scenes <số_cảnh_lỗi> --ref "<đường_dẫn_ảnh_bao_bì_chuẩn>" --json`
     để sửa lại riêng cảnh đó và tự động ghép lại video tổng hợp hoàn chỉnh cho tôi!
```
