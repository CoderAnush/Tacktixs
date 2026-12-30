"""Recalibration of the blunder probability against what players actually did.

The raw estimate (practical.blunder_probability) ranks risky positions well but its scale drifts
with rating (see README.md: it over-predicts, more so for stronger players). A logistic map from
the raw estimate z = logit(p) and the mover's rating r = (elo - 1500) / 500 fixes the scale:

    calibrated = sigmoid(c0 + c1 * z + c2 * r + c3 * z * r)

The four coefficients are fitted by maximum likelihood on held-out positions with engine labels.
"""
from __future__ import annotations

import numpy as np

EPS = 1e-4


def features(pred: np.ndarray, elo: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(pred, float), EPS, 1 - EPS)
    z = np.log(p / (1 - p))
    r = (np.asarray(elo, float) - 1500.0) / 500.0
    return np.column_stack([np.ones_like(z), z, r, z * r])


def fit(pred: np.ndarray, elo: np.ndarray, outcome: np.ndarray, ridge: float = 1e-6,
        iterations: int = 50) -> np.ndarray:
    """Logistic regression by Newton steps; starts from the identity map."""
    x = features(pred, elo)
    y = np.asarray(outcome, float)
    w = np.array([0.0, 1.0, 0.0, 0.0])
    for _ in range(iterations):
        p = 1 / (1 + np.exp(-x @ w))
        gradient = x.T @ (p - y) + ridge * w
        hessian = (x * (p * (1 - p))[:, None]).T @ x + ridge * np.eye(4)
        step = np.linalg.solve(hessian, gradient)
        w = w - step
        if np.max(np.abs(step)) < 1e-9:
            break
    return w


def apply(coefficients: np.ndarray, pred: np.ndarray, elo: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-features(pred, elo) @ np.asarray(coefficients, float)))


def as_function(coefficients):
    """The map as a function of (raw chance, mover rating), for Assessor(blunder_map=...)."""
    coefficients = np.asarray(coefficients, float)
    return lambda chance, elo: float(apply(coefficients, np.array([chance]), np.array([elo]))[0])
