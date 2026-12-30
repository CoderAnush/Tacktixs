"""Per-band calibration of the opponent model's move probabilities.

The model is trained with cross-entropy, which tends to leave it a little over- or
under-confident. Temperature scaling fixes the dominant part: divide the logits by one number T
per mover rating band before the softmax. T is fitted on the validation split (minimum
cross-entropy over a grid) and the result is reported on the test split, which the fit never
saw. Bands with fewer than MIN_POSITIONS validation positions use the overall T.

Two calibration errors are reported (expected calibration error, ECE, 10 equal-width bins):
* top-1: the confidence of the most likely move against how often it was the move played;
* top-5: the same for each of the five likeliest moves, pooled (does "30%" mean 30%?).

Usage
-----
    python calibrate.py <checkpoint model.pt> <data_dir with val/ and test/> <out_dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import evaluate as ev  # noqa: E402
import model as mdl  # noqa: E402

GRID = np.linspace(0.6, 2.0, 57)
MIN_POSITIONS = 20_000
BINS = 10


def ece(confidence: np.ndarray, hit: np.ndarray, bins: int = BINS) -> float:
    """Expected calibration error: bin-size-weighted mean of |accuracy - confidence|."""
    index = np.minimum((np.asarray(confidence) * bins).astype(int), bins - 1)
    total = 0.0
    for b in range(bins):
        sel = index == b
        if sel.any():
            total += sel.sum() * abs(float(np.mean(hit[sel])) - float(np.mean(confidence[sel])))
    return total / len(confidence) if len(confidence) else 0.0


def reliability_table(confidence: np.ndarray, hit: np.ndarray, bins: int = BINS) -> list[dict]:
    index = np.minimum((np.asarray(confidence) * bins).astype(int), bins - 1)
    rows = []
    for b in range(bins):
        sel = index == b
        if sel.any():
            rows.append({"bin": b, "lo": b / bins, "hi": (b + 1) / bins, "count": int(sel.sum()),
                         "confidence": float(np.mean(confidence[sel])),
                         "accuracy": float(np.mean(hit[sel]))})
    return rows


def nll_by_temperature(logits: torch.Tensor, targets: torch.Tensor, temps) -> np.ndarray:
    """Summed cross-entropy of the targets for each temperature (illegal moves already -inf)."""
    out = []
    for t in temps:
        log_probs = torch.log_softmax(logits.float() / float(t), dim=1)
        out.append(-log_probs.gather(1, targets[:, None]).sum().item())
    return np.array(out)


def best_temperature(nll: np.ndarray, grid: np.ndarray) -> float:
    """Grid minimum, refined by a parabola through its two neighbours."""
    i = int(np.argmin(nll))
    if 0 < i < len(grid) - 1:
        a, b, c = nll[i - 1], nll[i], nll[i + 1]
        denominator = a - 2 * b + c
        if denominator > 0:
            return float(grid[i] + 0.5 * (a - c) / denominator * (grid[i + 1] - grid[i]))
    return float(grid[i])


def band_temperatures(nll_by_band: dict, counts: dict, grid: np.ndarray,
                      min_positions: int = MIN_POSITIONS) -> dict:
    overall = best_temperature(sum(nll_by_band.values()), grid)
    return {band: (best_temperature(nll, grid) if counts[band] >= min_positions else overall)
            for band, nll in nll_by_band.items()}


def top1_confidence(logits: torch.Tensor, targets: torch.Tensor, temperature: float):
    probs = torch.softmax(logits.float() / temperature, dim=1)
    confidence, choice = probs.max(dim=1)
    return confidence.cpu().numpy(), (choice == targets).cpu().numpy().astype(float)


def top5_pairs(logits: torch.Tensor, targets: torch.Tensor, temperature: float):
    probs = torch.softmax(logits.float() / temperature, dim=1)
    top_p, top_i = probs.topk(5, dim=1)
    return (top_p.flatten().cpu().numpy(),
            (top_i == targets[:, None]).flatten().cpu().numpy().astype(float))


def batches(arrays: dict, net, device, batch_size: int = 4096):
    """Yield (band, masked logits, targets) for consecutive batches of a split."""
    n = len(arrays["move"])
    for start in range(0, n, batch_size):
        sl = slice(start, start + batch_size)
        t = [torch.from_numpy(arrays[k][sl]).to(device) for k in ("pieces", "castle", "ep", "my_elo", "opp_elo")]
        with torch.no_grad(), torch.autocast(device.type, dtype=torch.bfloat16):
            logits = net(*t).float()
        legal = torch.from_numpy(arrays["legal"][sl]).to(device)
        logits = logits.masked_fill(~ev.legal_mask(legal), float("-inf"))
        yield (arrays["my_elo"][sl].astype(np.int32) // 100 * 100, logits,
               torch.from_numpy(arrays["move"][sl].astype(np.int64)).to(device))


def fit(arrays: dict, net, device) -> dict:
    nll: dict[int, np.ndarray] = {}
    counts: dict[int, int] = {}
    for bands, logits, targets in batches(arrays, net, device):
        for band in np.unique(bands):
            sel = torch.from_numpy(bands == band).to(device)
            sums = nll_by_temperature(logits[sel], targets[sel], GRID)
            nll[int(band)] = nll.get(int(band), 0) + sums
            counts[int(band)] = counts.get(int(band), 0) + int(sel.sum())
    temps = band_temperatures(nll, counts, GRID)
    return {"overall": best_temperature(sum(nll.values()), GRID), "bands": temps,
            "validation_positions": counts}


def report(arrays: dict, net, device, calibration: dict) -> dict:
    """Calibration error before and after, per band and overall, on a held-out split."""
    collected: dict[int, dict[str, list]] = {}
    for bands, logits, targets in batches(arrays, net, device):
        for band in np.unique(bands):
            sel = torch.from_numpy(bands == band).to(device)
            temp = calibration["bands"].get(int(band), calibration["overall"])
            slot = collected.setdefault(int(band), {k: [] for k in
                                        ("rc", "rh", "cc", "ch", "r5c", "r5h", "c5c", "c5h", "rn", "cn", "n")})
            lg, tg = logits[sel], targets[sel]
            for key, (c, h) in {"r": top1_confidence(lg, tg, 1.0), "c": top1_confidence(lg, tg, temp)}.items():
                slot[key + "c"].append(c)
                slot[key + "h"].append(h)
            for key, (c, h) in {"r5": top5_pairs(lg, tg, 1.0), "c5": top5_pairs(lg, tg, temp)}.items():
                slot[key + "c"].append(c)
                slot[key + "h"].append(h)
            slot["rn"].append(nll_by_temperature(lg, tg, [1.0])[0])
            slot["cn"].append(nll_by_temperature(lg, tg, [temp])[0])
            slot["n"].append(int(sel.sum()))

    def summarise(slots: list[dict]) -> dict:
        cat = lambda k: np.concatenate([np.concatenate(s[k]) for s in slots])  # noqa: E731
        n = sum(sum(s["n"]) for s in slots)
        return {
            "positions": int(n),
            "top1_accuracy": float(cat("rh").mean()),
            "ece_top1_raw": ece(cat("rc"), cat("rh")),
            "ece_top1_calibrated": ece(cat("cc"), cat("ch")),
            "ece_top5_raw": ece(cat("r5c"), cat("r5h")),
            "ece_top5_calibrated": ece(cat("c5c"), cat("c5h")),
            "mean_confidence_raw": float(cat("rc").mean()),
            "mean_confidence_calibrated": float(cat("cc").mean()),
            "nll_raw": sum(sum(s["rn"]) for s in slots) / n,
            "nll_calibrated": sum(sum(s["cn"]) for s in slots) / n,
            "reliability_top1_calibrated": reliability_table(cat("cc"), cat("ch")),
            "reliability_top1_raw": reliability_table(cat("rc"), cat("rh")),
        }

    out = {"bands": {b: summarise([s]) for b, s in sorted(collected.items())},
           "overall": summarise(list(collected.values()))}
    headline = [b for b in range(1100, 2000, 100) if b in out["bands"]]
    out["macro_1100_1900"] = {k: float(np.mean([out["bands"][b][k] for b in headline]))
                              for k in ("ece_top1_raw", "ece_top1_calibrated",
                                        "ece_top5_raw", "ece_top5_calibrated")}
    return out


def plot(result: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5), sharex=True, sharey=True)
    for ax, key, title in ((axes[0], "reliability_top1_raw", "before (T = 1)"),
                           (axes[1], "reliability_top1_calibrated", "after per-band temperature")):
        ax.plot([0, 1], [0, 1], "k--", lw=1, label="perfect")
        for band in (1200, 1500, 1800):
            rows = result["bands"][band][key]
            ax.plot([r["confidence"] for r in rows], [r["accuracy"] for r in rows], "o-", ms=4,
                    label=f"band {band}")
        rows = result["overall"][key]
        ax.plot([r["confidence"] for r in rows], [r["accuracy"] for r in rows], "s-", ms=4, lw=2,
                color="black", label="all bands")
        ax.set_title(f"Top-1 reliability, {title}")
        ax.set_xlabel("confidence of the likeliest move")
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("how often it was played")
    axes[0].legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=110)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("data_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    args = ap.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    saved = torch.load(args.checkpoint, map_location=device, weights_only=False)
    c = saved["config"]
    net = mdl.OpponentModel(int(c["channels"]), int(c["blocks"]), int(c["cond_dim"])).to(device)
    net.load_state_dict(saved["model"])
    net.eval()

    calibration = fit(ev.load_split(args.data_dir / "val"), net, device)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "calibration.json").write_text(json.dumps(calibration, indent=2))
    result = report(ev.load_split(args.data_dir / "test"), net, device, calibration)
    (args.out_dir / "calibration-report.json").write_text(json.dumps(result, indent=2))
    plot(result, args.out_dir / "reliability.png")
    o, m = result["overall"], result["macro_1100_1900"]
    print(f"overall T {calibration['overall']:.3f}; test positions {o['positions']:,}")
    print(f"top-1 ECE {o['ece_top1_raw']*100:.2f}% -> {o['ece_top1_calibrated']*100:.2f}%; "
          f"top-5 ECE {o['ece_top5_raw']*100:.2f}% -> {o['ece_top5_calibrated']*100:.2f}%; "
          f"NLL {o['nll_raw']:.4f} -> {o['nll_calibrated']:.4f}")
    print(f"1100-1900 average top-1 ECE {m['ece_top1_raw']*100:.2f}% -> {m['ece_top1_calibrated']*100:.2f}%")


if __name__ == "__main__":
    main()
