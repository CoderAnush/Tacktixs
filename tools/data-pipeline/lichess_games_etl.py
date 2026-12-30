"""Turn Lichess monthly game dumps into rating-banded parquet shards.

Input : lichess_db_standard_rated_YYYY-MM.pgn.zst (or a plain .pgn), from
        https://database.lichess.org/, or a folder of gm_*.parquet files written by
        fetch_hf_games.py (see README.md for what is and is not verified)
Output: <out>/band=<elo>/split=<split>/part-NNNNN.parquet and <out>/stats.json

One row per game. A game is kept only when both players fall in the same rating band, the
time control is in the accepted speeds, the game ended normally, and it has enough plies.
The split (train / val / test / referee) comes from a hash of the game id, so a game can
never appear in two splits, in this month or any other.

Usage
-----
    python lichess_games_etl.py <input> <out_dir> [--band-width 100] [--min-elo 800]
        [--max-elo 2800] [--speeds blitz,rapid,classical] [--min-plies 10]
        [--shard-rows 200000] [--max-games N] [--max-gap ELO]

Requires: Python 3.10+, zstandard, pyarrow.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Iterator

import pyarrow as pa
import pyarrow.parquet as pq

try:
    import zstandard as zstd
except ImportError:
    sys.exit("zstandard not installed - run:  pip install zstandard")

SPLITS = ("train", "val", "test", "referee")
# Buckets out of 1000: referee 5%, test 5%, val 5%, train 85%.
REFEREE_BUCKETS, TEST_BUCKETS, VAL_BUCKETS = 50, 50, 50
SPLIT_SALT = "tacktixs-v1"

ACCEPTED_TERMINATIONS = {"Normal", "Time forfeit"}
RESULTS = {"1-0", "0-1", "1/2-1/2"}

TAG_RE = re.compile(r'^\[(\w+) "(.*)"\]\s*$')
TOKEN_RE = re.compile(r"\{[^}]*\}|\$\d+|\d+\.(?:\.\.)?|[^\s{}]+")
CLK_RE = re.compile(r"\[%clk (\d+):(\d{2}):(\d{2})(?:\.\d+)?\]")
RESULT_TOKENS = RESULTS | {"*"}

SCHEMA = pa.schema(
    [
        ("game_id", pa.string()),
        ("band", pa.int32()),
        ("split", pa.string()),
        ("white_elo", pa.int32()),
        ("black_elo", pa.int32()),
        ("time_control", pa.string()),
        ("speed", pa.string()),
        ("result", pa.string()),
        ("termination", pa.string()),
        ("plies", pa.int32()),
        ("moves", pa.string()),
        ("clocks", pa.list_(pa.int32())),
    ]
)


@dataclass
class Config:
    band_width: int = 100
    min_elo: int = 800
    max_elo: int = 2800
    speeds: frozenset[str] = frozenset({"blitz", "rapid", "classical"})
    min_plies: int = 10
    shard_rows: int = 200_000
    max_games: int | None = None
    max_gap: int | None = None  # None: both players must share a band


@dataclass
class Stats:
    games_seen: int = 0
    games_kept: int = 0
    rejected: Counter = field(default_factory=Counter)
    rows: Counter = field(default_factory=Counter)  # "band/split" -> games
    seconds: float = 0.0
    input_bytes: int = 0


def speed_of(time_control: str) -> str | None:
    """Lichess speed class from a `base+increment` TimeControl tag, or None if unknown."""
    if not re.fullmatch(r"\d+\+\d+", time_control):
        return None
    base, inc = (int(x) for x in time_control.split("+"))
    estimated = base + 40 * inc
    if estimated < 30:
        return "ultrabullet"
    if estimated < 180:
        return "bullet"
    if estimated < 480:
        return "blitz"
    if estimated < 1500:
        return "rapid"
    return "classical"


def split_for(game_id: str) -> str:
    """Deterministic split: depends only on the game id."""
    digest = hashlib.blake2b(f"{SPLIT_SALT}:{game_id}".encode(), digest_size=8).digest()
    bucket = int.from_bytes(digest, "big") % 1000
    if bucket < REFEREE_BUCKETS:
        return "referee"
    if bucket < REFEREE_BUCKETS + TEST_BUCKETS:
        return "test"
    if bucket < REFEREE_BUCKETS + TEST_BUCKETS + VAL_BUCKETS:
        return "val"
    return "train"


def parse_movetext(text: str) -> tuple[list[str], list[int | None]]:
    """SAN moves and, per move, the mover's remaining clock in seconds (None if absent)."""
    moves: list[str] = []
    clocks: list[int | None] = []
    for token in TOKEN_RE.findall(text):
        if token.startswith("{"):
            clk = CLK_RE.search(token)
            if clk and moves and clocks[-1] is None:
                h, m, s = (int(x) for x in clk.groups())
                clocks[-1] = h * 3600 + m * 60 + s
        elif token.startswith("$") or token in RESULT_TOKENS or token[0].isdigit():
            continue
        else:
            moves.append(token.rstrip("?!"))
            clocks.append(None)
    return moves, clocks


