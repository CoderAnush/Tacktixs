"""Game review on the page: start, progress, cancel, results, cache, stepping, failures. Stand-ins for everything slow.

Run:  python test_review_page.py
"""
from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import engine_lines as el
import game_review as gr
import human_mode

HERE = Path(__file__).resolve().parent
APP = str(HERE / "app.py")
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
GAME = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6"


def make_review(white: bool, my: int, opp: int, scale: str):
    marks = (gr.MoveMark(1, "1.", "e4", gr.OBJECTIVE_BEST, 0.0, "e4", "d4"),
             gr.MoveMark(3, "2.", "Nf3", gr.BEST_AND_PRACTICAL, 0.0, "Nf3", "Nf3"),
             gr.MoveMark(5, "3.", "Bb5", gr.BLUNDER, 0.31, "Bc4", "Bc4")) if white else (
             gr.MoveMark(2, "1...", "e5", gr.PRACTICAL, 0.02, "c5", "e5"),)
    note = "Ratings are on the Lichess scale." + (" Chess.com taken +200." if scale == "chesscom" else "")
    return gr.Review(white, my, opp, note, marks)


class Provider:
    """Stands in for the real review: records calls; can block, fail or honour cancel."""

    def __init__(self) -> None:
        self.calls, self.gate, self.fail, self.started = [], None, None, threading.Event()

    def __call__(self, root, moves, white, my, opp, *, scale, candidates, depth, cancel, progress):
        self.calls.append((root, tuple(moves), white, my, opp, scale, candidates, depth))
        progress(0, 3)
        self.started.set()
        if self.gate is not None:
            while not self.gate.wait(0.01):
                if cancel():
                    raise gr.Cancelled()
        if self.fail:
            raise human_mode.HumanModeError(self.fail)
        progress(3, 3)
        return make_review(white, my, opp, scale)


class Drops:
    event = None

    def __call__(self, **kwargs):
        return self.event


class Engine:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, fen, **kwargs):
        self.calls.append(fen)
        return [el.EngineLine(1, 12, 20, None, ("e2e4",))]


class Page:
    def __init__(self, open_game: bool = True) -> None:
        self.provider, self.engine = Provider(), Engine()
        self.at = AppTest.from_file(APP, default_timeout=30)
        self.at.session_state["board_component"] = Drops()
        self.at.session_state["analysis_provider"] = self.engine
        self.at.session_state["human_provider"] = lambda *a, **k: None
        self.at.session_state["review_provider"] = self.provider
        self.at.run()
        if open_game:
            self.open(GAME)

    def open(self, text: str) -> None:
        self.at.text_area(key="paste_text").set_value(text)
        next(b for b in self.at.button if b.label == "Open").click().run()

    def start(self) -> None:
        next(b for b in self.at.button if b.label == "Review game").click().run()

    def finish(self) -> None:
        job = self.at.session_state["review"].get("job")   # already collected if it finished within the click's own run
        if job is not None:
            job.join(5)
        self.at.run()

    @property
    def mark_table(self):
        found = [t.value for t in self.at.table if "Mark" in list(t.value.columns)]
        return found[0] if found else None


