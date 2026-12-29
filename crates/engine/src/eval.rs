//! Static evaluation: material + piece-square tables.
//!
//! Piece values are standard chess programming values (not copied from any
//! specific engine's tuned parameters). Piece-square tables are common
//! knowledge from the Chess Programming Wiki.

use crate::position::Position;
use crate::types::{Bitboard, Color, PieceKind, squares};

/// Piece values in centipawns.
const PIECE_VALUE: [i32; 6] = [
    100,   // Pawn
    320,   // Knight
    330,   // Bishop
    500,   // Rook
    900,   // Queen
    20000, // King (large value, never actually traded)
];

/// Return the material value of a piece kind.
pub fn piece_value(kind: PieceKind) -> i32 {
    PIECE_VALUE[kind as usize]
}

// Piece-square tables from White's perspective, a1 = index 0.
// These are standard tables widely known in chess programming (Chess Programming Wiki).
// Values are in centipawns, added to the base piece value.

#[rustfmt::skip]
const PAWN_TABLE: [i32; 64] = [
     0,  0,  0,  0,  0,  0,  0,  0,
     5, 10, 10,-20,-20, 10, 10,  5,
     5, -5,-10,  0,  0,-10, -5,  5,
     0,  0,  0, 20, 20,  0,  0,  0,
     5,  5, 10, 25, 25, 10,  5,  5,
    10, 10, 20, 30, 30, 20, 10, 10,
    50, 50, 50, 50, 50, 50, 50, 50,
     0,  0,  0,  0,  0,  0,  0,  0,
];

#[rustfmt::skip]
const KNIGHT_TABLE: [i32; 64] = [
    -50,-40,-30,-30,-30,-30,-40,-50,
    -40,-20,  0,  5,  5,  0,-20,-40,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,  5, 15, 20, 20, 15,  5,-30,
    -30,  0, 15, 20, 20, 15,  0,-30,
    -30,  5, 10, 15, 15, 10,  5,-30,
    -40,-20,  0,  0,  0,  0,-20,-40,
    -50,-40,-30,-30,-30,-30,-40,-50,
];

#[rustfmt::skip]
const BISHOP_TABLE: [i32; 64] = [
    -20,-10,-10,-10,-10,-10,-10,-20,
    -10,  5,  0,  0,  0,  0,  5,-10,
    -10, 10, 10, 10, 10, 10, 10,-10,
    -10,  0, 10, 10, 10, 10,  0,-10,
    -10,  5,  5, 10, 10,  5,  5,-10,
    -10,  0,  5, 10, 10,  5,  0,-10,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -20,-10,-10,-10,-10,-10,-10,-20,
];

#[rustfmt::skip]
const ROOK_TABLE: [i32; 64] = [
     0,  0,  0,  5,  5,  0,  0,  0,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
    -5,  0,  0,  0,  0,  0,  0, -5,
     5, 10, 10, 10, 10, 10, 10,  5,
     0,  0,  0,  0,  0,  0,  0,  0,
];

#[rustfmt::skip]
const QUEEN_TABLE: [i32; 64] = [
    -20,-10,-10, -5, -5,-10,-10,-20,
    -10,  0,  5,  0,  0,  0,  0,-10,
    -10,  5,  5,  5,  5,  5,  0,-10,
      0,  0,  5,  5,  5,  5,  0, -5,
     -5,  0,  5,  5,  5,  5,  0, -5,
    -10,  0,  5,  5,  5,  5,  0,-10,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -20,-10,-10, -5, -5,-10,-10,-20,
];

#[rustfmt::skip]
const KING_TABLE: [i32; 64] = [
     20, 30, 10,  0,  0, 10, 30, 20,
     20, 20,  0,  0,  0,  0, 20, 20,
    -10,-20,-20,-20,-20,-20,-20,-10,
    -20,-30,-30,-40,-40,-30,-30,-20,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
];

const PST: [[i32; 64]; 6] = [
    PAWN_TABLE,
    KNIGHT_TABLE,
    BISHOP_TABLE,
    ROOK_TABLE,
    QUEEN_TABLE,
    KING_TABLE,
];

/// Mirror a square index for Black (flip rank).
const fn mirror(sq: usize) -> usize {
    sq ^ 56 // flips the rank: rank 0 <-> rank 7, etc.
}

/// Evaluate the piece-square value for one side.
fn eval_side(position: &Position, color: Color) -> i32 {
    let mut score = 0;
    for kind_idx in 0..6 {
        let kind = match kind_idx {
            0 => PieceKind::Pawn,
            1 => PieceKind::Knight,
            2 => PieceKind::Bishop,
            3 => PieceKind::Rook,
            4 => PieceKind::Queen,
            5 => PieceKind::King,
            _ => unreachable!(),
        };
        let bb: Bitboard = position.pieces(color, kind);
        for sq in squares(bb) {
            let idx = match color {
                Color::White => sq.index(),
                Color::Black => mirror(sq.index()),
            };
            score += PIECE_VALUE[kind_idx] + PST[kind_idx][idx];
        }
    }
    score
}

/// Evaluate the position from the side-to-move's perspective.
/// Positive = good for the side to move.
pub fn evaluate(position: &Position) -> i32 {
    let white_score = eval_side(position, Color::White);
    let black_score = eval_side(position, Color::Black);
    let score = white_score - black_score;
    match position.side_to_move() {
        Color::White => score,
        Color::Black => -score,
    }
}

/// A score large enough to represent checkmate. The actual mate score is
/// MATE_SCORE - ply, so shorter mates score higher.
pub const MATE_SCORE: i32 = 30000;

/// Any score above this threshold is a mate score.
pub const MATE_THRESHOLD: i32 = MATE_SCORE - 1000;

/// Is this score a mate score?
#[allow(dead_code)]
pub fn is_mate_score(score: i32) -> bool {
    score.abs() > MATE_THRESHOLD
}
