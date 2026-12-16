"""The items of a list or a set field of a value that a line builds or chooses, and `==` and `!=` on structures that hold a list or a set (docs/language-reference.md §5.1)."""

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

READS = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

struct Sub:
    a: int
    xs: list[int] = []
    tags: set[text] = {}

struct Box:
    subs: list[Sub]

entity Item:
    id: int identity
    n: int
    marks: list[int]
    tags: set[text]
    group misc:
        notes: list[text]
        w: int

state items: set[Item]

input ItemIn: Item[n, marks, tags]

describe Source:
    host one: Sub

event go(n: int, c: bool, s: Sub, t: Sub, i: ItemIn, j: ItemIn, ms: list[int], ts: set[text], box: Box) by staff:
    requires:
        exists before.items[1] and exists before.items[2]  else denied
        @LINE@  else bad
"""
# One struct in two spellings: the items of its set in another order, with one of them twice.
S1 = {"a": 1, "xs": [1, 2], "tags": ["a", "b"]}
S2 = {"a": 1, "xs": [1, 2], "tags": ["b", "a", "a"]}
ARGS = {
    "n": 1,
    "c": True,
    "s": S1,
    "t": S2,
    "i": {"n": 1, "marks": [1, 2], "tags": ["a"]},
    "j": {"n": 1, "marks": [1, 2], "tags": ["a", "a"]},
    "ms": [1, 2],
    "ts": ["a"],
    "box": {"subs": [S1, {"a": 2}]},
}
# Two records that differ in the order of the list `marks`.
STATE = {
    "items": {
        "1": {"n": 1, "marks": [1, 2], "tags": ["a"], "notes": ["x"], "w": 1},
        "2": {"n": 1, "marks": [2, 1], "tags": ["a"], "notes": ["x"], "w": 1},
    }
}


class Requirement(ProjectCase):
    def go(self, line: str, command: str = "decide") -> tuple[int, str]:
        attempt = {"actor": "staff", "event": "go", "args": ARGS}
        snap = {"state": STATE, "host": {"one": S2}, "attempt": attempt}
        files = {
            "root.vard": READS.replace("@LINE@", line),
            "attempt.json": json.dumps(snap),
        }
        extra = () if command == "check" else ("attempt.json",)
        code, out, err = self.run_in(files, ".", command, "root.vard", *extra)
        return code, (out + err).strip()

    def holds(self, line: str) -> bool:
        code, said = self.go(line)
        if code:
            self.assertIn("refused bad (blocked)", said)
        return not code

    def test_two_structures_that_hold_a_list_or_a_set_compare(self):
        for line, holds in (
            # Two struct arguments, and a struct that a constructor or `with` builds.
            ("s @ t", True),
            ('s @ Sub(a: 1, xs: ms, tags: {"a", "b"})', True),
            ('s @ Sub(a: 1, xs: [2, 1], tags: {"a", "b"})', False),
            ('s @ Sub(a: 1, xs: ms, tags: {"a"})', False),
            ("s @ (t with (xs: [1, 2]))", True),
            ("s @ (t with (xs: [1]))", False),
            ("(if c then s else t) @ s", True),
            # A struct that a host value gives.
            ("s @ one", True),
            ('one @ Sub(a: 1, xs: [2, 1], tags: {"a", "b"})', False),
            # Two inputs.
            ("i @ j", True),
            # A struct that holds a list of structs: a default that the snapshot leaves out is there.
            ("box @ box", True),
            ("box @ Box(subs: [])", False),
            ("box.subs @ Box(subs: box.subs).subs", True),
            # A record of a state beside itself, another record, and a record that `with` or a constructor builds.
            ("before.items[1] @ before.items[1]", True),
            ("before.items[1] @ before.items[2]", False),
            ("before.items[1] @ (before.items[1] with (n: 1))", True),
            ("before.items[1] @ (before.items[1] with (marks: [2, 1]))", False),
            ("before.items[1] @ (before.items[2] with (id: 1))", False),
            ("before.items[1] @ (before.items[2] with (id: 1, marks: ms))", True),
            (
                'before.items[1] @ Item(id: 1, n: 1, marks: ms, tags: ts, notes: ["x"], w: 1)',
                True,
            ),
            (
                "before.items[1] @ Item(id: 1, n: 1, marks: ms, tags: ts, notes: [], w: 1)",
                False,
            ),
            (
                "(if c then before.items[1] else before.items[2]) @ before.items[1]",
                True,
            ),
            # Two views of a field group that holds a list.
            ("before.items[1].misc @ before.items[2].misc", True),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line.replace("@", "==")), holds)
                self.assertEqual(self.holds(line.replace("@", "!=")), not holds)

    def test_a_line_reads_the_items_of_a_field_of_a_value_that_it_builds_or_chooses(
        self,
    ):
        for line in (
            # A record that `with` builds: a field that it gives, and one that it leaves.
            "count((before.items[1] with (marks: ms + [3])).marks) == 3",
            "count((before.items[1] with (marks: [])).marks) == 0",
            "count((before.items[1] with (n: 2)).marks) == 2",
            "count((before.items[1] with (i)).marks) == 2",
            '"a" in (before.items[1] with (n: 2)).tags',
            "3 not in (before.items[1] with (n: 2)).marks",
            # A record and a struct that a constructor builds: a field that it gives, and a default.
            'Item(id: 9, n: 1, marks: ms, tags: ts, notes: [], w: 1).tags == {"a"}',
            "Sub(a: 1).xs == []",
            "Sub(a: 1).tags == {}",
            "Sub(a: 1, xs: ms).xs == ms",
            "sum(x for x in (s with (a: 2)).xs) == 3",
            "sum(x for x in (s with (xs: ms + ms)).xs) == 6",
            # A choice between two structs, two inputs, and two records.
            "count((if c then s else t).xs) == 2",
            "count((if not c then s else Sub(a: 1)).xs) == 0",
            '"b" in (if c then s else t).tags',
            '"a" in (if c then i else j).tags',
            "count((if c then before.items[1] else before.items[2]).marks) == 2",
            # A field that a line reads through its field group.
            '"x" in before.items[1].misc.notes',
            "count(before.items[1].misc.notes) == 1",
            'before.items[1].misc.notes == ["x"]',
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
        for line in (
            "count((before.items[1] with (marks: ms + [3])).marks) == 2",
            '"b" in (before.items[1] with (n: 2)).tags',
            "Sub(a: 1, xs: ms).xs == []",
            "count((if not c then s else Sub(a: 1)).xs) == 2",
            '"y" in before.items[1].misc.notes',
        ):
            with self.subTest(line):
                self.assertFalse(self.holds(line))


WRITES = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

struct Sub:
    a: int
    xs: list[int] = []
    tags: set[text] = {}

struct Row:
    a: int
    xs: list[int] = []

entity Item:
    id: int identity
    n: int
    marks: list[int]
    tags: set[text]
    subs: list[Sub]
    note: text?

state items: set[Item]
@INVARIANT@
input ItemPatch: partial Item[n, marks, tags, note]

let alike(a: Sub, b: Sub) = a == b

let kept(a: Item, b: Item) = a == (b with (n: a.n))

event go(n: int, s: Sub, t: Sub, p: ItemPatch, q: ItemPatch, r: Row) by staff:
    returns:
        picked: Item
        rows: list[Row]
    requires:
        exists before.items[1] and exists before.items[2]  else denied
        @REQUIRES@  else bad
    ensures:
        after.items[1] == before.items[1] with (n: 2)
        @ENSURES@
"""
ONE = {"n": 1, "marks": [1, 2], "tags": ["a"], "subs": [S1]}
TWO = {"n": 5, "marks": [1, 2], "tags": ["a"], "subs": [S2]}
BEFORE = {"items": {"1": ONE, "2": TWO}}
GIVEN = {
    "n": 1,
    "s": S1,
    "t": S2,
    "p": {"marks": [1]},
    "q": {"marks": [1]},
    "r": {"a": 1, "xs": [1]},
}
PICKED = {"id": 1} | ONE


