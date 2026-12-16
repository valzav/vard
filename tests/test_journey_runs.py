"""A journey that runs: the lines that state its values, and its run against the model
(docs/language-reference.md §12.3). tests/fixtures/crm holds two such journeys beside
one that states no check."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_model_scenarios import Case, crm, replaced

from vard import application, model_scenarios
from vard import model as m
from vard.journey_check import LITERAL
from vard.model_journeys import JourneyResult
from vard.parse import CompileError

MODEL = """\
describe Probe
    > A probe.

codes:
    denied        blocked
    missing_item  blocked

contract probe
    actors: staff
    default deny: denied
    events: add, rename, drop, refill, shift, clear

entity Item:
    id: int identity
    tag: text
    note: text?

state items: set[Item]
    invariant:
        all i in items:
            i.tag != "bad"

input ItemFields: Item[tag, note]

action notify(message: text)
    > Tells the staff.

describe Host:
    host stock: set[Item]
        > The items of the warehouse.
    host owner_of(id: int): text
        > The owner of an item.

event add(input: ItemFields) by staff:
    returns:
        new_id: int
        left: int = count(after.items)
        hint: text?
    ensures:
        after.items == before.items + {Item(input, id: new_id)}

event rename(id: int, tag: text) by staff:
    requires:
        exists before.items[id]  else missing_item
    ensures:
        after.items[id] == before.items[id] with (tag: tag)

event drop(id: int) by staff:
    requires:
        exists before.items[id]  else missing_item
        owner_of(id) == "staff"  else denied
    ensures:
        missing after.items[id]

event refill() by staff:
    ensures:
        after.items == stock

event shift(id: int) by staff:
    requires:
        exists before.items[id]  else missing_item
    ensures:
        missing after.items[0]
        when exists after.items[id]:
            after.items[id] == before.items[id] with (tag: "z")

event clear() by staff:
    planned "ROAD-1"
    ensures:
        after.items == {}

let pen = Item(id: 1, tag: "pen")
let cup = Item(id: 2, tag: "cup")
"""
# The line of the first line after the model.
FIRST = MODEL.count("\n") + 2
NO_CHECK = (
    "this journey has no check, so the model does not run it: give it a check, which "
    "is a `then` line under a `does` step of an event or a `sees` step with a value, "
    "or remove "
)
BLOCK = "the block that holds this line, with the colon of its step"
# Every kind of line of a journey that runs.
ALL = """\
journey "All of it" by staff:
    given items == {pen}
    given owner_of(1) == "staff"
    does add(input: ItemFields(tag: "cup")) as made:
        given new_id == 2
        then after.items == {pen, cup}
        then left == 2
        then missing hint
    sees items == {pen, cup}
    does notify("two items")
    sees items
    elsewhere "counts the warehouse":
        given stock == {cup}
    sees stock == {cup}
    does rename(id: made.new_id, tag: "mug"):
        then after.items[2].tag == "mug"
        then after.items[2] == cup with (tag: "mug")
    does drop(id: 1):
        then missing after.items[1]
    does refill():
        then after.items == {cup}
"""


def line_of(text: str) -> int:
    """The line of the model that holds `text`."""
    return next(n for n, line in enumerate(MODEL.splitlines(), 1) if text in line)


def found(journeys: str) -> list[str]:
    """The problems of the model with these lines after it, each at its line under the
    model."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "app.vard")
        path.write_text(MODEL + "\n" + journeys)
        try:
            model = application.load(str(path))
        except CompileError as e:
            return [f"+{e.line - FIRST}: {e.message}"]
        return [f"+{d.line - FIRST}: {d.message}" for d in application.check(model)]


def run(journeys: str, model: str = MODEL) -> list[JourneyResult]:
    """The runs of the journeys that stand after the model, or after another model. A
    line of the model is named as `app.vard:LINE`."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "app.vard")
        path.write_text(model + "\n" + journeys)
        result = model_scenarios.run_file(str(path))
        assert not result.problems, result.problems
        for journey in result.journeys:
            journey.reason = journey.reason.replace(f"{tmp}/", "")
            for line in journey.lines:
                line.detail = line.detail.replace(f"{tmp}/", "")
                line.sites = [site.replace(f"{tmp}/", "") for site in line.sites]
        return result.journeys


def lines(journey: JourneyResult) -> list[tuple[int, str, str]]:
    """Each line of a run that did not pass: its line under the model, its status, and
    the reason."""
    return [
        (line.line - FIRST, line.status, line.detail)
        for line in journey.lines
        if line.status != "passed"
    ]


# A model whose records have a decimal identity and a field that is a set, and whose
# host function takes a record.
RECORDS = """\
describe Records
    > Records.

codes:
    denied        blocked
    missing_item  blocked

contract records
    actors: staff
    default deny: denied
    events: drop

entity Item:
    id: decimal(8, 2) identity
    amounts: set[decimal(8, 2)]

state items: set[Item]

describe Host:
    host owner_of(item: Item): text
        > The owner of an item.

event drop(id: decimal(8, 2)) by staff:
    requires:
        exists before.items[id]  else missing_item
        owner_of(before.items[id]) == "staff"  else denied
    ensures:
        missing after.items[id]
"""

# Another root, which declares a state, a host value, and a host function under the
# names of the probe model's own.
OTHER = """\
describe Other
    > Another root.

entity External:
    id: int identity
    tag: text

state items: set[External]

host stock: set[External]
    > Another warehouse.

host owner_of(id: int): text
    > The owner there.
