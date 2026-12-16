"""Static checks over a parsed contract.

The checks cover declared names, actors, codes, and labels; lexical binding
scope independent of source order; binding cycles; exact record references;
claims a closed value domain cannot represent; shared evidence visibility;
call arguments; and presence: a value that may be missing is read only where a
guard or the `?` marker decides what its absence means. They do not check
general types, postcondition completeness, or execution.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path as FilePath
from typing import NoReturn

from vard import model as m
from vard import tree as t
from vard.decimals import DecimalError, canonical, parse
from vard.parse import CompileError, strip_comment

RULE_ID = re.compile(r"[A-Z]+(?:-[A-Z0-9]+)+")
BUILTIN_KEYWORDS = {"latest": {"about"}, "recorded": {"about"}}


def guard_hint(read: m.Expr) -> str:
    """The guards that a read that may be missing can take. `?` goes at the end of a
    path or a field, so a lookup or a call is not offered it."""
    if isinstance(read, m.Path | m.Select):
        return "guard it with `when exists`, `exists ... and`, `missing ... or`, or `?`"
    return "guard it with `when exists`, `exists ... and`, or `missing ... or`"


def _undeclared(base: str, what: str) -> str:
    """The report of a type name that names no declaration: a model's scalar type,
    or an unknown name."""
    if base in m.MODEL_ONLY_SCALARS:
        return f"`{base}` {m.IN_MODELS}"
    return f"{what}: type {base} is not declared"


@dataclass(frozen=True)
class Diagnostic:
    file: str
    line: int
    head: str
    label: str | None
    message: str

    @property
    def text(self) -> str:
        """The problem without its place: what follows `FILE:LINE: `."""
        suffix = f' [rule "{self.label}"]' if self.label else ""
        return f"{self.head}{suffix}: {self.message}"

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.text}"


@dataclass
class Result:
    contract: m.Contract
    diagnostics: list[Diagnostic] = field(default_factory=list)
    rule_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _Context:
    head: str
    label: str | None


@dataclass(frozen=True)
class Ref:
    """What a name in scope denotes: its kind when known, and whether it can be missing."""

    kind: str | None
    present: bool = True
    # Evidence, or a value bound from evidence: missing when a record it needs is.
    evidence: bool = False


@dataclass(frozen=True)
class Env:
    names: dict[str, Ref]
    guarded: frozenset[str] = frozenset()  # paths whose presence a guard established
    payload: dict[str, m.Field] = field(
        default_factory=dict
    )  # `attempt.payload` fields
    presence: bool = True  # False for code arguments, which only label a diagnostic
    # Within an event block: why `attempt.payload.NAME` cannot be read, by NAME
    unread: dict[str, str] | None = None

    def bind(self, refs: dict[str, Ref]) -> Env:
        return replace(self, names={**self.names, **refs})

    def guard(self, keys: set[str]) -> Env:
        return replace(self, guarded=self.guarded | keys) if keys else self

    def refine(self, kinds: dict[str, str]) -> Env:
        if not kinds:
            return self
        names = dict(self.names)
        for name, kind in kinds.items():
            if name in names:
                names[name] = replace(names[name], kind=kind)
        return replace(self, names=names)


def payload_kind(t: m.Type) -> str:
    """The kind of a carried type: a finite domain is a text, and `?` does not count."""
    base = "text" if t.values else t.base
    return f"list[{base}]" if t.is_list else base


def show(t: m.Type) -> str:
    """A type as a contract writes it."""
    text = " | ".join(f'"{v}"' for v in t.values) if t.values else t.base
    text = f"list[{text}]" if t.is_list else text
    return f"{text}?" if t.optional else text


def key(e: m.Expr | None) -> str | None:
    """A canonical text for a path-like expression, used to match guards to reads."""
    match e:
        case m.Path(names=names):
            return ".".join(names)
        case m.Select(base=base, names=names):
            inner = key(base)
            return f"{inner}.{'.'.join(names)}" if inner else None
        case m.Index(base=base, key=at):
            inner, k = key(base), key(at)
            return f"{inner}[{k}]" if inner and k else None
        case m.Keys(items=items):
            parts = [key(x) for x in items]
            return ", ".join(p for p in parts if p) if all(parts) else None
        case m.Call(name=name, args=args, kwargs=kwargs, where=None):
            parts = [key(a) for a in args]
            parts += [f"{k}: {v}" if (v := key(value)) else None for k, value in kwargs]
            return (
                None
                if None in parts
                else f"{name}({', '.join(p or '' for p in parts)})"
            )
        case m.Str(value=value):
            return json.dumps(value)
        case m.Int(value=value):
            return str(value)
        case m.Dec(text=text):
            # Equal values match whatever their spelling: 0.5 and 0.50.
            try:
                return canonical(parse(text))
            except DecimalError:
                return text
        case m.Bool(value=value):
            return "true" if value else "false"
    return None


def prefixes(e: m.Expr) -> set[str]:
    """Keys of a path and of every path it extends: presence of one implies the rest."""
    match e:
        case m.Path(names=names):
            return {".".join(names[:i]) for i in range(1, len(names) + 1)}
        case m.Select(base=base, names=names):
            inner = key(base)
            if inner is None:
                return set()
            return {inner} | {
                f"{inner}.{'.'.join(names[:i])}" for i in range(1, len(names) + 1)
            }
        case m.Index(base=base):
            k = key(e)
            return prefixes(base) | ({k} if k else set())
        case m.Call():
            k = key(e)
            return {k} if k else set()
    return set()


def params_env(define: m.Define) -> Env:
    """The names a top-level let's parameters bind in its body: present, of their kinds."""
    return Env({name: Ref(kind) for name, kind in define.params})


