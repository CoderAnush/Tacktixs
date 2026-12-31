"""Behaviour tests at the recommend() seam: fixed positions, a recorded opponent model, a scripted engine.

Run:  python test_recommend.py
"""
from __future__ import annotations

import contextlib
import io
import json
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

import assessor
import recommend as rec
from test_assessor import FakeEngine, FakePredictor, scenario


def make_assessor(**kwargs):
    root, engine, model = scenario()
    # a real model gives every legal move a probability; complete the recorded root distribution
    model.table[root.fen()] = {**{m.uci(): 0.0 for m in root.legal_moves()}, **model.table[root.fen()]}
    return root, assessor.Assessor(engine, model, reply_mass=0.9, **kwargs), model


class RankingTests(unittest.TestCase):
    def test_candidates_are_ranked_by_expected_score_against_the_opponent_model(self) -> None:
        root, a, _ = make_assessor()
        out = rec.recommend(root.fen(), 1500, 1700, assessor=a, candidates=3, max_loss=0.10)
        scores = [c.practical_score for c in out.candidates]
        self.assertEqual(scores, sorted(scores, reverse=True))
        # the engine prefers e2e4 (+30), but d2d4's line leaves the player better off in practice
        self.assertEqual(out.candidates[0].move, "d2d4")
        self.assertGreater(next(c for c in out.candidates if c.move == "e2e4").engine_cp,
                           out.candidates[0].engine_cp)

    def test_each_candidate_carries_everything_the_ticket_names(self) -> None:
        root, a, _ = make_assessor()
        best = rec.recommend(root.fen(), 1500, 1700, assessor=a, candidates=2).candidates[0]
        for name in ("move", "san", "engine_cp", "engine_expected_score", "practical_score",
                     "blunder_risk", "difficulty", "play_probability"):
            self.assertTrue(hasattr(best, name), name)
        self.assertEqual(tb.Board().san(tb.Move.from_uci(best.move)), best.san)
        self.assertTrue(0.0 <= best.blunder_risk <= 1.0 and 0.0 <= best.difficulty <= 1.0)

    def test_it_accepts_a_board_as_well_as_a_fen(self) -> None:
        root, a, _ = make_assessor()
        self.assertEqual(rec.recommend(root, 1500, 1700, assessor=a, candidates=1).candidates[0].move,
                         rec.recommend(root.fen(), 1500, 1700, assessor=a, candidates=1).candidates[0].move)


class DefaultCostTests(unittest.TestCase):
    def test_by_default_at_most_three_candidates_are_assessed(self) -> None:
        root, a, _ = make_assessor()
        out = rec.recommend(root.fen(), 1500, 1700, assessor=a, max_loss=1.0)  # every move qualifies
        self.assertEqual(len(out.candidates), 3)


class InvalidInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.a = make_assessor()[1]

    def test_text_that_is_not_a_fen_says_so(self) -> None:
        with self.assertRaisesRegex(rec.InvalidPosition, "not a valid FEN"):
            rec.recommend("this is not a position", 1500, 1500, assessor=self.a)

    def test_an_impossible_position_names_what_is_wrong_with_it(self) -> None:
        with self.assertRaisesRegex(rec.InvalidPosition, "White has no king"):
            rec.recommend("8/8/8/8/8/8/8/4k3 w - - 0 1", 1500, 1500, assessor=self.a)
        with self.assertRaisesRegex(rec.InvalidPosition, "The side not to move is in check"):
            rec.recommend("4k3/8/8/8/8/8/4q3/4K2R b K - 0 1", 1500, 1500, assessor=self.a)

    def test_a_finished_game_has_nothing_to_recommend(self) -> None:
        with self.assertRaisesRegex(rec.InvalidPosition, "checkmate"):
            rec.recommend("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3", 1500, 1500,
                          assessor=self.a)
        with self.assertRaisesRegex(rec.InvalidPosition, "stalemate"):
            rec.recommend("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", 1500, 1500, assessor=self.a)

    def test_bad_ratings_and_time_controls_are_refused(self) -> None:
        for bad in ("1500", -1, None):
            with self.assertRaises(ValueError):
                rec.recommend(tb.STARTING_FEN, bad, 1500, assessor=self.a)
        with self.assertRaisesRegex(ValueError, "time control"):
            rec.recommend(tb.STARTING_FEN, 1500, 1500, "fast", assessor=self.a)

    def test_no_engine_call_is_made_for_a_rejected_position(self) -> None:
        root, engine, model = scenario()
        with self.assertRaises(rec.InvalidPosition):
            rec.recommend("nonsense", 1500, 1500, assessor=assessor.Assessor(engine, model))
        self.assertEqual(engine.asked, [])


