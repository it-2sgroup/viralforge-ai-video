# Nghiên cứu sâu để ra kịch bản đột biến

Tài liệu này là cẩm nang cho AI Agent ở Giai đoạn 1 (xem `AGENTS.md`). Mục tiêu: không viết kịch bản trung bình. Kịch bản hay đến từ **ba thứ nhìn thấy được**: bằng chứng về khách hàng thật, hiểu vì sao video khác thành công, và một **điểm đột biến** có chủ đích. Vì vậy "nghiên cứu đủ sâu" được đo bằng các con số mà `vf research-check` kiểm tra, không phải bằng cảm giác.

## 1. Agent nghiên cứu ở đâu và bằng gì

| Việc | Công cụ |
|---|---|
| Tìm video viral, đối thủ, review, diễn đàn, xu hướng | Tìm kiếm web và trình duyệt của chính Agent, theo các truy vấn trong `research_plan.json` |
| Đọc số liệu và bình luận của một link | `vf source add ... --fetch [--with-comments 10]` (chỉ đọc thông tin công khai của trang, **không tải video**) |
| Tải video mẫu, tách nhịp cắt, bóc lời thoại, trích khung hình khóa | `vf research-add` (tải video về máy, **phải hỏi người dùng trước**) |
| Xem khung hình, ảnh sản phẩm | Công cụ đọc ảnh của Agent (`read_file`) |
| Mở rộng từ khóa theo ngách của bạn | `vf research-plan` (dùng `<workspace>/niches/*.json` nếu khớp) |

Code không tự tìm kiếm thay Agent: nó **lập kế hoạch, ghi sổ chứng cứ, đo độ sâu và chặn viết kịch bản khi còn nông**.

## 2. Quy trình

```powershell
vf new <slug> --title "..." --product "..." --campaign <chiến-dịch>
vf research-plan <slug> --depth standard      # hoặc quick | deep
# ... làm từng đợt W1..W5 trong 01_research/research_plan.json ...
vf source add <slug> --url ... --kind viral --hook ... --structure ... --why-viral ...
vf research-check <slug> --strict             # lặp lại đến khi đạt; mỗi lần đọc next_actions và làm tiếp
```

### Mức độ sâu (mọi con số là mức tối thiểu)

| Tiêu chí | quick | standard | deep |
|---|---|---|---|
| Nguồn khác nhau | 6 | 12 | 20 |
| Nền tảng khác nhau | 2 | 3 | 4 |
| Video đã giải phẫu (hook + cấu trúc/lý do viral) | 3 | 6 | 10 |
| Nguồn giọng khách hàng (bình luận, review, diễn đàn) | 2 | 5 | 10 |
| Nỗi đau có bằng chứng | 3 | 5 | 7 |
| Mong muốn | 2 | 3 | 4 |
| Lý do chưa mua | 1 | 2 | 3 |
| Câu khách dùng nguyên văn | 3 | 6 | 10 |
| Đối thủ đã phân tích | 2 | 3 | 5 |
| Khoảng trống chưa ai khai thác | 1 | 2 | 3 |
| Kiểu hook khác nhau trong các ý | 2 | 3 | 4 |
| Ý tưởng ứng viên đã chấm điểm | 3 | 5 | 7 |
| Ý đã loại kèm lý do | 1 | 2 | 3 |
| Điểm trung bình của ý được chọn | 3.6 | 4.0 | 4.2 |
| Độ mới của ý được chọn | 3 | 4 | 4 |
| Thời gian nghiên cứu khuyến nghị (phút) | 10 | 25 | 45 |

Thời gian chỉ để tham khảo (thời gian là thước đo chất lượng yếu); điều kiện chặn là các con số còn lại. Dùng `deep` cho sản phẩm chủ lực hoặc chiến dịch lớn, `standard` cho video thường, `quick` chỉ khi người dùng yêu cầu nhanh.

### Năm đợt nghiên cứu

1. **W1 Thị trường và đối thủ**: ai đang bán, bằng góc nào, góc nào đã bão hòa.
2. **W2 Video viral cùng ngách**: xem kỹ từng video, ghi hook (3 giây đầu), cấu trúc từng cảnh, cảm xúc, lý do viral, điều có thể dùng và điều phải tránh. Chỉ ghi video đã xem thật.
3. **W3 Giọng nói khách hàng**: bình luận dưới video viral, review Shopee/Lazada (cả 1-3 sao lẫn 5 sao), diễn đàn, hỏi đáp. Lấy **nguyên văn**.
4. **W4 Xu hướng và khoảng trống**: format đang lên, âm thanh, và điều mọi người đang lặp lại (góc bão hòa) để tìm góc còn trống.
5. **W5 Ý tưởng đột biến**: áp dụng kỹ thuật sáng tạo, nghĩ nhiều ý, chấm điểm, loại thẳng tay, chọn một.

### Quy tắc trung thực

- Chỉ ghi số liệu, trích dẫn và link **đã thấy trên màn hình**. Không suy đoán, không bịa. Không truy cập được thì ghi `--note "không xác minh được"` và đừng dùng làm bằng chứng.
- Mỗi nguồn ghi ngay khi xem xong bằng `vf source add`; giao diện hiện từng nguồn theo thời gian thực.
- Mỗi nỗi đau trong `insights.json` phải có `evidence` (link/số thứ tự nguồn) hoặc `quote`.

