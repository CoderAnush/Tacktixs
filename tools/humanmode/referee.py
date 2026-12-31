"""The referee: a second move-prediction model that plays the simulated opponent.

It must not be the opponent model that Human Mode uses to rank moves, or the acceptance test
would grade the model with itself. load_referee therefore insists that the checkpoint is a
different file from the opponent model's and that its recorded training data is the referee
split (games disjoint from every game the opponent model saw). Its probabilities are used as
they come out of the network (temperature 1): the referee is not calibrated, by design, so that
nothing fitted for Human Mode leaks into the test.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import chess
import torch

import predictor


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Referee:
    def __init__(self, inner: predictor.OpponentPredictor, info: dict) -> None:
        self._inner = inner
        self._info = info

    def probabilities(self, board: chess.Board, mover_elo: int, opp_elo: int) -> dict[str, float]:
        return self._inner.probabilities(board, mover_elo, opp_elo)

    def describe(self) -> dict:
        return dict(self._info)


def load_referee(checkpoint: Path, opponent_checkpoint: Path, device: str = "cpu") -> Referee:
    checkpoint, opponent_checkpoint = Path(checkpoint), Path(opponent_checkpoint)
    referee_hash, opponent_hash = sha256(checkpoint), sha256(opponent_checkpoint)
    if referee_hash == opponent_hash:
        raise ValueError("the referee checkpoint is identical to the opponent model's")
    saved = torch.load(checkpoint, map_location=device, weights_only=False)
    config = saved["config"]
    train_dir = config.get("train_dir")
    if not train_dir or "referee" not in {part.lower() for part in Path(train_dir).parts}:
        raise ValueError(f"the referee was not trained on the referee split (train_dir={train_dir!r})")
    net = predictor.mdl.OpponentModel(int(config["channels"]), int(config["blocks"]), int(config["cond_dim"]))
    net.load_state_dict(saved["model"])
    inner = predictor.OpponentPredictor(net, {"overall": 1.0, "bands": {}}, device)
    return Referee(inner, {"referee_sha256": referee_hash, "opponent_sha256": opponent_hash,
                           "trained_on": str(train_dir), "channels": int(config["channels"]),
                           "blocks": int(config["blocks"])})
