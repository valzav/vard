"""Print the cases that a project's interface and scenarios state (docs/cli.md, `vard cases`).

An element that sends an event, and a scenario of that event, are one case: the
scenario's state, the gesture that makes the element send the scenario's attempt, and
the outcome that the scenario states. A runner in the project performs each case on the
implemented interface, with a driver for each kind of element.

Vard derives a case from what the core knows of an element: a slot of type `event` with
its arguments, the element that holds each element, and the line that places or opens a
declared element. It knows no gesture, and no meaning of a description's word.

The plan has three parts:

- `elements`: every element of the project's files, as written (vard.written).
- `cases`: one admitted case for each element that sends an event and each scenario of
  that event that fits the element, and the refused cases of each admitted case.
- `uncovered`: every event that an element sends and that has no case, and every code
  of such an event that has no refused case, with the reason.

An admitted case has one refused case for each code that its event can report: the same
state, gesture, and attempt, which the runner answers with the code. It has one more for
each `refused` line of its scenario that the element can perform, with the state, the
host values, and the arguments that the line's change gives. A code with parameters has
no refused case, because the plan has no values for them.

A `refused` line may change the state so that the element cannot perform the attempt, as
when the line's state lacks the record of a row's button. The element then sends the
attempt only from a view of another state, and the scenario's own state is one that it
can send it from. Such a case holds `shown`, the state and the host values of the
scenario, which the interface shows when the gesture begins. Its `state` and `host` are
the line's, which the implementation holds when the attempt arrives.

A scenario fits an element when the element can send the scenario's attempt. Each
argument, as the element writes it, is one of:

- a literal, which must equal the scenario's value as values of the parameter's
  type, so that `1` equals `1.00`;
- a name that an element exposes, or that the declared element takes as a parameter,
  which takes the scenario's value;
- the identity of such a name's record, as `row.id`, which selects the record with
  that identity in the scenario's state before;
- a field of an input that an element exposes, as `draft.name` of a form, which takes
  the scenario's value. The name then holds `fields`, with each field that an argument
  names, and no value for any other field.

A parameter's value passes to the line that places or opens the declared element. An
argument of another form leaves the event without a case.

A path starts at a declared element that no line places or opens, or at a declared
element whose parameters no argument of the event decides: the runner then opens it with
values of its own. Where several lines open an element, the path takes the first in the
files' order, unless a later one starts where the runner chooses no value. A path passes no line under `when`: the plan covers no condition. A name takes no item of a collection that
a line under `when` sets.

The scenarios are read as `vard scenarios` reads them, with the schema of the model,
which gives a state its snapshot form. So a file with a scenario of an event needs
states that a snapshot holds: a state that is a list gives no plan.

A scenario is taken as written. `vard scenarios` checks it against the model.

`vard drive --cases` asks for one more case (vard.drive): the case of an element for the
attempt of a step of a journey, on the state that the implementation holds. Its
arguments and its path are read as above, from the step's values and that state. It
has no scenario, and it states no result.
"""

from __future__ import annotations

import copy
import itertools
import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from vard import application, project_check
from vard import model as m
from vard import planned as planning
from vard.interface import is_list
from vard.model_scenarios import state_tables
from vard.project import Project
from vard.scenario_cases import EventCase, Refusal, held_key, key_text
from vard.schema import Schema
from vard.written import (
    Absent,
    Child,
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
)

NO_CONDITION = "the plan covers no condition"


class Unfit(Exception):
    """Why a scenario, or a step of a journey, gives an element no case."""


@dataclass(frozen=True)
class _Whole:
    """What an argument must be: this value."""

    value: object


@dataclass(frozen=True)
class _Keyed:
    """What a name must hold: the record with this identity."""

    value: object


@dataclass(frozen=True)
class _Part:
    """What a name must hold in one field: this value."""

    field: str
    value: object


@dataclass(frozen=True)
class Attempted:
    """An attempt that an element must send, on the state that it meets: the case that
    holds the state, the host values, the arguments, and the actor, the schema of the
    file that states them, and the file that declares each state of the schema. by is
    what states the attempt, as a reason names it."""

    case: EventCase
    schema: Schema
    states: dict[str, str]
    by: str


@dataclass(frozen=True)
class Stated(Attempted):
    """A scenario of an event, with its file."""

    file: str
    scenario: m.Scenario


@dataclass
class Read:
    """What `vard cases` reads of a project: the plan, where each of its cases comes
    from, in the order of the cases, the interface that gives a case, and the check of
    each listed file on its own."""

    plan: dict
    origins: list[Origin]
    interface: _Plan
    files: dict[str, application._Checker]


@dataclass(frozen=True)
class Origin:
    """Where a case of the plan comes from: its scenario, and for a case that a
    `refused` line gives, the line. `vard drive --cases` runs a case from these."""

    stated: Stated
    line: Refusal | None = None


