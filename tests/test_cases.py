"""`vard cases`: the plan of the cases that a project's interface and scenarios state
(docs/cli.md). The project is tests/fixtures/crm, read as it stands or with one line
changed, and the shop example."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vard.cli import main
from vard.notation import NOTATION

ROOT = Path(__file__).resolve().parent.parent
CRM = ROOT / "tests" / "fixtures" / "crm" / "specs"
SITES = ROOT / "tests" / "fixtures" / "sites"
REACT = ROOT / "plugins" / "react" / "tests" / "example"
SHOP = ROOT / "examples/shop"
TOML = f'[project]\nnotation = {NOTATION}\nroots = ["specs/crm.vard"]\nfiles = ["specs/**/*.vard"]\n'
UI = "specs/ui.vard"
SCENARIOS = "specs/actions_scenarios.vard"

ADA = {
    "name": "Ada Lovelace",
    "company": "Analytical Engines",
    "email": "ada@example.com",
    "phone": "+1 555 0100",
    "stage": "prospect",
}
GRACE = {
    "name": "Grace Hopper",
    "company": "Compilers Inc",
    "email": "grace@example.com",
    "phone": "+1 555 0101",
    "stage": "demo",
}
ADA_KING = {**ADA, "name": "Ada King", "stage": "demo"}
# The elements from the workspace to the table of customers, with the row of Ada.
TO_ADA = [
    {"element": 1},
    {"element": 2, "slot": "content"},
    {"element": 3, "slot": "items"},
    {
        "element": 6,
        "slot": "content",
        "with": {"row": {"state": "customers", "key": "c1"}},
    },
]
NO_CONDITION = "the plan covers no condition"
ONE_FILE = (
    f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["*.vard"]\n'
)
# A model with one event, which a test completes with its elements and its scenario.
PING = """describe Demo

codes:
    denied blocked

contract app
    actors: user
    default deny: denied
    events: ping

entity Item:
    id: int identity

state items: set[Item]

element table:
    rows: collection subject
    content: list[button] main
    exposes row: item of rows

element button:
    title: text main
    sends: event
"""
BY_ID = """
event ping(id: int) by user:
    ensures:
        true
"""
ONE_ITEM = """
scenario "one":
    given items == {Item(id: 1)}
    when ping(1) by user
    then admitted
