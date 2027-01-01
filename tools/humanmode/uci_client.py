"""A small UCI client: the engine's score for every legal move of a position, or its best move.

It runs the Tacktixs engine as a separate process (the UCI boundary), asks for MultiPV equal to
the number of legal moves and a fixed depth, and reads back the last completed depth, in which
every legal move has its own line. Scores are centipawns from the side to move; forced mates
become +-MATE_CP.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from practical import MATE_CP

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402  (the clean-room board; python-chess is not used at run time)

INFO = re.compile(r"^info depth (\d+)(?: multipv (\d+))? score (cp|mate) (-?\d+).* pv (\S+)")


MAX_FORCED_LINE = 10   # a chain of lone legal moves this long is not a position anyone evaluates; call it level


class Engine:
    def __init__(self, path: str, depth: int = 6, eval_file: str | None = None,
                 hash_mb: int = 16) -> None:
        self.depth = depth
        self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self._send("uci")
        self._read_until("uciok")
        self._send(f"setoption name Hash value {hash_mb}")
        if eval_file:
            self._send(f"setoption name EvalFile value {eval_file}")
        self._send("isready")
        self._read_until("readyok")

    def _send(self, line: str) -> None:
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def _read_until(self, prefix: str) -> list[str]:
        lines = []
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError("the engine closed its output")
            lines.append(line.rstrip("\n"))
            if line.startswith(prefix):
                return lines

    def _search(self, fen: str, multipv: int, depth: int) -> dict[int, dict[str, int]]:
        """Run a fixed-depth search; return {depth: {first move of the line: score}} from the mover's side."""
        self._send("ucinewgame")
        self._send(f"setoption name MultiPV value {multipv}")
        self._send("isready")
        self._read_until("readyok")
        self._send(f"position fen {fen}")
        self._send(f"go depth {depth}")
        by_depth: dict[int, dict[str, int]] = {}
        for line in self._read_until("bestmove"):
            match = INFO.match(line)
            if not match:
                continue
            at, _, kind, value, move = match.groups()
            value = int(value)
            cp = (MATE_CP if value > 0 else -MATE_CP) if kind == "mate" else max(-MATE_CP, min(MATE_CP, value))
            by_depth.setdefault(int(at), {})[move] = cp
        return by_depth

    def score_all_moves(self, fen: str) -> dict[str, int]:
        board = tb.Board(fen)
        legal = {m.uci() for m in board.legal_moves()}
        if not legal:
            return {}
        if len(legal) == 1:
            return {next(iter(legal)): self._score_forced_move(board)}
        by_depth = self._search(fen, len(legal), self.depth)
        complete = [d for d, scores in by_depth.items() if set(scores) == legal]
        if not complete:
            raise RuntimeError(f"no completed depth for {fen}")
        return by_depth[max(complete)]

    def best_move(self, fen: str) -> tuple[str, int]:
        """The engine's choice at the configured depth and its score (centipawns, mover's side)."""
        board = tb.Board(fen)
        legal = board.legal_moves()
        if not legal:
            raise ValueError(f"no legal moves in {fen}")
        if len(legal) == 1:
            return legal[0].uci(), self._score_forced_move(board)
        by_depth = self._search(fen, 1, self.depth)
        move, cp = next(iter(by_depth[max(by_depth)].items()))
        return move, cp

    def _score_forced_move(self, board, followed: int = 0) -> int:
        """The engine plays a lone legal move without searching, so score the position after it. When the reply is
        forced too the engine prints no score for it either, so follow the line one more move."""
        board = board.copy()
        board.push(board.legal_moves()[0])
        if board.is_checkmate():
            return MATE_CP
        if board.is_game_over():
            return 0
        if len(board.legal_moves()) == 1:
            return 0 if followed >= MAX_FORCED_LINE else -self._score_forced_move(board, followed + 1)
        by_depth = self._search(board.fen(), 1, max(1, self.depth - 1))
        replies = by_depth[max(by_depth)]
        return -next(iter(replies.values()))

    def close(self) -> None:
        try:
            self._send("quit")
            self.process.wait(timeout=5)
        except Exception:
            self.process.kill()
        finally:
            for pipe in (self.process.stdin, self.process.stdout):
                try:
                    pipe.close()
                except Exception:
                    pass