@dataclass
class _Fit:
    """What one case asks of the elements on its path: the value of each name that an
    element exposes, by the element's id, and what each parameter of a declared element
    must be, by the element's id and the parameter's name."""

    names: dict[int, dict[str, object]] = field(default_factory=dict)
    wanted: dict[tuple[int, str], _Whole | _Keyed] = field(default_factory=dict)


@dataclass(frozen=True)
class _Step:
    """One element of a path. slot is the slot of the element before it that holds or
    opens it. For a declared element that a line places or opens, holder is the element
    with that line, given holds each parameter with the argument that the line gives it,
    and opened says that the line shows the element elsewhere."""

    node: Node
    slot: str | None = None
    opened: bool = False
    given: tuple[tuple[str, Value], ...] = ()
    holder: Node | None = None
    # The parameters of a declared element that starts the path, whose values the
    # runner chooses, because no argument of the event decides them.
    chosen: tuple[str, ...] = ()


def plan(project: Project) -> dict:
    """The plan of a project."""
    return planned(project).plan


def elements(checker: application._Checker, folder: str) -> list[dict]:
    """Every element of a checked model, as the plan prints it in `elements`. The
    plan of the journeys prints them so too (docs/cli.md, `vard journeys`)."""
    built = _Plan(checker, {}, folder)
    return [built.element(node) for node in built.nodes.values()]


def planned(project: Project) -> Read:
    """The plan of a project, with what it was read from. Each file is checked on its
    own, as `vard check` checks it, without the rules of descriptions, which decide
    nothing here."""
    files, whole = project_check.checked(project)
    # The implementation meets the built model: a planned element is no element of the
    # plan, and a planned event has no case (docs/language-reference.md §10.6).
    checkers = {path: planning.built_checker(c) for path, c in whole.items()}
    # One model of every file, where each element has one id.
    _, checker = application.analyze(project_check.one_model(files, project))
    built = _Plan(
        planning.built_checker(checker), _scenarios(checkers), project.folder or "."
    )
    return Read(built.plan(), built.origins, built, whole)


def declared_states(schema: Schema) -> dict[str, str]:
    """The file that declares each state of a schema."""
    return {
        state.name: file
        for file, source in schema.c.model.files.items()
        for state in source.states
        if id(state) in schema.states_in_force
    }


def _scenarios(
    checkers: dict[str, application._Checker],
) -> dict[tuple[str, str], list[Stated]]:
    """The scenarios of each event, by the file and the name that declare the event.
    Each file's scenarios are read from the check of that file alone, as `vard
    scenarios` and `vard drive` read them."""
    found: dict[tuple[str, str], list[Stated]] = {}
    for path, checker in checkers.items():
        scenarios = checker.model.files[checker.model.entry].scenarios
        cases = [checker.cases.found.get(id(scenario)) for scenario in scenarios]
        if not any(isinstance(case, EventCase) for case in cases):
            continue
        schema = Schema(checker.model, scenarios=True)
        states = declared_states(schema)
        for scenario, case in zip(scenarios, cases, strict=True):
            if isinstance(case, EventCase):
                _, declared = schema.event(case.event)
                key = (os.path.realpath(declared), case.event)
                stated = Stated(case, schema, states, "the scenario", path, scenario)
                found.setdefault(key, []).append(stated)
    return found


