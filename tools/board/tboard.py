"""A small clean-room chess board for Tacktixs's Python tools (ADR 0004, ADR 0006).

It exists so that Human Mode and the frontend do not need python-chess (GPL-3.0) at run time. It knows
the rules of standard chess and nothing else: read a FEN, list the legal moves, make and take back a
move, write a FEN. Squares are numbered like python-chess does (a1 = 0, h1 = 7, a8 = 56, h8 = 63) so
code that moves over from python-chess keeps its meaning.

Written from the rules of chess, not from any other engine's source. python-chess appears only in this
module's tests, as an independent oracle.

Behaviour kept the same as python-chess on purpose, because Human Mode's inputs were built on it:
  - `ep_square` records the square behind any pawn that just moved two squares, whether or not a
    capture is possible; `fen()` writes it only when a legal en-passant capture exists.
  - castling rights whose king or rook is not on its home square are dropped when a FEN is read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

WHITE, BLACK = True, False
PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING = range(1, 7)
STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

_FILES = "abcdefgh"
_PROMOTION_LETTERS = {"q": QUEEN, "r": ROOK, "b": BISHOP, "n": KNIGHT}
_LETTER_OF = {v: k for k, v in _PROMOTION_LETTERS.items()}

# internal piece codes: 0 empty, 1..6 white P N B R Q K, 7..12 black
_SYMBOLS = " PNBRQKpnbrqk"
_CODE_OF_SYMBOL = {s: i for i, s in enumerate(_SYMBOLS) if i}
_TYPE = [0] + list(range(1, 7)) + list(range(1, 7))
_WHITE_KING, _BLACK_KING = 6, 12

_SAN_PATTERN = re.compile(r"^([NBRQK])?([a-h])?([1-8])?(x)?([a-h][1-8])(?:=?([NBRQnbrq]))?$")
_WK, _WQ, _BK, _BQ = 1, 2, 4, 8
_CASTLE_MASK = {0: _WQ, 4: _WK | _WQ, 7: _WK, 56: _BQ, 60: _BK | _BQ, 63: _BK}


class InvalidFen(ValueError):
    """The text is not a position this board can hold."""


class IllegalMove(ValueError):
    """The move is well formed but not legal in this position."""


def parse_square(name: str) -> int:
    if len(name) != 2 or name[0] not in _FILES or name[1] not in "12345678":
        raise ValueError(f"not a square: {name!r}")
    return _FILES.index(name[0]) + 8 * (int(name[1]) - 1)


def square_name(square: int) -> str:
    return _FILES[square & 7] + str((square >> 3) + 1)


@dataclass(frozen=True)
class Piece:
    piece_type: int
    color: bool

    def symbol(self) -> str:
        return _SYMBOLS[self.piece_type + (0 if self.color else 6)]


@dataclass(frozen=True)
class Outcome:
    termination: str   # "checkmate", "stalemate", "insufficient material", "seventyfive moves", "fivefold repetition", ...
    winner: bool | None  # WHITE, BLACK, or None for a draw

    def result(self) -> str:
        return "1/2-1/2" if self.winner is None else ("1-0" if self.winner else "0-1")


@dataclass(frozen=True)
class Move:
    from_sq: int
    to_sq: int
    promotion: int | None = None

    @property
    def from_square(self) -> int:  # the names python-chess uses, so code shared with it needs no branches
        return self.from_sq

    @property
    def to_square(self) -> int:
        return self.to_sq

    def uci(self) -> str:
        return square_name(self.from_sq) + square_name(self.to_sq) + (_LETTER_OF[self.promotion] if self.promotion else "")

    __str__ = uci

    @classmethod
    def from_uci(cls, text: str) -> "Move":
        if len(text) not in (4, 5):
            raise ValueError(f"not a move: {text!r}")
        promotion = None
        if len(text) == 5:
            if text[4] not in _PROMOTION_LETTERS:
                raise ValueError(f"not a move: {text!r}")
            promotion = _PROMOTION_LETTERS[text[4]]
        return cls(parse_square(text[:2]), parse_square(text[2:4]), promotion)


def _build_tables():
    def on_board(f, r):
        return 0 <= f < 8 and 0 <= r < 8

    knight, king, rays, pawn_attackers = [], [], [], {WHITE: [], BLACK: []}
    orthogonal = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    diagonal = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    for sq in range(64):
        f, r = sq & 7, sq >> 3
        knight.append(tuple(8 * (r + dr) + f + df for df, dr in
                            [(1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2)] if on_board(f + df, r + dr)))
        king.append(tuple(8 * (r + dr) + f + df for df, dr in orthogonal + diagonal if on_board(f + df, r + dr)))
        lines = []
        for df, dr in orthogonal + diagonal:
            line, x, y = [], f + df, r + dr
            while on_board(x, y):
                line.append(8 * y + x)
                x, y = x + df, y + dr
            lines.append(tuple(line))
        rays.append((tuple(lines[:4]), tuple(lines[4:])))
        # squares from which a pawn of the given colour attacks `sq`
        pawn_attackers[WHITE].append(tuple(8 * (r - 1) + f + df for df in (-1, 1) if on_board(f + df, r - 1)))
        pawn_attackers[BLACK].append(tuple(8 * (r + 1) + f + df for df in (-1, 1) if on_board(f + df, r + 1)))
    return knight, king, rays, pawn_attackers


_KNIGHT, _KING, _RAYS, _PAWN_ATTACKERS = _build_tables()


def _parse_fen(fen: str, require_kings: bool = True):
    parts = fen.split()
    if not 4 <= len(parts) <= 6:
        raise InvalidFen(f"a FEN has 4 to 6 fields, this has {len(parts)}")
    placement, side, castling, ep = parts[:4]
    ranks = placement.split("/")
    if len(ranks) != 8:
        raise InvalidFen(f"the piece placement needs 8 ranks, this has {len(ranks)}")
    squares = [0] * 64
    for index, text in enumerate(ranks):
        rank, file = 7 - index, 0
        for ch in text:
            if ch in "12345678":
                file += int(ch)
            elif ch in _CODE_OF_SYMBOL:
                if file < 8:
                    squares[8 * rank + file] = _CODE_OF_SYMBOL[ch]
                file += 1
            else:
                raise InvalidFen(f"{ch!r} is not a piece or a count of empty squares")
        if file != 8:
            raise InvalidFen(f"rank {rank + 1} covers {file} files, not 8")
    if side not in ("w", "b"):
        raise InvalidFen(f"the side to move is 'w' or 'b', not {side!r}")
    if require_kings and (squares.count(_WHITE_KING) != 1 or squares.count(_BLACK_KING) != 1):
        raise InvalidFen("each side needs exactly one king")
    rights = 0
    if castling != "-":
        for ch in castling:
            if ch not in "KQkq" or castling.count(ch) > 1:
                raise InvalidFen(f"bad castling field {castling!r}")
            rights |= {"K": _WK, "Q": _WQ, "k": _BK, "q": _BQ}[ch]
    asked_for = rights
    # a right only counts while its king and rook stand on their home squares
    for bit, king_sq, king_code, rook_sq, rook_code in ((_WK, 4, 6, 7, 4), (_WQ, 4, 6, 0, 4), (_BK, 60, 12, 63, 10), (_BQ, 60, 12, 56, 10)):
        if rights & bit and not (squares[king_sq] == king_code and squares[rook_sq] == rook_code):
            rights &= ~bit
    ep_square = None
    if ep != "-":
        try:
            ep_square = parse_square(ep)
        except ValueError as error:
            raise InvalidFen(f"bad en-passant square {ep!r}") from error
    try:
        halfmove = int(parts[4]) if len(parts) > 4 else 0
        fullmove = int(parts[5]) if len(parts) > 5 else 1
    except ValueError as error:
        raise InvalidFen("the move counters must be whole numbers") from error
    if halfmove < 0 or fullmove < 1:
        raise InvalidFen("the move counters are out of range")
    return squares, side == "w", rights, ep_square, halfmove, fullmove, asked_for & ~rights


class Board:
    def __init__(self, fen: str = STARTING_FEN) -> None:
        (self.squares, self.turn, self.castling, self.ep_square,
         self.halfmove_clock, self.fullmove_number, self._dropped_castling) = _parse_fen(fen)
        self._stack: list[tuple] = []
        self._keys: list[tuple] = [self._repetition_key()]

    @classmethod
    def lenient(cls, fen: str) -> "Board":
        """Read a position that may be impossible (no king, two kings); `problems()` then says what is wrong."""
        board = cls.__new__(cls)
        (board.squares, board.turn, board.castling, board.ep_square,
         board.halfmove_clock, board.fullmove_number, board._dropped_castling) = _parse_fen(fen, require_kings=False)
        board._stack = []
        board._keys = []
        return board

    # ---- reading the position ------------------------------------------------------------
    def piece_at(self, square: int) -> Piece | None:
        code = self.squares[square]
        return Piece(_TYPE[code], code <= 6) if code else None

    def piece_map(self) -> dict[int, Piece]:
        return {sq: Piece(_TYPE[c], c <= 6) for sq, c in enumerate(self.squares) if c}

    def king(self, color: bool) -> int:
        return self.squares.index(_WHITE_KING if color else _BLACK_KING)

    def has_kingside_castling_rights(self, color: bool) -> bool:
        return bool(self.castling & (_WK if color else _BK))

    def has_queenside_castling_rights(self, color: bool) -> bool:
        return bool(self.castling & (_WQ if color else _BQ))

    def copy(self) -> "Board":
        other = Board.__new__(Board)
        other.squares, other.turn, other.castling = self.squares[:], self.turn, self.castling
        other.ep_square, other.halfmove_clock, other.fullmove_number = self.ep_square, self.halfmove_clock, self.fullmove_number
        other._dropped_castling = self._dropped_castling
        other._stack = []
        other._keys = self._keys[:]
        return other

    def is_attacked_by(self, color: bool, square: int) -> bool:
        """Is `square` attacked by a piece of `color`? (Pins do not matter for this.)"""
        sq = self.squares
        shift = 0 if color else 6
        pawn, knight, king = 1 + shift, 2 + shift, 6 + shift
        bishop, rook, queen = 3 + shift, 4 + shift, 5 + shift
        for s in _PAWN_ATTACKERS[color][square]:
            if sq[s] == pawn:
                return True
        for s in _KNIGHT[square]:
            if sq[s] == knight:
                return True
        for s in _KING[square]:
            if sq[s] == king:
                return True
        orthogonal, diagonal = _RAYS[square]
        for line in orthogonal:
            for s in line:
                c = sq[s]
                if c:
                    if c == rook or c == queen:
                        return True
                    break
        for line in diagonal:
            for s in line:
                c = sq[s]
                if c:
                    if c == bishop or c == queen:
                        return True
                    break
        return False

    def is_check(self) -> bool:
        return self.is_attacked_by(not self.turn, self.king(self.turn))

    # ---- moves -----------------------------------------------------------------------------
    def _pseudo_moves(self) -> list[Move]:
        sq, white = self.squares, self.turn
        out: list[Move] = []
        lo, hi = (1, 6) if white else (7, 12)
        ahead = 8 if white else -8
        start_rank, last_rank = (1, 7) if white else (6, 0)
        for frm in range(64):
            code = sq[frm]
            if not code or not lo <= code <= hi:
                continue
            kind = _TYPE[code]
            if kind == PAWN:
                to = frm + ahead
                if not sq[to]:
                    self._add_pawn_move(out, frm, to, last_rank)
                    if frm >> 3 == start_rank and not sq[to + ahead]:
                        out.append(Move(frm, to + ahead))
                for target in _PAWN_ATTACKERS[not white][frm]:  # squares this pawn attacks
                    other = sq[target]
                    if other and not lo <= other <= hi:
                        self._add_pawn_move(out, frm, target, last_rank)
                    elif not other and target == self.ep_square and self._ep_is_geometrically_possible(target):
                        out.append(Move(frm, target))
            elif kind == KNIGHT:
                for to in _KNIGHT[frm]:
                    other = sq[to]
                    if not other or not lo <= other <= hi:
                        out.append(Move(frm, to))
            elif kind == KING:
                for to in _KING[frm]:
                    other = sq[to]
                    if not other or not lo <= other <= hi:
                        out.append(Move(frm, to))
                self._add_castling(out, frm)
            else:
                orthogonal, diagonal = _RAYS[frm]
                lines = (orthogonal if kind != BISHOP else ()) + (diagonal if kind != ROOK else ())
                for line in lines:
                    for to in line:
                        other = sq[to]
                        if not other:
                            out.append(Move(frm, to))
                            continue
                        if not lo <= other <= hi:
                            out.append(Move(frm, to))
                        break
        return out

    @staticmethod
    def _add_pawn_move(out: list[Move], frm: int, to: int, last_rank: int) -> None:
        if to >> 3 == last_rank:
            out.extend(Move(frm, to, p) for p in (QUEEN, ROOK, BISHOP, KNIGHT))
        else:
            out.append(Move(frm, to))

    def _ep_is_geometrically_possible(self, target: int) -> bool:
        """The recorded square is where a pawn can really be taken: right rank, enemy pawn behind it."""
        sq = self.squares
        if sq[target]:
            return False
        if self.turn:
            return target >> 3 == 5 and sq[target - 8] == 7 and not sq[target + 8]
        return target >> 3 == 2 and sq[target + 8] == 1 and not sq[target - 8]

    def _add_castling(self, out: list[Move], king_sq: int) -> None:
        sq, white = self.squares, self.turn
        home = 4 if white else 60
        if king_sq != home or not self.castling & ((_WK | _WQ) if white else (_BK | _BQ)):
            return
        enemy = not white
        if self.is_attacked_by(enemy, home):
            return
        if self.castling & (_WK if white else _BK):
            if not sq[home + 1] and not sq[home + 2] and not self.is_attacked_by(enemy, home + 1) \
                    and not self.is_attacked_by(enemy, home + 2):
                out.append(Move(home, home + 2))
        if self.castling & (_WQ if white else _BQ):
            if not sq[home - 1] and not sq[home - 2] and not sq[home - 3] and not self.is_attacked_by(enemy, home - 1) \
                    and not self.is_attacked_by(enemy, home - 2):
                out.append(Move(home, home - 2))

    def _apply(self, move: Move) -> None:
        """Make a move that is already known to be legal (or being tried for legality)."""
        sq = self.squares
        self._stack.append((sq[:], self.turn, self.castling, self.ep_square, self.halfmove_clock, self.fullmove_number))
        frm, to = move.from_sq, move.to_sq
        code, captured = sq[frm], sq[to]
        kind = _TYPE[code]
        new_ep = None
        if kind == PAWN:
            if captured == 0 and (frm & 7) != (to & 7):  # en passant: the pawn taken is beside, not on, the target
                sq[to - 8 if self.turn else to + 8] = 0
                captured = -1
            if abs(to - frm) == 16:
                new_ep = (frm + to) // 2
            if move.promotion:
                code = move.promotion + (0 if self.turn else 6)
        elif kind == KING and abs(to - frm) == 2:  # castling: bring the rook across
            if to > frm:
                sq[frm + 1], sq[frm + 3] = sq[frm + 3], 0
            else:
                sq[frm - 1], sq[frm - 4] = sq[frm - 4], 0
        sq[to], sq[frm] = code, 0
        self.castling &= ~_CASTLE_MASK.get(frm, 0) & ~_CASTLE_MASK.get(to, 0)
        self.ep_square = new_ep
        self.halfmove_clock = 0 if kind == PAWN or captured else self.halfmove_clock + 1
        if not self.turn:
            self.fullmove_number += 1
        self.turn = not self.turn

    def _unapply(self) -> None:
        (self.squares, self.turn, self.castling, self.ep_square,
         self.halfmove_clock, self.fullmove_number) = self._stack.pop()

    def pop(self) -> None:
        """Take back the last move made with `push` or `push_uci`."""
        self._unapply()
        self._keys.pop()

    def legal_moves(self) -> list[Move]:
        mover = self.turn
        legal = []
        for move in self._pseudo_moves():
            self._apply(move)
            if not self.is_attacked_by(self.turn, self.king(mover)):  # self.turn is now the opponent
                legal.append(move)
            self._unapply()
        return legal

    def is_legal(self, move: Move) -> bool:
        return move in self.legal_moves()

    def perft(self, depth: int) -> int:
        """Number of move sequences of exactly `depth` plies from this position."""
        if depth == 0:
            return 1
        moves = self.legal_moves()
        if depth == 1:
            return len(moves)
        total = 0
        for move in moves:
            self._apply(move)
            total += self.perft(depth - 1)
            self._unapply()
        return total

    def divide(self, depth: int) -> dict[str, int]:
        """Perft split by first move, keyed by the move in UCI."""
        counts = {}
        for move in self.legal_moves():
            self._apply(move)
            counts[move.uci()] = self.perft(depth - 1)
            self._unapply()
        return counts

    def push(self, move: Move) -> None:
        if move not in self.legal_moves():
            raise IllegalMove(f"{move.uci()} is not legal in {self.fen()}")
        self._apply(move)
        self._keys.append(self._repetition_key())

    def push_uci(self, text: str) -> Move:
        move = Move.from_uci(text)
        self.push(move)
        return move

    # ---- can this position have arisen? --------------------------------------------------------------------
    def _checkers(self, color: bool) -> list[int]:
        """Squares of the pieces giving check to `color`'s king."""
        king = self.king(color)
        return [sq for sq, code in enumerate(self.squares) if code and (code <= 6) != color
                and self._attacks(sq, king)]

    def _attacks(self, frm: int, target: int) -> bool:
        """Does the piece on `frm` attack `target`, as far as its own movement and blockers go?"""
        sq = self.squares
        code = sq[frm]
        kind = _TYPE[code]
        if kind == PAWN:
            return frm in _PAWN_ATTACKERS[code <= 6][target]
        if kind == KNIGHT:
            return frm in _KNIGHT[target]
        if kind == KING:
            return frm in _KING[target]
        orthogonal, diagonal = _RAYS[target]
        lines = (orthogonal if kind != BISHOP else ()) + (diagonal if kind != ROOK else ())
        for line in lines:
            for s_ in line:
                if s_ == frm:
                    return True
                if sq[s_]:
                    break
        return False

    def _double_check_is_possible(self, first: int, second: int) -> bool:
        """Could one move have left the king in check from both of these pieces?

        Two checks from one move need a "discovered" check, so at least one checker must be a slider; and the two
        checkers cannot stand on opposite sides of the king on one line, since neither could have got there past
        the king. This is a necessary condition, not a proof that the position is reachable: odd positions that
        pass it are accepted.
        """
        if all(_TYPE[self.squares[c]] in (PAWN, KNIGHT, KING) for c in (first, second)):
            return False
        king = self.king(self.turn)
        orthogonal, diagonal = _RAYS[king]
        opposite_lines = [(orthogonal[0], orthogonal[1]), (orthogonal[2], orthogonal[3]),
                          (diagonal[0], diagonal[3]), (diagonal[1], diagonal[2])]
        return not any(first in a and second in b or first in b and second in a for a, b in opposite_lines)

    def problems(self) -> list[str]:
        """Why this position could not have come up in a game, in words a player can read. Empty if it could."""
        found: list[str] = []
        sq = self.squares
        names = {WHITE: "White", BLACK: "Black"}
        for color, code in ((WHITE, _WHITE_KING), (BLACK, _BLACK_KING)):
            kings = sq.count(code)
            if kings == 0:
                found.append(f"{names[color]} has no king.")
            elif kings > 1:
                found.append(f"{names[color]} has more than one king.")
        if any(sq[s_] in (1, 7) for s_ in list(range(8)) + list(range(56, 64))):
            found.append("There are pawns on the first or eighth rank, where a pawn can never stand.")
        for color, offset in ((WHITE, 0), (BLACK, 6)):
            count = lambda kind: sq.count(kind + offset)  # noqa: E731
            pieces = sum(1 for code in sq if code and (code <= 6) == color)
            pawns = count(PAWN)
            # Each side starts with one queen, two rooks, two knights and one bishop per square colour; any more of a
            # kind must have been a pawn that reached the last rank.
            bishops = [s_ for s_, code in enumerate(sq) if code == BISHOP + offset]
            light = sum(1 for s_ in bishops if ((s_ & 7) + (s_ >> 3)) % 2 == 1)
            promoted = (max(0, count(QUEEN) - 1) + max(0, count(ROOK) - 2) + max(0, count(KNIGHT) - 2)
                        + max(0, light - 1) + max(0, len(bishops) - light - 1))
            if pieces > 16:
                found.append(f"{names[color]} has {pieces} pieces; there can be at most 16.")
            elif pawns > 8:
                found.append(f"{names[color]} has {pawns} pawns; there can be at most 8.")
            elif pawns + promoted > 8:
                found.append(f"{names[color]} has too many pieces for the pawns it has left: "
                             "every extra queen, rook, bishop or knight must have been a pawn.")
        if self._dropped_castling:
            found.append("Castling is allowed for a king or rook that is not on its starting square.")
        if self.ep_square is not None and not self._ep_is_geometrically_possible(self.ep_square):
            found.append(f"The en-passant square {square_name(self.ep_square)} is not possible: it must be empty, "
                         "just behind an enemy pawn that has moved two squares, on the third or sixth rank.")
        if sq.count(_WHITE_KING) == 1 and sq.count(_BLACK_KING) == 1:
            if self.is_attacked_by(self.turn, self.king(not self.turn)):
                found.append(f"The side not to move is in check, so {names[not self.turn]} could not have just moved.")
            checkers = self._checkers(self.turn)
            if len(checkers) > 2:
                found.append(f"{names[self.turn]} is in check by more than two pieces, which no single move can do.")
            elif len(checkers) == 2 and not self._double_check_is_possible(*checkers):
                found.append(f"{names[self.turn]} is in check by two pieces that no single move could have produced.")
            elif checkers and self.ep_square is not None and self._ep_is_geometrically_possible(self.ep_square):
                # the last move was a two-square pawn push, so it must account for every check
                pushed, origin = (self.ep_square - 8, self.ep_square + 8) if self.turn else (self.ep_square + 8, self.ep_square - 8)
                king = self.king(self.turn)
                explained = lambda c: c == pushed or any(origin in line and c in line and line.index(origin) < line.index(c)  # noqa: E731
                                                          for line in _RAYS[king][0] + _RAYS[king][1])
                if not all(explained(c) for c in checkers):
                    found.append(f"{names[self.turn]} is in check, but the pawn that just moved two squares cannot be the cause.")
        return found

    def is_valid(self) -> bool:
        return not self.problems()


    # ---- how a game ends ---------------------------------------------------------------------------------------
    def is_checkmate(self) -> bool:
        return self.is_check() and not self.legal_moves()

    def is_stalemate(self) -> bool:
        return not self.is_check() and not self.legal_moves()

    def _cannot_win(self, color: bool) -> bool:
        """Could `color` never checkmate, whatever the opponent does, given only the material on the board?

        Only a king, a lone minor piece, or bishops that all stand on one colour of square can fail to mate. A lone
        knight can still mate if the opponent has a piece of its own that can block its king in, and bishops can
        still mate if any pawn or knight is on the board. Where and how the pieces stand is not looked at.
        """
        sq = self.squares
        offset = 0 if color else 6
        mine = [code - offset for code in sq if code and (code <= 6) == color and _TYPE[code] != KING]
        if any(kind in (PAWN, ROOK, QUEEN) for kind in mine):
            return False
        if KNIGHT in mine:
            others_have_blockers = any(code and (code <= 6) != color and _TYPE[code] not in (KING, QUEEN) for code in sq)
            return len(mine) == 1 and not others_have_blockers
        bishops = [s_ for s_, code in enumerate(sq) if _TYPE[code] == BISHOP]
        if mine and (any(_TYPE[code] in (PAWN, KNIGHT) for code in sq)):
            return False
        colours = {((s_ & 7) + (s_ >> 3)) % 2 for s_ in bishops}
        return len(colours) <= 1

    def is_insufficient_material(self) -> bool:
        return self._cannot_win(WHITE) and self._cannot_win(BLACK)

    def is_fifty_moves(self) -> bool:
        """Fifty moves by each side without a capture or pawn move: a draw either player may claim."""
        return self.halfmove_clock >= 100 and bool(self.legal_moves())

    def _repetition_key(self) -> tuple:
        """What makes two positions the same for repetition: pieces, side to move, castling, and en passant if possible."""
        return (tuple(self.squares), self.turn, self.castling, self.ep_square if self._has_legal_ep() else None)

    def is_repetition(self, count: int = 3) -> bool:
        """Has the current position come up at least `count` times in the moves played with `push`?"""
        return bool(self._keys) and self._keys.count(self._keys[-1]) >= count

    def outcome(self, claim_draw: bool = False) -> "Outcome | None":
        """How the game has ended, or None. With `claim_draw`, also the draws a player may claim (fifty moves, threefold)."""
        if not self.legal_moves():
            return Outcome("checkmate", not self.turn) if self.is_check() else Outcome("stalemate", None)
        if self.is_insufficient_material():
            return Outcome("insufficient material", None)
        if self.halfmove_clock >= 150:
            return Outcome("seventyfive moves", None)
        if self.is_repetition(5):
            return Outcome("fivefold repetition", None)
        if claim_draw:
            if self.can_claim_fifty_moves():
                return Outcome("fifty moves", None)
            if self.can_claim_threefold_repetition():
                return Outcome("threefold repetition", None)
        return None

    def is_game_over(self, claim_draw: bool = False) -> bool:
        return self.outcome(claim_draw=claim_draw) is not None

    def can_claim_fifty_moves(self) -> bool:
        """A player may claim once fifty moves each have passed, or by announcing a move that makes it so."""
        if self.halfmove_clock < 99:
            return False
        if self.halfmove_clock >= 100 and self.legal_moves():
            return True
        for move in self.legal_moves():
            self._apply(move)
            reached = self.halfmove_clock >= 100 and bool(self.legal_moves())
            self._unapply()
            if reached:
                return True
        return False

    def can_claim_threefold_repetition(self) -> bool:
        """A player may claim if this position has come up three times, or by announcing a move that makes it so."""
        if self.is_repetition(3):
            return True
        for move in self.legal_moves():
            self._apply(move)
            repeats = self._keys.count(self._repetition_key()) >= 2
            self._unapply()
            if repeats:
                return True
        return False


    # ---- move notation -------------------------------------------------------------------------------
    def san(self, move: Move) -> str:
        """The move in standard algebraic notation, with the check or mate mark, e.g. `Nbd2`, `exd5`, `O-O`, `a8=Q+`."""
        legal = self.legal_moves()
        if move not in legal:
            raise IllegalMove(f"{move.uci()} is not legal in {self.fen()}")
        sq = self.squares
        frm, to = move.from_sq, move.to_sq
        kind = _TYPE[sq[frm]]
        if kind == KING and abs(to - frm) == 2:
            body = "O-O" if to > frm else "O-O-O"
        else:
            capture = bool(sq[to]) or (kind == PAWN and (frm & 7) != (to & 7))
            if kind == PAWN:
                body = (_FILES[frm & 7] + "x" if capture else "") + square_name(to)
                if move.promotion:
                    body += "=" + _SYMBOLS[move.promotion].upper()
            else:
                rivals = [m.from_sq for m in legal if m.to_sq == to and m.from_sq != frm and _TYPE[sq[m.from_sq]] == kind]
                where = ""
                if rivals:
                    if all(r & 7 != frm & 7 for r in rivals):
                        where = _FILES[frm & 7]
                    elif all(r >> 3 != frm >> 3 for r in rivals):
                        where = str((frm >> 3) + 1)
                    else:
                        where = square_name(frm)
                body = _SYMBOLS[kind] + where + ("x" if capture else "") + square_name(to)
        self._apply(move)
        mark = ""
        if self.is_check():
            mark = "+" if self.legal_moves() else "#"
        self._unapply()
        return body + mark

    def parse_san(self, text: str) -> Move:
        """The legal move written as `text`. Accepts `0-0`, trailing `+ # ! ?`; refuses what is ambiguous or illegal."""
        cleaned = text.strip().rstrip("+#!?").replace("0-0-0", "O-O-O").replace("0-0", "O-O")
        legal = self.legal_moves()
        sq = self.squares
        if cleaned in ("O-O", "O-O-O"):
            step = 2 if cleaned == "O-O" else -2
            found = [m for m in legal if _TYPE[sq[m.from_sq]] == KING and m.to_sq - m.from_sq == step]
        else:
            match = _SAN_PATTERN.match(cleaned)
            if not match:
                raise ValueError(f"not a move in algebraic notation: {text!r}")
            piece, file, rank, _capture, target, promotion = match.groups()
            kind = _CODE_OF_SYMBOL[piece] if piece else PAWN
            to = parse_square(target)
            found = []
            for m in legal:
                if m.to_sq != to or _TYPE[sq[m.from_sq]] != kind:
                    continue
                if file and _FILES[m.from_sq & 7] != file or rank and str((m.from_sq >> 3) + 1) != rank:
                    continue
                if (promotion.upper() if promotion else None) != (_SYMBOLS[m.promotion].upper() if m.promotion else None):
                    continue
                found.append(m)
        if not found:
            raise IllegalMove(f"{text!r} is not a legal move in {self.fen()}")
        if len(found) > 1:
            raise ValueError(f"{text!r} could mean more than one move: {', '.join(m.uci() for m in found)}")
        return found[0]

    # ---- writing the position --------------------------------------------------------------------
    def push_san(self, text: str) -> Move:
        move = self.parse_san(text)
        self.push(move)
        return move

    def has_legal_en_passant(self) -> bool:
        """Is there an en-passant capture the side to move may really make?"""
        return self._has_legal_ep()

    def _has_legal_ep(self) -> bool:
        if self.ep_square is None:
            return False
        mover = self.turn
        for move in self._pseudo_moves():
            if move.to_sq == self.ep_square and _TYPE[self.squares[move.from_sq]] == PAWN \
                    and (move.from_sq & 7) != (move.to_sq & 7) and not self.squares[move.to_sq]:
                self._apply(move)
                ok = not self.is_attacked_by(self.turn, self.king(mover))
                self._unapply()
                if ok:
                    return True
        return False

    def fen(self) -> str:
        rows = []
        for rank in range(7, -1, -1):
            row, gap = "", 0
            for file in range(8):
                code = self.squares[8 * rank + file]
                if code:
                    row += (str(gap) if gap else "") + _SYMBOLS[code]
                    gap = 0
                else:
                    gap += 1
            rows.append(row + (str(gap) if gap else ""))
        castling = "".join(ch for bit, ch in ((_WK, "K"), (_WQ, "Q"), (_BK, "k"), (_BQ, "q")) if self.castling & bit) or "-"
        ep = square_name(self.ep_square) if self._has_legal_ep() else "-"
        return f"{'/'.join(rows)} {'w' if self.turn else 'b'} {castling} {ep} {self.halfmove_clock} {self.fullmove_number}"


def perft(board: Board, depth: int) -> int:
    """Number of move sequences of exactly `depth` plies from this position."""
    return board.perft(depth)


def divide(board: Board, depth: int) -> dict[str, int]:
    """Perft split by first move, keyed by the move in UCI."""
    return board.divide(depth)


def fen_problems(text: str) -> list[str]:
    """Everything wrong with `text` as a position, in plain words; an empty list means it is a possible position."""
    try:
        return Board.lenient(text).problems()
    except InvalidFen as error:
        return [f"This is not a readable FEN: {error}."]