"""


class Case(unittest.TestCase):
    def run_in(self, folder: Path, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(folder)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = main(["cases", *argv])
                except SystemExit as e:
                    code = int(e.code or 0)
        finally:
            os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def project(self, *edits: tuple[str, str, str]) -> Path:
        """A copy of the fixture's specification, with each edit made: a file, a text
        that stands in it once, and the text that takes its place."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        shutil.copytree(CRM, folder / "specs")
        (folder / "vard.toml").write_text(TOML)
        for file, old, new in edits:
            path = folder / file
            text = path.read_text()
            self.assertEqual(text.count(old), 1, old)
            path.write_text(text.replace(old, new))
        return folder

    def files(self, files: dict[str, str]) -> Path:
        """A project of these files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        for name, text in files.items():
            (folder / name).write_text(text)
        return folder

    def plan_of(self, model: str) -> dict:
        """The plan of a project of one file."""
        folder = self.files({"vard.toml": ONE_FILE, "app.vard": model})
        code, out, err = self.run_in(folder)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def plan(self, *edits: tuple[str, str, str]) -> dict:
        code, out, _ = self.run_in(self.project(*edits))
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def admitted(self, plan: dict) -> list[dict]:
        return [c for c in plan["cases"] if c["outcome"] == "admitted"]

    def of(self, plan: dict, event: str) -> list[dict]:
        """The admitted cases of an event."""
        return [c for c in self.admitted(plan) if c["sends"]["event"] == event]

    def refused(self, plan: dict, event: str) -> list[dict]:
        """The refused cases of an event."""
        return [
            c
            for c in plan["cases"]
            if c["outcome"] == "refused" and c["sends"]["event"] == event
        ]

    def reason(self, event: str, *edits: tuple[str, str, str]) -> str:
        """Why an event has no case after the edits."""
        plan = self.plan(*edits)
        self.assertEqual(self.of(plan, event), [])
        found = [u["reason"] for u in plan["uncovered"] if u["event"] == event]
        self.assertEqual(len(found), 1, plan["uncovered"])
        return found[0]


class Plan(Case):
    def test_each_element_that_sends_an_event_has_the_case_of_its_scenario(self):
        code, out, err = self.run_in(self.project())
        self.assertEqual((code, err), (0, ""))
        plan = json.loads(out)
        self.assertEqual(len(plan["elements"]), 17)
        self.assertEqual(plan["uncovered"], [])
        self.assertEqual(
            [
                (c["sends"]["event"], c["path"][-1]["element"])
                for c in self.admitted(plan)
            ],
            [
                ("reset_customers", 5),
                ("delete_customer", 9),
                ("create_customer", 11),
                ("update_customer", 13),
                ("move_customer", 15),
            ],
        )

    def test_a_case_holds_the_scenario_the_state_the_path_and_the_outcome(self):
        (case,) = self.of(self.plan(), "delete_customer")
        self.assertEqual(
            case,
            {
                "scenario": {
                    "name": "Deleting a customer removes only that record",
                    "file": SCENARIOS,
                    "line": 21,
                },
                "state": {"customers": {"c1": ADA, "c2": GRACE}},
                "host": {},
                "path": [*TO_ADA, {"element": 9, "slot": "row_buttons"}],
                "sends": {
                    "slot": "sends",
                    "event": "delete_customer",
                    "arguments": {"id": "c1"},
                    "actor": "user",
                },
                "outcome": "admitted",
                "response": {},
                "after": {"customers": {"c2": GRACE}},
            },
        )

    def test_a_parameter_takes_its_record_from_the_line_that_opens_the_form(self):
        (case,) = self.of(self.plan(), "update_customer")
        self.assertEqual(
            case["path"],
            [
                *TO_ADA,
                {"element": 8, "slot": "row_buttons"},
                {
                    "element": 13,
                    "slot": "on_click",
                    "opened": True,
                    "parameters": {"c": {"state": "customers", "key": "c1"}},
                    "with": {"draft": {"value": ADA_KING}},
                },
            ],
        )
        self.assertEqual(case["sends"]["arguments"], {"id": "c1", "input": ADA_KING})
        self.assertEqual(case["after"], {"customers": {"c1": ADA_KING, "c2": GRACE}})

    def test_a_response_field_and_a_host_value_stand_in_the_case(self):
        plan = self.plan()
        (created,) = self.of(plan, "create_customer")
        self.assertEqual(created["response"], {"new_id": "c3"})
        self.assertEqual(sorted(created["after"]["customers"]), ["c1", "c2", "c3"])
        (reset,) = self.of(plan, "reset_customers")
        self.assertEqual(sorted(reset["host"]["seed_customers"]), ["c3"])

    def test_a_board_takes_the_item_and_the_column_of_the_drop(self):
        (case,) = self.of(self.plan(), "move_customer")
        self.assertEqual(
            case["path"][-1],
            {
                "element": 15,
                "slot": "content",
                "with": {
                    "item": {"state": "customers", "key": "c1"},
                    "column": {"value": "proposal"},
                },
            },
        )
        self.assertEqual(case["sends"]["slot"], "on_drop")

    def test_an_element_holds_its_kind_its_place_and_its_slots(self):
        elements = {e["id"]: e for e in self.plan()["elements"]}
        self.assertEqual(
            elements[9],
            {
                "id": 9,
                "kind": "UiKit.button",
                "file": UI,
                "line": 35,
                "inside": 6,
                "slot": "row_buttons",
                "slots": {
                    "title": "Delete",
                    "sends": {
                        "event": "delete_customer",
                        "arguments": {"id": {"name": "row.id"}},
                    },
                    "confirm": {"element": 10},
                },
            },
        )
        self.assertEqual(
            elements[3]["slots"], {"title": "Customers", "content": {"element": 6}}
        )
        self.assertEqual(
            elements[8]["slots"]["on_click"],
            {"action": "open", "element": 13, "arguments": {"c": {"name": "row"}}},
        )

    def test_an_action_that_takes_a_label_holds_its_value(self):
        # The plan gives the one word after such an action as it gives any other
        # value, and an id with its text as the line that writes them.
        kit = "specs/ui_kit.vard"
        declared = "action open(target: form)"
        edits = (
            (kit, declared, f"{declared}\naction notify(message: label)"),
            (UI, 'from "ui_kit.vard" import', 'from "ui_kit.vard" import notify,'),
        )
        opened = 'button "Edit", on_click open EditCustomerForm(row)'
        field = {"field": "name", "label": "Name", "of": "Customer", "type": "text"}
        for word, value in (
            ("row", {"name": "row"}),
            ("name", field),
            ("customers", {"state": "customers"}),
            ('"Saved"', "Saved"),
        ):
            with self.subTest(word=word):
                line = f'button "Edit", on_click notify {word}'
                plan = self.plan(*edits, (UI, opened, line))
                elements = {e["id"]: e for e in plan["elements"]}
                self.assertEqual(
                    elements[8]["slots"]["on_click"],
                    {"action": "notify", "value": value},
                )
        line = 'button "Edit", on_click notify saved "Saved"'
        plan = self.plan(*edits, (UI, opened, line))
        elements = {e["id"]: e for e in plan["elements"]}
        self.assertEqual(
            elements[8]["slots"]["on_click"], {"line": 34, "written": line}
        )

    def test_a_declared_element_holds_its_name_and_its_parameters(self):
        elements = {e["id"]: e for e in self.plan()["elements"]}
        form = elements[13]
        self.assertEqual(form["name"], "EditCustomerForm")
        self.assertEqual(form["parameters"], [{"name": "c", "type": "Customer"}])
        self.assertEqual(form["slots"]["values"], {"name": "c"})
        self.assertNotIn("inside", form)

    def test_a_field_holds_its_label_its_type_and_the_values_of_its_enum(self):
        elements = {e["id"]: e for e in self.plan()["elements"]}
        table = elements[6]["slots"]
        self.assertEqual(table["rows"], {"state": "customers"})
        self.assertEqual(
            table["columns"][0],
            {"field": "name", "of": "Customer", "label": "Name", "type": "text"},
        )
        self.assertEqual(
            table["columns"][4],
            {
                "field": "stage",
                "of": "Customer",
                "label": "Stage",
                "type": "Stage",
                "values": [
                    {"value": "prospect", "label": "Prospect"},
                    {"value": "demo", "label": "Demo"},
                    {"value": "proposal", "label": "Proposal"},
                    {"value": "closed", "label": "Closed"},
                ],
            },
        )
        fields = elements[11]["slots"]["input"][0]
        self.assertEqual(fields["input"], "CustomerFields")
        self.assertEqual(
            [f["field"] for f in fields["fields"]],
            ["name", "company", "email", "phone", "stage"],
        )

    def test_the_same_project_gives_the_same_text(self):
        folder = self.project()
        self.assertEqual(self.run_in(folder), self.run_in(folder))

    def test_the_plan_does_not_depend_on_the_folder_of_the_run(self):
        folder = self.project()
        self.assertEqual(self.run_in(folder), self.run_in(folder / "specs"))


class Fits(Case):
    def test_each_scenario_of_an_event_gives_a_case(self):
        second = (
            '\nscenario "Deleting the other customer":\n'
            "    given customers == {ada, grace}\n"
            '    when delete_customer(id: "c2") by user\n'
            "    then after.customers == {ada}\n"
        )
        last = "    never after.customers == {ada}\n"
        cases = self.of(self.plan((SCENARIOS, last, last + second)), "delete_customer")
        self.assertEqual(
            [c["path"][3]["with"]["row"]["key"] for c in cases], ["c1", "c2"]
        )

    def test_a_literal_that_equals_the_scenarios_value_fits(self):
        edit = (
            UI,
            "move_customer(item.id, column)",
            'move_customer(item.id, "proposal")',
        )
        (case,) = self.of(self.plan(edit), "move_customer")
        self.assertEqual(
            case["path"][-1]["with"], {"item": {"state": "customers", "key": "c1"}}
        )

    def test_a_literal_that_differs_does_not_fit(self):
        edit = (
            UI,
            "move_customer(item.id, column)",
            'move_customer(item.id, "closed")',
        )
        self.assertEqual(
            self.reason("move_customer", edit),
            'PipelineBoard writes argument stage of move_customer as "closed", and '
            'the scenario states "proposal"',
        )

    def test_an_argument_under_its_parameters_name_fits(self):
        edit = (
            UI,
            "move_customer(item.id, column)",
            "move_customer(stage: column, id: item.id)",
        )
        (case,) = self.of(self.plan(edit), "move_customer")
        self.assertEqual(
            case["path"][-1]["with"],
            {
                "column": {"value": "proposal"},
                "item": {"state": "customers", "key": "c1"},
            },
        )

    def test_a_scenario_whose_record_the_state_lacks_does_not_fit(self):
        edit = (SCENARIOS, 'delete_customer(id: "c1")', 'delete_customer(id: "c9")')
        self.assertEqual(
            self.reason("delete_customer", edit),
            "the state before holds no record c9 of customers",
        )

    def test_a_scenario_that_states_admission_alone_has_no_result(self):
        edit = (
            SCENARIOS,
            "    then after.customers == {alan}\n    never after.customers == {ada}\n",
            "    then admitted\n",
        )
        (case,) = self.of(self.plan(edit), "reset_customers")
        self.assertEqual(case["outcome"], "admitted")
        self.assertNotIn("after", case)
        self.assertNotIn("response", case)


class Values(Case):
    """An argument is compared as a value of its parameter's type, and a state is the
    declaration that the element reads."""

    def test_a_number_equals_the_same_number_with_other_digits(self):
        model = (
            PING
            + """
