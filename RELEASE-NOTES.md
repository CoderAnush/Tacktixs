# Tacktixs 0.1.0: release notes (draft)

**Status of this draft:** one statement below is not final. The Human Mode acceptance outcome
waits for the pre-registered run (ticket #24, running when this was written). Nothing here should be
published until it is filled in. (The earlier `python-chess` licence question is closed: Human Mode
no longer imports it, ticket #56.)

## What it is

- **Engine Mode** (`tacktixs.exe`): a from-scratch Rust chess engine speaking UCI, with an NNUE
  evaluation trained on this machine. Clean-room, MIT (ADR 0004).
- **Human Mode** (`humanmode.cmd`, Python): recommends the Practical move for a player of a given
  rating against an opponent of a given rating, ranked by expected score against a rating-conditioned
  Opponent model, with blunder risk and Move difficulty for each candidate. For analysis and study;
  not for assistance in live rated games.
- **Analysis board** (`analysis-board.cmd`, Python and a web browser): a local page to study positions.
  Drag pieces to play moves, set up any position, open or paste a FEN or PGN, copy the FEN and PGN,
  see Engine Mode's lines after every move, and press Analyse for Human Mode's ranked candidates
  beside them. See "Using the Analysis board" below.

## Measured Engine Mode strength

Everything names its scale (ADR 0001); details and limits in `docs/strength.md`.

- **About 930 Elo below akimbo 0.8.0** (−927, ±88 from match statistics alone) at 10+0.1, one
  thread, on the author's laptop, measured through a ladder of matches against the anchor at
  different time odds. This is a rating **difference to one named engine**, not a rating.
- There is **no CCRL, `UCI_Elo` or Lichess rating** for Tacktixs, and the release does not claim
  "Stockfish level" or any similar phrase. The anchor's own CCRL figure (from its README, not checked
  against CCRL) is not a rating for Tacktixs.
- The network adds +161 Elo over the handcrafted evaluation it replaced (self-play, one engine).

## Human Mode: what was measured

| Part | Result | Where |
|---|---|---|
| Opponent model, top-1 move accuracy, held-out games | 50.41% overall, 50.55% averaged over the 1100–1900 rating bands (target was about 51%: **missed by about half a point**, issue #20 stays open) | `tools/opponent/README.md` |
| Move probabilities, calibration | top-1 expected calibration error 1.49% → 0.90% on 2.1 M held-out positions | `tools/humanmode/README.md` |
| Blunder probability, observed against predicted | 5.86% predicted against 5.87% observed on 19,810 held-out positions (raw estimate: 9.29%, recalibrated by rating) | same |
| **Acceptance test (pre-registered)** | **PENDING**: 24,000 paired games per arm against an independent referee; Human Mode counts as a success only if the 95% interval of its score difference over the follow-the-engine baseline is above zero. A null or negative result will be reported here as such. | `docs/preregistration-human-mode.md` |

Not validated directly: the blunder risk and Move difficulty of a *candidate* (they are built from
validated parts but not checked against outcomes), anything before move 5, and any benefit to real
players. The simulated user, the referee (47.4% top-1) and the adjudication are described, with
their limits, in the pre-registration.

## Setting up Human Mode in a chess GUI

Human Mode is a UCI program. Requirements: Python 3.12 with `torch` and `numpy` installed (`pip install torch numpy`). Human Mode
needs no chess library: it ships its own small MIT-licensed board.

1. In your GUI (Arena, Cute Chess, En Croissant, Lucas Chess, ...) add a new UCI engine and point it
   at `humanmode.cmd` from the package.
2. Set the engine's options (the GUI shows them after it loads the engine):
   - `EnginePath`: full path of `tacktixs.exe`
   - `EvalFile`: full path of `net1.nnue`
   - `OpponentModel`: full path of `opponent-model.pt`
   - `PlayerRating` and `OpponentRating`: **Lichess** ratings, 100 to 4000 (the models were fitted on
     800 to 2600)
   - `RatingScale`: `lichess`, or `chesscom` to add the community rule of thumb of 200 points (an
     approximation; there is no official conversion)
   - `TimeControl`: optional, such as `300+3`; accepted and shown but **not used** by the models
   - `MultiPV`: how many candidates to show (1 to 8, default 3); `Depth`: engine depth (default 6)
3. Ask for analysis (`go`) on any position. Each candidate appears as a line with the engine's
   score; the `info string` lines give the practical score, blunder risk, Move difficulty and how
   likely a player of that rating is to find the move; the best move is the Practical move. An
   answer takes about 5 to 15 seconds.

Limits: the engine does not obey the GUI's clock or search limits, `stop` cannot interrupt an answer
in progress, and there is no pondering. **Tested over a pipe by the test suite, and by a six-move game
in the `fastchess` UCI runner against the engine (legal moves, `info score` lines read correctly);
not yet in a graphical GUI.**

## Using the Analysis board

Requirements: Python 3.12 with `torch`, `numpy` and `streamlit` (`pip install -r frontend\requirements.txt`, plus
`torch` and `numpy` as for Human Mode) and a web browser. Run `analysis-board.cmd` from the package: it opens the page
at `http://localhost:8501` and listens on this computer only. It finds `tacktixs.exe`, `net1.nnue` and
`opponent-model.pt` in the package folder, or from the `TACKTIXS_ENGINE`, `TACKTIXS_NET` and `TACKTIXS_MODEL`
settings. Without the model, Engine Mode still works and Human Mode says what to set.

What it does:

- Play moves by dragging (or click, click); illegal moves snap back; take back one move or reset.
- **Set up position**: place and remove pieces freely, choose the side to move, castling and an en-passant
  square. A position that cannot exist is refused with the reason and the engine is not asked.
- **Open**: paste or open a FEN or a PGN (`.pgn`, `.fen`, `.txt`). The main line is opened; comments,
  variations and marks are skipped, and the page says so.
- **Copy**: a FEN and a PGN that load back to the same position.
- **Review game**: marks each move of one side at your rating as Objective best, Practical move, Blunder or Other,
  with a summary that says these are estimates. It takes about one Analyse per move, runs in the background with a
  progress bar and a Cancel button, and keeps its result for the browser session only.
- **Engine Mode** lines (score from White's side) update after each move. **Human Mode** runs when you press
  Analyse (about 20 seconds the first time, which loads the model) and is kept per position, ratings and settings.
- Ratings default to 1500 on the **Lichess** scale; a switch treats them as Chess.com ratings and adds the community
  rule of thumb of 200 points, which the page states is not an official conversion.

What it does not do, on purpose:

- **No live-game use.** It is for study and analysis only, and says so on every screen. It does not read Lichess or
  Chess.com links, other windows or the screen, and there is no browser extension.
- **No time control.** Neither the engine search nor the Opponent model uses a clock.
- **No stored games.** Nothing is saved or uploaded; the copy boxes are the only way out.
- It is not hosted: the public deployment is a later, separate decision.

Tested by the test suite at the page level with stand-ins for the engine and models, by a run of the packaged page
with the real engine, network and model and `python-chess` made unimportable, and by hand in Chrome. Not tested in
other browsers.

## Reproducing the build

`rust-toolchain.toml` pins Rust 1.101.0 and `Cargo.lock` the dependencies. `scripts\release.ps1`
builds with `--locked` (checkout path remapped, linker timestamp and PDB path removed) and assembles
the package with `SHA256SUMS.txt`. `scripts\release.ps1 -Verify` builds twice into fresh directories and
compares `tacktixs.exe`: on the author's machine the two builds were **byte-identical** (SHA-256
`9f255a959ecc6f41fde2faca1364afd5795d3675b8d763d970f2d189490724a8`). Reproducing that hash on a
different machine has not been tried.

## Licence and data

MIT (`LICENSE`). The data, credits and open questions are in `docs/data-licences.md`: Lichess open
data (CC0, verified from the dataset cards only) and evaluation labels that were produced by Stockfish.
The package contains no GPL code: Human Mode's run-time files import no chess library.
