# Kế hoạch hoàn thiện (owner duyệt 02/12/2026: "cứ code hết trước", test thật + đo số liệu làm sau)

Lựa chọn của owner: phần Đức/Hà **làm hết cả phần nghiên cứu** (điền code khung + tích hợp app); độ tin cậy = **SymPy +
mức chắc chắn từng câu**; cá nhân hoá = **lưu lỗi + gợi ý ôn + tạo quiz**; C3 dùng chung đáp án cho mọi người; bảng
`exam_key_cache` đã lỡ tạo trên Neon (owner chọn giữ).

Nguyên tắc: không gọi AI thật, không ghi CSDL thật khi code (mọi test dùng AI giả + SQLite tạm). Mọi việc tốn tiền / ghi
Neon / lập chỉ mục lại Qdrant / deploy → hỏi owner ngay trước khi làm. Cuối cùng viết `docs/huong-dan-test-va-do.md`.

## A. Chấm bài
- [x] P1–P6, C2 (xem `giao-viec-hoang.md`).
- [x] A1 (`tests/test_exam_key_cache.py` 5) C3 test: trùng câu → không giải lại; không lưu đáp án chính thức / câu bị giữ; lỗi bộ nhớ đệm không làm hỏng chấm.
- [x] A2 (`app/services/sympy_check.py`, `SolvedKey`; lệch → giữ câu; không có kết luận → giữ nguyên) **SymPy**: lúc tự giải, AI ghi thêm (không bắt buộc) biểu thức tính đáp án + giá trị từng phương án dạng SymPy;
      máy chủ tự tính lại (an toàn: chỉ hàm toán, giới hạn độ dài/thời gian). Khớp → "đã kiểm bằng SymPy"; lệch → giữ câu
      lại "cần xem lại". Thêm `sympy` vào requirements.
- [x] A3 (`attach_confidence`; `tests/test_exam_confidence.py` 6; giao diện "AI chắc chắn / Nên xem lại" + lý do) **Mức chắc chắn từng câu**: mỗi kết luận có `confidence` (chắc chắn / nên xem lại) + lý do, từ tín hiệu sẵn có
      (bản đọc người học đã xác nhận, đáp án chính thức / 2 lượt giải khớp / SymPy khớp / bộ nhớ đệm). Hiện ở giao diện.
- [x] A4 (`exam_mistakes` bảng + `app/services/exam_mistakes.py`, `GET /exams/mistakes`, tab "Lỗi hay gặp"; test 3 + bấm thử `mistakes` 6/6) **G5 cá nhân hoá**: câu sai / đúng một phần → AI (gpt-4o-mini, 1 lượt cho cả bài) gắn chủ đề + loại lỗi
      (tính toán / khái niệm / đọc đề / thiếu bước / trình bày); lưu bảng `exam_mistakes` (bảng mới — hỏi trước khi tạo
      trên Neon); API thống kê; trang "Lỗi hay gặp" (theo chủ đề, loại lỗi, ví dụ gần đây) + nút "Tạo quiz luyện chủ đề
      này" (chọn môn của mình → dùng tính năng tạo quiz có sẵn).
- [x] A5 (`run_photos --read-model`, `--twice`, cột Chắc chắn; D2 đo thủ công, ghi trong hướng dẫn) Công cụ đo cho sau này: `run_photos` thêm `--read-model` (so mini/4o), `--twice` (chạy 2 lần với bộ nhớ đệm để
      đo C3), ghi mức chắc chắn + SymPy vào báo cáo; script đo thời gian phản hồi (D2) chạy với tài khoản thật.

