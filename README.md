<h1 align="center">Tacktixs</h1>

<p align="center">
  <b>A chess engine written from scratch, with two answers to "what should I play?"</b><br>
  <sub>The objectively strongest move, and the move that works best for a human of <i>your</i> rating.</sub>
</p>

<p align="center">
  <a href="https://github.com/anushramesh/Tacktixs/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/anushramesh/Tacktixs/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue">
  <img alt="Engine: Rust" src="https://img.shields.io/badge/engine-Rust%20%C2%B7%20UCI%20%C2%B7%20NNUE-dea584">
  <img alt="Tooling: Python 3.12" src="https://img.shields.io/badge/human%20mode-Python%203.12-3776ab">
  <img alt="Clean-room" src="https://img.shields.io/badge/clean--room-no%20Stockfish%20%2F%20Lc0%20code-success">
</p>

<p align="center">
  <img src="docs/assets/tacktixs-demo.gif" alt="Animated board: Tacktixs Engine Mode replays Morphy's Opera Game move by move, with its own evaluation bar rising to mate" width="720">
</p>
<p align="center">
  <sub>Every frame is a real Tacktixs answer: Morphy's Opera Game (Paris, 1858) replayed on the project's own board, each position scored by the engine at depth 10. Regenerate it with <code>tools/readme/make_demo_gif.py</code>.</sub>
</p>

---

## Two modes

| | **Engine Mode** | **Human Mode** |
|---|---|---|
| Asks | What is the objectively best move? | What is the best *practical* move for someone rated R, against an opponent rated S? |
| How | Rust UCI engine: alpha-beta search with a neural-network (NNUE) evaluation trained on this machine | Ranks the engine's candidate moves by **expected score against a rating-conditioned opponent model** learned from Lichess games |
| Also says | Score and best line | Blunder risk, Move difficulty, and how likely a player of your rating is to find each move |

Why two? The best move against a perfect opponent is often a poor choice against a 1500-rated one: it can demand ten accurate moves in a row, or walk past a simple, safe advantage. Human Mode tries to pick the move that actually scores best when the other side is human.

> **Study and analysis only.** Tacktixs is not built, and must not be used, for help during a live rated game, on any site, by anyone. It does not read Lichess or Chess.com links, other windows or the screen, and there is no browser extension. The analysis page says so on every screen.

## The numbers

Every figure names its scale and where it comes from. Ratings from different pools are not interchangeable (ADR 0001), so **Tacktixs has no CCRL, `UCI_Elo` or Lichess rating yet, and the project does not claim "Stockfish level".**

