"""Which positions can really arise, and why not. Run:  python test_validity.py

`fen_problems(text)` returns plain-language reasons (empty when the position is fine). python-chess (GPL) is only
an oracle here: its own verdict is compared on thousands of deliberately scrambled positions.
"""
from __future__ import annotations

import random
import unittest

import tboard as tb
from test_tboard import PerftTests, START_FEN

try:
    import chess
except ImportError:  # pragma: no cover
    chess = None


def reasons(fen: str) -> str:
    return " | ".join(tb.fen_problems(fen))


class ReasonTests(unittest.TestCase):
    def test_real_positions_have_no_problems(self) -> None:
        for _, fen, _ in PerftTests.CASES:
            self.assertEqual(tb.fen_problems(fen), [], fen)
        self.assertTrue(tb.Board().is_valid())

    def test_each_impossible_position_says_why_in_words(self) -> None:
        cases = {
            "no white king": ("4k3/8/8/8/8/8/8/8 w - - 0 1", "White has no king"),
            "no black king": ("8/8/8/8/8/8/8/4K3 w - - 0 1", "Black has no king"),
            "two kings": ("4k3/8/8/8/8/8/8/3KK3 w - - 0 1", "White has more than one king"),
            "pawn on a back rank": ("4k3/8/8/8/8/8/8/P3K3 w - - 0 1", "pawns on the first or eighth rank"),
            "side not to move in check": ("4k3/8/8/8/8/8/4R3/4K3 w - - 0 1", "not to move is in check"),
            "three checkers": ("4k3/8/8/8/1b6/3n1n2/8/4K3 w - - 0 1", "in check by more than two"),
            "two knights checking": ("4k3/8/8/8/8/3n1n2/8/4K3 w - - 0 1", "no single move"),
            "nine pawns": ("4k3/pppppppp/p7/8/8/8/8/4K3 b - - 0 1", "at most 8"),
            "castling without the rook": ("4k3/8/8/8/8/8/8/4K3 w K - 0 1", "castling"),
            "en passant on a bad square": ("4k3/8/8/8/8/8/8/4K3 w - e4 0 1", "en-passant"),
            "en passant square occupied": ("4k3/8/8/8/7P/7N/8/4K3 b - h3 0 1", "en-passant"),
            "checkers on both sides of the king": ("3Q4/4k3/5P2/8/8/8/8/4K3 b - - 0 1", "no single move"),
            "a pawn that just moved cannot explain the check": ("4k3/8/8/4p3/7b/8/8/4K3 w - e6 0 1", "cannot be the cause"),
            "malformed text": ("not a fen", "FEN"),
        }
        for name, (fen, words) in cases.items():
            with self.subTest(name):
                self.assertIn(words.lower(), reasons(fen).lower(), reasons(fen))

    def test_a_position_can_have_several_problems_and_all_are_listed(self) -> None:
        text = reasons("8/8/8/8/8/8/8/P7 w K - 0 1").lower()
        for words in ("no king", "pawns on the first or eighth rank", "castling"):
            self.assertIn(words, text)

    def test_a_board_can_report_its_own_problems(self) -> None:
        board = tb.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 0 1")
        self.assertFalse(board.is_valid())
        self.assertTrue(board.problems())


@unittest.skipIf(chess is None, "python-chess is the oracle for these tests")
class DifferentialValidityTests(unittest.TestCase):
    """Take real positions, damage them at random, and check we agree with python-chess on valid or not."""

    @staticmethod
    def scrambled(rng: random.Random):
        _, fen, _ = rng.choice(PerftTests.CASES)
        board = chess.Board(fen)
        for _ in range(rng.randint(0, 40)):
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rng.choice(moves))
        for _ in range(rng.randint(0, 3)):
            kind = rng.randrange(7)
            square = rng.randrange(64)
            if kind == 0:
                board.remove_piece_at(square)
            elif kind == 1:
                board.set_piece_at(square, chess.Piece(rng.randint(1, 6), rng.random() < 0.5))
            elif kind == 2:
                board.turn = not board.turn
            elif kind == 3:
                board.ep_square = rng.choice([None, square])
            elif kind == 4:
                board.castling_rights = rng.choice([chess.BB_CORNERS, 0, chess.BB_A1 | chess.BB_H8])
            elif kind == 5:
                board.set_piece_at(square, chess.Piece(chess.PAWN, rng.random() < 0.5))
            else:
                board.set_piece_at(square, chess.Piece(chess.QUEEN, rng.random() < 0.5))
        return board.fen(en_passant="fen")

    def test_agrees_with_python_chess_on_scrambled_positions(self) -> None:
        rng = random.Random(11)
        disagreements, valid, invalid = [], 0, 0
        for _ in range(4000):
            fen = self.scrambled(rng)
            theirs = chess.Board(fen).is_valid()
            mine = not tb.fen_problems(fen)
            valid += theirs
            invalid += not theirs
            if mine != theirs:
                disagreements.append((fen, mine, theirs, tb.fen_problems(fen), str(chess.Board(fen).status())))
        self.assertGreater(valid, 300, "the test needs real valid positions too")
        self.assertGreater(invalid, 300, "and real invalid ones")
        self.assertEqual(disagreements[:5], [])


if __name__ == "__main__":
    unittest.main()
