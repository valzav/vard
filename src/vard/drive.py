"""Run the scenarios of a model against an implementation (docs/cli.md, `vard drive`).

A scenario of an event states a state, host values, and an attempt
(docs/language-reference.md §11). The project's implementation performs that attempt, and
the check of the event's transition judges what it did, as `vard verify` judges one transition.
The project supplies what Vard cannot know, in `[drive]` of `vard.toml`: a command that
loads a state, a command that sends an attempt, and the state map of `vard snapshot`.

One attempt runs in four steps:

1. The load command gets a state and host values, as the snapshot of a loaded state, on
   stdin.
2. The state is read with the map. It must equal the state that was loaded, compared as
   the model's values, so that the attempt runs on the state that the scenario states.
3. The send command gets the application snapshot on stdin, performs the attempt, and
   prints its answer: `response` or `refused`, the host values it observed, and the
   effects it performed.
4. The state is read again, and Vard checks the transition. When the
   answer lists the effects, they must be those that the model reports.

A scenario's lines run as `vard scenarios` runs them, each against the implementation:

- The correct case, at the `when` line: the model admits the attempt, the
  implementation accepts it, and the transition conforms. The `then` lines are not
  compared: the implementation may choose other values than the scenario wrote, such as
  a new record's identity, so the model's rules judge the transition that was observed.
- A `refused CODE if CHANGE` line is one more attempt, on its own load: the model
  refuses it with CODE, the implementation refuses it with the text of CODE, and the
  transition conforms, so nothing changed.
- A `never` line is a control of the check. Its change is made to the state that the
  implementation left, that state is loaded and read back with the map, and the check of
  the correct case's transition with it must report a mismatch. A map that does not read
  the change fails the control at the second step.

A deviation is not run when the correct case did not pass. A case that could not be
checked never passes.

`[[drive.failing]]` marks the lines that the implementation is known to fail, each by
its file, its scenario, and for a `refused` or a `never` line the line's text, with a
reason. Before a file runs, each of its marks must name exactly one `when`, `refused`, or
`never` line of a scenario of an event; a file with a mark that names none, or more
than one, does not run. The run judges a marked line as it judges any other, and the
mark then changes only what its result means: a line that fails is known to fail, and a
line that passes passed unexpectedly, so the mark must go. A line that could not be
checked, or that was not run, keeps its status. The run of a project reports a mark of
a file that it does not run.

A journey with a check (docs/language-reference.md §12.3) runs as one chain of attempts
on a state that the implementation itself carries. The load command gets the state and
the host values that the journey starts with, once, and the state is read back. Each
`does` step of an event is then one attempt, sent on the state that was read after the
step before it, with no load between two steps: the send command gets the host values
that hold at the step, those of a block under `elsewhere` among them, and an argument
that reads the response of a step before is the value that the implementation answered.
A step passes as a correct case does. The `then` lines and the value of a `sees` step
are not compared, as the `then` lines of a scenario are not: `vard scenarios` checks them
against the model. After a step that does not pass, the steps after it are not run. A
journey that reads a planned declaration is not run: its heading is planned.

A file may mark a declaration as planned (docs/language-reference.md §10.6). A scenario
of an event without the mark runs on the built model, the model without the planned
declarations: the state map reads no planned state and no planned field, and the load
command gets none. A scenario of a planned event runs on the model of its item: the
built model with what the marks of that item cover, which the implementation meets
once the item is built. The mark then changes what a result means. A line that fails,
or that cannot be checked, is planned: the implementation does not hold the event yet,
and often cannot answer the attempt at all. A line that passes passed unexpectedly, so
the mark must go. A mark of `[[drive.failing]]` that names a line of such a scenario
is a problem of the file.

`vard drive --cases` runs the cases of the project's interface (vard.cases) in place of
the scenarios' lines: each admitted case, and each refused case that a `refused` line
gives. A case runs in the same four steps, with the perform command of `[drive]` in
place of the send command. That command gets the plan's elements and the one case,
performs the case on the interface, and answers as the send command does. Its answer
may also list `problems`: the ways in which the interface did not perform the case. In
place of an outcome, it may answer `stopped`: the interface's own check stopped the
attempt, as a form stops an empty required field. The model must then refuse the attempt
with the line's code and the state must be as it was, and no text of a code is compared;
an admitted case that the interface stops fails. A refused case that answers with a code
is not run, because no line states a state that leads to the code.

A case with `shown` is a view of a state that the implementation no longer holds. The
state and the host values of `shown` are loaded and read back. The perform command opens
the interface, stores the case's `state` and `host` as the load command does, and makes
the gesture. That state cannot be read while the command runs, so the transition is
judged from the state as the case states it: a refused attempt preserves the state, so
the state read after the command must be that state.

After the cases, `vard drive --cases` runs each journey with a check through the
interface: the chain above, with the perform command in place of the send command. The
plan of `vard journeys` on the built model (vard.journeys) names the element of each
`does` step of an event. When the step runs, Vard builds the case of that element for
the step's attempt on the state that it read after the step before, as vard.cases builds
the case of a scenario, with `journey` in place of `scenario` and no stated result. A
step without an element, and an element that sends the event only by a slot that has
no case, are found before the load: the journey is then not run. An element that has no
case for the attempt on the state that the implementation holds is found when the step
runs: the step and the steps after it are not run.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field

from vard import (
    app_snapshot,
    application,
    asked,
    db_snapshot,
    project_check,
    verify,
)
from vard import model as m
from vard import planned as planning
from vard import settings as project_settings
from vard.asked import Asked
from vard.cases import Attempted, Origin, Read, Unfit, declared_states, planned
from vard.decide import DecisionError
from vard.journey_cases import JourneyCase, Ref, StepCase
from vard.journeys import planner
from vard.model_scenarios import FAILED, NOT_RUN, PASSED, LineResult, state_tables
from vard.parse import CompileError, parse_model_file
from vard.prepared import Prepared
from vard.project import PROJECT_FILE, Project
from vard.relations import HostRead, field_relation, state_relation
from vard.scenario_cases import (
    EventCase,
    Inapplicable,
    Refusal,
    Variant,
    World,
    misstated,
    table_records,
)
from vard.schema import Schema, Sort
from vard.settings import Drive, Mark
from vard.snapshot import SnapshotError, check_unicode

NOT_CHECKED = "not checked"
KNOWN = "known to fail"
PLANNED = "planned"
UNEXPECTED = "passed unexpectedly"
UNPASSED = "the correct case did not pass"
# Why a step of a journey was not run.
STEP_UNPASSED = "a step before it did not pass"
JOURNEY_UNRUN = "a step of its journey was not run"
NO_ATTEMPT = (
    "the journey has no `does` step of an event, so the implementation performs "
    "nothing of it"
)
# Why the interface performs no attempt of a step.
NO_ELEMENT = "the plan of `vard journeys` gives this step no element"
NO_CASE = "the element of this step gives the attempt no case"


class _Unchecked(Exception):
    """Why a case could not be checked."""


class _NoOutcome(Exception):
    """The interface gave an attempt no outcome: the problems that the perform command
    lists."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class ScenarioResult:
    """A scenario's lines that ran or should have: its `when` line, for the correct
    case, and each `never` and `refused` line."""

    name: str
    lines: list[LineResult] = field(default_factory=list)


