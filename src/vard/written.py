"""The elements of a model as written (docs/language-reference.md §8.1).

While the checker reads a file's declared elements (vard.interface), it records each
element, the slot that holds it, and the value of each slot that it sets. The standard
facts (vard.facts) give each element its id. Vard itself reads none
of this: it is for a command or a plugin that reads an interface (vard.command).

A value is recorded as what the core knows of it. A value of another form is recorded
as the line that writes it, so that no value is left out. A value of the host and a
text with insertions keep their line too: a reader may take that line, or what
they hold.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vard import model as m


@dataclass(frozen=True)
class Literal:
    """A quoted text without an insertion, a number, or `true` or `false`. A decimal
    number is its text, as a snapshot writes a decimal, and decimal says so."""

    value: str | int | bool
    decimal: bool = False


@dataclass(frozen=True)
class Field:
    """A field of the subject, with the entity or struct that declares it, if one does."""

    name: str
    shape: m.Shape | None
    type: m.TypeRef


@dataclass(frozen=True)
class StateRef:
    """A state, by its name and the file that declares it."""

    name: str
    file: str


@dataclass(frozen=True)
class HostRef:
    """A value of the host: a `host` entry without parameters, with the line that
    reads it."""

    host: m.DescribedHost
    line: int


@dataclass(frozen=True)
class Inserted:
    """A quoted text with insertions: pieces[i] precedes values[i], and the last piece
    follows the last value. Each value is one that the core knows, and line is the
    line that writes the text."""

    pieces: tuple[str, ...]
    values: tuple[Value, ...]
    line: int


@dataclass(frozen=True)
class Name:
    """A name in scope inside the element, or a field of its value, as `row.id`: a
    parameter, a `let`, or a name that the element or one around it exposes."""

    names: tuple[str, ...]


@dataclass(frozen=True)
class Sent:
    """What a slot of type `event` holds: a call of an event, or an `if` between two.
    values holds each argument of a call, in the order written. For an `if`, branches
    holds each call that it chooses, with its arguments."""

    word: object
    values: tuple[Value, ...] = ()
    branches: tuple[tuple[m.Call, tuple[Value, ...]], ...] = ()


@dataclass(frozen=True)
class Ran:
    """An action with the value after its name. When the value names a declared
    element, target is that element, by its file and name, and call and values give
    its arguments, in the order written, if the line writes any. For an action that
    takes a label, label is the words after its name read as a label, and value is
    the one word read as any other value, or None for an id with its text. line is
    the line that writes the action."""

    name: str
    value: Value | None
    target: tuple[str, str] | None
    call: m.Call | None = None
    values: tuple[Value, ...] = ()
    label: Value | None = None
    line: int | None = None


@dataclass(frozen=True)
class InputRef:
    input: m.Input


@dataclass(frozen=True)
class Child:
    """An element that the slot's lines write."""

    id: int


@dataclass(frozen=True)
class Placed:
    """A declared element that a line names, by its file and name, with the call that
    gives its arguments, and each argument in the order written. inside is false in a
    slot marked `reference`, whose element is shown elsewhere. when says that the line
    stands under `when`."""

    key: tuple[str, str]
    call: m.Call
    values: tuple[Value, ...]
    inside: bool
    when: bool


@dataclass(frozen=True)
class Absent:
    """`absent`: no value, with the line that writes it."""

    line: int


@dataclass(frozen=True)
class Label:
    """A label: its id, if it has one, and the text that its line gives it, if the
    line gives one. A text alone has no id, but as the whole value of an element's
    `label` slot, where it keeps the id of the line."""

    ident: str | None
    text: str | None
    line: int


@dataclass(frozen=True)
class Key:
    """One sort key: a field of the subject, descending after `desc`."""

    field: Field
    descending: bool
    line: int


@dataclass(frozen=True)
class Clause:
    """An `on success` or `on refused` clause of an element: its outcome, the code
    of `on refused CODE`, the names that bind the code's arguments, and its actions
    in order, each a `Ran` or, for an action of another form, an `Other`."""

    outcome: str
    code: str | None
    names: tuple[str, ...]
    actions: tuple[Value, ...]
    line: int


@dataclass(frozen=True)
class Other:
    """A value of another form: the line that writes it."""

    line: int


Value = (
    Literal
    | Field
    | StateRef
    | HostRef
    | Inserted
    | Name
    | Absent
    | Label
    | Key
    | Sent
    | Ran
    | InputRef
    | Child
    | Placed
    | Other
)


@dataclass
class Node:
    """One element. name and params are those of a declared element. parent is the
    element whose lines write this one, and slot the slot of the parent that holds it;
    an element that a clause writes has a parent and no slot. when says that the
    element's own line, or its declaration, stands under `when`. conditional holds the
    slots that a line sets under `when`, conditioned the first such line of each, and
    lines the line that first sets each
    slot. lets holds the names of its `let` lines. called is the name before the colon
    of an element whose main value follows the colon, as `overview` in
    `tab overview "Overview": OverviewTab`. through is the description
    through which the element's file reads its kind, as its file and its name: the
    one that gives the file the kind's name, or, for a kind that the file does not
    name, the one that declares the kind. clauses holds the element's own clauses,
    in order."""

    id: int
    element: m.Element
    file: str
    line: int
    name: str | None = None
    params: tuple[tuple[str, m.TypeRef], ...] = ()
    parent: int | None = None
    slot: str | None = None
    when: bool = False
    slots: dict[str, list[Value]] = field(default_factory=dict)
    conditional: set[str] = field(default_factory=set)
    conditioned: dict[str, int] = field(default_factory=dict)
    lines: dict[str, int] = field(default_factory=dict)
    lets: tuple[str, ...] = ()
    called: str | None = None
    through: tuple[str, str] | None = None
    clauses: list[Clause] = field(default_factory=list)


@dataclass
class Written:
    """The elements of a model, by id, and the default clauses of its descriptions,
    each by the id of the clause as parsed."""

    nodes: dict[int, Node] = field(default_factory=dict)
    defaults: dict[int, Clause] = field(default_factory=dict)
    # The element under a description or under an entry of one, by the file and the
    # line of the description's or the entry's declaration.
    under: dict[tuple[str, int], int] = field(default_factory=dict)

    def add(self, node: Node) -> None:
        self.nodes[node.id] = node

    def set(self, ident: int, slot: str, value: Value) -> None:
        self.nodes[ident].slots.setdefault(slot, []).append(value)
