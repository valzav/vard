"""The typed tree of the rules of descriptions (docs/language-reference.md §9), and the pass that gives it.

One `requires` line of an element or of a description is one rule. A rule holds for each element of its kind, or for each event, or, as a line of a description outside `all`, for the model as a whole; `all` binds a name beside it, an element or a field of a slot. A finding stands wherever the conditions of the `when` and `where` lines above the rule hold and the rule's own condition does not.

A slot that holds one field may be written `if C then F else G`, and then holds F or G. A slot that holds a text has a value where a quoted text gives it (vard.interface); a text that is written otherwise is set and has no value, so no comparison holds for it. A condition holds when some choice of a value for each such slot that it compares makes it hold (`Choice`); an unset slot is chosen as "", which no comparison holds for. The conditions above a rule share one choice. `not` keeps the choice of the condition around it.

The pass gives the problems of a rule to the function that its caller names. vard.rule_evaluator reads the tree.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from vard import model as m

if TYPE_CHECKING:
    from vard.application import Decl, _Checker

# What a rule cannot use yet, by the class of an expression, for its message.
FORMS: dict[type, str] = {
    m.Compare: "this comparison",
    m.Call: "a call",
    m.Str: "a text",
    m.Template: "a text",
    m.Int: "a number",
    m.Dec: "a number",
    m.Bool: "`true` or `false`",
    m.ListLit: "a list",
    m.Select: "a field of a value",
    m.IsKind: "`is`",
}

FIELD_TYPES = {"data_ref", "value"}  # the slot types whose value can name a field
COMPARED = FIELD_TYPES | {"text"}  # the slot types whose value a rule compares
SORTS = {"element": "an element", "field": "a field", "text": "a text"}
E = "E"  # the name of what a rule holds for: an element of its kind, or an event


@dataclass(frozen=True)
class Bound:
    """A name that the rule binds: what it holds for, an element of `all` or `some`, or a field of `all f in SLOT`."""

    var: str


@dataclass(frozen=True)
class Chosen:
    """The value that is chosen for a slot of an element that holds one field or one text."""

    owner: str
    slot: str


Term = Bound | Chosen


@dataclass(frozen=True)
class All:
    items: tuple[Cond, ...]


@dataclass(frozen=True)
class Any:
    items: tuple[Cond, ...]


@dataclass(frozen=True)
class Not:
    of: Cond


@dataclass(frozen=True)
class IsSet:
    """A slot of an element is set, or with `negated` unset: `exists`, `missing`, and `nonempty`."""

    owner: str
    slot: str
    negated: bool = False


@dataclass(frozen=True)
class Holds:
    """A slot of fields of an element holds a field: `in`, and `not in` with `negated`."""

    owner: str
    slot: str
    value: Term
    negated: bool


@dataclass(frozen=True)
class Same:
    """`==` of two elements, two fields, or two texts, and `!=` with `negated`. A value that is chosen for an unset slot equals nothing and differs from nothing."""

    left: Term
    right: Term
    negated: bool


@dataclass(frozen=True)
class Some:
    """Some element of a kind, inside what the rule holds for or, for a rule of a description, in the model, for which `where` holds."""

    var: str
    kind: str
    inside: bool
    where: Cond | None


@dataclass(frozen=True)
class Choice:
    """Some choice of a value for each of the slots, each an element's name and a slot, makes the condition hold."""

    slots: tuple[tuple[str, str], ...]
    of: Cond


@dataclass(frozen=True)
class EventHas:
    """A relation of the facts of events holds a key for the event: an action among `e.effects`, a state among `e.states`, the actor of `e.actor`, or the name of the event. With `key` None, it holds any."""

    relation: str
    var: str
    key: str | None
    negated: bool = False


Cond = All | Any | Not | IsSet | Holds | Same | Some | Choice | EventHas


