"""How an event gives a host function an argument that is a structure, a list, or a set (docs/language-reference.md §4.13): the row of the function holds the argument by the sort of its parameter, with every field of a structure that a constructor builds; a missing argument gives no row; and a scenario writes the argument as a line writes the value, a set of its items in any order."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.parse import CompileError
from vard.schema import Schema
from vard.step import Steps

HEAD = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: user
    default deny: denied
    events: go

"""


def attempt(host: dict, **args: object) -> dict:
    return {
        "state": {},
        "host": host,
        "attempt": {"actor": "user", "event": "go", "args": args},
    }


class Arguments(ProjectCase):
    def run_model(
        self, body: str, snapshot: dict, command: str = "decide"
    ) -> tuple[int, str]:
        files = {"root.vard": HEAD + body, "attempt.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_constructor_gives_the_row_every_field_that_it_builds(self):
        # The row of `Point(x: n)` holds the value of `n`, and not the default of x.
        body = (
            "struct Point:\n    x: int = 0\n\n"
            "describe Source:\n    host n: int\n    host check(p: Point): bool\n\n"
            "event go() by user:\n    requires:\n        check(Point(x: n))  else bad\n"
        )
        rows = [[{"x": 0}, True], [{"x": 3}, False]]
        code, said = self.run_model(body, attempt({"n": 3, "check": rows}))
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad", said)
        code, said = self.run_model(body, attempt({"n": 0, "check": rows}))
        self.assertEqual((code, said), (0, ""))

    def test_a_list_of_the_response_gives_its_items_by_their_fields(self):
        body = (
            "struct Point:\n    x: int\n\n"
            "describe Source:\n    host fits(ps: list[Point]): bool\n\n"
            "event go() by user:\n    returns:\n        ps: list[Point]\n"
            "    ensures:\n        fits(ps)\n"
        )
        snapshot = attempt({"fits": [[[{"x": 1}], True], [[{"x": 2}], False]]})
        snapshot |= {"after": {}, "response": {"ps": [{"x": 1}]}}
        code, said = self.run_model(body, snapshot, "verify")
        self.assertEqual(code, 0, said)
        snapshot["response"] = {"ps": [{"x": 2}]}
        code, said = self.run_model(body, snapshot, "verify")
        self.assertEqual(code, 1, said)

    def test_a_missing_argument_gives_no_records(self):
        # The conditions under `all` over a missing collection break (§5.3).
        body = (
            "entity Item:\n    id: int identity\n    n: int\n\n"
            "state items: set[Item]\n\n"
            "describe Source:\n    host f(p: int?): set[Item]\n\n"
            "event go(p: int?) by user:\n    requires:\n"
            "        all i in f(p):\n            i.n > 0\n        else bad\n"
        )
        snapshot = attempt({"f": []})
        snapshot["state"] = {"items": {}}
        code, said = self.run_model(body, snapshot)
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad", said)

    def test_a_missing_structure_gives_no_row(self):
        body = (
            "struct Point:\n    x: int\n\n"
            "describe Source:\n    host f(p: Point?): int?\n\n"
            "event go(p: Point?) by user:\n    requires:\n        missing f(p)  else bad\n"
        )
        code, said = self.run_model(body, attempt({"f": []}))
        self.assertEqual((code, said), (0, ""))

    def test_an_item_takes_the_sort_of_the_items_of_the_parameter(self):
        # 2147483648 passes an `int`, and fits a decimal(19, 0).
        body = (
            "describe Source:\n    host f(p: list[decimal(19, 0)]): bool\n\n"
            "event go() by user:\n    requires:\n        f([2147483648])  else bad\n"
        )
        code, said = self.run_model(body, attempt({"f": [[["2147483648"], True]]}))
        self.assertEqual((code, said), (0, ""))

    def test_a_field_group_that_its_input_keeps_in_part_stops(self):
        body = (
            "struct Box:\n    group size:\n        w: int\n        h: int\n\n"
            "input Width: Box[-h]\n\n"
            "describe Source:\n    host f(p: Box.size): bool\n\n"
            "event go(p: Width) by user:\n    requires:\n        f(p.size)  else bad\n"
        )
        code, out, err = self.run_in(
            {"root.vard": HEAD + body}, ".", "check", "root.vard"
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn(
            "root.vard:24: go, admission: a field group that its input keeps in part as an argument of f does not lower yet",
            out,
        )

    def test_a_step_stops_at_an_argument_that_reads_the_state_after(self):
        body = (
            "entity Item:\n    id: int identity\n    n: int\n\n"
            "state items: set[Item]\n\n"
            "struct Point:\n    x: int = 2\n\n"
            "describe Source:\n    host check(p: Point): int\n\n"
            "event go() by user:\n    ensures:\n"
            "        after.items[1] == Item(id: 1, n: check(Point(x: after.items[1].n)))\n"
        )
        snapshot = attempt({"check": [[{"x": 2}, 2], [{"x": 3}, 3]]})
        snapshot["state"] = {"items": {"1": {"n": 3}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(HEAD + body, encoding="utf-8")
            steps = Steps(Schema(application.load(str(path))))
            with self.assertRaises(CompileError) as raised:
                steps.step(snapshot)
        self.assertIn("reads the state after the event", raised.exception.message)


class Scenarios(ProjectCase):
    def scenarios(self, body: str) -> tuple[int, str]:
        code, out, err = self.run_in(
            {"root.vard": HEAD + body}, ".", "scenarios", "root.vard"
        )
        return code, out + err

    def test_a_set_names_one_row_whatever_the_order_of_its_items(self):
        # The local given replaces the shared one (§11).
        body = (
            "describe Source:\n    host check(s: set[text]): bool\n\n"
            'event go() by user:\n    requires:\n        check({"a", "b"})  else bad\n\n'
            'given check({"a", "b"}) == false\n\n'
            'scenario "The local row":\n    given check({"b", "a"}) == true\n'
            "    when go() by user\n    then admitted\n"
        )
        code, said = self.scenarios(body)
        self.assertEqual(code, 0, said)
        self.assertIn("1 of 1 scenarios pass", said)

    def test_a_scenario_writes_a_field_group(self):
        body = (
            "struct Box:\n    group size:\n        w: int\n        h: int\n\n"
            "describe Source:\n    host check(s: Box.size): bool\n\n"
            "event go() by user:\n    requires:\n        check(Box.size(w: 2, h: 3))  else bad\n\n"
            'scenario "A field group":\n    given check(Box.size(w: {h})) == true\n'
            "    when go() by user\n    then admitted\n"
        )
        code, said = self.scenarios(body.format(h="2, h: 3"))
        self.assertEqual(code, 0, said)
        code, said = self.scenarios(body.format(h="2, h: 4"))
        self.assertNotEqual(code, 0, said)
        self.assertIn("an evaluation error", said)
        code, said = self.scenarios(body.format(h="2"))
        self.assertNotEqual(code, 0, said)
        self.assertIn("this Box.size lacks h", said)


if __name__ == "__main__":
    unittest.main()
