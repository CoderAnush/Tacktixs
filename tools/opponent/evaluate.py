"""Held-out accuracy of a move predictor, per mover rating band.

`top1` is measured among the legal moves (the highest-scoring legal move equals the move
played), which is how the Maia papers report it. `top1_unmasked` takes the best of all
vocabulary entries and is reported to show how often the network proposes an illegal move.
`macro_1100_1900` is the plain average of the per-band `top1` over the bands that exist between
1100 and 1900 inclusive (a band is 100 Elo wide and named by its lower end).
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import torch

from encoding import VOCAB

HEADLINE_BANDS = range(1100, 2000, 100)


def legal_mask(legal: torch.Tensor) -> torch.Tensor:
    """(batch, VOCAB) bool, True for legal move indices. Index 0 (a1 to a1) is never legal."""
    mask = torch.zeros(legal.shape[0], VOCAB, dtype=torch.bool, device=legal.device)
    mask.scatter_(1, legal.clamp(min=0).long(), legal >= 0)
    return mask


@torch.no_grad()
def evaluate(predict: Callable, arrays: dict, batch_size: int = 4096,
             device: str | torch.device = "cpu") -> dict:
    n = len(arrays["move"])
    bands = (arrays["my_elo"].astype(np.int32) // 100) * 100
    hits_masked = np.zeros(n, dtype=bool)
    hits_raw = np.zeros(n, dtype=bool)
    for start in range(0, n, batch_size):
        sl = slice(start, start + batch_size)
        batch = [torch.from_numpy(arrays[k][sl]).to(device)
                 for k in ("pieces", "castle", "ep", "my_elo", "opp_elo")]
        logits = predict(*batch).float()
        target = torch.from_numpy(arrays["move"][sl].astype(np.int64)).to(device)
        legal = torch.from_numpy(arrays["legal"][sl]).to(device)
        masked = logits.masked_fill(~legal_mask(legal), float("-inf"))
        hits_masked[sl] = (masked.argmax(1) == target).cpu().numpy()
        hits_raw[sl] = (logits.argmax(1) == target).cpu().numpy()

    report: dict = {"bands": {}, "overall": {
        "positions": int(n),
        "top1": float(hits_masked.mean()) if n else 0.0,
        "top1_unmasked": float(hits_raw.mean()) if n else 0.0,
    }}
    for band in sorted(set(bands.tolist())):
        sel = bands == band
        report["bands"][int(band)] = {
            "positions": int(sel.sum()),
            "top1": float(hits_masked[sel].mean()),
            "top1_unmasked": float(hits_raw[sel].mean()),
        }
    present = [b for b in HEADLINE_BANDS if b in report["bands"]]
    report["macro_bands"] = [present[0], present[-1]] if present else []
    report["macro_1100_1900"] = (float(np.mean([report["bands"][b]["top1"] for b in present]))
                                 if present else 0.0)
    return report


def load_split(folder, max_positions: int | None = None, seed: int = 0) -> dict:
    """Concatenate the shards of a split into one dict of arrays.

    Shards are one rating band each and sort by band, so a capped load visits them in a seeded
    random order: the cap then samples every band instead of only the lowest ones.
    """
    from pathlib import Path

    files = sorted(Path(folder).glob("*.npz"))
    if max_positions is not None:
        np.random.default_rng(seed).shuffle(files)
    parts: dict[str, list] = {}
    total = 0
    for path in files:
        with np.load(path) as data:
            for key in data.files:
                parts.setdefault(key, []).append(data[key])
            total += len(data["move"])
        if max_positions is not None and total >= max_positions:
            break
    arrays = {k: np.concatenate(v) for k, v in parts.items()}
    if max_positions is not None:
        arrays = {k: v[:max_positions] for k, v in arrays.items()}
    return arrays


def main() -> None:
    """Score a trained checkpoint on a whole split, optionally with the ratings blanked out."""
    import argparse
    import json
    from pathlib import Path

    import model as mdl

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("split_dir", type=Path, help="e.g. <data>/test")
    ap.add_argument("--out", type=Path, help="write the report here as JSON")
    ap.add_argument("--max-positions", type=int)
    args = ap.parse_args()

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    saved = torch.load(args.checkpoint, map_location=device, weights_only=False)
    cfg = saved["config"]
    net = mdl.OpponentModel(int(cfg["channels"]), int(cfg["blocks"]), int(cfg["cond_dim"])).to(device)
    net.load_state_dict(saved["model"])
    net.eval()
    arrays = load_split(args.split_dir, args.max_positions)

    def with_ratings(change):
        def predict(pieces, castle, ep, mine, theirs):
            mine, theirs = change(mine, theirs)
            with torch.autocast(device.type, dtype=torch.bfloat16):
                return net(pieces, castle, ep, mine, theirs)
        return predict

    blank = lambda r: torch.full_like(r, 1500)  # noqa: E731
    variants = {
        "true ratings": lambda a, b: (a, b),
        "opponent rating set to 1500": lambda a, b: (a, blank(b)),
        "mover rating set to 1500": lambda a, b: (blank(a), b),
        "both ratings set to 1500": lambda a, b: (blank(a), blank(b)),
    }
    reports = {name: evaluate(with_ratings(f), arrays, 4096, device) for name, f in variants.items()}
    for name, r in reports.items():
        print(f"{name:30s} top-1 {r['overall']['top1'] * 100:.2f}%  "
              f"macro 1100-1900 {r['macro_1100_1900'] * 100:.2f}%  ({r['overall']['positions']:,} positions)")
    if args.out:
        args.out.write_text(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