class _Checker:
    def __init__(self, contract: m.Contract):
        self.c = contract
        self.result = Result(contract)
        self.seen: set[tuple[int, str]] = set()
        self.scanning = False  # inside an expression that scan has entered
        self.missing: set[str] = set()  # the top-level lets whose value may be missing
        self.expanding: set[str] = set()  # the lets whose kind kind_of is reading
        self.ones = {k.name: k for k in contract.kinds.values() if k.is_one}
        kinds = {*contract.kinds, *contract.unions, m.ANY_KIND}
        self.kinds = {k for k in kinds if k not in self.ones}
        self.records = {k.name for k in contract.kinds.values() if k.is_record}
        self.referenced = {
            f.type.base: f"{owner.name}.{f.name}"
            for owner in contract.kinds.values()
            for f in owner.fields.values()
            if f.type.base in self.records and not f.type.is_list
        }
        self.globals = (
            set(self.ones)
            | set(contract.defines)
            | m.BUILTINS
            | set(contract.events)
            | set(contract.groups)
            | self.kinds
            | set(contract.checks)
            | set(contract.judgments)
            | set(contract.codes)
            | m.ATTEMPT_NAMES
        )

    # Reporting

    def head(self, line: int) -> str:
        lines = self.c.source_lines
        text = strip_comment(lines[line - 1]).strip() if 0 < line <= len(lines) else ""
        return text.removesuffix(":")

    def report(self, ctx: _Context, line: int, message: str) -> None:
        if (line, message) in self.seen:
            return
        self.seen.add((line, message))
        self.result.diagnostics.append(
            Diagnostic(self.c.file, line, ctx.head, ctx.label, message)
        )

    def at(self, line: int, label: str | None = None) -> _Context:
        return _Context(self.head(line), label)

    # Labels and declarations

    def label(self, ctx: _Context, value: str | None, line: int | None) -> None:
        if value is None or line is None:
            return
        if not RULE_ID.fullmatch(value):
            self.report(ctx, line, f"invalid rule ID {value!r}")
        else:
            self.result.rule_ids.add(value)

    def declarations(self) -> None:
        c = self.c
        header = self.at(c.line) if c.line else _Context("contract", None)
        for clause in (c.default_deny, c.missing_citation):
            if clause is None:
                continue
            ctx = self.at(c.line, clause.label)
            self.label(ctx, clause.label, clause.line)
            if clause.code not in c.codes:
                self.report(ctx, clause.line, f"undeclared code {clause.code}")
            elif c.codes[clause.code].params:
                self.report(
                    ctx,
                    clause.line,
                    f"{clause.code} takes arguments, but the contract reports it here with none",
                )
        if c.name is None:
            self.report(header, 1, "missing contract header")
        if not c.actors:
            self.report(header, c.line, "contract declares no actors")
        for name, clause in (
            ("default deny", c.default_deny),
            ("missing citation", c.missing_citation),
        ):
            if clause is None:
                self.report(header, c.line, f"contract header has no {name} clause")
        actors = set(c.actors)
        for kind in c.kinds.values():
            ctx = self.at(kind.line)
            if kind.is_record:
                if kind.producer not in actors:
                    self.report(
                        ctx,
                        kind.line,
                        f"producer {kind.producer} is not a declared actor",
                    )
                if kind.about not in self.kinds:
                    self.report(
                        ctx, kind.line, f"record about undeclared kind {kind.about}"
                    )
            for f in kind.fields.values():
                self.field_type(ctx, kind.name, f)
        for code in c.codes.values():
            for param in code.params:
                self.field_type(self.at(code.line), code.name, param)
        for alias in c.aliases.values():
            base = alias.type.base
            known = base in m.SCALARS or base in self.kinds or base in c.aliases
            if alias.name not in c.unions and not known:
                self.report(
                    self.at(alias.line),
                    alias.line,
                    _undeclared(base, f"type {alias.name}"),
                )
        for define in c.defines.values():
            for param, base in define.params:
                if base not in m.SCALARS and base not in self.kinds:
                    self.report(
                        self.at(define.line),
                        define.line,
                        _undeclared(base, f"let {define.name}({param})"),
                    )
        for union in c.unions.values():
            for member in union.kinds:
                if member not in self.kinds:
                    self.report(
                        self.at(union.line), union.line, f"undeclared kind {member}"
                    )
        for event in c.events.values():
            ctx = self.at(event.line)
            if event.subject not in self.kinds:
                self.report(
                    ctx,
                    event.line,
                    f"event {event.name}: undeclared kind {event.subject}",
                )
            carried: set[str] = set()
            for f in event.carries:
                if f.name in carried:
                    self.report(
                        ctx, f.line, f"event {event.name} carries `{f.name}` twice"
                    )
                carried.add(f.name)
                self.field_type(ctx, event.name, f)
                if f.name == "subject":
                    self.report(
                        ctx,
                        f.line,
                        f"event {event.name} carries `subject`, which names the subject of its recorded entries",
                    )
        for group in c.groups.values():
            if group.name in c.events:
                message = f"group {group.name} has the name of an event; a group name shares the namespace of its members"
                self.report(self.at(group.line), group.line, message)
            for name, line in group.members:
                if name not in c.events:
                    self.report(self.at(group.line), line, f"undeclared event {name}")
        for check in c.checks.values():
            if check.subject not in self.kinds:
                self.report(
                    self.at(check.line), check.line, f"undeclared kind {check.subject}"
                )
        for judgment in c.judgments.values():
            if judgment.actor not in actors:
                message = f"judgment {judgment.name}: actor {judgment.actor} is not a declared actor"
                self.report(self.at(judgment.line), judgment.line, message)

    def field_type(self, ctx: _Context, owner: str, f: m.Field) -> None:
        base = f.type.base
        if base not in m.SCALARS and base not in self.kinds:
            self.report(ctx, f.line, _undeclared(base, f"{owner}.{f.name}"))

    # Kinds and presence

    def kind_of(self, e: m.Expr | None, env: Env) -> str | None:
        """The entity or record kind an expression denotes, when it is known."""
        match e:
            case m.Path(names=names):
                head = names[0]
                if head in env.names:
                    kind = env.names[head].kind
                else:
                    kind = head if head in self.ones else None
                for name in names[1:]:
                    kind = self.field_kind(kind, name)
                return kind
            case m.Call(name="latest", args=(m.Path(names=(kind,)), *_)):
                return kind
            case m.Call(name=name) if (
                name in self.c.defines and name not in self.expanding
            ):
                define = self.c.defines[name]
                self.expanding.add(name)
                try:
                    return self.kind_of(define.expr, params_env(define))
                finally:
                    self.expanding.discard(name)
            case m.Select(base=base, names=names):
                kind = self.kind_of(base, env)
                for name in names:
                    kind = self.field_kind(kind, name)
                return kind
        return None

    def field_kind(self, kind: str | None, name: str) -> str | None:
        f = self.field(kind, name)
        return f.type.base if f and f.type.base not in m.SCALARS else None

    def field(self, kind: str | None, name: str) -> m.Field | None:
        owner = self.c.kinds.get(kind) if kind else None
        return owner.fields.get(name) if owner else None

    def selection(self, e: m.Expr | None) -> bool:
        """A `latest(...)` call, or a call of a top-level `let` whose value may be
        missing: its result may be missing."""
        return isinstance(e, m.Call) and (e.name == "latest" or e.name in self.missing)

    def missing_lets(self) -> None:
        """Find the top-level lets whose value may be missing, as a local name's may: a
        `latest`, a path through an optional part, or a call of such a let. Their
        readers guard them as they guard a `latest`."""
        changed = True
        while changed:
            changed = False
            for define in self.c.defines.values():
                if define.name in self.missing:
                    continue
                ctx = self.at(define.line)
                if self.selection(define.expr) or self.optional_points(
                    ctx, define.expr, params_env(define)
                ):
                    self.missing.add(define.name)
                    changed = True

    def optional_points(self, ctx: _Context, e: m.Expr, env: Env) -> list[str]:
        """Keys along a path at which its value may be missing, in reading order."""
        match e:
            case m.Path(names=names):
                head = names[0]
                if head == "attempt":
                    if len(names) >= 3 and names[1] == "payload":
                        f = env.payload.get(names[2])
                        if f is None and env.unread is not None:
                            self.report(
                                ctx,
                                e.line,
                                env.unread.get(
                                    names[2],
                                    f"no event of this block carries `{names[2]}`",
                                ),
                            )
                        return [".".join(names[:3])] if f and f.type.optional else []
                    return []
                if head in env.names:
                    ref = env.names[head]
                    points, kind = ([] if ref.present else [head]), ref.kind
                elif head in self.ones:
                    points, kind = ([head] if self.ones[head].optional else []), head
                else:
                    return []
                return points + self.walk(ctx, e.line, head, kind, names[1:])
            case m.Select(base=base, names=names):
                inner = key(base) or "?"
                points = [inner] if self.selection(base) else []
                return points + self.walk(
                    ctx, e.line, inner, self.kind_of(base, env), names
                )
            case m.Call() if self.selection(e):
                return [key(e) or e.name]
        return []

    def walk(
        self, ctx: _Context, line: int, start: str, kind: str | None, names
    ) -> list[str]:
        points, path = [], start
        for name in names:
            path = f"{path}.{name}"
            owner = self.c.kinds.get(kind) if kind else None
            if owner is None:
                break  # an unknown kind or a union: nothing more is known
            f = owner.fields.get(name)
            if f is None:
                self.report(ctx, line, f"{owner.name} has no field {name}")
                break
            if f.type.optional:
                points.append(path)
            kind = f.type.base if f.type.base not in m.SCALARS else None
        return points

    def read(self, ctx: _Context, e: m.Expr, env: Env, condition: bool) -> None:
        """Check one read of a value: a missing value must be guarded or marked `?`."""
        points = self.optional_points(ctx, e, env)
        if not env.presence:
            if getattr(e, "marked", False):
                self.report(ctx, e.line, "`?` only applies inside a condition")
            return
        if getattr(e, "marked", False):
            if not condition:
                self.report(ctx, e.line, "`?` only applies inside a condition")
            elif not points:
                self.report(
                    ctx, e.line, f"`?` marks `{key(e)}`, which is never missing"
                )
            return
        for point in points:
            if point not in env.guarded:
                self.report(ctx, e.line, f"`{point}` may be missing: {guard_hint(e)}")
                return

    def guards(self, e: m.Expr | None, env: Env) -> tuple[set[str], dict[str, str]]:
        """Paths known present, and kinds known, wherever this condition holds."""
        match e:
            case m.Exists(path=p):
                return prefixes(p), {}
            case m.IsKind(expr=m.Path(names=(name,)), kind=kind):
                return set(), {name: kind}
            case m.Logic(op="and", items=items):
                keys, kinds = set(), {}
                for item in items:
                    k, r = self.guards(item, env)
                    keys |= k
                    kinds |= r
                return keys, kinds
            case m.Logic(op="or", items=items):
                sets = [self.guards(item, env)[0] for item in items]
                return set.intersection(*sets), {}
            case m.Compare(op=op, left=a, right=b) if op in MARKED_OPS:
                return marked_keys(a) | marked_keys(b), {}
            case m.Member(item=a, collection=b, negated=False):
                return marked_keys(a) | marked_keys(b), {}
        return set(), {}

    # Expressions

    def scan(
        self, ctx: _Context, e: m.Expr | None, env: Env, condition: bool = True
    ) -> None:
        """Check names, builtins, arguments, and reads inside one expression, and, at
        the top of a condition, where its markers stand."""
        if self.scanning:
            self.expression(ctx, e, env, condition)
            return
        if condition:
            for line, message in misplaced_markers(e):
                self.report(ctx, line, message)
        self.scanning = True
        try:
            self.expression(ctx, e, env, condition)
        finally:
            self.scanning = False

    def expression(
        self, ctx: _Context, e: m.Expr | None, env: Env, condition: bool
    ) -> None:
        construct = application_construct(e)
        if construct is not None and e is not None:
            message = f"{construct} belongs to application models, not contracts"
            self.report(ctx, e.line, message)
            return
        match e:
            case None | m.Str() | m.Int() | m.Bool():
                return
            case m.Path(names=names):
                if names[0] not in env.names and names[0] not in self.globals:
                    self.report(ctx, e.line, f"`{names[0]}` is not in scope")
                    return
                self.read(ctx, e, env, condition)
            case m.Select(base=base):
                (
                    self.call(ctx, base, env)
                    if isinstance(base, m.Call)
                    else self.scan(ctx, base, env, condition)
                )
                self.read(ctx, e, env, condition)
            case m.Template(parts=parts):
                for part in parts:
                    self.scan(ctx, part, env, condition)
            case m.ListLit(items=items):
                for item in items:
                    self.scan(ctx, item, env, condition)
            case m.Logic(op="and", items=items):
                keys, kinds = self.guards(e, env)
                inner = env.guard(keys).refine(kinds)
                for item in items:
                    self.scan(ctx, item, inner, condition)
            case m.Logic(op="or", items=items):
                for i, item in enumerate(items):
                    absent = set().union(
                        *(absent_keys(o) for j, o in enumerate(items) if j != i)
                    )
                    self.scan(ctx, item, env.guard(absent), condition)
            case m.Compare(left=a, right=b) | m.After(left=a, right=b):
                after = isinstance(e, m.After)
                self.operand(ctx, a, env, condition, exempt=after)
                self.operand(ctx, b, env, condition, exempt=after)
            case m.Member(item=item, collection=collection):
                self.operand(ctx, item, env, condition)
                self.operand(ctx, collection, env, condition)
                self.allowlist(ctx, e, env)
            case m.IsKind(expr=inner, kind=kind):
                self.operand(ctx, inner, env, condition)
                if kind not in self.kinds:
                    self.report(ctx, e.line, f"undeclared kind {kind}")
            case m.Exists(path=inner) | m.Missing(path=inner):
                self.operand(ctx, inner, env, condition, exempt=True)
            case m.Not(expr=inner):
                self.scan(ctx, inner, env, condition)
            case m.Quant(var=var, collection=collection, of_kind=of_kind, where=where):
                self.operand(ctx, collection, env, condition)
                if of_kind is not None and of_kind not in self.kinds:
                    self.report(ctx, e.line, f"undeclared kind {of_kind}")
                element = (
                    of_kind if collection is None else self.kind_of(collection, env)
                )
                self.scan(ctx, where, env.bind({var: Ref(element)}))
            case m.Call():
                self.call(ctx, e, env)
                if self.selection(e):
                    self.read(ctx, e, env, condition)

    def operand(
        self,
        ctx: _Context,
        e: m.Expr | None,
        env: Env,
        condition: bool,
        exempt: bool = False,
    ) -> None:
        """Scan a value position; `exists`, `missing`, and `after` define absence themselves."""
        if e is None:
            return
        if application_construct(e) is not None:
            self.scan(ctx, e, env, condition)
            return
        if exempt and isinstance(e, m.Path | m.Select | m.Call):
            if isinstance(e, m.Path):
                if e.names[0] not in env.names and e.names[0] not in self.globals:
                    self.report(ctx, e.line, f"`{e.names[0]}` is not in scope")
                else:
                    self.optional_points(ctx, e, env)  # reports unknown fields
            elif isinstance(e, m.Select):
                base = e.base
                (
                    self.call(ctx, base, env)
                    if isinstance(base, m.Call)
                    else self.scan(ctx, base, env)
                )
                self.optional_points(ctx, e, env)
            else:
                self.call(ctx, e, env)
            return
        self.scan(ctx, e, env, condition)

    def call(self, ctx: _Context, e: m.Call, env: Env) -> None:
        name, args = e.name, e.args
        if name not in env.names and name not in self.globals:
            self.report(ctx, e.line, f"`{name}` is not in scope")
        first = args[0].names[0] if args and isinstance(args[0], m.Path) else None
        journal = self.records | set(self.c.events) | set(self.c.groups)
        if name == "latest" and first in self.referenced:
            self.report(
                ctx,
                e.line,
                f"latest({first}) selects a record kind held by reference in "
                f"{self.referenced[first]}; bind the referenced record instead",
            )
        elif (
            name in ("latest", "recorded")
            and first is not None
            and first not in journal
        ):
            self.report(ctx, e.line, f"{name} of undeclared kind {first}")
        second = (
            args[1].names[0] if len(args) > 1 and isinstance(args[1], m.Path) else None
        )
        if name == "passes" and second is not None and second not in self.c.checks:
            self.report(ctx, e.line, f"undeclared check {second}")
        if name == "judged" and second is not None and second not in self.c.judgments:
            self.report(ctx, e.line, f"undeclared judgment {second}")
        self.arguments(ctx, e)
        self.let_payload(ctx, e, env)
        for i, arg in enumerate(args):
            names_only = (name in ("latest", "recorded") and i == 0) or (
                name in ("judged", "passes") and i == 1
            )
            if not names_only:
                self.operand(ctx, arg, env, condition=True)
        for _, value in e.kwargs:
            self.operand(ctx, value, env, condition=True)
        if e.where is not None:
            self.scan(ctx, e.where, env.bind({"it": Ref(None)}))

    def let_payload(self, ctx: _Context, e: m.Call, env: Env) -> None:
        """A top-level let reads `attempt.payload` of the event block that calls it: each name
        that it reads, itself or through the lets that it calls, must be one that the block reads."""
        if env.unread is None or e.name not in self.c.defines:
            return
        reads: set[str] = set()
        called, todo = set(), [e.name]
        while todo:
            name = todo.pop()
            if name in called:
                continue
            called.add(name)
            for node in _nodes(self.c.defines[name].expr):
                match node:
                    case m.Path(names=("attempt", "payload", read, *_)):
                        reads.add(read)
                    case m.Call(name=inner) if inner in self.c.defines:
                        todo.append(inner)
        for read in sorted(reads & env.unread.keys()):
            self.report(
                ctx,
                e.line,
                f"`{e.name}` reads `attempt.payload.{read}`: {env.unread[read]}",
            )

    def arguments(self, ctx: _Context, e: m.Call) -> None:
        """Every parameter is supplied once."""
        if e.name in m.BUILTINS:
            allowed = BUILTIN_KEYWORDS.get(e.name, set())
            for name, _ in e.kwargs:
                if name not in allowed:
                    self.report(ctx, e.line, f"`{e.name}` has no argument `{name}`")
            return
        if e.name not in self.c.defines:
            return
        params = self.c.defines[e.name].params
        names = [p for p, _ in params]
        if len(e.args) > len(names):
            self.report(ctx, e.line, f"`{e.name}` takes {len(names)} arguments")
        supplied = set(names[: len(e.args)])
        for name, _ in e.kwargs:
            if name not in names:
                self.report(ctx, e.line, f"`{e.name}` has no parameter `{name}`")
            elif name in supplied:
                self.report(ctx, e.line, f"`{e.name}` receives `{name}` twice")
            supplied.add(name)
        missing = [n for n in names if n not in supplied]
        if missing:
            listed = ", ".join(f"`{n}`" for n in missing)
            self.report(
                ctx, e.line, f"`{e.name}` needs every parameter; missing {listed}"
            )

    def allowlist(self, ctx: _Context, e: m.Member, env: Env) -> None:
        """A list covering a field's whole closed domain cannot refuse anything."""
        if not (isinstance(e.item, m.Path) and len(e.item.names) >= 2):
            return
        if not isinstance(e.collection, m.ListLit):
            return
        names = e.item.names
        kind = self.kind_of(m.Path(names[:-1], e.line), env)
        f = self.field(kind, names[-1])
        listed = {item.value for item in e.collection.items if isinstance(item, m.Str)}
        if f and f.type.values and set(f.type.values) <= listed:
            self.report(
                ctx,
                e.line,
                f"`{'.'.join(names)} in [...]` covers the whole domain of {kind}.{names[-1]}, "
                "so the claims it should refuse are not representable; declare the field as text",
            )

    def code(
        self, ctx: _Context, ref: m.CodeRef | None, env: Env, outcome: bool = False
    ) -> None:
        if ref is None:
            return
        if ref.name not in self.c.codes:
            self.report(ctx, ref.line, f"undeclared code {ref.name}")
        if (
            outcome
            and ref.name == "wait"
            and getattr(self.c.codes.get("wait"), "form", None) != "wait"
        ):
            self.report(ctx, ref.line, "wait lacks form wait")
        for arg in ref.args:
            self.scan(ctx, arg, replace(env, presence=False), condition=False)
        if ref.name in self.c.codes:
            self.signature(ctx, ref, self.c.codes[ref.name].params, env)

    def signature(
        self, ctx: _Context, ref: m.CodeRef, params: tuple[m.Field, ...], env: Env
    ) -> None:
        """A reference to a code supplies one argument for each parameter, of the type
        it declares where the contract states the argument's type; only an optional
        parameter takes a value that may be missing."""
        if len(ref.args) != len(params):
            noun = "argument" if len(params) == 1 else "arguments"
            self.report(
                ctx,
                ref.line,
                f"{ref.name} takes {len(params)} {noun}, not {len(ref.args)}",
            )
            return
        for arg, param in zip(ref.args, params, strict=True):
            where = f"parameter {param.name} of {ref.name}"
            given = self.mismatch(arg, param.type, env)
            if given is not None:
                self.report(
                    ctx, ref.line, f"{where} is {show(param.type)}, not {given}"
                )
                continue
            if param.type.optional:
                continue
            missing = self.missing_reads(ctx, arg, env)
            if missing:
                self.report(
                    ctx,
                    ref.line,
                    f"{where} is not optional, but `{missing[0]}` may be missing",
                )

    def missing_reads(self, ctx: _Context, e: m.Expr, env: Env) -> list[str]:
        """The reads of a value that may be missing where no guard holds: a quoted
        text's holes and a list's items are read too."""
        match e:
            case m.Template(parts=items) | m.ListLit(items=items):
                return [p for item in items for p in self.missing_reads(ctx, item, env)]
        return [p for p in self.optional_points(ctx, e, env) if p not in env.guarded]

    def mismatch(self, e: m.Expr, wanted: m.Type, env: Env) -> str | None:
        """How a value of another type than `wanted` shows; None when the value is of
        that type, or when the contract does not state its type. A quoted text is a
        value of text, of sha, and of a domain that has it; a list of values is a value
        of a list whose items they all are."""
        declared = wanted.base in m.SCALARS or wanted.base in self.kinds
        if not (declared or wanted.values):
            return None  # an undeclared type, which the declarations report
        match e:
            case m.Str(value=value):
                fits = not wanted.is_list and (
                    value in wanted.values
                    if wanted.values
                    else wanted.base in ("text", "sha")
                )
                return None if fits else f'"{value}"'
            case m.Template():
                textual = wanted.base in ("text", "sha") and not wanted.values
                return None if textual and not wanted.is_list else "text"
            case m.ListLit(items=items):
                if not wanted.is_list:
                    return "a list"
                item = replace(wanted, is_list=False, optional=False)
                for value in items:
                    shown = self.mismatch(value, item, env)
                    if shown is not None:
                        return f"list[{shown}]"
                return None
        given = self.value_type(e, env)
        return None if given is None or self.fits(given, wanted) else show(given)

    def value_type(self, e: m.Expr, env: Env) -> m.Type | None:
        """The type of a value whose type the contract states: a number, a truth
        value, a field of the attempt's payload, a value of a known kind, or a field
        read through one."""
        if self.truth_value(e):
            return m.Type("bool")
        match e:
            case m.Bool():
                return m.Type("bool")
            case m.Int():
                return m.Type("int")
            case m.Path(names=("attempt", "payload", name)):
                f = env.payload.get(name)
                return None if f is None else f.type
            case m.Path(names=(_,)) | m.Call():
                kind = self.kind_of(e, env)
                return None if kind is None else m.Type(kind)
            case m.Path(names=names):
                f = self.field(self.kind_of(m.Path(names[:-1], e.line), env), names[-1])
                return None if f is None else f.type
            case m.Select(base=base, names=names):
                owner = (
                    self.kind_of(base, env)
                    if len(names) == 1
                    else self.kind_of(m.Select(base, names[:-1], e.line), env)
                )
                f = self.field(owner, names[-1])
                return None if f is None else f.type
        return None

    def truth_value(self, e: m.Expr, seen: frozenset[str] = frozenset()) -> bool:
        """Whether an expression is a condition, whose value is a truth value, rather
        than a stored value."""
        match e:
            case m.Call(name="judged" | "passes" | "recorded"):
                return True
            case m.Path(names=("already_recorded",)):
                return True
            case m.Call(name=name) if name in self.c.defines and name not in seen:
                return self.truth_value(self.c.defines[name].expr, seen | {name})
            case (
                m.Exists() | m.Missing() | m.Not() | m.Logic() | m.Member() | m.IsKind()
            ):
                return True
            case m.After() | m.Quant() | m.Compare():
                return True
        return False

    def fits(self, given: m.Type, wanted: m.Type) -> bool:
        """A value of type `given` is a value of type `wanted`, whether or not either
        may be missing: a value of kinds fits a type that has all its kinds, and a
        closed domain fits text and a domain that has all its values."""
        if given.is_list != wanted.is_list:
            return False
        if wanted.values:
            return bool(given.values) and set(given.values) <= set(wanted.values)
        if given.base == wanted.base:
            return True
        have, want = self.members(given.base), self.members(wanted.base)
        return have is not None and want is not None and have <= want

    def members(self, name: str) -> set[str] | None:
        """The entity and record kinds a type of kinds has: a kind itself, each kind of
        a union, and every kind for `Entity`; None for another type."""
        found: set[str] = set()
        todo, seen = [name], set()
        while todo:
            kind = todo.pop()
            if kind in seen:
                continue
            seen.add(kind)
            if kind == m.ANY_KIND:
                found |= {k for k in self.c.kinds if k not in self.ones}
            elif kind in self.c.unions:
                todo.extend(self.c.unions[kind].kinds)
            elif kind in self.c.kinds and kind not in self.ones:
                found.add(kind)
            else:
                return None
        return found

    # Scopes

    def bindings(
        self, ctx: _Context, decls: list[m.Evidence | m.Binding], env: Env
    ) -> Env:
        """Bind evidence and bindings order-free; report duplicates, cycles, and their reads."""
        own: dict[str, m.Evidence | m.Binding] = {}
        for decl in decls:
            if decl.name in own or decl.name in env.names:
                self.report(
                    ctx, decl.line, f"duplicate or shadowed binding {decl.name}"
                )
            own.setdefault(decl.name, decl)
            if isinstance(decl, m.Evidence) and decl.code is None:
                self.report(ctx, decl.line, "evidence needs a missing-record code")
        env = env.bind({name: Ref(None) for name in own})
        # Resolve known kinds and presence in dependency order; this only adds information.
        pending = set(own)
        while pending:
            resolved = {n: self.kind_of(own[n].expr, env) for n in pending}
            resolved = {n: k for n, k in resolved.items() if k is not None}
            if not resolved:
                break
            env = env.bind({n: Ref(k) for n, k in resolved.items()})
            pending -= resolved.keys()
        for name, decl in own.items():
            if isinstance(decl, m.Binding):
                silent = _Context(ctx.head, ctx.label)
                may_miss = self.selection(decl.expr) or bool(
                    self.optional_points(silent, decl.expr, env)
                )
                env = env.bind({name: Ref(env.names[name].kind, present=not may_miss)})
        self.cycles(ctx, own)
        # A missing record contributes its code, and the evidence of a block runs
        # whatever other evidence is missing, so the code reads every evidence in
        # scope, shared and outer evidence too, and what is bound from it, as values
        # that may be missing.
        failed = {n for n, ref in env.names.items() if ref.evidence}
        failed |= {n for n, d in own.items() if isinstance(d, m.Evidence)}
        grown = True
        while grown:
            bound = {n for n, d in own.items() if free_names(d.expr) & failed}
            grown = not bound <= failed
            failed |= bound
        env = env.bind({n: replace(env.names[n], evidence=True) for n in failed})
        missing = env.bind({n: replace(env.names[n], present=False) for n in failed})
        for decl in own.values():
            self.binding_expr(ctx, decl.expr, env)
            if isinstance(decl, m.Evidence):
                self.code(ctx, decl.code, missing)
        return env

    def binding_expr(self, ctx: _Context, e: m.Expr, env: Env) -> None:
        """A binding's right side: a missing value leaves the binding absent, so `?` is wrong here."""
        if getattr(e, "marked", False):
            self.report(
                ctx,
                e.line,
                "`?` is not allowed in a binding: a missing value already leaves it absent",
            )
        self.operand(ctx, e, env, condition=True, exempt=True)

    def body(self, ctx: _Context, body: m.Body, env: Env) -> None:
        env = self.bindings(ctx, [*body.evidence, *body.bindings], env)
        for constraint in body.requires:
            self.constraint(ctx, constraint, env)
        conditional = [o for o in body.outcomes if o.condition is not None]
        for outcome in body.outcomes:
            keys, kinds = self.guards(outcome.condition, env)
            guarded = env.guard(keys).refine(kinds)
            self.code(ctx, outcome.code, guarded, outcome=True)
            self.scan(ctx, outcome.condition, env)
            if outcome.otherwise and not conditional:
                self.report(
                    ctx,
                    outcome.line,
                    "`otherwise` needs at least one conditional line beside it",
                )
        for e in body.citations:
            self.scan(ctx, e, env, condition=False)
        if body.ensures is not None:
            self.report(
                ctx,
                body.ensures,
                "a contract has no `ensures:`: no state follows an attempt for its "
                "lines to check; remove the section",
            )
        for when in body.whens:
            self.scan(ctx, when.condition, env)
            keys, kinds = self.guards(when.condition, env)
            self.body(ctx, when.body, env.guard(keys).refine(kinds))
        if body.otherwise is not None:
            self.body(ctx, body.otherwise.body, env)

    def constraint(self, ctx: _Context, c: m.Constraint, env: Env) -> None:
        match c:
            case m.Require(expr=expr, code=code):
                self.scan(ctx, expr, env)
                self.code(ctx, code, env)
            case m.RequireAll():
                self.operand(ctx, c.collection, env, condition=True)
                if c.of_kind is not None and c.of_kind not in self.kinds:
                    self.report(ctx, c.line, f"undeclared kind {c.of_kind}")
                element = c.of_kind or (
                    self.kind_of(c.collection, env) if c.collection else None
                )
                inner = env.bind({c.var: Ref(element)})
                self.scan(ctx, c.where, inner)
                keys, kinds = self.guards(c.where, inner)
                inner = inner.guard(keys).refine(kinds)
                for p in c.predicates:
                    self.scan(ctx, p, inner)
                self.code(ctx, c.code, env)
            case m.RequireWhen(condition=condition, constraints=constraints):
                self.scan(ctx, condition, env)
                keys, kinds = self.guards(condition, env)
                for inner in constraints:
                    self.constraint(ctx, inner, env.guard(keys).refine(kinds))

    def cycles(self, ctx: _Context, own: dict[str, m.Evidence | m.Binding]) -> None:
        edges = {name: free_names(decl.expr) & own.keys() for name, decl in own.items()}
        state: dict[str, str] = {}

        def visit(name: str) -> None:
            if state.get(name) == "done":
                return
            if state.get(name) == "active":
                self.report(ctx, own[name].line, f"cyclic binding dependency at {name}")
                return
            state[name] = "active"
            for dependency in sorted(edges[name]):
                visit(dependency)
            state[name] = "done"

        for name in own:
            visit(name)

    # Blocks and definitions

    def events_of(self, targets: tuple[m.Target, ...]) -> set[str]:
        events: set[str] = set()
        for target in targets:
            if target.name == "any":
                return set(self.c.events)
            group = self.c.groups.get(target.name)
            events |= {n for n, _ in group.members} if group else {target.name}
        return events & set(self.c.events)

    def subject_kind(self, targets: tuple[m.Target, ...]) -> str:
        subjects = {self.c.events[e].subject for e in self.events_of(targets)}
        return subjects.pop() if len(subjects) == 1 else m.ANY_KIND

    def payload(self, events: set[str]) -> tuple[dict[str, m.Field], dict[str, str]]:
        """The payload fields that a block of these events reads, and why each other
        carried field cannot be read there: an event of the block does not carry it,
        or two of them carry it with types of two kinds."""
        carried = [
            (e, {f.name: f for f in self.c.events[e].carries}) for e in sorted(events)
        ]
        fields: dict[str, m.Field] = {}
        unread: dict[str, str] = {}
        for name in sorted({n for _, c in carried for n in c}):
            lacking = [e for e, c in carried if name not in c]
            if lacking:
                unread[name] = (
                    f"`{lacking[0]}` carries no `{name}`: read `attempt.payload.{name}` "
                    "in a block whose events all carry it"
                )
                continue
            kinds = {}
            for e, c in carried:
                kinds.setdefault(payload_kind(c[name].type), e)
            if len(kinds) > 1:
                (a, x), (b, y) = list(kinds.items())[:2]
                unread[name] = (
                    f"`{x}` carries `{name}` as {a} and `{y}` as {b}: read "
                    f"`attempt.payload.{name}` in a block whose events carry it with "
                    "types of one kind"
                )
                continue
            first = carried[0][1][name]
            optional = any(c[name].type.optional for _, c in carried)
            fields[name] = replace(first, type=replace(first.type, optional=optional))
        return fields, unread

    def shared_evidence(self) -> list[tuple[set[str], dict[str, Ref]]]:
        """Check each `evidence for` declaration; return its events and the names it shares."""
        shared = []
        for decl in self.c.evidence_for:
            ctx = self.at(decl.line, decl.label)
            self.label(ctx, decl.label, decl.label_line)
            params = {t.param for t in decl.targets}
            for target in decl.targets:
                if (
                    target.name != "any"
                    and target.name not in self.c.events
                    and target.name not in self.c.groups
                ):
                    self.report(
                        ctx, decl.line, f"evidence for undeclared {target.name}"
                    )
            if len(params) > 1:
                self.report(
                    ctx,
                    decl.line,
                    "every target of `evidence for` must name the same subject",
                )
            param = next(iter(params))
            events = self.events_of(decl.targets)
            # The shared evidence reads the payload as each block of its events does.
            fields, unread = self.payload(events)
            env = Env(
                {param: Ref(self.subject_kind(decl.targets))} if param else {},
                payload=fields,
                unread=unread,
            )
            env = self.bindings(ctx, list(decl.evidence), env)
            refs = {
                ev.name: Ref(env.names[ev.name].kind, evidence=True)
                for ev in decl.evidence
            }
            for other_events, other in shared:
                for name in refs.keys() & other.keys():
                    if events & other_events:
                        self.report(
                            ctx,
                            decl.line,
                            f"shared evidence {name} is declared twice for the same events",
                        )
            shared.append((events, refs))
        return shared

    def blocks(self) -> None:
        c = self.c
        shared = self.shared_evidence()
        for block in c.blocks:
            ctx = self.at(block.line, block.label)
            self.label(ctx, block.label, block.label_line)
            names: dict[str, Ref] = {}
            for target in block.targets:
                known = target.name in c.events or target.name in c.groups
                if block.kind == "event" and not known:
                    self.report(
                        ctx, block.line, f"event block for undeclared {target.name}"
                    )
                elif block.kind == "guard" and target.name != "any" and not known:
                    self.report(ctx, block.line, f"guard for undeclared {target.name}")
                if target.param:
                    event = c.events.get(target.name)
                    names[target.param] = Ref(event.subject if event else m.ANY_KIND)
            if block.actor is not None and block.actor not in c.actors:
                self.report(ctx, block.line, f"actor {block.actor} is not declared")
            events = self.events_of(block.targets)
            for covered, refs in shared:
                if events and events <= covered:
                    names |= refs
            fields, unread = self.payload(events)
            self.body(ctx, block.body, Env(names, payload=fields, unread=unread))
        for never in c.nevers:
            ctx = self.at(never.line, never.label)
            self.label(ctx, never.label, never.label_line)
            for name, line in never.events:
                if name not in c.events:
                    self.report(ctx, line, f"undeclared event {name}")
        for report in c.reports:
            ctx = self.at(report.line, report.label)
            self.label(ctx, report.label, report.label_line)

    def definitions(self) -> None:
        # A top-level let binds its value as a local name does: a value that may be
        # missing leaves it absent, and its readers guard it.
        for define in self.c.defines.values():
            self.binding_expr(self.at(define.line), define.expr, params_env(define))

    def run(self) -> Result:
        self.declarations()
        self.missing_lets()
        self.definitions()
        self.blocks()
        self.result.diagnostics.sort(key=lambda d: d.line)
        return self.result


