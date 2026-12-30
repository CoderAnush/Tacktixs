"""Fetch positions and scores from the Lichess evaluations dataset on Hugging Face.

Source : https://huggingface.co/datasets/Lichess/chess-position-evaluations (CC0-1.0)
Output : <out>/rg_<shard>_<rowgroup>.parquet with columns fen (string), cp (int16), depth (int8)

The shards are 2.2 GB each, but 63% of that is the principal-variation column and the
dataset repeats each position once per search depth. Parquet is columnar, so this script
reads the footer, then requests only the byte ranges of the `fen`, `depth`, `cp` and `mate`
column chunks (about 31% of the file), keeps the deepest evaluation of each position, drops
mates and extreme scores, and writes one small parquet file per row group. Row groups already
on disk are skipped, so an interrupted run resumes where it stopped.

`cp` is the score as the dataset stores it; whose point of view it is from is decided in
`hf_evals_to_bullet.py`, not here.

Usage
-----
    python fetch_hf_evals.py <out_dir> [--shard 0] [--row-groups 0:55] [--min-depth 16]
        [--max-abs-cp 3000] [--threads 4]

Requires: Python 3.10+, pyarrow.
"""
from __future__ import annotations

import argparse
import io
import struct
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

REPO = "Lichess/chess-position-evaluations"
NEEDED = ("fen", "depth", "cp", "mate")
FOOTER_GUESS = 256 * 1024
USER_AGENT = "tacktixs-data-pipeline"


def shard_url(shard: int) -> str:
    return f"https://huggingface.co/datasets/{REPO}/resolve/main/data/data_{shard:04d}.parquet"


class Remote:
    """Byte-range reads from one URL, reusing the resolved CDN address between requests."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.resolved: str | None = None

    def get(self, start: int, length: int, retries: int = 8) -> bytes:
        end = start + length - 1
        last: Exception | None = None
        for attempt in range(retries):
            target = self.resolved or self.url
            request = urllib.request.Request(
                target, headers={"Range": f"bytes={start}-{end}", "User-Agent": USER_AGENT}
            )
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    data = response.read()
                    self.resolved = response.geturl()
                if len(data) == length:
                    return data
                last = IOError(f"short read: {len(data)} of {length} bytes")
            except urllib.error.HTTPError as error:
                last = error
                if error.code in (401, 403, 404):  # a signed address expired: resolve again
                    self.resolved = None
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
                last = error
            time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"giving up on bytes {start}-{end}: {last}")

    def size_and_tail(self) -> tuple[int, bytes]:
        """File size and the last bytes of the file, which hold the parquet footer.

        The tail is at least the footer and its trailer, and at least the 64 KB that pyarrow
        reads when it opens a file.
        """
        request = urllib.request.Request(
            self.url, headers={"Range": f"bytes=-{FOOTER_GUESS}", "User-Agent": USER_AGENT}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
            self.resolved = response.geturl()
            total = int(response.headers["Content-Range"].rsplit("/", 1)[1])
        if data[-4:] != b"PAR1":
            raise RuntimeError("not a parquet file")
        footer_len = struct.unpack("<I", data[-8:-4])[0]
        if footer_len + 8 > len(data):
            data = self.get(total - footer_len - 8, footer_len + 8)
        return total, data[-max(footer_len + 8, 128 * 1024) :]


class SparseFile(io.RawIOBase):
    """A file of known size where only some byte ranges are present."""

    def __init__(self, size: int, pieces: dict[int, bytes]) -> None:
        self.size = size
        self.pieces = sorted(pieces.items())
        self.pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        base = (0, self.pos, self.size)[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, buffer) -> int:
        want = min(len(buffer), self.size - self.pos)
        done = 0
        # pyarrow merges neighbouring column chunks into one read, so a read can span pieces.
        while done < want:
            position = self.pos + done
            for start, data in self.pieces:
                if start <= position < start + len(data):
                    n = min(want - done, start + len(data) - position)
                    buffer[done : done + n] = data[position - start : position - start + n]
                    done += n
                    break
            else:
                raise IOError(f"byte {position} was not downloaded")
        self.pos += done
        return done

def chunk_range(column) -> tuple[int, int]:
    """First byte and length of a column chunk. The length already covers any dictionary page."""
    start = column.data_page_offset
    if column.has_dictionary_page and column.dictionary_page_offset:
        start = min(start, column.dictionary_page_offset)
    return start, column.total_compressed_size


def deepest_per_position(table: pa.Table, min_depth: int, max_abs_cp: int) -> pa.Table:
    """One row per position: its deepest evaluation, if it is a normal centipawn score."""
    best: dict[str, tuple[int, int]] = {}
    for fen, depth, cp in zip(
        table.column("fen").to_pylist(),
        table.column("depth").to_pylist(),
        table.column("cp").to_pylist(),
    ):
        if cp is None:  # a forced mate has no centipawn value
            continue
        depth = int(depth)
        if depth < min_depth or abs(cp) > max_abs_cp:
            continue
        current = best.get(fen)
        if current is None or depth > current[0]:
            best[fen] = (depth, cp)
    return pa.table(
        {
            "fen": pa.array(list(best), pa.string()),
            "cp": pa.array([v[1] for v in best.values()], pa.int16()),
            "depth": pa.array([min(v[0], 127) for v in best.values()], pa.int8()),
        }
    )


def fetch_row_group(remote: Remote, meta, size: int, footer: bytes, index: int, args) -> pa.Table:
    group = meta.row_group(index)
    pieces: dict[int, bytes] = {size - len(footer): footer}
    for c in range(group.num_columns):
        column = group.column(c)
        if column.path_in_schema in NEEDED:
            start, length = chunk_range(column)
            pieces[start] = remote.get(start, length)
    parquet = pq.ParquetFile(SparseFile(size, pieces))
    raw = parquet.read_row_group(index, columns=list(NEEDED))
    return deepest_per_position(raw, args.min_depth, args.max_abs_cp)


def parse_range(text: str, count: int) -> range:
    first, _, last = text.partition(":")
    return range(int(first or 0), min(int(last) if last else count, count))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--row-groups", default=":", help="first:last row group, last exclusive")
    ap.add_argument("--min-depth", type=int, default=16)
    ap.add_argument("--max-abs-cp", type=int, default=3000)
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    remote = Remote(shard_url(args.shard))
    size, footer = remote.size_and_tail()
    meta = pq.read_metadata(io.BytesIO(footer))
    wanted = parse_range(args.row_groups, meta.num_row_groups)
    todo = [i for i in wanted if not (args.out_dir / f"rg_{args.shard:04d}_{i:03d}.parquet").exists()]
    print(f"shard {args.shard}: {meta.num_rows:,} rows in {meta.num_row_groups} row groups; "
          f"{len(todo)} to fetch", flush=True)

    started = time.time()
    done = positions = 0

    def work(index: int) -> tuple[int, int]:
        table = fetch_row_group(Remote(shard_url(args.shard)), meta, size, footer, index, args)
        target = args.out_dir / f"rg_{args.shard:04d}_{index:03d}.parquet"
        pq.write_table(table, target.with_suffix(".tmp"), compression="zstd")
        target.with_suffix(".tmp").replace(target)
        return index, table.num_rows

    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        for future in as_completed([pool.submit(work, i) for i in todo]):
            index, rows = future.result()
            done += 1
            positions += rows
            print(f"row group {index:3d}: {rows:7,} positions  ({done}/{len(todo)}, "
                  f"{positions:,} total, {time.time() - started:.0f}s)", flush=True)


if __name__ == "__main__":
    sys.exit(main())
