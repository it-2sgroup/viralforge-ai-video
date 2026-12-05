# AGENTS.md — Hướng dẫn chuẩn cho mọi AI Agent (Claude Code, Antigravity, Cursor, Codex…)

> Đây là **nguồn chỉ dẫn duy nhất** cho AI Agent (`CLAUDE.md` và các skill trong `.claude/skills/` & `.agents/skills/` đều trỏ về đây).
> Triết lý: **"AI Agent là Bộ Não Sáng Tạo & Chuyên Gia Phân Tích Thị Giác; Code (`vf`) là Tay Chân Thực Thi & Bộ Kiểm Tra Schema"** — hoàn toàn **KHÔNG cần mua hay gọi LLM API ngoài**. Toolkit dùng được cho **mọi chủ đề**: không gì trong Core gắn với một sản phẩm hay ngành.
> Tài liệu này dành cho vai trò **OPERATOR** (tạo video). Vai trò **DEVELOPER** (sửa toolkit) đọc `docs/DEVELOPMENT.md`.

---

## 🧭 0. Core và Workspace (đọc trước)

| | Core (repo này) | Workspace |
|---|---|---|
| Ở đâu | cài cố định, chỉ đọc: `~/.viralforge/core` hoặc `$VF_HOME` (repo phát triển là một bản clone khác) | thư mục riêng, ví dụ `~/viralforge-workspaces/<tên>` |
| Chứa | code, schema, template, ví dụ, tài liệu, test | dự án, ảnh sản phẩm, DB, `.env`, cookie, hồ sơ Chrome, video |
| Khi tạo video | **chỉ đọc**, niêm phong SHA-256 | nơi duy nhất được ghi |
| Thay đổi khi | cài bản mới bằng `setup` (người dùng làm) | liên tục |

**Tuyệt đối không được làm (Operator):**
1. **Không sửa, tạo, xoá hay di chuyển bất kỳ tệp nào trong Core**, kể cả bằng lệnh shell (`sed -i`, `git checkout`, `attrib`, `chmod`, `pip install` vào Core...). Mọi tệp kết quả nằm trong workspace. Mọi lệnh `vf` tự kiểm tra Core trước khi chạy: Core khác bản đã niêm phong thì **mọi lệnh bị chặn** cho tới khi người dùng chạy lại `setup`.
2. **Không tắt lớp bảo vệ**: không đặt `VF_DEV`, `VF_ALLOW_LEGACY`, không sửa `.vf-install.json`, không sửa `.claude/settings.json` hay `vf.cmd`/`vf.ps1`/`vf` của workspace.
3. Gặp lỗi của toolkit: **dừng**, ghi `issues/<yyyy-mm-dd>-<mô-tả>.md` trong workspace (lệnh đã chạy, đầu ra lỗi, `VERSION` của Core) rồi báo người dùng. Không tự vá code.
4. **Không bao giờ hỏi, đọc ra hay in API key, cookie, mật khẩu** (`.env`, `flow_cookies.txt`, `flow_studio.db`, `.initial_admin_password`). Chỉ báo "có" hoặc "thiếu" (`vf workspace doctor`).
5. **Hỏi người dùng trước khi tải file hoặc cài phần mềm**, kể cả `vf research-add` (tải video mẫu về máy), clone `short-video-kit`, cài Chrome/ffmpeg, chạy `setup`. **Ngoại lệ duy nhất:** việc người dùng đã đồng ý sẵn trong `<workspace>/autonomy.json`. Đầu phiên chạy `vf autonomy --json` và đọc `settings`: chỉ không hỏi những việc đang là `true` (`allow_reference_download`, `skip_research_depth_gate`), dùng `fallback_voice_id` khi giọng chính bị từ chối, và thử lại tối đa `max_retries` lần. Tệp đó do người dùng tự viết; **không bao giờ tạo hay sửa nó** (hook chặn). Không có tệp = hỏi như thường.
6. Trả lời người dùng bằng tiếng Việt.

**Bắt đầu một phiên:**
- Agent luôn mở **trong thư mục workspace**. Kiểm tra: `vf verify` (Python, thư viện, ffmpeg, trình duyệt, Core sạch, workspace), rồi `vf autonomy --json` (người dùng đã đồng ý sẵn việc gì).
- **Trước khi tốn credit**, chạy một lần `vf preflight <slug> --json`: nó gọi thử ElevenLabs thật (khoá bị từ chối 401 cũng được báo, khác với `flow-doctor` chỉ nói "đã cấu hình"), kiểm tra giọng có đúng giới tính yêu cầu (`--voice-gender male`) và còn đủ ký tự, phiên Flow còn sống, tài khoản Flow nào bị tắt, ffmpeg, `short-video-kit`, và `plan.json`. Mọi thiếu sót được báo cùng lúc; xử lý hết (`next_actions`) rồi mới chạy `gen`.
- Chưa có workspace: `vf new-workspace <tên>` (tạo ở `~/viralforge-workspaces/<tên>` hoặc `$VF_WORKSPACES/<tên>`; thêm `--with-example` để có dự án mẫu), rồi người dùng tự điền `.env`.
- Máy chưa cài Core: người dùng chạy `setup.ps1` (Windows) hoặc `setup.sh` (macOS/Linux) theo `docs/SETUP.md`.

