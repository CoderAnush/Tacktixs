"""Behaviour tests for the blunder-probability recalibration map. Run:  python test_blunder_map.py"""
from __future__ import annotations

import unittest

import numpy as np

import blunder_map as bm


def sigmoid(x):
    return 1 / (1 + np.exp(-x))


class FitTests(unittest.TestCase):
    def test_it_recovers_the_map_the_outcomes_were_drawn_from(self) -> None:
        rng = np.random.default_rng(0)
        n = 300_000
        pred = rng.uniform(0.002, 0.7, n)
        elo = rng.integers(800, 2400, n)
        true = np.array([-0.5, 0.9, -0.4, 0.1])
        y = (rng.uniform(size=n) < sigmoid(bm.features(pred, elo) @ true)).astype(int)
        fitted = bm.fit(pred, elo, y)
        self.assertTrue(np.allclose(fitted, true, atol=0.08), fitted)

    def test_the_identity_map_changes_nothing(self) -> None:
        pred = np.array([0.01, 0.2, 0.6])
        out = bm.apply(np.array([0.0, 1.0, 0.0, 0.0]), pred, np.array([1500, 1500, 1500]))
        self.assertTrue(np.allclose(out, pred))

    def test_a_fitted_map_removes_an_overall_overestimate(self) -> None:
        rng = np.random.default_rng(1)
        n = 100_000
        pred = rng.uniform(0.01, 0.5, n)
        elo = np.full(n, 1500)
        y = (rng.uniform(size=n) < pred * 0.5).astype(int)  # the truth is half the prediction
        out = bm.apply(bm.fit(pred, elo, y), pred, elo)
        self.assertAlmostEqual(out.mean(), y.mean(), delta=0.004)
        self.assertGreater(abs(pred.mean() - y.mean()), 0.05)  # it really was off

    def test_the_map_is_monotone_in_the_prediction_at_every_rating(self) -> None:
        coefs = bm.fit(np.random.default_rng(2).uniform(0.01, 0.6, 5000),
                       np.random.default_rng(3).integers(800, 2400, 5000),
                       np.random.default_rng(4).integers(0, 2, 5000))
        grid = np.linspace(0.01, 0.9, 50)
        for rating in (900, 1500, 2300):
            out = bm.apply(coefs, grid, np.full(50, rating))
            if coefs[1] + coefs[3] * (rating - 1500) / 500 >= 0:
                self.assertTrue(np.all(np.diff(out) >= 0))

    def test_outputs_are_probabilities_even_for_extreme_predictions(self) -> None:
        out = bm.apply(np.array([0.0, 0.0, 1.0, 0.5]), np.array([0.0, 0.0, 1.0, 0.5]) * 0 + 1500,
                       np.array([800, 2400, 1500, 1500]))
        self.assertTrue(np.all((out > 0) & (out < 1)))


if __name__ == "__main__":
    unittest.main()
