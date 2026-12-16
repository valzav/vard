"""A field of a patch that a list or a set holds as an item (docs/language-reference.md §13.1): Vard reads whether the patch sets the field and the value that it sets, as it reads a field of a patch argument."""

from __future__ import annotations

import json
import tempfile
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

entity Tag:
    id: int identity
state tags: set[Tag]

entity Box:
    id: int identity
    n: int
    owner: Tag?
    xs: list[int] = []
    group size:
        w: int
        h: int = 1
state boxes: set[Box]

input P: partial Box[n, owner, xs, size]

struct Request:
    change: P
    other: P?
    flag: bool = false

entity Holder:
    id: int identity
    ps: list[P] = []
    nested: list[list[P]] = []
    reqs: list[Request] = []
state holders: set[Holder]
    invariant:
        all h in holders:
            all p in h.ps:
                (p.n ?? 0) >= 0

struct Row:
    a: int
    refs: list[Tag] = []
input R: partial Row[a, refs]

let has_n(x: P) = exists x.n
let n_of(x: P) = x.n ?? 0

describe Out:
    action num(k: int)

event go(ps: list[P], rs: list[R], qs: list[Request], q: P, s: R, c: bool) by staff:
    requires:
        exists before.tags[1]  else bad
@REQUIRES@
    ensures:
        missing after.tags[1]
        after.holders == before.holders
        all p in ps:
            after.boxes[p.n ?? 9] == Box(id: p.n ?? 9, n: 1, owner: p.owner, w: 1, xs: p.xs ?? [9])
        all b in before.boxes:
            after.boxes[b.id] == b
@ENSURES@
    effects:
        all p in ps:
            num(p.n ?? 0)
