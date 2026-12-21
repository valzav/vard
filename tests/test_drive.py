"""`vard drive` runs a model's scenarios against an implementation (docs/cli.md).

tests/fixtures/crm holds a small implementation of its events over SQLite, in
drive/crm.py, with the two commands that `[drive]` of its vard.toml names. Each test runs
the project's scenarios against a copy of it: as written, with one fault in the
implementation, or with a command or a map that breaks the run.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_model_scenarios import ACTIONS, SCENARIOS, crm, replaced
from test_project import ProjectCase

from vard import application, asked, drive, project, settings
from vard.model_scenarios import state_tables
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.scenario_cases import table_records
from vard.schema import Schema
from vard.snapshot import SnapshotError

ROOT = Path(__file__).resolve().parent.parent
APP = "drive/crm.py"
MAP = "drive/state.toml"
JOURNEYS = "specs/journeys.vard"
TOML = "vard.toml"

CREATE = "Creating a customer adds one record under the new id"
EDIT = "Editing a customer replaces its fields"
DELETE = "Deleting a customer removes only that record"
MOVE = "Moving a customer changes only its stage"
RESET = "Resetting the data replaces the customers with the seed"
ALL = [CREATE, EDIT, DELETE, MOVE, RESET]

ANSWER = "        json.dump(send(given), sys.stdout)\n"
LOAD = """\
        for ident, fields in snapshot["state"]["customers"].items():
            insert(conn, "customers", ident, fields)
"""
SEED = """\
        for ident, fields in host["seed_customers"].items():
            insert(conn, "seed", ident, fields)
"""
PERFORM = '            return {"response": EVENTS[attempt["event"]](conn, **attempt["args"])}\n'
MOVES = '    conn.execute("update customers set stage = ? where id = ?", (stage, id))\n'

DELETES = (
    'existing(conn, id)\n    conn.execute("delete from customers where id = ?", (id,))\n'
    "    return {}\n\n\ndef move_customer"
)
# One fault for each event: the scenario that it fails, the text of drive/crm.py that it
# replaces, and the replacement.
FAULTS = {
    "a new customer in another stage": (
        CREATE,
        '    insert(conn, "customers", new_id, input)\n',
        '    insert(conn, "customers", new_id, {**input, "stage": "closed"})\n',
    ),
    "a response that names another record": (
        CREATE,
        '    return {"new_id": new_id}\n',
        '    return {"new_id": "another"}\n',
    ),
    "an edit that drops a field": (
        EDIT,
        '    insert(conn, "customers", id, input)\n',
        '    insert(conn, "customers", id, {**input, "phone": ""})\n',
    ),
    "a deletion of every customer": (
        DELETE,
        DELETES,
        DELETES.replace(' where id = ?", (id,))', '")'),
    ),
    "a move of every customer": (
        MOVE,
        MOVES,
        '    conn.execute("update customers set stage = ?", (stage,))\n',
    ),
    "a reset that keeps the customers": (
        RESET,
        '    conn.execute("delete from customers")\n    conn.execute(f"insert',
        '    conn.execute(f"insert',
    ),
}

# A rule that does not lower, so that the scenario of reset_customers is not run.
RESET_RULE = "        after.customers == seed_customers\n"
RESET_UNLOWERED = (
    "        some(c in before.customers where "
    'count({c with (name: "x")}) >= 0) or true\n'
)


# The text of three `refused` lines of the CRM's scenarios, one in each of EDIT, DELETE,
# and MOVE.
MISSING = 'refused customer_missing if id == "missing"'
EMPTIED = "refused customer_missing if before.customers == {grace}"
NAMED = 'never after.customers["c1"].name == "Ada King"'


def mark(
    scenario: str, reason: str, line: str | None = None, file: str = SCENARIOS
) -> dict[str, str]:
    """A mark of `[[drive.failing]]`: without line, the scenario's `when` line."""
    found = {"file": file, "scenario": scenario, "reason": reason}
    return found if line is None else {**found, "line": line}


def failing(files: dict[str, str], *marks: dict[str, str]) -> dict[str, str]:
    """The project with one table of `[[drive.failing]]` for each mark."""
    tables = "".join(
        "\n[[drive.failing]]\n"
        + "".join(f"{key} = {json.dumps(value)}\n" for key, value in found.items())
        for found in marks
    )
    return {**files, TOML: files[TOML] + tables}


PRODUCT = {
    "name": "Field Guide",
    "supplier_name": "Acme Books",
    "status": "on_sale",
    "categories": ["books", "games"],
    "launch_date": "2026-09-01",
    "featured": False,
    "tax_mode": "exclusive",
    "tax_pct": "10.00",
    "price": "20.00",
    "discount_pct": "5.00",
    "sale_price": "19.00",
    "created_at": "2026-09-01T09:00:00Z",
    "updated_at": "2026-09-01T09:00:00Z",
}


class Case(ProjectCase):
    def drive(self, files: dict[str, str], *args: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", "drive", *args)
        self.assertEqual(err, "")
        return code, out

    def marks(self, out: str, journeys: bool = False) -> dict[str, str]:
        """The mark of each scenario that the output lists or, with journeys, of each
        journey of the CRM: the output lists them under the file that holds them."""
        found = {}
        under = None
        for line in out.splitlines():
            if line.endswith(".vard") and not line.startswith(" "):
                under = line
            mark, _, name = line.partition("  ")
            if mark in ("PASS", "FAIL", "ERROR", "SKIP", "KNOWN", "PLAN") and (
                (under == JOURNEYS) == journeys
            ):
                found[name.strip()] = mark
        return found

    def app(self, old: str, new: str) -> dict[str, str]:
        """The project with one change to its implementation or its commands."""
        return replaced(crm(), APP, old, new)

    def only(self, mark: str, name: str) -> dict[str, str]:
        return {scenario: mark if scenario == name else "PASS" for scenario in ALL}


class Conforming(Case):
    def test_every_line_passes(self):
        # Five correct cases, four `refused` lines, and three `never` lines.
        for args in ((), (SCENARIOS,)):
            with self.subTest(args):
                code, out = self.drive(crm(), *args)
                self.assertEqual(code, 0, out)
                self.assertEqual(self.marks(out), dict.fromkeys(ALL, "PASS"))
                self.assertIn("5 of 5 scenarios pass; 13 of 13 lines pass\n", out)

    def test_the_run_reads_the_state_that_the_implementation_holds(self):
        # A new customer's identity is the implementation's, not the `c3` of the
        # scenario, so the case passes only on the state read after the event.
        self.assertIn('then new_id == "c3"', crm()[SCENARIOS])
        self.assertIn("uuid.uuid4().hex", crm()[APP])

    def test_a_scenario_whose_transition_does_not_lower_is_not_run(self):
        code, out = self.drive(
            replaced(crm(), ACTIONS, RESET_RULE, RESET_RULE + RESET_UNLOWERED)
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), self.only("SKIP", RESET))
        self.assertIn(
            "not run: event reset_customers: a record that a line builds, in a list or "
            "a set of records that a line writes out or joins, does not lower yet, so "
            "the transition cannot be checked",
            out,
        )
        self.assertIn("not run: the correct case was not run", out)
        self.assertIn("4 of 5 scenarios pass; 11 of 13 lines pass; 2 not run\n", out)