Trong workspace dùng lệnh ngắn: `.\vf` (Windows, `vf.cmd`), `.\vf.ps1` (PowerShell) hoặc `./vf` (macOS/Linux); cả ba đã gắn sẵn workspace, Core và Python. **Trong tài liệu này `vf` = lệnh ngắn đó.** Mọi lệnh hỗ trợ `--json`; mã thoát: `0` thành công, `1` lỗi đầu vào, `2` lỗi lúc chạy (render, ffmpeg, dịch vụ ngoài). Workspace được tìm theo thứ tự: `--workspace <thư mục>`, biến `VF_WORKSPACE`, file `workspace.json` ở thư mục hiện tại hoặc cha, file `~/.viralforge/workspace`. Giá trị mặc định (tốc độ, thời lượng, số cảnh, model, giọng, ngôn ngữ, thị trường) nằm trong `vforge/config/defaults.py` của Core; workspace ghi đè bằng `config.json` hoặc `.env`.

---

## 🏗️ 1. Kiến Trúc Thư Mục Dự Án Chuẩn (`<workspace>/projects/<slug>/`) & CLI `vf`

Mọi dự án nằm trong `<workspace>/projects/<slug>/` và đồng bộ hai chiều với Web Studio (`http://127.0.0.1:8765/`, chạy bằng `vf studio`):

```text
<workspace>/
  projects/<slug>/
    project.json            # Manifest trạng thái: db_project_id, locked_models, speed_multiplier
    01_research/
      sources.jsonl         # Nguồn video/web thu thập được
      refs/keyframes/       # Khung hình khóa tự động (keyframe_01.jpg .. keyframe_NN.jpg, keyframes_contact_sheet.jpg) để Agent nhìn bằng read_file
      brief.json            # AGENT VIẾT: sản phẩm, USPs, nỗi đau, điểm nổ thị giác, visual_anchors, reference_images
    02_plan/
      plan.json             # AGENT VIẾT: danh sách cảnh (duration_sec, image_prompt, video_prompt, voiceover_vi, ref_image_relpath)
      edit-plan.md          # Tự sinh theo chuẩn short-video-kit
    03_assets/              # state.json, images/, videos/, voice/
    04_edit/                # merged_master.mp4 (đã tăng tốc + giọng ElevenLabs v3), clips/, project.json (Remotion)
  reference/                # ảnh sản phẩm dùng chung; ref_image_relpath trong plan.json tính từ gốc workspace (reference/<ảnh>.png)
  studio_storage/           # media do Web Studio quản lý + hồ sơ Chrome cố định (đừng sửa tay)
  niches/                   # (tuỳ chọn) dữ liệu ngách của bạn: niches/*.json, xem examples/niches/
  config.json               # ghi đè giá trị mặc định của Core cho workspace này (ngôn ngữ, thị trường, tốc độ...)
  issues/  edit_requests/  downloads/  debug/  backups/  tools/short-video-kit/
```
Schema của `brief.json` và `plan.json`: `schemas/*.json`. Dự án mẫu hoàn chỉnh: `examples/demo-product/`.

**Chiến dịch → video → pipeline.** Mỗi thư mục `projects/<slug>/` là **MỘT video final** (có kịch bản, cảnh, ảnh, clip, giọng và `merged_master.mp4` riêng). Nhiều video cho cùng một sản phẩm hoặc đợt quảng cáo được gom vào một **chiến dịch**; Web Studio hiện chiến dịch ở tầng đầu tiên, bấm vào để thấy từng video cùng pipeline Ảnh → Video → Giọng → Ghép. Chiến dịch lưu trong DB, không có thư mục riêng:
```powershell
vf campaign new <campaign> --title "<Tên chiến dịch>" --product "<Sản phẩm>"   # tạo chiến dịch
vf new <video-slug> --title "<Tên video>" --campaign <campaign>                  # tạo video trong chiến dịch
vf campaign add <campaign> <video-slug> [<video-slug> ...]                       # đưa video có sẵn vào chiến dịch
vf campaign list                                                                 # mọi chiến dịch
vf campaign show <campaign> --json                                               # từng video + tiến độ từng chặng
```
`<campaign>` là slug hoặc id. Video tạo không chỉ định chiến dịch sẽ có một chiến dịch riêng gồm 1 video. Video được đăng ký vào DB ngay khi `vf new` (kèm `--campaign` thì vào đúng chiến dịch); `campaign add` chuyển video sang chiến dịch khác ngay lập tức.

---

## 🔄 2. Luồng 5 Giai Đoạn Do AI Agent Điều Khiển

### 🟢 GIAI ĐOẠN 1: Nghiên Cứu SÂU & Ý Tưởng Đột Biến

> **Không viết `plan.json` khi nghiên cứu chưa đủ sâu.** Kịch bản trung bình đến từ nghiên cứu nông. Ở giai đoạn này bạn phải nghiên cứu **rộng** (nhiều nguồn, nhiều nền tảng, nhiều ngôn ngữ), **sâu** (giải phẫu từng video, lấy nguyên văn lời khách hàng thật) và **đột biến** (nghĩ nhiều ý, chấm điểm, loại ý tầm thường). Cẩm nang đầy đủ, định dạng file và kỹ thuật sáng tạo: `docs/RESEARCH.md`. Độ sâu được **đo bằng số** (`vf research-check`), không dựa vào cảm giác.

Khởi tạo khung dự án mới (video được **đăng ký vào Web Studio ngay** và hiện trong chiến dịch của nó):
```powershell
vf new <slug> --title "<Tên Dự Án>" --product "<Tên Sản Phẩm>" [--scenes N] [--duration GIÂY]   # mặc định theo config
```

