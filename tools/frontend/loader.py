"""Reading a position or a game from text a person pasted or opened, and writing one back out. No Streamlit in here.

    read_text(text) -> Loaded(root, moves, notes)      a FEN, or the first game's main line of a PGN
    to_pgn(root, moves) -> str                         a PGN that read_text reads back to the same position
    LoadError                                          with a reason a person can act on

What is accepted: a FEN; a PGN with or without tags (a `[FEN]` tag with `[SetUp "1"]` starts from that position).
Comments, variations, move-number marks, NAGs (`$1`), `!`/`?` marks and the result are skipped. Only standard chess,
and only text: a link to a game site is refused, not followed.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

MAX_CHARS = 2_000_000
LINK = re.compile(r"(https?://|www\.)|\b(lichess\.org|chess\.com|chess24\.com|chesstempo\.com)\b", re.I)
TAG = re.compile(r'^\s*\[\s*([A-Za-z0-9_]+)\s+"((?:[^"\\]|\\.)*)"\s*\]\s*$')
RESULT = {"1-0", "0-1", "1/2-1/2", "*"}
MOVE_NUMBER = re.compile(r"^\d+\.(\.\.)?$|^\d+\.{1,3}(?=[A-Za-z])")


class LoadError(ValueError):
    """The text is not a position or game this page can open; the message says why."""


@dataclass(frozen=True)
class Loaded:
    root: str                      # the FEN the game starts from
    moves: tuple[str, ...]         # the main line, as UCI
    notes: tuple[str, ...] = field(default=())   # things skipped or ignored, in words, for the person to see


def looks_like_fen(text: str) -> bool:
    first = text.strip().splitlines()[0] if text.strip() else ""
    parts = first.split()
    return 4 <= len(parts) <= 6 and parts[0].count("/") == 7 and parts[1] in ("w", "b")


def _clean(movetext: str) -> tuple[str, bool]:
    """Movetext without comments or variations, reading left to right so that whichever starts first wins
    (a `{` inside a `;` comment is not a comment, a `;` inside braces is not either). Also says if a variation was cut."""
    out: list[str] = []
    depth, found, i, n = 0, False, 0, len(movetext)
    while i < n:
        ch = movetext[i]
        if ch == "{":
            end = movetext.find("}", i)
            i = n if end < 0 else end + 1
            out.append(" ")
            continue
        if ch == ";":
            end = movetext.find("\n", i)
            i = n if end < 0 else end
            continue
        if ch == "(":
            depth, found = depth + 1, True
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
        i += 1
    return "".join(out), found


def _first_game(text: str) -> tuple[dict[str, str], str, bool]:
    """(tags, movetext, there_are_more_games) for the first game in `text`."""
    tags: dict[str, str] = {}
    move_lines: list[str] = []
    more = False
    for line in text.splitlines():
        match = TAG.match(line)
        if match and not move_lines:
            tags[match.group(1)] = match.group(2).replace('\\"', '"').replace("\\\\", "\\")
        elif match and move_lines:
            more = True
            break
        elif line.lstrip().startswith("%"):
            continue
        elif line.strip():
            move_lines.append(line)
    return tags, "\n".join(move_lines), more


def _without_tag_lines(text: str) -> str:
    """The text minus its PGN tag pairs: an export names its own site in [Site] or [Link], which is a label, not a link to open."""
    return "\n".join(line for line in text.splitlines() if not TAG.match(line))


def read_text(text: str) -> Loaded:
    if not isinstance(text, str) or not text.strip():
        raise LoadError("There is nothing to open: the text is empty.")
    if len(text) > MAX_CHARS:
        raise LoadError("That text is too long to open here.")
    text = text.lstrip("\ufeff")
    if LINK.search(_without_tag_lines(text)):
        raise LoadError("Links to game sites are not opened. Paste the FEN or the PGN text itself.")
    if looks_like_fen(text):
        fen = " ".join(text.split()[:6])
        problems = tb.fen_problems(fen)
        if problems:
            raise LoadError("That position cannot exist: " + " ".join(problems))
        return Loaded(tb.Board(fen).fen(), ())
    return _read_pgn(text)


def _read_pgn(text: str) -> Loaded:
    tags, body, more = _first_game(text)
    notes: list[str] = []
    variant = tags.get("Variant", "").strip().lower()
    if variant and variant not in ("standard", "chess", "from position"):
        raise LoadError(f"Only standard chess can be opened, and this game is {tags['Variant']!r}.")
    root = tb.STARTING_FEN
    if "FEN" in tags:
        problems = tb.fen_problems(tags["FEN"])
        if problems:
            raise LoadError("The game's starting position cannot exist: " + " ".join(problems))
        root = tb.Board(tags["FEN"]).fen()
    body, had_variations = _clean(body)
    if had_variations:
        notes.append("Variations were skipped; only the main line is opened.")
    if more:
        notes.append("The text holds more than one game; only the first is opened.")
    body = re.sub(r"\$\d+", " ", body)                        # numeric annotation glyphs
    board = tb.Board(root)
    moves: list[str] = []
    for raw in body.split():
        if raw in RESULT:
            break
        token = re.sub(r"^\d+\.(\.\.)?", "", raw) if MOVE_NUMBER.match(raw) or re.match(r"^\d+\.", raw) else raw
        token = token.strip()
        if not token or re.fullmatch(r"\d+\.*", token):
            continue
        if token in RESULT:
            break
        token = token.rstrip("!?")
        try:
            move = board.parse_san(token)
        except tb.IllegalMove:
            raise LoadError(f"Move {len(moves) + 1} ({token}) is not legal in the position it was played in.") from None
        except ValueError as error:
            if not moves and not tags:
                raise LoadError("That is neither a FEN nor a PGN this page can read.") from None
            raise LoadError(f"Could not read move {len(moves) + 1} ({token}): {error}") from None
        board.push(move)
        moves.append(move.uci())
    if not moves and not tags and "FEN" not in tags:
        raise LoadError("That is neither a FEN nor a PGN this page can read.")
    return Loaded(root, tuple(moves), tuple(notes))


def to_pgn(root: str, moves: list[str] | tuple[str, ...]) -> str:
    """The game as a PGN: standard headers, a [FEN] tag when it does not start from the usual position, the main line."""
    board = tb.Board(root)
    start = board.copy()
    pieces: list[str] = []
    number = int(start.fen().split()[-1])
    for index, uci in enumerate(moves):
        move = tb.Move.from_uci(uci)
        label = board.san(move)
        if board.turn:
            pieces.append(f"{number}. {label}")
        elif index == 0:
            pieces.append(f"{number}... {label}")
        else:
            pieces.append(label)
        board.push(move)
        if board.turn:
            number += 1
    outcome = board.outcome()
    result = outcome.result() if outcome is not None else "*"
    headers = [("Event", "Analysis"), ("Site", "?"), ("Date", "????.??.??"), ("Round", "?"), ("White", "?"),
               ("Black", "?"), ("Result", result)]
    if root != tb.STARTING_FEN:
        headers += [("SetUp", "1"), ("FEN", root)]
    lines, line = [], ""
    for word in pieces + [result]:
        if line and len(line) + 1 + len(word) > 80:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    return "\n".join(f'[{key} "{value}"]' for key, value in headers) + "\n\n" + "\n".join(lines) + "\n"
