"""Give the typed tree of an application model (vard.app_tree) from the checked model.

The check of a model types its expressions line by line and keeps no tree, and a `Schema` reads the checker, so the tree is built here, in a pass of its own over the checked declarations. The first part is the admission of an event. The pass resolves each name as the check does: the names of the scope first, then the `let` names and the parameters of the event where the scope is the event's, then the declarations that the file of the scope sees.

The second part is the check of a loaded state: the invariants of every state and the refinements of the fields that its records store, which read no name of an event.

The third part is the check of the state after an event: the lines of `ensures`, the frame, the fields of the response, and the effects. It reads the names of the event as the admission does, and the fields that the host chose where a line names one.

`step` gives the same tree for an event that has a model step, and refuses an event without one: an event that computes a field of the response that holds records, and an event with a defining line that reads the state after the event, in what it states or in a condition above it.

A `Prepared` holds a checked model and the trees that it has built. Its caller owns it: nothing here keeps a tree by the name of a file or by its text.

The pass refuses a construct that Vard cannot run yet with the file and the line, so whether an event can be run is answered from the tree, before any input. What an argument of a definition, a field that a constructor names, or a default cannot be built from is refused where it is read: the tree holds a `Refused` node there.

Until this pass, a lowering to Soufflé Datalog decided an attempt. The pass refuses what that lowering refused and Vard does not run yet (docs/language-reference.md §13), at the same line and with the same message, which says that a construct "does not lower yet". A comment below that names the lowering says how it read a line, and so why the pass refuses the line where it does. Many of those refusals depend on where the lowering found a value, which the pass follows as the form of the value (`_Form`). An event with two such constructs is refused for the first of them. The same holds of the check of the state after an event.

The lowering wrote the body of a top-level `let` for each line that reads it, with each argument in the place of its parameter. The pass reads the body the same way for what refuses the line and for what the line reads, and keeps that reading in the `Call` node beside the one tree of the definition, which the evaluator reads. The lowering also wrote what a constructor or `with` gives a field where a line reads the field, and a `let` name of the event where a line reads the name. The tree keeps one value for each, which is built where the constructor or the first read stands, and a line that reads the field builds the value once more where the line stands, for what refuses it there and for its host values.

One part of the lowering has no mirror here. The lowering knew of every value that it computed from a field that no snapshot gives a value that it is missing. The pass follows such a value through fields, field groups, choices, and `with`, and not through a number that is computed from it, the record that it is the key of, a host function that takes it as an argument, `length`, or `count`: there the pass may refuse a line that the lowering compiled. No refusal that a test meets depends on it.
"""

from __future__ import annotations

import dataclasses
import datetime
import itertools
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import partial
from typing import NoReturn

from vard import app_tree as t
from vard import application, times
from vard import model as m
from vard.check import key
from vard.decimals import integer_digits, parse
from vard.parse import CompileError
from vard.relations import (
    HostRead,
    host_relation,
    host_relations,
    input_relations,
    response_relation,
    state_relations,
)
from vard.schema import (
    NUMERIC,
    SCALAR_KINDS,
    STORED,
    FieldInfo,
    Schema,
    Sort,
    StateInfo,
)
from vard.tree import Site

COLLECTIONS = ("list", "set")
# The sorts of a parameter that the lowering reads at a path of the argument.
STRUCTURES = ("input", "struct", *COLLECTIONS)
# The sorts of a value with fields that a list or a set holds as one item.
PARTS = ("struct", "input", "group")
DECIMAL = Sort("decimal")
INT = Sort("int")
TEXT_TESTS = ("starts_with", "ends_with", "contains")


EXPRESSION_WORDS: dict[type, str] = {
    m.Path: "a name",
    m.Select: "a field",
    m.Str: "quoted text",
    m.Template: "quoted text with an insertion",
    m.Int: "a whole number",
    m.Dec: "a decimal number",
    m.Bool: "`true` or `false`",
    m.ListLit: "a list",
    m.Compare: "a comparison",
    m.Member: "`in`",
    m.IsKind: "`is`",
    m.After: "`after`",
    m.Exists: "`exists`",
    m.Missing: "`missing`",
    m.Not: "`not`",
    m.Logic: "`and` or `or`",
    m.Call: "a call",
    m.Characters: "`letters` or `digits`",
    m.Quant: "`all`",
    m.Arith: "arithmetic",
    m.Neg: "a negative number",
    m.Coalesce: "`??`",
    m.If: "`if`",
    m.Absent: "`absent`",
    m.Nonempty: "`nonempty`",
    m.Index: "a lookup by identity",
    m.Keys: "a key of several fields",
    m.SetLit: "a set written out",
    m.SetFilter: "a filter of a set",
    m.With: "`with`",
    m.Sum: "`sum`",
    m.Admitted: "`admitted`",
    m.Contributes: "`contributes`",
    m.May: "`may`",
}


def _after_state(e: m.Expr, states: dict) -> bool:
    """Whether e is a state after the event, `after.s`, or one of its records,
    `after.s[k]`."""
    match e:
        case (
            m.Path(names=("after", name)) | m.Index(base=m.Path(names=("after", name)))
        ):
            return name in states
    return False


def _state_first(e: m.Expr, states: dict) -> m.Expr:
    """`X == after.s` and `X == after.s[k]` with the state on the left, as a defining
    line reads either way round (§6)."""
    match e:
        case m.Compare(op="==", left=a, right=b) if _after_state(
            b, states
        ) and not _after_state(a, states):
            return dataclasses.replace(e, left=b, right=a)
    return e


def too_deep(file: str, line: int, label: str) -> CompileError:
    """The stop for an event, or the check of a loaded state, whose reading passes
    Python's recursion limit. The pass reads the body of a `let` where a line reads it,
    and what nests inside one another, by calls inside one another."""
    return CompileError(
        file,
        line,
        f"{label}: lowering it passes Python's limit of {sys.getrecursionlimit()} "
        "nested calls: a line reads a `let` name through too many others, the rules "
        "of a structure read host values of other structures through too many others, "
        "or a line nests too deep",
    )


@dataclass(frozen=True)
class _Form:
    """What the lowering knows of a value before any input, and refuses a line by. A value is an argument structure or a list parameter at a path, the struct that a host value gives, a value that an expression builds, a list or a set field of such a value without an item, an integer that a line writes, with the file and the line of it, or a record of a state, whose relations `when` names: those of the state before the event or after it, those of a field of the response, or those of a host value. A value that an expression builds has the `when` of the state that its line stands on. A field that a built value leaves without a value is missing. Any other value is plain. Step 6 of the plan of the evaluator removes the refusals, and the forms with the last of them."""

    path: tuple[str, ...] | None = None
    held: bool = False
    empty: bool = False
    literal: int | None = None
    origin: tuple[str, int] | None = None
    state: str | None = None
    when: str = "before"
    # Of a collection: the form of each of its items, where it is not plain.
    item: _Form | None = None
    # Of a value that an expression builds: the node that builds it, or the values that it is one of.
    made: t.Value | list[t.Value] | None = None
    # A field that no snapshot gives a value: a value that an expression builds leaves it absent.
    missing: bool = False
    # An item of a list of structures that the host chooses for the response.
    row: bool = False
    # A record that the response holds: a copy, and no reference to a stored record.
    copy: bool = False
    # A struct, an input, or a field group that a list or a set holds as an item, or that a field of such an item holds: a relation holds it as one value, and a line reads its fields in it.
    part: bool = False
    # Of a list or a set field, and of such an item that it holds: the side of the state, before the event or after it, that holds the record or the argument that holds the field. A field of the item that refers to a record names a record of that side. None where no record of a state and no argument holds it.
    side: str | None = None
    # Of such an item: a choice that gives a structure that is no item in one of its ways, or a view of a field group of the item. A relation holds the item as one text and the structure field by field, so `in` cannot compare it with the items of a list.
    mixed: bool = False

    @property
    def built(self) -> bool:
        return self.made is not None

    @property
    def structure(self) -> bool:
        return (
            self.path is not None or self.held or self.built or self.empty or self.row
        )


PLAIN = _Form()
PART = _Form(part=True)


def _holder_side(form: _Form, here: str) -> str | None:
    """The side of the state that holds a value whose list or set field a line reads: that of a record of a state and of a field group of one, before the event for an argument, the side of the state that the line stands on (`here`) for a host value, and none for any other value."""
    if form.side is not None and not form.part:
        return form.side
    if form.path is not None:
        return "before"
    if form.held:
        return here
    if (
        form.state is not None
        and not form.structure
        and form.when in ("before", "after")
    ):
        return form.when
    return None


def _holds_records(sort: Sort) -> bool:
    """Whether a list or a set holds records, in its items or in the items of those."""
    item = sort.item
    if item is None:
        return False
    return item.kind == "entity" or (item.kind in COLLECTIONS and _holds_records(item))


def _names_no_record(sort: Sort) -> bool:
    """Whether no value of the sort can name a record: a value of a scalar kind or an enum whose values carry no fields, or a list or a set of such values or of none."""
    if sort.kind in COLLECTIONS:
        # An empty set that a line writes out has no sort of its items.
        return sort.item is None or _names_no_record(sort.item)
    return sort.kind not in ("entity", *PARTS) and not (
        sort.kind == "enum" and sort.carrying
    )


class _Ungiven:
    """A way that gives a field no value: `absent`, or an optional field without a default that a constructor leaves out."""


UNGIVEN = _Ungiven()


@dataclass(frozen=True)
class _Held:
    """A way that takes a field from the value that holds it, as an argument or an item, where no line builds the field (`holder`)."""

    holder: t.Value


# The sort of the items of a list or a set that a line writes out without an item.
NOTHING = Sort("nothing")
# Where the records of a choice stand whose branches name records of two sources: one before the event and one after it, or a stored one and one that the response or a host value holds. The evaluator reads each branch where it stands; a line that needs one source for all of them is refused.
MIXED = "two sources"
# The start of the name of the relations of the records that a host value holds.
HELD = host_relation("")


@dataclass(frozen=True)
class _Later:
    """A name that stands for an expression of another scope, which is built where the name is read: a field of a struct argument in a rule of the struct, and a parameter of a definition where a line reads the definition."""

    expr: m.Expr
    scope: _Scope
    sort: Sort


@dataclass(frozen=True)
class _Scope:
    """The names of a definition, a refinement, or a rule, and whether the `let` names and the parameters of the event are in scope. A name stands for a value of a sort or for an expression of another scope."""

    file: str
    names: dict[str, Sort | _Later] = field(default_factory=dict)
    event: bool = False
    # The names that are parameters of a definition: the line that reads the definition passes their values.
    passed: frozenset[str] = frozenset()
    # The form of each name that stands for a value of a sort. A parameter of a definition has none: the line that reads the definition says.
    forms: dict[str, _Form] = field(default_factory=dict)
    # The relations that a state names where a line writes its name alone: those before the event, or those after it.
    when: str = "before"
    # In the body of a definition, the side of the records that the values of its arguments name by their identity alone, as an item of a list does.
    named: str | None = None

    def with_name(self, name: str, sort: Sort, form: _Form | None) -> _Scope:
        names = {**self.names, name: sort}
        forms = {k: f for k, f in self.forms.items() if k != name}
        if form is not None:
            forms[name] = form
        passed = self.passed - {name}
        return _Scope(
            self.file, names, self.event, passed, forms, self.when, self.named
        )


class Prepared:
    """A checked model, and the trees that a caller has asked for: those of its events, and that of the check of a loaded state."""

    def __init__(self, schema: Schema):
        self.schema = schema
        self._admissions: dict[tuple[str, str], t.Admission] = {}
        self._transitions: dict[tuple[str, str], t.Transition] = {}
        self._steps: dict[tuple[str, str], t.Transition] = {}
        self._loaded: t.Loaded | None = None

    def admission(self, event: m.AppEvent, file: str) -> t.Admission:
        """The tree of the admission of an event that `file` declares."""
        found = self._admissions.get((file, event.name))
        if found is None:
            try:
                found = _Event(self.schema, event, file).admission()
            except RecursionError:
                raise too_deep(file, event.line, f"event {event.name}") from None
            self._admissions[file, event.name] = found
        return found

    def transition(self, event: m.AppEvent, file: str) -> t.Transition:
        """The tree of the check of the state after an event that `file` declares."""
        found = self._transitions.get((file, event.name))
        if found is None:
            try:
                found = _Event(self.schema, event, file, True).checked()
            except RecursionError:
                raise too_deep(file, event.line, f"event {event.name}") from None
            self._transitions[file, event.name] = found
        return found

    def step(self, event: m.AppEvent, file: str) -> t.Transition:
        """The tree of the check of the state after an event that has a model step: the lines of the event and the frame give the state after from the state before, and the event computes no field of the response that holds records or a list. An event without a step is refused with the line that says why."""
        found = self._steps.get((file, event.name))
        if found is None:
            try:
                found = _Event(self.schema, event, file, True, True).stepped()
            except RecursionError:
                raise too_deep(file, event.line, f"event {event.name}") from None
            self._steps[file, event.name] = found
        return found

    def loaded(self) -> t.Loaded:
        """The tree of the check of a loaded state."""
        if self._loaded is None:
            try:
                self._loaded = _State(self.schema).loaded()
            except RecursionError:
                raise too_deep(self.schema.entry, 1, "the loaded state") from None
        return self._loaded


