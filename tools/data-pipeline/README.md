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
| **Licence verified** | 2026-12-30, from the HuggingFace dataset card only (`license: cc0-1.0`). The official page database.lichess.org was unreachable that day, so it was **not** read |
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
licence (public domain dedication) according to the HuggingFace dataset card (license: cc0-1.0),
read on 2026-12-30. The official Lichess database page could not be reached that day (see
[Not yet verified](#not-yet-verified)), so the statement on the official page has not been read.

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

By default both players must share a band. `--max-gap ELO` keeps games whose ratings differ by at
most that much instead, banded by the mean of the two (same-band games keep their old label); the
opponent model (`tools/opponent`) uses `--max-gap 300` because it is conditioned on both ratings.

### Output

`<out>/band=<elo>/split=<split>/part-NNNNN.parquet` (zstd), one row per game: `game_id`, `band`,
`split`, both ratings, `time_control`, `speed`, `result`, `termination`, `plies`, `moves` (SAN,
space-separated, annotations stripped), `clocks` (the mover's remaining seconds after each ply,
`-1` where the dump has no clock comment).

### Splits

`train` 85%, `val` 5%, `test` 5%, `referee` 5%. The split is a salted hash of the game id
(`tacktixs-v1`), so it depends only on the game: a game cannot be in two splits, the referee
split is never seen in training, and re-running or adding months never moves an existing game.

### Where the games come from

The Lichess hosts (`database.lichess.org`, `lichess.org`) reset every connection from this
machine on 2026-12-30 (curl, and the web-fetch tool from a second network: `ECONNRESET`), so the
monthly `.pgn.zst` dumps could not be downloaded. The games come from the Hugging Face mirror
instead, <https://huggingface.co/datasets/Lichess/standard-chess-games>, whose dataset card states
`license: cc0-1.0` and says it is updated monthly from the official dumps. `fetch_hf_games.py`
reads it by byte range (about 1,600 games per second, one request per 1,000-game row group, only
the eight columns the ETL uses) into `gm_<month>f<file>_<row group>.parquet`, and
`lichess_games_etl.py` accepts that folder as its input:

```
python fetch_hf_games.py C:\data\tacktixs\data\hf-games\2023-06 --year 2023 --month 6 --file 100 --files-in-month 405
python lichess_games_etl.py C:\data\tacktixs\data\hf-games\2023-06 C:\data\tacktixs\data\games\2023-06
python test_fetch_hf_games.py
```

### Measured on real games (2023-06, 2026-12-30)

A **sample** of the month, not all of it: four of its 405 files (numbers 0, 100, 200, 300, spread
across the month), 954,488 games, 407 MB of fetched parquet.

| | |
|---|---|
| Games seen / kept | 954,488 / 336,967 (35%) |
| Rejected | same band required 400,843; speed (bullet and faster) 207,594; band out of range 4,624; too short 3,495; no time control 540; termination 425 |
| Splits | train 286,620; val 16,776; test 16,708; referee 16,863; no game id appears twice and no file sits under the wrong band or split (checked on the written shards) |
| Rating bands | 800 to 2,700; the most games sit in the 1,500 to 1,800 bands (about 35,000 each); above 2,400 there are under 1,100 games per band in total, and 2,700 has 21 |
| Clocks | all kept games carry clock times (the dump has them since April 2017) |
| ETL throughput | 7,494 games per second on one thread, 3.3 MB of fetched parquet per second; the 76 MB of shards are zstd parquet |

For comparison, the synthetic fixture file in the earlier measurement ran at about 4,900 games per
second; that figure said little about real data and is replaced by this one.

**Consequence for the opponent model (ticket #20):** the same-band rule drops 42% of the games,
exactly those where the two players differ by 100 Elo or more. The opponent model is conditioned
on both players' ratings, so the rating-gap games carry the signal it needs most. Ticket #20 should
decide whether to relax this rule (the rows already hold both ratings; only the band label and the
filter would change).

### Not yet verified

- The licence statement and monthly sizes on the **official** page, database.lichess.org, have not
  been read (the host was unreachable). The CC0 licence comes from the Hugging Face dataset card
  only. Confirm it against the official page before any Lichess-derived data or model is published.
- The mirror is described as a copy of the official dumps; that was not checked against a dump.
- Only a sample of one month has been processed, so band counts for the sparse bands above 2,400
  are small. More files, or more months, can be fetched with the same commands.
