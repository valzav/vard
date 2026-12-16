"""Load and check an application model: a `.vard` file and the files it imports.

The checks cover names: imports, types, fields, enum values, codes, actors,
calls and their argument counts, input projections, field groups, effects,
described words, and the default clauses of describe blocks. They also cover the sorts of expressions: every value has a
sort (bool, number, text, date, timestamp, an enum, an entity or struct, a
field group, an input, or a set or list of one sort), and operators, calls,
and field values must receive the sorts they take. An expression of unknown
sort is not reported. They also cover presence (docs/language-reference.md §5.3): a
condition reads a value that may be missing only where its presence is
established, and a value that may be missing goes only to an optional field, a
field with a default, or an optional parameter. They also cover decimal
places (docs/language-reference.md §5.4): a number has no more decimal places than
the field or parameter it is given to, and an integer literal fits its integer
digits. The integer digits of a computed value are not checked. They also cover
display labels (labels.py): a qualified id names what it qualifies, and each id has
at most one text. And they cover the codes an event can report, which `on refused`,
`refused`, and `actor may` in interface elements name (interface.py). Nothing is
evaluated, and postconditions are not checked for completeness.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, is_dataclass, replace

from vard import journey_check, times
from vard import model as m
from vard.check import (
    MARKED_OPS,
    RULE_ID,
    guard_hint,
    key,
    misplaced_markers,
    prefixes,
)
from vard.facts import Facts
from vard.interface import SUBJECT, Elements, Subject, bare, unpassable
from vard.journey_cases import JourneyCase
from vard.labels import Labels
from vard.parse import (
    INSTRUCTION,
    CompileError,
    local_names,
    mask_strings,
    parse_model_file,
    strip_comment,
)
from vard.project import Project, find_project
from vard.rule_tree import Rule, RuleTree, RuleTrees
from vard.scenario_cases import Cases
from vard.written import Clause, Node, Sent, Written

SCALARS = m.APP_SCALARS
NUMBERS = {"int", "decimal"}  # one sort; decimal places are checked apart from sorts
UNBOUNDED = math.inf  # the decimal places of a division with no fixed count
ORDERED = {"number", "date", "timestamp"}  # the sorts that `<` and `>` compare
# The slot types of a described element (docs/language-reference.md §8).
SLOT_TYPES = {
    "text",
    "int",
    "bool",
    "value",
    "condition",
    "data_ref",
    "collection",
    "input",
    "event",
    "action",
    "label",
    "order",
    "element",
    "name",
}
# The conditions on how a text is spelled (§5), each over a text and a part of it.
TEXT_TESTS = ("starts_with", "ends_with", "contains")
# The number of arguments of each built-in function; `made_of` takes a text and one
# or more sets of characters.
BUILTINS = {
    "count": 1,
    "round": 2,
    "min": 2,
    "max": 2,
    "set": 1,
    "changed": 2,
    **dict.fromkeys(TEXT_TESTS, 2),
    "length": 1,
    "made_of": None,
}
# Names the checker reads without a declaration, so no top-level `let` may take one.
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')  # a text in a key, as json.dumps writes it
RESERVED = {*BUILTINS, "before", "after", "actor", "value", "refusal"}
# How a problem names a declaration of each kind.
DECLARED = {
    "type": "a type",
    "state": "a state",
    "define": "a top-level `let`",
    "event": "an event",
    "ui": "a declared element",
    "element": "an element kind",
    "action": "an action",
    "host": "a host value",
    "block": "a description",
}
# The words that start a line of a file's description, where an element's kind would.
LINE_WORDS = {"element", "action", "host", "on", "rule", "requires", "given"}
# Words that start an expression, so an element line cannot read them as slot names.
EXPRESSION_WORDS = {
    "absent",
    "exists",
    "false",
    "if",
    "latest",
    "missing",
    "nonempty",
    "refused",
    "some",
    "sum",
    "true",
}
# What `refusal` names inside an `on refused` clause (docs/language-reference.md §8): the
# reported code, which no type names, and its message, a display label.
CORE = "<core>"
REFUSAL = m.Shape(
    "refusal",
    False,
    (
        m.AppField("code", m.TypeRef("", 0, description="a code", file=CORE), 0),
        m.AppField("message", m.TypeRef("label", 0, file=CORE), 0),
    ),
    (),
    0,
)
FORMS = ("blocked", "question", "wait")


@dataclass(frozen=True)
class Collection:
    """The sort of a set or a list; item is the sort of its items, None when unknown."""

    kind: str  # "set" or "list"
    item: object | None


def sort_name(s: object | None) -> str:
    match s:
        case str():
            return s
        case Collection(kind=kind, item=None):
            return kind
        case Collection(kind=kind, item=item):
            return f"{kind}[{sort_name(item)}]"
        case (m.Shape(name=shape), m.FieldGroup(name=group)):
            return f"{shape}.{group}"
        case m.Input(name=name):
            return f"input {name}"
        case m.Shape(name=name) | m.Enum(name=name):
            return name
    return "unknown"


def valid_date(text: str) -> bool:
    """Whether a text spells a date, as a snapshot's date does: YYYY-MM-DD."""
    try:
        return datetime.date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


def texts_of(e) -> Iterator[m.Str]:
    """The text literals of a literal (see `literal`)."""
    match e:
        case m.Str():
            yield e
        case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
            yield from texts_of(a)
            yield from texts_of(b)


def literal(e) -> bool:
    """Whether e is a text literal, or a choice among text literals and absent."""
    match e:
        case m.Str():
            return True
        case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
            return all(isinstance(x, m.Absent) or literal(x) for x in (a, b))
    return False


def quoted(e) -> bool:
    """Whether e is a quoted text, with or without insertions, or a choice among
    quoted texts and absent."""
    match e:
        case m.Str() | m.Template():
            return True
        case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
            return all(isinstance(x, m.Absent) or quoted(x) for x in (a, b))
    return False


def group_member(value, member: str):
    """The field `member` of a value that a line gives a field group of an input:
    `size: v` gives `w` the value `v.w` (§4.9)."""
    match value:
        case m.Path(names=names, line=line):
            return m.Path((*names, member), line)
        case m.Select(base=base, names=names, line=line):
            return m.Select(base, (*names, member), line)
    return m.Select(value, (member,), getattr(value, "line", 0))


def may_be_absent(e) -> bool:
    """Whether e is `absent`, or a choice that may be `absent`."""
    match e:
        case m.Absent():
            return True
        case m.If(then=a, otherwise=b):
            return may_be_absent(a) or may_be_absent(b)
        case m.Coalesce(right=b):
            return may_be_absent(b)
    return False


def missing(t: m.TypeRef | None) -> bool:
    """Whether a value of type t may be missing; an unknown type may be."""
    return t is None or t.optional


def _gathers(sort: object | None) -> str | None:
    """ "list" or "set" for the sort of a list or of a set whose items are no records: values, structs, inputs, field groups, lists, or sets."""
    if isinstance(sort, Collection):
        record = isinstance(sort.item, m.Shape) and sort.item.is_entity
        return None if record else sort.kind
    return None


def compatible(a: object | None, b: object | None) -> bool:
    """Whether two sorts may be the same; an unknown sort may be any."""
    if a is None or b is None:
        return True
    if isinstance(a, Collection) and isinstance(b, Collection):
        return a.kind == b.kind and compatible(a.item, b.item)
    return a == b


def known(sort: object | None) -> float:
    """How much of a sort is known: no level for an unknown sort, one more for each
    collection around a sort, and every level for a sort that is known in full. Two
    sorts that may be the same differ only in how many levels each knows, so the one
    that knows more holds the other."""
    if isinstance(sort, Collection):
        return 1 + known(sort.item)
    return 0 if sort is None else math.inf


def maybe(t: m.TypeRef | None, may_miss: bool) -> m.TypeRef | None:
    return None if t is None else replace(t, optional=may_miss)


def optional(t: m.TypeRef | None) -> bool:
    """Whether a value of type t is known to be one that may be missing."""
    return t is not None and t.optional


class _At:
    """Where an expression stands for the search of the source of a record: its local
    names, the arguments of the definitions around it, its file, and whether it is
    the line being read, whose loops and response the checker knows."""

    def __init__(self, env: dict, subst: dict, file: str, live: bool) -> None:
        self.env, self.subst, self.file, self.live = env, subst, file, live


SOURCES = {
    "after": "a record after the event",
    "host": "a record of a host value",
    "response": "a record of the response",
    "mixed": "a choice between records of two sources",
}


def _nodes(e: object) -> Iterator[object]:
    """e and every node under it."""
    waiting = [e]
    while waiting:
        node = waiting.pop()
        yield node
        if isinstance(node, tuple | list):
            waiting.extend(node)
        elif is_dataclass(node) and not isinstance(node, type):
            waiting.extend(getattr(node, f.name) for f in fields(node))


class _Kept(m.Select):
    """A field that a value keeps from a value that the line does not build: the
    line reads it, and does not give it."""


@dataclass(frozen=True)
class Bound:
    """A name in an event's scope. expr is the binding's expression when it is a read
    that a guard can name; a guard on the binding's name then guards that read too.
    bare is its type with no guards, and value the binding's expression. The item
    that a `sum` ranges over has no value; places gives its decimal places. never
    says that the binding is one read that is never missing where the binding
    stands (§5.3)."""

    expr: object | None
    type: m.TypeRef | None = None
    bare: m.TypeRef | None = None
    value: object | None = None
    places: float | None = None
    never: bool = False


def identities(shape: m.Shape) -> list[m.AppField]:
    """The fields of a record's key, in the order of their declaration."""
    return [f for f in shape.fields if f.identity]


def expand(e, env: dict, seen: frozenset[str] = frozenset()):
    """e with each binding at the head of a read replaced by the binding's read, in
    any order of the bindings; seen stops a cycle."""
    match e:
        case m.Path(names=(head, *rest), line=line) if (
            head not in seen
            and isinstance(env.get(head), Bound)
            and env[head].expr is not None
        ):
            bound = expand(env[head].expr, env, seen | {head})
            if not rest:
                return bound
            if isinstance(bound, m.Path):
                return m.Path(bound.names + tuple(rest), line)
            return m.Select(bound, tuple(rest), line)
        case m.Select(base=base):
            return replace(e, base=expand(base, env, seen))
        case m.Index(base=base, key=at):
            return replace(e, base=expand(base, env, seen), key=expand(at, env, seen))
        case m.Keys(items=items):
            return replace(e, items=tuple(expand(x, env, seen) for x in items))
        case m.Call(args=args, kwargs=kwargs):
            return replace(
                e,
                args=tuple(expand(a, env, seen) for a in args),
                kwargs=tuple((n, expand(v, env, seen)) for n, v in kwargs),
            )
    return e


def reads(e: object) -> list[m.Expr]:
    """The reads in e, each with the reads it extends: a field of a record is read
    after the record."""
    found: list[m.Expr] = []
    match e:
        case m.Path(names=names, line=line):
            found.extend(m.Path(names[:i], line) for i in range(1, len(names) + 1))
            return found
        case m.Select(base=base, names=names, line=line):
            found.extend(reads(base))
            found.extend(
                m.Select(base, names[:i], line) for i in range(1, len(names) + 1)
            )
            return found
        case m.Index(base=base, key=at):
            return [*reads(base), *reads(at), e]
        case (
            m.SetFilter(var=var, collection=around, where=inner)
            | m.Quant(var=var, collection=around, where=inner)
            | m.Sum(expr=inner, var=var, collection=around)
        ):
            # The name that the construct binds is not a read of the scope around it.
            inside = [r for r in reads(inner) if not mentions(r, var)]
            return [*reads(around), *inside]
    if is_dataclass(e) and not isinstance(e, type):
        for f in fields(e):
            value = getattr(e, f.name)
            items = value if isinstance(value, tuple) else (value,)
            for item in items:
                if isinstance(item, tuple):
                    for part in item:
                        found.extend(reads(part))
                else:
                    found.extend(reads(item))
    return found


def mentions(read: m.Expr, name: str) -> bool:
    """Whether a read starts from a name or uses it in a lookup's key."""
    return any(isinstance(r, m.Path) and r.names[0] == name for r in reads(read))


def whole_state(e: m.Expr) -> bool:
    """`before`, `before.s`, and the like: never missing, and not a value."""
    return (
        isinstance(e, m.Path)
        and e.names[0] in ("before", "after")
        and len(e.names) <= 2
    )


def outer_parts(e, outer: set[str], env: dict, names_state) -> list[m.Expr]:
    """The reads in e that other lines establish (§5.3), each once: a line that reads
    them as present reports nothing while one of them is missing. `outer` holds the
    keys that the other lines establish, `env` the names whose bindings a read expands
    through, and `names_state` says whether a name alone reads a state."""
    parts: list[m.Expr] = []
    seen: set[str] = set()
    for read in reads(e):
        for part in reads(expand(read, env)):
            k = key(part)
            if k is None or k in seen or k not in outer or whole_state(part):
                continue
            # A state named alone, as the base of a lookup, is not a value.
            if isinstance(part, m.Path) and names_state(k):
                continue
            seen.add(k)
            parts.append(part)
    return parts


def lets_read(node: object, bound: set[str]) -> Iterator[tuple[str, ...]]:
    """Each name that node calls, or reads at the head of a path, with the names that it
    may stand for, qualified first: `D.f` reads `f` of the description D. A call names a
    declaration. A path that starts with a name that a parameter binds there, or that
    `some`, `all`, a filter, or `sum` binds, reads no `let`; such a name holds for all
    of its construct but the collection that it ranges over."""
    match node:
        case m.Call(name=name):
            yield (name,)
        case m.Path(names=(head, *rest)) if head not in bound:
            yield (f"{head}.{rest[0]}", head) if rest else (head,)
    var = getattr(node, "var", None)
    inner = bound | {var} if isinstance(var, str) else bound
    if isinstance(node, list | tuple):
        for item in node:
            yield from lets_read(item, bound)
    elif is_dataclass(node) and not isinstance(node, type):
        for each in fields(node):
            around = bound if each.name == "collection" else inner
            yield from lets_read(getattr(node, each.name), around)


def way_back(name: str, reads: dict[str, list[str]]) -> list[str] | None:
    """The shortest way from a name back to itself through the names that each name
    reads, the name last; None when no way leads back."""
    ways = {read: [read] for read in reads[name]}
    todo = list(ways)
    while todo and name not in ways:
        at = todo.pop(0)
        for read in reads[at]:
            if read not in ways:
                ways[read] = [*ways[at], read]
                todo.append(read)
    return ways.get(name)


def variant_key(read, value: str) -> str | None:
    """The guard key that the test `read == "value"` establishes; None when read has
    no key. The value is quoted as a text in a key is."""
    at = key(read)
    return None if at is None else f"{at} == {json.dumps(value)}"


def written(e) -> str:
    """How a read is written, for a message; `...` stands for a part with no short form."""
    match e:
        case m.Select(base=base, names=names):
            return f"{written(base)}.{'.'.join(names)}"
        case m.Index(base=base, key=at):
            return f"{written(base)}[{written(at)}]"
        case m.Keys(items=items):
            return ", ".join(written(x) for x in items)
        case m.Call(name=name):
            return key(e) or f"{name}(...)"
        case m.If(then=a, otherwise=b):
            return f"if ... then {written(a)} else {written(b)}"
        case m.Absent():
            return "absent"
    return key(e) or "..."


UNBOUND = object()  # what a name that a construct binds stood for where nothing did


def tens(e) -> int | None:
    """k when e is the literal 10 to the power k, written whole, as `100`, or with
    zeros after its point, as `100.0`."""
    match e:
        case m.Int(value=value) if value > 0:
            text = str(value)
        case m.Dec(text=written) if set(written.partition(".")[2]) <= {"0"}:
            text = written.partition(".")[0].lstrip("0")
        case _:
            return None
    if text == "1" + "0" * (len(text) - 1):
        return len(text) - 1
    return None


def widest(counts: list[float | None]) -> float | None:
    """The most decimal places among values; None when one is unknown."""
    if not counts or any(c is None for c in counts):
        return None
    return max(c for c in counts if c is not None)


def whole_literals(e) -> list[tuple[str, int]]:
    """The number literals that e may be, each as written with its integer digits;
    a literal whose integer part is 0 has none."""
    match e:
        case m.Int(value=value):
            return [(str(value), len(str(value)) if value else 0)]
        case m.Dec(text=text):
            whole = text.split(".")[0].lstrip("0")
            return [(text, len(whole))]
        case m.Neg(expr=inner):
            return [(f"-{shown}", digits) for shown, digits in whole_literals(inner)]
        case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
            return whole_literals(a) + whole_literals(b)
    return []


def dec_places(text: str) -> int:
    """The decimal places of a decimal literal's value: 0.950 has 2."""
    return len(text.split(".")[1].rstrip("0"))


def after_read(e: object) -> bool:
    """Whether e is a state after the event, `after.s`, or one of its records,
    `after.s[k]`."""
    match e:
        case m.Path(names=("after", _)) | m.Index(base=m.Path(names=("after", _))):
            return True
    return False


def _mays(node: object) -> Iterator[tuple[str, int]]:
    """The event and the line of each `actor may EVENT` in node."""
    if isinstance(node, m.May):
        if isinstance(node.event, m.Path) and len(node.event.names) == 1:
            yield node.event.names[0], node.line
        return
    if isinstance(node, list | tuple):
        for item in node:
            yield from _mays(item)
    elif is_dataclass(node) and not isinstance(node, type):
        for each in fields(node):
            yield from _mays(getattr(node, each.name))


def stated_record(e: object) -> m.Index | None:
    """The record that a defining line `after.s[k] == X`, or `X == after.s[k]`,
    states (§6), read as the lowering reads it: a line with the state after the
    event on both sides states nothing. None for any other line."""
    match e:
        case m.Compare(op="==", left=a, right=b) if after_read(a) != after_read(b):
            record = a if after_read(a) else b
            return record if isinstance(record, m.Index) else None
    return None


class _Every(frozenset[str]):
    """Every state: what the lines of `transition:` read as states that an event may
    state whole (`touched`), because they bind every event."""

    def __contains__(self, name: object) -> bool:
        return True


_EVERY = _Every()


def touched(conds: tuple) -> set[str]:
    """The states whose records the postconditions may drop: one that a line states
    whole, as `after.s == X` or `X == after.s` does, and one that a line
    `missing after.s[k]` removes a record of. Every other state keeps the records
    that the state before holds (§6). The lines are read as the lowering reads
    them: a line with the state after the event on both sides states nothing, and
    `after.s == if C then A else B` states s where a branch does."""

    def whole(value: object) -> bool:
        match value:
            case m.If(then=then, otherwise=otherwise):
                return whole(then) or whole(otherwise)
        return not after_read(value)

    found: set[str] = set()
    for c in conds:
        match c:
            case m.Cond(expr=m.Compare(op="==", left=a, right=b)):
                if after_read(b) and not after_read(a):
                    a, b = b, a
                match a:
                    case m.Path(names=("after", name)) if whole(b):
                        found.add(name)
            case m.Cond(
                expr=m.Missing(path=m.Index(base=m.Path(names=("after", name))))
            ):
                found.add(name)
            case m.CondWhen(conds=inner) | m.CondAll(conds=inner):
                found |= touched(inner)
    return found


@dataclass(frozen=True)
class Diagnostic:
    file: str
    line: int
    message: str
    # A finding of a description's rule: the rule's description and code, which the
    # message also begins with. `vard check --json` gives them as fields of their own.
    description: str | None = None
    code: str | None = None

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.message}"


@dataclass
class Model:
    """The files one check loads, in load order: imported files first."""

    entry: str
    files: dict[str, m.SourceFile] = field(default_factory=dict)
    project: Project = field(default_factory=lambda: Project(""))
    edited: dict[str, str] = field(default_factory=dict)  # the text of a file, by path
    # The files of the project, when a project check reads them as one model: the rules
    # of a root then read the names of each of them (§10.4).
    listed: tuple[str, ...] = ()
    # Whether the model is a built model: one without the declarations that a mark
    # `planned` covers (§10.6, vard.planned).
    built: bool = False


def load(
    path: str,
    text: str | None = None,
    project: Project | None = None,
    edited: dict[str, str] | None = None,
) -> Model:
    """Read `path` and every file it imports; a missing file is an error, and so is a
    cycle of imports that brings more than declared elements.
    text, when given, is the text of `path`, whose imports are read from disk beside
    it, as a rule scenario's model is. project, when given, decides instead of the
    project that `path` finds, as it does for a file that a project lists. edited, when
    given, holds the text of any file of the model, in place of the text on disk."""
    model = Model(
        os.path.normpath(path),
        project=project or find_project(path),
        edited=edited or {},
    )
    _load(model, model.entry, text)
    _cycles(model)
    return model


def load_beside(model: Model, path: str) -> None:
    """Read one more file into a model whose entry does not reach it. It is checked with
    the model and adds nothing to the specification of the entry."""
    _load(model, path)
    _cycles(model)


def _load(model: Model, path: str, text: str | None = None) -> None:
    """Read `path` and each file that it imports and the model lacks, each file after
    the files that it imports, in the order of the imports. The files being read wait
    in a list, each above the file that imports it, and not in calls inside one
    another, so a chain of imports of any length reads."""
    waiting = [_Reading(path, parse_model_file(path, model.edited.get(path, text)))]
    reading = {path}
    while waiting:
        top = waiting[-1]
        file, source = top.path, top.source
        if top.next == len(source.imports):
            waiting.pop()
            reading.remove(file)
            model.files[file] = source
            continue
        at = top.next
        top.next += 1
        imp = source.imports[at]
        target = model.project.resolve(file, imp)
        source.imports[at] = replace(imp, target=target)
        if target == file:
            raise CompileError(file, imp.line, f"import cycle through {imp.path}")
        # An import of a file that is being read closes a cycle, which is judged when
        # every file is read.
        if target in reading or target in model.files:
            continue
        if not os.path.isfile(target):
            raise CompileError(
                file, imp.line, model.project.missing(file, imp.path, target)
            )
        waiting.append(
            _Reading(target, parse_model_file(target, model.edited.get(target)))
        )
        reading.add(target)


@dataclass
class _Reading:
    """A file that `_load` reads, and the index of its next import to read."""

    path: str
    source: m.SourceFile
    next: int = 0


def _cycles(model: Model) -> None:
    """Report an import cycle that brings more than declared elements (§10.2). Two
    files may import each other's declared elements, as a list that opens a page and
    the page that names the list. Every other name stays out of a cycle: a description
    as a parent, a kind, a type, a state, a top-level `let`, an event, and a rule. So a
    cycle of top-level `let`s still stays in one file, where `define_cycles` finds it.
    The answer does not depend on the file that the check starts from: each import
    between two files that reach each other is judged."""
    targets = {
        path: [imp.target for imp in source.imports]
        for path, source in model.files.items()
    }
    reached: dict[str, set[str]] = {}

    def reach(start: str) -> set[str]:
        if start not in reached:
            found: set[str] = set()
            waiting = list(targets[start])
            while waiting:
                file = waiting.pop()
                if file not in found and file in targets:
                    found.add(file)
                    waiting.extend(targets[file])
            reached[start] = found
        return reached[start]

    for path in sorted(model.files):
        for imp in model.files[path].imports:
            other = model.files.get(imp.target)
            if other is None or path not in reach(imp.target):
                continue
            # A name that the file also gives something else brings that with it: an
            # import of the name of a description brings the description, whatever
            # else has the name.
            also = {
                d.name
                for items in (
                    other.describes,
                    other.aliases,
                    other.enums,
                    other.shapes,
                    other.inputs,
                    other.states,
                    other.defines,
                    other.events,
                )
                for d in items
            }
            declared = {element.name for element in other.elements} - also
            brought = [name for name, _ in imp.names if name not in declared]
            brought += [f'rule "{rule}"' for rule, _ in imp.rules]
            if brought:
                raise CompileError(
                    path,
                    imp.line,
                    f"import cycle through {imp.path}: two files may import each "
                    f"other's declared elements only, and {brought[0]} is none",
                )


def imported_path(source: m.SourceFile, imp: m.Import) -> str:
    return imp.target


# Names


@dataclass(frozen=True)
class Decl:
    kind: str  # type, state, define, event, block, element, action, host, ui
    obj: object
    file: str


@dataclass
class Scope:
    """The names one file can use: its own and those its direct imports supply."""

    names: dict[str, Decl] = field(default_factory=dict)
    codes: dict[str, m.ModelCode] = field(default_factory=dict)
    namespaces: dict[str, Scope] = field(default_factory=dict)


def own_names(source: m.SourceFile, words: dict[int, m.Describe]) -> Scope:
    """The names a file declares; a description supplies its base's words too, from
    words, keyed by the id of its block."""
    scope = Scope()
    decls: list[tuple[str, str, object, int]] = []
    for kind, items in (
        ("type", source.aliases),
        ("type", source.enums),
        ("type", source.shapes),
        ("type", source.inputs),
        ("state", source.states),
        ("define", source.defines),
        ("event", source.events),
        ("ui", source.elements),
    ):
        decls.extend((d.name, kind, d, d.line) for d in items)
    for block in source.describes:
        block = words.get(id(block), block)
        names = Scope()
        for kind, items in (
            ("element", block.elements),
            ("action", block.actions),
            ("host", block.hosts),
        ):
            for d in items:
                decls.append((d.name, kind, d, d.line))
                names.names[d.name] = Decl(kind, d, source.path)
        scope.namespaces[block.name] = names
        decls.append((block.name, "block", block, block.line))
    for name, kind, obj, _ in decls:
        scope.names.setdefault(name, Decl(kind, obj, source.path))
    if source.describes:  # the file's description qualifies every name of the file
        header = scope.namespaces[source.describes[0].name]
        for name, decl in scope.names.items():
            header.names.setdefault(name, decl)
    for code in source.codes:
        scope.codes.setdefault(code.name, code)
    return scope


# The checker


