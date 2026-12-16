"""Read the `scenario` declarations of a model (docs/language-reference.md §11).

Each line of a scenario is an ordinary expression, which the checker reads as it reads
`requires` and `ensures`: `given` and `refused` as a requirement reads, `then` and `never`
as a postcondition reads. This module adds what a scenario alone needs: that a line has
the form of a value at a path, and that the value is concrete, so that the line can
supply the state, the argument, or the result it states. A record's existence is shown
by these values, so the checker's presence rule does not apply to these lines.

The result is a case for each scenario, in the form of a snapshot's values
(vard.app_snapshot), which vard.model_scenarios runs.
"""

from __future__ import annotations

import copy
import datetime
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from vard import model as m
from vard import times
from vard.decimals import DecimalError, canonical, parse

if TYPE_CHECKING:
    from vard.application import _Checker


class _Absent:
    """What `absent` and `missing PATH` state: no value at the path."""

    def __repr__(self) -> str:
        return "absent"


ABSENT = _Absent()
# The first step of the path of a line that states a host value (`_Reader.once`): a
# state may have the name of a host value that a line reads through its description.
HOST = object()

# Each state's records by key, each with all its fields. A key is the text of the
# record's identity, or a tuple of them when its key has several fields.
World = dict[str, dict[object, dict]]


class Inapplicable(Exception):
    """A line's change cannot be made to a state: the state holds no record that the
    line names."""


@dataclass
class Variant:
    """A `never` line: the correct result with one change. change makes that change to
    another state after the event, such as the state that an implementation left, and
    raises Inapplicable when it cannot."""

    line: int
    after: World
    change: Callable[[World], None]


@dataclass
class Refusal:
    """A `refused` line: the correct attempt with one change. changed says what the
    line changes: `argument`, with the argument's name, `state`, `host`, or `actor`."""

    line: int
    code: str
    before: World
    hosts: dict
    args: dict
    actor: str | None
    changed: str
    argument: str | None = None


@dataclass
class ExpectedEffects:
    """An `effects` line: each action with its parameters' types and values."""

    line: int
    calls: list[tuple[str, list[tuple[m.TypeRef, object]]]]


@dataclass
class EventCase:
    event: str
    attempt_line: int
    before: World = field(default_factory=dict)
    hosts: dict = field(default_factory=dict)
    args: dict = field(default_factory=dict)
    actor: str | None = None
    after: World = field(default_factory=dict)
    response: dict = field(default_factory=dict)
    # The `then` lines of the state, and of each field of the response.
    state_lines: list[int] = field(default_factory=list)
    response_lines: dict[str, int] = field(default_factory=dict)
    admitted: int | None = None
    effects: ExpectedEffects | None = None
    never: list[Variant] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)
    # The host value that the lines state under each name.
    stated: dict[str, m.DescribedHost] = field(default_factory=dict)

    def misstated(self, reads: dict) -> str | None:
        """Why the event cannot read the host values that the lines state: a line
        states one host value, and the event reads another of its name, which has the
        same name in a snapshot. reads is the host values that the event reads
        (vard.asked.Asked.hosts)."""
        return misstated(self.stated, reads, "the scenario")


def misstated(stated: dict[str, m.DescribedHost], reads: dict, what: str) -> str | None:
    """Why a program cannot read the host values that the lines of a scenario or of
    a journey state: `stated` holds the host value that they state under each name,
    and `reads` the host values that the program reads."""
    for name, host in stated.items():
        if name in reads and reads[name].host is not host:
            return (
                f"{what} states a host value named {name}, and "
                f"{reads[name].reader} reads another one of that name; "
                "a snapshot cannot tell them apart"
            )
    return None


@dataclass
class Edit:
    """A `reports` line: the code, and the text of the file that the edit changes."""

    line: int
    code: str
    files: dict[str, str]


@dataclass
class RuleCase:
    clean: int
    reports: list[Edit] = field(default_factory=list)


Case = EventCase | RuleCase


@dataclass
class _Built:
    """A record, an input, or a field group that a line writes: its fields as they are written."""

    target: (
        object  # an m.Shape, an m.Input, or an (m.Shape, m.FieldGroup) of a field group
    )
    fields: dict[str, object]


@dataclass(frozen=True)
class _Key:
    expr: m.Expr


class _Unreadable(Exception):
    def __init__(self, line: int, message: str):
        self.line = line
        self.message = message


class _Restated(_Unreadable):
    """A line that states what a line before it states."""


VALUES = "a literal, a `let`, a record, `with`, or a set"


class _Start(Protocol):
    """What `given` lines state: the records of each state, and the host values."""

    before: World
    hosts: dict


class Cases:
    """The case of each scenario that the model's files hold, by the scenario's id."""

    def __init__(self, checker: _Checker):
        self.c = checker
        self.found: dict[int, Case] = {}

    def read_file(self, path: str, source: m.SourceFile) -> None:
        c = self.c
        stating = any(s.attempt is not None for s in source.scenarios)
        if not stating and not any(journey.runs for journey in source.journeys):
            c.file = path
            for e in source.givens[:1]:
                c.report(
                    _line(e),
                    "a `given` line outside a scenario is stated by every scenario of "
                    "an event and every journey with a check in its file, and this "
                    "file has none",
                )
        if not source.scenarios:
            return
        c.file, c.scope = path, c.scopes[path]
        saved = c.presence, c.guarded
        c.presence, c.guarded = False, frozenset()
        try:
            names: dict[str, int] = {}
            # The problems of the shared `given` lines do not depend on the scenario,
            # so the first scenario of an event reports them.
            shared_reported = False
            for scenario in source.scenarios:
                if scenario.name in names:
                    c.report(
                        scenario.line,
                        f'scenario "{scenario.name}" is declared twice; first on line '
                        f"{names[scenario.name]}",
                    )
                names.setdefault(scenario.name, scenario.line)
                reader = _Reader(c, path, scenario, source.givens, not shared_reported)
                case = reader.read()
                shared_reported = shared_reported or scenario.attempt is not None
                if case is not None:
                    self.found[id(scenario)] = case
        finally:
            c.presence, c.guarded = saved


