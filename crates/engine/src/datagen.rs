//! Self-play data generation: `tacktixs datagen --out DIR [options]`.
//!
//! The engine plays itself at a fixed number of nodes per move and writes the quiet positions it
//! saw as `FEN | white-relative centipawns | white-relative result`, the text format
//! `bullet-utils convert --from text` reads. Games start from a few random plies, so repeated
//! runs do not replay the same lines.
//!
//! Work is split into chunks of `--chunk-games` games. Each chunk is written to a temporary file
//! and renamed when complete, so a chunk file either exists whole or not at all. On restart
//! finished chunks are skipped and unfinished ones are replayed from their own seed, which makes
//! the output depend only on `--seed`, not on how the run was interrupted or how many threads
//! played it.

use crate::eval::MATE_THRESHOLD;
use crate::fen;
use crate::movegen::legal_moves;
use crate::nnue::Network;
use crate::position::Position;
use crate::search::{self, Limits};
use crate::tt::TranspositionTable;
use crate::types::{Move, PieceKind};
use std::fmt::Write as _;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

/// Positions scored beyond this are not useful training targets (and the data format drops
/// forced mates), so they are not written.
const MAX_RECORDED_SCORE: i32 = 3000;
/// A game is a win once one side has been this far ahead for `ADJUDICATE_PLIES` plies running.
const ADJUDICATE_WIN: i32 = 1500;
const ADJUDICATE_PLIES: u32 = 4;
/// Games this long are drawn.
const MAX_GAME_PLIES: u32 = 400;
/// Random opening moves are kept only if the search finds the position about level.
const MAX_OPENING_SCORE: i32 = 500;

struct Config {
    out: PathBuf,
    games: usize,
    chunk_games: usize,
    nodes: u64,
    threads: usize,
    seed: u64,
    net: Option<PathBuf>,
    random_plies: u32,
    hash_mb: usize,
}

/// Run the `datagen` subcommand. `args` are the words after `datagen`.
pub fn run(args: &[String], out: &mut impl Write) -> Result<(), String> {
    let config = parse_args(args)?;
    let net = match &config.net {
        Some(path) => Some(Arc::new(Network::load(path)?)),
        None => None,
    };
    fs::create_dir_all(&config.out)
        .map_err(|e| format!("cannot create {}: {e}", config.out.display()))?;

    let total_chunks = config.games.div_ceil(config.chunk_games);
    let (finished, pending) = scan_chunks(&config.out, total_chunks)?;
    writeln!(
        out,
        "{finished} chunks already finished, {} to play",
        pending.len()
    )
    .map_err(|e| e.to_string())?;

    let next = AtomicUsize::new(0);
    let reports = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        for _ in 0..config.threads.min(pending.len()).max(1) {
            let (config, pending, next, reports) = (&config, &pending, &next, &reports);
            let net = net.as_deref();
            std::thread::Builder::new()
                .stack_size(8 * 1024 * 1024)
                .spawn_scoped(scope, move || {
                    let mut tt = TranspositionTable::new(config.hash_mb);
                    while let Some(&chunk) = pending.get(next.fetch_add(1, Ordering::Relaxed)) {
                        let report = play_chunk(config, chunk, net, &mut tt);
                        reports.lock().unwrap().push(report);
                    }
                })
                .expect("spawn datagen worker");
        }
    });

    let mut reports = reports.into_inner().unwrap();
    reports.sort_by_key(|r| r.as_ref().map_or(0, |(chunk, ..)| *chunk));
    for report in reports {
        let (chunk, games, positions) = report?;
        writeln!(out, "chunk {chunk}: {games} games, {positions} positions")
            .map_err(|e| e.to_string())?;
    }
    writeln!(out, "datagen finished").map_err(|e| e.to_string())
}

