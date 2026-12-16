"""The model step (vard.step): the state after an admitted attempt, read from the rows of
the defining lines and the frame, and judged by the event's transition program.

A scenario of the repository states the state after an attempt, so each is a check of the
step: the state that the step gives must be the one that the scenario states."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, project_check, scenarios
from vard.model_scenarios import state_tables
from vard.parse import CompileError
from vard.scenario_cases import EventCase
from vard.schema import Schema
from vard.snapshot import SnapshotError
from vard.step import Step, Steps

MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

type Short: text(3)

entity Item:
    id: int identity
    tag: text
    note: Short?
    steps: list[int] = []

state items: set[Item]
    invariant:
        all i in items:
            i.tag != "bad"

entity Seat:
    row: int identity
    place: text identity
    taken: bool

state seats: set[Seat]

struct Mark:
    n: int
    on: bool

entity Box:
    id: int identity
    marks: list[Mark]
    sizes: set[list[int]]
    labels: set[text]

state boxes: set[Box]

"""
A = {"tag": "a", "steps": []}
B = {"tag": "b", "steps": []}
ITEMS = {"1": A, "2": B}
SEATS = [{"row": 1, "place": "a", "taken": False}]
# A list of structs, a set of lists, and a set of texts: a set holds its values once
# each, in one order, and a list keeps its positions.
BOXES = {
    "7": {
        "marks": [{"n": 1, "on": True}, {"n": 2, "on": False}],
        "sizes": [[1, 2, 1], [2, 1]],
        "labels": ["x", "y"],
    }
}
CHANGE = """\
event test(id: int, tag: text) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (tag: tag)
"""


def step(
    body: str,
    args: dict,
    items: dict | None = None,
    response: dict | None = None,
    **more,
) -> Step:
    """The step of an attempt of the event `test` that `body` declares, on a state
    that holds `items`."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(model_file(MODEL + body))
        steps = Steps(Schema(application.load(str(path))))
        snapshot = {
            "state": {
                "items": ITEMS if items is None else items,
                "seats": SEATS,
                "boxes": BOXES,
            },
            "attempt": {"actor": "staff", "event": "test", "args": args},
            **more,
        }
        if response is not None:
            snapshot["response"] = response
        return steps.step(snapshot)


def line_of(body: str, text: str, model: str = MODEL) -> int:
    """The line of the model that holds `text`."""
    lines = model_file(model + body).splitlines()
    return next(n for n, line in enumerate(lines, 1) if text in line)


# A model whose records hold numbers that a line computes.
TALLY = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked

entity Tally:
    id: int identity
    n: int
    amount: decimal(8, 2)

state tallies: set[Tally]

"""


def tally(body: str, args: dict) -> Step:
    """The step of an attempt of the event `test` that `body` declares, on the model
    TALLY with no record."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(model_file(TALLY + body))
        steps = Steps(Schema(application.load(str(path))))
        attempt = {"actor": "staff", "event": "test", "args": args}
        return steps.step({"state": {"tallies": {}}, "attempt": attempt})


class TheStateAfter(unittest.TestCase):
    def test_a_record_line_states_one_record_and_the_frame_keeps_the_rest(self):
        found = step(CHANGE, {"id": 1, "tag": "z"})
        self.assertEqual(found.decision.decision, "admitted")
        self.assertIsNone(found.problem)
        self.assertEqual(
            found.after,
            {"items": {"1": A | {"tag": "z"}, "2": B}, "seats": SEATS, "boxes": BOXES},
        )
        self.assertEqual(found.response, {})

    def test_the_frame_keeps_each_kind_of_value(self):
        full = {"tag": "a", "note": "n", "steps": [3, 1, 3]}
        found = step(CHANGE, {"id": 2, "tag": "z"}, {"1": full, "2": B})
        assert found.after is not None
        self.assertEqual(found.after["items"], {"1": full, "2": B | {"tag": "z"}})
        self.assertEqual(found.after["boxes"], BOXES)

    def test_a_record_line_adds_the_record_that_the_host_names(self):
        body = """\
event test(tag: text) by staff:
    returns:
        new_id: int
    ensures:
        after.items[new_id] == Item(id: new_id, tag: tag)
"""
        found = step(body, {"tag": "c"}, response={"new_id": 9})
        assert found.after is not None
        self.assertEqual(found.after["items"], ITEMS | {"9": {"tag": "c", "steps": []}})
        self.assertEqual(found.response, {"new_id": 9})

    def test_a_whole_line_states_every_record(self):
        body = """\
event test(id: int) by staff:
    ensures:
        after.items == {i in before.items where i.id != id}
