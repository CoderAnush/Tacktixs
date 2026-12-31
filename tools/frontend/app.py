"""The Tacktixs analysis board: a position and Engine Mode's best lines for it.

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

import config  # noqa: E402
import engine_lines  # noqa: E402
import tboard as tb  # noqa: E402
import view  # noqa: E402

STUDY_NOTE = ("For study and analysis only. Tacktixs must not be used for help during a live rated game, "
              "on any site, by anyone.")


def main() -> None:
    st.set_page_config(page_title="Tacktixs analysis board", layout="wide")
    st.title("Tacktixs analysis board")
    st.info(STUDY_NOTE, icon="📚")  # first on the page, outside every branch below: it is there in every state

    depth = st.sidebar.slider("Engine depth", 1, 24, 12, help="Deeper is slower and stronger.")
    count = st.sidebar.slider("Lines to show", 1, 5, 3)
    text = st.text_input("Position (FEN)", value=tb.STARTING_FEN, key="fen")

    if not text.strip():
        st.info("Enter a position as a FEN to see it and the engine's lines.")
        return
    problems = tb.fen_problems(text.strip())
    if problems:
        st.error("This is not a position that can be analysed:\n\n" + "\n".join(f"- {p}" for p in problems))
        return

    board = tb.Board(text.strip())
    st.image(view.board_svg(board), caption=("White" if board.turn else "Black") + " to move")
    outcome = board.outcome()
    if outcome is not None:
        st.success(f"The game is over: {outcome.termination.replace('_', ' ')} ({outcome.result()}). "
                   "There are no lines to show.")
        return

    provider = st.session_state.get("analysis_provider")  # the page's one seam: tests give it a stand-in answer
    kwargs = {"depth": depth, "count": count}
    if provider is None:
        settings = config.load_config()
        if settings.problems:
            st.error("Engine Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in settings.problems))
            return
        provider = engine_lines.analyse
        kwargs.update(engine=settings.engine, net=settings.net)
    try:
        with st.spinner("Analysing…"):
            lines = provider(board.fen(), **kwargs)
    except engine_lines.EngineError as error:
        st.error(str(error))
        return

    white = board.turn
    st.subheader("Engine Mode")
    st.table([{"#": line.rank, "Score": view.score_text(line.cp, line.mate, white),
               "Depth": line.depth, "Line": view.san_line(board, line.pv)} for line in lines])
    st.caption("Scores are from White's point of view: positive is better for White, #3 means White mates in 3.")


main()
