# Hướng dẫn test thật và đo số liệu (02/12/2026)

Dành cho Hoàng. Code đã viết xong và đã qua test tự động (AI giả, không tốn tiền). File này gồm: (1) những gì mới
trong app, (2) test thật trên web theo từng kịch bản, (3) các chỉ số cần đo cho báo cáo, đo thế nào, tốn bao nhiêu.

Quy ước: **[tốn tiền]** = gọi OpenAI thật, ghi chi phí ước tính. Dữ liệu mẫu ở `D:\WORKSPACE\do an\mau-cham-bai\`.
Kết quả đo lưu ở `D:\WORKSPACE\do an\ket-qua-do\` (ngoài repo, không commit).

---

## 1. Có gì mới

| Phần | Thay đổi | Ai nhìn thấy |
|---|---|---|
| Chấm bài | Hai kiểu nộp: đề và bài làm riêng / **làm ngay trên đề** (1 ô ảnh, mỗi ảnh tính 1 trang) | Trang Chấm bài |
| Chấm bài | AI **đọc mỗi trang 1 lần** rồi dừng **"Chờ bạn xem bản đọc"**: ảnh gốc bên trái, bản đọc sửa được bên phải, ô **"Nhờ AI sửa"** | Sau khi nộp |
| Chấm bài | **Không còn điểm**: mỗi câu Đúng / Sai / Đúng một phần + giải thích + cách sửa; đầu bài "x/y câu đúng" | Kết quả |
| Chấm bài | **Mức chắc chắn** từng câu: "AI chắc chắn" / "Nên xem lại" + lý do | Kết quả |
| Chấm bài | Câu nghi đọc đề sai (2 phương án giống nhau, AI ra nhiều đáp án, thiếu hình, 2 lượt giải lệch, SymPy lệch) được **giữ lại "cần kiểm tra"**, các câu khác vẫn chấm | Kết quả |
| Chấm bài | Đề nhiều phần (Phần I/II/III đánh số lại): mã câu I.1, II.1a…; "trắc nghiệm nhiều phương án lựa chọn" không còn bị hiểu là "chọn nhiều đáp án" | Kết quả |
| Chấm bài | **Kiểm đáp án bằng SymPy** (câu trắc nghiệm có giá trị tính được) | Lý do trong "Mức chắc chắn" |
| Chi phí | C2: đọc trang bằng **gpt-4o-mini trước**, trang mini không chắc mới đọc lại bằng gpt-4o | Không thấy (rẻ hơn) |
| Chi phí | C3: **lưu đáp án AI tự giải theo nội dung câu**, dùng chung mọi người; câu trùng không giải lại | Lần nộp lại nhanh, rẻ hơn |
| Cá nhân hoá | Tab **"Câu cần làm lại"**: làm lại từng câu sai theo chủ đề, đúng thì ra khỏi danh sách; **"Luyện thêm chủ đề này bằng quiz mới"** | Trang Chấm bài |
| Hỏi AI | **Tìm kiếm lai** vector + BM25 (bỏ từ phổ biến), gộp bằng RRF (tắt bằng `RAG_HYBRID=false`); **xếp hạng lại bằng gpt-4o-mini** có sẵn nhưng TẮT (`RAG_RERANK=true` để bật — chỉ bật nếu M10 thấy tốt hơn) | Câu trả lời trích đúng đoạn hơn khi hỏi thuật ngữ hiếm |
| Quiz | **Lịch ôn theo FSRS-6** (tắt bằng `REVIEW_MODEL=ladder`) + **"Mức nắm chủ đề"** trong tab Quiz của môn | Tab Quiz của môn |

Biến cấu hình mới (đều có mặc định trong code, không bắt buộc đặt trên Render): `EXAM_READ_MODEL` (mặc định
`gpt-4o-mini`, chỉ cho trang chữ in; để trống = chỉ dùng gpt-4o), `EXAM_MATCH_MODEL` (để trống; đo A/B ở M3), `RAG_RERANK` (tắt), `EXAM_REVIEW_BEFORE_GRADING` (mặc định bật), `RAG_HYBRID` (bật),
`RAG_RRF_K` (60), `REVIEW_MODEL` (`fsrs`).

Đợt rà soát mục G (02–03/12/2026, chi tiết `docs/ke-hoach-hoan-thien.md` mục G) — **đang chạy trên app** không cần cờ:
bỏ dòng đầu/chân trang lặp khi xử lý tài liệu; bộ nhớ đệm OCR/mô tả hình dùng chung theo nội dung trang; OCR và mô tả
hình chạy song song; tìm kiếm câu hỏi nối tiếp nhúng 2 câu một lần + gộp RRF; ghép đoạn liền kề khi đưa vào câu trả lời;
Đọc dùng lại bản tóm tắt cũ (gõ "tóm tắt lại" để làm mới); Lộ trình bỏ phần chồng lấn giữa các đoạn; quiz lọc câu gần
trùng (cặp tiếng liền nhau + cùng đáp án); lịch ôn FSRS; nén ảnh bài làm lớn ngay trên máy (> 2048 px hoặc > 1,5 MB);
kết quả chấm hiện trước, gắn lỗi chạy nền; "Câu cần làm lại" xếp theo lỗi gần đây nặng hơn (nửa đời 30 ngày) và gộp tên
chủ đề chỉ khác dấu câu/hoa-thường; gợi ý "Bạn đã sai chủ đề này N lần" ở kết quả chấm.

**Cờ mới, mặc định TẮT / giữ như cũ — chỉ bật sau khi đo (M18):**

| Cờ | Mặc định | Bật để |
|---|---|---|
| `CHUNK_MODE` / `CHUNK_TARGET` | `chars` / 1000 | `sentences`: chia đoạn theo câu (**đổi thì phải lập chỉ mục lại tài liệu — hỏi trước**) |
| `EMBED_TITLE` | tắt | thêm tên tài liệu vào phần nhúng của mỗi đoạn (cũng cần lập chỉ mục lại) |
| `RAG_FIGURE_IN_ANSWER` | tắt | gửi hình liên quan kèm câu hỏi cho model trả lời, thay bước "xem hình" riêng |
| `CAPTION_MODEL` / `CAPTION_DETAIL` | trống (= model đọc ảnh, `auto`) | mô tả hình bằng model rẻ hơn / ảnh `low` |
| `EXAM_SOLVE_MODEL` / `EXAM_STRUCTURE_MODEL` | trống (= `EXAM_VISION_MODEL`) | bước giải + kiểm đáp án / bước tách câu dùng model khác (gpt-4.1, gpt-5-mini…) |
| `REASONING_EFFORT` | `low` | mức suy nghĩ của model gpt-5 / o (chỉ có tác dụng với các model đó) |
| `EXAM_SPLIT_PAGES` | tắt | đọc trang bài làm viết tay nét (≥ 1000×1400 px, dọc) thành nửa trên + nửa dưới |

Bảng mới trên Neon (tạo tự động khi máy chủ khởi động): `exam_key_cache` (đã có), `exam_mistakes`.

---

## 2. Test thật trên web

Làm lần lượt. Mỗi kịch bản: làm gì → phải thấy gì. **Gặp lỗi thì ghi lại**: kịch bản số mấy, bước nào, chụp màn hình
(cả thông báo lỗi nếu có), giờ xảy ra — gửi cho Claude là đủ để tìm nguyên nhân.

### T1. Đề và bài làm riêng — bài sai (bo-1, Lý 10 bài 1.11) [tốn tiền ~0,05 USD]
1. Chấm bài → "Đề và bài làm riêng" → Đề thi: ảnh `bo-1\de\…`, Bài làm: ảnh `bo-1\bai-lam\…` → "Nhận diện và chấm bài".
2. Phải thấy "Đang chấm…" rồi tự chuyển sang **"Xem bản đọc trước khi chấm"** (không cần tải lại trang).
3. Mỗi trang: ảnh gốc bên trái, bản AI đọc bên phải. So từng con số (9,5 m; 0,5 m; 10/3; 37/3).
4. Thử ô "Nhờ AI sửa": gõ ví dụ "dòng cuối a = 37/3 chứ không phải 3/37" → "AI sửa" → bản đọc đổi đúng chỗ đó, chỗ khác giữ
   nguyên. (Nếu bản đọc đã đúng thì gõ một yêu cầu sửa thử rồi sửa lại tay.)
5. "Xác nhận và chấm" → kết quả. **Đúng phải là: Sai** (đáp đúng v₀ = 10 m/s, a = −1 m/s²; bài ra 10/3 và 37/3).
   Phải có giải thích lỗi và hướng sửa; đầu bài "0/1 câu đúng"; không có chữ "điểm".

### T2. Đề và bài làm riêng — tự luận đúng (bo-2, Sinh câu 6–7) [~0,05 USD]
Như T1. Kỳ vọng: 2 câu **Đúng** (hoặc Đúng một phần nếu AI thấy thiếu ý — ghi lại ý AI nói thiếu để đánh giá có hợp lý
không). Mức chắc chắn tự luận thường là "Nên xem lại" (đáp án AI tự lập, chưa kiểm chứng độc lập) — đúng như thiết kế.

### T3. Làm ngay trên đề (bo-5) [~0,03 USD]
1. Chọn **"Làm ngay trên đề"** → chỉ còn 1 ô "Ảnh có cả đề và bài làm" (ô Đề thi/Bài làm biến mất) → chọn ảnh bo-5.
2. Bản đọc: mỗi ảnh hiện **2 lần** — "Đề thi · … Trang 1" (chỉ chữ in) và "Bài làm · … Trang 1" (chỉ phần viết tay). Kiểm
   tra bản đọc đề không lẫn chữ viết tay và ngược lại.
3. Xác nhận → kỳ vọng **tất cả Đúng** (bo-5 là bài làm đúng hết).

### T4. Đề THPT nhiều phần, ảnh nén (bo-4, Toán 12 Đề 003) [~0,1 USD]
1. "Làm ngay trên đề" → 2 ảnh bo-4.
2. Bản đọc đề: ảnh nhỏ nên **sẽ có chỗ đọc sai** (lần đo trước: "x² − 2x" thành "x − 2x", phương án A và C giống nhau).
   **Sửa tay cho đúng với ảnh** trước khi xác nhận — đây chính là mục đích của bước xem bản đọc.
3. Kết quả: mã câu I.1–I.7, II.1a…, III.1…; Phần I: bài làm khoanh D, B, B, C, A, A, D. Đáp đúng I.1–I.6 = D, B, B, C, A, A →
   kỳ vọng **I.1–I.6 Đúng** sau khi bạn đã sửa bản đọc; I.7 (đồ thị) có thể bị giữ "thiếu đồ thị" — đúng thiết kế.
4. Thử lại **không sửa** bản đọc (nộp lần 2, xác nhận ngay): câu đọc sai phải hiện **"cần kiểm tra"** (phương án đọc giống
   nhau / nhiều đáp án) chứ **không được** chấm "Sai" oan. Ghi lại câu nào vẫn bị chấm Sai oan (nếu có).

### T5. Sửa bản đọc sau khi có kết quả
Ở một bài đã chấm (T1–T4): "Sửa bản đọc và chấm lại" → sửa một chỗ → "Xác nhận và chấm" → kết quả cập nhật. "Hủy" đóng
khung không đổi gì.

### T6. Bộ nhớ đệm đáp án (C3)
Dùng **tài khoản thứ hai** (hoặc nhờ bạn), nộp lại đúng bộ T3 hoặc T4, xác nhận bản đọc **giống hệt** lần trước. Kỳ vọng:
chấm xong nhanh hơn rõ (không còn bước tự giải). Kết luận từng câu phải giống lần 1. (Số liệu chính xác: mục 3, M5.)

### T7. Câu cần làm lại + tạo quiz
1. Sau T1/T4 (có câu sai): Chấm bài → tab **"Câu cần làm lại"**.
2. Phải thấy: số câu còn lại, từng câu sai theo chủ đề với đủ đề và phương án, chưa lộ đáp án.
3. Chọn sai → "Kiểm tra": hiện đáp án, lời giải, câu vẫn ở lại. Chọn đúng → số câu còn lại giảm 1, "Đã sửa" tăng 1; tải lại trang thì câu đó không còn.
4. "Luyện thêm chủ đề này bằng quiz mới" → chọn môn → Tạo quiz → "Làm ngay" mở thẳng quiz (tốn một lượt gọi AI).

### T8. Hỏi AI — tìm kiếm lai
Trong một môn có tài liệu PDF: hỏi một câu chứa **thuật ngữ hiếm / tên riêng / mã số** có trong tài liệu (ví dụ tên một định
lý, một chất, một năm). Kỳ vọng: câu trả lời trích đúng trang chứa thuật ngữ đó. Hỏi thêm 2–3 câu thường để chắc không tệ đi.

### T9. Quiz — lịch ôn và mức nắm chủ đề
1. Làm 1 quiz trong một môn (cố ý sai 1–2 câu).
2. Tab Quiz của môn → khung **"Mức nắm chủ đề"**: chủ đề có câu sai đứng đầu (% thấp hơn).
3. Câu sai đến hạn ôn sau khoảng 1 giờ; câu đúng lần đầu khoảng 1 ngày (xem ở "Hôm nay"/mục ôn tập như trước).

### T10. Trường hợp xấu
- Ảnh không phải bài thi (ảnh phong cảnh) → thông báo không đọc được, không treo.
- Gửi lẫn cả hai kiểu (không làm được trên giao diện — bỏ qua).
- Thoát trang khi đang chấm rồi mở lại từ "Đã chấm" → kết quả vẫn ra.

---

## 3. Số liệu cho báo cáo

Chạy trên máy (cần `backend\.env` có `OPENAI_API_KEY`). Lệnh chạy trong thư mục `backend`:
`venv\Scripts\python -m grading_eval.run_photos <thư-mục-bộ> "D:\WORKSPACE\do an\ket-qua-do" --label <tên>`.
Mỗi lần chạy ra `report.md` (bảng) + `result.json` (đầy đủ). Lưu ý: công cụ chấm thẳng trên bản AI đọc (không có bước
người xem bản đọc) — đó là **mốc "AI tự làm hết"**; bước xem bản đọc được đo riêng ở M4.

Mỗi bộ cần `ban-dung.json` (câu nào đúng/sai, đáp án đúng) để so: bo-4 đã có (Claude giải Phần I); bo-1, bo-2, bo-5 cần
tạo — **nhờ Claude soạn từ ảnh, bạn duyệt** (không tốn tiền). bo-3-sach có sẵn.

| # | Chỉ số | Định nghĩa | Cách đo | Chi phí | Mục báo cáo |
|---|---|---|---|---|---|
| M1 | **Độ khớp với người chấm** | số câu AI kết luận đúng/sai giống người chấm ÷ số câu tính được | `run_photos` từng bộ (bo-1, bo-2, bo-3-sach, bo-4, bo-5, G1) | ~0,05–0,15 USD/bộ | 4.5.6 |
| M2 | **Sai số đọc ảnh** | sai số chữ số (multiset) và tỉ lệ chữ bị sót, so `ban-chep.txt` | `run_photos` trên bộ có `ban-chep.txt` (bo-5, G1) | như M1 | 4.5.6 |
| M3 | **So sánh cấu hình đọc / ghép** | M1, M2, USD, giây của: (a) đọc mini trước (mặc định) và chỉ gpt-4o; (b) ghép bài làm bằng gpt-4o (mặc định) và bằng mini | (a) `--read-model gpt-4o-mini` / `--read-model none`; (b) đặt `EXAM_MATCH_MODEL=gpt-4o-mini` khi chạy | ×3 M1 | 4.5.6, 4.6 |
| M4 | **Hiệu quả bước xem bản đọc** | M1 khi chấm trên bản AI đọc **so với** sau khi người học sửa bản đọc | bản AI đọc: M1. Bản đã sửa: làm T4 trên web, ghi kết luận từng câu, so `ban-dung.json` | ~0,1 USD | 4.5.6 |
| M5 | **Bộ nhớ đệm đáp án (C3)** | lượt gọi, USD, giây của lần chấm 2 so lần 1; % kết luận giống nhau | `run_photos … --twice` | ~1,3× M1 | 4.6 |
| M6 | **Chi phí và thời gian theo bước** | USD, token, % từng bước (đọc trang, lấy đề, ghép bài, giải đáp án, chấm, phân loại lỗi) | bảng "Chi phí theo bước" trong mọi `report.md` | 0 (có sẵn) | 4.6 |
| M7 | **Mức chắc chắn có đáng tin không** | độ khớp M1 riêng nhóm "AI chắc chắn" và nhóm "Nên xem lại" (nhóm chắc chắn phải khớp cao hơn); số câu được SymPy kiểm | gộp cột "Chắc chắn" của các `report.md` ở M1 (Claude gộp) | 0 | 4.5.6 |
| M8 | **Câu bị giữ lại** | số câu "cần kiểm tra"; trong đó bao nhiêu thật sự do đọc sai / thiếu hình / SymPy lệch | `review_items` trong `result.json`, đối chiếu ảnh | 0 | 4.5.6 |
| M9 | **Thời gian phản hồi trên web** | giây đến khi có kết quả: Hỏi AI (tự đo trong M14), tạo quiz, chấm 1 bài (đọc → xem bản đọc → chấm) | trên web thật, tạo quiz và chấm bài mỗi loại 5 lần, bấm giờ hoặc F12 → Network; ghi Excel | ~0,3 USD | 4.6 |
| M10 | **Tìm kiếm (RAG)** | hit@1, @3, @5, @8, MRR của: vector, BM25, BM25 bỏ từ phổ biến, lai (RRF), lai bỏ từ phổ biến, lai + xếp hạng lại; theo cách chia đoạn và số chiều | `cd backend\research` → `python -m rag_eval.make_questions --n 120` (~0,02 USD) → **duyệt** `questions.csv` (Claude lọc trước, bạn xem lại; cột giu, viết lại ~1/3) → `python -m rag_eval.run_eval --rerank-dim 1536` (~0,15 USD) | ~0,2 USD | 4.5.2 |
| M11 | **Lịch ôn FSRS** (đã đo 02/12) | MAE, AUC, log-loss của hằng số / bậc thang cũ / FSRS-6 trên 10% lượt cuối của dữ liệu thật Duolingo, riêng nhóm có lượt trước trong dữ liệu | `cd backend\research` → `.venv\Scripts\python -m forgetting.eval_fsrs --data forgetting/data/settles.acl16.learning_traces.13m.csv.gz --nrows 3000000` (43 giây) → `forgetting\results\fsrs\ket-qua.md` | 0 | 4.5.5 |
| M12 | **OCR tài liệu** (đã đo) | sai số chữ số, chữ bị sót, giây, USD/trang gpt-4o so mini | có sẵn `ket-qua-do\20261202-1125-ocr\report.md` | 0 | 4.5.7 |
| M13 | **Sinh quiz + kiểm duyệt** (đã đo 02/12 + 04/12) | bắt câu cài sai, loại oan; phân bố đáp án A/B/C/D trước và **sau khi xáo** | `ket-qua-do\20261202-1129-quiz-verifier\report.md` (bắt 24/24, loại oan 2/24, đáp án đúng A/B/C/D = 27/9/11/1); xáo 10.000 lần bằng hàm của app trên 48 câu đó, 0 USD: quy tắc cũ 17 câu không xáo, luôn chọn A đúng 41,1% (`phan-bo-sau-xao.txt`) → sửa 04/12 còn 1 câu, A đúng 24,5% (`phan-bo-sau-xao-da-sua.txt`) | 0 | 4.5.4 |
| M14 | **Gia sư AI** | % trả lời đúng / đúng một phần / sai (gpt-4o-mini chấm theo đoạn gốc, bạn kiểm tay 10 câu); % trích đúng trang; giây trả lời | sau M10: tải các PDF của bộ câu hỏi vào 1 môn của **tài khoản thử** → `set TUHOC_EMAIL=…` `set TUHOC_PASSWORD=…` → `python -m grading_eval.tutor_eval <url-backend> <subject-id> research\rag_eval\data\questions.csv "D:\WORKSPACE\do an\ket-qua-do" --n 30` | ~0,3 USD | 4.5.3, 4.6 |
| M15 | **Cá nhân hoá** | loại lỗi gắn đúng; số tên chủ đề cho mỗi chủ đề thật (1 = gộp được); app chỉ đúng chủ đề yếu nhất | `python -m grading_eval.personalization_eval "D:\WORKSPACE\do an\ket-qua-do"` | ~0,002 USD | 4.5.5 |
| M16 | **Kiểm thử phần mềm** | số test backend / frontend, độ phủ code, số bộ bấm thử giao diện | `venv\Scripts\python -m pytest --cov=app` (02/12: 632 test, phủ 88%); frontend `npx tsx --test …` (64); 20 bộ bấm thử (Claude chạy) | 0 | 4.4 |
| M17 | **Khảo sát người dùng (SUS)** | điểm SUS 0–100 từ 10 câu chuẩn | 5–10 người dùng thử app rồi điền Google Form 10 câu SUS (Claude soạn form + tính điểm) | 0 | 4.7 |
| M18 | **Phép đo A/B của mục G** (chưa đo; mỗi lần chạy gọi AI thật → hỏi trước, kèm ước chi phí) | (a) mô tả hình: USD, giây/tài liệu theo `CAPTION_MODEL`/`CAPTION_DETAIL`; (b) chia đoạn: hit@k, MRR của 4 cách mới (bỏ dòng lặp, theo câu ~500/~1000, + tên tài liệu) — nằm sẵn trong M10; (c) hình trong câu trả lời: chạy M14 hai lần, tắt/bật `RAG_FIGURE_IN_ANSWER`; (d) model từng bước chấm: M1, USD (có cột token suy luận), giây theo `--solve-model` / `--structure-model`; (e) đọc nửa trang: M1, M2, USD bật/tắt `--split-pages` | (a) `python -m grading_eval.doc_cost <thư mục pdf> "D:\WORKSPACE\do an\ket-qua-do" --caption-model gpt-4o-mini --caption-detail low` (so với lần không cờ); (d)(e) `python -m grading_eval.run_photos <bộ ảnh> "D:\WORKSPACE\do an\ket-qua-do" --solve-model gpt-5-mini --structure-model gpt-4.1-mini` / `--split-pages`. Giá gpt-4.1 / gpt-5 trong `run_typed.PRICES` cần đối chiếu trang giá OpenAI trước khi ghi vào báo cáo | tùy lần chạy | 4.5.2, 4.5.3, 4.5.6, 4.5.7, 4.6 |

App dùng FSRS-6 với tham số mặc định (G 5.2) — không còn bước chép trọng số HLR vào app.

### Thứ tự (một người làm, Claude chạy phần máy) — để không phải đo lại
1. Deploy → bạn test T1–T10 trên web, báo lỗi → Claude sửa.
2. **M10 (RAG) trước tiên**: nếu cách chia đoạn khác tốt hơn rõ → lập chỉ mục lại tài liệu (hỏi trước) → mọi số đo về Hỏi AI
   (M14, M9) làm **sau** bước này. Rerank tốt hơn rõ → bật `RAG_RERANK`.
3. **M11 (lịch ôn FSRS)** theo cách đo đã chốt → chụp "Mức nắm chủ đề" cho báo cáo.
4. Claude soạn `ban-dung.json` cho bo-1, bo-2, bo-5 → bạn duyệt; bạn viết tay G1 (số bài bạn quyết khi tới bước này).
5. M1, M2, M6, M7, M8 → M3 → M5 → M4 → M15 → M13 → M14 (sau M10).
6. M9 và M16 trên bản cuối; M17 nếu kịp (không kịp thì ghi vào hạn chế).
7. Claude gom số liệu thành bảng + biểu đồ cho từng mục 4.x; bạn viết lời.

Tổng ước ~2,5 USD. Mỗi lần chạy tốn tiền: Claude hỏi trước, ước chi phí, và tổng hợp kết quả vào bảng cho báo cáo.
