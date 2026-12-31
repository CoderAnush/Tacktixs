"""The Tacktixs analysis board: a position you can play moves on, and Engine Mode's best lines for it.

    python -m streamlit run tools/frontend/app.py

For study and analysis only; not for assistance in live rated games.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "board"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import board_component  # noqa: E402
import config  # noqa: E402
import engine_lines  # noqa: E402
import tboard as tb  # noqa: E402
import view  # noqa: E402

STUDY_NOTE = ("For study and analysis only. Tacktixs must not be used for help during a live rated game, "
              "on any site, by anyone.")


# --- the position: where it started (`root`) and the moves played since (`played`, UCI). The board is derived. ---

def _init_state() -> None:
    st.session_state.setdefault("root", tb.STARTING_FEN)
    st.session_state.setdefault("played", [])
    st.session_state.setdefault("last_event", None)
    st.session_state.setdefault("fen", st.session_state["root"])


def _position():
    """(board, problems): the board after the played moves, or why there is none."""
    text = st.session_state["root"].strip()
    if not text:
        return None, []
    problems = tb.fen_problems(text)
    if problems:
        return None, problems
    board = tb.Board(text)
    for uci in st.session_state["played"]:
        board.push(tb.Move.from_uci(uci))
    return board, []


def _show_in_box(board) -> None:
    st.session_state["fen"] = board.fen()


def _on_fen_typed() -> None:
    st.session_state["root"], st.session_state["played"] = st.session_state["fen"], []


def _take_back() -> None:
    if st.session_state["played"]:
        st.session_state["played"].pop()
        board, _ = _position()
        _show_in_box(board)


def _reset() -> None:
    st.session_state["root"], st.session_state["played"] = tb.STARTING_FEN, []
    st.session_state["fen"] = tb.STARTING_FEN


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
    board.push(move)
    _show_in_box(board)
    return True


def main() -> None:
    st.set_page_config(page_title="Tacktixs analysis board", layout="wide")
    st.title("Tacktixs analysis board")
    st.info(STUDY_NOTE, icon="📚")  # first on the page, outside every branch below: it is there in every state

    _init_state()
    depth = st.sidebar.slider("Engine depth", 1, 24, 12, help="Deeper is slower and stronger.")
    count = st.sidebar.slider("Lines to show", 1, 5, 3)

    box = st.container()
    left, right = st.columns([5, 6])
    board, problems = _position()

    if board is not None:
        with left:
            component = st.session_state.get("board_component") or board_component.board  # tests give a stand-in
            played = st.session_state["played"]
            event = component(fen=board.fen(), legal=[m.uci() for m in board.legal_moves()],
                              last_move=played[-1] if played else None, key="board")
            if _apply_drop(board, event):
                st.rerun()
            outcome = board.outcome()
            st.caption(("White" if board.turn else "Black") + " to move")
            back, reset = st.columns(2)
            back.button("Take back", on_click=_take_back, disabled=not played, use_container_width=True)
            reset.button("Reset to start position", on_click=_reset, use_container_width=True)
            if played:
                root = tb.Board(st.session_state["root"].strip())
                st.caption("Moves: " + view.san_line(root, tuple(played), limit=len(played)))
    else:
        outcome = None

    with box:  # drawn above the board, created after the board component so a move can update it
        st.text_input("Position (FEN)", key="fen", on_change=_on_fen_typed)

    with right:
        if board is None:
            if problems:
                st.error("This is not a position that can be analysed:\n\n" + "\n".join(f"- {p}" for p in problems))
            else:
                st.info("Enter a position as a FEN to see it and the engine's lines.")
            return
        if outcome is not None:
            st.success(f"The game is over: {outcome.termination.replace('_', ' ')} ({outcome.result()}). "
                       "There are no lines to show.")
            return
        _show_lines(board, depth, count)


def _show_lines(board, depth: int, count: int) -> None:
    provider = st.session_state.get("analysis_provider")  # the page's analysis seam: tests give it a stand-in answer
    kwargs = {"depth": depth, "count": count}
    if provider is None:
        settings = config.load_config()
        if settings.problems:
            st.error("Engine Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in settings.problems))
            return
        provider = engine_lines.analyse
        kwargs.update(engine=settings.engine, net=settings.net)
    # a position is analysed once per setting: reruns (a slider, an illegal drop, a take-back) reuse the answer
    cache = st.session_state.setdefault("analysis_cache", {})
    key = (board.fen(), depth, count, str(kwargs.get("engine")), str(kwargs.get("net")))
    if key not in cache:
        try:
            with st.spinner("Analysing…"):
                cache[key] = provider(board.fen(), **kwargs)
        except engine_lines.EngineError as error:
            st.error(str(error))
            return
        while len(cache) > 64:
            cache.pop(next(iter(cache)))
    lines = cache[key]
    white = board.turn
    st.subheader("Engine Mode")
    st.table([{"#": line.rank, "Score": view.score_text(line.cp, line.mate, white),
               "Depth": line.depth, "Line": view.san_line(board, line.pv)} for line in lines])
    st.caption("Scores are from White's point of view: positive is better for White, #3 means White mates in 3.")


main()
