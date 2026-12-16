"""The declarations of a checked application model, resolved: the sort of each type, the fields of each structure, the states in force with their keys, and the codes in their order of precedence. A snapshot reader, a plugin, and each command that judges an attempt read them here.

The module also holds what reads the effects and the arguments of codes out of the rows that a program gives, as calls in the form of a scenario and as values in the form of a snapshot.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from vard import application
from vard import model as m
from vard.decimals import parse
from vard.parse import CompileError

if TYPE_CHECKING:
    from vard.asked import Asked

SCALAR_KINDS = {"int", "bool", "text", "decimal", "date", "timestamp", "json"}
NUMERIC = {"int", "decimal"}
# The kinds of an item that a program holds as one value, which it does not read into.
WHOLE = ("struct", "input", "group", "list", "set")
# A stored field of these kinds holds its value as one, as an item of a list does.
STORED = ("struct", "input")


def literal(e: m.Expr) -> bool:
    """Whether a default is a value that a reader of a snapshot writes: a text, a number, a truth value, or a list or a set of them."""
    match e:
        case m.Str() | m.Int() | m.Bool() | m.Dec():
            return True
        case m.Neg(expr=m.Int() | m.Dec()):
            return True
        case m.ListLit(items=items) | m.SetLit(items=items):
            return all(literal(item) for item in items)
    return False


OPEN_DOMAIN = "open"  # the domain of a host parameter whose values no snapshot can list
# What a field is that stops the read of a struct that a host value gives.
UNHELD = {
    "struct": "a struct",
    "input": "an input",
    "group": "a field group",
    "list": "a list",
}


@dataclass(frozen=True)
class Sort:
    """A resolved type: aliases followed, declarations named."""

    kind: str  # a scalar kind, enum, entity, struct, input, group, list, or set
    optional: bool = False
    name: str = ""  # the enum, shape, input, or `Shape.group`
    values: tuple[str, ...] = ()  # an enum's values
    precision: int | None = None
    scale: int | None = None
    item: Sort | None = None
    partial: bool = False  # an input that is a patch
    carrying: tuple[str, ...] = ()  # of an enum: its values that carry fields
    # Of a text: the N of its `text(N)`, its own or its alias's. A value of one sort may be given to the other, so equality leaves it out.
    length: int | None = field(default=None, compare=False)
    # The file that declares a shape, an input, or a group, where its name resolves.
    # Two sorts of one name are one sort, so equality leaves it out.
    file: str = field(default="", compare=False)


@dataclass(frozen=True)
class FieldInfo:
    """A field of a shape, an input, or a group, with its canonical declaration."""

    name: str
    sort: Sort
    decl: m.AppField
    file: str  # the file that declares it


@dataclass(frozen=True)
class StateInfo:
    name: str
    shape: m.Shape
    keys: tuple[m.AppField, ...]  # the fields of a record's key, in declared order

    @property
    def composite(self) -> bool:
        return len(self.keys) > 1

    @property
    def identity(self) -> m.AppField:
        """The field of a key with one field."""
        assert not self.composite, self.name
        return self.keys[0]


class Schema:
    """The declarations of a checked model, resolved for the pass and for snapshots."""

    def __init__(self, model: application.Model, scenarios: bool = False):
        diagnostics, self.c = application.analyze(model)
        if diagnostics:
            d = diagnostics[0]
            raise CompileError(d.file, d.line, f"the model does not check: {d.message}")
        self.model = model
        self.entry = model.entry
        self.cache: dict[tuple[str, str, str], dict[str, FieldInfo]] = {}
        # Each enum whose values carry fields, with what refuses its values, by its name and file.
        self.enums: dict[tuple[str, str], CompileError | None] = {}
        self.checking: set[tuple[str, str]] = set()
        # The specification of the entry: an import brings no states, events, or codes
        # beyond the names it adds and what their rules read.
        force = application.in_force(self.c, scenarios)
        self.events_in_force = force.events
        self.states_in_force = force.states
        ranked = set(self.c.chain_files(model.entry))
        for file in force.files:
            ranked.update(self.c.chain_files(file))
        for event in force.events.values():
            found = self.contract_of(event)
            if found is not None:
                ranked.update(self.c.chain_files(found[0]))
        self.codes = [
            code for p, f in model.files.items() if p in ranked for code in f.codes
        ]
        self.ranks = {code.name: rank for rank, code in enumerate(self.codes, 1)}
        self.states: dict[str, StateInfo] = {}
        for path, source in model.files.items():
            for state in source.states:
                if id(state) in force.states:
                    # A program and a snapshot know a state by its name, so
                    # `vard check` refuses two of one name in force.
                    assert state.name not in self.states, state.name
                    self.states[state.name] = self._state(state, path)

    def broken_sections(
        self, event: m.AppEvent, file: str, state: m.State
    ) -> frozenset[str]:
        """The names of the sections `transition NAME:` of a state that an event of
        `file` names with `breaks` (§4.11). The state is the declaration that the
        name denotes in the event's file, not a state of the same name elsewhere."""
        named = set()
        for b in event.breaks:
            decl = self.c.lookup(b.state, file)
            if decl is not None and decl.obj is state:
                named.add(b.name)
        return frozenset(named)

    def contract_of(self, event: m.AppEvent) -> tuple[str, m.AppContract] | None:
        """The contract that lists an event, with its file."""
        contract = self.c.governing.get(id(event))
        for path, source in self.model.files.items():
            if contract is not None and source.contract is contract:
                return path, contract
        return None

    def codes_of(self, event: m.AppEvent, file: str) -> list[m.ModelCode]:
        """The codes that an event reports, in their order of precedence: those of its
        chain and of its contract's (docs/language-reference.md §2.2). A code of a file that
        imports the event, even of the same name, is another code."""
        files = set(self.c.chain_files(file))
        found = self.contract_of(event)
        if found is not None:
            files.update(self.c.chain_files(found[0]))
        return [
            code for p, f in self.model.files.items() if p in files for code in f.codes
        ]

    def parents_of(self, event: m.AppEvent) -> dict[str, str | None]:
        """The actors of an event's contract, each with the actor it is a kind of."""
        found = self.contract_of(event)
        actors = found[1].actors if found is not None else ()
        return {name: parent for name, parent, _ in actors}

    def kinds_of(self, actor: str, parents: dict[str, str | None]) -> list[str]:
        """The actor and every actor it is a kind of."""
        found = [actor]
        while (parent := parents.get(found[-1])) is not None:
            found.append(parent)
        return found

    def _state(self, state: m.State, path: str) -> StateInfo:
        t = state.type
        if t.name != "set" or t.item is None:
            raise CompileError(
                path, state.line, f"state {state.name}: only a set[T] state lowers yet"
            )
        shape = self.c.resolve(t.item)
        if not isinstance(shape, m.Shape) or not shape.is_entity:
            raise CompileError(
                path, state.line, f"state {state.name}: a set holds entities"
            )
        identities = [f for f in shape.fields if f.identity]
        if not identities:
            raise CompileError(
                path,
                shape.line,
                f"entity {shape.name} needs an identity field to key a set",
            )
        return StateInfo(state.name, shape, tuple(identities))

    def entity(self, sort: Sort) -> m.Shape | None:
        """The declaration of the entity that a sort names. Two files may each
        declare an entity of one name, so the declaration tells the entity, and its
        name does not."""
        assert sort.file, f"the sort {sort.name} names no file"
        decl = self.c.lookup(sort.name, sort.file)
        return decl.obj if decl is not None and isinstance(decl.obj, m.Shape) else None

    def holding(self, sort: Sort) -> list[StateInfo]:
        """The states that hold records of an entity."""
        shape = self.entity(sort)
        return [s for s in self.states.values() if s.shape is shape]

    def state_of(self, sort: Sort, file: str, line: int) -> StateInfo:
        """The one state that holds records of an entity."""
        found = self.holding(sort)
        if len(found) != 1:
            raise CompileError(file, line, f"no single state holds {sort.name} records")
        return found[0]

    def records_of(self, sort: Sort, file: str, line: int) -> StateInfo:
        """The form of whole records of an entity, as a host value or a response
        field holds them: that of the one state that holds the entity. No state need
        hold it: a whole record carries every field it stores, so the entity alone
        gives the form, under the entity's name. A value that refers to a record
        still needs the state that holds it (`state_of`)."""
        entity = sort.name
        shape = self.entity(sort)
        if self.holding(sort) or shape is None:
            return self.state_of(sort, file, line)
        keys = tuple(f for f in shape.fields if f.identity)
        if not keys:
            raise CompileError(
                sort.file,
                shape.line,
                f"entity {entity} needs an identity field to key a set",
            )
        # A relation holds these records under the entity's name, as it holds the
        # records of a state under the state's.
        if entity in self.states:
            raise CompileError(
                file,
                line,
                f"no state holds {entity} records, and a state has the name "
                f"{entity}; a program cannot tell them apart",
            )
        return StateInfo(entity, shape, keys)

    def identity_of(self, sort: Sort, file: str, line: int) -> m.AppField:
        """The field by which a value refers to a record of an entity."""
        return self.identity(self.state_of(sort, file, line), file, line)

    def identity(self, state: StateInfo, file: str, line: int) -> m.AppField:
        """The field by which a value refers to a record of a state."""
        if state.composite:
            entity = state.shape.name
            raise CompileError(
                file,
                line,
                f"a value cannot refer to {entity}, whose key has several fields",
            )
        return state.identity

    def field_sort(self, f: m.AppField, written: m.TypeRef | None = None) -> Sort:
        """The sort of a field, of the type that it is written with, with the `text(N)` that the field writes."""
        sort = self.sort(written or f.type)
        if sort.kind == "text" and f.max_length is not None:
            return replace(sort, length=f.max_length)
        return sort

    def record_sort(self, state: StateInfo) -> Sort:
        """The sort of a record of the state."""
        return Sort(
            "entity", name=state.shape.name, file=self.c.origin[id(state.shape)]
        )

    def held_identity(self, field: m.AppField, file: str, line: int) -> m.AppField:
        """The field whose value an identity holds: an identity that refers to a
        record of another entity holds the identity of that record."""
        sort = self.sort(field.type)
        if sort.kind != "entity":
            return field
        return self.held_identity(self.identity_of(sort, file, line), file, line)

    def key_field(self, state: StateInfo) -> m.AppField:
        """The field whose value keys a record of a state whose key is one field."""
        origin = self.c.origin[id(state.shape)]
        return self.held_identity(state.identity, origin, state.shape.line)

    def key_sort(self, state: StateInfo) -> Sort:
        """The sort of the one value that keys a record in the program: the value
        that the identity holds, or the text of a composite key."""
        if state.composite:
            return Sort("text")
        return self.sort(self.key_field(state).type)

    def field_names(self, state: StateInfo) -> list[str]:
        """Every field of a record: a composite key's fields are stored."""
        stored = list(self.stored(state))
        return stored if state.composite else [state.identity.name, *stored]

    def sort(self, t: m.TypeRef) -> Sort:
        if t.name in ("list", "set") and t.item is not None:
            return Sort(t.name, t.optional, item=self.sort(t.item))
        base, _ = self.c.unalias(t)
        if base is None:
            raise CompileError(t.file, t.line, f"type {t.name} does not resolve")
        if base.name in ("list", "set") and base.item is not None:
            return Sort(base.name, t.optional, item=self.sort(base.item))
        if base.name == "decimal":
            return Sort(
                "decimal", t.optional, precision=base.precision, scale=base.scale
            )
        if base.name == "text":
            return Sort("text", t.optional, length=self.c.bound(t))
        if base.name in SCALAR_KINDS:
            return Sort(base.name, t.optional)
        target = self.c.resolve(base)
        match target:
            case m.Enum(name=name, values=values):
                names = tuple(v.name for v in values)
                carrying = tuple(v.name for v in values if v.shape is not None)
                found = Sort(
                    "enum",
                    t.optional,
                    name,
                    names,
                    carrying=carrying,
                    # The file of the enum is that of the fields that its values carry.
                    file=next(
                        (self.c.origin[id(v.shape)] for v in values if v.shape),
                        "",
                    ),
                )
                if carrying:
                    self.held_enum(found, t.file, t.line)
                return found
            case m.Shape(name=name, is_entity=entity):
                kind = "entity" if entity else "struct"
                return Sort(kind, t.optional, name, file=self.c.origin[id(target)])
            case m.Input(name=name):
                home = self.c.origin[id(target)]
                # An input that projects a patch is a patch (§4.9).
                partial = any(i.partial for i in self.c.projection(target)[0])
                return Sort("input", t.optional, name, partial=partial, file=home)
            case (m.Shape(name=shape) as owner, m.FieldGroup(name=group)):
                home = self.c.origin[id(owner)]
                return Sort("group", t.optional, f"{shape}.{group}", file=home)
        raise CompileError(t.file, t.line, f"type {t.name} does not lower")

    def fields(self, sort: Sort, file: str, line: int) -> dict[str, FieldInfo]:
        """The fields of a value of an entity, struct, input, or group sort, read in
        the file that declares it; file and line are where a problem is reported. The
        fields of an input are optional where the input may omit them."""
        key = (sort.kind, sort.name, sort.file)
        cached = self.cache.get(key)
        if cached is None:
            cached = self._fields(sort, file, line)
            self.cache[key] = cached
        return cached

    def _fields(self, sort: Sort, file: str, line: int) -> dict[str, FieldInfo]:
        assert sort.file, f"the sort {sort.name} names no file"
        decl = (
            self.c.lookup(sort.name.split(".")[0], sort.file)
            if sort.kind != "group"
            else None
        )
        target: object | None
        if sort.kind == "group":
            target = self.c.group_of(sort.name, sort.file)
        else:
            target = decl.obj if decl is not None else None
        if isinstance(target, m.Enum):
            # The fields that a value of an enum carries, under the name `Enum.value`.
            value = sort.name.split(".", 1)[1]
            target = next((v.shape for v in target.values if v.name == value), None)
        shape = self.c.shape_of(target)
        found = self.c.fields_of_decl(target)
        if shape is None or found is None:
            raise CompileError(file, line, f"{sort.name} has no fields to lower")
        declared = {f.name: f for f in shape.fields}
        origin = self.c.origin[id(shape)]
        return {
            name: FieldInfo(
                name, self.field_sort(declared[name], t), declared[name], origin
            )
            for name, t in found[1].items()
            if name in declared
        }

    def held_enum(self, sort: Sort, file: str, line: int) -> None:
        """Check that each value of an enum that carries fields can be held as one text, as a stored struct is (`kept`), and raise where one cannot."""
        key = (sort.name, sort.file)
        if key in self.checking:
            # The sort of a field inside the enum names it again; the check that runs goes through it.
            return
        if key not in self.enums:
            holder = f"the enum {sort.name}, with the fields of"
            self.checking.add(key)
            try:
                # kept_sort and carried go into each enum with fields that a field holds, so an enum is cached only once it is checked whole.
                self.kept_sort(sort, holder, file, line, frozenset())
                self.carried(sort, holder, file, line, frozenset())
                self.enums[key] = None
            except CompileError as e:
                self.enums[key] = e
            finally:
                self.checking.discard(key)
        refused = self.enums[key]
        if refused is not None:
            raise refused

    def variant(self, sort: Sort, value: str) -> Sort:
        """The fields that a value of an enum carries, as a struct of the name `Enum.value`."""
        return Sort("struct", name=f"{sort.name}.{value}", file=sort.file)

    def carrier(self, sort: Sort, name: str, file: str, line: int) -> Sort:
        """The struct of the values of an enum that carry the field `name`, which a read of the field reads. Two values that carry it with two types have no one struct."""
        found = [
            self.variant(sort, value)
            for value in sort.carrying
            if name in self.fields(self.variant(sort, value), file, line)
        ]
        if not found:
            raise CompileError(file, line, f"{sort.name} has no field {name}")
        sorts = {self.fields(v, file, line)[name].sort for v in found}
        if len(sorts) > 1:
            message = f"reading {name}, which values of {sort.name} carry with two types, does not lower yet"
            raise CompileError(file, line, message)
        return found[0]

    def stored(self, state: StateInfo) -> dict[str, FieldInfo]:
        """The fields a record of the state stores: all but a single identity, which
        is the record's key in the program."""
        origin = self.c.origin[id(state.shape)]
        return {
            f.name: FieldInfo(f.name, self.field_sort(f), f, origin)
            for f in state.shape.fields
            if state.composite or not f.identity
        }

    def refinements(self, sort: Sort) -> list[tuple[str, m.Require, str]]:
        """The refinements an input adds to its fields: (field, requirement, file)."""
        decl = self.c.lookup(sort.name, sort.file)
        if decl is None or not isinstance(decl.obj, m.Input):
            return []
        found = []
        for inp in self.c.projection(decl.obj)[0]:
            origin = self.c.origin[id(inp)]
            for names, requires in inp.refinements:
                for name, _ in names:
                    found.extend((name, r, origin) for r in requires)
        return found

    def event(self, name: str) -> tuple[m.AppEvent, str]:
        for path, source in self.model.files.items():
            for event in source.events:
                if event.name == name and id(event) in self.events_in_force:
                    return event, path
        raise CompileError(self.entry, 1, f"the model declares no event {name}")

    def converts(self, name: str, file: str) -> m.Enum | None:
        """The enum that a call of name converts a value to, if it names one."""
        decl = self.c.lookup(name, file)
        return decl.obj if decl is not None and isinstance(decl.obj, m.Enum) else None

    def struct(self, sort: Sort) -> m.Shape | None:
        """The struct a struct sort names."""
        decl = self.c.lookup(sort.name, sort.file)
        if decl is None or not isinstance(decl.obj, m.Shape) or decl.obj.is_entity:
            return None
        return decl.obj

    def carried(
        self,
        sort: Sort,
        holder: str,
        file: str,
        line: int,
        around: frozenset[tuple[str, str, str]],
    ) -> None:
        """Check that a struct, an input, a field group, a list, or a set can be an
        item of a list or a set, or the value of a stored field, and raise where it
        cannot: an enum that holds itself, a structure that holds itself, or a
        reference without the one state that holds its record. The same holds for
        each value in its fields and in its items. `holder` says what holds the value,
        as `a list whose items hold`. The rules of a struct and the refinements of its
        fields hold on such a value wherever it is (§4.6)."""
        if sort.kind in ("list", "set"):
            assert sort.item is not None
            self.carried(sort.item, holder, file, line, around)
            return
        if sort.kind == "enum" and sort.carrying:
            own = ("enum", sort.name, sort.file)
            if own in around:
                message = f"the recursive enum {sort.name} does not lower yet"
                raise CompileError(file, line, message)
            for value in sort.carrying:
                variant = self.variant(sort, value)
                # The place of a value is the first field that it carries.
                first = next(iter(self.fields(variant, file, line).values()))
                at = (first.file, first.decl.line)
                self.carried(variant, holder, *at, around | {own})
            return
        if sort.kind == "entity":
            # A reference needs the state that holds its record.
            self.identity_of(sort, file, line)
            return
        if sort.kind not in ("struct", "input", "group"):
            return
        # Two files may each declare a struct of one name, so the file that
        # declares it tells a struct that holds itself, and the name does not.
        own = (sort.kind, sort.name, sort.file)
        if own in around:
            raise CompileError(
                file, line, f"the recursive structure {sort.name} does not lower yet"
            )
        fields = self.fields(sort, file, line)
        for f in fields.values():
            self.carried(f.sort, holder, f.file, f.decl.line, around | {own})

    def has_rules(
        self, sort: Sort, file: str, line: int, around: frozenset = frozenset()
    ) -> bool:
        """Whether a value of a sort holds a rule of a struct or a refinement of a field: in its own fields, in the fields of the values of an enum, in the structures that its fields hold, or in the items of a list or a set (§4.6)."""
        if sort.kind in ("list", "set"):
            assert sort.item is not None
            return self.has_rules(sort.item, file, line, around)
        if sort.kind == "enum" and sort.carrying:
            own = ("enum", sort.name, sort.file)
            if own in around:
                return False
            return any(
                self.has_rules(self.variant(sort, value), file, line, around | {own})
                for value in sort.carrying
            )
        if sort.kind not in ("struct", "input", "group"):
            return False
        own = (sort.kind, sort.name, sort.file)
        if own in around:
            return False
        fields = self.fields(sort, file, line)
        shape = self.struct(sort)
        if (
            (shape is not None and shape.requires)
            or any(f.decl.refinement is not None for f in fields.values())
            or any(name in fields for name, _, _ in self.refinements(sort))
        ):
            return True
        return any(
            self.has_rules(f.sort, f.file, f.decl.line, around | {own})
            for f in fields.values()
        )

    def kept(self, f: FieldInfo, holder: str) -> None:
        """Check that a stored field of a struct or an input can be held as one text, and raise where it cannot. The text keeps no state of its own, so no field inside it may refer to a record, which would be read in the state before the event wherever it stands. It holds every field with a value, so it holds no patch, whose fields it could not tell from fields that the patch leaves out. A reader of a snapshot fills a field that the text leaves out with its default, so the stored field has no default, and each default inside it is a literal value."""
        if f.decl.default is not None:
            raise CompileError(
                f.file,
                f.decl.line,
                f"the default of {f.name}, a stored field that holds a structure, "
                "does not lower yet",
            )
        self.kept_sort(f.sort, holder, f.file, f.decl.line, frozenset())

    def kept_sort(
        self,
        sort: Sort,
        holder: str,
        file: str,
        line: int,
        around: frozenset[tuple[str, str, str]],
    ) -> None:
        if sort.kind in ("list", "set"):
            assert sort.item is not None
            self.kept_sort(sort.item, holder, file, line, around)
            return
        if sort.kind == "enum" and sort.carrying:
            own = ("enum", sort.name, sort.file)
            if own not in around:
                for value in sort.carrying:
                    variant = self.variant(sort, value)
                    first = next(iter(self.fields(variant, file, line).values()))
                    at = (first.file, first.decl.line)
                    self.kept_sort(variant, holder, *at, around | {own})
            return
        if sort.kind not in ("struct", "input", "group"):
            return
        if sort.kind == "input" and sort.partial:
            raise CompileError(file, line, f"{holder} a patch does not lower yet")
        own = (sort.kind, sort.name, sort.file)
        if own in around:
            return
        for f in self.fields(sort, file, line).values():
            target = f.sort
            while target.item is not None:
                target = target.item
            if target.kind == "entity":
                message = f"{holder} {sort.name}, whose field {f.name} refers to a record, does not lower yet"
                raise CompileError(f.file, f.decl.line, message)
            if f.decl.default is not None and not literal(f.decl.default):
                message = f"{holder} {sort.name}, whose field {f.name} has a default that is not a literal value, does not lower yet"
                raise CompileError(f.file, f.decl.line, message)
            self.kept_sort(f.sort, holder, f.file, f.decl.line, around | {own})

    def constructs(self, name: str, file: str) -> bool:
        """Whether a call of name builds a record, a struct, an input, or a field group."""
        if self.c.group_of(name, file) is not None:
            return True
        decl = self.c.lookup(name, file)
        return decl is not None and isinstance(decl.obj, (m.Shape, m.Input))

    def carrying(self, name: str, file: str) -> tuple[Sort, str] | None:
        """The enum and the value that a call `Enum.value(...)` names, if the value carries fields."""
        if "." not in name:
            return None
        enum, value = name.rsplit(".", 1)
        decl = self.c.lookup(enum, file)
        if decl is None or not isinstance(decl.obj, m.Enum):
            return None
        sort = self.sort(m.TypeRef(enum, 0, file=file))
        return (sort, value) if value in sort.carrying else None

    def group(self, sort: Sort, name: str) -> Sort | None:
        """The field group `name` of an entity, a struct, or an input sort, if it has one: an input holds a group of the record that it projects (§4.9)."""
        if sort.kind == "input":
            # Only a group of the record: a field whose type is a group holds a group of its own.
            target = self.c.resolve(m.TypeRef(sort.name, 0, file=sort.file))
            if name not in self.c.input_groups(target):
                return None
            shape = self.c.shape_of(target)
            assert shape is not None
            return Sort(
                "group", name=f"{shape.name}.{name}", file=self.c.origin[id(shape)]
            )
        if sort.kind not in ("entity", "struct"):
            return None
        if self.c.group_of(f"{sort.name}.{name}", sort.file) is None:
            return None
        return Sort("group", name=f"{sort.name}.{name}", file=sort.file)

    def key_column(self, state: StateInfo) -> str:
        """The column type of a state's identities."""
        origin = self.c.origin[id(state.shape)]
        return self.column(self.key_sort(state), origin, state.shape.line)

    def column(self, sort: Sort, file: str, line: int) -> str:
        """The column of a relation that holds a value of this sort: `number` for an integer, and `symbol` for a text."""
        if sort.kind == "int":
            return "number"
        if sort.kind == "entity":
            identity = self.identity_of(sort, file, line)
            return self.column(self.sort(identity.type), file, line)
        return "symbol"

    def host(self, name: str, file: str) -> m.DescribedHost | None:
        decl = self.c.lookup(name, file)
        if decl is not None and isinstance(decl.obj, m.DescribedHost):
            return decl.obj
        return None

    def unqualified(self, e: m.Expr, file: str) -> m.Expr:
        """A path that reads a host value through the name of its description, as
        `Source.now`, with the two names as its first one, which a read then resolves
        as it resolves a bare name (`host`). Any other expression is itself."""
        if isinstance(e, m.Path) and len(e.names) > 1:
            name = ".".join(e.names[:2])
            if self.host(name, file) is not None:
                return m.Path((name, *e.names[2:]), e.line, e.marked)
        return e

    def declared_hosts(self) -> set[str]:
        """The names of every host value that any file of the model declares."""
        return {
            host.name
            for source in self.model.files.values()
            for block in source.describes
            for host in self.c.words.get(id(block), block).hosts
        }

    def response_state(self, t: m.TypeRef, file: str) -> StateInfo | None:
        """The state of the records that a response field of type t holds whole: a
        record of an entity, or a set of them. None for a field of another type."""
        sort = self.sort(t)
        where = t.file or file
        if sort.kind == "entity":
            return self.records_of(sort, where, t.line)
        if sort.kind == "set" and sort.item is not None and sort.item.kind == "entity":
            return self.records_of(sort.item, where, t.line)
        return None

    def record_state(self, host: m.DescribedHost, file: str) -> StateInfo:
        """The state whose records a host value holds."""
        item = self.sort(host.type).item
        assert item is not None
        return self.records_of(item, file, host.line)

    def holds_records(self, host: m.DescribedHost) -> bool:
        """Whether a host value is a set of whole records, which a state of their entity
        can be compared with. Its relations have the form of that state's (§6). One of an optional type has a relation too that holds the arguments for which the host gives a set."""
        sort = self.sort(host.type)
        return (
            sort.kind == "set" and sort.item is not None and sort.item.kind == "entity"
        )

    def host_values(self, host: m.DescribedHost) -> bool:
        """Whether a host value gives a list or a set of values that are no records. A relation holds that the host gives one, and another holds its items."""
        sort = self.sort(host.type)
        return (
            sort.kind in ("list", "set")
            and sort.item is not None
            and sort.item.kind != "entity"
        )

    def host_struct(self, host: m.DescribedHost) -> Sort | None:
        """The struct that a host value gives, if its type is one. Its relations hold
        the arguments of a row, and then: nothing, for a row that gives the struct; the
        value of a field; or one item of a set field."""
        sort = self.sort(host.type)
        if sort.kind == "struct" or (sort.kind == "input" and not sort.partial):
            return sort
        return None

    def struct_fields(self, host: m.DescribedHost, file: str) -> dict[str, FieldInfo]:
        """The fields of the struct that a host value gives."""
        struct = self.host_struct(host)
        assert struct is not None
        return self.fields(struct, host.type.file or file, host.line)

    def unheld(self, host: m.DescribedHost, file: str) -> str | None:
        """Why the struct that a host value gives does not lower, if it does not: a field of a list or a set of records, whose records no relation of the value holds."""
        struct = self.host_struct(host)
        assert struct is not None
        for f in self.struct_fields(host, file).values():
            item = f.sort.item
            if (
                f.sort.kind in ("list", "set")
                and item is not None
                and item.kind == "entity"
            ):
                return (
                    f"{host.name} gives {struct.name}, whose field {f.name} is a "
                    f"{f.sort.kind} of records, which does not lower yet"
                )
        return None

    def host_arguments(self, host: m.DescribedHost, file: str) -> list[str]:
        """The columns of a host function's arguments."""
        origin = host.type.file or file
        cols = []
        for _, t in host.params or ():
            sort = self.sort(t)
            self.domain(sort, t.file or origin, host.line)
            cols.append(self.column(sort, t.file or origin, host.line))
        return cols

    def given_apart(self, host: m.DescribedHost, file: str) -> bool:
        """Whether the program reads the arguments that a host function has a row for
        apart from its values: a function of an optional type, whose row may hold no
        value, with a parameter whose values no snapshot can list, so that the program
        tells a row without a value from no row."""
        return (
            host.params is not None
            and not self.holds_records(host)
            and self.sort(host.type).optional
            and self.has_open_domain(host, file)
        )

    def domain(self, sort: Sort, file: str, line: int) -> str:
        """What a host parameter ranges over: the records of a state, the values of a
        bool or enum, or OPEN_DOMAIN for values that no snapshot can list."""
        if sort.kind == "entity":
            return self.state_of(sort, file, line).name
        if sort.kind == "bool" or (sort.kind == "enum" and not sort.carrying):
            return sort.kind
        # A value of an enum whose values carry fields is one of more values than a snapshot can list.
        if sort.kind in SCALAR_KINDS or sort.carrying:
            return OPEN_DOMAIN
        if sort.kind in WHOLE:
            # A structure, a list, or a set is one text, as an item of a list is, so it holds no record and no patch, and each default inside it is a literal value.
            item = sort
            while item.kind in ("list", "set") and item.item is not None:
                item = item.item
            if item.kind == "entity":
                raise CompileError(
                    file,
                    line,
                    f"a {sort.kind} of records as a parameter of a host value does not lower yet",
                )
            holder = "a parameter of a host value that holds"
            self.carried(sort, holder, file, line, frozenset())
            self.kept_sort(sort, holder, file, line, frozenset())
            return OPEN_DOMAIN
        raise CompileError(
            file, line, f"a host value over a {sort.kind} parameter does not lower yet"
        )

    def has_open_domain(self, host: m.DescribedHost, file: str) -> bool:
        """Whether a snapshot gives a host function only the arguments an attempt
        reads, so that the program must report one it reads without a value."""
        origin = host.type.file or file
        return any(
            self.domain(self.sort(t), t.file or origin, host.line) == OPEN_DOMAIN
            for _, t in host.params or ()
        )


