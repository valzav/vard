"""The plan of a project's journeys against its interface (docs/cli.md, `vard journeys`)."""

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
CRM = ROOT / "tests" / "fixtures" / "crm"
SHOP = ROOT / "examples/shop"

ONE_FILE = (
    f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["app.vard"]\n'
)

APP = """describe Shop
    > A shop.

codes:
    not_permitted  blocked

contract shop
    actors: staff, guest
    default deny: not_permitted
    events: add, remove, archive

entity Item:
    id: text identity
    name: text

state items: set[Item]

element page:
    > A page.
    content: list[element]  main

element button:
    > A button.
    title: text  main
    on_click: action?
    sends: event?

element table:
    > Records in rows.
    rows: collection  subject
    columns: list[data_ref]  main
    row_buttons: list[button]?
    exposes row: item of rows

action open(target: page)
    > Opens a page.

action pick(color: text?)
    > Picks a color, or none.

event add(name: text) by staff:
    ensures:
        after.items == before.items

event remove(id: text) by staff:
    ensures:
        after.items == before.items

event archive(id: text) by staff:
    ensures:
        after.items == before.items

page HomePage:
    button "Add lamp":
        sends: add("Lamp")
        on success: open ItemsPage
    button "Go":
        on_click: open ItemsPage
    button "No color":
        on_click: pick(absent)

page ItemsPage:
    ItemsTable
    button "Add desk":
        sends: add("Desk")

table ItemsTable when items != {}:
    rows: items
    columns: [name]
    row_buttons:
        button "Remove":
            sends: remove(row.id)

page ColorPage(color: text):
    button "Pick":
        on_click: pick(color)
"""