event ping(n: decimal(5, 2)) by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    when ping(1.00) by user
    then admitted
"""
        )
        plan = self.plan_of(model)
        self.assertEqual(plan["uncovered"], [])
        self.assertEqual(plan["cases"][0]["sends"]["arguments"], {"n": "1.00"})

    def test_a_decimal_and_a_negative_number_are_literals(self):
        model = (
            PING
            + """
event ping(n: decimal(5, 2), m: int) by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(0.50, -3)

scenario "one":
    when ping(0.5, -3) by user
    then admitted
"""
        )
        plan = self.plan_of(model)
        self.assertEqual(len(self.admitted(plan)), 1, plan["uncovered"])
        self.assertEqual(
            plan["elements"][0]["slots"]["sends"]["arguments"], {"n": "0.50", "m": -3}
        )

    def test_a_number_that_differs_does_not_fit(self):
        model = (
            PING
            + """
event ping(n: decimal(5, 2)) by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(2)

scenario "one":
    when ping(1.00) by user
    then admitted
"""
        )
        (uncovered,) = self.plan_of(model)["uncovered"]
        self.assertEqual(
            uncovered["reason"],
            'Go writes argument n of ping as 2, and the scenario states "1.00"',
        )

    def test_a_state_that_a_file_reads_qualified_is_that_state(self):
        data = "describe Data\n\nentity Item:\n    id: int identity\n\nstate items: set[Item]\n"
        app = (
            PING.replace(
                "describe Demo\n", 'describe Demo as Data from "data.vard"\n'
            ).replace(
                "entity Item:\n    id: int identity\n\nstate items: set[Item]\n\n", ""
            )
            + BY_ID
            + """
table T:
    rows: Data.items
    button "Go":
        sends: ping(row.id)
"""
            + ONE_ITEM
        )
        toml = f'[project]\nnotation = {NOTATION}\nroots = ["data.vard"]\nfiles = ["*.vard"]\n'
        folder = self.files({"vard.toml": toml, "data.vard": data, "app.vard": app})
        code, out, err = self.run_in(folder)
        self.assertEqual((code, err), (0, ""))
        plan = json.loads(out)
        self.assertEqual(plan["elements"][0]["slots"]["rows"], {"state": "items"})
        self.assertEqual(
            plan["cases"][0]["path"][0]["with"],
            {"row": {"state": "items", "key": "1"}},
        )

    def test_a_row_of_a_state_that_a_reference_keys_is_found_by_the_value_that_keys_it(
        self,
    ):
        # The offer stands under the price 12.5, however the scenario spells it.
        model = """describe Demo

codes:
    denied blocked
    missing_offer blocked

contract app
    actors: user
    default deny: denied
    events: close

entity Price:
    amount: decimal(6, 2) identity

state prices: set[Price]

entity Offer:
    price: Price identity
    open: bool

state offers: set[Offer]

element table:
    rows: collection subject
    content: list[button] main
    exposes row: item of rows

element button:
    title: text main
    sends: event

event close(price: Price) by user:
    requires:
        exists before.offers[price]  else missing_offer
    ensures:
        after.offers[price] == before.offers[price] with (open: false)

table T:
    rows: offers
    button "Close":
        sends: close(row.price)

let p = Price(amount: 12.50)

scenario "one":
    given prices == {p}
    given offers == {Offer(price: p, open: true)}
    when close(price: p) by user
    then after.offers == {Offer(price: p, open: false)}
"""
        plan = self.plan_of(model)
        self.assertEqual(plan["uncovered"], [])
        self.assertTrue(plan["cases"])

    def test_two_states_of_one_name_in_force_do_not_check(self):
        left = """from "right.vard" import ping

describe Left as Root from "root.vard"

entity LeftItem:
    id: int identity
    name: text

state items: set[LeftItem]

element table:
    rows: collection subject
    content: list[button] main
    exposes row: item of rows

element button:
    title: text main
    sends: event

table T:
    rows: items
    button "Go":
        sends: ping(row.id)
"""
        right = """describe Right as Root from "root.vard"

entity RightItem:
    id: int identity
    stock: int

state items: set[RightItem]

codes:
    denied blocked

contract app
    actors: user
    default deny: denied
    events: ping

event ping(id: int) by user:
    requires:
        exists before.items[id] else denied

scenario "one":
    given items == {RightItem(id: 1, stock: 2)}
    when ping(1) by user
    then admitted
