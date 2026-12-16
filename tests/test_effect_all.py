"""`all x in S [where C]:` in `effects:` calls its actions once for each item
(docs/language-reference.md §4.13). A scenario's `effects` line states the calls of one
such line in any order, and `vard verify` compares the effects in any order."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_model_scenarios import Case, failed_lines

from vard import verify

MODEL = """\
describe Feeds

codes:
    not_permitted  blocked

entity Feed:
    path: text identity
    active: bool

state feeds: set[Feed]

describe Server:
    action rebuild(f: Feed)
    action notify(path: text, n: int)
    action audit()

contract wiki
    actors: user
    default deny: not_permitted
    events: render

event render(paths: list[text], n: int) by user:
    effects:
        audit()
        all f in before.feeds where f.active:
            rebuild(f)
        all p in paths:
            notify(p, n) when n > 0
"""
FEEDS = (
    '{Feed(path: "b", active: true), Feed(path: "a", active: true), '
    'Feed(path: "c", active: false)}'
)
EFFECTS = (
    'audit(), rebuild(Feed(path: "b", active: true)), '
    'rebuild(Feed(path: "a", active: true)), notify("x", 2), notify("y", 2)'
)


def scenarios(effects: str = EFFECTS, n: int = 2) -> str:
    return f"""\
describe FeedsScenarios as Feeds from "feeds.vard"

scenario "Render calls its actions for each item":
    given feeds == {FEEDS}
    when render(paths: ["y", "x"], n: {n}) by user
    then after.feeds == {FEEDS}
    effects {effects}
"""


class Scenarios(Case):
    def run_with(self, text: str, model: str = MODEL) -> tuple[int, str]:
        files = {"feeds.vard": model, "feeds_scenarios.vard": text}
        return self.scenarios(files, "feeds_scenarios.vard")

    def test_each_item_gives_one_call(self):
        code, out = self.run_with(scenarios())
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 lines pass", out)

    def test_the_calls_of_one_line_stand_in_any_order(self):
        reordered = EFFECTS.replace(
            'notify("x", 2), notify("y", 2)', 'notify("y", 2), notify("x", 2)'
        )
        code, out = self.run_with(scenarios(reordered))
        self.assertEqual(code, 0, out)

    def test_a_wrong_list_of_calls_fails_the_effects_line(self):
        rebuilt = 'rebuild(Feed(path: "b", active: true)), rebuild(Feed(path: "a", active: true))'
        for name, effects in (
            (
                "the lines out of order",
                EFFECTS.replace(f"audit(), {rebuilt}", f"{rebuilt}, audit()"),
            ),
            ("a call missing", EFFECTS.replace(', notify("y", 2)', "")),
            ("a call too many", EFFECTS + ', notify("z", 2)'),
        ):
            with self.subTest(name):
                code, out = self.run_with(scenarios(effects))
                self.assertEqual(code, 1, out)
                self.assertEqual(failed_lines(out), [f"effects {effects}"])

    def test_where_and_when_limit_the_calls(self):
        # Without `where`, the inactive feed is rebuilt too.
        code, out = self.run_with(scenarios(), MODEL.replace(" where f.active", ""))
        self.assertEqual(code, 1, out)
        # `when` holds for no item.
        code, out = self.run_with(
            scenarios(EFFECTS.replace(', notify("x", 2), notify("y", 2)', ""), n=0)
        )
        self.assertEqual(code, 0, out)


class Items(Case):
    def test_a_repeated_list_item_is_an_item_of_its_own(self):
        files = {"feeds.vard": MODEL}
        repeated = scenarios(EFFECTS.replace('notify("y", 2)', 'notify("x", 2)'))
        files["feeds_scenarios.vard"] = repeated.replace('["y", "x"]', '["x", "x"]')
        code, out = self.scenarios(files, "feeds_scenarios.vard")
        self.assertEqual(code, 0, out)
        once = repeated.replace(', notify("x", 2), notify("x", 2)', ', notify("x", 2)')
        files["feeds_scenarios.vard"] = once.replace('["y", "x"]', '["x", "x"]')
        code, out = self.scenarios(files, "feeds_scenarios.vard")
        self.assertEqual(code, 1, out)

    def test_nested_alls_give_a_call_for_each_pair(self):
        nested = MODEL.replace(
            "        audit()\n",
            '        all a in ["a", "b"]:\n            all b in ["c", "d"]:\n'
            "                audit()\n",
        )
        feeds = {"a": {"active": False}}
        snapshot = {
            "state": {"feeds": feeds},
            "host": {},
            "attempt": {
                "actor": "user",
                "event": "render",
                "args": {"paths": [], "n": 0},
            },
            "after": {"feeds": feeds},
            "response": {},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "feeds.vard"))
            Path(path).write_text(nested)
            for count, result in ((4, "conforms"), (3, "nonconforming")):
                with self.subTest(count):
                    snapshot["effects"] = ["audit()"] * count
                    found = verify.check(path, json.dumps(snapshot))
                    self.assertEqual(found.result, result, found.message())

    def test_a_set_or_a_condition_in_the_range_reads_each_distinct_item(self):
        # Only the list that `all` ranges over keeps its positions: `set(xs)` and the
        # `in xs` of a filter read each distinct value, as they do anywhere else.
        for name, line, count in (
            ("a set of the list", "        all p in set(paths):\n", 1),
            (
                "a filter that reads the list",
                "        all f in {f in before.feeds where f.path in paths}:\n",
                1,
            ),
        ):
            with self.subTest(name):
                model = MODEL.replace(
                    "        audit()\n", f"{line}            audit()\n"
                )
                feeds = {"x": {"active": True}}
                snapshot = {
                    "state": {"feeds": feeds},
                    "host": {},
                    "attempt": {
                        "actor": "user",
                        "event": "render",
                        "args": {"paths": ["x", "x"], "n": 0},
                    },
                    "after": {"feeds": feeds},
                    "response": {},
                    "effects": ["audit()"] * count + ['rebuild("x")'],
                }
                with tempfile.TemporaryDirectory() as tmp:
                    path = str(Path(tmp, "feeds.vard"))
                    Path(path).write_text(model)
                    found = verify.check(path, json.dumps(snapshot))
                self.assertEqual(found.result, "conforms", found.message())

    def test_a_markdown_scenario_takes_the_calls_of_one_line_in_any_order(self):
        suite = """\