def _nodes(e: object):
    """Every node of an expression, the expression first."""
    yield e
    if isinstance(e, tuple):
        for item in e:
            yield from _nodes(item)
    elif is_dataclass(e) and not isinstance(e, type):
        for f in fields(e):
            yield from _nodes(getattr(e, f.name))


def marked_keys(e: m.Expr | None) -> set[str]:
    """Paths an operand marks with `?`: present wherever its comparison holds."""
    if isinstance(e, m.Path | m.Select) and e.marked:
        return prefixes(e)
    return set()


# The comparisons whose operands `?` marks besides `in` and `is`. Each is false when
# the marked value is missing, so `p? == x` means `exists p and p == x` (§2.12).
MARKED_OPS = ("==", "<", "<=", ">", ">=")


def misplaced_markers(e: m.Expr | None) -> list[tuple[int, str]]:
    """Each `?` in condition e that marks anything but an operand of `==`, `in`, `<`,
    `<=`, `>`, `>=`, or `is` outside `not`, with its line and what to write instead.
    Under `not` or with `!=` the marker would let a missing value pass (§2.12)."""
    found: list[tuple[int, str]] = []

    def report(e: m.Path | m.Select, message: str, negated: bool) -> None:
        found.append((e.line, message))
        if isinstance(e, m.Select):
            visit(e.base, negated)

    def guard(e: m.Path | m.Select, problem: str) -> str:
        p = key(e) or "..."
        return (
            f"`?` cannot {problem}; write `exists {p} and ...` or `missing {p} or ...`"
        )

    def operands(items: tuple, contrary: str | None, negated: bool) -> None:
        """contrary names the operator when it does not let `?` mark its operands."""
        for item in items:
            if not isinstance(item, m.Path | m.Select) or not item.marked:
                visit(item, negated)
            elif negated:
                report(item, guard(item, "stand under `not`"), negated)
            elif contrary is not None:
                report(item, guard(item, f"mark an operand of `{contrary}`"), negated)
            elif isinstance(item, m.Select):
                visit(item.base, negated)

    def visit(e: object, negated: bool) -> None:
        match e:
            case m.Compare(op=op, left=a, right=b):
                operands((a, b), None if op in MARKED_OPS else op, negated)
            case m.Member(item=a, collection=b, negated=contrary):
                operands((a, b), "not in" if contrary else None, negated)
            case m.IsKind(expr=a, negated=contrary):
                operands((a,), "is not" if contrary else None, negated)
            case m.Not(expr=inner):
                visit(inner, True)
            case m.Exists(path=a) | m.Missing(path=a) | m.After(left=a):
                b = e.right if isinstance(e, m.After) else None
                for item in (a, b):
                    if isinstance(item, m.Path | m.Select) and item.marked:
                        message = (
                            "`?` has no meaning under `exists`, `missing`, or `after`"
                        )
                        report(item, message, negated)
                    else:
                        visit(item, negated)
            case m.Path(marked=True) | m.Select(marked=True):
                message = (
                    "`?` marks only an operand of `==`, `in`, `<`, `<=`, `>`, `>=`, or "
                    f"`is`; guard `{key(e) or '...'}` with `exists` instead"
                )
                report(e, message, negated)
            case tuple():
                for item in e:
                    visit(item, negated)
            case _ if is_dataclass(e) and not isinstance(e, type):
                for f in fields(e):
                    visit(getattr(e, f.name), negated)

    visit(e, False)
    return found