class _Checker:
    def __init__(self, model: Model):
        self.model = model
        self.diagnostics: list[Diagnostic] = []
        self.seen: set[tuple[str, int, str]] = set()
        # The words of each description, with its base's, by the id of its block.
        self.words: dict[int, m.Describe] = {}
        # By the id of an element: the element a specialization specializes, and the
        # description that first holds the element.
        self.specializes: dict[int, m.Element] = {}
        self.owner: dict[int, str] = {}
        self.kind_keys: dict[int, str] = {}  # each element's kind in the standard facts
        self.shape_keys: dict[int, str] = {}  # each entity's or struct's name in them
        self.own: dict[str, Scope] = {}
        self.scopes: dict[str, Scope] = {}
        self.actors: dict[str, str | None] = {}  # those of the contract in force
        # Each event's contract, by the id of the event, and each contract's file.
        self.governing: dict[int, m.AppContract] = {}
        # The entity or the struct of the record that each `with` patches, by the id
        # of the `with`: a field that it names can take its default (§5.2).
        self.patched: dict[int, m.Shape] = {}
        self.file = ""
        self.expanding: set[str] = set()  # inputs whose fields are being computed
        # The result types of definitions. Inferring one reads its body in its own
        # file, quietly: the check of that file reports the body's problems.
        self.results: dict[tuple[str, str], m.TypeRef | None] = {}
        self.inferring: set[tuple[str, str]] = set()
        # Whether each `let` name of a file that takes no parameters is one read that
        # is never missing (§5.3); None while its expression is being read.
        self.aliases: dict[tuple[str, str], bool | None] = {}
        # The top-level `let`s on a cycle, by file and name, whose type is not inferred.
        self.cyclic: set[tuple[str, str]] = set()
        # The decimal places of definitions' results, inferred the same way, and the
        # bindings whose decimal places are being read.
        self.define_places: dict[tuple[str, str], float | None] = {}
        self.placing: set[str] = set()
        # The decimal places of the items of the collection that a name in scope ranges over, by name.
        # Each holds the type that the scope gives the name, the places, and what the
        # name stood for in the scope around the construct (UNBOUND for nothing).
        self.ranged: dict[str, tuple[object, float | None, object]] = {}
        # The collection whose items each name of a loop being read ranges over.
        self.over: dict[str, object] = {}
        self.quiet = False
        # The file of each shape and input, for the types the checker builds from them,
        # and of each event, code, and contract, whose codes resolve in its file.
        self.origin = {
            id(d): path
            for path, source in model.files.items()
            for d in (
                *source.shapes,
                *source.inputs,
                *(v.shape for e in source.enums for v in e.values if v.shape),
                *source.events,
                *source.codes,
                *([source.contract] if source.contract is not None else []),
            )
        }
        self.origin[id(REFUSAL)] = CORE
        self.scopes[CORE] = Scope({"refusal": Decl("type", REFUSAL, CORE)})
        # Presence (docs/language-reference.md §5.3): the keys of reads that a guard established;
        # the states that an event's postconditions state whole; whether a condition is
        # being read; and whether bindings read as they would with no guards.
        self.guarded: frozenset[str] = frozenset()
        self.responded: set[str] = (
            set()
        )  # the response fields a requirement cannot read
        # While a requirement is read: each binding whose expression reads a field
        # that the host chooses, with that field's name. A requirement cannot read it.
        self.chosen_through: dict[str, tuple[object, str]] = {}
        self.touched: set[str] | frozenset[str] = set()
        # The record that the defining line being read states, which it does not read.
        self.stated: m.Index | None = None
        self.in_condition = False
        self.bare = False
        # Whether an event's lines are being read: there a state is written
        # before.s or after.s (§4.8), while a scenario's lines name it alone.
        self.in_event = False
        self.response_names: frozenset[str] = frozenset()  # of the event being read
        # Whether a parameter's refinement is being read, which applies at admission
        # and so reads no state after the event.
        self.refining = False
        # Whether the lines of a state's `transition:` are being read (§4.8).
        self.ruling = False
        # Whether presence is checked; interface elements check only sorts.
        self.presence = True
        # Whether the line being read judges an event or a state: a line of an event,
        # of a state, or a refinement. An interface, a scenario, and a top-level `let`
        # do not; a `let` is judged where such a line reads it.
        self.judging = False
        # The names that the attempt gives where an event's lines are being read, or
        # the fields of the struct whose rules are: one of a required type that is no
        # record is never missing (§5.3).
        self.given: frozenset[str] = frozenset()
        # The names that the constructs around the line bind: the variable of `some`,
        # of `all`, of a filter, or of `sum`.
        self.rebound: frozenset[str] = frozenset()
        # The names each declared element declares, by its file and name.
        self.ui_declared: dict[tuple[str, str], dict[str, m.TypeRef | None] | None] = {}
        self.declaring: set[tuple[str, str]] = set()
        self.labels = Labels(self)
        # The standard facts of the model's elements, and the rules of its descriptions.
        self.facts = Facts()
        # The keys of events, actions, and states in the standard facts, by id.
        self.term_keys: dict[int, str] = {}
        # The elements as written (vard.written).
        self.written = Written()
        # The elements under descriptions and under their entries, as written. They
        # are no elements of an interface, so they stand apart from those.
        self.served = Written()
        self.rules = RuleTrees(self, self.report)
        self.cases = Cases(self)
        # The case of each journey that the model runs, by the journey's id.
        self.journey_cases: dict[int, JourneyCase] = {}
        # The text literals that stand for a date or a timestamp, by id, each with which of the two. A snapshot holds one form of a time, and a literal is as its source writes it, so the pass gives the tree the value of each in the form of a snapshot (vard.prepared).
        self.time_texts: dict[int, str] = {}
        # The comparisons with `==` or `!=` of two lists or of two sets whose items are no records, by id, each with which of the two it compares (vard.prepared).
        self.gathered: dict[int, str] = {}
        # The values of a key of an `int` identity whose decimal places the check does not count as none, by id (vard.prepared).
        self.fractional: set[int] = set()
        # The type of each list or set that a line writes out, and of each choice by `if` or `??`, by id: what tells an item that is a list or a set from one that is a value, and the sort of a choice that is always missing (vard.prepared).
        self.typed: dict[int, m.TypeRef | None] = {}

    @contextmanager
    def guarding(self, keys: set[str]) -> Iterator[None]:
        """Read with these keys established, in addition to the current ones."""
        saved = self.guarded
        self.guarded = saved | keys
        try:
            yield
        finally:
            self.guarded = saved

    @contextmanager
    def binding(self, var: str) -> Iterator[None]:
        """Read where a construct binds a name: what the scope around establishes of
        that name says nothing of the new one, and the new one is no name that the
        attempt gives, though a parameter of the event may have its spelling."""
        saved = self.guarded, self.given, self.rebound
        # A key names var where var stands as a value: not in a quoted text, a field
        # after a dot, an argument's name, or the name of a call.
        name = re.compile(rf"(?<![\w.]){re.escape(var)}(?![\w:(])")
        self.guarded = frozenset(
            k for k in saved[0] if not name.search(QUOTED.sub('""', k))
        )
        self.given = saved[1] - {var}
        self.rebound = saved[2] | {var}
        try:
            yield
        finally:
            self.guarded, self.given, self.rebound = saved

    @contextmanager
    def ranging(
        self, var: str, item: m.TypeRef | None, collection, env: dict, events: bool
    ) -> Iterator[None]:
        """Read where a construct binds var to each item of collection: as binding
        does, and with the decimal places that the items may have, which a number
        that the collection's values hold may widen beyond the places of its type, as
        `[i, d]` holds a `decimal(4, 1)` though its type is a list of `int`. item is
        the type that the scope gives var: the places hold where var reads that very
        type, and not where a definition's parameter or another binding has var's
        spelling."""
        over = self.over.get(var, UNBOUND)
        self.over[var] = collection
        saved = self.ranged.get(var)
        self.ranged[var] = (
            item,
            self.places(collection, env, events),
            # Under two constructs that bind one name, what the outer one shadowed.
            saved[2] if saved is not None else env.get(var, UNBOUND),
        )
        try:
            with self.binding(var):
                yield
        finally:
            if saved is None:
                del self.ranged[var]
            else:
                self.ranged[var] = saved
            if over is UNBOUND:
                del self.over[var]
            else:
                self.over[var] = over

    @contextmanager
    def reading_actors_of(self, event: m.AppEvent) -> Iterator[None]:
        """Read with the actors of the contract that governs an event."""
        saved = self.actors
        self.actors = _actors(self.governing.get(id(event)))
        try:
            yield
        finally:
            self.actors = saved

    def reactions_of(self, node: Node) -> list[tuple[Clause, str, bool]]:
        """The clauses that an element follows, each with the file that writes it and
        whether it is a default reaction: the element's own clauses, and after them
        each default reaction that it takes of the description through which its file
        reads its kind, for an outcome, and for a refusal a code, that no clause of
        the element handles. A reaction follows the outcome of the element's event,
        so an element that sends no event takes none (docs/language-reference.md
        §8.5)."""
        found = [(clause, node.file, False) for clause in node.clauses]
        sends = any(
            isinstance(value, Sent)
            for values in node.slots.values()
            for value in values
        )
        if node.through is None or not sends:
            return found
        own = {(clause.outcome, clause.code) for clause in node.clauses}
        blocks = [
            (path, block, self.words.get(id(block), block))
            for path, source in self.model.files.items()
            for block in source.describes
        ]
        for path, block, every in blocks:
            if (path, block.name) != node.through:
                continue
            for default in every.reactions:
                clause = self.written.defaults.get(id(default))
                handled = (default.outcome, default.code) in own or (
                    default.outcome == "refused" and ("refused", None) in own
                )
                if clause is None or handled:
                    continue
                home = next(
                    file
                    for file, written, _ in blocks
                    if any(r is default for r in written.reactions)
                )
                found.append((clause, home, True))
        return found

    def report(self, line: int, message: str) -> None:
        if self.quiet:
            return
        key = (self.file, line, message)
        if key not in self.seen:
            self.seen.add(key)
            self.diagnostics.append(Diagnostic(self.file, line, message))

    def read_names(self) -> None:
        """Each description's terms and the names each file can use, without reading
        any body. `vard requirements` stops here, because it judges nothing."""
        for path, source in self.model.files.items():
            for block in source.describes:
                self.words_of(path, block)
        for path, source in self.model.files.items():
            self.own[path] = own_names(source, self.words)
        for path, source in self.model.files.items():
            self.file = path
            self.declarations(source)
            self.scopes[path] = self.scope_of(source)

    def run(self) -> list[Diagnostic]:
        self.read_names()
        # Before any line is read: inferring a type follows a cycle of `let`s as far as
        # it goes.
        for path, source in self.model.files.items():
            self.file = path
            self.define_cycles(path, source.defines)
        for path, source in self.model.files.items():
            self.file = path
            self.labels.declarations(source)
        for path, source in self.model.files.items():
            if source.contract is not None:
                self.file, self.scope = path, self.scopes[path]
                self.second_contract(path, source.contract)
                self.contract_clauses(source.contract)
        for path, source in self.model.files.items():
            self.file = path
            self.check_file(source, self.scopes[path])
        self.may_cycles()
        self.prose_rule_ids()
        for path, source in self.model.files.items():
            self.file = path
            for event in source.events:
                if id(event) not in self.governing:
                    self.report(
                        event.line,
                        f"event {event.name} is in no contract; name it in `events:`",
                    )
        elements = {id(e): e for d in self.words.values() for e in d.elements}
        for element in elements.values():
            base = self.specializes.get(id(element))
            if base is not None:
                kind, of = self.kind_key(element), self.kind_key(base)
                self.facts.specializes.add((kind, of))
        for path, source in self.model.files.items():
            self.cases.read_file(path, source)
        for path, source in self.model.files.items():
            journey_check.check(self, path, source)
        if not self.diagnostics:
            self.unique_in_force()
        return sorted(self.diagnostics, key=lambda d: (d.file, d.line))

    # Declarations and scope

    def declarations(self, source: m.SourceFile) -> None:
        seen: dict[str, int] = {}
        decls = [
            *source.aliases,
            *source.enums,
            *source.shapes,
            *source.inputs,
            *source.states,
            *source.defines,
            *source.events,
            *source.describes,
            *source.elements,
        ]
        for block in source.describes:
            decls.extend((*block.elements, *block.actions, *block.hosts))
        for d in sorted(decls, key=lambda d: d.line):
            if d.name in seen:
                self.report(
                    d.line, f"{d.name} is declared twice; first on line {seen[d.name]}"
                )
            seen.setdefault(d.name, d.line)
        # A file's names include the words its descriptions take from their bases.
        for block in source.describes:
            own = {w.name for w in (*block.elements, *block.actions, *block.hosts)}
            every = self.words.get(id(block), block)
            for word in (*every.elements, *every.actions, *every.hosts):
                if word.name in seen and word.name not in own:
                    self.report(
                        seen[word.name],
                        f"{word.name} is also a term that {block.name} takes from "
                        f"{block.base}",
                    )
        codes: dict[str, int] = {}
        for code in source.codes:
            if code.name in codes:
                self.report(code.line, f"duplicate code {code.name}")
            codes.setdefault(code.name, code.line)
        if source.contract is None:
            return
        declared: set[str] = set()
        for name, _, line in source.contract.actors:
            if name in declared:
                self.report(line, f"duplicate actor {name}")
            declared.add(name)
        for name, parent, line in source.contract.actors:
            if parent is not None and parent not in declared:
                self.report(
                    line, f"actor {name} is a kind of undeclared actor {parent}"
                )
        self.actor_cycles(source.contract.actors)

    def actor_cycles(self, actors: tuple[tuple[str, str | None, int], ...]) -> None:
        """Report each cycle of actor kinds once, at its first actor: an actor is not
        a kind of itself, and the lowering would follow the cycle forever."""
        parents = {name: parent for name, parent, _ in actors}
        seen: set[str] = set()
        for name, _, line in actors:
            chain = [name]
            while (
                parent := parents.get(chain[-1])
            ) is not None and parent not in chain:
                chain.append(parent)
            if parent != name or name in seen:
                continue
            seen.update(chain)
            through = f" through {chain[-1]}" if len(chain) > 1 else ""
            self.report(line, f"actor {name} is a kind of itself{through}")

    def define_cycles(self, file: str, defines: list[m.AppDefine]) -> None:
        """Report each cycle of a file's top-level `let`s once, at its first `let`
        (§2.6), and keep them in `cyclic`: the lowering writes a `let`'s body where a
        line reads it, and would follow the cycle forever. Imports form no cycle, so a
        cycle stays in one file."""

        def declared(names: tuple[str, ...]) -> str | None:
            for name in names:
                decl = self.lookup(name, file)
                if decl is not None:
                    own = decl.kind == "define" and decl.file == file
                    return decl.obj.name if own else None  # type: ignore[attr-defined]
            return None

        reads = {
            define.name: [
                name
                for names in lets_read(define.expr, {p for p, _ in define.params})
                if (name := declared(names)) is not None
            ]
            for define in defines
        }
        seen: set[str] = set()
        for define in defines:
            # The shortest way back to this `let`, with the `let`s it passes through.
            cycle = way_back(define.name, reads)
            if cycle is None:
                continue
            self.cyclic.add((file, define.name))
            if seen.intersection(cycle):
                continue
            seen.update(cycle)
            through = cycle[:-1]
            said = f" through {', '.join(through)}" if through else ""
            self.report(define.line, f"let {define.name} depends on itself{said}")

    # The chain of a file: what its description refines

    def chain_files(self, path: str) -> list[str]:
        """The file and the files of the descriptions its description refines, nearest
        first."""
        describes = self.model.files[path].describes
        if not describes:
            return [path]
        found = [path]
        for file, _ in self.parents_of(path, describes[0]):
            if file not in found:
                found.append(file)
        return found

    def held_by(self, path: str, block: m.Describe) -> list[tuple[str, m.Describe]]:
        """The description and what binds it, parent first: at each step up its parents,
        a second description sits inside its file's first, which holds them all."""
        found: list[tuple[str, m.Describe]] = []
        seen: set[int] = set()

        def visit(at: str, held: m.Describe) -> None:
            walk = [(at, held), *self.parents_of(at, held)]
            for step_file, step in reversed(walk):
                if id(step) in seen:
                    continue
                seen.add(id(step))
                first, *seconds = self.model.files[step_file].describes
                if step is not first:
                    visit(step_file, first)
                found.append((step_file, step))
                if step is first:
                    for second in seconds:
                        visit(step_file, second)

        visit(path, block)
        return found

    def import_steps(self, path: str) -> list[ImportStep]:
        """Each name that a file of the specification imports: the file's chain, and
        the file of each description that an imported name brings. An import does not
        pass a name on, but what a description states binds whoever takes it, and that
        includes what its file imports."""
        return self.import_walk(path)[0]

    def rule_imports(self, path: str) -> list[RuleImport]:
        """Each `import rule "ID"` of the files that `import_steps` walks."""
        return self.import_walk(path)[1]

    def import_walk(self, path: str) -> tuple[list[ImportStep], list[RuleImport]]:
        steps: list[ImportStep] = []
        rules: list[RuleImport] = []
        visited: set[str] = set()

        def visit(file: str) -> None:
            if file in visited:
                return
            visited.add(file)
            source = self.model.files[file]
            # A parent binds as a parent does: a walk up reaches it, with what it brings.
            parent = source.describes[0].base if source.describes else None
            for imp in source.imports:
                target = imported_path(source, imp)
                rules.extend(
                    RuleImport(file, imp.path, target, rule, line)
                    for rule, line in imp.rules
                )
                for name, line in imp.names:
                    if name == parent:
                        continue
                    step = self.import_step(file, imp, name, line)
                    steps.append(step)
                    for at, _ in step.blocks:
                        visit(at)

        for file in reversed(self.chain_files(path)):
            visit(file)
        return steps, rules

    def import_step(self, file: str, imp: m.Import, name: str, line: int) -> ImportStep:
        target = imported_path(self.model.files[file], imp)
        describes = self.model.files[target].describes
        named = [b for b in describes if b.name == name]
        taken = named or [b for b in describes if self.holds_word(target, b, name)]
        blocks = {
            id(held): (at, held)
            for block in taken
            for at, held in self.held_by(target, block)
        }
        return ImportStep(
            file, imp.path, target, name, line, bool(named), tuple(blocks.values())
        )

    def holds_word(self, path: str, block: m.Describe, name: str) -> bool:
        """Whether a description declares a word, or takes it from a parent."""
        return any(
            word.name == name
            for _, held in ((path, block), *self.parents_of(path, block))
            for word in (*held.elements, *held.actions, *held.hosts)
        )

    def named_rules(self, path: str) -> list[tuple[str, str, m.DescribedRule]]:
        """Each rule that an import names, without the description that holds it: one
        that an imported event cites, and one that `import rule "ID"` writes, with the
        file that imports it and the file of the rule. Both resolve in the imported
        file's specification, as a citation resolves in the event's own file."""
        found = []
        for imported in self.rule_imports(path):
            found.extend(
                (imported.importer, at, rule)
                for at, rule in self.prose_rules_of(imported.target)
                if rule.id == imported.id
            )
        for step in self.import_steps(path):
            for event in self.model.files[step.target].events:
                if event.name == step.name and event.label is not None:
                    found.extend(
                        (step.importer, at, rule)
                        for at, rule in self.prose_rules_of(step.target)
                        if rule.id == event.label
                    )
        return found

    def prose_rules_of(self, path: str) -> list[tuple[str, m.DescribedRule]]:
        """Each `rule "ID":` of a file's specification, parent first, with its file: the
        rules that `vard requirements` prints, those of the file's chain, of each
        description that an import brings, and those that an import names."""
        held = [
            (file, block)
            for file in reversed(self.chain_files(path))
            for block in self.model.files[file].describes
        ]
        for step in self.import_steps(path):
            held.extend(step.blocks)
        found = {
            (file, rule.line): (file, rule)
            for file, block in held
            for rule in block.prose_rules
        }
        for _, file, rule in self.named_rules(path):
            found.setdefault((file, rule.line), (file, rule))
        return list(found.values())

    def prose_rule_ids(self) -> None:
        """An ID names one rule of a specification, so a citation has one text."""
        first: dict[str, tuple[str, int]] = {}
        for file, rule in self.prose_rules_of(self.model.entry):
            held = first.setdefault(rule.id, (file, rule.line))
            if held != (file, rule.line):
                self.file = file
                self.report(
                    rule.line,
                    f'rule "{rule.id}" is declared twice in this specification; '
                    f"first at {held[0]}:{held[1]}",
                )

    def contract_of(self, path: str) -> m.AppContract | None:
        """The contract on a file's chain."""
        for file in self.chain_files(path):
            contract = self.model.files[file].contract
            if contract is not None:
                return contract
        return None

    def second_contract(self, path: str, contract: m.AppContract) -> None:
        """A chain holds one contract: an import may bring another, a parent may not."""
        for file in self.chain_files(path)[1:]:
            other = self.model.files[file].contract
            if other is not None:
                self.report(
                    contract.line,
                    f"a second contract on this file's chain; {other.name} is in {file}",
                )
                return

    # Descriptions and their bases

    def visible(self, path: str) -> dict[str, tuple[str, m.Describe]]:
        """The descriptions a file can name as a base: its own and those its imports
        bring, with the file of each."""
        source = self.model.files[path]
        found = {b.name: (path, b) for b in source.describes}
        for imp in source.imports:
            other = imported_path(source, imp)
            names = {n for n, _ in imp.names}
            for block in self.model.files[other].describes:
                if block.name in names:
                    found.setdefault(block.name, (other, block))
        return found

    def parent_of(self, path: str, block: m.Describe) -> tuple[str, m.Describe] | None:
        """The description that block refines, with its file: the description of its
        name in the file that `from` names."""
        if block.parent_file is None:
            return None
        file = next(
            imp.target
            for imp in self.model.files[path].imports
            if imp.path == block.parent_file
        )
        for parent in self.model.files[file].describes:
            if parent.name == block.base:
                return file, parent
        return None

    def words_of(self, path: str, block: m.Describe) -> m.Describe:
        """The description with the words of its base added; reports a base that is
        missing. Only a file's first description has a base, the base stands in another
        file, and imports form no cycle, so no chain of bases cycles."""
        if id(block) in self.words:
            return self.words[id(block)]
        saved, self.file = self.file, path
        result = block
        found = self.parent_of(path, block)
        if block.base is None:
            if any(element.base is not None for element in block.elements):
                result = self.merge(m.Describe(block.name, (), (), (), 0), block)
        elif found is None:
            self.report(block.line, f"{block.base} is not a description")
        else:
            base = self.words_of(*found)
            self.file = path
            result = self.merge(base, block)
        self.words[id(block)] = result
        for element in result.elements:
            self.owner.setdefault(id(element), block.name)  # a base's words come first
        self.file = saved
        return result

    def descends(self, element: m.Element, base: m.Element) -> bool:
        """Whether element is base or a specialization of it, directly or through
        others. Elements are compared by identity: two descriptions may each declare
        an element of the same name."""
        found: m.Element | None = element
        while found is not None:
            if found is base:
                return True
            found = self.specializes.get(id(found))
        return False

    def place_of(self, element: m.Element) -> str | None:
        """Where an element of the kind stands, if its declaration says so: `describe`,
        `host`, or `action`. A specialization keeps the place of its base."""
        found = element
        while (base := self.specializes.get(id(found))) is not None:
            found = base
        return found.place

    def element_name(self, element: m.Element) -> str:
        """An element's name qualified by the description that first holds it."""
        owner = self.owner.get(id(element))
        return f"{owner}.{element.name}" if owner else element.name

    def kind_key(self, element: m.Element) -> str:
        """An element's kind in the standard facts: its qualified name, numbered when
        another element took that name first, as an element of a second description
        of the same name in another file does (`UI.page#2`)."""
        return _numbered(self.kind_keys, element, self.element_name(element))

    def field_key(self, shape: m.Shape, name: str) -> str:
        """A field in the standard facts: qualified by the entity or struct that declares
        it, numbered when another declaration took that entity's name first, as one of
        the same name in a sibling file does (`Thing#2.title`)."""
        return f"{_numbered(self.shape_keys, shape, shape.name)}.{name}"

    def merge(self, base: m.Describe, block: m.Describe) -> m.Describe:
        """The words of base with those of block added. A description declares no word
        its base has; it specializes an inherited element with `as`. Its default clause
        replaces the base's clause with the same outcome and code."""
        taken = {w.name for w in (*base.elements, *base.actions, *base.hosts)}
        elements = {e.name: e for e in base.elements}
        for element in block.elements:
            if element.base is not None:
                elements[element.name] = self.specialize(base, block, element)
                continue
            if element.name in elements:
                self.report(
                    element.line,
                    f"{base.name} declares {element.name}; specialize it with "
                    f"`element {element.name} as {base.name}.{element.name}:`",
                )
            elif element.name in taken:
                self.report(element.line, f"{base.name} declares {element.name}")
            elements[element.name] = element
        for word in (*block.actions, *block.hosts):
            if word.name in taken:
                self.report(word.line, f"{base.name} declares {word.name}")
        own = {(r.outcome, r.code) for r in block.reactions}
        codes = {c.name for c in base.codes}
        for code in block.codes:
            if code.name in codes:
                self.report(code.line, f"{base.name} declares code {code.name}")
        return replace(
            block,
            elements=tuple(elements.values()),
            codes=(*base.codes, *(c for c in block.codes if c.name not in codes)),
            actions=(*base.actions, *(a for a in block.actions if a.name not in taken)),
            hosts=(*base.hosts, *(h for h in block.hosts if h.name not in taken)),
            reactions=(
                *(r for r in base.reactions if (r.outcome, r.code) not in own),
                *block.reactions,
            ),
        )

    def specialize(
        self, base: m.Describe, block: m.Describe, element: m.Element
    ) -> m.Element:
        """An inherited element with the slots and exposed names a specialization adds.
        It keeps every inherited slot, its type, `main`, and `subject`, so it adds only
        optional or bool slots."""
        assert element.base is not None
        description, name = element.base
        if description != base.name or block.base is None:
            imported = self.imported_description(description)
            if imported is None:
                self.report(
                    element.line,
                    (
                        f"{block.name} has no base for element {element.name} to specialize"
                        if block.base is None
                        else f"element {element.name} specializes an element of "
                        f"{description}; the base of {block.name} is {base.name}, and "
                        f"no import names {description}"
                    ),
                )
                return element
            if any(e.name == name for e in base.elements):
                self.report(
                    element.line,
                    f"{base.name} already holds {name}; specialize it with "
                    f"`element {name} as {base.name}.{name}:`",
                )
                return element
            base = imported
        inherited = next((e for e in base.elements if e.name == name), None)
        if inherited is None:
            self.report(element.line, f"{base.name} declares no element {name}")
            return element
        if name != element.name:
            self.report(
                element.line,
                f"a specialization keeps its element's name: "
                f"`element {name} as {base.name}.{name}:`",
            )
            return element
        declared = {s.name for s in inherited.slots}
        added = []
        for slot in element.slots:
            if slot.name in declared:
                self.report(
                    slot.line,
                    f"{base.name}.{name} declares {slot.name}; a specialization "
                    "only adds",
                )
                continue
            if slot.main:
                self.report(slot.line, "a specialization adds no main slot")
            elif slot.subject:
                self.report(slot.line, "a specialization adds no subject")
            elif not (slot.exposed or slot.type.optional or slot.type.name == "bool"):
                self.report(
                    slot.line,
                    f"a specialization adds no required slot; make {slot.name} "
                    "optional or bool",
                )
            added.append(slot)
        result = m.Element(name, (*inherited.slots, *added), element.line, element.base)
        self.specializes[id(result)] = inherited
        return result

    def imported_description(self, name: str) -> m.Describe | None:
        """A description that the file being checked imports by name, with its words."""
        found = self.visible(self.file).get(name)
        if found is None or found[0] == self.file:
            return None
        return self.words_of(*found)

    def refines(self, word: object, base: object) -> bool:
        """Whether word is an element that specializes the element base."""
        return (
            isinstance(word, m.Element)
            and isinstance(base, m.Element)
            and self.descends(word, base)
        )

    def is_header(self, path: str, block: m.Describe) -> bool:
        """Whether block is the description of its file: the file's first."""
        return self.model.files[path].describes[0] is block

    def parents_of(self, path: str, block: m.Describe) -> list[tuple[str, m.Describe]]:
        """The descriptions that block refines, nearest first, with the file of each."""
        found: list[tuple[str, m.Describe]] = []
        while block.base is not None:
            step = self.parent_of(path, block)
            if step is None:
                break
            found.append(step)
            path, block = step
        return found

    def scope_of(self, source: m.SourceFile) -> Scope:
        scope = Scope()
        supplied: dict[str, str] = {}

        def supply(name: str, decl: Decl, origin: str, line: int) -> None:
            held = scope.names.get(name)
            if held is not None and self.refines(held.obj, decl.obj):
                return  # a specialization keeps its element's name
            if held is not None and self.refines(decl.obj, held.obj):
                scope.names[name] = decl
                return
            if name in scope.names and scope.names[name].obj is not decl.obj:
                self.report(
                    line, f"{name} is supplied by both {supplied[name]} and {origin}"
                )
                return
            scope.names[name] = decl
            supplied[name] = origin

        code_origins: dict[str, str] = {}

        def supply_code(name: str, code: m.ModelCode, origin: str, line: int) -> None:
            if name in scope.codes and scope.codes[name] is not code:
                self.report(
                    line,
                    f"code {name} is supplied by both {code_origins[name]} and {origin}",
                )
                return
            scope.codes[name] = code
            code_origins[name] = origin

        own = self.own[source.path]
        for name, decl in own.names.items():
            supply(name, decl, "this file", decl.obj.line)  # type: ignore[attr-defined]
        for name, code in own.codes.items():
            supply_code(name, code, "this file", code.line)
        scope.namespaces.update(own.namespaces)
        for block in source.describes[:1]:
            for path, parent in self.parents_of(source.path, block):
                names = self.own[path]
                if self.is_header(path, parent):
                    opened = names.names
                    for name, code in names.codes.items():
                        supply_code(name, code, parent.name, block.line)
                    scope.namespaces.update(names.namespaces)
                else:
                    # A header opens its own name with its file's; a second description
                    # opens only its terms, so its name is supplied here.
                    opened = names.namespaces[parent.name].names
                    scope.namespaces[parent.name] = names.namespaces[parent.name]
                    supply(
                        parent.name, names.names[parent.name], parent.name, block.line
                    )
                for name, decl in opened.items():
                    supply(name, decl, parent.name, block.line)
        for imp in source.imports:
            other = self.own[imported_path(source, imp)]
            for name, line in imp.names:
                if name in other.namespaces and other.names[name].kind == "block":
                    scope.namespaces[name] = other.namespaces[name]
                elif name in other.names:
                    supply(name, other.names[name], imp.path, line)
                elif name in other.codes:
                    supply_code(name, other.codes[name], imp.path, line)
                else:
                    self.report(line, f"{imp.path} declares no {name}")
        return scope

    def imported_rules(self, source: m.SourceFile) -> None:
        """An imported rule is one rule of the imported file's specification."""
        for imp in source.imports:
            for rule_id, line in imp.rules:
                if not RULE_ID.fullmatch(rule_id):
                    self.report(line, f"invalid rule ID {rule_id!r}")
                    continue
                target = imported_path(source, imp)
                count = sum(r.id == rule_id for _, r in self.prose_rules_of(target))
                if count == 0:
                    self.report(line, f'{imp.path} has no rule "{rule_id}"')
                elif count > 1:
                    self.report(line, f'{imp.path} declares rule "{rule_id}" twice')

    def unused_imports(self, source: m.SourceFile) -> None:
        """An imported name that the file never writes adds nothing, so it is an error.
        `> ` prose and comments do not use a name; an insertion in a quoted text does.
        Importing a description is a use: what it states binds the file."""
        words: set[str] = set()
        for text in source.source_lines:
            if INSTRUCTION.match(text) or re.match(r"\s*from\s+\"", text):
                continue
            kept = strip_comment(text)
            words.update(re.findall(r"\w+", mask_strings(kept)))
            for inserted in re.findall(r"\{([^{}]*)\}", kept):
                words.update(re.findall(r"\w+", inserted))
        for imp in source.imports:
            other = self.model.files[imported_path(source, imp)]
            descriptions = {block.name for block in other.describes}
            for name, line in imp.names:
                if name not in words and name not in descriptions:
                    self.report(line, f"{name} is imported and not used")

    # Files

    def check_file(self, source: m.SourceFile, scope: Scope) -> None:
        self.scope = scope
        self.actors = _actors(self.contract_of(source.path))
        self.unused_imports(source)
        self.imported_rules(source)
        for alias in source.aliases:
            self.alias(alias)
        for code in source.codes:
            for _, t in code.params:
                self.type_ref(t)
                self.no_composite_reference(t)
        for shape in source.shapes:
            self.shape(shape)
        for enum in source.enums:
            self.enum_fields(enum)
        for state in source.states:
            self.type_ref(state.type)
            t, _ = self.unalias(state.type)
            if t is not None and t.name == "list" and t.item is not None:
                written = state.type
                if written.name == "list" and written.item is not None:
                    fix = f"write `set[{written.item.name}]`"
                else:
                    # An alias names the list, and its item may be no name here.
                    fix = f"give it a set type in place of {written.name}"
                self.report(
                    state.line,
                    f"state {state.name} is a list; a state is a set of records: {fix}",
                )
            env = {}
            self.judging = True
            try:
                self.conds(state.invariant, env, events=False, codes=True)
            finally:
                self.judging = False
            self.transition_rule(state)
        for inp in source.inputs:
            self.input(inp)
        parts = (source.shapes, source.inputs, source.states, source.defines)
        local = local_names((*parts, source.events, source.elements))
        # The element under a description or an entry, and the parameters of an entry
        # that holds one, which the element's lines read.
        for block in source.describes:
            local += local_names(block.served)
            for entry in (*block.hosts, *block.actions):
                if entry.served:
                    local += [(name, entry.line) for name, _ in entry.params or ()]
                    local += local_names(entry.served)
        for name, line in local:
            decl = self.lookup(name)
            if decl is not None and decl.kind == "define":
                self.report(
                    line,
                    f"{name} names a top-level `let`; a local name may not reuse it",
                )
        # The program of an event reads these three words before any name of the file,
        # in the event and in each declaration that the event reads. A local name of
        # one there would mean one thing to the check and another to the program. An
        # element reads no state around an event, so its names are free.
        for name, line in local_names((*parts, source.enums, source.events)):
            if name in ("before", "after"):
                self.report(
                    line,
                    f"`{name}` names the state {name} an event; a local name may "
                    "not take it",
                )
            elif name == "actor":
                self.report(
                    line,
                    "`actor` names the actor of an event; a local name may not take it",
                )
        # A call names a built-in first, so no type that a call builds may share its name.
        for kind, decl in [
            *(("entity" if s.is_entity else "struct", s) for s in source.shapes),
            *(("input", i) for i in source.inputs),
            *(("enum", e) for e in source.enums),
        ]:
            if decl.name in BUILTINS:
                self.report(
                    decl.line, f"{kind} {decl.name} takes the name of a built-in"
                )
        for define in source.defines:
            if define.name in RESERVED:
                self.report(
                    define.line, f"let {define.name} takes the name of a built-in"
                )
            env = self.params(define.params)
            self.expr(define.expr, env)
        for event in source.events:
            self.event(event)
        for block in source.describes:
            self.describe(block)
        elements = Elements(self, self.facts, self.written)
        for element in source.elements:
            elements.decl(element)
        served = Elements(self, self.facts, self.served)
        with self.labels.without_texts():
            for block in source.describes:
                served.served(block)

    # Types

    def lookup(self, name: str, file: str = "") -> Decl | None:
        """The declaration a name denotes in a file: by default, the file being checked."""
        scope = self.scopes[file] if file else self.scope
        if "." in name:
            head, rest = name.split(".", 1)
            space = scope.namespaces.get(head)
            if space is not None:
                return space.names.get(rest)
        return scope.names.get(name)

    def type_ref(self, t: m.TypeRef, words: set[str] | None = None) -> None:
        if t.description is not None or t.slot is not None:
            return
        if t.name == "name" and words is not None:
            if t.item is not None:
                self.type_ref(t.item, words)
            return
        for option in t.options:
            self.type_ref(option, words)
        if t.name == "or":
            return
        if t.item is not None:
            self.type_ref(t.item, words)
            return
        if t.name in SCALARS or (
            words is not None and (t.name in SLOT_TYPES or t.name in words)
        ):
            return
        if self.group_of(t.name, t.file) is not None:
            return
        decl = self.lookup(t.name, t.file)
        if decl is None or decl.kind != "type":
            if t.name == "sha":  # a contract's type; a model may still declare one
                self.report(t.line, f"`sha` {m.IN_CONTRACTS}; a model writes `text`")
            else:
                self.report(t.line, f"undeclared type {t.name}")

    def alias(self, alias: m.Alias) -> None:
        self.type_ref(alias.type)
        if alias.type.optional:
            self.report(
                alias.line,
                f"type {alias.name} cannot be optional; write `?` where it is used",
            )
        chain = [alias]
        t = alias.type
        while t.item is None:
            decl = self.lookup(t.name, t.file)
            if decl is None or not isinstance(decl.obj, m.Alias):
                return
            if decl.obj is alias:
                last = chain[-1].name
                through = "" if last == alias.name else f" through {last}"
                self.report(alias.line, f"type {alias.name} refers to itself{through}")
                return
            if any(a is decl.obj for a in chain):
                return  # a cycle this alias leads into; its own aliases report it
            chain.append(decl.obj)
            t = decl.obj.type

    def bound(self, t: m.TypeRef | None, own: int | None = None) -> int | None:
        """The length bound of a text value of type t: its field's own `text(N)`, else
        that of the first alias on the way to its type that writes one."""
        if own is not None:
            return own
        seen: list[m.Alias] = []
        while t is not None and t.item is None:
            decl = self.lookup(t.name, t.file)
            if decl is None or not isinstance(decl.obj, m.Alias):
                return None
            if any(a is decl.obj for a in seen):
                return None  # a cycle, which `alias` reports
            if decl.obj.max_length is not None:
                return decl.obj.max_length
            seen.append(decl.obj)
            t = decl.obj.type
        return None

    def item_bound(self, t: m.TypeRef | None) -> int | None:
        """The length bound of a text item of a list of type t, through aliases."""
        base, _ = self.unalias(t)
        return self.bound(base.item) if base is not None else None

    def unalias(self, t: m.TypeRef | None) -> tuple[m.TypeRef | None, Decl | None]:
        """Follow aliases from t: the first type that is not an alias, with the
        declaration it names; (None, None) for an alias cycle, which `alias` reports."""
        seen: list[m.Alias] = []
        while t is not None:
            decl = self.lookup(t.name, t.file) if t.item is None else None
            if decl is None or not isinstance(decl.obj, m.Alias):
                return t, decl
            if any(a is decl.obj for a in seen):
                return None, None
            seen.append(decl.obj)
            t = decl.obj.type
        return None, None

    def resolve(self, t: m.TypeRef | None) -> object | None:
        """The declaration a type names, through aliases; None for scalars and unknowns."""
        t, decl = self.unalias(t)
        if t is None or t.item is not None:
            return None
        if decl is None or decl.kind != "type":
            return self.group_of(t.name, t.file)
        return decl.obj

    def group_of(
        self, name: str, file: str = ""
    ) -> tuple[m.Shape, m.FieldGroup] | None:
        if "." not in name:
            return None
        owner, group = name.rsplit(".", 1)
        decl = self.lookup(owner, file)
        if decl is None or not isinstance(decl.obj, m.Shape):
            return None
        found = next((g for g in decl.obj.groups if g.name == group), None)
        return (decl.obj, found) if found else None

    def fields_of(self, t: m.TypeRef | None) -> tuple[str, dict[str, m.TypeRef]] | None:
        """The fields a value of type t has, with their types, and the type's name."""
        target = self.resolve(t)
        return self.fields_of_decl(target)

    def fields_of_decl(
        self, target: object | None
    ) -> tuple[str, dict[str, m.TypeRef]] | None:
        match target:
            case m.Shape(name=name, fields=fields, groups=groups):
                found = {f.name: f.type for f in fields}
                file = self.origin[id(target)]
                for g in groups:
                    found.setdefault(
                        g.name, m.TypeRef(f"{name}.{g.name}", g.line, file=file)
                    )
                return name, found
            case (m.Shape() as shape, m.FieldGroup() as group):
                types = {f.name: f.type for f in shape.fields}
                return (
                    f"{shape.name}.{group.name}",
                    {n: types[n] for n, _ in group.members if n in types},
                )
            case m.Input(name=name):
                return name, self.input_fields(target)
        return None

    def input_fields(self, inp: m.Input) -> dict[str, m.TypeRef]:
        if inp.name in self.expanding:
            return {}  # a cycle, which `input` reports
        self.expanding.add(inp.name)
        try:
            source = self.fields_of_decl(self.resolve(self.source_of(inp)))
        finally:
            self.expanding.discard(inp.name)
        if source is None:
            return {}
        fields = source[1]
        if inp.projection is not None:
            listed = {n for n, _ in inp.projection}
            if not inp.excludes:
                # A field group stands for its fields one by one: `Box[size]` is `Box[w, h]`, with the group as a view of them (§4.9).
                declared = (
                    {f.name for f in shape.fields}
                    if (shape := self.shape_of(inp))
                    else set()
                )
                for n in list(listed):
                    t = fields.get(n)
                    group = (
                        self.group_of(t.name, t.file)
                        if t is not None and n not in declared
                        else None
                    )
                    if group is not None:
                        listed.update(member for member, _ in group[1].members)
            if inp.excludes:
                fields = {n: t for n, t in fields.items() if n not in listed}
            else:
                fields = {n: t for n, t in fields.items() if n in listed}
        # A patch may omit any field, and a complete input may omit a field with a default.
        omitted = self.defaulted(inp)
        return {
            n: replace(t, optional=True) if inp.partial or n in omitted else t
            for n, t in fields.items()
        }

    def source_of(self, inp: m.Input) -> m.TypeRef:
        """The type an input projects, as its own file names it."""
        return m.TypeRef(inp.source, inp.line, file=self.origin[id(inp)])

    def projection(self, inp: m.Input) -> tuple[list[m.Input], object | None]:
        """The inputs an input projects through, and the entity, struct, or group at the end."""
        chain: list[m.Input] = []
        target: object | None = inp
        while isinstance(target, m.Input):
            if target in chain:
                return chain, None  # a cycle, which `input` reports
            chain.append(target)
            target = self.resolve(self.source_of(target))
        return chain, target

    def shape_of(self, target: object | None) -> m.Shape | None:
        """The entity or struct whose fields a value of this declaration has."""
        match target:
            case m.Shape():
                return target
            case (m.Shape() as shape, m.FieldGroup()):
                return shape
            case m.Input():
                return self.shape_of(self.projection(target)[1])
        return None

    def defaulted(self, target: object | None) -> set[str]:
        shape = self.shape_of(target)
        if shape is None:
            return set()
        return {f.name for f in shape.fields if f.default is not None}

    # Declarations

    def shape(self, shape: m.Shape) -> None:
        names: dict[str, int] = {}
        for f in shape.fields:
            if f.name in names:
                self.report(f.line, f"{shape.name} declares field {f.name} twice")
            names.setdefault(f.name, f.line)
            self.type_ref(f.type)
            self.no_composite_reference(f.type)
            self.no_optional_collection(
                f.type, f"field {shape.name}.{f.name}", default=True
            )
            if shape.is_entity and self.holds_patch(f.type, set()):
                self.report(
                    f.line,
                    f"field {shape.name}.{f.name} stores a patch: a patch states a "
                    "change, and a stored field holds a value; give the field a struct "
                    "or a complete input",
                )
            if f.identity:
                self.key_field(shape, f)
            if f.default is not None:
                t = self.expr(f.default, {})
                self.literals(f.default, f.type)
                self.assign(
                    f"{shape.name}.{f.name}", f.default, t, f.type, True, f.line, {}
                )
            if f.refinement is not None:
                # A refinement constrains a value that exists.
                self.judging = True
                try:
                    self.condition(f.refinement, {"value": maybe(f.type, False)})
                finally:
                    self.judging = False
            if f.refusal is not None:
                self.code_ref(f.refusal, {})
        self.shape_rules(shape)
        for g in shape.groups:
            if g.name in names:
                self.report(
                    g.line, f"group {g.name} has the name of a field of {shape.name}"
                )

    def enum_fields(self, enum: m.Enum) -> None:
        """The fields of an enum's values are fields of a struct that nothing stores
        apart, so they are no part of a key and nothing refreshes them."""
        if enum.carries:
            # A SQLite snapshot gives a value with fields as the text of a JSON
            # object, and a value without fields as its name.
            for value in enum.values:
                if value.shape is None and value.name.lstrip().startswith("{"):
                    self.report(
                        value.line,
                        f"value {value.name} of {enum.name} begins with {{, as the "
                        "text of a value with fields does; rename it",
                    )
        for value in enum.values:
            if value.shape is None:
                continue
            self.shape(value.shape)
            for f in value.shape.fields:
                for word, used in (
                    ("identity", f.identity),
                    ("live", f.live),
                    ("label", f.label is not None),
                ):
                    if used:
                        self.report(
                            f.line,
                            f"{value.shape.name}.{f.name}: a field of an enum value "
                            f"takes no {word}",
                        )

    def key_field(self, shape: m.Shape, f: m.AppField) -> None:
        """A field of a record's key always has one scalar value, or names one record."""
        if optional(f.type):
            self.report(
                f.line, f"identity field {shape.name}.{f.name} cannot be optional"
            )
        held = self.sort(f.type)
        if (
            isinstance(held, Collection)
            or held == "json"
            or (isinstance(held, m.Shape) and not held.is_entity)
            or (isinstance(held, m.Enum) and held.carries)
        ):
            self.report(
                f.line,
                f"identity field {shape.name}.{f.name} cannot hold {self.show(f.type)}",
            )

    def no_composite_reference(self, t: m.TypeRef | None) -> None:
        """A value names a record by one identity, so it cannot name one whose key has
        several fields."""
        t, _ = self.unalias(t)
        if t is None:
            return
        if t.item is not None:
            self.no_composite_reference(t.item)
            return
        held = self.sort(t)
        if isinstance(held, m.Shape) and len(identities(held)) > 1:
            self.report(
                t.line,
                f"a value cannot refer to {held.name}, whose key has several fields",
            )

    def holds_patch(self, t: m.TypeRef | None, seen: set[int]) -> bool:
        """Whether a stored value of type t is a patch, or a struct or an input that
        holds one in a field, which an application snapshot gives as columns of the
        record. A list or a set is a JSON item, whose form names the fields that a
        patch sets to `absent`, so a patch in one is a value of its own."""
        t, _ = self.unalias(t)
        if t is None or t.item is not None:
            return False
        if t.partial:
            return True
        decl = self.resolve(t)
        if id(decl) in seen:
            return False
        seen.add(id(decl))
        if isinstance(decl, m.Input):
            # An input that projects a patch is a patch (§4.9).
            return any(i.partial for i in self.projection(decl)[0]) or any(
                self.holds_patch(f, seen) for f in self.input_fields(decl).values()
            )
        if isinstance(decl, m.Shape) and not decl.is_entity:
            return any(self.holds_patch(f.type, seen) for f in decl.fields)
        return False

    def states_holding(self, entity: m.Shape, states: list[m.State]) -> list[str]:
        """The names of the states that hold records of an entity."""
        found = []
        for state in states:
            t, _ = self.unalias(state.type)
            if t is not None and t.item is not None and self.resolve(t.item) is entity:
                found.append(state.name)
        return found

    def references_in_force(self, force: InForce) -> None:
        """A value that refers to a record points into the one state that holds its
        entity (§4.4), so exactly one state of the specification holds the entity of
        each field and each host value of one record that the specification holds."""
        states = sorted(force.states.values(), key=lambda s: s.line)
        for shape, path in force.shapes.values():
            for f in shape.fields:
                self.file = path
                where = f"field {shape.name}.{f.name}"
                self.reference_into_one_state(f.type, where, states)
        for kind, given in (("value", force.hosts), ("function", force.functions)):
            for host, path in given.values():
                base, _ = self.unalias(host.type)
                if base is not None and base.item is None:
                    self.file = path
                    where = f"host {kind} {host.name}"
                    self.reference_into_one_state(host.type, where, states)

    def reference_into_one_state(
        self, t: m.TypeRef | None, where: str, states: list[m.State]
    ) -> None:
        """Report t where it refers to a record of an entity that no state, or more
        than one, of states holds."""
        if t is None:
            return
        line = t.line  # an alias resolves to a type of its own file and line
        base, _ = self.unalias(t)
        if base is None:
            return
        if base.item is not None:
            base, _ = self.unalias(base.item)
            if base is None:
                return
        held = self.resolve(base)
        if not isinstance(held, m.Shape) or not held.is_entity:
            return
        holding = self.states_holding(held, states)
        if len(holding) == 1:
            return
        which = (
            f"no state holds {held.name} records"
            if not holding
            else f"the states {holding[0]} and {holding[1]} hold {held.name} records"
        )
        self.report(
            line,
            f"{where} refers to a record of {held.name}, and {which}: a reference "
            "points into one state",
        )

    def may_cycles(self) -> None:
        """`actor may E` reads the constraints of E that read the actor alone (§8.6).
        Where those reach the event that holds the line, through `actor may` of other
        events, the line holds only where it does not."""
        events: dict[str, tuple[str, m.AppEvent]] = {}
        for path, source in self.model.files.items():
            for event in source.events:
                events.setdefault(event.name, (path, event))
        asks: dict[str, set[str]] = {}
        for name, (path, event) in events.items():
            bindings = {b.name: b.expr for b in event.bindings}
            asked = set()
            for c in event.requires:
                read, mays = self.actor_reads(c, bindings, path, frozenset())
                if read <= {"actor"}:
                    asked |= mays
            asks[name] = asked

        def reaches(start: str, goal: str) -> bool:
            """Whether the constraints of start ask `actor may` of goal, directly or
            through other events."""
            seen, todo = set(), list(asks.get(start, ()))
            while todo:
                at = todo.pop()
                if at == goal:
                    return True
                if at not in seen:
                    seen.add(at)
                    todo.extend(asks.get(at, ()))
            return False

        for name, (path, event) in events.items():
            self.file = path
            direct = list(_mays(event))
            for target, line in direct:
                if target in events and reaches(target, name):
                    self.report(line, self.may_cycle(target, name))
            # A top-level `let` that a constraint reads may ask `actor may` too.
            written = {target for target, _ in direct}
            bindings = {b.name: b.expr for b in event.bindings}
            for c in event.requires:
                _, asked = self.actor_reads(c, bindings, path, frozenset())
                for target in sorted(asked - written):
                    if target in events and reaches(target, name):
                        self.report(c.line, self.may_cycle(target, name))

    def may_cycle(self, target: str, name: str) -> str:
        return (
            f"`actor may {target}` reads the constraints of {target}, which ask "
            f"`actor may` of {name}, the event of this line: it would hold only "
            "where it does not"
        )

    def actor_reads(
        self, node: object, bindings: dict, path: str, seen: frozenset[str]
    ) -> tuple[set[str], set[str]]:
        """What a constraint reads, through the event's `let` names and top-level
        `let`s, as `actor` or "other", and the events that it asks `actor may` of. A
        host value or function, a definition with parameters, a state, a parameter,
        and the response are other. The search keeps its own stack, so a long chain
        of `let`s does not deepen the calls."""
        read: set[str] = set()
        mays: set[str] = set()
        expanded: set[str] = set()
        waiting: list[tuple[object, dict, str, frozenset[str]]] = [
            (node, bindings, path, seen)
        ]
        while waiting:
            node, bindings, path, bound = waiting.pop()
            match node:
                case m.May(event=event):
                    read.add("actor")
                    if isinstance(event, m.Path):
                        mays.add(event.names[0])
                    continue
                case m.Path(names=(head, *_)):
                    if head in bound:
                        continue
                    if head in bindings:
                        if head not in expanded:
                            expanded.add(head)
                            waiting.append((bindings[head], bindings, path, bound))
                        continue
                    if head == "actor":
                        read.add("actor")
                        continue
                    decl = self.lookup(head, path)
                    if decl is not None and isinstance(decl.obj, m.Enum):
                        continue
                    if (
                        decl is not None
                        and isinstance(decl.obj, m.AppDefine)
                        and not decl.obj.params
                    ):
                        # A top-level `let` reads what its body reads, in its file.
                        key = f"{decl.file}:{head}"
                        if key not in expanded:
                            expanded.add(key)
                            waiting.append((decl.obj.expr, {}, decl.file, frozenset()))
                        continue
                    read.add("other")
                    continue
                case m.Call(name=name):
                    decl = self.lookup(name, path)
                    if decl is not None and decl.kind in ("host", "define"):
                        read.add("other")
                        continue
            inner = bound | _bound(node)
            if isinstance(node, list | tuple):
                children = list(node)
            elif is_dataclass(node) and not isinstance(node, type):
                children = [getattr(node, f.name) for f in fields(node)]
            else:
                continue
            waiting.extend((child, bindings, path, inner) for child in children)
        return read, mays

    def unique_in_force(self) -> None:
        """A program and a snapshot know a state, a host value, and a host function by
        its name alone, so the states, the host values, and the host functions that the
        entry's specification holds take names of their own. Two of one name in files that no program reads together
        stay apart."""
        # A scenario run reads what the scenarios name too, the widest force.
        force = in_force(self, scenarios=True)
        self.references_in_force(force)
        states: dict[str, tuple[str, int]] = {}
        for state in sorted(force.states.values(), key=lambda s: s.line):
            path = next(
                (p for p, f in self.model.files.items() if state in f.states), ""
            )
            first = states.setdefault(state.name, (path, state.line))
            if first != (path, state.line):
                self.file = path
                self.report(
                    state.line,
                    f"a state named {state.name} is also declared in {first[0]}, "
                    f"line {first[1]}, and the specification holds both: a snapshot "
                    "knows a state by its name; rename one of them",
                )
        hosts: dict[str, tuple[str, int]] = {}
        for host, path in force.hosts.values():
            first = hosts.setdefault(host.name, (path, host.line))
            if first != (path, host.line):
                self.file = path
                self.report(
                    host.line,
                    f"a host value named {host.name} is also declared in {first[0]}, "
                    f"line {first[1]}, and the specification holds both: a snapshot "
                    "knows a host value by its name; rename one of them",
                )
        for host, path in force.functions.values():
            if host.name in hosts:
                self.file = path
                other = hosts[host.name]
                self.report(
                    host.line,
                    f"a host value named {host.name} is declared in {other[0]}, line "
                    f"{other[1]}, and the specification reads both: a snapshot knows "
                    "a host value and a host function by its name; rename one of them",
                )
        functions: dict[str, tuple[str, int]] = {}
        for host, path in sorted(
            force.functions.values(), key=lambda found: (found[1], found[0].line)
        ):
            first = functions.setdefault(host.name, (path, host.line))
            if first != (path, host.line):
                self.file = path
                self.report(
                    host.line,
                    f"a host function named {host.name} is also declared in "
                    f"{first[0]}, line {first[1]}, and the specification reads both: a "
                    "snapshot knows a host function by its name; rename one of them",
                )

    def no_optional_collection(
        self, t: m.TypeRef, where: str, default: bool = False
    ) -> None:
        """A list or a set is never missing, only empty, as in a contract, so a field,
        an event parameter, and a response field do not mark one optional. A field that
        an input may omit takes a default instead."""
        base, _ = self.unalias(t)
        if not t.optional or base is None or base.name not in ("list", "set"):
            return
        kind = base.name
        fix = f"; give it the default `= {'[]' if kind == 'list' else '{}'}`"
        self.report(
            t.line,
            f"{where} cannot be an optional {kind}: a {kind} is never missing, only "
            f"empty{fix if default else ''}",
        )

    def shape_rules(self, shape: m.Shape) -> None:
        """A struct's `requires:` lines read its fields by name; each reads as present
        what the others establish, as an event's requirements do."""
        lines = []
        for c in shape.requires:
            if isinstance(c, m.Require):
                lines.append(c)
            else:
                self.report(
                    c.line, f"a rule of {shape.name} is one condition with a code"
                )
        env: dict = {f.name: f.type for f in shape.fields}
        given, self.given = self.given, frozenset(env)
        try:
            for c in lines:
                others = [o for o in lines if o is not c]
                with self.guarding(self.established(others, env)):
                    self.condition(c.expr, env)
                self.code_ref(c.code, {})
        finally:
            self.given = given
        # A rule's code takes no argument that reads the struct, so only its condition
        # waits for a value.
        self.circles(lines, env, arguments=False)

    def input(self, inp: m.Input) -> None:
        source = self.resolve(self.source_of(inp))
        chain = source
        seen = {inp.name}
        while isinstance(chain, m.Input):
            if chain.name in seen:
                self.report(
                    inp.line, f"input {inp.name} projects itself through {chain.name}"
                )
                return
            seen.add(chain.name)
            chain = self.resolve(self.source_of(chain))
        found = self.fields_of_decl(source)
        if found is None:
            self.report(inp.line, f"input {inp.name} projects undeclared {inp.source}")
            return
        if inp.projection is not None:
            for name, line in inp.projection:
                if name not in found[1]:
                    self.report(line, f"{found[0]} has no field {name}")
        fields = self.input_fields(inp)
        self.coded_refinements(inp, fields)
        for names, requires in inp.refinements:
            for name, line in names:
                if name not in fields:
                    self.report(line, f"input {inp.name} has no field {name}")
            value = fields.get(names[0][0]) if names else None
            for r in requires:
                self.condition(r.expr, {"value": maybe(value, False)})
                self.code_ref(r.code, {})

    def coded_refinements(self, inp: m.Input, fields: dict[str, m.TypeRef]) -> None:
        """An attempt that breaks the refinement of a field that an input sets is
        refused with the refinement's code, so such a refinement names one; only a
        computed field that no input sets refines its type without one (§4.6)."""
        _, target = self.projection(inp)
        shape = self.shape_of(target)
        if shape is None:
            return
        file = self.origin.get(id(shape), self.file)
        for f in shape.fields:
            if f.name in fields and f.refinement is not None and f.refusal is None:
                saved, self.file = self.file, file
                try:
                    self.report(
                        f.line,
                        f"{shape.name}.{f.name} refines its type without a code, and "
                        f"input {inp.name} sets it: add `else CODE` to the refinement",
                    )
                finally:
                    self.file = saved

    def params(
        self, params: tuple[tuple[str, m.TypeRef], ...]
    ) -> dict[str, m.TypeRef | None]:
        env: dict[str, m.TypeRef | None] = {}
        for name, t in params:
            self.type_ref(t)
            env[name] = t
        return env

    def contract_clauses(self, contract: m.AppContract) -> None:
        """A contract states its actors, its default deny, and its events, and each
        event it lists is one that its file can read, listed once."""
        if not contract.actors:
            self.report(contract.line, f"contract {contract.name} declares no actors")
        if contract.default_deny is None:
            self.report(contract.line, f"contract {contract.name} has no default deny")
        else:
            code, line = contract.default_deny.code, contract.default_deny.line
            self.code(code, line)
            if code in self.scope.codes and self.scope.codes[code].params:
                self.report(
                    line,
                    f"{code} takes arguments, but the contract reports it here with none",
                )
        # A built model leaves out the planned events of a contract, which may be all.
        if not contract.events and not self.model.built:
            self.report(contract.line, f"contract {contract.name} lists no events")
        for name, line in contract.events:
            decl = self.lookup(name)
            if decl is None or decl.kind != "event":
                self.report(line, f"{name} is not an event")
                continue
            held = self.governing.get(id(decl.obj))
            if held is contract:
                self.report(line, f"contract {contract.name} lists {name} twice")
            elif held is not None:
                self.report(line, f"{name} is already in contract {held.name}")
            self.governing[id(decl.obj)] = contract

    def event(self, event: m.AppEvent) -> None:
        """An event reads the actors of its contract, wherever that contract stands."""
        file_actors = self.actors
        contract = self.governing.get(id(event))
        if contract is not None:
            self.actors = _actors(contract)
        self.citation(event)
        self.broken_sections(event)
        self.argument_refinements(event)
        self.in_event = self.judging = True
        given, self.given = self.given, frozenset(name for name, _ in event.params)
        try:
            self.event_lines(event, contract)
        finally:
            self.in_event = self.judging = False
            self.given = given
            self.response_names = frozenset()
        self.codes_in_chain(event, contract)
        self.actors = file_actors
        self.event_facts(event)

    def argument_refinements(self, event: m.AppEvent) -> None:
        """An attempt whose argument breaks a refinement is refused with the refinement's code, so a refinement of a field of a struct, an input, a field group, or a value of an enum that an argument is or holds names one (§4.6). A field that an input argument sets itself is the input's own check."""
        home = self.origin[id(event)]
        for param, t in event.params:
            own = isinstance(self.resolve(t), m.Input)
            for code, file, inner, line in self.held_rules(t, home):
                if code is not None or (own and inner is not None):
                    continue
                saved, self.file = self.file, file
                try:
                    self.report(
                        line,
                        f"this field refines its type without a code, and the argument "
                        f"{param} of event {event.name} holds it: add `else CODE` to "
                        "the refinement, with a code that this file declares or imports "
                        f"and that the chain of event {event.name} declares",
                    )
                finally:
                    self.file = saved

    def event_facts(self, event: m.AppEvent) -> None:
        """The standard facts of an event, which the rules of descriptions read (§9.3):
        its actor, the actions that its `effects:` names, under any condition, and the
        states that its defining lines state."""
        actions: set[str] = set()

        def named(effects: tuple[m.Effect | m.EffectAll, ...]) -> None:
            for effect in effects:
                if isinstance(effect, m.EffectAll):
                    named(effect.effects)
                elif isinstance(effect.call, m.Call):
                    decl = self.lookup(effect.call.name)
                    if decl is not None and decl.kind == "action":
                        actions.add(self.term_key(decl))

        named(event.effects)
        declared = {
            id(state): Decl("state", state, path)
            for path, source in self.model.files.items()
            for state in source.states
        }
        states = {self.term_key(declared[i]) for i in self.defined(event.ensures)}
        key = self.term_key(Decl("event", event, self.file))
        self.facts.add_event(key, (self.file, event.line), event.actor, actions, states)

    def term_key(self, decl: Decl) -> str:
        """An event, an action, or a state in the standard facts: its name qualified by
        the first description of its file, numbered when another declaration took that
        key first."""
        describes = self.model.files[decl.file].describes
        name: str = decl.obj.name  # type: ignore[attr-defined]
        qualified = f"{describes[0].name}.{name}" if describes else name
        return _numbered(self.term_keys, decl.obj, qualified)

    def broken_sections(self, event: m.AppEvent) -> None:
        """`breaks STATE.NAME` names a section `transition NAME:` of a state that the
        event's file reads (§4.11)."""
        named: set[tuple[int, str]] = set()
        for b in event.breaks:
            decl = self.lookup(b.state)
            if decl is None or decl.kind != "state":
                self.report(
                    b.line,
                    f"`{b.state}` is no state: `breaks` names a section of a state, "
                    "as STATE.NAME",
                )
                continue
            state: m.State = decl.obj  # type: ignore[assignment]
            if all(section.name != b.name for section in state.transitions):
                self.report(
                    b.line,
                    f"{state.name} has no section `transition {b.name}:`; an event "
                    "breaks the lines of a section with a name alone",
                )
            elif (id(state), b.name) in named:
                self.report(
                    b.line, f"{event.name} names {b.state}.{b.name} twice in `breaks`"
                )
            named.add((id(state), b.name))

    def citation(self, event: m.AppEvent) -> None:
        """A citation names a rule of the specification of the event's file."""
        if event.label is None or event.label_line is None:
            return
        if not RULE_ID.fullmatch(event.label):
            self.report(event.label_line, f"invalid rule ID {event.label!r}")
            return
        cited = [r for _, r in self.prose_rules_of(self.file) if r.id == event.label]
        if not cited:
            self.report(
                event.label_line,
                f'{event.name} cites rule "{event.label}", which is no rule of the '
                "specification of this file",
            )
        elif len(cited) > 1:
            self.report(
                event.label_line,
                f'{event.name} cites rule "{event.label}", which the specification '
                "of this file declares twice",
            )

    def codes_in_chain(self, event: m.AppEvent, contract: m.AppContract | None) -> None:
        """An event reports the codes of its chain or of its contract's, whose order
        decides its outcome."""
        files = self.chain_files(self.file)
        for path, source in self.model.files.items():
            if contract is not None and source.contract is contract:
                files = [*files, *self.chain_files(path)]
        allowed = {c.name for f in files for c in self.model.files[f].codes}
        declared = {
            c.name for source in self.model.files.values() for c in source.codes
        }
        for code in self.reports(event):
            if code in declared and code not in allowed:
                self.report(
                    event.line,
                    f"{event.name} can report {code}, which is outside its chain",
                )

    def event_lines(self, event: m.AppEvent, contract: m.AppContract | None) -> None:
        if contract is not None and event.actor not in self.actors:
            self.report(
                event.line,
                f"actor {event.actor} of {event.name} is not declared in its contract",
            )
        env: dict = self.params(event.params)
        for name, t in event.params:
            self.no_composite_reference(t)
            self.no_optional_collection(t, f"parameter {name} of {event.name}")
        env["actor"] = None
        self.response_fields(event)
        self.response_names = frozenset(r.name for r in event.returns)
        # A binding may read what the host chooses, as a requirement may not.
        chosen = [r for r in event.returns if r.value is None]
        env |= {r.name: r.type for r in chosen}
        for b in event.bindings:
            if b.name in env:
                self.report(
                    b.line, f"binding {b.name} shadows a parameter or another binding"
                )
            env[b.name] = None
        for b in event.bindings:
            env[b.name] = Bound(b.expr if key(b.expr) else None, value=b.expr)
        bindings = [b for b, _ in self.binding_order(event.bindings, "binding")]
        saved = self.quiet, self.bare
        self.quiet = self.bare = True
        try:
            for b in bindings:
                bare = self.expr(b.expr, env, events=True)
                env[b.name] = replace(env[b.name], bare=bare)
        finally:
            self.quiet, self.bare = saved
        self.touched = touched(event.ensures)
        # An unconditional requirement refuses the attempt when what it establishes is
        # missing, so the rest of the event reads it as present.
        with self.guarding(self.established(event.requires, env)):
            for b in bindings:
                t = self.expr(b.expr, env, events=True)
                never = self.there(b.expr, env, True)
                env[b.name] = replace(env[b.name], type=t, never=never)
            after = {**env}
            for r in event.returns:
                if r.value is not None:
                    t = self.expr(r.value, env, events=True)
                    self.literals(r.value, r.type)
                    where = f"response field {r.name}"
                    self.assign(where, r.value, t, r.type, False, r.line, env, True)
                    if not r.repeats:
                        after[r.name] = Bound(
                            r.value if key(r.value) else None, r.type, r.type, r.value
                        )
            self.conds(event.ensures, after, events=True, codes=False)
            self.unstated_reads(event)
            for effect in event.effects:
                self.effect(effect, after)
        params = dict(event.params)
        # A refinement reads `value`, which is no parameter, whatever one is named.
        given, self.given = self.given, frozenset()
        self.refining = True
        try:
            for name, r in event.refinements:
                # As a field's refinement does, it reads the value that exists.
                value = {"value": maybe(params[name], False)}
                self.condition(r.expr, value, events=True)
                self.code_ref(r.code, {})
        finally:
            self.refining = False
            self.given = given
        # The response exists only after admission.
        self.responded = {r.name for r in event.returns}
        self.chosen_through = self.through_chosen(event, chosen)
        try:
            for r in chosen:
                env.pop(r.name, None)
            self.constraints(event.requires, env)
        finally:
            self.responded = set()
            self.chosen_through = {}

    def binding_order(
        self, bindings: Sequence[m.Binding], what: str
    ) -> list[tuple[m.Binding, list[str]]]:
        """The bindings of an event or of an element, each after the bindings that it
        reads: a binding reads another wherever their lines stand (§2.6), and its type
        follows from theirs. The order keeps the order of the lines wherever no
        binding reads a lower one. Each cycle is reported once, at its first binding,
        which a problem names with `what`. A binding on a cycle stands where the order
        reaches it, and has no known type. Each binding comes with the names of the
        bindings that it reads and that the order puts after it, which only a binding
        on a cycle has."""
        names = {b.name for b in bindings}
        reads_of = {
            b.name: [
                head
                for read in reads(b.expr)
                if isinstance(read, m.Path) and (head := read.names[0]) in names
            ]
            for b in bindings
        }
        seen: set[str] = set()
        for b in bindings:
            cycle = way_back(b.name, reads_of)
            if cycle is None or seen.intersection(cycle):
                continue
            seen.update(cycle)
            through = cycle[:-1]
            said = f" through {', '.join(through)}" if through else ""
            self.report(b.line, f"{what} {b.name} depends on itself{said}")
        ordered: list[tuple[m.Binding, list[str]]] = []
        placed: set[str] = set()
        pending = list(bindings)
        while pending:
            # The first binding that reads no binding still to come. Only a cycle
            # leaves none: its first binding goes next.
            ready = (b for b in pending if placed.issuperset(reads_of[b.name]))
            at = next(ready, pending[0])
            ordered.append((at, [n for n in reads_of[at.name] if n not in placed]))
            placed.add(at.name)
            pending = [b for b in pending if b is not at]
        return ordered

    def through_chosen(
        self, event: m.AppEvent, chosen: list[m.Returned]
    ) -> dict[str, tuple[object, str]]:
        """Each binding of an event whose expression reads a field that the host
        chooses, itself or through other bindings, with its expression and the name
        of the first such field."""
        fields = {r.name for r in chosen}
        found: dict[str, tuple[object, str]] = {}
        changed = True
        while changed:
            changed = False
            for b in event.bindings:
                if b.name in found:
                    continue
                for read in reads(b.expr):
                    head = read.names[0] if isinstance(read, m.Path) else None
                    if head in fields:
                        found[b.name] = (b.expr, head)
                    elif head in found:
                        found[b.name] = (b.expr, found[head][1])
                    else:
                        continue
                    changed = True
                    break
        return found

    def response_fields(self, event: m.AppEvent) -> None:
        """Each field of a response has a type and a name of its own, except a field
        that repeats the parameter of its name."""
        params = {n for n, _ in event.params}
        taken = {b.name for b in event.bindings} | {"actor"}
        for r in event.returns:
            self.type_ref(r.type)
            # A response field holds a record, or a set of records, whole (§4.12).
            base, _ = self.unalias(r.type)
            if base is not None and base.name == "list":
                self.no_composite_reference(r.type)
            self.no_optional_collection(r.type, f"response field {r.name}")
            if r.name in taken or (r.name in params and not r.repeats):
                self.report(
                    r.line,
                    f"response field {r.name} shadows a parameter, a binding, or another field",
                )
            taken.add(r.name)
            # A requirement reads the declaration; the rest of the event would read
            # the field.
            decl = self.lookup(r.name)
            if decl is not None and decl.kind in ("host", "state"):
                self.report(
                    r.line, f"response field {r.name} takes the name of a {decl.kind}"
                )

    def established(self, scope, env: dict) -> set[str]:
        """The keys that the unconditional requirements of a scope establish."""
        lines = [c.expr for c in scope if isinstance(c, m.Require)]
        return set().union(*(self.guards(e, env) for e in lines))

    def constraints(self, scope, env: dict) -> None:
        """Each requirement reads as present what the others of its scope establish."""
        for c in scope:
            with self.guarding(self.established([o for o in scope if o is not c], env)):
                self.constraint(c, env)
        self.circles(scope, env, events=True)

    def circles(
        self, scope, env: dict, events: bool = False, arguments: bool = True
    ) -> None:
        """Report the unconditional requirements of a scope that wait for one another
        (§5.3). A line waits for another when it reads as present a value that may be
        missing and that the other establishes: it reports nothing while the value is
        missing, and the other line then fails and reports. In a circle of such
        lines, each waits and none reports, so an attempt would pass that meets none
        of them. A line waits for no line of its scope for a value that the scope
        around establishes: an enclosing `when` holds only where the value is present,
        and a line of an enclosing scope reports while it is missing."""
        lines = [c for c in scope if isinstance(c, m.Require)]
        guards = [self.guards(c.expr, env) for c in lines]
        around = self.guarded

        def names_state(name: str) -> bool:
            decl = None if name in env else self.lookup(name)
            return decl is not None and decl.kind == "state"

        waits: list[set[int]] = []
        for i, c in enumerate(lines):
            others = set().union(*(g for j, g in enumerate(guards) if j != i))
            # As the lowering reads them: a condition does not wait for what it
            # establishes itself, and the arguments of its code wait as it does.
            read = [(c.expr, others - guards[i])]
            if arguments:
                read += [(arg, others) for arg in c.code.args]
            keys = {
                key(part)
                for e, outer in read
                for part in outer_parts(e, outer - around, env, names_state)
                if not self.never_missing(part, env, events)
            }
            waits.append({j for j, g in enumerate(guards) if j != i and keys & g})
        reached = [set(w) for w in waits]
        for _ in lines:
            reached = [r.union(*(reached[j] for j in r)) for r in reached]
        told: set[int] = set()
        for i, c in enumerate(lines):
            if i in told or i not in reached[i]:
                continue
            circle = sorted(j for j in reached[i] if i in reached[j])
            told.update(circle)
            at = [str(lines[j].line) for j in circle[1:]]
            others = (
                f"the requirement at line {at[0]}"
                if len(at) == 1
                else f"the requirements at lines {', '.join(at[:-1])} and {at[-1]}"
            )
            self.report(
                c.line,
                f"this requirement and {others} wait for one another: each reads as "
                "present a value that another of them establishes, so none reports "
                "while the values are missing. State what establishes a value in a "
                "line of its own, such as `exists X  else CODE`",
            )

    def constraint(self, c: m.Constraint, env: dict) -> None:
        match c:
            case m.Require(expr=expr, code=code):
                self.condition(expr, env, events=True)
                self.code_ref(code, env)
            case m.RequireAll(
                var=var,
                collection=collection,
                where=where,
                predicates=predicates,
                code=code,
            ):
                t = self.expr(collection, env, events=True)
                self.need(collection, t, env, events=True)
                self.ranges(t, c.line)
                item = self.item_type(t)
                inner = {**env, var: item}
                with self.ranging(var, item, collection, env, True):
                    self.condition(where, inner, events=True)
                    with self.guarding(self.guards(where, inner)):
                        for p in predicates:
                            self.condition(p, inner, events=True)
                self.code_ref(code, env)
            case m.RequireWhen(condition=condition, constraints=constraints):
                self.condition(condition, env, events=True)
                with self.guarding(self.guards(condition, env)):
                    self.constraints(constraints, env)

    def state_read(self, names: tuple[str, ...]) -> tuple[str, int]:
        """The state that a read `before.X...` or `after.X...` names, and the position
        of the first name after it. A state that the file reads qualified, as
        Data.items, is written before.Data.items, whatever else the description's name
        declares."""
        state, start = names[1], 2
        if len(names) > 2 and state in self.scope.namespaces:
            plain = self.lookup(state)
            qualified = self.lookup(f"{state}.{names[2]}")
            if (plain is None or plain.kind != "state") and (
                qualified is not None and qualified.kind == "state"
            ):
                state, start = f"{state}.{names[2]}", 3
        return state, start

    def after_state(self, e: object) -> str | None:
        """s when e is the state after the event, `after.s`, or one of its records,
        `after.s[k]`; None for any other expression."""
        base = e.base if isinstance(e, m.Index) else e
        match base:
            case m.Path(names=("after", _, *_) as names):
                state, start = self.state_read(names)
                if start == len(names):
                    return state
        return None

    def state_identity(self, state: str) -> int | None:
        """The declaration of a state, so that `after.items` and `after.Data.items`
        name one state when both resolve to it; None for a name that is no state."""
        decl = self.lookup(state)
        return id(decl.obj) if decl is not None and decl.kind == "state" else None

    def defined(self, conds) -> set[int]:
        """The states that the defining lines of postconditions state (§6), whole, by
        one record, or by the removal of one, read as the lowering reads them: a line
        with the state after the event on both sides states nothing, and
        `after.s == if C then A else B` states s where a branch does."""
        after_state = self.after_state

        def whole(value: object) -> bool:
            match value:
                case m.If(then=then, otherwise=otherwise):
                    return whole(then) or whole(otherwise)
            return after_state(value) is None

        found: set[int] = set()
        for c in conds:
            state = None
            match c:
                case m.Cond(expr=m.Compare(op="==", left=a, right=b)):
                    if after_state(a) is None:
                        a, b = b, a
                    if after_state(a) is not None and (
                        after_state(b) is None if isinstance(a, m.Index) else whole(b)
                    ):
                        state = after_state(a)
                case m.Cond(expr=m.Missing(path=m.Index() as record)):
                    state = after_state(record)
                case m.CondWhen(conds=inner) | m.CondAll(conds=inner):
                    found |= self.defined(inner)
            identity = None if state is None else self.state_identity(state)
            if identity is not None:
                found.add(identity)
        return found

    def after_reads(
        self,
        e: object,
        bound: frozenset[str],
        values: dict[str, object],
        seen: frozenset[str] = frozenset(),
    ) -> Iterator[str]:
        """The states that e reads after the event, each `s` of `after.s`. A name that
        e binds, as `all`, `some`, a filter, or `sum` does, is not a binding of the
        event, and a binding or a computed field of the response reads what its value
        reads. No such name is `after` (`check_file`)."""
        match e:
            case m.Path(names=(head, *_)) if head in bound:
                return
            case m.Path(names=("after", _, *_) as names):
                yield self.state_read(names)[0]
                return
            case m.Path(names=(head, *_)) if head in values and head not in seen:
                yield from self.after_reads(
                    values[head], frozenset(), values, seen | {head}
                )
                return
            case (
                m.SetFilter(var=var, collection=around, where=inner)
                | m.Quant(var=var, collection=around, where=inner)
                | m.Sum(expr=inner, var=var, collection=around)
            ):
                yield from self.after_reads(around, bound, values, seen)
                yield from self.after_reads(inner, bound | {var}, values, seen)
                return
            case tuple():
                for item in e:
                    yield from self.after_reads(item, bound, values, seen)
            case _ if is_dataclass(e) and not isinstance(e, type):
                for each in fields(e):
                    yield from self.after_reads(
                        getattr(e, each.name), bound, values, seen
                    )

    def unstated_reads(self, event: m.AppEvent) -> None:
        """A postcondition that reads `after.s`, where no defining line of the event
        states s, reads the state before the event: the frame keeps s unchanged
        (§6). It holds only where the state before already meets it."""
        states = self.defined(event.ensures)
        values: dict[str, object] = {b.name: b.expr for b in event.bindings}
        values |= {r.name: r.value for r in event.returns if r.value is not None}

        def lines(
            conds, bound: frozenset[str]
        ) -> Iterator[tuple[int, object, frozenset[str]]]:
            for c in conds:
                match c:
                    case m.Cond(expr=expr, line=line):
                        yield line, expr, bound
                    case m.CondAll(
                        var=var,
                        collection=collection,
                        where=where,
                        conds=inner,
                        line=line,
                    ):
                        yield line, collection, bound
                        yield line, where, bound | {var}
                        yield from lines(inner, bound | {var})
                    case m.CondWhen(condition=condition, conds=inner, line=line):
                        yield line, condition, bound
                        yield from lines(inner, bound)

        reported: set[tuple[int, int]] = set()
        for line, part, bound in lines(event.ensures, frozenset()):
            for state in self.after_reads(part, bound, values):
                identity = self.state_identity(state)
                if (
                    identity is None
                    or identity in states
                    or (line, identity) in reported
                ):
                    continue
                reported.add((line, identity))
                self.report(
                    line,
                    f"this line reads `after.{state}`, and no defining line of "
                    f"{event.name} states {state}, so the frame keeps it unchanged: "
                    f"state the change with a defining line, or read `before.{state}`",
                )

    def transition_rule(self, state: m.State) -> None:
        """The lines of `transition:` (§4.8) read the state before and the state after
        an event, and nothing of the event: they bind every event. No line states a
        record, and an event may remove any record, so `after.s[k]` is present
        nowhere because `before.s[k]` is."""
        names: set[str | None] = set()
        for section in state.transitions:
            if section.name in names and section.name is None:
                self.report(
                    section.line,
                    f"{state.name} has a `transition:` without a name already: write "
                    "the lines under it, or give this section a name",
                )
            elif section.name in names:
                self.report(
                    section.line,
                    f"{state.name} has a section `transition {section.name}:` already",
                )
            names.add(section.name)
        saved = self.in_event, self.touched, self.given
        self.in_event = self.ruling = self.judging = True
        self.touched = _EVERY
        self.given = frozenset()
        try:
            self.conds(state.kept(), {}, events=True, codes=False)
        finally:
            self.in_event, self.touched, self.given = saved
            self.ruling = self.judging = False

    def no_attempt_in_event(self, line: int, word: str) -> None:
        """`E(...) admitted` and `E(...) contributes CODE` judge an attempt against the
        current state, which an interface shows (§8.6); an event names no such state."""
        if self.judging and not self.ruling:
            self.report(
                line,
                f"`{word}` judges an attempt for an interface; a line of an event or "
                "a state does not use it",
            )

    def no_attempt(self, line: int) -> None:
        """A line of `transition:` reads nothing of an event (§4.8), so it judges no
        attempt, which the actor of the event makes."""
        if self.ruling:
            self.report(
                line,
                "a line of `transition:` judges no attempt: it reads no actor",
            )

    def conds(self, conds, env: dict, events: bool, codes: bool) -> None:
        """Check lines of conditions: an invariant's, which name codes, or an event's
        postconditions or the lines of `transition:`, which do not."""
        for c in conds:
            match c:
                case m.Cond(expr=expr, code=code, line=line):
                    # A postcondition `after.s[k] == X` states the record at k: it
                    # adds the record or replaces it (§6), so it does not read it.
                    # A line of `transition:` states nothing.
                    saved = self.stated
                    stating = not codes and not self.ruling
                    self.stated = stated_record(expr) if stating else None
                    try:
                        self.condition(expr, env, events)
                    finally:
                        self.stated = saved
                    self.cond_code(code, line, env, codes)
                case m.CondAll(
                    var=var,
                    collection=collection,
                    where=where,
                    conds=inner,
                    code=code,
                    line=line,
                ):
                    t = self.expr(collection, env, events)
                    self.need(collection, t, env, events)
                    self.ranges(t, line)
                    item = self.item_type(t)
                    scoped = {**env, var: item}
                    with self.ranging(var, item, collection, env, events):
                        self.condition(where, scoped, events)
                        with self.guarding(self.guards(where, scoped)):
                            self.conds(inner, scoped, events, codes)
                    self.cond_code(code, line, env, codes)
                case m.CondWhen(condition=condition, conds=inner):
                    self.condition(condition, env, events)
                    with self.guarding(self.guards(condition, env)):
                        self.conds(inner, env, events, codes)

    def cond_code(
        self, code: m.CodeRef | None, line: int, env: dict, codes: bool
    ) -> None:
        if code is None:
            return
        if not codes:
            what = "a line of `transition:`" if self.ruling else "a postcondition"
            self.report(
                line,
                f"{what} names no code; a violation is an implementation mismatch",
            )
            return
        self.code_ref(code, env)

    def effect(self, effect: m.Effect | m.EffectAll, env: dict) -> None:
        if isinstance(effect, m.EffectAll):
            t = self.expr(effect.collection, env, events=True)
            self.need(effect.collection, t, env, events=True)
            self.ranges(t, effect.line)
            item = self.item_type(t)
            scoped = {**env, effect.var: item}
            with self.ranging(effect.var, item, effect.collection, env, True):
                self.condition(effect.where, scoped, events=True)
                with self.guarding(self.guards(effect.where, scoped)):
                    for inner in effect.effects:
                        self.effect(inner, scoped)
            return
        call = effect.call
        if not isinstance(call, m.Call):
            self.report(effect.line, "an effect is a call of a described action")
            return
        # The condition that limits an effect guards its arguments.
        with self.guarding(self.guards(effect.when, env)):
            decl = self.lookup(call.name)
            action = decl.obj if decl is not None and decl.kind == "action" else None
            params = action.params if action is not None else ()  # type: ignore[attr-defined]
            types, named = self.argument_types(call, params, env, events=True)
            if action is None:
                self.report(effect.line, f"{call.name} is not a described action")
            else:
                self.arguments(call, params, types, named, env, events=True)
        self.condition(effect.when, env, events=True)

    def describe(self, block: m.Describe) -> None:
        if not block.name[0].isupper():
            self.report(
                block.line,
                f"a description's name starts with a capital letter, unlike {block.name}",
            )
        for rule in block.prose_rules:
            if not RULE_ID.fullmatch(rule.id):
                self.report(rule.line, f"invalid rule ID {rule.id!r}")
        every = self.words.get(id(block), block)
        kinds = {e.name for e in every.elements}
        words = kinds | {a.name for a in every.actions}
        # A line of local names starts with `let`, so no described word may be one.
        named = [*block.elements, *block.actions, *block.hosts]
        named += [s for e in block.elements for s in e.slots]
        for word in named:
            if word.name == "let":
                self.report(
                    word.line,
                    "`let` is a core keyword; a described name cannot take it",
                )
        # A call names a built-in before a described term, so none may share its name.
        for word, kind in [
            *((a, "action") for a in block.actions),
            *((h, "host value") for h in block.hosts),
        ]:
            if word.name in BUILTINS:
                self.report(
                    word.line, f"{kind} {word.name} takes the name of a built-in"
                )
        for element in block.elements:
            if element.name in LINE_WORDS:
                self.report(
                    element.line,
                    f"`{element.name}` starts a line of a description; an element "
                    "cannot take it",
                )
        for element in block.elements:
            if element.name in SLOT_TYPES:
                self.report(
                    element.line,
                    f"element {element.name} has the name of a core slot type",
                )
            for slot in element.slots:
                if slot.name in EXPRESSION_WORDS and not slot.exposed:
                    self.report(
                        slot.line,
                        f"slot {slot.name} takes a word that starts an expression",
                    )
            subjects = [s for s in element.slots if s.subject]
            for extra in subjects[1:]:
                self.report(
                    extra.line, f"element {element.name} marks a second subject"
                )
            seen: set[str] = set()
            for slot in element.slots:
                if slot.name in seen:
                    self.report(
                        slot.line, f"element {element.name} declares {slot.name} twice"
                    )
                seen.add(slot.name)
                self.type_ref(slot.type, words)
                self.partial(slot.type)
                self.item_slot(element, slot)
                if slot.reference and not _holds_elements(slot.type, kinds):
                    self.report(
                        slot.line,
                        f"slot {slot.name} holds no element; only a slot that "
                        "names an element is a reference",
                    )
                if slot.variant and not _written_bool(slot.type):
                    self.report(
                        slot.line,
                        f"slot {slot.name} is marked `variant`; only a slot whose "
                        "type is written `bool` takes the mark",
                    )
        for action in block.actions:
            for _, t in action.params:
                self.type_ref(t, words)
                self.no_composite_reference(t)
        for host in block.hosts:
            for _, t in host.params or ():
                self.type_ref(t, words)
                self.no_composite_reference(t)
            self.type_ref(host.type)
            # A set of records holds them whole; a record alone is a reference (§4.13).
            base, _ = self.unalias(host.type)
            if base is None or base.name != "set":
                self.no_composite_reference(host.type)
        self.rule_codes(block)
        for element in block.elements:
            self.rules.element(block, element, every)
        self.rules.description(block, every)
        clauses: set[tuple[str, str | None]] = set()
        for reaction in block.reactions:
            key = (reaction.outcome, reaction.code)
            if key in clauses:
                clause = " ".join(k for k in ("on", *key) if k)
                self.report(reaction.line, f"{block.name} declares `{clause}` twice")
            clauses.add(key)
            self.reaction(reaction, every)

    def rule_codes(self, block: m.Describe) -> None:
        """A description declares each of its codes once."""
        seen: dict[str, int] = {}
        for code in block.codes:
            if code.name in seen:
                self.report(
                    code.line,
                    f"{block.name} declares code {code.name} twice; first on line "
                    f"{seen[code.name]}",
                )
            seen.setdefault(code.name, code.line)

    def item_slot(self, element: m.Element, slot: m.Slot) -> None:
        """`item of SLOT` names a slot of the same element that holds a collection."""
        t = slot.type.item if slot.type.name == "name" else slot.type
        if t is None or t.slot is None:
            return
        held = next((s for s in element.slots if s.name == t.slot), None)
        if held is None or held.exposed:
            self.report(t.line, f"element {element.name} has no slot {t.slot}")
        elif held.type.name not in ("collection", "list", "set"):
            self.report(t.line, f"slot {t.slot} of {element.name} holds no collection")

    def partial(self, t: m.TypeRef) -> None:
        if (
            t.partial
            and t.name != "input"
            and not isinstance(self.resolve(t), (m.Shape, m.Input))
        ):
            self.report(t.line, f"partial {t.name}: a patch needs a record or an input")

    def reaction(self, reaction: m.Reaction, block: m.Describe) -> None:
        """A default clause runs actions of its block; inside `on refused`, `refusal`
        and the names that bind the code's arguments are in scope."""
        if reaction.code is not None:
            self.code(reaction.code, reaction.line)
        env = self.outcome_names(
            reaction.outcome, reaction.code, reaction.names, reaction.line
        )
        actions = {a.name: a for a in block.actions}
        for call in reaction.actions:
            action = actions.get(call.name)
            problem = unpassable(action) if action is not None else None
            if problem is not None:
                self.report(call.line, problem)
                continue
            params = action.params if action is not None else ()
            types, named = self.argument_types(call, params, env, events=False)
            if action is None:
                self.report(call.line, f"{call.name} is not an action of {block.name}")
            else:
                self.arguments(call, params, types, named, env, events=False)
        Elements(self, None, self.written).default(reaction, env)

    def outcome_names(self, outcome: str, code: str | None, names, line: int) -> dict:
        """The names a clause on an outcome reads: inside `on refused`, `refusal` and
        the names that bind the code's arguments, one for each of its parameters and of
        the type it declares."""
        if outcome != "refused":
            return {}
        declared = self.scope.codes.get(code) if code is not None else None
        typed: dict[str, m.TypeRef | None] = dict.fromkeys(names)
        if declared is not None and names:
            params = declared.params
            if len(params) != len(names):
                noun = "parameter" if len(params) == 1 else "parameters"
                self.report(
                    line,
                    f"{code} has {len(params)} {noun}; `on refused` binds {len(names)}",
                )
            else:
                typed = {name: t for name, (_, t) in zip(names, params, strict=True)}
        return {"refusal": m.TypeRef("refusal", line, file=CORE), **typed}

    # Codes

    def code(self, name: str, line: int) -> None:
        if name not in self.scope.codes:
            self.report(line, f"undeclared code {name}")

    def code_ref(self, code: m.CodeRef, env: dict) -> None:
        """A reference to a code supplies its parameters as a call does."""
        self.code(code.name, code.line)
        declared = self.scope.codes.get(code.name)
        if declared is None:
            for arg in code.args:
                self.expr(arg, env, events=True)
            return
        call = m.Call(code.name, code.args, code.line)
        types, named = self.argument_types(call, declared.params, env, events=True)
        self.arguments(call, declared.params, types, named, env, events=True)

    def reports(self, event: m.AppEvent) -> dict[str, list[m.ModelCode]]:
        """The codes an event can report (docs/language-reference.md §7): those of its
        `requires` lines and its parameters' refinements, those of the refinements of
        its parameters' fields, those of a struct parameter's rules, and the default
        deny code. Each name has the declarations its lines report, each line's code
        read in the file that wrote the line."""
        found: dict[str, list[m.ModelCode]] = {}
        for name, file, _, _ in self.refusing(event):
            declared = self.scopes[file].codes.get(name)
            reported = found.setdefault(name, [])
            if declared is not None and not any(d is declared for d in reported):
                reported.append(declared)
        return found

    def refusing(
        self, event: m.AppEvent
    ) -> Iterator[tuple[str, str, str | None, str | None]]:
        """Each line that can refuse an attempt of an event: its code, the file that
        wrote the line, and, for a rule of a parameter or of a field that the parameter
        keeps, the parameter and the field."""
        home = self.origin[id(event)]
        for name, file in _coded(event.requires, home):
            yield name, file, None, None
        for param, r in event.refinements:
            yield r.code.name, home, param, None
        for param, t in event.params:
            for code, file, inner, _ in self.held_rules(t, home):
                if code is not None:
                    yield code, file, param, inner
        contract = self.governing.get(id(event))
        if contract is not None and contract.default_deny is not None:
            file = self.origin.get(id(contract), home)
            yield contract.default_deny.code, file, None, None

    def held_rules(
        self,
        t: m.TypeRef | None,
        home: str,
        around: frozenset = frozenset(),
        top: bool = True,
    ) -> Iterator[tuple[str | None, str, str | None, int]]:
        """The rules that a value of type t holds wherever it is (§4.6): the refinements of its fields, a struct's lines, those of the structures in its fields, of the items of a list or a set, and of the values of an enum that carry fields. Each comes with its code, None for a refinement without one, the file and the line that wrote it, and, for a refinement of a field of t itself, the field."""
        t, decl = self.unalias(t)
        if t is None:
            return
        if t.item is not None:
            for code, file, _, line in self.held_rules(t.item, home, around, False):
                yield code, file, None, line
            return
        if decl is not None and isinstance(decl.obj, m.Enum):
            if id(decl.obj) in around:
                return
            inside = around | {id(decl.obj)}
            for value in decl.obj.values:
                if value.shape is None:
                    continue
                file = self.origin.get(id(value.shape), home)
                for f in value.shape.fields:
                    if f.refinement is not None:
                        code = f.refusal.name if f.refusal is not None else None
                        yield code, file, None, f.line
                    for code, where, _, line in self.held_rules(
                        f.type, home, inside, False
                    ):
                        yield code, where, None, line
            return
        target = self.resolve(t)
        if isinstance(target, m.Shape) and target.is_entity:
            # An entity is a reference: an attempt gives its identity, and no field of the record.
            return
        kept = self.fields_of_decl(target)
        # Two files may declare a type of one name, so the declaration tells a value that holds itself, and the name does not.
        key = (
            (id(target[0]), target[1].name) if isinstance(target, tuple) else id(target)
        )
        if kept is None or key in around:
            return
        inside = around | {key}
        if isinstance(target, m.Input):
            for inp in self.projection(target)[0]:
                file = self.origin.get(id(inp), home)
                for names, requires in inp.refinements:
                    for inner in [n for n, _ in names if n in kept[1]]:
                        for r in requires:
                            yield r.code.name, file, inner if top else None, r.line
        shape = self.shape_of(target)
        for f in shape.fields if shape is not None else ():
            if f.refinement is not None and f.name in kept[1]:
                file = self.origin.get(id(shape), home)
                code = f.refusal.name if f.refusal is not None else None
                yield code, file, f.name if top else None, f.line
        if isinstance(target, m.Shape):
            # a struct's rules
            origin = self.origin.get(id(target), home)
            for name, file in _coded(target.requires, origin):
                yield name, file, None, target.line
        # A field group stands for its fields, which the walk reads one by one, so the view of a group is not read again: an input may leave out a field of the group (§4.9).
        declared = {f.name for f in shape.fields} if shape is not None else set()
        for name, field_type in kept[1].items():
            if shape is not None and name not in declared:
                continue
            for code, file, _, line in self.held_rules(field_type, home, inside, False):
                yield code, file, None, line

    def can_report(
        self, events: list[m.AppEvent], code: str, line: int
    ) -> list[m.AppEvent]:
        """The events that can report a declared code; reports a code that none can."""
        self.code(code, line)
        if code not in self.scope.codes or not events:
            return []
        found = [e for e in events if code in self.reports(e)]
        if not found:
            names = [e.name for e in events]
            who = names[0] if len(names) == 1 else f"none of {', '.join(names)}"
            verb = "cannot" if len(names) == 1 else "can"
            self.report(line, f"{who} {verb} report {code}")
        # A name may stand for different codes in different files: the one read here
        # must be the one the event reports, whose parameters its names take.
        read = self.scope.codes[code]
        for event in found:
            other = next((d for d in self.reports(event)[code] if d is not read), None)
            if other is not None:
                self.report(
                    line,
                    f"{event.name} reports the {code} of {self.origin[id(other)]}, "
                    f"not the {code} of {self.origin[id(read)]}",
                )
        return found

    def attempt(self, target: object, line: int, env: dict) -> m.AppEvent | None:
        """The event of `actor may EVENT`, `EVENT(arguments) admitted`, or
        `EVENT(arguments) contributes CODE`; the arguments of a call are checked as
        those of a `sends` slot."""
        name = None
        if isinstance(target, m.Call):
            name = target.name
        elif isinstance(target, m.Path) and len(target.names) == 1:
            name = target.names[0]
        if name is None:
            self.report(line, "`may` takes the name of an event")
            return None
        decl = self.lookup(name)
        if decl is None or decl.kind != "event":
            self.report(line, f"{name} is not an event")
            return None
        event: m.AppEvent = decl.obj  # type: ignore[assignment]
        if isinstance(target, m.Call):
            self.call_with(target, event.params, env)
        return event

    # Expressions

    def key_values(self, t, at, line: int, env: dict, events: bool) -> None:
        """The values of `s[a, b]`: one for each identity field of a record of the set,
        in the order of those fields."""
        values = at.items if isinstance(at, m.Keys) else (at,)
        types = [self.expr(v, env, events) for v in values]
        record = self.sort(self.item_type(t))
        collection = self.sort(t)
        if not (
            isinstance(collection, Collection)
            and collection.kind == "set"
            and isinstance(record, m.Shape)
            and identities(record)
        ):
            if collection is not None and not isinstance(collection, Collection):
                self.report(line, f"`[...]` reads a collection, not {self.show(t)}")
            elif isinstance(at, m.Keys) and collection is not None:
                self.report(line, f"{self.show(t)} is not keyed by several values")
            return
        keys = identities(record)
        if len(values) != len(keys):
            names = ", ".join(f.name for f in keys)
            self.report(
                line,
                f"the key of {record.name} is {names}; the lookup gives "
                f"{len(values)} value{'' if len(values) == 1 else 's'}",
            )
            return
        for v, tv, f in zip(values, types, keys, strict=True):
            self.literals(v, self.key_type(f.type))
            if not self.fits_key(v, tv, f.type, record):
                self.report(
                    line,
                    f"{record.name}.{f.name} is {self.show(f.type)}, not {self.show(tv)}",
                )
            elif (
                # A read that only asks for the type of a value computes no places, so the check of a key nested in another stays linear.
                not self.quiet
                and self.keyed_by_int(f.type)
                and self.places(v, env, events) != 0
            ):
                self.fractional.add(id(v))

    def fits_key(self, e, t, target: m.TypeRef, record: m.Shape) -> bool:
        """Whether e names the value of a key field: the value itself, the record when
        this field is its whole key, or, for a field that refers to a record, that
        record's key."""
        whole = len(identities(record)) == 1 and self.sort(t) is record
        if whole or self.fits(e, t, target):
            return True
        held = self.sort(target)
        if isinstance(held, m.Shape) and len(identities(held)) == 1:
            return self.fits_key(e, t, identities(held)[0].type, held)
        return False

    def key_type(self, target: m.TypeRef, seen: tuple[int, ...] = ()) -> m.TypeRef:
        """The type of the value that a key field holds: its own type, or that of the key of the record that it refers to, so that a text written for it is checked as that value."""
        held = self.sort(target)
        if (
            isinstance(held, m.Shape)
            and len(identities(held)) == 1
            # Two files may each declare an entity of one name, so the chain is followed by entity and not by name.
            and id(held) not in seen
        ):
            return self.key_type(identities(held)[0].type, (*seen, id(held)))
        return target

    def keyed_by_int(self, target: m.TypeRef, seen: tuple[str, ...] = ()) -> bool:
        """Whether a key field holds an `int`: its own value, or the key of the record that it refers to. An identity that refers to its own entity, directly or through others, holds none."""
        held = self.sort(target)
        if isinstance(held, m.Shape) and len(identities(held)) == 1:
            if held.name in seen:
                return False
            return self.keyed_by_int(identities(held)[0].type, (*seen, held.name))
        t, _ = self.unalias(target)
        return t is not None and t.item is None and t.name == "int"

    def ranges(self, t: m.TypeRef | None, line: int) -> None:
        """Report a construct that ranges over a value that is no collection."""
        s = self.sort(t)
        if s is not None and not isinstance(s, Collection):
            self.report(line, f"`in` needs a collection, not {self.show(t)}")

    def item_of(self, item: m.TypeRef, collection, env: dict) -> Bound:
        """A name for each item of collection, of type item, outside an event: it
        keeps the places of every item of the collection, and not only those of the
        type that the first item gives (§5.4)."""
        places = self.places(collection, env, False)
        if places is None:
            # Where the places of an item are unknown, those of its type hold, as for a name that `all` binds.
            places = self.declared_places(item)
        return Bound(None, item, item, places=places)

    def item_type(self, t: m.TypeRef | None) -> m.TypeRef | None:
        t, _ = self.unalias(t)
        return t.item if t is not None else None

    def sort(self, t: m.TypeRef | None) -> object | None:
        """What a type is, for comparing types: a scalar name, "number", a declaration,
        or a Collection; None when unknown. Whether a value may be missing is not part
        of its sort."""
        t, decl = self.unalias(t)
        if t is None or t.description is not None:
            return None
        if t.name in ("set", "list"):
            return Collection(t.name, self.sort(t.item))
        if t.name in NUMBERS:
            return "number"
        if t.name in SCALARS or t.name == "label":
            return t.name
        if decl is not None and decl.kind == "type":
            return decl.obj
        return self.group_of(t.name, t.file)

    def show(self, t: m.TypeRef | None) -> str:
        return sort_name(self.sort(t))

    def fits(self, e, t: m.TypeRef | None, target: m.TypeRef | None) -> bool:
        """Whether e, of type t, may stand where a value of type target is expected.
        A text literal stands for an enum value, a date, or a timestamp, whose spelling
        `literals` checks, and for a display label with that text and no id. A quoted
        text with insertions stands for a display label too."""
        have, want = self.sort(t), self.sort(target)
        if compatible(have, want):
            return True
        if have == "text" and want == "label" and quoted(e):
            return True
        if have != "text" or not literal(e):
            return False
        if want in ("date", "timestamp"):
            self.time_texts.update((id(text), want) for text in texts_of(e))
            return True
        return isinstance(want, m.Enum) or want == "label"

    def join(self, a, ta, b, tb, line: int, what: str) -> m.TypeRef | None:
        """The type of a value that is either a, of type ta, or b, of type tb."""
        if not (self.fits(b, tb, ta) or self.fits(a, ta, tb)):
            self.report(line, f"{what} differ: {self.show(ta)} and {self.show(tb)}")
            return None
        self.literals(a, tb)
        self.literals(b, ta)
        # A quoted text stands for a value of the other side's sort, and a value whose sort knows fewer levels than the other side's, as `[]` beside `[[]]` or `[1]`, takes the other side's; `absent` has no type, so the other side keeps its own, and a value of a description, as `refusal.code`, has no sort, so it never takes the place of a known one.
        have, other = known(self.sort(ta)), known(self.sort(tb))
        take = ta is None or (
            tb is not None
            and other > 0
            and (
                other > have
                or (
                    other == have and (have < math.inf or (quoted(a) and not quoted(b)))
                )
            )
        )
        return tb if take else ta

    def shared(self, values: list, line: int, differ, test: bool) -> m.TypeRef | None:
        """The one type of several values, each with its type: that of the first value that is no quoted text and whose sort knows the most levels, if it knows one (a sort known in full knows every level), else that of the first whose sort is known, as a quoted text beside a value of a description, else that of the first that is no quoted text, else that of the first. A text literal among them stands for a value of the enum, date, or timestamp of that type, and a quoted text, with or without insertions, for a display label; in a test it may name a value of an enum that carries fields. differ words the report of a value whose type does not meet it, with the two types in the order of the values."""
        rest = [n for n, (e, _) in enumerate(values) if not quoted(e)]
        sorts = [self.sort(t) for _, t in values]
        levels = [known(s) for s in sorts]
        most = max((levels[n] for n in rest), default=0)
        if most > 0:
            at = next(n for n in rest if levels[n] == most)
        else:
            sorted_ = [n for n in range(len(values)) if sorts[n] is not None]
            at = (sorted_ or rest or [0])[0]
        item = values[at][1] if values else None
        for n, (e, t) in enumerate(values):
            if self.fits(e, t, item):
                self.literals(e, item, test)
            else:
                pair = (self.show(t), self.show(item))
                self.report(line, differ(*(pair if n < at else pair[::-1])))
        return item

    def field_type(self, t: m.TypeRef | None, name: str, line: int) -> m.TypeRef | None:
        if t is None or t.item is not None:
            return None
        found = self.fields_of(t)
        if found is None:
            if isinstance(self.sort(t), str) and self.sort(t) != "label":
                self.report(line, f"{self.show(t)} has no field {name}")
            return None
        if name not in found[1]:
            self.report(line, f"{found[0]} has no field {name}")
            return None
        # A field of a value that may be missing may be missing too.
        return maybe(found[1][name], True) if t.optional else found[1][name]

    def read_field(
        self, t: m.TypeRef | None, name: str, read, line: int, env: dict
    ) -> m.TypeRef | None:
        """The type of field `name` of `read`, a value of type t. A value of an enum
        has the fields of the value it is, so only a test of that value reads them."""
        target = self.resolve(t)
        if not isinstance(target, m.Enum):
            return self.field_type(t, name, line)
        owners = [
            (v.name, f.type)
            for v in target.values
            if v.shape is not None
            for f in v.shape.fields
            if f.name == name
        ]
        if not owners:
            self.report(line, f"{target.name} has no field {name}")
            return None
        at = expand(read, env)
        tested = [o for o in owners if variant_key(at, o[0]) in self.guarded]
        if not tested and self.presence:
            shown = written(read)
            tests = " or ".join(f'`{shown} == "{value}"`' for value, _ in owners)
            self.report(line, f"`{shown}.{name}` needs a test first: {tests}")
        if not tested and len(owners) > 1:
            return None  # no test says which value's type this field has
        declared = (tested or owners)[0][1]
        return maybe(declared, True) if optional(t) else declared

    def name_type(
        self, name: str, line: int, env: dict, events: bool
    ) -> tuple[bool, m.TypeRef | None]:
        """Whether a bare name is in scope, and its type when known."""
        if name in env:
            value = env[name]
            if isinstance(value, Bound):
                through = self.chosen_through.get(name)
                if through is not None and value.value is through[0]:
                    self.report(
                        line,
                        f"`{name}` reads {through[1]}, a field of the response, "
                        "which exists only after admission",
                    )
                return True, value.bare if self.bare else value.type
            return True, value
        decl = self.lookup(name)
        if decl is not None:
            if decl.kind == "state":
                if events and self.in_event:
                    spelled = f"before.{name}"
                    if not self.refining:
                        spelled += f" or after.{name}"
                    where = "in `transition:`" if self.ruling else "inside an event"
                    self.report(line, f"`{name}` is a state: {where}, write {spelled}")
                return True, decl.obj.type  # type: ignore[attr-defined]
            if decl.kind == "define":
                define: m.AppDefine = decl.obj  # type: ignore[assignment]
                if not define.params:
                    return True, self.define_type(define, decl.file)
                self.report(line, f"`{name}` takes parameters: call it as {name}(...)")
                return False, None
            if decl.kind == "host":
                if decl.obj.params is None:  # type: ignore[attr-defined]
                    return True, decl.obj.type  # type: ignore[attr-defined]
                self.report(line, f"`{name}` takes parameters: call it as {name}(...)")
                return False, None
        if events and name in ("before", "after"):
            return True, None
        if SUBJECT in env:
            # A bare name that names nothing in scope reads a field of the subject.
            subject = env[SUBJECT]
            if subject is None:
                return True, None
            if name in subject.fields:
                return True, subject.fields[name]
            self.report(
                line,
                f"`{name}` is not in scope or a field of {subject.name}"
                + self.enum_hint(name),
            )
            return False, None
        self.report(line, f"`{name}` is not in scope" + self.enum_hint(name))
        return False, None

    def colliding(self, name: str, decl: Decl | None, subject: Subject) -> str:
        """The problem of a bare name that names both a name of the model and a field
        of the subject; decl is None for an imported description, which names only a
        namespace."""
        what = DECLARED[decl.kind] if decl is not None else "a description"
        if decl is not None and decl.kind == "host" and decl.obj.params is not None:  # type: ignore[attr-defined]
            what = "a host function"
        path = f", as {min(subject.names)}.{name}" if subject.names else ""
        return (
            f"`{name}` names {what} and a field of {subject.name}; write the field "
            f"as a path{path}, or rename one of the two"
        )

    def enum_hint(self, name: str) -> str:
        """A hint for a bare name that is a value of a visible enum: an expression
        writes an enum value as text."""
        if name in self.responded:
            return "; it is a field of the response, which exists only after admission"
        for decl in self.scope.names.values():
            obj = decl.obj
            if not isinstance(obj, m.Enum):
                continue
            for value in obj.values:
                if value.name == name and value.shape is not None:
                    return (
                        f"; it is a value of {obj.name}: write {obj.name}.{name}(...)"
                    )
                if value.name == name:
                    return f'; it is a value of {obj.name}: write "{name}"'
        return ""

    def enum_spelling(self, names: tuple[str, ...]) -> str | None:
        """What to write instead of `Mode.value` in an expression, where an enum value
        is text and `Mode.value` names the value's label (§8.4)."""
        for size in (1, 2):
            decl = self.lookup(".".join(names[:size])) if len(names) > size else None
            if decl is None or not isinstance(decl.obj, m.Enum):
                continue
            enum, name = ".".join(names[:size]), names[size]
            value = next((v for v in decl.obj.values if v.name == name), None)
            if value is None:
                return f"{enum} has no value {name}"
            written = f"{enum}.{name}(...)" if value.shape is not None else f'"{name}"'
            return (
                f"an expression writes this value of {enum} as `{written}`; "
                f"`{enum}.{name}` names its label"
            )
        return None

    def path(
        self, names: tuple[str, ...], line: int, env: dict, events: bool
    ) -> m.TypeRef | None:
        head = names[0]
        if head not in env and (found := self.bare_let(head)) is not None:
            self.interface_only(head, *found, line)
        subject = env.get(SUBJECT, False)
        if head not in env and isinstance(subject, Subject) and head in subject.fields:
            # A name of the model, its own or imported, and a field of the subject:
            # neither reading wins, so that a new declaration or a new field does not
            # change what a line reads. This holds for the head of a path too.
            decl = self.lookup(head)
            if decl is not None or head in self.scope.namespaces:
                self.report(line, self.colliding(head, decl, subject))
                return None
        if (
            head not in env
            and (
                subject is False or (subject is not None and head not in subject.fields)
            )
            and (spelling := self.enum_spelling(names)) is not None
        ):
            self.report(line, spelling)
            return None
        if events and head in ("before", "after") and head not in env:
            if head == "after" and self.refining:
                self.report(
                    line, "a parameter's refinement reads no state after the event"
                )
            if len(names) == 1:
                return None
            state, start = self.state_read(names)
            decl = self.lookup(state)
            if decl is None or decl.kind != "state":
                self.report(line, f"{head}.{state}: {state} is not a state")
                return None
            t = decl.obj.type  # type: ignore[attr-defined]
        elif head in self.scope.namespaces and head not in env and len(names) > 1:
            qualified = f"{head}.{names[1]}"
            if (decl := self.lookup(qualified)) is None:
                self.report(line, f"{head} declares no {names[1]}")
                return None
            if isinstance(decl.obj, m.AppDefine) and not decl.obj.params:
                self.interface_only(qualified, decl.obj, decl.file, line)
            ok, t = self.name_type(qualified, line, env, events)
            start = 2
        elif (
            len(names) > 1
            and head not in env
            and (decl := self.lookup(head)) is not None
            and decl.kind == "ui"
        ):
            declared = self.ui_names(decl)
            if declared is None:
                return None  # names that its reading did not reach, which is reported
            if names[1] not in declared:
                self.report(line, f"{head} declares no {names[1]}")
                return None
            t = declared[names[1]]
            start = 2
        else:
            ok, t = self.name_type(head, line, env, events)
            if not ok:
                return None
            start = 1
        t = self.settle(t, m.Path(names[:start], line), env)
        bound = env.get(head)
        chain = {head}
        while (
            isinstance(bound, Bound)
            and isinstance(bound.value, m.Path)
            and len(bound.value.names) == 1
            and bound.value.names[0] not in chain
        ):
            # `let r2 = r` reads what r reads.
            chain.add(bound.value.names[0])
            bound = env.get(bound.value.names[0])
        if start == 1 and len(names) > 1 and isinstance(bound, Bound):
            # `let r = g.ref` then `r.n` reads through the field ref of g.
            match bound.value:
                case m.Select(base=base, names=(*steps, last)):
                    around = m.Select(base, tuple(steps), line) if steps else base
                    self.through_given(t, around, last, line, env)
                case m.Path(names=(*steps, last)) if steps:
                    self.through_given(t, m.Path(tuple(steps), line), last, line, env)
        for i in range(start, len(names)):
            name = names[i]
            t = self.read_field(t, name, m.Path(names[:i], line), line, env)
            t = self.settle(t, m.Path(names[: i + 1], line), env)
            if start == 1 and i + 1 < len(names):
                self.through_given(t, m.Path(names[:i], line), name, line, env)
        return t

    def given_record(self, e, name: str, env: dict) -> str | None:
        """Where the record comes from that a value that a line builds gives its field
        `name`: "built" for a record that the line builds, "host" for one of a host
        value, and None for a record of a state, or for a value that no line builds."""
        at = _At(env, {}, self.file, True)
        given = self.field_values(e, name, at, frozenset())
        if given is None:
            return None
        found: set[str] = set()
        for value, around in given:
            if not isinstance(value, _Kept):
                found |= self.origins(value, around, frozenset())
        if "built" in found:
            return "built"
        return "host" if "host" in found else None

    def through_given(
        self, t: m.TypeRef | None, base, name: str, line: int, env: dict
    ) -> None:
        """A field that refers to a record points into the state that holds it
        (§4.4). Where a line builds a value and gives such a field a record that it
        builds or takes from a host value, a read through the field could find either
        record, so no read goes through it."""
        held = self.resolve(t)
        if not isinstance(held, m.Shape) or not held.is_entity:
            return
        given = self.given_record(base, name, env)
        if given is not None:
            whose = "a record that it builds" if given == "built" else "a host record"
            self.report(
                line,
                f"a read through `{name}`, which the line gives {whose}: a field that "
                "refers to a record points into its state; give it a record of the "
                "state, or read the record that the line gives directly",
            )

    def ui_names(self, decl: Decl) -> dict[str, m.TypeRef | None] | None:
        """The names a declared element declares, read in the file that declares it;
        None when its reading passed Python's recursion limit."""
        ui: m.UiDecl = decl.obj  # type: ignore[assignment]
        key = (decl.file, ui.name)
        if key in self.ui_declared:
            return self.ui_declared[key]
        if key in self.declaring:
            return {}  # an element that reads its own names through its name
        self.declaring.add(key)
        saved = self.scope, self.file, self.quiet, self.guarded
        self.scope, self.file, self.quiet = self.scopes[decl.file], decl.file, True
        self.guarded = frozenset()
        reader = Elements(self)
        try:
            names = reader.decl(ui)
        finally:
            self.scope, self.file, self.quiet, self.guarded = saved
            self.declaring.discard(key)
        found = None if reader.cut else names
        self.ui_declared[key] = found
        return found

    def settle(self, t: m.TypeRef | None, e, env: dict) -> m.TypeRef | None:
        """t, the type of the read e: present where a guard established e."""
        if optional(t) and key(expand(e, env)) in self.guarded:
            return maybe(t, False)
        return t

    def expr(self, e, env: dict, events: bool = False) -> m.TypeRef | None:
        """Check an expression, and return its type when known."""
        match e:
            case None | m.Absent():
                return None
            case m.Str(line=line):
                return m.TypeRef("text", line)
            case m.Int(line=line):
                return m.TypeRef("int", line)
            case m.Dec(line=line):
                return m.TypeRef("decimal", line)
            case m.Bool(line=line):
                return m.TypeRef("bool", line)
            case m.Characters():
                # The parser writes one only as an argument of made_of, which reads
                # it itself; it has no type of its own.
                return None
            case m.Template(parts=parts, line=line):
                if self.judging and parts:
                    # §8.4 says how an interface shows an inserted value; an event
                    # compares and passes values, which no such rule spells.
                    self.report(
                        line,
                        "a quoted text with an insertion stands in an interface, not "
                        "in a line of an event or a state",
                    )
                for part in parts:
                    self.expr(part, env, events)
                return m.TypeRef("text", line)
            case m.Path(marked=True) | m.Select(marked=True):
                return self.marked(e, env, events)
            case m.Path(names=names, line=line):
                return self.path(names, line, env, events)
            case m.Select(base=base, names=names, line=line):
                t = self.expr(base, env, events)
                for i, name in enumerate(names, 1):
                    read = m.Select(base, names[: i - 1], line) if i > 1 else base
                    t = self.read_field(t, name, read, line, env)
                    t = self.settle(t, m.Select(base, names[:i], line), env)
                    if i < len(names):
                        self.through_given(t, read, name, line, env)
                return t
            case m.Index(base=base, key=at):
                t = self.expr(base, env, events)
                self.key_values(t, at, e.line, env, events)
                # No record may have the key.
                return self.settle(maybe(self.item_type(t), True), e, env)
            case m.Call():
                return self.settle(self.call(e, env, events), e, env)
            case m.With(base=base, patches=patches, fields=fields, line=line):
                t = self.expr(base, env, events)
                if self.sort(t) is not None and self.fields_of(t) is None:
                    self.report(line, f"`with` does not update {self.show(t)}")
                shape = self.shape_of(self.resolve(t))
                if shape is not None:
                    self.patched[id(e)] = shape
                types = [self.expr(patch, env, events) for patch in patches]
                for pt in types:
                    self.patch(t, pt, line)
                self.named_fields(t, fields, line, env, events)
                return maybe(t, optional(t) or any(optional(pt) for pt in types))
            case m.If(condition=c, then=a, otherwise=b, line=line):
                self.condition(c, env, events)
                with self.guarding(self.guards(c, env)):
                    ta = self.expr(a, env, events)
                tb = self.expr(b, env, events)
                t = self.join(a, ta, b, tb, line, "the branches of `if`")
                self.typed[id(e)] = t
                return maybe(t, missing(ta) or missing(tb))
            case m.Coalesce(left=a, right=b, line=line):
                ta, tb = self.expr(a, env, events), self.expr(b, env, events)
                if not missing(ta):
                    self.report(line, "the left side of `??` is never missing")
                t = self.join(a, ta, b, tb, line, "the sides of `??`")
                self.typed[id(e)] = t
                return maybe(t, missing(tb))
            case m.Arith(op=op, left=a, right=b, line=line):
                ta, tb = self.expr(a, env, events), self.expr(b, env, events)
                return self.arith(op, ta, tb, line)
            case m.Neg(expr=inner, line=line):
                return self.numbers("`-`", [self.expr(inner, env, events)], line)
            case m.Not(expr=inner, line=line):
                self.condition(inner, env, events, whole=e)
                return m.TypeRef("bool", line)
            case m.Logic(op="and", items=items, line=line):
                with self.guarding(self.guards(e, env)):
                    for item in items:
                        self.condition(item, env, events)
                return m.TypeRef("bool", line)
            case m.Logic(items=items, line=line):
                # Each item of a disjunction reads what the others declare missing as present.
                for item in items:
                    others = [o for o in items if o is not item]
                    with self.guarding(self.absent(others, env)):
                        self.condition(item, env, events)
                return m.TypeRef("bool", line)
            case m.Nonempty(expr=inner, line=line):
                t = self.expr(inner, env, events)
                s = self.sort(t)
                if s is not None and not (
                    isinstance(s, m.Input)
                    and any(i.partial for i in self.projection(s)[0])
                ):
                    self.report(line, f"nonempty needs a patch, not {self.show(t)}")
                else:
                    self.need(inner, t, env, events)
                return m.TypeRef("bool", line)
            case m.Exists(path=inner, line=line) | m.Missing(path=inner, line=line):
                self.expr(inner, env, events)
                self.asked(e, env, events)
                return m.TypeRef("bool", line)
            case m.SetLit(items=items, line=line):
                found = self.items("set", items, line, env, events)
                self.typed[id(e)] = found
                return found
            case m.ListLit(items=items, line=line):
                found = self.items("list", items, line, env, events)
                self.typed[id(e)] = found
                return found
            case m.SetFilter(var=var, collection=collection, where=where, line=line):
                t = self.expr(collection, env, events)
                self.need(collection, t, env, events)
                self.ranges(t, line)
                item = self.item_type(t)
                with self.ranging(var, item, collection, env, events):
                    self.condition(where, {**env, var: item}, events)
                return t
            case m.Sum(expr=inner, var=var, collection=collection, line=line):
                t = self.expr(collection, env, events)
                self.ranges(t, line)
                item = self.item_type(t)
                with self.ranging(var, item, collection, env, events):
                    ti = self.expr(inner, {**env, var: item}, events)
                total = self.numbers("sum", [ti], line)
                return maybe(total, total.optional or optional(t))
            case m.Quant(var=var, collection=collection, where=where, line=line):
                t = self.expr(collection, env, events)
                self.need(collection, t, env, events)
                self.ranges(t, line)
                item = self.item_type(t)
                with self.ranging(var, item, collection, env, events):
                    self.condition(where, {**env, var: item}, events)
                return m.TypeRef("bool", line)
            case m.Compare(op=op, left=a, right=b, line=line):
                kind = self.compare(op, a, b, line, env, events)
                if kind is not None:
                    self.gathered[id(e)] = kind
                return m.TypeRef("bool", line)
            case m.Member(item=item, collection=collection, line=line):
                self.member(item, collection, line, env, events)
                return m.TypeRef("bool", line)
            case m.IsKind(expr=inner, kind=kind, line=line):
                self.expr(inner, env, events)
                if kind not in self.actors and self.lookup(kind) is None:
                    self.report(line, f"undeclared actor or kind {kind}")
                return m.TypeRef("bool", line)
            case m.After(left=a, right=b, line=line):
                self.expr(a, env, events)
                self.expr(b, env, events)
                return m.TypeRef("bool", line)
            case m.May(actor=who, event=target, line=line):
                if not (isinstance(who, m.Path) and who.names == ("actor",)):
                    self.report(line, "only `actor` stands before `may`")
                elif self.ruling:
                    # A line of `transition:` reads nothing of an event (§4.8).
                    self.report(line, "`actor` is not in scope")
                if isinstance(target, m.Call) and self.judging:
                    # `admitted` stands in an interface only, so it is no fix here.
                    self.report(
                        line,
                        f"`actor may {target.name}` judges the actor alone and takes "
                        f"no arguments: write `actor may {target.name}`",
                    )
                elif isinstance(target, m.Call):
                    self.report(
                        line,
                        f"`actor may {target.name}` judges the actor alone; write "
                        f"`{target.name}(arguments) admitted` to judge the attempt",
                    )
                else:
                    self.attempt(target, line, env)
                return m.TypeRef("bool", line)
            case m.Admitted(attempt=target, line=line):
                self.no_attempt(line)
                self.no_attempt_in_event(line, "admitted")
                self.attempt(target, line, env)
                return m.TypeRef("bool", line)
            case m.Contributes(attempt=target, code=code, line=line):
                self.no_attempt(line)
                self.no_attempt_in_event(line, "contributes")
                event = self.attempt(target, line, env)
                self.can_report([event] if event is not None else [], code, line)
                return m.TypeRef("bool", line)
        return None

    def condition(self, e, env: dict, events: bool = False, whole=None) -> None:
        """Check condition e. At the outermost condition, also check where its markers
        stand, in whole when e is the operand of a `not` that a value holds."""
        saved = self.in_condition
        if not saved:
            for line, message in misplaced_markers(whole or e):
                self.report(line, message)
        self.in_condition = True
        try:
            t = self.expr(e, env, events)
        finally:
            self.in_condition = saved
        if self.sort(t) not in (None, "bool"):
            self.report(e.line, f"a condition must be bool, not {self.show(t)}")
        else:
            self.need(e, t, env, events)

    def numbers(self, what: str, types: list, line: int) -> m.TypeRef:
        """Report an operand that is not a number; the result is a number."""
        for t in types:
            if self.sort(t) not in (None, "number"):
                self.report(line, f"{what} needs numbers, not {self.show(t)}")
        return m.TypeRef("decimal", line, optional=any(missing(t) for t in types))

    def arith(self, op: str, ta, tb, line: int) -> m.TypeRef | None:
        sa, sb = self.sort(ta), self.sort(tb)
        if op == "+" and (isinstance(sa, Collection) or isinstance(sb, Collection)):
            if not compatible(sa, sb):
                self.report(
                    line,
                    f"`+` joins collections of one sort, not {self.show(ta)} and {self.show(tb)}",
                )
                return None
            # The join takes the sort of the collection that knows more levels of it, as `[[]] + xs` takes that of `xs: list[list[int]]`; the first on equal levels.
            sides = [
                (t, known(s))
                for t, s in ((ta, sa), (tb, sb))
                if isinstance(s, Collection)
            ]
            t = max(sides, key=lambda side: side[1])[0]
            return maybe(t, optional(ta) or optional(tb))
        if op == "+" and sa is None and sb is None:
            return None  # numbers or collections
        return self.numbers(f"`{op}`", [ta, tb], line)

    def compare(self, op: str, a, b, line: int, env: dict, events: bool) -> str | None:
        """Check a comparison. Where it compares two lists or two sets whose items are no records with `==` or `!=`, say which: "list" or "set"."""
        ta, tb = self.expr(a, env, events), self.expr(b, env, events)
        self.need(a, ta, env, events)
        self.need(b, tb, env, events)
        self.literals(b, ta, test=True)
        self.literals(a, tb, test=True)
        if not (self.fits(b, tb, ta) or self.fits(a, ta, tb)):
            self.report(line, f"cannot compare {self.show(ta)} with {self.show(tb)}")
        elif op not in ("==", "!="):
            for t in (ta, tb):
                if self.sort(t) not in (None, *ORDERED):
                    self.report(
                        line,
                        f"`{op}` compares numbers, dates, or timestamps, not {self.show(t)}",
                    )
        else:
            first, second = _gathers(self.sort(ta)), _gathers(self.sort(tb))
            return first if first == second else None
        return None

    def member(self, item, collection, line: int, env: dict, events: bool) -> None:
        t = self.expr(item, env, events)
        self.need(item, t, env, events)
        if isinstance(collection, (m.ListLit, m.SetLit)):
            # The item and the items that the line writes out share one type, so a text literal on either side stands for a value of the other.
            kind = "set" if isinstance(collection, m.SetLit) else "list"
            known = [(item, t)]
            for value in collection.items:
                tv = self.expr(value, env, events)
                self.item(kind, value, tv, env, events)
                known.append((value, tv))
            known = [(e, found) for e, found in known if found is not None]
            self.shared(known, line, lambda a, b: f"cannot compare {a} with {b}", True)
            if t is not None:
                # The pass reads a list or a set of lists or sets by the type of the item that `in` asks of.
                self.typed[id(collection)] = m.TypeRef(kind, line, t)
            return
        tc = self.expr(collection, env, events)
        self.need(collection, tc, env, events)
        if self.sort(tc) is not None and not isinstance(self.sort(tc), Collection):
            self.report(line, f"`in` needs a collection, not {self.show(tc)}")
        elif not self.fits(item, t, self.item_type(tc)):
            self.report(
                line, f"`in` needs an item of {self.show(tc)}, not {self.show(t)}"
            )
        else:
            self.literals(item, self.item_type(tc), test=True)

    def items(self, kind: str, items, line: int, env: dict, events: bool) -> m.TypeRef:
        """The type of a set or list literal; its items share one sort and are present."""
        typed = [(e, self.expr(e, env, events)) for e in items]
        for e, t in typed:
            self.item(kind, e, t, env, events)
        known = [(e, t) for e, t in typed if t is not None]
        differ = f"the items of a {kind} differ"
        item = self.shared(known, line, lambda a, b: f"{differ}: {a} and {b}", False)
        return m.TypeRef(kind, line, item)

    def patch(self, t: m.TypeRef | None, pt: m.TypeRef | None, line: int) -> None:
        """Check a patch of type pt applied to a value of type t: an input that
        projects t's entity and sets only fields that t has."""
        found = self.fields_of(t)
        have = self.sort(pt)
        if found is None or have is None:
            return
        if not isinstance(have, m.Input):
            self.report(
                line, f"a patch of {found[0]} must be an input, not {self.show(pt)}"
            )
            return
        source = self.projection(have)[1]
        shape, own = self.shape_of(source), self.shape_of(self.resolve(t))
        if shape is None or own is None:
            return
        if shape is not own:
            self.report(
                line,
                f"input {have.name} projects {sort_name(source)}, not {found[0]}",
            )
            return
        for name in self.input_fields(have):
            if name not in found[1]:
                self.report(line, f"{found[0]} has no field {name}")

    def named_fields(self, t, fields, line: int, env: dict, events: bool) -> None:
        self.named_shape(self.resolve(t), fields, line, env, events)

    def named_shape(self, target, fields, line: int, env: dict, events: bool) -> None:
        found = self.fields_of_decl(target)
        self.group_and_member(target, fields, line)
        defaults = self.defaulted(target)
        declared = self.patch_fields(target)
        for name, value in fields:
            vt = self.expr(value, env, events)
            at = getattr(value, "line", line)  # the line that names the field
            if found is None:
                continue
            if name not in found[1]:
                self.report(at, f"{found[0]} has no field {name}")
                continue
            ft = found[1][name]
            self.literals(value, ft)
            where = f"{found[0]}.{name}"
            members = self.input_groups(target).get(name)
            if members is not None and may_be_absent(value):
                if not isinstance(value, m.Absent):
                    self.assign(
                        where,
                        value,
                        vt,
                        replace(ft, optional=True),
                        True,
                        at,
                        env,
                        events,
                    )
                    self.report(
                        at,
                        f"{where} takes `absent` or a value of {self.show(ft)}, not a "
                        "choice of the two: give the fields of the group one by one",
                    )
                    continue
            elif members is not None:
                self.assign(
                    where, value, vt, replace(ft, optional=True), True, at, env, events
                )
            if members is not None:
                # A group of an input stands for its fields one by one (§4.9): `size: v`
                # gives each field of the group that the input holds `v.w`, and `size:
                # absent` gives each `absent`, as a line that names each field would.
                for member in members:
                    given = (
                        value
                        if isinstance(value, m.Absent)
                        else group_member(value, member)
                    )
                    mt = declared.get(member, found[1][member])
                    gvt = self.expr(given, env, events)
                    self.assign(
                        f"{found[0]}.{member}, which {name} gives,",
                        given,
                        gvt,
                        mt,
                        member in defaults,
                        at,
                        env,
                        events,
                    )
                continue
            # A patch may omit any field, but a field that it names takes a value
            # as the field of the record does (§4.9).
            ft = declared.get(name, ft)
            self.assign(where, value, vt, ft, name in defaults, at, env, events)

    def input_groups(self, target: object | None) -> dict[str, list[str]]:
        """The field groups of the record that an input holds, each with the fields
        of the group that the input holds."""
        if not isinstance(target, m.Input):
            return {}
        shape = self.shape_of(target)
        if shape is None:
            return {}
        fields = self.input_fields(target)
        declared = {f.name for f in shape.fields}
        return {
            g.name: [member for member, _ in g.members if member in fields]
            for g in shape.groups
            if g.name in fields and g.name not in declared
        }

    def group_and_member(self, target, fields, line: int) -> None:
        """A field group of an input stands for its fields one by one (§4.9), so a
        line that gives an input a group and one of its fields gives that field
        twice."""
        if not isinstance(target, m.Input):
            return
        shape = self.shape_of(target)
        if shape is None:
            return
        given = {name: getattr(value, "line", line) for name, value in fields}
        for group, members in self.input_groups(target).items():
            if group not in given:
                continue
            g = next(g for g in shape.groups if g.name == group)
            for member in members:
                if member in given:
                    self.report(
                        given[member],
                        f"{member} is a field of the group {g.name}, which this line "
                        f"gives too: give {member} once, in {g.name} or on its own",
                    )

    def patch_fields(self, target: object | None) -> dict[str, m.TypeRef]:
        """The fields of the record of a patch, each with the type that the record
        declares, which says whether the patch may set the field to `absent`. Empty
        for a declaration that is no patch."""
        if not isinstance(target, m.Input):
            return {}
        if not any(i.partial for i in self.projection(target)[0]):
            return {}
        shape = self.shape_of(target)
        return {} if shape is None else {f.name: f.type for f in shape.fields}

    def assign(
        self,
        where: str,
        e,
        t,
        target: m.TypeRef,
        defaulted: bool,
        line: int,
        env: dict,
        events: bool = False,
    ) -> None:
        """Check a value given to a field: its sort, and a value that may be missing
        only where the field is optional or has a default."""
        if not self.fits(e, t, target):
            self.report(line, f"{where} is {self.show(target)}, not {self.show(t)}")
        else:
            self.fit(where, e, target, line, env, events)
        if target.optional or defaulted or not self.presence:
            return
        if may_be_absent(e):
            self.report(
                line, f"{where} cannot be absent: it is not optional and has no default"
            )
        elif optional(t) and (found := self.point(e, env, events)) is not None:
            self.report(
                line,
                f"{where} is not optional and has no default, but `{found}` may be missing",
            )

    def literals(self, e, t: m.TypeRef | None, test: bool = False) -> None:
        """Report a text literal that is not a value of the enum t, a date, or a
        timestamp. In a test, a text names a value of the enum; elsewhere it is the
        value, so it needs no fields."""
        if self.sort(t) in ("date", "timestamp"):
            self.time_literals(e, self.sort(t))
            return
        target = self.resolve(t)
        if not isinstance(target, m.Enum):
            return
        match e:
            case m.Str(value=value, line=line):
                found = next((v for v in target.values if v.name == value), None)
                if found is None:
                    self.report(line, f'"{value}" is not a value of {target.name}')
                elif found.shape is not None and not test:
                    self.report(
                        line,
                        f'"{value}" carries fields: write {target.name}.{value}(...)',
                    )
            case m.Coalesce(left=a, right=b) | m.If(then=a, otherwise=b):
                self.literals(a, t, test)
                self.literals(b, t, test)

    def time_literals(self, e, sort: object) -> None:
        match e:
            case m.Str(value=value, line=line):
                if sort == "date" and not valid_date(value):
                    self.report(line, f'"{value}" is not a date YYYY-MM-DD')
                elif sort == "timestamp":
                    moment = times.timestamp(value)
                    if moment is None:
                        self.report(
                            line,
                            f'"{value}" is not an ISO 8601 timestamp with an offset',
                        )
                    elif times.utc(moment) is None:
                        self.report(line, f'"{value}" {times.BEYOND}')
            case m.Coalesce(left=a, right=b) | m.If(then=a, otherwise=b):
                self.time_literals(a, sort)
                self.time_literals(b, sort)

    def arguments(
        self,
        call: m.Call,
        params,
        types: list,
        named: dict,
        env: dict,
        events: bool,
        partial: bool = False,
    ) -> None:
        """Every parameter is supplied once, by position or as `name: value`, with a
        value of the sort it declares; only an optional parameter takes a value that
        may be missing. With partial, as in a step of a journey, a parameter may be
        left out."""
        names = [name for name, _ in params]
        given = len(call.args)
        short = given < len(names) and not call.kwargs and not partial
        if given > len(names) or short:
            noun = "argument" if len(names) == 1 else "arguments"
            self.report(
                call.line, f"{call.name} takes {len(names)} {noun}, not {given}"
            )
            return
        supplied = set(names[:given])
        for name, _ in call.kwargs:
            if name not in names:
                self.report(call.line, f"{call.name} has no parameter {name}")
            elif name in supplied:
                self.report(call.line, f"{call.name} receives {name} twice")
            supplied.add(name)
        missing = [n for n in names if n not in supplied]
        if missing and not partial:
            listed = ", ".join(missing)
            self.report(
                call.line, f"{call.name} needs every parameter; missing {listed}"
            )
        declared = dict(params)
        values = [*zip(call.args, types, names)]
        values += [(v, named[n], n) for n, v in call.kwargs if n in declared]
        for arg, t, name in values:
            want = declared[name]
            self.literals(arg, want)
            where = f"parameter {name} of {call.name}"
            if not self.fits(arg, t, want):
                self.report(
                    call.line, f"{where} is {self.show(want)}, not {self.show(t)}"
                )
            else:
                self.fit(where, arg, want, call.line, env, events)
            if want.optional or not self.presence:
                continue
            if may_be_absent(arg):
                self.report(
                    call.line,
                    f"parameter {name} of {call.name} cannot be absent: it is not optional",
                )
            elif optional(t) and (found := self.point(arg, env, events)) is not None:
                self.report(
                    call.line,
                    f"parameter {name} of {call.name} is not optional, but `{found}` may be missing",
                )

    def call_with(self, call: m.Call, params, env: dict) -> None:
        """Check a call of something that takes these parameters, outside an event."""
        types, named = self.argument_types(call, params, env, events=False)
        self.arguments(call, params, types, named, env, events=False)

    def argument_types(
        self, call: m.Call, params, env: dict, events: bool
    ) -> tuple[list, dict]:
        """The types of a call's arguments, by position and by name. An argument for a
        parameter of type label reads as a label (docs/language-reference.md §8.4)."""
        declared = dict(params)
        names = [name for name, _ in params]

        def read(value, name: str | None) -> m.TypeRef | None:
            if name is not None and self.sort(declared.get(name)) == "label":
                return self.labels.read(value, env, events=events)
            return self.expr(value, env, events)

        types = [
            read(arg, names[i] if i < len(names) else None)
            for i, arg in enumerate(call.args)
        ]
        named = {name: read(value, name) for name, value in call.kwargs}
        return types, named

    def core_type(self, name: str) -> bool:
        return name in SCALARS

    def builtin(self, call: m.Call, env: dict, events: bool) -> m.TypeRef | None:
        if call.name == "made_of":
            return self.made_of(call, env, events)
        types = [self.expr(arg, env, events) for arg in call.args]
        for name, value in call.kwargs:
            self.expr(value, env, events)
            self.report(call.line, f"{call.name} has no parameter {name}")
        # The built-in functions take their arguments by position.
        expected = BUILTINS[call.name]
        if len(call.args) != expected:
            noun = "argument" if expected == 1 else "arguments"
            self.report(
                call.line, f"{call.name} takes {expected} {noun}, not {len(call.args)}"
            )
        if call.name == "changed":
            return self.changed(call, types)
        if call.name == "set":
            return self.as_set(call, types)
        if call.name in TEXT_TESTS:
            for t in types:
                if self.sort(t) not in (None, "text"):
                    self.report(
                        call.line, f"{call.name} needs texts, not {self.show(t)}"
                    )
            return m.TypeRef("bool", call.line, optional=any(missing(t) for t in types))
        if call.name == "length":
            for t in types:
                if self.sort(t) not in (None, "text"):
                    self.report(call.line, f"length needs a text, not {self.show(t)}")
            return m.TypeRef("int", call.line, optional=any(missing(t) for t in types))
        if call.name == "round" and len(call.args) == 2:
            places = call.args[1]
            if not isinstance(places, m.Int) or places.value < 0:
                self.report(
                    call.line,
                    "round takes its places as a whole number literal of zero or "
                    "more, as `round(x, 2)`",
                )
        if call.name != "count":
            return self.numbers(call.name, types, call.line)
        for t in types:
            if self.sort(t) is not None and not isinstance(self.sort(t), Collection):
                self.report(call.line, f"count needs a collection, not {self.show(t)}")
        return m.TypeRef("int", call.line, optional=any(missing(t) for t in types))

    def made_of(self, call: m.Call, env: dict, events: bool) -> m.TypeRef | None:
        """`made_of(t, ...)`: a text, then the sets of characters that it may hold,
        each a text of the characters or the word `letters` or `digits` (§5.2)."""
        for name, value in call.kwargs:
            self.expr(value, env, events)
            self.report(call.line, f"made_of has no parameter {name}")
        if len(call.args) < 2:
            self.report(
                call.line,
                "made_of takes a text and at least one set of characters, "
                f"not {len(call.args)} "
                f"{'argument' if len(call.args) == 1 else 'arguments'}",
            )
        types = []
        for arg in call.args:
            if isinstance(arg, m.Characters):
                # The word is the set of characters wherever it stands in made_of,
                # so a name that it would also read is reported, never chosen.
                named = self.quietly(m.Path((arg.name,), arg.line), env, events)
                if named is not None or arg.name in env:
                    self.report(
                        arg.line,
                        f"`{arg.name}` in made_of is a set of characters, and "
                        f"{arg.name} also names a value here; rename the value",
                    )
                continue
            t = self.expr(arg, env, events)
            types.append(t)
            if self.sort(t) not in (None, "text"):
                self.report(
                    call.line,
                    f"made_of needs texts, `letters`, or `digits`, not {self.show(t)}",
                )
        return m.TypeRef("bool", call.line, optional=any(missing(t) for t in types))

    def as_set(self, call: m.Call, types: list) -> m.TypeRef | None:
        """`set(xs)`: the set of the items of a list or a set."""
        if len(types) != 1:
            return None
        (t,) = types
        base, _ = self.unalias(t)
        if base is None:
            return None
        if base.name not in ("list", "set") or base.item is None:
            if self.sort(t) is not None:
                self.report(call.line, f"set needs a list, not {self.show(t)}")
            return None
        return m.TypeRef(
            "set", call.line, item=base.item, optional=optional(t), file=self.file
        )

    def changed(self, call: m.Call, types: list) -> m.TypeRef | None:
        """`changed(p, r)`: the patch of the fields that p sets to a value other than
        r's, of p's type."""
        if len(types) != 2:
            return None
        pt, rt = types
        s = self.sort(pt)
        if s is not None and not (
            isinstance(s, m.Input) and any(i.partial for i in self.projection(s)[0])
        ):
            self.report(call.line, f"changed needs a patch, not {self.show(pt)}")
            return None
        if self.sort(rt) is not None and self.fields_of(rt) is None:
            self.report(
                call.line,
                f"changed compares a patch with a record, not {self.show(rt)}",
            )
            return None
        self.patch(rt, pt, call.line)
        return maybe(pt, optional(pt) or optional(rt))

    def call(self, call: m.Call, env: dict, events: bool) -> m.TypeRef | None:
        if call.name in BUILTINS and call.name not in env:
            return self.builtin(call, env, events)
        decl = self.lookup(call.name)
        built = self.enum_owner(call.name)
        if built is not None:
            return self.variant(call, built, env, events)
        if self.constructs(call.name):
            t = m.TypeRef(call.name, call.line, file=self.file)
            types = [self.expr(arg, env, events) for arg in call.args]
            for pt in types:
                self.patch(t, pt, call.line)
            self.named_fields(t, call.kwargs, call.line, env, events)
            # A patch that may be missing makes the record missing, as in `with`.
            return maybe(t, any(optional(pt) for pt in types))
        if decl is not None and isinstance(decl.obj, m.Input):
            return self.build(call, decl.obj, env, events)
        types = [self.expr(arg, env, events) for arg in call.args]
        named = {name: self.expr(value, env, events) for name, value in call.kwargs}
        match decl:
            case Decl(kind="define", obj=m.AppDefine() as define, file=file):
                if not define.params:
                    self.report(
                        call.line,
                        f"`{call.name}` takes no parameters: write `{call.name}`",
                    )
                self.arguments(call, define.params, types, named, env, events)
                self.interface_only(call.name, define, file, call.line)
                if events or self.judging:
                    self.define_hosts(call, define, file, env)
                return self.define_type(define, file)
            case Decl(kind="host", obj=m.DescribedHost(params=params, type=t)):
                self.arguments(call, params or (), types, named, env, events)
                given = [
                    *zip(call.args, types),
                    *((v, named[n]) for n, v in call.kwargs),
                ]
                for arg, at in given:
                    self.host_record(call.name, arg, at, env)
                return t
            case Decl(kind="action"):
                self.report(call.line, f"{call.name} is an action; list it in effects:")
                return None
            case Decl(obj=m.Enum() as target):
                return self.convert(call, target, types, named)
        self.report(call.line, f"undeclared function {call.name}")
        return None

    def host_record(self, name: str, arg, t: m.TypeRef | None, env: dict) -> None:
        """A host function has a value for each record of a state before the event,
        which an application snapshot gives as its rows; it has none for another
        record."""
        held = self.resolve(t)
        if not isinstance(held, m.Shape) or not held.is_entity:
            return
        source = self.record_source(arg, _At(env, {}, self.file, True), frozenset())
        what = SOURCES.get(source or "")
        if what is not None:
            self.report(
                getattr(arg, "line", 0),
                f"{what} as an argument of {name}: the host gives {name} for the "
                "records of the state before the event only",
            )

    def record_source(self, e, at: _At, seen: frozenset[str]) -> str | None:
        """Where a record comes from: "after", "host", "response", or "mixed" for a
        choice between records of two sources; None for a record of the state before
        the event, which an argument names, and for one that a line builds."""
        found = self.origins(e, at, seen) - {"built"}
        if len(found) > 1:
            return "mixed"
        only = next(iter(found), "before")
        return None if only == "before" else only

    def origins(self, e, at: _At, seen: frozenset[str]) -> set[str]:
        """The sources that the record e may come from, through local names, the
        items of a loop, the arguments of definitions, and the fields that a line
        gives a value that it builds. A definition's body is read in its own file,
        with its parameters alone as local names."""
        match e:
            case m.Path(names=(head, *rest)):
                if head in at.subst:
                    given, around = at.subst[head]
                    return self.selected(given, tuple(rest), around, seen)
                if at.live and head in self.over and f"over:{head}" not in seen:
                    # What a loop ranges over is read outside the loop, where its
                    # own name, as in `x in x`, names what stands around it.
                    over = self.over[head]
                    return self.selected(over, tuple(rest), at, seen | {f"over:{head}"})
                if at.live and head in self.response_names:
                    return {"response"}
                if head in ("before", "after") and head not in at.env:
                    return {head}
                bound = at.env.get(head)
                if isinstance(bound, Bound) and head not in seen:
                    if bound.value is None:
                        return {"before"}
                    return self.selected(bound.value, tuple(rest), at, seen | {head})
                if head in at.env:
                    return {"before"}
                decl = self.lookup(head, at.file)
                qualified = self.lookup(f"{head}.{rest[0]}", at.file) if rest else None
                if qualified is not None and (decl is None or decl.kind == "block"):
                    # `H.chosen` names the host value chosen of the description H.
                    decl, rest = qualified, rest[1:]
                if decl is not None and decl.kind == "host":
                    return {"host"}
                key = f"{decl.file}:{head}" if decl is not None else head
                if (
                    decl is not None
                    and isinstance(decl.obj, m.AppDefine)
                    and not decl.obj.params
                    and key not in seen
                ):
                    inner = _At({}, {}, decl.file, False)
                    return self.selected(
                        decl.obj.expr, tuple(rest), inner, seen | {key}
                    )
                return {"before"}
            case m.Select(base=base, names=names):
                return self.selected(base, names, at, seen)
            case m.Index(base=base):
                return self.origins(base, at, seen)
            case m.If(then=a, otherwise=b) | m.Coalesce(left=a, right=b):
                return self.origins(a, at, seen) | self.origins(b, at, seen)
            case m.With():
                return {"built"}
            case m.Call(name=name, args=args, kwargs=kwargs):
                decl = self.lookup(name, at.file)
                if self.built_by(name, at.file):
                    return {"built"}
                if decl is not None and decl.kind == "host":
                    return {"host"}
                key = f"{decl.file}:{name}" if decl is not None else name
                if isinstance(decl and decl.obj, m.AppDefine) and key not in seen:
                    define: m.AppDefine = decl.obj  # type: ignore[union-attr]
                    inner = self.define_arguments(define, args, kwargs, at)
                    body = _At({}, inner, decl.file, False)  # type: ignore[union-attr]
                    return self.origins(define.expr, body, seen | {key})
        return {"before"}

    def built_by(self, name: str, file: str) -> bool:
        """Whether a call of name, in file, builds a value: a constructor, an input, or
        a value of an enum."""
        saved = self.scope, self.file
        self.scope, self.file = self.scopes[file], file
        try:
            decl = self.lookup(name)
            return (
                self.constructs(name)
                or self.enum_owner(name) is not None
                or (decl is not None and isinstance(decl.obj, m.Input))
            )
        finally:
            self.scope, self.file = saved

    def define_arguments(self, define: m.AppDefine, args, kwargs, at: _At) -> dict:
        """The arguments of a call of a definition by the names of its parameters,
        each with the place of the call."""
        names = [n for n, _ in define.params or ()]
        inner = {n: (a, at) for n, a in zip(names, args)}
        inner |= {n: (v, at) for n, v in kwargs}
        return inner

    def selected(self, base, names: tuple[str, ...], at: _At, seen) -> set[str]:
        """The sources of the record that `base.names` reads."""
        if not names:
            return self.origins(base, at, seen)
        given = self.field_values(base, names[0], at, seen)
        if given is None:
            return self.origins(base, at, seen)
        found: set[str] = set()
        for value, around in given:
            found |= self.selected(value, names[1:], around, seen)
        return found

    def named_field(self, p, name: str, at: _At, seen) -> tuple[object, _At] | None:
        """The value that a constructor or an input names for its field `name`, where
        p is such a call, through local names and the arguments of definitions."""
        match p:
            case m.Path(names=(head,)) if head in at.subst:
                given, around = at.subst[head]
                return self.named_field(given, name, around, seen)
            case m.Path(names=(head,)) if head not in seen and isinstance(
                at.env.get(head), Bound
            ):
                value = at.env[head].value
                if value is None:
                    return None
                return self.named_field(value, name, at, seen | {head})
            case m.Call(name=called, kwargs=kwargs) if self.built_by(called, at.file):
                for field_name, value in kwargs:
                    if field_name == name:
                        return value, at
        return None

    def applied(
        self, kept: list, patches, name: str, at: _At, line: int
    ) -> list[tuple[object, _At]]:
        """The values that a field may hold after these patches apply in their order:
        a patch or an input that names the field gives it in place of what came
        before, a complete input that holds the field gives it too, and any other
        patch may give it or leave it."""
        found: list[tuple[object, _At]] = list(kept)
        for p in patches:
            named = self.named_field(p, name, at, frozenset())
            if named is not None:
                found = [named]
                continue
            read = (m.Select(p, (name,), line), at)
            given = self.resolve(self.quietly(p, at.env, True)) if at.live else None
            whole = isinstance(given, m.Input) and not any(
                i.partial for i in self.projection(given)[0]
            )
            if whole and name in self.input_fields(given):  # type: ignore[arg-type]
                found = [read]
            else:
                found.append(read)
        return found

    def field_values(
        self, base, name: str, at: _At, seen
    ) -> list[tuple[object, _At]] | None:
        """The values that a value that a line builds may give its field `name`,
        each with its place; None where base is no such value."""
        match base:
            case m.Path(names=(head,)) if head in at.subst:
                given, around = at.subst[head]
                return self.field_values(given, name, around, seen)
            case m.Path(names=(head,)) if head not in seen and isinstance(
                at.env.get(head), Bound
            ):
                value = at.env[head].value
                if value is None:
                    return None
                return self.field_values(value, name, at, seen | {head})
            case m.Path(names=(head,)) if (
                (decl := self.lookup(head, at.file)) is not None
                and isinstance(decl.obj, m.AppDefine)
                and not decl.obj.params
                and f"{decl.file}:{head}" not in seen
                and head not in at.env
            ):
                body = _At({}, {}, decl.file, False)
                key = f"{decl.file}:{head}"
                return self.field_values(decl.obj.expr, name, body, seen | {key})
            case m.Path(names=(head, *rest), line=line) if rest:
                return self.field_values(
                    m.Select(m.Path((head,), line), tuple(rest), line), name, at, seen
                )
            case m.Select(base=inner, names=names, line=line):
                # Each value with the steps that no built value gives, which are read
                # from the value as they stand.
                found: list[tuple[object, _At, tuple[str, ...]]] = [(inner, at, ())]
                for step in (*names, name):
                    after: list[tuple[object, _At, tuple[str, ...]]] = []
                    for value, around, pending in found:
                        each = None
                        if not pending:
                            each = self.field_values(value, step, around, seen)
                        if each is None:
                            after.append((value, around, (*pending, step)))
                        else:
                            after += [(v, a, ()) for v, a in each]
                    found = after
                if all(pending for _, _, pending in found):
                    return None
                return [
                    (_Kept(v, pending, line), a) if pending else (v, a)  # type: ignore[arg-type]
                    for v, a, pending in found
                ]
            case m.Call(name=called, args=args, kwargs=kwargs):
                if self.built_by(called, at.file):
                    for field_name, value in kwargs:
                        if field_name == name:
                            return [(value, at)]
                    # A patch that the constructor applies may give the field.
                    return self.applied([], args, name, at, base.line)
                decl = self.lookup(called, at.file)
                key = f"{decl.file}:{called}" if decl is not None else called
                if isinstance(decl and decl.obj, m.AppDefine) and key not in seen:
                    define: m.AppDefine = decl.obj  # type: ignore[union-attr]
                    inner = self.define_arguments(define, args, kwargs, at)
                    body = _At({}, inner, decl.file, False)  # type: ignore[union-attr]
                    return self.field_values(define.expr, name, body, seen | {key})
            case m.With(base=inner, patches=patches, fields=fields, line=line):
                for field_name, value in fields:
                    if field_name == name:
                        return [(value, at)]
                kept = self.field_values(inner, name, at, seen)
                if kept is None:
                    kept = [(_Kept(inner, (name,), line), at)]
                return self.applied(kept, patches, name, at, line)
            case (
                m.If(then=a, otherwise=b, line=line)
                | m.Coalesce(left=a, right=b, line=line)
            ):
                branches: list[tuple[object, _At]] = []
                for branch in (a, b):
                    each = self.field_values(branch, name, at, seen)
                    branches += each or [(_Kept(branch, (name,), line), at)]
                return branches
        return None

    def define_hosts(self, call: m.Call, define: m.AppDefine, file: str, env: dict):
        """A host function that a definition calls with a record that the call of the
        definition passes takes the same records as one that the line calls."""
        inner = self.define_arguments(
            define, call.args, call.kwargs, _At(env, {}, self.file, True)
        )
        self.hosts_in(
            define.expr,
            _At({}, inner, file, False),
            call,
            frozenset({f"{file}:{call.name}"}),
        )

    def hosts_in(self, e, at: _At, site: m.Call, seen: frozenset[str]) -> None:
        """Report, at site, each call of a host function under e whose argument of
        records the arguments of the definitions around it give from another source
        than the state before the event."""
        # Each node with the place it is read in: a loop's name stands for the
        # items of what it ranges over, and no longer for a parameter.
        # `own` reads the loops alone, without the arguments of the call: what it
        # finds the check of the definition reports.
        waiting: list[tuple[object, _At, _At]] = [(e, at, _At({}, {}, at.file, False))]
        while waiting:
            node, at, own_at = waiting.pop()
            var = getattr(node, "var", None)
            if isinstance(var, str) and _bound(node):
                over = getattr(node, "collection", None)
                places = []
                for place in (at, own_at):
                    subst = {n: v for n, v in place.subst.items() if n != var}
                    if over is not None:
                        subst[var] = (over, place)
                    places.append(_At({}, subst, place.file, False))
                for f in fields(node):  # type: ignore[arg-type]
                    child = getattr(node, f.name)
                    if f.name == "collection":
                        waiting.append((child, at, own_at))
                    else:
                        waiting.append((child, places[0], places[1]))
                continue
            if isinstance(node, list | tuple):
                waiting.extend((child, at, own_at) for child in node)
            elif is_dataclass(node) and not isinstance(node, type):
                waiting.extend(
                    (getattr(node, f.name), at, own_at) for f in fields(node)
                )
            if not isinstance(node, m.Call):
                continue
            decl = self.lookup(node.name, at.file)
            if decl is None:
                continue
            key = f"{decl.file}:{node.name}"
            if isinstance(decl.obj, m.AppDefine) and key not in seen:
                inner = self.define_arguments(decl.obj, node.args, node.kwargs, at)
                body = _At({}, inner, decl.file, False)
                self.hosts_in(decl.obj.expr, body, site, seen | {key})
            if decl.kind != "host" or not isinstance(decl.obj, m.DescribedHost):
                continue
            params = decl.obj.params or ()
            given = [*zip(node.args, (t for _, t in params))]
            kinds = dict(params)
            given += [(v, kinds.get(n)) for n, v in node.kwargs]
            for arg, t in given:
                saved = self.scope, self.file
                self.scope, self.file = self.scopes[decl.file], decl.file
                try:
                    held = self.resolve(t)
                finally:
                    self.scope, self.file = saved
                if not isinstance(held, m.Shape) or not held.is_entity:
                    continue
                own = self.record_source(arg, own_at, seen)
                source = self.record_source(arg, at, seen)
                what = SOURCES.get(source or "")
                if what is not None and own is None:
                    self.report(
                        site.line,
                        f"{what} as an argument of {node.name}, which {site.name} "
                        f"passes to it: the host gives {node.name} for the records of "
                        "the state before the event only",
                    )

    def enum_owner(self, name: str) -> m.Enum | None:
        """The enum that a call `Enum.value(...)` names."""
        if "." not in name:
            return None
        decl = self.lookup(name.rsplit(".", 1)[0])
        return decl.obj if decl is not None and isinstance(decl.obj, m.Enum) else None

    def variant(
        self, call: m.Call, target: m.Enum, env: dict, events: bool
    ) -> m.TypeRef:
        """`Enum.value(field: value, ...)`: a value of the enum with its fields."""
        # The enum as the call names it, as `Defs.Plan` names an enum of a description, so the value takes that enum and not one of the same name in this file.
        owner, name = call.name.rsplit(".", 1)
        t = m.TypeRef(owner, call.line, file=self.file)
        found = next((v for v in target.values if v.name == name), None)
        shape = found.shape if found is not None else None
        for arg in call.args:
            self.expr(arg, env, events)
        if found is None:
            self.report(call.line, f"{target.name} has no value {name}")
        elif shape is None:
            self.report(call.line, f'{call.name} carries no fields: write "{name}"')
        elif call.args:
            self.report(call.line, f"{call.name} names each field it is given")
        self.named_shape(shape, call.kwargs, call.line, env, events)
        if shape is not None:
            # Nothing can patch this value later, so each required field is given here.
            given = {name for name, _ in call.kwargs}
            for f in shape.fields:
                if f.name not in given and f.default is None and not optional(f.type):
                    self.report(call.line, f"{call.name} needs the field {f.name}")
        return t

    def convert(
        self, call: m.Call, target: m.Enum, types: list, named: dict
    ) -> m.TypeRef:
        """`T(x)`: x, a value of another enum, as a value of enum T. Every value of
        x's enum must be a value of T, and neither carries fields, which a conversion
        has no way to give."""
        if named or len(types) != 1:
            self.report(call.line, f"{target.name}(x) converts one enum value")
            return m.TypeRef(target.name, call.line, file=self.file)
        (t,) = types
        source = self.resolve(t)
        for enum in (target, source):
            if isinstance(enum, m.Enum) and enum.carries:
                self.report(
                    call.line,
                    f"{target.name}(x) cannot convert {enum.name}: its values carry fields",
                )
        if isinstance(source, m.Enum):
            have = {v.name for v in target.values}
            lacking = [v.name for v in source.values if v.name not in have]
            if lacking:
                self.report(
                    call.line,
                    f"{source.name} has values that {target.name} lacks: "
                    + ", ".join(lacking),
                )
        elif self.sort(t) is not None:
            self.report(
                call.line,
                f"{target.name}(x) converts an enum value, not {self.show(t)}",
            )
        return m.TypeRef(target.name, call.line, optional=optional(t), file=self.file)

    def converts(self, name: str) -> bool:
        """Whether a call of name converts a value to an enum."""
        decl = self.lookup(name)
        return decl is not None and isinstance(decl.obj, m.Enum)

    def build(
        self, call: m.Call, inp: m.Input, env: dict, events: bool
    ) -> m.TypeRef | None:
        """`T(x)` builds a value of input T from the fields of x, a record or a patch,
        and `T(name: value)` from the values given; it is missing when T is complete and
        a field that T requires has no value."""
        t = m.TypeRef(call.name, call.line, file=self.file)
        named = {name for name, _ in call.kwargs}
        may_miss = False
        for arg in call.args:
            at = self.expr(arg, env, events)
            may_miss = may_miss or optional(at)
            s = self.sort(at)
            if s is not None and not isinstance(s, (m.Input, m.Shape, tuple)):
                self.report(
                    call.line,
                    f"{call.name}(x) builds input {call.name} from a record or a "
                    f"patch, not {self.show(at)}",
                )
            elif isinstance(s, m.Input):
                self.same_record(call, inp, s)
            elif s is not None:
                self.copied(call, inp, arg, s, named, env, events)
        if len(call.args) > 1:
            self.report(
                call.line, f"{call.name}(x) builds input {call.name} from one value"
            )
        self.named_fields(t, call.kwargs, call.line, env, events)
        complete = not any(i.partial for i in self.projection(inp)[0])
        # A patch is missing where the value that it is built from is.
        return maybe(t, complete or may_miss)

    def same_record(self, call: m.Call, inp: m.Input, given: m.Input) -> None:
        """Check a patch x of `T(x)`: an input of the record that T projects, so each
        field that x sets is a field of that record, of the type that T has."""
        mine, theirs = self.projection(inp)[1], self.projection(given)[1]
        own, shape = self.shape_of(mine), self.shape_of(theirs)
        if own is not None and shape is not None and own is not shape:
            self.report(
                call.line,
                f"input {given.name} projects {sort_name(theirs)}, not {sort_name(mine)}",
            )

    def copied(
        self,
        call: m.Call,
        inp: m.Input,
        arg,
        source: object,
        named: set[str],
        env: dict,
        events: bool,
    ) -> None:
        """Check the fields that a record gives an input in `T(x)`: each as the line
        `T(f: x.f)` gives it, except that x itself may be missing, which leaves the
        input missing."""
        dest = self.fields_of_decl(inp)
        found = self.fields_of_decl(source)
        if dest is None or found is None:
            return
        defaults = self.defaulted(inp)
        declared = self.patch_fields(inp)
        for name, ft in dest[1].items():
            st = found[1].get(name)
            if st is None or name in named:
                continue
            read = m.field_of(arg, name, call.line)
            target = declared.get(name, ft)
            where = f"{call.name}.{name}"
            if not self.fits(read, st, target):
                self.report(
                    call.line, f"{where} is {self.show(target)}, not {self.show(st)}"
                )
                continue
            self.fit(where, read, target, call.line, env, events)
            if not self.presence or target.optional or name in defaults:
                continue
            missing = self.point(read, env, events)
            if missing is not None and missing == self.point(arg, env, events):
                # x itself may be missing, which leaves the input missing; the field may be missing only where x is not guarded, and so the field is not either.
                missing = written(read) if optional(st) else None
            if missing is not None:
                self.report(
                    call.line,
                    f"{where} is not optional and has no default, but "
                    f"`{missing}` may be missing",
                )

    def constructs(self, name: str) -> bool:
        """Whether a call of name builds a record: an entity, a struct, or a group."""
        decl = self.lookup(name)
        return self.group_of(name) is not None or (
            decl is not None and isinstance(decl.obj, m.Shape)
        )

    def define_type(self, define: m.AppDefine, file: str) -> m.TypeRef | None:
        """The type of a definition's body, read in the file that declares it."""
        key = (file, define.name)
        if key in self.results:
            return self.results[key]
        if key in self.inferring or key in self.cyclic:
            return None  # a definition that depends on itself, which is reported
        self.inferring.add(key)
        saved = self.scope, self.file, self.quiet, self.guarded
        self.scope, self.file, self.quiet = self.scopes[file], file, True
        self.guarded = frozenset()  # an event's guards do not reach a definition
        try:
            t = self.expr(define.expr, self.params(define.params))
        finally:
            self.scope, self.file, self.quiet, self.guarded = saved
            self.inferring.discard(key)
        self.results[key] = t
        return t

    # Decimal places (docs/language-reference.md §5.4)

    def fit(self, where: str, e, target: m.TypeRef, line: int, env: dict, events: bool):
        """Report a number e with more decimal places than target keeps, or an integer
        literal with more integer digits than it holds."""
        t, _ = self.unalias(target)
        if t is None or t.item is not None or t.name not in NUMBERS:
            return
        keeps = 0 if t.name == "int" else t.scale
        if keeps is None:
            return
        shown = "int" if t.name == "int" else f"decimal({t.precision}, {keeps})"
        if t.name == "decimal" and t.precision is not None:
            for value, digits in whole_literals(e):
                if digits > t.precision - keeps:
                    self.report(line, f"{value} does not fit {where}, which is {shown}")
        have = self.places(e, env, events)
        if have is None or have <= keeps:
            return
        if have == UNBOUNDED:
            value = "a division gives no fixed number of decimal places"
        else:
            value = f"the value has {int(have)} decimal places"
        self.report(
            line,
            f"{where} is {shown}, but {value}: round it with `round(..., {keeps})`",
        )

    def declared_places(self, t: m.TypeRef | None) -> float | None:
        """The decimal places of a value of type t; those of its items for a set or
        a list."""
        t, _ = self.unalias(t)
        if t is None:
            return None
        if t.item is not None:
            return self.declared_places(t.item)
        if t.name == "int":
            return 0
        return t.scale if t.name == "decimal" else None

    def places(self, e, env: dict, events: bool) -> float | None:
        """The most decimal places that the number e may have, or that the numbers in
        the collection e may have: UNBOUNDED after a division with no fixed count, None
        when unknown."""
        match e:
            case m.Int():
                return 0
            case m.Dec(text=text):
                return dec_places(text)
            case m.Path(names=(name,)) if isinstance(env.get(name), Bound):
                bound = env[name]
                if bound.value is None:
                    return bound.places
                if name in self.placing:
                    return None  # a binding that depends on itself
                self.placing.add(name)
                saved = self.ranged
                # The binding's expression reads the names where the binding stands, in the event's scope, and not where a construct rebinds them.
                outer = dict(env)
                for var, (_, _, before) in saved.items():
                    if before is UNBOUND:
                        outer.pop(var, None)
                    else:
                        outer[var] = before
                self.ranged = {}
                try:
                    return self.places(bound.value, outer, events)
                finally:
                    self.placing.discard(name)
                    self.ranged = saved
            case m.Path(names=(name,)) if name not in env and (
                found := self.bare_let(name)
            ):
                return self.result_places(*found)
            case m.Path(names=(name,)) if (
                name in self.ranged
                and name in env
                and env[name] is self.ranged[name][0]
            ):
                count = self.ranged[name][1]
                if count is not None:
                    return count
                return self.declared_places(self.quietly(e, env, events))
            case m.SetLit(items=()) | m.ListLit(items=()):
                return 0  # no item, so no decimal places
            case m.SetLit(items=items) | m.ListLit(items=items):
                return widest([self.places(x, env, events) for x in items])
            case m.SetFilter(collection=inner):
                return self.places(inner, env, events)
            case m.Path() | m.Select() | m.Index():
                return self.declared_places(self.quietly(e, env, events))
            case m.Neg(expr=a):
                return self.places(a, env, events)
            case m.Arith(op="/", left=a, right=b):
                k, have = tens(b), self.places(a, env, events)
                if k is None:
                    return UNBOUNDED
                return None if have is None else have + k
            case m.Arith(op=op, left=a, right=b):
                pa, pb = self.places(a, env, events), self.places(b, env, events)
                if pa is None or pb is None:
                    return None
                return pa + pb if op == "*" else max(pa, pb)
            case m.Coalesce(left=a, right=b) | m.If(then=a, otherwise=b):
                sides = [x for x in (a, b) if not isinstance(x, m.Absent)]
                return widest([self.places(x, env, events) for x in sides])
            case m.Sum(expr=inner, var=var, collection=collection):
                item = self.item_type(self.quietly(collection, env, events))
                count = self.places(collection, env, events)
                ranged = Bound(None, item, item, places=count)
                # As ranging records it, so that a `let` that the sum reads restores what the name stood for.
                saved = self.ranged.get(var)
                self.ranged[var] = (
                    ranged,
                    count,
                    saved[2] if saved is not None else env.get(var, UNBOUND),
                )
                try:
                    return self.places(inner, {**env, var: ranged}, events)
                finally:
                    if saved is None:
                        del self.ranged[var]
                    else:
                        self.ranged[var] = saved
            case m.Call(name=name, args=args) if name in BUILTINS and name not in env:
                if name in ("count", "length"):
                    return 0
                if name in ("min", "max"):
                    return widest([self.places(a, env, events) for a in args])
                if name == "set":
                    return self.places(args[0], env, events) if args else None
                match args:
                    case (x, m.Int(value=n)):  # round(x, n)
                        have = self.places(x, env, events)
                        return n if have is None else min(have, n)
                return None
            case m.Call(name=name):
                match self.lookup(name):
                    case Decl(kind="define", obj=m.AppDefine() as define, file=file):
                        return self.result_places(define, file)
                    case Decl(kind="host", obj=m.DescribedHost(type=t)):
                        return self.declared_places(t)
        return None

    def interface_only(
        self, name: str, define: m.AppDefine, file: str, line: int
    ) -> None:
        """A line that judges an event or a state reads no top-level `let` that
        holds what stands in an interface only, directly or through other `let`s."""
        if not self.judging:
            return
        what = self.shown_only(define, file, frozenset())
        if what is not None:
            self.report(
                line,
                f"{name} holds {what}, which stands in an interface; a line of an "
                "event or a state does not read it",
            )

    def shown_only(
        self, define: m.AppDefine, file: str, seen: frozenset[str]
    ) -> str | None:
        """What a top-level `let` holds that stands in an interface only, directly or
        through other `let`s: a quoted text with an insertion, `admitted`, or
        `contributes`. The search keeps its own stack, so a long chain of `let`s does
        not deepen the calls."""
        visited = set(seen)
        waiting: list[tuple[object, str]] = [(define.expr, file)]
        while waiting:
            node, at = waiting.pop()
            match node:
                case m.Template(parts=parts) if parts:
                    return "a quoted text with an insertion"
                case m.Admitted():
                    return "`admitted`"
                case m.Contributes():
                    return "`contributes`"
                case m.Call(name=name) | m.Path(names=(name, *_)):
                    decl = self.lookup(name, at)
                    if decl is not None and isinstance(decl.obj, m.AppDefine):
                        key = f"{decl.file}:{name}"
                        if key not in visited:
                            visited.add(key)
                            waiting.append((decl.obj.expr, decl.file))
            if isinstance(node, list | tuple):
                waiting.extend((child, at) for child in node)
            elif is_dataclass(node) and not isinstance(node, type):
                waiting.extend((getattr(node, f.name), at) for f in fields(node))
        return None

    def bare_let(self, name: str) -> tuple[m.AppDefine, str] | None:
        """The top-level `let` without parameters that a bare name reads, and its file."""
        match self.lookup(name):
            case Decl(kind="define", obj=m.AppDefine(params=()) as define, file=file):
                return define, file
        return None

    def result_places(self, define: m.AppDefine, file: str) -> float | None:
        """The decimal places of a definition's result, read in its own file."""
        key = (file, define.name)
        if key in self.define_places:
            return self.define_places[key]
        self.define_places[key] = None  # a definition that calls itself
        saved = self.scope, self.file, self.quiet, self.guarded, self.ranged
        self.scope, self.file, self.quiet = self.scopes[file], file, True
        self.guarded, self.ranged = frozenset(), {}
        try:
            found = self.places(define.expr, self.params(define.params), False)
        finally:
            self.scope, self.file, self.quiet, self.guarded, self.ranged = saved
        self.define_places[key] = found
        return found

    # Presence (docs/language-reference.md §5.3)

    def guards(self, e, env: dict) -> set[str]:
        """The keys of reads known present wherever condition e holds."""
        match e:
            case m.Exists(path=p):
                return self.keys(p, env)
            case m.Logic(op="and", items=items):
                return set().union(*(self.guards(item, env) for item in items))
            case m.Logic(items=items):
                return set.intersection(*[self.guards(item, env) for item in items])
            case m.Compare(op="==", left=a, right=b):
                return self.marks(a, env) | self.marks(b, env) | self.tests(a, b, env)
            case m.Compare(op=op, left=a, right=b) if op in MARKED_OPS:
                return self.marks(a, env) | self.marks(b, env)
            case m.Member(item=a, collection=b, negated=False):
                return self.marks(a, env) | self.marks(b, env)
        return set()

    def tests(self, a, b, env: dict) -> set[str]:
        """The keys that `a == b` establishes when one side is a text: the read on the
        other side, if an enum, is that value and has its fields."""
        found: set[str] = set()
        for read, text in ((a, b), (b, a)):
            if isinstance(text, m.Str):
                test = variant_key(expand(read, env), text.value)
                found |= {test} if test else set()
        return found

    def marks(self, e, env: dict) -> set[str]:
        """The keys that an operand marked `?` establishes: present wherever its
        comparison holds."""
        match e:
            case m.Path(marked=True) | m.Select(marked=True):
                return self.keys(e, env)
        return set()

    def absent(self, conditions, env: dict) -> set[str]:
        """The keys that conditions declare missing: present wherever they all fail."""
        found: set[str] = set()
        for e in conditions:
            match e:
                case m.Missing(path=p) | m.Not(expr=m.Exists(path=p)):
                    found |= self.keys(p, env)
                case (
                    m.Compare(op="!=", left=a, right=b)
                    | m.Not(expr=m.Compare(op="==", left=a, right=b))
                ):
                    found |= self.tests(a, b, env)
        return found

    def keys(self, e, env: dict) -> set[str]:
        """The keys of a read and of the reads it extends, and of the key of each
        lookup in it. A lookup `before.s[k]` also gives `after.s[k]` when the event's
        postconditions keep the records of s (§6)."""
        read = expand(e, env)
        found = prefixes(read)
        part = read
        while isinstance(part, (m.Select, m.Index)):
            if isinstance(part, m.Index):
                # A lookup finds a record only by a key that is present.
                at = part.key
                for value in at.items if isinstance(at, m.Keys) else (at,):
                    found |= self.keys(value, env)
            match part:
                case m.Index(base=m.Path(names=("before", s)), key=at, line=line) if (
                    s not in self.touched
                ):
                    after = key(m.Index(m.Path(("after", s), line), at, line))
                    found |= {after} if after else set()
            part = part.base
        return found

    def quietly(self, e, env: dict, events: bool) -> m.TypeRef | None:
        saved = self.quiet
        self.quiet = True
        try:
            return self.expr(e, env, events)
        finally:
            self.quiet = saved

    def never_missing(
        self, part: m.Expr, env: dict, events: bool, asked: bool = False
    ) -> bool:
        """Whether a read is never missing where the guards in force hold (§5.3). Only
        a parameter of the event, a host value, or a field of the struct, or a field
        read from one, is never missing, and only when it and each name that it
        extends has a required type that is no record: a required reference names a
        record that the state may not hold, and a field read through the reference is
        then missing too. A name that `let` binds to one read stands for that read.
        The check of waiting lines expands such a name of an event before it asks.
        Any other name that `let` binds counts as one that may be missing, whatever
        its type: a value that its expression reads may be.

        The report of `exists` asks with `asked`. The `let` name itself then answers,
        as its read answered where the `let` stands (`Bound.never`, `stands`), and a
        field of an enum value counts only under a test of that value."""
        if not isinstance(part, m.Path):
            return False
        head, first, named = part.names[0], 1, False
        if head in env:
            value = env[head]
            named = asked and isinstance(value, Bound) and value.never
            stated = isinstance(value, m.TypeRef) or named
            if isinstance(value, Bound) and named:
                # The type of the name under what the event establishes, as the
                # answer of the name is: a test of an enum value may give it.
                env = env | {head: replace(value, bare=value.type)}
        else:
            if head in self.scope.namespaces and len(part.names) > 1:
                # A host value read through its description, as `Source.floor`.
                head, first = f"{head}.{part.names[1]}", 2
            decl = self.lookup(head)
            named = (
                asked
                and decl is not None
                and decl.kind == "define"
                and self.stands(decl.obj, decl.file)  # type: ignore[arg-type]
            )
            stated = named or (
                decl is not None and decl.kind == "host" and decl.obj.params is None  # type: ignore[attr-defined]
            )
        if not stated:
            return False
        reads = [
            m.Path(part.names[:i], part.line) for i in range(first, len(part.names) + 1)
        ]
        saved = self.bare
        self.bare = True
        try:
            types = [self.quietly(read, env, events) for read in reads]
        finally:
            self.bare = saved
        if asked and not all(
            self.tested(base, t, read.names[-1], env)
            for base, t, read in zip(reads, types, reads[1:])
        ):
            return False
        # A `let` name answered where it stands: the guards there may differ from the
        # ones here, so only what the line reads from the name counts.
        return not any(
            t is None
            or t.optional
            or (isinstance(held := self.resolve(t), m.Shape) and held.is_entity)
            for t in (types[1:] if named else types)
        )

    def tested(self, base: m.Path, t: m.TypeRef | None, name: str, env: dict) -> bool:
        """Whether base, of type t, has the field `name` wherever the guards in force
        hold: a value of an enum has it only under a test of a value that carries
        it. Any other base has the fields of its type."""
        target = self.resolve(t)
        if not isinstance(target, m.Enum):
            return True
        at = expand(base, env)
        return any(
            variant_key(at, v.name) in self.guarded
            for v in target.values
            if v.shape is not None and any(f.name == name for f in v.shape.fields)
        )

    def stands(self, define: m.AppDefine, file: str) -> bool:
        """Whether a `let` name of a file is one read that is never missing, read in
        the file that declares it. A definition with parameters is no such name.

        A name may read a name that reads a name, in any order of the lines. So the
        names of such a chain are listed first and answered from its end: the depth
        of the calls then does not grow with the length of the chain."""
        chain: list[tuple[m.AppDefine, str]] = []
        listed: set[tuple[str, str]] = set()
        current: tuple[m.AppDefine, str] | None = (define, file)
        while current is not None:
            at = (current[1], current[0].name)
            if at in self.aliases or at in listed:
                break  # answered, or a name that reads itself, which is reported
            listed.add(at)
            chain.append(current)
            current = self.link(*current)
        for name, home in reversed(chain):
            at = (home, name.name)
            if at in self.aliases:
                continue
            self.aliases[at] = None
            saved = self.scope, self.file, self.guarded
            self.scope, self.file = self.scopes[home], home
            self.guarded = frozenset()  # an event's guards do not reach a definition
            try:
                found = not name.params and self.there(name.expr, {}, False)
            finally:
                self.scope, self.file, self.guarded = saved
            self.aliases[at] = found
        return bool(self.aliases.get((file, define.name)))

    def link(self, define: m.AppDefine, file: str) -> tuple[m.AppDefine, str] | None:
        """The `let` name of a file that the one read of a `let` name starts with,
        and the file that declares it, found as `never_missing` finds it."""
        if define.params or not isinstance(define.expr, m.Path):
            return None
        names = define.expr.names
        head = names[0]
        if head in self.scopes[file].namespaces and len(names) > 1:
            head = f"{head}.{names[1]}"
        decl = self.lookup(head, file)
        if decl is None or decl.kind != "define":
            return None
        return decl.obj, decl.file  # type: ignore[return-value]

    def there(self, read: m.Expr, env: dict, events: bool) -> bool:
        """Whether a read, as a line or a `let` writes it, is never missing, whatever
        the scope around establishes of the presence of the read or of a name that
        it extends. A test of the value of an enum stays in force, because it says
        which fields the value has. A name of the scope counts only when the attempt
        gives it (`self.given`) or when `let` binds it to one read that is never
        missing. So the variable of `some`, of `all`, of a filter, or of `sum` does
        not count, nor `value` in a refinement, nor a parameter of a definition: it
        may take a value that is missing."""
        if not isinstance(read, m.Path):
            return False
        head = read.names[0]
        if isinstance(env.get(head), m.TypeRef) and head not in self.given:
            return False
        saved = self.guarded
        root = expand(m.Path((head,), read.line), env)
        if isinstance(root, m.Path) and root.names[0] in self.rebound:
            # A `let` name of a read whose first name a construct around the line
            # binds anew: the guards in force name the new value by that spelling.
            self.guarded = frozenset()
        else:
            self.guarded = saved - {
                key(expand(m.Path(read.names[:i], read.line), env))
                for i in range(1, len(read.names) + 1)
            }
        try:
            return self.never_missing(read, env, events, asked=True)
        finally:
            self.guarded = saved

    def asked(self, e: m.Exists | m.Missing, env: dict, events: bool) -> None:
        """Report `exists p` or `missing p` where p is never missing (`there`): the
        first always holds, and the second never does. An interface element checks
        no presence: a value that its user has not chosen yet is missing."""
        read = e.path
        if self.presence and self.there(read, env, events):
            p = written(read)
            holds = "always holds" if isinstance(e, m.Exists) else "never holds"
            word = "exists" if isinstance(e, m.Exists) else "missing"
            self.report(e.line, f"`{word} {p}` {holds}: `{p}` is never missing")

    def marked(self, e, env: dict, events: bool) -> m.TypeRef | None:
        """A read marked `?`: its comparison is false when it is missing, so the
        comparison reads it as present."""
        read = replace(e, marked=False)
        t = self.expr(read, env, events)
        saved = self.guarded, self.bare
        self.guarded, self.bare = frozenset(), True
        try:
            unguarded = self.quietly(read, env, events)
        finally:
            self.guarded, self.bare = saved
        if not self.in_condition:
            self.report(e.line, "`?` only applies inside a condition")
        elif unguarded is not None and not unguarded.optional:
            self.report(e.line, f"`?` marks `{written(read)}`, which is never missing")
        return maybe(t, False)

    def item(self, kind: str, e, t: m.TypeRef | None, env: dict, events: bool) -> None:
        """Report an item of a set or list literal that is or may be missing."""
        if may_be_absent(e):
            self.report(e.line, f"an item of a {kind} cannot be absent")
        else:
            self.need(e, t, env, events)

    def need(self, e, t: m.TypeRef | None, env: dict, events: bool) -> None:
        """Report e, of type t, where a value must be present and e may be missing.
        The record that a defining line states is not read, so it need not be; its
        key is, since without it the line states no record."""
        if self.stated is not None and e is self.stated:
            for v in e.key.items if isinstance(e.key, m.Keys) else (e.key,):
                if (found := self.point(v, env, events)) is not None:
                    self.report(
                        e.line,
                        f"`{found}` may be missing, and the defining line then states "
                        f"no record: put the line under `when exists {found}:`",
                    )
            return
        if optional(t) and (found := self.point(e, env, events)) is not None:
            self.report(e.line, f"`{found}` may be missing: {guard_hint(e)}")

    def first_point(self, exprs, env: dict, events: bool) -> str | None:
        found = (self.point(e, env, events) for e in exprs)
        return next((p for p in found if p is not None), None)

    def point(self, e, env: dict, events: bool) -> str | None:
        """The first read in e, as written, that may be missing; None when no read is
        known to be one, as when a sort is unknown."""
        if not self.presence or not optional(self.quietly(e, env, events)):
            return None
        match e:
            case m.Path(names=names, line=line):
                for i in range(1, len(names) + 1):
                    part = m.Path(names[:i], line)
                    if optional(self.quietly(part, env, events)):
                        return written(part)
            case m.Select(base=base, names=names, line=line):
                found = self.point(base, env, events)
                if found is not None:
                    return found
                for i in range(1, len(names) + 1):
                    part = m.Select(base, names[:i], line)
                    if optional(self.quietly(part, env, events)):
                        return written(part)
            case m.Index(base=base):
                return self.point(base, env, events) or written(e)
            case m.Call(name=name, args=args) if name in BUILTINS and name not in env:
                return self.first_point(args, env, events)
            case m.Call(name=name, args=args) if self.constructs(name) or self.converts(
                name
            ):
                return self.first_point(args, env, events)
            case m.Call():
                return written(e)
            case m.Arith(left=a, right=b):
                return self.first_point((a, b), env, events)
            case m.With(base=base, patches=patches):
                return self.first_point((base, *patches), env, events)
            case m.Sum(expr=inner, var=var, collection=collection):
                item = self.item_type(self.quietly(collection, env, events))
                found = self.point(collection, env, events)
                if found is not None:
                    return found
                with self.binding(var):
                    return self.point(inner, {**env, var: item}, events)
            case m.Neg(expr=a) | m.Coalesce(right=a):
                return self.point(a, env, events)
            case m.If(condition=c, then=a, otherwise=b):
                with self.guarding(self.guards(c, env)):
                    found = self.point(a, env, events)
                found = found or self.point(b, env, events)
                # An `absent` branch makes the value missing without a read to name.
                if found is None and any(isinstance(x, m.Absent) for x in (a, b)):
                    return written(e)
                return found
        return None


