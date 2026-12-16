"""Contract removals (core review of 2026-11-08: decisions 3.9 and 3.10): `select`
goes, and a top-level `let` may hold a value that may be missing; `derive` goes, with
its `*` argument."""

from __future__ import annotations

import unittest

from vard.check import check
from vard.parse import CompileError, parse_text

HEADER = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

entity Feature:
    note: text
    tag: text?

record Review by spec about Feature:
    verdict: text

events:
    ready(Feature)

let review_of(f: Feature) = latest(Review, about: f)
let tag_of(f: Feature) = f.tag
let note_of(f: Feature) = f.note
"""


# `?` goes at the end of a path or a field: after `.verdict`, but not after a call.
READS = (
    (
        "review_of(feature)",
        "guard it with `when exists`, `exists ... and`, `missing ... or`, or `?`",
    ),
    (
        "tag_of(feature)",
        "guard it with `when exists`, `exists ... and`, or `missing ... or`",
    ),
)


def text_of(source: str) -> str:
    return f"# Probe\n\n```contract\n{HEADER}\n{source}```\n"


def problems(source: str) -> list[str]:
    """The messages of a check of the header followed by source."""
    return [
        d.message for d in check(parse_text(text_of(source), "probe.md")).diagnostics
    ]


def ready(*lines: str) -> str:
    body = "".join(f"        {line}  else blocked\n" for line in lines)
    return f"event ready(feature) by spec:\n    requires:\n{body}"


class Select(unittest.TestCase):
    def test_select_is_removed(self):
        with self.assertRaises(CompileError):
            parse_text(
                text_of("select last(f: Feature) = latest(Review, about: f)\n"),
                "probe.md",
            )

    def test_a_let_may_hold_a_value_that_may_be_missing(self):
        self.assertEqual(
            problems(
                ready(
                    'exists review_of(feature) and review_of(feature).verdict == "pass"',
                    'exists tag_of(feature) and tag_of(feature) == "x"',
                    'note_of(feature) == "x"',
                )
            ),
            [],
        )

    def test_its_readers_guard_it(self):
        self.assertEqual(
            problems(
                ready('review_of(feature).verdict == "pass"', 'tag_of(feature) == "x"')
            ),
            [f"`{read}` may be missing: {guard}" for read, guard in READS],
        )


class Derive(unittest.TestCase):
    def test_derive_is_removed(self):
        with self.assertRaises(CompileError):
            parse_text(
                text_of("derive tagged(f: Feature, t: text):\n    f.tag? == t\n"),
                "probe.md",
            )

    def test_star_is_no_argument(self):
        source = "let tagged(f: Feature, t: text) = f.tag? == t\n\n" + ready(
            "tagged(feature, t: *)"
        )
        with self.assertRaises(CompileError):
            parse_text(text_of(source), "probe.md")

    def test_underscore_points_at_no_removed_form(self):
        with self.assertRaises(CompileError) as raised:
            parse_text(text_of(ready('tag_of(_) == "x"')), "probe.md")
        self.assertEqual(
            raised.exception.message,
            "`_` is removed: a call supplies a value for every parameter",
        )


if __name__ == "__main__":
    unittest.main()
