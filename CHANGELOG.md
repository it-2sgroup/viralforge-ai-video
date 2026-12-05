# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/), phiên bản theo [SemVer](https://semver.org/lang/vi/).
**Hợp đồng công khai** của toolkit gồm: tên lệnh và cờ CLI, endpoint và model của Web Studio, `schemas/*.json`, `layout_version` và các tệp sinh ra trong workspace.
Đổi hợp đồng bắt buộc tăng `VERSION`, thêm mục ở đây, rồi chạy `python tests/contract/update_fingerprint.py`.

## [2.4.0] - 2026-12-05

Ảnh và clip hiện lên ngay khi vừa tạo xong, không đợi hết bước. Nguyên nhân chậm: (1) Web Studio chỉ làm mới trang video theo bộ theo dõi nằm trong bộ nhớ của **chính server**, nên `vf gen` chạy từ dòng lệnh (cách agent làm) gần như không bao giờ làm trang tự cập nhật; (2) mỗi clip xong thì worker ghép lại cả video master đồng bộ (mã hoá lại mọi clip) trước khi gửi cảnh kế tiếp; (3) ảnh, clip chỉ được chép sang `projects/<slug>/03_assets/` khi cả bước kết thúc; (4) khung hình 0.2s bằng ffmpeg được làm trước khi công bố clip; (5) mỗi lượt dò Flow quét (bấm) từng thẻ, cách nhau 4.5s (ảnh) và 6s (video).

### Mới
- **`vforge/core/livesync.py`:** `mirror_scene_asset` chép **một** ảnh/clip sang `projects/<slug>/03_assets/` ngay khi lưu (ghi nguyên tử qua `.part`, cập nhật `state.json`); `media_state` tính chữ ký trạng thái media của một video; `LiveAssembler` dựng lại master **ở nền**, gộp yêu cầu, một bộ cho mỗi dự án; bước ghép cuối chờ nó xong.
- **`GET /api/projects/{id}/media-state`:** chữ ký rẻ (một truy vấn và vài `stat`) của ảnh, ảnh khung cuối, clip, master từng cảnh. Trang video của Studio dò mỗi **1 giây** và tải lại video ngay khi chữ ký đổi, bất kể tiến trình nào đã lưu (server, `vf gen`, `vf flow-collect`). `job-status` có thêm `media_seq` và `last_asset`; chu kỳ dò job từ 2.2s xuống 1.2s.
- **`vf sync <slug>`:** chép ép mọi ảnh, clip, master đã lưu sang `projects/<slug>/` (dùng sau lần chạy bị ngắt; bình thường worker tự làm từng cảnh).
- Cấu hình `flow_poll_image_ms` (2000) và `flow_poll_video_ms` (2500).

### Thay đổi hành vi
- Clip được ghi vào DB, chép sang thư mục dự án và báo `media_seq` **trước** khi trích khung hình 0.2s; ghi tệp qua `.part` rồi đổi tên nên không bao giờ có clip dở dưới tên chính thức.
- Vòng chờ video bỏ qua việc quét thẻ khi bộ nghe mạng đã có URL của cảnh đang chờ (kết quả chính xác), và chỉ quét khi có thẻ vừa render xong, hết thẻ đang xoay, hoặc mỗi lượt thứ ba.
- Quy định mới trong `AGENTS.md` (Giai đoạn 3): không gộp hay hoãn tải về cuối bước; báo người dùng từng cảnh xong.
- Đã thử trên Flow thật (1 ảnh, 2 video, tài khoản thường): ảnh 768x1364 xong sau khoảng 22 giây, clip tải về và hiện lên ngay khi Flow render xong (khoảng 40 giây mỗi clip).

### Sửa lỗi tìm thấy khi chạy Flow thật
- **Clip của cảnh 1 bị gán cho cảnh 2.** Flow ký lại URL mỗi lần thẻ được mở nên URL của clip đã lưu trông như "mới"; thẻ đó là thẻ mới duy nhất của lô một cảnh nên bị gán nhầm. Sửa: so URL bỏ phần chữ ký (`matching.url_key`); bộ khớp nhận `all_scenes` và không giao thẻ có nội dung là prompt của cảnh khác; kiểm tra tự động so clip theo 3 khung (đầu, giữa, cuối) bằng hash cảm nhận: cả ba giống nhau là lỗi `duplicate_clip` (`ok:false`, `suspect_scenes`), vì cùng một video được tải hai lần không trùng md5. Cảnh có đầu giống nhau (cùng bàn, cùng sản phẩm) không còn bị cảnh báo oan.

## [2.3.0] - 2026-12-05

Chạy từ A đến Z ít hỏi lại và ít lỗi hơn, rút ra từ 3 video thật của một chiến dịch. Mười ba cải tiến; phần điều khiển trình duyệt Google Flow (thu lại clip, lưu ảnh đủ độ phân giải) được kiểm thử bằng bản giả của Flow, **chưa chạy thử trên Flow thật** (cần `vf flow-login` và tốn credit): render thử vài cảnh trước khi tin hoàn toàn.

### Thay đổi hành vi (có thể thấy ngay)
- **Mặc định chạy tuần tự:** `parallel_window` từ 5 xuống **1** (`FLOW_PARALLEL_WINDOW` / `config.json` vẫn đổi được). Ảnh luôn tạo từng cảnh một, vì Flow không cho biết ảnh nào của cảnh nào. Bộ khớp (`vforge/flow/matching.py`) không còn đoán theo thứ tự thẻ khi nhiều cảnh chờ cùng lúc, không gán thao tác không đọc được cho "cảnh gửi sau cùng" khi có nhiều cảnh đang chạy, và không bao giờ giao lại một URL đã biết/đã lưu. Thẻ không chắc chắn được để nguyên (thu lại bằng `flow-collect`).
- **Tài khoản bị tắt (`status = 'disabled'`) không còn được chọn** làm tài khoản mặc định hay theo `--account`.
- **`plan-validate` đồng bộ theo thư mục:** `plan.json` mang `project_id` của video khác (chép plan sang) được đặt lại theo `project.json` kèm cảnh báo, thay vì ghi đè cảnh của video kia.
- **`guard-hook` thu hẹp:** phân tích lệnh theo từng lệnh con (dấu nháy, `;`, `&&`, `|`, `$( )`, chuyển hướng) và chỉ chặn khi lệnh thật sự đọc/in/sao chép bí mật hoặc ghi vào Core. Tên tệp bí mật trong nội dung commit, `echo`, mẫu `grep`, `.env.example`, hay thư mục Core chỉ được liệt kê/đọc không còn bị chặn. Thêm: không ghi được `autonomy.json`. Workspace cũ cần `vf workspace upgrade` để nhận thêm luật deny.
- `project.json` có thêm khoá `timings` (và `research_waiver` khi dùng `--script-provided`).