@dataclass
class JourneyResult:
    """A journey's lines that ran or should have: each `does` step of an event. A
    journey that is not run for another reason than one of its steps has one line, its
    heading."""

    title: str
    story: str | None = None
    milestone: str | None = None
    lines: list[LineResult] = field(default_factory=list)


@dataclass
class FileResult:
    path: str
    scenarios: list[ScenarioResult] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    journeys: list[JourneyResult] = field(default_factory=list)


@dataclass
class CaseResult(LineResult):
    """A case of the interface that ran or should have: the line of its scenario that
    gives it, and through, the element that performs it and the slot that sends."""

    through: str = ""


@dataclass
class Unreached:
    """The codes that an event can report and that no `refused` line reaches through
    an element that sends the event."""

    place: str
    element: str
    slot: str
    event: str
    codes: list[str]


@dataclass
class CasesRun:
    """A run of the interface's cases: the scenarios of each file with their cases,
    the problems of the project, the codes that no line reaches, and the plan's events
    and codes without a case."""

    files: list[FileResult] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    unreached: list[Unreached] = field(default_factory=list)
    uncovered: list[dict] = field(default_factory=list)


@dataclass
class _Observed:
    """One attempt as the implementation performed it: the state read before it, the
    host values of the check, the attempt, the answer of the send command, and the
    verdict of the check of the transition on the state read after it."""

    before: dict
    hosts: dict
    attempt: dict
    answer: dict
    after: dict
    verdict: verify.Verdict


def run_project(project: Project) -> list[FileResult]:
    """Run every listed file that holds a scenario of an event or a journey with a
    check. A file that does not parse may hold one, so it is a problem of the run."""
    roots = project.root_files
    assert roots
    listed, _ = project.listed()
    paths = sorted({*roots, *listed})
    holding: list[str] = []
    results: list[FileResult] = []
    for path in paths:
        try:
            parsed = parse_model_file(path)
            if any(s.attempt is not None for s in parsed.scenarios) or any(
                journey.runs for journey in parsed.journeys
            ):
                holding.append(path)
        except (CompileError, OSError) as e:
            results.append(FileResult(path, problems=[str(e)]))
    if not holding and not results:
        none = "no listed file holds a scenario of an event or a journey with a check"
        return [FileResult(roots[0], problems=[none])]
    contracts = project_check.contract_files(paths, project) if holding else {}
    results.extend(run_file(path, project, contracts) for path in holding)
    settings = project_settings.drive(project)
    if settings is not None:
        read = {os.path.realpath(r.path) for r in results}
        unrun: dict[str, FileResult] = {}
        for mark in settings.failing:
            if os.path.realpath(mark.file) not in read:
                unrun.setdefault(mark.file, FileResult(mark.file)).problems.append(
                    f"{_toml(settings)}:1: [[drive.failing]] marks {_named(mark)}, "
                    "and that file is no listed file with a scenario of an event or "
                    "a journey with a check"
                )
        results.extend(unrun.values())
    return sorted(results, key=lambda r: r.path)


def run_file(
    path: str,
    project: Project | None = None,
    contracts: dict[str, set[str]] | None = None,
) -> FileResult:
    """Run each scenario of an event in a file, and then each journey with a check,
    one line at a time: the lines share the implementation's one state. A file that
    does not check runs none."""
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
    # The scenarios of the events that are built run on the built model, and those of
    # a planned event on the model of its item. A journey with a check runs on the
    # built model, which holds it unless it reads a planned declaration.
    built, unbuilt = planning.built_with_journeys(checker)
    left_out = built.model.files[built.model.entry].left_out
    cases = [
        (scenario, case)
        for scenario in source.scenarios
        if isinstance(case := checker.cases.found[id(scenario)], EventCase)
    ]
    journeys = [journey for journey in source.journeys if journey.runs]
    if not cases and not journeys:
        result.problems.append(
            f"{path}:1: this file holds no scenario of an event and no journey with "
            "a check"
        )
        return result
    settings = project_settings.drive(checker.model.project)
    if settings is None:
        result.problems.append(
            f"{path}:1: no [drive] in {PROJECT_FILE}; it names the state map and the "
            "two commands of the project"
        )
        return result
    marks, wrong = marked(built, settings)
    if wrong:
        # A mark that names no line, or several, would hold the wrong line: none runs.
        result.problems.extend(wrong)
        return result
    runs: dict[str | None, _Run | str] = {}

    def run_of(item: str | None) -> _Run | str:
        """The run on the built model, or on the model of an item, or why it cannot
        start: the model of an item checks only when the item reads no other item, and
        the map then reads its states only when the implementation holds them."""
        if item not in runs:
            model = built.model if item is None else planning.built(checker, item)
            try:
                runs[item] = _Run(Schema(model, scenarios=True), settings)
            except (CompileError, SnapshotError) as e:
                runs[item] = str(e)
        return runs[item]

    planned_lines: dict[int, str] = {}
    for scenario, case in cases:
        item = left_out.get(scenario.name)
        run = run_of(item)
        deviations = [*(v.line for v in case.never), *(r.line for r in case.refused)]
        if isinstance(run, str) and item is None:
            result.problems.append(run)
            return result
        if isinstance(run, str):
            # The model of the item cannot run, as with a map that reads no planned state.
            found = [
                (case.attempt_line, NOT_CHECKED, run),
                *((line, NOT_RUN, UNPASSED) for line in deviations),
            ]
        else:
            stated = run.schema.c.cases.found[id(scenario)]
            assert isinstance(stated, EventCase)
            found = run.scenario(stated)
        if item is not None:
            planned_lines.update(dict.fromkeys([case.attempt_line, *deviations], item))
        lines = [
            LineResult(line, source.source_lines[line - 1].strip(), status, detail)
            for line, status, detail in found
        ]
        result.scenarios.append(
            ScenarioResult(scenario.name, sorted(lines, key=lambda r: r.line))
        )
    for journey in journeys:
        if id(journey) in unbuilt:
            found = _unbuilt(journey, unbuilt)
        else:
            run = run_of(None)
            if isinstance(run, str):
                result.problems.append(run)
                return result
            found = run.journey(run.schema.c.journey_cases[id(journey)], journey.line)
        result.journeys.append(
            JourneyResult(
                journey.title,
                journey.story,
                journey.milestone,
                [
                    LineResult(line, source.source_lines[line - 1].strip(), *rest)
                    for line, *rest in found
                ],
            )
        )
    held(result, marks)
    planned_held(result, planned_lines)
    return result


