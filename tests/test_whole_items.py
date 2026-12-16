"""An input, a field group, a list, or a set that is an item of a list or a set is one
value of a program, as a struct is (tests/test_struct_items.py). The program carries
the item and compares it with another; it reads the items of a list or a set item
(tests/test_list_items.py), and `in` on a structure stops (docs/language-reference.md
§13.1). A snapshot gives such an item as a table of its fields or as a list of its
items."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import app_snapshot, application
from vard.relations import arg_relation, field_relation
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

type Short: text(3)

entity Item:
    id: int identity
    n: int
    tag: text = "t"
    note: Short?
    group size:
        w: int
        h: int

state items: set[Item]

input Line: Item[n, tag, note]

input Patch: partial Item[n, tag, note]

"""
BOX = """\
entity Box:
    id: int identity
    lines: list[Line]
    patches: list[Patch]
    rows: list[list[Short]]
    marks: set[set[text]]
    sizes: list[Item.size]
    amounts: list[list[decimal(5, 2)]]

state boxes: set[Box]

"""
MODEL = (
    HEAD.replace("EVENTS", "takes, among, nested, marked, numbers")
    + BOX
    + """\
event takes(lines: list[Line]) by staff:
    requires:
        count(before.items) >= 0  else bad

event among(lines: list[Line], others: list[Line]) by staff:
    requires:
        all l in lines:
            l in others
        else bad

event nested(id: int, rows: list[list[Short]]) by staff:
    requires:
        exists before.boxes[id]  else bad
        all r in rows:
            r in before.boxes[id].rows
        else bad

event marked(id: int, other: int) by staff:
    requires:
        exists before.boxes[id]  else bad
        exists before.boxes[other]  else bad
        all s in before.boxes[id].marks:
            s in before.boxes[other].marks
        else bad

event numbers(xs: list[list[int]], ys: list[set[decimal(5, 2)]], zs: list[set[int]]) by staff:
    requires:
        exists before.boxes[1]  else bad
        all x in xs:
            x in before.boxes[1].amounts
        else bad
        all z in zs:
            z in ys
        else bad
"""
)
SCENARIOS = """\
describe ProbeScenarios as Probe from "probe.vard"

let box = Box(id: 1, lines: [], patches: [], rows: [["a", "b"], ["c"]], marks: {{"a", "b"}, {}}, sizes: [], amounts: [[1.00, -2.0, 0.00], [1.5]])
let other = Box(id: 2, lines: [], patches: [], rows: [], marks: {{}, {"b", "a", "a"}, {"c"}}, sizes: [], amounts: [])
let third = Box(id: 3, lines: [], patches: [], rows: [], marks: {{"a"}, {}}, sizes: [], amounts: [])

scenario "A list of inputs is carried":
    when takes(lines: [Line(n: 1), Line(n: 2, tag: "x")]) by staff
    then admitted

scenario "An input is among the items of a list by its value":
    when among(lines: [Line(tag: "t", n: 1), Line(n: 2, tag: "u")], others: [Line(n: 2, tag: "u"), Line(n: 1)]) by staff
    then admitted
    refused bad if lines == [Line(n: 2)]
    refused bad if lines == [Line(n: 1, tag: "u")]
    refused bad if lines == [Line(n: 1, note: "x")]

scenario "A list is among the stored lists by its items in order":
    given boxes == {box}
    when nested(id: 1, rows: [["c"], ["a", "b"]]) by staff
    then admitted
    refused bad if rows == [["b", "a"]]
    refused bad if rows == [[]]

scenario "A set is among the stored sets by the items that it holds":
    given boxes == {box, other, third}
    when marked(id: 1, other: 2) by staff
    then admitted
    refused bad if other == 3

scenario "A list or a set of integers is one of decimals that equal them":
    given boxes == {box}
    when numbers(xs: [[1, -2, 0]], ys: [{2.00, 1.0}], zs: [{1, 2}]) by staff
    then admitted
    refused bad if xs == [[1, -2]]
    refused bad if xs == [[1, -2, 1]]
    refused bad if zs == [{1, 3}]
"""
STOPS = (
    HEAD.replace("EVENTS", "reads, member, counted, some_of, literal, same")
    + """\
event reads(lines: list[Line]) by staff:
    requires:
        all l in lines:
            l.n > 0
        else bad

event member(line: Line, lines: list[Line]) by staff:
    requires:
        line in lines  else bad

event counted(rows: list[list[int]]) by staff:
    requires:
        all r in rows:
            count(r) > 0
        else bad

event some_of(rows: list[list[int]]) by staff:
    requires:
        all r in rows:
            some(x in r where x > 0)
        else bad

event literal(rows: list[list[int]]) by staff:
    requires:
        all r in rows:
            r == [1, 2]
        else bad

event same(rows: list[list[int]], row: list[int]) by staff:
    requires:
        all r in rows:
            r == row
        else bad
"""
)
# Each item with a rule or that no program can hold as one value, with the type of the
# list or set that holds it and what stops, or None where nothing does.
KEPT = """\
entity Part:
    id: int identity
    n: int where value > 0 else bad

state parts: set[Part]

input Ruled: Part[n]
"""
ADDED = """\
input Ruled: Item[n]
    where n:
        value > 0  else bad
"""
GROUPED = """\
entity Part:
    id: int identity
    group size:
        w: int where value > 0 else bad

state parts: set[Part]
"""
STRUCT = """\
struct Ruled:
    a: int
    b: int
    requires:
        a <= b  else bad
"""
LOOSE = "entity Loose:\n    id: int identity\n"
RULED = {
    "a refinement of a field that an input keeps": (
        KEPT,
        "list[Ruled]",
        None,
    ),
    "a refinement that an input adds": (
        ADDED,
        "set[Ruled]",
        None,
    ),
    "a refinement of a field of a group": (
        GROUPED,
        "list[Part.size]",
        None,
    ),
    "a rule of a struct in a list that is an item": (
        STRUCT,
        "list[list[Ruled]]",
        None,
    ),
    "a reference to a record that no state holds": (
        LOOSE,
        "list[set[Loose]]",
        "no single state holds Loose records",
    ),
}
HELD = """\
struct Holder:
    line: Line
    size: Item.size
    rows: list[list[int]]
"""
HOLDER = """
entity Entry:
    id: int identity
    xs: TYPE

state entries: set[Entry]

event test() by staff:
    returns:
        total: int = count(before.entries)
"""


