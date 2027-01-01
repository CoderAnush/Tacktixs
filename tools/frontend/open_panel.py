"""Open a pasted or uploaded FEN or PGN, and copy the position or the game out."""
from __future__ import annotations

import streamlit as st

import game_state as gs
import loader


def open_text(text: str) -> None:
    """Open a pasted or uploaded FEN or PGN as the position, with its moves, and say what happened."""
    try:
        loaded = loader.read_text(text)
    except loader.LoadError as error:
        st.session_state["open_message"] = ("error", str(error))
        return
    st.session_state["editing"] = False
    gs.start_game(loaded.root, list(loaded.moves), list(loaded.moves) or None)
    board, _ = gs.position()
    gs.show_in_box(board)
    what = f"Opened a game of {len(loaded.moves)} moves." if loaded.moves else "Opened the position."
    st.session_state["open_message"] = ("success", " ".join((what,) + loaded.notes))


def open_pasted() -> None:
    open_text(st.session_state["paste_text"])


def open_file() -> None:
    open_upload(st.session_state.get("open_file"))


def open_upload(uploaded) -> None:
    """Open an uploaded .pgn, .fen or .txt file; a file that is too large or is not text is refused with a reason."""
    if uploaded is None:
        return
    raw = uploaded.getvalue()
    if len(raw) > loader.MAX_CHARS:
        st.session_state["open_message"] = ("error", "That file is too large to open here.")
        return
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        st.session_state["open_message"] = ("error", "That file is not text. Open a .pgn, .fen or .txt file.")
        return
    open_text(text)


def show() -> None:
    with st.expander("Open a position or a game"):
        st.caption("Paste a FEN, or a PGN (the main line is opened), or open a file. "
                   "Links to game sites are not opened; paste the text itself.")
        st.text_area("FEN or PGN text", key="paste_text", height=120)
        st.button("Open", on_click=open_pasted)
        st.file_uploader("…or open a .pgn, .fen or .txt file", type=["pgn", "fen", "txt"], key="open_file",
                         on_change=open_file)
        message = st.session_state.get("open_message")
        if message:
            (st.error if message[0] == "error" else st.success)(message[1])


def copy_panel(board) -> None:
    with st.expander("Copy the position or the game"):
        st.caption("FEN (use the copy icon in the corner of the box)")
        st.code(board.fen(), language=None)
        st.caption("PGN")
        st.code(loader.to_pgn(st.session_state["root"].strip(), st.session_state["played"]), language=None)
