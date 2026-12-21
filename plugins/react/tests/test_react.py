"""Write the React code of an interface with `vard generate react`.

`example` is a project whose interface uses each kind and each form that the generator
maps, and `expected` holds the files that the command writes for it. `app` holds
stand-ins of an application: each part, action, and the connection, declared with the
generated types and no code. The compiler, React's types, and React Router come from
`typescript/node_modules`, which `npm ci` installs there. No browser runs the code.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import ClassVar

from vard import cli
from vard.plugin import Type
from vard_react import _routed, _shape, _typed

HERE = Path(__file__).parent
REPO = HERE.parents[2]
TSC = HERE / "typescript" / "node_modules" / ".bin" / "tsc"
SOURCE = HERE.parent / "src" / "vard_react" / "__init__.py"

SETTINGS = """
[plugins.react]
out = "generated"
parts = "@/parts"
actions = "@/actions"
connection = "@/connection"
"""

# The guard that the generated function has for a required argument.
GUARD = """    if (draft.tenant === undefined) {
      return null;
    }
"""

# One change of a generated file, and a word of what the compiler then reports.
PLANTED = {
    "an argument that the event does not take": (
        "add-tenant-form.tsx",
        "{ tenant: draft.tenant }",
        '{ tenant: draft.tenant, note: "x" }',
        "note",
    ),
    "an event that the model does not have": (
        "add-tenant-form.tsx",
        'send("add_tenant"',
        'send("drop_tenant"',
        "drop_tenant",
    ),
    "a required argument that may be missing": (
        "add-tenant-form.tsx",
        GUARD,
        "",
        "undefined",
    ),
    "a slot that the part does not have": (
        "tenants-table.tsx",
        '<Button title="Add tenant"',
        '<Button title="Add tenant" subtitle="x"',
        "subtitle",
    ),
}

# The same for the example of one tenant's registry: a page with a parameter, tabs,
# rows with buttons, and forms that a row opens.
REGISTRY_PLANTED = {
    "a declared element without the page's parameters": (
        "tenant-page.tsx",
        "<PeopleTable page={page} members={members} />",
        "<PeopleTable members={members} />",
        "page",
    ),
    "a form opened without its argument": (
        "people-table.tsx",
        'setOpened({ element: "ChangePersonForm", m: row })',
        'setOpened({ element: "ChangePersonForm" })',
        "'m'",
    ),
    "a read without the page's parameters": (
        "tenant-page.tsx",
        "reads.members(page)",
        "reads.members()",
        "Expected 1 arguments",
    ),
    "an event without what goes beside it": (
        "people-table.tsx",
        "{ person: row.person }, { page, held }",
        "{ person: row.person }",
        "Expected 3 arguments",
    ),
    "a number where the event takes a text": (
        "people-table.tsx",
        "{ person: row.person }",
        "{ person: row.version }",
        "number",
    ),
    "a text where the event takes a whole number": (
        "change-person-form.tsx",
        "seen: m.version",
        "seen: m.person",
        "string",
    ),
    "an optional argument that may be undefined": (
        "connect-agent-form.tsx",
        "acts_for: draft.acts_for ?? null",
        "acts_for: draft.acts_for",
        "undefined",
    ),
    "values with no field of the input": (
        "change-person-form.tsx",
        "values={m}",
        "values={page}",
        "Partial",
    ),
    "a field that the row does not have": (
        "people-table.tsx",
        "${row.person} leaves",
        "${row.name} leaves",
        "name",
    ),
    "a tab without its name": (
        "tenant-page.tsx",
        '<Tab name="people" title="People">',
        '<Tab title="People">',
        "name",
    ),
    "options that are no list of texts": (
        "connect-agent-form.tsx",
        "options={person_names}",
        "options={page}",
        "Loaded",
    ),
    "a field to skip that the input does not have": (
        "connect-agent-form.tsx",
        "const skipWhenEmpty = [AgentEntry_acts_for] as const;",
        'const skipWhenEmpty = [{ ...AgentEntry_acts_for, name: "other" }] as const;',
        "other",
    ),
}

# The same for the example of two roots, whose pages open each other.
BOTH_PLANTED = {
    "a page opened without its parameter": (
        "tenants-table.tsx",
        "paths.TenantPage({ tenant: row.tenant })",
        "paths.TenantPage({})",
        "tenant",
    ),
    "a link to a page that the interface does not have": (
        "tenant-page.tsx",
        "paths.TenantsPage()",
        "paths.HomePage()",
        "HomePage",
    ),
    "a link without the page that it opens": (
        "tenant-page.tsx",
        '<Link title="Tenants" to={paths.TenantsPage()} />',
        '<Link title="Tenants" />',
        "to",
    ),
}

# A declaration of a name with a capital letter, as a component's.
DECLARED = re.compile(r"\b(?:function|class|const|let|var)\s+[A-Z]")
# A text or a comment of the code, which holds no declaration.
QUOTED = re.compile(
    r""""(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`|//[^\n]*|/\*.*?\*/""",
    re.DOTALL,
)


def inside(code: str) -> list[str]:
    """Each name with a capital letter that the code declares inside braces. A text
    and a comment are no code."""
    plain = QUOTED.sub(lambda found: " " * len(found.group()), code)
    return [
        found.group()
        for found in DECLARED.finditer(plain)
        if plain.count("{", 0, found.start()) > plain.count("}", 0, found.start())
    ]


# The files of the example, and lines of them that the tests change.
MODEL, GATEWAY, UI = "installation.vard", "gateway_ui.vard", "installation_ui.vard"
ACTION = "action activate(tenant: text?)"
PLACED = "    TenantsTable\n"
TITLE = '    title: "Tenants"\n'
ADDED = '    on success: notify "Tenant added"'
BUTTON = '    button "{}", on_click activate(absent)\n'


def kind(of: str, said: str, *lines: str) -> tuple[str, str, str]:
    """An edit that gives the example's description a specialization of a kind."""
    body = "".join(f"    {line}\n" for line in lines)
    return (
        GATEWAY,
        ACTION,
        f"element {of} as WebUI.{of}:\n    > {said}\n{body}\n{ACTION}",
    )


# What the generator reports for a changed example: the edits, and each line.
OUTSIDE = {
    "two slots give one prop": (
        [
            kind(
                "page",
                "A page with a banner.",
                "banner_text: text?",
                "bannerText: text?",
            ),
            (UI, TITLE, TITLE + '    banner_text: "One"\n    bannerText: "Two"\n'),
        ],
        [
            (
                "installation_ui.vard:13: the part Page takes the prop `bannerText` twice: "
                "here, and on line 12 of installation_ui.vard"
            )
        ],
    ),
    "two slots give one prop, each on an element of its own": (
        [
            kind(
                "page", "A page with a label.", "aria_label: text?", "ariaLabel: text?"
            ),
            (UI, TITLE, TITLE + '    aria_label: "One"\n'),
            (
                UI,
                "table TenantsTable:",
                'page Other:\n    path: "/other"\n    title: "Other"\n'
                + '    ariaLabel: "Two"\n'
                + BUTTON.format("One")
                + "\ntable TenantsTable:",
            ),
        ],
        [
            (
                "installation_ui.vard:26: the part Page takes the prop `ariaLabel` from two "
                "slots: from one here, and from another on line 12 of installation_ui.vard"
            )
        ],
    ),
    "a slot gives the prop of an element that a line opens": (
        [
            kind(
                "form",
                "A form that runs an action when it closes.",
                "on_close: action?",
            ),
            (
                UI,
                '    submit: "Add"\n',
                '    submit: "Add"\n    on_close: activate(absent)\n',
            ),
        ],
        [
            (
                "installation_ui.vard:30: the part FormDialog takes the prop `onClose` "
                "twice: here, and on line 36 of installation_ui.vard"
            )
        ],
    ),
    "two clauses follow one outcome": (
        [(UI, ADDED, ADDED + '\n    on success: notify "Once more"')],
        [
            (
                "installation_ui.vard:38: the part FormDialog takes the prop `onSuccess` "
                "twice: here, and on line 37 of installation_ui.vard"
            )
        ],
    ),
    "a slot takes a prop that React keeps": (
        [
            kind("page", "A page with a key.", "key: text?"),
            (UI, TITLE, TITLE + '    key: "a-value"\n'),
        ],
        [
            (
                "installation_ui.vard:12: the part Page would take the prop `key`, which "
                "React keeps for itself"
            )
        ],
    ),
    "a parameter of an action takes a word of the language": (
        [(GATEWAY, ACTION, "action activate(default: text?)")],
        [
            (
                "gateway_ui.vard:7: parameter default of action activate takes the name "
                "`default` in the generated code, which the language keeps for itself"
            )
        ],
    ),
    "a state takes a name that the code reads": (
        [
            (MODEL, "state tenants: set[Tenant]", "state Promise: set[Tenant]"),
            (MODEL, "before.tenants[tenant]", "before.Promise[tenant]"),
            (MODEL, "after.tenants[tenant]", "after.Promise[tenant]"),
            (UI, "rows: tenants", "rows: Promise"),
        ],
        [
            (
                "installation_ui.vard:9: the state Promise takes the name `Promise` in the "
                "generated code, which the language keeps for itself"
            ),
            (
                "installation_ui.vard:22: the state Promise takes the name `Promise` in the "
                "generated code, which the language keeps for itself"
            ),
        ],
    ),
    "an entity takes a name of the connection": (
        [
            (MODEL, "entity Tenant:", "entity Events:"),
            (MODEL, "state tenants: set[Tenant]", "state tenants: set[Events]"),
            (MODEL, "Tenant(tenant: tenant)", "Events(tenant: tenant)"),
            (
                UI,
                "input TenantInput: Tenant[tenant]",
                "input TenantInput: Events[tenant]",
            ),
        ],
        [
            (
                "installation.vard:9: the type of Events takes the name `Events`, which the "
                "generated connection keeps for another type"
            )
        ],
    ),
    "an input takes a name that the code reads": (
        [
            (UI, "input TenantInput: Tenant[tenant]", "input Partial: Tenant[tenant]"),
            (UI, "    input: TenantInput", "    input: Partial"),
        ],
        [
            (
                "installation_ui.vard:7: the input Partial takes the name `Partial` in the "
                "generated model, which the language keeps for itself"
            )
        ],
    ),
    "an exposed item takes a name of the parts": (
        [
            kind(
                "section",
                "A section that may show records.",
                "lines: collection?",
                "exposes label: item of lines",
            ),
            (
                UI,
                '                accept: "Activate"\n',
                '                accept: "Activate"\n    section "Records":\n'
                "        lines: tenants\n"
                + BUTTON.format("One").replace("    ", "        ", 1),
            ),
        ],
        [
            (
                "installation_ui.vard:22: the part Section names the type of its records "
                "`Label`, after the name that its kind exposes, and the generated "
                "descriptions of the parts keep that name for another type"
            )
        ],
    ),
    "two paths that differ by a last `/`": (
        [
            (
                UI,
                "table TenantsTable:",
                'page Other:\n    path: "/health"\n    title: "Other"\n'
                + BUTTON.format("One")
                + '\npage Third:\n    path: "/health/"\n    title: "Third"\n'
                + BUTTON.format("Two")
                + "\ntable TenantsTable:",
            )
        ],
        [
            (
                "installation_ui.vard:28: Third and Other have the paths /health/ and "
                "/health, which React Router reads as one path: a first or a last `/` "
                "makes no other path, and neither does the name of a parameter"
            )
        ],
    ),
    "a slot `children` of an element that holds elements": (
        [
            kind("page", "A page with a subtitle.", "children: text?"),
            (UI, TITLE, TITLE + '    children: "Subtitle"\n'),
        ],
        [
            (
                "installation_ui.vard:12: the part Page takes the elements that it holds "
                "as the prop `children`, and a slot gives it a prop of that name too"
            )
        ],
    ),
    "a `when` on a second line of a slot": (
        [(UI, TITLE, TITLE + '    title when true: "Optional"\n')],
        ["installation_ui.vard:12: the generator does not map a `when` yet"],
    ),
    "the value of an action, on a line of its own": (
        [
            (
                UI,
                ADDED,
                (
                    '    on success:\n        notify "Tenant added"\n'
                    '        notify (if true then "One" else "Two")'
                ),
            )
        ],
        [
            (
                "installation_ui.vard:39: action notify: the generator maps `absent`, a "
                "label, a text in scope, a text with insertions, or `refusal.message` "
                "as its value"
            )
        ],
    ),
    "an element's own on refused": (
        [(UI, ADDED, ADDED + '\n    on refused: notify "Try again"')],
        [
            (
                "installation_ui.vard:38: the generator maps the `on refused` of a "
                "description, and an element's own with a code, and not an element's "
                "own without a code yet"
            )
        ],
    ),
}

