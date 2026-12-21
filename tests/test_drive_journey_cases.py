"""`vard drive --cases` runs the journeys with a check through a project's interface
(docs/cli.md).

tests/fixtures/crm implements no interface. Its perform command, in drive/crm.py, stands
for one: it sends the attempt that the case's element must send. Each test runs the
journeys of a copy of the project through that command: as written, with one fault in
the implementation or in the perform command, or with an interface that cannot perform
a step.
"""

from __future__ import annotations

import copy
import json
from unittest import mock

from test_drive import ALL as SCENARIOS_OF_EVENTS
from test_drive import APP, FAULTS, JOURNEYS, MOVES, TOML
from test_drive_cases import PRINTED, SENT, SUMMARY, CasesOf
from test_drive_journeys import (
    AFTER_A_FAILURE,
    CITED,
    CREATES,
    FIRST,
    MOVE,
    MOVES_WRITTEN,
    NOTED,
    NOTES,
    PASSING,
    RESETS,
    SEED,
)
from test_drive_planned import planned
from test_model_scenarios import SCENARIOS, SCREENS, crm, replaced

from vard import drive

JOURNEYS_PASS = "2 of 2 journeys pass; 3 of 3 lines pass\n"
FORM = f"      {SCREENS}:40: NewCustomerForm"
BOARD = f"      {SCREENS}:55: PipelineBoard"
RESET_BUTTON = f"      {SCREENS}:20: button"
# The perform command as it was before it held the host values of its case.
UNHELD = '    return send({"attempt": attempt})\n'
NO_ELEMENT = (
    "          not run: the plan of `vard journeys` gives this step no element: "
)
NO_CASE = "          not run: the element of this step gives the attempt no case: "
UNRUN = "          not run: a step of its journey was not run\n"
BUTTON = '    button "Reset data":\n        sends: reset_customers()\n'
DROPS = "    on_drop: move_customer(item.id, column)\n"
GONE = "A user adds a customer and deletes the one that the journey names"
DELETES = f"""
journey "{GONE}" by user from Workspace:
    given customers == {{}}
    does create_customer(input: CustomerFields(ada)) as created:
        given new_id == "c1"
        then after.customers == {{ada}}
    does delete_customer(id: "c1"):
        then after.customers == {{}}
"""


def at_a_step(then: str, event: str | None = None) -> str:
    """The end of the perform command, with another end for the steps of a journey, or
    for those of one event."""
    of = "" if event is None else f' and sends["event"] == "{event}"'
    return f'    if "journey" in case{of}:\n        {then}\n{SENT}'


class Through(CasesOf):
    def journeys(self, out: str) -> dict[str, str]:
        return self.marks(out, journeys=True)

    def steps(
        self, files: dict[str, str], code: int = 0
    ) -> list[tuple[str, dict, str]]:
        """The commands of the project that the journeys of a run start, after the
        cases of the scenarios: the name of each, what it got, and what it printed."""
        started: list[tuple[str, dict, str]] = []
        command = drive._Run.command

        def recorded(run, name: str, argv: tuple[str, ...], given: dict) -> str:
            printed = command(run, name, argv, given)
            started.append((name, copy.deepcopy(given), printed))
            return printed

        with mock.patch.object(drive._Run, "command", recorded):
            found, out = self.cases(files)
        self.assertEqual(found, code, out)
        of_journeys = [
            at
            for at, (name, given, _) in enumerate(started)
            if name == "perform" and "journey" in given["case"]
        ]
        # The load of a journey stands before its first step.
        return started[of_journeys[0] - 1 :] if of_journeys else []


class Conforming(Through):
    def test_each_journey_with_a_check_passes(self):
        code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), PASSING)
        self.assertIn(f"\n{SUMMARY}{JOURNEYS_PASS}", out)

    def test_a_project_with_journeys_and_no_case(self):
        files = crm()
        del files[SCENARIOS]
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertTrue(
            out.startswith(
                f"{JOURNEYS}\nPASS   {FIRST}\nPASS   {SEED}\n\n{JOURNEYS_PASS}"
            ),
            out,
        )


