"""A defining line `after.s[k] == X` adds the record at k or replaces it
(docs/language-reference.md §6), and a whole record whose key has several fields may
stand in a response field and in a host set (§4.6). tests/scenarios/keyed_adds.vard states
the cases that hold; these tests break each kind of line and see its scenario fail."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from test_decide import vard
from test_model_scenarios import Case, failed_lines

SUITE = Path(__file__).parent / "scenarios" / "keyed_adds.vard"
NAME = "keyed_adds.vard"
# The suite's path from the repository root, where `vard verify` runs.
PATH = "tests/scenarios/keyed_adds.vard"


def suite(*changes: tuple[str, str]) -> dict[str, str]:
    text = SUITE.read_text()
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new, 1)
    return {NAME: text}


def line_of(text: str) -> int:
    """The line of the suite that holds text."""
    lines = SUITE.read_text().splitlines()
    return next(i for i, line in enumerate(lines, 1) if text in line)


def then_line(text: str) -> str:
    """The `then` line of the suite that starts with text, as the output quotes it."""
    lines = SUITE.read_text().splitlines()
    return next(line.strip() for line in lines if line.strip().startswith(text))


class Scenarios(Case):
    def run_suite(self, *changes: tuple[str, str]) -> tuple[int, str]:
        return self.scenarios(suite(*changes), NAME)

    def fails(self, *changes: tuple[str, str]) -> list[str]:
        code, out = self.run_suite(*changes)
        self.assertEqual(code, 1, out)
        return failed_lines(out)

    def test_the_suite_passes(self):
        code, out = self.run_suite()
        self.assertEqual(code, 0, out)
        self.assertIn("12 of 12 scenarios pass", out)

    def test_a_line_whose_condition_fails_adds_nothing(self):
        stated = '        after.rejected[k] == Rejected(key: k, reason: "merge")'
        self.assertEqual(
            self.fails((f"        when rejects:\n    {stated}", stated)),
            ["then after.rejected == {old_a}"],
        )

    def test_a_key_that_no_line_states_may_not_appear(self):
        self.assertEqual(
            self.fails(("all p in projects:", 'all p in projects where p != "y":')),
            [then_line("then after.note_projects ==")],
        )

    def test_a_record_whose_key_differs_from_the_lookup_holds_for_no_state(self):
        line = "after.feeds[e.feed] == Feed(path: e.feed)"
        code, out = self.run_suite((line, "after.feeds[e.feed] == Feed(path: e.id)"))
        self.assertEqual(code, 1, out)
        self.assertEqual(failed_lines(out), [then_line("then after.feeds ==")])
        self.assertIn(f"mismatch at {NAME}:{line_of(line)}", out)

    def test_two_lines_that_state_one_key_with_different_records_hold_for_no_state(
        self,
    ):
        line = 'after.rejected[k] == Rejected(key: k, reason: "new")'
        other = 'after.rejected[k] == Rejected(key: k, reason: "other")'
        self.assertEqual(
            self.fails((line, f"{line}\n        {other}")),
            ['then after.rejected == {Rejected(key: "a", reason: "new")}'],
        )

    def test_a_record_that_no_line_removes_stays(self):
        removal = "            missing after.fact_lines[f.page, f.anchor]\n"
        self.assertEqual(
            self.fails((removal, "")),
            [then_line('then after.fact_lines == {FactLine(page: "w"')],
        )

    def test_each_record_of_a_response_field_must_be_in_the_state(self):
        one = 'FactLine(page: "p", anchor: "a", superseded: false)'
        two = 'FactLine(page: "p", anchor: "b", superseded: false)'
        self.assertEqual(
            self.fails(
                (f"then anchored == {{{one}}}", f"then anchored == {{{one}, {two}}}")
            ),
            [then_line('then after.fact_lines == {FactLine(page: "q"')],
        )


class Checks(Case):
    def problems_of(self, *changes: tuple[str, str]) -> list[str]:
        code, problems = self.problems(suite(*changes), NAME)
        self.assertEqual(code, 1, problems)
        return problems

    def test_the_suite_checks_clean(self):
        self.assertEqual(self.problems(suite(), NAME), (0, []))

    def test_a_defining_line_states_a_record_of_its_state(self):
        problems = self.problems_of(
            (
                'Rejected(key: k, reason: "mirrored") == after.rejected[k]',
                "Feed(path: k) == after.rejected[k]",
            )
        )
        self.assertIn("cannot compare", " ".join(problems))

    def test_a_key_that_may_be_missing_needs_a_guard(self):
        # Without its key, a defining line states no record, so it would hold for a
        # state that lacks the record.
        reject = "event reject(k: text, rejects: bool) by user:"
        optional = "event reject(k: text?, rejects: bool) by user:"
        line = line_of('after.rejected[k] == Rejected(key: k, reason: "merge")')
        hint = (
            "may be missing, and the defining line then states no record: put the "
            "line under `when exists {0}:`"
        )
        # The record's own field reads k too, and is reported apart.
        self.assertIn(
            f"{NAME}:{line}: `k` {hint.format('k')}",
            self.problems_of((reject, optional)),
        )
        self.assertEqual(
            self.problems(
                suite((reject, optional), ("when rejects:", "when exists k:")), NAME
            ),
            (0, []),
        )
        # A lookup that is known to exist establishes its key, in a requirement and
        # in the condition of a `when`.
        renew = "event renew(k: text) by user:"
        guarded = "when exists before.rejected[k]:"
        for changes in (
            ((renew, renew.replace("k: text", "k: text?")),),
            ((reject, optional), ("when rejects:", guarded)),
        ):
            with self.subTest(changes):
                self.assertEqual(self.problems(suite(*changes), NAME), (0, []))
        link = "event link(path: text, projects: list[text]) by user:"
        self.assertIn(
            f"{NAME}:{line_of('after.note_projects[path, p]')}: "
            f"`path` {hint.format('path')}",
            self.problems_of((link, link.replace("path: text", "path: text?"))),
        )

    def test_a_found_nested_lookup_establishes_its_inner_key(self):
        # `before.parents[...]` is found only by a key that is present, and that key,
        # `before.children[id].parent`, only when `before.children[id]` is.
        model = """\