"""
        toml = f'[project]\nnotation = {NOTATION}\nroots = ["root.vard"]\nfiles = ["*.vard"]\n'
        files = {"vard.toml": toml, "root.vard": "describe Root\n"}
        folder = self.files({**files, "left.vard": left, "right.vard": right})
        code, out, err = self.run_in(folder)
        # A snapshot knows a state by its name, so `vard check` refuses the second state of the name.
        self.assertEqual((code, out), (2, ""))
        self.assertIn("a state named items is also declared in", err)

    def test_a_slot_that_is_set_to_an_empty_list_holds_an_empty_list(self):
        model = "describe Demo\n\nelement view:\n    content: list[element] main\n\nview Empty:\n    content: []\n"
        self.assertEqual(self.plan_of(model)["elements"][0]["slots"], {"content": []})

    def test_a_file_with_scenarios_and_a_state_that_does_not_lower_gives_no_plan(self):
        model = (
            PING
            + "\nstate history: int\n"
            + BY_ID
            + '\nbutton Go:\n    title: "Go"\n    sends: ping(1)\n'
            + ONE_ITEM
        )
        folder = self.files({"vard.toml": ONE_FILE, "app.vard": model})
        code, out, err = self.run_in(folder)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("state history: only a set[T] state lowers yet", err)


# A rule of the field `name`, with its code.
NAME_RULE = (
    (
        "specs/data.vard",
        "enum Stage:",
        'codes:\n    name_required blocked, label "Name is required"\n\nenum Stage:',
    ),
    (
        "specs/data.vard",
        '    name: text, label "Name"',
        '    name: text where value != ""  else name_required, label "Name"',
    ),
)
SHARED = ("scenario", "state", "host", "path", "sends")


class Refused(Case):
    def test_each_admitted_case_has_a_refused_case_for_each_code_of_its_event(self):
        plan = self.plan()
        self.assertEqual(
            [
                (c["sends"]["event"], c["refusal"]["code"])
                for c in plan["cases"]
                if c["outcome"] == "refused" and "deviation" not in c
            ],
            [
                ("reset_customers", "not_permitted"),
                ("delete_customer", "customer_missing"),
                ("delete_customer", "not_permitted"),
                ("create_customer", "not_permitted"),
                ("update_customer", "customer_missing"),
                ("update_customer", "not_permitted"),
                ("move_customer", "customer_missing"),
                ("move_customer", "not_permitted"),
            ],
        )
        self.assertEqual(plan["uncovered"], [])

    def test_a_refused_case_holds_the_attempt_of_its_admitted_case_and_the_code(self):
        plan = self.plan()
        (admitted,) = self.of(plan, "delete_customer")
        missing, denied, _ = self.refused(plan, "delete_customer")
        self.assertEqual(
            missing,
            {
                **{key: admitted[key] for key in SHARED},
                "outcome": "refused",
                "refusal": {
                    "code": "customer_missing",
                    "message": "Customer not found",
                    "at": [],
                },
            },
        )
        # A code without a label has no message.
        self.assertEqual(denied["refusal"], {"code": "not_permitted", "at": []})

    def test_each_scenario_of_an_event_has_its_refused_cases(self):
        second = (
            '\nscenario "Deleting the other customer":\n'
            "    given customers == {ada, grace}\n"
            '    when delete_customer(id: "c2") by user\n'
            "    then after.customers == {ada}\n"
        )
        last = "    never after.customers == {ada}\n"
        plan = self.plan((SCENARIOS, last, last + second))
        self.assertEqual(
            [
                (c["sends"]["arguments"]["id"], c["refusal"]["code"])
                for c in self.refused(plan, "delete_customer")
            ],
            [
                ("c1", "customer_missing"),
                ("c1", "not_permitted"),
                # The case of the first scenario's `refused` line that changes the state.
                ("c1", "customer_missing"),
                ("c2", "customer_missing"),
                ("c2", "not_permitted"),
            ],
        )

    def test_a_refusal_names_the_field_whose_rule_reports_the_code(self):
        plan = self.plan(*NAME_RULE)
        for event in ("create_customer", "update_customer"):
            self.assertIn(
                {
                    "code": "name_required",
                    "message": "Name is required",
                    "at": [{"parameter": "input", "field": "name"}],
                },
                [c["refusal"] for c in self.refused(plan, event)],
            )

    def test_a_refusal_names_the_parameter_whose_rule_reports_the_code(self):
        model = (
            PING.replace(
                "    denied blocked\n",
                '    denied blocked\n    too_small blocked, label "Too small"\n',
            )
            + """
event ping(n: int where value > 0 else too_small) by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    when ping(1) by user
    then admitted
"""
        )
        plan = self.plan_of(model)
        self.assertEqual(
            [c["refusal"] for c in self.refused(plan, "ping")],
            [
                {
                    "code": "too_small",
                    "message": "Too small",
                    "at": [{"parameter": "n"}],
                },
                {"code": "denied", "at": []},
            ],
        )

    def test_a_refused_line_that_changes_the_actor_gives_one_more_case(self):
        plan = self.plan()
        (admitted,) = self.of(plan, "move_customer")
        case = self.refused(plan, "move_customer")[-1]
        self.assertEqual(case["deviation"], {"line": 35, "changed": "actor"})
        self.assertEqual(case["refusal"], {"code": "not_permitted", "at": []})
        self.assertNotIn("actor", case["sends"])
        self.assertEqual(case["path"], admitted["path"])

    def test_a_refused_line_that_changes_an_argument_gives_the_gesture_its_values(self):
        line = '    then new_id == "c3"\n'
        refused = '    refused name_required if input.name == ""\n'
        plan = self.plan(*NAME_RULE, (SCENARIOS, line, line + refused))
        (admitted,) = self.of(plan, "create_customer")
        case = self.refused(plan, "create_customer")[-1]
        self.assertEqual(
            case["deviation"], {"line": 14, "changed": "argument", "argument": "input"}
        )
        self.assertEqual(case["refusal"]["code"], "name_required")
        draft = {**admitted["sends"]["arguments"]["input"], "name": ""}
        self.assertEqual(case["sends"]["arguments"], {"input": draft})
        self.assertEqual(case["path"][-1]["with"], {"draft": {"value": draft}})
        self.assertEqual(case["state"], admitted["state"])

    def test_a_refused_line_that_changes_the_state_or_a_host_value(self):
        last = "    never after.customers == {ada}\n"
        lines = (
            "    refused not_permitted if customers == {ada}\n"
            "    refused not_permitted if seed_customers == {ada}\n"
        )
        plan = self.plan((SCENARIOS, last, last + lines))
        (admitted,) = self.of(plan, "reset_customers")
        state, host = self.refused(plan, "reset_customers")[1:]
        self.assertEqual(state["deviation"], {"line": 43, "changed": "state"})
        self.assertEqual(state["state"], {"customers": {"c1": ADA}})
        self.assertEqual(state["host"], admitted["host"])
        # The button performs the attempt on the line's state, so the interface shows
        # that state.
        self.assertNotIn("shown", state)
        self.assertEqual(host["deviation"], {"line": 44, "changed": "host"})
        self.assertEqual(host["state"], admitted["state"])
        self.assertEqual(host["host"], {"seed_customers": {"c1": ADA}})

    def test_a_refused_line_of_a_state_whose_name_a_parameter_has(self):
        model = (
            PING
            + """
event ping(items: int) by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    given items == {Item(id: 1)}
    when ping(1) by user
    then admitted
    refused denied if before.items == {Item(id: 2)}
    refused denied if items == 1
