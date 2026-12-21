"""`scenario` declarations: `vard check` reads them, and `vard scenarios` runs them
(docs/language-reference.md §11). tests/fixtures/crm is a whole project with two files of
scenarios."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_project import ProjectCase

from vard.notation import NOTATION
from vard.parse import join_continuations

CRM = Path(__file__).parent / "fixtures" / "crm"
ACTIONS = "specs/actions.vard"
SCENARIOS = "specs/actions_scenarios.vard"
SCREENS = "specs/ui.vard"
SCREEN_SCENARIOS = "specs/ui_scenarios.vard"
_WHEN = "when create_customer(input: CustomerFields(alan)) by user"


def crm() -> dict[str, str]:
    return {
        str(path.relative_to(CRM)): path.read_text()
        for path in CRM.rglob("*")
        # `vard drive`, run in the fixture by a person, leaves its database there.
        if path.is_file() and path.suffix != ".db"
    }


def replaced(files: dict[str, str], name: str, old: str, new: str) -> dict[str, str]:
    assert files[name].count(old) == 1, old
    return {**files, name: files[name].replace(old, new)}


def failed_lines(out: str, status: str = "failed") -> list[str]:
    """The source text of each line that the output gives this status."""
    lines = out.splitlines()
    return [
        lines[i - 1].split(": ", 1)[1]
        for i, line in enumerate(lines)
        if line.strip().startswith(f"{status}: ")
    ]


class Case(ProjectCase):
    def problems(self, files: dict[str, str], *args: str) -> tuple[int, list[str]]:
        code, out, err = self.run_in(files, ".", "check", *args)
        self.assertEqual(err, "")
        self.out = out
        return code, [line.strip() for line in out.splitlines() if line[:3] == "   "]

    def scenarios(self, files: dict[str, str], *args: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", "scenarios", *args)
        self.assertEqual(err, "")
        return code, out


QUALIFIED = """describe Probe
    > A probe.

codes:
    denied   blocked
    missing  blocked

contract probe
    actors: staff
    default deny: denied
    events: keep

entity Item:
    id: int identity
    tag: text

state items: set[Item]

event keep(id: int) by staff:
    requires:
        exists before.items[id]  else missing
    ensures:
        after.items == before.items

let pen = Item(id: 1, tag: "pen")

"""


class CrmProject(Case):
    def test_the_project_checks_and_its_scenarios_pass(self):
        self.assertEqual(self.problems(crm()), (0, []))
        code, out = self.scenarios(crm())
        self.assertEqual(code, 0, out)
        self.assertIn("6 of 6 scenarios pass; 16 of 16 lines pass", out)

    def test_a_scenario_states_a_host_set_and_checks_the_rule_that_reads_it(self):
        rule = "after.customers == seed_customers"
        # The file alone: a journey of the project states the result of the event too.
        code, out = self.scenarios(
            replaced(crm(), ACTIONS, rule, "after.customers == before.customers"),
            SCENARIOS,
        )
        self.assertEqual(code, 1)
        self.assertEqual(failed_lines(out), ["then after.customers == {alan}"], out)
        expected = "then after.customers == {alan}"
        for wrong in ("{ada}", '{alan with (name: "Someone else")}'):
            code, out = self.scenarios(
                replaced(crm(), SCENARIOS, expected, f"then after.customers == {wrong}")
            )
            self.assertEqual(code, 1, wrong)
            self.assertIn(f"then after.customers == {wrong}", failed_lines(out))

    def test_a_host_set_that_no_line_states_fails_the_correct_case(self):
        code, out = self.scenarios(
            replaced(crm(), SCENARIOS, "    given seed_customers == {alan}\n", "")
        )
        self.assertEqual(code, 1)
        self.assertIn("host.seed_customers is required", out)

    def test_both_files_run_from_one_command(self):
        _, out = self.scenarios(crm())
        self.assertIn(SCENARIOS, out)
        self.assertIn(SCREEN_SCENARIOS, out)

    def test_one_file_runs_alone(self):
        code, out = self.scenarios(crm(), SCREEN_SCENARIOS)
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 2 of 2 lines pass", out)
        self.assertNotIn(SCENARIOS, out)

    def test_an_edit_of_the_model_fails_the_line_it_breaks(self):
        then_create = 'then after.customers["c3"] == alan'
        then_update = 'then after.customers["c1"] == ada_king'
        then_move = 'then after.customers["c1"].stage == "proposal"'
        then_delete = "then after.customers == {grace}"
        never_name = 'never after.customers["c1"].name == "Ada King"'
        never_stage = 'never after.customers["c2"].stage == "closed"'
        ensures = "after.customers[id] == before.customers[id] with (stage: stage)"
        for name, old, new, fails, not_run in (
            (
                "create adds nothing",
                "after.customers == before.customers + {Customer(input, id: new_id)}",
                "after.customers == before.customers",
                [then_create],
                [],
            ),
            (
                "update changes nothing",
                "after.customers[id] == Customer(input, id: id)",
                "after.customers[id] == before.customers[id]",
                [then_update],
                [],
            ),
            (
                "move changes nothing",
                ensures,
                "after.customers[id] == before.customers[id]",
                [then_move],
                [never_name, never_stage],
            ),
            (
                "delete keeps only that record",
                "where c.id != id",
                "where c.id == id",
                [then_delete],
                [],
            ),
        ):
            with self.subTest(name):
                files = replaced(crm(), ACTIONS, old, new)
                self.assertEqual(self.problems(files), (0, []))
                # The file alone: the journeys of the project fail at these edits too.
                code, out = self.scenarios(files, SCENARIOS)
                self.assertEqual(code, 1, out)
                self.assertEqual(failed_lines(out), fails)
                self.assertEqual(failed_lines(out, "not run"), not_run)
        # A condition on a field reads the state after the event and lets nothing
        # change, so the frame keeps the moved customer too, and `vard check` reports
        # the line (§6).
        condition = "after.customers[id].stage == stage"
        files = replaced(crm(), ACTIONS, ensures, condition)
        line = files[ACTIONS].splitlines().index(f"        {condition}") + 1
        self.assertEqual(
            self.problems(files),
            (
                1,
                [
                    (
                        f"{ACTIONS}:{line}: this line reads `after.customers`, and no "
                        "defining line of move_customer states customers, so the frame "
                        "keeps it unchanged: state the change with a defining line, or "
                        "read `before.customers`"
                    )
                ],
            ),
        )

    def test_an_event_without_its_requirement_fails_its_refused_line(self):
        files = replaced(
            crm(),
            ACTIONS,
            """event delete_customer(id: text) by user:
    requires:
        exists before.customers[id]  else customer_missing
