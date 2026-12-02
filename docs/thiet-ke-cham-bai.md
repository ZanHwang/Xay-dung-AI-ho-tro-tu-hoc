# Thiết kế: Chấm tự luận đáng tin cậy cho người tự học (giai đoạn 2)

> Trạng thái: **hướng đã chốt, chưa code** (01/12/2026). Owner chốt: **không dùng giáo viên** — TuHoc là app tự học,
> người quyết ở những chỗ AI không chắc là **chính người học**. Giai đoạn 1 (ghép nhánh, một lõi chấm, chấm nền, tệp ở
> R2, gpt-4o) đã lên web — xem PROJECT-OVERVIEW mục 8.

## 0. Bài toán

Góp ý của cô: *"Nếu chỉ để LLM chấm thì các em có tin là nó chấm đúng 100% không? Các em có giải pháp gì không? Từ đó
đề xuất cá nhân hoá như nào."*

Đồ án trả lời đúng 3 câu đó, mỗi câu có số liệu:

1. **AI chấm đúng tới đâu?** → một công cụ đo, không cần giáo viên (mục 2).
2. **Giải pháp?** → các cơ chế làm điểm đáng tin hơn, mỗi cơ chế đo được nó cải thiện bao nhiêu; chỗ AI không chắc thì
   **nói thật với người học** và để người học xác nhận, không trả một con số giả chắc chắn (mục 3).
3. **Cá nhân hoá?** → từ lỗi theo từng tiêu chí (chỉ lấy điểm đủ tin cậy), dựng hồ sơ điểm yếu và gợi ý ôn (mục 4).

Thông điệp: **không hứa AI đúng 100%, mà đo được nó đúng tới đâu, biết khi nào nó không chắc, và để người học quyết ở
đúng những chỗ đó.**

## 1. Bằng chứng từ giai đoạn 1 (đo thật 01/12/2026, 2 bộ ảnh viết tay)

| Khâu | Lỗi đã thấy | Model |
|---|---|---|
| 1. Đọc (OCR) | "9,5 m" → "0,5 m" ở đề (đọc 2 lần, sai giống nhau nên phép "khớp số" vẫn cho qua) | gpt-4o-mini |
| | Bài làm 10/3 → −10/3, 37/3 → −37/3; (t−1) → (t+1) | cả gpt-4o |
| | Bỏ sót "độ âm điện lớn (như O, N, F)" → bị trừ oan 1 điểm vì "thiếu" đúng ý đó | gpt-4o-mini |
| 2. Hiểu đề | Mẩu câu bị cắt ở mép ảnh bị tính là câu hỏi → thang điểm sai, không ra tổng | gpt-4o-mini |
| 3. Đáp án / barem | AI tự lập barem thêm tiêu chí "Nêu ví dụ (2 điểm)" đề không hỏi → trừ 2 điểm | gpt-4o |
| | AI không tự giải được bài Vật lý (v₀ = 10 m/s, a = −1 m/s²), vẫn lập barem chấm | gpt-4o |
| 4. Chấm | Bài Vật lý: phương trình (1) đúng nhưng 0/10 — không có điểm cho phần lập luận đúng | gpt-4o |

Khâu đọc và khâu đáp án yếu hơn khâu chấm. Các phép kiểm hiện có ("trích dẫn phải có thật", "đọc 2 lần khớp số") chỉ
bắt được lỗi *bịa*, không bắt được lỗi *đọc sai giống nhau* hay *bỏ sót*.

## 2. Công cụ đo (G2.1 — làm đầu tiên)

