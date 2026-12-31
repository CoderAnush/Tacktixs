"""Tests for how run_match.py turns an arm name into a move policy. Run:  python test_run_match.py"""
from __future__ import annotations

import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

import run_match
from test_assessor import scenario


class RecommendPolicyTests(unittest.TestCase):
    def test_the_human_mode_arm_plays_the_top_recommendation_at_the_users_rating(self) -> None:
        import assessor
        root, engine, model = scenario()
        model.table[root.fen()] = {**{m.uci(): 0.0 for m in root.legal_moves()}, **model.table[root.fen()]}
        policy = run_match.recommend_policy(assessor.Assessor(engine, model, reply_mass=0.9),
                                            lambda: 1500, candidates=2, max_loss=0.04)
        self.assertEqual(policy(root), "d2d4")  # the engine prefers e2e4; the practical score prefers d2d4
        self.assertEqual(model.calls[0][1:], (1500, 1500))  # the first question is about the user, at their rating

    def test_an_unknown_arm_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown arm"):
            run_match.make_policy("magic", {}, {})


def row(index, band, arm, base, arm_end="checkmate", base_end="checkmate"):
    return {"index": index, "band": band, "arm": arm, "baseline": base, "difference": arm - base,
            "arm_end": arm_end, "baseline_end": base_end, "seconds": 1.0}


class SummaryTests(unittest.TestCase):
    def test_the_rule_endings_only_analysis_drops_pairs_where_either_game_was_adjudicated(self) -> None:
        rows = [row(0, 1100, 1.0, 0.5), row(1, 1100, 0.5, 0.5, "draw", "draw"),
                row(2, 1100, 1.0, 0.0, "adjudicated-win", "checkmate"),
                row(3, 1100, 0.0, 0.5, "checkmate", "cap-draw")]
        s = run_match.summarise(rows)
        self.assertEqual(s["overall"]["n"], 4)
        self.assertEqual(s["rule_endings_only"]["n"], 2)
        self.assertAlmostEqual(s["rule_endings_only"]["mean"], 0.25)

    def test_the_mean_scores_and_per_band_results_are_reported(self) -> None:
        rows = [row(0, 1100, 1.0, 0.5), row(1, 1100, 0.5, 0.5), row(2, 1500, 0.0, 1.0), row(3, 1500, 1.0, 1.0)]
        s = run_match.summarise(rows)
        self.assertAlmostEqual(s["arm_mean_score"], 0.625)
        self.assertAlmostEqual(s["baseline_mean_score"], 0.75)
        self.assertEqual(sorted(s["by_band"]), ["1100", "1500"])
        self.assertEqual(s["pairs_with_different_scores"], 2)


class LimitTests(unittest.TestCase):
    def test_a_limit_keeps_the_first_pairs_of_each_band_with_their_original_indices(self) -> None:
        tasks = [{"index": 100 * b + k, "band": 1100 + 400 * b, "k": k} for b in range(3) for k in range(10)]
        kept = run_match.limit_per_band(tasks, 4)
        self.assertEqual(len(kept), 12)
        self.assertEqual([t["index"] for t in kept if t["band"] == 1500], [100, 101, 102, 103])

    def test_no_limit_keeps_everything(self) -> None:
        tasks = [{"index": k, "band": 1100, "k": k} for k in range(5)]
        self.assertEqual(run_match.limit_per_band(tasks, None), tasks)


if __name__ == "__main__":
    unittest.main()
