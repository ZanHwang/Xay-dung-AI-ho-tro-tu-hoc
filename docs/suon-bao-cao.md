# Sườn báo cáo đồ án — XÂY DỰNG HỆ THỐNG AI HỖ TRỢ TỰ HỌC

Chốt ngày 02/12/2026. Nhóm: Hoàng (TV1, trưởng nhóm), Đức (TV2), Hà (TV3).
Dự kiến 75–90 trang (chưa tính phụ lục). Báo cáo nộp qua EthicalAI Shield: hệ thống quét tỉ lệ văn bản do AI viết
và yêu cầu khai báo sử dụng AI (TC1–TC8) → **mỗi người tự viết phần của mình bằng lời của mình**; AI chỉ hỗ trợ dàn ý,
số liệu, sơ đồ, góp ý; khai báo trung thực.

## Phần đầu
Bìa · Phân công nhiệm vụ và nhóm tự đánh giá · Lời cam đoan · Lời cảm ơn · Tóm tắt (tiếng Việt + tiếng Anh) ·
Mục lục · Danh mục hình · Danh mục bảng · Danh mục từ viết tắt

## MỞ ĐẦU (3–4 trang) — Hoàng
- Lý do chọn đề tài (dẫn số liệu khảo sát nhu cầu người dùng)
- Mục tiêu
- Đối tượng và phạm vi (học sinh lớp 10–12, sinh viên; trắc nghiệm, tự luận; tài liệu PDF; ảnh chụp bài làm)
- Phương pháp nghiên cứu (khảo sát, xây dựng, thực nghiệm có đo lường)
- Đóng góp chính (hệ thống hoàn chỉnh + 3 kỹ thuật AI có đo đạc; chấm bài đáng tin cậy là phần sâu nhất)
- Bố cục báo cáo

## CHƯƠNG 1. TỔNG QUAN VÀ CƠ SỞ LÝ THUYẾT (15–18 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 1.1 | Bài toán tự học, vai trò của phản hồi khi chữa bài; kết quả khảo sát nhu cầu người dùng | Hà |
| 1.2 | Khảo sát giải pháp hiện có (ChatGPT, Khanmigo, Photomath, Gradescope, Azota), bảng so sánh, khoảng trống | Đức |
| 1.3 | Mô hình ngôn ngữ lớn: prompt, đầu ra có cấu trúc, ảo giác | Hoàng |
| 1.4 | RAG: embedding, cơ sở dữ liệu vector, BM25, tìm kiếm lai, xếp hạng lại | Hoàng |
| 1.5 | Mô hình thị giác, OCR chữ viết tay; chấm bài tự động bằng LLM; độ bất định và hiệu chỉnh | Đức |
| 1.6 | Ôn tập giãn cách, mô hình quên (half-life regression, FSRS), knowledge tracing | Hà |
| 1.7 | Các chỉ số đánh giá dùng trong đồ án (mở đầu 2–3 câu: Hoàng) | |
| 1.7.1 | Chỉ số tìm kiếm: hit@k, MRR (công thức, ví dụ tính tay) | Hoàng |
| 1.7.2 | Chỉ số chấm bài và đọc ảnh: tỉ lệ nêu đúng lỗi, tỉ lệ báo nhầm, sai số điểm (MAE), ECE; tỉ lệ sai số, tỉ lệ sót dòng | Đức |
| 1.7.3 | Chỉ số mô hình quên và khảo sát: MAE, AUC, log-loss; thang SUS (cách tính điểm 0–100) | Hà |
| 1.8 | Kết luận chương | Hà |

## CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG (12–15 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 2.1 | Yêu cầu chức năng: use case tổng quát và từng nhóm | Hà |
| 2.2 | Yêu cầu phi chức năng: bảo mật, thời gian phản hồi, chi phí, hạ tầng miễn phí | Hoàng |
| 2.3 | Kiến trúc tổng thể: Cloudflare Workers, FastAPI/Render, Neon, Qdrant, R2, OpenAI | Hoàng |
| 2.4 | Thiết kế cơ sở dữ liệu (ERD) | Đức |
| 2.5 | Thiết kế các luồng xử lý chính (mỗi luồng: 1 sơ đồ tuần tự + 1 đoạn giải thích) | |
| 2.5.1 | Luồng xử lý tài liệu: tải lên → trích chữ/OCR → chia đoạn → embedding → Qdrant | Hoàng |
| 2.5.2 | Luồng hỏi đáp RAG (Gia sư AI, Đọc tài liệu) | Hoàng |
| 2.5.3 | Luồng chấm bài thi qua ảnh (nộp → chấm nền → đọc ảnh → tách câu → chấm → trả kết quả) | Đức |
| 2.5.4 | Luồng sinh quiz và AI kiểm duyệt | Hà |
| 2.5.5 | Luồng ôn câu đến hạn (làm quiz → cập nhật lịch ôn) | Hà |
| 2.6 | Thiết kế giao diện | Hà |
| 2.7 | Kết luận chương | Hoàng |

## CHƯƠNG 3. XÂY DỰNG HỆ THỐNG VÀ CÁC KỸ THUẬT AI (20–25 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 3.1 | Công nghệ và môi trường phát triển | Hoàng |
| 3.2 | Xử lý tài liệu và RAG: quy trình ban đầu → tìm kiếm lai BM25 + vector, xếp hạng lại; chọn thông số theo số đo | Hoàng |
| 3.3 | Gia sư AI và Đọc tài liệu | Hoàng |
| 3.4 | Sinh quiz và AI kiểm duyệt | Hà |
| 3.5 | Ôn tập và cá nhân hoá: lịch cố định → mô hình quên; knowledge tracing (mức nắm chủ đề) | Hà |
| 3.6 | Chấm bài đáng tin cậy (mục dài nhất): thách thức (lỗi đo được thật) · quy trình · cơ chế tin cậy (bằng chứng, từ chối khi không chắc, kiểm phép tính, SymPy, chấm nhiều lần → độ chắc chắn, hiệu chỉnh) · hai kiểu nộp bài · chấm nền | Đức |
| 3.7 | Tài khoản, bảo mật, triển khai | Đức |
| 3.8 | Kết luận chương | Đức |

## CHƯƠNG 4. THỰC NGHIỆM VÀ ĐÁNH GIÁ (15–20 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 4.1 | Phương pháp đánh giá chung, các bộ dữ liệu | Đức |
| 4.2 | Kiểm thử phần mềm | Đức |
| 4.3 | RAG: so sánh các phương án (hit@k, MRR) | Hoàng |
| 4.4 | Chất lượng câu trả lời của Gia sư AI | Hoàng |
| 4.5 | Sinh quiz: bộ kiểm duyệt bắt được / loại nhầm, vị trí đáp án | Hà |
| 4.6 | Mô hình quên và knowledge tracing: AUC, log-loss, mô phỏng | Hà |
| 4.7 | Chấm bài: mốc, trước/sau từng cải tiến, so sánh mô hình, biểu đồ hiệu chỉnh | Đức |
| 4.8 | Chất lượng OCR tài liệu | Đức |
| 4.9 | Hiệu năng và chi phí vận hành | Hoàng |
| 4.10 | Khảo sát người dùng sau khi dùng thử (SUS) | Hà |
| 4.11 | Thảo luận và hạn chế (Hoàng ghép, viết đoạn tổng kết) | |
| 4.11.1 | Hạn chế của RAG, Gia sư AI, chi phí | Hoàng |
| 4.11.2 | Hạn chế của chấm bài và đọc ảnh | Đức |
| 4.11.3 | Hạn chế của mô hình quên, sinh quiz, khảo sát | Hà |

## KẾT LUẬN (2–3 trang) — Hoàng
Kết quả đạt được · Hạn chế · Hướng phát triển

## Phần cuối
Tài liệu tham khảo (5–10 bài báo khoa học + trang web) · Phụ lục: (A) hướng dẫn cài đặt, (B) các prompt chính,
(C) phiếu khảo sát, (D) bộ dữ liệu đánh giá, (E) danh sách API · Kết quả kiểm tra đạo văn · Phiếu khai báo sử dụng AI