Công cụ chạy bộ chấm trên một loạt bài đã biết trước "điểm đúng", in ra AI lệch bao nhiêu ở từng khâu, và chi phí.
Mỗi cải tiến ở mục 3 được chạy lại trên cùng bộ bài → **bảng trước/sau** cho báo cáo. Chạy trên máy (`backend/eval/`),
không ghi DB; bộ bài lưu **ngoài repo** (`D:\WORKSPACE\do an\mau-cham-bai\`).

### 2.1 Bài làm "cài lỗi biết trước" (nguồn chính, owner tự làm được)
- Lấy đề có đáp án/hướng dẫn chấm (SGK, sách bài tập, đề có thang điểm). Owner viết tay **một bài làm đúng** và các
  bản **cố tình sai một chỗ**, theo danh sách lỗi soạn sẵn cho từng đề:
  sai một con số · sai dấu · thiếu một ý · sai một khái niệm · đúng hướng nhưng sai đáp số · thừa ý không liên quan.
- Mỗi bản có tệp `manifest.json`: barem, **điểm mong đợi từng tiêu chí** (vì biết đã cài lỗi gì), và **bản chép đúng**
  (để đo khâu đọc).
- Mục tiêu: 8–10 đề × 4–6 bản ≈ 40–50 bài, gồm cả môn lý thuyết và môn tính toán.

### 2.2 Kiểm thử biến đổi (không cần điểm đúng)
Đo AI có **nhất quán** không — mỗi phép là một tính chất bài chấm đúng phải có:

| Phép thử | Mong đợi |
|---|---|
| Chấm cùng bài 3 lần | cùng điểm |
| Viết lại cùng ý bằng câu khác | cùng điểm |
| Thêm một ý đúng còn thiếu | điểm không giảm |
| Xóa một ý đúng | điểm không tăng |
| Đổi thứ tự các ý | cùng điểm |

Kết quả dạng: "x% trường hợp AI đổi điểm khi chỉ viết lại câu".

### 2.3 Bộ dữ liệu công khai có điểm người chấm (tùy chọn)
Ví dụ ASAP-SAS (Kaggle): câu trả lời ngắn, mỗi bài 2 người chấm → có sẵn **mốc người–người** (2 người chấm lệch nhau
bao nhiêu; AI chỉ cần lệch không hơn mức đó). Tiếng Anh; **phải kiểm giấy phép dùng trước**.

### 2.4 Chỉ số

| Khâu | Chỉ số |
|---|---|
| Đọc | tỉ lệ con số/biểu thức đọc sai; tỉ lệ dòng bị bỏ sót (so bản chép đúng) |
| Hiểu đề | số câu nhận đúng / sai / thừa |
| Chấm | sai số trung bình mỗi câu (thang 10); % câu lệch ≤ 0,5 điểm; QWK (với 2.3) |
| Nhất quán | % phép thử ở 2.2 bị vi phạm |
| Tin cậy | đường "tỉ lệ câu AI tự tin ↔ sai số" (mục 3.5) |
| Chi phí | USD và giây mỗi bài |

## 3. Giải pháp: cơ chế tin cậy theo từng khâu

### 3.1 Khâu đọc — người học xác nhận bản chép
- Sau khi đọc, trang hiện **bản chép cạnh ảnh gốc**; con số và biểu thức được tô nổi, chỗ AI chưa chắc tô màu khác.
  Người học sửa chỗ sai (chữ của mình, mình đọc đúng nhất) rồi mới bấm chấm. Tự học nên không có chuyện gian lận.
- **Đọc kiểm chéo con số**: vùng có số được đọc lại riêng (ảnh cắt phóng to hoặc model khác); không khớp → tô "chưa
  chắc" để người học xem, không âm thầm chọn một.
- **Chọn câu cần chấm**: người học chọn câu trên đề (hoặc gõ mã câu) thay vì để AI đoán từ ảnh cắt.

### 3.2 Khâu đáp án / barem
- **Thứ tự nguồn**: đáp án/barem người học tải lên (từ sách, đề có hướng dẫn chấm) > AI tự lập. Barem AI tự lập luôn
  ghi rõ "do AI lập" và hạ độ tin cậy của câu.
- **Kiểm barem bám đề**: mỗi tiêu chí AI lập phải trỏ được tới một yêu cầu trong đề (trích đoạn đề); tiêu chí không trỏ
  được (như "Nêu ví dụ" khi đề không hỏi) bị loại.
- **Câu tính toán**: AI giải kèm phép tính SymPy, máy tính lại (dùng chung cơ chế với thiết kế Luyện thi). Không kiểm
  được đáp số → không tự cho điểm phần kết quả, chỉ nhận xét lập luận.

### 3.3 Khâu chấm
- **Chấm nhiều lần** (3 lần, đổi thứ tự tiêu chí / cách hỏi): độ lệch giữa các lần = độ không chắc.
- **Điểm từng bước cho bài tính**: so từng phương trình của người học với lời giải (SymPy kiểm tương đương) → có điểm
  cho phần làm đúng.
- Giữ các phép kiểm đã có: trích dẫn nguyên văn, đúng số tiêu chí, điểm trong giới hạn.

### 3.4 Độ tin cậy mỗi câu
Thấp khi: còn số "chưa chắc" ở khâu đọc; barem do AI lập; đáp số không kiểm được; các lần chấm lệch nhau quá ngưỡng.
Mỗi câu hiện **lý do cụ thể** ("chữ số ở dòng 6 chưa chắc", "các lần chấm lệch 1,5 điểm").

### 3.5 Nói thật khi không chắc
- Câu đủ tin cậy → một điểm.
- Câu không đủ → **khoảng điểm** ("khoảng 2–3/5") + lý do + lời giải đúng để người học tự đối chiếu; tổng điểm cũng là
  khoảng nếu có câu chưa chắc. Không trả một con số giả chắc chắn.
- **Ngưỡng chọn bằng dữ liệu** (công cụ đo): đường "tỉ lệ câu AI tự tin ↔ sai số". Kết quả báo cáo dạng: *"AI tự tin
  ở 70% số câu với sai số trung bình 0,3 điểm; 30% còn lại báo khoảng điểm kèm lý do."*

## 4. Cá nhân hoá

- Mỗi tiêu chí bị trừ điểm được gắn **loại lỗi** (bộ chung mọi môn): thiếu ý · sai kiến thức · sai tính toán · sai đơn
  vị / dấu · lập luận thiếu bước · trình bày; và gắn **chủ đề** (dùng chủ đề tài liệu của Lộ trình).
- **Chỉ dùng điểm đủ tin cậy hoặc đã được người học xác nhận** — không cá nhân hoá trên điểm có thể sai.
- Hồ sơ điểm yếu theo chủ đề × loại lỗi → gợi ý quiz đúng chủ đề (quiz có sẵn), bài tương tự, nhắc ôn; theo dõi lỗi
  lặp lại qua các lần làm bài.

## 5. Dữ liệu cần thêm

- Mỗi lần chấm: model, số lượt gọi, token, chi phí, thời gian, độ tin cậy từng câu và lý do.
- Bản chép người học đã xác nhận (và chỗ đã sửa).
- Loại lỗi + chủ đề của từng tiêu chí bị trừ điểm.

## 6. Chi phí

Phần đọc ảnh chiếm phần lớn. Chấm 3 lần chỉ nhân phần chấm (lượt gọi chữ, nhỏ); đọc kiểm chéo vùng số thêm 1 lượt ảnh
nhỏ mỗi trang. Ước tăng ~30–50% so với 0,033 USD/bài hiện nay — đo bằng công cụ đo trước khi bật mặc định.

## 7. Giai đoạn

| Bước | Nội dung | Đo |
|---|---|---|
| G2.1 | Công cụ đo + danh sách lỗi cần cài cho từng đề + đo hệ thống hiện tại làm mốc | mọi chỉ số mục 2.4 |
| G2.2 | Xác nhận bản chép, chọn câu cần chấm, đọc kiểm chéo số | khâu đọc, sai số |
| G2.3 | Thứ tự nguồn đáp án, kiểm barem bám đề, SymPy cho câu tính | khâu đáp án, sai số |
| G2.4 | Chấm nhiều lần, điểm từng bước, độ tin cậy, khoảng điểm | nhất quán, đường tin cậy |
| G2.5 | Loại lỗi, hồ sơ điểm yếu, gợi ý ôn | đánh giá định tính / khảo sát người dùng |

Mỗi bước có plan + checklist riêng để owner duyệt.
