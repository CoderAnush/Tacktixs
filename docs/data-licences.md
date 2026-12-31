# Data and licence summary

What went into Tacktixs, under which licence, and how well that is verified. Written for the
release (ticket #25); it records what was checked on this machine and what was not.

## The code

- **Tacktixs engine and Human Mode code:** MIT (`LICENSE`). The engine is clean-room (ADR 0004): no
  code, tuned constants or network files from Stockfish or Lc0.
- **Human Mode's run-time Python code imports no GPL library (ticket #56, ADR 0006).** It used to depend
  on `python-chess` (GPL-3.0), which ADR 0004 forbids in anything shipped. It now uses `tools/board`, a
  clean-room Python board written for this project (legal moves checked against published perft counts, and,
  in tests only, against python-chess and the Rust engine). `scripts/release.ps1` copies only the run-time
  files and stops if any of them imports `chess`; the package was run with `chess` made unimportable and
  answered a real position. `python-chess` remains in the **tests and the training, data and measuring
  tools** (the Opponent model's data preparation, the referee, the simulated user, the blunder validation),
  which are not in the package.
- **The analysis board (`tools/frontend`, tickets #57 and #58):** Streamlit (Apache-2.0) is the one new dependency.
  The draggable board is Tacktixs's own code (`board_frontend/index.html`, plain JavaScript and CSS, MIT): no
  board library, no JavaScript package and no build step. Pieces are Unicode text glyphs, so there are no piece
  image files and no image licence to carry. (ADR 0006 expected a third-party board library and a Node build step;
  writing the board ourselves removed both, and the licence question with them. The chessground library was
  rejected on licence grounds: it is GPL-3.0.)
- **Other libraries, tooling only (not in the engine):** PyTorch (BSD-3-Clause), NumPy (BSD-3-Clause),
  pyarrow (Apache-2.0), matplotlib (matplotlib licence), `bullet` NNUE trainer (MIT, ADR 0003),
  fastchess (test runner) and the akimbo engine (used only as a separate opponent process in rating
  matches, never shipped).

## The data

| Data | Source | Licence | How well verified |
|---|---|---|---|
| Position evaluations (145.5M positions) that trained the network `net1` | Lichess evaluation database, `lichess_db_eval.jsonl.zst`, read through the Hugging Face mirror `Lichess/chess-position-evaluations` | CC0 1.0 (public domain dedication) | **Dataset card only** (`license: cc0-1.0`, read 2026-12-30). The official page, `database.lichess.org`, was unreachable from this machine and was **not** read |
| Rated games, June 2023 (about 5.5 M games; 3.2 M kept) that trained the Opponent model, the referee, the calibration and the blunder map, and gave the acceptance test's start positions | Hugging Face mirror `Lichess/standard-chess-games`, month 2023-06 | CC0 1.0 | **Dataset card only**, same limit as above |

Two things follow from the first row:

- The evaluation **labels were produced by Stockfish** (Lichess runs it for its analysis) and are
  published as CC0 data. Tacktixs used those numbers as training targets. It did not use Stockfish's
  code, its search, or its network files. ADR 0004 calls the status of *network files* unsettled and
  off-limits; using published CC0 evaluations as labels is a separate act that this project has
  judged acceptable, and it is stated here so a reader can disagree.
- Lichess asks for credit as a courtesy. **Credit: Lichess (lichess.org), open database.**

Player names are not stored: the games pipeline keeps the Lichess game id (a salted hash of it picks
the split), both ratings, time control, result, termination, moves and clocks.

## What is in the release package

| File | Derived from | Notes |
|---|---|---|
| `tacktixs.exe` | the Rust sources in this repository | built with a pinned toolchain; hash in `SHA256SUMS.txt` |
| `net1.nnue` | Lichess evaluations (above) | not in git; about the size of the network, hash recorded |
| `opponent-model.pt`, `humanmode/artifacts/*.json` | Lichess games (above) | not in git (the model); the small files are |

There are no personal data and no third-party code or weights in the package.

## Not verified

- The Lichess licence on the official database pages (unreachable from this machine).
- The status of Stockfish evaluations as training labels, beyond the dataset's own CC0 declaration.
