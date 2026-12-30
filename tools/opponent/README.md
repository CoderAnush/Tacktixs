# Opponent model (ticket #20)

A Maia-style move-prediction network, **trained here** on Lichess games, that predicts the move a
player of one rating plays against a player of another rating. Human Mode will use it to ask
"what will this opponent reply?". It is conditioned on both ratings (the mover's and the
opponent's), all on the Lichess rating scale.

## Result (2026-12-31)

Held-out **test split, 2,127,461 positions**, never used for any choice made while training:

| | top-1 among legal moves |
|---|---|
| All test positions | **50.41%** |
| Average of the 1100 to 1900 bands (the ticket's yardstick) | **50.55%** |

**The target was "at least Maia-1's roughly 51% over the 1100 to 1900 bands". This model is
about half a point short of it** (and well short of the Maia-2 stretch figure, 53.25%). The bands
from 1600 to 1900 reach 50.9% to 51.2%; the lower bands are below.

| Mover band | Test positions | Top-1 |
|---|---|---|
| 800 | 28,091 | 45.89% |
| 900 | 53,633 | 47.37% |
| 1000 | 80,474 | 48.80% |
| 1100 | 103,015 | 49.53% |
| 1200 | 129,629 | 50.10% |
| 1300 | 156,487 | 50.14% |
| 1400 | 183,886 | 50.45% |
| 1500 | 212,900 | 50.58% |
| 1600 | 225,052 | 50.92% |
| 1700 | 227,920 | 51.03% |
| 1800 | 215,860 | 51.23% |
| 1900 | 185,331 | 50.99% |
| 2000 | 137,073 | 50.90% |
| 2100 | 87,516 | 50.62% |
| 2200 | 49,569 | 50.50% |
| 2300 | 25,702 | 49.08% |
| 2400 | 12,701 | 49.33% |
| 2500 | 5,603 | 49.53% |
| 2600 | 2,199 | 47.93% |

(A band is 100 Elo wide and named by its lower end; bands with under 1,000 test positions are
left out. The full report is `evaluate.py ... --out`.) The rating-gap games are scored too: the
band is the mover's own rating.

### Does it use the ratings?

The same model on the same test positions with a rating replaced by 1500:

| Input | Top-1 | 1100 to 1900 average |
|---|---|---|
| true ratings | 50.41% | 50.55% |
| opponent's rating set to 1500 | 50.25% | 50.48% |
| mover's rating set to 1500 | 49.80% | 50.20% |
| both set to 1500 | 49.83% | 50.22% |

The model does use them: with both blanked it loses about 0.6 points overall. But **most of that
is the mover's own rating; the opponent's rating adds only about 0.16 points**. The behaviour
tests show the network *can* depend on the opponent's rating and on the gap; on real games the
effect it found is small. Whether it is large enough for Human Mode to exploit is for the
simulated-match test (tickets #22 and #24) to say.

## What was trained, and on what

- **Games:** 5,487,306 games from 23 of the 405 files of Lichess 2023-06 (the Hugging Face
  mirror, CC0 per its dataset card; see `tools/data-pipeline/README.md` for what is verified), run
  through the games ETL with `--max-gap 300` (ratings within 300 Elo of each other, banded by the
  mean): **3,227,498 games** kept, of which 76.8% blitz, 22.3% rapid and 0.9% classical (a sample
  of the kept train games). Splits are by game id: train 85%, val 5%, test 5%, referee 5%; the
  referee split was not converted and is untouched, so 3,065,699 games went into the arrays.
- **Positions:** 150.9 million after dropping the first 10 plies of each game and any position
  where the mover had under 30 seconds left (as in the Maia papers); val and test keep every
  4th ply. 90 million random training positions were loaded (RAM limit) in each run.
- **Network:** 8 residual blocks of 64 channels, 9.48 million parameters. Input: the position from
  the mover's side (17 planes: 12 piece planes, 4 castling, en passant), see `encoding.py`.
  The two ratings go through a small network into a conditioning vector that scales and shifts
  every block and feeds the output layer, see `model.py`. Output: 4,168 move classes.
- **Training:** AdamW, batch 2048, bf16, cosine learning rate. Stage 1: 60,000 steps from scratch
  at peak 2e-3 (seed 1, 123 million positions seen). Stage 2: 30,000 more steps from the stage 1
  weights on a different random 90 million (seed 2, peak 6e-4). Stage 1 alone scored 50.27% / 50.36%
  on a 2,000,000-position sample of the test split (a smaller, differently drawn sample than the
  final figures above).
- **Cost:** peak **997 MB** of GPU memory (the budget is 8 GB), **3,789 s + 1,760 s = 93 minutes** on
  the RTX 5050 Laptop. Preparing the data took 18 minutes.
- **Model size was chosen by measurement**, not by guess: at equal wall time (12.5 minutes on a
  smaller sample) a 64-channel net scored 47.5% and a 128-channel net 46.6%.

The learning curve was still rising slowly at the end (stage 1: 45.5%, 47.8%, 48.7%, 49.4%, 49.8%,
50.1% on a validation sample every 10,000 steps; stage 2 added about 0.15 points). More data
(only 90 of the 151 million positions were used at a time) or a wider network are the obvious
next steps toward 51%; neither was tried.

## Reproduce

```
# 1. games: see tools/data-pipeline/README.md (fetch_hf_games.py, then:)
python tools/data-pipeline/lichess_games_etl.py <hf-games dir> <games dir> --max-gap 300 --shard-rows 25000
# 2. positions
python prepare.py <games dir> <data dir> --workers 12
# 3. train (stage 1, then stage 2)
python train.py <data dir> <run1> --channels 64 --blocks 8 --steps 60000 --max-train 90000000
python train.py <data dir> <run2> --channels 64 --blocks 8 --steps 30000 --max-train 90000000 \
    --seed 2 --lr 6e-4 --init <run1>/model.pt
# 4. score on the whole test split, with the rating ablations
python evaluate.py <run2>/model.pt <data dir>/test --out report.json
python test_opponent.py
```

Each run writes `config.json` (every setting and the seed), `metrics.json` (peak memory, time,
the learning curve, accuracy per band) and `model.pt`. Data and checkpoints live under
`C:\data\tacktixs` (ADR 0005), not in the repository. `python-chess` (GPL) is used for the
encoding and stays in this tooling; it never ships in the engine.

## Not done here

- Calibration of the probabilities and blunder or difficulty estimates are ticket #21.
- The model is not yet served to Human Mode; that is ticket #23.
- Games are one sample of one month (2023-06); other months and the time-control mix were not
  varied, and classical games are under 1% of the data.
