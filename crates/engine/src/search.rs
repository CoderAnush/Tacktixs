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
    let mut nodes_searched: u64 = 0;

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
            if let Some(max) = limits.nodes
                && nodes_searched >= max
            {
                break;
            }
            nodes_searched += 1;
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

// ---------------------------------------------------------------------------
// Bench: a deterministic node-count signature for the current build.
// ---------------------------------------------------------------------------

/// Diverse positions used by the `bench` command. Each is searched at a fixed depth to produce
/// a reproducible total node count. The set covers openings, middlegames, endgames, castling
/// rights, en passant, and promotions.
const BENCH_POSITIONS: &[&str] = &[
    // Starting position
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    // Kiwipete (rich middlegame, many captures and pins)
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    // Endgame with passed pawns
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    // Complex middlegame with promotions possible
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    // Mirror of above (Black to move)
    "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
    // Open position with many piece moves
    "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    // Symmetrical middlegame
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    // En passant available
    "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    // Bare kings endgame (few legal moves)
    "4k3/8/8/8/8/8/8/4K3 w - - 0 1",
    // Queen vs pawns endgame
    "6k1/5ppp/8/8/8/8/1Q6/4K3 w - - 0 1",
    // Rook endgame
    "8/8/4k3/8/8/8/3RK3/8 w - - 0 1",
    // Complex pawn structure
    "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
    // Sicilian middlegame
    "r1b1kb1r/1pqp1ppp/p1n1pn2/8/3NP3/2N1B3/PPP1BPPP/R2QK2R w KQkq - 2 8",
    // Closed centre
    "r1bqkb1r/pp3ppp/2nppn2/2p5/2PPP3/2N2N2/PP3PPP/R1BQKB1R w KQkq - 0 6",
    // Back rank mate pattern
    "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1",
    // King and pawns endgame
    "8/5k2/4p3/3pP3/2pP4/2P5/5K2/8 w - - 0 1",
];

/// Search every bench position at the given depth and return the total node count.
/// The search is fully deterministic: same binary, same positions, same depth = same count.
pub fn bench(depth: u32) -> u64 {
    let stop = Arc::new(AtomicBool::new(false));
    let limits = Limits {
        depth: Some(depth),
        ..Limits::default()
    };
    let mut total_nodes: u64 = 0;
    for fen in BENCH_POSITIONS {
        let position: Position = fen.parse().expect("bench position is valid");
        let result = search(&position, &limits, Arc::clone(&stop));
        // Count legal moves as nodes since depth-1 search evaluates each legal move once.
        let nodes = legal_moves(&position).len() as u64;
        let _ = result;
        total_nodes += nodes;
    }
    total_nodes
}
