"""Fixture tests for the Hugging Face evaluations fetch and bullet conversion.

Run:  python test_hf_evals.py     (requires pyarrow)
"""
from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import fetch_hf_evals as fetch
import hf_evals_to_bullet as to_bullet

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -"
D4 = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq -"


def raw_rows(rows: list[tuple[str, int, int | None]]) -> pa.Table:
    return pa.table(
        {
            "fen": [r[0] for r in rows],
            "depth": [r[1] for r in rows],
            "cp": [r[2] for r in rows],
            "mate": [None] * len(rows),
        }
    )


class DeepestPerPositionTests(unittest.TestCase):
    def test_keeps_the_deepest_evaluation_of_each_position(self) -> None:
        table = fetch.deepest_per_position(
            raw_rows([(START, 20, 30), (START, 36, 25), (START, 24, 28), (E4, 30, -20)]), 16, 3000
        )
        self.assertEqual(dict(zip(table["fen"].to_pylist(), table["cp"].to_pylist())),
                         {START: 25, E4: -20})

    def test_drops_mates_extreme_scores_and_shallow_searches(self) -> None:
        table = fetch.deepest_per_position(
            raw_rows([(START, 30, None), (E4, 30, 5000), (D4, 10, 10), ("x", 30, -3000)]), 16, 3000
        )
        self.assertEqual(table["fen"].to_pylist(), ["x"])


class SparseFileTests(unittest.TestCase):
    def test_a_read_may_span_neighbouring_downloaded_pieces(self) -> None:
        f = fetch.SparseFile(100, {10: b"abcde", 15: b"fghij", 90: b"XY"})
        f.seek(12)
        self.assertEqual(f.read(6), b"cdefgh")

    def test_a_read_into_a_gap_fails_loudly(self) -> None:
        f = fetch.SparseFile(100, {10: b"abcde"})
        f.seek(20)
        with self.assertRaises(IOError):
            f.read(4)

    def test_pyarrow_reads_selected_columns_from_pieces_alone(self) -> None:
        table = raw_rows([(START, 30, 12), (E4, 25, -7)]).append_column("line", pa.array(["a", "b"]))
        buffer = io.BytesIO()
        pq.write_table(table, buffer, compression="snappy")
        data = buffer.getvalue()
        meta = pq.read_metadata(io.BytesIO(data))
        pieces = {len(data) - 65536 if len(data) > 65536 else 0: data[-65536:]}
        group = meta.row_group(0)
        for c in range(group.num_columns):
            column = group.column(c)
            if column.path_in_schema in fetch.NEEDED:
                start, length = fetch.chunk_range(column)
                pieces[start] = data[start : start + length]
        got = pq.ParquetFile(fetch.SparseFile(len(data), pieces)).read_row_group(
            0, columns=list(fetch.NEEDED)
        )
        self.assertEqual(got["cp"].to_pylist(), [12, -7])


class ConversionTests(unittest.TestCase):
    def write_group(self, folder: Path, name: str, rows: list[tuple[str, int, int]]) -> None:
        pq.write_table(
            pa.table({"fen": [r[0] for r in rows],
                      "cp": pa.array([r[1] for r in rows], pa.int16()),
                      "depth": pa.array([r[2] for r in rows], pa.int8())}),
            folder / name,
        )

    def test_lines_are_full_fens_with_white_relative_scores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write_group(folder, "rg_0000_000.parquet", [(START, 25, 30), (E4, -20, 28)])
            out = folder / "out.txt"
            counts = to_bullet.convert(folder, out)
            self.assertEqual(counts["positions_written"], 2)
            self.assertEqual(
                out.read_text().splitlines(),
                [f"{START} 0 1 | 25 | 0.5", f"{E4} 0 1 | -20 | 0.5"],
            )

    def test_a_position_in_two_row_groups_is_written_once_keeping_the_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write_group(folder, "rg_0000_000.parquet", [(START, 25, 20), (D4, 10, 20)])
            self.write_group(folder, "rg_0000_001.parquet", [(START, 31, 40)])
            out = folder / "out.txt"
            counts = to_bullet.convert(folder, out)
            self.assertEqual(counts, {"files": 2, "rows_read": 3, "positions_written": 2})
            self.assertIn(f"{START} 0 1 | 25 | 0.5", out.read_text())
            self.assertNotIn("| 31 |", out.read_text())

    def test_a_position_repeated_inside_one_file_keeps_its_deepest_score(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write_group(folder, "rg_0000_000.parquet", [(START, 25, 20), (START, 31, 40)])
            out = folder / "out.txt"
            to_bullet.convert(folder, out)
            self.assertEqual(out.read_text().splitlines(), [f"{START} 0 1 | 31 | 0.5"])

    def test_max_limits_the_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write_group(folder, "rg_0000_000.parquet", [(START, 1, 20), (E4, 2, 20), (D4, 3, 20)])
            out = folder / "out.txt"
            self.assertEqual(to_bullet.convert(folder, out, 2)["positions_written"], 2)
            self.assertEqual(len(out.read_text().splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
