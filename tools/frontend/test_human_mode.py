"""Human Mode as the page calls it: one function, a stand-in assessor for most tests and the real models when present.

Run:  python test_human_mode.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

import human_mode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / "humanmode"))
import assessor as asr  # noqa: E402

ENGINE = Path(os.environ.get("TACKTIXS_ENGINE", r"C:\data\tacktixs\target\release\tacktixs.exe"))
NET = Path(os.environ.get("TACKTIXS_NET", r"C:\data\tacktixs\nets\big512\net1.nnue"))
MODEL = Path(os.environ.get("TACKTIXS_MODEL", r"C:\data\tacktixs\opponent\full-64x8-stage2\model.pt"))
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class StandIn:
    """Stands in for the engine and the models; records how it was asked and is closed."""

    def __init__(self) -> None:
        self.asked, self.closed = [], False

    def assess(self, board, my, opp, top=3, max_loss=None):
        self.asked.append((board.fen(), my, opp, top, max_loss))
        return [asr.Candidate("e2e4", 30, 0.54, 0.61, 0.4, 0.2, 0.1, 0.3), asr.Candidate("d2d4", 28, 0.54, 0.70, 0.3, 0.2, 0.1, 0.3)]

    def close(self) -> None:
        self.closed = True


class RunTests(unittest.TestCase):
    def run_it(self, fen=START, my=1500, opp=1500, scale="lichess", count=3, stand_in=None):
        stand_in = stand_in or StandIn()
        result = human_mode.run(fen, my, opp, scale=scale, candidates=count, depth=6, assessor=stand_in)
        return result, stand_in

    def test_candidates_come_back_ranked_by_practical_score_with_the_ratings_on_the_lichess_scale(self) -> None:
        result, stand_in = self.run_it()
        self.assertEqual([c.san for c in result.candidates], ["d4", "e4"])
        self.assertEqual((result.my_rating, result.opponent_rating, result.scale), (1500, 1500, "lichess"))
        self.assertEqual(stand_in.asked, [(START, 1500, 1500, 3, 0.10)])

    def test_chesscom_ratings_are_converted_and_the_conversion_is_stated(self) -> None:
        result, stand_in = self.run_it(my=1300, opp=1400, scale="chesscom")
        self.assertEqual((result.my_rating, result.opponent_rating), (1500, 1600))
        self.assertIn("Chess.com 1300 was taken as Lichess 1500", result.scale_note)
        self.assertIn("not an official conversion", result.scale_note)
        self.assertEqual(stand_in.asked[0][1:3], (1500, 1600))

    def test_a_rating_outside_the_fitted_range_comes_with_a_warning(self) -> None:
        result, _ = self.run_it(my=700)
        self.assertTrue(any("700" in w and "800-2600" in w for w in result.warnings))

    def test_the_engine_is_closed_after_a_run_and_after_a_failure(self) -> None:
        _, stand_in = self.run_it()
        self.assertTrue(stand_in.closed)

        class Breaks(StandIn):
            def assess(self, *a, **k):
                raise RuntimeError("engine died")

        broken = Breaks()
        with self.assertRaisesRegex(human_mode.HumanModeError, "engine died"):
            human_mode.run(START, 1500, 1500, scale="lichess", candidates=3, depth=6, assessor=broken)
        self.assertTrue(broken.closed)

    def test_a_position_that_cannot_be_recommended_on_says_why(self) -> None:
        for fen, reason in (("8/8/8/8/8/8/8/4k3 w - - 0 1", "White has no king"),
                            ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", "stalemate")):
            with self.assertRaisesRegex(human_mode.HumanModeError, reason):
                self.run_it(fen=fen)

    def test_bad_ratings_are_refused_with_a_reason(self) -> None:
        with self.assertRaisesRegex(human_mode.HumanModeError, "between 100 and 4000"):
            self.run_it(my=50)

    def test_missing_files_say_which_file_and_do_not_start_anything(self) -> None:
        with tempfile.TemporaryDirectory() as folder:   # stand-in files that exist, so only the missing one is named
            present = {name: Path(folder) / name for name in ("tacktixs.exe", "net1.nnue", "model.pt")}
            for path in present.values():
                path.write_bytes(b"")
            absent = Path(folder) / "absent"
            with self.assertRaisesRegex(human_mode.HumanModeError, "Opponent model"):
                human_mode.run(START, 1500, 1500, scale="lichess", candidates=3, depth=6,
                               engine=present["tacktixs.exe"], net=present["net1.nnue"], model=absent / "model.pt")
            with self.assertRaisesRegex(human_mode.HumanModeError, "engine"):
                human_mode.run(START, 1500, 1500, scale="lichess", candidates=3, depth=6,
                               engine=absent / "tacktixs.exe", net=present["net1.nnue"], model=present["model.pt"])


@unittest.skipUnless(ENGINE.is_file() and NET.is_file() and MODEL.is_file(), "needs the real engine, network and model")
class RealModelsTests(unittest.TestCase):
    def test_the_real_models_rank_candidates_for_the_start_position(self) -> None:
        result = human_mode.run(START, 1500, 1500, scale="lichess", candidates=3, depth=4,
                                engine=ENGINE, net=NET, model=MODEL)
        self.assertEqual(len(result.candidates), 3)
        scores = [c.practical_score for c in result.candidates]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for c in result.candidates:
            self.assertTrue(0.0 <= c.practical_score <= 1.0 and 0.0 <= c.blunder_risk <= 1.0 and 0.0 <= c.difficulty <= 1.0)


if __name__ == "__main__":
    unittest.main()
