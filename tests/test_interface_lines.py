"""Interface element lines (core review of 2026-11-08: decisions 1.2, 1.3, and 2.12): a
name alone on a line is never a slot, parentheses after a slot or an action hold one
value, an interface runs only an action of at most one parameter, and an element's
block takes its `>` lines first."""

from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from fixtures import model_file
from test_application import ApplicationTest, diagnostics, edited

from vard import application, host
from vard.cli import main
from vard.facts import Facts
from vard.parse import CompileError

CARDS = """\
describe Cards:
    element card:
        pinned: bool
        shown: condition?
        on_click: action?
        content: list[element]  main
    element chip:
        round: bool
        label: text?
        tags: list[text]?
    action ping(x: int)
    action log(x: int, note: text)
"""

HOME = """\
describe Screens as Cards from "cards.vard"

card Home:
    pinned: true
    chip, round
"""


def screens(old: str = "", new: str = "", cards: str = CARDS) -> dict[str, str]:
    """The model with the Home card, and with new in place of old in it."""
    if old:
        assert HOME.count(old) == 1, old
    return edited(**{"cards.vard": cards, "screens.vard": HOME.replace(old, new)})


def facts(files: dict[str, str]) -> Facts:
    """The standard facts of the model, which must check."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(model_file(text))
        model = application.load(str(Path(tmp, "screens.vard")))
        found, checker = application.analyze(model)
    assert not found, [str(d) for d in found]
    assert checker.facts is not None
    return checker.facts


class FlagLines(ApplicationTest):
    def test_a_flag_with_its_value_and_a_flag_after_a_comma_are_clean(self):
        self.assertClean(screens(), "screens.vard")

    def test_a_flag_alone_on_a_line_takes_its_value(self):
        for slot in ("pinned", "shown"):
            with self.subTest(slot=slot):
                self.assertProblem(
                    screens("    pinned: true\n", f"    {slot}\n"),
                    f"a slot on a line of its own takes a colon, as `{slot}: true`",
                    "screens.vard",
                )

    def test_a_name_alone_places_an_element_where_it_also_names_a_slot(self):
        # Declaring a slot named `pinned` on card does not turn the line `pinned`, which
        # places the declared chip `pinned`, into the flag.
        files = screens("    pinned: true\n", "    pinned\n")
        files["screens.vard"] += "\nchip pinned:\n    round: true\n"
        found = facts(files)
        kinds = {ident: kind for ident, kind, _ in found.element}
        home = next(i for i, k in kinds.items() if k.endswith(".card"))
        self.assertNotIn((home, "pinned"), found.slot_set)
        chips = {child for child, parent in found.placements() if parent == home}
        self.assertEqual({kinds[c] for c in chips}, {"Cards.chip"})


class ParenthesizedValues(ApplicationTest):
    def test_parentheses_after_a_slot_hold_one_value(self):
        self.assertClean(screens("chip, round", 'chip, label("a")'), "screens.vard")
        for value in ('label("a", "b")', 'label(text: "a")'):
            with self.subTest(value=value):
                self.assertProblem(
                    screens("chip, round", f"chip, {value}"),
                    "parentheses after slot label hold one value",
                    "screens.vard",
                )

    def test_a_list_in_parentheses_is_a_list_value(self):
        self.assertClean(
            screens("chip, round", 'chip, tags(["a", "b"])'), "screens.vard"
        )
        found = facts(screens("chip, round", "chip, tags([])"))
        self.assertNotIn("tags", {slot for _, slot in found.slot_set})

    def test_a_word_after_a_list_in_parentheses_is_an_error(self):
        for value in ("[]", '["a", "b"]'):
            with self.subTest(value=value):
                self.assertProblem(
                    screens("chip, round", f"chip, tags({value}) unknown_name"),
                    "a list takes no words after its `]`",
                    "screens.vard",
                )

    def test_a_word_after_a_parenthesized_slot_value_is_read(self):
        self.assertProblem(
            screens("chip, round", 'chip, label("a") "b"'),
            "slot label takes one value",
            "screens.vard",
        )

    def test_parentheses_after_an_action_hold_one_value(self):
        self.assertClean(
            screens("    chip, round\n", "    on_click: ping(1)\n    chip, round\n"),
            "screens.vard",
        )
        for value in ("ping(1, 2)", "ping(x: 1)"):
            with self.subTest(value=value):
                self.assertProblem(
                    screens(
                        "    chip, round\n", f"    on_click: {value}\n    chip, round\n"
                    ),
                    "parentheses after action ping hold one value",
                    "screens.vard",
                )


SENDER = """\
describe Probe
codes:
    denied blocked
contract Flow
    actors: user
    events: save
    default deny: denied