def check(model: Model) -> list[Diagnostic]:
    return analyze(model)[0]


def _coded(scope, file: str) -> Iterator[tuple[str, str]]:
    """The code of each line of a `requires:` section, with the file that wrote it, under `when` too."""
    for c in scope:
        match c:
            case m.Require(code=code) | m.RequireAll(code=code):
                yield code.name, file
            case m.RequireWhen(constraints=inner):
                yield from _coded(inner, file)


def _actors(contract: m.AppContract | None) -> dict[str, str | None]:
    actors = contract.actors if contract is not None else ()
    return {name: parent for name, parent, _ in actors}


@dataclass(frozen=True)
class ImportStep:
    """A name that a file of a specification imports, with the descriptions it brings,
    parent first: those it names, or for a word those that hold it."""

    importer: str
    path: str  # as the import writes it
    target: str
    name: str
    line: int
    names_description: bool
    blocks: tuple[tuple[str, m.Describe], ...]


@dataclass(frozen=True)
class RuleImport:
    """`from "FILE" import rule "ID"` in a file of a specification."""

    importer: str
    path: str  # as the import writes it
    target: str
    id: str
    line: int


@dataclass
class InForce:
    """What the specification of an entry file holds: the states and events of its
    chain, and those its names reach through what their rules read. An import adds
    names and nothing else, so nothing else of a loaded file counts."""

    states: dict[int, m.State] = field(default_factory=dict)
    events: dict[int, m.AppEvent] = field(default_factory=dict)
    files: set[str] = field(default_factory=set)
    # The host values that a declaration in force reads, each with its file.
    hosts: dict[int, tuple[m.DescribedHost, str]] = field(default_factory=dict)
    # The host functions that a declaration in force reads, each with its file.
    functions: dict[int, tuple[m.DescribedHost, str]] = field(default_factory=dict)
    # The structs and the entities that the specification holds, each with its file.
    shapes: dict[int, tuple[m.Shape, str]] = field(default_factory=dict)


