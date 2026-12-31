# Human Mode estimates (ticket #21)

Calibrated move probabilities, **blunder risk** and **Move difficulty** for any candidate move,
built on the opponent model (`tools/opponent`) and the engine's scores. The words are defined in
`GLOSSARY.md`; this page says how they are computed and how well they hold up on games the
estimates never saw.

## Definitions as computed (`practical.py`, `assessor.py`)

For a candidate move *m* played by a player of rating *R* against an opponent of rating *R'*
(Lichess scale), in a position where the engine has scored every legal move:

| Quantity | Computed as |
|---|---|
| Expected score | `1 / (1 + 10^(-cp/400))` of the engine score. An approximation from centipawns, **not** a calibrated result predictor |
| Blunder | a move that loses at least **0.20** of expected score against the best move (for example equal, 0.50, to clearly worse, 0.30) |
| Blunder probability of a position | the chance a player of rating *R* plays a blunder there: the sum of the opponent model's probabilities of the moves that blunder |
| Find difficulty of *m* | the chance the player plays neither *m* nor any move within **0.05** of its expected score. With many equally good moves, none is hard to find |
| Blunder risk of *m* | after *m*, the opponent model (ratings swapped) gives the likeliest replies (enough to cover 90% of its probability, at most three); after each, the blunder probability of the player's own next move, recalibrated (below); weighted by the replies' probabilities |
| Move difficulty of *m* | `1 - (1 - find difficulty) * (1 - blunder risk)`: the chance the player fails to find the move or then blunders in its line |

The thresholds 0.20 and 0.05 are conventions, not measurements. The engine scores are at depth 6
(the same depth as the labels below).

`Assessor.assess(board, my_elo, opp_elo, moves=None, top=5)` returns these for each candidate.
Example, one move after an Italian Game middlegame position (Black to move, 1200 against 1200 and
1900 against 1900):

```
1200 v 1200:  a7a6  cp   4  p(play) 0.054  find 0.544  blunder risk 0.007  difficulty 0.547
1900 v 1900:  a7a6  cp   4  p(play) 0.084  find 0.414  blunder risk 0.002  difficulty 0.415
```

