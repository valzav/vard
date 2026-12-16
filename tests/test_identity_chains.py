"""An identity that refers to a record of another entity holds the identity of that
record, so the reader of a snapshot keys the record, and reads a reference to it, by
the value that the last identity of the chain holds."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked, model_scenarios
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.relations import field_relation, rank_relation, state_relation
from vard.schema import Schema, argument_calls, effects_of
from vard.snapshot import SnapshotError
from vard.step import Steps

MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

describe Source:
    host score(b: Badge): int
    host current: Badge

entity Owner:
    id: int identity
    n: int

state owners: set[Owner]

entity Badge:
    owner: Owner identity

state badges: set[Badge]
    invariant:
        all b in badges:
            score(b) > 0
        current.owner.n > 0

entity Pin:
    badge: Badge identity

state pins: set[Pin]

entity Tag:
    id: int identity
    badge: Badge where value.owner.n > 0  else bad

state tags: set[Tag]

entity Price:
    amount: decimal(6, 2) identity

state prices: set[Price]

entity Offer:
    price: Price identity

state offers: set[Offer]

entity Code:
    text: text(3) identity

state codes_held: set[Code]

entity Label:
    code: Code identity

state labels: set[Label]
"""

# The transition of an event reads every invariant, and a host function does not take a
# record after the event, so the model of the step has none.
STEP = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

entity Owner:
    id: int identity

state owners: set[Owner]

entity Badge:
    owner: Owner identity

state badges: set[Badge]

entity Tag:
    id: int identity
    badge: Badge

state tags: set[Tag]

event retag(id: int, to: int) by staff:
    requires:
        exists before.tags[id]  else bad
        exists before.badges[before.owners[to]]  else bad
    ensures:
        after.tags[id] == before.tags[id] with (badge: before.badges[before.owners[to]])
"""

# An argument of an action or of a code that is a record, and the journeys that name
# a record of a state by a record that a line writes.
CALLS = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    busy(one: Badge, many: set[Badge])  blocked

describe Sink:
    host current: Badge
    action note(b: Badge)
    action note_opt(b: Badge?)
    action batch(bs: set[Badge])

entity Owner:
    id: int identity

state owners: set[Owner]

entity Badge:
    owner: Owner identity
    active: bool

state badges: set[Badge]

event reject() by staff:
    requires:
        exists current  else denied
        false  else busy(current, before.badges)

event emit() by staff:
    requires:
        true  else denied
    effects:
        all b in before.badges:
            note(b)
        batch(before.badges)

event patched() by staff:
    requires:
        exists current  else denied
        before.owners == {}  else busy(current with (active: false), {current with (active: false)})
    effects:
        all b in before.badges:
            note(b with (active: false))
            note_opt(b with (active: false))
            batch({b with (active: false)})

event inspect() by staff:
    requires:
        exists before.badges[before.owners[1]]  else denied

let one = Owner(id: 1)
let badge = Badge(owner: one, active: true)
let second = Badge(owner: Owner(id: 2), active: true)
let tenth = Badge(owner: Owner(id: 10), active: true)

scenario "The effects name each badge by its owner":
    given owners == {Owner(id: 2), Owner(id: 10)}
    given badges == {second, tenth}
    when emit() by staff
    then after.badges == {second, tenth}
    effects note(second), note(tenth), batch({second, tenth})

journey "The badge stands under its owner" by staff:
    given owners == {one}
    given badges == {badge}
    does inspect():
        then after.badges[one].active == true
        then after.badges[one].owner == one

journey "The badge is not missing" by staff:
    given owners == {one}
    given badges == {badge}
    does inspect():
        then missing after.badges[one]
"""

# A journey states an identity that refers to a record in another spelling than the model holds.
PRICES = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked

entity Price:
    amount: decimal(6, 2) identity

state prices: set[Price]

entity Offer:
    price: Price identity
    active: bool

state offers: set[Offer]

event touch() by staff:
    requires:
        true  else denied

