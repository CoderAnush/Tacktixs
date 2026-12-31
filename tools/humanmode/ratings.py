"""Ratings on other scales, converted to the Lichess scale at the edge.

The models were trained on Lichess games, so every rating that reaches them is a Lichess rating.
There is **no official conversion**: Lichess's own rating page says ratings cannot be compared
between pools. What this module offers is therefore explicit and labelled:

* "lichess": used as given.
* "chesscom": a community rule of thumb, Lichess about 200 points above Chess.com (forum analyses
  on lichess.org report 100 to 400 depending on level and time control; it is largest at low
  ratings). Approximate, and the note says so.
* any other scale (FIDE, USCF, ...): refused unless the caller supplies a table of
  [their rating, Lichess rating] points, which is interpolated linearly and clamped at its ends.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

CHESSCOM_TO_LICHESS = 200
MIN_RATING, MAX_RATING = 100, 4000


@dataclass(frozen=True)
class Conversion:
    rating: int  # on the Lichess scale
    note: str    # states the scale and any conversion applied
    detail: str = ""   # what was converted, e.g. "Chess.com 1300 was taken as Lichess 1500" (empty if nothing)
    caveat: str = ""   # how much to trust the conversion, stated once however many ratings use it


def _check(rating) -> float:
    if isinstance(rating, bool) or not isinstance(rating, (int, float)) or not math.isfinite(rating):
        raise ValueError(f"a rating must be a number, got {rating!r}")
    if not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"a rating must be between {MIN_RATING} and {MAX_RATING}, got {rating!r}")
    return float(rating)


def to_lichess(rating, scale: str = "lichess", table: list | None = None) -> Conversion:
    value = _check(rating)
    scale = str(scale).strip().lower()
    if table is not None:
        return _from_table(value, scale, table)
    if scale == "lichess":
        return Conversion(round(value), "Ratings are on the Lichess scale.")
    if scale == "chesscom":
        converted = round(value + CHESSCOM_TO_LICHESS)
        detail = f"Chess.com {round(value)} was taken as Lichess {converted}"
        caveat = (f"a community rule of thumb (+{CHESSCOM_TO_LICHESS}), not an official conversion; the true "
                  "gap varies with level and time control")
        return Conversion(converted, f"Ratings are on the Lichess scale. {detail}: {caveat}.", detail, caveat)
    raise ValueError(f"no conversion for the {scale!r} scale: give a conversion table of "
                     "[your rating, Lichess rating] points, or give Lichess ratings")


def _from_table(value: float, scale: str, table: list) -> Conversion:
    points = [(float(a), float(b)) for a, b in table]
    if len(points) < 2 or any(points[i][0] >= points[i + 1][0] for i in range(len(points) - 1)):
        raise ValueError("a conversion table needs at least two points with increasing ratings")
    lo, hi = points[0], points[-1]
    outside = value < lo[0] or value > hi[0]
    if value <= lo[0]:
        converted = lo[1]
    elif value >= hi[0]:
        converted = hi[1]
    else:
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x0 <= value <= x1:
                converted = y0 + (y1 - y0) * (value - x0) / (x1 - x0)
                break
    detail = f"{scale} {round(value)} was taken as Lichess {round(converted)}"
    if outside:
        detail += " (outside the table's range, so the nearest end was used)"
    caveat = "using the conversion table you supplied"
    return Conversion(round(converted), f"Ratings are on the Lichess scale. {detail}, {caveat}.", detail, caveat)