# Two files each declare an entity Item, and an input keeps a reference to one of them.
DATA = "describe Data\n\nentity Item:\n    id: text identity\n"
REFERS = """\
describe Probe

from "data.vard" import Data

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

entity Item:
    id: int identity

STATES

entity Carrier:
    id: int identity
    target: Data.Item

input Line: Carrier[target]

event go(xs: list[Line], ys: list[Line]) by staff:
    requires:
        all x in xs:
            x in ys
        else bad
"""
OWN = "state items: set[Item]"
BOTH = OWN + "\n\nstate data_items: set[Data.Item]"


def stated(field: str, text: str) -> list[tuple]:
    """The rows of a field of box 1 in a loaded state of MODEL: the items of the
    field, which a JSON text gives."""
    fields = {"lines": [], "patches": [], "rows": [], "marks": [], "sizes": []}
    fields["amounts"] = []
    fields[field] = json.loads(text)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "probe.vard")
        path.write_text(MODEL)
        schema = Schema(application.load(str(path)))
        snapshot = {"state": {"items": {}, "boxes": {"1": fields}}}
        relations = app_snapshot.state_to_relations(schema, snapshot, {})
    return relations[field_relation("boxes", field, "before")]


class WholeItems(ProjectCase):
    def stops(self, model: str) -> list[str]:
        """The events of the model that do not lower, each with what stops it."""
        code, out, err = self.run_in({"probe.vard": model}, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        if "Events that Vard cannot run yet" not in out:
            return []
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        return [line.split(": ", 1)[1] for line in listed if line.strip()]

    def test_events_that_carry_and_compare_such_items_lower(self):
        self.assertEqual(self.stops(MODEL), [])

    def test_the_events_decide_as_they_state(self):
        files = {"probe.vard": MODEL, "probe_scenarios.vard": SCENARIOS}
        code, out, err = self.run_in(files, ".", "scenarios", "probe_scenarios.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("5 of 5 scenarios pass; 14 of 14 lines pass", out)

    def test_a_rule_reads_the_items_of_a_list_item_and_in_on_a_structure_stops(self):
        self.assertEqual(
            self.stops(STOPS),
            ["member, admission: `in` on a structure does not lower yet"],
        )

    def test_an_item_with_a_rule_is_an_item(self):
        # The rules of an item hold there (§4.6, tests/test_rules_everywhere.py); a reference to a record that no state holds still stops.
        head = HEAD.replace("EVENTS", "test")
        for name, (declared, of, stop) in RULED.items():
            with self.subTest(name):
                model = head + declared + HOLDER.replace("TYPE", of)
                found = [f"test, admission: {stop}"] if stop else []
                self.assertEqual(self.stops(model), found)

    def test_a_struct_that_holds_such_values_is_an_item(self):
        model = (
            HEAD.replace("EVENTS", "test")
            + HELD
            + HOLDER.replace("TYPE", "list[Holder]")
        )
        self.assertEqual(self.stops(model), [])


class References(ProjectCase):
    """A reference inside such an item names its entity by the declaration."""

    def check(self, states: str) -> str:
        files = {"probe.vard": REFERS.replace("STATES", states), "data.vard": DATA}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        return out

    def test_a_state_of_another_entity_of_the_name_holds_no_record(self):
        # `vard check` refuses a field that refers to an entity that no state holds (§4.13).
        files = {"probe.vard": REFERS.replace("STATES", OWN), "data.vard": DATA}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn(
            "probe.vard:21: field Carrier.target refers to a record of Item, and no state holds Item records",
            out,
        )

    def test_each_of_two_entities_of_a_name_has_its_state(self):
        self.assertNotIn("cannot run yet", self.check(BOTH))

    def test_a_reference_takes_the_identity_of_its_own_entity(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "probe.vard").write_text(REFERS.replace("STATES", BOTH))
            Path(tmp, "data.vard").write_text(DATA)
            schema = Schema(application.load(str(Path(tmp, "probe.vard"))))
            event, file = schema.event("go")

            def loaded(target: object) -> list[tuple]:
                snapshot = {
                    "state": {"items": {}, "data_items": {}},
                    "attempt": {
                        "actor": "staff",
                        "event": "go",
                        "args": {"xs": [{"target": target}], "ys": []},
                    },
                }
                relations = app_snapshot.to_relations(schema, event, file, snapshot, {})
                return relations[arg_relation("xs")]

            # Data.Item has a text identity, and the Item of this file an integer.
            self.assertEqual(loaded("one"), [(0, '{"target":"one"}')])
            with self.assertRaisesRegex(SnapshotError, "target must be a string"):
                loaded(1)


class Snapshots(unittest.TestCase):
    """A snapshot gives an item as a table of its fields or as a list of its items."""

    def texts(self, field: str, text: str) -> list[str]:
        return [row[-1] for row in stated(field, text)]

    def test_two_equal_items_are_one_value(self):
        for field, first, again in (
            # A field left out takes its default, and the order of fields is free.
            ("lines", '{"n": 1}', '{"tag": "t", "n": 1}'),
            ("patches", '{"n": 1, "absent": ["note"]}', '{"absent": ["note"], "n": 1}'),
            # A patch that clears a field with a default gives the default.
            ("patches", '{"absent": ["tag"]}', '{"tag": "t"}'),
            ("sizes", '{"w": 1, "h": 2}', '{"h": 2, "w": 1}'),
            ("rows", '["a", "b"]', '["a", "b"]'),
            # A decimal is one text whatever its places.
            ("amounts", '["1.50", 2, "-0.0"]', '["1.5", "2.00", 0]'),
        ):
            with self.subTest(first):
                one, two = self.texts(field, f"[{first}, {again}]")
                self.assertEqual(one, two)
        # The items of a set come in one order, each once.
        rows = stated("marks", '[["a", "b"], ["b", "a", "a"]]')
        self.assertEqual(len(set(rows)), 1)

    def test_two_items_that_differ_are_two_values(self):
        for field, first, other in (
            ("lines", '{"n": 1}', '{"n": 2}'),
            ("lines", '{"n": 1}', '{"n": 1, "tag": "u"}'),
            ("lines", '{"n": 1}', '{"n": 1, "note": ""}'),
            # A patch that sets no field is not one that clears a field.
            ("patches", "{}", '{"absent": ["note"]}'),
            ("patches", "{}", '{"tag": "t"}'),
            ("sizes", '{"w": 1, "h": 2}', '{"w": 2, "h": 1}'),
            ("rows", '["a", "b"]', '["b", "a"]'),
            ("rows", '["a"]', '["a", "a"]'),
            ("rows", "[]", '[""]'),
            ("marks", '["a"]', '["a", "b"]'),
        ):
            with self.subTest(first + other):
                one, two = self.texts(field, f"[{first}, {other}]")
                self.assertNotEqual(one, two)

    def test_a_snapshot_checks_each_value_in_an_item(self):
        for field, item, needle in (
            ("lines", '"a"', r"lines\[0\] must be a table"),
            ("lines", "{}", r"lines\[0\]\.n is required"),
            ("lines", '{"n": 1, "x": 2}', r"lines\[0\] has no field x"),
            ("lines", '{"n": "1"}', r"lines\[0\]\.n must be an integer"),
            ("lines", '{"n": 1, "note": "long"}', "note is longer than 3 characters"),
            ("patches", '{"absent": "n"}', r"patches\[0\]\.absent must list field"),
            ("patches", '{"absent": ["n"]}', r"patches\[0\]\.n cannot be absent"),
            ("patches", '{"n": 1, "absent": ["n"]}', "n is both set and absent"),
            ("patches", '{"absent": ["x"]}', r"patches\[0\] has no field x"),
            ("sizes", '{"w": 1}', r"sizes\[0\]\.h is required"),
            ("rows", '"a"', r"rows\[0\] must be a list"),
            ("rows", "[1]", r"rows\[0\]\[0\] must be a string"),
            ("rows", '["long"]', r"rows\[0\]\[0\] is longer than 3 characters"),
            ("marks", "[[]]", r"marks\[0\]\[0\] must be a string"),
        ):
            with self.subTest(item), self.assertRaisesRegex(SnapshotError, needle):
                stated(field, f"[{item}]")


if __name__ == "__main__":
    unittest.main()
