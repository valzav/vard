"""What `vard.plugin` gives a generator of a project's interface: the elements as
written, their kinds, and what they read of the model."""

from __future__ import annotations

import dataclasses
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vard import plugin

REPO = Path(__file__).parent.parent

TOML = """\
[project]
notation = 1
roots = ["things.vard"]
files = ["things.vard", "screens.vard"]

[plugins.webui]
"""

THINGS = """\
describe Things
    > The things that a person keeps.

codes:
    not_permitted  blocked, label "Not permitted"
    thing_on_list(existing: text)  blocked, label "The list already has this thing"

entity Thing:
    name: text(40) identity, label "Name"
    weight: int?

state things: set[Thing]

contract things
    actors: keeper
    default deny: not_permitted
    events: add_thing

event add_thing(name: text, weight: int?) by keeper:
    returns:
        count: int
    requires:
        missing before.things[name]  else thing_on_list(name)
    ensures:
        after.things[name] == Thing(name: name, weight: weight)
"""

ARCHIVE = """\
describe Archive
    > The things that a person no longer keeps.

entity Thing:
    name: text(40) identity, label "Archived name"
    weight: int?, label "Archived weight"

state archived: set[Thing]
"""

KIT = """\
describe Kit as WebUI from "webui/web_ui.vard"
    > The interface of the keeper.

on refused: notify refusal.message

action sound(volume: int?)
    > Plays a sound.

element button as WebUI.button:
    > A button with a tone.
    tone: text?
"""

SCREENS = """\
from "kit.vard" import page, table, form, field, button, notify, open, sound

describe Screens as Things from "things.vard"
    > The screens of the keeper.

input ThingInput: Thing[name, weight]

page ThingsPage:
    path: "/"
    title: "Things"
    ThingsTable
    button "Louder", tone "high":
        on_click: sound(absent)
        confirm:
            title: "Louder?"

table ThingsTable:
    rows: things
    columns: [name, weight]
    order: [weight desc, name]
    page_size: 20
    toolbar: button "Add", on_click open AddThingForm
    empty: "No thing yet."

form AddThingForm:
    input: ThingInput
    dialog: true
    enabled: exists draft.name
    field name, help Thing.name
    field weight, help weight_help "In grams.", label "Weight"
    sends: add_thing(draft.name, weight: draft.weight)
    on success:
        notify added "Added"
    on refused thing_on_list(existing): notify "On the list"
"""


def named(ui: plugin.Interface, name: str) -> plugin.Element:
    return next(e for e in ui.elements if e.name == name)


