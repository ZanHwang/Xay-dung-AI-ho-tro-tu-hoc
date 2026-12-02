# FSRS-6 trên dữ liệu thật Duolingo (Settles & Meeder 2016)

3000000 lượt ôn; so sánh trên 300000 lượt sau cùng theo thời gian (149745 lượt có lượt trước của cùng từ trong dữ liệu).

| Mô hình | Nhóm lượt | n | MAE ↓ | AUC ↑ | log-loss ↓ |
|---|---|---|---|---|---|
| Hằng số (trung bình) | tất cả | 300000 | 0.1750 | 0.5000 | 0.3327 |
| Lịch bậc thang cũ của app | tất cả | 300000 | 0.3143 | 0.5540 | 1.5840 |
| FSRS-6 (tham số mặc định, như app) | tất cả | 300000 | 0.1688 | 0.5551 | 0.5290 |
| Hằng số (trung bình) | có lượt trước trong dữ liệu | 149745 | 0.1703 | 0.5000 | 0.3136 |
| Lịch bậc thang cũ của app | có lượt trước trong dữ liệu | 149745 | 0.1261 | 0.5472 | 0.7040 |
| FSRS-6 (tham số mặc định, như app) | có lượt trước trong dữ liệu | 149745 | 0.1056 | 0.5468 | 0.6129 |

FSRS: tham số mặc định FSRS-6, không học thêm trên dữ liệu này; phiên nhớ hết → Good, còn sai → Again.
Lịch sử trước khi dữ liệu bắt đầu: thay bằng 1 lượt ôn tại (timestamp − delta), Good nếu ≥ nửa số lần đúng.

Thời gian chạy: 43 giây. Hình: hieu-chinh.png