### Mới
- **Ảnh lưu đúng chất lượng (`vforge/flow/imaging.py`):** thử bản đủ độ phân giải trước (`=s0`), lưu JPEG thật (không còn WebP đội đuôi `.jpg`), cắt bản đầu của ảnh ghép lặp (phân biệt với ảnh ngang thật bằng so điểm ảnh), ép tỉ lệ khung của dự án (lệch tới 8% thì cắt giữa), từ chối ảnh dưới `min_image_short_side` (mặc định 540, cấu hình được). `ensure_clean_rgb_png` dùng ffmpeg khi không có Pillow.
- **Kiểm tra tự động sau mỗi lượt `gen`:** `media_issues` và `suspect_scenes` (trùng md5, gần trùng, sai tỉ lệ, quá nhỏ, đuôi sai); `ok:false` (mã 2) khi có lỗi mức `error`. Máy không đánh giá được nội dung có khớp prompt: dùng `vf checklist`.
- **Thời gian chờ thích ứng (`vforge/flow/waits.py`):** kéo dài khi Flow còn thẻ đang xoay và mỗi clip xong; học từ thời gian clip đã thấy; trần `flow_video_max_wait_sec` (900s). Hết giờ thì thử thu lại clip có sẵn trước khi bỏ cuộc.
- **`vf flow-collect <slug> [--scenes] [--all] [--account]`** và **`vf gen --step videos --collect`:** tải clip Flow đã render cho cảnh chưa có clip (khớp theo prompt rồi khung đầu, bỏ qua thẻ mơ hồ), không gửi gì lên Flow nên không tốn credit. `gen` tự thu lại trước khi render lại cảnh thiếu.
- **`vf images-clear <slug> --scenes ...|--all [--include-clips]`**, **`vf gen --force-images`**, **`vf retry --force-images|--images-only`:** xoá ảnh ở mọi bản sao (DB, `studio_storage`, bộ nhớ đệm PNG, thư mục dự án) để ảnh lỗi không bị khôi phục; `--images-only` giữ nguyên clip.
- **`vf preflight [<slug>]`:** gọi thử ElevenLabs thật (khoá, giọng, giới tính `--voice-gender`, ký tự còn lại so với lời thoại), phiên Flow, tài khoản bị tắt, ffmpeg, `short-video-kit`, `plan.json` (cùng kết quả với `plan-validate`); báo mọi thiếu sót một lần, không in khoá. `--offline`, `--skip-voice`, `--skip-flow`, `--need-kit`.
- **`<workspace>/autonomy.json` + `vf autonomy`:** việc người dùng đã đồng ý sẵn (`allow_reference_download`, `skip_research_depth_gate`, `fallback_voice_id`, `max_retries`). Chỉ người dùng viết; `vf autonomy` chỉ đọc. `fallback_voice_id` được dùng khi ElevenLabs từ chối giọng chính (400/402/403/404); `max_retries` điều khiển số lần `gen` tự thử lại cảnh thiếu.
- **`vf plan-validate --script-provided --reason "..."`:** chế độ kịch bản có sẵn, ghi `research_waiver` (kèm lý do) vào `project.json` và bỏ cổng độ sâu nghiên cứu cho video đó.
- **`vf flow-accounts disable|enable|remove <id>`** (`remove` cần `--yes`, `--delete-profile` xoá cả hồ sơ Chrome).
- **`vf compose <slug>`** (`vforge/media/compose.py`): bìa ghép 3 ảnh với chữ lớn, phụ đề từ lời thoại (`.srt` + gắn cứng bằng libass), nhạc nền hạ nhỏ khi có giọng, chuẩn âm lượng; chữ tránh vùng hình in khai bằng `--avoid-box`. Nhạc: `synth:warm|bright|calm` (tự tạo bằng ffmpeg) hoặc `library:<tên>` trong `assets/music/library.json` chỉ khi `commercial_ok: true` kèm `license`. **Không kèm nhạc có bản quyền của bên thứ ba và không có giọng đọc offline dự phòng.**
- **`vf checklist <slug>`:** bảng ảnh để nhìn (ảnh, clip khung đầu/giữa/cuối, ảnh gốc cạnh khung từng cảnh), kiểm tra máy làm được, câu hỏi chỉ mắt trả lời được (mặc định trung tính theo sản phẩm; thêm bằng `--expect` hoặc khoá `checklist` trong `brief.json`), ghi kết quả bằng `--set <id>=pass|fail`. Xếp hạng độ lệch màu chỉ gợi ý nên xem cảnh nào trước, không phải kết luận.
- **`vf time <slug>`:** các lệnh dựng video (`gen`, `retry`, `edit`, `upscale`, `compose`, `flow-collect`, `plan-validate`...) tự ghi mốc thời gian vào `project.json`.
- Cấu hình mới: `parallel_window` (1), `flow_video_wait_sec`, `flow_video_max_wait_sec`, `flow_image_wait_sec`, `flow_image_max_wait_sec`, `min_image_short_side`, `voice_gender`.

### Giới hạn đã biết
- Thu lại clip chỉ cho video (ảnh trên Flow không có văn bản prompt để khớp). Khớp theo khung đầu dùng hash cảm nhận 64 bit nên chỉ chấp nhận khi một thẻ rõ ràng gần nhất.
- Bộ khớp an toàn hơn nhưng chạy song song vẫn chậm hơn dự kiến nếu Flow không lộ prompt: đó là chủ ý.

## [2.2.1] - 2026-12-04

Sửa lỗi thứ tự ưu tiên hình ảnh khi tạo Video trên Google Flow: khi cảnh đã chạy bước **Tạo ảnh AI** (`first_frame_relpath`), bước **Tạo video** luôn lấy **bức Ảnh AI đã tạo** để chuyển động hóa thay vì lấy nhầm ảnh sản phẩm gốc (`ref_image_relpath`).

### Sửa lỗi
- **`vforge/flow/render.py` (`_resolve_video_ingredient_images`, `_resolve_frames_pair`, `_save_completed_scene_video`):**
  - Sửa lỗi điều kiện `if not attach_imgs and use_first_frame` ở chế độ `Thành phần` (`Ingredients`): trước đây vì `ref_image_relpath` (ảnh sản phẩm gốc) luôn khác rỗng nên `first_frame_relpath` (Ảnh AI đã tạo ở Bước 1) bị bỏ qua hoàn toàn. Nay khi cảnh có Ảnh AI đã tạo và `use_first_frame=True`, hệ thống luôn lấy bức Ảnh AI đó làm đầu vào tạo video; chỉ khi chưa tạo Ảnh AI (hoặc người dùng bỏ tích `use_first_frame`) mới dùng ảnh sản phẩm gốc `ref_image_relpath`.
  - Khóa bảo vệ `first_frame_relpath` trong `_save_completed_scene_video`: khi tải video về (kể cả retry 1 cảnh đơn lẻ), không bao giờ cắt khung `0.2s` của video ghi đè xóa mất bức Ảnh AI gốc mà Bước 1 đã tạo.
- **CLI (`vforge/cli/commands/generate.py`, `vforge/cli/commands/retry.py`) & Web Studio (`studio.js`):**
  - `vf gen <slug> --step all` nay chạy đầy đủ chuỗi **Tạo Ảnh AI → Tạo Video từ Ảnh AI vừa tạo → Lồng tiếng**.
  - Nút `Retry video` trên Web Studio đọc đúng trạng thái ô tích `#useFirstFrameToggle` thay vì gắn cứng `use_first_frame: false`; lệnh `vf retry <slug>` giữ nguyên Ảnh AI đã tạo khi chỉ retry chuyển động video (và tự chạy lại cả `Ảnh AI → Video` khi người dùng đổi `--image-prompt` hoặc `--ref`).

## [2.2.0] - 2026-12-01

Bổ sung bộ công cụ render & nâng cấp chất lượng video từ **`720p` lên `1080p Full HD` (`1080x1920` / `1920x1080`)** cho cả dự án, từng cảnh lẻ và tệp video độc lập.

### Thay đổi hợp đồng & tính năng mới
- **Engine nâng chất lượng 720p → 1080p (`vforge/media/upscale.py`):**
  - 3 chế độ tích hợp sẵn trong `ffmpeg` (không cần tải thêm phần mềm):
    - `crisp` (mặc định): khử nhiễu nén nhẹ (`hqdn3d`) → nội suy `lanczos+accurate_rnd+full_chroma_int` → làm nét thích ứng tương phản (`cas`) + `unsharp` vi chi tiết → H.264 High Profile BT.709 (`crf 17`, `+faststart`).
    - `ultra`: khử nhiễu sâu (`nlmeans`/`hqdn3d`) + Lanczos full-chroma + CAS + mã hóa `slow` (`crf 16`) cho bản xuất quảng cáo chủ lực.
    - `fast`: Lanczos + CAS tốc độ cao để xem thử nhanh.
  - Hỗ trợ thêm chế độ `realesrgan` (siêu phân giải AI 2x rồi lấy mẫu xuống `1080p`) khi máy có cài sẵn `realesrgan-ncnn-vulkan` (`REALESRGAN_BIN` hoặc `<workspace>/tools/realesrgan/`).
