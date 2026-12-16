"""The model step: what an application model says an attempt does to a state.

A step takes an application snapshot (vard.app_snapshot) without the state after: the
state before, the host values, the attempt, and under `response` the fields of the
response that the host chooses. It gives the decision of the attempt and, for an attempt
that the model admits, the state after the event and the response.

The step asks the event for its step (vard.asked.step). The answer holds the rows of
the state that the defining lines and the frame give (docs/language-reference.md §6),
and the step reads the state after from them. The check of the event's transition,
which `vard verify` runs, then judges that state with the
response: the step gives a state only when the verdict is `conforms`. So a state that
breaks an invariant, a line of `transition:`, or another postcondition is no result of a
step, and neither is one that two defining lines state differently.

The step and its judge are one reading of the notation, the evaluator. A step checks
a model against itself, and not the evaluator.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from vard import app_snapshot, asked, verify
from vard import model as m
from vard.asked import Asked, Stepped
from vard.decide import Decision, decision
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import STORED, WHOLE, FieldInfo, Schema, Sort, StateInfo
from vard.snapshot import SnapshotError, check_unicode

KEYS = {"state", "host", "attempt", "response"}


@dataclass
class Step:
    """What the model says of one attempt."""

    decision: Decision  # admitted, refused with its code, or an evaluation error
    # The state after an admitted attempt, in the form of a snapshot's `state`, and the
    # response: the fields that the host chose and the fields that the event computes.
    after: dict | None = None
    response: dict | None = None
    effects: list[str] = field(default_factory=list)  # as `vard verify` reports them
    # Why an admitted attempt has no state after it, and the lines that say so.
    problem: str | None = None
    sites: list[str] = field(default_factory=list)


class Steps:
    """The model steps of the events of one model. Each event is prepared once."""

    def __init__(self, schema: Schema):
        self.schema = schema
        self.prepared = Prepared(schema)
        self.programs: dict[str, tuple[Stepped, Asked] | CompileError] = {}

    def compiled(self, event: str) -> tuple[Stepped, Asked]:
        """What a step asks an event and the check of the state after it, which judges
        the step. An event without a step raises the CompileError that says why."""
        if event not in self.programs:
            try:
                self.programs[event] = (
                    asked.step(self.prepared, event),
                    asked.event(self.prepared, event, True),
                )
            except CompileError as e:
                self.programs[event] = e
        found = self.programs[event]
        if isinstance(found, CompileError):
            raise found
        return found

    def step(self, snapshot: dict) -> Step:
        """The step of the attempt that a snapshot holds. A snapshot that is no
        snapshot raises SnapshotError, and an event without a step CompileError."""
        check_unicode(snapshot)
        attempt = snapshot.get("attempt") if isinstance(snapshot, dict) else None
        event = attempt.get("event") if isinstance(attempt, dict) else None
        if not isinstance(event, str):
            raise SnapshotError("the attempt names no event")
        unknown = set(snapshot) - KEYS
        if unknown:
            raise SnapshotError(
                f"a step's snapshot has no {', '.join(sorted(unknown))}"
            )
        if "state" not in snapshot:
            raise SnapshotError("a step's snapshot holds `state`")
        step, judge = self.compiled(event)
        given = snapshot.get("response", {})
        if isinstance(given, dict):
            computed = sorted(set(given) & set(step.computed))
            if computed:
                raise SnapshotError(
                    f"response.{computed[0]}: {event} computes it; a step's snapshot "
                    "gives the fields that the host chooses"
                )
        # The step checks the state after as it gives it. The state before
        # stands in for it: no row of the state after reads it.
        first = self.run(step.program, snapshot, snapshot["state"], given)
        outcome = decision(step.program, first)
        if not outcome.admitted:
            return Step(outcome)
        # An error value is no value of a record's field. The program reports it at
        # the line that states the record. An error at another line may come from
        # the state before, which stands in for the state after in this run: the
        # runs below judge those lines on the state after.
        erred = sorted({site for (site,) in first["post_error"]} & step.defining)
        if erred:
            return _unmet(event, outcome, step.program, "error", erred)
        after = _state(self.schema, step, first)
        response = dict(given)
        held = "a state"
        try:
            if step.computed:
                # A computed field may read the state after the event.
                second = self.run(step.program, snapshot, after, given)
                # An error value is no value of a field. The program reports it at the
                # line of the field, as it reports each evaluation error.
                valued = verify.verdict(step.program, second, None)
                if valued.transition == "error":
                    return _unmet(event, outcome, step.program, "error", valued.sites)
                response |= _computed(self.schema, step, second)
                # The run above read the state after, so a snapshot holds it.
                held = "a response"
            judged = self.run(judge, snapshot, after, response)
        except SnapshotError as e:
            return Step(
                outcome,
                problem=f"the lines of {event} give {held} that no snapshot holds: {e}",
            )
        verdict = verify.verdict(judge, judged, None)
        if verdict.transition != "conforms":
            kind = "error" if verdict.transition == "error" else "mismatch"
            return _unmet(event, outcome, judge, kind, verdict.sites)
        return Step(outcome, after, response, verdict.effects)

    def run(self, program: Asked, snapshot: dict, after: dict, response: dict) -> dict:
        event, file = self.schema.event(snapshot["attempt"]["event"])
        whole = {
            "state": snapshot["state"],
            "host": snapshot.get("host", {}),
            "attempt": snapshot["attempt"],
            "after": after,
            "response": response,
        }
        relations = app_snapshot.to_relations(
            self.schema, event, file, whole, program.hosts, transition=True
        )
        return program.answer(relations, None)


def _unmet(
    event: str, outcome: Decision, program: Asked, transition: str, sites: list[str]
) -> Step:
    """The step of an admitted attempt whose state after the lines of the event do not
    give: the check of a transition names the lines, with `error` or `mismatch`."""
    shown = ", ".join(program.at(site) for site in sites)
    kind = "an evaluation error" if transition == "error" else "a mismatch"
    return Step(
        outcome,
        problem=f"the lines of {event} give no state after the attempt: {kind} at {shown}",
        sites=sites,
    )


def _state(schema: Schema, step: Stepped, tables: dict) -> dict:
    """Every state after the event in a snapshot's form, from the rows of a step
    program: `(identity, field, value)`, each value as text."""
    return {
        name: _records(schema, info, tables.get(step.states[name], []))
        for name, info in schema.states.items()
    }


def _records(schema: Schema, info: StateInfo, rows: list[tuple]) -> dict | list:
    """A state's records: a table under their identities, or a list when the key has
    several fields."""
    stored = schema.stored(info)
    found: dict[str, dict[str, list[str]]] = {}
    for key, name, value in rows:
        found.setdefault(key, {}).setdefault(name, []).append(value)
    records = {
        key: {
            name: value
            for name, f in stored.items()
            for value in _field(schema, f, fields.get(name, []))
        }
        for key, fields in sorted(found.items())
    }
    return list(records.values()) if info.composite else records


def _field(schema: Schema, f: FieldInfo, texts: list[str]) -> list:
    """The value of a record's field as a list of one, or no value for a single value
    that is absent. Where two lines state one field differently, the rows hold both
    values, and this gives one of them: the transition's check then fails at the lines."""
    if f.sort.kind == "list":
        placed = sorted(
            (int(pos), text) for pos, _, text in (t.partition("|") for t in texts)
        )
        return [[_item(schema, f.decl.type, text) for _, text in placed]]
    if f.sort.kind == "set":
        return [[_item(schema, f.decl.type, text) for text in sorted(texts)]]
    if f.sort.kind in STORED and texts:
        return [_part(schema, f.decl.type, json.loads(min(texts)))]
    return [_single(schema, f.sort, min(texts))] if texts else []


