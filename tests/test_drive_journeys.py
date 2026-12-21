"""`vard drive` runs the journeys with a check against an implementation (docs/cli.md).

tests/fixtures/crm holds two journeys with a check, and one without. Each test runs
them against a copy of the implementation in drive/crm.py: as written, or with one fault.
A journey is one chain of attempts on the state that the implementation carries, so some
of these faults pass every scenario of an event and fail a journey.
"""

from __future__ import annotations

import copy
import json
from unittest import mock

from test_drive import ALL as SCENARIOS_OF_EVENTS
from test_drive import (
    APP,
    FAULTS,
    JOURNEYS,
    LOAD,
    MOVES,
    RESET_RULE,
    RESET_UNLOWERED,
    SCENARIOS,
    Case,
)
from test_drive_planned import planned
from test_model_scenarios import ACTIONS, crm, replaced

from vard import drive

UNCHECKED = "A user adds a customer and moves it to the demo"
FIRST = "A user adds the first customer and moves it to the demo"
SEED = "A user starts again from the seed"
PASSING = {FIRST: "PASS", SEED: "PASS"}

CREATES = "      specs/journeys.vard:18: does create_customer(input: CustomerFields(ada)) as created:\n"
MOVE = '      specs/journeys.vard:23: does move_customer(id: created.new_id, stage: "demo"):\n'
RESETS = "      specs/journeys.vard:31: does reset_customers():\n"
CITED = '      story "F2", milestone "sales/first-demo"\n'
AFTER_A_FAILURE = "          not run: a step before it did not pass\n"

# The send command holds the seed that its snapshot states.
HELD = '            hold_seed(conn, snapshot.get("host", {}))\n'
# A move that finds a customer only under an identity as short as a scenario writes
# one. The implementation chooses a longer one for a new customer.
MOVES_WRITTEN = '    if len(id) > 8:\n        raise Refused("NOT_FOUND")\n' + MOVES


class Journeys(Case):
    def journeys(self, out: str) -> dict[str, str]:
        return self.marks(out, journeys=True)


class Conforming(Journeys):
    def test_each_journey_with_a_check_passes(self):
        for args in ((), (JOURNEYS,)):
            with self.subTest(args):
                code, out = self.drive(crm(), *args)
                self.assertEqual(code, 0, out)
                # The journey without a check is not a journey of the run.
                self.assertIn(f'journey "{UNCHECKED}"', crm()[JOURNEYS])
                self.assertEqual(self.journeys(out), PASSING)
                self.assertIn("\n2 of 2 journeys pass; 3 of 3 lines pass\n", out)

    def test_a_run_of_the_journeys_alone_counts_no_scenario(self):
        printed = (
            f"{JOURNEYS}\nPASS   {FIRST}\nPASS   {SEED}\n\n"
            "2 of 2 journeys pass; 3 of 3 lines pass\n"
        )
        self.assertEqual(self.drive(crm(), JOURNEYS), (0, printed))

    def test_the_checks_of_a_journey_are_not_compared(self):
        # The journey writes the identity `c1` for the new customer, in the response
        # that it chooses and in its checks. The implementation chooses another one.
        journey = crm()[JOURNEYS].split(f'journey "{FIRST}"')[1].split("\njourney ")[0]
        for line in (
            'given new_id == "c1"',
            "then after.customers == {ada}",
            "sees customers == {ada}",
            'then after.customers["c1"] == ada with (stage: "demo")',
        ):
            self.assertIn(line, journey)
        self.assertIn("uuid.uuid4().hex", crm()[APP])