- **Lệnh CLI mới `vf upscale` & cờ `vf edit --resolution 1080p`:**
  - `vf upscale <slug> [--preset crisp|ultra|fast|realesrgan] [--scenes 1,3 | --all-scenes] [--keep-720p] [--fps N] [--json]`: nâng `merged_master.mp4` (kèm bản sao lưu `720p` và xuất `04_edit/merged_master_1080p.mp4`) cùng các cảnh lẻ được chọn lên `1080p Full HD`.
  - `vf upscale --file <video.mp4> [--out <video_1080p.mp4>] [--preset ...] [--fps N] [--json]`: nâng bất kỳ tệp video `720p` nào nằm trong workspace lên `1080p`.
  - `vf upscale --check [--json]`: kiểm tra bộ lọc `ffmpeg` (`cas`, `hqdn3d`, `nlmeans`, `zscale`) và `realesrgan-ncnn-vulkan`.
  - `vf edit <slug> --resolution 1080p`: tăng tốc, cắt cảnh và ghép `merged_master.mp4` + gói `short-video-kit` trực tiếp ở độ phân giải `1080p Full HD` trong một lượt mã hóa duy nhất (hoặc đặt mặc định toàn workspace bằng `render_resolution: "1080p"` / `VF_RENDER_RESOLUTION=1080p`).
- **Web Studio (`vforge/studio/`):**
  - Thêm endpoint `POST /api/projects/{id}/upscale`, `POST /api/scenes/{id}/upscale`, tham số `AssembleReq.resolution`, và trường `merged_1080p_url`, `upscale_presets` trong `GET /api/projects/{id}`.
  - Bổ sung nút **"Nâng chất lượng 720p → 1080p Full HD"**, hộp chọn độ phân giải ghép (`720p` / `1080p Full HD`), chế độ nâng nét (`Crisp` / `Ultra` / `Fast`), nút `1080p` trên từng phân cảnh và nhãn tải `1080p Full HD` ở khung Video master.

## [2.1.0] - 2026-12-01

Trần thời lượng tối đa **6 giây mỗi cảnh**, gửi tối đa **5 ảnh tham chiếu** ở chế độ Thành phần, bổ sung chế độ **Khung hình Đầu → Cuối (`Frames`)** cho các cảnh biến đổi vật lý khó, và sửa lỗi không chọn được model tạo ảnh **Nano Banana Pro** trên Google Flow.

### Thay đổi hợp đồng & tính năng mới
- **Tối đa 6.0 giây mỗi cảnh (`max_scene_duration_sec = 6.0`):**
  - `schemas/plan.schema.json` (`1.1.0`), `vf plan-validate`, `plan_io`, `genre_templates` và Web Studio (`POST /api/projects/{id}/scenes`, `PUT /api/scenes/{id}`, ô nhập độ dài trên giao diện) khóa cứng `1.5s <= duration_sec <= 6.0s` (cấu hình qua `max_scene_duration_sec` / `MAX_SCENE_DURATION_SEC`).
  - Engine Google Flow (`vforge/flow/ui.py`, `vforge/flow/render.py`) chủ động điều khiển thanh trượt `<flow-duration-slider>` (Omni 1.2 Flash) và nút `4 giây` / `6 giây` (Veo 3.1) theo thời lượng cảnh (`FLOW_VIDEO_DURATION_SEC`), không bao giờ để mặc định `8 giây` của Flow.
- **Tối đa 5 ảnh tham chiếu mỗi cảnh (`max_ref_images = 5`):**
  - Tăng giới hạn ảnh tham chiếu ở chế độ `Thành phần` (`Ingredients`) từ 3 lên **5 ảnh/cảnh** (`ref_image_relpath` nối bằng `|` hoặc mảng `ref_image_relpaths`; cấu hình qua `max_ref_images` / `FLOW_MAX_REF_IMAGES`).
  - Thẻ phân cảnh trên Web Studio hiển thị danh sách chip ảnh tham chiếu (`#1..#5`) để gắn thêm hoặc gỡ từng ảnh trực tiếp.
- **Chế độ tạo video `Khung hình Đầu → Cuối` (`Frames` mode) cho cảnh khó:**
  - Thêm các trường mới cho từng cảnh trong DB, `plan.schema.json`, `plan-validate`, `plan-export`, `vf scene-model`, `vf retry` và API/UI Web Studio: `video_input_mode` (`auto` | `ingredients` | `frames`), `start_frame_relpath`, `end_frame_relpath`, `end_image_prompt`.
  - Khi bật `frames` và có `end_image_prompt` (chưa có file `end_frame_relpath`), bước tạo ảnh tự sinh thêm `scene_<id>_end_frame.jpg` có đính kèm khung hình đầu làm tham chiếu đồng nhất; bước tạo video tự chuẩn hóa ảnh WebP-trong-JPG sang PNG RGB chuẩn trước khi gắn vào hai ô `Bắt đầu` & `Kết thúc` của Google Flow. Cảnh dùng `Veo 3.1 - Quality` có ảnh đính kèm ở chế độ `auto` cũng tự chuyển sang `Khung hình` để tránh lỗi chip ảnh bị vô hiệu hóa ở `Thành phần`.
- **Sửa lỗi model tạo ảnh `Nano Banana Pro`:**
  - Sửa bộ chọn `<flow-menu-item>` trong `vforge/flow/ui.py` (trước đây lọc cứng `.model-select-option` nên bỏ sót toàn bộ mục menu ở tab Hình ảnh của Google Flow như `🍌 Nano Banana Pro`, `🍌 Nano Banana 2.1`, `🍌 Nano Banana 2 Lite`).
  - Thêm module `vforge/flow/image_models.py`, khôi phục biến môi trường `FLOW_IMAGE_MODEL`, thêm cờ `--image-model` cho `vf scene-model` & `vf retry`, và hộp chọn **Model tạo ảnh** trên từng cảnh cũng như trang Tạo nhanh của Web Studio (`QuickCreateReq.image_model`).

## [2.0.0] - 2026-11-30

Tách hẳn **Core** (code, cài cố định, chỉ đọc) khỏi **Workspace** (mọi dữ liệu), bảo vệ Core nhiều lớp, chạy trên Windows, macOS và Linux, và gỡ mọi nội dung gắn với một chủ đề khỏi code. Đây là bản phá vỡ tương thích (MAJOR): đọc mục "Chuyển đổi" bên dưới.