"""
        found = step(body, {"id": 1})
        assert found.after is not None
        self.assertEqual(found.after["items"], {"2": B})

    def test_missing_removes_the_record(self):
        body = """\
event test(id: int) by staff:
    ensures:
        missing after.items[id]
"""
        found = step(body, {"id": 2})
        assert found.after is not None
        self.assertEqual(found.after["items"], {"1": A})

    def test_all_states_a_record_for_each_item(self):
        body = """\
event test(ids: list[int]) by staff:
    ensures:
        all i in ids:
            exists before.items[i]
            when exists before.items[i]:
                after.items[i] == before.items[i] with (tag: "z")
"""
        found = step(body, {"ids": [1, 2]})
        assert found.after is not None
        self.assertEqual(
            found.after["items"], {"1": A | {"tag": "z"}, "2": B | {"tag": "z"}}
        )

    def test_a_state_whose_key_has_several_fields(self):
        body = """\
event test(row: int, place: text) by staff:
    ensures:
        after.seats == before.seats + {Seat(row: row, place: place, taken: true)}
"""
        found = step(body, {"row": 2, "place": "b"})
        assert found.after is not None
        self.assertEqual(
            found.after["seats"], [*SEATS, {"row": 2, "place": "b", "taken": True}]
        )

    def test_the_next_step_reads_the_state_that_a_step_gives(self):
        first = step(CHANGE, {"id": 1, "tag": "z"})
        assert first.after is not None
        second = step(CHANGE, {"id": 2, "tag": "y"}, first.after["items"])
        assert second.after is not None
        self.assertEqual(
            second.after["items"], {"1": A | {"tag": "z"}, "2": B | {"tag": "y"}}
        )


class TheResponse(unittest.TestCase):
    BODY = """\
event test(id: int) by staff:
    returns:
        first: text = before.items[id].tag
        left: int = count(after.items)
        note: Short? = before.items[id].note
    requires:
        exists before.items[id]  else bad
    ensures:
        missing after.items[id]
"""

    def test_the_step_gives_the_fields_that_the_event_computes(self):
        found = step(self.BODY, {"id": 1})
        # `left` reads the state after the event, and `note` has no value.
        self.assertEqual(found.response, {"first": "a", "left": 1})

    def test_a_snapshot_gives_no_computed_field(self):
        with self.assertRaisesRegex(SnapshotError, "response.left: test computes it"):
            step(self.BODY, {"id": 1}, response={"left": 1})

    def test_a_computed_field_has_the_form_of_its_type(self):
        body = """\
event test() by staff:
    returns:
        whole: decimal(12, 2) = count(before.items)
        large: decimal(12, 2) = 2147483648
        sum: int = count(before.items) + 1
        part: decimal(12, 2) = round(1.0 / 4, 2)
"""
        found = step(body, {})
        self.assertIsNone(found.problem)
        # A whole number in a decimal field is a decimal, also one that no int of a
        # program holds, and the result of arithmetic in an int field is an int.
        self.assertEqual(
            found.response,
            {"whole": "2", "large": "2147483648", "sum": 3, "part": "0.25"},
        )

    def test_a_computed_int_that_no_snapshot_holds(self):
        body = """\
event test() by staff:
    returns:
        large: int = 2147483648
"""
        found = step(body, {})
        self.assertEqual(found.decision.decision, "admitted")
        self.assertEqual((found.after, found.response), (None, None))
        # A number that does not fit the field is an evaluation error of the field's line (§5.4).
        self.assertRegex(
            found.problem or "",
            r"give no state after the attempt: an evaluation error at \S*probe.vard:43$",
        )

    def test_a_computed_field_whose_value_is_an_evaluation_error(self):
        body = """\
event test(divisor: int) by staff:
    returns:
        part: decimal(12, 2) = round(1.0 / divisor, 2)
"""
        found = step(body, {"divisor": 4})
        self.assertEqual(found.response, {"part": "0.25"})
        found = step(body, {"divisor": 0})
        self.assertEqual(found.decision.decision, "admitted")
        self.assertEqual((found.after, found.response), (None, None))
        at = line_of(body, "part: decimal")
        self.assertRegex(
            found.problem or "",
            rf"give no state after the attempt: an evaluation error at \S+:{at}$",
        )
        self.assertEqual([int(site.rsplit(":", 1)[1]) for site in found.sites], [at])

    def test_a_computed_field_that_holds_a_record_has_no_step(self):
        body = """\
event test(id: int) by staff:
    returns:
        item: Item = before.items[id]
    requires:
        exists before.items[id]  else bad
