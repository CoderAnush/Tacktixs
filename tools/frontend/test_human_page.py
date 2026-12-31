"""Human Mode on the page: the sidebar, the Analyse button, the cache and the failure messages, at the page seam.

The engine, the models and the board component are stand-ins given through `st.session_state`; no engine runs.
Run:  python test_human_page.py
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import engine_lines as el
import human_mode

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "humanmode"))
import recommend as rec  # noqa: E402

APP = str(HERE / "app.py")
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class Drops:
    def __init__(self) -> None:
        self.event, self.n = None, 0

    def send(self, uci: str) -> None:
        self.n += 1
        self.event = {"move": uci, "id": f"d-{self.n}"}

    def __call__(self, **kwargs):
        return self.event


class Human:
    """A stand-in for Human Mode: records its calls, answers from a script, or fails when told to."""

    def __init__(self) -> None:
        self.calls, self.fail, self.warnings = [], None, []

    def __call__(self, fen, my, opp, *, scale, candidates, depth):
        self.calls.append((fen, my, opp, scale, candidates, depth))
        if self.fail:
            raise human_mode.HumanModeError(self.fail)
        mine, theirs = (my + 200, opp + 200) if scale == "chesscom" else (my, opp)
        note = "Ratings are on the Lichess scale." + (
            f" Chess.com {my} was taken as Lichess {mine}: a community rule of thumb (+200), not an official "
            "conversion." if scale == "chesscom" else "")
        picks = [("e2e4", "e4", 31, 0.58, 0.12, 0.20, 0.41), ("d2d4", "d4", 29, 0.64, 0.09, 0.18, 0.33),
                 ("g1f3", "Nf3", 25, 0.52, 0.15, 0.25, 0.12)][:candidates]
        result = rec.Recommendations(fen, mine, theirs, "lichess", note,
                                     candidates=[rec.Recommendation(u, s, cp, 0.54, ps, pp, br, dif)
                                                 for u, s, cp, ps, br, dif, pp in picks], warnings=list(self.warnings))
        result.candidates.sort(key=lambda c: -c.practical_score)
        return result


class Engine:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, fen, **kwargs):
        self.calls.append(fen)
        return [el.EngineLine(1, 12, 20, None, ("e2e4",))]


class Page:
    def __init__(self) -> None:
        self.drops, self.human, self.engine = Drops(), Human(), Engine()
        self.at = AppTest.from_file(APP, default_timeout=30)
        self.at.session_state["board_component"] = self.drops
        self.at.session_state["analysis_provider"] = self.engine
        self.at.session_state["human_provider"] = self.human
        self.at.run()

    def analyse(self):
        next(b for b in self.at.button if b.label == "Analyse").click().run()

    def play(self, uci: str) -> None:
        self.drops.send(uci)
        self.at.run()

    def take_back(self) -> None:
        next(b for b in self.at.button if b.label == "Take back").click().run()

    def human_table(self):
        found = [t.value for t in self.at.table if "Practical score" in " ".join(t.value.columns)]
        return found[0] if found else None

    @property
    def box(self) -> str:
        return self.at.text_input(key="fen").value


class AnalyseButtonTests(unittest.TestCase):
    def test_engine_mode_shows_at_once_and_human_mode_waits_for_analyse(self) -> None:
        page = Page()
        self.assertEqual(page.engine.calls, [START])
        self.assertEqual(page.human.calls, [])
        self.assertIsNone(page.human_table())
        self.assertTrue(any(s.value == "Human Mode" for s in page.at.subheader))
        self.assertTrue(any("Analyse" in m.value for m in page.at.info))
        self.assertFalse(next(b for b in page.at.button if b.label == "Analyse").disabled)

    def test_analyse_runs_human_mode_once_with_the_sidebar_settings_and_shows_ranked_candidates(self) -> None:
        page = Page()
        page.analyse()
        self.assertEqual(page.human.calls, [(START, 1500, 1500, "lichess", 3, 6)])
        table = page.human_table()
        self.assertEqual(list(table["Move"]), ["d4", "e4", "Nf3"])  # ranked by practical score
        self.assertEqual(list(table["Practical score"]), ["0.64", "0.58", "0.52"])
        self.assertEqual(list(table["Blunder risk"]), ["0.09", "0.12", "0.15"])
        self.assertEqual(list(table["Move difficulty"]), ["0.18", "0.20", "0.25"])
        self.assertEqual(list(table["Engine"]), ["+0.29", "+0.31", "+0.25"])

    def test_the_scale_is_named_on_the_page_and_in_the_headings_of_the_numbers(self) -> None:
        page = Page()
        page.analyse()
        text = " ".join(c.value for c in page.at.caption)
        self.assertIn("Ratings are on the Lichess scale", text)
        self.assertIn("you 1500, opponent 1500", text)
        self.assertIn("expected score", text.lower())
        self.assertIn("pawns", text.lower())   # what the Engine column's numbers are

    def test_a_move_updates_engine_mode_by_itself_and_leaves_human_mode_for_analyse(self) -> None:
        page = Page()
        page.analyse()
        page.play("e2e4")
        after = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        self.assertEqual(page.engine.calls[-1], after)
        self.assertEqual(len(page.human.calls), 1)
        self.assertIsNone(page.human_table())

    def test_stepping_back_shows_the_cached_answer_without_running_human_mode_again(self) -> None:
        page = Page()
        page.analyse()
        page.play("e2e4")
        page.take_back()
        self.assertEqual(len(page.human.calls), 1)
        self.assertEqual(list(page.human_table()["Move"]), ["d4", "e4", "Nf3"])

    def test_the_cache_is_per_position_ratings_and_settings(self) -> None:
        page = Page()
        page.analyse()
        page.at.number_input(key="my_rating").set_value(1800).run()
        self.assertIsNone(page.human_table())
        page.analyse()
        self.assertEqual(page.human.calls[-1][1], 1800)
        page.at.number_input(key="my_rating").set_value(1500).run()
        self.assertEqual(len(page.human.calls), 2)
        self.assertIsNotNone(page.human_table())
        page.at.number_input(key="opp_rating").set_value(1100).run()
        self.assertIsNone(page.human_table())
        page.at.number_input(key="opp_rating").set_value(1500).run()
        page.at.slider(key="human_depth").set_value(8).run()
        self.assertIsNone(page.human_table())
        page.at.slider(key="human_depth").set_value(6).run()
        page.at.slider(key="count").set_value(2).run()
        self.assertIsNone(page.human_table())


class RatingsTests(unittest.TestCase):
    def test_defaults_are_1500_on_the_lichess_scale_and_there_is_no_time_control_box(self) -> None:
        page = Page()
        self.assertEqual((page.at.number_input(key="my_rating").value, page.at.number_input(key="opp_rating").value),
                         (1500, 1500))
        self.assertFalse(page.at.checkbox(key="chesscom").value)
        labels = " ".join(w.label.lower() for w in list(page.at.number_input) + list(page.at.text_input) + list(page.at.slider))
        self.assertNotIn("time control", labels)
        self.assertNotIn("clock", labels)

    def test_the_chesscom_switch_converts_and_the_page_states_the_rule_and_that_it_is_not_official(self) -> None:
        page = Page()
        page.at.checkbox(key="chesscom").set_value(True).run()
        text = " ".join(c.value for c in page.at.sidebar.caption)
        self.assertIn("+200", text)
        self.assertIn("not an official conversion", text)
        page.analyse()
        self.assertEqual(page.human.calls[-1][3], "chesscom")
        shown = " ".join(c.value for c in page.at.caption)
        self.assertIn("Chess.com 1500 was taken as Lichess 1700", shown)

    def test_ratings_the_models_were_not_fitted_on_come_with_the_warning_from_human_mode(self) -> None:
        page = Page()
        page.human.warnings = ["your rating 700 is outside 800-2600, the range the models were fitted on"]
        page.analyse()
        self.assertTrue(any("700" in w.value for w in page.at.warning))

    def test_ratings_outside_the_box_limits_cannot_be_entered(self) -> None:
        page = Page()
        box = page.at.number_input(key="my_rating")
        self.assertEqual((box.min, box.max), (100, 4000))


class FailureTests(unittest.TestCase):
    def test_a_human_mode_failure_is_a_message_not_a_blank_page_and_engine_mode_still_shows(self) -> None:
        page = Page()
        page.human.fail = "The Opponent model was not found, so Human Mode cannot run. Engine Mode is not affected."
        page.analyse()
        self.assertFalse(page.at.exception)
        self.assertTrue(any("Opponent model was not found" in e.value for e in page.at.error))
        self.assertEqual(len(page.at.table), 1)  # Engine Mode's table is still there
        page.human.fail = None
        page.analyse()   # a failure is not cached: asking again runs again
        self.assertEqual(len(page.human.calls), 2)
        self.assertIsNotNone(page.human_table())

    def test_without_the_model_the_page_says_how_to_set_it_and_analyse_is_off(self) -> None:
        at = AppTest.from_file(APP, default_timeout=30)
        at.session_state["board_component"] = Drops()
        at.session_state["analysis_provider"] = Engine()
        with mock.patch.dict(os.environ, {"TACKTIXS_MODEL": r"Z:\no\model.pt"}):
            at.run()
        self.assertFalse(at.exception)
        self.assertTrue(any("TACKTIXS_MODEL" in m.value for m in [*at.error, *at.warning, *at.info]))
        self.assertTrue(next(b for b in at.button if b.label == "Analyse").disabled)
        self.assertEqual(len(at.table), 1)

    def test_the_study_note_is_first_with_human_mode_on_the_page(self) -> None:
        page = Page()
        page.analyse()
        self.assertEqual(page.at.main[1].type, "info")
        self.assertIn("study and analysis only", page.at.info[0].value.lower())

    def test_an_impossible_or_finished_position_shows_no_human_mode_and_runs_nothing(self) -> None:
        page = Page()
        page.at.text_input(key="fen").set_value("8/8/8/8/8/8/8/4k3 w - - 0 1").run()
        self.assertEqual(page.human.calls, [])
        self.assertFalse(any(b.label == "Analyse" for b in page.at.button))
        self.assertTrue(page.at.error)


if __name__ == "__main__":
    unittest.main()