""",
            "event delete_customer(id: text) by user:\n",
        )
        self.assertEqual(self.problems(files), (0, []))
        code, out = self.scenarios(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out),
            [
                'refused customer_missing if id == "missing"',
                "refused customer_missing if before.customers == {grace}",
            ],
        )

    def test_the_output_names_the_scenario_and_the_line(self):
        files = replaced(
            crm(),
            ACTIONS,
            "after.customers == {c in before.customers where c.id != id}",
            "after.customers == {c in before.customers where c.id == id}",
        )
        _, out = self.scenarios(files)
        self.assertIn("FAIL  Deleting a customer removes only that record", out)
        self.assertIn(f"{SCENARIOS}:", out)
        self.assertIn("mismatch at specs/actions.vard:35", out)
        self.assertIn("PASS  Moving a customer changes only its stage", out)

    def test_the_rule_scenario_reads_an_edit_of_the_text_the_file_extends(self):
        code, out = self.scenarios(crm(), SCREEN_SCENARIOS)
        self.assertEqual(code, 0, out)
        self.assertEqual(Path(CRM, SCREENS).read_text().count("by: stage"), 1)
        files = replaced(crm(), SCREENS, "    by: stage\n", "    by: id\n")
        code, problems = self.problems(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1)
        self.assertTrue(any("occurs 0 times" in p for p in problems), problems)

    def test_a_finding_as_written_fails_then_and_stops_reports(self):
        files = replaced(crm(), SCREENS, "    by: stage\n", "    by: id\n")
        files = replaced(
            files,
            SCREEN_SCENARIOS,
            '"by: stage" becomes "by: id"',
            '"by: id" becomes "by: stage"',
        )
        code, out = self.scenarios(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["then no findings"])
        self.assertIn("board_field_not_in_table", out)
        self.assertEqual(len(failed_lines(out, "not run")), 1)

    def test_an_edit_the_rule_does_not_see_fails_reports(self):
        files = replaced(
            crm(),
            SCREEN_SCENARIOS,
            '"by: stage" becomes "by: id"',
            '"by: stage" becomes "by: name"',
        )
        code, out = self.scenarios(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out),
            ['reports board_field_not_in_table if "by: stage" becomes "by: name"'],
        )

    def test_an_edit_that_breaks_the_model_fails_reports(self):
        files = replaced(
            crm(),
            SCREEN_SCENARIOS,
            '"by: stage" becomes "by: id"',
            '"by: stage" becomes "by: nothing"',
        )
        code, out = self.scenarios(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1, out)
        self.assertIn("the edited model does not check", out)

    def test_a_scenario_changes_nothing_for_the_file_it_extends(self):
        _, out, _ = self.run_in(crm(), ".", "requirements", ACTIONS)
        self.assertNotIn("scenario", out.replace("Scenarios", ""))
        self.problems(crm())
        with_them = self.out.splitlines()[2]
        without = {
            k: v for k, v in crm().items() if k not in (SCENARIOS, SCREEN_SCENARIOS)
        }
        self.problems(without)
        self.assertEqual(self.out.splitlines()[2], with_them)


class LinesReport(Case):
    def test_a_typo_reports_at_its_line(self):
        for name, old, new, word in (
            ("event", "when delete_customer(", "when delete_custome(", "not an event"),
            (
                "argument",
                'move_customer(id: "c1"',
                'move_customer(idd: "c1"',
                "no parameter idd",
            ),
            (
                "actor",
                'stage: "proposal") by user',
                'stage: "proposal") by usr',
                "usr is not a declared actor",
            ),
            (
                "code",
                "refused not_permitted if",
                "refused not_permited if",
                "not_permited",
            ),
            (
                "state path",
                'then after.customers["c1"].stage',
                'then after.custmers["c1"].stage',
                "custmers is not a state",
            ),
            (
                "field",
                'then after.customers["c1"].stage',
                'then after.customers["c1"].stagee',
                "no field stagee",
            ),
            (
                "value",
                '.stage == "proposal"',
                '.stage == "proposa"',
                '"proposa" is not a value of Stage',
            ),
            ("deviation", "if missing actor", "if missing actorr", "actorr"),
            (
                "argument value",
                'stage: "proposal") by',
                'stage: "proposa") by',
                '"proposa" is not a value of Stage',
            ),
        ):
            with self.subTest(name):
                files = replaced(crm(), SCENARIOS, old, new)
                line = 1 + files[SCENARIOS][: files[SCENARIOS].index(new)].count("\n")
                code, problems = self.problems(files, SCENARIOS)
                self.assertEqual(code, 1)
                self.assertTrue(
                    any(word in p and f"{SCENARIOS}:{line}:" in p for p in problems),
                    problems,
                )
                self.assertEqual(
                    len(problems), 2 if name == "argument" else 1, problems
                )

    def test_the_project_check_reports_them_too(self):
        files = replaced(
            crm(), SCENARIOS, "when delete_customer(", "when delete_custome("
        )
        code, problems = self.problems(files)
        self.assertEqual(code, 1)
        self.assertTrue(any("delete_custome is not an event" in p for p in problems))

    def test_a_scenario_that_does_not_check_does_not_run(self):
        files = replaced(
            crm(), SCENARIOS, "when delete_customer(", "when delete_custome("
        )
        code, out = self.scenarios(files, SCENARIOS)
        self.assertEqual(code, 2)
        self.assertIn("delete_custome is not an event", out)

    def line_problem(self, old: str, new: str, word: str) -> None:
        files = replaced(crm(), SCENARIOS, old, new)
        code, problems = self.problems(files, SCENARIOS)
        self.assertEqual(code, 1)
        found = [p for p in problems if word in p]
        self.assertEqual(len(found), 1, problems)
        line = int(found[0].split(":")[1])
        at = files[SCENARIOS].splitlines()[line - 1]
        self.assertTrue(
            at.strip() == _WHEN or any(n.strip() in at for n in new.splitlines()), at
        )

    def test_a_state_reports_a_record_that_lacks_a_field_not_the_let(self):
        files = replaced(
            crm(),
            SCENARIOS,
            'let grace = Customer(id: "c2", name: "Grace Hopper", company: "Compilers Inc", email: "grace@example.com", phone: "+1 555 0101", stage: "demo")',
            'let grace = Customer(id: "c2", name: "Grace Hopper")',
        )
        code, problems = self.problems(files, SCENARIOS)
        self.assertEqual(code, 1)
        lines = [p.split(":")[1] for p in problems]
        text = files[SCENARIOS].splitlines()
        self.assertTrue(
            all(
                text[int(n) - 1].lstrip().startswith(("given", "then", "refused"))
                for n in lines
            ),
            problems,
        )
        self.assertTrue(
            all("lacks company, email, phone, stage" in p for p in problems), problems
        )

    def test_a_host_set_holds_whole_records(self):
        files = crm()
        files = replaced(
            files,
            SCENARIOS,
            "given seed_customers == {alan}",
            'given seed_customers == {Customer(id: "c9")}',
        )
        code, problems = self.problems(files, SCENARIOS)
        self.assertEqual(code, 1)
        self.assertIn("this Customer lacks name", problems[0])

    def test_a_host_set_of_records_without_an_identity_is_a_problem_of_its_line(self):
        files = replaced(
            crm(),
            "specs/data.vard",
            "    host seed_customers: set[Customer]\n",
            "    host notes: set[Note]\n    host seed_customers: set[Customer]\n",
        )
        files = replaced(
            files,
            "specs/data.vard",
            "state customers: set[Customer]\n",
            "state customers: set[Customer]\n\nentity Note:\n    body: text\n",
        )
        files = replaced(
            files,
            SCENARIOS,
            "    given seed_customers == {alan}\n",
            '    given seed_customers == {alan}\n    given notes == {Note(body: "x")}\n',
        )
        code, problems = self.problems(files, SCENARIOS)
        self.assertEqual(code, 1)
        self.assertIn("Note has no identity", problems[0])

    def test_a_let_that_no_state_holds_may_be_partial(self):
        files = dict(crm())
        files[SCENARIOS] += '\nlet part = Customer(id: "c9")\n'
        self.assertEqual(self.problems(files, SCENARIOS), (0, []))

    def test_an_input_reports_a_field_it_lacks(self):
        self.line_problem(
            "input: CustomerFields(alan)",
            'input: CustomerFields(name: "Alan")',
            "this CustomerFields lacks",
        )

    def test_a_record_is_not_an_input(self):
        self.line_problem(
            "input: CustomerFields(alan)",
            "input: alan",
            "is input CustomerFields, not Customer",
        )

    def test_then_reads_as_ensures_reads(self):
        self.line_problem(
            'then after.customers["c1"].stage == "proposal"',
            'then customers["c1"].stage == "proposal"',
            "write after.STATE",
        )

    def test_a_line_states_a_value_at_a_path(self):
        self.line_problem(
            'then after.customers["c1"].stage == "proposal"',
            'then after.customers["c1"].stage != "demo"',
            "PATH == VALUE",
        )

    def test_a_value_is_written_not_computed(self):
        self.line_problem(
            "then after.customers == {grace}",
            "then after.customers == before.customers",
            "a scenario states a value",
        )

    def test_a_record_stands_under_its_identity(self):
        self.line_problem(
            'then after.customers["c3"] == alan',
            'then after.customers["c4"] == alan',
            "this record's identity is c3, not c4",
        )

    def test_a_path_reads_a_record_that_exists(self):
        self.line_problem(
            'then after.customers["c1"].stage == "proposal"',
            'then after.customers["c7"].stage == "proposal"',
            "customers holds no record c7",
        )

    def test_a_state_holds_one_record_for_an_identity(self):
        self.line_problem(
            "given customers == {ada, grace}\n    when delete_customer",
            "given customers == {ada, ada}\n    when delete_customer",
            "customers holds two records c1",
        )

    def test_a_response_that_the_event_requires_is_stated(self):
        self.line_problem(
            'then after.customers["c3"] == alan\n    then new_id == "c3"\n',
            'then after.customers["c3"] == alan\n',
            "create_customer returns new_id",
        )

    def test_never_needs_a_stated_result(self):
        self.line_problem(
            "then after.customers == {alan}\n    never after.customers == {ada}\n",
            "then admitted\n    never after.customers == {ada}\n",
            "`then admitted` states none",
        )

    def test_a_rule_code_is_known(self):
        files = replaced(
            crm(),
            SCREEN_SCENARIOS,
            "reports board_field_not_in_table",
            "reports nothing_like_it",
        )
        code, problems = self.problems(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1)
        self.assertIn("nothing_like_it is not the code of a rule here", problems[0])

    def test_a_text_to_edit_occurs_once(self):
        files = replaced(crm(), SCREEN_SCENARIOS, '"by: stage"', '"name"')
        code, problems = self.problems(files, SCREEN_SCENARIOS)
        self.assertEqual(code, 1)
        self.assertRegex(problems[0], r'"name" occurs \d+ times')

    def test_two_scenarios_take_two_names(self):
        files = replaced(
            crm(),
            SCENARIOS,
            "Deleting a customer removes only that record",
            "Moving a customer changes only its stage",
        )
        code, problems = self.problems(files, SCENARIOS)
        self.assertEqual(code, 1)
        self.assertIn("declared twice", problems[0])


SMALL = """describe Small