def writes(requires: str = "true", ensures: str = "true", invariant: str = "") -> str:
    found = WRITES.replace("@REQUIRES@", requires).replace("@ENSURES@", ensures)
    return found.replace("@INVARIANT@", invariant)


class After(ProjectCase):
    def verify(
        self, text: str, args: dict = GIVEN, picked: dict = PICKED, rows: tuple = ()
    ) -> tuple[int, str]:
        snap = {
            "state": BEFORE,
            "after": {"items": {"1": ONE | {"n": 2}, "2": TWO}},
            "response": {"picked": picked, "rows": list(rows)},
            "effects": [],
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": args},
        }
        files = {"root.vard": text, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_definition_compares_its_parameters(self):
        for line, admitted in (
            ("alike(s, t)", True),
            ("not alike(s, t)", False),
            # A record is itself with its own `n`, and no record of another identity.
            ("kept(before.items[2], before.items[2])", True),
            ("kept(before.items[1], before.items[2])", False),
        ):
            with self.subTest(line):
                code, said = self.verify(writes(line))
                self.assertEqual(code, 0 if admitted else 1, said)
                self.assertIn("conforms" if admitted else "refused bad (blocked)", said)

    def test_two_patches_compare_the_fields_that_they_set(self):
        for p, q, same in (
            ({"marks": [1]}, {"marks": [1]}, True),
            ({"marks": [1]}, {"marks": [1], "n": 1}, False),
            ({"marks": [1, 2]}, {"marks": [2, 1]}, False),
            ({"tags": ["a", "b"]}, {"tags": ["b", "a"]}, True),
            ({}, {}, True),
            # A patch that sets the list to one without an item is no patch that leaves it, and one that sets a field to `absent` none that omits it.
            ({}, {"marks": []}, False),
            ({}, {"absent": ["note"]}, False),
            ({"absent": ["note"]}, {"absent": ["note"]}, True),
        ):
            for line, admitted in (("p == q", same), ("p != q", not same)):
                with self.subTest(line, p=p, q=q):
                    code, said = self.verify(writes(line), GIVEN | {"p": p, "q": q})
                    self.assertEqual(code, 0 if admitted else 1, said)

    def test_a_line_of_ensures_compares_a_record_of_the_response(self):
        for line, picked, conforms in (
            ("picked == before.items[1]", PICKED, True),
            ("picked == before.items[1]", PICKED | {"marks": [2, 1]}, False),
            ("picked == before.items[1]", PICKED | {"tags": ["a", "a"]}, True),
            ("picked == (before.items[1] with (n: 1))", PICKED, True),
            ("picked == (before.items[1] with (marks: [9]))", PICKED, False),
            ("picked == after.items[1]", PICKED | {"n": 2}, True),
            ("picked != after.items[1]", PICKED | {"n": 2}, False),
        ):
            with self.subTest(line, picked=picked):
                code, said = self.verify(writes(ensures=line), picked=picked)
                self.assertEqual(code, 0 if conforms else 1, said)
                self.assertIn(
                    "conforms" if conforms else "mismatch at root.vard:", said
                )

    def test_an_item_of_a_list_of_the_response_does_not_compare(self):
        message = "reading xs of this value does not lower yet"
        for line in (
            "all w in rows:\n            w == r",
            "some(w in rows where w == r)",
            "some(w in rows where (w with (a: 1)) == r)",
            "some(w in rows where (if n > 0 then w else r) == r)",
        ):
            with self.subTest(line):
                text = writes(ensures=line)
                code, said = self.verify(text, rows=({"a": 1, "xs": [1]},))
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)
                code, out, err = self.run_in(
                    {"root.vard": text}, ".", "check", "root.vard"
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn(f"go, transition: {message}", out)


class Loaded(ProjectCase):
    def test_an_invariant_compares_a_record_with_one_that_it_builds(self):
        for line, holds in (
            ("i == (i with (n: i.n))", True),
            ("i != (i with (marks: i.marks + [1]))", True),
            ("i == (i with (marks: [1, 2] + []))", True),
            ("i == (i with (subs: i.subs))", True),
            ("i == (i with (tags: {}))", False),
            ("count((i with (marks: i.marks + [1])).marks) == 2", False),
        ):
            invariant = f"    invariant:\n        all i in items:\n            {line}\n"
            files = {
                "root.vard": writes(invariant=invariant),
                "state.json": json.dumps({"state": BEFORE, "host": {}}),
            }
            with self.subTest(line):
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "state.json", "--state"
                )
                self.assertEqual(code, 0 if holds else 2, out + err)
                if not holds:
                    self.assertIn("the state breaks lines", out + err)


