"""A read is an event with `returns:` and no `ensures:` (docs/language-reference.md
§4.12). The model is the reference's own example of that section, so the document
and these tests state one thing: the check of a transition checks a read's response
and that the state did not change."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from vard import application, asked, verify
from vard.prepared import Prepared
from vard.schema import Schema

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "docs/language-reference.md"
FENCE = re.compile(r"^```vard\n(.*?)^```", re.DOTALL | re.MULTILINE)

ITEMS = {"a": {"count": 1}, "b": {"count": 9}}
READ = {"actor": "staff", "event": "low_stock", "args": {"limit": 5}}
LOW = {"found": {"a": {"count": 1}}}


def example() -> str:
    """The example of §4.12, the one fence of the reference that opens with it."""
    fences = FENCE.findall(REFERENCE.read_text(encoding="utf-8"))
    (found,) = [f for f in fences if f.startswith("describe Responses\n")]
    return found


def line_of(fragment: str) -> int:
    lines = example().splitlines()
    return next(i for i, line in enumerate(lines, 1) if fragment in line)


class Example(unittest.TestCase):
    def test_the_reference_s_example_checks_and_both_events_lower(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "responses.vard")
            path.write_text(example())
            model = application.load(str(path))
            self.assertEqual(application.check(model), [])
            schema = Schema(model)
            for event in ("restock", "low_stock"):
                for transition in (False, True):
                    with self.subTest(event, transition=transition):
                        asked.event(Prepared(schema), event, transition)

    def test_the_read_has_no_ensures_and_the_write_has(self):
        source = example()
        read = source[source.index("event low_stock") :]
        self.assertIn("returns:", read)
        self.assertNotIn("ensures:", read)
        write = source[source.index("event restock") : source.index("event low_stock")]
        self.assertIn("ensures:", write)


class Reads(unittest.TestCase):
    """`vard verify` on the reference's example."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = str(Path(cls.tmp.name, "responses.vard"))
        Path(cls.path).write_text(example())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def check(self, attempt: dict, after: dict = ITEMS, response: dict | None = None):
        """The result of the check and the lines of its mismatches."""
        snapshot = {
            "state": {"items": ITEMS},
            "attempt": attempt,
            "after": {"items": after},
        }
        if response is not None:
            snapshot["response"] = response
        verdict = verify.check(self.path, json.dumps(snapshot))
        self.assertIsNone(verdict.error)
        lines = [int(site.rsplit(":", 1)[1]) for site in verdict.sites]
        return verdict.result, lines

    def test_a_read_conforms_with_its_response_and_an_unchanged_state(self):
        self.assertEqual(self.check(READ, response=LOW), ("conforms", []))

    def test_another_response_is_a_mismatch_at_the_field(self):
        at = [line_of("found: set[Item]")]
        for response in ({"found": {"b": {"count": 9}}}, {"found": {}}):
            with self.subTest(response):
                self.assertEqual(
                    self.check(READ, response=response), ("nonconforming", at)
                )

    def test_a_changed_state_is_a_mismatch_at_the_state(self):
        at = [line_of("state items")]
        for after in ({"a": {"count": 2}, "b": {"count": 9}}, {"b": {"count": 9}}):
            with self.subTest(after):
                self.assertEqual(
                    self.check(READ, after=after, response=LOW), ("nonconforming", at)
                )

    def test_a_refused_read_has_no_response_and_keeps_the_state(self):
        refused = {"event": "low_stock", "args": {"limit": 5}}
        self.assertEqual(self.check(refused), ("conforms", []))
        changed = {"a": {"count": 2}, "b": {"count": 9}}
        self.assertEqual(
            self.check(refused, after=changed),
            ("nonconforming", [line_of("state items")]),
        )

    def test_the_write_of_the_example_must_change_the_state(self):
        write = {"actor": "staff", "event": "restock", "args": {"sku": "a", "extra": 4}}
        response = {"total": 5, "new_id": 7}
        written = {"a": {"count": 5}, "b": {"count": 9}}
        self.assertEqual(
            self.check(write, after=written, response=response), ("conforms", [])
        )
        self.assertEqual(
            self.check(write, response=response),
            ("nonconforming", [line_of("after.items[sku] ==")]),
        )


if __name__ == "__main__":
    unittest.main()