class Chain(Journeys):
    """One load, and then each attempt on the state that the attempt before left."""

    def commands(self, files: dict[str, str]) -> list[tuple[str, dict, str]]:
        """The commands of the project that a run of the journeys starts: the name of
        each, what it got, and what it printed."""
        started: list[tuple[str, dict, str]] = []
        command = drive._Run.command

        def recorded(run, name: str, argv: tuple[str, ...], given: dict) -> str:
            printed = command(run, name, argv, given)
            started.append((name, copy.deepcopy(given), printed))
            return printed

        with mock.patch.object(drive._Run, "command", recorded):
            code, out = self.drive(files, JOURNEYS)
        self.assertEqual(code, 0, out)
        return started

    def test_a_journey_is_loaded_once(self):
        started = self.commands(crm())
        self.assertEqual(
            [name for name, _, _ in started], ["load", "send", "send", "load", "send"]
        )
        # The load gets the state and the host values that the journey starts with.
        self.assertEqual(started[0][1], {"state": {"customers": {}}, "host": {}})

    def test_a_step_runs_on_the_state_that_the_step_before_left(self):
        _, created, moved, _, _ = self.commands(crm())
        new_id = json.loads(created[2])["response"]["new_id"]
        self.assertEqual(created[1]["state"], {"customers": {}})
        self.assertEqual(list(moved[1]["state"]["customers"]), [new_id])
        self.assertEqual(moved[1]["state"]["customers"][new_id]["name"], "Ada Lovelace")

    def test_an_argument_from_a_response_is_what_the_implementation_answered(self):
        _, created, moved, _, _ = self.commands(crm())
        new_id = json.loads(created[2])["response"]["new_id"]
        self.assertNotEqual(new_id, "c1")
        self.assertEqual(
            moved[1]["attempt"],
            {
                "event": "move_customer",
                "args": {"id": new_id, "stage": "demo"},
                "actor": "user",
            },
        )

    def test_a_send_gets_the_host_values_at_its_step(self):
        *_, loaded, reset = self.commands(crm())
        self.assertEqual(loaded[1]["host"], {})
        self.assertEqual(list(reset[1]["host"]["seed_customers"]), ["c1"])

    def test_a_fault_that_only_a_chain_shows(self):
        code, out = self.drive(self.app(MOVES, MOVES_WRITTEN))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "PASS"})
        self.assertIn(
            f"FAIL   {FIRST}\n{CITED}{MOVE}"
            "          failed: the implementation refused the attempt with NOT_FOUND; "
            "does not conform: admitted; mismatch at specs/actions.vard:41\n",
            out,
        )
        self.assertIn("\n1 of 2 journeys pass; 2 of 3 lines pass\n", out)

    def test_a_send_that_does_not_hold_the_host_values_fails_the_step(self):
        # Nothing is loaded after the block under `elsewhere`, so only the send
        # command can hold the seed that the block states.
        code, out = self.drive(self.app(HELD, ""))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "FAIL"})
        self.assertIn(
            f"FAIL   {SEED}\n{RESETS}"
            "          failed: does not conform: admitted; mismatch at "
            "specs/actions.vard:45\n",
            out,
        )


class Failures(Journeys):
    def test_the_steps_after_a_failed_step_are_not_run(self):
        code, out = self.drive(self.app(*FAULTS["a new customer in another stage"][1:]))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "PASS"})
        self.assertIn(
            f"FAIL   {FIRST}\n{CITED}{CREATES}"
            "          failed: does not conform: admitted; mismatch at "
            f"specs/actions.vard:23\n{MOVE}{AFTER_A_FAILURE}",
            out,
        )
        self.assertIn("\n1 of 2 journeys pass; 1 of 3 lines pass; 1 not run\n", out)

    def test_a_journey_that_passes_does_not_print_its_citation(self):
        code, out = self.drive(crm())
        self.assertEqual(code, 0, out)
        self.assertNotIn("story", out)

    def test_a_step_that_could_not_be_checked(self):
        extra = '        insert(conn, "customers", "zz", dict.fromkeys(FIELDS, "prospect"))\n'
        code, out = self.drive(self.app(LOAD, LOAD + extra), JOURNEYS)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.journeys(out), {FIRST: "ERROR", SEED: "ERROR"})
        unloaded = (
            "          not checked: the state read after the load is not the "
            "journey's: customers holds zz, which was not loaded\n"
        )
        self.assertIn(f"{CITED}{CREATES}{unloaded}{MOVE}{AFTER_A_FAILURE}", out)
        self.assertIn(f"{RESETS}{unloaded}", out)
        self.assertIn(
            "\n0 of 2 journeys pass; 0 of 3 lines pass; 2 not checked; 1 not run\n", out
        )

    def test_a_journey_whose_transition_cannot_be_checked_is_not_run(self):
        files = replaced(crm(), ACTIONS, RESET_RULE, RESET_RULE + RESET_UNLOWERED)
        code, out = self.drive(files, JOURNEYS)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "SKIP"})
        self.assertIn(
            f"{RESETS}          not run: event reset_customers: a record that a line "
            "builds, in a list or a set of records that a line writes out or joins, "
            "does not lower yet, so the transition cannot be checked\n",
            out,
        )

    def test_a_journey_without_an_attempt_is_not_run(self):
        files = crm()
        files[JOURNEYS] += (
            '\njourney "A user looks at an empty workspace" by user from Workspace:\n'
            "    given customers == {}\n    sees customers == {}\n"
        )
        code, out = self.drive(files, JOURNEYS)
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.journeys(out),
            {**PASSING, "A user looks at an empty workspace": "SKIP"},
        )
        self.assertIn(
            f'      {JOURNEYS}:34: journey "A user looks at an empty workspace" by user '
            "from Workspace:\n          not run: the journey has no `does` step of an "
            "event, so the implementation performs nothing of it\n",
            out,
        )