**Báo tiến độ nghiên cứu lên Web Studio (BẮT BUỘC trong Giai đoạn 1 và 2).** Người dùng theo dõi trực tiếp trên giao diện (tab **Nghiên cứu và kịch bản** của video, hoặc nút **Nghiên cứu** ở mỗi video trong trang chiến dịch): từng bước đang chạy hay đã xong, nhật ký hoạt động, độ sâu nghiên cứu, rồi nội dung nguồn, khán giả, ý tưởng, brief, kịch bản (mọi prompt, từng cảnh). Trước mỗi việc, chạy `vf step <slug> <bước> --status running --note "<đang làm gì>"`; xong thì `--status done --note "<kết quả>"`; lỗi thì `--status error --note "<lý do>"`. Ghi chú ngắn, tiếng Việt, nói rõ việc và kết quả.
```powershell
vf step <slug> sources  --status running --note "Đợt W2: đang giải phẫu video viral trên TikTok VN và Douyin"
vf step <slug> insights --status running --note "Đang gom bình luận và review thật để viết nỗi đau có bằng chứng"
vf step <slug> concepts --status running --note "Đang nghĩ 7 ý tưởng, áp dụng kỹ thuật Đảo ngược và Ghép hai thế giới"
vf step <slug>                                   # liệt kê các bước và trạng thái hiện tại
```
Các bước: `init`, `strategy` (kế hoạch nghiên cứu), `sources` (khảo sát và giải phẫu nguồn), `analysis` (giải phẫu video mẫu, tuỳ chọn), `insights` (khán giả và thị trường), `concepts` (ý tưởng đột biến), `brief`, `plan`, `validate`. `new`, `research-plan`, `source add`, `research-add`, `brief-validate`, `plan-validate` **tự báo** phần của chúng. Ghi file dần dần vì giao diện đọc file mỗi 1-3 giây. Bước nào bạn quên báo mà file đã có thì giao diện tự nhận là xong ("tự nhận từ file").

#### Quy trình bắt buộc (5 đợt)

1. **Lập kế hoạch:** `vf research-plan <slug> --depth standard` (dùng `deep` cho sản phẩm chủ lực hoặc chiến dịch lớn, `quick` chỉ khi người dùng yêu cầu nhanh). Kết quả `01_research/research_plan.json` gồm 5 đợt, truy vấn tìm kiếm cho từng nền tảng và ngôn ngữ, kỹ thuật sáng tạo, và các **mức tối thiểu** phải đạt.
2. **W1 Thị trường và đối thủ, W2 Video viral (giải phẫu từng video), W3 Giọng nói khách hàng, W4 Xu hướng và khoảng trống:** dùng tìm kiếm web và trình duyệt của bạn theo các truy vấn trong kế hoạch. **Mỗi nguồn ghi ngay khi xem xong** bằng sổ chứng cứ:
   ```powershell
   vf source add <slug> --url "<link>" --kind viral --platform tiktok --views 1200000 --likes 84000 \
       --hook "Bấm đồng hồ 8 tiếng cạnh sản phẩm, hứa mở nắp lúc hết giờ" --structure "kết quả → vấn đề → demo → bằng chứng → CTA" \
       --emotion "tò mò" --why-viral "thử thách có hạn giờ + kết quả kiểm chứng được" --takeaway "Giữ đồng hồ trong khung, cắt nhanh tới kết quả" --relevance 4
   vf source add <slug> --url "<link>" --kind comment --quote "<câu khách viết nguyên văn>" --quote "<câu khác>"
   vf source add <slug> --url "<link>" --fetch --with-comments 10      # đọc số liệu và bình luận công khai (KHÔNG tải video)
   ```
   `--kind`: `viral`, `competitor`, `review`, `comment`, `forum`, `trend`, `article`, `ad`. Một video viral chỉ tính là **đã giải phẫu** khi có `--hook` và (`--structure` hoặc `--why-viral`). **Chỉ ghi số liệu, trích dẫn và link đã thấy thật; không bịa.** Không truy cập được thì ghi `--note "không xác minh được"`.
   - **Có video viral mẫu (Clone Flow):** **hỏi người dùng trước** (lệnh tải video về máy; không cần hỏi nếu `allow_reference_download` là `true` trong `autonomy.json`), rồi `vf research-add <slug> --urls "<link>" [--scenes N --target-duration GIÂY]` để tách nhịp cắt, bóc lời thoại và trích **Khung Hình Khóa**; dùng `read_file` **nhìn trực tiếp từng ảnh** `projects/<slug>/01_research/refs/keyframes/keyframe_NN.jpg` cùng ảnh sản phẩm trong `reference/`, ghi `visual_observation` cho từng khung trong `01_video_keyframe_analysis.json`.
   - **Người dùng đã đưa kịch bản và prompt đầy đủ (brief-first):** không cần nghiên cứu sâu. Viết `brief.json` và `plan.json` từ nội dung người dùng đưa, rồi `vf plan-validate <slug> --script-provided --reason "Người dùng cung cấp kịch bản và prompt đầy đủ"`. Lệnh ghi cờ miễn trừ (`research_waiver`, kèm lý do) vào `project.json` thay vì bỏ qua lặng lẽ; từ đó các lần validate sau của video đó không đòi `research-check`. (`skip_research_depth_gate` trong `autonomy.json` làm điều tương tự cho cả workspace.)
   - **Chưa có ý tưởng (Discover Flow):** `vf research-plan <slug> --idea "<ngành hàng>"` sinh truy vấn và từ khoá theo ngách (dữ liệu ngách của bạn ở `<workspace>/niches/*.json`, mẫu ở `examples/niches/` của Core).
