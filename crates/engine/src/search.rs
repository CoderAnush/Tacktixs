//! Search: iterative deepening alpha-beta with quiescence search,
//! transposition table, killer/history/countermove move ordering, SEE, and LMR.

use crate::eval::{self, MATE_SCORE, MATE_THRESHOLD};
use crate::movegen::legal_moves;
use crate::nnue::{Network, NnueState, collect_pieces};
use crate::position::Position;
use crate::tt::{Bound, TranspositionTable};
use crate::types::{Bitboard, Color, Move, PieceKind, Square, first_square};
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
    pub movestogo: Option<u64>,
    pub movetime: Option<u64>,
    pub depth: Option<u32>,
    pub nodes: Option<u64>,
    pub infinite: bool,
}

const MOVE_OVERHEAD_MS: u64 = 50;

/// Decide how long to think, in milliseconds.
fn allocated_time(limits: &Limits, side: Color) -> Option<Duration> {
    if limits.infinite {
        return None;
    }
    if let Some(ms) = limits.movetime {
        return Some(Duration::from_millis(ms.saturating_sub(MOVE_OVERHEAD_MS)));
    }
    let (time, inc) = match side {
        Color::White => (limits.wtime, limits.winc),
        Color::Black => (limits.btime, limits.binc),
    };
    if let Some(remaining) = time {
        let inc_ms = inc.unwrap_or(0);
        let usable = remaining.saturating_sub(MOVE_OVERHEAD_MS);
        let target = if let Some(mtg) = limits.movestogo {
            let moves = mtg.max(1);
            usable / moves + inc_ms * 3 / 4
        } else if inc_ms > 0 {
            usable / 20 + inc_ms * 3 / 4
        } else {
            usable / 30
        };
        let target = target.max(10).min(usable);
        return Some(Duration::from_millis(target));
    }
    None
}

/// The result of a search.
pub struct SearchResult {
    pub best_move: Option<Move>,
    /// Score of the last completed depth, in centipawns for the side to move (mate scores
    /// as in the search). Zero when the answer was forced and nothing was searched.
    pub score: i32,
}

/// Maximum search depth.
const MAX_DEPTH: i32 = 128;

/// A null/sentinel move used when no move is available.
const NULL_MOVE: Move = Move::new(Square::new(0, 0), Square::new(0, 0));

const HISTORY_MAX: i32 = 16384;

fn color_index(c: Color) -> usize {
    match c {
        Color::White => 0,
        Color::Black => 1,
    }
}

/// Mutable search state passed through the recursion.
struct SearchState<'a> {
    position: &'a mut Position,
    tt: &'a TranspositionTable,
    net: Option<&'a Network>,
    nnue: Vec<NnueState>,
    stop: Arc<AtomicBool>,
    nodes: u64,
    start: Instant,
    time_limit: Option<Duration>,
    node_limit: Option<u64>,
    aborted: bool,
    hash_history: Vec<u64>,
    killers: Vec<[Move; 2]>,
    history: Vec<Vec<Vec<i32>>>,
    countermove: Vec<Vec<Vec<Move>>>,
    root_excluded: Vec<Move>,
}

impl SearchState<'_> {
    fn should_stop(&mut self) -> bool {
        if self.aborted {
            return true;
        }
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

    fn update_killer(&mut self, ply: i32, m: Move) {
        let p = ply as usize;
        if p < self.killers.len() && self.killers[p][0] != m {
            self.killers[p][1] = self.killers[p][0];
            self.killers[p][0] = m;
        }
    }

    fn update_history(&mut self, stm: Color, m: Move, bonus: i32) {
        let ci = color_index(stm);
        let f = m.from().index();
        let t = m.to().index();
        self.history[ci][f][t] = (self.history[ci][f][t] + bonus).clamp(-HISTORY_MAX, HISTORY_MAX);
    }

    fn update_countermove(&mut self, stm: Color, prev_move: Move, m: Move) {
        if prev_move != NULL_MOVE {
            let ci = color_index(!stm);
            let f = prev_move.from().index();
            let t = prev_move.to().index();
            self.countermove[ci][f][t] = m;
        }
    }

    fn get_countermove(&self, stm: Color, prev_move: Move) -> Move {
        if prev_move == NULL_MOVE {
            return NULL_MOVE;
        }
        let ci = color_index(!stm);
        let f = prev_move.from().index();
        let t = prev_move.to().index();
        self.countermove[ci][f][t]
    }
}

