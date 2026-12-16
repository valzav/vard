"""Decide an attempt from the typed tree of a contract (vard.tree).

The evaluator reads the tree that `vard.check.typed` gives and one snapshot, and gives a `Verdict`: the codes that the lines of the contract contribute, each at its site, the outcome that ranks first among them, the witnesses, the arguments of the codes, and the errors of a report (docs/language-reference.md §3).

A value is one text, number, or truth value, or it is missing. A condition that reads a missing value does not hold. A line that reads missing evidence says nothing.

A node that the evaluator does not know is an error and never a value, so no attempt is admitted by a case that is not written.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import NoReturn

from vard import model as m
from vard import tree as t
from vard.snapshot import RESERVED

Scalar = str | int | bool
Env = dict[str, Scalar | None]

ADMITTED = ("admitted", "none", "none")


@dataclass(frozen=True)
class Unit:
    """What a mutation run takes out of a contract: every contribution of one site, one argument of the code of a site, or one error of a report. A contract states each on one line, so a unit that no scenario misses shows a line that the scenarios do not test."""

    kind: str  # "contribution", "argument", or "error"
    site: str
    part: int | str | None = None  # the position of an argument, or the error's message


@dataclass(frozen=True)
class Verdict:
    """What a contract says of one snapshot. `outcome` holds a row of form, code, and site for each site that contributes the code that ranks first, the row `ADMITTED` when the attempt has no contribution, and nothing for a snapshot without an attempt. `arguments` holds rows of site, position, and value."""

    outcome: frozenset[tuple[str, str, str]]
    contributions: frozenset[tuple[str, str]]
    witnesses: frozenset[tuple[str, str]]
    arguments: frozenset[tuple[str, int, Scalar]]
    errors: frozenset[tuple[str, str]]


def units(contract: t.Contract) -> list[Unit]:
    """The units of a contract, in the order of `Contract.sites`. An outcome whose condition never holds has no contribution to take out, and neither has an `all` whose `where` never holds."""
    found: dict[Unit, None] = {}
    by_site = {made.site.id: made for made in contract.with_arguments}
    silent = {site for block in contract.blocks for site in _silent(block.body)}
    for site in contract.sites:
        if site.construct == "report":
            continue
        if site.id not in silent:
            found[Unit("contribution", site.id)] = None
        made = by_site.get(site.id)
        for position in range(len(made.arguments) if made else 0):
            found[Unit("argument", site.id, position)] = None
    for report in contract.reports:
        for message in _report_messages(report):
            found[Unit("error", report.site.id, message)] = None
    return list(found)


def _silent(body: t.Body) -> Iterator[str]:
    """The sites of the lines of a scope, and of the scopes under it, that contribute in no snapshot."""
    for line in body.outcomes:
        if line.condition == t.NEVER:
            yield line.reported.site.id
    scopes = [body]
    while scopes:
        for line in scopes.pop().requires:
            if isinstance(line, t.When):
                scopes.append(line.body)
            elif isinstance(line, t.RequireAll) and line.where == t.NEVER:
                yield line.reported.site.id
    for inner in [*body.whens, *filter(None, [body.otherwise])]:
        yield from _silent(inner.body)


def shown(value: Scalar) -> str:
    """A value as a witness and a quoted text show it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class World:
    """One snapshot, as the evaluator reads it. The snapshot is one that `vard.snapshot.to_relations` accepts, which is the check of a snapshot."""

    def __init__(self, contract: t.Contract, snapshot: dict):
        self.kinds: dict[str, str] = {}  # identity -> its kind
        # identity -> its fields; for a recorded entry of an event, what it carries
        self.fields: dict[str, dict] = {}
        self.events: dict[str, str] = {}  # identity of a recorded entry -> its event
        # what is recorded, in its order: the kind or the event, the subject, the identity
        self.journal: list[tuple[str, str, str]] = []
        self.place: dict[str, int] = {}  # identity -> its position in the journal
        self.subject: dict[str, str] = {}  # identity of an entry -> its subject
        self.judged: set[tuple[str, str]] = set()
        self.passed: set[tuple[str, str]] = set()
        self.attempt: tuple[str, str, str] | None = None  # actor, event, subject
        self.payload: dict = {}
        self.cites: set[str] = set()
        self.report: dict | None = snapshot.get("report")
        self.unions = dict(contract.unions)
        self.entities = contract.entities
        if self.report is not None:
            return
        about: dict[str, str] = {}
        for kind, instances in snapshot.items():
            if kind in RESERVED:
                continue
            for ident, fields in instances.items():
                self.kinds[ident] = kind
                # `about` names the subject of a record and is no field of it.
                self.fields[ident] = {k: v for k, v in fields.items() if k != "about"}
                if kind in contract.records:
                    # A record of a kind without `about` is its own subject.
                    about[ident] = fields.get("about", ident)
        for position, item in enumerate(snapshot.get("journal", []), 1):
            if isinstance(item, str):
                entry = (self.kinds[item], about[item], item)
            else:
                entry = (item["event"], item["subject"], item["id"])
                self.events[item["id"]] = item["event"]
                self.fields[item["id"]] = item.get("payload", {})
            self.journal.append(entry)
            self.place[entry[2]] = position
            self.subject[entry[2]] = entry[1]
        self.judged = {(subject, name) for subject, name in snapshot.get("judged", [])}
        self.passed = {(subject, name) for subject, name in snapshot.get("passed", [])}
        attempt = snapshot["attempt"]
        self.attempt = (attempt["actor"], attempt["event"], attempt["subject"])
        self.payload = attempt.get("payload", {})
        self.cites = set(attempt.get("cites", []))

    def is_a(self, ident: str, kind: str) -> bool:
        own = self.kinds.get(ident)
        if own is None:
            return False
        if kind == m.ANY_KIND:
            return own in self.entities
        return own == kind or own in self.unions.get(kind, ())

    def instances(self, kind: str) -> list[str]:
        return [ident for ident in self.kinds if self.is_a(ident, kind)]