class Chain(Through):
    """One load, and then the case of each step on the state that the step before
    left."""

    def test_a_journey_is_loaded_once(self):
        started = self.steps(crm())
        self.assertEqual(
            [name for name, _, _ in started],
            ["load", "perform", "perform", "load", "perform"],
        )
        self.assertEqual(started[0][1], {"state": {"customers": {}}, "host": {}})

    def test_the_perform_command_gets_the_elements_and_the_case_of_the_step(self):
        _, printed, _ = self.run_in(crm(), ".", "cases")
        elements = json.loads(printed)["elements"]
        _, created, moved, _, reset = self.steps(crm())
        for _, given, _ in (created, moved, reset):
            self.assertEqual(sorted(given), ["case", "elements"])
            self.assertEqual(given["elements"], elements)
            # A step states no result: the check of the transition judges it.
            self.assertEqual(
                sorted(given["case"]),
                ["host", "journey", "outcome", "path", "sends", "state"],
            )
            self.assertEqual(given["case"]["outcome"], "admitted")
        self.assertEqual(
            created[1]["case"]["journey"],
            {"title": FIRST, "file": JOURNEYS, "line": 13},
        )
        self.assertEqual(moved[1]["case"]["journey"], created[1]["case"]["journey"])
        self.assertEqual(
            reset[1]["case"]["journey"], {"title": SEED, "file": JOURNEYS, "line": 26}
        )

    def test_the_element_of_a_step_is_that_of_the_plan_of_the_journeys(self):
        _, printed, _ = self.run_in(crm(), ".", "journeys")
        planned_steps = [
            step["element"]
            for journey in json.loads(printed)["journeys"]
            if journey["title"] in PASSING
            for step in journey["steps"]
            if "event" in step.get("does", {})
        ]
        performed = [
            given["case"]["path"][-1]["element"]
            for name, given, _ in self.steps(crm())
            if name == "perform"
        ]
        self.assertEqual(performed, planned_steps)
        self.assertEqual(len(performed), 3)

    def test_a_step_meets_the_state_that_the_step_before_left(self):
        _, created, moved, _, _ = self.steps(crm())
        new_id = json.loads(created[2])["response"]["new_id"]
        self.assertNotEqual(new_id, "c1")
        self.assertEqual(created[1]["case"]["state"], {"customers": {}})
        case = moved[1]["case"]
        self.assertEqual(list(case["state"]["customers"]), [new_id])
        # The argument from the response is what the implementation answered, and the
        # gesture names the record that the implementation holds.
        self.assertEqual(
            case["sends"],
            {
                "slot": "on_drop",
                "event": "move_customer",
                "arguments": {"id": new_id, "stage": "demo"},
                "actor": "user",
            },
        )
        self.assertEqual(
            case["path"][-1]["with"],
            {
                "item": {"state": "customers", "key": new_id},
                "column": {"value": "demo"},
            },
        )

    def test_a_key_that_the_path_names_is_a_key_of_the_state_of_the_case(self):
        # The implementation spells the identity of a record in another way than Vard
        # holds it. The perform command finds the record of the gesture in the state
        # of its case (docs/cli.md, Cases).
        written = "2026-12-14T12:00:00Z"
        files = crm()
        del files[SCENARIOS]
        for path in ("specs/data.vard", "specs/actions.vard"):
            files[path] = files[path].replace("id: text", "id: timestamp")
        files = replaced(
            files,
            TOML,
            'map = "drive/state.toml"',
            'read = ["python3", "drive/crm.py", "read"]',
        )
        files = replaced(files, TOML, 'sqlite = "drive/crm.db"\n', "")
        files[JOURNEYS] = files[JOURNEYS].replace('"c1"', f'"{written}"')
        files = replaced(files, APP, "uuid.uuid4().hex", f'"{written}"')
        # The read command of this project is one of the commands of a run.
        _, moved, _ = (
            given for name, given, _ in self.steps(files) if name == "perform"
        )
        case = moved["case"]
        item = case["path"][-1]["with"]["item"]
        self.assertEqual(case["sends"]["arguments"]["id"], written)
        self.assertNotEqual(item["key"], written)
        self.assertEqual(list(case["state"][item["state"]]), [item["key"]])

    def test_the_case_holds_the_host_values_at_its_step(self):
        *_, loaded, reset = self.steps(crm())
        self.assertEqual(loaded[1]["host"], {})
        self.assertEqual(list(reset[1]["case"]["host"]["seed_customers"]), ["c1"])