impl SearchState<'_> {
    /// Static evaluation: the network when one is loaded, else the handcrafted terms.
    fn evaluate(&self) -> i32 {
        match (self.net, self.nnue.last()) {
            (Some(net), Some(acc)) => acc.evaluate(net, self.position.side_to_move()),
            _ => eval::evaluate(self.position),
        }
    }

    /// Derive the child accumulator for `m`. Call before `position.make(m)`.
    fn push_nnue(&mut self, m: Move) {
        if let (Some(net), Some(parent)) = (self.net, self.nnue.last()) {
            let mut child = parent.clone();
            child.apply_move(net, self.position, m);
            self.nnue.push(child);
        }
    }

    /// Drop the child accumulator. Call after `position.unmake`.
    fn pop_nnue(&mut self) {
        if self.net.is_some() {
            self.nnue.pop();
        }
    }
}

/// The static evaluation of `position` for the side to move, as search would see it at a leaf:
/// the network when one is given, otherwise the handcrafted terms.
pub fn static_eval(position: &Position, net: Option<&Network>) -> i32 {
    match net {
        Some(net) => {
            let mut accumulators = NnueState::new(net.hidden_size());
            accumulators.refresh(net, &collect_pieces(position));
            accumulators.evaluate(net, position.side_to_move())
        }
        None => eval::evaluate(position),
    }
}

fn new_search_state<'a>(
    position: &'a mut Position,
    tt: &'a TranspositionTable,
    net: Option<&'a Network>,
    stop: Arc<AtomicBool>,
    start: Instant,
    time_limit: Option<Duration>,
    node_limit: Option<u64>,
) -> SearchState<'a> {
    let nnue = match net {
        Some(n) => {
            let mut root = NnueState::new(n.hidden_size());
            root.refresh(n, &collect_pieces(position));
            vec![root]
        }
        None => Vec::new(),
    };
    SearchState {
        position,
        tt,
        net,
        nnue,
        stop,
        nodes: 0,
        start,
        time_limit,
        node_limit,
        aborted: false,
        hash_history: Vec::with_capacity(128),
        killers: vec![[NULL_MOVE; 2]; MAX_DEPTH as usize],
        history: vec![vec![vec![0i32; 64]; 64]; 2],
        countermove: vec![vec![vec![NULL_MOVE; 64]; 64]; 2],
        root_excluded: Vec::new(),
    }
}

/// A callback to emit UCI info lines.
type InfoCallback = dyn Fn(&str) + Send;

/// Run the search. `stop` is set by another thread to interrupt.
/// `info_fn` is called with UCI info strings to send to the GUI.
/// `multi_pv` is the number of principal variations to report (1 = normal).
#[allow(clippy::too_many_arguments)]
pub fn search(
    position: &mut Position,
    limits: &Limits,
    stop: Arc<AtomicBool>,
    tt: &TranspositionTable,
    info_fn: &InfoCallback,
    multi_pv: usize,
    net: Option<&Network>,
    num_threads: usize,
) -> SearchResult {
    let moves = legal_moves(position);
    if moves.is_empty() {
        return SearchResult {
            best_move: None,
            score: 0,
        };
    }

    if moves.len() == 1 {
        return SearchResult {
            best_move: Some(moves[0]),
            score: 0,
        };
    }

    let num_pvs = multi_pv.clamp(1, moves.len());
    let time_limit = allocated_time(limits, position.side_to_move());
    let start = Instant::now();
    let max_depth = limits.depth.unwrap_or(MAX_DEPTH as u32) as i32;

    tt.new_search();

    let root = Root {
        first_move: moves[0],
        num_pvs,
        max_depth,
        time_limit,
        node_limit: limits.nodes,
        start,
    };

    // Scoped threads let helpers borrow the shared table and network.
    std::thread::scope(|scope| {
        for id in 1..num_threads.max(1) {
            let mut helper_position = position.clone();
            let helper_stop = Arc::clone(&stop);
            let root = &root;
            std::thread::Builder::new()
                .stack_size(8 * 1024 * 1024)
                .spawn_scoped(scope, move || {
                    helper_search(&mut helper_position, tt, net, helper_stop, root, id);
                })
                .expect("spawn helper thread");
        }

        let result = main_search(position, tt, net, Arc::clone(&stop), &root, info_fn);
        // Helpers only exist to feed the table: release them as soon as the answer is known.
        stop.store(true, Ordering::Relaxed);
        result
    })
}

