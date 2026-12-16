"""Interface attempts and names (core review of 2026-11-08: decisions 1.4, 2.5, and
3.5): a name of the model that equals a field of the subject is an error where it
stands bare inside the element; `actor may EVENT` judges the actor alone,
`EVENT(arguments) admitted` the whole attempt, and `EVENT(arguments) contributes CODE`
a code that the attempt contributes; `sends` names one event, never `A then B`."""

from __future__ import annotations

import unittest

from test_application import KIT, MODEL, ApplicationTest, edited

SCREENS = """\
describe Screens as Kit from "kit.vard"

table OrdersTable:
    rows: orders
    columns:
        status
        total

form EditOrder(id: int):
    input: OrderPatch
    enabled: actor may update_order and update_order(id, draft) admitted
    field status:
        disabled: update_order(id, OrderPatch(status: "closed")) contributes missing
    field total
    sends: update_order(id, draft)
    on success: notify "Saved"
"""


def screens(*pairs: tuple[str, str], model: str = MODEL) -> dict[str, str]:
    """The model with SCREENS, and with each new in place of its old in it."""
    text = SCREENS
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return edited(model=model, **{"kit.vard": KIT, "screens.vard": text})


TOP = 'describe Screens as Kit from "kit.vard"\n'


class ModelNamesAndFields(ApplicationTest):
    def test_the_screens_are_clean(self):
        self.assertClean(screens(), "screens.vard")

    def test_a_name_of_the_model_that_equals_a_field_is_an_error(self):
        for added, what in (
            ("let total = 3\n", "a top-level `let`"),
            ("describe Clock:\n    host status: Status\n", "a host value"),
            ("state total: int\n", "a state"),
        ):
            with self.subTest(added=added):
                files = screens((TOP, f"{TOP}\n{added}"))
                name = "total" if "total" in added else "status"
                self.assertProblem(
                    files,
                    f"`{name}` names {what} and a field of Order",
                    "screens.vard",
                )

    def test_an_imported_name_that_equals_a_field_is_an_error(self):
        files = screens(
            ("        total\n", "        note\n"), model=MODEL + 'let note = "x"\n'
        )
        self.assertProblem(
            files, "`note` names a top-level `let` and a field of Order", "screens.vard"
        )

    def test_an_imported_description_that_equals_a_field_is_an_error(self):
        # An imported description names only a namespace, which a bare name and the
        # head of a path also read.
        ui = (
            'from "data.vard" import Data\n'
            "describe Probe\n"
            "struct Item:\n    Data: int\n"
            "element field:\n    of: value main\n"
            "element table:\n    rows: collection subject\n"
            "    columns: list[field] main\n    exposes row: item of rows\n"
            "table Home(xs: list[Item]):\n    rows: xs\n    columns: [COLUMN]\n"
        )
        problem = (
            "`Data` names a description and a field of Item; write the field as a "
            "path, as row.Data, or rename one of the two"
        )
        for column, fragment in (
            ("Data", problem),
            ("Data.n", problem),
            ("row.Data", None),
        ):
            with self.subTest(column=column):
                files = {
                    "data.vard": "describe Data\nlet n = 1\n",
                    "ui.vard": ui.replace("COLUMN", column),
                }
                if fragment is None:
                    self.assertClean(files, "ui.vard")
                else:
                    self.assertProblem(files, fragment, "ui.vard")

    def test_a_path_names_the_field(self):
        files = screens(
            (TOP, f"{TOP}\nlet total = 3\n"),
            ("        total\n", "        row.total\n"),
            ("    field total\n", "    field draft.total\n"),
        )
        self.assertClean(files, "screens.vard")
        self.assertProblem(
            screens((TOP, f"{TOP}\nlet total = 3\n")),
            "`total` names a top-level `let` and a field of Order; write the field as "
            "a path, as row.total, or rename one of the two",
            "screens.vard",
        )

    def test_an_element_s_own_name_comes_before_a_field(self):
        files = screens(("table OrdersTable:", "table OrdersTable(total: int):"))
        self.assertClean(files, "screens.vard")


class Cases(ApplicationTest):
    def assertCases(self, cases):
        for old, new, fragment in cases:
            with self.subTest(new=new):
                self.assertProblem(screens((old, new)), fragment, "screens.vard")


class Attempts(Cases):
    def test_may_judges_the_actor_alone(self):
        self.assertCases(
            [
                (
                    "actor may update_order and",
                    "actor may update_order(id, draft) and",
                    (
                        "`actor may update_order` judges the actor alone; "
                        "write `update_order(arguments) admitted` to judge the attempt"
                    ),
                ),
                (
                    "actor may update_order and",
                    "id may update_order and",
                    "only `actor` stands before `may`",
                ),
                (
                    "actor may update_order and",
                    "actor may updat_order and",
                    "updat_order is not an event",
                ),
            ]
        )

    def test_admitted_judges_an_attempt(self):
        self.assertCases(
            [
                (
                    "update_order(id, draft) admitted",
                    "updat_order(id, draft) admitted",
                    "updat_order is not an event",
                ),
                (
                    "update_order(id, draft) admitted",
                    "update_order(draft, id) admitted",
                    "parameter id of update_order is number, not input OrderPatch",
                ),
            ]
        )

    def test_contributes_names_a_code_the_event_can_report(self):
        self.assertCases(
            [
                (
                    "contributes missing",
                    "contributes interns",
                    "update_order cannot report interns",
                ),
                ("contributes missing", "contributes gone", "undeclared code gone"),
                (
                    # The grammar takes only a call before `contributes`, so the name
                    # is a value and `contributes negative` two more words.
                    'update_order(id, OrderPatch(status: "closed")) contributes missing',
                    "update_order contributes negative",
                    "slot disabled takes one value; a word follows it",
                ),
            ]
        )

    def test_refused_names_no_attempt(self):
        # `refused` is no longer a keyword here, so it reads as a name.
        self.assertCases(
            [
                (
                    "contributes missing",
                    "refused negative",
                    "slot disabled takes one value; a word follows it",
                ),
                (
                    'update_order(id, OrderPatch(status: "closed")) contributes missing',
                    "refused negative",
                    "`refused` is not in scope or a field of Order",
                ),
            ]
        )


class OneEvent(Cases):
    def test_sends_names_one_event(self):
        self.assertCases(
            [
                (
                    "sends: update_order(id, draft)",
                    "sends: update_order(id, draft) then create_order(3)",
                    "slot sends takes one event; a word follows it",
                ),
                (
                    "sends: update_order(id, draft)",
                    "sends: update_order(id, draft)\n        then create_order(3)",
                    "indented deeper than line",
                ),
            ]
        )


if __name__ == "__main__":
    unittest.main()