### Cài đặt và vị trí
- **Mới:** `setup.ps1` (Windows) và `setup.sh` (macOS/Linux) cài Core vào vị trí cố định `~/.viralforge/core` (đổi bằng `VF_HOME`, `-CoreHome`, `--core-home`), ghim theo tag/nhánh/commit (`-Ref`, `--ref`), tạo môi trường Python ngoài Core (`~/.viralforge/venv`), **niêm phong** Core (`.vf-install.json` chứa SHA-256 từng tệp), đặt Core **chỉ đọc**, tạo hoặc làm mới workspace rồi chạy `vf verify`. Chạy lại được nhiều lần (cập nhật, sửa lành). Không đổi cài đặt hệ thống, không ghi biến môi trường.
- **Mới:** `vf new-workspace <tên>` (tạo ở `$VF_WORKSPACES/<tên>` hoặc `~/viralforge-workspaces/<tên>`), `vf verify` (Python, thư viện, ffmpeg, trình duyệt, Core, workspace), `vf check-clean` (Core có đúng bản đã niêm phong/commit không; mã thoát 1 nếu không), `vf workspace upgrade` (làm mới launcher, luật agent, cài đặt Claude Code; sao lưu bản cũ vào `backups/templates-<giờ>/`; không đụng dữ liệu), `vf studio` (chạy Web Studio), `vf plan-export <slug>` (ghi cảnh đã sửa trên Studio ra `02_plan/plan.from-db.json`).
- **Đổi bố cục workspace (`layout_version` 2):** thêm `vf.ps1`, `vf` (sh, cho macOS/Linux), `config.json` (ghi đè giá trị mặc định), thư mục `niches/`, `edit_requests/`, `backups/`. Core vẫn đọc được workspace layout 1; `vf workspace doctor` nhắc chạy `vf workspace upgrade`.

### Bảo vệ Core
- **Đổi hành vi:** một cổng duy nhất trong `vf` kiểm tra Core trước **mọi** lệnh (trước đây chỉ `gen`, `edit`, `retry`, `batch`, `flow-cleanup`). Core đã cài khác bản niêm phong (tệp bị sửa, mất hoặc thêm) thì chặn, không cờ nào mở được. Repo phát triển có thay đổi chưa commit, tệp lạ hoặc tệp bị ignore không hợp lệ (dữ liệu, bí mật) thì chặn; không có git thì cũng chặn (trước đây cho qua).
- **Đã xoá:** cờ `--allow-dirty` của `gen`, `edit`, `retry`, `batch`, `flow-cleanup`. Người phát triển dùng `VF_DEV=1` trong repo phát triển; Core đã cài bỏ qua `VF_DEV` và `VF_ALLOW_LEGACY`.
- **Mới:** `.claude/settings.json` của workspace chặn Edit/Write/NotebookEdit vào Core, chặn đọc `.env`, `flow_cookies.txt`, `flow_studio.db`, `.initial_admin_password`, và gọi hook `vf guard-hook` trước mỗi lệnh sửa tệp hoặc shell: chặn ghi vào Core (cả cách viết đường dẫn của Git Bash/WSL), chặn bật `VF_DEV`/`VF_ALLOW_LEGACY`, chặn in bí mật.
- **Mới:** `paths.ensure_in_workspace()`; thư mục kết quả của `research-add`, `plan-export` đi qua nó. Đường dẫn clip đọc từ DB khi lồng tiếng và `profile_dir` tuỳ chỉnh của tài khoản Flow đi qua `safe_join` (không ra ngoài workspace). `plan-validate` từ chối ảnh tham chiếu là đường dẫn tuyệt đối hoặc ra ngoài workspace (cùng luật với bước render).
- Workspace chứa cả thư mục Core (thư mục cha của Core) nay bị từ chối khi phân giải, như lúc `init`.

### Cấu hình, không hard code
- **Mới:** `vforge/config/defaults.py` là nơi duy nhất giữ giá trị mặc định (tốc độ, thời lượng, số cảnh, khung hình, model ảnh/video/giọng, voice id, âm lượng, fps, cửa sổ song song, ngôn ngữ, thị trường, cổng). Thứ tự ưu tiên: biến môi trường → `<workspace>/config.json` → mặc định. Biến mới: `VF_LANGUAGE`, `VF_MARKET`, `VF_STUDIO_PORT`, `VF_EDITOR_PORT`, `FLOW_PARALLEL_WINDOW`, `VF_HOME`, `VF_WORKSPACES`. `FLOW_IMAGE_MODEL` và `PORT` không còn được dùng.
- **Sửa lỗi:** `vf edit`, `vf retry`, `vf batch` luôn tăng tốc 1.55x vì mặc định của cờ `--speed` che mất `speed_multiplier` của dự án. Nay không có `--speed` thì dùng tốc độ của dự án.
- **Đổi hành vi:** gỡ nội dung gắn với một ngách khỏi code: khung kịch bản mặc định của Web Studio theo từng thể loại (trước là kịch bản lau dọn), brief mẫu của `vf new` (trước là căn hộ lát gạch và người mẫu cố định), luật tuân thủ quảng cáo và hashtag mặc định của nghiên cứu, từ bỏ qua khi so khớp prompt, giá trị mặc định `sheet_only_refs` (`sheets_ref`), chữ gợi ý trên giao diện. Thị trường và ngôn ngữ lấy từ cấu hình.
- **Đổi hành vi:** dự án mẫu `demo-product` thực hiện đúng ý tưởng được chọn (`c1`) thay vì ý đã bị loại, có `key_scene`; tài liệu và test dùng ví dụ trung tính, không còn tên thương hiệu thật.

### Google Flow
- **Mới:** `vforge/flow/ui_labels.py` gom chữ trên nút của Google Flow, bản tiếng Việt (như cũ) và tiếng Anh (**chưa kiểm chứng trên Flow thật**), để máy hoặc tài khoản dùng giao diện tiếng Anh không hỏng.
- **Đổi hành vi:** hai bộ dọn Flow cloud (`flow/cleanup_tool.py` của `vf flow-cleanup` và `flow/cloud_cleanup.py` của Studio) gộp thành `vforge/flow/cleanup.py`: một cài đặt, có khoá hồ sơ Chrome, dùng tài khoản mặc định, chỉ chạy khi đang ở trong một dự án Flow cụ thể; `vf flow-cleanup` báo `ok:false` khi hết phiên.
- **Đa nền tảng:** tìm Chrome/Edge/Chromium trên Windows, macOS, Linux (`vforge/core/browsers.py`); dự phòng Chromium đi kèm Playwright; chọn hết nội dung ô nhập bằng Ctrl hoặc Cmd; dọn khoá hồ sơ Chrome kiểu macOS/Linux (`Singleton*`) chỉ khi tiến trình đã chết; thông tin trình duyệt gửi cho Google khớp hệ điều hành thật.

### Đã xoá
- `viralforge.py` và năm lệnh cấp thấp `research-niche`, `analyze-url`, `plan`, `generate`, `postprod` (dùng `research-plan`, `research-add`, `plan-validate`/`plan-export`, `gen`, `edit`). `run_web_studio.bat` (dùng `vf studio`). Code chết: `paths.debug_path`, `keywords.save_research_profile`, các tên re-export không dùng trong `flow/worker.py`.

### Chuyển đổi (máy đã cài bản 1.x)
1. Cập nhật repo phát triển (hoặc clone mới), rồi cài Core: `.\setup.ps1 -Workspace <workspace-hiện-tại>` (macOS/Linux: `./setup.sh --workspace <workspace-hiện-tại>`). Workspace cũ được giữ nguyên dữ liệu; `vf.cmd`, `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json`, `.gitignore` được làm mới để trỏ vào Core mới (bản cũ nằm trong `backups/templates-<giờ>/`).
2. Từ đây mở agent trong workspace và dùng `.\vf` / `./vf`; repo phát triển chỉ để sửa toolkit (đặt `VF_DEV=1` khi chạy lệnh trong đó).
3. Thay lệnh cũ trong ghi chú, script của bạn: `python viralforge.py ...` → `vf ...`; `research-niche` → `research-plan`; `analyze-url` → `research-add`; `generate --project-id N` → `gen <slug>`; `postprod` → `edit <slug>`; `plan --export-json` → `plan-export <slug>`; bỏ `--allow-dirty`.
4. `.env` cũ vẫn chạy. Có thể xoá `FLOW_IMAGE_MODEL`, `PORT` (không còn dùng); đặt `VF_LANGUAGE`/`VF_MARKET` hoặc `config.json` nếu làm cho thị trường khác.
5. Dữ liệu cũ còn nằm trong thư mục repo (`studio_storage/`, `.env`, `flow_cookies.txt`, ...): chuyển sang workspace (`vf workspace migrate --from <repo-cũ> --dry-run`) rồi xoá khỏi repo; `vf check-clean` sẽ báo chúng là tệp lạ.

