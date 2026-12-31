"""Move notation (SAN) for the clean-room board. Run:  python test_notation.py

python-chess (GPL) is only an oracle here: the real Lichess games carry SAN with check and mate marks, and
python-chess writes SAN for random playouts.
"""
from __future__ import annotations

import glob
import random
import unittest

import tboard as tb
from test_tboard import GAMES, PerftTests

try:
    import chess
except ImportError:  # pragma: no cover
    chess = None


def san_of(fen: str, uci: str) -> str:
    board = tb.Board(fen)
    return board.san(tb.Move.from_uci(uci))


class WrittenNotationTests(unittest.TestCase):
    def test_plain_moves(self) -> None:
        self.assertEqual(san_of(tb.STARTING_FEN, "e2e4"), "e4")
        self.assertEqual(san_of(tb.STARTING_FEN, "g1f3"), "Nf3")

    def test_captures_name_the_pawn_file(self) -> None:
        self.assertEqual(san_of("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", "e4d5"), "exd5")
        self.assertEqual(san_of("4k3/8/8/8/3q4/8/8/3RK3 w - - 0 1", "d1d4"), "Rxd4")

    def test_castling(self) -> None:
        fen = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
        self.assertEqual(san_of(fen, "e1g1"), "O-O")
        self.assertEqual(san_of(fen, "e1c1"), "O-O-O")

    def test_en_passant_and_promotion(self) -> None:
        self.assertEqual(san_of("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6"), "exd6")
        self.assertEqual(san_of("7k/P7/8/8/8/8/8/K7 w - - 0 1", "a7a8q"), "a8=Q+")
        self.assertEqual(san_of("1n5k/2P5/8/8/8/8/8/K7 w - - 0 1", "c7b8n"), "cxb8=N")

    def test_check_and_mate_marks(self) -> None:
        self.assertEqual(san_of("4k3/8/8/8/8/8/8/R3K3 w - - 0 1", "a1a8"), "Ra8+")   # check, but the king can step away
        self.assertEqual(san_of("6k1/5ppp/8/8/8/8/8/R3K3 w - - 0 1", "a1a8"), "Ra8#")  # back-rank mate
        self.assertEqual(san_of("rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq g3 0 2", "d8h4"), "Qh4#")

    def test_two_pieces_that_can_go_to_one_square_are_told_apart(self) -> None:
        self.assertEqual(san_of("4k3/8/8/8/8/5N2/8/1N2K3 w - - 0 1", "b1d2"), "Nbd2")  # different files: the file
        self.assertEqual(san_of("4k3/8/8/R7/8/8/8/R3K3 w - - 0 1", "a1a3"), "R1a3")    # same file: the rank
        self.assertEqual(san_of("4k3/8/8/R7/8/8/8/R3K3 w - - 0 1", "a5a3"), "R5a3")
        # queens on h4, h1 and e4 can all reach e1: e4 needs only its file, h1 only its rank, h4 both
        queens = "6k1/8/8/8/4Q2Q/8/K7/7Q w - - 0 1"
        self.assertEqual(san_of(queens, "e4e1"), "Qee1")
        self.assertEqual(san_of(queens, "h1e1"), "Q1e1")
        self.assertEqual(san_of(queens, "h4e1"), "Qh4e1")

    def test_a_move_that_is_not_legal_cannot_be_written(self) -> None:
        with self.assertRaises(tb.IllegalMove):
            tb.Board().san(tb.Move.from_uci("e2e5"))


class ReadNotationTests(unittest.TestCase):
    def test_reads_what_it_writes(self) -> None:
        for _, fen, _ in PerftTests.CASES:
            board = tb.Board(fen)
            for move in board.legal_moves():
                self.assertEqual(board.parse_san(board.san(move)), move, (fen, move.uci()))

    def test_accepts_the_usual_variations(self) -> None:
        board = tb.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        self.assertEqual(board.parse_san("0-0").uci(), "e1g1")
        self.assertEqual(board.parse_san("O-O-O+").uci(), "e1c1")
        self.assertEqual(tb.Board().parse_san("Nf3!?").uci(), "g1f3")

    def test_refuses_what_is_ambiguous_or_impossible(self) -> None:
        board = tb.Board("4k3/8/8/8/8/5N2/8/1N2K3 w - - 0 1")
        for text in ("Nd2", "Nc6", "e9", "", "Kxe9"):
            with self.subTest(text), self.assertRaises(ValueError):
                board.parse_san(text)


@unittest.skipIf(chess is None, "python-chess is the oracle for these tests")
class DifferentialNotationTests(unittest.TestCase):
    def test_real_games_are_written_exactly_as_lichess_wrote_them(self) -> None:
        files = sorted(glob.glob(GAMES))
        if not files:
            self.skipTest("the Lichess game data is not on this machine")
        import pyarrow.parquet as pq
        games = pq.read_table(files[0], columns=["moves"]).slice(0, 300).column("moves").to_pylist()
        count = 0
        for index, text in enumerate(games):
            board = tb.Board()
            for ply, san in enumerate(text.split()):
                move = board.parse_san(san)
                self.assertEqual(board.san(move), san, f"game {index} ply {ply}")
                board.push(move)
                count += 1
        self.assertGreater(count, 10_000)

    def test_random_playouts_match_python_chess(self) -> None:
        rng = random.Random(7)
        for _, fen, _ in PerftTests.CASES:
            for _ in range(8):
                mine, theirs = tb.Board(fen), chess.Board(fen)
                for _ply in range(100):
                    moves = list(theirs.legal_moves)
                    if not moves:
                        break
                    move = rng.choice(moves)
                    self.assertEqual(mine.san(tb.Move.from_uci(move.uci())), theirs.san(move), theirs.fen())
                    theirs.push(move)
                    mine.push_uci(move.uci())


if __name__ == "__main__":
    unittest.main()
