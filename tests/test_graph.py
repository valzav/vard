"""`vard graph`: a project's files, what they declare, and the references between the
declarations, as a graph that Graphify reads (docs/cli.md). The project is
tests/fixtures/crm, read as it stands or with one line changed, the shop example, and a
project of two files."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import vard_webui
from vard.cli import main
from vard.notation import NOTATION

ROOT = Path(__file__).resolve().parent.parent
CRM = ROOT / "tests" / "fixtures" / "crm" / "specs"
SHOP = ROOT / "examples/shop"
# The shop takes WebUI from the plugin webui, whose file lies outside the project.
WEB_UI = Path(vard_webui.__file__).with_name("web_ui.vard")
SHOP_TOML = (
    f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["*.vard"]\n'
    "\n[plugins.webui]\n"
)
TOML = f'[project]\nnotation = {NOTATION}\nroots = ["specs/crm.vard"]\nfiles = ["specs/**/*.vard"]\n'
# The project lists app.vard alone, which imports kit.vard on two lines.
ONE_FILE = (
    f'[project]\nnotation = {NOTATION}\nroots = ["app.vard"]\nfiles = ["app.vard"]\n'
)
APP = """from "kit.vard" import Kit
from "kit.vard" import Clock

describe App
    > An app.

    rule "APP-ONE":
        > One rule.
"""
KIT = """describe Kit
    > Terms.

describe Clock:
    host today: date
"""
# A description with a rule in prose.
RULED = """describe Kit
    > Terms.

    rule "KIT-ONE":
        > One rule.
"""
# A file that imports a description and specializes an element of it.
SPECIALIZES = """from "kit.vard" import Kit, rule "KIT-ONE"

describe App
    > An app.

describe Mine:
    element button as Kit.button:
        primary: bool
"""
# Two descriptions that each declare a code of one name.
SAME_RULE_CODES = """describe Root

describe One:
    rule codes:
        bad

describe Two:
    rule codes:
        bad
"""
# An element of the kind `code`, beside a code of the element's name.
KIND_CODE = """describe Root

codes:
    Thing blocked

element code:
    label: text

code Thing:
    label: "X"
