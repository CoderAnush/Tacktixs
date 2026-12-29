//! Forsyth-Edwards Notation, the text form of a position.

use crate::position::Position;
use crate::types::{Bitboard, Color, Piece, PieceKind, Square};
use std::fmt;
use std::str::FromStr;

pub const START: &str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

impl FromStr for Position {
    type Err = String;

    /// Read a FEN, rejecting positions that cannot occur in a game wherever that is cheap to
    /// see. Move generation relies on what is checked here. The two move counters may be left
    /// out, as they often are in published positions.
    fn from_str(fen: &str) -> Result<Position, String> {
        let mut fields = fen.split_whitespace();
        let mut field = |name| fields.next().ok_or_else(|| format!("missing {name}"));

        let mut position = Position::empty();
        place_pieces(&mut position, field("piece placement")?)?;
        position.side_to_move = match field("side to move")? {
            "w" => Color::White,
            "b" => Color::Black,
            other => return Err(format!("side to move must be w or b, not `{other}`")),
        };
        let castling = field("castling rights")?;
        let en_passant = field("en passant square")?;
        position.halfmove_clock = parse_counter(fields.next().unwrap_or("0"))?;
        position.fullmove_number = parse_counter(fields.next().unwrap_or("1"))?;
        if let Some(extra) = fields.next() {
            return Err(format!("unexpected `{extra}` after the FEN"));
        }

        check_material(&position)?;
        if castling != "-" {
            for symbol in castling.chars() {
                position.grant_castling(symbol)?;
            }
        }
        if en_passant != "-" {
            position.en_passant = Some(parse_en_passant(&position, en_passant)?);
        }

        let us = position.side_to_move;
        let their_king = position.king(!us);
        if position.attackers(us, their_king, position.occupied()) != 0 {
            return Err(format!("{:?} is in check but not to move", !us));
        }
        position.recompute_hash();
        Ok(position)
    }
}

fn place_pieces(position: &mut Position, placement: &str) -> Result<(), String> {
    if placement.split('/').count() != 8 {
        return Err("piece placement must have 8 ranks".to_owned());
    }
    for (row, rank) in placement.split('/').zip((0..8).rev()) {
        let wrong_width = || format!("rank `{row}` must describe 8 squares");
        let mut file = 0;
        for symbol in row.chars() {
            if let Some(gap @ 1..=8) = symbol.to_digit(10) {
                file += gap as u8;
            } else {
                let piece =
                    parse_piece(symbol).ok_or_else(|| format!("unknown piece `{symbol}`"))?;
                if file >= 8 {
                    return Err(wrong_width());
                }
                position.put(piece, Square::new(file, rank));
                file += 1;
            }
            if file > 8 {
                return Err(wrong_width());
            }
        }
        if file != 8 {
            return Err(wrong_width());
        }
    }
    Ok(())
}

/// One king each, pawns where pawns can be, and no more pieces than promotion can explain.
/// The last of these also bounds the number of legal moves.
fn check_material(position: &Position) -> Result<(), String> {
    const LAST_RANKS: Bitboard = 0xFF | 0xFF << 56;

    for color in [Color::White, Color::Black] {
        let count = |kind| position.pieces(color, kind).count_ones();
        let kings = count(PieceKind::King);
        if kings != 1 {
            return Err(format!("{color:?} must have exactly one king, not {kings}"));
        }
        if position.pieces(color, PieceKind::Pawn) & LAST_RANKS != 0 {
            return Err(format!("{color:?} has a pawn on the first or last rank"));
        }
        let promoted = count(PieceKind::Queen).saturating_sub(1)
            + count(PieceKind::Rook).saturating_sub(2)
            + count(PieceKind::Bishop).saturating_sub(2)
            + count(PieceKind::Knight).saturating_sub(2);
        if count(PieceKind::Pawn) + promoted > 8 {
            return Err(format!("{color:?} has more pieces than a game allows"));
        }
    }
    Ok(())
}

/// The square an enemy pawn has just stepped over, which must fit where that pawn stands now.
fn parse_en_passant(position: &Position, name: &str) -> Result<Square, String> {
    let them = !position.side_to_move;
    let (origin, passed, target) = match them {
        Color::White => (1, 2, 3),
        Color::Black => (6, 5, 4),
    };
    let pawn = Piece {
        color: them,
        kind: PieceKind::Pawn,
    };
    Square::parse(name)
        .filter(|square| {
            let on = |rank| position.piece_on(Square::new(square.file(), rank));
            square.rank() == passed
                && on(origin).is_none()
                && on(passed).is_none()
                && on(target) == Some(pawn)
        })
        .ok_or_else(|| format!("en passant on `{name}` is impossible"))
}