class ScaleTests(unittest.TestCase):
    def test_the_models_are_asked_about_lichess_ratings_and_the_output_states_the_scale(self) -> None:
        root, a, model = make_assessor()
        out = rec.recommend(root.fen(), 1300, 1100, assessor=a, scale="chesscom", candidates=1)
        self.assertEqual((out.my_rating, out.opponent_rating), (1500, 1300))
        self.assertEqual({mover for _, mover, _ in model.calls} | {other for _, _, other in model.calls},
                         {1500, 1300})
        self.assertEqual(out.scale, "lichess")
        self.assertIn("Chess.com 1300", out.scale_note)
        self.assertIn("rule of thumb", out.scale_note)

    def test_ratings_outside_the_range_the_models_were_fitted_on_get_a_warning(self) -> None:
        root, a, _ = make_assessor()
        out = rec.recommend(root.fen(), 3000, 1500, assessor=a, candidates=1)
        self.assertTrue(any("3000" in w for w in out.warnings))
        self.assertFalse(rec.recommend(root.fen(), 1500, 1500, assessor=a, candidates=1).warnings and
                         any("range" in w for w in rec.recommend(root.fen(), 1500, 1500, assessor=a,
                                                                 candidates=1).warnings))


class TimeControlTests(unittest.TestCase):
    def test_a_time_control_is_validated_echoed_and_reported_as_unused(self) -> None:
        root, a, _ = make_assessor()
        out = rec.recommend(root.fen(), 1500, 1500, "300+3", assessor=a, candidates=1)
        self.assertEqual(out.time_control, {"base_seconds": 300, "increment_seconds": 3})
        self.assertTrue(any("time control" in w and "not used" in w for w in out.warnings))
        self.assertIsNone(rec.recommend(root.fen(), 1500, 1500, assessor=a, candidates=1).time_control)


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *argv):
        root, a, _ = make_assessor()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rec.main(list(argv), assessor=a)
        return code, out.getvalue(), err.getvalue()

    def test_json_output_has_the_same_content_as_the_function(self) -> None:
        code, out, _ = self.run_cli("--fen", tb.STARTING_FEN, "--my-rating", "1500",
                                    "--opponent-rating", "1700", "--candidates", "2", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        root, a, _ = make_assessor()
        expected = rec.recommend(tb.STARTING_FEN, 1500, 1700, assessor=a, candidates=2)
        self.assertEqual([c["move"] for c in data["candidates"]], [c.move for c in expected.candidates])
        self.assertEqual(data["scale"], "lichess")

    def test_the_text_output_is_a_table_that_states_the_scale(self) -> None:
        code, out, _ = self.run_cli("--fen", tb.STARTING_FEN, "--my-rating", "1500",
                                    "--opponent-rating", "1700", "--candidates", "2")
        self.assertEqual(code, 0)
        self.assertIn("Lichess", out)
        self.assertIn("e4", out)

    def test_a_bad_position_exits_with_status_two_and_a_message_on_stderr(self) -> None:
        code, out, err = self.run_cli("--fen", "nonsense", "--my-rating", "1500", "--opponent-rating", "1500")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not a valid FEN", err)


if __name__ == "__main__":
    unittest.main()