"""
# What Graphify requires of a node and of an edge, and the values it knows.
NODE_FIELDS = {"id", "label", "file_type", "source_file"}
EDGE_FIELDS = {"source", "target", "relation", "confidence", "source_file"}


class Case(unittest.TestCase):
    def run_in(self, folder: Path, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(folder)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = main(["graph", *argv])
                except SystemExit as e:
                    code = int(e.code or 0)
        finally:
            os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def crm(self, *edits: tuple[str, str, str]) -> Path:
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

    def two_files(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        for name, text in (
            ("vard.toml", ONE_FILE),
            ("app.vard", APP),
            ("kit.vard", KIT),
        ):
            (folder / name).write_text(text)
        return folder

    def shop(self) -> Path:
        """The shop example as a project."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        for file in SHOP.glob("*.vard"):
            shutil.copy(file, folder)
        (folder / "vard.toml").write_text(SHOP_TOML)
        return folder

    def pairs(self, graph: dict, relation: str) -> list[tuple[str, str]]:
        return [(source, target) for source, target, _ in self.edges(graph, relation)]

    def one_file(self, model: str) -> Path:
        """A project of app.vard alone."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        (folder / "vard.toml").write_text(ONE_FILE)
        (folder / "app.vard").write_text(model)
        return folder

    def ids(self, graph: dict) -> list[str]:
        return [node["id"] for node in graph["nodes"]]

    def graph(self, folder: Path) -> dict:
        code, out, err = self.run_in(folder)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def edges(self, graph: dict, relation: str) -> list[tuple[str, str, str]]:
        return [
            (e["source"], e["target"], e["source_location"])
            for e in graph["edges"]
            if e["relation"] == relation
        ]


class Graph(Case):
    def test_the_graph_has_the_form_that_graphify_reads(self):
        graph = self.graph(self.crm())
        self.assertEqual(set(graph), {"nodes", "edges"})
        ids = [node["id"] for node in graph["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        for node in graph["nodes"]:
            self.assertLessEqual(NODE_FIELDS, set(node), node)
            self.assertEqual(node["file_type"], "code")
        for edge in graph["edges"]:
            self.assertLessEqual(EDGE_FIELDS, set(edge), edge)
            self.assertEqual(edge["confidence"], "EXTRACTED")
            self.assertIn(edge["source"], ids)
            self.assertIn(edge["target"], ids)
        pairs = [(e["source"], e["target"]) for e in graph["edges"]]
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_each_file_is_a_node(self):
        graph = self.graph(self.crm())
        files = [n for n in graph["nodes"] if "#" not in n["id"]]
        self.assertEqual(
            [n["id"] for n in files],
            [
                "specs/actions.vard",
                "specs/actions_scenarios.vard",
                "specs/crm.vard",
                "specs/data.vard",
                "specs/journeys.vard",
                "specs/styling.vard",
                "specs/ui.vard",
                "specs/ui_kit.vard",
                "specs/ui_scenarios.vard",
            ],
        )
        self.assertEqual(
            files[0],
            {
                "id": "specs/actions.vard",
                "label": "actions.vard",
                "file_type": "code",
                "source_file": "specs/actions.vard",
                "source_location": "L1",
            },
        )

    def test_each_declaration_is_a_node_under_its_kind_and_its_name(self):
        graph = self.graph(self.crm())
        found = {n["id"]: n for n in graph["nodes"]}
        for declared, label, line in (
            ("specs/actions.vard#describe.CrmActions", "CrmActions", 5),
            ("specs/actions.vard#code.not_permitted", "not_permitted", 9),
            ("specs/actions.vard#contract.crm", "crm", 12),
            ("specs/actions.vard#input.CustomerFields", "CustomerFields", 17),
            ("specs/actions.vard#event.create_customer", "create_customer", 19),
            ("specs/actions_scenarios.vard#let.ada", "ada", 4),
            (
                "specs/actions_scenarios.vard#scenario.Editing a customer replaces its fields",
                "Editing a customer replaces its fields",
                15,
            ),
            ("specs/data.vard#enum.Stage", "Stage", 11),
            ("specs/data.vard#entity.Customer", "Customer", 17),
            ("specs/data.vard#state.customers", "customers", 26),
            ("specs/data.vard#host.seed_customers", "seed_customers", 29),
            (
                "specs/ui.vard#rule-code.CrmScreens.board_field_not_in_table",
                "board_field_not_in_table",
                8,
            ),
            ("specs/ui.vard#element.form.NewCustomerForm", "NewCustomerForm", 40),
            ("specs/ui_kit.vard#element.table", "table", 20),
            ("specs/ui_kit.vard#action.open", "open", 73),
        ):
            self.assertEqual(
                found[declared],
                {
                    "id": declared,
                    "label": label,
                    "file_type": "code",
                    "source_file": declared.partition("#")[0],
                    "source_location": f"L{line}",
                },
            )
        self.assertEqual(len(graph["nodes"]), 63)

    def test_codes_of_two_descriptions_with_one_name_are_two_nodes(self):
        graph = self.graph(self.one_file(SAME_RULE_CODES))
        self.assertEqual(
            self.ids(graph)[-4:],
            [
                "app.vard#describe.One",
                "app.vard#rule-code.One.bad",
                "app.vard#describe.Two",
                "app.vard#rule-code.Two.bad",
            ],
        )

    def test_an_element_of_the_kind_code_and_a_code_of_its_name_are_two_nodes(self):
        graph = self.graph(self.one_file(KIND_CODE))
        self.assertEqual(
            self.ids(graph),
            [
                "app.vard",
                "app.vard#describe.Root",
                "app.vard#code.Thing",
                "app.vard#element.code",
                "app.vard#element.code.Thing",
            ],
        )

    def test_a_file_with_a_hash_in_its_name_has_an_id_of_its_own(self):
        folder = self.one_file(
            'describe Root\n\nscenario "Child.vard":\n    then no findings\n'
        )
        child = "app.vard#scenario.Child.vard"
        (folder / child).write_text('describe Other as Root from "app.vard"\n')
        (folder / "vard.toml").write_text(
            ONE_FILE.replace('files = ["app.vard"]', 'files = ["*.vard"]')
        )
        graph = self.graph(folder)
        self.assertEqual(
            self.ids(graph),
            [
                "app.vard",
                "app.vard#describe.Root",
                "app.vard#scenario.Child.vard",
                "app.vard%23scenario.Child.vard",
                "app.vard%23scenario.Child.vard#describe.Other",
            ],
        )
        self.assertEqual(graph["nodes"][3]["source_file"], child)
        self.assertEqual(
            self.edges(graph, "imports_from"),
            [("app.vard%23scenario.Child.vard", "app.vard", "L1")],
        )

    def test_a_type_and_a_struct_are_nodes(self):
        graph = self.graph(
            self.crm(
                (
                    "specs/data.vard",
                    "state customers",
                    "type Phone: text\n\nstruct Address:\n    city: text\n\nstate customers",
                )
            )
        )
        found = {n["id"]: n["source_location"] for n in graph["nodes"]}
        self.assertEqual(found["specs/data.vard#type.Phone"], "L26")
        self.assertEqual(found["specs/data.vard#struct.Address"], "L28")

    def test_a_file_holds_its_declarations_and_a_description_its_entries(self):
        graph = self.graph(self.crm())
        holds = self.edges(graph, "contains")
        for edge in (
            ("specs/actions.vard", "specs/actions.vard#event.create_customer", "L19"),
            ("specs/data.vard", "specs/data.vard#describe.Browser", "L28"),
            (
                "specs/data.vard#describe.Browser",
                "specs/data.vard#host.seed_customers",
                "L29",
            ),
            (
                "specs/ui_kit.vard#describe.UiKit",
                "specs/ui_kit.vard#element.view",
                "L7",
            ),
            (
                "specs/ui.vard#describe.CrmScreens",
                "specs/ui.vard#rule-code.CrmScreens.board_field_not_in_table",
                "L8",
            ),
            ("specs/ui.vard", "specs/ui.vard#element.view.Workspace", "L15"),
            (
                "specs/journeys.vard",
                "specs/journeys.vard#journey.A user adds a customer and moves it to the demo",
                "L4",
            ),
        ):
            self.assertIn(edge, holds)
        # Each declaration is held once: by its file or by its description.
        self.assertEqual(len(holds), 63 - 9)
        self.assertEqual(len({target for _, target, _ in holds}), 63 - 9)

    def test_a_file_points_at_each_file_that_it_imports(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "imports_from"),
            [
                ("specs/actions.vard", "specs/data.vard", "L5"),
                ("specs/actions_scenarios.vard", "specs/actions.vard", "L1"),
                ("specs/data.vard", "specs/crm.vard", "L2"),
                ("specs/journeys.vard", "specs/ui.vard", "L1"),
                ("specs/styling.vard", "specs/crm.vard", "L2"),
                ("specs/ui.vard", "specs/ui_kit.vard", "L2"),
                ("specs/ui.vard", "specs/actions.vard", "L4"),
                ("specs/ui_kit.vard", "specs/styling.vard", "L2"),
                ("specs/ui_scenarios.vard", "specs/ui.vard", "L1"),
            ],
        )
        for edge in graph["edges"]:
            imports = edge["relation"] in ("imports_from", "imports")
            self.assertEqual(edge.get("context"), "import" if imports else None)
            self.assertEqual(edge["source_file"], edge["source"].partition("#")[0])

    def test_a_file_imported_on_two_lines_has_one_edge_at_the_first(self):
        graph = self.graph(self.two_files())
        self.assertEqual(
            self.edges(graph, "imports_from"), [("app.vard", "kit.vard", "L1")]
        )

    def test_a_file_imported_under_two_paths_has_one_edge(self):
        folder = self.two_files()
        (folder / "alias.vard").symlink_to("kit.vard")
        (folder / "app.vard").write_text(
            APP.replace('"kit.vard" import Clock', '"alias.vard" import Clock')
        )
        graph = self.graph(folder)
        self.assertEqual(
            self.edges(graph, "imports_from"), [("app.vard", "kit.vard", "L1")]
        )
        self.assertEqual(len(self.ids(graph)), len(set(self.ids(graph))))

    def test_a_parent_named_before_an_import_of_its_file_gives_the_first_line(self):
        folder = self.one_file(
            'describe Kit\n\n    rule "KIT-ONE":\n        > One rule.\n'
        )
        (folder / "child.vard").write_text(
            'describe Child as Kit from "app.vard"\nfrom "app.vard" import rule "KIT-ONE"\n'
        )
        (folder / "vard.toml").write_text(
            ONE_FILE.replace('files = ["app.vard"]', 'files = ["*.vard"]')
        )
        self.assertEqual(
            self.edges(self.graph(folder), "imports_from"),
            [("child.vard", "app.vard", "L1")],
        )

    def test_an_imported_file_that_the_project_does_not_list_is_in_the_graph(self):
        graph = self.graph(self.two_files())
        self.assertEqual(
            [n["id"] for n in graph["nodes"]],
            [
                "app.vard",
                "app.vard#describe.App",
                "app.vard#rule.APP-ONE",
                "kit.vard",
                "kit.vard#describe.Kit",
                "kit.vard#describe.Clock",
                "kit.vard#host.today",
            ],
        )
        self.assertIn(
            ("app.vard#describe.App", "app.vard#rule.APP-ONE", "L7"),
            self.edges(graph, "contains"),
        )

    def test_the_graph_is_the_same_from_any_folder_of_the_project(self):
        folder = self.crm()
        _, at_top, _ = self.run_in(folder)
        code, inside, err = self.run_in(folder / "specs")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(inside, at_top)


class References(Case):
    def test_a_file_imports_each_name_that_an_import_writes(self):
        graph = self.graph(self.crm())
        kit = "specs/ui_kit.vard#"
        self.assertEqual(
            self.edges(graph, "imports"),
            [
                ("specs/ui.vard", f"{kit}{name}", "L2")
                for name in (
                    "action.open",
                    "describe.UiKit",
                    "element.board",
                    "element.button",
                    "element.fields",
                    "element.form",
                    "element.tab",
                    "element.table",
                    "element.tabs",
                    "element.view",
                )
            ],
        )

    def test_a_file_imports_a_rule_and_not_its_parent(self):
        folder = self.one_file(RULED)
        (folder / "child.vard").write_text(
            'describe Child as Kit from "app.vard"\nfrom "app.vard" import rule "KIT-ONE"\n'
        )
        (folder / "vard.toml").write_text(
            ONE_FILE.replace('files = ["app.vard"]', 'files = ["*.vard"]')
        )
        graph = self.graph(folder)
        self.assertEqual(
            self.edges(graph, "imports"),
            [("child.vard", "app.vard#rule.KIT-ONE", "L2")],
        )
        self.assertEqual(
            self.edges(graph, "inherits"),
            [("child.vard#describe.Child", "app.vard#describe.Kit", "L1")],
        )

    def test_an_imported_code_is_the_code_of_the_imported_file(self):
        # kit.vard's chain opens a host value of the code's name, which the import of
        # the code does not bring: it is no term of kit.vard's own description.
        folder = self.one_file(
            'from "kit.vard" import denied\n\ndescribe App\n\nentity Item:\n'
            "    id: int identity\n    n: int where value > 0 else denied\n"
        )
        (folder / "p.vard").write_text(
            "describe P\n    > Parent.\n\ndescribe Q:\n    host denied: date\n"
        )
        (folder / "kit.vard").write_text(
            'describe Kit as P from "p.vard"\n\ncodes:\n    denied blocked\n'
        )
        self.assertEqual(
            self.edges(self.graph(folder), "imports"),
            [("app.vard", "kit.vard#code.denied", "L1")],
        )

    def test_an_imported_term_is_the_nearest_declaration_up_the_chain(self):
        folder = self.shop()
        web_ui = Path(os.path.relpath(WEB_UI, folder)).as_posix()
        imported = self.pairs(self.graph(folder), "imports")
        # admin_ui.vard specializes page and takes button from web_ui.vard.
        self.assertIn(("ui.vard", "admin_ui.vard#element.page"), imported)
        self.assertIn(("ui.vard", f"{web_ui}#element.button"), imported)
        self.assertNotIn(("ui.vard", f"{web_ui}#element.page"), imported)

    def test_a_description_inherits_its_parent(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "inherits"),
            [
                (f"specs/{child}", f"specs/{parent}", line)
                for child, parent, line in (
                    (
                        "actions.vard#describe.CrmActions",
                        "data.vard#describe.CrmData",
                        "L5",
                    ),
                    (
                        "actions_scenarios.vard#describe.CrmActionScenarios",
                        "actions.vard#describe.CrmActions",
                        "L1",
                    ),
                    ("data.vard#describe.CrmData", "crm.vard#describe.Crm", "L2"),
                    (
                        "journeys.vard#describe.CrmJourneys",
                        "ui.vard#describe.CrmScreens",
                        "L1",
                    ),
                    ("styling.vard#describe.CrmStyling", "crm.vard#describe.Crm", "L2"),
                    (
                        "ui.vard#describe.CrmScreens",
                        "actions.vard#describe.CrmActions",
                        "L4",
                    ),
                    (
                        "ui_kit.vard#describe.UiKit",
                        "styling.vard#describe.CrmStyling",
                        "L2",
                    ),
                    (
                        "ui_scenarios.vard#describe.CrmScreenScenarios",
                        "ui.vard#describe.CrmScreens",
                        "L1",
                    ),
                )
            ],
        )

    def test_a_specialized_element_inherits_the_element_of_its_base(self):
        folder = self.shop()
        web_ui = Path(os.path.relpath(WEB_UI, folder)).as_posix()
        inherited = self.pairs(self.graph(folder), "inherits")
        self.assertIn(
            ("admin_ui.vard#element.page", f"{web_ui}#element.page"), inherited
        )
        self.assertIn(
            ("admin_ui.vard#element.form", f"{web_ui}#element.form"), inherited
        )

    def test_an_element_specialized_from_an_imported_description_inherits_it(self):
        folder = self.one_file(SPECIALIZES)
        (folder / "kit.vard").write_text(
            RULED + "\nelement button:\n    title: text main\n"
        )
        graph = self.graph(folder)
        self.assertEqual(
            self.edges(graph, "inherits"),
            [("app.vard#element.button", "kit.vard#element.button", "L7")],
        )
        self.assertEqual(
            self.edges(graph, "imports"),
            [
                ("app.vard", "kit.vard#describe.Kit", "L1"),
                ("app.vard", "kit.vard#rule.KIT-ONE", "L1"),
            ],
        )

    def test_a_contract_governs_each_event_that_it_lists(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "governs"),
            [
                (
                    "specs/actions.vard#contract.crm",
                    f"specs/actions.vard#event.{event}",
                    "L15",
                )
                for event in (
                    "create_customer",
                    "delete_customer",
                    "move_customer",
                    "reset_customers",
                    "update_customer",
                )
            ],
        )

    def test_an_event_writes_each_state_that_it_states(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "writes"),
            [
                (
                    f"specs/actions.vard#event.{event}",
                    "specs/data.vard#state.customers",
                    line,
                )
                for event, line in (
                    ("create_customer", "L19"),
                    ("update_customer", "L25"),
                    ("delete_customer", "L31"),
                    ("move_customer", "L37"),
                    ("reset_customers", "L43"),
                )
            ],
        )

    def test_an_event_runs_each_action_of_its_effects(self):
        ran = self.pairs(self.graph(self.shop()), "runs")
        self.assertEqual(
            [
                action
                for event, action in ran
                if event == "actions.vard#event.change_status"
            ],
            ["actions.vard#action.log_activity", "actions.vard#action.reprice_orders"],
        )
        self.assertEqual(len(ran), 11)

    def test_a_declared_element_sends_the_events_of_the_elements_inside_it(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "sends"),
            [
                (
                    f"specs/ui.vard#element.{element}",
                    f"specs/actions.vard#event.{event}",
                    line,
                )
                for element, event, line in (
                    ("view.Workspace", "reset_customers", "L21"),
                    ("table.CustomerTable", "delete_customer", "L36"),
                    ("form.NewCustomerForm", "create_customer", "L45"),
                    ("form.EditCustomerForm", "update_customer", "L53"),
                    ("board.PipelineBoard", "move_customer", "L63"),
                )
            ],
        )

    def test_an_element_sends_both_events_of_an_if(self):
        sent = self.pairs(self.graph(self.shop()), "sends")
        form = "ui.vard#element.form.OrderForm"
        self.assertEqual(
            [event for element, event in sent if element == form],
            ["actions.vard#event.create_order", "actions.vard#event.update_order"],
        )

    def test_a_declared_element_places_the_declared_elements_that_it_names(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "places"),
            [
                (
                    f"specs/ui.vard#element.{element}",
                    f"specs/ui.vard#element.{placed}",
                    line,
                )
                for element, placed, line in (
                    ("view.Workspace", "table.CustomerTable", "L18"),
                    ("view.Workspace", "board.PipelineBoard", "L19"),
                    # After the action `open`, in the buttons of the toolbar and a row.
                    ("table.CustomerTable", "form.NewCustomerForm", "L32"),
                    ("table.CustomerTable", "form.EditCustomerForm", "L34"),
                )
            ],
        )

    def test_an_element_named_twice_or_in_a_reaction_is_placed_once(self):
        placed = self.pairs(self.graph(self.shop()), "places")
        # Two buttons of the table open the form.
        table = (
            "ui.vard#element.table.ProductOrdersTable",
            "ui.vard#element.form.OrderForm",
        )
        self.assertEqual(placed.count(table), 1)
        # The form's `on success` opens the page.
        self.assertIn(
            ("ui.vard#element.form.NewProductForm", "ui.vard#element.page.ProductPage"),
            placed,
        )

    def test_a_scenario_tests_the_event_that_it_attempts(self):
        graph = self.graph(self.crm())
        self.assertEqual(
            self.edges(graph, "tests"),
            [
                (
                    f"specs/actions_scenarios.vard#scenario.{scenario}",
                    f"specs/actions.vard#event.{event}",
                    line,
                )
                for scenario, event, line in (
                    (
                        "Creating a customer adds one record under the new id",
                        "create_customer",
                        "L11",
                    ),
                    (
                        "Editing a customer replaces its fields",
                        "update_customer",
                        "L17",
                    ),
                    (
                        "Deleting a customer removes only that record",
                        "delete_customer",
                        "L23",
                    ),
                    (
                        "Moving a customer changes only its stage",
                        "move_customer",
                        "L30",
                    ),
                    (
                        "Resetting the data replaces the customers with the seed",
                        "reset_customers",
                        "L40",
                    ),
                )
            ],
        )

    def test_the_shop_has_each_reference_between_two_nodes_once(self):
        graph = self.graph(self.shop())
        ids = set(self.ids(graph))
        found = [(e["source"], e["target"], e["relation"]) for e in graph["edges"]]
        self.assertEqual(len(found), len(set(found)))
        for source, target, _ in found:
            self.assertIn(source, ids)
            self.assertIn(target, ids)


class Output(Case):
    def test_output_writes_the_graph_to_a_file(self):
        folder = self.crm()
        _, printed, _ = self.run_in(folder)
        code, out, err = self.run_in(folder, "-o", "graph.json")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual((folder / "graph.json").read_text(), printed)

    def test_a_file_that_does_not_check_gives_no_graph(self):
        folder = self.crm(("specs/data.vard", "stage: Stage,", "stage: Step,"))
        (folder / "graph.json").write_text("kept")
        code, out, err = self.run_in(folder, "-o", "graph.json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("specs/data.vard:24: ", err)
        self.assertEqual((folder / "graph.json").read_text(), "kept")

    def test_a_pattern_that_finds_no_file_gives_no_graph(self):
        folder = self.crm()
        (folder / "vard.toml").write_text(
            TOML.replace('"specs/**/*.vard"', '"specs/**/*.vard", "screens/*.vard"')
        )
        code, out, err = self.run_in(folder)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: vard.toml:1: screens/*.vard finds no .vard file\n")

    def test_a_missing_root_gives_no_graph(self):
        folder = self.crm()
        (folder / "vard.toml").write_text(
            TOML.replace("specs/crm.vard", "specs/top.vard")
        )
        code, out, err = self.run_in(folder)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: specs/top.vard:1: no root file\n")

    def test_a_folder_without_a_project_gives_no_graph(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        code, out, err = self.run_in(Path(tmp.name).resolve())
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no vard.toml here or above", err)

    def test_a_file_that_cannot_be_written_exits_2(self):
        code, out, err = self.run_in(self.crm(), "-o", "missing/graph.json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("vard: missing/graph.json: ", err)


if __name__ == "__main__":
    unittest.main()
