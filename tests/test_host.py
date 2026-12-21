"""`vard.host`: what a host reads of a file (docs/host.md).

tests/fixtures/terms holds the example: `calls.vard` declares the kinds, and `policy.vard`
writes an element under a description, under two host functions, and under an action.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import application, asked, host, plugin
from vard.prepared import Prepared
from vard.schema import Schema

TERMS = Path(__file__).parent / "fixtures/terms"
CALLS = (TERMS / "calls.vard").read_text(encoding="utf-8")
POLICY = (TERMS / "policy.vard").read_text(encoding="utf-8")

HEAD = """\
describe Policy as Gateway from "calls.vard"

describe Crm:
    > What the host reads.
"""


def line_of(text: str, fragment: str) -> int:
    return next(i for i, x in enumerate(text.splitlines(), 1) if fragment in x)


def plain(value: plugin.Value) -> object:
    """A value as plain data: a literal as its value, a name in scope as its name, an
    element as its slots, and a value of another form as its text with its line."""
    match value:
        case plugin.Text(value=text):
            return text
        case plugin.Number(value=number):
            return {"number": number}
        case plugin.Flag(value=flag):
            return flag
        case plugin.NameValue(names=names):
            return {"name": ".".join(names)}
        case plugin.Child(element=element):
            return slots(element)
        case plugin.Unread(line=line, text=text):
            return {"written": text, "line": line}
    raise AssertionError(value)


def slots(element: plugin.Element | None) -> dict[str, list[object]]:
    assert element is not None
    return {name: [plain(v) for v in values] for name, values in element.slots.items()}


def kind(element: plugin.Element | None) -> str:
    assert element is not None
    return f"{element.kind.description.name}.{element.kind.name}"


def typed(entry: host.Entry) -> tuple:
    """An entry's parameters, each with the kind of its type, and the kind of its
    own type."""
    return (
        [(p.name, p.type.kind) for p in entry.parameters],
        entry.type.kind if entry.type is not None else None,
    )


class Read(unittest.TestCase):
    def read(self, policy: str, calls: str = CALLS) -> host.File:
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for name, text in {"calls.vard": calls, "policy.vard": policy}.items():
            Path(tmp, name).write_text(text, encoding="utf-8")
        return host.read(str(Path(tmp, "policy.vard")))

    def problems(self, policy: str, calls: str = CALLS) -> list[tuple[str, int, str]]:
        with self.assertRaises(host.Unchecked) as raised:
            self.read(policy, calls)
        return [
            (Path(p.file).name, p.line, p.message) for p in raised.exception.problems
        ]

    def entry(self, policy: str, name: str, calls: str = CALLS) -> host.Entry:
        file = self.read(policy, calls)
        return next(
            entry
            for description in file.descriptions
            for entry in description.entries
            if entry.name == name
        )


class Example(Read):
    def setUp(self):
        self.file = host.read(str(TERMS / "policy.vard"))
        self.policy, self.crm = self.file.descriptions

    def test_the_descriptions_that_the_file_declares(self):
        self.assertEqual(self.file.path, str(TERMS / "policy.vard"))
        said = (
            "What the gateway reads from the tenant's CRM for a check, "
            "and what it asks the CRM to do."
        )
        self.assertEqual(
            [(d.name, d.line, d.prose) for d in self.file.descriptions],
            [
                ("Policy", 1, ("One tenant's rules of a vote on a startup.",)),
                ("Crm", line_of(POLICY, "describe Crm:"), (said,)),
            ],
        )
        self.assertEqual(Path(self.crm.file).name, "policy.vard")

    def test_a_description_has_its_element(self):
        self.assertIsNone(self.policy.element)
        self.assertEqual(self.policy.entries, ())
        self.assertEqual(kind(self.crm.element), "ServiceCalls.service")
        self.assertEqual(slots(self.crm.element), {"registry_name": ["crm"]})
        assert self.crm.element is not None
        self.assertEqual(self.crm.element.line, line_of(POLICY, 'service: "crm"'))

    def test_the_entries_in_the_order_written(self):
        self.assertEqual(
            [(e.kind, e.name, e.line, *typed(e)) for e in self.crm.entries],
            [
                (
                    "host",
                    "startup_exists",
                    line_of(POLICY, "host startup_exists"),
                    [("startup", "int")],
                    "bool",
                ),
                (
                    "host",
                    "has_voted",
                    line_of(POLICY, "host has_voted"),
                    [("startup", "int"), ("person", "text")],
                    "bool",
                ),
                (
                    "action",
                    "cast_vote",
                    line_of(POLICY, "action cast_vote"),
                    [("startup", "int"), ("in_favor", "bool")],
                    None,
                ),
            ],
        )
        self.assertEqual(
            [e.prose for e in self.crm.entries],
            [
                ("True when the CRM has the startup.",),
                ("True when the CRM holds this person's vote on the startup.",),
                ("Records the requester's vote on a startup.",),
            ],
        )

    def test_each_entry_has_its_element_with_the_values_of_its_slots(self):
        exists, voted, cast = self.crm.entries
        self.assertEqual(
            [kind(e.element) for e in self.crm.entries],
            ["ServiceCalls.read", "ServiceCalls.read", "ServiceCalls.call"],
        )
        # A literal is its value, a parameter of the entry its name, and an element
        # in a list its own slots.
        self.assertEqual(
            slots(exists.element),
            {
                "tool": ["crm.startup_get"],
                "arguments": [{"title": ["id"], "of": [{"name": "startup"}]}],
                "value": ["found"],
            },
        )
        self.assertEqual(
            slots(voted.element),
            {
                "tool": ["crm.startup_voted"],
                "arguments": [
                    {"title": ["id"], "of": [{"name": "startup"}]},
                    {"title": ["voter"], "of": [{"name": "person"}]},
                ],
                "value": ["voted"],
            },
        )
        self.assertEqual(
            slots(cast.element),
            {
                "tool": ["crm.startup_vote"],
                "arguments": [
                    {"title": ["id"], "of": [{"name": "startup"}]},
                    {"title": ["vote.inFavor"], "of": [{"name": "in_favor"}]},
                    {"title": ["source"], "of": ["gateway"]},
                ],
            },
        )

    def test_an_element_has_the_place_that_writes_it(self):
        voted = self.crm.entries[1].element
        assert voted is not None
        self.assertEqual(Path(voted.file).name, "policy.vard")
        self.assertEqual(voted.line, line_of(POLICY, "host has_voted") + 2)
        self.assertEqual(
            voted.lines,
            {
                "tool": voted.line + 1,
                "arguments": voted.line + 2,
                "value": voted.line + 5,
            },
        )
        self.assertIsNone(voted.parent)
        first = voted.slots["arguments"][0]
        assert isinstance(first, plugin.Child)
        self.assertIs(first.element.parent, voted)
        self.assertEqual(first.element.slot, "arguments")

    def test_a_file_gives_only_the_descriptions_that_it_declares(self):
        calls = host.read(str(TERMS / "calls.vard"))
        self.assertEqual(
            [(d.name, d.element, d.entries) for d in calls.descriptions],
            [("Gateway", None, ()), ("ServiceCalls", None, ())],
        )
        # Prose that the file wraps comes as its lines.
        first = (
            "A gateway that offers each event of a policy to an agent as a tool, "
            "and serves each term of"
        )
        self.assertEqual(
            calls.descriptions[0].prose,
            (first, "the policy by a call of a tool of a service."),
        )


class Document(Read):
    """docs/host.md shows what `read` gives for its example. The values that it
    states are the values of the module."""

    def setUp(self):
        text = (Path(__file__).parent.parent / "docs/host.md").read_text(
            encoding="utf-8"
        )
        self.text = text
        fence = text.split("```vard\n", 1)[1].split("```", 1)[0]
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        Path(tmp, "warehouse.vard").write_text(fence, encoding="utf-8")
        self.file = host.read(str(Path(tmp, "warehouse.vard")))

    def said(self, written: str) -> None:
        """The document states this after a `#`."""
        self.assertIn(f"# {written}", self.text)

    def test_the_example_gives_what_the_document_states(self):
        served, sources, warehouse = self.file.descriptions
        self.assertEqual(
            [(d.name, d.element, d.entries) for d in (served, sources)],
            [("Served", None, ()), ("Sources", None, ())],
        )
        self.said(f'("{warehouse.prose[0]}",)')
        self.assertEqual(kind(warehouse.element), "Sources.system")
        self.assertEqual(slots(warehouse.element), {"known_as": ["warehouse"]})
        in_stock, reserve = warehouse.entries
        self.said(f'"{in_stock.kind}", "{in_stock.name}"')
        parameters = [(p.name, p.type.kind) for p in in_stock.parameters]
        self.said(repr(parameters).replace("'", '"'))
        self.said(f'("{in_stock.prose[0]}",)')
        self.assertEqual(typed(in_stock)[1], "bool")
        self.assertEqual(typed(reserve), ([("sku", "text"), ("amount", "int")], None))
        lookup = in_stock.element
        assert lookup is not None
        self.assertEqual(lookup.kind.name, "lookup")
        self.assertEqual(lookup.slots["endpoint"], (plugin.Text("stock.available"),))
        first, second = lookup.slots["passes"]
        assert isinstance(first, plugin.Child) and isinstance(second, plugin.Child)
        self.assertEqual(
            first.element.slots,
            {"title": (plugin.Text("sku"),), "of": (plugin.NameValue(("sku",)),)},
        )
        (unread,) = second.element.slots["of"]
        assert isinstance(unread, plugin.Unread)
        self.assertIn(f"(Unread({unread.line}, {unread.text!r}),)", self.text)

    def test_a_text_with_an_insertion_has_its_pieces_and_its_values(self):
        fence = self.text.split("```vard\n", 1)[1].split("```", 1)[0]
        self.assertEqual(fence.count('"stock.available"'), 1)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        path = Path(tmp, "warehouse.vard")
        path.write_text(
            fence.replace('"stock.available"', '"stock.{sku}.available"'),
            encoding="utf-8",
        )
        in_stock = host.read(str(path)).descriptions[2].entries[0]
        assert in_stock.element is not None
        self.assertEqual(
            in_stock.element.slots["endpoint"],
            (
                plugin.InsertedText(
                    ("stock.", ".available"), (plugin.NameValue(("sku",)),)
                ),
            ),
        )

    def test_the_examples_event_gives_what_the_document_states(self):
        in_stock, reserve = self.file.descriptions[2].entries
        (sell,) = self.file.events
        self.said(f'"{sell.name}", {sell.stopped}')
        parameters = [(p.name, p.type.kind) for p in sell.parameters]
        self.said(repr(parameters).replace("'", '"'))
        (read,), (run,) = sell.reads, sell.runs
        given = (
            ("sku", plugin.NameValue(("sku",))),
            ("amount", plugin.NameValue(("amount",))),
        )
        self.assertIs(read.entry, in_stock)
        self.assertEqual(read.arguments, given)
        self.assertIn(f"read.line  # {read.line}\n", self.text)
        self.assertIs(run.entry, reserve)
        self.assertEqual(run.arguments, given)
        self.assertIn(f"run.conditional  # {run.conditional}\n", self.text)


class Values(Read):
    def test_a_value_of_another_form_is_its_written_text_with_its_line(self):
        policy = HEAD + (
            "    host a(startup: int): bool\n"
            "        read:\n"
            '            tool: "t"\n'
            "            arguments:\n"
            '                "next": startup + 1\n'
            '                "count": 5\n'
            '                "strict": true\n'
        )
        self.assertEqual(
            slots(self.entry(policy, "a").element)["arguments"],
            [
                {
                    "title": ["next"],
                    "of": [
                        {
                            "written": '"next": startup + 1',
                            "line": line_of(policy, "startup + 1"),
                        }
                    ],
                },
                {"title": ["count"], "of": [{"number": "5"}]},
                {"title": ["strict"], "of": [True]},
            ],
        )

    def test_a_condition_and_a_local_name_show_on_the_element(self):
        # Vard sets no limit on them here; a host that serves a term always refuses
        # them.
        policy = HEAD + (
            "    host a(startup: int, flagged: bool): bool\n"
            "        read:\n"
            "            let key = startup\n"
            '            tool: "t"\n'
            "            arguments:\n"
            '                "id": key\n'
            '                "mark": 1 when flagged\n'
            '            value: "v" when flagged\n'
        )
        element = self.entry(policy, "a").element
        assert element is not None
        self.assertEqual(element.lets, ("key",))
        self.assertEqual(element.conditional, frozenset({"value"}))
        first, second = element.slots["arguments"]
        assert isinstance(first, plugin.Child) and isinstance(second, plugin.Child)
        self.assertEqual(slots(first.element)["of"], [{"name": "key"}])
        self.assertEqual((first.element.when, second.element.when), (False, True))

    def test_an_element_of_the_interface_that_a_slot_names_is_its_written_text(self):
        calls = CALLS + (
            "\n    element card:\n"
            "        title: text  main\n"
            "\n    element shown for host:\n"
            "        to: card  reference\n"
        )
        policy = HEAD + (
            "    host a: int\n        shown:\n            to: Home\n\n"
            'card Home:\n    title: "Home"\n'
        )
        self.assertEqual(
            slots(self.entry(policy, "a", calls).element),
            {"to": [{"written": "to: Home", "line": line_of(policy, "to: Home")}]},
        )

    def test_each_element_that_a_block_list_names_keeps_its_own_line(self):
        calls = CALLS + (
            "\n    element card:\n"
            "        title: text  main\n"
            "\n    element shown for host:\n"
            "        to: list[card]  reference\n"
        )
        policy = HEAD + (
            "    host a: int\n"
            "        shown:\n"
            "            to:\n"
            "                Home\n"
            "                Away\n\n"
            'card Home:\n    title: "Home"\n\n'
            'card Away:\n    title: "Away"\n'
        )
        self.assertEqual(
            slots(self.entry(policy, "a", calls).element),
            {
                "to": [
                    {"written": "Home", "line": line_of(policy, "    Home")},
                    {"written": "Away", "line": line_of(policy, "    Away")},
                ]
            },
        )

    def test_a_name_on_the_second_line_of_a_list_in_brackets_keeps_its_line(self):
        calls = CALLS + (
            "\n    element card:\n"
            "        title: text  main\n"
            "\n    element shown for host:\n"
            "        to: list[card]  reference\n"
        )
        policy = HEAD + (
            "    host a: int\n"
            "        shown:\n"
            "            to: [Home,\n"
            "                 Away]\n\n"
            'card Home:\n    title: "Home"\n\n'
            'card Away:\n    title: "Away"\n'
        )
        first = line_of(policy, "to: [Home,")
        self.assertEqual(
            slots(self.entry(policy, "a", calls).element),
            {
                "to": [
                    {"written": "to: [Home,", "line": first},
                    {"written": "Away]", "line": first + 1},
                ]
            },
        )

    def test_an_action_on_a_declared_element_keeps_the_line_that_writes_it(self):
        calls = CALLS + (
            "\n    element card:\n"
            "        title: text  main\n"
            "\n    action show(target: card)\n"
            "\n    element steps for host:\n"
            "        sends: event?\n"
            "        then: list[action]\n"
        )
        policy = POLICY + (
            "\ndescribe More:\n"
            "    host a: int\n"
            "        steps:\n"
            '            sends: vote_for_startup(agent: "x", requester: "y", startup: 1, in_favor: true)\n'
            "            then:\n"
            "                show Home\n"
            "                show Away\n"
            "            on success:\n"
            "                show Away\n"
            "                show Home\n\n"
            'card Home:\n    title: "Home"\n\n'
            'card Away:\n    title: "Away"\n'
        )
        element = self.entry(policy, "a", calls).element
        assert element is not None
        then = line_of(policy, "            then:")
        self.assertEqual(
            [plain(value) for value in element.slots["then"]],
            [
                {"written": "show Home", "line": then + 1},
                {"written": "show Away", "line": then + 2},
            ],
        )
        (reaction,) = element.reactions
        self.assertEqual(
            [plain(action) for action in reaction.actions],
            [
                {"written": "show Away", "line": then + 4},
                {"written": "show Home", "line": then + 5},
            ],
        )

    def test_an_action_call_that_continues_keeps_the_line_of_its_name(self):
        calls = CALLS + (
            "\n    element card:\n"
            "        title: text  main\n"
            "\n    action show(target: card)\n"
            "\n    element steps for host:\n"
            "        then: list[action]\n"
        )
        policy = HEAD + (
            "    host a: int\n"
            "        steps:\n"
            "            then: [show(\n"
            "                       Home)]\n\n"
            'card Home:\n    title: "Home"\n'
        )
        first = line_of(policy, "then: [show(")
        self.assertEqual(
            slots(self.entry(policy, "a", calls).element),
            {"then": [{"written": "then: [show(", "line": first}]},
        )


class Entries(Read):
    def test_a_host_value_has_no_parameters_and_an_action_has_no_type(self):
        policy = HEAD + "    host today: date\n    action ping()\n"
        today, ping = self.read(policy).descriptions[1].entries
        self.assertEqual((today.kind, *typed(today)), ("host", [], "date"))
        self.assertEqual((ping.kind, *typed(ping)), ("action", [], None))
        self.assertEqual((today.element, today.prose), (None, ()))

    def test_an_optional_type_and_a_declared_type(self):
        policy = (
            'describe Policy as Gateway from "calls.vard"\n\n'
            "enum Stage:\n    open\n    closed\n\n"
            "describe Crm:\n"
            "    host stage(startup: int): Stage?\n"
        )
        stage = self.entry(policy, "stage")
        assert stage.type is not None
        self.assertEqual(
            (stage.type.kind, stage.type.name, stage.type.optional, stage.type.values),
            ("enum", "Stage", True, ("open", "closed")),
        )

    def test_the_terms_of_the_first_description_stand_at_the_top_of_the_file(self):
        policy = (
            'describe Policy as Gateway from "calls.vard"\n'
            "    > The rules.\n\n"
            "host top(id: int): bool\n"
            "    > True for a known id.\n"
            "    # A comment between the prose and the element.\n"
            "    read:\n"
            '        tool: "t"\n'
        )
        (first,) = self.read(policy).descriptions
        self.assertEqual((first.name, first.prose), ("Policy", ("The rules.",)))
        (top,) = first.entries
        self.assertEqual((top.name, top.prose), ("top", ("True for a known id.",)))
        self.assertEqual(slots(top.element), {"tool": ["t"]})

    def test_a_declaration_that_continues_on_a_second_line_keeps_its_prose(self):
        policy = HEAD + (
            "    host a(first: int,\n"
            "           second: int): bool\n"
            "        > Explains both parameters.\n"
            "    action b(first: int,\n"
            "             second: int)\n"
            "        > Does both.\n"
        )
        a, b = self.read(policy).descriptions[1].entries
        self.assertEqual(typed(a), ([("first", "int"), ("second", "int")], "bool"))
        self.assertEqual(a.prose, ("Explains both parameters.",))
        self.assertEqual(b.prose, ("Does both.",))

    def test_prose_of_several_lines_and_none(self):
        policy = HEAD + (
            "    host a: int\n"
            "        > First line,\n"
            "        > and the second.\n"
            "    host b: int\n"
        )
        a, b = self.read(policy).descriptions[1].entries
        self.assertEqual(a.prose, ("First line,", "and the second."))
        self.assertEqual(b.prose, ())


class Fields(Read):
    """The fields of the struct that a host value or a host function gives."""

    def given(self, field: host.Field) -> tuple:
        item = field.item.kind if field.item is not None else None
        return field.name, field.type.kind, field.type.optional, item, field.prose

    def test_the_example_gives_the_fields_in_the_order_written(self):
        path = TERMS / "vote_state.vard"
        text = path.read_text(encoding="utf-8")
        vote_state, cast_vote, set_status = host.read(str(path)).descriptions[1].entries
        self.assertEqual(
            [(*self.given(f), f.line) for f in vote_state.fields],
            [
                ("status", "enum", False, None, (), line_of(text, "    status: ")),
                (
                    "voters",
                    "set",
                    False,
                    "text",
                    ("Everyone who has voted on the startup.",),
                    line_of(text, "    voters: "),
                ),
                (
                    "in_favor",
                    "set",
                    False,
                    "text",
                    ("Those of the voters who voted in favor.",),
                    line_of(text, "    in_favor: "),
                ),
                (
                    "late_round",
                    "bool",
                    False,
                    None,
                    ("True when the startup's round is a late one.",),
                    line_of(text, "    late_round: "),
                ),
            ],
        )
        status = vote_state.fields[0]
        self.assertEqual(status.type.name, "PipelineStatus")
        self.assertEqual(status.type.values[:2], ("prospect", "screening"))
        self.assertEqual({f.file for f in vote_state.fields}, {str(path)})
        self.assertEqual((cast_vote.fields, set_status.fields), ((), ()))

    def test_an_entry_of_another_type_has_no_fields(self):
        policy = (
            'describe Policy as Gateway from "calls.vard"\n\n'
            "entity Item:\n    id: int identity\n    name: text\n\n"
            "state items: set[Item]\n\n"
            "describe Crm:\n"
            "    host flag(id: int): bool\n"
            "    host one(id: int): Item?\n"
            "    host all_items: set[Item]\n"
            "    action ping()\n"
        )
        entries = self.read(policy).descriptions[1].entries
        self.assertEqual([entry.fields for entry in entries], [(), (), (), ()])

    def test_a_struct_of_another_file_an_alias_a_list_and_a_host_value(self):
        calls = CALLS + (
            "\ntype Names: set[text]\n\n"
            "struct Shared:\n"
            "    names: Names\n"
            "        > Who is named.\n"
            "    steps: list[int]\n"
            "    inner: Inner\n\n"
            "struct Inner:\n    n: int\n"
        )
        policy = HEAD + "    host shared: Shared\n"
        (shared,) = self.read(policy, calls).descriptions[1].entries
        names, _, inner = shared.fields
        self.assertEqual(
            [self.given(f) for f in shared.fields],
            [
                ("names", "set", False, "text", ("Who is named.",)),
                ("steps", "list", False, "int", ()),
                ("inner", "struct", False, None, ()),
            ],
        )
        self.assertEqual(inner.type.name, "Inner")
        self.assertEqual({Path(f.file).name for f in shared.fields}, {"calls.vard"})
        self.assertEqual(names.line, line_of(calls, "    names: Names"))

    def test_the_document_states_what_its_example_gives(self):
        text = (Path(__file__).parent.parent / "docs/host.md").read_text(
            encoding="utf-8"
        )
        section = text.split("## The fields of a struct\n", 1)[1]
        fence = section.split("```vard\n", 1)[1].split("```", 1)[0]
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        Path(tmp, "stockroom.vard").write_text(fence, encoding="utf-8")
        stock, today = (
            host.read(str(Path(tmp, "stockroom.vard"))).descriptions[1].entries
        )
        on_hand, note, holds = stock.fields
        assert stock.type is not None and holds.item is not None
        for written in (
            f'"{stock.type.kind}", "{stock.type.name}", {stock.type.optional}',
            repr([field.name for field in stock.fields]).replace("'", '"'),
            f'"{on_hand.type.kind}", {on_hand.item}',
            f'"{note.type.kind}", {note.type.optional}, {note.type.length}',
            f'"{holds.type.kind}", "{holds.item.kind}"',
            f'("{holds.prose[0]}",)',
        ):
            self.assertIn(f"  # {written}\n", section)
        self.assertIn(f"today.fields  # {today.fields}\n", section)
        self.assertIn(f"holds.line  # {holds.line}\n", section)


class Problems(Read):
    def test_a_file_that_does_not_check_gives_each_problem(self):
        policy = HEAD + (
            "    host a: int\n"
            "        read:\n"
            "            tool: 5\n"
            "    host b(person: text): bool\n"
            "        call:\n"
            '            tool: "t"\n'
        )
        self.assertEqual(
            self.problems(policy),
            [
                (
                    "policy.vard",
                    line_of(policy, "tool: 5"),
                    "slot tool is text, not number",
                ),
                (
                    "policy.vard",
                    line_of(policy, "call:"),
                    "call stands under an action entry, and b is a host entry",
                ),
            ],
        )

    def test_a_finding_of_a_rule_is_a_problem(self):
        policy = POLICY.replace(
            '            value: "found"\n',
            '            value: "found"\n            fields:\n                "a": "b"\n',
        )
        self.assertEqual(
            self.problems(policy),
            [
                (
                    "policy.vard",
                    line_of(policy, "        read:"),
                    "ServiceCalls value_and_fields: A read gives both a value and fields",
                )
            ],
        )

    def test_a_file_that_does_not_parse_is_a_problem(self):
        found = self.problems(HEAD + "    host a int\n")
        self.assertEqual(
            [(file, line) for file, line, _ in found], [("policy.vard", 5)]
        )

    def test_the_error_says_each_problem(self):
        with self.assertRaises(host.Unchecked) as raised:
            self.read(HEAD + "    host a: int\n        read:\n            tool: 5\n")
        self.assertIn(
            "policy.vard:7: slot tool is text, not number", str(raised.exception)
        )

    def test_a_file_that_is_not_there_is_a_problem(self):
        with self.assertRaises(host.Unchecked) as raised:
            host.read(str(TERMS / "none.vard"))
        (problem,) = raised.exception.problems
        self.assertEqual(Path(problem.file).name, "none.vard")
        self.assertIn("cannot read the file", problem.message)


# A model for the reads and the runs of an event. `model_file` gives it its first
# description and the `events:` line of its contract, and keeps each line's number.
MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked
    over(limit: int)  blocked

entity Item:
    id: int identity
    name: text

state items: set[Item]

struct Offer:
    name: text
    price: int
    requires:
        known(name)  else bad

struct VoteState:
    status: text
    history: list[Item]

let hidden(s: text) = secret(s)
let cap = ceiling

describe Host:
    host secret(s: text): bool
    host known(s: text): bool
    host flagged(b: bool): bool
    host ceiling: int
    host vote_state(startup: int): VoteState?
    action note(s: text)
    action ping()

"""