```toml
# base: render
[state.feeds]
[attempt]
actor = "user"
event = "render"
[attempt.args]
paths = ["b", "a"]
n = 2
```

```toml
name = "Render notifies each path"
base = "render"
expect = "admitted"
transition = "conforms"
effects = ["audit()", 'notify("b", 2)', 'notify("a", 2)']
```
"""
        code, out, err = self.run_in(
            {"feeds.vard": MODEL, "feeds.md": suite},
            ".",
            "scenarios",
            "feeds.vard",
            "feeds.md",
        )
        self.assertEqual(code, 0, out + err)


class Checks(Case):
    def test_an_all_ranges_over_a_collection_of_actions(self):
        for old, new, problem in (
            ("all p in paths:", "all p in n:", "`in` needs a collection, not number"),
            ("            notify(p, n) when n > 0", "            notify(p)", "notify"),
            (
                "            rebuild(f)",
                "            rebuilt(f)",
                "rebuilt is not a described action",
            ),
        ):
            with self.subTest(new):
                code, problems = self.problems(
                    {"feeds.vard": MODEL.replace(old, new)}, "feeds.vard"
                )
                self.assertEqual(code, 1, problems)
                self.assertIn(problem, " ".join(problems))


class Verify(unittest.TestCase):
    def verdict(self, effects: list[str]) -> verify.Verdict:
        feeds = {"a": {"active": True}, "b": {"active": True}, "c": {"active": False}}
        snapshot = {
            "state": {"feeds": feeds},
            "host": {},
            "attempt": {
                "actor": "user",
                "event": "render",
                "args": {"paths": ["x"], "n": 1},
            },
            "after": {"feeds": feeds},
            "response": {},
            "effects": effects,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "feeds.vard"))
            Path(path).write_text(MODEL)
            return verify.check(path, json.dumps(snapshot))

    def test_the_performed_effects_compare_in_any_order(self):
        performed = ['notify("x", 1)', 'rebuild("b")', "audit()", 'rebuild("a")']
        result = self.verdict(performed)
        self.assertEqual(result.result, "conforms", result.message())
        result = self.verdict(performed[:-1])
        self.assertEqual(result.result, "nonconforming", result.message())