"""
        with self.assertRaisesRegex(
            CompileError,
            rf"probe.vard:{line_of(body, 'item: Item')}: event test: the response field "
            "item: a model step does not give a computed field that holds records yet",
        ):
            step(body, {"id": 1})


class NoStateAfter(unittest.TestCase):
    def test_a_refused_attempt_keeps_the_state(self):
        found = step(CHANGE, {"id": 9, "tag": "z"})
        self.assertEqual(
            (found.decision.decision, found.decision.code), ("refused", "bad")
        )
        self.assertEqual((found.after, found.response, found.problem), (None,) * 3)

    def test_a_line_whose_value_is_an_evaluation_error(self):
        n, amount = "round(4.0 / divisor, 0)", "round(1.0 / divisor, 2)"
        record = f"Tally(id: 1, n: {n}, amount: {amount})"
        body = f"""\
event test(divisor: int) by staff:
    returns:
        share: int = round(10.0 / count(after.tallies), 0)
    ensures:
        after.tallies == {{{record}}}
"""
        found = tally(body, {"divisor": 4})
        self.assertEqual(found.after, {"tallies": {"1": {"n": 1, "amount": "0.25"}}})
        self.assertEqual(found.response, {"share": 10})
        # An error value is no value of a field, of an int or of a decimal.
        found = tally(body, {"divisor": 0})
        self.assertEqual(found.decision.decision, "admitted")
        self.assertEqual((found.after, found.response), (None, None))
        # The state before stands in for the state after in the first run, where it
        # holds no record: the line of `share` divides by zero there. The step names
        # the line that states the record alone.
        at = line_of(body, "after.tallies ==", TALLY)
        self.assertRegex(
            found.problem or "",
            rf"give no state after the attempt: an evaluation error at \S+:{at}$",
        )
        self.assertEqual([int(site.rsplit(":", 1)[1]) for site in found.sites], [at])

    def test_a_name_of_the_event_whose_value_is_an_evaluation_error(self):
        body = """\
event test(divisor: int) by staff:
    let part = round(4.0 / divisor, 0)
    ensures:
        after.tallies == {Tally(id: 1, n: part, amount: 1)}
"""
        found = tally(body, {"divisor": 0})
        self.assertEqual((found.after, found.response), (None, None))
        at = line_of(body, "after.tallies ==", TALLY)
        self.assertEqual([int(site.rsplit(":", 1)[1]) for site in found.sites], [at])

    def test_two_lines_that_state_one_record_differently(self):
        body = """\
event test(id: int, other: int) by staff:
    requires:
        exists before.items[id]  else bad
        exists before.items[other]  else bad
    ensures:
        after.items[id] == before.items[id] with (tag: "x")
        after.items[other] == before.items[other] with (tag: "y")
"""
        found = step(body, {"id": 1, "other": 2})
        assert found.after is not None
        self.assertEqual(
            found.after["items"], {"1": A | {"tag": "x"}, "2": B | {"tag": "y"}}
        )
        # The step names a line that the state does not meet: here the second one.
        found = step(body, {"id": 1, "other": 1})
        self.assertIsNone(found.after)
        self.assertRegex(
            found.problem or "",
            rf"give no state after the attempt: a mismatch at \S+:{line_of(body, 'tag: "y"')}$",
        )

    def test_a_state_that_breaks_an_invariant(self):
        found = step(CHANGE, {"id": 1, "tag": "bad"})
        self.assertEqual(found.decision.decision, "admitted")
        self.assertIsNone(found.after)
        self.assertEqual(
            [int(site.rsplit(":", 1)[1]) for site in found.sites],
            [line_of(CHANGE, 'i.tag != "bad"')],
        )

    def test_a_state_that_no_snapshot_holds(self):
        body = """\
event test(id: int, note: text) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (note: note)
"""
        # A text longer than the `text(3)` of its field is an evaluation error of the line that gives it (§4.4).
        found = step(body, {"id": 1, "note": "long"})
        self.assertIsNone(found.after)
        self.assertRegex(
            found.problem or "",
            r"give no state after the attempt: an evaluation error at \S*probe.vard:45$",
        )
        within = step(body, {"id": 1, "note": "ok"}).after
        assert within is not None
        self.assertEqual(within["items"]["1"]["note"], "ok")

    def test_a_line_that_reads_the_state_after_to_state_a_record(self):
        body = """\
