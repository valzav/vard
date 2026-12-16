"""Run the `scenario` declarations of `.vard` files (docs/language-reference.md §11).

A scenario of an event states one correct case. The correct case checks the event's
transition on the state before and the result that the `then` lines state. Each
`never` line must turn that result into a mismatch, and each `refused` line must turn the
attempt into a refusal with its code. A deviation from a correct case that fails proves
nothing, because it would pass or fail for the wrong reason, so it is not run.

A scenario of rules states that the rules report nothing on the model as written, and that
each edit of its text makes them report a code. It runs what `vard check` of the file runs.

vard.scenario_cases has read each line into values. This module builds a snapshot from them
for the same checks of an event and the same snapshot checks as every other run
(vard.asked, vard.app_snapshot), and passes or fails each line on its own.

A file's journeys run beside its scenarios (vard.model_journeys).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from vard import (
    app_snapshot,
    application,
    asked,
    findings,
    project_check,
)
from vard import model as m
from vard.asked import Asked
from vard.parse import CompileError, parse_model_file
from vard.prepared import Prepared
from vard.project import Project
from vard.scenario_cases import (
    ABSENT,
    Case,
    Edit,
    EventCase,
    ExpectedEffects,
    RuleCase,
    World,
    snapshot_table,
)
from vard.scenarios import NOT_CODES
from vard.schema import NUMERIC, Schema, Sort, effect_groups, number_order, same_effects
from vard.snapshot import SnapshotError

if TYPE_CHECKING:
    from vard.model_journeys import JourneyResult

PASSED = "passed"
FAILED = "failed"
NOT_RUN = "not run"
CONFORMS = "conforms"


@dataclass
class LineResult:
    line: int
    text: str
    status: str
    detail: str = ""


@dataclass
class ScenarioResult:
    name: str
    lines: list[LineResult] = field(default_factory=list)
    line: int = 0

    @property
    def ok(self) -> bool:
        return all(line.status == PASSED for line in self.lines)


@dataclass
class FileResult:
    path: str
    scenarios: list[ScenarioResult] = field(default_factory=list)
    journeys: list[JourneyResult] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    # Each event, by its file and line, that a scenario here gives a `then` line other
    # than `then admitted`.
    stated: set[tuple[str, int]] = field(default_factory=set)


@dataclass(frozen=True)
class UnstatedEvent:
    path: str
    line: int
    name: str


@dataclass
class ProjectResult:
    files: list[FileResult]
    # The events with `ensures` whose result no scenario states. None when a file did not
    # run, because a scenario of that file may state one.
    unstated: list[UnstatedEvent] | None


def run_project(project: Project) -> ProjectResult:
    """Run every listed file that holds a scenario or a journey with a check. A file
    that does not parse may hold one, so it is a problem of the run. A file that holds
    only journeys without a check gives each of them as not run."""
    # vard.model_journeys reads this module.
    from vard import model_journeys

    roots = project.root_files
    assert roots
    listed, _ = project.listed()
    paths = sorted({*roots, *listed})
    holding: list[str] = []
    results: list[FileResult] = []
    with_ensures: list[UnstatedEvent] = []
    for path in paths:
        try:
            source = parse_model_file(path)
            if source.scenarios or any(j.runs for j in source.journeys):
                holding.append(path)
            elif source.journeys:
                not_run = [model_journeys.result_of(j) for j in source.journeys]
                results.append(FileResult(path, journeys=not_run))
            with_ensures.extend(
                UnstatedEvent(path, event.line, event.name)
                for event in source.events
                if event.ensures
            )
        except (CompileError, OSError) as e:
            results.append(FileResult(path, problems=[str(e)]))
    contracts = project_check.contract_files(paths, project) if holding else {}
    results.extend(run_file(path, project, contracts) for path in holding)
    results.sort(key=lambda r: r.path)
    if any(r.problems for r in results):
        return ProjectResult(results, None)
    stated = {site for r in results for site in r.stated}
    return ProjectResult(
        results,
        [e for e in with_ensures if (os.path.realpath(e.path), e.line) not in stated],
    )


def run_file(
    path: str,
    project: Project | None = None,
    contracts: dict[str, set[str]] | None = None,
) -> FileResult:
    """Run a file's scenarios and its journeys. A file that does not check runs
    none."""
    result = FileResult(path)
    try:
        checker, diagnostics = project_check.read_model(path, project, contracts)
    except (CompileError, OSError) as e:
        result.problems.append(str(e))
        return result
    if diagnostics:
        result.problems.extend(str(d) for d in diagnostics)
        return result
    source = checker.model.files[checker.model.entry]
    if not source.scenarios and not any(j.runs for j in source.journeys):
        result.problems.append(
            f"{path}:1: this file holds no scenario and no journey with a check"
        )
        return result
    try:
        run = _Run(path, source, checker, project, contracts)
    except CompileError as e:
        result.problems.append(str(e))
        return result
    result.scenarios = run.scenarios()
    result.stated = run.stated()
    # vard.model_journeys reads this module.
    from vard import model_journeys

    result.journeys = model_journeys.Run(source, checker, run.schema).journeys()
    return result


class _Run:
    def __init__(
        self,
        path: str,
        source: m.SourceFile,
        checker: application._Checker,
        project: Project | None,
        contracts: dict[str, set[str]] | None,
    ):
        self.path = path
        self.source = source
        self.checker = checker
        self.project = project
        self.contracts = contracts
        self.schema = Schema(checker.model, scenarios=True)
        self.prepared = Prepared(self.schema)
        self.programs: dict[tuple[str, bool], Asked | CompileError] = {}

    def text(self, line: int) -> str:
        return self.source.source_lines[line - 1].strip()

    def scenarios(self) -> list[ScenarioResult]:
        """The results in the file's order."""
        cases = [self.checker.cases.found[id(s)] for s in self.source.scenarios]
        for case in cases:
            if isinstance(case, EventCase):
                self.compile(case.event, False)
                if case.admitted is None:
                    self.compile(case.event, True)
        done = [self.event_or_nothing(case) for case in cases]
        results = []
        for scenario, case, lines in zip(self.source.scenarios, cases, done):
            found = lines if lines is not None else self.rule_lines(case)  # type: ignore[arg-type]
            results.append(
                ScenarioResult(
                    scenario.name, sorted(found, key=lambda r: r.line), scenario.line
                )
            )
        return results

    def stated(self) -> set[tuple[str, int]]:
        """The events that a scenario of this file gives a `then` line other than `then
        admitted`, whether the line passes or not."""
        found: set[tuple[str, int]] = set()
        for scenario in self.source.scenarios:
            case = self.checker.cases.found[id(scenario)]
            if isinstance(case, EventCase) and (
                case.state_lines or case.response_lines
            ):
                try:
                    event, file = self.schema.event(case.event)
                except CompileError:
                    continue
                found.add((os.path.realpath(file), event.line))
        return found

    def compile(self, event: str, transition: bool) -> Asked | CompileError:
        key = (event, transition)
        if key not in self.programs:
            try:
                self.programs[key] = asked.event(self.prepared, event, transition)
            except CompileError as e:
                self.programs[key] = e
        return self.programs[key]

    def event_or_nothing(self, case: Case) -> list[LineResult] | None:
        return self.event_lines(case) if isinstance(case, EventCase) else None

    # The rules of descriptions

    def rule_lines(self, case: RuleCase) -> list[LineResult]:
        found = findings.check(self.checker)
        lines = [self.clean_line(case.clean, found)]
        for edit in case.reports:
            if found.diagnostics:
                lines.append(
                    self.line(edit.line, NOT_RUN, "the model as written has findings")
                )
            else:
                lines.append(self.edit_line(edit))
        return lines

    def clean_line(self, line: int, found: findings.Findings) -> LineResult:
        if not found.diagnostics:
            return self.line(line, PASSED)
        shown = "; ".join(str(d) for d in found.diagnostics)
        return self.line(line, FAILED, f"the rules report: {shown}")

    def edit_line(self, edit: Edit) -> LineResult:
        model = application.load(self.path, project=self.project, edited=edit.files)
        project_check.load_contracts(model, self.contracts or {})
        # The edit changes the text that each `reports` line names, so these lines would
        # report it; the rules read the elements, not the scenarios.
        for source in model.files.values():
            source.scenarios.clear()
        diagnostics, checker = application.analyze(model)
        if diagnostics:
            return self.line(
                edit.line, FAILED, f"the edited model does not check: {diagnostics[0]}"
            )
        found = findings.check(checker)
        if edit.code in found.codes:
            return self.line(edit.line, PASSED)
        shown = "; ".join(str(d) for d in found.diagnostics) or "nothing"
        return self.line(edit.line, FAILED, f"the edited model reports {shown}")

    # An event

    def event_lines(self, case: EventCase) -> list[LineResult]:
        admission = self.outcome_of(
            case, case.before, case.hosts, case.args, case.actor
        )
        admitted = admission == [("admitted", "none", "none")]
        lines: list[LineResult] = []
        if case.admitted is not None:
            lines.append(
                self.line(case.admitted, PASSED)
                if admitted
                else self.line(case.admitted, FAILED, _refusal(admission))
            )
        else:
            lines.extend(self.correct_lines(case))
        effects_line = case.effects.line if case.effects is not None else None
        conforms = case.admitted is None and all(
            line.status == PASSED for line in lines if line.line != effects_line
        )
        for variant in case.never:
            lines.append(self.never_line(case, variant.line, variant.after, conforms))
        for r in case.refused:
            if not admitted:
                lines.append(
                    self.line(r.line, NOT_RUN, "the correct case is not admitted")
                )
                continue
            rows = self.outcome_of(case, r.before, r.hosts, r.args, r.actor)
            lines.append(self.refused_line(r.line, r.code, rows))
        return lines

    def correct_lines(self, case: EventCase) -> list[LineResult]:
        """The lines of the correct case. A mismatch at a field of the response fails
        that field's line, and any other fails the lines of the state; with no line of
        the state, it fails `when`, which stated none."""
        owned = [*case.state_lines, *case.response_lines.values()]
        if case.effects is not None:
            owned.append(case.effects.line)
        program = self.compile(case.event, True)
        if isinstance(program, CompileError):
            detail = f"{program.message}; `then admitted` checks admission alone"
            return [self.line(n, FAILED, detail) for n in owned]
        try:
            tables = self.evaluate(
                program,
                case,
                case.before,
                case.hosts,
                case.args,
                case.actor,
                case.after,
            )
        except SnapshotError as e:
            return [self.line(n, FAILED, str(e)) for n in owned]
        rows = sorted(tables["outcome"])
        if rows != [("admitted", "none", "none")]:
            detail = _refusal(rows)
            return [self.line(n, FAILED, detail) for n in owned]
        transition = sorted(tables.get("transition", []))
        broken = [row for row in transition if row[0] != CONFORMS]
        response_sites = self.response_sites(case)
        by_field: dict[str, list[str]] = {}
        state_sites: list[str] = []
        for verdict, site in broken:
            shown = f"{verdict} at {program.at(site)}"
            field_name = response_sites.get(site)
            if field_name is not None and field_name in case.response_lines:
                by_field.setdefault(field_name, []).append(shown)
            else:
                state_sites.append(shown)
        lines: list[LineResult] = []
        for name, number in case.response_lines.items():
            lines.append(
                self.line(number, FAILED, "; ".join(by_field[name]))
                if name in by_field
                else self.line(number, PASSED)
            )
        detail = "; ".join(state_sites)
        for number in case.state_lines:
            lines.append(
                self.line(number, FAILED, detail)
                if state_sites
                else self.line(number, PASSED)
            )
        if state_sites and not case.state_lines:
            lines.append(self.line(case.attempt_line, FAILED, detail))
        if case.effects is not None:
            lines.append(self.effects_line(program, tables, case.effects))
        return lines

    def response_sites(self, case: EventCase) -> dict[str, str]:
        event, file = self.schema.event(case.event)
        return {f"{file}:{r.line}": r.name for r in event.returns}

    def effects_line(
        self, program: Asked, tables: dict, expected: ExpectedEffects
    ) -> LineResult:
        groups = effect_groups(program, tables)
        got = [call for group in groups for call in group]
        try:
            want = [self.call_shown(call) for call in expected.calls]
        except SnapshotError as e:
            return self.line(expected.line, FAILED, str(e))
        if same_effects(groups, want):
            return self.line(expected.line, PASSED)
        return self.line(expected.line, FAILED, f"the event's effects are {got}")

    def call_shown(self, call: tuple[str, list[tuple[m.TypeRef, object]]]) -> str:
        name, args = call
        return f"{name}({', '.join(self.value_shown(t, v) for t, v in args)})"

    def value_shown(self, t: m.TypeRef, value: object) -> str:
        """A value as vard.schema.effects_of shows it."""
        if value is ABSENT:
            return "absent"
        sort = self.schema.sort(t)
        if sort.kind != "set":
            return self.scalar_shown(sort, value)[1]
        assert sort.item is not None and isinstance(value, list)
        shown = sorted(self.scalar_shown(sort.item, item) for item in value)
        return "{" + ", ".join(text for _, text in shown) + "}"

    def scalar_shown(self, sort: Sort, value: object) -> tuple[object, str]:
        if sort.kind == "entity":
            identity = self.schema.identity_of(sort, "effects", 0)
            identity = self.schema.held_identity(identity, "effects", 0)
            sort = self.schema.sort(identity.type)
        held = app_snapshot.scalar_value(self.schema, sort, value, "effects")
        if sort.kind in NUMERIC:
            return number_order(str(held)), str(held)
        return str(held), str(held) if sort.kind == "bool" else json.dumps(held)

    def never_line(
        self, case: EventCase, line: int, after: World, conforms: bool
    ) -> LineResult:
        if not conforms:
            return self.line(line, NOT_RUN, "the correct result does not conform")
        program = self.compile(case.event, True)
        assert not isinstance(program, CompileError)
        try:
            tables = self.evaluate(
                program, case, case.before, case.hosts, case.args, case.actor, after
            )
        except SnapshotError as e:
            return self.line(line, FAILED, str(e))
        verdicts = {row[0] for row in tables.get("transition", [])}
        if verdicts == {"mismatch"}:
            return self.line(line, PASSED)
        return self.line(
            line,
            FAILED,
            f"this result gives {', '.join(sorted(verdicts))}, not a mismatch",
        )

    def refused_line(self, line: int, code: str, rows: object) -> LineResult:
        if isinstance(rows, str):
            return self.line(line, FAILED, rows)
        assert isinstance(rows, list)
        if rows and all(row[0] not in NOT_CODES and row[1] == code for row in rows):
            return self.line(line, PASSED)
        return self.line(line, FAILED, _refusal(rows))

    def outcome_of(
        self, case: EventCase, before: World, hosts: dict, args: dict, actor: str | None
    ) -> list | str:
        """The outcome rows of an attempt, or why it could not run."""
        program = self.compile(case.event, False)
        if isinstance(program, CompileError):
            return program.message
        try:
            tables = self.evaluate(program, case, before, hosts, args, actor, None)
        except SnapshotError as e:
            return str(e)
        return sorted(tables["outcome"])

    def evaluate(
        self,
        program: Asked,
        case: EventCase,
        before: World,
        hosts: dict,
        args: dict,
        actor: str | None,
        after: World | None,
    ) -> dict:
        schema = self.schema
        misstated = case.misstated(program.hosts)
        if misstated is not None:
            raise SnapshotError(misstated)
        event, file = schema.event(case.event)
        attempt: dict = {"event": case.event, "args": args}
        if actor is not None:
            attempt["actor"] = actor
        snapshot: dict = {
            "state": self.tables(before),
            "host": hosts,
            "attempt": attempt,
        }
        if after is not None:
            snapshot["after"] = self.tables(after)
            snapshot["response"] = case.response
        relations = app_snapshot.to_relations(
            schema, event, file, snapshot, program.hosts, transition=after is not None
        )
        return program.answer(relations, None)

    def tables(self, world: World) -> dict:
        return state_tables(self.schema, world)

    def line(self, number: int, status: str, detail: str = "") -> LineResult:
        return LineResult(number, self.text(number), status, detail)


def state_tables(schema: Schema, world: World) -> dict:
    """Each state in a snapshot's form. A state that no line names is empty."""
    tables: dict = {name: world[name] for name in world if name not in schema.states}
    for name, info in schema.states.items():
        tables[name] = snapshot_table(world.get(name, {}), list(info.keys))
    return tables


def _refusal(rows: object) -> str:
    """What an attempt came to, in words."""
    if isinstance(rows, str):
        return rows
    assert isinstance(rows, list)
    if rows == [("admitted", "none", "none")]:
        return "the event is admitted"
    if rows and all(row[0] == "error" for row in rows):
        return "an evaluation error at " + ", ".join(row[2] for row in rows)
    shown = ", ".join(f"{row[1]} at {row[2]}" for row in rows)
    return f"the event is refused with {shown}"