@dataclass(frozen=True)
class Over:
    """What `all` binds beside what the rule holds for: each element of a kind, inside it or in the model, or each field of a slot of fields of an element."""

    var: str
    kind: str | None = None
    inside: bool = False
    owner: str | None = None
    slot: str | None = None


@dataclass(frozen=True)
class Rule:
    """One `requires` line: the description and the code that its findings report, the code's message, and the line. witness_kind names the kind of an `all` over elements, whose witness is the failing element."""

    number: int
    description: str
    code: str
    message: str | None
    line: int
    # The file and line of the description, where a problem says the rule did not run.
    place: tuple[str, int]
    witness_kind: str | None = None


@dataclass(frozen=True)
class RuleTree:
    """A rule as the evaluator reads it. It holds for each element of `kind`, for each event with `events`, and else once. `over` are the names that `all` binds, `scope` the conditions above the rule, and `condition` its own. A finding stands at what the rule holds for with `at`, and else at the description; `witness` names what the finding shows, and `shown` says that it is an element."""

    rule: Rule
    kind: str | None
    events: bool
    over: tuple[Over, ...]
    scope: Cond
    condition: Cond
    at: bool
    witness: str | None
    shown: bool


@dataclass(frozen=True)
class Deferral:
    """A rule that a check of one file does not run, since it needs the project."""

    description: str
    code: str
    place: tuple[str, int]


class Unsupported(Exception):
    """A part of a rule that the check has reported."""


class Deferred(Unsupported):
    """A rule of a root of the project that names a term of another file of the project, as `Vault.write_section`: only a project check reads those files (§10.4)."""


@dataclass(frozen=True)
class _Name:
    """A name that a rule binds: a field of a slot of fields, an element of the kind `element`, the event of `all e: event`, or, under the key of an element and a slot, the value that is chosen for the slot."""

    var: str
    element: m.Element | None = None
    event: bool = False
    over: Over | None = None
    chosen: tuple[str, str] | None = None


@dataclass(frozen=True)
class _Context:
    """Where a rule line stands: the kind of the element that it holds for, or None for a line of a description outside `all`; its description's place; the element whose slots its bare names read, or None in a description's own rules; the description's words and codes; whether `some` and `all` range over the whole model; the conditions of the `when` and `where` lines above it, with the slots that they choose; the names that `all` and `some` bind; and the slot reads that the conditions above establish as set."""

    kind: str | None
    place: tuple[str, int]
    element: m.Element | None
    words: dict[str, m.Element]
    codes: dict[str, m.DescribedCode]
    whole_model: bool = False
    scope: tuple[Choice, ...] = ()
    names: dict[str, _Name] = field(default_factory=dict)
    guarded: frozenset[str] = frozenset()
    events: bool = False  # the rule holds for each event, under `all e: event`


