# Analysis board (frontend)

A Streamlit page that shows a position with **Engine Mode**'s best lines and, on request, **Human Mode**'s ranked candidates. Decisions: ADR 0006
(`docs/adr/0006-frontend-is-a-streamlit-analysis-board.md`); words: **Analysis board**, **Set up position**,
**Play moves** in `GLOSSARY.md`. For study and analysis only: the page says so in every state, and nothing in it
takes a position from a live game site, a browser extension or the screen.

## Run it

```
pip install -r tools/frontend/requirements.txt          # into the project's Python environment
set TACKTIXS_ENGINE=C:\path\to\tacktixs.exe
set TACKTIXS_NET=C:\path\to\net1.nnue
set TACKTIXS_MODEL=C:\path\to\model.pt            # the Opponent model, for Human Mode only
python -m streamlit run tools/frontend/app.py --server.address localhost --browser.gatherUsageStats false
```

By default Streamlit listens on every network interface; the page has no login and runs your engine, so keep
`--server.address localhost` (the release launcher `analysis-board.cmd` does) unless you mean to share it.
`--browser.gatherUsageStats false` switches off Streamlit's own anonymous usage statistics, which are on by default; the
launcher passes it too, so "nothing is sent anywhere" holds for the page and the framework.

The engine and the network are found, in this order, from: the environment variables above; next to the package
(`tacktixs.exe`, `net1.nnue`, `opponent-model.pt`); and, for the engine, the `PATH`. If the engine or network is
missing the page says which setting fixes it and shows no lines; if only the model is missing, Engine Mode works and
Human Mode says what to set. Nothing is stored: the page keeps no files and has no account.

## What is in this version

- **Play moves:** drag a piece to make a move (or click the piece, then the square). Only legal moves are made, an
  illegal drop snaps back, castling is made by dragging the king, en passant by dragging the pawn, and a promotion
  asks which piece. **Take back** undoes one move; **Reset to start position** starts again. The FEN box always shows
  the position on the board, and the engine's lines update after every move.
- **Set up position:** switch it on to place pieces from a palette (click a piece, then squares; the cross removes),
  drag pieces about, drop one off the board or right-click it to remove it, then choose the side to move, who may
  still castle and an en-passant square. A position that cannot exist is refused with the reasons from the board
  module (`tboard`), the editor stays so it can be fixed, and the engine is not asked. Switching off keeps the
  position and plays on from it.
- **Open a position or a game:** paste a FEN or a PGN, or open a `.pgn`, `.fen` or `.txt` file. The main line is
  opened; comments, variations, `$` marks and `!?` marks are skipped (the page says when variations were skipped), a
  `[FEN]` tag starts the game from that position, and only the first game of a file is opened. An illegal move is
  named by its number. **Links to Lichess, Chess.com or any other site are refused, not fetched.**
- **Step through a game:** an opened game (or one you have reviewed) has a slider, "Step through the game", from the
  start to its last move. Moving it shows the position after that half-move and keeps the rest of the game, so you can
  go forward again. Playing the game's own next move keeps the game; playing a different move, Reset or opening
  another position ends it (the page says so). The review always covers the whole game, wherever the slider is.
- **Copy:** a FEN box and a PGN box (each has a copy icon); the PGN loads back to the same position and moves.
- Type or paste a FEN: the position is drawn and the engine's lines are shown with a score (from White's side:
  `+0.31`, `-1.20`, `#3` for a mate in 3 for White) and the line in standard notation.
- A position that cannot exist (no king, a pawn on the first rank, the side not to move in check, ...) is refused
  with the reasons, and the engine is not asked.
