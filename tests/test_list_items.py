"""A list or a set that is an item of a list or a set (docs/language-reference.md §5.2): a line reads its items under `all`, `some`, `in`, `count`, `sum`, and a filter, compares it with a list or a set that is no item, and gives it to a definition and to an effect, whatever holds the list or the set of it."""

from __future__ import annotations

import json

from test_project import ProjectCase

HEAD = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

struct Row:
    n: int
    ok: bool = true
    box: Box?

entity Box:
    id: int identity
    rows: list[list[int]]
    sets: set[set[text]]

state boxes: set[Box]

let big(xs: list[int]) = count(xs) > 1
let same(a: list[int], b: list[int]) = a == b
let total(xs: list[int]) = sum(x for x in xs)
let many(rows: list[list[int]]) = some(m in rows where 2 in m)

describe Source:
    host grid: list[list[decimal(5, 2)]]
    action log_xs(xs: list[int])

event go(c: bool, ms: list[list[int]], ss: set[set[text]], deep: list[list[Row]], flags: list[list[bool]], row: list[int], cube: list[list[list[int]]]) by staff:
    requires:
        exists before.boxes[1]  else denied
"""
STATE = {"boxes": {"1": {"rows": [[1, 2], [], [3]], "sets": [["b", "a"], ["c"]]}}}
HOST = {"grid": [["1.50", 2], []]}
ARGS = {
    "c": False,
    "ms": [[1, 2], [3, 3, 4], []],
    "ss": [["x", "y", "x"], []],
    "deep": [[{"n": 1, "box": 1}, {"n": 2, "ok": False}], []],
    "flags": [[True, False], [False]],
    "row": [3, 3, 4],
    "cube": [[[1], [2, 3]], []],
}

# The line of `go` that a test adds.
LINE = len(HEAD.splitlines()) + 1


class ListItems(ProjectCase):
    def go(
        self,
        line: str,
        command: str = "decide",
        effect: str = "",
        told: list | None = None,
    ) -> tuple[int, str]:
        model = HEAD + f"        {line}  else bad\n"
        if effect:
            model += f"    effects:\n        {effect}\n"
        attempt = {"actor": "staff", "event": "go", "args": ARGS}
        given = {"state": STATE, "host": HOST, "attempt": attempt}
        if told is not None:
            given |= {"after": STATE, "response": {}, "effects": told}
        given = json.dumps(given)
        files = {"root.vard": model, "attempt.json": given}
        arguments = (
            ["root.vard"] if command == "check" else ["root.vard", "attempt.json"]
        )
        code, out, err = self.run_in(files, ".", command, *arguments)
        return code, (out + err).strip()

    def holds(self, line: str) -> bool:
        code, said = self.go(line)
        self.assertIn(code, (0, 2), said)
        self.assertNotIn("could not decide", said)
        return code == 0

    def test_a_line_reads_the_items_of_an_item_that_is_a_list_or_a_set(self):
        for line, holds in (
            ("count({m in ms where count(m) > 0}) == 2", True),
            ("count({m in ms where count(m) == 3}) == 1", True),
            ("some(m in ms where 4 in m)", True),
            ("some(m in ms where 5 in m)", False),
            ("some(m in ms where 4 not in m)", True),
            ("count({m in ms where some(x in m where x <= 0)}) == 0", True),
            ("some(m in ms where some(x in m where x == 2))", True),
            ("count({m in ms where count({x in m where x == 3}) == 2}) == 1", True),
            ("sum(sum(x for x in m) for m in ms) == 13", True),
            ("sum(total(m) for m in ms) == 13", True),
            ("count({m in ms where big(m)}) == 2", True),
            # A list compares with a list in the order of its items, and a set with a set in any order.
            ("some(m in ms where m == [1, 2])", True),
            ("some(m in ms where m == [2, 1])", False),
            ("some(m in ms where m == row)", True),
            ("some(m in ms where same(m, row))", True),
            ("some(m in ms where same(m, [1, 2]))", True),
            ("count({m in ms where m != []}) == 2", True),
            ("count({m in ms where m == []}) == 1", True),
            ('some(s in ss where s == {"y", "x"})', True),
            ('some(s in ss where "x" in s)', True),
            ("count({s in ss where count(s) == 2}) == 1", True),
            # Items that are structures, truth values, decimals, and lists again.
            ("some(d in deep where some(r in d where r.n == 2 and not r.ok))", True),
            ("count({d in deep where count({r in d where not r.ok}) == 0}) == 1", True),
            ("some(f in flags where true in f)", True),
            ("count({f in flags where false in f}) == 2", True),
            ("some(c in cube where some(m in c where 3 in m))", True),
            ("some(c in cube where some(m in c where m == [2, 3]))", True),
            # A record of a state and a host value hold the list.
            ("count({r in before.boxes[1].rows where count(r) > 0}) == 2", True),
            ("some(r in before.boxes[1].rows where r == [3])", True),
            ('some(s in before.boxes[1].sets where s == {"a", "b"})', True),
            ("some(g in grid where 1.5 in g and 2 in g)", True),
            ("some(g in grid where g == [1.50, 2.00])", True),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)
                _, said = self.go(line, "check")
                self.assertNotIn("cannot run yet", said)

    def test_in_a_join_an_error_and_a_record_inside_such_an_item(self):
        for line, holds in (
            # `in` on a list or a set that a line writes out of lists or sets compares the items of each.
            ("some(m in ms where m in [row])", True),
            ("some(m in ms where m == row and m not in [row])", False),
            ("count({m in ms where m in [[1, 2], row]}) == 2", True),
            ("some(m in ms where m not in [[1, 2], row])", True),
            ("some(c in cube where some(m in c where m in [[2, 3]]))", True),
            ("some(g in grid where g in [[1.5, 2]])", True),
            # An empty list or set, and a value asked of that is a join, a set, or a choice.
            ("some(m in ms where m in [])", False),
            ("some(m in ms where m not in [])", True),
            ("(row + [5]) in [[3, 3, 4, 5]]", True),
            ("(row + [5]) in [[3, 3, 4]]", False),
            ("set(row) in [{4, 3}]", True),
            ("(if c then row else [1]) in [[1]]", True),
            ("(if c then row else [1]) in [[3, 3, 4]]", False),
            ("[1, 2] in [[1, 2]]", True),
            # An empty list or set that `in` asks of.
            ("[] in [[1, 2], []]", True),
            ("[] in [[1, 2]]", False),
            ("[] in [row]", False),
            ("[] in [[]]", True),
            ("{} in [{}]", True),
            # A join of lists of whole numbers and of decimals holds decimals in its items.
            ("some(m in ms + grid where 1.5 in m)", True),
            ("some(m in grid + ms where 4 in m)", True),
            # A record that a structure in such an item of an argument names is the record before the event.
            (
                "some(d in deep where some(r in d where exists r.box and count(r.box.rows) == 3))",
                True,
            ),
            (
                "some(d in deep where some(r in d where exists r.box and count(r.box.rows) == 2))",
                False,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)
        for line in ("some(m in [[1/0]] where count(m) == 1)", "many([[1.5]])"):
            with self.subTest(line):
                code, said = self.go(line)
                self.assertEqual(code, 2, said)
                self.assertIn(f"an evaluation error at root.vard:{LINE}", said)

    def test_an_effect_takes_such_an_item(self):
        effect = "all m in ms:\n            log_xs(m)"
        _, said = self.go("true", "check", effect)
        self.assertNotIn("cannot run yet", said)
        told = ["log_xs([1, 2])", "log_xs([3, 3, 4])", "log_xs([])"]
        for effects, code in (
            (told, 0),
            (told[:2], 1),
            ([*told[:2], "log_xs([4])"], 1),
        ):
            with self.subTest(effects):
                found, said = self.go("true", "verify", effect, effects)
                self.assertEqual(found, code, said)

    def test_a_list_of_records_stays_refused(self):
        model = (
            HEAD.replace("cube: list[list[list[int]]]", "boxes: list[list[Box]]")
            + "        some(b in boxes where count(b) > 0)  else bad\n"
        )
        code, out, err = self.run_in({"root.vard": model}, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertIn("cannot run yet", out)