class _Values:
    """Read the values that the lines of a scenario or of a journey write: a value at a
    path of a state, a host value, an argument, and a field of a response."""

    what = "a scenario"  # whose lines these are, for a message

    def __init__(self, checker: _Checker, path: str):
        self.c = checker
        self.file = path
        # Whether this reader reports the problems of the file's `given` lines.
        self.report_shared = True
        self.reading: set[tuple[str, str]] = set()
        # Whether a line that fills the state was reported, so that no later line
        # reports a record for lacking what that line would have given.
        self.broken = False
        # The paths that `given` lines and `then` lines have stated, with their lines.
        self.stated_at: dict[tuple, int] = {}
        # The host value that the lines state under each name, with the first line.
        self.hosts_stated: dict[str, tuple[m.DescribedHost, int]] = {}

    def guarded(self, read, *args) -> None:
        """Run the reading of one line; report what it cannot read at that line, and go
        on, so that one run reports every line."""
        try:
            read(*args)
        except _Unreadable as e:
            self.c.report(e.line, e.message)

    def given(self, e: m.Expr, case: _Start, word: str) -> None:
        c = self.c
        line = _line(e)
        if word == "given" or self.report_shared:
            c.condition(e, {}, True)
        if not (isinstance(e, m.Compare) and e.op == "=="):
            raise _Unreadable(line, "write a `given` line as NAME == VALUE")
        if isinstance(e.left, m.Call):
            name, row = self.host_row(e.left, e.right, case.hosts, line)
            self.once(word, [HOST, name, *row], line)
            return
        parts = self.path(e.left, line)
        if parts[0] == "before":
            parts = parts[1:]
        host, rest = self.host_of(parts)
        self.once(word, [HOST, host.name, *rest] if host is not None else parts, line)
        self.before_or_host(
            parts, self.constant(e.right), case.before, case.hosts, line
        )

    def before_or_host(
        self, parts: list, raw: object, world: World, hosts: dict, line: int
    ) -> str | None:
        """State a value of a state or of a host value, and say which of the two the
        line names: `state` or `host`."""
        host, rest = self.host_of(parts)
        if host is not None:
            # The check of the expression reports a function that the line names as
            # a value.
            if host.params is None:
                self.host_value(host, rest, raw, hosts, line)
            return "host"
        state, steps = self.state_of(parts)
        if state is not None:
            self.put(world, state, steps, raw, line)
            return "state"
        if parts and self.c.lookup(parts[0]) is None:
            return None  # the check of the expression reports the name
        raise _Unreadable(line, "this line states a state or a host value")

    def host_of(self, parts: list) -> tuple[m.DescribedHost | None, list]:
        """The host value that a path names, by its name or through the name of its
        description, as `Source.now`, and the steps of the path after it."""
        for count in (2, 1):
            names = parts[:count]
            if len(names) == count and all(isinstance(name, str) for name in names):
                decl = self.c.lookup(".".join(names))
                if decl is not None and decl.kind == "host":
                    return decl.obj, parts[count:]  # type: ignore[return-value]
        return None, parts

    def state_of(self, parts: list) -> tuple[m.State | None, list]:
        """The state that a path names, by its name or through the name of its
        description, as `Store.items`, and the steps of the path after it (§11)."""
        state, steps = self.state_by(parts, 2)
        return (state, steps) if state is not None else self.state_by(parts, 1)

    def state_by(self, parts: list, count: int) -> tuple[m.State | None, list]:
        """The state that the first `count` parts of a path name, and the steps of
        the path after them."""
        names = parts[:count]
        if len(names) == count and all(isinstance(name, str) for name in names):
            decl = self.c.lookup(".".join(names))
            if decl is not None and decl.kind == "state":
                return decl.obj, parts[count:]  # type: ignore[return-value]
        return None, parts

    def host_value(
        self, host: m.DescribedHost, rest: list, raw: object, hosts: dict, line: int
    ) -> None:
        """State a host value, under the name that a snapshot knows it by: its
        declared name."""
        if rest:
            raise _Unreadable(line, f"state a whole value of host {host.name}")
        self.stating(host, line)
        if raw is ABSENT and host.type.optional:
            hosts[host.name] = None  # the host has no value
        elif raw is ABSENT:
            hosts.pop(host.name, None)
        elif self.holds_records(host):
            hosts[host.name] = self.host_records(host, raw, line)
        else:
            hosts[host.name] = self.finish(raw, host.type, line)

    def stating(self, host: m.DescribedHost, line: int) -> None:
        """Record that a line states a host value. A snapshot knows a host value by
        its declared name, so the lines of one scenario state one host value of a
        name."""
        known, at = self.hosts_stated.setdefault(host.name, (host, line))
        if known is not host:
            raise _Unreadable(
                line,
                f"this line and line {at} state two host values named {host.name}; "
                "a snapshot cannot tell them apart",
            )

    def holds_records(self, host: m.DescribedHost) -> bool:
        """Whether a host value is a set of whole records (vard.schema.Schema)."""
        base, _ = self.c.unalias(host.type)
        return (
            base is not None
            and base.name == "set"
            and base.item is not None
            and isinstance(target := self.c.resolve(base.item), m.Shape)
            and target.is_entity
        )

    def host_records(self, host: m.DescribedHost, raw: object, line: int) -> object:
        """A host value's records, each with every field it holds, in a state's form."""
        base, _ = self.c.unalias(host.type)
        assert base is not None and base.item is not None
        shape = self.c.resolve(base.item)
        assert isinstance(shape, m.Shape)
        keys = [f for f in shape.fields if f.identity]
        if not keys:
            raise _Unreadable(
                line, f"{shape.name} has no identity, so {host.name} holds no record"
            )
        table = self.records(raw, shape, keys, host.name, line)
        return snapshot_table(table, keys)

    def host_row(
        self, call: m.Call, right: m.Expr, hosts: dict, line: int
    ) -> tuple[str, list]:
        """Add a row of a host function's table, and return the name that a snapshot
        knows the function by, with what names the row among the lines that state one
        (`row_path`). That name is the declared one, also where the line calls the
        function through the name of its description. A second value for the arguments
        replaces the first."""
        decl = self.c.lookup(call.name)
        if decl is None or decl.kind != "host" or decl.obj.params is None:  # type: ignore[union-attr]
            raise _Unreadable(line, f"{call.name} is not a host function")
        host: m.DescribedHost = decl.obj  # type: ignore[assignment]
        self.stating(host, line)
        written = dict(call.kwargs)
        params = host.params or ()
        values = [*call.args]
        if len(values) > len(params):
            raise _Unreadable(
                line, f"{call.name} takes {len(params)} arguments, not {len(values)}"
            )
        for name, _ in params[len(values) :]:
            if name not in written:
                raise _Unreadable(line, f"{call.name} needs its parameter {name}")
            values.append(written[name])
        row = [
            self.finish(self.constant(v), t, line)
            for v, (_, t) in zip(values, params, strict=True)
        ]
        rows = hosts.setdefault(host.name, [])
        rows[:] = [r for r in rows if not self.same_row(r[:-1], row, params)]
        raw = self.constant(right)
        if not self.holds_records(host):
            value = self.finish(raw, host.type, line)
            # A row without a value: the function has none for these arguments.
            rows.append([*row, None if value is ABSENT else value])
        elif raw is not ABSENT:
            rows.append([*row, self.host_records(host, raw, line)])
        elif host.type.optional:
            # A function of an optional type has no set for these arguments.
            rows.append([*row, None])
        return host.name, self.row_path(row, params)

    def same_row(self, one: list, other: list, params) -> bool:
        """Whether two lists of arguments name one row of a host function. They
        compare as the model holds them, so two spellings of one number or of one time
        name one row, and a set compares as its items, whatever their order (§4.13)."""
        return self.row_path(one, params) == self.row_path(other, params)

    def row_path(self, row: list, params) -> list[str]:
        """What names a row of a host function among the lines that state one."""
        return [
            repr(self.in_one_order(value, t))
            for value, (_, t) in zip(row, params, strict=True)
        ]

    def in_one_order(self, value: object, t: m.TypeRef) -> object:
        """An argument of a host function as the model holds it: each number and each
        time in one spelling, a record as its identity, and the items of each set in
        one order, inside a structure or a list too."""
        if value is ABSENT:
            return value  # no value, which no text of a value names
        base, _ = self.c.unalias(t)
        if base is None:
            return value
        if not isinstance(value, (list, dict)):
            return key_text(identity(value), self.c.sort(held_type(self.c, t)))
        if base.item is not None and isinstance(value, list):
            items = [self.in_one_order(item, base.item) for item in value]
            if base.name != "set":
                return items
            texts = {
                json.dumps(item, sort_keys=True, default=_unwritten): item
                for item in items
            }
            return [texts[text] for text in sorted(texts)]
        found = self.c.fields_of(base) if isinstance(value, dict) else None
        if found is None:
            return value
        _, types = found
        assert isinstance(value, dict)
        value = {**self.defaults(base, types, value), **value}
        return {
            name: self.in_one_order(held, types[name]) if name in types else held
            for name, held in sorted(value.items(), key=lambda item: str(item[0]))
        }

    def defaults(self, t: m.TypeRef, types: dict, value: dict) -> dict:
        """The defaults of the fields that a structure leaves out, as a snapshot fills
        them: none for a patch, which holds only the fields that it sets."""
        c = self.c
        target = c.resolve(t)
        if isinstance(target, m.Input) and any(
            i.partial for i in c.projection(target)[0]
        ):
            return {}
        shape = c.shape_of(target)
        if shape is None:
            return {}
        found: dict = {}
        for f in shape.fields:
            if f.name not in types or f.name in value or f.default is None:
                continue
            try:
                held = self.finish(self.default(f.default, shape), f.type, f.line)
            except _Unreadable:
                continue  # a computed default, which a scenario cannot compute
            if held is not ABSENT:  # an optional field left out stays out
                found[f.name] = held
        return found

    # The form of a line

    def once(self, word: str, parts: list, line: int) -> None:
        """Lines that state one result state each path once: a later line would replace
        an earlier one, whose value then goes unchecked. A record and a field of it are
        one path, as a state and its record are."""
        path = (word, *self.normal(parts))
        for earlier, at in self.stated_at.items():
            shared = min(len(earlier), len(path))
            if earlier[:shared] == path[:shared]:
                raise _Restated(line, f"this line states what line {at} states")
        self.stated_at[path] = line

    def normal(self, parts: list) -> list:
        """The steps of a path, comparable with those of another: a state by its
        declared name, however the line names it, as `assign` holds it, and a record's
        key in the form that `assign` holds it."""
        if parts[0] == HOST:
            return parts
        start = 1 if parts[0] in ("before", "after") else 0
        named = self.record_named(parts[start:])
        if named is not None:
            state, key, steps = named
            return [*parts[:start], state, key, *steps]
        state, steps = self.state_of(parts[start:])
        if state is None:
            return parts  # the check of the expression reports the name
        return [*parts[:start], state.name, *steps]

    def record_named(self, parts: list) -> tuple[str, object, list] | None:
        """The state, by its declared name, and the key of the record that a path of a
        state names, with the steps of the path after the key: the record itself, or a
        field of it. None for a path that states a whole state."""
        state, steps = self.state_of(parts)
        if state is None or not steps or not isinstance(steps[0], _Key):
            return None
        shape = self.shape_of_state(state, _line(steps[0].expr))
        keys = [f for f in shape.fields if f.identity]
        return state.name, self.key(steps[0].expr, keys), steps[1:]

    def stated(self, e: m.Expr, line: int, word: str) -> tuple[m.Expr, object]:
        """The path that a line states a value at, and the value."""
        match e:
            case m.Compare(op="==", left=left, right=right):
                return left, self.constant(right)
            case m.Missing(path=path):
                return path, ABSENT
        raise _Unreadable(
            line, f"write a `{word}` line as PATH == VALUE or missing PATH"
        )

    def path(self, e: m.Expr, line: int) -> list:
        match e:
            case m.Path(names=names):
                return list(names)
            case m.Select(base=base, names=names):
                return [*self.path(base, line), *names]
            case m.Index(base=base, key=key):
                return [*self.path(base, line), _Key(key)]
        raise _Unreadable(line, "the left side of this line is not a path")

    # Values

    def constant(self, e: m.Expr) -> object:
        """The value that an expression writes, or a report that it writes none: a
        scenario supplies its values, so it cannot compute them."""
        c = self.c
        match e:
            case m.Str(value=value) | m.Int(value=value) | m.Bool(value=value):
                return value
            case m.Dec(text=text):
                return text
            case m.Neg(expr=m.Int(value=value)):
                return -value
            case m.Neg(expr=m.Dec(text=text)):
                return f"-{text}"
            case m.Absent():
                return ABSENT
            case m.SetLit(items=items) | m.ListLit(items=items):
                return [self.constant(x) for x in items]
            case m.Path(names=(name,)) if c.bare_let(name) is not None:
                define, file = c.bare_let(name)  # type: ignore[misc]
                return self.let(define, file)
            case m.Call(name=name) if (group := c.group_of(name)) is not None:
                return self.built(group, e)
            case m.Call(name=name):
                decl = c.lookup(name)
                if decl is not None and isinstance(decl.obj, m.Shape):
                    return self.built(decl.obj, e)
                if decl is not None and isinstance(decl.obj, m.Input):
                    return self.built(decl.obj, e)
            case m.With(base=base, patches=patches, fields=fields, line=line):
                found = self.constant(base)
                if not isinstance(found, _Built):
                    raise _Unreadable(line, "`with` here updates a record")
                written = dict(found.fields)
                for patch in patches:
                    written |= self.spread(patch, line)
                for name, value in fields:
                    self.place(found.target, written, name, self.constant(value), line)
                return _Built(found.target, written)
        raise _Unreadable(_line(e), f"{self.what} states a value: {VALUES}")

    def default(self, default: m.Expr, shape: m.Shape) -> object:
        """A field's default, read in the file that declares the field."""
        c = self.c
        saved = c.scope, c.file
        file = c.origin[id(shape)]
        c.scope, c.file = c.scopes[file], file
        try:
            return self.constant(default)
        finally:
            c.scope, c.file = saved

    def let(self, define: m.AppDefine, file: str) -> object:
        c = self.c
        key = (file, define.name)
        if key in self.reading:
            raise _Unreadable(define.line, f"let {define.name} reads itself")
        self.reading.add(key)
        saved = c.scope, c.file
        c.scope, c.file = c.scopes[file], file
        try:
            return self.constant(define.expr)
        finally:
            c.scope, c.file = saved
            self.reading.discard(key)

    def built(
        self, target: m.Shape | m.Input | tuple[m.Shape, m.FieldGroup], call: m.Call
    ) -> _Built:
        written: dict[str, object] = {}
        for arg in call.args:
            written |= self.spread(arg, call.line)
        if isinstance(target, m.Input):
            # `T(x)` takes the fields that input T names.
            keep = self.c.input_fields(target)
            written = {name: v for name, v in written.items() if name in keep}
        for name, value in call.kwargs:
            self.place(target, written, name, self.constant(value), call.line)
        return _Built(target, written)

    def place(
        self, target: object, written: dict, name: str, value: object, line: int
    ) -> None:
        """Give a value that a line builds the field `name`. An input holds the fields of a group of its record one by one, and the group is a view of them (§4.9): the group gives each of its fields, `absent` to a field that its value leaves out, and `absent` for the group gives `absent` to each."""
        if not isinstance(target, m.Input):
            written[name] = value
            return
        members = self.c.input_groups(target).get(name)
        if members is None:
            written[name] = value
            return
        if value is not ABSENT and not (
            isinstance(value, _Built) and isinstance(value.target, tuple)
        ):
            raise _Unreadable(
                line, f"{target.name}.{name} takes a value of the field group"
            )
        for member in members:
            given = value.fields if isinstance(value, _Built) else {}
            written[member] = given.get(member, ABSENT)

    def spread(self, e: m.Expr, line: int) -> dict[str, object]:
        found = self.constant(e)
        if not isinstance(found, _Built):
            raise _Unreadable(line, "this value takes its fields from a record")
        return found.fields

    def response_value(self, raw: object, r: m.Returned, line: int) -> object:
        """A response field's value in a snapshot's form. A record that the response
        holds lists every field it stores, its identity too, and a set of them takes a
        state's form."""
        c = self.c
        base, _ = c.unalias(r.type)
        if base is not None and base.name == "set" and base.item is not None:
            shape = c.resolve(base.item)
            if isinstance(shape, m.Shape) and shape.is_entity:
                keys = [f for f in shape.fields if f.identity]
                return snapshot_table(
                    self.records(raw, shape, keys, r.name, line), keys
                )
        shape = c.resolve(base) if base is not None else None
        if isinstance(shape, m.Shape) and shape.is_entity:
            return self.record(raw, shape, line)
        return self.finish(raw, r.type, line)

    def finish(self, raw: object, t: m.TypeRef, line: int) -> object:
        """A value in a snapshot's form, for a place of type t."""
        c = self.c
        if raw is ABSENT:
            return ABSENT
        base, _ = c.unalias(t)
        if base is None:
            return raw
        if base.item is not None:
            if not isinstance(raw, list):
                raise _Unreadable(line, f"{c.show(t)} takes a list or a set")
            return [self.finish(item, base.item, line) for item in raw]
        if base.name == "int" and isinstance(raw, str):
            # The checker takes a decimal spelling of a whole number where an int
            # stands, and a snapshot holds an int as an integer.
            try:
                number = parse(raw)
            except DecimalError:
                return raw  # the checks of the value report it
            return int(number) if number.denominator == 1 else raw
        if not isinstance(raw, _Built):
            return raw
        target = c.resolve(base)
        match target:
            case m.Shape(is_entity=True):
                return self.identity(raw, target, line)
            case m.Shape():
                return self.complete(raw, target, line, stored=False)
            case m.Input():
                return self.input_value(raw, target, line)
            case (m.Shape() as shape, m.FieldGroup() as group):
                return self.group_value(raw, shape, group, line)
        raise _Unreadable(line, f"{c.show(t)} takes no record")

    def group_value(
        self, raw: _Built, shape: m.Shape, group: m.FieldGroup, line: int
    ) -> dict:
        """A value of a field group, with the fields of the group that it gives: a field left out takes its default where the group's value is read, and an optional one stays absent."""
        if raw.target != (shape, group):
            raise _Unreadable(
                line, f"{shape.name}.{group.name} takes a value of its own"
            )
        members = {name for name, _ in group.members}
        found: dict[str, object] = {}
        lacks: list[str] = []
        for f in shape.fields:
            if f.name not in members:
                continue
            value = raw.fields.get(f.name, ABSENT)
            if value is ABSENT:
                if not f.type.optional and f.default is None:
                    lacks.append(f.name)
                continue
            found[f.name] = self.finish(value, f.type, line)
        if lacks:
            raise _Unreadable(
                line, f"this {shape.name}.{group.name} lacks {', '.join(lacks)}"
            )
        return found

    def identity(self, raw: _Built, shape: m.Shape, line: int) -> object:
        """A reference to a record is its identity."""
        field, value = self.given_identity(raw, shape, line)
        return self.finish(value, field.type, line)

    def given_identity(
        self, raw: _Built, shape: m.Shape, line: int
    ) -> tuple[m.AppField, object]:
        """The identity field of a record that a line writes, and the value that the record
        gives it: the value that the line writes, or else the default of the field."""
        keys = [f for f in shape.fields if f.identity]
        if len(keys) == 1:
            if keys[0].name in raw.fields:
                return keys[0], raw.fields[keys[0].name]
            if keys[0].default is not None:
                return keys[0], self.default(keys[0].default, shape)
        raise _Unreadable(
            line, f"this value does not give the identity of {shape.name}"
        )

    def complete(self, raw: _Built, shape: m.Shape, line: int, stored: bool) -> dict:
        """A record with every field it holds. A field left out takes its default, and
        an optional one stays absent. A snapshot's record lists every field it stores,
        because a rule that reads a field without a value finds nothing to read."""
        found: dict[str, object] = {}
        lacks: list[str] = []
        for f in shape.fields:
            value = raw.fields.get(f.name, ABSENT)
            if value is ABSENT and f.default is not None and stored:
                value = self.default(f.default, shape)
            if value is ABSENT:
                if not f.type.optional and f.default is None:
                    lacks.append(f.name)
                continue
            found[f.name] = self.finish(value, f.type, line)
        if lacks:
            raise _Unreadable(
                line,
                f"this {shape.name} lacks {', '.join(lacks)}: a record here lists every "
                f"field it holds",
            )
        return found

    def input_value(self, raw: _Built, inp: m.Input, line: int) -> dict:
        c = self.c
        fields = c.input_fields(inp)
        partial = any(i.partial for i in c.projection(inp)[0])
        defaults = c.defaulted(inp)
        declared = c.patch_fields(inp)
        found: dict[str, object] = {}
        absent: list[str] = []
        for group in c.input_groups(inp):
            # The input holds the fields of the group one by one (`place`), and the group is a view of them.
            fields.pop(group, None)
        for name, t in fields.items():
            if name not in raw.fields:
                if not partial and not t.optional and name not in defaults:
                    raise _Unreadable(
                        line, f"this {inp.name} lacks {name}: it is not optional"
                    )
                continue
            value = self.finish(raw.fields[name], t, line)
            if value is ABSENT:
                kept = name in declared and not declared[name].optional
                if kept and name not in defaults:
                    # A patch clears only a field that a record may lack (§4.9).
                    raise _Unreadable(
                        line,
                        f"{inp.name}.{name} cannot be absent: it is not optional and "
                        "has no default",
                    )
                absent.append(name)
            else:
                found[name] = value
        if partial and absent:
            found["absent"] = absent
        return found

    # Records in a state

    def assign(self, world: World, parts: list, raw: object, line: int) -> None:
        """Put a value at a path of a state: the whole state, a record, or a field."""
        if not parts or not isinstance(parts[0], str):
            raise _Unreadable(line, "this line states a state")
        state, steps = self.state_of(parts)
        if state is None:
            return  # the check of the expression reports it
        self.put(world, state, steps, raw, line)

    def put(
        self, world: World, state: m.State, steps: list, raw: object, line: int
    ) -> None:
        """Put a value at a path under a state, which a world holds under the state's
        declared name."""
        c = self.c
        name = state.name
        shape = self.shape_of_state(state, line)
        keys = [f for f in shape.fields if f.identity]
        table = world.setdefault(name, {})
        if not steps:
            world[name] = self.records(raw, shape, keys, name, line)
            return
        first, *rest = steps
        if not isinstance(first, _Key):
            raise _Unreadable(line, f"write {name}[KEY] to read a record of {name}")
        key = self.key(first.expr, keys)
        if not rest:
            if raw is ABSENT:
                if key in table:
                    del table[key]
                elif not self.broken:
                    raise _Unreadable(line, f"{name} holds no record {_shown(key)}")
                return
            record = self.record(raw, shape, line)
            if _key_of(self.c, record, keys) != key:
                raise _Unreadable(
                    line,
                    f"this record's identity is {_shown(_key_of(self.c, record, keys))}, not "
                    f"{_shown(key)}",
                )
            table[key] = record
            return
        if key not in table:
            if self.broken:
                return
            raise _Unreadable(line, f"{name} holds no record {_shown(key)}")
        if rest[0] in {f.name for f in keys}:
            raise _Unreadable(
                line, f"{rest[0]} is the record's identity: state the record"
            )
        found = c.fields_of_decl(shape)
        assert found is not None
        self.set_field(table[key], found[1], rest, raw, line)

    def set_field(
        self,
        value: dict,
        fields: dict[str, m.TypeRef],
        steps: list,
        raw: object,
        line: int,
    ) -> None:
        step, *rest = steps
        if not isinstance(step, str) or step not in fields:
            return  # the check of the expression reports it
        t = fields[step]
        if rest:
            inner = value.get(step)
            found = self.c.fields_of(t)
            if not isinstance(inner, dict) or found is None:
                raise _Unreadable(line, f"{step} holds no fields to change")
            self.set_field(inner, found[1], rest, raw, line)
        elif raw is ABSENT:
            value.pop(step, None)
        else:
            value[step] = self.finish(raw, t, line)

    def shape_of_state(self, state: m.State, line: int) -> m.Shape:
        shape = self.c.resolve(state.type.item) if state.type.item is not None else None
        if not isinstance(shape, m.Shape) or not shape.is_entity:
            raise _Unreadable(line, f"state {state.name} is not a set of entities")
        return shape

    def records(
        self, raw: object, shape: m.Shape, keys: list[m.AppField], name: str, line: int
    ) -> dict[object, dict]:
        if raw is ABSENT:
            return {}
        if not isinstance(raw, list):
            raise _Unreadable(line, f"{name} is a set of records")
        table: dict[object, dict] = {}
        for item in raw:
            record = self.record(item, shape, line)
            key = _key_of(self.c, record, keys)
            if key in table:
                raise _Unreadable(line, f"{name} holds two records {_shown(key)}")
            table[key] = record
        return table

    def record(self, raw: object, shape: m.Shape, line: int) -> dict:
        if not isinstance(raw, _Built) or raw.target is not shape:
            raise _Unreadable(line, f"this place holds a {shape.name} record")
        return self.complete(raw, shape, line, stored=True)

    def key(self, e: m.Expr, keys: list[m.AppField]) -> object:
        """The key that a path writes, in the form that _key_of gives."""
        if isinstance(e, m.Keys):
            return tuple(self.key_part(item, f) for item, f in zip(e.items, keys))
        return self.key_part(e, keys[0])

    def key_part(self, e: m.Expr, f: m.AppField) -> str:
        """A record that the path writes as the key gives the value of its identity."""
        value = self.constant(e)
        while isinstance(value, _Built) and isinstance(value.target, m.Shape):
            value = self.given_identity(value, value.target, _line(e))[1]
        return held_key(self.c, value, f)


