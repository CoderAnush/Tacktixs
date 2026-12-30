"""Statistics for checking the blunder estimates against what players actually did."""
from __future__ import annotations

import numpy as np

import practical as pr


def auc(score: np.ndarray, outcome: np.ndarray) -> float:
    """Chance that a random blunder was given a higher score than a random non-blunder."""
    score, outcome = np.asarray(score, float), np.asarray(outcome, int)
    positives, negatives = int(outcome.sum()), int((1 - outcome).sum())
    if positives == 0 or negatives == 0:
        return float("nan")
    _, inverse, counts = np.unique(score, return_inverse=True, return_counts=True)
    ends = np.cumsum(counts)
    average_rank = ends - (counts - 1) / 2.0  # tied scores share the mean of their ranks
    ranks = average_rank[inverse]
    return float((ranks[outcome == 1].sum() - positives * (positives + 1) / 2) / (positives * negatives))


def brier(pred: np.ndarray, outcome: np.ndarray) -> float:
    return float(np.mean((np.asarray(pred, float) - np.asarray(outcome, float)) ** 2))


def skill(pred: np.ndarray, outcome: np.ndarray, groups: np.ndarray) -> float:
    """1 - Brier / Brier of always predicting each group's own observed rate (0 means no better)."""
    outcome, groups = np.asarray(outcome, float), np.asarray(groups)
    baseline = np.empty_like(outcome)
    for g in np.unique(groups):
        baseline[groups == g] = outcome[groups == g].mean()
    reference = brier(baseline, outcome)
    return float("nan") if reference == 0 else 1.0 - brier(pred, outcome) / reference


def by_predicted_quantile(pred: np.ndarray, outcome: np.ndarray, bins: int = 10) -> list[dict]:
    """Equal-sized bins of predictions: mean predicted rate against the observed rate."""
    pred, outcome = np.asarray(pred, float), np.asarray(outcome, float)
    order = np.argsort(pred, kind="stable")
    rows = []
    for chunk in np.array_split(order, bins):
        if len(chunk):
            rows.append({"count": int(len(chunk)), "predicted": float(pred[chunk].mean()),
                         "observed": float(outcome[chunk].mean())})
    return rows


def played_blunder(cps: dict, played: int, tau: float = pr.TAU) -> bool | None:
    """Did the move actually played lose at least `tau` of expected score? None if not scored."""
    if played not in cps:
        return None
    best = max(pr.expected_score(c) for c in cps.values())
    return best - pr.expected_score(cps[played]) >= tau - 1e-12
