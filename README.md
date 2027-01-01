# Tacktixs

A from-scratch chess engine with two modes:

- **Engine Mode**: recommends the objectively strongest move (a Rust NNUE engine speaking UCI).
- **Human Mode**: recommends the best *practical* move for a human of a given rating, ranked by expected score against a rating-conditioned opponent model trained on the Lichess open database.

Study and analysis use only: Tacktixs is not meant for assistance during live rated games.

**Status:** Engine Mode plays complete UCI games with an NNUE evaluation trained on this machine. Human Mode is built (opponent model, calibrated blunder risk and Move difficulty, `recommend()`, a UCI front-end), and its pre-registered acceptance test is **running; no result yet**. Whether it beats the follow-the-engine baseline is not known, and the opponent model is about half a point short of its accuracy target (issue #20).

**Measured strength** (details and limits in `docs/strength.md`): the engine with its first network is about **930 Elo below akimbo 0.8.0 at equal time** (10+0.1, one thread, this laptop; roughly +/- 90 from match statistics alone), and the network adds **+161 Elo** over the handcrafted evaluation it replaced. There is no CCRL, `UCI_Elo` or Lichess rating yet, and the engine does not claim "Stockfish level" (see `docs/adr/0001-engine-mode-targets-a-measured-rating.md`).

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

## Human Mode

Human Mode recommends the best *practical* move for a player of a given rating against an opponent of a given rating, with the engine's evaluation, blunder risk and Move difficulty for each candidate. It is a Python program (`tools/humanmode`) that uses the engine and the opponent model:

```
python tools/humanmode/recommend.py --fen "<FEN>" --my-rating 1500 --opponent-rating 1700 \
    --engine <tacktixs.exe> --net <net1.nnue> --model <opponent model.pt>
```

It also speaks UCI (`tools/humanmode/uci_front.py`) with `PlayerRating`, `OpponentRating`, `RatingScale` and `TimeControl` options for use in a chess GUI. Setup, limits and what was and was not measured: `RELEASE-NOTES.md` and `tools/humanmode/README.md`. The acceptance test was written down before it was run: `docs/preregistration-human-mode.md`. Ratings are Lichess ratings. Study and analysis only, never during live rated games.

Human Mode runs on its own small clean-room board (`tools/board`), so the package needs only `torch` and `numpy` and contains no GPL code. `python-chess` is used in tests and data tooling only; see `docs/data-licences.md`.

## Analysis board

A local web page (Streamlit) to study positions: drag pieces to play moves, set up any position, open or paste a FEN or a PGN (main line), copy the FEN and PGN, see Engine Mode's best lines after every move, press **Analyse** for Human Mode's ranked candidates beside them, and review a whole game at your rating in the background. It is for study and analysis only. It does **not** read games from Lichess or Chess.com links, other windows or the screen, has no time-control setting (neither engine nor model uses a clock), and stores nothing: the only way out is the copy boxes.

```
pip install -r tools/frontend/requirements.txt
python -m streamlit run tools/frontend/app.py --server.address localhost --browser.gatherUsageStats false
```

Setup, settings and limits: `tools/frontend/README.md`. The release package starts it with `analysis-board.cmd`.

## Where things are

- `GLOSSARY.md`: the project's vocabulary (Engine Mode, Human Mode, Practical move, ...).
- `docs/adr/`: architecture decisions and why they were made.
- `docs/research/`: the primary-source research behind the spec.
- Issues: the spec and its tracer-bullet tickets. Work happens one ticket per branch, merged by pull request.

## License

MIT. See `LICENSE`. The engine is written clean-room; see ADR 0004.
