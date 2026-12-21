"""The interface between Vard and a plugin: everything that a plugin imports from Vard.

A plugin is an installed Python package that adds a generator to Vard, a source, or
both. For a generator, the package registers a `Plugin` under the entry point group
`vard.plugins.N`, where N is the number of the interface that the plugin was written for,
and the entry point's name is the plugin's name. A project turns the plugin on by naming
it in `[plugins]` of its `vard.toml`. `vard generate NAME` then runs the plugin's
generator (vard.engine). A source is a folder of `.vard` files, which a plugin gives
without code of its own (vard.installed). docs/generators.md says this for the author
of a generator, and docs/plugins.md for the author of a source.

`INTERFACE` numbers this module and what Vard promises a plugin that generates. A change
that breaks a plugin raises the number. Vard reads a plugin's number from its entry
point's group, so it refuses a plugin of another number before it loads the plugin's code.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field

from vard import application, project_check
from vard import model as m
from vard import project as projects
from vard import written as w
from vard.interface import bare
from vard.parse import CompileError
from vard.schema import SCALAR_KINDS, Schema

__all__ = [
    "INTERFACE",
    "Absent",
    "Action",
    "Child",
    "Code",
    "Description",
    "Element",
    "Event",
    "Exposed",
    "Field",
    "FieldValue",
    "Flag",
    "Host",
    "HostValue",
    "Input",
    "InputValue",
    "InsertedText",
    "Interface",
    "Kind",
    "LabelValue",
    "Model",
    "NameValue",
    "Number",
    "Parameter",
    "Placed",
    "Plugin",
    "Problem",
    "Project",
    "Ran",
    "Reaction",
    "Record",
    "Sent",
    "Slot",
    "SlotType",
    "SortKey",
    "State",
    "StateValue",
    "Text",
    "Type",
    "Unmapped",
    "Unread",
    "Value",
]

# The number of the interface of a generator. A change that breaks a generator raises it.
# The interface of a source has a number of its own (vard.installed).
INTERFACE = 2


class Problem(Exception):
    """One place of a project that a generator cannot read or cannot map, with what
    is wrong there."""

    def __init__(self, file: str, line: int, message: str):
        super().__init__(f"{file}:{line}: {message}")
        self.file = file
        self.line = line
        self.message = message


class Unmapped(Exception):
    """Each place of a project that a generator cannot map. A generator raises it in
    place of its files, so that no part of a project is left out in silence."""

    def __init__(self, problems: Sequence[Problem]):
        super().__init__("; ".join(str(problem) for problem in problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Type:
    """The type of a value, with its aliases followed. kind is `text`, `int`, `bool`,
    `date`, `timestamp`, `decimal`, `json`, `enum`, `entity`, `struct`, `group`,
    `input`, `list`, or `set`. For a type of another kind, which only an interface
    gives, kind is the type's own word, as `label`. optional says that the type is
    written `T?`. An interface also gives item, the type of the items of a list or a
    set, and record, the entity or the struct of that kind of type. A model gives
    neither."""

    kind: str
    optional: bool = False
    name: str = ""  # of an enum, an entity, a struct, an input, or a field group
    values: tuple[str, ...] = ()  # of an enum
    precision: int | None = None  # of a decimal
    scale: int | None = None  # of a decimal
    length: int | None = None  # of a text: the N of `text(N)`
    item: Type | None = None  # of a list or a set
    record: Record | None = None  # of an entity or a struct
    carrying: tuple[str, ...] = ()  # of an enum: its values that carry fields


@dataclass(frozen=True)
class Field:
    """A field of an entity's or a struct's records, with the place that declares
    it."""

    name: str
    file: str
    line: int
    identity: bool
    live: bool


@dataclass(frozen=True)
class State:
    """A state that owns an entity's records, with the place that declares it. fields
    are the fields of a record, in the entity's order, and key holds those that key a
    record. A state of another type, which an interface may read, has no fields and
    no key."""

    name: str
    file: str
    line: int
    fields: tuple[Field, ...]
    key: tuple[Field, ...]


class Model:
    """A checked application model, read as `vard snapshot` reads it. file is the
    model's entry file, and states are its states, in the model's order."""

    def __init__(self, schema: Schema):
        self._schema = schema
        self._declared: dict[Field, m.AppField] = {}
        self.file = schema.entry
        self.states = tuple(
            self._state(state, path)
            for path, source in schema.model.files.items()
            for state in source.states
            if id(state) in schema.states_in_force
        )

    def type(self, field: Field) -> Type:
        """The type of a field's values. A type that a snapshot does not read is a
        `Problem`, and so is a type that nests past Python's recursion limit through
        its aliases."""
        declared = self._declared[field]
        with _reported():
            try:
                sort = self._schema.sort(declared.type)
            except RecursionError:
                raise _too_deep(
                    field.file, field.line, "the type of this field", _TYPE_DEEP
                ) from None
        held = sort
        while held.item is not None:
            held = held.item
        if held.carrying:
            # A plugin reads a value of an enum by its name alone, which has no form for the fields that a value carries.
            message = f"the enum {held.name}, with fields, does not lower yet"
            raise Problem(declared.type.file or field.file, declared.type.line, message)
        length = None
        if sort.kind == "text":
            length = self._schema.c.bound(declared.type, declared.max_length)
        return Type(
            sort.kind,
            sort.optional,
            sort.name,
            sort.values,
            sort.precision,
            sort.scale,
            length,
        )

    def identity(self, field: Field) -> Field:
        """The field by which a value of a field refers to a record: the identity of
        the entity that the field's type names. It is a `Problem` at the field when no
        single state holds the records of that entity, and when the key has several
        fields."""
        base, _ = self._schema.c.unalias(self._declared[field].type)
        entity = self._schema.c.resolve(base) if base is not None else None
        if not isinstance(entity, m.Shape) or not entity.is_entity:
            raise ValueError(f"{field.name} does not refer to an entity")
        # Two files may each declare an entity of one name, so the declaration tells
        # the entity.
        states = [s for s in self._schema.states.values() if s.shape is entity]
        if len(states) != 1:
            raise Problem(
                field.file, field.line, f"no single state holds {entity.name} records"
            )
        if states[0].composite:
            raise Problem(
                field.file,
                field.line,
                f"a value cannot refer to {entity.name}, whose key has several fields",
            )
        return self._field(states[0].identity, self._schema.c.origin[id(entity)])

    def _state(self, state: m.State, path: str) -> State:
        info = self._schema.states[state.name]
        origin = self._schema.c.origin[id(info.shape)]
        return State(
            state.name,
            path,
            state.line,
            tuple(self._field(f, origin) for f in info.shape.fields),
            tuple(self._field(f, origin) for f in info.keys),
        )

    def _field(self, declared: m.AppField, file: str) -> Field:
        made = Field(
            declared.name, file, declared.line, declared.identity, declared.live
        )
        self._declared[made] = declared
        return made


@dataclass(frozen=True)
class Description:
    """A description, with the place that declares it."""

    name: str
    file: str
    line: int


@dataclass(frozen=True)
class SlotType:
    """The type of a slot, or of a name that a kind exposes, as the description writes
    it. name is the type's own word, as `text`, `label`, `value`, `event`, `action`,
    `collection`, `input`, or the name of a kind; `list` for `list[T]`, `item` for
    `item of SLOT`, and `or` for a choice. It is empty for a type that the description
    gives in words. optional says `T?`, and partial says `partial T`. item is the type
    of a list's items, options are the types that `or` joins, and of is the SLOT of
    `item of SLOT`. elements says that a slot of the type holds elements."""

    name: str
    optional: bool = False
    partial: bool = False
    item: SlotType | None = None
    options: tuple[SlotType, ...] = ()
    of: str | None = None
    elements: bool = False


@dataclass(frozen=True)
class Slot:
    """A slot of a kind, with the line that declares it, its type, and its marks."""

    name: str
    line: int
    type: SlotType
    main: bool
    subject: bool
    reference: bool
    variant: bool


@dataclass(frozen=True)
class Exposed:
    """A name that a kind exposes to the lines of its elements. subject says that the
    lines read the fields of its value by their names alone."""

    name: str
    type: SlotType
    subject: bool


@dataclass(frozen=True, eq=False)
class Kind:
    """A kind of element. description is the description that declares it, and line
    the line of that declaration. base is the kind that it specializes, if it
    specializes one. slots holds its slots, with those of its base, in the
    description's order, and exposes the names that it exposes."""

    name: str
    description: Description
    line: int
    base: Kind | None
    slots: tuple[Slot, ...]
    exposes: tuple[Exposed, ...]

    @property
    def root(self) -> Kind:
        """The kind that this kind specializes in the end: itself, when it specializes
        none."""
        found = self
        while found.base is not None:
            found = found.base
        return found


