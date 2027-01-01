"""Stepping through an opened game, at the page seam (ticket #77). Stand-ins for the board component, engine and review.

Run:  python test_step.py
"""
from __future__ import annotations

import itertools
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import engine_lines as el
import game_review as gr

APP = str(Path(__file__).resolve().parent / "app.py")
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
GAME = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6"          # six half-moves
GAME_UCI = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"]


class StandInBoard:
    def __init__(self) -> None:
        self.event, self._ids = None, itertools.count(1)

    def drop(self, uci: str) -> None:
        self.event = {"move": uci, "id": f"drop-{next(self._ids)}"}

    def __call__(self, **kwargs):
        return self.event


class Review:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, root, moves, white, my, opp, *, scale, candidates, depth, cancel, progress):
        self.calls.append(tuple(moves))
        progress(1, 1)
        return gr.Review(white, my, opp, "Ratings are on the Lichess scale.",
                         (gr.MoveMark(1, "1.", "e4", gr.OBJECTIVE_BEST, 0.0, "e4", "d4"),))


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Page:
    def __init__(self, game: str | None = GAME) -> None:
        self.board, self.review, self.clock = StandInBoard(), Review(), Clock()
        self.at = AppTest.from_file(APP, default_timeout=30)
        self.at.session_state["board_component"] = self.board
        self.at.session_state["analysis_provider"] = lambda fen, **k: [el.EngineLine(1, 12, 20, None, ("g1f3",))]
        self.at.session_state["human_provider"] = lambda *a, **k: None
        self.at.session_state["review_provider"] = self.review
        self.at.session_state["clock"] = self.clock
        self.at.run()
        if game:
            self.open(game)

    def open(self, text: str) -> None:
        self.at.text_area(key="paste_text").set_value(text)
        next(b for b in self.at.button if b.label == "Open").click().run()

    @property
    def slider(self):
        found = [s for s in self.at.slider if s.key == "step_ply"]
        return found[0] if found else None

    def step(self, n: int) -> None:
        self.slider.set_value(n).run()

    @property
    def fen(self) -> str:
        return self.at.text_input(key="fen").value

    def click(self, label: str) -> None:
        next(b for b in self.at.button if b.label == label).click().run()

    def texts(self):
        return [t.value for t in [*self.at.caption, *self.at.info, *self.at.markdown]]


class StepSliderTests(unittest.TestCase):
    def test_an_opened_game_gets_a_slider_over_all_its_moves_at_the_end(self) -> None:
        page = Page()
        self.assertIsNotNone(page.slider)
        self.assertEqual((page.slider.min, page.slider.max, page.slider.value), (0, 6, 6))

    def test_stepping_shows_the_position_after_that_half_move_and_keeps_the_rest_of_the_game(self) -> None:
        page = Page()
        page.step(1)
        self.assertEqual(page.fen, AFTER_E4)
        self.assertEqual(page.at.session_state["played"], GAME_UCI[:1])
        self.assertEqual(page.slider.max, 6)               # nothing was lost
        page.step(0)
        self.assertEqual(page.fen, START)
        page.step(6)
        self.assertEqual(page.at.session_state["played"], GAME_UCI)

    def test_a_position_or_an_empty_game_has_no_slider(self) -> None:
        self.assertIsNone(Page(game=None).slider)
        self.assertIsNone(Page(game=START).slider)          # a FEN alone has no moves to step through

    def test_take_back_keeps_the_game_so_the_slider_can_go_forward_again(self) -> None:
        page = Page()
        page.click("Take back")
        self.assertEqual(page.slider.value, 5)
        self.assertEqual(page.slider.max, 6)