class _Pass:
    """What the pass over an event and the pass over the invariants share: the values and the conditions of a line."""

    def __init__(self, schema: Schema, file: str, label: str, line: int):
        # The structures whose rules the pass builds now, each with the state that they read.
        self.ruling: set[tuple] = set()
        # The rules of each structure as the pass last gave them, which a line of them that reads a value of the structure again reads (t.RulesAgain).
        self.rulebook: dict[tuple, t.Ruled] = {}
        self.s = schema
        self.file = file
        self.label = label
        # The line of a construct that holds none of its own.
        self.line = line
        self.cited: str | None = None
        self.sites: dict[str, Site] = {}
        self.notes: list[str] = []
        self.states: dict[str, t.State] = {}
        self.shapes: dict[tuple[str, str], t.Shape | None] = {}
        self.lets: dict[tuple[str, str, bool], t.Value] = {}
        self.definitions: dict[tuple[int, str, str, str | None], t.Definition] = {}
        # For each call of a definition that the pass reads, the sides of the records that the values of the line name by their identity alone.
        self.sides: list[set[str]] = []
        # Whether the lines read the state after the event, and whether they read what the host chooses.
        self.transition = False
        self.posting = False
        # Each host value that a node reads, by its name and the file that declares it.
        self.declared: dict[tuple[str, str], m.DescribedHost] = {}
        # The form of each value that the pass built, with the value, by the identity of its node.
        self.forms: dict[int, tuple[t.Value, _Form | None]] = {}
        self.fresh = itertools.count()
        # How deep the pass is in a value that is read only where something reads it.
        self.unread = 0
        # The line that reads a field of a value that an expression builds: the lowering refuses what gives the field at that line.
        self.reader: int | None = None
        # What the lines read, in the order in which the pass builds them.
        self.reads = _Reads(self.shapes, self.label)
        # The names of an event, which a line outside an event does not see.
        self.chosen: dict[str, m.TypeRef] = {}
        self.bindings: dict[str, m.Binding] = {}
        self.typed: dict[str, m.TypeRef] = {}
        self.copies: set[str] = set()  # the computed records of the response
        self.params: dict[str, m.TypeRef] = {}
        self.scope = _Scope(file, event=True)

    def fail(self, line: int, message: str, file: str | None = None) -> NoReturn:
        raise CompileError(file or self.file, line, f"{self.label}: {message}")

    def site(self, line: int, construct: str, code: str, file: str) -> Site:
        made = Site(file, line, self.label, construct, code, self.cited)
        self.sites[made.id] = made
        return made

    def unread_sites(
        self, conds, code: str | None, kind: str, file: str
    ) -> tuple[Site, ...]:
        """The sites of the lines under an `all` whose items have no sort, which the pass does not read: each line reports the code that it names, else the one of the `all` around it."""
        found: list[Site] = []
        for c in conds:
            match c:
                case m.CondWhen(conds=inner):
                    found.extend(self.unread_sites(inner, code, kind, file))
                case m.CondAll(conds=inner):
                    self.without_arguments(c.code, file)
                    inherited = c.code.name if c.code is not None else code
                    found.extend(self.unread_sites(inner, inherited, kind, file))
                case _:
                    named = getattr(c, "code", None)
                    self.without_arguments(named, file)
                    own = named.name if named is not None else code
                    found.append(self.site(c.line, kind, own or "", file))
        return tuple(found)

    def without_arguments(self, code: m.CodeRef | None, file: str) -> None:
        """Note the arguments of a code that stands where a contribution carries none: only a requirement of an event gives them."""
        if code is None or not code.args:
            return
        note = (
            f"{file}: code arguments are lowered only on a requirement of an event; "
            "elsewhere a contribution carries its code and site"
        )
        if note not in self.notes:
            self.notes.append(note)

    # The declarations that the evaluator reads

    def every_state(self) -> None:
        """Note every state. The pass first reads the relations that a snapshot fills, as the lowering does, so the first declaration that no relation holds yet refuses the tree."""
        for info in self.s.states.values():
            self.state(info)

    def state(self, info: StateInfo) -> str:
        """Note a state, or the form of the records of an entity that no state holds, and return its name."""
        if info.name not in self.states:
            self.states[info.name] = t.State(
                info.name,
                tuple(f.name for f in info.keys),
                self.s.key_column(info) == "number",
                tuple(self.s.stored(info)),
            )
        return info.name

    def shape(self, sort: Sort, file: str, line: int) -> None:
        """Note the fields of an entity, a struct, an input, or a field group, each with its default."""
        if t.named(sort) in self.shapes:
            return
        self.shapes[t.named(sort)] = None  # a default may build a value of the sort
        infos = self.s.fields(sort, file, line).values()
        fields = tuple(
            t.Stored(
                info.name,
                info.sort,
                self.default(info),
                self.default(info, "after"),
                not info.sort.optional and info.decl.default is None,
            )
            for info in infos
        )
        known = dataclasses.replace(sort, optional=False)
        self.shapes[t.named(sort)] = t.Shape(known, fields)
        for info in infos:
            if info.sort.kind in ("input", "struct", "group"):
                # `==` compares a structure that a field holds by its own fields.
                self.shape(info.sort, info.decl.type.file or info.file, info.decl.line)

    def held(self, node, info: StateInfo, host: m.DescribedHost, file: str):
        """The records that a host value holds whole. A snapshot knows the records of an entity that no state holds by the name of the entity, so an event reads those of one entity of a name: a line that reads those of a second one is refused."""
        if info.name not in self.s.states:
            message = (
                f"{self.label}: no state holds {info.name} records, and another "
                f"entity has the name {info.name}; a program cannot tell them apart"
            )
            refused = t.Refused(file, host.line, message)
            self.reads.claims[id(node)] = (node, info.name, info.shape, refused)
            if not self.unread:
                self.reads.claim(node)
        return node

    def default(self, info: FieldInfo, when: str = "before") -> t.Value | None:
        """The default of a field: an expression without names of the event, read in the file that declares the field, where a state that it names alone is the state before an event or, with `when`, the one after it. None for a field without one and for a list or a set whose default is written as `[]` or `{}`."""
        default = info.decl.default
        if default is None:
            return None
        if isinstance(default, (m.ListLit, m.SetLit)) and not default.items:
            return None
        return self.later(partial(self.defaulted, info, default, when))

    def later(self, build) -> t.Value:
        """A value that the lowering builds where it is read: what refuses it is kept in its place."""
        self.unread += 1
        try:
            return build()
        except CompileError as refused:
            return t.Refused(refused.file, refused.line, refused.message)
        finally:
            self.unread -= 1

    # Names

    def define(self, name: str, scope: _Scope) -> tuple[m.AppDefine, str] | None:
        decl = self.s.c.lookup(name, scope.file)
        if decl is not None and isinstance(decl.obj, m.AppDefine):
            return decl.obj, decl.file
        return None

    def names_state(self, name: str, scope: _Scope) -> bool:
        """Whether a name reads a state: no name that `head` tries first takes it."""
        if name in scope.names:
            return False
        if scope.event and (name in self.bindings or name in self.params):
            return False
        decl = self.s.c.lookup(name, scope.file)
        return decl is not None and decl.kind == "state" and name in self.s.states

    def plain(self, e: m.Expr, scope: _Scope) -> m.Expr:
        """A read of a host value through the name of its description, as a path of the value's qualified name. A name of the scope or of the event hides a description."""
        if isinstance(e, m.Path):
            head = e.names[0]
            local = scope.event and (
                head in self.bindings or head in self.params or head in self.chosen
            )
            if head not in scope.names and not local:
                return self.s.unqualified(e, scope.file)
        return e

    def head(self, name: str, scope: _Scope, line: int) -> t.Value:
        """A name as a value."""
        bound = scope.names.get(name)
        if isinstance(bound, Sort):
            return self.note(t.Local(name, bound, line), scope.forms.get(name))
        if bound is not None:
            # The run reads a list or a set that a line passes through its items, so what refuses them refuses the line that passes it, whatever the body asks of it. A set of records is read only through its items, so they speak first; a list or a set of values is a value too, which speaks first.
            records = _record_set(bound.sort)
            if records:
                self.items(bound.expr, bound.scope, line)
            value = self.fitted(self.value(bound.expr, bound.scope), bound.sort, line)
            if bound.sort.kind in COLLECTIONS and not records:
                self.items(bound.expr, bound.scope, line)
            return value
        if scope.event and name in self.bindings:
            made = self.let(name, line, "value")
            form = self.form(made)
            if name in self.copies and form is not None:
                # A computed record of the response is a copy of its value (§4.12).
                made = dataclasses.replace(made, copy=True)
                return self.note(made, dataclasses.replace(form, copy=True))
            return made
        if scope.event and name in self.params:
            sort = self.s.sort(self.params[name])
            if sort.kind in ("input", "struct", "enum", *COLLECTIONS, *SCALAR_KINDS):
                return t.Param(name, sort, line)
            self.fail(line, f"a {sort.kind} parameter does not lower yet")
        if scope.event and name in self.chosen:
            if not self.posting:
                self.fail(line, f"the host chooses {name} after admission")
            sort = self.s.sort(self.chosen[name])
            if sort.kind == "list":
                self.fail(line, f"the list {name} reads through its items", scope.file)
            held = self.s.response_state(self.chosen[name], self.file)
            if held is None:
                return t.Chosen(name, _maybe(sort, True), None, line)
            if sort.kind == "set":
                self.fail(line, f"the set {name} reads as a set of records", scope.file)
            record = _maybe(self.s.record_sort(held), True)
            made = t.Chosen(name, record, self.state(held), line)
            form = _Form(state=held.name, when=response_relation(name), copy=True)
            return self.note(made, form)
        host = self.s.host(name, scope.file)
        if host is not None and host.params is None:
            return self.host_value(name, host, (), (), scope, line)
        found = self.define(name, scope)
        if found is not None and not found[0].params:
            return self.call(found, (), (), scope, line, "value")
        self.fail(line, f"reading {name} does not lower yet", scope.file)

    def let(self, name: str, line: int, mode: str) -> t.Let:
        """A read of a `let` name of the event, in one of the ways in which a line reads an expression (`read_as`). The name has one tree for each, and another one for a value that is read only where something reads it: the lowering writes the expression where a line reads the name, so the first line that reads it there is the one that reads its host values."""
        key = (name, mode, self.unread > 0)
        body = self.lets.get(key)
        if body is None:
            body = self.read_as(self.bindings[name].expr, self.scope, line, mode)
            if mode == "value" and name in self.typed:
                body = self.fitted(body, self.s.sort(self.typed[name]), line)
            self.lets[key] = body
        return t.Let(name, body, t.sort_of(body), line)

    def read_as(self, e: m.Expr, scope: _Scope, line: int, mode: str) -> t.Value:
        """An expression as a line reads it: as a value, as a condition, as the items of a collection, or as a set of records. The lowering refuses an expression by the way in which it is read."""
        match mode:
            case "value":
                return self.value(e, scope)
            case "condition":
                return self.condition(e, scope)
            case "items":
                return self.items(e, scope, line)
            case "collection":
                return self.collection(e, scope, line)
        raise ValueError(mode)

    def call(
        self,
        found: tuple[m.AppDefine, str],
        args: tuple[m.Expr, ...],
        kwargs: tuple,
        scope: _Scope,
        line: int,
        mode: str,
    ) -> t.Call:
        """A read of a top-level `let`, in one of the ways of `read_as`.

        The lowering writes the body for each line that reads the definition, with each argument in the place of its parameter: it lowers the argument where the body reads the parameter, in the scope of the line that passes it, and not at all where the body does not read it. The pass reads the body the same way first, which gives what refuses the line, what the line reads, and the form of the value. The definition itself has one tree for each way of reading it."""
        define, file = found
        args = _placed(args, kwargs, define.params)
        params = [(name, self.s.sort(ref)) for name, ref in define.params]
        passed: dict[str, Sort | _Later] = {
            name: _Later(arg, scope, sort) for (name, sort), arg in zip(params, args)
        }
        inner = _Scope(file, passed, when=scope.when)
        self.sides.append(set())
        try:
            written = self.read_as(define.expr, inner, line, mode)
        finally:
            named = self.sides.pop()
        if scope.named is not None:
            named.add(scope.named)
        if len(named) > 1:
            # The body reads a record that a value names by its identity alone, of the side that the value stands on, and one tree reads one side.
            message = f"reading records through {define.name} on two sides of the event does not lower yet"
            self.fail(line, message, scope.file)
        definition = self.definition(
            define, file, mode, scope.when, min(named, default=None)
        )
        built = []
        for (_, sort), arg in zip(params, args):
            if sort.kind in COLLECTIONS:
                built.append(self.later(partial(self.items, arg, scope, line)))
            else:
                built.append(self.later(partial(self.argument_of, arg, sort, scope)))
        sort = t.sort_of(definition.body)
        made = t.Call(definition, tuple(built), sort, line, written)
        return self.note(made, self.form(written))

    def argument_of(self, arg: m.Expr, sort: Sort, scope: _Scope) -> t.Value:
        return self.fitted(self.value(arg, scope), sort, getattr(arg, "line", 0))

    def definition(
        self,
        define: m.AppDefine,
        file: str,
        mode: str,
        when: str,
        named: str | None = None,
    ) -> t.Definition:
        """The tree of a top-level `let`, read in one of the ways of `read_as`. Its body does not see the event, and a state that it names alone is the state of the line that reads the definition: the one before the event, or the one after it."""
        found = self.definitions.get((id(define), mode, when, named))
        if found is None:
            params = tuple((name, self.s.sort(ref)) for name, ref in define.params)
            passed = frozenset(dict(params))
            scope = _Scope(file, dict(params), passed=passed, when=when, named=named)
            self.unread += 1
            try:
                body = self.read_as(define.expr, scope, define.line, mode)
            finally:
                self.unread -= 1
            found = t.Definition(define.name, file, params, body)
            self.definitions[id(define), mode, when, named] = found
        return found

    # The forms of values

    def note(self, v, form: _Form | None):
        self.forms[id(v)] = (v, form)
        return v

    def form(self, v: t.Value) -> _Form | None:
        """The form of a value. None where an argument of a definition decides it: nothing is refused by such a form, and `call` reads the body once more for each line that reads the definition, with each argument in the place of its parameter."""
        held = self.forms.get(id(v))
        if held is None:
            held = self.forms[id(v)] = (v, self.derive(v))
        return held[1]

    def values(
        self, found: t.Value, reader: str, scope: _Scope, line: int
    ) -> _Form | None:
        """The form of each item of a collection whose items a line reads as values. A list that the host chooses for the response holds each item at its position, so no line reads its items as values."""
        each = self.each(found)
        if each is not None and each.row:
            said = f"{reader} a list that the host chooses for the response"
            self.fail(line, f"{said} does not lower yet", scope.file)
        return each

    def each(self, found: t.Value) -> _Form | None:
        """The form of each item of a collection."""
        form = self.form(found)
        if form is None or form.item is not None:
            return None if form is None else form.item
        item = t.sort_of(found).item
        part = item is not None and item.kind in PARTS
        # A list or a set that is an item holds its items on the side of the list or the set that holds it, as a list or a set field does.
        nested = item is not None and item.kind in COLLECTIONS
        if not part and not nested:
            return PLAIN
        if form is None:
            return _Form(part=True) if part else PLAIN
        # The items of an argument stand before the event, and those of a host value on the side of the state that the line stands on, as the records that a host value names do.
        if form.path is not None:
            side = "before"
        elif form.held:
            side = self.reads.side
        else:
            side = form.side
        sources = _sources(found)
        if side is None and sources != [found]:
            # A choice or a join of lists gives the side that each of its sources gives, and a list or a set written without an item gives none.
            # A list or a set written without an item gives no item, so it gives no side.
            given = [
                one
                for one in sources
                if not (isinstance(one, t.Listed) and not one.items)
            ]
            sides = {
                each.side
                for each in map(self.each, given)
                if each is not None and (each.part or nested)
            }
            side = sides.pop() if len(sides) == 1 else None
        if not part:
            return PLAIN if side is None else _Form(side=side)
        return _Form(part=True, side=side)

    def derive(self, v: t.Value) -> _Form | None:
        match v:
            case t.Param(name=name, sort=sort) if sort.kind in STRUCTURES:
                return _Form(path=(name,))
            case t.Let(body=body):
                return self.again(self.form(body))
            case t.Convert(of=body) | t.Changed(patch=body):
                # `changed(p, r)` holds fields of the patch p.
                return self.form(body)
            case t.Record(state=state, when=when):
                return _Form(state=state, when=when)
            case t.Host(sort=sort) if sort.kind in ("struct", "input", *COLLECTIONS):
                return _Form(held=True)
            case t.With(base=base):
                under = self.form(base)
                if under is None:
                    return None
                # A patch of a base that no snapshot gives a value has none either.
                return _Form(
                    when=under.when,
                    made=v,
                    missing=under.missing,
                    side=self.kept_side(v, under),
                )
            case t.Records(state=state, when=when):
                return _Form(item=_Form(state=state, when=when))
            case t.HostRecords(state=state):
                return self.again(_Form(item=_Form(state=state, when=HELD + "0")))
            case (
                t.Filter(items=items)
                | t.Distinct(items=items)
                | t.Coalesce(left=items, right=None)
            ):
                return self.form(items)
            case t.Field(of=of, name=name, sort=sort):
                under = self.form(of)
                if under is None:
                    return None
                if under.part:
                    if sort.kind in (*PARTS, *COLLECTIONS):
                        # A view of an item's field group is built of the item's fields, as a structure that is no item is.
                        mixed = under.mixed or v.view
                        return _Form(part=True, side=under.side, mixed=mixed)
                    return PLAIN
                if sort.kind in PARTS and under.built and not v.view:
                    # The one value that a line builds and gives the field stands for it.
                    values = self.reads.holding(of, name)
                    if (
                        len(values) == 1
                        and values[0] is not None
                        and not isinstance(values[0], t.Refused)
                    ):
                        return self.form(values[0])
                    given = self.reads.ways(of, name)
                    kept = [
                        self.kept_item(one) for one in given if isinstance(one, _Held)
                    ]
                    if (
                        sort.partial
                        and len(kept) == len(given)
                        and all(form is not None for form in kept)
                    ):
                        # A patch that only items give, as `with` that keeps the patch of the item does, is the field of those items.
                        sides = {form.side for form in kept if form is not None}
                        return _Form(
                            part=True,
                            side=sides.pop() if len(sides) == 1 else None,
                            mixed=any(form is not None and form.mixed for form in kept),
                        )
                    # A way that gives the field no value leaves it missing, and the others decide what it holds.
                    ways = [
                        None if isinstance(one, _Held) else one
                        for one in given
                        if not isinstance(one, _Ungiven)
                    ]
                    forms = [
                        self.form(one)
                        for one in ways
                        if one is not None and not isinstance(one, t.Refused)
                    ]
                    if None not in ways and any(
                        form is not None and form.part for form in forms
                    ):
                        # A value that an item of a list or a set may give is read as such an item (§13), of the side of the items that give it where they have one. A way that takes the field from what holds it, as an item or an argument that `with` builds on, leaves the value built, and its sides read through `sides`.
                        sides = {
                            form.side
                            if form.part
                            else _holder_side(form, self.reads.side)
                            for form in forms
                            if form is not None
                        }
                        mixed = any(
                            form is not None and (form.mixed or not form.part)
                            for form in forms
                        )
                        return _Form(
                            part=True,
                            side=sides.pop() if len(sides) == 1 else None,
                            mixed=mixed,
                        )
                if sort.kind == "group" or (
                    under.path is None and sort.kind in ("input", "struct")
                ):
                    # A field group or a structure that a field holds, of a value that no snapshot gives, has no value either.
                    # A field group of a record stands where the record does.
                    side = (
                        _holder_side(under, self.reads.side)
                        if sort.kind == "group"
                        else None
                    )
                    return _Form(
                        when=under.when, made=v, missing=under.missing, side=side
                    )
                if sort.kind in COLLECTIONS:
                    side = _holder_side(under, self.reads.side)
                    if side is None and isinstance(of, t.Host):
                        # A record that a host value names by its identity stands on the side of the state that the line stands on.
                        side = self.reads.side
                    elif side is None and t.sort_of(of).kind == "entity":
                        # A record that a value names by its identity alone stands before the event.
                        named = None if under.structure else _side(under)
                        side = named if named in ("before", "after") else None
                    return _Form(empty=under.built, side=side)
                if under.path is not None and sort.kind in ("input", "struct"):
                    return _Form(path=(*under.path, name))
                if sort.kind == "entity":
                    # A field that refers to a record names a record of the one state that holds its entity: after the event where the record that holds the field is one after it, and else before the event.
                    found = self.s.holding(sort)
                    when = under.when if under.when in ("after", MIXED) else "before"
                    if len(found) != 1:
                        return PLAIN
                    if _defaulted(of, name):
                        # Nothing but its default gives the field: the record stands where the default names it.
                        sides = set(self.reads.sides(of, name, self.form))
                        when = sides.pop() if len(sides) == 1 else when
                    return _Form(state=found[0].name, when=when)
        return PLAIN

    def kept_item(self, way: _Held) -> _Form | None:
        """The form of a structure that a field of an item holds, where a way takes the field from the item, as `with` that does not set the field does; None for another value that holds the field, as an argument."""
        under = self.form(way.holder)
        if under is None or not under.part:
            return None
        return _Form(part=True, side=under.side, mixed=under.mixed)

    def kept_side(self, v: t.With, under: _Form) -> str | None:
        """The side of the records that the fields of `v` name: the one side of its base and of each value that it names or takes, before or after the event; none where they differ, or where it sets a list or a set field to a value whose records it cannot place, as a list field that it reads."""
        # An item keeps the records of its fields on its own side.
        sides = {under.side if under.part else _holder_side(under, self.reads.side)}
        given = [value for _, value in v.named if value is not None]
        pending = [*given, *v.patches]
        for name, value in v.named:
            if value is None or _may_be_missing(value):
                # A field that `with` states `absent`, or gives a value that may be missing, takes its default.
                default = self.reads.default_of(v, name)
                if default is not None:
                    pending.append(default)
        while pending:
            value = pending.pop()
            if isinstance(value, t.AsItem):
                # A structure or a list among the items of a written list names the records that it names.
                value = value.of
            sort = t.sort_of(value)
            if isinstance(value, t.Build) and sort.kind in PARTS:
                # A structure that the line builds field by field, as a field group that an item gives, names the records that its fields, its patches, and the defaults of the fields that it may leave to them name.
                # A field takes its default where the line states it `absent` or gives it a value that may be missing.
                given = {
                    name
                    for name, held in value.named
                    if held is not None and not _may_be_missing(held)
                }
                groups = dict(value.groups)
                given |= {
                    f
                    for g, held in value.named
                    if held is not None
                    for f in groups.get(g, ())
                }
                pending.extend(held for _, held in value.named if held is not None)
                pending.extend(value.patches)
                shape = self.reads.shapes.get(t.named(sort))
                for declared in shape.fields if shape else ():
                    if declared.name in given or _names_no_record(declared.sort):
                        continue
                    default = self.reads.default(declared)
                    if default is not None:
                        pending.append(default)
                continue
            if sort.kind in COLLECTIONS:
                if _names_no_record(sort):
                    continue
                # A set that the line writes out holds the list of its items.
                written = value.items if isinstance(value, t.Distinct) else value
                if isinstance(written, t.Listed):
                    # A list or a set that the line writes out names the records that its items name.
                    pending.extend(written.items)
                    continue
                # A join or a choice of lists names the records that each of its parts names, a set of a list or a filter those that its list names, and the records of a state stand on the side that it reads.
                match value:
                    case t.Records(when=when):
                        sides.add(when)
                        continue
                    case t.Distinct(items=items) | t.Filter(items=items):
                        pending.append(items)
                        continue
                    case t.Joined(left=left, right=right):
                        pending.extend((left, right))
                        continue
                    case t.If(then=then, otherwise=otherwise):
                        pending.extend(v for v in (then, otherwise) if v is not None)
                        continue
                    case t.Coalesce(left=left, right=right):
                        pending.extend(v for v in (left, right) if v is not None)
                        continue
                # A list or a set of structures or of lists that an argument, an item, or a record holds names its records on the side of what holds it.
                each = self.each(value)
                if each is not None and each.side in ("before", "after"):
                    sides.add(each.side)
                    continue
                return None
            form = self.form(value)
            if form is None:
                return None
            if sort.kind == "entity":
                # A value that names a record by its identity alone names it on its side, and a record of a state stands on its own: what a line reads of the record, as a list field of it, reads it there, so its side must be the side of the item.
                sides.add(_side(form))
            elif sort.kind in PARTS:
                sides.add(
                    form.side if form.part else _holder_side(form, self.reads.side)
                )
        side = sides.pop() if len(sides) == 1 else None
        return side if side in ("before", "after") else None

    def again(self, form: _Form | None) -> _Form | None:
        """The form of a collection that is read once more. The lowering writes the records of a call of a host function under a name of their own for each read of them."""
        if form is None or form.item is None:
            return form
        if not form.item.when.removeprefix(HELD).isdecimal():
            # The records of a state, or of a host value without parameters, which has one relation.
            return form
        when = f"{HELD}{next(self.fresh)}"
        return dataclasses.replace(form, item=dataclasses.replace(form.item, when=when))

    def anchored(self, v: t.Value) -> _Form | None:
        """The form of a value, with the state that holds its record where the value refers to a record without naming it, as an argument does: a record before the event."""
        form = self.form(v)
        sort = t.sort_of(v)
        if form is None or sort.kind != "entity" or form.state is not None:
            return form
        if form.structure or form.copy:
            return form
        found = self.s.holding(sort)
        return _Form(state=found[0].name) if len(found) == 1 else form

    def whole_number(
        self, v: t.Value, file: str, line: int, sized: bool = True
    ) -> None:
        """A value where a line reads an `int`. With `sized`, the line gives it to a place of 32 bits, which a literal must fit."""
        form = self.form(v)
        if form is None:
            return
        kind = t.sort_of(v).kind
        if form.structure:
            self.fail(line, "a structure where an int is read does not lower yet", file)
        if kind not in ("int", "decimal", "entity"):
            self.fail(
                line, f"a {kind} value where an int is read does not lower yet", file
            )
        if sized and form.literal is not None and form.literal not in m.INT_RANGE:
            self.fail(line, f"{form.literal} does not fit the 32 bits of an int", file)

    def value(self, e: m.Expr, scope: _Scope) -> t.Value:
        e = self.plain(e, scope)
        match e:
            case m.Path(names=(head, *rest), line=line):
                v = self.head(head, scope, line)
                for name in rest:
                    v = self.field(v, name, scope, line)
                return v
            case m.Select(base=base, names=names, line=line):
                v = self.value(base, scope)
                for name in names:
                    v = self.field(v, name, scope, line)
                return v
            case m.Index(base=m.Path(names=(name,)), key=at, line=line) if (
                self.names_state(name, scope)
            ):
                return self.record(name, at, scope, line, scope.when)
            case m.Index(
                base=m.Path(names=(("before" | "after") as when, state)),
                key=at,
                line=line,
            ):
                if state not in self.s.states:
                    self.fail(line, f"no state {state}", scope.file)
                if when == "after" and not self.transition:
                    self.fail(line, "only a transition program reads after", scope.file)
                return self.record(state, at, scope, line, when)
            case m.Int(value=v, line=line):
                return self.whole(v, scope, line)
            case m.Neg(expr=m.Int(value=v, line=line)):
                return self.whole(-v, scope, line)
            case m.Dec(text=text, line=line):
                return self.decimal(parse(text), scope, line)
            case m.Neg(expr=m.Dec(text=text, line=line)):
                return self.decimal(-parse(text), scope, line)
            case m.Str(line=line):
                return self.text(e, line)
            case m.Bool(value=v, line=line):
                return t.Constant(v, t.BOOL, line)
            case m.Call(name=name, args=args, kwargs=kwargs, line=line) if (
                found := self.define(name, scope)
            ) is not None:
                return self.call(found, args, kwargs, scope, line, "value")
            case m.Call(name=name, args=args, kwargs=kwargs, line=line) if (
                self.s.constructs(name, scope.file)
            ):
                return self.construct(name, args, kwargs, scope, line)
            case m.Call(name=name, args=(), kwargs=kwargs, line=line) if (
                found := self.s.carrying(name, scope.file)
            ) is not None:
                enum, value = found
                fields = self.s.variant(enum, value)
                named, groups, builds = self.named(fields, kwargs, (), scope, line)
                made = t.Build((), named, groups, fields, line)
                self.reads.givens[id(made)] = (made, builds)
                self.note(made, _Form(when=scope.when, made=made))
                # The value holds each of its fields as one text, so the line reads each where it builds the value.
                self.shape(fields, scope.file, line)
                outer, self.reader = self.reader, line
                try:
                    self.reads.compared(made, fields)
                finally:
                    self.reader = outer
                return t.Variant(value, made, enum, line)
            case m.Call(name=name, args=args, kwargs=kwargs, line=line) if (
                host := self.s.host(name, scope.file)
            ) is not None:
                return self.host_value(name, host, args, kwargs, scope, line)
            case m.Call(name=name, args=(arg,), kwargs=(), line=line) if (
                target := self.s.converts(name, scope.file)
            ) is not None:
                v = self.value(arg, scope)
                values = tuple(x.name for x in target.values)
                sort = Sort("enum", t.sort_of(v).optional, target.name, values)
                return t.Convert(v, sort, line)
            case m.Sum(expr=inner, var=var, collection=collection, line=line):
                return self.total(inner, var, collection, scope, line)
            case m.Call(name="length", args=(text,), kwargs=(), line=line):
                v = self.value(text, scope)
                return t.Length(v, _maybe(INT, v), line)
            case m.Call(
                name="count", args=(m.Path(names=(name,)),), kwargs=(), line=line
            ) if self.list_parameter(name, scope):
                # The positions of a list are counted without a read of an item, so a list of records counts too.
                sort = self.s.sort(self.params[name])
                return t.Count(t.Param(name, sort, line), INT, line)
            case m.Call(name="count", args=(collection,), kwargs=(), line=line):
                items = self.items(collection, scope, line)
                return t.Count(items, _maybe(INT, items), line)
            case m.Call(
                name="round", args=(a, m.Int(value=places)), kwargs=(), line=line
            ):
                v = self.number(self.value(a, scope), scope, line)
                return t.Round(v, places, _maybe(DECIMAL, v), line)
            case m.Call(name="changed", args=(p, r), kwargs=(), line=line):
                patch = self.value(p, scope)
                record = self.value(r, scope)
                self.shape(t.sort_of(patch), scope.file, line)
                self.changed_fields(patch, record, scope, line)
                sort = _maybe(t.sort_of(patch), patch, record)
                return t.Changed(patch, record, sort, line)
            case m.Call(
                name=("min" | "max") as name, args=(a, b), kwargs=(), line=line
            ):
                return self.arith(name, a, b, scope, line)
            case m.Arith(op=op, left=a, right=b, line=line):
                return self.arith(op, a, b, scope, line)
            case m.Neg(expr=a, line=line):
                v = self.number(self.value(a, scope), scope, line)
                return t.Negate(v, _maybe(DECIMAL, v), line)
            case m.If(condition=c, then=a, otherwise=b, line=line):
                if isinstance(a, m.Absent) and isinstance(b, m.Absent):
                    # The lowering reads the condition for a branch that gives a value, and here none does.
                    self.one_of([None, None], scope, line)
                condition = self.condition(c, scope)
                # The lowering writes a branch once for each way in which the condition holds, so a branch under a condition that never holds is not read: nothing refuses it, and it reads no host value.
                dead = isinstance(a, m.Absent) or _never(condition)
                then = None if dead else self.value(a, scope)
                otherwise = None if isinstance(b, m.Absent) else self.value(b, scope)
                sort, form = self.one_of([then, otherwise], scope, line, e)
                # A name beside a value of an enum whose values carry fields is a value of the enum, also where the value stands in a branch that never runs.
                declared = self.named_sort(a, scope) if dead else None
                if declared is not None and declared.carrying and sort.kind == "text":
                    sort = dataclasses.replace(declared, optional=sort.optional)
                    otherwise = (
                        None if otherwise is None else t.Convert(otherwise, sort, line)
                    )
                absent = isinstance(a, m.Absent) or isinstance(b, m.Absent)
                missing = sort.optional or absent
                made = t.If(condition, then, otherwise, _maybe(sort, missing), line)
                return self.note(made, form)
            case m.Coalesce(left=m.Absent(), right=b):
                # `absent ?? b` is b, and `a ?? absent` is a.
                return self.value(b, scope)
            case m.Coalesce(left=a, right=m.Absent()):
                return self.value(a, scope)
            case m.Coalesce(left=a, right=b, line=line):
                left, right = self.value(a, scope), self.value(b, scope)
                sort, form = self.one_of([left, right], scope, line, e)
                return self.note(
                    t.Coalesce(left, right, _maybe(sort, right), line), form
                )
            case m.With(base=base, patches=patches, fields=named, line=line):
                record = self.value(base, scope)
                sort = t.sort_of(record)
                if sort.kind not in ("entity", "struct", "group"):
                    self.fail(
                        line, f"`with` on a {sort.kind} does not lower", scope.file
                    )
                given = tuple(self.value(p, scope) for p in patches)
                fields, groups, builds = self.named(sort, named, given, scope, line)
                sort = _maybe(sort, record, *given)
                made = t.With(record, given, fields, groups, sort, line)
                self.reads.givens[id(made)] = (made, builds)
                return made
            case (
                m.Logic()
                | m.Not()
                | m.Compare()
                | m.Exists()
                | m.Missing()
                | m.Member()
                | m.Nonempty()
                | m.IsKind()
                | m.Quant()
            ):
                return self.condition(e, scope)
            case m.Call(name=name, args=(_, _), kwargs=()) if name in TEXT_TESTS:
                return self.condition(e, scope)
            case m.Call(name="made_of", args=(_, *_), kwargs=()):
                return self.condition(e, scope)
        self.fail(
            getattr(e, "line", self.line),
            f"{_words(e)} as a value does not lower yet",
            scope.file,
        )

    def whole(self, n: int, scope: _Scope, line: int) -> t.Constant:
        """An integer that a line writes."""
        form = _Form(literal=n, origin=(scope.file, line))
        return self.note(t.Constant(n, INT, line), form)

    def decimal(self, n: Fraction, scope: _Scope, line: int) -> t.Constant:
        """A decimal that a line writes. One without decimal places is the integer of its value where a line reads an `int`, as `6.0` is 6."""
        made = t.Constant(n, DECIMAL, line)
        if n.denominator != 1:
            return made
        return self.note(made, _Form(literal=int(n), origin=(scope.file, line)))

    def list_parameter(self, name: str, scope: _Scope) -> bool:
        """Whether a name that the event's scope reads is one of its list parameters."""
        return (
            scope.event
            and name not in scope.names
            and name not in self.bindings
            and name in self.params
            and self.s.sort(self.params[name]).kind == "list"
        )

    def text(self, e: m.Str, line: int) -> t.Constant:
        """A text literal. One that stands for a date or a timestamp (§4.4) is that value as a snapshot gives it: a timestamp at the offset of UTC, so that two spellings of one time are one value."""
        kind = self.s.c.time_texts.get(id(e))
        if kind is None:
            return t.Constant(e.value, Sort("text"), line)
        if kind == "date" and application.valid_date(e.value):
            return t.Constant(e.value, Sort("date"), line)
        written = None if kind == "date" else times.timestamp(e.value)
        if written is None:
            words = (
                "a date YYYY-MM-DD" if kind == "date" else "a timestamp with an offset"
            )
            self.fail(line, f'"{e.value}" is not {words}')
        try:
            moment = written.astimezone(datetime.UTC)
        except OverflowError:
            self.fail(line, f'"{e.value}" {times.BEYOND}')
        return t.Constant(moment.isoformat(), Sort("timestamp"), line)

    def number(self, v: t.Value, scope: _Scope, line: int) -> t.Value:
        kind = t.sort_of(v).kind
        if kind not in NUMERIC:
            self.fail(line, f"arithmetic on a {kind} does not lower", scope.file)
        return v

    def arith(self, op: str, a: m.Expr, b: m.Expr, scope: _Scope, line: int) -> t.Arith:
        left = self.number(self.value(a, scope), scope, line)
        right = self.number(self.value(b, scope), scope, line)
        return t.Arith(op, left, right, _maybe(DECIMAL, left, right), line)

    def one_of(
        self,
        rows: list[t.Value | None],
        scope: _Scope,
        line: int,
        e: m.Expr | None = None,
    ) -> tuple[Sort, _Form | None]:
        """The sort and the form of a value that is one of several: numbers that are not all of them `int` are decimals, names beside values of an enum have the sort of the enum, and any other values have the sort of the first. It is optional where one of them is."""
        every = [v for v in rows if v is not None]
        file = scope.file
        if not every:
            return self.never_there(e, scope, line), _Form(missing=True)
        forms = [form for v in every if (form := self.form(v)) is not None]
        known = len(forms) == len(every)
        there = [form for form in forms if not form.missing]
        if known and any(form.part for form in there):
            # A choice between items of lists or sets, or between such an item and a structure, is read as such an item, of the one side that each way gives where they agree.
            sides = {
                form.side if form.part else _holder_side(form, self.reads.side)
                for form in there
            }
            held = [v for v, form in zip(every, forms) if not form.missing]
            side = sides.pop() if len(sides) == 1 else None
            mixed = any(form.mixed or not form.part for form in there)
            made = _Form(part=True, side=side, mixed=mixed)
            return _maybe(t.sort_of(held[0]), *every), made
        if known and any(form.structure for form in forms):
            # A list or a set that is always missing holds no item, so it chooses no way to hold one.
            if not all(form.structure or form.missing for form in forms):
                self.fail(line, "a choice between a structure and a value", file)
            held = [v for v, form in zip(every, forms) if not form.missing]
            made = _Form(when=self.side(forms), made=held)
            return _maybe(t.sort_of(held[0]), *every), made
        # The lowering leaves out a value that no snapshot gives, so the others decide the sort and the records.
        found = [v for v in every if (form := self.form(v)) is None or not form.missing]
        if not found:
            return _maybe(t.sort_of(every[0]), *every), _Form(missing=True)
        forms = [form for v in found if (form := self.form(v)) is not None]
        sorts = [t.sort_of(v) for v in found]
        if all(s.kind in NUMERIC for s in sorts) and any(
            s.kind != "int" for s in sorts
        ):
            return _maybe(DECIMAL, *every), PLAIN if known else None
        if not known:
            return _maybe(_chosen(sorts), *every), None
        one = len({(s.kind, s.name) for s in sorts}) == 1
        if not one and not all(s.kind in ("text", "enum") for s in sorts):
            self.fail(line, "the branches of a value have different sorts", file)
        if sorts[0].kind == "int":
            for v in found:
                self.whole_number(v, file, line, False)
        states = {form.state for form in forms}
        when = self.side(forms)
        if sorts[0].kind == "entity":
            # A value that names a record by its identity alone names one before the event, and the records of two sources keep the state that holds them.
            sides = {_side(form) for form in forms}
            when = sides.pop() if len(sides) == 1 else MIXED
            if when == MIXED:
                states.discard(None)
        # The lowering writes the values into one column, and a record has the column of its identity.
        sort = _chosen(sorts)
        self.s.column(sort, file, line)
        state = states.pop() if len(states) == 1 else None
        copies = {form.copy for form in forms}
        made = _Form(state=state, when=when, copy=any(copies))
        return _maybe(sort, *every), made

    def never_there(self, e: m.Expr | None, scope: _Scope, line: int) -> Sort:
        """The sort of a list or a set that `if` or `??` gives and that is always missing, as `if false then xs else absent`: it holds no item whose sort a line could read, as `[]` holds none. A value of any other type that is always missing does not lower."""
        declared = self.typed_sort(e)
        if declared is None or declared.kind not in COLLECTIONS:
            self.fail(line, "a value that is always absent does not lower", scope.file)
        return Sort(declared.kind, True, item=NOTHING)

    def typed_sort(self, e: m.Expr | None) -> Sort | None:
        """The sort of the type that the check gives a written list or set or a choice, with each alias resolved, or None where the check gives none."""
        declared = None if e is None else self.s.c.typed.get(id(e))
        if declared is None:
            return None
        try:
            return self.s.sort(declared)
        except CompileError:
            return None

    def item_name(self, e: m.Expr, scope: _Scope) -> bool:
        """Whether an expression gives an item of a list or a set that is itself a list or a set: its name, or a choice by `if` or `??` whose every side that is not `absent` gives one."""
        match e:
            case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
                sides = [side for side in (a, b) if not isinstance(side, m.Absent)]
                return bool(sides) and all(self.item_name(s, scope) for s in sides)
            case m.Path(names=(name,)):
                bound = scope.names.get(name)
                return (
                    isinstance(bound, Sort)
                    and bound.kind in COLLECTIONS
                    and name not in scope.passed
                )
        return False

    def side(self, forms: list[_Form]) -> str:
        """The relations that hold the records of a choice."""
        sides = {form.when for form in forms if form.state is not None or form.built}
        if len(sides) > 1:
            return MIXED
        return sides.pop() if sides else "before"

    def named_sort(self, e: m.Expr, scope: _Scope) -> Sort | None:
        """The sort that a name of a parameter or a constructor of an enum value declares, without reading the expression; None for any other expression."""
        match e:
            case m.Path(names=(name,)):
                bound = scope.names.get(name)
                if isinstance(bound, Sort):
                    return bound
                if isinstance(bound, _Later):
                    return bound.sort
                if bound is None and scope.event and name in self.params:
                    return self.s.sort(self.params[name])
            case m.Call(name=name):
                found = self.s.carrying(name, scope.file)
                if found is not None:
                    return found[0]
        return None

    def fitted(self, v: t.Value, sort: Sort, line: int) -> t.Value:
        """A value that is given to a parameter or a field of a sort. One whose own type fits a `decimal(p, s)` needs no check, and neither does a literal with at most p - s integer digits. A number that is given to an `int` is checked unless a line writes it as a whole number within 32 bits: arithmetic gives a decimal. A name that is given to an enum whose values carry fields is a value of the enum."""
        if sort.carrying and t.sort_of(v).kind == "text":
            return t.Convert(v, _maybe(sort, v), line)
        if sort.kind == "text" and sort.length is not None:
            # A text with more characters than the `text(N)` that it is given to is an evaluation error where it is read (§4.4).
            # The sort of a choice or of a list takes the bound of one of its parts, so only a literal is known to fit.
            if t.sort_of(v).kind != "text":
                return v
            if (
                isinstance(v, t.Constant)
                and isinstance(v.value, str)
                and len(v.value) <= sort.length
            ):
                return v
            return t.Fit(v, sort, line)
        if sort.kind == "int":
            form = self.form(v)
            if t.sort_of(v).kind not in NUMERIC:
                return v
            literal = None if form is None else form.literal
            if literal is not None and literal in m.INT_RANGE:
                return v
            return self.note(t.Bounded(v, t.sort_of(v), line), form)
        if sort.kind != "decimal" or sort.precision is None or sort.scale is None:
            return v
        whole = sort.precision - sort.scale
        own = t.sort_of(v)
        if (
            own.kind == "decimal"
            and own.precision is not None
            and own.scale is not None
            and own.precision - own.scale <= whole
            and own.scale <= sort.scale
        ):
            return v
        if own.kind not in NUMERIC:
            return v
        # A literal may reach the parameter through a `let` name or another definition.
        form = self.form(v)
        literal = None if form is None else form.literal
        if literal is not None and integer_digits(Fraction(literal)) <= whole:
            return v
        return t.Fit(v, sort, line)

    def record(
        self, state: str, at: m.Expr, scope: _Scope, line: int, when: str
    ) -> t.Record:
        """`s[at]`: the record of a state under a key."""
        info = self.s.states[state]
        # No record may have the key.
        sort = _maybe(self.s.record_sort(info), True)
        return t.Record(state, when, self.key(info, at, scope, line), sort, line)

    def identity_sort(self, sort: Sort, line: int) -> Sort:
        """The sort of the value that keys a record of an entity: an identity that refers to a record of another entity holds the identity of that record."""
        identity = self.s.identity_of(sort, self.file, line)
        return self.s.sort(self.s.held_identity(identity, self.file, line).type)

    def identity(self, v: t.Value, sort: Sort, scope: _Scope, line: int) -> t.Field:
        """A record by the value that keys it. An identity that refers to a record of another entity is read as the value that keys that record, whether or not a state holds it."""
        identity = self.s.identity_of(sort, self.file, line)
        if self.s.sort(identity.type).kind != "entity":
            return self.field(v, identity.name, scope, line)
        made = self.field(v, identity.name, scope, line, compared=True)
        held = self.s.sort(self.s.held_identity(identity, self.file, line).type)
        return t.Field(made.of, made.name, _maybe(held, made.sort.optional), line)

    def key(
        self, info: StateInfo, at: m.Expr, scope: _Scope, line: int
    ) -> tuple[t.Value, ...]:
        """The values of the key that `s[at]` names."""
        file = scope.file
        if not info.composite:
            keys: tuple[t.Value, ...] = (self.value(at, scope),)
            self.whole_key(at, keys[0], file, line)
            identity = self.s.sort(info.identity.type)
            if identity.kind == "int":
                self.whole_number(keys[0], file, line)
                keys = (self.fitted(keys[0], INT, line),)
            elif identity.kind == "entity":
                # A record names the record that it keys by the value that keys it, also a record that the line builds.
                keys = (self.identity(keys[0], identity, scope, line),)
            elif identity.kind == "text":
                keys = (self.fitted(keys[0], self.s.field_sort(info.identity), line),)
        elif isinstance(at, m.Keys) and len(at.items) == len(info.keys):
            found = []
            for item, part in zip(at.items, info.keys, strict=True):
                v = self.value(item, scope)
                self.whole_key(item, v, file, line)
                sort = self.s.field_sort(part)
                # A field that refers to a record holds the identity of that record.
                while sort.kind == "entity":
                    sort = self.s.field_sort(self.s.identity_of(sort, file, line))
                decimal = sort.kind == "decimal" and t.sort_of(v).kind != "entity"
                if not decimal and self.s.column(sort, file, line) == "number":
                    self.whole_number(v, file, line)
                    v = self.fitted(v, INT, line)
                elif sort.kind == "text" and t.sort_of(v).kind != "entity":
                    v = self.fitted(v, sort, line)
                found.append(v)
            keys = tuple(found)
        else:
            self.fail(line, f"the key of {info.shape.name} has {len(info.keys)} values")
        return keys

    def whole_key(self, item: m.Expr, v: t.Value, file: str, line: int) -> None:
        """A value of a key. The check computes the decimal places of a value from its parts (§5.4) and reports none for a key, so a decimal that it does not count as a whole number is refused as the key of an `int` identity. A parameter of a definition has no form: it stands for what each call gives it."""
        if id(item) not in self.s.c.fractional or self.form(v) is None:
            return
        if t.sort_of(v).kind == "decimal":
            self.fail(
                getattr(item, "line", line),
                "a number that may have decimal places as the key of an int does not lower yet",
                file,
            )

    def field(
        self, v: t.Value, name: str, scope: _Scope, line: int, compared: bool = False
    ) -> t.Field:
        """A field of a value, or a field group of a record. `compared` says that the field is read to compare two structures, which compares a field that refers to a record by the identity that it holds, without the record."""
        sort = t.sort_of(v)
        file = scope.file
        if sort.carrying:
            carried = self.carried(v, name, file, line)
            return self.part_field(carried, name, None, file, line)
        form = self.form(v)
        if form is not None and form.part:
            group = self.s.group(sort, name)
            held = self.s.fields(sort, file, line)
            if group is not None and all(
                member in held for member in self.s.fields(group, file, line)
            ):
                # A field group that the item's type declares is a view of the item's fields (§4.9), which the item holds by their own names. An input that leaves out a field of the group holds no such view.
                return t.Field(v, name, _maybe(group, v), line, view=True)
            return self.part_field(v, name, form.side, file, line, compared)
        group = self.s.group(sort, name)
        # An input holds the fields of a group of its record one by one, so its group is a view of them, as a record's is (§4.9).
        viewed = form is None or form.built or form.held or form.state is not None
        if group is not None and (
            viewed or (sort.kind == "input" and form is not None and not form.held)
        ):
            return t.Field(v, name, _maybe(group, v), line, view=True)
        if form is not None and not (
            form.structure or form.missing or sort.kind == "entity"
        ):
            # The lowering reads the fields of an argument, of a struct that a host value gives, of a value that an expression builds, and of a record. An item of a list of structures is none of them.
            self.fail(line, f"reading {name} of a {sort.kind} does not lower yet", file)
        if group is not None and form is not None:
            if form.path is not None:
                dotted = ".".join((*form.path, name))
                self.fail(line, f"reading {dotted} does not lower yet", file)
            self.fail(line, f"reading {name} of {sort.name} does not lower yet", file)
        if sort.kind in ("input", "struct", "group"):
            info = self.s.fields(sort, file, line).get(name)
            if info is None:
                self.fail(line, f"{sort.name} has no field {name}", file)
            found = info.sort
        elif sort.kind == "entity":
            if form is not None and form.state is None and not form.structure:
                # A record that names no state is a record of the one state that holds its entity.
                self.s.state_of(sort, file, line)
            info = self.s.fields(sort, file, line).get(name)
            if info is None:
                self.fail(
                    line, f"reading {name} of {sort.name} does not lower yet", file
                )
            found = info.sort
        else:
            self.fail(line, f"reading {name} of a {sort.kind} does not lower yet", file)
        if found.kind == "entity" and not compared:
            # A field that refers to a record names a record of the one state that holds its entity.
            self.s.state_of(found, file, line)
        filled = None
        if found.kind in COLLECTIONS:
            # A list or a set is read through its items. As a value it is only asked for, and only where the value that holds it is built without an item of it. The lowering says so at once of a value that no expression builds, and of a set before it looks for the value of the field.
            message = f"reading the {found.kind} {name} does not lower yet"
            if form is not None and not form.built:
                self.fail(line, message, file)
            whole = found.kind == "set"
            if form is not None and whole and not self.reads.unfilled(v, name, True):
                self.fail(line, message, file)
            if form is not None and not self.unread:
                # The lowering writes what gives the field where the line reads the field, and then refuses a field that may hold an item.
                self.reading(v, name, line)
                if info.decl.default is None and not found.optional:
                    self.valued(form, name, file, line)
                if not self.reads.unfilled(v, name, whole):
                    self.fail(line, message, file)
            filled = t.Refused(file, line, f"{self.label}: {message}")
        elif form is not None and form.built and not self.unread:
            # The lowering writes what gives the field where the line reads the field, and is refused by it there.
            self.reading(v, name, line)
        if form is not None and info.decl.default is None and not found.optional:
            self.valued(form, name, file, line)
        made = t.Field(v, name, _maybe(found, found.optional, v), line, filled)
        if isinstance(v, t.Host) and sort.kind == "entity":
            # A host value names its record by its identity, on the side of the state that the line stands on.
            made = dataclasses.replace(made, when=self.reads.side)
            self.naming(self.reads.side)
        elif found.kind == "entity" and not compared:
            if form is None:
                # A value of an argument of a definition names its record on the side that the line that reads the definition gives.
                made = dataclasses.replace(made, when=scope.named)
            elif form.path is not None:
                # An argument of the event names its records before the event.
                self.naming("before")
            elif form.held:
                # A host value names its records on the side of the state that the line stands on.
                made = dataclasses.replace(made, when=self.reads.side)
                self.naming(self.reads.side)
        if form is None or found.kind in COLLECTIONS:
            return made
        if form.missing or self.never(form, name, file, line):
            return self.note(made, _Form(missing=True))
        holders = self.s.holding(found) if found.kind == "entity" else []
        if form.built and self.unread and not compared:
            # In the tree of a definition, a value built on an argument of the definition names its record on the side that the line that reads the definition gives, as the argument does; a record of a state holds its own side. The line that reads the definition refuses two sides.
            return dataclasses.replace(made, when=scope.named)
        if form.built and not self.unread and not compared and len(holders) == 1:
            # A way that names the record by its identity alone, as an item does, names it on its own side, and the evaluator reads such a record on the side that the field states. Two such sides, or an item of no side, leave the field none.
            alone = set(self.reads.sides(v, name, self.form, True))
            if len(alone) > 1 or "" in alone:
                self.fail(
                    line, f"reading {name} of a {sort.kind} does not lower yet", file
                )
            if alone == {"after"}:
                made = dataclasses.replace(made, when="after")
            for side in alone:
                self.naming(side)
            # The record that the field refers to stands where the value that gives the field does.
            sides = self.reads.sides(v, name, self.form)
            if sides:
                when = sides[0] if len(set(sides)) == 1 else MIXED
                return self.note(made, _Form(state=holders[0].name, when=when))
        return made

    def carried(self, v: t.Value, name: str, file: str, line: int) -> t.Value:
        """The fields that a value of an enum carries, of the values that carry the field `name`: one text, as an item of a list holds a struct."""
        carrier = self.s.carrier(t.sort_of(v), name, file, line)
        self.shape(carrier, file, line)
        return self.note(t.Carried(v, _maybe(carrier, True), line), _Form(part=True))

    def part_field(
        self,
        v: t.Value,
        name: str,
        side: str | None,
        file: str,
        line: int,
        compared: bool = False,
    ) -> t.Field:
        """A field of an item that a list or a set holds as one value. Its list or set field is read through its items. A field that refers to a record names a record of the one state that holds its entity, on the side of the record or the argument that holds the item (`side`)."""
        sort = t.sort_of(v)
        info = self.s.fields(sort, file, line).get(name)
        if info is None:
            self.fail(line, f"reading {name} of a {sort.kind} does not lower yet", file)
        if info.sort.kind in COLLECTIONS:
            if sort.kind == "group":
                # A field group of an item that holds every field holds the field wherever it is there (presence); one that a way of a choice takes from a patch, a host value, or a value that a line builds holds the fields that the value sets of it, which Vard does not read yet.
                self.fail(
                    line, f"reading {name} of a {sort.kind} does not lower yet", file
                )
            if info.sort.item is not None and info.sort.item.kind == "entity":
                self.fail(line, "a collection of records does not lower yet", file)
            # A patch that a list or a set holds sets a list or a set field or leaves it out, and `exists` reads which.
            return t.Field(v, name, _maybe(info.sort, True, v), line)
        found = self.s.holding(info.sort) if info.sort.kind == "entity" else []
        if compared and info.sort.kind == "entity":
            # A comparison reads the identity that the field holds, without the record.
            return t.Field(v, name, _maybe(info.sort, info.sort.optional, v), line)
        if info.sort.kind == "entity" and (side is None or len(found) != 1):
            # The item alone does not tell which state holds the record, nor on which side of the event.
            self.fail(line, f"reading {name} of a {sort.kind} does not lower yet", file)
        made = t.Field(v, name, _maybe(info.sort, info.sort.optional, v), line)
        if info.sort.kind != "entity":
            return made
        made = dataclasses.replace(made, when=side)
        self.naming(side)
        return self.note(made, _Form(state=found[0].name, when=side or "before"))

    def naming(self, side: str | None) -> None:
        """Note, for each definition whose call a line reads, the side of a record that a value of the line names by its identity alone."""
        for sides in self.sides:
            sides.add(side or "before")

    def never(self, form: _Form, name: str, file: str, line: int) -> bool:
        """Whether no snapshot gives a field of a value that an expression builds a value: each constructor or `with` that may give the value states the field `absent`, or leaves it to a base that gives it none, with no patch that has it and no default."""
        if form.missing:
            return True
        made = form.made
        if isinstance(made, list):
            forms = [self.form(one) for one in made]
            return all(
                under is not None and self.never(under, name, file, line)
                for under in forms
            )
        if isinstance(made, t.Field) and not made.view:
            # A structure that a field holds gives its own fields, a field group that a field holds too.
            return False
        if isinstance(made, t.Field):
            under = self.form(made.of)
            return under is not None and self.never(under, name, file, line)
        if not isinstance(made, (t.Build, t.With)):
            return False
        info = self.s.fields(made.sort, file, line).get(name)
        if info is None:
            return False
        if info.decl.default is not None:
            # A default gives the field a value, unless no snapshot gives the default one.
            shape = self.shapes.get(t.named(made.sort))
            stored = [f for f in shape.fields if f.name == name] if shape else []
            default = stored[0].default if stored else None
            under = None if default is None else self.form(default)
            if under is None or not under.missing:
                return False
        groups = dict(made.groups)
        for given, value in reversed(made.named):
            if given == name:
                if value is None:
                    return True
                under = self.form(value)
                return under is not None and under.missing
            if name in groups.get(given, ()):
                under = None if value is None else self.form(value)
                return under is not None and self.never(under, name, file, line)
        for patch in made.patches:
            if name in self.s.fields(t.sort_of(patch), file, line):
                return False
        if isinstance(made, t.With):
            under = self.form(made.base)
            return under is not None and self.never(under, name, file, line)
        return True

    def valued(self, form: _Form, name: str, file: str, line: int) -> None:
        """A required field without a default has a value in a value that an expression builds: a constructor or `with` names the field or the field group that has it, takes it from a complete patch, or has a base that has it."""
        made = form.made
        if isinstance(made, list):
            for one in made:
                under = self.form(one)
                if under is not None:
                    self.valued(under, name, file, line)
        elif isinstance(made, t.Field) and made.sort.kind == "group":
            under = self.form(made.of)
            if under is None:
                return
            if made.view:
                self.valued(under, name, file, line)
            else:
                # A field that holds a field group, as a field of a struct may: the value that it gives the field has the member.
                self.group_valued(under, made.name, name, file, line)
        elif isinstance(made, t.Field):
            # A structure that a field of a built value holds: each value that a line gives the field has the field.
            for value in self.reads.holding(made.of, made.name):
                if value is not None and not isinstance(value, t.Refused):
                    under = self.form(value)
                    if under is not None:
                        self.valued(under, name, file, line)
        elif isinstance(made, (t.Build, t.With)):
            groups = dict(made.groups)
            for given, value in reversed(made.named):
                if given == name:
                    return
                if name in groups.get(given, ()):
                    under = None if value is None else self.form(value)
                    if under is not None:
                        self.valued(under, name, file, line)
                    return
            for patch in reversed(made.patches):
                sort = t.sort_of(patch)
                if name in self.s.fields(sort, file, line) and not sort.partial:
                    return
            if isinstance(made, t.With):
                under = self.form(made.base)
                if under is not None:
                    self.valued(under, name, file, line)
                return
            if made.sort.kind == "input" and not made.sort.partial:
                # A complete input without a value of a field that it requires is missing (§4.9).
                return
            self.fail(
                line,
                f"{made.sort.name}(...) gives the required field {name} no value",
                file,
            )

    def group_valued(
        self, form: _Form, field: str, name: str, file: str, line: int
    ) -> None:
        """A required member of a field group that a field holds has a value where a constructor or `with` names the field: the value that it gives the field has the member. A complete patch with the field gives the whole group, and so does a base that has the member."""
        made = form.made
        if isinstance(made, list):
            for one in made:
                under = self.form(one)
                if under is not None:
                    self.group_valued(under, field, name, file, line)
        elif isinstance(made, t.Field) and made.view:
            # A field group that a value declares: the value has the field.
            under = self.form(made.of)
            if under is not None:
                self.group_valued(under, field, name, file, line)
        elif isinstance(made, t.Field):
            # A structure that a field of a built value holds: each value that a line gives the field has the field.
            for value in self.reads.holding(made.of, made.name):
                if value is not None and not isinstance(value, t.Refused):
                    under = self.form(value)
                    if under is not None:
                        self.group_valued(under, field, name, file, line)
        elif isinstance(made, (t.Build, t.With)):
            groups = dict(made.groups)
            for given, value in reversed(made.named):
                if given == field:
                    under = None if value is None else self.form(value)
                    if under is not None:
                        self.valued(under, name, file, line)
                    return
                if field in groups.get(given, ()):
                    # A field group that the value declares gives the field.
                    under = None if value is None else self.form(value)
                    if under is not None:
                        self.group_valued(under, field, name, file, line)
                    return
            for patch in reversed(made.patches):
                sort = t.sort_of(patch)
                if field not in self.s.fields(sort, file, line):
                    continue
                # A patch that a line builds gives the field as its line gives it.
                under = self.form(patch)
                if under is not None:
                    self.group_valued(under, field, name, file, line)
                if not sort.partial:
                    return
            if isinstance(made, t.With):
                under = self.form(made.base)
                if under is not None:
                    self.group_valued(under, field, name, file, line)

    def construct(self, name: str, args, kwargs, scope: _Scope, line: int) -> t.Build:
        """`T(patch, ..., field: value, ...)`."""
        sort = self.s.sort(m.TypeRef(name, line, file=scope.file))
        patches = tuple(self.value(a, scope) for a in args)
        if sort.kind == "input":
            kwargs = self.copied(sort, args, patches, kwargs, scope, line)
        fields, groups, builds = self.named(sort, kwargs, patches, scope, line)
        made = t.Build(patches, fields, groups, _maybe(sort, *patches), line)
        self.reads.givens[id(made)] = (made, builds)
        # A value that a constructor builds stands where its line stands: on the state after an event in an invariant that is read on that state.
        return self.note(made, _Form(when=scope.when, made=made))

    def copied(self, sort: Sort, args, patches, kwargs, scope: _Scope, line: int):
        """The fields that `T(x, ...)` names, with each field of T that a record x gives as the line `T(f: x.f)` names it: the line reads each such field where it stands. x stays a patch of the value, so the input is missing where x is."""
        named = {name for name, _ in kwargs}
        fields = self.s.fields(sort, scope.file, line)
        copied = []
        for arg, patch in zip(args, patches):
            source = t.sort_of(patch)
            if source.kind == "input":
                continue
            given = self.s.fields(source, scope.file, line)
            for name in fields:
                if name in given and name not in named:
                    copied.append((name, m.field_of(arg, name, line)))
        return (*copied, *kwargs)

    def changed_fields(
        self, patch: t.Value, record: t.Value, scope: _Scope, line: int
    ) -> None:
        """What the lowering refuses of the fields that `changed(p, r)` compares: each field of the input of `p`, of `p` and of `r`, as `same` reads the fields of two structures that `==` compares."""
        file = scope.file
        for name, info in self.s.fields(t.sort_of(patch), file, line).items():
            if info.sort.kind in ("input", "struct", "group"):
                x, y = (self.field(v, name, scope, line, True) for v in (patch, record))
                self.same(x, y, scope, line)
                continue
            for v in (patch, record):
                if info.sort.kind in COLLECTIONS:
                    self.field_items(v, name, scope, line)
                else:
                    self.field(v, name, scope, line, True)

    def named(
        self, sort: Sort, given, patches: tuple[t.Value, ...], scope: _Scope, line: int
    ):
        """The fields that a constructor or `with` names, those of them that give a field group, each with the fields of the group, and what builds the value of each field once more: the lowering writes the value of a field where a line reads the field, so the tree keeps a value that is built here, and a line that reads the field builds it again where it stands (`_Reads.given`)."""
        self.shape(sort, scope.file, line)
        for patch in patches:
            self.shape(t.sort_of(patch), scope.file, line)
        fields = self.s.fields(sort, scope.file, line)
        found: list[tuple[str, t.Value | None]] = []
        groups: list[tuple[str, tuple[str, ...]]] = []
        builds: dict[str, Callable[[], t.Value]] = {}

        def give(name: str, e, info: FieldInfo | None, group: Sort | None) -> None:
            if isinstance(e, m.Absent):
                found.append((name, None))
                builds.pop(name, None)
                return
            if _empty_set(e):
                found.append((name, t.Listed((), Sort("set"), line)))
                builds.pop(name, None)
                return
            if info is not None:
                build = partial(self.given, e, info, scope)
            elif group is not None:
                build = partial(self.given_group, e, name, group, scope, line)
            else:
                build = partial(self.value, e, scope)
            found.append((name, self.later(build)))
            builds[name] = build

        for name, e in given:
            info = fields.get(name)
            group = self.s.group(sort, name)
            if group is not None and sort.kind == "input":
                # An input's group stands for its fields one by one (§4.9): `size: v` gives each field of the group that the input holds `v.w`, and `size: absent` gives each `absent`, so the tree holds the fields alone.
                for member in self.s.fields(group, scope.file, line):
                    if member in fields:
                        each = (
                            e
                            if isinstance(e, m.Absent)
                            else application.group_member(e, member)
                        )
                        give(member, each, fields[member], None)
                continue
            give(name, e, info, group)
            if group is not None:
                members = tuple(self.s.fields(group, scope.file, line))
                groups.append((name, members))
        return tuple(found), tuple(groups), builds

    def reading(self, node: t.Value, name: str, line: int) -> None:
        """A field of a value is read at a line."""
        outer, self.reader = self.reader, line
        try:
            self.reads.inside(node, name)
        finally:
            self.reader = outer

    def given(self, e: m.Expr, info: FieldInfo, scope: _Scope) -> t.Value:
        """What a constructor or `with` gives a field: a value of the field's sort, or the list or the set that the field takes, read through its items."""
        line = self.reader or getattr(e, "line", info.decl.line)
        if info.sort.kind in COLLECTIONS:
            found = self.items(e, scope, line)
            self.values(found, f"giving {info.name}", scope, line)
            return found
        v = self.value(e, scope)
        form = self.form(v)
        if info.sort.kind not in PARTS and form is not None and form.structure:
            # A field that refers to a record holds the identity of a record of its state.
            message = f"a record that a line builds as the value of {info.name}"
            self.fail(line, f"{message} does not lower yet")
        return self.fitted(v, info.sort, line)

    def given_group(
        self, e: m.Expr, name: str, group: Sort, scope: _Scope, line: int
    ) -> t.Value:
        """What a constructor or `with` gives a field group."""
        v = self.value(e, scope)
        form = self.form(v)
        at = getattr(e, "line", line)
        if form is None or form.part:
            if _of_patch(v):
                # A patch holds a group that may leave out a field that the group requires.
                message = f"giving {name} a field group of a patch does not lower yet"
                self.fail(at, message, scope.file)
            # A field group that a list or a set holds, or that an argument of a definition gives, gives the group each of its fields, read as a field of the item or of the argument is read: a field that refers to a record names it on the side of the item, or on the side that the line that reads the definition gives.
            fields = self.s.fields(group, scope.file, at)
            read = tuple((each, _field_of(e, each, at)) for each in fields)
            return self.value(m.Call(group.name, (), at, read), scope)
        if not form.structure:
            self.fail(at, f"{name} takes a {group.name} value")
        return v

    def defaulted(self, info: FieldInfo, default: m.Expr, when: str) -> t.Value:
        if info.sort.kind in COLLECTIONS:
            return self.given(default, info, _Scope(info.file, when=when))
        v = self.value(default, _Scope(info.file, when=when))
        form = self.form(v)
        line = info.decl.line
        if form is not None and form.structure and info.sort.kind not in PARTS:
            # A field that refers to a record holds the identity of a record of its state.
            message = (
                f"a record that the default of {info.name} builds does not lower yet"
            )
            self.fail(line, message, info.file)
        return self.fitted(v, info.sort, line)

    def read_host(
        self, name: str, host: m.DescribedHost, file: str, line: int
    ) -> t.Reading:
        """A read of a host value by a name of a file. A snapshot knows the value by its declared name, also where a line reads it through the name of its description. The lowering refuses a second host value of a name where it writes the read, so a read that a line makes where it stands is counted here."""
        decl = self.s.c.lookup(name, file)
        assert decl is not None
        self.declared[host.name, decl.file] = host
        known = t.Reading(host.name, decl.file, file)
        if not self.unread:
            self.reads.host(known, line)
        return known

    def host_value(
        self, name: str, host: m.DescribedHost, args, kwargs, scope: _Scope, line: int
    ) -> t.Host:
        """A read of a host value."""
        if self.s.holds_records(host):
            self.fail(line, f"the set {name} reads through its records", scope.file)
        struct = self.s.host_struct(host)
        if struct is not None:
            stops = self.s.unheld(host, scope.file)
            if stops is not None:
                raise CompileError(scope.file, line, f"{self.label}: {stops}")
        sort = self.s.sort(host.type)
        if sort.kind == "list" and not self.s.host_values(host):
            self.fail(
                line, f"the list that {name} gives does not lower yet", scope.file
            )
        known = self.read_host(name, host, scope.file, line)
        values, params = self.host_call(name, host, args, kwargs, scope, line)
        listed = None
        if self.s.given_apart(host, scope.file):
            listed = "given"
        elif self.s.has_open_domain(host, scope.file):
            listed = "rows"
        where = host.type.file or scope.file
        if struct is not None:
            self.shape(struct, where, host.line)
        rules = self.again_ruled(struct or sort, where, host.line)
        return t.Host(known, values, params, listed, struct or sort, line, rules)

    def host_call(
        self, name: str, host: m.DescribedHost, args, kwargs, scope: _Scope, line: int
    ) -> tuple[tuple[t.Value, ...], tuple[Sort, ...]]:
        """The arguments of a host function in the order of its parameters, and the sort of each parameter."""
        given = _placed(args, kwargs, host.params or ())
        values = tuple(
            # A list or a set is read through its items, as an argument of a definition is.
            self.items(g, scope, line)
            if self.s.sort(ref).kind in COLLECTIONS
            else self.value(g, scope)
            for g, (_, ref) in zip(given, host.params or ())
        )
        for v, (_, ref) in zip(values, host.params or ()):
            form = self.form(v)
            if form is None:
                continue
            if form.structure and self.s.sort(ref).kind == "entity":
                # The table of a host function has a row for a record of the state, and not for one that a line builds.
                self.fail(
                    line,
                    f"a structure as an argument of {name} does not lower yet",
                    scope.file,
                )
            # The table of a host function has a row for a record before the event only.
            if form.state is not None and form.when == "after":
                self.fail(
                    line,
                    f"a record after the event as an argument of {name} does not lower yet",
                    scope.file,
                )
            if form.when == MIXED:
                self.fail(
                    line,
                    f"a choice between records of two sources as an argument of {name} does not lower yet",
                    scope.file,
                )
            if form.state is not None and form.when != "before":
                self.fail(
                    line,
                    f"a record of a host value as an argument of {name} does not lower yet",
                    scope.file,
                )
        columns = self.s.host_arguments(host, scope.file)
        fitted = []
        params = tuple(self.s.sort(ref) for _, ref in host.params or ())
        for v, column, (_, ref), param in zip(
            values, columns, host.params or (), params
        ):
            if param.kind in COLLECTIONS:
                assert param.item is not None
                part = param.item
            else:
                part = param
            if part.kind in ("struct", "input", "group"):
                # The evaluator writes a structure as the text of its fields, by the fields of the parameter.
                self.shape(part, ref.file or scope.file, line)
            if isinstance(v, t.Field) and v.view:
                kept = self.s.fields(t.sort_of(v.of), scope.file, line)
                members = self.s.fields(t.sort_of(v), scope.file, line)
                if any(member not in kept for member in members):
                    # The row of the function holds every field of the group, and the input leaves some out (§4.9).
                    self.fail(
                        line,
                        f"a field group that its input keeps in part as an argument of {name} does not lower yet",
                        scope.file,
                    )
            if column == "number":
                self.whole_number(v, scope.file, line)
                if self.s.sort(ref).kind == "int":
                    v = self.fitted(v, INT, line)
            elif self.s.sort(ref).kind == "text":
                v = self.fitted(v, self.s.sort(ref), line)
            fitted.append(v)
        return tuple(fitted), params

    def host_records(
        self, name: str, host: m.DescribedHost, args, kwargs, scope: _Scope, line: int
    ) -> t.HostRecords:
        """The records that a call of a host function holds."""
        known = self.read_host(name, host, scope.file, line)
        values, params = self.host_call(name, host, args, kwargs, scope, line)
        state = self.s.record_state(host, scope.file)
        self.whole_records(state, f"{name} gives", scope.file, line)
        sort = Sort("set", item=self.s.record_sort(state))
        listed = self.s.has_open_domain(host, scope.file)
        optional = self.s.sort(host.type).optional
        made = t.HostRecords(
            known, values, params, listed, self.state(state), sort, line, optional
        )
        return self.held(made, state, host, scope.file)

    def fixed_argument(self, e: m.Expr, scope: _Scope) -> bool | None:
        """Whether an argument is a literal, a required parameter of the event, or a name that stands for one of these. None for a parameter of a definition, in the one tree of the definition that the evaluator reads: a line that reads the definition has its argument in the place of the parameter."""
        match e:
            case m.Str() | m.Int() | m.Dec() | m.Bool():
                return True
            case m.Neg(expr=m.Int() | m.Dec()):
                return True
            case m.Path(names=(name,)):
                bound = scope.names.get(name)
                if isinstance(bound, _Later):
                    return self.fixed_argument(bound.expr, bound.scope)
                if bound is not None:
                    return None if name in scope.passed else False
                if scope.event and name in self.bindings:
                    return self.fixed_argument(self.bindings[name].expr, self.scope)
                if scope.event and name in self.params:
                    return not self.s.sort(self.params[name]).optional
                found = self.define(name, scope)
                if found is not None and not found[0].params:
                    return self.fixed_argument(found[0].expr, _Scope(found[1]))
        return False

    def total(
        self, inner: m.Expr, var: str, collection: m.Expr, scope: _Scope, line: int
    ) -> t.Sum:
        """`sum(expr for var in collection)`."""
        items = self.items(collection, scope, line)
        if _item(items) == NOTHING:
            # `[]` and `{}`, and what a line builds of them alone, hold no item whose sort a line could read.
            return t.Sum(var, items, t.Constant(0, INT, line), INT, line)
        v = self.value(inner, scope.with_name(var, _item(items), self.each(items)))
        if t.sort_of(v).kind not in NUMERIC:
            self.fail(line, "a sum takes numbers", scope.file)
        return t.Sum(var, items, v, _maybe(DECIMAL, items, v), line)

    # Collections

    def items(self, e: m.Expr, scope: _Scope, line: int) -> t.Value:
        """A collection, read item by item: by `in`, `some`, `all`, `count`, `sum`, and a filter. A set gives each distinct item, and a list each position. `xs ?? []` reads the items of xs, since a missing collection holds none."""
        e = self.plain(e, scope)
        match e:
            case m.Coalesce(left=m.Absent(), right=b, line=at):
                # `absent ?? b` is b, and `a ?? absent` is a.
                return self.items(b, scope, at)
            case m.Coalesce(left=a, right=m.Absent(), line=at):
                return self.items(a, scope, at)
            case m.Coalesce(left=inner, right=m.ListLit(items=()) | m.SetLit(items=())):
                found = self.items(inner, scope, line)
                return t.Coalesce(found, None, _maybe(t.sort_of(found)), line)
            case m.Coalesce(left=a, right=b, line=at):
                left, right = self.items(a, scope, at), self.items(b, scope, at)
                sort = self.of_values(e, [left, right], scope, at)
                made = t.Coalesce(left, right, _maybe(sort, right), at)
                return self.gathered(made, [left, right], scope, at)
            case m.If(condition=c, then=a, otherwise=b, line=at):
                condition = self.condition(c, scope)
                # As for a value: a branch under a condition that never holds is not read.
                dead = isinstance(a, m.Absent) or _never(condition)
                then = None if dead else self.items(a, scope, at)
                absent = isinstance(b, m.Absent)
                otherwise = None if absent else self.items(b, scope, at)
                sort = self.of_values(e, [then, otherwise], scope, at)
                missing = sort.optional or isinstance(a, m.Absent) or absent
                made = t.If(condition, then, otherwise, _maybe(sort, missing), at)
                return self.gathered(made, [then, otherwise], scope, at)
            case m.Arith(op="+", left=a, right=b, line=at):
                left, right = self.items(a, scope, at), self.items(b, scope, at)
                sort = self.of_values(e, [left, right], scope, at)
                made = t.Joined(left, right, _maybe(sort, left, right), at)
                return self.gathered(made, [left, right], scope, at)
            case m.ListLit():
                return self.listed(e, None, scope, line)
            case m.SetLit(items=literals) if literals:
                # A set of values that a `let` names or that a call gives a parameter: the distinct items that it writes.
                found = self.listed(e, None, scope, line)
                return t.Distinct(found, Sort("set", item=found.sort.item), line)
            case m.Call(name=name, args=args, kwargs=kwargs) if (
                found := self.define(name, scope)
            ) is not None:
                return self.call(found, args, kwargs, scope, line, "items")
            case m.Path(names=(name,)) if isinstance(scope.names.get(name), _Later):
                bound = scope.names[name]
                assert isinstance(bound, _Later)
                return self.items(bound.expr, bound.scope, line)
            case m.Path(names=(name,)) if (
                scope.event and name not in scope.names and name in self.bindings
            ):
                return self.let(name, line, "items")
            case m.Path(names=(name,)) if (
                scope.event
                and name not in scope.names
                and name not in self.bindings
                and name in self.params
            ):
                sort = self.s.sort(self.params[name])
                if sort.kind not in COLLECTIONS or sort.item is None:
                    self.fail(line, f"the parameter {name} is not a list", scope.file)
                self.no_records(sort.item, scope, line)
                return t.Param(name, sort, line)
            case m.Path(names=(name,)) if (
                self.posting
                and scope.event
                and name not in scope.names
                and name not in self.bindings
                and name not in self.params
                and name in self.chosen
            ):
                sort = self.s.sort(self.chosen[name])
                held = self.s.response_state(self.chosen[name], self.file)
                if held is not None and sort.kind == "set":
                    return self.chosen_records(name, held, line)
                if sort.kind != "list" or sort.item is None:
                    self.fail(
                        line, f"the response field {name} is not a list", scope.file
                    )
                made = t.ChosenItems(name, sort, line)
                return self.note(made, _Form(item=_Form(row=True)))
            case m.Path(names=(name,)) if (
                name not in scope.names
                and not (scope.event and (name in self.params or name in self.chosen))
                and (found := self.define(name, scope)) is not None
                and not found[0].params
            ):
                return self.call(found, (), (), scope, line, "items")
            case m.Path(names=(name,)) if (
                isinstance(bound := scope.names.get(name), Sort)
                and bound.kind in COLLECTIONS
                and name not in scope.passed
            ):
                # Such a name stands for an item of a list or a set, which holds its own items in its one text.
                assert bound.item is not None
                self.no_records(bound.item, scope, line)
                item = bound.item
                held = scope.forms.get(name)
                side = None if held is None else held.side
                if item.kind in PARTS:
                    each = _Form(part=True, side=side)
                elif item.kind in COLLECTIONS and side is not None:
                    each = _Form(side=side)
                else:
                    each = PLAIN
                return self.note(t.Local(name, bound, line), _Form(item=each))
            case m.Path(names=(_,) | ("before" | "after", _)):
                pass
            case m.Path(names=(*base, name), line=at):
                record = self.value(m.Path(tuple(base), at), scope)
                return self.field_items(record, name, scope, line)
            case m.Select(base=base, names=(name,)):
                return self.field_items(self.value(base, scope), name, scope, line)
            case m.Select(base=base, names=(*inner, name), line=at):
                record = self.value(m.Select(base, tuple(inner), at), scope)
                return self.field_items(record, name, scope, line)
        return self.collection(e, scope, line)

    def collection(self, e: m.Expr, scope: _Scope, line: int) -> t.Value:
        """A collection that is read as a set of records. `xs ?? {}` is the records of xs, since a missing set holds none, as in `items`."""
        e = self.plain(e, scope)
        match e:
            case (
                m.Coalesce(left=m.Absent(), right=other)
                | m.Coalesce(left=other, right=m.Absent())
            ):
                # `absent ?? b` is b and `a ?? absent` is a.
                return self.collection(other, scope, line)
            case m.Coalesce(left=inner, right=m.SetLit(items=())):
                found = self.collection(inner, scope, line)
                return t.Coalesce(found, None, _maybe(t.sort_of(found)), line)
            case m.Path(names=(("before" | "after") as when, state)) if (
                state in self.s.states
            ):
                if when == "after" and not self.transition:
                    self.fail(line, "only a transition program reads after", scope.file)
                return self.records(self.s.states[state], when, line)
            case m.SetLit(items=()):
                return t.Listed((), Sort("set", item=NOTHING), line)
            case m.Path(names=(name,), line=line):
                bound = scope.names.get(name)
                if isinstance(bound, _Later):
                    return self.collection(bound.expr, bound.scope, line)
                if isinstance(bound, Sort):
                    # A parameter of a definition stands for the collection that a line passes. Any other name stands for one value.
                    if bound.kind in COLLECTIONS and name in scope.passed:
                        return self.note(
                            t.Local(name, bound, line), scope.forms.get(name)
                        )
                    if bound.kind in COLLECTIONS:
                        # Such a name stands for an item of a list or a set, which Vard holds as one value.
                        message = f"reading the items of {name}, an item of a list or a set, does not lower yet"
                        self.fail(line, message, scope.file)
                    self.fail(line, f"counting {name} does not lower yet", scope.file)
                if scope.event and name in self.bindings:
                    return self.let(name, line, "collection")
                if scope.event and name in self.chosen:
                    held = self.s.response_state(self.chosen[name], self.file)
                    whole = self.s.sort(self.chosen[name]).kind == "set"
                    if not self.posting:
                        self.fail(line, f"the host chooses {name} after admission")
                    if held is not None and whole:
                        return self.chosen_records(name, held, line)
                if scope.event and name in self.params:
                    self.fail(line, f"counting the parameter {name} does not lower yet")
                found = self.define(name, scope)
                if found is not None and not found[0].params:
                    return self.call(found, (), (), scope, line, "collection")
                host = self.s.host(name, scope.file)
                if (
                    host is not None
                    and host.params is None
                    and self.s.holds_records(host)
                ):
                    known = self.read_host(name, host, scope.file, line)
                    state = self.s.record_state(host, scope.file)
                    self.whole_records(state, f"{name} gives", scope.file, line)
                    made = self.records(state, host_relation(known.name), line, known)
                    if self.s.sort(host.type).optional:
                        made = dataclasses.replace(made, optional=True)
                    return self.held(made, state, host, scope.file)
                if (
                    host is not None
                    and host.params is None
                    and self.s.host_values(host)
                ):
                    return self.host_value(name, host, (), (), scope, line)
                if self.names_state(name, scope):
                    return self.records(self.s.states[name], scope.when, line)
            case m.SetFilter(var=var, collection=inner, where=where, line=line):
                found = self.items(inner, scope, line)
                within = scope.with_name(var, _item(found), self.each(found))
                condition = (
                    t.Constant(False, t.BOOL, line)
                    if _item(found) == NOTHING
                    else self.condition(where, within)
                )
                return t.Filter(var, found, condition, t.sort_of(found), line)
            case m.Call(name=name, args=args, kwargs=kwargs) if (
                found := self.define(name, scope)
            ) is not None:
                return self.call(found, args, kwargs, scope, line, "collection")
            case m.Call(name=name, args=args, kwargs=kwargs) if (
                name not in scope.names
                and (host := self.s.host(name, scope.file)) is not None
                and host.params is not None
                and self.s.holds_records(host)
            ):
                return self.host_records(name, host, args, kwargs, scope, line)
            case m.Call(name=name, args=args, kwargs=kwargs) if (
                name not in scope.names
                and (host := self.s.host(name, scope.file)) is not None
                and host.params is not None
                and self.s.host_values(host)
            ):
                return self.host_value(name, host, args, kwargs, scope, line)
            case m.Call(name="set", args=(inner,), kwargs=()) if (
                "set" not in scope.names
            ):
                found = self.items(inner, scope, line)
                self.values(found, "`set` of", scope, line)
                sort = dataclasses.replace(_maybe(t.sort_of(found)), kind="set")
                return t.Distinct(found, sort, line)
        match e:
            case m.Arith(op="+") | m.If() | m.Coalesce() | m.SetLit():
                # `+`, `if`, `??`, and a set that a line writes out give their records as a line reads their items.
                found = self.items(e, scope, line)
                if _item(found).kind in ("entity", NOTHING.kind):
                    return found
            case m.Call(name=name) | m.Path(names=(name,)) if (
                name not in scope.names
                and (host := self.s.host(name, scope.file)) is not None
                and self.s.sort(host.type).kind == "list"
            ):
                # A list of records that the host gives, as a read of the value says.
                message = f"the list that {name} gives does not lower yet"
                self.fail(line, message, scope.file)
        self.fail(
            line, f"{_words(e)} as a set of records does not lower yet", scope.file
        )

    def chosen_records(self, name: str, held: StateInfo, line: int) -> t.Value:
        """The records of a field of the response that holds a set of records."""
        sort = Sort("set", item=self.s.record_sort(held))
        made = t.ChosenRecords(name, self.state(held), sort, line)
        item = _Form(state=held.name, when=response_relation(name), copy=True)
        return self.note(made, _Form(item=item))

    def records(
        self, state: StateInfo, when: str, line: int, host: t.Reading | None = None
    ) -> t.Records:
        sort = Sort("set", item=self.s.record_sort(state))
        return t.Records(self.state(state), when, sort, line, host)

    def listed(
        self, e: m.ListLit | m.SetLit, kind: str | None, scope: _Scope, line: int
    ) -> t.Listed:
        """A list of literals. Its items are numbers where the value that it is compared with is a number, or where no such value is there and every literal is a number."""
        literals = e.items
        signed = [i.expr if isinstance(i, m.Neg) else i for i in literals]
        if not all(isinstance(i, (m.Int, m.Dec, m.Str, m.Bool)) for i in signed):
            return self.written(e, scope, line)
        whole = bool(signed) and all(isinstance(i, (m.Int, m.Dec)) for i in signed)
        number = kind in NUMERIC if kind is not None else whole
        found = []
        for item, written in zip(literals, signed, strict=True):
            sign = -1 if isinstance(item, m.Neg) else 1
            match written:
                case m.Str(line=at) if sign == 1:
                    found.append(self.text(written, at))
                case m.Bool(value=truth, line=at) if sign == 1:
                    found.append(t.Constant(truth, t.BOOL, at))
                case m.Int(value=n, line=at) if number:
                    found.append(t.Constant(sign * n, INT, at))
                case m.Dec(text=text, line=at) if number:
                    found.append(t.Constant(sign * parse(text), DECIMAL, at))
                case _:
                    self.fail(line, "only a list of literals lowers yet", scope.file)
        decimal = any(isinstance(i, m.Dec) for i in signed)
        item_sort = (DECIMAL if decimal else INT) if number else Sort("text")
        if not found and kind is None:
            item_sort = NOTHING
        if found and not number:
            # The check gives the items of one list one type.
            item_sort = found[0].sort
        return t.Listed(tuple(found), Sort("list", item=item_sort), line)

    def written(self, e: m.ListLit | m.SetLit, scope: _Scope, line: int) -> t.Listed:
        """A list or a set that a line writes out with an item that it computes: each item is a value. An item that is a struct, an input, a field group, a list, or a set is the one text that a relation holds such an item in, as a snapshot gives an item of a list field, so a line reads it as it reads any such item. A record stands where the value that names it holds it (`records_of`)."""
        declared = self.typed_sort(e)
        if (
            declared is not None
            and declared.item is not None
            and declared.item.kind in COLLECTIONS
        ):
            return self.written_lists(e, declared.item, scope, line)
        values = [self.value(item, scope) for item in e.items]
        if any(t.sort_of(v).kind in PARTS for v in values):
            sort = t.sort_of(values[0])
            self.itemized(sort, scope, line)
            # The evaluator reads the fields of each in the order that the type declares them.
            self.shape(sort, scope.file, line)
            items = tuple(t.AsItem(v, t.sort_of(v), line) for v in values)
            return t.Listed(items, Sort("list", item=_maybe(sort, False)), line)
        if t.sort_of(values[0]).kind == "entity":
            sort = _maybe(t.sort_of(values[0]), False)
            self.compared_records(values, scope, line)
            forms = [self.anchored(v) for v in values]
            made = t.Listed(tuple(values), Sort("list", item=sort), line)
            return self.note(made, self.records_of(forms, scope, line))
        sort, _ = self.one_of(list(values), scope, line)
        item = dataclasses.replace(sort, optional=False)
        return t.Listed(tuple(values), Sort("list", item=item), line)

    def itemized(self, sort: Sort, scope: _Scope, line: int) -> None:
        """A structure, a list, or a set that a line writes out as an item: one that holds itself, an enum that holds itself, or a reference without the one state that holds its record, in it or in its fields or items, does not lower, as for an item of a stored list (§13)."""
        try:
            self.s.carried(
                sort, "a list whose items hold", scope.file, line, frozenset()
            )
        except CompileError as refused:
            self.fail(line, refused.message, scope.file)

    def written_lists(
        self, e: m.ListLit | m.SetLit, item: Sort, scope: _Scope, line: int
    ) -> t.Listed:
        """A list or a set that a line writes out whose items are lists or sets of the sort `item`."""
        if _holds_records(item):
            # An item holds its records by their identities alone, so it could not tell two records of one identity apart (§5.1).
            message = "a list or a set of records as an item of a list or a set that a line writes out does not lower yet"
            self.fail(line, message, scope.file)
        return self.written_collections(e, scope, line)

    def written_collections(
        self, e: m.ListLit | m.SetLit, scope: _Scope, line: int
    ) -> t.Listed:
        """A list or a set that a line writes out whose items are lists or sets: each item is the one text of its items. The items of the lists or the sets that are numbers not all of them `int` are decimals, as `+` reads them."""
        found = [self.items(item, scope, line) for item in e.items]
        sort = self.of_values(e, list(found), scope, line)
        item = dataclasses.replace(sort, optional=False)
        self.itemized(item, scope, line)
        items = tuple(t.AsItem(v, item, line) for v in found)
        return t.Listed(items, Sort("list", item=item), line)

    def of_values(
        self, e: m.Expr, found: list[t.Value | None], scope: _Scope, line: int
    ) -> Sort:
        """The sort of a list or a set that `+`, `if`, or `??` gives of lists or of sets of values, which the check has seen to be all of them lists or all of them sets. Their items are numbers that are not all of them `int` as decimals, and else of one sort."""
        every = [v for v in found if v is not None]
        if not every:
            return self.never_there(e, scope, line)
        sorts = [t.sort_of(v) for v in every]
        # A list or a set that a line writes out without an item takes the sort of the other one.
        full = [v for v in every if _item(v) != NOTHING]
        items = [_item(v) for v in full or every[:1]]
        if any(i.kind == "entity" for i in items):
            # The check gives the records of every side one entity.
            item = dataclasses.replace(items[0], optional=False)
            return Sort(sorts[0].kind, any(s.optional for s in sorts), item=item)
        for v in every:
            self.values(v, f"{_words(e)} on", scope, line)
        item = _chosen(items)
        if all(i.kind in NUMERIC for i in items) and any(
            i.kind != "int" for i in items
        ):
            item = DECIMAL
        return Sort(sorts[0].kind, any(s.optional for s in sorts), item=item)

    def gathered(
        self, made: t.Value, found: list[t.Value | None], scope: _Scope, line: int
    ) -> t.Value:
        """What `+`, `if`, or `??` gives of lists or sets: of records, each record stands where its side holds it, as in a choice between two records (`one_of`)."""
        if _item(made).kind != "entity":
            return made
        # A side that holds no record, as `{}` or `absent`, gives no record a place.
        sides = [v for v in found if v is not None and _item(v).kind == "entity"]
        self.compared_records(sides, scope, line)
        forms = [self.each(v) for v in sides]
        return self.note(made, self.records_of(forms, scope, line))

    def compared_records(self, values: list[t.Value], scope: _Scope, line: int) -> None:
        """What the lowering refuses of the records of a list or a set that a line writes out or joins, where two of one identity meet: the evaluator compares them as `==` does, by every field where the response holds one of them (§5.1)."""
        if not values:
            return
        sort = _maybe(
            _item(values[0])
            if t.sort_of(values[0]).kind in COLLECTIONS
            else t.sort_of(values[0]),
            False,
        )
        self.shape(sort, scope.file, line)
        for v in values:
            if t.sort_of(v).kind in COLLECTIONS:
                form = self.each(v)
                one = t.Local(EACH, sort, line)
            else:
                form, one = self.anchored(v), v
            if form is not None and form.copy:
                self.same(one, one, scope, line)

    def records_of(
        self, forms: list[_Form | None], scope: _Scope, line: int
    ) -> _Form | None:
        """The form of a list or a set of records whose records have these forms: of one state and one relation where all of them stand there, and of two sources where they stand in two. A record that a line builds is held apart from a record that it reads, so such a list or set does not lower yet."""
        if any(form is None for form in forms):
            # An argument of a definition decides.
            return None
        known = [form for form in forms if form is not None]
        if any(form.structure for form in known):
            message = "a record that a line builds, in a list or a set of records that a line writes out or joins"
            self.fail(line, f"{message}, does not lower yet", scope.file)
        if not known:
            return None
        states = {form.state for form in known} - {None}
        if len(states) > 1:
            message = "records of two states in a list or a set that a line writes out or joins"
            self.fail(line, f"{message} do not lower yet", scope.file)
        sides = {_side(form) for form in known}
        when = sides.pop() if len(sides) == 1 else MIXED
        state = states.pop() if states else None
        copy = any(form.copy for form in known)
        return _Form(item=_Form(state=state, when=when, copy=copy))

    def no_records(self, item: Sort, scope: _Scope, line: int) -> None:
        if item.kind == "entity":
            self.fail(line, "a collection of records does not lower yet", scope.file)

    def rowed(self, form: _Form | None) -> bool:
        """Whether a value is an item of a list that the host chooses for the response, or one that `with`, `if`, or `??` builds on such an item, or that a field of a built value holds. The response holds the list or the set of such an item as no relation."""
        if form is None:
            return False
        made = form.made
        if isinstance(made, list):
            return any(self.rowed(self.form(v)) for v in made)
        if isinstance(made, t.With):
            return self.rowed(self.form(made.base))
        if isinstance(made, t.Field) and made.view:
            # A field group that a value declares stands where the value does.
            return self.rowed(self.form(made.of))
        if isinstance(made, t.Field) and made.sort.kind in PARTS:
            # A structure that a field of a built value holds is one of the values that give the field.
            given = self.reads.holding(made.of, made.name)
            return any(
                self.rowed(self.form(v))
                for v in given
                if v is not None and not isinstance(v, t.Refused)
            )
        return form.row

    def field_items(self, v: t.Value, name: str, scope: _Scope, line: int) -> t.Field:
        """The items of a list or set field of a stored record, of an argument, of a struct that a host value gives, of an item of a list or a set, or of a value that a line builds or chooses."""
        if t.sort_of(v).carrying:
            v = self.carried(v, name, scope.file, line)
        sort = t.sort_of(v)
        file = scope.file
        form = self.form(v)
        # The lowering reads the items from the relation of an argument, of a struct that a host value gives, or of a stored record, and from the text of an item.
        part = form is not None and form.part
        read = form is None or form.held or form.path is not None
        record = form is not None and sort.kind == "entity" and not form.structure
        built = (
            form is not None and (form.built or form.missing) and not self.rowed(form)
        )
        held = sort.kind in ("struct", "input", "entity", "group")
        if part or (held and (read or record or built)):
            named = form is None or form.state is not None or form.structure
            if sort.kind == "entity" and not named:
                # A record that names no state is a record of the one state that holds its entity.
                self.s.state_of(sort, file, line)
            info = self.s.fields(sort, file, line).get(name)
        else:
            self.fail(line, f"reading {name} of this value does not lower yet", file)
        if info is None or info.sort.kind not in COLLECTIONS:
            self.fail(line, f"{name} of {sort.name} does not lower as items", file)
        assert info.sort.item is not None
        self.no_records(info.sort.item, scope, line)
        return t.Field(v, name, _maybe(info.sort, v), line)

    # Conditions

    def presence(self, p: m.Expr, scope: _Scope, line: int) -> t.Value:
        """What `exists` or `missing` asks of. A parameter of a definition that is a list or a set stands for the collection that a line passes, and that collection is read through its items, here as by every other reader: what refuses it refuses the line that passes it."""
        match p:
            case m.Path(names=(name,)) if (bound := scope.names.get(name)) is not None:
                passed = isinstance(bound, _Later) or name in scope.passed
                sort = bound.sort if isinstance(bound, _Later) else bound
                if passed and sort.kind in COLLECTIONS:
                    return self.items(p, scope, line)
        if self.host_records_of(p, scope):
            # A set of records that the host gives is read through its records, which are missing where the host gives no set.
            return self.present_records(p, scope, line)
        above: m.Expr | None = None
        last = ""
        if isinstance(p, m.Path) and len(p.names) > 1 and p.names[0] in scope.names:
            # An item of a list or a set is a name that the line binds.
            above, last = m.Path(p.names[:-1], p.line), p.names[len(p.names) - 1]
        elif isinstance(p, m.Select) and p.names:
            # A field of a value that `if`, `??`, or a definition gives, as `(if c then l else k).xs`.
            *rest, last = p.names
            above = m.Select(p.base, tuple(rest), p.line) if rest else p.base
        if above is not None:
            holder = self.value(above, scope)
            sort = t.sort_of(holder)
            # A view of a field group of the item holds the item's own fields, so the item holds the field.
            item = holder
            while isinstance(item, t.Field) and item.view:
                item = item.of
            form = self.form(item)
            # A choice whose ways give items that hold every field holds the field wherever it is there (whole_item).
            if (
                form is not None
                and form.part
                and sort.kind in PARTS
                and self.whole_item(holder)
            ):
                info = self.s.fields(sort, scope.file, line).get(last)
                if info is not None and info.sort.kind in COLLECTIONS:
                    # An item that is no patch holds every field, and a list or a set field is never optional (§4.4): the field is there where the item is.
                    return item
        return self.value(p, scope)

    def whole_item(self, v: t.Value) -> bool:
        """Whether each way of `v` gives an item that holds every field, or nothing: an item that is no patch, a field group of such an item, or a field of it. A patch leaves out a field that it does not set, and the evaluator reads a list field of a structure that is no item, as an argument, a host value, or a value that `with` or a constructor builds, where the structure is: it finds an empty list of an argument missing, and a field that a constructor computes may fail."""
        match v:
            case t.If(then=a, otherwise=b):
                return all(way is None or self.whole_item(way) for way in (a, b))
            case t.Coalesce(left=a, right=b):
                return all(way is None or self.whole_item(way) for way in (a, b))
            case t.Call(written=written):
                return self.whole_item(written)
            case t.Field(of=of, view=True):
                return self.whole_item(of)
        form = self.form(v)
        # A field of a choice that gives a structure that is no item in one of its ways, as `(if c then Wrap(sub: l) else Wrap(sub: s)).sub`, is no item there.
        return (
            form is not None
            and form.part
            and not form.mixed
            and not t.sort_of(v).partial
        )

    def present_records(self, e: m.Expr, scope: _Scope, line: int) -> t.Value:
        """The records of a host value, or the `if` or the `??` of such reads, as `exists` and `missing` ask whether they are there (host_records_of). A `let` of the event and a definition stand for what they name, as the lowering writes it where the line reads them."""
        e = self.plain(e, scope)
        match e:
            case m.If(condition=c, then=a, otherwise=b, line=at):
                condition = self.condition(c, scope)
                # A branch under a condition that never holds is not read, as in `value`.
                dead = isinstance(a, m.Absent) or _never(condition)
                then = None if dead else self.present_records(a, scope, at)
                otherwise = (
                    None
                    if isinstance(b, m.Absent)
                    else self.present_records(b, scope, at)
                )
                found = then if then is not None else otherwise
                # With no branch to read, the value is always missing.
                sort = Sort("set", item=NOTHING) if found is None else t.sort_of(found)
                return t.If(condition, then, otherwise, _maybe(sort, True), at)
            case m.Coalesce(left=m.Absent(), right=b, line=at):
                # `absent ?? b` is b, and `a ?? absent` is a.
                return self.present_records(b, scope, at)
            case m.Coalesce(left=a, right=m.Absent(), line=at):
                return self.present_records(a, scope, at)
            case m.Coalesce(left=a, right=b, line=at):
                left = self.present_records(a, scope, at)
                right = self.present_records(b, scope, at)
                return t.Coalesce(left, right, t.sort_of(right), at)
            case m.Path(names=(name,), line=at) if (
                name not in scope.names and scope.event and name in self.bindings
            ):
                return self.present_records(self.bindings[name].expr, self.scope, at)
        found = self.named_definition(e, scope)
        if found is not None:
            (define, file), args, kwargs = found
            args = _placed(args, kwargs, define.params)
            params = [(name, self.s.sort(ref)) for name, ref in define.params]
            passed: dict[str, Sort | _Later] = {
                name: _Later(arg, scope, sort)
                for (name, sort), arg in zip(params, args)
            }
            inner = _Scope(file, passed, when=scope.when)
            return self.present_records(define.expr, inner, line)
        return self.collection(e, scope, line)

    def named_definition(
        self, e: m.Expr, scope: _Scope
    ) -> tuple[tuple[m.AppDefine, str], tuple, tuple] | None:
        """The definition that e reads, with its arguments, where e reads one."""
        match e:
            case m.Call(name=name, args=args, kwargs=kwargs) if name not in scope.names:
                found = self.define(name, scope)
                return None if found is None else (found, args, kwargs)
            case m.Path(names=(name,)) if name not in scope.names and not (
                scope.event and (name in self.bindings or name in self.params)
            ):
                found = self.define(name, scope)
                return None if found is None else (found, (), ())
        return None

    def host_records_of(self, e: m.Expr, scope: _Scope) -> bool:
        """Whether e gives the records of a host value: a read of one, also through the name of its description, a `let` of the event or a definition that gives one, or an `if` or a `??` of such reads. A name of the scope or of the event hides a host value."""
        e = self.plain(e, scope)
        found = self.named_definition(e, scope)
        if found is not None:
            (define, file), _, _ = found
            names: dict[str, Sort | _Later] = {
                name: self.s.sort(ref) for name, ref in define.params
            }
            return self.host_records_of(define.expr, _Scope(file, names))
        match e:
            case m.Call(name=name) | m.Path(names=(name,)) if name in scope.names:
                return False
            case m.Path(names=(name,)) if scope.event and name in self.bindings:
                return self.host_records_of(self.bindings[name].expr, self.scope)
            case m.Call(name=name) | m.Path(names=(name,)) if scope.event and (
                name in self.params or name in self.chosen
            ):
                return False
            case m.Call(name=name) | m.Path(names=(name,)):
                host = self.s.host(name, scope.file)
                return host is not None and self.s.holds_records(host)
            case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
                sides = [side for side in (a, b) if not isinstance(side, m.Absent)]
                return bool(sides) and all(
                    self.host_records_of(side, scope) for side in sides
                )
        return False

    def condition(self, e: m.Expr, scope: _Scope) -> t.Value:
        match e:
            case m.Bool(value=v, line=line):
                return t.Constant(v, t.BOOL, line)
            case m.Logic(op="and", items=items):
                # The lowering writes each operand before the next, so it refuses by the first of them.
                return t.All(
                    tuple(self.seen(self.condition(item, scope)) for item in items)
                )
            case m.Logic(items=items):
                return t.Any(
                    tuple(self.seen(self.condition(item, scope)) for item in items)
                )
            case m.Not(expr=inner):
                return t.Not(self.condition(inner, scope))
            case m.Exists(path=p, line=line):
                return t.Present(self.presence(p, scope, line))
            case m.Missing(path=p, line=line):
                return t.Not(t.Present(self.presence(p, scope, line)))
            case m.Compare(op=("==" | "!=") as op, left=a, right=b, line=line) if (
                _empty_set(a) or _empty_set(b)
            ):
                side = b if _empty_set(a) else a
                if _empty_set(side):
                    return t.All(()) if op == "==" else t.Any(())
                return t.Empty(self.items(side, scope, line), op == "!=", line)
            case m.Compare(op=("==" | "!=") as op, left=a, right=b, line=line) if id(
                e
            ) in self.s.c.gathered and not (
                self.item_name(a, scope) and self.item_name(b, scope)
            ):
                # Two items of lists or sets compare as the values that Vard holds them as.
                first, second = self.items(a, scope, line), self.items(b, scope, line)
                for found in (first, second):
                    self.values(found, f"`{op}` on", scope, line)
                ordered = self.s.c.gathered[id(e)] == "list"
                return t.SameItems(first, second, op == "!=", ordered, line)
            case m.Compare(op=("==" | "!=") as op, left=a, right=b, line=line) if (
                self.names_a_set(a, scope) and self.names_a_set(b, scope)
            ):
                if not self.posting:
                    self.fail(
                        line, "`==` on two sets lowers only in `ensures`", scope.file
                    )
                first = self.collection(a, scope, line)
                second = self.collection(b, scope, line)
                forms = [self.each(first), self.each(second)]
                # An argument of a definition decides the state of its parameter.
                states = [form.state for form in forms if form is not None]
                if len(states) == 2 and (states[0] is None or states[0] != states[1]):
                    self.fail(line, "`==` compares two sets of one state", scope.file)
                return t.SameSets(first, second, op == "!=", line)
            case m.Compare(op=op, left=a, right=b, line=line):
                left, right = self.value(a, scope), self.value(b, scope)
                for v in (left, right):
                    sort = t.sort_of(v)
                    if sort.kind in ("entity", "struct", "input", "group"):
                        self.shape(sort, scope.file, line)
                self.compared(op, left, right, scope, line)
                # A value of an enum whose values carry fields is compared with the name of a value by the value alone, without its fields.
                if _names(right):
                    left = _tag(left, line)
                if _names(left):
                    right = _tag(right, line)
                return t.Compare(op, left, right)
            case m.Member(
                item=item,
                collection=m.ListLit() | m.SetLit() as written,
                negated=neg,
                line=line,
            ):
                declared = self.typed_sort(written)
                nested = (
                    declared is not None
                    and declared.item is not None
                    and declared.item.kind in COLLECTIONS
                )
                if nested or isinstance(item, (m.ListLit, m.SetLit)):
                    # A list or a set in a list or a set that a line writes out is the one text of its items, as an item of a list or a set is, and so is the value that `in` asks of. Where every side is empty, no type says what their items are, and the list or the set that `in` asks of says that its items are lists or sets.
                    asked = self.items(item, scope, line)
                    if declared is not None and declared.item is not None and nested:
                        held = declared.item
                    else:
                        held = dataclasses.replace(t.sort_of(asked), optional=False)
                    found = self.written_lists(written, held, scope, line)
                    return t.In(t.AsItem(asked, _item(found), line), found, neg, line)
                v = self.value(item, scope)
                self.no_structure(v, scope, line)
                found = self.listed(written, t.sort_of(v).kind, scope, line)
                if isinstance(written, m.SetLit) and _item(found).kind == "entity":
                    # A set of records that a line writes out holds two of one identity as one, and errs where they differ (§5.1).
                    sort = Sort("set", item=found.sort.item)
                    return t.In(v, t.Distinct(found, sort, line), neg, line)
                if _names(v) and any(_carries(one) for one in found.items):
                    # `"a" in [x, y]` is `x == "a" or y == "a"`, which compares the names of the values.
                    tags = tuple(_tag(one, line) for one in found.items)
                    found = dataclasses.replace(
                        found,
                        items=tags,
                        sort=dataclasses.replace(found.sort, item=Sort("text")),
                    )
                    return t.In(v, found, neg, line)
                if _carries(v):
                    # `x in {"a", "b"}` is `x == "a" or x == "b"`, which compares the names of the values.
                    named = [_names(one) for one in found.items]
                    if all(named):
                        v = _tag(v, line)
                    elif any(named):
                        # Each item matches by its own rule: a name by the value alone, a built value by the value and its fields.
                        return t.In(v, found, neg, line, _tag(v, line), tuple(named))
                return t.In(v, found, neg, line)
            case m.Member(item=item, collection=collection, negated=neg, line=line):
                v = self.value(item, scope)
                found = self.items(collection, scope, line)
                # `in` on records compares the identity of the record with the identities of the set (§4.4), whichever source or state holds each of them.
                self.no_structure(v, scope, line)
                self.values(found, "`in` on", scope, line)
                if _item(found).carrying and _names(v):
                    # The name of a value is in the items where an item is that value, whatever fields it carries.
                    each_item = t.Local(EACH, _item(found), line)
                    named = t.Compare("==", _tag(each_item, line), v)
                    some = t.Some(EACH, found, named, line)
                    held = t.Not(some) if neg else some
                    if isinstance(v, t.Constant):
                        return held
                    # The name is computed and read, as `in` reads it, also where the collection is empty.
                    return t.All((t.Compare("==", v, v), held))
                return t.In(v, found, neg, line)
            case m.Call(name=name, args=args, kwargs=kwargs, line=line) if (
                found_define := self.define(name, scope)
            ) is not None:
                return self.call(found_define, args, kwargs, scope, line, "condition")
            case m.Quant(var=var, collection=collection, where=where, line=line):
                if collection is None:
                    self.fail(line, "`some` ranges over a collection", scope.file)
                found = self.items(collection, scope, line)
                each = scope.with_name(var, _item(found), self.each(found))
                inner = None
                if where is not None and _item(found) != NOTHING:
                    inner = self.condition(where, each)
                return t.Some(var, found, inner, line)
            case m.Nonempty(expr=patch, line=line):
                return t.Nonempty(self.value(patch, scope), line)
            case m.IsKind(
                expr=m.Path(names=("actor",)), kind=kind, negated=negated, line=line
            ):
                found_kind = t.ActorIs(kind, line)
                return t.Not(found_kind) if negated else found_kind
            case m.Call(name=name, args=(text, part), kwargs=(), line=line) if (
                name in TEXT_TESTS
            ):
                whole, piece = self.value(text, scope), self.value(part, scope)
                return t.TextTest(
                    name, whole, piece, line, _maybe(t.BOOL, whole, piece)
                )
            case m.Call(name="made_of", args=(text, *sets), kwargs=(), line=line):
                words = tuple(
                    dict.fromkeys(a.name for a in sets if isinstance(a, m.Characters))
                )
                listed = tuple(
                    self.value(a, scope)
                    for a in sets
                    if not isinstance(a, m.Characters)
                )
                whole = self.value(text, scope)
                sort = _maybe(t.BOOL, whole, *listed)
                return t.MadeOf(whole, words, listed, line, sort)
            case (
                m.Call(line=line)
                | m.Path(line=line)
                | m.Select(line=line)
                | m.If(line=line)
                | m.Coalesce(line=line)
            ):
                v = self.value(e, scope)
                if t.sort_of(v).kind != "bool":
                    self.fail(line, "a condition must be a bool", scope.file)
                later = isinstance(e, m.Path) and isinstance(
                    scope.names.get(e.names[0]), _Later
                )
                if later and _never(v):
                    # A name that stands for an expression of another scope, which never holds. The lowering writes a name as a comparison of its value with `true`, which is a way in which the condition may hold, so it writes what stands under the condition.
                    return t.Compare("==", v, t.Constant(True, t.BOOL, line))
                return v
        self.fail(
            getattr(e, "line", self.line),
            f"{_words(e)} as a condition does not lower yet",
            scope.file,
        )

    def no_structure(self, v: t.Value, scope: _Scope, line: int) -> _Form | None:
        form = self.form(v)
        if form is not None and form.structure:
            self.fail(line, "`in` on a structure does not lower yet", scope.file)
        if form is not None and form.mixed:
            # A choice between an item and a structure that is no item compares field by field with each item, as `==` does, so it reads what `==` reads of its fields.
            self.shape(t.sort_of(v), scope.file, line)
            self.same(v, v, scope, line)
        return form

    def compared(
        self, op: str, left: t.Value, right: t.Value, scope: _Scope, line: int
    ) -> None:
        """What the lowering refuses of a comparison. It compares two structures, or a record with a structure, field by field; two records of one state and one source by their identities; and two records of two states or of two sources by all that they hold."""
        a, b = self.anchored(left), self.anchored(right)
        if a is None or b is None:
            return
        file = scope.file
        kinds = (t.sort_of(left).kind, t.sort_of(right).kind)
        if op in ("==", "!="):
            whole = [f.structure or f.copy for f in (a, b)]
            stored = all(f.state is not None for f in (a, b)) and not any(whole)
            if stored and (a.state, a.when) != (b.state, b.when):
                return
            held = all(f.structure or f.copy or f.state is not None for f in (a, b))
            if held and any(whole):
                self.same(left, right, scope, line)
                return
            if (
                a.mixed
                or b.mixed
                or (a.part != b.part and (a.structure or b.structure))
            ):
                # An item that a list or a set holds as one text, beside a structure that is no item, or a choice of the two, compares field by field, as two structures do.
                self.same(left, right, scope, line)
                return
        if a.structure or b.structure:
            self.fail(
                line,
                "comparing a patched record or a structure does not lower yet",
                file,
            )
        if kinds[0] in NUMERIC and kinds[1] in NUMERIC:
            return
        if op in ("==", "!="):
            return
        if kinds[0] == kinds[1] and kinds[0] in ("date", "timestamp"):
            return
        self.fail(line, f"`{op}` on a {kinds[0]} does not lower yet", file)

    def same(self, left: t.Value, right: t.Value, scope: _Scope, line: int) -> None:
        """What the lowering refuses of two structures that it compares field by field."""
        a, b = t.sort_of(left), t.sort_of(right)
        file = scope.file
        if "list" in (a.kind, b.kind):
            self.fail(line, "`==` on two lists does not lower yet", file)
        if "set" in (a.kind, b.kind):
            self.fail(line, "`==` on two sets does not lower yet", file)
        # An optional value has its type's sort where it is present.
        if dataclasses.replace(a, optional=False) != dataclasses.replace(
            b, optional=False
        ):
            self.fail(line, "`==` compares two structures of one type", file)
        for name, info in self.s.fields(a, file, line).items():
            if info.sort.kind in ("input", "struct", "group"):
                x, y = (self.field(v, name, scope, line, True) for v in (left, right))
                self.same(x, y, scope, line)
                continue
            for v in (left, right):
                if info.sort.kind in COLLECTIONS:
                    self.field_items(v, name, scope, line)
                else:
                    self.field(v, name, scope, line, True)

    def names_a_set(self, e: m.Expr, scope: _Scope) -> bool:
        """Whether e is written as a set of records: a filter, a state, or the records of a host value."""
        e = self.plain(e, scope)
        match e:
            case m.Path(names=(name,)) if name in scope.names:
                return False
            case m.Path(names=(name,)) if (
                scope.event and name in self.chosen and name not in self.bindings
            ):
                held = self.s.response_state(self.chosen[name], self.file)
                return held is not None and self.s.sort(self.chosen[name]).kind == "set"
            case m.Path(names=(name,)) if not (
                scope.event and (name in self.bindings or name in self.params)
            ):
                host = self.s.host(name, scope.file)
                return host is not None and self.s.holds_records(host)
            case m.Call(name=name) if name not in scope.names:
                host = self.s.host(name, scope.file)
                return (
                    self.define(name, scope) is None
                    and host is not None
                    and self.s.holds_records(host)
                )
            case m.SetFilter() | m.Path(names=("before" | "after", _)):
                return True
        return False

    # What a tree holds beside its lines

    def tree(self) -> dict:
        """What every tree of a model holds beside its lines: the host values that the lines read, each with the first construct that reads it, and the declarations that the evaluator reads."""
        s = self.s
        hosts = self.reads.hosts
        read = {n: HostRead(self.declared[n, d], r) for n, (d, r) in hosts.items()}
        host_relations(s, read, self.file)
        shapes = [shape for shape in self.shapes.values() if shape is not None]
        holders = tuple(
            (t.named(s.record_sort(info)), info.name)
            for info in s.states.values()
            if len(s.holding(s.record_sort(info))) == 1
        )
        return {
            "hosts": tuple(read.items()),
            "notes": tuple(self.notes),
            "states": tuple(self.states.values()),
            "shapes": tuple(shapes),
            "holders": holders,
            "sites": tuple(self.sites.values()),
        }

    def seen(self, v):
        """A part of a line, read as the line reads it: what refuses the read is raised here, before the pass builds the next part, as the lowering refuses the first of them. A part of a value that is read only where something reads it is not read here."""
        if not self.unread:
            self.reads.read(v)
        return v

    def ruled(
        self, sort: Sort, file: str, line: int, when: str = "before"
    ) -> t.Ruled | None:
        """The rules of a sort where no line of rules is being read: the rules of a value that an event, a state, or the response holds."""
        found = self.again_ruled(sort, file, line, when=when)
        # Only a line of rules reads a value of its structure again (again_ruled).
        assert not isinstance(found, t.RulesAgain)
        return found

    def again_ruled(
        self,
        sort: Sort,
        file: str,
        line: int,
        around: frozenset = frozenset(),
        when: str = "before",
    ) -> t.Ruled | t.RulesAgain | None:
        """The rules that hold on every value of a sort, wherever the value is (§4.6), or None where it has none; of a list or a set, those of its items. A line of the rules that reads a value of the structure again, as a host value of it, reads the same rules (t.RulesAgain). Each line of a struct's `requires:` reads as the declaration of its struct does: in the struct's file, with the fields of the struct by name."""
        if sort.kind in COLLECTIONS:
            assert sort.item is not None
            return self.again_ruled(sort.item, file, line, around, when)
        if sort.kind == "enum" and sort.carrying:
            # A value of the enum holds the fields of its own value, as a struct of the name `Enum.value` does.
            own = ("enum", sort.name, sort.file)
            if own in around:
                message = f"the recursive enum {sort.name} does not lower yet"
                raise CompileError(file, line, message)
            variants = []
            for value in sort.carrying:
                held = self.again_ruled(
                    self.s.variant(sort, value), file, line, around | {own}, when
                )
                if held is not None:
                    variants.append((value, held))
            if not variants:
                return None
            return t.Ruled(sort, (), (), (), (), tuple(variants))
        if sort.kind not in PARTS or not self.s.has_rules(sort, file, line):
            return None
        own = (sort.kind, sort.name, sort.file)
        if own in around:
            message = f"the recursive structure {sort.name} does not lower yet"
            raise CompileError(file, line, message)
        if (own, when) in self.ruling:
            # A line of the rules reads a value that gives the structure again, as a host value of it does.
            return t.RulesAgain((own, when), self.rulebook)
        self.ruling.add((own, when))
        try:
            made = self.rules_of(sort, file, line, around | {own}, when)
        finally:
            self.ruling.discard((own, when))
        self.rulebook[(own, when)] = made
        return made

    def rules_of(
        self, sort: Sort, file: str, line: int, around: frozenset, when: str
    ) -> t.Ruled:
        """The rules of a structure that has some, as `ruled` gives them."""
        fields = self.s.fields(sort, file, line)
        forms: dict[str, _Form] = {}
        for name, info in fields.items():
            if info.sort.kind == "entity":
                # A field that refers to a record names a record of the one state that holds its entity.
                target = self.s.state_of(info.sort, info.file, info.decl.line).name
                forms[name] = _Form(state=target, when=when)
            elif info.sort.kind in COLLECTIONS:
                # The items of a list or a set field name their records on the side of the structure.
                forms[name] = _Form(side=when)
            else:
                forms[name] = PART if info.sort.kind in PARTS else PLAIN
        names: dict[str, Sort | _Later] = {n: f.sort for n, f in fields.items()}
        # A list or a set field stands for its items, which the evaluator gives the line, as a parameter of a definition does.
        lists = frozenset(n for n, f in fields.items() if f.sort.kind in COLLECTIONS)
        lines: list[tuple[tuple[t.Value, ...], t.Holds]] = []
        shape = self.s.struct(sort)
        if shape is not None and shape.requires:
            c = self.s.c
            origin = c.origin[id(shape)]
            env: dict = {f.name: f.type for f in shape.fields}
            scope = _Scope(
                origin, dict(names), passed=lists, forms=dict(forms), when=when
            )
            for r in shape.requires:
                assert isinstance(r, m.Require)  # the check reports any other line
                others = [o for o in shape.requires if o is not r]
                outer = c.established(others, env) - c.guards(r.expr, env)
                found = partial(self.names_state, scope=scope)
                waited = application.outer_parts(r.expr, outer, env, found)
                reads = tuple(self.seen(self.value(p, scope)) for p in waited)
                self.without_arguments(r.code, origin)
                site = self.site(r.line, f"rule of {shape.name}", r.code.name, origin)
                condition = self.seen(self.condition(r.expr, scope))
                lines.append((reads, t.Holds(site, condition)))
        rules: list[tuple[str, m.Expr, str, int, str]] = []
        for name, info in fields.items():
            if info.decl.refinement is not None:
                refusal = info.decl.refusal
                self.without_arguments(refusal, info.file)
                code = "" if refusal is None else refusal.name
                rules.append(
                    (name, info.decl.refinement, code, info.decl.line, info.file)
                )
        for name, r, origin in self.s.refinements(sort):
            if name in fields:
                self.without_arguments(r.code, origin)
                rules.append((name, r.expr, r.code.name, r.line, origin))
        refined: list[tuple[str, t.Holds]] = []
        for name, expr, code, at, origin in rules:
            kind = fields[name].sort.kind
            if kind in COLLECTIONS:
                self.fail(
                    at, f"a refinement of the {kind} {name} does not lower yet", origin
                )
            scope = _Scope(
                origin,
                {"value": fields[name].sort},
                forms={"value": forms[name]},
                when=when,
            )
            site = self.site(at, f"refinement of {sort.name}.{name}", code, origin)
            refined.append(
                (name, t.Holds(site, self.seen(self.condition(expr, scope))))
            )
        parts: list[tuple[str, t.Ruled | t.RulesAgain]] = []
        for name, info in fields.items():
            inner = self.again_ruled(info.sort, info.file, info.decl.line, around, when)
            if inner is not None:
                parts.append((name, inner))
        held = tuple((n, f.sort) for n, f in fields.items())
        return t.Ruled(sort, held, tuple(lines), tuple(refined), tuple(parts))

    def whole_records(self, held: StateInfo, what: str, file: str, line: int) -> None:
        """Refuse records that a value holds whole, as a host value or the response does, where a field of them holds a structure, or a value of an enum, with rules: the evaluator does not read those rules there yet (§13.1)."""
        for f in self.s.stored(held).values():
            if self.s.has_rules(f.sort, f.file, f.decl.line):
                self.fail(
                    line,
                    f"{what} {held.shape.name} records whole, whose field {f.name} "
                    "holds a value with rules, which does not lower yet",
                    file,
                )

    # The invariants of a state and the refinements of its stored fields

    def declaration(self, state: StateInfo) -> tuple[m.State, str]:
        """The declaration of a state and the file that holds it."""
        for path, source in self.s.model.files.items():
            for decl in source.states:
                if decl.name == state.name and id(decl) in self.s.states_in_force:
                    return decl, path
        raise AssertionError(state.name)

    def state_lines(self, state: StateInfo, when: str = "before") -> list[t.Rule]:
        """The invariant of a state, then the refinements of the identity of its records and of the fields that they store, on the state before the event or on the one after it."""
        self.reads.side = when
        try:
            return self.lines_of_state(state, when)
        finally:
            self.reads.side = "before"

    def lines_of_state(self, state: StateInfo, when: str) -> list[t.Rule]:
        decl, origin = self.declaration(state)
        lines = self.invariant_lines(decl.invariant, _Scope(origin, when=when), None)
        fields = list(self.s.stored(state).values())
        key = None
        if not state.composite:
            # The one field of a key is the key of the rows of a record; a record stores every other field.
            identity = state.identity
            file = self.s.c.origin[id(state.shape)]
            key = FieldInfo(identity.name, self.s.field_sort(identity), identity, file)
            fields.insert(0, key)
        for f in fields:
            if f.decl.refinement is None:
                continue
            of = f"{state.shape.name}.{f.name}"
            self.reads.reader = f"the refinement of {of} at {f.file}:{f.decl.line}"
            # A record holds a stored struct or input as one value, as a list holds an item, and no rule reads it there (§13).
            if f.sort.kind in COLLECTIONS or f.sort.kind in STORED:
                self.fail(
                    f.decl.line,
                    f"a refinement of the {f.sort.kind} {f.name} does not lower yet",
                    f.file,
                )
            named = PLAIN
            if f.sort.kind == "entity":
                # A field that refers to a record names a record of the one state that holds its entity.
                target = self.s.state_of(f.sort, f.file, f.decl.line).name
                named = _Form(state=target, when=when)
            scope = _Scope(f.file, {"value": f.sort}, forms={"value": named}, when=when)
            code = "" if f.decl.refusal is None else f.decl.refusal.name
            self.without_arguments(f.decl.refusal, f.file)
            construct = f"refinement of {state.name}.{f.name}"
            site = self.site(f.decl.line, construct, code, f.file)
            condition = self.seen(self.condition(f.decl.refinement, scope))
            stored = None if f is key else f.name
            record = self.s.record_sort(state)
            lines.append(
                t.StoredRule(site, state.name, record, stored, f.sort, condition, when)
            )
        for f in self.s.stored(state).values():
            # The rules of the structures that a field holds hold for every record of its state, as an invariant does (§4.6).
            self.reads.reader = (
                f"the rules of {state.shape.name}.{f.name} at {f.file}:{f.decl.line}"
            )
            ruled = self.ruled(f.sort, f.file, f.decl.line, when=when)
            if ruled is not None:
                record = self.s.record_sort(state)
                lines.append(
                    t.StoredRules(state.name, record, f.name, f.sort, ruled, when)
                )
        return lines

    def invariant_lines(
        self, conds, scope: _Scope, code: str | None, kind: str = "invariant"
    ) -> list[t.Rule]:
        """The lines of an invariant. A line reports the code that it names, else the one of the `all` around it."""
        lines: list[t.Rule] = []
        for c in conds:
            self.reads.reader = f"the {kind} at {scope.file}:{c.line}"
            match c:
                case m.Cond(expr=expr, line=line):
                    own = c.code.name if c.code is not None else code
                    self.without_arguments(c.code, scope.file)
                    site = self.site(line, kind, own or "", scope.file)
                    lines.append(t.Holds(site, self.seen(self.condition(expr, scope))))
                case m.CondWhen(condition=condition, conds=inner, line=line):
                    site = self.site(line, "when", "", scope.file)
                    found = self.seen(self.condition(condition, scope))
                    under = self.invariant_lines(inner, scope, code, kind)
                    lines.append(t.Under(site, found, tuple(under)))
                case m.CondAll(var=var, collection=collection, conds=inner, line=line):
                    site = self.site(line, "all", "", scope.file)
                    items = self.seen(self.items(collection, scope, line))
                    each = scope.with_name(var, _item(items), self.each(items))
                    where = None
                    if c.where is not None and _item(items) != NOTHING:
                        where = self.seen(self.condition(c.where, each))
                    inherited = c.code.name if c.code is not None else code
                    self.without_arguments(c.code, scope.file)
                    under = []
                    unread: tuple[Site, ...] = ()
                    if _item(items) != NOTHING:
                        under = self.invariant_lines(inner, each, inherited, kind)
                    else:
                        unread = self.unread_sites(inner, inherited, kind, scope.file)
                    lines.append(t.Each(site, var, items, where, tuple(under), unread))
        return lines