@dataclass(frozen=True)
class Parameter:
    """A parameter of an event, an action, a code, or a declared element, or a field of
    an event's response, with its type."""

    name: str
    type: Type


@dataclass(frozen=True)
class Record:
    """An entity or a struct, with the place that declares it. entity says which. key
    holds the fields that key a record of an entity."""

    name: str
    file: str
    line: int
    entity: bool
    fields: tuple[Field, ...]
    key: tuple[Field, ...]


@dataclass(frozen=True)
class Input:
    """An input, with the place that declares it. partial says that it is a patch.
    record is the entity or struct whose fields it takes, and fields holds those
    fields, in the input's order. An input whose fields are not all fields of one
    entity or struct has no record and no fields."""

    name: str
    file: str
    line: int
    partial: bool
    record: Record | None
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class Code:
    """A code that an event can report, with the place that declares it, the text of
    its label, if it has one, and its parameters."""

    name: str
    file: str
    line: int
    label: str | None
    parameters: tuple[Parameter, ...]


@dataclass(frozen=True)
class Event:
    """An event, with the place that declares it. parameters holds its parameters, and
    returns the fields of its response. codes holds each code that the event can
    report, in the order of the codes' names."""

    name: str
    file: str
    line: int
    parameters: tuple[Parameter, ...]
    returns: tuple[Parameter, ...]
    codes: tuple[Code, ...]