class StartAndResultTests(unittest.TestCase):
    def test_without_a_game_the_panel_says_so_and_the_button_is_off(self) -> None:
        page = Page(open_game=False)
        self.assertTrue(next(b for b in page.at.button if b.label == "Review game").disabled)
        self.assertTrue(any("Play or open a game" in c.value for c in page.at.caption))

    def test_review_runs_the_game_for_the_chosen_side_at_the_sidebar_ratings(self) -> None:
        page = Page()
        page.at.number_input(key="my_rating").set_value(1400).run()
        page.at.number_input(key="opp_rating").set_value(1800).run()
        page.start()
        page.finish()
        root, moves, white, my, opp, scale, count, depth = page.provider.calls[0]
        self.assertEqual((root, moves, white, my, opp, scale, count, depth),
                         (START, ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"), True, 1400, 1800, "lichess", 3, 6))

    def test_results_show_a_mark_per_move_and_a_summary_at_the_players_rating(self) -> None:
        page = Page()
        page.start()
        page.finish()
        table = page.mark_table
        self.assertEqual(list(table["Move"]), ["1. e4", "2. Nf3", "3. Bb5"])
        self.assertEqual(list(table["Mark"]), [gr.OBJECTIVE_BEST, gr.BEST_AND_PRACTICAL, gr.BLUNDER])
        self.assertEqual(list(table["Expected score given up"]), ["0.00", "0.00", "0.31"])
        self.assertEqual(list(table["Objective best move"]), ["e4", "Nf3", "Bc4"])
        self.assertEqual(list(table["Practical move"]), ["d4", "Nf3", "Bc4"])
        text = " ".join(c.value for c in page.at.caption) + " ".join(m.value for m in page.at.markdown)
        self.assertIn("Lichess", text)
        self.assertIn("estimates", text)

    def test_the_button_is_free_again_as_soon_as_the_review_has_finished(self) -> None:
        page = Page()
        page.start()
        page.finish()
        self.assertFalse(next(b for b in page.at.button if b.label == "Review game").disabled)
        self.assertFalse(any(b.label == "Cancel review" for b in page.at.button))

    def test_black_can_be_reviewed(self) -> None:
        page = Page()
        page.at.radio(key="review_side").set_value("Black").run()
        page.start()
        page.finish()
        self.assertFalse(page.provider.calls[0][2])
        self.assertEqual(list(page.mark_table["Move"]), ["1... e5"])

    def test_chesscom_ratings_are_passed_as_such(self) -> None:
        page = Page()
        page.at.checkbox(key="chesscom").set_value(True).run()
        page.start()
        page.finish()
        self.assertEqual(page.provider.calls[0][5], "chesscom")

    def test_the_rest_of_the_page_still_shows_engine_mode_with_the_review_on_screen(self) -> None:
        page = Page()
        page.start()
        page.finish()
        self.assertTrue(any(s.value == "Engine Mode" for s in page.at.subheader))
        self.assertEqual(page.at.main[1].type, "info")


class ProgressAndCancelTests(unittest.TestCase):
    def test_progress_is_visible_while_it_runs_and_the_page_is_still_usable(self) -> None:
        page = Page()
        page.provider.gate = threading.Event()
        page.start()
        page.provider.started.wait(5)
        page.at.run()
        self.assertTrue(any("0 of 3" in c.value for c in page.at.caption))
        self.assertTrue(any(b.label == "Cancel review" for b in page.at.button))
        self.assertFalse(page.at.exception)
        self.assertTrue(any(s.value == "Engine Mode" for s in page.at.subheader))   # still usable
        page.at.number_input(key="my_rating").set_value(1600).run()                  # a widget still answers
        self.assertFalse(page.at.exception)
        page.provider.gate.set()
        page.finish()

    def test_cancel_stops_the_job_says_so_and_leaves_no_result(self) -> None:
        page = Page()
        page.provider.gate = threading.Event()
        page.start()
        page.provider.started.wait(5)
        page.at.run()
        next(b for b in page.at.button if b.label == "Cancel review").click().run()
        page.finish()
        self.assertTrue(any("cancelled" in i.value.lower() for i in [*page.at.info, *page.at.warning, *page.at.caption]))
        self.assertIsNone(page.mark_table)
        self.assertEqual(page.at.session_state["review_cache"], {})


    def test_a_running_review_can_still_be_cancelled_after_another_game_is_opened(self) -> None:
        page = Page()
        page.provider.gate = threading.Event()
        page.start()
        page.provider.started.wait(5)
        page.open("1. d4 d5 2. c4 e6")
        self.assertTrue(any(b.label == "Cancel review" for b in page.at.button))
        self.assertTrue(any("another game" in c.value for c in page.at.caption))
        next(b for b in page.at.button if b.label == "Cancel review").click().run()
        page.finish()
        self.assertFalse(next(b for b in page.at.button if b.label == "Review game").disabled)
        texts = [i.value for i in [*page.at.info, *page.at.caption]]
        self.assertTrue(any("cancelled" in t.lower() for t in texts))             # the page still says what happened
        self.assertFalse(any("review below" in t for t in texts))                  # and does not point at a result that is not there


class CandidatesTests(unittest.TestCase):
    def test_one_line_on_the_slider_still_reviews_with_several_candidates(self) -> None:
        # With a single candidate the Practical move would always be the Objective best move.
        page = Page()
        page.at.slider(key="count").set_value(1).run()
        page.start()
        page.finish()
        self.assertGreaterEqual(page.provider.calls[0][6], 3)

    def test_more_lines_on_the_slider_are_passed_on(self) -> None:
        page = Page()
        page.at.slider(key="count").set_value(5).run()
        page.start()
        page.finish()
        self.assertEqual(page.provider.calls[0][6], 5)


class CacheTests(unittest.TestCase):
    def test_the_same_game_and_ratings_are_reviewed_once(self) -> None:
        page = Page()
        page.start()
        page.finish()
        page.start()
        self.assertEqual(len(page.provider.calls), 1)
        self.assertIsNotNone(page.mark_table)

    def test_other_ratings_or_a_other_side_review_again(self) -> None:
        page = Page()
        page.start()
        page.finish()
        page.at.number_input(key="my_rating").set_value(1700).run()
        page.start()
        page.finish()
        self.assertEqual(len(page.provider.calls), 2)
        page.at.radio(key="review_side").set_value("Black").run()
        page.start()
        page.finish()
        self.assertEqual(len(page.provider.calls), 3)

    def test_a_review_of_one_game_is_not_shown_for_another(self) -> None:
        page = Page()
        page.start()
        page.finish()
        page.open("1. d4 d5 2. c4 e6")
        self.assertIsNone(page.mark_table)


class SteppingTests(unittest.TestCase):
    def test_the_step_slider_still_works_after_a_review(self) -> None:
        page = Page()
        page.start()
        page.finish()
        slider = page.at.slider(key="step_ply")
        self.assertEqual((slider.min, slider.max, slider.value), (0, 6, 6))
        slider.set_value(2).run()
        self.assertEqual(page.at.session_state["played"], ["e2e4", "e7e5"])
        self.assertEqual(page.at.text_input(key="fen").value, "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
        page.at.slider(key="step_ply").set_value(6).run()
        self.assertEqual(len(page.at.session_state["played"]), 6)
        page.at.slider(key="step_ply").set_value(0).run()
        self.assertEqual(page.at.session_state["played"], [])
        self.assertEqual(page.at.text_input(key="fen").value, START)


class FailureTests(unittest.TestCase):
    def test_a_failure_is_a_message_and_a_second_try_runs_again(self) -> None:
        page = Page()
        page.provider.fail = "The engine was not found, so Human Mode cannot run."
        page.start()
        page.finish()
        self.assertFalse(page.at.exception)
        self.assertTrue(any("engine was not found" in e.value for e in page.at.error))
        self.assertIsNone(page.mark_table)
        page.provider.fail = None
        page.start()
        page.finish()
        self.assertEqual(len(page.provider.calls), 2)
        self.assertIsNotNone(page.mark_table)

    def test_without_the_model_the_button_is_off_and_says_how_to_set_it(self) -> None:
        at = AppTest.from_file(APP, default_timeout=30)
        at.session_state["board_component"] = Drops()
        at.session_state["analysis_provider"] = Engine()
        with mock.patch.dict(os.environ, {"TACKTIXS_MODEL": r"Z:\no\model.pt"}):
            at.run()
            at.text_area(key="paste_text").set_value(GAME)
            next(b for b in at.button if b.label == "Open").click().run()
        self.assertTrue(next(b for b in at.button if b.label == "Review game").disabled)
        self.assertTrue(any("TACKTIXS_MODEL" in m.value for m in [*at.warning, *at.error, *at.info]))


class NothingLeavesTests(unittest.TestCase):
    def test_review_stores_and_sends_nothing(self) -> None:
        for name in ("game_review.py", "app.py", "game_state.py", "setup_panel.py", "open_panel.py", "engine_panel.py",
                     "human_panel.py", "review_panel.py"):   # the page, in the modules it is split into
            source = (HERE / name).read_text(encoding="utf-8")
            for word in ("urllib", "requests", "socket", "sqlite3", "pickle", "http.client", "smtplib", ".write_text(",
                         ".write_bytes(", "open(\"", "open(r\""):
                self.assertNotIn(word, source, f"{name}: {word}")


if __name__ == "__main__":
    unittest.main()
