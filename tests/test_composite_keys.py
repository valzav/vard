"""Records keyed by several fields: the syntax, its checks, what an event decides by
them, and the snapshot form."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.relations import composite_key
from vard.schema import Schema
from vard.snapshot import SnapshotError

MODEL = """\
contract probe
    actors: staff
    default deny: not_permitted

codes:
    not_permitted blocked
    taken blocked
    gone blocked
    full blocked
    negative blocked

entity Caller:
    principal: text identity

entity Box:
    id: int identity

entity Membership:
    group_id: text identity where value != "" else negative
    member: Caller identity
    level: int
    note: text?

entity Slot:
    box: Box identity
    place: int identity
    size: decimal(5, 2) identity

state callers: set[Caller]

state boxes: set[Box]

state memberships: set[Membership]
    invariant:
        all r in memberships:
            r.level >= 0  else negative

state slots: set[Slot]

entity Rate:
    value: decimal(5, 2) identity

entity Link:
    rate: Rate identity
    tag: text identity

state rates: set[Rate]

state links: set[Link]

event link(tag: text, n: int) by staff:
    requires:
        missing before.links[1, tag]  else taken
        missing before.links[1.5, tag]  else full
        missing before.links[n, tag]  else gone

event link_rate(tag: text, r: decimal(5, 2)) by staff:
    requires:
        exists before.rates[r]  else gone
        missing before.links[before.rates[r], tag]  else taken

event new_link(tag: text, r: decimal(5, 2)) by staff:
    requires:
        exists before.rates[r]  else gone
    ensures:
        after.links == before.links + {Link(rate: before.rates[r], tag: tag)}

event join(g: text, m: text) by staff:
    requires:
        exists before.callers[m]  else gone
        missing before.memberships[g, m]  else taken
    ensures:
        after.memberships == before.memberships + {Membership(group_id: g, member: before.callers[m], level: 1, note: absent)}

event force(g: text, m: text) by staff:
    requires:
        exists before.callers[m]  else gone
    ensures:
        after.memberships == before.memberships + {Membership(group_id: g, member: before.callers[m], level: 1, note: absent)}

event promote(g: text, m: text) by staff:
    requires:
        exists before.memberships[g, m]  else gone
        before.memberships[g, m].level < 5  else full
    ensures:
        after.memberships[g, m] == before.memberships[g, m] with (level: 2)

event disband(g: text) by staff:
    ensures:
        after.memberships == {r in before.memberships where r.group_id != g}

event roster(g: text) by staff:
    requires:
        count({r in before.memberships where r.group_id == g}) < 2  else full
        sum(r.level for r in before.memberships) < 100  else full

event place(b: int, p: int, s: decimal(5, 2)) by staff:
    requires:
        exists before.boxes[b]  else gone
        missing before.slots[b, p, s]  else taken
        missing before.slots[before.boxes[b], p, 1.5]  else full

event put(b: int, p: int, s: decimal(5, 2)) by staff:
    requires:
        exists before.boxes[b]  else gone
    ensures:
        after.slots == before.slots + {Slot(box: before.boxes[b], place: p, size: s)}

event put_one(b: int) by staff:
    requires:
        exists before.boxes[b]  else gone
    ensures:
        after.slots == before.slots + {Slot(box: before.boxes[b], place: 7, size: 1)}
