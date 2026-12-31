"""How a game ends: mate, stalemate, dead material, the fifty-move rule and repetition. Run:  python test_game_end.py

python-chess (GPL) is only an oracle: random playouts (some deliberately shuffling to force repetitions) and random
material are compared with its verdicts.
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

FOOLS_MATE = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"


class HandCheckedEndings(unittest.TestCase):
    def test_checkmate_names_the_winner(self) -> None:
        board = tb.Board(FOOLS_MATE)
        self.assertTrue(board.is_checkmate())
        outcome = board.outcome()
        self.assertEqual((outcome.termination, outcome.winner, outcome.result()), ("checkmate", tb.BLACK, "0-1"))

    def test_stalemate_is_a_draw(self) -> None:
        board = tb.Board(STALEMATE)
        self.assertTrue(board.is_stalemate())
        self.assertFalse(board.is_checkmate())
        self.assertEqual((board.outcome().termination, board.outcome().result()), ("stalemate", "1/2-1/2"))

    def test_a_running_game_has_no_outcome(self) -> None:
        self.assertIsNone(tb.Board().outcome())
        self.assertIsNone(tb.Board().outcome(claim_draw=True))

    def test_material_that_cannot_mate(self) -> None:
        dead = ["4k3/8/8/8/8/8/8/4K3 w - - 0 1", "4k3/8/8/8/8/8/8/3BK3 w - - 0 1", "4k3/8/8/8/8/8/8/3NK3 w - - 0 1",
                "2b1k3/8/8/8/8/8/8/3BK3 w - - 0 1"]  # bishops on the same colour of square
        alive = ["4k3/8/8/8/8/8/8/3RK3 w - - 0 1", "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1", "4k3/8/8/8/8/8/8/2NNK3 w - - 0 1",
                 "3bk3/8/8/8/8/8/8/3BK3 w - - 0 1",  # bishops on opposite colours: mate is possible with help
                 "4k3/8/8/8/8/8/8/2BNK3 w - - 0 1"]
        for fen in dead:
            with self.subTest(fen):
                self.assertTrue(tb.Board(fen).is_insufficient_material())
                self.assertEqual(tb.Board(fen).outcome().termination, "insufficient material")
        for fen in alive:
            with self.subTest(fen):
                self.assertFalse(tb.Board(fen).is_insufficient_material())

    def test_the_fifty_move_rule_is_a_claim_and_seventy_five_is_automatic(self) -> None:
        fifty = tb.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 100 80")
        self.assertTrue(fifty.is_fifty_moves())
        self.assertIsNone(fifty.outcome())
        self.assertEqual(fifty.outcome(claim_draw=True).termination, "fifty moves")
        seventy_five = tb.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 150 100")
        self.assertEqual(seventy_five.outcome().termination, "seventyfive moves")
        self.assertFalse(tb.Board("4k3/8/8/8/8/8/4R3/4K3 w - - 99 80").is_fifty_moves())

    def test_repetition_counts_the_times_a_position_has_come_up(self) -> None:
        board = tb.Board()
        shuffle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for uci in shuffle:
            board.push_uci(uci)
        self.assertFalse(board.is_repetition(3))
        self.assertTrue(board.is_repetition(2))
        for uci in shuffle:
            board.push_uci(uci)
        self.assertTrue(board.is_repetition(3))
        self.assertIsNone(board.outcome())
        self.assertEqual(board.outcome(claim_draw=True).termination, "threefold repetition")
        for uci in shuffle * 2:
            board.push_uci(uci)
        self.assertEqual(board.outcome().termination, "fivefold repetition")

    def test_taking_moves_back_takes_the_repetitions_back(self) -> None:
        board = tb.Board()
        for uci in ["g1f3", "g8f6", "f3g1", "f6g8"] * 2:
            board.push_uci(uci)
        self.assertTrue(board.is_repetition(3))
        board.pop()
        self.assertFalse(board.is_repetition(3))

    def test_a_position_with_different_castling_rights_is_a_different_position(self) -> None:
        board = tb.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        shuffle = ["a1b1", "a8b8", "b1a1", "b8a8"]  # the rooks come home, but the queenside rights are gone
        for uci in shuffle:
            board.push_uci(uci)
        self.assertEqual(board.fen().split()[2], "Kk")
        self.assertFalse(board.is_repetition(2), "the start had all four rights, so this is a new position")
        for uci in shuffle:
            board.push_uci(uci)
        self.assertTrue(board.is_repetition(2), "but the same position with rights Kk has now come up twice")

    def test_searching_for_moves_does_not_disturb_the_history(self) -> None:
        board = tb.Board()
        board.push_uci("g1f3")
        before = list(board._keys)
        board.legal_moves()
        tb.perft(board, 2)
        self.assertEqual(board._keys, before)


@unittest.skipIf(chess is None, "python-chess is the oracle for these tests")
class DifferentialEndingTests(unittest.TestCase):
    @staticmethod
    def name(outcome) -> str:
        return outcome.termination.name.lower().replace("_", " ")

    def compare(self, mine: tb.Board, theirs, where: str) -> None:
        self.assertEqual(mine.is_checkmate(), theirs.is_checkmate(), where)
        self.assertEqual(mine.is_stalemate(), theirs.is_stalemate(), where)
        self.assertEqual(mine.is_insufficient_material(), theirs.is_insufficient_material(), where)
        self.assertEqual(mine.is_fifty_moves(), theirs.is_fifty_moves(), where)
        for count in (2, 3, 5):
            self.assertEqual(mine.is_repetition(count), theirs.is_repetition(count), f"{where} x{count}")
        for claim in (False, True):
            a, b = mine.outcome(claim_draw=claim), theirs.outcome(claim_draw=claim)
            self.assertEqual(a is None, b is None, f"{where} claim={claim}")
            if a:
                self.assertEqual((a.termination, a.winner), (self.name(b), b.winner), f"{where} claim={claim}")

    def test_playouts_including_shuffles_that_repeat_positions(self) -> None:
        rng = random.Random(5)
        repeated = 0
        for _, fen, _ in PerftTests.CASES:
            for game in range(12):
                mine, theirs, history = tb.Board(fen), chess.Board(fen), []
                shuffle = game % 2 == 0
                for ply in range(160):
                    self.compare(mine, theirs, f"{fen} game {game} ply {ply}")
                    repeated += theirs.is_repetition(3)
                    moves = list(theirs.legal_moves)
                    if not moves:
                        break
                    move = rng.choice(moves)
                    if shuffle and len(history) >= 4 and rng.random() < 0.7:
                        back = chess.Move(history[-2].to_square, history[-2].from_square)  # undo our own last move
                        if back in moves:
                            move = back
                    history.append(move)
                    theirs.push(move)
                    mine.push_uci(move.uci())
        self.assertGreater(repeated, 50, "the playouts must really repeat positions")

    def test_random_material_matches_python_chess_on_dead_positions(self) -> None:
        rng = random.Random(8)
        dead = alive = 0
        for _ in range(6000):
            board = chess.Board(None)
            squares = rng.sample(range(8, 56), 8)  # keep clear of the back ranks so pawns are legal anywhere
            board.set_piece_at(squares[0], chess.Piece(chess.KING, chess.WHITE))
            board.set_piece_at(squares[1], chess.Piece(chess.KING, chess.BLACK))
            for square in squares[2:2 + rng.randint(0, 5)]:
                board.set_piece_at(square, chess.Piece(rng.choice([1, 2, 3, 3, 4, 5]), rng.random() < 0.5))
            board.turn = rng.random() < 0.5
            if not board.is_valid():
                continue
            fen = board.fen()
            mine = tb.Board(fen)
            self.assertEqual(mine.is_insufficient_material(), board.is_insufficient_material(), fen)
            dead += board.is_insufficient_material()
            alive += not board.is_insufficient_material()
        self.assertGreater(dead, 100)
        self.assertGreater(alive, 100)


if __name__ == "__main__":
    unittest.main()