class Faults(Case):
    """An implementation with one fault fails the scenario of the event that holds it,
    and no other."""

    def test_each_fault_fails_its_scenario(self):
        for fault, (scenario, old, new) in FAULTS.items():
            with self.subTest(fault):
                code, out = self.drive(self.app(old, new))
                self.assertEqual(code, 1, out)
                self.assertEqual(self.marks(out), self.only("FAIL", scenario))
                self.assertIn("failed: does not conform: admitted; mismatch at", out)

    def test_a_failed_scenario_names_its_attempt(self):
        code, out = self.drive(self.app(*FAULTS["a move of every customer"][1:]))
        self.assertEqual(code, 1, out)
        self.assertIn(
            f'{SCENARIOS}:30: when move_customer(id: "c1", stage: "proposal") by user',
            out,
        )
        # Its two `never` lines and its two `refused` lines are not run.
        self.assertEqual(out.count("not run: the correct case did not pass"), 4)
        self.assertIn("4 of 5 scenarios pass; 8 of 13 lines pass; 4 not run\n", out)

    def test_a_refusal_of_the_correct_case_fails_it(self):
        code, out = self.drive(
            self.app(MOVES, '    raise Refused("customer_missing")\n')
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            "the implementation refused the attempt with customer_missing", out
        )
        self.assertIn("does not conform: admitted; mismatch at", out)

    def test_a_case_that_the_model_refuses_is_not_a_correct_case(self):
        # The implementation refuses it too, and nothing changes, so the transition
        # conforms; the scenario still states a case that is admitted.
        when = 'when update_customer(id: "c1", input: CustomerFields(ada_king)) by user'
        files = replaced(crm(), SCENARIOS, when, when.replace('"c1"', '"c9"'))
        files = replaced(
            files, SCENARIOS, 'then after.customers["c1"] == ada_king', "then admitted"
        )
        files = replaced(
            files,
            SCENARIOS,
            'then admitted\n    refused customer_missing if id == "missing"\n',
            "then admitted\n",
        )
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", EDIT))
        self.assertIn(
            "the model does not admit the attempt: refused customer_missing", out
        )
        self.assertIn("the implementation refused the attempt with NOT_FOUND", out)
        self.assertNotIn("does not conform", out)


class Refusals(Case):
    """A `refused CODE if CHANGE` line: the model refuses the attempt with CODE, the
    implementation refuses it with the text of CODE, and nothing changes."""

    MISSING = 'refused customer_missing if id == "missing"'
    UPDATE = (
        '    existing(conn, id)\n    conn.execute("delete from customers where id = ?", '
        '(id,))\n    insert(conn, "customers", id, input)\n'
    )
    ACTOR = (
        '            if attempt.get("actor") != "user":\n'
        '                raise Refused("FORBIDDEN")\n'
    )
    CODES = (
        '\n[drive.codes]\ncustomer_missing = "NOT_FOUND"\nnot_permitted = "FORBIDDEN"\n'
    )

    def line(self, text: str, scenario: str) -> str:
        """A `refused` line of a scenario as the output names it."""
        source = crm()[SCENARIOS].split(f'scenario "{scenario}":')
        number = source[0].count("\n") + 1 + source[1].split(text)[0].count("\n")
        return f"      {SCENARIOS}:{number}: {text}\n"

    def test_an_implementation_that_accepts_what_the_model_refuses(self):
        # It edits a customer that does not exist, and so adds one.
        files = self.app(
            self.UPDATE, self.UPDATE.replace("    existing(conn, id)\n", "")
        )
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", EDIT))
        self.assertIn(
            self.line(self.MISSING, EDIT)
            + "          failed: the implementation accepted the attempt; "
            "does not conform: not admitted (refused customer_missing (blocked): ",
            out,
        )
        self.assertIn("4 of 5 scenarios pass; 12 of 13 lines pass\n", out)

    def test_a_refusal_that_changes_the_state(self):
        files = self.app(
            DELETES,
            'if id == "missing":\n        conn.execute("delete from customers")\n'
            "        conn.commit()\n    " + DELETES,
        )
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", DELETE))
        self.assertIn(
            self.line(self.MISSING, DELETE)
            + "          failed: does not conform: not admitted (refused "
            "customer_missing (blocked): ",
            out,
        )
        self.assertNotIn("the implementation", out)

    def test_an_attempt_without_an_actor_that_the_implementation_accepts(self):
        code, out = self.drive(self.app(self.ACTOR, ""))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            self.line("refused not_permitted if missing actor", MOVE)
            + "          failed: the implementation accepted the attempt; ",
            out,
        )

    def test_a_refusal_in_other_words_than_the_code_s(self):
        files = replaced(crm(), TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        marks = {**dict.fromkeys(ALL, "FAIL"), CREATE: "PASS", RESET: "PASS"}
        self.assertEqual(self.marks(out), marks)
        self.assertEqual(
            out.count(
                "failed: the implementation refused the attempt with NOT_FOUND, and "
                "the text of customer_missing is GONE\n"
            ),
            4,
        )
        self.assertIn("2 of 5 scenarios pass; 9 of 13 lines pass\n", out)

    def test_the_text_of_a_code_is_its_name_unless_the_table_gives_another(self):
        files = replaced(crm(), TOML, self.CODES, "")
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        self.assertIn(
            "NOT_FOUND, and the text of customer_missing is customer_missing", out
        )
        self.assertIn("FORBIDDEN, and the text of not_permitted is not_permitted", out)
        self.assertIn("2 of 5 scenarios pass; 8 of 13 lines pass\n", out)
        files = replaced(files, APP, '("NOT_FOUND")', '("customer_missing")')
        files = replaced(files, APP, '("FORBIDDEN")', '("not_permitted")')
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 5 scenarios pass; 13 of 13 lines pass\n", out)

    def test_a_line_whose_code_the_model_does_not_report(self):
        files = replaced(
            crm(),
            SCENARIOS,
            f"    {self.MISSING}\n    refused not_permitted if missing actor\n",
            '    refused not_permitted if id == "missing"\n',
        )
        code, out = self.drive(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            "failed: the model does not refuse the attempt with not_permitted: refused "
            "customer_missing (blocked): ",
            out,
        )
        self.assertIn("NOT_FOUND, and the text of not_permitted is FORBIDDEN", out)
        self.assertNotIn("does not conform", out)


# A model whose event has effects, with an implementation that reports those it performed.
ARCHIVE = {
    "notes.vard": """\
describe Notes

codes:
    not_permitted  blocked
    note_missing   blocked

contract notes
    actors: staff
    default deny: not_permitted
    events: archive

describe Server:
    action notify(id: int)
    action log(entry: text)

entity Note:
    id: int identity
    title: text
    archived: bool

state notes: set[Note]

event archive(id: int) by staff:
    requires:
        exists before.notes[id]  else note_missing
    ensures:
        after.notes[id] == before.notes[id] with (archived: true)
    effects:
        notify(id)
        log("archived")

let first = Note(id: 1, title: "First", archived: false)

scenario "Archiving a note":
    given notes == {first}
    when archive(id: 1) by staff
    then after.notes[1] == first with (archived: true)
    effects notify(1), log("archived")
    refused note_missing if id == 9
""",
    "commands.py": """\
import json
import sqlite3
import sys

given = json.load(sys.stdin)
conn = sqlite3.connect("notes.db")
conn.execute(
    "create table if not exists notes "
    "(id integer primary key, title text not null, archived integer not null)"
)
if sys.argv[1] == "load":
    conn.execute("delete from notes")
    for ident, note in given["state"]["notes"].items():
        row = (int(ident), note["title"], int(note["archived"]))
        conn.execute("insert into notes values (?, ?, ?)", row)
    conn.commit()
else:
    ident = given["attempt"]["args"]["id"]
    done = conn.execute("update notes set archived = 1 where id = ?", (ident,))
    conn.commit()
    if done.rowcount:
        answer = {"response": {}, "effects": [f"notify({ident})", 'log("archived")']}
    else:
        answer = {"refused": "note_missing", "effects": []}
    json.dump(answer, sys.stdout)
""",
    "state.toml": '[states.notes]\nquery = "select id, title, archived from notes"\n',
    "vard.toml": """\
[drive]
map = "state.toml"
load = ["python3", "commands.py", "load"]
send = ["python3", "commands.py", "send"]
sqlite = "notes.db"
""",
}


class Effects(Case):
    """The effects that the answer lists must be those that the model reports for the
    transition, in any order. An answer that lists none is not compared."""

    PERFORMED = """[f"notify({ident})", 'log("archived")']"""
    NAME = "Archiving a note"

    def performing(self, effects: str) -> dict[str, str]:
        return replaced(ARCHIVE, "commands.py", self.PERFORMED, effects)

    def run_notes(self, files: dict[str, str]) -> tuple[int, str]:
        return self.drive(files, "notes.vard")

    def test_the_performed_effects_are_those_of_the_model(self):
        orders = (self.PERFORMED, """['log("archived")', f"notify({ident})"]""")
        for effects in orders:
            with self.subTest(effects):
                code, out = self.run_notes(self.performing(effects))
                self.assertEqual(code, 0, out)
                self.assertIn("1 of 1 scenarios pass; 2 of 2 lines pass\n", out)

    def test_other_effects_fail_the_correct_case(self):
        reported = 'notify(1), log("archived")'
        others = {
            "[]": "none",
            '[f"notify({ident})"]': "notify(1)",
            """['notify(2)', 'log("archived")']""": 'notify(2), log("archived")',
            self.PERFORMED[:-1] + ", 'purge()']": 'notify(1), log("archived"), purge()',
        }
        for effects, performed in others.items():
            with self.subTest(effects):
                code, out = self.run_notes(self.performing(effects))
                self.assertEqual(code, 1, out)
                self.assertEqual(self.marks(out), {self.NAME: "FAIL"})
                self.assertIn(
                    f"failed: does not conform: admitted; the host performed "
                    f"{performed}, and the model reports {reported}\n",
                    out,
                )

    def test_a_text_that_cannot_be_printed_is_not_checked(self):
        # A JSON escape of an unpaired surrogate is valid JSON, and no UTF-8 text.
        answers = {
            self.PERFORMED: ("[chr(0xD800)]", "effects[0]"),
            '{"response": {}, "effects"': (
                '{"refused": chr(0xD800), "effects"',
                "refused",
            ),
        }
        for old, (new, place) in answers.items():
            with self.subTest(place):
                code, out = self.run_notes(replaced(ARCHIVE, "commands.py", old, new))
                self.assertEqual(code, 2, out)
                self.assertEqual(self.marks(out), {self.NAME: "ERROR"})
                self.assertIn(
                    f"not checked: {place} holds an unpaired surrogate, which UTF-8 "
                    "cannot encode, in the answer of the send command\n",
                    out,
                )

    def test_an_answer_without_effects_is_not_compared(self):
        files = self.performing("[]")
        files = replaced(
            files, "commands.py", '{"response": {}, "effects": []}', '{"response": {}}'
        )
        code, out = self.run_notes(files)
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 2 of 2 lines pass\n", out)

    def test_an_effect_of_a_refused_attempt_fails_its_line(self):
        files = replaced(
            ARCHIVE,
            "commands.py",
            '{"refused": "note_missing", "effects": []}',
            """{"refused": "note_missing", "effects": ['log("refused")']}""",
        )
        code, out = self.run_notes(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), {self.NAME: "FAIL"})
        self.assertIn(
            "refused note_missing if id == 9\n          failed: does not conform", out
        )
        self.assertIn(
            'the host performed log("refused"), and the model reports none\n', out
        )
        self.assertIn("0 of 1 scenarios pass; 1 of 2 lines pass\n", out)


