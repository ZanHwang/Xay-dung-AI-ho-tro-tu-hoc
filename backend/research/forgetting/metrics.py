"""How close the predicted recall p is to the observed y (= p_recall)."""
import numpy as np
from sklearn.metrics import roc_auc_score

EPS = 1e-6


def mae(y, p) -> float:
    """HÀ VIẾT. Mean absolute error: mean of |y - p|."""
    # TODO(HÀ): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
    raise NotImplementedError("HÀ viết: mae")


def auc(y, p) -> float | None:
    """HÀ VIẾT. Area under the ROC curve (sklearn roc_auc_score), the label
    being 1 when y >= 0.5 else 0. None when the labels are all the same
    (AUC is then undefined)."""
    # TODO(HÀ): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
    raise NotImplementedError("HÀ viết: auc")


def log_loss_soft(y, p) -> float:
    """HÀ VIẾT. Cross-entropy with a soft target y in [0, 1]:
    mean of -(y * ln p + (1 - y) * ln(1 - p)), p first clipped to [EPS, 1 - EPS]."""
    # TODO(HÀ): viết phần thân hàm theo docstring ở trên, rồi xoá dòng raise bên dưới.
    raise NotImplementedError("HÀ viết: log_loss_soft")
