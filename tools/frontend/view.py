"""What the analysis board shows: scores and lines written for people. No Streamlit in here."""
from __future__ import annotations

import paths

paths.use("board")
from tboard import Board, Move  # noqa: E402


def score_text(cp: int | None, mate: int | None, white_to_move: bool) -> str:
    """The score from White's point of view: +0.35, -1.20, #3 (White mates in 3), #-2 (Black mates in 2)."""
    sign = 1 if white_to_move else -1
    if mate is not None:
        return f"#{sign * mate}"
    return f"{sign * (cp or 0) / 100:+.2f}"


def numbered_san(board: Board, moves, stop_at_illegal: bool = True) -> tuple[list[str], Board]:
    """(['3. Nc3', 'Nf6', '4. d4'], the board after them) for the UCI moves played from `board`, which is not changed.

    With `stop_at_illegal` the list ends at the first move that is not legal; without it such a move raises."""
    board = board.copy()
    number = int(board.fen().split()[-1])
    parts: list[str] = []
    for index, text in enumerate(moves):
        try:
            move = Move.from_uci(text)
            if stop_at_illegal and not board.is_legal(move):
                break
            label = board.san(move)
        except ValueError:
            if stop_at_illegal:
                break
            raise
        if board.turn:
            parts.append(f"{number}. {label}")
        elif index == 0:
            parts.append(f"{number}... {label}")
        else:
            parts.append(label)
        board.push(move)
        if board.turn:
            number += 1
    return parts, board


def san_line(board: Board, moves: tuple[str, ...], limit: int = 12) -> str:
    """'3. Nc3 Nf6 4. d4' for the UCI moves played from `board`; stops at the first move that is not legal."""
    parts, _ = numbered_san(board, moves[:limit])
    return " ".join(parts) + (" …" if len(moves) > limit else "")
