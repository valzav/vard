"""A list or a set that a line writes out with an item that is a struct (docs/language-reference.md §5.2): the item reads each field of the structure, so a host value or the state after that a field reads is read; a structure that holds itself stops the line; and `absent ??` takes the other side."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from test_project import ProjectCase

from vard import application, step
from vard.parse import CompileError
from vard.schema import Schema

HEAD = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

describe Source:
    host word: int

struct Sub:
    a: int
    b: int = word

struct Node:
    child: Node?

entity Item:
    id: int identity
    n: int

state items: set[Item]

event go(ss: list[Sub]) by staff:
    requires:
"""


class WrittenItems(ProjectCase):
    def go(self, line: str, ss: list, command: str = "decide") -> tuple[int, str]:
        model = HEAD + f"        {line}  else bad\n"
        snap = {
            "state": {"items": {"1": {"n": 5}}},
            "host": {"word": 42},
            "attempt": {"actor": "staff", "event": "go", "args": {"ss": ss}},
        }
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        args = ["root.vard"] if command == "check" else ["root.vard", "attempt.json"]
        code, out, err = self.run_in(files, ".", command, *args)
        return code, (out + err).strip()

    def test_a_built_item_reads_the_host_values_of_its_fields_and_defaults(self):
        for line, ss, holds in (
            ("[Sub(a: 1, b: word)] == ss", [{"a": 1, "b": 42}], True),
            ("[Sub(a: 1, b: word)] == ss", [{"a": 1, "b": 41}], False),
            # The default of `b` reads the host value too.
            ("[Sub(a: 1)] == ss", [{"a": 1, "b": 42}], True),
            ("[Sub(a: 1)] == ss", [{"a": 1, "b": 41}], False),
            ("{Sub(a: 1)} == set(ss)", [{"a": 1, "b": 42}], True),
        ):
            with self.subTest(line, ss=ss):
                code, said = self.go(line, ss)
                self.assertEqual(code, 0 if holds else 2, said)
                self.assertNotIn("could not decide", said)

    def test_a_structure_that_holds_itself_stops_the_line(self):
        for line in (
            "count([Node(child: Node())]) == 1",
            "[Node(child: Node())] == [Node()]",
            "some(n in [Node(child: Node())] where exists n.child)",
            "count([[Node()]]) == 1",
        ):
            with self.subTest(line):
                code, said = self.go(line, [], "check")
                self.assertIn(
                    "root.vard:30: go, admission: the recursive structure Node does not lower yet",
                    said,
                )
                code, said = self.go(line, [])
                self.assertEqual(code, 2, said)
                self.assertIn("the recursive structure Node does not lower yet", said)

    def test_absent_beside_an_empty_list_or_set(self):
        for line in ("count(absent ?? []) == 0", "count(absent ?? {}) == 0"):
            with self.subTest(line):
                code, said = self.go(line, [])
                self.assertEqual(code, 0, said)

    def test_absent_beside_a_set_of_records_gives_its_records(self):
        for line, holds in (
            ("count(absent ?? before.items) == 1", True),
            ("count(absent ?? before.items) == 2", False),
        ):
            with self.subTest(line):
                code, said = self.go(line, [])
                self.assertEqual(code, 0 if holds else 2, said)
                self.assertNotIn("could not decide", said)


AFTER = """\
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
    subs: list[Sub]

entity Flag:
    id: int identity
    n: int

state boxes: set[Box]
state flags: set[Flag]

event go() by staff:
    ensures:
        after.flags[1] == Flag(id: 1, n: 7)
        after.boxes[1] == Box(id: 1, subs: [Sub(a: after.flags[1].n ?? 0)])
"""


class WrittenItemsAfter(ProjectCase):
    def test_the_model_step_sees_a_read_of_the_state_after_in_an_item(self):
        """A field of a built item that reads the state after makes the state before no ground for the state after."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "m.vard"
            path.write_text(AFTER)
            steps = step.Steps(Schema(application.load(str(path))))
            attempt = {"event": "go", "actor": "staff", "args": {}}
            snap = {"state": {"boxes": {}, "flags": {}}, "attempt": attempt}
            with self.assertRaises(CompileError) as raised:
                steps.step(snap)
            self.assertIn(":28: event go:", str(raised.exception))
            self.assertIn("reads the state after the event", raised.exception.message)


CHOICES = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

type Inner: list[int]

entity Item:
    id: int identity
    n: int

state items: set[Item]

describe Source:
    host found: set[Item]?
    host maybe: list[int]?

struct Box:
    rows: list[list[decimal(4, 1)]]

event go(xs: Inner, ys: Inner, n: int) by staff:
    requires:
"""


