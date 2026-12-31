"""Human Mode: ranked Practical move candidates for a position.

    recommend(position, my_rating, opponent_rating, time_control=None, *, assessor, ...)

returns the engine's best few moves (those within `max_loss` of the best expected score), each with
the engine's evaluation, its **practical score** (expected score against the Opponent model: the
opponent's likely replies, then the player's own next move drawn from the model at the player's
rating), blunder risk and Move difficulty, ranked by practical score. Definitions: GLOSSARY.md,
practical.py and assessor.py.

Ratings are Lichess ratings. Other scales are converted at the edge (ratings.py) and the output
states the scale and any conversion. The time control is validated and echoed but not used: neither
the engine search nor the Opponent model takes a clock in this version, and the output says so.

For analysis and study only; not for assistance in live rated games.

Command line (the same behaviour):

    python recommend.py --fen "<FEN>" --my-rating 1500 --opponent-rating 1700 \\
        [--scale lichess|chesscom|NAME --scale-table table.json] [--time-control 300+3] \\
        [--candidates 5] [--max-loss 0.10] [--json] \\
        --engine tacktixs.exe --net net.nnue --model opponent.pt
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import chess

import ratings

FITTED_RANGE = (800, 2600)  # rating range the models saw in training
TIME_CONTROL = re.compile(r"^(\d+)(?:\+(\d+))?$")
ARTIFACTS = Path(__file__).resolve().parent / "artifacts"


PROBLEMS = {  # python-chess's position status flags, in plain words
    "EMPTY_BOARD": "the board is empty",
    "MISSING_KING": "a side has no king",
    "TOO_MANY_KINGS": "a side has more than one king",
    "PAWNS_ON_BACKRANK": "a pawn is on the first or last rank",
    "INVALID_CASTLING_RIGHTS": "castling rights do not match the king and rook squares",
    "INVALID_EP_SQUARE": "the en passant square is impossible",
    "OPPOSITE_CHECK": "the side that is not to move is in check",
    "IMPOSSIBLE_CHECK": "the check could not have arisen in a real game",
    "TOO_MUCH_MATERIAL": "a side has more pieces or pawns than is possible",
}


class InvalidPosition(ValueError):
    """The position cannot be recommended on (malformed, impossible or already finished)."""


@dataclass(frozen=True)
class Recommendation:
    move: str                     # UCI text
    san: str
    engine_cp: int                # engine score from the mover's side; +-10000 means a forced mate
    engine_expected_score: float
    practical_score: float        # expected score against the Opponent model
    play_probability: float       # how likely a player of this rating is to play it
    blunder_risk: float
    difficulty: float             # Move difficulty


@dataclass
class Recommendations:
    position: str
    my_rating: int                # Lichess scale
    opponent_rating: int          # Lichess scale
    scale: str = "lichess"
    scale_note: str = ""
    time_control: dict | None = None
    candidates: list[Recommendation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def parse_position(position) -> chess.Board:
    if isinstance(position, chess.Board):
        board = position.copy()
    else:
        try:
            board = chess.Board(str(position))
        except ValueError as error:
            raise InvalidPosition(f"{str(position)!r} is not a valid FEN: {error}") from None
    status = board.status()
    if status != chess.STATUS_VALID:
        problems = "; ".join(f"{s.name}: {PROBLEMS[s.name]}" if s.name in PROBLEMS else s.name
                             for s in chess.Status if s.value and s.value & (s.value - 1) == 0 and status & s)
        raise InvalidPosition(f"the position is not a legal chess position ({problems})")
    if board.is_game_over():
        reason = ("checkmate" if board.is_checkmate() else "stalemate" if board.is_stalemate()
                  else "a drawn position (insufficient material or a draw rule)")
        raise InvalidPosition(f"the game is over ({reason}); there is no move to recommend")
    return board


def parse_time_control(text) -> dict | None:
    if text is None:
        return None
    match = TIME_CONTROL.match(str(text).strip())
    if not match:
        raise ValueError(f"time control must look like 300+3 (seconds + increment) or 300, got {text!r}")
    return {"base_seconds": int(match.group(1)), "increment_seconds": int(match.group(2) or 0)}


def recommend(position, my_rating, opponent_rating, time_control=None, *, assessor, scale: str = "lichess",
              scale_table: list | None = None, candidates: int = 5, max_loss: float = 0.10) -> Recommendations:
    board = parse_position(position)
    mine = ratings.to_lichess(my_rating, scale, scale_table)
    theirs = ratings.to_lichess(opponent_rating, scale, scale_table)
    clock = parse_time_control(time_control)
    details = [d for d in (mine.detail and f"yours: {mine.detail}", theirs.detail and f"opponent's: {theirs.detail}") if d]
    note = "Ratings are on the Lichess scale." + (f" {'; '.join(details)} ({mine.caveat})." if details else "")
    out = Recommendations(board.fen(), mine.rating, theirs.rating, "lichess", note, clock)
    for label, rating in (("your", mine.rating), ("the opponent's", theirs.rating)):
        if not FITTED_RANGE[0] <= rating <= FITTED_RANGE[1]:
            out.warnings.append(f"{label} rating {rating} is outside {FITTED_RANGE[0]}-{FITTED_RANGE[1]}, "
                                "the range the models were fitted on; treat the estimates with more caution")
    if clock is not None:
        out.warnings.append("the time control is not used: neither the engine search nor the Opponent "
                            "model takes a clock in this version")
    assessed = assessor.assess(board, mine.rating, theirs.rating, top=candidates, max_loss=max_loss)
    for c in sorted(assessed, key=lambda c: -c.practical_score):
        out.candidates.append(Recommendation(
            c.move, board.san(chess.Move.from_uci(c.move)), c.cp, c.expected_score, c.practical_score,
            c.play_probability, c.blunder_risk, c.difficulty))
    return out


def format_text(result: Recommendations) -> str:
    def engine(cp: int) -> str:
        return "mate" if abs(cp) >= 10_000 else f"{cp / 100:+.2f}"

    lines = [f"Position: {result.position}",
             f"Ratings on the Lichess scale: you {result.my_rating}, opponent {result.opponent_rating}",
             result.scale_note, "",
             f"{'#':>2}  {'move':<8}{'engine':>8}{'practical':>11}{'blunder risk':>14}{'difficulty':>12}{'p(play)':>9}"]
    for i, c in enumerate(result.candidates, 1):
        lines.append(f"{i:>2}  {c.san:<8}{engine(c.engine_cp):>8}{c.practical_score:>11.3f}"
                     f"{c.blunder_risk:>14.3f}{c.difficulty:>12.3f}{c.play_probability:>9.3f}")
    lines += [""] + [f"warning: {w}" for w in result.warnings]
    lines.append("For analysis and study only; not for use during live rated games.")
    return "\n".join(lines)


class LazyAssessor:
    """Builds the real engine and models on first use, so a rejected request costs nothing."""

    def __init__(self, args) -> None:
        self.args, self._inner = args, None

    def assess(self, *a, **kw):
        if self._inner is None:
            import assessor as asr
            import blunder_map
            import predictor
            import uci_client
            args = self.args
            engine = uci_client.Engine(str(args.engine), depth=args.depth, eval_file=str(args.net))
            model = predictor.OpponentPredictor.from_files(args.model, args.calibration, args.device)
            coefficients = json.loads(Path(args.blunder_map).read_text())["coefficients"]
            self._inner = asr.Assessor(engine, model, blunder_map=blunder_map.as_function(coefficients))
        return self._inner.assess(*a, **kw)

    def close(self) -> None:
        if self._inner is not None:
            self._inner.engine.close()


def main(argv=None, assessor=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fen", required=True)
    ap.add_argument("--my-rating", type=float, required=True)
    ap.add_argument("--opponent-rating", type=float, required=True)
    ap.add_argument("--scale", default="lichess")
    ap.add_argument("--scale-table", type=Path, help='JSON: [[their rating, Lichess rating], ...]')
    ap.add_argument("--time-control")
    ap.add_argument("--candidates", type=int, default=5)
    ap.add_argument("--max-loss", type=float, default=0.10)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--engine", type=Path)
    ap.add_argument("--net", type=Path)
    ap.add_argument("--model", type=Path)
    ap.add_argument("--calibration", type=Path, default=ARTIFACTS / "calibration.json")
    ap.add_argument("--blunder-map", type=Path, default=ARTIFACTS / "blunder-map.json")
    ap.add_argument("--depth", type=int, default=6)
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args(argv)
    if assessor is None:
        missing = [n for n in ("engine", "net", "model") if getattr(args, n) is None]
        if missing:
            ap.error("the real engine needs --engine, --net and --model (missing: " + ", ".join(missing) + ")")
        assessor = LazyAssessor(args)
    try:
        table = json.loads(args.scale_table.read_text()) if args.scale_table else None
        result = recommend(args.fen, args.my_rating, args.opponent_rating, args.time_control,
                           assessor=assessor, scale=args.scale, scale_table=table,
                           candidates=args.candidates, max_loss=args.max_loss)
    except ValueError as error:  # InvalidPosition is a ValueError
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if hasattr(assessor, "close"):
            assessor.close()
    print(json.dumps(result.to_dict(), indent=2) if args.json else format_text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
