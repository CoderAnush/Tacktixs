"""Set up position: the controls that place pieces, choose whose move it is and who may castle."""
from __future__ import annotations

import re

import streamlit as st

import game_state as gs
import paths

paths.use("board")
import tboard as tb  # noqa: E402

PLACEMENT = re.compile(r"^([pnbrqkPNBRQK1-8]+/){7}[pnbrqkPNBRQK1-8]+$")


def valid_placement(text) -> bool:
    if not isinstance(text, str) or not PLACEMENT.match(text):
        return False
    return all(sum(int(c) if c.isdigit() else 1 for c in rank) == 8 for rank in text.split("/"))


def load_into_setup(fen_text: str) -> None:
    """Put a position's pieces, side to move, castling and en passant into the Set up position controls."""
    parts = fen_text.split()
    if len(parts) < 2 or not valid_placement(parts[0]):
        parts = tb.STARTING_FEN.split()
    st.session_state["setup_placement"] = parts[0]
    st.session_state["setup_turn"] = "Black" if parts[1] == "b" else "White"
    rights = parts[2] if len(parts) > 2 else "-"
    for letter in "KQkq":
        st.session_state[f"setup_{letter}"] = letter in rights
    st.session_state["setup_ep"] = parts[3] if len(parts) > 3 else "-"


def setup_fen() -> str:
    state = st.session_state
    rights = "".join(letter for letter in "KQkq" if state[f"setup_{letter}"]) or "-"
    ep = state["setup_ep"].strip() or "-"
    return f"{state['setup_placement']} {'b' if state['setup_turn'] == 'Black' else 'w'} {rights} {ep} 0 1"


def toggle_editing() -> None:
    if st.session_state["editing"]:
        board, _ = gs.position()
        load_into_setup(board.fen() if board is not None else st.session_state["root"])
    else:  # leaving: the position set up becomes the position being analysed
        gs.start_game(setup_fen(), [])
        gs.write_fen(st.session_state["root"])


def clear_board() -> None:
    st.session_state["setup_placement"] = "8/8/8/8/8/8/8/8"
    st.session_state["setup_K"] = st.session_state["setup_Q"] = st.session_state["setup_k"] = st.session_state["setup_q"] = False
    st.session_state["setup_ep"] = "-"


def start_board() -> None:
    load_into_setup(tb.STARTING_FEN)


def apply_edit(event) -> bool:
    """Take the piece placement the board reports in Set up position mode, once. True if it changed."""
    if not isinstance(event, dict) or event.get("id") == st.session_state.get("last_edit"):
        return False
    st.session_state["last_edit"] = event.get("id")
    placement = event.get("placement")
    if not valid_placement(placement) or placement == st.session_state["setup_placement"]:
        return False
    st.session_state["setup_placement"] = placement
    return True


def controls() -> None:
    st.radio("Side to move", ["White", "Black"], key="setup_turn", horizontal=True)
    st.caption("Castling still allowed")
    a, b, c, d = st.columns(4)
    a.checkbox("White O-O", key="setup_K")
    b.checkbox("White O-O-O", key="setup_Q")
    c.checkbox("Black O-O", key="setup_k")
    d.checkbox("Black O-O-O", key="setup_q")
    st.text_input("En passant square (or -)", key="setup_ep", max_chars=2)
    clear, start = st.columns(2)
    clear.button("Clear board", on_click=clear_board, use_container_width=True)
    start.button("Start position", on_click=start_board, use_container_width=True)