fn parse_args(args: &[String]) -> Result<Config, String> {
    let mut config = Config {
        out: PathBuf::new(),
        games: 1000,
        chunk_games: 100,
        nodes: 5000,
        threads: 1,
        seed: 1,
        net: None,
        random_plies: 8,
        hash_mb: 16,
    };
    let mut have_out = false;
    let mut words = args.iter();
    while let Some(flag) = words.next() {
        let value = words
            .next()
            .ok_or_else(|| format!("{flag} needs a value"))?;
        let number = |what: &str| -> Result<u64, String> {
            value
                .parse()
                .map_err(|_| format!("{what} must be a number, got `{value}`"))
        };
        match flag.as_str() {
            "--out" => {
                config.out = PathBuf::from(value);
                have_out = true;
            }
            "--games" => config.games = number("--games")? as usize,
            "--chunk-games" => config.chunk_games = number("--chunk-games")?.max(1) as usize,
            "--nodes" => config.nodes = number("--nodes")?.max(1),
            "--threads" => config.threads = number("--threads")?.max(1) as usize,
            "--seed" => config.seed = number("--seed")?,
            "--net" => config.net = Some(PathBuf::from(value)),
            "--random-plies" => config.random_plies = number("--random-plies")? as u32,
            "--hash" => config.hash_mb = number("--hash")?.max(1) as usize,
            other => return Err(format!("unknown option {other}")),
        }
    }
    if !have_out {
        return Err("usage: tacktixs datagen --out DIR [--games N] [--chunk-games N] [--nodes N] [--threads N] [--seed N] [--net FILE] [--random-plies N] [--hash MB]".to_owned());
    }
    Ok(config)
}

fn chunk_path(dir: &Path, chunk: usize) -> PathBuf {
    dir.join(format!("chunk-{chunk:06}.txt"))
}

/// Count finished chunks, list the ones still to play, and delete leftovers of interrupted
/// writes.
fn scan_chunks(dir: &Path, total: usize) -> Result<(usize, Vec<usize>), String> {
    let entries = fs::read_dir(dir).map_err(|e| format!("cannot read {}: {e}", dir.display()))?;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().is_some_and(|e| e == "tmp") {
            let _ = fs::remove_file(path);
        }
    }
    let pending: Vec<usize> = (0..total)
        .filter(|&chunk| !chunk_path(dir, chunk).exists())
        .collect();
    Ok((total - pending.len(), pending))
}

type ChunkReport = Result<(usize, usize, usize), String>;

/// Play one chunk's games and write its file. Returns (chunk, games, positions).
fn play_chunk(
    config: &Config,
    chunk: usize,
    net: Option<&Network>,
    tt: &mut TranspositionTable,
) -> ChunkReport {
    let mut rng = Rng::new(config.seed ^ (chunk as u64 + 1).wrapping_mul(0x9E37_79B9_7F4A_7C15));
    let mut text = String::new();
    let mut positions = 0;
    for _ in 0..config.chunk_games {
        tt.clear();
        positions += play_game(config, &mut rng, net, &mut *tt, &mut text);
    }
    let path = chunk_path(&config.out, chunk);
    let temporary = path.with_extension("txt.tmp");
    fs::write(&temporary, text)
        .map_err(|e| format!("cannot write {}: {e}", temporary.display()))?;
    fs::rename(&temporary, &path).map_err(|e| format!("cannot finish {}: {e}", path.display()))?;
    Ok((chunk, config.chunk_games, positions))
}

