"""A patch that a line computes with `changed(p, r)` or chooses with `if`: `nonempty` tests it, `with` and a constructor apply it, `==` compares it, and a line reads its fields."""

import json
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
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

entity Item:
    id: int identity
    n: int
    note: text?
    tag: text = "t"
    marks: list[int] = []
    group dims:
        depth: int = 0

state items: set[Item]

input ItemPatch: partial Item[n, note, tag, marks, depth]

struct Pair:
    n: int
    note: text?

input PairPatch: partial Pair[n, note]

let differs(p: ItemPatch, r: Item) = nonempty changed(p, r)

event go(c: bool, p: ItemPatch, q: ItemPatch, pp: PairPatch, pq: PairPatch) by staff:
    requires:
        exists before.items[1]  else denied
        @REQUIRES@  else bad
    ensures:
        after.items[1] == before.items[1] with (@WITH@)
"""
STATE = {"items": {"1": {"n": 1, "note": "a", "tag": "t", "marks": [1], "depth": 0}}}
ARGS = {
    "c": True,
    "p": {"n": 1, "note": "b"},
    "q": {"absent": ["note"]},
    "pp": {"n": 2},
    "pq": {"note": "x"},
}
STORED = {"n": 1, "note": "a", "tag": "t", "marks": [1], "depth": 0}


def model(requires: str = "true", patch: str = "changed(p, before.items[1])") -> str:
    return MODEL.replace("@REQUIRES@", requires).replace("@WITH@", patch)


def snapshot(args: dict | None = None, after: dict | None = None) -> dict:
    snap = {
        "state": STATE,
        "host": {},
        "attempt": {"actor": "staff", "event": "go", "args": ARGS | (args or {})},
    }
    if after is not None:
        snap |= {"after": {"items": {"1": after}}, "response": {}, "effects": []}
    return snap


class Admission(ProjectCase):
    def decide(self, line: str, args: dict | None = None) -> tuple[int, str]:
        files = {"root.vard": model(line), "attempt.json": json.dumps(snapshot(args))}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_changed_sets_the_fields_that_differ(self):
        r = "before.items[1]"
        for line, args, admitted in (
            (f"nonempty changed(p, {r})", None, True),
            (f'not nonempty changed(p, {r} with (note: "b"))', None, True),
            # A field that the patch clears differs from one that holds a value.
            (f"nonempty changed(q, {r})", None, True),
            (f"not nonempty changed(q, {r} with (note: absent))", None, True),
            # A field with a default that the patch clears holds the default.
            (f"not nonempty changed(p, {r})", {"p": {"absent": ["tag"]}}, True),
            (f"nonempty changed(p, {r})", {"p": {"marks": [1, 1]}}, True),
            (f"not nonempty changed(p, {r})", {"p": {"marks": [1]}}, True),
            (f"nonempty changed(p, {r})", {"p": {"depth": 3}}, True),
            (f"not nonempty changed(p, {r})", {"p": {"depth": 0}}, True),
            (
                f'(changed(p, {r}).note ?? "") == "b" and missing changed(p, {r}).n',
                None,
                True,
            ),
            (f"changed(p, {r}) == p", None, False),
            (f"changed(p, {r} with (n: 2)) == p", None, True),
            (
                f"differs(p, {r}) and not differs(q, {r} with (note: absent))",
                None,
                True,
            ),
        ):
            with self.subTest(line=line, args=args):
                code, said = self.decide(line, args)
                self.assertEqual(code, 0 if admitted else 2, said)

    def test_a_patch_that_a_line_chooses(self):
        r = "before.items[1]"
        for line, args, admitted in (
            ("nonempty (if c then p else q)", None, True),
            ("nonempty (if c then p else q)", {"c": False, "q": {}}, False),
            (f'(({r} with (if c then p else q)).note ?? "") == "b"', None, True),
            (f"missing ({r} with (if c then q else p)).note", None, True),
            (f"({r} with (changed(p, {r}))).n == 1", None, True),
            ("Pair(if c then pp else pq, n: 5).n == 5", None, True),
            ('(Pair(if c then pq else pp, n: 5).note ?? "") == "x"', None, True),
            ("missing Pair(if c then pp else pq, n: 1).note", None, True),
        ):
            with self.subTest(line=line, args=args):
                code, said = self.decide(line, args)
                self.assertEqual(code, 0 if admitted else 2, said)

    def test_vard_check_lists_no_event(self):
        line = "nonempty changed(if c then p else q, before.items[1])"
        code, out, err = self.run_in(
            {"root.vard": model(line)}, ".", "check", "root.vard"
        )
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cannot run yet", out)


class After(ProjectCase):
    def verify(self, patch: str, after: dict, args: dict | None = None):
        files = {
            "root.vard": model(patch=patch),
            "attempt.json": json.dumps(snapshot(args, after)),
        }
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_with_applies_the_changed_patch(self):
        changed = "changed(if c then p else q, before.items[1])"
        for args, after, conforms in (
            (None, STORED | {"note": "b"}, True),
            (None, STORED, False),
            ({"c": False}, {k: v for k, v in STORED.items() if k != "note"}, True),
            ({"c": False}, STORED, False),
        ):
            with self.subTest(args=args, after=after):
                code, said = self.verify(changed, after, args)
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_model_step_gives_the_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model())
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        self.assertEqual(found.after, {"items": {"1": STORED | {"note": "b"}}})


PAIR = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct R:
    n: int = 1

input P: partial R[n]

entity Flag:
    id: int identity
    on: bool

state flags: set[Flag]

describe Source:
    host seed: int

event go(p: P, ps: list[P]) by staff:
    requires:
        @REQUIRES@  else bad
    ensures:
        @ENSURES@
"""
PAIR_SNAPSHOT = {
    "state": {"flags": {}},
    "host": {"seed": 1},
    "attempt": {"actor": "staff", "event": "go", "args": {"p": {"n": 1}, "ps": []}},
}


