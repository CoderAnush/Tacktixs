"""The Tacktixs analysis board: a position you can play moves on, and Engine Mode's best lines for it.

    python -m streamlit run tools/frontend/app.py

For study and analysis only; not for assistance in live rated games.

This file is the page's layout. Each reason to change has its own module: `game_state` (the position), `setup_panel`,
`open_panel`, `engine_panel`, `human_panel` and `review_panel`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import board_component  # noqa: E402
import engine_panel  # noqa: E402
import game_state as gs  # noqa: E402
import human_panel  # noqa: E402
import open_panel  # noqa: E402
import paths  # noqa: E402
import review_panel  # noqa: E402
import setup_panel  # noqa: E402
import view  # noqa: E402

paths.use("board")
import tboard as tb  # noqa: E402

STUDY_NOTE = ("For study and analysis only. Tacktixs must not be used for help during a live rated game, "
              "on any site, by anyone.")


def _apply_drop(board, event) -> bool:
    """Play the move the board component reports, once, if it is legal here. True if the position changed."""
    if not isinstance(event, dict) or event.get("id") == st.session_state["last_event"]:
        return False
    st.session_state["last_event"] = event.get("id")
    try:
        move = tb.Move.from_uci(str(event.get("move", "")))
    except ValueError:
        return False
    if not board.is_legal(move):
        return False
    st.session_state["played"].append(move.uci())
    gs.leave_line_if_departed()
    board.push(move)
    gs.show_in_box(board)
    return True


def _board_controls(board) -> None:
    """Under the board: whose move, Take back, Reset, the moves so far, and the slider over an opened game."""
    state = st.session_state
    played = state["played"]
    st.caption(("White" if board.turn else "Black") + " to move")
    back, reset = st.columns(2)
    back.button("Take back", on_click=gs.take_back, disabled=not played, use_container_width=True)
    reset.button("Reset to start position", on_click=gs.reset, use_container_width=True)
    if played:
        root = tb.Board(state["root"].strip())
        st.caption("Moves: " + view.san_line(root, tuple(played), limit=len(played)))
    line = state["line"]
    if line:
        state["step_ply"] = len(played)   # before the slider exists, so a move or a take-back moves it
        st.slider("Step through the game: half-moves shown", 0, len(line), key="step_ply", on_change=gs.step)
    if state["line_note"]:
        st.caption(state["line_note"])


def main() -> None:
    st.set_page_config(page_title="Tacktixs analysis board", layout="wide")
    st.title("Tacktixs analysis board")
    st.info(STUDY_NOTE, icon="📚")  # first on the page, outside every branch below: it is there in every state

    gs.init_state()
    depth = st.sidebar.slider("Engine depth", 1, 24, 12, help="Deeper is slower and stronger.")
    count = st.sidebar.slider("Lines to show", 1, 5, 3, key="count", help="Lines for Engine Mode, candidates for Human Mode.")
    settings = human_panel.sidebar(count)

    box = st.container()
    left, right, human = st.columns([5, 4, 5])
    with box:
        editing = st.toggle("Set up position", key="editing", on_change=setup_panel.toggle_editing,
                            help="Place, move and remove pieces freely, then choose whose move it is and who may castle.")

    if editing:
        with left:
            if setup_panel.apply_edit((st.session_state.get("editor_component") or board_component.editor)(
                    placement=st.session_state["setup_placement"], key="editor")):
                st.rerun()
            setup_panel.controls()
        gs.start_game(setup_panel.setup_fen(), [])
        gs.write_fen(st.session_state["root"])
    board, problems = gs.position()

    outcome = None
    if board is not None and not editing:
        with left:
            component = st.session_state.get("board_component") or board_component.board  # tests give a stand-in
            played = st.session_state["played"]
            event = component(fen=board.fen(), legal=[m.uci() for m in board.legal_moves()],
                              last_move=played[-1] if played else None, key="board")
            if _apply_drop(board, event):
                st.rerun()
            _board_controls(board)
    if board is not None:
        outcome = board.outcome()

    with box:  # drawn above the board, created after the board component so a move can update it
        st.text_input("Position (FEN)", key="fen", on_change=gs.on_fen_typed, disabled=editing)
        open_panel.show()

    with left:
        if board is not None:
            open_panel.copy_panel(board)

    with right:
        if board is None:
            if problems:
                st.error("This is not a position that can be analysed:\n\n" + "\n".join(f"- {p}" for p in problems))
            else:
                st.info("Enter a position as a FEN to see it and the engine's lines.")
            return
        if outcome is not None:   # no lines to show, but a finished game is the one most worth reviewing
            st.success(f"The game is over: {outcome.termination.replace('_', ' ')} ({outcome.result()}). "
                       "There are no lines to show.")
        else:
            engine_panel.show_lines(board, depth, count)
    if outcome is None:
        with human:
            human_panel.show_human(board, settings)
    review_panel.show(settings)


main()