HEAD = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Bag:
    xs: list[int] = []
    ns: set[int] = {}
    ds: list[decimal(5, 1)] = []
    words: list[text] = []

entity Flag:
    id: int identity
    on: bool
    xs: list[int] = []

state flags: set[Flag]

describe Source:
    host word: text
"""


def model(requires: str = "true", ensures: str = "true") -> str:
    lines = f"    requires:\n        {requires}  else bad\n"
    lines += f"    ensures:\n        {ensures}\n"
    return HEAD + "\nevent go(v: int, z: int) by staff:\n" + lines


VZ = {"v": 2, "z": 0}


class Computed(ProjectCase):
    """What a line computes for an item of a list or a set field is read back as the value that it computed (§5.1, §5.4)."""

    def run_go(self, text: str, command: str, after: dict | None = None):
        snap = {
            "state": {"flags": {}},
            "host": {"word": "ok"},
            "attempt": {"actor": "staff", "event": "go", "args": VZ},
        }
        if command == "verify":
            snap |= {"after": after or {"flags": {}}, "response": {}, "effects": []}
        files = {"root.vard": text, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_computed_number_is_that_number(self):
        for line, holds in (
            ("Bag(xs: [v + 0]).xs == [v]", True),
            ("Bag(xs: [v + 0]) == Bag(xs: [v])", True),
            ("Bag(ns: {v + 0}) == Bag(ns: {v})", True),
            ("some(x in Bag(xs: [v + 0]).xs where x > 1)", True),
            ("Bag(xs: [v + 0]).xs != [v]", False),
        ):
            with self.subTest(line):
                code, said = self.run_go(model(line), "decide")
                self.assertEqual(code, 0 if holds else 2, said)
                if not holds:
                    self.assertIn("refused bad (blocked)", said)

    def test_an_item_that_the_field_does_not_hold_is_an_evaluation_error(self):
        for line in (
            # The record under `with` is missing: what the line gives the field is still read.
            "((before.flags[9] with (xs: [2147483647 + v])).xs ?? []) == []",
            "count(Bag(ds: [v / z]).ds) == 1",
            "count(Bag(xs: [v / z]).xs) == 1",
        ):
            with self.subTest(line):
                code, said = self.run_go(model(line), "decide")
                self.assertEqual(code, 2, said)
                self.assertIn("an evaluation error at root.vard:", said)

    def test_a_host_value_in_a_written_list_is_read(self):
        code, said = self.run_go(model('"ok" in Bag(words: [word]).words'), "decide")
        self.assertEqual(code, 0, said)

    def test_a_line_that_reads_the_state_after_through_a_written_list_gives_no_step(
        self,
    ):
        ensures = "after.flags[1] == Flag(id: 1, on: 1 in Bag(xs: [if after.flags[1].on ?? false then 1 else 0]).xs)"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model(ensures=ensures))
            steps = Steps(Schema(application.load(str(path))))
            snap = {
                "state": {"flags": {}},
                "host": {"word": "ok"},
                "attempt": {"actor": "staff", "event": "go", "args": VZ},
            }
            with self.assertRaises(CompileError) as raised:
                steps.step(snap)
        self.assertIn("reads the state after the event", str(raised.exception))

    def test_a_computed_number_of_a_line_of_ensures(self):
        ensures = "after.flags[1] == Flag(id: 1, on: Bag(xs: [v + 0]).xs == [v])"
        for on, conforms in ((True, True), (False, False)):
            with self.subTest(on=on):
                after = {"flags": {"1": {"on": on, "xs": []}}}
                code, said = self.run_go(model(ensures=ensures), "verify", after)
                self.assertEqual(code, 0 if conforms else 1, said)


if __name__ == "__main__":
    unittest.main()