def pair(requires: str = "true", ensures: str = "true") -> str:
    return PAIR.replace("@REQUIRES@", requires).replace("@ENSURES@", ensures)


class Reads(ProjectCase):
    """What `changed` reads of the record that it compares with: each field that the patch may set, also where a constructor builds the record."""

    def test_a_host_value_that_gives_the_record_a_field_is_read(self):
        line = "not nonempty changed(p, R(n: seed))"
        for seed, admitted in ((1, True), (2, False)):
            snap = PAIR_SNAPSHOT | {"host": {"seed": seed}}
            files = {"root.vard": pair(line), "attempt.json": json.dumps(snap)}
            with self.subTest(seed=seed):
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0 if admitted else 2, out + err)

    def test_a_record_after_the_event_leaves_the_step_undetermined(self):
        changed = "changed(p, R(n: if after.flags[1].on ?? false then 1 else 2))"
        written = f"after.flags[1] == Flag(id: 1, on: nonempty {changed})"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(pair(ensures=written))
            steps = Steps(Schema(application.load(str(path))))
            with self.assertRaises(CompileError) as refused:
                steps.step(PAIR_SNAPSHOT)
        self.assertIn("does not determine the state after", refused.exception.message)

    def test_a_refusal_of_a_field_of_the_record_is_listed(self):
        line = (
            "nonempty changed(p, R(n: if exists before.flags[seed / 2] then 1 else 2))"
        )
        code, out, err = self.run_in(
            {"root.vard": pair(line)}, ".", "check", "root.vard"
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("cannot run yet", out)


class Refused(ProjectCase):
    def test_a_patch_that_a_list_holds_gives_the_fields_that_it_sets(self):
        # `R()` holds `n: 1`, the default, and a patch that sets `n` to `absent` sets it to the default (§4.9).
        for line, item, holds in (
            ("some(x in ps where nonempty x)", {}, False),
            ("some(x in ps where nonempty x)", {"n": 1}, True),
            ("some(x in ps where nonempty changed(x, R()))", {"n": 1}, False),
            ("some(x in ps where nonempty changed(x, R()))", {"n": 2}, True),
            ("some(x in ps where nonempty changed(x, R()))", {"absent": ["n"]}, False),
            ("some(x in ps where (R() with (x)).n == 2)", {"n": 2}, True),
            ("some(x in ps where (R() with (x)).n == 2)", {}, False),
            ("some(x in ps where R(x).n == 2)", {"n": 2}, True),
            ("some(x in ps where R(x).n == 1)", {}, True),
        ):
            with self.subTest(line=line, item=item):
                snap = json.loads(json.dumps(PAIR_SNAPSHOT))
                snap["attempt"]["args"]["ps"] = [item]
                files = {"root.vard": pair(line), "a.json": json.dumps(snap)}
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "a.json"
                )
                self.assertEqual(code, 0 if holds else 2, out + err)
                self.assertNotIn("could not", out + err)

    def test_changed_of_a_value_without_fields_is_reported(self):
        for record, shown in (("1", "number"), ('"abc"', "text")):
            line = f"nonempty changed(p, {record})"
            with self.subTest(record=record):
                code, out, err = self.run_in(
                    {"root.vard": pair(line)}, ".", "check", "root.vard"
                )
                self.assertEqual(code, 1, out + err)
                self.assertIn(
                    f"changed compares a patch with a record, not {shown}", out
                )


