//! The UCI protocol: commands in, replies out.

use crate::fen;
use crate::movegen::legal_moves;
use crate::nnue::Network;
use crate::perft::divide;
use crate::position::Position;
use crate::search::{self, Limits};
use crate::tt::TranspositionTable;
use std::io::{self, BufRead, Write};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::thread;

const NAME: &str = concat!("Tacktixs ", env!("CARGO_PKG_VERSION"));
const AUTHOR: &str = env!("CARGO_PKG_AUTHORS");

/// Upper bound for the Threads option.
const MAX_THREADS: u32 = 64;

/// UCI options stored by the engine.
struct Options {
    hash: u32,
    threads: u32,
    multi_pv: u32,
    eval_file: String,
}

impl Options {
    fn new() -> Options {
        Options {
            hash: 16,
            threads: 1,
            multi_pv: 1,
            eval_file: String::new(),
        }
    }
}

/// Messages sent from the search thread back to the UCI thread.
enum SearchMsg {
    Info(String),
    BestMove(String),
}

/// A running search, with the resources to reclaim when it finishes.
struct RunningSearch {
    handle: thread::JoinHandle<TranspositionTable>,
    rx: mpsc::Receiver<SearchMsg>,
}

/// Wait for a running search to finish, draining its output.
fn stop_search(
    running: &mut Option<RunningSearch>,
    stop: &AtomicBool,
    out: &mut impl Write,
) -> io::Result<Option<TranspositionTable>> {
    if let Some(search) = running.take() {
        stop.store(true, Ordering::Relaxed);
        // Drain info and bestmove messages.
        for msg in &search.rx {
            match msg {
                SearchMsg::Info(info) => writeln!(out, "{info}")?,
                SearchMsg::BestMove(bm) => writeln!(out, "{bm}")?,
            }
        }
        if let Ok(tt) = search.handle.join() {
            return Ok(Some(tt));
        }
    }
    Ok(None)
}