@dataclass(frozen=True)
class Action:
    """An action of a description, with the description and the line that declare it,
    and its parameters."""

    name: str
    description: Description
    line: int
    parameters: tuple[Parameter, ...]


@dataclass(frozen=True)
class Host:
    """A value of the host: a `host` entry of a description that takes no parameters,
    with the description and the line that declare it, and its type."""

    name: str
    description: Description
    line: int
    type: Type


@dataclass(frozen=True)
class Text:
    """A quoted text without an insertion."""

    value: str


@dataclass(frozen=True)
class InsertedText:
    """A quoted text with insertions: `pieces[i]` precedes `values[i]`, and the last
    piece follows the last value, so pieces holds one text more than values. Each
    value is a value that a slot takes, as a `NameValue` or a `FieldValue`. A text
    with an insertion of a form that Vard does not give a plugin is an `Unread`."""

    pieces: tuple[str, ...]
    values: tuple[Value, ...]


@dataclass(frozen=True)
class Number:
    """A number, as the model writes it."""

    value: str


@dataclass(frozen=True)
class Flag:
    """`true` or `false`."""

    value: bool


@dataclass(frozen=True)
class Absent:
    """`absent`: no value."""


@dataclass(frozen=True)
class FieldValue:
    """A field of the element's subject, with the entity or struct that declares it."""

    field: Field
    record: Record


@dataclass(frozen=True)
class StateValue:
    """A state. record is the entity or struct whose records the state holds, when it
    is a set or a list of them."""

    state: State
    record: Record | None


@dataclass(frozen=True)
class HostValue:
    """A value of the host, which the interface reads as it reads a state."""

    host: Host


@dataclass(frozen=True)
class NameValue:
    """A name in scope inside the element, or a field of its value, as `row.id`: a
    parameter, a `let`, a name that the element or one around it exposes, or a name of
    a reaction, as `refusal.message`."""

    names: tuple[str, ...]


@dataclass(frozen=True)
class LabelValue:
    """A display label: its id, if it has one, and its text, if the model gives the id
    a text, on this line or elsewhere. A text alone has the id that its line keeps
    for it: the line's own id where the text is the whole value of the element's
    `label` slot, and no id elsewhere."""

    id: str | None
    text: str | None


@dataclass(frozen=True)
class SortKey:
    """One sort key: a field of the subject, descending after `desc`."""

    field: FieldValue
    descending: bool


@dataclass(frozen=True)
class Sent:
    """An event that a slot of type `event` sends, with each argument under its
    parameter's name, in the order written."""

    event: Event
    arguments: tuple[tuple[str, Value], ...]


@dataclass(frozen=True)
class Ran:
    """An action, with the value after its name, if it has one. When the value names a
    declared element, target is that element, value is None, and arguments holds the
    element's arguments, each under its parameter's name."""

    action: Action
    value: Value | None
    target: Element | None
    arguments: tuple[tuple[str, Value], ...]


@dataclass(frozen=True)
class InputValue:
    """An input."""

    input: Input


@dataclass(frozen=True)
class Child:
    """An element that the lines of the slot write."""

    element: Element


@dataclass(frozen=True)
class Placed:
    """A declared element that a line names, with each argument under its parameter's
    name. inside is false in a slot marked `reference`, whose element is shown
    elsewhere. when says that the line stands under `when`."""

    element: Element
    arguments: tuple[tuple[str, Value], ...]
    inside: bool
    when: bool


