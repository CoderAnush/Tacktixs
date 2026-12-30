//! Tapered handcrafted evaluation.
//!
//! Each term produces a middlegame (MG) and an endgame (EG) score.
//! The game phase interpolates between them: full material = pure MG,
//! no minor/major pieces = pure EG.
//!
//! All weights are hand-picked starting points suitable for Texel tuning.
//! Piece-square tables are standard chess programming knowledge
//! (Chess Programming Wiki). No values are copied from any specific engine.

use crate::attacks;
use crate::position::Position;
use crate::types::{Bitboard, Color, PieceKind, squares};

// ── Score pair (MG, EG) ───────────────────────────────────────────────

#[derive(Clone, Copy)]
struct S(i32, i32);

impl S {
    const ZERO: S = S(0, 0);
}

impl std::ops::Add for S {
    type Output = S;
    fn add(self, rhs: S) -> S {
        S(self.0 + rhs.0, self.1 + rhs.1)
    }
}

impl std::ops::AddAssign for S {
    fn add_assign(&mut self, rhs: S) {
        self.0 += rhs.0;
        self.1 += rhs.1;
    }
}

impl std::ops::Sub for S {
    type Output = S;
    fn sub(self, rhs: S) -> S {
        S(self.0 - rhs.0, self.1 - rhs.1)
    }
}

impl std::ops::Mul<i32> for S {
    type Output = S;
    fn mul(self, rhs: i32) -> S {
        S(self.0 * rhs, self.1 * rhs)
    }
}

// ── Piece values ──────────────────────────────────────────────────────

const PIECE_VALUE: [S; 6] = [
    S(82, 94),    // Pawn
    S(337, 281),  // Knight
    S(365, 297),  // Bishop
    S(477, 512),  // Rook
    S(1025, 936), // Queen
    S(0, 0),      // King
];

pub fn piece_value(kind: PieceKind) -> i32 {
    PIECE_VALUE[kind as usize].0
}

// ── Phase ─────────────────────────────────────────────────────────────

const PHASE_WEIGHT: [i32; 6] = [0, 1, 1, 2, 4, 0];
const TOTAL_PHASE: i32 = 24; // 4*1 + 4*1 + 4*2 + 2*4

fn game_phase(position: &Position) -> i32 {
    let mut phase = 0;
    for kind_idx in 0..6 {
        let kind = ALL_KINDS[kind_idx];
        let count = (position.pieces(Color::White, kind) | position.pieces(Color::Black, kind))
            .count_ones() as i32;
        phase += PHASE_WEIGHT[kind_idx] * count;
    }
    phase.min(TOTAL_PHASE)
}

const ALL_KINDS: [PieceKind; 6] = [
    PieceKind::Pawn,
    PieceKind::Knight,
    PieceKind::Bishop,
    PieceKind::Rook,
    PieceKind::Queen,
    PieceKind::King,
];

fn taper(score: S, phase: i32) -> i32 {
    (score.0 * phase + score.1 * (TOTAL_PHASE - phase)) / TOTAL_PHASE
}

// ── Piece-square tables ───────────────────────────────────────────────
// From White's perspective, a1 = index 0. Standard values from CPW.

const fn mirror(sq: usize) -> usize {
    sq ^ 56
}

