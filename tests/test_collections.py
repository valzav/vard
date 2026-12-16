"""Lists and sets as collections, the order of dates and timestamps, and integer literals
outside the 32 bits of an `int`, in application events."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked, times
from vard.parse import CompileError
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

let known = ["a", "b"]
let numbers = [1, 2]

entity Item:
    id: int identity
    tags: set[text]
    labels: list[text] = []
    day: date?
    at: timestamp?

state items: set[Item]

"""
ITEM = {"tags": ["a", "b"], "labels": ["x", "x", "y"]}


def schema_of(tmp: str, body: str) -> Schema:
    path = Path(tmp) / "probe.vard"
    path.write_text(model_file(MODEL + body))
    return Schema(application.load(str(path)))


def rejected(body: str) -> str:
    """The message with which the event `test` does not lower."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            asked.event(Prepared(schema_of(tmp, body)), "test", transition=True)
        except CompileError as e:
            return e.message
    return ""


class Run(unittest.TestCase):
    def answer(
        self,
        body: str,
        args: dict,
        items: dict | None = None,
        host: dict | None = None,
    ) -> dict:
        """The rows that the admission of the attempt gives."""
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, body)
            program = asked.event(Prepared(schema), "test")
            event, file = schema.event("test")
            snap = {
                "state": {"items": {"1": ITEM} if items is None else items},
                "host": host or {},
                "attempt": {"actor": "staff", "event": "test", "args": args},
            }
            rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
            return program.answer(rows, None)

    def codes(self, body: str, args: dict, items: dict | None = None) -> list[str]:
        """The codes that the attempt's admission program reports, one per rule."""
        found = self.answer(body, args, items)
        return sorted(code for code, _ in found["contribution"])


class Collections(Run):
    def test_in_reads_a_set_field(self):
        body = """\
event test(id: int, k: text) by staff:
    requires:
        exists before.items[id] and k in before.items[id].tags  else bad
"""
        self.assertEqual(self.codes(body, {"id": 1, "k": "a"}), [])
        self.assertEqual(self.codes(body, {"id": 1, "k": "z"}), ["bad"])

    def test_not_in_reads_a_set_field(self):
        body = """\
event test(id: int, k: text) by staff:
    requires:
        exists before.items[id] and k not in before.items[id].tags  else bad
"""
        self.assertEqual(self.codes(body, {"id": 1, "k": "z"}), [])
        self.assertEqual(self.codes(body, {"id": 1, "k": "a"}), ["bad"])

    def test_a_set_of_one_record_is_not_the_set_of_another(self):
        body = """\
event test(id: int, k: text) by staff:
    requires:
        exists before.items[id] and k in before.items[id].tags  else bad
"""
        items = {"1": ITEM, "2": {"tags": ["z"], "labels": []}}
        self.assertEqual(self.codes(body, {"id": 1, "k": "z"}, items), ["bad"])
        self.assertEqual(self.codes(body, {"id": 2, "k": "z"}, items), [])

    def test_in_reads_a_list_field_a_binding_and_a_definition(self):
        body = """\
let has(i: Item, k: text) = k in i.labels

event test(id: int, k: text) by staff:
    let:
        item = before.items[id]
    requires:
        exists item and has(item, k)  else bad
"""
        self.assertEqual(self.codes(body, {"id": 1, "k": "y"}), [])
        self.assertEqual(self.codes(body, {"id": 1, "k": "a"}), ["bad"])

    def test_in_reads_a_list_parameter(self):
        body = """\
event test(k: text, kinds: list[text]) by staff:
    requires:
        k in kinds  else bad
"""
        self.assertEqual(self.codes(body, {"k": "a", "kinds": ["a"]}), [])
        self.assertEqual(self.codes(body, {"k": "a", "kinds": ["b"]}), ["bad"])
        self.assertEqual(self.codes(body, {"k": "a", "kinds": []}), ["bad"])

    def test_in_reads_a_definition_of_literals(self):
        body = """\
event test(k: text, n: int) by staff:
    requires:
        k in known  else bad
        n in numbers  else worse
"""
        self.assertEqual(self.codes(body, {"k": "a", "n": 1}), [])
        self.assertEqual(self.codes(body, {"k": "z", "n": 1}), ["bad"])
        self.assertEqual(self.codes(body, {"k": "a", "n": 3}), ["worse"])

    def test_all_holds_for_each_item(self):
        body = """\
event test(kinds: list[text]) by staff:
    requires:
        all k in kinds:
            k in known
        else bad
"""
        self.assertEqual(self.codes(body, {"kinds": []}), [])
        self.assertEqual(self.codes(body, {"kinds": ["a", "b"]}), [])
        self.assertEqual(self.codes(body, {"kinds": ["a", "z"]}), ["bad"])

    def test_all_checks_each_predicate(self):
        body = """\
event test(kinds: list[text]) by staff:
    requires:
        all k in kinds:
            k in known
            k != "b"
        else bad
"""
        self.assertEqual(self.codes(body, {"kinds": ["a"]}), [])
        self.assertEqual(self.codes(body, {"kinds": ["z"]}), ["bad"])
        self.assertEqual(self.codes(body, {"kinds": ["b"]}), ["bad"])

    def test_all_takes_a_where(self):
        body = """\
event test(kinds: list[text]) by staff:
    requires:
        all k in kinds where k != "skip":
            k in known
        else bad
"""
        self.assertEqual(self.codes(body, {"kinds": ["skip", "a"]}), [])
        self.assertEqual(self.codes(body, {"kinds": ["other"]}), ["bad"])

    def test_all_waits_for_what_another_line_establishes(self):
        body = """\
event test(id: int, kinds: list[text]) by staff:
    let:
        item = before.items[id]
    requires:
        exists item  else worse
        all k in kinds:
            k in item.tags
        else bad
"""
        self.assertEqual(self.codes(body, {"id": 2, "kinds": ["a"]}), ["worse"])
        self.assertEqual(self.codes(body, {"id": 1, "kinds": ["z"]}), ["bad"])

    def test_a_snapshot_gives_a_set_as_a_list_of_its_items(self):
        body = """\
event test(id: int) by staff:
    requires:
        id > 0  else bad
"""
        with self.assertRaisesRegex(SnapshotError, "tags must be a list"):
            self.codes(body, {"id": 1}, {"1": {"tags": "a", "labels": []}})
        with self.assertRaisesRegex(SnapshotError, r"tags\[0\] must be a string"):
            self.codes(body, {"id": 1}, {"1": {"tags": [1], "labels": []}})

    def test_an_int_and_a_decimal_are_members_by_value(self):
        for signature, line, inside, outside in (
            (
                "n: int, xs: list[decimal(5, 2)]",
                "n in xs",
                {"n": 2, "xs": ["1.5", "2.00"]},
                {"n": 2, "xs": ["2.01"]},
            ),
            (
                "n: decimal(5, 2), xs: list[int]",
                "n in xs",
                {"n": "2.00", "xs": [1, 2]},
                {"n": "2.5", "xs": [2, 3]},
            ),
            ("n: decimal(5, 2)", "n in numbers", {"n": "2"}, {"n": "2.5"}),
            ("n: decimal(5, 2)", "n in [1, 2]", {"n": "2.0"}, {"n": "1.5"}),
            ("n: int", "n in [1.5, 2.0]", {"n": 2}, {"n": 1}),
            (
                "n: int, xs: list[decimal(5, 2)]",
                "n not in xs",
                {"n": 3, "xs": ["2"]},
                {"n": 2, "xs": ["2.00"]},
            ),
        ):
            with self.subTest(line=line, signature=signature):
                body = (
                    f"event test({signature}) by staff:\n"
                    f"    requires:\n        {line}  else bad\n"
                )
                self.assertEqual(self.codes(body, inside), [])
                self.assertEqual(self.codes(body, outside), ["bad"])

    def test_decimals_are_members_by_value(self):
        body = """\
event test(n: decimal(5, 2), xs: list[decimal(5, 2)]) by staff:
    requires:
        n in xs  else bad
"""
        self.assertEqual(self.codes(body, {"n": "2.50", "xs": ["2.5"]}), [])
        self.assertEqual(self.codes(body, {"n": "2.50", "xs": ["2.51"]}), ["bad"])

    def test_a_whole_record_with_a_set_field_runs_after_the_event(self):
        source = """\
event test(id: int) by staff:
    let:
        item = before.items[id]
    requires:
        exists item  else bad
    ensures:
        after.items[id] == item with (day: absent)
"""
        self.assertEqual(rejected(source), "")


