"""Play moves, at the page seam: Streamlit's app tester drives the page, and a stand-in plays the part of the board component.

The real drag-and-drop is JavaScript in a browser and is checked by hand (recorded in the pull request); here a "drop" is
the value the component would report: {"move": "e2e4", "id": ...}.

Run:  python test_play.py
"""
from __future__ import annotations

import itertools
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import engine_lines as el

APP = str(Path(__file__).resolve().parent / "app.py")
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
LINE = el.EngineLine(1, 12, 20, None, ("g1f3",))


class StandInBoard:
    """What the browser component would report. `drop()` is the user letting go of a piece."""

    def __init__(self) -> None:
        self.event = None
        self.shown: list[dict] = []
        self._ids = itertools.count(1)

    def drop(self, uci: str) -> None:
        self.event = {"move": uci, "id": f"drop-{next(self._ids)}"}

    def __call__(self, **kwargs):
        self.shown.append(kwargs)
        return self.event  # like the real component, it keeps reporting the last drop until there is another


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Engine:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, fen: str, **kwargs):
        self.calls.append(fen)
        return [LINE]


def start() -> tuple[AppTest, StandInBoard, Engine]:
    board, engine = StandInBoard(), Engine()
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["board_component"] = board
    at.session_state["analysis_provider"] = engine
    return at.run(), board, engine


def box(at: AppTest) -> str:
    return at.text_input[0].value


def button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


class DropTests(unittest.TestCase):
    def test_the_board_is_shown_the_position_and_exactly_the_legal_moves(self) -> None:
        at, board, _ = start()
        self.assertFalse(at.exception)
        shown = board.shown[-1]
        self.assertEqual(shown["fen"], START)
        self.assertEqual(len(shown["legal"]), 20)
        self.assertIn("e2e4", shown["legal"])
        self.assertNotIn("e2e5", shown["legal"])

    def test_a_legal_drop_plays_the_move_and_the_engine_lines_follow(self) -> None:
        at, board, engine = start()
        board.drop("e2e4")
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(box(at), AFTER_E4)
        self.assertEqual(engine.calls[-1], AFTER_E4)
        self.assertEqual(board.shown[-1]["fen"], AFTER_E4)
        self.assertEqual(board.shown[-1]["last_move"], "e2e4")
        self.assertTrue(any("Moves: 1. e4" in c.value for c in at.caption))

    def test_an_illegal_drop_changes_nothing(self) -> None:
        at, board, engine = start()
        calls = len(engine.calls)
        board.drop("e2e5")
        at.run()
        self.assertEqual(box(at), START)
        self.assertEqual(len(engine.calls), calls)
        board.drop("e7e5")  # Black's pawn, White to move
        at.run()
        self.assertEqual(box(at), START)

    def test_nonsense_from_the_browser_is_ignored(self) -> None:
        at, board, _ = start()
        for junk in ({"move": "zz", "id": "a"}, {"id": "b"}, "e2e4", 7, {"move": None, "id": "c"}):
            board.event = junk
            at.run()
            self.assertFalse(at.exception, junk)
            self.assertEqual(box(at), START, junk)

    def test_the_same_drop_is_not_played_twice_when_the_page_reruns(self) -> None:
        at, board, _ = start()
        board.drop("e2e4")
        at.run()
        at.sidebar.slider[0].set_value(9).run()  # any rerun: the component still reports the old drop
        at.sidebar.slider[0].set_value(10).run()
        self.assertEqual(box(at), AFTER_E4)
        self.assertEqual(at.session_state["played"], ["e2e4"])

    def test_a_game_can_be_played_with_castling_en_passant_and_promotion(self) -> None:
        at, board, _ = start()
        for uci in ("e2e4", "a7a6", "e4e5", "d7d5", "e5d6"):  # the last is en passant
            board.drop(uci)
            at.run()
        self.assertEqual(box(at), "rnbqkbnr/1pp1pppp/p2P4/8/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3")
        at.text_input[0].set_value("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1").run()
        board.drop("e1c1")
        at.run()
        self.assertEqual(box(at), "r3k2r/8/8/8/8/8/8/2KR3R b kq - 1 1")
        at.text_input[0].set_value("8/P6k/8/8/8/8/8/K7 w - - 0 1").run()
        self.assertIn("a7a8n", board.shown[-1]["legal"])  # every promotion is offered
        board.drop("a7a8n")
        at.run()
        self.assertEqual(box(at), "N7/7k/8/8/8/8/8/K7 b - - 0 1")

    def test_a_finished_game_shows_its_result_and_asks_the_engine_nothing_more(self) -> None:
        at, board, engine = start()
        for uci in ("f2f3", "e7e5", "g2g4", "d8h4"):
            board.drop(uci)
            at.run()
        self.assertIn("checkmate", at.success[0].value)
        calls = len(engine.calls)
        at.run()
        self.assertEqual(len(engine.calls), calls)
        self.assertEqual(board.shown[-1]["legal"], [])


