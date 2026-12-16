"""Run the journeys of `.vard` files against the model (docs/language-reference.md §12.3).

A journey with a check runs. Its `given` lines state the state and the host values that it
starts with. Each `does` step of an event is one attempt on the state that the steps
before left: the model step (vard.step) gives the decision and, for an admitted attempt,
the state after and the response, which the check of the event's transition has judged. A
`then` line under the step and a `sees` step with a value each compare one value with
what the model holds. A block under `elsewhere` changes the host values for the steps
after it.

A step that fails ends the run of its journey, because no state follows it. A check
that fails does not: the state is the model's, so the steps and the checks after it are
still judged.

vard.journey_cases has read each line into values. Two values are equal here when they
give a program the same rows (vard.app_snapshot), so two spellings of one number or of
one time are one value.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

from vard import app_snapshot, application, asked
from vard import model as m
from vard.asked import Asked
from vard.decide import Decision, decision
from vard.journey_cases import (
    Check,
    HostCheck,
    JourneyCase,
    Ref,
    ResponseCheck,
    StateCheck,
    StepCase,
)
from vard.model_scenarios import FAILED, NOT_RUN, PASSED, state_tables
from vard.parse import CompileError
from vard.relations import HostRead
from vard.scenario_cases import (
    ABSENT,
    World,
    _line,
    held_key,
    held_type,
    misstated,
    snapshot_table,
    table_records,
)
from vard.schema import Schema
from vard.snapshot import SnapshotError
from vard.step import Steps


@dataclass
class JourneyLine:
    """A step or a check that the model ran, or did not run. sites holds the lines of
    the model that a failure names."""

    line: int
    text: str
    status: str
    detail: str = ""
    sites: list[str] = field(default_factory=list)


@dataclass
class JourneyResult:
    """What the run of one journey gave. result is `passed`, `failed`, or `not run`,
    and reason says why a journey was not run. idle counts the steps that took no part
    in the run: a `sees` step without a value, an `elsewhere` step without a block, and
    a `does` step of an action."""

    title: str
    line: int
    result: str
    story: str | None = None
    milestone: str | None = None
    reason: str = ""
    lines: list[JourneyLine] = field(default_factory=list)
    steps: int = 0
    idle: int = 0


NO_CHECK = "the journey has no check: no `then` line and no `sees` step with a value"


def result_of(journey: m.Journey) -> JourneyResult:
    """The result of a journey before its run: not run, and for a journey without a
    check the reason."""
    found = JourneyResult(
        journey.title, journey.line, NOT_RUN, journey.story, journey.milestone
    )
    found.steps = len(journey.steps)
    if not journey.runs:
        found.reason = NO_CHECK
    return found


class Run:
    """The runs of the journeys of one file."""

    def __init__(
        self,
        source: m.SourceFile,
        checker: application._Checker,
        schema: Schema,
    ):
        self.source = source
        self.c = checker
        self.schema = schema
        self.steps = Steps(schema)
        self.state_program: Asked | None = None

    def journeys(self) -> list[JourneyResult]:
        return [self.journey(journey) for journey in self.source.journeys]

    def text(self, line: int) -> str:
        return self.source.source_lines[line - 1].strip()

    def line(
        self, number: int, status: str, detail: str = "", sites: list[str] | None = None
    ) -> JourneyLine:
        return JourneyLine(number, self.text(number), status, detail, sites or [])

    def journey(self, journey: m.Journey) -> JourneyResult:
        found = result_of(journey)
        if not journey.runs:
            return found
        case = self.c.journey_cases[id(journey)]
        for step in case.steps:
            if step.event is None:
                continue
            try:
                self.steps.compiled(step.event)
            except CompileError as e:
                found.reason = f"the model gives no state after {step.event}: {e}"
                return found
        found.idle = sum(
            step.event is None and not step.checks and step.hosts is None
            for step in case.steps
        )
        found.lines = _Journey(self, journey, case).run()
        found.result = (
            PASSED if all(line.status == PASSED for line in found.lines) else FAILED
        )
        return found

    def valid(
        self, world: World, hosts: dict, stated: dict[str, m.DescribedHost]
    ) -> tuple[str, list[str]] | None:
        """Why a state is not one that the model holds, with the lines of the model
        that say so, or None for a valid state: what `vard decide --state` checks.
        `stated` is the host value that the journey states under each name."""
        if self.state_program is None:
            self.state_program = asked.state(self.steps.prepared)
        program = self.state_program
        wrong = misstated(stated, program.hosts, "the journey")
        if wrong is not None:
            return wrong, []
        snapshot = {
            "state": state_tables(self.schema, world),
            "host": {name: hosts[name] for name in program.hosts if name in hosts},
        }
        relations = app_snapshot.state_to_relations(
            self.schema, snapshot, program.hosts
        )
        outcome = decision(program, program.answer(relations, None))
        if outcome.admitted:
            return None
        return _outcome(outcome, program)

    def rows(self, world: World, hosts: dict, read: dict[str, HostRead]) -> dict:
        """A state and the host values that `read` names, as the rows of a program: a
        relation holds a row once, so a set holds a member once however often a line
        writes it."""
        snapshot = {"state": state_tables(self.schema, world), "host": hosts}
        found = app_snapshot.state_to_relations(self.schema, snapshot, read)
        return {name: set(rows) for name, rows in found.items()}

    def world(self, tables: dict) -> World:
        """The records of each state by key, from a snapshot's `state`."""
        return {
            name: table_records(self.c, tables[name], list(info.keys))
            for name, info in self.schema.states.items()
        }


