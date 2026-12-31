"""Behaviour tests for the opponent model's encoding, data preparation and conditioning.

Run:  python test_opponent.py     (requires chess, numpy, pyarrow, torch)
"""
from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path

import chess
import numpy as np
import torch

import encoding as enc
import encoding_tools as enct
import evaluate as ev
import model as mdl
import prepare


def random_positions(count: int, seed: int = 1) -> list[chess.Board]:
    rng = random.Random(seed)
    out = []
    while len(out) < count:
        board = chess.Board()
        for _ in range(rng.randint(0, 120)):
            moves = list(board.legal_moves)
            if not moves:
                break
            board.push(rng.choice(moves))
        if not board.is_game_over():
            out.append(board)
    return out


class MoveIndexTests(unittest.TestCase):
    def test_a_move_has_the_same_index_for_either_colour(self) -> None:
        white = enc.move_index(chess.Move.from_uci("e2e4"), black_to_move=False)
        black = enc.move_index(chess.Move.from_uci("e7e5"), black_to_move=True)
        self.assertEqual(white, black)

    def test_legal_moves_get_distinct_indices_inside_the_vocabulary(self) -> None:
        for board in random_positions(300):
            indices = [i for _, i in enc.legal_move_indices(board)]
            self.assertEqual(len(indices), len(set(indices)), board.fen())
            self.assertTrue(all(0 <= i < enc.VOCAB for i in indices), board.fen())

    def test_promotions_castling_and_en_passant_are_all_encodable(self) -> None:
        cases = {
            "8/P7/8/8/8/8/8/k6K w - - 0 1": {"a7a8q", "a7a8r", "a7a8b", "a7a8n"},
            "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1": {"e1g1", "e1c1"},
            "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1": {"e5d6"},
        }
        for fen, wanted in cases.items():
            board = chess.Board(fen)
            by_uci = {m.uci(): i for m, i in enc.legal_move_indices(board)}
            self.assertTrue(wanted <= set(by_uci), (fen, wanted - set(by_uci)))
        promo = {m.uci(): i for m, i in enc.legal_move_indices(chess.Board(list(cases)[0]))}
        self.assertEqual(len({promo[u] for u in ("a7a8q", "a7a8r", "a7a8b", "a7a8n")}), 4)


class BoardEncodingTests(unittest.TestCase):
    def test_the_start_position_looks_the_same_to_white_and_to_black(self) -> None:
        white = enc.encode_board(chess.Board())
        black_board = chess.Board()
        black_board.turn = chess.BLACK
        black = enc.encode_board(black_board)
        self.assertTrue(np.array_equal(white[0], black[0]))
        self.assertEqual(white[1:], black[1:])

    def test_pieces_are_own_then_opponent_from_the_movers_side(self) -> None:
        pieces, castle, ep = enc.encode_board(chess.Board())
        self.assertEqual(pieces[0], 4)  # own rook on a1
        self.assertEqual(pieces[4], 6)  # own king on e1
        self.assertEqual(pieces[8], 1)  # own pawn on a2
        self.assertEqual(pieces[56], 10)  # opponent rook on a8
        self.assertEqual(pieces[60], 12)  # opponent king on e8
        self.assertEqual(castle, 0b1111)
        self.assertEqual(ep, -1)

    def test_en_passant_is_only_flagged_when_the_capture_is_legal(self) -> None:
        legal = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
        self.assertEqual(enc.encode_board(legal)[2], 3)
        useless = chess.Board("4k3/8/8/3p4/4P3/8/8/4K3 b - e3 0 1")
        self.assertEqual(enc.encode_board(useless)[2], -1)