3. **Viết `01_research/insights.json`:** nỗi đau (mỗi nỗi đau có `evidence` hoặc `quote`), mong muốn, lý do chưa mua, câu khách dùng nguyên văn, đối thủ, góc đã bão hòa, **khoảng trống chưa ai khai thác**. Schema: `schemas/insights.schema.json`.
4. **W5 Viết `01_research/concepts.json`:** nghĩ nhiều ý tưởng ứng viên (ít nhất theo mức đã chọn), **áp dụng kỹ thuật sáng tạo** trong `research_plan.json` (Đảo ngược, Thử nghiệm cực đoan, Ghép hai thế giới, Mở bằng cái kết...), mỗi ý có `hook`, `hook_pattern`, `twist` (điểm đột biến), `evidence`, `scores` (novelty, emotional_pull, hook_3s, product_proof, feasibility_ai, compliance, thang 1-5). **Loại thẳng tay ý tầm thường và ghi lý do loại**; chọn ý đầu tiên nghĩ ra là dấu hiệu nghiên cứu nông. Schema: `schemas/concepts.schema.json`.
5. **Vòng lặp đến khi đạt (không được dừng sớm):**
   ```powershell
   vf research-check <slug> --strict      # in điểm 0-100, thiếu gì, và next_actions; exit 1 cho tới khi đạt
   ```
   Mỗi lần chạy: đọc `next_actions`, làm đúng những việc đó (thêm nguồn, thêm nền tảng, thêm ý tưởng, cải tiến ý được chọn), ghi lại, rồi chạy lại. **Đừng hỏi người dùng có nên dừng; hãy tiếp tục cho tới khi đạt.** Thời gian khuyến nghị (25 phút cho `standard`, 45 phút cho `deep`) chỉ để tham khảo; điều kiện chặn là các con số.
6. **Viết `brief.json`** phản ánh ý được chọn (nỗi đau và điểm nổ thị giác lấy từ `insights.json`) rồi `vf brief-validate <slug> --json`.

---

### 🟡 GIAI ĐOẠN 2: Thiết Kế Plan (`02_plan/plan.json`) & Kiểm Tra Tự Động

Dựa trên `brief.json` và các ảnh Keyframe đã nhìn, viết **`projects/<slug>/02_plan/plan.json`** (mẫu chuẩn: `examples/demo-product/project/02_plan/plan.json`).

#### Quy Tắc Bắt Buộc Khi Viết `plan.json`:
1. **Thời Lượng Tối Đa 6 Giây Mỗi Cảnh (`duration_sec`):** mỗi cảnh nằm trong khoảng **`1.5s – 6.0s`** (tối đa **6.0 giây**, không gắn cứng 8 giây; `plan-validate` báo lỗi nếu vượt 6.0s). Engine Google Flow tự đặt thời lượng render `4s` hoặc `6s` tương ứng trên thanh trượt / nút chọn của Flow.
2. **Khóa Đồng Nhất (`[CONSISTENCY LOCK]`):** mọi `image_prompt` và `video_prompt` từ Cảnh #01 đến cuối **BẮT BUỘC** bắt đầu bằng cùng một tiền tố:
   `[CONSISTENCY LOCK: Same character (...); same environment (...); same product (...)] `
3. **Ảnh Sản Phẩm Tham Chiếu (Tối Đa 5 Ảnh/Cảnh — `ref_image_relpath` / `ref_image_relpaths`):** ở chế độ `Thành phần` (`ingredients`), mỗi cảnh gắn được **tối đa 5 ảnh tham chiếu** (chuỗi nối bằng `|` trong `ref_image_relpath` hoặc mảng `ref_image_relpaths`); đường dẫn tương đối tính từ gốc workspace. Không dùng từ `"stroke"` trong `video_prompt` (dùng `"pass"` hoặc `"glides smoothly forward"`). Nếu cảnh nhắc tới túi/bao bì mà ảnh chỉ có sản phẩm bên trong, `plan-validate` cảnh báo; khai báo `sheet_only_refs` và `packaging_ref_images` trong `brief.json` để cảnh báo chính xác.
4. **Chế Độ Khung Hình Đầu → Cuối (`video_input_mode: "frames"`) Cho Cảnh Khó:** với các cảnh biến đổi vật lý phức tạp (hòa tan, biến hình trước/sau, tua ngược, hoặc cảnh dùng `Veo 3 Quality` cần khóa hình ảnh), đặt `"video_input_mode": "frames"` kèm:
   - `start_frame_relpath` (khung hình Bắt đầu; bỏ trống sẽ tự lấy ảnh `first_frame` của cảnh hoặc ảnh tham chiếu đầu tiên), và
   - `end_frame_relpath` (khung hình Kết thúc có sẵn) **hoặc** `end_image_prompt` (để bước `gen --step images` tự tạo khung hình cuối đồng nhất với khung hình đầu).
   Đặt nhanh qua CLI: `vf scene-model <slug> --scenes 4 --input-mode frames --start-frame "reference/start.png" --end-frame "reference/end.png"` (hoặc `--end-image-prompt "[CONSISTENCY LOCK: ...] ..."`).
