"""Behaviour tests for the validation statistics. Run:  python test_validation.py"""
from __future__ import annotations

import unittest

import numpy as np

import validation as val


class AucTests(unittest.TestCase):
    def test_a_known_small_example(self) -> None:
        self.assertAlmostEqual(val.auc(np.array([0.1, 0.4, 0.35, 0.8]), np.array([0, 0, 1, 1])), 0.75)

    def test_perfect_reversed_and_uninformative_scores(self) -> None:
        y = np.array([0, 0, 1, 1])
        self.assertEqual(val.auc(np.array([0.1, 0.2, 0.8, 0.9]), y), 1.0)
        self.assertEqual(val.auc(np.array([0.9, 0.8, 0.2, 0.1]), y), 0.0)
        self.assertEqual(val.auc(np.full(4, 0.5), y), 0.5)

    def test_without_both_outcomes_it_is_undefined(self) -> None:
        self.assertTrue(np.isnan(val.auc(np.array([0.1, 0.2]), np.array([0, 0]))))


class BrierTests(unittest.TestCase):
    def test_brier_is_the_mean_squared_gap(self) -> None:
        self.assertAlmostEqual(val.brier(np.array([0.9, 0.2]), np.array([1, 0])), (0.01 + 0.04) / 2)

    def test_skill_compares_against_predicting_each_groups_own_average(self) -> None:
        pred = np.array([0.9, 0.1, 0.9, 0.1])
        y = np.array([1, 0, 1, 0])
        groups = np.array([1, 1, 2, 2])
        # the group averages are 0.5 and 0.5, giving a Brier score of 0.25; ours is 0.01
        self.assertAlmostEqual(val.skill(pred, y, groups), 1 - 0.01 / 0.25)
        self.assertAlmostEqual(val.skill(np.full(4, 0.5), y, groups), 0.0)


class DecileTests(unittest.TestCase):
    def test_each_bin_reports_predicted_and_observed_rates(self) -> None:
        pred = np.linspace(0.0, 1.0, 100)
        y = (pred > 0.5).astype(int)
        rows = val.by_predicted_quantile(pred, y, bins=2)
        self.assertEqual([r["count"] for r in rows], [50, 50])
        self.assertAlmostEqual(rows[0]["observed"], 0.0)
        self.assertAlmostEqual(rows[1]["observed"], 1.0)
        self.assertLess(rows[0]["predicted"], rows[1]["predicted"])


class LabelTests(unittest.TestCase):
    def test_the_move_played_is_a_blunder_when_it_loses_enough_expected_score(self) -> None:
        cps = {1: 0, 2: -30, 3: -600}
        self.assertFalse(val.played_blunder(cps, 1))
        self.assertFalse(val.played_blunder(cps, 2))
        self.assertTrue(val.played_blunder(cps, 3))

    def test_a_played_move_the_engine_did_not_score_is_not_labelled(self) -> None:
        self.assertIsNone(val.played_blunder({1: 0}, 9))


if __name__ == "__main__":
    unittest.main()
