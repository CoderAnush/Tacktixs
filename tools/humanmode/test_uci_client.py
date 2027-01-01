"""uci_client.Engine against the real engine: a forced move must be scored even when the reply is forced too.

The acceptance run (ticket #24) crashed twice on such a position (ValueError: max() of an empty sequence): the engine plays
a lone legal move without searching, so it prints no `info` line, and the old code searched the position after the forced
move, which can have a lone legal reply of its own."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uci_client  # noqa: E402

DATA = Path(os.environ.get("TACKTIXS_DATA", r"C:\data\tacktixs"))
ENGINE = Path(os.environ.get("TACKTIXS_ENGINE", DATA / "target" / "release" / "tacktixs.exe"))
NET = Path(os.environ.get("TACKTIXS_NET", DATA / "nets" / "big512" / "net1.nnue"))

# White: Kf1 Ra4 Ba6. Black: Kh3 Qf2 (the queen is loose). White's only legal move is Kxf2, and then Black's only legal move
# is Kh2: a forced move followed by a forced reply, neither mate nor stalemate.
FORCED_THEN_FORCED = "8/8/B7/8/R7/7k/5q2/5K2 w - - 0 1"


@unittest.skipUnless(ENGINE.is_file() and NET.is_file(), "needs the release engine and a network")
class ForcedLineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = uci_client.Engine(str(ENGINE), depth=6, eval_file=str(NET))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.close()

    def test_a_forced_move_followed_by_a_forced_reply_is_still_scored(self) -> None:
        scores = self.engine.score_all_moves(FORCED_THEN_FORCED)
        self.assertEqual(list(scores), ["f1f2"])
        self.assertGreater(scores["f1f2"], 300, "White wins the queen, so the forced move is clearly good")

    def test_best_move_takes_the_same_path(self) -> None:
        move, cp = self.engine.best_move(FORCED_THEN_FORCED)
        self.assertEqual(move, "f1f2")
        self.assertGreater(cp, 300)

    def test_a_forced_move_with_a_free_reply_keeps_its_score(self) -> None:
        # Kh1 must take the loose queen on g2 (g1 and h2 are covered); Black's king then has three moves. Bare kings: a draw.
        scores = self.engine.score_all_moves("7k/8/8/8/8/8/6q1/7K w - - 0 1")
        self.assertEqual(list(scores), ["h1g2"])
        self.assertLess(abs(scores["h1g2"]), 50)


if __name__ == "__main__":
    unittest.main()