/// Parameters of one root search, shared by the main thread and its helpers.
struct Root {
    first_move: Move,
    num_pvs: usize,
    max_depth: i32,
    time_limit: Option<Duration>,
    node_limit: Option<u64>,
    start: Instant,
}

/// A Lazy SMP helper: iterative deepening with no output. Odd-numbered helpers search one ply
/// deeper than their iteration so the threads do not all walk the same tree.
fn helper_search(
    position: &mut Position,
    tt: &TranspositionTable,
    net: Option<&Network>,
    stop: Arc<AtomicBool>,
    root: &Root,
    thread_id: usize,
) {
    let mut state = new_search_state(position, tt, net, stop, root.start, root.time_limit, None);
    let skew = (thread_id % 2) as i32;
    for depth in 1..=root.max_depth {
        let depth = (depth + skew).min(root.max_depth);
        alpha_beta(
            &mut state,
            depth,
            -MATE_SCORE,
            MATE_SCORE,
            0,
            true,
            NULL_MOVE,
        );
        if state.aborted {
            break;
        }
    }
}

/// The main thread: iterative deepening with aspiration windows, MultiPV and info output.
fn main_search(
    position: &mut Position,
    tt: &TranspositionTable,
    net: Option<&Network>,
    stop: Arc<AtomicBool>,
    root: &Root,
    info_fn: &InfoCallback,
) -> SearchResult {
    let Root {
        first_move,
        num_pvs,
        max_depth,
        time_limit,
        node_limit,
        start,
    } = *root;
    let mut state = new_search_state(position, tt, net, stop, start, time_limit, node_limit);

    let mut best_move = first_move;
    let mut reported_score = 0;
    let mut prev_scores = vec![0i32; num_pvs];

    'depth: for depth in 1..=max_depth {
        let mut excluded: Vec<Move> = Vec::new();
        let mut depth_aborted = false;

        #[allow(clippy::needless_range_loop)]
        for pv_idx in 0..num_pvs {
            state.root_excluded = excluded.clone();

            let prev_score = prev_scores[pv_idx];
            let score = if depth <= 3 || pv_idx > 0 {
                alpha_beta(
                    &mut state,
                    depth,
                    -MATE_SCORE,
                    MATE_SCORE,
                    0,
                    true,
                    NULL_MOVE,
                )
            } else {
                let mut window = 25i32;
                let mut a = prev_score - window;
                let mut b = prev_score + window;
                let mut s;
                loop {
                    s = alpha_beta(&mut state, depth, a, b, 0, true, NULL_MOVE);
                    if state.aborted {
                        break;
                    }
                    if s <= a {
                        a = (a - window).max(-MATE_SCORE);
                        window *= 2;
                    } else if s >= b {
                        b = (b + window).min(MATE_SCORE);
                        window *= 2;
                    } else {
                        break;
                    }
                    if window > 1000 {
                        a = -MATE_SCORE;
                        b = MATE_SCORE;
                    }
                }
                s
            };

            if state.aborted && depth > 1 {
                depth_aborted = true;
                break;
            }

            prev_scores[pv_idx] = score;
            if pv_idx == 0 {
                reported_score = score;
            }

            let pv = extract_pv_safe(state.position, state.tt, depth);

            if pv_idx == 0 && !pv.is_empty() {
                best_move = pv[0];
            }

            if !pv.is_empty() {
                excluded.push(pv[0]);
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
            let multipv_str = if num_pvs > 1 {
                format!(" multipv {}", pv_idx + 1)
            } else {
                String::new()
            };
            let info = format!(
                "info depth {depth}{multipv_str} {score_str} nodes {} nps {nps} time {elapsed_ms} pv{pv_str}",
                state.nodes,
            );
            info_fn(&info);

            if state.aborted {
                depth_aborted = true;
                break;
            }
        }

        if depth_aborted {
            break;
        }

        if prev_scores[0].abs() > MATE_THRESHOLD {
            break;
        }

        if let Some(limit) = time_limit
            && state.start.elapsed() >= limit / 2
        {
            break 'depth;
        }
    }

    SearchResult {
        best_move: Some(best_move),
        score: reported_score,
    }
}