codes:
    denied blocked
    no_ticket blocked
    too_early blocked

contract small
    actors: staff, intern is staff
    default deny: denied
    events: close, note

describe Services:
    host today: date
    host urgent(t: Ticket): bool
    action log(id: int, note: text?)
    action tell(ids: set[Ticket])

entity Ticket:
    id: int identity
    title: text
    note: text?
    size: decimal(6, 2) = 1.5
    due: date

entity Pair:
    a: text identity
    b: text identity
    seen: bool

state tickets: set[Ticket]
state pairs: set[Pair]

event close(id: int, why: text?) by staff:
    requires:
        exists before.tickets[id]  else no_ticket
        before.tickets[id].due <= today  else too_early
    ensures:
        after.tickets == {t in before.tickets where t.id != id}
    effects:
        log(id, why)

event note(id: int, text: text) by staff:
    returns:
        size: decimal(6, 2) = before.tickets[id].size
    requires:
        exists before.tickets[id]  else no_ticket
    ensures:
        after.tickets[id] == before.tickets[id] with (note: text)
    effects:
        tell({before.tickets[id]}) when urgent(before.tickets[id])

let one = Ticket(id: 1, title: "One", due: "2026-01-01")
let two = Ticket(id: 2, title: "Two", note: "n", size: 2.5, due: "2026-02-01")
"""

CLOSE = """
scenario "Closing removes the ticket":
    given tickets == {one, two}
    given today == "2026-01-15"
    when close(id: 1, why: absent) by staff
    then missing after.tickets[1]
    effects log(1, absent)
    never after.tickets[2].title == "Changed"
    refused no_ticket if id == 7
    refused too_early if today == "2025-12-31"
    refused denied if missing actor
    refused too_early if tickets[1].due == "2026-06-01"
    refused no_ticket if missing tickets[1]
"""

NOTE = """
scenario "A note goes on the ticket":
    given tickets == {one, two}
    given urgent(one) == true
    given urgent(two) == false
    when note(id: 1, text: "hello") by intern
    then after.tickets[1].note == "hello"
    then size == 1.5
    effects tell({one})
    refused no_ticket if id == 9
"""


class SmallModel(Case):
    def run_small(self, text: str) -> tuple[int, str]:
        return self.scenarios({"small.vard": SMALL + text}, "small.vard")

    def test_hosts_effects_defaults_and_actors(self):
        code, out = self.run_small(CLOSE + NOTE)
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 scenarios pass; 12 of 12 lines pass", out)

    def test_a_file_may_hold_its_own_scenarios(self):
        files = {"small.vard": SMALL + CLOSE}
        self.assertEqual(self.problems(files, "small.vard"), (0, []))

    def test_effects_state_exactly_what_the_event_does(self):
        for old, new in (
            ("effects log(1, absent)", "effects log(2, absent)"),
            ("effects log(1, absent)", 'effects log(1, "x")'),
            ("effects log(1, absent)", "effects none"),
        ):
            with self.subTest(new):
                code, out = self.run_small(CLOSE.replace(old, new))
                self.assertEqual(code, 1, out)
                self.assertEqual(failed_lines(out), [new])

    def test_effects_none_passes_when_the_event_has_none(self):
        text = NOTE.replace("given urgent(one) == true", "given urgent(one) == false")
        code, out = self.run_small(text.replace("effects tell({one})", "effects none"))
        self.assertEqual(code, 0, out)

    def test_a_wrong_effect_leaves_the_result_and_its_deviations_alone(self):
        code, out = self.run_small(
            CLOSE.replace("effects log(1, absent)", "effects log(5, absent)")
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["effects log(5, absent)"])
        self.assertEqual(failed_lines(out, "not run"), [])

    def test_a_response_fails_on_its_own_line(self):
        code, out = self.run_small(NOTE.replace("then size == 1.5", "then size == 9.5"))
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["then size == 9.5"])

    def test_an_unnamed_state_is_empty(self):
        code, out = self.run_small(
            'scenario "Nothing there":\n    given today == "2026-01-15"\n'
            "    when close(id: 1, why: absent) by staff\n    then admitted\n"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("the event is refused with no_ticket", out)

    def test_a_host_value_that_the_event_reads_is_given(self):
        code, out = self.run_small(
            CLOSE.replace('    given today == "2026-01-15"\n', "")
        )
        self.assertEqual(code, 1, out)
        self.assertIn("host.today is required", out)
        self.assertIn(
            f"{'then missing after.tickets[1]'}",
            "\n".join(failed_lines(out)),
        )

    def test_a_host_function_gives_a_row_for_each_record(self):
        code, out = self.run_small(NOTE.replace("    given urgent(two) == false\n", ""))
        self.assertEqual(code, 1, out)
        self.assertIn("host.urgent gives no value", out)

    def test_a_refused_line_fails_on_another_code(self):
        code, out = self.run_small(
            CLOSE.replace(
                "refused no_ticket if id == 7", "refused too_early if id == 7"
            )
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["refused too_early if id == 7"])
        self.assertIn("refused with no_ticket", out)

    def test_a_refused_correct_case_runs_no_deviation(self):
        code, out = self.run_small(
            CLOSE.replace('given today == "2026-01-15"', 'given today == "2025-12-31"')
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out),
            ["then missing after.tickets[1]", "effects log(1, absent)"],
        )
        self.assertEqual(len(failed_lines(out, "not run")), 6)

    def test_a_date_literal_is_checked(self):
        code, problems = self.problems(
            {"small.vard": SMALL.replace('due: "2026-02-01"', 'due: "2026-02-31"')},
            "small.vard",
        )
        self.assertEqual(code, 1)
        self.assertIn('"2026-02-31" is not a date YYYY-MM-DD', problems[0])

    def test_a_date_literal_in_an_event_is_a_date(self):
        # The ticket `one` is due on 2026-01-01.
        scenario = """
scenario "A ticket due on the day":
    given tickets == {one, two}
    given today == "2026-01-15"
    when close(id: 1, why: absent) by staff
    then missing after.tickets[1]
    effects log(1, absent)
    refused too_early if tickets[1].due == "2026-06-01"
