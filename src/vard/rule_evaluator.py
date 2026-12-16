"""Find where the rules of descriptions do not hold, from their typed trees (vard.rule_tree) and the standard facts of a model (vard.facts).

The answer is one row for each finding: the number of its rule, the element or the event where it stands, or 0 for a rule that holds for the model as a whole, and its witness as text, which is empty where the rule names none.

A node of a kind that the evaluator does not know is an error, and never a value.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import product
from typing import NoReturn

from vard import rule_tree as t

Row = tuple[int, int, str]


class _Facts:
    """The facts of a model, as a rule reads them."""

    def __init__(self, relations: dict[str, list[tuple]]):
        bases: dict[str, set[str]] = {}
        for kind, base in relations["specializes"]:
            bases.setdefault(kind, set()).add(base)
        # The elements of each kind: its own, and those of each kind that specializes it.
        self.of_kind: dict[str, list[int]] = {}
        for element, kind, _ in relations["element"]:
            for known in _reached(kind, bases):
                self.of_kind.setdefault(known, []).append(element)
        parents: dict[int, set[int]] = {}
        for child, parent in relations["inside"]:
            parents.setdefault(child, set()).add(parent)
        # The elements that hold an element, at any depth. An element that holds itself, at any depth, is among them.
        self.around = {
            child: set().union(*(_reached(parent, parents) for parent in held))
            for child, held in parents.items()
        }
        self.values: dict[tuple[int, str], set[str]] = {}
        for element, slot, value in relations["slot_value"]:
            self.values.setdefault((element, slot), set()).add(value)
        self.set = {(element, slot) for element, slot in relations["slot_set"]}
        self.events = [event for event, _ in relations["event"]]
        self.of_events = {
            name: {(event, key) for event, key in relations[name]}
            for name in ("event", "event_actor", "event_effect", "event_state")
        }


def _reached[T](start: T, steps: dict[T, set[T]]) -> set[T]:
    """What a start reaches through the steps, itself included."""
    found = {start}
    waiting = [start]
    while waiting:
        for other in steps.get(waiting.pop(), ()):
            if other not in found:
                found.add(other)
                waiting.append(other)
    return found


def findings(
    trees: list[t.RuleTree],
    relations: dict[str, list[tuple]],
    without: int | None = None,
) -> set[Row]:
    """The findings of the rules over the facts; with `without`, the findings once the rule of that number is taken out."""
    run = _Run(_Facts(relations))
    return {
        row for tree in trees if tree.rule.number != without for row in run.of(tree)
    }


class _Run:
    def __init__(self, facts: _Facts):
        self.f = facts

    def of(self, tree: t.RuleTree) -> Iterator[Row]:
        """The findings of one rule: where the conditions above it hold for some choice, and no choice makes its own condition hold."""
        if tree.events:
            subjects = self.f.events
        elif tree.kind is not None:
            subjects = self.f.of_kind.get(tree.kind, [])
        else:
            subjects = [0]
        for subject in subjects:
            for env in self.bound(tree.over, {t.E: subject}):
                if not self.holds(tree.scope, env, {}):
                    continue
                if self.holds(tree.condition, env, {}):
                    continue
                witness = "" if tree.witness is None else str(env[tree.witness])
                yield tree.rule.number, subject if tree.at else 0, witness

    def bound(self, over: tuple[t.Over, ...], env: dict) -> Iterator[dict]:
        """Each way to bind the names of `all`."""
        if not over:
            yield env
            return
        first, rest = over[0], over[1:]
        if first.kind is not None:
            values: list = self.inside(first.kind, first.inside, env)
        else:
            assert first.owner is not None and first.slot is not None
            values = sorted(self.f.values.get((env[first.owner], first.slot), ()))
        for value in values:
            yield from self.bound(rest, {**env, first.var: value})

    def inside(self, kind: str, inside: bool, env: dict) -> list[int]:
        """The elements of a kind, inside what the rule holds for or in the model."""
        found = self.f.of_kind.get(kind, [])
        if not inside:
            return found
        return [e for e in found if env[t.E] in self.f.around.get(e, ())]

    def holds(self, cond: t.Cond, env: dict, chosen: dict) -> bool:
        match cond:
            case t.All(items=items):
                return all(self.holds(item, env, chosen) for item in items)
            case t.Any(items=items):
                return any(self.holds(item, env, chosen) for item in items)
            case t.Not(of=of):
                return not self.holds(of, env, chosen)
            case t.IsSet(owner=owner, slot=slot, negated=negated):
                return ((env[owner], slot) in self.f.set) != negated
            case t.Holds(owner=owner, slot=slot, value=value, negated=negated):
                found = self.value(value, env, chosen)
                if found is None:
                    return False
                held = found in self.f.values.get((env[owner], slot), ())
                return held != negated
            case t.Same(left=left, right=right, negated=negated):
                a = self.value(left, env, chosen)
                b = self.value(right, env, chosen)
                if a is None or b is None:
                    return False
                return (a == b) != negated
            case t.Some(var=var, kind=kind, inside=inside, where=where):
                found = self.inside(kind, inside, env)
                if where is None:
                    return bool(found)
                return any(self.holds(where, {**env, var: e}, chosen) for e in found)
            case t.Choice(slots=slots, of=of):
                options = [
                    sorted(self.f.values.get((env[owner], slot), ())) or [""]
                    for owner, slot in slots
                ]
                return any(
                    self.holds(of, env, {**chosen, **dict(zip(slots, choice))})
                    for choice in product(*options)
                )
            case t.EventHas(relation=relation, var=var, key=key, negated=negated):
                rows = self.f.of_events[relation]
                if key is None:
                    return any(event == env[var] for event, _ in rows)
                return ((env[var], key) in rows) != negated
        _unknown(cond)

    def value(self, term: t.Term, env: dict, chosen: dict) -> object:
        """The value of a term, or None for a slot that is unset, which no comparison holds for."""
        match term:
            case t.Bound(var=var):
                return env[var]
            case t.Chosen(owner=owner, slot=slot):
                return chosen[owner, slot] or None
        _unknown(term)


def _unknown(node: object) -> NoReturn:
    raise TypeError(f"the evaluator does not know {type(node).__name__}")