def _item(schema: Schema, of: m.TypeRef, text: str):
    """An item of a list or a set of type `of`. An item that is one text in a program
    (app_snapshot._item) is the JSON of its parts."""
    base, _ = schema.c.unalias(of)
    assert base is not None and base.item is not None
    sort = schema.sort(base.item)
    if sort.kind in WHOLE:
        return _part(schema, base.item, json.loads(text))
    return _single(schema, sort, text)


def _part(schema: Schema, t: m.TypeRef, plain):
    """A value inside an item that is one text, in a snapshot's form: what
    app_snapshot._part read to give `plain`."""
    sort = schema.sort(t)
    if sort.kind in ("struct", "input", "group"):
        fields = schema.fields(sort, sort.file or schema.entry, 0)
        return {
            name: _part(schema, fields[name].decl.type, value)
            if name in fields
            else value  # the fields that a patch clears, by name
            for name, value in plain.items()
        }
    if sort.kind in ("list", "set"):
        base, _ = schema.c.unalias(t)
        assert base is not None and base.item is not None
        return [_part(schema, base.item, item) for item in plain]
    return _single(schema, sort, plain)


def _single(schema: Schema, sort: Sort, text):
    """A single value in a snapshot's form, from the text that a program holds."""
    if sort.kind == "entity":
        identity = schema.identity_of(sort, schema.entry, 0)
        sort = schema.sort(schema.held_identity(identity, schema.entry, 0).type)
    if sort.carrying and text.startswith("{"):
        # A value of an enum that carries fields: one entry that names the value and holds its fields.
        ((name, plain),) = json.loads(text).items()
        fields = schema.fields(schema.variant(sort, name), sort.file, 0)
        return {
            name: {k: _part(schema, fields[k].decl.type, v) for k, v in plain.items()}
        }
    match sort.kind:
        case "int":
            return int(text)
        case "bool":
            return text == "true"
        case "json":
            return json.loads(text)
    return text


def _computed(schema: Schema, step: Stepped, tables: dict) -> dict:
    """The computed fields of the response that have a value."""
    return {
        name: _single(schema, sort, rows[0][0])
        for name, (relation, sort) in step.computed.items()
        if (rows := sorted(tables.get(relation, [])))
    }