"""
        )
        state, argument = self.refused(self.plan_of(model), "ping")[1:]
        self.assertEqual(state["deviation"], {"line": 37, "changed": "state"})
        self.assertEqual(state["state"], {"items": {"2": {}}})
        self.assertEqual(state["sends"]["arguments"], {"items": 1})
        self.assertEqual(
            argument["deviation"],
            {"line": 38, "changed": "argument", "argument": "items"},
        )
        self.assertEqual(argument["state"], {"items": {"1": {}}})

    def test_a_refused_line_that_the_element_cannot_perform_adds_no_case(self):
        # `refused customer_missing if id == "missing"`, at line 25: the table shows no
        # such row. The line changes an argument, so no state is stated on which the
        # table shows it. Line 26 changes the state.
        cases = self.refused(self.plan(), "delete_customer")
        self.assertEqual(
            [c["deviation"]["line"] for c in cases if "deviation" in c], [26]
        )

    def test_a_refused_line_whose_state_lacks_the_record_gives_a_view_of_the_scenarios(
        self,
    ):
        # `refused customer_missing if before.customers == {grace}`: on that state the
        # table has no row of c1, and on the scenario's state it has.
        plan = self.plan()
        (admitted,) = self.of(plan, "delete_customer")
        case = self.refused(plan, "delete_customer")[-1]
        self.assertEqual(case["deviation"], {"line": 26, "changed": "state"})
        self.assertEqual(case["refusal"]["code"], "customer_missing")
        self.assertEqual(case["state"], {"customers": {"c2": GRACE}})
        self.assertEqual(
            case["shown"], {"state": admitted["state"], "host": admitted["host"]}
        )
        for key in ("scenario", "host", "path", "sends"):
            self.assertEqual(case[key], admitted[key], key)
        self.assertEqual(
            list(case),
            [*SHARED[:3], "shown", *SHARED[3:], "outcome", "refusal", "deviation"],
        )

    def test_a_view_of_the_scenarios_state_holds_the_scenarios_host_values(self):
        attempt = '    when delete_customer(id: "c1") by user\n'
        seed = "    given seed_customers == {alan}\n"
        plan = self.plan((SCENARIOS, attempt, seed + attempt))
        (admitted,) = self.of(plan, "delete_customer")
        case = self.refused(plan, "delete_customer")[-1]
        self.assertEqual(sorted(admitted["host"]), ["seed_customers"])
        self.assertEqual(case["shown"]["host"], admitted["host"])
        # The line changes the state alone, so the attempt meets the same host values.
        self.assertEqual(case["host"], admitted["host"])

    def test_a_refused_line_that_leaves_out_an_argument_adds_no_case(self):
        model = (
            PING
            + """
event ping(n: int?) by user:
    ensures:
        true

table T:
    rows: [1]
    button "Go":
        sends: ping(row)

scenario "one":
    when ping(1) by user
    then admitted
    refused denied if missing n
"""
        )
        plan = self.plan_of(model)
        self.assertEqual(
            [("deviation" in c, c["refusal"]) for c in self.refused(plan, "ping")],
            [(False, {"code": "denied", "at": []})],
        )

    def test_a_refused_line_names_what_it_changes_also_without_a_change(self):
        model = (
            PING
            + BY_ID
            + """
button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    when ping(1) by user
    then admitted
    refused denied if id == 1
"""
        )
        case = self.refused(self.plan_of(model), "ping")[-1]
        self.assertEqual(
            case["deviation"], {"line": 36, "changed": "argument", "argument": "id"}
        )

    def test_a_refused_line_of_a_code_that_the_event_cannot_report(self):
        model = (
            PING.replace(
                "    denied blocked\n",
                '    denied blocked\n    unused blocked, label "Unused refusal"\n',
            )
            + BY_ID
            + """
button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    when ping(1) by user
    then admitted
    refused unused if missing actor
"""
        )
        case = self.refused(self.plan_of(model), "ping")[-1]
        self.assertEqual(
            case["refusal"], {"code": "unused", "message": "Unused refusal", "at": []}
        )
        self.assertEqual(case["deviation"]["changed"], "actor")

    def test_a_code_with_parameters_has_no_refused_case(self):
        model = (
            PING.replace(
                "    denied blocked\n",
                "    denied blocked\n    too_many(limit: int) blocked\n",
            )
            + """
event ping(n: int) by user:
    requires:
        n <= 3  else too_many(3)
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(1)

scenario "one":
    when ping(1) by user
    then admitted
    refused too_many if missing actor
"""
        )
        folder = self.files({"vard.toml": ONE_FILE, "app.vard": model})
        code, out, err = self.run_in(folder)
        self.assertEqual(
            (code, err),
            (0, "vard: 1 code has no refused case; `uncovered` gives each reason\n"),
        )
        plan = json.loads(out)
        self.assertEqual(
            [c["refusal"]["code"] for c in self.refused(plan, "ping")], ["denied"]
        )
        self.assertEqual(
            plan["uncovered"],
            [
                {
                    "element": 1,
                    "slot": "sends",
                    "event": "ping",
                    "code": "too_many",
                    "file": "app.vard",
                    "line": 32,
                    "reason": (
                        "too_many takes parameters, and the plan has no values for them"
                    ),
                }
            ],
        )

    def test_the_command_counts_the_events_and_the_codes_without_a_case(self):
        model = (
            PING.replace(
                "    denied blocked\n",
                "    denied blocked\n    too_many(limit: int) blocked\n",
            ).replace("    events: ping\n", "    events: ping, pong\n")
            + """
event ping(n: int) by user:
    requires:
        n <= 3  else too_many(3)
    ensures:
        true

event pong() by user:
    ensures:
        true

button Go:
    title: "Go"
    sends: ping(1)

button Back:
    title: "Back"
    sends: pong()

scenario "one":
    when ping(1) by user
    then admitted
