# Kết quả mô hình quên (dữ liệu Duolingo, Settles & Meeder 2016)

500000 lượt ôn: học trên 450000 lượt đầu, kiểm tra trên 50000 lượt sau (theo thời gian).

| Mô hình | MAE ↓ | AUC ↑ | log-loss ↓ |
|---|---|---|---|
| Hằng số (trung bình) | 0.1720 | 0.5000 | 0.3230 |
| Lịch bậc thang của app | 0.2810 | 0.5567 | 1.3772 |
| Hồi quy logistic | 0.1477 | 0.5915 | 0.3238 |
| Half-life regression (HLR) | 0.1425 | 0.5481 | 0.6061 |

Ràng buộc: hệ số số lần sai ≤ 0

Tham số HLR: bias = 4.0686, sqrt(1+số lần đúng) = 0.5980, sqrt(1+số lần sai) = -0.0972

Thời gian chạy: 17 giây. Hình: hieu-chinh.png, half-life.png
