"""The mark `planned "ITEM"`: its places, the list of `vard check`, the model without the
planned declarations, and the headings of `vard requirements`
(docs/language-reference.md §10.6)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vard import planned, project_check
from vard.cli import main
from vard.parse import (
    AFTER_PLANNED,
    CONTRACT_MARK,
    MARK_ALONE,
    MISPLACED_MARK,
    CompileError,
    parse_model_file,
    parse_text,
)

ROOT = Path(__file__).resolve().parent.parent
CRM = ROOT / "tests/fixtures/crm"

# Every place of the mark, in one file that checks.
PLACES = """describe Billing
    planned "ROAD-07"
    > Invoices of a customer.

    rule "BILL-CLOSED":
        planned "ROAD-08"
        > `send` will refuse a closed invoice.

codes:
    not_permitted  blocked

contract billing
    actors: user
    default deny: not_permitted
    events: send

type Money: decimal(15, 2)
    planned "ROAD-08"
    > An amount.

enum Status:
    planned "ROAD-08"
    open
    closed

entity Invoice:
    planned "ROAD-08"
    > One invoice.
    id: int identity
    total: Money
    status: Status
    note: text?
        planned "ROAD-09"
        > What the sender adds.

struct Line:
    planned "ROAD-08"
    text: text

state invoices: set[Invoice]
    planned "ROAD-08"

input NewInvoice: Invoice[total, status]
    planned "ROAD-08"

let open_invoices = {i in invoices where i.status == "open"}
    planned "ROAD-08"

element page:
    > A page.
    content: list[element]  main

element line:
    > A line of text.
    title: text  main

event send(id: int) by user:
    planned "ROAD-08"
    rule "BILL-CLOSED"
    > Sends the invoice.
    requires:
        exists before.invoices[id]  else not_permitted
    ensures:
        after.invoices == before.invoices

page Invoices:
    planned "ROAD-08"
    > The list of invoices.
    line "Invoices"
"""

# A file without a mark, which the tests of the built model mark part by part.
APP = """describe Shop
    > A shop.

codes:
    not_permitted  blocked

contract shop
    actors: user
    default deny: not_permitted
    events: add, tag

entity Item:
    id: int identity
    name: text
    color: text = "red"

entity Tag:
    id: int identity
    item: int

state items: set[Item]

state tags: set[Tag]

input NewTag: Tag[item]

element page:
    > A page.
    content: list[element]  main

element button:
    > A button.
    title: text  main
    sends: event

event add(name: text) by user:
    returns:
        new_id: int
    ensures:
        after.items == before.items + {Item(id: new_id, name: name)}

event tag(input: NewTag) by user:
    returns:
        new_id: int
    ensures:
        after.tags == before.tags + {Tag(input, id: new_id)}

page Home:
    button "Add":
        sends: add(name: "x")

page Tags:
    button "Tag":
        sends: tag(input: NewTag(item: 1))
"""


def run(cwd: Path, *argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    before = os.getcwd()
    os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
    finally:
        os.chdir(before)
    return code, out.getvalue(), err.getvalue()


def problems(files: dict[str, str], entry: str = "app.vard") -> list[str]:
    """The problems of `vard check` on entry, without the rules of descriptions."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text)
        before = os.getcwd()
        os.chdir(tmp)
        try:
            _, diagnostics = project_check.read_model(entry, None, None)
        except CompileError as e:
            return [f"{e.file}:{e.line}: {e.message}"]
        finally:
            os.chdir(before)
    return [str(d) for d in diagnostics]


def marked(source: str, under: str, item: str = "ROAD-07") -> str:
    """The source with a mark under each of these lines, at the indentation of the
    line's block."""
    for line in under.splitlines():
        assert source.count(line + "\n") == 1, line
        indent = " " * (len(line) - len(line.lstrip()) + 4)
        source = source.replace(line + "\n", f'{line}\n{indent}planned "{item}"\n')
    return source


def parse_problem(text: str) -> tuple[int, str]:
    with contextlib.suppress(CompileError):
        parse_model_file("x.vard", text)
        raise AssertionError("the file parses")
    try:
        parse_model_file("x.vard", text)
    except CompileError as e:
        return e.line, e.message
    raise AssertionError