def absent_keys(e: m.Expr) -> set[str]:
    """Paths a disjunct declares missing: present in the other disjuncts."""
    match e:
        case m.Missing(path=p) | m.Not(expr=m.Exists(path=p)):
            k = key(p)
            return {k} if k else set()
    return set()


def free_names(e: m.Expr | None) -> set[str]:
    """Names an expression reads from its scope."""
    match e:
        case m.Path(names=names):
            return {names[0]}
        case m.Select(base=base):
            return free_names(base)
        case m.Compare(left=a, right=b) | m.After(left=a, right=b):
            return free_names(a) | free_names(b)
        case m.Member(item=a, collection=b):
            return free_names(a) | free_names(b)
        case (
            m.IsKind(expr=inner)
            | m.Exists(path=inner)
            | m.Missing(path=inner)
            | m.Not(expr=inner)
        ):
            return free_names(inner)
        case m.Template(parts=parts) | m.ListLit(items=parts) | m.Logic(items=parts):
            return set().union(*(free_names(p) for p in parts))
        case m.Call(name=name, args=args, kwargs=kwargs, where=where):
            names = set().union(
                *(free_names(a) for a in args), *(free_names(v) for _, v in kwargs)
            )
            if name == "judged" and len(args) > 1:
                names -= free_names(args[1])
            return names | (free_names(where) - {"it"})
        case m.Quant(var=var, collection=collection, where=where):
            return free_names(collection) | (free_names(where) - {var})
    return set()


