# Phân tích repo & lộ trình tối ưu thành "Agent-driven Tools"

> Bản phân tích dựa trên mã nguồn ở commit `5d98ba9` (+ các thay đổi chưa commit của agent khác: `.agents/`, `AGENT_GUIDE.md`, `CLAUDE.md`, sửa `flow_worker.py`, `database.py`…).
> Mục tiêu: biến repo thành bộ công cụ mà **AI agent (Claude Code, Antigravity) là "bộ não"**, code chỉ là "tay chân".

## 1. Hiện trạng theo 4 giai đoạn

| Giai đoạn | Code hiện có | Đánh giá |
|---|---|---|
| 1A. Nghiên cứu khi chưa có ý tưởng | **Không có.** `keyword_engine.py` chỉ ghép chuỗi từ khóa/URL tìm kiếm | Thiếu hoàn toàn |
| 1B. Bắt chước video viral | `download_tiktok.py` + `harvester.py` (tải, chấm điểm bằng metadata tên file) → `deconstructor.py` (analyze_reference của short-video-kit + Whisper + OpenCV) → `motif_synthesizer.py` | **Mạnh nhất**, nhưng phần tổng hợp mô-típ là template cứng |
| 2. Lên plan (prompt ảnh/video/voice) | `generator.py`, `genre_templates.py` | Template cứng theo SAIZA, agent không có chỗ "viết" |
| 3. Tạo ảnh → video → voice | `flow_generator.py`, `flow_studio_engine.py`, `flow_studio_app/flow_worker.py`, ElevenLabs trong `flow_worker.py` | **3 bản cài đặt trùng nhau**, mong manh |
| 4. Hậu kỳ | Sinh `edit-plan.md` rồi in lệnh cho `short-video-kit` | Chưa nối tự động, chưa kiểm tra kết quả |

## 2. Các vấn đề cốt lõi (xếp theo mức ảnh hưởng)

### P1. Code đang đóng vai "bộ não sáng tạo" bằng template cứng
- `keyword_engine.NICHE_KNOWLEDGE_BASE`: 27 chỗ nhắc SAIZA/lau sàn; sản phẩm khác rơi vào nhánh "fallback" câu chữ chung chung.
- `motif_synthesizer.build_niche_proven_motifs`: 3 mô-típ viết sẵn từng giây cho miếng lau sàn (17 chỗ).
- `generator._craft_voiceover_for_slot` / `_craft_image_and_video_prompts`: kho câu thoại và prompt gán cứng theo `motif_id`.
- `flow_studio_app/database.py`: 36 chỗ seed dữ liệu SAIZA/PapaCart.

**Hệ quả:** với sản phẩm khác, agent nhận đầu ra sai hoặc nhạt, và không có cách nào đưa nội dung hay hơn vào luồng. Khi agent đã là LLM, việc này phải đảo ngược: **agent viết nội dung theo schema, code kiểm tra và thực thi.**

### P2. Không có "bộ nhớ trạng thái" thống nhất cho agent
- Dữ liệu rải ở 4 nơi: `work_*/05_production_packs/*`, `studio_storage/proj_N`, `SAVED_GOOGLE_FLOW_MEDIA`, `flow_studio.db`.
- Hai kho trạng thái khác nhau (file JSON của `viral_cloner` và SQLite của Web Studio), nối bằng hàm seed một chiều.
- Script gắn cứng "Project 5" (`prepare_fixed_model_project5.py`).
- Agent mở phiên mới không biết "dự án đang ở bước nào, thiếu gì, lệnh kế tiếp là gì".

- `CLAUDE.md` / `AGENT_GUIDE.md` / `.agents/skills/viralforge-video` (do agent khác thêm) mô tả quy trình rất chi tiết nhưng **gắn cứng vào "Dự án 9 cảnh SAIZA" và `prepare_fixed_model_project5.py`**; nên viết lại theo quy trình chung (mục 3) và chuyển phần SAIZA thành ví dụ.
- Cookie Flow hết hạn ~2 giờ và phải báo người dùng dán lại; agent cần lệnh `vf flow doctor` để biết điều này trước khi chạy, thay vì phát hiện giữa chừng.

