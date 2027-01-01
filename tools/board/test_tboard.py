"""Behaviour tests for the clean-room board. Run:  python test_tboard.py

Tests go through the public interface only: a FEN in, legal moves out, a move made, perft counts.
python-chess (GPL) is used here as an independent oracle and nowhere else.
"""
from __future__ import annotations

import glob
import random
import subprocess
import sys
import unittest
from pathlib import Path

import tboard as tb

try:
    import chess  # GPL-3.0: used here, as an independent oracle, and nowhere else in this module
except ImportError:  # pragma: no cover
    chess = None

GAMES = r"C:\data\tacktixs\data\games\gap300-all\band=1500\split=test\*.parquet"
ENGINE = Path(r"C:\\data\\tacktixs\\target\\release\\tacktixs.exe")
OPENINGS = Path(r"C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\app\tests\data\openings.epd")

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
START_MOVES = sorted(
    "a2a3 a2a4 b2b3 b2b4 c2c3 c2c4 d2d3 d2d4 e2e3 e2e4 f2f3 f2f4 g2g3 g2g4 h2h3 h2h4 b1a3 b1c3 g1f3 g1h3".split())


def ucis(board: tb.Board) -> list[str]:
    return sorted(m.uci() for m in board.legal_moves())


class FirstSliceTests(unittest.TestCase):
    def test_the_start_position_has_the_twenty_known_moves(self) -> None:
        self.assertEqual(ucis(tb.Board()), START_MOVES)

    def test_a_fen_round_trips(self) -> None:
        for fen in (START_FEN, "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
                    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 12 40", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1"):
            self.assertEqual(tb.Board(fen).fen(), fen)

    def test_a_move_changes_the_side_to_move_and_the_fen(self) -> None:
        board = tb.Board()
        board.push_uci("e2e4")
        self.assertEqual(board.turn, tb.BLACK)
        # nobody can capture on e3, so, like python-chess, the FEN leaves the square out
        self.assertEqual(board.fen(), "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")
        self.assertEqual(board.ep_square, tb.parse_square("e3"))  # the raw square is still recorded

    def test_taking_a_move_back_restores_everything(self) -> None:
        board = tb.Board("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1")
        before = board.fen()
        for move in board.legal_moves():
            board.push(move)
            board.pop()
            self.assertEqual(board.fen(), before, move.uci())

    def test_an_illegal_move_is_refused_and_leaves_the_board_alone(self) -> None:
        board = tb.Board()
        with self.assertRaises(tb.IllegalMove):
            board.push_uci("e2e5")
        with self.assertRaises(ValueError):
            board.push_uci("nonsense")
        self.assertEqual(board.fen(), START_FEN)

    def test_a_malformed_fen_is_refused_with_a_reason(self) -> None:
        bad = {
            "": "empty", "8/8/8/8/8/8/8/8": "fields", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP w KQkq - 0 1": "ranks",
            "rnbqkbnr/pppppppp/9/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1": "files",
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNX w KQkq - 0 1": "piece",
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR x KQkq - 0 1": "side",
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - x 1": "clock",
            "8/8/8/8/8/8/8/4K3 w - - 0 1": "king",
        }
        for fen, why in bad.items():
            with self.subTest(why), self.assertRaises(tb.InvalidFen):
                tb.Board(fen)


