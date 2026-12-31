"""The analysis board at the page seam: Streamlit's app tester drives the real page with a stand-in engine answer.

Run:  python test_app.py   (needs `streamlit` from the project's Python environment)
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import engine_lines as el

APP = str(Path(__file__).resolve().parent / "app.py")
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"


def stand_in(*lines: el.EngineLine):
    calls: list[dict] = []

    def provider(fen: str, **kwargs):
        calls.append({"fen": fen, **kwargs})
        return list(lines)
    provider.calls = calls
    return provider


GOOD = (el.EngineLine(1, 12, 31, None, ("e2e4", "e7e5", "g1f3")), el.EngineLine(2, 12, 24, None, ("d2d4", "d7d5")))


def page(provider=None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    if provider is not None:
        at.session_state["analysis_provider"] = provider
    return at


def study_note_is_first(at: AppTest) -> bool:
    return bool(at.info) and "study and analysis only" in at.info[0].value.lower() and at.main[1].type == "info"


class StudyNoteTests(unittest.TestCase):
    """The note is on the page in every state: empty, valid, invalid, analysing, error, game over."""

    def check(self, at: AppTest) -> None:
        self.assertFalse(at.exception, at.exception)
        self.assertTrue(study_note_is_first(at))

    def test_a_valid_position(self) -> None:
        self.check(page(stand_in(*GOOD)).run())

    def test_an_empty_box(self) -> None:
        at = page(stand_in(*GOOD)).run()
        self.check(at.text_input[0].set_value("").run())

    def test_an_invalid_position(self) -> None:
        at = page(stand_in(*GOOD)).run()
        self.check(at.text_input[0].set_value("nonsense").run())

    def test_the_engine_failing(self) -> None:
        def broken(fen, **kwargs):
            raise el.EngineError("The engine did not answer within 60 seconds.")
        self.check(page(broken).run())

    def test_the_engine_not_being_set_up(self) -> None:
        saved = {k: os.environ.pop(k, None) for k in ("TACKTIXS_ENGINE", "TACKTIXS_NET")}
        os.environ["TACKTIXS_ENGINE"] = r"Z:\nowhere\tacktixs.exe"
        try:
            at = page().run()
            self.check(at)
            self.assertTrue(at.error)
        finally:
            os.environ.pop("TACKTIXS_ENGINE", None)
            for key, value in saved.items():
                if value is not None:
                    os.environ[key] = value

    def test_a_finished_game(self) -> None:
        at = page(stand_in(*GOOD)).run()
        self.check(at.text_input[0].set_value("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1").run())

    def test_it_is_in_place_before_the_engine_is_called(self) -> None:
        """While the engine works the page has already drawn everything above it, the note included."""
        seen = []

        def provider(fen, **kwargs):
            seen.append("called")
            return list(GOOD)
        at = page(provider).run()
        self.assertEqual(seen, ["called"])
        self.assertTrue(study_note_is_first(at))


class PositionTests(unittest.TestCase):
    def test_the_start_position_is_analysed_and_the_lines_are_shown(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(provider.calls[0]["fen"], "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        rows = at.table[0].value
        self.assertEqual(list(rows["Score"]), ["+0.31", "+0.24"])
        self.assertEqual(rows["Line"][0], "1. e4 e5 2. Nf3")
        self.assertEqual(rows["Line"][1], "1. d4 d5")
        self.assertFalse(at.error)

    def test_scores_are_from_whites_point_of_view_when_black_is_to_move(self) -> None:
        black_line = el.EngineLine(1, 10, -40, None, ("e7e5", "g1f3"))  # engine: 0.40 pawns better for Black
        at = page(stand_in(black_line)).run()
        at.text_input[0].set_value(AFTER_E4).run()
        rows = at.table[0].value
        self.assertEqual(rows["Score"][0], "+0.40")
        self.assertEqual(rows["Line"][0], "1... e5 2. Nf3")

    def test_a_mate_is_written_as_a_hash_and_signed_for_the_side_that_mates(self) -> None:
        mate = el.EngineLine(1, 8, None, 2, ("a1a8",))
        at = page(stand_in(mate)).run()
        self.assertEqual(at.table[0].value["Score"][0], "#2")
        at.text_input[0].set_value("6k1/5ppp/8/8/8/8/8/R5K1 b - - 0 1").run()
        self.assertEqual(at.table[0].value["Score"][0], "#-2")

    def test_the_sidebar_controls_reach_the_engine(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        at.sidebar.slider[0].set_value(7).run()
        at.sidebar.slider[1].set_value(2).run()
        self.assertEqual((provider.calls[-1]["depth"], provider.calls[-1]["count"]), (7, 2))

    def test_an_invalid_position_gives_the_reason_and_asks_the_engine_nothing(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        calls_before = len(provider.calls)
        at.text_input[0].set_value("8/8/8/8/8/8/8/4k3 w - - 0 1").run()
        self.assertIn("White has no king", at.error[0].value)
        self.assertEqual(len(provider.calls), calls_before)
        self.assertEqual(len(at.table), 0)

    def test_text_that_is_not_a_fen_says_so(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        at.text_input[0].set_value("hello").run()
        self.assertIn("not a readable FEN", at.error[0].value)
        self.assertEqual(len(at.table), 0)

    def test_an_empty_box_asks_for_a_position_and_analyses_nothing(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        calls_before = len(provider.calls)
        at.text_input[0].set_value("   ").run()
        self.assertTrue(any("Enter a position" in i.value for i in at.info))
        self.assertEqual(len(provider.calls), calls_before)

    def test_a_finished_game_says_so_and_asks_the_engine_nothing(self) -> None:
        provider = stand_in(*GOOD)
        at = page(provider).run()
        calls_before = len(provider.calls)
        at.text_input[0].set_value("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1").run()
        self.assertIn("stalemate", at.success[0].value)
        self.assertEqual(len(provider.calls), calls_before)

    def test_an_engine_failure_shows_its_reason_and_no_lines(self) -> None:
        def broken(fen, **kwargs):
            raise el.EngineError("The engine did not answer within 60 seconds.")
        at = page(broken).run()
        self.assertIn("did not answer", at.error[0].value)
        self.assertEqual(len(at.table), 0)


class ConfigurationTests(unittest.TestCase):
    def test_a_missing_engine_names_the_setting_that_fixes_it(self) -> None:
        saved = {k: os.environ.pop(k, None) for k in ("TACKTIXS_ENGINE", "TACKTIXS_NET")}
        os.environ["TACKTIXS_ENGINE"] = r"Z:\nowhere\tacktixs.exe"
        try:
            at = page().run()
            self.assertIn("TACKTIXS_ENGINE", at.error[0].value)
            self.assertEqual(len(at.table), 0)
        finally:
            os.environ.pop("TACKTIXS_ENGINE", None)
            for key, value in saved.items():
                if value is not None:
                    os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
