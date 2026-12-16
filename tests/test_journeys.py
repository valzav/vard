"""The declaration `journey` and its checks (docs/language-reference.md §12)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vard import application
from vard import model as m
from vard.journey_check import LITERAL
from vard.parse import (
    JOURNEY_CITES,
    JOURNEY_INSTRUCTION,
    MISPLACED_INSTRUCTION,
    CompileError,
    parse_model_file,
)

APP = """describe Shop
    > A shop.

codes:
    not_permitted  blocked

contract shop
    actors: staff, trainee is staff
    default deny: not_permitted
    events: add, remove

enum Color:
    red
    blue

entity Item:
    id: int identity
    name: text

state items: set[Item]

element page:
    > A page.
    content: list[element]  main

element trip:
    > An element of a kind whose name is no keyword.
    title: text  main

action notify(message: text)

describe Host:
    host today: date
        > Today.
    host owner_of(id: int): text
        > The owner of an item.

event add(name: text, color: Color, note: text?) by staff:
    ensures:
        after.items == before.items

event remove(id: int) by staff:
    ensures:
        after.items == before.items

page HomePage:
    trip "Items"
"""


def found(journeys: str) -> list[str]:
    """The problems of the shop's file with these lines after it."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "app.vard")
        path.write_text(APP + "\n" + journeys)
        try:
            model = application.load(str(path))
        except CompileError as e:
            return [f"{e.line}: {e.message}"]
        return [f"{d.line}: {d.message}" for d in application.check(model)]


# The line of the first line after the shop's file.
FIRST = APP.count("\n") + 2


def at(offset: int, message: str) -> str:
    return f"{FIRST + offset}: {message}"


class TheDeclaration(unittest.TestCase):
    def test_a_journey_with_each_kind_of_step_checks(self):
        journey = (
            'journey "Staff adds an item" by staff from HomePage:\n'
            "    > Starts with no item.\n"
            '    does add("Lamp", color: "red")\n'
            "    sees items\n"
            "    sees today\n"
            '    elsewhere "asks the supplier for a price"\n'
            '    does notify("Added") by trainee\n'
            "    does remove\n"
        )
        self.assertEqual(found(journey), [])

    def test_the_parse_keeps_the_heading_and_each_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(
                APP + '\njourney "Trip" by staff:\n    does remove by trainee\n'
                '    sees items\n    elsewhere "waits"\n'
            )
            (journey,) = parse_model_file(str(path)).journeys
        self.assertEqual(
            (journey.title, journey.actor, journey.start), ("Trip", "staff", None)
        )
        does, sees, elsewhere = journey.steps
        self.assertEqual((does.word, does.actor), ("does", "trainee"))
        assert does.call is not None
        self.assertEqual(
            (does.call.name, does.call.args, does.call.kwargs), ("remove", (), ())
        )
        self.assertEqual((sees.word, sees.name, sees.actor), ("sees", "items", None))
        self.assertEqual((elsewhere.word, elsewhere.text), ("elsewhere", "waits"))
        self.assertIsInstance(journey, m.Journey)

    def test_a_journey_needs_a_step(self):
        self.assertEqual(
            found('journey "Nothing" by staff:\n    > No step.\n'),
            [at(0, "a journey has at least one step")],
        )

    def test_instructions_stand_before_the_steps(self):
        problems = found('journey "Late" by staff:\n    does remove\n    > Too late.\n')
        self.assertEqual(problems, [at(2, JOURNEY_INSTRUCTION)])
        # A block `at` holds none, and the message holds there too.
        block = (
            'journey "Late" by staff:\n    at HomePage:\n'
            "        does remove\n        > Too late.\n"
        )
        self.assertEqual(found(block), [at(3, JOURNEY_INSTRUCTION)])
        # The `given` lines of a journey that runs stand after its instructions.
        valued = (
            'journey "Late" by staff:\n    given items == {}\n    > Too late.\n'
            "    does remove:\n        then after.items == {}\n"
        )
        self.assertEqual(found(valued), [at(2, JOURNEY_INSTRUCTION)])
        moved = (
            'journey "Late" by staff:\n    > In time.\n    given items == {}\n'
            "    does remove(id: 1):\n        then after.items == {}\n"
        )
        self.assertEqual(found(moved), [])
        # A block under a step holds none.
        under = (
            'journey "Late" by staff:\n    does remove:\n        > Too late.\n'
            "        then after.items == {}\n"
        )
        self.assertEqual(found(under), [at(2, JOURNEY_INSTRUCTION)])
        # Another declaration after a journey keeps the message of its own.
        event = (
            'journey "Trip" by staff:\n    does remove\n\n'
            "event extra(id: int) by staff:\n    ensures:\n"
            "        after.items == before.items\n    > Too late.\n"
        )
        self.assertEqual(found(event), [at(6, MISPLACED_INSTRUCTION)])
        # A title that continues on the next line is one heading.
        continued = (
            'journey "Trip\ncontinued" by staff:\n'
            '    story "F2"\n    does remove\n    > Too late.\n'
        )
        self.assertEqual(found(continued), [at(4, JOURNEY_INSTRUCTION)])
        self.assertEqual(
            found(
                'journey "Trip\ncontinued" by staff:\n'
                '    story "F2"\n    > In time.\n    does remove\n'
            ),
            [],
        )
        # An element of a kind named `journey` is no journey.
        element = (
            "element journey:\n    > A kind of element.\n"
            "    title: text  main\n    note: text?\n\n"
            'page Trips:\n    journey "Items":\n'
            '        note: "hello"\n        > Too late.\n'
        )
        self.assertEqual(found(element), [at(8, MISPLACED_INSTRUCTION)])
        # An instruction without an indent stands in no declaration.
        outside = 'journey "Late" by staff:\n    does remove\n> Too late.\n'
        self.assertEqual(found(outside), [at(2, MISPLACED_INSTRUCTION)])


