"""Behaviour tests for the candidate-move assessor and the model-backed predictor.

Run:  python test_assessor.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import model as mdl  # noqa: E402

import assessor  # noqa: E402
import practical as pr  # noqa: E402
import predictor  # noqa: E402

AFTER_E4 = tb.Board()
AFTER_E4.push_san("e4")
AFTER_E4_E5 = AFTER_E4.copy()
AFTER_E4_E5.push_san("e5")
AFTER_E4_C5 = AFTER_E4.copy()
AFTER_E4_C5.push_san("c5")


class FakeEngine:
    """Scores every legal move 0 unless told otherwise; remembers what it was asked."""

    def __init__(self, overrides: dict[str, dict[str, int]]) -> None:
        self.overrides = overrides
        self.asked: list[str] = []

    def score_all_moves(self, fen: str) -> dict[str, int]:
        self.asked.append(fen)
        scores = {m.uci(): 0 for m in tb.Board(fen).legal_moves()}
        scores.update(self.overrides.get(fen, {}))
        return scores


class FakePredictor:
    """Returns the distributions it was given for a position, or a uniform one."""

    def __init__(self, table: dict[str, dict[str, float]]) -> None:
        self.table = table
        self.calls: list[tuple[str, int, int]] = []

    def probabilities(self, board: tb.Board, mover_elo: int, opp_elo: int) -> dict[str, float]:
        self.calls.append((board.fen(), mover_elo, opp_elo))
        if board.fen() in self.table:
            return self.table[board.fen()]
        legal = [m.uci() for m in board.legal_moves()]
        return {m: 1 / len(legal) for m in legal}


def scenario():
    root = tb.Board()
    engine = FakeEngine({
        root.fen(): {"e2e4": 30, "d2d4": 25, "g1f3": -400},
        AFTER_E4_E5.fen(): {"e1e2": -400},  # Ke2 loses 0.41 of expected score
    })
    model = FakePredictor({
        root.fen(): {"e2e4": 0.25, "d2d4": 0.5, "g1f3": 0.25},
        AFTER_E4.fen(): {"e7e5": 0.6, "c7c5": 0.3, "a7a6": 0.1},
        AFTER_E4_E5.fen(): {"g1f3": 0.5, "f1c4": 0.3, "e1e2": 0.2},
        AFTER_E4_C5.fen(): {"g1f3": 0.9, "b1c3": 0.1},
    })
    return root, engine, model


class AssessorTests(unittest.TestCase):
    def test_the_candidate_carries_the_engine_score_expected_score_and_play_probability(self) -> None:
        root, engine, model = scenario()
        e4 = assessor.Assessor(engine, model).assess(root, 1500, 1700, moves=["e2e4"])[0]
        self.assertEqual(e4.move, "e2e4")
        self.assertEqual(e4.cp, 30)
        self.assertAlmostEqual(e4.expected_score, pr.expected_score(30))
        self.assertAlmostEqual(e4.play_probability, 0.25)

    def test_blunder_risk_follows_the_opponents_likely_replies_and_the_players_next_turn(self) -> None:
        root, engine, model = scenario()
        e4 = assessor.Assessor(engine, model, reply_mass=0.9).assess(root, 1500, 1700, moves=["e2e4"])[0]
        # replies e5 (0.6) and c5 (0.3) reach the 0.9 mass; after e5 the player blunders with
        # probability 0.2 (Ke2), after c5 never: (0.6 * 0.2 + 0.3 * 0) / 0.9
        self.assertAlmostEqual(e4.blunder_risk, 0.6 * 0.2 / 0.9)

    def test_a_blunder_map_rescales_the_followup_chances_before_they_are_averaged(self) -> None:
        root, engine, model = scenario()
        seen = []

        def halve(chance: float, mover_elo: int) -> float:
            seen.append((chance, mover_elo))
            return chance / 2

        e4 = assessor.Assessor(engine, model, reply_mass=0.9, blunder_map=halve).assess(
            root, 1500, 1700, moves=["e2e4"])[0]
        self.assertAlmostEqual(e4.blunder_risk, 0.6 * 0.2 / 0.9 / 2)
        self.assertTrue(all(elo == 1500 for _, elo in seen))  # always the player's own rating

    def test_difficulty_combines_not_finding_the_move_with_the_risk_in_its_line(self) -> None:
        root, engine, model = scenario()
        e4 = assessor.Assessor(engine, model, reply_mass=0.9).assess(root, 1500, 1700, moves=["e2e4"])[0]
        # d2d4 scores 25 against 30 for e2e4, close enough to count as finding an equally good move
        self.assertAlmostEqual(e4.find_difficulty, 1 - (0.25 + 0.5))
        self.assertAlmostEqual(e4.difficulty, 1 - 0.75 * (1 - e4.blunder_risk))

    def test_the_opponent_is_modelled_with_the_ratings_swapped(self) -> None:
        root, engine, model = scenario()
        assessor.Assessor(engine, model).assess(root, 1500, 1700, moves=["e2e4"])
        calls = {fen: (mover, other) for fen, mover, other in model.calls}
        self.assertEqual(calls[root.fen()], (1500, 1700))
        self.assertEqual(calls[AFTER_E4.fen()], (1700, 1500))  # the opponent replies
        self.assertEqual(calls[AFTER_E4_E5.fen()], (1500, 1700))  # the player moves again

    def test_without_a_list_of_moves_the_engines_best_moves_are_assessed(self) -> None:
        root, engine, model = scenario()
        out = assessor.Assessor(engine, model).assess(root, 1500, 1700, top=2)
        self.assertEqual([c.move for c in out], ["e2e4", "d2d4"])

    def test_a_move_that_ends_the_game_has_no_line_to_go_wrong_in(self) -> None:
        board = tb.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
        engine = FakeEngine({board.fen(): {"a1a8": pr.MATE_CP}})
        mate = assessor.Assessor(engine, FakePredictor({})).assess(board, 1500, 1500, moves=["a1a8"])[0]
        self.assertEqual(mate.blunder_risk, 0.0)
        self.assertEqual(mate.cp, pr.MATE_CP)

    def test_an_illegal_candidate_is_rejected_with_a_clear_message(self) -> None:
        root, engine, model = scenario()
        with self.assertRaisesRegex(ValueError, "e2e5"):
            assessor.Assessor(engine, model).assess(root, 1500, 1700, moves=["e2e5"])


class PracticalScoreTests(unittest.TestCase):
    """Expected score against the opponent model: replies by the model, then the player's own model."""

    def test_it_averages_the_players_own_next_move_over_the_opponents_likely_replies(self) -> None:
        root, engine, model = scenario()
        e4 = assessor.Assessor(engine, model, reply_mass=0.9).assess(root, 1500, 1700, moves=["e2e4"])[0]
        # after e5 the player's own model plays Ke2 (worth 0.0909) one time in five, else a level move
        # (0.5); after c5 every move is level. Replies weigh 0.6 and 0.3 (renormalised by 0.9).
        after_e5 = 0.8 * 0.5 + 0.2 * 0.0909
        self.assertAlmostEqual(e4.practical_score, (0.6 * after_e5 + 0.3 * 0.5) / 0.9, places=3)

    def test_a_move_that_mates_scores_one_and_one_that_allows_mate_scores_zero(self) -> None:
        mating = tb.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
        engine = FakeEngine({mating.fen(): {"a1a8": pr.MATE_CP}})
        mate = assessor.Assessor(engine, FakePredictor({})).assess(mating, 1500, 1500, moves=["a1a8"])[0]
        self.assertEqual(mate.practical_score, 1.0)

        before = tb.Board()
        before.push_san("f3")
        before.push_san("e5")
        after_g4 = before.copy()
        after_g4.push_san("g4")
        model = FakePredictor({after_g4.fen(): {"d8h4": 1.0}})
        blunder = assessor.Assessor(FakeEngine({}), model).assess(before, 1500, 1500, moves=["g2g4"])[0]
        self.assertEqual(blunder.practical_score, 0.0)

    def test_a_move_that_stalemates_scores_a_half(self) -> None:
        board = tb.Board("7k/8/5QK1/8/8/8/8/8 w - - 0 1")
        out = assessor.Assessor(FakeEngine({}), FakePredictor({})).assess(board, 1500, 1500, moves=["f6f7"])[0]
        self.assertEqual(out.practical_score, 0.5)


