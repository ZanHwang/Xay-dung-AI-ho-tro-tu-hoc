"""Train and compare the forgetting models.

    python -m forgetting.run_experiment --data forgetting/data/<file>.csv.gz --nrows 500000

Models: constant (mean), the app's fixed ladder, logistic regression, HLR.
Train on the earliest 90% of the traces (by time), test on the last 10%.
Writes forgetting/results/: ket-qua.md, ket-qua.csv, hieu-chinh.png
(predicted vs observed recall), half-life.png, hlr_weights.json (used by
the app and by simulate.py). No API call, no cost.
"""
import argparse
import csv
import json
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from common.env import RESEARCH_DIR  # noqa: E402
from forgetting.baselines import constant_baseline, ladder_half_life, logistic_baseline, predict_from_half_life  # noqa: E402
from forgetting.features import FEATURE_NAMES, feature_matrix, load_traces, time_split  # noqa: E402
from forgetting.hlr import fit_hlr, predict_hlr  # noqa: E402
from forgetting.metrics import auc, log_loss_soft, mae  # noqa: E402

RESULTS = RESEARCH_DIR / "forgetting" / "results"


def calibration(y, p, bins: int = 10):
    """Mean predicted and mean observed recall in `bins` equal-width bins of p."""
    edges = np.linspace(0, 1, bins + 1)
    index = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    xs, ys = [], []
    for b in range(bins):
        mask = index == b
        if mask.sum() >= 30:
            xs.append(float(p[mask].mean()))
            ys.append(float(np.asarray(y)[mask].mean()))
    return xs, ys


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="đường dẫn file .csv.gz của Duolingo")
    parser.add_argument("--nrows", type=int, default=500_000)
    parser.add_argument("--wrong-not-positive", action="store_true",
                        help="ép hệ số 'số lần sai' <= 0 (sai nhiều không làm nhớ lâu hơn)")
    args = parser.parse_args()
    started = time.perf_counter()
    df = load_traces(args.data, args.nrows)
    train, test = time_split(df)
    print(f"{len(df)} dòng: học {len(train)}, kiểm tra {len(test)}")
    X_train, X_test = feature_matrix(train), feature_matrix(test)
    bounds = [None, None, 0.0] if args.wrong_not_positive else None
    theta = fit_hlr(X_train, train["delta_days"], train["y"], max_theta=bounds)
    p_hlr, h_hlr = predict_hlr(theta, X_test, test["delta_days"])
    predictions = {
        "Hằng số (trung bình)": constant_baseline(train["y"], len(test)),
        "Lịch bậc thang của app": predict_from_half_life(test["delta_days"], ladder_half_life(test)),
        "Hồi quy logistic": logistic_baseline(train, test),
        "Half-life regression (HLR)": p_hlr,
    }
    rows = []
    for name, p in predictions.items():
        a = auc(test["y"], p)
        rows.append({"mô hình": name, "MAE": mae(test["y"], p), "AUC": a if a is not None else float("nan"),
                     "log-loss": log_loss_soft(test["y"], p)})
    RESULTS.mkdir(parents=True, exist_ok=True)
    with (RESULTS / "ket-qua.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    plt.figure(figsize=(5.5, 5))
    plt.plot([0, 1], [0, 1], "k--", linewidth=1, label="dự đoán hoàn hảo")
    for name in ("Lịch bậc thang của app", "Hồi quy logistic", "Half-life regression (HLR)"):
        xs, ys = calibration(test["y"].to_numpy(), predictions[name])
        plt.plot(xs, ys, marker="o", label=name)
    plt.xlabel("Khả năng nhớ dự đoán")
    plt.ylabel("Tỉ lệ nhớ thực tế")
    plt.legend()
    plt.tight_layout()
    plt.savefig(RESULTS / "hieu-chinh.png", dpi=150)
    plt.close()

    plt.figure(figsize=(6, 4))
    plt.hist(np.log2(h_hlr * 24), bins=40)
    plt.xlabel("log2(half-life tính bằng giờ)")
    plt.ylabel("Số lượt")
    plt.tight_layout()
    plt.savefig(RESULTS / "half-life.png", dpi=150)
    plt.close()

    (RESULTS / "hlr_weights.json").write_text(json.dumps({
        "feature_names": FEATURE_NAMES, "theta": [float(t) for t in theta],
        "rows": len(df), "train": len(train), "test": len(test),
        "wrong_not_positive": bool(args.wrong_not_positive),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Kết quả mô hình quên (dữ liệu Duolingo, Settles & Meeder 2016)", "",
             f"{len(df)} lượt ôn: học trên {len(train)} lượt đầu, kiểm tra trên {len(test)} lượt sau (theo thời gian).", "",
             "| Mô hình | MAE ↓ | AUC ↑ | log-loss ↓ |", "|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['mô hình']} | {row['MAE']:.4f} | {row['AUC']:.4f} | {row['log-loss']:.4f} |")
    lines += ["", "Ràng buộc: hệ số số lần sai ≤ 0" if args.wrong_not_positive else "Ràng buộc: không",
              "", "Tham số HLR: " + ", ".join(f"{n} = {t:.4f}" for n, t in zip(FEATURE_NAMES, theta)),
              "", f"Thời gian chạy: {time.perf_counter() - started:.0f} giây. Hình: hieu-chinh.png, half-life.png"]
    (RESULTS / "ket-qua.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
