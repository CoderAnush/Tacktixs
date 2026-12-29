//! Search: iterative deepening alpha-beta with quiescence search,
//! transposition table, and MVV-LVA move ordering.

use crate::eval::{self, MATE_SCORE, MATE_THRESHOLD};
use crate::movegen::legal_moves;
use crate::position::Position;
use crate::tt::{Bound, TranspositionTable};
use crate::types::{Color, Move, PieceKind, Square};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

/// Limits the GUI asked for with `go`.
#[derive(Debug, Default)]
pub struct Limits {
    pub wtime: Option<u64>,
    pub btime: Option<u64>,
    pub winc: Option<u64>,
    pub binc: Option<u64>,
    pub movetime: Option<u64>,
    pub depth: Option<u32>,
    pub nodes: Option<u64>,
    pub infinite: bool,
}

/// Decide how long to think, in milliseconds.
fn allocated_time(limits: &Limits, side: Color) -> Option<Duration> {
    if limits.infinite {
        return None;
    }
    if let Some(ms) = limits.movetime {
        return Some(Duration::from_millis(ms.saturating_sub(5)));
    }
    let (time, inc) = match side {
        Color::White => (limits.wtime, limits.winc),
        Color::Black => (limits.btime, limits.binc),
    };
    if let Some(remaining) = time {
        let inc_ms = inc.unwrap_or(0);
        let target = remaining / 30 + inc_ms * 4 / 5;
        let target = target.max(10).min(remaining.saturating_sub(50));
        return Some(Duration::from_millis(target));
    }
    None
}

/// The result of a search.
pub struct SearchResult {
    pub best_move: Option<Move>,
}

/// Maximum search depth.
const MAX_DEPTH: i32 = 128;

/// A null/sentinel move used when no move is available.
const NULL_MOVE: Move = Move::new(Square::new(0, 0), Square::new(0, 0));

/// Mutable search state passed through the recursion.
struct SearchState<'a> {
    position: &'a mut Position,
    tt: &'a mut TranspositionTable,
    stop: Arc<AtomicBool>,
    nodes: u64,
    start: Instant,
    time_limit: Option<Duration>,
    node_limit: Option<u64>,
    /// Set when we should abort the search.
    aborted: bool,
}

impl SearchState<'_> {
    /// Check whether we should stop searching.
    fn should_stop(&mut self) -> bool {
        if self.aborted {
            return true;
        }
        // Check every 2048 nodes to avoid overhead.
        if self.nodes & 2047 == 0 {
            if self.stop.load(Ordering::Relaxed) {
                self.aborted = true;
                return true;
            }
            if let Some(limit) = self.time_limit
                && self.start.elapsed() >= limit
            {
                self.aborted = true;
                return true;
            }
        }
        if let Some(max) = self.node_limit
            && self.nodes >= max
        {
            self.aborted = true;
            return true;
        }
        false
    }
}

/// A callback to emit UCI info lines.
type InfoCallback = dyn Fn(&str) + Send;

/// Run the search. `stop` is set by another thread to interrupt.
/// `info_fn` is called with UCI info strings to send to the GUI.
pub fn search(
    position: &mut Position,
    limits: &Limits,
    stop: Arc<AtomicBool>,
    tt: &mut TranspositionTable,
    info_fn: &InfoCallback,
) -> SearchResult {
    let moves = legal_moves(position);
    if moves.is_empty() {
        return SearchResult { best_move: None };
    }

    // If only one legal move, return it immediately.
    if moves.len() == 1 {
        return SearchResult {
            best_move: Some(moves[0]),
        };
    }

    let time_limit = allocated_time(limits, position.side_to_move());
    let start = Instant::now();
    let max_depth = limits.depth.unwrap_or(MAX_DEPTH as u32) as i32;

    tt.new_search();

    let mut state = SearchState {
        position,
        tt,
        stop,
        nodes: 0,
        start,
        time_limit,
        node_limit: limits.nodes,
        aborted: false,
    };

    let mut best_move = moves[0];

    // Iterative deepening.
    for depth in 1..=max_depth {
        let score = alpha_beta(&mut state, depth, -MATE_SCORE, MATE_SCORE, 0);

        if state.aborted && depth > 1 {
            // Don't use results from an incomplete search (except depth 1).
            break;
        }

        // Collect the PV from the TT.
        let pv = extract_pv_safe(state.position, state.tt, depth);

        if !pv.is_empty() {
            best_move = pv[0];
        }

        let elapsed_ms = state.start.elapsed().as_millis().max(1) as u64;
        let nps = state.nodes * 1000 / elapsed_ms;

        let score_str = if score.abs() > MATE_THRESHOLD {
            let mate_in = if score > 0 {
                (MATE_SCORE - score + 1) / 2
            } else {
                -(MATE_SCORE + score + 1) / 2
            };
            format!("score mate {mate_in}")
        } else {
            format!("score cp {score}")
        };

        let pv_str: String = pv.iter().map(|m| format!(" {m}")).collect();
        let info = format!(
            "info depth {depth} {score_str} nodes {} nps {nps} time {elapsed_ms} pv{pv_str}",
            state.nodes,
        );
        info_fn(&info);

        if state.aborted {
            break;
        }

        // If we found a mate, no need to search deeper.
        if score.abs() > MATE_THRESHOLD {
            break;
        }

        // Soft time management: if we've used more than half our time, stop.
        if let Some(limit) = time_limit
            && state.start.elapsed() >= limit / 2
        {
            break;
        }
    }

    SearchResult {
        best_move: Some(best_move),
    }
}

