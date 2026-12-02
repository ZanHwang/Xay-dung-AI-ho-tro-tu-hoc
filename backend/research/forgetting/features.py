"""Load the Duolingo learning traces and build the model inputs.

Data: Settles & Meeder (2016), "A Trainable Spaced Repetition Model for
Language Learning" (ACL). 13 million rows; we use the first `nrows`.
Columns used (from the dataset's README):
  p_recall        share of this session's exercises where the word was recalled (0..1)
  timestamp       UNIX time of the session
  delta           seconds since the word was last practised
  history_seen    times the word was seen before this session
  history_correct times it was recalled correctly before this session
"""
import numpy as np
import pandas as pd

FEATURE_NAMES = ["bias", "sqrt(1+số lần đúng)", "sqrt(1+số lần sai)"]


def load_traces(path, nrows: int = 500_000) -> pd.DataFrame:
    """HÀ VIẾT. Read the first `nrows` rows of the CSV (pandas reads .csv.gz
    directly) and return a cleaned table:
    1. keep rows with delta > 0 and history_correct <= history_seen;
    2. add columns
         delta_days    = delta / 86400
         history_wrong = history_seen - history_correct
         y             = p_recall clipped to [0, 1]
    3. reset the index (0, 1, 2, ...).
    """
    df = pd.read_csv(path, nrows=nrows)
    df = df[(df["delta"] > 0) & (df["history_correct"] <= df["history_seen"])].copy()
    df["delta_days"] = df["delta"] / 86400
    df["history_wrong"] = df["history_seen"] - df["history_correct"]
    df["y"] = df["p_recall"].clip(0, 1)
    return df.reset_index(drop=True)


def feature_matrix(df: pd.DataFrame) -> np.ndarray:
    """HÀ VIẾT. One row per trace, 3 float columns in this order:
    [1.0, sqrt(1 + history_correct), sqrt(1 + history_wrong)]  (FEATURE_NAMES)."""
    return np.column_stack([
        np.ones(len(df)),
        np.sqrt(1 + df["history_correct"].to_numpy(dtype=float)),
        np.sqrt(1 + df["history_wrong"].to_numpy(dtype=float)),
    ])


def time_split(df: pd.DataFrame, test_frac: float = 0.1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """HÀ VIẾT. Train on the past, test on the future: sort by timestamp
    (stable sort: df.sort_values("timestamp", kind="mergesort")), the first
    int(len * (1 - test_frac)) rows are train, the rest test. Both with
    reset index."""
    ordered = df.sort_values("timestamp", kind="mergesort")
    cut = int(len(ordered) * (1 - test_frac))
    return ordered.iloc[:cut].reset_index(drop=True), ordered.iloc[cut:].reset_index(drop=True)
