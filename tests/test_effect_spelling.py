"""A call spells each argument of an effect as a line writes the value (docs/language-reference.md §4.13): a struct, an input, a field group, and a value of an enum with fields as its constructor, a list in its order, and a set sorted."""

from __future__ import annotations

import json

from test_project import ProjectCase

MODEL = """\
describe Probe:
    action ship(s: Span)
    action plan(p: Plan)
    action many(xs: list[int], ys: set[text], ss: set[Span], ps: set[Plan])
    action nested(ns: set[list[int]], ds: set[decimal(5, 2)])
    action patch(b: BoxPatch)
    action group(t: Box.terms)
    action boxed(b: BoxIn)
    action boxed_json(j: json, sj: Holds)
    action maybe(s: Span?)

codes:
    bad blocked

contract p
    actors: staff
    default deny: bad
    events: go

struct Span:
    lo: int
    hi: decimal(5, 2)
    note: text?
    tag: Tag?

enum Tag:
    a
    b

enum Plan:
    free
    paid:
        seats: int
        span: Span?

entity Box:
    id: int identity
    n: int
    note: text?
    group terms:
        tax: decimal(5, 2)
        days: int

input BoxPatch: partial Box[n, note]
input BoxIn: Box[n, note]

struct Holds:
    j: json
    js: set[json]

state boxes: set[Box]

event go(s: Span, p: Plan, xs: list[int], ys: set[text], ss: set[Span], ps: set[Plan], ns: set[list[int]], ds: set[decimal(5, 2)], k: int, m: Span?, bi: BoxIn, j: json, sj: Holds) by staff:
    requires:
        true  else bad
    effects:
        ship(s)
        ship(Span(lo: k, hi: 5.00, tag: "b"))
        plan(p)
        plan(Plan.paid(seats: k))
        plan("free")
        many(xs, ys, ss, ps)
        nested(ns, ds)
        patch(BoxPatch(n: k, note: absent))
        group(Box.terms(tax: 5.00, days: 3))
        maybe(m)
        boxed(bi)
        boxed_json(j, sj)
"""
ARGS = {
    "s": {"lo": 1, "hi": "2.50", "note": 'x "q"'},
    "p": {"paid": {"seats": 3, "span": {"lo": 0, "hi": "1"}}},
    "xs": [3, 1, 3],
    "ys": ["b", "a", "b"],
    "ss": [{"lo": 2, "hi": "1"}, {"lo": 1, "hi": "9"}, {"lo": 2, "hi": "1.0"}],
    "ps": [{"paid": {"seats": 2}}, "free"],
    "ns": [[2], [10], [2]],
    "ds": ["10", "9.5", "10.00"],
    "k": 7,
    "bi": {"n": 2},
    "j": {"b": 1, "a": "é"},
    "sj": {"j": {"b": 1, "a": "é"}, "js": ["hi", {"a": 1}]},
}
CALLS = [
    'ship(Span(lo: 1, hi: 2.5, note: "x \\"q\\""))',
    'ship(Span(lo: 7, hi: 5, tag: "b"))',
    "plan(Plan.paid(seats: 3, span: Span(lo: 0, hi: 1)))",
    "plan(Plan.paid(seats: 7))",
    'plan("free")',
    'many([3, 1, 3], {"a", "b"}, {Span(lo: 1, hi: 9), Span(lo: 2, hi: 1)}, {"free", Plan.paid(seats: 2)})',
    "nested({[10], [2]}, {9.5, 10})",
    "patch(BoxPatch(n: 7, note: absent))",
    "group(Box.terms(tax: 5, days: 3))",
    "maybe(absent)",
    "boxed(BoxIn(n: 2))",
    'boxed_json("{\\"a\\":\\"\\u00e9\\",\\"b\\":1}", Holds(j: "{\\"a\\":\\"\\u00e9\\",\\"b\\":1}", js: {"\\"hi\\"", "{\\"a\\":1}"}))',
]

RESPONSE = """\
describe Answers

codes:
    bad blocked

contract p
    actors: staff
    default deny: bad
    events: answer

struct Bag:
    lo: int
    tags: list[int]
    marks: set[text]

entity Box:
    id: int identity

state boxes: set[Box]

describe H:
    action tell_all(xs: list[Bag])
    action tell(b: Bag)

event answer() by staff:
    returns:
        out: list[Bag]
    effects:
        tell_all(out)
        all b in out:
            tell(b)
"""