## [1.8.0] - 2026-11-25

Nút **Nhờ AI dựng**: người dùng bấm một nút trên trang video, Agent nhận yêu cầu và bắt đầu lên kế hoạch dựng video đó theo `short-video-kit`.

### Thay đổi hợp đồng
- **Mới:** bảng DB `edit_requests` (trạng thái `pending` → `claimed` → `done` | `failed`, hoặc `cancelled` khi chưa ai nhận) và brief Markdown `<workspace>/edit_requests/request_<id>_<slug>.md` (thông tin video, yêu cầu thêm, việc cần làm, bảng các cảnh, đường dẫn kit).
- **Mới:** `vf edit-request list|watch|show|claim|done|fail` (`watch` in một dòng cho mỗi yêu cầu mới để chạy làm tiến trình nền trong phiên của Agent; `--once`, `--interval`, `--timeout`).
- **Mới:** `POST /api/projects/{id}/edit-request` (409 nếu chưa đủ clip hoặc đã có yêu cầu đang mở), `GET /api/projects/{id}/edit-request`, `POST /api/edit-requests/{id}/cancel` (chỉ khi chưa có Agent nhận); `GET /api/projects/{id}` trả thêm `edit_request` (yêu cầu mới nhất).
- **Giao diện:** nút "Nhờ AI dựng" (bật khi đủ clip cho mọi cảnh) với hộp thoại nhập yêu cầu thêm; khi đã gửi thì nút thành "Hủy yêu cầu dựng", khi Agent nhận thì "Agent đang dựng...". Huy hiệu "Dựng bằng AI" hiện trạng thái và ghi chú kết quả, tự cập nhật mỗi 6 giây kèm thông báo khi Agent nhận, xong hoặc báo lỗi.
- **Tài liệu:** mục "Yêu cầu dựng từ nút Nhờ AI dựng" trong `AGENTS.md` hướng dẫn Agent theo dõi, nhận, làm và báo kết quả.

## [1.7.3] - 2026-11-25

`vf edit` xuất gói cho `short-video-kit` đúng định dạng và đúng lệnh của kit hiện tại (trước đây `plan_to_project.py` luôn báo lỗi).

### Thay đổi hợp đồng
- **Sửa lỗi:** `vf edit` gọi `plan_to_project.py --clips ...` nhưng kit hiện tại không còn cờ đó nên bước biên dịch `project.json` luôn lỗi (mã 2). Nay gọi với `--out`, `--platform tiktok`, `--playbook product-demo`, `--auto-camera` và `--voice audio/voice.mp3` khi có giọng.
- **Đổi hành vi:** `edit-plan.md` xuất theo định dạng của kit hiện tại (bảng `Scenes` có cột Start/End/Source/In/Type/Transition/Camera/Speed/Shot/Audio, bảng `Overlays`, mục `Voiceover script`) thay cho định dạng cũ `Shot List`/`Text Overlays`. Chữ nổi của cảnh thành lớp `title`. Chuyển cảnh hoặc chuyển động camera kit không hiểu thì để trống hoặc `cut` để kit tự chọn.
- **Đổi hành vi:** gói dùng `shot_NN.mp4` là bản đã tăng tốc và cắt đúng độ dài kịch bản (`studio_storage/proj_<id>/_trimmed/`), không còn chép clip gốc 8 giây rồi ghi độ dài ngắn hơn; cảnh nào thiếu bản đã cắt thì dùng clip gốc kèm cột `Speed` bằng tốc độ dự án.
- Kit được tìm ở `<workspace>/tools/short-video-kit` hoặc biến `SVK_ROOT` (có thể dùng liên kết thư mục tới bản kit sẵn có). Đã kiểm tra với một video thật (15 cảnh, khoảng 40 giây): kit biên dịch ra 15 cảnh, 13 lớp chữ, `pacing_checker` đạt (PASS).

## [1.7.2] - 2026-11-25

Giữ phiên Google Flow sống lâu hơn và báo ngay khi phiên chết (gói giảm thiểu; nguyên nhân Google thu hồi phiên chưa xác định được).

### Thay đổi hợp đồng
- **Đổi hành vi:** Chrome ngầm dùng để xoay cookie khai mình là Chrome thật (bỏ `HeadlessChrome` khỏi user agent và Sec-CH-UA, qua CDP `Emulation.setUserAgentOverride`) thay vì `HeadlessChrome/...`; cửa sổ đăng nhập (có giao diện) không đổi.
- **Đổi hành vi:** cookie nạp từ ngoài (`flow_cookies.txt`, dán Cookie-Editor) được **gộp** vào hồ sơ Chrome thay vì xoá sạch hồ sơ rồi nạp lại: không bao giờ ghi đè cookie hồ sơ đang giữ nếu nó hết hạn muộn hơn hoặc bằng bản nạp (tránh bản chụp cũ đè token xoay vòng mới).
- **Đổi hành vi:** chu kỳ xoay vòng mặc định 15 phút (trước đây 25 phút).
- **Đổi hành vi:** `flow_url_for` luôn dùng chỉ số tài khoản Google `/u/0/` (hồ sơ Chrome riêng chỉ có một tài khoản); `/u/3/` dán từ trình duyệt thường làm cửa sổ đăng nhập rơi vào trang chọn tài khoản mỗi lần.
- **API/Giao diện:** `GET /api/flow-accounts/rotation-status` trả thêm `needs_login`, `needs_login_accounts` và mỗi tài khoản có `consecutive_failures`, `last_ok_ts`; huy hiệu Flow trên đầu trang kiểm tra mỗi phút, chuyển đỏ "Phiên Flow đã hết · bấm để đăng nhập lại" kèm một thông báo, và tự trở lại bình thường khi phiên sống lại (trước đây chỉ hiện số cookie lưu trong DB nên vẫn xanh khi phiên đã chết).

## [1.7.1] - 2026-11-25

Nút **Mở editor** chạy OpenCut bằng bản build sản xuất thay vì `next dev`.

### Thay đổi hợp đồng
- **Đổi hành vi:** `POST /api/editor/start` mặc định (`mode: "build"` trong `editor.json`, hoặc biến `OPENCUT_MODE`) chạy `next build` khi chưa có bản build hoặc bản build cũ hơn trang `studio-import` / `next.config.ts`, rồi `next start`. `mode: "dev"` giữ cách cũ (`next dev`). Chỉ một lần build tại một thời điểm (bấm hai lần không build hai lần).
- **Đổi hành vi:** `GET /api/editor/status` trả thêm `mode`, `built`, `building`, `needs_build`; giao diện báo "đang build (1 đến 3 phút)" khi cần.
- **Mới:** `integrations/opencut/opencut-classic-build.patch` (thêm hai hàm bị thiếu `isShortcutKey`, `isActionWithOptionalArgs`; cho phép build bỏ qua lỗi kiểu còn lại) và hướng dẫn cài thêm `drizzle-orm`, `postgres`, `pg` trong README.
- **Phát hiện:** `opencut-classic` ở thời điểm này không qua được `next build` nếu không vá (15 lỗi kiểu), trong đó có lỗi chạy thật: lưu và đọc phím tắt gọi hàm không tồn tại.

## [1.7.0] - 2026-11-25

Nút **Mở editor**: mở video đã tạo xong trong trình chỉnh sửa OpenCut (chạy trên máy bạn), các clip tự nạp sẵn theo thứ tự cảnh.

