"""Read the values of the journeys that the model runs (docs/language-reference.md §12.3).

A journey with a check runs: a `then` line under a `does` step, or a `sees` step with a
value. Its lines then state values as the lines of a scenario do (vard.scenario_cases):
the state and the host values that it starts with, the arguments of each attempt, what
the host chooses for a response, and what each check compares.

This module reads those lines once, for `vard check`, and reports each line that it cannot
read. The result is a case for each journey that runs, which vard.model_journeys runs
against the model. A value of a state stays in the form of a scenario's world: each
record under its key, with every field that it holds.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from vard import model as m
from vard.scenario_cases import (
    ABSENT,
    HOST,
    World,
    _Key,
    _key_of,
    _line,
    _shown,
    _Unreadable,
    _Values,
)

if TYPE_CHECKING:
    from vard.application import _Checker


@dataclass(frozen=True)
class Ref:
    """An argument that reads a field of the response of a step before it."""

    step: str
    field: str


@dataclass
class StateCheck:
    """What a line states of a state: `then after.STATE... == VALUE`, `then missing
    after.STATE[KEY]...`, or `sees STATE == VALUE`. key is None for the whole state,
    and fields names a field under the record. value is the records of the state by
    key, a record, or the value of a field, and ABSENT for `missing`."""

    line: int
    state: str
    key: object | None
    fields: tuple[str, ...]
    value: object


@dataclass
class ResponseCheck:
    """`then FIELD == VALUE` or `then missing FIELD` for a field of the response."""

    line: int
    name: str
    value: object


@dataclass
class HostCheck:
    """`sees HOST == VALUE`: the host values that hold VALUE under the host's name,
    or none of that name for a host that has no value."""

    line: int
    host: m.DescribedHost
    hosts: dict


Check = StateCheck | ResponseCheck | HostCheck


@dataclass
class StepCase:
    """One step of a journey that runs. event is the event of a `does` step that the
    model runs, and None for a step that takes no part in the run. hosts holds what a
    block under `elsewhere` states: the host values from the next step on."""

    line: int
    word: str
    event: str | None = None
    actor: str | None = None
    args: dict[str, object] = field(default_factory=dict)
    named: str | None = None
    chosen: dict = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    hosts: dict | None = None


@dataclass
class JourneyCase:
    before: World = field(default_factory=dict)
    hosts: dict = field(default_factory=dict)
    # The `given` lines that state the start, the file's lines among them.
    given_lines: list[int] = field(default_factory=list)
    steps: list[StepCase] = field(default_factory=list)
    # The host value that the lines state under each name.
    stated: dict[str, m.DescribedHost] = field(default_factory=dict)


NO_CHECK = (
    "this journey has no check, so the model does not run it: give it a check, which "
    "is a `then` line under a `does` step of an event or a `sees` step with a value, "
    "or remove "
)


def unchecked(c: _Checker, journey: m.Journey) -> None:
    """Report the lines of a journey without a check that state a value for a run, so
    that no journey looks as if the model ran it. Each message names what to remove:
    a block that loses its lines keeps no colon."""
    for e in journey.given[:1]:
        c.report(
            _line(e),
            f"a `given` line states a value for a run; {NO_CHECK}the `given` lines "
            "before the first step",
        )
    for step in journey.steps:
        if step.named is not None:
            c.report(
                step.line,
                f"`as {step.named}` names a response of a run; {NO_CHECK}"
                f"`as {step.named}`",
            )
        for e in step.given[:1]:
            c.report(
                _line(e),
                f"a `given` line states a value for a run; {NO_CHECK}the block that "
                "holds this line, with the colon of its step",
            )


def read(
    c: _Checker,
    path: str,
    journey: m.Journey,
    shared: list[m.Expr],
    report_shared: bool,
) -> JourneyCase:
    """The case of a journey that runs. Each line that cannot be read is reported."""
    return _Reader(c, path, journey, shared, report_shared).read()


# What one model means for a step and for a check.
STEPS = "each of its steps names an event, a state, or a host value of the chain"


class _Reader(_Values):
    what = "a journey"

    def __init__(
        self,
        checker: _Checker,
        path: str,
        journey: m.Journey,
        shared: list[m.Expr],
        report_shared: bool,
    ):
        super().__init__(checker, path)
        self.j = journey
        self.shared = shared
        self.report_shared = report_shared
        self.case = JourneyCase()
        # The event of each step that `as` names, by the name, once the step is read.
        self.named: dict[str, m.AppEvent] = {}
        # The host values as the lines read so far leave them.
        self.hosts: dict = {}
        self.names = {step.named for step in journey.steps if step.named is not None}
        self.chain = {os.path.realpath(file) for file in checker.chain_files(path)}

    def read(self) -> JourneyCase:
        c = self.c
        case = self.case
        # A journey's own line replaces a line of the file on the same path, so the
        # two are stated once each, under words of their own.
        for word, lines, report in (
            ("shared", self.shared, self.report_shared),
            ("given", list(self.j.given), True),
        ):
            for e in lines:
                case.given_lines.append(_line(e))
                try:
                    self.state_of_chain(e)
                except _Unreadable as problem:
                    # No other reader holds a line of the file to the chain, so this
                    # one reports it whoever reports the file's lines.
                    self.broken = True
                    c.report(problem.line, problem.message)
                    continue
                try:
                    self.given(e, case, word)
                except _Unreadable as problem:
                    self.broken = True
                    if report:
                        c.report(problem.line, problem.message)
        self.hosts = case.hosts
        for step in self.j.steps:
            # The `given` lines of a step state a response of their own.
            self.stated_at = {}
            found = StepCase(step.line, step.word, actor=step.actor or self.j.actor)
            self.guarded(self.step, step, found)
            case.steps.append(found)
        case.stated = {name: host for name, (host, _) in self.hosts_stated.items()}
        return case

    def step(self, step: m.JourneyStep, found: StepCase) -> None:
        if step.word == "does":
            assert step.call is not None
            self.does(step, step.call, found)
        elif step.word == "sees":
            assert step.name is not None
            if step.value is not None:
                found.checks.append(self.seen(step.name, step.value, step.line))
        elif step.given:
            # A line changes one host value, or one row of a host function, and the
            # block keeps every other value that the lines before it state.
            hosts = copy.deepcopy(self.hosts)
            for e in step.given:
                self.guarded(self.outside, e, hosts)
            found.hosts = self.hosts = hosts

    # A `does` step

    def does(self, step: m.JourneyStep, call: m.Call, found: StepCase) -> None:
        c = self.c
        decl = c.lookup(call.name)
        if decl is None or decl.kind not in ("event", "action"):
            return  # vard.journey_check reports the name
        if decl.kind == "action":
            if step.named is not None:
                c.report(
                    step.line,
                    f"{call.name} is an action, and an action gives no response: "
                    f"remove `as {step.named}`",
                )
            for e in (*step.given, *step.then)[:1]:
                c.report(
                    _line(e),
                    f"{call.name} is an action, and the model runs no action: a step "
                    "of an action takes no block",
                )
            return
        event: m.AppEvent = decl.obj  # type: ignore[assignment]
        self.one_model(call.name, decl.file, step.line)
        found.event = event.name
        with c.reading_actors_of(event):
            self.arguments(event, call, found)
        self.guarded(self.name_response, step, event, found)
        returned = {r.name: r for r in event.returns}
        for e in step.given:
            self.guarded(self.choice, e, event, returned, found)
        for r in event.returns:
            if r.value is None and not r.type.optional and r.name not in found.chosen:
                c.report(
                    step.line,
                    f"{event.name} returns {r.name}, which the host chooses: state it "
                    f"under the step with `given {r.name} == VALUE`",
                )
        env = {**c.params(event.params), "actor": None}
        result = {**env, **{r.name: r.type for r in event.returns}}
        for e in step.then:
            self.guarded(self.then, e, event, returned, result, found)

    def one_model(self, name: str, file: str, line: int, so: str = STEPS) -> None:
        """A journey that runs is a run of one model: the file's chain. `so` says
        what follows for the line."""
        if os.path.realpath(file) not in self.chain:
            raise _Unreadable(
                line,
                f"{name} is not of this file's chain; a journey with a check runs on "
                f"one model, so {so}",
            )

    def state_of_chain(self, e: m.Expr) -> None:
        """A `given` line that states a state names one of the file's chain, as a
        check does: a world holds a state under its declared name, which a state of
        another root may share."""
        if not isinstance(e, m.Compare) or isinstance(e.left, m.Call):
            return
        line = _line(e)
        try:
            parts = self.path(e.left, line)
        except _Unreadable:
            return  # the reader of the line reports it
        if parts[0] == "before":
            parts = parts[1:]
        if self.host_of(parts)[0] is not None:
            return
        state, steps = self.state_of(parts)
        if state is None:
            return
        written = ".".join(parts[: len(parts) - len(steps)])
        decl = self.c.lookup(written)
        assert decl is not None
        self.one_model(
            written, decl.file, line, "a `given` line states a state of the chain"
        )

    def name_response(
        self, step: m.JourneyStep, event: m.AppEvent, found: StepCase
    ) -> None:
        c = self.c
        name = step.named
        if name is None:
            return
        if name in self.named:
            raise _Unreadable(step.line, f"two steps of this journey are named {name}")
        if c.lookup(name) is not None or c.bare_let(name) is not None:
            raise _Unreadable(
                step.line,
                f"`as {name}`: the file reads another {name}; give the step a name "
                "of its own",
            )
        self.named[name] = event
        found.named = name

    def arguments(self, event: m.AppEvent, call: m.Call, found: StepCase) -> None:
        """The arguments of an attempt: each a written value, or NAME.FIELD, a field of
        the response of a step before that `as NAME` names. The step gives every
        parameter, as the `when` line of a scenario does."""
        c = self.c
        params = dict(event.params)
        names = [name for name, _ in event.params]
        if len(call.args) > len(names):
            noun = "argument" if len(names) == 1 else "arguments"
            c.report(
                call.line,
                f"{call.name} takes {len(names)} {noun}, not {len(call.args)}",
            )
            return
        written = [*zip(names, call.args), *call.kwargs]
        plain: list[tuple[str, m.Expr]] = []
        supplied: set[str] = set()
        # The checker below reads only the written values, so it would not see a
        # parameter that one argument gives as a read of a response and another as a
        # value.
        given = [name for name, _ in written]
        twice = next((name for name in given if given.count(name) > 1), None)
        if twice is not None:
            c.report(call.line, f"{call.name} receives {twice} twice")
            return
        for name, value in written:
            early = self.early(value)
            if early is not None:
                c.report(
                    call.line,
                    f"`{early}` names the response of this step or of a step after "
                    "it: a line reads a name of `as` only after its step",
                )
                supplied.add(name)
                continue
            ref = self.reference(value)
            if ref is None or name not in params:
                plain.append((name, value))
                supplied.add(name)
                continue
            supplied.add(name)
            returned = {r.name: r for r in self.named[ref.step].returns}
            if ref.field not in returned:
                c.report(
                    call.line,
                    f"{ref.step}.{ref.field}: the response of "
                    f"{self.named[ref.step].name} has no field {ref.field}",
                )
                continue
            t = returned[ref.field].type
            if not c.fits(value, t, params[name]):
                c.report(
                    call.line,
                    f"parameter {name} of {call.name} is {c.show(params[name])}, not "
                    f"{c.show(t)}",
                )
            elif t.optional and not params[name].optional:
                c.report(
                    call.line,
                    f"parameter {name} of {call.name} is not optional, but "
                    f"`{ref.step}.{ref.field}` may be missing",
                )
            else:
                found.args[name] = ref
        # The checker reads the written values as it reads the arguments of any call.
        rest = m.Call(call.name, (), call.line, tuple(plain))
        types, named = c.argument_types(rest, event.params, {}, events=False)
        c.arguments(rest, event.params, types, named, {}, events=False, partial=True)
        missing = [name for name in names if name not in supplied]
        if missing:
            c.report(
                call.line,
                f"{call.name} needs every parameter in a journey with a check; "
                f"missing {', '.join(missing)}",
            )
        for name, value in plain:
            if name in params:
                self.guarded(self.argument, name, value, params[name], call, found)

    def argument(
        self, name: str, value: m.Expr, t: m.TypeRef, call: m.Call, found: StepCase
    ) -> None:
        got = self.finish(self.constant(value), t, call.line)
        if got is not ABSENT:
            found.args[name] = got

    def reference(self, e: m.Expr) -> Ref | None:
        """The read of a response that an argument writes, if it writes one: NAME.FIELD
        for a name that `as` gave a step before."""
        if isinstance(e, m.Path) and len(e.names) == 2 and e.names[0] in self.named:
            return Ref(e.names[0], e.names[1])
        return None

    def early(self, e: m.Expr) -> str | None:
        """The name of `as` that an argument reads before its step has given it."""
        if isinstance(e, m.Path) and e.names[0] in self.names - self.named.keys():
            return e.names[0]
        return None

    def choice(
        self,
        e: m.Expr,
        event: m.AppEvent,
        returned: dict[str, m.Returned],
        found: StepCase,
    ) -> None:
        """`given FIELD == VALUE` under a step: what the host chooses for a field of
        the response of this step."""
        line = _line(e)
        form = (
            f"write this line as FIELD == VALUE, for a field of the response of "
            f"{event.name} that the host chooses"
        )
        if not (isinstance(e, m.Compare) and e.op == "=="):
            raise _Unreadable(line, form)
        if not (isinstance(e.left, m.Path) and len(e.left.names) == 1):
            raise _Unreadable(line, form)
        name = e.left.names[0]
        if name not in returned:
            raise _Unreadable(
                line,
                f"{name} is no field of the response of {event.name}; a `given` line "
                "under a step states what the host chooses for one",
            )
        r = returned[name]
        if r.value is not None:
            raise _Unreadable(
                line,
                f"{event.name} computes {name}, so the host does not choose it: "
                f"check it with `then {name} == VALUE`",
            )
        self.c.condition(e, {name: r.type}, True)
        self.once("given", [name], line)
        raw = self.constant(e.right)
        if raw is not ABSENT:
            found.chosen[name] = self.response_value(raw, r, line)

    # Checks

    def then(
        self,
        e: m.Expr,
        event: m.AppEvent,
        returned: dict[str, m.Returned],
        env: dict,
        found: StepCase,
    ) -> None:
        c = self.c
        line = _line(e)
        c.condition(e, env, True)
        left, raw = self.stated(e, line, "then")
        parts = self.path(left, line)
        # Each `then` line is a check of its own, so two lines may read one path.
        if len(parts) == 1 and parts[0] in returned:
            r = returned[parts[0]]
            value = raw if raw is ABSENT else self.response_value(raw, r, line)
            found.checks.append(ResponseCheck(line, r.name, value))
            return
        if parts[0] != "after":
            raise _Unreadable(
                line,
                "a `then` line reads as `ensures` reads: write after.STATE, or a field "
                f"of the response of {event.name}",
            )
        found.checks.append(self.state_check(parts[1:], raw, line, "after."))

    def seen(self, name: str, value: m.Expr, line: int) -> Check:
        """`sees NAME == VALUE`: the state as the steps before left it, or the host
        value as it holds now."""
        c = self.c
        decl = c.lookup(name)
        if decl is None or decl.kind not in ("state", "host"):
            raise _Unreadable(line, "")  # vard.journey_check reports the name
        self.one_model(name, decl.file, line)
        t = decl.obj.type  # type: ignore[union-attr]
        got = c.expr(value, {}, True)
        if not c.fits(value, got, t):
            raise _Unreadable(line, f"{name} is {c.show(t)}, not {c.show(got)}")
        c.literals(value, t)
        raw = self.constant(value)
        if decl.kind == "state":
            return self.state_check(name.split("."), raw, line)
        host: m.DescribedHost = decl.obj  # type: ignore[assignment]
        if host.params is not None:
            raise _Unreadable(line, "")  # vard.journey_check reports the parameters
        hosts: dict = {}
        self.host_value(host, [], raw, hosts, line)
        return HostCheck(line, host, hosts)

    def state_check(
        self, parts: list, raw: object, line: int, before: str = ""
    ) -> StateCheck:
        """What a line states at a path of a state, in the form that vard.scenario_cases
        puts at that path (`put`): the whole state, a record, or a field. `before` is
        what the line writes before the state, for a message."""
        c = self.c
        if not parts or not isinstance(parts[0], str):
            raise _Unreadable(line, "this line states a state")
        state, steps = self.state_of(parts)
        if state is None:
            raise _Unreadable(line, "")  # the check of the expression reports it
        written = ".".join(parts[: len(parts) - len(steps)])
        decl = c.lookup(written)
        assert decl is not None
        self.one_model(written, decl.file, line)
        # A world holds a state under its declared name.
        name = state.name
        shape = self.shape_of_state(state, line)
        keys = [f for f in shape.fields if f.identity]
        if not steps:
            if raw is ABSENT:
                # A set is never missing, only empty (§4.4).
                raise _Unreadable(
                    line,
                    f"{name} is a set, and a set is never missing: write "
                    f"`{before}{written} == {{}}` for a state that holds no record",
                )
            return StateCheck(
                line, name, None, (), self.records(raw, shape, keys, name, line)
            )
        first, *rest = steps
        if not isinstance(first, _Key):
            raise _Unreadable(line, f"write {name}[KEY] to read a record of {name}")
        key = self.key(first.expr, keys)
        if not rest:
            if raw is ABSENT:
                return StateCheck(line, name, key, (), ABSENT)
            record = self.record(raw, shape, line)
            if _key_of(c, record, keys) != key:
                raise _Unreadable(
                    line,
                    f"this record's identity is {_shown(_key_of(c, record, keys))}, "
                    f"not {_shown(key)}",
                )
            return StateCheck(line, name, key, (), record)
        found = c.fields_of_decl(shape)
        assert found is not None
        fields = found[1]
        for at, step in enumerate(rest):
            if not isinstance(step, str) or step not in fields:
                raise _Unreadable(line, "")  # the check of the expression reports it
            t = fields[step]
            if at == len(rest) - 1:
                value = raw if raw is ABSENT else self.finish(raw, t, line)
                return StateCheck(line, name, key, tuple(rest), value)
            inner = c.fields_of(t)
            if inner is None:
                raise _Unreadable(line, f"{step} holds no fields to read")
            fields = inner[1]
        raise AssertionError("a path under a record names a field")

    # An `elsewhere` step

    def outside(self, e: m.Expr, hosts: dict) -> None:
        """`given HOST == VALUE` under `elsewhere`: a host value that the outside step
        changes."""
        c = self.c
        line = _line(e)
        c.condition(e, {}, True)
        only = (
            "a `given` line under `elsewhere` states a host value: only a step of "
            "the model changes a state"
        )
        if not (isinstance(e, m.Compare) and e.op == "=="):
            raise _Unreadable(line, "write a `given` line as NAME == VALUE")
        if isinstance(e.left, m.Call):
            name, row = self.host_row(e.left, e.right, hosts, line)
            self.once("given", [HOST, name, *row], line)
            return
        parts = self.path(e.left, line)
        host, rest = self.host_of(parts)
        if host is None:
            raise _Unreadable(line, only)
        self.once("given", [HOST, host.name, *rest], line)
        if host.params is None:
            self.host_value(host, rest, self.constant(e.right), hosts, line)

    def guarded(self, read, *args) -> None:
        """Run the reading of one line; report what it cannot read at that line, and go
        on. A line that another check has reported raises with no message."""
        try:
            read(*args)
        except _Unreadable as e:
            if e.message:
                self.c.report(e.line, e.message)
