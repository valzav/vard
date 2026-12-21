"""`vard drive`, `vard cases`, and `vard journeys` on a project with planned declarations
(docs/language-reference.md §10.6, docs/cli.md).

Each test adds to a copy of tests/fixtures/crm what two roadmap items will build: a field
of `Customer`, and reminders, with their state, their event, a scenario of that event, a
form that sends it, and a journey that takes the step. The implementation in
drive/crm.py and the state map stay as they are, unless a test builds the item.
"""

from __future__ import annotations

import json

from test_drive import ALL, APP, MAP, Case, failing, mark
from test_model_scenarios import ACTIONS, SCENARIOS, SCREENS, crm, replaced

DATA = "specs/data.vard"
JOURNEYS = "specs/journeys.vard"
REMINDER = "Adding a reminder keeps it with its customer"
WHEN = (
    f"      {SCENARIOS}:47: when add_reminder(input: ReminderFields(customer: ada, "
    'body: "Call back")) by user\n'
)

TIER = """\
    tier: text = "standard", label "Tier"
        planned "ROAD-09"
        > The tier decides the discount of a customer.
"""
REMINDERS = """
entity Reminder:
    planned "ROAD-07"
    > What a user must not forget about a customer.
    id: text identity
    customer: Customer
    body: text, label "Reminder"

state reminders: set[Reminder]
    planned "ROAD-07"
"""
EVENT = """
input ReminderFields: Reminder[customer, body]
    planned "ROAD-07"

event add_reminder(input: ReminderFields) by user:
    planned "ROAD-07"
    > The implementation does not hold reminders yet.
    returns:
        new_id: text
    ensures:
        after.reminders == before.reminders + {Reminder(input, id: new_id)}
"""
SCENARIO = f"""
scenario "{REMINDER}":
    given customers == {{ada}}
    given reminders == {{}}
    when add_reminder(input: ReminderFields(customer: ada, body: "Call back")) by user
    then after.reminders == {{Reminder(id: "r1", customer: ada, body: "Call back")}}
    then new_id == "r1"
"""
FORM = """
form NewReminderForm:
    planned "ROAD-07"
    > Start from `src/components/ReminderForm.tsx`.
    title: "Add reminder"
    input: ReminderFields
    fields ReminderFields
    sends: add_reminder(draft)
"""
JOURNEY = """
journey "A user notes what to do next" by user from Workspace:
    does add_reminder
"""

# The implementation of the item: a table, the event, and the load of the state.
TABLE = "    return conn\n"
BUILT_TABLE = (
    '    conn.execute("create table if not exists reminders (id text primary key, "\n'
    '                 "customer text not null, body text not null)")\n'
    "    return conn\n"
)
RESET = "def reset_customers(conn: sqlite3.Connection) -> dict:\n"
BUILT_EVENT = (
    "def add_reminder(conn: sqlite3.Connection, input: dict) -> dict:\n"
    "    new_id = uuid.uuid4().hex\n"
    '    conn.execute("insert into reminders values (?, ?, ?)",\n'
    '                 (new_id, input["customer"], input["body"]))\n'
    '    return {"new_id": new_id}\n\n\n'
)
LISTED = "        reset_customers,\n"
LOADED = '        hold_seed(conn, snapshot["host"])\n'
BUILT_LOAD = (
    '        for ident, fields in snapshot["state"].get("reminders", {}).items():\n'
    '            conn.execute("insert into reminders values (?, ?, ?)",\n'
    '                         (ident, fields["customer"], fields["body"]))\n'
)
BUILT_MAP = '\n[states.reminders]\nquery = "select id, customer, body from reminders"\n'


def planned(tier: bool = True) -> dict[str, str]:
    """The CRM with what the two items will build, each part with its mark."""
    files = crm()
    if tier:
        stage = '    stage: Stage, label "Stage"\n'
        files = replaced(files, DATA, stage, stage + TIER)
    files = replaced(
        files, ACTIONS, "reset_customers\n", "reset_customers, add_reminder\n"
    )
    for name, text in (
        (DATA, REMINDERS),
        (ACTIONS, EVENT),
        (SCENARIOS, SCENARIO),
        (SCREENS, FORM),
        (JOURNEYS, JOURNEY),
    ):
        files[name] += text
    return files


def built(files: dict[str, str]) -> dict[str, str]:
    """The project with an implementation that holds reminders, and a map that reads
    them."""
    files = replaced(files, APP, TABLE, BUILT_TABLE)
    files = replaced(files, APP, RESET, BUILT_EVENT + RESET)
    files = replaced(files, APP, LISTED, LISTED + "        add_reminder,\n")
    files = replaced(files, APP, LOADED, BUILT_LOAD + LOADED)
    return {**files, MAP: files[MAP] + BUILT_MAP}