"""


class TheLines(unittest.TestCase):
    def test_the_parse_keeps_the_values_of_a_journey(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(MODEL + "\n" + ALL)
            model = application.load(str(path))
            self.assertEqual(application.check(model), [])
            (journey,) = model.files[str(path)].journeys
        self.assertTrue(journey.runs)
        self.assertEqual(len(journey.given), 2)
        add, sees, notify, plain, elsewhere, *_ = journey.steps
        self.assertEqual((add.named, len(add.given), len(add.then)), ("made", 1, 3))
        self.assertIsInstance(sees.value, m.SetLit)
        self.assertEqual((notify.named, notify.given, notify.then), (None, (), ()))
        self.assertIsNone(plain.value)
        self.assertEqual((len(elsewhere.given), elsewhere.then), (1, ()))
        self.assertEqual(
            [step.checks for step in journey.steps],
            [True, True, False, False, False, True, True, True, True],
        )

    def test_a_line_stands_where_its_word_allows(self):
        step = '    does rename(id: 1, tag: "x"):\n'
        for body, message in (
            (
                step + '        then after.items[1].tag == "x"\n'
                "    given items == {pen}\n",
                (
                    "+3: a `given` line of a journey stands before its first step: after "
                    "it, only a step changes the state"
                ),
            ),
            (
                '    elsewhere "waits":\n        then after.items == {}\n',
                (
                    "+2: an `elsewhere` step takes no `then` line: the model runs nothing "
                    "there; state with `given` the host value that the step changes"
                ),
            ),
            (
                step + "    sees items == {}\n",
                "+1: a block under a step holds at least one line",
            ),
            (
                (
                    '    does add(input: ItemFields(tag: "cup")):\n'
                    "        then left == 1\n        given new_id == 2\n"
                ),
                "+3: the `given` lines of a step stand before its `then` lines",
            ),
            (
                "    sees items == {}:\n        then after.items == {}\n",
                "+1: unsupported or invalid syntax: unexpected COLON ':'",
            ),
            (
                (
                    '    does add(input: ItemFields(tag: "cup")) by staff as made:\n'
                    "        given new_id == 2\n        then left == 1\n"
                ),
                "+1: unsupported or invalid syntax: unexpected AS 'as'",
            ),
        ):
            with self.subTest(message=message):
                self.assertEqual(found('journey "J" by staff:\n' + body), [message])


class AJourneyWithoutACheck(unittest.TestCase):
    def test_it_states_no_value_for_a_run(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    given items == {pen}\n"
                "    does add(acknowledge: true) as made:\n"
                "        given new_id == 2\n"
                '    elsewhere "waits":\n'
                "        given stock == {}\n"
                "    sees items\n"
            ),
            [
                (
                    f"+1: a `given` line states a value for a run; {NO_CHECK}the "
                    "`given` lines before the first step"
                ),
                "+2: add has no parameter acknowledge",
                f"+2: `as made` names a response of a run; {NO_CHECK}`as made`",
                f"+3: a `given` line states a value for a run; {NO_CHECK}{BLOCK}",
                f"+5: a `given` line states a value for a run; {NO_CHECK}{BLOCK}",
            ],
        )

    def test_each_message_names_what_to_remove(self):
        # A block that loses its lines keeps no colon, also where it is the only
        # step of the journey.
        alone = (
            'journey "J" by staff:\n'
            '    elsewhere "counts the warehouse":\n'
            "        given stock == {cup}\n"
        )
        self.assertEqual(
            found(alone),
            [f"+2: a `given` line states a value for a run; {NO_CHECK}{BLOCK}"],
        )
        self.assertEqual(
            found('journey "J" by staff:\n    elsewhere "counts the warehouse":\n'),
            ["+1: a block under a step holds at least one line"],
        )
        self.assertEqual(
            found('journey "J" by staff:\n    elsewhere "counts the warehouse"\n'), []
        )
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                '    does rename(id: 1, tag: "x")\n'
                '    elsewhere "waits"\n'
                "    sees items\n"
            ),
            [],
        )

    def test_its_argument_stays_a_literal(self):
        self.assertEqual(
            found('journey "J" by staff:\n    does add(input: ItemFields(tag: "c"))\n'),
            [f"+1: {LITERAL}"],
        )


class TheAttempt(unittest.TestCase):
    def test_a_step_gives_every_parameter(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    given items == {pen}\n"
                "    does rename(id: 1):\n"
                '        then after.items[1].tag == "x"\n'
                '    does rename(1, "x", 3)\n'
                '    does rename(id: "one", tag: "x")\n'
            ),
            [
                "+2: rename needs every parameter in a journey with a check; missing tag",
                "+4: rename takes 2 arguments, not 3",
                "+5: parameter id of rename is number, not text",
            ],
        )

    def test_an_argument_reads_the_response_of_a_step_before(self):
        add = '    does add(input: ItemFields(tag: "cap")) as '
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                '    does rename(id: made.new_id, tag: "x")\n'
                + add
                + "made:\n        given new_id == 2\n        then left == 1\n"
                '    does rename(id: made.nope, tag: "x")\n'
                "    does rename(id: 2, tag: made.new_id)\n"
                "    does rename(id: made.left, tag: made.hint)\n"
                + add
                + "made:\n        given new_id == 3\n"
                + add
                + "pen:\n        given new_id == 4\n"
                + add
                + "items:\n        given new_id == 5\n"
            ),
            [
                (
                    "+1: `made` names the response of this step or of a step after it: a "
                    "line reads a name of `as` only after its step"
                ),
                "+5: made.nope: the response of add has no field nope",
                "+6: parameter tag of rename is text, not number",
                (
                    "+7: parameter tag of rename is not optional, but `made.hint` may be "
                    "missing"
                ),
                "+8: two steps of this journey are named made",
                (
                    "+10: `as pen`: the file reads another pen; give the step a name of "
                    "its own"
                ),
                (
                    "+12: `as items`: the file reads another items; give the step a name "
                    "of its own"
                ),
            ],
        )

    def test_a_step_states_what_the_host_chooses(self):
        add = '    does add(input: ItemFields(tag: "cup")):\n'
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                + add
                + "        then left == 1\n"
                + add
                + "        given left == 1\n"
                "        given nope == 1\n"
                '        given new_id == "two"\n'
                "        given new_id == 2\n"
                "        given new_id > 3\n"
            ),
            [
                (
                    "+1: add returns new_id, which the host chooses: state it under the "
                    "step with `given new_id == VALUE`"
                ),
                (
                    "+4: add computes left, so the host does not choose it: check it with "
                    "`then left == VALUE`"
                ),
                (
                    "+5: nope is no field of the response of add; a `given` line under a "
                    "step states what the host chooses for one"
                ),
                "+6: cannot compare number with text",
                f"+7: this line states what line {FIRST + 6} states",
                (
                    "+8: write this line as FIELD == VALUE, for a field of the response "
                    "of add that the host chooses"
                ),
            ],
        )

    def test_a_step_of_an_action_takes_no_name_and_no_block(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                '    does notify("x") as told\n'
                '    does notify("x"):\n'
                "        then after.items == {}\n"
                "    sees items == {}\n"
            ),
            [
                (
                    "+1: notify is an action, and an action gives no response: remove "
                    "`as told`"
                ),
                (
                    "+3: notify is an action, and the model runs no action: a step of an "
                    "action takes no block"
                ),
            ],
        )

    def test_a_step_gives_each_parameter_once(self):
        add = (
            '    does add(input: ItemFields(tag: "cup")) as made:\n'
            "        given new_id == 2\n"
        )
        then = '        then after.items[1].tag == "x"\n'
        for call in (
            'rename(id: made.new_id, id: 1, tag: "x")',
            'rename(id: 1, id: made.new_id, tag: "x")',
            'rename(1, id: made.new_id, tag: "x")',
            'rename(id: 1, id: 1, tag: "x")',
        ):
            with self.subTest(call=call):
                self.assertEqual(
                    found(
                        'journey "J" by staff:\n    given items == {pen}\n'
                        + add
                        + f"    does {call}:\n"
                        + then
                    ),
                    ["+4: rename receives id twice"],
                )


class TheChecks(unittest.TestCase):
    def test_a_then_line_reads_the_state_after_or_the_response(self):
        reads = (
            "a `then` line reads as `ensures` reads: write after.STATE, or a field of "
            "the response of rename"
        )
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    given items == {pen}\n"
                '    does rename(id: 1, tag: "x"):\n'
                "        then before.items == {pen}\n"
                "        then after.items[1].id == 1\n"
                "        then after.items[1].tag == 5\n"
                "        then after.items[1] == cup\n"
                '        then tag == "x"\n'
            ),
            [
                f"+3: {reads}",
                "+5: cannot compare text with number",
                "+6: this record's identity is 2, not 1",
                f"+7: {reads}",
            ],
        )

    def test_a_sees_step_compares_a_state_or_a_host_value(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    sees items == 5\n"
                "    sees stock == {pen}\n"
                '    sees owner_of == "staff"\n'
            ),
            [
                "+1: items is set[Item], not number",
                "+3: owner_of takes parameters; a step sees a host value without them",
            ],
        )

    def test_a_block_under_elsewhere_states_host_values(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                '    elsewhere "waits":\n'
                "        given items == {pen}\n"
                '    elsewhere "waits":\n'
                "        given stock == {pen}\n"
                "        given stock == {cup}\n"
                '        given owner_of(1) == "staff"\n'
                "    sees stock == {pen}\n"
            ),
            [
                (
                    "+2: a `given` line under `elsewhere` states a host value: only a "
                    "step of the model changes a state"
                ),
                f"+5: this line states what line {FIRST + 4} states",
            ],
        )

    def test_two_names_of_one_state_are_one_path(self):
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    given items == {pen}\n"
                "    given Probe.items == {cup}\n"
                "    sees items == {cup}\n"
            ),
            [f"+2: this line states what line {FIRST + 1} states"],
        )

    def test_a_state_is_never_missing(self):
        missing = "items is a set, and a set is never missing: write "
        empty = "for a state that holds no record"
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    does clear():\n"
                "        then missing after.items\n"
                "        then after.Probe.items == absent\n"
                "    sees items == absent\n"
            ),
            [
                f"+2: {missing}`after.items == {{}}` {empty}",
                f"+3: {missing}`after.Probe.items == {{}}` {empty}",
                f"+4: {missing}`items == {{}}` {empty}",
            ],
        )
        self.assertEqual(
            found(
                'journey "J" by staff:\n'
                "    does clear():\n"
                "        then after.items == {}\n"
                "        then after.Probe.items == {}\n"
                "    sees items == {}\n"
            ),
            [],
        )


class OneModel(unittest.TestCase):
    def test_a_journey_with_a_check_names_the_chain_of_its_file(self):
        terms = (
            "describe Terms\n    > Another root.\n\nhost total: int\n    > A total.\n"
        )
        journeys = (
            'journey "Two roots" by staff:\n'
            "    sees Terms.total == 5\n"
            "    sees items == {}\n\n"
            'journey "Plain" by staff:\n'
            "    sees Terms.total\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "terms.vard").write_text(terms)
            path = Path(tmp, "app.vard")
            path.write_text(f'from "terms.vard" import Terms\n\n{MODEL}\n{journeys}')
            problems = [
                f"+{d.line - FIRST - 2}: {d.message}"
                for d in application.check(application.load(str(path)))
            ]
        self.assertEqual(
            problems,
            [
                (
                    "+1: Terms.total is not of this file's chain; a journey with a check "
                    "runs on one model, so each of its steps names an event, a state, or "
                    "a host value of the chain"
                )
            ],
        )

    def test_a_given_line_names_a_state_of_the_chain_of_its_file(self):
        # Another root declares a state under the name of the model's own. A world
        # holds a state under its declared name, so a line of the other root would
        # state the model's.
        foreign = 'Other.External(id: 1, tag: "pen")'
        check = "    sees items == {pen}\n"
        own = f'journey "J" by staff:\n    given Other.items == {{{foreign}}}\n{check}'
        # A line of the file is a line of each journey that runs: reported once.
        shared = (
            f"given Other.items == {{{foreign}}}\n\n"
            f'journey "J" by staff:\n{check}\njourney "K" by staff:\n{check}'
        )
        chain = (
            'journey "J" by staff:\n'
            "    given Probe.items == {pen}\n"
            '    given Host.owner_of(1) == "staff"\n'
            '    elsewhere "counts":\n        given Host.stock == {cup}\n'
            "    sees Probe.items == {pen}\n"
        )
        rule = (
            "Other.items is not of this file's chain; a journey with a check runs on "
            "one model, so a `given` line states a state of the chain"
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "other.vard").write_text(OTHER)
            path = Path(tmp, "app.vard")

            def problems(text: str) -> list[str]:
                path.write_text(f'from "other.vard" import Other\n\n{MODEL}\n{text}')
                return [
                    f"+{d.line - FIRST - 2}: {d.message}"
                    for d in application.check(application.load(str(path)))
                ]

            self.assertEqual(problems(own), [f"+1: {rule}"])
            self.assertEqual(problems(shared), [f"+0: {rule}"])
            self.assertEqual(problems(chain), [])


class TheFile(unittest.TestCase):
    SHARED = "given stock == {pen}\ngiven items == {pen}\n\n"

    def test_a_given_line_of_the_file_needs_a_journey_that_runs(self):
        self.assertEqual(
            found(self.SHARED + 'journey "J" by staff:\n    sees stock\n'),
            [
                (
                    "+0: a `given` line outside a scenario is stated by every scenario of "
                    "an event and every journey with a check in its file, and this file "
                    "has none"
                )
            ],
        )

    def test_a_journey_states_the_given_lines_of_its_file_before_its_own(self):
        (journey,) = run(
            self.SHARED + 'journey "J" by staff:\n'
            "    given items == {cup}\n"
            "    sees stock == {pen}\n"
            "    sees items == {cup}\n"
        )
        self.assertEqual((journey.result, lines(journey)), ("passed", []))


class TheRun(unittest.TestCase):
    def test_each_step_is_an_attempt_on_the_state_that_the_steps_before_left(self):
        (journey,) = run(ALL)
        self.assertEqual((journey.result, journey.reason), ("passed", ""))
        self.assertEqual([line.status for line in journey.lines], ["passed"] * 14)
        # `does notify` and `sees items` take no part: the model runs no action, and
        # the step states no value. The block under `elsewhere` is a line of the run.
        self.assertEqual((journey.steps, journey.idle), (9, 2))

    def test_a_refused_step_ends_the_run(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    does rename(id: 9, tag: "x"):\n'
            '        then after.items[9].tag == "x"\n'
            "    sees items == {pen}\n"
            "    does refill():\n"
            "        then after.items == {}\n"
        )
        at = f"app.vard:{line_of('exists before.items[id]  else missing_item')}"
        self.assertEqual(journey.result, "failed")
        self.assertEqual(
            lines(journey),
            [
                (2, "failed", f"refused missing_item at {at}"),
                (3, "not run", "its step failed"),
                (4, "not run", "a step before it failed"),
                (5, "not run", "a step before it failed"),
                (6, "not run", "a step before it failed"),
            ],
        )
        self.assertEqual(journey.lines[0].sites, [at])

    def test_a_step_whose_state_does_not_conform_fails(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    does rename(id: 1, tag: "bad"):\n'
            '        then after.items[1].tag == "bad"\n'
        )
        at = f"app.vard:{line_of('i.tag != "bad"')}"
        self.assertEqual(
            lines(journey),
            [
                (
                    2,
                    "failed",
                    f"the lines of rename give no state after the attempt: a mismatch at {at}",
                ),
                (3, "not run", "its step failed"),
            ],
        )
        self.assertEqual(journey.lines[0].sites, [at])

    def test_a_step_reads_the_host_values_that_hold_at_it(self):
        drop = "    does drop(id: 1):\n        then after.items == {}\n"
        unstated, stated, changed = run(
            'journey "Unstated" by staff:\n    given items == {pen}\n' + drop + "\n"
            'journey "Stated" by staff:\n    given items == {pen}\n'
            '    given owner_of(1) == "staff"\n' + drop + "\n"
            'journey "Changed" by staff:\n    given items == {pen}\n'
            '    given owner_of(1) == "staff"\n'
            '    elsewhere "gives the item away":\n'
            '        given owner_of(1) == "guest"\n' + drop
        )
        self.assertEqual(
            lines(unstated)[0],
            (2, "failed", "host.owner_of is required: event drop reads it"),
        )
        self.assertEqual((stated.result, lines(stated)), ("passed", []))
        at = f"app.vard:{line_of('owner_of(id) == "staff"  else denied')}"
        self.assertEqual(lines(changed)[0], (16, "failed", f"refused denied at {at}"))

    def test_after_a_check_that_fails_the_run_goes_on(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            "    sees items == {cup}\n"
            '    does rename(id: 1, tag: "x"):\n'
            '        then after.items[1].tag == "y"\n'
            '        then after.items[1].tag == "x"\n'
            '    does add(input: ItemFields(tag: "cup")) as made:\n'
            "        given new_id == 2\n"
            '        given hint == "h"\n'
            "        then left == 3\n"
            '        then hint == "h"\n'
            "        then new_id == 2\n"
            "    sees stock == {}\n"
        )
        self.assertEqual(journey.result, "failed")
        self.assertEqual(
            lines(journey),
            [
                (2, "failed", 'the model gives {"1": {"tag": "pen"}}'),
                (4, "failed", 'the model gives "x"'),
                (9, "failed", "the model gives 2"),
                (12, "failed", "no `given` line states stock before this step"),
            ],
        )
        self.assertEqual(sum(line.status == "passed" for line in journey.lines), 5)

    def test_the_model_holds_the_state_that_a_journey_starts_with(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            '    given items == {pen with (tag: "bad")}\n'
            '    does rename(id: 1, tag: "x"):\n'
            '        then after.items[1].tag == "x"\n'
            "    sees items == {}\n"
        )
        at = f"app.vard:{line_of('i.tag != "bad"')}"
        no_state = "the journey has no state to start with"
        self.assertEqual(
            lines(journey),
            [
                (
                    1,
                    "failed",
                    (
                        "the model does not hold the state that the journey starts "
                        f"with: an invariant does not hold at {at}"
                    ),
                ),
                (2, "not run", no_state),
                (3, "not run", no_state),
                (4, "not run", no_state),
            ],
        )
        self.assertEqual(journey.lines[0].sites, [at])

    def test_a_journey_is_not_run_without_a_check_or_without_a_state_after(self):
        plain, shifted = run(
            'journey "Plain" by staff:\n    does rename\n    sees items\n\n'
            'journey "Shifted" by staff:\n'
            "    given items == {pen}\n"
            "    does shift(id: 1):\n"
            "        then after.items == {pen}\n"
        )
        self.assertEqual(
            (plain.result, plain.reason, plain.lines),
            (
                "not run",
                (
                    "the journey has no check: no `then` line and no `sees` step with a "
                    "value"
                ),
                [],
            ),
        )
        self.assertEqual((shifted.result, shifted.lines), ("not run", []))
        self.assertEqual(
            shifted.reason,
            f"the model gives no state after shift: app.vard:{line_of('tag: "z"')}: "
            "event shift: what the line states of items reads the state after the "
            "event, so the state before does not determine the state after; a model "
            "step gives none",
        )

    def test_a_step_of_a_planned_event_runs(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            "    does clear():\n"
            "        then after.items == {}\n"
        )
        self.assertEqual((journey.result, lines(journey)), ("passed", []))

    def test_a_qualified_name_names_the_declaration(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given Probe.items == {pen}\n"
            "    given Host.stock == {cup}\n"
            "    sees Probe.items == {pen}\n"
            "    sees Host.stock == {cup}\n"
            '    does Probe.rename(1, "x") as renamed:\n'
            '        then after.Probe.items[1].tag == "other"\n'
            '        then after.Probe.items[1].tag == "x"\n'
            "        then after.Probe.items == {pen}\n"
            "    sees Probe.items == {}\n"
        )
        self.assertEqual(journey.result, "failed")
        self.assertEqual(
            lines(journey),
            [
                (6, "failed", 'the model gives "x"'),
                (8, "failed", 'the model gives {"1": {"tag": "x"}}'),
                (9, "failed", 'the model gives {"1": {"tag": "x"}}'),
            ],
        )
        self.assertEqual(len(journey.lines), 7)

    def test_a_check_of_an_identity_field_compares_as_keys_compare(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    does rename(1, "x"):\n'
            "        then after.items[1].id == 1\n"
            "        then after.items[1].id == 1.0\n"
            "        then after.items[1].id == 2\n"
            "    sees items == {pen}\n"
        )
        self.assertEqual(
            lines(journey),
            [
                (5, "failed", "the model gives 1"),
                (6, "failed", 'the model gives {"1": {"tag": "x"}}'),
            ],
        )

    def test_an_outside_step_changes_one_row_of_a_host_function(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen, cup}\n"
            '    given owner_of(1) == "staff"\n'
            '    given owner_of(2) == "staff"\n'
            '    elsewhere "gives item two away":\n'
            '        given owner_of(2) == "guest"\n'
            "    does drop(1):\n"
            "        then after.items == {cup}\n"
            "    does drop(2):\n"
            "        then after.items == {}\n"
        )
        at = f"app.vard:{line_of('owner_of(id) == "staff"  else denied')}"
        self.assertEqual(
            lines(journey),
            [
                (8, "failed", f"refused denied at {at}"),
                (9, "not run", "its step failed"),
            ],
        )

    def test_an_outside_step_after_a_failed_step_is_not_run(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            '    does rename(1, "x"):\n'
            "        then after.items == {}\n"
            '    elsewhere "supply arrives":\n'
            "        given stock == {cup}\n"
            "    does refill():\n"
            "        then after.items == {cup}\n"
        )
        at = f"app.vard:{line_of('exists before.items[id]  else missing_item')}"
        self.assertEqual(
            lines(journey),
            [
                (1, "failed", f"refused missing_item at {at}"),
                (2, "not run", "its step failed"),
                (3, "not run", "a step before it failed"),
                (5, "not run", "a step before it failed"),
                (6, "not run", "a step before it failed"),
            ],
        )
        self.assertEqual((journey.steps, journey.idle), (3, 0))

    def test_a_decimal_spelling_of_a_whole_number_is_an_int(self):
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    does rename(1.0, "x"):\n'
            '        then after.items[1].tag == "x"\n'
            '    does add(ItemFields(tag: "cup")):\n'
            "        given new_id == 2.0\n"
            "        then left == 2.0\n"
            "        then new_id == 2.00\n"
        )
        self.assertEqual((journey.result, lines(journey)), ("passed", []))

    def test_a_response_compares_as_the_rows_of_a_program(self):
        model = MODEL.replace(
            "        hint: text?\n", "        rates: list[Rate]\n"
        ).replace(
            "input ItemFields",
            "struct Rate:\n    amount: decimal(8, 2)\n    at: timestamp\n\n"
            "input ItemFields",
        )
        (journey,) = run(
            'journey "J" by staff:\n'
            '    does add(ItemFields(tag: "cup")):\n'
            "        given new_id == 2\n"
            '        given rates == [Rate(amount: 1.00, at: "2026-12-05T10:00:00Z")]\n'
            '        then rates == [Rate(amount: 1.0, at: "2026-12-05T05:00:00-05:00")]\n'
            '        then rates == [Rate(amount: 2.0, at: "2026-12-05T05:00:00-05:00")]\n',
            model,
        )
        self.assertEqual(
            [(line.status, line.detail) for line in journey.lines[1:]],
            [
                ("passed", ""),
                (
                    "failed",
                    'the model gives [{"amount": "1.00", "at": "2026-12-05T10:00:00Z"}]',
                ),
            ],
        )
        # A relation holds a row once, so a set holds a member once however often a
        # line writes it.
        sets = model.replace(
            "    amount: decimal(8, 2)\n    at: timestamp\n",
            "    amounts: set[decimal(8, 2)]\n",
        )
        (journey,) = run(
            'journey "J" by staff:\n'
            '    does add(ItemFields(tag: "cup")):\n'
            "        given new_id == 2\n"
            "        given rates == [Rate(amounts: {1.0, 1.00})]\n"
            "        then rates == [Rate(amounts: {1})]\n"
            "        then rates == [Rate(amounts: {1, 2})]\n",
            sets,
        )
        self.assertEqual(
            [(line.status, line.detail) for line in journey.lines[1:]],
            [
                ("passed", ""),
                ("failed", 'the model gives [{"amounts": ["1.0", "1.00"]}]'),
            ],
        )

    def test_two_spellings_of_an_argument_name_one_row_of_a_host_function(self):
        model = MODEL.replace(
            "host owner_of(id: int): text", "host owner_of(id: decimal(8, 2)): text"
        )
        (journey,) = run(
            'given owner_of(1.0) == "guest"\n\n'
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    given owner_of(1.00) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n",
            model,
        )
        self.assertEqual((journey.result, lines(journey)), ("passed", []))
        # A line of a block replaces the row that the lines before the block state.
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    given owner_of(1) == "guest"\n'
            '    elsewhere "changes hands":\n'
            '        given owner_of(1.00) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n",
            model,
        )
        self.assertEqual((journey.result, lines(journey)), ("passed", []))

    def test_a_journey_states_the_host_value_that_its_event_reads(self):
        # A snapshot holds a host value under its declared name. A host value of
        # another description may share the name, and a line that states it states
        # no value that the event reads.
        foreign = 'Other.External(id: 1, tag: "pen")'
        apart = (
            "the journey states a host value named {}, and {} reads another one of "
            "that name; a snapshot cannot tell them apart"
        )
        guarded = MODEL.replace('i.tag != "bad"', 'owner_of(i.id) != "nobody"')
        # The file holds two lines before the model.
        at = f"app.vard:{line_of('i.tag != ') + 2}"
        cases = {
            f"    given Other.stock == {{{foreign}}}\n"
            "    does refill():\n"
            "        then after.items == {pen}\n": (
                MODEL,
                [
                    (2, "failed", apart.format("stock", "event refill")),
                    (3, "not run", "its step failed"),
                ],
            ),
            '    elsewhere "counts":\n'
            f"        given Other.stock == {{{foreign}}}\n"
            "    does refill():\n"
            "        then after.items == {pen}\n": (
                MODEL,
                [
                    (3, "failed", apart.format("stock", "event refill")),
                    (4, "not run", "its step failed"),
                ],
            ),
            "    given items == {pen}\n"
            '    given Other.owner_of(1) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n": (
                MODEL,
                [
                    (3, "failed", apart.format("owner_of", "event drop")),
                    (4, "not run", "its step failed"),
                ],
            ),
            # The invariant of the state reads the host function at the start.
            "    given items == {pen}\n"
            '    given Other.owner_of(1) == "staff"\n'
            "    sees items == {pen}\n": (
                guarded,
                [
                    (
                        1,
                        "failed",
                        "the model does not hold the state that the journey starts "
                        "with: " + apart.format("owner_of", f"the invariant at {at}"),
                    ),
                    (3, "not run", "the journey has no state to start with"),
                ],
            ),
        }
        for body, (model, expected) in cases.items():
            with self.subTest(body=body), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "other.vard").write_text(OTHER)
                path = Path(tmp, "app.vard")
                path.write_text(
                    f'from "other.vard" import Other\n\n{model}\njourney "J" by staff:\n{body}'
                )
                result = model_scenarios.run_file(str(path))
                self.assertEqual(result.problems, [])
                (journey,) = result.journeys
                self.assertEqual(journey.result, "failed")
                self.assertEqual(
                    [
                        (
                            line.line - FIRST - 2,
                            line.status,
                            line.detail.replace(f"{tmp}/", ""),
                        )
                        for line in journey.lines
                        if line.status != "passed"
                    ],
                    expected,
                )

    def test_a_journey_states_a_host_value_of_a_description_that_its_file_imports(self):
        # The event reads a host function of a description of another file, and the
        # journey states its rows, at the start and in a block.
        hosts = "describe Hosts\n\ndescribe Source:\n    host valid(name: text): bool\n"
        model = MODEL.replace(
            "    > A probe.\n", '    > A probe.\nfrom "hosts.vard" import Source\n'
        ).replace(
            "        exists before.items[id]  else missing_item\n    ensures:\n"
            "        after.items[id] == before.items[id] with (tag: tag)\n",
            "        exists before.items[id]  else missing_item\n"
            "        Source.valid(tag)  else denied\n    ensures:\n"
            "        after.items[id] == before.items[id] with (tag: tag)\n",
        )
        self.assertNotEqual(model.count("Source.valid"), 0)
        journey = (
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            '    given Source.valid("mug") == false\n'
            '    elsewhere "the name is approved":\n'
            '        given Source.valid("mug") == true\n'
            '    does rename(1, "mug"):\n'
            '        then after.items[1].tag == "mug"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "hosts.vard").write_text(hosts)
            path = Path(tmp, "app.vard")
            path.write_text(f"{model}\n{journey}")
            result = model_scenarios.run_file(str(path))
            self.assertEqual(result.problems, [])
            (found,) = result.journeys
            self.assertEqual((found.result, lines(found)), ("passed", []))

    def test_the_lines_of_one_place_state_a_row_of_a_host_function_once(self):
        # Two lines that state one row in two spellings would leave the value of one
        # of them unread.
        model = MODEL.replace(
            "host owner_of(id: int): text", "host owner_of(id: decimal(8, 2)): text"
        )
        first = model.count("\n") + 2
        cases = {
            "    given items == {pen}\n"
            '    given owner_of(1.0) == "guest"\n'
            '    given owner_of(1.00) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n": (3, 2),
            "    given items == {pen}\n"
            '    given owner_of(1) == "guest"\n'
            '    elsewhere "changes hands":\n'
            '        given owner_of(1.0) == "guest"\n'
            '        given owner_of(1.00) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n": (5, 4),
        }
        for body, (line, earlier) in cases.items():
            with self.subTest(body=body), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp, "app.vard")
                path.write_text(f'{model}\njourney "J" by staff:\n{body}')
                problems = application.check(application.load(str(path)))
                self.assertEqual(
                    [(d.line - first, d.message) for d in problems],
                    [(line, f"this line states what line {first + earlier} states")],
                )

    def test_the_lines_of_a_file_state_a_row_once_beside_a_scenario(self):
        # The reader of the scenarios reports the lines of the file when the file
        # holds a scenario of an event, and so does the reader of the journey. A row
        # that the file states twice is reported once.
        model = MODEL.replace(
            "host owner_of(id: int): text", "host owner_of(id: decimal(8, 2)): text"
        )
        first = model.count("\n") + 2
        rest = (
            'journey "J" by staff:\n'
            "    given items == {pen}\n"
            "    does drop(1):\n"
            "        then after.items == {}\n\n"
            'scenario "Renames":\n'
            "    given items == {pen}\n"
            '    when rename(1, "mug") by staff\n'
            '    then after.items == {pen with (tag: "mug")}\n'
        )
        for second in ("1.00", "1.0"):
            with self.subTest(second=second), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp, "app.vard")
                path.write_text(
                    f'{model}\ngiven owner_of(1.0) == "guest"\n'
                    f'given owner_of({second}) == "staff"\n\n{rest}'
                )
                problems = application.check(application.load(str(path)))
                self.assertEqual(
                    [(d.line - first, d.message) for d in problems],
                    [(1, f"this line states what line {first} states")],
                )

    def test_two_spellings_of_a_records_identity_name_one_row(self):
        # An argument that is a record is its identity, and the identity compares as
        # the model holds it.
        first = RECORDS.count("\n") + 2
        stated = (
            'journey "J" by staff:\n'
            "    given items == {Item(id: 1, amounts: {})}\n"
            '    given owner_of(Item(id: 1.0)) == "guest"\n'
            '    given owner_of(Item(id: 1.00)) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "app.vard")
            path.write_text(f"{RECORDS}\n{stated}")
            problems = application.check(application.load(str(path)))
            self.assertEqual(
                [(d.line - first, d.message) for d in problems],
                [(3, f"this line states what line {first + 2} states")],
            )
        # The journey's own line replaces the file's line of the row.
        (journey,) = run(
            'given owner_of(Item(id: 1.0)) == "guest"\n\n'
            'journey "J" by staff:\n'
            "    given items == {Item(id: 1, amounts: {})}\n"
            '    given owner_of(Item(id: 1.00)) == "staff"\n'
            "    does drop(1):\n"
            "        then after.items == {}\n",
            RECORDS,
        )
        self.assertEqual(
            (journey.result, journey.lines and lines(journey)), ("passed", [])
        )

    def test_a_check_of_a_state_compares_a_set_as_a_set(self):
        first = RECORDS.count("\n") + 2
        (journey,) = run(
            'journey "J" by staff:\n'
            "    given items == {Item(id: 1, amounts: {1.0, 1.00})}\n"
            "    sees items == {Item(id: 1, amounts: {1})}\n"
            "    sees items == {Item(id: 1, amounts: {1.00, 1.0})}\n"
            "    sees items == {Item(id: 1, amounts: {2})}\n",
            RECORDS,
        )
        self.assertEqual(journey.result, "failed")
        self.assertEqual(
            [
                (line.line - first, line.status, line.detail)
                for line in journey.lines
                if line.status != "passed"
            ],
            [(4, "failed", 'the model gives {"1": {"amounts": ["1.0", "1.00"]}}')],
        )


JOURNEYS = "specs/journeys.vard"
MOVE = """\
    does move_customer(id: created.new_id, stage: "demo"):
        then after.customers["c1"] == ada with (stage: "demo")
