"""A constructor of an input, `T(x)` and `T(x, name: value)`: a complete input is missing where a field that it requires has no value, and a patch sets each field that `x` gives and each that the line names (§4.9, §5.2)."""

import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_project import ProjectCase

from vard import app_evaluator, application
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
    marks: list[int]
    group dims:
        depth: int = 0

state items: set[Item]

input ItemIn: Item[n, note, marks]
input ItemPatch: partial Item[n, note, tag, marks, depth]

event go(p: ItemPatch, q: ItemPatch) by staff:
    requires:
        exists before.items[1]  else denied
        @REQUIRES@  else bad
    ensures:
        after.items[1] == before.items[1] with (@WITH@)
"""
STATE = {"items": {"1": {"n": 1, "note": "a", "tag": "t", "marks": [1], "depth": 0}}}
ARGS = {"p": {"n": 2, "marks": [4]}, "q": {"absent": ["note"]}}
STORED = {"n": 1, "note": "a", "tag": "t", "marks": [1], "depth": 0}


def model(requires: str = "true", patch: str = "ItemPatch(p)") -> str:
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

    def check(self, cases) -> None:
        for line, args, admitted in cases:
            with self.subTest(line=line, args=args):
                code, said = self.decide(line, args)
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    # The line refuses the attempt, so it is decided.
                    self.assertIn("refused bad", said)

    def test_a_complete_input_is_missing_without_a_field_that_it_requires(self):
        r = "before.items[1]"
        self.check(
            (
                (f"exists ItemIn({r})", None, True),
                (f"exists ItemIn({r}) and ItemIn({r}).n == 1", None, True),
                ("exists ItemIn(p)", None, True),
                ("missing ItemIn(p)", None, False),
                # q sets neither the number nor the list that ItemIn requires.
                ("missing ItemIn(q)", None, True),
                ("missing ItemIn(p)", {"p": {"n": 2}}, True),
                ("exists ItemIn(q, n: 3, marks: [])", None, True),
                ("missing ItemIn(before.items[2])", None, True),
                ('(ItemIn(p).note ?? "z") == "z"', None, True),
                (f'(ItemIn(p, note: {r}.note).note ?? "z") == "a"', None, True),
                ("exists ItemIn(p) and count(ItemIn(p).marks) == 1", None, True),
            )
        )

    def test_a_patch_sets_what_its_value_gives_and_what_the_line_names(self):
        r = "before.items[1]"
        self.check(
            (
                (f"nonempty ItemPatch({r})", None, True),
                ("nonempty ItemPatch(q)", None, True),
                ("not nonempty ItemPatch(p, note: absent)", None, False),
                ("missing ItemPatch(before.items[2])", None, True),
                ("not nonempty ItemPatch(p)", {"p": {}}, True),
                ('nonempty ItemPatch(p, tag: "u")', {"p": {}}, True),
                ("ItemPatch(q) == q", None, True),
                ("ItemPatch(p) != p", None, False),
                ("ItemPatch(p, note: absent) != p", None, True),
                (
                    "ItemPatch(p, note: absent) == ItemPatch(n: 2, marks: [4], note: absent)",
                    None,
                    True,
                ),
                # A record gives each field of the patch, a note that it lacks as absent.
                (
                    f'ItemPatch({r} with (note: absent)) == ItemPatch(n: 1, note: absent, tag: "t", marks: [1], depth: 0)',
                    None,
                    True,
                ),
                ('(ItemPatch(p).note ?? "z") == "z"', None, True),
                ("(ItemPatch(p).n ?? 0) == 2", None, True),
                (f"not nonempty changed(ItemPatch({r}), {r})", None, True),
                ("(ItemPatch(depth: 3).depth ?? 0) == 3", None, True),
            )
        )

    def test_vard_check_lists_no_event(self):
        line = 'exists ItemIn(p) and nonempty ItemPatch(before.items[1], tag: "u")'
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

    def test_with_applies_the_patch_that_a_constructor_builds(self):
        cleared = {k: v for k, v in STORED.items() if k != "note"}
        for patch, after, conforms in (
            ("ItemPatch(p)", STORED | {"n": 2, "marks": [4]}, True),
            ("ItemPatch(p)", STORED | {"n": 2}, False),
            ("ItemPatch(p, note: absent)", cleared | {"n": 2, "marks": [4]}, True),
            (
                "ItemPatch(p, tag: absent, depth: 5)",
                STORED | {"n": 2, "marks": [4], "depth": 5},
                True,
            ),
            ("ItemPatch(before.items[1] with (note: absent))", cleared, True),
            ("ItemPatch(before.items[1] with (note: absent))", STORED, False),
        ):
            with self.subTest(patch=patch, after=after):
                code, said = self.verify(patch, after)
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_model_step_gives_the_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "root.vard")
            path.write_text(model(patch="ItemPatch(p, note: absent)"))
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        cleared = {k: v for k, v in STORED.items() if k != "note"}
        self.assertEqual(
            found.after, {"items": {"1": cleared | {"n": 2, "marks": [4]}}}
        )


def probe(
    declarations: str,
    requires: str,
    params: str = "",
    args: dict | None = None,
    state: dict | None = None,
    host: dict | None = None,
    ensures: str = "",
    after: dict | None = None,
) -> dict[str, str]:
    """A model of one event `go` with one line of `requires`, and its snapshots: `g.json` for `vard decide` and `v.json` for `vard verify`."""
    text = (
        "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n"
        f"    default deny: bad\n    events: go\n{declarations}\n"
        f"event go({params}) by staff:\n    requires:\n        {requires}  else bad\n"
    )
    if ensures:
        text += f"    ensures:\n        {ensures}\n"
    attempt = {"actor": "staff", "event": "go", "args": args or {}}
    snap = {"state": state or {}, "host": host or {}, "attempt": attempt}
    checked = snap | {
        "response": {},
        "after": snap["state"] if after is None else after,
    }
    return {
        "m.vard": text,
        "g.json": json.dumps(snap),
        "v.json": json.dumps(checked),
    }


COMPLETE = "struct R:\n    n: int\ninput P: partial R[n]\ninput Full: R[n]"
MARK = "entity Mark:\n    id: int identity\n    n: int\nstate marks: set[Mark]"


class Copies(ProjectCase):
    """A record x gives `T(x)` each field that T and x share, as `T(f: x.f)` names it: the line reads the field where it stands, the field takes its value as a field that the line names, and the input is missing where x is."""

    def vard(self, files: dict[str, str], *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", *argv)
        return code, out + err

    def test_a_record_gives_a_field_that_holds_no_value_as_absent(self):
        row = 'entity R:\n    id: int identity\n    tag: text? = "d"\nstate rs: set[R]\ninput P: partial R[tag]'
        state = {"rs": {"1": {}, "2": {"tag": "two"}}}
        for tag, conforms in (({"tag": "d"}, True), ({}, False)):
            with self.subTest(tag=tag):
                files = probe(
                    row,
                    "exists before.rs[1] and exists before.rs[2]",
                    state=state,
                    ensures="after.rs[2] == before.rs[2] with (P(before.rs[1]))",
                    after={"rs": {"1": {}, "2": tag}},
                )
                code, said = self.vard(files, "verify", "m.vard", "v.json")
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_vard_check_reads_each_field_that_a_record_gives_as_a_named_field(self):
        other = "entity B:\n    id: int identity\n    n: int\nstate bs: set[B]\ninput P: partial B[n]"
        for source, message in (
            ("n: text", "P.n is number, not text"),
            (
                "n: int?",
                "P.n is not optional and has no default, but `before.aa[1].n` may be missing",
            ),
        ):
            with self.subTest(source=source):
                declared = f"entity A:\n    id: int identity\n    {source}\nstate aa: set[A]\n{other}"
                files = probe(declared, "nonempty (P(before.aa[1]) ?? P(n: 1))")
                code, said = self.vard(files, "check", "m.vard")
                self.assertEqual(code, 1, said)
                self.assertIn(message, said)

    def test_whether_a_complete_input_is_there_reads_each_field_that_it_requires(self):
        host = COMPLETE + "\ndescribe Service:\n    host rate: int"
        files = probe(
            host, "exists Full(p, n: rate)", "p: P", {"p": {}}, host={"rate": 5}
        )
        code, said = self.vard(files, "decide", "m.vard", "g.json")
        self.assertEqual(code, 0, said)
        files = probe(
            COMPLETE + "\n" + MARK,
            "exists Full(p, n: if exists before.marks[k / 2] then 1 else 0)",
            "p: P, k: int",
            {"p": {}, "k": 0},
        )
        code, said = self.vard(files, "check", "m.vard")
        self.assertIn(
            "a number that may have decimal places as the key of an int does not lower yet",
            said,
        )
        listed = "struct R:\n    x: list[int]\ninput P: partial R[x]\ninput Full: R[x]"
        files = probe(listed, "exists Full(p, x: [2147483647 + 1])", "p: P", {"p": {}})
        code, said = self.vard(files, "decide", "m.vard", "g.json")
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error", said)

    def test_a_complete_input_that_is_there_has_each_field_that_it_requires(self):
        for line in ("exists Full(p) and Full(p).n == 3", "(Full(p).n ?? 7) == 3"):
            with self.subTest(line=line):
                files = probe(COMPLETE, line, "p: P", {"p": {"n": 3}})
                code, said = self.vard(files, "decide", "m.vard", "g.json")
                self.assertEqual(code, 0, said)

    def test_a_field_that_a_record_gives_is_read_where_the_line_stands(self):
        item = "entity A:\n    id: text identity\n    k: int\nstate aa: set[A]\nstruct B:\n    ref: A\ninput C: B[ref]"
        for k, admitted in ((9, True), (1, False)):
            with self.subTest(k=k):
                files = probe(
                    item,
                    "some(b in bs where (C(b).ref.k ?? 0) == 9)",
                    "bs: list[B]",
                    {"bs": [{"ref": "x"}]},
                    {"aa": {"x": {"k": k}}},
                )
                code, said = self.vard(files, "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)
        kid = "struct Kid:\n    n: int\nstruct B:\n    kid: Kid\ninput C: B[kid]"
        files = probe(
            kid,
            "some(b in bs where exists C(b))",
            "bs: list[B]",
            {"bs": [{"kid": {"n": 3}}]},
        )
        code, said = self.vard(files, "decide", "m.vard", "g.json")
        self.assertEqual(code, 0, said)
        ref = "entity A:\n    id: int identity\nstate aa: set[A]\nentity B:\n    id: int identity\n    ref: A\nstate bs: set[B]\ninput P: partial B[ref]\ndescribe Service:\n    host yes(a: A?): bool"
        files = probe(
            ref,
            "exists before.bs[1]",
            ensures="after.bs[1] == before.bs[1]\n        yes(P(after.bs[1]).ref)",
        )
        code, said = self.vard(files, "check", "m.vard")
        self.assertIn(
            "a record after the event as an argument of yes: the host gives yes for "
            "the records of the state before the event only",
            said,
        )

    def test_a_patch_that_does_not_set_a_list_gives_none(self):
        xs = "struct R:\n    xs: list[int]\n    n: int\ninput P: partial R[xs, n]\ninput N: partial R[n]"
        for line, admitted in (
            ("exists P(p).xs", False),
            ("missing P(p).xs", True),
            ("(P(p).xs ?? [4]) == [4]", True),
        ):
            with self.subTest(line=line):
                files = probe(xs, line, "p: N", {"p": {"n": 3}})
                code, said = self.vard(files, "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)

    def test_a_patch_of_a_record_that_is_not_there_is_missing(self):
        part = MARK + "\ninput P: partial Mark[n]"
        files = probe(
            part, "nonempty (P(before.marks[2]) ?? P(n: 9))", state={"marks": {}}
        )
        code, said = self.vard(files, "decide", "m.vard", "g.json")
        self.assertEqual(code, 0, said)

    def test_a_patch_of_a_patch_asks_once_which_fields_it_sets(self):
        three = (
            "struct R:\n    a: int\n    b: int\n    c: int\ninput P: partial R[a, b, c]"
        )
        setting = app_evaluator._Run.setting
        asked = []
        for depth in range(1, 5):
            line = "nonempty " + "P(" * depth + "p" + ")" * depth
            files = probe(three, line, "p: P", {"p": {"a": 1, "b": 2, "c": 3}})
            with mock.patch.object(
                app_evaluator._Run, "setting", autospec=True, side_effect=setting
            ) as counted:
                code, said = self.vard(files, "decide", "m.vard", "g.json")
            self.assertEqual(code, 0, said)
            asked.append(counted.call_count)
        # Each constructor more asks the same number of questions more.
        steps = {b - a for a, b in itertools.pairwise(asked)}
        self.assertEqual(len(steps), 1, asked)


# The models of the findings of a review, each with the snapshot that it runs on.
REVIEWED = {
    "absent_built.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstruct Wrap:\n    patch: P\nevent go(p: P, w: Wrap?) by user:\n    requires:\n        nonempty ((w with (patch: P(changed(p, Item(id: 1, n: 2147483647 + 1))))).patch ?? P(n: 1))  else bad\n",
    "cache.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    e1 blocked\n    e2 blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nevent go(p: P) by user:\n    let d = P(changed(p, Item(id: 1, n: 2147483647 + 1)))\n    requires:\n        nonempty d  else e1\n        not nonempty d  else e2\n",
    "cache.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"p": {"n": 5}}}}\n',
    "clear_req.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int?\nentity B:\n    id: int identity\n    n: int\ninput AP: partial A[n]\ninput BP: partial B[n]\nstate bs: set[B]\nevent go(a: AP) by user:\n    requires:\n        exists before.bs[1]  else denied\n        missing (before.bs[1] with (BP(a))).n  else bad\n",
    "clear_req.json": '{"state": {"bs": {"1": {"n": 7}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"a": {"absent": ["n"]}}}}\n',
    "corrupt.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: decimal(6, 2)\nentity B:\n    id: int identity\n    n: int\ninput AIn: A[n]\ninput BIn: B[n]\nevent go(a: AIn) by user:\n    requires:\n        (BIn(a).n ?? 0) == 1.5  else bad\n",
    "corrupt.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"a": {"n": "1.50"}}}}\n',
    "crash.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: text\nentity B:\n    id: int identity\n    n: int\ninput AIn: A[n]\ninput BP: partial B[n]\nevent go(a: AIn) by user:\n    requires:\n        (BP(a).n ?? 0) + 1 == 2  else bad\n",
    "crash.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"a": {"n": "hello"}}}}\n',
    "dec.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: decimal(6, 2)\nentity B:\n    id: int identity\n    n: int\nstate aa: set[A]\ninput BP: partial B[n]\nevent go() by user:\n    requires:\n        exists before.aa[1]  else denied\n        (BP(before.aa[1]).n ?? 0) == 1  else bad\n",
    "dec.json": '{"state": {"aa": {"1": {"n": "1.50"}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "default.vard": 'describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    tag: text?\nentity B:\n    id: int identity\n    tag: text? = "d"\ninput AIn: A[tag]\ninput BIn: B[tag]\nevent go(a: AIn) by user:\n    requires:\n        (BIn(a).tag ?? "none") == "d"  else bad\n',
    "default.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"a": {}}}}\n',
    "guarded.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int?\nentity B:\n    id: int identity\n    n: int\nstate aa: set[A]\ninput BP: partial B[n]\nevent go() by user:\n    requires:\n        exists before.aa[1]  else denied\n        exists before.aa[1].n  else denied\n        nonempty BP(before.aa[1])  else bad\n",
    "holding.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\nstate aa: set[A]\nstruct Inner:\n    k: int\n    ref: A\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nevent go(o: Outer, xs: list[Inner]) by user:\n    requires:\n        some(x in xs where exists (o with (OP(sub: x))).sub.ref)  else bad\n",
    "holding.json": '{"state": {"aa": {"1": {}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"o": {"sub": {"k": 1, "ref": 1}}, "xs": [{"k": 2, "ref": 1}]}}}\n',
    "holding_gone.json": '{"state": {"aa": {"1": {}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"o": {"sub": {"k": 1, "ref": 1}}, "xs": [{"k": 2, "ref": 9}]}}}\n',
    "host_admit.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host seed: int\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        nonempty changed(P(P(n: seed)), before.items[1])  else bad\n",
    "host_admit.json": '{"state": {"items": {"1": {"n": 5}}}, "host": {"seed": 5}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "host_refuse.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host seed: int\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        (before.items[1] with (P(n: seed))).n == 5  else bad\n",
    "host_refuse.json": '{"state": {"items": {"1": {"n": 1}}}, "host": {"seed": 5}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "list.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    marks: list[int]\n    tags: set[int]\nentity B:\n    id: int identity\n    ref: A\nstate aa: set[A]\nstate bs: set[B]\ninput FullList: A[n, marks]\ninput FullSet: A[n, tags]\nevent go() by user:\n    requires:\n        exists before.bs[1]  else denied\n        exists FullList(n: 1, marks: before.bs[1].ref.marks) and FullList(n: 1, marks: before.bs[1].ref.marks).marks == []  else bad\n        exists FullList(n: 1, marks: [before.bs[1].ref.n])  else bad\n        exists FullSet(n: 1, tags: before.bs[1].ref.tags) and FullSet(n: 1, tags: before.bs[1].ref.tags).tags == {}  else bad\n",
    "s.json": '{"state": {"aa": {}, "bs": {"1": {"ref": 99}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "scalar.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    marks: list[int]\nentity B:\n    id: int identity\n    ref: A\nstate aa: set[A]\nstate bs: set[B]\ninput FullList: A[n, marks]\nevent go() by user:\n    requires:\n        exists before.bs[1]  else denied\n        exists FullList(n: before.bs[1].ref.n, marks: [1])  else bad\n",
    "sides.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\nentity A:\n    id: int identity\nentity B:\n    id: int identity\n    ref: A?\ninput BP: partial B[ref]\nstate aa: set[A]\nstate bs: set[B]\ndescribe Service:\n    host ok(a: A?): bool\nevent go() by user:\n    requires:\n        exists before.bs[1]  else denied\n    ensures:\n        after.aa[1] == A(id: 1)\n        ok((before.bs[1] with (BP(ref: after.aa[1]))).ref)\n        ok(changed(BP(ref: after.aa[1]), before.bs[1]).ref)\n",
    "sides.json": '{"state": {"aa": {"1": {}}, "bs": {"1": {}}}, "after": {"aa": {"1": {}}, "bs": {"1": {}}}, "host": {"ok": [[1, true]]}, "response": {}, "effects": [], "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "step.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        exists before.items[2]  else denied\n    ensures:\n        after.items[1] == before.items[1] with (n: 9)\n        after.items[2] == before.items[2] with (P(n: after.items[1].n))\n",
    "step.json": '{"state": {"items": {"1": {"n": 1}, "2": {"n": 2}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "unfilled.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nstruct R:\n    n: int\n    marks: list[int] = [1, 2]\ninput P: partial R[n, marks]\ninput N: partial R[n]\nevent go(p: N) by user:\n    requires:\n        missing P().marks  else bad\n        missing P(p).marks  else bad\n",
    "unfilled.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"p": {"n": 3}}}}\n',
    "unlisted.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go(k: int) by user:\n    requires:\n        exists before.items[1]  else denied\n        (before.items[1] with (P(n: if exists before.items[k / 2] then 1 else 0))).n == 1  else bad\n",
    "unlisted.json": '{"state": {"items": {"1": {"n": 1}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"k": 0}}}\n',
    "with_gone.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        ((before.items[1] with (P(before.items[99], n: 2147483647 + 1))).n ?? 0) == 0  else bad\n",
    "with_gone.json": '{"state": {"items": {"1": {"n": 1}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
}


class AfterReview(ProjectCase):
    """The repairs after a review."""

    def run_on(self, *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(REVIEWED, ".", *argv)
        return code, (out + err).strip()

    def assertRuns(self, cases):
        for argv, exit_code, said in cases:
            with self.subTest(argv):
                code, out = self.run_on(*argv)
                self.assertEqual(code, exit_code, out)
                self.assertIn(said, out)

    def test_a_patch_that_a_line_builds_is_read_where_a_field_reads_it(self):
        self.assertRuns(
            [
                (("decide", "host_admit.vard", "host_admit.json"), 2, "refused bad"),
                (("decide", "host_refuse.vard", "host_refuse.json"), 0, ""),
                (
                    ("check", "unlisted.vard"),
                    0,
                    "go, admission: a number that may have decimal places as the key",
                ),
                (
                    ("verify", "sides.vard", "sides.json"),
                    2,
                    (
                        "a record after the event as an argument of ok: the host "
                        "gives ok for the records of the state before the event only"
                    ),
                ),
                (("decide", "holding.vard", "holding.json"), 0, ""),
                (("decide", "holding.vard", "holding_gone.json"), 2, "refused bad"),
            ]
        )
        steps = Steps(Schema(application.load(self.write_one("step.vard"))))
        with self.assertRaisesRegex(Exception, "a model step gives none"):
            steps.step(json.loads(REVIEWED["step.json"]))

    def write_one(self, name: str) -> str:
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = Path(folder, name)
        path.write_text(REVIEWED[name])
        return str(path)

    def test_a_patch_of_another_record_is_refused(self):
        self.assertRuns(
            [
                (("check", f"{name}.vard"), 1, "projects A, not B")
                for name in ("crash", "clear_req", "default", "corrupt")
            ]
        )

    def test_a_required_list_that_a_line_gives_a_missing_value_is_missing(self):
        code, out = self.run_on("decide", "list.vard", "s.json")
        self.assertEqual(code, 2, out)
        self.assertEqual(out.count("list.vard:"), 3, out)

    def test_an_evaluation_error_of_a_built_patch_counts(self):
        code, out = self.run_on("decide", "cache.vard", "cache.json")
        self.assertEqual(code, 2, out)
        self.assertEqual(out.count("cache.vard:"), 2, out)
        self.assertRuns(
            [
                (
                    ("decide", "absent_built.vard", "cache.json"),
                    2,
                    "an evaluation error",
                ),
                (
                    ("decide", "with_gone.vard", "with_gone.json"),
                    2,
                    "an evaluation error",
                ),
            ]
        )

    def test_a_record_gives_a_field_as_the_line_names_it(self):
        self.assertRuns(
            [
                (("check", "dec.vard"), 1, "has 2 decimal places"),
                (("check", "guarded.vard"), 0, "problems: 0"),
            ]
        )

    def test_a_list_that_a_built_patch_does_not_set_holds_no_item(self):
        self.assertRuns(
            [
                (("check", "unfilled.vard"), 0, "problems: 0"),
                (("decide", "unfilled.vard", "unfilled.json"), 0, ""),
            ]
        )
        _, out = self.run_on("check", "unfilled.vard")
        self.assertNotIn("cannot run yet", out)


# The models of the findings of a second review, each with the snapshot that it runs on.
REVIEWED_AGAIN = {
    "f1_host_base.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host f(x: int): int\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        (Item(id: 1, n: f(1)) with (P(n: 5))).n == 5  else bad\n",
    "f1_host_earlier.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host f(x: int): int\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        (before.items[1] with (P(n: f(1)), P(n: 5))).n == 5  else bad\n",
    "f1_host_nested.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host f(x: int): int\nstruct Inner:\n    k: int\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nevent go() by user:\n    requires:\n        (Outer(sub: Inner(k: f(1))) with (OP(sub: Inner(k: 5)))).sub.k == 5  else bad\n        (Outer(sub: Inner(k: f(1))) with (OP(sub: Inner(k: 5)))) == Outer(sub: Inner(k: 5))  else bad\n",
    "f1_round_base.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go(k: int) by user:\n    requires:\n        (Item(id: 1, n: if exists before.items[k / 2] then 1 else 0) with (P(n: 5))).n == 5  else bad\n",
    "f1_round_nested.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nstruct Inner:\n    k: int\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nentity Item:\n    id: int identity\nstate items: set[Item]\nevent go(m: int) by user:\n    requires:\n        (Outer(sub: Inner(k: if exists before.items[m / 2] then 1 else 0)) with (OP(sub: Inner(k: 5)))).sub.k == 5  else bad\n",
    "f1_s_host.json": '{"state": {"items": {"1": {"n": 1}}}, "host": {"f": [[1, 9]]}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f1_s_nested.json": '{"state": {}, "host": {"f": [[1, 9]]}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f1_s_round_k.json": '{"state": {"items": {}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"k": 0}}}\n',
    "f1_s_round_m.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"m": 0}}}\n',
    "f1_s_step.json": '{"state": {"items": {"1": {"n": 1}, "2": {"n": 2}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f1_step_base.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\nentity Item:\n    id: int identity\n    n: int\ninput P: partial Item[n]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists before.items[1]  else denied\n        exists before.items[2]  else denied\n    ensures:\n        after.items[1] == before.items[1] with (n: 9)\n        after.items[2] == (before.items[2] with (n: after.items[1].n + 2147483647)) with (P(n: 5))\n",
    "f2_compound.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    m: int\nentity B:\n    id: int identity\n    ref: A\nstate aa: set[A]\nstate bs: set[B]\ninput AP: partial A[n]\nevent go(flag: bool) by user:\n    requires:\n        nonempty (AP(before.bs[1].ref) ?? AP(n: 1))  else bad\n        nonempty (AP(before.aa[1] with (m: 2)) ?? AP(n: 1))  else bad\n        nonempty (AP(if flag then before.aa[1] else before.aa[2]) ?? AP(n: 1))  else bad\n        nonempty (AP(before.aa[1] ?? before.aa[2]) ?? AP(n: 1))  else bad\n",
    "f2_s.json": '{"state": {"aa": {}, "bs": {}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"flag": true}}}\n',
    "f3_control.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    marks: list[int]\nentity B:\n    id: int identity\n    ref: A\nstate aa: set[A]\nstate bs: set[B]\ninput FullList: A[n, marks]\ninput P: partial A[n, marks]\nevent go() by user:\n    requires:\n        exists before.bs[1]  else denied\n        exists FullList(P(n: before.bs[1].ref.n, marks: [1]))  else bad\n",
    "f3_lacking.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    group g:\n        marks: list[int]\n    tags: set[int]\nentity B:\n    id: int identity\n    ref: A\nstate aa: set[A]\nstate bs: set[B]\ninput FullList: A[n, marks]\ninput FullSet: A[n, tags]\ninput P: partial A[n, marks, tags]\nevent go() by user:\n    requires:\n        exists before.bs[1]  else denied\n        exists FullList(P(n: 1, marks: before.bs[1].ref.marks)) and FullList(P(n: 1, marks: before.bs[1].ref.marks)).marks == []  else bad\n        exists FullList(P(n: 1, marks: [before.bs[1].ref.n]))  else bad\n        exists FullSet(P(n: 1, tags: before.bs[1].ref.tags)) and FullSet(P(n: 1, tags: before.bs[1].ref.tags)).tags == {}  else bad\n        exists FullList(A(id: 1, n: 1, marks: before.bs[1].ref.marks, tags: {}))  else bad\n",
    "f3_s.json": '{"state": {"aa": {}, "bs": {"1": {"ref": 99}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f4_direct_control.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nstruct Inner:\n    k: int\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nevent go(o_opt: Outer?) by user:\n    requires:\n        (OP(o_opt, sub: Inner(k: 2147483647 + 1)).sub.k ?? 0) == 0  else bad\n",
    "f4_nested_gone.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nstruct Inner:\n    k: int\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\nstate boxes: set[Box]\nevent go(o: Outer, o_opt: Outer?) by user:\n    requires:\n        exists before.boxes[1]  else denied\n        ((o with (OP(o_opt, sub: Inner(k: 2147483647 + 1)))).sub.k ?? 0) == 0  else bad\n        (OP(OP(o_opt, sub: Inner(k: 2147483647 + 1))).sub.k ?? 0) == 0  else bad\n        ((o with (changed(OP(o_opt, sub: Inner(k: 2147483647 + 1)), o))).sub.k ?? 0) == 0  else bad\n",
    "f4_s.json": '{"state": {"boxes": {"1": {"w": 1, "h": 2}}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {"o": {"sub": {"k": 1}}}}}\n',
    "f4_s_ctrl.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f5_partial_default_list.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host seed: int\nstruct R:\n    marks: list[int] = [seed]\ninput P: partial R[marks]\nevent go() by user:\n    requires:\n        missing P().marks  else bad\n",
    "f5_partial_default_scalar.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\ndescribe Service:\n    host seed: int\nstruct R:\n    n: int = seed\n    m: int = 0\ninput P: partial R[n, m]\nevent go() by user:\n    requires:\n        missing P().n  else bad\n        missing P(m: 1).n  else bad\n",
    "f5_s.json": '{"state": {}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
    "f6_patch_absent.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    marks: list[int] = [1, 2]\n    tags: set[int] = {1, 2}\ninput P: partial Item[marks, tags]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        (P(marks: absent).marks ?? []) == [1, 2]  else bad\n        (P(tags: absent).tags ?? {}) == {1, 2}  else bad\n        exists P(marks: absent).marks  else bad\n        exists P(tags: absent).tags  else bad\n",
    "f6_record_absent.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Item:\n    id: int identity\n    marks: list[int] = [1, 2]\nstate items: set[Item]\nevent go() by user:\n    requires:\n        exists Item(id: 1, marks: absent).marks  else bad\n",
    "f6_s.json": '{"state": {"items": {}}, "host": {}, "attempt": {"actor": "user", "event": "go", "args": {}}}\n',
}


class AfterReviewAgain(ProjectCase):
    """The repairs after a second review."""

    def run_on(self, *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(REVIEWED_AGAIN, ".", *argv)
        return code, (out + err).strip()

    def assertRuns(self, cases):
        for argv, exit_code, said in cases:
            with self.subTest(argv):
                code, out = self.run_on(*argv)
                self.assertEqual(code, exit_code, out)
                self.assertIn(said, out)

    def test_a_partial_patch_reads_what_stands_before_it(self):
        self.assertRuns(
            [
                (("decide", "f1_host_base.vard", "f1_s_host.json"), 0, ""),
                (("decide", "f1_host_earlier.vard", "f1_s_host.json"), 0, ""),
                (("decide", "f1_host_nested.vard", "f1_s_nested.json"), 0, ""),
                (
                    ("check", "f1_round_base.vard"),
                    0,
                    "go, admission: a number that may have decimal places as the key",
                ),
                (
                    ("check", "f1_round_nested.vard"),
                    0,
                    "go, admission: a number that may have decimal places as the key",
                ),
            ]
        )
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = Path(folder, "step.vard")
        path.write_text(REVIEWED_AGAIN["f1_step_base.vard"])
        steps = Steps(Schema(application.load(str(path))))
        with self.assertRaisesRegex(Exception, "a model step gives none"):
            steps.step(json.loads(REVIEWED_AGAIN["f1_s_step.json"]))

    def test_a_patch_of_a_value_that_may_be_missing_may_be_missing(self):
        self.assertRuns(
            [
                (("check", "f2_compound.vard"), 0, "problems: 0"),
                (("decide", "f2_compound.vard", "f2_s.json"), 0, ""),
            ]
        )

    def test_a_required_list_that_a_patch_gives_a_missing_value_is_missing(self):
        code, out = self.run_on("decide", "f3_lacking.vard", "f3_s.json")
        self.assertEqual(code, 2, out)
        # A record that a line builds holds a list or a set that it is given a missing value as an empty one (§4.4), so only the patches miss it.
        self.assertIn("f3_lacking.vard:26, f3_lacking.vard:27, f3_lacking.vard:28", out)
        self.assertEqual(out.count("f3_lacking.vard:"), 3, out)

    def test_a_missing_patch_keeps_the_error_of_a_structure_that_it_gives(self):
        self.assertRuns(
            [
                (
                    ("decide", "f4_nested_gone.vard", "f4_s.json"),
                    2,
                    "could not decide: an evaluation error at f4_nested_gone.vard:23, f4_nested_gone.vard:24, f4_nested_gone.vard:25",
                )
            ]
        )

    def test_a_patch_reads_no_default_of_a_field_that_it_does_not_set(self):
        self.assertRuns(
            [
                (("decide", "f5_partial_default_scalar.vard", "f5_s.json"), 0, ""),
                (("decide", "f5_partial_default_list.vard", "f5_s.json"), 0, ""),
            ]
        )

    def test_a_list_that_a_patch_gives_absent_holds_its_default(self):
        self.assertRuns(
            [
                (
                    ("check", "f6_patch_absent.vard"),
                    0,
                    "reading the list marks does not lower yet",
                )
            ]
        )


ROUND_THREE = {
    "changed_nested.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nstruct Inner:\n    k: int\nstruct Outer:\n    sub: Inner\ninput OP: partial Outer[sub]\nevent go(o: Outer, o_opt: Outer?) by user:\n    requires:\n        ((o with (changed(OP(o_opt, sub: Inner(k: 2147483647 + 1)), o))).sub.k ?? 0) == 0  else bad\n        (changed(OP(o_opt, sub: Inner(k: 2147483647 + 1)), o).sub.k ?? 0) == 0  else bad\n        (changed(OP(o_opt, sub: Inner(k: 2147483647 + 1)), o) ?? OP(sub: Inner(k: 1))) == OP(sub: Inner(k: 1))  else bad\n",
    "changed_list.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    marks: list[int]\nstate aa: set[A]\ninput P: partial A[n, marks]\nevent go() by user:\n    requires:\n        exists before.aa[1]  else denied\n        (changed(P(before.aa[99], marks: [2147483647 + 1]), before.aa[1]).marks ?? []) == []  else bad\n        ((before.aa[1] with (changed(P(before.aa[99], marks: [2147483647 + 1]), before.aa[1]))).marks ?? []) == []  else bad\n        (changed(P(before.aa[99], marks: [2147483647 + 1]), before.aa[1]) ?? P(marks: [1])) == P(marks: [1])  else bad\n",
    "lacking_list.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    marks: list[int]\nstate aa: set[A]\ninput Full: A[n, marks]\ninput P: partial A[n, marks]\nevent go() by user:\n    requires:\n        exists Full(P(before.aa[99], n: 1, marks: [2147483647 + 1]))  else bad\n        exists Full(P(before.aa[99], n: 1, marks: [2147483647 + 1]) ?? P(n: 1))  else bad\n",
    "s_nested.json": '{"state":{},"host":{},"attempt":{"actor":"user","event":"go","args":{"o":{"sub":{"k":1}}}}}\n',
    "s_list.json": '{"state":{"aa":{"1":{"n":1,"marks":[5]}}},"host":{},"attempt":{"actor":"user","event":"go","args":{}}}\n',
    "s_empty.json": '{"state":{"aa":{}},"host":{},"attempt":{"actor":"user","event":"go","args":{}}}\n',
    "g_group_minus_id.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\ninput BP: partial Box[-id]\ninput BF: Box[-id]\nstate boxes: set[Box]\nevent go() by user:\n    requires:\n        exists before.boxes[1]  else denied\n        nonempty BP(size: Box.size(w: 10, h: 20))  else bad\n        (before.boxes[1] with (BP(size: Box.size(w: 10, h: 20)))).w == 10  else bad\n        (before.boxes[1] with (BP(size: Box.size(w: 10, h: 20)))).size.h == 20  else bad\n        exists BF(size: Box.size(w: 10, h: 20))  else bad\n        BF(size: Box.size(w: 10, h: 20)).h == 20  else bad\n",
    "g_group_list_minus_id.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    group g:\n        marks: list[int]\nstate aa: set[A]\ninput FullAll: A[-id]\ninput PAll: partial A[-id]\nevent go() by user:\n    requires:\n        exists FullAll(n: 1, g: A.g(marks: [7]))  else bad\n        nonempty PAll(g: A.g(marks: [7]))  else bad\n        (PAll(g: A.g(marks: [7])).marks ?? []) == [7]  else bad\n",
    "g_group_named_missing.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity A:\n    id: int identity\n    n: int\n    group g:\n        marks: list[int]\ninput FullG: A[n, g]\ninput PN: partial A[n]\nevent go(p: PN) by user:\n    requires:\n        exists FullG(p)  else bad\n",
    "g_group_named_record.vard": "describe M\ncontract m\n    actors: user\n    default deny: denied\n    events: go\ncodes:\n    denied blocked\n    bad blocked\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\ninput CratePatch: partial Box[size]\nstate boxes: set[Box]\nevent go() by user:\n    requires:\n        exists before.boxes[1]  else denied\n        nonempty CratePatch(before.boxes[1])  else bad\n        nonempty CratePatch(size: Box.size(w: 10, h: 20))  else bad\n",
}


class AfterRoundThree(ProjectCase):
    """What a third review found."""

    def run_on(self, *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(ROUND_THREE, ".", *argv)
        return code, (out + err).strip()

    def test_a_missing_patch_keeps_the_error_of_a_structure_or_a_list_that_it_gives(
        self,
    ):
        for model, snapshot, lines in (
            ("changed_nested", "s_nested", (16, 17, 18)),
            ("changed_list", "s_list", (18, 19, 20)),
            ("lacking_list", "s_empty", (18, 19)),
        ):
            with self.subTest(model):
                code, out = self.run_on("decide", f"{model}.vard", f"{snapshot}.json")
                self.assertEqual(code, 2, out)
                at = ", ".join(f"{model}.vard:{n}" for n in lines)
                self.assertTrue(out.endswith(f"an evaluation error at {at}"), out)

    def test_an_input_that_gives_a_field_group_sets_its_fields(self):
        # Decision 8: a group of an input stands for its fields one by one, so a line that gives it or reads it runs (§4.9).
        boxes = '{"state":{"boxes":{"1":{"w":1,"h":2}}},"host":{},"attempt":{"actor":"user","event":"go","args":{}}}'
        files = {
            **ROUND_THREE,
            "boxes.json": boxes,
            "none.json": '{"state":{"aa":{}},"host":{},"attempt":{"actor":"user","event":"go","args":{}}}',
            "named.json": '{"state":{},"host":{},"attempt":{"actor":"user","event":"go","args":{"p":{"n":1}}}}',
            "wrong.vard": ROUND_THREE["g_group_minus_id.vard"].replace(
                ").h == 20  else bad", ").h == 21  else bad"
            ),
        }
        for model, snapshot, code, said in (
            ("g_group_minus_id", "boxes", 0, ""),
            ("wrong", "boxes", 2, "refused bad (blocked): wrong.vard:24"),
            ("g_group_list_minus_id", "none", 0, ""),
            # A complete input that the patch gives no `marks` lacks a required field, and is missing.
            (
                "g_group_named_missing",
                "named",
                2,
                "refused bad (blocked): g_group_named_missing.vard:18",
            ),
            ("g_group_named_record", "boxes", 0, ""),
        ):
            with self.subTest(model):
                got, out, err = self.run_in(
                    files, ".", "decide", f"{model}.vard", f"{snapshot}.json"
                )
                self.assertEqual(
                    (got, (out + err).strip().removeprefix("vard: ")), (code, said)
                )

    def test_an_input_that_leaves_out_a_member_of_a_group_runs(self):
        # An input that leaves out one member of a group holds the group without that member, and a line that reads another member runs.
        code, out, err = self.run_in(
            {
                "subtract.vard": "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\nstate boxes: set[Box]\ninput P: Box[-h]\nevent go(p: P) by staff:\n    requires:\n        p.w == 2  else bad\n",
                "sub.json": '{"state": {"boxes": {}}, "host": {}, "attempt": {"actor": "staff", "event": "go", "args": {"p": {"id": 1, "w": 2}}}}',
                "clear.vard": "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go() by staff:\n    requires:\n        P(size: absent) == P()  else bad\n",
            },
            ".",
            "decide",
            "subtract.vard",
            "sub.json",
        )
        self.assertEqual(code, 0, out + err)

    def test_an_input_that_gives_a_field_group_absent_sets_each_field_absent(self):
        # `P(size: absent)` sets `w` and `h` to `absent`, and `P()` sets nothing, so the two patches differ.
        source = "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nentity Box:\n    id: int identity\n    group size:\n        w: int?\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go() by staff:\n    requires:\n        LINE  else bad\n"
        snapshot = '{"state": {"boxes": {}}, "host": {}, "attempt": {"actor": "staff", "event": "go", "args": {}}}'
        for line, code in (
            ("P(size: absent) == P()", 2),
            ("P(size: absent) == P(w: absent, h: absent)", 0),
            ("nonempty P(size: absent)", 0),
        ):
            with self.subTest(line):
                files = {"clear.vard": source.replace("LINE", line), "s.json": snapshot}
                got, out, err = self.run_in(
                    files, ".", "decide", "clear.vard", "s.json"
                )
                self.assertEqual(got, code, out + err)

    def test_a_field_group_given_absent_takes_absent_as_each_of_its_fields(self):
        # `size: absent` gives `w` and `h` `absent`, so `vard check` refuses it where `w` is required, as it refuses `w: absent`.
        source = "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nentity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\ninput C: Box[-id]\nevent go() by staff:\n    requires:\n        LINE  else bad\n"
        for line, said in (
            (
                "nonempty P(size: absent)",
                "P.w, which size gives, cannot be absent: it is not optional and has no default",
            ),
            (
                "exists C(size: absent)",
                "C.w, which size gives, cannot be absent: it is not optional and has no default",
            ),
            (
                "nonempty P(w: absent)",
                "P.w cannot be absent: it is not optional and has no default",
            ),
        ):
            with self.subTest(line):
                code, out, err = self.run_in(
                    {"m.vard": source.replace("LINE", line)}, ".", "check", "m.vard"
                )
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"m.vard:18: {said}", out + err)


GROUP_HEAD = "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n"


class GroupAbsent(ProjectCase):
    """`P(size: absent)` is `P(w: absent, h: absent)` whatever the fields of the group hold, and a group of an input takes `absent` or a value that is present."""

    def decide(self, model: str, boxes: dict, host: dict | None = None) -> int:
        snapshot = {
            "state": {"boxes": boxes},
            "host": host or {},
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        code, _out, _err = self.run_in(
            {"m.vard": GROUP_HEAD + model, "s.json": json.dumps(snapshot)},
            ".",
            "decide",
            "m.vard",
            "s.json",
        )
        return code

    def test_a_struct_field_of_the_group_is_absent(self):
        model = "struct Sub:\n    a: int\nentity Box:\n    id: int identity\n    group size:\n        sub: Sub?\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go() by staff:\n    requires:\n        REQ\n"
        for line in (
            "P(size: absent) == P(sub: absent, h: absent) else bad",
            "exists before.boxes[1] else bad\n        missing (before.boxes[1] with (P(size: absent))).sub else bad",
        ):
            with self.subTest(line):
                self.assertEqual(
                    self.decide(model.replace("REQ", line), {"1": {"sub": {"a": 1}}}), 0
                )

    def test_a_list_or_a_set_field_of_the_group_takes_its_default(self):
        for declared, literal in (
            ('list[text] = ["a"]', '["a"]'),
            ('set[text] = {"a"}', '{"a"}'),
        ):
            model = f"entity Box:\n    id: int identity\n    group size:\n        tags: {declared}\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go() by staff:\n    requires:\n        REQ\n"
            for line, code in (
                (
                    f"exists before.boxes[1] else bad\n        (before.boxes[1] with (P(size: absent))).tags == {literal} else bad",
                    0,
                ),
                (
                    "exists before.boxes[1] else bad\n        (before.boxes[1] with (P(size: absent))).tags == before.boxes[1].tags else bad",
                    2,
                ),
                ("P(size: absent) == P(tags: absent, h: absent) else bad", 0),
            ):
                with self.subTest(declared, line=line):
                    self.assertEqual(
                        self.decide(model.replace("REQ", line), {"1": {"tags": ["z"]}}),
                        code,
                    )

    def test_a_default_that_reads_a_host_value_is_read(self):
        model = "describe H:\n    host limit: int\nentity Box:\n    id: int identity\n    group size:\n        w: int = limit\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go() by staff:\n    requires:\n        exists before.boxes[1] else bad\n        (before.boxes[1] with (PATCH)).w == 7 else bad\n"
        for patch in ("P(w: absent, h: absent)", "P(size: absent)"):
            with self.subTest(patch):
                self.assertEqual(
                    self.decide(
                        model.replace("PATCH", patch), {"1": {"w": 1}}, {"limit": 7}
                    ),
                    0,
                )

    def test_a_group_gives_each_field_the_field_of_its_value(self):
        # `P(size: v)` is `P(w: v.w, h: v.h)`, so it is refused where `P(w: v.w)` is.
        model = "entity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[-id]\nevent go(c: bool, k: int) by staff:\n    requires:\n        REQ\n"
        for line, said in (
            (
                "nonempty P(size: if c then absent else Box.size(w: 1)) else bad",
                "P.size takes `absent` or a value of Box.size, not a choice of the two: give the fields of the group one by one",
            ),
            (
                "nonempty P(size: if c then absent else 123) else bad",
                "P.size is Box.size, not number",
            ),
            (
                "nonempty P(size: before.boxes[k].size) else bad",
                "P.w, which size gives, is not optional and has no default, but `before.boxes[k]` may be missing",
            ),
        ):
            with self.subTest(line):
                code, out, err = self.run_in(
                    {"m.vard": GROUP_HEAD + model.replace("REQ", line)},
                    ".",
                    "check",
                    "m.vard",
                )
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"m.vard:17: {said}", out + err)
        present = "exists before.boxes[k] else bad\n        nonempty P(size: before.boxes[k].size) else bad"
        code, out, err = self.run_in(
            {"m.vard": GROUP_HEAD + model.replace("REQ", present)},
            ".",
            "check",
            "m.vard",
        )
        self.assertEqual(code, 0, out + err)


class GroupRound1(ProjectCase):
    """What a review of field groups found."""

    def check(self, model: str) -> tuple[int, str]:
        code, out, err = self.run_in(
            {"m.vard": GROUP_HEAD + model}, ".", "check", "m.vard"
        )
        return code, out + err

    def decide(self, model: str, args: dict) -> int:
        snapshot = {
            "state": {
                state: {}
                for state in ("boxes", "measures")
                if f"state {state}:" in model
            },
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": args},
        }
        code, _out, _err = self.run_in(
            {"m.vard": GROUP_HEAD + model, "s.json": json.dumps(snapshot)},
            ".",
            "decide",
            "m.vard",
            "s.json",
        )
        return code

    def test_a_group_value_does_not_clear_a_required_field(self):
        model = "entity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[size]\nevent go(p: P) by staff:\n    requires:\n        nonempty P(size: p.size) else bad\n"
        code, said = self.check(model)
        self.assertEqual(code, 1, said)
        self.assertIn(
            "m.vard:17: P.w, which size gives, is not optional and has no default, but `p.size` may be missing",
            said,
        )

    def test_a_field_whose_type_is_a_group_is_no_view(self):
        # The field `dims` holds a group of its own, which the snapshot gives as a table, and the field `w` beside it is another field.
        model = "entity Measure:\n    id: int identity\n    group size:\n        w: int?\n        h: int?\nstate measures: set[Measure]\nstruct Wrapper:\n    w: int?\n    dims: Measure.size\ninput P: partial Wrapper\nevent go(p: P) by staff:\n    requires:\n        p.dims.w? == 3 else bad\n"
        self.assertEqual(self.decide(model, {"p": {"dims": {"w": 3, "h": 4}}}), 0)
        self.assertEqual(
            self.decide(model, {"p": {"w": 3, "dims": {"w": 6, "h": 4}}}), 2
        )

    def test_a_group_that_an_input_names_sets_its_fields_for_a_refinement(self):
        model = "entity Box:\n    id: int identity\n    group size:\n        w: int where value > 0\n        h: int?\nstate boxes: set[Box]\ninput P: Box[size]\nevent go() by staff:\n    requires:\n        true else bad\n"
        code, said = self.check(model)
        self.assertEqual(code, 1, said)
        self.assertIn(
            "m.vard:11: Box.w refines its type without a code, and input P sets it: add `else CODE` to the refinement",
            said,
        )

    def test_only_a_group_that_the_input_names_is_a_view(self):
        flat = "entity Box:\n    id: int identity\n    group size:\n        w: int?\n        h: int?\nstate boxes: set[Box]\ninput P: partial Box[w, h]\nevent go(p: P) by staff:\n    requires:\n        exists p.size else bad\n"
        _code, said = self.check(flat)
        self.assertIn("m.vard:17: P has no field size", said)
        named = flat.replace("Box[w, h]", "Box[size, w, h]").replace(
            "exists p.size", "exists p.size and p.size.w? == 1"
        )
        self.assertEqual(self.decide(named, {"p": {"w": 1}}), 0)
        self.assertEqual(self.decide(named, {"p": {"w": 2}}), 2)

    def test_a_field_that_the_input_does_not_hold_is_not_given_twice(self):
        model = "entity Box:\n    id: int identity\n    group size:\n        w: int?\n        h: int?\nstate boxes: set[Box]\ninput Base: Box[size]\ninput P: partial Base[-h]\nevent go() by staff:\n    requires:\n        nonempty P(size: Box.size(w: 1), h: 2) else bad\n"
        _code, said = self.check(model)
        self.assertIn("m.vard:18: P has no field h", said)
        self.assertNotIn("give h once", said)


class ChainedInputs(ProjectCase):
    """An input that names a field group holds its fields one by one, `Box[size]` as `Box[w, h]` (decision 8), so a chain of inputs over a group runs, whichever input names the group or leaves out a member."""

    HEAD = (
        "describe Probe\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n"
        'entity Box:\n    id: int identity\n    name: text = ""\n    group size:\n        w: int\n        h: int\nstate boxes: set[Box]\n'
        "struct S:\n    group g:\n        a: int\n        b: int\n"
    )

    def check(self, base: str, child: str) -> tuple[int, str]:
        source = (
            self.HEAD
            + f"input Base: {base}\ninput Child: {child}\nevent go(p: Child) by staff:\n    requires:\n        nonempty p  else bad\n"
        )
        code, out, err = self.run_in({"m.vard": source}, ".", "check", "m.vard")
        return code, out + err

    def test_a_group_that_an_input_names_gives_its_fields(self):
        source = (
            self.HEAD
            + "input Base: partial Box[size]\ninput Child: partial Base\nevent go(p: Child) by staff:\n    requires:\n        p.w? == 1 and p.h? == 2 and exists p.size and p.size.w? == 1  else bad\n"
        )
        for args, code in (
            ('{"w": 1, "h": 2}', 0),
            ('{"w": 1, "h": 3}', 2),
            ('{"w": 1}', 2),
        ):
            with self.subTest(args):
                snapshot = '{"state": {"boxes": {}}, "host": {}, "attempt": {"actor": "staff", "event": "go", "args": {"p": ARGS}}}'
                files = {"m.vard": source, "s.json": snapshot.replace("ARGS", args)}
                got, out, err = self.run_in(files, ".", "decide", "m.vard", "s.json")
                self.assertEqual(got, code, out + err)

    def test_a_chain_that_keeps_or_leaves_out_members_runs(self):
        for base, child in (
            ("Box[-h]", "partial Base"),
            ("Box[-id]", "partial Base[-h]"),
            ("Box[size, w, h]", "partial Base"),
            ("Box[size]", "partial Base"),
            ("partial Box[size]", "Base"),
            ("Box[name, size]", "partial Base[-name]"),
            ("Box[size, w]", "partial Base"),
            ("S[g]", "partial Base"),
            ("Box[-w, -h]", "partial Base[size]"),
            ("Box[-h]", "partial Base[size, w]"),
        ):
            with self.subTest(base=base, child=child):
                code, said = self.check(base, child)
                self.assertEqual(code, 0, said)
                self.assertNotIn("does not lower yet", said)


if __name__ == "__main__":
    unittest.main()