class RuleTrees:
    """The rules of every description that a check reads, each as a tree. `report` takes each problem of a rule: its line and its message."""

    def __init__(self, checker: _Checker, report: Callable[[int, str], None]):
        self.c = checker
        self.said = report
        self.found: list[RuleTree] = []
        self.variables = 0
        # The rules that need the project, and, in a project check, the problems of the rules over events, which only the project's reading can report.
        self.deferred: list[Deferral] = []
        self.surfaced: list[tuple[str, int, str]] = []
        self.over_events = False

    def report(self, line: int, message: str) -> None:
        self.said(line, message)
        if self.over_events and self.c.model.listed:
            self.surfaced.append((self.c.file, line, message))

    def element(self, block: m.Describe, element: m.Element, every: m.Describe) -> None:
        """The rules of an element that a description declares, read with the words of the description as merged with its bases: the element's own slots, inherited ones included, the kinds a rule ranges over, and the codes."""
        words = {e.name: e for e in every.elements}
        merged = words.get(element.name, element)
        context = _Context(
            self.c.kind_key(merged),
            (self.c.file, block.line),
            merged,
            words,
            {c.name: c for c in every.codes},
        )
        for constraint in element.requires:
            self.constraint(block.name, constraint, context)

    def description(self, block: m.Describe, every: m.Describe) -> None:
        """The rules of a description itself, read with its words as merged with its bases: `all p: KIND:` holds for every element of the kind in the model, and `some` ranges over the whole model."""
        context = _Context(
            None,
            (self.c.file, block.line),
            None,
            {e.name: e for e in every.elements},
            {c.name: c for c in every.codes},
            whole_model=True,
        )
        for constraint in block.requires:
            self.constraint(block.name, constraint, context)

    def constraint(
        self, description: str, constraint: m.Constraint, context: _Context
    ) -> None:
        match constraint:
            case m.RequireWhen(condition=condition, constraints=inner):
                self.unequal(condition, context, context.guarded, _elements(context))
                scope = context.scope
                try:
                    scope = (*scope, self.chosen(condition, context))
                except Unsupported:
                    pass  # a condition that the check has reported binds nothing
                guarded = context.guarded | _set(condition)
                nested = replace(context, scope=scope, guarded=guarded)
                for c in inner:
                    self.constraint(description, c, nested)
            case m.Require(expr=expr, code=code, line=line):
                self.rule(description, (expr,), code, line, context)
            case m.RequireAll() as every:
                self.every(description, every, context)

    def every(self, description: str, every: m.RequireAll, context: _Context) -> None:
        """`all f in SLOT [where C]: ... else CODE` over a slot of fields, `all e: KIND [where C]: ... else CODE` over the elements inside, or, in a description's own rules, `all e: event [where C]: ... else CODE` over the events of the model."""
        if every.of_kind == "event":
            self.over_events = True
            try:
                self.events(description, every, context)
            finally:
                self.over_events = False
            return
        try:
            if every.of_kind is not None and context.kind is None:
                # A description's `all`: the rule holds for each element of the kind in the model.
                element = self.word(every.of_kind, every.line, context)
                name = _Name(E, element)
                context = replace(context, kind=self.c.kind_key(element))
            elif every.of_kind is not None:
                name = self.inner(every.of_kind, every.line, context)
            else:
                assert every.collection is not None
                owner, slot = self.fields(every.collection, context, "`all`")
                self.variables += 1
                var = f"V{self.variables}"
                name = _Name(var, over=Over(var, owner=owner, slot=slot))
            inner = replace(
                context,
                names={**context.names, every.var: name},
                guarded=_rebound(context.guarded, every.var),
            )
            owner = every.var if name.element is not None else None
            if every.where is not None:
                self.unequal(every.where, inner, inner.guarded, _elements(inner))
                where = self.chosen(every.where, inner, owner)
                guarded = inner.guarded | _set(every.where)
                inner = replace(inner, scope=(*context.scope, where), guarded=guarded)
        except Unsupported:
            return
        if name.var == E:
            witness, kind = None, None  # the finding stands at the failing element
        elif name.element is None:
            witness, kind = every.var, None
        else:
            witness, kind = every.var, name.element.name
        self.rule(
            description,
            every.predicates,
            every.code,
            every.line,
            inner,
            witness,
            kind,
            owner,
        )

    def events(self, description: str, every: m.RequireAll, context: _Context) -> None:
        """`all e: event [where C]: ... else CODE`: a finding at each event where C holds and a line does not. Its lines read `e.actor`, `e.effects`, and `e.states`, and compare `e` with a named event."""
        if context.kind is not None or context.events:
            self.report(
                every.line,
                "`all e: event` stands in a description's own `requires:`, outside "
                "any other `all`",
            )
            return
        inner = replace(
            context,
            names={**context.names, every.var: _Name(E, event=True)},
            guarded=_rebound(context.guarded, every.var),
            events=True,
        )
        try:
            if every.where is not None:
                where = Choice((), self.holds(every.where, inner))
                inner = replace(inner, scope=(*context.scope, where))
        except Deferred:
            self.deferred.append(Deferral(description, every.code.name, context.place))
            return
        except Unsupported:
            return
        self.rule(description, every.predicates, every.code, every.line, inner)

    def event_holds(self, e: m.Expr, context: _Context) -> Cond | None:
        """Where e holds, for a condition on the event that `all e: event` binds; None for `and`, `or`, and `not`, which combine such conditions."""
        match e:
            case m.Logic() | m.Not():
                return None
            case m.Member(item=item, collection=collection, negated=negated):
                var, relation, kind = self.event_set(collection, context)
                key = self.named(item, kind, context)
                return EventHas(relation, var, key, negated)
            case m.Nonempty(expr=collection):
                var, relation, _ = self.event_set(collection, context)
                return EventHas(relation, var, None)
            case m.Compare(op="==" | "!=" as op, left=left, right=right):
                for a, b in ((left, right), (right, left)):
                    var = self.event_of(a, context, "actor")
                    if var is not None and isinstance(b, m.Str):
                        return EventHas("event_actor", var, b.value, op == "!=")
                    var = self.event_of(a, context, None)
                    other = self.event_of(b, context, None)
                    if var is not None and other is not None:
                        return Same(Bound(var), Bound(other), op == "!=")
                    if var is not None and isinstance(b, m.Path):
                        key = self.named(b, "event", context)
                        return EventHas("event", var, key, op == "!=")
        self.report(
            getattr(e, "line", 0),
            'a rule over events tests `e.actor == "ACTOR"`, `X in e.effects`, '
            "`X in e.states`, `nonempty e.states`, and `e == EVENT`",
        )
        raise Unsupported

    def event_of(self, e: m.Expr, context: _Context, part: str | None) -> str | None:
        """The name of the event that e is, as `e`, or whose field it reads, as `e.actor`; None when e is not that."""
        if not isinstance(e, m.Path) or e.marked:
            return None
        bound = context.names.get(e.names[0])
        if bound is None or not bound.event:
            return None
        if e.names[1:] == ((part,) if part else ()):
            return bound.var
        if len(e.names) == 2 and e.names[1] not in ("actor", "effects", "states"):
            self.report(
                e.line,
                f"an event has `actor`, `effects`, and `states`, not {e.names[1]}",
            )
            raise Unsupported
        return None

    def event_set(self, e: m.Expr, context: _Context) -> tuple[str, str, str]:
        """The name of the event, the relation, and the kind of declaration of the names in `e.effects`, the actions that its `effects:` names, or `e.states`, the states that its defining lines state."""
        for part, relation, kind in (
            ("effects", "event_effect", "action"),
            ("states", "event_state", "state"),
        ):
            var = self.event_of(e, context, part)
            if var is not None:
                return var, relation, kind
        self.report(
            getattr(e, "line", 0),
            "a rule over events tests membership in `e.effects` or `e.states`",
        )
        raise Unsupported

    def named(self, e: m.Expr, kind: str, context: _Context) -> str:
        """The key of the declaration of this kind that e names, as the facts give it. In a project check, the rules of a root also read `D.NAME` for the first description D of each listed file (§10.4); in a check of one file, such a name defers the rule to the project."""
        what = {"action": "an action", "state": "a state", "event": "an event"}[kind]
        if not isinstance(e, m.Path) or e.marked:
            self.report(getattr(e, "line", 0), f"a rule over events names {what} here")
            raise Unsupported
        written = ".".join(e.names)
        if e.names[0] in context.names:
            self.report(
                e.line,
                f"{e.names[0]} is the event that `all` binds here; this names {what}",
            )
            raise Unsupported
        decl = self.c.lookup(written)
        if decl is None and len(e.names) == 2:
            decl = self.listed(e.names[0], e.names[1], e.line)
        if decl is None:
            self.report(e.line, f"{written} is no declaration that this rule sees")
            raise Unsupported
        if decl.kind != kind:
            self.report(e.line, f"{written} is no {what.split()[1]}; this names {what}")
            raise Unsupported
        return self.c.term_key(decl)

    def listed(self, head: str, name: str, line: int) -> Decl | None:
        """A name of a file of the project, qualified by the file's first description, which a rule of a root of the project reads (§10.4)."""
        model = self.c.model
        roots = model.project.root_files
        if not any(
            os.path.isfile(root) and os.path.samefile(self.c.file, root)
            for root in roots
        ):
            return None
        if not model.listed:
            if head in self.c.scope.namespaces:
                return None
            raise Deferred
        heads: dict[str, list[str]] = {}
        for path in model.listed:
            describes = model.files[path].describes
            if describes:
                heads.setdefault(describes[0].name, []).append(path)
        paths = heads.get(head, [])
        if len(paths) > 1:
            files = " and ".join(paths)
            self.report(line, f"{head} is the first description of both {files}")
            return None
        if not paths:
            return None
        return self.c.own[paths[0]].namespaces[head].names.get(name)

    def rule(
        self,
        description: str,
        exprs: tuple[m.Expr, ...],
        code: m.CodeRef,
        line: int,
        context: _Context,
        witness: str | None = None,
        witness_kind: str | None = None,
        owner: str | None = None,
    ) -> None:
        """A finding wherever the conditions above hold and the conjunction of exprs does not: where no choice of the fields that its slots hold makes it hold. owner is an element that an `all` binds, whose slots the exprs read too."""
        declared = context.codes.get(code.name)
        if declared is None:
            self.report(
                code.line, f"{code.name} is not a code of {description} or its bases"
            )
        if code.args:
            self.report(
                code.line,
                "a rule's code takes no arguments; the failing item of `all` is its "
                "witness",
            )
        condition = m.Logic("and", exprs, line)
        self.unequal(condition, context, context.guarded, _elements(context))
        try:
            world = self.world(condition, context, owner)
            inner = replace(context, names={**context.names, **world})
            held = Choice(_slots(world), self.holds(condition, inner))
        except Deferred:
            self.deferred.append(Deferral(description, code.name, context.place))
            return
        except Unsupported:
            return
        if declared is None or code.args:
            return
        number = len(self.found) + 1
        over = tuple(n.over for n in context.names.values() if n.over is not None)
        scope = Choice(
            tuple(dict.fromkeys(key for part in context.scope for key in part.slots)),
            All(tuple(part.of for part in context.scope)),
        )
        bound = context.names.get(witness) if witness is not None else None
        self.found.append(
            RuleTree(
                Rule(
                    number,
                    description,
                    code.name,
                    declared.message,
                    line,
                    context.place,
                    witness_kind,
                ),
                context.kind,
                context.events,
                over,
                scope,
                held,
                # A line of a description outside `all` holds for no element: its finding stands at the description.
                context.kind is not None or context.events,
                None if bound is None else bound.var,
                bound is not None and bound.element is not None,
            )
        )

    def unequal(
        self,
        e: m.Expr | None,
        context: _Context,
        guarded: frozenset[str],
        bound: dict[str, m.Element | None],
    ) -> None:
        """Report each `!=` with a slot that may be unset where no `exists` guards it: a comparison with an unset slot is false, so `!=` would pass it silently (§9.3). guarded holds the slot reads known set here; bound the elements that names bind."""
        match e:
            case m.Logic(op="and", items=items):
                inner = guarded | set().union(*(_set(item) for item in items))
                for item in items:
                    self.unequal(item, context, inner, bound)
            case m.Logic(items=items):
                for item in items:
                    others = [_unset(o) for o in items if o is not item]
                    self.unequal(item, context, guarded | set().union(*others), bound)
            case m.Not(expr=inner):
                self.unequal(inner, context, guarded, bound)
            case m.Quant(var=var, of_kind=of_kind, where=where) if of_kind is not None:
                element = context.words.get(of_kind)
                if element is None:
                    decl = self.c.lookup(of_kind)
                    element = decl.obj if decl is not None else None
                if not isinstance(element, m.Element):
                    element = None
                kept = _rebound(guarded, var)
                self.unequal(where, context, kept, {**bound, var: element})
            case m.Compare(op="!=", left=a, right=b):
                for operand in (a, b):
                    read = self.optional_read(operand, context, bound)
                    if read is not None and read not in guarded:
                        self.report(
                            e.line,
                            f"`!=` reads `{read}`, which may be unset; write "
                            f"`exists {read} and ...` or `missing {read} or ...`",
                        )

    def optional_read(
        self, e: m.Expr, context: _Context, bound: dict[str, m.Element | None]
    ) -> str | None:
        """How e is written when it reads a slot that holds one value and may be unset, as `writes: data_ref?` does."""
        if not isinstance(e, m.Path) or len(e.names) not in (1, 2):
            return None
        if len(e.names) == 1:
            if e.names[0] in bound:
                return None
            element = context.element
        else:
            element = bound.get(e.names[0])
        slot = (
            next((s for s in element.slots if s.name == e.names[-1]), None)
            if element
            else None
        )
        if slot is None or not slot.type.optional or _is_list(slot):
            return None
        return _written(e)

    # Conditions

    def holds(self, e: m.Expr, context: _Context) -> Cond:
        if context.events:
            found = self.event_holds(e, context)
            if found is not None:
                return found
        match e:
            case m.Logic(op="and", items=items):
                return All(tuple(self.holds(item, context) for item in items))
            case m.Logic(items=items):
                return Any(tuple(self.holds(item, context) for item in items))
            case m.Not(expr=inner):
                return Not(self.holds(inner, context))
            case m.Exists(path=path) | m.Missing(path=path):
                owner, slot = self.slot(path, context)
                if _is_list(slot):
                    self.report(
                        e.line,
                        f"slot {slot.name} holds a list, which is never missing; "
                        f"write `nonempty {_written(path)}`",
                    )
                    raise Unsupported
                return IsSet(owner, slot.name, isinstance(e, m.Missing))
            case m.Nonempty(expr=path):
                owner, slot = self.slot(path, context)
                if not _is_list(slot):
                    self.report(
                        e.line,
                        f"`nonempty` takes a slot that holds a list; {slot.name} "
                        "holds one value, so write `exists`",
                    )
                    raise Unsupported
                return IsSet(owner, slot.name)
            case m.Member(item=item, collection=collection, negated=negated):
                value, _ = self.term(item, context, "`in`", ("field",))
                owner, slot = self.fields(collection, context, "`in`")
                return Holds(owner, slot, value, negated)
            case m.Compare(op="==" | "!=" as op, left=left, right=right):
                a, left_sort = self.term(left, context, f"`{op}`")
                b, right_sort = self.term(right, context, f"`{op}`")
                if left_sort != right_sort:
                    self.report(
                        e.line,
                        f"`{op}` in a rule compares two elements, two fields, or two "
                        f"texts, not {SORTS[left_sort]} and {SORTS[right_sort]}",
                    )
                    raise Unsupported
                return Same(a, b, op == "!=")
            case m.Quant(var=var, of_kind=of_kind, where=where):
                if of_kind is None:
                    self.report(
                        e.line,
                        "`some` in a rule ranges over a kind of element, as "
                        "`some(e: field where ...)`",
                    )
                    raise Unsupported
                name = self.inner(of_kind, e.line, context)
                assert name.over is not None and name.over.kind is not None
                inner = replace(context, names={**context.names, var: name})
                found = None if where is None else self.chosen(where, inner, var)
                return Some(name.var, name.over.kind, name.over.inside, found)
        what = FORMS.get(type(e), "this expression")
        self.report(getattr(e, "line", 0), f"a rule cannot use {what} yet")
        raise Unsupported

    def chosen(self, e: m.Expr, context: _Context, owner: str | None = None) -> Choice:
        """Where e holds for some choice of the fields that the slots it reads hold: those of the rule's element and of the element that owner names."""
        world = self.world(e, context, owner)
        inner = replace(context, names={**context.names, **world})
        return Choice(_slots(world), self.holds(e, inner))

    def world(
        self, e: m.Expr, context: _Context, owner: str | None = None
    ) -> dict[str, _Name]:
        """One choice of field for each slot that e compares and that no condition around it has chosen: a slot of the rule's element, or of the element that owner names."""
        found: dict[str, _Name] = {}
        if context.events:
            return found  # a rule over events reads no slot
        for path in _compared(e):
            own = len(path.names) == 1 and path.names[0] not in context.names
            named = len(path.names) == 2 and path.names[0] == owner
            if not own and not (owner is not None and named):
                continue
            try:
                held, slot = self.slot(path, context)
            except Unsupported:
                continue
            if _is_list(slot) or slot.type.name not in COMPARED:
                continue
            key = f"{held}:{slot.name}"
            if key in found or key in context.names:
                continue
            found[key] = _Name(key, chosen=(held, slot.name))
        return found

    # Names

    def inner(self, kind: str, line: int, context: _Context) -> _Name:
        """A name over the elements of a kind inside the rule's element, or in the whole model for a description's rule."""
        element = self.word(kind, line, context)
        self.variables += 1
        var = f"V{self.variables}"
        over = Over(var, self.c.kind_key(element), not context.whole_model)
        return _Name(var, element, over=over)

    def word(self, kind: str, line: int, context: _Context) -> m.Element:
        """The element that a kind names: a word of the description, or an element that its file imports."""
        element = context.words.get(kind)
        if element is None:
            decl = self.c.lookup(kind)
            if decl is not None and isinstance(decl.obj, m.Element):
                return decl.obj
            self.report(line, f"{kind} is not an element of this description")
            raise Unsupported
        return element

    def slot(self, e: m.Expr, context: _Context) -> tuple[str, m.Slot]:
        """The name of the element and the slot that e names: a slot of the rule's element, or `x.SLOT` for an element x that the rule binds."""
        if isinstance(e, m.Path) and not e.marked and len(e.names) in (1, 2):
            if len(e.names) == 1 and e.names[0] in context.names:
                self.report(e.line, f"{e.names[0]} is no slot; a rule reads its slots")
                raise Unsupported
            if len(e.names) == 1 and context.element is None:
                self.report(
                    e.line,
                    f"a description's rule has no slot {e.names[0]}; it reads "
                    "`x.SLOT` of an element that `all` or `some` binds",
                )
                raise Unsupported
            if len(e.names) == 1:
                assert context.element is not None
                owner, element, name = E, context.element, e.names[0]
            else:
                bound = context.names.get(e.names[0])
                if bound is None or bound.element is None:
                    self.report(
                        e.line,
                        f"{e.names[0]} is no element that the rule binds; a rule "
                        "reads `x.SLOT` of an element of `some` or `all`",
                    )
                    raise Unsupported
                owner, element, name = bound.var, bound.element, e.names[1]
            slots = {s.name: s for s in element.slots}
            slot = slots.get(name)
            if slot is not None and not slot.exposed:
                return owner, slot
            if slot is not None:
                self.report(
                    e.line,
                    f"a rule reads the slots of an element, not the exposed name {name}",
                )
            else:
                self.report(e.line, f"element {element.name} has no slot {name}")
            raise Unsupported
        what = FORMS.get(type(e), "this expression")
        if isinstance(e, m.Path):
            what = "a field of a value" if len(e.names) > 2 else "`?`"
        self.report(getattr(e, "line", 0), f"a rule cannot use {what} yet")
        raise Unsupported

    def fields(self, e: m.Expr, context: _Context, where: str) -> tuple[str, str]:
        """The name of the element and the name of a slot of fields that e names."""
        owner, slot = self.slot(e, context)
        t = slot.type.item if _is_list(slot) else slot.type
        if t is None or t.name not in FIELD_TYPES:
            self.report(
                getattr(e, "line", 0),
                f"{where} in a rule takes a slot of fields; {slot.name} holds none",
            )
            raise Unsupported
        return owner, slot.name

    def term(
        self,
        e: m.Expr,
        context: _Context,
        where: str,
        sorts: tuple[str, ...] = ("element", "field", "text"),
    ) -> tuple[Term, str]:
        """A value that a rule compares, of one of sorts, with its sort: an element that the rule binds, the field of an `all` over a slot of fields, or the field or the text chosen for a slot that holds one."""
        if isinstance(e, m.Path) and len(e.names) == 1 and e.names[0] in context.names:
            bound = context.names[e.names[0]]
            if bound.element is not None and "element" not in sorts:
                self.report(
                    e.line,
                    f"{e.names[0]} is an element, not a field; {where} compares "
                    "fields, as `e.of`",
                )
                raise Unsupported
            return Bound(bound.var), "element" if bound.element is not None else "field"
        owner, slot = self.slot(e, context)
        sort = "text" if slot.type.name == "text" else "field"
        if _is_list(slot) or slot.type.name not in COMPARED or sort not in sorts:
            held = " or ".join(SORTS[s].split()[1] for s in sorts if s != "element")
            compared = "fields" if sorts == ("field",) else "elements, fields, or texts"
            self.report(
                getattr(e, "line", 0),
                f"{where} in a rule compares {compared}; {slot.name} holds no one "
                f"{held}",
            )
            raise Unsupported
        if f"{owner}:{slot.name}" not in context.names:
            raise Unsupported  # world() chose every slot that a comparison reads
        return Chosen(owner, slot.name), sort