class FastSteppingTests(unittest.TestCase):
    """Dragging the slider quickly: the browser can send the FEN box's previous text again before it has the new one.
    Real Chrome showed it: four quick key presses lost the game. That echo must not be read as the user typing."""

    def test_a_stale_fen_sent_back_right_after_a_step_is_not_read_as_typing(self) -> None:
        page = Page()
        before = page.fen                                           # written when the game was opened
        page.clock.now = 100.0                                      # the user looked at the game for a while...
        page.step(4)
        page.clock.now = 100.5                                      # ...then dragged: the browser still sends the old text
        page.at.text_input(key="fen").set_value(before).run()
        self.assertEqual(page.at.session_state["played"], GAME_UCI[:4])
        self.assertEqual(page.slider.max, 6)

    def test_the_same_fen_typed_later_on_purpose_is_taken(self) -> None:
        page = Page()
        before = page.fen
        page.clock.now = 100.0
        page.step(4)
        page.clock.now = 200.0
        page.at.text_input(key="fen").set_value(before).run()
        self.assertEqual(page.at.session_state["root"], before)
        self.assertIsNone(page.slider)

    def test_a_fen_the_user_really_types_is_still_taken(self) -> None:
        page = Page()
        page.step(4)
        page.at.text_input(key="fen").set_value("8/8/8/8/8/8/8/K6k w - - 0 1").run()
        self.assertEqual(page.at.session_state["root"], "8/8/8/8/8/8/8/K6k w - - 0 1")
        self.assertIsNone(page.slider)


class LeavingTheGameTests(unittest.TestCase):
    def test_playing_the_next_move_of_the_game_keeps_it(self) -> None:
        page = Page()
        page.step(2)
        page.board.drop("g1f3")
        page.at.run()
        self.assertEqual(page.at.session_state["played"], GAME_UCI[:3])
        self.assertEqual(page.slider.max, 6)

    def test_playing_a_different_move_drops_the_rest_and_says_so(self) -> None:
        page = Page()
        page.step(2)
        page.board.drop("d2d4")
        page.at.run()
        self.assertEqual(page.at.session_state["played"], ["e2e4", "e7e5", "d2d4"])
        self.assertIsNone(page.slider)
        self.assertTrue(any("different move" in t for t in page.texts()))

    def test_reset_or_a_new_position_drops_the_game(self) -> None:
        page = Page()
        page.click("Reset to start position")
        self.assertIsNone(page.slider)
        page = Page()
        page.open(START)
        self.assertIsNone(page.slider)

    def test_setting_up_a_position_drops_the_game(self) -> None:
        page = Page()
        page.at.toggle(key="editing").set_value(True).run()
        page.at.toggle(key="editing").set_value(False).run()
        self.assertIsNone(page.slider)

    def test_opening_another_game_replaces_the_line(self) -> None:
        page = Page()
        page.open("1. d4 d5")
        self.assertEqual((page.slider.max, page.slider.value), (2, 2))


class FinishedGameTests(unittest.TestCase):
    """The game people most want to review is one that has ended."""

    MATE = "1. f3 e5 2. g4 Qh4#"

    def test_a_finished_game_can_still_be_stepped_and_reviewed(self) -> None:
        page = Page(game=self.MATE)
        self.assertTrue(any("game is over" in s.value for s in page.at.success))
        button = next(b for b in page.at.button if b.label == "Review game")
        self.assertFalse(button.disabled)
        self.assertEqual(page.slider.max, 4)
        page.click("Review game")
        job = page.at.session_state["review"].get("job")
        if job is not None:
            job.join(5)
        page.at.run()
        self.assertEqual(page.review.calls, [("f2f3", "e7e5", "g2g4", "d8h4")])


class ReviewUsesTheWholeGameTests(unittest.TestCase):
    def test_reviewing_from_a_stepped_back_position_reviews_the_whole_opened_game(self) -> None:
        page = Page()
        page.step(2)
        page.click("Review game")
        job = page.at.session_state["review"].get("job")
        if job is not None:
            job.join(5)
        page.at.run()
        self.assertEqual(page.review.calls, [tuple(GAME_UCI)])

    def test_a_game_played_by_hand_can_be_stepped_once_it_is_reviewed(self) -> None:
        page = Page(game=None)
        for uci in ("e2e4", "e7e5"):
            page.board.drop(uci)
            page.at.run()
        self.assertIsNone(page.slider)
        page.click("Review game")
        job = page.at.session_state["review"].get("job")
        if job is not None:
            job.join(5)
        page.at.run()
        self.assertEqual((page.slider.max, page.slider.value), (2, 2))
        page.step(0)
        self.assertEqual(page.fen, START)


if __name__ == "__main__":
    unittest.main()
