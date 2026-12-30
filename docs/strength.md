# Measured strength

Everything here names its scale (ADR 0001). **There is no CCRL, `UCI_Elo` or Lichess rating for
Tacktixs yet.** The measurements are Elo differences between engines playing each other on one
machine, at one time control.

## Where Tacktixs stands (2026-12-30, network `net1`)

**About 930 Elo below akimbo 0.8.0 at equal time** (10+0.1 per game, one thread, this laptop),
give or take roughly 90 from the match statistics alone, plus an unmeasured systematic error
from the sub-second rungs described below.

Anchor: [akimbo](https://github.com/jw1912/akimbo) 0.8.0 (`akimbo-0.8.0-avx2.exe`) and 0.7.0,
chosen because they are NNUE engines trained with the same trainer (`bullet`) and are freely
downloadable. Tacktixs: the 512-hidden SCReLU network of ticket 15, `net1`
(SHA-256 `DED6F9772B31E8A92D9A34B2904D6DC0782FC2E34C406B19194EE34B8B939D84`), single thread.

### Method

At equal time the anchor wins almost every game (a 20-game probe: 0 wins, 1 draw, 19 losses),
so the gap cannot be read from one match. `scripts/ladder.ps1` chains matches instead.
All use random openings from the fastchess `openings.epd`, both colours, 6 games at once:

| Match | Games | Elo (95%) |
|-------|-------|-----------|
| A  Tacktixs at 10+0.1 vs akimbo 0.8.0 at 0.4+0.004 (1/25 of the time) | 200 | -130.9 +/- 38.2 |
| B  akimbo 0.8.0 at 1+0.01 vs itself at 0.4+0.004 | 200 | +284.9 +/- 47.8 |
| C  akimbo 0.8.0 at 2.5+0.025 vs itself at 1+0.01 | 200 | +219.9 +/- 38.9 |
| D  akimbo 0.8.0 at 6.25+0.0625 vs itself at 2.5+0.025 | 200 | +202.6 +/- 33.7 |
| E  akimbo 0.8.0 at 10+0.1 vs itself at 6.25+0.0625 | 160 | +88.7 +/- 36.5 |

Tacktixs minus akimbo 0.8.0 (both at 10+0.1) = A - (B + C + D + E) = -130.9 - 796.1
= **-927 Elo**, with the errors added in quadrature: +/- 88.

Cross-checks: against akimbo 0.7.0 on rung A, Tacktixs scored the same (-130.9 +/- 39.4, 200
games), so the two anchors are about as strong as each other at this time control. The direct
equal-time probe (2.5% score over 20 games, about -640 Elo) agrees in direction; a score that
low cannot resolve the size of the gap, so it is a lower bound on it.

### Limits of this measurement

- The ladder rungs run at 0.4 s to 10 s per game. At the short end per-move overheads (the
  engine start-up and the match runner's own latency) take a visible share of the clock, which
  probably inflates the Elo per time doubling (about 160-200 per doubling here, higher than
  usual). That would overstate the gap. This error is not included in the +/- above.
- Rungs are assumed to add. Elo differences between engines of very different strength are not
  perfectly additive.
- One machine, one thread, 10+0.1: not comparable with CCRL (40 moves in 15 minutes on their
  hardware) or with Lichess ratings.

### Translating to a rating list, loosely

The akimbo README lists akimbo 0.8.0 at CCRL 40/15 3438 (0.7.0: 3389). That is the project's own
table, not the CCRL site, so it is **unverified**. If it held on this machine's scale,
Tacktixs `net1` would be roughly 2,500 on that scale. That is a rough illustration, not a
rating, and nothing in this repository should quote it as one. A real number needs a CCRL-style
run on a rated pool, or a ladder anchored to engines whose rating has been verified.

## Network experiments

See `docs/network-experiments.md`. The first network (+161 Elo over the handcrafted evaluation)
is documented in `tools/trainer/README.md`.

## Reproduce

```powershell
.\scripts\ladder.ps1 -Engine <tacktixs.exe> -Net <net1.nnue> -Anchor <akimbo-0.8.0-avx2.exe>
```

Each match writes a fastchess log and a PGN under `-OutDir`; take the `Elo:` line from each log.
