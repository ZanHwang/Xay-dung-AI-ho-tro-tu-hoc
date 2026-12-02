# Kết quả mô hình quên (dữ liệu Duolingo, Settles & Meeder 2016)

500000 lượt ôn: học trên 450000 lượt đầu, kiểm tra trên 50000 lượt sau (theo thời gian).

| Mô hình | MAE ↓ | AUC ↑ | log-loss ↓ |
|---|---|---|---|
| Hằng số (trung bình) | 0.1720 | 0.5000 | 0.3230 |
| Lịch bậc thang của app | 0.2810 | 0.5567 | 1.3772 |
| Hồi quy logistic | 0.1477 | 0.5915 | 0.3238 |
| Half-life regression (HLR) | 0.1426 | 0.5423 | 0.6085 |

Tham số HLR: bias = 3.8972, sqrt(1+số lần đúng) = 0.2307, sqrt(1+số lần sai) = 0.8070

Thời gian chạy: 19 giây. Hình: hieu-chinh.png, half-life.png
