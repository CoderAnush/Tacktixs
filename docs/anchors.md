# Anchor engines and measurement methodology

This document records the anchor engines used for Tacktixs strength measurement,
their sources, and the methodology behind the rating estimates.

## Rating scale

The numbers produced by `scripts/gauntlet.ps1` are **fastchess Elo estimates,
anchored to approximate CCRL 40/15 ratings** of the anchor engines. They are
**not** official CCRL ratings. Differences from a true CCRL rating include:

- **Time control:** We use 10+0.1 (10 s base + 0.1 s increment) for fast
  development iteration. CCRL 40/15 uses 40 minutes + 15 seconds per move.
- **Opening book:** None yet (games start from the standard position). CCRL
  uses curated opening books.
- **Hardware:** Results are from a single development machine, not the
  standardised CCRL hardware.

Treat these numbers as development guidance, not publication-quality ratings.

## SPRT methodology

`scripts/sprt.ps1` runs a Sequential Probability Ratio Test via fastchess to
compare two engine builds. Default parameters:

| Parameter | Default | Meaning |
|-----------|---------|---------|
| Elo0      | 0       | Null hypothesis: no Elo gain |
| Elo1      | 5       | Alternative hypothesis: at least 5 Elo gain |
| alpha     | 0.05    | False positive rate (accept H1 when H0 is true) |
| beta      | 0.05    | False negative rate (reject H1 when it is true) |

A strength-affecting change must pass SPRT before merging (ADR 0001).

## Time controls

| Script    | Default TC | Use case |
|-----------|-----------|----------|
| gauntlet  | 10+0.1    | Rating estimate against anchors |
| sprt      | 10+0.1    | A/B comparison of two builds |

These are bullet time controls chosen for fast iteration. When the engine is
stronger and games take longer, we may switch to longer controls.

## Opening book / suite

Currently: **none**. All games start from the standard opening position.

A curated opening book (e.g., UHO or noob_3moves) will be added when the
engine's playing strength warrants it. Without a book, results have higher
variance because the same openings repeat, but for a 1-ply engine the
measurement is dominated by the engine's weakness, not opening selection.

## Anchor engines

> Correction, 2026-12-30: this page used to list akimbo 0.7.0 at ~2450 and 0.8.0 at ~2600.
> Those figures had no source. The akimbo README lists 3389 and 3438, which is what is quoted
> below; both are still the project's own statement, not read from the CCRL site. The engines
> are far stronger than Tacktixs, so equal-time matches say little; `scripts/ladder.ps1` chains
> matches through time-reduced anchors instead (see `docs/strength.md`).

### akimbo 0.7.0

| Field | Value |
|-------|-------|
| Author | Jamie Whiting |
| Source | <https://github.com/jw1912/akimbo/releases/tag/v0.7.0> |
| License | MIT |
| CCRL 40/15 rating, as listed in the akimbo README | 3389 (unverified against CCRL itself) |
| Rating source | <https://github.com/jw1912/akimbo#readme>, release table, read 2026-12-30 |
| Binary | `C:\data\tacktixs\tools\engines\akimbo-0.7.0\akimbo-0.7.0-win-avx2.exe` |
| Redistribution | MIT license permits redistribution. Binaries are stored locally under the data directory, **not** checked into the repository (ADR 0005). |

### akimbo 0.8.0

| Field | Value |
|-------|-------|
| Author | Jamie Whiting |
| Source | <https://github.com/jw1912/akimbo/releases/tag/v0.8.0> |
| License | MIT |
| CCRL 40/15 rating, as listed in the akimbo README | 3438 (unverified against CCRL itself) |
| Rating source | <https://github.com/jw1912/akimbo#readme>, release table, read 2026-12-30 |
| Binary | `C:\data\tacktixs\tools\engines\akimbo-0.8.0\akimbo-0.8.0-avx2.exe` |
| Redistribution | MIT license permits redistribution. Binaries are stored locally under the data directory, **not** checked into the repository (ADR 0005). |

## Adding more anchors

When adding a new anchor engine:

1. Download the binary from the official release page.
2. Place it under `C:\data\tacktixs\tools\engines\<name>-<version>\`.
3. Include the LICENSE file from the release.
4. Add an entry to this document with source URL, license, and approximate CCRL rating.
5. Update the `$anchors` array in `scripts/gauntlet.ps1`.

Good anchor candidates are engines with:
- Published CCRL ratings near Tacktixs's current strength.
- Permissive licenses (MIT, Apache 2.0, BSD) for local use.
- Available Windows binaries.

## Stockfish UCI_Elo

Stockfish's `UCI_Elo` option can artificially limit its playing strength. This
is useful as a **labelled sanity check** (e.g., "Tacktixs beats Stockfish at
UCI_Elo 1000 but loses at UCI_Elo 1200"). However:

- `UCI_Elo` is on Stockfish's internal scale, which does not correspond to any
  external pool (CCRL, Lichess, FIDE).
- It is never used as the headline rating number.
- When reported, it is always labelled as "Stockfish UCI_Elo" to avoid confusion.

## Bench command

The engine supports a `bench` command that searches a fixed set of 16 diverse
positions at depth 1 and prints a total node count. This number is a
deterministic build signature: same source code always produces the same count.

- Expected count is stored in `crates/engine/bench.txt`.
- CI verifies the bench output matches after every build.
- When search or evaluation logic changes, update `bench.txt` to the new count.
