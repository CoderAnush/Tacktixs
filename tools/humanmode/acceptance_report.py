"""Turn the acceptance-run results into the committed report (ticket #24).

    python acceptance_report.py <primary dir> [--advice 0.25=<dir> --advice 0.75=<dir>] --out report.md

It applies the decision rule written in docs/preregistration-human-mode.md and nothing else: the
primary result is the mean paired score difference (Human Mode minus follow-the-engine) with a 95%
interval, and H1 is supported only if the interval's lower bound is above zero. The report also lists
every way the run departed from the pre-registration, so a reader does not have to trust that it didn't.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import run_match

PREREGISTERED_PAIRS = 24_000
PREREGISTERED_SEED = 2026
PREREGISTERED_ADVICE = 0.5
REFEREE_SHA256 = "72b92aadad24d0a02f1fca23ae2cb215b070ab25dda1b3ae9213d36ba948b8b1"
PREREGISTERED_ARM, PREREGISTERED_BASELINE = "recommend", "engine:6"


def load_run(folder: Path) -> tuple[list[dict], dict]:
    lines = (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    return rows, json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def signed(x: float) -> str:
    return f"{x:+.4f}"


def interval(stats: dict) -> str:
    return f"{signed(stats['mean'])} (95% CI {signed(stats['ci_low'])} to {signed(stats['ci_high'])}, n = {stats['n']:,})"


def deviations(rows: list[dict], manifest: dict, expected_pairs: int, referee_sha: str) -> list[str]:
    """Every way this run differs from the pre-registration. Empty means none was detected."""
    args = manifest.get("args", {})
    found = []
    if len(rows) != expected_pairs:
        found.append(f"{len(rows):,} of {expected_pairs:,} pairs were played.")
    if manifest.get("working_tree_dirty"):
        found.append("The working tree was not clean when the run started, so the commit does not describe the code.")
    if manifest.get("referee", {}).get("referee_sha256") != referee_sha:
        found.append("The referee model is not the one named in the pre-registration (hash differs).")
    if str(args.get("seed")) != str(PREREGISTERED_SEED):
        found.append(f"The seed was {args.get('seed')}, not {PREREGISTERED_SEED}.")
    if float(args.get("advice_taken", "nan")) != PREREGISTERED_ADVICE:
        found.append(f"The advice-taken probability was {args.get('advice_taken')}, not {PREREGISTERED_ADVICE}.")
    if args.get("arm") != PREREGISTERED_ARM or args.get("baseline") != PREREGISTERED_BASELINE:
        found.append(f"The arms were {args.get('arm')} against {args.get('baseline')}.")
    return found


def verdict(stats: dict) -> list[str]:
    if stats["above_zero"]:
        return [f"**H1 is supported.** The lower bound of the 95% interval, {signed(stats['ci_low'])}, is above zero: "
                "in this simulation, Human Mode scored higher than following the engine."]
    if stats["ci_high"] < 0:
        return [f"**H1 is not supported, and the result is negative.** The whole interval ({signed(stats['ci_low'])} to "
                f"{signed(stats['ci_high'])}) is below zero: in this simulation, Human Mode scored *lower* than following the engine."]
    return [f"**H1 is not supported.** The interval ({signed(stats['ci_low'])} to {signed(stats['ci_high'])}) includes zero, "
            "so the result is inconclusive: this run cannot tell a small benefit from none."]


def band_table(rows: list[dict], summary: dict) -> list[str]:
    out = ["| Band | Pairs | Human Mode mean score | Baseline mean score | Difference (95% CI) |", "|---|---|---|---|---|"]
    for band, stats in summary["by_band"].items():
        subset = [r for r in rows if str(r["band"]) == band]
        arm = sum(r["arm"] for r in subset) / len(subset)
        base = sum(r["baseline"] for r in subset) / len(subset)
        out.append(f"| {band} | {len(subset):,} | {arm:.4f} | {base:.4f} | "
                   f"{signed(stats['mean'])} ({signed(stats['ci_low'])} to {signed(stats['ci_high'])}) |")
    return out


def build_report(primary: Path, secondary: dict[str, Path], expected_pairs: int = PREREGISTERED_PAIRS,
                 referee_sha: str = REFEREE_SHA256) -> str:
    rows, manifest = load_run(primary)
    summary = run_match.summarise(rows)
    overall = summary["overall"]
    lines = ["# Human Mode acceptance run: result", "",
             "Pre-registered in `docs/preregistration-human-mode.md`; the decision rule below is the one written there. "
             "This is a *simulation*: a simulated player who takes the advice with probability "
             f"{manifest.get('args', {}).get('advice_taken')} (otherwise plays a referee-style move) against an independent referee model. "
             "It says nothing about real people.", "",
             "## Primary result", "", f"Mean paired score difference (Human Mode minus follow-the-engine): **{interval(overall)}**", ""]
    lines += verdict(overall) + ["", f"Run: commit `{manifest.get('git_commit')}`, {len(rows):,} pairs.", ""]

    lines += ["## Departures from the pre-registration", ""]
    found = deviations(rows, manifest, expected_pairs, referee_sha)
    lines += [f"- {item}" for item in found] if found else ["No deviation from the pre-registration was detected "
                                                            "(pairs, seed, advice probability, arms, referee hash, clean working tree)."]

    lines += ["", "## By rating band", ""] + band_table(rows, summary)
    lines += ["", f"Mean score overall: Human Mode {summary['arm_mean_score']:.4f}, baseline {summary['baseline_mean_score']:.4f}. "
              f"Pairs whose two scores differ: {summary['pairs_with_different_scores']:,} of {len(rows):,}.", ""]
    if "rule_endings_only" in summary:
        lines += [f"Only pairs where both games ended by mate or a draw rule (not by the adjudication): "
                  f"{interval(summary['rule_endings_only'])}.", ""]
    lines += ["Game endings (both arms): " + ", ".join(f"{k} {v:,}" for k, v in sorted(summary["game_endings"].items())) + ".", ""]

    if secondary:
        lines += ["## Sensitivity to how often the advice is taken", "",
                  "Pre-registered secondary analysis: the first 1,500 pairs per band, same seeds and start positions.", ""]
        by_index = {r["index"]: r for r in rows}
        for advice, folder in sorted(secondary.items()):
            srows, smanifest = load_run(folder)
            stats = run_match.summarise(srows)["overall"]
            lines.append(f"- **advice taken {advice}** ({len(srows):,} pairs): {interval(stats)}")
            shared = [by_index[r["index"]]["difference"] for r in srows if r["index"] in by_index]
            if len(shared) == len(srows) and len(shared) >= 2:
                same = run_match.sim.summarize(shared)
                lines.append(f"  - the same pairs at advice taken {manifest.get('args', {}).get('advice_taken')}: {interval(same)}")
            for item in deviations(srows, smanifest, len(srows), referee_sha):
                if "advice-taken" not in item:  # a different advice probability is the point of this run
                    lines.append(f"  - departure: {item}")
        lines.append("")
    lines += ["## What this does not show", "",
              "- Real players: the simulated user and the referee are both models fitted to Lichess games.",
              "- Any rating other than the three tested (1150, 1550 and 1950, both sides), or any time control.",
              "- That the engine-following baseline is the best possible baseline; it is the one that was pre-registered.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("primary", type=Path)
    ap.add_argument("--advice", action="append", default=[], metavar="P=DIR", help="a sensitivity run, e.g. 0.25=folder")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    secondary = {}
    for item in args.advice:
        key, _, folder = item.partition("=")
        secondary[key] = Path(folder)
    args.out.write_text(build_report(args.primary, secondary), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