It takes about **10 seconds per call** here (four candidates, three replies each, every position
scored by a depth-6 search of all legal moves). Human Mode (#23) will have to budget for that.

## 1. Calibrated move probabilities (`calibrate.py`)

Temperature scaling: the logits are divided by one number per mover rating band, fitted on the
validation split (minimum cross-entropy), and measured on the **test split, 2,127,461 positions,
which the fit never saw**. Fitted temperatures lie between 1.007 and 1.034 (overall 1.018): the
trained model was already close to calibrated, slightly overconfident. Bands under 20,000
validation positions borrow the overall value.

Expected calibration error (ECE, 10 equal-width bins):

| | Before | After |
|---|---|---|
| Top-1 (confidence of the likeliest move against how often it was played), all positions | 1.49% | **0.90%** |
| Top-1, average of the 1100 to 1900 bands | 1.42% | **0.86%** |
| Top-5 (each of the five likeliest moves, pooled) | 0.57% | **0.43%** |
| Cross-entropy | 1.5527 | 1.5525 |

Per band the top-1 error falls in every band from 800 to 2300 (for example 1500: 1.54% to 0.87%;
2000: 1.70% to 1.37%; 2300: 2.40% to 2.06%). A single temperature cannot fix everything: the model
stays a little more confident than the players (mean confidence 0.513 against accuracy 0.506 at
band 1500), and the lowest-confidence bin is noisy. Reliability curves:
[`artifacts/reliability.png`](artifacts/reliability.png); the numbers per band are in
`artifacts/calibration-report.json`; the temperatures are in `artifacts/calibration.json`.

## 2. Blunder probability, checked against what players did (`validate_blunder.py`)

For 19,810 positions from the **test split** (1,250 per 100-Elo band from 800 to 2300), the engine
scored every legal move at depth 6; the model's probability of each move gave the predicted
blunder probability; "observed" is whether the player really played a move that lost 0.20 or more.

**Raw estimate: it ranks well but its scale is wrong.**
AUC 0.907, but it predicted 9.3% blunders against 5.9% observed, and the excess grew with
rating (band 800: 10.5% against 10.5%; band 2300: 9.8% against 3.5%). Used as it was, it would
have made strong players' lines look about three times riskier than they are.

**Fix:** a logistic recalibration of the raw estimate using the mover's rating
(`blunder_map.py`, four coefficients in `artifacts/blunder-map.json`), **fitted on a separate
sample of 19,806 validation positions** and then measured on the test positions:

| On the test sample | Raw | Recalibrated |
|---|---|---|
| Predicted mean against observed rate (5.87%) | 9.29% | **5.86%** |
| Average gap between predicted and observed, per rating band | 3.4 points | **0.37 points** |
| Average gap per decile of prediction | 3.4 points | **0.45 points** |
| Brier score | 0.0480 | **0.0423** |
| Skill against always predicting the band's own observed rate | +0.124 | **+0.227** |
| AUC | 0.907 | 0.912 |

By rating, recalibrated against observed: band 800 9.6% against 10.5%, 1500 5.0% against 5.2%,
2000 4.2% against 4.2%, 2300 3.6% against 3.4%. The deciles of prediction track the observed
rates to within half a point in nine of ten; the exception is the second riskiest tenth (11.5%
predicted, 13.8% observed, a gap of 2.3 points). The riskiest tenth: 35.3% predicted, 34.8% observed. Full tables: `artifacts/blunder-validation.json`.

## What was and was not validated

- **Validated on held-out games:** the move probabilities (calibration), and the one-ply blunder
  probability (position-level), including its dependence on rating.
- **Not validated directly:** the *composite* quantities, blunder risk of a candidate (which
  averages the validated blunder probability over the opponent's likely replies) and Move
  difficulty. Checking them against outcomes needs consecutive plies of the same game with engine
  labels at every one; the sample here keeps independent positions. They are built from validated
  parts but their own accuracy is unknown.
- **The labels are shallow:** "blunder" means the depth-6 engine sees a 0.20 drop. Subtle
  blunders that need deeper search are not counted as blunders, so observed rates are lower bounds
  on what a stronger engine would label. The check is of the model's picture of human play, not
  of the engine.
- **Positions before ply 10 and positions with under 30 seconds on the mover's clock were not
  trained on**, so the estimates should not be trusted there (an opening position gave an
  implausible 69% for a mate in one at 2000 Elo).
- One month of games (2023-06), the model's own shortfall against the 51% target (#20), and
  rating gaps up to 300 Elo only.

## Reproduce

```
python calibrate.py <opponent model.pt> <opponent data dir> <out>        # fits on val, reports on test
python validate_blunder.py <model.pt> <calibration.json> <data dir> <out> --split test
python validate_blunder.py <model.pt> <calibration.json> <data dir> <out> --split val
python fit_blunder_map.py <out> <final dir>                               # fits on val, reports on test
python test_practical.py && python test_calibration.py && python test_validation.py \
    && python test_blunder_map.py && python test_assessor.py
```

The model weights and the position arrays stay under `C:\data\tacktixs` (ADR 0005); only the small
result files are in `artifacts/`. `python-chess` is used in the **calibration, validation, referee and
simulation tooling and in tests only**. The run-time path (`recommend.py`, `assessor.py`, `predictor.py`,
`uci_client.py`, `uci_front.py` and `tools/opponent/encoding.py`) imports no chess library; it uses the
clean-room board in `tools/board`.

## Human Mode did not change when the board did (ticket #56)

`record_baseline.py` was run on the commit before the change and wrote `artifacts/recommend-baseline.json`: the
opponent model's move probabilities for 40 positions and the complete `recommend()` answer for 22 (castling,
en passant, promotion, a lone legal move, a check, and real Lichess positions) at a spread of ratings, with the
engine at depth 6. `test_baseline.py` replays it on whatever is checked out: moves, rankings, centipawns and SAN
must be identical, probabilities equal to six places (the two boards list legal moves in a different order and the
model's float32 softmax moves in its last bit, measured at 1.2e-7 from the order alone). It also checks that
`encoding.py` gives the same board encoding and move indices as python-chess on every ply of 12 real games and the
special positions, and that the run-time modules import no chess library.

```
python test_baseline.py        # about a minute; the recorded-answers class needs the engine, net and model
```

# Simulated matches and the referee (ticket #22)

The pre-registered acceptance test (`docs/preregistration-human-mode.md`) needs an independent
referee and a harness that plays an arm against a baseline in pairs.

| File | Role |
|---|---|
| `referee.py` | loads the referee model; refuses a checkpoint that is the opponent model's file or was not trained on the referee split |
| `simulate.py` | `play_game`, `play_pair` (same start position and random draws for both arms), adjudication `Rules`, `summarize` (mean difference, 95% interval), `sample_start_positions` |
| `run_match.py` | runs many pairs on worker processes, resumable, writes `results.jsonl`, `manifest.json` (commit, dirty flag, fingerprints, seeds) and `summary.json` |
| `uci_client.Engine.best_move` | the engine's choice and score at a fixed depth, for the baseline and for adjudication |

**Referee.** 96 channels × 6 blocks (9.9 M parameters), trained on the referee split only
(8,665,519 positions from 161,799 games disjoint from the opponent model's), seed 7, 25,000 steps,
2,698 s, peak 1.1 GB of GPU memory. Held-out top-1 on the test split: **47.43%** (the opponent
model: 50.41%): weaker but independent. Numbers: `artifacts/referee/metrics.json`.

**Simulated user.** A user of rating R takes the advice with probability `Rules.advice_taken` on each
turn and otherwise plays a referee-style move at rating R. This was added after the first smoke run:
an engine-strength player (advice taken always) scored 0.99 to 1.00 against the referee, so there was
no room for advice to help. With `advice_taken = 0.5` the baseline scores 0.89.

**Smoke run (not a result about Human Mode).** `run_match.py` with engine arms only, 4 workers, 3
rating bands, positions from the referee split (`artifacts/smoke-*`):

| Run | Pairs | Arm − baseline | 95% interval | What it shows |
|---|---|---|---|---|
| Null control: engine depth 6 against itself | 24 | **+0.0000** | 0 to 0 | the pairing is exact: every pair has identical games |
| Positive control: engine depth 2 against depth 6 | 90 | **−0.172** | −0.269 to −0.075 | a weaker arm is detected; scores 0.722 against 0.894 |

About 2.8 to 3.0 s per pair per worker for engine arms. The Human Mode arm will cost more per move;
a pilot of at most 500 pairs measures it (see the pre-registration), and `recommend()` is ticket #23.

```
python run_match.py <out> --referee <model.pt> --opponent <model.pt> --positions <referee arrays> \
    --engine <tacktixs.exe> --net <net.nnue> --arm engine:2 --baseline engine:6 --pairs-per-band 30
python test_simulate.py && python test_referee.py
```

# recommend() (ticket #23)

`recommend.py` is Human Mode's entry point: ranked **Practical move** candidates for a position.

```python
recommend(position, my_rating, opponent_rating, time_control=None, *, assessor,
          scale="lichess", scale_table=None, candidates=3, max_loss=0.10) -> Recommendations
```

- **Candidates** are the engine's `candidates` best moves among those that lose at most `max_loss`
  (0.10) of expected score against the best, so Human Mode cannot recommend a clear mistake because
  of model noise. Both numbers are set from principle, not tuned on simulated matches (see the
  pre-registration).
- **Ranking** is by *practical score*: after the move, the Opponent model's likely replies (enough
  to cover 90% of its probability, at most two, ratings swapped); after each, the player's own
  next move as the model says a player of that rating would pick it, valued by the engine.
  Games ended by the move or the reply are worth 1, 0.5 or 0.
- **Each candidate** carries `engine_cp` and `engine_expected_score` (the engine's view),
  `practical_score`, `blunder_risk` (recalibrated by `artifacts/blunder-map.json`), `difficulty`
  (Move difficulty) and `play_probability`.
- **Rejected with a message:** text that is not a FEN; an impossible position (for example
  `MISSING_KING: a side has no king`, `OPPOSITE_CHECK: ...`); a finished game (checkmate,
  stalemate, a drawn position); a rating that is not a number between 100 and 4000; a malformed
  time control. Nothing reaches the engine for a rejected request.
- **Rating scale.** All ratings are **Lichess** ratings. `scale="chesscom"` adds 200 points, a
  community rule of thumb (there is no official conversion; Lichess's own rating page says ratings
  cannot be compared across pools, and community estimates range from 100 to 400 points depending
  on level and time control). Any other scale (FIDE, USCF, ...) is refused unless you supply a
  table of `[their rating, Lichess rating]` points (`--scale-table`). The output always states the
  scale and what was converted. A rating outside 800–2600 (the range the models were fitted on)
  gives a warning.
- **Time control** (`"300+3"` or `"300"`) is validated and echoed but **not used**: neither the
  engine search nor the Opponent model takes a clock, and the output says so in a warning.
- For analysis and study only; not for assistance in live rated games.

Command line, same behaviour (about 15 s for four candidates with the earlier defaults of 5 candidates and 3 replies):

```
python recommend.py --fen "<FEN>" --my-rating 1300 --opponent-rating 1200 --scale chesscom \
    --engine <tacktixs.exe> --net <net.nnue> --model <opponent model.pt> [--json] [--candidates 3]
```

A real run (Italian Game, Black to move, Chess.com 1300 against Chess.com 1200, so Lichess 1500
against 1400):

```
 #  move      engine  practical  blunder risk  difficulty  p(play)
 1  a5         +0.00      0.487         0.004       0.486    0.053
 2  h6         +0.00      0.485         0.002       0.485    0.133
 3  a6         +0.04      0.484         0.005       0.504    0.079
 4  Kh8        -0.08      0.454         0.006       0.075    0.003
```

The differences between the top candidates are small, as they are in a quiet position; the
practical score is mostly separating `Kh8` (a poor move that a player rarely finds) from the rest.

**Human Mode arm in the harness.** `run_match.py --arm recommend` plays the top recommendation. A
15-pair pilot with the pilot seed (arm against the engine's top move, 4 workers) took 246 s with
5 candidates and 3 replies: **about 56 s per pair per worker**, too slow for 24,000 pairs. With
3 candidates and 2 replies (the defaults now, fixed before any acceptance run: see the
pre-registration) the same pilot took 137 s, **27.3 s per pair per worker**: about 30 hours for
24,000 pairs on 6 workers. The pilots' scores (+0.067 and +0.100 over 15 pairs, intervals about
±0.2) say nothing and are not used for anything. Summaries: `artifacts/pilot-recommend`.

Tests: `test_ratings.py` (8), `test_recommend.py` (14, at the `recommend()` seam with fixed positions,
a recorded opponent distribution and a scripted engine), `test_assessor.py` (15), `test_run_match.py` (2).

# UCI front-end (ticket #25)

`uci_front.py` makes Human Mode a UCI program for a chess GUI. Options: `PlayerRating`,
`OpponentRating` (Lichess scale, 100 to 4000), `RatingScale` (`lichess` or `chesscom`),
`TimeControl` (accepted, not used), `MultiPV` (candidates shown, 1 to 8), `Depth`, and the paths
`EnginePath`, `EvalFile`, `OpponentModel`. Each `go` answers with one `info ... multipv i score cp ... pv ...`
line per candidate, `info string` lines with the practical score, blunder risk, Move difficulty and
play probability, the scale note and warnings, then `bestmove` (the Practical move), or
`bestmove 0000` with a reason for a position that cannot be advised on. Anything that goes wrong
still gets a `bestmove 0000`, so a GUI is never left waiting. GUI setup: `RELEASE-NOTES.md`.

`test_uci_front.py` (19 tests) speaks the protocol at the text boundary with stand-in models, and
runs the real front-end as a process over a pipe with the real engine and model. It was also driven
by `fastchess` for six moves against the engine (legal moves, scores parsed). Note that `fastchess`
splits `args=` on spaces, so give the script directory with `dir=`.

Release: `scripts/release.ps1` (package) and `scripts/release.ps1 -Verify` (reproducibility check);
`docs/data-licences.md` for the data and licence summary.
