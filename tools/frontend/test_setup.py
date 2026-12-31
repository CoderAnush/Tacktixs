"""Set up position, Open and Copy, at the page seam. A stand-in plays the part of the board component in both modes.

Run:  python test_setup.py
"""
from __future__ import annotations

import itertools
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import engine_lines as el
import loader

APP = str(Path(__file__).resolve().parent / "app.py")
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
START_PLACEMENT = START.split()[0]
LINE = el.EngineLine(1, 12, 20, None, ("e2e4",))


class StandIn:
    def __init__(self, field: str) -> None:
        self.field, self.event, self.shown, self._ids = field, None, [], itertools.count(1)

    def send(self, value: str) -> None:
        self.event = {self.field: value, "id": f"e-{next(self._ids)}"}

    def __call__(self, **kwargs):
        self.shown.append(kwargs)
        return self.event


class Engine:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, fen: str, **kwargs):
        self.calls.append(fen)
        return [LINE]


class Page:
    def __init__(self) -> None:
        self.board, self.editor, self.engine = StandIn("move"), StandIn("placement"), Engine()
        self.at = AppTest.from_file(APP, default_timeout=30)
        self.at.session_state["board_component"] = self.board
        self.at.session_state["editor_component"] = self.editor
        self.at.session_state["analysis_provider"] = self.engine
        self.at.run()

    def run(self):
        self.at.run()
        return self.at

    @property
    def box(self) -> str:
        return self.at.text_input(key="fen").value

    def edit(self, placement: str) -> None:
        self.editor.send(placement)
        self.at.run()

    def toggle(self, on: bool) -> None:
        self.at.toggle(key="editing").set_value(on).run()

    def open_text(self, text: str) -> None:
        self.at.text_area(key="paste_text").set_value(text)
        next(b for b in self.at.button if b.label == "Open").click().run()


def note_first(at: AppTest) -> bool:
    return at.main[1].type == "info" and "study and analysis only" in at.info[0].value.lower()


