"""`vard drive --cases` runs the cases of a project's interface against an implementation
(docs/cli.md).

tests/fixtures/crm implements no interface. Its perform command, in drive/crm.py, stands
for one: it sends the attempt that the case's element must send. Each test runs the
project's cases against a copy of it: as written, with one fault in the implementation or
in the perform command, or with a command that breaks the run.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from test_drive import (
    ALL,
    APP,
    CREATE,
    DELETE,
    FAULTS,
    MOVE,
    MOVES,
    NAMED,
    RESET,
    TOML,
    Case,
    failing,
    mark,
)
from test_model_scenarios import ACTIONS, SCENARIOS, SCREENS, crm, replaced

from vard import drive
from vard.notation import NOTATION

SENT = '    return send({"host": case["host"], "attempt": attempt})\n'
PRINTED = "        json.dump(perform(given), sys.stdout)\n"
BOARD = f"{SCREENS}:55: PipelineBoard, on_drop"
DELETE_BUTTON = f"{SCREENS}:35: button, sends"
SUMMARY = "5 of 5 scenarios pass; 7 of 7 cases pass\n"
STORED = '    if "shown" in case:\n        load({"state": case["state"], "host": case["host"]})\n'
STALE = (
    f"      {DELETE_BUTTON}\n"
    f"      {SCENARIOS}:26: refused customer_missing if before.customers == {{grace}}\n"
    "          failed: "
)


def only(event: str, then: str) -> str:
    """The end of the perform command, with another end for the cases of one event."""
    return f'    if sends["event"] == "{event}":\n        {then}\n{SENT}'


class CasesOf(Case):
    def cases(self, files: dict[str, str], *args: str) -> tuple[int, str]:
        return self.drive(files, "--cases", *args)

    def performer(self, old: str, new: str) -> dict[str, str]:
        """The project with one change to its implementation or its commands."""
        return replaced(crm(), APP, old, new)


class Conforming(CasesOf):
    def test_every_case_passes(self):
        # Five admitted cases, and the cases of the two `refused` lines that give one:
        # the delete button sends from a view of a state that still holds the customer,
        # and the board sends a move without an actor.
        code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), dict.fromkeys(ALL, "PASS"))
        self.assertIn(SUMMARY, out)

    def test_the_perform_command_gets_the_elements_and_the_case(self):
        code, printed, _ = self.run_in(crm(), ".", "cases")
        self.assertEqual(code, 0)
        plan = json.loads(printed)
        ran = [
            case
            for case in plan["cases"]
            if case["outcome"] == "admitted" or "deviation" in case
        ]
        given: list[dict] = []
        command = drive._Run.command

        def recorded(self, name, argv, document):
            # The steps of the journeys follow the cases (test_drive_journey_cases.py).
            if name == "perform" and "scenario" in document["case"]:
                given.append(document)
            return command(self, name, argv, document)

        with mock.patch.object(drive._Run, "command", recorded):
            code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        self.assertEqual([document["case"] for document in given], ran)
        for document in given:
            self.assertEqual(sorted(document), ["case", "elements"])
            self.assertEqual(document["elements"], plan["elements"])
        self.assertEqual([case["outcome"] for case in ran].count("refused"), 2)
        self.assertEqual(ran[-1]["deviation"], {"line": 35, "changed": "actor"})
        self.assertNotIn("actor", ran[-1]["sends"])

    def test_a_refused_case_that_answers_with_a_code_is_not_run(self):
        # The plan has 15 cases, and 8 of them answer with a code.
        _, printed, _ = self.run_in(crm(), ".", "cases")
        self.assertEqual(len(json.loads(printed)["cases"]), 15)
        code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        self.assertIn(SUMMARY, out)

    def test_the_run_lists_the_codes_that_no_line_reaches(self):
        code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        listed = out.split("Codes that no `refused` line reaches through the element:")
        self.assertEqual(len(listed), 2, out)
        both = "customer_missing, not_permitted"
        new, edit = f"{SCREENS}:40: NewCustomerForm", f"{SCREENS}:47: EditCustomerForm"
        self.assertEqual(
            listed[1].splitlines()[1:],
            [
                f"   {SCREENS}:20: button, sends reset_customers: not_permitted",
                # A line reaches customer_missing through the delete button.
                f"   {DELETE_BUTTON} delete_customer: not_permitted",
                f"   {new}, sends create_customer: not_permitted",
                f"   {edit}, sends update_customer: {both}",
                # A line reaches not_permitted through the board.
                f"   {BOARD} move_customer: customer_missing",
            ],
        )

    def test_a_line_that_reaches_every_code_leaves_no_entry(self):
        line = (
            '    refused customer_missing if id == "missing"\n    refused not_permitted'
        )
        files = replaced(
            crm(),
            SCENARIOS,
            line,
            '    refused customer_missing if before.customers["c1"].stage == "demo"\n'
            "    refused not_permitted",
        )
        code, out = self.cases(files)
        # The model admits the attempt on that state, so the case of the line fails,
        # and the board has no code that no line reaches.
        self.assertEqual(code, 1, out)
        self.assertNotIn("PipelineBoard, on_drop move_customer:", out)
        self.assertIn(
            "the model does not refuse the attempt with customer_missing", out
        )

    def test_two_events_of_one_name_are_two_events(self):
        # One slot sends `ping` of A and `ping` of B. Only A's scenario has a line that
        # reaches `denied`, so the code stays unreached for B's event.
        model = (
            'describe {0} as Root from "root.vard"\n\ncontract {1}\n    actors: {2}\n'
            "    default deny: denied\n    events: ping\n\nevent ping() by {2}:\n"
            '    ensures:\n        true\n\nscenario "{1}":\n    when ping() by {2}\n'
            "    then admitted\n"
        )
        commands = (
            "import json, sqlite3, sys\n\ngiven = json.load(sys.stdin)\n"
            'if sys.argv[1] == "load":\n    sqlite3.connect("db.sqlite").close()\n'
            "else:\n"
            '    sent = "actor" in given["case"]["sends"]\n'
            '    print(json.dumps({"response": {}} if sent else {"refused": "denied"}))\n'
        )
        files = {
            "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["root.vard"]\nfiles = ["*.vard"]\n\n[drive]\n'
            'map = "state.toml"\nload = ["python3", "commands.py", "load"]\n'
            'send = ["python3", "commands.py", "send"]\n'
            'perform = ["python3", "commands.py", "perform"]\nsqlite = "db.sqlite"\n',
            "state.toml": "[states]\n",
            "commands.py": commands,
            "root.vard": "describe Root\n\ncodes:\n    denied blocked\n",
            "a.vard": model.format("A", "a", "user")
            + "    refused denied if missing actor\n",
            "b.vard": model.format("B", "b", "other"),
            "ui.vard": 'from "a.vard" import A\nfrom "b.vard" import B\n\n'
            'describe UI as Root from "root.vard"\n\nelement menu:\n'
            "    title: text main\n    sends: list[event]\n\nmenu Go:\n"
            '    title: "Go"\n    sends: [A.ping(), B.ping()]\n',
        }
        code, out = self.cases(files)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), {"a": "PASS", "b": "PASS"})
        self.assertIn("2 of 2 scenarios pass; 3 of 3 cases pass\n", out)
        listed = out.split("through the element:\n")[1].splitlines()
        self.assertEqual(listed, ["   ui.vard:10: Go, sends ping: denied"])

    def test_the_run_counts_the_events_without_a_case(self):
        scenario = crm()[SCENARIOS].split('scenario "Resetting')[0]
        code, out = self.cases({**crm(), SCENARIOS: scenario})
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 scenarios pass; 6 of 6 cases pass\n", out)
        self.assertIn(
            "\n1 event that an element sends has no case; `vard cases` gives each "
            "reason\n",
            out,
        )

    def test_a_case_whose_transition_does_not_lower_is_not_run(self):
        rule = "        after.customers == seed_customers\n"
        unlowered = (
            "        some(c in before.customers where "
            'count({c with (name: "x")}) >= 0) or true\n'
        )
        code, out = self.cases(replaced(crm(), ACTIONS, rule, rule + unlowered))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), self.only("SKIP", RESET))
        self.assertIn("so the transition cannot be checked", out)
        self.assertIn("4 of 5 scenarios pass; 6 of 7 cases pass; 1 not run\n", out)


class Faults(CasesOf):
    """A fault of the implementation, or of the interface, fails the cases of its event,
    and no other."""

    def test_each_fault_of_the_implementation_fails_its_scenario(self):
        for fault, (scenario, old, new) in FAULTS.items():
            with self.subTest(fault):
                code, out = self.cases(self.performer(old, new))
                self.assertEqual(code, 1, out)
                self.assertEqual(self.marks(out), self.only("FAIL", scenario))
                self.assertIn("failed: does not conform: admitted; mismatch at", out)

    def test_a_failed_case_names_its_element_and_its_line(self):
        code, out = self.cases(self.performer(*FAULTS["a move of every customer"][1:]))
        self.assertEqual(code, 1, out)
        self.assertIn(
            f"      {BOARD}\n"
            f'      {SCENARIOS}:30: when move_customer(id: "c1", stage: "proposal") '
            "by user\n",
            out,
        )
        # The case of its `refused` line is not run.
        self.assertIn(
            f"      {BOARD}\n"
            f"      {SCENARIOS}:35: refused not_permitted if missing actor\n"
            "          not run: the correct case did not pass\n",
            out,
        )
        self.assertIn("4 of 5 scenarios pass; 5 of 7 cases pass; 1 not run\n", out)

    def test_a_case_at_a_line_known_to_fail_passes_the_run(self):
        # A `never` line has no case, so its mark names no line of this run.
        marks = [mark(MOVE, "ROAD-06"), mark(MOVE, "ROAD-07", NAMED)]
        files = self.performer(*FAULTS["a move of every customer"][1:])
        code, out = self.cases(failing(files, *marks))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), self.only("KNOWN", MOVE))
        self.assertIn(
            f"      {BOARD}\n"
            f'      {SCENARIOS}:30: when move_customer(id: "c1", stage: "proposal") '
            "by user\n          known to fail: ROAD-06; does not conform: ",
            out,
        )
        self.assertIn(
            "4 of 5 scenarios pass; 5 of 7 cases pass; 1 known to fail; 1 not run\n",
            out,
        )
        code, out = self.cases(failing(crm(), *marks))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn("passed unexpectedly: [[drive.failing]] gives it", out)

    def test_an_interface_that_sends_another_attempt(self):
        another = only(
            "move_customer", 'attempt["args"] = {**attempt["args"], "stage": "closed"}'
        )
        code, out = self.cases(self.performer(SENT, another))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn("failed: does not conform: admitted; mismatch at", out)

    def test_a_problem_of_the_interface_fails_the_case(self):
        shown = only(
            "delete_customer",
            'return {**send({"attempt": attempt}), "problems": '
            '["the table still shows Ada Lovelace", "the page shows no toast"]}',
        )
        code, out = self.cases(self.performer(SENT, shown))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", DELETE))
        self.assertIn(
            f"      {DELETE_BUTTON}\n"
            f'      {SCENARIOS}:23: when delete_customer(id: "c1") by user\n'
            "          failed: the table still shows Ada Lovelace; the page shows no "
            "toast\n",
            out,
        )

    def test_a_problem_stands_beside_what_the_check_finds(self):
        both = only(
            "delete_customer",
            'return {"refused": "NOT_FOUND", "problems": ["the page shows no toast"]}',
        )
        code, out = self.cases(self.performer(SENT, both))
        self.assertEqual(code, 1, out)
        self.assertIn(
            "failed: the implementation refused the attempt with NOT_FOUND; does not "
            "conform: admitted; mismatch at",
            out,
        )
        self.assertIn("; the page shows no toast\n", out)

    def test_an_interface_that_gives_no_outcome(self):
        nothing = only(
            "delete_customer", 'return {"problems": ["the page has no button Delete"]}'
        )
        code, out = self.cases(self.performer(SENT, nothing))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", DELETE))
        # No transition is judged.
        self.assertIn("          failed: the page has no button Delete\n", out)

    def test_an_empty_list_of_problems_states_none(self):
        none = SENT.replace("send(", '{"problems": [], **send(').replace(")\n", ")}\n")
        code, out = self.cases(self.performer(SENT, none))
        self.assertEqual(code, 0, out)
        self.assertIn(SUMMARY, out)

    def test_a_refusal_in_other_words_than_the_code_s(self):
        words = only("move_customer", 'return {"refused": "NOPE"}')
        files = self.performer(SENT, words)
        # The admitted case of the board must pass, so only the attempt without an
        # actor is refused in other words.
        files = replaced(
            files,
            APP,
            'if sends["event"] == "move_customer":',
            'if sends["event"] == "move_customer" and "actor" not in sends:',
        )
        code, out = self.cases(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", MOVE))
        self.assertIn(
            "failed: the implementation refused the attempt with NOPE, and the text of "
            "not_permitted is FORBIDDEN",
            out,
        )
        self.assertIn("4 of 5 scenarios pass; 6 of 7 cases pass\n", out)

    def test_a_problem_fails_the_case_of_a_refused_line(self):
        shown = only(
            "move_customer",
            'return {**send({"attempt": attempt}), "problems": '
            '["the card is not in its column"] if "actor" not in sends else []}',
        )
        code, out = self.cases(self.performer(SENT, shown))
        self.assertEqual(code, 1, out)
        self.assertIn(
            f"      {SCENARIOS}:35: refused not_permitted if missing actor\n"
            "          failed: the card is not in its column\n",
            out,
        )


class StaleView(CasesOf):
    """The case of a `refused` line whose state lacks the record of the element's row: the
    interface shows the scenario's state, and the implementation holds the line's."""

    def stale(self, files: dict[str, str], why: str) -> None:
        """Only the case of the line fails, and its admitted case passes."""
        code, out = self.cases(files)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), self.only("FAIL", DELETE))
        self.assertIn(STALE + why, out)
        self.assertIn("4 of 5 scenarios pass; 6 of 7 cases pass\n", out)

    def test_the_state_that_the_interface_shows_is_loaded(self):
        ran: list[tuple[str, dict]] = []
        command = drive._Run.command

        def recorded(self, name, argv, document):
            ran.append((name, document))
            return command(self, name, argv, document)

        with mock.patch.object(drive._Run, "command", recorded):
            code, out = self.cases(crm())
        self.assertEqual(code, 0, out)
        (at,) = [
            index
            for index, (name, document) in enumerate(ran)
            if name == "perform" and "shown" in document["case"]
        ]
        case = ran[at][1]["case"]
        # Vard loads what the interface shows. The perform command stores the state that
        # the attempt meets, so Vard runs no load of it.
        self.assertEqual(ran[at - 1], ("load", case["shown"]))
        self.assertEqual(sorted(case["shown"]["state"]["customers"]), ["c1", "c2"])
        self.assertEqual(sorted(case["state"]["customers"]), ["c2"])
        self.assertNotIn(("load", {"state": case["state"], "host": case["host"]}), ran)

    def test_the_load_of_the_state_that_the_interface_shows_is_read_back(self):
        _, printed, _ = self.run_in(crm(), ".", "cases")
        ran = [
            case
            for case in json.loads(printed)["cases"]
            if case["outcome"] == "admitted" or "deviation" in case
        ]
        (at,) = [index for index, case in enumerate(ran) if "shown" in case]
        loads = 0
        command = drive._Run.command

        def dropped(self, name, argv, document):
            # Each case that runs has one load. The load of this case drops a record.
            nonlocal loads
            if name == "load":
                loads += 1
                if loads == at + 1:
                    kept = dict(document["state"]["customers"])
                    del kept["c1"]
                    document = {**document, "state": {"customers": kept}}
            return command(self, name, argv, document)

        with mock.patch.object(drive._Run, "command", dropped):
            code, out = self.cases(crm())
        # The interface would show another state than the case states, so the case is
        # not checked, though the perform command then stores the line's state and the
        # implementation refuses the attempt.
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), self.only("ERROR", DELETE))
        self.assertIn(
            STALE.replace("failed: ", "not checked: ")
            + "the state read after the load is not the scenario's: customers lacks ",
            out,
        )

    def test_a_perform_command_that_stores_no_state(self):
        # The attempt meets the state that the interface shows, which holds the customer.
        self.stale(
            self.performer(STORED, ""), "the implementation accepted the attempt\n"
        )

    def test_an_implementation_that_accepts_the_attempt(self):
        event = "def delete_customer(conn: sqlite3.Connection, id: str) -> dict:\n"
        files = self.performer(event + "    existing(conn, id)\n", event)
        self.stale(files, "the implementation accepted the attempt\n")

    def test_an_implementation_that_changes_the_state_while_it_refuses(self):
        refusal = '        raise Refused("NOT_FOUND")\n'
        emptied = (
            '        conn.execute("delete from customers")\n        conn.commit()\n'
        )
        self.stale(
            self.performer(refusal, emptied + refusal),
            "does not conform: not admitted (refused customer_missing (blocked): ",
        )

    def test_the_case_is_not_run_when_its_admitted_case_did_not_pass(self):
        code, out = self.cases(
            self.performer(*FAULTS["a deletion of every customer"][1:])
        )
        self.assertEqual(code, 1, out)
        self.assertIn(
            STALE.replace("failed: ", "not run: the correct case did not pass\n"), out
        )


class NotChecked(CasesOf):
    """A case that could not be checked never passes, and the run exits 2."""

    def unchecked(self, files: dict[str, str], why: str, marks: dict | None = None):
        code, out = self.cases(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), marks or dict.fromkeys(ALL, "ERROR"))
        self.assertIn(f"not checked: {why}", out)
        return out

    def problem(self, files: dict[str, str], why: str, *args: str) -> None:
        code, out, err = self.run_in(files, ".", "drive", "--cases", *args)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(why, err)

    def test_a_perform_command_that_fails(self):
        files = self.performer(PRINTED, '        sys.exit("no browser")\n')
        out = self.unchecked(files, "the perform command exited with 1: no browser")
        self.assertIn(
            "0 of 5 scenarios pass; 0 of 7 cases pass; 5 not checked; 2 not run\n", out
        )

    def test_a_perform_command_that_does_not_start(self):
        files = replaced(
            crm(),
            TOML,
            'perform = ["python3", "drive/crm.py", "perform"]',
            'perform = ["no-such-program-of-vard"]',
        )
        self.unchecked(files, "the perform command did not run: ")

    def test_an_answer_that_is_not_the_answer(self):
        whose = "the answer of the perform command"
        answers = {
            'print("done")': f"{whose} is not JSON",
            'json.dump({"host": {}}, sys.stdout)': f"{whose} holds exactly one of "
            "`response` and `refused`, or a problem",
            'json.dump({"problems": []}, sys.stdout)': f"{whose} holds exactly one of "
            "`response` and `refused`, or a problem",
            'json.dump({**perform(given), "refused": "no"}, sys.stdout)': f"{whose} "
            "holds exactly one of `response` and `refused`",
            'json.dump({**perform(given), "problems": "none"}, sys.stdout)': "`problems` "
            f"of {whose} lists the ways",
            'json.dump({**perform(given), "problems": [1]}, sys.stdout)': "`problems` "
            f"of {whose} lists the ways",
            'json.dump({**perform(given), "shown": {}}, sys.stdout)': f"{whose} has no "
            "shown",
            'json.dump({"problems": ["no button"], "host": {}}, sys.stdout)': f"{whose} "
            "states no outcome, and so no `host` and no `effects`",
            'json.dump({"problems": ["no button"], "effects": []}, sys.stdout)': f"{whose}"
            " states no outcome, and so no `host` and no `effects`",
        }
        for printed, why in answers.items():
            with self.subTest(printed):
                self.unchecked(self.performer(PRINTED, f"        {printed}\n"), why)

    def test_the_send_command_lists_no_problems(self):
        answer = "        json.dump(send(given), sys.stdout)\n"
        files = self.performer(
            answer, '        json.dump({**send(given), "problems": []}, sys.stdout)\n'
        )
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertIn(
            "not checked: the answer of the send command has no problems", out
        )

    def test_a_case_not_checked_outweighs_a_case_that_fails(self):
        files = self.performer(
            '    return {"new_id": new_id}\n', '    return {"new_id": 5}\n'
        )
        files = replaced(
            files,
            APP,
            MOVES,
            '    conn.execute("update customers set stage = ?", (stage,))\n',
        )
        code, out = self.cases(files)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), {**self.only("ERROR", CREATE), MOVE: "FAIL"})
        self.assertIn(
            "3 of 5 scenarios pass; 4 of 7 cases pass; 1 not checked; 1 not run\n", out
        )

    def test_a_crash_of_the_run_is_not_a_difference(self):
        with mock.patch("vard.app_evaluator.verify", side_effect=RuntimeError("boom")):
            self.unchecked(crm(), "RuntimeError: boom")

    def test_a_crash_before_the_cases_is_not_a_difference(self):
        with mock.patch("vard.drive.planned", side_effect=RuntimeError("boom")):
            code, out, err = self.run_in(crm(), ".", "drive", "--cases")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: could not check: RuntimeError: boom\n")

    def test_a_project_without_a_perform_command(self):
        files = replaced(
            crm(), TOML, 'perform = ["python3", "drive/crm.py", "perform"]\n', ""
        )
        self.problem(files, "vard: vard.toml:1: no perform in [drive]; it names the")

    def test_a_project_without_drive(self):
        files = crm()
        files[TOML] = files[TOML].split("[drive]")[0]
        self.problem(files, "vard: vard.toml:1: no [drive] in vard.toml")

    def test_a_project_without_a_case_and_without_a_journey_with_a_check(self):
        files = crm()
        del files[SCENARIOS]
        del files["specs/journeys.vard"]
        self.problem(
            files,
            "vard: vard.toml:1: the plan of the project holds no case, and no listed "
            "file holds a journey with a check; `vard cases` gives the reason of each "
            "event",
        )

    def test_a_file_that_does_not_check_gives_no_run(self):
        when = 'when delete_customer(id: "c1") by user'
        files = replaced(crm(), SCENARIOS, when, when.replace("user", "nobody"))
        self.problem(files, f"vard: {SCENARIOS}:23: nobody is not a declared actor")

    def test_a_map_without_the_state(self):
        code, out = self.cases({**crm(), "drive/state.toml": ""})
        self.assertEqual(code, 2, out)
        self.assertEqual(self.marks(out), {})
        self.assertIn("states.customers must give the state's query", out)
        self.assertIn("0 of 0 scenarios pass; 0 of 0 cases pass", out)

    def test_the_cases_take_no_file(self):
        code, out = self.cases(crm(), SCENARIOS)
        self.assertEqual(
            (code, out),
            (2, "vard: --cases runs the cases of the project, and takes no file\n"),
        )


if __name__ == "__main__":
    unittest.main()


SITES = Path(__file__).resolve().parent / "fixtures" / "sites"
SITES_APP = "drive/sites.py"
WITH_TITLE = "An editor adds a site with a title"
WITHOUT_TITLE = "An editor adds a site without a title"
REMOVES = "An editor removes a note"
ADDS = "An editor adds a note"
EVERY_SITE = {REMOVES: "PASS", ADDS: "PASS", WITH_TITLE: "PASS", WITHOUT_TITLE: "PASS"}
STORES = '    sites[site] = {} if title is None else {"title": title}\n'
CHECKS = '            if value == "" and rest[0] in required:\n'
PERFORMS = '    return send({"attempt": attempt})\n'


def sites() -> dict[str, str]:
    """tests/fixtures/sites: a form that sends fields of its draft, and the page of a
    site, whose parameter no argument of the notes' events decides."""
    return {
        str(path.relative_to(SITES)): path.read_text()
        for path in SITES.rglob("*")
        # `vard drive`, run in the fixture by a person, leaves its store there.
        if path.is_file() and path.name != "sites.json"
    }


