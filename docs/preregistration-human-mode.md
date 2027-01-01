# Pre-registration: the Human Mode acceptance test

Committed before any acceptance run (ticket #22; the run itself is ticket #24). Spec: #1, "Human
Mode earns its place only if a pre-registered simulated-match test shows it beating the
'follow the engine's top move' baseline at the same rating, judged by an independent referee
model. A null or negative result is an accepted, reportable outcome."

After this file is merged, **nothing in it changes**. A change after the fact is a deviation and is
reported as one in the results (see "Deviations").

## Question and hypothesis

For a simulated player of rating R who takes advice on some of their moves, and an opponent of the
same rating R, does advice from Human Mode (**the arm**) earn a higher expected score than advice
that is simply the engine's top move (**the baseline**)?

- **H1:** mean(score of arm − score of baseline) > 0.
- **H0:** it is zero or negative. This outcome is accepted and published.

## Design

**Pairs.** The unit is a *pair*: one start position played twice, once by the arm and once by the
baseline, with the same random draws (the harness is `tools/humanmode/simulate.py`; a null control,
arm = baseline, must and does give a difference of exactly 0 in every pair, which shows the
pairing and determinism hold).

**Simulated user.** The player, who has the move at the start position, is simulated as follows. On
each of their turns they play the advised move with probability **0.5**, and otherwise a move
sampled from the referee model at the player's rating. The opponent is the referee model, sampled
at its own rating (temperature 1, uncalibrated). Whether advice is taken on a turn is decided by a
draw that does not depend on what the advice is, so both arms' users take advice on the same turns.

*Why 0.5, and why not an engine that plays every move:* in the smoke runs an engine-strength player
scored 0.99 to 1.00 against the referee, leaving no room for any advice to help. With half the
moves advised the baseline scored 0.89 and a deliberately weaker arm lost 17 points
(`tools/humanmode/artifacts/smoke-*`), so the test can see a difference in either direction. 0.5
was chosen from those smoke runs (not from any Human Mode result, none existed) and is fixed here.

**Strata and size.** Three rating bands, equal sized: games from the 1100–1199, 1500–1599 and
1900–1999 bands of the referee split, both sides rated 1150, 1550 and 1950 respectively. **8,000
pairs per band, 24,000 pairs in all, so 24,000 games per arm** (at least 20,000, as the spec
requires).

**Start positions.** Positions from games of the **referee split** (a salted hash of game id, 5% of
games, disjoint from the train, validation and test splits the opponent model and Human Mode's
calibration used). Plies 12–60; at least 20 legal moves; the engine (net1, depth 6) scores the
position between −100 and +100 centipawns for the side to move. Alternate positions are mirrored so
the arm plays Black in half of the games. Positions are drawn with `--seed 2026` (position seed =
2026 plus the band's lower bound; game seed = 2026 × 1,000,003 + the pair's index).

**Game rules.** A game ends at checkmate or at a draw by rule (including claimable repetition and
the fifty-move rule), or earlier by adjudication: the arm's evaluation (net1, depth 6) at least +800
or at most −800 centipawns on three consecutive turns of the arm decides the game; after 160 plies
from the start position the game is scored 1 or 0 if the arm's evaluation is at least +300 or at
most −300, otherwise a draw. Scores: win 1, draw 0.5, loss 0.

**Engine settings.** Both arms use the same engine, net and search depth: the Tacktixs release
build, net1 (the v3-format file, SHA-256 `3a90687ec3402de42faaf5fc13c133df114c52bdbdb3c483855919dc01ff45a6`; `docs/strength.md` gives the hash of its v2 predecessor), fixed depth 6, one thread, a
16 MB hash cleared before every search. The baseline's advice is the engine's best move at that
depth; Human Mode's engine scores are at the same depth. This removes extra search as an
explanation for any difference.

**The referee.** A move-prediction network of 96 channels and 6 blocks (9.9 M parameters), trained
only on the referee split (8,665,519 positions, 25,000 steps of 2,048, seed 7) and
shaped differently from the opponent model (64 × 8, trained on the train split). Its
held-out top-1 accuracy on the test split is **47.43%** (the opponent model: 50.41%). Its SHA-256 is
`72b92aadad24d0a02f1fca23ae2cb215b070ab25dda1b3ae9213d36ba948b8b1`; the opponent model's is
`860c48a6624d2e820eb469628df09fa0f45a79ed5d7efd9179b779136a4cf47c`. The harness refuses to load a
referee that is the same file or was not trained on the referee split.

**The Human Mode arm.** The move ranked first by `recommend()` (ticket #23) at the git commit
recorded in the run manifest, which must have a clean working tree. Its opponent model, calibration
(`tools/humanmode/artifacts/calibration.json`), blunder map and ranking rule are those at that
commit.

## Primary analysis

For each pair, d = score(arm) − score(baseline), one of −1, −0.5, 0, 0.5, 1. Over all 24,000 pairs:

- estimate: the mean of d;
- standard error: the sample standard deviation of d divided by √24,000;
- 95% interval: the mean ± 1.96 standard errors (`simulate.summarize`);
- **the test: H1 is supported if and only if the interval's lower end is above 0.** This is one test
  at the 2.5% one-sided level, run once. Nothing else decides the outcome.

Precision. In the smoke run the standard deviation of d was 0.47 with a deliberately different arm;
at 0.5 the standard error with 24,000 pairs is 0.0032, so the interval is about ±0.6 points wide
and an effect of about 0.9 points would be detected 80% of the time. If the real standard deviation
is 0.3 those figures are ±0.4 and 0.5 points; at 0.7 they are ±0.9 and 1.3. A true difference below
the width of the interval can be missed, and a result inside it is reported as inconclusive, not as
"no effect".

## Secondary analyses (reported; they do not decide the outcome)

1. The same mean difference with its interval for each band separately.
2. The arm's and the baseline's mean score, and how games ended (checkmate, rule draw, adjudicated,
   move cap).
3. Only the pairs in which both games ended by checkmate or a draw by rule.
4. Advice taken with probability 0.25 and 0.75 instead of 0.5, on the first 1,500 pairs of each
   band (same positions and seeds).

## Stopping rule

Fixed size: all 24,000 pairs are played and the analysis is run once on the complete set. There are
no interim looks, no early stopping for a good or bad result, and no extension if the result is
close. A crashed or interrupted pair is replayed from the same position and seed (the runner resumes
from its results file); a pair is never dropped or replaced because of its outcome.

## What may and may not happen before the run

- A **pilot of at most 500 pairs**, with a different position seed (`--seed 1`) from the one above,
  is allowed to measure time per pair and find crashes. Its scores are not used to alter anything.
- Human Mode's components (opponent model, calibration, blunder map, ranking rule and its
  parameters) **must not be fitted, selected or tuned using the referee model or any simulated-match
  result**; that would make the test circular. They are fixed from the opponent model and the
  observational data.
- The harness, rules and settings above are frozen by this commit. A bug fix to the harness is
  allowed only if it is found by a test, and is recorded as a deviation.

## Reporting

The report (committed under `docs/`) gives the manifest (commit, fingerprints, seeds, settings),
the primary result with its interval, every secondary analysis, and every deviation from this
document. Raw per-pair results stay under `C:\data\tacktixs` (ADR 0005). If H1 is not supported the
spec and README are updated to say so, and Human Mode is described as it is: an analysis aid whose
benefit over the engine's top move was not shown.

## Limits of the test, stated in advance

A pass shows a gain against a *simulated* opponent and a *simulated* advice-taking player; it does
not show a gain for real players. The referee is weaker than the opponent model (47.4% against
50.4%), so Human Mode may be exploiting what a weaker imitation gets wrong. The engine and the
adjudication are the same net at depth 6, so very deep positional truths are out of reach of the
scoring. One month of games (2023-06) supplied all the models and positions.

## Settings fixed after the merge of this document and before any acceptance run

These were decided after `recommend()` existed (ticket #23) and **before any acceptance run**, so
they are part of the design, not deviations. They were chosen for cost, from the time a 15-pair
pilot took (`--seed 1`, the pilot seed), never from its scores.

- **Human Mode arm settings:** the engine's 3 best moves among those within 0.10 expected score of
  the best (`candidates=3`, `max_loss=0.10`); the 2 likeliest opponent replies (`reply_mass=0.9`,
  `max_replies=2`); depth 6 throughout. With the first defaults (5 candidates, 3 replies) the pilot
  took 56.5 s per pair per worker; with these, 27.3 s. Fewer searches per call is the only change.
- **Workers:** 6 worker processes, each with its own engines and CPU copies of both models (memory
  on the 15 GB laptop does not allow many more). The runner records every setting in
  `manifest.json`.
- **Secondary analysis 4** (advice taken 0.25 and 0.75) is run with `--limit-per-band 1500`, which
  keeps the first 1,500 pairs of each band with their original indices and therefore the same
  positions and seeds as the primary run.
- **Where the run starts from:** a separate git worktree at the merge commit, so the working tree
  is clean (`working_tree_dirty: false` in the manifest) and unaffected by later development.

## Deviations

1. **A harness bug fix, found by a test (2027-01-01).** The primary run stopped at 5,236 of 24,000 pairs with
   `ValueError: max() iterable argument is empty` in `uci_client._score_forced_move` (issue #90). A lone legal move is
   played without a search, so the engine prints no score for it; the code then scored the position after that move by
   searching it, and when that position also had a lone legal reply there was nothing to read. The run's log holds two
   tracebacks of this error, so the earlier unexplained stops of the run were very probably the same crash (the log is
   UTF-16 and had not been searched for a traceback).
   - **The change:** when the reply is forced too, the function follows the line one more move (capped at 10 moves, then
     level). Commit `d3906f2` in the run's worktree (the merge commit `0aae993` plus only this change), and the same
     change on `main`, with `tools/humanmode/test_uci_client.py`, which fails with the production error before the
     change and passes after it. The Human Mode suites, including the recorded-answers baseline, pass unchanged.
   - **Effect on results:** none on any pair already played. The changed code runs only where the old code raised, and a pair
     that finished never raised. The pair that crashed is replayed from the same position and seed, as the stopping rule
     requires. The run resumed at 21:58 IST from its 5,236 completed pairs.
   - **Scheduling, not design:** the launcher wrote its exit marker on the crash, so the two sensitivity runs (advice taken
     0.25 and 0.75) started at 21:04 while the primary was down instead of after it finished. Search is depth-limited, not
     time-limited, so running them together changes when results arrive, not what they are. They started on the
     unpatched code; if either stops on the same error it is restarted on the patched worktree and resumes.