event test(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        missing after.items[0]
        when exists after.items[id]:
            after.items[id] == before.items[id] with (tag: "z")
"""
        with self.assertRaisesRegex(
            CompileError,
            rf"probe.vard:{line_of(body, 'tag: "z"')}: event test: what the line states "
            "of items reads the state after the event",
        ):
            step(body, {"id": 1})

    def test_a_snapshot_holds_no_state_after(self):
        with self.assertRaisesRegex(SnapshotError, "a step's snapshot has no after"):
            step(CHANGE, {"id": 1, "tag": "z"}, after={})


def rows(schema: Schema, state: dict) -> dict:
    """A state as the rows of a program, so that two spellings of one value are one."""
    found = app_snapshot.state_to_relations(schema, {"state": state}, {})
    return {name: sorted(map(str, relation)) for name, relation in found.items()}


def chosen(schema: Schema, event: str, response: dict) -> dict:
    """The fields of a response that the host chooses."""
    declared, _ = schema.event(event)
    host = {r.name for r in declared.returns if r.value is None}
    return {name: value for name, value in response.items() if name in host}


class TheScenariosOfTheRepository(unittest.TestCase):
    """For each scenario that states the state after an attempt, the step gives that
    state from the state before, the host values, the attempt, and the fields of the
    response that the host chooses."""

    DECLARED = (
        "tests/fixtures/crm/specs/actions_scenarios.vard",
        "tests/fixtures/sites/specs/notes_scenarios.vard",
        "tests/fixtures/sites/specs/sites_scenarios.vard",
        "tests/scenarios/empty_set.vard",
        "tests/scenarios/host_function_records.vard",
        "tests/scenarios/keyed_adds.vard",
    )
    WRITTEN = (
        ("examples/shop/actions.vard", "examples/shop/scenarios.md"),
        ("tests/scenarios/host_struct.vard", "tests/scenarios/host_struct.md"),
    )

    def same(self, schema: Schema, found: Step, after: dict) -> None:
        self.assertIsNone(found.problem)
        assert found.after is not None
        self.assertEqual(rows(schema, found.after), rows(schema, after))

    def test_the_scenarios_that_files_declare(self):
        run = 0
        for path in self.DECLARED:
            checker, diagnostics = project_check.read_model(path, None, None)
            self.assertEqual(diagnostics, [])
            schema = Schema(checker.model, scenarios=True)
            steps = Steps(schema)
            for scenario in checker.model.files[checker.model.entry].scenarios:
                case = checker.cases.found[id(scenario)]
                # A scenario with `then admitted` states no state after.
                if not isinstance(case, EventCase) or case.admitted is not None:
                    continue
                attempt: dict = {"event": case.event, "args": case.args}
                if case.actor is not None:
                    attempt["actor"] = case.actor
                with self.subTest(path=path, scenario=scenario.name):
                    found = steps.step(
                        {
                            "state": state_tables(schema, case.before),
                            "host": case.hosts,
                            "attempt": attempt,
                            "response": chosen(schema, case.event, case.response),
                        }
                    )
                    self.same(schema, found, state_tables(schema, case.after))
                    self.assertEqual(found.response, case.response)
                    run += 1
        self.assertGreater(run, 0)

    def test_the_scenarios_of_the_markdown_files(self):
        run = 0
        for model, path in self.WRITTEN:
            bases, found = scenarios.load(path)
            schema = Schema(application.load(model))
            steps = Steps(schema)
            for scenario in found:
                if scenario.get("transition") != "conforms":
                    continue
                snapshot = scenarios.build_model(bases, scenario)
                event = snapshot["attempt"]["event"]
                with self.subTest(path=path, scenario=scenario["name"]):
                    result = steps.step(
                        {
                            "state": snapshot["state"],
                            "host": snapshot.get("host", {}),
                            "attempt": snapshot["attempt"],
                            "response": chosen(
                                schema, event, snapshot.get("response", {})
                            ),
                        }
                    )
                    # The scenario states the decision: admission, the code of a
                    # refusal, or `error` for an evaluation error. Only an admitted
                    # attempt has a state after it.
                    expect = scenario["expect"]
                    if expect == "admitted":
                        self.assertEqual(result.decision.decision, "admitted")
                        self.same(schema, result, snapshot["after"])
                        if "effects" in scenario:
                            self.assertCountEqual(result.effects, scenario["effects"])
                    else:
                        decided = (
                            ("error", None)
                            if expect == "error"
                            else ("refused", expect)
                        )
                        self.assertEqual(
                            (result.decision.decision, result.decision.code), decided
                        )
                        self.assertIsNone(result.after)
                    run += 1
        self.assertGreater(run, 0)


if __name__ == "__main__":
    unittest.main()