## 3. Định dạng file

Có schema trong `schemas/`: `source.schema.json`, `insights.schema.json`, `concepts.schema.json`.

`01_research/sources.jsonl` (mỗi dòng một nguồn, do `vf source add` ghi): `kind`, `platform`, `urls`, `title`, `author`, `metrics {views, likes, comments, shares}`, `hook`, `structure`, `emotion`, `why_viral`, `takeaway`, `note`, `quotes[]`, `relevance` (1-5).

`01_research/insights.json`:
```json
{
  "audience": {
    "pains": [{"text": "Nước nguội sau vài giờ", "intensity": 4, "evidence": ["https://..."], "quote": "<câu khách viết nguyên văn>"}],
    "desires": ["Đồ uống giữ đúng nhiệt cả ngày"],
    "objections": [{"text": "Sợ rò rỉ trong túi", "answer_idea": "Đặt bình lên giấy trắng nhiều giờ"}],
    "phrases": ["<câu khách 1>", "<câu khách 2>"]
  },
  "market": {
    "competitors": [{"name": "Hãng A", "angle": "Khoe chất liệu", "weakness": "Không chứng minh thời gian giữ nhiệt"}],
    "saturated_angles": ["Rót nước nóng cận cảnh"],
    "whitespace": ["Một khung hình chứng minh cùng lúc thời gian và độ kín"]
  }
}
```

`01_research/concepts.json`:
```json
{
  "candidates": [
    {"id": "c1", "name": "Đồng hồ và giấy trắng", "hook": "8 tiếng nữa tôi mới mở nắp. Cược không?", "hook_pattern": "challenge",
     "big_idea": "...", "twist": "Hai bằng chứng (thời gian, khô ráo) trong cùng một khung", "technique": "juxtaposition",
     "evidence": ["sources#3", "sources#7"], "scores": {"novelty": 5, "emotional_pull": 4, "hook_3s": 4, "product_proof": 4, "feasibility_ai": 4, "compliance": 5},
     "verdict": "selected", "reason": "Mới nhất và trả lời đúng hai nỗi đau lớn nhất", "risks": "Không hứa số giờ chưa kiểm chứng"},
    {"id": "c2", "name": "Rót nước nóng", "hook_pattern": "result-first", "scores": {"novelty": 1}, "verdict": "rejected", "reason": "Bão hòa, ai cũng làm"}
  ],
  "selected": "c1",
  "rationale": "Vì sao c1 thắng các ý còn lại"
}
```

## 4. Kỹ thuật tạo ý tưởng đột biến

Áp dụng ít nhất hai kỹ thuật cho mỗi vòng ý tưởng và ghi tên vào `technique`:

| Kỹ thuật | Cách làm |
|---|---|
| Đảo ngược | Liệt kê điều mọi video cùng ngách làm, rồi làm ngược lại |
| Thử nghiệm cực đoan | Đẩy sản phẩm tới giới hạn vô lý nhưng kiểm chứng được |
| Ghép hai thế giới | Đặt sản phẩm vào thể loại hoặc bối cảnh không ai nghĩ tới |
| Mở bằng cái kết | Mở bằng kết quả, rồi quay ngược lại cho thấy vì sao |
| Bóc phốt hiểu lầm | Phá một niềm tin sai phổ biến lấy từ bình luận thật |
| Góc nhìn nhân vật bất ngờ | Kể qua mắt đối thủ, đồ vật hoặc người thân |
| Ràng buộc khắt khe | Một tay, một cú máy, 10 giây, không lời |
| Giác quan trước, lời sau | Dẫn bằng âm thanh hoặc chất liệu thỏa mãn |
| Nguyên văn khách hàng | Dùng chính câu của khách làm hook |
| Đổi tỉ lệ | Phóng cực lớn hoặc thu cực nhỏ |

Kiểu hook: `curiosity-gap`, `contrarian`, `pain-callout`, `result-first`, `pattern-interrupt`, `story`, `social-proof`, `challenge`, `myth-bust`, `before-after`.

Thang chấm (1-5): `novelty` độ mới so với các video đã khảo sát, `emotional_pull`, `hook_3s`, `product_proof` (sản phẩm tự chứng minh trên hình), `feasibility_ai` (làm được bằng Flow, 9:16, nhân vật đồng nhất), `compliance` (chính sách quảng cáo và TikTok Shop).

## 5. Từ nghiên cứu sang kịch bản

- `brief.json` phản ánh ý được chọn: nỗi đau và điểm nổ thị giác lấy từ `insights.json`, không viết lại từ trí nhớ.
- Cảnh 1 của `plan.json` thực hiện đúng `hook` của ý được chọn; lời thoại dùng `phrases` nguyên văn khi hợp.
- `vf plan-validate` chặn khi đã có `research_plan.json` mà độ sâu chưa đạt (`--skip-depth-check` chỉ dùng khi người dùng yêu cầu rõ).
- Mọi thứ ở đây hiện trực tiếp trên Web Studio: tab **Nghiên cứu và kịch bản** của video (độ sâu, nguồn, khán giả và thị trường, ý tưởng đột biến, brief, kịch bản từng cảnh).