class _State(_Pass):
    """The pass over the invariants of every state and the refinements of the fields that its records store, for the check of a loaded state."""

    def __init__(self, schema: Schema):
        super().__init__(schema, schema.entry, "the loaded state", 1)
        schema.c.touched = set()

    def loaded(self) -> t.Loaded:
        s = self.s
        # A snapshot fills relations, which hold no value of some declarations yet.
        state_relations(s)
        self.every_state()
        lines: list[t.Rule] = []
        for info in s.states.values():
            lines += self.state_lines(info)
        codes = tuple((code.name, code.form, s.ranks[code.name]) for code in s.codes)
        return t.Loaded(self.file, codes, tuple(lines), **self.tree())


class _Event(_Pass):
    """The pass over one event."""

    def __init__(
        self,
        schema: Schema,
        event: m.AppEvent,
        file: str,
        transition: bool = False,
        step: bool = False,
    ):
        super().__init__(schema, file, f"event {event.name}", event.line)
        self.e = event
        self.transition = transition
        self.step = step
        # Each line that states the state after: its line, its state, whether what it states and whether a condition above it read the state after the event, and whether it states the state whole.
        self.defined: list[tuple[int, str, bool, bool, bool]] = []
        self.above = False
        self.early = False
        # The states that `missing after.s[k]` removes a record of.
        self.removed: set[str] = set()
        self.chosen = {r.name: r.type for r in event.returns if r.value is None}
        # A computed field of the response reads as a `let` name does.
        self.bindings = {b.name: b for b in event.bindings} | {
            r.name: m.Binding(r.name, r.value, r.line)
            for r in event.returns
            if r.value is not None and not r.repeats
        }
        # A computed field of the response whose type is an enum whose values carry fields takes a name of a value as that value, as a parameter does. A number keeps its own sort: the check of the response compares it with the type of the field.
        self.typed = {
            r.name: r.type
            for r in event.returns
            if r.value is not None and not r.repeats and self.s.sort(r.type).carrying
        }
        self.copies = {
            r.name
            for r in event.returns
            if r.value is not None and self.s.sort(r.type).kind == "entity"
        }
        self.params = dict(event.params)
        # The names of the event as the check reads them, for what a line establishes (§5.3).
        self.env: dict = dict(event.params)
        self.env["actor"] = None
        for b in self.bindings.values():
            self.env[b.name] = application.Bound(
                b.expr if key(b.expr) else None, value=b.expr
            )
        self.env |= self.chosen
        schema.c.touched = application.touched(event.ensures)

    def admission(self) -> t.Admission:
        s = self.s
        # A snapshot fills relations, which hold no value of some declarations yet.
        input_relations(s, self.e, self.file)
        self.every_state()
        codes = tuple((code.name, code.form) for code in s.codes_of(self.e, self.file))
        parents = s.parents_of(self.e)
        kinds = tuple((actor, tuple(s.kinds_of(actor, parents))) for actor in parents)
        governing = s.contract_of(self.e)
        assert governing is not None
        contract_file, contract = governing
        deny = contract.default_deny
        assert deny is not None
        deny_site = self.site(deny.line, "default deny", deny.code, contract_file)
        lines: list[t.Line] = []
        # A citation labels the event's own lines: not the contract's default deny, and not the rules of the types that its parameters have.
        self.cited = self.e.label
        for name, r in self.e.refinements:
            lines.append(self.parameter_refinement(name, r))
        self.cited = None
        for name, ref in self.e.params:
            lines += self.refinements(name, ref)
        self.cited = self.e.label
        lines += self.requirements(self.e.requires, set())
        self.cited = None
        return t.Admission(
            self.e.name,
            self.file,
            self.e.actor,
            kinds,
            codes,
            deny_site,
            tuple(lines),
            **self.tree(),
        )

    # The state after the event (§6)

    def stepped(self) -> t.Transition:
        """The check of the state after the event, where the state before determines the state after: no defining line reads the state after the event, in what it states, in a condition above it, or through the admission of the attempt. The lines that state one state whole share the conditions above them."""
        tree = self.checked()
        shared = {
            state for _, state, _, above, whole in self.defined if whole and above
        }
        for line, state, read, above, whole in sorted(self.defined):
            if self.early or read or above or (whole and state in shared):
                self.fail(
                    line,
                    f"what the line states of {state} reads the state after the event, "
                    "so the state before does not determine the state after; a model "
                    "step gives none",
                )
        return tree

    def checked(self) -> t.Transition:
        """The check of the state after the event: the postconditions, the frame of every state, the invariants on the state after the event, the lines of `transition:` that the event does not break, and the effects."""
        s = self.s
        # The lowering declares the relations of the response before it reads a line.
        input_relations(s, self.e, self.file, True)
        admission, self.early = self.watched(self.admission)
        whole: set[str] = set()
        indexed: set[str] = set()
        self.posting = True
        ensures = self.postconditions(self.e.ensures, self.scope, False, whole, indexed)
        returns = [self.returned(r) for r in self.e.returns]
        self.posting = False
        stated = whole | indexed | self.removed
        frames = []
        causes = []
        for info in s.states.values():
            decl, origin = self.declaration(info)
            site = self.site(decl.line, f"frame of {info.name}", "", origin)
            if info.name not in stated:
                cause = (
                    f"the state `{info.name}` changed, and no defining line of "
                    f"{self.e.name} states it"
                )
                causes.append((site.id, cause))
            self.state(info)
            frames.append(t.Frame(site, info.name))
        reader = self.reads.reader
        after: list[t.Rule] = []
        for info in s.states.values():
            after += self.state_lines(info, "after")
        keeps: list[t.Rule] = []
        for info in s.states.values():
            decl, origin = self.declaration(info)
            kept = decl.kept(s.broken_sections(self.e, self.file, decl))
            keeps += self.invariant_lines(kept, _Scope(origin), None, "transition")
        self.reads.reader = reader
        self.posting = True
        effects = self.effect_lines(self.e.effects, self.scope)
        self.posting = False
        return t.Transition(
            admission,
            tuple(ensures),
            tuple(returns),
            tuple(frames),
            tuple(after),
            tuple(keeps),
            tuple(effects),
            tuple(causes),
            **self.tree(),
            defining=tuple(f"{self.file}:{line}" for line, *_ in self.defined),
        )

    def watched[T](self, build: Callable[[], T]) -> tuple[T, bool]:
        """What `build` gives, and whether what it read has read the state after the event."""
        outer, self.reads.after = self.reads.after, False
        try:
            return build(), self.reads.after
        finally:
            self.reads.after = outer or self.reads.after

    def defines(self, line: int, state: str, read: bool, whole: bool) -> None:
        """A line states a record of a state, removes one, or states the state whole. `read` says that what it states reads the state after the event."""
        self.defined.append((line, state, read, self.above, whole))

    def returned(self, r: m.Returned) -> t.Returned:
        """A field of the response against what the response holds."""
        site = self.site(r.line, f"response field {r.name}", "", self.file)
        sort = self.s.sort(r.type)
        # The rules of a structure that the response holds hold there too, on the state after the event (§4.6).
        rules = self.ruled(sort, r.type.file or self.file, r.line, when="after")
        if sort.kind == "list":
            return t.Returned(site, r.name, "list", sort, None, None, None, rules)
        held = self.s.response_state(r.type, self.file)
        kept = self.reads.stateless
        if held is not None and held.name not in self.s.states:
            # The lowering keeps the records of an entity that no state holds under the name of the entity.
            known = kept.setdefault(held.name, held.shape)
        else:
            known = None
        if held is not None and known is not None and known is not held.shape:
            self.fail(
                r.type.line,
                f"no state holds {held.name} records, and another entity has the "
                f"name {held.name}; a program cannot tell them apart",
            )
        if self.step and held is not None and r.value is not None:
            self.fail(
                r.line,
                f"the response field {r.name}: a model step does not give a computed "
                "field that holds records yet",
            )
        if held is not None:
            self.whole_records(
                held, f"the response field {r.name} holds", self.file, r.line
            )
        if held is not None and sort.kind == "set":
            return self.returned_records(r, held, site)
        present = same = None
        if sort.optional and r.value is not None:
            exists = m.Exists(r.value, r.line)
            present = self.seen(self.condition(exists, self.scope))
        state = None if held is None else self.state(held)
        if r.value is not None:
            form = PLAIN
            if held is not None:
                form = _Form(state=held.name, when=response_relation(r.name), copy=True)
            given: dict[str, Sort | _Later] = {t.GIVEN: sort}
            scope = _Scope(self.file, given, event=True, forms={t.GIVEN: form})
            read = m.Path((t.GIVEN,), r.line)
            equal = m.Compare(op="==", left=read, right=r.value, line=r.line)
            same = self.seen(self.condition(equal, scope))
            if isinstance(same, t.Compare):
                # A value that does not fit the field is an evaluation error where the event computes it, with the response or without it (§4.4, §5.4).
                same = replace(same, right=self.fitted(same.right, sort, r.line))
        value = same.right if isinstance(same, t.Compare) and held is None else None
        form = "value" if held is None else "record"
        return t.Returned(site, r.name, form, sort, state, present, same, rules, value)

    def returned_records(
        self, r: m.Returned, held: StateInfo, site: Site
    ) -> t.Returned:
        """A field of the response that holds a set of records."""
        sort = self.s.sort(r.type)
        state = self.state(held)
        same: t.Value | None = None
        if r.value is not None:
            given = self.chosen_records(r.name, held, r.line)
            if _empty_set(r.value):
                same = t.Empty(given, False, r.line)
            elif not self.names_a_set(r.value, self.scope):
                self.fail(
                    r.line,
                    f"the response field {r.name}: a set of records that is not "
                    "a state, a filter, or a host value's records does not lower yet",
                )
            else:
                computed = self.collection(r.value, self.scope, r.line)
                form = self.each(computed)
                if form is None or form.state != held.name:
                    self.fail(r.line, "`==` compares two sets of one state")
                same = self.seen(t.SameSets(given, computed, False, r.line))
        return t.Returned(site, r.name, "records", sort, state, None, same, None)

    def record_fields(self, info: StateInfo) -> tuple[tuple[str, Sort], ...]:
        """Every field of a record of a state, with its sort: the fields that a record stores, after the one field of its key where the key has one."""
        fields = [(f.name, f.sort) for f in self.s.stored(info).values()]
        if not info.composite:
            fields.insert(0, (info.identity.name, self.s.sort(info.identity.type)))
        return tuple(fields)

    def postconditions(
        self, conds, scope: _Scope, under: bool, whole: set[str], indexed: set[str]
    ) -> list[t.Rule]:
        """The lines of `ensures`. Only a defining line lets a state change (§6): `after.s == X` states the whole state and `after.s[k] == X` one record, with the state on either side and not on both, and `missing after.s[k]` removes a record. Every other line, and every condition of a `when` or an `all`, reads the state after the event and lets nothing change. `under` says whether an `all` stands around the lines; `whole` and `indexed` collect the states that a line states whole, and those that a line states a record of."""
        s = self.s
        lines: list[t.Rule] = []
        for c in conds:
            if isinstance(c, m.Cond):
                c = dataclasses.replace(c, expr=_state_first(c.expr, s.states))
            match c:
                case m.Cond(
                    expr=m.Compare(
                        op="==",
                        left=m.Path(names=("after", name)) as state,
                        right=m.If(condition=test, then=then, otherwise=otherwise),
                    ),
                    line=line,
                ) if name in s.states:
                    # `after.s == if C then A else B` is the two branches of C.
                    branches = []
                    for holds, value in ((test, then), (m.Not(test, line), otherwise)):
                        same = m.Compare("==", state, value, line)
                        branches.append(
                            m.CondWhen(holds, (m.Cond(same, None, line),), line)
                        )
                    lines += self.postconditions(branches, scope, under, whole, indexed)
                case m.Cond(
                    expr=m.Compare(
                        op="==", left=m.Path(names=("after", name)), right=r
                    ),
                    line=line,
                ) if name in s.states and not _after_state(r, s.states):
                    if under:
                        # The records that it states would not tell its items apart.
                        self.fail(
                            line,
                            f"a postcondition on all of {name} under `all` does not "
                            "lower yet",
                        )
                    if name in indexed:
                        self.fail(
                            line, f"a second postcondition on {name} does not lower yet"
                        )
                    whole.add(name)
                    info = s.states[name]
                    site = self.site(line, "postcondition", "", self.file)
                    parts, read = self.watched(
                        lambda info=info, r=r, line=line: tuple(
                            self.parts(r, info, scope, line)
                        )
                    )
                    fields = self.record_fields(info)
                    lines.append(t.Whole(site, name, parts, fields))
                    self.defines(line, name, read, True)
                case m.Cond(
                    expr=m.Compare(
                        op="==",
                        left=m.Index(base=m.Path(names=("after", name)), key=k),
                        right=r,
                    ),
                    line=line,
                ) if name in s.states and not _after_state(r, s.states):
                    if name in whole:
                        self.fail(
                            line, f"a second postcondition on {name} does not lower yet"
                        )
                    info = s.states[name]
                    site = self.site(line, "postcondition", "", self.file)
                    (at, record), read = self.watched(
                        lambda info=info, k=k, r=r, line=line: (
                            tuple(self.seen(v) for v in self.key(info, k, scope, line)),
                            self.record_of(r, info, scope, line),
                        )
                    )
                    fields = self.record_fields(info)
                    lines.append(t.States(site, name, at, record, fields))
                    indexed.add(name)
                    self.defines(line, name, read, False)
                case m.Cond(
                    expr=m.Missing(
                        path=m.Index(base=m.Path(names=("after", name)), key=k)
                    ) as gone,
                    line=line,
                ) if name in s.states:
                    info = s.states[name]
                    at, read = self.watched(
                        lambda info=info, k=k, line=line: tuple(
                            self.seen(v) for v in self.key(info, k, scope, line)
                        )
                    )
                    site = self.site(line, "postcondition", "", self.file)
                    lines.append(t.Removes(site, name, at))
                    self.defines(line, name, read, False)
                    lines.append(t.Holds(site, self.seen(self.condition(gone, scope))))
                    self.removed.add(name)
                case m.CondWhen(condition=condition, conds=inner, line=line):
                    site = self.site(line, "when", "", self.file)
                    found, read = self.watched(
                        lambda condition=condition: self.seen(
                            self.condition(condition, scope)
                        )
                    )
                    outer = self.above
                    # The lowering writes no rule for a condition that never holds, so nothing depends on what such a condition reads.
                    self.above = outer or (read and not _never(found))
                    try:
                        inside = self.postconditions(
                            inner, scope, under, whole, indexed
                        )
                    finally:
                        self.above = outer
                    lines.append(t.Under(site, found, tuple(inside)))
                case m.CondAll(
                    var=var, collection=collection, where=where, conds=inner, line=line
                ):
                    site = self.site(line, "all", "", self.file)

                    def ranged(collection=collection, where=where, var=var, line=line):
                        items = self.seen(self.items(collection, scope, line))
                        each = scope.with_name(var, _item(items), self.each(items))
                        held = None
                        if where is not None and _item(items) != NOTHING:
                            held = self.seen(self.condition(where, each))
                        return items, each, held

                    (items, each, held), read = self.watched(ranged)
                    outer_above = self.above
                    self.above = outer_above or read
                    try:
                        inside = []
                        unread: tuple[Site, ...] = ()
                        if _item(items) != NOTHING:
                            inside = self.postconditions(
                                inner, each, True, whole, indexed
                            )
                        else:
                            unread = self.unread_sites(
                                inner, None, "postcondition", self.file
                            )
                    finally:
                        self.above = outer_above
                    lines.append(t.Each(site, var, items, held, tuple(inside), unread))
                case m.Cond(expr=expr, line=line):
                    site = self.site(line, "postcondition", "", self.file)
                    lines.append(t.Holds(site, self.seen(self.condition(expr, scope))))
                case _:
                    self.fail(
                        c.line, f"{_words(c)} as a postcondition does not lower yet"
                    )
        return lines

    def record_of(
        self, e: m.Expr, info: StateInfo, scope: _Scope, line: int, own: bool = False
    ) -> t.Value:
        """A value that a defining line gives as a record of a state, under a key that the line names or, with `own`, under its own."""
        v = self.value(e, scope)
        sort = t.sort_of(v)
        if sort.kind != "entity" or self.s.entity(sort) is not info.shape:
            self.fail(line, f"the value is not a record of {info.name}")
        self.shape(sort, self.file, line)
        # The line states every field of the record, and the lowering reads each where it writes it.
        form = self.form(v)
        declared = self.s.fields(sort, self.file, line)
        self.reads.read(v)
        if own:
            # A record without a key of its own stands under the key that its fields give, which the lowering reads first. It writes no field of a record that has no key.
            keys = [f.name for f in info.keys]
            for name in keys:
                self.stated(v, declared[name], line)
            if form is not None and any(
                self.never(form, name, self.file, line) for name in keys
            ):
                return v
        for name, _ in self.record_fields(info):
            self.stated(v, declared[name], line)
        return v

    def stated(self, node: t.Value | None, info: FieldInfo, line: int) -> None:
        """One field of a record that a line states, read as the lowering reads it: a choice between values that expressions build is read one value after the other."""
        match node:
            case None:
                return
            case t.If(then=then, otherwise=otherwise):
                self.stated(then, info, line)
                self.stated(otherwise, info, line)
                return
            case t.Coalesce(left=left, right=right):
                self.stated(left, info, line)
                self.stated(right, info, line)
                return
            case t.Let(body=body):
                self.stated(body, info, line)
                return
            case t.Call(written=written):
                self.stated(written, info, line)
                return
        form = self.form(node)
        name = info.name
        sort = t.sort_of(node)
        named = form is not None and (form.state is not None or form.structure)
        if sort.kind == "entity" and form is not None and not named:
            # A record that names no state is a record of the one state that holds its entity.
            self.s.state_of(sort, self.file, line)
        self.reading(node, name, line)
        if info.sort.kind in STORED:
            # The text of a stored struct or input holds each of its fields, so the line reads each where it writes it.
            outer, self.reader = self.reader, line
            try:
                for value in self.reads.holding(node, name):
                    if value is not None:
                        self.reads.compared(value, info.sort)
            finally:
                self.reader = outer
        if form is not None and info.decl.default is None and not info.sort.optional:
            self.valued(form, name, self.file, line)

    def parts(
        self, e: m.Expr, info: StateInfo, scope: _Scope, line: int
    ) -> list[t.Part]:
        """The parts of the set that `after.s == X` states, which `+` joins."""
        match e:
            case m.Arith(op="+", left=a, right=b):
                return [
                    *self.parts(a, info, scope, line),
                    *self.parts(b, info, scope, line),
                ]
            case m.SetLit(items=items):
                records = [
                    self.record_of(item, info, scope, line, True) for item in items
                ]
                return [t.Part(tuple(records))]
        items = self.seen(self.collection(e, scope, line))
        if _item(items) == NOTHING:
            # A side that holds no record states none.
            return []
        form = self.each(items)
        if form is not None and form.state != info.name:
            self.fail(line, f"the set does not hold records of {info.name}")
        return [t.Part((), items)]

    # The effects of an admitted attempt

    def effect_lines(self, effects, scope: _Scope) -> list[t.Effect | t.EffectEach]:
        found: list[t.Effect | t.EffectEach] = []
        for effect in effects:
            if isinstance(effect, m.EffectAll):
                site = self.site(effect.line, "all", "", self.file)
                items = self.seen(self.items(effect.collection, scope, effect.line))
                each = scope.with_name(effect.var, _item(items), self.each(items))
                where = None
                inner = []
                if _item(items) != NOTHING:
                    if effect.where is not None:
                        where = self.seen(self.condition(effect.where, each))
                    inner = self.effect_lines(effect.effects, each)
                found.append(t.EffectEach(site, effect.var, items, where, tuple(inner)))
            else:
                found.append(self.effect(effect, scope))
        return found

    def effect(self, effect: m.Effect, scope: _Scope) -> t.Effect:
        call = effect.call
        assert isinstance(call, m.Call)
        decl = self.s.c.lookup(call.name, self.file)
        assert decl is not None and isinstance(decl.obj, m.DescribedAction)
        params = decl.obj.params
        given = _placed(call.args, call.kwargs, params)
        site = self.site(effect.line, f"effect {call.name}", "", self.file)
        when = None
        if effect.when is not None:
            when = self.seen(self.condition(effect.when, scope))
        arguments = self.arguments_of(params, given, scope, effect.line)
        optional = tuple(self.s.sort(ref).optional for _, ref in params)
        return t.Effect(site, call.name, when, arguments, optional)

    def parameter_refinement(self, name: str, r: m.Require) -> t.Refinement:
        sort = self.s.sort(self.params[name])
        if sort.kind in ("set", "list", "struct", "input", "group"):
            self.fail(
                r.line, f"a refinement of the {sort.kind} {name} does not lower yet"
            )
        self.without_arguments(r.code, self.file)
        return self.argument_rule(
            (name,), sort, r.expr, r.code.name, r.line, self.file, name
        )

    def argument_rule(
        self,
        path: tuple[str, ...],
        sort: Sort,
        expr: m.Expr,
        code: str,
        line: int,
        origin: str,
        subject: str,
    ) -> t.Refinement:
        """A refinement of the value of an argument, which `value` names. It applies only where the argument is given."""
        state = None
        if sort.kind == "entity":
            # An argument refers to a record of the state before the event.
            state = self.s.state_of(sort, origin, line).name
        self.s.column(sort, origin, line)
        named = PLAIN if state is None else _Form(state=state)
        scope = _Scope(origin, {"value": sort}, forms={"value": named})
        site = self.site(line, f"refinement of {subject}", code, origin)
        condition = self.seen(self.condition(expr, scope))
        return t.Refinement(site, path, sort, state, condition)

    def refinements(self, param: str, ref: m.TypeRef) -> list[t.Line]:
        sort = self.s.sort(ref)
        lines: list[t.Line] = []
        if sort.kind in COLLECTIONS or sort.kind == "enum":
            lines += self.item_rules(
                (param,), None, sort, ref.file or self.file, ref.line
            )
        if sort.kind in ("input", "struct"):
            lines += self.structure_refinements(
                (param,), sort, ref.file or self.file, ref.line
            )
        if sort.kind == "struct":
            lines += self.struct_rules((param,), sort)
        return lines

    def item_rules(
        self,
        path: tuple[str, ...],
        owner: Sort | None,
        sort: Sort,
        file: str,
        line: int,
    ) -> list[t.Line]:
        """The rules of each item of a list or a set that an attempt gives, which refuse an item that breaks one with its code (§4.6)."""
        ruled = self.ruled(sort, file, line)
        if ruled is None:
            return []
        # `vard check` refuses a refinement without a code that an argument holds (§4.6).
        assert all(rule.site.code for rule in t.ruled_lines(ruled))
        return [t.ItemRules(path, owner, sort, ruled)]

    def struct_rules(self, path: tuple[str, ...], sort: Sort) -> list[t.Line]:
        """The rules of a struct that an argument is, or that a field of a struct, an input, or a field group of an argument holds at any depth, which apply where that value is given. Each line reads as the declaration of its struct does: in the struct's file, with the fields of the struct as those of the value."""
        shape = self.s.struct(sort)
        if shape is None or not shape.requires:
            return []
        c = self.s.c
        origin = c.origin[id(shape)]
        env: dict = {f.name: f.type for f in shape.fields}
        names: dict[str, Sort | _Later] = {
            f.name: _Later(
                m.Path((*path, f.name), f.line), self.scope, self.s.sort(f.type)
            )
            for f in shape.fields
        }
        scope = _Scope(origin, names)
        lines: list[t.Line] = []
        for r in shape.requires:
            assert isinstance(r, m.Require)  # the check reports any other line
            others = [o for o in shape.requires if o is not r]
            outer = c.established(others, env) - c.guards(r.expr, env)
            # The line says nothing where the value is not given.
            given = (
                t.Param(path[0], sort, r.line)
                if len(path) == 1
                else self.seen(self.value(m.Path(path, r.line), self.scope))
            )
            reads = (
                given,
                *self.outer_reads(r.expr, outer, env, scope),
            )
            self.without_arguments(r.code, origin)
            site = self.site(r.line, f"rule of {shape.name}", r.code.name, origin)
            condition = self.seen(self.condition(r.expr, scope))
            lines.append(t.Require(site, reads, condition))
        return lines

    def structure_refinements(
        self,
        path: tuple[str, ...],
        sort: Sort,
        file: str,
        line: int,
        around: frozenset[tuple[str, str]] = frozenset(),
    ) -> list[t.Line]:
        """The refinements of the fields of an input or struct argument at a path, and of the structures and the field groups nested in it. A structure is known by its name and the file that declares it, as two files may declare one name."""
        param = ".".join(path)
        fields = self.s.fields(sort, file, line)
        around = around | {(sort.name, sort.file)}
        lines: list[t.Line] = []
        for f in fields.values():
            if f.sort.kind not in PARTS:
                continue
            if (f.sort.name, f.sort.file) in around:
                raise CompileError(
                    f.file,
                    f.decl.line,
                    f"the recursive structure {f.sort.name} does not lower yet",
                )
            where = f.decl.type.file or f.file
            lines += self.structure_refinements(
                (*path, f.name), f.sort, where, f.decl.line, around
            )
            lines += self.struct_rules((*path, f.name), f.sort)
        for f in fields.values():
            if f.sort.kind in COLLECTIONS or f.sort.kind == "enum":
                where = f.decl.type.file or f.file
                lines += self.item_rules(
                    (*path, f.name), sort, f.sort, where, f.decl.line
                )
        rules: list[tuple[str, m.Expr, str | None, int, str]] = []
        for f in fields.values():
            if f.decl.refinement is not None:
                code = f.decl.refusal.name if f.decl.refusal is not None else None
                self.without_arguments(f.decl.refusal, f.file)
                rules.append((f.name, f.decl.refinement, code, f.decl.line, f.file))
        for name, r, origin in self.s.refinements(sort):
            if name in fields:
                self.without_arguments(r.code, origin)
                rules.append((name, r.expr, r.code.name, r.line, origin))
        for name, expr, code, at, origin in rules:
            # `vard check` refuses a refinement without a code that an argument holds (§4.6).
            assert code is not None, (origin, at)
            info = fields[name]
            if info.sort.kind in COLLECTIONS:
                self.fail(
                    at,
                    f"a refinement of the {info.sort.kind} {name} does not lower yet",
                    origin,
                )
            lines.append(
                self.argument_rule(
                    (*path, name), info.sort, expr, code, at, origin, f"{param}.{name}"
                )
            )
        return lines

    def outer_reads(
        self,
        e: m.Expr,
        outer: set[str],
        env: dict | None = None,
        scope: _Scope | None = None,
    ) -> tuple[t.Value, ...]:
        """The reads in e that other lines establish: the line says nothing while one of them is missing."""
        env = self.env if env is None else env
        scope = self.scope if scope is None else scope
        names_state = partial(self.names_state, scope=scope)
        parts = application.outer_parts(e, outer, env, names_state)
        return tuple(self.seen(self.value(part, scope)) for part in parts)

    def requirements(self, constraints, guarded: set[str]) -> list[t.Line]:
        """The requirements of one scope. Each reads as present what the other unconditional requirements of its scope establish, and what an enclosing `when` and its scope establish (§5.3)."""
        c = self.s.c
        scope = self.scope
        unconditional = [r for r in constraints if isinstance(r, m.Require)]
        lines: list[t.Line] = []
        for r in constraints:
            others = [o for o in unconditional if o is not r]
            established = c.established(others, self.env) | guarded
            match r:
                case m.Require(expr=expr, code=code, line=line):
                    outer = established - c.guards(expr, self.env)
                    site = self.site(line, "requirement", code.name, self.file)
                    reads = (
                        *self.outer_reads(expr, outer),
                        *self.argument_reads(code, established),
                    )
                    condition = self.seen(self.condition(expr, scope))
                    arguments = self.code_arguments(code, scope, line)
                    lines.append(t.Require(site, reads, condition, arguments))
                case m.RequireWhen(condition=condition, constraints=inner, line=line):
                    outer = established - c.guards(condition, self.env)
                    site = self.site(line, "when", "", self.file)
                    reads = self.outer_reads(condition, outer)
                    found = self.seen(self.condition(condition, scope))
                    known = established | c.guards(condition, self.env)
                    nested = tuple(self.requirements(inner, known))
                    lines.append(t.When(site, reads, found, nested))
                case m.RequireAll():
                    lines.append(self.require_all(r, established))
        return lines

    def require_all(self, r: m.RequireAll, established: set[str]) -> t.RequireAll:
        """`all x in s [where c]: p, ... else CODE`: each p holds for each item."""
        if r.collection is None:
            self.fail(r.line, "`all` in a requirement ranges over a collection")
        c = self.s.c
        scope = self.scope
        site = self.site(r.line, "requirement", r.code.name, self.file)
        expressions = [r.collection, *filter(None, [r.where]), *r.predicates]
        outer = set(established) - {r.var}
        for e in expressions:
            outer -= c.guards(e, self.env)
        known = {k for k in outer if not k.startswith(f"{r.var}.")}
        reads = tuple(
            read for e in expressions for read in self.outer_reads(e, known)
        ) + self.argument_reads(r.code, established)
        items = self.seen(self.items(r.collection, scope, r.line))
        each = scope.with_name(r.var, _item(items), self.each(items))
        where = None
        predicates = ()
        if _item(items) != NOTHING:
            # A collection of `[]` and `{}` alone holds no item, so the lines that read one never run.
            if r.where is not None:
                where = self.seen(self.condition(r.where, each))
            predicates = tuple(self.seen(self.condition(p, each)) for p in r.predicates)
        # The arguments read the names of the event, and not the item (§4.11).
        arguments = self.code_arguments(r.code, scope, r.line)
        return t.RequireAll(site, reads, r.var, items, where, predicates, arguments)

    def argument_reads(self, code: m.CodeRef, established: set[str]) -> tuple:
        """The reads in the arguments of a code that other lines establish."""
        return tuple(
            read for arg in code.args for read in self.outer_reads(arg, established)
        )

    def code_arguments(
        self, code: m.CodeRef, scope: _Scope, line: int
    ) -> tuple[t.Argument, ...]:
        """The arguments of the code that a requirement reports. A value prints by the type of the code's parameter."""
        if not code.args:
            return ()
        declared = self.s.c.scopes[self.file].codes[code.name]
        return self.arguments_of(declared.params, code.args, scope, line)

    def arguments_of(
        self,
        params,
        args: tuple[m.Expr, ...],
        scope: _Scope,
        line: int,
    ) -> tuple[t.Argument, ...]:
        """The arguments of a code or of an action, each by the type of its parameter."""
        found = []
        for (name, ref), arg in zip(params, args, strict=True):
            sort = self.s.sort(ref)
            if _spelled(sort):
                found.append(self.spelled_argument(name, sort, arg, scope, line))
                continue
            many = sort.kind == "set"
            values: tuple[t.Value, ...] = ()
            records = None
            kind = sort.kind
            if many and isinstance(arg, m.SetLit):
                read = [self.value(item, scope) for item in arg.items]
                forms = [self.anchored(v) for v in read]
                if read and not any(f is not None and f.structure for f in forms):
                    # A set of records that the line reads holds two of one identity as one, and errs where they differ (§5.1).
                    records = self.collection(arg, scope, line)
                else:
                    # A record that the line builds gives its identity alone.
                    values = tuple(self.member(v, scope, line) for v in read)
                    kind = t.sort_of(values[0]).kind if values else "text"
            elif many:
                records = self.collection(arg, scope, line)
                item = _item(records)
                if item.kind not in ("entity", NOTHING.kind):
                    self.fail(line, "a set of values does not lower yet")
                if item != NOTHING:
                    kind = self.identity_sort(item, line).kind
            else:
                values = (self.argument(arg, sort, scope, line),)
            if many and sort.item is not None:
                kind = self.identity_sort(sort.item, line).kind
            elif kind == "entity":
                kind = self.identity_sort(sort, line).kind
            form = kind if kind in (*NUMERIC, "bool", "json") else "text"
            found.append(t.Argument(name, form, many, values, records))
        arguments = tuple(found)
        self.reads.arguments(arguments)
        return arguments

    def spelled_argument(
        self, name: str, sort: Sort, arg: m.Expr, scope: _Scope, line: int
    ) -> t.Argument:
        """An argument of a code or of an effect that a reference or a call spells as a line writes the value: a struct, an input, a field group, a list, a set of values other than records, or a value of an enum with fields."""
        spelling = self.spelling(sort, scope.file, line, frozenset())
        if sort.kind in COLLECTIONS:
            node = self.items(arg, scope, line)
        else:
            node = self.value(arg, scope)
            if sort.kind in PARTS:
                # The call spells each field of the value, so the line reads each where it gives the value.
                outer, self.reader = self.reader, line
                try:
                    self.reads.compared(node, sort)
                finally:
                    self.reader = outer
        return t.Argument(name, t.SPELLED, False, (), None, sort, node, spelling)

    def spelling(
        self, sort: Sort, file: str, line: int, around: frozenset
    ) -> t.Spelling:
        """How a call spells a value of a sort, with the fields of every structure inside it noted for the evaluator, which reads them."""
        kind = sort.kind
        if kind in NUMERIC:
            return t.Spelling("number", kind)
        if kind in ("bool", "json"):
            return t.Spelling(kind)
        if kind == "entity":
            return self.spelling(self.identity_sort(sort, line), file, line, around)
        if kind in COLLECTIONS:
            assert sort.item is not None
            item = self.spelling(sort.item, file, line, around)
            return t.Spelling(kind, item=item)
        if kind == "enum" and sort.carrying:
            own = ("enum", sort.name, sort.file)
            if own in around:
                self.fail(line, f"the recursive enum {sort.name} does not lower yet")
            variants = tuple(
                (
                    value,
                    self.spelled_fields(
                        self.s.variant(sort, value), file, line, around | {own}
                    ),
                )
                for value in sort.carrying
            )
            return t.Spelling("enum", sort.name, variants=variants)
        if kind in PARTS:
            own = (kind, sort.name, sort.file)
            if own in around:
                self.fail(
                    line, f"the recursive structure {sort.name} does not lower yet"
                )
            fields = self.spelled_fields(sort, file, line, around | {own})
            return t.Spelling("struct", sort.name, fields, partial=sort.partial)
        return t.Spelling("text")

    def spelled_fields(
        self, sort: Sort, file: str, line: int, around: frozenset
    ) -> tuple[tuple[str, t.Spelling], ...]:
        self.shape(sort, file, line)
        return tuple(
            (f.name, self.spelling(f.sort, f.file, f.decl.line, around))
            for f in self.s.fields(sort, file, line).values()
        )

    def member(self, v: t.Value, scope: _Scope, line: int) -> t.Value:
        """A record of a set that a line writes out, by its identity."""
        sort = t.sort_of(v)
        if sort.kind != "entity":
            self.fail(line, "a set of values does not lower yet")
        return self.identity(v, sort, scope, line)

    def argument(self, e: m.Expr, sort: Sort, scope: _Scope, line: int) -> t.Value:
        """An argument of a code: a record by its identity, or a value."""
        v = self.value(e, scope)
        if sort.kind == "entity":
            return self.identity(v, sort, scope, line)
        # A structure, a list, and a set of values are spelled (`spelled_argument`), and a set of records is read by its identities.
        assert sort.kind not in (*PARTS, *COLLECTIONS), sort
        form = self.form(v)
        if sort.kind == "int" and form is not None and form.literal is not None:
            self.whole_number(v, scope.file, line)
        return self.fitted(v, sort, line)


