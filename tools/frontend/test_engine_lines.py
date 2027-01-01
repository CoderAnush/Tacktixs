"""Engine Mode's lines at the UCI process boundary: a scripted stand-in engine, and the real engine when present.

Run:  python test_engine_lines.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import engine_lines as el

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "board"))
import tboard as tb  # noqa: E402

REAL_ENGINE = Path(r"C:\data\tacktixs\target\release\tacktixs.exe")
REAL_NET = Path(r"C:\data\tacktixs\nets\big512\net1.nnue")


def fake_engine(folder: Path, body: str) -> Path:
    """A UCI engine as a Python script, started through a wrapper (.cmd on Windows, a shell script elsewhere) so it is a
    real child process."""
    script = folder / "fake_engine.py"
    script.write_text(textwrap.dedent('''
        import sys
        def say(text):
            print(text, flush=True)
        for raw in sys.stdin:
            word = raw.split()[:1]
            if word == ["uci"]:
                say("id name Fake"); say("uciok")
            elif word == ["isready"]:
                say("readyok")
            elif word == ["quit"]:
                break
            elif word == ["go"]:
    ''') + textwrap.indent(textwrap.dedent(body), " " * 16) + "\n", encoding="utf-8")
    if os.name == "nt":
        wrapper = folder / "fake_engine.cmd"
        wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{script}"\r\n', encoding="ascii")
    else:
        wrapper = folder / "fake_engine.sh"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}"\n', encoding="ascii")
        wrapper.chmod(0o755)
    return wrapper


class ParsingTests(unittest.TestCase):
    def test_a_centipawn_line_with_a_multipv_rank(self) -> None:
        line = el.parse_info("info depth 8 multipv 2 score cp 31 nodes 239642 nps 982139 time 244 pv b1c3 g8f6 d2d4")
        self.assertEqual(line, el.EngineLine(2, 8, 31, None, ("b1c3", "g8f6", "d2d4")))

    def test_a_mate_line_without_multipv_is_rank_one(self) -> None:
        self.assertEqual(el.parse_info("info depth 3 score mate -2 pv e8e7"), el.EngineLine(1, 3, None, -2, ("e8e7",)))

    def test_lines_that_are_not_scored_lines_are_ignored(self) -> None:
        for text in ("info string hello", "bestmove e2e4", "info depth 4 currmove e2e4 currmovenumber 1", ""):
            self.assertIsNone(el.parse_info(text), text)

    def test_the_deepest_depth_with_lines_wins_and_ranks_are_ordered(self) -> None:
        info = ["info depth 1 multipv 1 score cp 10 pv a2a3",
                "info depth 2 multipv 2 score cp 5 pv b2b3", "info depth 2 multipv 1 score cp 20 pv e2e4",
                "info depth 3 multipv 1 score cp 25 pv d2d4"]  # depth 3 only finished its first line when it stopped
        found = el.best_lines(info, 2)
        self.assertEqual([(l.rank, l.depth, l.cp) for l in found], [(1, 3, 25)])


class StandInEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.dir.name)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_it_asks_for_the_requested_number_of_lines_and_returns_the_last_depth(self) -> None:
        engine = fake_engine(self.folder, '''
            say("info depth 1 multipv 1 score cp 5 pv e2e4")
            say("info depth 2 multipv 1 score cp 31 pv e2e4 e7e5")
            say("info depth 2 multipv 2 score cp 24 pv d2d4 d7d5")
            say("bestmove e2e4")
        ''')
        found = el.analyse(tb.STARTING_FEN, engine=engine, depth=2, count=2, timeout=20)
        self.assertEqual([(l.rank, l.depth, l.cp, l.pv[0]) for l in found], [(1, 2, 31, "e2e4"), (2, 2, 24, "d2d4")])

    def test_the_position_depth_and_multipv_reach_the_engine(self) -> None:
        log = self.folder / "received.txt"
        engine = fake_engine(self.folder, f'''
            say("info depth 1 multipv 1 score cp 0 pv e2e4")
            say("bestmove e2e4")
        ''')
        script = (self.folder / "fake_engine.py")
        script.write_text(script.read_text(encoding="utf-8").replace(
            "for raw in sys.stdin:", f"for raw in sys.stdin:\n    open(r'{log}', 'a').write(raw)"), encoding="utf-8")
        el.analyse("4k3/8/8/8/8/8/8/4K3 w - - 0 1", engine=engine, net=r"C:\x\net1.nnue", depth=9, count=4, timeout=20)
        received = log.read_text(encoding="utf-8").splitlines()
        self.assertIn(r"setoption name EvalFile value C:\x\net1.nnue", received)
        self.assertIn("setoption name MultiPV value 4", received)
        self.assertIn("position fen 4k3/8/8/8/8/8/8/4K3 w - - 0 1", received)
        self.assertIn("go depth 9", received)
        self.assertEqual(received[-1], "quit")

    def test_an_engine_that_never_answers_times_out_with_a_reason(self) -> None:
        engine = fake_engine(self.folder, "import time; time.sleep(30)")
        with self.assertRaisesRegex(el.EngineError, "did not answer"):
            el.analyse(tb.STARTING_FEN, engine=engine, timeout=2)

    def test_an_engine_that_quits_early_is_reported(self) -> None:
        engine = fake_engine(self.folder, "sys.exit(0)")
        with self.assertRaisesRegex(el.EngineError, "closed its output"):
            el.analyse(tb.STARTING_FEN, engine=engine, timeout=10)

    def test_an_engine_with_no_scored_line_is_reported(self) -> None:
        engine = fake_engine(self.folder, 'say("bestmove e2e4")')
        with self.assertRaisesRegex(el.EngineError, "no line"):
            el.analyse(tb.STARTING_FEN, engine=engine, timeout=10)

    def test_a_missing_engine_is_reported(self) -> None:
        with self.assertRaisesRegex(el.EngineError, "could not be started"):
            el.analyse(tb.STARTING_FEN, engine=self.folder / "nothing.exe")


@unittest.skipUnless(REAL_ENGINE.exists() and REAL_NET.exists(), "needs the release engine and a network")
class RealEngineTests(unittest.TestCase):
    def test_three_distinct_legal_lines_for_the_start_position(self) -> None:
        found = el.analyse(tb.STARTING_FEN, engine=REAL_ENGINE, net=REAL_NET, depth=8, count=3, timeout=60)
        self.assertEqual([l.rank for l in found], [1, 2, 3])
        board = tb.Board()
        legal = {m.uci() for m in board.legal_moves()}
        firsts = [l.pv[0] for l in found]
        self.assertEqual(len(set(firsts)), 3)
        self.assertTrue(set(firsts) <= legal)
        self.assertTrue(all(l.cp is not None and abs(l.cp) < 150 for l in found))

    def test_a_forced_mate_is_reported_as_a_mate(self) -> None:
        found = el.analyse("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", engine=REAL_ENGINE, net=REAL_NET, depth=6, count=1,
                           timeout=60)
        self.assertEqual((found[0].mate, found[0].pv[0]), (1, "a1a8"))


if __name__ == "__main__":
    unittest.main()
