"""Host functions whose parameters no snapshot can list, in the lowering of application
events: a read of an argument without a row is an evaluation error (docs/language-reference.md
§4.13). Also `some` and `no`, a bool field as a condition, and the length of a list."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked
from vard.prepared import Prepared
from vard.schema import Schema
from vard.snapshot import SnapshotError

MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked
    worse   blocked

entity Item:
    id: int identity
    name: text
    open: bool = false

state items: set[Item]

describe Host:
    host secret(s: text): bool
    host space(s: text): text
    host later(t: timestamp, n: int): timestamp
    host scaled(d: decimal(5, 2)): int
    host named(i: Item, s: text): bool
    host flagged(b: bool): bool

"""
ITEM = {"1": {"name": "a", "open": True}}


def schema_of(tmp: str, body: str) -> Schema:
    path = Path(tmp) / "probe.vard"
    path.write_text(model_file(MODEL + body))
    return Schema(application.load(str(path)))


def run(body: str, args: dict, host: dict, items: dict | None = None) -> list:
    """The outcome rows of the attempt: (form, code)."""
    with tempfile.TemporaryDirectory() as tmp:
        schema = schema_of(tmp, body)
        program = asked.event(Prepared(schema), "test")
        event, file = schema.event("test")
        snap = {
            "state": {"items": ITEM if items is None else items},
            "host": host,
            "attempt": {"actor": "staff", "event": "test", "args": args},
        }
        rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
        found = program.answer(rows, None)
        return sorted((form, code) for form, code, *_ in found["outcome"])


ADMITTED = [("admitted", "none")]
REFUSED = [("blocked", "bad")]
ERROR = [("error", "evaluation")]


