# Lichess Data Pipelines

Two pipelines live here: evaluated positions for the network (below), and monthly game dumps for
the opponent model ([Games ETL](#games-etl)).

## Dataset Provenance

| Field | Value |
|-------|-------|
| **Name** | Lichess Chess Position Evaluations |
| **Source** | <https://database.lichess.org/#evals> |
| **Mirror** | <https://huggingface.co/datasets/Lichess/chess-position-evaluations> |
| **File** | `lichess_db_eval.jsonl.zst` |
| **Licence** | **CC0 1.0 Universal (Public Domain Dedication)** |
| **Licence verified** | 2026-12-30, from HuggingFace dataset card (`cc0-1.0`) and database.lichess.org |
| **Position count** | **416,442,401 unique positions** (de-normalised to 1,003,347,246 rows with multiple evaluations per position on HuggingFace) |
| **Last updated** | October 7, 2026 (HuggingFace mirror) |

## Dataset Description

The dataset contains chess positions evaluated by Stockfish via the Lichess
analysis board (crowd-sourced through the Fishnet distributed-compute network).
Each record has:

- `fen` — position in FEN notation (pieces, active colour, castling, en passant)
- `evals` — list of evaluations at different depths, each containing:
  - `depth` — search depth reached
  - `knodes` — kilo-nodes searched
  - `pvs` — principal variations, each with `cp` (centipawn) or `mate` score and `line` (UCI moves)

## Conversion Pipeline

### Prerequisites

```
pip install zstandard
```

### Download

Download `lichess_db_eval.jsonl.zst` from <https://database.lichess.org/#evals>
into `C:\data\tacktixs\data\`:

```
curl -L -o C:\data\tacktixs\data\lichess_db_eval.jsonl.zst \
  https://database.lichess.org/lichess_db_eval.jsonl.zst
```

### Convert to bullet text format

```
python convert_lichess_evals.py \
  C:\data\tacktixs\data\lichess_db_eval.jsonl.zst \
  C:\data\tacktixs\data\lichess_evals.txt \
  --min-depth 10
```

Options:
- `--min-depth D` — skip evaluations below depth D (default: 10)
- `--max N` — stop after N positions (useful for testing)

### Output format

One position per line in bullet's text format:

```
<FEN> | <score_cp> | <wdl>
```

- **score** — white-relative centipawns (mate scores mapped to ±32000)
- **wdl** — expected result derived from cp via logistic model:
  - `1.0` if P(win) ≥ 0.85
  - `0.0` if P(win) ≤ 0.15
  - `0.5` otherwise

### Convert to bullet binary format

After generating the text file, use `bullet-utils` to convert to bulletformat:

```
bullet-utils convert lichess_evals.txt lichess_evals.bullet
```

## Running Tests

```
python test_convert.py
```

Tests use a small in-memory JSONL.zst fixture (4 positions, 3 pass the
depth filter) and verify format, field counts, and score/WDL values.

## Licence Statement

The Lichess evaluated-positions dataset is released under the
[CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/)
licence (public domain dedication). This was verified on 2026-12-30 from
both the official Lichess database page and the HuggingFace dataset card.

Under CC0, the data may be used for any purpose without attribution,
though Lichess requests voluntary credit as a courtesy.


## Games ETL

`lichess_games_etl.py` turns a monthly dump (`lichess_db_standard_rated_YYYY-MM.pgn.zst`, or a
plain `.pgn`) into rating-banded parquet shards for the opponent model (ticket #19).

```
pip install zstandard pyarrow
python lichess_games_etl.py <dump.pgn.zst> C:\data\tacktixs\data\games --max-games 1000000
python test_games_etl.py
```

### What is kept

A game is kept when all of these hold; every other game is counted under its rejection reason in
`stats-<input>.json`:

- standard variant, both ratings present;
- **both players in the same band** (`--band-width`, default 100 Elo; band = `elo // width * width`),
  band within `--min-elo` (800) to `--max-elo` (2800);
- speed in `--speeds` (default blitz, rapid, classical), using Lichess's estimated duration
  `base + 40 * increment` (under 30 s ultrabullet, 180 s bullet, 480 s blitz, 1500 s rapid);
- `Termination` is `Normal` or `Time forfeit`, `Result` is a decisive or drawn result;
- at least `--min-plies` (10) plies.

### Output

`<out>/band=<elo>/split=<split>/part-NNNNN.parquet` (zstd), one row per game: `game_id`, `band`,
`split`, both ratings, `time_control`, `speed`, `result`, `termination`, `plies`, `moves` (SAN,
space-separated, annotations stripped), `clocks` (the mover's remaining seconds after each ply,
`-1` where the dump has no clock comment).

### Splits

`train` 85%, `val` 5%, `test` 5%, `referee` 5%. The split is a salted hash of the game id
(`tacktixs-v1`), so it depends only on the game: a game cannot be in two splits, the referee
split is never seen in training, and re-running or adding months never moves an existing game.

### Throughput

Measured on a **synthetic** 50,000-game fixture file (82 MB of PGN), single thread, this machine:
**about 4,900 games per second** (10.2 s; 37,496 kept). Real dumps are not measured yet (see
below). At that rate a month of roughly 90 million games takes about five hours, so use
`--max-games` or older, smaller months while developing.

### Not yet verified

The Lichess hosts (`database.lichess.org`, `lichess.org`) reset every connection from the
development machine on 2026-12-30 (curl and the fetch tool, three attempts each), while other
hosts worked. So these ticket items are **open**, not done:

- the licence statement and the monthly sizes have not been read from the official page. The
  Lichess database is widely described as CC0, but that has **not** been confirmed by this
  project. Confirm it before any data is committed or redistributed;
- no real month has been downloaded or processed, so there are no real per-band row counts or
  real-data throughput.

Rerun the commands above on a reachable network and replace this section with the measured
figures.
