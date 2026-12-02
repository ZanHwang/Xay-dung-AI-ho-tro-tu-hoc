# Thiết kế: Luyện thi — dự đoán đề và sinh đề thi thử có kiểm chứng (Toán tốt nghiệp THPT)

> Trạng thái: **bản thiết kế, chưa code** (01/12/2026). Owner đã chốt hướng này rồi tạm gác để làm sâu phần chấm
> tự luận trước. Khi quay lại: chốt các câu hỏi ở mục 11, rồi lập plan + checklist cho từng giai đoạn.

## 0. Bối cảnh

- Góp ý của giảng viên: RAG / Socratic tutor / "hệ thống hỗ trợ sinh viên" đã quá phổ biến; cần **một điểm nhấn**,
  làm sâu, chuyên nghiệp, đo được.
- Hướng chọn: học "phong cách ra đề" từ đề cũ, dự đoán đề, sinh đề thi thử — và **kiểm chứng bằng máy** từng câu
  AI sinh ra (trả lời câu hỏi "có tin LLM đúng 100% không?").
- Hướng đi kèm làm sau: **ôn đúng ngày thi** (lịch ôn tối ưu theo mô hình quên kiểu FSRS, theo ngày thi và quỹ
  thời gian mỗi ngày).

### Cấu trúc đề Toán tốt nghiệp THPT (từ 2025, giữ nguyên 2026)

| Phần | Hình thức | Số câu | Điểm |
|---|---|---|---|
| I | Trắc nghiệm 4 phương án, chọn 1 | 12 | 0,25/câu → 3 điểm |
| II | Đúng/sai, mỗi câu 4 ý | 4 | tối đa 1/câu → 4 điểm (đúng 3 ý: 0,5; đúng 4 ý: 1) |
| III | Trả lời ngắn | 6 | suy ra 0,5/câu → 3 điểm |

90 phút, tổng 10 điểm. **Cần đối chiếu văn bản chính thức của Bộ**: mức điểm Phần II khi đúng 1–2 ý, điểm Phần III
môn Toán (0,5 là suy ra từ tổng 10), quy tắc ô trả lời ngắn (nhớ là tối đa 4 ký tự gồm dấu "-" và ","). Đã có đề
chính thức 2025, 2026, đề minh họa và rất nhiều đề thi thử sở/trường.

Hệ quả: cấu trúc đề cố định → "dự đoán" là **trong từng phần, chủ đề / mức độ / dạng bài nào sẽ ra**.

## 1. Phân loại câu hỏi (chung cho mọi môn)

Không phân loại theo môn; **gắn nhãn từng ý** theo các chiều độc lập. Một môn/kỳ thi = một "tỉ lệ pha" các nhãn.

**Chiều 1 — Hình thức trả lời** (quyết định cách chấm):

| Hình thức | Chấm |
|---|---|
| Trắc nghiệm 1 đáp án | tự động |
| Trắc nghiệm nhiều đáp án | tự động |
| Đúng/sai (đơn hoặc chùm nhiều ý) | tự động, từng ý |
| Trả lời ngắn (số, biểu thức, từ khóa) | tự động, quy tắc so khớp (làm tròn, dạng viết) |
| Tự luận | theo barem — gắn với phần chấm tự luận |

**Chiều 2 — Bản chất nhiệm vụ** (quyết định cách sinh và kiểm câu hỏi):

| Nhiệm vụ | Ví dụ | Kiểm câu AI sinh |
|---|---|---|
| Ghi nhớ / hiểu lý thuyết | Tư tưởng HCM, Triết | đáp án phải trích được căn cứ trong tài liệu |
| Tính toán ra kết quả | Toán, Lý, phần tính của Kinh tế | máy giải lại (SymPy) |
| Suy luận / chứng minh | hình học, giải tích | cần lời giải mẫu + barem |
| Vận dụng tình huống | liên hệ thực tế | barem |
| Đọc hiểu ngữ liệu | Văn, tiếng Anh | đáp án dựa được vào ngữ liệu |

