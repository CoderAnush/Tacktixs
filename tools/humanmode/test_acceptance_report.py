"""Behaviour tests for the acceptance report generator. Run:  python test_acceptance_report.py"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import acceptance_report as report

REFEREE_SHA = "72b92aadad24d0a02f1fca23ae2cb215b070ab25dda1b3ae9213d36ba948b8b1"


def row(index, band, arm, base, arm_end="checkmate", base_end="checkmate"):
    return {"index": index, "k": index, "band": band, "arm": arm, "baseline": base, "difference": arm - base,
            "arm_end": arm_end, "baseline_end": base_end, "seconds": 2.0}


def write_run(folder: Path, rows: list[dict], dirty=False, referee=REFEREE_SHA, seed="2026", advice="0.5") -> Path:
    folder.mkdir(parents=True)
    (folder / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    (folder / "manifest.json").write_text(json.dumps({
        "git_commit": "abc123", "working_tree_dirty": dirty, "pairs": len(rows),
        "referee": {"referee_sha256": referee}, "args": {"seed": seed, "advice_taken": advice, "arm": "recommend",
                                                          "baseline": "engine:6", "workers": "6"}}))
    return folder


def rows_with(mean_diff_pattern: list[float], per_band: int = 2000) -> list[dict]:
    out = []
    for b, band in enumerate((1100, 1500, 1900)):
        for k in range(per_band):
            d = mean_diff_pattern[k % len(mean_diff_pattern)]
            out.append(row(b * per_band + k, band, 0.5 + d / 2, 0.5 - d / 2))  # arm minus baseline is exactly d
    return out


class DecisionTests(unittest.TestCase):
    def build(self, rows, **kw) -> str:
        with tempfile.TemporaryDirectory() as t:
            primary = write_run(Path(t) / "primary", rows, **kw)
            return report.build_report(primary, {}, expected_pairs=len(rows), referee_sha=REFEREE_SHA)

    def test_a_clear_gain_is_reported_as_supported_with_its_interval(self) -> None:
        text = self.build(rows_with([0.5, 0.0, 0.5, 0.0]))
        self.assertIn("H1 is supported", text)
        self.assertRegex(text, r"\+0\.25\d\d")

    def test_no_difference_is_reported_as_not_supported_and_inconclusive(self) -> None:
        text = self.build(rows_with([0.5, -0.5, 0.0, 0.0]))
        self.assertIn("H1 is not supported", text)
        self.assertIn("inconclusive", text)

    def test_a_clear_loss_is_reported_as_negative(self) -> None:
        text = self.build(rows_with([-0.5, -0.5, 0.0, 0.0]))
        self.assertIn("H1 is not supported", text)
        self.assertIn("negative", text)


class ValidityTests(unittest.TestCase):
    def build(self, rows, expected, **kw) -> str:
        with tempfile.TemporaryDirectory() as t:
            primary = write_run(Path(t) / "primary", rows, **kw)
            return report.build_report(primary, {}, expected_pairs=expected, referee_sha=REFEREE_SHA)

    def test_a_run_that_matches_the_preregistration_has_no_deviation_notes(self) -> None:
        text = self.build(rows_with([0.5, 0.0]), 6000)
        self.assertIn("No deviation from the pre-registration was detected", text)

    def test_every_departure_is_listed(self) -> None:
        text = self.build(rows_with([0.5, 0.0]), 24000, dirty=True, referee="0" * 64, seed="1", advice="0.7")
        for needle in ("6,000 of 24,000 pairs", "working tree was not clean", "referee", "seed", "advice"):
            self.assertIn(needle, text)
        self.assertNotIn("No deviation", text)


class SecondaryTests(unittest.TestCase):
    def test_sensitivity_runs_are_tabulated_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            rows = rows_with([0.5, 0.0])
            primary = write_run(Path(t) / "primary", rows)
            low = write_run(Path(t) / "low", rows_with([0.0, 0.0, 0.5, -0.5], per_band=500), advice="0.25")
            report_text = report.build_report(primary, {"0.25": low}, expected_pairs=len(rows), referee_sha=REFEREE_SHA)
        self.assertIn("advice taken 0.25", report_text)
        self.assertIn("1,500 pairs", report_text)

    def test_a_departure_in_a_sensitivity_run_is_not_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            rows = rows_with([0.5, 0.0])
            primary = write_run(Path(t) / "primary", rows)
            low = write_run(Path(t) / "low", rows_with([0.0, 0.5], per_band=500), advice="0.25", dirty=True)
            text = report.build_report(primary, {"0.25": low}, expected_pairs=len(rows), referee_sha=REFEREE_SHA)
        self.assertIn("departure: The working tree was not clean", text)

    def test_per_band_results_and_scores_are_included(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            rows = rows_with([0.5, 0.0])
            text = report.build_report(write_run(Path(t) / "p", rows), {}, len(rows), REFEREE_SHA)
        for band in ("1100", "1500", "1900"):
            self.assertIn(band, text)
        self.assertIn("mean score", text.lower())


if __name__ == "__main__":
    unittest.main()