class _Reads:
    """The host values that the lines of an event read, in the order in which the lines read them, so that a snapshot gives them. The pass has each part of a line read as soon as it has built the part.

    A line reads a value where it stands, with three exceptions, which are read only where something reads them: the value of a `let` name, an argument of a top-level `let`, and a field that a constructor or `with` gives, with the default of a field. A read of a top-level `let` is read as the lowering writes it for the line, with each argument in the place of its parameter, so the tree may hold a `Refused` in the place of an argument that the body does not read. A value that the pass could not build is refused where a line reads it, and so are a second host function of one name, the records of a second entity of one name that no state holds, an argument of a host function of records that has no one value, and a list or a set field that a line reads as a value where the value that holds it may give it an item.
    """

    def __init__(self, shapes: dict[tuple[str, str], t.Shape | None], label: str):
        self.shapes = shapes
        self.label = label
        # Each host value that is read, with the file that declares it and the first construct that read it, as a message names the construct.
        self.hosts: dict[str, tuple[str, str]] = {}
        # Each node that reads the records of an entity that no state holds, with the name and the shape of the entity and what refuses a second entity of the name.
        self.claims: dict[int, tuple[t.Value, str, object, t.Refused]] = {}
        self.stateless: dict[str, object] = {}
        # What builds the value of each field that a constructor or `with` names, by the identity of the node, and each value that a line built so.
        self.givens: dict[int, tuple[t.Value, dict[str, Callable[[], t.Value]]]] = {}
        self.again: dict[tuple[int, str], t.Value] = {}
        # The construct that reads now, as a message names it.
        self.reader = label
        # Whether a read has read the state after the event. An argument of a code or of an effect does not count: no line that states the state after depends on it.
        self.after = False
        # The state that the lines stand on that the pass reads now: an invariant and a refinement of a stored field are read on the state before an event and on the state after it, and a default that names a state alone reads that state.
        self.side = "before"

    def arguments(self, arguments: tuple[t.Argument, ...]) -> None:
        kept = self.after
        for argument in arguments:
            self.each(argument.values)
            self.read(argument.records)
            self.read(argument.whole)
        self.after = kept

    def each(self, nodes: Iterable[t.Value | None]) -> None:
        for node in nodes:
            self.read(node)

    def host(self, host: t.Reading, line: int) -> None:
        """A host value or function is read. A snapshot cannot tell two of one name apart, and `vard check` refuses two host values or two host functions of one name that the specification reads, and a host value and a host function of one name."""
        first = self.hosts.setdefault(host.name, (host.declared, self.reader))
        assert first[0] == host.declared, (host.file, line, host.name)

    def claim(self, node: t.Value) -> None:
        """The records of an entity that no state holds are read."""
        found = self.claims.get(id(node))
        if found is not None:
            _, name, shape, refused = found
            if self.stateless.setdefault(name, shape) is not shape:
                raise CompileError(refused.file, refused.line, refused.message)

    def read(self, node: t.Value | None) -> None:
        """A value is read. Of a value that an expression builds, only what holds it is read here: its fields are read by name."""
        if getattr(node, "when", None) == "after":
            self.after = True
        match node:
            case None:
                return
            case t.Refused(file=file, line=line, message=message):
                raise CompileError(file, line, message)
            case t.Let(body=body):
                self.read(body)
            case t.Call(written=written):
                self.read(written)
            case t.Host(host=host, line=line):
                self.host(host, line)
                self.read_arguments(node.arguments)
            case t.HostRecords(host=host, line=line):
                self.host(host, line)
                self.read_arguments(node.arguments)
                self.claim(node)
            case t.Records(host=host, line=line):
                if host is not None:
                    self.host(host, line)
                    self.claim(node)
            case t.Field(of=of, view=True):
                # A field group of a record has the fields of the record.
                self.read(of)
            case t.Field(of=of, name=name, sort=sort, filled=filled):
                self.read(of)
                whole = sort.kind == "set"
                refused = filled is not None and not self.unfilled(of, name, whole)
                # The lowering refuses a set before it reads what gives the field, and a list after.
                if filled is not None and refused and whole:
                    raise CompileError(filled.file, filled.line, filled.message)
                self.inside(of, name)
                if filled is not None and refused:
                    raise CompileError(filled.file, filled.line, filled.message)
            case t.Build(patches=patches, sort=sort):
                self.each(patches)
                if sort.kind == "input" and not sort.partial:
                    # Whether a complete input is there reads each field that it requires (§4.9).
                    shape = self.shapes.get(t.named(sort))
                    for declared in () if shape is None else shape.fields:
                        if declared.required:
                            self.inside(node, declared.name)
            case t.With(base=base, patches=patches):
                self.read(base)
                self.each(patches)
            case t.AsItem(of=of, sort=sort):
                self.read(of)
                if sort.kind in PARTS:
                    # The item holds every field of the structure, as `==` compares each.
                    self.compared(of, sort)
            case t.Changed(patch=patch, record=record):
                self.read(patch)
                self.read(record)
                # Each field that the patch may set is compared with that field of the record, and is read of the patch, as `==` reads the fields of both structures.
                self.compared(patch, t.sort_of(patch))
                self.compared(record, t.sort_of(patch))
            case t.Compare(op=op, left=left, right=right):
                self.read(left)
                self.read(right)
                if op in ("==", "!="):
                    # Two structures are equal where each of their fields is.
                    self.compared(left, t.sort_of(left))
                    self.compared(right, t.sort_of(right))
            case t.In(item=item):
                self.each(_parts(node))
                sort = t.sort_of(item)
                if sort.kind in PARTS:
                    # A structure is in a list or a set where it equals an item, field by field, as `==` compares.
                    self.compared(item, sort)
            case t.Sum(items=items) | t.Filter(items=items):
                self.read(items)
                self.each(_parts(node, ("items",)))
            case t.Some(items=items):
                self.read(items)
                self.read(node.where)
            case _:
                self.each(_parts(node))

    def inside(self, node: t.Value | None, name: str) -> None:
        """A field of a value that is read already is read: what the field of a value that an expression builds reads."""
        match node:
            case t.Build() | t.With():
                self.built(node, name)
            case t.Changed(patch=patch, record=record):
                self.inside(patch, name)
                self.inside(record, name)
            case t.If(then=then, otherwise=otherwise):
                self.inside(then, name)
                self.inside(otherwise, name)
            case t.Coalesce(left=left, right=right):
                self.inside(left, name)
                self.inside(right, name)
            case t.Let(body=body):
                self.inside(body, name)
            case t.Call(written=written):
                self.inside(written, name)
            case t.Field(of=of, view=True):
                self.inside(of, name)
            case t.Field(of=of, name=outer, sort=sort) if sort.kind in PARTS:
                for value in self.holding(of, outer, beside=True):
                    self.inside(value, name)

    def read_arguments(self, arguments: Iterable[t.Value]) -> None:
        """The arguments of a host value are read whole: the row of the value holds every field of a structure that an argument gives."""
        for argument in arguments:
            self.read(argument)
            sort = t.sort_of(argument)
            if sort.kind in PARTS:
                self.compared(argument, sort)

    def compared(self, node: t.Value, sort: Sort) -> None:
        """Each field of a structure that `==` compares is read, and each field of a structure that a field of it holds."""
        shape = self.shapes.get(t.named(sort))
        if shape is None:
            return
        for declared in shape.fields:
            self.inside(node, declared.name)
            if declared.sort.kind in PARTS:
                for value in self.holding(node, declared.name):
                    if value is not None:
                        self.compared(value, declared.sort)

    def holding(
        self,
        node: t.Value | None,
        name: str,
        beside: bool = False,
        leaf: bool = False,
    ) -> list[t.Value | None]:
        """The values that give a field of a value that holds a struct, an input, or a field group, once for each way that may give the field: what a constructor or `with` names for the field, with the default of the field where the value that it names may be missing, the value of a field group that holds it, what a patch that has the field gives it, or the default. With `beside`, the default of a field that a constructor or `with` names is a way too: the evaluator reads it beside what the line names, so its evaluation error counts. None stands for a way that no line builds: an argument, a value that no constructor or `with` builds, and `absent` of a field without a default. With `leaf`, the value that holds the field in such a way, as an argument or an item, stands for it in place of None."""
        match node:
            case t.Build() | t.With():
                groups = dict(node.groups)
                for given, value in reversed(node.named):
                    if given == name:
                        named = self.given(node, given, value)
                        default = self.default_of(node, name)
                        if named is None:
                            return [default]
                        if default is not None and (
                            beside or t.sort_of(named).optional
                        ):
                            return [named, default]
                        return [named]
                    if name in groups.get(given, ()):
                        return self.holding(
                            self.given(node, given, value), name, beside, leaf
                        )
                found: list[t.Value | None] = []
                for patch in reversed(node.patches):
                    if self.has(patch, name):
                        found.extend(self.holding(patch, name, beside, leaf))
                        if not t.sort_of(patch).partial:
                            return found
                if isinstance(node, t.With):
                    return found + self.holding(node.base, name, beside, leaf)
                if node.sort.partial:
                    # A patch that a constructor builds takes no default.
                    return [*found, None]
                return [*found, self.default_of(node, name)]
            case t.Changed(patch=patch):
                # `changed(p, r)` gives a field as `p` gives it.
                return self.holding(patch, name, beside, leaf)
            case t.If(then=then, otherwise=otherwise):
                branches = [b for b in (then, otherwise) if b is not None]
                return [
                    v for b in branches for v in self.holding(b, name, beside, leaf)
                ]
            case t.Coalesce(left=left, right=right):
                return self.holding(left, name, beside, leaf) + self.holding(
                    right, name, beside, leaf
                )
            case t.Let(body=body):
                return self.holding(body, name, beside, leaf)
            case t.Call(written=written):
                return self.holding(written, name, beside, leaf)
            case t.Field(of=of, view=True):
                return self.holding(of, name, beside, leaf)
            case t.Field(of=of, name=outer, sort=sort) if sort.kind in PARTS:
                return [
                    v
                    for value in self.holding(of, outer, beside, leaf)
                    for v in (
                        [None]
                        if value is None
                        else self.holding(value, name, beside, leaf)
                    )
                ]
        return [node if leaf else None]

    def ways(
        self, node: t.Value | None, name: str
    ) -> list[t.Value | None | _Ungiven | _Held]:
        """The ways that may give a field of a value that holds a struct, an input, or a field group, as `holding` gives them, without building a field that no line reads: what a constructor or `with` names for the field stands as the pass built it where the constructor stands, which reads nothing. `UNGIVEN` stands for a way that gives the field no value: `absent`, and an optional field without a default that a constructor leaves out. A way that takes the field from the value that holds it, as an argument or an item, stands as `_Held` of that value."""
        match node:
            case t.Refused():
                # What the pass refused gives the field what refuses it.
                return [node]
            case t.Build() | t.With():
                groups = dict(node.groups)
                for given, value in reversed(node.named):
                    if given == name:
                        default = self.default_of(node, name)
                        if value is None:
                            return [UNGIVEN if default is None else default]
                        if default is not None and t.sort_of(value).optional:
                            # A value that may be missing leaves the field to its default.
                            return [value, default]
                        return [value]
                    if name in groups.get(given, ()):
                        return [UNGIVEN] if value is None else self.ways(value, name)
                found: list[t.Value | None | _Ungiven | _Held] = []
                for patch in reversed(node.patches):
                    if self.has(patch, name):
                        found.extend(self.ways(patch, name))
                        if not t.sort_of(patch).partial:
                            return found
                if isinstance(node, t.With):
                    return found + self.ways(node.base, name)
                shape = self.shapes.get(t.named(node.sort))
                declared = next(
                    (f for f in shape.fields if f.name == name) if shape else iter(()),
                    None,
                )
                if node.sort.partial:
                    return [*found, None]
                if declared is not None and declared.default is not None:
                    return [*found, self.default(declared)]
                if declared is not None and declared.sort.optional:
                    return [*found, UNGIVEN]
                return [*found, None]
            case t.Changed(patch=patch):
                # `changed(p, r)` gives a field as `p` gives it.
                return self.ways(patch, name)
            case t.If(then=then, otherwise=otherwise):
                branches = [b for b in (then, otherwise) if b is not None]
                return [v for b in branches for v in self.ways(b, name)]
            case t.Coalesce(left=left, right=right):
                return self.ways(left, name) + self.ways(right, name)
            case t.Let(body=body):
                return self.ways(body, name)
            case t.Call(written=written):
                return self.ways(written, name)
            case t.Field(of=of, view=True):
                return self.ways(of, name)
            case t.Field(of=of, name=outer, sort=sort) if sort.kind in PARTS:
                return [
                    v
                    for value in self.ways(of, outer)
                    for v in (
                        [value]
                        if value is None or isinstance(value, (_Ungiven, _Held))
                        else self.ways(value, name)
                    )
                ]
            case None:
                return [None]
        return [_Held(node)]

    def sides(
        self, node: t.Value | None, name: str, form, alone: bool = False
    ) -> list[str]:
        """Where the record stands that a field of a value refers to, once for each way that gives the field a value: where the value that a constructor or `with` names for the field stands, with the default of the field beside it, before the event for a field that an argument gives, and on the side of the item for a field that an item of a list or a set gives. A field that nothing gives a value has none. `alone` leaves out the ways that give the field a record of a state, which holds its own side, and gives an empty side for an item that stands on no side."""
        whole = None if node is None else form(node)
        if whole is not None and whole.missing:
            # A value that no snapshot gives gives its field no record.
            return []
        match node:
            case t.Build() | t.With():
                shape = self.shapes.get(t.named(node.sort))
                declared = [f for f in shape.fields if f.name == name] if shape else []
                default = self.default(declared[0]) if declared else None
                under = None if default is None else form(default)
                # A default that no snapshot gives a value gives the field no record.
                gone = default is None or (under is not None and under.missing)
                fallback = [] if gone else _named(under, alone)
                groups = dict(node.groups)
                for given, value in reversed(node.named):
                    if given == name:
                        if value is None:
                            return fallback
                        under = form(self.given(node, given, value))
                        if under is not None and under.missing:
                            return fallback
                        return [*_named(under, alone), *fallback]
                    if name in groups.get(given, ()):
                        return self.sides(
                            self.given(node, given, value), name, form, alone
                        )
                found = []
                for patch in reversed(node.patches):
                    if self.has(patch, name):
                        # A patch gives the field where it stands: an argument before the event, and a patch that a line builds where what it gives the field stands. A complete one gives it always.
                        found.extend(self.sides(patch, name, form, alone))
                        if not t.sort_of(patch).partial:
                            return found
                if isinstance(node, t.With):
                    return found + self.sides(node.base, name, form, alone)
                if node.sort.partial:
                    # A patch that a line builds takes no default.
                    return found
                return found + fallback
            case t.Changed(patch=patch):
                return self.sides(patch, name, form, alone)
            case t.If(then=then, otherwise=otherwise):
                branches = [b for b in (then, otherwise) if b is not None]
                return [
                    side for b in branches for side in self.sides(b, name, form, alone)
                ]
            case t.Coalesce(left=left, right=right):
                return self.sides(left, name, form, alone) + self.sides(
                    right, name, form, alone
                )
            case t.Let(body=body):
                return self.sides(body, name, form, alone)
            case t.Call(written=written):
                return self.sides(written, name, form, alone)
            case t.Field(of=of, view=True):
                return self.sides(of, name, form, alone)
            case t.Field(of=of, name=outer, sort=sort) if sort.kind in PARTS:
                # A way that no line builds gives the field as the value that holds it, as an argument or an item, holds it.
                values = self.holding(of, outer, leaf=True)
                found = [
                    s
                    for v in values
                    if v is not None
                    for s in self.sides(v, name, form, alone)
                ]
                return found + (["before"] if None in values else [])
        under = None if node is None else form(node)
        if under is not None and under.part:
            # An item names the record by its identity alone, on the side of the record or the argument that holds it.
            return [under.side or ("" if alone else "before")]
        if alone and under is not None and under.state is not None:
            # A record of a state holds its own side.
            return []
        if under is not None and under.when == MIXED:
            return ["before", "after"]
        return ["after" if under is not None and under.when == "after" else "before"]

    def default(self, declared: t.Stored) -> t.Value | None:
        """The default of a field as the lines read it that the pass reads now."""
        return declared.after if self.side == "after" else declared.default

    def default_of(self, node: t.Build | t.With, name: str) -> t.Value | None:
        """The default of a field of a value that a constructor or `with` builds, as `default` gives it, or None for a field without one."""
        shape = self.shapes.get(t.named(node.sort))
        declared = next(
            (f for f in shape.fields if f.name == name) if shape else iter(()), None
        )
        return None if declared is None else self.default(declared)

    def unfilled(self, node: t.Value | None, name: str, whole: bool) -> bool:
        """Whether a list or a set field of a value has no item, whichever way gives the value: each constructor or `with` that may give it states `{}` or `[]` for the field, states `absent` for a field whose default has no item, takes it from a field group that does, or leaves it to a base that does or to a default without an item, with no patch that has the field. Such a field is there where the value is (§4.4). `whole` says that the field is a set: a constructor that names a set neither as `{}` nor as `absent`, or that has a patch with it and does not name it, gives no such value, whatever field group it names."""
        match node:
            case t.Build() | t.With():
                patched = any(self.has(p, name) for p in node.patches)
                own = isinstance(node, t.Build) and node.sort.partial
                stated = [value for given, value in node.named if given == name]
                if whole and (not _no_items(stated[-1]) if stated else patched):
                    return False
                groups = dict(node.groups)
                for given, value in reversed(node.named):
                    if given == name:
                        # A field that the line gives `absent` takes its default, in a patch too.
                        if value is None:
                            return self.empty_default(node, name)
                        return _no_items(value)
                    if name in groups.get(given, ()):
                        return self.unfilled(value, name, whole)
                if patched:
                    return False
                if isinstance(node, t.With):
                    return self.unfilled(node.base, name, whole)
                # A patch that a constructor builds leaves the field unset: it holds no item and takes no default.
                return own or self.empty_default(node, name)
            case t.If(then=then, otherwise=otherwise):
                branches = [b for b in (then, otherwise) if b is not None]
                return all(self.unfilled(b, name, whole) for b in branches)
            case t.Coalesce(left=left, right=right):
                sides = (left, right)
                return all(self.unfilled(side, name, whole) for side in sides)
            case t.Let(body=body):
                return self.unfilled(body, name, whole)
            case t.Call(written=written):
                return self.unfilled(written, name, whole)
            case t.Field(of=of, view=True):
                return self.unfilled(of, name, whole)
            case t.Field(of=of, name=outer, sort=sort) if sort.kind in PARTS:
                # A structure that a field of a built value holds: each value that a line gives the field leaves the field without an item.
                values = self.holding(of, outer)
                return all(
                    v is not None
                    and not isinstance(v, t.Refused)
                    and self.unfilled(v, name, whole)
                    for v in values
                )
        return False

    def empty_default(self, node: t.Build | t.With, name: str) -> bool:
        """Whether the default of a list or a set field of a value that a constructor or `with` builds has no item."""
        shape = self.shapes.get(t.named(node.sort))
        found = [f.default for f in shape.fields if f.name == name] if shape else []
        return not found or _no_items(found[0])

    def given(self, node: t.Value, name: str, value: t.Value | None) -> t.Value | None:
        """What a constructor or `with` gives a field, built where a line reads the field, as the lowering writes it there: what refuses it is raised here, in the order of the line, and its host values are read here. Each field is built so once."""
        _, builds = self.givens.get(id(node), (None, {}))
        build = builds.get(name)
        if build is None:
            return value
        key = (id(node), name)
        if key not in self.again:
            self.again[key] = build()
        return self.again[key]

    def has(self, patch: t.Value, name: str) -> bool:
        """Whether the input of a patch has a field."""
        patched = self.shapes.get(t.named(t.sort_of(patch)))
        return patched is not None and any(f.name == name for f in patched.fields)

    def built(self, node: t.Build | t.With, name: str) -> None:
        """A field of a value that a constructor or `with` gives: the last field that names it, with its default; else the patches, from the last one to the first complete one; else the base or the default."""
        shape = self.shapes.get(t.named(node.sort))
        fields = {f.name: f for f in shape.fields} if shape is not None else {}
        declared = fields.get(name)
        groups = dict(node.groups)
        for given, value in reversed(node.named):
            if given == name:
                if declared is not None:
                    self.read(self.default(declared))
                self.read(self.given(node, given, value))
                return
            if name in groups.get(given, ()):
                # The evaluator reads the default of a list or a set field that a field group gives too, so its evaluation error counts; it reads no default of a field of a single value there.
                if declared is not None and declared.sort.kind in COLLECTIONS:
                    self.read(self.default(declared))
                value = self.given(node, given, value)
                self.read(value)
                self.inside(value, name)
                return
        for patch in reversed(node.patches):
            if not self.has(patch, name):
                continue
            # The evaluator reads the field of each patch that has it, back to a complete one: a patch that a line builds reads what it gives the field.
            self.inside(patch, name)
            if not t.sort_of(patch).partial:
                return
        if isinstance(node, t.With):
            self.inside(node.base, name)
        elif declared is not None and not node.sort.partial:
            # A patch that a constructor builds takes no default.
            self.read(self.default(declared))