5. **Model Tạo Ảnh (`image_model` — Hỗ Trợ `Nano Banana Pro`):** mặc định theo cấu hình workspace (`Nano Banana 2.1`, đổi toàn cục bằng `image_model` trong `config.json` hoặc biến `FLOW_IMAGE_MODEL=nano-banana-pro`). Đổi riêng cho từng cảnh bằng `"image_model": "nano-banana-pro"` (hoặc `nano-banana-2.1`, `nano-banana-lite`, `auto`), cờ `vf scene-model <slug> --scenes 1,3 --image-model nano-banana-pro`, hoặc hộp chọn **Model tạo ảnh** trên Web Studio.
6. **Lời Thoại Biểu Cảm ElevenLabs v3 (`voiceover_vi`):** mỗi câu có thẻ cảm xúc tiếng Anh trong ngoặc vuông: `[excited gasp]`, `[exclaims]`, `[chuckles]`, `[excitedly]`, `[cheerfully]`, `[sighs]`, `[giggles]`, `[laughs]`, `[shouting]`.
7. **Bám ý được chọn:** cảnh 1 thực hiện đúng `hook` của ý trong `concepts.json`; lời thoại dùng `phrases` nguyên văn của khách khi hợp; mỗi cảnh phục vụ một nỗi đau hoặc phản đối trong `insights.json`. Điểm đột biến (`twist`) phải nhìn thấy được trên hình, không chỉ nằm trong lời.
8. **Cảnh quan trọng và model video (`key_scene`):** phần lớn cảnh là cảnh thường, render bằng Omni 1.2 Flash (nhanh, rẻ). Chỉ một số ít cảnh **quyết định video có viral hay không** mới dùng Veo 3 Quality (chi tiết cao, chuyển động ổn định, chữ trên bao bì đọc được, nhưng tốn nhiều credit Flow). Đánh dấu `"key_scene": true` kèm `"key_reason": "..."` cho đúng các cảnh sau, theo thứ tự ưu tiên:
   1. **Cảnh hook** (cảnh 1, 3 giây đầu quyết định người xem dừng lại): bắt buộc, trừ khi ý tưởng không có hook thị giác.
   2. **Cảnh chứng minh điểm đột biến** (`twist` trong `concepts.json`): khoảnh khắc nhìn thấy kết quả hoặc bằng chứng sản phẩm (trước/sau, phép thử, con số đo được).
   3. **Cảnh sản phẩm hero / CTA cuối**: bao bì phải đọc rõ chữ và logo.
   Tối đa **một phần tư số cảnh (tối thiểu 2)**; cảnh chuyển, cảnh đệm, cảnh người đi lại thì để mặc định. Đặt/đổi nhanh: `vf scene-model <slug> --scenes 1,8,15 --key --reason "..."`; ép một cảnh dùng model khác: `--model omni-flash|veo3-quality`. Người dùng cũng đổi được model từng cảnh bằng hộp chọn "Model tạo video" trên Web Studio. `plan-validate` cảnh báo khi thiếu cảnh quan trọng, cảnh 1 chưa là cảnh quan trọng, thiếu `key_reason` hoặc dùng Veo 3 Quality quá nhiều.

Kiểm tra và đồng bộ vào Database Web Studio (`--no-sync-db` nếu chỉ muốn kiểm tra). Khi dự án đã có `research_plan.json`, `plan-validate` **chặn** nếu độ sâu nghiên cứu chưa đạt (`--skip-depth-check` chỉ khi người dùng yêu cầu rõ):
```powershell
vf plan-validate <slug> --json
```

---

### 🔵 GIAI ĐOẠN 3: Tạo Ảnh → Video → Giọng Nói (`vf gen`)

1. **Kiểm tra phiên Google Flow & khóa ElevenLabs trước khi chạy:**
   ```powershell
   vf flow-doctor --json
   ```
   - Hồ sơ Chrome cố định (`studio_storage/chrome_flow_profile`) giữ IndexedDB, LocalStorage và token dài hạn; tiến trình ngầm của Web Studio (`flow_web_studio.py`, hoặc `vf flow-rotate --daemon-interval 900`) đánh thức hồ sơ mỗi 15 phút để xoay `__Secure-1PSIDTS` và ghi ngược vào `flow_cookies.txt` + `flow_studio.db` của workspace.
   - Nếu `google_flow_cookie_alive: false`: chạy `vf flow-login` (đăng nhập 1 lần trong cửa sổ Chrome cố định) hoặc dán JSON Cookie-Editor mới vào `<workspace>\flow_cookies.txt` rồi `vf flow-doctor`.