| What | Result | Source |
|---|---|---|
| Move generation | Published perft counts match at every depth the tests check, including the start position to depth 5 (4,865,609 positions) | `cargo test`, `tools/board` tests |
| Evaluation network | 768 → 512 ×2 → 1, SCReLU, **0.8 MB**; trained in **172 s** on a laptop RTX 5050 (8 GB) from **145.5 M** position evaluations | `tools/trainer/README.md` |
| Network vs handcrafted evaluation | **+160.9 ± 29.8 Elo** over 400 games, SPRT accepted (self-play, one engine, 10+0.1) | `tools/trainer/README.md` |
| 512 vs 256 hidden units | **+29.2 ± 15.0 Elo**, SPRT accepted after 954 games; two other ideas (output buckets, CReLU) were tested and **rejected** | `docs/network-experiments.md` |
| Engine Mode vs a named anchor | About **930 Elo below akimbo 0.8.0** at equal time (−927 ± 88, 10+0.1, one thread, this laptop), measured by a five-rung ladder because the games are too lopsided to read directly | `docs/strength.md` |
| Opponent model (Human Mode) | **50.41 %** top-1 move accuracy on held-out games; target was ~51 % (a miss of about half a point, kept open as issue #20) | `tools/opponent/README.md` |
| Move-probability calibration | Expected calibration error **1.49 % → 0.90 %** on 2.1 M held-out positions | `tools/humanmode/README.md` |
| Blunder probability | **5.86 %** predicted vs **5.87 %** observed on 19,810 held-out positions | `tools/humanmode/README.md` |
| Analysis board memory | **697 MB** peak for one full Analyse (engine + model + page) | `docs/memory-measurement.md` |
| Build | Release build is **byte-identical** across two clean builds on the author's machine (SHA-256 `9f255a95…0724a8`) | `RELEASE-NOTES.md` |
| Size and tests | ~6,200 lines of Rust and ~6,200 of Python (plus ~5,500 lines of tests); about **485 automated tests** (85 Rust, ~400 Python) | this repository |

**Not yet known:** whether Human Mode actually beats simply following the engine. That test was written down before it was run (`docs/preregistration-human-mode.md`: 24,000 paired games per arm against an independent referee, success only if the 95 % interval of the score difference is above zero) and it is **still running**. A null or negative result will be published as such.

## How it fits together

```mermaid
flowchart LR
    P["Position<br/>(drag pieces, FEN or PGN)"] --> E["Engine Mode<br/>Rust · UCI · NNUE"]
    P --> H["Human Mode<br/>Python"]
    E -- "score for every<br/>legal move" --> H
    M["Opponent model<br/>trained on Lichess games,<br/>conditioned on rating"] -- "move probabilities" --> H
    E --> O(["Objective best move"])
    H --> R(["Practical move<br/>+ blunder risk + Move difficulty"])
```

**Engine Mode** (`crates/engine`): magic-bitboard move generation, iterative-deepening alpha-beta with quiescence search, a transposition table, killer/history/countermove ordering, static exchange evaluation, late-move reductions, multi-threaded search, and an NNUE evaluation trained with [`bullet`](https://github.com/jw1912/bullet) (MIT). Decisions that changed strength went through SPRT, not intuition.

**Human Mode** (`tools/humanmode`): for each candidate move it looks at the replies the opponent model expects at the chosen rating, and scores the move by expected result (1 = win, 0.5 = draw, 0 = loss). Blunder risk is calibrated per rating against held-out games. Human Mode runs on its own small clean-room board (`tools/board`, MIT, verified against published perft counts), so the package needs only `torch` and `numpy` and contains no GPL code.

**Analysis board** (`tools/frontend`): a local [Streamlit](https://streamlit.io) page with a draggable board, Engine Mode's lines after every move, Human Mode's ranked candidates beside them, any position you set up, FEN and PGN open and copy, and **Game review** that marks each of your moves as the Objective best move, the Practical move, a Blunder or neither. It listens on your computer only, sends nothing anywhere, and stores nothing.

## Try it

You need the stable Rust toolchain (`rustup`; on Windows also the Visual Studio Build Tools) and, for Human Mode and the board, Python 3.12 with `torch` and `numpy`. Keep build output out of OneDrive (ADR 0005):

```
setx CARGO_TARGET_DIR C:\data\tacktixs\target        # once; then open a new terminal
cargo build --release
cargo test
```

**Engine Mode** is a UCI program: point any chess GUI or `fastchess` at `tacktixs.exe`.

```
position startpos moves e2e4
go perft 3
```

**Human Mode** from the command line:

```
python tools/humanmode/recommend.py --fen "<FEN>" --my-rating 1500 --opponent-rating 1700 \
    --engine <tacktixs.exe> --net <net1.nnue> --model <opponent model.pt>
```

It also speaks UCI (`tools/humanmode/uci_front.py`) with `PlayerRating`, `OpponentRating`, `RatingScale` and `TimeControl` options. Ratings are **Lichess** ratings; a Chess.com switch adds a community rule of thumb of 200 points and says it is not an official conversion.

**Analysis board:**

```
pip install -r tools/frontend/requirements.txt
python -m streamlit run tools/frontend/app.py --server.address localhost --browser.gatherUsageStats false
```

Settings and limits: `tools/frontend/README.md`. The release package starts the board with `analysis-board.cmd`. Everything the release contains, how to set it up in a GUI, and what was and was not measured: `RELEASE-NOTES.md`.

## How it is built

- **Decisions are written down.** Six ADRs in `docs/adr/` (why Rust, why `bullet`, why clean-room, where data lives, why a Streamlit board, why ratings must name their scale). Vocabulary is fixed in `GLOSSARY.md`.
- **Clean-room.** No code, tuned constants or network files from Stockfish or Lc0 (ADR 0004). GPL libraries such as `python-chess` appear only in tests and data tooling, never in what ships; the release script refuses to package a file that imports one.
- **Test-first, at two seams:** the UCI process boundary for the engine and `recommend()` for Human Mode.
- **One ticket, one branch, one pull request**, with CI (fmt, clippy, tests on Linux and Windows) and a protected `main`.
- **Pre-registered evaluation.** The Human Mode acceptance test, its sample size and its success rule were fixed before any result existed.
- **Reproducible.** `scripts/release.ps1 -Verify` builds twice and compares the binaries.

## Where things are

| | |
|---|---|
| `crates/engine` | the Rust engine |
| `tools/humanmode`, `tools/opponent` | Human Mode and the rating-conditioned Opponent model |
| `tools/board` | the clean-room Python board (legal moves, SAN, FEN, game end) |
| `tools/frontend` | the Analysis board |
| `tools/trainer`, `tools/data-pipeline` | NNUE training and data preparation |
| `docs/` | ADRs, strength and memory measurements, data licences, pre-registration, research |
| `GLOSSARY.md` | Engine Mode, Human Mode, Practical move, Blunder, Opponent model, ... |

## Honest status

Tacktixs is a working engine and a working analysis tool, and it is **not finished**:

- Human Mode's pre-registered acceptance test is **still running**; until it finishes, whether Human Mode beats the follow-the-engine baseline is unknown (issue #24).
- The Opponent model is about half a point short of its accuracy target (issue #20).
- Engine Mode is far from the top of the rating lists (see the table above). The first network is a baseline, not a ceiling; self-play data and a faster inference path are the next levers.
- A public hosted version is undecided: the measured memory fits under Streamlit Community Cloud's published maximum but not with margin against its minimum, and it would need a Linux engine build and a place to host the model (issue #64).
- Nothing has been published as a release yet.

## Licence and data

MIT, see `LICENSE`. Games and position evaluations come from the Lichess open database, which the dataset cards declare CC0 (the official Lichess page could not be reached to confirm it). The network's evaluation labels were produced by Stockfish's analysis and published as CC0 data; whether using them as training targets is fine for this project is an open question recorded in `docs/data-licences.md`. The package contains no GPL code.