event save() by user:
    ensures:
        true

action notify(message: text)
element chip:
    round: bool
element card:
    sends: event?
    content: list[element] main
chip sends:
    round: true
card Home:
    sends
    sends: save()
    on success: notify "saved"
"""


class SlotValues(unittest.TestCase):
    def test_a_name_alone_does_not_hide_the_slot_line_of_that_name(self):
        # The line `sends` places the declared chip `sends`; the card still sends save.
        for source in (
            SENDER,
            SENDER.replace(
                "    sends\n    sends: save()", "    sends: save()\n    sends"
            ),
        ):
            with self.subTest(first=source.split("card Home:\n")[1].split("\n")[0]):
                with tempfile.TemporaryDirectory() as tmp:
                    path = str(Path(tmp, "probe.vard"))
                    found, _ = application.analyze(application.load(path, text=source))
                self.assertEqual([d.message for d in found], [])


LISTS = """\
describe Probe
struct Item:
    n: int
element field:
    of: value main
element table:
    rows: collection  subject
    columns: list[field]  main
    order: list[order]?
    extra: value?
element box:
    content: list[table]  main
box Home(x: Item, y: Item):
    table, rows([x, y]), extra([1, 2]), order([n desc]):
        n
"""

# LISTS with each slot on a line of its own.
LISTS_BLOCK = LISTS.replace(
    "    table, rows([x, y]), extra([1, 2]), order([n desc]):\n        n\n",
    "    table:\n        rows: [x, y]\n        extra: [1, 2]\n"
    "        order: [n desc]\n        columns: [n]\n",
)


class OneListValues(unittest.TestCase):
    """A slot item `slot(value)` means what the line `slot: value` means, and a slot of
    type `collection` or `value` takes a list in brackets as its one value."""

    def problems(self, source: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "probe.vard"))
            try:
                found, _ = application.analyze(application.load(path, text=source))
            except CompileError as error:
                return [error.message]
        return [d.message for d in found]

    def test_both_spellings_of_a_list_check(self):
        for source in (LISTS, LISTS_BLOCK):
            with self.subTest(source=source.splitlines()[-1]):
                self.assertEqual(self.problems(source), [])

    def test_an_empty_list_is_a_collection(self):
        for kind in ("collection", "collection?"):
            for source, old, new in (
                (LISTS, "rows([x, y])", "rows([])"),
                (LISTS_BLOCK, "rows: [x, y]", "rows: []"),
            ):
                source = source.replace("rows: collection ", f"rows: {kind} ")
                source = source.replace(old, new)
                with self.subTest(kind=kind, new=new):
                    self.assertEqual(self.problems(source), [])

    def test_a_list_is_one_value_of_a_type_with_an_element_option(self):
        # The list is the value of `extra`, not a chip that the element option places.
        source = LISTS.replace("extra: value?", "extra: value or chip").replace(
            "element box:", "element chip:\n    data: value  main\nelement box:"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "probe.vard"))
            found, checker = application.analyze(application.load(path, text=source))
        self.assertEqual([d.message for d in found], [])
        assert checker.facts is not None
        kinds = {kind for _, kind, _ in checker.facts.element}
        self.assertNotIn("Probe.chip", kinds)

    def test_the_rows_in_brackets_give_the_subject(self):
        self.assertIn(
            "`m` is not in scope or a field of Item",
            self.problems(LISTS.replace("        n\n", "        m\n")),
        )

    def test_a_one_list_value_takes_no_words_after_its_items(self):
        self.assertIn(
            "slot extra holds one list; its items take no words or `name: value`",
            self.problems(LISTS.replace("extra([1, 2])", "extra([1 desc])")),
        )


class ActionsOfSeveralParameters(ApplicationTest):
    PROBLEM = "action log takes 2 parameters; an interface passes an action one value"

    def test_an_interface_runs_only_an_action_of_one_parameter(self):
        self.assertProblem(
            screens("    chip, round\n", "    on_click: log 1\n    chip, round\n"),
            self.PROBLEM,
            "screens.vard",
        )

    def test_a_default_reaction_runs_only_an_action_of_one_parameter(self):
        self.assertProblem(
            screens(cards=CARDS + "    on success: log 1\n"),
            self.PROBLEM,
            "screens.vard",
        )


class InstructionsFirst(ApplicationTest):
    def test_an_element_block_takes_its_instructions_first(self):
        self.assertClean(
            screens("card Home:\n", "card Home:\n    > The first card.\n"),
            "screens.vard",
        )
        for old, new in (
            ("    chip, round\n", "    chip, round\n    > The first card.\n"),
            ("    pinned: true\n", "    pinned: true\n    > The first card.\n"),
        ):
            with self.subTest(new=new):
                self.assertProblem(
                    screens(old, new),
                    "instruction stands first in the indented body",
                    "screens.vard",
                )


# A kind whose main slot holds the kind itself, with one value given to that slot.
NESTED = """\
describe Calls:
    element argument:
        title: text
        of: value or list[argument]  main
    element call:
        tool: text
        arguments: list[argument]?