def in_force(checker: _Checker, scenarios: bool = False) -> InForce:
    """Walk the declarations of the entry's chain, and each declaration that a name in
    them denotes, in the scope of the file that writes the name. With `scenarios`, for a
    run of the entry's scenarios, also walk what they name: an imported event runs with
    what its rules read, and other commands read the file without it."""
    found = InForce()
    seen: set[int] = set()
    model = checker.model
    chain = checker.chain_files(model.entry)

    def qualified(name: str) -> list[str]:
        """A name that may be qualified, as `Shape.group`, `File.name`, or
        `File.Shape.group` is, and each name before one of its dots: the shape of a
        group gives the defaults of its fields."""
        parts = name.split(".")
        return [".".join(parts[: n + 1]) for n in range(len(parts))]

    def read(waiting: list[tuple[object, str, bool, frozenset[str]]]) -> None:
        """Read what waits, last first: a node of a declaration, or a name, each with
        the file that writes it and the local names around it, which denote no
        declaration. A name may denote a declaration that names another one, and so
        on. So what a node holds and what a name denotes wait in this list, and are
        not read by calls inside one another: the depth of the calls then does not
        grow with the length of such a chain."""
        while waiting:
            node, file, name, local = waiting.pop()
            if name:
                decl = checker.lookup(node, file)  # type: ignore[arg-type]
                if decl is not None and id(decl.obj) not in seen:
                    seen.add(id(decl.obj))
                    if isinstance(decl.obj, m.State):
                        found.states[id(decl.obj)] = decl.obj
                        found.files.add(decl.file)
                    elif isinstance(decl.obj, m.AppEvent):
                        found.events[id(decl.obj)] = decl.obj
                        found.files.add(decl.file)
                    elif isinstance(decl.obj, m.DescribedHost) and not decl.obj.params:
                        found.hosts[id(decl.obj)] = (decl.obj, decl.file)
                    elif isinstance(decl.obj, m.DescribedHost):
                        found.functions[id(decl.obj)] = (decl.obj, decl.file)
                    elif isinstance(decl.obj, m.Shape):
                        found.shapes[id(decl.obj)] = (decl.obj, decl.file)
                    elif isinstance(decl.obj, m.Enum):
                        # The fields of a value that carries them are fields too.
                        for value in decl.obj.values:
                            if value.shape is not None:
                                found.shapes[id(value.shape)] = (value.shape, decl.file)
                    waiting.append((decl.obj, decl.file, False, frozenset()))
                continue
            outer, local = local, local | _bound(node)
            names: list[str] = []
            match node:
                case m.Path(names=path) if path[0] not in local:
                    # before.s reads the state s, and before.Data.s the state Data.s.
                    if path[0] in ("before", "after") and path[1:]:
                        path = path[1:]
                    names = [path[0]]
                    if len(path) > 1:
                        names.append(f"{path[0]}.{path[1]}")
                case m.Call(name=called) | m.TypeRef(name=called):
                    names = qualified(called)
                case m.Input(source=source):
                    names = qualified(source)
                case m.Breaks(state=state):
                    # An event that breaks a section of a state names the state,
                    # so the other lines of the state bind it. It names the state
                    # alone: `Data.items` reads no declaration `Data` of the file.
                    names = [state]
            held: list[tuple[object, frozenset[str]]] = []
            if isinstance(node, list | tuple | set):
                held = [(item, local) for item in node]
            elif isinstance(node, dict):
                held = [(item, local) for item in node.values()]
            elif is_dataclass(node) and not isinstance(node, type):
                # The element under a description or an entry is the host's alone
                # (§7.4), so a name that only it reads is not in force.
                for each in fields(node):
                    if each.name == "served":
                        continue
                    around = local
                    if each.name == "collection":
                        # The name of a loop stands for its items, not in what gives them.
                        around = outer
                    elif each.name == "requires" and isinstance(node, m.Shape):
                        # A struct's rules read its fields by their names.
                        around = local | {f.name for f in node.fields}
                    elif each.name in ("refinement", "refinements") and isinstance(
                        node, m.AppField | m.Input | m.AppEvent
                    ):
                        # A refinement names the value that it refines `value`.
                        around = local | {"value"}
                    held.append((getattr(node, each.name), around))
            # The names of a node are read before what it holds, each in its order.
            waiting.extend(
                (item, file, False, around) for item, around in reversed(held)
            )
            waiting.extend((each, file, True, local) for each in reversed(names))

    def declared(name: str, file: str) -> None:
        read([(name, file, True, frozenset())])

    def walk(node: object, file: str) -> None:
        read([(node, file, False, frozenset())])

    for path in chain:
        source = model.files[path]
        found.files.add(path)
        for shape in source.shapes:
            found.shapes[id(shape)] = (shape, path)
        for enum in source.enums:
            for value in enum.values:
                if value.shape is not None:
                    found.shapes[id(value.shape)] = (value.shape, path)
        for items in (
            source.aliases,
            source.enums,
            source.shapes,
            source.inputs,
            source.defines,
            source.elements,
        ):
            walk(items, path)
        for state in source.states:
            seen.add(id(state))
            found.states[id(state)] = state
            walk(state, path)
        for event in source.events:
            seen.add(id(event))
            found.events[id(event)] = event
            walk(event, path)
        if source.contract is not None:
            for name, _ in source.contract.events:
                declared(name, path)
    if scenarios:
        entry = model.files[model.entry]
        walk(entry.givens, model.entry)
        walk(entry.scenarios, model.entry)
    return found