class Reads(unittest.TestCase):
    NOT_SECRET = """\
event test(s: text) by staff:
    requires:
        not secret(s)  else bad
"""

    def test_a_row_gives_the_value(self):
        self.assertEqual(
            run(self.NOT_SECRET, {"s": "a"}, {"secret": [["a", False]]}), ADMITTED
        )
        self.assertEqual(
            run(self.NOT_SECRET, {"s": "a"}, {"secret": [["a", True]]}), REFUSED
        )

    def test_a_read_without_a_row_is_an_error_and_never_an_admission(self):
        self.assertEqual(run(self.NOT_SECRET, {"s": "a"}, {"secret": []}), ERROR)
        self.assertEqual(
            run(self.NOT_SECRET, {"s": "a"}, {"secret": [["b", False]]}), ERROR
        )

    def test_a_read_without_a_row_beats_a_refusal(self):
        body = """\
event test(s: text) by staff:
    requires:
        s != "a"  else worse
        not secret(s)  else bad
"""
        self.assertEqual(run(body, {"s": "a"}, {"secret": []}), ERROR)

    def test_a_read_that_no_line_needs_is_no_error(self):
        body = """\
event test(s: text, flag: bool) by staff:
    requires:
        when flag:
            not secret(s)  else bad
"""
        args = {"s": "a", "flag": False}
        self.assertEqual(run(body, args, {"secret": []}), ADMITTED)
        args = {"s": "a", "flag": True}
        self.assertEqual(run(body, args, {"secret": []}), ERROR)

    def test_a_read_for_each_item_of_a_list(self):
        body = """\
event test(xs: list[text]) by staff:
    requires:
        all x in xs:
            not secret(x)
        else bad
"""
        rows = {"secret": [["a", False]]}
        self.assertEqual(run(body, {"xs": ["a"]}, rows), ADMITTED)
        self.assertEqual(run(body, {"xs": []}, {"secret": []}), ADMITTED)
        self.assertEqual(run(body, {"xs": ["a", "b"]}, rows), ERROR)

    def test_a_read_in_a_refinement_of_a_parameter(self):
        body = """\
event test(s: text where space(value) == "user" else bad) by staff:
    requires:
        s != ""  else worse
"""
        self.assertEqual(run(body, {"s": "a"}, {"space": [["a", "user"]]}), ADMITTED)
        self.assertEqual(run(body, {"s": "a"}, {"space": [["a", "other"]]}), REFUSED)
        self.assertEqual(run(body, {"s": "a"}, {"space": []}), ERROR)

    def test_a_read_in_a_filter_of_some(self):
        body = """\
event test() by staff:
    requires:
        some(i in before.items where not secret(i.name))  else bad
"""
        self.assertEqual(run(body, {}, {"secret": [["a", False]]}), ADMITTED)
        self.assertEqual(run(body, {}, {"secret": [["a", True]]}), REFUSED)
        self.assertEqual(run(body, {}, {"secret": []}), ERROR)

    def test_an_argument_matches_in_its_canonical_form(self):
        body = """\
event test(t: timestamp, d: decimal(5, 2)) by staff:
    requires:
        later(t, 60) > t  else bad
        scaled(d) == 1  else worse
"""
        args = {"t": "2026-11-02T12:00:00Z", "d": "2.50"}
        host = {
            "later": [["2026-11-02T14:00:00+02:00", 60, "2026-11-02T12:01:00Z"]],
            "scaled": [["2.5", 1]],
        }
        self.assertEqual(run(body, args, host), ADMITTED)

    def test_an_int_argument_of_a_decimal_parameter_matches(self):
        body = """\
event test(n: int) by staff:
    requires:
        scaled(n) == 1  else bad
"""
        self.assertEqual(run(body, {"n": 2}, {"scaled": [["2.00", 1]]}), ADMITTED)

    def test_an_int_argument_that_a_line_computes_matches(self):
        # The row holds the number 60, and the line computes it for the field that the argument reads.
        body = """\
event test(t: timestamp, n: int) by staff:
    let item = Item(id: n + 1, name: "a")
    requires:
        later(t, item.id) > t  else bad
"""
        args = {"t": "2026-11-02T12:00:00Z", "n": 59}
        host = {"later": [["2026-11-02T12:00:00Z", 60, "2026-11-02T12:01:00Z"]]}
        self.assertEqual(run(body, args, host), ADMITTED)
        self.assertEqual(run(body, {**args, "n": 58}, host), ERROR)

    def test_two_rows_for_one_argument_are_rejected(self):
        with self.assertRaisesRegex(SnapshotError, "repeats the arguments"):
            run(self.NOT_SECRET, {"s": "a"}, {"secret": [["a", True], ["a", False]]})

    def test_a_function_that_the_snapshot_omits_is_rejected(self):
        with self.assertRaisesRegex(SnapshotError, "required: event test reads it"):
            run(self.NOT_SECRET, {"s": "a"}, {})

    def test_a_row_with_the_wrong_type_is_rejected(self):
        with self.assertRaisesRegex(SnapshotError, "must be a string"):
            run(self.NOT_SECRET, {"s": "a"}, {"secret": [[1, False]]})

    def test_a_record_parameter_is_still_checked_beside_a_text_one(self):
        body = """\
event test(id: int, s: text) by staff:
    let:
        i = before.items[id]
    requires:
        exists i and named(i, s)  else bad
"""
        args = {"id": 1, "s": "a"}
        self.assertEqual(run(body, args, {"named": [[1, "a", True]]}), ADMITTED)
        self.assertEqual(run(body, args, {"named": []}), ERROR)
        with self.assertRaisesRegex(SnapshotError, "not an argument it takes"):
            run(body, args, {"named": [[9, "a", True]]})

    def test_a_table_over_a_closed_domain_stays_complete(self):
        body = """\
event test(b: bool) by staff:
    requires:
        flagged(b)  else bad
"""
        with self.assertRaisesRegex(SnapshotError, "gives no value"):
            run(body, {"b": True}, {"flagged": [[True, True]]})

    def test_a_list_parameter_of_a_host_function_reads_the_row_of_the_list(self):
        source = """\
describe More:
    host many(xs: list[text]): bool

event test(xs: list[text]) by staff:
    requires:
        many(xs)  else bad
"""
        # The row of a list holds its items in order, and an argument without a row is an evaluation error.
        host = {"many": [[["a", "b"], True], [["b", "a"], False]]}
        self.assertEqual(run(source, {"xs": ["a", "b"]}, host), ADMITTED)
        self.assertEqual(run(source, {"xs": ["b", "a"]}, host), REFUSED)
        self.assertEqual(run(source, {"xs": ["a"]}, host), ERROR)