REVIEWED = """\
describe Reviewed

contract reviewed
    actors: staff
    default deny: denied
    events: resp_item, patch_arg, patch_item, wrap_arg, wrap_item, state_refs, held_ctor, held_with, cmp_absent, missing_with, wrap_missing, coalesced, twice, twice_after, with_gone, ctor_gone, nested_gone, gone_unread

codes:
    denied blocked
    bad blocked
    bad2 blocked

entity Tag:
    id: int identity

entity Box:
    id: int identity
    xs: list[int] = []
    n: int?
    refs: set[Tag] = {}
    ref: Tag?

input BoxPatch: partial Box[xs, n]
input BoxRefPatch: partial Box[refs]
input BoxIn: Box[ref]

entity Bag:
    id: int identity
    ps: list[BoxPatch]
    bis: list[BoxIn]

entity Flag:
    id: int identity
    n: int = 0

state tags: set[Tag]
state boxes: set[Box]
state bags: set[Bag]
state flags: set[Flag]

struct Card:
    n: int
    xs: list[int] = []

input CardPatch: partial Card[n, xs]

struct Inner:
    n: int

input InnerPatch: partial Inner[n]

struct Wrap:
    ip: InnerPatch?

input WrapPatch: partial Wrap[ip]

struct R:
    n: int

input RPatch: partial R[n]
input FlagPatch: partial Flag[n]

struct WrapP:
    p: RPatch?

input WrapPPatch: partial WrapP[p]

event resp_item(p: CardPatch) by staff:
    returns:
        picked: list[Card]
    ensures:
        some(x in picked where nonempty changed(p, x))

event patch_arg(p: BoxPatch, q: BoxPatch) by staff:
    requires:
        nonempty changed(p, q)  else bad

event patch_item(p: BoxPatch) by staff:
    requires:
        exists before.bags[1] and some(x in before.bags[1].ps where nonempty changed(p, x))  else bad

event wrap_arg(wp: WrapPatch, w0: Wrap) by staff:
    requires:
        not nonempty changed(wp, w0)  else bad

event wrap_item(wp: WrapPatch, ws: list[Wrap]) by staff:
    requires:
        some(w in ws where not nonempty changed(wp, w))  else bad

event state_refs(p: BoxRefPatch) by staff:
    requires:
        exists before.boxes[1] and nonempty changed(p, before.boxes[1])  else bad

event held_ctor() by staff:
    requires:
        exists before.bags[1] and some(x in before.bags[1].bis where exists Box(x, id: 2).ref)  else bad

event held_with() by staff:
    requires:
        exists before.bags[1] and exists before.boxes[1] and some(x in before.bags[1].bis where exists (before.boxes[1] with (x)).ref)  else bad

event cmp_absent(c: bool, p: RPatch, q: RPatch) by staff:
    let rhs = if c then q else absent
    requires:
        missing rhs or changed(p, R(n: 2147483647 + 1)) == rhs  else bad

event missing_with(p: FlagPatch) by staff:
    let d = changed(p, before.flags[99] with (n: 2147483647 + 1))
    requires:
        missing d or nonempty d  else bad

event wrap_missing(c: bool, p: RPatch, wpp: WrapPPatch) by staff:
    requires:
        missing WrapP(if c then wpp else absent, p: changed(p, R(n: 2147483647 + 1))).p.n  else bad

event coalesced(c: bool, p: RPatch, q: RPatch, wpp: WrapPPatch) by staff:
    requires:
        nonempty ((WrapP(if c then wpp else absent, p: changed(p, R(n: 2147483647 + 1))) ?? WrapP(p: q)).p ?? q)  else bad

event with_gone(p: FlagPatch) by staff:
    let d = changed(p, before.flags[99] with (n: 2147483647 + 1))
    requires:
        ((Flag(id: 1, n: 1) with (d)) ?? Flag(id: 1, n: 1)).n == 1  else bad

event ctor_gone(p: FlagPatch) by staff:
    let d = changed(p, before.flags[99] with (n: 2147483647 + 1))
    requires:
        (Flag(d, id: 1) ?? Flag(id: 1, n: 1)).n == 1  else bad

event nested_gone(p: FlagPatch) by staff:
    let outer = changed(changed(p, before.flags[99] with (n: 2147483647 + 1)), Flag(id: 1, n: 1))
    requires:
        missing outer or nonempty outer  else bad

event gone_unread(p: FlagPatch) by staff:
    let d = changed(p, before.flags[99] with (n: 2147483647 + 1))
    requires:
        missing Flag(d, id: 1, n: 1) and (Flag(d, id: 1) ?? Flag(id: 1, n: 1)).id == 1  else bad

event twice(p: RPatch) by staff:
    let d = changed(p, R(n: 2147483647 + 1))
    requires:
        nonempty d  else bad
        not nonempty d  else bad2

event twice_after(p: RPatch) by staff:
    let d = changed(p, R(n: 2147483647 + 1))
    ensures:
        after.flags[1] == Flag(id: 1, n: if nonempty d then 1 else 0)
        after.flags[2] == Flag(id: 2, n: if nonempty d then 1 else 0)
"""
REVIEWED_ARGS = {
    "c": False,
    "p": {"n": 1},
    "q": {"n": 2},
    "wpp": {},
}