class Case(unittest.TestCase):
    def run_in(self, folder: Path, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(folder)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = main(["journeys", *argv])
                except SystemExit as e:
                    code = int(e.code or 0)
        finally:
            os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def folder(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()

    def one_file(self, journeys: str, *edits: tuple[str, str]) -> Path:
        """A project of APP and the journeys, with each edit made: a text that stands
        in APP once, and the text that takes its place."""
        model = APP
        for old, new in edits:
            self.assertEqual(model.count(old), 1, old)
            model = model.replace(old, new)
        folder = self.folder()
        (folder / "vard.toml").write_text(ONE_FILE)
        (folder / "app.vard").write_text(model + "\n" + journeys)
        return folder

    def plan(self, folder: Path) -> dict:
        code, out, _ = self.run_in(folder)
        self.assertEqual(code, 0)
        return json.loads(out)

    def steps(self, plan: dict, journey: int = 0) -> list[dict]:
        """The steps of a journey with each element named: a declared element by its
        name, and another by its kind and its title, or its kind and its line."""
        elements = {e["id"]: e for e in plan["elements"]}

        def name(ident: int) -> str:
            e = elements[ident]
            if "name" in e:
                return e["name"]
            kind = e["kind"].rpartition(".")[2]
            title = e["slots"].get("title")
            if isinstance(title, str):
                return f'{kind} "{title}"'
            return f"{kind} {e['line']}"

        found = []
        for step in plan["journeys"][journey]["steps"]:
            shown = dict(step)
            for key in ("leaves", "within", "place", "also"):
                if key in shown:
                    shown[key] = [name(i) for i in shown[key]]
            if "element" in shown:
                shown["element"] = name(shown["element"])
            if "enters" in shown:
                shown["enters"] = [
                    {**entry, "element": name(entry["element"])}
                    for entry in shown["enters"]
                ]
            found.append(shown)
        return found


class TheFixture(Case):
    def test_the_crm_journey_goes_through_the_table_and_the_board(self):
        folder = self.folder()
        shutil.copytree(CRM / "specs", folder / "specs")
        shutil.copy(CRM / "vard.toml", folder / "vard.toml")
        code, out, err = self.run_in(folder)
        self.assertEqual(code, 0)
        self.assertEqual(
            err,
            "vard: 0 of 10 steps without a way, 3 elsewhere; `unserved` gives each reason\n",
        )
        plan = json.loads(out)
        journey, valued, seed = plan["journeys"]
        self.assertEqual(
            {k: v for k, v in journey.items() if k != "steps"},
            {
                "title": "A user adds a customer and moves it to the demo",
                "file": "specs/journeys.vard",
                "line": 4,
                "actor": "user",
                "start": {"element": 1},
            },
        )
        create, sees, move, elsewhere = self.steps(plan)
        self.assertEqual(create["element"], "NewCustomerForm")
        self.assertEqual(
            [e["element"] for e in create["enters"]],
            [
                "tabs 17",
                'tab "Customers"',
                "CustomerTable",
                'button "Add customer"',
                "NewCustomerForm",
            ],
        )
        self.assertEqual(
            create["enters"][-1],
            {"element": "NewCustomerForm", "slot": "on_click", "opened": True},
        )
        self.assertEqual(create["within"], ["fields 44"])
        self.assertEqual(
            (sees["element"], sees["leaves"], sees["enters"], sees["also"]),
            (
                "CustomerTable",
                ["NewCustomerForm", 'button "Add customer"'],
                [],
                ["PipelineBoard"],
            ),
        )
        self.assertEqual(
            move["does"], {"event": "move_customer", "arguments": {"stage": "demo"}}
        )
        self.assertEqual(
            (move["leaves"], [e["element"] for e in move["enters"]]),
            (["CustomerTable", 'tab "Customers"'], ['tab "Pipeline"', "PipelineBoard"]),
        )
        self.assertEqual(
            move["place"], ["Workspace", "tabs 17", 'tab "Pipeline"', "PipelineBoard"]
        )
        self.assertEqual(
            elsewhere,
            {
                "line": 9,
                "actor": "user",
                "elsewhere": "calls the customer to agree on a date",
            },
        )
        # The plan of a journey that runs says where a step happens, and prints no
        # `given` line, no `then` line, and no value of `sees` (§12.3).
        self.assertEqual(
            {k: v for k, v in valued.items() if k != "steps"},
            {
                "title": "A user adds the first customer and moves it to the demo",
                "file": "specs/journeys.vard",
                "line": 13,
                "actor": "user",
                "story": "F2",
                "milestone": "sales/first-demo",
                "start": {"element": 1},
            },
        )
        create, sees, elsewhere, move = self.steps(plan, 1)
        self.assertEqual(create["as"], "created")
        # A written value is given as a snapshot gives it, and the form fits it.
        self.assertEqual(
            create["does"],
            {
                "event": "create_customer",
                "arguments": {
                    "input": {
                        "name": "Ada Lovelace",
                        "company": "Analytical Engines",
                        "email": "ada@example.com",
                        "phone": "+1 555 0100",
                        "stage": "prospect",
                    }
                },
            },
        )
        self.assertEqual(create["element"], "NewCustomerForm")
        self.assertEqual(sees["sees"], {"state": "customers"})
        self.assertNotIn("as", sees)
        self.assertEqual(
            elsewhere,
            {
                "line": 22,
                "actor": "user",
                "elsewhere": "agrees with the customer on a date for the demo",
            },
        )
        self.assertEqual(
            move["does"],
            {
                "event": "move_customer",
                "arguments": {
                    "id": {"response": "created", "field": "new_id"},
                    "stage": "demo",
                },
            },
        )
        self.assertEqual(move["element"], "PipelineBoard")
        # A block under `elsewhere` is no part of the plan.
        outside, reset = seed["steps"]
        self.assertEqual(
            outside,
            {"line": 29, "actor": "user", "elsewhere": "edits the file of the seed"},
        )
        self.assertEqual(reset["does"], {"event": "reset_customers", "arguments": {}})

    def test_an_on_success_reaction_that_opens_a_page_moves_the_person(self):
        folder = self.folder()
        for file in SHOP.glob("*.vard"):
            shutil.copy(file, folder)
        (folder / "vard.toml").write_text(
            f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["*.vard"]\n'
            "\n[plugins.webui]\n"
        )
        (folder / "journeys.vard").write_text(
            'describe ShopJourneys as ShopScreens from "ui.vard"\n'
            "    > The staff's paths.\n\n"
            'journey "A new product takes its first order" by staff from ProductsPage:\n'
            "    does create_product\n"
            "    does update_terms\n"
            "    does create_order\n"
            "    sees orders\n"
        )
        create, terms, order, orders = self.steps(self.plan(folder))
        self.assertEqual(create["element"], "NewProductForm")
        self.assertEqual(create["place"][-1], "ProductPage")
        self.assertEqual(terms["leaves"], [])
        self.assertEqual(terms["element"], "TermsTab")
        # The form of an order chooses between two events with `if`, and the table of the
        # orders and its toolbar stand under `when`.
        self.assertEqual(order["element"], "OrderForm")
        self.assertEqual(
            [e["element"] for e in order["enters"] if e.get("when")],
            ["ProductOrdersTable", 'button "Add order"'],
        )
        self.assertEqual(
            orders["unserved"],
            "no slot of an element holds orders itself; the plan reads no `let` and no "
            "expression of a slot",
        )


class TheCitations(Case):
    def test_a_journey_has_its_story_and_its_milestone_where_it_cites_them(self):
        folder = self.one_file(
            'journey "Cited" by staff from HomePage:\n'
            '    story "F2"\n'
            '    milestone "sales/first-demo"\n'
            "    does add\n\n"
            'journey "Plain" by staff from HomePage:\n'
            "    does add\n"
        )
        cited, plain = self.plan(folder)["journeys"]
        self.assertEqual(
            (cited["story"], cited["milestone"]), ("F2", "sales/first-demo")
        )
        self.assertNotIn("story", plain)
        self.assertNotIn("milestone", plain)
        # The lines that cite are no steps, and they move the lines of the steps.
        self.assertEqual([step["line"] for step in cited["steps"]], [cited["line"] + 3])


class TheWay(Case):
    def test_the_way_that_enters_the_fewest_elements_is_taken(self):
        steps = self.steps(
            self.plan(
                self.one_file('journey "Trip" by staff from HomePage:\n    does add\n')
            )
        )
        self.assertEqual(steps[0]["element"], 'button "Add lamp"')
        self.assertEqual(
            steps[0]["enters"], [{"element": 'button "Add lamp"', "slot": "content"}]
        )
        self.assertEqual(steps[0]["also"], ['button "Add desk"'])

    def test_a_literal_argument_chooses_the_element_that_writes_it(self):
        (step,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does add("Desk")\n'
                )
            )
        )
        self.assertEqual(
            [e["element"] for e in step["enters"]],
            ['button "Go"', "ItemsPage", 'button "Add desk"'],
        )
        self.assertEqual(
            step["enters"][1],
            {"element": "ItemsPage", "slot": "on_click", "opened": True},
        )
        self.assertEqual(step["also"], [])

    def test_no_element_with_the_arguments_is_reported(self):
        (step,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does add("Chair")\n'
                )
            )
        )
        self.assertEqual(
            step["unserved"], "an element sends add, and none with the step's arguments"
        )
        # Neither button performs the step, so `also` names none.
        self.assertNotIn("also", step)

    def test_each_event_that_an_if_chooses_has_its_arguments_fitted(self):
        choice = (
            'sends: add("Lamp")',
            'sends: if true then add("Lamp") else add("Desk")',
        )
        (chair,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does add("Chair")\n',
                    choice,
                )
            )
        )
        self.assertEqual(
            chair["unserved"],
            "an element sends add, and none with the step's arguments",
        )
        (desk,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does add("Desk")\n',
                    choice,
                )
            )
        )
        self.assertEqual(
            (desk["element"], desk["also"]),
            ('button "Add lamp"', ['button "Add desk"']),
        )

    def test_an_element_that_a_reaction_opens_is_no_start(self):
        # Without the button "Go", only the reaction of "Add lamp" opens ItemsPage.
        go = ('    button "Go":\n        on_click: open ItemsPage\n', "")
        (step,) = self.steps(
            self.plan(self.one_file('journey "Trip" by staff:\n    does remove\n', go))
        )
        self.assertEqual(
            step["unserved"],
            "no way from a declared element that no line places or opens reaches an "
            "element that sends remove",
        )
        self.assertEqual(step["also"], ['button "Remove"'])

    def test_absent_does_not_fit_a_parameter_that_cannot_be_absent(self):
        plan = self.plan(
            self.one_file(
                'journey "Trip" by staff from HomePage:\n    does pick(absent)\n'
                'journey "Another" by staff from HomePage:\n    does pick\n'
            )
        )
        (absent,) = self.steps(plan)
        self.assertEqual((absent["element"], absent["also"]), ('button "No color"', []))
        (any_color,) = self.steps(plan, 1)
        self.assertEqual(
            (any_color["element"], any_color["also"]),
            ('button "No color"', ['button "Pick"']),
        )

    def test_the_reaction_of_a_step_moves_the_next_step(self):
        steps = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does add\n    sees items\n'
                )
            )
        )
        self.assertEqual(
            steps[0]["place"], ["HomePage", 'button "Add lamp"', "ItemsPage"]
        )
        self.assertEqual(steps[1]["leaves"], [])
        self.assertEqual(
            steps[1]["enters"],
            [{"element": "ItemsTable", "slot": "content", "when": True}],
        )

    def test_elsewhere_and_a_step_of_another_actor_leave_the_place(self):
        steps = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    "    does add\n"
                    '    elsewhere "calls a supplier"\n'
                    "    does remove by guest\n"
                    '    does add("Desk")\n'
                )
            )
        )
        _, _, guest, desk = steps
        # The guest has no place, so its way starts at a declared element that no line
        # places or opens.
        self.assertEqual(guest["actor"], "guest")
        self.assertEqual(
            [e["element"] for e in guest["enters"]],
            ["HomePage", 'button "Go"', "ItemsPage", "ItemsTable", 'button "Remove"'],
        )
        self.assertEqual(guest["enters"][0], {"element": "HomePage"})
        # The staff stands where its own last step left it.
        self.assertEqual(
            (desk["leaves"], desk["enters"]),
            ([], [{"element": 'button "Add desk"', "slot": "content"}]),
        )

    def test_no_way_from_the_place_is_reported(self):
        (step,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from ColorPage:\n    does remove\n'
                )
            )
        )
        self.assertEqual(
            step["unserved"],
            "no way from the place reaches an element that sends remove",
        )
        self.assertEqual(step["also"], ['button "Remove"'])

    def test_a_start_with_parameters_leaves_them_to_the_reader(self):
        plan = self.plan(
            self.one_file('journey "Trip" by staff from ColorPage:\n    does pick\n')
        )
        start = plan["journeys"][0]["start"]
        self.assertEqual(start["parameters"], {"color": {"runner": True}})

    def test_a_step_that_no_element_does_is_reported(self):
        (step,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n    does archive\n'
                )
            )
        )
        self.assertEqual(step["unserved"], "no element sends archive")
        self.assertNotIn("also", step)


