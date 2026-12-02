"""The models HLR is compared with.

Every model gives, for each trace, a predicted recall probability p in (0, 1).
A memory with half-life h days is recalled after delta days with
probability p = 2 ** (-delta / h): at delta = h it is 50%.
"""
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from forgetting.features import feature_matrix

# The app's fixed review ladder (backend/app/services/quiz_service.py
# REVIEW_SCHEDULE): 1 hour, 4 hours, 1, 3, 7, 14, 30 days.
LADDER_DAYS = [1 / 24, 4 / 24, 1, 3, 7, 14, 30]
P_MIN, P_MAX = 1e-4, 1 - 1e-4


def predict_from_half_life(delta_days, half_life) -> np.ndarray:
    """HÀ VIẾT. p = 2 ** (-delta_days / half_life), clipped to [P_MIN, P_MAX].
    Works element by element on numpy arrays (or pandas Series)."""
    p = np.power(2.0, -np.asarray(delta_days, dtype=float) / np.asarray(half_life, dtype=float))
    return np.clip(p, P_MIN, P_MAX)


def ladder_half_life(df: pd.DataFrame) -> np.ndarray:
    """HÀ VIẾT. What the app's ladder assumes: a word at stage s is
    remembered for LADDER_DAYS[s] days. Stage = history_correct - history_wrong,
    clipped to [0, 6] (each right answer goes up one step, each wrong one
    down; the app actually drops to 0 on a wrong answer, but the data only
    has totals). Return LADDER_DAYS[stage] for every row (numpy array)."""
    stage = np.clip(df["history_correct"].to_numpy() - df["history_wrong"].to_numpy(), 0, len(LADDER_DAYS) - 1)
    return np.asarray(LADDER_DAYS)[stage.astype(int)]


def constant_baseline(train_y, n: int) -> np.ndarray:
    """HÀ VIẾT. Predict the mean of train_y for all n test rows."""
    return np.full(n, float(np.mean(train_y)))


def logistic_baseline(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """HÀ VIẾT. Logistic regression (sklearn LogisticRegression(max_iter=1000)).
    Inputs: feature_matrix(df) plus one more column log(1 + delta_days)
    (np.log1p). Target: 1 when y >= 0.5 else 0. Fit on train, return the
    predicted probability of class 1 for test (predict_proba(...)[:, 1])."""
    def inputs(df):
        return np.column_stack([feature_matrix(df), np.log1p(df["delta_days"].to_numpy())])

    model = LogisticRegression(max_iter=1000)
    model.fit(inputs(train), (train["y"].to_numpy() >= 0.5).astype(int))
    return model.predict_proba(inputs(test))[:, 1]