def _defaulted(node: t.Value, name: str) -> bool:
    """Whether nothing but its default gives a field of a value that a constructor builds: no patch, no field that names it, and no field group that holds it."""
    if not isinstance(node, t.Build) or node.patches:
        return False
    groups = dict(node.groups)
    return all(
        given != name and name not in groups.get(given, ()) for given, _ in node.named
    )


def _named(form: _Form | None, alone: bool) -> list[str]:
    """Where a record stands that a value names, as `_side` gives it, or nothing where `alone` asks for a record named by its identity alone and the value is a record of a state."""
    if alone and form is not None and form.state is not None:
        return []
    return [_side(form)]


def _side(form: _Form | None) -> str:
    """Where a record stands that a value names, which is before the event for a value that names none."""
    return form.when if form is not None and form.state is not None else "before"


def _parts(node: object, but: tuple[str, ...] = ()) -> list[t.Value]:
    """The values that a node holds, each field in its turn."""
    found: list = []
    if not dataclasses.is_dataclass(node):
        return found
    for f in dataclasses.fields(node):
        held = getattr(node, f.name)
        if f.name in but or isinstance(held, (str, int, Sort, Fraction)):
            continue
        if isinstance(held, tuple):
            found += [item for item in held if dataclasses.is_dataclass(item)]
        elif dataclasses.is_dataclass(held):
            found.append(held)
    return found


