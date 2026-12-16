"""A host function that returns a set of records (docs/language-reference.md §4.13).
tests/scenarios/host_function_records.vard states the cases that hold; these tests break
each kind of case and see its line fail."""

from __future__ import annotations

import tempfile
import typing
import unittest
from pathlib import Path

from test_model_scenarios import Case, failed_lines

from vard import application, asked, prepared
from vard import model as m
from vard.prepared import Prepared
from vard.schema import Schema

SUITE = Path(__file__).parent / "scenarios" / "host_function_records.vard"


def suite(*changes: tuple[str, str]) -> dict[str, str]:
    text = SUITE.read_text()
    for old, new in changes:
        assert text.count(old) >= 1, old
        text = text.replace(old, new, 1)
    return {"records.vard": text}


class Scenarios(Case):
    def fails(self, *changes: tuple[str, str]) -> list[str]:
        code, out = self.scenarios(suite(*changes), "records.vard")
        self.assertEqual(code, 1, out)
        self.out = out
        return failed_lines(out)

    def test_the_suite_passes(self):
        code, out = self.scenarios(suite(), "records.vard")
        self.assertEqual(code, 0, out)

    def test_a_broken_rule_fails_the_then_line(self):
        failed = self.fails(
            (
                "after.customers == csv_customers(file)",
                "after.customers == before.customers",
            )
        )
        self.assertIn("then after.customers == {alan}", failed)

    def test_a_wrong_then_line_fails(self):
        self.assertEqual(
            self.fails(
                (
                    "then after.customers == {alan}\n    never after.customers == {ada, grace}\n",
                    "then after.customers == {ada}\n",
                )
            ),
            ["then after.customers == {ada}"],
        )

    def test_a_filled_row_fails_the_empty_then_line(self):
        self.assertEqual(
            self.fails(
                (
                    'given csv_customers("empty.csv") == {}',
                    'given csv_customers("empty.csv") == {alan}',
                )
            ),
            ["then after.customers == {}"],
        )

    def test_the_other_file_is_not_read(self):
        failed = self.fails(
            (
                'given csv_customers("ada.csv") == {ada, grace}\n    given csv_customers("alan.csv") == {alan}',
                'given csv_customers("ada.csv") == {alan}\n    given csv_customers("alan.csv") == {ada, grace}',
            )
        )
        self.assertIn("then after.customers == {alan}", failed)

    def test_a_row_for_another_argument_is_an_evaluation_error(self):
        failed = self.fails(
            (
                'given csv_customers("alan.csv") == {alan}\n    when',
                'given csv_customers("other.csv") == {alan}\n    when',
            )
        )
        self.assertIn("then after.customers == {alan}", failed)
        self.assertIn("error at", self.out)

    def test_a_host_function_read_without_a_row_fails_the_line(self):
        failed = self.fails(
            (
                '    given csv_customers("alan.csv") == {alan}\n    when import_customers',
                "    when import_customers",
            )
        )
        self.assertIn("then after.customers == {alan}", failed)
        self.assertIn("csv_customers is required", self.out)

    def test_a_closed_parameter_needs_every_row(self):
        failed = self.fails(('    given by_kind("company") == {grace}\n', ""))
        self.assertIn("then after.customers == {ada}", failed)
        self.assertIn("gives no value", self.out)

    def test_a_requirement_refuses_on_the_records_of_a_call(self):
        failed = self.fails(
            ("count(csv_customers(file)) <= 1", "count(csv_customers(file)) <= 2")
        )
        self.assertEqual(
            failed, ['refused too_many if csv_customers("a.csv") == {ada, grace}']
        )


class Arguments(unittest.TestCase):
    def prepare(self, event: str) -> None:
        source = SUITE.read_text().split('scenario "')[0] + event
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(
                source.replace(
                    "events: import_customers,", "events: probe, import_customers,"
                )
            )
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), "probe", transition=True)

    def test_an_argument_may_be_any_value(self):
        # The evaluator reads the arguments of each call where the line reads it, so a variable of a quantifier, an optional parameter, and a call give one.
        fragments = {
            "loop variable": "not some(c in before.customers where count(csv_customers(c.name)) > 1)",
            "`if` over a loop variable": (
                "not some(c in before.customers where "
                "count(csv_customers(if true then c.name else c.name)) > 1)"
            ),
            "optional parameter": "exists file and csv_customers(file) == {}",
            "call": 'csv_customers(csv_name("a")) == {}',
            "`let` of a call": "csv_customers(named) == {}",
        }
        for name, condition in fragments.items():
            with self.subTest(name):
                self.prepare(
                    "describe More:\n    host csv_name(file: text): text\n\n"
                    "event probe(file: text?) by user:\n"
                    '    let named = csv_name("a")\n'
                    f"    requires:\n        {condition}  else invalid_csv\n"
                )


class Words(unittest.TestCase):
    def test_every_expression_has_words(self):
        self.assertEqual(
            [
                kind.__name__
                for kind in typing.get_args(m.Expr)
                if kind not in prepared.EXPRESSION_WORDS
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
