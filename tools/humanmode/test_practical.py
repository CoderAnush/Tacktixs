"""Behaviour tests for the Human Mode estimates: expected score, blunder risk, Move difficulty.

Run:  python test_practical.py
"""
from __future__ import annotations

import unittest
from pathlib import Path

import chess

import practical as pr
import uci_client

ENGINE = Path(r"C:\data\tacktixs\target\release\tacktixs.exe")


class ExpectedScoreTests(unittest.TestCase):
    def test_an_equal_position_scores_one_half_and_the_scale_is_symmetric(self) -> None:
        self.assertEqual(pr.expected_score(0), 0.5)
        self.assertAlmostEqual(pr.expected_score(300) + pr.expected_score(-300), 1.0)

    def test_four_hundred_centipawns_is_about_ninety_one_percent(self) -> None:
        self.assertAlmostEqual(pr.expected_score(400), 10 / 11, places=6)

    def test_a_forced_mate_scores_effectively_one_or_zero(self) -> None:
        self.assertGreater(pr.expected_score(pr.MATE_CP), 0.9999)
        self.assertLess(pr.expected_score(-pr.MATE_CP), 0.0001)


class BlunderProbabilityTests(unittest.TestCase):
    def test_it_is_the_probability_of_the_moves_that_lose_enough_expected_score(self) -> None:
        probs = {"a": 0.6, "b": 0.3, "c": 0.1}
        cps = {"a": 0, "b": -50, "c": -600}  # c drops expected score from 0.50 to 0.03
        self.assertAlmostEqual(pr.blunder_probability(probs, cps), 0.1)

    def test_a_player_who_always_finds_the_best_move_never_blunders(self) -> None:
        self.assertEqual(pr.blunder_probability({"a": 1.0}, {"a": -900}), 0.0)

    def test_the_drop_is_measured_from_the_best_move_not_from_zero(self) -> None:
        # Both moves are bad in absolute terms, but they differ by 0.0 of expected score.
        probs = {"a": 0.5, "b": 0.5}
        self.assertEqual(pr.blunder_probability(probs, {"a": 800, "b": 800}), 0.0)

    def test_a_drop_of_exactly_the_threshold_counts_as_a_blunder(self) -> None:
        cps = {"a": 0, "b": pr.cp_for_score(0.5 - pr.TAU)}
        self.assertAlmostEqual(pr.blunder_probability({"a": 0.5, "b": 0.5}, cps), 0.5)

    def test_probabilities_are_renormalised_over_the_moves_that_were_evaluated(self) -> None:
        probs = {"a": 0.3, "b": 0.3, "unseen": 0.4}
        cps = {"a": 0, "b": -700}
        self.assertAlmostEqual(pr.blunder_probability(probs, cps), 0.5)

    def test_the_same_position_is_riskier_for_a_player_who_errs_more(self) -> None:
        cps = {"best": 0, "ok": -30, "bad": -500}
        careful = {"best": 0.80, "ok": 0.17, "bad": 0.03}
        careless = {"best": 0.40, "ok": 0.30, "bad": 0.30}
        self.assertLess(pr.blunder_probability(careful, cps), pr.blunder_probability(careless, cps))


class DifficultyTests(unittest.TestCase):
    def test_a_move_everyone_plays_is_easy_to_find_and_a_rare_one_is_hard(self) -> None:
        cps = {"best": 0, "other": -300}
        probs = {"best": 0.9, "other": 0.1}
        self.assertAlmostEqual(pr.find_difficulty(probs, cps, "best"), 0.1)
        probs = {"best": 0.02, "other": 0.98}
        self.assertAlmostEqual(pr.find_difficulty(probs, cps, "best"), 0.98)

    def test_finding_another_move_just_as_good_counts_as_finding_it(self) -> None:
        cps = {"a": 0, "b": -10, "c": -300}  # a and b differ by 0.014 of expected score
        probs = {"a": 0.5, "b": 0.3, "c": 0.2}
        self.assertAlmostEqual(pr.find_difficulty(probs, cps, "a"), 0.2)
        self.assertAlmostEqual(pr.find_difficulty(probs, cps, "b"), 0.2)

    def test_in_a_quiet_position_where_many_moves_are_equal_no_single_move_is_hard(self) -> None:
        cps = {m: 0 for m in "abcdefghij"}
        probs = {m: 0.1 for m in "abcdefghij"}
        self.assertAlmostEqual(pr.find_difficulty(probs, cps, "a"), 0.0)

    def test_a_clearly_worse_move_is_easy_to_find_something_as_good_as(self) -> None:
        cps = {"best": 0, "bad": -500}
        self.assertAlmostEqual(pr.find_difficulty({"best": 0.7, "bad": 0.3}, cps, "bad"), 0.0)

    def test_line_risk_averages_the_followup_blunder_chance_over_likely_replies(self) -> None:
        replies = [(0.6, 0.10), (0.3, 0.40), (0.1, 0.0)]
        self.assertAlmostEqual(pr.line_blunder_risk(replies), 0.18)

    def test_line_risk_ignores_how_much_reply_mass_was_kept(self) -> None:
        self.assertAlmostEqual(pr.line_blunder_risk([(0.3, 0.2), (0.3, 0.4)]), 0.3)
        self.assertEqual(pr.line_blunder_risk([]), 0.0)

    def test_difficulty_is_the_chance_of_failing_to_find_the_move_or_to_play_on_safely(self) -> None:
        self.assertAlmostEqual(pr.move_difficulty(find=0.2, line_risk=0.5), 0.6)
        self.assertEqual(pr.move_difficulty(find=0.0, line_risk=0.0), 0.0)
        self.assertEqual(pr.move_difficulty(find=1.0, line_risk=0.0), 1.0)

    def test_difficulty_never_falls_below_either_of_its_parts(self) -> None:
        for find in (0.0, 0.3, 0.9):
            for risk in (0.0, 0.2, 0.7):
                d = pr.move_difficulty(find, risk)
                self.assertGreaterEqual(d + 1e-12, max(find, risk))


@unittest.skipUnless(ENGINE.exists(), "release engine not built")
class UciClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = uci_client.Engine(str(ENGINE), depth=5)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.close()

    def test_every_legal_move_gets_a_score_from_the_movers_side(self) -> None:
        board = chess.Board()
        scores = self.engine.score_all_moves(board.fen())
        self.assertEqual(set(scores), {m.uci() for m in board.legal_moves})
        self.assertTrue(all(abs(cp) < 300 for cp in scores.values()))

    def test_a_mating_move_scores_as_a_forced_win_and_the_others_do_not(self) -> None:
        fen = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
        scores = self.engine.score_all_moves(fen)
        self.assertEqual(scores["a1a8"], pr.MATE_CP)
        self.assertLess(scores["g1f1"], pr.MATE_CP)

    def test_a_forced_move_still_gets_a_score(self) -> None:
        # The engine plays a forced move at once without printing any search lines.
        fen = "5rk1/p6p/bp1NR1pQ/2p5/3p4/6P1/PPP4P/R4qK1 w - - 0 1"
        scores = self.engine.score_all_moves(fen)
        self.assertEqual(list(scores), ["a1f1"])
        self.assertIsInstance(scores["a1f1"], int)

    def test_a_position_with_no_legal_moves_gives_no_scores(self) -> None:
        self.assertEqual(self.engine.score_all_moves("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"), {})


if __name__ == "__main__":
    unittest.main()