"""
        )
        folder = self.files({"vard.toml": ONE_FILE, "app.vard": model})
        code, out, err = self.run_in(folder)
        self.assertEqual(code, 0)
        self.assertEqual(
            err,
            "vard: 1 event that an element sends has no case, and 1 code has no "
            "refused case; `uncovered` gives each reason\n",
        )
        self.assertEqual(
            [(u["event"], u.get("code")) for u in json.loads(out)["uncovered"]],
            [("ping", "too_many"), ("pong", None)],
        )


class Uncovered(Case):
    def test_an_event_without_a_scenario_is_listed_with_its_element(self):
        scenario = (
            'scenario "Resetting the data replaces the customers with the seed":\n'
            "    given customers == {ada, grace}\n"
            "    given seed_customers == {alan}\n"
            "    when reset_customers() by user\n"
            "    then after.customers == {alan}\n"
            "    never after.customers == {ada}\n"
        )
        code, out, err = self.run_in(self.project((SCENARIOS, scenario, "")))
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out)["uncovered"],
            [
                {
                    "element": 5,
                    "slot": "sends",
                    "event": "reset_customers",
                    "file": UI,
                    "line": 20,
                    "reason": "no scenario states an attempt of reset_customers",
                }
            ],
        )
        self.assertEqual(
            err,
            "vard: 1 event that an element sends has no case; `uncovered` gives each "
            "reason\n",
        )

    def test_an_argument_of_another_form(self):
        edit = (UI, "delete_customer(row.id)", "delete_customer(row.name)")
        self.assertEqual(
            self.reason("delete_customer", edit),
            "the button at line 35 writes argument id of delete_customer in a form "
            "that is no literal, no name that an element exposes or takes, no "
            "identity of such a name, and no field of an input that an element "
            "exposes",
        )

    def test_two_arguments_that_give_one_name_two_values(self):
        edit = (UI, "move_customer(item.id, column)", "move_customer(column, column)")
        self.assertEqual(
            self.reason("move_customer", edit), "two arguments give column two values"
        )

    def test_an_event_that_if_chooses(self):
        edit = (
            UI,
            "sends: update_customer(c.id, draft)",
            (
                'sends: if c.name == "" then create_customer(draft) '
                "else update_customer(c.id, draft)"
            ),
        )
        plan = self.plan(edit)
        reason = f"EditCustomerForm chooses its event with `if`; {NO_CONDITION}"
        self.assertEqual(
            [(u["element"], u["event"], u["reason"]) for u in plan["uncovered"]],
            [(13, "create_customer", reason), (13, "update_customer", reason)],
        )
        # The other form still sends create_customer.
        self.assertEqual(len(self.of(plan, "create_customer")), 1)

    def test_an_event_slot_under_when(self):
        edit = (
            UI,
            "sends: delete_customer(row.id)",
            'sends: delete_customer(row.id) when row.name != ""',
        )
        self.assertEqual(
            self.reason("delete_customer", edit),
            f"the button at line 35 sets sends under `when`; {NO_CONDITION}",
        )

    def test_a_collection_under_when_gives_a_name_no_item(self):
        model = (
            PING
            + BY_ID
            + """
table T:
    rows: items when false
    button "Go":
        sends: ping(row.id)
"""
            + ONE_ITEM
        )
        plan = self.plan_of(model)
        self.assertEqual(plan["cases"], [])
        self.assertEqual(
            [u["reason"] for u in plan["uncovered"]],
            [f"T sets rows under `when`; {NO_CONDITION}"],
        )

    def test_a_collection_that_is_no_state_under_when_gives_a_name_no_item(self):
        model = (
            PING
            + BY_ID
            + """
table T:
    rows: [1] when false
    button "Go":
        sends: ping(row)

scenario "one":
    when ping(1) by user
    then admitted
"""
        )
        plan = self.plan_of(model)
        self.assertEqual(plan["cases"], [])
        self.assertEqual(
            [u["reason"] for u in plan["uncovered"]],
            [f"T sets rows under `when`; {NO_CONDITION}"],
        )

    def test_an_item_of_a_collection_that_is_no_state_takes_the_value(self):
        model = (
            PING
            + BY_ID
            + """
table T:
    rows: [1]
    button "Go":
        sends: ping(row)

scenario "one":
    when ping(1) by user
    then admitted
"""
        )
        (case,) = self.admitted(self.plan_of(model))
        self.assertEqual(case["path"][0]["with"], {"row": {"value": 1}})

    def test_an_element_under_when(self):
        edit = (UI, 'button "Delete":', 'button "Delete" when row.name != "":')
        self.assertEqual(
            self.reason("delete_customer", edit),
            f"the button at line 35 stands under `when`; {NO_CONDITION}",
        )

    def test_a_line_under_when_that_opens_the_form(self):
        edit = (
            UI,
            'button "Edit", on_click open EditCustomerForm(row)',
            'button "Edit", on_click open EditCustomerForm(row) when row.name != ""',
        )
        self.assertEqual(
            self.reason("update_customer", edit),
            f"the button at line 34 stands under `when`; {NO_CONDITION}",
        )

    def test_an_element_whose_arguments_decide_only_some_parameters(self):
        model = (
            DRAFTED.replace(
                "form EditForm(i: Item):", "form EditForm(i: Item, j: Item):"
            ).replace("open EditForm(row)", "open EditForm(row, row)")
            + "    sends: rename(i.id, draft.name)\n"
            + """
event rename(id: int, name: text) by user:
    ensures:
        true
"""
            + RENAMED
        )
        (entry,) = self.plan_of(model)["uncovered"]
        self.assertEqual(
            entry["reason"],
            "the event's arguments decide parameter i of EditForm, and not parameter j",
        )

    def test_a_form_with_a_parameter_that_no_line_opens(self):
        edit = (UI, '        button "Edit", on_click open EditCustomerForm(row)\n', "")
        self.assertEqual(
            self.reason("update_customer", edit),
            "no line places or opens EditCustomerForm",
        )

    def test_a_form_that_only_its_own_line_opens(self):
        edits = (
            (
                UI,
                '    toolbar: button "Add customer", on_click open NewCustomerForm\n',
                "",
            ),
            (
                UI,
                "    sends: create_customer(draft)\n",
                (
                    "    sends: create_customer(draft)\n"
                    '    button "Another", on_click open NewCustomerForm\n'
                ),
            ),
        )
        self.assertEqual(
            self.reason("create_customer", *edits),
            "only a line inside NewCustomerForm places or opens it",
        )


# The scenarios of the react plugin's example, which the example itself does not list.
INSTALLATION_SCENARIOS = """describe InstallationScenarios as Installation from "installation.vard"
    > Scenarios for the rules in installation.vard.

given tenants == {Tenant(tenant: "alpha")}

scenario "The administrator adds a tenant, once":
    when add_tenant(tenant: "beta") by administrator
    then after.tenants == {Tenant(tenant: "alpha"), Tenant(tenant: "beta")}
    never after.tenants == {Tenant(tenant: "beta")}
    refused tenant_on_list if tenant == "alpha"
    refused name_not_addressable if tenant == ""
    refused not_permitted if missing actor
"""
# A table of items whose row opens a form, which sends fields of its draft. A test
# completes it with an event, the line that sends it, and a scenario.
DRAFTED = """describe Demo

codes:
    denied blocked

contract app
    actors: user
    default deny: denied
    events: rename

struct Address:
    city: text

entity Item:
    id: int identity
    name: text
    place: Address

state items: set[Item]

input ItemInput: Item[name, place]

element table:
    rows: collection subject
    content: list[button] main
    exposes row: item of rows

element button:
    title: text main
    on_click: action?

element form:
    input: list[input]
    sends: event
    exposes draft: partial input subject

action open(target: form)

table T:
    rows: items
    button "Edit", on_click open EditForm(row)

form EditForm(i: Item):
    input: ItemInput
"""
RENAMED = """
given items == {Item(id: 1, name: "a", place: Address(city: "x"))}

scenario "one":
    when rename(1, "b") by user
    then admitted