### Thay đổi hợp đồng
- **Mới:** `GET /api/projects/{id}/editor-manifest` (danh sách clip theo thứ tự cảnh: ưu tiên bản đã tăng tốc và cắt đúng độ dài kịch bản `_trimmed/`, thiếu thì dùng clip gốc; `ready` chỉ true khi mọi cảnh có clip), `GET /api/editor/status`, `POST /api/editor/start` (tự khởi động OpenCut nếu đã cài mà chưa chạy). Cả ba cần đăng nhập.
- **Mới:** file cấu hình `<workspace>/editor.json` (`opencut_dir`, `port`, mặc định 3100; biến môi trường `OPENCUT_DIR`/`OPENCUT_PORT` ghi đè; không dùng `.env` vì đó là nơi chứa khoá bí mật).
- **Đổi hành vi:** Web Studio cho phép gọi API từ đúng địa chỉ của editor (CORS: chỉ `http://localhost:<port>` và `http://127.0.0.1:<port>`, chỉ GET, không cookie, header `Authorization`).
- **Mới:** `integrations/opencut/` (trang `studio-import-page.tsx` chép vào OpenCut, và `README.md` hướng dẫn cài `opencut-classic`). Token đăng nhập đi trong phần `#fragment` của đường dẫn, không gửi lên máy chủ và bị xoá khỏi thanh địa chỉ ngay.
- **Giao diện:** nút "Mở editor" ở hàng công cụ của trang video (chỉ bật khi đủ clip cho mọi cảnh) và ở dòng video đã xong trong trang chiến dịch.

## [1.6.1] - 2026-11-25

Sửa lỗi: chọn model trong Google Flow chưa bao giờ chạy với giao diện Flow hiện tại.

### Thay đổi hợp đồng
- **Sửa lỗi:** Flow hiện chọn model bằng nút menu (`aria-label="Chọn nhóm mô hình"`, mục `flow-menu-item`), không còn `mat-select`/`mat-option` như code cũ tìm; vì vậy việc "khóa model" bị bỏ qua âm thầm và Flow cứ dùng model đang chọn sẵn. Nay chọn đúng model qua menu (giữ đường cũ cho giao diện Flow cũ), chọn model ngay sau khi chọn tab Hình ảnh/Video, và trả về model Flow thực sự hiển thị. Đã thử trên Flow thật: chọn `Veo 3.1 - Quality` rồi trả lại `Omni 1.2 Flash`.
- **Sửa lỗi:** `omni-flash` chỉ khớp `Omni 1.2 Flash`, không còn khớp nhầm `Omni 1.1 Flash`; model ảnh cố định là `Nano Banana 2.1` (không còn khớp `Nano Banana Pro`).
- **Ghi chú chi phí (đo trên Flow, clip 8 giây):** Omni 1.2 Flash khoảng 24 tín dụng, Veo 3.1 - Quality khoảng 100 tín dụng (gấp hơn 4 lần), nên Veo chỉ dành cho cảnh quan trọng.

## [1.6.0] - 2026-11-25

Chọn model tạo video theo từng cảnh: cảnh quan trọng quyết định video viral dùng Veo 3 Quality, các cảnh còn lại dùng Omni 1.2 Flash.

### Thay đổi hợp đồng
- **Mới:** trường cảnh `key_scene` (bool), `key_reason` (vì sao cảnh quyết định video viral) và `video_model` (`auto` | `omni-flash` | `veo3-quality`) trong `plan.json` (schema `plan.schema.json`, tuỳ chọn) và cột DB cùng tên trong bảng `scenes` (thêm `video_model_used` = model Flow thực sự đã dùng cho clip hiện tại). Thứ tự quyết định: `video_model` chọn rõ một model thì dùng model đó; không thì cảnh `key_scene` dùng Veo 3 Quality; còn lại Omni 1.2 Flash. `plan-validate` chỉ ghi các trường có trong plan nên không xoá lựa chọn đã đặt trên Web Studio.
- **Mới:** `vf scene-model <slug> [--scenes 1,8,14] [--key | --no-key] [--reason "..."] [--model auto|omni-flash|veo3-quality]` (không cờ = xem lựa chọn hiện tại; ghi vào `plan.json` và DB, không cần `plan-validate` lại).
- **Đổi hành vi:** `plan-validate` báo lỗi nếu `video_model` không hợp lệ; cảnh báo khi video từ 5 cảnh trở lên chưa có cảnh quan trọng nào, cảnh 1 (hook) chưa dùng Veo 3 Quality, cảnh quan trọng thiếu `key_reason`, hoặc số cảnh Veo 3 Quality vượt mức khuyến nghị (một phần tư số cảnh, tối thiểu 2) vì tốn nhiều credit Flow.
- **Đổi hành vi:** `gen`, `retry`, `batch` và các nút tạo video của Web Studio nhóm cảnh theo model: render lần lượt từng nhóm (Omni 1.2 Flash trước), chọn đúng model trong Google Flow trước mỗi nhóm; không chọn được model yêu cầu thì ghi cảnh báo rõ và dùng model đang chọn (kết quả thật ghi ở `video_model_used`).
- **API/Giao diện:** `PUT /api/scenes/{id}` nhận `video_model`, `key_scene`, `key_reason` (400 nếu model sai); `GET /api/projects/{id}` trả thêm `video_models`, `premium_budget` và mỗi cảnh có `video_model_effective`; thẻ cảnh có hộp chọn "Model tạo video" và ô "Cảnh quan trọng (viral)", nhãn ★ ở cảnh dùng Veo 3 Quality, dòng "Clip hiện tại tạo bằng: ...", thanh đầu trang có "Cảnh Veo 3 Quality n/mức khuyến nghị".

## [1.5.0] - 2026-11-25

Mỗi chiến dịch tạo ảnh và video trong dự án Google Flow RIÊNG của nó. Trước đây mọi chiến dịch dùng chung một dự án Flow nên ảnh tải lên của các sản phẩm nằm lẫn nhau và video của sản phẩm này có thể chứa bao bì của sản phẩm kia (ví dụ bao bì sản phẩm A xuất hiện trong video sản phẩm B).

### Thay đổi hợp đồng
- **Đổi hành vi:** `gen`, `retry`, `batch` và các nút tạo ảnh/video của Web Studio mở dự án Flow của CHIẾN DỊCH (theo từng tài khoản Flow), tạo dự án mới tên `VF · <tên chiến dịch>` ở lần chạy đầu và ghi nhớ đường dẫn. Không bao giờ mở dự án dùng chung của tài khoản để render; không mở hoặc tạo được dự án thì lượt chạy dừng với lỗi rõ ràng (cookie hết hạn vẫn báo như cũ). Dự án Flow đã bị xoá được tạo lại tự động. "Tạo nhanh" (không thuộc chiến dịch nào) vẫn dùng dự án mặc định của tài khoản.
- **Mới:** `vf campaign flow-project <chiến-dịch> [--account N] [--set <url> | --forget]` xem, gắn thủ công một dự án Flow có sẵn (`https://flow.google.com/u/<n>/project/<id>`) hoặc bỏ liên kết (lần chạy sau tạo dự án mới; dự án cũ vẫn nằm trong Flow).
- **Mới:** bảng DB `campaign_flow_projects (campaign_id, account_id, project_url, project_title)`; `GET /api/campaigns/{id}` trả thêm `flow_projects`; trang chiến dịch hiện "Dự án Flow riêng" (liên kết mở dự án) hoặc "tự tạo khi chạy".
- **Sửa lỗi:** bước đính kèm ảnh tham chiếu tìm tệp đã tải lên theo tên có CHỨA chuỗi, nên `pouch_front.png` khớp cả `brand_b_pouch_front.png` và có thể đính nhầm ảnh sản phẩm khác. Nay ưu tiên tên khớp hoàn toàn; không có thì chọn tên gần nhất (ngắn nhất), không bao giờ chọn tên dài hơn chứa nó khi có tên khớp.