call SetStatus(startup: int, status: text):
    tool: "x"
    arguments:
        "id": startup
"""


class KindInItsOwnMainSlot(ApplicationTest):
    PROBLEM = (
        "slot of holds argument, so one value there reads as argument without end; "
        "give the argument elements a slot of their own"
    )

    def test_one_value_is_a_problem_at_its_line_and_not_an_endless_reading(self):
        found = diagnostics({"calls.vard": NESTED}, "calls.vard")
        line = NESTED.splitlines().index('        "id": startup') + 1
        self.assertIn((line, self.PROBLEM), [(d.line, d.message) for d in found])

    def test_a_value_at_each_depth_of_nested_elements_is_a_problem(self):
        deeper = NESTED + '        "data":\n            "status": status\n'
        found = diagnostics({"calls.vard": deeper}, "calls.vard")
        lines = {d.line for d in found if d.message == self.PROBLEM}
        text = deeper.splitlines()
        self.assertEqual(
            lines,
            {
                text.index(at) + 1
                for at in ('        "id": startup', '            "status": status')
            },
        )

    def test_a_quoted_text_that_the_inner_element_takes_as_its_title_is_clean(self):
        # The text fills the title of the inner argument, whose main slot stays unset,
        # so the reading ends.
        titled = """\
describe Calls:
    element argument:
        title: text
        of: list[argument]?  main

argument Root "Root":
    of: "leaf"