/// Alpha-beta search (negamax framework).
fn alpha_beta(
    state: &mut SearchState,
    depth: i32,
    mut alpha: i32,
    beta: i32,
    ply: i32,
    allow_null: bool,
    prev_move: Move,
) -> i32 {
    if state.should_stop() {
        return 0;
    }

    if depth <= 0 {
        return quiescence(state, alpha, beta, ply);
    }

    state.nodes += 1;
    let hash = state.position.hash();
    let is_root = ply == 0;

    if !is_root && state.hash_history.contains(&hash) {
        return 0;
    }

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

    let stm = state.position.side_to_move();
    let king_sq = state.position.king(stm);
    let in_check = state
        .position
        .attackers(!stm, king_sq, state.position.occupied())
        != 0;

    const NULL_R: i32 = 3;
    if allow_null
        && !is_root
        && !in_check
        && depth > NULL_R
        && !is_pawn_endgame(state.position, stm)
    {
        state.hash_history.push(hash);
        let null_undo = state.position.make_null_move();
        let null_score = -alpha_beta(
            state,
            depth - 1 - NULL_R,
            -beta,
            -beta + 1,
            ply + 1,
            false,
            NULL_MOVE,
        );
        state.position.unmake_null_move(null_undo);
        state.hash_history.pop();

        if state.aborted {
            return 0;
        }

        if null_score >= beta {
            return beta;
        }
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

    let ply_usize = ply as usize;
    let killers_at_ply = if ply_usize < MAX_DEPTH as usize {
        state.killers[ply_usize]
    } else {
        [NULL_MOVE; 2]
    };
    let cm = state.get_countermove(stm, prev_move);
    let ci = color_index(stm);

    let mut scored_moves: Vec<(Move, i32)> = moves
        .iter()
        .filter(|&&m| !is_root || !state.root_excluded.contains(&m))
        .map(|&m| {
            let score = move_order_score(
                state.position,
                m,
                tt_move,
                &killers_at_ply,
                &state.history,
                cm,
                ci,
            );
            (m, score)
        })
        .collect();
    if scored_moves.is_empty() {
        return alpha;
    }
    scored_moves.sort_by_key(|a| std::cmp::Reverse(a.1));

    let mut best_move = scored_moves[0].0;
    let mut best_score = -MATE_SCORE;
    let mut bound = Bound::Upper;
    let mut quiets_tried: Vec<Move> = Vec::new();

    for (i, &(m, _)) in scored_moves.iter().enumerate() {
        let is_capture = is_capture_move(state.position, m);
        let is_promo = m.promotion().is_some();

        state.hash_history.push(hash);
        state.push_nnue(m);
        let undo = state.position.make(m);

        // LMR: reduce depth for late quiet moves
        let reduction = if i >= 4 && !is_capture && !is_promo && !in_check && depth >= 3 {
            lmr_reduction(depth, i)
        } else {
            0
        };

        let score = if i == 0 {
            -alpha_beta(state, depth - 1, -beta, -alpha, ply + 1, true, m)
        } else {
            let reduced_depth = if reduction > 0 {
                (depth - 1 - reduction).max(1)
            } else {
                depth - 1
            };
            let zw = -alpha_beta(state, reduced_depth, -alpha - 1, -alpha, ply + 1, true, m);
            if zw > alpha && !state.aborted {
                if reduction > 0 {
                    // Re-search at full depth with null window
                    let full_zw =
                        -alpha_beta(state, depth - 1, -alpha - 1, -alpha, ply + 1, true, m);
                    if full_zw > alpha && full_zw < beta && !state.aborted {
                        -alpha_beta(state, depth - 1, -beta, -alpha, ply + 1, true, m)
                    } else {
                        full_zw
                    }
                } else if zw < beta {
                    -alpha_beta(state, depth - 1, -beta, -alpha, ply + 1, true, m)
                } else {
                    zw
                }
            } else {
                zw
            }
        };

        state.position.unmake(m, undo);
        state.pop_nnue();
        state.hash_history.pop();

        if state.aborted {
            return 0;
        }

        if !is_capture && !is_promo {
            quiets_tried.push(m);
        }

        if score > best_score {
            best_score = score;
            best_move = m;

            if score > alpha {
                alpha = score;
                bound = Bound::Exact;

                if score >= beta {
                    state.tt.store(hash, m, beta, depth, Bound::Lower);

                    // Update move ordering heuristics for quiet moves
                    if !is_capture && !is_promo {
                        state.update_killer(ply, m);
                        let bonus = depth * depth;
                        state.update_history(stm, m, bonus);
                        state.update_countermove(stm, prev_move, m);
                        // Penalize quiets that didn't cause cutoff
                        for &q in &quiets_tried {
                            if q != m {
                                state.update_history(stm, q, -bonus);
                            }
                        }
                    }

                    return beta;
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

    if ply >= MAX_DEPTH - 1 {
        return state.evaluate();
    }

    state.nodes += 1;

    let stand_pat = state.evaluate();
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

    let mut captures: Vec<(Move, i32)> = moves
        .iter()
        .filter(|m| {
            state.position.piece_on(m.to()).is_some()
                || m.promotion().is_some()
                || (state.position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
                    && state.position.en_passant() == Some(m.to()))
        })
        .filter(|&&m| see(state.position, m) >= 0)
        .map(|&m| {
            let score = mvv_lva_score(state.position, m);
            (m, score)
        })
        .collect();
    captures.sort_by_key(|a| std::cmp::Reverse(a.1));

    for (m, _) in &captures {
        state.push_nnue(*m);
        let undo = state.position.make(*m);
        let score = -quiescence(state, -beta, -alpha, ply + 1);
        state.position.unmake(*m, undo);
        state.pop_nnue();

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

// --- SEE (Static Exchange Evaluation) ---

fn see_value(kind: PieceKind) -> i32 {
    match kind {
        PieceKind::Pawn => 100,
        PieceKind::Knight => 320,
        PieceKind::Bishop => 330,
        PieceKind::Rook => 500,
        PieceKind::Queen => 900,
        PieceKind::King => 20000,
    }
}

fn least_valuable_attacker(
    position: &Position,
    attackers: Bitboard,
    color: Color,
) -> Option<(Square, PieceKind)> {
    for kind in [
        PieceKind::Pawn,
        PieceKind::Knight,
        PieceKind::Bishop,
        PieceKind::Rook,
        PieceKind::Queen,
        PieceKind::King,
    ] {
        let pieces = position.pieces(color, kind) & attackers;
        if pieces != 0 {
            let sq = first_square(pieces);
            return Some((sq, kind));
        }
    }
    None
}

fn see(position: &Position, m: Move) -> i32 {
    let target = m.to();

    // En passant: pawn captures pawn, always SEE >= 0
    let is_ep = position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
        && position.en_passant() == Some(target)
        && position.piece_on(target).is_none();
    if is_ep {
        return see_value(PieceKind::Pawn);
    }

    let mut gain = [0i32; 32];
    let mut depth = 0usize;

    gain[0] = position
        .piece_on(target)
        .map(|p| see_value(p.kind))
        .unwrap_or(0);

    // Handle promotion: add the value gained
    if let Some(promo) = m.promotion() {
        gain[0] += see_value(promo) - see_value(PieceKind::Pawn);
    }

    let mut attacker_kind = match position.piece_on(m.from()) {
        Some(p) => p.kind,
        None => return 0,
    };
    let mut occ = position.occupied() ^ m.from().bit();
    let mut stm = !position.side_to_move();

    loop {
        depth += 1;
        if depth >= 32 {
            break;
        }
        gain[depth] = see_value(attacker_kind) - gain[depth - 1];

        // Stand-pat pruning: if even capturing doesn't help
        if (-gain[depth]).max(gain[depth - 1]) < 0 {
            break;
        }

        let attackers_bb = position.attackers(stm, target, occ) & occ;
        if attackers_bb == 0 {
            break;
        }

        let (sq, kind) = match least_valuable_attacker(position, attackers_bb, stm) {
            Some(v) => v,
            None => break,
        };
        attacker_kind = kind;
        occ ^= sq.bit();
        stm = !stm;
    }

    while depth > 1 {
        depth -= 1;
        gain[depth - 1] = -((-gain[depth - 1]).max(gain[depth]));
    }

    gain[0]
}

// --- Move ordering ---

fn is_capture_move(position: &Position, m: Move) -> bool {
    position.piece_on(m.to()).is_some()
        || (position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
            && position.en_passant() == Some(m.to()))
}

/// MVV-LVA (Most Valuable Victim / Least Valuable Attacker) score.
fn mvv_lva_score(position: &Position, m: Move) -> i32 {
    let victim_value = if let Some(captured) = position.piece_on(m.to()) {
        eval::piece_value(captured.kind)
    } else if position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
        && position.en_passant() == Some(m.to())
    {
        eval::piece_value(PieceKind::Pawn)
    } else {
        0
    };

    let attacker_value = position
        .piece_on(m.from())
        .map(|p| eval::piece_value(p.kind))
        .unwrap_or(0);

    victim_value * 100 - attacker_value
}

fn is_pawn_endgame(position: &Position, color: Color) -> bool {
    let non_pawn_non_king = position.all_of(color)
        & !position.pieces(color, PieceKind::King)
        & !position.pieces(color, PieceKind::Pawn);
    non_pawn_non_king == 0
}

fn move_order_score(
    position: &Position,
    m: Move,
    tt_move: Move,
    killers: &[Move; 2],
    history: &[Vec<Vec<i32>>],
    countermove: Move,
    color_idx: usize,
) -> i32 {
    if m == tt_move {
        return 1_000_000;
    }

    let is_capture = is_capture_move(position, m);

    if is_capture {
        let see_val = see(position, m);
        return if see_val >= 0 {
            500_000 + mvv_lva_score(position, m)
        } else {
            -100_000 + mvv_lva_score(position, m)
        };
    }

    if let Some(promo) = m.promotion() {
        return 400_000 + eval::piece_value(promo);
    }

    // Killer moves
    if m == killers[0] {
        return 200_000;
    }
    if m == killers[1] {
        return 190_000;
    }

    // Countermove
    if m == countermove {
        return 180_000;
    }

    // History heuristic
    history[color_idx][m.from().index()][m.to().index()]
}

fn lmr_reduction(depth: i32, move_index: usize) -> i32 {
    let d = depth as f64;
    let m = move_index as f64;
    let r = (d.ln() * m.ln() / 2.0) as i32;
    r.max(1).min(depth - 2)
}

/// Extract the principal variation from the TT.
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

    for (m, undo) in undos.into_iter().rev() {
        position.unmake(m, undo);
    }

    pv
}

/// Run a bench: search a set of positions to a fixed depth and return total nodes.
/// Always single-threaded, so the node count is reproducible.
pub fn bench(tt: &TranspositionTable) -> u64 {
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

        let start = Instant::now();

        let mut state = new_search_state(
            &mut position,
            tt,
            None,
            Arc::clone(&stop),
            start,
            None,
            None,
        );

        let max_depth = BENCH_DEPTH as i32;
        for depth in 1..=max_depth {
            alpha_beta(
                &mut state,
                depth,
                -MATE_SCORE,
                MATE_SCORE,
                0,
                true,
                NULL_MOVE,
            );
        }

        total_nodes += state.nodes;
    }

    total_nodes
}
