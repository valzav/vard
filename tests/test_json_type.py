"""`json`, an opaque value: its checks, its snapshot form, and what an event decides by
it."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked, compare, db_snapshot
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema
from vard.snapshot import SnapshotError

MODEL = """\
contract probe
    actors: staff
    default deny: not_permitted

codes:
    not_permitted blocked
    gone blocked
    differs blocked

entity Action:
    id: int identity
    note: text
    data: json
    result: json?

state actions: set[Action]

describe Host:
    host fallback: json
    action record(a: Action, payload: json?)

event finish(id: int, payload: json) by staff:
    requires:
        exists before.actions[id]  else gone
    ensures:
        after.actions[id] == before.actions[id] with (result: payload)

event repeat(id: int, payload: json) by staff:
    requires:
        exists before.actions[id]  else gone
        exists before.actions[id].result  else gone
        before.actions[id].result == payload  else differs

event from_host(id: int) by staff:
    requires:
        exists before.actions[id]  else gone
        before.actions[id].result? == fallback  else differs

event note_only(id: int, note: text) by staff:
    requires:
        exists before.actions[id]  else gone
    ensures:
        after.actions[id] == before.actions[id] with (note: note)
    effects:
        record(before.actions[id], before.actions[id].data)
"""


def problems(extra: str) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(model_file(MODEL + extra))
        return [d.message for d in application.check(application.load(str(path)))]


class Checking(unittest.TestCase):
    def test_a_model_with_json_checks(self):
        self.assertEqual(problems(""), [])

    def refused(self, body: str, fragment: str) -> None:
        found = problems(f"\nlet f(a: json, b: json, n: text) = {body}\n")
        self.assertTrue(any(fragment in p for p in found), found)

    def test_two_values_compare(self):
        self.assertEqual(problems("\nlet f(a: json, b: json) = a == b or a != b\n"), [])

    def test_a_value_does_not_compare_with_a_text(self):
        self.refused('a == "ok"', "cannot compare json with text")
        self.refused("a == n", "cannot compare json with text")

    def test_a_value_has_no_order(self):
        self.refused("a < b", "compares numbers, dates, or timestamps, not json")

    def test_a_value_has_no_fields(self):
        self.refused('a.status == "ok"', "json has no field status")

    def test_a_value_has_no_items(self):
        self.refused('a["status"] == "ok"', "`[...]` reads a collection, not json")
        self.refused("some(x in a where x == b)", "`in` needs a collection, not json")
        self.refused(
            "not some(x in a where x == b)", "`in` needs a collection, not json"
        )
        self.refused("count({x in a where x == b}) > 0", "`in` needs a collection")
        self.refused("sum(1 for x in a) > 0", "`in` needs a collection, not json")

    def test_every_form_of_all_needs_a_collection(self):
        found = problems(
            "\nevent go(a: json) by staff:\n"
            "    requires:\n"
            "        all x in a:\n"
            "            exists x\n"
            "        else gone\n"
        )
        self.assertTrue(any("`in` needs a collection" in p for p in found), found)

    def test_a_value_takes_no_with(self):
        self.refused(
            'if a == b then a with (status: "ok") else a', "`with` does not update json"
        )

    def test_a_text_is_no_value(self):
        found = problems('\nstruct Bad:\n    x: json = "ok"\n')
        self.assertTrue(any("is json, not text" in p for p in found), found)

    def test_a_value_is_no_text_argument(self):
        found = problems("\nlet f(n: text) = n\nlet g(a: json) = f(a) == a\n")
        self.assertTrue(any("is text, not json" in p for p in found), found)

    def test_a_value_is_no_field_of_a_key(self):
        found = problems("\nentity Bad:\n    x: json identity\n")
        self.assertIn("identity field Bad.x cannot hold json", found)

    def test_a_value_takes_no_length_bound(self):
        with self.assertRaises(CompileError) as raised:
            problems("\nstruct Bad:\n    x: json(5)\n")
        self.assertEqual(
            raised.exception.message, "only text takes a length, as `text(5)`"
        )

    def test_every_scalar_has_no_fields(self):
        found = problems('\nlet f(n: text, i: int) = n.size == "a" or i.size == 1\n')
        self.assertIn("text has no field size", found)
        self.assertIn("number has no field size", found)


def action(result=None) -> dict:
    record: dict = {"note": "n", "data": {"p": 1, "q": 2}}
    if result is not None:
        record["result"] = result
    return record


class Lowering(unittest.TestCase):
    def run_event(self, event, args, before, after=None, hosts=None):
        """The codes of an attempt, or "none"; and the verdicts of the
        state after it when `after` is given."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            transition = after is not None
            program = asked.event(Prepared(schema), event, transition=transition)
            decl, file = schema.event(event)
            snap: dict = {
                "state": {"actions": before},
                "attempt": {"actor": "staff", "event": event, "args": args},
            }
            if hosts is not None:
                snap["host"] = hosts
            if transition:
                snap["after"] = {"actions": after}
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=transition
            )
            tables = program.answer(rows, None)
            codes = sorted(code for _, code, _ in tables["outcome"])
            verdict = sorted(v for v, *_ in tables.get("transition", []))
            return codes, verdict

    def test_two_objects_compare_whatever_the_order_of_their_keys(self):
        codes, _ = self.run_event(
            "repeat",
            {"id": 1, "payload": {"b": 2, "a": {"d": 4, "c": 3}}},
            {"1": action({"a": {"c": 3, "d": 4}, "b": 2})},
        )
        self.assertEqual(codes, ["none"])

    def test_two_different_objects_differ(self):
        codes, _ = self.run_event(
            "repeat", {"id": 1, "payload": {"a": 2}}, {"1": action({"a": 1})}
        )
        self.assertEqual(codes, ["differs"])

    def test_the_order_of_a_list_counts(self):
        codes, _ = self.run_event(
            "repeat", {"id": 1, "payload": [1, 2]}, {"1": action([2, 1])}
        )
        self.assertEqual(codes, ["differs"])

    def test_a_number_and_its_text_differ(self):
        codes, _ = self.run_event("repeat", {"id": 1, "payload": "1"}, {"1": action(1)})
        self.assertEqual(codes, ["differs"])

    def test_one_and_one_point_zero_differ(self):
        codes, _ = self.run_event("repeat", {"id": 1, "payload": 1.0}, {"1": action(1)})
        self.assertEqual(codes, ["differs"])

    def test_a_text_with_a_tab_and_a_line_break_keeps_its_value(self):
        text = {"a": "x\ty\nz", "b": "é"}
        codes, _ = self.run_event(
            "repeat", {"id": 1, "payload": text}, {"1": action(copy.deepcopy(text))}
        )
        self.assertEqual(codes, ["none"])

    def test_a_missing_value_is_absent_not_empty(self):
        codes, _ = self.run_event("repeat", {"id": 1, "payload": {}}, {"1": action()})
        self.assertEqual(codes, ["gone"])

    def test_a_host_value_reads_as_json(self):
        codes, _ = self.run_event(
            "from_host",
            {"id": 1},
            {"1": action({"a": 1, "b": 2})},
            hosts={"fallback": {"b": 2, "a": 1}},
        )
        self.assertEqual(codes, ["none"])

    def test_a_postcondition_compares_the_state_after(self):
        before = {"1": action()}
        args = {"id": 1, "payload": {"a": 1, "b": 2}}
        after = {"1": action({"b": 2, "a": 1})}
        self.assertEqual(self.run_event("finish", args, before, after)[1], ["conforms"])
        wrong = {"1": action({"a": 2})}
        self.assertEqual(self.run_event("finish", args, before, wrong)[1], ["mismatch"])

    def test_the_frame_keeps_a_value_whatever_the_order_of_its_keys(self):
        before = {"1": action({"a": 1, "b": 2}), "2": action({"x": 1, "y": 2})}
        after = {"1": action({"b": 2, "a": 1}), "2": action({"y": 2, "x": 1})}
        _, verdict = self.run_event(
            "finish", {"id": 1, "payload": {"a": 1, "b": 2}}, before, after
        )
        self.assertEqual(verdict, ["conforms"])

    def test_a_postcondition_on_a_required_value(self):
        before = {"1": action()}
        kept = {"1": {"note": "m", "data": {"q": 2, "p": 1}}}
        args = {"id": 1, "note": "m"}
        self.assertEqual(
            self.run_event("note_only", args, before, kept)[1], ["conforms"]
        )
        changed = {"1": {"note": "m", "data": {"p": 9}}}
        self.assertEqual(
            self.run_event("note_only", args, before, changed)[1], ["mismatch"]
        )

    def test_any_line_break_in_a_value_keeps_its_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "note_only", transition=True)
            decl, file = schema.event("note_only")
            data = {"m": "first\u2028second\x85third"}
            record = {"note": "n", "data": data}
            snap = {
                "state": {"actions": {"1": record}},
                "attempt": {
                    "actor": "staff",
                    "event": "note_only",
                    "args": {"id": 1, "note": "m"},
                },
                "after": {"actions": {"1": {"note": "m", "data": data}}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
        values = [row for row in tables["effect_arg"] if "first" in row[-1]]
        # (site, item, position, value): the line break splits no row.
        self.assertEqual([len(row) for row in values], [4])
        self.assertEqual(json.loads(values[0][-1]), data)

    def test_the_frame_refuses_a_changed_value(self):
        before = {"1": action({"a": 1}), "2": action({"x": 1})}
        after = {"1": action({"a": 1}), "2": action({"x": 2})}
        _, verdict = self.run_event(
            "finish", {"id": 1, "payload": {"a": 1}}, before, after
        )
        self.assertEqual(verdict, ["mismatch"])


class Snapshot(unittest.TestCase):
    def test_a_value_is_one_text_whatever_the_order_of_its_keys(self):
        self.assertEqual(
            app_snapshot._json({"b": [1, {"d": 1, "c": 2}], "a": None}, "x"),
            '{"a":null,"b":[1,{"c":2,"d":1}]}',
        )

    def test_a_value_has_no_tab_or_line_break(self):
        text = app_snapshot._json({"a": "x\ty\nz"}, "x")
        self.assertFalse(set(text) & set("\t\n\r"), text)

    def test_a_null_inside_is_a_value_and_at_the_top_is_an_error(self):
        self.assertEqual(app_snapshot._json({"a": None}, "x"), '{"a":null}')
        with self.assertRaisesRegex(SnapshotError, "a missing value is left out"):
            app_snapshot._json(None, "x")

    def test_what_is_not_json_is_an_error(self):
        for value in (float("nan"), float("inf"), {1, 2}):
            with self.subTest(value=value), self.assertRaises(SnapshotError):
                app_snapshot._json(value, "x")

    def test_a_database_object_has_no_snapshot_form(self):
        with self.assertRaises(SnapshotError):
            db_snapshot._value({"a": 1.5}, "state.x")


SHOP = """\
contract shop
    actors: staff
    default deny: denied

codes:
    denied blocked

entity Order:
    id: int identity
    payload: json

input OrderInput: Order[payload]
"""


class Comparing(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(model_file(SHOP))
        self.model = application.load(str(path))
        self.assertEqual(application.check(self.model), [])

    def column(self, kind: str) -> list[str]:
        snapshot = {
            "tables": {
                "public.orders": {
                    "name": "orders",
                    "schema": "",
                    "columns": {
                        "id": {"name": "id", "type": "integer", "notNull": True},
                        "payload": {"name": "payload", "type": kind, "notNull": True},
                    },
                }
            },
            "enums": {},
        }
        mapping = {"tables": {"Order": {"table": "orders"}}}
        report = compare.compare(self.model, mapping, snapshot=snapshot)
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def test_a_json_column_matches(self):
        self.assertEqual(self.column("jsonb"), [])
        self.assertEqual(self.column("json"), [])

    def test_a_text_column_differs(self):
        found = " ".join(self.column("text"))
        self.assertIn("the column's type is text", found)

    def schema(self, prop: dict) -> list[str]:
        schemas = {
            "src/o.ts": {
                "orderCreate": {
                    "type": "object",
                    "properties": {"payload": prop},
                    "required": ["payload"],
                }
            }
        }
        entry = {"schema": "src/o.ts#orderCreate", "input": "OrderInput"}
        mapping = {"tables": {}, "inputs": [entry]}
        report = compare.compare(self.model, mapping, schemas=schemas)
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def test_an_object_or_untyped_schema_matches(self):
        self.assertEqual(self.schema({"type": "object"}), [])
        self.assertEqual(self.schema({}), [])

    def test_a_string_schema_differs(self):
        self.assertIn(
            "the field's type is json", " ".join(self.schema({"type": "string"}))
        )


if __name__ == "__main__":
    unittest.main()
