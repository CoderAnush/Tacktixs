"""Convert fetched Lichess evaluation parquet files to bullet's text format.

Input : <in_dir>/rg_*.parquet from fetch_hf_evals.py (columns fen, cp, depth)
Output: one text file, one position per line:  <FEN> | <white-relative cp> | <result>

The dataset's FENs stop after the en-passant field, so ` 0 1` is appended. Scores are
White-relative centipawns: checked against material balance for both sides to move, they
agree about 77% of the time either way, which they would not if they were side-to-move
relative. The dataset has no game results, so the result field is a constant 0.5 and the
trainer must use a win/draw/loss weight of 0 (score only).

A position that appears in more than one row group is written once, from the first file that
has it; inside one file the deepest evaluation is kept.

Usage
-----
    python hf_evals_to_bullet.py <in_dir> <out.txt> [--max N]
    bullet-utils convert --from text --input out.txt --output out.bullet --threads 8

Requires: Python 3.10+, pyarrow, numpy.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

RESULT = "0.5"
MASK = 0xFFFFFFFFFFFFFFFF


def line_for(fen: str, cp: int) -> str:
    return f"{fen} 0 1 | {cp} | {RESULT}"


def convert(in_dir: Path, out_path: Path, limit: int | None = None) -> dict[str, int]:
    """Write the bullet text file and return counts of what was read and written.

    Memory stays flat: files are streamed, and positions already written are remembered only
    as sorted 64-bit hashes (8 bytes each), not as FEN strings.
    """
    seen = np.empty(0, dtype=np.uint64)
    files = sorted(in_dir.glob("rg_*.parquet"))
    read = written = 0
    with out_path.open("w", encoding="ascii", newline="\n") as out:
        for path in files:
            table = pq.read_table(path)
            read += table.num_rows
            best: dict[str, tuple[int, int]] = {}  # inside one file the deepest score wins
            for fen, cp, depth in zip(
                table.column("fen").to_pylist(),
                table.column("cp").to_pylist(),
                table.column("depth").to_pylist(),
            ):
                current = best.get(fen)
                if current is None or depth > current[0]:
                    best[fen] = (depth, cp)
            fens = list(best)
            hashes = np.fromiter((hash(f) & MASK for f in fens), dtype=np.uint64, count=len(fens))
            fresh = ~is_member(hashes, seen)  # across files the first occurrence wins
            for fen, keep in zip(fens, fresh):
                if keep:
                    out.write(line_for(fen, best[fen][1]) + "\n")
                    written += 1
                    if limit is not None and written >= limit:
                        return {"files": len(files), "rows_read": read, "positions_written": written}
            seen = np.sort(np.concatenate([seen, hashes[fresh]]), kind="stable")
    return {"files": len(files), "rows_read": read, "positions_written": written}


def is_member(values: np.ndarray, sorted_set: np.ndarray) -> np.ndarray:
    """Which of `values` occur in `sorted_set` (a sorted array)."""
    if len(sorted_set) == 0:
        return np.zeros(len(values), dtype=bool)
    at = np.minimum(np.searchsorted(sorted_set, values), len(sorted_set) - 1)
    return sorted_set[at] == values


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