class Places(unittest.TestCase):
    def test_every_place_parses_and_checks(self):
        self.assertEqual(problems({"app.vard": PLACES}), [])

    def test_the_marks_of_a_file_in_its_order(self):
        source = parse_model_file("app.vard", PLACES)
        self.assertEqual(
            [str(mark) for mark in planned.marks([source])],
            [
                "app.vard:2: ROAD-07 describe Billing",
                'app.vard:6: ROAD-08 rule "BILL-CLOSED"',
                "app.vard:18: ROAD-08 type Money",
                "app.vard:22: ROAD-08 enum Status",
                "app.vard:27: ROAD-08 entity Invoice",
                "app.vard:33: ROAD-09 field Invoice.note",
                "app.vard:37: ROAD-08 struct Line",
                "app.vard:41: ROAD-08 state invoices",
                "app.vard:44: ROAD-08 input NewInvoice",
                "app.vard:47: ROAD-08 let open_invoices",
                "app.vard:58: ROAD-08 event send",
                "app.vard:67: ROAD-08 element Invoices",
            ],
        )

    def test_a_field_of_a_group_takes_the_mark(self):
        source = parse_model_file(
            "x.vard",
            "describe X\n\nentity E:\n    id: int identity\n    group g:\n"
            '        a: int\n            planned "A"\n',
        )
        self.assertEqual(
            [str(mark) for mark in planned.marks([source])], ["x.vard:7: A field E.a"]
        )

    def test_a_mark_out_of_its_place_is_a_problem(self):
        head = "describe X\n    > A file.\n\n"
        cases = {
            "after the `>` lines of an event": (
                'event e() by u:\n    > Note.\n    planned "A"\n',
                6,
            ),
            "second under an element": ('page W:\n    tabs: x\n    planned "A"\n', 6),
            "inside an element": ('page W:\n    tabs:\n        planned "A"\n', 6),
            "under a scenario": (
                'scenario "s":\n    planned "A"\n    when e()\n    then admitted\n',
                5,
            ),
            "under a journey": (
                'journey "s" by u:\n    planned "A"\n    does e()\n',
                5,
            ),
            "under a field of a struct": (
                'struct S:\n    a: int\n        planned "A"\n',
                6,
            ),
            "second under a struct": ('struct S:\n    a: int\n    planned "A"\n', 6),
            "second under an enum": ('enum S:\n    a\n    planned "A"\n', 6),
            "under a field of an enum's value": (
                'enum S:\n    a:\n        x: int\n            planned "A"\n',
                7,
            ),
            "under a code": ('codes:\n    bad denied\n        planned "A"\n', 6),
            "under a group": (
                (
                    'entity E:\n    id: int identity\n    group g:\n        planned "A"\n'
                    "        a: int\n"
                ),
                7,
            ),
            "under `describe NAME:`": ('describe Y:\n    planned "A"\n', 5),
            "under an entry of a description": (
                'describe Y:\n    host h: int\n        planned "A"\n',
                6,
            ),
            "under a `given` line": ('given x == 1\n    planned "A"\n', 5),
            "at the top of a file": ('planned "A"\n', 4),
        }
        for name, (text, line) in cases.items():
            with self.subTest(name):
                self.assertEqual(parse_problem(head + text), (line, MISPLACED_MARK))
        self.assertEqual(
            parse_problem('from "a.vard" import b\n    planned "A"\n'),
            (2, MISPLACED_MARK),
        )

    def test_a_mark_alone_under_a_declaration_that_needs_lines(self):
        for text in (
            'describe X\n    rule "A-B":\n        planned "A"\n',
            'describe X\n\nentity E:\n    planned "A"\n',
            'describe X\n\npage P:\n    planned "A"\n',
        ):
            with self.subTest(text):
                line = text.count("\n")
                self.assertEqual(parse_problem(text), (line, MARK_ALONE))

    def test_a_mark_names_its_item(self):
        line, message = parse_problem('describe X\n\nstate s: int\n    planned ""\n')
        self.assertEqual(line, 4)
        self.assertIn("it is empty", message)
        line, message = parse_problem('describe X\n\nstate s: int\n    planned "{a}"\n')
        self.assertEqual(line, 4)
        self.assertIn("inserts a value only in an expression", message)

    def test_a_mark_and_its_text_stand_on_one_line(self):
        for text in (
            '"ROAD\n        07"',
            '"ROAD\n        #07"',
            '"ROAD\n\n        07"',
        ):
            with self.subTest(text):
                source = f"describe X\n    planned {text}\n    > Prose.\n"
                self.assertEqual(
                    parse_problem(source),
                    (2, "the mark `planned` and its text stand on one line"),
                )

    def test_a_first_line_of_an_element_that_starts_with_the_word(self):
        text = "describe X\n\npage P:\n    planned: true\n"
        self.assertEqual(parse_problem(text), (4, AFTER_PLANNED))

    def test_a_contract_takes_no_mark(self):
        for body in (
            'entity Report:\n    planned "A"\n    path: text\n',
            'entity Report:\n    path: text\n        planned "A"\n',
            'let limit = 3\n    planned "A"\n',
            'codes:\n    bad denied\n        planned "A"\n',
        ):
            with self.subTest(body):
                text = f"# A skill\n\n```contract\ncontract c\n    actors: a\n    default deny: no\n\n{body}```\n"
                with self.assertRaises(CompileError) as raised:
                    parse_text(text, "skill.md")
                self.assertEqual(raised.exception.message, CONTRACT_MARK)