# The names of the example, none of which the generator's code holds.
# The same for the example of one tenant's registry: one change of registry_ui.vard, and
# each line that the generator then reports.
ROW_BUTTONS = """\
        button "MCP address", on_click open ServiceAddressForm(row)
        button "Remove":
            sends: remove_service(row.service)
            confirm:
                title: "Remove this service?"
                text: "No agent reaches {row.service} after that."
                accept: "Remove"
            on success: notify "Service removed"
"""
SEVERAL = (
    "and one of them takes parameters; the generator maps there a declared element "
    "of one page"
)
MISSING = (
    "the generator reads a field of a value that is never missing, and this one is of "
    "type Member?"
)
REGISTRY_OUTSIDE = {
    "a path that does not give the page's parameter": (
        'path: "/tenants/{tenant}"',
        'path: "/tenant"',
        [
            (
                "registry_ui.vard:49: the path of TenantPage gives no tenant; a page's "
                "path gives each of its parameters"
            )
        ],
    ),
    "a parameter that is a part of a part of the path": (
        'path: "/tenants/{tenant}"',
        'path: "/tenants/t-{tenant}"',
        [
            (
                "registry_ui.vard:49: slot path of page: the generator maps there a text "
                "whose insertions are the page's parameters, each a whole part of the "
                "path, as `/orders/{id}`"
            )
        ],
    ),
    "the row, read outside the lines of a slot part": (
        "    order: person\n",
        "    order: person\n    on_row: open ChangePersonForm(row)\n",
        [
            (
                "registry_ui.vard:75: parameter m of ChangePersonForm: the generator maps "
                "a name in scope as its argument"
            ),
            (
                "registry_ui.vard:75: row: the generator reads a parameter of the declared "
                "element or of its page, the item that a kind exposes to the lines of a "
                "slot, and a field of one of these"
            ),
        ],
    ),
    "the row, read in a text of a column": (
        "        person\n        contact\n",
        '        person\n        field row.contact, placeholder "{row.person}"\n',
        [
            (
                "registry_ui.vard:72: row.person: the generator reads a parameter of the "
                "declared element or of its page, the item that a kind exposes to the "
                "lines of a slot, and a field of one of these"
            ),
            (
                "registry_ui.vard:72: the generator maps an insertion that names, in "
                "scope, a text, a whole number, a record of an entity that one field "
                "keys, or a list or a set of these"
            ),
        ],
    ),
    "a slot part whose lines read the row in one table and not in another": (
        ROW_BUTTONS,
        '        button "Add", on_click open AddServiceForm\n',
        [
            (
                "registry_ui.vard:176: the part TableRowButtons takes a function of an "
                "item where the lines of the slot read the item, and elements where they "
                "do not; one part takes its children one way"
            )
        ],
    ),
    "two paths that differ in the name of a parameter": (
        "# ── People",
        (
            'page SamePage(other: text):\n    path: "/tenants/{other}"\n'
            "    title: other\n    content: []\n\n# ── People"
        ),
        [
            (
                "registry_ui.vard:67: SamePage and TenantPage have the paths "
                "/tenants/:other and /tenants/:tenant, which React Router reads as one "
                "path: a first or a last `/` makes no other path, and neither does the "
                "name of a parameter"
            )
        ],
    ),
    "a field of a parameter that may be missing": (
        "form ChangePersonForm(m: Member):",
        "form ChangePersonForm(m: Member?):",
        [
            (
                "registry_ui.vard:106: slot values of form: the generator maps there a "
                "value that is never missing, and m is of type Member?"
            ),
            f"registry_ui.vard:107: m.person: {MISSING}",
            (
                "registry_ui.vard:107: the generator maps an insertion that names, in "
                "scope, a text, a whole number, a record of an entity that one field "
                "keys, or a list or a set of these"
            ),
            f"registry_ui.vard:117: m.person: {MISSING}",
            f"registry_ui.vard:117: m.version: {MISSING}",
        ],
    ),
    "a declared element on two pages, one of which takes parameters": (
        "# ── People",
        (
            'page OtherPage:\n    path: "/other"\n    title: "Other"\n    PeopleTable\n\n'
            "# ── People"
        ),
        [
            (
                "registry.vard:43: the pages OtherPage and TenantPage read members, and "
                "one of them takes parameters; the generator maps there a read of one "
                "page"
            ),
            (
                f"registry_ui.vard:73: PeopleTable stands on the pages OtherPage and "
                f"TenantPage, {SEVERAL}"
            ),
            (
                f"registry_ui.vard:92: AddPersonForm stands on the pages OtherPage and "
                f"TenantPage, {SEVERAL}"
            ),
            (
                f"registry_ui.vard:107: ChangePersonForm stands on the pages OtherPage and "
                f"TenantPage, {SEVERAL}"
            ),
        ],
    ),
}

APPLICATION = (
    "tenant",
    "installation",
    "gateway",
    "activate",
    "notify",
    "registry",
    "member",
    "person",
    "agent",
    "credential",
    "service",
    "token",
)


# A project of two roots, each of which declares an event `change_setting`, and a
# page of each root with a form that sends its root's event.
RULES = """\
describe {name}
    > The settings of {said}.

entity {entity}:
    slug: text identity
        > The slug.

state {state}: set[{entity}]

contract {contract}
    actors: administrator
    default deny: not_permitted
    events: change_setting

codes:
    not_permitted  blocked, label "Not permitted"

event change_setting(setting: text, value: text) by administrator:
    > Any setting that the administrator changes is admitted.
"""
SCREENS = """\
from "ui.vard" import page, form, field, button, open, SettingInput

describe {name}Screens as {name} from "{file}"
    > The screens of {said}.

page {name}Page:
    path: "/{path}"
    title: "{name}"
    button "Change setting", on_click open Change{name}SettingForm

form Change{name}SettingForm:
    input: SettingInput
    title: "Change setting"
    dialog: true
    field setting
    field draft.value
    submit: "Save"
    sends: change_setting(draft.setting, draft.value)
"""
ONE_NAME = {
    "vard.toml": (
        '[project]\nnotation = 1\nroots = ["shop.vard", "branch.vard"]\n'
        'files = ["shop.vard", "branch.vard", "shop_screens.vard", "branch_screens.vard"]\n'
        "\n[plugins.webui]\n" + SETTINGS
    ),
    "ui.vard": (
        'describe ShopUI as WebUI from "webui/web_ui.vard"\n'
        "    > The web UI of the shop's administrator.\n\n"
        "struct SettingEntry:\n    setting: text\n    value: text\n\n"
        "input SettingInput: SettingEntry[setting, value]\n"
    ),
    "shop.vard": RULES.format(
        name="Shop",
        said="the whole shop",
        entity="Branch",
        state="branches",
        contract="shop",
    ),
    "branch.vard": RULES.format(
        name="BranchRules",
        said="one branch",
        entity="Item",
        state="items",
        contract="branch",
    ),
    "shop_screens.vard": SCREENS.format(
        name="Shop", file="shop.vard", said="the whole shop", path=""
    ),
    "branch_screens.vard": SCREENS.format(
        name="BranchRules", file="branch.vard", said="one branch", path="branch"
    ),
}
EVENT = "event change_setting(setting: text, value: text) by administrator:\n"
CODE = '    not_permitted  blocked, label "Not permitted"\n'
LISTED = "codes:\n"
ENTRY = "two events of the name change_setting take one entry in the generated events"
CODES = "two codes of the name {} take one entry in the generated events"