class TheCitations(unittest.TestCase):
    """The lines `story` and `milestone` of a journey."""

    def journey(self, lines: str) -> m.Journey:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(APP + '\njourney "Trip" by staff:\n' + lines)
            (journey,) = parse_model_file(str(path)).journeys
        return journey

    def test_a_journey_cites_its_story_and_its_milestone(self):
        lines = (
            '    story "F2"\n'
            '    milestone "sales/first-demo"\n'
            "    > Starts with no item.\n"
            "    does remove\n"
        )
        journey = self.journey(lines)
        self.assertEqual((journey.story, journey.milestone), ("F2", "sales/first-demo"))
        self.assertEqual([step.word for step in journey.steps], ["does"])
        self.assertEqual(found('journey "Trip" by staff:\n' + lines), [])

    def test_a_journey_cites_one_of_them_or_neither(self):
        story = self.journey('    story "F2"\n    does remove\n')
        self.assertEqual((story.story, story.milestone), ("F2", None))
        milestone = self.journey('    milestone "sales/M1"\n    does remove\n')
        self.assertEqual((milestone.story, milestone.milestone), (None, "sales/M1"))
        neither = self.journey("    does remove\n")
        self.assertEqual((neither.story, neither.milestone), (None, None))

    def test_the_lines_stand_first_once_and_story_before_milestone(self):
        misplaced = {
            "a second story": '    story "F2"\n    story "F3"\n    does remove\n',
            "a second milestone": (
                '    milestone "a/1"\n    milestone "a/2"\n    does remove\n'
            ),
            "the milestone first": (
                '    milestone "a/1"\n    story "F2"\n    does remove\n'
            ),
            "after a `>` line": '    > Prose.\n    story "F2"\n    does remove\n',
            "after a step": '    does remove\n    story "F2"\n',
        }
        for name, lines in misplaced.items():
            with self.subTest(name):
                problems = found('journey "Trip" by staff:\n' + lines)
                self.assertEqual(problems, [at(2, JOURNEY_CITES)])

    def test_an_instruction_stands_after_the_lines_that_cite(self):
        late = '    story "F2"\n    does remove\n    > Prose.\n'
        self.assertEqual(
            found('journey "Trip" by staff:\n' + late), [at(3, JOURNEY_INSTRUCTION)]
        )
        # The place that the message names checks.
        moved = '    story "F2"\n    milestone "a/1"\n    > Prose.\n    does remove\n'
        self.assertEqual(found('journey "Trip" by staff:\n' + moved), [])

    def test_a_line_indented_under_a_line_that_cites_is_no_problem_of_that_line(self):
        # The problem stands at the indented line, and names the line that cites.
        indent = f"this line is indented deeper than line {FIRST + 1}, which takes no indented line"
        for name, lines in {
            "the milestone": '    story "F2"\n        milestone "a/1"\n    does remove\n',
            "a step": '    milestone "a/1"\n        does remove\n',
        }.items():
            with self.subTest(name):
                problems = found('journey "Trip" by staff:\n' + lines)
                self.assertEqual(problems, [at(2, indent)])

    def test_a_block_and_another_declaration_take_no_such_line(self):
        block = (
            'journey "Trip" by staff:\n    at HomePage:\n'
            '        milestone "a/1"\n        does remove\n'
        )
        self.assertEqual(found(block), [at(2, JOURNEY_CITES)])
        event = (
            'event extra(id: int) by staff:\n    story "F2"\n'
            "    ensures:\n        after.items == before.items\n"
        )
        self.assertEqual(found(event), [at(1, JOURNEY_CITES)])

    def test_a_text_is_not_empty_and_inserts_no_value(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    story " "\n    does remove\n'),
            [
                at(
                    1,
                    "`story` names the story that the journey serves in its text; "
                    "it is empty",
                )
            ],
        )
        self.assertEqual(
            found('journey "Trip" by staff:\n    milestone ""\n    does remove\n'),
            [
                at(
                    1,
                    "`milestone` names the milestone of a map in its text; it is empty",
                )
            ],
        )
        self.assertEqual(
            found('journey "Trip" by staff:\n    story "F{n}"\n    does remove\n'),
            [
                at(
                    1,
                    "{n} inserts a value only in an expression; "
                    "write {{ and }} for braces",
                )
            ],
        )

    def test_a_line_that_cites_is_no_step(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    story "F2"\n'),
            [at(0, "a journey has at least one step")],
        )

    def test_the_words_stay_names_everywhere_else(self):
        model = APP.replace(
            "name: text\n\nstate",
            "name: text\n    story: text?\n    milestone: text?\n\nstate",
        ).replace(
            "event remove(id: int)",
            "event remove(id: int, story: text?, milestone: text?)",
        )
        journey = (
            'journey "Trip" by staff:\n    story "F2"\n'
            '    does remove(story: "s", milestone: "m")\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(model + "\n" + journey)
            loaded = application.load(str(path))
        self.assertEqual(application.check(loaded), [])


class TheActors(unittest.TestCase):
    def test_the_heading_names_a_declared_actor(self):
        self.assertEqual(
            found('journey "Trip" by guest:\n    does remove\n'),
            [at(0, "guest is not a declared actor")],
        )

    def test_a_step_names_a_declared_actor(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    does remove by robot\n'),
            [at(1, "robot is not a declared actor")],
        )


class TheStart(unittest.TestCase):
    def test_from_names_a_declared_element(self):
        for start in ("items", "Nowhere"):
            with self.subTest(start=start):
                self.assertEqual(
                    found(f'journey "Trip" by staff from {start}:\n    does remove\n'),
                    [at(0, f"{start} is not a declared element")],
                )


class TheSteps(unittest.TestCase):
    def test_does_names_an_event_or_an_action(self):
        for name in ("items", "today", "HomePage", "nothing"):
            with self.subTest(name=name):
                self.assertEqual(
                    found(f'journey "Trip" by staff:\n    does {name}\n'),
                    [at(1, f"{name} is not an event or an action")],
                )

    def test_sees_names_a_state_or_a_host_value(self):
        for name in ("add", "notify", "HomePage", "nothing"):
            with self.subTest(name=name):
                self.assertEqual(
                    found(f'journey "Trip" by staff:\n    sees {name}\n'),
                    [at(1, f"{name} is not a state or a host value")],
                )

    def test_sees_takes_no_host_function(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    sees owner_of\n'),
            [at(1, "owner_of takes parameters; a step sees a host value without them")],
        )

    def test_elsewhere_says_what_the_actor_does(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    elsewhere ""\n'),
            [at(1, "an `elsewhere` step says what the actor does there")],
        )

    def test_a_title_names_one_journey_of_a_file(self):
        self.assertEqual(
            found(
                'journey "Trip" by staff:\n    does remove\n'
                'journey "Trip" by staff:\n    does add\n'
            ),
            [at(2, f'journey "Trip" is declared twice; first on line {FIRST}')],
        )


class TheArguments(unittest.TestCase):
    def check(self, arguments: str) -> list[str]:
        return found(f'journey "Trip" by staff:\n    does add({arguments})\n')

    def test_a_step_may_leave_parameters_out(self):
        for arguments in (
            "",
            '"Lamp"',
            'color: "blue"',
            "note: absent",
            '"Lamp", "red"',
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.check(arguments), [])

    def test_an_argument_is_a_literal(self):
        for arguments in ("today", "name: items", '"a" + "b"', "{}"):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.check(arguments), [at(1, LITERAL)])

    def test_an_argument_is_a_value_of_its_parameter(self):
        cases = {
            'color: "green"': '"green" is not a value of Color',
            "name: 1": "parameter name of add is text, not number",
            'size: "big"': "add has no parameter size",
            "name: absent": "parameter name of add cannot be absent: it is not optional",
            '"Lamp", "red", "x", "y"': "add takes 3 arguments, not 4",
            '"Lamp", name: "Desk"': "add receives name twice",
        }
        for arguments, message in cases.items():
            with self.subTest(arguments=arguments):
                self.assertEqual(self.check(arguments), [at(1, message)])

    def test_an_action_takes_its_arguments_the_same_way(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    does notify(message: 3)\n'),
            [at(1, "parameter message of notify is text, not number")],
        )