### P3. Ba bản trùng của bộ điều khiển Google Flow
`flow_generator.py` (CLI), `flow_studio_engine.py`, `flow_worker.py` đều tự mở Playwright, tự chứa selector, tự cấu hình 9:16/720p/x1. Khi giao diện Flow đổi, phải sửa 3 nơi. Chưa có `doctor`, chưa chụp ảnh lỗi chuẩn, chưa có trạng thái từng cảnh để chạy lại đúng chỗ hỏng.

### P4. Thiết kế hướng người dùng, không hướng agent
- Web Studio có đăng nhập, nhiều người dùng, phiên (`users`, `sessions`) — agent không cần, chỉ thêm bề mặt lỗi.
- `viral_cloner.py` có 5 chỗ `input()` tương tác — agent bị treo.
- Đầu ra là văn bản có emoji; không có JSON `status` để agent đọc, mã thoát chưa nhất quán.
- Hai giao diện web trùng ý nhau (`viral_cloner/web_ui.html` 872 dòng, `app.html` 1.342 dòng).

### P5. Giai đoạn 1 chưa có "khám phá" thật
`harvester` chỉ tải link/thư mục có sẵn; chấm điểm viral dựa tên file/metadata nên yếu. Chưa có Douyin, Facebook Reels ổn định, website/blog, Reddit, YouTube Shorts, Google Trends. Tải TikTok phụ thuộc API bên thứ ba (TikWM) — dễ chết.

### P6. Vệ sinh kỹ thuật
Không có test, `requirements.txt` chưa ghim phiên bản và còn thiếu (`yt-dlp`, `python-multipart`…), phụ thuộc ngầm vào venv của `short-video-kit`, giọng ElevenLabs mặc định ghi cứng trong code, cookie dán tay và hết hạn ~2 giờ.

## 3. Kiến trúc đề xuất: "File-based pipeline, agent là bộ não"

Nguyên tắc: **Agent quyết định và viết; công cụ thu thập, kiểm tra, thực thi.** Mọi giao tiếp qua file JSON có schema trong một thư mục dự án.

```
projects/<slug>/
  project.json            # manifest: bước hiện tại, trạng thái từng giai đoạn, cấu hình khóa (model, tỉ lệ, giọng)
  01_research/
    sources.jsonl         # mỗi nguồn: url, nền tảng, ghi chú, số liệu (agent thêm, tool tải/đo)
    refs/                 # video mẫu + anatomy tự động (Flow B)
    brief.json            # AGENT VIẾT: sản phẩm/chủ đề, USP, nỗi đau, góc viral, quy tắc tuân thủ
  02_plan/
    plan.json             # AGENT VIẾT: danh sách cảnh {image_prompt, video_prompt, vo_text, duration, refs, lock}
    edit-plan.md          # sinh từ plan.json
  03_assets/
    images/ videos/ voice/  + state.json (pending|running|done|failed theo từng cảnh)
  04_edit/
    project.json, output.mp4
```

CLI duy nhất `vf` (mọi lệnh không tương tác, có `--json`, mã thoát rõ):

