//! A chess position and how moves change it.

use crate::attacks;
use crate::types::{Bitboard, Color, Move, Piece, PieceKind, Square, first_square};

#[derive(Clone, PartialEq, Eq, Debug)]
pub struct Position {
    by_kind: [Bitboard; 6],
    by_color: [Bitboard; 2],
    /// The same pieces again, for asking what stands on a square.
    board: [Option<Piece>; 64],
    pub(crate) side_to_move: Color,
}

/// What [`Position::make`] cannot recompute when the move is taken back.
pub struct Undo {
    captured: Option<Piece>,
}

impl Position {
    /// A board without any pieces, White to move.
    pub(crate) fn empty() -> Position {
        Position {
            by_kind: [0; 6],
            by_color: [0; 2],
            board: [None; 64],
            side_to_move: Color::White,
        }
    }

    pub fn side_to_move(&self) -> Color {
        self.side_to_move
    }

    pub fn piece_on(&self, square: Square) -> Option<Piece> {
        self.board[square.index()]
    }

    pub fn pieces(&self, color: Color, kind: PieceKind) -> Bitboard {
        self.by_color[color as usize] & self.by_kind[kind as usize]
    }

    pub fn all_of(&self, color: Color) -> Bitboard {
        self.by_color[color as usize]
    }

    pub fn occupied(&self) -> Bitboard {
        self.by_color[0] | self.by_color[1]
    }

    pub fn king(&self, color: Color) -> Square {
        first_square(self.pieces(color, PieceKind::King))
    }

    /// The pieces of `color` that attack `square` when the board is occupied as given, which
    /// may differ from the current occupancy to ask what a move would uncover.
    pub fn attackers(&self, color: Color, square: Square, occupied: Bitboard) -> Bitboard {
        let queens = self.pieces(color, PieceKind::Queen);
        attacks::pawn(!color, square) & self.pieces(color, PieceKind::Pawn)
            | attacks::knight(square) & self.pieces(color, PieceKind::Knight)
            | attacks::king(square) & self.pieces(color, PieceKind::King)
            | attacks::bishop(square, occupied) & (self.pieces(color, PieceKind::Bishop) | queens)
            | attacks::rook(square, occupied) & (self.pieces(color, PieceKind::Rook) | queens)
    }

    /// Play `m`, which must come from the legal moves of this position. Pass the result to
    /// [`Position::unmake`] with the same move to take it back.
    pub fn make(&mut self, m: Move) -> Undo {
        let (from, to) = (m.from(), m.to());
        let captured = self.piece_on(to);
        if captured.is_some() {
            self.remove(to);
        }
        let piece = self.remove(from);
        self.put(piece, to);
        self.side_to_move = !self.side_to_move;
        Undo { captured }
    }

    /// Take back `m`, the last move made.
    pub fn unmake(&mut self, m: Move, undo: Undo) {
        let (from, to) = (m.from(), m.to());
        self.side_to_move = !self.side_to_move;
        let piece = self.remove(to);
        self.put(piece, from);
        if let Some(captured) = undo.captured {
            self.put(captured, to);
        }
    }

    /// Place a piece on an empty square. Together with [`Position::remove`] this is the only
    /// way pieces change, so incremental state (hash keys, accumulators) can hook in here.
    pub(crate) fn put(&mut self, piece: Piece, square: Square) {
        debug_assert!(self.piece_on(square).is_none(), "{square} is taken");
        self.by_kind[piece.kind as usize] |= square.bit();
        self.by_color[piece.color as usize] |= square.bit();
        self.board[square.index()] = Some(piece);
    }

    fn remove(&mut self, square: Square) -> Piece {
        let piece = self.board[square.index()]
            .take()
            .expect("a move only touches squares that hold a piece");
        self.by_kind[piece.kind as usize] ^= square.bit();
        self.by_color[piece.color as usize] ^= square.bit();
        piece
    }
}