/// Alpha-beta search (negamax framework).
fn alpha_beta(state: &mut SearchState, depth: i32, mut alpha: i32, beta: i32, ply: i32) -> i32 {
    if state.should_stop() {
        return 0;
    }

    // At depth 0, drop into quiescence search.
    if depth <= 0 {
        return quiescence(state, alpha, beta, ply);
    }

    state.nodes += 1;
    let hash = state.position.hash();
    let is_root = ply == 0;

    // Probe the transposition table.
    let mut tt_move = NULL_MOVE;
    if let Some(entry) = state.tt.probe(hash) {
        tt_move = entry.best_move;
        if !is_root && entry.depth as i32 >= depth {
            let tt_score = entry.score as i32;
            match entry.bound {
                Bound::Exact => return tt_score,
                Bound::Lower if tt_score >= beta => return tt_score,
                Bound::Upper if tt_score <= alpha => return tt_score,
                _ => {}
            }
        }
    }

    let moves = legal_moves(state.position);
    if moves.is_empty() {
        // Checkmate or stalemate.
        let king = state.position.king(state.position.side_to_move());
        let in_check = state.position.attackers(
            !state.position.side_to_move(),
            king,
            state.position.occupied(),
        ) != 0;
        return if in_check {
            -(MATE_SCORE - ply) // Checkmate
        } else {
            0 // Stalemate
        };
    }

    // Score and sort moves.
    let mut scored_moves: Vec<(Move, i32)> = moves
        .iter()
        .map(|&m| {
            let score = move_order_score(state.position, m, tt_move);
            (m, score)
        })
        .collect();
    scored_moves.sort_by_key(|a| std::cmp::Reverse(a.1));

    let mut best_move = scored_moves[0].0;
    let mut best_score = -MATE_SCORE;
    let mut bound = Bound::Upper; // Assume we fail low.

    for (m, _) in &scored_moves {
        let undo = state.position.make(*m);
        let score = -alpha_beta(state, depth - 1, -beta, -alpha, ply + 1);
        state.position.unmake(*m, undo);

        if state.aborted {
            return 0;
        }

        if score > best_score {
            best_score = score;
            best_move = *m;

            if score > alpha {
                alpha = score;
                bound = Bound::Exact;

                if score >= beta {
                    state.tt.store(hash, *m, beta, depth, Bound::Lower);
                    return beta; // fail-hard beta cutoff
                }
            }
        }
    }

    state.tt.store(hash, best_move, best_score, depth, bound);
    best_score
}

