"""Rebuild a python-chess board from an encoding. Training, data and measuring tools only.

This lives apart from `encoding.py` because it needs python-chess (GPL-3.0), which must stay out of the code that
ships (ADR 0004, ADR 0006). `encoding.py` holds everything Human Mode needs at run time.
"""
from __future__ import annotations

import chess


def board_from_encoding(pieces, castle: int, ep: int) -> chess.Board:
    """The position an encoding stands for, with the side to move shown as White.

    Encoding discards which colour was to move, so Black-to-move positions come back mirrored.
    That is the same position for every purpose here (engine score, legal moves, move indices),
    and it is what the engine should be asked about to get scores that line up with the model's
    move indices.
    """
    board = chess.Board.empty()
    for square, code in enumerate(pieces):
        if code:
            colour = chess.WHITE if code <= 6 else chess.BLACK
            board.set_piece_at(square, chess.Piece((code - 1) % 6 + 1, colour))
    rights = 0
    for bit, rook_square in ((1, chess.H1), (2, chess.A1), (4, chess.H8), (8, chess.A8)):
        if castle & bit:
            rights |= chess.BB_SQUARES[rook_square]
    board.castling_rights = rights
    board.turn = chess.WHITE
    board.ep_square = chess.square(int(ep), 5) if ep >= 0 else None
    return board
