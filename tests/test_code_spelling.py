"""A reference to a code spells an argument that is a struct, an input, a field group, a list, a set of values other than records, or a value of an enum with fields as a call of an effect does (docs/language-reference.md §4.13), and `vard decide --json` gives its value in the form that a snapshot gives a value of its type (docs/cli.md, `arguments`)."""

from __future__ import annotations

import json

from test_project import ProjectCase

MODEL = """\
describe Probe

codes:
    bad blocked
    spanned(s: Span, m: Span?)  blocked
    planned(p: Plan, ps: list[Plan])  blocked
    many(xs: list[int], ys: set[text], ss: set[Span], ds: set[decimal(4, 1)])  blocked
    patched(b: BoxPatch, t: Box.terms)  blocked
    held(j: json, h: Holds)  blocked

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

struct Holds:
    j: json
    on: bool
    tags: set[text]

state boxes: set[Box]

event go(k: int, s: Span, m: Span?, p: Plan, xs: list[int], ys: set[text], ss: set[Span], ds: set[decimal(4, 1)], b: BoxPatch, j: json) by staff:
    requires:
        k != 1  else spanned(s, m)
        k != 2  else planned(p, [p, "free", Plan.paid(seats: 2)])
        k != 3  else many(xs, ys, ss, ds)
        k != 4  else patched(b, Box.terms(tax: 5.5, days: 3))
        k != 5  else held(j, Holds(j: j, on: k == 5, tags: ys))
        k != 6  else spanned(Span(lo: 1, hi: round(1 / (k - 6), 2)), m)
"""

ARGS = {
    "s": {"lo": 1, "hi": "2.50", "note": 'a"b', "tag": "b"},
    "p": {"paid": {"seats": 3, "span": {"lo": 4, "hi": "0.5"}}},
    "xs": [3, 1, 3],
    "ys": ["b", "a", "b"],
    "ss": [{"lo": 2, "hi": "1"}, {"lo": 1, "hi": "9"}, {"lo": 2, "hi": "1.0"}],
    "ds": ["10", "9.5", "9.50"],
    "b": {"n": 7, "absent": ["note"]},
    "j": {"b": [1, 2], "a": "é"},
}


class CodeSpelling(ProjectCase):
    def decide(self, k: int) -> tuple[int, dict, str]:
        snapshot = {
            "state": {"boxes": {}},
            "attempt": {"actor": "staff", "event": "go", "args": {"k": k, **ARGS}},
        }
        files = {"m.vard": MODEL, "t.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", "decide", "m.vard", "t.json", "--json")
        return code, json.loads(out), err

    def values(self, k: int) -> dict:
        code, found, err = self.decide(k)
        self.assertNotIn("could not decide", err)
        self.assertEqual((code, found["decision"]), (2, "refused"), found)
        (entry,) = found["arguments"]
        return entry["values"]

    def test_check_runs_the_event(self):
        code, out, err = self.run_in({"m.vard": MODEL}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("Events that Vard cannot run yet", out)

    def test_a_struct_is_an_object_of_its_fields_and_a_missing_one_is_null(self):
        self.assertEqual(
            self.values(1),
            {"s": {"lo": 1, "hi": "2.5", "note": 'a"b', "tag": "b"}, "m": None},
        )

    def test_a_value_of_an_enum_with_fields_is_an_object_of_one_member(self):
        paid = {"paid": {"seats": 3, "span": {"lo": 4, "hi": "0.5"}}}
        self.assertEqual(
            self.values(2),
            {"p": paid, "ps": [paid, "free", {"paid": {"seats": 2}}]},
        )

    def test_a_list_keeps_its_order_and_a_set_holds_each_item_once_in_order(self):
        self.assertEqual(
            self.values(3),
            {
                "xs": [3, 1, 3],
                "ys": ["a", "b"],
                "ss": [{"lo": 1, "hi": "9"}, {"lo": 2, "hi": "1"}],
                "ds": ["9.5", "10"],
            },
        )

    def test_a_patch_names_the_fields_that_it_clears_and_a_group_is_its_fields(self):
        self.assertEqual(
            self.values(4),
            {"b": {"n": 7, "absent": ["note"]}, "t": {"tax": "5.5", "days": 3}},
        )

    def test_a_json_value_is_its_value_and_a_set_field_is_in_order(self):
        j = {"a": "é", "b": [1, 2]}
        h = {"j": j, "on": True, "tags": ["a", "b"]}
        self.assertEqual(self.values(5), {"j": j, "h": h})

    def test_an_error_in_a_field_of_an_argument_is_an_evaluation_error(self):
        # The line reads the argument, so the division by zero in a field that it builds decides the attempt (§5.4).
        code, _, err = self.decide(6)
        self.assertEqual(code, 2)
        self.assertIn("could not decide: an evaluation error at m.vard:56", err)


ODD = """\
describe Odd

codes:
    bad blocked
    named(s: Named, l: Listed)  blocked
    failed(xs: list[int])  blocked

contract p
    actors: staff
    default deny: bad
    events: go, all_of

struct Part:
    n: int

struct Named:
    absent: text
    x: text?

struct Listed:
    absent: list[Part]

event go(s: Named, l: Listed) by staff:
    requires:
        false  else named(s, l)

event all_of(n: int, xs: list[int]) by staff:
    requires:
        all x in xs:
            x > n
        else failed([round(1 / n, 0)])
"""


class OddFields(ProjectCase):
    def decide(self, event: str, args: dict) -> tuple[int, dict]:
        snapshot = {
            "state": {},
            "attempt": {"actor": "staff", "event": event, "args": args},
        }
        files = {"m.vard": ODD, "t.json": json.dumps(snapshot)}
        code, out, _ = self.run_in(files, ".", "decide", "m.vard", "t.json", "--json")
        return code, json.loads(out)

    def test_a_field_named_absent_of_a_struct_is_a_field(self):
        # Only a patch lists the fields that it clears under `absent`.
        args = {"s": {"absent": "x"}, "l": {"absent": [{"n": 42}]}}
        code, found = self.decide("go", args)
        self.assertEqual((code, found["decision"]), (2, "refused"), found)
        (entry,) = found["arguments"]
        self.assertEqual(entry["values"], args)

    def test_an_error_in_an_int_item_is_an_evaluation_error_of_the_line(self):
        code, found = self.decide("all_of", {"n": 0, "xs": [0, 0]})
        self.assertEqual((code, found["decision"]), (2, "error"), found)
        self.assertEqual(found["sites"], ["m.vard:29"])