| Lệnh | Việc của tool | Việc của agent |
|---|---|---|
| `vf new <slug>` / `vf status --json` | Tạo khung, báo bước kế tiếp + file còn thiếu | Đọc status đầu mỗi phiên |
| `vf research add <url>` / `vf research fetch` | Tải, đo (anatomy, Whisper, OpenCV), ghi `sources.jsonl` | Tìm nguồn bằng trình duyệt/WebSearch, quyết định giữ nguồn nào |
| `vf brief validate` | Kiểm tra schema, thiếu trường nào | Viết `brief.json` |
| `vf plan validate` | Kiểm tra tổng thời lượng, từ/giây của voice, lock nhất quán, ảnh tham chiếu tồn tại, quy tắc tuân thủ | Viết `plan.json` |
| `vf gen images\|videos\|voice [--scenes 3,4]` | Điều khiển Flow/ElevenLabs, chạy lại cảnh lỗi, lưu trạng thái | Duyệt ảnh trước khi tốn tín dụng video |
| `vf flow doctor` | Kiểm tra cookie, selector, chụp ảnh lỗi | Báo người dùng khi cookie hết hạn |
| `vf edit` | Gọi `short-video-kit` (`doctor`, `pacing_checker`, `plan_to_project`, render) | Chọn playbook, sửa edit-plan khi checker cảnh báo |

Giai đoạn 1 có **hai kỹ năng riêng cho agent**:
- **Discover** (chưa có ý tưởng): agent dùng trình duyệt/tìm kiếm, ghi nguồn vào `sources.jsonl`, tổng hợp `brief.json` kèm bằng chứng.
- **Clone** (bắt chước kênh viral): `vf research add <link>` → anatomy từng cảnh → agent viết `plan.json` bám nhịp cảnh gốc.

Giữ Web Studio nhưng **chỉ làm bảng theo dõi chỉ-đọc** (xem `project.json`, ảnh, video); bỏ đăng nhập/đa người dùng.

Chỉ dẫn cho agent: một `AGENTS.md` làm nguồn chính, `CLAUDE.md` trỏ vào nó, và mỗi giai đoạn một skill ngắn (Discover, Clone, Plan, Produce, Edit) theo mẫu `short-video-kit/CLAUDE.md` + `skill/`: "agent làm gì / tool làm gì / xong khi nào / hỏi người dùng ở đâu".

Cổng duyệt của người (tránh đốt tín dụng): sau `brief`, sau `plan`, sau `images`.

## 4. Lộ trình đề xuất

| Pha | Việc | Cỡ |
|---|---|---|
| 0 | Chốt thay đổi chưa commit của agent khác; thống nhất `AGENTS.md`/`CLAUDE.md`; ghim `requirements.txt` | S |
| 1 | Bỏ template nội dung cứng; định nghĩa JSON Schema cho `brief.json` và `plan.json`; viết `vf plan validate` | M |
| 2 | Cấu trúc `projects/<slug>/` + `project.json` + `vf status`; chuyển seed SAIZA/PapaCart thành ví dụ trong `examples/` | M |
| 3 | Gộp 3 bộ điều khiển Flow thành 1 module `flow/` (selector trong một file cấu hình, trạng thái từng cảnh, `flow doctor`, ảnh chụp lỗi) | L |
| 4 | Giai đoạn 1: `vf research add/fetch` (TikTok, Facebook Reels, Douyin, YouTube Shorts qua yt-dlp), chấm điểm viral bằng số liệu thật; skill Discover và Clone | M |
| 5 | Nối giai đoạn 4 (`vf edit` gọi short-video-kit, đọc kết quả checker) | M |
| 6 | Web Studio thu gọn thành bảng theo dõi chỉ-đọc; thêm test cho schema/validator | M |

## 5. Rủi ro cần quyết định

- **Điều khiển Flow bằng cookie + Playwright** là cách mong manh và có thể trái điều khoản của Google; Flow chưa có API chính thức. Nên có phương án dự phòng (Veo/Imagen qua Gemini API) nếu muốn ổn định lâu dài.
- Cào dữ liệu TikTok/Douyin/Facebook cũng trái điều khoản của các nền tảng; nên giới hạn ở mục đích nghiên cứu và không đăng lại nguyên video.
- Ảnh sản phẩm và nội dung SAIZA/PapaCart là thương hiệu thật; cần thay bằng ví dụ trung tính trước khi public.
