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
