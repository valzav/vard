"""The mark `variant` (docs/language-reference.md §7.2 and §8.1): a `bool` slot that
chooses a form of its element. An element states such a slot as `true` or `false`, so
that a reader of the source knows the form."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_application import ApplicationTest, edited

from vard import application

ROOT = Path(__file__).resolve().parent.parent
WEB_UI = ROOT / "plugins" / "webui" / "src" / "vard_webui" / "web_ui.vard"

CARDS = """\
describe Cards

host is_monday: bool

element card:
    title: text
    pinned: bool  variant
    starred: bool
    content: list[element]?  main

element chip:
    title: text
    pinned: bool  variant
"""

HOME = """\
describe Screens as Cards from "cards.vard"

card Home:
    title: "Home"
    pinned: true
    starred: true
    chip "new", pinned
"""

MARK = "only a slot whose type is written `bool` takes the mark"
WRITTEN = "slot pinned is a variant, so its value is written `true` or `false`"
WHEN = "slot pinned of card is a variant, so its line takes no `when`"


def screens(old: str = "", new: str = "", cards: str = CARDS) -> dict[str, str]:
    """The model with the Home card, and with new in place of old in it."""
    if old:
        assert HOME.count(old) == 1, old
    return edited(**{"cards.vard": cards, "screens.vard": HOME.replace(old, new)})


def cards(old: str, new: str) -> dict[str, str]:
    """The model with new in place of old in the description."""
    assert CARDS.count(old) == 1, old
    return screens(cards=CARDS.replace(old, new))


class TheMark(ApplicationTest):
    def test_a_bool_slot_takes_the_mark(self):
        self.assertClean(screens(), "screens.vard")

    def test_a_slot_of_another_type_does_not(self):
        for written in (
            "bool?",
            "partial bool",
            "text?",
            "condition?",
            "list[bool]?",
            "bool or text",
            "chip?",
        ):
            with self.subTest(type=written):
                self.assertProblem(
                    cards("    starred: bool\n", f"    starred: {written}  variant\n"),
                    f"slot starred is marked `variant`; {MARK}",
                    "cards.vard",
                )

    def test_a_name_of_the_type_bool_does_not(self):
        # The mark reads the type as written, as a flag after a comma does.
        self.assertProblem(
            cards(
                "element card:\n    title: text\n    pinned: bool  variant\n",
                "type Flag: bool\n\nelement card:\n    title: text\n"
                "    pinned: Flag  variant\n",
            ),
            f"slot pinned is marked `variant`; {MARK}",
            "cards.vard",
        )

    def test_a_specialization_adds_a_marked_bool_slot(self):
        own = (
            'describe Screens as Cards from "cards.vard"\n\n'
            "element card as Cards.card:\n    framed: SLOT\n\n"
            'card Home:\n    title: "Home"\n    framed: true\n'
        )
        files = edited(**{"cards.vard": CARDS})
        files["screens.vard"] = own.replace("SLOT", "bool  variant")
        self.assertClean(files, "screens.vard")
        files["screens.vard"] = own.replace(
            "framed: true", "framed: is_monday"
        ).replace("SLOT", "bool  variant")
        self.assertProblem(files, WRITTEN.replace("pinned", "framed"), "screens.vard")
        files["screens.vard"] = own.replace("SLOT", "bool?  variant")
        self.assertProblem(
            files, f"slot framed is marked `variant`; {MARK}", "screens.vard"
        )

    def test_a_specialization_cannot_mark_a_slot_of_its_base(self):
        own = (
            'describe Screens as Cards from "cards.vard"\n\n'
            "element card as Cards.card:\n    starred: bool  variant\n"
        )
        self.assertProblem(
            edited(**{"cards.vard": CARDS, "screens.vard": own}),
            "Cards.card declares starred; a specialization only adds",
            "screens.vard",
        )

    def test_the_word_stays_a_name(self):
        # `variant` is a word only after a slot's type, so it reserves nothing: a file
        # that names a field, a slot, or an element with it reads as before.
        model = (
            "entity Shirt:\n    id: int  identity\n    variant: text\n\n"
            "state shirts: set[Shirt]\n"
        )
        self.assertClean(edited(model=model, actions=""), "model.vard")
        named = (
            "describe Cards\n\nelement variant:\n    variant: bool  variant\n"
            "    title: text\n    content: list[element]?  main\n\n"
            'variant Home "a":\n    variant: true\n    variant "b", variant\n'
        )
        self.assertClean(edited(**{"cards.vard": named}), "cards.vard")


class TheValue(ApplicationTest):
    def test_true_and_false_are_written(self):
        for old, new in (
            ("    pinned: true\n", "    pinned: false\n"),
            ("    pinned: true\n", "    pinned: (true)\n"),
            ("    pinned: true\n", ""),
            ('chip "new", pinned\n', 'chip "new", pinned true\n'),
            ('chip "new", pinned\n', 'chip "new", pinned false\n'),
            ('chip "new", pinned\n', 'chip "new", pinned(false)\n'),
            ('chip "new", pinned\n', 'chip "new"\n'),
        ):
            with self.subTest(new=new):
                self.assertClean(screens(old, new), "screens.vard")

    def test_a_computed_value_is_reported(self):
        for old, new in (
            ("    pinned: true\n", "    pinned: is_monday\n"),
            ("    pinned: true\n", "    pinned: not true\n"),
            ("    pinned: true\n", "    pinned: true and true\n"),
            ("    pinned: true\n", "    pinned: if is_monday then true else false\n"),
            ('chip "new", pinned\n', 'chip "new", pinned is_monday\n'),
            ('chip "new", pinned\n', 'chip "new", pinned(is_monday)\n'),
        ):
            with self.subTest(new=new):
                self.assertProblem(screens(old, new), WRITTEN, "screens.vard")

    def test_a_value_named_by_let_is_reported(self):
        self.assertProblem(
            screens(
                '    title: "Home"\n    pinned: true\n',
                '    let on = true\n    title: "Home"\n    pinned: on\n',
            ),
            WRITTEN,
            "screens.vard",
        )

    def test_a_quoted_title_is_no_value_of_a_marked_slot(self):
        # A quoted text after the kind sets the slot `title`.
        own = (
            "describe Cards\n\nelement card:\n    title: bool  variant\n\n"
            'card Home "Hello":\n    > A card.\n'
        )
        self.assertProblem(
            edited(**{"cards.vard": own}),
            WRITTEN.replace("pinned", "title"),
            "cards.vard",
        )
        stated = own.replace(
            'card Home "Hello":\n    > A card.', "card Home:\n    title: true"
        )
        self.assertClean(edited(**{"cards.vard": stated}), "cards.vard")

    def test_a_line_under_when_is_reported(self):
        for new in (
            "    pinned: true when is_monday\n",
            "    pinned when is_monday: true\n",
        ):
            with self.subTest(new=new):
                self.assertProblem(
                    screens("    pinned: true\n", new), WHEN, "screens.vard"
                )

    def test_an_element_under_when_states_its_slot(self):
        # `when` at the end of the chip's line keeps the chip, not its slot.
        self.assertClean(
            screens('chip "new", pinned\n', 'chip "new", pinned when is_monday\n'),
            "screens.vard",
        )

    def test_a_bool_slot_without_the_mark_takes_any_value(self):
        for new in (
            "    starred: is_monday\n",
            "    starred: true when is_monday\n",
            "    starred: if is_monday then true else false\n",
        ):
            with self.subTest(new=new):
                self.assertClean(screens("    starred: true\n", new), "screens.vard")


class WebUI(unittest.TestCase):
    def test_webui_marks_the_slots_that_choose_a_form(self):
        (describe,) = application.load(str(WEB_UI)).files[str(WEB_UI)].describes
        flags = {
            (element.name, slot.name): slot.variant
            for element in describe.elements
            for slot in element.slots
            if slot.type.name == "bool" and not slot.exposed
        }
        self.assertEqual(
            flags,
            {
                ("form", "dialog"): True,
                ("field", "checkboxes"): True,
                ("field", "switch"): True,
                ("field", "select"): True,
                ("field", "url"): True,
                ("field", "badge"): True,
                ("section", "collapsed"): False,
                ("field", "fixed_on_edit"): False,
                ("field", "start_empty"): False,
                ("fields", "start_empty"): False,
            },
        )


if __name__ == "__main__":
    unittest.main()