fn parse_counter(text: &str) -> Result<u32, String> {
    // Read as `u16`: far beyond any game, and leaves room to count on.
    let count: Result<u16, _> = text.parse();
    count
        .map(u32::from)
        .map_err(|_| format!("`{text}` is not a move counter"))
}

impl fmt::Display for Position {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        for rank in (0..8).rev() {
            let mut gap = 0;
            for file in 0..8 {
                let Some(piece) = self.piece_on(Square::new(file, rank)) else {
                    gap += 1;
                    continue;
                };
                if gap > 0 {
                    write!(f, "{gap}")?;
                    gap = 0;
                }
                let letter = piece.kind.letter();
                match piece.color {
                    Color::White => write!(f, "{}", letter.to_ascii_uppercase())?,
                    Color::Black => write!(f, "{letter}")?,
                }
            }
            if gap > 0 {
                write!(f, "{gap}")?;
            }
            if rank > 0 {
                write!(f, "/")?;
            }
        }

        match self.side_to_move() {
            Color::White => write!(f, " w ")?,
            Color::Black => write!(f, " b ")?,
        }
        if self.castling_rights().next().is_none() {
            write!(f, "-")?;
        }
        for castle in self.castling_rights() {
            write!(f, "{}", castle.symbol)?;
        }
        match self.en_passant() {
            Some(square) => write!(f, " {square}")?,
            None => write!(f, " -")?,
        }
        write!(f, " {} {}", self.halfmove_clock, self.fullmove_number)
    }
}