"""

CALLERS = {"ann": {}, "bob": {}}
ANN = {"group_id": "g", "member": "ann", "level": 1}
BOB = {"group_id": "g", "member": "bob", "level": 1}


def state(*members: dict, slots: tuple[dict, ...] = (), links: tuple = ()) -> dict:
    return {
        "rates": {"1": {}, "1.5": {}},
        "links": copy.deepcopy(list(links)),
        "callers": copy.deepcopy(CALLERS),
        "boxes": {"1": {}},
        "memberships": copy.deepcopy(list(members)),
        "slots": copy.deepcopy(list(slots)),
    }


class Lowering(unittest.TestCase):
    def run_event(
        self, event: str, args: dict, before: dict, after: dict | None = None
    ):
        """The code an attempt is refused with, or "admitted", and the transition's
        verdicts when `after` is given."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            transition = after is not None
            program = asked.event(Prepared(schema), event, transition=transition)
            decl, file = schema.event(event)
            snap: dict = {
                "state": before,
                "attempt": {"actor": "staff", "event": event, "args": args},
            }
            if transition:
                snap["after"] = after
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=transition
            )
            tables = program.answer(rows, None)
            codes = sorted(code for form, code, _ in tables["outcome"])
            verdict = sorted(v for v, *_ in tables.get("transition", []))
            return codes, verdict

    def admitted(self, event: str, args: dict, before: dict) -> list:
        return self.run_event(event, args, before)[0]

    def test_a_lookup_finds_only_the_record_with_every_value(self):
        args = {"g": "g", "m": "ann"}
        self.assertEqual(self.admitted("join", args, state(ANN)), ["taken"])
        self.assertEqual(self.admitted("join", args, state(BOB)), ["none"])
        other = {**ANN, "group_id": "h"}
        self.assertEqual(self.admitted("join", args, state(other)), ["none"])

    def test_two_keys_that_read_alike_when_joined_are_different(self):
        split = {"group_id": "ab", "member": "ann", "level": 1}
        before = state(split)
        before["callers"]["bann"] = {}
        args = {"g": "a", "m": "bann"}
        self.assertEqual(self.admitted("join", args, before), ["none"])

    def test_a_value_outside_ascii_keeps_the_key_the_program_writes(self):
        before = state({"group_id": "группа", "member": "ann", "level": 1})
        self.assertEqual(
            self.admitted("join", {"g": "группа", "m": "ann"}, before), ["taken"]
        )

    def test_a_key_field_reads_as_a_field(self):
        self.assertEqual(self.admitted("roster", {"g": "g"}, state(ANN)), ["none"])
        self.assertEqual(self.admitted("roster", {"g": "g"}, state(ANN, BOB)), ["full"])

    def test_int_decimal_and_reference_values_key_a_record(self):
        one = {"box": 1, "place": 2, "size": "1.50"}
        args = {"b": 1, "p": 2, "s": "1.50"}
        self.assertEqual(self.admitted("place", args, state(slots=(one,))), ["taken"])
        other = {**args, "s": "2.00"}
        self.assertEqual(self.admitted("place", other, state(slots=(one,))), ["full"])
        self.assertEqual(self.admitted("place", other, state()), ["none"])

    def test_a_reference_to_a_decimal_identity_keys_by_its_canonical_text(self):
        one = {"rate": "1.00", "tag": "a"}
        args = {"tag": "a", "n": 2}
        self.assertEqual(self.admitted("link", args, state(links=(one,))), ["taken"])
        half = {"rate": "1.5", "tag": "a"}
        self.assertEqual(self.admitted("link", args, state(links=(half,))), ["full"])
        two = {"rate": "2", "tag": "a"}
        self.assertEqual(self.admitted("link", args, state(links=(two,))), ["gone"])
        self.assertEqual(self.admitted("link", args, state()), ["none"])

    def test_a_record_stands_for_the_key_field_that_refers_to_it(self):
        one = {"rate": "1.00", "tag": "a"}
        args = {"tag": "a", "r": "1.0"}
        self.assertEqual(
            self.admitted("link_rate", args, state(links=(one,))), ["taken"]
        )
        self.assertEqual(self.admitted("link_rate", args, state()), ["none"])

    def test_a_new_record_takes_a_record_for_a_key_field(self):
        args = {"tag": "a", "r": "1.0"}
        after = state(links=({"rate": "1", "tag": "a"},))
        self.assertEqual(
            self.run_event("new_link", args, state(), after)[1], ["conforms"]
        )

    def test_a_decimal_value_keys_by_its_canonical_text(self):
        one = {"box": 1, "place": 2, "size": "1.50"}
        args = {"b": 1, "p": 2, "s": "1.5"}
        self.assertEqual(self.admitted("place", args, state(slots=(one,))), ["taken"])

    def test_a_new_record_keys_by_the_canonical_text_of_its_values(self):
        new = {"box": 1, "place": 2, "size": "1.50"}
        args = {"b": 1, "p": 2, "s": "1.5"}
        after = state(slots=(new,))
        self.assertEqual(self.run_event("put", args, state(), after)[1], ["conforms"])

    def test_a_new_record_takes_literal_values(self):
        new = {"box": 1, "place": 7, "size": "1"}
        after = state(slots=(new,))
        self.assertEqual(
            self.run_event("put_one", {"b": 1}, state(), after)[1], ["conforms"]
        )

    def test_the_state_after_a_new_record(self):
        args = {"g": "g", "m": "bob"}
        good = state(ANN, BOB)
        self.assertEqual(
            self.run_event("join", args, state(ANN), good)[1], ["conforms"]
        )
        lost = state(ANN)
        self.assertEqual(
            self.run_event("join", args, state(ANN), lost)[1], ["mismatch"]
        )

    def test_the_new_record_must_have_its_fields(self):
        args = {"g": "g", "m": "bob"}
        wrong = state(ANN, {**BOB, "level": 7})
        self.assertEqual(
            self.run_event("join", args, state(ANN), wrong)[1], ["mismatch"]
        )

    def test_adding_a_record_whose_key_exists_is_an_error(self):
        args = {"g": "g", "m": "ann"}
        verdict = self.run_event("force", args, state(ANN), state(ANN))[1]
        self.assertEqual(verdict, ["error"])

    def test_an_update_changes_only_the_record_at_its_key(self):
        args = {"g": "g", "m": "ann"}
        before = state(ANN, BOB)
        good = state({**ANN, "level": 2}, BOB)
        self.assertEqual(self.run_event("promote", args, before, good)[1], ["conforms"])
        other = state({**ANN, "level": 2}, {**BOB, "level": 2})
        self.assertEqual(
            self.run_event("promote", args, before, other)[1], ["mismatch"]
        )

    def test_a_filter_keeps_the_records_it_selects(self):
        other = {**ANN, "group_id": "h"}
        before = state(ANN, BOB, other)
        args = {"g": "g"}
        self.assertEqual(
            self.run_event("disband", args, before, state(other))[1], ["conforms"]
        )
        self.assertEqual(
            self.run_event("disband", args, before, state(BOB, other))[1], ["mismatch"]
        )

    def test_the_invariant_reads_each_record_after_the_event(self):
        args = {"g": "g", "m": "ann"}
        broken = state({**ANN, "level": -1})
        self.assertIn(
            "mismatch", self.run_event("promote", args, state(ANN), broken)[1]
        )

    def test_a_loaded_state_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            program = asked.state(Prepared(schema))

            def outcome(snapshot: dict) -> list:
                rows = app_snapshot.state_to_relations(
                    schema, {"state": snapshot}, program.hosts
                )
                tables = program.answer(rows, None)
                return sorted((form, code) for form, code, _ in tables["outcome"])

            self.assertEqual(outcome(state(ANN)), [("valid", "none")])
            self.assertEqual(
                outcome(state({**ANN, "level": -1})), [("blocked", "negative")]
            )
            self.assertEqual(
                outcome(state({**ANN, "group_id": ""})), [("blocked", "negative")]
            )


