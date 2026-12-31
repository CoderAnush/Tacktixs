"""Tests for how run_match.py turns an arm name into a move policy. Run:  python test_run_match.py"""
from __future__ import annotations

import unittest

import chess

import run_match
from test_assessor import scenario


class RecommendPolicyTests(unittest.TestCase):
    def test_the_human_mode_arm_plays_the_top_recommendation_at_the_users_rating(self) -> None:
        import assessor
        root, engine, model = scenario()
        model.table[root.fen()] = {**{m.uci(): 0.0 for m in root.legal_moves}, **model.table[root.fen()]}
        policy = run_match.recommend_policy(assessor.Assessor(engine, model, reply_mass=0.9),
                                            lambda: 1500, candidates=2, max_loss=0.04)
        self.assertEqual(policy(root), "d2d4")  # the engine prefers e2e4; the practical score prefers d2d4
        self.assertEqual(model.calls[0][1:], (1500, 1500))  # the first question is about the user, at their rating

    def test_an_unknown_arm_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown arm"):
            run_match.make_policy("magic", {}, {})


if __name__ == "__main__":
    unittest.main()
