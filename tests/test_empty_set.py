"""The empty set `{}` (docs/language-reference.md §5). tests/scenarios/empty_set.vard states
the cases that hold; these tests break each kind of case and see its line fail."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_model_scenarios import Case, failed_lines

from vard.check import check
from vard.parse import parse_text

SUITE = Path(__file__).parent / "scenarios" / "empty_set.vard"


def suite(*changes: tuple[str, str]) -> dict[str, str]:
    text = SUITE.read_text()
    for old, new in changes:
        assert text.count(old) >= 1, old
        text = text.replace(old, new, 1)
    return {"empty_set.vard": text}


class Scenarios(Case):
    def fails(self, *changes: tuple[str, str]) -> list[str]:
        code, out = self.scenarios(suite(*changes), "empty_set.vard")
        self.assertEqual(code, 1, out)
        return failed_lines(out)

    def test_the_suite_passes(self):
        code, out = self.scenarios(suite(), "empty_set.vard")
        self.assertEqual(code, 0, out)

    def test_a_rule_that_does_not_empty_the_state_fails_its_line(self):
        self.assertEqual(
            self.fails(("after.items == {}", "after.items == before.items")),
            ["then after.items == {}"],
        )

    def test_a_rule_that_empties_the_state_fails_another_line(self):
        self.assertEqual(
            self.fails(("after.items == before.items + {}", "after.items == {}")),
            ["then after.items == {ada}"],
        )

    def test_a_line_that_states_the_empty_set_of_a_filled_state_fails(self):
        self.assertEqual(
            self.fails(
                (
                    "when keep() by staff\n    then after.items == {ada}\n    never after.items == {}\n",
                    "when keep() by staff\n    then after.items == {}\n",
                )
            ),
            ["then after.items == {}"],
        )

    def test_a_host_value_that_holds_a_record_fails_the_empty_line(self):
        self.assertEqual(
            self.fails(("given seed == {}", "given seed == {tagged}")),
            ["then after.items == {}"],
        )

    def test_a_written_empty_set_field_differs_from_a_filled_one(self):
        self.assertEqual(
            self.fails(('kind: "a", tags: {})}', 'kind: "a", tags: {"x"})}')),
            ["then after.items == {ada}"],
        )

    def test_a_filled_set_field_is_not_equal_to_the_empty_set(self):
        self.assertEqual(
            self.fails(("before.items[id].tags == {}", "before.items[id].tags != {}")),
            ["then after.items == {ada, tagged}"],
        )

    def test_nothing_is_in_the_empty_set(self):
        self.assertIn(
            "then after.items == {ada}",
            self.fails(("x not in {}", "x in {}")),
        )

    def test_an_effect_with_an_empty_set_states_it(self):
        self.assertEqual(
            self.fails(("effects notify({})", "effects none")),
            ["effects none"],
        )


class Checks(Case):
    def test_the_place_decides_the_type(self):
        for place, message in (
            ("x == {}", "cannot compare"),
            ("before.items == []", "cannot compare"),
        ):
            with self.subTest(place):
                source = suite(
                    (
                        "x not in {}  else always_holds",
                        f"{place}  else always_holds",
                    )
                )
                code, problems = self.problems(source, "empty_set.vard")
                self.assertEqual(code, 1)
                self.assertIn(message, " ".join(problems))

    def test_a_list_field_takes_no_empty_set(self):
        code, problems = self.problems(
            suite(("tags: set[text] = {}", "tags: list[text] = {}")), "empty_set.vard"
        )
        self.assertEqual(code, 1)
        self.assertIn("list[text]", " ".join(problems))

    def test_a_contract_takes_no_set(self):
        text = (
            "```contract\ncontract c\n    actors: a\n    default deny: no\n"
            "    missing citation: no\n\ncodes:\n    no  blocked\n\n"
            "entity Thing:\n    size: int\n\nevents:\n    go(Thing)\n\n"
            "event go(t) by a:\n    requires:\n        t.size in {} else no\n```\n"
        )
        messages = [d.message for d in check(parse_text(text, "c.md")).diagnostics]
        self.assertIn("a set belongs to application models, not contracts", messages)


if __name__ == "__main__":
    unittest.main()