"""


class DraftFields(Case):
    """An element that sends fields of an input that its kind exposes, as a form sends
    `add_tenant(draft.tenant)`."""

    def react_plan(self) -> dict:
        folder = self.files(
            {
                **{path.name: path.read_text() for path in REACT.glob("*.vard")},
                "installation_scenarios.vard": INSTALLATION_SCENARIOS,
                "vard.toml": (REACT / "vard.toml")
                .read_text()
                .replace(
                    '"installation_ui.vard"]',
                    '"installation_ui.vard", "installation_scenarios.vard"]',
                ),
            }
        )
        code, out, err = self.run_in(folder)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def test_a_form_that_sends_a_field_of_its_draft_has_the_cases_of_its_scenario(self):
        plan = self.react_plan()
        self.assertEqual(plan["uncovered"], [])
        scenario = {
            "name": "The administrator adds a tenant, once",
            "file": "installation_scenarios.vard",
            "line": 6,
        }
        state = {"tenants": {"alpha": {}}}

        def path(tenant: str) -> list[dict]:
            # The page, the table, the button of its toolbar, and the form it opens.
            return [
                {"element": 1},
                {"element": 5, "slot": "content"},
                {"element": 7, "slot": "toolbar"},
                {
                    "element": 8,
                    "slot": "on_click",
                    "opened": True,
                    "with": {"draft": {"fields": {"tenant": tenant}}},
                },
            ]

        def sends(tenant: str, actor: bool = True) -> dict:
            attempt = {
                "slot": "sends",
                "event": "add_tenant",
                "arguments": {"tenant": tenant},
            }
            return {**attempt, "actor": "administrator"} if actor else attempt

        on_list = {
            "code": "tenant_on_list",
            "message": "The installation already has this tenant",
            "at": [],
        }
        unaddressable = {
            "code": "name_not_addressable",
            "message": "This name cannot be a part of an address",
            "at": [],
        }
        denied = {"code": "not_permitted", "message": "Not permitted", "at": []}
        common = {"scenario": scenario, "state": state, "host": {}}
        self.assertEqual(
            plan["cases"],
            [
                {
                    **common,
                    "path": path("beta"),
                    "sends": sends("beta"),
                    "outcome": "admitted",
                    "response": {},
                    "after": {"tenants": {"alpha": {}, "beta": {}}},
                },
                *(
                    {
                        **common,
                        "path": path("beta"),
                        "sends": sends("beta"),
                        "outcome": "refused",
                        "refusal": refusal,
                    }
                    for refusal in (on_list, unaddressable, denied)
                ),
                {
                    **common,
                    "path": path("alpha"),
                    "sends": sends("alpha"),
                    "outcome": "refused",
                    "refusal": on_list,
                    "deviation": {
                        "line": 10,
                        "changed": "argument",
                        "argument": "tenant",
                    },
                },
                # A form that stops an empty required field shows no code: its perform
                # command may answer that the interface stopped the attempt.
                {
                    **common,
                    "path": path(""),
                    "sends": sends(""),
                    "outcome": "refused",
                    "refusal": unaddressable,
                    "deviation": {
                        "line": 11,
                        "changed": "argument",
                        "argument": "tenant",
                    },
                },
                {
                    **common,
                    "path": path("beta"),
                    "sends": sends("beta", actor=False),
                    "outcome": "refused",
                    "refusal": denied,
                    "deviation": {"line": 12, "changed": "actor"},
                },
            ],
        )

    def test_an_absent_argument_leaves_the_field_of_the_draft_empty(self):
        code, out, err = self.run_in(SITES)
        self.assertEqual((code, err), (0, ""))
        plan = json.loads(out)
        without = [
            c
            for c in self.admitted(plan)
            if c["scenario"]["name"] == "An editor adds a site without a title"
        ]
        self.assertEqual(len(without), 1)
        self.assertEqual(
            without[0]["path"][-1]["with"],
            {"draft": {"fields": {"site": "beta", "title": None}}},
        )
        # The attempt holds no argument for `absent`, as the scenario states it.
        self.assertEqual(without[0]["sends"]["arguments"], {"site": "beta"})

    def test_each_argument_is_read_by_its_own_form(self):
        model = (
            DRAFTED
            + "    sends: rename(i.id, draft.name)\n"
            + """
event rename(id: int, name: text) by user:
    ensures:
        true
"""
            + RENAMED
        )
        (case,) = self.admitted(self.plan_of(model))
        self.assertEqual(
            case["path"],
            [
                {"element": 1, "with": {"row": {"state": "items", "key": "1"}}},
                {"element": 2, "slot": "content"},
                {
                    "element": 3,
                    "slot": "on_click",
                    "opened": True,
                    "parameters": {"i": {"state": "items", "key": "1"}},
                    "with": {"draft": {"fields": {"name": "b"}}},
                },
            ],
        )

    def test_a_field_of_a_field_of_the_draft_has_no_case(self):
        model = (
            DRAFTED
            + "    sends: rename(i.id, draft.place.city)\n"
            + """
event rename(id: int, name: text) by user:
    ensures:
        true
"""
            + RENAMED
        )
        (entry,) = self.plan_of(model)["uncovered"]
        self.assertEqual(
            entry["reason"],
            "EditForm writes argument name of rename as draft.place.city, a field of "
            "a field of draft, and the plan gives a value to a field of an input, and "
            "to no field of a field",
        )

    def test_a_draft_that_an_event_takes_whole_and_by_field_has_no_case(self):
        model = (
            DRAFTED
            + "    sends: rename(draft, draft.name)\n"
            + """
event rename(input: ItemInput, name: text) by user:
    ensures:
        true
"""
            + RENAMED.replace(
                'rename(1, "b")',
                'rename(ItemInput(name: "b", place: Address(city: "x")), "b")',
            )
        )
        (entry,) = self.plan_of(model)["uncovered"]
        self.assertEqual(entry["reason"], "two arguments give draft two values")


class Runner(Case):
    """A declared element whose parameters no argument of the event decides starts
    the path: the runner opens it with values of its own."""

    def test_the_runner_chooses_a_parameter_that_no_argument_decides(self):
        # The form takes c, and its event reads no field of c: the runner opens the
        # form with a record of its own, and the path starts at the form.
        edit = (UI, "update_customer(c.id, draft)", 'update_customer("c1", draft)')
        plan = self.plan(edit)
        (case,) = self.of(plan, "update_customer")
        self.assertEqual(
            case["path"],
            [
                {
                    "element": 13,
                    "parameters": {"c": {"runner": True}},
                    "with": {"draft": {"value": ADA_KING}},
                }
            ],
        )
        self.assertEqual(case["sends"]["arguments"], {"id": "c1", "input": ADA_KING})

    def test_a_path_that_the_runner_does_not_choose_comes_first(self):
        # Two lines open ListPage: the back link of ItemPage, whose parameter the
        # runner would choose, and, later in the file, the home of a frame that
        # nothing opens. The path starts at the frame.
        model = (
            PING.replace(
                "element table:",
                "element frame:\n    home: page reference\n\nelement table:",
            )
            + """
