"""Positions and moves as the opponent model sees them.

Everything is from the side to move's point of view: when Black is to move the board is mirrored
top to bottom and the colours are swapped, so "own" pieces always start on ranks 1 and 2 and a
move such as e2e4 and its Black counterpart e7e5 share one index.

This module imports no chess library. It works on any board that offers the small interface the clean-room
`tboard.Board` and python-chess's `chess.Board` have in common (`turn`, `piece_map()`, the castling-rights
methods, `ep_square`, `has_legal_en_passant()`, legal moves), so Human Mode ships without python-chess (ADR 0006)
while the training and data tools can keep feeding it python-chess boards.

Move vocabulary, VOCAB = 4168 classes:
  0 .. 4095   from_square * 64 + to_square (queen promotions share the plain from-to index,
              because a pawn reaching the last rank always promotes)
  4096 ..     the 72 underpromotions: (piece in N, B, R) x (from file) x (capture left, straight,
              capture right)
"""
from __future__ import annotations

import numpy as np

# Piece numbering shared by tboard and python-chess: pawn 1, knight 2, bishop 3, rook 4, queen 5, king 6.
KNIGHT, BISHOP, ROOK, QUEEN = 2, 3, 4, 5
UNDERPROMOTIONS = (KNIGHT, BISHOP, ROOK)
VOCAB = 4096 + len(UNDERPROMOTIONS) * 8 * 3
WHITE, BLACK = True, False


def legal_moves(board) -> list:
    """The legal moves of either kind of board (tboard offers a method, python-chess a property)."""
    moves = board.legal_moves
    return list(moves() if callable(moves) else moves)


def move_index(move, black_to_move: bool) -> int:
    start, end = move.from_square, move.to_square
    if black_to_move:
        start, end = start ^ 56, end ^ 56
    if move.promotion and move.promotion != QUEEN:
        piece = UNDERPROMOTIONS.index(move.promotion)
        file = start & 7
        step = (end & 7) - file + 1
        return 4096 + (piece * 8 + file) * 3 + step
    return start * 64 + end


def legal_move_indices(board) -> list[tuple]:
    black = board.turn == BLACK
    return [(move, move_index(move, black)) for move in legal_moves(board)]


def encode_board(board) -> tuple[np.ndarray, int, int]:
    """(pieces, castle, ep): 64 int8 codes, 4 castling bits, and the en passant file or -1.

    Piece codes: 0 empty; 1..6 the mover's pawn, knight, bishop, rook, queen, king; 7..12 the
    opponent's. Castling bits: mover king side, mover queen side, opponent king side, opponent
    queen side. En passant is flagged only when the capture is legal.
    """
    mover = board.turn
    black = mover == BLACK
    pieces = np.zeros(64, dtype=np.int8)
    for square, piece in board.piece_map().items():
        offset = 0 if piece.color == mover else 6
        pieces[square ^ 56 if black else square] = piece.piece_type + offset
    castle = (
        int(board.has_kingside_castling_rights(mover))
        | int(board.has_queenside_castling_rights(mover)) << 1
        | int(board.has_kingside_castling_rights(not mover)) << 2
        | int(board.has_queenside_castling_rights(not mover)) << 3
    )
    ep = (board.ep_square & 7) if board.has_legal_en_passant() else -1
    return pieces, castle, ep