class Places(Case):
    """A block `at ELEMENT:` names the place of its steps."""

    def names(self, entries: list[dict]) -> list[str]:
        return [entry["element"] for entry in entries]

    def test_a_block_takes_the_element_at_its_place(self):
        plan = self.plan(
            self.one_file(
                'journey "Trip" by staff from HomePage:\n'
                "    at ItemsPage:\n        does add\n"
            )
        )
        (step,) = self.steps(plan)
        self.assertEqual(step["element"], 'button "Add desk"')
        self.assertEqual(
            self.names(step["enters"]),
            ['button "Go"', "ItemsPage", 'button "Add desk"'],
        )
        self.assertEqual(step["also"], ['button "Add lamp"'])
        items = next(e["id"] for e in plan["elements"] if e.get("name") == "ItemsPage")
        self.assertEqual(step["at"], {"element": items})

    def test_a_step_of_a_block_does_not_leave_the_place(self):
        _, second = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    "    at ItemsPage:\n        does add\n        does remove\n"
                )
            )
        )
        self.assertEqual(second["leaves"], ['button "Add desk"'])
        self.assertEqual(
            self.names(second["enters"]), ["ItemsTable", 'button "Remove"']
        )
        self.assertEqual(
            second["place"],
            ["HomePage", 'button "Go"', "ItemsPage", "ItemsTable", 'button "Remove"'],
        )

    def test_the_element_nearest_to_the_place_performs_the_step(self):
        journey = 'journey "Trip" by staff from HomePage:\n    does remove\n'
        free = self.steps(self.plan(self.one_file(journey + "    does add\n")))[1]
        self.assertEqual(free["element"], 'button "Add desk"')
        held = self.steps(
            self.plan(self.one_file(journey + "    at HomePage:\n        does add\n"))
        )[1]
        self.assertEqual(held["element"], 'button "Add lamp"')
        self.assertEqual(
            held["leaves"],
            ['button "Remove"', "ItemsTable", "ItemsPage", 'button "Go"'],
        )
        self.assertEqual(self.names(held["enters"]), ['button "Add lamp"'])

    def test_a_way_back_does_not_serve_a_step_of_a_block(self):
        desk = '    button "Add desk":\n        sends: add("Desk")\n'
        back = (desk, desk + '    button "Home":\n        on_click: open HomePage\n')
        journey = 'journey "Trip" by staff from HomePage:\n'
        (free,) = self.steps(
            self.plan(self.one_file(journey + "    does pick(absent)\n", back))
        )
        self.assertEqual(free["element"], 'button "No color"')
        (held,) = self.steps(
            self.plan(
                self.one_file(
                    journey + "    at ItemsPage:\n        does pick(absent)\n", back
                )
            )
        )
        self.assertEqual(
            held["unserved"],
            "no way from ItemsPage reaches an element that runs pick",
        )
        self.assertEqual(held["also"], ['button "No color"'])
        self.assertNotIn("place", held)

    def test_a_place_that_no_way_reaches_is_reported(self):
        (step,) = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from ColorPage:\n'
                    "    at ItemsPage:\n        does add\n"
                )
            )
        )
        self.assertEqual(step["unserved"], "no way from the place reaches ItemsPage")

    def test_an_actor_without_a_trail_goes_to_the_place_first(self):
        plan = self.plan(
            self.one_file(
                'journey "Trip" by staff:\n    at ColorPage:\n        does pick\n'
            )
        )
        (step,) = self.steps(plan)
        self.assertEqual(self.names(step["enters"]), ["ColorPage", 'button "Pick"'])
        self.assertEqual(step["at"]["parameters"], {"color": {"runner": True}})

    def test_a_page_that_a_reaction_opened_serves_the_next_step_of_the_block(self):
        # No line of HomePage leads to ItemsPage: only the reaction opens it.
        go = ("        on_click: open ItemsPage\n", '        on_click: pick("Go")\n')
        add, remove = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    "    at HomePage:\n        does add\n        does remove\n",
                    go,
                )
            )
        )
        self.assertEqual(add["place"], ["HomePage", 'button "Add lamp"', "ItemsPage"])
        self.assertEqual(remove["leaves"], [])
        self.assertEqual(
            self.names(remove["enters"]), ["ItemsTable", 'button "Remove"']
        )

    def test_a_reaction_that_opens_the_place_again_keeps_its_elements(self):
        again = (
            "        on success: open ItemsPage\n",
            "        on success: open HomePage\n",
        )
        first, second = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    "    at HomePage:\n        does add\n        does add\n",
                    again,
                )
            )
        )
        self.assertEqual(first["place"], ["HomePage", 'button "Add lamp"', "HomePage"])
        self.assertEqual(second["element"], 'button "Add lamp"')

    def test_a_reaction_back_to_where_the_actor_came_from_leaves_the_place(self):
        back = (
            '        sends: add("Desk")\n',
            '        sends: add("Desk")\n        on success: open HomePage\n',
        )
        journey = 'journey "Trip" by staff from HomePage:\n    at ItemsPage:\n        does add\n'
        add, pick = self.steps(
            self.plan(self.one_file(journey + "        does pick(absent)\n", back))
        )
        self.assertEqual(add["place"][-2:], ['button "Add desk"', "HomePage"])
        self.assertEqual(
            pick["unserved"], "no way from ItemsPage reaches an element that runs pick"
        )
        _, remove = self.steps(
            self.plan(self.one_file(journey + "        does remove\n", back))
        )
        self.assertEqual(remove["leaves"], ["HomePage", 'button "Add desk"'])
        self.assertEqual(
            self.names(remove["enters"]), ["ItemsTable", 'button "Remove"']
        )

    def test_a_move_along_the_trail_counts_beside_a_move_of_a_line(self):
        # Near is two moves from Home: the line that places Form, and the reaction of
        # Form that opened Near. Far is two moves too, and stands later in the file.
        head = APP[: APP.index("page HomePage:")]
        for old, new in (
            (
                "    content: list[element]  main\n",
                "    content: list[element]?  main\n    sends: event?\n",
            ),
        ):
            self.assertEqual(head.count(old), 1)
            head = head.replace(old, new)
        folder = self.folder()
        (folder / "vard.toml").write_text(ONE_FILE)
        (folder / "app.vard").write_text(
            head + 'page Near:\n    sends: archive("x")\n\n'
            'page Form:\n    sends: remove("x")\n    on success: open Near\n\n'
            'page Far:\n    sends: archive("x")\n\n'
            "page Home:\n    Form\n"
            '    button "Start":\n        sends: add("Lamp")\n'
            "        on success: open Form\n"
            "    page:\n        Far\n\n"
            'journey "Shortcut" by staff from Home:\n    does add\n'
            "    at Home:\n        does remove\n        does archive\n"
        )
        _, remove, archive = self.steps(self.plan(folder))
        self.assertEqual(remove["place"], ["Home", 'button "Start"', "Form", "Near"])
        self.assertEqual(archive["element"], "Near")
        self.assertEqual((archive["leaves"], archive["enters"]), ([], []))
        self.assertEqual(archive["also"], ["Far"])

    def test_an_elsewhere_step_of_a_block_moves_no_one(self):
        elsewhere, add = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    '    at ColorPage:\n        elsewhere "calls the supplier"\n'
                    "    does add\n"
                )
            )
        )
        self.assertNotIn("unserved", elsewhere)
        self.assertEqual(self.names(add["enters"]), ['button "Add lamp"'])

    def test_the_steps_after_a_block_are_free(self):
        add, elsewhere, pick = self.steps(
            self.plan(
                self.one_file(
                    'journey "Trip" by staff from HomePage:\n'
                    '    at ItemsPage:\n        does add\n        elsewhere "waits"\n'
                    "    does pick\n"
                )
            )
        )
        self.assertEqual(elsewhere["at"], add["at"])
        self.assertNotIn("place", elsewhere)
        self.assertNotIn("at", pick)
        self.assertEqual(pick["element"], 'button "No color"')
        self.assertEqual(
            pick["leaves"], ['button "Add desk"', "ItemsPage", 'button "Go"']
        )


