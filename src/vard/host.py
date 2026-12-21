"""What a host reads of a model (docs/host.md).

A host is the program that serves a model: it answers the model's host functions and
performs its actions. `read` gives a host the descriptions that a file declares, with
the entries `host` and `action` of each, the fields of a struct that an entry gives,
and the element under each description and entry (docs/language-reference.md §7.4). It also gives the events that the file
declares, each with the host functions that a check of the event reads and the actions
that its effects run. Vard gives these elements no meaning, calls no tool, and reads no
service: the host does.

The module gives an element and each value as the classes that `vard.plugin` gives a
generator, so that Vard gives an element in one way.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass, fields, is_dataclass, replace

from vard import application, plugin, project_check
from vard import model as m
from vard.parse import INSTRUCTION, CompileError, join_continuations, strip_comment


@dataclass(frozen=True)
class Problem:
    """A problem that `vard check` reports, with its place."""

    file: str
    line: int
    message: str


class Unchecked(Exception):
    """A file that does not check. problems holds each problem that `vard check FILE`
    reports, a finding of a rule included."""

    def __init__(self, problems: Sequence[Problem]):
        super().__init__("\n".join(f"{p.file}:{p.line}: {p.message}" for p in problems))
        self.problems = tuple(problems)


@dataclass(frozen=True)
class Field:
    """A field of the struct that a host value or a host function gives, with the
    place that declares it. item is the type of an item of a set or a list, the same
    as `item` of `type`, and None for a field of another type. prose holds the field's
    `>` lines, each without its mark."""

    name: str
    type: plugin.Type
    item: plugin.Type | None
    prose: tuple[str, ...]
    file: str
    line: int


@dataclass(frozen=True)
class Entry:
    """A `host` or an `action` entry of a description, with the place that declares it.
    kind is `host` or `action`. A host value without parameters has no parameters, and
    an action has no type. fields holds the fields of the struct that a `host` entry
    gives, in the order written, and nothing for an entry of another type. prose holds
    the entry's `>` lines, each without its mark. element is the element under the
    entry, if it holds one."""

    kind: str
    name: str
    parameters: tuple[plugin.Parameter, ...]
    type: plugin.Type | None
    fields: tuple[Field, ...]
    prose: tuple[str, ...]
    element: plugin.Element | None
    file: str
    line: int


@dataclass(frozen=True)
class Description:
    """A description, with the place that declares it. prose holds its `>` lines, each
    without its mark. element is the element under the description, if it holds one.
    entries holds its `host` and `action` entries in the order written; those of a
    file's first description stand at the top of the file."""

    name: str
    prose: tuple[str, ...]
    element: plugin.Element | None
    entries: tuple[Entry, ...]
    file: str
    line: int


@dataclass(frozen=True)
class Read:
    """One read of a host function or a host value by a check of an event. entry is
    the entry that is read, which may stand in another file. arguments holds each
    argument under its parameter's name, in the order written; a host value has none.
    file and line are the place that writes the read: a line of the event, or a line
    of a top-level `let` that the event calls."""

    entry: Entry
    arguments: tuple[tuple[str, plugin.Value], ...]
    file: str
    line: int


@dataclass(frozen=True)
class Run:
    """One action that a line of an event's `effects:` runs, with each argument under
    its parameter's name, in the order written, and the place of the line.
    conditional says that the line stands under `when` or `all`, so the event does
    not run the action every time."""

    entry: Entry
    arguments: tuple[tuple[str, plugin.Value], ...]
    file: str
    line: int
    conditional: bool


@dataclass(frozen=True)
class Stopped:
    """Why the admission of an event does not lower: the place and the message with
    which `vard check` lists the event. `vard decide` cannot decide such an event."""

    file: str
    line: int
    message: str


@dataclass(frozen=True)
class Event:
    """An event, with the place that declares it. parameters holds its parameters.
    stopped is None for an event whose admission lowers. reads holds each read of a
    host function or a host value that the admission of the event evaluates, and runs
    each action that a line of its `effects:` runs, both in the order written."""

    name: str
    parameters: tuple[plugin.Parameter, ...]
    stopped: Stopped | None
    reads: tuple[Read, ...]
    runs: tuple[Run, ...]
    file: str
    line: int


@dataclass(frozen=True)
class File:
    """What a host reads of one file. path is the file's path as `read` took it.
    descriptions holds the descriptions that the file itself declares, and events the
    events that it declares, both in the order written."""

    path: str
    descriptions: tuple[Description, ...]
    events: tuple[Event, ...]