def parse_games(lines: Iterable[str]) -> Iterator[tuple[dict[str, str], str]]:
    """Yield (tags, movetext) for each game in a PGN stream."""
    tags: dict[str, str] = {}
    movetext: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        match = TAG_RE.match(line)
        if match:
            if movetext:
                yield tags, " ".join(movetext)
                tags, movetext = {}, []
            tags[match.group(1)] = match.group(2)
        elif line.strip():
            movetext.append(line.strip())
    if tags or movetext:
        yield tags, " ".join(movetext)


def classify(tags: dict[str, str], movetext: str, cfg: Config) -> tuple[dict | None, str | None]:
    """Return (row, None) for a game to keep, or (None, reason) for one to drop."""
    variant = tags.get("Variant", "Standard")
    if variant != "Standard":
        return None, "variant"
    try:
        white_elo, black_elo = int(tags["WhiteElo"]), int(tags["BlackElo"])
    except (KeyError, ValueError):
        return None, "missing_rating"
    if cfg.max_gap is None:
        band = white_elo // cfg.band_width * cfg.band_width
        if black_elo // cfg.band_width * cfg.band_width != band:
            return None, "cross_band"
    else:
        # Rating-gap games are kept, banded by the mean of the two ratings. For two players in
        # one band the mean is in that band too, so same-band games get the same label as before.
        if abs(white_elo - black_elo) > cfg.max_gap:
            return None, "cross_band"
        band = (white_elo + black_elo) // 2 // cfg.band_width * cfg.band_width
    if not cfg.min_elo <= band < cfg.max_elo:
        return None, "band_out_of_range"
    time_control = tags.get("TimeControl", "-")
    speed = speed_of(time_control)
    if speed is None:
        return None, "no_time_control"
    if speed not in cfg.speeds:
        return None, "speed"
    termination = tags.get("Termination", "")
    if termination not in ACCEPTED_TERMINATIONS:
        return None, "termination"
    result = tags.get("Result", "*")
    if result not in RESULTS:
        return None, "result"
    site = tags.get("Site", "")
    game_id = site.rstrip("/").rsplit("/", 1)[-1]
    if not game_id:
        return None, "no_game_id"
    moves, clocks = parse_movetext(movetext)
    if len(moves) < cfg.min_plies:
        return None, "too_short"
    return {
        "game_id": game_id,
        "band": band,
        "split": split_for(game_id),
        "white_elo": white_elo,
        "black_elo": black_elo,
        "time_control": time_control,
        "speed": speed,
        "result": result,
        "termination": termination,
        "plies": len(moves),
        "moves": " ".join(moves),
        "clocks": [c if c is not None else -1 for c in clocks],
    }, None


class ShardWriter:
    """Buffers rows per (band, split) and writes parquet shards of at most `shard_rows`."""

    def __init__(self, out_dir: Path, shard_rows: int) -> None:
        self.out_dir = out_dir
        self.shard_rows = shard_rows
        self.buffers: dict[tuple[int, str], list[dict]] = {}
        self.shard_index: Counter = Counter()

    def add(self, row: dict) -> None:
        key = (row["band"], row["split"])
        buffer = self.buffers.setdefault(key, [])
        buffer.append(row)
        if len(buffer) >= self.shard_rows:
            self._flush(key)

    def close(self) -> None:
        for key in list(self.buffers):
            self._flush(key)

    def _flush(self, key: tuple[int, str]) -> None:
        rows = self.buffers.pop(key, [])
        if not rows:
            return
        band, split = key
        folder = self.out_dir / f"band={band}" / f"split={split}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"part-{self.shard_index[key]:05d}.parquet"
        self.shard_index[key] += 1
        table = pa.Table.from_pylist(rows, schema=SCHEMA)
        pq.write_table(table, path, compression="zstd")