class Names(unittest.TestCase):
    """`planned` stays a name wherever the mark cannot stand, and where a colon or the
    end of the line tells a field or an enum value from the mark."""

    def test_the_word_as_a_name(self):
        source = """describe X
    > A file.

codes:
    not_permitted  blocked

contract c
    actors: user
    default deny: not_permitted
    events: plan

enum Phase:
    planned
    done, label "Done"

enum Step:
    planned, label "Planned"
    built

entity Task:
    planned: bool = false
    id: int identity
    phase: Phase

struct Later:
    planned: text

state tasks: set[Task]

let planned_tasks = count(tasks)

element page:
    > A page.
    content: list[element]  main
    planned: bool?

element note:
    > A note.
    title: text  main

event plan(planned: bool) by user:
    ensures:
        after.tasks == {t in before.tasks where t.planned == planned}

page Tasks:
    note "Tasks"
    planned: true

page Other:
    > Prose stands first, so the next line is a line of the element.
    planned: true
    note "Other"
"""
        self.assertEqual(problems({"app.vard": source}), [])
        self.assertEqual(planned.marks([parse_model_file("app.vard", source)]), [])

    def test_the_word_as_the_name_of_a_kind(self):
        source = """describe X
    > A file.

element page:
    > A page.
    content: list[element]  main

element planned:
    > An element of a kind that has the word as its name.
    title: text  main
    wide: bool?

page Tasks:
    > What is planned.
    planned "Soon", wide
    planned:
        title: "Later"
"""
        self.assertEqual(problems({"app.vard": source}), [])

    def test_a_line_of_an_element_that_reads_as_the_mark(self):
        text = (
            "describe X\n\nelement page:\n    content: list[element]  main\n\n"
            'element planned:\n    text: text  main\n\npage P:\n    > A page.\n    planned "Soon"\n'
        )
        self.assertEqual(parse_problem(text), (11, MISPLACED_MARK))


class Covered(unittest.TestCase):
    def test_a_mark_under_a_mark_names_another_item(self):
        source = marked(marked(APP, "describe Shop"), "event add(name: text) by user:")
        self.assertEqual(
            problems({"app.vard": source}),
            [
                (
                    'app.vard:38: the mark repeats "ROAD-07" of the mark on line 2, which '
                    "covers this declaration; a mark under a mark names another item"
                )
            ],
        )
        other = marked(
            marked(APP, "describe Shop"), "event add(name: text) by user:", "ROAD-09"
        )
        self.assertEqual(problems({"app.vard": other}), [])

    def test_a_field_repeats_the_item_of_its_entity_or_of_its_file(self):
        for above in ("entity Item:", "describe Shop"):
            with self.subTest(above):
                source = marked(marked(APP, above), '    color: text = "red"')
                found = problems({"app.vard": source})
                self.assertEqual(len(found), 1, found)
                self.assertIn('the mark repeats "ROAD-07"', found[0])


