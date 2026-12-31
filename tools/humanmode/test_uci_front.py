"""Behaviour tests for the Human Mode UCI front-end, at the UCI text boundary.

The session reads commands from a stream and writes replies to another, exactly as over a pipe; the
assessor behind it is a stand-in, except in the last class, which runs the real engine and models.
Run:  python test_uci_front.py
"""
from __future__ import annotations

import io
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "board"))
import tboard as tb  # noqa: E402

import uci_front
from test_assessor import FakeEngine, FakePredictor, scenario
import assessor as asr

HERE = Path(__file__).resolve().parent
ENGINE = Path(r"C:\data\tacktixs\target\release\tacktixs.exe")
NET = Path(r"C:\data\tacktixs\nets\big512\net1.nnue")
MODEL = Path(r"C:\data\tacktixs\opponent\full-64x8-stage2\model.pt")


class CompletePredictor(FakePredictor):
    """Like the real model, gives every legal move a probability (zero if the recording lacks it)."""

    def probabilities(self, board, mover_elo, opp_elo):
        recorded = super().probabilities(board, mover_elo, opp_elo)
        return {m.uci(): recorded.get(m.uci(), 0.0) for m in board.legal_moves()}


def fake_factory(model_holder=None):
    def build(options):
        root, engine, model = scenario()
        model = CompletePredictor(model.table) if not model_holder else model
        model.table[root.fen()] = {**{m.uci(): 0.0 for m in root.legal_moves()}, **model.table[root.fen()]}
        if model_holder is not None:
            model_holder.append(model)
        return asr.Assessor(engine, model, reply_mass=0.9)
    return build


def talk(commands: list[str], factory=None) -> list[str]:
    out = io.StringIO()
    uci_front.run(io.StringIO("\n".join(commands) + "\n"), out, factory or fake_factory())
    return out.getvalue().splitlines()


class HandshakeTests(unittest.TestCase):
    def test_uci_lists_the_human_mode_options_and_ends_with_uciok(self) -> None:
        lines = talk(["uci", "quit"])
        self.assertTrue(any(l.startswith("id name") and "Human Mode" in l for l in lines))
        self.assertEqual(lines[-1], "uciok")
        text = "\n".join(lines)
        for option in ("PlayerRating type spin", "OpponentRating type spin", "TimeControl type string",
                       "RatingScale type combo", "MultiPV type spin", "EnginePath type string",
                       "EvalFile type string", "OpponentModel type string"):
            self.assertIn(f"option name {option}", text)
        self.assertIn("var lichess", text)
        self.assertIn("var chesscom", text)

    def test_isready_is_answered(self) -> None:
        self.assertEqual(talk(["isready", "quit"]), ["readyok"])

    def test_unknown_commands_are_ignored(self) -> None:
        self.assertEqual(talk(["frobnicate now", "isready", "quit"]), ["readyok"])

    def test_the_session_stops_at_quit_and_at_end_of_input(self) -> None:
        self.assertEqual(talk(["quit", "isready"]), [])
        self.assertEqual(talk(["isready"]), ["readyok"])


class FailureTests(unittest.TestCase):
    def test_an_unexpected_failure_still_gets_an_answer(self) -> None:
        def broken(options):
            raise KeyError("boom")

        lines = talk(["position startpos", "go", "isready", "quit"], broken)
        self.assertTrue(any(l.startswith("info string error") and "boom" in l for l in lines))
        self.assertIn("bestmove 0000", lines)
        self.assertIn("readyok", lines)  # may come before or after the answer: UCI allows both

    def test_the_real_factory_says_which_options_are_missing(self) -> None:
        out = io.StringIO()
        uci_front.run(io.StringIO("position startpos\ngo\nquit\n"), out)
        text = out.getvalue()
        self.assertIn("EnginePath", text)
        self.assertIn("bestmove 0000", text)


