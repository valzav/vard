"""An event parameter that is a set of values, and a list or a set that a constructor or `with` gives a field (docs/language-reference.md §4.4, §5.1, §6): what a line reads of the parameter, what a snapshot gives for it, the state after the event that a defining line states, an item that the field does not hold, the model step, and what stays refused."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.schema import Schema
from vard.step import Step, Steps

BASE = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked
    said(ts: set[text]) blocked

struct Sub:
    a: int
    b: text?

entity Item:
    id: int identity
    n: int
    tags: set[text]
    marks: list[int]
    rates: set[decimal(4, 1)]
    subs: list[Sub]
    group misc:
        notes: list[text]

state items: set[Item]

input ItemPatch: partial Item[n, tags, marks]

let has(xs: set[text], x: text) = x in xs
let twice(xs: list[int]) = xs + xs
let tagged(i: Item, t: text) = i with (tags: i.tags + {t})

describe Source:
    host pick(n: int): list[int]?
    action tell(t: text)

"""
READS = (
    BASE
    + """\
event go(x: int, tag: text, ts: set[text], ns: set[int], ds: set[decimal(4, 1)], ss: set[Sub], days: set[date]) by staff:
    requires:
        exists before.items[1]  else denied
"""
)
GIVES = (
    BASE
    + """\
event go(x: int, tag: text, c: bool, d: decimal(4, 1), ts: set[text], ms: list[int], p: ItemPatch, ss: list[Sub]) by staff:
    requires:
        exists before.items[1]  else denied
    ensures:
"""
)
SAYS = (
    BASE
    + """\
event go(ts: set[text]) by staff:
    requires:
        exists before.items[1]  else denied
    effects:
        all t in ts:
            tell(t)
"""
)
NESTED = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked

struct Sub:
    a: int

entity Box:
    id: int identity
    rows: list[list[int]]
    subs: list[Sub]

state boxes: set[Box]

let pass_rows(zs: list[list[int]]) = zs

event go(xs: list[list[decimal(4, 1)]], ys: list[list[int]]) by staff:
    returns:
        chosen: list[Sub]
    requires:
        missing before.boxes[1]  else denied
    ensures:
"""
ONE = {
    "n": 4,
    "tags": ["a"],
    "marks": [1, 2],
    "rates": ["1.5"],
    "subs": [{"a": 1}],
    "notes": ["k"],
}
STATE = {"items": {"1": ONE}}
HOST = {"pick": [[7, [8, 8]], [1, None]]}
READ = {
    "x": 1,
    "tag": "b",
    "ts": ["c", "a", "c"],
    "ns": [3, 3, 1],
    "ds": ["1.5", "1.50", 2],
    "ss": [{"a": 2}, {"a": 2}, {"a": 3, "b": "q"}],
    "days": ["2026-01-02"],
}
GIVEN = {
    "x": 7,
    "tag": "b",
    "c": True,
    "d": "2.5",
    "ts": ["c", "a", "c"],
    "ms": [3, 3],
    "p": {"marks": [9]},
    "ss": [{"a": 2, "b": "q"}],
}
# The line that a test adds to an event.
STATED = len(GIVES.splitlines()) + 1
MORE = {"tags": "zz", "marks": 99, "rates": "9.9", "subs": {"a": 99}, "notes": "zz"}


def snapshot(args: dict, **more) -> str:
    attempt = {"actor": "staff", "event": "go", "args": args}
    return json.dumps({"state": STATE, "host": HOST, "attempt": attempt} | more)


def others(field: str, items: list) -> list[list]:
    """A list or a set field with one item more, with one less, and, for a list, in the other order."""
    found = [[*items, MORE[field]]]
    if items:
        found.append(items[:-1])
    if field not in ("tags", "rates") and len(items) > 1 and items[0] != items[-1]:
        found.append(items[::-1])
    return found


class SetParameter(ProjectCase):
    def go(self, line: str, args: dict = READ, command: str = "decide"):
        files = {
            "root.vard": READS + f"        {line}  else bad\n",
            "attempt.json": snapshot(args),
        }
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

    def test_a_line_reads_a_set_parameter(self):
        for line in (
            # A snapshot states an item of a set once, however often it writes it.
            "count(ts) == 2",
            'ts == {"a", "c"}',
            'ts == before.items[1].tags + {"c"}',
            "count(ts + before.items[1].tags) == 2",
            'count({t in ts where t != "a"}) == 1',
            "count(ns) == 2",
            "sum(n for n in ns) == 4",
            # A decimal with trailing zeros is the item that the same number without them is.
            "count(ds) == 2",
            "sum(d for d in ds) == 3.5",
            "count(days) == 1",
            # A set of structs, with a field of each item.
            "count(ss) == 2",
            "sum(s.a for s in ss) == 5",
            "count({s in ss where exists s.b}) == 1",
            # A set or a list field of a record that `with` builds.
            "count((before.items[1] with (tags: ts)).tags) == 2",
            "count((before.items[1] with (marks: [x])).marks) == 1",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))
        for line, holds in (
            ('"a" in ts', True),
            ("tag in ts", False),
            ("tag not in ts", True),
            ("x in ns", True),
            ("1.5 in ds", True),
            ('"2026-01-02" in days', True),
            ('some(t in ts where t == "c")', True),
            ('has(ts, "c")', True),
            ("has(ts, tag)", False),
            ("ts == ts", True),
            ("ts != ts", False),
            # Two sets of structs.
            ("ss == ss", True),
            ("ss != ss", False),
            ("ss == {s in ss where exists s.b}", False),
            ("{s in ss where s.a == 3} == {s in ss where exists s.b}", True),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)

    def test_a_snapshot_gives_a_set_argument_as_a_list(self):
        code, said = self.go("count(ts) == 0", READ | {"ts": []})
        self.assertEqual(code, 0, said)
        code, said = self.go("count(ts) == 0", READ | {"ts": "a"})
        self.assertEqual(code, 2, said)
        self.assertIn("attempt.args.ts must be a list", said)
        without = {name: value for name, value in READ.items() if name != "ts"}
        code, said = self.go("count(ts) == 0", without)
        self.assertEqual(code, 2, said)
        self.assertIn("attempt.args.ts is required", said)
        code, said = self.go("count(ns) == 0", READ | {"ns": [1, "a"]})
        self.assertEqual(code, 2, said)
        self.assertIn("attempt.args.ns[1] must be an integer", said)

    def test_an_effect_for_each_item_of_a_set_parameter(self):
        told = ['tell("a")', 'tell("c")']
        for effects, code in ((told, 0), ([*told, 'tell("c")'], 1), (told[:1], 1)):
            more = {"after": STATE, "response": {}, "effects": effects}
            files = {
                "root.vard": SAYS,
                "attempt.json": snapshot({"ts": ["c", "a", "c"]}, **more),
            }
            found, out, err = self.run_in(
                files, ".", "verify", "root.vard", "attempt.json"
            )
            self.assertEqual(found, code, out + err)

    def test_a_set_of_records_as_a_parameter_is_refused_where_no_line_reads_it(self):
        head = "event go(x: int, tag: text, ts: set[text]"
        self.assertEqual(READS.count(head), 1)
        files = {"root.vard": READS.replace(head, "event go(rs: set[Item]")}
        code, out, err = self.run_in(files, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        stops = "go, admission: parameter rs: a set of records as an argument does not lower yet"
        self.assertIn(stops, out + err)


class GivenField(ProjectCase):
    def verify(self, lines: str, after: dict, args: dict = GIVEN) -> tuple[int, str]:
        more = {"after": {"items": after}, "response": {}, "effects": []}
        files = {
            "root.vard": GIVES + f"        {lines}\n",
            "attempt.json": snapshot(args, **more),
        }
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_defining_line_gives_a_list_or_a_set_field(self):
        one = "after.items[1] == before.items[1] with"
        for line, fields in (
            # A set: one that a line writes out, a parameter, a join, a filter, and a choice.
            (f'{one} (tags: {{"z"}})', {"tags": ["z"]}),
            (f"{one} (tags: {{}})", {"tags": []}),
            (f"{one} (tags: ts)", {"tags": ["a", "c"]}),
            (f"{one} (tags: before.items[1].tags + {{tag}})", {"tags": ["a", "b"]}),
            (
                f'{one} (tags: {{t in before.items[1].tags + ts where t != "a"}})',
                {"tags": ["c"]},
            ),
            (f"{one} (tags: if c then {{}} else ts)", {"tags": []}),
            (f"{one} (tags: ts, tags: {{}})", {"tags": []}),
            ("after.items[1] == tagged(before.items[1], tag)", {"tags": ["a", "b"]}),
            # A list keeps each position, also of two equal items.
            (f"{one} (marks: [])", {"marks": []}),
            (f"{one} (marks: [x, 2])", {"marks": [7, 2]}),
            (f"{one} (marks: ms)", {"marks": [3, 3]}),
            (f"{one} (marks: before.items[1].marks + [x])", {"marks": [1, 2, 7]}),
            (f"{one} (marks: twice(ms))", {"marks": [3, 3, 3, 3]}),
            (f"{one} (marks: if c then ms else [])", {"marks": [3, 3]}),
            (f"{one} (marks: pick(x) ?? [])", {"marks": [8, 8]}),
            (f"{one} (marks: pick(1) ?? ms)", {"marks": [3, 3]}),
            (f"{one} (marks: ms, marks: [x])", {"marks": [7]}),
            # A field that the line names wins over a patch, wherever the patch stands.
            (f"{one} (p, tags: ts)", {"marks": [9], "tags": ["a", "c"]}),
            (f"{one} (p, marks: ms)", {"marks": [3, 3]}),
            # A decimal is the item that it is without its trailing zeros.
            (f"{one} (rates: {{d, 2.50, x}})", {"rates": ["2.5", "7"]}),
            # A list of structs, and a list field of a field group.
            (
                f"{one} (subs: before.items[1].subs + ss)",
                {"subs": [{"a": 1}, {"a": 2, "b": "q"}]},
            ),
            (f"{one} (notes: [tag, tag])", {"notes": ["b", "b"]}),
            # The record of each item of a set.
            (
                "all i in before.items:\n            after.items[i.id] == i with (marks: i.marks + [i.n])",
                {"marks": [1, 2, 4]},
            ),
        ):
            with self.subTest(line):
                after = ONE | fields
                code, said = self.verify(line, {"1": after})
                self.assertEqual(code, 0, said)
                for field in MORE:
                    for items in others(field, after[field]):
                        code, said = self.verify(line, {"1": after | {field: items}})
                        self.assertEqual(code, 1, (field, items, said))
                        self.assertIn("mismatch at root.vard:", said)

    def test_a_constructor_gives_each_list_and_set_field(self):
        line = "after.items == before.items + {Item(id: x, n: 1, tags: ts, marks: ms, rates: {d}, subs: ss, notes: [tag])}"
        new = {
            "n": 1,
            "tags": ["a", "c"],
            "marks": [3, 3],
            "rates": ["2.5"],
            "subs": [{"a": 2, "b": "q"}],
            "notes": ["b"],
        }
        code, said = self.verify(line, {"1": ONE, "7": new})
        self.assertEqual(code, 0, said)
        for field in MORE:
            for items in others(field, new[field]):
                code, said = self.verify(line, {"1": ONE, "7": new | {field: items}})
                self.assertEqual(code, 1, (field, items, said))

    def test_an_item_that_the_field_does_not_hold_is_an_evaluation_error(self):
        one = "after.items[1] == before.items[1] with"
        for line in (
            # A whole number beyond 32 bits, and a number with decimal places, in a list of `int`.
            f"{one} (marks: [2147483647 + x])",
            f"{one} (marks: [x / 2])",
            f"{one} (marks: [x / 0])",
            # More decimal places and more integer digits than `decimal(4, 1)` holds.
            f"{one} (rates: {{d / 4}})",
            f"{one} (rates: {{d * 1000}})",
        ):
            with self.subTest(line):
                code, said = self.verify(line, {"1": ONE})
                self.assertEqual(code, 1, said)
                self.assertIn(f"an evaluation error at root.vard:{STATED}", said)
        code, said = self.verify(f"{one} (marks: [x / 1])", {"1": ONE | {"marks": [7]}})
        self.assertEqual(code, 0, said)

    def test_two_records_of_one_key_that_differ_hold_for_no_state(self):
        """A line that states a state whole with two records of one key: the state holds one record under the key."""

        def item(tags: str, marks: str) -> str:
            return f"Item(id: 1, n: 4, tags: {tags}, marks: {marks}, rates: {{}}, subs: [], notes: [])"

        bare = {"n": 4, "rates": [], "subs": [], "notes": []}
        for first, second, held in (
            (
                item('{"a"}', "[]"),
                item('{"b"}', "[]"),
                {"tags": ["a", "b"], "marks": []},
            ),
            (item("{}", "[]"), item("{}", "[x]"), {"tags": [], "marks": [7]}),
        ):
            line = f"after.items == {{{first}, {second}}}"
            with self.subTest(line):
                code, said = self.verify(line, {"1": bare | held})
                self.assertEqual(code, 1, said)
                self.assertIn(f"mismatch at root.vard:{STATED}", said)
                found = self.step(line)
                self.assertIsNone(found.after)
                self.assertIn("a mismatch", found.problem or "")
        # The same record twice is one record.
        twice = item("{}", "[x]")
        line = f"after.items == {{{twice}, {twice}}}"
        code, said = self.verify(line, {"1": bare | {"tags": [], "marks": [7]}})
        self.assertEqual(code, 0, said)

    def test_what_a_field_does_not_take_is_listed(self):
        """`vard check` lists the event at the line, and `vard verify` stops there."""
        for value, message in (
            ("rows: pass_rows(ys), subs: []", None),
            # The response holds each struct at its position.
            (
                "rows: ys, subs: chosen",
                "giving subs a list that the host chooses for the response",
            ),
            ("rows: ys, subs: []", None),
        ):
            model = NESTED + f"        after.boxes[1] == Box(id: 1, {value})\n"
            args = {"xs": [["2.0"]], "ys": [[2]]}
            after = {"boxes": {"1": {"rows": [[2]], "subs": []}}}
            more = {"after": after, "response": {"chosen": []}, "effects": []}
            attempt = {"actor": "staff", "event": "go", "args": args}
            snap = {"state": {"boxes": {}}, "host": {}, "attempt": attempt} | more
            files = {"root.vard": model, "attempt.json": json.dumps(snap)}
            with self.subTest(value):
                code, out, err = self.run_in(files, ".", "check", "root.vard")
                self.assertEqual(code, 0, out + err)
                self.assertIn("problems: 0", out)
                line = len(model.splitlines())
                stops = (
                    f"root.vard:{line}: go, transition: {message} does not lower yet"
                )
                self.assertEqual(stops in out, message is not None, out)
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 2 if message else 0, out + err)
                self.assertIn(message or "conforms", out + err)

    def test_a_field_takes_lists_of_numbers_of_another_type(self):
        """A field whose items are lists of `int` takes lists of decimals whose numbers it holds, and a number that it does not hold is an evaluation error of the line, as for a list of numbers (§4.4, §5.4)."""
        for value, xs, rows, said in (
            ("rows: xs, subs: []", [["2.0"]], [[2]], "conforms"),
            ("rows: xs, subs: []", [["2.0"], ["3"]], [[2], [3]], "conforms"),
            ("rows: xs, subs: []", [["2.0"]], [[3]], "mismatch at"),
            ("rows: xs, subs: []", [["2.5"]], [[2]], "an evaluation error at"),
            # The same through a join, a choice, a definition, and a list that the line writes out.
            ("rows: ys + xs, subs: []", [["2.0"]], [[2], [2]], "conforms"),
            (
                "rows: ys + xs, subs: []",
                [["2.5"]],
                [[2], [2]],
                "an evaluation error at",
            ),
            (
                "rows: if count(ys) > 5 then ys else xs, subs: []",
                [["2.5"]],
                [[2]],
                "an evaluation error at",
            ),
            ("rows: pass_rows(xs), subs: []", [["2.0"]], [[2]], "conforms"),
            (
                "rows: pass_rows(xs), subs: []",
                [["2.5"]],
                [[2]],
                "an evaluation error at",
            ),
            ("rows: [[1.0, 2]], subs: []", [], [[1, 2]], "conforms"),
            ("rows: [[1.5]], subs: []", [], [[1]], "an evaluation error at"),
        ):
            model = NESTED + f"        after.boxes[1] == Box(id: 1, {value})\n"
            args = {"xs": xs, "ys": [[2]]}
            after = {"boxes": {"1": {"rows": rows, "subs": []}}}
            more = {"after": after, "response": {"chosen": []}, "effects": []}
            attempt = {"actor": "staff", "event": "go", "args": args}
            snap = {"state": {"boxes": {}}, "host": {}, "attempt": attempt} | more
            files = {"root.vard": model, "attempt.json": json.dumps(snap)}
            with self.subTest(value, xs=xs, rows=rows):
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0 if said == "conforms" else 1, out + err)
                self.assertIn(said, out + err)

    def step(self, line: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(GIVES + f"        {line}\n")
            steps = Steps(Schema(application.load(str(path))))
            return steps.step(json.loads(snapshot(GIVEN)))

    def test_the_model_step_gives_the_items(self):
        one = "after.items[1] == before.items[1] with"
        found = self.step(
            f"{one} (tags: before.items[1].tags + ts, marks: twice(ms), rates: {{d, x}}, subs: ss, notes: [tag])"
        )
        self.assertIsNone(found.problem)
        want = {
            "n": 4,
            "tags": ["a", "c"],
            "marks": [3, 3, 3, 3],
            "rates": ["2.5", "7"],
            "subs": [{"a": 2, "b": "q"}],
            "notes": ["b"],
        }
        self.assertEqual(found.after, {"items": {"1": want}})
        found = self.step(f"{one} (marks: [x / 2])")
        self.assertIsNone(found.after)
        self.assertRegex(found.problem or "", rf"an evaluation error at \S+:{STATED}$")


ROUND = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked

entity Box:
    id: int identity
    marks: list[int] = []
    rows: list[list[int]] = []

state boxes: set[Box]

describe Src:
    host h: int

let pick(c: bool, a: list[list[int]], b: list[list[decimal(4, 1)]]) = Box(id: 1, rows: if c then a else b)
let join_rows(a: list[list[int]], b: list[list[decimal(4, 1)]]) = Box(id: 1, rows: a + b)

event go(c: bool, ys: list[list[int]]) by staff:
    ensures:
"""