class _Reader(_Values):
    def __init__(
        self,
        checker: _Checker,
        path: str,
        scenario: m.Scenario,
        shared: list[m.Expr],
        report_shared: bool,
    ):
        super().__init__(checker, path)
        self.s = scenario
        # The file's `given` lines outside its scenarios, which this one states first.
        self.shared = shared
        self.report_shared = report_shared

    def read(self) -> Case | None:
        if self.s.attempt is None:
            return self.rule_case()
        return self.event_case(self.s.attempt)

    # A scenario of the rules of descriptions

    def rule_case(self) -> RuleCase | None:
        c = self.c
        if self.s.clean is None:
            return None
        case = RuleCase(self.s.clean)
        codes = {tree.rule.code for tree in c.rules.found}
        for report in self.s.reports:
            if report.code not in codes:
                c.report(report.line, f"{report.code} is not the code of a rule here")
            files, count, chain = edited(c, self.file, report.old, report.new)
            if count != 1:
                c.report(
                    report.line,
                    f'"{report.old}" occurs {count} times in {", ".join(chain)}, not once',
                )
                continue
            case.reports.append(Edit(report.line, report.code, files))
        return case

    # A scenario of an event

    def event_case(self, attempt: m.ScenarioAttempt) -> EventCase | None:
        c = self.c
        event = c.attempt(attempt.call, attempt.line, {})
        case = EventCase(attempt.call.name, attempt.line, actor=attempt.actor)
        # A scenario's own line replaces a shared line on the same path, so the two
        # are stated once each, under words of their own.
        for word, lines, report in (
            ("shared", self.shared, self.report_shared),
            ("given", self.s.given, True),
        ):
            for e in lines:
                try:
                    self.given(e, case, word)
                except _Unreadable as problem:
                    self.broken = True
                    if report:
                        c.report(problem.line, problem.message)
        case.admitted = self.s.admitted
        if event is None:
            return None
        with c.reading_actors_of(event):
            if attempt.actor is not None and attempt.actor not in c.actors:
                c.report(attempt.line, f"{attempt.actor} is not a declared actor")
            self.event_lines(event, attempt, case)
        case.stated = {name: host for name, (host, _) in self.hosts_stated.items()}
        return case

    def event_lines(
        self, event: m.AppEvent, attempt: m.ScenarioAttempt, case: EventCase
    ) -> None:
        c = self.c
        self.guarded(self.arguments, event, attempt.call, case)
        case.after = copy.deepcopy(case.before)
        env = {**c.params(event.params), "actor": None}
        result = {**env, **{r.name: r.type for r in event.returns}}
        for e in self.s.then:
            self.guarded(self.then, e, event, result, case)
        if self.s.admitted is None:
            for r in event.returns:
                if not r.type.optional and r.name not in case.response_lines:
                    c.report(
                        attempt.line,
                        f"{event.name} returns {r.name}: state it with "
                        f"`then {r.name} == VALUE`",
                    )
        if self.s.effects is not None:
            self.guarded(self.effects, self.s.effects, case)
        for e in self.s.never:
            self.guarded(self.never, e, env, case)
        for r in self.s.refused:
            self.guarded(self.refused, r, event, env, case)

    def arguments(self, event: m.AppEvent, call: m.Call, case: EventCase) -> None:
        params = dict(event.params)
        names = [name for name, _ in event.params]
        written = [*zip(names, call.args), *call.kwargs]
        for name, value in written:
            if name not in params:
                continue  # the check of the call reports it
            found = self.finish(self.constant(value), params[name], call.line)
            if found is not ABSENT:
                case.args[name] = found

    def then(self, e: m.Expr, event: m.AppEvent, env: dict, case: EventCase) -> None:
        c = self.c
        line = _line(e)
        c.condition(e, env, True)
        left, raw = self.stated(e, line, "then")
        parts = self.path(left, line)
        returned = {r.name: r for r in event.returns}
        self.once("then", parts, line)
        if len(parts) == 1 and parts[0] in returned:
            r = returned[parts[0]]
            if raw is not ABSENT:
                case.response[r.name] = self.response_value(raw, r, line)
            case.response_lines[r.name] = line
            return
        if parts[0] != "after":
            raise _Unreadable(
                line,
                "a `then` line reads as `ensures` reads: write after.STATE, or a field "
                f"of the response of {event.name}",
            )
        self.assign(case.after, parts[1:], raw, line)
        case.state_lines.append(line)

    def effects(self, line: m.ScenarioEffects, case: EventCase) -> None:
        c = self.c
        calls = []
        for call in line.calls:
            if not isinstance(call, m.Call):
                raise _Unreadable(
                    line.line, "an effect is a call of a described action"
                )
            decl = c.lookup(call.name)
            if decl is None or decl.kind != "action":
                raise _Unreadable(line.line, f"{call.name} is not a described action")
            params = decl.obj.params  # type: ignore[attr-defined]
            c.call_with(call, params, {})
            written = {name: v for (name, _), v in zip(params, call.args)}
            written |= dict(call.kwargs)
            calls.append(
                (
                    call.name,
                    [
                        (
                            t,
                            self.finish(self.constant(written[name]), t, line.line)
                            if name in written
                            else ABSENT,
                        )
                        for name, t in params
                    ],
                )
            )
        case.effects = ExpectedEffects(line.line, calls)

    def never(self, e: m.Expr, env: dict, case: EventCase) -> None:
        c = self.c
        line = _line(e)
        c.condition(e, env, True)
        if self.s.admitted is not None:
            raise _Unreadable(
                line,
                "`never` changes the result that `then` lines state, and `then admitted` "
                "states none",
            )
        left, raw = self.stated(e, line, "never")
        parts = self.path(left, line)
        if parts[0] != "after":
            raise _Unreadable(
                line, "a `never` line reads as `ensures` reads: write after.STATE"
            )

        # A line that replaces or changes a record of the stated result makes no such
        # change to a state that lacks the record: writing the record there would add
        # one, and the line would be a mismatch for another reason than it states.
        named = self.record_named(parts[1:])
        held = named is not None and named[1] in case.after.get(named[0], {})

        def change(world: World) -> None:
            if named is not None and held and named[1] not in world.get(named[0], {}):
                raise Inapplicable(f"{named[0]} holds no record {_shown(named[1])}")
            try:
                self.assign(world, parts[1:], raw, line)
            except _Unreadable as problem:
                raise Inapplicable(problem.message) from None

        after = copy.deepcopy(case.after)
        self.assign(after, parts[1:], raw, line)
        case.never.append(Variant(line, after, change))

    def refused(
        self, r: m.ScenarioRefusal, event: m.AppEvent, env: dict, case: EventCase
    ) -> None:
        c = self.c
        # An imported event reports codes that the scenario's file does not declare.
        if r.code not in c.reports(event):
            c.code_ref(m.CodeRef(r.code, (), r.line), {})
        c.condition(r.change, env, True)
        before = copy.deepcopy(case.before)
        hosts = copy.deepcopy(case.hosts)
        args = copy.deepcopy(case.args)
        actor = case.actor
        changed, argument = "actor", None
        match r.change:
            case m.Missing(path=m.Path(names=("actor",))):
                actor = None
            case m.IsKind(expr=m.Path(names=("actor",)), kind=kind, negated=False):
                actor = kind
            case m.Compare(left=m.Call() as call, right=right, op="=="):
                self.host_row(call, right, hosts, r.line)
                changed = "host"
            case _:
                left, raw = self.stated(r.change, r.line, "refused")
                parts = self.path(left, r.line)
                # `before.items` names the state, also when a parameter is `items`.
                of_state = parts[0] == "before"
                if of_state:
                    parts = parts[1:]
                params = dict(event.params)
                if not of_state and parts and parts[0] in params:
                    self.change_argument(args, params, parts, raw, r.line)
                    changed, argument = "argument", parts[0]
                else:
                    kind = self.before_or_host(parts, raw, before, hosts, r.line)
                    changed = "host" if kind == "host" else "state"
        case.refused.append(
            Refusal(r.line, r.code, before, hosts, args, actor, changed, argument)
        )

    def change_argument(
        self,
        args: dict,
        params: dict[str, m.TypeRef],
        parts: list,
        raw: object,
        line: int,
    ) -> None:
        name, *rest = parts
        t = params[name]
        if not rest:
            if raw is ABSENT:
                args.pop(name, None)
            else:
                args[name] = self.finish(raw, t, line)
            return
        inner = args.get(name)
        found = self.c.fields_of(t)
        if not isinstance(inner, dict) or found is None:
            raise _Unreadable(line, f"{name} holds no fields to change")
        self.set_field(inner, found[1], rest, raw, line)


