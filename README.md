# Tacktixs

A from-scratch chess engine with two modes:

- **Engine Mode**: recommends the objectively strongest move (a Rust NNUE engine speaking UCI).
- **Human Mode**: recommends the best *practical* move for a human of a given rating, ranked by expected score against a rating-conditioned opponent model trained on the Lichess open database.

Study and analysis use only: Tacktixs is not meant for assistance during live rated games.

**Status:** planning complete, implementation starting. Engine strength is reported as a measured rating against anchor engines (see `docs/adr/0001-engine-mode-targets-a-measured-rating.md`); it does not claim "Stockfish level".

## Where things are

- `GLOSSARY.md`: the project's vocabulary (Engine Mode, Human Mode, Practical move, ...).
- `docs/adr/`: architecture decisions and why they were made.
- `docs/research/`: the primary-source research behind the spec.
- Issues: the spec and its tracer-bullet tickets. Work happens one ticket per branch, merged by pull request.

## License

MIT. See `LICENSE`. The engine is written clean-room; see ADR 0004.