describe Nested

codes:
    denied  blocked

entity Parent:
    id: text identity

entity Child:
    id: text identity
    parent: text
    n: int

state parents: set[Parent]
state children: set[Child]

contract nested
    actors: user
    default deny: denied
    events: update

event update(id: text?) by user:
    requires:
        exists before.parents[before.children[id].parent]  else denied
    ensures:
        after.children[id] == before.children[id] with (n: 1)
"""
        self.assertEqual(self.problems({"nested.vard": model}, "nested.vard"), (0, []))

    def test_a_reference_to_a_record_whose_key_has_several_fields_is_refused(self):
        refusal = "a value cannot refer to FactLine, whose key has several fields"
        host = "    host decision_feeds"
        for name, change in (
            (
                "a stored field",
                ("    feed: text\n", "    feed: text\n    line: FactLine?\n"),
            ),
            ("a parameter", ("anchor(page: text)", "anchor(page: text, f: FactLine)")),
            ("one record of a host", (host, f"    host one_line: FactLine\n{host}")),
            (
                "a response list",
                ("anchored: set[FactLine]", "anchored: list[FactLine]"),
            ),
        ):
            with self.subTest(name):
                self.assertIn(refusal, " ".join(self.problems_of(change)))


class Verify(unittest.TestCase):
    """`vard verify` reads a response field of records whose key has several fields
    in the form of a state of them: a list of records."""

    def verify(self, response: list[dict], after: list[dict]):
        empty: dict = {"rejected": {}, "note_projects": [], "feeds": {}, "entries": {}}
        snapshot = {
            "state": {**empty, "fact_lines": []},
            "host": {},
            "attempt": {"actor": "user", "event": "anchor", "args": {"page": "p"}},
            "after": {**empty, "fact_lines": after},
            "response": {"anchored": response},
        }
        return vard("verify", PATH, stdin=json.dumps(snapshot))

    def test_a_response_of_records_with_a_composite_key(self):
        line = {"page": "p", "anchor": "a", "superseded": False}
        other = {"page": "p", "anchor": "b", "superseded": False}
        for response in ([], [line]):
            with self.subTest(response):
                result = self.verify(response, response)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("conforms", result.stderr)
        result = self.verify([line, other], [line])
        self.assertEqual(result.returncode, 1, result.stderr)
        site = line_of("after.fact_lines[f.page, f.anchor] == f")
        self.assertIn(f"mismatch at {PATH}:{site}", result.stderr)


if __name__ == "__main__":
    unittest.main()
