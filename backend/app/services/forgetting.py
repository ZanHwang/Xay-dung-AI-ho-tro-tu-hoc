"""Forgetting model for reviews (H10, 02/12/2026; method and training:
research/forgetting - half-life regression, Settles & Meeder 2016).

The half-life of a question in the learner's memory is h = 2 ** (theta · x)
days, x = [1, sqrt(1 + times right), sqrt(1 + times wrong)]; the chance to
still recall it after d days is p = 2 ** (-d / h). A question is due again
when p falls to TARGET_RECALL. theta comes from hlr_weights.json (written by
research/forgetting/run_experiment.py) when it is there; until then from
DEFAULT_THETA, set by hand so the intervals stay close to the old ladder
(wrong -> about 1 hour, right once -> about 1 day, right 5 times -> about 2
weeks)."""
import json
import math
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from app.config import settings

FEATURE_NAMES = ["bias", "sqrt(1+số lần đúng)", "sqrt(1+số lần sai)"]
DEFAULT_THETA = (4.94, 3.67, -7.41)
TARGET_RECALL = 0.9
H_MIN_DAYS, H_MAX_DAYS = 15 / (24 * 60), 274.0
MIN_INTERVAL, MAX_INTERVAL = timedelta(hours=1), timedelta(days=60)


@lru_cache(maxsize=1)
def theta() -> tuple[float, ...]:
    """The trained weights if hlr_weights.json is there and fits, else the defaults."""
    path = Path(settings.hlr_weights_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        weights = tuple(float(value) for value in data["theta"])
        if len(weights) == len(FEATURE_NAMES) and all(math.isfinite(w) for w in weights):
            return weights
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return DEFAULT_THETA


def half_life_days(right: int, wrong: int) -> float:
    x = (1.0, math.sqrt(1 + max(right, 0)), math.sqrt(1 + max(wrong, 0)))
    exponent = sum(w * v for w, v in zip(theta(), x))
    return min(max(2.0 ** max(min(exponent, 60.0), -60.0), H_MIN_DAYS), H_MAX_DAYS)


def recall(right: int, wrong: int, days_since: float) -> float:
    """Chance to recall the question now, days_since its last answer."""
    return 2.0 ** (-max(days_since, 0.0) / half_life_days(right, wrong))


def review_interval(right: int, wrong: int) -> timedelta:
    """Time until recall falls to TARGET_RECALL."""
    days = half_life_days(right, wrong) * math.log2(1 / TARGET_RECALL)
    return min(max(timedelta(days=days), MIN_INTERVAL), MAX_INTERVAL)