fn parse_piece(symbol: char) -> Option<Piece> {
    let kind = match symbol.to_ascii_lowercase() {
        'p' => PieceKind::Pawn,
        'n' => PieceKind::Knight,
        'b' => PieceKind::Bishop,
        'r' => PieceKind::Rook,
        'q' => PieceKind::Queen,
        'k' => PieceKind::King,
        _ => return None,
    };
    let color = if symbol.is_ascii_uppercase() {
        Color::White
    } else {
        Color::Black
    };
    Some(Piece { color, kind })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::movegen::legal_moves;

    fn position(fen: &str) -> Position {
        fen.parse()
            .unwrap_or_else(|error| panic!("{fen} should be accepted: {error}"))
    }

    /// Play a move given in UCI notation.
    fn play(position: &mut Position, text: &str) {
        let moves = legal_moves(position);
        let m = moves.iter().find(|m| m.to_string() == text);
        position.make(*m.unwrap_or_else(|| panic!("{text} should be legal")));
    }

    const FENS: [&str; 9] = [
        START,
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
        "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
        "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
        "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
        "4k3/8/8/8/8/8/4R3/4K3 b - - 99 140",
    ];

    #[test]
    fn a_position_is_written_as_the_fen_it_was_read_from() {
        for fen in FENS {
            assert_eq!(position(fen).to_string(), fen);
        }
    }

    #[test]
    fn missing_move_counters_mean_a_fresh_game() {
        let fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -";
        assert_eq!(position(fen).to_string(), format!("{fen} 0 1"));
    }

    #[test]
    fn playing_moves_keeps_every_field_up_to_date() {
        let mut position = position(START);
        for (text, fen) in [
            (
                "e2e4",
                "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1",
            ),
            (
                "c7c5",
                "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq c6 0 2",
            ),
            (
                "g1f3",
                "rnbqkbnr/pp1ppppp/8/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2",
            ),
            (
                "b8c6",
                "r1bqkbnr/pp1ppppp/2n5/2p5/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
            ),
            (
                "f1b5",
                "r1bqkbnr/pp1ppppp/2n5/1Bp5/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
            ),
            (
                "a7a6",
                "r1bqkbnr/1p1ppppp/p1n5/1Bp5/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4",
            ),
            (
                "b5c6",
                "r1bqkbnr/1p1ppppp/p1B5/2p5/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 4",
            ),
            (
                "a8b8",
                "1rbqkbnr/1p1ppppp/p1B5/2p5/4P3/5N2/PPPP1PPP/RNBQK2R w KQk - 1 5",
            ),
            (
                "e1g1",
                "1rbqkbnr/1p1ppppp/p1B5/2p5/4P3/5N2/PPPP1PPP/RNBQ1RK1 b k - 2 5",
            ),
        ] {
            play(&mut position, text);
            assert_eq!(position.to_string(), fen, "after {text}");
        }
    }

    #[test]
    fn taking_a_move_back_restores_the_position() {
        for fen in FENS {
            let mut position = position(fen);
            for &m in legal_moves(&position).iter() {
                let undo = position.make(m);
                position.unmake(m, undo);
                assert_eq!(position.to_string(), fen, "after taking back {m}");
            }
        }
    }

    #[test]
    fn positions_that_cannot_be_are_rejected() {
        for (fen, reason) in [
            ("", "empty"),
            ("hello", "not a position"),
            ("8/8/8/8/8/8/8/8 w - - 0 1", "no kings"),
            ("4k3/8/8/8/8/8/8/8 w - - 0 1", "no white king"),
            ("4k3/8/8/8/8/8/8/3KK3 w - - 0 1", "two white kings"),
            ("4k3/8/8/8/8/8/4K3 w - - 0 1", "seven ranks"),
            ("4k3/8/8/8/8/8/8/8/4K3 w - - 0 1", "nine ranks"),
            ("4k4/8/8/8/8/8/8/4K3 w - - 0 1", "nine files"),
            ("4k2/8/8/8/8/8/8/4K3 w - - 0 1", "seven files"),
            ("4k3/9/8/8/8/8/8/4K3 w - - 0 1", "nine files in one gap"),
            ("4k3/8/8/8/8/8/8/ppppppppK w - - 0 1", "nine pieces"),
            ("4k3/8/8/3x4/8/8/8/4K3 w - - 0 1", "unknown piece"),
            ("4k3/8/8/8/8/8/8/P3K3 w - - 0 1", "pawn on the first rank"),
            ("p3k3/8/8/8/8/8/8/4K3 w - - 0 1", "pawn on the last rank"),
            ("4k3/8/8/8/8/P7/PPPPPPPP/4K3 w - - 0 1", "nine pawns"),
            (
                "4k3/8/8/8/8/QQ6/PPPPPPPP/4K3 w - - 0 1",
                "eight pawns and yet a second queen",
            ),
            (
                "4k3/8/8/8/8/8/4R3/4K3 w - - 0 1",
                "side not to move in check",
            ),
            ("4k3/8/8/8/8/8/8/4K3", "no side to move"),
            ("4k3/8/8/8/8/8/8/4K3 x - - 0 1", "unknown side"),
            ("4k3/8/8/8/8/8/8/4K3 w", "no castling field"),
            ("4k3/8/8/8/8/8/8/4K3 w -", "no en passant field"),
            ("4k3/8/8/8/8/8/8/4K2R w X - 0 1", "unknown castling right"),
            ("4k3/8/8/8/8/8/8/4K2R w Q - 0 1", "no rook to castle with"),
            ("4k3/8/8/8/8/8/8/5K1R w K - 0 1", "king not at home"),
            ("4k3/8/8/8/8/8/8/4K2r w K - 0 1", "enemy rook in the corner"),
            ("4k3/8/8/3pP3/8/8/8/4K3 w - d9 0 1", "no such square"),
            ("4k3/8/8/4P3/8/8/8/4K3 w - d6 0 1", "no pawn to take"),
            ("4k3/8/8/3PP3/8/8/8/4K3 w - d6 0 1", "own pawn to take"),
            ("4k3/8/3n4/3pP3/8/8/8/4K3 w - d6 0 1", "square is taken"),
            (
                "4k3/3n4/8/3pP3/8/8/8/4K3 w - d6 0 1",
                "pawn came from nowhere",
            ),
            ("4k3/8/8/3pP3/8/8/8/4K3 b - d6 0 1", "wrong side to move"),
            ("4k3/8/8/8/3pP3/8/8/4K3 w - e3 0 1", "wrong rank"),
            ("4k3/8/8/8/8/8/8/4K3 w - - x 1", "clock is not a number"),
            ("4k3/8/8/8/8/8/8/4K3 w - - 0 -1", "negative move number"),
            ("4k3/8/8/8/8/8/8/4K3 w - - 0 1 1", "too many fields"),
        ] {
            assert!(
                fen.parse::<Position>().is_err(),
                "{fen:?} should be rejected: {reason}"
            );
        }
    }
}