class Controls(Case):
    """A `never` line: its change, made to the state that the implementation left and
    loaded, must reach the check through the map, and the check must report a
    mismatch."""

    CLOSED = 'never after.customers["c2"].stage == "closed"'

    def test_a_map_that_does_not_read_the_change(self):
        files = replaced(
            crm(),
            MAP,
            "phone, stage from",
            "phone, case when stage = 'closed' then 'demo' else stage end as stage from",
        )
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), self.only("ERROR", MOVE))
        self.assertIn(
            f"{self.CLOSED}\n          not checked: the state read after the load is "
            "not this line's: customers[c2].stage differs\n",
            out,
        )
        self.assertIn(
            "4 of 5 scenarios pass; 12 of 13 lines pass; 1 not checked\n", out
        )

    def test_a_load_that_refuses_the_changed_state(self):
        # The change reaches the load command, which here stands for a database that
        # does not hold such a state.
        refusing = LOAD.replace(
            "            insert",
            '            if fields["stage"] == "closed":\n'
            '                sys.exit("no closed customer")\n            insert',
        )
        code, out = self.drive(self.app(LOAD, refusing))
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), self.only("ERROR", MOVE))
        self.assertIn(
            f"{self.CLOSED}\n          not checked: the load command exited with 1: "
            "no closed customer\n",
            out,
        )

    def test_a_change_that_the_model_allows(self):
        # The line states the correct result itself, so the changed state conforms.
        allowed = 'never after.customers["c1"].stage == "proposal"'
        code, out = self.drive(replaced(crm(), SCENARIOS, self.CLOSED, allowed))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            f"{allowed}\n          failed: this result gives conforms, not a mismatch\n",
            out,
        )

    def test_a_change_to_a_record_whose_identity_the_implementation_chose(self):
        # The scenario names the new customer `c3`, and the implementation another
        # way. Writing the whole record under `c3` would add a second customer, and
        # the line would be a mismatch for that reason, not for the one it states.
        named = '    then new_id == "c3"\n'
        lines = (
            'never after.customers["c3"].name == "Someone"',
            'never after.customers["c3"] == alan with (name: "Someone")',
            'never missing after.customers["c3"]',
            'never after.CrmData.customers["c3"] == alan with (name: "Someone")',
        )
        for line in lines:
            with self.subTest(line):
                files = replaced(crm(), SCENARIOS, named, f"{named}    {line}\n")
                code, out = self.drive(files)
                self.assertEqual(code, 2, out)
                self.assertEqual(self.marks(out), self.only("ERROR", CREATE))
                self.assertIn(
                    f"{line}\n          not checked: this line's change cannot be "
                    "made to the state after the event: customers holds no record c3\n",
                    out,
                )

    def test_a_change_that_adds_a_record_or_states_the_whole_state(self):
        # Neither names a record of the correct result, so each applies to the state
        # that the implementation left.
        named = '    then new_id == "c3"\n'
        added = (
            '    never after.customers["c9"] == alan with (id: "c9")\n'
            "    never after.customers == {ada}\n"
        )
        files = replaced(crm(), SCENARIOS, named, named + added)
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 5 scenarios pass; 15 of 15 lines pass\n", out)

    def test_the_then_lines_and_an_effects_line_are_not_counted(self):
        files = replaced(
            crm(),
            SCENARIOS,
            "    then after.customers == {grace}\n",
            "    then after.customers == {grace}\n    effects none\n",
        )
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 5 scenarios pass; 13 of 13 lines pass\n", out)