2. **Chạy tuần tự:**
   ```powershell
   vf gen <slug> --step images     # (tuỳ chọn) ảnh first-frame, model cố định Nano Banana
   vf gen <slug> --step videos     # video AI 9:16, model cố định Omni 1.2 Flash (đính kèm ảnh sản phẩm)
   vf gen <slug> --step voice      # giọng ElevenLabs v3, khớp thời lượng từng cảnh (-14 LUFS)
   ```
   *(tạo lại vài cảnh: thêm `--scenes 3,4`)*.

   **Chạy tuần tự là mặc định (`parallel_window` = 1).** Khi gửi nhiều cảnh cùng lúc, Flow không cho biết kết quả nào thuộc cảnh nào nên đã có lần ảnh và clip bị gán sai cảnh. Ảnh luôn tạo từng cảnh một; chỉ tăng `--parallel-window` cho video khi chấp nhận rủi ro đó (bộ khớp giờ bỏ qua thẻ không chắc chắn thay vì đoán theo thứ tự).

   **Cập nhật tức thì, từng ảnh và từng clip (quy định bắt buộc cho cả toolkit và agent).** Ngay khi một ảnh hoặc clip được lưu, worker tải về, ghi DB, chép sang `projects/<slug>/03_assets/images|videos/` (ghi nguyên tử, không để lại tệp dở) và cập nhật `state.json`; dòng log `🎉 [Cảnh #NN] ... đưa lên giao diện ngay!` báo mốc đó. Clip được công bố **trước**, khung hình 0.2s (khi không có ảnh AI) làm sau; bản ghép `merged_master.mp4` được dựng lại **ở nền** (gộp nhiều yêu cầu thành một lần) nên không chặn cảnh kế tiếp. Web Studio dò `GET /api/projects/<id>/media-state` mỗi giây nên trang video đang mở tự cập nhật trong khoảng 1 giây, **kể cả khi `vf gen` do agent chạy từ dòng lệnh** (không cần F5). Vì vậy:
   - Không gộp, không hoãn tải về cuối bước, không đợi cả lô mới đồng bộ. Cần ép đồng bộ (sau lần chạy bị ngắt, hoặc sửa tay) thì chạy `vf sync <slug>`; đừng coi nó là bước bắt buộc sau `gen`.
   - Chạy `gen` dài thì chạy nền và **báo người dùng ngay khi từng cảnh xong** dựa vào các dòng log trên, đừng im lặng tới cuối.
   - Mỗi lượt dò Flow cách nhau `flow_poll_image_ms` (2000) / `flow_poll_video_ms` (2500) mili giây; việc quét thẻ tốn kém chỉ chạy khi có thẻ vừa render xong, hết thẻ đang xoay, hoặc mỗi lượt thứ ba (có kết quả chính xác từ mạng thì bỏ qua quét). Không tăng `--parallel-window` chỉ để cho nhanh (xem ở trên).

   **Ảnh được kiểm tra trước khi lưu:** tải bản đủ độ phân giải (không phải ảnh thu nhỏ), lưu thành JPEG thật (đuôi `.jpg` đúng nội dung, không còn WebP đội lốt), cắt bản đầu nếu Flow trả ảnh ghép nhiều bản lặp, ép tỉ lệ khung của dự án và từ chối ảnh quá nhỏ (`min_image_short_side`, mặc định 540). Sau mỗi lượt `gen` còn có kiểm tra tự động (`media_issues`): trùng md5 giữa các cảnh, gần giống nhau, sai tỉ lệ, đuôi tệp sai. Cảnh nào có lỗi mức `error` nằm trong `suspect_scenes` và lệnh trả `ok:false` (mã 2). **Máy không biết nội dung có khớp prompt hay không**: luôn xem ảnh bằng mắt (`vf checklist`).

   **Hết thời gian chờ nhưng Flow vẫn render xong:** thời gian chờ không còn cố định ~4 phút; nó kéo dài khi Flow còn thẻ đang xoay và mỗi clip xong được cộng thêm thời gian (tối đa `flow_video_max_wait_sec`, mặc định 900s). Khi vẫn hết giờ, worker tự thử thu lại clip đã có trên Flow trước khi bỏ cuộc, và `gen` thu lại trước khi render lại (không tốn credit). Chạy tay bất cứ lúc nào: `vf flow-collect <slug> [--scenes 3,4]` (hoặc `vf gen <slug> --step videos --collect`). Thẻ nào không khớp chắc chắn với đúng một cảnh (theo prompt, rồi theo khung đầu) bị bỏ qua; khi đó dùng `vf retry`.

   **Ảnh lỗi bị dùng lại từ bộ nhớ đệm:** `vf images-clear <slug> --scenes 3,4` xoá ảnh của cảnh ở mọi nơi có bản sao (DB, `studio_storage`, bộ nhớ đệm PNG, thư mục dự án) rồi tạo lại bằng `vf gen <slug> --step images --scenes 3,4`; hoặc một bước: `vf gen <slug> --step images --force-images --scenes 3,4`. Cảnh thiếu được tự thử lại tối đa `max_retries` lần (mặc định 1, đổi trong `autonomy.json`).

   **Render song song `Fire-and-Collect` (`--parallel-window 5`) & độ bền:** `gen --step images|videos` và `retry` bắn liên tiếp 5 cảnh lên hàng đợi của Google Flow mỗi đợt rồi đối chiếu kết quả bằng 3 tầng định danh (`FlowNetworkSniffer` bắt `operation.name -> scene_id`, chữ ký prompt sau khi cắt `[CONSISTENCY LOCK]`, thứ tự `card_index`), nên không nhầm cảnh. Có nhiều tài khoản rảnh thì `gen` tự chia cảnh qua các tài khoản chạy song song; nếu một nhánh lỗi, cả lượt chạy báo lỗi (`ok:false`, mã thoát 2) thay vì "hoàn tất". Mọi tiến trình dùng hồ sơ Chrome cố định đều qua khoá liên tiến trình `<workspace>/studio_storage/.flow_browser.lock`. Nếu một cảnh hết thời gian chờ ngay cả khi chạy riêng, nhiều khả năng Flow lọc prompt: viết lại `video_prompt` đơn giản hơn rồi `vf retry <slug> --scenes N --video-prompt "..."`.

   **Mỗi chiến dịch một dự án Google Flow riêng (từ v1.5.0):** `gen`, `retry`, `batch` tự tạo dự án Flow tên `VF · <tên chiến dịch>` ở lần chạy đầu của chiến dịch rồi dùng lại; không bao giờ trộn hai sản phẩm trong cùng một dự án Flow (ảnh tải lên lẫn nhau làm bao bì sản phẩm này lọt vào video sản phẩm kia). Sản phẩm khác nhau thì phải là chiến dịch khác nhau (`vf campaign new`). Xem hoặc gắn thủ công: `vf campaign flow-project <chiến-dịch> [--account N] [--set <url> | --forget]`. Chiến dịch đã có clip tạo trong dự án dùng chung cũ mà bị lẫn sản phẩm: `--forget` (nếu đã gắn) rồi `vf retry` các cảnh sai để chúng render trong dự án mới.

   **Nhiều tài khoản Flow (làm video hàng loạt):** mỗi tài khoản có hồ sơ Chrome và khoá riêng; `flow_cookies.txt` chỉ dành cho tài khoản mặc định (id nhỏ nhất).
   ```powershell
   vf flow-accounts add --label "Flow #2"      # tạo tài khoản mới
   vf flow-accounts disable 2                   # tắt (hoặc `enable 2`); `remove 2 --yes` để xoá hẳn, không còn sửa DB tay
   vf flow-login --account 2                    # đăng nhập 1 lần trong Chrome riêng của tài khoản 2
   vf flow-doctor --all --json                  # kiểm tra mọi tài khoản
   vf batch <slug1> <slug2> <slug3> --json      # chia dự án cho các tài khoản, gen videos + edit
   vf batch --campaign <campaign> --json        # chạy mọi video chưa xong của một chiến dịch (thêm --include-done để chạy lại cả video đã xong)
   vf gen <slug> --step videos --account 2      # hoặc chỉ định tài khoản cho từng lệnh (cũng có ở retry)
   ```
   `batch` chạy mỗi dự án trong tiến trình `vf gen` riêng; dự án lỗi được thử lại một lần trên tài khoản khác, tài khoản lỗi 2 lần liên tiếp bị loại khỏi lượt chạy.

