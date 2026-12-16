"""The parameters of `let` (core review of 2026-11-08, shared-core track, step 6): one
grammar rule states a top-level `let` in a contract and in an application model. A
contract's parameter names its type; a model's parameter takes any type of a model;
a label and `>` lines belong to a model (docs/language-reference.md §2.6 and §4.10)."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_application import ApplicationTest, diagnostics, edited

from vard import model as m
from vard.check import check
from vard.parse import CompileError, parse_text

DOMAIN = (
    "a parameter of a contract's `let` names its type: declare the domain with "
    "`type NAME: ...` and name it"
)
# The fence opens on line 3, so the source's first line is line 4, and the `let` that
# the tests write stands on line 23.
SOURCE = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

entity Feature:
    note: text

events:
    ready(Feature)

type Sha: sha
type Stage: "draft" | "final"
type Tags: list[text]
type Target: Feature

"""
LINE = 23


def contract_of(written: str) -> m.Contract:
    return parse_text(f"# Probe\n\n```contract\n{SOURCE}{written}```\n", "probe.md")


def error_of(written: str) -> tuple[int, str]:
    try:
        contract_of(written)
    except CompileError as e:
        return e.line, e.message
    raise AssertionError("no compile error")


def problems(written: str) -> list[tuple[int, str]]:
    return [(d.line, d.message) for d in check(contract_of(written)).diagnostics]


class ContractParameters(unittest.TestCase):
    def test_a_parameter_names_its_type(self):
        written = (
            "let f(x: Feature, t: Target, n: int, w: sha, h: Sha, s: Stage) = true\n"
        )
        self.assertEqual(
            contract_of(written).defines["f"].params,
            (
                ("x", "Feature"),
                ("t", "Target"),
                ("n", "int"),
                ("w", "sha"),
                ("h", "sha"),
                ("s", "text"),
            ),
        )
        self.assertEqual(problems(written), [])

    def test_a_contract_reports_a_parameter_that_is_not_a_name(self):
        models = "belongs to application models, not contracts"
        for param, message in (
            ("list[text]", f"a list parameter {models}"),
            ("Tags", f"a list parameter {models}"),
            ("Feature?", f"a parameter that may be missing {models}"),
            ("sha?", f"a parameter that may be missing {models}"),
            ('"draft" | "final"', DOMAIN),
            ("decimal(15, 2)", f"`decimal(15, 2)` {models}"),
        ):
            with self.subTest(param):
                self.assertEqual(
                    error_of(f"let f(x: {param}) = true\n"), (LINE, message)
                )

    def test_a_contract_reports_a_label_and_instructions(self):
        label = "a `let`'s label belongs to application models, not contracts"
        notes = "`>` lines belong to application models, not contracts"
        for written, expected in (
            ('let f(x: Feature), label "F" = true\n', (LINE, label)),
            ('let g, label "G" = true\n', (LINE, label)),
            ('let:\n    g, label "G" = true\n', (LINE + 1, label)),
            ("let f(x: Feature) = true\n    > Explain it.\n", (LINE, notes)),
            ("let:\n    g = true\n        > Explain it.\n", (LINE + 1, notes)),
        ):
            with self.subTest(written):
                self.assertEqual(error_of(written), expected)

    def test_a_contract_reports_a_parameter_type_that_names_no_declaration(self):
        for param, message in (
            ("Missing", "let f(x): type Missing is not declared"),
            ("date", "`date` belongs to application models, not contracts"),
        ):
            with self.subTest(param):
                self.assertEqual(
                    problems(f"let f(x: {param}) = true\n"), [(LINE, message)]
                )

    def test_a_contract_may_declare_a_name_of_a_model_scalar(self):
        written = "entity date:\n    at: int\n\nlet f(x: date) = true\n"
        self.assertEqual(problems(written), [])


class ModelParameters(ApplicationTest):
    def test_a_model_parameter_takes_a_model_type(self):
        files = edited()
        files["model.vard"] += (
            "\nlet priced(fee: Money?, kinds: list[Status], o: Order), "
            'label "Priced" = o.id > 0\n'
            "    > Explain it.\n"
        )
        self.assertClean(files)

    def test_a_model_reports_a_contract_type_in_a_parameter(self):
        contracts = "belongs to contracts, not application models"
        for param, message in (
            ("sha", f"`sha` {contracts}; a model writes `text`"),
            (
                '"a" | "b"',
                f'a domain such as `"a" | "b"` {contracts}; a model declares an `enum`',
            ),
        ):
            with self.subTest(param):
                files = edited()
                files["model.vard"] += f"\nlet f(x: {param}) = true\n"
                line = files["model.vard"].count("\n")
                found = [
                    (Path(d.file).name, d.line, d.message) for d in diagnostics(files)
                ]
                self.assertEqual(found, [("model.vard", line, message)])


if __name__ == "__main__":
    unittest.main()
