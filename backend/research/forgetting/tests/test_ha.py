"""Test nghiệm thu phần HÀ VIẾT. Chạy: python -m pytest forgetting/tests/test_ha.py
Đạt hết (không còn FAILED) = làm đúng. KHÔNG sửa file này."""
import math

import numpy as np
import pandas as pd
import pytest

from forgetting.baselines import (LADDER_DAYS, constant_baseline, ladder_half_life, logistic_baseline,
                                  predict_from_half_life)
from forgetting.features import feature_matrix, load_traces, time_split
from forgetting.metrics import auc, log_loss_soft, mae

RAW = pd.DataFrame({
    "p_recall": [1.0, 0.5, 0.0, 1.2, 0.75, 1.0],
    "timestamp": [50, 10, 30, 20, 40, 60],
    "delta": [86400, 43200, 0, 3600, 172800, 864000],
    "user_id": ["u1", "u1", "u2", "u2", "u3", "u3"],
    "lexeme_id": ["a", "b", "c", "d", "e", "f"],
    "history_seen": [3, 2, 1, 4, 5, 2],
    "history_correct": [2, 2, 1, 1, 6, 0],
})


@pytest.fixture
def csv_gz(tmp_path):
    path = tmp_path / "traces.csv.gz"
    RAW.to_csv(path, index=False)
    return path


# ---- features ---------------------------------------------------------------

def test_load_traces_cleans_and_adds_columns(csv_gz):
    df = load_traces(csv_gz, nrows=6)
    # row 3 (delta 0) and row 5 (history_correct 6 > seen 5) are dropped
    assert list(df["lexeme_id"]) == ["a", "b", "d", "f"]
    assert list(df.index) == [0, 1, 2, 3]
    assert df["delta_days"].tolist() == pytest.approx([1.0, 0.5, 1 / 24, 10.0])
    assert df["history_wrong"].tolist() == [1, 0, 3, 2]
    assert df["y"].tolist() == [1.0, 0.5, 1.0, 1.0]  # 1.2 clipped to 1


def test_load_traces_reads_only_nrows(csv_gz):
    assert len(load_traces(csv_gz, nrows=2)) == 2


def test_feature_matrix(csv_gz):
    X = feature_matrix(load_traces(csv_gz, nrows=6))
    assert X.shape == (4, 3) and X.dtype == float
    assert X[0].tolist() == pytest.approx([1.0, math.sqrt(3), math.sqrt(2)])
    assert X[2].tolist() == pytest.approx([1.0, math.sqrt(2), math.sqrt(4)])


def test_time_split(csv_gz):
    df = load_traces(csv_gz, nrows=6)  # timestamps 50, 10, 20, 60
    train, test = time_split(df, test_frac=0.25)
    assert train["timestamp"].tolist() == [10, 20, 50]
    assert test["timestamp"].tolist() == [60]
    assert list(train.index) == [0, 1, 2] and list(test.index) == [0]


# ---- baselines --------------------------------------------------------------

def test_predict_from_half_life():
    p = predict_from_half_life(np.array([0.0, 2.0, 4.0, 1000.0]), np.array([1.0, 2.0, 2.0, 1.0]))
    assert p.tolist() == pytest.approx([1 - 1e-4, 0.5, 0.25, 1e-4])


def test_ladder_half_life():
    df = pd.DataFrame({"history_correct": [0, 2, 3, 20], "history_wrong": [4, 0, 1, 0]})
    assert ladder_half_life(df).tolist() == pytest.approx([LADDER_DAYS[0], LADDER_DAYS[2], LADDER_DAYS[2], LADDER_DAYS[6]])


def test_constant_baseline():
    assert constant_baseline(pd.Series([1.0, 0.5, 0.0]), 2).tolist() == [0.5, 0.5]


def test_logistic_baseline_learns_the_obvious():
    rng = np.random.default_rng(0)
    n = 400
    right = rng.integers(0, 10, n)
    df = pd.DataFrame({"history_correct": right, "history_wrong": 9 - right, "delta_days": rng.uniform(0.1, 5, n)})
    df["y"] = (right >= 5).astype(float)  # mostly right before -> remembered
    p = logistic_baseline(df.iloc[:300], df.iloc[300:])
    assert p.shape == (100,)
    assert ((p >= 0.5) == (df["y"].iloc[300:] >= 0.5)).mean() > 0.9


# ---- metrics ----------------------------------------------------------------

def test_mae():
    assert mae([1.0, 0.0, 0.5], [0.5, 0.0, 1.0]) == pytest.approx(1 / 3)


def test_auc():
    assert auc([1.0, 0.75, 0.0, 0.25], [0.9, 0.8, 0.1, 0.2]) == pytest.approx(1.0)
    assert auc([1.0, 0.0], [0.1, 0.9]) == pytest.approx(0.0)
    assert auc([1.0, 0.9], [0.3, 0.4]) is None


def test_log_loss_soft():
    assert log_loss_soft([1.0], [0.5]) == pytest.approx(math.log(2))
    assert log_loss_soft([0.5, 1.0], [0.5, 1.0]) == pytest.approx((math.log(2) - math.log(1 - 1e-6)) / 2)
    assert log_loss_soft([0.0], [0.0]) == pytest.approx(-math.log(1 - 1e-6))