class Case(unittest.TestCase):
    """Each test runs in a new folder, which is the project's."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)

    def project(
        self, screens: str = SCREENS, toml: str = TOML, things: str = THINGS
    ) -> plugin.Project:
        Path("vard.toml").write_text(toml)
        Path("things.vard").write_text(things)
        Path("kit.vard").write_text(KIT)
        Path("screens.vard").write_text(screens)
        return plugin.Project("vard.toml", {})


class Elements(Case):
    def setUp(self):
        super().setUp()
        self.ui = self.project().interface()

    def test_the_elements_stand_in_the_order_written(self):
        self.assertEqual(self.ui.files, ("screens.vard", "things.vard"))
        self.assertEqual(
            [
                (
                    e.kind.name,
                    e.name,
                    e.file,
                    e.line,
                    e.parent and e.parent.name,
                    e.slot,
                )
                for e in self.ui.elements
            ],
            [
                ("page", "ThingsPage", "screens.vard", 8, None, None),
                ("button", None, "screens.vard", 12, "ThingsPage", "content"),
                ("confirm", None, "screens.vard", 14, None, "confirm"),
                ("table", "ThingsTable", "screens.vard", 17, None, None),
                ("field", None, "screens.vard", 19, "ThingsTable", "columns"),
                ("field", None, "screens.vard", 19, "ThingsTable", "columns"),
                ("button", None, "screens.vard", 22, "ThingsTable", "toolbar"),
                ("form", "AddThingForm", "screens.vard", 25, None, None),
                ("field", None, "screens.vard", 29, "AddThingForm", "content"),
                ("field", None, "screens.vard", 30, "AddThingForm", "content"),
            ],
        )
        self.assertEqual(
            [e.name for e in self.ui.declared],
            ["ThingsPage", "ThingsTable", "AddThingForm"],
        )
        confirm = self.ui.elements[2]
        self.assertIs(confirm.parent, self.ui.elements[1])

    def test_a_kind_has_its_description_its_base_and_its_slots(self):
        form = named(self.ui, "AddThingForm").kind
        self.assertEqual((form.name, form.description.name), ("form", "WebUI"))
        self.assertEqual(self.ui.source(form.description.file), "webui/web_ui.vard")
        self.assertIsNone(form.base)
        self.assertIs(form.root, form)
        slots = {s.name: s for s in form.slots}
        self.assertEqual(
            [s.name for s in form.slots][:5],
            ["input", "values", "title", "dialog", "submit"],
        )
        self.assertEqual(slots["input"].type.name, "list")
        self.assertEqual(slots["input"].type.item, plugin.SlotType("input"))
        self.assertEqual(slots["title"].type, plugin.SlotType("text", optional=True))
        self.assertTrue(slots["dialog"].variant)
        self.assertFalse(slots["title"].variant)
        self.assertTrue(slots["content"].main)
        self.assertTrue(slots["content"].type.elements)
        self.assertFalse(slots["sends"].type.elements)
        self.assertEqual(
            form.exposes,
            (
                plugin.Exposed("draft", plugin.SlotType("input", partial=True), True),
                plugin.Exposed("creating", plugin.SlotType("bool"), False),
            ),
        )
        table = named(self.ui, "ThingsTable").kind
        rows = next(s for s in table.slots if s.name == "rows")
        self.assertTrue(rows.subject)
        self.assertEqual(
            table.exposes,
            (plugin.Exposed("row", plugin.SlotType("item", of="rows"), False),),
        )

    def test_a_specialized_kind_names_the_kind_that_it_specializes(self):
        button = self.ui.elements[1].kind
        self.assertEqual((button.name, button.description.name), ("button", "Kit"))
        self.assertEqual(button.description.file, "kit.vard")
        self.assertIsNone(self.ui.source(button.description.file))
        assert button.base is not None
        self.assertEqual(button.base.description.name, "WebUI")
        self.assertIs(button.root, button.base)
        self.assertEqual(
            [s.name for s in button.slots],
            ["title", "on_click", "sends", "confirm", "tone"],
        )
        # The same kind of two elements is one object.
        self.assertIs(self.ui.elements[6].kind, button)

    def test_a_description_has_the_description_that_it_refines(self):
        kit = next(
            e.kind.description
            for e in self.ui.elements
            if e.kind.description.name == "Kit"
        )
        base = self.ui.base(kit)
        assert base is not None
        self.assertEqual(
            (base.name, self.ui.source(base.file)), ("WebUI", "webui/web_ui.vard")
        )
        self.assertIsNone(self.ui.base(base))

    def test_a_file_has_its_path_and_its_source(self):
        os.mkdir("below")
        os.chdir("below")
        ui = plugin.Project("../vard.toml", {}).interface()
        page = named(ui, "ThingsPage")
        self.assertEqual(page.file, "../screens.vard")
        self.assertEqual(ui.path(page.file), "screens.vard")
        self.assertIsNone(ui.source(page.file))
        self.assertEqual(ui.source(page.kind.description.file), "webui/web_ui.vard")


class Values(Case):
    def setUp(self):
        super().setUp()
        self.ui = self.project().interface()

    def test_a_text_a_flag_and_a_placed_element(self):
        page = named(self.ui, "ThingsPage")
        self.assertEqual(page.slots["path"], (plugin.Text("/"),))
        self.assertEqual(page.lines["path"], 9)
        # The line that places a declared element sets the slot.
        self.assertEqual(page.lines["content"], 11)
        self.assertEqual((page.conditional, page.conditioned), (frozenset(), {}))
        table = named(self.ui, "ThingsTable")
        button = self.ui.elements[1]
        self.assertEqual(
            page.slots["content"],
            (plugin.Placed(table, (), True, False), plugin.Child(button)),
        )
        form = named(self.ui, "AddThingForm")
        self.assertEqual(form.slots["dialog"], (plugin.Flag(True),))
        self.assertEqual(button.slots["tone"], (plugin.Text("high"),))

    def test_a_state_a_field_and_a_sort_key(self):
        table = named(self.ui, "ThingsTable")
        (rows,) = table.slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        self.assertEqual(
            (rows.state.name, rows.state.file, rows.state.line),
            ("things", "things.vard", 12),
        )
        self.assertEqual([f.name for f in rows.state.key], ["name"])
        record = rows.record
        self.assertEqual((record.name, record.entity), ("Thing", True))
        name, weight = record.fields
        self.assertEqual(name, plugin.Field("name", "things.vard", 9, True, False))
        self.assertEqual(self.ui.label(name), "Name")
        self.assertEqual(self.ui.type(name), plugin.Type("text", length=40))
        self.assertEqual(self.ui.type(weight), plugin.Type("int", optional=True))
        # A line of the form gives the id of `weight` its text.
        self.assertEqual(self.ui.label(weight), "Weight")
        (first,) = self.ui.elements[4].slots["of"]
        self.assertEqual(first, plugin.FieldValue(name, record))
        self.assertEqual(
            table.slots["order"],
            (
                plugin.SortKey(plugin.FieldValue(weight, record), True),
                plugin.SortKey(plugin.FieldValue(name, record), False),
            ),
        )

    def test_a_sort_key_is_a_field_that_a_kind_of_element_is_named_as(self):
        # The model declares a kind of element with the name of a field. A line reads
        # the bare name as the kind, so a column and a field of the form name the
        # field by a path. A sort key is a field by the type of its slot.
        marks = (
            "\ndescribe Marks:\n"
            "    > A description that declares a kind of element with the name of a "
            "field.\n\n"
            "    element weight for describe:\n"
            "        > The weight of a description.\n"
            "        grams: text  main\n"
        )
        screens = SCREENS.replace(
            "columns: [name, weight]", "columns: [name, row.weight]"
        ).replace("field weight, help", "field draft.weight, help")
        self.assertIn("columns: [name, row.weight]", screens)
        self.assertIn("field draft.weight, help", screens)
        ui = self.project(screens, things=THINGS + marks).interface()
        table = named(ui, "ThingsTable")
        (rows,) = table.slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        name, weight = rows.record.fields
        self.assertEqual(
            table.slots["order"],
            (
                plugin.SortKey(plugin.FieldValue(weight, rows.record), True),
                plugin.SortKey(plugin.FieldValue(name, rows.record), False),
            ),
        )

    def test_a_value_of_another_form_is_the_line_that_writes_it(self):
        table = named(self.ui, "ThingsTable")
        self.assertEqual(table.slots["page_size"], (plugin.Number("20"),))
        # A condition.
        form = named(self.ui, "AddThingForm")
        self.assertEqual(
            form.slots["enabled"], (plugin.Unread(28, "enabled: exists draft.name"),)
        )

    def test_a_text_with_insertions_has_its_pieces_and_its_values(self):
        screens = SCREENS.replace(
            'page ThingsPage:\n    path: "/"\n    title: "Things"',
            'page ThingsPage(owner: text):\n    path: "/of/{owner}"\n'
            '    title: "{owner} keeps {owner}"',
        ).replace('empty: "No thing yet."', 'empty: "No {row.name} yet."')
        ui = self.project(screens).interface()
        page = named(ui, "ThingsPage")
        owner = plugin.NameValue(("owner",))
        self.assertEqual(
            page.slots["path"], (plugin.InsertedText(("/of/", ""), (owner,)),)
        )
        self.assertEqual(
            page.slots["title"],
            (plugin.InsertedText(("", " keeps ", ""), (owner, owner)),),
        )
        self.assertEqual(
            named(ui, "ThingsTable").slots["empty"],
            (
                plugin.InsertedText(
                    ("No ", " yet."), (plugin.NameValue(("row", "name")),)
                ),
            ),
        )

    def test_an_enum_names_its_values_that_carry_fields(self):
        things = THINGS.replace(
            "entity Thing:\n",
            "enum Shelf:\n    top\n    low:\n        depth: int\n\nentity Thing:\n",
        ).replace("    weight: int?", "    shelf: Shelf\n    weight: int?", 1)
        self.assertIn("enum Shelf:", things)
        self.assertIn("    shelf: Shelf\n", things)
        ui = self.project(SCREENS, things=things).interface()
        (rows,) = named(ui, "ThingsTable").slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        shelf = next(f for f in rows.record.fields if f.name == "shelf")
        typed = ui.type(shelf)
        self.assertEqual(
            (typed.kind, typed.name, typed.values, typed.carrying),
            ("enum", "Shelf", ("top", "low"), ("low",)),
        )

    def test_a_label_with_insertions_is_a_text_with_insertions(self):
        # A quoted text with insertions stands for a label, and has no id.
        screens = SCREENS.replace(
            'on refused thing_on_list(existing): notify "On the list"',
            'on refused thing_on_list(existing): notify "{existing} is on the list"',
        ).replace('help weight_help "In grams."', 'help "In grams, as {draft.name}."')
        ui = self.project(screens).interface()
        form = named(ui, "AddThingForm")
        (said,) = form.reactions[1].actions
        assert isinstance(said, plugin.Ran)
        self.assertEqual(
            said.value,
            plugin.InsertedText(
                ("", " is on the list"), (plugin.NameValue(("existing",)),)
            ),
        )
        helps = [
            e.slots["help"]
            for e in ui.elements
            if e.kind.name == "field" and "label" in e.slots
        ]
        self.assertEqual(
            helps,
            [
                (
                    plugin.InsertedText(
                        ("In grams, as ", "."), (plugin.NameValue(("draft", "name")),)
                    ),
                )
            ],
        )

    def test_a_text_with_an_insertion_of_another_form_is_its_line(self):
        screens = SCREENS.replace('title: "Things"', 'title: "{count(things)} things"')
        page = named(self.project(screens).interface(), "ThingsPage")
        self.assertEqual(
            page.slots["title"],
            (plugin.Unread(10, 'title: "{count(things)} things"'),),
        )

    def test_a_value_of_the_host_has_its_description_and_its_type(self):
        screens = SCREENS.replace(
            "    > The screens of the keeper.\n",
            "    > The screens of the keeper.\n\ndescribe Client:\n"
            "    host names: list[text]\n        > The names that a person may give.\n",
        ).replace("field name, help Thing.name", "field name, options names")
        ui = self.project(screens).interface()
        (field,) = (
            e for e in ui.elements if e.kind.name == "field" and "options" in e.slots
        )
        (options,) = field.slots["options"]
        assert isinstance(options, plugin.HostValue)
        host = options.host
        self.assertEqual((host.name, host.line), ("names", 7))
        self.assertEqual(
            host.description, plugin.Description("Client", "screens.vard", 6)
        )
        self.assertEqual(
            host.type, plugin.Type("list", item=plugin.Type("text", length=None))
        )

    def test_a_type_has_its_items_type_and_its_record(self):
        project = self.project()
        Path("things.vard").write_text(
            THINGS.replace("existing: text", "existing: set[Thing]").replace(
                "else thing_on_list(name)",
                "else thing_on_list({t in before.things where t.name == name})",
            )
        )
        form = named(project.interface(), "AddThingForm")
        (sent,) = form.slots["sends"]
        assert isinstance(sent, plugin.Sent)
        code = next(c for c in sent.event.codes if c.name == "thing_on_list")
        held = code.parameters[0].type
        self.assertEqual((held.kind, held.record), ("set", None))
        assert held.item is not None and held.item.record is not None
        self.assertEqual((held.item.kind, held.item.name), ("entity", "Thing"))
        self.assertEqual([f.name for f in held.item.record.fields], ["name", "weight"])
        self.assertEqual([f.name for f in held.item.record.key], ["name"])
        # A type that is no list and no record has neither.
        name = sent.event.parameters[0].type
        self.assertEqual((name.kind, name.item, name.record), ("text", None, None))

    def test_a_value_of_the_host_read_through_a_refining_description(self):
        # `Screens` refines `Things`, which writes the entry.
        project = self.project(
            SCREENS.replace(
                "field name, help Thing.name", "field name, options Screens.names"
            )
        )
        Path("things.vard").write_text(
            THINGS.replace(
                "codes:\n",
                "host names: list[text]\n    > The names that a person may give.\n\n"
                "codes:\n",
            )
        )
        ui = project.interface()
        (field,) = (
            e for e in ui.elements if e.kind.name == "field" and "options" in e.slots
        )
        (options,) = field.slots["options"]
        assert isinstance(options, plugin.HostValue)
        self.assertEqual(
            options.host.description, plugin.Description("Things", "things.vard", 1)
        )

    def test_an_alias_that_holds_itself_gives_its_items_once(self):
        screens = SCREENS.replace(
            "input ThingInput",
            'type Tree: list[Tree]\n\npage TreePage(tree: Tree):\n    path: "/tree"\n'
            '    title: "Tree"\n    button "Tree"\n\ninput ThingInput',
        )
        page = named(self.project(screens).interface(), "TreePage")
        self.assertEqual(
            page.parameters[0].type, plugin.Type("list", item=plugin.Type("list"))
        )

    def test_a_label_has_its_id_and_its_text(self):
        first, second = self.ui.elements[8], self.ui.elements[9]
        # The field's declaration gives the id its text.
        self.assertEqual(
            first.slots["help"], (plugin.LabelValue("Thing.name", "Name"),)
        )
        self.assertEqual(
            second.slots["help"], (plugin.LabelValue("weight_help", "In grams."),)
        )
        # A text alone, as the whole value of the slot `label`, keeps the line's id.
        self.assertEqual(
            second.slots["label"], (plugin.LabelValue("Thing.weight", "Weight"),)
        )

    def test_an_input_and_the_event_that_a_form_sends(self):
        form = named(self.ui, "AddThingForm")
        (given,) = form.slots["input"]
        assert isinstance(given, plugin.InputValue)
        taken = given.input
        self.assertEqual(
            (taken.name, taken.file, taken.line, taken.partial),
            ("ThingInput", "screens.vard", 6, False),
        )
        assert taken.record is not None
        self.assertEqual(taken.record.name, "Thing")
        self.assertEqual([f.name for f in taken.fields], ["name", "weight"])
        (sent,) = form.slots["sends"]
        assert isinstance(sent, plugin.Sent)
        self.assertEqual(
            sent.arguments,
            (
                ("name", plugin.NameValue(("draft", "name"))),
                ("weight", plugin.NameValue(("draft", "weight"))),
            ),
        )
        event = sent.event
        self.assertEqual(
            (event.name, event.file, event.line), ("add_thing", "things.vard", 19)
        )
        self.assertEqual(
            event.parameters,
            (
                plugin.Parameter("name", plugin.Type("text")),
                plugin.Parameter("weight", plugin.Type("int", optional=True)),
            ),
        )
        self.assertEqual(
            event.returns, (plugin.Parameter("count", plugin.Type("int")),)
        )
        self.assertEqual(
            event.codes,
            (
                plugin.Code("not_permitted", "things.vard", 5, "Not permitted", ()),
                plugin.Code(
                    "thing_on_list",
                    "things.vard",
                    6,
                    "The list already has this thing",
                    (plugin.Parameter("existing", plugin.Type("text")),),
                ),
            ),
        )

    def test_an_action_has_its_value_or_the_element_that_it_names(self):
        (louder,) = self.ui.elements[1].slots["on_click"]
        assert isinstance(louder, plugin.Ran)
        self.assertEqual(
            (louder.action.name, louder.action.description.name, louder.action.line),
            ("sound", "Kit", 6),
        )
        self.assertEqual(
            louder.action.parameters,
            (plugin.Parameter("volume", plugin.Type("int", optional=True)),),
        )
        self.assertEqual((louder.value, louder.target), (plugin.Absent(), None))
        (add,) = self.ui.elements[6].slots["on_click"]
        assert isinstance(add, plugin.Ran)
        self.assertEqual(
            (add.action.name, add.action.description.name), ("open", "WebUI")
        )
        self.assertIsNone(add.value)
        self.assertIs(add.target, named(self.ui, "AddThingForm"))


class Labels(Case):
    def test_a_name_alone_is_an_id_where_a_value_of_that_name_is_in_scope(self):
        screens = SCREENS.replace(
            "field name, help Thing.name", "field name, help draft"
        )
        ui = self.project(screens).interface()
        field = ui.elements[8]
        self.assertEqual(field.slots["help"], (plugin.LabelValue("draft", None),))

    def test_an_action_that_takes_a_label_gives_a_name_alone_as_an_id(self):
        # `things` is a state, and after an action that takes a label it is an id.
        screens = SCREENS.replace(
            '    title: "Things"\n',
            '    title: "Things"\n    button "Tell", on_click notify things\n',
        )
        ui = self.project(screens).interface()
        (ran,) = (
            value
            for element in ui.elements
            for value in element.slots.get("on_click", ())
            if isinstance(value, plugin.Ran) and value.action.name == "notify"
        )
        self.assertEqual(ran.value, plugin.LabelValue("things", None))


class Reactions(Case):
    def test_an_element_takes_the_default_reactions_that_it_does_not_handle(self):
        ui = self.project().interface()
        form = named(ui, "AddThingForm")
        assert form.through is not None
        self.assertEqual((form.through.name, form.through.file), ("Kit", "kit.vard"))
        success, named_code, default = form.reactions
        self.assertEqual(
            (
                success.outcome,
                success.code,
                success.file,
                success.line,
                success.default,
            ),
            ("success", None, "screens.vard", 32, False),
        )
        (notify,) = success.actions
        assert isinstance(notify, plugin.Ran)
        self.assertEqual(notify.action.name, "notify")
        self.assertEqual(notify.value, plugin.LabelValue("added", "Added"))
        self.assertEqual(
            (named_code.outcome, named_code.code, named_code.names, named_code.default),
            ("refused", "thing_on_list", ("existing",), False),
        )
        (said,) = named_code.actions
        assert isinstance(said, plugin.Ran)
        self.assertEqual(said.value, plugin.LabelValue(None, "On the list"))
        # The description's `on refused` runs for each code that the element's own
        # clauses do not handle.
        self.assertEqual(
            (
                default.outcome,
                default.code,
                default.file,
                default.line,
                default.default,
            ),
            ("refused", None, "kit.vard", 4, True),
        )
        (message,) = default.actions
        assert isinstance(message, plugin.Ran)
        self.assertEqual(message.value, plugin.NameValue(("refusal", "message")))

    def test_a_clause_of_the_element_for_every_refusal_replaces_the_default(self):
        screens = SCREENS.replace(
            "    on refused thing_on_list(existing): notify",
            "    on refused: notify",
        )
        ui = self.project(screens).interface()
        form = named(ui, "AddThingForm")
        self.assertEqual(
            [(r.outcome, r.code, r.default) for r in form.reactions],
            [("success", None, False), ("refused", None, False)],
        )

    def test_an_element_that_sends_no_event_takes_no_default_reaction(self):
        ui = self.project().interface()
        page, button = named(ui, "ThingsPage"), ui.elements[1]
        assert page.through is not None and button.through is not None
        self.assertEqual((page.through.name, button.through.name), ("Kit", "Kit"))
        self.assertEqual((page.reactions, button.reactions), ((), ()))

    def test_a_kind_that_the_file_does_not_name_is_read_through_its_description(self):
        ui = self.project().interface()
        confirm = ui.elements[2]
        assert confirm.through is not None
        self.assertEqual(confirm.through.name, "WebUI")
        self.assertEqual(confirm.reactions, ())


class Problems(Case):
    def test_a_project_without_its_files_is_a_problem(self):
        project = self.project(toml="[plugins.webui]\n")
        with self.assertRaises(plugin.Problem) as raised:
            project.interface()
        self.assertEqual(
            str(raised.exception),
            "vard.toml:1: no [project] with roots and files; add it to vard.toml",
        )

    def test_files_that_do_not_check_give_each_problem(self):
        screens = SCREENS.replace("rows: things", "rows: everything").replace(
            "field name, help Thing.name", "field size"
        )
        project = self.project(screens)
        with self.assertRaises(plugin.Unmapped) as raised:
            project.interface()
        self.assertEqual(
            [(p.file, p.line) for p in raised.exception.problems],
            [("screens.vard", 18), ("screens.vard", 29)],
        )


class Model(Case):
    def test_a_field_does_not_take_the_label_of_another_entity_of_its_name(self):
        # Another file of the project declares an entity of the same name, whose
        # fields have the same label ids.
        files = 'files = ["things.vard", "screens.vard"]'
        project = self.project(
            toml=TOML.replace(
                files, 'files = ["archive.vard", "things.vard", "screens.vard"]'
            )
        )
        Path("archive.vard").write_text(ARCHIVE)
        ui = project.interface()
        (rows,) = named(ui, "ThingsTable").slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        name, weight = rows.record.fields
        self.assertEqual((name.file, weight.file), ("things.vard", "things.vard"))
        self.assertEqual(ui.label(name), "Name")
        # The one text that the model keeps for the id of `weight` is the other
        # entity's, so the text that a line of the screens gives is not read.
        self.assertIsNone(ui.label(weight))

    def test_a_slot_that_a_line_sets_under_when_has_the_line_of_its_when(self):
        title = '    title: "Things"\n'
        more = '    title when true: "More"\n    title when true: "Most"\n'
        ui = self.project(SCREENS.replace(title, title + more)).interface()
        page = named(ui, "ThingsPage")
        self.assertEqual(page.lines["title"], 10)
        self.assertEqual(page.conditional, frozenset({"title"}))
        self.assertEqual(page.conditioned, {"title": 11})

    def test_a_field_is_the_five_attributes_that_it_was(self):
        model = self.project().model("things.vard")
        (things,) = model.states
        name = things.fields[0]
        self.assertEqual(
            dataclasses.astuple(name), ("name", "things.vard", 9, True, False)
        )
        # The field of the interface is the field of the model.
        (rows,) = named(self.project().interface(), "ThingsTable").slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        self.assertEqual(rows.record.fields[0], name)
        self.assertEqual(model.type(name), plugin.Type("text", length=40))


class Shop(unittest.TestCase):
    """The shop example, whose interface holds forms that a generator may not map."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        shutil.copytree(REPO / "examples/shop", tmp.name, dirs_exist_ok=True)
        os.chdir(tmp.name)
        Path("vard.toml").write_text(
            '[project]\nnotation = 1\nroots = ["app.vard"]\nfiles = ["*.vard"]\n\n'
            "[plugins.webui]\n"
        )
        self.ui = plugin.Project("vard.toml", {}).interface()

    def test_every_element_has_a_kind_of_the_shop_or_of_its_base(self):
        self.assertGreater(len(self.ui.elements), 50)
        names = {e.kind.root.description.name for e in self.ui.elements}
        self.assertEqual(names, {"WebUI"})
        page = named(self.ui, "ProductsPage").kind
        self.assertEqual(page.description.name, "AdminUI")
        self.assertIn("editable", [s.name for s in page.slots])
        self.assertIn("editing", [x.name for x in page.exposes])

    def test_an_element_has_the_name_before_its_colon(self):
        tabs = [e for e in self.ui.elements if e.kind.name == "tab"]
        self.assertEqual([e.called for e in tabs], ["overview", "terms", "orders"])
        # A tab is no declared element, and a declared element has no such name.
        self.assertEqual({e.name for e in tabs}, {None})
        self.assertEqual({e.called for e in self.ui.declared}, {None})

    def test_a_value_that_vard_does_not_give_is_the_line_that_writes_it(self):
        unread = [
            (element.file, value.line)
            for element in self.ui.elements
            for values in element.slots.values()
            for value in values
            if isinstance(value, plugin.Unread)
        ]
        self.assertTrue(unread)
        lines = Path("ui.vard").read_text().splitlines()
        for file, line in unread:
            self.assertEqual(file, "ui.vard")
            self.assertTrue(lines[line - 1].strip())

    def test_an_argument_of_a_declared_element_has_its_parameters_name(self):
        placed = [
            value
            for element in self.ui.elements
            for values in element.slots.values()
            for value in values
            if isinstance(value, plugin.Placed) and value.arguments
        ]
        self.assertTrue(placed)
        for value in placed:
            names = [p.name for p in value.element.parameters]
            self.assertEqual([name for name, _ in value.arguments], names)


if __name__ == "__main__":
    unittest.main()
