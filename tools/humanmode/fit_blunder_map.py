"""Fit the blunder-probability map on the validation sample; report before and after on the test sample.

Inputs are the positions-<split>.npz files written by validate_blunder.py (raw predicted blunder
probability, whether the player really blundered, and the mover's rating). The map is fitted on
the VAL positions only; the TEST positions are used only to measure.

Usage
-----
    python fit_blunder_map.py <blunder dir> <out dir>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

import blunder_map as bm
import validation as val


def measure(pred: np.ndarray, seen: np.ndarray, band: np.ndarray) -> dict:
    per_band = {int(b): {"positions": int((band == b).sum()), "predicted": float(pred[band == b].mean()),
                         "observed": float(seen[band == b].mean())} for b in np.unique(band)}
    deciles = val.by_predicted_quantile(pred, seen, 10)
    return {
        "positions": int(len(pred)),
        "predicted_mean": float(pred.mean()),
        "observed_rate": float(seen.mean()),
        "auc": val.auc(pred, seen),
        "brier": val.brier(pred, seen),
        "skill_vs_band_average": val.skill(pred, seen, band),
        "mean_abs_gap_by_band": float(np.mean([abs(x["predicted"] - x["observed"]) for x in per_band.values()])),
        "mean_abs_gap_by_decile": float(np.average([abs(r["predicted"] - r["observed"]) for r in deciles],
                                                   weights=[r["count"] for r in deciles])),
        "per_band": per_band,
        "by_predicted_decile": deciles,
    }


def main() -> None:
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    fit_data, test_data = np.load(folder / "positions-val.npz"), np.load(folder / "positions-test.npz")
    coefficients = bm.fit(fit_data["pred"], fit_data["elo"], fit_data["seen"])
    before = measure(test_data["pred"], test_data["seen"], test_data["band"])
    after = measure(bm.apply(coefficients, test_data["pred"], test_data["elo"]),
                    test_data["seen"], test_data["band"])
    out.mkdir(parents=True, exist_ok=True)
    (out / "blunder-map.json").write_text(json.dumps({
        "coefficients": coefficients.tolist(),
        "form": "sigmoid(c0 + c1*z + c2*r + c3*z*r), z = logit(raw), r = (elo - 1500) / 500",
        "fitted_on": f"{len(fit_data['pred'])} validation positions",
        "tau": 0.2, "label_depth": 6}, indent=2))
    (out / "blunder-validation.json").write_text(json.dumps({"before": before, "after": after}, indent=2))
    for name, m in (("raw", before), ("recalibrated", after)):
        print(f"{name:13s} predicted {m['predicted_mean']:.4f} observed {m['observed_rate']:.4f} "
              f"AUC {m['auc']:.3f} Brier {m['brier']:.4f} skill {m['skill_vs_band_average']:+.3f} "
              f"gap/band {m['mean_abs_gap_by_band']:.4f} gap/decile {m['mean_abs_gap_by_decile']:.4f}")
    print("coefficients", np.round(coefficients, 3).tolist())
    print("band  n    observed raw  recalibrated")
    for b in before["per_band"]:
        print(f"{b} {before['per_band'][b]['positions']:5d} {before['per_band'][b]['observed']:.4f}  "
              f"{before['per_band'][b]['predicted']:.4f}  {after['per_band'][b]['predicted']:.4f}")
    print("decile observed raw recalibrated")
    for r, a in zip(before["by_predicted_decile"], after["by_predicted_decile"]):
        print(f"  {r['observed']:.4f}  {r['predicted']:.4f}  {a['predicted']:.4f}")


if __name__ == "__main__":
    main()
