//! A chess position and how moves change it.

use crate::attacks;
use crate::types::{Bitboard, Color, Move, Piece, PieceKind, Square, first_square};
use crate::zobrist;

/// One of the four ways to castle.
#[derive(Debug)]
pub struct Castle {
    pub color: Color,
    pub king_from: Square,
    pub king_to: Square,
    pub rook_from: Square,
    pub rook_to: Square,
    /// How FEN writes the right to castle this way.
    pub(crate) symbol: char,
}

impl Castle {
    const fn new(color: Color, symbol: char, rook_file: u8, king_to: u8, rook_to: u8) -> Castle {
        let rank = match color {
            Color::White => 0,
            Color::Black => 7,
        };
        Castle {
            color,
            king_from: Square::new(4, rank),
            king_to: Square::new(king_to, rank),
            rook_from: Square::new(rook_file, rank),
            rook_to: Square::new(rook_to, rank),
            symbol,
        }
    }
}

/// In FEN order.
static CASTLES: [Castle; 4] = [
    Castle::new(Color::White, 'K', 7, 6, 5),
    Castle::new(Color::White, 'Q', 0, 2, 3),
    Castle::new(Color::Black, 'k', 7, 6, 5),
    Castle::new(Color::Black, 'q', 0, 2, 3),
];

#[derive(Clone, PartialEq, Eq, Debug)]
pub struct Position {
    by_kind: [Bitboard; 6],
    by_color: [Bitboard; 2],
    /// The same pieces again, for asking what stands on a square.
    board: [Option<Piece>; 64],
    pub(crate) side_to_move: Color,
    /// Bit `n` is the right to `CASTLES[n]`.
    castling: u8,
    pub(crate) en_passant: Option<Square>,
    /// Moves by either side since the last capture or pawn move.
    pub(crate) halfmove_clock: u32,
    pub(crate) fullmove_number: u32,
    /// Zobrist hash of the position, maintained incrementally.
    hash: u64,
}

/// What [`Position::make_null_move`] needs to undo a null move.
pub struct NullUndo {
    en_passant: Option<Square>,
    hash: u64,
}

/// What [`Position::make`] cannot recompute when the move is taken back.
pub struct Undo {
    captured: Option<Piece>,
    castling: u8,
    en_passant: Option<Square>,
    halfmove_clock: u32,
    hash: u64,
}