/// Answer commands until `quit` or the end of input.
pub fn run(mut input: impl BufRead, mut out: impl Write) -> io::Result<()> {
    let mut position = parse_position(&["startpos"]);
    let mut raw = Vec::new();
    let mut options = Options::new();
    let stop = Arc::new(AtomicBool::new(false));
    let mut running: Option<RunningSearch> = None;
    let mut tt: Option<TranspositionTable> = Some(TranspositionTable::new(options.hash as usize));
    let mut network: Option<Arc<Network>> = None;

    loop {
        raw.clear();
        if input.read_until(b'\n', &mut raw)? == 0 {
            let _ = stop_search(&mut running, &stop, &mut out)?;
            return Ok(());
        }
        let line = String::from_utf8_lossy(&raw);
        let words: Vec<&str> = line.split_whitespace().collect();
        match words.first().copied() {
            Some("uci") => {
                writeln!(out, "id name {NAME}")?;
                writeln!(out, "id author {AUTHOR}")?;
                writeln!(out, "option name Hash type spin default 16 min 1 max 1024")?;
                writeln!(
                    out,
                    "option name Threads type spin default 1 min 1 max {MAX_THREADS}"
                )?;
                writeln!(out, "option name MultiPV type spin default 1 min 1 max 500")?;
                writeln!(out, "option name EvalFile type string default <empty>")?;
                writeln!(out, "uciok")?;
            }
            Some("isready") => writeln!(out, "readyok")?,
            Some("setoption") => {
                // Ensure no search is running before changing options.
                if let Some(returned_tt) = stop_search(&mut running, &stop, &mut out)? {
                    tt = Some(returned_tt);
                }
                let old_hash = options.hash;
                let old_eval_file = options.eval_file.clone();
                parse_setoption(&words, &mut options);
                if options.eval_file != old_eval_file {
                    network = load_network(&options.eval_file, &mut out)?;
                }
                if options.hash != old_hash
                    && let Some(ref mut t) = tt
                {
                    t.resize(options.hash as usize);
                }
            }
            Some("ucinewgame") => {
                if let Some(returned_tt) = stop_search(&mut running, &stop, &mut out)? {
                    tt = Some(returned_tt);
                }
                position = parse_position(&["startpos"]);
                if let Some(ref mut t) = tt {
                    t.clear();
                }
            }
            Some("position") => {
                position = parse_position(&words[1..])
                    .map_err(|error| format!("invalid position: {error}"));
                if let Err(error) = &position {
                    writeln!(out, "info string {error}")?;
                }
            }
            Some("go") => {
                // Stop any previous search and reclaim TT.
                if let Some(returned_tt) = stop_search(&mut running, &stop, &mut out)? {
                    tt = Some(returned_tt);
                }

                if words.get(1).copied() == Some("perft") {
                    match (&words[2..], &mut position) {
                        (_, Err(error)) => writeln!(out, "info string {error}")?,
                        ([depth], Ok(position)) if let Ok(depth) = depth.parse() => {
                            go_perft(position, depth, &mut out)?;
                        }
                        _ => writeln!(out, "info string usage: go perft <depth>")?,
                    }
                } else {
                    match &position {
                        Err(error) => writeln!(out, "info string {error}")?,
                        Ok(pos) => {
                            let limits = parse_go_params(&words[1..]);
                            let limits_is_infinite = limits.infinite;
                            stop.store(false, Ordering::Relaxed);
                            let mut pos_clone = pos.clone();
                            let stop_clone = Arc::clone(&stop);

                            // Take the TT out for the search thread.
                            let search_tt = tt
                                .take()
                                .unwrap_or_else(|| TranspositionTable::new(options.hash as usize));

                            let multi_pv = options.multi_pv as usize;
                            let net_clone = network.clone();
                            let num_threads = options.threads as usize;
                            let (tx, rx) = mpsc::channel();

                            let handle = thread::Builder::new()
                                .stack_size(8 * 1024 * 1024)
                                .spawn(move || {
                                    let info_tx = tx.clone();
                                    let result = search::search(
                                        &mut pos_clone,
                                        &limits,
                                        stop_clone,
                                        &search_tt,
                                        &move |info: &str| {
                                            let _ = info_tx.send(SearchMsg::Info(info.to_owned()));
                                        },
                                        multi_pv,
                                        net_clone.as_deref(),
                                        num_threads,
                                    );
                                    let bestmove = match result.best_move {
                                        Some(m) => format!("bestmove {m}"),
                                        None => "bestmove 0000".to_owned(),
                                    };
                                    let _ = tx.send(SearchMsg::BestMove(bestmove));
                                    search_tt
                                })
                                .expect("spawn search thread");

                            if !limits_is_infinite {
                                // For non-infinite searches, wait for completion
                                // before returning to the command loop.
                                for msg in &rx {
                                    match msg {
                                        SearchMsg::Info(info) => writeln!(out, "{info}")?,
                                        SearchMsg::BestMove(bm) => {
                                            writeln!(out, "{bm}")?;
                                            break;
                                        }
                                    }
                                }
                                match handle.join() {
                                    Ok(returned_tt) => tt = Some(returned_tt),
                                    Err(_) => {
                                        tt = Some(TranspositionTable::new(options.hash as usize));
                                    }
                                }
                            } else {
                                running = Some(RunningSearch { handle, rx });
                            }
                        }
                    }
                }
            }
            Some("stop") => {
                if let Some(returned_tt) = stop_search(&mut running, &stop, &mut out)? {
                    tt = Some(returned_tt);
                }
            }
            Some("bench") => {
                if let Some(returned_tt) = stop_search(&mut running, &stop, &mut out)? {
                    tt = Some(returned_tt);
                }
                let bench_tt =
                    tt.get_or_insert_with(|| TranspositionTable::new(options.hash as usize));
                let total = search::bench(bench_tt);
                writeln!(out, "{total} nodes")?;
            }
            Some("eval") => match &position {
                Err(error) => writeln!(out, "info string eval unavailable: {error}")?,
                Ok(pos) => {
                    let cp = search::static_eval(pos, network.as_deref());
                    writeln!(out, "info string eval cp {cp}")?;
                }
            },
            Some("quit") => {
                let _ = stop_search(&mut running, &stop, &mut out)?;
                return Ok(());
            }
            _ => {}
        }
        out.flush()?;
    }
}