class WrittenAndDefined(ProjectCase):
    """What a review found."""

    def run_line(self, line: str, after: dict) -> tuple[int, str, Step]:
        model = ROUND + f"        {line}\n"
        attempt = {"actor": "staff", "event": "go", "args": {"c": False, "ys": [[2]]}}
        snap = {"state": {"boxes": {}}, "host": {"h": 7}, "attempt": attempt}
        full = snap | {"after": {"boxes": {"1": after}}, "response": {}, "effects": []}
        files = {"root.vard": model, "attempt.json": json.dumps(full)}
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model)
            found = Steps(Schema(application.load(str(path)))).step(snap)
        return code, (out + err).strip(), found

    def test_a_list_written_out_for_a_field_reads_the_host(self):
        for line in (
            "after.boxes[1] == Box(id: 1, marks: [h])",
            "after.boxes == {Box(id: 1, marks: [h])}",
        ):
            with self.subTest(line):
                code, said, found = self.run_line(line, {"marks": [7], "rows": []})
                self.assertEqual(code, 0, said)
                self.assertEqual(
                    found.after, {"boxes": {"1": {"marks": [7], "rows": []}}}
                )

    def test_a_definition_checks_its_parameter_where_it_is_called(self):
        for line, rows in (
            ("after.boxes[1] == pick(c, ys, ys)", [[2]]),
            ("after.boxes[1] == join_rows(ys, ys)", [[2], [2]]),
        ):
            with self.subTest(line):
                code, said, found = self.run_line(line, {"marks": [], "rows": rows})
                self.assertEqual(code, 0, said)
                self.assertEqual(
                    found.after, {"boxes": {"1": {"marks": [], "rows": rows}}}
                )


