"""What the analysis board shows: scores and lines written for people. No Streamlit in here."""
from __future__ import annotations

from tboard import Board, Move


def score_text(cp: int | None, mate: int | None, white_to_move: bool) -> str:
    """The score from White's point of view: +0.35, -1.20, #3 (White mates in 3), #-2 (Black mates in 2)."""
    sign = 1 if white_to_move else -1
    if mate is not None:
        return f"#{sign * mate}"
    return f"{sign * (cp or 0) / 100:+.2f}"


def san_line(board: Board, moves: tuple[str, ...], limit: int = 12) -> str:
    """'3. Nc3 Nf6 4. d4' for the UCI moves played from `board`; stops at the first move that is not legal."""
    board = board.copy()
    number = int(board.fen().split()[-1])
    parts: list[str] = []
    for index, text in enumerate(moves[:limit]):
        try:
            move = Move.from_uci(text)
            if not board.is_legal(move):
                break
            label = board.san(move)
        except ValueError:
            break
        if board.turn:
            parts.append(f"{number}. {label}")
        elif index == 0:
            parts.append(f"{number}... {label}")
        else:
            parts.append(label)
        board.push(move)
        if board.turn:
            number += 1
    return " ".join(parts) + (" …" if len(moves) > limit else "")
