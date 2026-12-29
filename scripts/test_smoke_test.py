"""Tests for the smoke test's pure logic."""

import unittest

import smoke_test as st


class FailureStatus(unittest.TestCase):
    def test_app_control_block_is_blocked_not_failed(self):
        output = (
            "error: could not execute process `probe.exe` (never executed)\n"
            "  An Application Control policy has blocked this file. (os error 4551)"
        )
        result = st.failure("rust", output)
        self.assertEqual(result.status, st.BLOCKED)
        self.assertIn("Smart App Control", result.detail)

    def test_python_dll_block_is_blocked(self):
        output = "[WinError 4551] An Application Control policy has blocked this file"
        self.assertEqual(st.failure("torch", output).status, st.BLOCKED)

    def test_other_errors_fail_with_the_first_error_line(self):
        result = st.failure("rust", "Compiling x\nerror: linker `link.exe` not found\nnote: y")
        self.assertEqual(result.status, st.FAIL)
        self.assertEqual(result.detail, "error: linker `link.exe` not found")

    def test_no_output_still_fails_with_a_message(self):
        result = st.failure("rust", "")
        self.assertEqual(result.status, st.FAIL)
        self.assertTrue(result.detail)


class ExitCode(unittest.TestCase):
    def results(self, *statuses):
        return [st.Result("x", status, "") for status in statuses]

    def test_all_pass_is_zero(self):
        self.assertEqual(st.exit_code(self.results(st.PASS, st.PASS)), 0)

    def test_blocked_is_distinct_from_pass_and_fail(self):
        self.assertEqual(st.exit_code(self.results(st.PASS, st.BLOCKED)), 2)

    def test_fail_wins_over_blocked(self):
        self.assertEqual(st.exit_code(self.results(st.BLOCKED, st.FAIL)), 1)


class Table(unittest.TestCase):
    def test_is_a_markdown_table_with_aligned_columns(self):
        table = st.format_table([st.Result("rust", st.PASS, "ok"), st.Result("bullet cuda", st.BLOCKED, "no a|b")])
        self.assertEqual(
            table.splitlines(),
            [
                "| Check       | Status  | Detail  |",
                "|-------------|---------|---------|",
                "| rust        | PASS    | ok      |",
                "| bullet cuda | BLOCKED | no a\\|b |",
            ],
        )


class Blackwell(unittest.TestCase):
    def test_sm_120_is_blackwell(self):
        self.assertTrue(st.has_blackwell(["sm_90", "sm_120"]))

    def test_older_architectures_are_not(self):
        self.assertFalse(st.has_blackwell(["sm_75", "sm_90"]))

    def test_cpu_build_lists_nothing(self):
        self.assertFalse(st.has_blackwell([]))


class FastchessOutput(unittest.TestCase):
    GAME = "Finished game {} (a vs b): {}\n"

    def test_all_games_finished_normally(self):
        output = self.GAME.format(1, "1-0 {White mates}") + self.GAME.format(2, "1/2-1/2 {Draw by 3-fold repetition}")
        self.assertEqual(st.match_problem(output, 2), None)

    def test_missing_game_is_a_problem(self):
        self.assertIn("1 of 2", st.match_problem(self.GAME.format(1, "1-0 {White mates}"), 2))

    def test_abnormal_endings_are_problems(self):
        for ending in (
            "0-1 {White loses on time}",
            "0-1 {White makes an illegal move: 0000}",
            "1-0 {Black disconnects}",
            "1-0 {Black's connection stalls}",
        ):
            with self.subTest(ending):
                self.assertIn(ending, st.match_problem(self.GAME.format(1, ending), 1))


if __name__ == "__main__":
    unittest.main()
