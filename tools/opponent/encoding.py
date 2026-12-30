"""Positions and moves as the opponent model sees them.

Everything is from the side to move's point of view: when Black is to move the board is mirrored
top to bottom and the colours are swapped, so "own" pieces always start on ranks 1 and 2 and a
move such as e2e4 and its Black counterpart e7e5 share one index. python-chess is used here (it is
GPL, so it stays in the training and data tooling and never ships with the engine).

Move vocabulary, VOCAB = 4168 classes:
  0 .. 4095   from_square * 64 + to_square (queen promotions share the plain from-to index,
              because a pawn reaching the last rank always promotes)
  4096 ..     the 72 underpromotions: (piece in N, B, R) x (from file) x (capture left, straight,
              capture right)
"""
from __future__ import annotations

import chess
import numpy as np

UNDERPROMOTIONS = (chess.KNIGHT, chess.BISHOP, chess.ROOK)
VOCAB = 4096 + len(UNDERPROMOTIONS) * 8 * 3


def move_index(move: chess.Move, black_to_move: bool) -> int:
    start, end = move.from_square, move.to_square
    if black_to_move:
        start, end = start ^ 56, end ^ 56
    if move.promotion and move.promotion != chess.QUEEN:
        piece = UNDERPROMOTIONS.index(move.promotion)
        file = chess.square_file(start)
        step = chess.square_file(end) - file + 1
        return 4096 + (piece * 8 + file) * 3 + step
    return start * 64 + end


def legal_move_indices(board: chess.Board) -> list[tuple[chess.Move, int]]:
    black = board.turn == chess.BLACK
    return [(move, move_index(move, black)) for move in board.legal_moves]


def encode_board(board: chess.Board) -> tuple[np.ndarray, int, int]:
    """(pieces, castle, ep): 64 int8 codes, 4 castling bits, and the en passant file or -1.

    Piece codes: 0 empty; 1..6 the mover's pawn, knight, bishop, rook, queen, king; 7..12 the
    opponent's. Castling bits: mover king side, mover queen side, opponent king side, opponent
    queen side. En passant is flagged only when the capture is legal.
    """
    mover = board.turn
    black = mover == chess.BLACK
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
    ep = chess.square_file(board.ep_square) if board.has_legal_en_passant() else -1
    return pieces, castle, ep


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