class KnownFailures(Case):
    """`[drive.failing]` holds a line that the implementation is known to fail: the
    line still runs, and its mark changes only what its result means."""

    MOVING = f'      {SCENARIOS}:30: when move_customer(id: "c1", stage: "proposal") by user\n'
    GONE = "the text of customer_missing is GONE"

    def test_a_line_that_fails_as_marked_passes_the_run(self):
        files = self.app(*FAULTS["a move of every customer"][1:])
        code, out = self.drive(failing(files, mark(MOVE, "ROAD-06")))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), self.only("KNOWN", MOVE))
        self.assertIn(
            self.MOVING + "          known to fail: ROAD-06; does not conform: "
            "admitted; mismatch at",
            out,
        )
        # The lines that are not run do not change the exit code.
        self.assertEqual(out.count("not run: the correct case did not pass"), 4)
        self.assertIn(
            "4 of 5 scenarios pass; 8 of 13 lines pass; 1 known to fail; 4 not run\n",
            out,
        )

    def test_a_marked_line_that_passes_fails_the_run(self):
        code, out = self.drive(failing(crm(), mark(MOVE, "ROAD-06")))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            self.MOVING + "          passed unexpectedly: [[drive.failing]] gives it "
            "as known to fail, for ROAD-06; remove the mark\n",
            out,
        )
        self.assertIn(
            "4 of 5 scenarios pass; 12 of 13 lines pass; 1 passed unexpectedly\n", out
        )

    def test_a_mark_hides_no_other_line(self):
        # The four `refused customer_missing` lines fail, at lines 19, 25, 26, and 34.
        files = replaced(crm(), TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(failing(files, mark(DELETE, "ROAD-1", MISSING)))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out)[DELETE], "FAIL")
        self.assertIn("known to fail: ROAD-1; the implementation refused", out)
        self.assertEqual(out.count("failed: the implementation refused"), 3)
        marks = [mark(DELETE, "ROAD-1", line) for line in (MISSING, EMPTIED)]
        code, out = self.drive(failing(files, *marks))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out)[DELETE], "KNOWN")
        self.assertEqual(out.count(self.GONE), 4)
        marks = [
            mark(EDIT, "ROAD-1", MISSING),
            mark(DELETE, "ROAD-1", MISSING),
            mark(DELETE, "ROAD-1", EMPTIED),
            mark(MOVE, "ROAD-1", MISSING),
        ]
        code, out = self.drive(failing(files, *marks))
        self.assertEqual(code, 0, out)
        known = {EDIT: "KNOWN", DELETE: "KNOWN", MOVE: "KNOWN"}
        self.assertEqual(self.marks(out), {**dict.fromkeys(ALL, "PASS"), **known})
        self.assertIn(
            "2 of 5 scenarios pass; 9 of 13 lines pass; 4 known to fail\n", out
        )

    def test_a_line_that_could_not_be_checked_keeps_its_status(self):
        files = self.app(
            '    return {"new_id": new_id}\n', '    return {"new_id": 5}\n'
        )
        code, out = self.drive(failing(files, mark(CREATE, "ROAD-1")))
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), self.only("ERROR", CREATE))
        self.assertIn("          not checked: ", out)
        self.assertNotIn("ROAD-1", out)

    def test_a_line_that_is_not_run_keeps_its_status(self):
        files = replaced(crm(), ACTIONS, RESET_RULE, RESET_RULE + RESET_UNLOWERED)
        code, out = self.drive(failing(files, mark(RESET, "ROAD-1")))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), self.only("SKIP", RESET))
        self.assertIn("4 of 5 scenarios pass; 11 of 13 lines pass; 2 not run\n", out)

    def test_a_line_added_above_a_marked_line_leaves_the_mark_on_its_line(self):
        files = self.app(*FAULTS["a move of every customer"][1:])
        files = replaced(files, SCENARIOS, "\nlet ada =", "\n# A note.\nlet ada =")
        marks = [mark(MOVE, "ROAD-06"), mark(DELETE, "ROAD-1", EMPTIED)]
        files = replaced(files, TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(failing(files, *marks))
        self.assertIn(
            f'      {SCENARIOS}:31: when move_customer(id: "c1", stage: "proposal") '
            "by user\n          known to fail: ROAD-06; ",
            out,
        )
        self.assertIn(
            f"      {SCENARIOS}:27: {EMPTIED}\n          known to fail: ROAD-1; ", out
        )
        # The marks hold only their lines: the other `refused` lines still fail.
        self.assertEqual((code, self.marks(out)[DELETE]), (1, "FAIL"))

    def test_a_mark_that_names_two_lines_stops_the_run_and_holds_no_failure(self):
        files = replaced(crm(), SCENARIOS, EMPTIED, MISSING)
        files = replaced(files, TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(failing(files, mark(DELETE, "ROAD-1", MISSING)))
        self.assertEqual(code, 2, out)
        self.assertIn(
            f"{SCENARIOS}\n   vard.toml:1: [[drive.failing]] marks the line {MISSING!r} "
            f'of the scenario "{DELETE}" of {SCENARIOS}, and that scenario has 2 such '
            "lines, at 25, 26\n",
            out,
        )
        self.assertEqual(self.marks(out), {})
        self.assertNotIn("known to fail", out)

    def test_a_line_is_compared_as_written_without_its_indentation(self):
        files = replaced(crm(), SCENARIOS, f"    {EMPTIED}\n", f"    {EMPTIED}  \n")
        files = replaced(files, TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(failing(files, mark(DELETE, "ROAD-1", f"{EMPTIED}  ")))
        self.assertIn(
            f"{SCENARIOS}:26: {EMPTIED}\n          known to fail: ROAD-1; ", out
        )
        self.assertEqual(code, 1, out)
        # The same text without its trailing spaces names no line.
        code, out = self.drive(failing(files, mark(DELETE, "ROAD-1", EMPTIED)))
        self.assertEqual(code, 2, out)
        self.assertIn("and no refused or never line of that scenario reads so", out)
        # A tab of indentation is indentation too.
        files = replaced(crm(), SCENARIOS, f"    {EMPTIED}\n", f"\t{EMPTIED}\n")
        files = replaced(files, TOML, '= "NOT_FOUND"', '= "GONE"')
        code, out = self.drive(failing(files, mark(DELETE, "ROAD-1", EMPTIED)))
        self.assertIn(
            f"{SCENARIOS}:26: {EMPTIED}\n          known to fail: ROAD-1; ", out
        )
        self.assertEqual(code, 1, out)

    def test_a_mark_names_one_line_of_a_scenario_of_an_event(self):
        why = [
            (
                mark("No such scenario", "ROAD-1"),
                (
                    f'the scenario "No such scenario" of {SCENARIOS}, which is no '
                    "scenario of an event of that file"
                ),
            ),
            (
                mark(CREATE, "ROAD-1", 'then after.customers["c3"] == alan'),
                (
                    f"the line 'then after.customers[\"c3\"] == alan' of the scenario "
                    f'"{CREATE}" of {SCENARIOS}, and no refused or never line of that '
                    "scenario reads so"
                ),
            ),
            # Compared as written: the indentation of the line is not part of it.
            (
                mark(EDIT, "ROAD-1", f"    {MISSING}"),
                (
                    f"the line '    {MISSING}' of the scenario \"{EDIT}\" of "
                    f"{SCENARIOS}, and no refused or never line of that scenario reads so"
                ),
            ),
        ]
        for marked, then in why:
            for args in ((), (SCENARIOS,)):
                with self.subTest(then, args=args):
                    code, out = self.drive(failing(crm(), marked), *args)
                    self.assertEqual(code, 2, out)
                    self.assertIn(
                        f"{SCENARIOS}\n   vard.toml:1: [[drive.failing]] marks {then}\n",
                        out,
                    )
                    self.assertEqual(self.marks(out), {})
        for file in ("specs/missing.vard", ACTIONS):
            with self.subTest(file):
                files = failing(crm(), mark(MOVE, "ROAD-1", file=file))
                code, out = self.drive(files)
                self.assertEqual(code, 2, out)
                self.assertIn(
                    f'{file}\n   vard.toml:1: [[drive.failing]] marks the scenario "{MOVE}" '
                    f"of {file}, and that file is no listed file with a scenario of an "
                    "event or a journey with a check\n",
                    out,
                )
                # A run of one file holds the marks of that file only.
                code, out = self.drive(files, SCENARIOS)
                self.assertEqual(code, 0, out)

    def test_the_scenarios_of_the_model_ignore_the_marks(self):
        files = failing(crm(), mark(MOVE, "ROAD-06"))
        code, out, err = self.run_in(files, ".", "scenarios", SCENARIOS)
        self.assertEqual((code, err), (0, ""), out)


class Records(unittest.TestCase):
    """The records of a snapshot's table, by their keys."""

    SEATS = """\
describe Seats

entity Seat:
    row: int identity
    number: int identity
    taken: bool

entity Guest:
    id: int identity
    name: text

state seats: set[Seat]
state guests: set[Guest]
"""

    def test_a_table_and_its_records_are_one_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "seats.vard").write_text(self.SEATS)
            schema = Schema(application.load(str(Path(tmp, "seats.vard"))))
        tables = {
            "seats": [{"row": 1, "number": 2, "taken": False}],
            "guests": {"7": {"name": "Ada"}},
        }
        world = {
            name: table_records(schema.c, tables[name], list(info.keys))
            for name, info in schema.states.items()
        }
        self.assertEqual(list(world["seats"]), [("1", "2")])
        self.assertEqual(world["guests"], {"7": {"id": "7", "name": "Ada"}})
        self.assertEqual(state_tables(schema, world), tables)


class NotChecked(Case):
    """A case that could not be checked never passes, and the run exits 2."""

    def unchecked(self, files: dict[str, str], why: str, marks: dict | None = None):
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), marks or dict.fromkeys(ALL, "ERROR"))
        self.assertIn(f"not checked: {why}", out)
        return out

    def test_a_load_that_drops_a_record(self):
        files = self.app(
            LOAD,
            LOAD.replace(
                "            insert",
                '            if ident != "c2":\n    ' + " " * 12 + "insert",
            ),
        )
        out = self.unchecked(
            files,
            "the state read after the load is not the scenario's: customers lacks c2",
        )
        self.assertIn(
            "0 of 5 scenarios pass; 0 of 13 lines pass; 5 not checked; 8 not run\n", out
        )

    def test_a_load_that_changes_a_field(self):
        files = self.app(
            LOAD, LOAD.replace("ident, fields)", 'ident, {**fields, "phone": "?"})')
        )
        self.unchecked(
            files,
            "the state read after the load is not the scenario's: customers[c1].phone differs",
        )

    def test_a_load_that_adds_a_record(self):
        extra = '        insert(conn, "customers", "zz", dict.fromkeys(FIELDS, "prospect"))\n'
        self.unchecked(
            self.app(LOAD, LOAD + extra),
            "the state read after the load is not the scenario's: customers holds zz, "
            "which was not loaded",
        )

    def test_a_load_command_that_fails(self):
        files = self.app("        load(given)\n", '        sys.exit("no database")\n')
        self.unchecked(files, "the load command exited with 1: no database")

    def test_a_command_that_does_not_start(self):
        files = replaced(
            crm(),
            TOML,
            'load = ["python3", "drive/crm.py", "load"]',
            'load = ["no-such-program-of-vard"]',
        )
        self.unchecked(files, "the load command did not run: ")

    def test_a_send_command_that_fails(self):
        files = self.app(ANSWER, '        sys.exit("no server")\n')
        self.unchecked(files, "the send command exited with 1: no server")

    def test_an_answer_that_is_not_the_answer(self):
        answers = {
            'print("done")': "the answer of the send command is not JSON",
            'print("[]")': "the answer of the send command is one JSON object",
            'json.dump({**send(given), "refused": "no"}, sys.stdout)': "the answer of "
            "the send command holds exactly one of `response` and `refused`",
            'json.dump({"host": {}}, sys.stdout)': "the answer of the send command "
            "holds exactly one of `response` and `refused`",
            'json.dump({**send(given), "status": 200}, sys.stdout)': "the answer of the "
            "send command has no status",
            'json.dump({**send(given), "effects": "none"}, sys.stdout)': "`effects` of "
            "the answer of the send command lists the calls",
            'json.dump({**send(given), "effects": [1]}, sys.stdout)': "`effects` of the "
            "answer of the send command lists the calls",
            'json.dump({"refused": 404}, sys.stdout)': "`refused` of the answer of the "
            "send command is a text",
            'json.dump({"response": []}, sys.stdout)': "`response` of the answer of the "
            "send command is a table",
            'json.dump({**send(given), "host": []}, sys.stdout)': "`host` of the answer "
            "of the send command is a table",
        }
        for printed, why in answers.items():
            with self.subTest(printed):
                self.unchecked(self.app(ANSWER, f"        {printed}\n"), why)

    def test_a_response_that_the_model_cannot_read(self):
        files = self.app(
            '    return {"new_id": new_id}\n', '    return {"new_id": 5}\n'
        )
        self.unchecked(files, "response.new_id", self.only("ERROR", CREATE))

    def test_a_crash_of_the_run_is_not_a_difference(self):
        with mock.patch("vard.app_evaluator.verify", side_effect=RuntimeError("boom")):
            self.unchecked(crm(), "RuntimeError: boom")

    def test_a_crash_before_the_cases_is_not_a_difference(self):
        with mock.patch(
            "vard.drive.project_check.read_model", side_effect=RuntimeError("boom")
        ):
            for args in ((), (SCENARIOS,)):
                with self.subTest(args):
                    code, out, err = self.run_in(crm(), ".", "drive", *args)
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(err, "vard: could not check: RuntimeError: boom\n")

    def test_a_case_not_checked_outweighs_a_case_that_fails(self):
        files = self.app(
            '    return {"new_id": new_id}\n', '    return {"new_id": 5}\n'
        )
        files = replaced(
            files,
            APP,
            MOVES,
            '    conn.execute("update customers set stage = ?", (stage,))\n',
        )
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), {**self.only("ERROR", CREATE), MOVE: "FAIL"})
        self.assertIn(
            "3 of 5 scenarios pass; 7 of 13 lines pass; 1 not checked; 4 not run\n", out
        )

    def problem(self, files: dict[str, str], why: str, *args: str) -> None:
        code, out = self.drive(files, *args)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), {})
        self.assertIn(why, out)
        self.assertIn("0 of 0 scenarios pass", out)

    def test_a_project_without_drive(self):
        files = crm()
        files[TOML] = files[TOML].split("[drive]")[0]
        self.problem(files, f"{SCENARIOS}:1: no [drive] in vard.toml")

    def test_a_map_without_the_state(self):
        files = {**crm(), MAP: ""}
        self.problem(files, "states.customers must give the state's query")

    def test_a_map_may_name_a_state_of_another_file(self):
        files = crm()
        files[MAP] += '\n[states.orders]\nquery = "select 1"\n'
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)

    def test_a_file_without_a_scenario_of_an_event(self):
        for file in (ACTIONS, "specs/ui_scenarios.vard"):
            with self.subTest(file):
                self.problem(
                    crm(),
                    f"{file}:1: this file holds no scenario of an event and no "
                    "journey with a check",
                    file,
                )

    def test_a_project_without_a_scenario_of_an_event_or_a_journey_with_a_check(self):
        files = crm()
        del files[SCENARIOS]
        # The first journey of the project has no check, and the others go.
        files[JOURNEYS] = files[JOURNEYS].split("\nlet ada = ")[0]
        self.assertIn("\njourney ", files[JOURNEYS])
        self.problem(
            files,
            "no listed file holds a scenario of an event or a journey with a check",
        )

    def test_a_model_that_does_not_check(self):
        when = 'when delete_customer(id: "c1") by user'
        files = replaced(crm(), SCENARIOS, when, when.replace("user", "nobody"))
        self.problem(
            files, f"{SCENARIOS}:23: nobody is not a declared actor", SCENARIOS
        )

    def test_a_file_that_is_not_a_model(self):
        code, out = self.drive(crm(), TOML)
        self.assertEqual((code, out), (2, "vard: vard.toml is not a .vard file\n"))


