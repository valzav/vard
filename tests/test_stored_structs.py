"""A stored field that holds a struct or an input: the record holds it as one value, as a list holds an item, and a line reads its fields, compares it, and builds it (§4.6, §4.9)."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.parse import CompileError
from vard.schema import Schema
from vard.step import Steps

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Size:
    w: int
    h: int = 1
    tags: list[text] = []

entity Part:
    id: int identity
    n: int
    note: text?

input PartIn: Part[n, note]

entity Box:
    id: int identity
    size: Size
    p: PartIn

state boxes: set[Box]
    invariant:
        all b in boxes:
            b.size.w > 0
state parts: set[Part]

event go(id: int, w: int) by staff:
    requires:
        exists before.boxes[id]  else bad
        @REQUIRES@  else bad
    ensures:
        after.boxes[id] == before.boxes[id] with (@WITH@)
"""
BOX = {"size": {"w": 2, "tags": ["a"]}, "p": {"n": 3}}


def model(requires: str = "true", given: str = "size: Size(w: w)") -> str:
    return MODEL.replace("@REQUIRES@", requires).replace("@WITH@", given)


def snapshot(box: dict | None = None, w: int = 3) -> dict:
    return {
        "state": {"boxes": {"1": box or BOX}, "parts": {}},
        "host": {},
        "attempt": {"actor": "staff", "event": "go", "args": {"id": 1, "w": w}},
    }


class Stored(ProjectCase):
    def vard(self, files: dict[str, str], *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", *argv)
        return code, out + err

    def test_a_loaded_state_is_checked_against_the_struct_that_it_stores(self):
        for w, holds in ((2, True), (0, False)):
            with self.subTest(w=w):
                state = {
                    "state": snapshot(BOX | {"size": {"w": w}})["state"],
                    "host": {},
                }
                files = {"m.vard": model(), "s.json": json.dumps(state)}
                code, said = self.vard(files, "decide", "m.vard", "s.json", "--state")
                self.assertEqual(code, 0 if holds else 2, said)

    def test_a_line_reads_compares_and_builds_a_stored_struct(self):
        for line, admitted in (
            (
                "before.boxes[id].size.h == 1 and count(before.boxes[id].size.tags) == 1",
                True,
            ),
            ('before.boxes[id].size == Size(w: 2, tags: ["a"])', True),
            ("before.boxes[id].size != Size(w: 2)", True),
            ("(before.boxes[id].size with (w: w)).w == 3", True),
            (
                "before.boxes[id].p.n == 3 and missing before.boxes[id].p.note",
                True,
            ),
            ("before.boxes[id].size.w == 3", False),
        ):
            with self.subTest(line=line):
                files = {"m.vard": model(line), "a.json": json.dumps(snapshot())}
                code, said = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)

    def test_the_model_step_gives_the_struct_and_the_input_that_a_record_stores(self):
        given = "size: before.boxes[id].size with (w: w)"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "m.vard")
            path.write_text(model(given=given))
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        after = {"size": {"w": 3, "h": 1, "tags": ["a"]}, "p": {"n": 3}}
        self.assertEqual(found.after, {"boxes": {"1": after}, "parts": {}})

    def test_what_a_text_cannot_hold_stops_every_event(self):
        for old, new, said in (
            (
                "    tags: list[text] = []\n",
                "    tags: list[text] = []\n    part: Part?\n",
                "a stored field that holds Size, whose field part refers to a record, does not lower yet",
            ),
            (
                "    h: int = 1\n",
                "    h: int = 1 + 0\n",
                "a stored field that holds Size, whose field h has a default that is not a literal value, does not lower yet",
            ),
            (
                "    size: Size\n",
                "    size: Size = Size(w: 1)\n",
                "the default of size, a stored field that holds a structure, does not lower yet",
            ),
            (
                "    p: PartIn\n",
                "    p: PartPatch\ninput PartPatch: partial Part[n, note]\n",
                "field Box.p stores a patch: a patch states a change, and a stored field holds a value",
            ),
        ):
            with self.subTest(said):
                text = model().replace(old, new)
                _, out = self.vard({"m.vard": text}, "check", "m.vard")
                self.assertIn(said, out)
                files = {"m.vard": text, "a.json": json.dumps(snapshot())}
                code, out = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 2, out)
                self.assertIn(said, out)

    def test_a_line_that_writes_a_stored_struct_reads_each_of_its_fields(self):
        hosted = (
            model(given="size: Size(w: rate)")
            + "describe Service:\n    host rate: int\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "m.vard")
            path.write_text(hosted)
            found = Steps(Schema(application.load(str(path)))).step(
                snapshot() | {"host": {"rate": 7}}
            )
        self.assertIsNone(found.problem)
        assert found.after is not None
        self.assertEqual(
            found.after["boxes"]["1"]["size"], {"w": 7, "h": 1, "tags": []}
        )
        late = model(given="size: Size(w: if exists before.boxes[w / 2] then 1 else 0)")
        _, out = self.vard({"m.vard": late}, "check", "m.vard")
        self.assertIn(
            "go, transition: a number that may have decimal places as the key of an int does not lower yet",
            out,
        )
        after = model(given="size: Size(w: after.boxes[id].size.w)")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "m.vard")
            path.write_text(after)
            steps = Steps(Schema(application.load(str(path))))
            with self.assertRaisesRegex(
                CompileError, "reads the state after the event"
            ):
                steps.step(snapshot())

    def test_two_items_that_a_list_holds_as_texts_are_compared_as_texts(self):
        patches = "struct T:\n    note: text?\ninput Q: partial T[note]\n"
        text = model("some(a in qs where some(b in rs where a @OP@ b))")
        text = text.replace(
            "event go(id: int, w: int)",
            "event go(id: int, w: int, qs: list[Q], rs: list[Q])",
        )
        args = {"qs": [{}], "rs": [{"absent": ["note"]}]}
        for op, admitted in (("==", False), ("!=", True)):
            with self.subTest(op):
                snap = snapshot()
                snap["attempt"]["args"] |= args
                files = {
                    "m.vard": text.replace("@OP@", op) + patches,
                    "a.json": json.dumps(snap),
                }
                code, out = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 0 if admitted else 2, out)

    def test_a_list_of_a_stored_struct_is_not_asked_for(self):
        _, said = self.vard(
            {"m.vard": model("exists before.boxes[id].size.tags")}, "check", "m.vard"
        )
        self.assertIn("reading the list tags does not lower yet", said)