def open_text(path: Path):
    """Text stream over a .pgn or .pgn.zst, plus a function returning compressed bytes read."""
    raw = open(path, "rb")
    if path.suffix == ".zst":
        stream = zstd.ZstdDecompressor().stream_reader(raw)
    else:
        stream = raw
    return io.TextIOWrapper(stream, encoding="utf-8", errors="replace"), raw.tell


MIRROR_TAGS = ("Site", "Result", "WhiteElo", "BlackElo", "Termination", "TimeControl")


def parquet_games(folder: Path) -> tuple[Iterator[tuple[dict[str, str], str]], Callable[[], int]]:
    """(tags, movetext) for each game in a folder of `fetch_hf_games.py` files, and bytes read.

    The Hugging Face mirror holds standard games only, so there is no Variant tag. A missing
    rating is a null, which becomes an absent tag and is rejected as `missing_rating`.
    """
    files = sorted(folder.glob("gm_*.parquet"))
    read = 0

    def games() -> Iterator[tuple[dict[str, str], str]]:
        nonlocal read
        for path in files:
            read += path.stat().st_size
            for row in pq.read_table(path).to_pylist():
                tags = {k: str(row[k]) for k in MIRROR_TAGS if row.get(k) is not None}
                yield tags, row["movetext"] or ""

    return games(), lambda: read


def run(input_path: Path, out_dir: Path, cfg: Config) -> Stats:
    stats = Stats()
    writer = ShardWriter(out_dir, cfg.shard_rows)
    if input_path.is_dir():
        games, bytes_read = parquet_games(input_path)
        text = contextlib.nullcontext()
    else:
        text, bytes_read = open_text(input_path)
        games = parse_games(text)
    started = time.perf_counter()
    with text:
        for tags, movetext in games:
            stats.games_seen += 1
            row, reason = classify(tags, movetext, cfg)
            if row is None:
                stats.rejected[reason] += 1
            else:
                stats.games_kept += 1
                stats.rows[f"{row['band']}/{row['split']}"] += 1
                writer.add(row)
            if cfg.max_games is not None and stats.games_seen >= cfg.max_games:
                break
        stats.input_bytes = bytes_read()
    writer.close()
    stats.seconds = time.perf_counter() - started
    return stats


def stats_report(stats: Stats, input_path: Path) -> dict:
    seconds = max(stats.seconds, 1e-9)
    return {
        "input": input_path.name,
        "games_seen": stats.games_seen,
        "games_kept": stats.games_kept,
        "rejected": dict(stats.rejected),
        "rows_per_band_split": dict(sorted(stats.rows.items())),
        "seconds": round(stats.seconds, 2),
        "games_per_second": round(stats.games_seen / seconds),
        "compressed_mb_per_second": round(stats.input_bytes / 1e6 / seconds, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--band-width", type=int, default=100)
    ap.add_argument("--min-elo", type=int, default=800)
    ap.add_argument("--max-elo", type=int, default=2800)
    ap.add_argument("--speeds", default="blitz,rapid,classical")
    ap.add_argument("--min-plies", type=int, default=10)
    ap.add_argument("--shard-rows", type=int, default=200_000)
    ap.add_argument("--max-games", type=int)
    ap.add_argument("--max-gap", type=int,
                    help="keep games whose ratings differ by at most this much (banded by the mean); "
                         "default: both players must share a band")
    args = ap.parse_args()
    cfg = Config(
        band_width=args.band_width,
        min_elo=args.min_elo,
        max_elo=args.max_elo,
        speeds=frozenset(args.speeds.split(",")),
        min_plies=args.min_plies,
        shard_rows=args.shard_rows,
        max_games=args.max_games,
        max_gap=args.max_gap,
    )
    stats = run(args.input, args.out_dir, cfg)
    report = stats_report(stats, args.input)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / f"stats-{args.input.name}.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
