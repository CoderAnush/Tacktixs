//! Multithreaded search (Lazy SMP), observed through the UCI process boundary.

#[allow(dead_code)]
mod common;

use common::run_engine_within;
use std::time::Duration;

const LIMIT: Duration = Duration::from_secs(60);

fn go(threads: u32, position: &str, go_command: &str) -> Vec<String> {
    let input = format!(
        "setoption name Threads value {threads}\nisready\nposition {position}\n{go_command}\nquit\n"
    );
    run_engine_within(LIMIT, input.as_bytes()).lines
}

fn bestmove(lines: &[String]) -> &str {
    lines
        .iter()
        .find_map(|line| line.strip_prefix("bestmove "))
        .expect("engine should answer go with bestmove")
}

#[test]
fn the_engine_offers_more_than_one_thread() {
    let lines = run_engine_within(LIMIT, b"uci\nquit\n").lines;
    let option = lines
        .iter()
        .find(|l| l.starts_with("option name Threads "))
        .expect("Threads option");
    let max: u32 = option
        .rsplit(' ')
        .next()
        .and_then(|n| n.parse().ok())
        .expect("max value");
    assert!(max >= 8, "{option}");
}

#[test]
fn a_forced_mate_is_still_found_with_several_threads() {
    for threads in [2, 4, 8] {
        let lines = go(
            threads,
            "fen 6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
            "go depth 6",
        );
        assert_eq!(bestmove(&lines), "a1a8", "{threads} threads: {lines:?}");
    }
}

#[test]
fn a_depth_limited_search_finishes_with_every_thread_count() {
    for threads in [1, 2, 4, 8] {
        let lines = go(threads, "startpos moves e2e4 e7e5 g1f3", "go depth 7");
        assert!(
            lines.iter().any(|l| l.starts_with("info depth 7 ")),
            "{threads} threads: {lines:?}"
        );
        assert_ne!(bestmove(&lines), "0000", "{threads} threads");
    }
}

#[test]
fn a_timed_search_with_many_threads_returns_a_move_in_time() {
    let started = std::time::Instant::now();
    let lines = go(8, "startpos", "go movetime 500");
    assert!(
        started.elapsed() < Duration::from_secs(5),
        "took {:?}",
        started.elapsed()
    );
    assert_ne!(bestmove(&lines), "0000");
}

#[test]
fn a_stopped_infinite_search_with_threads_still_answers() {
    let input =
        "setoption name Threads value 4\nisready\nposition startpos\ngo infinite\nstop\nquit\n";
    let lines = run_engine_within(LIMIT, input.as_bytes()).lines;
    assert_ne!(bestmove(&lines), "0000");
}
