"""Human Mode as a UCI program, so a chess GUI can show its advice.

    python uci_front.py

Point a GUI at a launcher for this script (see README.md). The advice is for **analysis and
study**, not for assistance in live rated games. The GUI sets the player's and the opponent's
rating, the rating scale and the time control as UCI options; for each `go` the program answers
with one `info` line per candidate move (the engine's score and the move), `info string` lines
carrying the Human Mode estimates, and `bestmove`: the Practical move. A position with no move to
recommend gets `bestmove 0000` and a reason.

Limits: `go` ignores the clock and the search limits the GUI sends (the engine runs at the Depth
option); `stop` cannot interrupt an answer in progress (a few seconds); `ponder` is not supported.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import recommend as rec

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402  (the clean-room board; python-chess is not used at run time)

NAME = "Tacktixs Human Mode 0.1.0"
AUTHOR = "the Tacktixs authors"

# name, type, default, extras
OPTIONS = [
    ("PlayerRating", "spin", 1500, "min 100 max 4000"),
    ("OpponentRating", "spin", 1500, "min 100 max 4000"),
    ("TimeControl", "string", "", ""),
    ("RatingScale", "combo", "lichess", "var lichess var chesscom"),
    ("MultiPV", "spin", 3, "min 1 max 8"),
    ("Depth", "spin", 6, "min 1 max 12"),
    ("EnginePath", "string", "", ""),
    ("EvalFile", "string", "", ""),
    ("OpponentModel", "string", "", ""),
]
SPIN = {name: (int(lo), int(hi)) for name, kind, _, extra in OPTIONS if kind == "spin"
        for lo, hi in [(extra.split()[1], extra.split()[3])]}


def real_factory(options: dict):
    """The real engine and models, built when the first `go` needs them."""
    missing = [n for n in ("EnginePath", "EvalFile", "OpponentModel") if not options[n]]
    if missing:
        raise RuntimeError("set the options " + ", ".join(missing) + " first")
    return rec.LazyAssessor(SimpleNamespace(
        engine=options["EnginePath"], net=options["EvalFile"], model=options["OpponentModel"],
        calibration=rec.ARTIFACTS / "calibration.json", blunder_map=rec.ARTIFACTS / "blunder-map.json",
        depth=options["Depth"], device="cpu"))


class Session:
    def __init__(self, out, factory) -> None:
        self.out, self.factory = out, factory
        self.lock = threading.Lock()
        self.options = {name: default for name, _, default, _ in OPTIONS}
        self.board: tb.Board | None = tb.Board()
        self.position_error = ""
        self.assessor = None
        self.assessor_key = None
        self.worker: threading.Thread | None = None

    def say(self, line: str) -> None:
        with self.lock:
            self.out.write(line + "\n")
            self.out.flush()

    def error(self, text: str) -> None:
        self.say(f"info string error: {text}")

    # -- commands ---------------------------------------------------------------------------

    def uci(self) -> None:
        self.say(f"id name {NAME}")
        self.say(f"id author {AUTHOR}")
        for name, kind, default, extra in OPTIONS:
            shown = default if default != "" else "<empty>"
            self.say(f"option name {name} type {kind} default {shown}" + (f" {extra}" if extra else ""))
        self.say("uciok")

    def setoption(self, rest: str) -> None:
        head, _, value = rest.partition(" value ")
        name = head.removeprefix("name").strip()
        known = {n: kind for n, kind, _, _ in OPTIONS}
        key = next((n for n in known if n.lower() == name.lower()), None)
        if key is None:
            return
        value = value.strip()
        try:
            if known[key] == "spin":
                number = int(value)
                lo, hi = SPIN[key]
                if not lo <= number <= hi:
                    raise ValueError(f"{key} must be between {lo} and {hi}")
                self.options[key] = number
            elif key == "RatingScale":
                if value.lower() not in ("lichess", "chesscom"):
                    raise ValueError("RatingScale must be lichess or chesscom")
                self.options[key] = value.lower()
            elif key == "TimeControl":
                rec.parse_time_control(value or None)
                self.options[key] = value
            else:
                self.options[key] = value
        except ValueError as exc:
            self.error(f"option {key}: {exc}")

    def position(self, rest: str) -> None:
        words = rest.split()
        self.position_error = ""
        try:
            if words[:1] == ["startpos"]:
                board, moves = tb.Board(), words[2:] if words[1:2] == ["moves"] else []
            elif words[:1] == ["fen"]:
                at = words.index("moves") if "moves" in words else len(words)
                board, moves = tb.Board.lenient(" ".join(words[1:at])), words[at + 1:]
            else:
                raise ValueError(f"cannot read the position {rest!r}")
        except ValueError as exc:
            self.board, self.position_error = None, f"{exc}" if "cannot read" in str(exc) else f"not a valid FEN: {exc}"
            return
        for move in moves:
            try:
                board.push_uci(move)
            except ValueError:
                self.board, self.position_error = None, f"illegal move {move} in the move list"
                return
        self.board = board

    def go(self) -> None:
        board, problem = self.board, self.position_error
        options = dict(self.options)
        if board is None:
            self.error(problem or "no position")
            self.say("bestmove 0000")
            return
        try:
            result = rec.recommend(board, options["PlayerRating"], options["OpponentRating"],
                                   options["TimeControl"] or None, assessor=self._assessor(options),
                                   scale=options["RatingScale"], candidates=options["MultiPV"])
        except Exception as exc:  # whatever went wrong, the GUI is owed a bestmove
            self.error(f"{type(exc).__name__}: {exc}" if not isinstance(exc, (ValueError, RuntimeError)) else str(exc))
            self.say("bestmove 0000")
            return
        for i, c in enumerate(result.candidates, 1):
            cp = max(-10_000, min(10_000, c.engine_cp))
            self.say(f"info depth {options['Depth']} multipv {i} score cp {cp} pv {c.move}")
        for c in result.candidates:
            self.say(f"info string {c.san}: practical {c.practical_score:.3f}, blunder risk "
                     f"{c.blunder_risk:.3f}, difficulty {c.difficulty:.3f}, p(play) {c.play_probability:.3f}, "
                     f"engine {c.engine_cp / 100:+.2f}")
        self.say(f"info string {result.scale_note}")
        for warning in result.warnings:
            self.say(f"info string warning: {warning}")
        self.say(f"bestmove {result.candidates[0].move}")

    def _assessor(self, options: dict):
        key = tuple(options[n] for n in ("EnginePath", "EvalFile", "OpponentModel", "Depth"))
        if self.assessor is None or key != self.assessor_key:
            self.close()
            self.assessor, self.assessor_key = self.factory(options), key
        return self.assessor

    def close(self) -> None:
        if self.assessor is not None and hasattr(self.assessor, "close"):
            self.assessor.close()
        self.assessor = self.assessor_key = None

    def wait(self) -> None:
        if self.worker is not None:
            self.worker.join()


def run(stdin, stdout, factory=real_factory) -> None:
    session = Session(stdout, factory)
    try:
        for raw in stdin:
            command, _, rest = raw.strip().partition(" ")
            if command == "quit":
                break
            if command == "uci":
                session.uci()
            elif command == "isready":
                session.say("readyok")
            elif command == "setoption":
                session.setoption(rest)
            elif command == "ucinewgame":
                session.board, session.position_error = tb.Board(), ""
            elif command == "position":
                session.position(rest)
            elif command == "go":
                session.wait()
                session.worker = threading.Thread(target=session.go, daemon=True)
                session.worker.start()
            # stop, ponderhit, debug and anything unknown: ignored, as UCI asks
    finally:
        session.wait()
        session.close()


def main() -> int:
    run(sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