class HostValues(Case):
    """The send command may state the host values that the implementation had."""

    BUILT_IN = (
        '        insert(conn, "seed", "s1", dict(zip(FIELDS, ("Sam", "Seed Co", '
        '"sam@example.com", "", "demo"))))\n'
    )
    REPORT = """\
            answer = {"response": EVENTS[attempt["event"]](conn, **attempt["args"])}
            rows = conn.execute(f"select {COLUMNS} from seed")
            seed = {row[0]: dict(zip(FIELDS, row[1:])) for row in rows}
            return {**answer, "host": {"seed_customers": seed}}
"""

    def test_a_seed_that_the_implementation_chooses_fails_the_scenario_s_seed(self):
        code, out = self.drive(self.app(SEED, self.BUILT_IN))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", RESET))

    def test_a_reported_host_value_replaces_the_scenario_s(self):
        files = replaced(self.app(SEED, self.BUILT_IN), APP, PERFORM, self.REPORT)
        code, out = self.drive(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), dict.fromkeys(ALL, "PASS"))

    def test_a_reported_host_value_is_checked_as_a_snapshot_s(self):
        report = self.REPORT.replace('"seed_customers": seed', '"seed": seed')
        files = replaced(self.app(SEED, self.BUILT_IN), APP, PERFORM, report)
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertIn("not checked: host has no seed", out)