def _unbuilt(
    journey: m.Journey, unbuilt: dict[int, application.Diagnostic]
) -> list[tuple[int, str, str]]:
    """The one line of a journey that reads a planned declaration: its heading."""
    return [
        (
            journey.line,
            PLANNED,
            f"it reads a planned declaration: {unbuilt[id(journey)]}",
        )
    ]


def run_cases(project: Project) -> CasesRun:
    """Run each case of the project's interface that a state of a scenario leads to:
    each admitted case, and each refused case that a `refused` line gives, after the
    admitted case of its element and its scenario passed. The cases of a file's
    scenarios share that file's schema and its programs."""
    run = CasesRun()
    try:
        read = planned(project)
    except project_check.Unchecked as e:
        run.problems.extend(e.problems)
        return run
    plan, origins = read.plan, read.origins
    run.uncovered = plan["uncovered"]
    # The journeys with a check of each listed file.
    running = {
        path: found
        for path, checker in read.files.items()
        if (
            found := [
                journey
                for journey in checker.model.files[checker.model.entry].journeys
                if journey.runs
            ]
        )
    }
    toml = os.path.normpath(os.path.join(project.folder or "", PROJECT_FILE))
    settings = project_settings.drive(project)
    if settings is None:
        run.problems.append(
            f"{toml}:1: no [drive] in {PROJECT_FILE}; it names the state map and the "
            "commands of the project"
        )
        return run
    if settings.perform is None:
        run.problems.append(
            f"{toml}:1: no perform in [drive]; it names the command that performs a "
            "case of the interface"
        )
        return run
    if not plan["cases"] and not running:
        run.problems.append(
            f"{toml}:1: the plan of the project holds no case, and no listed file "
            "holds a journey with a check; `vard cases` gives the reason of each event"
        )
        return run
    elements = {element["id"]: element for element in plan["elements"]}

    def placed(ident: int) -> tuple[str, str]:
        """An element that performs a case or a step: its place, and its name, or its
        kind."""
        element = elements[ident]
        file = os.path.relpath(os.path.join(project.folder or ".", element["file"]))
        name = element.get("name") or element["kind"].rsplit(".", 1)[-1]
        return f"{file}:{element['line']}", name

    runs: dict[str, _Run | None] = {}
    marks: dict[str, dict[int, str]] = {}
    files: dict[str, FileResult] = {}
    scenarios: dict[tuple[str, int], ScenarioResult] = {}
    reported: dict[tuple[int, str, str, str], Unreached] = {}
    reached: dict[tuple[int, str, str, str], set[str]] = {}
    # The status of the admitted case that the refused cases of a `refused` line follow.
    admitted = NOT_RUN
    for case, origin in zip(plan["cases"], origins, strict=True):
        stated, sends = origin.stated, case["sends"]
        # Two descriptions may each declare an event of one name, so the file that
        # declares the event is part of what an element sends.
        _, declared = stated.schema.event(stated.case.event)
        sender = (
            case["path"][-1]["element"],
            sends["slot"],
            os.path.realpath(declared),
            sends["event"],
        )
        place, name = placed(case["path"][-1]["element"])
        if case["outcome"] == "refused" and origin.line is None:
            entry = reported.setdefault(
                sender, Unreached(place, name, sends["slot"], sends["event"], [])
            )
            if case["refusal"]["code"] not in entry.codes:
                entry.codes.append(case["refusal"]["code"])
            continue
        if origin.line is not None:
            reached.setdefault(sender, set()).add(origin.line.code)
        result = files.setdefault(stated.file, FileResult(stated.file))
        if stated.file not in runs:
            marks[stated.file], wrong = marked(stated.schema.c, settings)
            result.problems.extend(wrong)
            try:
                runs[stated.file] = None if wrong else _Run(stated.schema, settings)
            except (CompileError, SnapshotError) as e:
                result.problems.append(str(e))
                runs[stated.file] = None
        runner = runs[stated.file]
        if runner is None:
            continue
        source = stated.schema.c.model.files[stated.schema.c.model.entry]
        line = stated.case.attempt_line if origin.line is None else origin.line.line
        program = runner.program(stated.case.event)
        given = {"elements": plan["elements"], "case": case}

        def performed(
            runner: _Run = runner,
            program: Asked | CompileError = program,
            origin: Origin = origin,
            given: dict = given,
        ) -> list[str]:
            assert isinstance(program, Asked)
            return runner.performed(program, origin, given)

        if origin.line is not None and admitted != PASSED:
            status, detail = (
                NOT_RUN,
                "the correct case was not run" if admitted == NOT_RUN else UNPASSED,
            )
        elif isinstance(program, CompileError):
            status = NOT_RUN
            detail = f"{program.message}, so the transition cannot be checked"
        else:
            status, detail = runner.checked(performed)
        if origin.line is None:
            admitted = status
        scenarios.setdefault(
            (stated.file, stated.scenario.line), ScenarioResult(stated.scenario.name)
        ).lines.append(
            CaseResult(
                line,
                source.source_lines[line - 1].strip(),
                status,
                detail,
                f"{place}: {name}, {sends['slot']}",
            )
        )
    for (file, _), scenario in sorted(scenarios.items(), key=lambda item: item[0]):
        files[file].scenarios.append(scenario)
    # Each journey with a check, as one chain of attempts that the interface performs.
    plans = planner(read.interface.c, project.folder or ".")
    for path in sorted(running):
        result = files.setdefault(path, FileResult(path))
        if runs.get(path, True) is None:
            # The cases of the file did not run, for a problem that is reported.
            continue
        checker = read.files[path]
        source = checker.model.files[checker.model.entry]
        # A journey runs on the built model of its file, which holds it unless it
        # reads a planned declaration.
        built, unbuilt = planning.built_with_journeys(checker)
        runner = None
        if any(id(journey) not in unbuilt for journey in running[path]):
            try:
                runner = _Run(Schema(built.model, scenarios=True), settings)
            except (CompileError, SnapshotError) as e:
                result.problems.append(str(e))
                continue
        for journey in running[path]:
            through: dict[int, str] = {}
            if runner is None or id(journey) in unbuilt:
                found = _unbuilt(journey, unbuilt)
            else:
                case = runner.schema.c.journey_cases[id(journey)]
                way = _Way(
                    read, plans.journey(path, journey, case), case, runner.schema
                )
                found = runner.journey(case, journey.line, way)
                for line, element in way.element.items():
                    place, name = placed(element)
                    slot = f", {way.slot[line]}" if line in way.slot else ""
                    through[line] = f"{place}: {name}{slot}"
            lines: list[LineResult] = [
                CaseResult(
                    line,
                    source.source_lines[line - 1].strip(),
                    status,
                    detail,
                    through.get(line, ""),
                )
                for line, status, detail in found
            ]
            result.journeys.append(
                JourneyResult(journey.title, journey.story, journey.milestone, lines)
            )
    run.files = sorted(files.values(), key=lambda r: r.path)
    # A `never` line has no case, so a mark may name a line that this run does not run.
    for result in run.files:
        held(result, marks.get(result.path, {}))
    for sender, entry in reported.items():
        entry.codes = [c for c in entry.codes if c not in reached.get(sender, set())]
        if entry.codes:
            run.unreached.append(entry)
    return run


