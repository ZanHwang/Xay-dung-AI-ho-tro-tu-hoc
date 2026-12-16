# Số liệu đo cho báo cáo (chốt 06/12/2026, bổ sung 17/12/2026)

Tài liệu tra cứu để viết Chương 4. Chỉ có số, nguồn và hạn chế: phần nhận xét owner tự viết.
Số mục theo `docs/suon-bao-cao.md`. Thư mục `ket-qua-do\` = `D:\WORKSPACE\do an\ket-qua-do\` (ngoài repo).

Tổng tiền AI cho các phép đo đợt 04–06/12: khoảng 0,45 USD (không gồm chấm bài) + 1,19 USD chấm bài (06/12).

| Phép đo | Mục | Trạng thái |
|---|---|---|
| M16 Kiểm thử phần mềm | 4.4 | xong (đo lại 16–17/12) |
| M10 Tìm kiếm RAG, M18b cách chia đoạn | 4.5.2 | xong |
| M14 Gia sư AI, M18c rerank | 4.5.3, 4.6 | xong |
| M13 Sinh quiz, kiểm duyệt, xáo đáp án | 4.5.4 | xong |
| TN05 Phát hiện câu hỏi gần trùng (Jaccard) | 4.5.4b | xong (17/12) |
| TN06 Kiểm chứng đáp án toán (SymPy) | 4.5.6b | xong (16/12) |
| M11 Lịch ôn FSRS | 4.5.5 | xong |
| M15 Cá nhân hoá lỗi hay gặp | 4.5.5 | xong (06/12) |
| M1, M2, M4 (giả lập), M6, M8, M18d Chấm bài | 4.5.6 | xong (06/12); M7, M18e không đo được (xem 4.5.6) |
| M12 OCR tài liệu | 4.5.7 | xong |
| M9 Thời gian phản hồi, M18a chi phí mô tả hình | 4.6 | xong (trừ phần chấm bài) |
| M5, M6 Bộ nhớ đệm đáp án, chi phí theo bước chấm bài | 4.6 | xong (06/12) |
| M17 Khảo sát SUS | 4.7 | **không làm** (owner quyết 06/12) → ghi ở 4.8 |

---

## 4.4 Kiểm thử phần mềm (M16, đo lại 16–17/12, bản `bbc4efe` + sửa lỗi dấu trừ ở 4.5.4b)

| Hạng mục | Số liệu |
|---|---|
| Test backend (pytest) | 645 đạt, 1 bỏ qua, 0 lỗi (119 giây) |
| Độ phủ code backend (`pytest --cov=app`) | **88%** (7.377 câu lệnh, 857 chưa chạy tới; đo ở `bbc4efe`, 644 test, trước khi sửa lỗi dấu trừ) |
| Test phần nghiên cứu (`backend/research`) | 40 đạt |
| Test frontend (node test, `*.test.ts/.mjs`) | 78 đạt (14 tệp) |
| Kiểm tra tĩnh frontend | TypeScript `tsc` 0 lỗi; ESLint 0 lỗi, 3 cảnh báo; tạo bản dựng đạt |
| Bộ bấm thử giao diện (trình duyệt tự động trên bản đóng gói, máy chủ giả) | 19 bộ, 534 bước kiểm tra, 0 bước hỏng |

- Nguồn: `ket-qua-do\20261216-kiem-thu-phan-mem.txt`. Lần đo 06/12: 597 test backend, phủ 88%, 68 test frontend.
- Chưa kiểm tự động trên web thật khi đã đăng nhập.
- Test dùng SQLite tạm và AI giả: không gọi OpenAI thật, không đụng cơ sở dữ liệu thật.
- 06/12 sửa một test chập chờn (`test_pdf_pipeline.py`: đọc trang song song, máy chậm làm trang 2 chưa xong khi
  trang 3 báo lỗi) — code app không đổi.
- Số test giảm từ 667 (04/12) xuống 598 vì commit `f6568a5` bỏ trang "Gõ trực tiếp" cùng test của nó.

---

## 4.5.1 Bộ dữ liệu dùng chung cho M10, M14, M18a

- 7 trang Wikipedia tiếng Việt in ra PDF (có lớp chữ): Định luật Newton, Động lượng, Gia tốc, Hệ thức Viète,
  Phương trình bậc hai, Định lý Pythagoras, Rơi tự do — 47 trang, 47 hình. `D:\WORKSPACE\do an\mau-ocr\wiki-*.pdf`.
- Bộ câu hỏi: gpt-4o-mini soạn 103 câu từ đoạn ngẫu nhiên (tối đa 3 đoạn/trang) → Claude lọc trước (bỏ câu hỏi
  tài liệu tham khảo, câu phụ thuộc hình, câu mơ hồ/trùng) → owner duyệt: **giữ 70 câu**.
- **24 câu viết lại** cho giống cách người học tự hỏi (ít từ trùng tài liệu): 7 câu owner viết, 17 câu Claude
  viết theo yêu cầu owner. Nguồn từng câu ghi ở cột `ghi_chu` của
  `backend/research/rag_eval/data/questions.csv` (ngoài git; bản gốc `questions-goc.csv`).
- Phân bố theo tài liệu lệch: khoảng một nửa số câu thuộc Pythagoras (tài liệu dài nhất).

---

## 4.5.2 Tìm kiếm RAG (M10 + M18b, đo 05/12)

Nguồn: `backend/research/rag_eval/results/ket-qua.md` (đủ 7 cách chia × 2 số chiều × 6 cách tìm), `chi-tiet.csv`
(từng câu). Đúng = đoạn lấy về thuộc đúng tài liệu và chứa trang của câu hỏi; tìm trên đoạn của cả 7 tài liệu.
Embedding `text-embedding-3-small`. Chi phí 0,1935 USD (+ 0,0105 USD soạn câu hỏi).

**Bảng 1 — Cách tìm, với cách chia đoạn của app (ký tự 500/100), 768 chiều như app**

| Cách tìm | n | hit@1 | hit@3 | hit@5 | hit@8 | MRR |
|---|---|---|---|---|---|---|
| Vector | 70 | 0,643 | 0,771 | 0,843 | 0,886 | 0,722 |
| BM25 | 70 | 0,714 | 0,843 | 0,886 | 0,886 | 0,782 |
| BM25 bỏ từ phổ biến | 70 | 0,714 | 0,871 | 0,886 | 0,900 | 0,789 |
| Lai (RRF) | 70 | 0,700 | 0,829 | 0,857 | 0,929 | 0,776 |
| **Lai bỏ từ phổ biến (app đang dùng)** | 70 | **0,743** | 0,829 | 0,871 | **0,943** | **0,802** |

**Bảng 2 — Riêng 24 câu viết lại (cùng cấu hình)**

| Cách tìm | hit@1 | hit@3 | hit@8 | MRR |
|---|---|---|---|---|
| Vector | 0,625 | 0,667 | 0,833 | 0,679 |
| BM25 bỏ từ phổ biến | 0,583 | 0,875 | 0,875 | 0,708 |
| Lai bỏ từ phổ biến (app) | 0,750 | 0,833 | 0,917 | 0,798 |

**Bảng 3 — Xếp hạng lại (rerank, gpt-4o-mini xếp lại 12 ứng viên), đo ở 1536 chiều**

| Cách tìm (ký tự 500/100, 1536) | hit@1 | hit@3 | hit@8 | MRR |
|---|---|---|---|---|
| Lai bỏ từ phổ biến | 0,714 | 0,829 | 0,943 | 0,790 |
| Lai + rerank | **0,871** | 0,929 | 0,943 | **0,896** |
| — riêng 24 câu viết lại: lai + rerank | 0,875 | 0,917 | 0,917 | 0,889 |

**Bảng 4 — Cách chia đoạn (M18b), cách tìm lai bỏ từ phổ biến, 768 chiều, 70 câu**

| Cách chia đoạn | hit@1 | hit@8 | MRR |
|---|---|---|---|
| **Ký tự 500/100 (app)** | **0,743** | **0,943** | **0,802** |
| Ký tự 500/100 + bỏ dòng lặp | 0,743 | 0,943 | 0,802 |
| Câu ~500 + bỏ dòng lặp | 0,671 | 0,914 | 0,753 |
| Câu ~1000 | 0,671 | 0,929 | 0,761 |
| Câu ~1000 + bỏ dòng lặp | 0,686 | 0,929 | 0,763 |
| Câu ~1000 + bỏ dòng lặp + tên tài liệu | 0,686 | 0,914 | 0,758 |
| Ký tự 1000/200 | 0,614 | 0,943 | 0,714 |

**Kiểm định cặp (McNemar, cùng 70 câu)**

| So sánh | Chỉ số | Chỉ B đúng | Chỉ A đúng | p |
|---|---|---|---|---|
| A vector 768 → B lai bỏ từ phổ biến 768 | hit@1 | 9 | 2 | 0,065 |
| như trên | hit@8 | 4 | 0 | 0,125 |
| A lai bỏ từ phổ biến 1536 → B lai + rerank 1536 | hit@1 | 13 | 2 | **0,007** |
| như trên | hit@8 | 0 | 0 | 1,0 |

Kết luận đã chốt: giữ cách chia đoạn của app (không lập chỉ mục lại); 1536 chiều không tốt hơn 768 (vector 768
MRR 0,722, 1536 MRR 0,709).

Hạn chế: 70 câu (khoảng ±6% cho mỗi tỉ lệ); một nửa câu thuộc một tài liệu; tài liệu là Wikipedia, không phải
sách giáo khoa; rerank chỉ đo ở 1536 chiều; 17/24 câu viết lại do Claude viết.

---

## 4.5.3 Chất lượng trả lời của Gia sư AI (M14 + M18c, đo 06/12)

Cách đo: hỏi 70 câu của M10 qua web thật (Render), tài khoản thử, môn có đủ 7 PDF, chế độ hỏi theo tài liệu.
gpt-4o-mini chấm câu trả lời so với đoạn gốc + đáp án ngắn: đúng / đúng một phần / sai. Owner kiểm tay 10 câu
(chọn có chủ đích: 3 câu "sai", 3 "một phần", 4 "đúng").
Nguồn: `ket-qua-do\20261206-0854-gia-su-ai\` (tắt rerank), `ket-qua-do\20261206-0920-gia-su-ai\` (bật rerank).

| Cấu hình | Đúng | Một phần | Sai | Trích đúng trang | Giây TB | Trung vị | Chậm nhất | Lỗi máy chủ |
|---|---|---|---|---|---|---|---|---|
| **Web hiện tại (không rerank)** | **58/70 (82,9%)** | 9 | 3 | **64/70 (91,4%)** | **3,5** | 3,3 | 5,7 | 0 |
| Bật rerank | 61/70 (87,1%) | 5 | 4 | 66/70 (94,3%) | 4,9 | 4,6 | 9,3 | 0 |

- So từng câu (McNemar): "đúng" hơn 5 câu, kém 2 câu, p = 0,45; trích trang hơn 2, kém 0, p = 0,5; 62/70 câu
  có kết luận giống nhau. → Không khác biệt có ý nghĩa; rerank chậm thêm 1,4 giây. **Owner tắt rerank (06/12).**
- Kiểm tay AI chấm: owner đồng ý **10/10**. (Lần đầu 8/10: 2 câu không đồng ý vì trang kiểm tay hiện công thức dạng
  mã LaTeX thô; xem lại với công thức đã hiển thị như trên web thì đồng ý cả 2.)
- Chi phí chấm: 0,0076 + 0,0074 USD; chi phí trả lời trên máy chủ (gpt-4o-mini) không tách riêng được.
- Lần chạy đầu tiên bị máy chủ ngắt kết nối ở câu 3 (không rõ nguyên nhân, không xem được log Render); công cụ đo
  thêm thử lại 1 lần; hai lần chạy chính thức: 0 lỗi.

Hạn chế: người chấm là AI (kiểm tay mới 10 câu); câu trả lời của mô hình có thể khác nhau giữa các lần chạy;
không đo "hình trong câu trả lời" (`RAG_FIGURE_IN_ANSWER`, owner bỏ 06/12).

---

## 4.5.4 Sinh quiz: kiểm duyệt và xáo đáp án (M13, đo 02/12 + 04/12)

Nguồn: `ket-qua-do\20261202-1129-quiz-verifier\report.md`, `phan-bo-sau-xao.txt`, `phan-bo-sau-xao-da-sua.txt`.
Toán + Vật lý, 6 đoạn tài liệu × 8 câu = 48 câu, 24 câu bị cài sai đáp án có chủ đích. Chi phí 0,0606 USD.

| Chỉ số | Kết quả |
|---|---|
| Câu cài sai đáp án mà bộ kiểm duyệt (gpt-4o) bắt được | **24/24 (100%)** |
| Câu đúng bị bộ kiểm duyệt loại nhầm | 2/24 (8%) |
| Vị trí đáp án đúng do AI sinh (A/B/C/D) | 27 / 9 / 11 / 1 → luôn chọn A đúng 56,2% |

**Xáo đáp án** (hàm của app chạy 10.000 lần trên 48 câu trên, không gọi AI):

| | Câu không được xáo | Luôn chọn A đúng | A / B / C / D |
|---|---|---|---|
| Trước khi xáo | — | 56,2% | 27 / 9 / 11 / 1 |
| Quy tắc xáo cũ | 17/48 | 41,1% (95%: 31,2–52,1%) | 41,1 / 20,3 / 20,3 / 18,3% |
| **Quy tắc đã sửa 04/12** | **1/48** | **24,5%** (95%: 12,5–37,5%) | 24,5 / 24,5 / 24,4 / 26,5% |

- Lỗi tìm ra nhờ phép đo: quy tắc cũ coi biến a, b, c, A, D trong công thức ("F = ma", "ax² + bx + c") là chữ cái
  phương án nên giữ nguyên thứ tự. Sửa trong commit `44d4a6b`. Câu còn giữ thứ tự: "tất cả các trường hợp trên".
- 2 câu bị loại nhầm: người đọc lại để xác định kiểm duyệt khắt khe hay câu sai thật (xem `report.md`).

---

## 4.5.4b Phát hiện câu hỏi gần trùng (TN05, đo 16–17/12)

Nguồn: `ket-qua-do\20261216-cau-trung\` (`cap_cau.py` dữ liệu, `ket-qua-truoc-khi-sua.txt`, `ket-qua-sau-khi-sua.txt`,
`chi-tiet.csv`). Chạy đúng hàm của app (`near_duplicate.py`, ngưỡng 0,3), 0 USD. 60 cặp mới, chốt trước khi chạy, không
dùng lại 24 cặp hiệu chỉnh: 30 cặp trùng (10 giống hệt, 20 viết lại), 30 cặp khác (15 gần giống, 15 khác nội dung).

| Cách | Bắt được | Loại nhầm | Precision | Recall | F1 |
|---|---|---|---|---|---|
| So văn bản giống hệt | 10/30 | 0/30 | 1,000 | 0,333 | 0,500 |
| Chỉ Jaccard, không xét đáp án | 16/30 | 15/30 | 0,516 | 0,533 | 0,525 |
| App (Jaccard + đáp án), trước khi sửa | 15/30 | 6/30 | 0,714 | 0,500 | 0,588 |
| **App, sau khi sửa 17/12** | **15/30** | **5/30** | **0,750** | **0,500** | **0,600** |

- Theo nhóm (sau khi sửa): giống hệt 10/10, viết lại 5/20; loại nhầm 5/15 cặp gần giống, 0/15 cặp khác nội dung.
- Lỗi tìm ra nhờ phép đo: khi so đáp án app bỏ dấu trừ nên "x = -1" và "x = 1" bị coi là một. Đã sửa, có test.
  Số "sau khi sửa" đo trên chính bộ đã làm lộ lỗi, nên **số trước khi sửa mới là kết quả độc lập**.
- 5 cặp còn loại nhầm là câu khác nhau nhưng cùng đáp án (ví dụ số nghiệm của x² - 9 = 0 và x² - 16 = 0).
- 24 cặp hiệu chỉnh (báo cáo riêng): bắt 12/12, loại nhầm 0/12. Ngưỡng được chọn trên chính các cặp này.

Hạn chế: cặp câu và nhãn do Claude soạn, owner chưa duyệt từng nhãn; cố ý có nhiều trường hợp khó nên tỉ lệ không phản ánh
tần suất gặp khi dùng thật. Cách đo từ ngữ không nhận ra câu cùng nghĩa dùng từ khác.

---

## 4.5.5 Lịch ôn FSRS (M11, đo 02/12)

Nguồn: `backend/research/forgetting/results/fsrs/ket-qua.md` (+ `hieu-chinh.png`). Dữ liệu thật Duolingo
(Settles & Meeder 2016), 3.000.000 lượt ôn đầu; đánh giá trên 10% lượt cuối theo thời gian. Chạy 43 giây, 0 USD.

| Mô hình | Nhóm lượt | n | MAE ↓ | AUC ↑ | log-loss ↓ |
|---|---|---|---|---|---|
| Hằng số (trung bình) | có lượt trước | 149.745 | 0,170 | 0,500 | 0,314 |
| Bậc thang cũ của app | có lượt trước | 149.745 | 0,126 | 0,547 | 0,704 |
| **FSRS-6 (như app)** | có lượt trước | 149.745 | **0,106** | 0,547 | 0,613 |
| Hằng số | tất cả | 300.000 | 0,175 | 0,500 | 0,333 |
| Bậc thang cũ | tất cả | 300.000 | 0,314 | 0,554 | 1,584 |
| FSRS-6 | tất cả | 300.000 | 0,169 | 0,555 | 0,529 |

Lịch ôn trên app (tính bằng chính code đang chạy, 04/12): câu sai lần đầu → ôn lại sau ~5 giờ; đúng lần đầu →
~2 ngày 7 giờ; đúng 2 lần cách 1 ngày → ~7 ngày 8 giờ.

Hạn chế: tham số FSRS mặc định, chưa tối ưu trên dữ liệu của app; lịch sử trước khi dữ liệu bắt đầu thay bằng
1 lượt giả; log-loss của FSRS vẫn thua mô hình hằng số (dữ liệu nghiêng về nhớ ~90%, FSRS dự đoán quá tự tin);
AUC ngang bậc thang cũ. M15 (cá nhân hoá lỗi hay gặp) chưa đo vì thuộc chấm bài.

---

## 4.5.6 Chấm bài (đo 06/12, sau plan S)

Cách đo: `backend/grading_eval/run_photos.py` chạy đúng quy trình của app trên ảnh thật **nhưng không có bước người học
kiểm tra bản đọc** (AI tự làm từ đầu đến cuối, không đưa đáp án chính thức) → đo độ tin cậy của AI khi đứng một mình.
Bản đúng: owner duyệt 06/12 (`mau-cham-bai\duyet-ban-dung-06-12.json`). Kết quả: `ket-qua-do\20261206-13*-anh-moc-*`,
tổng hợp `ket-qua-do\moc-06-12-do-khop.txt` (tính lại bằng `cham-lai-do-khop.py`, gộp mã câu "I.18" = "18", 0 USD).

**Bộ dữ liệu (6 bộ, 62 câu tính được)**

| Bộ | Môn, kiểu nộp | Ảnh | Câu tính | Bản đúng do |
|---|---|---|---|---|
| bo-1 | Lý 10, đề + bài làm riêng | 2 | 1 | Claude soạn từ ảnh, owner duyệt |
| bo-2 | Sinh, đề + bài làm riêng | 2 | 2 | Claude soạn, owner duyệt |
| bo-3-sạch | Sinh, làm trên đề | 6 | 17 | người chấm thật (dấu đỏ trên bài) |
| bo-4 | Toán 12 THPT, làm trên đề | 2 | 6 | Claude tự giải phần I, owner duyệt |
| bo-5 | Lý 10, viết tay cả đề | 1 | 1 | Claude soạn, owner duyệt |
| bo-6 | Hóa 10 (oxi hóa – khử), làm trên đề, 35 câu trắc nghiệm | 2 (960×1280, ảnh đã nén) | 35 | đáp án: owner chọn; dấu khoanh: owner duyệt |

**Bảng M1 — AI tự chấm, so với bản đúng**

| Bộ | Trạng thái app | AI chấm được | Khớp / số đã chấm | USD | Giây |
|---|---|---|---|---|---|
| bo-1 | đã chấm | 1/1 | 1/1 | 0,0336 | 22 |
| bo-2 | đã chấm | 2/2 | **0/2** (AI cho sai cả 2 câu người duyệt cho đúng) | 0,0359 | 11 |
| bo-3-sạch | cần kiểm tra | **0/17** | – | 0,1205 | 72 |
| bo-4 | cần kiểm tra | **0/6** | – | 0,1562 | 52 |
| bo-5 | cần kiểm tra | **0/1** | – | 0,0135 | 8 |
| bo-6 | cần kiểm tra (31/35 chấm, 4 giữ lại) | 31/35 | 17/31 | 0,1908 | 124 |
| **Tổng** | | **34/62 (55%)** | **18/34 (53%)** | 0,5505 | |

Vì sao không chấm được (M8, lý do app ghi):
- bo-3-sạch: AI cho trang 5 (phần đề) "bị cắt, không có câu đầy đủ" → cả bài dừng ở bước đọc.
- bo-5: trang viết tay cả đề lẫn bài, AI "không thể tách riêng đề in" → cả bài dừng.
- bo-4: 19 câu, 11 câu bị giữ (thiếu đồ thị câu I.7, bài làm phần II chưa chắc) và đáp án AI lập cho câu I.5 "không khớp
  các phương án" → **cả bài không có câu nào được chấm**. Đây là lỗi thiết kế đã thấy: một câu hỏng làm dừng cả bài
  (ghi ở PROJECT-OVERVIEW mục 6). Trên app, bo-3-sạch và bo-5 sẽ dừng ở màn kiểm tra bản đọc cho người học sửa.
- bo-6: 4 câu giữ lại có lý do rõ (I.15, I.24: hai phương án đọc giống hệt; I.17: nhiều phương án cùng đúng; I.18: câu
  nằm giữa 2 ảnh).

**Phân tích lỗi bo-6 (31 câu AI chấm)**

| Thành phần | Đúng | Ghi chú |
|---|---|---|
| Đọc dấu khoanh (so với owner duyệt) | 16/31 (52%) | ảnh nén 960×1280; số câu đã đúng số in (18–35) nhờ plan S |
| Đáp án AI tự lập (so với đáp án owner chọn) | 22/31 (71%) | các câu sai đều là xác định số oxi hóa |
| Kết luận đúng/sai cuối cùng | 17/31 (55%) | |
| 14 câu lệch: do đọc sai khoanh 7, do đáp án sai 2, cả hai 5 | | |

**M4 (giả lập từ cùng kết quả, 0 USD)** — giữ nguyên đáp án AI lập ở lượt mốc, thay dấu khoanh bằng bản owner duyệt
(tức là người học sửa đúng bảng "Đáp án khoanh" ở màn kiểm tra): khớp **23/31** (từ 17/31). Nếu người học tải thêm đáp án
chính thức thì câu trắc nghiệm chỉ còn so dấu khoanh với đáp án → khớp 31/31 (theo cách chấm, không đo riêng).

**M2 — đọc chữ viết tay (so `ban-chep.txt` do Claude chép, owner duyệt)**

| Bộ | Sai số chữ số | Tỉ lệ chữ bị sót |
|---|---|---|
| bo-1 (nhiều phân số, chữ nghiêng) | 42,3% | 34,8% |
| bo-2 (văn xuôi Sinh) | 0% | 1,9% |
| bo-5 | 20,0% | 3,7% |

**M3 / M18d — đổi model (bo-6, mỗi cấu hình 1 lần)**

| Cấu hình | AI chấm | Khớp | Đọc khoanh đúng | Đáp án AI đúng | USD | Giây |
|---|---|---|---|---|---|---|
| Mặc định (đọc đề: gpt-4o-mini trước; giải: gpt-4o) | 31/35 | 17/31 | 16/31 | 22/31 | 0,1908 | 124 |
| M3: đọc đề chỉ bằng gpt-4o | 27/35 | 13/27 | 12/27 | 15/27 | 0,1675 | 50 |
| M18d: gpt-5-mini giải đáp án + lấy đề | **0/35** (đáp án không đủ cho mọi câu → cả bài dừng) | – | – | – | 0,1176 | 158 |

Không rút ra được "cấu hình nào tốt hơn": mỗi cấu hình 1 lần, chênh giữa các lần chạy lớn (lần chấm thứ 2 của mặc
định giống lần 1 ở 27/30 câu). gpt-5-mini rẻ hơn ở 2 bước đó (0,019 so với 0,080 USD) nhưng lần này không ra đáp án đủ.

**M7 (mức chắc chắn)**: không đo được — khi AI tự làm (không có bước người học xác nhận bản đọc) mọi câu đều
"Nên xem lại" (34/34 "low") đúng như thiết kế. **M18e (cắt đôi trang viết tay)**: không đo — chỉ bo-3-sạch đủ nét để
cắt, mà bộ này dừng ở trang đề.

Hạn chế: 62 câu, 6 bộ, hơn nửa từ 1 bài (bo-6); ảnh tự chụp; bản đúng của 4 bộ do Claude soạn (owner duyệt); không đo
lại được qua nhiều lần chạy; M4 là giả lập.

---

## 4.5.6b Kiểm chứng đáp án toán bằng SymPy (TN06, đo 16/12)

Nguồn: `ket-qua-do\20261216-sympy\` (`truong_hop.py`, `ket-qua.txt`, `chi-tiet.csv`). Chạy hàm `sympy_check` theo đúng cách
app xử lý câu trắc nghiệm, 0 USD, 50 trường hợp chốt trước khi chạy.

| Nhóm | Số trường hợp | Khớp | Cảnh báo | Không kết luận |
|---|---|---|---|---|
| Khóa đúng (số học, phân số, căn/log, tích phân, làm tròn, hỏi phương án sai) | 28 | **27** | 0 (báo nhầm) | 1 |
| Khóa ghi nhầm phương án, biểu thức đúng | 10 | 0 | **10** | 0 |
| AI lập biểu thức sai ngay từ đầu, khóa sai theo | 4 | **4 (bỏ lọt)** | 0 | 0 |
| Ngoài phạm vi (nhiều nghiệm, biểu thức chữ, tập hợp, chữ) | 8 | 0 | 0 | **8** |

- SymPy chỉ đối chiếu giá trị của biểu thức do AI viết với các phương án; không kiểm được các bước lập luận.
- 1 câu khóa đúng không kết luận được: phương án ghi hằng số "e" chữ thường, hàm chỉ nhận "E".

Hạn chế: trường hợp do Claude soạn; biểu thức viết tay thay cho biểu thức AI sinh, nên không đo được AI viết biểu thức đúng
bao nhiêu phần trăm.

---

## 4.5.5b Cá nhân hoá "Lỗi hay gặp" (M15, đo 06/12)

`grading_eval/personalization_eval.py`, người học giả 4 bài, 7 câu sai có chủ đề và loại lỗi biết trước; gpt-4o-mini gắn
như app. 0,002 USD. `ket-qua-do\20261206-1349-ca-nhan-hoa`.

| Chỉ số | Kết quả |
|---|---|
| Câu được gắn nhãn | 7/7 |
| Loại lỗi đúng | 6/7 |
| Số tên chủ đề cho mỗi chủ đề thật (1 = luôn cùng tên) | tích phân 2, phương trình 1, đạo hàm 1 |
| Chủ đề yếu nhất app chỉ ra | đúng (tích phân) |

Ghi chú: 1 câu đạo hàm bị gắn tên "Khối tròn xoay" (sai chủ đề). Dữ liệu giả, 7 câu — chỉ minh họa.

---

## 4.5.7 OCR tài liệu (M12, đo 02/12)

Nguồn: `ket-qua-do\20261202-1125-ocr\report.md`. 10 trang Wikipedia chụp thành ảnh như trang scan; bản đúng = lớp
chữ của chính trang PDF. Chi phí 0,3841 USD.

| Mô hình | DPI | Sai số chữ số (TB) | Chữ bị sót (TB) | Trang tệ nhất | Giây/trang | USD/trang |
|---|---|---|---|---|---|---|
| **gpt-4o (app dùng)** | 150 | **3,2%** | 9,7% | 19,2% | 7,2 | 0,0131 |
| gpt-4o | 200 | 4,8% | 9,9% | 38,5% | 7,5 | 0,0131 |
| gpt-4o-mini | 150 | 6,5% | 16,7% | 18,2% | 12,6 | 0,0061 |
| gpt-4o-mini | 200 | 5,4% | 16,6% | 18,5% | 12,6 | 0,0061 |

Hạn chế: 10 trang (1 trang không tính được vì bản đọc bị cắt); trang Wikipedia in ra không phải ảnh chụp sách thật.

---

## 4.6 Hiệu năng và chi phí

**Thời gian phản hồi trên web thật** (đo từ máy ở Việt Nam tới Render Singapore, gồm đường mạng; 06/12)

| Thao tác | Số lần | TB (giây) | Trung vị | Nhanh nhất – chậm nhất | Nguồn |
|---|---|---|---|---|---|
| Hỏi AI (chế độ tài liệu) | 70 | 3,5 | 3,3 | – … 5,7 | M14 |
| Tạo quiz 5 câu | 5 | 17,6 | 17,8 | 11,6 – 26,6 | M9, `ket-qua-do\20261206-0855-thoi-gian-tao-quiz` |
| Xử lý 7 PDF (47 trang, 47 hình) đến "sẵn sàng" | 1 | ~41 cho cả 7 | – | – | 06/12, tải lên song song |
| Chấm bài, AI tự làm (6 bộ, 1–6 ảnh) | 6 | 48 | 37 | 8 – 124 | M1 ở 4.5.6 |

- Phát hiện ở M9: 5 quiz "Tổng hợp" tạo liên tiếp trong cùng một môn → lần 4 ra 4 câu, lần 5 ra 1 câu (yêu cầu 5).
  Owner chọn chưa sửa (ít gặp khi dùng bình thường) → ghi ở 4.8.

**Chi phí xử lý tài liệu theo bước** (M18a, `doc_cost` trên 7 PDF, 05/12; `ket-qua-do\20261205-0122-tai-lieu`,
`-0123-`)

| Bước / cấu hình | Lượt gọi | Token vào | USD | Giây gọi AI (cộng dồn) |
|---|---|---|---|---|
| Mô tả hình, gpt-4o-mini độ nét mặc định (app) | 47 | 403.213 | 0,0644 (0,00137/hình) | 166,8 |
| Mô tả hình, gpt-4o-mini độ nét thấp | 47 | 136.864 | 0,0241 (−63%) | 153,6 |
| Embedding (text-embedding-3-small) | 9 | ~84.000 | 0,0017 | ~16 |
| OCR trang scan (gpt-4o, từ M12) | — | — | 0,0131/trang | 7,2 s/trang |

Tài liệu tiêu biểu: Pythagoras 20 trang, 32 hình → 0,045 USD, 37 giây phần AI. App giữ độ nét mặc định (chưa đo
chất lượng mô tả khi giảm độ nét).

**Chi phí một lần dùng** (gpt-4o-mini; số đo được ở các phép đo trên)

| Việc | Chi phí |
|---|---|
| Kiểm duyệt + sinh 48 câu quiz (M13) | 0,0606 USD → ~0,0013 USD/câu |
| Rerank (nếu bật) | ~0,0004 USD/câu hỏi + 1,4 giây |
| Chấm câu trả lời bằng gpt-4o-mini (công cụ đo) | ~0,0001 USD/câu |

**Chi phí chấm bài theo bước (M6, 6 bộ lượt mốc, tổng 0,5505 USD)**

| Bước | Lượt gọi | Token vào | Token ra | USD | Tỉ lệ |
|---|---|---|---|---|---|
| Đọc trang (ảnh) | 38 | 397.313 | 21.038 | 0,2793 | 51% |
| Giải đáp án (+ kiểm độc lập) | 6 | 13.743 | 6.717 | 0,1016 | 18% |
| Lấy đề (tách câu) | 4 | 8.254 | 5.511 | 0,0758 | 14% |
| Ghép bài làm | 5 | 17.763 | 3.103 | 0,0755 | 14% |
| Chấm | 3 | 2.945 | 1.121 | 0,0186 | 3% |

Một bài: 0,013 – 0,19 USD (bo-6, 2 ảnh 35 câu: 0,19 USD ≈ 0,0055 USD/câu).

**Bộ nhớ đệm đáp án (M5, chấm lại lần 2 cùng bộ, cùng tiến trình)**

| Bộ | Lần 1 | Lần 2 | Đáp án trong bộ nhớ | Kết luận giống lần 1 |
|---|---|---|---|---|
| bo-6 | 0,1908 USD, 124 s | 0,1765 USD, 66 s | 53 | 27/30 câu |
| bo-3-sạch | 0,1205 USD, 72 s | 0,1719 USD, 40 s | 0 (cả bài dừng ở bước đọc nên không có đáp án để lưu) | – |

Lần 2 nhanh hơn ~47% (bo-6) nhưng gần như không rẻ hơn: phần lớn chi phí là đọc ảnh (51%), bộ nhớ đệm chỉ bỏ được bước
giải đáp án. 3/30 câu đổi kết luận giữa hai lần dù dùng lại đáp án → do đọc lại ảnh cho kết quả khác.

Chưa đo: ước tính chi phí/người dùng/tháng.

---

## 4.7 Khảo sát người dùng (M17)

Không thực hiện (owner quyết 06/12). Bộ câu hỏi SUS đã soạn sẵn ở `ket-qua-do\khao-sat-sus.md` nếu đổi ý.

---

## 4.8 Dữ kiện cho phần hạn chế (đã kiểm chứng)

- Chấm bài khi AI tự làm: chỉ chấm được 55% câu, khớp 53% câu đã chấm; một câu hỏng (đáp án không khớp, trang đề
  bị coi là cắt) làm dừng cả bài; đọc dấu khoanh trên ảnh nén đúng ~52%; đáp án AI tự lập (Hóa) đúng ~71%.
  Bước người học kiểm tra bản đọc / tải đáp án chính thức là cần thiết (M4 giả lập: 17 → 23/31).
- Không giới hạn lượt gọi AI mỗi người dùng (owner chọn chưa làm vì quy mô đồ án).
- Quiz "Tổng hợp" có thể ra thiếu câu khi tạo nhiều quiz liên tiếp một môn (M9).
- Bộ dữ liệu RAG/Gia sư AI nhỏ (70 câu, 7 tài liệu Wikipedia, lệch về Pythagoras); 17/24 câu viết lại do AI viết.
- AI chấm Gia sư AI, người kiểm tay 10 câu.
- FSRS tham số mặc định, chưa học trên dữ liệu của app.
- Phát hiện câu gần trùng chỉ bắt 5/20 câu viết lại bằng từ khác, loại nhầm 5/15 câu gần giống (4.5.4b).
- SymPy không phát hiện được lỗi khi AI lập biểu thức sai từ đầu (0/4, mục 4.5.6b).
- Không có khảo sát người dùng.