class GameReplayTests(unittest.TestCase):
    MOVES = "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O h3 Nb8".split()

    def test_the_first_ten_plies_are_skipped_and_ratings_follow_the_mover(self) -> None:
        rows = list(prepare.positions_of_game(self.MOVES, white_elo=1500, black_elo=1700, clocks=None))
        self.assertEqual(len(rows), len(self.MOVES) - prepare.SKIP_PLIES)
        first = rows[0]
        self.assertEqual(first["ply"], 10)  # white to move on ply 10 (0-based)
        self.assertEqual((first["my_elo"], first["opp_elo"]), (1500, 1700))
        self.assertEqual((rows[1]["my_elo"], rows[1]["opp_elo"]), (1700, 1500))
        board = chess.Board()
        for san in self.MOVES[:10]:
            board.push_san(san)
        self.assertEqual(first["move"], enc.move_index(board.parse_san(self.MOVES[10]), False))

    def test_positions_where_the_mover_was_short_of_time_are_dropped(self) -> None:
        clocks = [180] * len(self.MOVES)
        clocks[8] = 20  # white's clock after ply 8 is 20 s, so white's ply 10 starts under 30 s
        rows = list(prepare.positions_of_game(self.MOVES, 1500, 1700, clocks))
        self.assertNotIn(10, [r["ply"] for r in rows])
        self.assertIn(11, [r["ply"] for r in rows])

    def test_a_game_with_an_unparseable_move_keeps_what_came_before(self) -> None:
        broken = self.MOVES[:12] + ["Qh9"] + self.MOVES[12:]
        rows = list(prepare.positions_of_game(broken, 1500, 1500, None))
        self.assertEqual([r["ply"] for r in rows], [10, 11])


class ConditioningTests(unittest.TestCase):
    """The model must use BOTH ratings: the mover's and the opponent's."""

    def fit(self, label_of, steps: int = 400) -> tuple[mdl.OpponentModel, tuple]:
        torch.manual_seed(0)
        model = mdl.OpponentModel(channels=16, blocks=1, cond_dim=16)
        pieces, castle, ep = enc.encode_board(chess.Board())
        rng = np.random.default_rng(0)
        n = 256
        my = rng.integers(900, 2100, n).astype(np.int16)
        opp = rng.integers(900, 2100, n).astype(np.int16)
        move = np.array([label_of(a, b) for a, b in zip(my, opp)], dtype=np.int64)
        batch = (
            torch.from_numpy(np.tile(pieces, (n, 1))),
            torch.full((n,), castle, dtype=torch.uint8),
            torch.full((n,), ep, dtype=torch.int8),
            torch.from_numpy(my),
            torch.from_numpy(opp),
        )
        optimiser = torch.optim.Adam(model.parameters(), lr=3e-3)
        for _ in range(steps):
            loss = torch.nn.functional.cross_entropy(model(*batch), torch.from_numpy(move))
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
        model.eval()
        with torch.no_grad():
            accuracy = (model(*batch).argmax(1).numpy() == move).mean()
        return model, accuracy

    def test_the_prediction_can_depend_on_the_movers_rating(self) -> None:
        _, accuracy = self.fit(lambda me, opp: 100 if me < 1500 else 200)
        self.assertGreater(accuracy, 0.95)

    def test_the_prediction_can_depend_on_the_opponents_rating(self) -> None:
        _, accuracy = self.fit(lambda me, opp: 100 if opp < 1500 else 200)
        self.assertGreater(accuracy, 0.95)

    def test_the_prediction_can_depend_on_the_rating_gap(self) -> None:
        _, accuracy = self.fit(lambda me, opp: 100 if me > opp else 200)
        self.assertGreater(accuracy, 0.9)


class OutputShapeTests(unittest.TestCase):
    def test_logits_cover_the_whole_vocabulary_for_a_batch(self) -> None:
        model = mdl.OpponentModel(channels=16, blocks=1, cond_dim=16)
        boards = random_positions(5)
        encoded = [enc.encode_board(b) for b in boards]
        out = model(
            torch.from_numpy(np.stack([e[0] for e in encoded])),
            torch.tensor([e[1] for e in encoded], dtype=torch.uint8),
            torch.tensor([e[2] for e in encoded], dtype=torch.int8),
            torch.tensor([1500] * 5, dtype=torch.int16),
            torch.tensor([1600] * 5, dtype=torch.int16),
        )
        self.assertEqual(tuple(out.shape), (5, enc.VOCAB))


