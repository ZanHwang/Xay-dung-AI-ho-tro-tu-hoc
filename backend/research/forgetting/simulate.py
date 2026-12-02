"""Simulated learners: the app's fixed ladder vs reviews planned by HLR.

    python -m forgetting.simulate --days 60 --items 300

The trained HLR (results/hlr_weights.json) plays "true memory", each word
getting its own random difficulty the planner does not know. Two planners:
- ladder: the app's REVIEW_SCHEDULE (right → next step, wrong → back to 1 hour);
- HLR: review when the predicted recall falls to a target (0.9 or 0.8):
  next interval = h * log2(1 / target) days.
At each review the learner recalls with the true probability. We count the
reviews and the average true recall over the period (measured every day).
Writes forgetting/results/mo-phong.md. No API call, no cost.
"""
import argparse
import json

import numpy as np

from common.env import RESEARCH_DIR
from forgetting.baselines import LADDER_DAYS
from forgetting.hlr import H_MAX, H_MIN

RESULTS = RESEARCH_DIR / "forgetting" / "results"


def half_life(theta, right: int, wrong: int, offset: float = 0.0) -> float:
    z = theta[0] + theta[1] * np.sqrt(1 + right) + theta[2] * np.sqrt(1 + wrong) + offset
    return float(np.clip(2.0 ** z, H_MIN, H_MAX))


def run(theta, planner: str, target: float, days: int, items: int, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    offsets = rng.normal(0.0, 1.0, items)  # word difficulty, unknown to the planner
    reviews = 0
    recall_sum, samples = 0.0, 0
    for item in range(items):
        right, wrong, stage = 1, 0, 0  # first learned at day 0
        last, t = 0.0, 0.0
        schedule = []
        while True:
            if planner == "ladder":
                t = last + LADDER_DAYS[stage]
            else:
                t = last + half_life(theta, right, wrong) * np.log2(1 / target)
            if t > days:
                break
            true_h = half_life(theta, right, wrong, offsets[item])
            recalled = rng.random() < 2.0 ** (-(t - last) / true_h)
            schedule.append((last, true_h))
            reviews += 1
            right, wrong = (right + 1, wrong) if recalled else (right, wrong + 1)
            stage = min(stage + 1, len(LADDER_DAYS) - 1) if recalled else 0
            last = t
        schedule.append((last, half_life(theta, right, wrong, offsets[item])))
        # true recall at noon of every day, from the memory state at that time
        for day in range(1, days + 1):
            now = day - 0.5
            start, true_h = max((s for s in schedule if s[0] <= now), key=lambda s: s[0])
            recall_sum += 2.0 ** (-(now - start) / true_h)
            samples += 1
    return {"reviews_per_item": reviews / items, "mean_recall": recall_sum / samples}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--items", type=int, default=300)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    weights = json.loads((RESULTS / "hlr_weights.json").read_text(encoding="utf-8"))
    theta = np.array(weights["theta"])
    rows = [("Lịch bậc thang của app", run(theta, "ladder", 0, args.days, args.items, args.seed))]
    for target in (0.9, 0.8):
        rows.append((f"HLR, ôn khi khả năng nhớ còn {target:.0%}", run(theta, "hlr", target, args.days, args.items, args.seed)))
    lines = [f"# Mô phỏng {args.items} từ trong {args.days} ngày", "",
             "| Cách lên lịch | Số lượt ôn / từ ↓ | Khả năng nhớ trung bình ↑ |", "|---|---|---|"]
    for name, data in rows:
        lines.append(f"| {name} | {data['reviews_per_item']:.1f} | {data['mean_recall']:.1%} |")
    lines += ["", "Trí nhớ \"thật\" là HLR đã học cộng độ khó ngẫu nhiên của từng từ (người lên lịch không biết)."]
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "mo-phong.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
