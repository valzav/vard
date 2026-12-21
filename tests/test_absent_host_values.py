"""A host value or a host function of an optional type may have no value: a snapshot
gives `null`, and a scenario states `absent` (docs/language-reference.md §4.13). A read
of an argument without a row stays an evaluation error."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file
from test_model_scenarios import Case, failed_lines

from vard import app_snapshot, application, asked, drive
from vard.prepared import Prepared
from vard.schema import Schema
from vard.snapshot import SnapshotError

MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied   blocked
    unknown  blocked

entity Item:
    id: int identity

state items: set[Item]

describe Host:
    host owner(s: text): text?
    host owner_if(b: bool): text?
    host label: text?
    host space(s: text): text
    host title: text

"""
ITEMS = {"1": {}}


def run(
    read: str, host: dict, args: dict | None = None, line: str = "exists {}"
) -> list:
    """The outcome rows of an attempt of an event that requires `exists READ`, or
    what `line` makes of READ."""
    body = (
        "event test(s: text, b: bool) by staff:\n"
        f"    requires:\n        {line.format(read)}  else unknown\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(model_file(MODEL + body))
        schema = Schema(application.load(str(path)))
        program = asked.event(Prepared(schema), "test")
        event, file = schema.event("test")
        snap = {
            "state": {"items": ITEMS},
            "host": host,
            "attempt": {
                "actor": "staff",
                "event": "test",
                "args": args or {"s": "a", "b": True},
            },
        }
        rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
        found = program.answer(rows, None)
        return sorted((form, code) for form, code, *_ in found["outcome"])


ADMITTED = [("admitted", "none")]
REFUSED = [("blocked", "unknown")]
ERROR = [("error", "evaluation")]


class Snapshots(unittest.TestCase):
    def test_a_row_whose_value_is_null_has_no_value(self):
        # A text argument: the snapshot gives the rows that the attempt reads.
        self.assertEqual(run("owner(s)", {"owner": [["a", "ann"]]}), ADMITTED)
        self.assertEqual(run("owner(s)", {"owner": [["a", None]]}), REFUSED)
        # A bool argument: the snapshot gives a row for each value.
        both = {"owner_if": [[True, "ann"], [False, None]]}
        self.assertEqual(run("owner_if(b)", both), ADMITTED)
        self.assertEqual(run("owner_if(b)", both, {"s": "a", "b": False}), REFUSED)

    def test_a_value_without_parameters_may_be_null(self):
        self.assertEqual(run("label", {"label": "x"}), ADMITTED)
        self.assertEqual(run("label", {"label": None}), REFUSED)

    def test_a_read_without_a_row_is_still_an_evaluation_error(self):
        self.assertEqual(run("owner(s)", {"owner": [["b", None]]}), ERROR)
        self.assertEqual(run("owner(s)", {"owner": []}), ERROR)

    def test_a_type_that_is_not_optional_refuses_null(self):
        # A host value of a required type is never missing, so the line compares it:
        # `vard check` reports `exists title`.
        for read, host, line, message in (
            (
                "space(s)",
                {"space": [["a", None]]},
                "exists {}",
                "host.space[0]: the value is null, but space always has a value",
            ),
            (
                "title",
                {"title": None},
                '{} == "x"',
                "host.title is null, but title always has a value",
            ),
        ):
            with self.subTest(read):
                with self.assertRaises(SnapshotError) as caught:
                    run(read, host, line=line)
                self.assertEqual(str(caught.exception), message)


ACTIONS = """\
describe Probe

codes:
    not_permitted  blocked
    unknown        blocked

entity Item:
    sku: text identity
    owner: text?

state items: set[Item]

describe Host:
    host owner_of(sku: text): text?
    host label: text?

contract stock
    actors: staff
    default deny: not_permitted
    events: claim, tag, note

event claim(sku: text) by staff:
    requires:
        exists owner_of(sku)  else unknown
    ensures:
        after.items == before.items + {Item(sku: sku, owner: owner_of(sku))}

event tag(sku: text) by staff:
    requires:
        exists label  else unknown
    ensures:
        after.items == before.items + {Item(sku: sku, owner: label)}

event note(sku: text) by staff:
    ensures:
        after.items == before.items + {Item(sku: sku, owner: owner_of(sku))}
"""
SCENARIOS = """\
describe ProbeScenarios as Probe from "actions.vard"

scenario "A claim takes the owner that the host has":
    given items == {}
    given owner_of("a") == "ann"
    when claim(sku: "a") by staff
    then after.items == {Item(sku: "a", owner: "ann")}
    refused unknown if owner_of("a") == absent

scenario "A tag takes the label that the host has":
    given items == {}
    given label == "x"
    when tag(sku: "a") by staff
    then after.items == {Item(sku: "a", owner: "x")}
    refused unknown if label == absent

scenario "A note without an owner records none":
    given items == {}
    given owner_of("a") == absent
    when note(sku: "a") by staff
    then after.items == {Item(sku: "a")}
    never after.items == {Item(sku: "a", owner: "ann")}
"""


class Scenarios(Case):
    def test_absent_states_that_the_host_has_no_value(self):
        files = {"actions.vard": ACTIONS, "actions_scenarios.vard": SCENARIOS}
        code, out = self.scenarios(files, "actions_scenarios.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("3 of 3 scenarios pass", out)

    def test_a_row_that_no_line_states_is_still_an_evaluation_error(self):
        # The host has a row for "b" only, so the claim of "a" reads no row.
        scenarios = SCENARIOS.replace(
            'given owner_of("a") == "ann"', 'given owner_of("b") == "bo"', 1
        )
        files = {"actions.vard": ACTIONS, "actions_scenarios.vard": scenarios}
        code, out = self.scenarios(files, "actions_scenarios.vard")
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out), ['then after.items == {Item(sku: "a", owner: "ann")}']
        )
        self.assertIn("an evaluation error", out)


class Drive(unittest.TestCase):
    def test_a_send_command_reports_a_row_without_a_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "actions.vard"
            path.write_text(ACTIONS)
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "claim")
        stated = {"owner_of": [["a", "ann"], ["b", "bo"]]}
        reported = {"owner_of": [["a", None]]}
        self.assertEqual(
            drive.merged(schema, program.hosts, stated, reported),
            {"owner_of": [["b", "bo"], ["a", None]]},
        )


if __name__ == "__main__":
    unittest.main()
