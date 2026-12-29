//! Generating the legal moves of a position.

use crate::attacks;
use crate::position::Position;
use crate::types::{Bitboard, Color, Move, PieceKind, Square, squares};
use std::ops::Deref;

/// More than any position reachable in chess has legal moves (the record is 218).
const MAX_MOVES: usize = 256;

/// The moves of one position, kept on the stack.
pub struct MoveList {
    moves: [Move; MAX_MOVES],
    len: usize,
}

impl MoveList {
    fn new() -> MoveList {
        const UNUSED: Move = Move::new(Square::new(0, 0), Square::new(0, 0));
        MoveList {
            moves: [UNUSED; MAX_MOVES],
            len: 0,
        }
    }

    fn push(&mut self, m: Move) {
        self.moves[self.len] = m;
        self.len += 1;
    }

    fn push_all(&mut self, from: Square, targets: Bitboard) {
        for to in squares(targets) {
            self.push(Move::new(from, to));
        }
    }
}

impl Deref for MoveList {
    type Target = [Move];

    fn deref(&self) -> &[Move] {
        &self.moves[..self.len]
    }
}

pub fn legal_moves(position: &Position) -> MoveList {
    let us = position.side_to_move();
    let own = position.all_of(us);
    let occupied = position.occupied();
    let mut moves = MoveList::new();

    for from in squares(position.pieces(us, PieceKind::Pawn)) {
        moves.push_all(from, pawn_targets(position, from));
    }
    for from in squares(position.pieces(us, PieceKind::Knight)) {
        moves.push_all(from, attacks::knight(from) & !own);
    }
    let queens = position.pieces(us, PieceKind::Queen);
    for from in squares(position.pieces(us, PieceKind::Bishop) | queens) {
        moves.push_all(from, attacks::bishop(from, occupied) & !own);
    }
    for from in squares(position.pieces(us, PieceKind::Rook) | queens) {
        moves.push_all(from, attacks::rook(from, occupied) & !own);
    }
    for from in squares(position.pieces(us, PieceKind::King)) {
        moves.push_all(from, attacks::king(from) & !own);
    }
    moves
}

/// Pushes to empty squares and captures of enemy pieces.
fn pawn_targets(position: &Position, from: Square) -> Bitboard {
    let us = position.side_to_move();
    let empty = !position.occupied();
    let (ahead, start_rank) = match us {
        Color::White => (from.bit() << 8, 1),
        Color::Black => (from.bit() >> 8, 6),
    };
    let mut targets = ahead & empty;
    if targets != 0 && from.rank() == start_rank {
        targets |= empty
            & match us {
                Color::White => ahead << 8,
                Color::Black => ahead >> 8,
            };
    }
    targets | attacks::pawn(us, from) & position.all_of(!us)
}
