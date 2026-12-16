"""A struct that is an item of a list or a set is one value of a program, which
carries and compares it and reads no field of it (docs/language-reference.md §13). A
snapshot gives such an item as a table of its fields, and two items are equal when
their fields are."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_model_scenarios import failed_lines
from test_project import ProjectCase

from vard import app_snapshot, application
from vard.relations import field_relation
from vard.schema import Schema
from vard.snapshot import SnapshotError

HEAD = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: EVENTS

codes:
    denied blocked
    bad blocked

struct Ref:
    rule_id: text(4)
    weight: decimal(5, 2)
    note: text?
    tags: set[text]

"""
MODEL = (
    HEAD.replace("EVENTS", "counts, among, takes, keeps, view, grouped")
    + """\
struct Task:
    id: int
    title: text
    refs: list[Ref]
    part: Part

struct Part:
    n: int = 1

struct Group:
    name: text
    ids: list[int]
    tasks: list[Task]
    tags: set[text]

entity Entry:
    id: int identity
    ok: bool
    rules: list[Ref]
    marks: set[Ref]

entity Kept:
    id: int identity
    ok: bool
    rules: list[Ref]

state entries: set[Entry]

state kept: set[Kept]

event counts() by staff:
    returns:
        total: int = count(before.entries)

event among(id: int, other: int) by staff:
    requires:
        exists before.entries[id]  else bad
        exists before.entries[other]  else bad
        all r in before.entries[id].rules:
            r in before.entries[other].marks
        else bad

event takes(id: int, refs: list[Ref]) by staff:
    requires:
        exists before.entries[id]  else bad
        all r in refs:
            r in before.entries[id].rules
        else bad

event keeps(id: int) by staff:
    requires:
        exists before.kept[id]  else bad
    ensures:
        after.kept[id] == before.kept[id] with (ok: false)

event view() by staff:
    returns:
        found: set[Entry] = {e in before.entries where e.ok}

event grouped() by staff:
    returns:
        groups: list[Group]
    ensures:
        all g in groups:
            g.name != ""
"""
)
SCENARIOS = """\
describe ProbeScenarios as Probe from "probe.vard"

let a = Ref(rule_id: "a", weight: 1.5, tags: {"x", "y"})
let a_again = Ref(tags: {"y", "x", "x"}, weight: 1.50, rule_id: "a")
let b = Ref(rule_id: "b", weight: 2, note: "second", tags: {})
let b_plain = Ref(rule_id: "b", weight: 2, tags: {})
let one = Entry(id: 1, ok: true, rules: [a, b], marks: {})
let two = Entry(id: 2, ok: false, rules: [], marks: {a_again, b})
let three = Entry(id: 3, ok: true, rules: [b, a], marks: {a})
let four = Entry(id: 4, ok: false, rules: [], marks: {a, b_plain})
let three_swapped = Entry(id: 3, ok: true, rules: [a, b], marks: {a})
let three_plain = Entry(id: 3, ok: true, rules: [b_plain, a], marks: {a})
let kept_one = Kept(id: 1, ok: true, rules: [a, b])
let task = Task(id: 1, title: "t", refs: [a, b], part: Part())

scenario "A count reads records that hold structs":
    given entries == {one, two}
    when counts() by staff
    then total == 2

scenario "An item is among the items of a set by its value":
    given entries == {one, two, three, four}
    when among(id: 1, other: 2) by staff
    then admitted
    refused bad if other == 3
    refused bad if other == 4

scenario "The items of a list parameter are among the items of a record":
    given entries == {one}
    when takes(id: 1, refs: [b, a_again]) by staff
    then admitted
    refused bad if refs == [Ref(rule_id: "a", weight: 1.51, tags: {"x", "y"})]
    refused bad if refs == [Ref(rule_id: "a", weight: 1.5, tags: {"x"})]

scenario "A record that an event writes keeps its items":
    given kept == {kept_one}
    when keeps(id: 1) by staff
    then after.kept == {kept_one with (ok: false)}

scenario "A response holds the records with their items":
    given entries == {one, two, three}
    when view() by staff
    then found == {one, three}

scenario "The host chooses items that hold lists and sets":
    when grouped() by staff
    then groups == [Group(name: "g", ids: [3, 1], tasks: [task], tags: {"k"}), Group(name: "h", ids: [], tasks: [], tags: {})]
"""
STOPS = (
    HEAD.replace("EVENTS", "reads, same, member, inside")
    + """\
struct Group:
    name: text
    ids: list[int]
    ref: Ref?

entity Entry:
    id: int identity
    rules: list[Ref]

state entries: set[Entry]

event reads(id: int) by staff:
    requires:
        exists before.entries[id]  else bad
        all r in before.entries[id].rules:
            r.weight >= 1
        else bad

event same(id: int, p: Ref) by staff:
    requires:
        exists before.entries[id]  else bad
        all r in before.entries[id].rules:
            r == p
        else bad

event member(id: int, p: Ref) by staff:
    requires:
        exists before.entries[id]  else bad
        p in before.entries[id].rules  else bad

event inside() by staff:
    returns:
        groups: list[Group]
"""
)
READS_A_LIST_OF_AN_ITEM = (
    HEAD.replace("EVENTS", "test")
    + """\
struct Group:
    name: text
    ids: list[int]

event test() by staff:
    returns:
        groups: list[Group]
    ensures:
        all g in groups:
            all i in g.ids:
                i > 0
"""
)
REFINES_A_LIST_OF_AN_ITEM = READS_A_LIST_OF_AN_ITEM.replace(
    "    ids: list[int]\n", "    ids: list[int] where count(value) >= 1 else bad\n"
).split("    ensures:")[0]
# Each struct of an item, with the field that holds it and what stops, or None where nothing does.
REFINED = "struct Ruled:\n    n: int where value > 0 else bad\n"
RULES = (
    "struct Ruled:\n    a: int\n    b: int\n    requires:\n        a <= b  else bad\n"
)
RULED = {
    "a refinement": (REFINED, "xs: list[Ruled]", None),
    "a rule": (RULES, "xs: set[Ruled]", None),
    "a refinement in a struct of a field": (
        REFINED + "\nstruct Outer:\n    inner: Ruled\n",
        "xs: list[Outer]",
        None,
    ),
    "a refinement in an item of a field": (
        REFINED + "\nstruct Outer:\n    more: list[Ruled]\n",
        "xs: list[Outer]",
        None,
    ),
    "itself through another struct": (
        "struct Node:\n    kid: Kid?\n\nstruct Kid:\n    nodes: list[Node]\n",
        "xs: list[Node]",
        "the recursive structure Node does not lower yet",
    ),
    "itself": (
        "struct Node:\n    name: text\n    kids: list[Node]\n",
        "xs: list[Node]",
        "the recursive structure Node does not lower yet",
    ),
}
HOLDER = """
entity Entry:
    id: int identity
    FIELD

state entries: set[Entry]

event test() by staff:
    returns:
        total: int = count(before.entries)
"""


