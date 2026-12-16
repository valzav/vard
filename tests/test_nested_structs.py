"""A struct, an input, or a field group that a field of a struct or of an input holds: Vard compares two such structures field by field, reads a field of the one that a field holds where `with`, a constructor, `if`, or `??` gives the outer one, and builds one with a constructor that gives a field group."""

import json
import shutil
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

struct Inner:
    a: int
    xs: list[int] = []

struct Outer:
    n: int
    inner: Inner
    maybe: Inner?

entity Item:
    id: int identity
    n: int
    group dims:
        w: int
        h: int

state items: set[Item]
@INVARIANT@
input ItemIn: Item[n, w]

struct Wrap:
    k: int
    item: ItemIn
    dims: Item.dims

event go(c: bool, s: Outer, t: Outer, i: ItemIn, j: ItemIn, u: Wrap, v: Wrap) by staff:
    requires:
        exists before.items[1]  else denied
        @REQUIRES@  else bad
    ensures:
        after.items[1] == before.items[1] with (n: @N@)
"""
INNER = {"a": 1, "xs": [1, 2]}
ARGS = {
    "c": True,
    "s": {"n": 1, "inner": INNER},
    "t": {"n": 1, "inner": {"a": 1, "xs": [1, 2]}},
    "i": {"n": 1, "w": 2},
    "j": {"n": 1, "w": 2},
    "u": {"k": 1, "item": {"n": 1, "w": 2}, "dims": {"w": 2, "h": 3}},
    "v": {"k": 1, "item": {"n": 1, "w": 2}, "dims": {"w": 2, "h": 4}},
}
BEFORE = {"items": {"1": {"n": 1, "w": 2, "h": 3}}}


def model(requires: str = "true", n: str = "1", invariant: str = "") -> str:
    found = MODEL.replace("@REQUIRES@", requires).replace("@N@", n)
    return found.replace("@INVARIANT@", invariant)


def snapshot(after: dict | None = None) -> dict:
    snap = {
        "state": BEFORE,
        "host": {},
        "attempt": {"actor": "staff", "event": "go", "args": ARGS},
    }
    if after is not None:
        snap |= {"after": after, "response": {}, "effects": []}
    return snap


class Admission(ProjectCase):
    def decide(self, text: str) -> tuple[int, str]:
        files = {"root.vard": text, "attempt.json": json.dumps(snapshot())}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_two_structures_compare_the_structures_that_their_fields_hold(self):
        for line, admitted in (
            ("s == t", True),
            ("s != t", False),
            ("(s with (n: 1)) == t", True),
            ("s == (t with (n: 2))", False),
            ("(s with (inner: Inner(a: 1, xs: [1, 2]))) == t", True),
            ("(s with (inner: Inner(a: 2))) != t", True),
            # A default that a constructor leaves out is the field's value.
            ("s.inner == Inner(a: 1, xs: [1, 2])", True),
            ("s.inner == Inner(a: 1)", False),
            ("u.item == v.item", True),
            ("i == j", True),
            # Two field groups differ where a member does.
            ("u == v", False),
            ("u.dims == v.dims", False),
            ("u.dims == before.items[1].dims", True),
            ("(u with (k: 1)) == u", True),
        ):
            with self.subTest(line):
                code, said = self.decide(model(line))
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad (blocked)", said)

    def test_a_line_reads_a_field_of_a_structure_that_a_built_value_holds(self):
        for line, admitted in (
            ("(s with (n: 5)).inner.a == 1", True),
            ("Outer(n: 1, inner: Inner(a: 3)).inner.a == 3", True),
            ("(if c then s else t).inner.xs == [1, 2]", True),
            ("(if c then (s with (inner: Inner(a: 4))) else t).inner.a == 4", True),
            ("(u with (k: 2)).item.n == 1", True),
            ("not exists s.maybe", True),
            ("exists (s with (maybe: Inner(a: 1))).maybe", True),
            ("(v with (dims: u.dims)).dims.h == 3", True),
            ("(if c then u else v).dims.h == 4", False),
        ):
            with self.subTest(line):
                code, said = self.decide(model(line))
                self.assertEqual(code, 0 if admitted else 2, said)

    def test_a_constructor_gives_a_field_that_holds_a_field_group(self):
        for line, admitted in (
            ("Wrap(k: 1, item: i, dims: before.items[1].dims) == u", True),
            ("Wrap(k: 1, item: i, dims: before.items[1].dims) != v", True),
            ("Wrap(k: 1, item: i, dims: before.items[1].dims).dims.h == 3", True),
            ("(v with (dims: before.items[1].dims)) == u", True),
            ("Wrap(k: 1, item: i, dims: v.dims) == u", False),
        ):
            with self.subTest(line):
                code, said = self.decide(model(line))
                self.assertEqual(code, 0 if admitted else 2, said)

    def test_vard_check_lists_no_event(self):
        for line in ("s == t", "(if c then s else t).inner.a == 1", "u.dims == v.dims"):
            with self.subTest(line):
                code, out, err = self.run_in(
                    {"root.vard": model(line)}, ".", "check", "root.vard"
                )
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("cannot run yet", out)


class After(ProjectCase):
    def verify(self, n: str, after_n: int) -> tuple[int, str]:
        after = {"items": {"1": {"n": after_n, "w": 2, "h": 3}}}
        files = {"root.vard": model(n=n), "attempt.json": json.dumps(snapshot(after))}
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_line_of_ensures_compares_structures(self):
        n = "if s == t and u != v then 2 else 3"
        for after_n, conforms in ((2, True), (3, False)):
            with self.subTest(after_n=after_n):
                code, said = self.verify(n, after_n)
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_model_step_gives_the_state(self):
        n = "if (s with (n: 9)).inner == t.inner then 2 else 3"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model(n=n))
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        self.assertEqual(found.after, {"items": {"1": {"n": 2, "w": 2, "h": 3}}})


HEADER = """\
describe Probe
codes:
    bad blocked
contract p
    actors: staff
    default deny: bad
    events: go