impl Position {
    /// A board without any pieces, White to move.
    pub(crate) fn empty() -> Position {
        Position {
            by_kind: [0; 6],
            by_color: [0; 2],
            board: [None; 64],
            side_to_move: Color::White,
            castling: 0,
            en_passant: None,
            halfmove_clock: 0,
            fullmove_number: 1,
            hash: 0,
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

    /// The ways to castle that either side still has a right to, in FEN order. The king and
    /// rook of each stand on their original squares.
    pub fn castling_rights(&self) -> impl Iterator<Item = &'static Castle> {
        let rights = self.castling;
        CASTLES
            .iter()
            .enumerate()
            .filter(move |(n, _)| rights & 1 << n != 0)
            .map(|(_, castle)| castle)
    }

    /// Give the right to castle that FEN writes as `symbol`, if king and rook allow it.
    pub(crate) fn grant_castling(&mut self, symbol: char) -> Result<(), String> {
        let n = CASTLES
            .iter()
            .position(|castle| castle.symbol == symbol)
            .ok_or_else(|| format!("unknown castling right `{symbol}`"))?;
        let castle = &CASTLES[n];
        let at_home = self.pieces(castle.color, PieceKind::King) & castle.king_from.bit() != 0
            && self.pieces(castle.color, PieceKind::Rook) & castle.rook_from.bit() != 0;
        if !at_home {
            return Err(format!("castling right `{symbol}` without king and rook"));
        }
        self.castling |= 1 << n;
        Ok(())
    }

    /// The square a pawn has just stepped over, whether or not an enemy pawn can take there.
    pub fn en_passant(&self) -> Option<Square> {
        self.en_passant
    }

    /// The Zobrist hash of this position.
    pub fn hash(&self) -> u64 {
        self.hash
    }

    /// Recompute the Zobrist hash from scratch. Called after FEN parsing.
    pub(crate) fn recompute_hash(&mut self) {
        let mut h: u64 = 0;
        for (sq_idx, slot) in self.board.iter().enumerate() {
            if let Some(piece) = slot {
                let sq = Square::new((sq_idx % 8) as u8, (sq_idx / 8) as u8);
                h ^= zobrist::piece_square(piece.color, piece.kind, sq);
            }
        }
        if self.side_to_move == Color::Black {
            h ^= zobrist::side_to_move();
        }
        h ^= zobrist::castling(self.castling);
        if let Some(ep) = self.en_passant {
            h ^= zobrist::en_passant_file(ep.file());
        }
        self.hash = h;
    }

    /// The castling rights as a bitmask (for Zobrist hashing).
    #[allow(dead_code)]
    pub fn castling_mask(&self) -> u8 {
        self.castling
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

    /// Play a null move (pass the turn). Returns the undo information.
    /// Only legal when the side to move is NOT in check.
    pub fn make_null_move(&mut self) -> NullUndo {
        let old_en_passant = self.en_passant;
        let old_hash = self.hash;

        // Remove old EP from hash.
        if let Some(ep) = self.en_passant {
            self.hash ^= zobrist::en_passant_file(ep.file());
        }
        self.en_passant = None;

        // Flip side to move.
        self.hash ^= zobrist::side_to_move();
        self.side_to_move = !self.side_to_move;

        NullUndo {
            en_passant: old_en_passant,
            hash: old_hash,
        }
    }

    /// Take back a null move.
    pub fn unmake_null_move(&mut self, undo: NullUndo) {
        self.side_to_move = !self.side_to_move;
        self.en_passant = undo.en_passant;
        self.hash = undo.hash;
    }

    /// Play `m`, which must come from the legal moves of this position. Pass the result to
    /// [`Position::unmake`] with the same move to take it back.
    pub fn make(&mut self, m: Move) -> Undo {
        let (from, to) = (m.from(), m.to());
        let old_castling = self.castling;
        let old_en_passant = self.en_passant;
        let old_hash = self.hash;
        let old_halfmove = self.halfmove_clock;

        // Remove old castling and EP from hash.
        self.hash ^= zobrist::castling(self.castling);
        if let Some(ep) = self.en_passant {
            self.hash ^= zobrist::en_passant_file(ep.file());
        }

        let piece = self.remove(from);
        let taken_on = capture_square(piece, m, old_en_passant);
        let captured = self.piece_on(taken_on);
        if captured.is_some() {
            self.remove(taken_on);
        }
        let arriving = Piece {
            kind: m.promotion().unwrap_or(piece.kind),
            ..piece
        };
        self.put(arriving, to);
        if let Some(castle) = castle_by(piece, m) {
            let rook = self.remove(castle.rook_from);
            self.put(rook, castle.rook_to);
        }
        for (n, castle) in CASTLES.iter().enumerate() {
            let home = castle.king_from.bit() | castle.rook_from.bit();
            if home & (from.bit() | to.bit()) != 0 {
                self.castling &= !(1 << n);
            }
        }
        let double_step = piece.kind == PieceKind::Pawn && from.rank().abs_diff(to.rank()) == 2;
        self.en_passant =
            double_step.then(|| Square::new(from.file(), (from.rank() + to.rank()) / 2));

        // Add new castling and EP to hash.
        self.hash ^= zobrist::castling(self.castling);
        if let Some(ep) = self.en_passant {
            self.hash ^= zobrist::en_passant_file(ep.file());
        }
        // Flip side to move.
        self.hash ^= zobrist::side_to_move();

        self.halfmove_clock = if piece.kind == PieceKind::Pawn || captured.is_some() {
            0
        } else {
            old_halfmove + 1
        };
        if self.side_to_move == Color::Black {
            self.fullmove_number += 1;
        }
        self.side_to_move = !self.side_to_move;
        Undo {
            captured,
            castling: old_castling,
            en_passant: old_en_passant,
            halfmove_clock: old_halfmove,
            hash: old_hash,
        }
    }

    /// Take back `m`, the last move made.
    pub fn unmake(&mut self, m: Move, undo: Undo) {
        let (from, to) = (m.from(), m.to());
        self.side_to_move = !self.side_to_move;
        if self.side_to_move == Color::Black {
            self.fullmove_number -= 1;
        }
        let mut piece = self.remove(to);
        if m.promotion().is_some() {
            piece.kind = PieceKind::Pawn;
        }
        self.put(piece, from);
        if let Some(captured) = undo.captured {
            self.put(captured, capture_square(piece, m, undo.en_passant));
        }
        if let Some(castle) = castle_by(piece, m) {
            let rook = self.remove(castle.rook_to);
            self.put(rook, castle.rook_from);
        }
        self.castling = undo.castling;
        self.en_passant = undo.en_passant;
        self.halfmove_clock = undo.halfmove_clock;
        self.hash = undo.hash;
    }

    /// Place a piece on an empty square. Together with [`Position::remove`] this is the only
    /// way pieces change, so incremental state (hash keys, accumulators) can hook in here.
    pub(crate) fn put(&mut self, piece: Piece, square: Square) {
        debug_assert!(self.piece_on(square).is_none(), "{square} is taken");
        self.by_kind[piece.kind as usize] |= square.bit();
        self.by_color[piece.color as usize] |= square.bit();
        self.board[square.index()] = Some(piece);
        self.hash ^= zobrist::piece_square(piece.color, piece.kind, square);
    }

    fn remove(&mut self, square: Square) -> Piece {
        let piece = self.board[square.index()]
            .take()
            .expect("a move only touches squares that hold a piece");
        self.by_kind[piece.kind as usize] ^= square.bit();
        self.by_color[piece.color as usize] ^= square.bit();
        self.hash ^= zobrist::piece_square(piece.color, piece.kind, square);
        piece
    }
}

/// Where the piece that `m` captures stands, if it captures: its target, except en passant.
fn capture_square(piece: Piece, m: Move, en_passant: Option<Square>) -> Square {
    if piece.kind == PieceKind::Pawn && en_passant == Some(m.to()) {
        Square::new(m.to().file(), m.from().rank())
    } else {
        m.to()
    }
}

/// Castling is the only king move that crosses two files.
fn castle_by(piece: Piece, m: Move) -> Option<&'static Castle> {
    if piece.kind != PieceKind::King || m.from().file().abs_diff(m.to().file()) != 2 {
        return None;
    }
    CASTLES.iter().find(|castle| castle.king_to == m.to())
}
