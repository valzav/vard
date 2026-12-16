"""The contract header (core review of 2026-11-08, shared-core track, step 3): one
grammar rule states it in a contract and in an application model. `actors:` and
`default deny:` are the shared core, which both require; `missing citation:` belongs to
a contract, and `>` lines, an actor's kind, and `events:` belong to a model
(docs/language-reference.md §2.1 and §4.3)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from test_application import ApplicationTest

from vard import application
from vard import model as m
from vard.check import check
from vard.parse import CompileError, parse_text

# The fence opens on line 3, so the header's lines are 4, 5, 6, and 7.
HEADER = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked
"""

REST = """
codes:
    blocked  blocked

entity Feature:
    note: text

events:
    ready(Feature)
"""


EVENTS_LINE = (
    "a header's `events:` line belongs to application models, not contracts; a "
    "contract declares its events in an `events:` block"
)


def contract_of(header: str) -> m.Contract:
    return parse_text(f"# Probe\n\n```contract\n{header}{REST}```\n", "probe.md")


def problems(header: str) -> list[str]:
    return [d.message for d in check(contract_of(header)).diagnostics]


def error_of(header: str) -> tuple[int, str]:
    try:
        contract_of(header)
    except CompileError as e:
        return e.line, e.message
    raise AssertionError("no compile error")


class ContractHeader(unittest.TestCase):
    def test_a_contract_reads_its_lines_in_any_order(self):
        header = (
            "contract probe\n    missing citation: blocked\n"
            "    default deny: blocked\n    actors: spec, host\n"
        )
        contract = contract_of(header)
        self.assertEqual(contract.actors, ["spec", "host"])
        self.assertEqual(contract.default_deny, m.HeaderClause("blocked", 6, None))
        self.assertEqual(contract.missing_citation, m.HeaderClause("blocked", 5, None))
        self.assertEqual(problems(header), [])

    def test_a_contract_reports_the_lines_of_a_model(self):
        cases = {
            "contract probe\n    > The probe's rules.\n" + HEADER.split("\n", 1)[1]: (
                5,
                "`>` lines belong to application models, not contracts",
            ),
            HEADER.replace("actors: spec", "actors: spec, intern is spec"): (
                5,
                (
                    "`intern is spec`: an actor's kind belongs to application models, "
                    "not contracts"
                ),
            ),
            HEADER + "    events: ready\n": (
                8,
                (
                    "a header's `events:` line belongs to application models, not "
                    "contracts; a contract declares its events in an `events:` block"
                ),
            ),
        }
        for header, expected in cases.items():
            with self.subTest(header):
                self.assertEqual(error_of(header), expected)

    def test_a_header_of_only_instructions_is_reported(self):
        self.assertEqual(
            error_of("contract probe\n    > The probe's rules.\n"),
            (5, "`>` lines belong to application models, not contracts"),
        )

    def test_an_event_named_with_ends_its_events_line(self):
        header = HEADER.replace(
            "    default deny", "    events: ready, with\n    default deny"
        )
        self.assertEqual(
            error_of(header),
            (6, EVENTS_LINE),
        )

    def test_each_line_appears_once(self):
        for line, word in (
            ("    actors: host\n", "actors"),
            ("    default deny: blocked\n", "default deny"),
            ("    missing citation: blocked\n", "missing citation"),
        ):
            with self.subTest(word):
                self.assertEqual(
                    error_of(HEADER + line),
                    (8, f"contract probe has two `{word}:` lines"),
                )

    def test_an_actor_is_declared_once(self):
        header = HEADER.replace("actors: spec", "actors: spec, spec")
        self.assertEqual(error_of(header), (5, "duplicate actor spec"))

    def test_the_shared_lines_and_missing_citation_are_required(self):
        for line, message in (
            ("    actors: spec\n", "contract declares no actors"),
            (
                "    default deny: blocked\n",
                "contract header has no default deny clause",
            ),
            (
                "    missing citation: blocked\n",
                "contract header has no missing citation clause",
            ),
        ):
            with self.subTest(message):
                self.assertIn(message, problems(HEADER.replace(line, "")))


class ModelHeader(ApplicationTest):
    ACTORS = "    actors: staff, intern is staff\n"
    DENY = "    default deny: denied\n"

    def test_a_model_keeps_instructions_actor_kinds_and_events(self):
        self.assertClean(
            self.change("contract shop\n", "contract shop\n    > The shop's rules.\n")
        )

    def test_a_model_reports_missing_citation(self):
        files = self.change(self.DENY, self.DENY + "    missing citation: denied\n")
        self.assertAt(
            files,
            "missing citation",
            "`missing citation:` belongs to contracts, not application models",
        )

    def test_a_model_contract_declares_actors(self):
        self.assertProblem(
            self.change(self.ACTORS, ""), "contract shop declares no actors"
        )

    def test_a_header_of_only_instructions_lacks_its_lines(self):
        # The fixture of the other tests would add an `events:` line.
        source = (
            "describe Shop\n\ncontract shop\n    > The shop's rules.\n\n"
            "codes:\n    denied  blocked\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "shop.vard")
            path.write_text(source)
            model = application.load(str(path))
            found = [(d.line, d.message) for d in application.check(model)]
        self.assertEqual(
            found,
            [
                (3, "contract shop declares no actors"),
                (3, "contract shop has no default deny"),
                (3, "contract shop lists no events"),
            ],
        )

    def test_an_event_on_a_continued_line_is_reported_at_its_line(self):
        events = (
            "    events: update_order, create_order,\n        delete_order, missing\n"
        )
        files = self.change(self.DENY, self.DENY + events)
        self.assertAt(files, "delete_order, missing", "missing is not an event")

    def test_an_event_named_with_ends_its_events_line(self):
        events = "    events: update_order, create_order, delete_order, with\n"
        files = self.change(self.ACTORS, self.ACTORS + events)
        files["actions.vard"] += (
            "\nevent with(id: int) by staff:\n    requires:\n"
            "        exists before.orders[id]  else denied\n"
        )
        self.assertClean(files)

    def test_a_second_line_is_reported_where_it_stands(self):
        files = self.change(self.DENY, self.DENY + "    default deny: other\n")
        self.assertAt(
            files, "default deny: other", "contract shop has two `default deny:` lines"
        )


if __name__ == "__main__":
    unittest.main()
