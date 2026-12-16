"""Rule scenarios: models that keep or break the rules of descriptions
(vard.rule_scenarios), and the shop interface's scenario file."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard import rule_evaluator, rule_scenarios
from vard.cli import main
from vard.scenarios import ScenarioError

ROOT = Path(__file__).parent.parent
ADMIN_UI = ROOT / "examples/shop/admin_ui.vard"
EVENT_RULES = ROOT / "tests/scenarios/event-rules.md"
UI_RULES = ROOT / "tests/scenarios/ui-rules.md"
# A Markdown scenario file whose bases are toml, not Vard models.
SNAPSHOTS = ROOT / "examples/shop/scenarios.md"

DESCRIPTION = """\
describe UI:
    rule codes:
        title_required
    element page:
        title: text?
        content: list[element]  main
        requires:
            exists title else title_required
"""

BASE = """\
```vard
# base: home
describe Pages as UI from "ui.vard"

page Home:
    title: "Home"
    content: []
```
"""


def scenario(**fields: object) -> str:
    """A TOML scenario fence; JSON writes its strings, lists, and inline tables."""

    def value(v: object) -> str:
        if isinstance(v, dict):
            pairs = ", ".join(f"{json.dumps(k)} = {value(x)}" for k, x in v.items())
            return "{ " + pairs + " }"
        return json.dumps(v)

    lines = [f"{key} = {value(v)}" for key, v in fields.items()]
    return "```toml\n" + "\n".join(lines) + "\n```\n"


KEPT = scenario(name="A page with a title", base="home", expect=[])
BROKEN = scenario(
    name="A page without a title",
    base="home",
    replace={'    title: "Home"\n': ""},
    expect=["UI title_required"],
    sites=[4],
)


class RuleScenarios(unittest.TestCase):
    def files(self, *fences: str) -> tuple[str, str]:
        """A description beside its scenario file, in a folder the test removes."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        Path(tmp, "ui.vard").write_text(DESCRIPTION)
        Path(tmp, "rules.md").write_text(BASE + "".join(fences))
        return str(Path(tmp, "ui.vard")), str(Path(tmp, "rules.md"))

    def results(self, *fences: str) -> list[rule_scenarios.Result]:
        source, path = self.files(*fences)
        return rule_scenarios.run_all(rule_scenarios.suite(source, path))

    def test_a_rule_file_has_vard_bases(self):
        _, path = self.files(KEPT)
        self.assertTrue(rule_scenarios.is_rule_file(path))
        self.assertFalse(rule_scenarios.is_rule_file(str(SNAPSHOTS)))

    def test_an_example_fence_is_no_base(self):
        # A ```vard example in a snapshot file keeps it a snapshot file, and a rule
        # file skips its examples.
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        path = Path(tmp, "snapshots.md")
        path.write_text(SNAPSHOTS.read_text() + "```vard\nform X:\n```\n")
        self.assertFalse(rule_scenarios.is_rule_file(str(path)))
        example = "```vard\nform X:\n    field y\n```\n"
        _, rules = self.files(example, KEPT)
        self.assertTrue(rule_scenarios.is_rule_file(rules))
        bases, scenarios = rule_scenarios.load(rules)
        self.assertEqual((list(bases), len(scenarios)), (["home"], 1))

    def test_a_description_named_scenario_vard_is_read(self):
        # The model takes a name that no file beside the description has.
        source, path = self.files(KEPT, BROKEN)
        folder = Path(source).parent
        Path(source).rename(folder / "scenario.vard")
        Path(path).write_text(
            Path(path).read_text().replace('from "ui.vard"', 'from "scenario.vard"')
        )
        prepared = rule_scenarios.suite(str(folder / "scenario.vard"), path)
        self.assertEqual(Path(prepared[0].entry).name, "scenario-2.vard")
        results = rule_scenarios.run_all(prepared)
        self.assertEqual(
            [(r.ok, r.problems) for r in results], [(True, []), (True, [])]
        )

    def test_a_scenario_needs_its_keys(self):
        source, path = self.files('```toml\nname = "x"\nbase = "home"\n```\n')
        with self.assertRaises(ScenarioError):
            rule_scenarios.suite(source, path)
        source, path = self.files(scenario(name="x", base="home", expect=[], extra="y"))
        with self.assertRaises(ScenarioError):
            rule_scenarios.suite(source, path)

    def test_findings_and_sites_are_compared(self):
        results = self.results(KEPT, BROKEN)
        self.assertEqual([r.ok for r in results], [True, True])
        self.assertEqual(results[1].found, ["UI title_required"])
        self.assertEqual(results[1].sites, [4])
        wrong = BROKEN.replace("sites = [4]", "sites = [5]")
        missed = KEPT.replace("expect = []", 'expect = ["UI title_required"]')
        results = self.results(wrong, missed)
        self.assertEqual([r.ok for r in results], [False, False])
        self.assertIn("expected sites [5], not [4]", results[0].problems)
        self.assertIn("expected ['UI title_required']", results[1].problems)

    def test_a_scenario_that_cannot_run_fails(self):
        cases = [
            (
                scenario(name="x", base="home", replace={"nowhere": ""}, expect=[]),
                "replace: 'nowhere' occurs 0 times in the base, not once",
            ),
            (scenario(name="x", base="away", expect=[]), "no base 'away'"),
            (
                scenario(
                    name="x", base="home", replace={"title: ": "titel: "}, expect=[]
                ),
                "scenario.vard:5: a line here names its element",
            ),
        ]
        for fence, fragment in cases:
            with self.subTest(fragment=fragment):
                results = self.results(fence)
                self.assertFalse(results[0].ok)
                self.assertTrue(
                    any(fragment in p for p in results[0].problems), results[0].problems
                )

    def test_mutation_reports_a_rule_no_scenario_breaks(self):
        source, path = self.files(KEPT)
        prepared = rule_scenarios.suite(source, path)
        # No scenario of the page without a title: the rule is taken out, and the scenario still passes.
        survivors = rule_scenarios.mutate(prepared)
        self.assertEqual(len(survivors), 1)
        # The rule stands in the description that the base imports, and the line names that file.
        self.assertEqual(Path(survivors[0].split(":")[0]), Path(source))
        self.assertTrue(survivors[0].endswith("ui.vard:8: UI title_required"))
        source, path = self.files(KEPT, BROKEN)
        self.assertEqual(rule_scenarios.mutate(rule_scenarios.suite(source, path)), [])

    def test_mutation_tells_and_from_or(self):
        # Two scenarios whose rules differ only in `and` and `or` are two groups: the first breaks its rule, and no scenario breaks the rule of the second.
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        both = 'e.actor == "staff" and e.actor == "guest"'
        base = (
            "```vard\n# base: actors\ndescribe Actors\n\nrule codes:\n    wrong_actor\n\n"
            f"requires:\n    all e: event:\n        {both}\n    else wrong_actor\n\n"
            "codes:\n    denied  blocked\n\ncontract actors\n    actors: staff, guest\n"
            "    default deny: denied\n    events: go\n\nevent go() by staff:\n"
            "    requires:\n        true  else denied\n```\n"
        )
        broken = scenario(name="and", base="actors", expect=["Actors wrong_actor"])
        either = both.replace(" and ", " or ")
        kept = scenario(name="or", base="actors", replace={both: either}, expect=[])
        path = Path(tmp, "rules.md")
        for fences, undetected in ((kept, 1), (broken + kept, 1), (broken, 0)):
            with self.subTest(fences=fences):
                path.write_text(base + fences)
                prepared = rule_scenarios.suite(str(path), str(path))
                results = rule_scenarios.run_all(prepared)
                self.assertEqual([r.problems for r in results if not r.ok], [])
                self.assertEqual(len(rule_scenarios.mutate(prepared)), undetected)

    def test_mutation_tells_two_codes_and_two_descriptions_apart(self):
        # Two scenarios whose rules differ only in the code, or only in the description, are two groups: the second breaks its rule, and no scenario breaks the rule of the first.
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        base = (
            "```vard\n# base: actors\ndescribe Actors\n\nrule codes:\n    wrong_actor\n\n"
            'requires:\n    all e: event:\n        e.actor == "staff"\n'
            "    else wrong_actor\n\n"
            "codes:\n    denied  blocked\n\ncontract actors\n    actors: staff, guest\n"
            "    default deny: denied\n    events: go\n\nevent go() by staff:\n"
            "    requires:\n        true  else denied\n```\n"
        )
        kept = scenario(name="kept", base="actors", expect=[])
        by_guest = {"event go() by staff": "event go() by guest"}
        for change, finding in (
            (
                {
                    "rule codes:\n    wrong_actor": "rule codes:\n    other_actor",
                    "    else wrong_actor": "    else other_actor",
                },
                "Actors other_actor",
            ),
            ({"describe Actors": "describe Others"}, "Others wrong_actor"),
            ({}, "Actors wrong_actor"),
        ):
            with self.subTest(change=change):
                broken = scenario(
                    name="broken",
                    base="actors",
                    replace=change | by_guest,
                    expect=[finding],
                )
                path = Path(tmp, "rules.md")
                path.write_text(base + kept + broken)
                prepared = rule_scenarios.suite(str(path), str(path))
                results = rule_scenarios.run_all(prepared)
                self.assertEqual([r.problems for r in results if not r.ok], [])
                survivors = rule_scenarios.mutate(prepared)
                # The same rule in both scenarios is one group, and the second scenario detects it.
                self.assertEqual(len(survivors), 1 if change else 0, survivors)
                if change:
                    self.assertTrue(survivors[0].endswith("Actors wrong_actor"))

    def test_the_shop_interface_scenarios_pass(self):
        prepared = rule_scenarios.suite(str(ADMIN_UI), str(UI_RULES))
        results = rule_scenarios.run_all(prepared)
        self.assertEqual([r.name for r in results if not r.ok], [])
        self.assertGreater(len(results), 10)

    def test_a_rule_that_is_taken_out_leaves_the_findings_of_the_others(self):
        suites = ((ADMIN_UI, UI_RULES), (EVENT_RULES, EVENT_RULES))
        for source, path in suites:
            for p in rule_scenarios.suite(str(source), str(path)):
                whole = rule_evaluator.findings(p.trees, p.relations)
                for number in p.rules:
                    with self.subTest(p.scenario["name"], rule=number):
                        left = rule_evaluator.findings(p.trees, p.relations, number)
                        self.assertEqual(
                            left, {row for row in whole if row[0] != number}
                        )

    def test_vard_scenarios_runs_a_rule_file(self):
        source, path = self.files(KEPT, BROKEN)
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["scenarios", "--mutate", source, path])
        self.assertEqual(code, 0)
        self.assertIn(
            "2 of 2 scenarios pass\n1 of 1 rule deletions detected\n", out.getvalue()
        )

    def test_vard_scenarios_names_a_scenario_file_that_it_cannot_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            gone = str(Path(tmp) / "gone.md")
            err = io.StringIO()
            with redirect_stderr(err):
                code = main(["scenarios", gone, gone])
        self.assertEqual(code, 2)
        self.assertEqual(
            err.getvalue(),
            f"vard: {gone}:1: cannot read the file: No such file or directory\n",
        )


if __name__ == "__main__":
    unittest.main()
