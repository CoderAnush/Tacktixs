"""Check the blunder-probability estimate against what players really did, on held-out games.

For a sample of positions from the TEST split (which neither training nor calibration used):
  1. the engine scores every legal move at a fixed depth (the labels);
  2. the calibrated opponent model gives the probability that a player of the mover's rating
     plays each move, against an opponent of the actual rating;
  3. predicted blunder probability = sum of the probabilities of the moves that lose >= TAU of
     expected score (practical.blunder_probability);
  4. observed = 1 if the move the player actually played lost >= TAU, else 0.

If the model describes human play well at each rating, predictions and observed rates agree
(per band and across the range of predictions) and the predictions rank blunders well (AUC).
The labels are shallow-search scores, so "blunder" means "the engine at this depth sees a drop of
at least TAU"; the check is of the model's picture of human play, not of the engine's accuracy.

Usage
-----
    python validate_blunder.py <checkpoint> <calibration.json> <data_dir> <out_dir>
        [--split test|val] [--per-band 1250] [--depth 6] [--workers 12] [--net net1.nnue] [--engine tacktixs.exe]
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import encoding as enc  # noqa: E402
import encoding_tools as enct  # noqa: E402  (python-chess: tooling only)
import evaluate as ev  # noqa: E402
import model as mdl  # noqa: E402

import practical as pr  # noqa: E402
import uci_client  # noqa: E402
import validation as val  # noqa: E402

_engine = None


def _init(engine_path: str, net: str | None, depth: int) -> None:
    global _engine
    _engine = uci_client.Engine(engine_path, depth=depth, eval_file=net)


def _score(job: tuple[int, str]) -> tuple[int, dict[int, int]]:
    import chess

    position, fen = job
    board = chess.Board(fen)
    by_uci = _engine.score_all_moves(fen)
    index_of = {m.uci(): i for m, i in enc.legal_move_indices(board)}  # mover is White: no flip
    return position, {index_of[u]: cp for u, cp in by_uci.items()}


def sample(test: dict, per_band: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    bands = test["my_elo"].astype(np.int32) // 100 * 100
    chosen = []
    for band in range(800, 2400, 100):
        pool = np.flatnonzero(bands == band)
        chosen.append(rng.choice(pool, size=min(per_band, len(pool)), replace=False))
    return np.sort(np.concatenate(chosen))


def move_probabilities(test: dict, rows: np.ndarray, net, calibration: dict, device) -> list[dict[int, float]]:
    out: list[dict[int, float]] = []
    for start in range(0, len(rows), 2048):
        sel = rows[start : start + 2048]
        t = [torch.from_numpy(test[k][sel]).to(device) for k in ("pieces", "castle", "ep", "my_elo", "opp_elo")]
        with torch.no_grad(), torch.autocast(device.type, dtype=torch.bfloat16):
            logits = net(*t).float()
        legal = torch.from_numpy(test["legal"][sel]).to(device)
        logits = logits.masked_fill(~ev.legal_mask(legal), float("-inf"))
        temps = torch.tensor([calibration["bands"].get(str(int(b) // 100 * 100), calibration["overall"])
                              for b in test["my_elo"][sel]], device=device)
        probs = torch.softmax(logits / temps[:, None], dim=1).cpu().numpy()
        for row, legal_row in zip(probs, test["legal"][sel]):
            indices = legal_row[legal_row >= 0]
            out.append({int(i): float(row[i]) for i in indices})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("calibration", type=Path)
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--split", default="test", help="test for validation, val for fitting the map")
    ap.add_argument("--per-band", type=int, default=1250)
    ap.add_argument("--depth", type=int, default=6)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--engine", default=r"C:\data\tacktixs\target\release\tacktixs.exe")
    ap.add_argument("--net", default=r"C:\data\tacktixs\nets\big512\net1.nnue")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    test = ev.load_split(args.data_dir / args.split)
    rows = sample(test, args.per_band, args.seed)
    print(f"{len(rows):,} test positions sampled", flush=True)

    labels_path = args.out_dir / f"engine-scores-{args.split}-depth{args.depth}.pkl"
    if labels_path.exists():
        scores = pickle.loads(labels_path.read_bytes())
    else:
        jobs = [(int(i), enct.board_from_encoding(test["pieces"][i], int(test["castle"][i]),
                                                  int(test["ep"][i])).fen()) for i in rows]
        scores, started = {}, time.time()
        with ProcessPoolExecutor(args.workers, initializer=_init,
                                 initargs=(args.engine, args.net, args.depth)) as pool:
            for done, (i, cps) in enumerate(pool.map(_score, jobs, chunksize=16), 1):
                scores[i] = cps
                if done % 1000 == 0:
                    print(f"  engine labels {done:,}/{len(jobs):,} ({time.time() - started:.0f}s)", flush=True)
        labels_path.write_bytes(pickle.dumps(scores))

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    saved = torch.load(args.checkpoint, map_location=device, weights_only=False)
    c = saved["config"]
    net = mdl.OpponentModel(int(c["channels"]), int(c["blocks"]), int(c["cond_dim"])).to(device)
    net.load_state_dict(saved["model"])
    net.eval()
    calibration = json.loads(args.calibration.read_text())
    probs = move_probabilities(test, rows, net, calibration, device)

    pred, seen, band, positions = [], [], [], []
    for i, p in zip(rows, probs):
        cps = scores[int(i)]
        label = val.played_blunder(cps, int(test["move"][i]))
        if label is None or len(cps) < 2:
            continue
        pred.append(pr.blunder_probability(p, cps))
        seen.append(int(label))
        band.append(int(test["my_elo"][i]) // 100 * 100)
        positions.append(int(i))
    pred, seen, band = np.array(pred), np.array(seen), np.array(band)

    per_band = {int(b): {"positions": int((band == b).sum()),
                         "predicted": float(pred[band == b].mean()),
                         "observed": float(seen[band == b].mean())} for b in np.unique(band)}
    report = {
        "positions": int(len(pred)), "depth": args.depth, "tau": pr.TAU,
        "observed_rate": float(seen.mean()), "predicted_mean": float(pred.mean()),
        "auc": val.auc(pred, seen), "brier": val.brier(pred, seen),
        "brier_band_average_baseline": val.brier(
            np.array([per_band[int(b)]["observed"] for b in band]), seen),
        "skill_vs_band_average": val.skill(pred, seen, band),
        "per_band": per_band,
        "by_predicted_decile": val.by_predicted_quantile(pred, seen, 10),
    }
    np.savez(args.out_dir / f"positions-{args.split}.npz", pred=pred, seen=seen, band=band,
             elo=np.array([int(test["my_elo"][i]) for i in positions]))
    (args.out_dir / f"blunder-validation-{args.split}.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k not in ("per_band", "by_predicted_decile")}, indent=2))
    print("band  n     predicted observed")
    for b, x in per_band.items():
        print(f"{b} {x['positions']:5d} {x['predicted']:.4f}  {x['observed']:.4f}")
    print("decile predicted observed")
    for r in report["by_predicted_decile"]:
        print(f"  {r['count']:5d} {r['predicted']:.4f}  {r['observed']:.4f}")


if __name__ == "__main__":
    main()