class Faults(Through):
    def test_a_fault_that_only_a_chain_shows(self):
        code, out = self.cases(self.performer(MOVES, MOVES_WRITTEN))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "PASS"})
        self.assertIn(
            f"FAIL   {FIRST}\n{CITED}{BOARD}, on_drop\n{MOVE}"
            "          failed: the implementation refused the attempt with NOT_FOUND; "
            "does not conform: admitted; mismatch at specs/actions.vard:41\n",
            out,
        )
        self.assertIn(f"\n{SUMMARY}1 of 2 journeys pass; 2 of 3 lines pass\n", out)

    def test_the_steps_after_a_failed_step_are_not_run(self):
        files = self.performer(*FAULTS["a new customer in another stage"][1:])
        self.assertEqual(
            [name for name, _, _ in self.steps(files, 1)],
            ["load", "perform", "load", "perform"],
        )
        code, out = self.cases(files)
        self.assertEqual(code, 1, out)
        self.assertIn(
            f"{FORM}, sends\n{CREATES}          failed: does not conform: admitted; "
            f"mismatch at specs/actions.vard:23\n{BOARD}\n{MOVE}{AFTER_A_FAILURE}",
            out,
        )

    def test_a_perform_command_that_does_not_hold_the_host_values_of_the_case(self):
        # Nothing is loaded after the block under `elsewhere`, so only the perform
        # command can hold the seed that the block states.
        code, out = self.cases(self.performer(SENT, UNHELD))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "FAIL"})
        self.assertIn(
            f"FAIL   {SEED}\n{RESET_BUTTON}, sends\n{RESETS}"
            "          failed: does not conform: admitted; mismatch at "
            "specs/actions.vard:45\n",
            out,
        )

    def test_a_problem_of_the_interface_fails_the_step(self):
        shown = at_a_step(
            'return {**send({"host": case["host"], "attempt": attempt}), "problems": '
            '["the board shows the card under Prospect"]}',
            "move_customer",
        )
        code, out = self.cases(self.performer(SENT, shown))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "PASS"})
        self.assertIn(
            f"{BOARD}, on_drop\n{MOVE}"
            "          failed: the board shows the card under Prospect\n",
            out,
        )

    def test_an_interface_that_gives_a_step_no_outcome(self):
        nothing = at_a_step('return {"problems": ["the page has no form"]}')
        code, out = self.cases(self.performer(SENT, nothing))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "FAIL"})
        self.assertIn(f"{CREATES}          failed: the page has no form\n", out)

    def test_an_interface_that_stops_the_attempt_of_a_step(self):
        stopped = at_a_step('return {"stopped": True}', "create_customer")
        code, out = self.cases(self.performer(SENT, stopped))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.journeys(out), {FIRST: "FAIL", SEED: "PASS"})
        self.assertIn(
            f"{CREATES}          failed: the interface stopped the attempt before it "
            "sent it; ",
            out,
        )
        self.assertIn(f"\n{BOARD}\n{MOVE}{AFTER_A_FAILURE}", out)

    def test_a_perform_command_that_fails_at_a_step(self):
        files = self.performer(
            PRINTED,
            '        if "journey" in given["case"]:\n'
            '            sys.exit("no browser")\n' + PRINTED,
        )
        code, out = self.cases(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), dict.fromkeys(SCENARIOS_OF_EVENTS, "PASS"))
        self.assertEqual(self.journeys(out), {FIRST: "ERROR", SEED: "ERROR"})
        self.assertIn(
            f"{CREATES}          not checked: the perform command exited with 1: no "
            "browser\n",
            out,
        )
        self.assertIn(
            "0 of 2 journeys pass; 0 of 3 lines pass; 2 not checked; 1 not run\n", out
        )