NOTED = "A user notes what to do next and sees it"
NOTES = f"""
journey "{NOTED}" by user from Workspace:
    given customers == {{ada}}
    given reminders == {{}}
    does add_reminder(input: ReminderFields(customer: ada, body: "Call back")):
        given new_id == "r1"
        then after.reminders == {{Reminder(id: "r1", customer: ada, body: "Call back")}}
"""


class Planned(Journeys):
    """A journey with a check that reads a planned declaration is not run: the
    implementation does not hold the declaration yet."""

    def test_a_journey_that_reads_a_planned_declaration(self):
        files = planned()
        files[JOURNEYS] += NOTES
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {**PASSING, NOTED: "PLAN"})
        self.assertIn(
            f'      {JOURNEYS}:37: journey "{NOTED}" by user from Workspace:\n'
            "          planned: it reads a planned declaration: "
            f"{JOURNEYS}:39: `reminders` is not in scope\n",
            out,
        )
        self.assertIn("\n2 of 3 journeys pass; 3 of 4 lines pass; 1 planned\n", out)

    def test_a_value_of_the_journey_that_closes_at_the_margin(self):
        # A value may close at the margin (§1.2), and the line that reads the planned
        # declaration stands after it. The journeys beside this one still run, so a
        # fault of the implementation shows.
        files = planned()
        files[JOURNEYS] += NOTES.replace("{ada}", "{\n        ada\n}")
        code, out = self.drive(replaced(files, APP, MOVES, MOVES_WRITTEN))
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.journeys(out), {FIRST: "FAIL", SEED: "PASS", NOTED: "PLAN"}
        )
        self.assertEqual(
            out.count(
                "          planned: it reads a planned declaration: "
                f"{JOURNEYS}:41: `reminders` is not in scope\n"
            ),
            1,
        )

    def test_a_planned_declaration_in_a_given_line_of_the_file(self):
        # Every journey of the file states that line.
        journey = f'\njourney "{FIRST}"'
        files = replaced(
            planned(), JOURNEYS, journey, "\ngiven reminders == {}\n" + journey
        )
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "PLAN", SEED: "PLAN"})
        self.assertEqual(
            out.count(
                "          planned: it reads a planned declaration: "
                f"{JOURNEYS}:13: `reminders` is not in scope\n"
            ),
            2,
        )
        # The scenarios of the events that are built run as before.
        self.assertIn(f"{SCENARIOS}\nPASS ", out)

    def test_the_whole_model_still_runs_the_journey(self):
        files = planned()
        files[JOURNEYS] += NOTES
        code, out, _ = self.run_in(files, ".", "scenarios")
        self.assertEqual(code, 0, out)
        self.assertIn("\n3 of 3 journeys pass; 2 not run\n", out)