@dataclass(frozen=True)
class Unread:
    """A value of a form that Vard does not give a plugin, as a condition, an `if`, or
    a call: the line that writes it, and the text of that line without the space
    around it. A generator reports it as a place that it cannot map."""

    line: int
    text: str


Value = (
    Text
    | InsertedText
    | Number
    | Flag
    | Absent
    | FieldValue
    | StateValue
    | HostValue
    | NameValue
    | LabelValue
    | SortKey
    | Sent
    | Ran
    | InputValue
    | Child
    | Placed
    | Unread
)


@dataclass(frozen=True)
class Reaction:
    """An `on success` or `on refused` clause that an element follows, with the place
    that writes it. code is the CODE of `on refused CODE`, and names the names that
    bind the code's arguments. actions holds its actions in order, each a `Ran`, or
    an `Unread` for an action of another form. default says that the clause is a
    default reaction of a description, and not the element's own."""

    outcome: str
    code: str | None
    names: tuple[str, ...]
    actions: tuple[Value, ...]
    file: str
    line: int
    default: bool


@dataclass(eq=False)
class Element:
    """One element of an interface, with the place that writes it. name and parameters
    are those of a declared element. parent is the element whose lines write this one,
    and slot the slot of the parent that holds it; an element that a reaction writes
    has a parent and no slot. when says that the element's own line, or its
    declaration, stands under `when`, and lets holds the names of its `let` lines.
    called is the name before the colon of an element whose main value follows the
    colon, as `overview` in `tab overview "Overview": OverviewTab`.

    slots holds the values of each slot that the element sets, in the order written; a
    list slot that is set to an empty list holds none. lines holds the line that first
    sets each of them, conditional the slots that a line sets under `when`, and
    conditioned the first such line of each.

    through is the description through which the element's file reads its kind: the
    one that gives the file the kind's name, or, for a kind that the file does not
    name, the one that declares the kind. reactions holds the element's own clauses,
    and after them each default reaction of that description that the element takes:
    one for an outcome, and for a refusal a code, that no clause of the element
    handles. A reaction follows the outcome of the element's event, so an element
    that sends no event takes none."""

    id: int
    kind: Kind
    file: str
    line: int
    name: str | None
    parameters: tuple[Parameter, ...]
    parent: Element | None
    slot: str | None
    when: bool
    lets: tuple[str, ...]
    through: Description | None
    slots: Mapping[str, tuple[Value, ...]] = field(default_factory=dict)
    lines: Mapping[str, int] = field(default_factory=dict)
    conditional: frozenset[str] = frozenset()
    reactions: tuple[Reaction, ...] = ()
    called: str | None = None
    conditioned: Mapping[str, int] = field(default_factory=dict)


