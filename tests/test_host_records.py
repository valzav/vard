"""A host value that is a set of entities holds whole records, in the form of a state
(docs/language-reference.md §11), so that a rule can compare a state with it."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vard import app_snapshot, application, asked
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema
from vard.snapshot import SnapshotError

HEADER = """\
describe Probe

codes:
    not_permitted  blocked
    bad            blocked

contract probe
    actors: staff
    default deny: not_permitted
    events: test

entity Owner:
    id: text identity
    name: text

entity Item:
    id: text identity
    kind: text
    owner: Owner?

state owners: set[Owner]
state items: set[Item]

describe Host:
    host seed: set[Item]

"""

A = {"kind": "a"}
B = {"kind": "b"}


def transition(ensures: str, before: dict, seed: object, after: dict) -> list:
    """The verdicts of the event's check of the state after it."""
    text = f"event test() by staff:\n    ensures:\n        {ensures}\n"
    return _run(text, before, seed, after)[0]


def _run(event: str, before: dict, seed: object, after: dict) -> tuple[list, list]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(HEADER + event)
        schema = Schema(application.load(str(path)))
        program = asked.event(Prepared(schema), "test", transition=True)
        decl, file = schema.event("test")
        snapshot = {
            "state": {"owners": {}, "items": before},
            "after": {"owners": {}, "items": after},
            "host": {"seed": seed},
            "attempt": {"actor": "staff", "event": "test", "args": {}},
        }
        rows = app_snapshot.to_relations(
            schema, decl, file, snapshot, program.hosts, transition=True
        )
        tables = program.answer(rows, None)
        return (
            sorted(verdict for verdict, _ in tables["transition"]),
            sorted(code for _, code, _ in tables["outcome"]),
        )


class WholeState(unittest.TestCase):
    def test_a_state_equals_the_records_of_the_host_value(self):
        rule = "after.items == seed"
        before = {"1": A}
        self.assertEqual(transition(rule, before, {"2": B}, {"2": B}), ["conforms"])
        # The state keeps a record that the host value does not hold.
        self.assertEqual(
            transition(rule, before, {"2": B}, {"1": A, "2": B}), ["mismatch"]
        )
        # The state lacks a record that the host value holds.
        self.assertEqual(transition(rule, before, {"2": B}, {}), ["mismatch"])
        # One record under one identity, with another field.
        self.assertEqual(transition(rule, before, {"2": B}, {"2": A}), ["mismatch"])

    def test_an_empty_host_value_empties_the_state(self):
        self.assertEqual(
            transition("after.items == seed", {"1": A}, {}, {}), ["conforms"]
        )
        self.assertEqual(
            transition("after.items == seed", {"1": A}, {}, {"1": A}), ["mismatch"]
        )

    def test_an_optional_field_is_compared(self):
        rule = "after.items == seed"
        owned = {"kind": "a", "owner": "o1"}
        self.assertEqual(transition(rule, {}, {"1": owned}, {"1": owned}), ["conforms"])
        self.assertEqual(transition(rule, {}, {"1": owned}, {"1": A}), ["mismatch"])
        self.assertEqual(transition(rule, {}, {"1": A}, {"1": owned}), ["mismatch"])

    def test_a_sum_of_sets_holds_the_records_of_both(self):
        rule = "after.items == before.items + seed"
        both = {"1": A, "2": B}
        self.assertEqual(transition(rule, {"1": A}, {"2": B}, both), ["conforms"])
        self.assertEqual(transition(rule, {"1": A}, {"2": B}, {"2": B}), ["mismatch"])
        # One identity in both sets is an evaluation error of the rule.
        self.assertEqual(transition(rule, {"1": A}, {"1": B}, {"1": A}), ["error"])

    def test_a_filter_of_the_host_value_compares_its_own_records(self):
        rule = 'after.items == {i in seed where i.kind == "a"}'
        # Item 1 before the event differs from item 1 of the host value.
        seed = {"1": A, "2": B}
        self.assertEqual(transition(rule, {"1": B}, seed, {"1": A}), ["conforms"])
        self.assertEqual(transition(rule, {"1": B}, seed, {"1": B}), ["mismatch"])

    def test_two_sets_compare_in_a_condition(self):
        rule = "before.items != seed"
        self.assertEqual(transition(rule, {"1": A}, {"1": A}, {"1": A}), ["mismatch"])
        self.assertEqual(transition(rule, {"1": A}, {"1": B}, {"1": A}), ["conforms"])


