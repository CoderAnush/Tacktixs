"""Behaviour tests for loading the referee model. Run:  python test_referee.py"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import chess
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import model as mdl  # noqa: E402

import referee as ref  # noqa: E402


def save_checkpoint(path: Path, seed: int, train_dir: str | None) -> None:
    torch.manual_seed(seed)
    net = mdl.OpponentModel(8, 1, 8)
    config = {"channels": 8, "blocks": 1, "cond_dim": 8, "train_dir": train_dir, "data_dir": "C:/data/opp"}
    torch.save({"model": net.state_dict(), "config": config}, path)


class LoadRefereeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.opponent = self.root / "opponent.pt"
        self.referee = self.root / "referee.pt"
        save_checkpoint(self.opponent, 1, None)
        save_checkpoint(self.referee, 2, "C:/data/tacktixs/data/referee/referee")

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_it_gives_probabilities_over_exactly_the_legal_moves(self) -> None:
        probs = ref.load_referee(self.referee, self.opponent).probabilities(chess.Board(), 1500, 1500)
        self.assertEqual(set(probs), {m.uci() for m in chess.Board().legal_moves})
        self.assertAlmostEqual(sum(probs.values()), 1.0, places=5)

    def test_it_is_not_the_opponent_model(self) -> None:
        other = ref.load_referee(self.referee, self.opponent)
        import predictor
        opponent = predictor.OpponentPredictor.from_files(
            self.opponent, self._calibration(), "cpu")
        board = chess.Board()
        a, b = other.probabilities(board, 1500, 1500), opponent.probabilities(board, 1500, 1500)
        self.assertGreater(max(abs(a[m] - b[m]) for m in a), 1e-4)

    def _calibration(self) -> Path:
        path = self.root / "cal.json"
        path.write_text('{"overall": 1.0, "bands": {}}')
        return path

    def test_the_same_file_cannot_serve_as_both(self) -> None:
        copy = self.root / "copy.pt"
        copy.write_bytes(self.referee.read_bytes())
        with self.assertRaisesRegex(ValueError, "identical"):
            ref.load_referee(copy, self.referee)

    def test_a_model_not_trained_on_the_referee_split_is_refused(self) -> None:
        elsewhere = self.root / "elsewhere.pt"
        save_checkpoint(elsewhere, 3, "C:/data/tacktixs/data/opponent/full/train")
        with self.assertRaisesRegex(ValueError, "referee split"):
            ref.load_referee(elsewhere, self.opponent)
        unrecorded = self.root / "unrecorded.pt"
        save_checkpoint(unrecorded, 4, None)
        with self.assertRaisesRegex(ValueError, "referee split"):
            ref.load_referee(unrecorded, self.opponent)

    def test_it_reports_the_fingerprints_that_go_in_the_run_manifest(self) -> None:
        info = ref.load_referee(self.referee, self.opponent).describe()
        self.assertEqual(len(info["referee_sha256"]), 64)
        self.assertNotEqual(info["referee_sha256"], info["opponent_sha256"])
        self.assertIn("referee", info["trained_on"])


if __name__ == "__main__":
    unittest.main()