def decide(
    contract: t.Contract, snapshot: dict, without: Unit | None = None
) -> Verdict:
    """What the contract says of the snapshot; with `without`, what it says once that unit is taken out."""
    return _Run(contract, World(contract, snapshot), without).verdict()


def _unknown(node: object) -> NoReturn:
    raise TypeError(f"the evaluator does not know {type(node).__name__}")


class _Run:
    def __init__(self, contract: t.Contract, world: World, without: Unit | None):
        self.c = contract
        self.w = world
        self.without = without
        self.contributions: set[tuple[str, str]] = set()
        self.witnesses: set[tuple[str, str]] = set()
        self.arguments: set[tuple[str, int, Scalar]] = set()
        self.must_cite: set[str] = set()
        self.operations = dict(contract.operations)
        self.attempt: tuple[str, str, str]  # the actor, the event, and the subject

    # Values

    def value(self, node: t.Value, env: Env) -> Scalar | None:
        w = self.w
        match node:
            case t.Literal(value=value):
                return value
            case t.Text(parts=parts):
                values = [self.value(part, env) for part in parts]
                if any(value is None for value in values):
                    return None
                return "".join(shown(value) for value in values if value is not None)
            case t.Name(name=name):
                return env[name]
            case t.One(kind=kind):
                return next((i for i, k in w.kinds.items() if k == kind), None)
            case t.Attempted(part="actor"):
                return self.attempt[0]
            case t.Attempted(part="event"):
                return self.attempt[1]
            case t.Attempted(part="operation"):
                return self.operations.get(self.attempt[1])
            case t.Payload(name=name):
                return w.payload.get(name)
            case t.Field(of=of, owner=owner, name=name):
                ident = self.value(of, env)
                if not isinstance(ident, str) or w.kinds.get(ident) != owner:
                    return None
                return w.fields[ident].get(name)
            case t.Carried(of=of, event=event, name=name):
                ident = self.value(of, env)
                if not isinstance(ident, str) or w.events.get(ident) != event:
                    return None
                return w.fields[ident].get(name)
            case t.Subject(of=of):
                ident = self.value(of, env)
                return w.subject.get(ident) if isinstance(ident, str) else None
            case t.Count(of=of):
                items = self.items(of, env)
                return None if items is None else len(items)
            case t.Latest():
                return self.latest(node, env)
        _unknown(node)

    def latest(self, node: t.Latest, env: Env) -> str | None:
        about = None
        if node.about is not None:
            about = self.value(node.about, env)
            if about is None:
                return None
        found = None
        for kind, subject, ident in self.w.journal:
            if kind not in node.kinds or (node.about is not None and subject != about):
                continue
            if node.where is None or self.holds(node.where, {**env, "it": ident}):
                found = ident
        return found

    def items(self, node: t.Items, env: Env) -> list | None:
        """The items of a list or the instances of a kind; None while the owner of the list is missing."""
        w = self.w
        match node:
            case t.Instances(kind=kind):
                return w.instances(kind)
            case t.Elements(of=t.Payload(name=name)):
                return w.payload.get(name, [])
            case t.Elements(of=t.Field(of=of, owner=owner, name=name)):
                ident = self.value(of, env)
                if not isinstance(ident, str):
                    return None
                return (
                    w.fields[ident].get(name, []) if w.kinds.get(ident) == owner else []
                )
            case t.Elements(of=t.Carried(of=of, event=event, name=name)):
                ident = self.value(of, env)
                if not isinstance(ident, str):
                    return None
                return (
                    w.fields[ident].get(name, [])
                    if w.events.get(ident) == event
                    else []
                )
        _unknown(node)

    # Conditions

    def holds(self, node: t.Condition, env: Env) -> bool:
        w = self.w
        match node:
            case t.Compare(op=op, left=left, right=right):
                a, b = self.value(left, env), self.value(right, env)
                return a is not None and b is not None and _compare(op, a, b)
            case t.Agrees(value=value, condition=condition, equal=equal):
                given = self.value(value, env)
                if not isinstance(given, bool):
                    return False
                return (given == self.holds(condition, env)) == equal
            case t.Among(item=item, options=options):
                given = self.value(item, env)
                if given is None:
                    return False
                return any(self.value(option, env) == given for option in options)
            case t.Within(item=item, items=items):
                given = self.value(item, env)
                return given is not None and given in (self.items(items, env) or [])
            case t.Present(value=value):
                return self.value(value, env) is not None
            case t.Not(condition=condition):
                return not self.holds(condition, env)
            case t.All(conditions=conditions):
                return all(self.holds(condition, env) for condition in conditions)
            case t.Any(conditions=conditions):
                return any(self.holds(condition, env) for condition in conditions)
            case t.IsA(value=value, kind=kind):
                ident = self.value(value, env)
                return isinstance(ident, str) and w.is_a(ident, kind)
            case t.After(left=left, right=right):
                first = self.value(left, env)
                if not isinstance(first, str) or first not in w.place:
                    return False
                second = self.value(right, env)
                if second is None:
                    return True  # what was never recorded did not come first
                return (
                    isinstance(second, str)
                    and second in w.place
                    and w.place[first] > w.place[second]
                )
            case t.Some(var=var, items=items, where=where):
                found = self.items(items, env) or []
                if where is None:
                    return bool(found)
                return any(self.holds(where, {**env, var: item}) for item in found)
            case t.Judged(value=value, judgment=judgment):
                return (self.value(value, env), judgment) in w.judged
            case t.Passed(value=value, check=check):
                return (self.value(value, env), check) in w.passed
            case t.Recorded(kinds=kinds, about=about):
                if about is None:
                    return any(kind in kinds for kind, _, _ in w.journal)
                given = self.value(about, env)
                return given is not None and any(
                    kind in kinds and subject == given for kind, subject, _ in w.journal
                )
            case t.AlreadyRecorded():
                return any(self.attempt[1:] == entry[:2] for entry in w.journal)
            case t.Holds(value=value):
                return self.value(value, env) is True
            case t.Fixed(value=value):
                return value
        _unknown(node)

    # Lines

    def present(self, reads: tuple[str, ...], env: Env) -> bool:
        """Whether the evidence that a line reads is there."""
        return all(env[name] is not None for name in reads)

    def contribute(self, made: t.Reported) -> bool:
        """Record that a line reports its code; whether the contract then reports it at the line's site."""
        site = made.site
        if self.without != Unit("contribution", site.id):
            self.contributions.add((site.code, site.id))
        return (site.code, site.id) in self.contributions

    def report_arguments(self, made: t.Reported, env: Env) -> None:
        """The arguments of the code of a line that reports: a condition gives whether it holds, and a value that is missing gives no argument."""
        for position, argument in enumerate(made.arguments):
            if self.without == Unit("argument", made.site.id, position):
                continue
            if isinstance(argument, t.Value):
                value = self.value(argument, env)
            else:
                value = self.holds(argument, env)
            if value is not None:
                self.arguments.add((made.site.id, position, value))

    def bindings(self, lines: tuple[t.Evidence | t.Binding, ...], env: Env) -> None:
        missing = []
        for line in lines:
            read = self.present(line.reads, env)
            value = self.value(line.value, env) if read else None
            env[line.name] = value
            if isinstance(line, t.Binding):
                continue
            if isinstance(value, str):
                self.must_cite.add(value)
            elif read and self.contribute(line.reported):
                missing.append(line)
        # The code of missing evidence reads every name of its scope.
        for line in missing:
            self.report_arguments(line.reported, env)

    def body(self, body: t.Body, outer: Env) -> None:
        env = dict(outer)
        self.bindings(body.bindings, env)
        for line in body.requires:
            self.require(line, env)
        for line in body.outcomes:
            reports = self.present(line.reads, env) and self.holds(line.condition, env)
            if reports and self.contribute(line.reported):
                self.report_arguments(line.reported, env)
        for line in body.cites:
            value = (
                self.value(line.value, env) if self.present(line.reads, env) else None
            )
            if isinstance(value, str):
                self.must_cite.add(value)
        applied = [self.when(when, env) for when in body.whens]
        other = body.otherwise
        if other is not None and self.present(other.reads, env) and not any(applied):
            self.body(other.body, env)

    def when(self, when: t.When, env: Env) -> bool:
        """Read the lines under a `when` while it applies; whether it does."""
        applies = self.present(when.reads, env) and self.holds(when.condition, env)
        if applies:
            self.body(when.body, env)
        return applies

    def require(self, line: t.Require | t.RequireAll | t.When, env: Env) -> None:
        match line:
            case t.When():
                self.when(line, env)
            case t.Require(condition=condition, reads=reads, reported=made):
                failed = self.present(reads, env) and not self.holds(condition, env)
                if failed and self.contribute(made):
                    self.report_arguments(made, env)
            case t.RequireAll(reported=made):
                if not self.present(line.reads, env):
                    return
                failed = False
                for item in self.items(line.items, env) or []:
                    inner = {**env, line.var: item}
                    if line.where is not None and not self.holds(line.where, inner):
                        continue
                    if not self.holds(line.condition, inner):
                        failed = True
                        self.witnesses.add((made.site.id, shown(item)))
                if failed and self.contribute(made):
                    self.report_arguments(made, env)
            case _:
                _unknown(line)

    # The contract

    def attempted(self, actor: str, event: str, subject: str) -> None:
        self.attempt = (actor, event, subject)
        shared: list[Env] = []
        for decl in self.c.shared:
            env: Env = {}
            if event in decl.events:
                if decl.subject:
                    env[decl.subject] = subject
                self.bindings(decl.bindings, env)
            shared.append(env)
        granted = False
        for block in self.c.blocks:
            if block.events is not None and event not in block.events:
                continue
            if block.actor is not None and block.actor != actor:
                continue
            granted = granted or block.grants
            # Shared evidence of the subject's name stands for the name, as the check reads it.
            env = {block.subject: subject} if block.subject else {}
            env |= {name: shared[index].get(name) for name, index in block.shared}
            self.body(block.body, env)
        for never in self.c.nevers:
            if event in never.events:
                self.contribute(never.reported)
        if not granted:
            self.contribute(self.c.deny)
        uncited = self.must_cite - self.w.cites
        if uncited:
            self.contribute(self.c.cite)
            self.witnesses |= {(self.c.cite.site.id, ident) for ident in uncited}

    def outcome(self) -> Iterator[tuple[str, str, str]]:
        codes = {name: (form, rank) for name, form, rank in self.c.codes}
        ranks = [codes[code][1] for code, _ in self.contributions if code in codes]
        for code, site in self.contributions:
            if code in codes and codes[code][1] == min(ranks):
                yield codes[code][0], code, site
        if self.w.attempt is not None and not self.contributions:
            yield ADMITTED

    def errors(self) -> Iterator[tuple[str, str]]:
        report = self.w.report
        if report is None:
            return
        for declared in self.c.reports:
            if declared.name != report["by"]:
                continue
            for message in _report_errors(declared, report, self.c.codes):
                if self.without != Unit("error", declared.site.id, message):
                    yield message, declared.site.id

    def verdict(self) -> Verdict:
        if self.w.attempt is not None:
            self.attempted(*self.w.attempt)
        return Verdict(
            frozenset(self.outcome()),
            frozenset(self.contributions),
            frozenset(self.witnesses),
            frozenset(self.arguments),
            frozenset(self.errors()),
        )