class Elsewhere(unittest.TestCase):
    def test_a_loaded_state_reports_a_read_without_a_row(self):
        body = """\
state tagged: set[Tag]
    invariant:
        all t in tagged:
            not secret(t.name)  else bad

entity Tag:
    id: int identity
    name: text
"""
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, body)
            program = asked.state(Prepared(schema))

            def outcome(rows: list) -> list:
                snap = {
                    "state": {"items": {}, "tagged": {"1": {"name": "a"}}},
                    "host": {"secret": rows},
                }
                given = app_snapshot.state_to_relations(schema, snap, program.hosts)
                found = program.answer(given, None)
                return sorted(form for form, *_ in found["outcome"])

            self.assertEqual(outcome([["a", False]]), ["valid"])
            self.assertEqual(outcome([]), ["error"])

    def test_a_postcondition_reports_a_read_without_a_row(self):
        body = """\
event test(id: int, s: text) by staff:
    let:
        i = before.items[id]
    requires:
        exists i  else bad
    ensures:
        after.items[id] == i with (name: space(s))
"""
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, body)
            program = asked.event(Prepared(schema), "test", transition=True)
            event, file = schema.event("test")

            def verdict(rows: list) -> list:
                snap = {
                    "state": {"items": ITEM},
                    "after": {"items": {"1": {"name": "n", "open": True}}},
                    "host": {"space": rows},
                    "attempt": {
                        "actor": "staff",
                        "event": "test",
                        "args": {"id": 1, "s": "a"},
                    },
                }
                given = app_snapshot.to_relations(
                    schema, event, file, snap, program.hosts, transition=True
                )
                found = program.answer(given, None)
                return sorted(v for v, _ in found["transition"])

            self.assertEqual(verdict([["a", "n"]]), ["conforms"])
            self.assertEqual(verdict([["a", "other"]]), ["mismatch"])
            self.assertEqual(verdict([]), ["error"])


class Conditions(unittest.TestCase):
    def test_some_and_not_some(self):
        some = """\
event test(xs: list[text]) by staff:
    requires:
        some(x in xs where x == "a")  else bad
"""
        self.assertEqual(run(some, {"xs": ["b", "a"]}, {}), ADMITTED)
        self.assertEqual(run(some, {"xs": ["b"]}, {}), REFUSED)
        self.assertEqual(run(some, {"xs": []}, {}), REFUSED)
        none = some.replace("some(", "not some(")
        self.assertEqual(run(none, {"xs": ["b", "a"]}, {}), REFUSED)
        self.assertEqual(run(none, {"xs": ["b"]}, {}), ADMITTED)
        self.assertEqual(run(none, {"xs": []}, {}), ADMITTED)

    def test_some_without_a_where_reads_any_item(self):
        body = """\
event test(xs: list[text]) by staff:
    requires:
        some(x in xs)  else bad
"""
        self.assertEqual(run(body, {"xs": ["a"]}, {}), ADMITTED)
        self.assertEqual(run(body, {"xs": []}, {}), REFUSED)

    def test_a_bool_field_is_a_condition(self):
        body = """\
event test(id: int) by staff:
    requires:
        exists before.items[id] and before.items[id].open  else bad
"""
        self.assertEqual(run(body, {"id": 1}, {}), ADMITTED)
        closed = {"1": {"name": "a", "open": False}}
        self.assertEqual(run(body, {"id": 1}, {}, closed), REFUSED)
        self.assertEqual(run(body, {"id": 2}, {}), REFUSED)

    def test_a_lists_length_counts_repeats_and_its_set_does_not(self):
        body = """\
event test(xs: list[text], n: int) by staff:
    requires:
        count(xs) == n  else bad
        count(set(xs)) == 1  else worse
"""
        self.assertEqual(run(body, {"xs": ["a", "a"], "n": 2}, {}), ADMITTED)
        self.assertEqual(run(body, {"xs": ["a", "a"], "n": 1}, {}), REFUSED)
        self.assertEqual(
            run(body, {"xs": ["a", "b"], "n": 2}, {}), [("blocked", "worse")]
        )


if __name__ == "__main__":
    unittest.main()