class PlacementTests(unittest.TestCase):
    def test_switching_on_shows_the_board_editor_with_the_current_pieces(self) -> None:
        page = Page()
        page.toggle(True)
        self.assertFalse(page.at.exception)
        self.assertEqual(page.editor.shown[-1]["placement"], START_PLACEMENT)
        self.assertEqual(page.box, START)
        self.assertTrue(page.at.text_input(key="fen").disabled)

    def test_a_placed_piece_makes_a_position_that_is_analysed(self) -> None:
        page = Page()
        page.toggle(True)
        calls = len(page.engine.calls)
        page.edit("rnbqkbnr/pppppppp/8/8/8/5N2/PPPPPPPP/RNBQKB1R")  # the g1 knight dragged to f3, one pawn too many
        self.assertEqual(page.at.text_input(key="fen").value.split()[0], "rnbqkbnr/pppppppp/8/8/8/5N2/PPPPPPPP/RNBQKB1R")
        self.assertEqual(len(page.engine.calls), calls + 1)

    def test_an_impossible_position_says_why_keeps_the_editor_and_asks_the_engine_nothing(self) -> None:
        page = Page()
        page.toggle(True)
        calls, shown = len(page.engine.calls), len(page.editor.shown)
        page.edit("rnbq1bnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")  # Black's king removed
        self.assertIn("Black has no king", page.at.error[0].value)
        self.assertEqual(len(page.engine.calls), calls)
        self.assertGreater(len(page.editor.shown), shown)  # the editor is still there to fix it
        page.edit(START_PLACEMENT)
        self.assertFalse(page.at.error)

    def test_every_reason_comes_from_the_board_module(self) -> None:
        page = Page()
        page.toggle(True)
        page.edit("4k3/8/8/8/8/8/8/P3K3")  # a pawn on the first rank, castling still ticked
        text = page.at.error[0].value
        self.assertIn("first or eighth rank", text)
        self.assertIn("Castling is allowed for a king or rook that is not on its starting square", text)

    def test_side_to_move_castling_and_en_passant_are_part_of_the_position(self) -> None:
        page = Page()
        page.toggle(True)
        page.at.radio(key="setup_turn").set_value("Black").run()
        self.assertEqual(page.box, START.replace(" w ", " b "))
        for key in ("setup_K", "setup_Q", "setup_q"):
            page.at.checkbox(key=key).set_value(False).run()
        self.assertEqual(page.box.split()[2], "k")
        page.edit("4k3/8/8/3pP3/8/8/8/4K3")
        for key in ("setup_k",):
            page.at.checkbox(key=key).set_value(False).run()
        page.at.radio(key="setup_turn").set_value("White").run()
        page.at.text_input(key="setup_ep").set_value("d6").run()
        self.assertEqual(page.box, "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertFalse(page.at.error)

    def test_a_wrong_en_passant_square_is_refused_with_its_reason(self) -> None:
        page = Page()
        page.toggle(True)
        page.at.text_input(key="setup_ep").set_value("e4").run()
        self.assertTrue(any("en-passant" in e.value for e in page.at.error))

    def test_clear_board_and_start_position_buttons(self) -> None:
        page = Page()
        page.toggle(True)
        next(b for b in page.at.button if b.label == "Clear board").click().run()
        self.assertEqual(page.box, "8/8/8/8/8/8/8/8 w - - 0 1")
        self.assertIn("has no king", page.at.error[0].value)
        next(b for b in page.at.button if b.label == "Start position").click().run()
        self.assertEqual(page.box, START)
        self.assertFalse(page.at.error)

    def test_nonsense_from_the_editor_is_ignored(self) -> None:
        page = Page()
        page.toggle(True)
        for junk in ({"placement": "xx", "id": "1"}, {"placement": "8/8/8", "id": "2"}, {"placement": None, "id": "3"},
                     {"placement": "9/8/8/8/8/8/8/8", "id": "4"}, {"placement": "8/8/8/8/8/8/8/ppppppppp", "id": "5"},
                     "rnbqkbnr", 5, {"id": "6"}):
            page.editor.event = junk
            page.run()
            self.assertFalse(page.at.exception, junk)
            self.assertEqual(page.box, START, junk)

    def test_switching_off_keeps_the_position_and_plays_it(self) -> None:
        page = Page()
        page.toggle(True)
        page.edit("4k3/8/8/8/8/8/4P3/4K3")
        for key in ("setup_K", "setup_Q", "setup_k", "setup_q"):
            page.at.checkbox(key=key).set_value(False).run()
        page.toggle(False)
        self.assertEqual(page.box, "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertEqual(page.board.shown[-1]["fen"], "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertIn("e2e4", page.board.shown[-1]["legal"])
        page.board.send("e2e4")
        page.run()
        self.assertEqual(page.box, "4k3/8/8/8/4P3/8/8/4K3 b - - 0 1")

    def test_switching_on_after_moves_starts_from_the_current_position(self) -> None:
        page = Page()
        page.board.send("e2e4")
        page.run()
        page.toggle(True)
        self.assertEqual(page.editor.shown[-1]["placement"], "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR")
        self.assertEqual(page.box.split()[1], "b")

    def test_the_study_note_is_first_while_setting_up(self) -> None:
        page = Page()
        page.toggle(True)
        self.assertTrue(note_first(page.at))
        page.edit("8/8/8/8/8/8/8/8")
        self.assertTrue(note_first(page.at))


class OpenTests(unittest.TestCase):
    def test_a_pasted_fen_becomes_the_position(self) -> None:
        page = Page()
        page.open_text("4k3/8/8/8/8/8/4P3/4K3 b - - 3 40")
        self.assertEqual(page.box, "4k3/8/8/8/8/8/4P3/4K3 b - - 3 40")
        self.assertEqual(page.board.shown[-1]["fen"], page.box)
        self.assertEqual(page.engine.calls[-1], page.box)

    def test_a_pasted_pgn_opens_its_main_line_with_comments_and_variations_skipped(self) -> None:
        page = Page()
        page.open_text('[Event "x"]\n\n1. e4 {best} e5 (1... c5 2. Nf3) 2. Nf3! Nc6 3. Bb5 a6 *')
        self.assertFalse(page.at.exception)
        self.assertEqual(page.at.session_state["played"], ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"])
        self.assertEqual(page.box, "r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4")
        messages = " ".join(m.value for m in page.at.success)
        self.assertIn("6 moves", messages)
        self.assertIn("Variations were skipped", messages)
        self.assertTrue(any("Moves: 1. e4 e5 2. Nf3 Nc6 3. Bb5 a6" in c.value for c in page.at.caption))

    def test_an_opened_game_can_be_taken_back_move_by_move(self) -> None:
        page = Page()
        page.open_text("1. e4 e5 2. Nf3")
        next(b for b in page.at.button if b.label == "Take back").click().run()
        self.assertEqual(page.at.session_state["played"], ["e2e4", "e7e5"])

    def test_text_that_cannot_be_opened_says_why_and_changes_nothing(self) -> None:
        page = Page()
        calls = len(page.engine.calls)
        for text, reason in (("1. e4 e5 2. e5", "Move 3 (e5) is not legal"), ("8/8/8/8/8/8/8/4k3 w - - 0 1", "White has no king"),
                             ("hello", "neither a FEN nor a PGN")):
            page.open_text(text)
            self.assertIn(reason, page.at.error[0].value)
            self.assertEqual(page.box, START)
        self.assertEqual(len(page.engine.calls), calls)

    def test_links_to_game_sites_are_refused_and_nothing_is_fetched(self) -> None:
        page = Page()
        for link in ("https://lichess.org/AbCdEfGh", "https://www.chess.com/game/live/12345", "lichess.org/xyz"):
            page.open_text(link)
            self.assertIn("Links to game sites are not opened", page.at.error[0].value)
            self.assertEqual(page.box, START)

    def test_opening_while_setting_up_leaves_set_up_mode_on_the_opened_position(self) -> None:
        page = Page()
        page.toggle(True)
        page.open_text("4k3/8/8/8/8/8/8/4K2R w K - 0 1")
        self.assertFalse(page.at.toggle(key="editing").value)
        self.assertEqual(page.box, "4k3/8/8/8/8/8/8/4K2R w K - 0 1")

    def test_the_page_has_no_field_for_a_link_and_no_site_access(self) -> None:
        source = (Path(APP).parent / "app.py").read_text(encoding="utf-8")
        for word in ("urllib", "requests", "http.client", "urlopen", "webbrowser", "pyautogui", "screenshot"):
            self.assertNotIn(word, source)


class CopyTests(unittest.TestCase):
    def codes(self, page: Page) -> list[str]:
        return [c.value for c in page.at.code]

    def test_the_boxes_give_the_fen_and_a_pgn_of_the_moves_played(self) -> None:
        page = Page()
        for uci in ("e2e4", "e7e5", "g1f3"):
            page.board.send(uci)
            page.run()
        fen, pgn = self.codes(page)[:2]
        self.assertEqual(fen, page.box)
        self.assertIn("1. e4 e5 2. Nf3 *", pgn)

    def test_the_pgn_given_loads_back_to_the_same_position_and_moves(self) -> None:
        page = Page()
        for uci in ("d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4"):
            page.board.send(uci)
            page.run()
        fen, pgn = self.codes(page)[:2]
        moves = list(page.at.session_state["played"])
        other = Page()
        other.open_text(pgn)
        self.assertEqual(other.box, fen)
        self.assertEqual(other.at.session_state["played"], moves)

    def test_the_fen_given_loads_back_to_the_same_position(self) -> None:
        page = Page()
        page.open_text("r3k2r/pp3ppp/2n5/8/8/2N5/PP3PPP/R3K2R b KQkq - 4 12")
        fen = self.codes(page)[0]
        other = Page()
        other.open_text(fen)
        self.assertEqual(other.box, fen)

    def test_a_game_from_a_set_up_position_round_trips(self) -> None:
        page = Page()
        page.open_text("4k3/8/8/8/8/8/4P3/4K3 b - - 0 1")
        page.board.send("e8d7")
        page.run()
        page.board.send("e2e4")
        page.run()
        fen, pgn = self.codes(page)[:2]
        self.assertIn('[FEN "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1"]', pgn)
        other = Page()
        other.open_text(pgn)
        self.assertEqual((other.box, other.at.session_state["played"]), (fen, ["e8d7", "e2e4"]))

    def test_nothing_to_copy_when_there_is_no_valid_position(self) -> None:
        page = Page()
        page.at.text_input(key="fen").set_value("nonsense").run()
        self.assertEqual(len(page.at.code), 0)

    def test_the_pgn_box_agrees_with_the_loader(self) -> None:
        page = Page()
        page.board.send("e2e4")
        page.run()
        pgn = self.codes(page)[1]
        self.assertEqual(loader.read_text(pgn).moves, ("e2e4",))


UPLOAD_SCRIPT = """
import sys
from pathlib import Path
src = Path(r"{app}").read_text(encoding="utf-8").rsplit("main()", 1)[0]   # the page's functions, without drawing the page
sys.path.insert(0, r"{here}")
exec(compile(src, "app.py", "exec"))
import streamlit as st

class Upload:
    def __init__(self, data): self.data = data
    def getvalue(self): return self.data

_init_state()
_open_upload(Upload(st.session_state["upload_bytes"]))
st.write(st.session_state["open_message"])
st.write(st.session_state["root"] + " | " + " ".join(st.session_state["played"]))
"""


class UploadTests(unittest.TestCase):
    def run_upload(self, data: bytes):
        script = UPLOAD_SCRIPT.format(app=APP, here=str(Path(APP).parent))
        at = AppTest.from_string(script, default_timeout=30)
        at.session_state["upload_bytes"] = data
        at.run()
        self.assertFalse(at.exception, at.exception)
        return [m.value for m in at.markdown]

    def test_a_pgn_file_opens_its_main_line_even_with_a_byte_order_mark(self) -> None:
        shown = self.run_upload("\ufeff[Event \"x\"]\r\n\r\n1. e4 {c} e5 (1... c5) 2. Nf3 *\r\n".encode("utf-8"))
        self.assertIn("e2e4 e7e5 g1f3", shown[-1])
        self.assertIn("Opened a game of 3 moves", shown[0])

    def test_a_binary_file_is_refused_with_a_reason(self) -> None:
        self.assertIn("not text", self.run_upload(bytes([0xff, 0xfe, 0x00, 0x80, 0x81]) * 10)[0])

    def test_a_file_that_is_too_large_is_refused(self) -> None:
        self.assertIn("too large", self.run_upload(b"1. e4 " * (loader.MAX_CHARS // 6 + 10))[0])

    def test_a_file_holding_a_site_link_is_refused(self) -> None:
        self.assertIn("Links to game sites are not opened", self.run_upload(b"https://lichess.org/abcd1234")[0])


if __name__ == "__main__":
    unittest.main()