"""
STRAY = """\
    does move_customer(id: "c7", stage: "demo"):
        then after.customers["c7"].stage == "demo"
"""
REFUSED = """\
FAIL  A user adds the first customer and moves it to the demo
      specs/journeys.vard:23: does move_customer(id: "c7", stage: "demo"):
          failed: refused customer_missing at specs/actions.vard:39
      specs/journeys.vard:24: then after.customers["c7"].stage == "demo"
          not run: its step failed
      1 of 4 steps takes no part in the run
"""


class TheCommand(Case):
    def test_the_journeys_of_the_crm_project_run_beside_its_scenarios(self):
        code, out = self.scenarios(crm())
        self.assertEqual(code, 0, out)
        self.assertIn(
            "specs/journeys.vard\n"
            "SKIP  A user adds a customer and moves it to the demo\n"
            "      specs/journeys.vard:4: not run: the journey has no check: no `then` "
            "line and no `sees` step with a value\n"
            "PASS  A user adds the first customer and moves it to the demo\n"
            "      1 of 4 steps takes no part in the run\n"
            "PASS  A user starts again from the seed\n",
            out,
        )
        self.assertIn(
            "\n6 of 6 scenarios pass; 16 of 16 lines pass\n"
            "2 of 2 journeys pass; 1 not run\n",
            out,
        )

    def test_a_journey_that_fails_gives_exit_1(self):
        files = replaced(crm(), JOURNEYS, MOVE, STRAY)
        code, out = self.scenarios(files, JOURNEYS)
        self.assertEqual(code, 1, out)
        self.assertIn(REFUSED, out)
        self.assertTrue(
            out.endswith(
                "\n0 of 0 scenarios pass; 0 of 0 lines pass\n"
                "1 of 2 journeys pass; 1 not run\n"
            ),
            out,
        )

    def test_a_file_needs_a_scenario_or_a_journey_with_a_check(self):
        files = crm()
        first = files[JOURNEYS].split("\nlet ada")[0]
        # The project gives the journey of such a file as not run.
        code, out = self.scenarios({**files, JOURNEYS: first})
        self.assertEqual(code, 0, out)
        self.assertIn(
            "specs/journeys.vard\nSKIP  A user adds a customer and moves it to the demo\n",
            out,
        )
        self.assertTrue(out.endswith("\n0 of 0 journeys pass; 1 not run\n"), out)
        code, out = self.scenarios({**files, JOURNEYS: first}, JOURNEYS)
        self.assertEqual(code, 2)
        self.assertIn(
            "specs/journeys.vard:1: this file holds no scenario and no journey with a "
            "check",
            out,
        )

    def test_json_gives_each_scenario_and_each_journey(self):
        files = replaced(crm(), JOURNEYS, MOVE, STRAY)
        code, out = self.scenarios(files, "--json")
        self.assertEqual(code, 1)
        found = json.loads(out)
        self.assertEqual(list(found), ["problems", "scenarios", "journeys", "unstated"])
        self.assertEqual((found["problems"], found["unstated"]), ([], []))
        self.assertEqual(len(found["scenarios"]), 6)
        self.assertEqual(
            found["scenarios"][0],
            {
                "name": "Creating a customer adds one record under the new id",
                "file": "specs/actions_scenarios.vard",
                "line": 9,
                "result": "passed",
                "lines": [],
            },
        )
        plain, refused, seed = found["journeys"]
        self.assertEqual(
            plain,
            {
                "title": "A user adds a customer and moves it to the demo",
                "file": JOURNEYS,
                "line": 4,
                "result": "not run",
                "reason": "the journey has no check: no `then` line and no `sees` "
                "step with a value",
            },
        )
        self.assertEqual(
            refused,
            {
                "title": "A user adds the first customer and moves it to the demo",
                "file": JOURNEYS,
                "line": 13,
                "story": "F2",
                "milestone": "sales/first-demo",
                "result": "failed",
                "steps": 4,
                "no_part": 1,
                "lines": [
                    {
                        "line": 23,
                        "text": 'does move_customer(id: "c7", stage: "demo"):',
                        "status": "failed",
                        "detail": "refused customer_missing at specs/actions.vard:39",
                        "sites": ["specs/actions.vard:39"],
                    },
                    {
                        "line": 24,
                        "text": 'then after.customers["c7"].stage == "demo"',
                        "status": "not run",
                        "detail": "its step failed",
                    },
                ],
            },
        )
        self.assertEqual(
            seed,
            {
                "title": "A user starts again from the seed",
                "file": JOURNEYS,
                "line": 26,
                "result": "passed",
                "steps": 2,
                "no_part": 0,
                "lines": [],
            },
        )

    def test_json_names_a_file_that_does_not_run(self):
        files = replaced(crm(), JOURNEYS, "sees customers == {ada}", "sees seed")
        code, out = self.scenarios(files, JOURNEYS, "--json")
        self.assertEqual(code, 2)
        found = json.loads(out)
        self.assertEqual(list(found), ["problems", "scenarios", "journeys"])
        self.assertEqual(
            found["problems"],
            ["specs/journeys.vard:21: seed is not a state or a host value"],
        )

    def test_json_reports_no_markdown_scenario_file(self):
        code, _, err = self.run_in(
            crm(), ".", "scenarios", "specs/actions.vard", "s.md", "--json"
        )
        self.assertEqual(code, 2)
        self.assertIn(
            "--json reports the scenarios and the journeys of .vard files", err
        )


if __name__ == "__main__":
    unittest.main()