"""
        for name, test, admitted in (
            ("compared", '== "2026-01-01"', True),
            ("compared with another day", '== "2026-02-01"', False),
            ("in a list", 'in ["2026-02-01", "2026-01-01"]', True),
            ("not in a list", 'not in ["2026-01-01"]', False),
            ("in a set", 'in {"2026-01-01"}', True),
            ("in another set", 'in {"2026-02-01"}', False),
            ("first in a choice", '== (if id > 0 then "2026-01-01" else today)', True),
            ("another day", '== (if id > 0 then "2026-02-01" else today)', False),
            ("first in a list beside a date", 'in ["2026-01-01", today]', True),
            ("first in a set beside a date", 'in {"2026-02-01", today}', False),
            (
                "on the left of a list with a date",
                '== today or "2026-01-01" in [before.tickets[id].due, "2026-03-01"]',
                True,
            ),
            (
                "on the left of a list after another date",
                '== today or "2026-01-01" in [today, before.tickets[id].due]',
                True,
            ),
            (
                "on the left of a list without it",
                '== today or "2026-02-01" in [before.tickets[id].due, "2026-03-01"]',
                False,
            ),
        ):
            with self.subTest(name):
                text = SMALL.replace(
                    "before.tickets[id].due <= today  else too_early",
                    f"before.tickets[id].due {test}  else too_early",
                )
                code, out = self.scenarios(
                    {"small.vard": text + scenario}, "small.vard"
                )
                self.assertEqual(code, 0 if admitted else 1, out)
                if not admitted:
                    self.assertIn("the event is refused with too_early", out)

    def test_a_choice_between_a_date_literal_and_a_date_is_a_date(self):
        line = 'length(if id > 0 then "2026-01-01" else today) > 0  else too_early'
        text = SMALL.replace("before.tickets[id].due <= today  else too_early", line)
        code, problems = self.problems({"small.vard": text}, "small.vard")
        self.assertEqual(code, 1)
        self.assertIn("length needs a text, not date", problems[0])

    def test_a_literal_among_items_is_a_value_of_the_sort_of_another_item(self):
        requirement = "before.tickets[id].due <= today  else too_early"
        for line, said in (
            (
                'some(s in ["2026-01-01", today] where length(s) > 0)',
                "length needs a text, not date",
            ),
            ('"2026-01-01" in ["2026-01-01", today, "2026-02-31"]', '"2026-02-31" is'),
            ('"2026-02-31" in ["2026-01-01", today]', '"2026-02-31" is not a date'),
            ('"2026-02-31" in [today]', '"2026-02-31" is not a date YYYY-MM-DD'),
            ('"2026-01-01" in [today, "soon"]', '"soon" is not a date YYYY-MM-DD'),
            ('"2026-01-01" in [today, 1]', "cannot compare date with number"),
            (
                'before.tickets[id].title in ["2026-01-01", today]',
                "cannot compare text with date",
            ),
        ):
            with self.subTest(line):
                text = SMALL.replace(requirement, f"{line}  else too_early")
                code, problems = self.problems({"small.vard": text}, "small.vard")
                self.assertEqual(code, 1, problems)
                self.assertIn(said, problems[0])

    def test_the_items_take_the_sort_of_the_first_item_that_knows_the_most(self):
        requirement = "before.tickets[id].due <= today  else too_early"
        for line, said in (
            (
                'count([[], [1], ["a"]]) > 0',
                ["the items of a list differ: list[number] and list[text]"],
            ),
            ('[] in [[1], ["a"]]', ["cannot compare list[number] with list[text]"]),
            # A sort that knows more levels holds one that knows fewer, though neither is known in full.
            (
                "count([[], [[]], [{}]]) > 0",
                ["the items of a list differ: list[list] and list[set]"],
            ),
            (
                "[1] == (if id > 0 then [[]] else [])",
                ["cannot compare list[number] with list[list]"],
            ),
            (
                "[1] == (if id > 0 then [] else [[]])",
                ["cannot compare list[number] with list[list]"],
            ),
            # Each report names two sorts that do not meet, in the order of the items.
            (
                '"2026-01-01" in [1, today]',
                ["cannot compare text with number", "cannot compare number with date"],
            ),
        ):
            with self.subTest(line):
                text = SMALL.replace(requirement, f"{line}  else too_early")
                code, problems = self.problems({"small.vard": text}, "small.vard")
                self.assertEqual(code, 1, problems)
                self.assertEqual([p.split(": ", 1)[1] for p in problems], said)

    def test_a_join_takes_the_sort_of_the_collection_that_knows_more_levels(self):
        model = """\
describe T

codes:
    bad blocked

contract c
    actors: staff
    default deny: bad
    events: go

event go(xs: list[list[int]], ys: list[list[text]], zs: set[set[int]], ws: set[set[text]]) by staff:
    requires:
        @LINE@  else bad
"""
        for line, said in (
            (
                "((if false then [[]] else []) + xs) == ys",
                "cannot compare list[list[number]]",
            ),
            (
                "(xs + (if false then [[]] else [])) == ys",
                "cannot compare list[list[number]]",
            ),
            (
                "((if false then {{}} else {}) + zs) == ws",
                "cannot compare set[set[number]]",
            ),
            (
                "some(k in [[], [[]]] where (k + xs) == ys)",
                "cannot compare list[list[number]]",
            ),
            (
                "some(k in ((if false then [[]] else []) + xs) where count(set(k)) == 1)",
                None,
            ),
        ):
            with self.subTest(line):
                text = model.replace("@LINE@", line)
                code, problems = self.problems({"t.vard": text}, "t.vard")
                self.assertEqual(code, 0 if said is None else 1, problems)
                if said is not None:
                    self.assertIn(said, problems[0])

    def test_an_item_keeps_the_decimal_places_of_every_value_of_its_collection(self):
        model = """\
describe T

codes:
    bad blocked

describe Out:
    action put(n: int)

entity Box:
    id: int identity
    total: int

state boxes: set[Box]

contract c
    actors: staff
    default deny: bad
    events: go

event go(c: bool, i: int, d: decimal(4, 1)) by staff:
@LINES@
"""
        said = "but the value has 1 decimal places"
        for lines, refused in (
            (
                "    effects:\n        all n in (if c then [i] else [d]):\n            put(n)",
                True,
            ),
            ("    effects:\n        all n in [i, d]:\n            put(n)", True),
            ("    effects:\n        all n in [i, 1.5]:\n            put(n)", True),
            (
                "    effects:\n        all n in [i, round(d, 0)]:\n            put(n)",
                False,
            ),
            (
                "    ensures:\n        all n in [i, d]:\n            after.boxes[1] == Box(id: 1, total: n)",
                True,
            ),
            (
                "    ensures:\n        after.boxes[1] == Box(id: 1, total: count({n in [i, d] where n > 0}))",
                False,
            ),
            (
                "    ensures:\n        some(n in [i, d] where after.boxes[1] == Box(id: 1, total: n))",
                True,
            ),
            (
                "    ensures:\n        after.boxes[1] == Box(id: 1, total: sum(n for n in [i, d]))",
                True,
            ),
        ):
            with self.subTest(lines):
                text = model.replace("@LINES@", lines)
                code, problems = self.problems({"t.vard": text}, "t.vard")
                self.assertEqual(code, 1 if refused else 0, problems)
                if refused:
                    self.assertIn(said, problems[0])

    def test_a_bound_name_keeps_those_places_only_where_it_reads_its_item(self):
        # The places of the collection hold for the name of the item, and not for a
        # parameter of a definition or a `let` that the name's spelling shadows; an
        # empty collection adds no places, and `10.0` divides as `10` does.
        model = """\
describe T

codes:
    bad blocked

describe Out:
    action put(n: @TYPE@)
@DEFINE@
contract c
    actors: staff
    default deny: bad
    events: go

event go(c: bool, i: int, d: decimal(4, 1)) by staff:
@LINES@
"""
        said = "but the value has 1 decimal places"
        effects = "    effects:\n        all {} in {}:\n            put({})"
        for define, lines, kind, refused in (
            (
                "let identity(n: decimal(4, 1)) = n",
                effects.format("n", "[i]", "identity(d)"),
                "int",
                True,
            ),
            (
                "let identity(n: int) = n",
                effects.format("n", "[d]", "identity(i)"),
                "int",
                False,
            ),
            (
                "",
                "    let original = i\n" + effects.format("i", "[i, d]", "original"),
                "int",
                False,
            ),
            (
                "",
                "    let original = i\n" + effects.format("i", "[d, i]", "original"),
                "int",
                False,
            ),
            ("", effects.format("n", "[i / 10.0]", "n"), "decimal(5, 1)", False),
            ("", effects.format("n", "[i / 010.0]", "n"), "decimal(5, 1)", False),
            (
                "",
                "    let original = d\n    effects:\n        put(sum(original for d in [i]))",
                "int",
                True,
            ),
            (
                "",
                "    let original = i\n    effects:\n        put(sum(original for i in [i, d]))",
                "int",
                False,
            ),
            ("", effects.format("n", "(if c then [] else [i, d])", "n"), "int", True),
            ("", effects.format("n", "([] + [i, d])", "n"), "int", True),
            ("", effects.format("n", "(if c then {} else {i, d})", "n"), "int", True),
        ):
            with self.subTest(define=define, lines=lines):
                text = (
                    model.replace("@TYPE@", kind)
                    .replace("@DEFINE@", define)
                    .replace("@LINES@", lines)
                )
                code, problems = self.problems({"t.vard": text}, "t.vard")
                self.assertEqual(code, 1 if refused else 0, problems)
                if refused:
                    self.assertIn(said, problems[0])

    def test_an_exposed_item_keeps_the_places_of_every_item_of_its_collection(self):
        # The item that an element exposes takes the places of each item of the
        # collection, whichever item stands first.
        model = """\
describe Probe
host small: int
host tenths: decimal(4, 1)
let whole(n: int) = n == 1
element table:
    rows: collection
    ok: condition
    exposes row: item of rows
table preview:
    let two = small + 1
    rows: @ROWS@
    ok: whole(row)
"""
        said = "parameter n of whole is int, but the value has 1 decimal places"
        for rows, refused in (
            ("[small, tenths]", True),
            ("[tenths, small]", True),
            ("[small]", False),
            # An item whose places the check does not know leaves those of the type.
            ("[tenths, two]", True),
        ):
            with self.subTest(rows):
                text = model.replace("@ROWS@", rows)
                code, problems = self.problems({"ui.vard": text}, "ui.vard")
                self.assertEqual(code, 1 if refused else 0, problems)
                if refused:
                    self.assertIn(said, problems[0])

    def test_a_listed_value_of_an_enum_with_fields_is_written_with_its_fields(self):
        model = """\
describe T

codes:
    bad blocked

enum Rich:
    idle
    failed:
        reason: text

contract c
    actors: staff
    default deny: bad
    events: go