# The model of the first finding of a review: a line writes a stored struct or input that is missing, and what it gives a field of it errs.
GONE = """\
describe Probe

codes:
    denied  blocked
    bad  blocked

contract probe
    actors: staff
    default deny: denied
    events: scalar_cleared, struct_cleared, nested_cleared, input_lacking, nested_input_lacking

struct Sub:
    k: int

struct Size:
    w: int
    sub: Sub?

entity Item:
    id: int identity
    w: int
    opt: int?

input ItemIn: Item[w, opt]
input ItemPatch: partial Item[w, opt]

struct Outer:
    w: int
    info: ItemIn?

entity Box:
    id: int identity
    n: int?
    size: Size?
    info: ItemIn?
    outer: Outer?

input BoxPatch: partial Box[n, size]

state items: set[Item]
state boxes: set[Box]

event scalar_cleared(id: int, p: BoxPatch, d: int) by staff:
    requires:
        exists before.boxes[id]  else bad
    ensures:
        after.boxes[id] == before.boxes[id] with (BoxPatch(n: round(1 / d, 0)), p)

event struct_cleared(id: int, p: BoxPatch, d: int) by staff:
    requires:
        exists before.boxes[id]  else bad
    ensures:
        after.boxes[id] == before.boxes[id] with (BoxPatch(size: Size(w: round(1 / d, 0))), p)

event nested_cleared(id: int, p: BoxPatch, d: int) by staff:
    requires:
        exists before.boxes[id]  else bad
    ensures:
        after.boxes[id] == before.boxes[id] with (BoxPatch(size: Size(w: 1, sub: Sub(k: round(1 / d, 0)))), p)

event input_lacking(id: int, p: ItemPatch, d: int) by staff:
    ensures:
        after.boxes[id] == Box(id: id, info: ItemIn(p, opt: round(1 / d, 0)))

event nested_input_lacking(id: int, p: ItemPatch, d: int) by staff:
    ensures:
        after.boxes[id] == Box(id: id, outer: Outer(w: 1, info: ItemIn(p, opt: round(1 / d, 0))))
"""

GONE_ATTEMPTS = [
    ("struct_cleared", {"1": {}}, {"id": 1, "p": {"absent": ["size"]}, "d": 0}),
    ("nested_cleared", {"1": {}}, {"id": 1, "p": {"size": {"w": 2}}, "d": 0}),
    ("input_lacking", {}, {"id": 1, "p": {}, "d": 0}),
    ("nested_input_lacking", {}, {"id": 1, "p": {}, "d": 0}),
]

REFINED = """\
describe Probe

codes:
    denied  blocked
    bad  blocked

contract probe
    actors: staff
    default deny: denied
    events: go

struct Size:
    w: int
    h: int = 1

entity Item:
    id: int identity
    w: int

input ItemIn: Item[w]

describe Srv:
    host allowed: list[Size]

entity Box:
    id: int identity
    FIELD

state items: set[Item]
state boxes: set[Box]

event go(id: int) by staff:
    requires:
        exists before.boxes[id]  else bad
"""


class AfterReview(ProjectCase):
    """The repairs after a review."""

    def test_a_missing_structure_that_a_line_writes_counts_its_error(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = Path(folder, "m.vard")
        path.write_text(GONE)
        steps = Steps(Schema(application.load(str(path))))
        for event, boxes, args in GONE_ATTEMPTS:
            with self.subTest(event):
                snapshot = {
                    "state": {"items": {}, "boxes": boxes},
                    "host": {},
                    "attempt": {"actor": "staff", "event": event, "args": args},
                }
                found = steps.step(snapshot)
                self.assertIsNone(found.after)
                self.assertIn("an evaluation error", found.problem or "")

    def test_a_refinement_of_a_stored_structure_is_refused(self):
        fields = [
            ("size: Size where value == Size(w: 1)  else bad", "the struct size"),
            ("size: Size where value in allowed  else bad", "the struct size"),
            ("size: Size where (value with (h: 1)).w > 0  else bad", "the struct size"),
            ("size: Size where value.w > 0  else bad", "the struct size"),
            ("info: ItemIn where exists ItemIn(value)  else bad", "the input info"),
        ]
        for field, named in fields:
            with self.subTest(field):
                code, out, err = self.run_in(
                    {"m.vard": REFINED.replace("FIELD", field)}, ".", "check", "m.vard"
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn(
                    f"go, transition: a refinement of {named} does not lower yet", out
                )


if __name__ == "__main__":
    unittest.main()