DEFINED = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

let whole(xs: set[decimal(4, 0)]) = xs
let ints(xs: list[int]) = xs
let inner(xs: list[list[int]]) = count(xs)

event go(x: int, d: decimal(4, 1), ys: list[list[decimal(4, 1)]]) by staff:
    requires:
"""


class DefinitionItems(ProjectCase):
    """An item that a line gives a list or a set parameter of a definition is given to the type of the parameter's items (§5.4)."""

    def decide(self, line: str, ys: list | None = None) -> tuple[int, str]:
        args = {"x": 1, "d": "1.5", "ys": [["1.5"]] if ys is None else ys}
        attempt = {"actor": "staff", "event": "go", "args": args}
        files = {
            "root.vard": DEFINED + f"        {line}  else bad\n",
            "attempt.json": json.dumps({"state": {}, "host": {}, "attempt": attempt}),
        }
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_an_item_that_the_parameter_does_not_hold_is_an_evaluation_error(self):
        for line in (
            # More decimal places than `decimal(4, 0)` holds.
            "count(whole({d})) == 1",
            "sum(n for n in whole({d})) == 1.5",
            # A whole number beyond 32 bits in a list of `int`, read through its items and through its positions.
            "count(ints([x + 2147483647])) == 1",
            "some(n in ints([x + 2147483647]) where n > 0)",
            "ints([x + 2147483647]) == ints([x + 2147483647])",
            # A number inside an item that is itself a list.
            "inner(ys) == 1",
        ):
            with self.subTest(line):
                code, said = self.decide(line)
                self.assertEqual(code, 2, said)
                self.assertIn("an evaluation error at root.vard:18", said)
        for line in (
            "count(whole({x})) == 1",
            "count(ints([x])) == 1",
            "ints([x]) == [1]",
        ):
            with self.subTest(line):
                code, said = self.decide(line)
                self.assertEqual(code, 0, said)
        code, said = self.decide("inner(ys) == 1", [["1.0", "2"]])
        self.assertEqual(code, 0, said)


if __name__ == "__main__":
    unittest.main()
