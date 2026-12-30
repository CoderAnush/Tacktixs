"""Compare the engine's evaluation with the training labels, through the UCI `eval` command.

If the engine reads a network the way `bullet` wrote it, its static evaluation tracks the
labels the network was trained on. A wrong feature order, perspective flip or side-to-move
order shows up as a correlation near zero (or negative).

Usage
-----
    python check_net.py <engine.exe> <net.nnue> <positions.txt> [--count 2000] [--skip 0] [--stride 1]

`positions.txt` is bullet's text format (`<FEN> | <white-relative cp> | <result>`), as written by
`hf_evals_to_bullet.py`. Prints the Pearson correlation and the mean absolute error in
centipawns, both after squashing scores to win probability (cp / 400 through a sigmoid) and raw.
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path


def read_positions(path: Path, count: int, skip: int, stride: int = 1) -> list[tuple[str, int]]:
    rows = []
    with path.open() as handle:
        for index, line in enumerate(handle):
            if index < skip or (index - skip) % stride:
                continue
            fen, cp, _ = (part.strip() for part in line.split("|"))
            side = fen.split()[1]
            stm_cp = int(cp) if side == "w" else -int(cp)  # labels are White-relative
            rows.append((fen, stm_cp))
            if len(rows) >= count:
                break
    return rows


def engine_scores(engine: Path, net: Path | None, fens: list[str]) -> list[int | None]:
    """One entry per position: its evaluation, or None where the engine could not parse it."""
    commands = []
    if net is not None:
        commands.append(f"setoption name EvalFile value {net}")
    commands.append("isready")
    for fen in fens:
        commands += [f"position fen {fen}", "eval"]
    commands.append("quit")
    done = subprocess.run(
        [str(engine)], input="\n".join(commands) + "\n", capture_output=True, text=True, timeout=600
    )
    if net is not None and "loaded network" not in done.stdout:
        sys.exit(f"engine did not load the network:\n{done.stdout[:500]}")
    scores: list[int | None] = []
    for line in done.stdout.splitlines():
        if line.startswith("info string eval cp "):
            scores.append(int(line.rsplit(" ", 1)[1]))
        elif line.startswith("info string eval unavailable"):
            scores.append(None)
    if len(scores) != len(fens):
        sys.exit(f"expected {len(fens)} evaluations, got {len(scores)}")
    return scores


def pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    return cov / math.sqrt(vx * vy) if vx and vy else 0.0


def sigmoid(cp: float) -> float:
    return 1.0 / (1.0 + math.exp(-cp / 400.0))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("engine", type=Path)
    ap.add_argument("net", type=Path)
    ap.add_argument("positions", type=Path)
    ap.add_argument("--count", type=int, default=2000)
    ap.add_argument("--skip", type=int, default=0)
    ap.add_argument("--stride", type=int, default=1, help="use every Nth line, to spread the sample")
    ap.add_argument("--hce", action="store_true", help="also report the handcrafted evaluation")
    args = ap.parse_args()

    rows = read_positions(args.positions, args.count, args.skip, args.stride)
    fens = [r[0] for r in rows]
    labels = [r[1] for r in rows]

    def report(name: str, scores: list[int | None]) -> None:
        pairs = [(s, l) for s, l in zip(scores, labels) if s is not None]
        raw = pearson([float(s) for s, _ in pairs], [float(l) for _, l in pairs])
        squashed = pearson([sigmoid(s) for s, _ in pairs], [sigmoid(l) for _, l in pairs])
        mae = sum(abs(s - l) for s, l in pairs) / len(pairs)
        print(f"{name:12s} corr(cp) {raw:6.3f}   corr(win prob) {squashed:6.3f}   "
              f"mean |error| {mae:7.1f} cp   ({len(pairs)} parsed)")

    print(f"{len(rows)} positions from {args.positions.name}")
    report("network", engine_scores(args.engine, args.net, fens))
    if args.hce:
        report("handcrafted", engine_scores(args.engine, None, fens))


if __name__ == "__main__":
    main()
