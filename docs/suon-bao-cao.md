# Sườn báo cáo đồ án — XÂY DỰNG HỆ THỐNG AI HỖ TRỢ TỰ HỌC

Chốt lại ngày 04/12/2026 (thay sườn 02/12). Hoàng làm toàn bộ và **tự viết lời văn**; Claude hỗ trợ dàn ý, số liệu,
sơ đồ, góp ý. Dự kiến 80–90 trang (chưa tính phụ lục). Khuôn theo file mẫu đồ án của khoa
(`ATTT-Mẫu đồ án TN - D21AT.pdf` ở gốc repo).

Mỗi mục dưới đây ghi: **viết gì** · **hình/bảng cần có** · **lấy code/số liệu ở đâu**. Đường dẫn tính từ gốc repo;
`ket-qua-do\` là `D:\WORKSPACE\do an\ket-qua-do\` (ngoài repo). Mã M1–M18 là các phép đo trong
`docs/huong-dan-test-va-do.md` mục 3.

---

## 0. Quy cách chung (theo file mẫu của khoa)

- Thứ tự: Bìa → Phân công nhiệm vụ + tự đánh giá → Lời cam đoan → Lời cảm ơn → Tóm tắt → Mục lục → Danh mục hình →
  Danh mục bảng → Danh mục từ viết tắt → MỞ ĐẦU → 4 chương → KẾT LUẬN → Tài liệu tham khảo → Phụ lục → Kết quả kiểm
  tra đạo văn.
- Phần đầu đánh số trang La Mã (ii, iii…), từ MỞ ĐẦU đánh số 1, 2, 3…
- Đề mục tối đa 3 cấp (1.1.1); chỉ xuống cấp 4 (2.3.2.1) khi thật cần.
- Mỗi chương mở bằng 2–3 câu giới thiệu chương và kết bằng mục **Tiểu kết** (½ trang: chương đã làm gì, dẫn sang
  chương sau).
- Hình: "Hình 3.2. Sơ đồ tuần tự luồng hỏi đáp RAG" — chú thích **dưới** hình. Bảng: "Bảng 4.1. …" — chú thích
  **trên** bảng. Đánh số theo chương. Mọi hình/bảng phải được nhắc tới trong lời văn ("như Hình 3.2 cho thấy…").
- Trích dẫn đánh số [1], [2]… theo thứ tự xuất hiện; danh mục tài liệu tham khảo ghi đủ tác giả, tên, năm, nơi
  đăng/đường dẫn, ngày truy cập. Mục tiêu: 8–15 bài báo/tài liệu khoa học + trang chính thức của công nghệ.
- Từ viết tắt (LLM, RAG, OCR, FSRS, RRF, MRR, SUS, ERD, API, JWT…) ghi đầy đủ ở lần đầu xuất hiện và đưa vào danh mục.
- Trang "Phân công nhiệm vụ nhóm": đồ án làm một mình → **hỏi giảng viên hướng dẫn** có cần giữ trang này không.

## 0b. Lưu ý khi nộp qua EthicalAI Shield

- Hệ thống quét **tỉ lệ văn bản do AI sinh** và xếp mức rủi ro → lời văn phải là của mình. AI chỉ dùng cho dàn ý,
  số liệu, sơ đồ, góp ý — và khai báo đúng như vậy.
- Phiếu tự kiểm TC1–TC8 yêu cầu **dẫn chiếu tới trang/mục trong đồ án** → Phụ lục F "Khai báo sử dụng AI" là nơi để
  dẫn chiếu TC1 (AI dùng ở khâu nào), TC2 (đã kiểm chứng đầu ra thế nào), TC5 (công cụ, mục đích, giới hạn).
  TC3 (dữ liệu, bí mật) dẫn sang mục 3.7; TC6 (nguồn, không có dữ liệu giả) dẫn sang 4.5.1 và Tài liệu tham khảo.
- **Chỉ ghi số đã đo thật**, có file kết quả trong `ket-qua-do\` hoặc `backend/research/.../results`. Phép đo chưa
  làm thì ghi vào hạn chế, không ước đoán.
- Mục "Cần sửa" khi tick phiếu bắt buộc ghi hành động khắc phục → rà phiếu trước khi nộp bản cuối.

## 0c. Thứ tự viết đề xuất

1. **Chương 3** (đã có đủ code để mô tả, không phụ thuộc số đo).
2. **Chương 2** (lý thuyết + lý do chọn công nghệ, viết song song khi vẽ sơ đồ Ch3).
3. **Chương 1** và **MỞ ĐẦU**.
4. **Chương 4** phần 4.1–4.4 (cài đặt, triển khai, kiểm thử), rồi 4.5–4.7 khi có số đo.
5. KẾT LUẬN, Tóm tắt, phần đầu, Phụ lục.

---

## Phần đầu

| Mục | Viết gì |
|---|---|
| Bìa | Theo mẫu khoa: tên đề tài, sinh viên, khóa, hệ, giảng viên hướng dẫn, "HÀ NỘI 12-2026" |
| Lời cam đoan | Theo mẫu, đổi "nhóm" thành "em" |
| Lời cảm ơn | Tự viết, ngắn (½–1 trang) |
| Tóm tắt | Tiếng Việt + tiếng Anh, mỗi bản ~200–300 từ: bài toán, cách làm, 3 kỹ thuật AI, kết quả đo chính (số), kết luận. **Viết cuối cùng.** |
| Mục lục, danh mục hình/bảng | Tạo tự động trong Word (Heading + Caption) |
| Danh mục từ viết tắt | Bảng 3 cột: từ viết tắt · tiếng Anh · tiếng Việt |

## MỞ ĐẦU (3–4 trang)

| Mục | Viết gì |
|---|---|
| Lý do chọn đề tài | Người tự học (HS lớp 10–12, sinh viên) thiếu người chữa bài, không có barem; công cụ AI chung chung trả lời sai/bịa, không bám tài liệu của người học. Dẫn số liệu khảo sát (1.2). |
| Mục tiêu | Liệt kê 3–5 mục tiêu đo được: hệ thống chạy thật trên web; hỏi đáp bám tài liệu; quiz + lịch ôn FSRS; chấm bài đáng tin cậy; đánh giá bằng số đo. |
| Đối tượng và phạm vi | Đối tượng: người tự học; tài liệu PDF (cả scan); trắc nghiệm, tự luận, ảnh chụp bài làm. Phạm vi: không có giáo viên/lớp học; tiếng Việt; hạ tầng gói miễn phí. |
| Phương pháp | Nghiên cứu tài liệu · xây dựng hệ thống · thực nghiệm có đo lường (so sánh phương án, trước/sau cải tiến) · khảo sát người dùng. |
| Đóng góp chính | Hệ thống hoàn chỉnh đang chạy + 3 kỹ thuật AI có đo: tìm kiếm lai, lịch ôn FSRS-6, chấm bài đáng tin cậy (phần sâu nhất). |
| Bố cục | Mỗi chương 1–2 câu (như mẫu khoa). |

---

## CHƯƠNG 1. TỔNG QUAN BÀI TOÁN (8–10 trang)

| Mục | Viết gì | Hình/bảng | Nguồn |
|---|---|---|---|
| 1.1 Bối cảnh tự học | Xu hướng tự học, học online; vai trò của **phản hồi** khi chữa bài (người học cần biết đúng/sai/thiếu ý gì, không chỉ điểm). Dẫn 1–2 nghiên cứu về feedback. | — | Tài liệu tham khảo |
| 1.2 Nhu cầu người dùng | Kết quả khảo sát nhu cầu (số người, câu hỏi, tỉ lệ). **Nếu chưa khảo sát**: dẫn số liệu công bố + mô tả các tình huống điển hình, và ghi rõ là chưa khảo sát. | Biểu đồ kết quả khảo sát | Google Form (nếu có) |
| 1.3 Các giải pháp hiện có | ChatGPT, Khanmigo, Photomath, Gradescope, Azota (+ Anki cho ôn tập): làm được gì, thiếu gì với người tự học. | **Bảng 1.1** so sánh theo tiêu chí: bám tài liệu riêng · chấm bài tự luận/ảnh · nói rõ khi không chắc · lịch ôn · tiếng Việt · chi phí | Trang chính thức của từng sản phẩm |
| 1.4 Khoảng trống và phát biểu bài toán | Từ Bảng 1.1 rút ra khoảng trống. Phát biểu: **đầu vào** (tài liệu PDF, câu hỏi, ảnh bài làm), **đầu ra** (câu trả lời có trích trang, quiz, lịch ôn, kết luận đúng/sai có bằng chứng), **ràng buộc** (không barem, chi phí thấp, hạ tầng miễn phí, AI có thể sai). | Hình 1.1 sơ đồ khối đầu vào → hệ thống → đầu ra | — |
| 1.5 Hướng tiếp cận | Giới thiệu TuHoc: các nhóm chức năng (tài liệu & Đọc, Hỏi AI, Lộ trình & Học, Quiz & ôn, Chấm bài, Hôm nay & Sổ điểm) và 3 kỹ thuật AI; nêu chương nào trình bày phần nào. | Bảng 1.2 chức năng ↔ kỹ thuật AI ↔ chương | `PROJECT-OVERVIEW.md` mục 1, 4 |
| 1.6 Tiểu kết | | | |

## CHƯƠNG 2. CƠ SỞ LÝ THUYẾT VÀ CÔNG NGHỆ LỰA CHỌN (15–18 trang)

Viết lý thuyết **chung**, có trích dẫn; cách áp dụng cụ thể vào TuHoc để sang Chương 3.

| Mục | Viết gì | Hình/bảng | Nguồn tham khảo gợi ý |
|---|---|---|---|
| 2.1 Mô hình ngôn ngữ lớn | Transformer (ngắn), prompt, đầu ra có cấu trúc (JSON schema), ảo giác và cách hạn chế. | Hình minh họa prompt → JSON | Vaswani 2017; tài liệu OpenAI |
| 2.2 RAG | 2.2.1 Embedding, độ tương đồng cosine, CSDL vector · 2.2.2 BM25 · 2.2.3 Tìm kiếm lai, gộp bằng RRF (công thức) · 2.2.4 Xếp hạng lại · 2.2.5 Chia đoạn tài liệu | Hình kiến trúc RAG chung; công thức BM25, RRF | Lewis 2020 (RAG); Robertson (BM25); Cormack 2009 (RRF) |
| 2.3 Thị giác máy, OCR và chấm bài bằng LLM | Mô hình đa phương thức đọc ảnh; khó khăn với chữ viết tay, chữ số; LLM làm người chấm (LLM-as-a-judge); con người trong vòng lặp; độ tin cậy/hiệu chuẩn của kết luận AI. | — | Bài về LLM-as-a-judge, calibration |
| 2.4 Ôn tập giãn cách và FSRS | Đường cong quên Ebbinghaus; ôn giãn cách; mô hình DSR (độ khó, độ ổn định, khả năng nhớ) và công thức FSRS-6; nhắc HLR/knowledge tracing để so sánh. | Hình đường cong quên; công thức R(t, S) | Ebbinghaus; Settles & Meeder 2016 (HLR, dữ liệu Duolingo); Ye và cs. (FSRS) |
| 2.5 Chỉ số đánh giá | 2.5.1 hit@k, MRR (công thức + ví dụ tính tay) · 2.5.2 Chấm bài & đọc ảnh: độ khớp với người chấm, tỉ lệ câu bị giữ lại, độ khớp theo mức chắc chắn, sai số chữ số, tỉ lệ chữ bị sót · 2.5.3 Lịch ôn: MAE, AUC, log-loss · 2.5.4 Thang SUS (cách tính 0–100) | Bảng tóm tắt chỉ số ↔ dùng ở mục nào của Ch4 | Brooke 1996 (SUS); `docs/thiet-ke-cham-bai.md` mục 2.4 |
| 2.6 Công nghệ lựa chọn và lý do | Mỗi lớp: 2–3 phương án, tiêu chí (chi phí/gói miễn phí, độ trễ tới VN, độ phù hợp, quen dùng), phương án chọn. 2.6.1 Backend: FastAPI (vs Django, Express) · 2.6.2 CSDL: PostgreSQL trên Neon · 2.6.3 CSDL vector: Qdrant (vs pgvector, Pinecone) · 2.6.4 Mô hình AI: OpenAI gpt-4o-mini / gpt-4o / text-embedding-3-small (vs Gemini, mô hình mở) — giá mỗi triệu token · 2.6.5 Frontend: React 19 + vinext trên Cloudflare Workers, Tailwind · 2.6.6 Lưu file R2, chạy backend Render, gửi mail Brevo | **Bảng 2.x** so sánh cho mỗi lớp; Bảng tổng hợp stack | `PROJECT-OVERVIEW.md` mục 2b, 3, 4; `backend/requirements.txt`; `frontend/package.json` |
| 2.7 Tiểu kết | | | |

## CHƯƠNG 3. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG (20–24 trang)

| Mục | Viết gì | Hình/bảng | Nguồn trong repo |
|---|---|---|---|
| 3.1 Tác nhân và use case | Tác nhân: người học (khách, đã đăng nhập), dịch vụ AI. Use case tổng quát, rồi từng nhóm: tài khoản · môn học & tài liệu · Đọc · Hỏi AI · Lộ trình & Học · Quiz & ôn · Chấm bài · Hôm nay & Sổ điểm. Đặc tả 3–5 use case chính (bảng: tác nhân, tiền điều kiện, luồng chính, luồng phụ). | Hình 3.1 use case tổng quát; hình use case từng nhóm; bảng đặc tả | `backend/app/routers/`, `frontend/features/` |
| 3.2 Yêu cầu phi chức năng | Bảo mật, thời gian phản hồi (trả lời hiện dần), chi phí AI mỗi lượt, chạy trên gói miễn phí, chịu lỗi (server khởi động lại giữa chừng), giao diện tiếng Việt. | Bảng yêu cầu ↔ cách đáp ứng | `PROJECT-OVERVIEW.md` mục 6, 8 |
| 3.3 Kiến trúc tổng thể | Client (trình duyệt) → Cloudflare Workers (frontend) → FastAPI trên Render → Neon / Qdrant / R2 / OpenAI / Brevo. Phân lớp backend: routers → services → ai → models. | Hình 3.x sơ đồ triển khai; hình phân lớp backend | `PROJECT-OVERVIEW.md` mục 2b, 3; `render.yaml` |
| 3.4 Thiết kế CSDL | ERD + mô tả các bảng chính (user, subject, document, conversation/message, quiz/quiz_result, review, topic_lesson, essay/exam, exam_key_cache, exam_mistake, password_reset). Nêu phần nào nằm trong Qdrant/R2 thay vì Postgres. | ERD; bảng mô tả từng bảng | `backend/app/models/` |
| 3.5 Các luồng xử lý chính | Mỗi luồng: 1 sơ đồ tuần tự + 1 đoạn giải thích. 3.5.1 Xử lý tài liệu (tải lên → trích chữ/OCR → mô tả hình → chia đoạn → embedding → Qdrant; xử lý lại chỉ phần thiếu) · 3.5.2 Hỏi đáp RAG (Hỏi AI, Đọc), trả lời hiện dần SSE · 3.5.3 Lộ trình & bài Học · 3.5.4 Sinh quiz và AI kiểm duyệt · 3.5.5 Ôn câu đến hạn · 3.5.6 Chấm bài thi qua ảnh (nộp → chấm nền → đọc ảnh → người học xem bản đọc → chấm → kết quả) | 6 sơ đồ tuần tự | `app/ai/document_processor.py`, `app/ai/orchestrator.py`, `app/services/path_service.py`, `quiz_service.py`, `exam_service.py` |
| 3.6 Thiết kế các mô-đun AI | **3.6.1 Tìm kiếm lai**: BM25 + vector, gộp RRF, bỏ từ phổ biến, xếp hạng lại bằng LLM (bật/tắt theo số đo), thông số chọn ra sao. **3.6.2 Lịch ôn FSRS-6 và mức nắm chủ đề**: tham số mặc định, tính từ lịch sử làm bài và thời điểm làm, không cần đổi CSDL; ví dụ: sai → ôn sau ~5 giờ, đúng lần đầu → ~2 ngày 7 giờ. **3.6.3 Chấm bài đáng tin cậy** (mục dài nhất, 6–8 trang): thách thức (lỗi đo được ở giai đoạn 1) · quy trình · người học xem/sửa bản đọc (đọc ảnh 1 lần, "Nhờ AI sửa") · cơ chế tin cậy (điểm > 0 phải trích nguyên văn bài làm, giữ lại câu nghi đọc sai thay vì chấm sai, kiểm phép tính, SymPy, mức chắc chắn từ tín hiệu kiểm chứng) · đề nhiều phần · kết luận đúng/sai thay cho điểm · hai kiểu nộp bài · chấm nền, tự chạy lại tối đa 3 lần · tối ưu chi phí (đọc bằng mini trước, lưu đáp án dùng chung) · lỗi hay gặp → gợi ý ôn, tạo quiz. | Sơ đồ thuật toán tìm kiếm lai; công thức/biểu đồ FSRS; sơ đồ quy trình chấm + các điểm kiểm chứng | `app/ai/hybrid.py`, `rerank.py`, `rag.py`; `app/services/forgetting.py`; `exam_grading.py`, `essay_arithmetic.py`, `sympy_check.py`, `written_exam.py`, `exam_mistakes.py`; `docs/thiet-ke-cham-bai.md` |
| 3.7 Thiết kế bảo mật | Mật khẩu băm, JWT, đổi mật khẩu thì phiên cũ hết, giới hạn đăng nhập sai, link quên mật khẩu 1 lần/30 phút chỉ lưu SHA-256; dữ liệu người học chỉ người đó xem; khóa API chỉ ở server (dẫn chiếu TC3). | Bảng mối đe dọa ↔ biện pháp | `app/utils/security.py`, `rate_limit.py`; `app/services/auth_service.py`, `password_reset_service.py` |
| 3.8 Thiết kế giao diện | Ý tưởng "quyển vở" (giấy ô ly, môn là quyển vở màu, điểm khoanh bút đỏ), sơ đồ màn hình (thanh bên 3 mục, tab theo URL hash), nguyên tắc (chỉ nói tính năng có thật, nút "Tải thêm"). | Sơ đồ điều hướng màn hình; 1–2 wireframe | `PROJECT-OVERVIEW.md` mục 4, 5; `frontend/config/navigation.ts` |
| 3.9 Tiểu kết | | | |

## CHƯƠNG 4. CÀI ĐẶT, KIỂM THỬ VÀ ĐÁNH GIÁ (25–28 trang)

| Mục | Viết gì | Hình/bảng | Nguồn / phép đo |
|---|---|---|---|
| 4.1 Môi trường và mã nguồn | Công cụ, phiên bản, cấu trúc thư mục backend/frontend, cách chạy (chi tiết để Phụ lục A). | Bảng môi trường; cây thư mục rút gọn | `howtorun.md`; `PROJECT-OVERVIEW.md` mục 3, 4 |
| 4.2 Kết quả cài đặt các chức năng | Mỗi nhóm chức năng: ảnh chụp màn hình + 3–5 câu mô tả. Đăng ký/đăng nhập · Hôm nay · Môn học & tài liệu · Đọc · Hỏi AI · Lộ trình & Học · Quiz & ôn câu đến hạn · Chấm bài · Sổ điểm. | 10–15 ảnh chụp | Web thật |
| 4.3 Triển khai | Các bước đưa lên Cloudflare, Render, Neon, R2, Qdrant Cloud; biến môi trường; kiểm `/health/deep`. | Sơ đồ quy trình triển khai; bảng dịch vụ & gói dùng | `howtorun.md` mục 5; `render.yaml` |
| 4.4 Kiểm thử phần mềm | Chiến lược (unit, tích hợp với SQLite, chặn gọi AI thật), số test, độ phủ code, test frontend, bộ bấm thử giao diện; vài ca kiểm thử tiêu biểu. | Bảng số test + độ phủ; bảng ca kiểm thử mẫu | **M16** (đo lại trên bản cuối) |
| 4.5 Đánh giá các kỹ thuật AI | **4.5.1** Phương pháp & bộ dữ liệu (nguồn, kích thước, ai gán nhãn, giới hạn) · **4.5.2** Tìm kiếm RAG: so sánh vector / BM25 / lai / bỏ từ phổ biến / xếp hạng lại; cách chia đoạn (**M10**, M18b) · **4.5.3** Chất lượng trả lời Gia sư AI (**M14**, M18c) · **4.5.4** Sinh quiz: bộ kiểm duyệt bắt/loại nhầm, phân bố đáp án trước/sau xáo (**M13**, đã đo) · **4.5.5** Lịch ôn FSRS trên dữ liệu Duolingo (**M11**, đã đo) và cá nhân hoá lỗi hay gặp (**M15**) · **4.5.6** Chấm bài: mốc, trước/sau từng cải tiến, so sánh cấu hình, độ khớp theo mức chắc chắn, câu bị giữ lại, hiệu quả bước xem bản đọc (**M1–M4, M7, M8**, M18d-e; chờ G2.1) · **4.5.7** OCR tài liệu (**M12**, đã đo) | Mỗi mục: 1 bảng số + 1 biểu đồ + nhận xét (vì sao, có ý nghĩa gì) | `backend/research/rag_eval/`, `research/forgetting/results/fsrs/ket-qua.md`, `ket-qua-do\20261202-1125-ocr\`, `ket-qua-do\20261202-1129-quiz-verifier\`, `backend/grading_eval/` |
| 4.6 Hiệu năng và chi phí | Thời gian phản hồi trên web; chi phí AI theo từng bước; hiệu quả bộ nhớ đệm đáp án; ước tính chi phí/người dùng/tháng. | Bảng thời gian; bảng/biểu đồ chi phí theo bước | **M5, M6, M9**, M3, M14, M18a |
| 4.7 Khảo sát người dùng | Số người, cách chọn, kịch bản dùng thử, điểm SUS + ý kiến. Không kịp → ghi vào hạn chế. | Bảng điểm SUS | **M17** |
| 4.8 Thảo luận và hạn chế | 4.8.1 RAG, Gia sư AI, chi phí · 4.8.2 Chấm bài và đọc ảnh · 4.8.3 Lịch ôn FSRS (tham số mặc định, chưa tối ưu trên dữ liệu của app), sinh quiz, khảo sát. Nói thẳng phép đo nào chưa làm. | — | `PROJECT-OVERVIEW.md` mục 6 |
| 4.9 Tiểu kết | | | |

## KẾT LUẬN (2–3 trang)
Kết quả đạt được (đối chiếu từng mục tiêu ở MỞ ĐẦU, kèm số) · Hạn chế (tóm từ 4.8) · Hướng phát triển (giới hạn lượt
AI mỗi người, luyện thi – dự đoán đề `docs/thiet-ke-luyen-thi.md`, tối ưu tham số FSRS trên dữ liệu app, các giai
đoạn tiếp theo của chấm bài trong `docs/thiet-ke-cham-bai.md`).

## Phần cuối
- **Tài liệu tham khảo** (8–15 bài báo/tài liệu khoa học + trang web chính thức).
- **Phụ lục**: (A) hướng dẫn cài đặt · (B) các prompt chính · (C) phiếu khảo sát · (D) bộ dữ liệu đánh giá ·
  (E) danh sách API · (F) **Khai báo sử dụng AI**: bảng khâu · công cụ · mục đích · phần AI làm · cách đã kiểm chứng
  (dẫn chiếu khi tick TC1–TC8).
- **Kết quả kiểm tra đạo văn**.
