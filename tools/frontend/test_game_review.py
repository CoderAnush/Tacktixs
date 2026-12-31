"""Game review: marking each move of one side as Objective best, Practical move, Blunder or Other at that player's rating.

A stand-in assessor with scripted engine and model answers drives it (no engine runs); one test uses the real models.
Run:  python test_game_review.py
"""
from __future__ import annotations

import os
import sys
import threading
import unittest
from pathlib import Path

import game_review as gr
import human_mode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "humanmode"))
import assessor as asr  # noqa: E402
import practical as pr  # noqa: E402

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
ENGINE = Path(os.environ.get("TACKTIXS_ENGINE", r"C:\data\tacktixs\target\release\tacktixs.exe"))
NET = Path(os.environ.get("TACKTIXS_NET", r"C:\data\tacktixs\nets\big512\net1.nnue"))
MODEL = Path(os.environ.get("TACKTIXS_MODEL", r"C:\data\tacktixs\opponent\full-64x8-stage2\model.pt"))

# (engine cp from the mover's side, practical score) by UCI move; any move not listed is (-50, 0.30)
SCRIPT = {
    "e2e4": (30, 0.55), "d2d4": (30, 0.62), "c2c4": (20, 0.40), "g1f3": (25, 0.45),   # the start position
    "f2f3": (-20, 0.30), "g2g4": (-600, 0.05),                                         # f3 is slow, g4 a blunder
    "e7e5": (10, 0.50), "d7d5": (10, 0.58), "c7c5": (5, 0.40),                          # Black's replies
}


class Fake:
    """Engine and models in one stand-in; records every request and whether it was closed."""

    def __init__(self) -> None:
        self.asked, self.closed = [], False

    def assess(self, board, my, opp, moves=None, top=5, max_loss=None):
        self.asked.append((board.fen(), my, opp, None if moves is None else tuple(moves), top))
        legal = [m.uci() for m in board.legal_moves()]
        known = {m: SCRIPT.get(m, (-50, 0.30)) for m in legal}
        if moves is None:
            order = sorted(known, key=lambda m: -known[m][0])
            best = pr.expected_score(known[order[0]][0])
            order = [m for m in order if pr.expected_score(known[m][0]) >= best - (max_loss or 1) - 1e-12][:top]
        else:
            order = list(moves)
        return [asr.Candidate(m, known[m][0], pr.expected_score(known[m][0]), known[m][1], 0.2, 0.1, 0.05, 0.15) for m in order]

    def close(self) -> None:
        self.closed = True


def review(moves, white=True, my=1500, opp=1700, scale="lichess", fake=None, **kw):
    fake = fake or Fake()
    return gr.review_game(START, moves, white, my, opp, assessor=fake, scale=scale, candidates=3, **kw), fake


class MarkingTests(unittest.TestCase):
    def test_each_of_the_four_markings(self) -> None:
        # d4 is level with e4 for the engine and has the best practical score; e4 is only level with it;
        # c4 is a little worse and the model's third choice; g4 loses more than a fifth of a point.
        for move, label in (("d2d4", gr.BEST_AND_PRACTICAL), ("e2e4", gr.OBJECTIVE_BEST), ("c2c4", gr.OTHER),
                            ("g2g4", gr.BLUNDER)):
            result, _ = review([move])
            self.assertEqual(result.marks[0].label, label, move)

    def test_a_move_that_is_practical_but_not_objectively_best(self) -> None:
        script = dict(SCRIPT)
        SCRIPT["g1f3"] = (22, 0.70)    # a touch worse for the engine, best against the model
        try:
            result, _ = review(["g1f3"])
        finally:
            SCRIPT.clear(), SCRIPT.update(script)
        self.assertEqual(result.marks[0].label, gr.PRACTICAL)

    def test_the_loss_is_the_expected_score_given_up_and_the_blunder_threshold_is_the_glossary_one(self) -> None:
        result, _ = review(["g2g4"])
        mark = result.marks[0]
        self.assertAlmostEqual(mark.loss, pr.expected_score(30) - pr.expected_score(-600), places=6)
        self.assertGreaterEqual(mark.loss, pr.TAU)
        self.assertLess(review(["c2c4"])[0].marks[0].loss, pr.TAU)

    def test_each_mark_names_the_best_and_the_practical_move_in_words(self) -> None:
        mark = review(["f2f3"])[0].marks[0]
        self.assertEqual((mark.san, mark.practical_san), ("f3", "d4"))
        self.assertIn(mark.best_san, ("e4", "d4"))   # level for the engine in the script, so either may be named

    def test_a_move_outside_the_candidates_is_assessed_on_its_own(self) -> None:
        result, fake = review(["g2g4"])
        self.assertIn(("g2g4",), [asked[3] for asked in fake.asked])
        self.assertEqual(result.marks[0].san, "g4")