# A function `f` that the event reads, and another `f` in a description that the
# scenarios' file imports.
SAME_NAME = {
    "events.vard": """\
describe Events

codes:
    not_permitted  blocked
    unchecked      blocked

contract events
    actors: user
    default deny: not_permitted
    events: ping

describe Checks:
    host f(x: int): bool

event ping() by user:
    requires:
        f(1)  else unchecked
""",
    "other.vard": "describe OtherFile\n\ndescribe Other:\n    host f(x: text): bool\n",
    "scenarios.vard": """\
from "events.vard" import ping, f
from "other.vard" import Other

describe PingScenarios

scenario "A ping is admitted":
    given f(1) == false
    when ping() by user
    then admitted
""",
    "state.toml": "",
    "vard.toml": """\
[drive]
map = "state.toml"
load = ["python3", "-c", "import sys; sys.stdin.read(); open('state.db', 'a').close()"]
send = ["python3", "-c", "import sys; sys.stdin.read(); print('{\\"response\\": {}, \\"host\\": {\\"f\\": [[1, true]]}}')"]
sqlite = "state.db"
""",
}
UNLOWERED = """
enum Choice:
    any
    one_of:
        names: set[text]

describe Unused:
    host unrelated(x: Choice): bool
"""


class HostDeclarations(Case):
    """The parameters of a reported host function are those of the declaration that
    the event reads, and no other declaration is resolved."""

    def test_a_function_of_the_same_name_in_another_description(self):
        # The scenario states `f(1) == false`, which refuses the ping. The answer
        # reports `f(1) == true`, and the row replaces the scenario's.
        code, out = self.drive(SAME_NAME, "scenarios.vard")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), {"A ping is admitted": "PASS"})

    def test_a_scenario_that_states_the_function_of_the_other_description(self):
        # A snapshot knows both functions as `f`, so `vard check` refuses a run of the
        # scenarios that reads both.
        files = dict(SAME_NAME)
        files["scenarios.vard"] = (
            files["scenarios.vard"]
            .replace("given f(1) == false", 'given Other.f("a") == false')
            .replace("import ping, f", "import ping")
        )
        code, out = self.drive(files, "scenarios.vard")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), {})
        self.assertIn(
            "other.vard:4: a host function named f is also declared in events.vard",
            out,
        )

    def test_an_unused_host_function_whose_parameter_does_not_lower(self):
        files = crm()
        files[ACTIONS] += UNLOWERED
        report = replaced(
            replaced(files, APP, SEED, HostValues.BUILT_IN),
            APP,
            PERFORM,
            HostValues.REPORT,
        )
        for name, project_files in (("as written", files), ("reporting", report)):
            with self.subTest(name):
                code, out = self.drive(project_files)
                self.assertEqual(code, 0, out)
                self.assertEqual(self.marks(out), dict.fromkeys(ALL, "PASS"))


RATES = """\
describe Rates

codes:
    not_permitted  blocked
    unlisted       blocked

contract rates
    actors: user
    default deny: not_permitted
    events: quote

describe Host:
    host listed(rate: decimal(5, 2), at: timestamp): bool
    host now: timestamp

event quote(rate: decimal(5, 2)) by user:
    requires:
        listed(rate, now)  else unlisted
"""