class Case(unittest.TestCase):
    """Each test runs in a new folder, which is the project's. PROJECT holds the
    example, the files that the command is to write for it, and the stand-ins."""

    PROJECT = HERE
    COUNT = 9
    PAGES: ClassVar[list[str]] = ["./tenants-page"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)

    def example(self, *edits: tuple[str, str, str]) -> None:
        """The example in this folder, with each edit made: a file, a text that stands
        in it once, and the text that takes its place."""
        shutil.copytree(self.PROJECT / "example", ".", dirs_exist_ok=True)
        for file, old, new in edits:
            path = Path(file)
            text = path.read_text()
            self.assertEqual(text.count(old), 1, old)
            path.write_text(text.replace(old, new))

    def generate(self) -> tuple[int, str]:
        """Run the command: its exit code, and what it prints on stderr."""
        printed, err = io.StringIO(), io.StringIO()
        with redirect_stdout(printed), redirect_stderr(err):
            code = cli.main(["generate", "react"])
        self.assertEqual(printed.getvalue(), "")
        return code, err.getvalue()

    def written(self) -> dict[str, str]:
        folder = Path("generated")
        if not folder.is_dir():
            return {}
        return {p.name: p.read_text() for p in sorted(folder.iterdir())}


class Example(Case):
    def test_the_command_writes_the_expected_files(self):
        self.example()
        self.assertEqual(self.generate(), (0, ""))
        expected = {
            p.name: p.read_bytes()
            for p in sorted((self.PROJECT / "expected").iterdir())
        }
        self.assertEqual(len(expected), self.COUNT)
        written = {p.name: p.read_bytes() for p in Path("generated").iterdir()}
        self.assertEqual(sorted(written), sorted(expected))
        for name, data in expected.items():
            with self.subTest(name):
                self.assertEqual(written[name], data)

    def test_a_second_run_writes_the_same_bytes(self):
        self.example()
        self.assertEqual(self.generate(), (0, ""))
        first = {p.name: p.read_bytes() for p in Path("generated").iterdir()}
        self.assertEqual(self.generate(), (0, ""))
        second = {p.name: p.read_bytes() for p in Path("generated").iterdir()}
        self.assertEqual(first, second)

    def test_the_command_runs_in_a_folder_below_the_project(self):
        self.example()
        os.mkdir("below")
        os.chdir("below")
        self.assertEqual(self.generate(), (0, ""))
        os.chdir("..")
        expected = {
            p.name: p.read_text() for p in sorted((self.PROJECT / "expected").iterdir())
        }
        self.assertEqual(self.written(), expected)


class RegistryExample(Example):
    """The example of one tenant's registry."""

    PROJECT = HERE / "registry"
    COUNT = 16

    def expected(self) -> dict[str, str]:
        folder = self.PROJECT / "expected"
        return {p.name: p.read_text() for p in sorted(folder.iterdir())}

    def test_a_column_written_as_a_field_of_the_row_is_the_column_of_the_field(self):
        self.example(
            (
                "registry_ui.vard",
                "        person\n        contact\n",
                "        row.person\n        field row.contact\n",
            )
        )
        self.assertEqual(self.generate(), (0, ""))
        self.assertEqual(self.written(), self.expected())

    def test_a_subject_slot_reads_the_item_around_its_element(self):
        # A kind that exposes an item of the same name as the kind around it. Its
        # slot marked `subject` is read before the element has an item, so the line
        # reads the row of the cards.
        kinds = (
            "element cards:\n"
            "    > Records as cards, each with the elements of the content.\n"
            "    rows: collection  subject\n"
            "    content: list[element]  main\n"
            "    controls: list[element]?\n"
            "    exposes row: item of rows\n\n"
            "element selection:\n"
            "    > One of the options, chosen for a value.\n"
            "    of: value  subject\n"
            "    options: collection?\n"
            "    exposes row: item of options\n\n"
        )
        tabs = '    tabs:\n        query: "tab"\n'
        placed = (
            "    cards:\n        rows: members\n        field row.person\n"
            "        controls:\n"
            '            section:\n                title: "{row.person}"\n'
            '                button "Person"\n'
            "            selection:\n                of: row.person\n"
        )
        self.example(
            ("admin_ui.vard", ACTION, kinds + ACTION),
            ("registry_ui.vard", "table, form,", "table, cards, selection, form,"),
            ("registry_ui.vard", tabs, placed + tabs),
        )
        self.assertEqual(self.generate(), (0, ""))
        page = self.written()["tenant-page.tsx"]
        self.assertIn(
            "        <Field of={Member_person} />\n        <CardsControls>\n", page
        )
        self.assertIn("{(row: Member) => (\n", page)
        self.assertIn("<Selection of={row.person} />\n", page)

    # The model declares a kind of element with the name of a field, so a line reads
    # the bare name as the kind, and `vard check` takes the field as a path.
    KIND = (
        "\ndescribe Bindings:\n"
        "    > A description that declares a kind of element with the name of a "
        "field.\n\n"
        "    element version for describe:\n"
        "        > The version of a description.\n"
        "        number: text  main\n"
    )
    LAST = (
        "event set_agent_credential(agent: text) by administrator:\n"
        "    requires:\n"
        "        exists before.connected_agents[agent]  else agent_not_connected\n"
    )

    def test_a_column_of_a_field_named_as_a_kind_of_element_is_written_as_a_path(self):
        self.example(
            ("registry.vard", self.LAST, self.LAST + self.KIND),
            (
                "registry_ui.vard",
                "        contact\n        version\n",
                "        contact\n        row.version\n",
            ),
        )
        self.assertEqual(self.generate(), (0, ""))
        self.assertEqual(self.written(), self.expected())

    def test_a_table_is_ordered_by_a_field_named_as_a_kind_of_element(self):
        # A sort key is a field by the type of its slot, so its line writes the bare
        # name, also where a line of another slot reads the name as the kind.
        self.example(
            ("registry.vard", self.LAST, self.LAST + self.KIND),
            (
                "registry_ui.vard",
                "        contact\n        version\n    order: person\n",
                "        contact\n        row.version\n    order: version desc\n",
            ),
        )
        self.assertEqual(self.generate(), (0, ""))
        self.assertIn(
            "const order = [{ by: Member_version, descending: true }] as const;\n",
            self.written()["people-table.tsx"],
        )

    def test_a_name_of_a_clause_may_be_refusal(self):
        # The clause binds the code's argument as `refusal`, so `refusal.message`
        # is a field of the argument there, and not the refusal's message.
        self.example(
            (
                "registry.vard",
                "token_awaits_outcome(awaiting: set[Operation])",
                "token_awaits_outcome(detail: Detail)",
            ),
            (
                "registry.vard",
                "else token_awaits_outcome(awaiting)",
                'else token_awaits_outcome(Detail(message: "specific"))',
            ),
            (
                "registry.vard",
                "entity Member:\n",
                "struct Detail:\n    message: text\n\nentity Member:\n",
            ),
            (
                "admin_ui.vard",
                "action activate(tenant: text?)\n",
                (
                    "action toast(message: text)\n    > Shows a text.\n\n"
                    "action activate(tenant: text?)\n"
                ),
            ),
            (
                "registry_ui.vard",
                "notify, open, activate",
                "notify, open, activate, toast",
            ),
            (
                "registry_ui.vard",
                (
                    "    on refused token_awaits_outcome(awaiting):\n"
                    '        notify "Operations {awaiting} of {a.agent} await their outcome"\n'
                ),
                "    on refused token_awaits_outcome(refusal): toast refusal.message\n",
            ),
        )
        self.assertEqual(self.generate(), (0, ""))
        self.assertIn(
            'if (refusal.code === "token_awaits_outcome") '
            "{ toast(refusal.arguments.detail.message); }",
            self.written()["agent-token-form.tsx"],
        )

    def test_a_name_around_an_element_that_is_refusal_is_not_the_refusal(self):
        # A kind exposes its item as `refusal`. In a reaction to a refusal the
        # name is the refusal all the same, in the description's default
        # reaction and in a clause of the element that binds no such name.
        self.example(
            (
                "admin_ui.vard",
                "element secret_field:\n",
                (
                    "element cards:\n    > Cards of records.\n"
                    "    rows: collection subject\n    content: list[element] main\n"
                    "    exposes refusal: item of rows\n\nelement secret_field:\n"
                ),
            ),
            (
                "registry_ui.vard",
                "notify, open, activate",
                "notify, open, activate, cards",
            ),
            (
                "registry_ui.vard",
                "    tabs:\n        query:",
                (
                    "    cards:\n        rows: members\n"
                    '        button "Remove":\n'
                    '            sends: remove_person("bob")\n'
                    "            on refused person_not_on_list: notify refusal.message\n"
                    "    tabs:\n        query:"
                ),
            ),
        )
        self.assertEqual(self.generate(), (0, ""))
        self.assertIn(
            "onRefused={(refusal) => { "
            'if (refusal.code === "person_not_on_list") { notify(refusal.message); } '
            "else { notify(refusal.message); } }}",
            self.written()["tenant-page.tsx"],
        )

    def test_a_refusal_with_a_code_has_a_handler_without_a_default_reaction(self):
        # The description gives no reaction to a refusal here. The form's handler
        # runs for its two codes and for no other, and no other element has one.
        self.example(
            ("admin_ui.vard", "on refused: notify refusal.message\n", ""),
        )
        self.assertEqual(self.generate(), (0, ""))
        written = self.written()
        self.assertIn(
            "onRefused={(refusal) => { "
            'if (refusal.code === "token_awaits_outcome") { notify({ id: null, text: '
            '`Operations ${refusal.arguments.awaiting.map(Operation_key).join(", ")} '
            "of ${a.agent} await their outcome` }); } "
            'else if (refusal.code === "agent_not_connected") { notify({ id: null, '
            "text: `Agent ${ConnectedAgent_key(a)} is not connected` }); } }}",
            written["agent-token-form.tsx"],
        )
        others = [name for name in written if name != "agent-token-form.tsx"]
        self.assertEqual([name for name in others if "onRefused=" in written[name]], [])


