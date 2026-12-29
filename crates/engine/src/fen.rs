//! Forsyth-Edwards Notation, the text form of a position.

use crate::position::Position;
use crate::types::{Color, Piece, PieceKind, Square};
use std::str::FromStr;

pub const START: &str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

impl FromStr for Position {
    type Err = String;

    fn from_str(fen: &str) -> Result<Position, String> {
        let mut position = Position::empty();
        let placement = fen.split_whitespace().next().unwrap_or_default();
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