---

### 🟣 GIAI ĐOẠN 4: Hậu Kỳ Tăng Tốc, Nâng Chất Lượng 720p → 1080p & Bộ Kit Edit Video (`vf edit` / `vf upscale`)

```powershell
vf edit <slug> --json                           # ghép ở tốc độ dự án (720p mặc định; --speed X để ghi đè)
vf edit <slug> --resolution 1080p --json        # ghép & tăng nét trực tiếp lên 1080p Full HD (1080x1920 / 1920x1080)
vf upscale <slug> --preset crisp --json         # nâng merged_master.mp4 (thêm --all-scenes nếu muốn nâng cả từng clip lẻ) từ 720p -> 1080p
vf upscale --file "downloads/sample.mp4" --json # nâng bất kỳ file video 720p nào trong workspace lên 1080p Full HD
vf upscale --check --json                       # kiểm tra bộ lọc làm nét (Lanczos, CAS, nlmeans, Real-ESRGAN) trên máy
```
1. Tăng tốc từng cảnh theo `speed_multiplier` của dự án (mặc định 1.55x), ghép khớp giọng ElevenLabs v3 thành `projects/<slug>/04_edit/merged_master.mp4` (xem trên Web Studio). Khi dùng `--resolution 1080p` hoặc `vf upscale <slug>` (chế độ `crisp` / `ultra` / `fast` / `realesrgan`), toolkit khử nhiễu nén nhẹ (`hqdn3d`/`nlmeans`), nội suy `Lanczos` chính xác và làm nét thích ứng tương phản (`CAS`) để xuất thêm `04_edit/merged_master_1080p.mp4` chuẩn Full HD `1080x1920` (dọc) / `1920x1080` (ngang). Cảnh nào ffmpeg không xử lý được sẽ được liệt kê trong `issues` của kết quả, không bị bỏ lặng lẽ; không có `merged_master.mp4` thì `ok:false`.
2. Xuất gói dựng **`short-video-kit`** (`edit-plan.md` theo định dạng bảng Scenes/Overlays của kit hiện tại, `clips/shot_NN.mp4` là bản đã tăng tốc và cắt đúng độ dài kịch bản, `voice.mp3` nếu có, biên dịch `project.json` qua `plan_to_project.py`). Trường `plan_to_project` trong kết quả cho biết bước này đã chạy hay bị bỏ qua. Kit được tìm ở `<workspace>/tools/short-video-kit` (có thể là liên kết thư mục `mklink /J` tới bản kit có sẵn) hoặc biến môi trường `SVK_ROOT`.
3. **Hoàn thiện (`vf compose`):** bìa ghép 3 ảnh với chữ lớn, phụ đề từ lời thoại, nhạc nền hạ nhỏ khi có giọng, chuẩn âm lượng, không dựng ffmpeg tay:
   ```powershell
   vf compose <slug> --cover --cover-text "GIẢM 50%" --subtitles --music synth:warm --avoid-box 0.2,0.4,0.6,0.25
   ```
   Toolkit không nhìn được hình: **bạn xem khung hình rồi khai vùng hình in** bằng `--avoid-box x,y,w,h` (tỉ lệ 0..1, lặp cờ cho nhiều vùng); chữ được đặt vào dải trống gần nhất trong vùng an toàn (tránh phần trên và phần dưới mà ứng dụng che). Nhạc chỉ lấy từ `synth:warm|bright|calm` (tự tạo, không vướng bản quyền) hoặc `library:<tên>` trong `assets/music/library.json` có `commercial_ok: true` kèm `license`; nhạc người dùng mang vào cần `--music-licensed`. **Core không kèm nhạc có bản quyền của bên thứ ba và không có giọng đọc offline dự phòng**; giọng dự phòng duy nhất là `fallback_voice_id` (một giọng ElevenLabs khác) trong `autonomy.json`. Kết quả ở `projects/<slug>/04_edit/compose/` (`cover.jpg`, `subtitles.srt`, `final.mp4`).

---

### 🎛️ YÊU CẦU DỰNG TỪ NÚT "Nhờ AI dựng" (`vf edit-request`)