**Chiều 3 — Mức độ**: Nhận biết / Thông hiểu / Vận dụng / Vận dụng cao (khớp "ma trận đề" quen thuộc).

Cộng thêm: **chủ đề, dạng bài, số điểm**. Cấu trúc đề: **Đề → Phần → Câu → Ý**; nhãn gắn ở mức ý.

Ô làm sâu đầu tiên: **Tính toán × {trắc nghiệm, đúng/sai, trả lời ngắn}** (= đề Toán THPT). Sau đó: Lý thuyết ×
trắc nghiệm (môn đại cương), rồi Tự luận.

## 2. Luồng người dùng

**Học sinh**: Luyện thi → "Toán tốt nghiệp THPT" → **Hồ sơ đề** (ma trận dự đoán chủ đề × mức độ × phần, chủ đề
"chắc chắn ra", "đang tăng", mức tin cậy) → **Tạo đề thi thử** (12/4/6, đồng hồ 90 phút) → chấm ngay theo thang
điểm Bộ → phân tích theo ô ma trận ("mất điểm ở Xác suất có điều kiện – Vận dụng") → gợi ý ôn (sau nối "ôn đúng
ngày thi").

**Quản lý kho đề**: tải PDF đề + đáp án → máy tách câu, đọc công thức, gắn nhãn → **người duyệt/sửa nhãn**. Nhãn đã
duyệt vừa là dữ liệu chuẩn, vừa là "đáp án" để đo độ chính xác của máy.

Kho đề **dùng chung** cho mọi người dùng (khác tài liệu hiện nay là của riêng từng người) — thay đổi kiến trúc lớn
nhất, cần owner đồng ý.

## 3. Khung chủ đề

- Từ chương trình GDPT 2018 môn Toán (chủ yếu lớp 12, một phần 10–11), **chung cho cả 3 bộ SGK** → không cần tải SGK.
- Hai cấp: chủ đề lớn → dạng bài (vd. "Ứng dụng đạo hàm → Bài toán tối ưu thực tế"), khoảng 40–70 mục.
- Lưu dạng dữ liệu, không viết cứng → thêm môn khác chỉ cần thêm khung.

## 4. Dữ liệu

- **Kỳ thi**, **Đề** (năm, loại: chính thức / minh họa / thi thử, đơn vị ra đề, ngày thi), **Phần**,
  **Câu** (đề dẫn LaTeX, hình), **Ý** (nội dung, đáp án, 3 nhãn, chủ đề, dạng bài, điểm, nhãn máy hay đã duyệt).
- **Hồ sơ đề**: tính ra từ kho, không nhập tay.
- **Câu sinh ra** + **biên bản kiểm chứng** (kiểm gì, đạt hay không).
- **Đề thi thử**, **bài làm**.

## 5. Nhập đề

PDF → ảnh từng trang → AI đọc ảnh (gpt-4o) trả JSON đúng khuôn (câu, ý, LaTeX, đáp án) → máy gắn nhãn → người
duyệt. Đọc ảnh thay vì trích chữ vì công thức MathType trong PDF trích chữ thường vỡ.

## 6. Hồ sơ đề và dự đoán

- Mỗi phần: tần suất theo chủ đề, mức độ, dạng bài.
- Trọng số: chính thức > minh họa > thi thử; năm gần > năm xa.
- Ít đề chính thức → đề minh họa làm nền (prior), đề thi thử chỉ để điều chỉnh.
- Kết quả: ma trận dự đoán **kèm khoảng tin cậy**; ít dữ liệu thì ghi rõ.

## 7. Sinh đề thi thử và kiểm chứng (phần sâu nhất)

1. Lập khung đề từ hồ sơ: chủ đề / mức độ / dạng bài cho từng ô 12/4/6.
2. Sinh câu cho từng ô; AI xem vài câu thật cùng dạng trong kho làm mẫu (giữ phong cách).
3. Kiểm chứng: AI trả kèm phép tính SymPy, máy tính lại, chỉ nhận khi khớp.
   - Trắc nghiệm: đúng một phương án bằng kết quả; phương án nhiễu khác kết quả, nên lấy từ lỗi sai hay gặp.
   - Đúng/sai: mỗi ý là một mệnh đề, kiểm riêng.
   - Trả lời ngắn: đáp số duy nhất, quy tắc làm tròn rõ, vừa khuôn phiếu trả lời.
4. Câu không kiểm được bằng máy (hình học cần lập luận…) → loại hoặc đánh dấu "chưa kiểm"; không lặng lẽ đưa vào
   đề. Trượt kiểm → sinh lại, tối đa N lần.
5. **Bảo mật**: chạy phép tính do AI viết trên máy chủ là nguy hiểm → tiến trình riêng, giới hạn thời gian/bộ nhớ,
   không import, chỉ biểu thức SymPy.

## 8. Đánh giá (cho báo cáo)

| Mã | Đo | Cách đo |
|---|---|---|
| E1 | Đọc đề | % câu / công thức / đáp án đọc đúng trên mẫu người kiểm |
| E2 | Gắn nhãn | khớp nhãn máy và nhãn người (accuracy, kappa) |
| E3 | Dự đoán (backtest) | chỉ dùng dữ liệu trước kỳ thi 2026 → dự đoán đề 2026 → so đề thật: độ trùng chủ đề mỗi phần, độ lệch tỉ lệ mức độ; so với 3 mốc: chỉ đề minh họa, chép đề năm trước, chia đều |
| E4 | Giá trị của kiểm chứng | người chấm mẫu câu sinh ra: tỉ lệ sai **không kiểm** vs **sau kiểm** |
| E5 | Giống đề thật | phân bố đề thi thử so với đề thật + ý kiến giáo viên/học sinh (tùy chọn) |

## 9. Dữ liệu cần gom

Đề chính thức 2025, 2026, đề minh họa 2025 (kèm đáp án); 30–50 đề thi thử sở/trường mùa 2025–2026 có đáp án.
Đề thi thử của trường chỉ dùng nội bộ để phân tích, không đăng lại.

## 10. Gắn vào TuHoc và giai đoạn

- Dùng lại: KaTeX, quiz (mở rộng thêm đúng/sai chùm và trả lời ngắn), đăng nhập, R2, OpenAI.
- Thêm: bảng kho đề, route Luyện thi, trang duyệt nhãn, tiến trình kiểm chứng SymPy.
- Chi phí AI: nhập đề gọi một lần/đề; sinh đề thi thử ~22 câu/đề, mỗi câu có thể sinh lại vài lần.

| Giai đoạn | Nội dung | Đo |
|---|---|---|
| G1 | Kho đề: nhập PDF, đọc đề, gắn nhãn, trang duyệt | E1, E2 |
| G2 | Hồ sơ đề, dự đoán, backtest | E3 |
| G3 | Sinh câu, kiểm chứng SymPy, đề thi thử | E4, E5 |
| G4 | Làm bài, chấm theo thang Bộ, phân tích điểm yếu | — |
| G5 | Nối "ôn đúng ngày thi" | — |

## 11. Câu hỏi còn mở

1. Kho đề dùng chung do owner quản lý (đề xuất) hay mỗi người tự tải?
2. Ai duyệt nhãn: owner, hay thêm người biết Toán?

## Nguồn về cấu trúc đề

- https://thuvienphapluat.vn/hoi-dap-phap-luat/de-toan-thi-tot-nghiep-thpt-2026-bao-nhieu-cau-138084541.html
- https://thuvienphapluat.vn/hoi-dap-phap-luat/cach-tinh-diem-toan-thi-tot-nghiep-thpt-2026-138086416.html
- https://nhandan.vn/de-thi-toan-co-tinh-phan-hoa-ro-net-he-thong-cau-hoi-da-dang-ve-dang-thuc-va-cap-do-tu-duy-post968642.html
- https://huongnghiep.hocmai.vn/phan-tich-cau-truc-de-thi-tot-nghiep-thpt-2026-giu-vung-dinh-huong-danh-gia-nang-luc