def _slots(world: dict[str, _Name]) -> tuple[tuple[str, str], ...]:
    return tuple(name.chosen for name in world.values() if name.chosen is not None)


def _compared(e: object) -> list[m.Path]:
    """The paths that e compares: the operands of `==` and `!=`, and the item of `in`, also inside `not` and `some`, except those that start with the name that a `some` binds."""
    match e:
        case m.Logic(items=items):
            return [p for item in items for p in _compared(item)]
        case m.Not(expr=inner):
            return _compared(inner)
        case m.Compare(op="==" | "!=", left=left, right=right):
            return [p for p in (left, right) if isinstance(p, m.Path)]
        case m.Member(item=m.Path() as item):
            return [item]
        case m.Quant(var=var, where=where) if where is not None:
            return [p for p in _compared(where) if p.names[0] != var]
    return []


def _elements(context: _Context) -> dict[str, m.Element | None]:
    """The element that each name of the context binds, None for a field."""
    return {name: n.element for name, n in context.names.items()}


def _rebound(guarded: frozenset[str], var: str) -> frozenset[str]:
    """The guarded reads that still hold where var names a new element."""
    return frozenset(k for k in guarded if k.split(".")[0] != var)


def _set(e: m.Expr | None) -> set[str]:
    """The slot reads that e establishes as set wherever it holds: each `exists s` of its conjunction."""
    match e:
        case m.Exists(path=path):
            return {_written(path)}
        case m.Logic(op="and", items=items):
            return set().union(*(_set(item) for item in items))
    return set()


def _unset(e: m.Expr) -> set[str]:
    """The slot reads that a disjunct declares unset, which the other disjuncts read as set."""
    match e:
        case m.Missing(path=path) | m.Not(expr=m.Exists(path=path)):
            return {_written(path)}
    return set()


def _is_list(slot: m.Slot) -> bool:
    return slot.type.name in ("list", "set")


def _written(path: m.Expr) -> str:
    return ".".join(path.names) if isinstance(path, m.Path) else "..."