APPLICATION_NAMES = {
    m.Dec: "a decimal number",
    m.Arith: "arithmetic",
    m.Neg: "arithmetic",
    m.Coalesce: "`??`",
    m.If: "`if`",
    m.Absent: "`absent`",
    m.Nonempty: "`nonempty`",
    m.Index: "indexing",
    m.SetLit: "a set",
    m.SetFilter: "a set",
    m.With: "`with`",
    m.Sum: "`sum`",
    m.Admitted: "`admitted`",
    m.Contributes: "`contributes`",
    m.May: "`may`",
}


def application_construct(e) -> str | None:
    """The name of an application-only construct at the top of e, if it is one."""
    if isinstance(e, m.IsKind) and e.negated:
        return "`is not`"
    if isinstance(e, m.Call) and "." in e.name:
        return "a qualified call"
    return APPLICATION_NAMES.get(type(e))


def check(contract: m.Contract) -> Result:
    return _Checker(contract).run()


# The typed tree


@dataclass
class _Scope:
    """What one scope of a block knows: the type of each name, the names that are evidence, and for each binding the evidence that it reads, directly or through other bindings."""

    env: dict[str, m.Type]
    evidence: set[str] = field(default_factory=set)
    bound_from: dict[str, list[str]] = field(default_factory=dict)

    def copy(self) -> _Scope:
        return _Scope(dict(self.env), set(self.evidence), dict(self.bound_from))