def _placed(args: tuple, kwargs: tuple, params) -> tuple:
    """The arguments of a call in the order of its parameters: those that it gives by position, then those that it gives as `name: value`. The check has seen that the call gives every parameter once."""
    named = dict(kwargs)
    return (*args, *(named[name] for name, _ in params[len(args) :]))


# The item that `"name" in items` reads, by a name that no model can write.
EACH = "the item"


def _names(v: t.Value) -> bool:
    """Whether a value is the name of a value of an enum, as a text literal writes it, or a choice between such names and `absent`, of which a branch that never runs is gone."""
    match v:
        case t.Constant(value=str()):
            return True
        case t.If(then=a, otherwise=b) | t.Coalesce(left=a, right=b):
            given = [x for x in (a, b) if x is not None and not _absent(x)]
            return bool(given) and all(_names(x) for x in given)
    return False


def _absent(v: t.Value) -> bool:
    return isinstance(v, t.Constant) and v.value is None


def _tag(v: t.Value, line: int) -> t.Value:
    """A value of an enum whose values carry fields, as the name of its value alone, also where a choice gives it beside a name; any other value as it is."""
    match v:
        case t.If(then=a, otherwise=b) if _carries(v):
            tagged = (None if x is None else _tag(x, line) for x in (a, b))
            then, otherwise = tagged
            return dataclasses.replace(
                v, then=then, otherwise=otherwise, sort=Sort("text", v.sort.optional)
            )
        case t.Coalesce(left=a, right=b) if _carries(v):
            right = None if b is None else _tag(b, line)
            sort = Sort("text", v.sort.optional)
            return dataclasses.replace(v, left=_tag(a, line), right=right, sort=sort)
    sort = t.sort_of(v)
    if not sort.carrying:
        return v
    return t.Tag(v, Sort("text", sort.optional), line)


