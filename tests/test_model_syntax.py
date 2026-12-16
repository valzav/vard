"""Model syntax (core review of 2026-11-08: decisions 2.3, 2.7, 2.13, and 2.14): the
items of a `with` stand in parentheses, a host value without parameters takes none, a
group declares its fields in place, and a text's length bound is written `text(N)`."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import application
from vard import model as m
from vard.parse import WITH_ITEMS, CompileError, parse_model_file

HEAD = """\
describe Probe

entity Item:
    id: int identity
    n: int
    tag: text

let a = Item(id: 1, n: 1, tag: "a")
let b = Item(id: 2, n: 2, tag: "b")
"""

EVENT = """\
codes:
    missing  blocked

contract probe
    actors: staff
    default deny: missing
    events: retag

state items: set[Item]

event retag(id: int) by staff:
    requires:
        exists before.items[id]  else missing
        before.items[id] with (tag: "x") != before.items[id]  else missing
    ensures:
        after.items[id] == before.items[id] with (tag: "x")
"""


def parsed(text: str) -> m.SourceFile:
    return parse_model_file("probe.vard", text=HEAD + text)


def defined(text: str) -> dict[str, object]:
    return {d.name: d.expr for d in parsed(text).defines}


def refusal(text: str) -> str:
    """The message of the parse error of HEAD followed by text."""
    with unittest.TestCase().assertRaises(CompileError) as raised:
        parsed(text)
    return raised.exception.message


def problems(text: str) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "probe.vard")
        path.write_text(model_file(HEAD + text))
        return [d.message for d in application.check(application.load(str(path)))]


class WithItems(unittest.TestCase):
    def test_the_items_of_a_with_stand_in_parentheses(self):
        for value in ("a with n: 5", 'a with n: 5, tag: "x"', "a with b"):
            with self.subTest(value=value):
                self.assertEqual(refusal(f"let c = {value}\n"), WITH_ITEMS)

    def test_a_line_that_ends_with_with_does_not_continue(self):
        self.assertEqual(refusal("let c = a with\n    (n: 5)\n"), WITH_ITEMS)
        # A `with` that spans lines opens its parenthesis on its own line.
        self.assertIsInstance(defined("let c = a with (\n    n: 5)\n")["c"], m.With)

    def test_a_field_named_with_gets_no_hint_about_with(self):
        source = "struct R:\n    with: int\n\nlet f(r: R) = r.with +\n"
        self.assertNotEqual(refusal(source), WITH_ITEMS)

    def test_a_comparison_after_the_items_compares_two_records(self):
        found = defined('let same = a with (tag: "x") == b\n')["same"]
        assert isinstance(found, m.Compare)
        self.assertIsInstance(found.left, m.With)
        self.assertEqual(problems(EVENT), [])

    def test_brackets_hold_each_with_as_one_item(self):
        found = defined(
            'let two = {a with (n: 5), b}\nlet one = [a with (n: 5, tag: "x")]\n'
        )
        self.assertEqual([len(found[n].items) for n in ("two", "one")], [2, 1])  # type: ignore[attr-defined]

    def test_a_default_with_items_takes_a_label(self):
        source = parsed('struct Pair:\n    x: Item = a with (n: 5), label "X"\n')
        (field,) = source.shapes[-1].fields
        self.assertIsInstance(field.default, m.With)
        self.assertEqual(field.label, "X")


class HostValues(unittest.TestCase):
    def test_a_host_value_without_parameters_takes_no_parentheses(self):
        self.assertEqual(
            refusal("describe Server:\n    host now(): text\n"),
            "a host value without parameters takes no parentheses: "
            "write `host NAME: type`",
        )

    def test_a_host_value_and_a_host_function(self):
        source = parsed(
            "describe Server:\n    host now: text\n    host twice(n: int): int\n"
        )
        hosts = {h.name: h.params for h in source.describes[-1].hosts}
        self.assertIsNone(hosts["now"])
        self.assertEqual([name for name, _ in hosts["twice"] or ()], ["n"])


class Groups(unittest.TestCase):
    def test_a_group_declares_its_fields_in_place(self):
        source = parsed(
            "entity Pair:\n    id: int identity\n    group g:\n        x: int\n"
        )
        (group,) = source.shapes[-1].groups
        self.assertEqual([name for name, _ in group.members], ["x"])
        refusal("entity Pair:\n    id: int identity\n    x: int\n    group g: x\n")


class TextBounds(unittest.TestCase):
    def test_a_text_bounds_its_length_in_parentheses(self):
        source = parsed(
            "type Sku: text(32)\n\nstruct Pair:\n    name: text(255)?\n    sku: Sku\n"
        )
        self.assertEqual(source.aliases[-1].max_length, 32)
        name, _ = source.shapes[-1].fields
        self.assertEqual((name.type.name, name.type.optional), ("text", True))
        self.assertEqual(name.max_length, 255)
        self.assertEqual(problems("type Sku: text(32)\n"), [])

    def test_only_text_takes_a_length(self):
        for written in ("int(4)", "Item(4)"):
            with self.subTest(written=written):
                self.assertEqual(
                    refusal(f"struct Pair:\n    x: {written}\n"),
                    "only text takes a length, as `text(4)`",
                )

    def test_max_no_longer_bounds_a_text(self):
        refusal("struct Pair:\n    name: text max 255\n")


if __name__ == "__main__":
    unittest.main()