class BothExample(Example):
    """The example of two roots: the installation and one tenant's registry in one
    application, whose pages open each other."""

    PROJECT = HERE / "both"
    COUNT = 20


class OneName(Case):
    """Two events of one name, one of each of two roots, that have the same
    parameters, the same response, and the same codes take one entry in the
    generated events."""

    def test_two_events_that_agree_take_one_entry(self):
        for name, text in ONE_NAME.items():
            Path(name).write_text(text)
        self.assertEqual(self.generate(), (0, ""))
        written = self.written()
        self.assertIn("change-shop-setting-form.tsx", written)
        self.assertIn("change-branch-rules-setting-form.tsx", written)
        events = written["events.ts"]
        self.assertEqual(events.count("  change_setting: {"), 1)
        self.assertEqual(events.count("  not_permitted: "), 2)
        for name in ("events.ts", "connection.ts"):
            with self.subTest(name):
                self.assertTrue(
                    written[name].startswith(
                        "// Generated by vard from branch.vard, branch_screens.vard, "
                        "shop.vard, and shop_screens.vard. Do not edit.\n"
                    )
                )
        sent = 'await send("change_setting", { setting: draft.setting, value: draft.value }, { held })'
        for name in (
            "change-shop-setting-form.tsx",
            "change-branch-rules-setting-form.tsx",
        ):
            with self.subTest(name):
                self.assertIn(sent, written[name])


class Settings(Case):
    def settings(self, text: str) -> tuple[int, str]:
        self.example()
        toml = Path("vard.toml").read_text()
        Path("vard.toml").write_text(toml[: toml.index("[plugins.react]")] + text)
        return self.generate()

    def test_a_missing_setting_is_a_problem(self):
        code, err = self.settings('[plugins.react]\nout = "generated"\n')
        self.assertEqual(code, 2)
        self.assertEqual(
            err, "vard: vard.toml:1: [plugins.react] needs `parts`, a path as a text\n"
        )
        self.assertEqual(self.written(), {})

    def test_an_unknown_setting_is_a_problem(self):
        code, err = self.settings(
            '[plugins.react]\nout = "generated"\nparts = "a"\nactions = "b"\n'
            'connection = "c"\ncomponents = "d"\n'
        )
        self.assertEqual(code, 2)
        self.assertEqual(
            err, "vard: vard.toml:1: [plugins.react] has no setting `components`\n"
        )

    def test_the_settings_name_the_application_modules(self):
        code, err = self.settings(
            '[plugins.react]\nout = "web/made"\nparts = "../ui"\n'
            'actions = "../do/"\nconnection = "../server"\n'
        )
        self.assertEqual((code, err), (0, ""))
        form = Path("web/made/add-tenant-form.tsx").read_text()
        self.assertIn('import { notify } from "../do/notify";', form)
        self.assertIn('import { send } from "../server";', form)
        self.assertIn('import { FormDialog } from "../ui/form-dialog";', form)