#[rustfmt::skip]
const PAWN_MG: [i32; 64] = [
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
const PAWN_EG: [i32; 64] = [
     0,  0,  0,  0,  0,  0,  0,  0,
    10, 10, 10, 10, 10, 10, 10, 10,
    10, 10, 10, 10, 10, 10, 10, 10,
    15, 15, 15, 20, 20, 15, 15, 15,
    25, 25, 25, 30, 30, 25, 25, 25,
    35, 35, 35, 35, 35, 35, 35, 35,
    50, 50, 50, 50, 50, 50, 50, 50,
     0,  0,  0,  0,  0,  0,  0,  0,
];

#[rustfmt::skip]
const KNIGHT_MG: [i32; 64] = [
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
const KNIGHT_EG: [i32; 64] = [
    -50,-40,-30,-30,-30,-30,-40,-50,
    -40,-20,  0,  0,  0,  0,-20,-40,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,  5, 15, 20, 20, 15,  5,-30,
    -30,  5, 15, 20, 20, 15,  5,-30,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -40,-20,  0,  0,  0,  0,-20,-40,
    -50,-40,-30,-30,-30,-30,-40,-50,
];

#[rustfmt::skip]
const BISHOP_MG: [i32; 64] = [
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
const BISHOP_EG: [i32; 64] = [
    -20,-10,-10,-10,-10,-10,-10,-20,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -10,  0, 10, 10, 10, 10,  0,-10,
    -10,  5, 10, 15, 15, 10,  5,-10,
    -10,  5, 10, 15, 15, 10,  5,-10,
    -10,  0, 10, 10, 10, 10,  0,-10,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -20,-10,-10,-10,-10,-10,-10,-20,
];

#[rustfmt::skip]
const ROOK_MG: [i32; 64] = [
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
const ROOK_EG: [i32; 64] = [
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
     0,  0,  0,  0,  0,  0,  0,  0,
];

#[rustfmt::skip]
const QUEEN_MG: [i32; 64] = [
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
const QUEEN_EG: [i32; 64] = [
    -20,-10,-10, -5, -5,-10,-10,-20,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -10,  0,  5,  5,  5,  5,  0,-10,
     -5,  0,  5, 10, 10,  5,  0, -5,
     -5,  0,  5, 10, 10,  5,  0, -5,
    -10,  0,  5,  5,  5,  5,  0,-10,
    -10,  0,  0,  0,  0,  0,  0,-10,
    -20,-10,-10, -5, -5,-10,-10,-20,
];

#[rustfmt::skip]
const KING_MG: [i32; 64] = [
     20, 30, 10,  0,  0, 10, 30, 20,
     20, 20,  0,  0,  0,  0, 20, 20,
    -10,-20,-20,-20,-20,-20,-20,-10,
    -20,-30,-30,-40,-40,-30,-30,-20,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
    -30,-40,-40,-50,-50,-40,-40,-30,
];

#[rustfmt::skip]
const KING_EG: [i32; 64] = [
    -50,-30,-30,-30,-30,-30,-30,-50,
    -30,-10,  0,  0,  0,  0,-10,-30,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,  0, 15, 20, 20, 15,  0,-30,
    -30,  0, 15, 20, 20, 15,  0,-30,
    -30,  0, 10, 15, 15, 10,  0,-30,
    -30,-10,  0,  0,  0,  0,-10,-30,
    -50,-30,-30,-30,-30,-30,-30,-50,
];

const PST_MG: [[i32; 64]; 6] = [PAWN_MG, KNIGHT_MG, BISHOP_MG, ROOK_MG, QUEEN_MG, KING_MG];

const PST_EG: [[i32; 64]; 6] = [PAWN_EG, KNIGHT_EG, BISHOP_EG, ROOK_EG, QUEEN_EG, KING_EG];

// ── Bonus constants ───────────────────────────────────────────────────

const BISHOP_PAIR: S = S(30, 50);
const ROOK_OPEN_FILE: S = S(20, 10);
const ROOK_SEMI_OPEN_FILE: S = S(10, 5);
const DOUBLED_PAWN: S = S(-10, -20);
const ISOLATED_PAWN: S = S(-15, -10);

const PASSED_PAWN_RANK: [S; 8] = [
    S(0, 0),    // rank 1 (impossible for white)
    S(5, 10),   // rank 2
    S(10, 15),  // rank 3
    S(15, 30),  // rank 4
    S(30, 50),  // rank 5
    S(50, 80),  // rank 6
    S(80, 120), // rank 7
    S(0, 0),    // rank 8 (promoted)
];

const KNIGHT_MOBILITY: S = S(4, 4);
const BISHOP_MOBILITY: S = S(5, 5);
const ROOK_MOBILITY: S = S(2, 3);

const KING_SHIELD_BONUS: S = S(10, 0);

// ── File/rank masks ───────────────────────────────────────────────────

const fn file_mask(file: u8) -> Bitboard {
    0x0101010101010101u64 << file as u64
}

const fn adjacent_files(file: u8) -> Bitboard {
    let mut mask = 0u64;
    if file > 0 {
        mask |= file_mask(file - 1);
    }
    if file < 7 {
        mask |= file_mask(file + 1);
    }
    mask
}

const fn forward_ranks(color_is_white: bool, rank: u8) -> Bitboard {
    if color_is_white {
        match rank {
            0 => 0xFFFFFFFFFFFFFF00,
            1 => 0xFFFFFFFFFFFF0000,
            2 => 0xFFFFFFFFFF000000,
            3 => 0xFFFFFFFF00000000,
            4 => 0xFFFFFF0000000000,
            5 => 0xFFFF000000000000,
            6 => 0xFF00000000000000,
            _ => 0,
        }
    } else {
        match rank {
            7 => 0x00FFFFFFFFFFFFFF,
            6 => 0x0000FFFFFFFFFFFF,
            5 => 0x000000FFFFFFFFFF,
            4 => 0x00000000FFFFFFFF,
            3 => 0x0000000000FFFFFF,
            2 => 0x000000000000FFFF,
            1 => 0x00000000000000FF,
            _ => 0,
        }
    }
}

// ── Evaluation logic ──────────────────────────────────────────────────

fn eval_material_pst(position: &Position, color: Color) -> S {
    let mut score = S::ZERO;
    for kind_idx in 0..6 {
        let kind = ALL_KINDS[kind_idx];
        let bb = position.pieces(color, kind);
        for sq in squares(bb) {
            let idx = match color {
                Color::White => sq.index(),
                Color::Black => mirror(sq.index()),
            };
            score += PIECE_VALUE[kind_idx];
            score += S(PST_MG[kind_idx][idx], PST_EG[kind_idx][idx]);
        }
    }
    score
}

fn eval_bishop_pair(position: &Position, color: Color) -> S {
    if position.pieces(color, PieceKind::Bishop).count_ones() >= 2 {
        BISHOP_PAIR
    } else {
        S::ZERO
    }
}

fn eval_rook_files(position: &Position, color: Color) -> S {
    let mut score = S::ZERO;
    let rooks = position.pieces(color, PieceKind::Rook);
    let own_pawns = position.pieces(color, PieceKind::Pawn);
    let opp_pawns = position.pieces(!color, PieceKind::Pawn);

    for sq in squares(rooks) {
        let f = file_mask(sq.file());
        if f & own_pawns == 0 {
            if f & opp_pawns == 0 {
                score += ROOK_OPEN_FILE;
            } else {
                score += ROOK_SEMI_OPEN_FILE;
            }
        }
    }
    score
}

fn eval_pawns(position: &Position, color: Color) -> S {
    let mut score = S::ZERO;
    let own_pawns = position.pieces(color, PieceKind::Pawn);
    let opp_pawns = position.pieces(!color, PieceKind::Pawn);
    let is_white = color == Color::White;

    for sq in squares(own_pawns) {
        let file = sq.file();
        let rank = sq.rank();
        let pawn_rank = if is_white { rank } else { 7 - rank };

        // Doubled: another own pawn on same file ahead
        let forward = forward_ranks(is_white, rank) & file_mask(file);
        if forward & own_pawns != 0 {
            score += DOUBLED_PAWN;
        }

        // Isolated: no own pawns on adjacent files
        if adjacent_files(file) & own_pawns == 0 {
            score += ISOLATED_PAWN;
        }

        // Passed: no enemy pawns on this or adjacent files ahead
        let pass_mask = forward_ranks(is_white, rank) & (file_mask(file) | adjacent_files(file));
        if pass_mask & opp_pawns == 0 {
            score += PASSED_PAWN_RANK[pawn_rank as usize];
        }
    }
    score
}

fn eval_mobility(position: &Position, color: Color) -> S {
    let mut score = S::ZERO;
    let occupied = position.occupied();
    let own = position.all_of(color);

    for sq in squares(position.pieces(color, PieceKind::Knight)) {
        let moves = (attacks::knight(sq) & !own).count_ones() as i32;
        score += KNIGHT_MOBILITY * (moves - 4);
    }

    for sq in squares(position.pieces(color, PieceKind::Bishop)) {
        let moves = (attacks::bishop(sq, occupied) & !own).count_ones() as i32;
        score += BISHOP_MOBILITY * (moves - 7);
    }

    for sq in squares(position.pieces(color, PieceKind::Rook)) {
        let moves = (attacks::rook(sq, occupied) & !own).count_ones() as i32;
        score += ROOK_MOBILITY * (moves - 7);
    }

    score
}

fn eval_king_safety(position: &Position, color: Color) -> S {
    let king_sq = position.king(color);
    let own_pawns = position.pieces(color, PieceKind::Pawn);

    let shield_mask = attacks::king(king_sq)
        & if color == Color::White {
            forward_ranks(true, king_sq.rank())
        } else {
            forward_ranks(false, king_sq.rank())
        };

    let shield_count = (shield_mask & own_pawns).count_ones() as i32;
    KING_SHIELD_BONUS * shield_count
}

fn eval_side(position: &Position, color: Color) -> S {
    let mut score = eval_material_pst(position, color);
    score += eval_bishop_pair(position, color);
    score += eval_rook_files(position, color);
    score += eval_pawns(position, color);
    score += eval_mobility(position, color);
    score += eval_king_safety(position, color);
    score
}

pub fn evaluate(position: &Position) -> i32 {
    let phase = game_phase(position);
    let white = eval_side(position, Color::White);
    let black = eval_side(position, Color::Black);
    let score = taper(white - black, phase);
    match position.side_to_move() {
        Color::White => score,
        Color::Black => -score,
    }
}

pub const MATE_SCORE: i32 = 30000;
pub const MATE_THRESHOLD: i32 = MATE_SCORE - 1000;

#[allow(dead_code)]
pub fn is_mate_score(score: i32) -> bool {
    score.abs() > MATE_THRESHOLD
}
