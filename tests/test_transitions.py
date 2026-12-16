"""`transition:` under a state (docs/language-reference.md §4.8): what every transition
keeps. Its lines read the state before and the state after an event. `vard check` reads
them, and the check of a transition judges them on an admitted attempt. An event keeps
no line of a section `transition NAME:` that it names with `breaks` (§4.11). Each event
of tests/scenarios/transitions.vard keeps the lines that bind it; these tests check
transitions of those events, as they stand and with one line changed."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from test_project import ProjectCase

SUITE = Path(__file__).parent / "scenarios" / "transitions.vard"
STAYS_CLOSED = "                closed(after.tickets[t.id])\n"
REPLIES_NEVER_FALL = "            after.tickets[t.id].replies >= t.replies\n"
LEAVES_A_STUB = "            exists after.stubs[t.id]\n"
NOT_CLOSED = "        not closed(t)  else ticket_closed\n"
NO_FEWER_REPLIES = "        replies >= t.replies  else fewer_replies\n"
WRITES_A_STUB = "        after.stubs[id] == Stub(id: id, replies: t.replies)\n"
BREAKS = "    breaks tickets.closed_stays_closed\n"
OPENS_AGAIN = '        after.tickets[id] == t with (status: "open")\n'
MODEL = "desk.vard"

# A model whose line of `transition:` no state keeps without a change.
COUNTER = """\
describe Counter

codes:
    not_permitted  blocked
    too_far        blocked

contract counter
    actors: staff
    default deny: not_permitted
    events: step

entity Count:
    id: int identity
    n: int

state counts: set[Count]
    transition:
        all c in before.counts:
            after.counts[c.id].n? > c.n

event step(id: int, n: int) by staff:
    requires:
        n <= 10  else too_far
    ensures:
        after.counts[id] == Count(id: id, n: n)
"""


# A state with the name of an imported description, which has a `let` with the name of
# the state's section.
NAMESAKE = """\
from "data.vard" import Data

describe Probe

codes:
    denied  blocked

contract probe
    actors: agent
    default deny: denied
    events: skip

entity Item:
    id: int identity

state Data: set[Item]
    transition fixed:
        count(after.Data) > count(before.Data)

event skip() by agent:
    breaks Data.fixed
"""
FIXED = """\
describe Data

