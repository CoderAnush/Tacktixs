"""Turn the games ETL's parquet shards into training arrays for the opponent model.

Input : <games>/band=*/split=*/part-*.parquet (written by tools/data-pipeline/lichess_games_etl.py)
Output: <out>/<split>/<shard>.npz, one row per position, with
        pieces int8[64], castle uint8, ep int8, move int16 (index in encoding.VOCAB),
        my_elo int16, opp_elo int16, ply int16, and for val and test also
        legal int16[256] (the legal move indices, padded with -1) so accuracy can be measured
        among legal moves only.

Following the Maia papers, the first 10 plies of each game are skipped (opening theory) and so
are positions where the mover had under 30 seconds left (time-scramble play is a different
behaviour). The clock before a move is taken from the mover's previous move.

Usage
-----
    python prepare.py <games_dir> <out_dir> [--splits train,val,test] [--workers 14]
        [--eval-stride 4] [--max-files N] [--as-train referee]
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Iterator, Sequence

import chess
import numpy as np
import pyarrow.parquet as pq

import encoding as enc

SKIP_PLIES = 10
MIN_CLOCK_SECONDS = 30
MAX_LEGAL = 256
EVAL_SPLITS = ("val", "test", "referee")


def positions_of_game(moves: Sequence[str], white_elo: int, black_elo: int,
                      clocks: Sequence[int] | None) -> Iterator[dict]:
    """One dict per position worth learning from, up to the first move that cannot be replayed."""
    board = chess.Board()
    for ply, san in enumerate(moves):
        try:
            move = board.parse_san(san)
        except ValueError:
            return
        before = clocks[ply - 2] if clocks is not None and ply >= 2 else -1
        if ply >= SKIP_PLIES and not 0 <= before < MIN_CLOCK_SECONDS:
            black = board.turn == chess.BLACK
            pieces, castle, ep = enc.encode_board(board)
            yield {
                "ply": ply,
                "my_elo": black_elo if black else white_elo,
                "opp_elo": white_elo if black else black_elo,
                "move": enc.move_index(move, black),
                "pieces": pieces,
                "castle": castle,
                "ep": ep,
                "board": board,
            }
        board.push(move)


def legal_row(board: chess.Board) -> np.ndarray:
    row = np.full(MAX_LEGAL, -1, dtype=np.int16)
    indices = [i for _, i in enc.legal_move_indices(board)][:MAX_LEGAL]
    row[: len(indices)] = indices
    return row


def convert_shard(args: tuple[str, str, bool, int]) -> tuple[str, int, int]:
    path, out_path, with_legal, stride = args
    table = pq.read_table(path, columns=["white_elo", "black_elo", "moves", "clocks"])
    columns: dict[str, list] = {k: [] for k in ("pieces", "castle", "ep", "move", "my_elo",
                                                "opp_elo", "ply", "legal")}
    games = 0
    for white, black, moves, clocks in zip(*(table[c].to_pylist() for c in table.column_names)):
        games += 1
        for row in positions_of_game(moves.split(), white, black, clocks):
            if with_legal and row["ply"] % stride != 0:
                continue
            for key in ("pieces", "castle", "ep", "move", "my_elo", "opp_elo", "ply"):
                columns[key].append(row[key])
            if with_legal:
                columns["legal"].append(legal_row(row["board"]))
    arrays = {
        "pieces": np.array(columns["pieces"], dtype=np.int8).reshape(-1, 64),
        "castle": np.array(columns["castle"], dtype=np.uint8),
        "ep": np.array(columns["ep"], dtype=np.int8),
        "move": np.array(columns["move"], dtype=np.int16),
        "my_elo": np.array(columns["my_elo"], dtype=np.int16),
        "opp_elo": np.array(columns["opp_elo"], dtype=np.int16),
        "ply": np.array(columns["ply"], dtype=np.int16),
    }
    if with_legal:
        arrays["legal"] = np.array(columns["legal"], dtype=np.int16).reshape(-1, MAX_LEGAL)
    tmp = out_path + ".tmp.npz"
    np.savez(tmp, **arrays)
    Path(tmp).replace(out_path)
    return path, games, len(arrays["move"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("games_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--splits", default="train,val,test")
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--eval-stride", type=int, default=4,
                    help="val/test/referee keep every Nth ply (their legal-move lists are large)")
    ap.add_argument("--max-files", type=int)
    ap.add_argument("--as-train", default="",
                    help="comma-separated splits to write like training data (every ply, no legal-move "
                         "lists), e.g. referee, to train the referee model on its own split")
    args = ap.parse_args()

    jobs = []
    for split in args.splits.split(","):
        files = sorted(args.games_dir.glob(f"band=*/split={split}/part-*.parquet"))[: args.max_files]
        (args.out_dir / split).mkdir(parents=True, exist_ok=True)
        for f in files:
            name = f"{f.parent.parent.name}_{f.stem}".replace("=", "")
            target = args.out_dir / split / f"{name}.npz"
            if not target.exists():  # a rerun continues where it stopped
                evaluation = split in EVAL_SPLITS and split not in args.as_train.split(",")
                jobs.append((str(f), str(target), evaluation, args.eval_stride))
    print(f"{len(jobs)} shards to convert", flush=True)
    started, games, positions = time.time(), 0, 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for done, (path, g, p) in enumerate(pool.map(convert_shard, jobs), 1):
            games += g
            positions += p
            print(f"{done}/{len(jobs)}: {games:,} games, {positions:,} positions, "
                  f"{time.time() - started:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