class AfterReview(ProjectCase):
    """The repairs after a review."""

    def run_on(
        self, command: str, event: str, args: dict, state: dict | None = None
    ) -> tuple[int, str]:
        snap = {
            "state": {
                "tags": {},
                "boxes": {},
                "bags": {},
                "flags": {},
                **(state or {}),
            },
            "host": {},
            "attempt": {"actor": "staff", "event": event, "args": args},
        }
        files = {"root.vard": REVIEWED, "attempt.json": json.dumps(snap)}
        argv = ("root.vard",) if command == "check" else ("root.vard", "attempt.json")
        code, out, err = self.run_in(files, ".", command, *argv)
        return code, (out + err).strip()

    def test_changed_reads_the_fields_that_it_compares(self):
        code, said = self.run_on("check", "", {})
        self.assertEqual(code, 0, said)
        for event, message in (
            ("resp_item, transition", "reading xs of this value does not lower yet"),
            ("state_refs, admission", "a collection of records does not lower yet"),
        ):
            with self.subTest(event):
                self.assertIn(f"{event}: {message}", said)
        for event in ("patch_arg", "patch_item", "wrap_arg", "wrap_item"):
            with self.subTest(event):
                self.assertNotIn(f"{event}, admission", said)
        # `wrap_item` holds where the patch sets no field of an item to another value, as `wrap_arg` does for an argument.
        for wp, w, admitted in (
            ({"ip": {"n": 1}}, {"ip": {"n": 1}}, True),
            ({"ip": {"n": 1}}, {"ip": {"n": 2}}, False),
            ({"ip": {"n": 1}}, {"ip": {}}, False),
            ({"ip": {}}, {"ip": {}}, True),
            ({}, {}, True),
        ):
            for event, args in (
                ("wrap_arg", {"wp": wp, "w0": w}),
                ("wrap_item", {"wp": wp, "ws": [w]}),
            ):
                with self.subTest(event, wp=wp, w=w):
                    code, said = self.run_on("decide", event, args)
                    self.assertEqual(code, 0 if admitted else 2, said)

    def test_changed_reads_a_patch_that_a_list_holds_as_a_patch_argument(self):
        # `patch_item` compares with a patch that an item of a state holds what `patch_arg` compares with a patch argument.
        for p in ({}, {"n": 1}, {"xs": [1]}, {"absent": ["n"]}):
            for q in ({}, {"n": 1}, {"n": 2}, {"xs": [1]}, {"absent": ["n"]}):
                with self.subTest(p=p, q=q):
                    want, said = self.run_on("decide", "patch_arg", {"p": p, "q": q})
                    self.assertIn(want, (0, 2), said)
                    self.assertNotIn("could not", said)
                    state = {"bags": {"1": {"ps": [q], "bis": []}}}
                    code, said = self.run_on("decide", "patch_item", {"p": p}, state)
                    self.assertEqual(code, want, said)

    def test_an_input_that_a_list_holds_gives_its_fields(self):
        # A complete input gives every field, and one that it leaves out is absent (§4.9): `with` clears it.
        tags = {"1": {}}
        boxes = {"1": {"ref": 1, "xs": [], "refs": []}}
        for event, bis, code in (
            ("held_ctor", [{"ref": 1}], 0),
            ("held_ctor", [{"ref": 2}], 2),
            ("held_ctor", [{}], 2),
            ("held_with", [{"ref": 1}], 0),
            ("held_with", [{}], 2),
            ("held_with", [{"ref": 2}], 2),
        ):
            state = {
                "tags": tags,
                "boxes": boxes,
                "bags": {"1": {"ps": [], "bis": bis}},
            }
            with self.subTest(event, bis=bis):
                found, said = self.run_on("decide", event, {}, state)
                self.assertEqual(found, code, said)
                self.assertNotIn("could not", said)

    def test_an_evaluation_error_in_changed_counts_where_its_record_is_missing(self):
        for event, names in (
            ("cmp_absent", ("c", "p", "q")),
            ("missing_with", ("p",)),
            ("wrap_missing", ("c", "p", "wpp")),
            ("coalesced", ("c", "p", "q", "wpp")),
            ("with_gone", ("p",)),
            ("ctor_gone", ("p",)),
            ("nested_gone", ("p",)),
        ):
            with self.subTest(event):
                args = {name: REVIEWED_ARGS[name] for name in names}
                code, said = self.run_on("decide", event, args)
                self.assertEqual(code, 2, said)
                self.assertIn("an evaluation error", said)

    def test_a_missing_patch_whose_fields_no_line_reads_counts_no_error(self):
        code, said = self.run_on("decide", "gone_unread", {"p": {"n": 1}})
        self.assertEqual(code, 0, said)

    def test_each_line_that_reads_a_changed_patch_counts_its_error(self):
        from vard import decide

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(REVIEWED)
            for event, verify, key in (
                ("twice", False, "outcome"),
                ("twice_after", True, "transition"),
            ):
                snap = {
                    "state": {"tags": {}, "boxes": {}, "bags": {}, "flags": {}},
                    "attempt": {
                        "actor": "staff",
                        "event": event,
                        "args": {"p": {"n": 1}},
                    },
                }
                if verify:
                    flags = {"1": {"n": 0}, "2": {"n": 0}}
                    snap["after"] = {
                        "tags": {},
                        "boxes": {},
                        "bags": {},
                        "flags": flags,
                    }
                about, rows = decide.event_program(str(path), snap, verify)
                errors = [
                    row for row in about.answer(rows, None)[key] if row[0] == "error"
                ]
                with self.subTest(event):
                    self.assertEqual(len(errors), 2, errors)


if __name__ == "__main__":
    unittest.main()