class EffectSpelling(ProjectCase):
    def verify(self, args: dict, effects: list[str]) -> tuple[int, dict]:
        snapshot = {
            "state": {"boxes": {}},
            "host": {},
            "attempt": {"actor": "staff", "event": "go", "args": args},
            "after": {"boxes": {}},
            "response": {},
            "effects": effects,
        }
        files = {"m.vard": MODEL, "t.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", "verify", "m.vard", "t.json", "--json")
        self.assertNotIn("could not check", err)
        return code, json.loads(out)

    def test_check_runs_each_event(self):
        code, out, err = self.run_in({"m.vard": MODEL}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("Events that Vard cannot run yet", out)

    def test_each_call_spells_its_values(self):
        code, found = self.verify(ARGS, [])
        self.assertEqual((code, found["transition"]), (1, "conforms"))
        self.assertEqual(found["effects"], CALLS)

    def test_the_calls_that_the_host_reports_spelled_alike_conform(self):
        code, found = self.verify(ARGS, list(reversed(CALLS)))
        self.assertEqual((code, found["result"]), (0, "conforms"))

    def test_a_call_spelled_otherwise_does_not_conform(self):
        # A set in another order is another call: the host spells it sorted, as the model does.
        other = CALLS[6].replace("{9.5, 10}", "{10, 9.5}")
        code, found = self.verify(ARGS, [*CALLS[:6], other, *CALLS[7:]])
        self.assertEqual(found["result"], "nonconforming")
        self.assertNotEqual(code, 0)

    def test_an_optional_argument_is_absent_where_it_is_missing(self):
        _, found = self.verify(ARGS, [])
        self.assertIn("maybe(absent)", found["effects"])
        _, found = self.verify(ARGS | {"m": {"lo": 1, "hi": "3"}}, [])
        self.assertIn("maybe(Span(lo: 1, hi: 3))", found["effects"])
        self.assertNotIn("maybe(absent)", found["effects"])

    def test_a_json_value_spells_alike_in_a_structure_and_alone(self):
        # The text of a JSON value, keys sorted, in double quotes, wherever it stands.
        _, found = self.verify(ARGS, [])
        (call,) = [c for c in found["effects"] if c.startswith("boxed_json(")]
        text = json.dumps(
            json.dumps(
                {"a": "é", "b": 1},
                separators=(",", ":"),
                sort_keys=True,
                ensure_ascii=False,
            )
        )
        self.assertTrue(call.startswith(f"boxed_json({text}, Holds(j: {text}, "), call)

    def test_an_item_of_a_list_in_the_response_spells_its_list_and_set_fields(self):
        snapshot = {
            "state": {"boxes": {}},
            "host": {},
            "attempt": {"actor": "staff", "event": "answer", "args": {}},
            "after": {"boxes": {}},
            "response": {"out": [{"lo": 1, "tags": [3, 1], "marks": ["b", "a"]}]},
            "effects": [],
        }
        files = {"m.vard": RESPONSE, "t.json": json.dumps(snapshot)}
        _, out, err = self.run_in(files, ".", "verify", "m.vard", "t.json", "--json")
        self.assertNotIn("could not check", err)
        found = json.loads(out)
        call = 'tell(Bag(lo: 1, tags: [3, 1], marks: {"a", "b"}))'
        self.assertEqual(found["effects"], [f"tell_all([{call[5:-1]}])", call])


ERRORS = """\
describe Errors:
    action send(s: Span?)
    action nums(xs: set[decimal(8, 3)])
    action fit(xs: list[Short], ns: set[int], ds: list[int])
    action clear(p: Patch)
    host base: Span?

codes:
    bad blocked

contract p
    actors: staff
    default deny: bad
    events: built, numbers, fits, clears

type Short: text(2)

struct Span:
    n: decimal(3, 0)

struct Box:
    n: int = 7
    xs: list[int] = [1]
    note: text?

input Patch: partial Box

event built(k: int) by staff:
    effects:
        send(base with (n: round(1 / k, 0)))

event numbers(k: int) by staff:
    effects:
        nums({round(1 / k, 3), 2})

event fits(s: text, n: int, d: decimal(3, 1)) by staff:
    effects:
        fit([s], {n + 1}, [d])

event clears() by staff:
    effects:
        clear(Patch(n: absent, xs: absent, note: absent))
"""


class SpellingErrors(ProjectCase):
    def verify(
        self, event: str, args: dict, host: dict | None = None
    ) -> tuple[int, dict]:
        snapshot = {
            "state": {},
            "host": host or {},
            "attempt": {"actor": "staff", "event": event, "args": args},
            "after": {},
            "response": {},
        }
        files = {"m.vard": ERRORS, "t.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", "verify", "m.vard", "t.json", "--json")
        self.assertNotIn("could not check", err)
        return code, json.loads(out)

    def test_check_runs_each_event(self):
        code, out, err = self.run_in({"m.vard": ERRORS}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("Events that Vard cannot run yet", out)

    def test_a_structure_built_on_a_missing_base_reads_its_fields(self):
        # The division by zero of a field that the call would spell is an evaluation error, as under `==`, though the base is missing.
        code, found = self.verify("built", {"k": 0}, {"base": None})
        self.assertEqual(
            (code, found["transition"], found["sites"]), (1, "error", ["m.vard:30"])
        )
        code, found = self.verify("built", {"k": 1}, {"base": None})
        self.assertEqual((code, found["effects"]), (0, ["send(absent)"]))
        code, found = self.verify("built", {"k": 1}, {"base": {"n": "4"}})
        self.assertEqual((code, found["effects"]), (0, ["send(Span(n: 1))"]))

    def test_an_error_in_a_set_of_numbers_is_an_evaluation_error(self):
        code, found = self.verify("numbers", {"k": 0})
        self.assertEqual(
            (code, found["transition"], found["sites"]), (1, "error", ["m.vard:34"])
        )
        code, found = self.verify("numbers", {"k": 4})
        self.assertEqual((code, found["effects"]), (0, ["nums({0.25, 2})"]))

    def test_an_item_that_the_parameter_does_not_hold_is_an_evaluation_error(self):
        for args in (
            {"s": "too long", "n": 1, "d": "1"},
            {"s": "ab", "n": 2147483647, "d": "1"},
            {"s": "ab", "n": 1, "d": "1.5"},
        ):
            with self.subTest(args):
                code, found = self.verify("fits", args)
                self.assertEqual((code, found["transition"]), (1, "error"))
        code, found = self.verify("fits", {"s": "ab", "n": 1, "d": "2"})
        self.assertEqual((code, found["effects"]), (0, ['fit(["ab"], {2}, [2])']))

    def test_a_patch_spells_a_cleared_field_with_a_default_as_the_default(self):
        _, found = self.verify("clears", {})
        self.assertEqual(
            found["effects"], ["clear(Patch(n: 7, xs: [1], note: absent))"]
        )