class AnalysisReuseTests(unittest.TestCase):
    def test_a_position_is_analysed_once_per_setting_however_often_the_page_reruns(self) -> None:
        at, board, engine = start()
        self.assertEqual(len(engine.calls), 1)
        board.drop("e2e5")
        at.run()
        button(at, "Reset to start position").click().run()
        self.assertEqual(len(engine.calls), 1)
        at.sidebar.slider[0].set_value(8).run()  # a different depth is a different question
        self.assertEqual(len(engine.calls), 2)
        board.drop("e2e4")
        at.run()
        button(at, "Take back").click().run()
        self.assertEqual(len(engine.calls), 3)  # the start position at depth 8 was analysed before the move; e4 once

    def test_a_failed_analysis_is_not_remembered(self) -> None:
        board, attempts = StandInBoard(), []

        def flaky(fen, **kwargs):
            attempts.append(fen)
            if len(attempts) == 1:
                raise el.EngineError("The engine did not answer within 60 seconds.")
            return [LINE]
        at = AppTest.from_file(APP, default_timeout=30)
        at.session_state["board_component"] = board
        at.session_state["analysis_provider"] = flaky
        at.run()
        self.assertTrue(at.error)
        at.run()
        self.assertFalse(at.error)
        self.assertEqual(len(attempts), 2)


class TakeBackAndResetTests(unittest.TestCase):
    def test_take_back_undoes_one_move_at_a_time_and_the_box_follows(self) -> None:
        at, board, engine = start()
        for uci in ("e2e4", "e7e5"):
            board.drop(uci)
            at.run()
        button(at, "Take back").click().run()
        self.assertEqual(box(at), AFTER_E4)
        self.assertEqual(board.shown[-1]["fen"], AFTER_E4)
        self.assertEqual(len(at.table), 1)
        self.assertEqual(at.session_state["played"], ["e2e4"])
        button(at, "Take back").click().run()
        self.assertEqual(box(at), START)
        self.assertTrue(button(at, "Take back").disabled)

    def test_a_take_back_is_not_undone_by_the_component_repeating_its_last_drop(self) -> None:
        at, board, _ = start()
        board.drop("e2e4")
        at.run()
        button(at, "Take back").click().run()
        at.run()
        self.assertEqual(box(at), START)

    def test_the_same_move_can_be_played_again_after_a_take_back(self) -> None:
        at, board, _ = start()
        board.drop("e2e4")
        at.run()
        button(at, "Take back").click().run()
        board.drop("e2e4")  # a new drop has a new id
        at.run()
        self.assertEqual(box(at), AFTER_E4)

    def test_reset_returns_to_the_start_position_from_anywhere(self) -> None:
        at, board, _ = start()
        at.text_input[0].set_value("4k3/8/8/8/8/8/8/4K2R w K - 0 1").run()
        board.drop("h1h8")
        at.run()
        button(at, "Reset to start position").click().run()
        self.assertEqual(box(at), START)
        self.assertEqual(at.session_state["played"], [])
        self.assertTrue(button(at, "Take back").disabled)

    def test_take_back_goes_back_to_a_typed_position_and_no_further(self) -> None:
        at, board, _ = start()
        typed = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
        at.text_input[0].set_value(typed).run()
        board.drop("e2e4")
        at.run()
        button(at, "Take back").click().run()
        self.assertEqual(box(at), typed)
        self.assertTrue(button(at, "Take back").disabled)


class ConsistencyTests(unittest.TestCase):
    def test_typing_a_position_after_moves_starts_again_from_it(self) -> None:
        at, board, _ = start()
        clock = Clock()
        at.session_state["clock"] = clock
        board.drop("e2e4")
        at.run()
        clock.now = 10.0                      # typing takes a moment; an instant "echo" of the old text is a different thing
        at.text_input[0].set_value(START).run()
        self.assertEqual(at.session_state["played"], [])
        self.assertEqual(board.shown[-1]["fen"], START)

    def test_an_invalid_typed_position_hides_the_board_and_recovers_when_fixed(self) -> None:
        at, board, engine = start()
        shown, calls = len(board.shown), len(engine.calls)
        at.text_input[0].set_value("8/8/8/8/8/8/8/4k3 w - - 0 1").run()
        self.assertIn("White has no king", at.error[0].value)
        self.assertEqual((len(board.shown), len(engine.calls)), (shown, calls))
        at.text_input[0].set_value(START).run()
        self.assertFalse(at.error)
        self.assertEqual(board.shown[-1]["fen"], START)

    def test_the_study_note_stays_first_through_every_move_and_button(self) -> None:
        at, board, _ = start()
        for step in range(3):
            board.drop(["e2e4", "e7e5", "g1f3"][step])
            at.run()
            self.assertIn("study and analysis only", at.info[0].value.lower())
            self.assertEqual(at.main[1].type, "info")
        button(at, "Take back").click().run()
        self.assertEqual(at.main[1].type, "info")

    def test_the_position_box_always_matches_the_board_shown(self) -> None:
        at, board, _ = start()
        for uci in ("d2d4", "d7d5", "c2c4"):
            board.drop(uci)
            at.run()
            self.assertEqual(box(at), board.shown[-1]["fen"])
        button(at, "Take back").click().run()
        self.assertEqual(box(at), board.shown[-1]["fen"])


if __name__ == "__main__":
    unittest.main()