"""
INNER_X = "struct Inner:\n    x: int\n"
OUTER_I = "struct Outer:\n    i: Inner\n"
FLAGS = "entity Flag:\n    id: int identity\n    on: bool\nstate flags: set[Flag]\n"
GROUP_E = "entity E:\n    id: int identity\n    group dims:\n        x: int\n        y: int = 3\n"
THING = "entity Thing:\n    id: int identity\n    n: int\nstate things: set[Thing]\n"


def probe(
    decl: str,
    params: str = "",
    args: dict | None = None,
    requires: str = "true",
    *,
    state: dict | None = None,
    host: dict | None = None,
    ensures: str = "",
    after: dict | None = None,
) -> dict[str, str]:
    """The files of a model with one event `go`: the model, the state alone, an attempt, and the attempt with the state after."""
    body = f"    requires:\n        {requires}  else bad\n"
    if ensures:
        body += f"    ensures:\n        {ensures}\n"
    text = f"{HEADER}{decl}event go({params}) by staff:\n{body}"
    s = {"state": state or {}, "host": host or {}}
    g = s | {"attempt": {"actor": "staff", "event": "go", "args": args or {}}}
    v = g | {"response": {}, "after": s["state"] if after is None else after}
    return {
        "m.vard": text,
        "s.json": json.dumps(s),
        "g.json": json.dumps(g),
        "v.json": json.dumps(v),
    }


def flag(on: bool) -> dict:
    return {"flags": {"1": {"on": on}}}


def writes(expr: str) -> str:
    return f"after.flags[1] == Flag(id: 1, on: {expr})"


class Probes(ProjectCase):
    """Constructs that the first review of this work found wrong: each runs as the reference says, or Vard lists it."""

    def run_on(self, files: dict[str, str], *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", *argv)
        return code, (out + err).strip()

    def step(self, files: dict[str, str]):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            snap = json.loads(files["v.json"])
            del snap["after"]
            return Steps(Schema(application.load(str(Path(tmp, "m.vard"))))).step(snap)

    def test_a_field_group_that_a_struct_declares_is_a_view_of_its_fields(self):
        s = "struct S:\n    n: int\n    group dims:\n        x: int\n        y: int = 3\n"
        files = probe(
            s + FLAGS, state={"flags": {}}, ensures=writes("S(n: 1, x: 2).dims.x == 2")
        )
        self.assertEqual(self.step(files).after, flag(True))

    def test_a_field_whose_type_is_a_field_group_compares_its_own_members(self):
        box = "entity Box:\n    id: int identity\n    dims: E.dims\n"
        line = "Box(id: 1, dims: E.dims(x: 2, y: 3)) == Box(id: 1, dims: E.dims(x: 9, y: 3))"
        code, said = self.run_on(
            probe(GROUP_E + box, requires=line), "decide", "m.vard", "g.json"
        )
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad", said)

    def test_a_line_reads_what_gives_a_field_of_a_nested_struct(self):
        source = "describe Source:\n    host word: int\n"
        line = "Outer(i: Inner(x: word)) == Outer(i: Inner(x: 2))"
        files = probe(INNER_X + OUTER_I + source, requires=line, host={"word": 2})
        self.assertEqual(self.run_on(files, "decide", "m.vard", "g.json")[0], 0)
        cycle = "Outer(i: Inner(x: if after.flags[1].on ?? false then 1 else 0)) == Outer(i: Inner(x: 1))"
        files = probe(
            INNER_X + OUTER_I + FLAGS,
            state={"flags": {}},
            ensures=writes(cycle),
            after=flag(True),
        )
        with self.assertRaisesRegex(
            Exception, "the state before does not determine the state after"
        ):
            self.step(files)

    def test_an_argument_checks_the_refinements_and_the_rules_of_a_field_group(self):
        refined = GROUP_E.replace("x: int\n", "x: int where value > 0 else bad\n")
        w = "struct W:\n    dims: E.dims\ninput Data: W[dims]\ninput Change: partial W[dims]\n"
        for sort in ("W", "Data", "Change"):
            with self.subTest(sort):
                files = probe(refined + w, f"p: {sort}", {"p": {"dims": {"x": -1}}})
                code, said = self.run_on(files, "decide", "m.vard", "g.json")
                self.assertEqual(code, 2, said)
                self.assertIn("refused bad", said)
        leaf = "struct Leaf:\n    a: int\n    requires:\n        a > 0 else bad\n"
        grouped = "entity E:\n    id: int identity\n    group dims:\n        v: Leaf\nstruct W:\n    dims: E.dims\n"
        for sort in ("W", "Data", "Change"):
            with self.subTest(sort, rule="Leaf"):
                inputs = "input Data: W[dims]\ninput Change: partial W[dims]\n"
                for a, said_code in ((-1, 2), (1, 0)):
                    files = probe(
                        leaf + grouped + inputs,
                        f"p: {sort}",
                        {"p": {"dims": {"v": {"a": a}}}},
                    )
                    code, said = self.run_on(files, "decide", "m.vard", "g.json")
                    self.assertEqual(code, said_code, said)
                    if a < 0:
                        self.assertIn("refused bad", said)

    def test_the_rules_of_a_struct_that_an_argument_leaves_out_read_nothing(self):
        # A line that waits for a read of another line reads nothing once the struct is not given: here that read would check a host value through a chain longer than Python's limit of nested calls.
        point = "struct Point:\n    n: int\n    requires:\n        n >= (if n > 0 then prev(n - 1).n else 0) else bad\n"
        leaf = "struct Leaf:\n    n: int\n    requires:\n        exists first else bad\n        n >= first.n else bad\n"
        source = (
            "describe Source:\n    host first: Point?\n    host prev(k: int): Point\n"
        )
        chain = {"first": {"n": 300}, "prev": [[i, {"n": i}] for i in range(300)]}
        decl = point + leaf + "struct Wrap:\n    leaf: Leaf?\n" + source
        files = probe(decl, "w: Wrap", {"w": {}}, host=chain)
        self.assertEqual(self.run_on(files, "decide", "m.vard", "g.json"), (0, ""))

    def test_a_struct_holds_a_struct_of_its_name_from_another_file(self):
        other = "describe A\ncodes:\n    bad blocked\nstruct S:\n    n: int\n    requires:\n        n > 0 else bad\n"
        files = probe("struct S:\n    inner: A.S\n", "w: S", {"w": {"inner": {"n": 0}}})
        files["m.vard"] = files["m.vard"].replace(
            "describe Probe\n", 'describe Probe\nfrom "a.vard" import A\n', 1
        )
        files["a.vard"] = other
        code, said = self.run_on(files, "decide", "m.vard", "g.json")
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad", said)
        self.assertIn("a.vard:7", said)

    def test_a_comparison_reads_a_missing_side_and_counts_it_missing(self):
        maybe = INNER_X + "struct Outer:\n    i: Inner?\n" + FLAGS
        for line in (
            "Outer(i: (p with (x: 4))) == Outer()",
            "missing Outer(i: (p with (x: 4))).i",
        ):
            with self.subTest(line):
                files = probe(
                    maybe,
                    "v: int, p: Inner?",
                    {"v": 1},
                    state={"flags": {}},
                    ensures=writes(line),
                )
                self.assertEqual(self.step(files).after, flag(True))
        line = "Outer(i: Inner(x: 2147483647 + v)) != Outer()"
        files = probe(
            maybe,
            "v: int, p: Inner?",
            {"v": 1},
            state={"flags": {}},
            ensures=writes(line),
            after=flag(True),
        )
        _, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json", "--json")
        self.assertEqual(json.loads(out)["transition"], "error", out + err)

    def test_vard_lists_what_it_cannot_run_through_a_nested_struct(self):
        holder = "entity Holder:\n    id: int identity\n    ref: Thing\nstate holders: set[Holder]\n"
        score = "struct Ptr:\n    item: Thing?\nstruct Box:\n    p: Ptr\ndescribe Source:\n    host score(t: Thing): int\n"
        ref = "Box(p: Ptr(item: after.things[1])).p.item"
        for files, said in (
            (
                probe(
                    THING + holder,
                    ensures="after.holders[1] == Holder(id: 1, ref: Thing(id: 1, n: 4))",
                ),
                "a record that a line builds as the value of ref does not lower yet",
            ),
            (
                probe(
                    THING + score,
                    ensures=f"after.things[1] == Thing(id: 1, n: 3)\n        exists {ref} and score({ref}) == 5",
                ),
                "m.vard:23: a record after the event as an argument of score: the host gives score for the records of the state before the event only",
            ),
        ):
            with self.subTest(said):
                self.assertIn(said, self.run_on(files, "check", "m.vard")[1])

    def test_a_choice_of_two_constructors_of_an_item_reads_its_record_where_the_item_stands(
        self,
    ):
        # The record that a field of an item refers to stands on the side of the state that holds the item: with one constructor or two, Vard reads the owner after the event, where it holds 5, and not before, where it holds 4.
        model = (
            "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n"
            "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\n"
            "struct Row:\n    owner: Owner\n    flag: bool\n"
            "entity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\n"
            "struct Wrap:\n    sub: Row\n    qty: int = 1\n"
            "event go() by staff:\n    requires:\n        exists before.owners[1] and exists before.bags[1]  else bad\n"
            "    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.bags[1] == before.bags[1]\n"
            "        exists after.bags[1] and some(r in after.bags[1].rs where WRAP.sub.owner.n == N)\n"
        )
        bags = {"1": {"rs": [{"owner": 1, "flag": True}]}}
        snap = {
            "state": {"owners": {"1": {"n": 4}}, "bags": bags},
            "after": {"owners": {"1": {"n": 5}}, "bags": bags},
            "host": {},
            "attempt": {"event": "go", "actor": "staff", "args": {}},
            "response": {},
            "effects": [],
        }
        for wrap in ("Wrap(sub: r)", "(if true then Wrap(sub: r) else Wrap(sub: r))"):
            for n, conforms in ((5, True), (4, False)):
                text = model.replace("WRAP", wrap).replace("== N", f"== {n}")
                files = {"m.vard": text, "v.json": json.dumps(snap)}
                with self.subTest(wrap=wrap, n=n):
                    code, out = self.run_on(files, "verify", "m.vard", "v.json")
                    self.assertEqual(code, 0 if conforms else 1, out)

    def test_a_complete_patch_gives_a_field_group_whole(self):
        w = "struct W:\n    dims: E.dims\ninput Fill: W[dims]\n"
        line = "(W(dims: E.dims()) with (p)).dims.x == 2"
        files = probe(GROUP_E + w, "p: Fill", {"p": {"dims": {"x": 2}}}, line)
        self.assertEqual(self.run_on(files, "decide", "m.vard", "g.json")[0], 0)


H2 = "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n"


class AfterReview(ProjectCase):
    """The findings of a review: each construct runs as the reference says, or Vard lists it."""

    def run_on(
        self, model: str, snap: dict, command: str = "decide"
    ) -> tuple[str, dict]:
        files = {"m.vard": model, "s.json": json.dumps(snap)}
        _, out, err = self.run_in(files, ".", "check", "m.vard")
        listed = out + err
        _, out, err = self.run_in(files, ".", command, "m.vard", "s.json", "--json")
        return listed, json.loads(out)

    def attempt(self, args: dict) -> dict:
        return {
            "state": {},
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": args},
        }

    def test_a_missing_nested_value_reads_what_the_line_gives_its_field(self):
        nested = (
            H2
            + "struct Inner:\n    a: int\n    b: int = 0\nstruct Outer:\n    n: int\n    inner: Inner\n"
        )
        part = "input OP: partial Outer[inner]\n"
        args = {"v": 1, "s": {"n": 1, "inner": {"a": 1}}, "op": {"inner": {"a": 2}}}
        big = "2147483647 + v"
        for line, decision in (
            (f"missing (u with (inner: Inner(a: {big}))).inner.a", "error"),
            (f"((u with (inner: Inner(a: {big}))) ?? s).inner.a == 1", "error"),
            (f"((u with (inner: Inner(a: {big}))) ?? s) == s", "error"),
            (f"(Outer(n: 1, inner: Inner(a: {big})) with (op)).inner.a == 2", "error"),
            # Only the field that the line reads is read.
            (f"missing (u with (inner: Inner(a: 1, b: {big}))).inner.a", "admitted"),
        ):
            model = (
                nested
                + part
                + f"event go(v: int, u: Outer?, s: Outer, op: OP) by staff:\n    requires:\n        {line}  else bad\n"
            )
            with self.subTest(line):
                listed, found = self.run_on(model, self.attempt(args))
                self.assertNotIn("cannot run yet", listed)
                self.assertEqual(found["decision"], decision, found)

    def test_a_choice_between_an_item_and_a_structure_reads_the_way_it_takes(self):
        # `r` is an item of a list, which Vard holds as one text, and `s` a struct argument, which it reads field by field: a field and a comparison of the choice read the way that the condition takes.
        model = (
            H2
            + "entity Owner:\n    id: int identity\nstate owners: set[Owner]\nstruct Row:\n    a: int\n    owner: Owner?\nstruct Wrap:\n    sub: Row\nevent go(c: bool, rows: list[Row], s: Row) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        choice = "(if c then Wrap(sub: r) else Wrap(sub: s)).sub"
        # The decision for c true, then for c false with s.a 1 and with s.a 2: the item is Row(a: 1, owner: 1), and s holds no owner.
        for line, decisions in (
            (
                f"some(r in rows where exists {choice}.owner)",
                ("admitted", "refused", "refused"),
            ),
            (
                f"some(r in rows where {choice} == s)",
                ("refused", "admitted", "admitted"),
            ),
            (
                f"some(r in rows where {choice} == Row(a: 1))",
                ("refused", "admitted", "refused"),
            ),
            (
                "some(r in rows where (if c then Wrap(sub: r) else Wrap(sub: s)) == Wrap(sub: s))",
                ("refused", "admitted", "admitted"),
            ),
            (
                f"some(r in rows where {choice}.a == 2)",
                ("refused", "refused", "admitted"),
            ),
            # A choice between the item and the structure itself.
            (
                "some(r in rows where (if c then r else s).a == 2)",
                ("refused", "refused", "admitted"),
            ),
            (
                "some(r in rows where (if c then r else s) == s)",
                ("refused", "admitted", "admitted"),
            ),
        ):
            for (c, a), decision in zip(((True, 1), (False, 1), (False, 2)), decisions):
                args = {"c": c, "rows": [{"a": 1, "owner": 1}], "s": {"a": a}}
                snap = self.attempt(args) | {"state": {"owners": {"1": {}}}}
                with self.subTest(line, c=c, a=a):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_in_on_a_choice_between_an_item_and_a_structure_runs(self):
        # The item and `s` are equal by their fields, so `in` and `==` hold either way: `in` compares a structure with each item field by field, as `==` does.
        model = (
            H2
            + "struct Row:\n    a: int\nstruct Wrap:\n    sub: Row\nevent go(c: bool, rows: list[Row], ws: list[Wrap], s: Row) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        for line, negated in (
            ("some(r in rows where (if c then r else s) in rows)", False),
            ("some(w in ws where (if c then w else Wrap(sub: s)).sub in rows)", False),
            ("some(r in rows where (if c then r else s) not in rows)", True),
            (
                "some(r in rows where (if c then Wrap(sub: r) else Wrap(sub: s)).sub in rows)",
                False,
            ),
        ):
            for c, a, held in ((True, 2, True), (False, 1, True), (False, 2, False)):
                args = {"c": c, "rows": [{"a": 1}], "ws": [{"sub": {"a": 1}}]}
                snap = self.attempt(args | {"s": {"a": a}})
                decision = "admitted" if held != negated else "refused"
                with self.subTest(line, c=c, a=a):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)
        for line in (
            "some(r in rows where r in [if c then r else s])",
            "some(r in rows where (if c then r else s) == r)",
            "some(r in rows where count(set([if c then r else s, r])) == 1)",
        ):
            for c, a, decision in (
                (True, 2, "admitted"),
                (False, 1, "admitted"),
                (False, 2, "refused"),
            ):
                args = {"c": c, "rows": [{"a": 1}], "ws": [], "s": {"a": a}}
                snap = self.attempt(args)
                with self.subTest(line, c=c, a=a):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_in_reads_the_fields_of_a_built_structure_where_no_item_is_there(self):
        # An evaluation error in a field of a structure that a line builds counts where the collection is empty or missing, as it does beside a missing side of `==`.
        model = (
            H2
            + "struct Row:\n    a: int\ndescribe Source:\n    host maybe: list[Row]?\nevent go(c: bool, den: int, rows: list[Row]) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        built = "(if c then r else Row(a: round(1 / den, 0)))"
        for line in (
            f"some(r in rows where missing maybe or {built} not in maybe)",
            f"some(r in rows where exists maybe and {built} in maybe)",
            f"some(r in rows where {built} in {{k in rows where k.a > 9}})",
        ):
            args = {"c": False, "den": 0, "rows": [{"a": 1}]}
            for given in (None, []):
                snap = self.attempt(args)
                snap["host"] = {"maybe": given}
                with self.subTest(line, maybe=given):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], "error", found)

    def test_in_reads_what_equality_reads_of_a_structure(self):
        # A host value, the state after the event, and a value that `with` builds on a missing base, each read only in a field of the structure that `in` compares.
        model = (
            H2
            + "struct Row:\n    a: int\ndescribe Source:\n    host num: int\nevent go(x: int, rows: list[Row], one: Row?) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        built = "(if x == 2 then r else Row(a: num))"
        for line, num, decision in (
            (f"some(r in rows where {built} in rows)", 1, "admitted"),
            (f"some(r in rows where {built} not in rows)", 1, "refused"),
            (f"some(r in rows where {built} in rows)", 2, "refused"),
        ):
            snap = self.attempt({"x": 1, "rows": [{"a": 1}]})
            snap["host"] = {"num": num}
            with self.subTest(line, num=num):
                listed, found = self.run_on(model.replace("@LINE@", line), snap)
                self.assertNotIn("cannot run yet", listed)
                self.assertEqual(found["decision"], decision, found)
        wrapped = (
            H2
            + "struct Row:\n    a: int\nstruct Wrap:\n    sub: Row?\nevent go(x: int, rows: list[Row], ws: list[Wrap], one: Wrap?) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        gone = "(if x == 2 then w else (one with (sub: Row(a: round(1 / (x - 1), 0))))).sub?"
        line = f"some(w in ws where some(r in rows where {gone} in rows))"
        snap = self.attempt({"x": 1, "rows": [{"a": 1}], "ws": [{"sub": {"a": 1}}]})
        listed, found = self.run_on(wrapped.replace("@LINE@", line), snap)
        self.assertNotIn("cannot run yet", listed)
        self.assertEqual(found["decision"], "error", found)
        step = (
            H2
            + "struct Row:\n    a: int\nentity Box:\n    id: int identity\n    total: int\nstate boxes: set[Box]\nevent go(x: int, rows: list[Row]) by staff:\n    requires:\n        exists before.boxes[1]  else bad\n    ensures:\n        after.boxes[1] == before.boxes[1] with (total: if some(r in rows where (if x == 2 then r else Row(a: after.boxes[1].total)) in rows) then 1 else 0)\n"
        )
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = Path(folder, "step.vard")
        path.write_text(step)
        snap = self.attempt({"x": 1, "rows": [{"a": 1}]})
        snap["state"] = {"boxes": {"1": {"total": 0}}}
        with self.assertRaisesRegex(Exception, "a model step gives none"):
            Steps(Schema(application.load(str(path)))).step(snap)

    def test_a_choice_compared_with_an_item_reads_what_a_structure_comparison_reads(
        self,
    ):
        # A struct that holds a set of records compares as a structure does, which Vard cannot run yet; a patch item beside a patch argument compares by the fields that each sets.
        model = (
            H2
            + "entity Tag:\n    id: int identity\nstate tags: set[Tag]\nstruct Sub:\n    a: int\n    refs: set[Tag]\nevent go(c: bool, ls: list[Sub], s: Sub) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        for line in (
            "some(l in ls where Sub(a: 1, refs: before.tags) == l)",
            "some(l in ls where (if c then l else s) == l)",
            "some(l in ls where (if c then l else Sub(a: 1, refs: before.tags)) == l)",
            "some(l in ls where (if c then l else s) in ls)",
        ):
            snap = self.attempt(
                {"c": False, "ls": [{"a": 1, "refs": [1]}], "s": {"a": 1, "refs": [1]}}
            )
            snap["state"] = {"tags": {"1": {}}}
            with self.subTest(line):
                listed, found = self.run_on(model.replace("@LINE@", line), snap)
                self.assertIn("a collection of records does not lower yet", listed)
                self.assertEqual(found["decision"], "error", found)
        patch = (
            H2
            + "struct Row:\n    a: int\ninput R: partial Row[a]\nevent go(c: bool, rows: list[R], s: R) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        for line in (
            "some(r in rows where r == s)",
            # `c` is false, so the choice takes the item.
            "some(r in rows where (if c then s else r) == s)",
        ):
            for given, decision in (({"a": 1}, "admitted"), ({}, "refused")):
                snap = self.attempt({"c": False, "rows": [{"a": 1}], "s": given})
                with self.subTest(line, given=given):
                    _, found = self.run_on(patch.replace("@LINE@", line), snap)
                    self.assertEqual(found["decision"], decision, found)

    def test_a_choice_between_an_item_and_a_structure_goes_where_a_structure_goes(self):
        # `with`, `??`, a definition, and an effect read the way that the condition takes; `with` on the item alone stays listed.
        model = (
            H2
            + "struct Row:\n    a: int\n    b: int = 0\nstruct Wrap:\n    sub: Row\nlet same(x: Wrap, y: Wrap) = x == y\ndescribe Sink:\n    action ping(w: Wrap)\n"
            + "event go(c: bool, rows: list[Row], s: Row) by staff:\n    requires:\n        @LINE@\n"
        )
        choice = "(if c then Wrap(sub: r) else Wrap(sub: s))"
        # The decision for c true and for c false: the item is Row(a: 1), and s is Row(a: 2, b: 3).
        for line, decisions in (
            (
                f"some(r in rows where ({choice} with (sub: s)).sub.a == 2)",
                ("admitted", "admitted"),
            ),
            (f"some(r in rows where {choice}.sub.b == 0)", ("admitted", "refused")),
            (
                f"some(r in rows where same({choice}, Wrap(sub: s)))",
                ("refused", "admitted"),
            ),
            (
                "some(r in rows where ((if c then Wrap(sub: r) else absent) ?? Wrap(sub: s)).sub.a == 1)",
                ("admitted", "refused"),
            ),
        ):
            for c, decision in zip((True, False), decisions):
                args = {"c": c, "rows": [{"a": 1}], "s": {"a": 2, "b": 3}}
                with self.subTest(line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line + "  else bad"), self.attempt(args)
                    )
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)
        # `with` on the struct that the choice gives, an item in one way (tests/test_item_with.py).
        line = f"some(r in rows where ({choice}.sub with (b: 7)).a == 1)  else bad"
        for c, decision in ((True, "admitted"), (False, "refused")):
            args = {"c": c, "rows": [{"a": 1}], "s": {"a": 2, "b": 3}}
            with self.subTest(line, c=c):
                listed, found = self.run_on(
                    model.replace("@LINE@", line), self.attempt(args)
                )
                self.assertNotIn("cannot run yet", listed)
                self.assertEqual(found["decision"], decision, found)
        effects = model.replace(
            "@LINE@",
            f"true  else bad\n    effects:\n        all r in rows:\n            ping{choice}",
        )
        for c, spelled in ((True, "Row(a: 1, b: 0)"), (False, "Row(a: 2, b: 3)")):
            snap = self.attempt({"c": c, "rows": [{"a": 1}], "s": {"a": 2, "b": 3}})
            snap.update(after={}, response={}, effects=[f"ping(Wrap(sub: {spelled}))"])
            with self.subTest("effect", c=c):
                _, found = self.run_on(effects, snap, "verify")
                self.assertEqual(found["result"], "conforms", found)

    def test_a_choice_between_an_item_and_a_stored_structure_reads_the_way_it_takes(
        self,
    ):
        model = (
            H2
            + "struct Line:\n    qty: int\n    b: int = 0\nentity Rec:\n    id: int identity\n    line: Line\nstate recs: set[Rec]\n"
            + "event go(c: bool, ls: list[Line]) by staff:\n    requires:\n        exists before.recs[1] and some(l in ls where @LINE@)  else bad\n"
        )
        choice = "(if c then l else before.recs[1].line)"
        # The item holds 2, and the stored struct 2 or 5.
        for line, decisions in (
            (f"{choice}.qty == 2", ("admitted", "admitted", "admitted", "refused")),
            (
                f"{choice} == before.recs[1].line",
                ("admitted", "refused", "admitted", "admitted"),
            ),
        ):
            for (c, q), decision in zip(
                ((True, 2), (True, 5), (False, 2), (False, 5)), decisions
            ):
                snap = self.attempt({"c": c, "ls": [{"qty": 2}]})
                snap["state"] = {"recs": {"1": {"line": {"qty": q}}}}
                with self.subTest(line, c=c, q=q):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_a_choice_of_an_item_after_the_event_and_an_argument_reads_no_record_below(
        self,
    ):
        owners = "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\n"
        rest = "entity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nstruct Wrap:\n    sub: Row\n"
        for mid, types in (
            ("leaf", "struct Leaf:\n    owner: Owner\nstruct Row:\n    leaf: Leaf\n"),
            (
                "dims",
                "entity E:\n    id: int identity\n    group dims:\n        owner: Owner\nstruct Row:\n    dims: E.dims\n",
            ),
        ):
            row = {mid: {"owner": 1}}
            model = H2 + owners + types + rest
            model += f"event go(c: bool, s: Row) by staff:\n    requires:\n        exists before.owners[1] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.bags[1] == before.bags[1]\n        exists after.bags[1] and some(r in after.bags[1].rs where (if c then Wrap(sub: r) else Wrap(sub: s)).sub.{mid}.owner.n == 5)\n"
            snap = self.attempt({"c": True, "s": row})
            snap.update(
                state={"owners": {"1": {"n": 4}}, "bags": {"1": {"rs": [row]}}},
                after={"owners": {"1": {"n": 5}}, "bags": {"1": {"rs": [row]}}},
                response={},
                effects=[],
            )
            with self.subTest(mid):
                listed, found = self.run_on(model, snap, "verify")
                # The item stands after the event and the argument before it, so the field that refers to a record has no one side.
                self.assertIn(
                    f"reading owner of a {'struct' if mid == 'leaf' else 'group'} does not lower yet",
                    listed,
                )
                self.assertEqual(found["result"], "error", found)

    def test_a_choice_of_an_item_after_the_event_and_an_argument_compares_the_identities(
        self,
    ):
        # `==` reads the identity that a field holds, without the record, so the item after the event and the argument compare whatever the owner holds on each side.
        owners = "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\n"
        rest = "struct Row:\n    a: int\n    owner: Owner\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nstruct Wrap:\n    sub: Row\n"
        row = {"a": 1, "owner": 1}
        for line in (
            "(if c then r else s) == s",
            "(if c then Wrap(sub: r) else Wrap(sub: s)) == Wrap(sub: s)",
        ):
            for owner, result in ((1, "conforms"), (2, "does not conform")):
                model = H2 + owners + rest
                model += f"event go(c: bool, s: Row) by staff:\n    requires:\n        exists before.owners[1] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.bags[1] == before.bags[1]\n        exists after.bags[1] and some(r in after.bags[1].rs where {line})\n"
                snap = self.attempt({"c": True, "s": {"a": 1, "owner": owner}})
                state = {
                    "owners": {"1": {"n": 4}, "2": {"n": 4}},
                    "bags": {"1": {"rs": [row]}},
                }
                after = {
                    "owners": {"1": {"n": 5}, "2": {"n": 4}},
                    "bags": {"1": {"rs": [row]}},
                }
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(line, owner=owner):
                    listed, found = self.run_on(model, snap, "verify")
                    self.assertNotIn("cannot run yet", listed)
                    expected = "conforms" if owner == 1 else "nonconforming"
                    self.assertEqual(found["result"], expected, found)

    def test_with_on_the_structure_of_a_choice_keeps_the_side_of_its_records(self):
        # `with` that sets no field that may hold a record keeps the records of its base, before the event, as the item does; one that sets such a field stays listed.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    a: int\n    owner: Owner\nstruct Wrap:\n    sub: Row\ninput P: partial Row[owner]\nevent go(c: bool, rows: list[Row], s: Row, p: P, u: Row) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        state = {"owners": {"1": {"n": 9}, "2": {"n": 5}}}
        for line in (
            "some(r in rows where (if c then r else (s with (a: 2))).owner.n == 5)",
            "some(r in rows where (if c then Wrap(sub: r) else Wrap(sub: s with (a: 2))).sub.owner.n == 5)",
        ):
            for c, decision in ((True, "refused"), (False, "admitted")):
                snap = self.attempt(
                    {
                        "c": c,
                        "rows": [{"a": 1, "owner": 1}],
                        "s": {"a": 1, "owner": 2},
                        "p": {"owner": 2},
                        "u": {"a": 1, "owner": 1},
                    }
                )
                snap["state"] = state
                with self.subTest(line, c=c):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)
        # `with` that sets a field that may hold a record, or takes a patch, takes the side of what it names: a record of a state its own, and an argument and an item of an argument before the event. The base `u` refers to owner 1, so a `with` that kept its owner would refuse.
        for line in (
            "some(r in rows where some(x in before.owners where (if c then r else (u with (owner: x))).owner.n == 5))",
            "some(r in rows where (if c then r else (r with (owner: s.owner))).owner.n == 5)",
            "some(r in rows where (if c then r else (u with (p))).owner.n == 5)",
        ):
            for c, decision in ((True, "refused"), (False, "admitted")):
                snap = self.attempt(
                    {
                        "c": c,
                        "rows": [{"a": 1, "owner": 1}],
                        "s": {"a": 1, "owner": 2},
                        "p": {"owner": 2},
                        "u": {"a": 1, "owner": 1},
                    }
                )
                snap["state"] = state
                with self.subTest(line, c=c):
                    listed, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_with_that_sets_a_record_in_a_choice_reads_it_on_its_side(self):
        # The event raises n of each owner. An item of the list before the event, and `with` that sets its owner to a record of a state, read each owner on its own side; an item after the event beside `with` on an argument stands on two sides and stays listed.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    a: int\n    owner: Owner\nstruct Wrap:\n    sub: Row\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nevent go(c: bool, s: Row, w: Wrap) by staff:\n    requires:\n        exists before.owners[1] and exists before.owners[2] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.owners[2] == before.owners[2] with (n: 7)\n        after.bags == before.bags\n        exists after.bags[1] and exists before.bags[1] and (@LINE@)\n"
        )
        rows = [{"a": 1, "owner": 1}, {"a": 2, "owner": 2}]
        bags = {"1": {"rs": rows}}
        state = {"owners": {"1": {"n": 4}, "2": {"n": 6}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}, "2": {"n": 7}}, "bags": bags}
        lines = []
        for side in ("before", "after"):
            rs = f"{side}.bags[1].rs"
            lines += [
                (
                    f"not some(r in {rs} where some(x in {side}.owners where (if c then r else (r with (owner: x))).owner.n != (if c then r.owner.n else x.n)))",
                    "conforms",
                ),
                (
                    f"not some(r in {rs} where some(x in {side}.owners where (if c then Wrap(sub: r) else (Wrap(sub: r) with (sub: (r with (owner: x))))).sub.owner.n != (if c then r.owner.n else x.n)))",
                    "conforms",
                ),
            ]
        lines += [
            (
                "not some(r in before.bags[1].rs where (if c then r else (s with (owner: w.sub.owner))).owner.n != (if c then r.owner.n else before.owners[1].n))",
                "conforms",
            ),
            (
                "some(r in after.bags[1].rs where (if c then r else (s with (owner: w.sub.owner))).owner.n == 5)",
                "error",
            ),
        ]
        for line, result in lines:
            for c in (True, False):
                snap = self.attempt(
                    {
                        "c": c,
                        "s": {"a": 1, "owner": 2},
                        "w": {"sub": {"a": 3, "owner": 1}},
                    }
                )
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line), snap, "verify"
                    )
                    self.assertEqual(found["result"], result, found)
                    if result == "error":
                        self.assertIn(
                            "reading owner of a struct does not lower yet", listed
                        )
                    else:
                        self.assertNotIn("cannot run yet", listed)

    def test_with_that_sets_a_list_of_values_in_a_choice_keeps_the_side_of_the_item(
        self,
    ):
        # The event raises n of each owner. A list of numbers or of enum values, and an empty list or set, names no record, so `with` that sets one, also from an argument, reads each owner on the side of the item; a list that the line writes out with a record on the other side, and a base on the other side, stay listed. A read that gives no owner fails each line.
        model = (
            H2
            + "enum Tag:\n    red\n    blue\nentity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    a: int\n    owner: Owner\n    xs: list[int] = []\n    tags: list[Tag] = []\n    ys: set[int] = {}\n    os: list[Owner] = []\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nevent go(c: bool, s: Row) by staff:\n    requires:\n        exists before.owners[1] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.bags == before.bags\n        exists after.bags[1] and exists before.bags[1] and (@LINE@)\n"
        )
        rows = [{"a": 1, "owner": 1, "xs": [3], "tags": ["red"], "ys": [], "os": []}]
        bags = {"1": {"rs": rows}}
        state = {"owners": {"1": {"n": 4}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}}, "bags": bags}
        lines = []
        for side, n in (("before", 4), ("after", 5)):
            for sets in (
                "xs: [1]",
                "xs: r.xs + [2], a: 9",
                "tags: s.tags",
                "ys: {}",
                "os: []",
            ):
                lines.append(
                    (
                        f"not some(r in {side}.bags[1].rs where not ((if c then r else (r with ({sets}))).owner.n == {n}))",
                        "conforms",
                    )
                )
        lines += [
            (
                "some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with (os: [x]))).owner.n == 5))",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where (if c then r else (s with (xs: [1]))).owner.n == 5)",
                "error",
            ),
        ]
        for line, result in lines:
            for c in (True, False):
                snap = self.attempt(
                    {
                        "c": c,
                        "s": {
                            "a": 1,
                            "owner": 1,
                            "xs": [],
                            "tags": ["blue"],
                            "ys": [],
                            "os": [],
                        },
                    }
                )
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line), snap, "verify"
                    )
                    self.assertEqual(found["result"], result, found)
                    if result == "error":
                        self.assertIn(
                            "reading owner of a struct does not lower yet", listed
                        )
                    else:
                        self.assertNotIn("cannot run yet", listed)

    def test_with_that_writes_out_a_list_of_records_in_a_choice_keeps_the_side_of_the_item(
        self,
    ):
        # The event raises n of each owner. A list or a set that `with` writes out names the records of its items and of the structures among them, so where they stand on the side of the item the choice reads each owner there; a record on the other side stays listed. A line reads no record of such a list itself (`count(r.os)` stays listed).
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Link:\n    o: Owner\nstruct Row:\n    owner: Owner\n    os: list[Owner] = []\n    ls: list[Link] = []\n    oset: set[Owner] = {}\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nevent go(c: bool, link: Link) by staff:\n    requires:\n        exists before.owners[1] and exists before.owners[2] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.owners[2] == before.owners[2] with (n: 7)\n        after.bags == before.bags\n        exists after.bags[1] and exists before.bags[1] and (@LINE@)\n"
        )
        rows = [{"owner": 1, "os": [1], "oset": [1], "ls": []}]
        bags = {"1": {"rs": rows}}
        state = {"owners": {"1": {"n": 4}, "2": {"n": 6}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}, "2": {"n": 7}}, "bags": bags}
        lines = []
        for side, n in (("before", 4), ("after", 5)):
            rs = f"{side}.bags[1].rs"
            each = f"some(x in {side}.owners where x.id == 2)"
            lines += [
                (
                    f"{each} and not some(r in {rs} where some(x in {side}.owners where x.id == 2 and not ((if c then r else (r with (os: [x]))).owner.n == {n})))",
                    "conforms",
                ),
                (
                    f"{each} and not some(r in {rs} where some(x in {side}.owners where x.id == 2 and not ((if c then r else (r with (os: [x, r.owner]))).owner.n == {n})))",
                    "conforms",
                ),
                (
                    f"{each} and not some(r in {rs} where some(x in {side}.owners where x.id == 2 and not ((if c then r else (r with (oset: {{x}}))).owner.n == {n})))",
                    "conforms",
                ),
            ]
        lines += [
            (
                "not some(r in before.bags[1].rs where not ((if c then r else (r with (ls: [link]))).owner.n == 4))",
                "conforms",
            ),
            (
                "some(r in after.bags[1].rs where (if c then r else (r with (ls: [link]))).owner.n == 5)",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with (os: [x]))).owner.n == 5))",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with (os: [x, r.owner]))).owner.n == 5))",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with (oset: {x}))).owner.n == 5))",
                "error",
            ),
        ]
        for line, result in lines:
            for c in (True, False):
                snap = self.attempt({"c": c, "link": {"o": 2}})
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line), snap, "verify"
                    )
                    self.assertEqual(found["result"], result, found)
                    if result == "error":
                        self.assertIn(
                            "reading owner of a struct does not lower yet", listed
                        )
                    else:
                        self.assertNotIn("cannot run yet", listed)

    def test_with_that_sets_a_built_structure_in_a_choice_keeps_the_side_of_the_item(
        self,
    ):
        # The event raises n of each owner, and each branch of the choice gives another owner, so a read on the wrong side, or of the wrong value, gives the wrong number. A field group that another item gives, a structure that a constructor builds, and the default of a field that the constructor leaves out, or gives a value that may be missing, name their records, so where they stand on the side of the item the choice reads each owner there; a record on the other side stays listed.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Link:\n    o: Owner\nstruct Pin:\n    o: Owner = owners[1]\nstruct Row:\n    owner: Owner\n    opt: Owner?\n    link: Link\n    pin: Pin\n    group meta:\n        v: int\n        w: Owner\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nevent go(c: bool) by staff:\n    requires:\n        exists before.owners[1] and exists before.owners[2] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.owners[2] == before.owners[2] with (n: 7)\n        after.bags == before.bags\n        exists after.bags[1] and exists before.bags[1] and (@LINE@)\n"
        )
        rows = [
            {"owner": 1, "link": {"o": 1}, "pin": {"o": 2}, "v": 1, "w": 1},
            {"owner": 2, "link": {"o": 2}, "pin": {"o": 2}, "v": 2, "w": 2},
        ]
        bags = {"1": {"rs": rows}}
        state = {"owners": {"1": {"n": 4}, "2": {"n": 6}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}, "2": {"n": 7}}, "bags": bags}
        lines = []
        for side, one, two in (("before", 4, 6), ("after", 5, 7)):
            rs = f"{side}.bags[1].rs"
            pairs = f"some(r in {rs} where r.owner.id == 1) and not some(r in {rs} where r.owner.id == 1 and some(q in {rs} where q.owner.id == 2 and not"
            lines += [
                (
                    f"{pairs} ((if c then r else (r with (meta: q.meta))).owner.n == {one})))",
                    "conforms",
                ),
                (
                    f"{pairs} ((if c then r else (r with (meta: q.meta))).meta.w.n == (if c then {one} else {two}))))",
                    "conforms",
                ),
                (
                    f"{pairs} ((if c then r else (r with (link: Link(o: q.owner)))).link.o.n == (if c then {one} else {two}))))",
                    "conforms",
                ),
            ]
        lines += [
            (
                "some(r in before.bags[1].rs where r.owner.id == 1) and not some(r in before.bags[1].rs where r.owner.id == 1 and not ((if c then r else (r with (pin: Pin()))).pin.o.n == (if c then 6 else 4)))",
                "conforms",
            ),
            (
                "some(r in before.bags[1].rs where r.owner.id == 1) and not some(r in before.bags[1].rs where r.owner.id == 1 and not ((if c then r else (r with (pin: Pin(o: r.opt)))).pin.o.n == (if c then 6 else 4)))",
                "conforms",
            ),
            (
                "some(r in after.bags[1].rs where (if c then r else (r with (pin: Pin()))).pin.o.n == 5)",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where (if c then r else (r with (pin: Pin(o: r.opt)))).pin.o.n == 5)",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where some(q in before.bags[1].rs where (if c then r else (r with (meta: q.meta))).owner.n == 5))",
                "error",
            ),
            (
                "some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with (link: Link(o: x)))).owner.n == 5))",
                "error",
            ),
        ]
        for line, result in lines:
            for c in (True, False):
                snap = self.attempt({"c": c})
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line), snap, "verify"
                    )
                    self.assertEqual(found["result"], result, found)
                    if result == "error":
                        self.assertRegex(
                            listed, r"reading \w+ of a struct does not lower yet"
                        )
                    else:
                        self.assertNotIn("cannot run yet", listed)

    def test_with_that_sets_a_held_list_of_structures_in_a_choice_keeps_the_side_of_the_item(
        self,
    ):
        # The event raises n of each owner. A list or a set of structures that an item, a record, or an argument holds names its records on the side of what holds it, so where it stands on the side of the item the choice reads each owner there, the owner of the item and that of each link, and each link names the owner that the value gives, not the item's own; one on the other side, one that a host value holds, and the default that a patch that leaves the field out gives, also to a field of a structure that the line builds, which names a record before the event, stay listed beside an item after it; a value that `??` or the condition of `if` keeps there gives no default.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Link:\n    o: Owner = owners[1]\nstruct Sub:\n    links: list[Link] = [Link()]\nstruct Row:\n    d1: Owner = owners[1]\n    sub: Sub\n    owner: Owner\n    lks: list[Link] = []\n    lset: set[Link] = {}\n    links: list[Link] = [Link()]\n    group meta:\n        w: int = 0\n        ml: list[Link] = []\ninput Edit: partial Row[links, d1]\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\n    ks: list[Link] = []\n    edits: list[Edit] = []\nstate bags: set[Bag]\nhost hk: list[Link]\nevent go(c: bool, d: bool, ls: list[Link]) by staff:\n    requires:\n        exists before.owners[1] and exists before.owners[2] and exists before.owners[3] and exists before.bags[1] else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.owners[2] == before.owners[2] with (n: 7)\n        after.owners[3] == before.owners[3] with (n: 9)\n        after.bags == before.bags\n        exists after.bags[1] and (@LINE@)\n"
        )
        # Each list of a row names the row's own owner; the bag, the argument, and the patch that sets the field name owner 3.
        rows = [
            {
                "owner": o,
                "lks": [{"o": o}],
                "lset": [{"o": o}],
                "links": [{"o": o}],
                "d1": o,
                "sub": {"links": [{"o": o}]},
                "w": 0,
                "ml": [{"o": o}],
            }
            for o in (1, 2)
        ]
        edits = [{}, {"links": [{"o": 3}]}]
        bags = {"1": {"rs": rows, "ks": [{"o": 3}], "edits": edits}}
        state = {"owners": {"1": {"n": 4}, "2": {"n": 6}, "3": {"n": 8}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}, "2": {"n": 7}, "3": {"n": 9}}, "bags": bags}

        def line(side: str, value: str, field: str, named: str, also: str = "") -> str:
            # Each link names the owner `named` gives, read on the side of the item.
            rs = f"{side}.bags[1].rs"
            choice = f"(if c then r else (r with ({value})))"
            each = f"some(o in {side}.owners where o.id == k.o.id and o.n == k.o.n)"
            return f"some(r in {rs}) and not some(r in {rs} where some(q in {rs} where some(p in {side}.bags[1].edits where not ({choice}.owner.n == r.owner.n and some(k in {choice}.{field}{also}) and not some(k in {choice}.{field} where not ((k.o.id == (if c then r.owner.id else {named}) or {'true' if also else 'false'}) and {each}))))))"

        held = (
            ("lks: r.lks", "lks", "r.owner.id", ""),
            ("lks: SIDE.bags[1].ks", "lks", "3", ""),
            (
                "lks: r.lks + SIDE.bags[1].ks",
                "lks",
                "0",
                " where k.o.id == (if c then r.owner.id else 3)",
            ),
            (
                "lks: if d then r.lks else SIDE.bags[1].ks",
                "lks",
                "(if d then r.owner.id else 3)",
                "",
            ),
            ("lks: {k in SIDE.bags[1].ks where k.o.id == 3}", "lks", "3", ""),
            ("lks: q.meta.ml", "lks", "q.owner.id", ""),
            ("lset: r.lset", "lset", "r.owner.id", ""),
            ("lset: set(r.lks)", "lset", "r.owner.id", ""),
            ("meta: q.meta", "meta.ml", "q.owner.id", ""),
        )
        lines = []
        for side in ("before", "after"):
            for value, field, named, also in held:
                lines.append(
                    (
                        line(side, value.replace("SIDE", side), field, named, also),
                        "conforms",
                    )
                )
        # An argument and a host value stand before the event, and so does the default of a field that a patch leaves out.
        for value, field, named in (
            ("lks: ls", "lks", "3"),
            ("lks: hk", "lks", "3"),
            ("lset: set(hk)", "lset", "3"),
            ("lks: hk + ls", "lks", "3"),
            ("lset: set(ls)", "lset", "3"),
            ("lks: {k in ls where true}", "lks", "3"),
            ("links: p.links", "links", "(if exists p.links then 3 else 1)"),
            (
                "sub: Sub(links: p.links)",
                "sub.links",
                "(if exists p.links then 3 else 1)",
            ),
        ):
            lines.append((line("before", value, field, named), "conforms"))
        for side, value in (
            ("after", "lks: ls"),
            ("after", "lks: before.bags[1].ks"),
            ("after", "lks: r.lks + before.bags[1].ks"),
            ("after", "lks: if d then r.lks else ls"),
            ("after", "lset: set(ls)"),
            ("after", "lks: hk"),
            ("after", "lks: r.lks + hk"),
        ):
            lines.append(
                (
                    f"some(r in {side}.bags[1].rs where (if c then r else (r with ({value}))).owner.n == 5)",
                    "owner",
                )
            )
        lines.append(
            (
                "some(r in after.bags[1].rs where some(q in before.bags[1].rs where (if c then r else (r with (meta: q.meta))).owner.n == 5))",
                "owner",
            )
        )
        for value, field in (
            ("links: p.links", "links"),
            ("sub: Sub(links: p.links)", "sub.links"),
        ):
            lines.append(
                (
                    f"some(r in after.bags[1].rs where some(p in after.bags[1].edits where some(k in (if c then r else (r with ({value}))).{field} where k.o.n == 5)))",
                    "o",
                )
            )
        # A value that is there wherever the line reads it, though it reads a field of a patch in a way that `??` or the condition of `if` passes over, gives the field no default.
        for value, d1 in (
            ("p.d1 ?? q.owner", "q.owner.n"),
            ("if exists p.d1 then q.owner else r.owner", "r.owner.n"),
        ):
            choice = f"(if c then r else (r with (d1: {value})))"
            lines.append(
                (
                    f"some(r in after.bags[1].rs) and not some(r in after.bags[1].rs where some(q in after.bags[1].rs where some(p in after.bags[1].edits where not ({choice}.owner.n == r.owner.n and {choice}.d1.n == (if c then r.d1.n else {d1})))))",
                    "conforms",
                )
            )
        for text, result in lines:
            for c in (True, False):
                for d in (True, False):
                    snap = self.attempt({"c": c, "d": d, "ls": [{"o": 3}]})
                    snap.update(state=state, after=after, response={}, effects=[])
                    snap["host"] = {"hk": [{"o": 3}]}
                    with self.subTest(text, c=c, d=d):
                        listed, found = self.run_on(
                            model.replace("@LINE@", text), snap, "verify"
                        )
                        if result == "conforms":
                            self.assertEqual(found["result"], result, found)
                            self.assertNotIn("cannot run yet", listed)
                        else:
                            self.assertEqual(found["result"], "error", found)
                            self.assertIn(
                                f"reading {result} of a struct does not lower yet",
                                listed,
                            )

    def test_a_host_value_names_its_records_on_the_side_of_the_state_that_the_line_reads(
        self,
    ):
        # The event raises the n of owner 1 from 4 to 5; the invariant holds on the state before the event and breaks on the state after it.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstruct Link:\n    o: Owner\nhost hk: list[Link]\nhost hl: Link\nhost hn: list[list[Link]]\nhost ho: Owner\nhost hb: Bag\nentity Bag:\n    id: int identity\n    ls: list[Link] = []\n    o: Owner\nstate bags: set[Bag]\nstate owners: set[Owner]\n    invariant:\n        @LINE@\nevent go(c: bool) by staff:\n    requires:\n        exists before.owners[1] and exists before.bags[1] and (@REQ@) else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.bags[1] == before.bags[1] with (ls: [])\n"
        )
        host = {"hk": [{"o": 1}], "hl": {"o": 1}, "hn": [[{"o": 1}]], "ho": 1, "hb": 1}
        bags = {"1": {"ls": [{"o": 1}], "o": 1}}
        state = {"owners": {"1": {"n": 4}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}}, "bags": {"1": {"ls": [], "o": 1}}}
        for line, result in (
            ("hl.o.n == 4", "nonconforming"),
            ("some(l in hk where l.o.n == 4)", "nonconforming"),
            ("some(xs in hn where some(l in xs where l.o.n == 4))", "nonconforming"),
            ("ho.n == 4", "nonconforming"),
            ("hb.o.n == 4", "nonconforming"),
            ("some(l in hb.ls where l.o.n == 4)", "nonconforming"),
            # The event empties the list of the bag, so only a read after the event breaks these.
            ("some(l in hb.ls where l.o.n >= 4)", "nonconforming"),
            (
                "some(l in (if true then hb else hb).ls where l.o.n >= 4)",
                "nonconforming",
            ),
            ("(if true then ho else ho).n == 4", "nonconforming"),
            ("ho.n >= 4 and hb.o.n >= 4", "conforms"),
            ("hl.o.n >= 4", "conforms"),
            ("some(l in hk where l.o.n >= 4)", "conforms"),
        ):
            for c in (True, False):
                snap = self.attempt({"c": c})
                snap.update(
                    state=state, after=after, host=host, response={}, effects=[]
                )
                text = model.replace("@LINE@", line).replace("@REQ@", "true")
                with self.subTest(line, c=c):
                    listed, found = self.run_on(text, snap, "verify")
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["result"], result, found)
        # A list written without an item gives no item, so the items of a choice or a join with it stand where those of the host value do.
        for source in ("hn", "hn + []", "(if c then [] else hn)", "[] + hn"):
            for n, decision in ((4, "admitted"), (5, "refused")):
                snap = self.attempt({"c": False})
                snap.update(state={"owners": {"1": {"n": n}}, "bags": bags}, host=host)
                req = f"some(xs in {source} where some(l in xs where l.o.n == 4))"
                text = model.replace("@LINE@", "true").replace("@REQ@", req)
                with self.subTest(source, n=n):
                    listed, found = self.run_on(text, snap, "decide")
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_with_that_joins_or_chooses_written_lists_in_a_choice_keeps_the_side_of_the_item(
        self,
    ):
        # The event raises n of each owner. A join or a choice of lists that the line writes out, a set of such a list, and the records of a state that a filter keeps name the records of their items, and a field that `with` states `absent` or gives a value that may be missing names the record of its default, so where they stand on the side of the item the choice reads each owner there; a record on the other side stays listed.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    owner: Owner\n    d1: Owner = owners[1]\n    opt: Owner?\n    os: list[Owner] = []\n    oset: set[Owner] = {}\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\nevent go(c: bool, d: bool) by staff:\n    requires:\n        exists before.owners[1] and exists before.owners[2] and exists before.bags[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        after.owners[2] == before.owners[2] with (n: 7)\n        after.bags == before.bags\n        exists after.bags[1] and exists before.bags[1] and (@LINE@)\n"
        )
        rows = [{"owner": 1, "d1": 2, "os": [1], "oset": [1]}]
        bags = {"1": {"rs": rows}}
        state = {"owners": {"1": {"n": 4}, "2": {"n": 6}}, "bags": bags}
        after = {"owners": {"1": {"n": 5}, "2": {"n": 7}}, "bags": bags}
        values = (
            "if d then [x] else []",
            "[x] + [r.owner]",
            "if d then [x] + [] else [r.owner]",
            "if d then {x} else {}",
            "{o in SIDE.owners where o.id == 2}",
            "set([x])",
        )
        lines = []
        for side, n in (("before", 4), ("after", 5)):
            rs = f"{side}.bags[1].rs"
            each = f"some(x in {side}.owners where x.id == 2)"
            for value in values:
                field = "oset" if "{" in value or "set(" in value else "os"
                value = value.replace("SIDE", side)
                lines.append(
                    (
                        f"{each} and some(r in {rs}) and not some(r in {rs} where some(x in {side}.owners where x.id == 2 and not ((if c then r else (r with ({field}: {value}))).owner.n == {n})))",
                        "conforms",
                    )
                )
        for value in ("absent", "r.opt"):
            lines += [
                (
                    f"some(r in before.bags[1].rs) and not some(r in before.bags[1].rs where not ((if c then r else (r with (d1: {value}))).d1.n == (if c then 6 else 4)))",
                    "conforms",
                ),
                (
                    f"some(r in after.bags[1].rs where (if c then r else (r with (d1: {value}))).owner.n == 5)",
                    "error",
                ),
            ]
        for value in values:
            field = "oset" if "{" in value or "set(" in value else "os"
            value = value.replace("SIDE", "before")
            lines.append(
                (
                    f"some(r in after.bags[1].rs where some(x in before.owners where (if c then r else (r with ({field}: {value}))).owner.n == 5))",
                    "error",
                )
            )
        for line, result in lines:
            for c in (True, False):
                for d in (True, False):
                    snap = self.attempt({"c": c, "d": d})
                    snap.update(state=state, after=after, response={}, effects=[])
                    with self.subTest(line, c=c, d=d):
                        listed, found = self.run_on(
                            model.replace("@LINE@", line), snap, "verify"
                        )
                        self.assertEqual(found["result"], result, found)
                        if result == "error":
                            self.assertIn(
                                "reading owner of a struct does not lower yet", listed
                            )
                        else:
                            self.assertNotIn("cannot run yet", listed)

    def test_a_value_with_a_list_of_records_equals_the_item_that_holds_the_same(self):
        # A list of records inside an item is the identities of its records, as a snapshot writes them, so a value that `with` builds with the same records equals the item.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    owner: Owner\n    os: list[Owner]\n    oset: set[Owner]\nevent go(c: bool, rows: list[Row]) by staff:\n    requires:\n        some(r in rows where @LINE@) else bad\n"
        )
        cases = [
            ("r in [r with (os: [r.owner])]", "admitted"),
            ("count({r, r with (os: [r.owner])}) == 1", "admitted"),
            ("count({r, r with (os: [r.owner])}) == 2", "refused"),
            ("r in [r with (oset: {r.owner})]", "admitted"),
            ("r in [r with (os: [])]", "refused"),
            ("r in [if c then r else (r with (os: [r.owner]))]", "admitted"),
        ]
        for line, decision in cases:
            for c in (True, False):
                snap = self.attempt(
                    {"c": c, "rows": [{"owner": 1, "os": [1], "oset": [1]}]}
                )
                snap["state"] = {"owners": {"1": {"n": 4}}}
                with self.subTest(line, c=c):
                    _, found = self.run_on(model.replace("@LINE@", line), snap)
                    self.assertEqual(found["decision"], decision, found)

    def test_a_record_that_with_sets_in_a_choice_stands_on_the_side_of_the_item(self):
        # The list of the record that `with` sets is read where the record stands: a record before the event beside an item after it stays listed, as the rows of `x` would otherwise be read after the event.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\n    rows: list[Row] = []\nstate owners: set[Owner]\nstruct Row:\n    owner: Owner\nevent go(c: bool) by staff:\n    requires:\n        exists before.owners[1]  else bad\n    ensures:\n        after.owners[1] == before.owners[1] with (n: 5)\n        exists SIDE.owners[1] and some(r in SIDE.owners[1].rows where some(x in before.owners where some(z in (if c then r else (r with (owner: x))).owner.rows where z.owner.n == 4)))\n"
        )
        state = {"owners": {"1": {"n": 4, "rows": [{"owner": 1}]}}}
        after = {"owners": {"1": {"n": 5, "rows": [{"owner": 1}]}}}
        for side, result in (("before", "conforms"), ("after", "error")):
            for c in (True, False):
                snap = self.attempt({"c": c})
                snap.update(state=state, after=after, response={}, effects=[])
                with self.subTest(side=side, c=c):
                    listed, found = self.run_on(
                        model.replace("SIDE", side), snap, "verify"
                    )
                    self.assertEqual(found["result"], result, found)
                    if result == "error":
                        self.assertIn(
                            "reading owner of a struct does not lower yet", listed
                        )

    def test_with_that_takes_a_field_group_in_a_choice(self):
        # A field group of an argument stands before the event, as the item does, and so does one that another item of the argument gives.
        model = (
            H2
            + "entity Owner:\n    id: int identity\n    n: int\nstate owners: set[Owner]\nstruct Row:\n    owner: Owner\n    group meta:\n        v: int\nevent go(c: bool, rows: list[Row], q: Row) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        args = {"c": False, "rows": [{"owner": 1, "v": 1}], "q": {"owner": 2, "v": 2}}
        snap = self.attempt(args)
        snap["state"] = {"owners": {"1": {"n": 4}, "2": {"n": 6}}}
        for n, decision in ((4, "admitted"), (6, "refused")):
            line = f"some(r in rows where (if c then r else (r with (meta: q.meta))).owner.n == {n})"
            with self.subTest(n=n):
                listed, found = self.run_on(model.replace("@LINE@", line), snap)
                self.assertNotIn("cannot run yet", listed)
                self.assertEqual(found["decision"], decision, found)
        line = "some(r in rows where some(r2 in rows where (if c then r else (r with (meta: r2.meta))).owner.n == 4))"
        listed, found = self.run_on(model.replace("@LINE@", line), snap)
        self.assertNotIn("cannot run yet", listed)
        self.assertEqual(found["decision"], "admitted", found)

    def test_a_field_group_of_a_response_item_in_a_choice_is_listed(self):
        model = (
            H2
            + "struct Inner:\n    a: int\n    group dims:\n        xs: list[int] = []\nstruct Outer:\n    inner: Inner\nevent go(s: Inner) by staff:\n    returns:\n        rows: list[Inner]\n    requires:\n        true  else bad\n    ensures:\n        @LINE@\n"
        )
        choice = "(if true then Outer(inner: r) else Outer(inner: s)).inner.dims"
        snap = self.attempt({"s": {"a": 1, "xs": [2]}})
        snap.update(after={}, response={"rows": [{"a": 1, "xs": [2]}]}, effects=[])
        for line in (
            f"some(r in rows where count({choice}.xs) == 1)",
            f"some(r in rows where {choice} == (s with (a: 1)).dims)",
        ):
            with self.subTest(line):
                listed, found = self.run_on(
                    model.replace("@LINE@", line), snap, "verify"
                )
                self.assertIn("reading xs of this value does not lower yet", listed)
                self.assertEqual(found["result"], "error", found)

    def test_a_response_item_in_a_choice_of_constructors_is_listed(self):
        model = (
            H2
            + "struct Inner:\n    a: int\n    xs: list[int] = []\nstruct Outer:\n    inner: Inner\nevent go(s: Inner) by staff:\n    returns:\n        rows: list[Inner]\n    requires:\n        true  else bad\n    ensures:\n        @LINE@\n"
        )
        choice = "(if true then Outer(inner: r) else Outer(inner: s))"
        snap = self.attempt({"s": {"a": 1, "xs": [2]}})
        snap.update(after={}, response={"rows": [{"a": 1, "xs": [2]}]}, effects=[])
        for line in (
            f"some(r in rows where {choice} == Outer(inner: s))",
            f"some(r in rows where count({choice}.inner.xs) == 1)",
        ):
            with self.subTest(line):
                listed, found = self.run_on(
                    model.replace("@LINE@", line), snap, "verify"
                )
                self.assertIn("reading xs of this value does not lower yet", listed)
                self.assertEqual(found["result"], "error", found)

    def test_a_required_member_of_a_field_group_in_a_choice_needs_a_value(self):
        entity = "entity E:\n    id: int identity\n    group dims:\n        x: int\n        y: int = 3\n"
        for types, params, line, args in (
            (
                "struct Inner:\n    group dims:\n        x: int\n        y: int = 3\nstruct Outer:\n    i: Inner\n",
                "s: Inner",
                "(if c then Outer(i: Inner(dims: Inner.dims())) else Outer(i: s)).i.x == 2",
                {"s": {"x": 2}},
            ),
            (
                entity + "struct W:\n    dims: E.dims\nstruct Outer:\n    w: W\n",
                "w: W",
                "(if c then Outer(w: W(dims: E.dims())) else Outer(w: w)).w.dims.x == 2",
                {"w": {"dims": {"x": 2}}},
            ),
            (
                entity + "struct W:\n    group g:\n        dims: E.dims\n",
                "w: W",
                "(if c then W(g: W.g(dims: E.dims())) else W(dims: w.dims)).dims.x == 2",
                {"w": {"dims": {"x": 2}}},
            ),
        ):
            model = (
                H2
                + types
                + f"event go(c: bool, {params}) by staff:\n    requires:\n        not ({line})  else bad\n"
            )
            with self.subTest(line):
                listed, found = self.run_on(model, self.attempt({"c": True, **args}))
                self.assertIn("gives the required field x no value", listed)
                self.assertEqual(found["decision"], "error", found)

    def test_a_field_group_field_is_no_field_of_the_struct_that_holds_it(self):
        # Wrap declares an optional field w beside the field group whose member is w: the member is there where Wrap leaves its own w out.
        for wrap in ("    w: int?\n", "    k: int?\n"):
            model = (
                H2
                + f"struct Inner:\n    a: int\nentity E:\n    id: int identity\n    group dims:\n        w: Inner\nstruct Wrap:\n{wrap}    dims: E.dims\n"
            )
            model += "event go(c: bool, u: Wrap, v: Wrap) by staff:\n    requires:\n        (if c then Wrap(dims: u.dims) else Wrap(dims: v.dims)).dims.w == Inner(a: 2)  else bad\n"
            for a, decision in ((2, "admitted"), (3, "refused")):
                args = {
                    "c": True,
                    "u": {"dims": {"w": {"a": a}}},
                    "v": {"dims": {"w": {"a": 2}}},
                }
                with self.subTest(wrap=wrap, a=a):
                    listed, found = self.run_on(model, self.attempt(args))
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_exists_of_a_list_field_of_a_nested_built_struct(self):
        model = (
            H2
            + "struct Inner:\n    a: int\n    xs: list[int] = []\n    ys: set[int] = {}\nstruct Outer:\n    n: int\n    inner: Inner\nevent go(c: bool) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        for line, decision in (
            ("exists Outer(n: 1, inner: Inner(a: 1)).inner.xs", "admitted"),
            ("exists Outer(n: 1, inner: Inner(a: 1)).inner.ys", "admitted"),
            (
                "missing (if c then Outer(n: 1, inner: Inner(a: 1)) else Outer(n: 2, inner: Inner(a: 2, xs: []))).inner.xs",
                "refused",
            ),
        ):
            with self.subTest(line):
                listed, found = self.run_on(
                    model.replace("@LINE@", line), self.attempt({"c": True})
                )
                self.assertNotIn("cannot run yet", listed)
                self.assertEqual(found["decision"], decision, found)
        line = "exists Outer(n: 1, inner: Inner(a: 1, xs: [1])).inner.xs"
        listed, _ = self.run_on(
            model.replace("@LINE@", line), self.attempt({"c": True})
        )
        self.assertIn("reading the list xs does not lower yet", listed)


class AfterRoundThree(ProjectCase):
    """The regressions that a review found in the check of a choice between an item and a structure: the check builds no field that no line reads, and a way that gives a field no value gives it neither an item nor a structure."""

    run_on = AfterReview.run_on
    attempt = AfterReview.attempt

    def test_the_check_of_a_choice_reads_no_field_that_no_line_reads(self):
        outer = (
            "struct Inner:\n    a: int\nstruct Outer:\n    n: int\n    inner: Inner\n"
        )
        leaf = "struct Leaf:\n    x: int\nstruct Inner:\n    leaf: Leaf\nstruct Outer:\n    n: int\n    inner: Inner\n"
        line = (
            "(if c then Outer(n: 1, inner: @INNER@) else Outer(n: 2, inner: s)).n == 1"
        )
        for types, host, inner, s in (
            (outer, "host h: Inner", "h", {"a": 1}),
            (outer, "host word: int", "if word == 1 then s else s", {"a": 1}),
            (leaf, "host badh: Inner", "badh", {"leaf": {"x": 1}}),
        ):
            model = (
                H2
                + types
                + f"describe Ext:\n    {host}\nevent go(c: bool, s: Inner) by staff:\n    requires:\n        {line.replace('@INNER@', inner)}  else bad\n"
            )
            for c, decision in ((True, "admitted"), (False, "refused")):
                with self.subTest(host=host, c=c):
                    listed, found = self.run_on(model, self.attempt({"c": c, "s": s}))
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_a_field_that_one_way_leaves_without_a_value_holds_the_item_of_the_other(
        self,
    ):
        model = (
            H2
            + "struct Row:\n    a: int\nstruct Wrap:\n    k: int = 0\n    sub: Row?\nevent go(c: bool, rows: list[Row]) by staff:\n    requires:\n        @LINE@  else bad\n"
        )
        for none in ("Wrap(k: 2)", "Wrap(k: 2, sub: absent)"):
            choice = f"(if c then Wrap(k: 1, sub: r) else {none})"
            for line, c, decision in (
                (f"some(r in rows where exists {choice}.sub)", True, "admitted"),
                (f"some(r in rows where exists {choice}.sub)", False, "refused"),
                (f"some(r in rows where missing {choice}.sub)", False, "admitted"),
                (f"some(r in rows where {choice}.k == 1)", True, "admitted"),
                (f"some(r in rows where {choice}.k == 1)", False, "refused"),
                (f"some(r in rows where ({choice}.sub.a ?? 0) == 1)", True, "admitted"),
                (f"some(r in rows where ({choice}.sub.a ?? 0) == 1)", False, "refused"),
                (
                    f"some(r in rows where ({choice}.sub.a ?? 0) == 0)",
                    False,
                    "admitted",
                ),
            ):
                with self.subTest(line=line, c=c):
                    listed, found = self.run_on(
                        model.replace("@LINE@", line),
                        self.attempt({"c": c, "rows": [{"a": 1}]}),
                    )
                    self.assertNotIn("cannot run yet", listed)
                    self.assertEqual(found["decision"], decision, found)

    def test_an_invariant_of_a_loaded_state_reads_such_a_choice(self):
        model = (
            H2
            + "struct Row:\n    a: int\nentity Bag:\n    id: int identity\n    rs: list[Row] = []\nstate bags: set[Bag]\n    invariant:\n        all b in bags:\n            all r in b.rs:\n                exists (if r.a == 1 then Wrap(sub: r) else Wrap()).sub\nstruct Wrap:\n    k: int = 0\n    sub: Row?\nevent go() by staff:\n    requires:\n        true  else bad\n"
        )
        for a, decision in ((1, "admitted"), (2, "mismatch")):
            snap = {"state": {"bags": {"1": {"rs": [{"a": a}]}}}, "host": {}}
            files = {"m.vard": model, "s.json": json.dumps(snap)}
            with self.subTest(a=a):
                _, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertNotIn("cannot run yet", out + err)
                _, out, _ = self.run_in(
                    files, ".", "decide", "m.vard", "s.json", "--state", "--json"
                )
                self.assertEqual(json.loads(out)["decision"], decision, out)


if __name__ == "__main__":
    unittest.main()