def _compare(op: str, a: Scalar, b: Scalar) -> bool:
    match op:
        case "==":
            return a == b
        case "!=":
            return a != b
    if type(a) is int and type(b) is int:  # a truth value has no order
        match op:
            case "<":
                return a < b
            case "<=":
                return a <= b
            case ">":
                return a > b
            case ">=":
                return a >= b
    raise TypeError(f"the evaluator cannot apply {op} to {a!r} and {b!r}")


def _status_forms(report: t.Report) -> str:
    """The message for a status whose form the report does not declare."""
    forms = list(report.statuses)
    named = forms[0] if len(forms) == 1 else ", ".join(forms[:-1]) + ", or " + forms[-1]
    return f"status form is not {named}"


def _report_messages(report: t.Report) -> list[str]:
    """Every error that a report of this form can have."""
    return [
        "heading out of order",
        "heading missing",
        *(
            [f"empty section must say {report.empty}"]
            if report.empty is not None
            else []
        ),
        "not exactly one status line",
        *([_status_forms(report)] if report.statuses else []),
        "code not declared for its form",
    ]


def _report_errors(
    declared: t.Report, report: dict, codes: tuple[tuple[str, str, int], ...]
) -> Iterator[str]:
    """The errors of a written report against its declared form."""
    wanted = set(enumerate(declared.sections, 1))
    written = set(enumerate(report.get("headings", []), 1))
    statuses = {tuple(status) for status in report.get("statuses", [])}
    if written - wanted:
        yield "heading out of order"
    if wanted - written:
        yield "heading missing"
    if declared.empty is not None and "" in report.get("bodies", {}).values():
        yield f"empty section must say {declared.empty}"
    if len(statuses) != 1:
        yield "not exactly one status line"
    if declared.statuses and any(form not in declared.statuses for form, _ in statuses):
        yield _status_forms(declared)
    # A `done` outcome carries no code; every other form names a code of that form.
    known = {(name, form) for name, form, _ in codes}
    if any(form != "done" and (code, form) not in known for form, code in statuses):
        yield "code not declared for its form"