class _Builder:
    """Gives the typed tree of a contract without diagnostics (vard.tree). It states the type of every value, which the check above does not, and it stops at the first construct that cannot be run, with a `CompileError`: among them a comparison of two types that do not compare, a field that an event does not carry, and an `ensures:` section, none of which the check reports."""

    def __init__(self, contract: m.Contract):
        self.c = contract
        self.sites: list[t.Site] = []
        self.with_arguments: list[t.Reported] = []
        self.renamed = itertools.count(1)
        self.inlining: list[str] = []
        self.label: str | None = None  # the label of the block being read
        # `attempt.payload` of the block being read: what all its events carry
        self.payload: dict[str, m.Field] = {}
        # the events of the block being read; None for `any`
        self.events: list[str] | None = None
        # for each `evidence for`: its events, and the type of each name that it binds
        self.shared: list[tuple[set[str], dict[str, m.Type]]] = []

    def fail(self, line: int, message: str) -> NoReturn:
        raise CompileError(self.c.file, line, message)

    def unsupported(self, line: int, what: str) -> NoReturn:
        self.fail(line, f"{what} is not supported by the Datalog lowering yet")

    def site(
        self, line: int, block: str, construct: str, code: m.CodeRef | str
    ) -> t.Site:
        if isinstance(code, m.CodeRef):
            code = code.name
        site = t.Site(self.c.file, line, block, construct, code, self.label)
        self.sites.append(site)
        return site

    # Types

    def is_identity(self, ty: m.Type) -> bool:
        """Entities, records, unions, and recorded entries compare by identity."""
        base = ty.base
        return (
            base in self.c.kinds
            or base in self.c.unions
            or base == m.ANY_KIND
            or base.startswith((t.EVENT, t.GROUP))
        )

    def members(self, base: str) -> set[str]:
        """The entity and record kinds a kind, a union, or `Entity` stands for."""
        if base == m.ANY_KIND:
            return {k.name for k in self.c.kinds.values() if not k.is_one}
        union = self.c.unions.get(base)
        return set(union.kinds) if union else {base}

    def conforms(self, base: str, declared: str) -> bool:
        """Whether every value of kind `base` may stand where `declared` is expected."""
        if not (base in self.c.kinds or base in self.c.unions or base == m.ANY_KIND):
            return False
        return self.members(base) <= self.members(declared)

    def compatible(self, a: m.Type, b: m.Type, op: str, line: int) -> None:
        bases = {a.base, b.base}
        if op in ("==", "!=", "in"):
            if bases <= {"text", "sha", t.LITERAL} and (
                t.LITERAL in bases or a.base == b.base
            ):
                return
            if a.base == b.base and a.base in ("int", "bool"):
                return
            if self.is_identity(a) and self.is_identity(b):
                return  # a valid snapshot holds one value for each identity
        elif op in ("<", "<=", ">", ">=") and bases == {"int"}:
            return
        self.fail(line, f"cannot apply {op} to {a.base} and {b.base}")

    # Values

    def value(self, e: m.Expr, env: dict[str, m.Type]) -> t.Value:
        match e:
            case m.Str(value=v):
                return t.Literal(v, m.Type(t.LITERAL))
            case m.Int(value=v):
                if v not in m.INT_RANGE:
                    self.fail(e.line, f"{v} does not fit the 32 bits of an int")
                return t.Literal(v, m.Type("int"))
            case m.Bool(value=v):
                return t.Literal(v, m.Type("bool"))
            case m.Template(pieces=pieces, parts=parts):
                joined: list[t.Value] = []
                for i, piece in enumerate(pieces):
                    if piece:
                        joined.append(t.Literal(piece, m.Type(t.LITERAL)))
                    if i < len(parts):
                        joined.append(self.value(parts[i], env))
                missing = any(part.type.optional for part in joined)
                return t.Text(tuple(joined), m.Type("text", optional=missing))
            case m.Path(names=names):
                return self.path(e, names, env)
            case m.Select(base=base, names=names):
                return self.walk(e.line, self.value(base, env), names)
            case m.Call(name="count", args=args):
                counted = self.items(args[0], env)
                # A list has no count while the value that holds it is missing.
                owner = counted.of
                missing = not isinstance(owner, t.Payload) and owner.of.type.optional
                return t.Count(counted, m.Type("int", optional=missing))
            case m.Call(name="latest"):
                return self.latest(e, env)
            case m.Call(name=name) if name in self.c.defines:
                return self.expand(e, env, self.value)
        self.unsupported(e.line, f"{_describe(e)} as a value")

    def path(self, e: m.Path, names, env: dict[str, m.Type]) -> t.Value:
        head, *rest = names
        node: t.Value
        if head in env:
            node = t.Name(head, env[head])
        elif head in self.c.kinds and self.c.kinds[head].is_one:
            node = t.One(head, m.Type(head, optional=self.c.kinds[head].optional))
        elif head == "attempt":
            return self.attempt(e, rest)
        elif not rest and head in {*self.c.events, *self.c.groups}:
            return t.Literal(head, m.Type(t.LITERAL))
        else:
            self.fail(e.line, f"unknown name {head}")
        return self.walk(e.line, node, rest)

    def attempt(self, e: m.Path, rest: list[str]) -> t.Value:
        match rest:
            case ["event" | "actor"]:
                return t.Attempted(rest[0], m.Type("text"))
            case ["operation"]:
                # An event that declares no operation has none, and a block for `any` also reads an event that the contract does not declare.
                missing = self.events is None or not all(
                    self.c.events[name].operation for name in self.events
                )
                return t.Attempted("operation", m.Type("text", optional=missing))
            case ["payload", name]:
                f = self.payload.get(name)
                if f is None:
                    self.fail(e.line, f"the attempted events do not all carry {name}")
                if f.type.is_list:
                    self.fail(e.line, f"payload list {name} is not a single value here")
                return t.Payload(name, f.type)
        self.unsupported(e.line, f"`attempt.{'.'.join(rest)}`")

    def field(self, ty: m.Type, name: str, line: int) -> m.Field:
        if ty.base.startswith(t.EVENT):
            event = self.c.events[ty.base.removeprefix(t.EVENT)]
            if name == "subject":
                return m.Field("subject", m.Type(event.subject), line)
            f = next((f for f in event.carries if f.name == name), None)
            if f is None:
                self.fail(line, f"event {event.name} carries no {name}")
            return f
        if ty.base.startswith(t.GROUP):
            if name != "subject":
                self.fail(
                    line,
                    f"an entry of group {ty.base.removeprefix(t.GROUP)} has only a subject",
                )
            return m.Field("subject", m.Type(m.ANY_KIND), line)
        kind = self.c.kinds.get(ty.base)
        if kind is None:
            self.fail(line, f"{ty.base} value has no field {name}; refine it with `is`")
        f = kind.fields.get(name)
        if f is None:
            self.fail(line, f"{kind.name} has no field {name}")
        return f

    def read(self, of: t.Value, f: m.Field) -> t.Field | t.Carried:
        """The read of a field that a kind declares or that an event carries."""
        base = of.type.base
        ty = _maybe(f.type) if of.type.optional else f.type
        if base.startswith(t.EVENT):
            return t.Carried(of, base.removeprefix(t.EVENT), f.name, ty)
        return t.Field(of, base, f.name, ty)

    def walk(self, line: int, node: t.Value, names) -> t.Value:
        """Follow fields of one value each; a list field may only come last."""
        for name in names:
            f = self.field(node.type, name, line)
            if f.type.is_list:
                self.fail(line, f"list {name} is not a single value here")
            if name == "subject" and node.type.base.startswith((t.EVENT, t.GROUP)):
                node = t.Subject(node, _maybe(f.type) if node.type.optional else f.type)
            else:
                node = self.read(node, f)
        return node

    def items(self, e: m.Expr, env: dict[str, m.Type]) -> t.Elements:
        """The elements of a list field or of a list that the attempt carries."""
        match e:
            case m.Path(names=("attempt", "payload", name)):
                f = self.payload.get(name)
                if f is None or not f.type.is_list:
                    self.fail(e.line, f"`attempt.payload.{name}` is not a payload list")
                return t.Elements(t.Payload(name, f.type), m.Type(f.type.base))
            case m.Path(names=names) if len(names) >= 2:
                owner = self.path(e, names[:-1], env)
            case m.Select(base=base, names=names):
                owner = self.walk(e.line, self.value(base, env), names[:-1])
            case _:
                self.fail(e.line, "expected a list field")
        f = self.field(owner.type, names[-1], e.line)
        if not f.type.is_list:
            self.fail(e.line, f"{names[-1]} is not a list")
        return t.Elements(self.read(owner, f), m.Type(f.type.base))

    def journal_kinds(self, kind: str) -> tuple[str, ...]:
        """The names under which the journal holds the entries of a record kind, an event, or a group."""
        group = self.c.groups.get(kind)
        return tuple(name for name, _ in group.members) if group else (kind,)

    def latest(self, e: m.Call, env: dict[str, m.Type]) -> t.Latest:
        kind = _name_of(e.args[0])
        if kind in self.c.groups:
            ty = m.Type(t.GROUP + kind)
        elif kind in self.c.events:
            ty = m.Type(t.EVENT + kind)
        else:
            ty = m.Type(kind)
        subject = self.about(e.kwargs, env)
        where = None if e.where is None else self.truth(e.where, {**env, "it": ty})
        # The journal may hold no such entry.
        return t.Latest(self.journal_kinds(kind), subject, where, _maybe(ty))

    def about(self, kwargs, env: dict[str, m.Type]) -> t.Value | None:
        """The subject that `about:` gives `latest` or `recorded`."""
        about = dict(kwargs).get("about")
        if about is None:
            return None
        return self.names(self.value(about, env), about.line, "the value of `about:`")

    def names(self, node: t.Value, line: int, what: str) -> t.Value:
        """Refuse a number or a truth value where an identity is read, as the lowering does, where a truth value would name the entity whose identity is its text."""
        base = node.type.base
        if base in ("int", "bool"):
            self.fail(
                line,
                f"{what} is of type {base}, which names no entity, record, or recorded entry",
            )
        return node

    # Conditions

    def truth(self, e: m.Expr | None, env: dict[str, m.Type]) -> t.Condition:
        match e:
            case m.Compare(op=op, left=left, right=right) if self.condition(
                right
            ) or self.condition(left):
                value, cond = (left, right) if self.condition(right) else (right, left)
                node = self.value(value, env)
                if node.type.base != "bool" or op not in ("==", "!="):
                    self.fail(
                        e.line, "a condition compares only with a boolean, by == or !="
                    )
                return t.Agrees(node, self.truth(cond, env), op == "==")
            case m.Compare(op=op, left=left, right=right):
                a, b = self.value(left, env), self.value(right, env)
                self.compatible(a.type, b.type, op, e.line)
                return t.Compare(op, a, b)
            case m.Member(negated=True, item=item, collection=collection):
                return t.Not(self.truth(m.Member(item, collection, e.line), env))
            case m.Member(item=item, collection=m.ListLit(items=options)):
                node = self.value(item, env)
                listed = []
                for option in options:
                    listed.append(self.value(option, env))
                    self.compatible(node.type, listed[-1].type, "in", e.line)
                return t.Among(node, tuple(listed)) if listed else t.NEVER
            case m.Member(item=item, collection=collection):
                node, elements = self.value(item, env), self.items(collection, env)
                self.compatible(node.type, elements.type, "in", e.line)
                return t.Within(node, elements)
            case m.Exists(path=path):
                return t.Present(self.value(path, env))
            case m.Missing(path=path):
                return t.Not(t.Present(self.value(path, env)))
            case m.Not(expr=inner):
                return t.Not(self.truth(inner, env))
            case m.Logic(op="and", items=items):
                env = self.refined(e, env)
                conditions = []
                for item in items:
                    conditions.append(self.truth(item, env))
                    if conditions[-1] == t.NEVER:
                        return t.NEVER  # the lowering reads no item after it
                return t.All(tuple(conditions))
            case m.Logic(op="or", items=items):
                conditions = [self.truth(item, env) for item in items]
                kept = tuple(c for c in conditions if c != t.NEVER)
                return t.Any(kept) if kept else t.NEVER
            case m.IsKind(expr=inner, kind=kind):
                node = self.names(
                    self.value(inner, env), e.line, "the value before `is`"
                )
                return t.IsA(node, kind)
            case m.After(left=left, right=right):
                first = self.names(self.value(left, env), e.line, "a side of `after`")
                second = self.names(self.value(right, env), e.line, "a side of `after`")
                return t.After(first, second)
            case m.Quant(var=var, collection=collection, of_kind=of_kind, where=where):
                items_ = self.domain(collection, of_kind, env)
                if where is None:
                    return t.Some(var, items_, None)
                inner = self.bind_local(var, items_.type, env, e.line)
                condition = self.truth(where, inner)
                return (
                    t.NEVER if condition == t.NEVER else t.Some(var, items_, condition)
                )
            case m.Call(name="judged" | "passes" as name, args=args):
                node = self.value(args[0], env)
                if not self.is_identity(node.type):
                    self.fail(
                        e.line, f"the subject of {name} must be an entity or record"
                    )
                made = t.Judged if name == "judged" else t.Passed
                return made(node, _name_of(args[1]))
            case m.Call(name="recorded", args=args, kwargs=kwargs):
                subject = self.about(kwargs, env)
                return t.Recorded(self.journal_kinds(_name_of(args[0])), subject)
            case m.Call(name=name) if name in self.c.defines:
                return self.expand(e, env, self.truth)
            case m.Path(names=("already_recorded",)):
                return t.AlreadyRecorded()
            case m.Path() | m.Select():
                node = self.value(e, env)
                if node.type.base != "bool":
                    self.fail(e.line, "a condition must be boolean")
                return t.Holds(node)
            case m.Bool(value=v):
                return t.Fixed(v)
        assert e is not None
        self.unsupported(e.line, f"{_describe(e)} as a condition")

    def domain(self, collection, of_kind, env: dict[str, m.Type]) -> t.Items:
        """The elements of a list, or every instance of a kind."""
        if collection is not None:
            return self.items(collection, env)
        return t.Instances(of_kind, m.Type(of_kind))

    def condition(self, e: m.Expr, seen: frozenset[str] = frozenset()) -> bool:
        """Whether an expression is a condition rather than a stored value."""
        match e:
            case m.Call(name="judged" | "passes" | "recorded"):
                return True
            case m.Path(names=("already_recorded",)):
                return True
            case m.Call(name=name) if name in self.c.defines:
                if name in seen:
                    self.fail(e.line, f"let {name} depends on itself")
                return self.condition(self.c.defines[name].expr, seen | {name})
            case (
                m.Exists() | m.Missing() | m.Not() | m.Logic() | m.Member() | m.IsKind()
            ):
                return True
            case m.After() | m.Quant() | m.Compare():
                return True
        return False

    def refined(self, e: m.Expr, env: dict[str, m.Type]) -> dict[str, m.Type]:
        """The types of the names with the kinds that `x is K` items state."""
        items = e.items if isinstance(e, m.Logic) and e.op == "and" else (e,)
        refined = dict(env)
        for item in items:
            if isinstance(item, m.IsKind) and isinstance(item.expr, m.Path):
                (name,) = item.expr.names[:1]
                if len(item.expr.names) == 1 and name in refined:
                    refined[name] = _narrowed(refined[name], item.kind)
        return refined

    def bind_local(self, var: str, ty: m.Type, env: dict[str, m.Type], line: int):
        if var in env:
            self.fail(line, f"{var} shadows an existing name")
        return {**env, var: ty}

    def expand(self, call: m.Call, env: dict[str, m.Type], read):
        """Read a call of a `let` as its body with the arguments in place of the parameters, so each call has the types of its own arguments."""
        decl = self.c.defines[call.name]
        if call.name in self.inlining:
            self.fail(call.line, f"let {call.name} depends on itself")
        names = [name for name, _ in decl.params]
        given = dict(zip(names, call.args)) | dict(call.kwargs)
        for name, type_name in decl.params:
            ty = self.value(given[name], env).type
            text_literal = ty.base == t.LITERAL and type_name in ("text", "sha")
            if (
                ty.base != type_name
                and not text_literal
                and not self.conforms(ty.base, type_name)
            ):
                self.fail(
                    call.line,
                    f"{call.name} expects {type_name} for {name}, not {ty.base}",
                )
        # The name stays listed while the body is read, so a let that reads itself is caught.
        self.inlining.append(call.name)
        try:
            return read(self.substitute(decl.expr, {n: given[n] for n in names}), env)
        finally:
            self.inlining.pop()

    def substitute(self, e, mapping: dict[str, m.Expr]):
        """The expression with each parameter replaced by its argument, and each item of `some` renamed."""
        match e:
            case m.Path(names=names) if names[0] in mapping:
                arg = mapping[names[0]]
                if isinstance(arg, m.Path):
                    return m.Path(arg.names + names[1:], e.line, e.marked)
                if isinstance(arg, m.Select):
                    return m.Select(arg.base, arg.names + names[1:], e.line, e.marked)
                if len(names) == 1:
                    return arg
                if isinstance(arg, m.Call):
                    return m.Select(arg, names[1:], e.line, e.marked)
                self.fail(e.line, f"cannot select a field from argument {names[0]}")
            case m.Quant(var=var):
                # A name that no source can write keeps a name of the caller apart.
                renamed = f"{var}#{next(self.renamed)}"
                inner = {**mapping, var: m.Path((renamed,), e.line)}
                collection = self.substitute(e.collection, mapping)
                where = self.substitute(e.where, inner)
                return replace(e, var=renamed, collection=collection, where=where)
            case tuple():
                return tuple(self.substitute(item, mapping) for item in e)
        if is_dataclass(e) and not isinstance(e, type):
            changes = {
                f.name: self.substitute(getattr(e, f.name), mapping) for f in fields(e)
            }
            return replace(e, **changes)
        return e

    # Lines

    def context(self, names: set[str], scope: _Scope) -> tuple[str, ...]:
        """The evidence that an expression with these names reads."""
        return tuple(n for n in sorted(names) if n in scope.evidence)

    def evidence_of(self, names: set[str], scope: _Scope) -> list[str]:
        """The evidence that the names read: a name of evidence, or a binding that is bound from evidence, directly or through other bindings."""
        found: list[str] = []
        for name in sorted(names):
            read = [name] if name in scope.evidence else scope.bound_from.get(name, [])
            found += [n for n in read if n not in found]
        return found

    def line_context(
        self, names: set[str], code: m.CodeRef, scope: _Scope
    ) -> tuple[str, ...]:
        """The evidence that a line with a code reads: what its condition reads, and what the arguments of its code read, directly or through a binding. The line says nothing while one of them is missing, so a reported code has every argument that it requires."""
        reads = self.context(names, scope)
        of_code = set().union(*(free_names(arg) for arg in code.args))
        return reads + tuple(
            n for n in self.evidence_of(of_code, scope) if n not in reads
        )

    def reported(
        self,
        site: t.Site,
        code: m.CodeRef | None,
        scope: _Scope,
        env: dict[str, m.Type] | None = None,
    ) -> t.Reported:
        """The code of a line with its arguments: one for each parameter, a condition as a truth value. An entity or a record is its identity."""
        if code is None or not code.args:
            return t.Reported(site)
        env = scope.env if env is None else env
        arguments: list[t.Value | t.Condition] = []
        forms = []
        params = self.c.codes[code.name].params
        for param, arg in zip(params, code.args, strict=True):
            if param.type.is_list:
                self.unsupported(code.line, "a list as an argument of a code")
            if self.condition(arg):
                given = "bool"
                arguments.append(self.truth(arg, env))
            else:
                node = self.value(arg, env)
                arguments.append(node)
                given = node.type.base
            wanted = param.type.base
            form = wanted if wanted in ("int", "bool") else "text"
            # The check states the type of an argument only where the contract does; a number or a truth value of another form than its parameter's would not read as the parameter's type.
            if given != form and (form != "text" or given in ("int", "bool")):
                self.fail(
                    code.line,
                    f"parameter {param.name} of {code.name} is {wanted}, not {given}",
                )
            forms.append((param.name, form))
        made = t.Reported(site, tuple(arguments), tuple(forms))
        self.with_arguments.append(made)
        return made

    def ordered(self, bindings: dict[str, m.Evidence | m.Binding]) -> list:
        """The bindings, each after the bindings that it reads."""
        order, state = [], {}

        def visit(name: str, chain: list[str]) -> None:
            if state.get(name) == "done":
                return
            if state.get(name) == "active":
                self.fail(
                    bindings[name].line,
                    f"cyclic bindings: {' -> '.join(chain + [name])}",
                )
            state[name] = "active"
            for dep in sorted(free_names(bindings[name].expr) & bindings.keys()):
                visit(dep, chain + [name])
            state[name] = "done"
            order.append(bindings[name])

        for name in bindings:
            visit(name, [])
        return order

    def bindings(
        self, decls: list[m.Evidence | m.Binding], scope: _Scope, title: str
    ) -> tuple[t.Evidence | t.Binding, ...]:
        """The bindings of one scope, in the order given. The code of an evidence reads every evidence of its scope, as values that may be missing, so its arguments are read once all of them are bound."""
        read: list[
            tuple[m.Evidence | m.Binding, t.Value, tuple[str, ...], t.Site | None]
        ] = []
        for decl in decls:
            reads = self.context(free_names(decl.expr), scope)
            node = self.value(decl.expr, scope.env)
            # The name has no value while evidence that its expression reads is missing.
            scope.env[decl.name] = _maybe(node.type) if reads else node.type
            site = None
            if isinstance(decl, m.Binding):
                scope.bound_from[decl.name] = self.evidence_of(
                    free_names(decl.expr), scope
                )
            else:
                base = node.type.base
                kind = self.c.kinds.get(base)
                if not (
                    base.startswith(t.EVENT) or (kind is not None and kind.is_record)
                ):
                    self.fail(
                        decl.line, "evidence must bind a record or a recorded event"
                    )
                assert (
                    decl.code is not None
                )  # the check reports evidence without a code
                site = self.site(decl.line, title, f"evidence {decl.name}", decl.code)
                scope.evidence.add(decl.name)
            read.append((decl, node, reads, site))
        made: list[t.Evidence | t.Binding] = []
        for decl, node, reads, site in read:
            if site is None:
                made.append(t.Binding(decl.name, node, reads))
            else:
                assert isinstance(decl, m.Evidence)
                reported = self.reported(site, decl.code, scope)
                made.append(t.Evidence(decl.name, node, reads, reported))
        return tuple(made)

    def body(self, body: m.Body, outer: _Scope, title: str) -> t.Body:
        assert body.ensures is None  # the check refuses it
        scope = outer.copy()
        own: dict[str, m.Evidence | m.Binding] = {
            d.name: d for d in [*body.evidence, *body.bindings]
        }
        bindings = self.bindings(self.ordered(own), scope, title)
        requires = tuple(self.constraint(c, scope, title) for c in body.requires)
        outcomes = self.outcomes(body.outcomes, scope, title)
        cites = tuple(
            t.Cite(
                self.names(self.value(e, scope.env), e.line, "a citation"),
                self.context(free_names(e), scope),
            )
            for e in body.citations
        )
        whens = []
        for when in body.whens:
            reads, condition, inner = self.when(when.condition, scope)
            where = f"{title}, when at line {when.line}"
            whens.append(t.When(condition, reads, self.body(when.body, inner, where)))
        otherwise = None
        if body.otherwise is not None:
            # It applies when no `when` beside it holds and the evidence that they read is present.
            names = set().union(*(free_names(w.condition) for w in body.whens))
            where = f"{title}, otherwise at line {body.otherwise.line}"
            otherwise = t.Otherwise(
                self.context(names, scope),
                self.body(body.otherwise.body, scope.copy(), where),
            )
        return t.Body(bindings, requires, outcomes, cites, tuple(whens), otherwise)

    def when(
        self, condition: m.Expr, scope: _Scope
    ) -> tuple[tuple[str, ...], t.Condition, _Scope]:
        """What a `when` reads, its condition, and the scope under it."""
        reads = self.context(free_names(condition), scope)
        node = self.truth(condition, scope.env)
        inner = scope.copy()
        inner.env = self.refined(condition, scope.env)
        return reads, node, inner

    def constraint(
        self, c: m.Constraint, scope: _Scope, title: str
    ) -> t.Require | t.RequireAll | t.When:
        match c:
            case m.Require(expr=expr, code=code):
                site = self.site(c.line, title, "requires", code)
                reads = self.line_context(free_names(expr), code, scope)
                condition = self.truth(expr, scope.env)
                return t.Require(condition, reads, self.reported(site, code, scope))
            case m.RequireAll():
                return self.require_all(c, scope, title)
            case m.RequireWhen(condition=condition, constraints=constraints):
                reads, node, inner = self.when(condition, scope)
                lines = tuple(self.constraint(c, inner, title) for c in constraints)
                return t.When(node, reads, t.Body(requires=lines))
        raise TypeError(f"the tree has no line for {type(c).__name__}")

    def require_all(self, r: m.RequireAll, scope: _Scope, title: str) -> t.RequireAll:
        site = self.site(r.line, title, f"all {r.var}", r.code)
        names = free_names(r.collection) | free_names(r.where)
        for p in r.predicates:
            names |= free_names(p)
        # The arguments of the code read the names around the `all`, not its item.
        reads = self.line_context(names - {r.var}, r.code, scope)
        items_ = self.domain(r.collection, r.of_kind, scope.env)
        inner = self.bind_local(r.var, items_.type, scope.env, r.line)
        where = None if r.where is None else self.truth(r.where, inner)
        condition: t.Condition = t.Fixed(True)
        if where != t.NEVER:  # the lowering reads no predicate of an `all` over nothing
            condition = self.truth(m.Logic("and", r.predicates, r.line), inner)
        reported = self.reported(site, r.code, scope)
        return t.RequireAll(r.var, items_, where, condition, reads, reported)

    def outcomes(
        self, outcomes: list[m.Outcome], scope: _Scope, title: str
    ) -> tuple[t.Outcome, ...]:
        names: set[str] = set()  # what the conditions read
        beside: list[t.Condition] = []  # the conditions, typed
        made = []
        for o in outcomes:
            site = self.site(o.line, title, "outcome", o.code)
            env = scope.env
            condition: t.Condition = t.Fixed(True)
            if o.condition is not None:
                names |= free_names(o.condition)
                reads = self.line_context(free_names(o.condition), o.code, scope)
                condition = self.truth(o.condition, scope.env)
                beside.append(condition)
                # The arguments read what the condition guards.
                env = self.refined(o.condition, scope.env)
            elif o.otherwise:
                # No condition beside it holds, and the evidence that they read is present. The grammar puts `otherwise` last, so every condition is read by now.
                reads = self.line_context(names, o.code, scope)
                condition = t.Not(t.Any(tuple(beside)))
            else:
                reads = self.line_context(set(), o.code, scope)
            reported = self.reported(site, o.code, scope, env)
            made.append(t.Outcome(condition, reads, reported))
        return tuple(made)

    # Blocks

    def events_of(self, targets: tuple[m.Target, ...]) -> list[str] | None:
        """The events that a block applies to, in the order of their declaration; None for `any`."""
        events: list[str] = []
        for target in targets:
            if target.name == "any":
                return None
            group = self.c.groups.get(target.name)
            for name in [n for n, _ in group.members] if group else [target.name]:
                if name not in events:
                    events.append(name)
        return events

    def start(self, targets, label: str | None) -> tuple[_Scope, list[str] | None]:
        """The scope of a block for these targets, and its events."""
        events = self.events_of(targets)
        param = targets[0].param
        subjects = {self.c.events[e].subject for e in events or []}
        subject = m.Type(subjects.pop() if len(subjects) == 1 else m.ANY_KIND)
        self.label = label
        self.payload = {}
        self.events = events
        if events:
            carried = [{f.name: f for f in self.c.events[e].carries} for e in events]
            self.payload = {
                n: replace(
                    f,
                    type=replace(
                        f.type, optional=any(c[n].type.optional for c in carried)
                    ),
                )
                for n, f in carried[0].items()
                if all(n in c for c in carried)
            }
        return _Scope({param: subject} if param else {}), events

    def shared_evidence(self, decl: m.EvidenceFor) -> t.Shared:
        title = f"evidence for {', '.join(target.name for target in decl.targets)}"
        scope, events = self.start(decl.targets, decl.label)
        assert events is not None  # the check rejects `evidence for any`
        ordered = self.ordered({ev.name: ev for ev in decl.evidence})
        bindings = self.bindings(ordered, scope, title)
        self.shared.append(
            (set(events), {ev.name: scope.env[ev.name] for ev in decl.evidence})
        )
        evidence = tuple(b for b in bindings if isinstance(b, t.Evidence))
        return t.Shared(tuple(events), decl.targets[0].param, evidence)

    def block(self, block: m.Block) -> t.Block:
        names = ", ".join(target.name for target in block.targets)
        if block.kind == "event":
            title = f"event {names} by {block.actor}"
        else:
            title = f"guard for {names}"
        scope, events = self.start(block.targets, block.label)
        shared = []
        for index, (covered, types) in enumerate(self.shared):
            # A block reads the evidence of a declaration that covers all its events (§2.8).
            if events and set(events) <= covered:
                for name in sorted(types):
                    scope.env[name] = types[name]
                    scope.evidence.add(name)
                    shared.append((name, index))
        return t.Block(
            None if events is None else tuple(events),
            block.actor,
            block.kind == "event",
            block.targets[0].param,
            tuple(shared),
            self.body(block.body, scope, title),
        )

    def contract(self) -> t.Contract:
        c = self.c
        shared = tuple(self.shared_evidence(decl) for decl in c.evidence_for)
        blocks = tuple(self.block(block) for block in c.blocks)
        deny, cite = c.default_deny, c.missing_citation
        assert deny and cite  # the check reports a contract without them
        nevers = []
        for never in c.nevers:
            # A prohibited event reports the code of default deny at the prohibition.
            self.label = never.label
            site = self.site(never.line, "never", "prohibition", deny.code)
            events = tuple(event for event, _ in never.events)
            nevers.append(t.Never(events, t.Reported(site)))
        self.label = deny.label
        denied = t.Reported(self.site(deny.line, "contract", "default deny", deny.code))
        self.label = cite.label
        cited = t.Reported(
            self.site(cite.line, "contract", "missing citation", cite.code)
        )
        reports = []
        for report in c.reports:
            self.label = report.label
            site = self.site(report.line, f"report {report.name}", "report", "")
            reports.append(
                t.Report(
                    report.name, report.sections, report.empty, report.statuses, site
                )
            )
        return t.Contract(
            file=c.file,
            codes=tuple((code.name, code.form, code.rank) for code in c.codes.values()),
            entities=frozenset(k.name for k in c.kinds.values() if not k.is_one),
            records=frozenset(k.name for k in c.kinds.values() if k.is_record),
            unions=tuple((u.name, u.kinds) for u in c.unions.values()),
            operations=tuple(
                (e.name, e.operation) for e in c.events.values() if e.operation
            ),
            shared=shared,
            blocks=blocks,
            nevers=tuple(nevers),
            deny=denied,
            cite=cited,
            reports=tuple(reports),
            sites=tuple(self.sites),
            with_arguments=tuple(self.with_arguments),
        )


