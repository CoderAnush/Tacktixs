"""Where the page finds the engine and network. Run:  python test_config.py"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import config


class ConfigTests(unittest.TestCase):
    def test_environment_variables_name_the_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            engine, net = Path(folder) / "e.exe", Path(folder) / "n.nnue"
            engine.write_bytes(b"x"), net.write_bytes(b"x")
            found = config.load_config({"TACKTIXS_ENGINE": str(engine), "TACKTIXS_NET": str(net)})
            self.assertEqual((found.engine, found.net, found.problems), (engine, net, ()))

    def test_a_named_file_that_does_not_exist_is_reported_with_the_setting_that_names_it(self) -> None:
        found = config.load_config({"TACKTIXS_ENGINE": r"Z:\no\engine.exe", "TACKTIXS_NET": r"Z:\no\net.nnue"})
        self.assertIsNone(found.engine)
        self.assertIsNone(found.net)
        self.assertEqual(len(found.problems), 2)
        self.assertIn("TACKTIXS_ENGINE", found.problems[0])
        self.assertIn("TACKTIXS_NET", found.problems[1])

    def test_nothing_configured_and_nothing_beside_the_package_says_where_to_set_it(self) -> None:
        found = config.load_config({"PATH": ""})
        if found.engine is None:
            self.assertTrue(any("TACKTIXS_ENGINE" in p for p in found.problems))
        if found.net is None:
            self.assertTrue(any("TACKTIXS_NET" in p for p in found.problems))


if __name__ == "__main__":
    unittest.main()