class Reads(unittest.TestCase):
    def outcome(self, requires: str, seed: object) -> list:
        event = f"event test() by staff:\n    requires:\n        {requires}  else bad\n"
        return _run(event, {}, seed, {})[1]

    def test_count_reads_the_records(self):
        self.assertEqual(self.outcome("count(seed) == 1", {"1": A}), ["none"])
        self.assertEqual(self.outcome("count(seed) == 1", {}), ["bad"])

    def test_a_field_of_a_record_reads_the_host_value(self):
        rule = 'not some(i in seed where i.kind == "b")'
        self.assertEqual(self.outcome(rule, {"1": A}), ["none"])
        self.assertEqual(self.outcome(rule, {"1": B}), ["bad"])

    def test_a_requirement_compares_no_two_sets(self):
        with self.assertRaisesRegex(CompileError, "lowers only in `ensures`"):
            self.outcome("before.items == seed", {})


class HostFunctions(unittest.TestCase):
    def test_a_record_of_a_host_value_is_no_argument_of_a_host_function(self):
        # The function's table lists the records before the event, so it has no row for
        # this record, and `no` would hold for lack of one.
        source = HEADER.replace(
            "    host seed: set[Item]\n",
            "    host seed: set[Item]\n    host blocked(i: Item): bool\n",
        )
        event = (
            "event test() by staff:\n    requires:\n"
            "        not some(i in seed where blocked(i))  else bad\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(source + event)
            with self.assertRaisesRegex(
                CompileError,
                "probe.vard:30: the model does not check: a record of a host value as "
                "an argument of blocked",
            ):
                Schema(application.load(str(path)))


class Membership(unittest.TestCase):
    """`in` on records compares identities, whichever source holds the record and the set (§4.4): a record is in a set that holds its identity, with the same fields or other ones."""

    def outcome(
        self, condition: str, before: dict, seed: dict, other: dict, negated=True
    ) -> str:
        """The code of the attempt: `bad` where the condition holds, else `none`; where it is not negated, `bad` where it does not hold."""
        source = HEADER.replace(
            "    host seed: set[Item]\n",
            "    host seed: set[Item]\n    host other: set[Item]\n",
        )
        line = f"not ({condition})" if negated else condition
        event = f"event test() by staff:\n    requires:\n        {line}  else bad\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(source + event)
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            decl, file = schema.event("test")
            snapshot = {
                "state": {"owners": {"o": {"name": "x"}}, "items": before},
                "host": {"seed": seed, "other": other},
                "attempt": {"actor": "staff", "event": "test", "args": {}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts
            )
            (code,) = {code for _, code, _ in program.answer(rows, None)["outcome"]}
            return code

    def test_a_record_of_a_state_in_a_host_value(self):
        line = 'exists before.items["1"] and before.items["1"] in seed'
        self.assertEqual(self.outcome(line, {"1": A}, {"1": B}, {}), "bad")
        self.assertEqual(self.outcome(line, {"1": A}, {"2": A}, {}), "none")

    def test_a_record_of_a_host_value_in_a_state(self):
        line = "some(i in seed where i in before.items)"
        self.assertEqual(self.outcome(line, {"1": A}, {"1": B}, {}), "bad")
        self.assertEqual(self.outcome(line, {"1": A}, {"2": A}, {}), "none")

    def test_a_record_of_one_host_value_in_another(self):
        line = "some(i in seed where i in other)"
        self.assertEqual(self.outcome(line, {}, {"1": A}, {"1": B}), "bad")
        self.assertEqual(self.outcome(line, {}, {"1": A}, {"2": A}), "none")

    def test_a_choice_between_records_of_two_sources(self):
        line = 'exists before.items["1"] and some(i in seed where (if i.kind == "a" then i else before.items["1"]) in other)'
        self.assertEqual(self.outcome(line, {"1": A}, {"2": A}, {"2": B}), "bad")
        self.assertEqual(self.outcome(line, {"1": A}, {"2": B}, {"1": B}), "bad")
        self.assertEqual(self.outcome(line, {"1": A}, {"2": B}, {"2": B}), "none")

    def test_a_record_that_a_field_of_such_a_choice_refers_to(self):
        owned = {"kind": "b", "owner": "o"}
        either = '(if i.kind == "a" then before.items["1"] else i).owner'
        line = f'exists before.items["1"] and some(i in seed where {either}? in before.owners)'
        self.assertEqual(self.outcome(line, {"1": A}, {"2": owned}, {}, False), "none")
        self.assertEqual(self.outcome(line, {"1": A}, {"2": B}, {}, False), "bad")

    def test_a_record_before_the_event_in_the_state_after(self):
        rule = "after.items == seed\n        some(i in before.items where i in after.items)"
        self.assertEqual(transition(rule, {"1": A}, {"1": B}, {"1": B}), ["conforms"])
        self.assertEqual(transition(rule, {"1": A}, {"2": A}, {"2": A}), ["mismatch"])


class TwoStates(unittest.TestCase):
    """`in` between two states that hold records of one entity compares identities too (§5.1)."""

    def outcome(self, items: dict, spares: dict) -> str:
        source = HEADER.replace("    host seed: set[Item]\n", "    host n: int\n")
        source = source.replace(
            "state items: set[Item]\n",
            "state items: set[Item]\nstate spares: set[Item]\n",
        )
        line = 'not (exists before.items["1"] and before.items["1"] in before.spares)'
        event = f"event test() by staff:\n    requires:\n        {line}  else bad\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(source + event)
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            decl, file = schema.event("test")
            snapshot = {
                "state": {"owners": {}, "items": items, "spares": spares},
                "host": {"n": 1},
                "attempt": {"actor": "staff", "event": "test", "args": {}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts
            )
            (code,) = {code for _, code, _ in program.answer(rows, None)["outcome"]}
            return code

    def test_a_record_of_one_state_is_in_another_that_holds_its_identity(self):
        self.assertEqual(self.outcome({"1": A}, {"1": B}), "bad")
        self.assertEqual(self.outcome({"1": A}, {"2": A}), "none")


class OneRecord(unittest.TestCase):
    """A host value of one record, and a host function that gives one, refer to a record of its state: `in` compares its identity (§5.1)."""

    def outcome(self, condition: str, items: dict, picked: object = "1") -> str:
        source = HEADER.replace(
            "    host seed: set[Item]\n",
            "    host seed: set[Item]\n    host picked: Item\n    host lookup(k: text): Item\n",
        )
        event = f"event test(b: bool) by staff:\n    requires:\n        not ({condition})  else bad\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(source + event)
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            decl, file = schema.event("test")
            snapshot = {
                "state": {"owners": {}, "items": items},
                "host": {"seed": {"1": B}, "picked": picked, "lookup": [["x", picked]]},
                "attempt": {"actor": "staff", "event": "test", "args": {"b": False}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts
            )
            (code,) = {code for _, code, _ in program.answer(rows, None)["outcome"]}
            return code

    def test_one_record_is_in_a_state_and_a_host_set_by_its_identity(self):
        # The state holds records 1 and 2 with kind a, and the host set record 1 with kind b.
        both = {"1": A, "2": A}
        for line, one, two in (
            ("exists picked and picked in before.items", "bad", "bad"),
            ("exists picked and picked in seed", "bad", "none"),
            ('exists lookup("x") and lookup("x") in before.items', "bad", "bad"),
            ('exists lookup("x") and lookup("x") in seed', "bad", "none"),
            ("exists picked and picked not in seed", "none", "bad"),
        ):
            with self.subTest(line):
                self.assertEqual(self.outcome(line, both, "1"), one)
                self.assertEqual(self.outcome(line, both, "2"), two)

    def test_a_record_that_no_state_holds_keeps_its_identity(self):
        # A host value that names a record holds its identity, also where no state holds the record, as the transitions of tests/test_model_evaluator.py state.
        line = "some(s in seed where (if b then s else picked) in seed)"
        self.assertEqual(self.outcome(line, {}), "bad")
        self.assertEqual(self.outcome(line, {}, "2"), "none")


class LoadedMembership(unittest.TestCase):
    """An invariant that reads `in` between a record of a host value and a state compares identities in the check of a loaded state too."""

    def outcome(self, items: dict, seed: dict) -> list[str]:
        source = HEADER.replace(
            "state items: set[Item]\n",
            "state items: set[Item]\n    invariant:\n        all i in seed:\n            i in items\n",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(
                source
                + "event test() by staff:\n    requires:\n        true  else bad\n"
            )
            schema = Schema(application.load(str(path)))
            program = asked.state(Prepared(schema))
            snapshot = {
                "state": {"owners": {}, "items": items},
                "host": {"seed": seed},
            }
            rows = app_snapshot.state_to_relations(schema, snapshot, program.hosts)
            return sorted(form for form, _, _ in program.answer(rows, None)["outcome"])

    def test_a_record_of_the_host_value_is_in_the_state_by_its_identity(self):
        self.assertEqual(self.outcome({"1": A}, {"1": B}), ["valid"])
        self.assertEqual(self.outcome({"1": A}, {"2": B}), ["mismatch"])


class Snapshots(unittest.TestCase):
    def rejects(self, seed: object, message: str) -> None:
        with self.assertRaisesRegex(SnapshotError, message):
            _run(
                "event test() by staff:\n    ensures:\n        after.items == seed\n",
                {},
                seed,
                {},
            )

    def test_a_record_is_checked_as_a_record_of_a_state(self):
        self.rejects(["1"], "host.seed must be a table")
        self.rejects({"1": {}}, r"host\.seed\.1\.kind is required")
        self.rejects(
            {"1": {"kind": "a", "other": 1}}, r"host\.seed\.1 has no field other"
        )


if __name__ == "__main__":
    unittest.main()
