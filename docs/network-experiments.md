# Network experiments

SPRT-gated experiments on the evaluation network (ticket 18). Every candidate played the
**incumbent** network with the same engine binary, 5+0.05 per game, random openings from the
fastchess `openings.epd`, both colours, 6 games at a time, SPRT with elo0 = 0, elo1 = 10,
alpha = beta = 0.05 and at most 1,500 games. A candidate is adopted only if the SPRT accepts H1.
All networks were trained identically (60 superbatches, learning rate 0.001 stepping down 10x,
score-only targets) on the same 145.5M positions from the CC0 Lichess evaluations; see
`tools/trainer/README.md`. Elo here is self-play between two networks in one engine, not a CCRL,
`UCI_Elo` or Lichess rating (ADR 0001).

| Experiment | Candidate | Incumbent | Games | Elo (95%) | Verdict | Held-out error |
|------------|-----------|-----------|-------|-----------|---------|----------------|
| Larger first layer | 512 hidden | 256 hidden | 954 | +29.2 +/- 15.0 | **H1: adopted** | 125.8 vs 129.8 cp |
| Output buckets | 8 buckets by piece count, 512 hidden | 1 output, 512 hidden | 640 | -33.8 +/- 17.6 | H0: rejected | 124.2 vs 125.8 cp |
| Activation | CReLU, 512 hidden | SCReLU, 512 hidden | 360 | -63.4 +/- 22.3 | H0: rejected | 127.3 vs 125.8 cp |

"Held-out error" is the mean absolute error against search scores of 8,000 positions never
trained on, in centipawns, for the candidate versus the incumbent.

**What was adopted:** SCReLU, 512 hidden units, a single output (`net1`, the network of ticket
15). SCReLU was already the baseline, so its experiment is the CReLU candidate losing.

**Input buckets** (king-position buckets) were not tried: the ticket asks for "input or output
buckets", and output buckets were chosen because they need no accumulator refresh when a king
moves.

**Why buckets lost despite a slightly better static fit** is not established. Two likely
causes: the Lichess positions are human-game positions with few endgames, so the low-piece
buckets are trained on little data; and a better fit on those positions says little about
the positions a search visits. Self-play data (ticket 16) may change the answer, so the format
keeps the bucket and activation fields.
