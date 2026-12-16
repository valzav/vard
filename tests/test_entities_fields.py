"""Entities and fields (core review of 2026-11-08, shared-core track, step 4): one
grammar rule states an entity and one a field, in a contract and in an application
model. `entity NAME:` with fields, a field's `NAME: TYPE`, and `live` are the shared
core; a field's `identity`, default, refinement, label, and `>` lines, and an entity's
`>` lines and groups, belong to a model; an entity without fields belongs to a contract
(docs/language-reference.md §2.3 and §4.6)."""

from __future__ import annotations

import unittest

from test_application import MODEL, ApplicationTest, diagnostics, edited
from test_digit_limits import INTEGER, TOO_LONG, digit_limit

from vard import model as m
from vard.check import check
from vard.parse import CompileError, parse_text

# The fence opens on line 3, so a source's first line is line 15.
HEADER = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

events:
    ready(Feature)

"""

FEATURE = "entity Feature:\n    note: text\n\n"

# A field on line 16 of an entity, and on line 19 of a record and of a singleton.
CARRIERS = {
    "entity": ("entity Feature:\n    {}\n", 16),
    "record": (FEATURE + "record Note by spec about Feature:\n    {}\n", 19),
    "one": (FEATURE + "one setting:\n    {}\n", 19),
}


def contract_of(source: str) -> m.Contract:
    return parse_text(f"# Probe\n\n```contract\n{HEADER}{source}```\n", "probe.md")


def error_of(source: str) -> tuple[int, str]:
    try:
        contract_of(source)
    except CompileError as e:
        return e.line, e.message
    raise AssertionError("no compile error")


class ContractShapes(unittest.TestCase):
    def test_a_contract_reads_the_shared_core(self):
        contract = contract_of(
            "entity Feature:\n    head: sha  live\n    seen: sha?\n\nentity Ticket\n"
        )
        feature = contract.kinds["Feature"].fields
        self.assertEqual(feature["head"], m.Field("head", m.Type("sha"), 16, live=True))
        self.assertFalse(feature["seen"].live)
        self.assertEqual(contract.kinds["Ticket"].fields, {})
        self.assertEqual([d.message for d in check(contract).diagnostics], [])

    def test_a_contract_reports_the_parts_of_a_model_field(self):
        for field, part in (
            ("id: int identity", "a field's `identity` belongs"),
            ('tag: text = "new"', "a field's default belongs"),
            (
                "count: int where value > 0  else blocked",
                "a field's refinement belongs",
            ),
            ('tag: text, label "Tag"', "a field's label belongs"),
            ("tag: text\n        > A tag.", "`>` lines belong"),
        ):
            for carrier, (source, line) in CARRIERS.items():
                with self.subTest(field=field, carrier=carrier):
                    self.assertEqual(
                        error_of(source.format(field)),
                        (line, f"{part} to application models, not contracts"),
                    )

    def test_a_contract_reports_the_notes_and_groups_of_a_model_entity(self):
        notes = "`>` lines belong to application models, not contracts"
        group = "a group of fields belongs to application models, not contracts"
        for carrier, (source, line) in CARRIERS.items():
            with self.subTest(carrier=carrier):
                self.assertEqual(
                    error_of(source.format("> A note.\n    note: text")), (line, notes)
                )
                self.assertEqual(
                    error_of(source.format("group g:\n        note: text")),
                    (line, group),
                )

    def test_a_body_of_only_instructions_is_reported(self):
        notes = "`>` lines belong to application models, not contracts"
        group = "a group of fields belongs to application models, not contracts"
        for carrier, (source, line) in CARRIERS.items():
            with self.subTest(carrier=carrier):
                self.assertEqual(
                    error_of(source.format("> A note.\n    > Another.")), (line, notes)
                )
                self.assertEqual(
                    error_of(source.format("group g:\n        > A note.")),
                    (line, group),
                )

    def test_a_field_may_be_named_group(self):
        for carrier, (source, line) in CARRIERS.items():
            with self.subTest(carrier=carrier):
                contract = contract_of(source.format("group: text"))
                kind = next(k for k in contract.kinds.values() if k.line == line - 1)
                self.assertEqual(kind.fields["group"].type, m.Type("text"))
        source = (
            "entity Feature:\n    group: text\n\nevent ready(f) by spec:\n"
            '    requires:\n        f.group == "ok"  else blocked\n'
        )
        self.assertEqual(
            [d.message for d in check(contract_of(source)).diagnostics], []
        )

    def test_an_integer_too_long_to_read_is_reported(self):
        source = "entity Feature:\n    n: int = " + TOO_LONG + "\n"
        with digit_limit():
            self.assertEqual(error_of(source), (16, INTEGER))

    def test_a_field_is_declared_once(self):
        source = "entity Feature:\n    note: text\n    note: int\n"
        self.assertEqual(error_of(source), (17, "duplicate field note"))


class ModelShapes(ApplicationTest):
    def found(self, extra: str) -> tuple[list[tuple[int, str]], list[str]]:
        files = edited(model=MODEL + extra)
        lines = files["model.vard"].splitlines()
        return [(d.line, d.message) for d in diagnostics(files, "model.vard")], lines

    def test_a_model_reports_an_entity_or_group_of_only_instructions(self):
        found, lines = self.found("\nentity Noted:\n    > A note.\n")
        self.assertEqual(
            found,
            [
                (
                    lines.index("entity Noted:") + 1,
                    (
                        "an entity without fields belongs to contracts, not application "
                        "models"
                    ),
                )
            ],
        )
        found, lines = self.found(
            "\nentity Kept:\n    id: int identity\n    group detail:\n"
            "        > A note.\n"
        )
        self.assertEqual(
            found,
            [(lines.index("    group detail:") + 1, "group detail declares no fields")],
        )

    def test_a_model_reports_a_struct_or_enum_of_only_instructions(self):
        for source, at, message in (
            (
                "struct Noted:\n    > A note.\n",
                "struct Noted:",
                "struct Noted declares no fields",
            ),
            (
                "enum Noted:\n    > A note.\n",
                "enum Noted:",
                "enum Noted declares no values",
            ),
            (
                "enum Noted:\n    plain\n    rich:\n        > A note.\n",
                "    rich:",
                "enum value rich declares no fields; a value without fields takes no colon",
            ),
        ):
            with self.subTest(source):
                found, lines = self.found("\n" + source)
                self.assertEqual(found, [(lines.index(at) + 1, message)])
        # A value without fields takes `>` lines without a colon.
        found, _ = self.found("\nenum Noted:\n    plain\n        > A note.\n")
        self.assertEqual(found, [])
        # `requires:` follows a field, so a first field after `>` lines may take its name.
        found, _ = self.found("\nstruct Noted:\n    > A note.\n    requires: int\n")
        self.assertEqual(found, [])

    def test_a_model_field_may_be_named_group(self):
        found, _ = self.found("\nentity Kept:\n    id: int identity\n    group: text\n")
        self.assertEqual(found, [])

    def test_a_model_reports_an_entity_without_fields(self):
        files = edited(model=MODEL + "\nentity Bare\n")
        line = files["model.vard"].splitlines().index("entity Bare") + 1
        found = [(d.line, d.message) for d in diagnostics(files, "model.vard")]
        self.assertEqual(
            found,
            [
                (
                    line,
                    (
                        "an entity without fields belongs to contracts, not application "
                        "models"
                    ),
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
