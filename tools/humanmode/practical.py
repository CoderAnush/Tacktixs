"""The Human Mode estimates for a candidate move: expected score, blunder risk, Move difficulty.

All of them are about a player of one rating (the **player's own rating**, on the Lichess scale)
and use two inputs per position: the engine's centipawn score of every legal move (from the
mover's side) and the opponent model's probability that a player of that rating plays each move.
The definitions are in GLOSSARY.md; the numbers below are the choices that make them computable.

* Expected score: the standard logistic of the engine score, 1 / (1 + 10^(-cp/400)). This is an
  approximation from engine centipawns, not a calibrated result predictor.
* Blunder: a move that lowers the mover's expected score by at least TAU (0.20) compared with the
  best move, e.g. from an equal position (0.50) to a clearly worse one (0.30).
* Blunder probability of a position, for a rating: the chance that a player of that rating plays a
  blunder there.
* Blunder risk of a candidate move: the chance that the player blunders on their next turn, after
  the opponent's likely reply (the line the move begins).
* Find difficulty of a candidate move: the chance that the player plays neither it nor any move
  within FIND_DELTA (0.05) of its expected score.
* Move difficulty of a candidate move: the chance that the player either fails to find the move or
  then blunders in the line, 1 - (1 - find difficulty) * (1 - blunder risk).
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence

MATE_CP = 10_000  # any forced mate is scored as this many centipawns
TAU = 0.20
FIND_DELTA = 0.05  # moves within this much expected score count as equally good (about 35 cp near equality; depth-6 scores are no more precise)


def expected_score(cp: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-max(-MATE_CP, min(MATE_CP, cp)) / 400.0))


def cp_for_score(score: float) -> float:
    """Inverse of expected_score, for 0 < score < 1."""
    return 400.0 * math.log10(score / (1.0 - score))


def blunder_probability(probs: Mapping, cps: Mapping, tau: float = TAU) -> float:
    """Chance a player with move distribution `probs` plays a move losing at least `tau`.

    `cps` holds the engine score of each evaluated move from the mover's side. Moves in `probs`
    that were not evaluated are ignored and the rest renormalised.
    """
    seen = {m: p for m, p in probs.items() if m in cps}
    total = sum(seen.values())
    if not seen or total <= 0:
        return 0.0
    best = max(expected_score(cps[m]) for m in cps)
    losing = sum(p for m, p in seen.items() if best - expected_score(cps[m]) >= tau - 1e-12)
    return losing / total


def find_difficulty(probs: Mapping, cps: Mapping, move, delta: float = FIND_DELTA) -> float:
    """How hard a move is to find: the chance the player does not play it or anything as good.

    "As good" means an expected score within `delta` of the move's own. Where many moves are
    equally good, none of them is hard to find; a lone best move that players rarely choose is.
    """
    threshold = expected_score(cps[move]) - delta
    seen = {m: p for m, p in probs.items() if m in cps}
    total = sum(seen.values())
    if total <= 0:
        return 1.0
    good = sum(p for m, p in seen.items() if expected_score(cps[m]) >= threshold - 1e-12)
    return max(0.0, 1.0 - good / total)


def line_blunder_risk(replies: Sequence[tuple[float, float]]) -> float:
    """Blunder chance on the player's next turn, averaged over the opponent's likely replies.

    `replies` is a list of (probability of the reply, blunder probability after that reply).
    Only the relative weights matter, so a truncated list of the likeliest replies is fine.
    """
    mass = sum(q for q, _ in replies)
    if mass <= 0:
        return 0.0
    return sum(q * b for q, b in replies) / mass


def move_difficulty(find: float, line_risk: float) -> float:
    return 1.0 - (1.0 - find) * (1.0 - line_risk)
