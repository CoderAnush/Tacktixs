"""The opponent model as a function: a position and two ratings in, move probabilities out.

Probabilities are over exactly the legal moves (keyed by UCI move text on the real board, so
Black-to-move positions need no special care by the caller), after dividing the logits by the
temperature fitted for the mover's rating band (calibrate.py), or by the overall one for a band
that was not fitted.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import chess
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import encoding as enc  # noqa: E402
import model as mdl  # noqa: E402


class OpponentPredictor:
    def __init__(self, model: mdl.OpponentModel, calibration: dict,
                 device: str | torch.device = "cpu") -> None:
        self.device = torch.device(device)
        self.model = model.to(self.device).eval()
        self.calibration = calibration

    @classmethod
    def from_files(cls, checkpoint: Path, calibration: Path,
                   device: str | torch.device = "cpu") -> "OpponentPredictor":
        saved = torch.load(checkpoint, map_location=device, weights_only=False)
        c = saved["config"]
        net = mdl.OpponentModel(int(c["channels"]), int(c["blocks"]), int(c["cond_dim"]))
        net.load_state_dict(saved["model"])
        return cls(net, json.loads(Path(calibration).read_text()), device)

    def temperature(self, mover_elo: int) -> float:
        band = str(int(mover_elo) // 100 * 100)
        return float(self.calibration["bands"].get(band, self.calibration["overall"]))

    @torch.no_grad()
    def probabilities(self, board: chess.Board, mover_elo: int, opp_elo: int) -> dict[str, float]:
        pieces, castle, ep = enc.encode_board(board)
        logits = self.model(
            torch.from_numpy(pieces)[None].to(self.device),
            torch.tensor([castle], dtype=torch.uint8, device=self.device),
            torch.tensor([ep], dtype=torch.int8, device=self.device),
            torch.tensor([mover_elo], dtype=torch.int16, device=self.device),
            torch.tensor([opp_elo], dtype=torch.int16, device=self.device),
        )[0].float()
        legal = enc.legal_move_indices(board)
        scores = logits[[index for _, index in legal]] / self.temperature(mover_elo)
        probs = torch.softmax(scores, dim=0).cpu().tolist()
        return {move.uci(): p for (move, _), p in zip(legal, probs)}