def read(path: str) -> File:
    """Read a file for a host. The file is loaded and checked as `vard check FILE`
    checks it, with what it imports and with the rules of its descriptions, so a
    file with a problem is an `Unchecked` that holds each problem."""
    try:
        checker, diagnostics, _ = project_check.check_model(path)
    except CompileError as e:
        raise Unchecked([Problem(e.file, e.line, e.message)]) from e
    if diagnostics:
        raise Unchecked([Problem(d.file, d.line, d.message) for d in diagnostics])
    try:
        reader = _Reader(checker)
    except plugin.Problem as e:
        # An element under a description whose reading passes Python's recursion limit.
        raise Unchecked([Problem(e.file, e.line, e.message)]) from None
    entry = checker.model.entry
    source = checker.model.files[entry]
    stopped = _stopped(checker.model)
    return File(
        path,
        tuple(reader.description(block, entry) for block in source.describes),
        tuple(
            reader.event(event, entry, stopped.get(event.name))
            for event in source.events
        ),
    )


def _stopped(model: application.Model) -> dict[str, Stopped]:
    """The events of the file whose admission does not lower, each with the place and
    the message that `vard check` lists it with."""
    contracts = project_check.contract_files(list(model.files), model.project)
    return {
        found.event: Stopped(
            found.error.file,
            found.error.line,
            found.error.message.removeprefix(f"event {found.event}: "),
        )
        for found in project_check.unlowered([model.entry], model.project, contracts)
        if found.part == "admission"
    }


@dataclass(frozen=True)
class _Given:
    """A name that stands for a value of the attempt: a parameter of the event, a field
    of an argument, or the `value` of a refinement. type is its declared type, with the
    file that reads the type."""

    value: plugin.NameValue
    type: m.TypeRef


@dataclass(frozen=True, eq=False)
class _Later:
    """A name that stands for an expression: a `let` of the event, or a parameter of a
    top-level `let`, which stands for its argument. The expression is read where a line
    reads the name, and it reads the names of the place that writes it."""

    expr: object
    file: str
    env: _Env


# What each local name stands for where a line reads it. None is a name that stands
# for no value of the event, as one that `all` binds.
_Env = dict[str, "_Given | _Later | None"]


def _in(t: m.TypeRef, file: str) -> m.TypeRef:
    """A type with the file that reads it."""
    return t if t.file else replace(t, file=file)