class Merged(unittest.TestCase):
    """A reported value replaces the scenario's by its name, and a row of a host
    function that the event reads by its arguments."""

    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(ROOT / "examples/shop/actions.vard")))
        # delete_product reads has_reviews.
        program = asked.event(Prepared(cls.schema), "delete_product", True)
        cls.reads = program.hosts

    def merged(self, stated: dict, reported: dict) -> dict:
        return drive.merged(self.schema, self.reads, stated, reported)

    def test_the_event_reads_the_function_of_these_tests(self):
        self.assertIn("has_reviews", self.reads)

    def test_a_value_is_replaced_by_its_name(self):
        stated = {"now": "2026-11-05T10:00:00Z", "seed_products": {}}
        found = self.merged(stated, {"now": "2026-11-06T10:00:00Z"})
        self.assertEqual(found, {"now": "2026-11-06T10:00:00Z", "seed_products": {}})
        self.assertEqual(stated["now"], "2026-11-05T10:00:00Z")

    def test_a_value_that_the_scenario_does_not_state_is_added(self):
        self.assertEqual(self.merged({}, {"now": "x"}), {"now": "x"})

    def test_a_row_of_a_function_is_replaced_by_its_arguments(self):
        stated = {"has_reviews": [[1, False], [2, False]]}
        found = self.merged(stated, {"has_reviews": [[2, True], [3, True]]})
        self.assertEqual(found, {"has_reviews": [[1, False], [2, True], [3, True]]})

    def test_a_function_that_the_scenario_does_not_state_is_added(self):
        found = self.merged({}, {"has_reviews": [[1, True]]})
        self.assertEqual(found, {"has_reviews": [[1, True]]})

    def test_a_function_that_the_event_does_not_read_is_replaced_whole(self):
        # No declaration is resolved for it: nothing reads its rows.
        stated = {"has_reviews": [[1, False]], "unread": [["a", 1]]}
        found = drive.merged(self.schema, {}, stated, {"has_reviews": [[2, True]]})
        self.assertEqual(found, {"has_reviews": [[2, True]], "unread": [["a", 1]]})

    def test_two_spellings_of_one_argument_are_one_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "rates.vard").write_text(RATES)
            schema = Schema(application.load(str(Path(tmp, "rates.vard"))))
            reads = asked.event(Prepared(schema), "quote", True).hosts
        nine = "2026-11-01T09:00:00Z"
        stated = {"listed": [["1", nine, False], ["2.5", nine, False]]}
        again = ["1.00", "2026-11-01T18:00:00+09:00", True]
        self.assertEqual(
            drive.merged(schema, reads, stated, {"listed": [again]}),
            {"listed": [["2.5", nine, False], again]},
        )

    def test_a_malformed_row_is_left_to_the_check_of_the_snapshot(self):
        stated = {"has_reviews": [[1, False]]}
        found = self.merged(stated, {"has_reviews": [[1], "no"]})
        self.assertEqual(found, {"has_reviews": [[1, False], [1], "no"]})
        with self.assertRaisesRegex(
            SnapshotError, r"host\.has_reviews\[0\] of the answer"
        ):
            self.merged(stated, {"has_reviews": [["x", True]]})


class Difference(unittest.TestCase):
    """Two states are compared as the model's values, not as their spellings."""

    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(ROOT / "examples/shop/actions.vard")))

    def differs(self, **changed: object) -> str | None:
        stated = {"products": {"7": PRODUCT}, "orders": {}}
        read = {"products": {"7": {**PRODUCT, **changed}}, "orders": {}}
        return drive.difference(self.schema, stated, read)

    def test_a_state_equals_itself(self):
        self.assertIsNone(self.differs())

    def test_two_spellings_of_one_value_are_equal(self):
        self.assertIsNone(self.differs(created_at="2026-09-01T18:00:00+09:00"))
        self.assertIsNone(self.differs(price="20"))

    def test_a_timestamp_is_exact_to_the_microsecond(self):
        # docs/cli.md, "Application snapshots": the digits of a second's fraction
        # after the sixth are dropped.
        self.assertIsNone(self.differs(created_at="2026-09-01T09:00:00.0000009Z"))
        self.assertEqual(
            self.differs(created_at="2026-09-01T09:00:00.000001Z"),
            "products[7].created_at differs",
        )

    def test_another_value_differs_at_its_field(self):
        self.assertEqual(
            self.differs(created_at="2026-09-01T09:00:01Z"),
            "products[7].created_at differs",
        )
        self.assertEqual(self.differs(price="20.01"), "products[7].price differs")
        self.assertEqual(
            self.differs(categories=["books"]), "products[7].categories differs"
        )

    def test_an_optional_field_that_one_state_lacks_differs(self):
        self.assertEqual(self.differs(note="Bright"), "products[7].note differs")

    def test_a_record_that_one_state_lacks_differs(self):
        one = {"products": {"7": PRODUCT}, "orders": {}}
        none = {"products": {}, "orders": {}}
        self.assertEqual(drive.difference(self.schema, one, none), "products lacks 7")
        self.assertEqual(
            drive.difference(self.schema, none, one),
            "products holds 7, which was not loaded",
        )


# A mark of the `when` line of the scenario S of a.vard.
ONE = 'file = "a.vard", scenario = "S", reason = "R"'
SHAPE = (
    "each [[drive.failing]] marks a line that the implementation is known to fail, "
    "with file, scenario, reason, and, for a refused or never line, line"
)