let p = Price(amount: 12.50)

journey "The offer holds its price" by staff:
    given prices == {p}
    given offers == {Offer(price: p, active: true)}
    does touch():
        then after.offers[p].price == p
        then after.offers[p].active == true
"""

DEFAULTED = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked

entity Owner:
    id: int identity = 1

state owners: set[Owner]

entity Badge:
    owner: Owner identity
    active: bool

state badges: set[Badge]

event touch() by staff:
    requires:
        true  else denied

let def_owner = Owner()
let one = Owner(id: 1)

journey "A key that leaves out the identity takes its default" by staff:
    given owners == {def_owner}
    given badges == {Badge(owner: one, active: true)}
    does touch():
        then missing after.badges[def_owner]

journey "A field of the record under such a key" by staff:
    given owners == {def_owner}
    given badges == {Badge(owner: one, active: true)}
    does touch():
        then after.badges[def_owner].active == true

journey "A reference that leaves out the identity takes its default" by staff:
    given owners == {one}
    given badges == {Badge(owner: def_owner, active: true)}
    does touch():
        then after.badges[one].active == true
"""

# An event names a badge by a record of its owner that the line builds.
BUILT_KEY = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    gone    blocked

entity Owner:
    id: int identity

state owners: set[Owner]

entity Badge:
    owner: Owner identity
    active: bool

state badges: set[Badge]

event touch() by staff:
    requires:
        exists before.badges[Owner(id: 6)]  else gone
        when exists before.badges[Owner(id: 6)]:
            before.badges[Owner(id: 6)].active  else gone
