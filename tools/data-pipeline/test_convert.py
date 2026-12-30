"""Fixture test for the Lichess → bullet conversion pipeline.

Creates a small JSONL.zst fixture, converts it, and verifies the output
matches the expected bullet text format.

Requires: zstandard (pip install zstandard).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import zstandard as zstd

from convert_lichess_evals import convert

FIXTURE_RECORDS = [
    {
        "fen": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        "evals": [
            {
                "depth": 20,
                "pvs": [{"cp": -30, "line": "e7e5"}],
            },
            {
                "depth": 15,
                "pvs": [{"cp": -25, "line": "c7c5"}],
            },
        ],
    },
    {
        "fen": "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1",
        "evals": [
            {
                "depth": 22,
                "pvs": [{"cp": -40, "line": "d7d5"}],
            },
        ],
    },
    {
        "fen": "8/8/8/8/8/5k2/4q3/4K3 w - - 0 1",
        "evals": [
            {
                "depth": 30,
                "pvs": [{"mate": -1, "line": "e1d1"}],
            },
        ],
    },
    {
        "fen": "r1bqkbnr/pppppppp/2n5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2",
        "evals": [
            {
                "depth": 5,
                "pvs": [{"cp": 50, "line": "d2d4"}],
            },
        ],
    },
]


def make_fixture(path: Path) -> None:
    """Write FIXTURE_RECORDS as a zstd-compressed JSONL file."""
    cctx = zstd.ZstdCompressor()
    raw = "\n".join(json.dumps(r) for r in FIXTURE_RECORDS).encode("utf-8")
    compressed = cctx.compress(raw)
    path.write_bytes(compressed)


def test_basic_conversion() -> None:
    """Convert fixture → bullet text and verify line count and format."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        fixture = tmp / "test.jsonl.zst"
        output = tmp / "output.txt"

        make_fixture(fixture)
        n = convert(fixture, output, max_positions=None, min_depth=10)

        lines = output.read_text(encoding="utf-8").strip().split("\n")

        assert n == 3, f"Expected 3 positions (depth >= 10), got {n}"
        assert len(lines) == 3

        for line in lines:
            parts = line.split(" | ")
            assert len(parts) == 3, f"Bad format: {line}"
            fen, score, wdl = parts
            assert fen.strip(), "FEN is empty"
            int(score.strip())
            assert wdl.strip() in ("0.0", "0.5", "1.0"), f"Bad WDL: {wdl}"

        assert "-30" in lines[0]
        assert "-40" in lines[1]
        assert "-32000" in lines[2]
        assert "0.0" in lines[2]


def test_max_positions() -> None:
    """The --max flag limits output."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        fixture = tmp / "test.jsonl.zst"
        output = tmp / "output.txt"

        make_fixture(fixture)
        n = convert(fixture, output, max_positions=1, min_depth=10)
        assert n == 1


def test_min_depth_filter() -> None:
    """Positions below min-depth are skipped."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        fixture = tmp / "test.jsonl.zst"
        output = tmp / "output.txt"

        make_fixture(fixture)
        n = convert(fixture, output, max_positions=None, min_depth=25)
        assert n == 1, f"Expected 1 position (depth >= 25), got {n}"


if __name__ == "__main__":
    test_basic_conversion()
    test_max_positions()
    test_min_depth_filter()
    print("All tests passed.")