class Scenarios(Case):
    def test_the_run_passes_while_the_implementation_lacks_what_is_planned(self):
        files = planned()
        self.assertEqual((files[APP], files[MAP]), (crm()[APP], crm()[MAP]))
        for args in ((), (SCENARIOS,)):
            with self.subTest(args):
                code, out = self.drive(files, *args)
                self.assertEqual(code, 0, out)
                self.assertEqual(
                    self.marks(out), {**dict.fromkeys(ALL, "PASS"), REMINDER: "PLAN"}
                )
                self.assertIn(
                    WHEN + "          planned: ROAD-07; drive/state.toml: "
                    "states.reminders must give",
                    out,
                )
                self.assertIn(
                    "5 of 6 scenarios pass; 13 of 14 lines pass; 1 planned\n", out
                )

    def test_a_line_of_a_planned_event_that_passes_fails_the_run(self):
        # The field of the other item is still planned: the event runs on the model of
        # its own item, which holds no such field.
        code, out = self.drive(built(planned()))
        self.assertEqual(code, 1, out)
        self.assertEqual(
            self.marks(out), {**dict.fromkeys(ALL, "PASS"), REMINDER: "FAIL"}
        )
        self.assertIn(
            WHEN + '          passed unexpectedly: its event is planned for "ROAD-07", '
            "and the implementation meets this line; remove the mark `planned`\n",
            out,
        )
        self.assertIn(
            "5 of 6 scenarios pass; 13 of 14 lines pass; 1 passed unexpectedly\n", out
        )

    def test_an_implementation_that_holds_the_state_and_fails_the_event(self):
        files = replaced(
            built(planned()),
            APP,
            '    return {"new_id": new_id}\n\n\ndef reset',
            "    return {}\n\n\ndef reset",
        )
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out)[REMINDER], "PLAN")
        self.assertIn(WHEN + "          planned: ROAD-07; ", out)

    def test_the_marks_removed_the_built_item_runs_as_any_other(self):
        files = built(planned())
        for name in (DATA, ACTIONS, SCREENS):
            files[name] = files[name].replace('    planned "ROAD-07"\n', "")
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), dict.fromkeys([*ALL, REMINDER], "PASS"))
        self.assertIn("6 of 6 scenarios pass; 14 of 14 lines pass\n", out)

    def test_an_item_that_reads_another_item_stays_planned(self):
        # The entity is of another item, so the model of the event's item lacks it.
        files = replaced(
            built(planned()),
            DATA,
            'entity Reminder:\n    planned "ROAD-07"\n',
            'entity Reminder:\n    planned "ROAD-08"\n',
        )
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out)[REMINDER], "PLAN")
        self.assertIn(WHEN + "          planned: ROAD-07; ", out)
        self.assertIn("the model does not check", out)

    def test_a_table_of_drive_failing_on_a_planned_scenario_is_a_problem(self):
        code, out = self.drive(failing(planned(), mark(REMINDER, "ROAD-07")))
        self.assertEqual(code, 2, out)
        self.assertIn(
            f'[[drive.failing]] marks the scenario "{REMINDER}" of {SCENARIOS}, and '
            'the event of that scenario is planned for "ROAD-07": the mark `planned` '
            "holds its lines, so remove this one",
            out,
        )
        self.assertEqual(self.marks(out), {})


class Cases(Case):
    def test_a_planned_element_and_a_planned_event_are_not_in_the_plan(self):
        code, out, err = self.run_in(planned(), ".", "cases")
        self.assertEqual((code, err), (0, ""), out)
        plan = json.loads(out)
        whole = json.loads(self.run_in(crm(), ".", "cases")[1])
        self.assertEqual(plan, whole)
        self.assertNotIn("add_reminder", out)

    def test_the_cases_run_as_without_the_planned_declarations(self):
        code, out = self.drive(planned(), "--cases")
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 5 scenarios pass; 7 of 7 cases pass\n", out)
        self.assertNotIn(REMINDER, out)


class Journeys(Case):
    def test_the_plan_says_what_is_planned(self):
        code, out, _ = self.run_in(planned(), ".", "journeys")
        self.assertEqual(code, 0, out)
        plan = json.loads(out)
        marked = [e for e in plan["elements"] if "planned" in e]
        self.assertTrue(marked)
        form = next(e for e in marked if e.get("name") == "NewReminderForm")
        self.assertEqual(form["planned"], "ROAD-07")
        # A mark covers the element with each element inside it, and no other.
        self.assertEqual(
            {e["id"] for e in marked},
            {
                form["id"],
                *(e["id"] for e in plan["elements"] if e.get("inside") == form["id"]),
            },
        )
        self.assertEqual({e["planned"] for e in marked}, {"ROAD-07"})
        steps = [step for journey in plan["journeys"] for step in journey["steps"]]
        taken = [step["does"] for step in steps if "does" in step]
        self.assertEqual(
            [does.get("planned") for does in taken], [None] * 5 + ["ROAD-07"]
        )
        self.assertEqual(
            taken[-1], {"event": "add_reminder", "arguments": {}, "planned": "ROAD-07"}
        )

    def test_a_project_without_a_mark_names_none(self):
        code, out, _ = self.run_in(crm(), ".", "journeys")
        self.assertEqual(code, 0, out)
        self.assertNotIn("planned", out)