Trên trang video của Web Studio, người dùng bấm **"Nhờ AI dựng"** (nút chỉ bật khi mọi cảnh đã có clip) để nhờ Agent lập kế hoạch dựng video đó theo `short-video-kit`. Studio chỉ ghi yêu cầu và viết một **brief** Markdown vào `<workspace>\edit_requests\`; Agent là người làm. Không có mô hình AI nào chạy trong toolkit.

```powershell
vf edit-request list --status open          # yêu cầu đang chờ hoặc đang làm
vf edit-request watch                       # chạy NỀN trong phiên của bạn: mỗi yêu cầu mới in ra một dòng "EDIT-REQUEST #n ..."
vf edit-request show <id>                   # brief: thông tin video, yêu cầu thêm của người dùng, việc cần làm, bảng các cảnh
vf edit-request claim <id> --agent "<tên>"  # nhận việc: Studio hiện "<tên> đang dựng"
vf edit-request done <id> --note "..."      # xong: đã làm gì, file kết quả nằm đâu
vf edit-request fail <id> --note "..."      # không làm được và vì sao
```

Quy trình bắt buộc khi có yêu cầu:
1. **Mở phiên là kiểm tra** `vf edit-request list --status open`; muốn được báo ngay khi người dùng bấm nút thì chạy `vf edit-request watch` làm tiến trình nền (ví dụ bằng công cụ Monitor) và xử lý từng dòng mới.
2. `claim`, rồi đọc brief (`show`) và `skill/short-video-editing/SKILL.md` + `CLAUDE.md` trong `short-video-kit` (đường dẫn có trong brief; kit được tìm ở `<workspace>\tools\short-video-kit` hoặc biến `SVK_ROOT`).
3. `vf edit <slug>` xuất gói dựng (xem Giai đoạn 4), rồi làm theo quy trình của skill: phân tích, chọn playbook, viết kế hoạch dựng và chạy các checker. Ghi mọi tệp kết quả vào `projects/<slug>/04_edit/svk/`; **không sửa file nào trong toolkit**, không tạo lại ảnh hoặc clip trên Google Flow.
4. **Hỏi người dùng trước** khi cài npm/Chromium cho Remotion, tải file hoặc dùng giọng ElevenLabs.
5. Kết thúc luôn bằng `done` hoặc `fail` kèm ghi chú rõ để người dùng thấy kết quả trên Studio. Người dùng chỉ hủy được yêu cầu chưa có Agent nhận.

### 🔄 GIAI ĐOẠN 5: Kiểm Tra Chất Lượng Thị Giác & Retry Cảnh Lỗi (`vf retry`)

Sau Giai đoạn 3 & 4, chạy `vf checklist <slug> --json`: nó dựng các bảng ảnh để nhìn (`images_sheet.jpg`, `clips_sheet.jpg` gồm khung đầu, giữa, cuối của từng clip, `reference_vs_frames.jpg` đặt ảnh gốc cạnh khung của từng cảnh), liệt kê mọi lỗi máy kiểm được (thiếu, quá nhỏ, sai tỉ lệ, trùng, clip ngắn) và các câu hỏi chỉ mắt mới trả lời được (hình in có đủ không, hai bên trái và phải cùng màu không, đếm chi tiết như dây rút, chữ trên bao bì). Thêm câu hỏi riêng của sản phẩm bằng `--expect "..."` hoặc khoá `checklist` trong `brief.json`. `look_first` chỉ xếp thứ tự cảnh nên xem trước theo độ lệch màu, **không phải kết luận**. Xem từng bảng bằng `read_file`, rồi ghi kết quả: `vf checklist <slug> --set q1=pass --set q2=fail`.

**BẮT BUỘC** dùng `read_file` xem toàn bộ `projects/<slug>/03_assets/images/scene_01_first_frame.jpg` .. `scene_NN_first_frame.jpg` (nếu không chạy bước ảnh, trích khung đầu, giữa, cuối của từng `03_assets/videos/scene_NN_clip.mp4` bằng ffmpeg vào `debug/` rồi xem). Nếu **cảnh nào sai bao bì sản phẩm** (AI tự vẽ bao bì khác vì ảnh đính kèm chỉ có phần bên trong):
1. Chạy **Retry** kèm ảnh mặt trước bao bì chuẩn (`--ref`, đường dẫn tính từ gốc workspace, file phải tồn tại):
   ```powershell
   vf retry <slug> --scenes <số_cảnh> --ref "reference/<ảnh-mặt-trước-bao-bì>.png" --json
   ```
   Chỉ ảnh sai (video ổn): `vf retry <slug> --scenes <N> --images-only` (xoá ảnh ở mọi bản sao, tạo lại ảnh, giữ clip, không chạy video/giọng/ghép); `--force-images` tạo lại cả ảnh rồi video. Mặc định `retry` giữ ảnh AI đã có và chỉ làm lại chuyển động.
2. `retry` cập nhật `ref_image_relpath` trong `plan.json` + DB, xóa cache clip/ảnh cũ của cảnh, render lại riêng cảnh đó (`force_regenerate`), lồng lại giọng ElevenLabs của cảnh và ghép lại `04_edit/merged_master.mp4`. Render lỗi thì dừng với `ok:false` (mã thoát 2) và **không** chạy hậu kỳ.
3. `read_file` kiểm tra lại `scene_<NN>_first_frame.jpg` mới.

---

## 🧹 3. Tiện Ích
- Cài đặt: `vf verify --json` (Python, thư viện, ffmpeg, Chrome/Edge, Core sạch, workspace); `vf check-clean` (Core có đúng bản đã niêm phong không); `vf workspace doctor --json` (không bao giờ in giá trị bí mật).
- Workspace: `vf new-workspace <tên>`; `vf workspace upgrade` (làm mới launcher và luật agent sau khi Core được cập nhật; không đụng dữ liệu).
- Đồng bộ ép buộc: `vf sync <slug>` (chép mọi ảnh, clip, bản ghép đã lưu sang `projects/<slug>/`; bình thường worker đã làm từng cảnh ngay khi lưu).
- Thời gian làm việc: `vf time <slug> --json` (mỗi lệnh `gen`, `retry`, `edit`, `upscale`, `compose`... tự ghi mốc vào `project.json`; dùng số này khi báo thời gian tạo một video).
- Tiến độ dự án: `vf status <slug> --json`. Cảnh đã sửa trên Web Studio: `vf plan-export <slug>` (ghi `02_plan/plan.from-db.json`).
- Web Studio: `vf studio`.
- Chuyển dữ liệu từ bố cục cũ (nằm trong repo) sang workspace: `vf workspace migrate --from <thư-mục-repo-cũ> --dry-run` rồi chạy thật (chỉ **sao chép**, không xoá nguồn; hỏi người dùng trước vì dung lượng lớn).
- **NGUY HIỂM — không hoàn tác:** `vf flow-cleanup` sao lưu rồi xoá toàn bộ ảnh, video, tệp tải lên và thùng rác trên `flow.google.com`; chỉ chạy khi người dùng yêu cầu rõ và thêm `--yes`.
