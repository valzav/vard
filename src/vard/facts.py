"""The standard facts of an application model (docs/language-reference.md
§9.3): the facts that every description's rules read, the same for every
description. The checker states them while it reads the model's elements;
vard.rule_evaluator runs the rules over them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class Facts:
    """element(id, kind, line), slot_value(element, slot, value), slot_set(element,
    slot), inside(child, parent), and specializes(kind, base). An id is a number that
    the checker gives each element as written; places holds each id's file and line,
    for reports. A kind is an element qualified by the description that first holds
    it, such as `WebUI.form`, and numbered when another declaration took that name
    first (`UI.page#2`). A value is a field that a `data_ref` names, or that the
    value of a `value` slot names, as `field deal_allocation` does, qualified by the
    entity or struct that declares it, such as `Deal.deal_allocation`, and numbered
    when another declaration took that entity's name first (`Thing#2.title`); or the
    quoted text of a `text` slot, as text() writes it. Other values are not facts yet. A
    slot is set when the element gives it a value, and a list slot when it holds an
    item as written. An element is inside the one whose lines hold its line, and a
    declared element inside the element of each line that places it; an element
    that a slot marked `reference` or an action's argument names or holds is not
    inside the line's element.

    An event of the model has event(id, name), event_actor(id, actor),
    event_effect(id, action) for each action that its `effects:` names, and
    event_state(id, state) for each state that its defining lines state (§6). Its id is
    negative, so that it never takes an element's. A name is the declaration's key: its
    name qualified by the first description of its file, as `Vault.write_section`,
    numbered when another declaration took that key first (`Vault.save#2`)."""

    element: list[tuple[int, str, int]] = field(default_factory=list)
    event: list[tuple[int, str]] = field(default_factory=list)
    event_actor: set[tuple[int, str]] = field(default_factory=set)
    event_effect: set[tuple[int, str]] = field(default_factory=set)
    event_state: set[tuple[int, str]] = field(default_factory=set)
    slot_value: set[tuple[int, str, str]] = field(default_factory=set)
    slot_set: set[tuple[int, str]] = field(default_factory=set)
    inside: set[tuple[int, int]] = field(default_factory=set)
    specializes: set[tuple[str, str]] = field(default_factory=set)
    places: dict[int, tuple[str, int]] = field(default_factory=dict)
    # Each declared element's id by its file and name, and the placements of declared
    # elements by those keys, which relations() resolves once the model is read.
    declared: dict[tuple[str, str], int] = field(default_factory=dict)
    placed: set[tuple[tuple[str, str], int]] = field(default_factory=set)
    # What an element writes or names without holding it: an element in a `reference`
    # slot or an action's argument. These are no facts; they say which elements a
    # check of the first element also checks.
    written: set[tuple[int, int]] = field(default_factory=set)
    named: set[tuple[tuple[str, str], int]] = field(default_factory=set)

    def add(self, kind: str, file: str, line: int) -> int:
        """A new element; returns its id."""
        ident = len(self.element) + 1
        self.element.append((ident, kind, line))
        self.places[ident] = (file, line)
        return ident

    def add_event(
        self,
        name: str,
        place: tuple[str, int],
        actor: str,
        actions: set[str],
        states: set[str],
    ) -> int:
        """A new event; returns its id."""
        ident = -(len(self.event) + 1)
        self.event.append((ident, name))
        self.places[ident] = place
        self.event_actor.add((ident, actor))
        self.event_effect.update((ident, action) for action in actions)
        self.event_state.update((ident, state) for state in states)
        return ident

    def placements(self) -> set[tuple[int, int]]:
        """inside(child, parent) for each declared element and a line that places it."""
        return {
            (self.declared[key], parent)
            for key, parent in self.placed
            if key in self.declared
        }

    def reached(self) -> set[tuple[int, int]]:
        """(element, parent) for each element that the parent writes, places, or names."""
        named = {
            (self.declared[key], parent)
            for key, parent in self.named
            if key in self.declared
        }
        return self.inside | self.placements() | self.written | named

    def relations(self, kept: set[int]) -> dict[str, list[tuple]]:
        """The facts of these elements and events, by relation."""
        return {
            "element": sorted(e for e in self.element if e[0] in kept),
            "slot_value": sorted(s for s in self.slot_value if s[0] in kept),
            "slot_set": sorted(s for s in self.slot_set if s[0] in kept),
            "inside": sorted(
                pair
                for pair in self.inside | self.placements()
                if pair[0] in kept and pair[1] in kept
            ),
            "specializes": sorted(self.specializes),
            "event": sorted(e for e in self.event if e[0] in kept),
            "event_actor": sorted(a for a in self.event_actor if a[0] in kept),
            "event_effect": sorted(a for a in self.event_effect if a[0] in kept),
            "event_state": sorted(s for s in self.event_state if s[0] in kept),
        }


def text(pieces: tuple[str, ...]) -> str:
    """The value of a quoted text as a fact: the text as a JSON string, with `{}` in
    place of each insertion and `{{` and `}}` for a brace, so that texts that differ
    only in what they insert are equal. A fact of a text starts with a quote, unlike
    a field and unlike "", which stands for an unset slot."""
    escaped = (p.replace("{", "{{").replace("}", "}}") for p in pieces)
    return json.dumps("{}".join(escaped), ensure_ascii=False)