def marked(
    checker: application._Checker, settings: Drive
) -> tuple[dict[int, str], list[str]]:
    """The lines of the checked file that `[[drive.failing]]` marks, by number, with the
    reason of each, and a problem for each mark of the file that names no `when`,
    `refused`, or `never` line of a scenario of an event, or more than one. checker is
    the check of the built model, so a mark of a scenario of a planned event, which that
    model leaves out, is a problem too."""
    path = checker.model.entry
    source = checker.model.files[path]
    cases = {
        scenario.name: case
        for scenario in source.scenarios
        if isinstance(case := checker.cases.found[id(scenario)], EventCase)
    }
    lines: dict[int, str] = {}
    wrong: list[str] = []
    for mark in settings.failing:
        if os.path.realpath(mark.file) != os.path.realpath(path):
            continue
        if mark.scenario in source.left_out:
            item = source.left_out[mark.scenario]
            wrong.append(
                f"{_toml(settings)}:1: [[drive.failing]] marks {_named(mark)}, and "
                f'the event of that scenario is planned for "{item}": the mark '
                "`planned` holds its lines, so remove this one"
            )
            continue
        case = cases.get(mark.scenario)
        if case is None:
            found = []
        elif mark.line is None:
            found = [case.attempt_line]
        else:
            found = [
                number
                for number in (
                    *(v.line for v in case.never),
                    *(r.line for r in case.refused),
                )
                # The line as written, without its indentation: a trailing space counts.
                if source.source_lines[number - 1].lstrip(" \t") == mark.line
            ]
        if len(found) == 1:
            lines[found[0]] = mark.reason
            continue
        if case is None:
            why = "which is no scenario of an event of that file"
        elif not found:
            why = "and no refused or never line of that scenario reads so"
        else:
            numbers = ", ".join(str(n) for n in sorted(found))
            why = f"and that scenario has {len(found)} such lines, at {numbers}"
        wrong.append(
            f"{_toml(settings)}:1: [[drive.failing]] marks {_named(mark)}, {why}"
        )
    return lines, wrong


def _named(mark: Mark) -> str:
    """A mark as a problem names it: the line's text, if it has one, the scenario, and
    the file."""
    line = "" if mark.line is None else f"the line {mark.line!r} of "
    return f'{line}the scenario "{mark.scenario}" of {mark.file}'


def held(result: FileResult, marks: dict[int, str]) -> None:
    """Hold each line of a file's results that a mark names, by its number: one that
    failed is known to fail, and one that passed passed unexpectedly. Each line was
    judged as if it had no mark, so a mark hides no other line."""
    for scenario in result.scenarios:
        for line in scenario.lines:
            reason = marks.get(line.line)
            if reason is None:
                continue
            if line.status == FAILED:
                line.status, line.detail = KNOWN, f"{reason}; {line.detail}"
            elif line.status == PASSED:
                line.status, line.detail = (
                    UNEXPECTED,
                    (
                        f"[[drive.failing]] gives it as known to fail, for {reason}; "
                        "remove the mark"
                    ),
                )