## [1.4.0] - 2026-11-25

Nghiên cứu sâu và rộng để ra kịch bản đột biến: kế hoạch nghiên cứu theo đợt, sổ chứng cứ có cấu trúc, phân tích khán giả và thị trường, ý tưởng chấm điểm, và cổng đo độ sâu chặn việc viết kịch bản khi nghiên cứu còn nông.

### Thay đổi hợp đồng
- **Mới:** `vf research-plan <slug> [--depth quick|standard|deep] [--idea ...]` (5 đợt nghiên cứu, truy vấn theo nền tảng và ngôn ngữ, kỹ thuật sáng tạo, mức tối thiểu cần đạt → `01_research/research_plan.json`); `vf source add|list <slug>` (sổ chứng cứ có cấu trúc: kind, platform, metrics, hook, structure, emotion, why_viral, takeaway, quotes, relevance; chống ghi trùng link; `--fetch [--with-comments N]` đọc thông tin công khai của trang, không tải video); `vf research-check <slug> [--depth ...] [--strict]` (đo độ sâu 0-100 theo từng tiêu chí, liệt kê `next_actions`, ghi `research_report.json`; `--strict` thoát 1 cho tới khi đạt).
- **Đổi hành vi:** khi dự án đã có `research_plan.json`, `plan-validate` báo lỗi nếu độ sâu chưa đạt (cờ mới `--skip-depth-check` chỉ dùng khi người dùng yêu cầu rõ); chưa có kế hoạch nghiên cứu thì chỉ cảnh báo. Dự án cũ không bị chặn.
- **Mới:** các bước nghiên cứu `strategy`, `insights`, `concepts` (cùng `init`, `sources`, `analysis`, `brief`, `plan`, `validate`); chặng "Nghiên cứu" của pipeline đếm 6 bước.
- **Mới:** file `01_research/insights.json` (nỗi đau có bằng chứng, mong muốn, phản đối, câu chữ khách dùng, đối thủ, góc bão hòa, khoảng trống) và `concepts.json` (ý ứng viên với hook, hook_pattern, twist, evidence, điểm 6 tiêu chí, ý được chọn và lý do loại các ý khác); schema `schemas/insights.schema.json`, `concepts.schema.json`, `source.schema.json`.
- **Mới:** `docs/RESEARCH.md` (cẩm nang: nghiên cứu ở đâu và bằng gì, mức độ sâu, 5 đợt, 10 kỹ thuật tạo ý tưởng đột biến, thang chấm, quy tắc trung thực); Giai đoạn 1 của `AGENTS.md` viết lại thành quy trình bắt buộc có vòng lặp đến khi đạt; dự án mẫu `examples/demo-product` có đủ bộ file nghiên cứu mức `quick`.
- **API/Giao diện:** `GET /api/projects/{id}/research` trả thêm `strategy`, `insights`, `concepts` và nguồn có cấu trúc; tab nghiên cứu có thêm khối "Kế hoạch nghiên cứu và độ sâu" (đồng hồ điểm, tiêu chí đạt/chưa, việc cần làm tiếp, các đợt và truy vấn), "Khán giả và thị trường", "Ý tưởng đột biến" (thẻ ý tưởng, thanh điểm, điểm đột biến, ý được chọn) và thẻ nguồn giàu thông tin.

## [1.3.0] - 2026-11-25

Giai đoạn nghiên cứu của AI Agent hiện trực tiếp trên Web Studio: từng bước, nhật ký hoạt động, rồi nội dung (nguồn, brief, kịch bản, mọi prompt), tách riêng từng chiến dịch, từng video final và từng cảnh.

### Thay đổi hợp đồng
- **Mới:** `vf step <slug> [<bước> --status pending|running|done|error|skipped --note "..."]` báo tiến độ nghiên cứu (các bước: `init`, `sources`, `analysis` tuỳ chọn, `brief`, `plan`, `validate`); không nêu bước thì liệt kê. `new`, `research-add`, `brief-validate`, `plan-validate` tự báo bước của chúng. Bước chưa báo nhưng đã có file (sources.jsonl, brief.json đã chỉnh, plan.json) được nhận là xong ("tự nhận từ file").
- **Đổi hành vi:** `vf new` đăng ký video vào DB Studio ngay (`project.json` có `db_project_id` > 0, kèm chiến dịch từ `--campaign`), nên video hiện trên giao diện từ giai đoạn nghiên cứu. `campaign add` vì thế liên kết ngay; `plan-validate` cập nhật đúng dòng đã đăng ký (không tạo dòng thứ hai); `--no-sync-db` vẫn không nạp cảnh nào. Chiến dịch tự tạo lấy tên của video lúc `vf new`.
- **Mới:** `GET /api/projects/{id}/research` (bước, nhật ký, nội dung đã nghiên cứu); `GET /api/projects/{id}` và `GET /api/campaigns/{id}` trả thêm `research`; dải pipeline của video có thêm hai chặng đầu `research` và `script` (`vf campaign show` cũng liệt kê); trạng thái video mới `research`.
- **Mới:** bảng `research_steps`, `research_events`, cột `projects.slug` (video cũ tự lấy lại slug từ `projects/<slug>/project.json`).
- **Giao diện:** tab "Nghiên cứu và kịch bản" trong trang video; nút "Nghiên cứu" ở mỗi video trong trang chiến dịch mở bảng tiến trình, nhật ký, nguồn, khung hình khóa, brief và kịch bản từng cảnh kèm prompt ảnh/video, lời thoại (có nút sao chép); làm mới 1-3 giây.
- **Bảo mật:** chỉ liên kết `http(s)` do Agent ghi mới bấm được; mọi chữ Agent ghi đều được thoát ký tự (có test kiểm bằng trình phân tích HTML).

## [1.2.1] - 2026-11-24

### Thay đổi hợp đồng
- **Mới (giao diện):** chuyển video sang chiến dịch khác hoặc chiến dịch mới: nút "Chuyển" trên thẻ chiến dịch 1 video, nút trên mỗi hàng video và trên thanh Bàn dựng (dùng `PUT /api/projects/{id}` với `campaign_id`).
- **Đổi (tương thích ngược):** `GET /api/campaigns` trả thêm `video_ids`. Cột `campaigns.auto` đánh dấu chiến dịch hệ thống tự tạo cho video chưa thuộc chiến dịch nào; chỉ chiến dịch `auto` bị xóa khi video cuối cùng rời đi, chiến dịch do người dùng tạo hoặc đã sửa luôn được giữ (thay cho cách đoán theo tên ở 1.2.0). Dữ liệu cũ được đánh dấu một lần: 1 video, cùng tên, không ghi chú, tạo cùng thời điểm với video.

## [1.2.0] - 2026-11-24

Đợt 2: lệnh `vf` biết về chiến dịch. Mỗi `projects/<slug>/` vẫn là MỘT video final; chiến dịch gom nhiều video và hiện ở tầng đầu của Web Studio.