class WrittenChoices(ProjectCase):
    def go(self, line: str, args: dict, host: dict) -> tuple[int, str]:
        model = CHOICES + f"        {line}  else bad\n"
        snap = {
            "state": {"items": {}},
            "host": host,
            "attempt": {"actor": "staff", "event": "go", "args": args},
        }
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_choices_and_items_of_a_list_type_by_its_alias(self):
        """A type that names a list is a list: its values are items of a written set apart, and a choice of it that is always missing is missing."""
        args = {"xs": [1, 2], "ys": [9], "n": 1}
        host = {"found": None, "maybe": None}
        for line, holds in (
            ("count({xs, ys}) == 2", True),
            ("count({xs, xs}) == 1", True),
            ("missing (if false then xs else absent)", True),
            ("count(absent ?? [1]) == 1", True),
            ("missing (maybe ?? (if false then ys else absent))", True),
            ("(count(maybe ?? (if false then ys else absent)) ?? 7) == 7", True),
            ("exists (absent ?? found)", False),
            ("exists (found ?? absent)", False),
        ):
            with self.subTest(line):
                code, said = self.go(line, args, host)
                self.assertEqual(code, 0 if holds else 2, said)
                self.assertNotIn("could not decide", said)
        found = {"found": {}, "maybe": None}
        for line in ("exists (absent ?? found)", "exists (found ?? absent)"):
            with self.subTest(line, found={}):
                code, said = self.go(line, args, found)
                self.assertEqual(code, 0, said)

    def test_an_item_in_error_is_an_error_of_the_line(self):
        """Division by zero inside a list that a written list holds is an evaluation error at the line, not a value."""
        code, said = self.go(
            "count(Box(rows: [[1 / n]]).rows) == 1", {"xs": [], "ys": [], "n": 0}, {}
        )
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error at root.vard:29", said)
        code, said = self.go(
            "count(Box(rows: [[1 / n]]).rows) == 1", {"xs": [], "ys": [], "n": 2}, {}
        )
        self.assertEqual(code, 0, said)

    def test_an_item_in_error_inside_a_struct_item(self):
        """Division by zero in a list of lists that a struct item of a written list holds is an evaluation error at the line."""
        line = "count([Box(rows: [[1 / n]])]) == 1"
        code, said = self.go(line, {"xs": [], "ys": [], "n": 0}, {})
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error at root.vard:29", said)
        code, said = self.go(line, {"xs": [], "ys": [], "n": 2}, {})
        self.assertEqual(code, 0, said)


SPELLED = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    shown(xs: list[list[decimal(4, 1)]]) blocked

describe Sink:
    action ping(xs: list[list[decimal(4, 1)]])

event go(n: int, k: int) by staff:
    requires:
        k > 5  else shown([[1 / n]])
    effects:
        ping([[1 / n]])
"""


class WrittenSpelled(ProjectCase):
    def run_on(self, command: str, n: int, k: int = 0) -> tuple[int, str]:
        snap: dict = {
            "state": {},
            "attempt": {"actor": "staff", "event": "go", "args": {"n": n, "k": k}},
        }
        if command == "verify":
            snap |= {"after": {}, "effects": ["ping([[0.5]])"]}
        files = {"root.vard": SPELLED, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_an_item_in_error_in_a_code_or_an_effect_argument(self):
        """Division by zero inside a list of lists that a code or an effect takes is an evaluation error at the line that spells it."""
        code, said = self.run_on("decide", 0)
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error at root.vard:17", said)
        code, said = self.run_on("decide", 2)
        self.assertEqual(code, 2, said)
        self.assertIn("refused shown", said)
        self.assertNotIn("evaluation error", said)
        code, said = self.run_on("verify", 0, 9)
        self.assertIn("an evaluation error at root.vard:19", said)
        self.assertNotIn("AssertionError", said)
        code, said = self.run_on("verify", 2, 9)
        self.assertEqual(code, 0, said)