- **Human Mode:** press **Analyse** to rank the engine's best moves by *practical score* (the expected score against
  the Opponent model, your own next move included), with *blunder risk*, *Move difficulty* and the chance a player of
  your rating plays the move, beside Engine Mode's lines. Engine Mode updates after every move; Human Mode runs only
  when you press Analyse. An answer is kept per position, ratings and settings, so stepping back to a position shows
  it again at once. The first Analyse loads the model (about 20 s on this laptop's CPU); later ones are faster.
- **Review game:** for the game on the board, pick White or Black and press **Review game**. Each of that side's moves
  is marked at your rating as *Objective best*, *Practical move* (Human Mode's top candidate), both, a *Blunder* (gives
  up at least 0.20 of expected score against the best move) or *Other*, with the expected score given up and the
  engine's and Human Mode's choices, plus a short summary that says these are estimates. It takes about one Analyse
  per move, so it runs in the background with a progress bar and a **Cancel review** button, and the rest of the page
  stays usable. The result is kept per
  game, ratings and settings for this browser session only; nothing is stored or sent anywhere. Things to know: the
  rating decides which move is the *Practical move*, but the Blunder line (0.20) is the same at every rating, as in the
  glossary; "Objective best" is judged at the *Human Mode search depth* slider, not the Engine Mode depth; and at least
  3 candidate moves are compared however few lines the slider shows.
- Sidebar: engine depth, number of lines (also the number of Human Mode candidates), your rating and the opponent's
  (default 1500, **Lichess scale**), a switch for Chess.com ratings (a community rule of thumb of +200, said on the
  page as not an official conversion) and Human Mode's search depth (default 6). There is no time-control box:
  neither the search nor the Opponent model uses a clock.


## Modules and tests

| File | Job |
|---|---|
| `app.py` | the page's layout and the drop handler; each panel below is one module |
| `game_state.py` | the position: where it started, the moves played since, the opened game to step through, the FEN box |
| `setup_panel.py` | Set up position: placing pieces, whose move, castling, en passant |
| `open_panel.py` | open a pasted or uploaded FEN or PGN; copy the position or the game out |
| `engine_panel.py` | Engine Mode's lines for the position |
| `human_panel.py` | the sidebar's ratings and Human Mode's ranked candidates |
| `review_panel.py` | Game review on the page: the button, progress, cancel, the result table |
| `paths.py` | makes the sibling tool folders (`board`, `humanmode`) importable, once, for every module |
| `board_component.py`, `board_frontend/index.html` | the draggable board: a Streamlit component in plain JavaScript, no build step |
| `engine_lines.py` | starts the engine, asks for N lines at a depth over UCI, returns them; stops the engine afterwards |
| `config.py` | finds the engine, network and Opponent model, and says in words what is missing |
| `game_review.py` | marks each move of one side of a game; a background job with progress and cancel (no Streamlit) |
| `human_mode.py` | one call to `tools/humanmode`'s ranking with the real engine and model; every failure is one sentence; `HumanSettings` (ratings, scale, candidates, depth) |
| `loader.py` | reads a FEN or the main line of a PGN, and writes a PGN (no Streamlit) |
| `view.py` | score and line text (no Streamlit) |

```
python tools/frontend/test_app.py            # the page, driven by Streamlit's app tester with a stand-in engine answer
python tools/frontend/test_play.py           # Play moves: drops, take-back, reset, with a stand-in for the board component
python tools/frontend/test_review_page.py    # Game review on the page: progress, cancel, results, cache, failures
python tools/frontend/test_step.py           # stepping through an opened game, including dragging the slider fast
python tools/frontend/test_game_review.py    # the marking and the background job, with a stand-in assessor and the real models when present
python tools/frontend/test_human_page.py     # Human Mode on the page: Analyse, cache, ratings, failures, with stand-ins
python tools/frontend/test_human_mode.py     # the runner: a stand-in assessor, and the real models when present
python tools/frontend/test_setup.py          # Set up position, Open, Copy and file upload, with stand-ins for both board modes
python tools/frontend/test_loader.py         # FEN/PGN reading and writing, with python-chess as the oracle (tests only)
python tools/frontend/test_engine_lines.py   # the UCI boundary: a scripted engine, and the real engine when present
python tools/frontend/test_config.py && python tools/frontend/test_view.py   # small pure pieces
```

The page's one test seam is Streamlit's app tester: the test gives the page a stand-in for the engine call
(`st.session_state["analysis_provider"]`), so no engine runs; a second stand-in
(`st.session_state["human_provider"]`) answers Human Mode, and a third (`st.session_state["board_component"]`) reports the drops the browser would. The JavaScript itself (drag, snap-back,
the promotion chooser) is checked by hand in a real browser and recorded in the pull request.

The board component is loaded from `board_frontend/` as it is: there is nothing to build. Edit `index.html`, reload the
page.
