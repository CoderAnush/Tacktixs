//! Which squares a piece attacks. Leaper attacks and the rays that sliders travel along are
//! tables built at compile time; a slider's attacks are its rays cut off at the first blocker.

use crate::types::{Bitboard, Color, Square};

pub fn pawn(color: Color, from: Square) -> Bitboard {
    PAWN[color as usize][from.index()]
}

pub fn knight(from: Square) -> Bitboard {
    KNIGHT[from.index()]
}

pub fn king(from: Square) -> Bitboard {
    KING[from.index()]
}

pub fn rook(from: Square, occupied: Bitboard) -> Bitboard {
    ray_attacks(0, from, occupied)
        | ray_attacks(1, from, occupied)
        | ray_attacks(2, from, occupied)
        | ray_attacks(3, from, occupied)
}

pub fn bishop(from: Square, occupied: Bitboard) -> Bitboard {
    ray_attacks(4, from, occupied)
        | ray_attacks(5, from, occupied)
        | ray_attacks(6, from, occupied)
        | ray_attacks(7, from, occupied)
}

/// The squares strictly between `from` and `to`; empty unless they share a rank, file or
/// diagonal.
pub fn between(from: Square, to: Square) -> Bitboard {
    match ray_towards(from, to) {
        Some(ray) => ray[from.index()] & !ray[to.index()] & !to.bit(),
        None => 0,
    }
}

/// `(file, rank)` steps. Rook directions come first, then bishop directions; within each group
/// even entries lead to higher square indices and odd entries to lower ones.
const DIRECTIONS: [(i8, i8); 8] = [
    (0, 1),
    (0, -1),
    (1, 0),
    (-1, 0),
    (1, 1),
    (-1, -1),
    (-1, 1),
    (1, -1),
];

const KNIGHT_STEPS: [(i8, i8); 8] = [
    (1, 2),
    (2, 1),
    (2, -1),
    (1, -2),
    (-1, -2),
    (-2, -1),
    (-2, 1),
    (-1, 2),
];

/// `RAYS[direction][square]`: every square from `square` to the edge, `square` excluded.
static RAYS: [[Bitboard; 64]; 8] = {
    let mut rays = [[0; 64]; 8];
    let mut direction = 0;
    while direction < 8 {
        rays[direction] = step_table(&[DIRECTIONS[direction]], 7);
        direction += 1;
    }
    rays
};

static KNIGHT: [Bitboard; 64] = step_table(&KNIGHT_STEPS, 1);
static KING: [Bitboard; 64] = step_table(&DIRECTIONS, 1);
static PAWN: [[Bitboard; 64]; 2] = [
    step_table(&[(-1, 1), (1, 1)], 1),
    step_table(&[(-1, -1), (1, -1)], 1),
];

/// For every square, the squares reached by repeating each step up to `reach` times without
/// leaving the board.
const fn step_table(steps: &[(i8, i8)], reach: u8) -> [Bitboard; 64] {
    let mut table = [0; 64];
    let mut from = 0;
    while from < 64 {
        let mut i = 0;
        while i < steps.len() {
            let mut file = (from % 8) as i8 + steps[i].0;
            let mut rank = (from / 8) as i8 + steps[i].1;
            let mut taken = 0;
            while taken < reach && file >= 0 && file < 8 && rank >= 0 && rank < 8 {
                table[from] |= Square::new(file as u8, rank as u8).bit();
                file += steps[i].0;
                rank += steps[i].1;
                taken += 1;
            }
            i += 1;
        }
        from += 1;
    }
    table
}

/// The table of the direction that leads from `from` to `to`, if there is one.
fn ray_towards(from: Square, to: Square) -> Option<&'static [Bitboard; 64]> {
    RAYS.iter().find(|ray| ray[from.index()] & to.bit() != 0)
}

fn ray_attacks(direction: usize, from: Square, occupied: Bitboard) -> Bitboard {
    let ray = RAYS[direction][from.index()];
    let blockers = ray & occupied;
    if blockers == 0 {
        return ray;
    }
    let nearest = if direction.is_multiple_of(2) {
        blockers.trailing_zeros()
    } else {
        63 - blockers.leading_zeros()
    };
    ray ^ RAYS[direction][nearest as usize]
}
