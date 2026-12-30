# Lichess Evaluated-Positions Data Pipeline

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