class QualifiedNames(unittest.TestCase):
    def test_a_step_and_the_start_read_a_description_qualified(self):
        terms = (
            "describe Terms\n    > Terms of another file.\n\n"
            "element page:\n    > A page.\n    content: list[element]  main\n\n"
            "action ping(message: text)\n    > Pings.\n\n"
            "host total: int\n    > A total.\n\n"
            "page OtherPage:\n    content: []\n"
        )
        journey = (
            'journey "Qualified" by staff from Terms.OtherPage:\n'
            '    does Terms.ping("done")\n'
            "    sees Terms.total\n"
            "    does Terms.ping(message: 1)\n"
            "    sees Terms.page\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "terms.vard").write_text(terms)
            path = Path(tmp, "app.vard")
            path.write_text('from "terms.vard" import Terms\n\n' + APP + "\n" + journey)
            model = application.load(str(path))
            problems = [f"{d.line}: {d.message}" for d in application.check(model)]
            (parsed,) = model.files[str(path)].journeys
        first = FIRST + 2
        self.assertEqual(
            problems,
            [
                f"{first + 3}: parameter message of Terms.ping is text, not number",
                f"{first + 4}: Terms.page is not a state or a host value",
            ],
        )
        self.assertEqual(parsed.start, "Terms.OtherPage")
        assert parsed.steps[0].call is not None
        self.assertEqual(parsed.steps[0].call.name, "Terms.ping")
        self.assertEqual(parsed.steps[1].name, "Terms.total")


class ThePlaces(unittest.TestCase):
    def test_a_block_names_the_place_of_its_steps(self):
        journey = (
            'journey "Trip" by staff:\n'
            "    does remove\n"
            "    at HomePage:\n"
            "        does add\n"
            '        elsewhere "waits"\n'
            "        sees items by trainee\n"
            "    does remove\n"
        )
        self.assertEqual(found(journey), [])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(APP + "\n" + journey)
            (parsed,) = parse_model_file(str(path)).journeys
        place = m.JourneyPlace("HomePage", FIRST + 2)
        self.assertEqual(
            [(step.word, step.at) for step in parsed.steps],
            [
                ("does", None),
                ("does", place),
                ("elsewhere", place),
                ("sees", place),
                ("does", None),
            ],
        )

    def test_a_place_is_a_declared_element(self):
        for name in ("NoPage", "items", "page"):
            with self.subTest(name=name):
                self.assertEqual(
                    found(
                        f'journey "Trip" by staff:\n    at {name}:\n'
                        "        does add\n        does remove\n"
                    ),
                    [at(1, f"{name} is not a declared element")],
                )

    def test_a_place_reads_a_description_qualified(self):
        terms = (
            "describe Terms\n    > Terms of another file.\n\n"
            "element page:\n    > A page.\n    content: list[element]  main\n\n"
            "page OtherPage:\n    content: []\n"
        )
        journey = (
            'journey "Trip" by staff:\n    at Terms.OtherPage:\n        does add\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "terms.vard").write_text(terms)
            path = Path(tmp, "app.vard")
            path.write_text('from "terms.vard" import Terms\n\n' + APP + "\n" + journey)
            model = application.load(str(path))
            (parsed,) = model.files[str(path)].journeys
        self.assertEqual(application.check(model), [])
        assert parsed.steps[0].at is not None
        self.assertEqual(parsed.steps[0].at.name, "Terms.OtherPage")

    def test_a_block_holds_a_step_and_no_block(self):
        self.assertEqual(
            found('journey "Trip" by staff:\n    at HomePage:\n    does add\n'),
            [at(1, "a block `at` holds at least one step")],
        )
        self.assertEqual(
            found(
                'journey "Trip" by staff:\n    at HomePage:\n'
                "        at HomePage:\n            does add\n"
            ),
            [at(2, "a block `at` holds no block")],
        )

    def test_a_place_takes_no_arguments_and_no_actor(self):
        for heading in ('at HomePage("x"):', "at HomePage by trainee:"):
            with self.subTest(heading=heading):
                (problem,) = found(
                    f'journey "Trip" by staff:\n    {heading}\n        does add\n'
                )
                self.assertTrue(problem.startswith(f"{FIRST + 1}: "), problem)

    def test_at_stays_a_name_outside_a_journey(self):
        model = (
            APP.replace("element trip:", "element at:")
            .replace('trip "Items"', 'at "Items"')
            .replace("name: text\n\nstate", "name: text\n    at: text?\n\nstate")
            .replace("event remove(id: int)", "event remove(id: int, at: text?)")
        )
        lines = (
            'at Place:\n    title: "A place"\n\n'
            'journey "Trip" by staff:\n    does remove(at: "x")\n'
            "    at Place:\n        does remove\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(model + "\n" + lines)
            loaded = application.load(str(path))
        self.assertEqual(application.check(loaded), [])


class TheNotation(unittest.TestCase):
    """`journey` starts a declaration at the top level of a file."""

    def test_a_top_level_element_of_a_kind_named_journey_is_no_longer_read(self):
        source = APP.replace("element trip:", "element journey:").replace(
            'trip "Items"', 'journey "Items"'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(source + '\njourney Trips:\n    title: "Trips"\n')
            with self.assertRaises(CompileError) as raised:
                application.load(str(path))
        self.assertIn("unexpected NAME 'Trips'", raised.exception.message)

    def test_an_element_line_of_that_kind_inside_an_element_still_reads(self):
        source = APP.replace("element trip:", "element journey:").replace(
            'trip "Items"', 'journey "Items"'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(source)
            model = application.load(str(path))
        self.assertEqual(application.check(model), [])


if __name__ == "__main__":
    unittest.main()
