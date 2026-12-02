"""How well FSRS-6 (the app's review scheduler since G 5.2) predicts recall on
real data: the Duolingo traces (Settles & Meeder 2016).

    python -m forgetting.eval_fsrs --data forgetting/data/<file>.csv.gz --nrows 3000000

Each row is one practice session of a word by a learner: when (timestamp),
how long since the word was last practised (delta), and the share of the
session's exercises where it was recalled (p_recall = y). For every word of
every learner the sessions are replayed through FSRS in time order, with the
same settings as the app (default parameters, no minute steps, no fuzzing):
a session recalled every time -> Good, otherwise -> Again. Before a session
FSRS predicts the chance to recall the word after `delta`; that prediction is
compared with y.

What came before the data starts has no times: only the totals
history_seen / history_correct of a word's first session in the data. That
history is stood for by one review at (timestamp - delta), Good when at least
half of it was right. Rows that have this stand-in only are reported apart.

Compared on the same rows (the last 10% by time): the mean of the first 90%
(constant) and the app's old fixed ladder. Writes forgetting/results/fsrs/:
ket-qua.md, ket-qua.csv, hieu-chinh.png. No API call, no cost.
"""
import argparse
import csv
import time
from datetime import datetime, timedelta, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from fsrs import Card, Rating, Scheduler  # noqa: E402

from common.env import RESEARCH_DIR  # noqa: E402
from forgetting.baselines import P_MAX, P_MIN, constant_baseline, ladder_half_life, predict_from_half_life  # noqa: E402
from forgetting.features import load_traces  # noqa: E402
from forgetting.metrics import auc, log_loss_soft, mae  # noqa: E402

RESULTS = RESEARCH_DIR / "forgetting" / "results" / "fsrs"

# The app's settings (backend/app/services/forgetting.py)
SCHEDULER = Scheduler(desired_retention=0.9, learning_steps=(), relearning_steps=(),
                      maximum_interval=36500, enable_fuzzing=False)
DECAY = -SCHEDULER.parameters[20]
FACTOR = 0.9 ** (1 / DECAY) - 1


def recall(stability: float, days: float) -> float:
    """FSRS-6 forgetting curve, time in fractions of a day (as in the app)."""
    return (1 + FACTOR * max(days, 0.0) / stability) ** DECAY


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _when(seconds: float) -> datetime:
    # not datetime.fromtimestamp: on Windows it fails before 1970
    return EPOCH + timedelta(seconds=float(seconds))


def predict_fsrs(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """FSRS's predicted recall for every row of `df` (index order), and
    whether the row had an earlier session of the same word in the data
    (False = only the stand-in for the history before the data)."""
    p = np.empty(len(df))
    seen_before = np.zeros(len(df), dtype=bool)
    ordered = df.sort_values(["user_id", "lexeme_id", "timestamp"], kind="mergesort")
    columns = [ordered[c].to_numpy() for c in ("user_id", "lexeme_id", "timestamp", "delta",
                                                "history_seen", "history_correct",
                                                "session_seen", "session_correct")]
    key, card = None, None
    for i, (user, word, ts, delta, h_seen, h_right, s_seen, s_right) in zip(ordered.index, zip(*columns)):
        if (user, word) != key:
            key = (user, word)
            seed = Rating.Good if h_right * 2 >= h_seen else Rating.Again
            card, _ = SCHEDULER.review_card(Card(card_id=1), seed, review_datetime=_when(ts - delta))
        else:
            seen_before[i] = True
        p[i] = recall(card.stability, delta / 86400)
        rating = Rating.Good if s_right >= s_seen else Rating.Again
        card, _ = SCHEDULER.review_card(card, rating, review_datetime=_when(ts))
    return np.clip(p, P_MIN, P_MAX), seen_before


def calibration(y, p, bins: int = 10):
    edges = np.linspace(0, 1, bins + 1)
    index = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    xs, ys = [], []
    for b in range(bins):
        mask = index == b
        if mask.sum() >= 30:
            xs.append(float(p[mask].mean()))
            ys.append(float(np.asarray(y)[mask].mean()))
    return xs, ys


def scores(y, p) -> dict:
    a = auc(y, p)
    return {"MAE": mae(y, p), "AUC": a if a is not None else float("nan"), "log-loss": log_loss_soft(y, p)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="đường dẫn file .csv.gz của Duolingo")
    parser.add_argument("--nrows", type=int, default=3_000_000)
    args = parser.parse_args()
    started = time.perf_counter()
    df = load_traces(args.data, args.nrows)
    p_fsrs, seen_before = predict_fsrs(df)
    df["p_fsrs"], df["seen_before"] = p_fsrs, seen_before
    ordered = df.sort_values("timestamp", kind="mergesort")
    cut = int(len(ordered) * 0.9)
    train, test = ordered.iloc[:cut], ordered.iloc[cut:]
    y = test["y"].to_numpy()
    predictions = {
        "Hằng số (trung bình)": constant_baseline(train["y"], len(test)),
        "Lịch bậc thang cũ của app": predict_from_half_life(test["delta_days"], ladder_half_life(test)),
        "FSRS-6 (tham số mặc định, như app)": test["p_fsrs"].to_numpy(),
    }
    rows = [{"mô hình": name, "nhóm lượt": "tất cả", "n": len(test), **scores(y, p)} for name, p in predictions.items()]
    known = test["seen_before"].to_numpy()
    for name, p in predictions.items():
        if known.any():
            rows.append({"mô hình": name, "nhóm lượt": "có lượt trước trong dữ liệu", "n": int(known.sum()),
                         **scores(y[known], p[known])})

    RESULTS.mkdir(parents=True, exist_ok=True)
    with (RESULTS / "ket-qua.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    plt.figure(figsize=(5.5, 5))
    plt.plot([0, 1], [0, 1], "k--", linewidth=1, label="dự đoán hoàn hảo")
    for name in ("Lịch bậc thang cũ của app", "FSRS-6 (tham số mặc định, như app)"):
        xs, ys = calibration(y, predictions[name])
        plt.plot(xs, ys, marker="o", label=name)
    plt.xlabel("Khả năng nhớ dự đoán")
    plt.ylabel("Tỉ lệ nhớ thực tế")
    plt.legend()
    plt.tight_layout()
    plt.savefig(RESULTS / "hieu-chinh.png", dpi=150)
    plt.close()

    lines = ["# FSRS-6 trên dữ liệu thật Duolingo (Settles & Meeder 2016)", "",
             f"{len(df)} lượt ôn; so sánh trên {len(test)} lượt sau cùng theo thời gian "
             f"({int(known.sum())} lượt có lượt trước của cùng từ trong dữ liệu).", "",
             "| Mô hình | Nhóm lượt | n | MAE ↓ | AUC ↑ | log-loss ↓ |", "|---|---|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['mô hình']} | {row['nhóm lượt']} | {row['n']} | {row['MAE']:.4f} | "
                     f"{row['AUC']:.4f} | {row['log-loss']:.4f} |")
    lines += ["", "FSRS: tham số mặc định FSRS-6, không học thêm trên dữ liệu này; phiên nhớ hết → Good, còn sai → Again.",
              "Lịch sử trước khi dữ liệu bắt đầu: thay bằng 1 lượt ôn tại (timestamp − delta), Good nếu ≥ nửa số lần đúng.",
              "", f"Thời gian chạy: {time.perf_counter() - started:.0f} giây. Hình: hieu-chinh.png"]
    (RESULTS / "ket-qua.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
