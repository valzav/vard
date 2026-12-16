"""Interface elements: element lines read by the vocabulary (docs/language-reference.md §8).

The grammar reads only the shape of an element line. This module decides, from the
`describe` blocks in scope, which words are slots, element kinds, declared elements, or
values, and checks their names. It also checks the names in scope inside each element,
which field a bare name reads, the sorts of slot values, and the arguments of events,
actions, and placed elements. It also checks the fields that `data_ref` values, lists
of fields, and sort keys name, and reads labels (docs/language-reference.md §8.4; labels.py
keeps the ids and their texts). It checks the rules of outcomes: `on success` and `on
refused` follow the element's own `sends`, a code is one its events can report, and
`resend` stands inside `on refused`. It does not check presence: an element does not send an event while an argument for a
required parameter is missing. While it reads a file's declared elements, it states
their standard facts (vard.facts) for the rules of descriptions, and records the elements
as written (vard.written).
"""

from __future__ import annotations

import sys
import traceback
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from vard import model as m
from vard.facts import Facts, text
from vard.parse import RULE_CODES
from vard.written import (
    Absent,
    Child,
    Clause,
    Field,
    HostRef,
    InputRef,
    Inserted,
    Key,
    Label,
    Literal,
    Name,
    Node,
    Other,
    Placed,
    Ran,
    Sent,
    StateRef,
    Value,
    Written,
)

if TYPE_CHECKING:
    from vard.application import _Checker

# A slot of these types holds when a comma item writes its name alone.
FLAG_TYPES = {"bool", "condition"}
# The key under which an element's env holds what a bare name reads: a Subject, or None
# when its sort is unknown.
SUBJECT = "<subject>"
# The key under which an element's env holds, inside `on refused`, the events that the
# clause follows, for `resend`.
REFUSED = "<refused>"
# The sorts that slots of these types hold.
SORTS = {"text": "text", "int": "int", "bool": "bool"}
# The sorts that a sort key may have; an enum orders by declaration.
SORTABLE = {"number", "date", "timestamp", "text"}
UNSET = object()  # an element that marks no subject, or does not set its subject slot


# What holds an element of a kind that is declared `for describe`, `for host`, or
# `for action`.
PLACES = {
    "describe": "a description",
    "host": "a host entry",
    "action": "an action entry",
}


def _nesting(error: RecursionError) -> bool:
    """Whether elements read inside one another used up the stack: the calls from the
    outermost element that the error passed through to the innermost outnumber the
    calls under the innermost one. A loop under one element, as of a type that names
    itself, leaves most of the calls under it."""
    calls = traceback.extract_tb(error.__traceback__)
    elements = [
        i
        for i, c in enumerate(calls)
        if c.name == "instance" and c.filename == __file__
    ]
    if not elements:
        return False
    return elements[-1] - elements[0] > len(calls) - 1 - elements[-1]


def name_of(word: object) -> str | None:
    """The name a word is, if it is a bare name."""
    if isinstance(word, m.Path) and len(word.names) == 1 and not word.marked:
        return word.names[0]
    return None


def kind_name(word: object) -> str | None:
    """The name a word gives an element kind: a bare name, or a word qualified by a
    description's name, as in `AdminUI.field`."""
    if isinstance(word, m.Path) and len(word.names) in (1, 2) and not word.marked:
        return ".".join(word.names)
    return None


def via_of(kind: str) -> str | None:
    """The description that qualifies a kind, as `AdminUI` in `AdminUI.field`."""
    return kind.split(".", 1)[0] if "." in kind else None


def single_name(items: tuple[m.UiItem, ...]) -> str | None:
    if len(items) == 1 and len(items[0]) == 1:
        return name_of(items[0][0])
    return None


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def bare(t: m.TypeRef) -> m.TypeRef:
    """The type without `list[...]`."""
    return t.item if t.name == "list" and t.item is not None else t


def is_list(t: m.TypeRef) -> bool:
    return t.name == "list"


def kwarg(word: object) -> bool:
    return isinstance(word, tuple) and word[:1] == ("kwarg",)


def one_list(t: m.TypeRef) -> bool:
    """Whether a slot of type t, which holds one value, takes a list in brackets as that
    value: a slot of type `collection` or `value`."""
    return not is_list(t) and any(
        option.name in ("collection", "value") for option in t.options or (t,)
    )


def plain_items(ui: m.UiList) -> bool:
    """Whether every item of a list in brackets is a value without words."""
    return all(len(item) == 1 and not kwarg(item[0]) for item in ui.items)


def list_value(ui: m.UiList) -> m.ListLit:
    """A list in brackets as one value."""
    return m.ListLit(tuple(item[0] for item in ui.items), ui.line)  # type: ignore[misc]


def unpassable(action: m.DescribedAction) -> str | None:
    """An interface passes an action one value, so it runs only an action with at most
    one parameter; an event's `effects:` may name any action."""
    if len(action.params) <= 1:
        return None
    return (
        f"action {action.name} takes {len(action.params)} parameters; an interface "
        "passes an action one value"
    )


def conjuncts(e: object) -> list[object]:
    """The items of `A and B and ...`."""
    if isinstance(e, m.Logic) and e.op == "and":
        return [x for item in e.items for x in conjuncts(item)]
    return [e]


@dataclass(frozen=True)
class Subject:
    """What a bare name inside an element reads: the fields of the subject's sort, and
    for each field the entity or struct that declares it, whose name qualifies the
    field's label id."""

    name: str
    fields: dict[str, m.TypeRef]
    owners: dict[str, m.Shape]
    # The names that hold the subject, such as a form's `draft` or a table's `row`, so
    # that `draft.status` names a field of the subject as `status` does.
    names: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Instance:
    """One element as written: the words after its kind, the slot items after commas,
    the main value after its colon, and its block."""

    element: m.Element
    words: tuple[object, ...]
    items: tuple[m.UiItem, ...]
    tail: tuple[m.UiItem, ...] | None
    block: tuple[object, ...]
    line: int
    # The description through which the element was named, as `AdminUI` in
    # `AdminUI.picker`; a line inside it without a kind takes that description's word.
    via: str | None = None


@dataclass(frozen=True)
class Kinds:
    """The element kinds a slot holds. Each base is the element its type names in the
    file that declares the slot; a line's element must be a base or a specialization
    of one, compared by identity, since two descriptions may each declare an element of
    the same name. `any` is the core slot type `element`. implicit is the element that
    a line without a kind makes, with the specialization that applies where it stands,
    and via the description through which implicit was named."""

    any: bool
    bases: tuple[m.Element, ...]
    implicit: m.Element | None = None
    via: str | None = None


@dataclass
class Inside:
    """The names inside one element. base holds the names that the slots defining the
    element's own names read; env adds those names and the subject. outer is the
    enclosing element's env, which a declared name joins."""

    inst: Instance
    outer: dict
    base: dict
    env: dict
    deriving: set[str]
    events: tuple[m.AppEvent, ...] = ()  # the events that the element's sends sends

    def reading(self, slot: m.Slot) -> dict:
        return self.base if slot.name in self.deriving else self.env