class GoTests(unittest.TestCase):
    def test_go_reports_each_candidate_and_a_legal_best_move(self) -> None:
        lines = talk(["setoption name MultiPV value 2", "position startpos", "go", "quit"])
        infos = [l for l in lines if l.startswith("info") and " multipv " in l]
        self.assertEqual(len(infos), 2)
        self.assertRegex(infos[0], r"^info depth \d+ multipv 1 score cp -?\d+ pv [a-h][1-8][a-h][1-8]")
        best = lines[-1]
        self.assertTrue(best.startswith("bestmove "))
        self.assertIn(tb.Move.from_uci(best.split()[1]), tb.Board().legal_moves())
        self.assertEqual(best.split()[1], infos[0].split(" pv ")[1])  # the first line is the best move

    def test_each_candidate_has_a_readable_line_with_its_estimates(self) -> None:
        lines = talk(["position startpos", "go", "quit"])
        strings = [l for l in lines if l.startswith("info string") and "practical" in l]
        self.assertTrue(strings)
        for needed in ("practical", "blunder risk", "difficulty"):
            self.assertIn(needed, strings[0])

    def test_moves_after_the_position_are_played_before_the_advice(self) -> None:
        lines = talk(["position startpos moves e2e4", "go", "quit"])
        self.assertIn(lines[-1].split()[1], {m.uci() for m in _after("e2e4").legal_moves()})

    def test_a_fen_position_is_accepted(self) -> None:
        fen = _after("e2e4").fen()
        lines = talk([f"position fen {fen}", "go", "quit"])
        self.assertTrue(lines[-1].startswith("bestmove "))

    def test_the_options_become_the_ratings_the_models_are_asked_about(self) -> None:
        held: list = []
        talk(["setoption name PlayerRating value 1500", "setoption name OpponentRating value 1700",
              "position startpos", "go", "quit"], fake_factory(held))
        self.assertEqual(held[0].calls[0][1:], (1500, 1700))

    def test_the_rating_scale_option_converts_at_the_edge(self) -> None:
        held: list = []
        lines = talk(["setoption name RatingScale value chesscom", "setoption name PlayerRating value 1300",
                      "setoption name OpponentRating value 1500", "position startpos", "go", "quit"],
                     fake_factory(held))
        self.assertEqual(held[0].calls[0][1:], (1500, 1700))
        self.assertTrue(any("Lichess" in l and l.startswith("info string") for l in lines))

    def test_a_finished_game_gets_the_null_move_and_a_reason(self) -> None:
        mate = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
        lines = talk([f"position fen {mate}", "go", "quit"])
        self.assertEqual(lines[-1], "bestmove 0000")
        self.assertTrue(any("checkmate" in l for l in lines))

    def test_a_malformed_position_is_reported_not_crashed_on(self) -> None:
        lines = talk(["position fen not a fen", "go", "isready", "quit"])
        self.assertTrue(any(l.startswith("info string error") for l in lines))
        self.assertIn("readyok", lines)  # may come before or after the answer: UCI allows both

    def test_an_illegal_move_in_the_move_list_is_reported(self) -> None:
        lines = talk(["position startpos moves e2e5", "go", "quit"])
        self.assertTrue(any(l.startswith("info string error") and "e2e5" in l for l in lines))
        self.assertEqual(lines[-1], "bestmove 0000")

    def test_an_invalid_option_value_is_reported_and_ignored(self) -> None:
        lines = talk(["setoption name PlayerRating value abc", "setoption name TimeControl value fast",
                      "isready", "quit"])
        self.assertEqual(sum(l.startswith("info string error") for l in lines), 2)
        self.assertIn("readyok", lines)  # may come before or after the answer: UCI allows both

    def test_a_time_control_is_accepted_and_reported_as_unused(self) -> None:
        lines = talk(["setoption name TimeControl value 300+3", "position startpos", "go", "quit"])
        self.assertTrue(any("time control" in l and "not used" in l for l in lines))

    def test_ucinewgame_resets_the_position(self) -> None:
        lines = talk(["position startpos moves e2e4", "ucinewgame", "go", "quit"])
        self.assertIn(tb.Move.from_uci(lines[-1].split()[1]), tb.Board().legal_moves())


def _after(*moves: str) -> tb.Board:
    board = tb.Board()
    for move in moves:
        board.push_uci(move)
    return board


@unittest.skipUnless(ENGINE.exists() and NET.exists() and MODEL.exists(), "needs the engine, net1 and the opponent model")
class RealProcessTests(unittest.TestCase):
    def test_the_real_front_end_answers_over_a_pipe_with_a_legal_move(self) -> None:
        script = "\n".join([
            "uci", f"setoption name EnginePath value {ENGINE}", f"setoption name EvalFile value {NET}",
            f"setoption name OpponentModel value {MODEL}", "setoption name PlayerRating value 1500",
            "setoption name OpponentRating value 1500", "setoption name MultiPV value 2", "isready",
            "position startpos moves e2e4 e7e5 g1f3", "go", "quit", ""])
        done = subprocess.run([sys.executable, str(HERE / "uci_front.py")], input=script, capture_output=True,
                              text=True, timeout=300)
        lines = done.stdout.splitlines()
        self.assertIn("uciok", lines)
        self.assertIn("readyok", lines)
        best = next(l for l in lines if l.startswith("bestmove")).split()[1]
        self.assertIn(tb.Move.from_uci(best), _after("e2e4", "e7e5", "g1f3").legal_moves())
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
