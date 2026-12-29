//! Zobrist hashing: a position hash built incrementally from random numbers.
//!
//! Each (piece, color, square) triple, the side to move, castling rights and
//! en-passant file has a fixed random u64. The hash of a position is their XOR.
//! A fixed-seed PRNG makes every build reproducible.

use crate::types::{Color, PieceKind, Square};

/// A simple xorshift64 PRNG seeded once.
const fn xorshift64(mut state: u64) -> u64 {
    state ^= state << 13;
    state ^= state >> 7;
    state ^= state << 17;
    state
}

/// Generate all Zobrist keys at compile time from a fixed seed.
const fn generate_keys() -> ZobristKeys {
    let mut keys = ZobristKeys {
        piece_square: [[[0u64; 64]; 6]; 2], // [color][piece_kind][square]
        side_to_move: 0,
        castling: [0u64; 16],
        en_passant: [0u64; 8], // indexed by file
    };

    let mut state: u64 = 0xDEAD_BEEF_CAFE_BABE; // fixed seed

    // Piece-square keys: 2 colors * 6 piece kinds * 64 squares = 768 keys
    let mut color = 0usize;
    while color < 2 {
        let mut kind = 0usize;
        while kind < 6 {
            let mut sq = 0usize;
            while sq < 64 {
                state = xorshift64(state);
                keys.piece_square[color][kind][sq] = state;
                sq += 1;
            }
            kind += 1;
        }
        color += 1;
    }

    // Side to move
    state = xorshift64(state);
    keys.side_to_move = state;

    // Castling: 16 combinations (4 bits)
    let mut i = 0usize;
    while i < 16 {
        state = xorshift64(state);
        keys.castling[i] = state;
        i += 1;
    }

    // En passant file
    let mut f = 0usize;
    while f < 8 {
        state = xorshift64(state);
        keys.en_passant[f] = state;
        f += 1;
    }

    keys
}

struct ZobristKeys {
    piece_square: [[[u64; 64]; 6]; 2],
    side_to_move: u64,
    castling: [u64; 16],
    en_passant: [u64; 8],
}

static KEYS: ZobristKeys = generate_keys();

/// Return the Zobrist key for a piece on a square.
pub fn piece_square(color: Color, kind: PieceKind, square: Square) -> u64 {
    KEYS.piece_square[color as usize][kind as usize][square.index()]
}

/// Return the key to XOR when it is Black's turn to move.
pub fn side_to_move() -> u64 {
    KEYS.side_to_move
}

/// Return the key for a castling-rights mask (0..15).
pub fn castling(rights: u8) -> u64 {
    KEYS.castling[rights as usize & 0xF]
}

/// Return the key for an en-passant file (0..7).
pub fn en_passant_file(file: u8) -> u64 {
    KEYS.en_passant[file as usize & 7]
}