### Thay đổi hợp đồng
- **Mới:** `vf campaign new|list|show|add` (chiến dịch lưu trong DB, gọi bằng slug hoặc id); `vf new --campaign <chiến dịch>`; `vf batch --campaign <chiến dịch> [--include-done]` (`batch` không còn bắt buộc nêu slug nếu có `--campaign`; video tạo từ Web Studio không có thư mục cục bộ được liệt kê ở `skipped_web_only_video_ids`).
- **Mới:** `project.json` có khóa tuỳ chọn `campaign` (slug); liên kết được ghi vào DB ở lần `plan-validate` đồng bộ đầu tiên. `vf status` trả thêm `campaign`.
- **Mới:** cột `campaigns.slug`; chiến dịch tạo tự động (video không chỉ định chiến dịch) và chiến dịch cũ được gán slug từ tên. Chuyển video sang chiến dịch khác tự xoá chiến dịch tự động bị trống (không ghi chú, cùng tên với video).
- **Mới:** các phản hồi `/api/campaigns*` có thêm `slug`.
- **Tương thích:** lệnh và cờ cũ không đổi; video tạo bằng `vf` trước đây đã có chiến dịch 1 video từ 1.1.0.

## [1.1.0] - 2026-11-24

Web Studio có thêm tầng **chiến dịch** phía trên video: chiến dịch → video final → pipeline của từng video.

### Thay đổi hợp đồng
- **Mới:** bảng `campaigns` và cột `projects.campaign_id`. Mỗi dòng `projects` vẫn là MỘT video final (worker render, ghép, giọng và lệnh `vf` không đổi). DB cũ được chuyển tự động: mỗi dự án có sẵn thành một chiến dịch 1 video, không gộp hay đoán nhóm; dự án tạo sau bằng code không biết chiến dịch (CLI `vf`) được trigger tự gán một chiến dịch riêng.
- **Mới:** endpoint `GET/POST /api/campaigns`, `GET/PUT/DELETE /api/campaigns/{id}` (GET trả tiến độ từng chặng Ảnh/Video/Giọng/Ghép của mỗi video), `POST /api/projects/{id}/duplicate` (nhân bản video: giữ kịch bản và prompt, bỏ media).
- **Đổi (tương thích ngược):** `POST /api/projects` nhận thêm `campaign_id` (bỏ trống = chiến dịch mới 1 video); `PUT /api/projects/{id}` nhận thêm `campaign_id` để chuyển video sang chiến dịch khác; `GET /api/projects` và `GET /api/projects/{id}` trả thêm thông tin chiến dịch.
- **Giao diện:** tab "Chiến dịch" (lưới chiến dịch, bấm vào xem danh sách video và pipeline từng video, bấm tiếp vào video để mở Bàn dựng), điều hướng bằng `#/campaigns`, `#/campaign/<id>`, `#/video/<id>`.

## [1.0.0] - 2026-11-24

Bản dọn kiến trúc: repo trở thành toolkit cố định, mọi dữ liệu chạy nằm trong **workspace** ngoài repo.

### Thay đổi hợp đồng
- **Mới:** workspace. `vf workspace init|doctor|migrate`, cờ toàn cục `--workspace`, biến `VF_WORKSPACE`, file `workspace.json` (`layout_version` 1). **Không còn chế độ cũ (dữ liệu cạnh code):** không có workspace thì lệnh từ chối chạy kèm hướng dẫn tạo (`workspace init`) hoặc chuyển dữ liệu cũ (`workspace migrate`); chỉ dev và test dùng `VF_ALLOW_LEGACY=1`.
- **Mới:** `vf flow-cleanup --yes` (thay `cleanup_flow_cloud.py`); các lệnh cấp thấp `research-niche`, `analyze-url`, `plan`, `generate`, `postprod` trở thành lệnh con của `vf` (`python viralforge.py ...` vẫn chạy, kết quả giống hệt).
- **Mới:** `--allow-dirty` cho `gen`, `edit`, `retry`, `batch`, `flow-cleanup`; các lệnh này từ chối chạy khi file đã commit của toolkit bị sửa (trừ khi `VF_DEV=1`).
- **Mới:** `plan-validate --no-sync-db`; kết quả `edit` có thêm `plan_to_project` và `issues`; kết quả `retry` có thêm `warnings`, `missing_scenes`, `worker_errors`.
- **Mới:** Web Studio `POST /api/auth/logout`, `POST /api/auth/change-password`; `/media` cần phiên đăng nhập.
- **Mới:** `schemas/brief.schema.json`, `schemas/plan.schema.json`; `brief.json` có thêm khóa tuỳ chọn `sheet_only_refs`, `packaging_ref_images`.
- **Mới:** dữ liệu ngách là JSON (`<workspace>/niches/*.json`, `examples/niches/*.json`), ví dụ `examples/demo-product/`.
- **Đã xoá:** `viral_cloner.py`, `flow_auto.py`, `generate_elevenlabs_voice_and_mux.py`, `prepare_fixed_model_project5.py`, `clear_studio_media.py`, `cleanup_flow_cloud.py`, `viral_cloner/*` (giao diện `web_ui.html`, `flow_studio_engine.py` chưa bao giờ được phục vụ), các file `.bat` của luồng cũ, `AGENT_GUIDE.md`. Dữ liệu thương hiệu của khách không còn trong code; DB mới không còn dự án mẫu.
- **Đổi cấu trúc mã:** package duy nhất `vforge/` (`core`, `flow`, `media`, `studio`, `research`, `cli`); `vf.py` và `viralforge.py` chỉ còn là entrypoint mỏng; `vforge.flow.worker` là facade giữ nguyên các tên cũ.

### Bảo mật
- C-01 `/media` từng phục vụ mọi file dưới thư mục gốc không cần đăng nhập (`.env`, `flow_cookies.txt`, `flow_studio.db`); nay chỉ phục vụ media dự án qua danh sách cho phép, có xác thực (cookie `HttpOnly` `SameSite=Strict` giới hạn đường dẫn `/media`), kèm `nosniff`.
- C-02 `POST /api/auth/register` từng cho tự tạo admin; `POST /api/users` không kiểm tra quyền; mật khẩu mặc định `admin123`, `123456` bị bỏ (mật khẩu admin từ `VF_ADMIN_PASSWORD` hoặc sinh ngẫu nhiên vào `.initial_admin_password`); UI không còn tự đăng nhập admin.
- C-13 chủ dự án hoặc Admin mới được sửa dự án, cảnh và tài khoản Flow; giới hạn đăng nhập sai (5 lần/5 phút); giới hạn upload (ảnh, 25 MB, tên an toàn); đường dẫn đọc từ DB không thể thoát khỏi thư mục dữ liệu.

### Sửa lỗi
- C-00 log emoji làm chết worker khi stdout là cp1252 hoặc pipe.
- C-03 lỗi ffmpeg bị nuốt; `edit`/`retry` báo thành công khi thất bại; mã thoát thống nhất `0/1/2`.
- C-04 `keyframes_contact_sheet.jpg` không bao giờ được tạo trên Windows (`-pattern_type glob`).
- C-05 slug có `..` thoát khỏi `projects/`; `research-add` dùng cách chuẩn hoá slug khác `new`; file JSON hỏng gây traceback; `--sync-db` không tắt được; thông báo ngưỡng thời lượng sai.
- C-12 chạy đa tài khoản báo "hoàn tất" dù một nhánh lỗi; race khi tạo tracker; rò kết nối DB khi xoay cookie; bảng kích thước tỉ lệ khung hình không nhất quán (4:3); lệnh ffmpeg tạo giọng không có timeout.
- C-13 nhân bản cảnh rơi sau cảnh kế tiếp và mất `ref_keyframe_relpath`; import link viral lỗi để job kẹt "running" (chặn mọi lần render sau bằng 409); nút "Thêm tài khoản Flow" ghi đè tài khoản #1; nút dọn cloud văng lỗi và không hỏi xác nhận.

### Kiểm thử
- Bộ parity (`tests/parity`) so hành vi với golden chụp ở commit gốc; test chống ghi vào repo; test không tên chưa định nghĩa; test hợp đồng (`tests/test_p7_examples_schemas.py`).