def _carries(v: t.Value | None) -> bool:
    """Whether a value, or a branch of a choice that gives it, is a value of an enum whose values carry fields."""
    match v:
        case None:
            return False
        case t.If(then=a, otherwise=b) | t.Coalesce(left=a, right=b):
            return _carries(a) or _carries(b)
    return bool(t.sort_of(v).carrying)


def _chosen(sorts: list[Sort]) -> Sort:
    """The sort of a value that is one of values of these sorts: a name of an enum is a text, so the enum decides the sort where a value of it stands beside names; else the first."""
    return next((s for s in sorts if s.kind == "enum"), sorts[0])


def _of_patch(v: t.Value | None) -> bool:
    """Whether a way of a value gives a field group of a patch."""
    match v:
        case t.If(then=a, otherwise=b) | t.Coalesce(left=a, right=b):
            return _of_patch(a) or _of_patch(b)
        case t.Call(written=written):
            return _of_patch(written)
        case t.Field(of=of):
            return t.sort_of(of).partial
    return False


def _field_of(e: m.Expr, name: str, line: int) -> m.Expr:
    """A read of the field `name` of the value that an expression gives."""
    match e:
        case m.Path(names=names):
            return m.Path((*names, name), line)
        case m.Select(base=base, names=names):
            return m.Select(base, (*names, name), line)
    return m.Select(e, (name,), line)


