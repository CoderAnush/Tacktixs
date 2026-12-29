# Tacktixs

A from-scratch chess engine with two modes:

- **Engine Mode**: recommends the objectively strongest move (a Rust NNUE engine speaking UCI).
- **Human Mode**: recommends the best *practical* move for a human of a given rating, ranked by expected score against a rating-conditioned opponent model trained on the Lichess open database.

Study and analysis use only: Tacktixs is not meant for assistance during live rated games.

**Status:** planning complete, implementation starting. Engine strength is reported as a measured rating against anchor engines (see `docs/adr/0001-engine-mode-targets-a-measured-rating.md`); it does not claim "Stockfish level".

## Build and run

Requires the stable Rust toolchain (via `rustup`) and, on Windows, the Visual Studio Build Tools with the C++ workload. Windows Smart App Control must be off, because it blocks freshly compiled executables (symptom: `os error 4551`).

**First, keep build output out of OneDrive (ADR 0005).** Set `CARGO_TARGET_DIR` to a folder outside the synced tree, once per machine, then **open a new terminal** (`setx` only affects terminals opened afterwards):

```
setx CARGO_TARGET_DIR C:\data\tacktixs\target
```

Then build and test:

```
cargo build --release
cargo test
```

With the variable set, binaries are under `%CARGO_TARGET_DIR%\release\` instead of `target/`. CI uses the default location.

The engine is a UCI program: point a chess GUI or `fastchess` at `tacktixs.exe` (or run it and send `uci`, `isready`, `quit`).

`go perft N` counts the legal move sequences of length `N` from the current position, split by first move:

```
position startpos moves e2e4
go perft 3
```

The published reference counts are checked by `cargo test`. The deepest ones need an optimised build and are ignored by default:

```
cargo test --release --test perft -- --ignored
```

## Where things are

- `GLOSSARY.md`: the project's vocabulary (Engine Mode, Human Mode, Practical move, ...).
- `docs/adr/`: architecture decisions and why they were made.
- `docs/research/`: the primary-source research behind the spec.
- Issues: the spec and its tracer-bullet tickets. Work happens one ticket per branch, merged by pull request.

## License

MIT. See `LICENSE`. The engine is written clean-room; see ADR 0004.