def snapshot_table(records: dict[object, dict], keys: list[m.AppField]) -> object:
    """A set of records in a snapshot's form: a table under their identities, or a list
    when their key has several fields."""
    if len(keys) > 1:
        return list(records.values())
    identity = keys[0].name
    return {
        str(key): {k: v for k, v in record.items() if k != identity}
        for key, record in records.items()
    }


def table_records(
    c: _Checker, table: object, keys: list[m.AppField]
) -> dict[object, dict]:
    """A set of records of a snapshot, each under its key with all its fields: what
    snapshot_table reads."""
    if len(keys) > 1:
        assert isinstance(table, list)
        return {_key_of(c, record, keys): dict(record) for record in table}
    assert isinstance(table, dict)
    identity = keys[0]
    return {
        held_key(c, ident, identity): {identity.name: ident, **record}
        for ident, record in table.items()
    }


def _key_of(c: _Checker, record: dict, keys: list[m.AppField]) -> object:
    if len(keys) == 1:
        return held_key(c, record[keys[0].name], keys[0])
    return tuple(held_key(c, record[f.name], f) for f in keys)


def held_type(c: _Checker, t: m.TypeRef) -> m.TypeRef:
    """The type of the value that a snapshot holds for a value of type t: a reference
    to a record is the identity of that record."""
    shape = c.resolve(t)
    if isinstance(shape, m.Shape) and shape.is_entity:
        keys = [f for f in shape.fields if f.identity]
        if len(keys) == 1:
            return held_type(c, keys[0].type)
    return t