def planned_held(result: FileResult, lines: dict[int, str]) -> None:
    """Hold each line of a scenario of a planned event, by its number, with the item of
    the event: one that failed or could not be checked is planned, and one that passed
    passed unexpectedly. A line that was not run keeps its status."""
    for scenario in result.scenarios:
        for line in scenario.lines:
            item = lines.get(line.line)
            if item is None:
                continue
            if line.status in (FAILED, NOT_CHECKED):
                line.status, line.detail = PLANNED, f"{item}; {line.detail}"
            elif line.status == PASSED:
                line.status, line.detail = (
                    UNEXPECTED,
                    (
                        f'its event is planned for "{item}", and the implementation '
                        "meets this line; remove the mark `planned`"
                    ),
                )


def _toml(settings: Drive) -> str:
    return os.path.normpath(os.path.join(settings.folder, PROJECT_FILE))


class _Way:
    """How the interface performs the `does` steps of an event of one journey. The
    plan of `vard journeys`, on the model that the implementation meets, names the
    element of each step. The case of a step is the case of that element for the
    step's attempt on the state that the implementation holds, as `vard cases` gives
    the case of an element for a scenario's attempt (vard.cases)."""

    def __init__(self, read: Read, served: dict, case: JourneyCase, schema: Schema):
        self.interface = read.interface
        self.elements = read.plan["elements"]
        self.journey = {
            "title": served["title"],
            "file": served["file"],
            "line": served["line"],
        }
        self.schema = schema
        self.states = declared_states(schema)
        # By the line of a step: its element, by the id of the plan; the slots by
        # which the element sends the event; why the interface cannot perform the
        # step, whatever its values; and the slot that sent the attempt.
        self.element: dict[int, int] = {}
        self.senders: dict[int, list] = {}
        self.unserved: dict[int, str] = {}
        self.slot: dict[int, str] = {}
        for step, stated in zip(served["steps"], case.steps, strict=True):
            if stated.event is None:
                continue
            if "unserved" in step:
                self.unserved[stated.line] = f"{NO_ELEMENT}: {step['unserved']}"
                continue
            self.element[stated.line] = step["element"]
            _, declared = schema.event(stated.event)
            try:
                self.senders[stated.line] = self.interface.senders(
                    self.interface.nodes[step["element"]], declared, stated.event
                )
            except Unfit as e:
                self.unserved[stated.line] = f"{NO_CASE}: {e}"

    def given(self, step: StepCase, read: dict, hosts: dict, attempt: dict) -> dict:
        """What the perform command gets for a step: the elements, and the case of the
        step's element for this attempt on the state that was read. An element that
        has no case for it is an Unfit."""
        assert step.event is not None
        before = {
            name: table_records(self.schema.c, read[name], list(info.keys))
            for name, info in self.schema.states.items()
        }
        stated = EventCase(
            step.event,
            step.line,
            before=before,
            hosts=hosts,
            args=attempt["args"],
            actor=attempt.get("actor"),
        )
        self.slot[step.line], found = self.interface.sending(
            self.interface.nodes[self.element[step.line]],
            self.senders[step.line],
            Attempted(stated, self.schema, self.states, "the step"),
        )
        # The state of the case is the state read in a snapshot's form, with each key
        # as the path names it: the state read may spell a key in another way.
        case = {"journey": self.journey, **found, "outcome": "admitted"}
        return {"elements": self.elements, "case": case}