"""

STATE = {
    "tags": {"1": {}},
    "boxes": {},
    "holders": {
        "1": {
            "ps": [{"n": 2, "owner": 1}],
            "nested": [[{"owner": 1}]],
            "reqs": [{"change": {"owner": 1}}],
        }
    },
}
ARGS = {
    "ps": [{"n": 3, "owner": 1, "xs": [1, 2]}, {"w": 4}],
    "rs": [{"a": 1}],
    "qs": [{"change": {"n": 3, "xs": [1], "owner": 1}, "other": {}}, {"change": {}}],
    "q": {"n": 3},
    "s": {"a": 1},
    "c": False,
}
AFTER = {
    "tags": {},
    "boxes": {
        "3": {"n": 1, "owner": 1, "xs": [1, 2], "w": 1, "h": 1},
        "9": {"n": 1, "xs": [9], "w": 1, "h": 1},
    },
    "holders": STATE["holders"],
}


class PatchItems(ProjectCase):
    def files(
        self, requires: str = "", ensures: str = "", state=None, args=None
    ) -> dict:
        model = MODEL.replace("@REQUIRES@", requires).replace("@ENSURES@", ensures)
        attempt = {"actor": "staff", "event": "go", "args": args or ARGS}
        given = {"state": state or STATE, "host": {}, "attempt": attempt}
        checked = dict(given, after=AFTER, response={}, effects=["num(3)", "num(0)"])
        return {
            "m.vard": model,
            "s.json": json.dumps({"state": state or STATE}),
            "g.json": json.dumps(given),
            "v.json": json.dumps(checked),
        }

    def check(self, files: dict) -> str:
        code, out, err = self.run_in(files, ".", "check", "m.vard")
        self.assertEqual(code, 0, out + err)
        return out + err

    def test_a_line_reads_the_fields_that_a_patch_sets(self):
        for line, admitted in (
            ("some(p in ps where exists p.n and p.n == 3)", True),
            ("some(p in ps where exists p.n and p.n == 4)", False),
            ("count({p in ps where missing p.n}) == 1", True),
            ("some(p in ps where (p.n ?? 0) == 3)", True),
            ("some(p in ps where (if exists p.n then p.n else 0) == 3)", True),
            ("some(p in ps where exists p.w and p.w == 4)", True),
            ("some(p in ps where exists p.h)", False),
            ("some(p in ps where has_n(p))", True),
            ("count({p in ps where has_n(p)}) == 1", True),
            ("some(p in ps where n_of(p) == 3)", True),
            ("some(p in ps where n_of(p) == 4)", False),
            # A list field that the patch sets or leaves out.
            ("count({p in ps where exists p.xs}) == 1", True),
            ("count({p in ps where missing p.xs}) == 1", True),
            ("some(p in ps where exists p.xs and count(p.xs) == 2)", True),
            ("some(p in ps where exists p.xs and 5 in p.xs)", False),
            ("some(p in ps where exists p.xs and p.xs == [1, 2])", True),
            ("count({p in ps where count(p.xs ?? []) == 0}) == 1", True),
            # The fallback of `??` stands for a list field that the patch leaves out.
            ("count({p in ps where 9 in (p.xs ?? [9])}) == 1", True),
            ("some(p in ps where missing p.xs and (p.xs ?? [9]) == [9])", True),
            # A field that refers to a record names it before the event for an item of an argument.
            ("some(p in ps where exists p.owner)", True),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                self.assertNotIn("does not lower yet", self.check(files))
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)

    def test_a_line_reads_the_fields_of_a_patch_that_a_field_of_an_item_holds(self):
        for line, admitted in (
            ("some(x in qs where exists x.change.n and x.change.n == 3)", True),
            ("some(x in qs where exists x.change.n and x.change.n == 4)", False),
            ("count({x in qs where missing x.change.n}) == 1", True),
            ("count({x in qs where exists x.change.xs}) == 1", True),
            ("count({x in qs where 9 in (x.change.xs ?? [9])}) == 1", True),
            ("count({x in qs where exists x.other}) == 1", True),
            ("count({x in qs where exists (x.other ?? x.change).n}) == 0", True),
            ("count({x in qs where has_n(x.change)}) == 1", True),
            # A choice between two items reads the patch of the item that it takes.
            (
                "some(x in qs where some(y in qs where exists (if c then x else y).change.n))",
                True,
            ),
            (
                "some(x in qs where some(y in qs where ((if c then x else y).change.n ?? 0) == 4))",
                False,
            ),
            ("count({x in qs where exists x.change.owner}) == 1", True),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                self.assertNotIn("does not lower yet", self.check(files))
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)

    def test_a_field_that_refers_to_a_record_names_it_on_the_side_of_the_list(self):
        held = "exists after.holders[1] and exists before.holders[1] and"
        for line, conforms in (
            (
                f"{held} count({{p in after.holders[1].ps where exists p.owner}}) == 0",
                True,
            ),
            (
                f"{held} count({{p in after.holders[1].ps where exists p.owner}}) == 1",
                False,
            ),
            (
                f"{held} count({{p in before.holders[1].ps where exists p.owner}}) == 1",
                True,
            ),
            ("count({p in ps where exists p.owner}) == 1", True),
            # A list of patches that a list holds stands on the side of that list.
            (
                f"{held} some(ms in after.holders[1].nested where some(p in ms where exists p.owner))",
                False,
            ),
            (
                f"{held} some(ms in before.holders[1].nested where some(p in ms where exists p.owner))",
                True,
            ),
            (
                f"{held} some(ms in after.holders[1].nested where some(p in (ms + after.holders[1].ps) where exists p.owner))",
                False,
            ),
            # A patch that a field of an item holds stands on the side of the item.
            (
                f"{held} some(x in after.holders[1].reqs where exists x.change.owner)",
                False,
            ),
            (
                f"{held} some(x in before.holders[1].reqs where exists x.change.owner)",
                True,
            ),
        ):
            files = self.files(ensures=f"        {line}\n")
            with self.subTest(line):
                self.assertNotIn("does not lower yet", self.check(files))
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.assertEqual(code, 0 if conforms else 1, out + err)

    def test_a_choice_of_lists_on_two_sides_stays_refused(self):
        line = "exists after.holders[1] and some(ms in after.holders[1].nested where some(p in (if c then ps else ms) where exists p.owner))"
        files = self.files(ensures=f"        {line}\n")
        self.assertIn(
            "go, transition: reading owner of a input does not lower yet",
            self.check(files),
        )

    def test_verify_takes_the_fallback_of_a_list_field(self):
        files = self.files()
        checked = json.loads(files["v.json"])
        for xs, code in (([9], 0), ([], 1)):
            checked["after"]["boxes"]["9"]["xs"] = xs
            files["v.json"] = json.dumps(checked)
            with self.subTest(xs=xs):
                found, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.assertEqual(found, code, out + err)

    def test_an_invariant_reads_the_fields_of_patches_that_a_record_holds(self):
        broken = {
            "tags": {"1": {}},
            "boxes": {},
            "holders": {"1": {"ps": [{"n": -1}], "nested": [], "reqs": []}},
        }
        for state, code in ((STATE, 0), (broken, 2)):
            files = self.files(state=state)
            with self.subTest(state=state):
                found, out, err = self.run_in(
                    files, ".", "decide", "m.vard", "s.json", "--state"
                )
                self.assertEqual(found, code, out + err)

    def test_the_model_step_reads_the_fields_of_patches(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder, "m.vard")
        path.write_text(self.files()["m.vard"])
        step = Steps(Schema(application.load(str(path)))).step(
            json.loads(self.files()["g.json"])
        )
        assert step.after is not None, step.problem
        self.assertEqual(step.after["boxes"], AFTER["boxes"])

    def test_a_patch_that_an_item_holds_compares_by_the_fields_that_it_sets(self):
        # Two patches are equal where they set the same fields to the same values, `absent` among them, as two patch arguments are (§5.1).
        for line, admitted in (
            ("some(r in rs where ((if c then r else s).a ?? 0) == 1)", True),
            ("some(p in ps where p == q)", False),
            ("some(p in ps where p in [q])", False),
            ("some(p in ps where p in [q, P(w: 4)])", True),
            ("some(p in ps where (if c then p else q) == q)", True),
            ("count({p in ps where p != q}) == 2", True),
            ("some(x in qs where x.change == q)", False),
            ("some(x in qs where x.change in [q])", False),
            ("count({x in qs where x != Request(change: q)}) == 2", True),
            (
                "some(x in qs where (if c then x else Request(change: q)).change == x.change)",
                False,
            ),
            (
                "some(x in qs where (if c then x else Request(change: x.change)).change == x.change)",
                True,
            ),
            (
                "some(x in qs where exists (if c then x else Request(change: q)).change.n)",
                True,
            ),
            (
                "some(x in qs where exists (if c then x else Request(change: q)).change.xs)",
                False,
            ),
            (
                "some(x in qs where exists (if c then x else Request(change: x.change)).change.xs)",
                True,
            ),
            ("some(x in qs where exists (x.other ?? q).n)", True),
            ("count({x in qs where exists (x.other ?? q).n}) == 1", True),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                self.assertNotIn("cannot run yet", self.check(files))
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)
        # A list field that a patch argument sets to an empty list exists, whether a line reads it through a choice with an item or not.
        line = (
            "some(x in qs where exists (if c then x else Request(change: q)).change.xs)"
        )
        for q, admitted in (({"xs": []}, True), ({"n": 3}, False)):
            files = self.files(
                requires=f"        {line}  else bad\n", args=dict(ARGS, q=q)
            )
            with self.subTest(q=q):
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)
        # `exists` reads the items that the way that the choice skips gives the field, so their evaluation error counts, as it does under `==`.
        for line in (
            "some(p in ps where exists (if c then p else P(xs: [2147483647 + 1])).xs)",
            "some(p in ps where (if c then p else P(xs: [2147483647 + 1])) == q)",
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertIn("an evaluation error at m.vard:", out + err)
        # A field that a patch item clears is set, to `absent`, as `changed` reads it.
        line = (
            "exists before.holders[1] and some(p in before.holders[1].ps where p == q)"
        )
        for held, admitted in (
            ({"n": 3}, True),
            ({"n": 3, "absent": ["owner"]}, False),
        ):
            state = dict(STATE, holders={"1": {"ps": [held], "nested": [], "reqs": []}})
            files = self.files(requires=f"        {line}  else bad\n", state=state)
            with self.subTest(held=held):
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)

    def test_exists_of_a_list_field_reads_the_patch_that_a_choice_takes(self):
        # A patch that a field takes by its default, an argument, an item, and `changed` each say whether they set `xs`.
        model = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

entity Box:
    id: int identity
    n: int = 10
    xs: list[int] = []
state boxes: set[Box]

input P: partial Box[n, xs]

struct Request:
    change: P = P()

event go(qs: list[Request], ps: list[P], q: P, c: bool) by staff:
    requires:
        @LINE@  else bad
"""
        # Whether the line holds, for the argument `q` and the item: `q` sets `xs`; the item sets it; `q` sets it to a list other than the record's.
        lines = (
            (
                "some(x in qs where exists (if c then x else Request(change: q)).change.xs)",
                lambda q, item: "xs" in q,
            ),
            (
                "some(x in qs where exists (if c then x else Request(change: x.change)).change.xs)",
                lambda q, item: "xs" in item,
            ),
            (
                "exists before.boxes[1] and some(p in ps where exists (if c then p else changed(q, before.boxes[1])).xs)",
                lambda q, item: q.get("xs", [1]) != [1],
            ),
        )
        for line, holds in lines:
            for q, item in (
                ({}, {}),
                ({"xs": []}, {"xs": []}),
                ({"xs": [1]}, {"n": 1}),
            ):
                admitted = holds(q, item)
                args = {"qs": [{"change": item}], "ps": [item], "q": q, "c": False}
                attempt = {"actor": "staff", "event": "go", "args": args}
                state = {"boxes": {"1": {"n": 10, "xs": [1]}}}
                files = {
                    "m.vard": model.replace("@LINE@", line),
                    "g.json": json.dumps(
                        {"state": state, "host": {}, "attempt": attempt}
                    ),
                }
                with self.subTest(line, q=q, item=item):
                    code, out, err = self.run_in(
                        files, ".", "decide", "m.vard", "g.json"
                    )
                    self.assertEqual(code, 0 if admitted else 2, out + err)

    def test_exists_of_a_list_field_reads_the_patch_that_with_keeps_of_an_item(self):
        # `with` that does not set `change` keeps the patch of the item, an item of an argument or of a record, which says whether it sets `xs`; the argument `q` sets it.
        lines = (
            ("some(x in qs where exists (x with (flag: true)).change.xs)", True),
            ("some(x in qs where missing (x with (flag: true)).change.xs)", False),
            (
                "some(x in qs where exists ((x with (flag: true)) with (other: q)).change.xs)",
                True,
            ),
            ("some(x in qs where exists ((x with (flag: true)).other ?? q).xs)", True),
            (
                "exists before.holders[1] and some(x in before.holders[1].reqs where exists (x with (flag: true)).change.xs)",
                True,
            ),
        )
        for line, sets in lines:
            for item in ({}, {"xs": []}, {"xs": [1]}, {"n": 1}):
                request = {"change": item, "other": item}
                holder = {"ps": [], "nested": [], "reqs": [request]}
                state = dict(STATE, holders={"1": holder})
                args = dict(ARGS, qs=[request], q={"xs": [2]})
                files = self.files(
                    requires=f"        {line}  else bad\n", state=state, args=args
                )
                admitted = ("xs" in item) == sets
                with self.subTest(line, item=item):
                    self.assertNotIn("cannot run yet", self.check(files))
                    code, out, err = self.run_in(
                        files, ".", "decide", "m.vard", "g.json"
                    )
                    self.assertEqual(code, 0 if admitted else 2, out + err)
                    self.assertNotIn("could not", out + err)

    def test_nonempty_changed_a_constructor_and_with_read_the_fields_that_an_item_sets(
        self,
    ):
        # They read a patch that a list or a set holds as they read a patch argument (tests/test_patches.py compares the two).
        for line, admitted in (
            ("count({p in ps where nonempty p}) == 2", True),
            ("count({x in qs where nonempty x.change}) == 1", True),
            ("some(p in ps where (P(p).n ?? 0) == 3)", True),
            ("count({p in ps where exists P(p).w}) == 1", True),
            (
                "count({p in ps where nonempty changed(p, P(n: 3, xs: [1, 2]))}) == 2",
                True,
            ),
            ("some(x in qs where nonempty changed(x.change, q))", True),
            ("some(x in qs where not nonempty changed(x.change, x.change))", True),
            ("some(x in qs where (x with (flag: true)).change.n? == 3)", True),
            ("count({x in qs where nonempty (x with (flag: true)).change}) == 1", True),
            ("some(x in qs where (x with (change: q)).change == q)", True),
            ("count({x in qs where exists (x with (flag: true)).other}) == 1", True),
            ("some(p in ps where (Box(id: 5, n: 1, w: 1) with (p)).n == 3)", True),
            (
                "count({p in ps where (Box(id: 5, n: 1, w: 1) with (p)).w == 4}) == 1",
                True,
            ),
            (
                "some(p in ps where (Box(id: 5, n: 1, w: 1) with (p, n: 7)).n == 3)",
                False,
            ),
            (
                "exists before.holders[1] and some(p in before.holders[1].ps where nonempty changed(p, P(n: 2)))",
                True,
            ),
            (
                "exists before.holders[1] and some(p in before.holders[1].ps where not nonempty changed(p, P(n: 2)))",
                False,
            ),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                self.assertNotIn("cannot run yet", self.check(files))
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)
                self.assertNotIn("could not", out + err)

    def test_a_definition_reads_a_value_built_on_an_item_on_the_side_of_its_line(self):
        # The event deletes tag 1, and an item of a holder after it still refers to it: the line through a definition finds no tag, as the line written out does.
        for value in (
            "P(p)",
            "Box(p, id: 3, n: 1, w: 1)",
            "(Box(id: 3, n: 1, w: 1) with (p))",
        ):
            said = []
            for read in ("owns(p)", f"exists {value}.owner"):
                line = f"exists after.holders[1] and some(p in after.holders[1].ps where {read})"
                files = self.files(ensures=f"        {line}\n")
                files["m.vard"] = files["m.vard"].replace(
                    "event go(", f"let owns(p: P) = exists {value}.owner\n\nevent go("
                )
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                said.append((code, out + err))
            with self.subTest(value):
                self.assertEqual(said[0][0], 1, said[0][1])
                self.assertIn("mismatch", said[0][1])
                self.assertEqual(said[0], said[1])

    def test_a_choice_of_a_patch_of_two_sides_through_with_stays_refused(self):
        # One way takes the patch from the item that `with` builds on, after the event, and the other from an item before it: the record of `owner` stands on two sides.
        holders = "exists after.holders[1] and exists before.holders[1] and some(x in after.holders[1].reqs where some(y in before.holders[1].reqs where exists V.change.owner))"
        for value in (
            "(if c then (x with (flag: true)) else (x with (change: y.change)))",
            "(if c then (y with (flag: true)) else (y with (change: x.change)))",
        ):
            for c in (True, False):
                files = self.files(
                    ensures=f"        {holders.replace('V', value)}\n",
                    args=dict(ARGS, c=c),
                )
                with self.subTest(value=value, c=c):
                    code, out, err = self.run_in(
                        files, ".", "verify", "m.vard", "v.json"
                    )
                    self.assertEqual(code, 2, out + err)
                    self.assertIn(
                        "reading owner of a input does not lower yet", out + err
                    )
        # An argument gives the patch before the event, and `with` on an item after it the other way.
        args = dict(ARGS, m={"change": {"owner": 1}})
        for value, code in (("m", 0), ("(m ?? (x with (change: x.change)))", 2)):
            line = f"exists after.holders[1] and some(x in after.holders[1].reqs where exists {value}.change.owner)"
            files = self.files(ensures=f"        {line}\n", args=args)
            files["m.vard"] = files["m.vard"].replace(
                "event go(", "event go(m: Request?, "
            )
            with self.subTest(value):
                found, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.assertEqual(found, code, out + err)

    def test_changed_reads_each_field_of_its_patch(self):
        # A host value that only the way of the patch that the choice takes reads, inside `changed`, is read: the two patches set the same value, so nothing changes.
        for first, given, expected in (
            ("flag: true", "xs: [k]", "xs: [3]"),
            ("change: x.change", "n: k", "n: 3"),
        ):
            value = f"(if c then (x with ({first})) else (x with (change: P({given})))).change"
            line = f"some(x in qs where nonempty changed({value}, P({expected})))"
            files = self.files(requires=f"        {line}  else bad\n")
            files["m.vard"] = files["m.vard"].replace(
                "describe Out:", "describe Out:\n    host k: int"
            )
            files["g.json"] = json.dumps(
                dict(json.loads(files["g.json"]), host={"k": 3})
            )
            with self.subTest(given):
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 2, out + err)
                self.assertIn("refused bad", out + err)
        # The same read in an invariant finds the loaded state that breaks it.
        value = "(if x.flag then (x with (flag: true)) else (x with (change: P(xs: [k])))).change"
        files = self.files()
        files["m.vard"] = (
            files["m.vard"]
            .replace(
                "all p in h.ps:\n                (p.n ?? 0) >= 0",
                f"all x in h.reqs:\n                nonempty changed({value}, P(xs: [3]))",
            )
            .replace("describe Out:", "describe Out:\n    host k: int")
        )
        files["s.json"] = json.dumps({"state": STATE, "host": {"k": 3}})
        code, out, err = self.run_in(
            files, ".", "decide", "m.vard", "s.json", "--state"
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn(
            "the state breaks lines that name no code, at m.vard:41", out + err
        )

    def test_the_model_step_refuses_a_patch_inside_changed_that_reads_the_state_after(
        self,
    ):
        value = "(if c then (x with (flag: true)) else (x with (change: P(xs: [after.boxes[9].n ?? 0])))).change"
        condition = f"some(x in qs where nonempty changed({value}, P(xs: [1])))"
        files = self.files()
        files["m.vard"] = files["m.vard"].replace(
            "n: 1, owner: p.owner", f"n: if {condition} then 2 else 1, owner: p.owner"
        )
        self.check(files)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "m.vard")
            path.write_text(files["m.vard"])
            with self.assertRaises(CompileError) as found:
                Steps(Schema(application.load(str(path)))).step(
                    json.loads(files["g.json"])
                )
        self.assertIn("a model step gives none", str(found.exception))

    def test_what_stays_refused_is_listed(self):
        for line, message in (
            # A patch whose type holds a list of records compares by that list.
            ("some(r in rs where r == s)", "a collection of records"),
            (
                "some(r in rs where (if c then r else s) == s)",
                "a collection of records",
            ),
            ("some(r in rs where exists r.refs)", "a collection of records"),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                self.assertIn(f"go, admission: {message}", self.check(files))


SIDES = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

entity Tag:
    id: int identity
    v: int = 0
state tags: set[Tag]

entity Box:
    id: int identity
    n: int = 0
    owner: Tag?
state boxes: set[Box]

input P: partial Box[n, owner]

entity Holder:
    id: int identity
    ps: list[P] = []
state holders: set[Holder]

event go() by staff:
    ensures:
        all t in before.tags:
            after.tags[t.id] == (t with (v: t.v + 2))
        after.boxes == before.boxes
        after.holders == before.holders
        @ENSURES@
"""

DIVIDES = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Row:
    n: int = 1
    d: decimal(9, 2) = 0

input P: partial Row[n, d]

event go(k: int) by staff:
    requires:
        @REQUIRES@  else bad
"""


HELD = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

entity Tag:
    id: int identity
state tags: set[Tag]

struct Box:
    n: int = 1
    owner: Tag?

input P: partial Box[n, owner]

struct Req:
    change: P
    flag: bool = false

entity Holder:
    id: int identity
    rs: list[Req] = []
state holders: set[Holder]

let wr(r: Req) = r with (flag: true)

event go() by staff:
    ensures:
        missing after.tags[1]
        after.holders == before.holders
        @ENSURES@
"""


class PatchItemSides(ProjectCase):
    def test_with_reads_each_field_on_the_side_of_what_gives_it(self):
        # Tag 1 has v 7 before the event and 9 after it, tag 2 has 3 and 5. The box refers to tag 1; a patch item that sets the owner refers to tag 2 on the side of its holder.
        state = {
            "tags": {"1": {"v": 7}, "2": {"v": 3}},
            "boxes": {"1": {"n": 0, "owner": 1}},
        }
        after = {"tags": {"1": {"v": 9}, "2": {"v": 5}}, "boxes": state["boxes"]}
        for patch in ({}, {"owner": 2}):
            for record in ("before", "after"):
                for holder in ("before", "after"):
                    if patch:
                        want = 3 if holder == "before" else 5
                    else:
                        want = 7 if record == "before" else 9
                    r, h = f"{record}.boxes[1]", f"{holder}.holders[1]"
                    line = f"exists {r} and exists {h} and some(p in {h}.ps where (({r} with (p)).owner.v ?? 0) == {want})"
                    holders = {"1": {"ps": [patch]}}
                    snap = {
                        "state": dict(state, holders=holders),
                        "host": {},
                        "attempt": {"actor": "staff", "event": "go", "args": {}},
                        "after": dict(after, holders=holders),
                        "response": {},
                        "effects": [],
                    }
                    files = {
                        "m.vard": SIDES.replace("@ENSURES@", line),
                        "v.json": json.dumps(snap),
                    }
                    with self.subTest(patch=patch, record=record, holder=holder):
                        code, out, err = self.run_in(
                            files, ".", "verify", "m.vard", "v.json"
                        )
                        self.assertEqual(code, 0, out + err)

    def test_a_number_in_error_in_a_written_patch_is_an_evaluation_error(self):
        # A division by zero gives the field of the item an error value: the line that builds the item has an evaluation error, and a read of the field does not fail.
        for line in (
            "some(p in [P(n: round(1/k, 0))] where (p.n ?? 0) == 1)",
            "some(p in [P(n: round(1/k, 0))] where p == P(n: 1))",
            "some(p in [P(n: round(1/k, 0))] where nonempty changed(p, Row()))",
            "some(p in [P(n: round(1/k, 0))] where (Row() with (p)).n == 1)",
            "some(p in [P(d: round(1/k, 2))] where (p.d ?? 0) == 1)",
            "some(p in [P(d: round(1/k, 2))] where nonempty changed(p, Row()))",
        ):
            attempt = {"actor": "staff", "event": "go", "args": {"k": 0}}
            files = {
                "m.vard": DIVIDES.replace("@REQUIRES@", line),
                "a.json": json.dumps({"state": {}, "attempt": attempt}),
            }
            with self.subTest(line):
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.assertEqual(code, 2, out + err)
                self.assertIn("an evaluation error at m.vard:19", out + err)

    def test_a_patch_that_a_field_of_an_item_holds_names_its_records_on_the_side_of_the_item(
        self,
    ):
        # The event deletes tag 1, which the patch of the item refers to: it is there before the event and missing after it, whatever builds a value on the item.
        holders = {"1": {"rs": [{"change": {"owner": 1}}]}}
        snap = {
            "state": {"tags": {"1": {}}, "holders": holders},
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": {}},
            "after": {"tags": {}, "holders": holders},
            "response": {},
            "effects": [],
        }
        for side, code in (("before", 0), ("after", 1)):
            for value in (
                "(x with (flag: true))",
                "wr(x)",
                "(if true then (x with (flag: true)) else x)",
            ):
                h = f"{side}.holders[1]"
                line = f"exists {h} and some(x in {h}.rs where exists {value}.change.owner)"
                files = {
                    "m.vard": HELD.replace("@ENSURES@", line),
                    "v.json": json.dumps(snap),
                }
                with self.subTest(side=side, value=value):
                    found, out, err = self.run_in(
                        files, ".", "verify", "m.vard", "v.json"
                    )
                    self.assertEqual(found, code, out + err)
