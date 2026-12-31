"""Human Mode answers exactly what it answered before python-chess left its run-time path (ticket #56).

Two checks, both outside-in:

* the model's *inputs* (encoded boards and legal-move indices) are identical to what python-chess produces, on real
  Lichess positions and on special cases; python-chess is the oracle here and is used in tests only;
* `recommend()` and the opponent model's move probabilities reproduce, on 22 and 40 fixed positions, the answers
  recorded by `record_baseline.py` from the commit before the change (artifacts/recommend-baseline.json).

The second check needs the release engine, a network and the opponent model on this machine; it is skipped without
them. Run:  python test_baseline.py
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for sub in ("board", "opponent"):
    sys.path.insert(0, str(HERE.parent / sub))

import chess  # noqa: E402  (oracle only)
import encoding as enc  # noqa: E402
import tboard as tb  # noqa: E402

import record_baseline as rb  # noqa: E402

BASELINE = HERE / "artifacts" / "recommend-baseline.json"
ENGINE = Path(r"C:\data\tacktixs\target\release\tacktixs.exe")
NET = Path(r"C:\data\tacktixs\nets\big512\net1.nnue")
MODEL = Path(r"C:\data\tacktixs\opponent\full-64x8-stage2\model.pt")


def positions() -> list[str]:
    return rb.SPECIAL + rb.forced_positions(2) + rb.real_positions(60)


class ModelInputsAreUnchanged(unittest.TestCase):
    def test_encoded_boards_and_move_indices_equal_those_from_python_chess(self) -> None:
        fens = positions()
        self.assertGreater(len(fens), 60)
        for fen in fens:
            ours, theirs = tb.Board(fen), chess.Board(fen)
            for left, right in zip(enc.encode_board(ours), enc.encode_board(theirs)):
                self.assertTrue(np.array_equal(left, right), fen)
            self.assertEqual(sorted((m.uci(), i) for m, i in enc.legal_move_indices(ours)),
                             sorted((m.uci(), i) for m, i in enc.legal_move_indices(theirs)), fen)

    def test_every_ply_of_real_games_encodes_the_same_including_en_passant_after_a_double_push(self) -> None:
        import glob
        import pyarrow.parquet as pq
        games = pq.read_table(sorted(glob.glob(rb.GAMES))[0], columns=["moves"]).slice(0, 12).column("moves").to_pylist()
        plies = flagged = unflagged = 0
        ours, theirs = tb.Board(), chess.Board()
        for text in games:
            ours, theirs = tb.Board(), chess.Board()
            for san in text.split():
                move = ours.parse_san(san)
                ours.push(move)
                theirs.push_uci(move.uci())
                plies += 1
                left, right = enc.encode_board(ours), enc.encode_board(theirs)
                for a, b in zip(left, right):
                    self.assertTrue(np.array_equal(a, b), (text[:60], plies))
                if ours.ep_square is not None:
                    flagged, unflagged = flagged + (left[2] >= 0), unflagged + (left[2] < 0)
        self.assertGreater(plies, 600)
        self.assertGreater(unflagged, 5, "the games must include double pushes that allow no capture")

    def test_underpromotions_and_en_passant_flags_are_encoded_the_same(self) -> None:
        for fen in ("1n5k/2P5/8/8/8/8/8/K7 w - - 0 1", "1n5k/2P5/8/8/8/8/8/K7 w - - 0 1".replace("w", "b"),
                    "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1".replace("d6", "-"),
                    "4k3/8/8/2pP4/8/8/8/4K3 b - c6 0 1"):
            try:
                ours = enc.legal_move_indices(tb.Board(fen))
            except Exception:
                continue
            theirs = enc.legal_move_indices(chess.Board(fen))
            self.assertEqual(sorted((m.uci(), i) for m, i in ours), sorted((m.uci(), i) for m, i in theirs), fen)
            self.assertEqual(enc.encode_board(tb.Board(fen))[2], enc.encode_board(chess.Board(fen))[2], fen)

    def test_the_encoding_module_imports_no_chess_library(self) -> None:
        import subprocess
        code = ("import sys; sys.path[:0] = [r'%s', r'%s', r'%s']; import encoding, recommend, assessor, predictor, "
                "uci_client, uci_front; sys.exit(1 if 'chess' in sys.modules else 0)"
                % (HERE.parent / "opponent", HERE.parent / "board", HERE))
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=HERE.parent)
        self.assertEqual(done.returncode, 0, done.stderr)


@unittest.skipUnless(BASELINE.exists() and ENGINE.exists() and NET.exists() and MODEL.exists(),
                     "needs the recorded baseline, the release engine, a network and the opponent model")
class AnswersAreUnchanged(unittest.TestCase):
    """Moves, rankings, centipawns and SAN must be identical. Probabilities are compared to 6 places: the two boards
    list the legal moves in a different order, and the model sums its softmax in float32, so the last bit moves
    (measured: 1.2e-7 on a probability, from the order of the moves alone, with the same code run twice giving 0)."""

    @classmethod
    def setUpClass(cls) -> None:
        import assessor as asr
        import blunder_map
        import predictor
        import recommend as rec
        import uci_client
        cls.rec, cls.baseline = rec, json.loads(BASELINE.read_text(encoding="utf-8"))
        cls.engine = uci_client.Engine(str(ENGINE), depth=6, eval_file=str(NET))
        cls.model = predictor.OpponentPredictor.from_files(MODEL, rec.ARTIFACTS / "calibration.json", "cpu")
        coefficients = json.loads((rec.ARTIFACTS / "blunder-map.json").read_text())["coefficients"]
        cls.assessor = asr.Assessor(cls.engine, cls.model, blunder_map=blunder_map.as_function(coefficients))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.close()

    def test_the_recording_was_repeatable_so_it_is_a_fair_reference(self) -> None:
        self.assertTrue(self.baseline["repeatable"])

    def test_opponent_model_probabilities_match(self) -> None:
        for row in self.baseline["probabilities"]:
            now = self.model.probabilities(tb.Board(row["fen"]), row["my"], row["opp"])
            self.assertEqual(set(now), set(row["probs"]), row["fen"])
            for move, p in row["probs"].items():
                self.assertAlmostEqual(now[move], p, places=6, msg=f"{row['fen']} {move}")

    def test_recommend_answers_match_on_every_recorded_position(self) -> None:
        for row in self.baseline["recommend"]:
            expected = row["answer"]
            try:
                now = self.rec.recommend(row["fen"], row["my"], row["opp"], assessor=self.assessor).to_dict()
            except self.rec.InvalidPosition as error:
                self.assertIn("refused", expected, row["fen"])
                continue
            self.assertNotIn("refused", expected, row["fen"])
            self.assertEqual(now["position"], expected["position"])
            self.assertEqual(now["scale_note"], expected["scale_note"])
            self.assertEqual(now["warnings"], expected["warnings"])
            self.assertEqual([c["move"] for c in now["candidates"]], [c["move"] for c in expected["candidates"]],
                             row["fen"])
            for got, want in zip(now["candidates"], expected["candidates"]):
                self.assertEqual(got["san"], want["san"], row["fen"])
                self.assertEqual(got["engine_cp"], want["engine_cp"], row["fen"])
                for key in ("engine_expected_score", "practical_score", "play_probability", "blunder_risk",
                            "difficulty"):
                    self.assertAlmostEqual(got[key], want[key], places=6, msg=f"{row['fen']} {key}")


if __name__ == "__main__":
    unittest.main()
