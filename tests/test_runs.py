"""The constructs of an event that the lowering to Datalog could not run and that Vard runs (docs/language-reference.md §13 lists what it cannot run yet). The events of tests/scenarios/runs.vard each hold the constructs of one group, and runs.md holds their scenarios."""

from __future__ import annotations

import unittest
from pathlib import Path

from vard import scenarios

PROBE = Path(__file__).parent / "scenarios"


class Runs(unittest.TestCase):
    def setUp(self):
        self.suite = scenarios.suite(str(PROBE / "runs.vard"), str(PROBE / "runs.md"))

    def test_scenarios(self):
        for result in scenarios.run(self.suite):
            with self.subTest(result.name):
                self.assertTrue(result.ok, result.problems)

    def test_a_scenario_detects_each_unit_that_a_mutation_run_takes_out(self):
        self.assertEqual(scenarios.mutate(self.suite), [])


if __name__ == "__main__":
    unittest.main()
