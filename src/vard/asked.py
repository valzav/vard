"""What a command asks, and the rows of the answer.

A command asks a contract about an attempt (docs/language-reference.md §5), an event of a model about an attempt and about the state after it (§6), or a model about a state that a host loads (§4.8). `Asked` holds what a command reads before any input: the sites where a line reports, each with the label of its rule, the host values that a snapshot gives, the forms of the arguments of the codes and of the effects, and why a frame reports a mismatch. `answer` decides one input with the evaluator and gives the rows that the commands read:

- of an attempt: `outcome`, `contribution`, `witness`, and `code_arg`, with `report_error` for a contract and `eval_error` for an event of a model;
- of the state after an attempt, beside those: `transition`, `mismatch`, `post_error`, `effect`, and `effect_arg`;
- of a loaded state: `outcome`, `broken`, and `load_error`.

`units` holds what a mutation run takes out, one at a time (`vard scenarios --mutate`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vard import app_evaluator, check, evaluator
from vard import app_tree as a
from vard import model as m
from vard import tree as t
from vard.prepared import Prepared
from vard.relations import HostRead
from vard.schema import Sort

Rows = dict[str, list[tuple]]


@dataclass
class Asked:
    sites: dict[str, t.Site]
    # The rows of the answer for one input; with a unit, the rows once the unit is taken out.
    answer: Callable[[Any, Any], Rows]
    units: tuple = ()
    # The arguments of the codes that the lines report, by site: the code and, for each parameter, its name, how its values print, and whether it is a set (vard.schema.arguments_of).
    arguments: dict[str, tuple[str, tuple[tuple[str, str, bool], ...]]] = field(
        default_factory=dict
    )
    # The effects that the check of the state after an event reports, by site: the action and, for each argument, how its values print and whether it is a set (vard.schema.effects_of).
    effects: dict[str, tuple[str, tuple[tuple[str, bool], ...]]] = field(
        default_factory=dict
    )
    # Why a site reports a mismatch, where its line does not say.
    causes: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # The host values that the answer reads, by name; a snapshot gives them (vard.app_snapshot).
    hosts: dict[str, HostRead] = field(default_factory=dict)

    def at(self, site: str) -> str:
        """A site as a verdict names it: its file and line, and the cause where one is known."""
        cause = self.causes.get(site)
        return site if cause is None else f"{site} ({cause})"


def said(unit: Any) -> str:
    """A unit as a mutation run names it: its site, what the run took out there, and which one of them where a site holds several."""
    name = f"{unit.site}: {unit.kind}"
    if unit.kind in ("argument", "effect_arg"):
        # The position of the argument, and which of its values where a line writes out a set.
        value = getattr(unit, "value", 0)
        return f"{name} {unit.part}" + (f", value {value}" if value else "")
    return name if unit.part in (None, 0) else f"{name} {unit.part}"


def contract(contract: m.Contract) -> Asked:
    """What a command asks a contract. An input is a snapshot that vard.snapshot has read."""
    tree = check.typed(contract)

    def answer(snapshot: dict, without: evaluator.Unit | None = None) -> Rows:
        verdict = evaluator.decide(tree, snapshot, without)
        arguments = [
            (site, str(position), evaluator.shown(value))
            for site, position, value in verdict.arguments
        ]
        return {
            "outcome": sorted(verdict.outcome),
            "contribution": sorted(verdict.contributions),
            "witness": sorted(verdict.witnesses),
            "code_arg": sorted(arguments),
            "report_error": sorted(verdict.errors),
        }

    forms = {
        made.site.id: (made.site.code, tuple((n, f, False) for n, f in made.forms))
        for made in tree.with_arguments
    }
    sites = {site.id: site for site in tree.sites}
    return Asked(sites, answer, tuple(evaluator.units(tree)), forms)


@dataclass
class Stepped:
    """What a model step asks an event (vard.step): the check of the state after it, whose answer also holds the state after that the defining lines and the frame give, under `states[STATE]` as rows of the key of a record, a field, and its value as text, and the value of each field of the response that the event computes, under the first of `computed[FIELD]`, beside the sort of the field. `defining` holds the sites of the lines that state the state after."""

    program: Asked
    states: dict[str, str]
    computed: dict[str, tuple[str, Sort]]
    defining: frozenset[str]


def step(prepared: Prepared, name: str) -> Stepped:
    """What a model step asks an event. An event without a step raises the CompileError that says why."""
    decl, file = prepared.schema.event(name)
    tree = prepared.step(decl, file)
    states = {state: f"next {state}" for state in prepared.schema.states}
    computed = {
        r.name: (f"computed {r.name}", r.sort)
        for r in tree.returns
        if r.value is not None
    }
    about = _event(tree.admission, tree, states, {n: c[0] for n, c in computed.items()})
    return Stepped(about, states, computed, frozenset(tree.defining))


def event(prepared: Prepared, name: str, transition: bool = False) -> Asked:
    """What a command asks an event of a model: the admission of an attempt and, with `transition`, the state after it. An input is the relations that vard.app_snapshot fills. A mutation run takes a unit out of the admission, or with `transition` out of the check of the state after."""
    decl, file = prepared.schema.event(name)
    if transition:
        after = prepared.transition(decl, file)
        return _event(after.admission, after)
    return _event(prepared.admission(decl, file), None)


def _event(
    admission: a.Admission,
    after: a.Transition | None,
    states: dict[str, str] | None = None,
    computed: dict[str, str] | None = None,
) -> Asked:
    """What a command asks an event; with `states` and `computed`, the answer also holds the rows of a model step under those names."""

    def answer(relations: Rows, without: app_evaluator.Unit | None = None) -> Rows:
        first = without if after is None else None
        verdict = app_evaluator.decide(admission, relations, first)
        arguments = [(s, str(p), v) for s, p, v in verdict.arguments]
        rows: Rows = {
            "outcome": sorted(verdict.outcome),
            "contribution": sorted(verdict.contributions),
            "witness": [],
            "code_arg": sorted(arguments),
            "code_value": sorted((s, str(p), v) for s, p, v in verdict.values),
            "code_absent": sorted((s, str(p)) for s, p in verdict.absent),
            "eval_error": sorted((site,) for site in verdict.errors),
        }
        if after is not None:
            found = app_evaluator.verify(after, relations, without, states is not None)
            given = [(s, i, str(p), v) for s, i, p, v in found.arguments]
            rows |= {
                "transition": sorted(found.transition),
                "mismatch": sorted((site,) for site in found.mismatches),
                "post_error": sorted((site,) for site in found.errors),
                "effect": sorted(found.effects),
                "effect_arg": sorted(given),
                "effect_absent": sorted((s, i, str(p)) for s, i, p in found.absent),
            }
            for state, name in (states or {}).items():
                held = [(str(k), f, v) for s, k, f, v in found.next if s == state]
                rows[name] = sorted(held)
            for field_name, name in (computed or {}).items():
                rows[name] = sorted((v,) for f, v in found.computed if f == field_name)
        return rows

    tree = admission if after is None else after
    forms = {
        line.site.id: (
            line.site.code,
            tuple((x.name, x.form, x.many) for x in line.arguments),
        )
        for line in app_evaluator.lines_of(admission)
        if isinstance(line, (a.Require, a.RequireAll)) and line.arguments
    }
    effects = {}
    units = app_evaluator.units(admission)
    if after is not None:
        effects = {
            effect.site.id: (
                effect.action,
                tuple((x.form, x.many) for x in effect.arguments),
            )
            for effect in app_evaluator.effects_of(after.effects)
        }
        units = app_evaluator.after_units(after)
    return Asked(
        {site.id: site for site in tree.sites},
        answer,
        tuple(units),
        forms,
        effects,
        {} if after is None else dict(after.causes),
        list(tree.notes),
        dict(tree.hosts),
    )


def state(prepared: Prepared) -> Asked:
    """What a command asks a model about a state that a host loads. An input is the relations that vard.app_snapshot fills for a state."""
    loaded = prepared.loaded()

    def answer(relations: Rows, without: app_evaluator.Unit | None = None) -> Rows:
        checked = app_evaluator.check(loaded, relations, without)
        return {
            "outcome": sorted(checked.outcome),
            "broken": sorted(checked.broken),
            "load_error": sorted((site,) for site in checked.errors),
        }

    return Asked(
        {site.id: site for site in loaded.sites},
        answer,
        tuple(app_evaluator.state_units(loaded)),
        notes=list(loaded.notes),
        hosts=dict(loaded.hosts),
    )