def _maybe(ty: m.Type) -> m.Type:
    """The type of a value of this type that may be missing."""
    return replace(ty, optional=True)


def _narrowed(ty: m.Type, kind: str) -> m.Type:
    """The type of a name that `is` narrows to a kind. As a value of another kind than its own, the name may be missing: the entity may be of another kind, and a field that is read through the name is then missing."""
    return ty if ty.base == kind else m.Type(kind, optional=True)


def _name_of(e: m.Expr) -> str:
    """The declared name that a built-in takes as an argument; the check proved it a bare name."""
    assert isinstance(e, m.Path)
    return e.names[0]


def _describe(e) -> str:
    if isinstance(e, m.Call):
        return f"`{e.name}(...)`"
    return "a list literal" if isinstance(e, m.ListLit) else type(e).__name__


def typed(contract: m.Contract) -> t.Contract:
    """The typed tree of a contract (vard.tree), which the evaluator reads. A contract with a diagnostic of `check` has none, and neither has one with a construct that cannot be run: both are a `CompileError`, with the first diagnostic or that construct."""
    for diagnostic in check(contract).diagnostics:
        raise CompileError(contract.file, diagnostic.line, diagnostic.message)
    return _Builder(contract).contract()


def datalog_labels(path: str) -> set[str]:
    """Refusal-rule labels in the ```prolog fences of a Datalog contract."""
    text = "\n".join(
        re.findall(r"```prolog\n(.*?)```", FilePath(path).read_text(), re.DOTALL)
    )
    return set(re.findall(r'refuse\("\w+", "([A-Z][A-Z0-9-]+)"\)', text))
