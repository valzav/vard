"""The problems of a line whose indentation the parse cannot take: each stands at that
line and says what is wrong with its indentation (issues 161 and 162)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vard import application
from vard.parse import CompileError, parse_file

MODEL = """describe Probe
    > A probe.

codes:
    denied  blocked

contract probe
    actors: staff
    default deny: denied
    events: add

entity Item:
{fields}
state items: set[Item]

event add(id: int) by staff:
    ensures:
        after.items == before.items
{rest}"""

FIELDS = "    id: int identity\n    name: text\n"
TO_COLUMN_4 = (
    "this line is indented to column 4, where no open block starts; the open blocks "
    "start at columns 0 and 8"
)


def deeper(line: int) -> str:
    """The line before takes no indented line, and the parser refused the indent."""
    return (
        f"this line is indented deeper than line {line}, which takes no indented line"
    )


def prose(line: int) -> str:
    """The line before takes at most `>` lines and marks, and the parser refused the line."""
    return f"this line is indented deeper than line {line}, which takes no such line"


def problem(source: str, suffix: str = ".vard") -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "probe" + suffix)
        path.write_text(source)
        try:
            if suffix == ".md":
                parse_file(str(path))
            else:
                application.load(str(path))
        except CompileError as e:
            return e.line, e.message
    raise AssertionError("the file parsed")


class ADedent(unittest.TestCase):
    def test_a_line_that_dedents_to_a_column_that_no_block_starts_at(self):
        fields = "        id: int identity\n    name: text\n"
        self.assertEqual(
            problem(MODEL.format(fields=fields, rest="")),
            (
                14,
                TO_COLUMN_4,
            ),
        )

    def test_three_open_blocks_are_named_in_a_list(self):
        fields = "    id: int identity\n        > The key.\n      name: text\n"
        line, message = problem(MODEL.format(fields=fields, rest=""))
        self.assertEqual(line, 15)
        self.assertTrue(message.endswith("start at columns 0, 4, and 8"), message)

    def test_a_contract_fence_reports_the_line_of_the_file(self):
        fence = "contract probe\n        actors: staff\n    events: add\n"
        text = f"# Skill\n\nProse.\n\n```contract\n{fence}```\n"
        self.assertEqual(
            problem(text, ".md"),
            (
                8,
                TO_COLUMN_4,
            ),
        )

    def test_a_block_that_closed_is_no_block_of_the_message(self):
        source = (
            "describe Probe\n    > hi\nentity A:\n        id: int\n    name: text\n"
        )
        self.assertEqual(problem(source), (5, TO_COLUMN_4))


class AnIndentThatNoLineTakes(unittest.TestCase):
    def test_a_line_under_a_line_that_opens_no_block(self):
        rest = '\njourney "Trip" by staff:\n    does add\n        elsewhere "waits"\n'
        self.assertEqual(
            problem(MODEL.format(fields=FIELDS, rest=rest)),
            (24, deeper(23)),
        )

    def test_a_line_under_a_line_that_takes_other_lines(self):
        # A field takes `>` lines under it, and no field.
        fields = "    id: int identity\n        name: text\n"
        self.assertEqual(
            problem(MODEL.format(fields=fields, rest="")),
            (14, prose(13)),
        )

    def test_a_comment_and_a_blank_line_between_the_two_lines(self):
        rest = '\njourney "Trip" by staff:\n    does add\n\n    # a note\n        elsewhere "waits"\n'
        self.assertEqual(
            problem(MODEL.format(fields=FIELDS, rest=rest)),
            (26, deeper(23)),
        )

    def test_a_contract_fence_reports_the_line_of_the_file(self):
        fence = "contract probe\n    actors: staff\n        events: add\n"
        text = f"# Skill\n\nProse.\n\n```contract\n{fence}```\n"
        self.assertEqual(
            problem(text, ".md"),
            (8, deeper(7)),
        )

    def test_a_wrong_line_in_a_block_is_no_problem_of_its_indent(self):
        # The line before ends with a colon, so it opens the block that holds the line.
        source = MODEL.format(fields=FIELDS, rest="").replace(
            "    ensures:", "    requires:\n        => denied\n    ensures:"
        )
        line, message = problem(source)
        self.assertEqual(line, 20)
        self.assertNotIn("indented", message)

    def test_a_line_under_an_instruction_or_a_mark(self):
        # The field takes the instruction or the mark; the line under it is the problem.
        for under in ("> The key.", 'planned "keys"'):
            with self.subTest(under):
                source = f"describe Probe\nentity A:\n    id: int\n        {under}\n            name: text\n"
                self.assertEqual(problem(source), (5, deeper(4)))

    def test_a_tab_counts_as_four_columns(self):
        source = "describe Probe\nentity A:\n    id: int\n\t\tname: text\n"
        self.assertEqual(problem(source), (4, prose(3)))

    def test_the_line_before_is_the_first_line_of_a_bracket(self):
        refused = (
            "describe Probe\nevent foo() by staff:\n    ensures:\n        (true\n"
            "                )\n            false\n"
        )
        self.assertEqual(problem(refused), (6, deeper(4)))
        taken = "describe Probe\nentity A:\n    id: set[\n            int]\n        name: text\n"
        self.assertEqual(problem(taken), (5, prose(3)))

    def test_a_bracket_in_an_instruction_is_prose(self):
        source = "describe Probe\nentity A:\n    id: int\n        > 1) First item\n            name: text\n"
        self.assertEqual(problem(source), (5, deeper(4)))

    def test_a_line_no_deeper_than_the_line_before_is_not_called_deeper(self):
        # The first line is indented, so the indenter gives an indent before the
        # second line, which stands at the same column or to the left of it.
        for first in ("    ", "        "):
            with self.subTest(first=first):
                source = (
                    f'{first}from "a.vard" import X\n    entity A:\n        id: int\n'
                )
                _, message = problem(source)
                self.assertNotIn("deeper", message)

    def test_a_wrong_first_line_of_a_block_without_a_colon_keeps_its_message(self):
        # A host value and a contract open a block with no `:`, and take more than
        # `>` lines and marks in it.
        host = "describe Probe\nhost now: timestamp\n    => bad\n"
        fence = "# Skill\n\n```contract\ncontract probe\n    actor: staff\n```\n"
        for source, suffix in ((host, ".vard"), (fence, ".md")):
            with self.subTest(suffix):
                _, message = problem(source, suffix)
                self.assertNotIn("indented", message)

    def test_a_contract_field_and_an_enum_value_name_no_line_they_refuse(self):
        fence = (
            "# Skill\n\n```contract\nentity A:\n    id: int\n        name: text\n```\n"
        )
        self.assertEqual(problem(fence, ".md"), (6, prose(5)))
        enum = "describe Probe\nenum Status:\n    open\n        closed\n"
        self.assertEqual(problem(enum), (4, prose(3)))

    def test_a_line_with_its_own_message_keeps_it(self):
        retired = "describe Probe\nstate xs: set[A]\n    require x\n"
        self.assertEqual(
            problem(retired), (3, "retired statement syntax; use declarative sections")
        )
        union = "describe Probe\nentity A:\n    id: int\n        type Foo: A | B\n"
        line, message = problem(union)
        self.assertEqual(line, 4)
        self.assertIn("is a union of kinds", message)


if __name__ == "__main__":
    unittest.main()