"""

STATE = {
    "owners": {"1": {"n": 5}, "2": {"n": 7}},
    "badges": {"1": {}, "2": {}},
    "pins": {"1": {}},
    "tags": {"10": {"badge": 1}},
    "prices": {},
    "offers": {},
    "codes_held": {},
    "labels": {},
}
HOST = {"score": [[1, 5], [2, 5]], "current": 1}


def schema_of(tmp: str, model: str = MODEL) -> Schema:
    path = Path(tmp) / "probe.vard"
    path.write_text(model_file(model))
    return Schema(application.load(str(path)))


class Reader(unittest.TestCase):
    def relations(self, state: dict, host: dict | None = None) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp)
            hosts = asked.state(Prepared(schema)).hosts
            snapshot = {"state": STATE | state, "host": HOST | (host or {})}
            return app_snapshot.state_to_relations(schema, snapshot, hosts)

    def rejects(self, message: str, state: dict, host: dict | None = None) -> None:
        with self.assertRaisesRegex(SnapshotError, message):
            self.relations(state, host)

    def test_a_record_is_keyed_by_the_value_of_the_last_identity(self):
        rows = self.relations({})
        self.assertEqual(rows[state_relation("badges")], [(1,), (2,)])
        self.assertEqual(rows[state_relation("pins")], [(1,)])

    def test_a_key_that_is_no_such_value_is_refused(self):
        self.rejects(
            "state.badges.01: 01 is not an integer identity", {"badges": {"01": {}}}
        )
        self.rejects(
            "state.pins.x: the identity must be an integer", {"pins": {"x": {}}}
        )

    def test_a_reference_is_the_value_of_the_last_identity(self):
        rows = self.relations({})
        self.assertEqual(rows[field_relation("tags", "badge")], [(10, 1)])
        self.assertEqual(rows["host?current"], [(1,)])
        self.assertEqual(rows["host?score"], [(1, 5), (2, 5)])

    def test_a_reference_of_another_type_is_refused(self):
        self.rejects(
            "state.tags.10.badge must be the integer identity of a Badge",
            {"tags": {"10": {"badge": "1"}}},
        )
        self.rejects(
            "host.current must be the integer identity of a Badge",
            {},
            {"current": "1"},
        )
        self.rejects(
            r"host.score\[0\] must be the integer identity of a Badge",
            {},
            {"score": [["1", 5], [2, 5]]},
        )

    def test_two_spellings_of_one_decimal_are_one_key(self):
        state = {"prices": {"1.50": {}, "10.00": {}, "9.00": {}}}
        rows = self.relations(state | {"offers": {"1.5": {}, "10": {}, "9.0": {}}})
        self.assertEqual(rows[state_relation("offers")], [("1.5",), ("10",), ("9",)])
        # A fold reads the records in the order of the numbers.
        self.assertEqual(
            sorted(rows[rank_relation("offers")], key=lambda row: row[1]),
            [("1.5", 0), ("9", 1), ("10", 2)],
        )
        self.rejects(
            "state.offers.1.50 is the identity of state.offers.1.5 again",
            state | {"offers": {"1.5": {}, "1.50": {}}},
        )

    def test_the_length_of_the_last_identity_bounds_the_key(self):
        self.relations({"codes_held": {"abc": {}}, "labels": {"abc": {}}})
        with self.assertRaises(SnapshotError) as refused:
            self.relations({"labels": {"abcd": {}}})
        self.assertIn("state.labels.abcd", str(refused.exception))


class Programs(unittest.TestCase):
    def broken(self, state: dict) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp)
            program = asked.state(Prepared(schema))
            snapshot = {"state": STATE | state, "host": HOST}
            rows = app_snapshot.state_to_relations(schema, snapshot, program.hosts)
            tables = program.answer(rows, None)
            return sorted({code for code, _ in tables["broken"]})

    def test_the_program_reads_the_record_through_the_reference(self):
        self.assertEqual(self.broken({}), [])
        # The owner of the badge 1 breaks the invariant of badges, which reads it
        # through the host value, and the rule of a tag, which reads it through a field.
        self.assertEqual(
            self.broken({"owners": {"1": {"n": 0}, "2": {"n": 7}}}), ["", "bad"]
        )

    def test_the_step_states_a_reference_as_the_reader_takes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            steps = Steps(schema_of(tmp, STEP))
            step = steps.step(
                {
                    "state": {
                        "owners": {"1": {}, "2": {}},
                        "badges": {"1": {}, "2": {}},
                        "tags": {"10": {"badge": 1}},
                    },
                    "attempt": {
                        "actor": "staff",
                        "event": "retag",
                        "args": {"id": 10, "to": 2},
                    },
                }
            )
        assert step.after is not None, step
        self.assertEqual(step.after["tags"], {"10": {"badge": 2}})


class Calls(unittest.TestCase):
    def run_event(self, event: str, owners: dict, transition: bool):
        """What is asked of an event of CALLS, and its answer for the badges 2 and 10."""
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, CALLS)
            program = asked.event(Prepared(schema), event, transition)
            decl, file = schema.event(event)
            badges = {"2": {"active": True}, "10": {"active": True}}
            state = {"owners": owners, "badges": badges}
            snapshot = {
                "state": state,
                "host": {"current": 2},
                "attempt": {"actor": "staff", "event": event, "args": {}},
            }
            if transition:
                snapshot["after"] = state
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts, transition
            )
            return program, program.answer(rows, None)

    def test_a_record_is_given_by_the_value_that_keys_it(self):
        # A badge is given as the integer of its owner, and a set in the order of
        # the integers, also where no state holds the owner.
        for owners in ({"2": {}, "10": {}}, {}):
            with self.subTest(owners=owners):
                program, tables = self.run_event("emit", owners, True)
                self.assertEqual(
                    sorted(effects_of(program, tables)),
                    ["batch({2, 10})", "note(10)", "note(2)"],
                )
                program, tables = self.run_event("reject", owners, False)
                calls = argument_calls(program, tables, list(program.arguments))
                self.assertEqual(calls, ["busy(2, {2, 10})"])

    def test_a_record_that_a_line_builds_is_given_by_the_value_that_keys_it(self):
        # No state holds the owner of a badge, and each call still names the badge.
        program, tables = self.run_event("patched", {}, True)
        calls = [f"{action}(2)" for action in ("note", "note_opt")]
        calls += [f"{action}(10)" for action in ("note", "note_opt")]
        calls += ["batch({2})", "batch({10})"]
        self.assertEqual(sorted(effects_of(program, tables)), sorted(calls))
        # The state holds an owner, so the requirement reports, and not the owner of the badge.
        program, tables = self.run_event("patched", {"99": {}}, False)
        calls = argument_calls(program, tables, list(program.arguments))
        self.assertEqual(calls, ["busy(2, {2})"])

    def test_a_journey_names_a_record_by_the_record_that_keys_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(CALLS))
            result = model_scenarios.run_file(str(path))
        self.assertEqual(result.problems, [])
        self.assertEqual([j.result for j in result.journeys], ["passed", "failed"])
        self.assertEqual([s.ok for s in result.scenarios], [True])

    def test_a_journey_compares_an_identity_as_keys_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(PRICES))
            result = model_scenarios.run_file(str(path))
        self.assertEqual(result.problems, [])
        self.assertEqual([j.result for j in result.journeys], ["passed"])

    def test_a_record_that_leaves_out_its_identity_takes_the_default(self):
        # The badge is held, so `then missing` fails, and the record under the key is read.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(DEFAULTED))
            result = model_scenarios.run_file(str(path))
        self.assertEqual(result.problems, [])
        self.assertEqual(
            [j.result for j in result.journeys], ["failed", "passed", "passed"]
        )


class Keys(unittest.TestCase):
    def outcome(self, owners: dict, badges: dict) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            schema = schema_of(tmp, BUILT_KEY)
            program = asked.event(Prepared(schema), "touch")
            decl, file = schema.event("touch")
            snapshot = {
                "state": {"owners": owners, "badges": badges},
                "attempt": {"actor": "staff", "event": "touch", "args": {}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts
            )
            return sorted(code for _, code, _ in program.answer(rows, None)["outcome"])

    def test_a_record_that_a_line_builds_names_the_record_that_it_keys(self):
        # The badge of the owner 6 is found by `Owner(id: 6)`, whether or not a state holds the owner.
        for owners in ({"6": {}}, {}):
            with self.subTest(owners=owners):
                self.assertEqual(
                    self.outcome(owners, {"6": {"active": True}}), ["none"]
                )
                self.assertEqual(
                    self.outcome(owners, {"6": {"active": False}}), ["gone"]
                )
                self.assertEqual(self.outcome(owners, {}), ["gone"])

    def test_an_invariant_names_the_record_that_a_built_record_keys(self):
        model = BUILT_KEY.replace(
            "state badges: set[Badge]\n",
            "state badges: set[Badge]\n    invariant:\n        missing badges[Owner(id: 6)] or badges[Owner(id: 6)].active\n",
        )
        for badges, broken in (
            ({"6": {"active": True}}, []),
            ({"6": {"active": False}}, [""]),
            ({}, []),
        ):
            with self.subTest(badges=badges), tempfile.TemporaryDirectory() as tmp:
                schema = schema_of(tmp, model)
                program = asked.state(Prepared(schema))
                snapshot = {"state": {"owners": {}, "badges": badges}, "host": {}}
                rows = app_snapshot.state_to_relations(schema, snapshot, program.hosts)
                tables = program.answer(rows, None)
                self.assertEqual(sorted({code for code, _ in tables["broken"]}), broken)


class Cycles(unittest.TestCase):
    def test_an_identity_that_refers_to_its_own_entity_does_not_lower(self):
        for model in (
            "entity A:\n    id: A identity\n\nstate xs: set[A]\n",
            (
                "entity A:\n    b: B identity\n\nentity B:\n    a: A identity\n\n"
                "state xs: set[A]\nstate ys: set[B]\n"
            ),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                schema = schema_of(tmp, model)
                with self.assertRaisesRegex(CompileError, "nested calls"):
                    asked.state(Prepared(schema))


if __name__ == "__main__":
    unittest.main()
