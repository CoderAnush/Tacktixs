"""Tests for the self-play loop's decisions: what counts as an improvement, where a restarted
run picks up, and which network is the current champion. The expensive stages (datagen,
training, the match) are exercised by a real smoke run, not here."""
import json
import tempfile
import unittest
from pathlib import Path

import selfplay_loop as loop

H1_TEXT = """Elo: 12.50 +/- 9.80, nElo: 20.00 +/- 15.00
Games: 900, Wins: 400, Losses: 330, Draws: 170, Points: 485.0 (53.89 %)
LLR: 2.96 (100.7%) (-2.94, 2.94) [0.00, 10.00]
SPRT ([0.00, 10.00]) completed - H1 was accepted
"""
H0_TEXT = """Elo: -6.00 +/- 8.00, nElo: -9.00 +/- 12.00
Games: 700, Wins: 280, Losses: 300, Draws: 120, Points: 340.0 (48.57 %)
LLR: -2.95 (-100.3%) (-2.94, 2.94) [0.00, 10.00]
SPRT ([0.00, 10.00]) completed - H0 was accepted
"""
UNFINISHED_TEXT = """Elo: 40.00 +/- 60.00, nElo: 55.00 +/- 80.00
Games: 40, Wins: 20, Losses: 12, Draws: 8, Points: 24.0 (60.00 %)
LLR: 0.80 (27.2%) (-2.94, 2.94) [0.00, 10.00]
"""


class ParseMatchTests(unittest.TestCase):
    def test_an_accepted_h1_is_an_improvement_with_its_elo(self) -> None:
        result = loop.parse_match(H1_TEXT)
        self.assertEqual(result["verdict"], "H1")
        self.assertEqual(result["elo"], 12.5)
        self.assertEqual(result["error"], 9.8)
        self.assertEqual(result["games"], 900)

    def test_an_accepted_h0_is_not(self) -> None:
        self.assertEqual(loop.parse_match(H0_TEXT)["verdict"], "H0")

    def test_a_match_that_ran_out_of_games_is_inconclusive(self) -> None:
        result = loop.parse_match(UNFINISHED_TEXT)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertEqual(result["games"], 40)

    def test_output_without_a_result_is_an_error(self) -> None:
        with self.assertRaises(ValueError):
            loop.parse_match("fastchess: error: engine failed to start")


class PromotionRuleTests(unittest.TestCase):
    def test_only_an_accepted_h1_promotes(self) -> None:
        self.assertTrue(loop.should_promote({"verdict": "H1"}))
        self.assertFalse(loop.should_promote({"verdict": "H0"}))
        self.assertFalse(loop.should_promote({"verdict": "inconclusive"}))


class RunStateTests(unittest.TestCase):
    def test_a_new_run_starts_at_generation_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(loop.next_generation(Path(tmp)), 1)

    def test_an_unfinished_generation_is_resumed_not_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "gen-001").mkdir()
            (run / "gen-001" / "result.json").write_text("{}")
            (run / "gen-002").mkdir()  # interrupted before its match finished
            self.assertEqual(loop.next_generation(run), 2)

    def test_a_finished_generation_moves_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "gen-001").mkdir()
            (run / "gen-001" / "result.json").write_text("{}")
            self.assertEqual(loop.next_generation(run), 2)

    def test_there_is_no_champion_until_something_is_promoted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(loop.champion(Path(tmp)))

    def test_promotion_makes_the_candidate_the_champion_and_records_its_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            gen = run / "gen-001"
            gen.mkdir()
            candidate = gen / "candidate.nnue"
            candidate.write_bytes(b"network bytes")
            loop.promote(run, 1, candidate, {"verdict": "H1", "elo": 12.5})
            champion = loop.champion(run)
            self.assertEqual(champion.read_bytes(), b"network bytes")
            record = json.loads((run / "champion.json").read_text())
            self.assertEqual(record["generation"], 1)
            self.assertEqual(len(record["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