class DriveTable(unittest.TestCase):
    """`[drive]` of vard.toml."""

    def read(self, table: str) -> tuple[str, settings.Drive | None]:
        """The folder of a project with this `vard.toml`, and its settings."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "vard.toml").write_text(table)
            Path(tmp, "a.vard").write_text("describe A\n")
            found = project.find_project(str(Path(tmp, "a.vard")))
            assert found.folder is not None
            return found.folder, settings.drive(found)

    def found(self, table: str) -> settings.Drive | None:
        return self.read(table)[1]

    def test_the_paths_are_relative_to_the_folder_of_the_file(self):
        folder, found = self.read(
            '[drive]\nmap = "maps/state.toml"\nload = ["a", "b"]\nsend = ["c"]\n'
            'sqlite = "run/app.db"\n'
        )
        assert found is not None
        self.assertEqual(found.folder, folder)
        self.assertEqual(found.map, str(Path(folder, "maps/state.toml")))
        self.assertEqual(found.sqlite, str(Path(folder, "run/app.db")))
        self.assertEqual((found.load, found.send), (("a", "b"), ("c",)))
        self.assertEqual(found.codes, {})
        self.assertIsNone(found.perform)

    def test_the_perform_command_is_a_third_command(self):
        found = self.found(
            '[drive]\nmap = "m.toml"\nload = ["a"]\nsend = ["b"]\n'
            'perform = ["node", "perform.mjs"]\n'
        )
        assert found is not None
        self.assertEqual(found.perform, ("node", "perform.mjs"))

    def test_the_codes_table_gives_the_text_of_a_code(self):
        found = self.found(
            '[drive]\nmap = "m.toml"\nload = ["a"]\nsend = ["b"]\n\n'
            '[drive.codes]\ncustomer_missing = "NOT_FOUND"\n'
        )
        assert found is not None
        self.assertEqual(found.codes, {"customer_missing": "NOT_FOUND"})

    def test_each_failing_table_marks_a_line(self):
        folder, found = self.read(
            '[drive]\nmap = "m.toml"\nload = ["a"]\nsend = ["b"]\n\n'
            '[[drive.failing]]\nfile = "specs/a.vard"\nscenario = "Moving"\n'
            'reason = "ROAD-06"\n\n'
            '[[drive.failing]]\nfile = "specs/a.vard"\nscenario = "Moving"\n'
            'line = \'refused gone if id == "x"\'\nreason = "ROAD-07"\n'
        )
        assert found is not None
        file = str(Path(folder, "specs/a.vard"))
        self.assertEqual(
            found.failing,
            (
                settings.Mark(file, "Moving", None, "ROAD-06"),
                settings.Mark(file, "Moving", 'refused gone if id == "x"', "ROAD-07"),
            ),
        )

    def test_a_project_may_have_none_and_may_read_postgres(self):
        self.assertIsNone(self.found(""))
        found = self.found('[drive]\nmap = "m.toml"\nload = ["a"]\nsend = ["b"]\n')
        assert found is not None
        self.assertIsNone(found.sqlite)

    def test_a_malformed_table_is_an_error(self):
        good = {"map": '"m.toml"', "load": '["a"]', "send": '["b"]'}
        wrong = {
            (
                "map of [drive] is the path of the state map, or read is a command "
                "that prints the state"
            ): {"map": "1"},
            "[drive] reads the state by map or by read, not both": {"read": '["r"]'},
            "load of [drive] is a command: a program and its arguments": {"load": "[]"},
            "send of [drive] is a command: a program and its arguments": {
                "send": '"node send.mjs"'
            },
            "perform of [drive] is a command: a program and its arguments": {
                "perform": "[]"
            },
            "sqlite of [drive] is the path of a database file": {"sqlite": "true"},
            "[drive] has no key db": {"db": '"host=x"'},
            "[drive.codes] gives the implementation's text for a code": {
                "codes": "{ customer_missing = 404 }"
            },
            "[[drive.failing]] has no key at": {
                "failing": '[{ file = "a.vard", scenario = "S", reason = "R", at = 2 }]'
            },
            "mark 1 of [[drive.failing]] has no file": {
                "failing": '[{ scenario = "S", reason = "R" }]'
            },
            "mark 2 of [[drive.failing]] has no scenario": {
                "failing": f'[{{ {ONE} }}, {{ file = "a.vard", reason = "R" }}]'
            },
            "mark 1 of [[drive.failing]] has no reason": {
                "failing": '[{ file = "a.vard", scenario = "S" }]'
            },
            "reason of mark 1 of [[drive.failing]] is a text that is not empty": {
                "failing": '[{ file = "a.vard", scenario = "S", reason = " " }]'
            },
            "line of mark 1 of [[drive.failing]] is a text that is not empty": {
                "failing": f"[{{ {ONE}, line = 3 }}]"
            },
            "mark 2 of [[drive.failing]] names a marked line again": {
                "failing": f'[{{ {ONE} }}, {{ file = "./a.vard", scenario = "S", '
                'reason = "T" }]'
            },
        }
        # What is no list of tables, such as a table of places.
        shapes = ('"a.vard:2"', '{ "a.vard:2" = "R" }', '["a.vard:2"]')
        cases = [*wrong.items(), *((SHAPE, {"failing": value}) for value in shapes)]
        for message, change in cases:
            with self.subTest(message, change=change):
                table = "".join(f"{k} = {v}\n" for k, v in {**good, **change}.items())
                with self.assertRaises(CompileError) as raised:
                    self.found(f"[drive]\n{table}")
                self.assertEqual(raised.exception.message, message)
        for missing in good:
            with self.subTest(missing=missing):
                table = "".join(f"{k} = {v}\n" for k, v in good.items() if k != missing)
                with self.assertRaises(CompileError):
                    self.found(f"[drive]\n{table}")

    def test_the_read_command_reads_the_state_in_place_of_the_map(self):
        found = self.found('[drive]\nread = ["r", "x"]\nload = ["a"]\nsend = ["b"]\n')
        assert found is not None
        self.assertEqual(found.read, ("r", "x"))
        self.assertIsNone(found.map)
        with self.assertRaises(CompileError) as raised:
            self.found(
                '[drive]\nread = ["r"]\nload = ["a"]\nsend = ["b"]\nsqlite = "a.db"\n'
            )
        self.assertEqual(
            raised.exception.message, "sqlite of [drive] is the database that map reads"
        )
        with self.assertRaises(CompileError) as raised:
            self.found('[drive]\nread = []\nload = ["a"]\nsend = ["b"]\n')
        self.assertEqual(
            raised.exception.message,
            "read of [drive] is a command: a program and its arguments",
        )


# The project reads its state with its own command, in place of the map and its file.
BY_COMMAND = (
    'map = "drive/state.toml"\n',
    'read = ["python3", "drive/crm.py", "read"]\n',
)
NO_FILE = ('sqlite = "drive/crm.db"\n', "")
READ = "    customers = {ident: dict(zip(FIELDS, values)) for ident, *values in rows}\n"


class ReadCommand(Case):
    def by_command(self, *app: tuple[str, str]) -> dict[str, str]:
        files = replaced(replaced(crm(), TOML, *BY_COMMAND), TOML, *NO_FILE)
        for old, new in app:
            files = replaced(files, APP, old, new)
        return files

    def test_the_scenarios_pass_on_the_state_that_the_command_prints(self):
        code, out = self.drive(self.by_command())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), dict.fromkeys(ALL, "PASS"))

    def test_a_fault_of_the_implementation_still_fails_its_scenario(self):
        _, old, new = FAULTS["a move of every customer"]
        code, out = self.drive(self.by_command((old, new)))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))

    def test_the_printed_text_keeps_each_key_once_and_each_number_exact(self):
        dump = "        json.dump(read(), sys.stdout)\n"
        for name, printed, message in (
            (
                "a key twice",
                '{"state": {"customers": {}, "customers": {}}}',
                (
                    "the output of the read command: the JSON object names 'customers' "
                    "twice"
                ),
            ),
            (
                "a number that a float rounds",
                '{"state": {"customers": {"c": {"name": 9007199254740993.0}}}}',
                (
                    "the output of the read command: the JSON number "
                    "9007199254740993.0 is not exact"
                ),
            ),
        ):
            with self.subTest(name):
                files = self.by_command((dump, f"        print({printed!r})\n"))
                code, out = self.drive(files)
                self.assertNotEqual(code, 0, out)
                self.assertIn(message, out)

    def test_the_printed_state_is_checked_against_the_model(self):
        for name, new, message in (
            (
                "a field that the model does not store",
                READ.replace("dict(zip(", '{"x": 1, **dict(zip(').replace(
                    ")) for", "))} for"
                ),
                "has no field x, in the output of the read command",
            ),
            (
                "not JSON",
                '    return {"state": {"customers": customers}}\n',
                "the output of the read command is not JSON",
            ),
        ):
            with self.subTest(name):
                if name == "not JSON":
                    files = self.by_command(
                        (
                            "        json.dump(read(), sys.stdout)\n",
                            '        print("{")\n',
                        )
                    )
                else:
                    files = self.by_command((READ, new))
                code, out = self.drive(files)
                self.assertNotEqual(code, 0, out)
                self.assertIn(message, out)


if __name__ == "__main__":
    unittest.main()
