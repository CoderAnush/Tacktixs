//! Network loading and NNUE-driven search, observed through the UCI process boundary.

#[allow(dead_code)]
mod common;

use common::run_engine_within;
use std::path::PathBuf;
use std::time::Duration;

const HIDDEN: usize = 8;
const SEARCH_LIMIT: Duration = Duration::from_secs(30);

/// A small valid network file: header, feature weights, biases, output weights, output bias.
fn network_bytes(hidden: usize) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(b"TACK");
    data.extend_from_slice(&1u32.to_le_bytes());
    data.extend_from_slice(&768u32.to_le_bytes());
    data.extend_from_slice(&(hidden as u32).to_le_bytes());
    for i in 0..hidden * 768 {
        data.extend_from_slice(&(((i * 7) % 41) as i16 - 20).to_le_bytes());
    }
    for i in 0..hidden {
        data.extend_from_slice(&(i as i16 - 3).to_le_bytes());
    }
    for i in 0..hidden * 2 {
        data.extend_from_slice(&(((i * 5) % 17) as i16 - 8).to_le_bytes());
    }
    data.extend_from_slice(&50i32.to_le_bytes());
    data
}

fn write_network(name: &str, bytes: &[u8]) -> PathBuf {
    let path =
        std::env::temp_dir().join(format!("tacktixs-test-{}-{name}.nnue", std::process::id()));
    std::fs::write(&path, bytes).expect("write test network");
    path
}

fn search_with_network(path: &str) -> Vec<String> {
    let input = format!(
        "uci\nsetoption name EvalFile value {path}\nisready\nposition startpos moves e2e4 e7e5\ngo depth 4\nquit\n"
    );
    run_engine_within(SEARCH_LIMIT, input.as_bytes()).lines
}

fn bestmove(lines: &[String]) -> &str {
    lines
        .iter()
        .find(|line| line.starts_with("bestmove "))
        .expect("engine should answer go with bestmove")
}

#[test]
fn the_engine_advertises_the_eval_file_option() {
    let lines = run_engine_within(SEARCH_LIMIT, b"uci\nquit\n").lines;
    assert!(
        lines
            .iter()
            .any(|l| l.starts_with("option name EvalFile type string"))
    );
}

#[test]
fn a_valid_network_is_loaded_and_the_engine_searches_with_it() {
    let path = write_network("valid", &network_bytes(HIDDEN));
    let lines = search_with_network(path.to_str().unwrap());
    std::fs::remove_file(&path).ok();

    assert!(
        lines
            .iter()
            .any(|l| l.starts_with("info string loaded network")),
        "{lines:?}"
    );
    assert!(
        lines.iter().any(|l| l.starts_with("info depth 4 ")),
        "{lines:?}"
    );
    assert_ne!(bestmove(&lines), "bestmove 0000");
}

#[test]
fn a_missing_network_is_reported_and_play_continues_with_the_handcrafted_evaluation() {
    let lines = search_with_network("C:/does/not/exist.nnue");

    assert!(
        lines
            .iter()
            .any(|l| l.starts_with("info string cannot load network")),
        "{lines:?}"
    );
    assert_ne!(bestmove(&lines), "bestmove 0000");
}

#[test]
fn a_truncated_or_wrongly_tagged_network_is_rejected() {
    let mut truncated = network_bytes(HIDDEN);
    truncated.truncate(truncated.len() / 2);
    let mut wrong_magic = network_bytes(HIDDEN);
    wrong_magic[0] = b'X';

    for (name, bytes) in [("truncated", truncated), ("magic", wrong_magic)] {
        let path = write_network(name, &bytes);
        let lines = search_with_network(path.to_str().unwrap());
        std::fs::remove_file(&path).ok();

        assert!(
            lines
                .iter()
                .any(|l| l.starts_with("info string cannot load network")),
            "{name}: {lines:?}"
        );
        assert_ne!(bestmove(&lines), "bestmove 0000", "{name}");
    }
}