class Unserved(Through):
    """A journey with a step that the interface cannot perform is not run through the
    interface, and the run does not fail for it."""

    def test_a_step_that_the_plan_gives_no_element(self):
        files = replaced(crm(), SCREENS, BUTTON, "")
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "SKIP"})
        self.assertIn(
            f"SKIP   {SEED}\n{RESETS}{NO_ELEMENT}no element sends reset_customers\n",
            out,
        )
        self.assertIn("\n1 of 2 journeys pass; 2 of 3 lines pass; 1 not run\n", out)
        # The journey has no step that the interface performs, and nothing is loaded
        # for it.
        self.assertEqual(
            [name for name, _, _ in self.steps(files)], ["load", "perform", "perform"]
        )

    def test_an_element_that_chooses_its_event_performs_no_step(self):
        chosen = (
            '    on_drop: if column == "closed" then delete_customer(item.id) '
            "else move_customer(item.id, column)\n"
        )
        files = replaced(crm(), SCREENS, DROPS, chosen)
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "SKIP", SEED: "PASS"})
        # No step of the journey is performed, the one before that step too.
        self.assertIn(
            f"SKIP   {FIRST}\n{CITED}{FORM}\n{CREATES}{UNRUN}{BOARD}\n{MOVE}{NO_CASE}"
            "PipelineBoard chooses its event with `if`; the plan covers no condition\n",
            out,
        )
        self.assertIn("\n1 of 2 journeys pass; 1 of 3 lines pass; 2 not run\n", out)
        self.assertEqual(
            [name for name, _, _ in self.steps(files)], ["load", "perform"]
        )

    def test_an_element_that_sends_its_event_under_a_condition(self):
        files = replaced(
            crm(),
            SCREENS,
            "        sends: reset_customers()\n",
            "        sends: reset_customers() when customers != {}\n",
        )
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "SKIP"})
        self.assertIn(
            f"{RESET_BUTTON}\n{RESETS}{NO_CASE}the button at line 20 sets sends under "
            "`when`; the plan covers no condition\n",
            out,
        )

    def test_an_element_that_cannot_send_the_attempt_on_the_state_held(self):
        # The journey names the new customer by the identity that it chose, and the
        # implementation chose another one: no row of the table holds the button.
        files = crm()
        files[JOURNEYS] += DELETES
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {**PASSING, GONE: "SKIP"})
        self.assertIn(
            f"SKIP   {GONE}\n      {SCREENS}:35: button\n      {JOURNEYS}:39: does "
            f'delete_customer(id: "c1"):\n{NO_CASE}the state before holds no record c1 '
            "of customers\n",
            out,
        )
        self.assertIn("\n2 of 3 journeys pass; 4 of 5 lines pass; 1 not run\n", out)
        # The step before it was performed, and passed.
        self.assertEqual(
            [name for name, _, _ in self.steps(files)][-2:], ["load", "perform"]
        )
        # The send command sends the attempt whatever the interface shows, and the
        # implementation refuses it.
        code, out = self.drive(files, JOURNEYS)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.journeys(out), {**PASSING, GONE: "FAIL"})

    def test_the_first_slot_that_can_send_the_attempt_sends_it(self):
        # The board sends one event by two slots. The first writes another stage than
        # the step states, so the second sends the attempt.
        files = replaced(
            crm(),
            "specs/ui_kit.vard",
            "    on_drop: event\n",
            "    on_close: event\n    on_drop: event\n",
        )
        files = replaced(
            files,
            SCREENS,
            DROPS,
            '    on_close: move_customer(item.id, "closed")\n' + DROPS,
        )
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), PASSING)
        _, _, moved, _, _ = self.steps(files)
        self.assertEqual(moved[1]["case"]["sends"]["slot"], "on_drop")


class Planned(Through):
    def test_a_journey_that_reads_a_planned_declaration(self):
        files = planned()
        files[JOURNEYS] += NOTES
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {**PASSING, NOTED: "PLAN"})
        self.assertIn(
            f'      {JOURNEYS}:37: journey "{NOTED}" by user from Workspace:\n'
            "          planned: it reads a planned declaration: "
            f"{JOURNEYS}:39: `reminders` is not in scope\n",
            out,
        )
        self.assertIn("\n2 of 3 journeys pass; 3 of 4 lines pass; 1 planned\n", out)

    def test_a_planned_element_performs_no_step(self):
        # The implementation meets the built model, which holds no planned element.
        # The plan of `vard journeys` reads the whole model, and names the planned
        # button for the step.
        archive = (
            '\nview Archive:\n    planned "ROAD-11"\n'
            '    button "Reset data":\n        sends: reset_customers()\n'
        )
        files = replaced(crm(), SCREENS, BUTTON, "")
        files[SCREENS] += archive
        heading = f'journey "{SEED}" by user'
        files = replaced(files, JOURNEYS, f"{heading} from Workspace:", f"{heading}:")
        _, printed, _ = self.run_in(files, ".", "journeys")
        plan = json.loads(printed)
        (seed,) = (j for j in plan["journeys"] if j["title"] == SEED)
        self.assertIn("element", seed["steps"][-1])
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.journeys(out), {FIRST: "PASS", SEED: "SKIP"})
        self.assertIn(
            f"SKIP   {SEED}\n{RESETS}{NO_ELEMENT}no element sends reset_customers\n",
            out,
        )