## B. Phần của Đức — tìm kiếm lai cho Hỏi AI (H9)
- [x] B1 (33/33 test khung) Điền `backend/research/rag_eval` từ lời giải (BM25, RRF, hit@k, MRR, chia câu); test khung đạt.
- [x] B2 (`app/ai/hybrid.py`, `RAGPipeline.search_documents`, `qdrant_store.keyword_chunks`, cờ `RAG_HYBRID`; test 5) Tích hợp app: tìm kiếm lai = vector (Qdrant) + BM25 trên các đoạn của tài liệu được chọn, gộp bằng RRF;
      bật/tắt bằng cấu hình; test. Không đổi cách chia đoạn → không cần lập chỉ mục lại.

## C. Phần của Hà — mô hình quên (H10)
- [x] C1 Điền `backend/research/forgetting` từ lời giải (HLR, đặc trưng, chỉ số, so sánh); test khung đạt.
- [x] C2' (`app/services/forgetting.py`, `_answer_history`, cờ `REVIEW_MODEL`; không đổi CSDL) Tích hợp app: lịch ôn theo HLR (h = 2^(θ·x), ôn khi khả năng nhớ còn 0,9) dùng lịch sử trả lời; trọng số mặc
      định trong code, thay bằng `hlr_weights.json` khi Hà huấn luyện xong; câu chưa có lịch sử dùng bậc thang cũ.
- [x] C3' (`GET /quizzes/mastery`, `topic-mastery.tsx` trong tab Quiz của môn; test 5 + bấm thử `mastery` 4/4) **Mức nắm chủ đề** = trung bình khả năng nhớ các câu của chủ đề; API + hiện ở giao diện. (Nếu cần cột/bảng mới
      → hỏi trước.)

## D. Hoàn tất
- [x] D1 backend 606 đạt; frontend unit 64, tsc, eslint 0 lỗi; 19 bộ bấm thử 0 lỗi (actions, attempts chạy lại riêng vì lần đầu chạy cùng build); build đạt.
- [x] D2 Viết `docs/huong-dan-test-va-do.md`: test thật cần làm (từng bước, kỳ vọng), chỉ số cần đo, cách đo, chi phí ước.
- [ ] D3 Hỏi owner: commit (ZanHwang, không ghi Claude), quét khóa bí mật, push, tạo bảng mới trên Neon, deploy.

## E. Cải tiến trước khi đo (owner duyệt 02/12: làm đủ, kể cả rerank; một mình Hoàng làm, Claude chạy phần máy)
- [x] B1 Đọc bằng mini trước chỉ cho trang chữ in (đề, đáp án); trang viết tay đọc thẳng gpt-4o.
- [x] B2 Chạy song song "ghép bài làm" và "tự giải đáp án".
- [x] B3 Phân loại lỗi dùng lại tên chủ đề người học đã có.
- [x] B4 Dấu vân tay câu hỏi (C3) bỏ qua khoảng trắng, dấu $ và dấu chấm cuối.
- [x] B5 Cờ `EXAM_MATCH_MODEL` (ghép bài làm bằng mini) để đo A/B; mặc định tắt.
- [x] B6 (mặc định TẮT, owner chọn bật khi đo thấy tốt hơn) Rerank cho tìm kiếm (gpt-4o-mini xếp lại ~12 đoạn ứng viên), cờ `RAG_RERANK`; thêm phương án rerank vào `research/rag_eval`.
- [x] B7 BM25 bỏ từ quá phổ biến (app + phương án trong research).
- [x] B8 (lệch → giữ câu, owner chọn) Câu tự luận: SymPy tính lại đáp số trong lời giải AI → bằng chứng cho mức chắc chắn; lệch → giữ câu.
- [x] E9 (`grading_eval/tutor_eval.py`, `grading_eval/personalization_eval.py`, pytest-cov: 632 test, phủ 88%) Script đo: Gia sư AI (D1), cá nhân hoá (D3), độ phủ test (4.2).
- [x] E10 Sửa sườn báo cáo (một người viết, bỏ "hiệu chỉnh" → bảng theo mức chắc chắn), sửa số mục + bổ sung phép đo trong hướng dẫn, bỏ phân công Đức/Hà.
