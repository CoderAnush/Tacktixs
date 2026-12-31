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

Scope of this module: moves, FEN, perft. Move notation (SAN), plain-language reasons for an impossible
position, and game-end detection come with ticket #55.

## Tests

`python test_tboard.py` (about 12 s). They check, through the public interface only:

- the published perft counts for the six reference positions (the start position and the five others; depths 1 to 3 or 4);
- agreement with **python-chess** on the legal moves, the FEN and check, at every ply of 70 random
  playouts from the reference positions, of 150 real Lichess games (`C:\data\tacktixs`) and of the
  fastchess opening book;
- the per-move perft counts of the Rust engine's `go perft`;
- hand-checked castling, en passant, promotion, pin, check, mate and stalemate cases;
- that importing the board loads no GPL chess library.

Some tests skip when the data or the release engine is not on the machine. These Python tests are
not run by CI, which runs the Rust checks only.