class _Journey:
    def __init__(self, run: Run, journey: m.Journey, case: JourneyCase):
        self.run_ = run
        self.j = journey
        self.case = case
        self.world: World = copy.deepcopy(case.before)
        self.hosts: dict = copy.deepcopy(case.hosts)
        self.responses: dict[str, dict] = {}
        self.lines: list[JourneyLine] = []

    def run(self) -> list[JourneyLine]:
        run = self.run_
        steps = self.case.steps
        problem = self.start()
        if problem is not None:
            # The journey's first `given` line, or its heading when it has none.
            at = min(map(_line, self.j.given), default=self.j.line)
            self.lines.append(run.line(at, FAILED, *problem))
            self.skip(steps, "the journey has no state to start with")
            return self.lines
        for at, step in enumerate(steps):
            if step.event is not None:
                if not self.attempt(step):
                    self.skip(steps[at + 1 :], "a step before it failed")
                    break
            elif step.hosts is not None:
                self.hosts = copy.deepcopy(step.hosts)
                self.lines.append(run.line(step.line, PASSED))
            for check in step.checks if step.event is None else ():
                self.check(check, {})
        return self.lines

    def start(self) -> tuple[str, list[str]] | None:
        """Why the journey has no state to start with, and the lines of the model
        that say so, or None."""
        try:
            problem = self.run_.valid(self.world, self.hosts, self.case.stated)
        except (SnapshotError, CompileError) as e:
            problem = str(e), []
        if problem is None:
            return None
        why, sites = problem
        return (
            f"the model does not hold the state that the journey starts with: {why}",
            sites,
        )

    def skip(self, steps: list[StepCase], why: str) -> None:
        run = self.run_
        for step in steps:
            if step.event is not None or step.hosts is not None:
                self.lines.append(run.line(step.line, NOT_RUN, why))
            for check in step.checks:
                self.lines.append(run.line(check.line, NOT_RUN, why))

    def attempt(self, step: StepCase) -> bool:
        """Run one attempt. False when the step fails, so that no state follows."""
        run = self.run_
        assert step.event is not None

        def failed(detail: str, sites: list[str] | None = None) -> bool:
            self.lines.append(run.line(step.line, FAILED, detail, sites))
            for check in step.checks:
                self.lines.append(run.line(check.line, NOT_RUN, "its step failed"))
            return False

        args = {}
        for name, value in step.args.items():
            if isinstance(value, Ref):
                held = self.responses[value.step]
                if value.field in held:
                    args[name] = held[value.field]
            else:
                args[name] = value
        program, judge = run.steps.compiled(step.event)
        # A snapshot holds a host value under its declared name, so the journey
        # states the host value of that name that the event reads.
        for reads in (program.program.hosts, judge.hosts):
            wrong = misstated(self.case.stated, reads, "the journey")
            if wrong is not None:
                return failed(wrong)
        snapshot = {
            "state": state_tables(run.schema, self.world),
            "host": {
                name: self.hosts[name]
                for name in program.program.hosts
                if name in self.hosts
            },
            "attempt": {"actor": step.actor, "event": step.event, "args": args},
            "response": step.chosen,
        }
        try:
            found = run.steps.step(snapshot)
        except SnapshotError as e:
            return failed(str(e))
        if not found.decision.admitted:
            return failed(*_outcome(found.decision, program.program))
        if found.problem is not None:
            return failed(
                found.problem, [program.program.at(site) for site in found.sites]
            )
        assert found.after is not None and found.response is not None
        self.world = run.world(found.after)
        if step.named is not None:
            self.responses[step.named] = found.response
        self.lines.append(run.line(step.line, PASSED))
        for check in step.checks:
            self.check(check, found.response)
        return True

    # Checks

    def check(self, check: Check, response: dict) -> None:
        run = self.run_
        try:
            problem = self.differs(check, response)
        except SnapshotError as e:
            problem = str(e)
        self.lines.append(
            run.line(check.line, PASSED)
            if problem is None
            else run.line(check.line, FAILED, problem)
        )

    def differs(self, check: Check, response: dict) -> str | None:
        """What the model holds in place of the value that a check states, or None
        when it holds that value."""
        if isinstance(check, ResponseCheck):
            return self.response_differs(check, response)
        if isinstance(check, HostCheck):
            return self.host_differs(check)
        return self.state_differs(check)

    def response_differs(self, check: ResponseCheck, response: dict) -> str | None:
        run = self.run_
        got = response.get(check.name, ABSENT)
        if check.value is ABSENT or got is ABSENT:
            if check.value is got:
                return None
            return f"the model gives {_shown(got)}"
        step = next(s for s in self.case.steps if check in s.checks)
        assert step.event is not None
        event, _ = run.schema.event(step.event)
        same = app_snapshot.response_rows(
            run.schema, event, check.name, check.value
        ) == app_snapshot.response_rows(run.schema, event, check.name, got)
        return None if same else f"the model gives {_shown(got)}"

    def host_differs(self, check: HostCheck) -> str | None:
        run = self.run_
        name = check.host.name
        got = {name: self.hosts[name]} if name in self.hosts else {}
        if not got:
            if not check.hosts:
                return None
            return f"no `given` line states {name} before this step"
        if not check.hosts:
            return f"the host value is {_shown(got[name])}"
        read = {name: HostRead(check.host, "this step")}
        if run.rows(self.world, got, read) == run.rows(self.world, check.hosts, read):
            return None
        return f"the host value is {_shown(got[name])}"

    def state_differs(self, check: StateCheck) -> str | None:
        run = self.run_
        table = self.world.get(check.state, {})
        stated = copy.deepcopy(self.world)
        put = stated.setdefault(check.state, {})
        info = run.schema.states[check.state]
        if check.key is None:
            stated[check.state] = copy.deepcopy(check.value)  # type: ignore[assignment]
            held: object = snapshot_table(table, list(info.keys))
        elif not check.fields:
            held = table.get(check.key, ABSENT)
            if check.value is ABSENT:
                put.pop(check.key, None)
            else:
                put[check.key] = copy.deepcopy(check.value)  # type: ignore[assignment]
        else:
            if check.key not in table:
                return f"{check.state} holds no record {_key(check.key)}"
            identity = next((f for f in info.keys if (f.name,) == check.fields), None)
            if identity is not None:
                return self.identity_differs(check, identity)
            record = put[check.key]
            held = table[check.key]
            for name in check.fields[:-1]:
                record = record.get(name)
                held = held.get(name, ABSENT) if isinstance(held, dict) else ABSENT
                if not isinstance(record, dict):
                    return f"the model gives no {name} with fields"
            last = check.fields[-1]
            held = held.get(last, ABSENT) if isinstance(held, dict) else ABSENT
            if check.value is ABSENT:
                record.pop(last, None)
            else:
                record[last] = copy.deepcopy(check.value)
        if run.rows(self.world, {}, {}) == run.rows(stated, {}, {}):
            return None
        return f"the model gives {_shown(held)}"

    def identity_differs(self, check: StateCheck, field: m.AppField) -> str | None:
        """What the model holds in place of the value that a check states for an
        identity field of a record. The rows of a state hold a record's identity as
        its key, apart from its fields, so this check compares as keys compare."""
        c = self.run_.c
        sort = c.sort(held_type(c, field.type))
        held = self.world[check.state][check.key][field.name]
        if check.value is not ABSENT and held_key(c, check.value, field) == held_key(
            c, held, field
        ):
            return None
        # A key that a state after a step holds is text, also where it is a number.
        return f"the model gives {held if sort == 'number' else _shown(held)}"


def _shown(value: object) -> str:
    """A value that the model holds, for a message."""
    if value is ABSENT:
        return "no value"
    return json.dumps(value, ensure_ascii=False)


def _key(key: object) -> str:
    return ", ".join(key) if isinstance(key, tuple) else str(key)


def _outcome(outcome: Decision, program: Asked) -> tuple[str, list[str]]:
    """What the model made of an attempt that it does not admit, or of a state that it
    does not hold, in words, and the lines of the model that say so."""
    sites = [program.at(site) for site in outcome.sites]
    at = ", ".join(sites)
    if outcome.decision == "refused":
        return f"refused {outcome.code} at {at}", sites
    if outcome.decision == "mismatch":
        return f"an invariant does not hold at {at}", sites
    return f"an evaluation error at {at}" if sites else str(outcome.error), sites