def stated(text: str) -> dict[str, list[tuple]]:
    """The relations of a loaded state of MODEL whose entries a TOML-like table gives."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "probe.vard")
        path.write_text(MODEL)
        schema = Schema(application.load(str(path)))
        snapshot = {"state": {"entries": json.loads(text), "kept": {}}}
        return app_snapshot.state_to_relations(schema, snapshot, {})


def entry(rules: str = "[]", marks: str = "[]") -> str:
    return f'{{"1": {{"ok": true, "rules": {rules}, "marks": {marks}}}}}'


class StructItems(ProjectCase):
    def stops(self, model: str) -> list[str]:
        """The events of the model that do not lower, each with what stops it."""
        code, out, err = self.run_in({"probe.vard": model}, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        if "Events that Vard cannot run yet" not in out:
            return []
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        return [line.split(": ", 1)[1] for line in listed if line.strip()]

    def scenarios(self, text: str) -> tuple[int, str]:
        files = {"probe.vard": MODEL, "probe_scenarios.vard": text}
        code, out, err = self.run_in(files, ".", "scenarios", "probe_scenarios.vard")
        self.assertEqual(err, "")
        return code, out

    def test_events_that_carry_and_compare_such_items_lower(self):
        self.assertEqual(self.stops(MODEL), [])

    def test_the_events_decide_and_answer_as_they_state(self):
        code, out = self.scenarios(SCENARIOS)
        self.assertEqual(code, 0, out)
        self.assertIn("6 of 6 scenarios pass; 10 of 10 lines pass", out)

    def test_a_wrong_answer_is_a_mismatch(self):
        found = "then found == {one, three}"
        kept = "then after.kept == {kept_one with (ok: false)}"
        for right, wrong, failed in (
            (found, "then found == {one}", None),
            # A list keeps the order of its items.
            (found, "then found == {one, three_swapped}", None),
            # An item with an absent field is not the item with a value there.
            (found, "then found == {one, three_plain}", None),
            (kept, "then after.kept == {Kept(id: 1, ok: false, rules: [a])}", None),
            # An empty name breaks the event's `ensures` line, which fails the attempt.
            ('Group(name: "g", ids', 'Group(name: "", ids', "when grouped() by staff"),
        ):
            self.assertEqual(SCENARIOS.count(right), 1, right)
            code, out = self.scenarios(SCENARIOS.replace(right, wrong))
            self.assertEqual(code, 1, wrong)
            self.assertEqual(failed_lines(out), [failed or wrong], out)

    def test_a_rule_reads_no_field_of_such_an_item(self):
        yet = " does not lower yet"
        self.assertEqual(
            self.stops(STOPS),
            [
                "member, admission: `in` on a structure" + yet,
                "inside, transition: the response field groups: a struct in its items"
                + yet,
            ],
        )
        self.assertEqual(
            self.stops(READS_A_LIST_OF_AN_ITEM),
            ["test, transition: reading ids of this value does not lower yet"],
        )
        self.assertEqual(
            self.stops(REFINES_A_LIST_OF_AN_ITEM),
            ["test, transition: a refinement of the list ids does not lower yet"],
        )

    def test_an_item_compares_with_a_struct_argument_field_by_field(self):
        # The spelling of a decimal and the order of a set make no difference, and an optional field that one side gives does.
        item = {"rule_id": "a", "weight": "1.50", "tags": ["y", "x"]}
        for p, decision in (
            ({"rule_id": "a", "weight": "1.5", "tags": ["x", "y"]}, "admitted"),
            ({"rule_id": "a", "weight": "1.51", "tags": ["x", "y"]}, "refused"),
            ({"rule_id": "a", "weight": "1.5", "tags": ["x"]}, "refused"),
            (
                {"rule_id": "a", "weight": "1.5", "tags": ["x", "y"], "note": "n"},
                "refused",
            ),
        ):
            snap = {
                "state": {"entries": {"1": {"rules": [item]}}},
                "attempt": {
                    "actor": "staff",
                    "event": "same",
                    "args": {"id": 1, "p": p},
                },
            }
            files = {"probe.vard": STOPS, "attempt.json": json.dumps(snap)}
            with self.subTest(p=p):
                _, out, err = self.run_in(
                    files, ".", "decide", "--json", "probe.vard", "attempt.json"
                )
                self.assertEqual(json.loads(out)["decision"], decision, out + err)

    def test_a_struct_of_another_files_struct_of_its_name_is_an_item(self):
        # Two declarations share the name Node, and neither holds itself.
        data = "describe Data\n\nstruct Node:\n    n: int\n"
        head = HEAD.replace("EVENTS", "test").replace(
            "describe Probe\n", 'describe Probe\n\nfrom "data.vard" import Data\n'
        )
        model = (
            head
            + "\nstruct Node:\n    child: Data.Node\n"
            + HOLDER.replace("FIELD", "nodes: list[Node]")
        )
        code, out, err = self.run_in(
            {"probe.vard": model, "data.vard": data}, ".", "check", "probe.vard"
        )
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("cannot run yet", out)

    def test_a_struct_that_holds_itself_is_no_item(self):
        # A struct with a rule or a refinement of a field is an item: its rules hold there (§4.6, tests/test_rules_everywhere.py).
        head = HEAD.replace("EVENTS", "test")
        for name, (structs, field, stop) in RULED.items():
            with self.subTest(name):
                model = head + structs + HOLDER.replace("FIELD", field)
                found = [f"test, admission: {stop}"] if stop else []
                self.assertEqual(self.stops(model), found)


class Snapshots(unittest.TestCase):
    """A snapshot gives an item as a table of its fields."""

    A = '{"rule_id": "a", "weight": "1.5", "tags": ["x", "y"]}'

    def rules(self, text: str) -> list[tuple]:
        relation = field_relation("entries", "rules", "before")
        return stated(entry(rules=text))[relation]

    def test_two_equal_items_are_one_value(self):
        again = '{"tags": ["y", "x", "x"], "weight": "1.50", "rule_id": "a"}'
        (_, _, first), (_, _, second) = self.rules(f"[{self.A}, {again}]")
        self.assertEqual(first, second)
        relation = field_relation("entries", "marks", "before")
        # The two rows of a set are one row of the program's relation.
        rows = stated(entry(marks=f"[{self.A}, {again}]"))[relation]
        self.assertEqual(len(set(rows)), 1)

    def test_two_items_that_differ_in_a_field_are_two_values(self):
        for other in (
            '{"rule_id": "b", "weight": "1.5", "tags": ["x", "y"]}',
            '{"rule_id": "a", "weight": "1.51", "tags": ["x", "y"]}',
            '{"rule_id": "a", "weight": "1.5", "tags": ["x"]}',
            '{"rule_id": "a", "weight": "1.5", "tags": ["x", "y"], "note": ""}',
        ):
            with self.subTest(other):
                (_, _, first), (_, _, second) = self.rules(f"[{self.A}, {other}]")
                self.assertNotEqual(first, second)

    def test_a_list_keeps_the_position_of_each_item(self):
        other = '{"rule_id": "b", "weight": 2, "tags": []}'
        rows = self.rules(f"[{other}, {self.A}, {other}]")
        self.assertEqual([(key, pos) for key, pos, _ in rows], [(1, 0), (1, 1), (1, 2)])
        self.assertEqual(rows[0][2], rows[2][2])

    def test_a_snapshot_checks_each_field_of_an_item(self):
        for item, needle in (
            ('"a"', r"rules\[0\] must be a table"),
            ('{"rule_id": "a", "tags": []}', r"rules\[0\]\.weight is required"),
            ('{"rule_id": "a", "weight": 1}', r"rules\[0\]\.tags is required"),
            (self.A[:-1] + ', "x": 1}', r"rules\[0\] has no field x"),
            (self.A.replace('"1.5"', '"1.555"'), "more than 2 decimal places"),
            (self.A.replace('"a"', '"abcde"'), r"rule_id is longer than 4 characters"),
            (self.A.replace('["x", "y"]', '"x"'), r"rules\[0\]\.tags must be a list"),
            (self.A.replace('"x", ', "1, "), r"rules\[0\]\.tags\[0\] must be a string"),
        ):
            with self.subTest(needle), self.assertRaisesRegex(SnapshotError, needle):
                self.rules(f"[{item}]")


if __name__ == "__main__":
    unittest.main()
