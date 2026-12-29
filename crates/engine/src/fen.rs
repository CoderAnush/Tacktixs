//! Forsyth-Edwards Notation, the text form of a position.

use crate::position::Position;
use crate::types::{Color, Piece, PieceKind, Square};
use std::str::FromStr;

pub const START: &str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

impl FromStr for Position {
    type Err = String;

    fn from_str(fen: &str) -> Result<Position, String> {
        let mut position = Position::empty();
        let mut fields = fen.split_whitespace();
        let placement = fields.next().ok_or("empty FEN")?;
        for (row, rank) in placement.split('/').zip((0..8).rev()) {
            let mut file = 0;
            for symbol in row.chars() {
                if let Some(gap) = symbol.to_digit(10) {
                    file += gap as u8;
                } else {
                    let piece =
                        parse_piece(symbol).ok_or_else(|| format!("unknown piece `{symbol}`"))?;
                    position.put(piece, Square::new(file, rank));
                    file += 1;
                }
            }
        }
        position.side_to_move = match fields.next() {
            Some("w") => Color::White,
            Some("b") => Color::Black,
            other => return Err(format!("side to move must be w or b, not {other:?}")),
        };
        let castling = fields.next().unwrap_or("-");
        for symbol in castling.chars().filter(|_| castling != "-") {
            if !position.grant_castling(symbol) {
                return Err(format!("unknown castling right `{symbol}`"));
            }
        }
        position.en_passant = match fields.next().unwrap_or("-") {
            "-" => None,
            name => Some(
                Square::parse(name).ok_or_else(|| format!("unknown en passant square `{name}`"))?,
            ),
        };
        for color in [Color::White, Color::Black] {
            let kings = position.pieces(color, PieceKind::King).count_ones();
            if kings != 1 {
                return Err(format!("{color:?} must have exactly one king, not {kings}"));
            }
        }
        Ok(position)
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