element page:
    back: page? reference
    content: list[button] main

page ItemPage(item: text):
    back: ListPage
    content: []

page ListPage:
    button "Ping":
        sends: ping(1)
"""
            + BY_ID
            + ONE_ITEM
        )
        frame = "\nframe Shell:\n    home: ListPage\n"
        for written, start in ((model, "ItemPage"), (model + frame, "Shell")):
            plan = self.plan_of(written)
            names = {e["id"]: e.get("name") for e in plan["elements"]}
            (case,) = self.of(plan, "ping")
            first = case["path"][0]
            self.assertEqual(names[first["element"]], start)
            self.assertEqual("parameters" in first, start == "ItemPage")

    def test_a_row_button_on_a_page_whose_parameter_no_argument_decides(self):
        # The page of a site takes the site, which a row of the sites' table gives it.
        # The notes' events take no site, and the scenario names none.
        code, out, err = self.run_in(SITES)
        self.assertEqual((code, err), (0, ""))
        plan = json.loads(out)
        self.assertEqual(plan["uncovered"], [])
        removed = [c for c in plan["cases"] if c["sends"]["event"] == "remove_note"]
        scenario = {
            "name": "An editor removes a note",
            "file": "specs/notes_scenarios.vard",
            "line": 7,
        }
        state = {"notes": {"n1": {"body": "First"}}}
        path = [
            {"element": 1, "parameters": {"site": {"runner": True}}},
            {
                "element": 2,
                "slot": "content",
                "with": {"row": {"state": "notes", "key": "n1"}},
            },
            {"element": 4, "slot": "row_buttons"},
        ]
        sends = {
            "slot": "sends",
            "event": "remove_note",
            "arguments": {"note": "n1"},
            "actor": "editor",
        }
        common = {"scenario": scenario, "state": state, "host": {}, "path": path}
        missing = {
            "code": "note_missing",
            "message": "The site has no such note",
            "at": [],
        }
        denied = {"code": "not_permitted", "message": "Not permitted", "at": []}
        self.assertEqual(
            removed,
            [
                {
                    **common,
                    "sends": sends,
                    "outcome": "admitted",
                    "response": {},
                    "after": {"notes": {}},
                },
                {**common, "sends": sends, "outcome": "refused", "refusal": missing},
                {**common, "sends": sends, "outcome": "refused", "refusal": denied},
                {
                    "scenario": scenario,
                    "state": {"notes": {}},
                    "host": {},
                    "shown": {"state": state, "host": {}},
                    "path": path,
                    "sends": sends,
                    "outcome": "refused",
                    "refusal": missing,
                    "deviation": {"line": 10, "changed": "state"},
                },
                {
                    **common,
                    "sends": {k: v for k, v in sends.items() if k != "actor"},
                    "outcome": "refused",
                    "refusal": denied,
                    "deviation": {"line": 11, "changed": "actor"},
                },
            ],
        )
        # The form of the page starts its path at the page too.
        (added,) = self.of(plan, "add_note")
        self.assertEqual(added["path"][0], path[0])
        self.assertEqual(
            added["path"][-1]["with"],
            {"draft": {"fields": {"note": "n2", "body": "Second"}}},
        )


class Shop(Case):
    def plan_of_the_shop(self) -> dict:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        for path in SHOP.glob("*.vard"):
            shutil.copy(path, folder)
        (folder / "vard.toml").write_text(
            f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["*.vard"]\n'
            "\n[plugins.webui]\n"
        )
        code, out, err = self.run_in(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            err,
            "vard: 9 events that elements send have no case; `uncovered` gives each "
            "reason\n",
        )
        return json.loads(out)

    def test_the_shop_has_no_scenario_declaration_so_no_event_has_a_case(self):
        plan = self.plan_of_the_shop()
        self.assertEqual(plan["cases"], [])
        events = [(u["event"], u["reason"]) for u in plan["uncovered"]]
        self.assertIn(
            ("delete_order", "no scenario states an attempt of delete_order"), events
        )
        self.assertIn(
            (
                "create_order",
                f"OrderForm chooses its event with `if`; {NO_CONDITION}",
            ),
            events,
        )

    def test_a_kind_names_what_it_specializes(self):
        page = self.plan_of_the_shop()["elements"][0]
        self.assertEqual(
            (page["kind"], page["specializes"], page["name"]),
            ("AdminUI.page", ["WebUI.page"], "ProductsPage"),
        )

    def test_a_value_of_another_form_is_the_line_that_writes_it(self):
        elements = self.plan_of_the_shop()["elements"]
        table = next(e for e in elements if e.get("name") == "ProductsTable")
        self.assertEqual(
            table["slots"]["order"],
            [{"written": "order: [created_at desc, id desc]", "line": 54}],
        )
        self.assertEqual(table["slots"]["page_size"], 20)


class Command(Case):
    def test_the_plan_goes_to_the_file_that_o_names(self):
        folder = self.project()
        code, out, err = self.run_in(folder, "-o", "plan.json")
        self.assertEqual((code, out, err), (0, "", ""))
        plan = json.loads((folder / "plan.json").read_text())
        self.assertEqual(len(plan["cases"]), 15)

    def test_a_file_that_does_not_check_gives_no_plan(self):
        folder = self.project((UI, "rows: customers", "rows: clients"))
        (folder / "plan.json").write_text("kept")
        code, out, err = self.run_in(folder, "-o", "plan.json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(f"vard: {UI}:25: ", err)
        self.assertEqual((folder / "plan.json").read_text(), "kept")

    def test_a_pattern_that_finds_no_file_gives_no_plan(self):
        folder = self.project()
        toml = TOML.replace('"specs/**/*.vard"', '"specs/**/*.vard", "screens/*.vard"')
        (folder / "vard.toml").write_text(toml)
        code, out, err = self.run_in(folder)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: vard.toml:1: screens/*.vard finds no .vard file\n")

    def test_a_folder_without_a_project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_in(Path(tmp.name).resolve())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no vard.toml here or above", err)

    def test_a_file_that_cannot_be_written(self):
        code, out, err = self.run_in(self.project(), "-o", "missing/plan.json")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: missing/plan.json: No such file or directory\n")


if __name__ == "__main__":
    unittest.main()