def held_key(c: _Checker, value: object, f: m.AppField) -> str:
    """The text of the value of a field that keys a record."""
    return key_text(identity(value), c.sort(held_type(c, f.type)))


def _unwritten(value: object) -> object:
    """A value that JSON cannot write, in a form that no written text takes: `absent`
    stays apart from the text "absent"."""
    return {"": repr(value)}


def identity(value: object) -> object:
    """A value as a snapshot holds it where it refers to a record: a record that a line
    writes gives the identity of that record."""
    while isinstance(value, _Built) and isinstance(value.target, m.Shape):
        keys = [k.name for k in value.target.fields if k.identity]
        if len(keys) != 1 or keys[0] not in value.fields:
            break
        value = value.fields[keys[0]]
    return value


def key_text(value: object, sort: object) -> str:
    """One text for a value of a key, whatever its spelling: 1.0 and 1.00 are one number,
    and two offsets may name one time, so they name one record."""
    text = str(value)
    try:
        if sort == "number":
            return canonical(parse(text))
        if sort == "timestamp":
            moment = times.timestamp(text)
            if moment is not None:
                return moment.astimezone(datetime.UTC).isoformat()
    except (DecimalError, ValueError, OverflowError):
        pass  # the checks of the value report it, and the reader of the snapshot a time beyond the years at the offset of UTC
    return text


