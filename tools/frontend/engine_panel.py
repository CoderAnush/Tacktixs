"""Engine Mode's lines for the position on the board."""
from __future__ import annotations

import streamlit as st

import config
import engine_lines
import game_state as gs
import view


def show_lines(board, depth: int, count: int) -> None:
    provider = st.session_state.get("analysis_provider")  # the page's analysis seam: tests give it a stand-in answer
    kwargs = {"depth": depth, "count": count}
    if provider is None:
        files = config.load_config()
        if files.problems:
            st.error("Engine Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in files.problems))
            return
        provider = engine_lines.analyse
        kwargs.update(engine=files.engine, net=files.net)
    # a position is analysed once per setting: reruns (a slider, an illegal drop, a take-back) reuse the answer
    cache = st.session_state.setdefault("analysis_cache", {})
    key = (board.fen(), depth, count, str(kwargs.get("engine")), str(kwargs.get("net")))
    if key not in cache:
        try:
            with st.spinner("Analysing…"):
                answer = provider(board.fen(), **kwargs)
        except engine_lines.EngineError as error:
            st.error(str(error))
            return
        gs.remember(cache, key, answer, limit=64)
    lines = cache[key]
    white = board.turn
    st.subheader("Engine Mode")
    st.table([{"#": line.rank, "Score": view.score_text(line.cp, line.mate, white),
               "Depth": line.depth, "Line": view.san_line(board, line.pv)} for line in lines])
    st.caption("Scores are from White's point of view: positive is better for White, #3 means White mates in 3.")
