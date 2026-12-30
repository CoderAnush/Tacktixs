"""Tests for fetch_hf_games.py. Run:  python test_fetch_hf_games.py"""
from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import fetch_hf_games as games

COLUMNS = ["Event", "Site", "White", "Black", "Result", "WhiteElo", "BlackElo", "Termination",
           "TimeControl", "movetext"]


def make_file(rows: int = 30, row_group_size: int = 10) -> bytes:
    table = pa.table(
        {
            "Event": [f"Rated Blitz game {i}" for i in range(rows)],
            "Site": [f"https://lichess.org/g{i:07d}" for i in range(rows)],
            "White": [f"w{i}" for i in range(rows)],
            "Black": [f"b{i}" for i in range(rows)],
            "Result": ["1-0"] * rows,
            "WhiteElo": pa.array([1500 + i for i in range(rows)], pa.int16()),
            "BlackElo": pa.array([1490 + i for i in range(rows)], pa.int16()),
            "Termination": ["Normal"] * rows,
            "TimeControl": ["300+3"] * rows,
            "movetext": [f"1. e4 e5 2. Nf3 {{ game {i} }} 1-0" for i in range(rows)],
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, row_group_size=row_group_size, compression="zstd")
    return sink.getvalue()


class FakeRemote:
    """Serves byte ranges of an in-memory file and counts the requests."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.requests: list[tuple[int, int]] = []

    def get(self, start: int, length: int) -> bytes:
        self.requests.append((start, length))
        return self.data[start : start + length]


class RowGroupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = make_file()
        self.meta = pq.read_metadata(io.BytesIO(self.data))
        self.footer = self.data[-64 * 1024 :]

    def fetch(self, index: int, remote: FakeRemote | None = None) -> pa.Table:
        remote = remote or FakeRemote(self.data)
        return games.fetch_row_group(remote, self.meta, len(self.data), self.footer, index)

    def test_a_row_group_keeps_only_the_columns_the_pipeline_uses(self) -> None:
        table = self.fetch(1)
        self.assertEqual(table.column_names, list(games.KEEP))
        self.assertNotIn("White", table.column_names)

    def test_it_returns_exactly_that_row_groups_games(self) -> None:
        table = self.fetch(1)
        self.assertEqual(table.num_rows, 10)
        self.assertEqual(table.column("Site")[0].as_py(), "https://lichess.org/g0000010")
        self.assertEqual(table.column("WhiteElo")[9].as_py(), 1519)
        self.assertIn("game 15", table.column("movetext")[5].as_py())

    def test_a_row_group_is_one_request_not_one_per_column(self) -> None:
        remote = FakeRemote(self.data)
        self.fetch(2, remote)
        self.assertEqual(len(remote.requests), 1)


class FolderTests(unittest.TestCase):
    def test_finished_row_groups_are_skipped_on_a_rerun(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            data = make_file()
            first = FakeRemote(data)
            fetched = games.fetch_file(first, len(data), data[-64 * 1024 :], out, "f0", threads=2)
            self.assertEqual(fetched, 3)
            self.assertEqual(len(list(out.glob("gm_f0_*.parquet"))), 3)
            second = FakeRemote(data)
            again = games.fetch_file(second, len(data), data[-64 * 1024 :], out, "f0", threads=2)
            self.assertEqual(again, 0)
            self.assertEqual(second.requests, [])


if __name__ == "__main__":
    unittest.main()