def _bound(node: object) -> frozenset[str]:
    """The local names that a node binds for what it holds: the parameters, the
    `let` names, and the response fields of an event, the parameters of a
    definition, the name of a loop, the parameters of an interface element, the
    `let` names of its block, and the names of `on refused CODE(names):`."""
    match node:
        case m.AppEvent(params=params, bindings=bindings, returns=returns):
            return frozenset(
                [n for n, _ in params]
                + [b.name for b in bindings]
                + [r.name for r in returns]
            )
        case m.AppDefine(params=params) if params:
            return frozenset(n for n, _ in params)
        case m.Quant(var=var) | m.SetFilter(var=var) | m.Sum(var=var):
            return frozenset([var])
        case m.RequireAll(var=var) | m.CondAll(var=var) | m.EffectAll(var=var):
            return frozenset([var])
        case m.UiDecl(params=params):
            return frozenset(n for n, _ in params)
        case m.UiReaction(names=names) | m.Reaction(names=names):
            return frozenset(names)
        case tuple() if any(
            isinstance(item, tuple) and item[:1] == ("bindings",) for item in node
        ):
            # The `let` names of an element's block, which its other lines read.
            return frozenset(
                b.name
                for item in node
                if isinstance(item, tuple) and item[:1] == ("bindings",)
                for b in item[1]
            )
    return frozenset()