class _Reader:
    """Reads the terms and the events of a checked model as the module's classes."""

    def __init__(self, checker: application._Checker):
        self.c = checker
        self.model = checker.model
        # The elements under descriptions and entries, read as `vard.plugin` gives
        # elements.
        self.interface = plugin.Interface(
            checker, self.model.project, list(self.model.files), checker.served
        )
        self.elements = {element.id: element for element in self.interface.elements}
        self.entries: dict[int, Entry] = {}
        self.joined: dict[str, list[str]] = {}

    # Descriptions and entries

    def prose(self, file: str, line: int) -> tuple[str, ...]:
        """The `>` lines under the declaration on 1-based `line`, each without its
        mark and the space around it. They stand first under a declaration, so the
        first line of another form ends them; a comment and a blank line do not, and
        neither does a line that continues the declaration, which the joined lines
        leave empty."""
        lines = self.model.files[file].source_lines
        if file not in self.joined:
            self.joined[file] = join_continuations(lines)[0]
        joined = self.joined[file]
        found: list[str] = []
        for at in range(line, len(lines)):
            text = lines[at]
            if INSTRUCTION.match(text):
                found.append(text.strip()[1:].strip())
            elif text.strip() and not joined[at]:
                continue
            elif strip_comment(text).strip():
                break
        return tuple(found)

    def element(self, file: str, line: int) -> plugin.Element | None:
        ident = self.c.served.under.get((file, line))
        return self.elements[ident] if ident is not None else None

    def type(self, t: m.TypeRef) -> plugin.Type:
        return self.interface._type(t)

    def fields(self, t: m.TypeRef) -> tuple[Field, ...]:
        """The fields of the struct that a type names, and nothing for another type."""
        base, _ = self.c.unalias(t)
        shape = self.c.resolve(base) if base is not None else None
        if not isinstance(shape, m.Shape) or shape.is_entity:
            return ()
        origin = self.c.origin[id(shape)]
        found = []
        for declared in shape.fields:
            held, _ = self.c.unalias(_in(declared.type, origin))
            collection = held is not None and held.name in ("list", "set")
            item = held.item if held is not None and collection else None
            found.append(
                Field(
                    declared.name,
                    # A field's own `text(N)` bounds its text.
                    self.interface._type(
                        _in(declared.type, origin), declared.max_length
                    ),
                    self.type(_in(item, origin)) if item is not None else None,
                    self.prose(origin, declared.line),
                    origin,
                    declared.line,
                )
            )
        return tuple(found)

    def entry(self, declared: m.DescribedHost | m.DescribedAction, file: str) -> Entry:
        """An entry that the file declares, read once."""
        found = self.entries.get(id(declared))
        if found is None:
            is_host = isinstance(declared, m.DescribedHost)
            kind = "host" if is_host else "action"
            # A type is read through its aliases by calls inside one another, so an
            # entry whose types nest past Python's recursion limit is a problem at its
            # line. The net stands in this frame, as the one of an event does.
            try:
                found = Entry(
                    kind,
                    declared.name,
                    tuple(
                        plugin.Parameter(name, self.type(t))
                        for name, t in declared.params or ()
                    ),
                    self.type(declared.type) if is_host else None,
                    self.fields(_in(declared.type, file)) if is_host else (),
                    self.prose(file, declared.line),
                    self.element(file, declared.line),
                    file,
                    declared.line,
                )
            except RecursionError:
                message = (
                    f"{kind} {declared.name}: reading it passes Python's limit of "
                    f"{sys.getrecursionlimit()} nested calls: a type that it reads "
                    "nests too deep through its aliases"
                )
                raise Unchecked([Problem(file, declared.line, message)]) from None
            self.entries[id(declared)] = found
        return found

    def description(self, block: m.Describe, file: str) -> Description:
        declared = sorted((*block.hosts, *block.actions), key=lambda d: d.line)
        return Description(
            block.name,
            self.prose(file, block.line),
            self.element(file, block.line),
            tuple(self.entry(each, file) for each in declared),
            file,
            block.line,
        )

    # Events

    def event(self, event: m.AppEvent, file: str, stopped: Stopped | None) -> Event:
        params = {
            name: _Given(plugin.NameValue((name,)), _in(t, file))
            for name, t in event.params
        }
        # `actor` names the actor of the attempt, which no host gives.
        env: _Env = {"actor": None, **params}
        # A `let` reads the names of the event, whatever the line that reads it binds.
        for binding in event.bindings:
            env[binding.name] = _Later(binding.expr, file, env)
        reads = _Reads(self)
        runs: list[Run] = []
        # The walk reads a `let` name where a line reads it, by calls inside one
        # another, so an event whose reading passes Python's recursion limit is a
        # problem at its line, which `vard check` does not report. The net stands in this
        # frame: a frame of its own would leave the walk one call less.
        try:
            for name, refinement in event.refinements:
                reads.walk(refinement.expr, file, {"value": params[name]})
            for given in params.values():
                reads.typed(given)
            reads.requires(event.requires, file, env)
            self.runs(event.effects, file, env, False, runs)
        except RecursionError:
            message = (
                f"event {event.name}: reading it passes Python's limit of "
                f"{sys.getrecursionlimit()} nested calls: a line reads a `let` name "
                "through too many others, or nests too deep"
            )
            raise Unchecked([Problem(file, event.line, message)]) from None
        return Event(
            event.name,
            tuple(plugin.Parameter(name, self.type(t)) for name, t in event.params),
            stopped,
            tuple(dict.fromkeys(reads.found)),
            tuple(runs),
            file,
            event.line,
        )

    def runs(
        self,
        effects: Sequence[m.Effect | m.EffectAll],
        file: str,
        env: _Env,
        conditional: bool,
        found: list[Run],
    ) -> None:
        """Each action that these lines of `effects:` run, in the order written."""
        for effect in effects:
            match effect:
                case m.EffectAll(var=var, effects=inner):
                    self.runs(inner, file, {**env, var: None}, True, found)
                case m.Effect(call=m.Call(name=name) as call, when=when, line=line):
                    decl = self.c.lookup(name, file)
                    action = decl.obj if decl is not None else None
                    if decl is None or not isinstance(action, m.DescribedAction):
                        continue
                    found.append(
                        Run(
                            self.entry(action, decl.file),
                            self.arguments(action.params, call, file, env),
                            file,
                            line,
                            conditional or when is not None,
                        )
                    )

    def arguments(
        self,
        params: Sequence[tuple[str, m.TypeRef]],
        call: m.Call,
        file: str,
        env: _Env,
    ) -> tuple[tuple[str, plugin.Value], ...]:
        """Each argument of a call under its parameter's name, in the order written."""
        given = [*zip((name for name, _ in params), call.args), *call.kwargs]
        return tuple(
            (name, self.value(written, env, file, call.line)) for name, written in given
        )

    def value(self, e: object, env: _Env, file: str, line: int) -> plugin.Value:
        """An argument as a value: a literal, or a parameter of the event by its name,
        also where a `let` passes the parameter on. A value of any other form is the
        line of its call, in file, with the text of that line."""
        match e:
            case m.Str(value=text):
                return plugin.Text(text)
            case m.Bool(value=flag):
                return plugin.Flag(flag)
            case m.Int(value=whole):
                return plugin.Number(str(whole))
            case m.Dec(text=number):
                return plugin.Number(number)
            case m.Neg(expr=m.Int(value=whole)):
                return plugin.Number(str(-whole))
            case m.Neg(expr=m.Dec(text=number)):
                return plugin.Number(f"-{number}")
            case m.Absent():
                return plugin.Absent()
            case m.Path(names=(head, *rest), marked=False) if head in env:
                held = env[head]
                if isinstance(held, _Given):
                    return plugin.NameValue((*held.value.names, *rest))
                if isinstance(held, _Later):
                    # A name reads the names of the place that writes its expression.
                    # No name stands for itself, so the reading ends.
                    found = self.value(held.expr, held.env, file, line)
                    if not rest:
                        return found
                    if isinstance(found, plugin.NameValue):
                        return plugin.NameValue((*found.names, *rest))
        return self.interface._unread(file, line)