/// Play one game and append its recorded positions to `text`. Returns how many were recorded.
fn play_game(
    config: &Config,
    rng: &mut Rng,
    net: Option<&Network>,
    tt: &mut TranspositionTable,
    text: &mut String,
) -> usize {
    let mut position = random_opening(config, rng, net, &mut *tt);
    let mut history = vec![position.hash()];
    let mut recorded: Vec<(String, i32)> = Vec::new();
    let mut ahead = 0i32; // consecutive plies the same side was far ahead; sign says which
    let mut white_result = 0.5;

    for _ in 0..MAX_GAME_PLIES {
        let moves = legal_moves(&position);
        if moves.is_empty() {
            if in_check(&position) {
                white_result = if position.side_to_move() == crate::types::Color::White {
                    0.0
                } else {
                    1.0
                };
            }
            break;
        }
        if position.halfmove_clock >= 100
            || insufficient_material(&position)
            || history.iter().filter(|&&h| h == position.hash()).count() >= 3
        {
            break;
        }

        let limits = Limits {
            nodes: Some(config.nodes),
            ..Limits::default()
        };
        let stop = Arc::new(AtomicBool::new(false));
        let result = search::search(&mut position, &limits, stop, tt, &|_| {}, 1, net, 1);
        let Some(best) = result.best_move else { break };
        let white_score = if position.side_to_move() == crate::types::Color::White {
            result.score
        } else {
            -result.score
        };

        if moves.len() > 1
            && result.score.abs() < MAX_RECORDED_SCORE.min(MATE_THRESHOLD)
            && !in_check(&position)
            && !is_noisy(&position, best)
        {
            recorded.push((position.to_string(), white_score));
        }

        ahead = if white_score >= ADJUDICATE_WIN {
            ahead.max(0) + 1
        } else if white_score <= -ADJUDICATE_WIN {
            ahead.min(0) - 1
        } else {
            0
        };
        if ahead.unsigned_abs() >= ADJUDICATE_PLIES {
            white_result = if ahead > 0 { 1.0 } else { 0.0 };
            break;
        }

        position.make(best);
        history.push(position.hash());
    }

    for (fen, score) in &recorded {
        let _ = writeln!(text, "{fen} | {score} | {white_result:?}");
    }
    recorded.len()
}

/// A start position reached by random moves that the search considers roughly level.
fn random_opening(
    config: &Config,
    rng: &mut Rng,
    net: Option<&Network>,
    tt: &mut TranspositionTable,
) -> Position {
    for _ in 0..20 {
        let mut position: Position = fen::START.parse().expect("start position");
        let mut ok = true;
        for _ in 0..config.random_plies {
            let moves = legal_moves(&position);
            if moves.is_empty() {
                ok = false;
                break;
            }
            let m = moves[rng.below(moves.len())];
            position.make(m);
        }
        if !ok || legal_moves(&position).is_empty() {
            continue;
        }
        let limits = Limits {
            nodes: Some(config.nodes),
            ..Limits::default()
        };
        let stop = Arc::new(AtomicBool::new(false));
        let mut probe = position.clone();
        let result = search::search(&mut probe, &limits, stop, tt, &|_| {}, 1, net, 1);
        tt.clear();
        if result.score.abs() <= MAX_OPENING_SCORE {
            return position;
        }
    }
    fen::START.parse().expect("start position")
}

fn in_check(position: &Position) -> bool {
    let stm = position.side_to_move();
    position.attackers(!stm, position.king(stm), position.occupied()) != 0
}

/// Captures and promotions: positions whose best move changes material are not quiet, so their
/// static evaluation is not what the search score describes.
fn is_noisy(position: &Position, m: Move) -> bool {
    m.promotion().is_some()
        || position.piece_on(m.to()).is_some()
        || (position.piece_on(m.from()).map(|p| p.kind) == Some(PieceKind::Pawn)
            && position.en_passant() == Some(m.to()))
}

/// Neither side can force mate: bare kings, or a king and one minor piece against a king.
fn insufficient_material(position: &Position) -> bool {
    use crate::types::Color::{Black, White};
    let count = |kind| {
        position.pieces(White, kind).count_ones() + position.pieces(Black, kind).count_ones()
    };
    if count(PieceKind::Pawn) + count(PieceKind::Rook) + count(PieceKind::Queen) > 0 {
        return false;
    }
    count(PieceKind::Knight) + count(PieceKind::Bishop) <= 1
}

/// SplitMix64: small, fast and good enough to pick random opening moves.
struct Rng(u64);

impl Rng {
    fn new(seed: u64) -> Rng {
        Rng(seed)
    }

    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn below(&mut self, bound: usize) -> usize {
        (self.next() % bound as u64) as usize
    }
}