event go(r: Rich) by staff:
    requires:
        @LINE@  else bad
"""
        message = '"failed" carries fields: write Rich.failed(...)'
        for line, refused in (
            ('some(x in ["failed", r] where x == r)', True),
            ('some(x in {r, "failed"} where x == r)', True),
            (
                'some(x in [if r == "idle" then "idle" else "failed", r] where x == r)',
                True,
            ),
            ('r in ["failed", "idle"]', False),
            ('some(x in ["idle", r] where x == r)', False),
        ):
            with self.subTest(line):
                text = model.replace("@LINE@", line)
                code, problems = self.problems({"t.vard": text}, "t.vard")
                self.assertEqual(code, 1 if refused else 0, problems)
                if refused:
                    self.assertIn(message, problems[0])

    def test_a_quoted_text_among_labels_is_a_label(self):
        model = """\
describe UI

action show_many(xs: list[label])

element holder:
    exposes a: label
    exposes b: label
    exposes s: text
    content: element  main

element box:
    cond: bool?
    on_click: action?

holder H:
    box:
        @LINE@
"""
        for line, said in (
            ('cond: "hello" in [a, b]', None),
            ('cond: "hi {s}" in [a, b]', None),
            ('cond: count(["hello", a, b]) > 0', None),
            ('on_click: show_many(["hello", a])', None),
            ('on_click: show_many([if s == "" then "hello" else a])', None),
            (
                'cond: count(["hello", a, s]) > 0',
                "the items of a list differ: label and text",
            ),
            (
                'cond: count([a, "hello", s]) > 0',
                "the items of a list differ: label and text",
            ),
        ):
            with self.subTest(line):
                text = model.replace("@LINE@", line)
                code, problems = self.problems({"ui.vard": text}, "ui.vard")
                self.assertEqual(code, 1 if said else 0, problems)
                if said:
                    self.assertIn(said, problems[0])

    def test_a_default_names_a_time_beyond_the_years(self):
        # A time that leaves the years 0001 to 9999 at the offset of UTC is no value
        # that a snapshot, `vard decide`, or `vard verify` holds, so `vard check` refuses
        # it where the model writes it.
        model = """\
describe T

codes:
    denied blocked

entity Tile:
    id: int identity
    at: timestamp = "@AT@"

state tiles: set[Tile]

contract c
    actors: staff
    default deny: denied
    events: go

event go() by staff:
    ensures:
        after.tiles[1] == Tile(id: 1)
"""
        for at, said in (
            ("9999-12-31T23:00:00-02:00", True),
            ("0001-01-01T00:00:00+01:00", True),
            ("9999-12-31T23:00:00+02:00", False),
        ):
            with self.subTest(at):
                code, problems = self.problems(
                    {"t.vard": model.replace("@AT@", at)}, "t.vard"
                )
                self.assertEqual(code, 1 if said else 0, problems)
                if said:
                    self.assertIn(
                        f't.vard:8: "{at}" is not within the years 0001 to 9999 at the offset of UTC',
                        problems[0],
                    )

    def test_a_key_through_a_reference_names_a_time_beyond_the_years(self):
        # A lookup by the key of a record whose identity refers to a record keyed
        # by a timestamp reads the text as that timestamp.
        model = """\
describe T

codes:
    denied blocked

entity Moment:
    at: timestamp identity

state moments: set[Moment]

entity Log:
    owner: Moment identity

state logs: set[Log]

contract c
    actors: staff
    default deny: denied
    events: go

event go() by staff:
    requires:
        missing before.logs["@AT@"]  else denied
"""
        for at, said in (
            ("0001-01-01T00:00:00+01:00", "is not within the years 0001 to 9999"),
            ("garbage", "is not an ISO 8601 timestamp with an offset"),
            ("0001-01-01T01:00:00+01:00", None),
        ):
            with self.subTest(at):
                code, problems = self.problems(
                    {"t.vard": model.replace("@AT@", at)}, "t.vard"
                )
                self.assertEqual(code, 1 if said else 0, problems)
                if said:
                    self.assertIn(f't.vard:23: "{at}" {said}', problems[0])

    def test_a_key_through_entities_of_one_name_in_two_files_names_its_time(self):
        # Two files each declare a `Node`; the key of an `Outer` refers to one, whose
        # key refers to the other, whose key is a timestamp.
        files = {
            "c.vard": "describe C\nentity Node:\n    at: timestamp identity\n",
            "b.vard": 'describe B\nfrom "c.vard" import C\nentity Node:\n    leaf: C.Node identity\nstate leaves: set[C.Node]\n',
            "a.vard": """\
describe A
from "b.vard" import B
codes:
    denied blocked
entity Outer:
    mid: B.Node identity
state outers: set[Outer]
state mids: set[B.Node]
contract c
    actors: staff
    default deny: denied
    events: go
event go() by staff:
    requires:
        missing before.outers["garbage"]  else denied
""",
        }
        code, problems = self.problems(files, "a.vard")
        self.assertEqual(code, 1, problems)
        self.assertIn(
            '"garbage" is not an ISO 8601 timestamp with an offset', problems[0]
        )

    def test_a_scenario_names_a_key_beyond_the_years(self):
        model = """\
describe T

codes:
    denied blocked

entity Log:
    at: timestamp identity
    note: text

state logs: set[Log]

contract c
    actors: staff
    default deny: denied
    events: go

event go(at: timestamp) by staff:
    ensures:
        after.logs[at] == Log(at: at, note: "ok")

scenario "k":
    given logs == {Log(at: "0001-01-01T00:00:00+01:00", note: "hi")}
    when go(at: "2026-01-01T00:00:00Z") by staff
    then admitted
"""
        # `vard check` names the time, as the reader of a snapshot does.
        code, problems = self.problems({"t.vard": model}, "t.vard")
        self.assertEqual(code, 1, problems)
        self.assertIn(
            't.vard:22: "0001-01-01T00:00:00+01:00" is not within the years 0001 to 9999 at the offset of UTC',
            problems[0],
        )

    def test_two_lines_may_not_state_one_path(self):
        then = 'then after.tickets[1].note == "hello"'
        for name, text, word in (
            (
                "one field twice",
                NOTE.replace(then, f'then after.tickets[1].note == "bye"\n    {then}'),
                "states what line",
            ),
            (
                "a record and its field",
                NOTE.replace(then, f"then after.tickets[1] == one\n    {then}"),
                "states what line",
            ),
            (
                "a field of the response",
                NOTE.replace(
                    "then size == 1.5", "then size == 2.5\n    then size == 1.5"
                ),
                "states what line",
            ),
            (
                "a state in given",
                NOTE.replace(
                    "given tickets == {one, two}",
                    "given tickets == {one}\n    given tickets == {one, two}",
                ),
                "states what line",
            ),
            (
                "a row of a host function",
                NOTE.replace(
                    "given urgent(one) == true",
                    "given urgent(one) == false\n    given urgent(one) == true",
                ),
                "states what line",
            ),
        ):
            with self.subTest(name):
                code, problems = self.problems(
                    {"small.vard": SMALL + text}, "small.vard"
                )
                self.assertEqual(code, 1)
                self.assertTrue(any(word in p for p in problems), problems)

    def test_a_default_reads_the_scope_that_declares_it(self):
        files = {
            "base.vard": """describe Base

let initial = "right"

entity Item:
    id: text identity
    label: text = initial
""",
            "child.vard": """from "base.vard" import Item

describe Child

codes:
    denied blocked

contract child
    actors: staff
    default deny: denied
    events: touch

let initial = "wrong"
let item = Item(id: "a")
let expected = Item(id: "a", label: "right")

state items: set[Item]

event touch(id: text) by staff:
    requires:
        exists before.items[id]  else denied
    ensures:
        after.items[id] == before.items[id]

scenario "The default is the declaring file's":
    given items == {item}
    when touch(id: "a") by staff
    then after.items["a"] == expected
""",
        }
        code, out = self.scenarios(files, "child.vard")
        self.assertEqual(code, 0, out)

    def test_a_decimal_identity_reads_under_any_spelling(self):
        text = """
entity Rate:
    id: decimal(4, 2) identity
    name: text

state rates: set[Rate]

let low = Rate(id: 1.0, name: "low")

scenario "A key reads its number":
    given rates == {low}
    given tickets == {one}
    given today == "2026-01-15"
    when close(id: 1, why: absent) by staff
    then missing after.tickets[1]
    never after.rates[1.00].name == "high"
"""
        code, out = self.run_small(text)
        self.assertEqual(code, 0, out)

    def test_one_path_under_two_spellings_of_its_key_is_one_path(self):
        text = """
entity Rate:
    id: decimal(4, 2) identity
    name: text

state rates: set[Rate]

