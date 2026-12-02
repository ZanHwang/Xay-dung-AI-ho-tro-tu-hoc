# Sườn báo cáo đồ án — XÂY DỰNG HỆ THỐNG AI HỖ TRỢ TỰ HỌC

Chốt ngày 02/12/2026. Từ 02/12/2026 Hoàng làm toàn bộ (code, đo, viết); Claude hỗ trợ chạy đo, tổng hợp số liệu, góp ý.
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
| 1.1 | Bài toán tự học, vai trò của phản hồi khi chữa bài; kết quả khảo sát nhu cầu người dùng | Hoàng |
| 1.2 | Khảo sát giải pháp hiện có (ChatGPT, Khanmigo, Photomath, Gradescope, Azota), bảng so sánh, khoảng trống | Hoàng |
| 1.3 | Mô hình ngôn ngữ lớn: prompt, đầu ra có cấu trúc, ảo giác | Hoàng |
| 1.4 | RAG: embedding, cơ sở dữ liệu vector, BM25, tìm kiếm lai, xếp hạng lại | Hoàng |
| 1.5 | Mô hình thị giác, OCR chữ viết tay; chấm bài tự động bằng LLM; con người trong vòng lặp (người học xác nhận bản đọc); độ tin cậy của kết luận AI | Hoàng |
| 1.6 | Ôn tập giãn cách, đường cong quên, thuật toán xếp lịch ôn FSRS (độ ổn định, độ khó, khả năng nhớ), knowledge tracing | Hoàng |
| 1.7 | Các chỉ số đánh giá dùng trong đồ án (mở đầu 2–3 câu: Hoàng) | |
| 1.7.1 | Chỉ số tìm kiếm: hit@k, MRR (công thức, ví dụ tính tay) | Hoàng |
| 1.7.2 | Chỉ số chấm bài và đọc ảnh: độ khớp đúng/sai với người chấm, tỉ lệ câu bị giữ lại, độ khớp theo mức chắc chắn; sai số chữ số, tỉ lệ chữ bị sót | Hoàng |
| 1.7.3 | Chỉ số lịch ôn (chốt theo cách đo M11) và khảo sát: thang SUS (cách tính điểm 0–100) | Hoàng |
| 1.8 | Kết luận chương | Hoàng |
## CHƯƠNG 2. PHÂN TÍCH VÀ THIẾT KẾ HỆ THỐNG (12–15 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 2.1 | Yêu cầu chức năng: use case tổng quát và từng nhóm | Hoàng |
| 2.2 | Yêu cầu phi chức năng: bảo mật, thời gian phản hồi, chi phí, hạ tầng miễn phí | Hoàng |
| 2.3 | Kiến trúc tổng thể: Cloudflare Workers, FastAPI/Render, Neon, Qdrant, R2, OpenAI | Hoàng |
| 2.4 | Thiết kế cơ sở dữ liệu (ERD) | Hoàng |
| 2.5 | Thiết kế các luồng xử lý chính (mỗi luồng: 1 sơ đồ tuần tự + 1 đoạn giải thích) | |
| 2.5.1 | Luồng xử lý tài liệu: tải lên → trích chữ/OCR → chia đoạn → embedding → Qdrant | Hoàng |
| 2.5.2 | Luồng hỏi đáp RAG (Gia sư AI, Đọc tài liệu) | Hoàng |
| 2.5.3 | Luồng chấm bài thi qua ảnh (nộp → chấm nền → đọc ảnh → tách câu → chấm → trả kết quả) | Hoàng |
| 2.5.4 | Luồng sinh quiz và AI kiểm duyệt | Hoàng |
| 2.5.5 | Luồng ôn câu đến hạn (làm quiz → cập nhật lịch ôn) | Hoàng |
| 2.6 | Thiết kế giao diện | Hoàng |
| 2.7 | Kết luận chương | Hoàng |

