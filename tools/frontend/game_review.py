"""Game review: mark each move one side played as the Objective best move, the Practical move, a Blunder or neither.

    review_game(root, moves, white, my_rating, opponent_rating, *, assessor, scale, candidates, cancel, progress) -> Review

For every position where the chosen side was to move, Human Mode's candidates are computed at that player's rating (the
reviewed side's rating is always `my_rating`, the other side's `opponent_rating`), and the move played is compared:

    Objective best           its engine score is the best of all moves
    Practical move           it is Human Mode's top candidate (the best practical score)
    Blunder                  it gives up at least `practical.TAU` (a fifth of a point) of expected score against the best move
    Other                    none of these

A move can be both the Objective best move and the Practical move. These are estimates from models, not verdicts; the
summary says so. Each position costs a full Human Mode answer, so a review is a background job (`ReviewJob`) that reports
progress and can be cancelled. Nothing is stored or sent anywhere.

No Streamlit in here. For analysis and study only; not for assistance in live rated games.
"""
from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
for folder in (HERE.parents[0] / "humanmode", HERE.parents[0] / "board"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import practical as pr  # noqa: E402
import ratings  # noqa: E402
import tboard as tb  # noqa: E402

BLUNDER_LOSS = pr.TAU   # expected score given up against the best move, from the glossary: a fifth of a point
BEST_AND_PRACTICAL = "Objective best and Practical move"
OBJECTIVE_BEST = "Objective best move"
PRACTICAL = "Practical move"
BLUNDER = "Blunder"
OTHER = "Other"
LABELS = (BEST_AND_PRACTICAL, OBJECTIVE_BEST, PRACTICAL, BLUNDER, OTHER)
MAX_LOSS = 0.10      # the candidates are the moves within this much expected score of the best, as in Human Mode


class Cancelled(Exception):
    """The review was cancelled before it finished."""


@dataclass(frozen=True)
class MoveMark:
    ply: int               # 1-based count of half-moves from the start of the game
    number: str            # "12." for White, "12..." for Black
    san: str               # the move played
    label: str
    loss: float            # expected score given up against the best move, 0 to 1
    best_san: str          # the Objective best move here
    practical_san: str     # Human Mode's Practical move here


@dataclass(frozen=True)
class Review:
    white: bool
    my_rating: int         # Lichess scale
    opponent_rating: int   # Lichess scale
    scale_note: str
    marks: tuple[MoveMark, ...]

    def counts(self) -> dict[str, int]:
        return {label: sum(1 for m in self.marks if m.label == label) for label in LABELS}

    def summary(self) -> str:
        c = self.counts()
        side = "White" if self.white else "Black"
        return (f"As {side} at {self.my_rating} against {self.opponent_rating} (Lichess scale), {len(self.marks)} moves "
                f"marked: {c[BEST_AND_PRACTICAL]} objective best and practical, {c[OBJECTIVE_BEST]} objective best "
                f"only, {c[PRACTICAL]} practical only, {c[BLUNDER]} blunder{'' if c[BLUNDER] == 1 else 's'}, "
                f"{c[OTHER]} other. These are estimates from the engine and the Opponent model, not verdicts.")


def _label(is_best: bool, is_practical: bool, loss: float) -> str:
    if is_best and is_practical:
        return BEST_AND_PRACTICAL
    if is_best:
        return OBJECTIVE_BEST
    if is_practical:
        return PRACTICAL
    return BLUNDER if loss >= BLUNDER_LOSS - 1e-12 else OTHER


def review_game(root: str, moves, white: bool, my_rating, opponent_rating, *, assessor, scale: str = "lichess",
                candidates: int = 3, cancel: Callable[[], bool] = lambda: False,
                progress: Callable[[int, int], None] = lambda done, total: None) -> Review:
    mine, theirs = ratings.to_lichess(my_rating, scale), ratings.to_lichess(opponent_rating, scale)
    board = tb.Board(root)
    plan = []    # (ply, board before the move, the move) for the reviewed side
    for ply, uci in enumerate(moves, 1):
        move = tb.Move.from_uci(uci)
        if not board.is_legal(move):
            raise ValueError(f"move {ply} ({uci}) is not legal in the position it was played in")
        if board.turn == white:
            plan.append((ply, board.copy(), uci))
        board.push(move)
    if not plan:
        raise ValueError(f"the game has no moves of {'White' if white else 'Black'} to review")
    total = len(plan)
    progress(0, total)
    marks = []
    for done, (ply, before, uci) in enumerate(plan):
        if cancel():
            raise Cancelled()
        found = assessor.assess(before, mine.rating, theirs.rating, top=candidates, max_loss=MAX_LOSS)
        if cancel():
            raise Cancelled()
        by_move = {c.move: c for c in found}
        if uci not in by_move:
            by_move[uci] = assessor.assess(before, mine.rating, theirs.rating, moves=[uci])[0]
        played = by_move[uci]
        best = max(found, key=lambda c: c.cp)
        practical = max(found, key=lambda c: c.practical_score)
        loss = max(0.0, pr.expected_score(best.cp) - played.expected_score)
        is_best = played.cp >= best.cp
        label = _label(is_best, uci == practical.move, loss)
        number = f"{(ply + 1) // 2}." if white else f"{ply // 2}..."
        marks.append(MoveMark(ply, number, before.san(tb.Move.from_uci(uci)), label, loss,
                              before.san(tb.Move.from_uci(best.move)), before.san(tb.Move.from_uci(practical.move))))
        progress(done + 1, total)
    note = "Ratings are on the Lichess scale." + (f" {mine.detail}: {mine.caveat}." if mine.detail else "")
    return Review(white, mine.rating, theirs.rating, note, tuple(marks))


class ReviewJob:
    """Runs `work(cancel, progress)` on a thread so the page stays usable; the page reads its state and may cancel it."""

    def __init__(self, work: Callable) -> None:
        self._work, self._stop, self._lock = work, threading.Event(), threading.Lock()
        self._progress, self.result, self.error, self.cancelled = (0, 0), None, None, False
        self._thread = threading.Thread(target=self._run, daemon=True, name="game-review")

    def start(self) -> "ReviewJob":
        self._thread.start()
        return self

    def _set_progress(self, done: int, total: int) -> None:
        with self._lock:
            self._progress = (done, total)

    def _run(self) -> None:
        try:
            result = self._work(self._stop.is_set, self._set_progress)
        except Cancelled:
            self.cancelled = True
        except Exception as error:  # noqa: BLE001 - whatever went wrong becomes the message the page shows
            self.error = str(error) or type(error).__name__
        else:
            self.result = result

    @property
    def progress(self) -> tuple[int, int]:
        with self._lock:
            return self._progress

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def cancel(self) -> None:
        self._stop.set()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)