KINDS = (
    "describe Kinds\n    > The kinds of both interfaces.\n\n"
    "element page:\n    > A page.\n    content: list[element]  main\n\n"
    "element button:\n    > A button.\n    title: text  main\n"
    "    on_click: action?\n    sends: event?\n\n"
    "action open(target: page)\n    > Opens a page.\n"
)


def rules(name: str) -> str:
    """A root with an event `change_setting`, as another root has one."""
    return (
        f"describe {name}\n    > Rules.\n\ncodes:\n    not_permitted  blocked\n\n"
        f"contract {name.lower()}\n    actors: administrator\n"
        "    default deny: not_permitted\n    events: change_setting\n\n"
        "event change_setting(setting: text) by administrator:\n"
        "    > The administrator changes a setting.\n"
    )


class QualifiedNames(Case):
    def test_a_journey_names_the_events_of_two_roots(self):
        folder = self.folder()
        (folder / "vard.toml").write_text(
            f"[project]\nnotation = {NOTATION}\n"
            'roots = ["installation.vard", "tenant.vard"]\nfiles = ["*.vard"]\n'
        )
        (folder / "kinds.vard").write_text(KINDS)
        (folder / "installation.vard").write_text(rules("Installation"))
        (folder / "tenant.vard").write_text(rules("Tenant"))
        (folder / "installation_ui.vard").write_text(
            'from "kinds.vard" import page, button, open\n'
            'from "tenant_ui.vard" import TenantPage\n\n'
            'describe InstallationScreens as Installation from "installation.vard"\n'
            "    > The screens of the installation.\n\n"
            "page TenantsPage:\n"
            '    button "Set for all":\n        sends: change_setting("zone")\n'
            '    button "Open":\n        on_click: open TenantPage\n'
        )
        (folder / "tenant_ui.vard").write_text(
            'from "kinds.vard" import page, button\n\n'
            'describe TenantScreens as Tenant from "tenant.vard"\n'
            "    > The screens of one tenant.\n\n"
            "page TenantPage:\n"
            '    button "Set for one":\n        sends: change_setting("zone")\n'
        )
        (folder / "journeys.vard").write_text(
            'from "installation.vard" import Installation\n'
            'from "installation_ui.vard" import TenantsPage\n\n'
            'describe Journeys as TenantScreens from "tenant_ui.vard"\n'
            "    > The administrator's journeys.\n\n"
            'journey "Settings" by administrator from TenantsPage:\n'
            "    does Installation.change_setting\n"
            "    does change_setting\n"
            "    does Installation.change_setting\n"
        )
        first, second, third = self.steps(self.plan(folder))
        self.assertEqual(first["element"], 'button "Set for all"')
        self.assertEqual(
            first["does"], {"event": "Installation.change_setting", "arguments": {}}
        )
        self.assertEqual(first["also"], [])
        self.assertEqual(second["element"], 'button "Set for one"')
        self.assertEqual(second["does"], {"event": "change_setting", "arguments": {}})
        self.assertEqual(second["also"], [])
        self.assertEqual(third["element"], 'button "Set for all"')
        self.assertEqual(
            third["leaves"], ['button "Set for one"', "TenantPage", 'button "Open"']
        )

    def test_a_qualified_start_and_step_find_their_elements(self):
        folder = self.folder()
        (folder / "vard.toml").write_text(
            f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\n'
            'files = ["app.vard", "kit.vard"]\n'
        )
        (folder / "kit.vard").write_text(
            "describe Kit\n    > Terms of another file.\n\n"
            "element panel:\n    > A panel.\n    content: list[element]  main\n\n"
            "element knob:\n    > A knob.\n    title: text  main\n    on_click: action?\n\n"
            "action ping(message: text)\n    > Pings.\n\n"
            'panel KitPanel:\n    knob "Ping":\n        on_click: ping("x")\n'
        )
        (folder / "app.vard").write_text(
            'from "kit.vard" import Kit\n\n'
            + APP
            + '\njourney "Trip" by staff from Kit.KitPanel:\n    does Kit.ping\n'
        )
        (step,) = self.steps(self.plan(folder))
        self.assertEqual(step["element"], 'knob "Ping"')
        self.assertEqual(step["does"], {"action": "Kit.ping", "arguments": {}})


class TheCommand(Case):
    def test_a_file_that_does_not_check_gives_no_plan(self):
        folder = self.one_file('journey "Trip" by robot:\n    does add\n')
        (folder / "plan.json").write_text("before")
        code, out, err = self.run_in(folder, "-o", "plan.json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("robot is not a declared actor", err)
        self.assertEqual((folder / "plan.json").read_text(), "before")

    def test_output_writes_the_plan(self):
        folder = self.one_file('journey "Trip" by staff from HomePage:\n    does add\n')
        code, out, err = self.run_in(folder, "-o", "plan.json")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertIn("journeys", json.loads((folder / "plan.json").read_text()))


if __name__ == "__main__":
    unittest.main()
