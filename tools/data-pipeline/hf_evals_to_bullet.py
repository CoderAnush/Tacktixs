"""Convert fetched Lichess evaluation parquet files to bullet's text format.

Input : <in_dir>/rg_*.parquet from fetch_hf_evals.py (columns fen, cp, depth)
Output: one text file, one position per line:  <FEN> | <white-relative cp> | <result>

The dataset's FENs stop after the en-passant field, so ` 0 1` is appended. Scores are
White-relative centipawns: checked against material balance for both sides to move, they
agree about 77% of the time either way, which they would not if they were side-to-move
relative. The dataset has no game results, so the result field is a constant 0.5 and the
trainer must use a win/draw/loss weight of 0 (score only).

A position that appears in more than one row group is written once, keeping its deeper
evaluation.

Usage
-----
    python hf_evals_to_bullet.py <in_dir> <out.txt> [--max N]
    bullet-utils convert --from text --input out.txt --output out.bullet --threads 8

Requires: Python 3.10+, pyarrow.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pyarrow.parquet as pq

RESULT = "0.5"


def line_for(fen: str, cp: int) -> str:
    return f"{fen} 0 1 | {cp} | {RESULT}"


def convert(in_dir: Path, out_path: Path, limit: int | None = None) -> dict[str, int]:
    """Write the bullet text file and return counts of what was read and written."""
    best: dict[str, tuple[int, int]] = {}
    files = sorted(in_dir.glob("rg_*.parquet"))
    read = 0
    for path in files:
        table = pq.read_table(path)
        for fen, cp, depth in zip(
            table.column("fen").to_pylist(),
            table.column("cp").to_pylist(),
            table.column("depth").to_pylist(),
        ):
            read += 1
            current = best.get(fen)
            if current is None or depth > current[0]:
                best[fen] = (depth, cp)
    written = 0
    with out_path.open("w", encoding="ascii", newline="\n") as out:
        for fen, (_, cp) in best.items():
            out.write(line_for(fen, cp) + "\n")
            written += 1
            if limit is not None and written >= limit:
                break
    return {"files": len(files), "rows_read": read, "positions_written": written}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("in_dir", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--max", type=int, help="stop after this many positions")
    args = ap.parse_args()
    counts = convert(args.in_dir, args.out, args.max)
    print(counts)
    if counts["positions_written"] == 0:
        sys.exit("no positions written: is the input directory right?")


if __name__ == "__main__":
    main()