class Elements:
    def __init__(
        self,
        checker: _Checker,
        facts: Facts | None = None,
        tree: Written | None = None,
    ):
        self.c = checker
        # The standard facts that the elements state, and the id of the element whose
        # lines are being read; None when the reading states no facts.
        self.facts = facts
        self.current: int | None = None
        # The elements as written, which a reading that states the facts records.
        self.tree = tree
        # The names that the declared element being checked declares, the line that
        # declares each, and the element's name.
        self.names: dict[str, m.TypeRef | None] = {}
        self.declared_at: dict[str, int] = {}
        self.top = ""
        # The elements that a line without a kind is being read as, each with the
        # line's first word, so that a kind whose main slot holds the kind itself
        # does not read one value as an element inside itself without end.
        self.implied: set[tuple[int, int]] = set()
        # Whether an element's reading passed Python's recursion limit.
        self.cut = False

    def report(self, line: int, message: str) -> None:
        self.c.report(line, message)

    # Declarations of the vocabulary

    def kind(self, name: str, file: str = "") -> m.Element | None:
        """The element a name denotes; a slot type's name resolves in the file that
        declares the slot."""
        decl = self.c.lookup(name, file)
        if decl is not None and decl.kind == "element":
            return decl.obj  # type: ignore[return-value]
        return None

    def declared(self, word: object) -> m.UiDecl | None:
        name = word.name if isinstance(word, m.Call) else name_of(word)
        decl = self.c.lookup(name) if name else None
        if decl is not None and decl.kind == "ui":
            return decl.obj  # type: ignore[return-value]
        return None

    def slots(self, element: m.Element) -> dict[str, m.Slot]:
        return {s.name: s for s in element.slots if not s.exposed}

    def main(self, element: m.Element) -> m.Slot | None:
        return next((s for s in element.slots if s.main), None)

    def kinds(self, t: m.TypeRef, via: str | None = None) -> Kinds | None:
        """The element kinds a slot of this type holds, or None if it holds no element.
        via is the description through which the slot's element was named."""
        any_kind = False
        bases: list[m.Element] = []
        for option in t.options or (t,):
            option = bare(option)
            if option.name == "element":
                any_kind = True
            elif (element := self.kind(option.name, option.file)) is not None:
                bases.append(element)
        if not any_kind and not bases:
            return None
        if any_kind or len(bases) != 1:
            return Kinds(any_kind, tuple(bases))
        return Kinds(False, tuple(bases), *self.applying(bases[0], via))

    def applying(
        self, base: m.Element, via: str | None
    ) -> tuple[m.Element, str | None]:
        """The element that a line without a kind makes where a slot holds base: the
        specialization of base that the description of the enclosing element has, or
        else the one that the file being checked names by base's name, or else base;
        with the description through which it was named."""
        names = [(f"{via}.{base.name}", via)] if via else []
        for name, named in (*names, (base.name, None)):
            element = self.kind(name)
            if element is not None and self.c.descends(element, base):
                return element, named
        return base, None

    def fits(self, kinds: Kinds, element: m.Element) -> bool:
        return kinds.any or any(self.c.descends(element, b) for b in kinds.bases)

    def allowed(self, kinds: Kinds, written: str, join: str = ", ") -> str:
        """The kinds a slot holds, for a message about a line that wrote one. A kind
        written qualified meets the bases qualified, since their names may match."""
        if "." in written:
            names = [self.c.element_name(b) for b in kinds.bases]
        else:
            names = [b.name for b in kinds.bases]
        return join.join(sorted(names + (["element"] if kinds.any else [])))

    # Declared elements

    def decl(self, d: m.UiDecl) -> dict[str, m.TypeRef | None]:
        """Check a declared element; returns the names it declares, which lines
        outside it read qualified by its name."""
        self.names, self.declared_at, self.top = {}, {}, d.name
        env = self.c.params(d.params)
        element = self.kind(d.kind)
        if element is None:
            self.report(d.line, f"{d.kind} is not a described element")
            return self.names
        # The title after the name sets the title slot, as one after a line's kind does.
        title = (m.Str(d.title, d.line),) if d.title is not None else ()
        saved = self.c.presence
        self.c.presence = False
        try:
            self.condition(d.when, env)
            inst = Instance(element, title, (), None, d.body, d.line, via_of(d.kind))
            try:
                ident = self.instance(inst, env, {}, declared=d.name)
            except RecursionError as error:
                self.too_deep(d.line, error)
                ident = None
        finally:
            self.c.presence = saved
        if self.tree is not None and ident is not None:
            node = self.tree.nodes[ident]
            node.name, node.params, node.when = d.name, d.params, d.when is not None
        return self.names

    def too_deep(self, line: int, error: RecursionError) -> None:
        """Report the element at line, whose elements nest so deep that reading them
        passed Python's recursion limit. The problem is the element's, so it is reported
        also where the checker reads the element quietly, for the names it declares. A
        RecursionError of another cause, as a loop of the checker, is raised again."""
        if not _nesting(error):
            raise error
        self.cut = True
        saved, self.c.quiet = self.c.quiet, False
        try:
            self.report(
                line,
                "reading this element passes Python's limit of "
                f"{sys.getrecursionlimit()} nested calls: it holds, or reads the names "
                "of, too many elements inside one another",
            )
        finally:
            self.c.quiet = saved

    def served(self, block: m.Describe) -> None:
        """Read the element under a description and under each of its entries
        (§7.4). The lines under an entry read the entry's parameters."""
        self.under(block.line, block.served, "describe", block.name, {})
        for host in block.hosts:
            scope = dict(host.params or ())
            self.under(host.line, host.served, "host", host.name, scope)
        for action in block.actions:
            scope = dict(action.params)
            self.under(action.line, action.served, "action", action.name, scope)

    def under(
        self,
        declared: int,
        lines: tuple[m.UiLine, ...],
        here: str,
        name: str,
        env: dict,
    ) -> None:
        """Read the element lines under a description or an entry: one element, of a
        kind that is declared for this place. declared is the line that declares the
        description or the entry, here its place, and name its name."""
        # Each holder's element declares its own names, as each declared element does.
        self.names, self.declared_at, self.top = {}, {}, name
        for extra in lines[1:]:
            self.report(
                extra.line,
                f"{name} holds a second element; {PLACES[here]} holds at most one",
            )
        if not lines:
            return
        line = lines[0]
        words = line.items[0]
        written = kind_name(words[0] if words else None) or ""
        element = self.kind(written)
        if element is None:
            said = (
                RULE_CODES
                if written == "codes" and line.colon
                else f"a line under {name} writes its element: start it with the "
                "element's kind"
            )
            self.report(line.line, said)
            return
        place = self.c.place_of(element)
        if place is None:
            self.report(
                line.line,
                f"{element.name} has no place under {PLACES[here]}; declare it as "
                f"`element {element.name} for {here}`",
            )
            return
        if place != here:
            self.report(
                line.line,
                f"{element.name} stands under {PLACES[place]}, and {name} is "
                f"{PLACES[here]}",
            )
            return
        when = line.when is not None or line.tail_when is not None
        inst = Instance(
            element,
            words[1:],
            line.items[1:],
            line.tail,
            line.block,
            line.line,
            via_of(written),
        )
        saved = self.c.presence
        self.c.presence = False
        try:
            self.condition(line.when, env)
            self.condition(line.tail_when, env)
            try:
                ident = self.instance(inst, env, {}, when=when, served=True)
            except RecursionError as error:
                self.too_deep(line.line, error)
                ident = None
        finally:
            self.c.presence = saved
        if self.tree is not None and ident is not None:
            self.tree.under[self.c.file, declared] = ident

    def instance(
        self,
        inst: Instance,
        outer: dict,
        seen: dict[str, int],
        listing: bool = False,
        declared: str | None = None,
        placed: bool = True,
        slot: str | None = None,
        when: bool = False,
        served: bool = False,
    ) -> int | None:
        """Check one element; seen holds the slots it sets. listing is true when it
        is an item of a list slot, where a comma never starts the next item;
        declared is the element's name when a declaration declares it; and placed is
        false for an element written in a `reference` slot or an action's argument,
        which is shown elsewhere. slot is the slot of the enclosing element that holds
        it, and when says that its line stands under `when`. served is true for the
        element under a description or an entry, the one place of a kind that is
        declared for a place. The standard facts gain
        the element, the element it is written inside, and, for a declared element, its
        id, which the lines that place it read. Returns the element's id, when the
        reading states the facts."""
        place = None if served else self.c.place_of(inst.element)
        if place is not None:
            self.report(
                inst.line,
                f"{inst.element.name} stands under {PLACES[place]}, and not here",
            )
        enclosing = self.current
        if self.facts is not None:
            kind = self.c.kind_key(inst.element)
            self.current = self.facts.add(kind, self.c.file, inst.line)
            if enclosing is not None:
                held = self.facts.inside if placed else self.facts.written
                held.add((self.current, enclosing))
            if declared is not None:
                self.facts.declared[(self.c.file, declared)] = self.current
            if self.tree is not None:
                self.record(inst, enclosing, slot, when)
        try:
            self.read(inst, outer, seen, listing)
            return self.current if self.facts is not None else None
        finally:
            self.current = enclosing

    def record(
        self, inst: Instance, enclosing: int | None, slot: str | None, when: bool
    ) -> None:
        """Record the element being read, and that a slot of the enclosing element
        holds it."""
        assert self.tree is not None and self.current is not None
        head = inst.block[0] if inst.block else None
        bound = isinstance(head, tuple) and head[:1] == ("bindings",)
        lets = tuple(b.name for b in head[1]) if bound else ()  # type: ignore[index]
        node = Node(self.current, inst.element, self.c.file, inst.line)
        node.parent, node.slot, node.when, node.lets = enclosing, slot, when, lets
        node.through = self.through(inst)
        self.tree.add(node)
        if enclosing is not None and slot is not None:
            self.tree.set(enclosing, slot, Child(self.current))
            self.tree.nodes[enclosing].lines.setdefault(slot, inst.line)

    def through(self, inst: Instance) -> tuple[str, str] | None:
        """The description through which the file being read reads an element's
        kind, as its file and its name: the one that gives the file the kind's name,
        or, for a kind that the file does not name, the one that declares the
        kind."""
        element = inst.element
        name = f"{inst.via}.{element.name}" if inst.via else element.name
        decl = self.c.lookup(name)
        named = decl.file if decl is not None and decl.obj is element else None
        owner = self.c.owner.get(id(element))
        for path, source in self.c.model.files.items():
            if named is not None and path != named:
                continue
            for block in source.describes:
                if named is None and block.name != owner:
                    continue
                every = self.c.words.get(id(block), block)
                if any(e is element for e in every.elements):
                    return path, block.name
        return None

    def note(self, slot: str, value: Value, line: int | None = None) -> None:
        """Record a value that the element being read sets a slot to. line is the
        line of a value that sets the slot with no line of the slot's own."""
        if self.tree is not None and self.current is not None:
            self.tree.set(self.current, slot, value)
            if line is not None:
                self.tree.nodes[self.current].lines.setdefault(slot, line)

    def held(self, word: object, env: dict, line: int) -> Value:
        """A value as the elements as written record it: what the core knows of it, or
        else the line that writes it."""
        match word:
            case m.Str(value=value) | m.Int(value=value) | m.Bool(value=value):
                return Literal(value)
            case m.Dec(text=number):
                return Literal(number, True)
            case m.Neg(expr=m.Int(value=whole)):
                return Literal(-whole)
            case m.Neg(expr=m.Dec(text=number)):
                return Literal(f"-{number}", True)
            case m.Absent():
                return Absent(line)
            case m.Template(pieces=pieces, parts=parts):
                # A text whose every insertion the core knows. One insertion of
                # another form, as a call, leaves the whole text a line.
                values = tuple(self.held(part, env, line) for part in parts)
                if any(isinstance(value, Other) for value in values):
                    return Other(line)
                return Inserted(pieces, values, line)
            case m.Path(names=names, marked=False):
                if names[0] in env:
                    return Name(names)
                # A state, also one that the file reads qualified, as `Data.items`.
                decl = self.c.lookup(".".join(names))
                if decl is not None and isinstance(decl.obj, m.State):
                    return StateRef(decl.obj.name, decl.file)
                if (
                    decl is not None
                    and isinstance(decl.obj, m.DescribedHost)
                    and decl.obj.params is None
                ):
                    return HostRef(decl.obj, line)
                subject = env.get(SUBJECT)
                if (
                    len(names) == 1
                    and decl is None
                    and isinstance(subject, Subject)
                    and names[0] in subject.fields
                ):
                    return Field(
                        names[0], subject.owners.get(names[0]), subject.fields[names[0]]
                    )
        return Other(line)

    def branches(
        self, word: object, env: dict, line: int
    ) -> tuple[tuple[m.Call, tuple[Value, ...]], ...]:
        """Each call that an `if` between events chooses, with its arguments."""
        match word:
            case m.If(then=a, otherwise=b):
                return (
                    *self.branch(a, env, line),
                    *self.branch(b, env, line),
                )
        return ()

    def branch(
        self, word: object, env: dict, line: int
    ) -> tuple[tuple[m.Call, tuple[Value, ...]], ...]:
        if isinstance(word, m.Call):
            return ((word, self.values(word, env, line)),)
        return self.branches(word, env, line)

    def values(self, word: object, env: dict, line: int) -> tuple[Value, ...]:
        """Each argument of a call, in the order written."""
        if not isinstance(word, m.Call):
            return ()
        written = (*word.args, *(value for _, value in word.kwargs))
        return tuple(self.held(value, env, line) for value in written)

    def read(
        self, inst: Instance, outer: dict, seen: dict[str, int], listing: bool
    ) -> None:
        inside = self.inside(inst, outer)
        self.header(inside, seen)
        for item in inst.items:
            self.slot_item(inside, seen, item, listing)
        if inst.tail is not None:
            main = self.main(inst.element)
            if main is None:
                self.report(inst.line, f"element {inst.element.name} has no main slot")
            else:
                self.set(inst.element, seen, main.name, inst.line)
                self.value(inside, main, inst.tail, (), inst.line)
        if inst.block:
            self.body(inside, inst.block, seen)
        self.unset(inst, seen)

    def unset(self, inst: Instance, seen: dict[str, int]) -> None:
        """Report the slots that an element leaves unset: only a slot of type `T?` or
        `bool` may stay unset, and an unset `bool` slot is false."""
        names = [
            slot.name
            for slot in self.slots(inst.element).values()
            if not slot.type.optional
            and self.c.sort(slot.type) != "bool"
            and slot.name not in seen
        ]
        if names:
            slots = "slots" if len(names) > 1 else "slot"
            self.report(
                inst.line,
                f"{inst.element.name} leaves {slots} {', '.join(names)} unset; only a "
                "slot of type T? or bool may stay unset",
            )

    def body(self, inside: Inside, entries: tuple[object, ...], seen: dict) -> None:
        for entry in entries:
            match entry:
                case m.UiLine():
                    self.line(inside, entry, seen)
                case m.Reaction():
                    self.reaction(inside, entry)
                case m.UiReaction():
                    self.ui_reaction(inside, entry)

    def line(self, inside: Inside, line: m.UiLine, seen: dict[str, int]) -> None:
        """A line of an element's block: `slot: value`, or an item of the main slot. A
        name alone on a line is never a slot, so a flag there is written `NAME: true`."""
        element = inside.inst.element
        self.condition(line.when, inside.env)
        self.condition(line.tail_when, inside.env)
        name = single_name(line.items)
        slots = self.slots(element)
        if line.colon and name is not None and name in slots:
            self.set(element, seen, name, line.line)
            conditional = line.when is not None or line.tail_when is not None
            if conditional and self.tree is not None and self.current is not None:
                node = self.tree.nodes[self.current]
                node.conditional.add(name)
                node.conditioned.setdefault(name, line.line)
            if conditional and slots[name].variant:
                self.report(
                    line.line,
                    f"slot {name} of {element.name} is a variant, so its line takes "
                    "no `when`",
                )
            # The parser drops `>` lines, so a block of them alone leaves no value.
            if line.tail or line.block:
                self.value(inside, slots[name], line.tail, line.block, line.line)
            else:
                self.report(line.line, f"slot {name} of {element.name} needs a value")
            return
        hint = ""
        if name is not None and name in slots and not line.colon:
            value = "true" if bare(slots[name].type).name in FLAG_TYPES else "VALUE"
            hint = f"; a slot on a line of its own takes a colon, as `{name}: {value}`"
        main = self.main(element)
        if main is None:
            self.report(line.line, f"element {element.name} has no main slot{hint}")
            return
        kinds = self.kinds(main.type, inside.inst.via)
        if kinds is None:
            self.report(
                line.line,
                f"element {element.name} takes no element in its main slot{hint}",
            )
            return
        seen.setdefault(main.name, line.line)
        self.written(main.name)
        self.element_line(
            kinds,
            line,
            inside.env,
            places=not main.reference,
            hint=hint,
            slot=main.name,
        )

    def set(
        self, element: m.Element, seen: dict[str, int], name: str, line: int
    ) -> None:
        """Record that one element sets a slot; a slot that holds one value is set once.
        The standard facts record a slot that holds one value as set; value() records
        a list slot that holds an item."""
        slot = self.slots(element).get(name)
        if slot is not None and not is_list(slot.type) and name in seen:
            self.report(
                line, f"{element.name} sets {name} twice; first on line {seen[name]}"
            )
        seen.setdefault(name, line)
        if self.tree is not None and self.current is not None:
            # A slot that is set to an empty list holds no value, and is set.
            self.tree.nodes[self.current].slots.setdefault(name, [])
            self.tree.nodes[self.current].lines.setdefault(name, line)
        if slot is not None and not is_list(slot.type):
            self.written(name)

    def quoted(self, name: str, word: object) -> None:
        """Record in the standard facts the quoted text that a slot of the current
        element holds; a rule finds no text in another value, which it would have to
        evaluate."""
        if not isinstance(word, (m.Str, m.Template)):
            return
        if self.facts is not None and self.current is not None:
            pieces = word.pieces if isinstance(word, m.Template) else (word.value,)
            self.facts.slot_value.add((self.current, name, text(pieces)))

    def written(self, name: str) -> None:
        """Record in the standard facts that the current element sets a slot."""
        if self.facts is not None and self.current is not None:
            self.facts.slot_set.add((self.current, name))

    # The names inside an element

    def inside(self, inst: Instance, outer: dict) -> Inside:
        """The names an element's lines read, in order: the enclosing element's, its
        exposed names, and its `let` names; then the exposed names that are items of its
        slots, and its subject."""
        element = inst.element
        base = dict(outer)
        deriving: set[str] = set()
        for slot in element.slots:
            target = slot.type.item if slot.type.name == "name" else slot.type
            if target is not None and target.slot is not None:
                deriving.add(target.slot)
            if slot.subject and not slot.exposed:
                deriving.add(slot.name)
        subject: object = UNSET
        for slot in element.slots:
            if slot.exposed and slot.type.slot is None:
                base[slot.name] = self.exposed(inst, slot)
                if slot.subject:
                    subject = self.exposed_subject(inst, slot, base[slot.name])
        if subject is not UNSET:
            base[SUBJECT] = subject
        head = inst.block[0] if inst.block else None
        if isinstance(head, tuple) and head[:1] == ("bindings",):
            self.lets(head[1], base)
        env = dict(base)
        for slot in element.slots:
            if slot.exposed and slot.type.slot is not None:
                item = self.item_of(inst, slot.type.slot, base)
                word = self.slot_word(inst, slot.type.slot)
                if item is not None and word is not None:
                    env[slot.name] = self.c.item_of(item, word, base)
                else:
                    env[slot.name] = item
            elif slot.subject and not slot.exposed:
                subject = self.slot_subject(inst, slot, base)
                if subject is not UNSET:
                    env[SUBJECT] = subject
        return Inside(inst, outer, base, env, deriving, self.sent_events(inst))

    def sent_events(self, inst: Instance) -> tuple[m.AppEvent, ...]:
        """The events that an element's `sends` sends: each branch of `if`."""
        found: list[m.AppEvent] = []

        def visit(word: object) -> None:
            match word:
                case m.If(then=a, otherwise=b):
                    visit(a)
                    visit(b)
                case m.Call(name=name):
                    decl = self.c.lookup(name)
                    event = (
                        decl.obj if decl is not None and decl.kind == "event" else None
                    )
                    if isinstance(event, m.AppEvent) and all(
                        e is not event for e in found
                    ):
                        found.append(event)

        for slot in inst.element.slots:
            if not slot.exposed and bare(slot.type).name == "event":
                for item in self.slot_values(inst, slot.name):
                    visit(item[0])
        return tuple(found)

    def lets(self, bindings: tuple[m.Binding, ...], env: dict) -> None:
        """Add an element's `let` names to the names its lines read. A `let` reads
        another wherever their lines stand (§8.2), so each takes its type after the
        ones that it reads. A name joins the names in scope when its `let` has its
        type, so where no `let` reads a lower one, each is read as its line stands."""
        taken = set(env)
        for b in bindings:
            if b.name in taken:
                self.report(b.line, f"let {b.name} shadows a name in scope")
            taken.add(b.name)
        for b, early in self.c.binding_order(bindings, "let"):
            # Only a `let` on a cycle reads one that has no type yet: no type is known.
            for name in early:
                env[name] = None
            env[b.name] = self.c.expr(b.expr, env)

    def exposed(self, inst: Instance, slot: m.Slot) -> m.TypeRef | None:
        """The type of an exposed name that is not an item of a slot. A patch of the
        element's input is a patch of the input that its input slot names, when it names
        one."""
        t = slot.type
        if t.description is not None:
            return None
        if t.name == "input":
            inputs = self.inputs(inst)
            if len(inputs) != 1:
                return None
            return m.TypeRef(inputs[0].name, inst.line, file=self.c.file)
        return t

    def inputs(self, inst: Instance) -> list[m.Input]:
        """The inputs that the element's input slot names."""
        found = []
        for slot in inst.element.slots:
            if slot.exposed or bare(slot.type).name != "input":
                continue
            for item in self.slot_values(inst, slot.name):
                name = name_of(item[0]) if item else None
                decl = self.c.lookup(name) if name else None
                if decl is not None and isinstance(decl.obj, m.Input):
                    found.append(decl.obj)
        return found

    def exposed_subject(self, inst: Instance, slot: m.Slot, t: m.TypeRef | None):
        """The subject that an exposed name marks: for a patch of the element's inputs,
        the fields of every input it names."""
        if slot.type.name == "input":
            inputs = self.inputs(inst)
            if not inputs:
                return None
            fields: dict[str, m.TypeRef] = {}
            owners: dict[str, m.Shape] = {}
            for inp in inputs:
                shape = self.c.shape_of(inp)
                for name, ft in self.c.input_fields(inp).items():
                    fields.setdefault(name, ft)
                    if shape is not None:
                        owners.setdefault(name, shape)
            name = " or ".join(i.name for i in inputs)
            return Subject(name, fields, owners, frozenset({slot.name}))
        return self.subject_of(t, frozenset({slot.name}))

    def slot_subject(self, inst: Instance, slot: m.Slot, env: dict):
        """The subject that a slot marks; each item of a collection, which the names
        exposed as its items hold."""
        word = self.slot_word(inst, slot.name)
        if word is None:
            return UNSET
        t = self.c.quietly(word, env, False)
        if t is not None and t.item is not None:
            items = inst.element.slots
            names = frozenset(
                s.name for s in items if s.exposed and s.type.slot == slot.name
            )
            return self.subject_of(self.c.item_type(t), names)
        name = name_of(word)
        return self.subject_of(t, frozenset({name} if name else ()))

    def subject_of(
        self, t: m.TypeRef | None, names: frozenset[str] = frozenset()
    ) -> Subject | None:
        found = self.c.fields_of(t)
        if found is None:
            return None
        shape = self.c.shape_of(self.c.resolve(t))
        owners = dict.fromkeys(found[1], shape) if shape is not None else {}
        return Subject(found[0], found[1], owners, names)

    def item_of(self, inst: Instance, name: str, env: dict) -> m.TypeRef | None:
        """The type of one item of the collection that the element sets a slot to."""
        word = self.slot_word(inst, name)
        if word is None:
            return None
        t = self.c.item_type(self.c.quietly(word, env, False))
        return None if t is None else replace(t, optional=False)

    # The values an element sets

    def slot_values(self, inst: Instance, name: str) -> list[m.UiItem]:
        """The items an element sets a slot to, as written."""
        element = inst.element
        main = self.main(element)
        slot = self.slots(element).get(name)
        if main is not None and main.name == name:
            if inst.tail is not None:
                return self.listed(inst.tail[:1], slot)
            values = self.header_values(inst)
            if values:
                return [tuple(values)]
        for item in inst.items:
            first = item[0] if item else None
            if isinstance(first, m.Call) and first.name == name and first.args:
                return self.listed(((first.args[0],),), slot)
            if name_of(first) == name and len(item) > 1:
                return self.listed((item[1:],), slot)
        for entry in inst.block:
            if not isinstance(entry, m.UiLine) or not entry.colon:
                continue
            if single_name(entry.items) != name:
                continue
            if entry.tail:
                return self.listed(entry.tail[:1], slot)
            return [e.items[0] for e in entry.block if isinstance(e, m.UiLine)]
        return []

    def listed(
        self, items: tuple[m.UiItem, ...], slot: m.Slot | None
    ) -> list[m.UiItem]:
        """Items with a list in brackets replaced by its items, or, in a slot that
        takes the list as one value, by that value."""
        if items and items[0] and isinstance(items[0][0], m.UiList):
            ui = items[0][0]
            if slot is not None and one_list(slot.type) and plain_items(ui):
                return [(list_value(ui),)]
            return list(ui.items)
        return list(items)

    def slot_word(self, inst: Instance, name: str) -> object | None:
        """The value an element sets a slot that holds one value to."""
        values = self.slot_values(inst, name)
        if len(values) != 1 or not values[0]:
            return None
        word = values[0][0]
        return None if kwarg(word) else word

    def header_values(self, inst: Instance) -> list[object]:
        """The words after an element's kind that are values, not its title."""
        if inst.tail is not None:
            return []
        titled = "title" in self.slots(inst.element)
        return [w for w in inst.words if not (isinstance(w, m.Str) and titled)]

    def header(self, inside: Inside, seen: dict[str, int]) -> None:
        """The words after an element's kind: its main value, or, when the main value
        follows the colon, its name; and a quoted title."""
        inst = inside.inst
        element, words, line = inst.element, inst.words, inst.line
        slots = self.slots(element)
        values = [w for w in words if not (isinstance(w, m.Str) and "title" in slots)]
        if len(values) < len(words):
            self.set(element, seen, "title", line)
            title = next(w for w in words if isinstance(w, m.Str))
            self.stated(slots["title"], title, line)
            if bare(slots["title"].type).name == "text":
                self.quoted("title", title)
            self.note("title", Literal(title.value))
        elif any(isinstance(w, m.Str) for w in words):
            self.report(line, f"element {element.name} has no title slot")
        main = self.main(element)
        tailed = inst.tail is not None
        if values and not tailed and main is not None:
            self.set(element, seen, main.name, line)
        if tailed:
            if values and name_of(values[0]) is None or len(values) > 1:
                self.report(
                    line, f"a name before the colon of {element.name} is one word"
                )
            elif values and self.tree is not None and self.current is not None:
                self.tree.nodes[self.current].called = name_of(values[0])
        elif values and main is None:
            self.report(line, f"element {element.name} has no main slot")
        elif len(values) > 1:
            self.report(line, f"element {element.name} takes one main value")
        elif values and main is not None:
            self.value(inside, main, (tuple(values),), (), line)

    def slot_item(
        self,
        inside: Inside,
        seen: dict[str, int],
        item: m.UiItem,
        listing: bool = False,
    ) -> None:
        """`slot value` or `slot(value)` after a comma, or `slot` alone for a flag.
        listing is true after the value of a list slot, where a comma never starts the
        next item."""
        element = inside.inst.element
        first = item[0] if item else None
        slots = self.slots(element)
        if isinstance(first, m.Call) and first.name in slots:
            self.one_value(first, f"slot {first.name}")
            name, rest = first.name, (*first.args[:1], *item[1:])
        else:
            name, rest = name_of(first), item[1:]
        line = getattr(first, "line", 0)
        if name not in slots:
            hint = "; write a list as [a, b] or as a block" if listing else ""
            self.report(
                line, f"element {element.name} has no slot {name or 'here'}{hint}"
            )
            return
        slot = slots[name]  # type: ignore[index]
        self.set(element, seen, name, line)  # type: ignore[arg-type]
        if not rest:
            if bare(slot.type).name not in FLAG_TYPES:
                self.report(line, f"slot {name} of {element.name} needs a value")
            else:
                self.note(slot.name, Literal(True))
            return
        self.value(inside, slot, (rest,), (), line)

    def value(
        self,
        inside: Inside,
        slot: m.Slot,
        tail: tuple[m.UiItem, ...] | None,
        block: tuple[object, ...],
        line: int,
    ) -> None:
        """A slot's value after its colon, or its block. A list is written `[a, b]` or
        as a block with one item per line, and one value without brackets is a list of
        one. A comma after the value starts a slot item of the element it is."""
        kinds = self.kinds(slot.type, inside.inst.via)
        many = is_list(slot.type)
        env = inside.reading(slot)
        first, rest = (tail[0], tail[1:]) if tail else (None, ())
        if first and isinstance(first[0], m.UiList) and one_list(slot.type):
            if not plain_items(first[0]):
                self.report(
                    line,
                    f"slot {slot.name} holds one list; its items take no words or "
                    "`name: value`",
                )
                return
            first = (list_value(first[0]), *first[1:])
            kinds = None  # one value, so not an element of the type's element option
        listed = first[0].items if first and isinstance(first[0], m.UiList) else None
        if listed is not None:
            if not many:
                self.report(line, f"slot {slot.name} holds one value, not a list")
            if rest:
                self.report(line, "a list takes no slot items after its `]`")
                rest = ()
        values = list(listed) if listed is not None else ([first] if first else [])
        if many and (values or any(isinstance(e, m.UiLine) for e in block)):
            self.written(slot.name)
        if kinds is None:
            if block and many:
                values += self.block_items(block)
            elif block:
                self.report(line, f"slot {slot.name} takes a value, not a block")
            if rest:
                hint = "; write a list as [a, b] or as a block" if many else ""
                self.report(line, f"slot {slot.name} takes one value{hint}")
            self.plain(inside, slot, tuple(values), line)
            return
        for i, item in enumerate(values):
            extra = rest if i == len(values) - 1 else ()
            pseudo = m.UiLine((item, *extra), None, None, None, (), False, line)
            self.element_line(
                kinds,
                pseudo,
                env,
                listing=many,
                places=not slot.reference,
                slot=slot.name,
            )
        if not block:
            return
        implicit = kinds.implicit
        if many or kinds.any or implicit is None:
            for entry in block:
                if isinstance(entry, m.UiLine):
                    self.condition(entry.when, env)
                    self.condition(entry.tail_when, env)
                    self.element_line(
                        kinds, entry, env, places=not slot.reference, slot=slot.name
                    )
        else:
            inst = Instance(implicit, (), (), None, block, line, kinds.via)
            self.instance(inst, env, {}, placed=not slot.reference, slot=slot.name)

    def block_items(self, block: tuple[object, ...]) -> list[m.UiItem]:
        """The items of a list written as a block, one per line."""
        items = []
        for entry in block:
            if not isinstance(entry, m.UiLine):
                continue
            if len(entry.items) != 1 or entry.colon:
                self.report(
                    entry.line, "a list item takes one line, with no comma or colon"
                )
            items.append(entry.items[0])
        return items

    def element_line(
        self,
        kinds: Kinds,
        line: m.UiLine,
        outer: dict,
        listing: bool = False,
        places: bool = True,
        hint: str = "",
        slot: str | None = None,
    ) -> None:
        """A line that is one element: it names its kind or a declared element, or the
        slot that holds it has exactly one kind. places is false in a slot marked
        `reference`, whose element is shown elsewhere. hint ends the report of a line
        that names no element. slot is the slot that holds the element."""
        words = line.items[0]
        when = line.when is not None or line.tail_when is not None
        first = words[0] if words else None
        written = kind_name(first) or ""
        element = self.kind(written)
        rest = words[1:]
        via = via_of(written)
        implied: tuple[int, int] | None = None
        if element is None:
            declared = self.declared(first)
            if declared is not None:
                self.reference(
                    kinds, declared, first, line.line, outer, places, slot, when
                )
                if len(words) > 1 or len(line.items) > 1 or line.tail or line.block:
                    self.report(
                        line.line,
                        f"a line that places {declared.name} holds only its name and "
                        f"arguments; set its slots where it is declared, on line "
                        f"{declared.line}",
                    )
                return
            element, via = kinds.implicit, kinds.via
            rest = words
            if element is None:
                self.report(
                    line.line,
                    "a line here names its element: write its kind, as in "
                    f"`field x`, or a declared element{hint}",
                )
                return
            if first is not None:
                implied = (id(element), id(first))
                if implied in self.implied:
                    self.report(
                        line.line,
                        f"slot {slot} holds {element.name}, so one value there reads "
                        f"as {element.name} without end; give the {element.name} "
                        "elements a slot of their own",
                    )
                    return
        elif not self.fits(kinds, element):
            allowed = self.allowed(kinds, written)
            self.report(line.line, f"{written} is not {allowed} here")
        inst = Instance(
            element, rest, line.items[1:], line.tail, line.block, line.line, via
        )
        if implied is not None:
            self.implied.add(implied)
        try:
            self.instance(inst, outer, {}, listing, placed=places, slot=slot, when=when)
        finally:
            if implied is not None:
                self.implied.discard(implied)

    def reference(
        self,
        kinds: Kinds,
        declared: m.UiDecl,
        word: object,
        line: int,
        env: dict,
        places: bool = False,
        slot: str | None = None,
        when: bool = False,
    ) -> tuple[str, str] | None:
        """A declared element that a line names: its kind, and its arguments. Its kind
        resolves in the file that declares it. When the line places it, it is inside
        the element whose line names it. slot is the slot that holds it, and when says
        that the line stands under `when`. Returns the file and the name that declare
        the element."""
        decl = self.c.lookup(declared.name)
        facts, parent = self.facts, self.current
        if decl is not None and facts is not None and parent is not None:
            names = facts.placed if places else facts.named
            names.add(((decl.file, declared.name), parent))
        element = self.kind(declared.kind, decl.file) if decl is not None else None
        if element is not None and not self.fits(kinds, element):
            allowed = self.allowed(kinds, declared.kind)
            self.report(line, f"{declared.name} is a {declared.kind}, not {allowed}")
        # A bare name keeps its own line, which in a list that continues over lines
        # is not the line of the slot.
        at = getattr(word, "line", 0) or line
        call = word if isinstance(word, m.Call) else m.Call(declared.name, (), at)
        self.c.call_with(call, declared.params, env)
        if decl is None:
            return None
        key = (decl.file, declared.name)
        if slot is not None:
            values = self.values(call, env, line)
            self.note(slot, Placed(key, call, values, places, when), line)
        return key

    # Values of slots that hold no element

    def plain(
        self, inside: Inside, slot: m.Slot, items: tuple[m.UiItem, ...], line: int
    ) -> None:
        """A slot that holds no element: names of events, actions, and inputs, a
        declared name, or a value of the slot's sort."""
        t = bare(slot.type)
        env = inside.reading(slot)
        for item in items:
            match t.name:
                case "event":
                    sent = item[0]
                    self.event(sent, line, env)
                    if len(item) > 1:
                        self.report(
                            line, f"slot {slot.name} takes one event; a word follows it"
                        )
                    self.note(
                        slot.name,
                        Sent(
                            sent,
                            self.values(sent, env, line),
                            self.branches(sent, env, line),
                        ),
                    )
                case "action":
                    self.note(slot.name, self.action(item, line, env))
                case "input":
                    for word in item:
                        found = self.input(word, line)
                        self.note(slot.name, InputRef(found) if found else Other(line))
                case "name":
                    self.declare(inside, slot, item, line)
                    self.note(slot.name, Other(line))
                case "data_ref":
                    self.data_ref(slot, item, line, env)
                case "order":
                    self.note(slot.name, self.order(slot, item, line, env))
                case "label":
                    self.note(slot.name, self.label(inside, slot, item, line, env))
                case _:
                    self.expression(slot, t, item, line, env)

    def stated(self, slot: m.Slot, word: object, line: int) -> None:
        """A slot marked `variant` takes the word `true` or `false`, so that the
        source alone says which form the element has."""
        if slot.variant and not isinstance(word, m.Bool):
            self.report(
                line,
                f"slot {slot.name} is a variant, so its value is written `true` or "
                "`false`",
            )

    def expression(
        self, slot: m.Slot, t: m.TypeRef, item: m.UiItem, line: int, env: dict
    ) -> None:
        """One value of a slot of a core type or of a model type."""
        word = item[0] if item else None
        if word is None or kwarg(word):
            self.report(line, f"slot {slot.name} takes a value, not `name: value`")
            return
        if len(item) > 1:
            self.report(line, f"slot {slot.name} takes one value; a word follows it")
        self.stated(slot, word, line)
        if t.name == "condition":
            self.c.condition(word, env)
            self.note(slot.name, Other(line))
            return
        have = self.c.expr(word, env)
        self.note(slot.name, self.held(word, env, line))
        if t.name == "collection":
            # An empty list's items have no type, but it is a collection.
            listed = have is not None and have.name in ("list", "set")
            if (
                have is not None
                and not listed
                and have.item is None
                and self.c.sort(have) is not None
            ):
                self.report(
                    line,
                    f"slot {slot.name} holds a collection, not {self.c.show(have)}",
                )
            return
        if t.name == "value":
            field = self.named_field(word, env)
            if (
                field is not None
                and self.facts is not None
                and self.current is not None
            ):
                self.facts.slot_value.add((self.current, slot.name, field))
            return
        if t.name == "text":
            self.quoted(slot.name, word)
        if t.name == "or" or t.description is not None:
            return
        want = m.TypeRef(SORTS[t.name], line) if t.name in SORTS else t
        if not self.c.fits(word, have, want):
            self.report(
                line,
                f"slot {slot.name} is {self.c.show(want)}, not {self.c.show(have)}",
            )

    # Fields of the subject

    def named_field(self, word: object, env: dict) -> str | None:
        """The field that a value names, for the standard facts: a field of the
        subject written by its name, as `deal_allocation`, or the last field of a
        path or a selection, as `o.total`; None for any other value."""
        match word:
            case m.Path(names=(name,), marked=False):
                if name in env or self.c.lookup(name) is not None:
                    return None
                subject = env.get(SUBJECT)
                if isinstance(subject, Subject) and name in subject.fields:
                    return self.field_fact(subject, name)
            case m.Path(names=names, marked=False):
                shape = self.declarer(m.Path(names[:-1], word.line), names[-1], env)
                return self.c.field_key(shape, names[-1]) if shape else None
            case m.Select(base=base, names=names, marked=False):
                owner = m.Select(base, names[:-1], word.line) if names[1:] else base
                shape = self.declarer(owner, names[-1], env)
                return self.c.field_key(shape, names[-1]) if shape else None
        return None

    def field_fact(self, subject: Subject, name: str) -> str:
        """A field of the subject in the standard facts: qualified by the entity or
        struct that declares it, or else by the subject's name."""
        shape = subject.owners.get(name)
        return self.c.field_key(shape, name) if shape else f"{subject.name}.{name}"

    def data_ref(self, slot: m.Slot, item: m.UiItem, line: int, env: dict) -> None:
        """A field of the subject, written by its name or as `if C then F else F`; in a
        list of fields, also `every field of INPUT` and `TYPE fields of INPUT`. The
        standard facts give the slot each field that the value names, both branches of
        an `if` among them."""
        many = is_list(slot.type)
        found: list[tuple[Subject, str]] = []
        if len(item) == 1 and not kwarg(item[0]):
            self.field(slot, item[0], line, env, choice=True, found=found)
        elif not (many and self.input_fields(item, line, env, found)):
            forms = (
                ", `every field of INPUT`, or `TYPE fields of INPUT`" if many else ""
            )
            self.report(line, f"slot {slot.name} takes a field name{forms}")
        if self.facts is not None and self.current is not None:
            for subject, name in found:
                fact = self.field_fact(subject, name)
                self.facts.slot_value.add((self.current, slot.name, fact))
        if len(item) == 1 and isinstance(item[0], m.If):
            self.note(slot.name, Other(line))  # the element shows one of two fields
            return
        for subject, name in found:
            owner, t = subject.owners.get(name), subject.fields[name]
            self.note(slot.name, Field(name, owner, t))

    def field(
        self,
        slot: m.Slot,
        word: object,
        line: int,
        env: dict,
        choice: bool = False,
        found: list[tuple[Subject, str]] | None = None,
    ) -> m.TypeRef | None:
        """A field of the subject that a slot names; returns its type. choice allows
        `if C then F else F`. found collects each field named, with the subject."""
        if choice and isinstance(word, m.If):
            self.c.condition(word.condition, env)
            self.field(slot, word.then, line, env, choice, found)
            self.field(slot, word.otherwise, line, env, choice, found)
            return None
        name = name_of(word)
        if name is None:
            self.report(
                line, f"slot {slot.name} takes the name of a field of the subject"
            )
            return None
        if SUBJECT not in env:
            self.report(
                line,
                f"slot {slot.name} names a field of the subject; none is marked here",
            )
            return None
        subject: Subject | None = env[SUBJECT]
        if subject is None:
            return None
        if name not in subject.fields:
            self.report(line, f"{subject.name} has no field {name}")
            return None
        if found is not None:
            found.append((subject, name))
        return subject.fields[name]

    def input_fields(
        self, item: m.UiItem, line: int, env: dict, found: list[tuple[Subject, str]]
    ) -> bool:
        """`every field of INPUT` or `TYPE [and TYPE] fields of INPUT`: TYPE is a core
        type, and the subject holds every field of INPUT. False for another form. found
        collects each field of INPUT, of a TYPE when one is written, that the subject
        holds, with the subject."""
        if len(item) != 4 or name_of(item[2]) != "of":
            return False
        head, noun, name = item[0], name_of(item[1]), name_of(item[3])
        if name is None:
            return False
        types: list[str] | None = None
        if noun == "field" and name_of(head) == "every":
            pass
        elif noun == "fields":
            words = conjuncts(head)
            types = [t for t in map(name_of, words) if t is not None]
            if len(types) != len(words):
                return False
            for t in types:
                if not self.c.core_type(t):
                    self.report(line, f"{t} is not a core type")
        else:
            return False
        decl = self.c.lookup(name)
        if decl is None or not isinstance(decl.obj, m.Input):
            self.report(line, f"{name} is not an input")
            return True
        if SUBJECT not in env:
            self.report(line, f"{name}: no subject is marked here to hold its fields")
            return True
        subject: Subject | None = env[SUBJECT]
        if subject is not None:
            fields = self.c.input_fields(decl.obj)
            lacking = [f for f in fields if f not in subject.fields]
            if lacking:
                self.report(line, f"{subject.name} has no field {lacking[0]} of {name}")
            for f, t in fields.items():
                core = self.c.unalias(t)[0]
                if f in subject.fields and (
                    types is None or core and core.name in types
                ):
                    found.append((subject, f))
        return True

    def order(self, slot: m.Slot, item: m.UiItem, line: int, env: dict) -> Value:
        """A sort key: a field of the subject of an ordered sort, then `desc` or nothing.
        Returns the key as the elements as written record it."""
        word = item[0] if item else None
        if word is None or kwarg(word):
            self.report(line, f"slot {slot.name} takes a value, not `name: value`")
            return Other(line)
        if len(item) > 2 or (len(item) == 2 and name_of(item[1]) != "desc"):
            self.report(
                line, "a sort key is a field name, followed by `desc` or nothing"
            )
            return Other(line)
        found: list[tuple[Subject, str]] = []
        t = self.field(slot, word, line, env, found=found)
        s = self.c.sort(t)
        orders = s in SORTABLE or (isinstance(s, m.Enum) and not s.carries)
        if s is not None and not orders:
            self.report(
                line,
                f"sort key {name_of(word)} is {self.c.show(t)}; a sort key is a "
                "number, a date, a timestamp, a text, or an enum",
            )
        # The slot's type says that the word is a field of the subject, also where
        # the word names something else outside the slot, as a kind of element.
        if not found or t is None:
            return Other(line)
        subject, name = found[0]
        return Key(Field(name, subject.owners.get(name), t), len(item) == 2, line)

    # Labels

    def label(
        self, inside: Inside, slot: m.Slot, item: m.UiItem, line: int, env: dict
    ) -> Value:
        """A label. A text alone keeps the line's own id only as the whole value of the
        element's `label` slot. Returns the label as the elements as written record
        it."""
        word = item[0] if item else None
        if word is None or kwarg(word):
            self.report(line, f"slot {slot.name} takes a value, not `name: value`")
            return Other(line)
        if len(item) > 2 or (len(item) == 2 and not isinstance(item[1], m.Str)):
            self.report(
                line,
                f"slot {slot.name} takes a label: an id, an id and its text, a text, "
                "or `if`",
            )
            return Other(line)
        own = self.own_id(inside) if slot.name == "label" else None
        t = self.c.labels.item(item, env, own)
        if not self.c.fits(word, t, m.TypeRef("label", line)):
            self.report(line, f"slot {slot.name} is label, not {self.c.show(t)}")
            return Other(line)
        return self.labelled(item, env, own, line)

    def labelled(
        self, item: tuple[object, ...], env: dict, own: str | None, line: int
    ) -> Value:
        """A label that the checks took, as the elements as written record it: an id,
        with the text that the line gives it; a text alone, with the id that it
        keeps; a text with insertions, which has no id; or a value that reads as a
        label. Another form, as `if`, is recorded as its line."""
        word = item[0]
        said = item[1].value if len(item) == 2 and isinstance(item[1], m.Str) else None
        match word:
            case m.Str(value=alone) if len(item) == 1:
                return Label(own, alone, line)
            case m.Template() if len(item) == 1:
                return self.held(word, env, line)
            case m.Path(names=names, marked=False):
                head, rest = names[0], names[1:]
                # A name alone is an id, also where a value of that name is in scope.
                if rest and self.c.labels.value(head, env):
                    return self.held(word, env, line) if said is None else Other(line)
                # `CODE.message` is the label of the code, whose id is the code's name.
                code = (
                    rest == ("message",)
                    and self.c.lookup(head) is None
                    and head in self.c.scope.codes
                )
                return Label(head if code else ".".join(names), said, line)
        return Other(line)

    def own_id(self, inside: Inside) -> str | None:
        """The id of a line: that of the name its element declares, qualified by the
        declared element's name, or of the field or top-level `let` its main value
        names. A field of an input or a group keeps its entity field's id."""
        main = self.main(inside.inst.element)
        if main is None:
            return None
        word = self.slot_word(inside.inst, main.name)
        if main.type.name == "name":
            name = name_of(word)
            return f"{self.top}.{name}" if name is not None and self.top else None
        env = inside.reading(main)
        match word:
            case m.Path(names=(name,), marked=False):
                if name in env:
                    return None
                decl = self.c.lookup(name)
                if decl is not None:
                    return name if decl.kind == "define" else None
                subject = env.get(SUBJECT)
                if isinstance(subject, Subject) and name in subject.owners:
                    return f"{subject.owners[name].name}.{name}"
            case m.Path(names=names, marked=False):
                owner = m.Path(names[:-1], word.line)
                shape = self.declarer(owner, names[-1], env)
                return f"{shape.name}.{names[-1]}" if shape else None
            case m.Select(base=base, names=names, marked=False):
                owner = m.Select(base, names[:-1], word.line) if names[1:] else base
                shape = self.declarer(owner, names[-1], env)
                return f"{shape.name}.{names[-1]}" if shape else None
            case m.Call(name=name):
                decl = self.c.lookup(name)
                if decl is not None and decl.kind == "define":
                    return name
        return None

    def declarer(self, owner: object, name: str, env: dict) -> m.Shape | None:
        """The entity or struct that declares field name of the value owner, also when
        owner is an input or a group."""
        t = self.c.quietly(owner, env, False)
        shape = self.c.shape_of(self.c.resolve(t))
        if shape is not None and any(f.name == name for f in shape.fields):
            return shape
        return None

    def declare(self, inside: Inside, slot: m.Slot, item: m.UiItem, line: int) -> None:
        """A name that a slot of type `name[T]` declares: later lines of the enclosing
        element read it, and lines outside read it qualified by the declared element's
        name."""
        name = name_of(item[0]) if len(item) == 1 else None
        if name is None:
            self.report(line, f"slot {slot.name} declares a name: write one word")
            return
        target = slot.type.item
        t: m.TypeRef | None = target
        if target is None or target.description is not None:
            t = None
        elif target.slot is not None:
            t = self.item_of(inside.inst, target.slot, inside.base)
        if self.declared_at.setdefault(name, line) != line:
            self.report(line, f"{self.top} declares {name} twice")
        elif name in inside.outer and name not in self.names:
            self.report(line, f"`{name}` is already in scope")
        self.names[name] = t
        inside.outer[name] = t

    def event(self, word: object, line: int, env: dict) -> None:
        match word:
            case m.If(condition=c, then=a, otherwise=b):
                self.c.condition(c, env)
                self.event(a, line, env)
                self.event(b, line, env)
            case m.Call(name=name, line=at):
                decl = self.c.lookup(name)
                if decl is None or decl.kind != "event":
                    self.report(at, f"{name} is not an event")
                    return
                event: m.AppEvent = decl.obj  # type: ignore[assignment]
                self.c.call_with(word, event.params, env)
            case _:
                self.report(line, "sends takes an event, written as a call")

    def sent(self, inside: Inside) -> dict[str, m.TypeRef]:
        """The response fields of the events an element sends, which `on success`
        reads."""
        found: dict[str, m.TypeRef] = {}
        for event in inside.events:
            for r in event.returns:
                found.setdefault(r.name, r.type)
        return found

    def action(self, item: m.UiItem, line: int, env: dict) -> Value:
        """An action and the words written after its name. Returns the action as the
        elements as written record it."""
        first = item[0].base if isinstance(item[0], m.With) else item[0]
        if name_of(first) == "resend":
            self.resend(item[0], item[1:], line, env)
            return Other(line)
        name = first.name if isinstance(first, m.Call) else name_of(first)
        words = item[1:]
        if isinstance(first, m.Call):
            self.one_value(first, f"action {first.name}")
            words = (*first.args[:1], *words)
        # The action's own word says which line writes it: in a list that continues
        # over lines, that is not the line of the slot, nor that of the argument.
        at = getattr(first, "line", 0) or line
        return self.ran(name, words, line, env, at)

    def ran(
        self,
        name: str | None,
        words: tuple[object, ...],
        line: int,
        env: dict,
        at: int | None = None,
    ) -> Value:
        """An action with the words after its name, as the elements as written record
        it. at is the line that writes the action, where it is not line."""
        target = self.use(name, words, line, env)
        return self.acted(name, words, line, env, target, at)

    def acted(
        self,
        name: str | None,
        words: tuple[object, ...],
        line: int,
        env: dict,
        target: tuple[str, str] | None = None,
        at: int | None = None,
    ) -> Value:
        """An action that the checks took, as the elements as written record it.
        target is the declared element that its value names, and at the line that
        writes the action, where it is not line. The words of an action that takes a
        label are recorded as a label, beside the value."""
        if name is None or name == "resend":
            return Other(line)
        decl = self.c.lookup(name)
        action = decl.obj if decl is not None else None
        labelled = (
            isinstance(action, m.DescribedAction)
            and len(action.params) == 1
            and self.c.sort(action.params[0][1]) == "label"
        )
        text = len(words) == 2 and isinstance(words[1], m.Str)
        at = at or line
        if labelled and (len(words) == 1 or text):
            plain = None if text else self.held(words[0], env, line)
            read = self.labelled(words, env, None, line)
            return Ran(name, plain, None, label=read, line=at)
        if len(words) > 1:
            return Other(line)
        value = words[0] if words else None
        if target is not None:
            call = value if isinstance(value, m.Call) else None
            return Ran(name, None, target, call, self.values(call, env, line), line=at)
        held = None if value is None else self.held(value, env, line)
        return Ran(name, held, None, line=at)

    def default(self, reaction: m.Reaction, env: dict) -> None:
        """Record a default clause of a description, which the checker has checked
        in the description's file."""
        if self.tree is None:
            return
        actions = tuple(
            self.acted(call.name, call.args, call.line, env)
            for call in reaction.actions
        )
        self.tree.defaults[id(reaction)] = Clause(
            reaction.outcome, reaction.code, reaction.names, actions, reaction.line
        )

    def one_value(self, call: m.Call, what: str) -> None:
        """Parentheses after a slot or an action hold one value."""
        if len(call.args) != 1 or call.kwargs:
            self.report(call.line, f"parentheses after {what} hold one value")

    def passable(self, action: m.DescribedAction, line: int) -> bool:
        problem = unpassable(action)
        if problem is not None:
            self.report(line, problem)
        return problem is None

    def use(
        self, name: str | None, words: tuple[object, ...], line: int, env: dict
    ) -> tuple[str, str] | None:
        """An action and its value. A label parameter also takes an id and its text.
        Returns the file and the name of the declared element that the value names."""
        if name == "resend":
            self.resend(m.Path(("resend",), line), words, line, env)
            return None
        decl = self.c.lookup(name) if name else None
        if decl is None or decl.kind != "action":
            self.report(line, f"{name or 'this'} is not a described action")
            return None
        action: m.DescribedAction = decl.obj  # type: ignore[assignment]
        if not self.passable(action, line):
            return None
        labelled = (
            len(action.params) == 1 and self.c.sort(action.params[0][1]) == "label"
        )
        if labelled and len(words) == 2 and isinstance(words[1], m.Str):
            self.c.labels.item(words, env, None)
            return None
        if len(words) > 1:
            self.report(line, f"{action.name} takes one value; a word follows it")
        value = words[0] if words else None
        kinds = self.kinds(action.params[0][1]) if len(action.params) == 1 else None
        if kinds is None:
            args = () if value is None else (value,)
            call = m.Call(action.name, args, line)  # type: ignore[arg-type]
            self.c.call_with(call, action.params, env)
            return None
        declared = self.declared(value)
        if declared is None:
            allowed = self.allowed(kinds, "", " or ")
            self.report(line, f"{action.name} takes a declared {allowed}")
            return None
        return self.reference(kinds, declared, value, line, env)

    def resend(self, word: object, rest: tuple, line: int, env: dict) -> None:
        """`resend [with (NAME: value, ...)]` sends the refused event again with the named
        parameters changed. It stands inside `on refused`, and each NAME is a parameter
        of every event that the clause follows, which the host does not supply."""
        if REFUSED not in env:
            self.report(line, "resend stands only inside `on refused`")
            return
        if rest:
            self.report(line, "resend takes `with (NAME: value)`; a word follows it")
        if not isinstance(word, m.With):
            return
        if word.patches:
            self.report(line, "resend with takes `NAME: value` items, not a patch")
        for name, value in word.fields:
            t = self.c.expr(value, env)
            for event in env[REFUSED]:
                params = dict(event.params)
                if name not in params:
                    self.report(line, f"{event.name} has no parameter {name}")
                elif not self.c.fits(value, t, params[name]):
                    want = self.c.show(params[name])
                    self.report(
                        line,
                        f"parameter {name} of {event.name} is {want}, not {self.c.show(t)}",
                    )
                else:
                    where = f"parameter {name} of {event.name}"
                    self.c.literals(value, params[name])
                    self.c.fit(where, value, params[name], line, env, False)

    def input(self, word: object, line: int) -> m.Input | None:
        name = name_of(word)
        decl = self.c.lookup(name) if name else None
        if decl is None or not isinstance(decl.obj, m.Input):
            self.report(line, f"{name or 'this'} is not an input")
            return None
        return decl.obj

    def condition(self, e: object, env: dict) -> None:
        if e is not None:
            self.c.condition(e, env)

    # Clauses

    def outcome(
        self, inside: Inside, outcome: str, code: str | None, names, line: int
    ) -> dict:
        """The names an `on success` or `on refused` clause reads. The clause follows
        the outcome of the element's own `sends`. A CODE clause names a code that one
        of its events can report, and its names bind that code's arguments by position;
        a bare `on refused` follows the events that can report a code that no CODE
        clause of the element handles."""
        events = list(inside.events)
        if not events:
            self.report(
                line,
                f"`on {outcome}` follows the outcome of sends; "
                f"{inside.inst.element.name} sends no event",
            )
        if outcome == "success":
            return {**inside.env, **self.sent(inside)}
        if code is None:
            found = self.c.outcome_names(outcome, None, names, line)
            found[REFUSED] = tuple(self.unhandled(inside, events))
            return {**inside.env, **found}
        events = self.c.can_report(events, code, line)
        found = self.c.outcome_names(outcome, code, names, line)
        found[REFUSED] = tuple(events)
        return {**inside.env, **found}

    def unhandled(self, inside: Inside, events: list[m.AppEvent]) -> list[m.AppEvent]:
        """The events that can report a code that no CODE clause of the element handles."""
        handled = {
            entry.code
            for entry in inside.inst.block
            if isinstance(entry, (m.Reaction, m.UiReaction))
            and entry.outcome == "refused"
            and entry.code is not None
        }
        return [e for e in events if set(self.c.reports(e)) - handled]

    def reaction(self, inside: Inside, reaction: m.Reaction) -> None:
        env = self.outcome(
            inside, reaction.outcome, reaction.code, reaction.names, reaction.line
        )
        actions = [
            self.ran(call.name, call.args, call.line, env) for call in reaction.actions
        ]
        self.kept(reaction, actions)

    def ui_reaction(self, inside: Inside, reaction: m.UiReaction) -> None:
        env = self.outcome(
            inside, reaction.outcome, reaction.code, reaction.names, reaction.line
        )
        self.kept(reaction, self.clause(reaction.block, env))

    def kept(self, reaction: m.Reaction | m.UiReaction, actions: list[Value]) -> None:
        """Record a clause of the element being read."""
        if self.tree is not None and self.current is not None:
            clause = Clause(
                reaction.outcome,
                reaction.code,
                reaction.names,
                tuple(actions),
                reaction.line,
            )
            self.tree.nodes[self.current].clauses.append(clause)

    def clause(self, block: tuple[object, ...], env: dict) -> list[Value]:
        """The actions of a clause's block, one per line. Returns each as the
        elements as written record it: an action under `when`, or one that takes a
        block, is recorded as its line."""
        actions: list[Value] = []
        for entry in block:
            if not isinstance(entry, m.UiLine):
                continue
            self.condition(entry.when, env)
            name = single_name(entry.items)
            if not entry.block:
                ran = self.action(entry.items[0], entry.line, env)
                actions.append(Other(entry.line) if entry.when is not None else ran)
                continue
            actions.append(Other(entry.line))
            decl = self.c.lookup(name) if name else None
            if decl is None or decl.kind != "action":
                self.report(entry.line, f"{name or 'this'} is not a described action")
                continue
            action: m.DescribedAction = decl.obj  # type: ignore[assignment]
            if not self.passable(action, entry.line):
                continue
            kinds = self.kinds(action.params[0][1]) if len(action.params) == 1 else None
            element = kinds.implicit if kinds else None
            if element is None:
                self.report(entry.line, f"{name} takes no element block")
            else:
                via = kinds.via if kinds else None
                inst = Instance(element, (), (), None, entry.block, entry.line, via)
                self.instance(inst, env, {}, placed=False)
        return actions