class Refusal(Case):
    """An interface with what the generator does not map: the command writes no file
    and names each place."""

    def refused(self) -> list[str]:
        before = sorted(str(p) for p in Path(".").rglob("*"))
        code, err = self.generate()
        self.assertEqual(code, 2)
        self.assertEqual(sorted(str(p) for p in Path(".").rglob("*")), before)
        lines = err.splitlines()
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r"^vard: [^:]+\.vard:[1-9][0-9]*: \S")
        self.assertEqual(len(lines), len(set(lines)))
        return lines

    def assert_named(self, lines: list[str], file: str, message: str) -> None:
        found = [x for x in lines if x.startswith(f"vard: {file}:") and message in x]
        self.assertTrue(found, f"no place of {file} with: {message}")

    def test_the_shop_is_reported(self):
        shutil.copytree(REPO / "examples/shop", ".", dirs_exist_ok=True)
        Path("vard.toml").write_text(
            '[project]\nnotation = 1\nroots = ["app.vard"]\nfiles = ["*.vard"]\n\n'
            "[plugins.webui]\n" + SETTINGS
        )
        lines = self.refused()
        for file, message in (
            ("model.vard", "field tax_pct of Product is of type decimal?"),
            (
                "actions.vard",
                "parameter status of change_status is of type ProductStatus",
            ),
            (
                "ui.vard",
                (
                    "parameter id of ProductPage is of type int; a page's path gives a "
                    "parameter of type text"
                ),
            ),
            ("ui.vard", "the value client_today of the host is of type date"),
            ("ui.vard", "does not map a `let` yet"),
            ("ui.vard", "does not map a `when` yet"),
            (
                "ui.vard",
                "maps an insertion that names, in scope, a text, a whole number",
            ),
            ("ui.vard", "row.id: the generator reads a parameter of the declared"),
            ("ui.vard", "slot enabled of form is of type condition?"),
            ("ui.vard", "slot page_size of table is of type int?"),
            (
                "ui.vard",
                "the generator maps an action with one value: `absent`, a label",
            ),
            ("ui.vard", "slot sends of form: the generator maps one event with its"),
            ("ui.vard", "maps an input that takes fields of one entity or struct"),
            (
                "ui.vard",
                "does not map an argument of a declared element that a line places",
            ),
            (
                "ui.vard",
                "parameter order of OrderForm: the generator maps a name in scope",
            ),
        ):
            with self.subTest(message):
                self.assert_named(lines, file, message)
        # A reaction is a place of its own, also where the event's line is another.
        chosen = [
            x
            for x in lines
            if x.startswith(("vard: ui.vard:227:", "vard: ui.vard:230:"))
        ]
        self.assertEqual(
            chosen,
            [
                (
                    "vard: ui.vard:227: slot sends of form: the generator maps one event with "
                    "its arguments there, and not a value of this form"
                ),
                (
                    "vard: ui.vard:230: action notify: the generator maps `absent`, a label, "
                    "a text in scope, a text with insertions, or `refusal.message` as its "
                    "value"
                ),
            ],
        )

    def test_an_interface_on_another_description_is_reported(self):
        shutil.copytree(REPO / "tests" / "fixtures" / "crm", ".", dirs_exist_ok=True)
        with open("vard.toml", "a") as f:
            f.write(SETTINGS)
        lines = self.refused()
        self.assert_named(
            lines,
            "specs/ui.vard",
            "table is a kind of UiKit; the generator maps the kinds of WebUI, which "
            "webui/web_ui.vard gives, their specializations, and the kinds of a "
            "description that refines WebUI",
        )
        # An element of another description is one place, whatever its lines hold:
        # the form of line 47 takes a parameter, and the tabs of lines 18 and 19 have
        # names.
        self.assertEqual([x for x in lines if "is a kind of UiKit" not in x], [])
        self.assertEqual(len(lines), 17)

    def test_what_the_code_cannot_hold_is_reported(self):
        for name, (edits, expected) in OUTSIDE.items():
            with self.subTest(name):
                self.example(*edits)
                self.assertEqual(self.refused(), [f"vard: {line}" for line in expected])

    def test_what_the_code_of_the_registry_cannot_hold_is_reported(self):
        for name, (old, new, expected) in REGISTRY_OUTSIDE.items():
            with self.subTest(name):
                shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
                ui = Path("registry_ui.vard")
                text = ui.read_text()
                self.assertEqual(text.count(old), 1)
                ui.write_text(text.replace(old, new))
                self.assertEqual(self.refused(), [f"vard: {line}" for line in expected])

    def test_a_field_of_an_enum_whose_values_carry_fields_is_reported(self):
        # The generated type of an enum is one of its values, each as a text, which
        # cannot hold the fields that a value carries.
        shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
        rules = Path("registry.vard")
        text = rules.read_text()
        old = '    pending,  label "Pending"\n'
        self.assertEqual(text.count(old), 1)
        rules.write_text(
            text.replace(old, '    pending, label "Pending":\n        note: text\n')
        )
        self.assertEqual(
            self.refused(),
            [
                (
                    "vard: registry.vard:42: field status of Operation is of type "
                    "OperationStatus; the generator maps a text without a bound, an int, "
                    "an entity, a struct, and a list or a set of these, and an enum "
                    "whose values carry no fields"
                )
            ],
        )

    def test_a_second_clause_of_one_code_is_reported(self):
        # `vard check` takes two clauses of one code. The first one runs, so the
        # generator writes no second one.
        shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
        ui = Path("registry_ui.vard")
        text = ui.read_text()
        old = (
            '    on refused agent_not_connected: notify "Agent {a} is not connected"\n'
        )
        self.assertEqual(text.count(old), 1)
        ui.write_text(
            text.replace(old, old + "    on refused agent_not_connected: notify lost\n")
        )
        self.assertEqual(
            self.refused(),
            [
                (
                    "vard: registry_ui.vard:168: the element has a second `on refused` "
                    "for the code agent_not_connected; the generator maps one clause "
                    "for each code"
                )
            ],
        )

    def test_a_field_of_an_enum_in_an_element_or_in_a_text_is_reported(self):
        # The generated model types a field of an enum. An element shows or fills
        # a text or a whole number, and a text inserts no value of an enum.
        shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
        for file, old, new in (
            (
                "registry.vard",
                "    contact: text\n    version: int\n",
                '    contact: text\n    version: int\n    status: OperationStatus = "pending"\n',
            ),
            (
                "registry_ui.vard",
                "        contact\n        version\n    order: person\n",
                "        contact\n        version\n        status\n    order: person\n",
            ),
            ("registry_ui.vard", '"{row.person} leaves', '"{row.status} leaves'),
            (
                "registry_ui.vard",
                "struct TokenEntry:\n    service: text\n",
                (
                    "struct TokenEntry:\n    service: text\n    mode: OperationStatus\n"
                    "    modes: list[OperationStatus]\n"
                ),
            ),
            (
                "registry_ui.vard",
                "input TokenInput: TokenEntry[service]",
                "input TokenInput: TokenEntry[service, mode, modes]",
            ),
        ):
            text = Path(file).read_text()
            self.assertEqual(text.count(old), 1)
            Path(file).write_text(text.replace(old, new))
        self.assertEqual(
            self.refused(),
            [
                (
                    "vard: registry.vard:25: field status of Member is of type "
                    "OperationStatus; the generator maps a field of type text or int in an "
                    "element"
                ),
                (
                    "vard: registry_ui.vard:35: field mode of TokenEntry is of type "
                    "OperationStatus; the generator maps no field of an enum in an input "
                    "yet"
                ),
                (
                    "vard: registry_ui.vard:36: field modes of TokenEntry is of type "
                    "list[OperationStatus]; the generator maps no field of an enum in an "
                    "input yet"
                ),
                (
                    "vard: registry_ui.vard:85: the generator maps an insertion that names, "
                    "in scope, a text, a whole number, a record of an entity that one "
                    "field keys, or a list or a set of these"
                ),
            ],
        )

    def test_two_events_of_one_name_that_differ_are_reported(self):
        # The generator meets the branch's form first, and reports the difference
        # at the shop's form, which sends the second event of the name.
        entry = f"shop_screens.vard:18: {ENTRY}, and their"
        codes = "shop_screens.vard:18: " + CODES
        said = "    > Any setting that the administrator changes is admitted.\n"
        named = said + '    requires:\n        setting != ""  else unnamed{}\n'
        unnamed = CODE + '    unnamed{}  blocked, label "No name"\n'
        branch, shop = "branch.vard", "shop.vard"
        cases = {
            "a parameter": (
                [(branch, EVENT, EVENT.replace("value: text", "value: text?"))],
                (
                    f"{entry} parameters differ: (setting: text, value: text?) in "
                    "branch.vard:18 and (setting: text, value: text) in shop.vard:18"
                ),
            ),
            "the response": (
                [(branch, said, said + "    returns:\n        version: int\n")],
                (
                    f"{entry} responses differ: (version: int) in branch.vard:18 and () "
                    "in shop.vard:18"
                ),
            ),
            "the codes": (
                [
                    (branch, said, named.format("")),
                    (branch, CODE, unnamed.format("")),
                ],
                (
                    f"{entry} codes differ: not_permitted and unnamed in branch.vard:19 "
                    "and not_permitted in shop.vard:18"
                ),
            ),
            "the label of a code": (
                [(branch, CODE, '    not_permitted  blocked, label "Refused"\n')],
                (
                    f"{codes.format('not_permitted')}, and their labels differ: "
                    '"Refused" in branch.vard:16 and "Not permitted" in shop.vard:16'
                ),
            ),
            "the parameters of a code": (
                [
                    (branch, said, named.format("(setting)")),
                    (branch, CODE, unnamed.format("(setting: text)")),
                    (shop, said, named.format("")),
                    (shop, CODE, unnamed.format("")),
                ],
                (
                    f"{codes.format('unnamed')}, and their parameters differ: (setting: "
                    "text) in branch.vard:17 and () in shop.vard:17"
                ),
            ),
            # A record counts by its name, and the generated model holds one type
            # of each name: two structs of one name are reported as two.
            "a record of the response": (
                [
                    (file, said, said + "    returns:\n        last: Change\n")
                    for file in (branch, shop)
                ]
                + [
                    (file, LISTED, "struct Change:\n    value: text\n\n" + LISTED)
                    for file in (branch, shop)
                ],
                (
                    "shop_screens.vard:18: two entities or structs of the name Change take "
                    "one type in the generated model"
                ),
            ),
            # The same holds for a record that only a code names, also where two
            # events of two names report the code.
            "a record of a code of two events of two names": (
                [
                    (branch, "change_setting", "change_branch_setting"),
                    ("branch_screens.vard", "change_setting", "change_branch_setting"),
                ]
                + [
                    edit
                    for file, value in ((branch, '"bad"'), (shop, "1"))
                    for edit in (
                        (
                            file,
                            LISTED,
                            f"struct Detail:\n    value: {'text' if file == branch else 'int'}\n\n"
                            + LISTED,
                        ),
                        (
                            file,
                            CODE,
                            CODE
                            + '    failed(detail: Detail)  blocked, label "Failed"\n',
                        ),
                        (
                            file,
                            said,
                            said
                            + f'    requires:\n        setting != ""  else failed(Detail(value: {value}))\n',
                        ),
                    )
                ],
                (
                    "shop_screens.vard:18: two entities or structs of the name Detail take "
                    "one type in the generated model"
                ),
            ),
        }
        for name, (edits, expected) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                os.chdir(folder)
                for file, text in ONE_NAME.items():
                    Path(file).write_text(text)
                for file, old, new in edits:
                    text = Path(file).read_text()
                    self.assertIn(old, text)
                    Path(file).write_text(text.replace(old, new))
                self.assertEqual(self.refused(), [f"vard: {expected}"])

    def test_an_argument_of_a_page_of_another_form_is_reported(self):
        shutil.copytree(HERE / "both" / "example", ".", dirs_exist_ok=True)
        ui = Path("installation_ui.vard")
        text = ui.read_text()
        self.assertEqual(text.count("open TenantPage(row.tenant)"), 1)
        ui.write_text(
            text.replace(
                "open TenantPage(row.tenant)",
                'open TenantPage(if true then "a" else "b")',
            )
        )
        lines = self.refused()
        self.assertEqual(
            lines[0],
            "vard: installation_ui.vard:33: parameter tenant of TenantPage: the "
            "generator maps a name in scope or a text as its argument",
        )

    def test_a_frame_of_another_form_is_reported(self):
        app = 'app AdminApp "Gateway":'
        home = "    home: TenantsPage\n"
        second = f'app OtherApp "Other":\n{home}\n{app}'
        reading = (
            "element app as WebUI.app:\n    > With the tenants.\n"
            "    tenants: collection?\n\nelement button as WebUI.button:"
        )
        for name, (edits, expected) in {
            "a second frame": (
                [("installation_ui.vard", app, second)],
                (
                    "installation_ui.vard:13: AdminApp is a second frame, after "
                    "OtherApp; the generator maps one frame of an application"
                ),
            ),
            "a frame inside a page": (
                [
                    (
                        "installation_ui.vard",
                        "    TenantsTable\n",
                        '    TenantsTable\n    app "Nested":\n        home: TenantsPage\n',
                    )
                ],
                (
                    "installation_ui.vard:20: a frame stands inside TenantsPage; the "
                    "generator maps a frame declared at the top of a file, around every "
                    "page"
                ),
            ),
            "a frame with parameters": (
                [
                    (
                        "installation_ui.vard",
                        app,
                        'app AdminApp(tenant: text) "Gateway":',
                    )
                ],
                (
                    "installation_ui.vard:10: AdminApp takes parameters; the generator "
                    "maps a frame without parameters, which every page shows"
                ),
            ),
            "a home with parameters": (
                [("installation_ui.vard", home, '    home: TenantPage("a")\n')],
                (
                    "installation_ui.vard:11: slot home of app names TenantPage, which "
                    "takes parameters; the generator maps a home without parameters, "
                    "where the application opens"
                ),
            ),
            "a frame that reads a state": (
                [
                    ("admin_ui.vard", "element button as WebUI.button:", reading),
                    ("installation_ui.vard", home, home + "    tenants: tenants\n"),
                ],
                (
                    "installation_ui.vard:10: AdminApp reads tenants; the generator "
                    "maps a frame that reads no state and no value of the host"
                ),
            ),
        }.items():
            with self.subTest(name):
                shutil.copytree(HERE / "both" / "example", ".", dirs_exist_ok=True)
                for file, old, new in edits:
                    text = Path(file).read_text()
                    self.assertEqual(text.count(old), 1, old)
                    Path(file).write_text(text.replace(old, new))
                self.assertEqual(self.refused(), [f"vard: {expected}"])

    def test_a_name_that_the_generated_code_keeps_is_reported(self):
        ui = "registry_ui.vard"
        for name, (edits, expected) in {
            "a page's parameter named as what the router gives the loader": (
                (
                    (
                        "page TenantPage(tenant: text):",
                        "page TenantPage(params: text):",
                    ),
                    ('path: "/tenants/{tenant}"', 'path: "/tenants/{params}"'),
                    ("    title: tenant\n", "    title: params\n"),
                    ("on_click: activate(tenant)", "on_click: activate(params)"),
                    ("attempt of {tenant} against", "attempt of {params} against"),
                ),
                (
                    "registry_ui.vard:48: what the router gives the page's loader and "
                    "parameter params of TenantPage both take the name `params` in the "
                    "generated file of TenantPage"
                ),
            ),
            "a parameter of an element that a line opens, named as the open element": (
                (
                    (
                        "form ChangePersonForm(m: Member):",
                        "form ChangePersonForm(element: Member):",
                    ),
                    ("    values: m\n", "    values: element\n"),
                    ('title: "Change {m.person}"', 'title: "Change {element.person}"'),
                    (
                        "change_person(m.person, m.version,",
                        "change_person(element.person, element.version,",
                    ),
                ),
                (
                    "registry_ui.vard:102: parameter element of ChangePersonForm takes "
                    "the name `element` where a line opens ChangePersonForm, which the "
                    "generated code keeps for the name of the open element"
                ),
            ),
        }.items():
            with self.subTest(name):
                shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
                text = Path(ui).read_text()
                for old, new in edits:
                    self.assertEqual(text.count(old), 1, old)
                    text = text.replace(old, new)
                Path(ui).write_text(text)
                self.assertEqual(self.refused(), [f"vard: {expected}"])

    def test_an_item_of_an_element_without_records_is_not_the_item_around_it(self):
        # A kind exposes an item of a slot that an element may leave unset. Inside
        # such an element the item is its own, and not the row of the element around
        # it, so the generator finds no record whose field the line names.
        shutil.copytree(HERE / "registry" / "example", ".", dirs_exist_ok=True)
        cards = (
            "element cards:\n"
            "    > Records as cards, each with the elements of the content.\n"
            "    rows: collection?  subject\n"
            "    content: list[element]  main\n"
            "    exposes row: item of rows\n\n"
        )
        tabs = '    tabs:\n        query: "tab"\n'
        placed = (
            "    cards:\n        rows: members\n"
            "        cards:\n            field row.person\n"
        )
        for file, old, new in (
            ("admin_ui.vard", ACTION, cards + ACTION),
            ("registry_ui.vard", "table, form,", "table, cards, form,"),
            ("registry_ui.vard", tabs, placed + tabs),
        ):
            text = Path(file).read_text()
            self.assertEqual(text.count(old), 1, old)
            Path(file).write_text(text.replace(old, new))
        self.assertEqual(
            self.refused(),
            [
                (
                    "vard: registry_ui.vard:62: row.person: the generator reads a "
                    "parameter of the declared element or of its page, the item that a "
                    "kind exposes to the lines of a slot, and a field of one of these"
                )
            ],
        )

    def test_a_file_that_does_not_check_is_reported(self):
        self.example()
        ui = Path("installation_ui.vard")
        ui.write_text(ui.read_text().replace("rows: tenants", "rows: tenant_list"))
        lines = self.refused()
        self.assertEqual(len(lines), 1)
        self.assertIn("installation_ui.vard:23: ", lines[0])

    def test_an_element_that_is_opened_and_placed_is_reported(self):
        self.example()
        ui = Path("installation_ui.vard")
        ui.write_text(
            ui.read_text().replace(
                "    TenantsTable\n", "    TenantsTable\n    AddTenantForm\n"
            )
        )
        lines = self.refused()
        self.assertEqual(
            lines,
            [
                (
                    "vard: installation_ui.vard:27: a line opens this element, and a line of "
                    "TenantsPage, in installation_ui.vard, places it; the generator maps "
                    "an element that lines only open or only place"
                )
            ],
        )