## CHƯƠNG 3. XÂY DỰNG HỆ THỐNG VÀ CÁC KỸ THUẬT AI (20–25 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 3.1 | Công nghệ và môi trường phát triển | Hoàng |
| 3.2 | Xử lý tài liệu và RAG: quy trình ban đầu → tìm kiếm lai BM25 + vector (gộp RRF, bỏ từ phổ biến), xếp hạng lại bằng LLM (bật/tắt theo số đo); chọn thông số theo số đo | Hoàng |
| 3.3 | Gia sư AI và Đọc tài liệu | Hoàng |
| 3.4 | Sinh quiz và AI kiểm duyệt | Hoàng |
| 3.5 | Ôn tập và cá nhân hoá: lịch cố định → FSRS-6 (tham số mặc định, tính từ lịch sử làm bài và thời điểm làm; không đổi CSDL); mức nắm chủ đề; lỗi hay gặp từ chấm bài → gợi ý ôn, tạo quiz | Hoàng |
| 3.6 | Chấm bài đáng tin cậy (mục dài nhất): thách thức (lỗi đo được thật) · quy trình · người học xem/sửa bản đọc (đọc ảnh 1 lần, "Nhờ AI sửa") · cơ chế tin cậy (bằng chứng, giữ lại câu nghi đọc sai thay vì chấm sai, kiểm phép tính, SymPy, mức chắc chắn từ tín hiệu kiểm chứng) · đề nhiều phần · kết luận đúng/sai thay cho điểm · hai kiểu nộp bài · chấm nền · tối ưu chi phí (đọc mini trước, lưu đáp án dùng chung) | Hoàng |
| 3.7 | Tài khoản, bảo mật, triển khai | Hoàng |
| 3.8 | Kết luận chương | Hoàng |
## CHƯƠNG 4. THỰC NGHIỆM VÀ ĐÁNH GIÁ (15–20 trang)
| Mục | Nội dung | Người viết |
|---|---|---|
| 4.1 | Phương pháp đánh giá chung, các bộ dữ liệu | Hoàng |
| 4.2 | Kiểm thử phần mềm (số test, độ phủ code, bộ bấm thử giao diện) | Hoàng |
| 4.3 | RAG: so sánh các phương án (vector, BM25, lai, bỏ từ phổ biến, xếp hạng lại; hit@k, MRR) | Hoàng |
| 4.4 | Chất lượng câu trả lời của Gia sư AI | Hoàng |
| 4.5 | Sinh quiz: bộ kiểm duyệt bắt được / loại nhầm, vị trí đáp án | Hoàng |
| 4.6 | Lịch ôn FSRS (cách đo M11: chờ chốt); mức nắm chủ đề; cá nhân hoá lỗi hay gặp (kịch bản người học giả) | Hoàng |
| 4.7 | Chấm bài: mốc, trước/sau từng cải tiến, so sánh cấu hình (đọc mini/4o, ghép bằng mini), bảng độ khớp theo mức chắc chắn, câu bị giữ lại, hiệu quả bước xem bản đọc, bộ nhớ đệm đáp án | Hoàng |
| 4.8 | Chất lượng OCR tài liệu | Hoàng |
| 4.9 | Hiệu năng và chi phí vận hành | Hoàng |
| 4.10 | Khảo sát người dùng sau khi dùng thử (SUS) | Hoàng |
| 4.11 | Thảo luận và hạn chế (Hoàng ghép, viết đoạn tổng kết) | |
| 4.11.1 | Hạn chế của RAG, Gia sư AI, chi phí | Hoàng |
| 4.11.2 | Hạn chế của chấm bài và đọc ảnh | Hoàng |
| 4.11.3 | Hạn chế của lịch ôn FSRS (tham số mặc định, chưa tối ưu trên dữ liệu của app), sinh quiz, khảo sát | Hoàng |
## KẾT LUẬN (2–3 trang) — Hoàng
Kết quả đạt được · Hạn chế · Hướng phát triển

## Phần cuối
Tài liệu tham khảo (5–10 bài báo khoa học + trang web) · Phụ lục: (A) hướng dẫn cài đặt, (B) các prompt chính,
(C) phiếu khảo sát, (D) bộ dữ liệu đánh giá, (E) danh sách API · Kết quả kiểm tra đạo văn · Phiếu khai báo sử dụng AI
