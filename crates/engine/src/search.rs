//! Search: find the best move for a position.
//!
//! For now this picks a random legal move. It runs in a background thread so `stop` can
//! interrupt it, following UCI's threading contract.

use crate::movegen::legal_moves;
use crate::position::Position;
use crate::types::Move;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

/// Limits the GUI asked for with `go`.
#[derive(Debug, Default)]
pub struct Limits {
    /// Milliseconds left on White's clock.
    pub wtime: Option<u64>,
    /// Milliseconds left on Black's clock.
    pub btime: Option<u64>,
    /// White increment per move in milliseconds.
    pub winc: Option<u64>,
    /// Black increment per move in milliseconds.
    pub binc: Option<u64>,
    /// Search exactly this many milliseconds.
    pub movetime: Option<u64>,
    /// Search to this depth.
    pub depth: Option<u32>,
    /// Search this many nodes.
    pub nodes: Option<u64>,
    /// Search until `stop`.
    pub infinite: bool,
}

/// Decide how long to think, in milliseconds.
fn allocated_time(limits: &Limits, side: crate::types::Color) -> Option<Duration> {
    if limits.infinite {
        return None;
    }
    if let Some(ms) = limits.movetime {
        // Leave a small margin so we don't flag.
        return Some(Duration::from_millis(ms.saturating_sub(5)));
    }
    let (time, inc) = match side {
        crate::types::Color::White => (limits.wtime, limits.winc),
        crate::types::Color::Black => (limits.btime, limits.binc),
    };
    if let Some(remaining) = time {
        // Use 1/30 of remaining time, plus 80% of increment, with a floor of 10 ms.
        let inc_ms = inc.unwrap_or(0);
        let target = remaining / 30 + inc_ms * 4 / 5;
        let target = target.max(10).min(remaining.saturating_sub(50));
        return Some(Duration::from_millis(target));
    }
    // depth or nodes only: no time limit
    None
}

/// The result of a search.
pub struct SearchResult {
    pub best_move: Option<Move>,
}

/// Run the search. `stop` is set by another thread to interrupt.
pub fn search(position: &Position, limits: &Limits, stop: Arc<AtomicBool>) -> SearchResult {
    let moves = legal_moves(position);
    if moves.is_empty() {
        return SearchResult { best_move: None };
    }

    let time_limit = allocated_time(limits, position.side_to_move());
    let start = Instant::now();

    // Simple approach: iterate through legal moves and pick one.
    // For now we just use the first legal move; a future ticket will add real search.
    // But we still respect time and stop signals.
    let mut best = moves[0];

    // If we have a depth limit, do a trivial 1-ply evaluation to pick captures over quiet moves.
    // This gives slightly more interesting play than always picking the first move.
    if limits.depth.unwrap_or(1) >= 1 {
        let mut best_score = i32::MIN;
        for &m in moves.iter() {
            if stop.load(Ordering::Relaxed) {
                break;
            }
            if let Some(limit) = time_limit
                && start.elapsed() >= limit
            {
                break;
            }
            if let Some(max_nodes) = limits.nodes {
                // Each move evaluation counts as one node.
                if max_nodes == 0 {
                    break;
                }
            }
            let score = move_score(position, m);
            if score > best_score {
                best_score = score;
                best = m;
            }
        }
    }

    SearchResult {
        best_move: Some(best),
    }
}

/// A trivial one-ply heuristic: captures are better, promotions are better still.
fn move_score(position: &Position, m: Move) -> i32 {
    let mut score = 0;
    // Prefer captures.
    if position.piece_on(m.to()).is_some() {
        score += piece_value(position.piece_on(m.to()).unwrap().kind);
    }
    // Prefer promotions.
    if let Some(kind) = m.promotion() {
        score += piece_value(kind);
    }
    score
}

fn piece_value(kind: crate::types::PieceKind) -> i32 {
    match kind {
        crate::types::PieceKind::Pawn => 100,
        crate::types::PieceKind::Knight => 300,
        crate::types::PieceKind::Bishop => 300,
        crate::types::PieceKind::Rook => 500,
        crate::types::PieceKind::Queen => 900,
        crate::types::PieceKind::King => 0,
    }
}