class Built(unittest.TestCase):
    """The model without the planned declarations must check by itself."""

    def not_planned(self, source: str) -> list[str]:
        found = problems({"app.vard": source})
        for problem in found:
            self.assertIn(planned.NOT_PLANNED, problem)
        return [p.replace(planned.NOT_PLANNED, "") for p in found]

    def test_a_feature_with_every_part_marked_checks(self):
        source = marked(
            APP,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        self.assertEqual(problems({"app.vard": source}), [])

    def test_a_file_whose_description_is_marked_checks(self):
        self.assertEqual(problems({"app.vard": marked(APP, "describe Shop")}), [])

    def test_a_marked_field_with_a_default(self):
        source = marked(APP, '    color: text = "red"')
        self.assertEqual(problems({"app.vard": source}), [])

    def test_an_event_that_reads_a_marked_field(self):
        source = marked(APP, '    color: text = "red"').replace(
            "Item(id: new_id, name: name)",
            'Item(id: new_id, name: name, color: "blue")',
        )
        self.assertEqual(
            self.not_planned(source), ["app.vard:41: Item has no field color"]
        )

    def test_a_state_of_a_marked_entity(self):
        source = marked(
            APP,
            "entity Tag:\ninput NewTag: Tag[item]\nevent tag(input: NewTag) by user:\n"
            "page Tags:",
        )
        self.assertEqual(self.not_planned(source), ["app.vard:24: undeclared type Tag"])

    def test_an_input_of_a_marked_entity(self):
        source = marked(
            APP,
            "entity Tag:\nstate tags: set[Tag]\nevent tag(input: NewTag) by user:\n"
            "page Tags:",
        )
        self.assertEqual(
            self.not_planned(source),
            ["app.vard:27: input NewTag projects undeclared Tag"],
        )

    def test_an_element_that_sends_a_marked_event(self):
        source = marked(APP, "event tag(input: NewTag) by user:")
        self.assertEqual(self.not_planned(source), ["app.vard:55: tag is not an event"])

    def test_a_contract_whose_events_are_all_marked(self):
        source = marked(
            APP,
            "event add(name: text) by user:\nevent tag(input: NewTag) by user:\n"
            "page Home:\npage Tags:",
        )
        self.assertEqual(problems({"app.vard": source}), [])

    def test_a_scenario_of_a_marked_event_is_left_out(self):
        scenario = (
            '\nscenario "A tag is kept":\n    given items == {Item(id: 1, name: "a")}\n'
            "    given tags == {}\n    when tag(input: NewTag(item: 1)) by user\n"
            "    then new_id == 7\n"
        )
        source = marked(
            APP + scenario,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        self.assertEqual(problems({"app.vard": source}), [])

    def test_a_scenario_of_a_marked_event_keeps_no_field_of_its_item(self):
        # The field and the event are of one item, and the event has a scenario.
        scenario = (
            '\nscenario "A tag is kept":\n    given items == {Item(id: 1, name: "a")}\n'
            "    given tags == {}\n    when tag(input: NewTag(item: 1)) by user\n"
            "    then new_id == 7\n"
        )
        source = marked(
            APP + scenario,
            '    color: text = "red"\nentity Tag:\nstate tags: set[Tag]\n'
            "input NewTag: Tag[item]\nevent tag(input: NewTag) by user:\npage Tags:",
        ).replace(
            "Item(id: new_id, name: name)",
            'Item(id: new_id, name: name, color: "blue")',
        )
        self.assertEqual(len(self.not_planned(source)), 1)
        self.assertIn("Item has no field color", self.not_planned(source)[0])

    def test_a_scenario_of_a_built_event_states_no_marked_state(self):
        scenario = (
            '\nscenario "An item is kept":\n    given items == {}\n'
            '    given tags == {}\n    when add(name: "a") by user\n'
            "    then new_id == 7\n"
        )
        source = marked(
            APP + scenario,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        found = self.not_planned(source)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("app.vard:63: "), found)

    def test_the_given_lines_of_a_file_go_with_its_last_scenario_of_an_event(self):
        scenario = (
            "\ngiven items == {}\n"
            '\nscenario "A tag is kept":\n    given tags == {}\n'
            "    when tag(input: NewTag(item: 1)) by user\n    then new_id == 7\n"
        )
        source = marked(
            APP + scenario,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        self.assertEqual(problems({"app.vard": source}), [])
        # While a scenario of a built event stays, a `given` line states no marked state.
        stays = (
            '\nscenario "An item is kept":\n    when add(name: "a") by user\n'
            "    then new_id == 7\n"
        )
        source = marked(
            APP + scenario.replace("given items == {}", "given tags == {}", 1) + stays,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        found = self.not_planned(source)
        self.assertEqual(found, ["app.vard:61: `tags` is not in scope"])

    def test_an_entity_keeps_a_field_without_a_mark(self):
        source = (
            'describe App\n\nentity E:\n    id: int identity\n        planned "KEY"\n\n'
            "state rows: set[E]\n"
        )
        self.assertEqual(
            self.not_planned(source),
            [
                (
                    "app.vard:3: entity E declares no fields; mark the entity in place of "
                    "each of its fields"
                )
            ],
        )

    def test_a_journey_may_take_a_step_of_a_marked_event(self):
        journey = '\njourney "Tagging" by user from Home:\n    does add\n    does tag\n'
        source = marked(
            APP + journey,
            "entity Tag:\nstate tags: set[Tag]\ninput NewTag: Tag[item]\n"
            "event tag(input: NewTag) by user:\npage Tags:",
        )
        self.assertEqual(problems({"app.vard": source}), [])

    def test_an_import_of_a_marked_name(self):
        data = (
            "describe Data\n\nentity Item:\n    id: int identity\n\n"
            'entity Note:\n    planned "ROAD-07"\n    id: int identity\n\n'
            "state items: set[Item]\n"
        )
        uses = (
            'from "data.vard" import Item, Note\n\ndescribe Uses\n\n'
            "state more: set[Item]\n\n"
        )
        ok = uses + 'state notes: set[Note]\n    planned "ROAD-07"\n'
        self.assertEqual(problems({"data.vard": data, "app.vard": ok}), [])
        bad = uses + "state notes: set[Note]\n"
        found = problems({"data.vard": data, "app.vard": bad})
        self.assertEqual(
            found, [f"app.vard:7: {planned.NOT_PLANNED}undeclared type Note"]
        )

    def test_a_citation_of_a_marked_rule(self):
        head = (
            'describe Shop\n    rule "SHOP-ADD":\n        planned "ROAD-07"\n'
            "        > `add` will refuse a name that an item has.\n"
        )
        source = APP.replace("describe Shop\n    > A shop.\n", head)
        cited = source.replace(
            "event add(name: text) by user:\n",
            'event add(name: text) by user:\n    rule "SHOP-ADD"\n',
        )
        found = self.not_planned(cited)
        self.assertEqual(len(found), 1, found)
        self.assertIn("SHOP-ADD", found[0])
        both = cited.replace(
            'by user:\n    rule "SHOP-ADD"\n',
            'by user:\n    planned "ROAD-07"\n    rule "SHOP-ADD"\n',
        ).replace("page Home:\n", 'page Home:\n    planned "ROAD-07"\n')
        self.assertEqual(problems({"app.vard": both}), [])
        self.assertEqual(problems({"app.vard": source}), [])


class Listed(unittest.TestCase):
    """`vard check` lists the marks, in text and in `--json`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crm = Path(tmp.name, "crm")
        shutil.copytree(CRM, self.crm)
        data = self.crm / "specs/data.vard"
        data.write_text(
            marked(data.read_text(), "state customers: set[Customer]", "ROAD-08")
        )
        actions = self.crm / "specs/actions.vard"
        text = marked(
            actions.read_text(), 'describe CrmActions as CrmData from "data.vard"'
        )
        actions.write_text(text)

    LIST = (
        "planned: 2\n"
        "   specs/actions.vard:6: ROAD-07 describe CrmActions\n"
        "   specs/data.vard:27: ROAD-08 state customers\n"
    )

    def test_a_file_lists_the_marks_of_the_files_that_it_reads(self):
        for path in (self.crm / "specs").glob("*.vard"):
            if path.name not in ("crm.vard", "data.vard", "actions.vard"):
                path.unlink()
        code, out, _ = run(self.crm, "check", "specs/actions.vard")
        self.assertEqual(code, 0, out)
        self.assertIn(self.LIST + "problems: 0\n", out)
        code, out, _ = run(self.crm, "check", "specs/actions.vard", "--json")
        self.assertEqual(
            json.loads(out),
            {
                "problems": [],
                "planned": [
                    {
                        "file": "specs/actions.vard",
                        "line": 6,
                        "kind": "describe",
                        "name": "CrmActions",
                        "item": "ROAD-07",
                    },
                    {
                        "file": "specs/data.vard",
                        "line": 27,
                        "kind": "state",
                        "name": "customers",
                        "item": "ROAD-08",
                    },
                ],
            },
        )

    def test_a_project_lists_the_marks_of_its_files_beside_its_problems(self):
        code, out, _ = run(self.crm, "check")
        self.assertEqual(code, 1, out)
        self.assertIn(self.LIST + "problems: ", out)
        self.assertIn(planned.NOT_PLANNED, out)
        code, out, _ = run(self.crm, "check", "--json")
        found = json.loads(out)
        self.assertEqual(
            [(p["file"], p["line"], p["item"]) for p in found["planned"]],
            [("specs/actions.vard", 6, "ROAD-07"), ("specs/data.vard", 27, "ROAD-08")],
        )
        self.assertTrue(found["problems"])

    def test_a_file_without_a_mark_prints_no_list(self):
        code, out, _ = run(CRM, "check", "specs/actions.vard")
        self.assertEqual(code, 0, out)
        self.assertNotIn("planned:", out)


class Requirements(unittest.TestCase):
    """A heading names the item of a mark that stands outside the printed text."""

    def printed(self, files: dict[str, str], entry: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            code, out, err = run(Path(tmp), "requirements", entry)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_the_heading_of_a_file_of_the_chain(self):
        files = {
            "top.vard": 'describe Top\n    planned "ROAD-07"\n    > Top prose.\n',
            "low.vard": 'describe Low as Top from "top.vard"\n\nlet m = 1\n',
        }
        self.assertEqual(
            self.printed(files, "low.vard"),
            '== top.vard (chain; planned "ROAD-07")\n'
            'describe Top\n    planned "ROAD-07"\n    > Top prose.\n\n'
            '== low.vard (chain)\ndescribe Low as Top from "top.vard"\n\nlet m = 1\n',
        )

    def test_the_heading_of_a_declaration_of_a_marked_file(self):
        other = (
            'describe Other\n    planned "ROAD-07"\n\n'
            "codes:\n    bad  blocked\n\n"
            "entity Order:\n    id: int identity\n\n"
            'entity Late:\n    planned "ROAD-09"\n    id: int identity\n'
        )
        files = {
            "other.vard": other,
            "app.vard": 'from "other.vard" import Order, Late, bad\n\ndescribe App\n\n'
            "state orders: set[Order]\n\nstate late: set[Late]\n",
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            '== other.vard:7 Order (imported by app.vard; planned "ROAD-07")\n'
            "entity Order:\n    id: int identity\n",
            out,
        )
        # A mark of its own stands in the text, and a code takes none.
        self.assertIn(
            "== other.vard:10 Late (imported by app.vard)\n"
            'entity Late:\n    planned "ROAD-09"\n',
            out,
        )
        self.assertIn("== other.vard:5 bad (imported by app.vard)\n", out)

    def test_a_description_printed_without_its_terms_keeps_its_mark(self):
        kit = (
            'describe Kit\n    planned "ROAD-07"\n    > Prose of the kit.\n\n'
            "element page:\n    > A page.\n    content: list[element]  main\n\n"
            "element note:\n    > A note.\n    text: text  main\n"
        )
        files = {
            "kit.vard": kit,
            "app.vard": 'from "kit.vard" import page\n\ndescribe App\n\npage Home:\n    > Home.\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            "== kit.vard:1 Kit prose (imported by app.vard)\n"
            'describe Kit\n    planned "ROAD-07"\n    > Prose of the kit.\n',
            out,
        )


if __name__ == "__main__":
    unittest.main()