"""
        self.assertClean({"calls.vard": titled}, "calls.vard")

    def test_elements_of_the_kind_in_a_slot_of_their_own_are_clean(self):
        apart = (
            NESTED.replace(
                "        of: value or list[argument]  main\n",
                "        of: value?  main\n        arguments: list[argument]?\n",
            )
            + '        "data":\n            arguments:\n                "status": status\n'
        )
        self.assertClean({"calls.vard": apart}, "calls.vard")


class ReadingDepth(unittest.TestCase):
    """The parser, and the reader of an element, read what nests inside one another by
    calls inside one another, so a file that nests deep enough ended in a RecursionError.
    The parser reports it at the file's first line, and the reader at the element's."""

    LIMIT = f"passes Python's limit of {sys.getrecursionlimit()} nested calls"

    def read(self, text: str) -> list[tuple[int, str]]:
        """The problems of `vard check` for a file, and those that `vard.host` raises."""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "deep.vard"))
            Path(path).write_text(model_file(text))
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["check", path])
            self.assertEqual(err.getvalue(), "")
            try:
                host.read(path)
                raised = []
            except host.Unchecked as e:
                raised = [(p.line, p.message) for p in e.problems]
        found = [
            (int(line), message)
            for line, message in re.findall(r"deep\.vard:(\d+): (.*)", out.getvalue())
        ]
        self.assertEqual(code, 1 if found else 0)
        self.assertEqual(raised, found)
        return found

    def assertTooDeep(self, text: str, line: int, start: str) -> None:
        found = self.read(text)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][0], line)
        self.assertTrue(found[0][1].startswith(f"{start} {self.LIMIT}"), found)

    def test_brackets_nested_past_the_limit_are_one_problem(self):
        def nested(depth: int) -> str:
            return f"let x = {'(' * depth}1{')' * depth}\n"

        self.assertEqual(self.read(nested(10)), [])
        self.assertTooDeep(nested(sys.getrecursionlimit()), 1, "parsing this file")

    def test_brackets_in_a_quoted_text_in_a_quoted_text_are_one_problem(self):
        # The `{...}` of a quoted text is parsed inside the parse of its line, so the
        # error came wrapped twice.
        def nested(depth: int) -> str:
            return 'let x = "{\\"{' + "(" * depth + "1" + ")" * depth + '}\\"}"\n'

        self.assertEqual(self.read(nested(3)), [])
        self.assertTooDeep(nested(sys.getrecursionlimit()), 1, "parsing this file")

    @staticmethod
    def chain(kinds: int, first: str = "", last: str = "int") -> str:
        """Kinds whose main slots each hold the next kind, so that one value in the
        first is read as an element of each kind inside the one before."""
        declared = "".join(
            f"    element k{i}{first if i == 0 else ''}:\n        of: k{i + 1}  main\n"
            for i in range(kinds - 1)
        )
        end = f"    element k{kinds - 1}:\n        of: {last}  main\n"
        return f"describe Chain:\n{declared}{end}"

    def test_a_chain_of_kinds_past_the_limit_is_one_problem_at_the_element(self):
        def file(kinds: int) -> str:
            return self.chain(kinds) + "\nk0 Root:\n    of: 1\n"

        self.assertEqual(self.read(file(3)), [])
        text = file(sys.getrecursionlimit())
        line = text.splitlines().index("k0 Root:") + 1
        self.assertTooDeep(text, line, "reading this element")

    def test_an_element_whose_names_a_line_reads_is_one_problem_at_the_element(self):
        # The checker reads the element's names for `Root.y` before it reads the element
        # itself, and quietly: the problem stands at the element all the same, and the
        # name it did not reach is no problem of its own.
        def file(kinds: int) -> str:
            text = self.chain(kinds, last="name[int]")
            return text + "\nk0 Root:\n    of: y\n\nlet z = Root.y\n"

        self.assertEqual(self.read(file(3)), [])
        text = file(sys.getrecursionlimit())
        line = text.splitlines().index("k0 Root:") + 1
        self.assertTooDeep(text, line, "reading this element")

    def test_elements_that_read_the_next_ones_names_past_the_limit_are_reported(self):
        # The checker reads the names of `r1` for `v: r1.x` inside its reading of `r0`,
        # so siblings that each read the next one's names pass the limit too, though no
        # element holds another. With the limit of 1000, 90 of them reached it. Beside
        # the problem, `vard check` reports a false `rN declares no x` at some depths of
        # the stack that it starts from, and `vard.host` at others: an open defect, so
        # this test holds only the problem of the limit.
        def file(elements: int) -> str:
            kind = "describe P:\n    element e:\n        x: name[int]  main\n        v: int?\n"
            return kind + "".join(
                f"\ne r{i}:\n    x: x\n    v: {f'r{i + 1}.x' if i + 1 < elements else 1}\n"
                for i in range(elements)
            )

        self.assertEqual(self.read(file(3)), [])
        text = file(sys.getrecursionlimit() // 10)
        entries = {
            i
            for i, held in enumerate(text.splitlines(), start=1)
            if held.startswith("e r")
        }
        said = (
            f"reading this element {self.LIMIT}: it holds, or reads the names of, too many "
            "elements inside one another"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "deep.vard"))
            Path(path).write_text(model_file(text))
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["check", path])
            with self.assertRaises(host.Unchecked) as raised:
                host.read(path)
        self.assertEqual((code, err.getvalue()), (1, ""))
        checked = [
            (int(line), message)
            for line, message in re.findall(r"deep\.vard:(\d+): (.*)", out.getvalue())
        ]
        hosted = [(p.line, p.message) for p in raised.exception.problems]
        for found in (checked, hosted):
            limits = [line for line, message in found if message == said]
            self.assertTrue(limits, found)
            self.assertTrue(set(limits) <= entries, found)

    def test_an_element_under_a_description_is_one_problem_at_its_line(self):
        def file(kinds: int) -> str:
            text = self.chain(kinds, first=" for describe")
            return (
                text.replace(
                    "describe Chain:\n", "describe Top\n\ndescribe Chain:\n", 1
                )
                + "    k0: 1\n"
            )

        self.assertEqual(self.read(file(3)), [])
        text = file(sys.getrecursionlimit())
        line = text.splitlines().index("    k0: 1") + 1
        self.assertTooDeep(text, line, "reading this element")

    def test_brackets_nested_past_the_limit_in_a_contract_are_one_problem(self):
        # Lark reads 400 brackets inside the limit of 1000, and the parser's work on
        # what Lark gives then passed it: with that limit, brackets from 331 to 490 deep
        # ended in a RecursionError there, and deeper ones already in Lark.
        depth = sys.getrecursionlimit() * 2 // 5
        text = "```contract\nlet x = " + "[" * depth + "1" + "]" * depth + "\n```\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "deep.md"))
            Path(path).write_text(text)
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["check", path])
        self.assertEqual((code, err.getvalue()), (1, ""))
        self.assertIn(f"deep.md:1: parsing this file {self.LIMIT}", out.getvalue())

    def test_a_loop_of_another_cause_is_not_taken_for_nesting(self):
        # The checker loops on a type that names itself, inside one element: the calls
        # under that element are the loop's, not the nesting's, so the error is not
        # reported as an element that nests too deep. The check of the file reports it.
        text = (
            "type A: list[A]\n\ndescribe P:\n    element e:\n        value: int\n\n"
            "e Root(x: A):\n    value: x\n"
        )
        found = self.read(text)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0][0], 1)
        self.assertTrue(found[0][1].startswith(f"checking this file {self.LIMIT}"))


if __name__ == "__main__":
    unittest.main()