def _shown(key: object) -> str:
    return ", ".join(key) if isinstance(key, tuple) else str(key)


def _line(e: m.Expr) -> int:
    return e.line  # type: ignore[union-attr]


def edited(
    c: _Checker, path: str, old: str, new: str
) -> tuple[dict[str, str], int, list[str]]:
    """The text of the file on path's chain that holds old, with new in its place; how
    many times old occurs on the chain; and the chain. The text of a scenario does not
    count, since each `reports` line writes the text it edits."""
    chain = c.chain_files(path)
    count = 0
    files: dict[str, str] = {}
    for file in chain:
        source = c.model.files[file]
        text = "\n".join(source.source_lines) + "\n"
        masked = _masked(source)
        found = masked.count(old) if old else 0
        count += found
        if found == 1:
            at = masked.index(old)
            files[file] = text[:at] + new + text[at + len(old) :]
    return files, count, chain


def _masked(source: m.SourceFile) -> str:
    """The file's text with each scenario's lines blank, at the same offsets."""
    lines = list(source.source_lines)
    for scenario in source.scenarios:
        at = scenario.line - 1
        indent = _indent(lines[at])
        lines[at] = " " * len(lines[at])
        at += 1
        while at < len(lines) and (
            not lines[at].strip() or _indent(lines[at]) > indent
        ):
            lines[at] = " " * len(lines[at])
            at += 1
    return "\n".join(lines) + "\n"


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())
