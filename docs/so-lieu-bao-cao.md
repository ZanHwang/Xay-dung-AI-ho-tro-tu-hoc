# Số liệu đo cho báo cáo (chốt 06/12/2026)

Tài liệu tra cứu để viết Chương 4. Chỉ có số, nguồn và hạn chế: phần nhận xét owner tự viết.
Số mục theo `docs/suon-bao-cao.md`. Thư mục `ket-qua-do\` = `D:\WORKSPACE\do an\ket-qua-do\` (ngoài repo).

Tổng tiền AI cho các phép đo đợt 04–06/12: khoảng 0,45 USD.

| Phép đo | Mục | Trạng thái |
|---|---|---|
| M16 Kiểm thử phần mềm | 4.4 | xong |
| M10 Tìm kiếm RAG, M18b cách chia đoạn | 4.5.2 | xong |
| M14 Gia sư AI, M18c rerank | 4.5.3, 4.6 | xong |
| M13 Sinh quiz, kiểm duyệt, xáo đáp án | 4.5.4 | xong |
| M11 Lịch ôn FSRS | 4.5.5 | xong |
| M15 Cá nhân hoá lỗi hay gặp | 4.5.5 | **chưa** (thuộc chấm bài, tạm hoãn) |
| M1–M8, M18d-e Chấm bài | 4.5.6 | **chưa** (chấm bài tạm hoãn từ 04/12) |
| M12 OCR tài liệu | 4.5.7 | xong |
| M9 Thời gian phản hồi, M18a chi phí mô tả hình | 4.6 | xong (trừ phần chấm bài) |
| M5, M6 Bộ nhớ đệm đáp án, chi phí theo bước chấm bài | 4.6 | **chưa** (chấm bài) |
| M17 Khảo sát SUS | 4.7 | **không làm** (owner quyết 06/12) → ghi ở 4.8 |

---

## 4.4 Kiểm thử phần mềm (M16, đo 06/12)

| Hạng mục | Số liệu |
|---|---|
| Test backend (pytest) | 597 đạt, 1 bỏ qua, 0 lỗi (thời gian chạy 152 giây) |
| Độ phủ code backend (`pytest --cov=app`) | **88%** (6.745 câu lệnh, 808 chưa chạy tới) |
| Test phần nghiên cứu (`backend/research`) | 40 đạt |
| Test frontend (node test, `*.test.ts/.mjs`) | 68 đạt (13 tệp) |
| Kiểm tra tĩnh frontend | TypeScript `tsc` 0 lỗi; ESLint 0 lỗi |
| Bộ bấm thử giao diện (trình duyệt tự động trên bản đóng gói) | 19 bộ, 0 lỗi (đo 04/12, trước khi bỏ trang "Gõ trực tiếp") |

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
| Chấm bài | – | chưa đo | | | hoãn |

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

Chưa đo: M5 (bộ nhớ đệm đáp án), M6 (chi phí theo bước chấm bài), ước tính chi phí/người dùng/tháng.

---

## 4.7 Khảo sát người dùng (M17)

Không thực hiện (owner quyết 06/12). Bộ câu hỏi SUS đã soạn sẵn ở `ket-qua-do\khao-sat-sus.md` nếu đổi ý.

---

## 4.8 Dữ kiện cho phần hạn chế (đã kiểm chứng)

- Chấm bài tạm hoãn từ 04/12: M1–M8, M15, M18d-e, G2.1 chưa có số.
- Không giới hạn lượt gọi AI mỗi người dùng (owner chọn chưa làm vì quy mô đồ án).
- Quiz "Tổng hợp" có thể ra thiếu câu khi tạo nhiều quiz liên tiếp một môn (M9).
- Bộ dữ liệu RAG/Gia sư AI nhỏ (70 câu, 7 tài liệu Wikipedia, lệch về Pythagoras); 17/24 câu viết lại do AI viết.
- AI chấm Gia sư AI, người kiểm tay 10 câu.
- FSRS tham số mặc định, chưa học trên dữ liệu của app.
- Không có khảo sát người dùng.
