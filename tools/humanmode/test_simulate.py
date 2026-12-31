"""Behaviour tests for the simulated-match harness. Run:  python test_simulate.py

Policies, the referee and the evaluator are small stand-ins; the engine tests use the real
Tacktixs binary through UCI.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import chess
import numpy as np

import simulate as sim
import uci_client
from practical import MATE_CP

ENGINE = Path(r"C:\data\tacktixs\target\release\tacktixs.exe")
NET = Path(r"C:\data\tacktixs\nets\big512\net1.nnue")


class ScriptedReferee:
    """Plays a fixed list of moves (probability 1), whatever the position."""

    def __init__(self, moves):
        self.moves = list(moves)
        self.calls = 0

    def probabilities(self, board, mover_elo, opp_elo):
        move = self.moves[self.calls]
        self.calls += 1
        return {move: 1.0}


class FixedDistribution:
    def __init__(self, probs):
        self.probs = probs

    def probabilities(self, board, mover_elo, opp_elo):
        legal = {m.uci() for m in board.legal_moves}
        return {m: p for m, p in self.probs.items() if m in legal}


def scripted_policy(moves):
    it = iter(moves)
    return lambda board: next(it)


class SamplingTests(unittest.TestCase):
    def test_the_same_seed_and_ply_always_gives_the_same_move(self) -> None:
        board = chess.Board()
        referee = FixedDistribution({"e2e4": 0.5, "d2d4": 0.5})
        first = sim.referee_move(referee, board, 1500, 1500, seed=5, ply=3)
        self.assertTrue(all(sim.referee_move(referee, board, 1500, 1500, 5, 3) == first for _ in range(20)))

    def test_moves_follow_the_referees_probabilities(self) -> None:
        board = chess.Board()
        referee = FixedDistribution({"e2e4": 0.7, "d2d4": 0.3})
        picks = [sim.referee_move(referee, board, 1500, 1500, seed=s, ply=0) for s in range(4000)]
        self.assertAlmostEqual(picks.count("e2e4") / 4000, 0.7, delta=0.03)

    def test_a_referee_that_names_an_illegal_move_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            sim.referee_move(ScriptedReferee(["e2e5"]), chess.Board(), 1500, 1500, 1, 0)


class GameTests(unittest.TestCase):
    ARM_WHITE_FOOLS_MATE = dict(arm_elo=1500, opp_elo=1500, seed=1)

    def test_an_arm_that_is_mated_scores_zero(self) -> None:
        referee = ScriptedReferee(["e7e5", "d8h4"])
        result = sim.play_game(chess.STARTING_FEN, scripted_policy(["f2f3", "g2g4"]), referee,
                               lambda board: 0, **self.ARM_WHITE_FOOLS_MATE)
        self.assertEqual((result.score, result.termination, result.plies), (0.0, "checkmate", 4))

    def test_an_arm_that_mates_scores_one_whichever_colour_it_plays(self) -> None:
        start = "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2"
        result = sim.play_game(start, scripted_policy(["d8h4"]), ScriptedReferee([]),
                               lambda board: 0, 1500, 1500, 1)
        self.assertEqual((result.score, result.termination, result.plies), (1.0, "checkmate", 1))

    def test_a_drawn_position_scores_a_half(self) -> None:
        result = sim.play_game("8/8/4k3/8/8/4K3/8/8 w - - 0 1", scripted_policy([]), ScriptedReferee([]),
                               lambda board: 0, 1500, 1500, 1)
        self.assertEqual((result.score, result.termination, result.plies), (0.5, "draw", 0))

    def test_a_move_the_policy_cannot_legally_play_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            sim.play_game(chess.STARTING_FEN, scripted_policy(["e2e5"]), ScriptedReferee([]),
                          lambda board: 0, 1500, 1500, 1)

    def test_a_lasting_winning_evaluation_ends_the_game_as_a_win(self) -> None:
        result = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3", "a3a4"]),
                               ScriptedReferee(["e7e6", "e6e5"]), lambda board: 900, 1500, 1500, 1,
                               sim.Rules(win_cp=800, win_streak=3))
        self.assertEqual((result.termination, result.score), ("adjudicated-win", 1.0))
        self.assertEqual(result.plies, 4)  # decided at the arm's third turn, before it moves

    def test_one_poor_evaluation_resets_the_winning_streak(self) -> None:
        values = iter([900, 900, 100, 900, 900, 900])
        result = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3", "a3a4", "a4a5", "h2h3", "h3h4"]),
                               ScriptedReferee(["e7e6", "g8f6", "b8c6", "d7d6", "h7h6"]),
                               lambda board: next(values), 1500, 1500, 1,
                               sim.Rules(win_cp=800, win_streak=3, max_plies=40))
        self.assertEqual(result.termination, "adjudicated-win")
        self.assertEqual(result.plies, 10)

    def test_a_losing_evaluation_is_a_loss_for_the_arm(self) -> None:
        result = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3", "a3a4"]),
                               ScriptedReferee(["e7e6", "e6e5"]), lambda board: -900, 1500, 1500, 1,
                               sim.Rules(win_cp=800, win_streak=3))
        self.assertEqual((result.termination, result.score), ("adjudicated-loss", 0.0))

    def test_at_the_move_cap_a_clear_edge_counts_and_a_small_one_does_not(self) -> None:
        rules = sim.Rules(max_plies=2, win_cp=2000, cap_cp=300)
        clear = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3"]), ScriptedReferee(["e7e6"]),
                              lambda board: 350, 1500, 1500, 1, rules)
        small = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3"]), ScriptedReferee(["e7e6"]),
                              lambda board: 250, 1500, 1500, 1, rules)
        self.assertEqual((clear.termination, clear.score), ("cap-win", 1.0))
        self.assertEqual((small.termination, small.score), ("cap-draw", 0.5))

    def test_the_cap_evaluation_is_taken_from_the_arms_point_of_view(self) -> None:
        # after one ply it is the referee's turn, and the evaluator speaks for the side to move
        result = sim.play_game(chess.STARTING_FEN, scripted_policy(["a2a3"]), ScriptedReferee([]),
                               lambda board: 400, 1500, 1500, 1, sim.Rules(max_plies=1, win_cp=2000))
        self.assertEqual((result.termination, result.score), ("cap-loss", 0.0))


class AdviceTakenTests(unittest.TestCase):
    """The simulated user plays the advised move with some probability, else a referee-style move."""

    def run_game(self, advice_taken: float, seed: int = 1):
        calls = []

        def policy(board):
            calls.append(board.fen())
            return "a2a3"

        referee = FixedDistribution({"b1c3": 1.0, "g1f3": 1.0, "e7e6": 1.0, "g8f6": 1.0, "b8c6": 1.0})
        result = sim.play_game(chess.STARTING_FEN, policy, referee, lambda board: 0, 1500, 1500, seed,
                               sim.Rules(max_plies=1, advice_taken=advice_taken))
        return result, calls

    def test_a_user_who_always_takes_the_advice_plays_it(self) -> None:
        result, calls = self.run_game(1.0)
        self.assertEqual(result.moves, ["a2a3"])
        self.assertEqual(len(calls), 1)

    def test_a_user_who_never_takes_it_plays_what_the_referee_would(self) -> None:
        result, calls = self.run_game(0.0)
        self.assertIn(result.moves[0], {"b1c3", "g1f3"})
        self.assertEqual(calls, [])

    def test_the_share_of_advice_taken_matches_the_probability(self) -> None:
        followed = sum(self.run_game(0.3, seed=s)[0].moves[0] == "a2a3" for s in range(3000))
        self.assertAlmostEqual(followed / 3000, 0.3, delta=0.03)

    def test_whether_advice_is_taken_does_not_depend_on_what_the_advice_is(self) -> None:
        # common random numbers: both arms' users take their advice on exactly the same turns
        def decisions(move):
            taken = []
            for seed in range(200):
                result = sim.play_game(chess.STARTING_FEN, lambda board: move,
                                       FixedDistribution({"b1c3": 1.0}), lambda board: 0, 1500, 1500, seed,
                                       sim.Rules(max_plies=1, advice_taken=0.5))
                taken.append(result.moves[0] == move)
            return taken

        self.assertEqual(decisions("a2a3"), decisions("h2h3"))


class PairTests(unittest.TestCase):
    def test_identical_policies_with_the_same_seed_play_identical_games(self) -> None:
        referee = FixedDistribution({"e7e5": 0.4, "c7c5": 0.3, "e7e6": 0.3, "g8f6": 0.5, "b8c6": 0.5,
                                     "d7d5": 0.2, "a7a6": 0.4, "h7h6": 0.4})
        first = scripted_policy(["e2e4", "g1f3", "f1c4", "a2a3", "h2h3", "b2b3", "c2c3"])
        second = scripted_policy(["e2e4", "g1f3", "f1c4", "a2a3", "h2h3", "b2b3", "c2c3"])
        a, b = sim.play_pair(chess.STARTING_FEN, first, second, referee, lambda board: 0,
                             1500, 1500, seed=9, rules=sim.Rules(max_plies=6))
        self.assertEqual(a.moves, b.moves)
        self.assertEqual(a.score, b.score)

    def test_the_two_arms_face_the_referee_with_the_same_random_draws(self) -> None:
        # the first reply is drawn before the arms differ, so it must be the same in both games
        referee = FixedDistribution({"e7e5": 0.5, "c7c5": 0.5})
        a, b = sim.play_pair(chess.STARTING_FEN, scripted_policy(["e2e4", "g1f3"]),
                             scripted_policy(["e2e4", "b1c3"]), referee, lambda board: 0,
                             1500, 1500, seed=3, rules=sim.Rules(max_plies=2))
        self.assertEqual(a.moves[1], b.moves[1])


class SummaryTests(unittest.TestCase):
    def test_the_interval_is_the_mean_plus_or_minus_1_96_standard_errors(self) -> None:
        diffs = np.array([1, 0, 0, -1, 0.5, 0, 0, 0.5] * 500, dtype=float)
        s = sim.summarize(diffs)
        self.assertEqual(s["n"], 4000)
        self.assertAlmostEqual(s["mean"], 0.125)
        sd = np.sqrt(((diffs - 0.125) ** 2).sum() / 3999)
        self.assertAlmostEqual(s["se"], sd / np.sqrt(4000))
        self.assertAlmostEqual(s["ci_high"] - s["mean"], 1.96 * s["se"])

    def test_an_arm_wins_the_test_only_when_the_whole_interval_is_above_zero(self) -> None:
        self.assertTrue(sim.summarize(np.array([0.5, 0.0, 1.0, 0.5] * 100))["above_zero"])
        self.assertFalse(sim.summarize(np.array([1.0, -1.0, 0.0, 0.0] * 100))["above_zero"])
        self.assertFalse(sim.summarize(np.array([-0.5, 0.0, -1.0] * 100))["above_zero"])

    def test_one_pair_is_not_enough_to_summarise(self) -> None:
        with self.assertRaises(ValueError):
            sim.summarize(np.array([1.0]))


class StartPositionTests(unittest.TestCase):
    @staticmethod
    def write_band(folder: Path, band: int, boards: list[chess.Board]) -> None:
        import encoding as enc
        pieces, castle, ep = zip(*(enc.encode_board(b) for b in boards))
        np.savez(folder / f"band{band}_part-00000.npz", pieces=np.array(pieces, np.int8),
                 castle=np.array(castle, np.uint8), ep=np.array(ep, np.int8),
                 move=np.zeros(len(boards), np.int16), my_elo=np.full(len(boards), band + 20, np.int16),
                 opp_elo=np.full(len(boards), band - 30, np.int16), ply=np.full(len(boards), 20, np.int16))

    def boards(self):
        out = []
        for line in ("e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d3 d6", "d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O",
                     "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6", "c4 e5 Nc3 Nf6 Nf3 Nc6 g3 d5 cxd5 Nxd5"):
            board = chess.Board()
            for san in line.split():
                board.push_san(san)
            out.append(board)
        return out

    def test_it_returns_the_requested_number_of_playable_near_equal_positions(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.write_band(Path(folder), 1500, self.boards() * 5)
            found = sim.sample_start_positions(Path(folder), 1500, 6, seed=1, evaluate=lambda b: 40,
                                               max_abs_cp=100, min_moves=20)
        self.assertEqual(len(found), 6)
        for position in found:
            board = chess.Board(position.fen)
            self.assertGreaterEqual(len(list(board.legal_moves)), 20)
            self.assertEqual(position.rating, 1550)

    def test_half_of_the_positions_are_given_to_the_arm_as_black(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.write_band(Path(folder), 1500, self.boards() * 5)
            found = sim.sample_start_positions(Path(folder), 1500, 8, seed=2, evaluate=lambda b: 0)
        blacks = sum(chess.Board(p.fen).turn == chess.BLACK for p in found)
        self.assertEqual(blacks, 4)

    def test_positions_the_evaluator_calls_lopsided_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.write_band(Path(folder), 1500, self.boards() * 5)
            with self.assertRaises(RuntimeError):
                sim.sample_start_positions(Path(folder), 1500, 2, seed=1, evaluate=lambda b: 400,
                                           max_abs_cp=100)

    def test_the_same_seed_gives_the_same_positions(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.write_band(Path(folder), 1500, self.boards() * 5)
            one = sim.sample_start_positions(Path(folder), 1500, 5, seed=4, evaluate=lambda b: 0)
            two = sim.sample_start_positions(Path(folder), 1500, 5, seed=4, evaluate=lambda b: 0)
        self.assertEqual([p.fen for p in one], [p.fen for p in two])


@unittest.skipUnless(ENGINE.exists() and NET.exists(), "needs the release engine and net1")
class EngineBestMoveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = uci_client.Engine(str(ENGINE), depth=5, eval_file=str(NET))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.close()

    def test_it_finds_the_mate_in_one_with_a_mate_score(self) -> None:
        move, cp = self.engine.best_move("rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2")
        self.assertEqual((move, cp), ("d8h4", MATE_CP))

    def test_the_starting_position_is_roughly_level(self) -> None:
        move, cp = self.engine.best_move(chess.STARTING_FEN)
        self.assertIn(chess.Move.from_uci(move), chess.Board().legal_moves)
        self.assertLess(abs(cp), 100)

    def test_a_lone_legal_move_is_returned_with_a_score(self) -> None:
        move, cp = self.engine.best_move("7k/8/8/8/8/8/5q2/K7 w - - 0 1")  # only Kb1 is legal
        self.assertIn(chess.Move.from_uci(move), chess.Board("7k/8/8/8/8/8/5q2/K7 w - - 0 1").legal_moves)
        self.assertIsInstance(cp, int)

    def test_a_position_with_no_legal_move_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            self.engine.best_move("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")


if __name__ == "__main__":
    unittest.main()
