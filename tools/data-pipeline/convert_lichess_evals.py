"""Convert the Lichess evaluated-positions dataset to bullet's text format.

Input : lichess_db_eval.jsonl.zst  (from https://database.lichess.org/#evals)
Output : bullet-compatible text, one position per line:
         <FEN> | <score_cp> | <wdl>

Usage
-----
    python convert_lichess_evals.py <input.jsonl.zst> <output.txt> [--max N] [--min-depth D]

The script streams through the compressed JSONL, picks the deepest
evaluation for each position, and writes the bullet text format.

Score is white-relative centipawns.  WDL (win/draw/loss) is derived
from the cp value using a logistic model (see ``cp_to_wdl``).

Requires: Python 3.10+, zstandard (pip install zstandard).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

try:
    import zstandard as zstd
except ImportError:
    sys.exit("zstandard not installed – run:  pip install zstandard")

WDL_SCALE = 400.0
MATE_SCORE = 32000


def cp_to_wdl(cp: int) -> str:
    """Convert centipawn score to expected result using a logistic model.

    Returns '1.0', '0.5' or '0.0' – bullet's white-relative result format.
    Uses a logistic curve: wdl = 1 / (1 + 10^(-cp / WDL_SCALE)).
    Scores above 0.85 round to 1.0, below 0.15 to 0.0, else 0.5.
    """
    prob = 1.0 / (1.0 + math.pow(10.0, -cp / WDL_SCALE))
    if prob >= 0.85:
        return "1.0"
    if prob <= 0.15:
        return "0.0"
    return "0.5"


def best_eval(evals: list[dict]) -> dict | None:
    """Return the evaluation with the highest depth from a list of PVs."""
    if not evals:
        return None
    best = max(evals, key=lambda e: e.get("depth", 0))
    pvs = best.get("pvs", [])
    if not pvs:
        return None
    return pvs[0]


def convert(
    input_path: Path,
    output_path: Path,
    max_positions: int | None,
    min_depth: int,
) -> int:
    """Stream-convert the JSONL.zst and return the number of positions written."""
    written = 0
    dctx = zstd.ZstdDecompressor()

    with open(input_path, "rb") as fh_in, open(output_path, "w", encoding="utf-8") as fh_out:
        reader = dctx.stream_reader(fh_in)
        text_stream = reader.read1  # noqa: F841 – used via line iteration below
        import io

        for line in io.TextIOWrapper(reader, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue

            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue

            fen = record.get("fen")
            evals = record.get("evals", [])
            if not fen or not evals:
                continue

            pv = best_eval(evals)
            if pv is None:
                continue

            depth = 0
            for ev in evals:
                depth = max(depth, ev.get("depth", 0))

            if depth < min_depth:
                continue

            cp = pv.get("cp")
            mate = pv.get("mate")

            if cp is not None:
                score = cp
            elif mate is not None:
                score = MATE_SCORE if mate > 0 else -MATE_SCORE
            else:
                continue

            wdl = cp_to_wdl(score)
            fh_out.write(f"{fen} | {score} | {wdl}\n")
            written += 1

            if max_positions and written >= max_positions:
                break

    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert Lichess evaluated-positions JSONL.zst to bullet text format."
    )
    parser.add_argument("input", type=Path, help="Path to lichess_db_eval.jsonl.zst")
    parser.add_argument("output", type=Path, help="Output .txt path (bullet text format)")
    parser.add_argument(
        "--max", type=int, default=None, dest="max_positions", help="Stop after N positions"
    )
    parser.add_argument(
        "--min-depth", type=int, default=10, help="Skip evals below this depth (default 10)"
    )
    args = parser.parse_args()

    if not args.input.exists():
        sys.exit(f"Input file not found: {args.input}")

    print(f"Converting {args.input} → {args.output}")
    print(f"  min-depth={args.min_depth}, max={args.max_positions or 'unlimited'}")

    n = convert(args.input, args.output, args.max_positions, args.min_depth)
    print(f"Done. Wrote {n:,} positions to {args.output}")


if __name__ == "__main__":
    main()
