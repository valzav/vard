"""Decide an attempt of an event from the typed tree of an application model (vard.app_tree).

The input is the relations that the reader of a snapshot fills (vard.app_snapshot), which stays the check of a snapshot. The answer has the outcome, the contributions, the arguments of the reported codes, and the sites of the evaluation errors (docs/language-reference.md §5).

`check` says the same of a state that a host loads, from the tree of the invariants and of the refinements of stored fields (§4.8): the outcome, the broken lines, and the sites of the evaluation errors.

`verify` says of the state after an attempt what §6 asks: whether the state conforms, the lines that it breaks, the sites of the evaluation errors, and the effects of an admitted attempt with their arguments. It also gives what a model step reads (vard.step): the state after the event that the defining lines and the frame give, and the value of each field of the response that the event computes.

A value is None where it is missing. A number is exact: an `int`, or a `Fraction`, which has no limit of size. An error value (`Err`) is a value, and a line that needs one has an evaluation error. A text, a value of an enum, a date, a timestamp, and a JSON value are texts, as a snapshot holds them. A record is a reference to a stored one (`Ref`), an argument or a field of one that holds a struct or an input (`Given`), a struct that a host value gives (`Held`), an item of a list of structures that the response holds (`Item`), or what a constructor or `with` builds (`Built`).

A node of a kind that the evaluator does not know is an error, and never a value.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from typing import NoReturn

from vard import app_tree as t
from vard.app_snapshot import ABSENT
from vard.decimals import DecimalError, canonical, parse, places
from vard.evaluator import ADMITTED
from vard.model import INT_RANGE
from vard.parse import CompileError
from vard.relations import (
    arg_relation,
    composite_key,
    field_relation,
    host_field_relation,
    host_given_relation,
    host_item_relation,
    host_relation,
    rank_relation,
    response_given_relation,
    response_item_relation,
    response_relation,
    set_relation,
    state_relation,
    whole_item,
)
from vard.schema import WHOLE, Sort
from vard.tree import Site
from vard.unicode import RANGES

COLLECTIONS = ("list", "set")
# The sorts of a field that holds a structure.
NESTED = ("input", "struct", "group")
VALID = ("valid", "none", "none")
CONFORMS = ("conforms", "none")


@dataclass(frozen=True)
class Unit:
    """What a mutation run takes out of an admission: one contribution that the tree states, or one value of an argument of a code.

    For a contribution, `part` counts the contributions of the site in the order of the lines. The default deny and a requirement state one, `all` states one for each predicate, and a refinement or a rule of a type states one for each argument that has the type. For an argument, `part` is its position and `value` counts its values: a set that a line writes out has one for each member, and any other argument has one.

    Out of the check of the state after an event a run takes every mismatch of one site (`mismatch`), the calls of one effect (`effect`), or one value of an argument of an effect (`effect_arg`, with `part` and `value` as for an argument of a code).
    """

    kind: str  # "contribution", "argument", "mismatch", "effect", or "effect_arg"
    site: str
    part: int = 0
    value: int = 0


@dataclass(frozen=True)
class Verdict:
    """What an event says of one attempt. `outcome` holds a row of form, code, and site for each site that contributes the code that ranks first, the row `ADMITTED` when no line contributes, and a row for each site with an evaluation error, which beats both. `arguments` holds rows of site, position, and the text of a value; an argument that is spelled is its spelling, and `values` holds it again as JSON in the form that a snapshot gives a value of its type."""

    outcome: frozenset[tuple[str, str, str]]
    contributions: frozenset[tuple[str, str]]
    arguments: frozenset[tuple[str, int, str]]
    errors: frozenset[str]
    values: frozenset[tuple[str, int, str]] = frozenset()
    # The site and the position of each argument of a set of records that the host does not give, which has no value, as a missing value has none; an empty set has a value.
    absent: frozenset[tuple[str, int]] = frozenset()


@dataclass(frozen=True)
class Checked:
    """What the model says of a loaded state. `outcome` holds a row for each site with an evaluation error; else a row of `mismatch` for each broken line that names no code; else a row of form, code, and site for each site that reports the code that ranks first; else the row `VALID`. `broken` holds the code, or an empty text, and the site of each broken line."""

    outcome: frozenset[tuple[str, str, str]]
    broken: frozenset[tuple[str, str]]
    errors: frozenset[str]


@dataclass(frozen=True)
class Conformance:
    """What the model says of the state after an attempt (§6). `transition` holds a row of `error` for each site with an evaluation error; else a row of `mismatch` for each site that the state breaks; else the row `CONFORMS`. `mismatches` and `errors` hold those sites. `effects` holds each effect of an admitted attempt as its site, its item, and its action, and `arguments` each value of an argument of one, as the site, the item, the position, and the value as text.

    `next` and `computed` are what a model step reads, and are empty where `verify` is not asked for a step: the state after the event that the defining lines and the frame give, as the state, the key of a record, a field, and its value as text, and the value of each field of the response that the event computes, as text. They read the state after only where a line of the event does."""

    transition: frozenset[tuple[str, str]]
    mismatches: frozenset[str]
    errors: frozenset[str]
    effects: frozenset[tuple[str, str, str]]
    arguments: frozenset[tuple[str, str, int, str]]
    next: frozenset[tuple[str, object, str, str]]
    computed: frozenset[tuple[str, str]]
    # The site, the item, and the position of each argument of an effect that is a set of records that the host does not give.
    absent: frozenset[tuple[str, str, int]] = frozenset()


@dataclass(frozen=True)
class Err:
    """An error value, which a division by zero gives. A read of a host function without a row for its arguments gives no value: it is an evaluation error of the line, and the value is missing."""

    text: str


@dataclass(frozen=True)
class Item:
    """An item of a list of structures that the response holds, at its position."""

    name: str
    position: int


@dataclass(frozen=True)
class Ref:
    """A reference to a stored record. `state` is None for a host value that names a record without its state. `when` names the relations that hold the record: `before` or `after` for a state before or after the event, the relations of a field of the response, or those of the host value that holds the record, with `args` the arguments of that host value."""

    state: str | None
    when: str
    key: object
    sort: Sort
    args: tuple = ()
    # A record that the response holds, read as the field of the response: a copy, which `==` compares by its fields. Read through a field that refers to it, it is a reference.
    copy: bool = False


@dataclass(frozen=True)
class Given:
    """An input or a struct that the attempt gives, at a path through its arguments."""

    path: tuple[str, ...]
    sort: Sort


@dataclass(frozen=True, eq=False)
class Changed:
    """What `changed(p, r)` gives: the patch `p`, of which only the fields that it sets to a value other than the value of the record `r` are set (§5.2)."""

    patch: object
    record: object
    sort: Sort
    # Whether it is there: one whose record is missing stays, so a line that reads it still compares the fields that `p` sets, and their evaluation errors count.
    there: bool = True
    # The fields that it sets, once `setting` has compared them, and whether that comparison gave an evaluation error: a read of a field of it reads them here and counts that error again, and a `changed` around it compares each field once.
    sets: list[tuple[frozenset[str], bool]] = dataclasses.field(default_factory=list)


@dataclass(frozen=True)
class Held:
    """A struct that a host value gives for its arguments."""

    host: str
    args: tuple
    sort: Sort


@dataclass(frozen=True, eq=False)
class Either:
    """What `a ?? b` gives where a is a value that a constructor or `with` builds on a missing base or patch: b, with a beside it. A read of a field of it reads that field of a first, for its evaluation error, as the lowering does. It is missing where b is."""

    skipped: object
    chosen: object


@dataclass(frozen=True, eq=False)
class Built:
    """What a constructor or `with` builds, or a field group of a record: the fields that it names, read in `env`, then the patches, each with its sort, then the base, then the defaults, which a constructor alone gives.

    `there` is False where the base or a patch is missing. The value is then missing, and a read of a field of it still reads what the line gives the field, so an evaluation error of that counts, as it does in the lowering.
    """

    sort: Sort
    base: object
    patches: tuple[tuple[object, Sort], ...]
    named: tuple
    groups: tuple
    env: dict
    there: bool = True
    defaults: bool = False
    # The fields that a patch that it builds sets, once `setting` has read them, and whether reading them gave an evaluation error: a patch built on such a patch asks about each of its fields, and each line that reads them counts that error.
    sets: list[tuple[frozenset[str], bool]] = dataclasses.field(
        default_factory=list, compare=False
    )


class _Lazy:
    """A value that is computed where it is first read: an argument of a definition, or a `let` name of the event. An evaluation error of it counts wherever it is read. `holder` is the sort of a list or a set parameter, whose items each item of the argument must fit, as those of a field (§5.4)."""

    def __init__(
        self, node: t.Value, env: dict, items: bool, holder: Sort | None = None
    ):
        self.node, self.env, self.items, self.holder = node, env, items, holder
        self.done = self.erred = False
        self.value: object = None


def units(admission: t.Admission) -> list[Unit]:
    """The units of an admission that a mutation takes out, in the order of the lines: the contributions that each line states, then each value of each argument of the code that it reports."""
    stated = _contributions(admission)
    found = [*stated[id(admission)]]
    for line in lines_of(admission):
        if isinstance(line, t.When):
            continue
        if isinstance(line, t.ItemRules):
            found += [u for rule in t.ruled_lines(line.rules) for u in stated[id(rule)]]
            continue
        found += stated[id(line)]
        for position, argument in enumerate(getattr(line, "arguments", ())):
            count = (
                1
                if argument.records is not None or argument.whole is not None
                else len(argument.values)
            )
            found += [Unit("argument", line.site.id, position, k) for k in range(count)]
    return found


def _contributions(admission: t.Admission) -> dict[int, list[Unit]]:
    """The contributions that each line of an admission states, by the identity of the line, and that of the default deny by the identity of the admission."""
    counts: Counter[str] = Counter()

    def take(site: Site, count: int = 1) -> list[Unit]:
        first = counts[site.id]
        counts[site.id] += count
        return [Unit("contribution", site.id, first + k) for k in range(count)]

    found = {id(admission): take(admission.deny)}
    for line in lines_of(admission):
        if isinstance(line, t.ItemRules):
            # Each line of the rules of an item reports its own code.
            for rule in t.ruled_lines(line.rules):
                found[id(rule)] = take(rule.site)
            found[id(line)] = []
        elif not isinstance(line, t.When):
            count = len(line.predicates) if isinstance(line, t.RequireAll) else 1
            found[id(line)] = take(line.site, count)
    return found


def rules_of(rules: tuple[t.Rule, ...]) -> Iterator[t.Holds | t.StoredRule]:
    """Every line of the check of a state that a record can break, in the order of the lines."""
    for rule in rules:
        if isinstance(rule, (t.Under, t.Each)):
            yield from rules_of(rule.lines)
        elif isinstance(rule, t.StoredRules):
            yield from t.ruled_lines(rule.rules)
        elif isinstance(rule, (t.Holds, t.StoredRule)):
            yield rule


def effects_of(effects: tuple) -> Iterator[t.Effect]:
    """Every effect of an event, with the effects under each `all`."""
    for effect in effects:
        if isinstance(effect, t.EffectEach):
            yield from effects_of(effect.effects)
        else:
            yield effect


def state_units(loaded: t.Loaded) -> list[Unit]:
    """The units of the check of a loaded state that a mutation takes out: what each line that a record can break reports."""
    return list(_broken(loaded).values())


def _broken(loaded: t.Loaded) -> dict[int, Unit]:
    counts: Counter[str] = Counter()
    found = {}
    for rule in rules_of(loaded.lines):
        found[id(rule)] = Unit("contribution", rule.site.id, counts[rule.site.id])
        counts[rule.site.id] += 1
    return found


def lines_of(admission: t.Admission) -> Iterator[t.Line]:
    """Every line of an admission, with the lines under each `when`."""
    return _lines(admission.lines)


def _lines(lines: tuple[t.Line, ...]) -> Iterator[t.Line]:
    for line in lines:
        yield line
        if isinstance(line, t.When):
            yield from _lines(line.lines)


def decide(
    admission: t.Admission,
    relations: dict[str, list[tuple]],
    without: Unit | None = None,
) -> Verdict:
    """What the event says of the attempt that the relations hold; with `without`, what it says once that unit is taken out."""
    return _Run(admission, relations, without).verdict()


def check(
    loaded: t.Loaded, relations: dict[str, list[tuple]], without: Unit | None = None
) -> Checked:
    """What the model says of the state that the relations hold; with `without`, what it says once that unit is taken out."""
    return _Run(loaded, relations, without).checked()


def verify(
    transition: t.Transition,
    relations: dict[str, list[tuple]],
    without: Unit | None = None,
    step: bool = False,
) -> Conformance:
    """What the model says of the state after the attempt that the relations hold; with `without`, what it says once that unit is taken out. A unit is one of the check of the state after: the admission of the event stays whole. With `step`, the answer also holds what a model step reads, and an evaluation error of a computed field of the response counts at the line of the field, whatever the response holds."""
    decided = _Run(transition.admission, relations, None).verdict()
    admitted = decided.outcome == frozenset({ADMITTED})
    return _Run(transition, relations, without).conformance(admitted, step)


def after_units(transition: t.Transition) -> list[Unit]:
    """The units of the check of the state after an event that a mutation takes out: the mismatches of each site that may report one, in the order of the tree, then each effect with each value of its arguments."""
    sites: list[str] = []

    def reported(rules: tuple[t.Rule, ...]) -> None:
        for rule in rules:
            if isinstance(rule, (t.Under, t.Each)):
                reported(rule.lines)
            elif isinstance(rule, t.StoredRules):
                sites.extend(line.site.id for line in t.ruled_lines(rule.rules))
            elif not isinstance(rule, t.Removes):
                sites.append(rule.site.id)

    reported(transition.ensures)
    for returned in transition.returns:
        sites.append(returned.site.id)
        if returned.rules is not None:
            sites += [line.site.id for line in t.ruled_lines(returned.rules)]
    sites += [frame.site.id for frame in transition.frames]
    reported(transition.after)
    reported(transition.keeps)
    found = [Unit("mismatch", site) for site in dict.fromkeys(sites)]
    for effect in effects_of(transition.effects):
        found.append(Unit("effect", effect.site.id))
        for position, argument in enumerate(effect.arguments):
            count = (
                1
                if argument.records is not None or argument.whole is not None
                else len(argument.values)
            )
            found += [
                Unit("effect_arg", effect.site.id, position, k) for k in range(count)
            ]
    return found


def _unknown(node: object) -> NoReturn:
    raise TypeError(f"the evaluator does not know {type(node).__name__}")


class _Run:
    def __init__(
        self,
        tree: t.Admission | t.Loaded | t.Transition,
        relations: dict[str, list[tuple]],
        without: Unit | None,
    ):
        self.relations = relations
        self.without = without
        self.index: dict[tuple[str, int], dict[tuple, list[tuple]]] = {}
        self.states = {state.name: state for state in tree.states}
        self.shapes = {t.named(shape.sort): shape for shape in tree.shapes}
        self.holders = dict(tree.holders)
        self.units: dict[int, Unit] = {}
        # The answer of the check of the rules of each host value that a line read, by its name, its arguments, and its rules, and the depth of the check while it runs (host); how many such checks run inside one another.
        self.host_checks: dict[tuple, bool | int] = {}
        self.checking = 0
        # The depth of the outermost check that a check inside it read without its answer.
        self.cycle = sys.maxsize
        if isinstance(tree, t.Admission):
            self.a = tree
            self.kinds = dict(tree.kinds)
            self.stated = _contributions(tree)
        elif isinstance(tree, t.Transition):
            self.checked_after = tree
            self.kinds = dict(tree.admission.kinds)
            # The keys of the records that an applicable defining line states or removes, by state, and the states that one states whole.
            self.touched: dict[str, set] = {}
            self.wholly: set[str] = set()
            self.effects: set[tuple[str, str, str]] = set()
            self.effect_arguments: set[tuple[str, str, int, str]] = set()
            self.step = False  # whether the run gives what a model step reads
            self.next: set[tuple[str, object, str, str]] = set()
            self.valued: set[tuple[str, str]] = set()
        else:
            self.loaded = tree
            self.units = _broken(tree)
        self.lets: dict[int, _Lazy] = {}
        # The state that a line reads where it names a state alone, which a default of a field follows.
        self.side = "before"
        self.erred = False
        self.contributions: set[tuple[str, str]] = set()
        self.errors: set[str] = set()
        self.arguments: set[tuple[str, int, str]] = set()
        # The value of each argument of a code that is spelled, as JSON in the form that a snapshot gives a value of its type.
        self.values: set[tuple[str, int, str]] = set()
        self.absent_arguments: set[tuple[str, int]] = set()
        self.absent_effect_arguments: set[tuple[str, str, int]] = set()
        self.reported: list[t.Require | t.RequireAll] = []

    # The relations of the snapshot

    def rows(self, relation: str, *prefix: object) -> list[tuple]:
        """The rows of a relation that start with the given values, each without them."""
        size = len(prefix)
        found = self.index.get((relation, size))
        if found is None:
            found = {}
            for row in self.relations.get(relation, ()):
                found.setdefault(tuple(row[:size]), []).append(tuple(row[size:]))
            self.index[relation, size] = found
        return found.get(prefix, [])

    def has(self, relation: str, *row: object) -> bool:
        return bool(self.rows(relation, *row))

    # Values

    def value(self, node: t.Value, env: dict) -> object:
        """The value of an expression, or None where it is missing."""
        found = self.whole(node, env)
        return None if _gone(found) else found

    def whole(self, node: t.Value, env: dict) -> object:
        """The value of an expression, where a value that a constructor or `with` builds on a missing base or patch is that value with `there` False: a line may read a field of it."""
        match node:
            case t.Constant(value=value):
                return value
            case t.Param(name=name, sort=sort):
                if sort.kind in ("input", "struct"):
                    return (
                        Given((name,), sort) if self.has(arg_relation(name)) else None
                    )
                if sort.kind in COLLECTIONS:
                    # A list or a set parameter is never missing, only empty (§4.4), and a line reads its items elsewhere.
                    return ()
                rows = self.rows(arg_relation(name))
                return _decode(rows[0][0], sort) if rows else None
            case t.Local(name=name):
                return self.read(env[name])
            case t.Let(body=body, copy=copy):
                found = self.read(self.let(body, False))
                if copy and isinstance(found, Ref):
                    return dataclasses.replace(found, copy=True)
                return found
            case t.Record(state=state, when=when, key=keys, sort=sort):
                values = [self.value(k, env) for k in keys]
                if any(v is None for v in values):
                    return None
                key = self.key(self.states[state], values)
                if not self.has(state_relation(state, when), key):
                    return None
                return Ref(state, when, key, sort)
            case t.Chosen(name=name, sort=sort, state=None):
                rows = self.rows(response_relation(name))
                return _decode(rows[0][0], sort) if rows else None
            case t.Chosen(name=name, sort=sort, state=str() as state):
                when = response_relation(name)
                rows = sorted(self.rows(state_relation(state, when)))
                return Ref(state, when, rows[0][0], sort, (), True) if rows else None
            case t.Field(of=of, view=True, sort=sort):
                # A field group that the value declares is a view of its fields.
                found = self.whole(of, env)
                return (
                    None
                    if found is None
                    else Built(sort, found, (), (), (), {}, not _gone(found))
                )
            case t.Field(of=of, name=name, sort=sort, when=when):
                return self.field(self.whole(of, env), name, sort, when or "before")
            case t.Host():
                return self.host(node, env)
            case t.Call(definition=definition, arguments=arguments):
                return self.whole(
                    definition.body, self.inner(definition, arguments, env)
                )
            case t.Build(patches=patches, named=named, groups=groups, sort=sort):
                # A patch that is missing stays whole, so a line that reads a field that it gives still reads it, and its evaluation error counts there.
                given = tuple((self.whole(p, env), t.sort_of(p)) for p in patches)
                there = not any(_missing(p) for p, _ in given)
                # A patch leaves a field that it does not set without a value; it takes no default.
                built = Built(
                    sort, None, given, named, groups, env, there, not sort.partial
                )
                if sort.kind == "input" and not sort.partial and self.lacking(built):
                    return dataclasses.replace(built, there=False)
                return built
            case t.With(base=base, patches=patches, named=named, groups=groups):
                record = self.whole(base, env)
                given = tuple((self.whole(p, env), t.sort_of(p)) for p in patches)
                there = not _missing(record) and not any(_missing(p) for p, _ in given)
                return Built(node.sort, record, given, named, groups, env, there)
            case t.Changed(patch=patch, record=record, sort=sort):
                given, held = self.whole(patch, env), self.whole(record, env)
                if given is None:
                    return None
                # A patch or a record that is missing keeps what a line builds of it, so the fields that `p` sets are still compared where a line reads them.
                return Changed(
                    given, held, sort, not _missing(given) and not _missing(held)
                )
            case t.Convert(of=of):
                return self.whole(of, env)
            case t.AsItem(of=of, sort=sort):
                return self.as_item(of, sort, env)
            case t.Carried(of=of):
                # The fields of the value as one text, as an item of a list holds a struct; a value without fields is its name alone.
                found = self.value(of, env)
                if not isinstance(found, str) or not found.startswith("{"):
                    return None
                return whole_item(next(iter(json.loads(found).values())))
            case t.Tag(of=of):
                found = self.value(of, env)
                if isinstance(found, str) and found.startswith("{"):
                    return next(iter(json.loads(found)))
                return found
            case t.Variant(value=name, fields=fields):
                built = self.value(fields, env)
                # The pass builds the fields as a struct with no patch, which is there.
                assert built is not None
                return whole_item({name: self.plain(built, t.sort_of(fields))})
            case t.Fit(of=of, sort=sort):
                value = self.value(of, env)
                if value is not None and not _fits(value, sort):
                    self.erred = True
                return value
            case t.Bounded(of=of):
                value = self.value(of, env)
                if isinstance(value, Err) or (value is not None and not _whole(value)):
                    self.erred = True
                return value
            case t.Arith(op=op, left=left, right=right):
                a, b = self.value(left, env), self.value(right, env)
                if a is None or b is None:
                    return None
                return self.computed(_arith(op, a, b))
            case t.Negate(of=of):
                value = self.value(of, env)
                if value is None:
                    return None
                return self.computed(_arith("-", 0, value))
            case t.Round(of=of, places=count):
                value = self.value(of, env)
                if value is None:
                    return None
                return self.computed(_round(value, count))
            case t.If(condition=condition, then=then, otherwise=otherwise):
                branch = then if self.holds(condition, env) else otherwise
                return None if branch is None else self.whole(branch, env)
            case t.Coalesce(left=left, right=right):
                first = self.whole(left, env)
                if right is None or not _missing(first):
                    return first
                second = self.whole(right, env)
                return Either(first, second) if _gone(first) else second
            case t.Length(of=of):
                value = self.value(of, env)
                return None if value is None else len(_text(value))
            case t.Count(of=of):
                found = self.every(of, env)
                return None if found is None else len(found)
            case t.Sum():
                return self.total(node, env)
            case t.Refused(file=file, line=line, message=message):
                raise CompileError(file, line, message)
            case (
                t.Compare()
                | t.Present()
                | t.Not()
                | t.All()
                | t.Any()
                | t.Empty()
                | t.SameSets()
                | t.SameItems()
                | t.In()
                | t.Some()
                | t.Nonempty()
                | t.ActorIs()
            ):
                return self.holds(node, env)
            case t.TextTest() | t.MadeOf():
                return self.tested(node, env)
        _unknown(node)

    def as_item(self, node: t.Value, sort: Sort, env: dict) -> object:
        """A struct, an input, a field group, a list, or a set as the one text that a relation holds such an item in (app_snapshot._part): a structure by its fields, a list by its items in their order, and a set by its distinct items in the order of their texts. A value that is already such an item is that text. Missing where the value is."""
        if sort.kind in COLLECTIONS:
            found = self.every(node, env)
            if found is None:
                return None
            # An item in error is an evaluation error of the item that holds it.
            erred = next((v for v in found if isinstance(v, Err)), None)
            if erred is not None:
                return self.computed(erred)
            return whole_item(_plain_items([(v,) for v in found], sort))
        found = self.value(node, env)
        if found is None or isinstance(found, (str, Err)):
            return found
        return whole_item(self.plain(found, sort))

    def unpacked(self, found: object, sort: Sort) -> object:
        """The items of a list or a set that is an item of a list or a set, which a relation holds as one text. An item in error is an evaluation error of the line, and holds no item."""
        if isinstance(found, Err):
            self.computed(found)
            return []
        if isinstance(found, str):
            return _unpacked(found, sort)
        return found

    def computed(self, value: object) -> object:
        """The result of a step of arithmetic: an error value is an evaluation error of the line that needs it."""
        if isinstance(value, Err):
            self.erred = True
        return value

    def read(self, held: object) -> object:
        """What a name stands for. A name that stands for a value that is computed where it is read has its evaluation error wherever it is read."""
        if not isinstance(held, _Lazy):
            return held
        if not held.done:
            outer, self.erred = self.erred, False
            if held.items:
                held.value = self.items(held.node, held.env)
                self.check_items(held.value, held.holder)
            else:
                held.value = self.whole(held.node, held.env)
            held.erred, self.erred = self.erred, outer
            held.done = True
        self.erred = self.erred or held.erred
        return held.value

    def let(self, body: t.Value, items: bool) -> _Lazy:
        """The value of a `let` name of the event, which reads the names of the event alone."""
        found = self.lets.get(id(body))
        if found is None:
            found = self.lets[id(body)] = _Lazy(body, {}, items)
        return found

    def inner(self, definition: t.Definition, arguments: tuple, env: dict) -> dict:
        """The names of a definition: each parameter stands for its argument, which is read where the definition reads the parameter."""
        return {
            name: _Lazy(argument, env, sort.kind in COLLECTIONS, sort)
            for (name, sort), argument in zip(definition.params, arguments, strict=True)
        }

    def check_items(self, items: object, holder: Sort | None) -> None:
        """An item of an argument that a list or a set parameter does not hold is an evaluation error, as one of a field (§5.4): a number that its type of numbers does not hold, also inside an item that is itself a list or a set."""
        if holder is None or holder.item is None or not isinstance(items, list):
            return
        if not _items_held(items, holder.item):
            self.erred = True

    def key(self, state: t.State, values: list) -> object:
        """The key of a record of a state, as its relations hold it: a number, or a text, which a number is where the identity is a decimal."""
        if len(state.keys) > 1:
            return composite_key([str(_raw(v)) for v in values])
        value = values[0]
        if state.number and isinstance(value, Fraction):
            # A number that a line computes for an `int` identity is whole (§4.4).
            return int(value)
        raw = _raw(value)
        return raw if state.number else str(raw)

    def host(self, node: t.Host, env: dict) -> object:
        """A host value. A read of a host function without a row for its arguments is an evaluation error, and so is a value that breaks a rule of its struct (§4.6)."""
        args = self.host_arguments(node.arguments, node.params, env)
        if args is None:
            return None
        found = self.host_value(node, args)
        if node.rules is None or found is None:
            return found
        ruled = node.rules.rules if isinstance(node.rules, t.RulesAgain) else node.rules
        # The rules of one value read the same values wherever a line reads it, so one check answers for every read. A line of the rules that reads the value again, while its check runs, leaves the answer to that check (§4.6).
        key = (node.host.name, _frozen(args), id(ruled))
        if key in self.host_checks:
            held = self.host_checks[key]
            if not isinstance(held, bool):
                # The check of this value runs around this read, so it decides; the checks inside it read it without its answer.
                self.cycle = min(self.cycle, held)
            else:
                self.erred = self.erred or held
            return found
        self.checking += 1
        depth = self.checking
        self.host_checks[key] = depth
        outer, broken = self.erred, []
        self.erred = False
        try:
            self.walk(found, node.sort, ruled, broken.append, False)
        except RecursionError:
            if depth > 1:
                raise
            message = (
                f"checking the rules of the value of {node.host.name} passes Python's "
                f"limit of {sys.getrecursionlimit()} nested calls: its rules read "
                "host values whose rules read others through too many of them"
            )
            raise CompileError(node.host.file, node.line, message) from None
        finally:
            self.checking -= 1
        bad = self.erred or bool(broken)
        if self.cycle < depth:
            # A check around this one has not given its answer, so this one is not kept.
            del self.host_checks[key]
        else:
            self.host_checks[key] = bad
            self.cycle = sys.maxsize
        self.erred = outer or bad
        return found

    def host_arguments(
        self, arguments: tuple[t.Value, ...], params: tuple[Sort, ...], env: dict
    ) -> tuple | None:
        """The arguments of a host function as its relations hold them, None where one is missing. A structure, a list, or a set is one text by the sort of its parameter, as the reader of a snapshot writes it (app_snapshot._part)."""
        values: list = []
        for node, sort in zip(arguments, params, strict=True):
            if sort.kind in COLLECTIONS:
                rows = self.whole_rows(node, env, sort)
                value = None if rows is None else whole_item(_plain_items(rows, sort))
            elif sort.kind in ("struct", "input", "group"):
                found = self.whole(node, env)
                plain = None if found is None else self.plain(found, sort)
                missing = found is None or _gone(found)
                value = None if missing else whole_item(plain)
            else:
                value = self.value(node, env)
            values.append(value)
        if any(v is None for v in values):
            return None
        decimal = tuple(sort.kind == "decimal" for sort in params)
        return _host_arguments(values, decimal)

    def whole_rows(self, node: t.Value, env: dict, sort: Sort) -> list[tuple] | None:
        """The rows of the items of a list or a set that is given whole, as `collected` gives them: an item that is a structure is the text of its fields, by the fields of the item of the sort."""
        assert sort.item is not None
        if sort.item.kind not in ("struct", "input", "group"):
            return self.collected(node, env, sort)
        values = self.every(node, env)
        if values is None:
            return None
        texts = [whole_item(self.plain(item, sort.item)) for item in values]
        if sort.kind == "list":
            return list(enumerate(texts))
        return [(text,) for text in texts]

    def host_value(self, node: t.Host, args: tuple) -> object:
        name = node.host.name
        relation = host_relation(name)
        if node.known == "given":
            known = self.has(host_given_relation(name), *args)
        else:
            known = node.known is None or self.has(relation, *args)
        if not known:
            self.erred = True
        if node.sort.kind in ("struct", "input"):
            return (
                Held(name, args, node.sort)
                if () in self.rows(relation, *args)
                else None
            )
        if node.sort.kind in COLLECTIONS:
            # A list holds each item with its position, so its rows stand in the order of the list.
            assert node.sort.item is not None
            if () not in self.rows(relation, *args):
                return None
            rows = sorted(self.rows(host_item_relation(name), *args))
            return [_decode(row[-1], node.sort.item) for row in rows]
        rows = [row for row in self.rows(relation, *args) if len(row) == 1]
        if not rows:
            return None
        found = _decode(rows[0][0], node.sort)
        if isinstance(found, Ref):
            # A host value names its record by its identity, on the side of the state that the line reads.
            return dataclasses.replace(found, when=self.side)
        return found

    def total(self, node: t.Sum, env: dict) -> object:
        """`sum`: the total over what `every` gives of a collection, records in the order of their identities. It is 0 over no item, and missing where the collection or the value of an item is. The value of every item is read, so its evaluation error counts whatever the others give."""
        items = self.every(node.items, env)
        if items is None:
            return None
        if any(isinstance(item, Ref) for item in items):
            items = sorted(items, key=self.order)
        values = [self.value(node.of, {**env, node.var: item}) for item in items]
        total: object = Fraction(0)
        for value in values:
            if value is None:
                return None
            total = self.computed(_arith("+", total, value))
        return total

    def order(self, record: Ref) -> tuple:
        """Where a record stands among the records of its state: an `int` identity is its own place, and a snapshot gives the place of any other."""
        assert record.state is not None
        ranks = self.rows(
            rank_relation(record.state, record.when), *record.args, record.key
        )
        return (0, ranks[0][0]) if ranks else (1, record.key)

    # Fields

    def ruled(
        self,
        value: object,
        ruled: t.Ruled | t.RulesAgain,
        broken: Callable[[t.Holds], None],
        note: bool,
    ) -> None:
        """The rules of a structure on a value (§4.6): `broken` takes each line that the value breaks. A line of `requires:` says nothing while a read that another line establishes is missing, and a refinement holds where its field is absent. With `note`, an evaluation error of a line counts at the site of the line."""
        if isinstance(ruled, t.RulesAgain):
            ruled = ruled.rules
        if _missing(value):
            return
        if ruled.variants:
            # A value of an enum whose values carry fields is the text of an object of its value's name; a value without fields is the name alone.
            if not isinstance(value, str) or not value.startswith("{"):
                return
            name, fields = next(iter(json.loads(value).items()))
            for each, part in ruled.variants:
                if each == name:
                    self.ruled(whole_item(fields), part, broken, note)
            return
        env: dict = {}
        for name, sort in ruled.fields:
            if sort.kind in COLLECTIONS:
                env[name] = self.collection(value, name, sort)
            else:
                env[name] = self.field(value, name, sort)

        def check(line: t.Holds, held: bool) -> None:
            if note:
                held = self.noted(line.site, held)
            if not held:
                broken(line)

        for reads, line in ruled.lines:
            # A read counts no evaluation error: the line that establishes it does.
            outer = self.erred
            there = all(self.value(read, env) is not None for read in reads)
            self.erred = outer
            if there:
                check(line, self.holds(line.condition, env))
        for name, line in ruled.refined:
            if env[name] is not None:
                check(line, self.holds(line.condition, {"value": env[name]}))
        sorts = dict(ruled.fields)
        for name, part in ruled.parts:
            self.walk(env[name], sorts[name], part, broken, note)

    def walk(
        self,
        value: object,
        sort: Sort,
        ruled: t.Ruled | t.RulesAgain,
        broken: Callable[[t.Holds], None],
        note: bool,
    ) -> None:
        """The rules of a structure on a value of a sort that holds it: on the value, or on each item of a list or a set, at any depth. An item that is a list or a set is one text."""
        if sort.kind not in COLLECTIONS:
            self.ruled(value, ruled, broken, note)
            return
        assert sort.item is not None
        if isinstance(value, str):
            items = [_one(each, sort.item) for each in json.loads(value)]
        else:
            items = list(value) if isinstance(value, (list, tuple)) else []
        for item in items:
            self.walk(item, sort.item, ruled, broken, note)

    def collection(self, owner: object, name: str, sort: Sort) -> list | None:
        """The items of a list or a set field of a value, a list in the order of its positions, or None where the value gives the field none."""
        rows = self.field_rows(owner, name, sort)
        if rows is None:
            return None
        assert sort.item is not None
        return [_decode(row[-1], sort.item) for row in sorted(rows)]

    def field(
        self, value: object, name: str, sort: Sort, side: str = "before"
    ) -> object:
        """A field of a value. A field that refers to a record is missing where its state holds no such record. A record that a value names by its identity alone, as an item of a list holds it, is one of the side `side`."""
        if value is None:
            return None
        if sort.kind in COLLECTIONS and isinstance(
            value, (Built, Changed, Either, Given, Held, Item, str)
        ):
            # What gives the field is read, so an evaluation error of an item of it counts.
            self.field_rows(value, name, sort)
            if self.unset(value, name):
                # A patch that does not set a list or a set gives none (§4.9).
                return None
            # A list or a set that a structure leaves without an item is never missing, only empty (§4.4).
            return None if _gone(value) else ()
        if sort.kind in NESTED and isinstance(value, (Built, Changed, Either, Given)):
            return self.nested(value, name, sort)
        found = self.source(value, name, sort)
        if found is None or sort.kind != "entity":
            return found
        # A record that a host value holds is a record of the relations of that value.
        # A record that names no state is named by its identity alone, as a value of a relation holds it.
        if isinstance(found, Ref) and found.state is not None:
            when, args = found.when, found.args
        else:
            when, args = side, ()
        state = self.holders.get(t.named(sort))
        key = _raw(found)
        if state is None or not self.has(state_relation(state, when), *args, key):
            return None
        return Ref(state, when, key, sort, args)

    def nested(self, value: object, name: str, sort: Sort) -> object:
        """A field that holds a struct, an input, or a field group, as the value that holds that structure: what the line gives it, else the last patch that sets it, else the base. None where the field is absent or the value that holds it is missing."""
        match value:
            case None:
                return None
            case Given(path=path):
                inner = (*path, name)
                return Given(inner, sort) if self.has(arg_relation(*inner)) else None
            case Changed(patch=patch):
                found = self.nested(patch, name, sort)
                if name in self.setting(value):
                    return found
                # A missing patch that a line builds stays beside the absent field, so the evaluation error of what its line gives the field counts.
                return Either(found, None) if _gone(found) else None
            case Either(skipped=skipped, chosen=chosen):
                first = self.nested(skipped, name, sort)
                second = self.nested(chosen, name, sort)
                return Either(first, second) if _gone(first) else second
            case Built():
                found = self.built_nested(value, name, sort, len(value.patches))
                return found if value.there else _absent(found)
            case Ref() | Held() | str():
                # A record, a host value's struct, and a structure that is one text hold a structure as one text.
                return self.source(value, name, sort)
        raise TypeError(f"{name} is read of a value that holds no structure")

    def nested_default(self, built: Built, name: str) -> object:
        """The default of a field of a built value that holds a struct, an input, or a field group, as the value that holds that structure, or None for a field without one. The default reads a state as `default` does."""
        shape = self.shapes.get(t.named(built.sort))
        declared = None
        if shape is not None:
            declared = next((f for f in shape.fields if f.name == name), None)
        if declared is None:
            return None
        node = declared.after if self.side == "after" else declared.default
        return None if node is None else self.whole(node, {})

    def built_nested(self, built: Built, name: str, sort: Sort, upto: int) -> object:
        """What gives a built value the structure in its field `name`. What the line gives the field is read also where the value is missing, so its evaluation error counts."""
        if upto == len(built.patches):
            for given, node in reversed(built.named):
                if given == name:
                    default = self.nested_default(built, name)
                    if node is None:
                        # A field stated `absent` takes its default.
                        return default
                    found = self.whole(node, built.env)
                    if found is None:
                        # A value that is missing leaves the field to its default.
                        return default
                    if _gone(found):
                        return Either(found, default)
                    # The default is read beside what the line gives the field, so its evaluation error counts, as `given_field` reads it.
                    gone = _absent(default)
                    return found if gone is None else Either(gone, found)
                members = dict(built.groups).get(given)
                if members is not None and name in members:
                    assert node is not None
                    return self.nested(self.whole(node, built.env), name, sort)
        if upto == 0:
            if built.defaults:
                return self.nested_default(built, name)
            return self.nested(built.base, name, sort)
        patch, given = built.patches[upto - 1]
        patched = self.shapes.get(t.named(given))
        if patched is None or all(f.name != name for f in patched.fields):
            return self.built_nested(built, name, sort, upto - 1)
        found = self.nested(patch, name, sort)
        if not given.partial:
            # A complete input gives the field or leaves it absent.
            return found
        rest = self.built_nested(built, name, sort, upto - 1)
        if name not in self.setting(patch):
            # A missing patch that a line builds stays beside what stands before it, so the evaluation error of what its line gives the field counts.
            return Either(found, rest) if _gone(found) else rest
        gone = _absent(rest)
        # What stands before the patch is read beside what the patch sets, so its evaluation error counts, as `patched` reads a field.
        return found if gone is None else Either(gone, found)

    def source(self, value: object, name: str, sort: Sort) -> object:
        """The value of a field as its source holds it: a reference to a record is the identity of the record, whether or not the record is there."""
        match value:
            case None:
                return None
            case Built():
                return self.built_field(value, name, sort)
            case Either(skipped=skipped, chosen=chosen):
                self.source(skipped, name, sort)
                return self.source(chosen, name, sort)
            case Held(host=host, args=args):
                rows = self.rows(host_field_relation(host, name), *args)
            case Given(path=path):
                rows = self.rows(arg_relation(*path, name))
            case Changed(patch=patch):
                found = self.source(patch, name, sort)
                return found if name in self.setting(value) else None
            case Item(name=given, position=position):
                rows = self.rows(response_item_relation(given, name), position)
            case str():
                rows = _inside(value, name, sort)
            case Ref(key=key, when=when, args=args):
                state = self.states[self.state_of(value)]
                if state.keys == (name,):
                    rows = [(key,)]
                else:
                    relation = field_relation(state.name, name, when)
                    rows = self.rows(relation, *args, key)
                if rows and when in ("before", "after") and sort.kind == "entity":
                    # A field of a record of a state refers to a record on its side of the event, also where `with` takes the field from it beside a patch of the other side.
                    target = self.holders.get(t.named(sort))
                    return Ref(target, when, _raw(_decode(rows[0][0], sort)), sort)
            case _:
                raise TypeError(f"{name} is read of a value that has no field")
        return _decode(rows[0][0], sort) if rows else None

    def state_of(self, record: Ref) -> str:
        state = record.state or self.holders.get(t.named(record.sort))
        if state is None:
            raise TypeError(f"no single state holds {record.sort.name} records")
        return state

    def built_field(self, built: Built, name: str, sort: Sort) -> object:
        """A field of a built value: the last field that names it, then the last patch that sets it, then the base, then the default. What the line gives the field is read also where the value is missing."""
        found = self.given_field(built, name, sort)
        return found if built.there else None

    def given_field(self, built: Built, name: str, sort: Sort) -> object:
        shape = self.shapes.get(t.named(built.sort))
        declared = None
        if shape is not None:
            declared = next((f for f in shape.fields if f.name == name), None)
        for given, node in reversed(built.named):
            if given == name:
                # The default is read first, so its evaluation error counts whatever the line gives the field.
                fallback = None if declared is None else self.default(declared)
                if node is None:
                    return fallback
                if t.sort_of(node).kind in COLLECTIONS:
                    return None
                value = self.value(node, built.env)
                return fallback if value is None else _scalar(value)
            members = dict(built.groups).get(given)
            if members is not None and name in members:
                assert node is not None
                return self.source(self.whole(node, built.env), name, sort)
        return self.patched(built, len(built.patches), name, sort, declared)

    def patched(
        self, built: Built, upto: int, name: str, sort: Sort, declared: t.Stored | None
    ) -> object:
        """A field from the patches before `upto`: a later patch that sets the field wins, and else the base or the default gives it. What stands before a patch that may leave the field is read whatever the patch sets, so its evaluation error counts."""
        if upto == 0:
            if not built.defaults:
                return self.source(built.base, name, sort)
            return None if declared is None else self.default(declared)
        patch, given = built.patches[upto - 1]
        patched = self.shapes.get(t.named(given))
        if patched is None or all(f.name != name for f in patched.fields):
            return self.patched(built, upto - 1, name, sort, declared)
        value = self.source(patch, name, sort)
        if not given.partial:
            # A complete input gives the field or leaves it absent.
            return value
        rest = self.patched(built, upto - 1, name, sort, declared)
        return value if name in self.setting(patch) else rest

    def default(self, declared: t.Stored) -> object:
        """The default of a field, as the lines read it that are judged now: those on the state after an event read a state that the default names alone as the state after."""
        node = declared.after if self.side == "after" else declared.default
        if node is None:
            return None
        return _scalar(self.value(node, {}))

    # Collections

    def every(self, node: t.Value, env: dict) -> list | None:
        """The items that `count` and `sum` read: each position of a list, so a value that the list repeats counts at each, and each distinct item of a set. None where the value that holds the collection is missing."""
        if t.sort_of(node).kind != "list":
            return self.items(node, env)
        found = self.positioned(node, env)
        return None if found is None else [item for _, item in found]

    def items(self, node: t.Value, env: dict) -> list | None:
        """The distinct items of a collection, or None where the value that holds the collection is missing."""
        match node:
            case t.Listed():
                found = self.positioned(node, env)
                return None if found is None else _distinct([v for _, v in found])
            case t.Param(name=name, sort=sort):
                assert sort.item is not None
                rows = sorted(self.rows(arg_relation(name)))
                return _distinct([_decode(row[-1], sort.item) for row in rows])
            case t.Local(name=name, sort=sort):
                found = self.read(env[name])
                if sort.kind in COLLECTIONS:
                    found = self.unpacked(found, sort)
                return _distinct(found) if isinstance(found, list) else found  # type: ignore[return-value]
            case t.Let(body=body):
                return self.read(self.let(body, True))  # type: ignore[return-value]
            case t.Call(definition=definition, arguments=arguments):
                return self.items(
                    definition.body, self.inner(definition, arguments, env)
                )
            case t.Coalesce() | t.If():
                return self.chosen(node, env, self.items)
            case t.Joined(left=left, right=right, sort=sort):
                one, other = self.items(left, env), self.items(right, env)
                if one is None or other is None:
                    return None
                if _of_records(sort):
                    return self.joined_records(one, other)
                return _distinct([*one, *other])
            case t.Distinct(items=inner, sort=sort):
                found = self.items(inner, env)
                if found is None or not _of_records(sort):
                    return found
                return self.one_each(found)
            case t.Records(state=state, when=when, sort=sort, host=host) if (
                node.optional
                and host is not None
                and not self.has(host_relation(host.name))
            ):
                # The host gives no set.
                return None
            case t.Records(state=state, when=when, sort=sort):
                assert sort.item is not None
                keys = self.rows(state_relation(state, when))
                return [Ref(state, when, key, sort.item) for (key,) in keys]
            case t.HostRecords():
                return self.host_records(node, env)
            case t.Host():
                found = self.host(node, env)
                return _distinct(found) if isinstance(found, list) else None
            case t.ChosenRecords(name=name, state=state, sort=sort):
                assert sort.item is not None
                when = response_relation(name)
                keys = self.rows(state_relation(state, when))
                return [Ref(state, when, key, sort.item, (), True) for (key,) in keys]
            case t.ChosenItems(name=name):
                rows = sorted(self.rows(response_relation(name)))
                return [Item(name, position) for (position,) in rows]
            case t.Filter(var=var, items=inner, where=where):
                found = self.items(inner, env)
                if found is None:
                    return None
                kept = [self.holds(where, {**env, var: item}) for item in found]
                return [item for item, keep in zip(found, kept) if keep]
            case t.Field(of=of, name=name, sort=sort):
                assert sort.item is not None
                rows = self.field_rows(self.whole(of, env), name, sort)
                if rows is None:
                    return None
                return _distinct([_decode(row[-1], sort.item) for row in rows])
            case t.Refused(file=file, line=line, message=message):
                raise CompileError(file, line, message)
        _unknown(node)

    def joined_records(self, one: list, other: list) -> list:
        """`+` on two sets of records: an identity that both give is an evaluation error, also where the two records are equal, since `+` never replaces a record (§5.1)."""
        first = {held.key: held for held in map(self.record, one)}
        found = dict(first)
        for held in map(self.record, other):
            if held.key in first:
                self.erred = True
            found.setdefault(held.key, held)
        return list(found.values())

    def one_each(self, records: list) -> list:
        """The records of a set that a line writes out or that `set(...)` gives: two records of one identity are one where they are equal, and an evaluation error of the line where a field of them differs (§5.1)."""
        found: dict = {}
        for held in map(self.record, records):
            first = found.setdefault(held.key, held)
            if first is not held and not self.same_record(first, held):
                self.erred = True
        return list(found.values())

    def record(self, value: object) -> Ref:
        """A record of a set of records, with the state that holds it where a host value names it by its identity alone. The pass refuses a record that a line builds there."""
        held = self.anchored(value)
        assert isinstance(held, Ref), held
        return held

    def same_record(self, a: Ref, b: Ref) -> bool:
        """Whether two records of one identity are equal, as `==` compares them: by every field where two sources hold them, and else as one record."""
        if _stored_apart(a, b):
            return self.encoded(a) == self.encoded(b)
        if _by_fields(a, b):
            return self.same(a, b, a.sort)
        return True

    def chosen(self, node: t.Coalesce | t.If, env: dict, read) -> list | None:
        """The list or the set that `??` or `if` takes, as `read` gives one: by its distinct items, or by its positions."""
        if isinstance(node, t.If):
            branch = node.then if self.holds(node.condition, env) else node.otherwise
            return None if branch is None else read(branch, env)
        found = read(node.left, env)
        if found is not None:
            return found
        # `xs ?? []` is written without its right side.
        return [] if node.right is None else read(node.right, env)

    def host_records(self, node: t.HostRecords, env: dict) -> list | None:
        """The records that a host function holds for its arguments, None where an argument is missing, or where a host function of an optional type gives no set for them."""
        args = self.host_arguments(node.arguments, node.params, env)
        if args is None:
            return None
        name = node.host.name
        if node.known and not self.has(host_given_relation(name), *args):
            self.erred = True
        if node.optional and not self.has(host_relation(name), *args):
            # The host gives no set for the arguments.
            return None
        when = host_relation(name)
        assert node.sort.item is not None
        keys = self.rows(state_relation(node.state, when), *args)
        return [
            Ref(node.state, when, key, node.sort.item, args=args) for (key,) in keys
        ]

    def field_rows(self, owner: object, name: str, sort: Sort) -> list[tuple] | None:
        """The rows of the items of a list or a set field, or None where the value that holds the field is missing. A list holds each item with its position, so its rows stand in the order of the list."""
        match owner:
            case None:
                return None
            case Either(skipped=skipped, chosen=chosen):
                self.field_rows(skipped, name, sort)
                return self.field_rows(chosen, name, sort)
            case Built(there=there, sort=built):
                # What the line gives the field is read also where the value that it builds is missing.
                rows = self.given_rows(owner, name, sort)
                if built.partial and name not in self.setting(owner):
                    # A patch that does not set the field gives no collection.
                    return None
                return rows if there else None
            case Held(host=host, args=args):
                rows = self.rows(host_field_relation(host, name), *args)
            case Item(name=given, position=position):
                # An item of a list in the response holds the items of its field after its position.
                rows = self.rows(response_item_relation(given, name), position)
            case Given(path=path, sort=given):
                if given.partial and not self.has(set_relation(*path), name):
                    # A patch that does not set the field gives no collection.
                    return None
                rows = self.rows(arg_relation(*path, name))
            case Changed(patch=patch):
                # What the patch gives the field is read also where it does not set it, so its evaluation error counts.
                rows = self.field_rows(patch, name, sort)
                return rows if name in self.setting(owner) else None
            case Ref(key=key, when=when, args=args):
                relation = field_relation(self.state_of(owner), name, when)
                rows = self.rows(relation, *args, key)
            case Item(name=given, position=position):
                rows = self.rows(response_item_relation(given, name), position)
            case str():
                if name not in json.loads(owner):
                    # An item holds a list or a set field in its one text, with its default where the item leaves it out; a patch leaves out what it does not set.
                    return None
                return _inside(owner, name, sort)
            case _:
                raise TypeError(
                    f"the items of {name} are read of a value that holds none"
                )
        return sorted(rows)

    # Conditions

    def holds(self, node: t.Value, env: dict) -> bool:
        """Whether a condition holds. `and` and `or` read every operand, so the evaluation error of one counts whatever the others say (§5)."""
        match node:
            case t.All(conditions=conditions):
                return all(self.each(conditions, env))
            case t.Any(conditions=conditions):
                return any(self.each(conditions, env))
            case t.Not(condition=condition):
                return not self.holds(condition, env)
            case t.Present(value=t.Local(sort=Sort(kind="list" | "set")) as passed):
                # A parameter of a definition that is a list or a set stands for the collection that a line passes, which is read through its items.
                return self.items(passed, env) is not None
            case t.Present(
                value=t.HostRecords() | t.Records() | t.If() | t.Coalesce() as held
            ) if (item := t.sort_of(held).item) is not None and item.kind == "entity":
                # A set of records is read through its records, which are missing where the host gives no set.
                return self.items(held, env) is not None
            case t.Present(value=value):
                return self.value(value, env) is not None
            case t.Compare(op=op, left=left, right=right):
                a = self.anchored(self.whole(left, env))
                b = self.anchored(self.whole(right, env))
                if _missing(a) or _missing(b):
                    # The fields of a value that an expression builds are read whatever the other side is.
                    for side in (a, b):
                        if isinstance(side, (Built, Changed, Either)):
                            self.same(side, None, t.sort_of(left))
                    return False
                if op in ("==", "!=") and _stored_apart(a, b):
                    assert isinstance(a, Ref) and isinstance(b, Ref)
                    return (self.encoded(a) == self.encoded(b)) == (op == "==")
                # A structure that a stored field holds as one text is compared by its fields with a structure that a line builds; two texts, which hold every field in one order, are compared as texts.
                texts = isinstance(a, str) and isinstance(b, str)
                nested = t.sort_of(left).kind in NESTED and not texts
                if op in ("==", "!=") and (nested or _by_fields(a, b)):
                    return self.same(a, b, t.sort_of(left)) == (op == "==")
                return _compare(op, a, b)
            case t.Empty(items=items, negated=negated):
                found = self.items(items, env)
                return found is not None and bool(found) == negated
            case t.SameSets(left=left, right=right, negated=negated):
                ones, others = self.items(left, env), self.items(right, env)
                if ones is None or others is None:
                    # A set that the host does not give compares with no set (§5.3).
                    return False
                one = {item.key: item for item in ones}
                other = {item.key: item for item in others}
                differ = set(one) != set(other) or any(
                    self.encoded(one[key]) != self.encoded(other[key]) for key in one
                )
                return differ == negated
            case t.SameItems(left=left, right=right, negated=negated, ordered=ordered):
                read = self.every if ordered else self.items
                one, other = read(left, env), read(right, env)
                if one is None or other is None:
                    return False
                return _same_items(one, other, ordered) != negated
            case t.In(
                item=item, items=t.Listed() as items, named=named, negated=negated
            ) if named is not None:
                # A name of the list compares the value alone, a built value the value and its fields; an item of the list that is missing makes the whole list missing (§5.3).
                value, name = self.value(item, env), self.value(named, env)
                listed = self.positioned(items, env)
                if value is None or name is None or listed is None:
                    return False
                pairs = zip(node.by_name, listed, strict=True)
                found = any(_same_value(name if n else value, v) for n, (_, v) in pairs)
                return found != negated
            case t.In(item=item, items=items, negated=negated):
                whole = self.whole(item, env)
                value = None if _gone(whole) else whole
                found = self.items(items, env)
                if (value is None or not found) and isinstance(
                    whole, (Built, Changed, Either)
                ):
                    # The fields of a value that a line builds are read where it is missing or no item is there to compare, as `==` reads them beside a missing side.
                    self.same(whole, None, t.sort_of(item))
                # A missing item or a missing collection holds neither `in` nor `not in`.
                if value is None or found is None:
                    return False
                if isinstance(value, STRUCTURES):
                    # A structure, as a choice between an item and a structure that is no item gives, compares field by field with each item, as `==` does (§5.1); each item is compared, for its evaluation errors.
                    sort = t.sort_of(item)
                    same = [self.same(value, other, sort) for other in found]
                    return any(same) != negated
                return any(_same_value(value, other) for other in found) != negated
            case t.Some(var=var, items=items, where=where):
                found = self.items(items, env) or []
                if where is None:
                    return bool(found)
                held = [self.holds(where, {**env, var: item}) for item in found]
                return any(held)
            case t.Nonempty(patch=patch):
                return bool(self.setting(self.whole(patch, env)))
            case t.ActorIs(kind=kind):
                actors = self.rows("attempt_actor")
                return any(kind in self.kinds.get(actor, ()) for (actor,) in actors)
        return self.value(node, env) is True

    def tested(self, node: t.TextTest | t.MadeOf, env: dict) -> bool | None:
        """What a test of a text says, and None where a text that it reads is missing: a condition then does not hold, and a value is missing (§5.3)."""
        match node:
            case t.TextTest(test=test, text=text, part=part):
                whole = self.value(text, env)
                piece = self.value(part, env)
                if whole is None or piece is None:
                    return None
                return _text_test(test, _text(whole), _text(piece))
            case t.MadeOf(text=text, sets=sets, listed=listed):
                value = self.value(text, env)
                given = [self.value(item, env) for item in listed]
                if value is None or any(item is None for item in given):
                    return None
                allowed = set("".join(_text(item) for item in given))
                return all(
                    c in allowed or any(within(RANGES[word], c) for word in sets)
                    for c in _text(value)
                )

    def each(self, conditions: tuple[t.Value, ...], env: dict) -> list[bool]:
        """What every one of the conditions says: each is read, whatever the others say."""
        return [self.holds(c, env) for c in conditions]

    def anchored(self, value: object) -> object:
        """A record that a host value names without its state, as a record of the one state that holds its entity."""
        if isinstance(value, Ref) and value.state is None:
            state = self.holders.get(t.named(value.sort))
            if state is not None:
                return dataclasses.replace(value, state=state, when="before")
        return value

    def listed_item(self, value: object) -> object:
        """An item of a list or a set that a line writes out. A record that a value names by its identity alone is the record of the one state that holds its entity, and missing where that state does not hold it."""
        if not isinstance(value, Ref) or value.state is not None:
            return value
        held = self.anchored(value)
        assert isinstance(held, Ref)
        if held.state is None:
            return held
        if not self.has(state_relation(held.state, held.when), *held.args, held.key):
            return None
        return held

    def encoded(self, record: Ref) -> set[tuple[str, str]]:
        """Every field of a stored record as text, the identity among them (§5.1)."""
        assert record.state is not None
        state = self.states[record.state]
        found = set()
        relation = state_relation(state.name, record.when)
        if len(state.keys) == 1 and self.has(relation, *record.args, record.key):
            # A record that its state does not hold has no identity there.
            found.add((state.keys[0], str(record.key)))
        for name in state.stored:
            relation = field_relation(state.name, name, record.when)
            for row in self.rows(relation, *record.args, record.key):
                found.add((name, "|".join(str(v) for v in row)))
        return found

    def same(self, a: object, b: object, sort: Sort) -> bool:
        """Whether two structures of one type are equal: each field is absent in both, or present in both with one value, and two patches set the same fields (§5.1). Every field of both is read, so its evaluation error counts whatever the other fields say."""
        shape = self.shapes[t.named(sort)]
        equal = not sort.partial or self.setting(a) == self.setting(b)
        for declared in shape.fields:
            # Each field is compared, so its evaluation error counts whatever an earlier one says.
            equal = self.same_at(a, b, declared) and equal
        return equal

    def same_at(self, a: object, b: object, declared: t.Stored) -> bool:
        """Whether a field is absent in two values, or present in both with one value. The fields of a side that is missing are read too, for their evaluation errors."""
        name, sort = declared.name, declared.sort
        if sort.kind in NESTED:
            x, y = self.field(a, name, sort), self.field(b, name, sort)
            found = self.same(x, y, sort)
            if _missing(x) or _missing(y):
                return _missing(x) and _missing(y)
            return found
        if sort.kind in COLLECTIONS:
            return self.same_field(a, b, name, sort)
        x, y = self.source(a, name, sort), self.source(b, name, sort)
        if x is None or y is None:
            return x is None and y is None
        return _compare("==", x, y)

    def gives(self, built: Built, name: str) -> bool:
        """Whether a constructor gives a field: it names the field or its field group, or a patch sets it, or a value that is no patch holds it."""
        for given, _ in built.named:
            if given == name or name in dict(built.groups).get(given, ()):
                return True
        for patch, given in built.patches:
            shape = self.shapes.get(t.named(given))
            if shape is None or all(f.name != name for f in shape.fields):
                continue
            if not given.partial or name in self.setting(patch):
                return True
        return False

    def unset(self, value: object, name: str) -> bool:
        """Whether a patch, or the way of a choice that is one, does not set the field `name`."""
        match value:
            case Either(chosen=chosen):
                return self.unset(chosen, name)
            case Built(sort=sort, there=True) if sort.partial:
                return name not in self.setting(value)
            case Given(sort=sort) if sort.partial:
                return name not in self.setting(value)
            case Changed(there=True):
                return name not in self.setting(value)
            case str():
                # An item holds a list or a set field in its one text, with its default where the item leaves it out; a patch leaves out what it does not set.
                return name not in json.loads(value)
        return False

    def lacking(self, built: Built) -> bool:
        """Whether a complete input that a constructor builds has no value of a field that it requires, and so is missing (§4.9). Each such field is read, for its evaluation error."""
        lacks = False
        for f in self.shapes[t.named(built.sort)].fields:
            if not f.required:
                continue
            if f.sort.kind in COLLECTIONS:
                # The items are read, for their evaluation errors, also where a missing patch gives them; a field that the line gives `absent` or a value that is missing has none, as a field of a single value.
                self.given_rows(built, f.name, f.sort)
                if not self.gives(built, f.name):
                    lacks = True
                    continue
                lacks = self.lacks_rows(built, f.name, f.sort) or lacks
            else:
                lacks = _missing(self.field(built, f.name, f.sort)) or lacks
        return lacks

    def lacks_rows(self, value: object, name: str, sort: Sort) -> bool:
        """Whether a value gives a list or a set field that has no default no value: what gives the field, a field or a field group of a line, a patch that sets it, or the base, gives it `absent` or a value that is missing."""
        match value:
            case Either(chosen=chosen):
                return self.lacks_rows(chosen, name, sort)
            case Changed(patch=patch):
                return self.lacks_rows(patch, name, sort)
            case Built():
                groups = dict(value.groups)
                for given, node in reversed(value.named):
                    if given != name and name not in groups.get(given, ()):
                        continue
                    if node is None:
                        return True
                    if given == name:
                        return self.collected(node, value.env, sort) is None
                    return self.lacks_rows(self.whole(node, value.env), name, sort)
                for patch, given in reversed(value.patches):
                    patched = self.shapes.get(t.named(given))
                    if patched is None or all(f.name != name for f in patched.fields):
                        continue
                    if not given.partial or name in self.setting(patch):
                        return self.lacks_rows(patch, name, sort)
                if not value.defaults:
                    return self.lacks_rows(value.base, name, sort)
        return False

    def setting(self, patch: object) -> frozenset[str]:
        """The fields that a patch sets, each to a value or to `absent`. `changed(p, r)` sets each field that `p` sets to a value other than the value of `r`, which is read for each such field; a patch that a constructor builds sets each field that it gives."""
        match patch:
            case Built(sort=sort, there=there, sets=sets) if sort.partial:
                if not sets:
                    fields = self.shapes[t.named(sort)].fields
                    before, self.erred = self.erred, False
                    found = frozenset(
                        f.name for f in fields if self.gives(patch, f.name)
                    )
                    sets.append((found, self.erred))
                    self.erred = before or self.erred
                found, erred = sets[0]
                self.erred = self.erred or erred
                # A patch that is missing sets nothing.
                return found if there else frozenset()
            case Given(path=path):
                return frozenset(name for (name,) in self.rows(set_relation(*path)))
            case str():
                # An item holds a patch as one text: the fields that it sets to a value, and under `absent` those that it clears.
                found = json.loads(patch)
                return frozenset(found) - {ABSENT} | frozenset(found.get(ABSENT, ()))
            case Either(skipped=skipped, chosen=chosen):
                # The side of `??` that is missing is read too, so its evaluation error counts.
                self.setting(skipped)
                return self.setting(chosen)
            case Changed(patch=given, record=record, sort=sort, there=there, sets=sets):
                if not sets:
                    fields = {f.name: f for f in self.shapes[t.named(sort)].fields}
                    before, self.erred = self.erred, False
                    found = frozenset(
                        name
                        for name in self.setting(given)
                        if not self.same_at(given, record, fields[name])
                    )
                    sets.append((found, self.erred))
                    self.erred = before or self.erred
                found, erred = sets[0]
                self.erred = self.erred or erred
                return found if there else frozenset()
        # A patch that is missing sets nothing.
        return frozenset()

    def same_field(self, a: object, b: object, name: str, sort: Sort) -> bool:
        """Whether a list or a set field of two structures holds the same items. A patch that does not set the field holds no list and no set, as a field that is absent holds no value."""
        assert sort.item is not None
        found = [self.field_rows(side, name, sort) for side in (a, b)]
        one, other = (
            None if rows is None else [_decode(row[-1], sort.item) for row in rows]
            for rows in found
        )
        if one is None or other is None:
            return one is None and other is None
        return _same_items(one, other, sort.kind == "list")

    # The lines of the event

    def contribute(self, site: Site, unit: Unit | None) -> None:
        if unit is None or unit != self.without:
            self.contributions.add((site.code, site.id))

    def item_break(self, line: t.Holds) -> None:
        self.contribute(line.site, self.stated[id(line)][0])

    def present(self, reads: tuple[t.Value, ...]) -> bool:
        """Whether every read that other lines establish is there, read in order up to the first that is missing: the line says nothing then, so it reads no more. A read counts no evaluation error: the line that establishes it does."""
        try:
            return all(self.value(read, {}) is not None for read in reads)
        finally:
            self.erred = False

    def noted[T](self, site: Site, found: T) -> T:
        """Note the evaluation error of what a line has just read at the site of the line, and give back what the line found."""
        if self.erred:
            self.errors.add(site.id)
        self.erred = False
        return found

    def lines(self, lines: tuple[t.Line, ...]) -> None:
        for line in lines:
            stated = self.stated.get(id(line), [])
            match line:
                case t.Refinement(site=site, path=path, sort=sort, state=state):
                    for (raw,) in self.rows(arg_relation(*path)):
                        value = _decode(raw, sort)
                        if state is not None:
                            there = self.has(state_relation(state), raw)
                            value = Ref(state, "before", raw, sort) if there else None
                        held = self.holds(line.condition, {"value": value})
                        if not self.noted(site, held):
                            self.contribute(site, stated[0])
                case t.Require(site=site, reads=reads, condition=condition):
                    if self.present(reads):
                        if not self.noted(site, self.holds(condition, {})):
                            self.contribute(site, stated[0])
                        self.reported.append(line)
                case t.RequireAll(site=site, reads=reads):
                    if self.present(reads):
                        broken = self.noted(site, self.broken(line))
                        for unit, found in zip(stated, broken, strict=True):
                            if found:
                                self.contribute(site, unit)
                        self.reported.append(line)
                case t.ItemRules(path=path, owner=owner, sort=sort, rules=ruled) if (
                    sort.kind not in COLLECTIONS
                ):
                    if owner is None:
                        rows = self.rows(arg_relation(*path))
                        held = _decode(rows[0][0], sort) if rows else None
                    else:
                        held = self.field(Given(path[:-1], owner), path[-1], sort)
                    self.walk(held, sort, ruled, self.item_break, True)
                case t.ItemRules(path=path, owner=owner, sort=sort, rules=ruled):
                    if owner is None:
                        assert sort.item is not None
                        rows = sorted(self.rows(arg_relation(*path)))
                        items = [_decode(row[-1], sort.item) for row in rows]
                    else:
                        items = self.collection(Given(path[:-1], owner), path[-1], sort)
                    self.walk(items, sort, ruled, self.item_break, True)
                case t.When(site=site, reads=reads, condition=condition, lines=inner):
                    if self.present(reads) and self.noted(
                        site, self.holds(condition, {})
                    ):
                        self.lines(inner)
                case _:
                    _unknown(line)

    def rules(self, rules: tuple[t.Rule, ...], env: dict) -> None:
        """The lines of an invariant, for the items that `env` names, and the refinements of stored fields."""
        for rule in rules:
            if isinstance(rule, t.StoredRules):
                self.stored_rules(rule)
                continue
            site = rule.site
            match rule:
                case t.Holds(condition=condition):
                    if not self.noted(site, self.holds(condition, env)):
                        self.contribute(site, self.units.get(id(rule)))
                case t.Under(condition=condition, lines=inner):
                    if self.noted(site, self.holds(condition, env)):
                        self.rules(inner, env)
                case t.Each(var=var, items=items, where=where, lines=inner):
                    held = self.noted(site, self.items(items, env))
                    if held is None:
                        # The collection of an `all` is a read that needs it present (§5.3): without it, each line under the `all` is broken, and none is read.
                        self.break_all(inner)
                        continue
                    found = [{**env, var: item} for item in held]
                    if where is not None:
                        found = [each for each in found if self.holds(where, each)]
                    for each in self.noted(site, found):
                        self.rules(inner, each)
                case t.StoredRule(state=state, record=record, field=field, sort=sort):
                    # The refinement of the identity reads the one field that keys the record.
                    name = field or self.states[state].keys[0]
                    when = rule.when
                    for (key,) in self.rows(state_relation(state, when)):
                        if field and not self.rows(
                            field_relation(state, field, when), key
                        ):
                            continue
                        value = self.field(Ref(state, when, key, record), name, sort)
                        held = self.holds(rule.condition, {"value": value})
                        if not self.noted(site, held):
                            self.contribute(site, self.units.get(id(rule)))
                case t.States(state=state, key=at, record=record, fields=fields):
                    values = [self.value(k, env) for k in at]
                    want = self.texts(self.whole(record, env), fields)
                    self.noted(site, None)
                    if any(v is None for v in values):
                        continue
                    key = self.key(self.states[state], values)
                    self.touched.setdefault(state, set()).add(key)
                    if self.step:
                        self.next |= {(state, key, name, text) for name, text in want}
                    after = Ref(state, "after", key, t.BOOL)
                    there = self.has(state_relation(state, "after"), key)
                    if not there or want != self.encoded(after):
                        self.contribute(site, None)
                case t.Whole():
                    self.stated_whole(rule, env)
                case t.Removes(state=state, key=at):
                    values = [self.value(k, env) for k in at]
                    if self.noted(site, all(v is not None for v in values)):
                        key = self.key(self.states[state], values)
                        self.touched.setdefault(state, set()).add(key)
                case _:
                    _unknown(rule)

    def stored_rules(self, rule: t.StoredRules) -> None:
        """The rules of the structures that a field of each record of a state holds."""
        sort, field = rule.sort, rule.field
        for (key,) in self.rows(state_relation(rule.state, rule.when)):
            owner = Ref(rule.state, rule.when, key, rule.record)
            if sort.kind in COLLECTIONS:
                held = self.collection(owner, field, sort)
            else:
                held = self.field(owner, field, sort)
            self.walk(held, sort, rule.rules, self.stored_break, True)

    def stored_break(self, line: t.Holds) -> None:
        self.contribute(line.site, self.units.get(id(line)))

    def break_all(self, rules: tuple[t.Rule, ...]) -> None:
        """Break each line under an `all` whose collection is missing: a condition does not hold, and a line of the state after states no record that the state after meets."""
        for rule in rules:
            match rule:
                case t.Holds():
                    self.contribute(rule.site, self.units.get(id(rule)))
                case t.Under(lines=inner):
                    self.break_all(inner)
                case t.Each(lines=inner, unread=unread):
                    self.break_all(inner)
                    for site in unread:
                        self.contribute(site, None)
                case t.States() | t.Whole() | t.Removes():
                    self.contribute(rule.site, None)
                case _:
                    _unknown(rule)

    # The state after the event (§6)

    def texts(
        self, value: object, fields: tuple[tuple[str, Sort], ...]
    ) -> set[tuple[str, str]]:
        """Every field of a record that a line gives, as text: an item of a list is its position and its value. A missing record has none. Every field is read, so its evaluation error counts."""
        if isinstance(value, Ref):
            record = self.anchored(value)
            assert isinstance(record, Ref) and record.state is not None
            found = self.encoded(record)
            keys = self.states[record.state].keys
            if value.state is None and len(keys) == 1:
                # A host value that names a record holds its identity, whatever the state holds.
                found.add((keys[0], str(record.key)))
            return found
        found = set()
        for name, sort in fields:
            if sort.kind in NESTED:
                held = self.field(value, name, sort)
                if held is not None:
                    # A missing structure that a line builds is read too, so the evaluation error of what the line gives its fields counts.
                    text = whole_item(self.plain(held, sort))
                    if not _missing(held):
                        found.add((name, text))
            elif sort.kind in COLLECTIONS:
                rows = self.field_rows(value, name, sort) or []
                found |= {(name, "|".join(str(v) for v in row)) for row in rows}
            else:
                held = self.source(value, name, sort)
                if held is not None:
                    found.add((name, _text(held)))
        return set() if _missing(value) else found

    def plain(self, value: object, sort: Sort) -> object:
        """A structure as the text that a relation holds it in gives it: its fields in their declared order, as the reader of a snapshot writes them (app_snapshot._plain). A patch holds the fields that it sets, and under `absent` those that it clears."""
        if isinstance(value, str):
            return json.loads(value)
        found: dict = {}
        cleared = []
        setting = self.setting(value) if sort.partial else None
        for f in self.shapes[t.named(sort)].fields:
            if setting is not None and f.name not in setting:
                continue
            if f.sort.kind in NESTED:
                held = self.field(value, f.name, f.sort)
                if held is not None:
                    # A missing structure is read too, for its evaluation error.
                    plain = self.plain(held, f.sort)
                    if not _missing(held):
                        found[f.name] = plain
                        continue
            elif f.sort.kind in COLLECTIONS:
                rows = self.field_rows(value, f.name, f.sort)
                if rows is not None:
                    assert f.sort.item is not None
                    found[f.name] = _plain_items(rows, f.sort)
                    continue
            else:
                held = self.source(value, f.name, f.sort)
                if held is not None:
                    found[f.name] = _plain_value(held)
                    continue
            if setting is not None:
                cleared.append(f.name)
        if cleared:
            found[ABSENT] = cleared
        return found

    def given_rows(self, built: Built, name: str, sort: Sort) -> list[tuple]:
        """The rows of the items of a list or a set field of a built value, as the relation of the field holds them: the last field or field group of the line that gives the field gives them, and the default where it gives the field `absent` or a value that is missing; else the last patch that sets it, then the base, then the default."""
        stated = self.stated_rows(built, name, sort)
        if stated is None:
            return self.patched_rows(built, len(built.patches), name, sort)
        found, fallback = stated
        return fallback if found is None else found

    def stated_rows(
        self, built: Built, name: str, sort: Sort
    ) -> tuple[list[tuple] | None, list[tuple]] | None:
        """What the last field or field group of the line that gives a list or a set field gives it, None where it gives `absent` or a value that is missing, with the rows of the default; None where the line gives the field neither way."""
        groups = dict(built.groups)
        for given, node in reversed(built.named):
            if given != name and (node is None or name not in groups.get(given, ())):
                continue
            # The default is read first, so its evaluation error counts whatever the line gives the field, as for a field of a single value.
            fallback = self.default_rows(built, name, sort)
            if node is None:
                return None, fallback
            if given == name:
                return self.collected(node, built.env, sort), fallback
            return self.field_rows(self.whole(node, built.env), name, sort), fallback
        return None

    def collected(self, node: t.Value, env: dict, sort: Sort) -> list[tuple] | None:
        """The items of the list or the set that a line gives a field of a sort, as the relation of the field holds them: an item of a list after its position. None where the list or the set is missing. A number that the items of the field do not hold is an evaluation error, as one that is given to a field of a single value (§4.4, §5.4)."""
        assert sort.item is not None
        values = self.every(node, env)
        if values is None:
            return None
        # An item that is itself a list or a set holds its own items to the type of those items.
        # An item in error is an evaluation error of the line, and no item of the field.
        held = [
            item
            for item in values
            if not isinstance(item, Err) and _items_held([item], sort.item)
        ]
        kept = [_kept(item, sort.item) for item in held]
        if len(kept) != len(values):
            # An item that the field does not hold is an evaluation error of the line, and no item of the field.
            self.erred = True
        if sort.kind == "list":
            return [(n, item) for n, item in enumerate(kept)]
        return [(item,) for item in kept]

    def default_rows(self, built: Built, name: str, sort: Sort) -> list[tuple]:
        """The items of the default of a list or a set field of a value that a constructor builds: none where the default is empty."""
        shape = self.shapes.get(t.named(built.sort))
        declared = (
            next((f for f in shape.fields if f.name == name), None) if shape else None
        )
        node = None
        if declared is not None:
            node = declared.after if self.side == "after" else declared.default
        return [] if node is None else self.collected(node, {}, sort) or []

    def patched_rows(
        self, built: Built, upto: int, name: str, sort: Sort
    ) -> list[tuple]:
        """The items of a list or a set field from the patches before `upto`, as `patched` reads a field: what stands before a patch that may leave the field is read whatever the patch sets, so its evaluation error counts."""
        if upto == 0:
            if not built.defaults:
                return self.field_rows(built.base, name, sort) or []
            return self.default_rows(built, name, sort)
        patch, given = built.patches[upto - 1]
        patched = self.shapes.get(t.named(given))
        if patched is None or all(f.name != name for f in patched.fields):
            return self.patched_rows(built, upto - 1, name, sort)
        if not given.partial:
            # A complete input gives the field or leaves it without an item.
            return self.field_rows(patch, name, sort) or []
        rest = self.patched_rows(built, upto - 1, name, sort)
        # A patch that is missing, or that does not set the field, leaves it.
        found = self.field_rows(patch, name, sort)
        return rest if found is None else found

    def own_key(self, value: object, state: t.State, fields) -> object:
        """The key of a record that a line gives, from the fields of its key, or None where one of them has no value."""
        sorts = dict(fields)
        values = [self.source(value, name, sorts[name]) for name in state.keys]
        if _missing(value) or any(v is None for v in values):
            return None
        return self.key(state, values)

    def stated_whole(self, rule: t.Whole, env: dict) -> None:
        """`after.s == X` where it applies: the state after the event holds the records of X, and no other; each record has exactly its fields."""
        state = self.states[rule.state]
        want: dict[object, set[tuple[str, str]]] = {}
        parts = []
        differ = gone = False
        for part in rule.parts:
            keys = set()
            stated: list[tuple[object, set[tuple[str, str]]]] = []
            for record in part.records:
                value = self.whole(record, env)
                rows = self.texts(value, rule.fields)
                key = self.own_key(value, state, rule.fields)
                if key is not None:
                    stated.append((key, rows))
            if part.items is not None:
                found = self.items(part.items, env)
                # A set that the host does not give states no state after, so the line holds for none (§2.12).
                gone = gone or found is None
                for item in found or []:
                    assert isinstance(item, Ref)
                    stated.append((item.key, self.encoded(item)))
            for key, rows in stated:
                keys.add(key)
                # A state holds one record under a key, so two records of one key that differ hold for no state.
                differ = differ or want.setdefault(key, rows) != rows
            parts.append(keys)
        for n, first in enumerate(parts):
            if any(first & second for second in parts[n + 1 :]):
                # A record that two sides of one `+` both give.
                self.erred = True
        self.noted(rule.site, None)
        self.wholly.add(rule.state)
        for key, rows in want.items() if self.step else ():
            self.next |= {(rule.state, key, name, text) for name, text in rows}
        relation = state_relation(rule.state, "after")
        after = {key for (key,) in self.rows(relation)}
        if gone or differ or after != set(want):
            self.contribute(rule.site, None)
        if all(name in state.keys for name in state.stored):
            # With no field outside the key, two records with one key cannot differ.
            return
        for key in after & set(want):
            if want[key] != self.encoded(Ref(rule.state, "after", key, t.BOOL)):
                self.contribute(rule.site, None)

    def frame(self, frame: t.Frame) -> None:
        """The frame of a state: a record that no applicable defining line states or removes stays as it was, unless a line that applies states the state whole."""
        if frame.state in self.wholly:
            return
        state = self.states[frame.state]
        touched = self.touched.get(frame.state, set())
        before = {key for (key,) in self.rows(state_relation(state.name, "before"))}
        after = {key for (key,) in self.rows(state_relation(state.name, "after"))}
        if (before ^ after) - touched:
            self.contribute(frame.site, None)
        for key in (before & after) - touched:
            was = self.encoded(Ref(state.name, "before", key, t.BOOL))
            got = self.encoded(Ref(state.name, "after", key, t.BOOL))
            if was != got:
                self.contribute(frame.site, None)

    def positioned(self, node: t.Value, env: dict) -> list[tuple[tuple, object]] | None:
        """The items of a collection, each with what tells it apart: its position and its value in a list, where a value that the list repeats is an item of its own, and else its value. None where the value that holds the collection is missing."""
        match node:
            case t.Listed(items=items):
                # A record that a host value names by its identity alone is the record of the state that holds its entity, and missing where that state holds none (§5.3).
                values = [self.listed_item(self.value(item, env)) for item in items]
                if any(v is None for v in values):
                    # An item must be present (§5.3); a written list or set of an item that is missing all the same, as a record of the state after that an implementation leaves out, is missing.
                    return None
                return [((n, _raw(v)), v) for n, v in enumerate(values)]
            case t.Param(name=name, sort=sort):
                assert sort.item is not None
                rows = sorted(self.rows(arg_relation(name)))
                return [(row, _decode(row[-1], sort.item)) for row in rows]
            case t.Field(of=of, name=name, sort=Sort(kind="list") as sort):
                assert sort.item is not None
                rows = self.field_rows(self.whole(of, env), name, sort)
                if rows is None:
                    return None
                return [(row, _decode(row[-1], sort.item)) for row in rows]
            case t.Host(sort=Sort(kind="list")):
                found = self.host(node, env)
                if not isinstance(found, list):
                    return None
                return [((n, _raw(v)), v) for n, v in enumerate(found)]
            case t.Let(body=body):
                return self.positioned(body, {})
            case t.Local(name=name, sort=Sort(kind="list") as sort) if isinstance(
                env.get(name), (str, Err)
            ):
                # An item of a list or a set that is itself a list holds its items in their order.
                found = self.unpacked(env[name], sort)
                assert isinstance(found, list)
                return [((n, _raw(v)), v) for n, v in enumerate(found)]
            case t.Local(name=name) if isinstance(env.get(name), list):
                # A list field of a structure that a rule reads holds its items in the order of their positions.
                return [((n, _raw(v)), v) for n, v in enumerate(env[name])]
            case t.Local(name=name) if isinstance(env.get(name), _Lazy):
                # An argument of a definition is read where the line wrote it, so a list keeps its positions.
                held = env[name]
                found = self.positioned(held.node, held.env)
                if found is not None:
                    self.check_items([v for _, v in found], held.holder)
                return found
            case t.Call(definition=definition, arguments=arguments):
                inner = self.inner(definition, arguments, env)
                return self.positioned(definition.body, inner)
            case t.Coalesce() | t.If():
                return self.chosen(node, env, self.positioned)
            case t.Joined(left=left, right=right, sort=Sort(kind="list")):
                # The items of the second list stand after those of the first, so the side tells two of them apart.
                one, other = self.positioned(left, env), self.positioned(right, env)
                if one is None or other is None:
                    return None
                return [
                    ((side, *keys), value)
                    for side, found in enumerate((one, other))
                    for keys, value in found
                ]
            case t.Filter(var=var, items=inner, where=where):
                found = self.positioned(inner, env)
                if found is None:
                    return None
                kept = [self.holds(where, {**env, var: item}) for _, item in found]
                return [each for each, keep in zip(found, kept) if keep]
        found = self.items(node, env)
        return None if found is None else [((_raw(item),), item) for item in found]

    def effect_lines(self, effects: tuple, env: dict, item: str) -> None:
        """The effects of an admitted attempt, for the items that `env` names. `item` tells the items of every `all` around an effect apart: each part of what tells an item apart, after its length in bytes."""
        for effect in effects:
            site = effect.site
            match effect:
                case t.EffectEach(var=var, items=items, where=where, effects=inner):
                    kept = []
                    for keys, value in self.positioned(items, env) or []:
                        each = {**env, var: value}
                        if where is None or self.holds(where, each):
                            texts = [str(key) for key in keys]
                            marks = [f"{len(x.encode())}:{x}" for x in texts]
                            kept.append((each, item + "".join(marks)))
                    for each, mark in self.noted(site, kept):
                        self.effect_lines(inner, each, mark)
                case t.Effect(action=action, when=when, arguments=arguments):
                    if when is not None and not self.holds(when, env):
                        self.noted(site, None)
                        continue
                    needed = True
                    sets = []
                    for position, argument in enumerate(arguments):
                        if argument.records is not None:
                            sets.append((position, argument.records))
                            continue
                        if argument.spelling is not None:
                            spelled = self.spelled(argument, env)
                            unit = Unit("effect_arg", site.id, position, 0)
                            if spelled is not None and unit != self.without:
                                row = (site.id, item, position, spelled)
                                self.effect_arguments.add(row)
                            elif spelled is None and not effect.optional[position]:
                                needed = False
                            continue
                        for k, node in enumerate(argument.values):
                            value = self.value(node, env)
                            unit = Unit("effect_arg", site.id, position, k)
                            if value is not None and unit != self.without:
                                row = (site.id, item, position, _text(value))
                                self.effect_arguments.add(row)
                            elif value is None and not effect.optional[position]:
                                needed = False
                    # The values of a set that a collection gives stand under the call.
                    needed = needed and self.without != Unit("effect", site.id)
                    if needed:
                        self.effects.add((site.id, item, action))
                    for position, records in sets:
                        # The set is read where the effect is not, so its evaluation error counts.
                        kept = self.without != Unit("effect_arg", site.id, position)
                        held = self.items(records, env)
                        if held is None and needed and kept:
                            self.absent_effect_arguments.add((site.id, item, position))
                        for record in held or []:
                            if needed and kept:
                                row = (site.id, item, position, _text(record))
                                self.effect_arguments.add(row)
                    self.noted(site, None)
                case _:
                    _unknown(effect)

    def spelled(self, argument: t.Argument, env: dict) -> str | None:
        """An argument of a code or of an effect as a line writes its value, or None where the value is missing."""
        assert argument.spelling is not None
        return _spell(self.spelled_whole(argument, env), argument.spelling)

    def spelled_whole(self, argument: t.Argument, env: dict) -> object:
        """The value of a spelled argument, in the form that a structure that is one text holds it in, which `_spell` reads; None where the value is missing."""
        sort, node = argument.sort, argument.whole
        assert sort is not None and node is not None
        if sort.kind in COLLECTIONS:
            assert sort.item is not None
            if sort.kind == "list":
                found = self.positioned(node, env)
                items = None if found is None else [v for _, v in found]
            else:
                items = self.items(node, env)
            if items is None:
                return None
            if any(isinstance(v, Err) for v in items):
                # An item in error is an evaluation error of the line, and no item of the argument, as of a field (collected).
                self.erred = True
                items = [v for v in items if not isinstance(v, Err)]
            if not _items_held(items, sort.item):
                # An item that the parameter's items do not hold is an evaluation error, as one of a field or of a definition's parameter (§5.4).
                self.erred = True
            return [self.spelled_part(v, sort.item) for v in items]
        value = self.whole(node, env) if sort.kind in NESTED else self.value(node, env)
        if value is None:
            return None
        # A structure that a line builds on a missing base is read too, so the evaluation error of a field that it gives counts, as under `==`.
        part = self.spelled_part(value, sort)
        if _gone(value):
            return None
        return part

    def spelled_part(self, value: object, sort: Sort) -> object:
        """A value in the form that a structure that is one text holds it in, which `_spell` reads."""
        if sort.kind in ("struct", "input", "group"):
            return self.plain(value, sort)
        if sort.kind in COLLECTIONS and isinstance(value, str):
            # A list or a set that is an item of a set is held as its JSON text.
            return json.loads(value)
        if isinstance(value, (list, tuple, dict)):
            return value
        return _plain_value(value)

    def returned(self, r: t.Returned, admitted: bool) -> None:
        """A field of the response against what the response holds. Each break is a mismatch at the line of the field; a refinement of a field of an item of a list that does not hold is one at the line of the refinement."""
        site = r.site
        given = response_relation(r.name)
        broken = False
        if r.form == "list":
            held = self.has(response_given_relation(r.name))
            if held != admitted:
                self.contribute(site, None)
            if admitted and r.rules is not None:
                rows = sorted(self.rows(response_relation(r.name)))
                assert r.sort.item is not None
                for (position,) in rows:
                    item = Item(r.name, position)
                    self.walk(item, r.sort.item, r.rules, self.response_break, True)
            return
        if r.state is None:
            rows = self.rows(given)
            values = [_decode(raw, r.sort) for (raw,) in rows]
        else:
            relation = state_relation(r.state, given)
            rows = self.rows(relation)
            item = (r.sort.item if r.form == "records" else None) or r.sort
            values = [Ref(r.state, given, key, item, (), True) for (key,) in rows]
        if admitted and r.rules is not None:
            # A row of a set of values holds one item.
            held = r.sort.item if r.sort.kind in COLLECTIONS else r.sort
            assert held is not None
            for value in values:
                self.walk(value, held, r.rules, self.response_break, True)
        broken = not admitted and bool(rows)
        there = bool(rows)
        if r.form == "records":
            there = self.has(response_given_relation(r.name))
            broken = broken or (not admitted and there)
        elif r.form == "record":
            broken = broken or len(rows) > 1
        if admitted:
            owed = not r.sort.optional
            if r.present is not None and self.holds(r.present, {}):
                owed = True
            if not there and owed:
                broken = True
            if not there and isinstance(r.same, t.Compare) and not self.step:
                # The event computes the value or the record that the response lacks, owed or not, as it computes it where the response holds it, and an evaluation error of it beats the mismatch (§6). Each field of what the line builds is read, as a comparison reads it, also on a missing base or patch. The model step computes a value below.
                found = self.anchored(self.whole(r.same.right, {}))
                if isinstance(found, (Built, Changed, Either)):
                    self.same(found, None, t.sort_of(r.same.left))
            if r.same is not None and r.form == "records":
                # The value is read where the response lacks the field, so its evaluation error counts.
                same = self.holds(r.same, {})
                broken = broken or not same
            elif r.same is not None:
                held = [self.holds(r.same, {t.GIVEN: value}) for value in values]
                broken = broken or not all(held)
        if admitted and self.step and r.value is not None:
            value = self.value(r.value, {})
            if value is not None:
                self.valued.add((r.name, _text(value)))
        if self.noted(site, broken):
            self.contribute(site, None)

    def response_break(self, line: t.Holds) -> None:
        self.contribute(line.site, None)

    def kept(self) -> None:
        """The records that no applicable defining line states or removes, as they were, in each state that no such line states whole."""
        for state in self.states.values():
            if state.name in self.wholly:
                continue
            touched = self.touched.get(state.name, set())
            for (key,) in self.rows(state_relation(state.name, "before")):
                if key not in touched:
                    record = Ref(state.name, "before", key, t.BOOL)
                    rows = self.encoded(record)
                    self.next |= {(state.name, key, name, text) for name, text in rows}

    def conformance(self, admitted: bool, step: bool) -> Conformance:
        tree = self.checked_after
        self.step = step
        if admitted:
            self.rules(tree.ensures, {})
        if step:
            self.kept()
        # The rules of a value of the response hold on the state after the event (§4.6), so a default that names a state alone reads that state.
        self.side = "after"
        for returned in tree.returns:
            self.returned(returned, admitted)
        self.side = "before"
        for frame in tree.frames:
            self.frame(frame)
        self.side = "after"
        self.rules(tree.after, {})
        self.side = "before"
        if admitted:
            self.rules(tree.keeps, {})
            self.effect_lines(tree.effects, {}, "")
        mismatches = {site for _, site in self.contributions}
        if self.without is not None and self.without.kind == "mismatch":
            mismatches.discard(self.without.site)
        if self.errors:
            transition = {("error", site) for site in self.errors}
        elif mismatches:
            transition = {("mismatch", site) for site in mismatches}
        else:
            transition = {CONFORMS}
        return Conformance(
            frozenset(transition),
            frozenset(mismatches),
            frozenset(self.errors),
            frozenset(self.effects),
            frozenset(self.effect_arguments),
            frozenset(self.next),
            frozenset(self.valued),
            frozenset(self.absent_effect_arguments),
        )

    def checked(self) -> Checked:
        self.rules(self.loaded.lines, {})
        return Checked(
            frozenset(self.state_outcome()),
            frozenset(self.contributions),
            frozenset(self.errors),
        )

    def state_outcome(self) -> Iterator[tuple[str, str, str]]:
        """An evaluation error beats every broken line, a line that names no code beats every code, and of the codes the one that ranks first is reported."""
        if self.errors:
            for site in self.errors:
                yield ("error", "evaluation", site)
            return
        if not self.contributions:
            yield VALID
            return
        if any(code == "" for code, _ in self.contributions):
            for code, site in self.contributions:
                if code == "":
                    yield ("mismatch", "none", site)
            return
        reported = {code for code, _ in self.contributions}
        ranked = [c for c in self.loaded.codes if c[0] in reported]
        first = min((rank for _, _, rank in ranked), default=None)
        for name, form, rank in ranked:
            if rank == first:
                for code, site in self.contributions:
                    if code == name:
                        yield (form, name, site)

    def broken(self, line: t.RequireAll) -> list[bool]:
        """For each predicate, whether an item for which `where` holds breaks it. Every item and every predicate is read."""
        found = [False] * len(line.predicates)
        items = self.items(line.items, {})
        if items is None:
            # A missing collection breaks each predicate.
            return [True] * len(line.predicates)
        for item in items:
            env = {line.var: item}
            if line.where is None or self.holds(line.where, env):
                held = [self.holds(p, env) for p in line.predicates]
                found = [f or not h for f, h in zip(found, held)]
        return found

    def report(self, line: t.Require | t.RequireAll) -> None:
        """The arguments of the code that a line reports, where its site contributes. Every value is read, also one that a mutation takes out, so its evaluation error counts."""
        site = line.site
        for position, argument in enumerate(line.arguments):
            if argument.spelling is not None:
                whole = self.spelled_whole(argument, {})
                spelled = _spell(whole, argument.spelling)
                if spelled is None or self.without == Unit(
                    "argument", site.id, position, 0
                ):
                    continue
                self.arguments.add((site.id, position, spelled))
                shown = json.dumps(_snapshot_form(whole, argument.spelling))
                self.values.add((site.id, position, shown))
                continue
            if argument.records is not None:
                held = self.items(argument.records, {})
                if held is None:
                    if self.without != Unit("argument", site.id, position, 0):
                        self.absent_arguments.add((site.id, position))
                    continue
                values = [held]
            else:
                values = [[self.value(v, {})] for v in argument.values]
            for k, found in enumerate(values):
                if self.without == Unit("argument", site.id, position, k):
                    continue
                for value in found:
                    if value is not None:
                        self.arguments.add((site.id, position, _text(value)))

    def verdict(self) -> Verdict:
        actors = self.rows("attempt_actor")
        if not any(self.a.actor in self.kinds.get(actor, ()) for (actor,) in actors):
            self.contribute(self.a.deny, self.stated[id(self.a)][0])
        self.lines(self.a.lines)
        for line in self.reported:
            site = line.site
            if line.arguments and (site.code, site.id) in self.contributions:
                self.noted(site, self.report(line))
        return Verdict(
            frozenset(self.outcome()),
            frozenset(self.contributions),
            frozenset(self.arguments),
            frozenset(self.errors),
            frozenset(self.values),
            frozenset(self.absent_arguments),
        )

    def outcome(self) -> Iterator[tuple[str, str, str]]:
        """An evaluation error beats every refusal, and a refusal reports the contributed code that ranks first."""
        if self.errors:
            for site in self.errors:
                yield ("error", "evaluation", site)
            return
        if not self.contributions:
            yield ADMITTED
            return
        ranks = {code: rank for rank, (code, _) in enumerate(self.a.codes)}
        forms = dict(self.a.codes)
        ranked = [ranks[code] for code, _ in self.contributions if code in ranks]
        for code, site in self.contributions:
            if ranked and ranks.get(code) == min(ranked):
                yield (forms[code], code, site)


def _inside(item: str, name: str, sort: Sort) -> list[tuple]:
    """The rows of a field of a struct, an input, or a field group that a relation holds as one text, an item of a list or a set (the reader of a snapshot writes it): one row of the value, none where the item leaves the field out, and for a list or a set field a row of each item, a list with its position."""
    fields = json.loads(item)
    if name not in fields:
        return []
    found = fields[name]
    if sort.kind == "list":
        assert sort.item is not None
        return [(n, _one(each, sort.item)) for n, each in enumerate(found)]
    if sort.kind == "set":
        assert sort.item is not None
        return [(_one(each, sort.item),) for each in found]
    return [(_one(found, sort),)]


def _unpacked(item: str, sort: Sort) -> list:
    """The items of a list or a set that is an item of a list or a set, which a relation holds as one text, each as a relation holds a value of its sort."""
    assert sort.item is not None
    return [_decode(_one(each, sort.item), sort.item) for each in json.loads(item)]


def _one(value: object, sort: Sort) -> object:
    """A value inside such an item, as a relation holds a value of its sort: the item gives a whole number as a text, and a value with fields or items is one text again."""
    if sort.kind in WHOLE:
        return whole_item(value)
    if (
        sort.kind in ("int", "decimal")
        and isinstance(value, str)
        and value.startswith("!")
    ):
        # An error value that a line gave a number field of the item, as a division by zero does: the line that built the item counts its evaluation error.
        return Err(value)
    if sort.kind != "int":
        return value
    text = str(value)
    # A number that a line gives a parameter of `int` and that is no whole number is an evaluation error of the line already (§5.4); it stays the number that it is.
    return int(text) if text.lstrip("-").isdigit() else parse(text)


def _decode(raw: object, sort: Sort) -> object:
    """A value of a relation as a value of its sort."""
    if isinstance(raw, Err):
        return raw
    if sort.kind == "decimal":
        return parse(str(raw))
    if sort.kind == "bool":
        return raw == "true"
    if sort.kind == "entity":
        return Ref(None, "before", raw, sort)
    return raw


def _plain_value(value: object) -> object:
    """A value inside a structure that is one text, as the reader of a snapshot writes it (app_snapshot._part): a whole number is a text, and a reference to a record is the identity of the record, as its state holds it."""
    if isinstance(value, Ref):
        return value.key
    raw = _raw(value)
    if isinstance(raw, int) and not isinstance(raw, bool):
        return str(raw)
    return raw


def _plain_items(rows: list[tuple], sort: Sort) -> list:
    """The items of a list or a set field inside a structure that is one text: a list in the order of its positions, and a set in the order of their texts, each once (app_snapshot._part)."""
    assert sort.item is not None
    whole = sort.item.kind in WHOLE
    # A record is its identity as its state holds it, an integer identity included, as a snapshot writes it (app_snapshot._reference).
    record = sort.item.kind == "entity"
    items = [
        json.loads(row[-1])
        if whole
        else _raw(row[-1])
        if record
        else _plain_value(row[-1])
        for row in rows
    ]
    if sort.kind == "list":
        return items
    texts = {whole_item(item): item for item in items}
    return [texts[text] for text in sorted(texts)]


def _raw(value: object) -> object:
    """A value as a relation holds it."""
    match value:
        case bool():
            return "true" if value else "false"
        case Fraction():
            return canonical(value)
        case Err(text=text):
            return text
        case Ref(key=key):
            return key
        case Item(position=position):
            return position
    return value


# The values that hold fields without being a stored record.
STRUCTURES = (Built, Changed, Either, Given, Held, Item)


def _gone(value: object) -> bool:
    """Whether a value is missing though a line may still read a field of it: one that a constructor or `with` builds on a missing base or patch, `changed(p, r)` of a missing `r` or that a missing value holds, or `a ?? b` of such an a and a missing b."""
    if isinstance(value, Either):
        return _missing(value.chosen)
    return isinstance(value, (Built, Changed)) and not value.there


def _absent(value: object) -> object:
    """A structure as a missing one: a value that a constructor or `with` builds stays, so a read of a field of it still reads what the line gives the field, and `changed(p, r)` stays, so the fields that `p` sets are still compared; their evaluation error counts. Any other structure holds nothing that a line computes."""
    if isinstance(value, (Built, Changed)):
        return dataclasses.replace(value, there=False)
    if isinstance(value, Either):
        chosen = _absent(value.chosen)
        return Either(value.skipped, chosen) if chosen is not None else value.skipped
    return None


def _missing(value: object) -> bool:
    return value is None or _gone(value)


def _scalar(value: object) -> object:
    """A value that a field holds: a reference to a record is given by the identity of the record."""
    if isinstance(value, STRUCTURES):
        raise TypeError("a field takes a value, not a structure")
    return value


def _text(value: object) -> str:
    """A value as text: what a test of a text reads, and what an argument of a code prints."""
    return str(_raw(value))


def _host_arguments(values: list, decimal: tuple[bool, ...]) -> tuple:
    """The arguments of a host function as its relations hold them: a number that is given to a decimal parameter is the text of a decimal, and a number that a line computes for an `int` parameter is whole (§4.4)."""

    def held(value: object, as_decimal: bool) -> object:
        if as_decimal and isinstance(value, int):
            return canonical(value)
        if not as_decimal and isinstance(value, Fraction) and value.denominator == 1:
            return int(value)
        return _raw(value)

    return tuple(held(v, d) for v, d in zip(values, decimal, strict=True))


def _frozen(value: object) -> object:
    """A value that a dictionary can take as a key: a list as a tuple, and a table as its items in order."""
    if isinstance(value, (list, tuple)):
        return tuple(_frozen(v) for v in value)
    if isinstance(value, dict):
        return tuple(sorted((k, _frozen(v)) for k, v in value.items()))
    return value


def _distinct(values: list) -> list:
    """The distinct values of a list, in its order. A whole number and a decimal of one value are one value (§5.4). A record is one with itself alone: two records of one identity from two sources are two items of a list."""
    found: dict = {}
    for value in values:
        if value is not None:
            mark = value if _number(value) or isinstance(value, Ref) else _raw(value)
            found.setdefault(mark, value)
    return list(found.values())


def _of_records(sort: Sort) -> bool:
    """Whether a sort is a set of records."""
    return sort.kind == "set" and sort.item is not None and sort.item.kind == "entity"


def _number(value: object) -> bool:
    return isinstance(value, (int, Fraction)) and not isinstance(value, bool)


def _arith(op: str, a: object, b: object) -> object:
    """A step of arithmetic on two numbers, exactly. An error value among them is the result, the first of them."""
    for value in (a, b):
        if isinstance(value, Err):
            return value
    x, y = Fraction(a), Fraction(b)  # type: ignore[arg-type]
    match op:
        case "+":
            return x + y
        case "-":
            return x - y
        case "*":
            return x * y
        case "/":
            return Err("!div0") if y == 0 else x / y
        case "min":
            return min(x, y)
        case "max":
            return max(x, y)
    raise TypeError(f"the evaluator does not know the operator {op}")


def _round(value: object, count: int) -> object:
    """A number rounded to a count of decimal places, a half away from zero."""
    if isinstance(value, Err):
        return value
    number = Fraction(value)  # type: ignore[arg-type]
    scaled = abs(number) * 10**count
    whole, rest = divmod(scaled.numerator, scaled.denominator)
    if 2 * rest >= scaled.denominator:
        whole += 1
    return Fraction(-whole if number < 0 else whole, 10**count)


def _fits(value: object, sort: Sort) -> bool:
    """Whether a number fits `decimal(p, s)`: at most s decimal places, and at most p - s integer digits; or whether a text has at most the N characters of its `text(N)`, each one code point (§4.4)."""
    if isinstance(value, Err):
        return False
    if sort.kind == "text":
        assert sort.length is not None
        return len(value) <= sort.length  # type: ignore[arg-type]
    assert sort.precision is not None and sort.scale is not None
    number = Fraction(value)  # type: ignore[arg-type]
    count = places(number)
    if count is None or count > sort.scale:
        return False
    return abs(number) < 10 ** (sort.precision - sort.scale)


def _kept(value: object, sort: Sort) -> object:
    """A value that a field of a sort holds, as a relation that a snapshot fills holds it: an `int` as an integer, whatever arithmetic computed it."""
    if sort.kind == "int":
        return int(Fraction(value))  # type: ignore[arg-type]
    return _raw(value)


def _holds(value: object, sort: Sort) -> bool:
    """Whether a field of a sort holds a value: an `int` holds a whole number of 32 bits, and a `decimal(p, s)` a number that fits it. An error value is held by no field."""
    if isinstance(value, Err):
        return False
    if sort.kind == "int":
        return not isinstance(value, Err) and _whole(value)
    if sort.kind == "decimal" and sort.precision is not None:
        return _fits(value, sort)
    if sort.kind == "text" and sort.length is not None:
        return _fits(value, sort)
    return True


def _items_held(items: list, item: Sort) -> bool:
    """Whether the items of a list or a set each fit the sort of its items. An item that is itself a list or a set comes as the text of its JSON."""
    if item.kind in COLLECTIONS:
        assert item.item is not None
        inner = item.item
        for each in items:
            found = json.loads(each) if isinstance(each, str) else each
            if isinstance(found, list) and not _items_held(found, inner):
                return False
        return True
    if item.kind in ("int", "decimal", "text"):
        return all(_holds(each, item) for each in items)
    return True


def _whole(value: object) -> bool:
    """Whether a number is a whole number of 32 bits, which an `int` holds (§4.4)."""
    number = Fraction(value)  # type: ignore[arg-type]
    return number.denominator == 1 and number.numerator in INT_RANGE


def _copy(value: object) -> bool:
    """Whether a value is a record that the response holds: a copy, and no reference to a stored record."""
    return isinstance(value, Ref) and value.copy


def _stored_apart(a: object, b: object) -> bool:
    """Whether a and b are stored records that their identities do not compare: of two states, or of a state and a host value. A record that the response holds is no stored record."""
    if not (isinstance(a, Ref) and isinstance(b, Ref)):
        return False
    if a.state is None or b.state is None or _copy(a) or _copy(b):
        return False
    return (a.state, a.when, a.args) != (b.state, b.when, b.args)


def _by_fields(a: object, b: object) -> bool:
    """Whether `==` between two values compares their fields: one is a structure or a record that the response holds, and the other one of them or a stored record."""
    whole = [isinstance(v, STRUCTURES) or _copy(v) for v in (a, b)]
    held = [
        w or (isinstance(v, Ref) and v.state is not None) for w, v in zip(whole, (a, b))
    ]
    return all(held) and any(whole)


def _same_items(one: list, other: list, ordered: bool) -> bool:
    """Whether two lists hold the same items in the same order, or two sets the same items."""
    if ordered:
        return len(one) == len(other) and all(
            _same_value(a, b) for a, b in zip(one, other)
        )
    return all(
        any(_same_value(a, b) for b in there)
        for here, there in ((one, other), (other, one))
        for a in here
    )


def _same_value(a: object, b: object) -> bool:
    if _number(a) and _number(b):
        return a == b
    return _raw(a) == _raw(b)


def _compare(op: str, a: object, b: object) -> bool:
    """A comparison of two values that are there. An error value is equal to itself alone, and stands in no order."""
    if isinstance(a, STRUCTURES) or isinstance(b, STRUCTURES):
        raise TypeError("a structure is compared as a value")
    if op == "==":
        return _same_value(a, b)
    if op == "!=":
        return not _same_value(a, b)
    if isinstance(a, Err) or isinstance(b, Err):
        return False
    x, y = (a, b) if _number(a) and _number(b) else (_raw(a), _raw(b))
    match op:
        case "<":
            return x < y  # type: ignore[operator]
        case "<=":
            return x <= y  # type: ignore[operator]
        case ">":
            return x > y  # type: ignore[operator]
        case ">=":
            return x >= y  # type: ignore[operator]
    raise TypeError(f"the evaluator does not know the comparison {op}")


def _text_test(test: str, text: str, part: str) -> bool:
    match test:
        case "starts_with":
            return text.startswith(part)
        case "ends_with":
            return text.endswith(part)
        case "contains":
            return part in text
    raise TypeError(f"the evaluator does not know the test {test}")


def within(ranges: tuple[tuple[int, int], ...], character: str) -> bool:
    """Whether a character is of a set of Unicode, which is a tuple of inclusive ranges in order."""
    point = ord(character)
    at = bisect_right(ranges, (point, 0x110000)) - 1
    return at >= 0 and ranges[at][0] <= point <= ranges[at][1]


def _spell(value: object, spelling: t.Spelling) -> str | None:
    """A value, in the form that a structure that is one text holds it in, as a line writes it: `Shape(w: 1, h: 2)` with its fields in their declared order and those without a value left out, `Plan.paid(seats: 3)`, `[a, b]`, and a set sorted. None where the value is missing."""
    if value is None:
        return None
    match spelling.kind:
        case "number":
            return str(_raw(value))
        case "bool":
            return value if isinstance(value, str) else ("true" if value else "false")
        case "json":
            # The text that a snapshot holds a JSON value in, in double quotes, as a call spells it outside a structure too.
            if not isinstance(value, str):
                value = json.dumps(
                    value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
            return json.dumps(value)
        case "text":
            return json.dumps(str(_raw(value)))
        case "struct":
            assert isinstance(value, dict)
            return f"{spelling.name}({_spell_fields(value, spelling.fields, spelling.partial)})"
        case "enum":
            if isinstance(value, str) and value.startswith("{"):
                value = json.loads(value)
            if not isinstance(value, dict):
                return json.dumps(value)
            ((name, fields),) = value.items()
            inner = _spell_fields(fields, dict(spelling.variants).get(name, ()))
            return f"{spelling.name}.{name}({inner})"
        case "list":
            assert spelling.item is not None and isinstance(value, (list, tuple))
            items = [_spell(item, spelling.item) for item in value]
            return "[" + ", ".join(i for i in items if i is not None) + "]"
        case "set":
            assert spelling.item is not None and isinstance(value, (list, tuple))
            return _spell_set(list(value), spelling.item)
    raise AssertionError(spelling.kind)


def _snapshot_form(value: object, spelling: t.Spelling) -> object:
    """A value in the form that a structure that is one text holds it in, as an application snapshot gives a value of its type (docs/cli.md): an `int` a number, a `bool` a boolean, a `json` value its value, a struct, an input, or a field group an object of its fields, with the fields that a patch clears under `absent`, a value of an enum with fields an object of one member, a list or a set an array, a record its identity, and every other value its text."""
    if value is None:
        return None
    match spelling.kind:
        case "number":
            raw = str(_raw(value))
            if spelling.name != "int":
                return raw
            try:
                return int(raw)
            except ValueError:
                # An error value is no number: the line that reads it is an evaluation error, which the verdict reports instead.
                return raw
        case "bool":
            return value is True or value == "true"
        case "json":
            return json.loads(value) if isinstance(value, str) else value
        case "list":
            assert spelling.item is not None and isinstance(value, (list, tuple))
            return [_snapshot_form(item, spelling.item) for item in value]
        case "set":
            # Each item once, in the order of its spelling, so that one set gives one form.
            assert spelling.item is not None and isinstance(value, (list, tuple))
            return [
                _snapshot_form(item, spelling.item)
                for _, item in _set_order(list(value), spelling.item)
            ]
        case "enum":
            if isinstance(value, str) and value.startswith("{"):
                value = json.loads(value)
            if not isinstance(value, dict):
                return value
            ((name, fields),) = value.items()
            return {
                name: _snapshot_fields(fields, dict(spelling.variants).get(name, ()))
            }
        case "struct":
            assert isinstance(value, dict)
            return _snapshot_fields(value, spelling.fields, spelling.partial)
    return str(_raw(value))


def _snapshot_fields(value: dict, fields: tuple, partial: bool = False) -> dict:
    found = {
        name: _snapshot_form(value[name], spelling)
        for name, spelling in fields
        if name in value
    }
    if partial and value.get(ABSENT):
        found[ABSENT] = list(value[ABSENT])
    return found


def _spell_fields(value: dict, fields: tuple, partial: bool = False) -> str:
    """The fields of a structure, `name: value`, in their declared order; a field that a patch clears is `absent`."""
    cleared = set(value.get(ABSENT, ())) if partial else set()
    found = []
    for name, spelling in fields:
        if name in value:
            spelled = _spell(value[name], spelling)
            if spelled is not None:
                found.append(f"{name}: {spelled}")
        elif name in cleared:
            found.append(f"{name}: absent")
    return ", ".join(found)


def _spell_set(items: list, item: t.Spelling) -> str:
    """The items of a set as a line writes it, each once, in their order (`_set_order`)."""
    return "{" + ", ".join(text for text, _ in _set_order(items, item)) + "}"


def _set_order(items: list, item: t.Spelling) -> list[tuple[str, object]]:
    """The items of a set, each once with its spelled text: numbers in the order of their values, texts and values of an enum without fields in the order of their texts, and any other value in the order of its spelled text."""
    spelled: dict[str, object] = {}
    for value in items:
        text = _spell(value, item)
        if text is not None:
            spelled.setdefault(text, value)
    if item.kind == "number":
        # An item that a line could not compute is an evaluation error of the line, which the verdict reports instead of the call.
        order = sorted(spelled, key=_number_order)
    elif item.kind == "text":
        order = sorted(spelled, key=json.loads)
    else:
        order = sorted(spelled)
    return [(text, spelled[text]) for text in order]


def _number_order(text: str) -> tuple:
    """The order of a number of a set by its value; an error value, which is no number, last."""
    try:
        return (0, parse(text))
    except DecimalError:
        return (1, text)
