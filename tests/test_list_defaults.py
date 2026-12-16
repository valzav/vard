"""A default of a list or a set field that holds items: an argument, a constructor, `with` on a constructor, and a new record of a state take it, and its evaluation error counts where a line reads the field."""

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.schema import Schema
from vard.step import Steps

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

let picked = {"x", "y"}

struct Bag:
    n: int = 0
    xs: list[int] = [1, 2]
    tags: set[text] = {"a", "b", "a"}
    named: set[text] = picked
    wide: list[int] = [@WIDE@]

entity Box:
    id: int identity
    marks: list[int] = [3]
    words: set[text] = {"w"}

state boxes: set[Box]

input BoxIn: Box[marks, words]
input BoxPatch: partial Box[marks, words]

event go(id: int, b: Bag, c: Bag, i: BoxIn, p: BoxPatch) by staff:
    requires:
        exists before.boxes[1]  else denied
        @REQUIRES@  else bad
    ensures:
        after.boxes == before.boxes + {@NEW@}
"""
ARGS = {
    "id": 2,
    "b": {"named": [], "wide": []},
    "c": {"xs": [5], "named": ["z"], "wide": []},
    "i": {},
    "p": {},
}
BEFORE = {"boxes": {"1": {"marks": [9], "words": []}}}


def model(requires: str = "true", new: str = "Box(id: id)", wide: str = "1") -> str:
    found = MODEL.replace("@REQUIRES@", requires).replace("@NEW@", new)
    return found.replace("@WIDE@", wide)


def snapshot(args: dict | None = None, after: dict | None = None) -> dict:
    snap = {
        "state": BEFORE,
        "host": {},
        "attempt": {"actor": "staff", "event": "go", "args": args or ARGS},
    }
    if after is not None:
        snap |= {"after": after, "response": {}, "effects": []}
    return snap


class Admission(ProjectCase):
    def decide(self, text: str, args: dict | None = None) -> tuple[int, str]:
        files = {"root.vard": text, "attempt.json": json.dumps(snapshot(args))}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_value_that_leaves_the_field_out_takes_its_default(self):
        for line, admitted in (
            ("b.xs == [1, 2] and count(b.tags) == 2", True),
            ("b.xs == [2, 1]", False),
            ('c.xs == [5] and c.tags == {"b", "a"}', True),
            ("Bag().xs == [1, 2] and sum(x for x in Bag().xs) == 3", True),
            ('Bag().named == {"y", "x"}', True),
            ("Bag(xs: absent).xs == [1, 2]", True),
            ("Bag(xs: []).xs == []", True),
            ("(Bag() with (n: 2)).xs == [1, 2]", True),
            ("(c with (n: 2)).xs == [5]", True),
            ("Bag() == Bag(xs: [1, 2])", True),
            ("Bag() != c", True),
            ("Box(id: 2).marks == [3]", True),
            ("(before.boxes[1] with (i)).marks == [3]", True),
            ("(before.boxes[1] with (p)).marks == [9]", True),
        ):
            with self.subTest(line):
                code, said = self.decide(model(line))
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad (blocked)", said)

    def test_a_patch_that_clears_the_field_gives_it_its_default(self):
        args = ARGS | {"p": {"absent": ["marks"]}}
        code, said = self.decide(model("(before.boxes[1] with (p)).marks == [3]"), args)
        self.assertEqual(code, 0, said)

    def test_the_evaluation_error_of_a_default_counts_where_a_line_reads_the_field(
        self,
    ):
        text = model(wide="2147483647 + 1")
        for line in ("count(Bag().wide) == 1", "count(Bag(wide: [1]).wide) == 1"):
            with self.subTest(line):
                code, said = self.decide(
                    text.replace("true  else bad", f"{line}  else bad")
                )
                self.assertEqual(code, 2, said)
                self.assertIn("an evaluation error", said)
        code, said = self.decide(model("Bag(n: 1).n == 1", wide="2147483647 + 1"))
        self.assertEqual(code, 0, said)

    def test_a_snapshot_gives_a_default_that_is_no_literal(self):
        args = ARGS | {"b": {"wide": []}}
        code, said = self.decide(model(), args)
        self.assertEqual(code, 2, said)
        self.assertIn(
            "attempt.args.b.named: its default does not lower yet; give the value", said
        )

    def test_vard_check_lists_no_event(self):
        code, out, err = self.run_in(
            {"root.vard": model("Bag().xs == [1, 2]")}, ".", "check", "root.vard"
        )
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cannot run yet", out)


class After(ProjectCase):
    def verify(self, new: str, marks: list) -> tuple[int, str]:
        after = {"boxes": BEFORE["boxes"] | {"2": {"marks": marks, "words": ["w"]}}}
        files = {
            "root.vard": model(new=new),
            "attempt.json": json.dumps(snapshot(after=after)),
        }
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_new_record_takes_the_default_of_its_list_field(self):
        for new, marks, conforms in (
            ("Box(id: id)", [3], True),
            ("Box(id: id)", [], False),
            ("Box(id: id, marks: absent)", [3], True),
            ("Box(id: id, marks: Bag().xs)", [1, 2], True),
        ):
            with self.subTest(new=new, marks=marks):
                code, said = self.verify(new, marks)
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_model_step_gives_the_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model())
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        boxes = BEFORE["boxes"] | {"2": {"marks": [3], "words": ["w"]}}
        self.assertEqual(found.after, {"boxes": boxes})


PROBE = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Bag:
    xs: list[int] = [1, 2]
    wide: list[int] = [2147483647 + 1]

entity Flag:
    id: int identity
    xs: list[int] = [7, 7]

entity Tile:
    id: int identity
    group dims:
        ys: list[int] = [2147483647 + 1]

state flags: set[Flag]
state tiles: set[Tile]


event go(take: bool) by staff:
    requires:
        @REQUIRES@  else bad
    ensures:
        after.flags[2] == Flag(id: 2, xs: if take then [5] else absent)
"""
PROBE_ARGS = {"take": False}
PROBE_BEFORE = {"flags": {"1": {"xs": [9]}}, "tiles": {"1": {"ys": [4]}}}


