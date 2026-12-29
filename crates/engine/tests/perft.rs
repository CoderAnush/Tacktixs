//! Legal move generation as seen from outside: `position ...` followed by `go perft N` over the
//! UCI process boundary. `go perft` prints one `<move>: <count>` line per legal move and then
//! `Nodes searched: <total>`.

mod common;

use common::{PROMPT, Run, run_engine, run_engine_within};
use std::time::Duration;

/// What `go perft` reported.
struct Perft {
    divide: Vec<(String, u64)>,
    total: u64,
}

fn parse_perft(run: &Run) -> Perft {
    assert!(run.success, "engine must exit cleanly: {:?}", run.lines);
    let mut divide = Vec::new();
    let mut total = None;
    for line in run.lines.iter().filter(|l| !l.is_empty()) {
        let (key, count) = line.split_once(": ").unwrap_or_else(|| {
            panic!("expected `<move>: <count>`, got {line:?}");
        });
        let count = count.parse().unwrap_or_else(|_| {
            panic!("expected a node count, got {line:?}");
        });
        if key == "Nodes searched" {
            assert_eq!(total.replace(count), None, "only one total is printed");
        } else {
            assert_eq!(total, None, "the total comes last");
            divide.push((key.to_owned(), count));
        }
    }
    let total = total.unwrap_or_else(|| panic!("no total in {:?}", run.lines));
    Perft { divide, total }
}

/// Perft of `position <position>`, checked for divide lines that add up to the total.
fn perft_within(limit: Duration, position: &str, depth: u32) -> u64 {
    let input = format!("position {position}\ngo perft {depth}\nquit\n");
    let perft = parse_perft(&run_engine_within(limit, input.as_bytes()));
    let sum: u64 = perft.divide.iter().map(|(_, count)| count).sum();
    assert_eq!(sum, perft.total, "divide must add up to the total");
    perft.total
}

/// Assert the published node counts of `position` for depths 1, 2, 3, ...
fn assert_perft(position: &str, expected: &[u64]) {
    for (depth, &nodes) in (1..).zip(expected) {
        assert_eq!(
            perft_within(6 * PROMPT, position, depth),
            nodes,
            "perft {depth} of {position}"
        );
    }
}

#[test]
fn divide_lists_every_first_move_with_its_count_and_then_the_total() {
    let perft = parse_perft(&run_engine("position startpos\ngo perft 2\nquit\n"));

    let mut moves: Vec<_> = perft.divide.iter().map(|(m, _)| m.as_str()).collect();
    moves.sort_unstable();
    assert_eq!(
        moves,
        [
            "a2a3", "a2a4", "b1a3", "b1c3", "b2b3", "b2b4", "c2c3", "c2c4", "d2d3", "d2d4", "e2e3",
            "e2e4", "f2f3", "f2f4", "g1f3", "g1h3", "g2g3", "g2g4", "h2h3", "h2h4",
        ]
    );
    assert!(perft.divide.iter().all(|&(_, count)| count == 20));
    assert_eq!(perft.total, 400);
}

#[test]
fn start_position_matches_the_published_counts() {
    assert_perft("startpos", &[20, 400, 8_902]);
}

/// The legal moves of `position <position>`, sorted.
fn legal_moves(position: &str) -> Vec<String> {
    let input = format!("position {position}\ngo perft 1\nquit\n");
    let perft = parse_perft(&run_engine(&input));
    let mut moves: Vec<_> = perft.divide.into_iter().map(|(m, _)| m).collect();
    moves.sort_unstable();
    moves
}

#[test]
fn a_check_must_be_answered_by_moving_the_king_blocking_or_capturing() {
    // The rook on e8 checks the king on e1. Bb5 can capture it or block on e2; Rh2 can block.
    assert_eq!(
        legal_moves("fen 4r2k/8/8/1B6/8/8/7R/4K3 w - - 0 1"),
        ["b5e2", "b5e8", "e1d1", "e1d2", "e1f1", "e1f2", "h2e2"]
    );
}

#[test]
fn a_double_check_can_only_be_answered_by_moving_the_king() {
    // Both Re8 and Nf3 give check; the white queen could capture either but not both.
    assert_eq!(
        legal_moves("fen 4r2k/8/8/8/8/3Q1n2/8/4K3 w - - 0 1"),
        ["e1d1", "e1f1", "e1f2"]
    );
}

#[test]
fn a_king_cannot_step_back_along_the_line_of_the_checking_slider() {
    // Re8 looks through the king on e4 to e3.
    let moves = legal_moves("fen 4r2k/8/8/8/4K3/8/8/8 w - - 0 1");
    assert_eq!(moves, ["e4d3", "e4d4", "e4d5", "e4f3", "e4f4", "e4f5"]);
}

#[test]
fn a_king_cannot_capture_a_protected_piece() {
    // The queen on e2 is protected by the rook on e8 and covers every other square.
    assert!(legal_moves("fen 4r2k/8/8/8/8/8/4q3/4K3 w - - 0 1").is_empty());
}

#[test]
fn a_pinned_piece_may_only_move_along_the_pin() {
    // Re2 is pinned on the file, Nd2 on the diagonal, and Pf2 may not leave its diagonal.
    let moves = legal_moves("fen 4r2k/8/8/b7/7b/8/3NRP2/4K3 w - - 0 1");
    assert_eq!(
        moves,
        [
            "e1d1", "e1f1", "e2e3", "e2e4", "e2e5", "e2e6", "e2e7", "e2e8"
        ]
    );
}

#[test]
fn black_moves_pawns_down_the_board() {
    let moves = legal_moves("fen 7k/p7/1P6/8/8/8/8/7K b - - 0 1");
    assert_eq!(moves, ["a7a5", "a7a6", "a7b6", "h8g7", "h8g8", "h8h7"]);
}