def lowered(path: str, event: str) -> set[tuple[str, int]]:
    """The host values that the lowered admission of an event reads, each by its name
    and the line that declares it."""
    program = asked.event(Prepared(Schema(application.load(path))), event)
    return {(read.host.name, read.host.line) for read in program.hosts.values()}


def walked(event: host.Event) -> set[tuple[str, int]]:
    return {(read.entry.name, read.entry.line) for read in event.reads}


class Events(unittest.TestCase):
    def event(self, body: str, model: str = MODEL, record: bool = False) -> host.Event:
        """The event `test` of the model with this event. Where its admission lowers,
        the host values of its reads are those that the lowered program reads. Where
        record says that a line builds a record, they hold each of those, and
        `self.fewer` holds the ones that the lowered program does not read."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        path = Path(tmp, "probe.vard")
        self.text = model_file(model + body)
        path.write_text(self.text, encoding="utf-8")
        (event,) = host.read(str(path)).events
        if event.stopped is None:
            read = lowered(str(path), "test")
            self.fewer = {name for name, _ in walked(event) - read}
            if record:
                self.assertLessEqual(read, walked(event))
            else:
                self.assertEqual(walked(event), read)
        return event

    def reads(
        self, body: str, record: bool = False
    ) -> list[tuple[str, list[tuple[str, object]], int]]:
        """Each read: the entry's name, each argument under its parameter's name, and
        the line."""
        return [
            (read.entry.name, [(n, plain(v)) for n, v in read.arguments], read.line)
            for read in self.event(body, record=record).reads
        ]

    def at(self, fragment: str) -> int:
        return line_of(self.text, fragment)

    def test_the_example(self):
        (event,) = host.read(str(TERMS / "policy.vard")).events
        self.assertEqual(
            (event.name, [(p.name, p.type.kind) for p in event.parameters]),
            (
                "vote_for_startup",
                [
                    ("agent", "text"),
                    ("requester", "text"),
                    ("startup", "int"),
                    ("in_favor", "bool"),
                ],
            ),
        )
        self.assertEqual(
            (Path(event.file).name, event.line, event.stopped),
            ("policy.vard", line_of(POLICY, "event vote_for_startup"), None),
        )
        self.assertEqual(
            [
                (r.entry.name, [(n, plain(v)) for n, v in r.arguments], r.line)
                for r in event.reads
            ],
            [
                (
                    "startup_exists",
                    [("startup", {"name": "startup"})],
                    line_of(POLICY, "startup_exists(startup)  else"),
                ),
                (
                    "has_voted",
                    [
                        ("startup", {"name": "startup"}),
                        ("person", {"name": "requester"}),
                    ],
                    line_of(POLICY, "not has_voted"),
                ),
            ],
        )
        (run,) = event.runs
        self.assertEqual(
            (run.entry.name, [(n, plain(v)) for n, v in run.arguments], run.line),
            (
                "cast_vote",
                [("startup", {"name": "startup"}), ("in_favor", {"name": "in_favor"})],
                line_of(POLICY, "cast_vote(startup, in_favor)"),
            ),
        )
        self.assertFalse(run.conditional)
        # A read and a run give the entry with its element.
        self.assertEqual(kind(event.reads[1].entry.element), "ServiceCalls.read")
        self.assertEqual(kind(run.entry.element), "ServiceCalls.call")
        self.assertEqual(walked(event), lowered(str(TERMS / "policy.vard"), event.name))

    def test_a_parameter_and_a_literal(self):
        body = (
            "event test(s: text) by staff:\n"
            "    requires:\n"
            "        not secret(s)  else bad\n"
            "        flagged(true)  else bad\n"
            '        not secret("x")  else bad\n'
        )
        self.assertEqual(
            self.reads(body),
            [
                ("secret", [("s", {"name": "s"})], self.at("not secret(s)")),
                ("flagged", [("b", True)], self.at("flagged(true)")),
                ("secret", [("s", "x")], self.at('secret("x")')),
            ],
        )

    def test_a_host_value_has_no_arguments(self):
        body = "event test(n: int) by staff:\n    requires:\n        n < ceiling  else bad\n"
        self.assertEqual(self.reads(body), [("ceiling", [], self.at("n < ceiling"))])

    def test_a_value_of_another_form_is_the_text_of_its_line(self):
        body = (
            "event test(n: int) by staff:\n"
            "    requires:\n"
            "        flagged(n > 1)  else bad\n"
        )
        found = self.reads(body)
        line = self.at("flagged(n > 1)")
        written = {"written": "flagged(n > 1)  else bad", "line": line}
        self.assertEqual(found, [("flagged", [("b", written)], line)])

    def test_a_field_of_a_parameter(self):
        body = (
            "event test(o: Offer) by staff:\n"
            "    requires:\n"
            "        not secret(o.name)  else bad\n"
        )
        # The rule of the struct reads its field as the argument's.
        self.assertEqual(
            self.reads(body),
            [
                ("known", [("s", {"name": "o.name"})], self.at("known(name)")),
                ("secret", [("s", {"name": "o.name"})], self.at("secret(o.name)")),
            ],
        )

    def test_a_let_of_the_event_passes_a_parameter_on(self):
        body = (
            "event test(s: text) by staff:\n"
            "    let t = s\n"
            "    requires:\n"
            "        not secret(t)  else bad\n"
        )
        self.assertEqual(
            self.reads(body), [("secret", [("s", {"name": "s"})], self.at("secret(t)"))]
        )

    def test_a_let_of_the_event_is_read_where_a_line_reads_it(self):
        read = (
            "event test(s: text) by staff:\n"
            "    let ok = secret(s)\n"
            "    requires:\n"
            "        not ok  else bad\n"
            '        ok or s == "a"  else bad\n'
        )
        # One read, at the line of the `let`, though two lines read the name.
        self.assertEqual(
            self.reads(read), [("secret", [("s", {"name": "s"})], self.at("let ok"))]
        )
        unread = (
            "event test(s: text) by staff:\n"
            "    let unused = secret(s)\n"
            "    requires:\n"
            '        s != "a"  else bad\n'
        )
        self.assertEqual(self.reads(unread), [])

    def test_a_top_level_let_is_followed_with_the_callers_arguments(self):
        body = (
            "event test(s: text, n: int) by staff:\n"
            "    requires:\n"
            "        not hidden(s)  else bad\n"
            '        not hidden("x")  else bad\n'
            "        n < cap  else bad\n"
        )
        event = self.event(body)
        self.assertEqual(
            [
                (r.entry.name, [(n, plain(v)) for n, v in r.arguments], r.line)
                for r in event.reads
            ],
            [
                ("secret", [("s", {"name": "s"})], self.at("let hidden")),
                ("secret", [("s", "x")], self.at("let hidden")),
                ("ceiling", [], self.at("let cap")),
            ],
        )

    def test_a_read_under_when_all_and_some(self):
        body = (
            "event test(s: text, flag: bool, xs: list[text]) by staff:\n"
            "    requires:\n"
            "        when flag:\n"
            "            not secret(s)  else bad\n"
            "        all x in xs:\n"
            "            not known(x)\n"
            "        else bad\n"
            "        some(i in before.items where flagged(i.name == s))  else bad\n"
        )
        found = self.reads(body)
        each, some = self.at("known(x)"), self.at("some(i in")
        whole = self.text.splitlines()[some - 1].strip()
        self.assertEqual(
            found,
            [
                ("secret", [("s", {"name": "s"})], self.at("not secret(s)")),
                # A name that `all` binds is no parameter of the event.
                ("known", [("s", {"written": "not known(x)", "line": each})], each),
                ("flagged", [("b", {"written": whole, "line": some})], some),
            ],
        )

    def test_a_read_in_a_refinement_of_a_parameter_and_in_a_codes_argument(self):
        body = (
            "event test(s: text where not secret(value) else bad, n: int) by staff:\n"
            "    requires:\n"
            "        n < 5  else over(ceiling)\n"
        )
        self.assertEqual(
            self.reads(body),
            [
                ("secret", [("s", {"name": "s"})], self.at("event test")),
                ("ceiling", [], self.at("over(ceiling)")),
            ],
        )

    def test_a_read_in_a_refinement_of_a_field_of_an_input(self):
        model = MODEL.replace(
            "    name: text\n\nstate items",
            "    name: text where not secret(value) else bad\n\n"
            "input NewItem: Item[name]\n\nstate items",
        )
        self.assertNotEqual(model, MODEL)
        body = (
            "event test(i: NewItem) by staff:\n"
            "    requires:\n"
            '        i.name != ""  else bad\n'
        )
        event = self.event(body, model)
        self.assertEqual(
            [
                (r.entry.name, [(n, plain(v)) for n, v in r.arguments], r.line)
                for r in event.reads
            ],
            [("secret", [("s", {"name": "i.name"})], self.at("name: text where"))],
        )

    def test_an_entry_of_a_read_may_stand_in_the_file_that_the_file_refines(self):
        base = (
            "describe Base\n\n"
            "codes:\n    denied  blocked\n    bad     blocked\n\n"
            "host secret(s: text): bool\n"
            "    > True for a secret.\n\n"
            "action note(s: text)\n"
        )
        child = (
            'describe Child as Base from "base.vard"\n\n'
            "contract probe\n"
            "    actors: staff\n"
            "    default deny: denied\n"
            "    events: test\n\n"
            "event test(s: text) by staff:\n"
            "    requires:\n"
            "        not secret(s)  else bad\n"
            "    effects:\n"
            "        note(s)\n"
        )
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        Path(tmp, "base.vard").write_text(base, encoding="utf-8")
        Path(tmp, "child.vard").write_text(child, encoding="utf-8")
        file = host.read(str(Path(tmp, "child.vard")))
        # The file declares one description, which holds no entry of its own.
        self.assertEqual(
            [(d.name, d.entries) for d in file.descriptions], [("Child", ())]
        )
        (event,) = file.events
        (read,), (run,) = event.reads, event.runs
        self.assertEqual(
            (read.entry.name, Path(read.entry.file).name, read.entry.line),
            ("secret", "base.vard", line_of(base, "host secret")),
        )
        self.assertEqual(read.entry.prose, ("True for a secret.",))
        self.assertEqual(Path(read.file).name, "child.vard")
        self.assertEqual(
            (run.entry.name, Path(run.entry.file).name), ("note", "base.vard")
        )
        self.assertEqual(walked(event), lowered(str(Path(tmp, "child.vard")), "test"))

    def test_a_let_reads_the_names_of_the_event_where_a_line_binds_one_of_them(self):
        body = (
            "event test(s: text, xs: list[int]) by staff:\n"
            "    let limit = ceiling\n"
            "    let t = s\n"
            "    requires:\n"
            "        all ceiling in xs:\n"
            "            limit > ceiling\n"
            "        else bad\n"
            "        all s in xs:\n"
            "            not secret(t)\n"
            "        else bad\n"
        )
        # `limit` reads the host value, and `t` the parameter, though the line that
        # reads each binds that name anew.
        self.assertEqual(
            self.reads(body),
            [
                ("ceiling", [], self.at("let limit")),
                ("secret", [("s", {"name": "s"})], self.at("not secret(t)")),
            ],
        )

    def test_the_code_of_an_all_line_reads_the_names_around_the_line(self):
        body = (
            "event test(xs: list[int]) by staff:\n"
            "    requires:\n"
            "        all ceiling in xs:\n"
            "            ceiling > 0\n"
            "        else over(ceiling)\n"
        )
        self.assertEqual(self.reads(body), [("ceiling", [], self.at("else over("))])

    def test_an_argument_of_a_top_level_let_is_read_where_the_body_reads_it(self):
        lets = "let unused(n: int) = true\nlet twice(n: int) = n > 0 and n < 9\n\n"
        unread = (
            "event test() by staff:\n    requires:\n        unused(ceiling)  else bad\n"
        )
        self.assertEqual(self.reads(lets + unread), [])
        read = (
            "event test() by staff:\n    requires:\n        twice(ceiling)  else bad\n"
        )
        # One read, at the line that writes the argument.
        self.assertEqual(
            self.reads(lets + read), [("ceiling", [], self.at("twice(ceiling)"))]
        )

    SIZED = (
        "host plus(n: int): int\n\n"
        "struct Sized:\n    n: int = ceiling\n    k: int = 1\n\n"
    )

    def sized(self, parameters: str, line: str) -> list[tuple[str, int]]:
        """The reads of an event with one requirement, which builds a record: each
        read as its entry and its line."""
        body = (
            f"event test({parameters}) by staff:\n"
            "    requires:\n"
            f"        {line}  else bad\n"
        )
        found = self.reads(self.SIZED + body, record=True)
        return [(name, at) for name, _, at in found]

    def test_a_constructor_reads_what_it_is_given_and_each_default(self):
        default = (
            "ceiling",
            line_of(model_file(MODEL + self.SIZED), "n: int = ceiling"),
        )
        self.assertEqual(self.sized("", "Sized().n > 0"), [default])
        self.assertEqual(self.fewer, set())
        # A line that reads another field reads the default all the same, where the
        # lowered program reads the record field by field.
        self.assertEqual(self.sized("", "Sized().k > 0"), [default])
        self.assertEqual(self.fewer, {"ceiling"})
        self.assertEqual(
            self.sized("", "Sized(n: 2, k: plus(1)).k > 0"),
            [default, ("plus", self.at("Sized(n: 2, k:"))],
        )
        self.assertEqual(self.sized("o: Sized", "Sized(k: 2) == o"), [default])
        self.assertEqual(self.fewer, set())

    def test_a_constructor_in_a_let_is_read_where_a_line_reads_the_let(self):
        body = (
            "event test() by staff:\n"
            "    let built = Sized()\n"
            "    let other = Sized(k: plus(1))\n"
            "    requires:\n"
            "        built.n > 0  else bad\n"
        )
        self.assertEqual(
            self.reads(self.SIZED + body, record=True),
            [("ceiling", [], self.at("n: int = ceiling"))],
        )

    def test_a_with_reads_what_it_gives_and_the_default_of_a_field_that_it_names(self):
        default = (
            "ceiling",
            line_of(model_file(MODEL + self.SIZED), "n: int = ceiling"),
        )
        self.assertEqual(self.sized("o: Sized", "(o with (n: 2)).n > 0"), [default])
        self.assertEqual(self.fewer, set())
        # It names no field with a default that reads a host value.
        self.assertEqual(
            self.sized("o: Sized", "(o with (k: plus(1))).k > 0"),
            [("plus", self.at("(o with (k:"))],
        )
        self.assertEqual(self.sized("", "(Sized() with (k: 2)).n > 0"), [default])

    def test_a_with_on_a_name_that_all_binds_reads_the_default(self):
        body = (
            "entity Stock:\n"
            "    id: int identity\n"
            "    size: int = ceiling\n\n"
            "state stocks: set[Stock]\n\n"
            "event test() by staff:\n"
            "    requires:\n"
            "        all i in before.stocks:\n"
            "            (i with (size: 3)).size > 0\n"
            "        else bad\n"
        )
        self.assertEqual(
            self.reads(body, record=True),
            [("ceiling", [], self.at("size: int = ceiling"))],
        )
        self.assertEqual(self.fewer, set())

    def test_a_default_that_builds_its_own_struct_is_read_once(self):
        body = (
            "struct Loop:\n"
            "    n: int = Loop().k\n"
            "    k: int = ceiling\n\n"
            "event test() by staff:\n"
            "    requires:\n"
            "        Loop().k > 0  else bad\n"
        )
        self.assertEqual(
            self.reads(body, record=True),
            [("ceiling", [], self.at("k: int = ceiling"))],
        )
        self.assertEqual(self.fewer, set())

    def test_the_actor_of_the_attempt_is_no_host_value(self):
        body = (
            "host actor: text\n\n"
            "event test() by staff:\n"
            "    requires:\n"
            "        actor is staff  else bad\n"
        )
        self.assertEqual(self.reads(body), [])

    ORDER = (
        "entity Order:\n    id: int identity\n    group terms:\n        x: int = 0\n\n"
    )

    def ordered(self, line: str) -> list[tuple[str, int]]:
        body = f"event test() by staff:\n    requires:\n        {line}  else bad\n"
        found = self.reads(self.ORDER + body, record=True)
        self.assertEqual(self.fewer, set())
        return [(name, at) for name, _, at in found]

    def test_a_field_of_a_group_is_read_through_the_group(self):
        self.assertEqual(
            self.ordered("Order(id: 1, x: ceiling).terms.x == 1"),
            [("ceiling", self.at("Order(id: 1, x: ceiling)"))],
        )
        self.assertEqual(
            self.ordered("Order(id: 1, terms: Order.terms(x: ceiling)).x == 1"),
            [("ceiling", self.at("Order(id: 1, terms:"))],
        )
        self.assertEqual(
            self.ordered("(Order(id: 1) with (terms: Order.terms(x: ceiling))).x == 1"),
            [("ceiling", self.at("(Order(id: 1) with"))],
        )

    def test_a_with_reads_its_base_where_it_names_the_field_that_a_line_reads(self):
        body = (
            "host current: Item\n\n"
            "event test() by staff:\n"
            "    requires:\n"
            '        (current with (name: "x")).name != ""  else bad\n'
        )
        self.assertEqual(
            self.reads(body, record=True), [("current", [], self.at("(current with"))]
        )
        self.assertEqual(self.fewer, set())

    NAMED = (
        "struct Named:\n"
        "    name: text\n"
        "    note: text\n"
        "    requires:\n"
        "        known(name)  else bad\n\n"
        "input Base: Named[name, note]\n"
        "    where name:\n"
        "        not secret(value)  else bad\n\n"
        "input Child: Base[-name]\n\n"
    )

    def test_an_input_takes_the_refinements_of_its_fields_and_not_the_rules(self):
        body = "event test(i: Base) by staff:\n    requires:\n        true  else bad\n"
        self.assertEqual(
            self.reads(self.NAMED + body),
            [("secret", [("s", {"name": "i.name"})], self.at("not secret(value)"))],
        )

    def test_an_input_takes_no_refinement_of_a_field_that_it_leaves_out(self):
        body = "event test(i: Child) by staff:\n    requires:\n        true  else bad\n"
        self.assertEqual(self.reads(self.NAMED + body), [])

    def test_a_code_gives_its_arguments_on_a_requirement_of_the_event_only(self):
        body = (
            "struct Limited:\n"
            "    n: int where value < 5 else over(ceiling)\n"
            "    requires:\n"
            "        n > 0  else over(ceiling)\n\n"
            "input Short: Limited[n]\n"
            "    where n:\n"
            "        value < 3  else over(ceiling)\n\n"
            "event test(o: Limited, i: Short, k: int where value < 5 else over(ceiling)) by staff:\n"
            "    requires:\n"
            "        k > 0  else over(ceiling)\n"
        )
        self.assertEqual(self.reads(body), [("ceiling", [], self.at("k > 0  else"))])

    def test_a_refinement_of_a_field_reads_value_and_no_other_field(self):
        body = (
            "struct Capped:\n"
            "    ceiling: int\n"
            "    n: int where value < ceiling else bad\n"
            "    requires:\n"
            "        n < ceiling  else bad\n\n"
            "event test(o: Capped) by staff:\n"
            "    requires:\n"
            "        true  else bad\n"
        )
        # In the refinement, `ceiling` is the host value. In the rule, it is the field.
        self.assertEqual(self.reads(body), [("ceiling", [], self.at("n: int where"))])

    def test_a_qualified_read(self):
        body = (
            "event test(s: text) by staff:\n"
            "    requires:\n"
            "        not Host.secret(s)  else bad\n"
        )
        self.assertEqual(
            self.reads(body),
            [("secret", [("s", {"name": "s"})], self.at("Host.secret"))],
        )

    def test_the_runs_of_the_effects(self):
        body = (
            "event test(s: text, flag: bool, xs: list[text]) by staff:\n"
            "    requires:\n"
            '        s != ""  else bad\n'
            "    effects:\n"
            "        note(s)\n"
            '        note("fixed")\n'
            "        ping() when flag\n"
            "        all x in xs:\n"
            "            note(x)\n"
        )
        event = self.event(body)
        self.assertEqual(event.reads, ())
        self.assertEqual(
            [
                (
                    run.entry.name,
                    [(n, plain(v)) for n, v in run.arguments],
                    run.line,
                    run.conditional,
                )
                for run in event.runs
            ],
            [
                ("note", [("s", {"name": "s"})], self.at("note(s)"), False),
                ("note", [("s", "fixed")], self.at('note("fixed")'), False),
                ("ping", [], self.at("ping() when"), True),
                (
                    "note",
                    [("s", {"written": "note(x)", "line": self.at("note(x)")})],
                    self.at("note(x)"),
                    True,
                ),
            ],
        )
        self.assertEqual({run.entry.kind for run in event.runs}, {"action"})

    def test_an_event_that_checks_and_does_not_lower_gives_its_reads(self):
        # It reads a struct that a host function gives, with a list of records among
        # its fields, which the lowering does not take yet. The module reads the event's lines by
        # itself.
        body = (
            "event test(startup: int) by staff:\n"
            "    let st = vote_state(startup)\n"
            "    requires:\n"
            "        exists st  else bad\n"
            '        st.status == "open"  else bad\n'
        )
        event = self.event(body)
        assert event.stopped is not None
        message = (
            "vote_state gives VoteState, whose field history is a list of records, "
            "which does not lower yet"
        )
        self.assertEqual(
            (event.stopped.line, event.stopped.message), (self.at("let st"), message)
        )
        self.assertEqual(Path(event.stopped.file).name, "probe.vard")
        self.assertEqual(
            [
                (r.entry.name, [(n, plain(v)) for n, v in r.arguments], r.line)
                for r in event.reads
            ],
            [("vote_state", [("startup", {"name": "startup"})], self.at("let st"))],
        )
        entry = event.reads[0].entry
        assert entry.type is not None
        self.assertEqual(
            (entry.type.kind, entry.type.name, entry.type.optional),
            ("struct", "VoteState", True),
        )


class Lowering(unittest.TestCase):
    """The module finds an event's reads by its own walk. This holds the walk to the
    lowering: for each event of this folder's models whose admission lowers, the
    host values of the module's reads are those that the lowered program reads."""

    ROOT = Path(__file__).parent.parent
    MODELS = (
        "examples/shop/*.vard",
        "plugins/*/tests/example/*.vard",
        "tests/fixtures/crm/specs/*.vard",
        "tests/fixtures/terms/*.vard",
        "tests/scenarios/*.vard",
    )

    def test_the_reads_are_the_host_values_of_the_lowered_program(self):
        events = reading = 0
        for pattern in self.MODELS:
            for path in sorted(self.ROOT.glob(pattern)):
                for event in host.read(str(path)).events:
                    if event.stopped is not None:
                        continue
                    with self.subTest(file=path.name, event=event.name):
                        self.assertEqual(walked(event), lowered(str(path), event.name))
                    events += 1
                    reading += bool(event.reads)
        # The models hold events, and some of them read a host value.
        self.assertGreater(events, 200)
        self.assertGreater(reading, 50)


if __name__ == "__main__":
    unittest.main()
