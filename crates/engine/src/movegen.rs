//! Generating the legal moves of a position.

use crate::attacks;
use crate::position::Position;
use crate::types::{Bitboard, Color, Move, PieceKind, Square, first_square, squares};
use std::ops::Deref;

/// More than any position reachable in chess has legal moves (the record is 218).
const MAX_MOVES: usize = 256;

const PROMOTIONS: [PieceKind; 4] = [
    PieceKind::Queen,
    PieceKind::Knight,
    PieceKind::Rook,
    PieceKind::Bishop,
];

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

/// Every legal move of the side to move. Legality is decided up front: a piece may only go
/// where it answers a check and, if pinned, stay on the line between its king and the pinner.
pub fn legal_moves(position: &Position) -> MoveList {
    let us = position.side_to_move();
    let king = position.king(us);
    let own = position.all_of(us);
    let occupied = position.occupied();
    let mut moves = MoveList::new();

    // The king may not hide behind itself, so look at each target with the king lifted off.
    for to in squares(attacks::king(king) & !own) {
        if position.attackers(!us, to, occupied ^ king.bit()) == 0 {
            moves.push(Move::new(king, to));
        }
    }

    let checkers = position.attackers(!us, king, occupied);
    let allowed = match checkers.count_ones() {
        0 => !own,
        1 => checkers | attacks::between(king, first_square(checkers)),
        _ => return moves,
    };
    let pins = pins(position, king);
    if checkers == 0 {
        push_castling(position, &mut moves);
    }
    push_en_passant(position, &mut moves);
    for from in squares(position.pieces(us, PieceKind::Pawn)) {
        let targets = pawn_targets(position, from) & allowed & pins.line_of(from);
        for to in squares(targets) {
            if matches!(to.rank(), 0 | 7) {
                for kind in PROMOTIONS {
                    moves.push(Move::promoting(from, to, kind));
                }
            } else {
                moves.push(Move::new(from, to));
            }
        }
    }
    let mut push = |from: Square, targets: Bitboard| {
        moves.push_all(from, targets & allowed & pins.line_of(from));
    };

    for from in squares(position.pieces(us, PieceKind::Knight)) {
        push(from, attacks::knight(from));
    }
    let queens = position.pieces(us, PieceKind::Queen);
    for from in squares(position.pieces(us, PieceKind::Bishop) | queens) {
        push(from, attacks::bishop(from, occupied));
    }
    for from in squares(position.pieces(us, PieceKind::Rook) | queens) {
        push(from, attacks::rook(from, occupied));
    }
    moves
}

/// En passant captures. They are too rare and too odd for the masks used elsewhere (two pawns
/// leave their squares at once), so each is tried on the board's occupancy.
fn push_en_passant(position: &Position, moves: &mut MoveList) {
    let Some(to) = position.en_passant() else {
        return;
    };
    let us = position.side_to_move();
    let king = position.king(us);
    for from in squares(attacks::pawn(!us, to) & position.pieces(us, PieceKind::Pawn)) {
        let taken = Square::new(to.file(), from.rank()).bit();
        let occupied = position.occupied() ^ from.bit() ^ taken | to.bit();
        if position.attackers(!us, king, occupied) & !taken == 0 {
            moves.push(Move::new(from, to));
        }
    }
}

/// Castling moves of a side that is not in check.
fn push_castling(position: &Position, moves: &mut MoveList) {
    let us = position.side_to_move();
    let occupied = position.occupied();
    let is_attacked = |square| position.attackers(!us, square, occupied) != 0;

    for castle in position.castling_rights().filter(|c| c.color == us) {
        let empty = attacks::between(castle.king_from, castle.rook_from);
        // The king passes over the square the rook lands on.
        if empty & occupied == 0 && !is_attacked(castle.rook_to) && !is_attacked(castle.king_to) {
            moves.push(Move::new(castle.king_from, castle.king_to));
        }
    }
}

/// The lines from a king to each slider that would attack it but for one piece of its own.
struct Pins {
    /// Each line excludes the king and includes the pinner. A king has at most 8 lines.
    lines: [Bitboard; 8],
    len: usize,
}

impl Pins {
    /// Where the piece on `from` may go without exposing its king.
    fn line_of(&self, from: Square) -> Bitboard {
        self.lines[..self.len]
            .iter()
            .copied()
            .find(|line| line & from.bit() != 0)
            .unwrap_or(!0)
    }
}

fn pins(position: &Position, king: Square) -> Pins {
    let us = position.side_to_move();
    let own = position.all_of(us);
    let enemy = position.all_of(!us);
    let mut pins = Pins {
        lines: [0; 8],
        len: 0,
    };
    // Seen from the king through its own pieces, what sliders are there?
    let queens = position.pieces(!us, PieceKind::Queen);
    let pinners = attacks::rook(king, enemy) & (position.pieces(!us, PieceKind::Rook) | queens)
        | attacks::bishop(king, enemy) & (position.pieces(!us, PieceKind::Bishop) | queens);
    for pinner in squares(pinners) {
        let between = attacks::between(king, pinner);
        if (between & own).count_ones() == 1 {
            pins.lines[pins.len] = between | pinner.bit();
            pins.len += 1;
        }
    }
    pins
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