/// Load the network named by `EvalFile`; an empty path or a bad file falls back to the handcrafted evaluation.
fn load_network(path: &str, out: &mut impl Write) -> io::Result<Option<Arc<Network>>> {
    if path.is_empty() {
        return Ok(None);
    }
    match Network::load(std::path::Path::new(path)) {
        Ok(net) => {
            writeln!(out, "info string loaded network {path}")?;
            Ok(Some(Arc::new(net)))
        }
        Err(error) => {
            writeln!(out, "info string cannot load network: {error}")?;
            Ok(None)
        }
    }
}

/// Parse `setoption name <name> value <value>`.
fn parse_setoption(words: &[&str], options: &mut Options) {
    let name_pos = words.iter().position(|&w| w == "name");
    let value_pos = words.iter().position(|&w| w == "value");
    let (name, value) = match (name_pos, value_pos) {
        (Some(n), Some(v)) if n + 1 < v && v + 1 < words.len() => {
            let name = words[n + 1..v].join(" ");
            let value = words[v + 1..].join(" ");
            (name, value)
        }
        _ => return,
    };
    match name.as_str() {
        "Hash" => {
            if let Ok(v) = value.parse::<u32>() {
                options.hash = v.clamp(1, 1024);
            }
        }
        "Threads" => {
            if let Ok(v) = value.parse::<u32>() {
                options.threads = v.clamp(1, MAX_THREADS);
            }
        }
        "MultiPV" => {
            if let Ok(v) = value.parse::<u32>() {
                options.multi_pv = v.clamp(1, 500);
            }
        }
        "EvalFile" => {
            options.eval_file = if value == "<empty>" {
                String::new()
            } else {
                value
            };
        }
        _ => {}
    }
}

/// Parse the words after `go` into search limits.
fn parse_go_params(words: &[&str]) -> Limits {
    let mut limits = Limits::default();
    let mut i = 0;
    while i < words.len() {
        match words[i] {
            "wtime" => {
                i += 1;
                limits.wtime = words.get(i).and_then(|w| w.parse().ok());
            }
            "btime" => {
                i += 1;
                limits.btime = words.get(i).and_then(|w| w.parse().ok());
            }
            "winc" => {
                i += 1;
                limits.winc = words.get(i).and_then(|w| w.parse().ok());
            }
            "binc" => {
                i += 1;
                limits.binc = words.get(i).and_then(|w| w.parse().ok());
            }
            "movestogo" => {
                i += 1;
                limits.movestogo = words.get(i).and_then(|w| w.parse().ok());
            }
            "movetime" => {
                i += 1;
                limits.movetime = words.get(i).and_then(|w| w.parse().ok());
            }
            "depth" => {
                i += 1;
                limits.depth = words.get(i).and_then(|w| w.parse().ok());
            }
            "nodes" => {
                i += 1;
                limits.nodes = words.get(i).and_then(|w| w.parse().ok());
            }
            "infinite" => {
                limits.infinite = true;
            }
            _ => {}
        }
        i += 1;
    }
    limits
}

/// The position described by the words after `position`.
fn parse_position(setup: &[&str]) -> Result<Position, String> {
    let end = setup.iter().position(|&word| word == "moves");
    let (start, moves) = setup.split_at(end.unwrap_or(setup.len()));
    let mut position: Position = match start {
        ["startpos"] => fen::START.parse()?,
        ["fen", fields @ ..] => fields.join(" ").parse()?,
        _ => return Err("expected `startpos` or `fen <FEN>`".to_owned()),
    };
    for text in moves.iter().skip(1) {
        let m = *legal_moves(&position)
            .iter()
            .find(|m| m.to_string() == *text)
            .ok_or_else(|| format!("illegal move {text}"))?;
        position.make(m);
    }
    Ok(position)
}

fn go_perft(position: &mut Position, depth: u32, out: &mut impl Write) -> io::Result<()> {
    if depth == 0 {
        return writeln!(out, "Nodes searched: 1");
    }
    let mut total = 0;
    for (m, nodes) in divide(position, depth) {
        writeln!(out, "{m}: {nodes}")?;
        total += nodes;
    }
    writeln!(out, "\nNodes searched: {total}")
}