class _Reads:
    """The reads of one event: a walk of what its admission evaluates. The walk is the
    module's own, apart from the lowering, so an event that does not lower gives its
    reads too. As the lowering does, it reads a name where a line reads it, and the
    arguments of a code on a requirement of the event only. Of a line that builds a
    record it reads all that the line gives the record, and each default that a field
    can take there. The lowering reads such a record field by field, so it reads no
    more than the walk gives."""

    def __init__(self, reader: _Reader):
        self.r = reader
        self.found: list[Read] = []
        self.walked: set[_Later] = set()  # the names that were read: each once
        self.defaulted: set[int] = set()  # the fields whose default was read, by id

    def requires(self, lines: Sequence[m.Constraint], file: str, env: _Env) -> None:
        """The lines of the event's `requires:`. The code of an `all` line reads the
        names around the line, without the name that the line binds."""
        for line in lines:
            match line:
                case m.Require(expr=expr, code=code):
                    self.walk(expr, file, env)
                    self.walk(code.args, file, env)
                case m.RequireAll(
                    var=var,
                    collection=collection,
                    where=where,
                    predicates=predicates,
                    code=code,
                ):
                    inner: _Env = {**env, var: None}
                    self.walk(collection, file, env)
                    self.walk(where, file, inner)
                    self.walk(predicates, file, inner)
                    self.walk(code.args, file, env)
                case m.RequireWhen(condition=condition, constraints=inner_lines):
                    self.walk(condition, file, env)
                    self.requires(inner_lines, file, env)

    def walk(self, node: object, file: str, env: _Env) -> None:
        """Record each read of a host function or a host value that node writes."""
        c = self.r.c
        match node:
            case None | str() | int() | m.TypeRef():
                return
            # A name that `some`, a filter, or `sum` binds stands for no value of the
            # event in what it ranges over, and what it ranges over reads the names
            # around.
            case (
                m.Quant(var=var, collection=collection, where=where)
                | m.SetFilter(var=var, collection=collection, where=where)
            ):
                self.walk(collection, file, env)
                return self.walk(where, file, {**env, var: None})
            case m.Sum(expr=inner, var=var, collection=collection):
                self.walk(collection, file, env)
                return self.walk(inner, file, {**env, var: None})
            case m.With(fields=named):
                # A field that a `with` names takes its default where the value given
                # is absent.
                self.defaults(c.patched.get(id(node)), {name for name, _ in named})
            case m.Path(names=(head, *rest), line=line):
                if head in env:
                    held = env[head]
                    if isinstance(held, _Later) and held not in self.walked:
                        self.walked.add(held)
                        self.walk(held.expr, held.file, held.env)
                    return
                # A term that the file reads qualified, as `Crm.today`, or by its name.
                decl = c.lookup(f"{head}.{rest[0]}", file) if rest else None
                decl = decl or c.lookup(head, file)
                declared = decl.obj if decl is not None else None
                if decl is None:
                    return
                if isinstance(declared, m.DescribedHost) and declared.params is None:
                    entry = self.r.entry(declared, decl.file)
                    self.found.append(Read(entry, (), file, line))
                elif isinstance(declared, m.AppDefine) and not declared.params:
                    self.walk(declared.expr, decl.file, {})
                return
            case m.Call(name=name, line=line):
                decl = c.lookup(name, file)
                declared = decl.obj if decl is not None else None
                if decl is not None and isinstance(declared, m.DescribedHost):
                    given = self.r.arguments(declared.params or (), node, file, env)
                    entry = self.r.entry(declared, decl.file)
                    self.found.append(Read(entry, given, file, line))
                elif decl is not None and isinstance(declared, m.AppDefine):
                    inner_env = self.inner(declared, node, file, env)
                    return self.walk(declared.expr, decl.file, inner_env)
                else:
                    # A constructor: a field takes its default where the constructor
                    # gives it no value, or an absent one.
                    target = c.resolve(m.TypeRef(name, line, file=file))
                    kept = c.fields_of_decl(target)
                    if kept is not None:
                        self.defaults(c.shape_of(target), set(kept[1]))
        if isinstance(node, tuple | list):
            for item in node:
                self.walk(item, file, env)
        elif is_dataclass(node) and not isinstance(node, type):
            for each in fields(node):
                self.walk(getattr(node, each.name), file, env)

    def inner(self, define: m.AppDefine, call: m.Call, file: str, env: _Env) -> _Env:
        """The names of the body of a top-level `let`: each parameter stands for its
        argument, which is read where the body reads the parameter. The body does not
        see the names of the event."""
        names: _Env = {name: None for name, _ in define.params}
        given = [*zip((name for name, _ in define.params), call.args), *call.kwargs]
        names.update({name: _Later(written, file, env) for name, written in given})
        return names

    def defaults(self, shape: m.Shape | None, names: set[str]) -> None:
        """The defaults of these fields of an entity or a struct, a group standing for
        its fields. A default reads no name of the event, so it is read once for the
        event: a default may build its own struct."""
        if shape is None:
            return
        grouped = {
            name for g in shape.groups if g.name in names for name, _ in g.members
        }
        for f in shape.fields:
            wanted = f.name in names or f.name in grouped
            if wanted and id(f) not in self.defaulted:
                self.defaulted.add(id(f))
                self.walk(f.default, self.r.c.origin[id(shape)], {})

    def typed(self, given: _Given, around: frozenset[int] = frozenset()) -> None:
        """Read what the type of an argument checks where the argument is given: the
        refinements of the fields that an input or a struct keeps, those that an input
        adds to them, the rules of a struct, and the same for an input or a struct
        that a field holds. Each refinement reads `value` and no other name, and each
        rule the fields of its struct."""
        c = self.r.c
        target = c.resolve(given.type)
        shape, kept = c.shape_of(target), c.fields_of_decl(target)
        struct = isinstance(target, m.Shape) and not target.is_entity
        if not isinstance(target, m.Input) and not struct:
            return
        if shape is None or kept is None or id(shape) in around:
            return
        origin = c.origin[id(shape)]
        path = given.value.names
        held = {
            f.name: _Given(plugin.NameValue((*path, f.name)), _in(f.type, origin))
            for f in shape.fields
            if f.name in kept[1]
        }
        for f in shape.fields:
            if f.name in held:
                self.walk(f.refinement, origin, {"value": held[f.name]})
                self.typed(held[f.name], around | {id(shape)})
        if isinstance(target, m.Input):
            for adds in c.projection(target)[0]:
                for names, lines in adds.refinements:
                    for name in [name for name, _ in names if name in held]:
                        for line in lines:
                            mine: _Env = {"value": held[name]}
                            self.walk(line.expr, c.origin[id(adds)], mine)
        if struct:
            for line in shape.requires:
                if isinstance(line, m.Require):
                    self.walk(line.expr, origin, dict(held))