class EvaluationTests(unittest.TestCase):
    def arrays(self) -> dict:
        legal = np.full((4, prepare.MAX_LEGAL), -1, dtype=np.int16)
        legal[:, :3] = [5, 6, 7]
        return {
            "pieces": np.zeros((4, 64), np.int8),
            "castle": np.zeros(4, np.uint8),
            "ep": np.full(4, -1, np.int8),
            "move": np.array([5, 6, 7, 5], np.int16),
            "my_elo": np.array([1150, 1150, 1950, 1950], np.int16),
            "opp_elo": np.array([1100, 1100, 1900, 1900], np.int16),
            "legal": legal,
        }

    def test_accuracy_is_counted_per_mover_band_among_legal_moves_only(self) -> None:
        def predict(pieces, castle, ep, my, opp):
            logits = torch.zeros(len(my), enc.VOCAB)
            logits[:, 1000] = 9.0  # the best raw score is an illegal move
            logits[:, 5] = 1.0     # among the legal moves, 5 comes first
            return logits

        report = ev.evaluate(predict, self.arrays(), batch_size=3)
        self.assertEqual(report["bands"][1100]["positions"], 2)
        self.assertEqual(report["bands"][1100]["top1"], 0.5)  # moves 5 and 6 played, 5 predicted
        self.assertEqual(report["bands"][1900]["top1"], 0.5)  # moves 7 and 5 played
        self.assertEqual(report["bands"][1100]["top1_unmasked"], 0.0)
        self.assertEqual(report["overall"]["positions"], 4)

    def test_the_headline_average_covers_the_1100_to_1900_bands_equally(self) -> None:
        def predict(pieces, castle, ep, my, opp):
            logits = torch.zeros(len(my), enc.VOCAB)
            logits[:, 5] = 1.0
            return logits

        report = ev.evaluate(predict, self.arrays(), batch_size=4)
        self.assertAlmostEqual(report["macro_1100_1900"], 0.5)
        self.assertEqual(report["macro_bands"], [1100, 1900])


class LoadSplitTests(unittest.TestCase):
    def test_a_capped_load_samples_every_band_not_just_the_first_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for band in range(1000, 2000, 100):  # file names sort by band, lowest first
                n = 100
                np.savez(Path(tmp) / f"band{band}_part-00000.npz",
                         move=np.zeros(n, np.int16), my_elo=np.full(n, band + 50, np.int16))
            loaded = ev.load_split(tmp, max_positions=500, seed=3)
            bands = set((loaded["my_elo"] // 100 * 100).tolist())
            self.assertEqual(len(loaded["move"]), 500)
            self.assertGreaterEqual(len(bands), 4)
            self.assertFalse(bands <= {1000, 1100, 1200, 1300, 1400}, "only the lowest bands loaded")


class BoardRoundTripTests(unittest.TestCase):
    def test_a_stored_position_rebuilds_into_an_equivalent_board_with_the_mover_as_white(self) -> None:
        for board in random_positions(200, seed=7):
            pieces, castle, ep = enc.encode_board(board)
            rebuilt = enct.board_from_encoding(pieces, castle, ep)
            self.assertEqual(rebuilt.turn, chess.WHITE)
            again = enc.encode_board(rebuilt)
            self.assertTrue(np.array_equal(again[0], pieces), board.fen())
            self.assertEqual(again[1:], (castle, ep), board.fen())

    def test_the_rebuilt_board_has_the_same_legal_moves_under_the_same_indices(self) -> None:
        for board in random_positions(200, seed=8):
            original = sorted(i for _, i in enc.legal_move_indices(board))
            rebuilt = enct.board_from_encoding(*enc.encode_board(board))
            self.assertEqual(sorted(i for _, i in enc.legal_move_indices(rebuilt)), original, board.fen())


if __name__ == "__main__":
    unittest.main()
