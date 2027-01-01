# tboard: the clean-room Python board

Human Mode and the frontend need a board that knows the rules of chess. This one is written from the
rules, in pure Python, with no GPL code, so the shipped package does not depend on `python-chess`
(ADR 0004, ADR 0006). `python-chess` is used **only in this folder's tests**, as an independent oracle.

```python
import tboard as tb

board = tb.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")   # or tb.Board() for the start position
board.legal_moves()          # list[tb.Move]
board.push_uci("e1g1")       # castles; raises tb.IllegalMove if not legal, ValueError if malformed
board.fen()                  # 'r3k2r/8/8/8/8/8/8/R4RK1 b kq - 1 1'
board.pop()                  # take the move back
tb.perft(board, 3)           # number of move sequences three plies deep
```

Squares are numbered as python-chess numbers them (a1 = 0 ... h8 = 63), and two behaviours are kept
the same on purpose because Human Mode was built on them: `ep_square` records the square behind any
two-square pawn move, and `fen()` writes an en-passant square only when a legal capture exists.

More of the interface:

```python
board.san(move)                   # 'Nbd2', 'exd5', 'O-O', 'a8=Q+', 'Qh4#'
board.parse_san("Nf3!?")          # the legal move; ValueError if ambiguous, IllegalMove if impossible
tb.fen_problems(text)             # plain-language reasons the position cannot exist; [] if it can
board.problems(); board.is_valid()
board.is_checkmate(); board.is_stalemate(); board.is_insufficient_material()
board.outcome(claim_draw=True)    # Outcome("checkmate", winner) ... or None while the game goes on
board.is_repetition(3)            # counts positions reached with push(), not positions found by search
```

`fen_problems` is for positions that may not exist yet, such as ones a user sets up piece by piece; it also
says what is wrong with unreadable text. It accepts odd positions that no game could reach, such as a rook
and a pawn both checking a king, when python-chess does; it refuses what python-chess refuses.

Scope of this module: moves, notation, validity and game end. Human Mode runs on it (ticket #56): `recommend`, the assessor, the predictor, `uci_client` and `uci_front`.

## Tests

`python test_tboard.py`, `test_notation.py`, `test_validity.py` and `test_game_end.py` (about a minute in all).
They check, through the public interface only:

- the published perft counts for the six reference positions (every depth the Rust engine checks, up to 4.9 million positions);
- agreement with **python-chess** (tests only) on legal moves, FEN and check at every ply of random playouts,
  150 real Lichess games and the fastchess opening book; and the per-move perft counts of the Rust engine;
- notation: 300 real Lichess games (10,000+ moves) are written back exactly as Lichess wrote them, and random
  playouts match python-chess;
- validity: hand-checked reasons, and agreement with python-chess's verdict on thousands of deliberately damaged
  positions (a one-off run of 90,000 over three seeds had no disagreement);
- game end: hand-checked endings, and agreement with python-chess on random playouts that shuffle to force
  repetitions and on random material for dead positions;
- that importing the board loads no GPL chess library.

Some tests skip when the data or the release engine is not on the machine. These Python tests are
not run by CI, which runs the Rust checks only.
