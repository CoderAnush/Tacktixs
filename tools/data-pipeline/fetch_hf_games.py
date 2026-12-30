"""Fetch Lichess games from the Hugging Face mirror, one row group at a time.

Source : https://huggingface.co/datasets/Lichess/standard-chess-games (CC0-1.0 per its dataset card)
Output : <out>/gm_<tag>_<rowgroup>.parquet with the columns in KEEP, one row per game

The official dump page (database.lichess.org) was not reachable from this machine, so the
mirror is the source (see README.md for what is and is not verified). A monthly file there is
about 250 MB per shard, split into hundreds of row groups of 1000 games. This script reads the
footer, then fetches each row group with one byte-range request (a row group's column chunks sit
next to each other), keeps only the columns the ETL needs and writes one small parquet file per
row group. Row groups already on disk are skipped, so an interrupted run resumes where it stopped.

The files written here are the input of `lichess_games_etl.py --from-parquet`.

Usage
-----
    python fetch_hf_games.py <out_dir> [--year 2016] [--month 3] [--file 0]
        [--row-groups 0:50] [--threads 4]

Requires: Python 3.10+, pyarrow.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from fetch_hf_evals import Remote, SparseFile, chunk_range, parse_range

REPO = "Lichess/standard-chess-games"
KEEP = ("Event", "Site", "Result", "WhiteElo", "BlackElo", "Termination", "TimeControl", "movetext")


def file_url(year: int, month: int, index: int, count: int) -> str:
    name = f"train-{index:05d}-of-{count:05d}.parquet"
    return (f"https://huggingface.co/datasets/{REPO}/resolve/main/data/"
            f"year={year}/month={month:02d}/{name}")


def fetch_row_group(remote, meta, size: int, footer: bytes, index: int) -> pa.Table:
    """One request covering the wanted column chunks of a row group, then a local parquet read."""
    group = meta.row_group(index)
    spans = []
    for c in range(group.num_columns):
        column = group.column(c)
        if column.path_in_schema in KEEP:
            start, length = chunk_range(column)
            spans.append((start, start + length))
    first = min(start for start, _ in spans)
    last = max(end for _, end in spans)
    pieces = {size - len(footer): footer, first: remote.get(first, last - first)}
    raw = pq.ParquetFile(SparseFile(size, pieces)).read_row_group(index, columns=list(KEEP))
    return raw.select(list(KEEP))


def fetch_file(remote, size: int, footer: bytes, out_dir: Path, tag: str,
               threads: int = 4, wanted: range | None = None) -> int:
    """Fetch the row groups of one file that are not on disk yet. Returns how many were fetched."""
    meta = pq.read_metadata(io.BytesIO(footer))
    wanted = wanted if wanted is not None else range(meta.num_row_groups)
    out_dir.mkdir(parents=True, exist_ok=True)

    def target(index: int) -> Path:
        return out_dir / f"gm_{tag}_{index:03d}.parquet"

    todo = [i for i in wanted if not target(i).exists()]

    def work(index: int) -> int:
        table = fetch_row_group(remote, meta, size, footer, index)
        tmp = target(index).with_suffix(".tmp")
        pq.write_table(table, tmp, compression="zstd")
        tmp.replace(target(index))
        return table.num_rows

    started, games = time.time(), 0
    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = {pool.submit(work, i): i for i in todo}
        for done, future in enumerate(as_completed(futures), 1):
            games += future.result()
            print(f"row group {futures[future]:3d}: ({done}/{len(todo)}, {games:,} games, "
                  f"{time.time() - started:.0f}s)", flush=True)
    return len(todo)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--year", type=int, default=2016)
    ap.add_argument("--month", type=int, default=3)
    ap.add_argument("--file", type=int, default=0, help="which file of the month")
    ap.add_argument("--files-in-month", type=int, default=9,
                    help="the N in train-xxxxx-of-N (see the dataset tree for the month)")
    ap.add_argument("--row-groups", default=":", help="first:last row group, last exclusive")
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()

    remote = Remote(file_url(args.year, args.month, args.file, args.files_in_month))
    size, footer = remote.size_and_tail()
    count = pq.read_metadata(io.BytesIO(footer)).num_row_groups
    tag = f"{args.year}{args.month:02d}f{args.file}"
    fetched = fetch_file(remote, size, footer, args.out_dir, tag, args.threads,
                         parse_range(args.row_groups, count))
    print(f"fetched {fetched} row groups of {count} for {tag}")


if __name__ == "__main__":
    sys.exit(main())