class Frame(unittest.TestCase):
    def verdict(self, after: dict) -> list[str]:
        body = """\
event test(id: int) by staff:
    requires:
        id > 0  else bad
"""
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, body)
            program = asked.event(Prepared(schema), "test", transition=True)
            event, file = schema.event("test")
            snap = {
                "state": {"items": {"1": {"tags": ["a", "b"], "labels": []}}},
                "after": {"items": after},
                "attempt": {"actor": "staff", "event": "test", "args": {"id": 1}},
            }
            rows = app_snapshot.to_relations(
                schema, event, file, snap, program.hosts, transition=True
            )
            found = program.answer(rows, None)
            return sorted(v for v, _ in found["transition"])

    def test_a_set_keeps_its_items_in_any_order(self):
        self.assertEqual(
            self.verdict({"1": {"tags": ["b", "a"], "labels": []}}), ["conforms"]
        )
        self.assertEqual(
            self.verdict({"1": {"tags": ["a", "a", "b"], "labels": []}}), ["conforms"]
        )

    def test_a_set_that_changes_breaks_the_frame(self):
        self.assertEqual(
            self.verdict({"1": {"tags": ["a"], "labels": []}}), ["mismatch"]
        )
        self.assertEqual(
            self.verdict({"1": {"tags": ["a", "b", "c"], "labels": []}}), ["mismatch"]
        )


class Order(Run):
    DAY = """\
event test(a: date, b: date) by staff:
    requires:
        a {op} b  else bad
"""
    AT = """\
event test(a: timestamp, b: timestamp) by staff:
    requires:
        a {op} b  else bad
"""
    TABLE = (
        ("<", (False, True, False)),
        ("<=", (True, True, False)),
        (">", (False, False, True)),
        (">=", (True, False, True)),
    )

    def test_dates_order_by_time(self):
        for op, holds in self.TABLE:
            body = self.DAY.format(op=op)
            pairs = (
                ("2026-11-02", "2026-11-02"),
                ("2026-11-02", "2026-11-03"),
                ("2026-11-03", "2026-11-02"),
            )
            for (a, b), expected in zip(pairs, holds):
                with self.subTest(op=op, a=a, b=b):
                    found = self.codes(body, {"a": a, "b": b})
                    self.assertEqual(found, [] if expected else ["bad"])

    def test_timestamps_order_by_time_whatever_their_form(self):
        pairs = (
            ("2026-11-02T12:00:00Z", "2026-11-02T14:00:00+02:00"),
            ("2026-11-02T12:00:00Z", "2026-11-02T12:00:00.001Z"),
            ("2026-11-02T13:00:00+00:00", "2026-11-02T14:00:00+02:00"),
        )
        for op, holds in self.TABLE:
            body = self.AT.format(op=op)
            for (a, b), expected in zip(pairs, holds):
                with self.subTest(op=op, a=a, b=b):
                    found = self.codes(body, {"a": a, "b": b})
                    self.assertEqual(found, [] if expected else ["bad"])

    def test_a_date_and_a_timestamp_do_not_order(self):
        source = """\
event test(a: date, b: timestamp) by staff:
    requires:
        a < b  else bad
"""
        self.assertNotEqual(rejected(source), "")


