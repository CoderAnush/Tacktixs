"""Draws docs/assets/tacktixs-demo.gif: a game replayed move by move with Tacktixs' own evaluation bar.

The game is Morphy's "Opera Game" (Paris, 1858; the moves are public domain). Every move is played on the in-house
board (`tools/board/tboard.py`) and every position is scored by the real engine, so the bar is Engine Mode's answer,
not an illustration. Development tooling only: it needs Pillow and a Windows font with chess glyphs, and is not part
of the release package.

    python tools/readme/make_demo_gif.py --engine <tacktixs.exe> --net <net1.nnue> --out docs/assets/tacktixs-demo.gif
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "board"))
sys.path.insert(0, str(ROOT / "tools" / "humanmode"))
import tboard as tb  # noqa: E402
from practical import MATE_CP, expected_score  # noqa: E402
from uci_client import Engine  # noqa: E402

OPERA_GAME = ("1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5 "
              "10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8#")
GLYPH = {"k": "\u265a", "q": "\u265b", "r": "\u265c", "b": "\u265d", "n": "\u265e", "p": "\u265f"}

SQ, LEFT, TOP = 52, 28, 70          # square size and the board's top-left corner
W, H = 720, 540
BG, PANEL, TEXT, MUTED, ACCENT = (22, 21, 18), (34, 33, 29), (236, 233, 226), (150, 146, 138), (120, 200, 140)
LIGHT, DARK, LAST = (240, 217, 181), (181, 136, 99), (205, 210, 106)


def fonts():
    sym = "C:/Windows/Fonts/seguisym.ttf"
    return {"piece": ImageFont.truetype(sym, 40), "title": ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 26),
            "text": ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 16), "bold": ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 18),
            "big": ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 34), "mid": ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 24), "small": ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 13),
            "coord": ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 11)}


def pieces(fen: str) -> dict[tuple[int, int], str]:
    found = {}
    for rank, row in enumerate(fen.split()[0].split("/")):
        file = 0
        for ch in row:
            if ch.isdigit():
                file += int(ch)
            else:
                found[(file, rank)] = ch
                file += 1
    return found


def draw_board(d: ImageDraw.ImageDraw, f, fen: str, last: str | None) -> None:
    marked = set()
    if last:
        for a in (last[:2], last[2:4]):
            marked.add((ord(a[0]) - 97, 8 - int(a[1])))
    for rank in range(8):
        for file in range(8):
            x, y = LEFT + file * SQ, TOP + rank * SQ
            colour = LAST if (file, rank) in marked else (LIGHT if (file + rank) % 2 == 0 else DARK)
            d.rectangle([x, y, x + SQ - 1, y + SQ - 1], fill=colour)
            if file == 0:
                d.text((x + 3, y + 2), str(8 - rank), font=f["coord"], fill=DARK if (file + rank) % 2 == 0 else LIGHT)
            if rank == 7:
                d.text((x + SQ - 10, y + SQ - 15), "abcdefgh"[file], font=f["coord"], fill=DARK if (file + rank) % 2 == 0 else LIGHT)
    for (file, rank), ch in pieces(fen).items():
        cx, cy = LEFT + file * SQ + SQ // 2, TOP + rank * SQ + SQ // 2 - 2
        if ch.isupper():
            d.text((cx, cy), GLYPH[ch.lower()], font=f["piece"], fill=(252, 252, 250), stroke_width=2, stroke_fill=(28, 28, 28), anchor="mm")
        else:
            d.text((cx, cy), GLYPH[ch], font=f["piece"], fill=(24, 24, 24), stroke_width=1, stroke_fill=(214, 214, 206), anchor="mm")


def white_score(engine: Engine, board: tb.Board) -> tuple[float, str]:
    """(White's expected score 0..1, the text to show) for a position, from the engine."""
    outcome = board.outcome()
    if outcome is not None:
        return (0.5 if outcome.winner is None else 1.0 if outcome.winner else 0.0), f"{outcome.result()} mate"
    _, cp = engine.best_move(board.fen())
    cp = cp if board.turn == tb.WHITE else -cp
    if abs(cp) >= MATE_CP - 100:
        return (1.0 if cp > 0 else 0.0), ("White mates" if cp > 0 else "Black mates")
    return expected_score(cp), f"{cp / 100:+.2f}"


def frame(f, fen: str, last: str | None, score: float, label: str, history: list[str], ply: int, total: int, depth: int) -> Image.Image:
    image = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(image)
    d.text((LEFT, 16), "TACKTIXS", font=f["title"], fill=TEXT)
    d.text((LEFT + 132, 24), "Engine Mode replaying Morphy's Opera Game, Paris 1858", font=f["text"], fill=MUTED)
    draw_board(d, f, fen, last)
    bx, by, bh = LEFT + 8 * SQ + 16, TOP, 8 * SQ
    d.rectangle([bx, by, bx + 22, by + bh], fill=(40, 40, 40))
    d.rectangle([bx, by + round(bh * (1 - score)), bx + 22, by + bh], fill=(244, 244, 240))
    d.rectangle([bx, by, bx + 22, by + bh], outline=(90, 90, 86))
    px = bx + 44
    d.rectangle([px, TOP, W - 20, TOP + bh], fill=PANEL)
    d.text((px + 14, TOP + 12), "Engine evaluation", font=f["small"], fill=MUTED)
    d.text((px + 14, TOP + 30 if len(label) <= 7 else TOP + 38), label, font=f["big"] if len(label) <= 7 else f["mid"], fill=ACCENT if score >= 0.5 else (230, 150, 140))
    d.text((px + 14, TOP + 78), "White's point of view", font=f["small"], fill=MUTED)
    d.line([px + 14, TOP + 108, W - 34, TOP + 108], fill=(60, 59, 54))
    d.text((px + 14, TOP + 120), "Moves", font=f["small"], fill=MUTED)
    for i, line in enumerate(history[-8:]):
        d.text((px + 14, TOP + 142 + i * 24), line, font=f["bold"] if i == len(history[-8:]) - 1 else f["text"],
               fill=TEXT if i == len(history[-8:]) - 1 else MUTED)
    d.text((LEFT, TOP + bh + 16), f"Tacktixs net1, depth {depth}, one thread. Move {ply} of {total}. "
           "Study and analysis only.", font=f["small"], fill=MUTED)
    return image


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--net", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--depth", type=int, default=10)
    args = parser.parse_args()
    f = fonts()
    board = tb.Board(tb.STARTING_FEN)
    engine = Engine(args.engine, depth=args.depth, eval_file=args.net)
    tokens = [t for t in OPERA_GAME.split() if not t.endswith(".")]
    frames, durations, history = [], [], []
    try:
        score, label = white_score(engine, board)
        total = len(tokens)
        frames.append(frame(f, board.fen(), None, score, label, history, 0, total, args.depth)); durations.append(1400)
        for ply, san in enumerate(tokens, start=1):
            move = board.parse_san(san)
            number = f"{(ply + 1) // 2}." if ply % 2 else f"{ply // 2}..."
            board.push(move)
            score, label = white_score(engine, board)
            history.append(f"{number} {san}")
            frames.append(frame(f, board.fen(), move.uci(), score, label, history, ply, total, args.depth))
            durations.append(2600 if ply == total else 750)
            print(ply, san, label, flush=True)
    finally:
        engine.close()
    frames[0].save(args.out, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True, disposal=2)
    print("wrote", args.out, Path(args.out).stat().st_size // 1024, "KB,", len(frames), "frames")


if __name__ == "__main__":
    main()