@dataclass
class RuleRun:
    """Rules, each with its tree, and the facts they run over."""

    rules: list[Rule]
    trees: list[RuleTree]
    relations: dict[str, list[tuple]]
    places: dict[int, tuple[str, int]]


def rule_run(checker: _Checker) -> RuleRun:
    """The rules that bind the entry, over the elements of its specification."""
    kept, places = _brought(checker, checker.model.entry)
    trees = [tree for tree in checker.rules.found if tree.rule.place in places]
    return _run_of(checker, trees, kept)


def brought_places(checker: _Checker, path: str) -> set[tuple[str, int]]:
    """The descriptions, by file and line, that a file's specification brings."""
    return _brought(checker, path)[1]


def project_rule_runs(checker: _Checker, files: list[str]) -> list[RuleRun]:
    """The rules that bind any of files, whose checker has read them all. A description's
    rules run over the elements of the files whose specification brings the description,
    so descriptions that those files bring alike share a run."""
    over: dict[tuple[str, int], set[int]] = {}
    for file in files:
        kept, places = _brought(checker, file)
        for place in places:
            over.setdefault(place, set()).update(kept)
    runs: dict[frozenset[int], list[RuleTree]] = {}
    for tree in checker.rules.found:
        if tree.rule.place in over:
            runs.setdefault(frozenset(over[tree.rule.place]), []).append(tree)
    return [_run_of(checker, trees, set(kept)) for kept, trees in runs.items()]