let low = Rate(id: 1.0, name: "low")
let k = 1.00

scenario "A key read through a let":
    given rates == {low}
    given tickets == {one}
    given today == "2026-01-15"
    when close(id: 1, why: absent) by staff
    then missing after.tickets[1]
    then after.rates[k].name == "wrong"
    then after.rates[1.0].name == "low"
"""
        code, problems = self.problems({"small.vard": SMALL + text}, "small.vard")
        self.assertEqual(code, 1)
        self.assertTrue(any("states what line" in p for p in problems), problems)

    def test_a_host_function_takes_its_parameters(self):
        text = NOTE.replace(
            "given urgent(one) == true", "given urgent(one, two) == true"
        )
        code, problems = self.problems({"small.vard": SMALL + text}, "small.vard")
        self.assertEqual(code, 1)
        self.assertTrue(any("urgent" in p for p in problems), problems)

    def test_a_composite_key_reads_and_changes_a_record(self):
        text = (
            'let p = Pair(a: "x", b: "y", seen: false)\n\n'
            'scenario "A pair stays":\n    given pairs == {p}\n'
            '    given tickets == {one}\n    given today == "2026-01-15"\n'
            "    when close(id: 1, why: absent) by staff\n    then missing after.tickets[1]\n"
            '    never after.pairs["x", "y"].seen == true\n'
        )
        code, out = self.run_small(text)
        self.assertEqual(code, 0, out)

    def test_an_actor_of_another_kind_changes_the_attempt(self):
        text = NOTE.replace(
            "refused no_ticket if id == 9", "refused denied if actor is intern"
        )
        code, out = self.run_small(text.replace("by intern", "by staff"))
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["refused denied if actor is intern"])
        self.assertIn("the event is admitted", out)


class EventsWithoutAStatedResult(Case):
    """A run over the project lists each event with `ensures` where no scenario has a
    `then` line other than `then admitted`, and keeps its exit code."""

    HEADING = "Events with `ensures` where no scenario has a `then` line"
    RESET = """\
    then after.customers == {alan}
    never after.customers == {ada}
"""
    RULE = "after.customers == seed_customers"

    def listed(self, out: str) -> list[str]:
        if self.HEADING not in out:
            return []
        rest = out.split(self.HEADING, 1)[1].splitlines()[1:]
        return [line.strip() for line in rest]

    def only_admitted(self) -> dict[str, str]:
        return replaced(crm(), SCENARIOS, self.RESET, "    then admitted\n")

    def test_a_project_whose_events_are_all_stated_lists_none(self):
        code, out = self.scenarios(crm())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), [])
        self.assertNotIn("are not listed", out)

    def test_then_admitted_leaves_the_broken_rule_green_and_lists_the_event(self):
        files = replaced(
            self.only_admitted(),
            ACTIONS,
            self.RULE,
            "after.customers == before.customers",
        )
        # Without the journeys that run: one of them states the result of the event.
        files["specs/journeys.vard"] = files["specs/journeys.vard"].split("\nlet ada")[
            0
        ]
        code, out = self.scenarios(files)
        self.assertEqual(code, 0, out)
        self.assertIn("6 of 6 scenarios pass", out)
        self.assertEqual(self.listed(out), [f"{ACTIONS}:43: reset_customers"])

    def test_an_event_with_no_scenario_is_listed(self):
        files = crm()
        kept = files[SCENARIOS].split('scenario "Resetting the data')[0]
        code, out = self.scenarios({**files, SCENARIOS: kept})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), [f"{ACTIONS}:43: reset_customers"])

    def test_a_failing_then_line_still_states_the_result(self):
        files = replaced(
            crm(),
            SCENARIOS,
            "then after.customers == {alan}",
            "then after.customers == {ada}",
        )
        code, out = self.scenarios(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.listed(out), [])

    def test_a_file_that_does_not_run_stops_the_list(self):
        # The scenario of that file may state the result of an event.
        files = {**crm(), SCENARIOS: crm()[SCENARIOS] + "scenario\n"}
        code, out = self.scenarios(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.listed(out), [])
        self.assertIn("are not listed, because a file above did not run", out)

    def test_a_run_of_one_file_lists_nothing(self):
        code, out = self.scenarios(self.only_admitted(), SCENARIOS)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), [])

    MODEL = """\
describe {name}

codes:
    not_permitted  blocked

contract {name}_rules
    actors: staff
    default deny: not_permitted
    events: {events}

entity Item:
    id: text identity
    kind: text

state items: set[Item]

"""
    ENSURES = "    ensures:\n        after.items == before.items\n"

    def model(self, name: str, events: str, body: str) -> str:
        return self.MODEL.format(name=name, events=events) + body

    def small(self, body: str, **other: str) -> dict[str, str]:
        return {
            "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\nfiles = ["*.vard"]\n',
            "a.vard": self.model("A", "go", body),
            **{f"{name}.vard": text for name, text in other.items()},
        }

    def test_a_patch_of_a_scenario_does_not_clear_a_required_field(self):
        body = (
            "input ItemPatch: partial Item[kind]\n\n"
            "event go(id: text, patch: ItemPatch) by staff:\n"
            "    requires:\n        exists before.items[id]  else not_permitted\n"
            "    ensures:\n        after.items[id] == before.items[id] with (patch)\n\n"
            'scenario "Changing the kind":\n'
            '    given items == {Item(id: "a", kind: "old")}\n'
            '    when go(id: "a", patch: ItemPatch(kind: absent)) by staff\n'
            '    then after.items["a"].kind == "old"\n'
        )
        code, problems = self.problems(self.small(body), "a.vard")
        self.assertEqual(code, 1)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(
            "ItemPatch.kind cannot be absent: it is not optional and has no default",
            problems[0],
        )

    def test_a_project_without_scenarios_lists_its_events_with_ensures(self):
        body = f"event go() by staff:\n{self.ENSURES}"
        code, out = self.scenarios(self.small(body))
        self.assertEqual(code, 0, out)
        self.assertIn("0 of 0 scenarios pass", out)
        self.assertEqual(self.listed(out), ["a.vard:17: go"])

    def test_an_event_without_ensures_is_not_listed(self):
        code, out = self.scenarios(
            self.small(
                "event go() by staff:\n    requires:\n"
                "        count(before.items) >= 0  else not_permitted\n"
            )
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), [])

    def test_a_scenario_with_effects_alone_has_no_then_line(self):
        body = (
            f"event go() by staff:\n{self.ENSURES}\n"
            'scenario "Going":\n    when go() by staff\n'
            "    effects none\n"
        )
        code, out = self.scenarios(self.small(body))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), ["a.vard:17: go"])

    def test_a_then_line_of_the_response_states_the_result(self):
        body = (
            "event go() by staff:\n    returns:\n        total: int = 1\n"
            f"{self.ENSURES}\n"
            'scenario "Going":\n    when go() by staff\n    then total == 1\n'
        )
        code, out = self.scenarios(self.small(body))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), [])

    def test_two_events_of_one_name_are_two_events(self):
        stated = (
            'let thing = Item(id: "a", kind: "x")\n\n'
            f"event go() by staff:\n{self.ENSURES}\n"
            'scenario "Going":\n    given items == {thing}\n    when go() by staff\n'
            "    then after.items == {thing}\n"
        )
        other = self.model("B", "go", f"event go() by staff:\n{self.ENSURES}")
        code, out = self.scenarios(self.small(stated, b=other))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.listed(out), ["b.vard:17: go"])


BASE = """describe Base

codes:
    denied blocked
    missing blocked

contract base
    actors: staff
    default deny: denied
    events: touch

entity Item:
    id: text identity
    label: text

state items: set[Item]

event touch(id: text, label: text) by staff:
    requires:
        exists before.items[id]  else missing
    ensures:
        after.items[id] == before.items[id] with (label: label)
"""

IMPORTING = """from "base.vard" import Item, items, touch

describe Child

let old = Item(id: "a", label: "old")
let new = Item(id: "a", label: "new")

scenario "Touch":
    given items == {old}
    when touch(id: "a", label: "new") by staff
"""


EMAILS = """describe Emails

codes:
    not_permitted  blocked
    bad_email      blocked

describe Host:
    host is_email(t: text): bool

entity Customer:
    id: int identity
    email: text where is_email(value) else bad_email

state customers: set[Customer]

contract crm
    actors: staff
    default deny: not_permitted
    events: delete_customer

event delete_customer(id: int) by staff:
    ensures:
        after.customers == {c in before.customers where c.id != id}

let a = Customer(id: 1, email: "a@x")
let b = Customer(id: 2, email: "b@x")
"""
SHARED = """
given customers == {a, b}
given is_email("a@x") == true
given is_email("b@x") == true
"""
DELETES = """
scenario "Deleting one customer keeps the other":
    when delete_customer(id: 1) by staff
    then after.customers == {b}