def _may_be_missing(value: t.Value) -> bool:
    """Whether a value may be missing where a line reads it: a value of an optional sort, a field of a patch, which leaves out the fields that it does not set, and a value that one of its ways gives such a value, as a branch of `if`, the right side of `??`, a `let`, a definition, or a part of a join."""
    if t.sort_of(value).optional:
        return True
    match value:
        case t.Field(of=of):
            return t.sort_of(of).partial
        case t.If(then=then, otherwise=otherwise):
            return any(v is None or _may_be_missing(v) for v in (then, otherwise))
        case t.Coalesce(right=right):
            return right is not None and _may_be_missing(right)
        case t.Let(body=body) | t.Call(written=body) | t.Convert(of=body):
            return _may_be_missing(body)
        case t.Joined(left=left, right=right):
            return _may_be_missing(left) or _may_be_missing(right)
        case t.Distinct(items=items) | t.Filter(items=items):
            return _may_be_missing(items)
    return False


def _maybe(sort: Sort, *of: t.Value | bool) -> Sort:
    """A sort as the sort of a value that is missing where one of the given values is, or where a flag says so."""
    missing = any(v if isinstance(v, bool) else t.sort_of(v).optional for v in of)
    return dataclasses.replace(sort, optional=missing)


def _never(condition: t.Value) -> bool:
    """Whether the words of a condition show that it never holds: `false`, an `and` with such an operand, an `or` of such operands, a definition with parameters whose body is one, and `some` whose `where` is one. A comparison that never holds, such as `{} != {}`, is none of them: the pass computes no value."""
    match condition:
        case t.Constant(value=False):
            return True
        case t.All(conditions=conditions):
            return any(_never(c) for c in conditions)
        case t.Any(conditions=conditions):
            return bool(conditions) and all(_never(c) for c in conditions)
        case t.Call(definition=definition) if definition.params:
            return _never(definition.body)
        case t.Some(where=where) if where is not None:
            return _never(where)
    return False


def _no_items(value: t.Value | None) -> bool:
    """Whether what a constructor or `with` states for a list or a set field is `absent` or `{}`."""
    return value is None or (isinstance(value, t.Listed) and not value.items)


def _record_set(sort: Sort) -> bool:
    """Whether a sort is a set of records, which a line reads only through its items."""
    return sort.kind == "set" and sort.item is not None and sort.item.kind == "entity"


def _sources(v: t.Value) -> list[t.Value]:
    """The values that a list or a set is made of: each branch of `if` and `??`, each side of `+`, the items that `set(...)` and a filter read, and the body of a `let`. The sort of a choice or a join is that of one side, and the sort of the call of a definition that of its parameter, so each source is read for its own sort."""
    match v:
        case t.If(then=a, otherwise=b) | t.Coalesce(left=a, right=b):
            return [s for side in (a, b) if side is not None for s in _sources(side)]
        case t.Joined(left=a, right=b):
            return _sources(a) + _sources(b)
        case t.Distinct(items=items) | t.Filter(items=items):
            return _sources(items)
        case t.Call(written=written):
            return _sources(written)
        case t.Let(body=body):
            return _sources(body)
    return [v]


def _item(collection: t.Value) -> Sort:
    """The sort of the items of a collection."""
    item = t.sort_of(collection).item
    assert item is not None
    return item


def _empty_set(e: m.Expr) -> bool:
    return isinstance(e, m.SetLit) and not e.items


def _words(e: object) -> str:
    """What an expression is called in a message."""
    match e:
        case m.Call(name=name):
            return f"the call of {name}"
        case m.Path(names=names):
            return f"`{'.'.join(names)}`"
    return EXPRESSION_WORDS.get(type(e), "this expression")


def _spelled(sort: Sort) -> bool:
    """Whether a reference to a code or a call of an effect spells an argument of this sort as a line writes it: a struct, an input, a field group, a list, a set of values other than records, or a value of an enum with fields."""
    if sort.kind in PARTS or sort.kind == "list" or sort.carrying:
        return True
    return sort.kind == "set" and sort.item is not None and sort.item.kind != "entity"
