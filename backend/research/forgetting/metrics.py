"""How close the predicted recall p is to the observed y (= p_recall)."""
import numpy as np
from sklearn.metrics import roc_auc_score

EPS = 1e-6


def mae(y, p) -> float:
    """HÀ VIẾT. Mean absolute error: mean of |y - p|."""
    return float(np.mean(np.abs(np.asarray(y, dtype=float) - np.asarray(p, dtype=float))))


def auc(y, p) -> float | None:
    """HÀ VIẾT. Area under the ROC curve (sklearn roc_auc_score), the label
    being 1 when y >= 0.5 else 0. None when the labels are all the same
    (AUC is then undefined)."""
    labels = (np.asarray(y, dtype=float) >= 0.5).astype(int)
    if labels.min() == labels.max():
        return None
    return float(roc_auc_score(labels, p))


def log_loss_soft(y, p) -> float:
    """HÀ VIẾT. Cross-entropy with a soft target y in [0, 1]:
    mean of -(y * ln p + (1 - y) * ln(1 - p)), p first clipped to [EPS, 1 - EPS]."""
    y = np.asarray(y, dtype=float)
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return float(np.mean(-(y * np.log(p) + (1 - y) * np.log(1 - p))))
