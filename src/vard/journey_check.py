"""Check the journeys of a model's files (docs/language-reference.md §12).

A journey names its actor, the declared element where that actor starts, if it names
one, in each block `at` the declared element where the block's steps happen, and in
each step an event or an action, a state or a host value, or a text. The check
resolves each name in the journey's file and checks the arguments of a step. It
judges no order, and nothing here runs a step against the model.

A journey with a check runs (vard.model_journeys). For such a journey the check also
reads the values that its lines state (vard.journey_cases), and keeps the case that
`vard scenarios` runs. A journey without a check states no value for a run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from vard import journey_cases
from vard import model as m

if TYPE_CHECKING:
    from vard.application import _Checker

LITERAL = "an argument of a step is a literal: a text, a number, true, false, or absent"


def check(c: _Checker, path: str, source: m.SourceFile) -> None:
    """Report each problem of the journeys of one file."""
    if not source.journeys:
        return
    contract = c.contract_of(path)
    actors = {name for name, _, _ in contract.actors} if contract is not None else set()
    c.file, c.scope = path, c.scopes[path]
    saved = c.presence
    # A step's `absent` for a parameter that is not optional is a problem.
    c.presence = True
    # The problems of the file's `given` lines do not depend on the journey, so the
    # first journey that runs reports them, unless a scenario of an event has.
    report_shared = not any(s.attempt is not None for s in source.scenarios)
    try:
        titles: dict[str, int] = {}
        for journey in source.journeys:
            if journey.title in titles:
                c.report(
                    journey.line,
                    f'journey "{journey.title}" is declared twice; first on line '
                    f"{titles[journey.title]}",
                )
            titles.setdefault(journey.title, journey.line)
            _actor(c, actors, journey.actor, journey.line)
            if journey.start is not None:
                _element(c, journey.start, journey.line)
            places: set[int] = set()
            for step in journey.steps:
                if step.at is not None and step.at.line not in places:
                    places.add(step.at.line)
                    _element(c, step.at.name, step.at.line)
                if step.actor is not None:
                    _actor(c, actors, step.actor, step.line)
                _step(c, step, journey.runs)
            if not journey.runs:
                journey_cases.unchecked(c, journey)
                continue
            # The lines of a journey that runs show a record's existence by their
            # values, as the lines of a scenario do (vard.scenario_cases).
            kept = c.presence, c.guarded
            c.presence, c.guarded = False, frozenset()
            try:
                c.journey_cases[id(journey)] = journey_cases.read(
                    c, path, journey, source.givens, report_shared
                )
            finally:
                c.presence, c.guarded = kept
            report_shared = False
    finally:
        c.presence = saved


def _element(c: _Checker, name: str, line: int) -> None:
    decl = c.lookup(name)
    if decl is None or decl.kind != "ui":
        c.report(line, f"{name} is not a declared element")


def _actor(c: _Checker, actors: set[str], actor: str, line: int) -> None:
    if actor not in actors:
        c.report(line, f"{actor} is not a declared actor")


def _step(c: _Checker, step: m.JourneyStep, runs: bool) -> None:
    if step.word == "does":
        assert step.call is not None
        _does(c, step.call, runs)
    elif step.word == "sees":
        assert step.name is not None
        decl = c.lookup(step.name)
        if decl is None or decl.kind not in ("state", "host"):
            c.report(step.line, f"{step.name} is not a state or a host value")
        elif isinstance(decl.obj, m.DescribedHost) and decl.obj.params is not None:
            c.report(
                step.line,
                f"{step.name} takes parameters; a step sees a host value without them",
            )
    elif not step.text:
        c.report(step.line, "an `elsewhere` step says what the actor does there")


def _does(c: _Checker, call: m.Call, runs: bool) -> None:
    decl = c.lookup(call.name)
    if decl is None or decl.kind not in ("event", "action"):
        c.report(call.line, f"{call.name} is not an event or an action")
        return
    if runs and decl.kind == "event":
        return  # vard.journey_cases reads the arguments of an attempt
    values = [*call.args, *(value for _, value in call.kwargs)]
    if not all(literal(value) for value in values):
        c.report(call.line, LITERAL)
        return
    params = decl.obj.params  # type: ignore[attr-defined]
    types, named = c.argument_types(call, params, {}, events=False)
    c.arguments(call, params, types, named, {}, events=False, partial=True)


def literal(e: m.Expr) -> bool:
    """Whether an argument of a step is a literal: a text, a number, `true`, `false`,
    or `absent`."""
    if isinstance(e, m.Neg):
        return isinstance(e.expr, (m.Int, m.Dec))
    return isinstance(e, (m.Str, m.Int, m.Dec, m.Bool, m.Absent))
