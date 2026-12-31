"""What the analysis board shows: a board picture, scores and lines written for people. No Streamlit in here."""
from __future__ import annotations

from tboard import Board, Move

PIECE_GLYPHS = {"P": "♙", "N": "♘", "B": "♗", "R": "♖", "Q": "♕", "K": "♔",
                "p": "♟", "n": "♞", "b": "♝", "r": "♜", "q": "♛", "k": "♚"}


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


def board_svg(board: Board, size: int = 400) -> str:
    """A static picture of the position, White at the bottom."""
    cell = size // 8
    light, dark = "#f0d9b5", "#b58863"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{cell * 8 + 20}" height="{cell * 8 + 20}" '
           f'viewBox="-10 -10 {cell * 8 + 20} {cell * 8 + 20}" role="img" aria-label="chess position">']
    for square in range(64):
        file, rank = square & 7, square >> 3
        x, y = file * cell, (7 - rank) * cell
        out.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="{light if (file + rank) % 2 else dark}"/>')
        piece = board.piece_at(square)
        if piece:
            out.append(f'<text x="{x + cell / 2}" y="{y + cell * 0.78}" font-size="{cell * 0.8:.0f}" text-anchor="middle" '
                       f'font-family="Segoe UI Symbol, DejaVu Sans, Noto Sans Symbols2, sans-serif" fill="#111" '
                       f'stroke="#fff" stroke-width="{cell * 0.02:.1f}">{PIECE_GLYPHS[piece.symbol()]}</text>')
    for i in range(8):
        out.append(f'<text x="{i * cell + cell / 2}" y="{cell * 8 + 9}" font-size="9" text-anchor="middle" fill="#555">'
                   f'{"abcdefgh"[i]}</text>')
        out.append(f'<text x="-5" y="{(7 - i) * cell + cell / 2 + 3}" font-size="9" text-anchor="middle" fill="#555">'
                   f'{i + 1}</text>')
    out.append("</svg>")
    return "".join(out)
