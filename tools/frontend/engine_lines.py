"""Engine Mode's best lines for a position, by asking the engine process over UCI.

    analyse(fen, engine=path, net=path, depth=12, count=3) -> [EngineLine, ...]  (best first)

Scores are from the side to move's point of view, as the engine reports them; the page converts them.
The engine is started for the request and stopped afterwards, so a closed browser tab leaves nothing running.
"""
from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

INFO = re.compile(r"^info depth (\d+)(?: .*?)? score (cp|mate) (-?\d+)(?: .*?)? pv (.+)$")
MULTIPV = re.compile(r" multipv (\d+) ")


class EngineError(RuntimeError):
    """The engine could not be started, stopped answering, or answered nonsense."""


@dataclass(frozen=True)
class EngineLine:
    rank: int
    depth: int
    cp: int | None        # centipawns for the side to move; None when a mate is announced
    mate: int | None      # moves to mate for the side to move (negative: it is being mated); None otherwise
    pv: tuple[str, ...]   # the line, as UCI moves


def parse_info(line: str) -> EngineLine | None:
    match = INFO.match(line)
    if not match:
        return None
    depth, kind, value, pv = match.groups()
    rank = MULTIPV.search(line)
    return EngineLine(int(rank.group(1)) if rank else 1, int(depth),
                      int(value) if kind == "cp" else None, int(value) if kind == "mate" else None, tuple(pv.split()))


def best_lines(info_lines: list[str], count: int) -> list[EngineLine]:
    """The lines of the deepest depth that has them, one per rank, best first."""
    by_depth: dict[int, dict[int, EngineLine]] = {}
    for text in info_lines:
        line = parse_info(text)
        if line and line.rank <= count:
            by_depth.setdefault(line.depth, {})[line.rank] = line
    if not by_depth:
        return []
    deepest = max(by_depth)
    return [by_depth[deepest][rank] for rank in sorted(by_depth[deepest])]


def _reader(stream, out: "queue.Queue[str | None]") -> None:
    for text in iter(stream.readline, ""):
        out.put(text.rstrip("\n"))
    out.put(None)


def _kill_tree(process: subprocess.Popen) -> None:
    """Stop the engine and anything it started (a launcher script, say), not just the process we spawned."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        process.kill()


def analyse(fen: str, *, engine, net=None, depth: int = 12, count: int = 3, timeout: float = 60.0) -> list[EngineLine]:
    try:
        process = subprocess.Popen([str(engine)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, bufsize=1)
    except OSError as error:
        raise EngineError(f"The engine could not be started ({error}).") from None
    lines: "queue.Queue[str | None]" = queue.Queue()
    threading.Thread(target=_reader, args=(process.stdout, lines), daemon=True).start()

    def send(text: str) -> None:
        try:
            process.stdin.write(text + "\n")
            process.stdin.flush()
        except OSError:
            raise EngineError("The engine stopped before it could be asked.") from None

    def read_until(word: str, wait: float) -> list[str]:
        got = []
        while True:
            try:
                text = lines.get(timeout=wait)
            except queue.Empty:
                raise EngineError(f"The engine did not answer within {wait:.0f} seconds.") from None
            if text is None:
                raise EngineError("The engine closed its output.")
            got.append(text)
            if text.startswith(word):
                return got

    try:
        send("uci")
        read_until("uciok", min(timeout, 20))
        if net:
            send(f"setoption name EvalFile value {Path(net)}")
        send(f"setoption name MultiPV value {int(count)}")
        send("isready")
        read_until("readyok", min(timeout, 20))
        send(f"position fen {fen}")
        send(f"go depth {int(depth)}")
        found = best_lines(read_until("bestmove", timeout), count)
        if not found:
            raise EngineError("The engine gave no line for this position.")
        return found
    finally:
        try:
            send("quit")
        except EngineError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _kill_tree(process)
            process.wait()
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
