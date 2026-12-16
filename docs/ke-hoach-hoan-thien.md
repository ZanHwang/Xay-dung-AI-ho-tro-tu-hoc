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
- [x] D3 (02/12 16:36 commit `e8afd92` push; Render 16:38 healthy, bảng `exam_mistakes` đã có; frontend `5f35125d`, 7 bộ bấm thử bản đóng gói 0 lỗi) Hỏi owner: commit (ZanHwang, không ghi Claude), quét khóa bí mật, push, tạo bảng mới trên Neon, deploy.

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

## F. Đo số liệu (đang làm, 02/12 17:00) — theo `docs/huong-dan-test-va-do.md`
- [x] M11 mô hình quên: dữ liệu Duolingo đã tải (`backend/research/forgetting/data/`, ngoài git); kết quả
      `backend/research/forgetting/results/fsrs/` (G 5.2: app dùng FSRS-6, báo cáo chỉ nói FSRS). Nhóm có phiên trước:
      FSRS MAE 0,106 / log-loss 0,613 so bậc thang cũ 0,126 / 0,704; AUC ~0,547 như nhau. Kết quả HLR cũ giữ trong repo.
- [ ] Owner duyệt `ban-dung.json` + `ban-chep.txt` Claude soạn cho bo-1 (1.11 sai), bo-2 (6, 7 đúng), bo-5 (1 đúng)
      ở `D:\WORKSPACE\do an\mau-cham-bai\`.
- [ ] M10 (04/12, không chờ nhóm): 7 PDF Wikipedia (`mau-ocr`) → `rag_eval/data/docs/`; make_questions (tối đa 3
      đoạn/trang, owner chọn) 103 câu, 0,0105 USD [x]; Claude lọc trước giữ 72 [x]; owner duyệt giữ 70, viết lại 7,
      owner nhờ Claude viết thêm 17 (ghi nguồn ở ghi_chu) [x]; run_eval `--rerank-dim 1536` 0,1935 USD [x]
      (`research/rag_eval/results/ket-qua.md`). Cấu hình app (ký tự 500/100, lai bỏ từ phổ biến, 768): hit@1 0,743,
      hit@8 0,943, MRR 0,802; vector riêng 0,643 / 0,886 / 0,722. Không cách chia đoạn nào tốt hơn rõ → giữ, không lập
      chỉ mục lại. Rerank (đo ở 1536): hit@1 0,714 → 0,871 (McNemar p = 0,007), hit@8 không đổi → [ ] owner quyết RAG_RERANK.
- [x] M14 lần 1 (06/12, cấu hình web hiện tại: lai bỏ từ phổ biến, 768, chưa rerank; tài khoản thử, môn "Đo M14"
      `83914ce1-…`, 7 PDF Wikipedia; 70 câu M10): đúng 58/70, một phần 9, sai 3; trích đúng trang 64/70; 3,5 s trung
      bình (trung vị 3,3, chậm nhất 5,7); 0 lỗi máy chủ (lần chạy đầu bị ngắt ở câu 3 → `tutor_eval` thử lại 1 lần).
      `ket-qua-do\20261206-0854-gia-su-ai`. [ ] owner kiểm tay 10 câu (`kiem-tay-m14.html` cùng thư mục).
- [x] M18c rerank (06/12, owner bật `RAG_RERANK=true` trên Render; M14 lần 2 `ket-qua-do\20261206-0920-gia-su-ai`):
      đúng 61/70 (tắt: 58), một phần 5, sai 4; trích đúng trang 66/70 (tắt: 64); 4,9 s trung bình (tắt: 3,5), trung vị
      4,6, chậm nhất 9,3. So từng câu: đúng hơn 5, kém hơn 2 (McNemar p = 0,45); trang hơn 2, kém 0 (p = 0,5);
      62/70 kết luận giống nhau. Không khác biệt có ý nghĩa, chậm hơn 1,4 s. [ ] owner quyết giữ/tắt.
- [x] M9 tạo quiz (06/12, 5 lần, 5 câu): trung bình 17,6 s (11,6–26,6), `ket-qua-do\20261206-0855-thoi-gian-tao-quiz`.
      Phát hiện: lần 4 ra 4 câu, lần 5 ra 1 câu (yêu cầu 5) → PROJECT-OVERVIEW mục 6; owner chọn chưa sửa (ít gặp,
      ghi vào hạn chế).
- [-] M17 SUS: owner chọn KHÔNG làm (06/12). Tài liệu đã soạn giữ ở `ket-qua-do\khao-sat-sus.md` nếu đổi ý;
      mục 4.10 của sườn báo cáo cần bỏ hoặc đổi.
- M14 kiểm tay (06/12): owner đồng ý 8/10; 2 câu không đồng ý (87, 89) do trang kiểm của Claude hiện công thức dạng mã
  thô (web vẽ bằng KaTeX) → xét lại 2 câu trên `kiem-tay-m14-lan2.html` (có vẽ công thức): đồng ý cả 2 → **10/10**.
- Owner đã tắt `RAG_RERANK` trên Render (06/12). Bỏ đo hình trong câu trả lời (`RAG_FIGURE_IN_ANSWER`, M18c phần 2).
- [ ] Owner/nhóm test thật T1–T10 trên web (đã deploy e8afd92 / frontend 5f35125d), báo lỗi. Gồm cả việc còn từ 29/11:
      thử bằng tài khoản thật tải file, Hỏi AI, Đọc.
- [x] Chấm bài (06/12, 1,19 USD): owner duyệt bản đúng bo-1/2/4/5 + chọn đáp án bo-6 (35 câu, bài của owner);
      mốc 6 bộ (M1, M2, M6, M8, thời gian), M5 (--twice bo-3-sạch, bo-6), M3 + M18d (bo-6), M4 giả lập, M15.
      Số liệu: `docs/so-lieu-bao-cao.md` 4.5.6, 4.5.5b, 4.6. Không đo: M7 (AI tự làm → mọi câu "low"), M18e (không bộ nào
      phù hợp), G1 viết tay, M17 (bỏ).

## S. Chấm bài đợt 2 (owner duyệt 06/12/2026; giao diện duyệt theo `D:\WORKSPACE\do an\mau-giao-dien-cham-bai.html`)
- [x] S1 Máy chủ: trang chỉ có dấu khoanh = đọc được (`usable`); AI ghi đúng số câu in; EXAM_OCR_VERSION 2; xác nhận nhận
      `choices` (`checked_choices`), chữ được trống nếu có dấu khoanh; `tests/test_exam_circled.py` 6
- [x] S2 Tab Bài làm: bảng đáp án khoanh `CircledTable` + "Phần viết tay (nếu có)"; ảnh chỉ có dấu khoanh không bị ⚠
- [x] S3 `personal-exams.tsx` viết lại: Nộp bài mới (2 ô, ô tải theo cách chọn, "+ Thêm đáp án chính thức"), Bài đã nộp
      (dòng có trạng thái + nút; điểm chỉ khi đã chấm), kết quả màn riêng "← Bài đã nộp"; màn kiểm tra tự mở khi AI đọc xong
- [x] S4 KaTeX gộp về 0.16.47 (bản rehype-katex dùng) + mhchem; `features/tutor/services/math-text.ts` (+ test 6);
      `MathText` cho bản đọc (Sửa/Xem); quiz vẽ công thức; MATH_RULE + lời dặn đọc bài thi (lời dặn tạo quiz giữ nguyên:
      LaTeX trong JSON dễ hỏng "\f"); 33 mẫu (formula-probe) đều vẽ đúng
- [~] S5 (06/12) pytest 603 + 1 bỏ qua, unit 77, tsc, eslint 0 lỗi, build; bản đóng gói 19 bộ bấm thử 0 lỗi (confirm 35,
      onpaper 29, grading 17 viết lại theo trang mới; 7 tệp bộ thử bị Windows dọn khỏi Temp → dựng lại từ lịch sử phiên,
      home/layer chỉnh cho khớp dữ liệu mẫu; bộ thử chép ra `D:\WORKSPACE\do an\bo-bam-thu\`). Commit `96eee95`, push;
      Render 13:10 (`PageConfirm.choices` có trong openapi, `/health/deep` ok); frontend `ffe155c6` (/, /login, /workspace
      200; "Nộp bài mới" có trong code trên web). [ ] Owner thử thật 2 ảnh "Làm trên đề".

## R. Màn kiểm tra bản đọc kiểu màn Đọc (owner duyệt 06/12/2026; chỉ frontend, máy chủ vẫn đọc 2 lượt)
Owner: phải kiểm quá nhiều — ảnh "Làm trên đề" hiện 2 lần. Chọn: toàn màn hình từng ảnh; mỗi ảnh 1 lần, tab Đề / Bài làm.
- [x] R1 `groupByImage` trong `features/essay/components/reading-check.tsx` + test (Làm trên đề 2 lượt → 1 ảnh, bài làm trước)
- [x] R2 Màn toàn màn hình `ReadingCheck` (ảnh phóng to/kéo, trang PDF bằng PdfViewer, tab Bài làm / Đề, ảnh trước/sau,
      dải số ảnh đã xem / cần xem, điện thoại: ảnh trên chữ dưới, nút "Chấm")
- [x] R3 `ConfirmReadings` thành thẻ "N ảnh cần xem" + "Mở để kiểm tra"; tự mở khi review/edit, unsure chờ bấm; đóng giữ chỗ sửa
- [x] R4 (06/12) unit 70 (render test viết lại 6), tsc, eslint 0 lỗi, build; bản đóng gói: confirm 37/37 (viết lại),
      onpaper 16/16 (thêm phần 2 ảnh Làm trên đề), grading + actions bỏ bước "Gõ trực tiếp" (trang đã bỏ ở `f6568a5`),
      cả 19 bộ 0 lỗi (15 bộ khác chạy trên bản build trước khi đổi nhãn nút trên điện thoại)
- [x] R5 (06/12 11:14) commit `0426d87`, push; frontend `413b7e3f` (/, /login, /workspace 200; "Mở để kiểm tra" có trong
      code trên web). [ ] Owner thử thật một bài "Làm ngay trên đề".

## H. Ổn định trước khi đo (owner duyệt 04/12/2026; chấm bài tạm hoãn; S1 giới hạn lượt AI: không làm, ghi ở PROJECT-OVERVIEW mục 6)
- [x] H1 S5 Xáo đáp án quiz: quy tắc "giữ thứ tự" bắt nhầm biến a, b, c, A, D trong công thức (M13: 17/48 câu không
      xáo, chọn A vẫn đúng 41,1%) → chỉ giữ khi phương án thật sự nhắc phương án khác; test; chạy lại M13 (0 USD)
      Xong: `test_quiz_shuffle.py` 6 đạt; M13 sửa xong 1/48 câu giữ thứ tự, chọn A đúng 24,5% (10.000 lần xáo) —
      `ket-qua-do\20261202-1129-quiz-verifier\phan-bo-sau-xao.txt` (quy tắc cũ), `phan-bo-sau-xao-da-sua.txt`
- [x] H3 S2 Trang báo lỗi tiếng Việt (`app/error.tsx` cho mọi trang, `app/global-error.tsx`, chung
      `components/error-screen.tsx`) + bộ bấm thử `errpage` 8/8 (gây lỗi thật ở Hôm nay; tải lại → app mở lại; 390 px)
- [x] H4 S3 Mật khẩu 8–100 ký tự ở đăng ký và đổi mật khẩu (`PASSWORD_MIN/MAX` trong `schemas/user.py`) +
      `maxLength` 100 ở giao diện; test mới trong `test_password_reset.py`
- [x] H5 (04/12) pytest 666 + 1 bỏ qua, unit 68, tsc, eslint 0 lỗi, build, bản đóng gói: errpage + 18 bộ cũ 0 lỗi
- [x] H6 (04/12 21:16) commit `44d4a6b`, push; Render 21:15 (`/openapi.json` mật khẩu min 8, `/health/deep` ok);
      frontend `08314120` (/, /login, /workspace 200; ô mật khẩu maxLength 100)

## G. Rà soát tối ưu từng chức năng trước khi đo (owner yêu cầu 02/12 tối: duyệt plan từng phần, xong cả 9 phần rồi code một lần)
### Phần 1 — Xử lý tài liệu (owner duyệt cả 6)
- [x] 1.1 + 1.6 Chia đoạn theo câu/đoạn văn + đầu đoạn ghi tên tài liệu và trang; cờ, mặc định cách cũ; đo M10 rồi chọn (đổi → xử lý lại tài liệu cũ, hỏi trước)
- [x] 1.2 Cờ model + độ nét cho mô tả hình (`CAPTION_MODEL`, `CAPTION_DETAIL`, `doc_cost --caption-model/--caption-detail`); đo thật bằng doc_cost — ĐÃ ĐO 05/12 (M18a, 0,0885 USD): 7 PDF Wikipedia, 47 hình, mặc định (gpt-4o-mini, độ nét
      mặc định) 0,0644 USD = 0,00137 USD/hình, 166,8 giây gọi AI cộng dồn; `--caption-detail low` 0,0241 USD (−63%),
      153,6 giây. Chưa đo chất lượng mô tả (bản đo không lưu chữ mô tả) → giữ mặc định (`ket-qua-do\20261205-0122-tai-lieu`, `-0123-`)
- [x] 1.3 Bộ nhớ đệm OCR + mô tả hình dùng chung mọi người (khóa = băm nội dung trang/hình, lưu R2)
- [x] 1.4 Bỏ dòng lặp trên quá nửa số trang (đầu/cuối trang; chỉ trang đủ dài; số chỉ gộp khi là số trang — "Câu 5:" giữ). Kèm: sửa lỗi chập chờn "Invalid storage key" (LocalStorage dùng abspath thay resolve)
- [x] 1.5 OCR trang scan và mô tả hình chạy song song (chung giới hạn đồng thời)
### Phần 2 — Hỏi AI (owner duyệt cả 3)
- [x] 2.1 Câu hỏi nối tiếp: gộp 2 lượt tìm bằng RRF (hiện gộp bằng điểm vector, mất tìm kiếm lai) + 1 lần embedding cho cả 2 câu
- [x] 2.2 Ghép đoạn liền nhau cùng tài liệu, bỏ phần gối lặp, xếp theo trang trước khi đưa AI
- [x] 2.3 Cờ: gửi hình thẳng vào lượt trả lời (bỏ lượt xem hình riêng); đo M14 rồi chọn
- (2.1, 2.2, 2.3 dùng chung đường tìm kiếm nên cũng áp cho phần Đọc)
### Phần 3 — Đọc (owner duyệt)
- [x] 3.1 Dùng lại bản tóm tắt cũ khi cùng khoảng trang và tài liệu chưa xử lý lại; "tóm tắt lại" → tóm tắt mới
### Phần 4 — Lộ trình + Học (owner duyệt)
- [x] 4.1 Dò chủ đề trên văn bản đã ghép đoạn, bỏ phần gối (~20% rẻ hơn)
### Phần 5 — Quiz (owner duyệt)
- [x] 5.1 Lọc câu gần trùng (so theo cặp tiếng liền nhau + cùng đáp án đúng); ngưỡng 0,3 (24 cặp mẫu: bắt 12/12 câu lặp, 0/12 nhầm; 0,7 chỉ bắt 3/12) — `app/services/near_duplicate.py`, test 3 đạt
- [x] 5.2 Lịch ôn (đã thay HLR bằng FSRS): owner chọn (b) — huấn luyện lại ép hệ số "số lần sai" ≤ 0, chép trọng số vào app (`hlr_weights.json`)
      Đã làm: `fit_hlr(max_theta=...)` + cờ `--wrong-not-positive`, test 14 đạt; chạy 500k lượt: θ = (4,069; 0,598; −0,097),
      MAE 0,1425 / AUC 0,548 / log-loss 0,606 (không ràng buộc: 0,1426 / 0,542 / 0,609); kết quả cũ ở `results/truoc-rang-buoc/`.
      Trọng số này cho câu vừa sai ôn lại sau ~3,5 ngày (app hiện ~1 giờ) → owner chốt (02/12): **app thay bằng FSRS,
      báo cáo chỉ nói FSRS** (code nghiên cứu HLR vẫn để trong repo). Plan 5.2-FSRS (owner duyệt 02/12; xong — pytest 652 đạt, 1 bỏ qua):
  - [x] a. Thêm `fsrs==6.3.4` (MIT, Python thuần) vào `requirements.txt`
  - [x] b. `app/services/forgetting.py` viết lại theo FSRS-6 tham số mặc định: chạy lại các lượt làm (thời điểm, đúng/sai
        → Good/Again) của từng câu; tắt bước học theo phút, tắt fuzz; giữ nhớ 90%; kẹp lịch 1 giờ – 60 ngày như hiện tại
  - [x] c. `quiz_service.py`: `_answer_history` trả danh sách lượt làm có thời điểm (QuizAnswer.created_at), lịch ôn và
        "mức nắm chủ đề" dùng FSRS; `REVIEW_MODEL` = `fsrs` (mặc định) | `ladder`; bỏ HLR và `hlr_weights_path` khỏi app
  - [x] d. Viết lại `tests/test_forgetting_app.py` (sai → vài giờ, đúng liên tiếp → giãn dần, ladder vẫn chọn được,
        mức nắm yếu trước) + chạy toàn bộ pytest
  - [x] e. Sửa ghi chú liên quan (PROJECT-OVERVIEW, model `review.py`, router docstring) — không đổi CSDL
  - [x] f. Sửa `docs/suon-bao-cao.md` (1.6, 1.7.3, 3.5, 4.6, 4.11.3) và `docs/huong-dan-test-va-do.md` (M11) theo FSRS
- [x] 5.3 Đo M11 trên dữ liệu thật Duolingo (owner chọn 02/12) — owner duyệt 02/12, xong:
  - [x] a. `research/forgetting/eval_fsrs.py`: đọc ~3 triệu lượt đầu, xếp theo (người học, từ) + thời gian; mỗi lượt sau lượt
        đầu: FSRS dự đoán khả năng nhớ từ các lượt trước (đúng hết phiên → Good, còn sai → Again), so với tỉ lệ nhớ thật
  - [x] b. Chia theo thời gian như cũ (90% đầu / 10% cuối); trên cùng các lượt kiểm tra: hằng số, bậc thang cũ của app, FSRS-6
        mặc định → MAE, AUC, log-loss + biểu đồ hiệu chỉnh; ghi `results/fsrs/ket-qua.md`, `.csv`, `.png`
  - [x] c. Test với dữ liệu giả (FSRS phải tốt hơn hằng số trên dữ liệu sinh từ chính đường cong quên) — chạy pytest research
  - [x] d. Chạy thật (trên máy, 0 USD), báo số; sửa dòng M11 trong `huong-dan-test-va-do.md`
  - Hạn chế sẽ ghi: lịch sử trước khi dữ liệu bắt đầu không có thời điểm → thay bằng 1 lượt giả (báo riêng nhóm có lượt trước); chưa tối ưu tham số (cần torch)
  - Kết quả (3 triệu lượt, 43 giây; `results/fsrs/ket-qua.md`): nhóm có lượt trước (149 745 lượt): FSRS MAE 0,106 / AUC 0,547 /
    log-loss 0,613; bậc thang cũ 0,126 / 0,547 / 0,704; hằng số 0,170 / 0,5 / 0,314. Tất cả 300k lượt: FSRS 0,169 / 0,555 / 0,529;
    bậc thang 0,314 / 0,554 / 1,584. FSRS tốt hơn bậc thang về MAE, log-loss; AUC ngang nhau; log-loss vẫn thua hằng số
    (dữ liệu nghiêng về nhớ ~0,9, FSRS dự đoán quá tự tin) → ghi vào hạn chế.
### Phần 6 — Chấm bài (owner duyệt cả 3, lưu ý chi phí model + ảnh thường đi qua Messenger/Zalo)
- [x] 6.1 (code xong, CHƯA ĐO — đo cần hỏi owner + ước chi phí; `run_photos --solve-model --structure-model`, báo cáo có cột token suy luận) Cờ model cho bước giải/kiểm và tách câu; tương thích gpt-4.1 / gpt-5-mini (max_completion_tokens, không temperature, reasoning_effort thấp). Đo bo-1..5: bảng USD thật/bài (gồm token suy luận) + đúng/sai so bản đúng + thời gian; hỏi trước khi chạy; mặc định giữ gpt-4o
- [x] 6.2 (`frontend/features/essay/services/shrink-image.ts`, 2048 px, JPEG 85%) Nén ảnh trên máy chỉ khi ảnh lớn (cạnh dài > 2048 hoặc > ~1,5 MB); ảnh đã qua Messenger/Zalo (nhỏ sẵn) gửi nguyên, không nén lại
- [x] 6.3 (code xong, cờ `EXAM_SPLIT_PAGES` tắt mặc định; chỉ trang bài làm ≥ 1000×1400 px dọc; CHƯA ĐO — `run_photos --split-pages`) Cắt đôi trang viết tay chỉ khi ảnh đủ nét để có lợi (cạnh ngắn ảnh gốc lớn hơn mức OpenAI giữ lại); cờ, đo cùng 6.1
- (Không nhắc ảnh nhỏ — owner chọn)
### Phần 7 — Lỗi hay gặp (owner duyệt cả 3)
- [x] 7.1 Lưu + hiện kết quả chấm trước, gắn lỗi chạy nền sau
- [x] 7.2 Xếp chủ đề theo số lần sai giảm dần theo thời gian (nửa đời 30 ngày); vẫn hiện số lần sai
- [x] 7.3 Gộp tên chủ đề chỉ khác dấu câu / khoảng trắng / hoa-thường
### Phần 8–9 — Hôm nay/Sổ điểm, hạ tầng (owner duyệt 9.1; 9.2 giữ Render thức và 9.3 gzip: KHÔNG làm)
- [x] 9.1 Chuyển các API hỏi CSDL đồng bộ trong hàm async sang luồng phụ (gồm API Hôm nay)
### Cá nhân hoá chấm bài — bổ sung (owner duyệt P1, P2)
- [x] P1 (API `GET /exams/submissions/{id}/mistakes`, `topic-hint.tsx`) Trang kết quả chấm: câu sai thuộc chủ đề đã sai trước đó → "Bạn đã sai chủ đề này N lần" + nút tạo quiz luyện (hiện khi gắn lỗi chạy nền xong)
- [x] P2 (`weak-topics-card.tsx` ở cột phải Hôm nay, ẩn khi chưa có lỗi) Trang Hôm nay: thẻ 1–3 chủ đề yếu nhất (xếp theo 7.2) + nút tạo quiz — **đã gỡ 06/12 theo ý owner** (giữ giao diện Hôm nay như cũ; chủ đề nên ôn chỉ còn ở tab "Lỗi hay gặp")
### Thứ tự code (một lần, sau khi duyệt đủ 9 phần)
- [x] Z1 Xử lý tài liệu + tìm kiếm + Đọc + Lộ trình (1.x, 2.x, 3.1, 4.1)  - [x] Z2 Quiz (5.1, 5.2)  - [x] Z3 Chấm bài (6.x, chưa đo)
- [x] Z4 Lỗi hay gặp + cá nhân hoá (7.x, P1, P2)  - [x] Z5 9.1 (22 route không await → `def`; `spawn` gọi được từ luồng phụ)  - [x] Z6 pytest 663 + 1 bỏ qua, unit 68, tsc, eslint 0 lỗi, build, 18 bộ bấm thử 0 lỗi (03/12); cập nhật hướng dẫn đo (cờ mới, phép đo A/B)
- [x] Z7 Rút gọn PROJECT-OVERVIEW.md 563 → 252 dòng (owner chọn từng mục 03/12)

### T — Bỏ thẻ "Chủ đề nên ôn" khỏi Hôm nay (owner duyệt 06/12/2026)
- [x] T1 bỏ thẻ ở `dashboard-page.tsx`, xóa `weak-topics-card.tsx`  - [x] T2 bộ bấm thử `mistakes`: Hôm nay không có thẻ kể cả khi có lỗi
- [x] T3 tsc, eslint 0 lỗi, unit 70/70, build; bộ mistakes, home, layer 0 lỗi  - [x] T4 tài liệu  - [x] T5 commit 08d24c9, push, frontend 033fe29c (06/12)
- [x] Xóa dữ liệu thử "[Dữ liệu thử]" trên tài khoản owner (06/12: 6 bài, 19 lỗi; kiểm lại còn 0)

### U — Màn Học (Lộ trình) hiện ít slide hơn (owner duyệt 15/12/2026)
Lý do: chủ đề rộng lấy tới 30 đoạn (ngưỡng 0,3) → 25/52 trang hiện cùng lúc. Chỉ sửa giao diện: đoạn đã lưu theo độ liên quan
nên bài học cũ cũng gọn lại; không đổi ngưỡng tìm kiếm (dùng chung Hỏi AI, màn Đọc, số liệu đã đo).
- [x] U1 `topic-learn-dialog.tsx`: 6 trang liên quan nhất, nút "Xem thêm trang liên quan (còn N)" thêm 6 trang mỗi lần, nối xuống dưới; bỏ `loading="lazy"` (ảnh đã tải rồi, vẽ muộn làm nút nhảy khỏi màn hình)
- [x] U2 bộ bấm thử `path`: thêm 7 kiểm tra (số trang, số ảnh tải, xem thêm, mở lại)
- [x] U3 tsc, eslint 0 lỗi, unit 70/70, build; bộ path 20, layer 36, home 40, a 109: 0 lỗi  - [x] U4 tài liệu  - [x] U5 commit 27a3cde, push, frontend a882ec83 (15/12)
- Chưa làm: ảnh trang tải lỗi vẫn để trống (chưa có báo lỗi / thử lại)

### V — Chấm bài: thay phần đọc ảnh (owner duyệt 15/12/2026; gọi AI thật tối đa 1,5 USD; hỏi lại trước khi commit/deploy)
Lý do: bài Hóa 35 câu app đọc đúng 12–13 dấu khoanh; gpt-6.2-sol nhìn cả trang một lần đọc đúng 34, đủ 35 khi nối câu ngắt trang.
- [x] V1 Mỗi ảnh đọc một lần (đề + phương án + dấu khoanh + chữ viết tay), gpt-6.2-sol, ảnh giữ ~2000 px
- [x] V2 Nối câu ngắt trang, giữ số câu in, ghi được đáp án Đúng/Sai
- [x] V3 gpt-5.6-luna đọc lại để đối chiếu; gắn cờ câu nghi ngờ (lệch nhau, khoanh bị gạch, bị cắt, mờ)
- [x] V4 Màn xác nhận: câu nghi ngờ lên đầu, xem hết mới chấm được; "độ tin cao" chỉ khi không còn nghi ngờ
- [x] V5 Một câu hỏng không dừng cả bài
- [x] V6 pytest 637 đạt + 1 bỏ qua, tsc, eslint 0 lỗi, unit 71/71, build; bộ onpaper, confirm, grading, mistakes, poll, layer, home: 0 lỗi
- [x] V7 Đo (1,46 USD; mỗi cấu hình 1 lần; `ket-qua-do/20261215-doc-anh-model-moi/tron-bai`): chọn gpt-6.2-sol cho mọi bước
      - bo-6: đọc khoanh 35/35; đáp án gpt-4o 34/35 đúng (sai câu 16), sol 31/31 đúng, giữ lại 4
      - bo-4: gpt-4o lập sai 3 đáp án (I.2, II.1a, II.1c); sol 12/13, câu II.2a còn bàn (đề làm tròn không rõ), giữ lại 6
      - bo-3: sol 32/40 câu chấm được, Phần I khớp 13/14 câu đã chấm (câu 14 người chấm nhầm)
      - Sau lượt đo này mới sửa: SymPy giữ oan câu làm tròn / "mệnh đề nào sai"; giải theo nhóm 20 câu và hỏi lại câu sót → CHƯA đo lại bằng AI thật
      - Thêm ngoài dự kiến: lấy câu hỏi thẳng từ bản đọc, bỏ lượt gọi AI tách câu (gpt-4o đổi số câu, chép sai phương án)
- [x] V8 Owner duyệt; commit 9723007, push, Render đã chạy bản mới, frontend f04220ef (15/12)

## Plan W — Lỗi hay gặp: đếm đúng, dễ đọc (owner duyệt 15/12/2026)

Lý do: 44 lỗi trên trang thì 41 là một đề Hóa nộp 3 lần; chủ đề vụn (15 chủ đề); hầu hết ghi "Hiểu sai kiến thức".
- [x] W1 Nộp lại cùng một đề: chỉ tính lần chấm mới nhất (`replaced_papers`; cùng đề = từ 50% số câu trùng chữ và số)
- [x] W2 Xóa bài đã nộp (`DELETE /exams/submissions/{id}`: ảnh, kết quả, lỗi; nút thùng rác có hỏi lại)
- [x] W3 AI gắn lỗi được thấy phương án, lựa chọn, đáp án (chỉ bài chấm sau này; chưa đo bằng AI thật)
- [x] W4 Gộp chủ đề cùng phần đầu ("Số oxi hóa": hợp chất, CaH₂)
- [x] W5 Vẽ công thức ở trang Lỗi hay gặp và dòng nhắc trong kết quả
- [x] W6 Không chọn sẵn môn khi tạo quiz; hiện 5 chủ đề + "Xem thêm"
- [x] W7 pytest 641 đạt + 1 bỏ qua, tsc, eslint 0 lỗi, build; bộ mistakes, grading, onpaper, confirm, poll, home, layer: 0 lỗi
- [x] W8 Owner duyệt đưa lên web (backend trước, frontend sau) — xong 16/12/2026: commit a57c78e, frontend 0c7ec992

## Plan X — "Câu cần làm lại" thay trang Lỗi hay gặp (owner duyệt 16/12/2026)

Lý do: owner dùng thử thấy khó hiểu, không biết làm gì: trang là bảng thống kê, không có đề, đáp án, không có điểm kết thúc.
- [x] X1 API `GET /exams/mistakes` trả đề, phương án, lựa chọn cũ, đáp án, lời giải từng câu; `PUT /exams/mistakes/{id}` ghi đã sửa / đã hiểu / bỏ
- [x] X2 Cột `exam_mistakes.done` + script `app/migrate_exam_mistakes.py` (đã chạy trên Neon 16/12, 44 dòng giữ nguyên)
- [x] X3 Trang mới: làm lại từng câu tại chỗ, không gọi AI; bỏ khung loại lỗi, Gần đây, nhãn vàng
- [x] X4 Quiz luyện thêm: nói rõ câu hỏi lấy từ đâu, nút "Làm ngay" mở thẳng quiz
- [x] X5 AI gắn chủ đề theo nhóm 15 câu (một nhóm hỏng không mất cả bài)
- [x] X6 pytest 644 đạt + 1 bỏ qua, unit 78, tsc, eslint 0 lỗi, build; bộ mistakes, grading, onpaper, confirm, poll, home, layer, path: 0 lỗi; thử trên dữ liệu thật (chỉ đọc)
- [x] X7 Owner duyệt: thêm cột trên Neon → commit, push → đợi Render → frontend — xong 16/12/2026: commit bbc4efe, frontend a3987ca0

## Plan Y — Đo lại chấm bài cho báo cáo (owner duyệt 16/12/2026)

Lý do: số 4.5.6 đo 06/12 trên bản chấm cũ; từ đó đã đổi model đọc ảnh, model giải, cách xử lý câu hỏng. Các phần khác (RAG, gia sư,
quiz, FSRS, OCR, thời gian trả lời) không đổi code → giữ số cũ. **Từ giờ tới khi đo xong không sửa phần chấm bài.**
- [x] Y1 Trang duyệt 35 câu Hóa `mau-cham-bai\duyet-bo-6.html` (người duyệt chọn trước, rồi mới hiện đáp án của Claude)
- [ ] Y2 (một nửa: 16/12 owner đã duyệt 35/35 → `mau-cham-bai\duyet-bo-6.json`) Còn lại: chụp 2–3 đề mới app chưa từng thấy, kèm đáp án chính thức
- [x] Y3 Tính lại cột "trước" (06/12) theo đáp án chuẩn đã duyệt, 0 USD (bản 06/12 và 15/12 chỉ khác dấu khoanh câu 29)
      → bo-6 "trước": khớp 16/31 (cũ 17/31), đọc khoanh 15/31 (cũ 16/31), đáp án 22/31; cả 6 bộ 17/34 (cũ 18/34). Trước khi xem lời giải owner chọn
      đáp án trùng 28/35; 7 câu lệch đều là câu bài làm sai → báo cáo phải ghi rõ, nên đối chiếu thêm đáp án chính thức
- [ ] Y4 Chạy AI thật 1 lần: 6 bộ cũ + đề mới, lưu câu trả lời thô; ước tính ~1,2 USD, dừng ở 1,5 USD — HỎI LẠI trước khi chạy
- [ ] Y5 M15 (~0,002 USD), M16 (0 USD), cập nhật `so-lieu-bao-cao.md` 4.4, 4.5.5b, 4.5.6, 4.6, 4.8 (bảng trước/sau)