def number_order(value: str) -> tuple:
    """Numbers in order, and an error value, such as "!div0", after them."""
    if value.startswith("!"):
        return (1, 0, value)
    return (0, parse(value), value)


def _given(
    tables: dict[str, list[tuple]], relation: str
) -> dict[tuple[str, int], list[str]]:
    """The values of each argument that a program reports, by site and position."""
    values: dict[tuple[str, int], list[str]] = {}
    for site, position, value in tables.get(relation, []):
        values.setdefault((site, int(position)), []).append(value)
    return values


def _ordered(values: list[str], form: str) -> list[str]:
    return sorted(values, key=number_order if form in NUMERIC else None)


def _call(
    name: str, forms, values: dict[int, list[str]], absent: frozenset[int] = frozenset()
) -> str:
    """A call as a scenario writes it: `log_startup_activity("Acme")`, and
    `recalculate_commissions({21, 22})`, whose set is sorted. An optional parameter
    without a value reads `absent`, as does a set of records at a position of
    `absent`, which the host does not give."""
    args = []
    for position, (form, many) in enumerate(forms):
        given = _ordered(values.get(position, []), form)
        # A spelled argument is already as a line writes it (app_evaluator._spell).
        shown = [
            v if form in (*NUMERIC, "bool", "spelled") else json.dumps(v) for v in given
        ]
        if many and position in absent:
            args.append("absent")
        elif many:
            args.append("{" + ", ".join(shown) + "}")
        else:
            args.append(", ".join(shown) or "absent")
    return f"{name}({', '.join(args)})"