scenario "Deleting the only customer":
    given customers == {a}
    when delete_customer(id: 1) by staff
    then after.customers == {}
"""


class SharedGivens(Case):
    """`given` lines outside the scenarios: every scenario of an event in the file
    states them, and its own line on the same path replaces one."""

    def run_emails(self, text: str) -> tuple[int, str]:
        return self.scenarios({"emails.vard": EMAILS + text}, "emails.vard")

    def test_every_scenario_states_the_shared_lines(self):
        code, out = self.run_emails(SHARED + DELETES)
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 scenarios pass", out)

    def test_a_scenarios_own_line_replaces_a_shared_line(self):
        when = (
            "    when delete_customer(id: 1) by staff\n    then after.customers == {b}"
        )
        own = DELETES.replace(when, '    given is_email("b@x") == false\n' + when)
        code, out = self.run_emails(SHARED + own)
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ["then after.customers == {b}"])
        self.assertIn("mismatch at emails.vard:12", out)

    def test_a_missing_row_names_the_refinement_that_reads_it(self):
        rows = SHARED.split("given is_email")[0]
        code, out = self.run_emails(rows + DELETES)
        self.assertEqual(code, 1, out)
        self.assertIn(
            "host.is_email is required: the refinement of Customer.email at "
            "emails.vard:12 reads it",
            out,
        )

    def test_a_scenario_names_a_row_of_a_host_function_as_the_model_holds_it(self):
        # 1.0 and 1.00 are one number and two spellings, so they name one row: the
        # check reports the second line of one scenario, and a scenario's own line
        # replaces the line of the file in either spelling (§11).
        model = EMAILS.replace(
            "    host is_email(t: text): bool\n",
            "    host is_email(t: text): bool\n"
            "    host limit_of(id: decimal(8, 2)): int\n",
        ).replace(
            "by staff:\n    ensures:\n",
            "by staff:\n    requires:\n        limit_of(1) == 5  else not_permitted\n    ensures:\n",
        )
        when = "    when delete_customer(id: 1) by staff\n"
        twice = DELETES.replace(
            when, "    given limit_of(1.0) == 4\n    given limit_of(1.00) == 5\n" + when
        )
        text = model + SHARED + twice
        code, problems = self.problems({"emails.vard": text}, "emails.vard")
        self.assertEqual(code, 1)
        second = [n for n, line in enumerate(text.splitlines(), 1) if "1.00" in line]
        self.assertEqual(
            problems,
            [
                f"emails.vard:{n}: this line states what line {n - 1} states"
                for n in second
            ],
        )
        shared = SHARED + "given limit_of(1.0) == 4\n"
        own = DELETES.replace(when, "    given limit_of(1.00) == 5\n" + when)
        code, out = self.scenarios({"emails.vard": model + shared + own}, "emails.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 scenarios pass", out)

    def test_a_state_by_its_name_and_through_its_description_is_one_path(self):
        # `items` and `Probe.items` name one state, so the second line would replace
        # the first, which then goes unchecked.
        lines = (
            ("    given items == {pen}\n", "    given Probe.items == {}\n"),
            ("    given items[1] == pen\n", "    given Probe.items[1] == pen\n"),
            ("    then after.items == {}\n", "    then after.Probe.items == {pen}\n"),
        )
        for first, second in lines:
            with self.subTest(second):
                given = first + second if "given" in first else ""
                then = "" if given else first + second
                text = QUALIFIED + (
                    'scenario "Twice":\n'
                    + (given or "    given items == {pen}\n")
                    + "    when keep(1) by staff\n"
                    + (then or "    then after.items == {pen}\n")
                )
                n = text.splitlines().index(second.rstrip("\n")) + 1
                code, problems = self.problems({"q.vard": text}, "q.vard")
                self.assertEqual(code, 1)
                self.assertEqual(
                    problems, [f"q.vard:{n}: this line states what line {n - 1} states"]
                )

    def test_a_record_of_an_imported_state_is_one_path_in_two_lines(self):
        other = (
            "describe Other\n    > Another root.\n\nentity External:\n"
            "    id: int identity\n    tag: text\n\nstate stockroom: set[External]\n"
        )
        row = 'Other.stockroom[1] == Other.External(id: 1, tag: "{}")\n'
        text = (
            'from "other.vard" import Other\n'
            + QUALIFIED
            + 'scenario "Twice":\n    given items == {pen}\n'
            + "    given "
            + row.format("wrong")
            + "    given "
            + row.format("pen")
            + "    when keep(1) by staff\n    then after.items == {pen}\n"
        )
        n = text.splitlines().index("    given " + row.format("pen").rstrip()) + 1
        code, problems = self.problems({"q.vard": text, "other.vard": other}, "q.vard")
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"q.vard:{n}: this line states what line {n - 1} states"]
        )

    def test_a_row_of_a_host_function_takes_the_defaults_of_its_arguments(self):
        # A snapshot fills `y` with its default, so `Point(x: 1)` and
        # `Point(x: 1, y: 2)` name one row; `absent` and the text "absent" name two.
        decl = "struct Point:\n    x: int\n    y: int = 2\n\n"
        model = (
            QUALIFIED.replace("entity Item:", decl + "entity Item:")
            .replace(
                "state items: set[Item]\n",
                "state items: set[Item]\n\nhost ok(v: Point): bool\nhost named(v: text?): bool\n",
            )
            .replace(
                "        exists before.items[id]  else missing\n",
                "        exists before.items[id]  else missing\n"
                "        ok(Point(x: 1))  else denied\n",
            )
        )
        start = 'scenario "Keep":\n    given items == {pen}\n'
        end = "    when keep(1) by staff\n    then after.items == {pen}\n"
        short = "given ok(Point(x: 1)) == false\n"
        whole = "    given ok(Point(x: 1, y: 2)) == true\n"
        text = model + start + "    " + short + whole + end
        n = text.splitlines().index(whole.rstrip()) + 1
        code, problems = self.problems({"q.vard": text}, "q.vard")
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"q.vard:{n}: this line states what line {n - 1} states"]
        )
        code, out = self.scenarios(
            {"q.vard": model + short + start + whole + end}, "q.vard"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass", out)
        two = '    given named(absent) == false\n    given named("absent") == true\n'
        code, problems = self.problems(
            {"q.vard": model + start + "    " + whole.strip() + "\n" + two + end},
            "q.vard",
        )
        self.assertEqual((code, problems), (0, []))

    def test_a_default_that_a_line_cannot_compute_or_that_is_absent(self):
        # A computed default stays out of the row, and so does an optional field
        # whose default is absent, so that `absent` stays apart from "absent".
        decl = (
            "struct Point:\n    x: int\n    y: int = 1 + 1\n    note: text? = absent\n\n"
            "describe H:\n    host ok(v: set[Point]): bool\n\n"
        )
        rows = (
            "    given ok({Point(x: 1)}) == true\n",
            (
                '    given ok({Point(x: 1), Point(x: 1, note: "absent")}) == false\n'
                '    given ok({Point(x: 1, note: "absent")}) == true\n'
            ),
        )
        for lines in rows:
            with self.subTest(lines):
                text = QUALIFIED.replace("event keep", decl + "event keep") + (
                    'scenario "Keep":\n    given items == {pen}\n'
                    + lines
                    + "    when keep(1) by staff\n    then after.items == {pen}\n"
                )
                code, problems = self.problems({"q.vard": text}, "q.vard")
                self.assertEqual((code, problems), (0, []))
                code, out = self.scenarios({"q.vard": text}, "q.vard")
                self.assertEqual(code, 0, out)

    def test_an_absent_argument_of_a_record_whose_identity_is_a_record(self):
        # The identity of Cycle leads back to Cycle; an absent argument has none to
        # follow, and two lines of it name one row.
        model = QUALIFIED.replace(
            "entity Item:",
            "entity Cycle:\n    parent: Cycle identity\n\nentity Item:",
        ).replace(
            "state items: set[Item]\n",
            "state items: set[Item]\n\nhost ok(v: Cycle?): bool\n",
        )
        lines = "    given ok(absent) == false\n    given ok(absent) == true\n"
        text = (
            model
            + 'scenario "Keep":\n    given items == {pen}\n'
            + lines
            + "    when keep(1) by staff\n    then after.items == {pen}\n"
        )
        n = text.splitlines().index("    given ok(absent) == true") + 1
        code, problems = self.problems({"q.vard": text}, "q.vard")
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"q.vard:{n}: this line states what line {n - 1} states"]
        )

    def test_a_scenario_reads_a_state_through_its_description(self):
        # Each line reads `Probe.items` as `items`; none is dropped (§11).
        right = (
            'scenario "The state stays":\n'
            "    given Probe.items == {pen}\n"
            "    when keep(1) by staff\n"
            "    then after.Probe.items == {pen}\n"
            "    never after.Probe.items == {}\n"
            "    refused missing if Probe.items == {}\n"
        )
        code, out = self.scenarios({"q.vard": QUALIFIED + right}, "q.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 3 of 3 lines pass", out)
        for wrong in (
            "    then after.Probe.items == {}\n",
            "    never after.Probe.items == {pen}\n",
            "    refused missing if Probe.items == {pen}\n",
        ):
            with self.subTest(wrong):
                good = {
                    "then": "    then after.Probe.items == {pen}\n",
                    "never": "    never after.Probe.items == {}\n",
                    "refused": "    refused missing if Probe.items == {}\n",
                }[wrong.split()[0]]
                code, out = self.scenarios(
                    {"q.vard": QUALIFIED + right.replace(good, wrong)}, "q.vard"
                )
                self.assertEqual(code, 1, out)
                self.assertIn(wrong.strip(), "\n".join(failed_lines(out)), out)

    def test_a_decimal_spelling_of_a_whole_number_is_an_int(self):
        text = (SHARED + DELETES).replace(
            "when delete_customer(id: 1) by staff",
            "when delete_customer(id: 1.0) by staff",
        )
        code, out = self.run_emails(text)
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 scenarios pass", out)

    def test_a_problem_of_a_shared_line_is_reported_once(self):
        shared = SHARED.replace("given customers ==", "given clients ==")
        files = {"emails.vard": EMAILS + shared + DELETES}
        code, problems = self.problems(files, "emails.vard")
        self.assertEqual(code, 1)
        at = [p for p in problems if p.startswith("emails.vard:28:")]
        self.assertEqual(len(at), 1, problems)

    def test_a_shared_line_needs_a_scenario_of_an_event(self):
        code, problems = self.problems({"emails.vard": EMAILS + SHARED}, "emails.vard")
        self.assertEqual(code, 1)
        self.assertEqual(
            problems,
            [
                (
                    "emails.vard:28: a `given` line outside a scenario is stated by "
                    "every scenario of an event and every journey with a check in its file, and this file has none"
                )
            ],
        )

    def test_a_shared_line_brings_a_state_the_event_does_not_read(self):
        base = BASE.replace(
            "state items: set[Item]\n",
            "state items: set[Item]\n\nentity Mark:\n    id: int identity\n\n"
            "state marks: set[Mark]\n",
        )
        child = (
            IMPORTING.replace(
                "import Item, items, touch", "import Item, items, touch, Mark, marks"
            ).replace(
                'scenario "Touch":', 'given marks == {Mark(id: 1)}\n\nscenario "Touch":'
            )
            + '    then after.items["a"] == new\n'
        )
        code, out = self.scenarios(
            {"base.vard": base, "child.vard": child}, "child.vard"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 lines pass", out)

    def test_a_shared_line_of_an_imported_file_is_reported_in_that_file(self):
        files = {
            "emails.vard": EMAILS + SHARED,
            "wrapper.vard": 'from "emails.vard" import Emails\n\ndescribe Wrapper\n',
        }
        code, problems = self.problems(files, "wrapper.vard")
        self.assertEqual(code, 1)
        self.assertEqual(
            problems,
            [
                (
                    "emails.vard:28: a `given` line outside a scenario is stated by "
                    "every scenario of an event and every journey with a check in its file, and this file has none"
                )
            ],
        )


class ImportedEvents(Case):
    """A scenario runs an event that its file imports, and only `vard scenarios` does."""

    def files(self, lines: str, base: str = BASE) -> dict[str, str]:
        return {"base.vard": base, "child.vard": IMPORTING + lines}

    def test_each_line_runs_against_the_event(self):
        code, out = self.scenarios(
            self.files(
                """    then after.items["a"] == new
    never after.items["a"] == old
    refused missing if id == "z"
    refused denied if missing actor