class WideLiterals(Run):
    BODY = """\
event test(n: int) by staff:
    requires:
        {left} {op} {right}  else bad
"""

    def test_a_literal_above_every_int_decides_the_comparison(self):
        for op, holds in (
            ("==", False),
            ("!=", True),
            ("<", True),
            ("<=", True),
            (">", False),
            (">=", False),
        ):
            with self.subTest(op):
                body = self.BODY.format(left="n", op=op, right="4294967295")
                found = self.codes(body, {"n": 2**31 - 1})
                self.assertEqual(found, [] if holds else ["bad"])

    def test_the_literal_outside_decides_when_both_sides_are_literals(self):
        for left, op, right, holds in (
            ("1", "<", "4294967295", True),
            ("1", ">", "4294967295", False),
            ("4294967295", ">", "1", True),
            ("4294967295", "<", "1", False),
            ("1", ">", "-4294967295", True),
            ("-4294967295", ">", "1", False),
        ):
            with self.subTest(f"{left} {op} {right}"):
                body = self.BODY.format(left=left, op=op, right=right)
                self.assertEqual(self.codes(body, {"n": 0}), [] if holds else ["bad"])

    def test_a_literal_on_the_left_or_below_every_int(self):
        for left, op, right, holds in (
            ("4294967295", ">", "n", True),
            ("4294967295", "<", "n", False),
            ("n", ">", "-4294967295", True),
            ("n", "<", "-4294967295", False),
            ("-4294967295", "<=", "n", True),
            ("-4294967295", ">=", "n", False),
        ):
            with self.subTest(f"{left} {op} {right}"):
                body = self.BODY.format(left=left, op=op, right=right)
                found = self.codes(body, {"n": 0})
                self.assertEqual(found, [] if holds else ["bad"])

    def test_a_refinement_still_reports_the_rest_of_its_condition(self):
        body = """\
event test(n: int where value >= 0 and value <= 4294967295 else bad) by staff:
    requires:
        n >= 0  else worse
"""
        self.assertEqual(self.codes(body, {"n": 5}), [])
        self.assertEqual(self.codes(body, {"n": -1}), ["bad", "worse"])

    def test_a_snapshot_rejects_an_int_that_does_not_fit(self):
        body = self.BODY.format(left="n", op="<=", right="4294967295")
        with self.assertRaisesRegex(SnapshotError, "32 bits"):
            self.codes(body, {"n": 2**31})

    def test_two_wide_literals_compare_as_numbers(self):
        for left, op, right, holds in (
            ("4294967295", "<", "4294967296", True),
            ("4294967296", "<", "4294967295", False),
            ("-4294967296", "<", "4294967295", True),
            (
                "340282366920938463463374607431768211456",
                "==",
                "340282366920938463463374607431768211456",
                True,
            ),
        ):
            with self.subTest(f"{left} {op} {right}"):
                body = self.BODY.format(left=left, op=op, right=right)
                self.assertEqual(self.codes(body, {"n": 0}), [] if holds else ["bad"])

    def test_a_choice_between_wide_literals_compares_as_a_number(self):
        body = """\
event test(n: int, m: int?) by staff:
    requires:
        (if n == 0 then 4294967296 else 4294967297) > 4294967296  else bad
        (m ?? 4294967296) > n  else worse
"""
        self.assertEqual(self.codes(body, {"n": 0}), ["bad"])
        self.assertEqual(self.codes(body, {"n": 1}), [])
        self.assertEqual(self.codes(body, {"n": 1, "m": 0}), ["worse"])

    def test_a_wide_number_at_the_key_of_a_record_is_an_evaluation_error(self):
        # No record has such a key, and the line does not read that as a missing record: an `int` takes the number (§5.4).
        for key in ("if f then 4294967296 else 1", "v ?? 4294967296"):
            with self.subTest(key):
                body = (
                    "event test(f: bool, v: int?) by staff:\n    requires:\n"
                    f"        missing before.items[{key}]  else bad\n"
                )
                found = self.answer(body, {"f": True}, {})
                self.assertEqual(len(found["eval_error"]), 1)
                self.assertEqual(found["outcome"][0][:2], ("error", "evaluation"))
                within = self.answer(body, {"f": False, "v": 2}, {})
                self.assertEqual(
                    (within["eval_error"], within["contribution"]), ([], [])
                )

    def test_a_wide_number_in_a_key_of_several_fields_is_an_evaluation_error(self):
        model = MODEL.replace(
            "    id: int identity\n", "    id: int identity\n    k: int identity\n"
        )
        body = (
            "event test(f: bool) by staff:\n    requires:\n"
            "        missing before.items[if f then 4294967296 else 1, 1]  else bad\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(model + body))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            event, file = schema.event("test")
            for f, errors in ((True, 1), (False, 0)):
                snap = {
                    "state": {"items": []},
                    "attempt": {"actor": "staff", "event": "test", "args": {"f": f}},
                }
                rows = app_snapshot.to_relations(schema, event, file, snap, {})
                self.assertEqual(len(program.answer(rows, None)["eval_error"]), errors)

    def test_a_wide_number_for_a_host_function_is_an_evaluation_error(self):
        # The other argument is missing, which gives a missing value where every argument fits.
        for given in ("if f then 4294967296 else 1", "v ?? 4294967296"):
            with self.subTest(given):
                body = (
                    "describe Api:\n    host named(n: int, s: text?): text\n\n"
                    "event test(f: bool, v: int?, t: text?) by staff:\n    requires:\n"
                    f"        missing named({given}, t)  else bad\n"
                )
                found = self.answer(body, {"f": True}, host={"named": []})
                self.assertEqual(len(found["eval_error"]), 1)
                within = self.answer(body, {"f": False, "v": 2}, host={"named": []})
                self.assertEqual(
                    (within["eval_error"], within["contribution"]), ([], [])
                )


class Literals(Run):
    def test_a_list_holds_a_number_below_zero_and_a_truth_value(self):
        body = """event test(n: int, d: decimal(4, 1), s: text) by staff:
    requires:
        n in [-2, 3.0]  else bad
        d not in [-1.5, 2.0]  else worse
        contains(s, "a") in [true]  else denied
"""
        self.assertEqual(self.codes(body, {"n": -2, "d": "1.5", "s": "a"}), [])
        self.assertEqual(self.codes(body, {"n": 2, "d": "1.5", "s": "a"}), ["bad"])
        self.assertEqual(self.codes(body, {"n": 3, "d": "-1.5", "s": "a"}), ["worse"])
        self.assertEqual(self.codes(body, {"n": 3, "d": "1.5", "s": "b"}), ["denied"])

    def test_a_whole_number_and_a_decimal_of_one_value_are_one_item_of_a_set(self):
        body = """event test(n: int) by staff:
    requires:
        count(set([1, 1.0, 2])) == n  else bad
"""
        self.assertEqual(self.codes(body, {"n": 2}), [])
        self.assertEqual(self.codes(body, {"n": 3}), ["bad"])

    def test_a_choice_and_a_fallback_are_conditions(self):
        body = """event test(s: text?, flag: bool?) by staff:
    requires:
        contains(s, "a") ?? true  else bad
        if exists s then starts_with(s, "a") else true  else worse
        flag ?? false  else denied
"""
        self.assertEqual(self.codes(body, {"flag": True}), [])
        self.assertEqual(self.codes(body, {"s": "ab", "flag": True}), [])
        self.assertEqual(self.codes(body, {"s": "ba", "flag": True}), ["worse"])
        self.assertEqual(self.codes(body, {"s": "b", "flag": True}), ["bad", "worse"])
        self.assertEqual(self.codes(body, {}), ["denied"])


class Sources(Run):
    def test_a_choice_between_a_record_of_a_host_value_and_a_stored_record(self):
        body = """\
describe Api:
    host seed: set[Item]

event test(f: bool) by staff:
    requires:
        exists before.items[1]  else worse
        all i in seed:
            ((if f then i else before.items[1]).day ?? "2026-03-03") == "2026-01-01"
        else bad
"""
        stored = {"1": {**ITEM, "day": "2026-01-01"}}
        host = {"seed": {"1": {**ITEM, "day": "2026-02-02"}}}
        found = self.answer(body, {"f": False}, stored, host)
        self.assertEqual(found["contribution"], [])
        found = self.answer(body, {"f": True}, stored, host)
        self.assertEqual([code for code, _ in found["contribution"]], ["bad"])

    def test_a_choice_with_a_host_value_of_one_record_keeps_its_two_sources(self):
        head = """\
describe Api:
    host seed: set[Item]
    host chosen: Item
    host ok(i: Item): bool

"""
        nested = """\
event test(f: bool, g: bool) by staff:
    requires:
        exists before.items[1]  else worse
        all i in seed:
            ok(if g then chosen else (if f then i else before.items[1]))
        else bad
"""
        response = """\
event test() by staff:
    returns:
        item: Item?
    ensures:
        LINE
"""
        argument = "a choice between records of two sources as an argument of ok"
        self.assertIn(argument, rejected(head + nested))
        line = "ok(item ?? chosen)"
        self.assertIn(argument, rejected(head + response.replace("LINE", line)))
        # `in` compares identities, whichever source gives the record (§5.1).
        line = "(item ?? chosen) in before.items"
        self.assertEqual(rejected(head + response.replace("LINE", line)), "")


class Times(Run):
    def test_a_literal_is_a_moment_in_a_collection_that_a_line_names(self):
        body = """\
event test(xs: list[timestamp]) by staff:
    requires:
        "2026-01-01T09:30:00+01:00" in xs  else bad
"""
        self.assertEqual(self.codes(body, {"xs": ["2026-01-01T08:30:00Z"]}), [])
        self.assertEqual(self.codes(body, {"xs": ["2026-01-01T09:30:00Z"]}), ["bad"])

    def test_a_literal_in_such_a_collection_is_spelled_as_a_timestamp(self):
        # Python's parser reads a fraction of a minute as one of a second and an
        # offset of minute 60 as an hour; neither is a timestamp, nor is hour 24, nor
        # an offset with a fraction of a second, which hid a time before the year 1.
        for written in (
            "2026-01-01T08:30:00",
            "garbage",
            "2026-01-01T10:05.5Z",
            "2026-01-01T11:00:00+00:60",
            "2026-01-01T24:00:00Z",
            "20260101T100000Z",
            "0001-01-01T00:00:00+00:00:00.5",
        ):
            body = f"""\
event test(xs: list[timestamp]) by staff:
    requires:
        "{written}" in xs  else bad
"""
            with (
                self.subTest(written),
                self.assertRaisesRegex(
                    CompileError, "is not an ISO 8601 timestamp with an offset"
                ),
            ):
                self.codes(body, {"xs": []})

    def test_the_spellings_of_iso_8601_that_name_one_time(self):
        # A snapshot from SQLite or Postgres may write a space, a comma, or an offset
        # of hours alone; each names the same time as the extended form.
        one = times.timestamp("2026-01-01T10:00:00.5Z")
        for written in (
            "2026-01-01 10:00:00.5Z",
            "2026-01-01T10:00:00,5Z",
            "2026-01-01T12:00:00.5+02",
            "2026-01-01T12:00:00.5+0200",
            "2026-01-01T12:00:00.5+02:00:00",
            "2026-01-01 10:00:00.5+00",
        ):
            with self.subTest(written):
                self.assertEqual(times.timestamp(written), one)

    def test_a_timestamp_beyond_the_years_at_the_offset_of_utc(self):
        for written in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"):
            body = f"""\
event test(at: timestamp) by staff:
    requires:
        at != "{written}"  else bad
"""
            with self.subTest(written):
                self.assertIn(
                    f'"{written}" is not within the years 0001 to 9999 at the offset of UTC',
                    rejected(body),
                )

    def test_a_snapshot_names_a_timestamp_beyond_those_years(self):
        body = """\
event test(at: timestamp) by staff:
    requires:
        at != "2026-01-01T00:00:00Z"  else bad
"""
        for written in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"):
            said = re.escape(f"attempt.args.at: {written} is not within the years")
            with self.subTest(written), self.assertRaisesRegex(SnapshotError, said):
                self.codes(body, {"at": written})
        self.assertEqual(self.codes(body, {"at": "0001-01-01T01:00:00+01:00"}), [])


class Equal(Run):
    """`==` and `!=` on two lists and on two sets of values, and a set of values that a `let` names or a call gives."""

    def test_two_lists_are_equal_item_by_item(self):
        body = """\
event test(xs: list[text], ys: list[text]) by staff:
    requires:
        xs == ys  else bad
        xs != ys  else worse
"""
        for xs, ys, codes in (
            (["a", "b"], ["a", "b"], ["worse"]),
            (["a", "b"], ["b", "a"], ["bad"]),
            (["a", "a"], ["a"], ["bad"]),
            (["a"], ["a", "b"], ["bad"]),
            ([], [], ["worse"]),
            ([], ["a"], ["bad"]),
        ):
            with self.subTest(xs=xs, ys=ys):
                self.assertEqual(self.codes(body, {"xs": xs, "ys": ys}), codes)

    def test_a_list_and_a_set_of_a_stored_record(self):
        body = """\
event test(id: int, ls: list[text]) by staff:
    requires:
        exists before.items[id] and before.items[id].labels == ls  else bad
        exists before.items[id] and before.items[id].tags == {"b", "a"}  else worse
"""
        self.assertEqual(self.codes(body, {"id": 1, "ls": ["x", "x", "y"]}), [])
        self.assertEqual(self.codes(body, {"id": 1, "ls": ["x", "y"]}), ["bad"])
        self.assertEqual(self.codes(body, {"id": 1, "ls": ["x", "y", "x"]}), ["bad"])
        items = {"1": {"tags": ["a"], "labels": []}}
        self.assertEqual(self.codes(body, {"id": 1, "ls": []}, items), ["worse"])
        items = {"1": {"tags": ["a", "b", "c"], "labels": []}}
        self.assertEqual(self.codes(body, {"id": 1, "ls": []}, items), ["worse"])

    def test_two_sets_of_two_records(self):
        body = """\
event test(i: int, j: int) by staff:
    requires:
        exists before.items[i] and exists before.items[j] and before.items[i].tags == before.items[j].tags  else bad
"""
        items = {
            "1": ITEM,
            "2": {"tags": ["b", "a"], "labels": []},
            "3": {"tags": ["a"], "labels": []},
        }
        self.assertEqual(self.codes(body, {"i": 1, "j": 2}, items), [])
        self.assertEqual(self.codes(body, {"i": 1, "j": 3}, items), ["bad"])
        self.assertEqual(self.codes(body, {"i": 3, "j": 1}, items), ["bad"])

    def test_an_int_and_a_decimal_are_one_item_by_value(self):
        body = """\
event test(xs: list[int], ys: list[decimal(4, 1)]) by staff:
    requires:
        xs == ys  else bad
        ys != [1, 2.5]  else worse
"""
        self.assertEqual(self.codes(body, {"xs": [1, 2], "ys": ["1.0", "2.0"]}), [])
        self.assertEqual(
            self.codes(body, {"xs": [1, 2], "ys": ["1.0", "2.5"]}), ["bad", "worse"]
        )

    def test_the_set_of_a_list_has_no_order_and_holds_an_item_once(self):
        body = """\
event test(xs: list[int], ys: list[int]) by staff:
    requires:
        set(xs) == set(ys)  else bad
        set(xs) != {1, 2}  else worse
"""
        self.assertEqual(self.codes(body, {"xs": [3, 1, 3], "ys": [1, 3]}), [])
        self.assertEqual(self.codes(body, {"xs": [2, 1], "ys": [1, 1, 2]}), ["worse"])
        self.assertEqual(self.codes(body, {"xs": [3, 1], "ys": [1]}), ["bad"])
        self.assertEqual(self.codes(body, {"xs": [1], "ys": [3, 1]}), ["bad"])

    def test_a_list_of_a_record_that_is_missing_is_no_list(self):
        body = """\
event test(id: int, ls: list[text]) by staff:
    requires:
        before.items[id].labels? == ls  else bad
        before.items[id].tags? == {}  else worse
"""
        self.assertEqual(self.codes(body, {"id": 9, "ls": []}), ["bad", "worse"])
        items = {"1": {"tags": [], "labels": []}}
        self.assertEqual(self.codes(body, {"id": 1, "ls": []}, items), [])

    def test_a_list_that_a_patch_does_not_set_is_no_list(self):
        body = """\
input Patch: partial Item[labels, tags]

event test(p: Patch) by staff:
    requires:
        p.labels? == []  else bad
        p.tags? == {}  else worse
"""
        self.assertEqual(self.codes(body, {"p": {}}), ["bad", "worse"])
        self.assertEqual(self.codes(body, {"p": {"labels": [], "tags": []}}), [])
        self.assertEqual(self.codes(body, {"p": {"labels": ["x"]}}), ["bad", "worse"])

    def test_two_filters_of_values_and_two_lists_of_json(self):
        body = """\
event test(xs: list[int], ys: list[int], js: list[json], ks: list[json]) by staff:
    requires:
        {v in set(xs) where v > 1} == {v in set(ys) where v > 1}  else bad
        js == ks  else worse
"""
        one, other = [{"a": 1, "b": [2]}], [{"b": [2], "a": 1}]
        args = {"xs": [1, 2, 3], "ys": [3, 2], "js": one, "ks": other}
        self.assertEqual(self.codes(body, args), [])
        args = {"xs": [2], "ys": [3], "js": one, "ks": [{"a": 1, "b": [3]}]}
        self.assertEqual(self.codes(body, args), ["bad", "worse"])

    def after(self, text: str, tags: list[str]) -> dict:
        """The rows of the check of the state after `test`, which leaves the labels of item 1 and gives it the tags."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(text))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test", transition=True)
            event, file = schema.event("test")
            snap = {
                "state": {"items": {"1": ITEM}},
                "after": {"items": {"1": ITEM | {"tags": tags}}},
                "response": {},
                "attempt": {"actor": "staff", "event": "test", "args": {}},
            }
            rows = app_snapshot.to_relations(
                schema, event, file, snap, program.hosts, transition=True
            )
            return program.answer(rows, None)

    def test_a_set_that_a_let_names_holds_a_repeated_literal_once(self):
        text = (
            MODEL
            + """\
describe Api:
    action log(n: int)

let logged = {1, 1, 2}

event test() by staff:
    effects:
        all n in logged:
            log(n)
"""
        )
        found = self.after(text, ITEM["tags"])
        self.assertEqual(sorted(v for *_, v in found["effect_arg"]), ["1", "2"])

    def test_a_line_of_transition_compares_two_sets_of_values(self):
        text = (
            MODEL.rstrip("\n")
            + """
    transition:
        all i in before.items where exists after.items[i.id]:
            i.tags == after.items[i.id].tags

event test() by staff:
    requires:
        true  else bad
"""
        )
        # The frame of the state reports the changed tags too.
        for tags, mismatches in ((["b", "a"], 0), (["a"], 2)):
            with self.subTest(tags=tags):
                found = self.after(text, tags)
                self.assertEqual(len(found["mismatch"]), mismatches)

    def test_a_let_names_a_set_of_values_and_a_call_gives_one(self):
        body = """\
let allowed = {"a", "b"}
let among(k: text, these: set[text]) = k in these
let any_of(these: set[text], k: text) = some(x in these where x == k)

event test(k: text) by staff:
    requires:
        k in allowed  else bad
        among(k, {"b", "c"})  else worse
        some(x in allowed where x == k) and any_of(allowed, k)  else denied
        allowed == {"b", "a"}  else denied
"""
        self.assertEqual(self.codes(body, {"k": "b"}), [])
        self.assertEqual(self.codes(body, {"k": "a"}), ["worse"])
        self.assertEqual(self.codes(body, {"k": "c"}), ["bad", "denied"])

    def test_a_line_of_ensures_compares_two_lists(self):
        body = """\
event test(id: int, ls: list[text]) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        before.items[id].labels == ls
"""
        for ls, verdict in ((["x", "x", "y"], "conforms"), (["x", "y"], "mismatch")):
            with self.subTest(ls=ls), tempfile.TemporaryDirectory() as tmp:
                schema = schema_of(tmp, body)
                program = asked.event(Prepared(schema), "test", transition=True)
                event, file = schema.event("test")
                snap = {
                    "state": {"items": {"1": ITEM}},
                    "after": {"items": {"1": ITEM}},
                    "response": {},
                    "attempt": {
                        "actor": "staff",
                        "event": "test",
                        "args": {"id": 1, "ls": ls},
                    },
                }
                rows = app_snapshot.to_relations(
                    schema, event, file, snap, program.hosts, transition=True
                )
                found = program.answer(rows, None)
                self.assertEqual([v for v, _ in found["transition"]], [verdict])

    def test_an_invariant_compares_two_lists(self):
        text = (
            MODEL.rstrip("\n")
            + """
    invariant:
        all i in items:
            i.labels != ["x"]  else bad
            i.tags == {"b", "a"}  else worse
"""
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(text))
            schema = Schema(application.load(str(path)))
            program = asked.state(Prepared(schema))
            for labels, tags, codes in (
                (["x", "x"], ["a", "b"], ["none"]),
                (["x"], ["a", "b"], ["bad"]),
                ([], ["a"], ["worse"]),
            ):
                snap = {"state": {"items": {"1": {"tags": tags, "labels": labels}}}}
                rows = app_snapshot.state_to_relations(schema, snap, program.hosts)
                found = program.answer(rows, None)
                with self.subTest(labels=labels, tags=tags):
                    self.assertEqual([code for _, code, _ in found["outcome"]], codes)

    def test_two_lists_of_structures_compare_item_by_item(self):
        body = """\
struct Pair:
    n: int
    d: decimal(4, 2)?

event test(ps: list[Pair], qs: list[Pair]) by staff:
    requires:
        ps == qs  else bad
        ps != qs  else worse
"""
        one, two = {"n": 1, "d": "1.50"}, {"n": 2}
        for ps, qs, codes in (
            ([one, two], [{"d": "1.5", "n": 1}, two], ["worse"]),
            ([one, two], [two, one], ["bad"]),
            ([one, one], [one], ["bad"]),
            ([one], [{"n": 1}], ["bad"]),
            ([], [], ["worse"]),
        ):
            with self.subTest(ps=ps, qs=qs):
                self.assertEqual(self.codes(body, {"ps": ps, "qs": qs}), codes)

    def test_two_lists_of_records_do_not_compare(self):
        body = """\
event test(ps: list[Item], qs: list[Item]) by staff:
    requires:
        ps == qs  else bad
"""
        self.assertIn("`==` on two lists does not lower yet", rejected(body))


PAIRS = """\
entity Pair:
    a: int identity
    b: int identity

state pairs: set[Pair]

describe Source:
    host seen(n: int): bool

let next(n: int) = n + 1

let held(k: decimal(8, 0)) = exists items[k]

let kept(k: decimal(4, 1)) = exists items[k]

"""
REFUSED_KEY = (
    "a number that may have decimal places as the key of an int does not lower yet"
)


class Computed(unittest.TestCase):
    """A number that a line computes where an `int` is read: as the key of a record and as an argument of a host function."""

    def rows(
        self, line: str, args: dict, after: dict | None = None, lets: str = ""
    ) -> dict:
        """The rows of an attempt of `test`, whose one line is given, on the items 1 and 6 and the pair of 1 and 6."""
        text = MODEL + PAIRS + "event test(n: int, d: decimal(4, 1)) by staff:\n"
        text += f"{lets}    {'requires' if after is None else 'ensures'}:\n"
        text += f"        {line}\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(text))
            schema = Schema(application.load(str(path)))
            checked = after is not None
            program = asked.event(Prepared(schema), "test", transition=checked)
            event, file = schema.event("test")
            state = {"items": {"1": ITEM, "6": ITEM}, "pairs": [{"a": 1, "b": 6}]}
            snap: dict = {
                "state": state,
                "host": {"seen": [[6, True], [7, False]]},
                "attempt": {"actor": "staff", "event": "test", "args": args},
            }
            if after is not None:
                snap |= {"after": state | after, "response": {}}
            rows = app_snapshot.to_relations(
                schema, event, file, snap, program.hosts, transition=checked
            )
            return program.answer(rows, None)

    def said(self, line: str) -> str:
        try:
            self.rows(line, {"n": 5, "d": "6.0"})
        except CompileError as refused:
            return refused.message
        return ""

    def test_a_whole_number_that_a_line_computes_is_the_key_of_a_record(self):
        for key in (
            "n + 1",
            "n * 2 - 4",
            "-(0 - n) + 1",
            "min(n + 1, 9)",
            "count(before.items) + n - 1",
            "round(d, 0)",
            "round(n / 2, 0) + 3",
            "if n > 0 then n + 1 else 1",
            "next(n)",
        ):
            for n, codes in ((5, []), (9, ["bad"])):
                with self.subTest(key, n=n):
                    line = f"exists before.items[{key}]  else bad"
                    d = "6.0" if n == 5 else "7.4"
                    found = self.rows(line, {"n": n, "d": d})
                    self.assertEqual(found["eval_error"], [])
                    self.assertEqual([c for c, _ in found["contribution"]], codes)
        # A decimal literal without decimal places is the whole number.
        found = self.rows("exists before.items[6.0]  else bad", {"n": 0, "d": "0.0"})
        self.assertEqual(found["contribution"], [])

    def test_a_key_of_several_values_takes_a_computed_one(self):
        line = "exists before.pairs[n - 4, n + 1]  else bad"
        for n, codes in ((5, []), (4, ["bad"])):
            with self.subTest(n=n):
                found = self.rows(line, {"n": n, "d": "0.0"})
                self.assertEqual([c for c, _ in found["contribution"]], codes)

    def test_a_decimal_without_decimal_places_is_a_key_through_a_definition(self):
        for n, codes in ((5, []), (4, ["bad"])):
            with self.subTest(n=n):
                found = self.rows("held(n + 1)  else bad", {"n": n, "d": "0.0"})
                self.assertEqual([c for c, _ in found["contribution"]], codes)

    def test_a_computed_number_is_an_argument_of_a_host_function(self):
        for line, n, codes in (
            ("seen(n + 1)  else bad", 5, []),
            ("seen(n + 1)  else bad", 6, ["bad"]),
            ("seen(round(d, 0))  else bad", 5, []),
        ):
            with self.subTest(line, n=n):
                found = self.rows(line, {"n": n, "d": "6.4"})
                self.assertEqual(found["eval_error"], [])
                self.assertEqual([c for c, _ in found["contribution"]], codes)
        # No row of the host function for the number is an evaluation error.
        found = self.rows("seen(n + 1)  else bad", {"n": 1, "d": "0.0"})
        self.assertEqual(len(found["eval_error"]), 1)

    def test_a_computed_key_beyond_32_bits_is_an_evaluation_error(self):
        for line in (
            "exists before.items[n + 1]  else bad",
            "exists before.pairs[1, n + 1]  else bad",
            "seen(n + 1)  else bad",
        ):
            with self.subTest(line):
                found = self.rows(line, {"n": 2147483647, "d": "0.0"})
                self.assertEqual(len(found["eval_error"]), 1)
                self.assertEqual([c for c, _, _ in found["outcome"]], ["error"])

    def test_a_defining_line_states_the_record_of_a_computed_key(self):
        line = "after.items[n + 1] == Item(id: n + 1, tags: {})"
        made = {"tags": [], "labels": []}
        for after, said in (
            ({"items": {"1": ITEM, "6": ITEM, "7": made}}, "conforms"),
            ({"items": {"1": ITEM, "6": ITEM, "8": made}}, "mismatch"),
            ({}, "mismatch"),
        ):
            with self.subTest(after):
                found = self.rows(line, {"n": 6, "d": "0.0"}, after)
                self.assertEqual({row[0] for row in found["transition"]}, {said})

    def test_a_key_that_may_have_decimal_places_does_not_run(self):
        for key in (
            "n / 2",
            "d",
            "d * 1",
            "6.5",
            "n / 5 + 5",
            "if n > 0 then d else 1",
        ):
            with self.subTest(key):
                line = f"exists before.items[{key}]  else bad"
                self.assertIn(REFUSED_KEY, self.said(line))
        self.assertIn(REFUSED_KEY, self.said("exists before.pairs[1, d]  else bad"))
        # The check does not count the places of an item of a collection that a line writes out.
        line = "some(k in {1.5} where exists before.items[k])  else bad"
        self.assertIn(REFUSED_KEY, self.said(line))

    def test_a_key_is_refused_at_its_own_line_after_the_keys_before_it(self):
        line = "exists before.pairs[\n            {},\n            n / 2\n        ]  else bad"
        with self.assertRaises(CompileError) as refused:
            self.rows(line.format(1), {"n": 5, "d": "0.0"})
        self.assertIn(REFUSED_KEY, refused.exception.message)
        first = len((MODEL + PAIRS).splitlines()) + 3
        self.assertEqual(refused.exception.line - first, 2)
        self.assertIn("does not fit the 32 bits", self.said(line.format(2147483648)))

    def test_a_decimal_literal_beyond_32_bits_is_refused_as_an_int_literal_is(self):
        for line in (
            "missing before.items[2147483648.0]  else bad",
            "missing before.items[-2147483649.0]  else bad",
            "missing before.pairs[1, 2147483648.0]  else bad",
            "seen(2147483648.0)  else bad",
        ):
            with self.subTest(line):
                self.assertIn("does not fit the 32 bits of an int", self.said(line))

    def test_a_literal_that_a_call_gives_a_decimal_parameter_is_a_key(self):
        # The parameter may have a decimal place, so the key is refused for a value that a call computes. An integer that a call writes ran before a computed key did, and it still names a record.
        for line, codes in (("kept(6)  else bad", []), ("kept(7)  else bad", ["bad"])):
            with self.subTest(line):
                found = self.rows(line, {"n": 0, "d": "0.0"})
                self.assertEqual([c for c, _ in found["contribution"]], codes)
        for line in (
            "kept(n + 1)  else bad",
            "kept(d)  else bad",
            "kept(6.5)  else bad",
        ):
            with self.subTest(line):
                self.assertIn(REFUSED_KEY, self.said(line))

    def test_the_variable_of_a_quantifier_is_not_a_name_of_the_event(self):
        # `k` names the parameter n of the event, an `int`, and not the item of the list.
        line = (
            "all n in [0.5, 1.5]:\n            exists before.items[k]\n        else bad"
        )
        for n, codes in ((6, []), (5, ["bad"])):
            with self.subTest(n=n):
                found = self.rows(line, {"n": n, "d": "0.0"}, lets="    let k = n\n")
                self.assertEqual({c for c, _ in found["contribution"]}, set(codes))

    def test_an_identity_that_refers_to_its_own_entity_checks(self):
        text = (
            "codes:\n    bad  blocked\n\n"
            "entity Node:\n    id: Node identity\n\nstate nodes: set[Node]\n\n"
            "let has(nodes: set[Node], n: Node) = exists nodes[n]\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(text))
            self.assertEqual(application.check(application.load(str(path))), [])


if __name__ == "__main__":
    unittest.main()
