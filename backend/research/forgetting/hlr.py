"""Half-life regression (Settles & Meeder, 2016).

The half-life of a memory is h = 2 ** (theta · x) days, x the features of
forgetting.features.feature_matrix; the recall probability after delta days
is p = 2 ** (-delta / h). theta is learned by minimising, over the
training traces,
    (p - y)^2 + ALPHA * (log2 h - log2 h_obs)^2 + L2 * |theta|^2
where h_obs = -delta / log2(y) is the half-life the observation implies.
Full-batch Adam; a few seconds on 500 000 rows.
"""
import numpy as np

H_MIN, H_MAX = 15 / (24 * 60), 274.0  # 15 minutes .. 9 months, as in the paper
ALPHA = 0.01
L2 = 0.1
LN2 = np.log(2.0)


def predict_hlr(theta: np.ndarray, X: np.ndarray, delta_days) -> tuple[np.ndarray, np.ndarray]:
    """(p, h): predicted recall probability and half-life (days) per row."""
    h = np.clip(np.power(2.0, X @ theta), H_MIN, H_MAX)
    p = np.clip(np.power(2.0, -np.asarray(delta_days, dtype=float) / h), 1e-4, 1 - 1e-4)
    return p, h


def fit_hlr(X: np.ndarray, delta_days, y, epochs: int = 400, lr: float = 0.05,
            alpha: float = ALPHA, l2: float = L2, max_theta=None) -> np.ndarray:
    """max_theta: optional upper bound per weight (None = free), applied after
    every step (projected Adam). G 5.2: [None, None, 0.0] keeps "more wrong
    answers" from ever lengthening the half-life."""
    delta = np.asarray(delta_days, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(y)
    log2_h_obs = np.log2(np.clip(-delta / np.log2(np.clip(y, 1e-4, 1 - 1e-4)), H_MIN, H_MAX))
    theta = np.zeros(X.shape[1])
    m, v = np.zeros_like(theta), np.zeros_like(theta)
    for step in range(1, epochs + 1):
        z = X @ theta
        inside = (z > np.log2(H_MIN)) & (z < np.log2(H_MAX))  # no gradient where h is clipped
        h = np.power(2.0, np.clip(z, np.log2(H_MIN), np.log2(H_MAX)))
        p = np.power(2.0, -delta / h)
        dp_dz = p * LN2 * LN2 * delta / h
        dz = (2 * (p - y) * dp_dz + 2 * alpha * (np.log2(h) - log2_h_obs)) * inside
        grad = X.T @ dz / n + 2 * l2 * theta / n
        m = 0.9 * m + 0.1 * grad
        v = 0.999 * v + 0.001 * grad * grad
        theta -= lr * (m / (1 - 0.9 ** step)) / (np.sqrt(v / (1 - 0.999 ** step)) + 1e-8)
        if max_theta is not None:
            for i, bound in enumerate(max_theta):
                if bound is not None and theta[i] > bound:
                    theta[i] = bound
    return theta