class Probes(ProjectCase):
    """The repairs after a first review."""

    def run_probe(self, command: str, line: str, after: dict | None = None):
        snap = {
            "state": PROBE_BEFORE,
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": PROBE_ARGS},
        }
        if after is not None:
            snap |= {"after": after, "response": {}, "effects": []}
        files = {
            "root.vard": PROBE.replace("@REQUIRES@", line),
            "attempt.json": json.dumps(snap),
        }
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_value_that_is_missing_gives_the_default(self):
        for line in (
            "Bag(xs: if take then [5] else absent).xs == [1, 2]",
            "count(Flag(id: 3, xs: if take then [5] else absent).xs) == 2",
        ):
            with self.subTest(line):
                code, said = self.run_probe("decide", line)
                self.assertEqual(code, 0, said)
        for xs, conforms in (([7, 7], True), ([], False)):
            with self.subTest(xs=xs):
                flags = PROBE_BEFORE["flags"] | {"2": {"xs": xs}}
                after = PROBE_BEFORE | {"flags": flags}
                code, said = self.run_probe("verify", "true", after)
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_default_is_read_where_a_field_group_gives_the_field(self):
        tile = "Tile(id: 3, dims: before.tiles[1].dims)"
        line = f"exists before.tiles[1] and count({tile}.ys) == 1"
        code, said = self.run_probe("decide", line)
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error", said)

    def test_a_field_that_a_line_clears_has_the_items_of_its_default(self):
        # `exists` of a list field runs only where the field has no item.
        for line in ("exists Bag(wide: absent).wide", "exists Bag().wide"):
            with self.subTest(line):
                code, said = self.run_probe("decide", line)
                self.assertEqual(code, 2, said)
                self.assertIn("reading the list wide does not lower yet", said)


REVIEWED = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

describe Ext:
    host f(k: int): int
    host word: int

struct Bag:
    wide: list[int] = [2147483647 + 1]
    wset: set[int] = {2147483647 + 1}