class DefaultCostTests(unittest.TestCase):
    def test_by_default_only_the_two_likeliest_replies_are_followed(self) -> None:
        root, engine, model = scenario()
        assessor.Assessor(engine, model, reply_mass=1.0).assess(root, 1500, 1700, moves=["e2e4"])
        searched = [fen for fen in engine.asked if fen != root.fen()]
        self.assertEqual(sorted(searched), sorted([AFTER_E4_E5.fen(), AFTER_E4_C5.fen()]))  # not a6


class CandidateSelectionTests(unittest.TestCase):
    def test_moves_much_worse_than_the_best_are_not_candidates(self) -> None:
        root = tb.Board()
        scores = {m.uci(): -400 for m in root.legal_moves()}
        scores.update({"e2e4": 30, "d2d4": 25, "g1f3": -20})  # 0.543, 0.536, 0.471
        engine = FakeEngine({root.fen(): scores})
        out = assessor.Assessor(engine, FakePredictor({})).assess(root, 1500, 1500, top=10, max_loss=0.10)
        self.assertEqual([c.move for c in out], ["e2e4", "d2d4", "g1f3"])
        out = assessor.Assessor(engine, FakePredictor({})).assess(root, 1500, 1500, top=10, max_loss=0.05)
        self.assertEqual([c.move for c in out], ["e2e4", "d2d4"])


class PredictorTests(unittest.TestCase):
    def build(self) -> predictor.OpponentPredictor:
        net = mdl.OpponentModel(channels=16, blocks=1, cond_dim=16)
        return predictor.OpponentPredictor(net, {"overall": 1.0, "bands": {}})

    def test_probabilities_cover_exactly_the_legal_moves_and_sum_to_one(self) -> None:
        net = self.build()
        for board in (tb.Board(), AFTER_E4, tb.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")):
            probs = net.probabilities(board, 1500, 1500)
            self.assertEqual(set(probs), {m.uci() for m in board.legal_moves()}, board.fen())
            self.assertAlmostEqual(sum(probs.values()), 1.0, places=5)

    def test_a_colder_temperature_makes_the_likeliest_move_more_likely(self) -> None:
        base = self.build()
        cold = predictor.OpponentPredictor(base.model, {"overall": 0.5, "bands": {}})
        board = tb.Board()
        self.assertGreater(max(cold.probabilities(board, 1500, 1500).values()),
                           max(base.probabilities(board, 1500, 1500).values()))

    def test_the_band_temperature_is_used_for_the_movers_rating(self) -> None:
        base = self.build()
        warm = predictor.OpponentPredictor(base.model, {"overall": 1.0, "bands": {"1500": 3.0}})
        board = tb.Board()
        self.assertLess(max(warm.probabilities(board, 1520, 1500).values()),
                        max(base.probabilities(board, 1520, 1500).values()))
        self.assertAlmostEqual(max(warm.probabilities(board, 1220, 1500).values()),
                               max(base.probabilities(board, 1220, 1500).values()), places=6)


if __name__ == "__main__":
    unittest.main()
