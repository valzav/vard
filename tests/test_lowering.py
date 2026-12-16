"""Run the scenarios of the lowering probe and of the release gate."""

from __future__ import annotations

import unittest
from pathlib import Path

from vard import scenarios

ROOT = Path(__file__).resolve().parent.parent
PROBE = str(ROOT / "tests/scenarios/lowering.md")
RELEASE_GATE = ROOT / "examples/release-gate"


class Probe(unittest.TestCase):
    def test_scenarios(self):
        suite = scenarios.suite(PROBE, PROBE)
        for result in scenarios.run(suite):
            with self.subTest(result.name):
                self.assertTrue(result.ok, result.problems)


class ReleaseGate(unittest.TestCase):
    def test_scenarios(self):
        suite = scenarios.suite(
            str(RELEASE_GATE / "SKILL.md"), str(RELEASE_GATE / "scenarios.md")
        )
        for result in scenarios.run(suite):
            with self.subTest(result.name):
                self.assertTrue(result.ok, result.problems)


if __name__ == "__main__":
    unittest.main()