class Bindings(unittest.TestCase):
    def test_a_lookup_of_a_binding_does_not_read_the_state_of_its_name(self):
        source = MODEL + (
            "\nevent probe(g: text, m: text) by staff:\n"
            "    let:\n"
            "        memberships = {r in before.memberships where r.level > 100}\n"
            "    requires:\n"
            "        exists memberships[g, m]  else gone\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(source))
            schema = Schema(application.load(str(path)))
            with self.assertRaisesRegex(
                CompileError, "a lookup by identity as a value does not lower yet"
            ):
                asked.event(Prepared(schema), "probe")


class Snapshot(unittest.TestCase):
    def rejects(self, before: dict, message: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            with self.assertRaisesRegex(SnapshotError, message):
                app_snapshot.state_to_relations(schema, {"state": before}, {})

    def test_the_records_are_a_list(self):
        before = state()
        before["memberships"] = {"1": ANN}
        self.rejects(before, r"state.memberships must be a list")

    def test_a_record_holds_every_field_of_its_key(self):
        self.rejects(
            state({"group_id": "g", "level": 1}),
            r"state.memberships\[0\].member is required",
        )

    def test_two_records_with_one_key_are_an_error(self):
        self.rejects(state(ANN, ANN), r"state.memberships\[1\] is the identity")
        spelled = {"box": 1, "place": 2, "size": "1.50"}
        again = {**spelled, "size": "1.5"}
        self.rejects(state(slots=(spelled, again)), r"state.slots\[1\] is the identity")

    def test_a_key_value_has_its_field_type(self):
        self.rejects(
            state(slots=({"box": 1, "place": "x", "size": "1"},)),
            r"state.slots\[0\].place must be an integer",
        )

    def test_the_key_is_the_text_the_program_writes(self):
        self.assertEqual(composite_key(["ab", "c"]), "2:ab1:c")
        self.assertEqual(composite_key(["я", "1"]), "2:я1:1")


class Checks(unittest.TestCase):
    def problems(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(text))
            try:
                model = application.load(str(path))
            except CompileError as e:
                return [e.message]
            return [d.message for d in application.check(model)]

    def event(self, requires: str, params: str = "g: text, n: int") -> str:
        return (
            f"{MODEL}\nevent probe({params}) by staff:\n"
            f"    requires:\n        {requires}  else gone\n"
        )

    def test_the_model_checks(self):
        self.assertEqual(self.problems(MODEL), [])

    def test_a_whole_record_is_no_value_of_a_composite_key(self):
        self.assertIn(
            "Link.tag is text, not Link",
            self.problems(
                MODEL
                + "\nevent probe(g: text) by staff:\n    requires:\n"
                + "        all r in before.links:\n            exists before.links[r, r]\n"
                + "        else gone\n"
            ),
        )

    def test_a_lookup_gives_one_value_for_each_key_field(self):
        self.assertIn(
            "the key of Membership is group_id, member; the lookup gives 1 value",
            self.problems(self.event("exists before.memberships[g]")),
        )
        self.assertIn(
            "the key of Caller is principal; the lookup gives 2 values",
            self.problems(self.event("exists before.callers[g, g]")),
        )

    def test_a_value_has_the_type_of_its_field(self):
        self.assertIn(
            "Membership.member is Caller, not number",
            self.problems(self.event("exists before.memberships[g, n]")),
        )
        self.assertIn(
            "Caller.principal is text, not number",
            self.problems(self.event("exists before.callers[n]")),
        )

    def test_only_a_set_takes_several_values(self):
        self.assertIn(
            "list[text] is not keyed by several values",
            self.problems(self.event("xs[g, g] == g", "g: text, xs: list[text]")),
        )

    def test_nothing_refers_to_a_record_with_a_composite_key(self):
        message = "a value cannot refer to Membership, whose key has several fields"
        self.assertIn(
            message, self.problems(self.event("exists g", "g: text, r: Membership"))
        )
        self.assertIn(
            message,
            self.problems(
                MODEL + "\nentity Audit:\n    id: int identity\n    of: Membership\n"
            ),
        )
        self.assertIn(
            message,
            self.problems(
                MODEL + "\ndescribe Server:\n    action wake(rs: set[Membership])\n"
            ),
        )

    def test_a_key_field_holds_one_value(self):
        self.assertIn(
            "identity field Pair.a cannot be optional",
            self.problems(
                MODEL + "\nentity Pair:\n    a: text? identity\n    b: text identity\n"
            ),
        )
        self.assertIn(
            "identity field Pair.a cannot hold set[text]",
            self.problems(
                MODEL
                + "\nentity Pair:\n    a: set[text] identity\n    b: text identity\n"
            ),
        )


if __name__ == "__main__":
    unittest.main()
