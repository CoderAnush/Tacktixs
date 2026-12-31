"""The draggable board as a Streamlit component (plain HTML and JavaScript in board_frontend/, no build step).

    board(fen=..., legal=[...uci...], last_move="e2e4", key="board") -> {"move": "e2e4", "id": "..."} or None

The component returns the last move the user dropped. Its value stays the same on later runs until another move is made,
so the page remembers the `id` it has already applied.
"""
from __future__ import annotations

from pathlib import Path

import streamlit.components.v1 as components

_component = components.declare_component("tacktixs_board", path=str(Path(__file__).resolve().parent / "board_frontend"))


def board(fen: str, legal: list[str], last_move: str | None = None, key: str = "board"):
    return _component(fen=fen, legal=legal, last_move=last_move, key=key, default=None)