class Sites(CasesOf):
    """The cases of tests/fixtures/sites. Its perform command opens the page of the site
    `alpha` where the runner chooses the site, fills a form from the values that the
    path gives the draft, and stops the submit of a required field that is empty."""

    def test_every_case_passes(self):
        # Four admitted cases, and six `refused` lines: the interface itself stops the
        # attempt of the line that empties the site, and the button that removes a note
        # sends from a view of a state that still holds the note.
        code, out = self.cases(sites())
        self.assertEqual(code, 0, out)
        self.assertEqual(self.marks(out), EVERY_SITE)
        self.assertIn("4 of 4 scenarios pass; 10 of 10 cases pass\n", out)

    def test_the_perform_command_chooses_the_parameter_of_the_page(self):
        given: list[dict] = []
        command = drive._Run.command

        def recorded(self, name, argv, document):
            if name == "perform":
                given.append(document)
            return command(self, name, argv, document)

        with mock.patch.object(drive._Run, "command", recorded):
            code, out = self.cases(sites())
        self.assertEqual(code, 0, out)
        starts = {
            document["case"]["sends"]["event"]: document["case"]["path"][0]
            for document in given
        }
        self.assertEqual(
            starts["remove_note"]["parameters"], {"site": {"runner": True}}
        )
        self.assertEqual(starts["add_note"]["parameters"], {"site": {"runner": True}})
        self.assertNotIn("parameters", starts["add_site"])

    def test_an_implementation_that_adds_a_wrong_note_fails_only_its_case(self):
        right = '    store["notes"][note] = {"body": body}\n'
        wrong = '    store["notes"][note] = {"body": body.upper()}\n'
        code, out = self.cases(replaced(sites(), SITES_APP, right, wrong))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), {**EVERY_SITE, ADDS: "FAIL"})
        self.assertIn("does not conform: admitted; mismatch at specs/notes.vard", out)

    def test_an_implementation_that_adds_a_wrong_record_fails(self):
        wrong = '    sites[site] = {"title": title or ""}\n'
        code, out = self.cases(replaced(sites(), SITES_APP, STORES, wrong))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.marks(out), {**EVERY_SITE, WITHOUT_TITLE: "FAIL"})
        self.assertIn("does not conform: admitted; mismatch at specs/sites.vard", out)

    def test_a_form_that_sends_the_empty_field_passes_on_the_implementation_s_refusal(
        self,
    ):
        # Without its own check, the form sends the attempt, and the implementation
        # refuses it with the code of the line.
        code, out = self.cases(
            replaced(sites(), SITES_APP, CHECKS, "            if False:\n")
        )
        self.assertEqual(code, 0, out)
        self.assertIn("10 of 10 cases pass\n", out)

    def test_an_interface_that_stops_an_admitted_attempt_fails(self):
        stops = '    return {"stopped": True}\n'
        code, out = self.cases(replaced(sites(), SITES_APP, PERFORMS, stops))
        self.assertEqual(code, 1, out)
        self.assertIn(
            "failed: the interface stopped the attempt before it sent it; does not "
            "conform: admitted; mismatch at specs/sites.vard:31",
            out,
        )
        # A `refused` line follows its admitted case, so it is not run.
        self.assertIn("not run: the correct case did not pass", out)

    def test_a_stopped_attempt_must_leave_the_state_as_it_was(self):
        # The perform command stores the site and then says that the form stopped it.
        stores = (
            '    if attempt["args"].get("site") == "alpha":\n'
            '        STORE.write_text(json.dumps({**stored(), "sites": {"x": {}}}))\n'
            '        return {"stopped": True}\n' + PERFORMS
        )
        code, out = self.cases(replaced(sites(), SITES_APP, PERFORMS, stores))
        self.assertEqual(code, 1, out)
        self.assertIn(
            'specs/sites_scenarios.vard:9: refused site_on_list if site == "alpha"\n'
            "          failed: does not conform: not admitted (refused site_on_list "
            "(blocked): specs/sites.vard:28); mismatch at specs/sites.vard:19\n",
            out,
        )

    def test_a_stopped_attempt_has_no_outcome_host_value_or_effect(self):
        for answer, why in (
            (
                '{"stopped": True, "refused": "UNNAMED"}',
                (
                    "the answer of the perform command states that the interface stopped "
                    "the attempt, and so no `refused`"
                ),
            ),
            (
                '{"stopped": False}',
                (
                    "`stopped` of the answer of the perform command is true: the "
                    "interface's own check stopped the attempt"
                ),
            ),
        ):
            with self.subTest(answer):
                files = replaced(sites(), SITES_APP, PERFORMS, f"    return {answer}\n")
                code, out = self.cases(files)
                self.assertEqual(code, 2, out)
                self.assertIn(f"not checked: {why}", out)

    def test_the_send_command_cannot_answer_stopped(self):
        sends = '        return {"refused": str(refusal)}\n'
        files = replaced(
            sites(), SITES_APP, sends, '        return {"stopped": True}\n'
        )
        code, out = self.drive(files)
        self.assertEqual(code, 2, out)
        self.assertIn("not checked: the answer of the send command has no stopped", out)