class SidesAndRatingsTests(unittest.TestCase):
    def test_only_the_chosen_sides_moves_are_marked_with_move_numbers(self) -> None:
        moves = ["e2e4", "e7e5", "g1f3", "d7d5"]
        white, _ = review(moves, white=True)
        self.assertEqual([(m.number, m.san) for m in white.marks], [("1.", "e4"), ("2.", "Nf3")])
        black, _ = review(moves, white=False)
        self.assertEqual([(m.number, m.san) for m in black.marks], [("1...", "e5"), ("2...", "d5")])
        self.assertEqual([m.ply for m in black.marks], [2, 4])

    def test_the_reviewed_side_gets_your_rating_and_the_other_side_the_opponents(self) -> None:
        _, fake = review(["e2e4", "e7e5"], white=True, my=1400, opp=1900)
        self.assertEqual({(a[1], a[2]) for a in fake.asked}, {(1400, 1900)})
        _, fake = review(["e2e4", "e7e5"], white=False, my=1400, opp=1900)
        self.assertEqual({(a[1], a[2]) for a in fake.asked}, {(1400, 1900)})  # always (player, opponent)

    def test_chesscom_ratings_are_converted_and_stated(self) -> None:
        result, fake = review(["e2e4"], my=1300, opp=1500, scale="chesscom")
        self.assertEqual({(a[1], a[2]) for a in fake.asked}, {(1500, 1700)})
        self.assertEqual((result.my_rating, result.opponent_rating), (1500, 1700))
        self.assertIn("Chess.com 1300 was taken as Lichess 1500", result.scale_note)

    def test_a_game_that_does_not_play_out_from_its_start_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "not legal"):
            review(["e2e5"])
        with self.assertRaisesRegex(ValueError, "no moves of Black"):
            review(["e2e4"], white=False)


class SummaryTests(unittest.TestCase):
    def test_counts_and_sentence(self) -> None:
        moves = ["d2d4", "d7d5", "g2g4", "e7e5", "c2c4"]       # White: d4 best+practical, g4 blunder, c4 other
        result, _ = review(moves)
        self.assertEqual(result.counts(), {gr.BEST_AND_PRACTICAL: 1, gr.OBJECTIVE_BEST: 0, gr.PRACTICAL: 0,
                                           gr.BLUNDER: 1, gr.OTHER: 1})
        text = result.summary()
        self.assertIn("White", text)
        self.assertIn("1500", text)
        self.assertIn("Lichess", text)
        self.assertIn("3 moves", text)
        self.assertIn("1 blunder", text)
        self.assertIn("1 objective best and practical", text)

    def test_the_summary_names_the_scale_and_says_it_is_an_estimate_from_models(self) -> None:
        text = review(["e2e4"])[0].summary()
        self.assertIn("estimate", text.lower())
        self.assertIn("Lichess", text)


class ProgressAndCancelTests(unittest.TestCase):
    def test_progress_is_reported_per_move_and_ends_complete(self) -> None:
        seen = []
        review(["e2e4", "e7e5", "g1f3", "d7d5", "d2d4"], progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen[0], (0, 3))
        self.assertEqual(seen[-1], (3, 3))
        self.assertEqual([d for d, _ in seen], sorted(d for d, _ in seen))

    def test_cancel_stops_before_the_next_move_and_returns_nothing(self) -> None:
        stop = threading.Event()
        fake = Fake()
        original = fake.assess

        def assess_then_cancel(*a, **k):
            stop.set()
            return original(*a, **k)

        fake.assess = assess_then_cancel
        with self.assertRaises(gr.Cancelled):
            gr.review_game(START, ["e2e4", "e7e5", "g1f3", "d7d5"], True, 1500, 1700, assessor=fake,
                           cancel=stop.is_set)
        self.assertEqual(len([a for a in fake.asked if a[3] is None]), 1)  # one position done, none after the cancel


class JobTests(unittest.TestCase):
    def test_a_job_runs_in_the_background_reports_progress_and_keeps_the_result(self) -> None:
        gate = threading.Event()

        def work(cancel, progress):
            progress(0, 2)
            gate.wait(5)
            progress(2, 2)
            return "done"

        job = gr.ReviewJob(work)
        job.start()
        self.assertTrue(job.running)
        self.assertEqual(job.progress, (0, 2))
        gate.set()
        job.join(5)
        self.assertFalse(job.running)
        self.assertEqual((job.result, job.error, job.cancelled, job.progress), ("done", None, False, (2, 2)))

    def test_cancelling_a_job_is_seen_by_the_work_and_marks_the_job_cancelled(self) -> None:
        started = threading.Event()

        def work(cancel, progress):
            started.set()
            while not cancel():
                threading.Event().wait(0.01)
            raise gr.Cancelled()

        job = gr.ReviewJob(work)
        job.start()
        started.wait(5)
        job.cancel()
        job.join(5)
        self.assertTrue(job.cancelled)
        self.assertIsNone(job.result)
        self.assertIsNone(job.error)

    def test_a_failure_in_the_work_is_kept_as_a_message(self) -> None:
        def work(cancel, progress):
            raise human_mode.HumanModeError("the engine died")

        job = gr.ReviewJob(work)
        job.start()
        job.join(5)
        self.assertEqual(job.error, "the engine died")
        self.assertFalse(job.running)


@unittest.skipUnless(ENGINE.is_file() and NET.is_file() and MODEL.is_file(), "needs the real engine, network and model")
class RealModelsTests(unittest.TestCase):
    def test_a_short_real_game_is_marked(self) -> None:
        result = human_mode.run_review(START, ["e2e4", "e7e5", "g1f3", "b8c6"], True, 1500, 1500, scale="lichess",
                                       candidates=3, depth=3, engine=ENGINE, net=NET, model=MODEL)
        self.assertEqual([m.san for m in result.marks], ["e4", "Nf3"])
        for m in result.marks:
            self.assertIn(m.label, gr.LABELS)
            self.assertGreaterEqual(m.loss, 0.0)


if __name__ == "__main__":
    unittest.main()