class Built(Case):
    """An example's generated files, with what compiles them."""

    PLANTED: ClassVar[dict[str, tuple[str, str, str, str]]] = {}

    def setUp(self):
        super().setUp()
        self.example()
        self.assertEqual(self.generate(), (0, ""))
        # The stand-ins import the generated descriptions by a relative path.
        shutil.copytree(self.PROJECT / "app", "app")
        modules = HERE / "typescript" / "node_modules"
        os.symlink(modules, "node_modules")
        config = json.loads((HERE / "typescript" / "tsconfig.json").read_text())
        config["include"] = ["generated", "app"]
        config["compilerOptions"]["paths"] = {"@/*": ["./app/*"]}
        config["compilerOptions"]["typeRoots"] = [str(modules / "@types")]
        Path("tsconfig.json").write_text(json.dumps(config))

    def compile(self) -> tuple[int, str]:
        done = subprocess.run(
            [str(TSC), "-p", "tsconfig.json"],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout + done.stderr

    def rebuilt(self, *edits: tuple[str, str, str]) -> dict[str, str]:
        """The files that the command writes for the example with each edit made."""
        self.example(*edits)
        self.assertEqual(self.generate(), (0, ""))
        return self.written()

    def planted(self) -> None:
        """The compiler reports each planted error, in the file that holds it."""
        for name, (file, old, new, word) in self.PLANTED.items():
            with self.subTest(name):
                path = Path("generated") / file
                text = path.read_text()
                self.assertEqual(text.count(old), 1)
                path.write_text(text.replace(old, new))
                code, out = self.compile()
                path.write_text(text)
                self.assertNotEqual(code, 0)
                errors = [line for line in out.splitlines() if "error TS" in line]
                self.assertTrue(errors)
                for line in errors:
                    self.assertIn(f"generated/{file}", line)
                self.assertIn(word, out)
        self.assertEqual(self.compile(), (0, ""))


@unittest.skipUnless(TSC.exists(), "run `npm ci` in plugins/react/tests/typescript")
class RegistryCompiled(Built):
    """The files of the example of one tenant's registry in TypeScript's strict
    mode."""

    PROJECT = HERE / "registry"
    PLANTED = REGISTRY_PLANTED

    def test_the_generated_files_compile(self):
        self.assertEqual(self.compile(), (0, ""))

    def test_the_compiler_reports_each_planted_error(self):
        self.planted()

    def test_a_table_of_records_that_a_whole_number_keys(self):
        ui, people = "registry_ui.vard", "# ── People"
        tab = '        tab services "Services": ServicesTable\n'
        table = (
            "table OperationsTable:\n    rows: operations\n"
            "    columns: [id, agent, service]\n    order: id\n\n"
        )
        files = self.rebuilt(
            (ui, tab, f"{tab}    OperationsTable\n"), (ui, people, table + people)
        )
        self.assertIn("  return String(record.id);\n", files["model.ts"])
        # The table reads no parameter of its page, and still takes them.
        self.assertIn(
            "export function OperationsTable({ operations }: "
            '{ readonly page: Pages["TenantPage"]; '
            "readonly operations: Loaded<readonly Operation[]> }) {",
            files["operations-table.tsx"],
        )
        self.assertEqual(self.compile(), (0, ""))

    def test_a_page_that_reads_no_parameter_of_its_path(self):
        people = "# ── People"
        page = (
            'page SamePage(other: text):\n    path: "/same/{other}"\n'
            '    title: "Same"\n    content: []\n\n'
        )
        files = self.rebuilt(("registry_ui.vard", people, page + people))
        self.assertNotIn("Pages", files["same-page.tsx"])
        self.assertNotIn("useLoaderData", files["same-page.tsx"])
        self.assertEqual(self.compile(), (0, ""))

    def test_a_list_of_lists_is_a_type_of_the_code(self):
        contact = "    contact: text\n"
        files = self.rebuilt(
            ("registry.vard", contact, f"{contact}    matrix: list[list[text]]\n")
        )
        self.assertIn(
            "readonly matrix: readonly (readonly string[])[];", files["model.ts"]
        )
        self.assertEqual(self.compile(), (0, ""))

    def test_a_list_of_records_of_the_host_takes_the_parts_type_parameter(self):
        ui = "registry_ui.vard"
        # A list that may be missing stays one in the part's prop.
        for given, taken in (
            ("list[Member]", "readonly Option[]"),
            ("list[Member]?", "readonly Option[] | null"),
        ):
            with self.subTest(given):
                files = self.rebuilt(
                    (
                        ui,
                        "host person_names: list[text]",
                        f"host person_names: {given}",
                    ),
                    (
                        ui,
                        "host service_names: list[text]",
                        f"host service_names: {given}",
                    ),
                )
                self.assertIn(
                    f"  readonly options?: Loaded<{taken}>;\n", files["parts.ts"]
                )
                Path("app/parts/field.ts").write_text(
                    'import type { ReactNode } from "react";\n'
                    'import type { FieldProps } from "../../generated/parts";\n\n'
                    "export declare function Field<Option>(props: FieldProps<Option>): "
                    "ReactNode;\n"
                )
                self.assertEqual(self.compile(), (0, ""))

    def test_a_parameter_named_page_of_an_element_on_no_page_is_read(self):
        # The name is that of a page's parameters only below a page that takes some.
        files = self.rebuilt(
            (
                "registry_ui.vard",
                "# ── People",
                (
                    "section Spare(page: text):\n    title: page\n    content: []\n\n"
                    "# ── People"
                ),
            )
        )
        self.assertIn(
            "export function Spare({ page }: { readonly page: string }) {",
            files["spare.tsx"],
        )
        self.assertEqual(self.compile(), (0, ""))


@unittest.skipUnless(TSC.exists(), "run `npm ci` in plugins/react/tests/typescript")
class BothCompiled(Built):
    """The files of the example of two roots in TypeScript's strict mode."""

    PROJECT = HERE / "both"
    PLANTED = BOTH_PLANTED

    def test_the_generated_files_compile(self):
        self.assertEqual(self.compile(), (0, ""))

    def test_the_compiler_reports_each_planted_error(self):
        self.planted()

    def test_a_path_leads_to_the_page_of_its_parameter_or_is_an_error(self):
        # The generated paths and routes as the router reads them: the address that
        # a browser makes of a page's path opens that page with the same parameter.
        script = (
            'import { readFileSync } from "node:fs";\n'
            'import { stripTypeScriptTypes } from "node:module";\n'
            'import { matchRoutes } from "react-router";\n'
            'const code = stripTypeScriptTypes(readFileSync("generated/routes.ts", "utf8"));\n'
            'const made = await import("data:text/javascript," + encodeURIComponent(code));\n'
            "const opened = (tenant) => {\n"
            "  let path;\n"
            "  try {\n"
            "    path = made.paths.TenantPage({ tenant });\n"
            "  } catch {\n"
            '    return "an error";\n'
            "  }\n"
            '  const found = matchRoutes(made.routes, new URL(path, "http://host").pathname);\n'
            "  // The first match is the frame, and the last the page inside it.\n"
            "  if (found === null || found[0].route.path !== undefined) return null;\n"
            "  const page = found.at(-1);\n"
            "  return [page.route.path, page.params.tenant];\n"
            "};\n"
            "console.log(JSON.stringify(JSON.parse(process.argv[1]).map(opened)));\n"
        )
        kept = ["a", "a b", "a/b", "a%2fb", "a%252Fb", "a%b", "%", "a?b", "a#b", "ü"]
        kept += ["a+b", ".a", "a.", "%2E", "a\\b"]
        lost = ["", ".", "..", "a%2Fb", "%2F"]
        done = subprocess.run(
            ["node", "--input-type=module", "-e", script, json.dumps(kept + lost)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            json.loads(done.stdout),
            [["/tenants/:tenant", value] for value in kept] + ["an error"] * len(lost),
        )

    def test_the_address_root_opens_the_home_of_the_frame(self):
        # No page has the path `/`, so the frame's index route sends `/` to the home.
        files = self.rebuilt(
            ("installation_ui.vard", '    path: "/"\n', '    path: "/tenants"\n')
        )
        routes = files["routes.ts"]
        self.assertIn(
            'import { redirect, type RouteObject } from "react-router";', routes
        )
        self.assertIn(
            "      { index: true, loader: () => redirect(paths.TenantsPage()) },\n",
            routes,
        )
        self.assertEqual(self.compile(), (0, ""))
        script = (
            'import { readFileSync, writeFileSync } from "node:fs";\n'
            'import { stripTypeScriptTypes } from "node:module";\n'
            'import { matchRoutes } from "react-router";\n'
            'import { pathToFileURL } from "node:url";\n'
            "// The routes import redirect from React Router, which a data: URL cannot\n"
            "// resolve, so the module stands beside the project's packages.\n"
            'const code = stripTypeScriptTypes(readFileSync("generated/routes.ts", "utf8"));\n'
            'writeFileSync("routes.mjs", code);\n'
            'const made = await import(pathToFileURL("routes.mjs").href);\n'
            'const found = matchRoutes(made.routes, "/");\n'
            "const response = found.at(-1).route.loader();\n"
            'console.log(JSON.stringify([found.length, response.status, response.headers.get("Location")]));\n'
        )
        done = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(done.stdout), [2, 302, "/tenants"])

    def test_a_path_that_a_line_opens_starts_at_the_root(self):
        # The router reads a path without a first `/` from the page that the line is
        # on, so the path of a page starts with one, however the page writes it.
        files = self.rebuilt(
            ("installation_ui.vard", '    path: "/"\n', '    path: "home"\n')
        )
        self.assertIn('  { path: "home", caseSensitive: true, ', files["routes.ts"])
        self.assertIn('  TenantsPage: () => "/home",\n', files["routes.ts"])
        self.assertEqual(self.compile(), (0, ""))


@unittest.skipUnless(TSC.exists(), "run `npm ci` in plugins/react/tests/typescript")
class Compiled(Built):
    """The generated files in TypeScript's strict mode, against the generated
    descriptions of the parts, the types of React, and the stand-ins."""

    PLANTED = PLANTED

    def test_the_generated_files_compile(self):
        self.assertEqual(self.compile(), (0, ""))

    def test_the_compiler_reports_each_planted_error(self):
        self.planted()

    def page_takes_records(self) -> None:
        """A stand-in of a page's part that takes records."""
        Path("app/parts/page.ts").write_text(
            'import type { ReactNode } from "react";\n'
            'import type { PageProps } from "../../generated/parts";\n\n'
            "export declare function Page<Record>(props: PageProps<Record>): ReactNode;\n"
        )

    def test_a_state_that_no_element_describes_has_the_type_of_its_records(self):
        # Only the page's own slot reads the regions, and no element shows a field of
        # a region.
        tenants = "state tenants: set[Tenant]"
        region = (
            "entity Region:\n    region: text identity\n\nstate regions: set[Region]"
        )
        files = self.rebuilt(
            (MODEL, tenants, f"{tenants}\n\n{region}"),
            kind("page", "A page with a catalog.", "catalog: collection?"),
            (UI, TITLE, TITLE + "    catalog: regions\n"),
        )
        self.assertIn(
            'import type { Region, Tenant } from "./model";', files["connection.ts"]
        )
        self.assertIn(
            "export type Region = { readonly region: string };", files["model.ts"]
        )
        self.page_takes_records()
        self.assertEqual(self.compile(), (0, ""))

    def test_a_name_that_the_code_can_take_is_accepted(self):
        for name, edits in {
            "a slot named ref, which React gives a part": (
                kind("page", "A page with a ref.", "ref: text?"),
                (UI, TITLE, TITLE + '    ref: "a-value"\n'),
            ),
            "a parameter with the name of a type": (
                (GATEWAY, ACTION, "action activate(number: text?)"),
            ),
            "an exposed item that no element reads": (
                kind(
                    "section",
                    "A section that may show records.",
                    "lines: collection?",
                    "exposes label: item of lines",
                ),
            ),
        }.items():
            with self.subTest(name):
                self.rebuilt(*edits)
                self.assertEqual(self.compile(), (0, ""))

    def test_two_pages_whose_paths_differ_by_the_case_of_letters_are_two_routes(self):
        files = self.rebuilt(
            (
                UI,
                "table TenantsTable:",
                'page Other:\n    path: "/Health"\n    title: "Other"\n'
                + BUTTON.format("One")
                + '\npage Third:\n    path: "/health"\n    title: "Third"\n'
                + BUTTON.format("Two")
                + "\ntable TenantsTable:",
            )
        )
        for path, module in (("/Health", "./other"), ("/health", "./third")):
            route = (
                f'path: "{path}", caseSensitive: true, lazy: () => import("{module}")'
            )
            self.assertIn(f"  {{ {route} }},\n", files["routes.ts"])
        self.assertEqual(self.compile(), (0, ""))

    def test_two_paths_are_one_where_the_router_reads_them_as_one(self):
        # The router's answer for two routes as the command writes them: whether one
        # opens at the address of the other. An address has one `/` at its start.
        script = (
            'import { matchRoutes } from "react-router";\n'
            "const [first, second] = JSON.parse(process.argv[1]);\n"
            "const address = (path) => '/' + path.replace(/^\\/+/, '');\n"
            "const opens = (path, other) =>\n"
            "  matchRoutes([{ path, caseSensitive: true }], address(other)) !== null;\n"
            "console.log(JSON.stringify([opens(first, second), opens(second, first)]));\n"
        )
        for first, second in (
            ("/health", "/health/"),
            ("/health", "/health//"),
            ("health", "/health"),
            ("/", ""),
            ("//health", "/health"),
            ("/a//b", "/a/b"),
            ("/Health", "/health"),
            ("/Σ", "/ς"),
            ("/İ", "/i\u0307"),
            ("/ɤ", "/\ua7cb"),
            ("/a", "/b"),
        ):
            with self.subTest(f"{first} {second}"):
                done = subprocess.run(
                    [
                        "node",
                        "--input-type=module",
                        "-e",
                        script,
                        json.dumps([first, second]),
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                one = _routed(first) == _routed(second)
                self.assertEqual(json.loads(done.stdout), [one, one])

    def test_a_field_takes_the_text_that_a_line_gives_its_label(self):
        help_ = 'help tenant_help "The first part of the tenant\'s address."'
        files = self.rebuilt(
            (UI, f"field tenant, {help_}", 'field tenant, label "Name"')
        )
        self.assertIn(
            'label: { id: "Tenant.tenant", text: "Name" },', files["model.ts"]
        )
        self.assertEqual(self.compile(), (0, ""))

    def test_a_handler_takes_the_refusal_only_where_an_action_reads_it(self):
        said = "The operation ended in refusal."
        files = self.rebuilt(
            (
                GATEWAY,
                "on refused: notify refusal.message",
                f'on refused: notify "{said}"',
            )
        )
        self.assertIn(
            f'onRefused={{() => notify({{ id: null, text: "{said}" }})}}',
            files["add-tenant-form.tsx"],
        )
        self.assertEqual(self.compile(), (0, ""))

    def test_a_second_value_of_one_name_takes_the_name_with_a_number(self):
        files = self.rebuilt(
            (
                UI,
                '    submit: "Add"\n',
                (
                    '    field tenant, help other_help "Another text."\n'
                    '    field tenant, help tenant_help "The first part of the tenant\'s address."\n'
                    '    submit: "Add"\n'
                ),
            )
        )
        form = files["add-tenant-form.tsx"]
        self.assertIn('const help = { id: "tenant_help", text: ', form)
        self.assertIn('const help2 = { id: "other_help", text: "Another text." }', form)
        # Two slots that give one value share its constant.
        self.assertEqual(form.count("help={help}"), 2)
        self.assertEqual(form.count("help={help2}"), 1)
        self.assertNotIn("help3", form)
        self.assertEqual(self.compile(), (0, ""))

    def test_a_page_that_reads_no_state_has_a_loader_too(self):
        files = self.rebuilt((UI, PLACED, ""))
        self.assertIn(
            "export async function loader() {\n  return {};\n}\n",
            files["tenants-page.tsx"],
        )
        self.assertNotIn("useLoaderData", files["tenants-page.tsx"])
        self.assertEqual(self.compile(), (0, ""))


class ByConstruction(Case):
    """What the generated code never holds."""

    def setUp(self):
        super().setUp()
        self.example()
        self.assertEqual(self.generate(), (0, ""))
        self.files = self.written()

    def test_no_file_has_an_effect(self):
        for name, text in self.files.items():
            with self.subTest(name):
                self.assertNotIn("useEffect", text)

    def test_no_import_goes_through_an_index_file(self):
        # A part and an action each come from a file of their own, so an import of the
        # application names a file below the folder of the settings, or the connection.
        paths = [
            (name, path)
            for name, text in self.files.items()
            for path in re.findall(r'from "([^"]+)";', text)
        ]
        self.assertTrue(paths)
        for name, path in paths:
            with self.subTest(f"{name}: {path}"):
                self.assertFalse(path.endswith(("/", "/index")))
                self.assertNotIn(path, ("@/parts", "@/actions", "."))
                if path.startswith(("@/parts/", "@/actions/")):
                    self.assertEqual(path.count("/"), 2)
        dynamic = re.findall(r'import\("([^"]+)"\)', self.files["routes.ts"])
        self.assertEqual(dynamic, self.PAGES)

    def test_no_component_is_defined_inside_a_component(self):
        for name, text in self.files.items():
            with self.subTest(name):
                # A component starts with a capital letter, and each is declared
                # outside every pair of braces of its module.
                self.assertEqual(inside(text), [])
                self.assertTrue(DECLARED.search(text) or name.endswith(".ts"))
        outer = "export function Outer() {\n%s\n  return <Inner />;\n}\n"
        for nested in (
            "  function Inner() {\n    return <div />;\n  }",
            "  const Inner = function () {\n    return <div />;\n  };",
            "  const Inner = () => <div />;",
            "  const\n    Inner = () => <div />;",
            "  let Inner = memo(() => null);",
            "  class Inner extends Component {}",
            "  if (shown) { function Inner() { return <div />; } }",
        ):
            with self.subTest(nested):
                self.assertEqual(len(inside(outer % nested)), 1)
        # A text of the application is no declaration, and a component at the top of
        # its module is none inside another.
        said = 'export function Outer() {\n  return <Page intro="Read the function Reset." />;\n}\n'
        self.assertEqual(inside(said), [])
        self.assertEqual(inside("const Table = 1;\n// function Reset\n"), [])

    def test_no_condition_stands_before_markup_with_and(self):
        for name, text in self.files.items():
            with self.subTest(name):
                self.assertEqual(re.findall(r"&&\s*[<(]", text), [])

    def test_each_declared_element_is_a_module_of_its_own(self):
        modules = [name for name in self.files if name.endswith(".tsx")]
        self.assertEqual(len(modules), self.COUNT - 6)
        for name in modules:
            with self.subTest(name):
                components = re.findall(
                    r"^export (?:async )?function (\w+)", self.files[name], re.MULTILINE
                )
                self.assertEqual(len([c for c in components if c[0].isupper()]), 1)


class RegistryByConstruction(ByConstruction):
    """The same for the example of one tenant's registry."""

    PROJECT = HERE / "registry"
    COUNT = 16
    PAGES: ClassVar[list[str]] = ["./tenant-page"]


class BothByConstruction(ByConstruction):
    """The same for the example of two roots, whose pages open each other, inside the
    frame of the application."""

    PROJECT = HERE / "both"
    COUNT = 20
    PAGES: ClassVar[list[str]] = ["./admin-app", "./tenant-page", "./tenants-page"]


# Python's limit of nested calls, and the depths of the models that pass it. With a
# limit of 1000 and 150 elements inside one another, the interface reads a host's set
# of 970 lists through aliases in this test, and a generator that read each list by a
# call of its own passed the limit from about 700 lists. One that typed the fields of
# each struct of a chain by two calls passed it from about 500 structs. A read of 900
# lists from inside 200 calls passes 1000 calls (all measured on 2026-12-02).
LIMIT = sys.getrecursionlimit()
VIEWS = 150
DEPTH = LIMIT - 100
CALLS = 200
DEEP = """describe UI as WebUI from "webui/web_ui.vard"
element feed:
    items: collection

describe Root:
    host values: {host}

page Main:
    path: "/"
    title: "Feed"
{feed}
{types}"""


def within(calls: int, read: Callable[[], object]) -> object:
    """Call read from inside `calls` calls of one another, as the generator may."""
    return read() if calls == 0 else within(calls - 1, read)


class DeepReads(Case):
    """Types that nest through as many aliases or structs as the check reads, and
    elements that place one another through as many declarations: the generator reads
    them by loops, and no depth of them passes Python's limit."""

    def deep(self, host: str, views: int, types: str) -> dict[str, str]:
        """Generate the code of a root whose host gives a value of the type `host`,
        read by an element under `views` elements inside one another."""
        Path("vard.toml").write_text(
            '[project]\nnotation = 1\nroots = ["root.vard"]\nfiles = ["root.vard"]\n'
            "\n[plugins.webui]\n" + SETTINGS
        )
        feed = "".join("    " * (i + 1) + "view:\n" for i in range(views))
        feed += (
            "    " * (views + 1) + "feed:\n" + "    " * (views + 2) + "items: values\n"
        )
        Path("root.vard").write_text(DEEP.format(host=host, feed=feed, types=types))
        self.assertEqual(self.generate(), (0, ""))
        return self.written()

    def test_a_set_of_lists_read_under_elements_inside_one_another(self):
        types = f"type T{DEPTH}: int\n" + "".join(
            f"type T{i}: list[T{i + 1}]\n" for i in range(DEPTH - 1, -1, -1)
        )
        written = self.deep("set[T0]", VIEWS, types)
        made = "number"
        for _ in range(DEPTH + 1):
            wrapped = made.startswith("readonly ")
            made = f"readonly ({made})[]" if wrapped else f"readonly {made}[]"
        self.assertIn(f"{{ readonly items: Loaded<{made}> }}", written["parts.ts"])

    def test_a_chain_of_structs(self):
        types = f"struct S{LIMIT}:\n    size: int\n" + "".join(
            f"\nstruct S{i}:\n    next: S{i + 1}\n" for i in range(LIMIT - 1, -1, -1)
        )
        model = self.deep("set[S0]", 0, types)["model.ts"]
        for i in range(LIMIT):
            self.assertIn(f"export type S{i} = {{ readonly next: S{i + 1} }};", model)
        self.assertIn(f"export type S{LIMIT} = {{ readonly size: number }};", model)

    def test_the_first_of_two_records_of_one_name_is_the_one_reached_first(self):
        # Outer reaches Left's Shared through Branch, a field before Right's Shared,
        # so Right's Shared is the second, as it was when each record typed its
        # fields by calls inside one another.
        Path("left.vard").write_text(
            "describe Left\n\nstruct Branch:\n    nested: Shared\n\n"
            "struct Shared:\n    value: text\n"
        )
        Path("right.vard").write_text(
            "describe Right\n\nstruct Shared:\n    value: int\n"
        )
        types = "struct Outer:\n    first: Left.Branch\n    second: Right.Shared\n"
        Path("vard.toml").write_text(
            '[project]\nnotation = 1\nroots = ["root.vard"]\nfiles = ["root.vard"]\n'
            "\n[plugins.webui]\n" + SETTINGS
        )
        Path("root.vard").write_text(
            'from "left.vard" import Left\nfrom "right.vard" import Right\n\n'
            + DEEP.format(
                host="set[Outer]",
                feed="    feed:\n        items: values\n",
                types=types,
            )
        )
        self.assertEqual(
            self.generate(),
            (
                2,
                (
                    "vard: root.vard:19: two entities or structs of the name Shared take "
                    "one type in the generated model\n"
                ),
            ),
        )

    def test_a_chain_of_elements_each_placing_the_next(self):
        # The page reads, in the order of the lines, what the last element reads.
        Path("vard.toml").write_text(
            '[project]\nnotation = 1\nroots = ["root.vard"]\nfiles = ["root.vard"]\n'
            "\n[plugins.webui]\n" + SETTINGS
        )
        Path("root.vard").write_text(
            'describe UI as WebUI from "webui/web_ui.vard"\nelement feed:\n'
            "    items: collection\n\ndescribe Root:\n    host first: set[text]\n"
            '    host second: set[text]\n\npage Main:\n    path: "/"\n'
            '    title: "Feed"\n    V0\n\n'
            + "".join(f"view V{i}:\n    V{i + 1}\n\n" for i in range(LIMIT))
            + f"view V{LIMIT}:\n    feed:\n        items: second\n"
            "    feed:\n        items: first\n"
        )
        self.assertEqual(self.generate(), (0, ""))
        written = self.written()
        self.assertIn(
            "const [second, first] = await Promise.all([reads.second(), reads.first()]);",
            written["main.tsx"],
        )
        self.assertIn("<V1 second={second} first={first} />", written["v0.tsx"])
        self.assertIn(f"v{LIMIT}.tsx", written)

    def test_a_type_in_a_message_or_compared_from_inside_calls(self):
        t = Type("int")
        for _ in range(DEPTH):
            t = Type("list", item=t)
        typed = within(CALLS, lambda: _typed(t))
        self.assertEqual(typed, "list[" * DEPTH + "int" + "]" * DEPTH)
        shape = within(CALLS, lambda: _shape(t))
        assert isinstance(shape, tuple)
        self.assertEqual(len(shape), DEPTH + 1)

    def test_optional_lists_and_items(self):
        # The loops write what the reads by calls inside one another wrote.
        for host, expected in {
            "set[text?]": "readonly (string | null)[]",
            "list[list[text?]]?": "readonly (readonly (string | null)[])[] | null",
            "list[T0?]": "readonly (readonly (number | null)[] | null)[]",
        }.items():
            with self.subTest(host):
                written = self.deep(host, 0, "type T0: list[int?]\n")
                parts = written["parts.ts"]
                self.assertIn(f"{{ readonly items: Loaded<{expected}> }}", parts)
        item = Type("list", optional=True, item=Type("text", optional=True, length=5))
        t = Type("list", optional=True, item=Type("set", item=item))
        self.assertEqual(_typed(t), "list[set[list[text(5)?]?]]?")


class Generator(unittest.TestCase):
    def test_the_code_names_no_application(self):
        source = SOURCE.read_text().lower()
        for word in APPLICATION:
            with self.subTest(word):
                self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
