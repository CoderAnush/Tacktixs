//! Network loading and NNUE-driven search, observed through the UCI process boundary.

#[allow(dead_code)]
mod common;

use common::run_engine_within;
use std::path::PathBuf;
use std::time::Duration;

const HIDDEN: usize = 8;
const SEARCH_LIMIT: Duration = Duration::from_secs(30);

const CRELU: u32 = 0;
const SCRELU: u32 = 1;

/// The 24-byte header: magic, version, input size, hidden size, output buckets, activation.
fn header(version: u32, hidden: usize, buckets: u32, activation: u32) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(b"TACK");
    data.extend_from_slice(&version.to_le_bytes());
    data.extend_from_slice(&768u32.to_le_bytes());
    data.extend_from_slice(&(hidden as u32).to_le_bytes());
    data.extend_from_slice(&buckets.to_le_bytes());
    data.extend_from_slice(&activation.to_le_bytes());
    data
}

/// A network whose feature weights are all zero, so every hidden unit sits at `unit_bias`
/// whatever is on the board; the output depends only on the output layer.
fn constant_network(
    hidden: usize,
    activation: u32,
    unit_bias: i16,
    output_weight: i16,
    output_biases: &[i16],
) -> Vec<u8> {
    let mut data = header(3, hidden, output_biases.len() as u32, activation);
    data.resize(data.len() + hidden * 768 * 2, 0);
    for _ in 0..hidden {
        data.extend_from_slice(&unit_bias.to_le_bytes());
    }
    for _ in 0..hidden * 2 * output_biases.len() {
        data.extend_from_slice(&output_weight.to_le_bytes());
    }
    for bias in output_biases {
        data.extend_from_slice(&bias.to_le_bytes());
    }
    data
}

/// A small valid network file: header, feature weights, biases, output weights, output bias.
fn network_bytes(hidden: usize) -> Vec<u8> {
    let mut data = header(3, hidden, 1, SCRELU);
    for i in 0..hidden * 768 {
        data.extend_from_slice(&(((i * 7) % 41) as i16 - 20).to_le_bytes());
    }
    for i in 0..hidden {
        data.extend_from_slice(&(i as i16 - 3).to_le_bytes());
    }
    for i in 0..hidden * 2 {
        data.extend_from_slice(&(((i * 5) % 17) as i16 - 8).to_le_bytes());
    }
    data.extend_from_slice(&50i16.to_le_bytes());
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

fn eval_line(extra: &str, position: &str) -> String {
    let input = format!("{extra}position {position}\neval\nquit\n");
    let lines = run_engine_within(SEARCH_LIMIT, input.as_bytes()).lines;
    lines
        .into_iter()
        .find(|l| l.starts_with("info string eval cp "))
        .expect("eval should print `info string eval cp <n>`")
}

fn eval_cp(extra: &str, position: &str) -> i32 {
    eval_line(extra, position)
        .rsplit(' ')
        .next()
        .and_then(|n| n.parse().ok())
        .expect("a number")
}

#[test]
fn eval_reports_the_static_score_from_the_side_to_moves_point_of_view() {
    // White is a queen up; the same position with Black to move is the mirror image.
    let white_to_move = eval_cp("", "fen 4k3/8/8/8/8/8/8/3QK3 w - - 0 1");
    let black_to_move = eval_cp("", "fen 4k3/8/8/8/8/8/8/3QK3 b - - 0 1");
    assert!(white_to_move > 500, "{white_to_move}");
    assert!(black_to_move < -500, "{black_to_move}");
}

#[test]
fn eval_uses_the_loaded_network_instead_of_the_handcrafted_terms() {
    let position = "startpos moves e2e4";
    let handcrafted = eval_cp("", position);
    let path = write_network("eval", &network_bytes(HIDDEN));
    let with_network = eval_cp(
        &format!("setoption name EvalFile value {}\n", path.to_str().unwrap()),
        position,
    );
    std::fs::remove_file(&path).ok();
    assert_ne!(handcrafted, with_network);
}

fn eval_with_network(name: &str, bytes: &[u8], position: &str) -> i32 {
    let path = write_network(name, bytes);
    let cp = eval_cp(
        &format!("setoption name EvalFile value {}\n", path.to_str().unwrap()),
        position,
    );
    std::fs::remove_file(&path).ok();
    cp
}

#[test]
fn the_output_bucket_follows_the_number_of_pieces_on_the_board() {
    // No weights at all, so the evaluation is just the bucket's output bias:
    // bias * 400 / (255 * 64), with bucket = (pieces - 2) / 4.
    let biases: Vec<i16> = (1..=8).map(|n| n * 1000).collect();
    let bytes = constant_network(2, SCRELU, 0, 0, &biases);
    let bare_kings = "fen 4k3/8/8/8/8/8/8/4K3 w - - 0 1"; // 2 pieces: bucket 0
    let eight_pieces = "fen 4k3/ppp5/8/8/8/8/PPP5/4K3 w - - 0 1"; // 8 pieces: bucket 1
    let all_pieces = "startpos"; // 32 pieces: bucket 7

    assert_eq!(eval_with_network("bucket0", &bytes, bare_kings), 24);
    assert_eq!(eval_with_network("bucket1", &bytes, eight_pieces), 49);
    assert_eq!(eval_with_network("bucket7", &bytes, all_pieces), 196);
}

#[test]
fn screlu_squares_the_activation_and_crelu_does_not() {
    // Four hidden terms (2 per side) at activation 128 with output weight 64, no bias:
    //   SCReLU: 4 * 128 * 128 * 64 / 255 = 16448  ->  16448 * 400 / 16320 = 403
    //   CReLU:  4 * 128 * 64             = 32768  ->  32768 * 400 / 16320 = 803
    let position = "startpos";
    let screlu = constant_network(2, SCRELU, 128, 64, &[0]);
    let crelu = constant_network(2, CRELU, 128, 64, &[0]);
    assert_eq!(eval_with_network("screlu", &screlu, position), 403);
    assert_eq!(eval_with_network("crelu", &crelu, position), 803);
}

#[test]
fn headers_naming_an_impossible_layout_are_rejected() {
    let good = constant_network(2, SCRELU, 0, 0, &[0]);
    let mut no_buckets = good.clone();
    no_buckets[16..20].copy_from_slice(&0u32.to_le_bytes());
    let mut too_many_buckets = good.clone();
    too_many_buckets[16..20].copy_from_slice(&65u32.to_le_bytes());
    let mut unknown_activation = good.clone();
    unknown_activation[20..24].copy_from_slice(&2u32.to_le_bytes());
    let mut old_version = good.clone();
    old_version[4..8].copy_from_slice(&2u32.to_le_bytes());

    for (name, bytes) in [
        ("no-buckets", no_buckets),
        ("too-many-buckets", too_many_buckets),
        ("unknown-activation", unknown_activation),
        ("old-version", old_version),
    ] {
        let path = write_network(name, &bytes);
        let lines = search_with_network(path.to_str().unwrap());
        std::fs::remove_file(&path).ok();
        assert!(
            lines
                .iter()
                .any(|l| l.starts_with("info string cannot load network")),
            "{name}: {lines:?}"
        );
    }
}
