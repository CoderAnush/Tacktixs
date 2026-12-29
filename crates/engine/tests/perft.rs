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
fn perft_within(limit: Duration, position: &str, depth: usize) -> u64 {
    let input = format!("position {position}\ngo perft {depth}\nquit\n");
    let perft = parse_perft(&run_engine_within(limit, input.as_bytes()));
    let sum: u64 = perft.divide.iter().map(|(_, count)| count).sum();
    assert_eq!(sum, perft.total, "divide must add up to the total");
    perft.total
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
        legal_moves("fen k3r3/8/8/1B6/8/8/7R/4K3 w - - 0 1"),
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

#[test]
fn a_move_list_is_played_from_the_given_position() {
    // After 1. e4 e5 the queen has 4 moves, the bishop 5, the king 1, knights 5, pawns 14.
    assert_eq!(legal_moves("startpos moves e2e4 e7e5").len(), 29);
    assert_eq!(
        legal_moves("fen 4r2k/8/8/8/8/8/4R3/4K3 b - - 0 1 moves e8e2"),
        ["e1d1", "e1e2", "e1f1"]
    );
}

/// Which castling moves are legal in `position <position>`.
fn castling_moves(position: &str) -> Vec<String> {
    let mut moves = legal_moves(position);
    moves.retain(|m| ["e1g1", "e1c1", "e8g8", "e8c8"].contains(&m.as_str()));
    moves
}

#[test]
fn castling_needs_the_right_to_castle() {
    let castling = |rights: &str| castling_moves(&format!("fen r3k2r/8/8/8/8/8/8/R3K2R {rights}"));

    assert_eq!(castling("w KQkq - 0 1"), ["e1c1", "e1g1"]);
    assert_eq!(castling("w Kq - 0 1"), ["e1g1"]);
    assert_eq!(castling("w Qk - 0 1"), ["e1c1"]);
    assert!(castling("w kq - 0 1").is_empty());
    assert!(castling("w - - 0 1").is_empty());
    assert_eq!(castling("b KQkq - 0 1"), ["e8c8", "e8g8"]);
    assert_eq!(castling("b Kq - 0 1"), ["e8c8"]);
}

#[test]
fn castling_needs_every_square_between_king_and_rook_to_be_empty() {
    assert!(castling_moves("startpos").is_empty());
    assert_eq!(
        castling_moves("fen 4k3/8/8/8/8/8/8/RN2K2R w KQ - 0 1"),
        ["e1g1"]
    );
    assert_eq!(
        castling_moves("fen 4k3/8/8/8/8/8/8/R3K1NR w KQ - 0 1"),
        ["e1c1"]
    );
}

#[test]
fn a_king_cannot_castle_out_of_through_or_into_check() {
    // The black king stands beside its rook, where no white rook sees it and it shields nothing.
    let white_castles_against =
        |back_rank: &str| castling_moves(&format!("fen {back_rank}/8/8/8/8/8/8/R3K2R w KQ - 0 1"));

    assert!(white_castles_against("3kr3").is_empty(), "out of check");
    assert_eq!(white_castles_against("4kr2"), ["e1c1"], "through f1");
    assert_eq!(white_castles_against("5kr1"), ["e1c1"], "into g1");
    assert_eq!(white_castles_against("3rk3"), ["e1g1"], "through d1");
    assert_eq!(white_castles_against("2rk4"), ["e1g1"], "into c1");
    // Only the rook crosses b1 or stands on h1 or a1, and it may be attacked.
    assert_eq!(white_castles_against("1rk5"), ["e1c1", "e1g1"]);
    assert_eq!(white_castles_against("rk6"), ["e1c1", "e1g1"]);
    assert_eq!(white_castles_against("6kr"), ["e1c1", "e1g1"]);
}

#[test]
fn castling_moves_the_rook_as_well() {
    let rook_moves = |moves: &str| {
        let position = format!("fen r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1 moves {moves}");
        let mut moves = legal_moves(&position);
        moves.retain(|m| ["f1", "d1"].contains(&&m[..2]) && m.ends_with('5'));
        moves
    };

    assert_eq!(rook_moves("e1g1 a8b8"), ["f1f5"]);
    assert_eq!(rook_moves("e1c1 a8b8"), ["d1d5"]);
}

#[test]
fn the_right_to_castle_is_lost_for_good_when_king_or_rook_moves_or_the_rook_is_taken() {
    let castling = |moves: &str| {
        castling_moves(&format!(
            "fen r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1 moves {moves}"
        ))
    };

    assert!(castling("e1e2 a8b8 e2e1 b8a8").is_empty(), "king moved");
    assert_eq!(castling("a1b1 e8e7 b1a1 e7e8"), ["e1g1"], "a1 rook moved");
    assert_eq!(castling("h1g1 e8e7 g1h1 e7e8"), ["e1c1"], "h1 rook moved");

    // The bishop takes the h8 rook; the other rook then goes to h8 but cannot castle.
    let rook_replaced = "fen r3k2r/8/8/8/3B4/8/8/4K3 w kq - 0 1 \
                         moves d4h8 a8a7 h8c3 a7h7 c3b2 h7h8 b2a1";
    assert!(castling_moves(rook_replaced).is_empty(), "rook was taken");
}

fn is_legal(position: &str, m: &str) -> bool {
    legal_moves(position).iter().any(|legal| legal == m)
}

#[test]
fn en_passant_is_possible_only_right_after_the_double_step() {
    let line = "startpos moves e2e4 a7a6 e4e5 d7d5";
    assert!(is_legal(line, "e5d6"));
    assert!(!is_legal(line, "e5f6"), "f7 has not moved");
    assert!(!is_legal(&format!("{line} a2a3 a6a5"), "e5d6"), "too late");
    assert!(
        !is_legal("startpos moves e2e4 d7d6 e4e5 d6d5", "e5d6"),
        "two single steps"
    );

    assert!(is_legal("startpos moves a2a3 d7d5 a3a4 d5d4 e2e4", "d4e3"));
    assert!(is_legal("fen 4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6"));
    assert!(!is_legal("fen 4k3/8/8/3pP3/8/8/8/4K3 w - - 0 1", "e5d6"));
}

#[test]
fn en_passant_removes_the_captured_pawn() {
    // With d5 cleared the rook can go there.
    let position = "fen 4k3/8/8/3pP3/8/8/8/3RK3 w - d6 0 1 moves e5d6 e8f8";
    assert!(is_legal(position, "d1d5"));
    assert!(!is_legal(position, "d1d6"), "the capturing pawn is there");
}

#[test]
fn en_passant_may_not_expose_the_king() {
    // Neither pawn is pinned on its own, but the capture lifts both off the fifth rank.
    assert!(!is_legal("fen 4k3/8/8/K2pP2r/8/8/8/8 w - d6 0 1", "e5d6"));
    // The capturing pawn is pinned on its file.
    assert!(!is_legal("fen 4r2k/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "e5d6"));
    // The captured pawn was shielding the king from the bishop.
    assert!(!is_legal("fen 7k/6b1/8/3Pp3/3K4/8/8/8 w - e6 0 1", "d5e6"));
}

#[test]
fn en_passant_answers_a_check_by_the_pawn_that_just_moved() {
    assert!(is_legal("fen 4k3/8/8/3pP3/2K5/8/8/8 w - d6 0 1", "e5d6"));
    // Taking the pawn does not help against a check by another piece.
    assert!(!is_legal("fen 2r1k3/8/8/3pP3/8/8/8/2K5 w - d6 0 1", "e5d6"));
}

#[test]
fn a_pawn_reaching_the_last_rank_promotes_to_each_piece() {
    // By pushing and by capturing; b8 is a knight, d8 is empty.
    let mut white = legal_moves("fen 1n5k/2P5/8/8/8/8/8/K7 w - - 0 1");
    white.retain(|m| m.starts_with("c7"));
    assert_eq!(
        white,
        [
            "c7b8b", "c7b8n", "c7b8q", "c7b8r", "c7c8b", "c7c8n", "c7c8q", "c7c8r"
        ]
    );

    let mut black = legal_moves("fen k7/8/8/8/8/8/7p/K7 b - - 0 1");
    black.retain(|m| m.starts_with("h2"));
    assert_eq!(black, ["h2h1b", "h2h1n", "h2h1q", "h2h1r"]);
}

#[test]
fn a_promoted_piece_moves_as_what_it_became() {
    let after = |promotion: &str| {
        let position = format!("fen 8/2P5/8/8/8/8/k7/7K w - - 0 1 moves {promotion} a2a1");
        let mut moves = legal_moves(&position);
        moves.retain(|m| m.starts_with("c8"));
        moves
    };

    assert_eq!(after("c7c8n"), ["c8a7", "c8b6", "c8d6", "c8e7"]);
    assert_eq!(after("c7c8b").len(), 7);
    assert_eq!(after("c7c8r").len(), 14);
    assert_eq!(after("c7c8q").len(), 21);
}

#[test]
fn a_pinned_pawn_may_promote_only_by_taking_the_pinner() {
    let mut moves = legal_moves("fen 3b3k/2P5/1K6/8/8/8/8/8 w - - 0 1");
    moves.retain(|m| m.starts_with("c7"));
    assert_eq!(moves, ["c7d8b", "c7d8n", "c7d8q", "c7d8r"]);
}

/// A reference position and its published node counts for depths 1, 2, 3, ...
struct Reference {
    position: &'static str,
    counts: &'static [u64],
}

// Source: https://www.chessprogramming.org/Perft_Results
const START_POSITION: Reference = Reference {
    position: "startpos",
    counts: &[20, 400, 8_902, 197_281, 4_865_609, 119_060_324],
};
const KIWIPETE: Reference = Reference {
    position: "fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -",
    counts: &[48, 2_039, 97_862, 4_085_603, 193_690_690],
};
const POSITION_3: Reference = Reference {
    position: "fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    counts: &[14, 191, 2_812, 43_238, 674_624, 11_030_083, 178_633_661],
};
const POSITION_4: Reference = Reference {
    position: "fen r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    counts: &[6, 264, 9_467, 422_333, 15_833_292, 706_045_033],
};
const POSITION_4_MIRRORED: Reference = Reference {
    position: "fen r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
    counts: POSITION_4.counts,
};
const POSITION_5: Reference = Reference {
    position: "fen rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    counts: &[44, 1_486, 62_379, 2_103_487, 89_941_194],
};
const POSITION_6: Reference = Reference {
    position: "fen r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    counts: &[46, 2_079, 89_890, 3_894_594, 164_075_551],
};

impl Reference {
    fn check(&self, depths: impl IntoIterator<Item = usize>) {
        for depth in depths {
            assert_eq!(
                perft_within(30 * PROMPT, self.position, depth),
                self.counts[depth - 1],
                "perft {depth} of {}",
                self.position
            );
        }
    }

    /// Every depth that an unoptimised engine counts within seconds.
    fn check_shallow(&self) {
        let shallow = self.counts.iter().filter(|&&nodes| nodes < 5_000_000);
        self.check(1..=shallow.count());
    }

    fn check_deepest(&self) {
        self.check([self.counts.len()]);
    }
}

#[test]
fn start_position_matches_the_published_counts() {
    START_POSITION.check_shallow();
}

#[test]
fn kiwipete_matches_the_published_counts() {
    KIWIPETE.check_shallow();
}

#[test]
fn position_3_matches_the_published_counts() {
    POSITION_3.check_shallow();
}

#[test]
fn position_4_matches_the_published_counts() {
    POSITION_4.check_shallow();
    POSITION_4_MIRRORED.check_shallow();
}

#[test]
fn position_5_matches_the_published_counts() {
    POSITION_5.check_shallow();
}

#[test]
fn position_6_matches_the_published_counts() {
    POSITION_6.check_shallow();
}

// The deep counts need an optimised engine: `cargo test --release --test perft -- --ignored`.

#[test]
#[ignore = "deep: run with --release"]
fn deep_start_position_matches_the_published_count_at_depth_6() {
    START_POSITION.check_deepest();
}

#[test]
#[ignore = "deep: run with --release"]
fn deep_kiwipete_matches_the_published_count_at_depth_5() {
    KIWIPETE.check_deepest();
}

#[test]
#[ignore = "deep: run with --release"]
fn deep_position_3_matches_the_published_counts_at_depths_6_and_7() {
    POSITION_3.check([6, 7]);
}

#[test]
#[ignore = "deep: run with --release"]
fn deep_position_4_matches_the_published_counts_at_depths_5_and_6() {
    POSITION_4.check([5, 6]);
    POSITION_4_MIRRORED.check([5]);
}

#[test]
#[ignore = "deep: run with --release"]
fn deep_position_5_matches_the_published_count_at_depth_5() {
    POSITION_5.check_deepest();
}

#[test]
#[ignore = "deep: run with --release"]
fn deep_position_6_matches_the_published_count_at_depth_5() {
    POSITION_6.check_deepest();
}

#[test]
fn an_impossible_position_is_rejected_with_a_message_and_never_analysed() {
    for position in [
        "fen 8/8/8/8/8/8/8/8 w - - 0 1",
        "startpos moves e2e4 e7e5 e4e5",
        "nonsense",
    ] {
        let run = run_engine(&format!("position {position}\ngo perft 1\nisready\nquit\n"));

        let (last, before) = run.lines.split_last().expect("some output");
        assert_eq!(last, "readyok");
        assert!(
            !before.is_empty(),
            "the rejection of {position} is reported"
        );
        assert!(
            before
                .iter()
                .all(|l| l.starts_with("info string invalid position: ")),
            "nothing may be counted for {position}: {before:?}"
        );
    }
}

#[test]
fn a_valid_position_is_accepted_after_a_rejected_one() {
    let run = run_engine("position nonsense\nposition startpos\ngo perft 1\nquit\n");
    assert_eq!(
        run.lines.last().map(String::as_str),
        Some("Nodes searched: 20")
    );
}

#[test]
fn perft_0_counts_the_position_itself() {
    let perft = parse_perft(&run_engine("position startpos\ngo perft 0\nquit\n"));
    assert!(perft.divide.is_empty());
    assert_eq!(perft.total, 1);
}

#[test]
fn perft_without_a_usable_depth_is_reported() {
    for command in ["go perft", "go perft x", "go perft -1"] {
        let run = run_engine(&format!("{command}\nisready\nquit\n"));
        assert_eq!(
            run.lines,
            ["info string usage: go perft <depth>", "readyok"],
            "{command}"
        );
    }
}

#[test]
fn checkmate_and_stalemate_have_no_moves() {
    for position in [
        "startpos moves f2f3 e7e5 g2g4 d8h4",
        "fen 7k/5Q2/6K1/8/8/8/8/8 b - - 0 1",
    ] {
        assert!(legal_moves(position).is_empty(), "{position}");
        assert_eq!(perft_within(PROMPT, position, 3), 0, "{position}");
    }
}