entity Tile:
    id: int identity
    group dims:
        ys: @SORT@ = [@YS@]

state tiles: set[Tile]


event go() by staff:
    requires:
        @REQUIRES@  else bad
"""


SINGLE = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

describe Ext:
    host word: int

entity Tag:
    id: int identity

entity Box:
    id: int identity
    refs: list[Tag] = []

entity Tile:
    id: int identity
    group dims:
        x: int = @X@

state tags: set[Tag]
state boxes: set[Box]
state tiles: set[Tile]


event go() by staff:
    requires:
        @REQUIRES@  else bad
"""


class AfterReview(ProjectCase):
    """The repairs after a second review."""

    def run_on(
        self,
        line: str,
        ys: str = "1",
        host: dict | None = None,
        command: str = "decide",
        sort: str = "list[int]",
        state: dict | None = None,
    ):
        snap = {
            "state": {"tiles": {"1": {"ys": [4]}} if state is None else state},
            "host": {} if host is None else host,
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        files = {
            "root.vard": REVIEWED.replace("@REQUIRES@", line)
            .replace("@YS@", ys)
            .replace("@SORT@", sort),
            "attempt.json": json.dumps(snap),
        }
        args = ("root.vard",) if command == "check" else ("root.vard", "attempt.json")
        code, out, err = self.run_in(files, ".", command, *args)
        return code, (out + err).strip()

    def test_a_default_that_a_field_group_gives_reads_what_its_items_read(self):
        line = "exists before.tiles[1] and count(Tile(id: 3, dims: before.tiles[1].dims).ys) == 1"
        code, said = self.run_on(line, "f(1)", {"f": [[1, 5]]})
        self.assertEqual(code, 0, said)
        code, said = self.run_on(line, "word + 1", {"word": 2147483647})
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error", said)
        code, said = self.run_on(line, "word + 1")
        self.assertEqual(code, 2, said)
        self.assertIn("host.word is required", said)

    def test_a_default_of_a_list_of_lists_holds_its_items(self):
        """A default that writes out a list of lists holds each list as an item, as a snapshot gives it."""
        for line, holds in (
            ("Tile.dims().ys == [[1], [2, 2]]", True),
            ("Tile.dims().ys == [[1], [2]]", False),
            ("count(Tile.dims().ys) == 2", True),
        ):
            with self.subTest(line):
                code, said = self.run_on(
                    line, "[1], [2, 2.0]", command="check", sort="list[list[int]]"
                )
                self.assertNotIn("cannot run yet", said)
                code, said = self.run_on(
                    line, "[1], [2, 2.0]", sort="list[list[int]]", state={}
                )
                self.assertEqual(code, 0 if holds else 2, said)
                self.assertNotIn("could not decide", said)

    def test_a_field_group_reads_no_default_of_a_field_of_a_single_value(self):
        line = (
            "exists before.tiles[1] and Tile(id: 3, dims: before.tiles[1].dims).x == 4"
        )
        for x in ("word", "count(boxes[1].refs) ?? 0"):
            with self.subTest(x):
                model = SINGLE.replace("@X@", x).replace("@REQUIRES@", line)
                snap = {
                    "state": {"tags": {}, "boxes": {}, "tiles": {"1": {"x": 4}}},
                    "host": {},
                    "attempt": {"actor": "staff", "event": "go", "args": {}},
                }
                files = {"root.vard": model, "attempt.json": json.dumps(snap)}
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0, out + err)

    def test_exists_of_a_field_that_a_line_empties_counts_the_error_of_its_default(
        self,
    ):
        for line in (
            "exists Bag(wide: []).wide",
            "not missing Bag(wide: []).wide",
            "exists Bag(wset: {}).wset",
            "exists (Bag() with (wide: [])).wide",
            "exists Tile(id: 3, dims: Tile.dims(ys: [])).ys",
        ):
            with self.subTest(line):
                code, said = self.run_on(line, "2147483647 + 1")
                self.assertEqual(code, 2, said)
                self.assertIn("an evaluation error", said)


if __name__ == "__main__":
    unittest.main()