def effects_of(program: Asked, tables: dict[str, list[tuple]]) -> list[str]:
    """The effects that the check of a transition reports, as calls in the order of
    their lines: `log_deal_activity(7)`, `log_startup_activity("Acme")`, and
    `recalculate_commissions({21, 22})`. The calls of one line under `all` follow
    each other in the order of their text."""
    return [call for group in effect_groups(program, tables) for call in group]


def same_effects(groups: list[list[str]], want: list[str]) -> bool:
    """Whether calls that a scenario lists are the effects that a program reports,
    grouped by line as `effect_groups` gives them: the lines in their order, and the
    calls of one line under `all`, one for each item, together in any order."""
    if len(want) != sum(len(group) for group in groups):
        return False
    at = 0
    for group in groups:
        if sorted(want[at : at + len(group)]) != group:
            return False
        at += len(group)
    return True


def effect_groups(program: Asked, tables: dict[str, list[tuple]]) -> list[list[str]]:
    """The effects that the check of a transition reports, as calls grouped by line, in
    the order of the lines: a line under `all` gives a call for each item, which
    follow each other in the order of their text. A transition with an evaluation
    error reports none: the event is not recorded (§5.4), and the model step gives no
    effects for it."""
    if any(verdict == "error" for verdict, _ in tables.get("transition", [])):
        return []
    values: dict[tuple[str, str, int], list[str]] = {}
    for site, item, position, value in tables.get("effect_arg", []):
        values.setdefault((site, item, int(position)), []).append(value)
    absent = {(s, i, int(p)) for s, i, p in tables.get("effect_absent", [])}
    lines: dict[int, list[str]] = {}
    for site, item, action in tables.get("effect", []):
        name, forms = program.effects[site]
        assert name == action
        own = {p: v for (s, i, p), v in values.items() if (s, i) == (site, item)}
        gone = frozenset(p for s, i, p in absent if (s, i) == (site, item))
        lines.setdefault(int(site.rsplit(":", 1)[1]), []).append(
            _call(action, forms, own, gone)
        )
    return [sorted(lines[line]) for line in sorted(lines)]