let fixed = true
"""


def suite(*changes: tuple[str, str]) -> dict[str, str]:
    """The suite, with lines of it changed."""
    text = SUITE.read_text()
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return {MODEL: text}


def line_of(files: dict[str, str], line: str, model: str = MODEL) -> str:
    """The site of a line of a model, as a result names it."""
    lines = files[model].splitlines(keepends=True)
    return f"{model}:{lines.index(line) + 1}"


def with_lines(*lines: str) -> dict[str, str]:
    """The suite with other lines under `transition:` of its state `stubs`."""
    text = SUITE.read_text()
    start = text.index("        # The archive loses no stub.\n")
    end = text.index("event open_ticket")
    written = "".join(f"        {line}\n" for line in lines)
    return {MODEL: text[:start] + written + "\n" + text[end:]}


class Check(ProjectCase):
    def problems(self, files: dict[str, str]) -> list[str]:
        _, out, err = self.run_in(files, ".", "check", MODEL)
        found = [line.strip() for line in (out + err).splitlines()]
        return [line.split(": ", 1)[1] for line in found if line.startswith(MODEL)]

    def test_the_suite_has_no_problem(self):
        self.assertEqual(self.problems(suite()), [])

    def test_a_line_names_the_state_before_or_the_state_after(self):
        self.assertEqual(
            self.problems(with_lines("count(stubs) >= 0")),
            ["`stubs` is a state: in `transition:`, write before.stubs or after.stubs"],
        )

    def test_a_line_reads_nothing_of_an_event(self):
        # The lines bind every event, so they read no actor and no parameter.
        lines = (
            ("actor is agent", "actor"),
            ("actor may open_ticket", "actor"),
            ("id > 0", "id"),
        )
        for line, name in lines:
            with self.subTest(line=line):
                self.assertEqual(
                    self.problems(with_lines(line)), [f"`{name}` is not in scope"]
                )

    def test_a_line_binds_no_name_of_a_state_around_an_event(self):
        # `after.replies` would read the item for the check and the state for the
        # evaluator.
        for name in ("before", "after"):
            lines = (f"all {name} in before.stubs:", f"    {name}.replies >= 0")
            said = (
                f"`{name}` names the state {name} an event; a local name may not "
                "take it"
            )
            with self.subTest(name=name):
                self.assertIn(said, self.problems(with_lines(*lines)))

    def test_a_line_binds_no_name_of_the_actor(self):
        # The evaluator reads `actor` as the actor of the attempt, so the verdict
        # would differ with the actor.
        lines = ("all actor in before.stubs:", "    actor.replies >= 0")
        said = "`actor` names the actor of an event; a local name may not take it"
        self.assertEqual(self.problems(with_lines(*lines)), [said])

    def test_a_line_judges_no_attempt(self):
        said = "a line of `transition:` judges no attempt: it reads no actor"
        for line in (
            "open_ticket(1) admitted",
            "open_ticket(1) contributes ticket_taken",
        ):
            with self.subTest(line=line):
                self.assertIn(said, self.problems(with_lines(line)))

    def test_a_line_names_no_code(self):
        line = "count(after.stubs) >= count(before.stubs)  else ticket_open"
        said = "a line of `transition:` names no code; a violation is an implementation mismatch"
        self.assertEqual(self.problems(with_lines(line)), [said])

    def test_a_record_of_the_state_before_may_be_gone_after_the_event(self):
        # An event may remove any record, so the record of the state before
        # establishes none of the state after, as it does in an event that states
        # the state whole (§5.3).
        (problem,) = self.problems(
            with_lines(
                "all s in before.stubs:", "    after.stubs[s.id].replies == s.replies"
            )
        )
        self.assertIn("`after.stubs[s.id]` may be missing", problem)

    def test_a_line_states_no_record(self):
        # In `ensures:` the line would state the record at 1, and read no record.
        problems = self.problems(with_lines("after.stubs[1] == before.stubs[1]"))
        self.assertEqual(len(problems), 2, problems)
        self.assertIn("`after.stubs[1]` may be missing", problems[0])
        self.assertIn("`before.stubs[1]` may be missing", problems[1])

    def test_the_section_stands_after_the_invariant(self):
        ordered = with_lines("count(after.stubs) >= count(before.stubs)")
        text = ordered[MODEL]
        section = "    transition:\n        count(after.stubs) >= count(before.stubs)\n"
        invariant = "    invariant:\n        count(stubs) >= 0\n"
        self.assertEqual(text.count(section), 1)
        after = {MODEL: text.replace(section, invariant + section)}
        self.assertEqual(self.problems(after), [])
        before = {MODEL: text.replace(section, section + invariant)}
        code, out, err = self.run_in(before, ".", "check", MODEL)
        self.assertNotEqual(code, 0, out + err)

    def test_the_words_stay_names(self):
        # `transition` and `breaks` as a field, a parameter, and a part of a path.
        for word in ("transition", "breaks"):
            files = suite(
                (
                    "    replies: int where value >= 0\n",
                    f"    {word}: int where value >= 0\n",
                ),
                (
                    REPLIES_NEVER_FALL,
                    f"            after.tickets[t.id].{word} >= t.{word}\n",
                ),
                ("replies: 0)", f"{word}: 0)"),
                (
                    "event reply(id: int, replies: int)",
                    f"event reply(id: int, {word}: int)",
                ),
                (
                    NO_FEWER_REPLIES,
                    f"        {word} >= t.{word}  else fewer_replies\n",
                ),
                ("t with (replies: replies)", f"t with ({word}: {word})"),
                ("replies: t.replies)", f"replies: t.{word})"),
                ("        t.replies > 0  else", f"        t.{word} > 0  else"),
            )
            with self.subTest(word=word):
                self.assertEqual(self.problems(files), [])

    def test_a_state_has_one_section_of_a_name(self):
        named = "    transition closed_stays_closed:\n"
        lines = "        count(after.tickets) >= 0\n"
        again = "state stubs: set[Stub]\n"
        files = suite((again, named + lines + again))
        self.assertEqual(
            self.problems(files),
            ["tickets has a section `transition closed_stays_closed:` already"],
        )
        files = suite((again, "    transition:\n" + lines + again))
        unnamed = (
            "tickets has a `transition:` without a name already: write the lines "
            "under it, or give this section a name"
        )
        self.assertEqual(self.problems(files), [unnamed])

    def test_breaks_names_a_section_with_a_name_of_a_state(self):
        no_section = (
            "{state} has no section `transition {name}:`; an event breaks the lines "
            "of a section with a name alone"
        )
        no_state = (
            "`{state}` is no state: `breaks` names a section of a state, as STATE.NAME"
        )
        twice = "reopen names tickets.closed_stays_closed twice in `breaks`"
        cases = (
            (
                "    breaks tickets.stays\n",
                no_section.format(state="tickets", name="stays"),
            ),
            # The section of `stubs` has no name, so no event breaks its lines.
            (
                "    breaks stubs.transition\n",
                no_section.format(state="stubs", name="transition"),
            ),
            (
                "    breaks Ticket.closed_stays_closed\n",
                no_state.format(state="Ticket"),
            ),
            (
                "    breaks desk.tickets.closed_stays_closed\n",
                no_state.format(state="desk.tickets"),
            ),
            (BREAKS + BREAKS, twice),
        )
        for line, problem in cases:
            with self.subTest(line=line):
                self.assertEqual(self.problems(suite((BREAKS, line))), [problem])

    def test_requirements_read_the_state_of_breaks_and_not_its_section(self):
        # `Data.fixed` is the section `fixed` of the state `Data`, and no `fixed`
        # of the description `Data`.
        files = {MODEL: NAMESAKE, "data.vard": FIXED}
        self.assertEqual(self.problems(files), [])
        code, out, err = self.run_in(files, ".", "requirements", MODEL)
        self.assertEqual(code, 0, err)
        self.assertNotIn("fixed (read by", out)

    def test_breaks_stands_before_the_prose_and_the_sections_of_an_event(self):
        moved = suite((BREAKS, ""), (OPENS_AGAIN, OPENS_AGAIN + BREAKS))
        code, out, err = self.run_in(moved, ".", "check", MODEL)
        self.assertNotEqual(code, 0, out + err)


class Verify(ProjectCase):
    def verdict(self, files: dict[str, str], snapshot: dict) -> tuple[int, dict]:
        files = {**files, "run.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", "verify", MODEL, "run.json", "--json")
        self.assertIn(code, (0, 1), err)
        return code, json.loads(out)

    def snapshot(self, event: str, args: dict, before: dict, after: dict) -> dict:
        attempt = {"actor": "agent", "event": event, "args": args}
        states = {"tickets": {}, "stubs": {}}
        return {
            "state": {**states, **before},
            "host": {},
            "attempt": attempt,
            "after": {**states, **after},
        }

    def test_a_transition_that_breaks_a_line_is_a_mismatch_at_the_line(self):
        files = suite((NOT_CLOSED, ""))
        closed = {"tickets": {"1": {"status": "closed", "replies": 2}}}
        opened = {"tickets": {"1": {"status": "open", "replies": 2}}}
        args = {"id": 1, "status": "open"}
        code, verdict = self.verdict(
            files, self.snapshot("set_status", args, closed, opened)
        )
        self.assertEqual((code, verdict["transition"]), (1, "mismatch"))
        self.assertEqual(verdict["sites"], [line_of(files, STAYS_CLOSED)])
        # The event of the suite refuses the attempt, and the state stays.
        code, verdict = self.verdict(
            suite(), self.snapshot("set_status", args, closed, closed)
        )
        self.assertEqual((code, verdict["admission"]["decision"]), (0, "refused"))

    def test_a_transition_that_keeps_the_lines_conforms(self):
        closed = {"tickets": {"1": {"status": "closed", "replies": 2}}}
        left = {"stubs": {"1": {"replies": 2}}}
        code, verdict = self.verdict(
            suite(), self.snapshot("archive", {"id": 1}, closed, left)
        )
        self.assertEqual((code, verdict["transition"]), (0, "conforms"))

    def test_a_line_reads_a_record_that_the_event_removes_as_missing(self):
        # The ticket leaves, and no stub stands for it.
        files = suite((WRITES_A_STUB, ""))
        closed = {"tickets": {"1": {"status": "closed", "replies": 2}}}
        code, verdict = self.verdict(
            files, self.snapshot("archive", {"id": 1}, closed, {})
        )
        self.assertEqual((code, verdict["transition"]), (1, "mismatch"))
        self.assertEqual(verdict["sites"], [line_of(files, LEAVES_A_STUB)])

    def test_a_line_binds_an_admitted_attempt_alone(self):
        files = {MODEL: COUNTER}
        line = "            after.counts[c.id].n? > c.n\n"

        def run(n: int, after: int) -> tuple[int, dict]:
            snapshot = {
                "state": {"counts": {"1": {"n": 5}}},
                "host": {},
                "attempt": {
                    "actor": "staff",
                    "event": "step",
                    "args": {"id": 1, "n": n},
                },
                "after": {"counts": {"1": {"n": after}}},
            }
            return self.verdict(files, snapshot)

        # A refused attempt leaves the state as it was, which the line does not
        # keep: the line is not read.
        code, verdict = run(11, 5)
        self.assertEqual((code, verdict["admission"]["decision"]), (0, "refused"))
        self.assertEqual(verdict["transition"], "conforms")
        code, verdict = run(6, 6)
        self.assertEqual((code, verdict["transition"]), (0, "conforms"))
        # An admitted attempt that leaves the count as it was breaks the line.
        code, verdict = run(5, 5)
        self.assertEqual((code, verdict["transition"]), (1, "mismatch"))
        self.assertEqual(verdict["sites"], [line_of(files, line)])

    def test_an_event_keeps_no_line_of_a_section_that_it_breaks(self):
        closed = {"tickets": {"1": {"status": "closed", "replies": 2}}}
        opened = {"tickets": {"1": {"status": "open", "replies": 2}}}
        snapshot = self.snapshot("reopen", {"id": 1}, closed, opened)
        code, verdict = self.verdict(suite(), snapshot)
        self.assertEqual((code, verdict["transition"]), (0, "conforms"))
        # Without `breaks`, the lines of the section bind the event as they bind
        # every other.
        files = suite((BREAKS, ""))
        code, verdict = self.verdict(files, snapshot)
        self.assertEqual((code, verdict["transition"]), (1, "mismatch"))
        self.assertEqual(verdict["sites"], [line_of(files, STAYS_CLOSED)])

    def test_a_scenario_whose_event_breaks_a_line_fails_at_the_line(self):
        scenario = (
            'describe DeskScenarios as Desk from "desk.vard"\n\n'
            'scenario "A closed ticket is opened again":\n'
            '    given tickets == {Ticket(id: 1, status: "closed", replies: 2)}\n'
            '    when set_status(id: 1, status: "open") by agent\n'
            '    then after.tickets[1] == Ticket(id: 1, status: "open", replies: 2)\n'
        )
        files = {**suite((NOT_CLOSED, "")), "scenarios.vard": scenario}
        code, out, err = self.run_in(files, ".", "scenarios", "scenarios.vard")
        self.assertEqual(code, 1, out + err)
        self.assertIn(line_of(files, STAYS_CLOSED).split(":")[1], out + err)


if __name__ == "__main__":
    unittest.main()