class Interface:
    """The checked interface of a project: the elements that the files of `[project]`
    write, with what they read of the model. files holds those files. elements holds
    every element in the order written, a declared element before the elements that
    its lines write.

    tree is the tree of written elements to read. Without it, the interface holds the
    elements of the interface. `vard.host` gives the tree of the elements under
    descriptions and entries, and reads them as these classes."""

    def __init__(
        self,
        checker: application._Checker,
        project: projects.Project,
        files: Sequence[str],
        tree: w.Written | None = None,
    ):
        self._c = checker
        self._project = project
        self._kinds: dict[int, Kind] = {}
        self._records: dict[int, Record] = {}
        self._inputs: dict[int, Input] = {}
        self._events: dict[int, Event] = {}
        self._actions: dict[int, Action] = {}
        self._states: dict[int, StateValue] = {}
        self._hosts: dict[int, Host] = {}
        self._declared: dict[Field, m.AppField] = {}
        # The id of each field's label: the name of its entity or struct, and its own.
        self._ids: dict[Field, str] = {}
        # The place of each declaration of a field that gives the field's label a text.
        self._labelled = {
            (path, held.line)
            for path, source in checker.model.files.items()
            for shape in source.shapes
            for held in shape.fields
            if held.label is not None
        }
        self._elements: dict[int, Element] = {}
        self.files = tuple(files)
        nodes = (checker.written if tree is None else tree).nodes
        # An element reads its kind through the kinds that it specializes, and a type
        # through its aliases, by calls inside one another, so an element whose
        # reading passes Python's recursion limit is a problem at its line.
        for node in nodes.values():
            try:
                self._elements[node.id] = Element(
                    node.id,
                    self._kind(node.element),
                    node.file,
                    node.line,
                    node.name,
                    tuple(Parameter(n, self._type(t)) for n, t in node.params),
                    self._elements[node.parent] if node.parent is not None else None,
                    node.slot,
                    node.when,
                    node.lets,
                    self._description(*node.through) if node.through else None,
                )
            except RecursionError:
                raise _too_deep(
                    node.file, node.line, "this element", _ELEMENT_DEEP
                ) from None
        for node in nodes.values():
            element = self._elements[node.id]
            # A slot that only a line naming a declared element fills keeps the
            # element's own line.
            element.lines = {
                name: node.lines.get(name, node.line) for name in node.slots
            }
            element.conditional = frozenset(node.conditional)
            element.called = node.called
            element.conditioned = dict(node.conditioned)
            # A value of a slot reads the type of a host or of an event's response,
            # and the check does not read the items of such a set.
            try:
                element.slots = {
                    name: tuple(
                        self._value(node.file, element.lines[name], value)
                        for value in values
                    )
                    for name, values in node.slots.items()
                }
                element.reactions = self._reactions(node)
            except RecursionError:
                raise _too_deep(
                    node.file, node.line, "this element", _ELEMENT_DEEP
                ) from None
        self.elements = tuple(self._elements.values())

    @property
    def declared(self) -> tuple[Element, ...]:
        """The declared elements, in the order written."""
        return tuple(e for e in self.elements if e.name is not None)

    def type(self, field: Field) -> Type:
        """The type of a field's values. A type that nests past Python's recursion
        limit through its aliases is a `Problem`."""
        declared = self._declared[field]
        try:
            return self._type(declared.type, declared.max_length)
        except RecursionError:
            raise _too_deep(
                field.file, field.line, "the type of this field", _TYPE_DEEP
            ) from None

    def label(self, field: Field) -> str | None:
        """The text of a field's display label, if the model gives it one: on the
        field's declaration, or on a line of the interface, as a text alone in the
        `label` slot of an element that shows the field. A text that the
        declaration of another field of the same id gives, as a field of an entity
        of the same name in another file, is that field's. Vard keeps one text for
        an id, so where such a declaration gives the text, a line of the interface
        that gives this field one is not read, and the field has none."""
        declared = self._declared[field]
        if declared.label is not None:
            return declared.label
        ident = self._ids[field]
        place = self._c.labels.texts.get(ident)
        if place is None or place in self._labelled:
            return None
        return self._c.labels.said.get(ident)

    def base(self, description: Description) -> Description | None:
        """The description that a description refines, as `WebUI` for
        `describe AdminUI as WebUI from "webui/web_ui.vard"`; None for a description
        that refines none."""
        for path, block, _ in self._blocks():
            if path == description.file and block.name == description.name:
                found = self._c.parent_of(path, block)
                if found is None:
                    return None
                file, parent = found
                return Description(parent.name, file, parent.line)
        return None

    def path(self, file: str) -> str:
        """A file's path from the folder of `vard.toml`, with `/` between its parts."""
        folder = self._project.folder or "."
        return os.path.relpath(file, folder).replace(os.sep, "/")

    def source(self, file: str) -> str | None:
        """The path that an import writes for a file that a source gives, as
        `webui/web_ui.vard`; None for a file that no source gives."""
        real = os.path.realpath(file)
        for name, folder in self._project.sources.items():
            inside = os.path.relpath(real, os.path.realpath(folder))
            if inside != os.pardir and not inside.startswith(os.pardir + os.sep):
                return f"{name}/{inside.replace(os.sep, '/')}"
        return None

    # The description's side

    def _blocks(self) -> Generator[tuple[str, m.Describe, m.Describe]]:
        """Each description of the model: its file, the description as written, and
        the description with the words of its base."""
        for path, source in self._c.model.files.items():
            for block in source.describes:
                yield path, block, self._c.words.get(id(block), block)

    def _description(self, file: str, name: str) -> Description:
        for path, block, _ in self._blocks():
            if path == file and block.name == name:
                return Description(name, file, block.line)
        raise AssertionError(f"no description {name} in {file}")

    def _kind(self, element: m.Element) -> Kind:
        found = self._kinds.get(id(element))
        if found is not None:
            return found
        owner = self._c.owner.get(id(element))
        description = next(
            Description(block.name, path, block.line)
            for path, block, every in self._blocks()
            if block.name == owner and any(e is element for e in every.elements)
        )
        base = self._c.specializes.get(id(element))
        made = Kind(
            element.name,
            description,
            element.line,
            self._kind(base) if base is not None else None,
            tuple(
                Slot(
                    s.name,
                    s.type.line,
                    self._slot_type(s.type),
                    s.main,
                    s.subject,
                    s.reference,
                    s.variant,
                )
                for s in element.slots
                if not s.exposed
            ),
            tuple(
                Exposed(s.name, self._slot_type(s.type), s.subject)
                for s in element.slots
                if s.exposed
            ),
        )
        self._kinds[id(element)] = made
        return made

    def _slot_type(self, t: m.TypeRef) -> SlotType:
        holds = False
        for option in t.options or (t,):
            option = bare(option)
            decl = self._c.lookup(option.name, option.file) if option.file else None
            holds = holds or option.name == "element"
            holds = holds or (decl is not None and decl.kind == "element")
        return SlotType(
            "" if t.description is not None else t.name,
            t.optional,
            t.partial,
            self._slot_type(t.item) if t.item is not None else None,
            tuple(self._slot_type(option) for option in t.options),
            t.slot,
            holds,
        )

    def _action(self, name: str, file: str) -> Action | None:
        """The action that a name denotes in a file."""
        decl = self._c.lookup(name, file)
        action = decl.obj if decl is not None and decl.kind == "action" else None
        if not isinstance(action, m.DescribedAction):
            return None
        found = self._actions.get(id(action))
        if found is None:
            description = next(
                Description(block.name, path, block.line)
                for path, block, _ in self._blocks()
                if any(a is action for a in block.actions)
            )
            found = Action(
                action.name,
                description,
                action.line,
                tuple(Parameter(n, self._type(t)) for n, t in action.params),
            )
            self._actions[id(action)] = found
        return found

    # The model's side

    def _type(
        self,
        t: m.TypeRef,
        own: int | None = None,
        within: frozenset[int] = frozenset(),
    ) -> Type:
        """A type with its aliases followed, as `Model.type` gives it. A type of
        another kind keeps its own word as its kind. within holds the aliases of a
        list or a set whose items are being read: an alias that holds itself, as
        `type Tree: list[Tree]`, gives its items once and then a list without them."""
        if t.name in ("list", "set") and t.item is not None:
            return Type(t.name, t.optional, item=self._type(t.item, within=within))
        base, _ = self._c.unalias(t)
        if base is None:
            return Type(t.name, t.optional)
        if base.name in ("list", "set") and base.item is not None:
            if id(base) in within:
                return Type(base.name, t.optional)
            return Type(
                base.name,
                t.optional,
                item=self._type(base.item, within=within | {id(base)}),
            )
        if base.name == "decimal":
            return Type(
                "decimal", t.optional, precision=base.precision, scale=base.scale
            )
        if base.name == "text":
            return Type("text", t.optional, length=self._c.bound(t, own))
        if base.name in SCALAR_KINDS:
            return Type(base.name, t.optional)
        match self._c.resolve(base):
            case m.Enum(name=name, values=values):
                return Type(
                    "enum",
                    t.optional,
                    name,
                    tuple(v.name for v in values),
                    carrying=tuple(v.name for v in values if v.shape is not None),
                )
            case m.Shape(name=name, is_entity=entity) as shape:
                return Type(
                    "entity" if entity else "struct",
                    t.optional,
                    name,
                    record=self._record(shape),
                )
            case m.Input(name=name):
                return Type("input", t.optional, name)
            case (m.Shape(name=shape), m.FieldGroup(name=group)):
                return Type("group", t.optional, f"{shape}.{group}")
        return Type(base.name, t.optional)

    def _record(self, shape: m.Shape) -> Record:
        found = self._records.get(id(shape))
        if found is None:
            file = self._c.origin[id(shape)]
            fields = []
            for declared in shape.fields:
                made = Field(
                    declared.name,
                    file,
                    declared.line,
                    declared.identity,
                    declared.live,
                )
                self._declared[made] = declared
                self._ids[made] = f"{shape.name}.{declared.name}"
                fields.append(made)
            found = Record(
                shape.name,
                file,
                shape.line,
                shape.is_entity,
                tuple(fields),
                tuple(f for f in fields if f.identity),
            )
            self._records[id(shape)] = found
        return found

    def _input(self, declared: m.Input) -> Input:
        found = self._inputs.get(id(declared))
        if found is None:
            shape = self._c.shape_of(declared)
            record = self._record(shape) if shape is not None else None
            by_name = {f.name: f for f in record.fields} if record else {}
            names = list(self._c.input_fields(declared))
            whole = record is not None and all(name in by_name for name in names)
            found = Input(
                declared.name,
                self._c.origin[id(declared)],
                declared.line,
                declared.partial,
                record if whole else None,
                tuple(by_name[name] for name in names) if whole else (),
            )
            self._inputs[id(declared)] = found
        return found

    def _state(self, name: str, file: str) -> StateValue:
        declared = next(s for s in self._c.model.files[file].states if s.name == name)
        found = self._states.get(id(declared))
        if found is None:
            base, _ = self._c.unalias(declared.type)
            held = None
            if base is not None and base.name in ("set", "list"):
                held = self._c.resolve(base.item)
            record = self._record(held) if isinstance(held, m.Shape) else None
            state = State(
                name,
                file,
                declared.line,
                record.fields if record else (),
                record.key if record else (),
            )
            found = StateValue(state, record)
            self._states[id(declared)] = found
        return found

    def _host(self, host: m.DescribedHost) -> Host:
        found = self._hosts.get(id(host))
        if found is None:
            # The description that writes the entry. A name such as `Child.names`
            # reads it through a description that refines that one.
            description = next(
                Description(block.name, path, block.line)
                for path, block, _ in self._blocks()
                if any(held is host for held in block.hosts)
            )
            found = Host(host.name, description, host.line, self._type(host.type))
            self._hosts[id(host)] = found
        return found

    def _event(self, event: m.AppEvent) -> Event:
        found = self._events.get(id(event))
        if found is None:
            codes = []
            for name, declared in sorted(self._c.reports(event).items()):
                first = declared[0] if declared else None
                home = next(
                    (
                        path
                        for path, source in self._c.model.files.items()
                        if any(code is first for code in source.codes)
                    ),
                    "",
                )
                codes.append(
                    Code(
                        name,
                        home,
                        first.line if first is not None else 0,
                        first.message if first is not None else None,
                        tuple(
                            Parameter(n, self._type(t))
                            for n, t in (first.params if first is not None else ())
                        ),
                    )
                )
            found = Event(
                event.name,
                self._c.origin[id(event)],
                event.line,
                tuple(Parameter(n, self._type(t)) for n, t in event.params),
                tuple(Parameter(r.name, self._type(r.type)) for r in event.returns),
                tuple(codes),
            )
            self._events[id(event)] = found
        return found

    # The elements' values

    def _value(self, file: str, line: int, value: w.Value) -> Value:
        """A recorded value, read in the file that writes it. line is the line that a
        value of another form is reported at, where the value keeps none."""
        match value:
            case w.Literal(value=bool() as flag):
                return Flag(flag)
            case w.Literal(value=int() as whole):
                return Number(str(whole))
            case w.Literal(value=str() as number, decimal=True):
                return Number(number)
            case w.Literal(value=str() as text):
                return Text(text)
            case w.Absent():
                return Absent()
            case w.Field(name=name, shape=m.Shape() as shape):
                record = self._record(shape)
                held = next((f for f in record.fields if f.name == name), None)
                if held is None:
                    return self._unread(file, line)
                return FieldValue(held, record)
            case w.StateRef(name=name, file=home):
                return self._state(name, home)
            case w.HostRef(host=host):
                return HostValue(self._host(host))
            case w.Inserted(pieces=pieces, values=values, line=at):
                return InsertedText(
                    pieces, tuple(self._value(file, at, held) for held in values)
                )
            case w.Name(names=names):
                return NameValue(names)
            case w.Label(ident=ident, text=text):
                if text is None and ident is not None:
                    text = self._c.labels.said.get(ident)
                return LabelValue(ident, text)
            case w.Key(field=by, descending=descending, line=at):
                key = self._value(file, at, by)
                if isinstance(key, FieldValue):
                    return SortKey(key, descending)
                return self._unread(file, at)
            case w.Sent(word=m.Call() as call, values=values):
                decl = self._c.lookup(call.name, file)
                if decl is None or not isinstance(decl.obj, m.AppEvent):
                    return self._unread(file, call.line)
                event = self._event(decl.obj)
                names = [p.name for p in event.parameters]
                return Sent(event, self._arguments(file, names, call, values))
            case w.Sent(word=m.If(line=at)):
                return self._unread(file, at)
            case w.Ran(
                name=name,
                value=held,
                target=target,
                call=call,
                values=values,
                label=label,
                line=at,
            ):
                action = self._action(name, file)
                if action is None:
                    return self._unread(file, at or line)
                if target is None:
                    # An action that takes a label gives its value read as one.
                    held = held if label is None else label
                    given = None if held is None else self._value(file, line, held)
                    return Ran(action, given, None, ())
                top = self._elements.get(self._c.facts.declared[target])
                if top is None:
                    return self._unread(file, at or line)
                names = [p.name for p in top.parameters]
                arguments = (
                    self._arguments(file, names, call, values)
                    if call is not None
                    else ()
                )
                return Ran(action, None, top, arguments)
            case w.InputRef(input=declared):
                return InputValue(self._input(declared))
            case w.Child(id=ident):
                return Child(self._elements[ident])
            case w.Placed(key=key, call=call, values=values, inside=inside, when=when):
                top = self._elements.get(self._c.facts.declared[key])
                if top is None:
                    return self._unread(file, call.line)
                names = [p.name for p in top.parameters]
                arguments = self._arguments(file, names, call, values)
                return Placed(top, arguments, inside, when)
            case w.Other(line=at):
                return self._unread(file, at)
        return self._unread(file, line)

    def _unread(self, file: str, line: int) -> Unread:
        """A value that is given as the line that writes it. A declared element that
        the tree being read does not hold is such a value: an element under a
        description or an entry names an element of the interface that way."""
        text = self._c.model.files[file].source_lines[line - 1].strip()
        return Unread(line, text)

    def _arguments(
        self, file: str, params: list[str], call: m.Call, values: tuple[w.Value, ...]
    ) -> tuple[tuple[str, Value], ...]:
        """Each argument of a call under its parameter's name, in the order written."""
        names = [*params[: len(call.args)], *(name for name, _ in call.kwargs)]
        if len(names) != len(values):
            return ()
        return tuple(
            (name, self._value(file, call.line, value))
            for name, value in zip(names, values, strict=True)
        )

    def _reactions(self, node: w.Node) -> tuple[Reaction, ...]:
        """The element's own clauses, and after them each default reaction that it
        takes of the description through which its file reads its kind."""
        return tuple(
            self._reaction(clause, file, default)
            for clause, file, default in self._c.reactions_of(node)
        )

    def _reaction(self, clause: w.Clause, file: str, default: bool) -> Reaction:
        return Reaction(
            clause.outcome,
            clause.code,
            clause.names,
            tuple(self._value(file, clause.line, action) for action in clause.actions),
            file,
            clause.line,
            default,
        )