def _json(value: str, form: str) -> object:
    """A value in the form that an application snapshot gives it (docs/cli.md): an
    `int` as a number, a `bool` as a boolean, a `json` as its value, and a decimal
    and any other value as text."""
    if form == "int":
        return int(value)
    if form == "bool":
        return value == "true"
    if form == "json":
        return json.loads(value)
    return value


def arguments_of(
    program: Asked, tables: dict[str, list[tuple]], sites: list[str]
) -> list[dict]:
    """The arguments of the code that each of the given sites reports, in the order
    given: the site, and under `values` each parameter's value by its name. A line
    of a contract and a requirement of an application event give them where their
    code has parameters; a line of a refinement or of a struct's rule gives none. A
    record is its identity, a set is a sorted list, and an optional parameter
    without a value, also a set of records that the host does not give, is null."""
    values = _given(tables, "code_arg")
    # A spelled argument gives its value as JSON in the form that a snapshot gives a value of its type.
    spelled = _given(tables, "code_value")
    absent = {(s, int(p)) for s, p in tables.get("code_absent", [])}
    found = []
    for site in sites:
        if site not in program.arguments:
            continue
        _, forms = program.arguments[site]
        named: dict[str, object] = {}
        for position, (name, form, many) in enumerate(forms):
            if form == "spelled":
                given = spelled.get((site, position), [])
                named[name] = json.loads(given[0]) if given else None
                continue
            given = _ordered(values.get((site, position), []), form)
            shown = [_json(v, form) for v in given]
            if (site, position) in absent:
                named[name] = None
            else:
                named[name] = shown if many else (shown[0] if shown else None)
        found.append({"site": site, "values": named})
    return found


def argument_calls(
    program: Asked, tables: dict[str, list[tuple]], sites: list[str]
) -> list[str]:
    """The same arguments as references to the code, as a scenario writes them:
    `duplicate_name({3, 7})`."""
    values = _given(tables, "code_arg")
    absent = {(s, int(p)) for s, p in tables.get("code_absent", [])}
    calls = []
    for site in sites:
        if site in program.arguments:
            code, forms = program.arguments[site]
            own = {p: v for (s, p), v in values.items() if s == site}
            gone = frozenset(p for s, p in absent if s == site)
            shown = [(f, many) for _, f, many in forms]
            calls.append(_call(code, shown, own, gone))
    return calls
