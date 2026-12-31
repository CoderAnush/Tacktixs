"""Behaviour tests for converting ratings to the Lichess scale. Run:  python test_ratings.py"""
from __future__ import annotations

import unittest

import ratings


class ToLichessTests(unittest.TestCase):
    def test_a_lichess_rating_is_unchanged_and_the_scale_is_stated(self) -> None:
        out = ratings.to_lichess(1500, "lichess")
        self.assertEqual(out.rating, 1500)
        self.assertIn("Lichess", out.note)

    def test_the_scale_name_is_not_case_sensitive(self) -> None:
        self.assertEqual(ratings.to_lichess(1500, "Lichess").rating, 1500)

    def test_a_chesscom_rating_is_raised_by_the_community_rule_of_thumb_and_says_so(self) -> None:
        out = ratings.to_lichess(1300, "chesscom")
        self.assertEqual(out.rating, 1500)
        self.assertIn("rule of thumb", out.note)
        self.assertIn("Chess.com 1300", out.note)
        self.assertIn("Lichess 1500", out.note)

    def test_a_scale_without_a_table_is_refused_and_the_message_says_what_to_do(self) -> None:
        with self.assertRaisesRegex(ValueError, "fide.*conversion table"):
            ratings.to_lichess(1800, "fide")

    def test_a_supplied_table_is_interpolated_between_its_points(self) -> None:
        table = [[1000, 1300], [2000, 2100]]
        self.assertEqual(ratings.to_lichess(1500, "fide", table).rating, 1700)
        self.assertIn("fide", ratings.to_lichess(1500, "fide", table).note)

    def test_outside_a_supplied_table_the_nearest_end_is_used_and_the_note_says_so(self) -> None:
        table = [[1000, 1300], [2000, 2100]]
        out = ratings.to_lichess(2600, "fide", table)
        self.assertEqual(out.rating, 2100)
        self.assertIn("outside", out.note)

    def test_a_table_needs_two_points_in_increasing_order(self) -> None:
        for bad in ([[1000, 1300]], [[2000, 2100], [1000, 1300]], [[1000, 1300], [1000, 1400]]):
            with self.assertRaises(ValueError):
                ratings.to_lichess(1500, "fide", bad)

    def test_ratings_that_are_not_sensible_numbers_are_refused(self) -> None:
        for bad in ("1500", None, True, -5, 0, float("nan"), 99999):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ratings.to_lichess(bad, "lichess")


if __name__ == "__main__":
    unittest.main()
