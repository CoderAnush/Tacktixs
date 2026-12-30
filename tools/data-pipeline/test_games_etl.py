"""Fixture tests for the Lichess games ETL: filters, clocks, splits, shards.

Run:  python test_games_etl.py     (requires zstandard and pyarrow)
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq
import zstandard as zstd

import lichess_games_etl as etl

SAN = "e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O".split()


def movetext(plies: int, clocks: bool = True) -> str:
    out = []
    for i in range(plies):
        move = SAN[i % len(SAN)]
        if i % 2 == 0:
            out.append(f"{i // 2 + 1}.")
        out.append(move + ("?!" if i == 3 else ""))
        if clocks:
            out.append(f"{{ [%clk 0:{max(0, 5 - i // 4):02d}:{(59 - i) % 60:02d}] }}")
    return " ".join(out) + " 1-0"


def game(
    game_id: str,
    white: str = "1520",
    black: str = "1580",
    tc: str = "180+2",
    termination: str = "Normal",
    result: str = "1-0",
    plies: int = 16,
    variant: str | None = None,
    clocks: bool = True,
) -> str:
    tags = [
        ("Event", "Rated Blitz game"),
        ("Site", f"https://lichess.org/{game_id}"),
        ("Result", result),
        ("WhiteElo", white),
        ("BlackElo", black),
        ("TimeControl", tc),
        ("Termination", termination),
    ]
    if variant:
        tags.append(("Variant", variant))
    head = "\n".join(f'[{k} "{v}"]' for k, v in tags)
    return f"{head}\n\n{movetext(plies, clocks)}\n\n"


def fixture_pgn() -> str:
    games = [game(f"keep{i:04d}") for i in range(300)]
    games += [
        game("bullet001", tc="60+0"),
        game("cross001", white="1520", black="1720"),
        game("noelo001", white="?"),
        game("abandon1", termination="Abandoned"),
        game("short001", plies=6),
        game("variant1", variant="Atomic"),
        game("lowelo01", white="600", black="650"),
        game("daily001", tc="-"),
        game("unfinish", result="*"),
        game("bandlow1", white="1400", black="1450"),
        game("noclk001", clocks=False),
    ]
    return "".join(games)


class MovetextTests(unittest.TestCase):
    def test_moves_numbers_and_annotations_are_stripped(self) -> None:
        moves, _ = etl.parse_movetext(movetext(6))
        self.assertEqual(moves, ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"])

    def test_clocks_are_read_in_seconds_per_move(self) -> None:
        _, clocks = etl.parse_movetext("1. e4 { [%clk 0:03:00] } e5 { [%clk 0:02:59] } 2. Nf3 1-0")
        self.assertEqual(clocks, [180, 179, None])

    def test_speed_classes_follow_lichess_estimated_duration(self) -> None:
        self.assertEqual(etl.speed_of("60+0"), "bullet")
        self.assertEqual(etl.speed_of("180+0"), "blitz")
        self.assertEqual(etl.speed_of("600+5"), "rapid")
        self.assertEqual(etl.speed_of("1800+0"), "classical")
        self.assertIsNone(etl.speed_of("-"))


class SplitTests(unittest.TestCase):
    def test_a_game_always_lands_in_the_same_split(self) -> None:
        self.assertEqual(etl.split_for("AbCd1234"), etl.split_for("AbCd1234"))

    def test_split_sizes_are_close_to_the_target_shares(self) -> None:
        ids = [f"g{i:06d}" for i in range(20000)]
        share = {s: sum(etl.split_for(i) == s for i in ids) / len(ids) for s in etl.SPLITS}
        self.assertAlmostEqual(share["train"], 0.85, delta=0.02)
        for name in ("val", "test", "referee"):
            self.assertAlmostEqual(share[name], 0.05, delta=0.015)


class PipelineTests(unittest.TestCase):
    def run_pipeline(self, suffix: str) -> tuple[etl.Stats, Path, tempfile.TemporaryDirectory]:
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        src = base / f"games{suffix}"
        data = fixture_pgn().encode()
        src.write_bytes(zstd.ZstdCompressor().compress(data) if suffix.endswith(".zst") else data)
        out = base / "out"
        stats = etl.run(src, out, etl.Config(shard_rows=100))
        return stats, out, tmp

    def test_filters_keep_only_same_band_normal_blitz_or_slower_games(self) -> None:
        stats, _, tmp = self.run_pipeline(".pgn")
        with tmp:
            self.assertEqual(stats.games_seen, 311)
            self.assertEqual(stats.games_kept, 302)  # 300 plain, the clockless one, the 1400-band one
            self.assertEqual(stats.rejected["speed"], 1)
            self.assertEqual(stats.rejected["cross_band"], 1)
            self.assertEqual(stats.rejected["missing_rating"], 1)
            self.assertEqual(stats.rejected["termination"], 1)
            self.assertEqual(stats.rejected["too_short"], 1)
            self.assertEqual(stats.rejected["variant"], 1)
            self.assertEqual(stats.rejected["band_out_of_range"], 1)
            self.assertEqual(stats.rejected["no_time_control"], 1)
            self.assertEqual(stats.rejected["result"], 1)

    def test_zst_input_gives_the_same_result_as_plain_pgn(self) -> None:
        plain, _, tmp_a = self.run_pipeline(".pgn")
        packed, _, tmp_b = self.run_pipeline(".pgn.zst")
        with tmp_a, tmp_b:
            self.assertEqual(plain.games_kept, packed.games_kept)
            self.assertEqual(plain.rows, packed.rows)
            self.assertGreater(packed.input_bytes, 0)

    def test_shards_hold_every_kept_game_exactly_once_and_splits_are_disjoint(self) -> None:
        stats, out, tmp = self.run_pipeline(".pgn")
        with tmp:
            seen: dict[str, str] = {}
            total = 0
            for path in out.rglob("*.parquet"):
                table = pq.read_table(path)
                self.assertLessEqual(table.num_rows, 100)
                for row in table.to_pylist():
                    self.assertNotIn(row["game_id"], seen, "a game appears twice")
                    seen[row["game_id"]] = row["split"]
                    self.assertIn(f"band={row['band']}", path.parts[-3])
                    self.assertIn(f"split={row['split']}", path.parts[-2])
                    self.assertIn(row["band"], (1400, 1500))
                    total += 1
            self.assertEqual(total, stats.games_kept)
            self.assertEqual(sum(stats.rows.values()), stats.games_kept)
            self.assertEqual(set(seen.values()), set(etl.SPLITS))

    def test_a_rating_gap_limit_keeps_mismatched_games_and_bands_them_by_the_mean(self) -> None:
        pgn = "".join([
            game("same0001", white="1520", black="1580"),
            game("gap0200", white="1520", black="1720"),
            game("gap0500", white="1500", black="2000"),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "g.pgn"
            src.write_text(pgn)
            strict = etl.run(src, Path(tmp) / "strict", etl.Config())
            loose = etl.run(src, Path(tmp) / "loose", etl.Config(max_gap=300))
            self.assertEqual(strict.games_kept, 1)  # default: both players in one band
            self.assertEqual(strict.rejected["cross_band"], 2)
            self.assertEqual(loose.games_kept, 2)
            self.assertEqual(loose.rejected["cross_band"], 1)  # the 500-point gap
            rows = {r["game_id"]: r for p in (Path(tmp) / "loose").rglob("*.parquet")
                    for r in pq.read_table(p).to_pylist()}
            self.assertEqual(rows["gap0200"]["band"], 1600)  # mean 1620
            self.assertEqual((rows["gap0200"]["white_elo"], rows["gap0200"]["black_elo"]), (1520, 1720))
            self.assertEqual(rows["same0001"]["band"], 1500)  # unchanged for same-band games

    def test_a_folder_of_mirror_parquet_gives_the_same_result_as_the_pgn(self) -> None:
        """The Hugging Face mirror stores one game per row; the pipeline must not care."""
        import pyarrow as pa

        plain, plain_out, tmp_a = self.run_pipeline(".pgn")
        with tmp_a, tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            games = [(t, m) for t, m in etl.parse_games(fixture_pgn().splitlines(True))
                     if "Variant" not in t]  # the mirror holds standard games only
            mirror = base / "mirror"
            mirror.mkdir()
            for part, start in enumerate(range(0, len(games), 100)):
                chunk = games[start : start + 100]

                def rating(tags: dict, key: str):
                    return int(tags[key]) if tags.get(key, "").isdigit() else None

                table = pa.table(
                    {
                        "Event": [t.get("Event") for t, _ in chunk],
                        "Site": [t.get("Site") for t, _ in chunk],
                        "Result": [t.get("Result") for t, _ in chunk],
                        "WhiteElo": pa.array([rating(t, "WhiteElo") for t, _ in chunk], pa.int16()),
                        "BlackElo": pa.array([rating(t, "BlackElo") for t, _ in chunk], pa.int16()),
                        "Termination": [t.get("Termination") for t, _ in chunk],
                        "TimeControl": [t.get("TimeControl") for t, _ in chunk],
                        "movetext": [m for _, m in chunk],
                    }
                )
                pq.write_table(table, mirror / f"gm_x_{part:03d}.parquet")
            stats = etl.run(mirror, base / "out", etl.Config(shard_rows=100))
            self.assertEqual(stats.games_seen, plain.games_seen - 1)  # no atomic game
            self.assertEqual(stats.games_kept, plain.games_kept)
            self.assertEqual(stats.rows, plain.rows)
            self.assertEqual(stats.rejected["missing_rating"], 1)
            self.assertGreater(stats.input_bytes, 0)
            ours = {r["game_id"]: r for p in (base / "out").rglob("*.parquet")
                    for r in pq.read_table(p).to_pylist()}
            theirs = {r["game_id"]: r for p in plain_out.rglob("*.parquet")
                      for r in pq.read_table(p).to_pylist()}
            self.assertEqual(ours, theirs)

    def test_rows_carry_moves_and_clocks(self) -> None:
        _, out, tmp = self.run_pipeline(".pgn")
        with tmp:
            rows = [r for p in out.rglob("*.parquet") for r in pq.read_table(p).to_pylist()]
            first = next(r for r in rows if r["game_id"] == "keep0000")
            self.assertEqual(first["plies"], 16)
            self.assertEqual(first["moves"].split()[:4], ["e4", "e5", "Nf3", "Nc6"])
            self.assertEqual(len(first["clocks"]), 16)
            self.assertEqual(first["speed"], "blitz")
            clockless = next(r for r in rows if r["game_id"] == "noclk001")
            self.assertEqual(set(clockless["clocks"]), {-1})


if __name__ == "__main__":
    unittest.main()