class SpecialRuleTests(unittest.TestCase):
    def test_castling_both_ways_moves_the_rook_too(self) -> None:
        board = tb.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        self.assertIn("e1g1", ucis(board))
        self.assertIn("e1c1", ucis(board))
        board.push_uci("e1g1")
        self.assertEqual(board.fen(), "r3k2r/8/8/8/8/8/8/R4RK1 b kq - 1 1")
        board.push_uci("e8c8")
        self.assertEqual(board.fen(), "2kr3r/8/8/8/8/8/8/R4RK1 w - - 2 2")

    def test_castling_may_not_pass_through_an_attacked_square(self) -> None:
        board = tb.Board("r3k2r/8/8/8/8/8/5r2/R3K2R w KQkq - 0 1")  # a rook on f2 covers f1
        self.assertNotIn("e1g1", ucis(board))
        self.assertIn("e1c1", ucis(board))

    def test_castling_may_not_start_in_check_or_run_through_pieces(self) -> None:
        self.assertFalse({"e1g1", "e1c1"} & set(ucis(tb.Board("4k3/8/8/8/8/8/4r3/R3K2R w KQ - 0 1"))))
        self.assertNotIn("e1c1", ucis(tb.Board("4k3/8/8/8/8/8/8/RN2K2R w KQ - 0 1")))

    def test_a_captured_rook_takes_its_castling_right_with_it(self) -> None:
        board = tb.Board("r3k2r/8/8/8/8/8/6B1/R3K2R w KQkq - 0 1")
        board.push_uci("g2a8")  # the bishop takes the a8 rook
        self.assertEqual(board.fen().split()[2], "KQk")

    def test_en_passant_takes_the_pawn_beside(self) -> None:
        board = tb.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertIn("e5d6", ucis(board))
        board.push_uci("e5d6")
        self.assertEqual(board.fen(), "4k3/8/3P4/8/8/8/8/4K3 b - - 0 1")
        self.assertNotIn("e5d6", ucis(tb.Board("4k3/8/8/3pP3/8/8/8/4K3 w - - 0 1")))  # no square, no capture

    def test_en_passant_that_exposes_the_king_along_the_rank_is_not_legal(self) -> None:
        self.assertNotIn("e5d6", ucis(tb.Board("4k3/8/8/K2pP2r/8/8/8/8 w - d6 0 1")))

    def test_a_pawn_reaching_the_last_rank_chooses_a_piece(self) -> None:
        board = tb.Board("1n5k/2P5/8/8/8/8/8/K7 w - - 0 1")
        from_c7 = sorted(m for m in ucis(board) if m.startswith("c7"))
        self.assertEqual(from_c7, sorted(f"c7{target}{piece}" for target in ("c8", "b8") for piece in "qrbn"))
        board.push_uci("c7b8n")
        self.assertEqual(board.piece_at(tb.parse_square("b8")), tb.Piece(tb.KNIGHT, tb.WHITE))

    def test_no_legal_move_in_mate_and_in_stalemate(self) -> None:
        self.assertEqual(ucis(tb.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")), [])  # fool's mate
        self.assertEqual(ucis(tb.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")), [])  # stalemate

    def test_a_pinned_piece_may_only_move_along_the_pin(self) -> None:
        pinned_knight = tb.Board("4k3/8/8/8/8/4r3/4N3/4K3 w - - 0 1")  # the rook on e3 pins the knight to the king
        self.assertEqual([m for m in ucis(pinned_knight) if m.startswith("e2")], [])
        pinned_rook = tb.Board("4r1k1/8/8/8/8/8/4R3/4K3 w - - 0 1")  # a rook pinned on a file keeps the file
        self.assertEqual(sorted(m for m in ucis(pinned_rook) if m.startswith("e2")),
                         sorted(f"e2e{r}" for r in range(3, 9)))

    def test_in_check_only_answers_to_the_check_are_legal(self) -> None:
        board = tb.Board("4k3/8/8/8/8/8/4r3/R3K3 w - - 0 1")
        self.assertTrue(board.is_check())
        self.assertEqual(ucis(board), sorted(["e1d1", "e1f1", "e1e2"]))  # step aside or take the rook


# Published perft counts. Other test files import this table, never the test class (unittest would run it again there).
PERFT_CASES = [
    ("start", START_FEN, [20, 400, 8_902, 197_281, 4_865_609]),
    ("kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", [48, 2_039, 97_862, 4_085_603]),
    ("position 3", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", [14, 191, 2_812, 43_238, 674_624]),
    ("position 4", "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", [6, 264, 9_467, 422_333]),
    ("position 4 mirrored", "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1", [6, 264, 9_467, 422_333]),
    ("position 5", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", [44, 1_486, 62_379, 2_103_487]),
    ("position 6", "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", [46, 2_079, 89_890, 3_894_594]),
]


class PerftTests(unittest.TestCase):
    """Counts published at https://www.chessprogramming.org/Perft_Results. The engine's tests check every depth that
    counts under 5 million nodes; so do these (slow: about a minute and a half in total)."""

    CASES = PERFT_CASES

    def test_reference_counts(self) -> None:
        for name, fen, counts in self.CASES:
            for depth, expected in enumerate(counts, start=1):
                with self.subTest(position=name, depth=depth):
                    self.assertEqual(tb.perft(tb.Board(fen), depth), expected)

    def test_perft_leaves_the_board_as_it_found_it(self) -> None:
        board = tb.Board(self.CASES[1][1])
        tb.perft(board, 2)
        self.assertEqual(board.fen(), self.CASES[1][1])


@unittest.skipIf(chess is None, "python-chess is the oracle for these tests")
class DifferentialTests(unittest.TestCase):
    """The board must agree with python-chess on every position it is shown."""

    def assert_same(self, mine: tb.Board, theirs, where: str) -> None:
        self.assertEqual(ucis(mine), sorted(m.uci() for m in theirs.legal_moves), where)
        self.assertEqual(mine.fen(), theirs.fen(), where)
        self.assertEqual(mine.is_check(), theirs.is_check(), where)

    def test_random_playouts_from_the_reference_positions(self) -> None:
        rng = random.Random(2026)
        starts = [fen for _, fen, _ in PerftTests.CASES]
        positions = 0
        for fen in starts:
            for game in range(10):
                mine, theirs, played = tb.Board(fen), chess.Board(fen), 0
                for ply in range(120):
                    self.assert_same(mine, theirs, f"{fen} game {game} ply {ply}")
                    positions += 1
                    moves = list(theirs.legal_moves)
                    if not moves:
                        break
                    move = rng.choice(moves)
                    theirs.push(move)
                    mine.push_uci(move.uci())
                    played += 1
                for _ in range(played):
                    mine.pop()
                self.assertEqual(mine.fen(), tb.Board(fen).fen(), "taking every move back restores the start")
        self.assertGreater(positions, 4000)

    def test_real_games_from_lichess(self) -> None:
        files = sorted(glob.glob(GAMES))
        if not files:
            self.skipTest("the Lichess game data is not on this machine")
        import pyarrow.parquet as pq
        games = pq.read_table(files[0], columns=["moves"]).slice(0, 150).column("moves").to_pylist()
        positions = 0
        for index, san_moves in enumerate(games):
            mine, theirs = tb.Board(), chess.Board()
            for ply, san in enumerate(san_moves.split()):
                self.assert_same(mine, theirs, f"game {index} ply {ply}")
                positions += 1
                move = theirs.parse_san(san)
                theirs.push(move)
                mine.push_uci(move.uci())
            self.assert_same(mine, theirs, f"game {index} end")
        self.assertGreater(positions, 5000)

    def test_opening_book_positions(self) -> None:
        if not OPENINGS.exists():
            self.skipTest("the fastchess opening book is not on this machine")
        lines = [line.strip() for line in OPENINGS.read_text().splitlines() if line.strip()]
        for line in lines:
            fen = line.split(";")[0].strip()
            self.assert_same(tb.Board(fen), chess.Board(fen), fen)
        self.assertGreater(len(lines), 50)


class EngineOracleTests(unittest.TestCase):
    """The Rust engine's own `go perft` is a second, independent check, with a count per first move."""

    def test_per_move_counts_match_the_engine(self) -> None:
        if not ENGINE.exists():
            self.skipTest("the release engine is not built on this machine")
        for name, fen, _ in PerftTests.CASES:
            run = subprocess.run([str(ENGINE)], input=f"position fen {fen}\ngo perft 3\nquit\n", capture_output=True,
                                 text=True, timeout=60, check=True)
            theirs = {}
            for line in run.stdout.splitlines():
                key, _, count = line.partition(": ")
                if count.isdigit() and key != "Nodes searched":
                    theirs[key] = int(count)
            self.assertEqual(tb.divide(tb.Board(fen), 3), theirs, name)


class HumanModeInterfaceTests(unittest.TestCase):
    """The few names Human Mode and the opponent-model encoding use (ticket #56)."""

    def test_a_game_can_be_played_in_san_and_reports_when_it_is_over(self) -> None:
        board = tb.Board()
        for san in ("f3", "e5", "g4", "Qh4#"):
            board.push_san(san)
        self.assertTrue(board.is_game_over())
        self.assertFalse(tb.Board().is_game_over())
        self.assertTrue(tb.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1").is_game_over())  # bare kings: a dead position

    def test_a_move_names_its_squares_the_way_the_model_encoding_reads_them(self) -> None:
        move = tb.Move.from_uci("e7e8n")
        self.assertEqual((move.from_square, move.to_square, move.promotion), (52, 60, 2))

    def test_an_impossible_position_can_be_read_to_be_described(self) -> None:
        with self.assertRaises(tb.InvalidFen):
            tb.Board("8/8/8/8/8/8/8/4k3 w - - 0 1")
        board = tb.Board.lenient("8/8/8/8/8/8/8/4k3 w - - 0 1")
        self.assertEqual(board.problems(), ["White has no king."])

    def test_en_passant_counts_only_when_the_capture_can_really_be_made(self) -> None:
        board = tb.Board()
        board.push_san("e4")
        self.assertFalse(board.has_legal_en_passant())
        capturable = tb.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertTrue(capturable.has_legal_en_passant())


class LicenceRuleTests(unittest.TestCase):
    def test_importing_the_board_loads_no_gpl_chess_library(self) -> None:
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import tboard; tboard.Board().legal_moves(); "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in ('chess', 'shakmaty')))")
        run = subprocess.run([sys.executable, "-I", "-c", code, str(Path(__file__).parent)],
                             capture_output=True, text=True, check=True)
        self.assertEqual(run.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
