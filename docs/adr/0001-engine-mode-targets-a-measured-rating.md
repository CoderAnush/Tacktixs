# Engine Mode targets a measured rating, not "Stockfish level"

Stockfish's strength comes from a ~178.8M CPU-hour distributed test farm and networks trained on hundreds of billions of positions, which one developer on one 8 GB laptop GPU cannot reproduce. **Engine Mode** is therefore specified as a from-scratch NNUE engine with a *measured* rating on the CCRL-anchored scale (aim: roughly 3300–3500 CCRL 40/15, single thread), and no document may say "Stockfish level" without a measured number beside it.

## Considered Options

- **"Stockfish level" as the goal**: rejected; the research found no from-scratch solo path to it (see `docs/research/tacktixs-engine-and-human-model.md`, sections 0 and 2.4).
- **Wrap Stockfish for Engine Mode**: rejected by the owner; the engine is built from scratch on purpose.

## Consequences

Every rating claim names its scale (CCRL, `UCI_Elo`, Lichess are different pools). Strength is reported against published anchor engines, with `UCI_Elo` only as a sanity check.