class _Plan:
    def __init__(
        self,
        checker: application._Checker,
        stated: dict[tuple[str, str], list[Stated]],
        folder: str,
    ):
        self.c = checker
        self.folder = os.path.realpath(folder)
        self.nodes = checker.written.nodes
        self.declared = checker.facts.declared
        self.stated = stated
        # Where each case of the plan comes from, in the order of the cases.
        self.origins: list[Origin] = []
        # For each declared element, the lines that place or open it: the element with
        # the line, the slot, and the value that names the declared element.
        self.openers: dict[int, list[tuple[Node, str, Placed | Ran]]] = {}
        for node in self.nodes.values():
            for slot, values in node.slots.items():
                for value in values:
                    key = value.key if isinstance(value, Placed) else None
                    if isinstance(value, Ran):
                        key = value.target
                    if key is not None and isinstance(value, (Placed, Ran)):
                        target = self.declared[key]
                        self.openers.setdefault(target, []).append((node, slot, value))

    def plan(self) -> dict:
        cases: list[dict] = []
        uncovered: list[dict] = []
        self.origins = []
        for node in self.nodes.values():
            for slot, values in node.slots.items():
                for value in values:
                    if isinstance(value, Sent):
                        self.sent(node, slot, value, cases, uncovered)
        return {
            "elements": [self.element(node) for node in self.nodes.values()],
            "cases": cases,
            "uncovered": uncovered,
        }

    # Cases

    def sent(
        self,
        node: Node,
        slot: str,
        sent: Sent,
        cases: list[dict],
        uncovered: list[dict],
    ) -> None:
        """The cases of one event that an element sends, or why it has none."""

        def without(event: str, reason: str, code: str | None = None) -> None:
            entry: dict = {"element": node.id, "slot": slot, "event": event}
            if code is not None:
                entry["code"] = code
            entry["file"], entry["line"] = self.file(node.file), node.line
            uncovered.append({**entry, "reason": reason})

        if not isinstance(sent.word, m.Call):
            for name in _events(sent.word):
                without(
                    name,
                    f"{self.shown(node)} chooses its event with `if`; {NO_CONDITION}",
                )
            return
        call = sent.word
        decl = self.c.lookup(call.name, node.file)
        assert decl is not None and isinstance(decl.obj, m.AppEvent)
        event = decl.obj
        if slot in node.conditional:
            reason = f"{self.shown(node)} sets {slot} under `when`; {NO_CONDITION}"
            without(event.name, reason)
            return
        scenarios = self.stated.get((os.path.realpath(decl.file), event.name), [])
        if not scenarios:
            without(event.name, f"no scenario states an attempt of {event.name}")
            return
        refusals = self.refusals(event)
        reasons: dict[str, str] = {}
        fitted = 0
        for stated in scenarios:
            try:
                attempt = self.attempt(node, slot, event, sent, stated)
            except Unfit as e:
                reasons[stated.scenario.name] = str(e)
                continue
            fitted += 1
            found = [self.admitted(attempt, stated)]
            found.extend(
                {**attempt, "outcome": "refused", "refusal": refusal}
                for refusal in refusals.values()
                if refusal is not None
            )
            self.origins.extend(Origin(stated) for _ in found)
            for line in stated.case.refused:
                deviating = self.deviation(
                    node, slot, event, sent, stated, line, refusals, attempt
                )
                found.extend(deviating)
                self.origins.extend(Origin(stated, line) for _ in deviating)
            cases.extend(found)
        if fitted:
            for code, refusal in refusals.items():
                if refusal is None:
                    reason = (
                        f"{code} takes parameters, and the plan has no values for them"
                    )
                    without(event.name, reason, code)
            return
        unique = list(dict.fromkeys(reasons.values()))
        if len(unique) == 1:
            without(event.name, unique[0])
        else:
            without(
                event.name,
                "; ".join(f'"{name}": {why}' for name, why in reasons.items()),
            )

    def attempt(
        self, node: Node, slot: str, event: m.AppEvent, sent: Sent, stated: Stated
    ) -> dict:
        """A case without its outcome: the state of a scenario's attempt, and how an
        element performs the attempt."""
        return {
            "scenario": {
                "name": stated.scenario.name,
                "file": self.file(stated.file),
                "line": stated.scenario.line,
            },
            **self.gesture(node, slot, event, sent, stated),
        }

    def senders(
        self, node: Node, declared: str, name: str
    ) -> list[tuple[str, m.AppEvent, Sent]]:
        """Each slot by which an element sends the event of this name that the file
        `declared` declares, with the event and what the slot writes, in the order of
        the element's lines. A slot that the element sets under `when`, or that
        chooses its event with `if`, has no case; an element with no other slot for
        the event is an Unfit."""
        reason = f"{self.shown(node)} sends no {name}"
        found: list[tuple[str, m.AppEvent, Sent]] = []
        for slot, values in node.slots.items():
            for value in values:
                if not isinstance(value, Sent):
                    continue
                for called in _events(value.word):
                    decl = self.c.lookup(called, node.file)
                    if (
                        decl is None
                        or not isinstance(decl.obj, m.AppEvent)
                        or decl.obj.name != name
                        or os.path.realpath(decl.file) != os.path.realpath(declared)
                    ):
                        continue
                    if not isinstance(value.word, m.Call):
                        reason = (
                            f"{self.shown(node)} chooses its event with `if`; "
                            f"{NO_CONDITION}"
                        )
                    elif slot in node.conditional:
                        reason = (
                            f"{self.shown(node)} sets {slot} under `when`; "
                            f"{NO_CONDITION}"
                        )
                    else:
                        found.append((slot, decl.obj, value))
        if not found:
            raise Unfit(reason)
        return found

    def sending(
        self, node: Node, senders: list[tuple[str, m.AppEvent, Sent]], stated: Attempted
    ) -> tuple[str, dict]:
        """How an element performs an attempt by the first of these slots that can
        send it: the slot, and `gesture` for it. With no such slot, the Unfit of the
        first one."""
        reasons: list[Unfit] = []
        for slot, event, sent in senders:
            try:
                return slot, self.gesture(node, slot, event, sent, stated)
            except Unfit as e:
                reasons.append(e)
        raise reasons[0]

    def gesture(
        self, node: Node, slot: str, event: m.AppEvent, sent: Sent, stated: Attempted
    ) -> dict:
        """How an element performs an attempt on the state that the attempt meets: the
        state, the host values, the path to the element with the values that make it
        send the attempt, and what it sends."""
        call = sent.word
        assert isinstance(call, m.Call)
        case = stated.case
        params = [name for name, _ in event.params]
        names = [*params[: len(call.args)], *(name for name, _ in call.kwargs)]
        written = dict(zip(names, sent.values, strict=True))
        fit = _Fit()
        for name, t in event.params:
            what = f"argument {name} of {event.name}"
            if name in written and name in case.args:
                want = _Whole(case.args[name])
                self.need(node, written[name], want, stated, fit, what, t)
            elif (
                name in written and t.optional and self.draft_field(node, written[name])
            ):
                # `absent` for a field of an input: the gesture leaves the field empty.
                field_name = written[name]
                assert isinstance(field_name, Name)
                want = _Part(field_name.names[1], None)
                self.bind(node, field_name.names[0], want, stated, fit, what)
            elif name in written:
                raise Unfit(f"{stated.by} states no {what}")
            elif name in case.args:
                raise Unfit(f"{self.shown(node)} sends no {what}")
        steps = self.route(node, stated, fit, frozenset())
        attempt: dict = {"slot": slot, "event": event.name, "arguments": case.args}
        if case.actor is not None:
            attempt["actor"] = case.actor
        return {
            "state": state_tables(stated.schema, case.before),
            "host": case.hosts,
            "path": self.path(steps, fit),
            "sends": attempt,
        }

    def admitted(self, attempt: dict, stated: Stated) -> dict:
        """The admitted case of a scenario, with the result that the scenario states."""
        case = stated.case
        found = {**attempt, "outcome": "admitted"}
        # `then admitted` states the admission alone, and no result.
        if case.admitted is None:
            found["response"] = case.response
            found["after"] = state_tables(stated.schema, case.after)
        return found

    def refusals(self, event: m.AppEvent) -> dict[str, dict | None]:
        """Each code that an event can report, as a refused case holds it: the code, its
        message, and each parameter, or field that a parameter keeps, whose rule
        reports the code. A code with parameters has None: the plan has no values for
        them."""
        at: dict[str, list[dict]] = {}
        for code, _, param, part in self.c.refusing(event):
            places = at.setdefault(code, [])
            if param is not None:
                place = {"parameter": param}
                if part is not None:
                    place["field"] = part
                if place not in places:
                    places.append(place)
        found: dict[str, dict | None] = {}
        for code, declared in self.c.reports(event).items():
            if any(d.params for d in declared):
                found[code] = None
                continue
            refusal: dict = {"code": code}
            message = next((d.message for d in declared if d.message is not None), None)
            if message is not None:
                refusal["message"] = message
            found[code] = {**refusal, "at": at[code]}
        return found

    def deviation(
        self,
        node: Node,
        slot: str,
        event: m.AppEvent,
        sent: Sent,
        stated: Stated,
        line: Refusal,
        refusals: dict[str, dict | None],
        correct: dict,
    ) -> list[dict]:
        """The refused case of a `refused` line of a scenario that fits an element, when
        the element can perform the attempt that the line's change gives. correct is the
        scenario's own attempt, as the element performs it."""
        refusal = (
            refusals[line.code]
            if line.code in refusals
            else self.unreported(stated, line.code)
        )
        if refusal is None:
            return []
        case = stated.case
        changed = replace(
            case, before=line.before, hosts=line.hosts, args=line.args, actor=line.actor
        )
        try:
            attempt = self.attempt(
                node, slot, event, sent, replace(stated, case=changed)
            )
        except Unfit:
            # On the line's state the element cannot perform the attempt, and on the
            # scenario's state it can: a view of that state is how the element sends
            # the attempt that the line's state refuses.
            if line.changed != "state":
                return []
            attempt = {
                "scenario": correct["scenario"],
                "state": state_tables(stated.schema, line.before),
                "host": line.hosts,
                "shown": {"state": correct["state"], "host": correct["host"]},
                "path": correct["path"],
                "sends": correct["sends"],
            }
        deviation: dict = {"line": line.line, "changed": line.changed}
        if line.argument is not None:
            deviation["argument"] = line.argument
        return [
            {
                **attempt,
                "outcome": "refused",
                "refusal": refusal,
                "deviation": deviation,
            }
        ]

    def unreported(self, stated: Stated, code: str) -> dict | None:
        """The refusal of a `refused` line whose code the event cannot report: the code
        as the scenario's file declares it. The scenario is taken as written."""
        checker = stated.schema.c
        declared = checker.scopes[checker.model.entry].codes.get(code)
        if declared is not None and declared.params:
            return None
        refusal: dict = {"code": code}
        if declared is not None and declared.message is not None:
            refusal["message"] = declared.message
        return {**refusal, "at": []}

    def need(
        self,
        node: Node,
        value: Value,
        want: _Whole | _Keyed,
        stated: Attempted,
        fit: _Fit,
        what: str,
        t: m.TypeRef,
    ) -> None:
        """Make an argument, as a line of node writes it, be what a scenario states. t
        is the type of the argument's parameter."""
        match value:
            case Literal(value=literal) if isinstance(want, _Whole):
                if not self.equal(literal, want.value, t):
                    raise Unfit(
                        f"{self.shown(node)} writes {what} as {_literal(literal)}, "
                        f"and {stated.by} states {_literal(want.value)}"
                    )
                return
            case Name(names=(name,)):
                self.bind(node, name, want, stated, fit, what)
                return
            case Name(names=(name, part)) if isinstance(want, _Whole):
                if self.identity(node, name) == part:
                    self.bind(node, name, _Keyed(want.value), stated, fit, what)
                    return
                if self.input_of(node, name):
                    self.bind(node, name, _Part(part, want.value), stated, fit, what)
                    return
            case Name(names=(name, _, _, *_) as names) if self.input_of(node, name):
                raise Unfit(
                    f"{self.shown(node)} writes {what} as {'.'.join(names)}, a field "
                    f"of a field of {name}, and the plan gives a value to a field of "
                    "an input, and to no field of a field"
                )
        raise Unfit(
            f"{self.shown(node)} writes {what} in a form that is no literal, no name "
            "that an element exposes or takes, no identity of such a name, and no "
            "field of an input that an element exposes"
        )

    def equal(self, literal: str | int | bool, stated: object, t: m.TypeRef) -> bool:
        """Whether a literal is the value that a scenario states, as values of the
        parameter's type: 1 and 1.00 are one decimal, and two offsets may name one
        time."""
        if isinstance(stated, (dict, list)):
            return False
        sort = self.c.sort(t)
        return key_text(literal, sort) == key_text(stated, sort)

    def bind(
        self,
        node: Node,
        name: str,
        want: _Whole | _Keyed | _Part,
        stated: Attempted,
        fit: _Fit,
        what: str,
    ) -> None:
        """Give a name that a line of node reads what a scenario states."""
        kind, at = self.scope(node, name)
        if isinstance(want, _Part):
            # Only an input that an element exposes takes a value for one field.
            assert kind == "exposed"
            held = fit.names.setdefault(at.id, {}).setdefault(name, {"fields": {}})
            assert isinstance(held, dict)
            fields = held.get("fields")
            if fields is None:
                raise Unfit(f"two arguments give {name} two values")
            if fields.setdefault(want.field, want.value) != want.value:
                raise Unfit(f"two arguments give {name}.{want.field} two values")
            return
        if kind == "parameter":
            prior = fit.wanted.setdefault((at.id, name), want)
            if prior != want:
                raise Unfit(f"two arguments give {name} of {at.name} two values")
            return
        if kind != "exposed":
            raise Unfit(
                f"{what} reads {name}, which no element exposes and no declared "
                "element takes"
            )
        binding = self.exposed(at, name, want, stated, what)
        prior = fit.names.setdefault(at.id, {}).setdefault(name, binding)
        if prior != binding:
            raise Unfit(f"two arguments give {name} two values")

    def scope(self, node: Node, name: str) -> tuple[str, Node]:
        """What a name is on a line of node, and the element that gives it: a name that
        the element or one around it exposes, a `let`, or a parameter of the declared
        element. The nearest element decides, as the checker's scope does."""
        at = node
        while True:
            if name in at.lets:
                return "let", at
            if any(s.exposed and s.name == name for s in at.element.slots):
                return "exposed", at
            if at.parent is None:
                break
            at = self.nodes[at.parent]
        if any(name == param for param, _ in at.params):
            return "parameter", at
        return "other", at

    def exposed(
        self, at: Node, name: str, want: _Whole | _Keyed, stated: Attempted, what: str
    ) -> dict:
        """The value that the gesture gives a name that element at exposes: a value,
        or the record of a state that an item of a collection is."""
        ref, source = self.item_of(at, name)
        # An item of a collection that a line sets under `when`, whatever the
        # collection is.
        if source in at.conditional:
            raise Unfit(f"{self.shown(at)} sets {source} under `when`; {NO_CONDITION}")
        if ref is None:
            if isinstance(want, _Keyed):
                raise Unfit(
                    f"{what} reads the identity of {name}, which is no item of a state"
                )
            return {"value": want.value}
        if isinstance(want, _Whole):
            raise Unfit(
                f"{what} is {name}, an item of {ref.name}, and the plan selects a "
                "record by its identity"
            )
        # A scenario's file may hold another state of the same name.
        info = stated.schema.states.get(ref.name)
        declared = stated.states.get(ref.name, "")
        if info is None or os.path.realpath(declared) != os.path.realpath(ref.file):
            raise Unfit(
                f"{stated.by} does not read the state {ref.name} of "
                f"{self.file(ref.file)}"
            )
        if info.composite:
            raise Unfit(
                f"{what} reads {name}, and a record of {ref.name} has a key of "
                "several fields"
            )
        key = held_key(stated.schema.c, want.value, info.identity)
        if key not in stated.case.before.get(ref.name, {}):
            raise Unfit(f"the state before holds no record {key} of {ref.name}")
        return {"state": ref.name, "key": key}

    def draft_field(self, node: Node, value: Value) -> bool:
        """Whether an argument, as a line of node writes it, is a field of an input that
        an element exposes, as `draft.title`."""
        return (
            isinstance(value, Name)
            and len(value.names) == 2
            and self.identity(node, value.names[0]) != value.names[1]
            and self.input_of(node, value.names[0])
        )

    def input_of(self, node: Node, name: str) -> bool:
        """Whether a name on a line of node is an input that an element exposes, as the
        draft of a form: its fields are the fields that the gesture fills."""
        kind, at = self.scope(node, name)
        return kind == "exposed" and any(
            s.exposed and s.name == name and s.type.name == "input"
            for s in at.element.slots
        )

    def item_of(self, at: Node, name: str) -> tuple[StateRef | None, str]:
        """The state whose records a name that element at exposes is an item of, when
        the name is an item of a slot that names a state; and that slot."""
        slot = next(s for s in at.element.slots if s.exposed and s.name == name)
        source = slot.type.slot or ""
        held = at.slots.get(source, [])
        if len(held) == 1 and isinstance(held[0], StateRef):
            return held[0], source
        return None, source

    def identity(self, node: Node, name: str) -> str | None:
        """The field that is the identity of the record that a name holds, when the name
        holds a record with a key of one field: an item of a state, or a parameter
        whose type is an entity."""
        kind, at = self.scope(node, name)
        shape: object = None
        if kind == "exposed":
            ref, _ = self.item_of(at, name)
            decl = self.c.lookup(ref.name, ref.file) if ref is not None else None
            if decl is not None and isinstance(decl.obj, m.State):
                shape = self.c.resolve(decl.obj.type.item)
        elif kind == "parameter":
            shape = self.c.resolve(dict(at.params)[name])
        if isinstance(shape, m.Shape) and shape.is_entity:
            keys = [f.name for f in shape.fields if f.identity]
            if len(keys) == 1:
                return keys[0]
        return None

    def route(
        self, node: Node, stated: Attempted, fit: _Fit, above: frozenset[int]
    ) -> list[_Step]:
        """The elements from the start of a path to node. above holds the declared
        elements whose paths are being found, which a path does not pass again."""
        chain = [node]
        while chain[-1].parent is not None:
            chain.append(self.nodes[chain[-1].parent])
        chain.reverse()
        top = chain[0]
        if top.id in above:
            raise Unfit(f"only a line inside {top.name} places or opens it")
        steps = [_Step(top)]
        for outer, inner in itertools.pairwise(chain):
            if inner.slot is None:
                raise Unfit(f"a clause of {self.shown(outer)} writes the element")
            if inner.when or inner.slot in outer.conditional:
                raise Unfit(f"{self.shown(inner)} stands under `when`; {NO_CONDITION}")
            steps.append(_Step(inner, inner.slot))
        if top.when:
            raise Unfit(f"{top.name} stands under `when`; {NO_CONDITION}")
        decided = [name for name, _ in top.params if (top.id, name) in fit.wanted]
        if top.params and not decided:
            # The path starts here, and the runner opens the element with values of
            # its own, as with the tenant that its test set up.
            chosen = tuple(name for name, _ in top.params)
            return [_Step(top, chosen=chosen), *steps[1:]]
        for name, _ in top.params:
            if (top.id, name) not in fit.wanted:
                raise Unfit(
                    f"the event's arguments decide parameter {decided[0]} of "
                    f"{top.name}, and not parameter {name}"
                )
        openers = self.openers.get(top.id, [])
        if not openers:
            if top.params:
                raise Unfit(f"no line places or opens {top.name}")
            return steps
        reasons: list[str] = []
        # The first path in the files' order, unless a later one starts where the
        # runner chooses no value, as at the frame of an application.
        found: tuple[list[_Step], _Fit] | None = None
        for holder, slot, value in openers:
            trial = copy.deepcopy(fit)
            try:
                first = self.opened(top, holder, slot, value, stated, trial)
                before = self.route(holder, stated, trial, above | {top.id})
            except Unfit as e:
                reasons.append(str(e))
                continue
            path = [*before, first, *steps[1:]]
            if found is None or (found[0][0].chosen and not path[0].chosen):
                found = (path, trial)
            if not path[0].chosen:
                break
        if found is None:
            raise Unfit(reasons[0])
        path, trial = found
        fit.names, fit.wanted = trial.names, trial.wanted
        return path

    def opened(
        self,
        top: Node,
        holder: Node,
        slot: str,
        value: Placed | Ran,
        stated: Attempted,
        fit: _Fit,
    ) -> _Step:
        """The step into declared element top through one line that places or opens it,
        with what the line's arguments must then be."""
        if isinstance(value, Placed) and value.when or slot in holder.conditional:
            raise Unfit(
                f"{self.shown(holder)} names {top.name} under `when`; {NO_CONDITION}"
            )
        call = value.call
        params = [name for name, _ in top.params]
        names = [] if call is None else [*params[: len(call.args)], *dict(call.kwargs)]
        given = tuple(zip(names, value.values, strict=True))
        written = dict(given)
        for name, t in top.params:
            want = fit.wanted[(top.id, name)]
            what = f"argument {name} of {top.name}"
            if name not in written:
                raise Unfit(f"{self.shown(holder)} gives no {what}")
            self.need(holder, written[name], want, stated, fit, what, t)
        shown_elsewhere = isinstance(value, Ran) or not value.inside
        return _Step(top, slot, shown_elsewhere, given, holder)

    def path(self, steps: list[_Step], fit: _Fit) -> list[dict]:
        """A path as the plan prints it, from its start."""
        found: list[dict] = []
        params: dict[int, dict[str, object]] = {}
        for step in steps:
            entry: dict = {"element": step.node.id}
            if step.slot is not None:
                entry["slot"] = step.slot
            if step.opened:
                entry["opened"] = True
            if step.chosen:
                chosen: dict[str, object] = {
                    name: {"runner": True} for name in step.chosen
                }
                params[step.node.id] = chosen
                entry["parameters"] = chosen
            if step.holder is not None and step.given:
                taken = {
                    name: self.came(step.holder, value, name, step.node, fit, params)
                    for name, value in step.given
                }
                params[step.node.id] = taken
                entry["parameters"] = taken
            if step.node.id in fit.names:
                entry["with"] = fit.names[step.node.id]
            found.append(entry)
        return found

    def came(
        self,
        holder: Node,
        value: Value,
        name: str,
        top: Node,
        fit: _Fit,
        params: dict[int, dict[str, object]],
    ) -> object:
        """What a parameter of a declared element came to, from the argument that a line
        of holder gives it."""
        want = fit.wanted[(top.id, name)]
        if isinstance(value, Name) and len(value.names) == 1:
            kind, at = self.scope(holder, value.names[0])
            if kind == "exposed":
                return fit.names[at.id][value.names[0]]
            return params[at.id][value.names[0]]
        return {"value": want.value}

    def file(self, path: str) -> str:
        """A file as the plan names it: from the folder of `vard.toml`, so that the plan
        does not depend on the folder that the command runs in."""
        return Path(os.path.relpath(os.path.realpath(path), self.folder)).as_posix()

    def shown(self, node: Node) -> str:
        """An element in a reason: its name, or its kind and line."""
        if node.name is not None:
            return node.name
        return f"the {node.element.name} at line {node.line}"

    # Elements

    def element(self, node: Node) -> dict:
        found: dict = {"id": node.id, "kind": self.c.kind_key(node.element)}
        bases = []
        base = self.c.specializes.get(id(node.element))
        while base is not None:
            bases.append(self.c.kind_key(base))
            base = self.c.specializes.get(id(base))
        if bases:
            found["specializes"] = bases
        if node.name is not None:
            found["name"] = node.name
        found["file"], found["line"] = self.file(node.file), node.line
        if node.params:
            found["parameters"] = [
                {"name": name, **self.typed(t)} for name, t in node.params
            ]
        if node.parent is not None:
            found["inside"] = node.parent
        if node.slot is not None:
            found["slot"] = node.slot
        if node.when:
            found["when"] = True
        slots: dict = {}
        for slot in node.element.slots:
            values = node.slots.get(slot.name)
            many = is_list(slot.type)
            # A list slot that is set to an empty list is set, and holds no value.
            if slot.exposed or values is None or not (values or many):
                continue
            # A line that writes several values of another form is shown once.
            kept: list[Value] = []
            lines: set[int] = set()
            for value in values:
                line = _line(value)
                if line is not None:
                    if line in lines:
                        continue
                    lines.add(line)
                kept.append(value)
            shown = [self.value(node, value) for value in kept]
            slots[slot.name] = shown if many or len(shown) > 1 else shown[0]
        found["slots"] = slots
        if node.conditional:
            found["conditional"] = sorted(node.conditional)
        return found

    def value(self, node: Node, value: Value) -> object:
        written = _line(value)
        if written is not None:
            return self.other(node, written)
        match value:
            case Literal(value=literal):
                return literal
            case Field(name=name, shape=shape, type=t):
                return self.field(name, shape, t)
            case StateRef(name=name):
                return {"state": name}
            case Name(names=names):
                return {"name": ".".join(names)}
            case Sent(word=m.Call() as call, values=values):
                decl = self.c.lookup(call.name, node.file)
                assert decl is not None and isinstance(decl.obj, m.AppEvent)
                params = [name for name, _ in decl.obj.params]
                return {
                    "event": call.name,
                    "arguments": self.arguments(node, params, call, values),
                }
            case Ran(name=name, value=held, target=target, call=call, values=values):
                ran: dict = {"action": name}
                if target is not None:
                    top = self.nodes[self.declared[target]]
                    ran["element"] = top.id
                    if call is not None and values:
                        params = [name for name, _ in top.params]
                        ran["arguments"] = self.arguments(node, params, call, values)
                elif held is not None:
                    ran["value"] = self.value(node, held)
                return ran
            case InputRef(input=inp):
                shape = self.c.shape_of(inp)
                fields = self.c.input_fields(inp)
                return {
                    "input": inp.name,
                    "fields": [
                        self.field(name, shape, t) for name, t in fields.items()
                    ],
                }
            case Child(id=ident):
                return {"element": ident}
            case Placed(key=key, call=call, values=values, inside=inside, when=when):
                top = self.nodes[self.declared[key]]
                placed: dict = {"element": top.id}
                if values:
                    params = [name for name, _ in top.params]
                    placed["arguments"] = self.arguments(node, params, call, values)
                if not inside:
                    placed["reference"] = True
                if when:
                    placed["when"] = True
                return placed
            case Sent(word=m.If(line=line)):
                return self.other(node, line)
        raise AssertionError(value)

    def arguments(
        self, node: Node, params: list[str], call: m.Call, values: tuple[Value, ...]
    ) -> dict:
        """Each argument of a call under its parameter's name."""
        names = [*params[: len(call.args)], *(name for name, _ in call.kwargs)]
        return {
            name: self.value(node, value)
            for name, value in zip(names, values, strict=True)
        }

    def other(self, node: Node, line: int) -> dict:
        """A value that the plan does not resolve: the line that writes it."""
        text = self.c.model.files[node.file].source_lines[line - 1].strip()
        return {"written": text, "line": line}

    def field(self, name: str, shape: m.Shape | None, t: m.TypeRef) -> dict:
        found: dict = {"field": name}
        declared = None
        if shape is not None:
            found["of"] = shape.name
            declared = next((f for f in shape.fields if f.name == name), None)
        if declared is not None and declared.label is not None:
            found["label"] = declared.label
        return {**found, **self.typed(t)}

    def typed(self, t: m.TypeRef) -> dict:
        """A type as written, and the values of an enum with their labels."""
        found: dict = {"type": _type(t)}
        if t.optional:
            found["optional"] = True
        _, decl = self.c.unalias(t)
        if decl is not None and isinstance(decl.obj, m.Enum):
            found["values"] = [
                (
                    {"value": v.name}
                    if v.label is None
                    else {"value": v.name, "label": v.label}
                )
                for v in decl.obj.values
            ]
        return found


def _line(value: Value) -> int | None:
    """The line of a value that the plan gives as the line that writes it: a value of
    another form, a value of the host, a text with insertions, `absent`, a label, a
    sort key, and an action with an id and its text."""
    match value:
        case Other(line=line) | Absent(line=line) | Label(line=line) | Key(line=line):
            return line
        case HostRef(line=line) | Inserted(line=line):
            return line
        case Ran(label=Label(ident=str(), text=str(), line=line)):
            return line
    return None


def _events(word: object) -> list[str]:
    """The events that an `if` chooses between."""
    match word:
        case m.If(then=a, otherwise=b):
            return list(dict.fromkeys([*_events(a), *_events(b)]))
        case m.Call(name=name):
            return [name]
    return []


def _type(t: m.TypeRef) -> str:
    if t.name in ("list", "set") and t.item is not None:
        return f"{t.name}[{_type(t.item)}]"
    if t.name == "or":
        return " or ".join(_type(option) for option in t.options)
    if t.name == "decimal" and t.precision is not None:
        return f"decimal({t.precision}, {t.scale})"
    return t.name


def _literal(value: object) -> str:
    """A value in a reason, as a model writes it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return f'"{value}"'
    return str(value)
