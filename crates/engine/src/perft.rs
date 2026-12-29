//! Perft: count the leaves of the legal move tree, to check move generation against published
//! numbers.

use crate::movegen::legal_moves;
use crate::position::Position;
use crate::types::Move;

/// The number of move sequences of exactly `depth` moves.
pub fn perft(position: &mut Position, depth: u32) -> u64 {
    match depth {
        0 => 1,
        1 => legal_moves(position).len() as u64,
        _ => divide(position, depth).map(|(_, nodes)| nodes).sum(),
    }
}

/// Every legal move with the perft of the position after it. `depth` counts that move, so it
/// is at least 1.
pub fn divide(position: &mut Position, depth: u32) -> impl Iterator<Item = (Move, u64)> {
    let moves = legal_moves(position);
    (0..moves.len()).map(move |i| {
        let undo = position.make(moves[i]);
        let nodes = perft(position, depth - 1);
        position.unmake(moves[i], undo);
        (moves[i], nodes)
    })
}
