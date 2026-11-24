"""Compare current behaviour with the golden files captured at the baseline commit.

Run: python -m unittest tests.parity.test_parity_golden -v
Any difference must be listed in the register of intentional changes (CHANGELOG.md) and the golden updated in the
same commit; refactor commits must leave every golden untouched.
"""
from __future__ import annotations

import unittest

from tests.parity import golden_lib as G


class ParityGoldenTests(unittest.TestCase):
    maxDiff = None

    def _check(self, name: str) -> None:
        actual = G.COMPUTERS[name]()
        golden = G.load_golden(name)
        if name == "cli_help" and golden.get("python") != actual.get("python"):
            self.skipTest(f"cli_help golden captured on Python {golden.get('python')}, running {actual.get('python')}")
        problems = G.diff(actual, golden)
        self.assertEqual([], problems, f"{name}: {len(problems)} difference(s) against golden")

    def test_cli_help(self) -> None:
        self._check("cli_help")

    def test_openapi_routes_and_models(self) -> None:
        self._check("openapi")

    def test_db_schema_and_seed(self) -> None:
        self._check("db_schema")

    def test_project_flow(self) -> None:
        self._check("project_flow")

    def test_assemble_probe(self) -> None:
        self._check("assemble_probe")


if __name__ == "__main__":
    unittest.main()