def _brought(checker: _Checker, path: str) -> tuple[set[int], set[tuple[str, int]]]:
    """What a file's specification brings. The elements are those its files write or
    name, with every element that those write or name, and the events are those that
    its chain declares. The descriptions, by file and
    line, are those on its chain, and those that a file of the specification brings by
    naming them or one of their words."""
    model, facts = checker.model, checker.facts
    chain = checker.chain_files(path)
    kept = {i for i, (file, _) in facts.places.items() if file in chain}
    under = checker.served.under
    for step in checker.import_steps(path):
        if (step.target, step.name) in facts.declared:
            kept.add(facts.declared[(step.target, step.name)])
        # What is written under an imported description or term (§10.5): the element
        # of the term, or of the description and of each of its entries.
        for file, block in step.blocks:
            entries = (*block.hosts, *block.actions)
            lines = (
                [block.line, *(entry.line for entry in entries)]
                if step.names_description
                else [entry.line for entry in entries if entry.name == step.name]
            )
            kept.update(under[file, at] for at in lines if (file, at) in under)
    reached = facts.reached()
    while True:
        more = {child for child, parent in reached if parent in kept} - kept
        if not more:
            break
        kept |= more
    places: set[tuple[str, int]] = set()

    def bind(file: str, block: m.Describe) -> None:
        places.add((file, block.line))
        for parent_file, parent in checker.parents_of(file, block):
            places.add((parent_file, parent.line))

    for reader in {*chain, *(facts.places[i][0] for i in kept)}:
        for file in checker.chain_files(reader):
            for block in model.files[file].describes:
                bind(file, block)
        for step in checker.import_steps(reader):
            places.update((file, block.line) for file, block in step.blocks)
    return kept, places


