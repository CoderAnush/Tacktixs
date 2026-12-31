# Analysis board (frontend)

A Streamlit page that shows a position and **Engine Mode**'s best lines for it. Decisions: ADR 0006
(`docs/adr/0006-frontend-is-a-streamlit-analysis-board.md`); words: **Analysis board**, **Set up position**,
**Play moves** in `GLOSSARY.md`. For study and analysis only: the page says so in every state, and nothing in it
takes a position from a live game site, a browser extension or the screen.

## Run it

```
pip install -r tools/frontend/requirements.txt          # into the project's Python environment
set TACKTIXS_ENGINE=C:\path\to\tacktixs.exe
set TACKTIXS_NET=C:\path\to\net1.nnue
python -m streamlit run tools/frontend/app.py
```

The engine and the network are found, in this order, from: the environment variables above; next to the package
(`tacktixs.exe`, `net1.nnue`); and, for the engine, the `PATH`. If either is missing the page says which setting
fixes it and shows no lines. Nothing is stored: the page keeps no files and has no account.

## What is in this version

- **Play moves:** drag a piece to make a move (or click the piece, then the square). Only legal moves are made, an
  illegal drop snaps back, castling is made by dragging the king, en passant by dragging the pawn, and a promotion
  asks which piece. **Take back** undoes one move; **Reset to start position** starts again. The FEN box always shows
  the position on the board, and the engine's lines update after every move.
- Type or paste a FEN: the position is drawn and the engine's lines are shown with a score (from White's side:
  `+0.31`, `-1.20`, `#3` for a mate in 3 for White) and the line in standard notation.
- A position that cannot exist (no king, a pawn on the first rank, the side not to move in check, ...) is refused
  with the reasons, and the engine is not asked.
- Sidebar: engine depth and number of lines.

Placing pieces, PGN input and Human Mode are the next tickets (#59 and #60).

## Modules and tests

| File | Job |
|---|---|
| `app.py` | the page and its state (where the position started and the moves played since); imports Streamlit |
| `board_component.py`, `board_frontend/index.html` | the draggable board: a Streamlit component in plain JavaScript, no build step |
| `engine_lines.py` | starts the engine, asks for N lines at a depth over UCI, returns them; stops the engine afterwards |
| `config.py` | finds the engine and network |
| `view.py` | score and line text (no Streamlit) |

```
python tools/frontend/test_app.py            # the page, driven by Streamlit's app tester with a stand-in engine answer
python tools/frontend/test_play.py           # Play moves: drops, take-back, reset, with a stand-in for the board component
python tools/frontend/test_engine_lines.py   # the UCI boundary: a scripted engine, and the real engine when present
python tools/frontend/test_config.py && python tools/frontend/test_view.py   # small pure pieces
```

The page's one test seam is Streamlit's app tester: the test gives the page a stand-in for the engine call
(`st.session_state["analysis_provider"]`), so no engine runs; a second stand-in
(`st.session_state["board_component"]`) reports the drops the browser would. The JavaScript itself (drag, snap-back,
the promotion chooser) is checked by hand in a real browser and recorded in the pull request.

The board component is loaded from `board_frontend/` as it is: there is nothing to build. Edit `index.html`, reload the
page.
