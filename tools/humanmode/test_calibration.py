"""Behaviour tests for per-band temperature calibration of the opponent model.

Run:  python test_calibration.py
"""
from __future__ import annotations

import unittest

import numpy as np
import torch

import calibrate as cal


class EceTests(unittest.TestCase):
    def test_a_perfectly_calibrated_predictor_has_no_error(self) -> None:
        conf = np.array([0.25] * 4 + [0.75] * 4)
        hit = np.array([1, 0, 0, 0, 1, 1, 1, 0])
        self.assertAlmostEqual(cal.ece(conf, hit), 0.0)

    def test_an_overconfident_predictor_has_error_equal_to_its_gap(self) -> None:
        conf = np.full(10, 0.9)
        hit = np.array([1] * 6 + [0] * 4)  # right 60% of the time while claiming 90%
        self.assertAlmostEqual(cal.ece(conf, hit), 0.3)

    def test_the_error_weights_each_bin_by_how_many_predictions_it_holds(self) -> None:
        conf = np.array([0.15] * 9 + [0.95])
        hit = np.array([0] * 9 + [0])  # 9 predictions off by 0.15, one off by 0.95
        self.assertAlmostEqual(cal.ece(conf, hit), (9 * 0.15 + 0.95) / 10)

    def test_the_reliability_table_lists_only_bins_that_have_predictions(self) -> None:
        rows = cal.reliability_table(np.array([0.05, 0.95]), np.array([0, 1]), bins=10)
        self.assertEqual([r["bin"] for r in rows], [0, 9])
        self.assertEqual(rows[1]["count"], 1)
        self.assertEqual(rows[1]["accuracy"], 1.0)


class TemperatureTests(unittest.TestCase):
    def synthetic(self, true_temperature: float, n: int = 30000, moves: int = 40):
        generator = torch.Generator().manual_seed(0)
        logits = torch.randn(n, moves, generator=generator) * 3.0  # what an overconfident model emits
        probs = torch.softmax(logits / true_temperature, dim=1)
        targets = torch.multinomial(probs, 1, generator=generator).squeeze(1)
        return logits, targets

    def test_it_recovers_the_temperature_the_data_was_drawn_with(self) -> None:
        for true in (1.0, 1.5, 0.8):
            logits, targets = self.synthetic(true)
            found = cal.best_temperature(cal.nll_by_temperature(logits, targets, cal.GRID), cal.GRID)
            self.assertAlmostEqual(found, true, delta=0.06, msg=f"true {true}")

    def test_dividing_by_the_fitted_temperature_lowers_both_the_loss_and_the_calibration_error(self) -> None:
        logits, targets = self.synthetic(1.6)
        found = cal.best_temperature(cal.nll_by_temperature(logits, targets, cal.GRID), cal.GRID)
        before = cal.top1_confidence(logits, targets, 1.0)
        after = cal.top1_confidence(logits, targets, found)
        self.assertLess(cal.ece(*after), cal.ece(*before))
        raw = cal.nll_by_temperature(logits, targets, np.array([1.0]))[0]
        fitted = cal.nll_by_temperature(logits, targets, np.array([found]))[0]
        self.assertLess(fitted, raw)

    def test_a_band_with_too_few_positions_borrows_the_overall_temperature(self) -> None:
        # Sums of loss over the grid: band 2700 alone would pick 0.8, but it has only 50 positions.
        nll = {1500: np.array([30.0, 20.0, 30.0]), 2700: np.array([1.0, 2.0, 3.0])}
        counts = {1500: 100_000, 2700: 50}
        grid = np.array([0.8, 1.0, 1.2])
        temps = cal.band_temperatures(nll, counts, grid, min_positions=20_000)
        self.assertAlmostEqual(temps[1500], 1.0, places=2)
        self.assertAlmostEqual(temps[2700], 1.0, delta=0.02)  # 50 positions: the overall fit, not its own 0.8


if __name__ == "__main__":
    unittest.main()