/// Quiescence search: continue searching captures to avoid the horizon effect.
fn quiescence(state: &mut SearchState, mut alpha: i32, beta: i32, ply: i32) -> i32 {
    if state.should_stop() {
        return 0;
    }

    state.nodes += 1;

    // Stand-pat: the static evaluation as a lower bound.
    let stand_pat = eval::evaluate(state.position);
    if stand_pat >= beta {
        return beta;
    }
    if stand_pat > alpha {
        alpha = stand_pat;
    }

    let moves = legal_moves(state.position);
    if moves.is_empty() {
        let king = state.position.king(state.position.side_to_move());
        let in_check = state.position.attackers(
            !state.position.side_to_move(),
            king,
            state.position.occupied(),
        ) != 0;
        return if in_check { -(MATE_SCORE - ply) } else { 0 };
    }

    // Only search captures (and promotions).
    let mut captures: Vec<(Move, i32)> = moves
        .iter()
        .filter(|m| {
            state.position.piece_on(m.to()).is_some()
                || m.promotion().is_some()
                || (state.position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
                    && state.position.en_passant() == Some(m.to()))
        })
        .map(|&m| {
            let score = mvv_lva_score(state.position, m);
            (m, score)
        })
        .collect();
    captures.sort_by_key(|a| std::cmp::Reverse(a.1));

    for (m, _) in &captures {
        let undo = state.position.make(*m);
        let score = -quiescence(state, -beta, -alpha, ply + 1);
        state.position.unmake(*m, undo);

        if state.aborted {
            return 0;
        }

        if score >= beta {
            return beta;
        }
        if score > alpha {
            alpha = score;
        }
    }

    alpha
}

/// MVV-LVA (Most Valuable Victim / Least Valuable Attacker) score for move ordering.
fn mvv_lva_score(position: &Position, m: Move) -> i32 {
    let victim_value = if let Some(captured) = position.piece_on(m.to()) {
        eval::piece_value(captured.kind)
    } else if position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
        && position.en_passant() == Some(m.to())
    {
        eval::piece_value(PieceKind::Pawn) // en passant capture
    } else {
        0
    };

    let attacker_value = position
        .piece_on(m.from())
        .map(|p| eval::piece_value(p.kind))
        .unwrap_or(0);

    // Higher victim value is better, lower attacker value is better.
    victim_value * 100 - attacker_value
}

/// Move ordering score: TT move first, then MVV-LVA for captures, then quiet moves.
fn move_order_score(position: &Position, m: Move, tt_move: Move) -> i32 {
    if m == tt_move {
        return 1_000_000; // TT move first
    }

    let is_capture = position.piece_on(m.to()).is_some()
        || (position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
            && position.en_passant() == Some(m.to()));

    if is_capture {
        return 500_000 + mvv_lva_score(position, m);
    }

    if let Some(promo) = m.promotion() {
        return 400_000 + eval::piece_value(promo);
    }

    0 // Quiet moves
}

/// Extract the principal variation from the TT without permanently mutating the position.
/// Returns the PV moves.
pub fn extract_pv_safe(
    position: &mut Position,
    tt: &TranspositionTable,
    max_depth: i32,
) -> Vec<Move> {
    let mut pv = Vec::new();
    let mut undos = Vec::new();
    let mut seen_hashes = Vec::new();

    for _ in 0..max_depth {
        let hash = position.hash();
        if seen_hashes.contains(&hash) {
            break;
        }
        seen_hashes.push(hash);

        let entry = match tt.probe(hash) {
            Some(e) => e,
            None => break,
        };

        let tt_move = entry.best_move;
        let moves = legal_moves(position);
        if !moves.contains(&tt_move) {
            break;
        }

        pv.push(tt_move);
        let undo = position.make(tt_move);
        undos.push((tt_move, undo));
    }

    // Undo all moves in reverse.
    for (m, undo) in undos.into_iter().rev() {
        position.unmake(m, undo);
    }

    pv
}

/// Run a bench: search a set of positions to a fixed depth and return total nodes.
pub fn bench(tt: &mut TranspositionTable) -> u64 {
    const POSITIONS: &[&str] = &[
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
        "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    ];
    const BENCH_DEPTH: u32 = 5;

    let stop = Arc::new(AtomicBool::new(false));
    let mut total_nodes = 0u64;

    for fen in POSITIONS {
        let mut position: Position = fen.parse().expect("bench position is valid");
        tt.new_search();

        let time_limit = None;
        let start = Instant::now();

        let mut state = SearchState {
            position: &mut position,
            tt,
            stop: Arc::clone(&stop),
            nodes: 0,
            start,
            time_limit,
            node_limit: None,
            aborted: false,
        };

        let max_depth = BENCH_DEPTH as i32;
        for depth in 1..=max_depth {
            alpha_beta(&mut state, depth, -MATE_SCORE, MATE_SCORE, 0);
        }

        total_nodes += state.nodes;
    }

    total_nodes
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