def _run_of(checker: _Checker, trees: list[RuleTree], kept: set[int]) -> RuleRun:
    """These rules over the facts of these elements."""
    facts = checker.facts
    rules = [tree.rule for tree in trees]
    return RuleRun(rules, trees, facts.relations(kept), facts.places)


def analyze(model: Model) -> tuple[list[Diagnostic], _Checker]:
    """Check `model`; also return the checker, whose resolution of names and types
    `Schema` (vard.schema) reuses. A check that passes Python's recursion
    limit is a `CompileError`, as a file that does not parse is."""
    checker = _Checker(model)
    try:
        return checker.run(), checker
    except RecursionError:
        raise too_deep(checker.file or model.entry) from None


def too_deep(file: str) -> CompileError:
    """The error for a file whose check passes Python's recursion limit, at its first
    line. The checker reads a `let` name where a line reads it, a type inside a type,
    and a description that a file imports with those that its file imports, by calls
    inside one another."""
    return CompileError(
        file,
        1,
        "checking this file passes Python's limit of "
        f"{sys.getrecursionlimit()} nested calls: a line reads a `let` name through "
        "too many others, a type nests too deep, or a file imports a description "
        "through too many others",
    )


def _numbered(keys: dict[int, str], declaration: object, name: str) -> str:
    """The key of a declaration: its name, numbered when another declaration took that
    name first."""
    key = keys.get(id(declaration))
    if key is None:
        key = name
        count = 1
        while key in keys.values():
            count += 1
            key = f"{name}#{count}"
        keys[id(declaration)] = key
    return key


def _written_bool(t: m.TypeRef) -> bool:
    """Whether a slot's type is written `bool`, and not `bool?` or `partial bool`."""
    return t.name == "bool" and not t.optional and not t.partial


def _holds_elements(t: m.TypeRef, kinds: set[str]) -> bool:
    """Whether a slot of type t holds elements: `element`, or an element of the
    description, alone, in a list, or as an option."""
    for option in t.options or (t,):
        option = bare(option)
        for o in option.options or (option,):
            if o.name == "element" or o.name in kinds:
                return True
    return False
