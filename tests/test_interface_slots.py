"""Interface slots (core review of 2026-11-08: decisions 1.6 and 3.3): a slot that is
neither `T?` nor `bool` must be set, `missing` is no slot name, and `parameter` is no
slot type."""

from __future__ import annotations

import unittest

from test_application import ApplicationTest, edited

from vard import application

CARDS = """\
describe Cards:
    element card:
        title: text
        body: list[text]
        note: text?
        tags: list[text]?
        pinned: bool
        content: list[element]  main
    element chip:
        label: text?
"""

HOME = """\
describe Screens as Cards from "cards.vard"

card Home:
    title: "Home"
    body: ["Welcome"]
    chip
"""


def screens(old: str = "", new: str = "", cards: str = CARDS) -> dict[str, str]:
    """The model with the Home card, and with new in place of old in it."""
    if old:
        assert HOME.count(old) == 1, old
    return edited(**{"cards.vard": cards, "screens.vard": HOME.replace(old, new)})


UNSET_TITLE = (
    "card leaves slot title unset; only a slot of type T? or bool may stay unset"
)


class RequiredSlots(ApplicationTest):
    def test_a_card_that_sets_its_plain_slots_is_clean(self):
        self.assertClean(screens(), "screens.vard")

    def test_an_unset_plain_slot_is_reported(self):
        for old, new, fragment in (
            ('    title: "Home"\n', "", UNSET_TITLE),
            ('    body: ["Welcome"]\n', "", "card leaves slot body unset"),
            (
                '    title: "Home"\n    body: ["Welcome"]\n',
                "",
                "card leaves slots title, body unset",
            ),
            ("    chip\n", "", "card leaves slot content unset"),
        ):
            with self.subTest(old=old):
                self.assertProblem(screens(old, new), fragment, "screens.vard")

    def test_an_empty_list_sets_its_slot(self):
        self.assertClean(screens("    chip\n", "    content: []\n"), "screens.vard")

    def test_a_slot_line_with_only_instructions_needs_a_value(self):
        for old, new, slot in (
            (
                '    title: "Home"\n',
                "    title:\n        > The card's name.\n",
                "title",
            ),
            ("    chip\n", "    content:\n        > The chips.\n", "content"),
        ):
            with self.subTest(slot=slot):
                self.assertProblem(
                    screens(old, new),
                    f"slot {slot} of card needs a value",
                    "screens.vard",
                )

    def test_a_bool_alias_may_stay_unset(self):
        source = (
            "describe Probe\ntype Flag: bool\nelement card:\n    setting: Flag\n"
            "card Home:\n    > Not set.\n"
        )
        model = application.load("/nonexistent/probe.vard", text=source)
        self.assertEqual([d.message for d in application.check(model)], [])

    def test_a_nested_element_sets_its_own_slots(self):
        self.assertProblem(
            screens("    chip\n", "    card\n"),
            "card leaves slots title, body, content unset",
            "screens.vard",
        )


class SlotNames(ApplicationTest):
    def test_missing_is_no_slot_name(self):
        cards = CARDS.replace("        note: text?\n", "        missing: text?\n")
        self.assertProblem(
            screens(cards=cards),
            "slot missing takes a word that starts an expression",
            "cards.vard",
        )

    def test_parameter_is_no_slot_type(self):
        cards = CARDS.replace(
            "        tags: list[text]?\n", "        query: list[parameter]?\n"
        )
        self.assertProblem(
            screens(cards=cards), "undeclared type parameter", "cards.vard"
        )


if __name__ == "__main__":
    unittest.main()
