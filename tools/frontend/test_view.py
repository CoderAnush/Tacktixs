"""Score and line text, and the board picture. Run:  python test_view.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

import view  # noqa: E402


class ScoreTests(unittest.TestCase):
    def test_scores_are_white_positive(self) -> None:
        self.assertEqual(view.score_text(35, None, True), "+0.35")
        self.assertEqual(view.score_text(35, None, False), "-0.35")
        self.assertEqual(view.score_text(0, None, False), "+0.00")
        self.assertEqual(view.score_text(None, 3, True), "#3")
        self.assertEqual(view.score_text(None, 3, False), "#-3")
        self.assertEqual(view.score_text(None, -2, False), "#2")


class LineTests(unittest.TestCase):
    def test_move_numbers_for_white_and_for_black_to_move(self) -> None:
        self.assertEqual(view.san_line(tb.Board(), ("e2e4", "e7e5", "g1f3")), "1. e4 e5 2. Nf3")
        after_e4 = tb.Board()
        after_e4.push_san("e4")
        self.assertEqual(view.san_line(after_e4, ("e7e5", "g1f3", "b8c6")), "1... e5 2. Nf3 Nc6")

    def test_castling_promotion_and_check_are_written_as_in_a_game_score(self) -> None:
        castle = tb.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        self.assertEqual(view.san_line(castle, ("e1g1", "e8c8")), "1. O-O O-O-O")
        promo = tb.Board("7k/P7/8/8/8/8/8/K7 w - - 0 1")
        self.assertEqual(view.san_line(promo, ("a7a8q",)), "1. a8=Q+")

    def test_a_line_stops_at_the_first_illegal_move_and_long_lines_are_cut(self) -> None:
        self.assertEqual(view.san_line(tb.Board(), ("e2e4", "e2e4", "g1f3")), "1. e4")
        long = ("g1f3", "g8f6", "f3g1", "f6g8") * 5
        text = view.san_line(tb.Board(), long, limit=4)
        self.assertEqual(text, "1. Nf3 Nf6 2. Ng1 Ng8 …")


class BoardPictureTests(unittest.TestCase):
    def test_every_piece_is_drawn_once(self) -> None:
        svg = view.board_svg(tb.Board())
        self.assertEqual(sum(svg.count(g) for g in view.PIECE_GLYPHS.values()), 32)
        self.assertTrue(svg.startswith("<svg") and svg.endswith("</svg>"))
        self.assertEqual(sum(view.board_svg(tb.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")).count(g)
                             for g in view.PIECE_GLYPHS.values()), 2)


if __name__ == "__main__":
    unittest.main()