class _Run:
    def __init__(self, schema: Schema, settings: Drive):
        self.schema = schema
        self.prepared = Prepared(schema)
        self.settings = settings
        # One map serves every file of the project, and a file's scenarios may not
        # reach every state.
        self.queries = (
            {}
            if settings.map is None
            else db_snapshot.read_map(schema, settings.map, shared=True)
        )
        self.programs: dict[str, Asked | CompileError] = {}

    def program(self, event: str) -> Asked | CompileError:
        if event not in self.programs:
            try:
                self.programs[event] = asked.event(self.prepared, event, True)
            except CompileError as e:
                self.programs[event] = e
        return self.programs[event]

    def scenario(self, case: EventCase) -> list[tuple[int, str, str]]:
        """The status of each line of a scenario, and why it did not pass."""
        deviations = [*(v.line for v in case.never), *(r.line for r in case.refused)]
        program = self.program(case.event)
        if isinstance(program, CompileError):
            why = f"{program.message}, so the transition cannot be checked"
            return [
                (case.attempt_line, NOT_RUN, why),
                *(
                    (line, NOT_RUN, "the correct case was not run")
                    for line in deviations
                ),
            ]
        observed: list[_Observed] = []

        def correct() -> list[str]:
            observed.append(
                self.attempt(
                    program, case, case.before, case.hosts, case.args, case.actor
                )
            )
            return self.correct(observed[0])

        lines = [(case.attempt_line, *self.checked(correct))]
        if lines[0][1] != PASSED:
            return [*lines, *((line, NOT_RUN, UNPASSED) for line in deviations)]
        for variant in case.never:
            lines.append(
                (
                    variant.line,
                    *self.checked(
                        lambda v=variant: self.never(program, case, v, observed[0])
                    ),
                )
            )
        for refusal in case.refused:
            lines.append(
                (
                    refusal.line,
                    *self.checked(lambda r=refusal: self.refused(program, case, r)),
                )
            )
        return lines

    def journey(
        self, case: JourneyCase, heading: int, way: _Way | None = None
    ) -> list[tuple[int, str, str]]:
        """The status of each `does` step of an event of a journey, and why it did not
        pass. The state is loaded once, before the first of them, and each later step
        runs on the state that was read after the step before it. With way, the
        interface performs each step, through the perform command; a journey with a
        step that the interface cannot perform, whatever its values, is not run."""
        steps = [step for step in case.steps if step.event is not None]
        if not steps:
            return [(heading, NOT_RUN, NO_ATTEMPT)]
        for step in steps:
            assert step.event is not None
            program = self.program(step.event)
            if isinstance(program, CompileError):
                why = f"{program.message}, so the transition cannot be checked"
                return [
                    (s.line, NOT_RUN, why if s is step else JOURNEY_UNRUN)
                    for s in steps
                ]
        if way is not None:
            for step in steps:
                if step.line in way.unserved:
                    return [
                        (
                            s.line,
                            NOT_RUN,
                            way.unserved[step.line] if s is step else JOURNEY_UNRUN,
                        )
                        for s in steps
                    ]
        lines: list[tuple[int, str, str]] = []
        # The state that the implementation holds, as it was last read: none before
        # the load.
        held: dict | None = None
        hosts = case.hosts
        responses: dict[str, dict] = {}
        for step in case.steps:
            if step.event is None:
                # A block under `elsewhere` gives the host values from here on.
                if step.hosts is not None:
                    hosts = step.hosts
                continue
            if lines and lines[-1][1] != PASSED:
                lines.append((step.line, NOT_RUN, STEP_UNPASSED))
                continue
            observed: list[_Observed] = []
            # Why the step's element has no case for the attempt on the state that the
            # implementation holds: the interface then performs nothing of the step.
            unserved: list[str] = []

            def correct(
                step=step, held=held, hosts=hosts, observed=observed, unserved=unserved
            ):
                try:
                    observed.append(self.step(case, step, held, hosts, responses, way))
                except Unfit as e:
                    unserved.append(f"{NO_CASE}: {e}")
                    return []
                except _NoOutcome as e:
                    return e.problems
                return [
                    *self.correct(observed[0]),
                    *observed[0].answer.get("problems", []),
                ]

            status, detail = self.checked(correct)
            if unserved:
                status, detail = NOT_RUN, unserved[0]
            lines.append((step.line, status, detail))
            if status == PASSED:
                held = observed[0].after
                if step.named is not None:
                    responses[step.named] = observed[0].answer["response"]
        return lines

    def step(
        self,
        case: JourneyCase,
        step: StepCase,
        held: dict | None,
        hosts: dict,
        responses: dict[str, dict],
        way: _Way | None = None,
    ) -> _Observed:
        """One attempt of a journey, on the state that the implementation holds. held is
        that state as it was read after the step before, or None for the first attempt,
        which loads the state that the journey starts with. hosts holds the host values
        at the step, and responses what the implementation answered to each named step
        before: an argument that reads a field of one is the value answered. With way,
        the perform command performs the attempt through the step's element."""
        assert step.event is not None
        program = self.program(step.event)
        assert isinstance(program, Asked)
        wrong = misstated(case.stated, program.hosts, "the journey")
        if wrong is not None:
            raise _Unchecked(wrong)
        if held is None:
            stated = state_tables(self.schema, case.before)
            held = self.loaded(stated, case.hosts, "the journey's")
        args = {}
        for name, value in step.args.items():
            if not isinstance(value, Ref):
                args[name] = value
            elif value.field in responses[value.step]:
                args[name] = responses[value.step][value.field]
        attempt: dict = {"event": step.event, "args": args}
        if step.actor is not None:
            attempt["actor"] = step.actor
        through = None if way is None else way.given(step, held, hosts, attempt)
        return self.sent(program, held, hosts, attempt, through)

    def checked(self, problems) -> tuple[str, str]:
        """The status of a line whose problems the given function lists."""
        try:
            found = problems()
        except (_Unchecked, SnapshotError, DecisionError) as e:
            return NOT_CHECKED, str(e)
        # A crash would exit 1, which says that the implementation and the model differ.
        except Exception as e:  # noqa: BLE001 - a case that fails to run must never pass
            return NOT_CHECKED, f"{type(e).__name__}: {e}"
        return (FAILED, "; ".join(found)) if found else (PASSED, "")

    def attempt(
        self,
        program: Asked,
        case: EventCase,
        before: World,
        hosts: dict,
        args: dict,
        actor: str | None,
        through: dict | None = None,
    ) -> _Observed:
        """Load a state, let the implementation perform an attempt on it, and check the
        transition. through is what the perform command gets, for an attempt that an
        element of the interface sends. Its case may hold `shown`, the state that the
        interface shows: that state is loaded, and the perform command stores the state
        before, which is then taken as stated. A case whose lines state another
        host value than the program reads is not checked: a snapshot knows the two by
        one name."""
        misstated = case.misstated(program.hosts)
        if misstated is not None:
            raise _Unchecked(misstated)
        attempt: dict = {"event": case.event, "args": args}
        if actor is not None:
            attempt["actor"] = actor
        stated = state_tables(self.schema, before)
        shown = None if through is None else through["case"].get("shown")
        if shown is None:
            read = self.loaded(stated, hosts, "the scenario's")
        else:
            self.loaded(shown["state"], shown["host"], "the scenario's")
            read = stated
        return self.sent(program, read, hosts, attempt, through)

    def sent(
        self,
        program: Asked,
        read: dict,
        hosts: dict,
        attempt: dict,
        through: dict | None = None,
    ) -> _Observed:
        """Let the implementation perform an attempt on the state that it holds, which
        was read as `read`, and check the transition."""
        if through is None:
            name, argv = "send", self.settings.send
            given = {"state": read, "host": hosts, "attempt": attempt}
        else:
            assert self.settings.perform is not None
            name, argv, given = "perform", self.settings.perform, through
        answer = _answer(self.command(name, argv, given), name)
        if not ({"response", "refused", "stopped"} & set(answer)):
            raise _NoOutcome(answer["problems"])
        merged_hosts = merged(
            self.schema, program.hosts, hosts, answer.get("host", {}), name
        )
        after = self.read()
        verdict = self.verdict(program, read, merged_hosts, attempt, answer, after)
        return _Observed(read, merged_hosts, attempt, answer, after, verdict)

    def loaded(self, stated: dict, hosts: dict, whose: str) -> dict:
        """Load a state, and read it back: the state read must be the state loaded."""
        self.command("load", self.settings.load, {"state": stated, "host": hosts})
        read = self.read()
        differs = difference(self.schema, stated, read)
        if differs:
            raise _Unchecked(f"the state read after the load is not {whose}: {differs}")
        return read

    def verdict(
        self,
        program: Asked,
        before: dict,
        hosts: dict,
        attempt: dict,
        answer: dict,
        after: dict,
    ) -> verify.Verdict:
        snapshot = {"state": before, "host": hosts, "attempt": attempt, "after": after}
        if "response" in answer:
            snapshot["response"] = answer["response"]
        event, file = self.schema.event(attempt["event"])
        relations = app_snapshot.to_relations(
            self.schema, event, file, snapshot, program.hosts, transition=True
        )
        tables = program.answer(relations, None)
        # Without `effects` in the answer, the effects are not compared.
        return verify.verdict(program, tables, answer.get("effects"))

    def correct(self, observed: _Observed) -> list[str]:
        """Where the implementation's transition is not the correct case: the model does
        not admit the attempt, the implementation refused it, or the check of the
        transition does not conform."""
        verdict = observed.verdict
        assert verdict.admission is not None
        problems = []
        if not verdict.admission.admitted:
            problems.append(
                f"the model does not admit the attempt: {verdict.admission.message()}"
            )
        if "refused" in observed.answer:
            problems.append(
                f"the implementation refused the attempt with {observed.answer['refused']}"
            )
        if "stopped" in observed.answer:
            problems.append("the interface stopped the attempt before it sent it")
        if verdict.result != "conforms":
            problems.append(verdict.message())
        return problems

    def refused(
        self,
        program: Asked,
        case: EventCase,
        r: Refusal,
        through: dict | None = None,
    ) -> list[str]:
        """Where the implementation's transition is not the refusal that a `refused`
        line states: the model does not refuse the attempt with the line's code, the
        implementation accepted it or refused it in other words than the code's, or
        the check of the transition does not conform, as when the state changed."""
        observed = self.attempt(
            program, case, r.before, r.hosts, r.args, r.actor, through
        )
        admission = observed.verdict.admission
        assert admission is not None
        problems = []
        if admission.decision != "refused" or admission.code != r.code:
            problems.append(
                f"the model does not refuse the attempt with {r.code}: "
                f"{admission.message()}"
            )
        text = self.settings.codes.get(r.code, r.code)
        if "response" in observed.answer:
            problems.append("the implementation accepted the attempt")
        elif "stopped" in observed.answer:
            # The interface's own check stopped the attempt, so no implementation
            # answered it, and no code is compared: the state must be as it was.
            pass
        elif observed.answer["refused"] != text:
            problems.append(
                f"the implementation refused the attempt with "
                f"{observed.answer['refused']}, and the text of {r.code} is {text}"
            )
        if observed.verdict.result != "conforms":
            problems.append(observed.verdict.message())
        return [*problems, *observed.answer.get("problems", [])]

    def performed(self, program: Asked, origin: Origin, through: dict) -> list[str]:
        """Where the interface did not perform a case: what the check of the attempt
        finds, as for a line of a scenario, and the problems that the perform command
        lists. An interface that gave the attempt no outcome has only its problems."""
        case = origin.stated.case
        try:
            if origin.line is not None:
                return self.refused(program, case, origin.line, through)
            observed = self.attempt(
                program,
                case,
                case.before,
                case.hosts,
                case.args,
                case.actor,
                through,
            )
        except _NoOutcome as e:
            return e.problems
        return [*self.correct(observed), *observed.answer.get("problems", [])]

    def never(
        self, program: Asked, case: EventCase, variant: Variant, observed: _Observed
    ) -> list[str]:
        """Where a `never` line is no control of the check: with its change made to the
        state that the implementation left, the check of the transition does not report
        a mismatch. The changed state is loaded and read back, so that the control also
        shows that the map reads the change."""
        world = {
            name: table_records(self.schema.c, observed.after[name], list(info.keys))
            for name, info in self.schema.states.items()
        }
        try:
            variant.change(world)
        except Inapplicable as e:
            raise _Unchecked(
                f"this line's change cannot be made to the state after the event: {e}"
            ) from None
        read = self.loaded(state_tables(self.schema, world), case.hosts, "this line's")
        verdict = self.verdict(
            program,
            observed.before,
            observed.hosts,
            observed.attempt,
            observed.answer,
            read,
        )
        if verdict.transition == "mismatch":
            return []
        return [f"this result gives {verdict.transition}, not a mismatch"]

    def read(self) -> dict:
        """The state that the implementation holds now, in a snapshot's form."""
        if self.settings.read is not None:
            return self.printed(self.settings.read)
        if self.settings.sqlite is not None:
            found = db_snapshot.sqlite_state(
                self.schema, self.queries, self.settings.sqlite
            )
        else:
            found = db_snapshot.postgres_state(self.schema, self.queries)
        return found["state"]

    def printed(self, argv: tuple[str, ...]) -> dict:
        """The state that the read command prints, in the form that `vard snapshot`
        prints, checked against the model as a state that the map reads is. One
        command serves every file of the project, so a state that this file's model
        does not hold is dropped, as a shared map drops it."""
        text = self.command("read", argv, {})
        try:
            json.loads(text)
        except json.JSONDecodeError as e:
            raise _Unchecked(
                f"the output of the read command is not JSON: {e}"
            ) from None
        try:
            # As a map's database, the output keeps each number exact and each key once.
            found = db_snapshot.exact_json(text, "the output of the read command")
        except SnapshotError as e:
            raise _Unchecked(str(e)) from None
        if (
            not isinstance(found, dict)
            or set(found) != {"state"}
            or not isinstance(found["state"], dict)
        ):
            raise _Unchecked(
                'the read command prints one JSON object, {"state": ...}, as '
                "`vard snapshot` does"
            )
        state = {
            name: table
            for name, table in found["state"].items()
            if name in self.schema.states
        }
        try:
            app_snapshot.state_to_relations(self.schema, {"state": state}, {})
        except SnapshotError as e:
            raise _Unchecked(f"{e}, in the output of the read command") from None
        return state

    def command(self, name: str, argv: tuple[str, ...], given: dict) -> str:
        """Run a command of the project with a snapshot on stdin; return what it prints."""
        try:
            done = subprocess.run(
                argv,
                input=json.dumps(given, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=self.settings.folder,
                check=False,
            )
        except (OSError, ValueError) as e:
            raise _Unchecked(f"the {name} command did not run: {e}") from None
        if done.returncode != 0:
            said = done.stderr.strip()
            raise _Unchecked(
                f"the {name} command exited with {done.returncode}"
                + (f": {said}" if said else "")
            )
        return done.stdout


def answer_of(command: str) -> str:
    return f"the answer of the {command} command"


def _answer(text: str, command: str = "send") -> dict:
    """The answer of the send command or of the perform command: `response`, of an
    attempt that the implementation accepted, or `refused`, the implementation's own
    word for its refusal; `host`, the host values that the implementation had; and
    `effects`, the calls that it performed. The perform command may also list
    `problems`, the ways in which the interface did not perform the case, and with a
    problem it may state no outcome, and then no host value and no effect. In place
    of an outcome, it may answer `"stopped": true`: the interface's own check stopped
    the attempt, which no implementation then answered, and which has no host value
    and no effect."""
    whose = answer_of(command)
    try:
        answer = json.loads(text)
    except json.JSONDecodeError as e:
        raise _Unchecked(f"{whose} is not JSON: {e}") from None
    if not isinstance(answer, dict):
        raise _Unchecked(f"{whose} is one JSON object")
    # The effects, the word of a refusal, and a problem reach no snapshot, whose check
    # would refuse a text that cannot be printed.
    try:
        check_unicode(answer)
    except SnapshotError as e:
        raise _Unchecked(f"{e}, in {whose}") from None
    known = {"response", "refused", "host", "effects"}
    if command == "perform":
        known |= {"problems", "stopped"}
    unknown = set(answer) - known
    if unknown:
        raise _Unchecked(f"{whose} has no {', '.join(sorted(unknown))}")
    problems = answer.get("problems", [])
    if not isinstance(problems, list) or not all(
        isinstance(problem, str) for problem in problems
    ):
        raise _Unchecked(
            f"`problems` of {whose} lists the ways in which the interface did not "
            "perform the case, as text"
        )
    if "stopped" in answer:
        if answer["stopped"] is not True:
            raise _Unchecked(
                f"`stopped` of {whose} is true: the interface's own check stopped the "
                "attempt"
            )
        held = sorted({"response", "refused", "host", "effects"} & set(answer))
        if held:
            raise _Unchecked(
                f"{whose} states that the interface stopped the attempt, and so no "
                + " and no ".join(f"`{key}`" for key in held)
            )
        return answer
    if "response" in answer and "refused" in answer:
        raise _Unchecked(f"{whose} holds exactly one of `response` and `refused`")
    if "response" not in answer and "refused" not in answer:
        if not problems:
            raise _Unchecked(
                f"{whose} holds exactly one of `response` and `refused`"
                + (", or a problem" if command == "perform" else "")
            )
        # Host values and effects belong to an attempt that has an outcome. Without
        # one no transition is judged, so they would be read by nothing.
        if "host" in answer or "effects" in answer:
            raise _Unchecked(
                f"{whose} states no outcome, and so no `host` and no `effects`"
            )
    if "response" in answer and not isinstance(answer["response"], dict):
        raise _Unchecked(f"`response` of {whose} is a table of the response's fields")
    if "refused" in answer and not isinstance(answer["refused"], str):
        raise _Unchecked(f"`refused` of {whose} is a text")
    if not isinstance(answer.get("host", {}), dict):
        raise _Unchecked(f"`host` of {whose} is a table of host values")
    effects = answer.get("effects", [])
    if not isinstance(effects, list) or not all(isinstance(e, str) for e in effects):
        raise _Unchecked(
            f"`effects` of {whose} lists the calls that the implementation "
            "performed, as text"
        )
    return answer


def merged(
    schema: Schema,
    reads: dict[str, HostRead],
    stated: dict,
    reported: dict,
    command: str = "send",
) -> dict:
    """The host values of a case, with those that the send command, or the perform
    command, reported. A reported value replaces the scenario's as a scenario's own
    `given` line replaces a shared one (docs/language-reference.md §11): a value by its
    name, and a row of a host function by its arguments, compared as the model's values. reads holds the host values that
    the event's program reads (Asked.hosts): a function's parameters are those of the
    declaration that the event reads, since another description may declare a function
    of the same name. The rows of a function that the event does not read are not
    compared, and a reported one replaces the scenario's whole."""

    def arguments(params: list[Sort], row: object, where: str):
        """A row's arguments as the program holds them, so that two spellings of one
        value are one argument. None for a row that the check of the snapshot reports."""
        if not isinstance(row, list) or len(row) != len(params) + 1:
            return None
        return tuple(
            app_snapshot.scalar_value(schema, sort, value, where)
            for sort, value in zip(params, row)
        )

    hosts = dict(stated)
    for name, value in reported.items():
        rows = hosts.get(name)
        host = reads[name].host if name in reads else None
        if (
            host is None
            or host.params is None
            or not isinstance(value, list)
            or not isinstance(rows, list)
        ):
            hosts[name] = value
            continue
        params = [schema.sort(t) for _, t in host.params]
        given = {
            arguments(params, row, f"host.{name}[{i}] of {answer_of(command)}")
            for i, row in enumerate(value)
        }
        kept = [
            row
            for i, row in enumerate(rows)
            if (found := arguments(params, row, f"host.{name}[{i}]")) is None
            or found not in given
        ]
        hosts[name] = [*kept, *value]
    return hosts


def difference(schema: Schema, stated: dict, read: dict) -> str | None:
    """Where the state read differs from the stated one, compared as the model's values,
    so that two spellings of one value, such as of a timestamp, are equal."""
    wanted = app_snapshot.state_to_relations(schema, {"state": stated}, {})
    found = app_snapshot.state_to_relations(schema, {"state": read}, {})
    for name, info in schema.states.items():
        held = state_relation(name)
        want = {str(row[0]) for row in wanted[held]}
        got = {str(row[0]) for row in found[held]}
        if want - got:
            return f"{name} lacks {min(want - got)}"
        if got - want:
            return f"{name} holds {min(got - want)}, which was not loaded"
        for name_of_field in schema.stored(info):
            relation = field_relation(name, name_of_field)
            changed = set(wanted[relation]) ^ set(found[relation])
            if changed:
                key = min(str(row[0]) for row in changed)
                return f"{name}[{key}].{name_of_field} differs"
    return None
