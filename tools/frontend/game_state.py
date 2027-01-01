"""The position being analysed: where it started (`root`), the moves played since (`played`, UCI), and the whole opened
game (`line`) while the board is stepped back in it. The board is always derived from these. No panels in here."""
from __future__ import annotations

import time

import streamlit as st

import paths

paths.use("board")
import tboard as tb  # noqa: E402

ECHO_SECONDS = 2.0          # text the page has just replaced in the FEN box, sent back within this long, is an echo, not typing
START_PLACEMENT = tb.STARTING_FEN.split()[0]


def init_state() -> None:
    for key, value in (("setup_placement", START_PLACEMENT), ("setup_turn", "White"), ("setup_ep", "-"),
                       ("setup_K", True), ("setup_Q", True), ("setup_k", True), ("setup_q", True),
                       ("editing", False), ("open_message", None), ("paste_text", "")):
        st.session_state.setdefault(key, value)
    st.session_state.setdefault("root", tb.STARTING_FEN)
    st.session_state.setdefault("played", [])
    st.session_state.setdefault("line", None)        # the whole opened game (UCI), while the board's moves are part of it
    st.session_state.setdefault("line_note", None)
    st.session_state.setdefault("last_event", None)
    st.session_state.setdefault("fen", st.session_state["root"])


def start_game(root: str, played: list[str], line: list[str] | None = None) -> None:
    """Begin from `root` with `played` on the board. `line` is the whole opened game to step through, if there is one."""
    state = st.session_state
    state["root"], state["played"], state["line"], state["line_note"] = root, played, line, None


def leave_line_if_departed() -> None:
    """Playing a move that is not the game's own move ends the opened game: its remaining moves are no longer kept."""
    state = st.session_state
    line = state["line"]
    if line is not None and line[:len(state["played"])] != state["played"]:
        state["line"] = None
        state["line_note"] = "You played a different move, so the rest of the opened game is no longer kept."


def step() -> None:
    """Show the opened game as it stood after the chosen half-move; the rest of the game stays."""
    state = st.session_state
    if state["line"] is None:
        return
    state["played"] = state["line"][:state["step_ply"]]
    board, _ = position()
    show_in_box(board)


def position():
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


def remember(cache: dict, key, value, limit: int) -> None:
    """Keep `value` under `key`; once there are more than `limit` entries the oldest go."""
    cache[key] = value
    while len(cache) > limit:
        cache.pop(next(iter(cache)))


def current_time() -> float:
    return st.session_state.get("clock", time.monotonic)()   # the page's clock seam: tests give it a stand-in


def write_fen(text: str) -> None:
    """Put a position in the FEN box, remembering what it replaced and when: the page wrote this, not the user."""
    state = st.session_state
    now = current_time()
    replaced = state.setdefault("fen_replaced", {})
    for old in [f for f, t in replaced.items() if now - t > ECHO_SECONDS]:
        del replaced[old]
    if state.get("fen") != text:
        replaced[state.get("fen")] = now
    state["fen"] = text


def show_in_box(board) -> None:
    write_fen(board.fen())


def on_fen_typed() -> None:
    """The user typed a FEN. Not if it is a FEN the page wrote moments ago: dragging the slider fast makes the browser
    send the box's previous text again before it has the new one, and that must not restart the game."""
    state = st.session_state
    replaced_at = state.get("fen_replaced", {}).get(state["fen"])
    if replaced_at is not None and current_time() - replaced_at <= ECHO_SECONDS:
        return
    start_game(state["fen"], [])


def take_back() -> None:
    if st.session_state["played"]:
        st.session_state["played"].pop()
        board, _ = position()
        show_in_box(board)


def reset() -> None:
    start_game(tb.STARTING_FEN, [])
    write_fen(tb.STARTING_FEN)