@dataclass(frozen=True)
class Project:
    """The project that names a plugin, as the plugin's generator reads it. file is
    the path of the project's `vard.toml`, which is the place of a problem of the
    settings. settings is the plugin's table of `[plugins]`."""

    file: str
    settings: Mapping[str, object]

    def model(self, file: str) -> Model:
        """The checked model of a file. The path is relative to the folder of
        `vard.toml`. A file that does not check is a `Problem`."""
        path = os.path.relpath(os.path.join(os.path.dirname(self.file), file))
        with _reported():
            return Model(Schema(application.load(path)))

    def interface(self) -> Interface:
        """The checked interface of the project: the elements that the files of
        `[project]` write. A project without `[project]` is a `Problem`. Each file
        is checked on its own, as `vard check FILE` checks it, and files that do not
        check are an `Unmapped` that holds each of their problems. The checks of
        the project as a whole, as the one that each file reaches a root, and the
        rules of descriptions are not run."""
        with _reported():
            found = projects.find_project(self.file)
        if not found.root_files:
            raise Problem(
                self.file, 1, "no [project] with roots and files; add it to vard.toml"
            )
        try:
            files, _ = project_check.checked(found)
        except project_check.Unchecked as e:
            raise Unmapped(
                [
                    Problem(file or self.file, line or 1, said)
                    for file, line, said in e.places
                ]
            ) from e
        with _reported():
            # One model of every file, where each element has one id.
            _, checker = application.analyze(project_check.one_model(files, found))
        return Interface(checker, found, files)


@dataclass(frozen=True)
class Plugin:
    """What a package adds to Vard. generate is the plugin's generator, if it has one.
    A generator gives the text of each file that it writes, by the file's path, which
    is relative to the folder of `vard.toml`. It raises `Problem` or `Unmapped` in place
    of the files."""

    generate: Callable[[Project], Mapping[str, str]] | None = None


# Why the reading of an element or of a type passes Python's recursion limit: Vard
# reads a type through its aliases, and an element's kind through the kinds that it
# specializes, by calls inside one another.
_ELEMENT_DEEP = (
    "it specializes another through too many others, or reads a type that nests too "
    "deep through its aliases"
)
_TYPE_DEEP = "it nests too deep through its aliases"


def _too_deep(file: str, line: int, read: str, cause: str) -> Problem:
    """The problem of a place whose reading passes Python's recursion limit."""
    return Problem(
        file,
        line,
        f"reading {read} passes Python's limit of {sys.getrecursionlimit()} nested "
        f"calls: {cause}",
    )


@contextmanager
def _reported() -> Generator[None]:
    """Report a problem of the checker's as a problem of the interface."""
    try:
        yield
    except CompileError as e:
        raise Problem(e.file, e.line, e.message) from e