"""
            ),
            "child.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 lines pass", out)

    def test_a_wrong_postcondition_fails_the_stated_result(self):
        base = BASE.replace("with (label: label)", 'with (label: "other")')
        code, out = self.scenarios(
            self.files('    then after.items["a"] == new\n', base), "child.vard"
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ['then after.items["a"] == new'])

    def test_a_refusal_with_another_code_fails(self):
        code, out = self.scenarios(
            self.files(
                """    then after.items["a"] == new
    refused denied if id == "z"
"""
            ),
            "child.vard",
        )
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), ['refused denied if id == "z"'])

    def test_a_code_of_the_scenarios_file_does_not_change_the_events_order(self):
        base = BASE.replace(
            "    missing blocked\n", "    missing blocked\n    bad blocked\n"
        ).replace("else missing\n", 'else missing\n        id != "z"  else bad\n')
        child = IMPORTING.replace(
            "describe Child\n",
            "describe Child\n\ncodes:\n    other blocked\n    missing blocked\n",
        )
        code, out = self.scenarios(
            {
                "base.vard": base,
                "child.vard": child
                + """    then after.items["a"] == new
    refused missing if id == "z"
""",
            },
            "child.vard",
        )
        self.assertEqual(code, 0, out)

    def test_a_code_that_neither_file_declares_is_a_problem(self):
        code, out = self.scenarios(
            self.files(
                """    then after.items["a"] == new
    refused nothing if id == "z"
"""
            ),
            "child.vard",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("undeclared code nothing", out)

    def test_a_state_of_the_scenarios_file_with_the_events_state_name_stops_the_run(
        self,
    ):
        child = """from "base.vard" import touch

describe Child

codes:
    no_note blocked

contract child
    actors: staff
    default deny: no_note
    events: note

entity Note:
    id: text identity
    words: text

state items: set[Note]

event note(id: text) by staff:
    requires:
        exists before.items[id]  else no_note

let n = Note(id: "a", words: "w")

scenario "Touch":
    given items == {n}
    when touch(id: "a", label: "new") by staff
    then admitted
"""
        code, out = self.scenarios(
            {"base.vard": BASE, "child.vard": child}, "child.vard"
        )
        self.assertEqual(code, 2, out)
        self.assertIn(
            "child.vard:17: a state named items is also declared in base.vard, line 16",
            out,
        )

    def test_another_command_does_not_see_the_event(self):
        files = self.files('    then after.items["a"] == new\n')
        code, said = self.asks(files, "child.vard", "touch")
        self.assertNotEqual(code, 0, said)
        self.assertIn("the model declares no event touch", said)

    def test_a_project_counts_the_stated_result_of_an_imported_event(self):
        files = {
            **self.files('    then after.items["a"] == new\n'),
            "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["base.vard"]\nfiles = ["*.vard"]\n',
        }
        code, out = self.scenarios(files)
        self.assertEqual(code, 0, out)
        self.assertNotIn(EventsWithoutAStatedResult.HEADING, out)


class Commands(Case):
    def test_a_project_without_scenarios_runs_none(self):
        files = {
            "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\nfiles = ["*.vard"]\n',
            "a.vard": "describe A\n",
        }
        code, out = self.scenarios(files)
        self.assertEqual(code, 0, out)
        self.assertIn("0 of 0 scenarios pass", out)

    def test_a_file_without_scenarios_is_a_problem(self):
        code, out = self.scenarios({"a.vard": "describe A\n"}, "a.vard")
        self.assertEqual(code, 2, out)
        self.assertIn("holds no scenario", out)

    def test_mutate_needs_a_markdown_file(self):
        code, _, err = self.run_in(
            {"a.vard": "describe A\n"}, ".", "scenarios", "--mutate", "a.vard"
        )
        self.assertEqual(code, 2)
        self.assertIn("--mutate needs a Markdown scenario file", err)

    def test_a_scenario_is_a_declaration_of_any_file(self):
        code, problems = self.problems(
            {"a.vard": 'describe A\n\nscenario "x":\n    then no findings\n'}, "a.vard"
        )
        self.assertEqual((code, problems), (0, []))


class Continuation(unittest.TestCase):
    def joined(self, *lines: str) -> list[str]:
        return [line for line in join_continuations(list(lines))[0] if line]

    def test_then_after_an_open_if_continues(self):
        self.assertEqual(len(self.joined("let a = if b", "then 1 else 2")), 1)

    def test_then_indented_deeper_starts_a_line(self):
        self.assertEqual(len(self.joined("    sends: a()", "        then b()")), 2)

    def test_then_at_the_same_indent_starts_a_line(self):
        self.assertEqual(len(self.joined("    when a()", "    then b == 1")), 2)

    def test_then_under_a_header_starts_a_line(self):
        self.assertEqual(len(self.joined('scenario "x":', "    then no findings")), 2)


if __name__ == "__main__":
    unittest.main()
