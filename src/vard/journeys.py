"""Print the plan of each journey of a project against its interface (docs/cli.md,
`vard journeys`).

A journey states the order of one actor's steps through the product
(docs/language-reference.md §12). The plan says, for each step, which element performs
it, and how a person comes to that element from where the step before left them: the
elements that the person leaves, and those that the person enters. Vard knows no
gesture, so the plan counts no unit: a reader counts the tabs, the forms, and the
fields from the kinds of the elements.

An element performs a step when one of its slots does what the step names: a slot of
type `event` that sends the event, a slot that runs the action, or a slot that reads
the state or the host value. A literal argument of the step must fit what the element
writes there.

Each actor has a trail: the elements from where it starts to where its last step left
it. A way to an element leaves the trail's last elements, none or more but never its
start, and then enters elements, each a child of the element before it or a declared
element that a slot of it places, opens, or references. Of all the ways to all the
elements that perform a step, the plan takes the one that enters the fewest elements,
then the one that leaves the fewest, then the first in the files' order. An actor
without a trail starts at a declared element that no line places or opens.

After the step, the trail ends at the element that performs it, followed by the
declared element that an `on success` reaction of the element opens, if one does. A
step `elsewhere` leaves the trail as it was.

A step of a block `at ELEMENT:` happens at that element. Where the trail does not hold
ELEMENT, the way first goes to it, as to an element that performs a step. Of the
elements that perform the step, the plan takes the one that the fewest moves from
ELEMENT reach, by the lines of the elements or along the trail after ELEMENT, and then
the way to it that enters the fewest elements. That way leaves the trail's last
elements down to where the trail first holds ELEMENT and never that element itself, and
it enters no element that the trail holds up to there, so it does not go back through
a link to where the person came from.
"""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from vard import application, cases, project_check
from vard import model as m
from vard import planned as planning
from vard.journey_cases import JourneyCase, Ref, StepCase
from vard.journey_check import literal
from vard.project import Project
from vard.written import (
    Absent,
    Child,
    HostRef,
    Inserted,
    Literal,
    Name,
    Node,
    Placed,
    Ran,
    Sent,
    StateRef,
    Value,
)


@dataclass(frozen=True)
class _Move:
    """One element of a trail or a way. slot is the slot of the element before it that
    holds, places, or opens it; the start of a trail has none."""

    node: Node
    slot: str | None = None
    opened: bool = False
    when: bool = False


Trail = tuple[_Move, ...]


def plan(project: Project) -> dict:
    """The plan of a project's journeys. Each file is checked on its own, as `vard
    check` checks it, without the rules of descriptions."""
    files, _ = project_check.checked(project)
    _, checker = application.analyze(project_check.one_model(files, project))
    return _Plan(checker, project.folder or ".").plan()


def planner(checker: application._Checker, folder: str) -> _Plan:
    """What gives the plan of a journey against the elements of a checked model.
    `vard drive --cases` asks it for the element of each step of a journey that it
    runs, on the model that the implementation meets."""
    return _Plan(checker, folder)


class _Plan:
    def __init__(self, checker: application._Checker, folder: str):
        self.c = checker
        self.nodes = checker.written.nodes
        self.declared = checker.facts.declared
        self.folder = os.path.realpath(folder)
        # The declared elements that a line places or opens, a reaction's line too.
        opened = {
            move.node.id for node in self.nodes.values() for move in self.moves(node)
        } | {
            self.declared[action.target]
            for node in self.nodes.values()
            for clause, _, _ in self.c.reactions_of(node)
            for action in clause.actions
            if isinstance(action, Ran) and action.target is not None
        }
        self.roots = [
            node
            for node in self.nodes.values()
            if node.parent is None and node.name is not None and node.id not in opened
        ]
        # The plan reads the whole model, and says what a mark `planned` covers
        # (docs/language-reference.md §10.6): each declaration with the mark that
        # covers it, and each declared element with the item of that mark.
        self.covered = planning.covered(checker.model)
        self.planned = {
            self.declared[(path, element.name)]: self.covered[id(element)].item
            for path, source in checker.model.files.items()
            for element in source.elements
            if id(element) in self.covered
        }

    def plan(self) -> dict:
        journeys = [
            self.journey(path, journey)
            for path, source in self.c.model.files.items()
            for journey in source.journeys
        ]
        elements = cases.elements(self.c, self.folder)
        for element in elements:
            # A mark covers a declared element with every element inside it.
            node = self.nodes[element["id"]]
            while node.parent is not None:
                node = self.nodes[node.parent]
            if node.id in self.planned:
                element["planned"] = self.planned[node.id]
        return {"elements": elements, "journeys": journeys}

    def file(self, path: str) -> str:
        """A file as the plan names it: from the folder of `vard.toml`."""
        return Path(os.path.relpath(os.path.realpath(path), self.folder)).as_posix()

    def journey(
        self, path: str, journey: m.Journey, case: JourneyCase | None = None
    ) -> dict:
        """The plan of one journey of the file at path. case holds the values of a
        journey that runs, for a journey that the model of this plan does not hold:
        the built model holds no journey (docs/language-reference.md §10.6)."""
        found: dict = {
            "title": journey.title,
            "file": self.file(path),
            "line": journey.line,
            "actor": journey.actor,
        }
        if journey.story is not None:
            found["story"] = journey.story
        if journey.milestone is not None:
            found["milestone"] = journey.milestone
        trails: dict[str, Trail] = {}
        if journey.start is not None:
            start = self.element(path, journey.start)
            found["start"] = self.named(start)
            trails[journey.actor] = (_Move(start),)
        # The values that the lines of a journey that runs state (vard.journey_cases).
        if case is None:
            case = self.c.journey_cases.get(id(journey))
        found["steps"] = [
            self.step(
                path,
                journey,
                step,
                trails,
                case.steps[at] if case is not None else None,
            )
            for at, step in enumerate(journey.steps)
        ]
        return found

    def element(self, path: str, name: str) -> Node:
        """The declared element that a journey of the file at path names."""
        decl = self.c.lookup(name, path)
        assert decl is not None
        assert isinstance(decl.obj, m.UiDecl)
        return self.nodes[self.declared[(decl.file, decl.obj.name)]]

    def named(self, node: Node) -> dict:
        """A declared element that a journey names, as the plan gives it. The journey
        gives its parameters no value, so they are the reader's to choose."""
        entry: dict = {"element": node.id}
        if node.params:
            entry["parameters"] = {name: {"runner": True} for name, _ in node.params}
        return entry

    # Steps

    def step(
        self,
        path: str,
        journey: m.Journey,
        step: m.JourneyStep,
        trails: dict[str, Trail],
        stated: StepCase | None,
    ) -> dict:
        actor = step.actor or journey.actor
        found: dict = {"line": step.line, "actor": actor}
        if step.named is not None:
            found["as"] = step.named
        at = None
        if step.at is not None:
            at = self.element(path, step.at.name)
            found["at"] = self.named(at)
        if step.word == "elsewhere":
            found["elsewhere"] = step.text
            return found
        what, performers, unfit = self.performers(path, step, stated)
        found[step.word] = what
        trail = trails.get(actor)
        way = (
            self.way(trail, performers)
            if at is None
            else self.way_at(trail, performers, at)
        )
        if way is None:
            found["unserved"] = self.unserved(what, performers, unfit, trail, at)
            if performers:
                found["also"] = [node.id for node in performers]
            return found
        left, moves, node = way
        assert trail is not None or not left
        kept = (trail or ())[: len(trail or ()) - len(left)]
        after = kept + moves
        opens = self.opens(node)
        if opens is not None:
            after += (_Move(opens, None, True),)
        trails[actor] = after
        found["element"] = node.id
        found["leaves"] = [move.node.id for move in reversed(left)]
        found["enters"] = [self.entry(move) for move in moves]
        found["within"] = self.within(node)
        found["place"] = [move.node.id for move in after]
        found["also"] = [other.id for other in performers if other is not node]
        return found

    def unserved(
        self,
        what: dict,
        performers: list[Node],
        unfit: list[Node],
        trail: Trail | None,
        at: Node | None,
    ) -> str:
        """Why no way serves a step."""
        name = next(iter(what.values()))
        verb = {"event": "sends", "action": "runs"}.get(next(iter(what)), "holds")
        if performers:
            start = (
                "the place"
                if trail is not None
                else "a declared element that no line places or opens"
            )
            if at is None:
                return f"no way from {start} reaches an element that {verb} {name}"
            if self.way(trail, [at]) is None:
                return f"no way from {start} reaches {at.name}"
            return f"no way from {at.name} reaches an element that {verb} {name}"
        if unfit:
            return f"an element {verb} {name}, and none with the step's arguments"
        if verb == "holds":
            return (
                f"no slot of an element holds {name} itself; the plan reads no "
                "`let` and no expression of a slot"
            )
        return f"no element {verb} {name}"

    # Ways

    def way(
        self, trail: Trail | None, performers: list[Node]
    ) -> tuple[Trail, Trail, Node] | None:
        """The way to the performer that enters the fewest elements, then leaves the
        fewest, then comes first in the files' order: the elements left, last first,
        the moves, and the performer."""
        wanted = {node.id: node for node in performers}
        best: tuple[tuple[int, int, int], Trail, Trail, Node] | None = None
        origins: list[tuple[Trail, Node, Trail]]
        if trail is None:
            origins = [((), root, (_Move(root),)) for root in self.roots]
        else:
            origins = [
                (trail[len(trail) - j :], trail[len(trail) - 1 - j].node, ())
                for j in range(len(trail))
            ]
        for left, origin, first in origins:
            reached = self.reach(origin)
            for node_id, node in wanted.items():
                if node_id not in reached:
                    continue
                moves = first + reached[node_id]
                key = (len(moves), len(left), node_id)
                if best is None or key < best[0]:
                    best = (key, left, moves, node)
        if best is None:
            return None
        return best[1], best[2], best[3]

    def way_at(
        self, trail: Trail | None, performers: list[Node], at: Node
    ) -> tuple[Trail, Trail, Node] | None:
        """The way of a step of a block, as way gives it. The performer is the one that
        the fewest moves from the block's element at reach, by the lines of the
        elements or along the trail after at, then the first in the files' order. The
        way to it does not leave at, and enters no element that the trail holds up to
        where it first holds at."""
        held = [i for i, move in enumerate(trail or ()) if move.node is at]
        if held:
            assert trail is not None
            left: Trail = ()
            first: Trail = ()
            kept = trail[: held[0] + 1]
            rest = trail[held[0] + 1 :]
        else:
            to = self.way(trail, [at])
            if to is None:
                return None
            left, first, _ = to
            kept = (trail or ())[: len(trail or ()) - len(left)] + first
            rest = ()
        closed = frozenset(move.node.id for move in kept)
        # The trail after at, up to an element that the trail holds up to at: a
        # reaction that opened such an element took the actor out of at.
        cut = next(
            (k for k, move in enumerate(rest) if move.node.id in closed), len(rest)
        )
        inside = rest[:cut]
        along: dict[int, list[_Move]] = {}
        before = at
        for move in inside:
            along.setdefault(before.id, []).append(move)
            before = move.node
        near = self.reach(at, closed, along)
        within = [node for node in performers if node.id in near]
        if not within:
            return None
        node = min(within, key=lambda node: (len(near[node.id]), node.id))
        # The way starts at at, or at an element of the trail inside it, and leaves
        # the trail's elements after where it starts.
        origins = [(at, len(rest))] + [
            (move.node, len(rest) - 1 - k) for k, move in enumerate(inside)
        ]
        best: tuple[tuple[int, int], Trail, Trail] | None = None
        for origin, j in origins:
            found = self.reach(origin, closed)
            if node.id in found:
                key = (len(found[node.id]), j)
                if best is None or key < best[0]:
                    best = (key, rest[len(rest) - j :], found[node.id])
        assert best is not None
        return left + best[1], first + best[2], node

    def reach(
        self,
        start: Node,
        closed: frozenset[int] = frozenset(),
        along: dict[int, list[_Move]] | None = None,
    ) -> dict[int, Trail]:
        """The fewest moves from start to each element that it reaches without
        entering a closed one, the first in the order written where several are
        fewest. along gives an element the moves that a trail made from it, beside
        those of its lines."""
        found: dict[int, Trail] = {start.id: ()}
        queue = deque([start])
        while queue:
            at = queue.popleft()
            for move in [*self.moves(at), *(along or {}).get(at.id, ())]:
                if move.node.id in closed:
                    continue
                if move.node.id not in found:
                    found[move.node.id] = found[at.id] + (move,)
                    queue.append(move.node)
        return found

    def moves(self, node: Node) -> list[_Move]:
        """The elements that a person enters from node: each child, and each declared
        element that a slot places, opens, or references."""
        found = []
        for slot, values in node.slots.items():
            conditional = slot in node.conditional
            for value in values:
                if isinstance(value, Child):
                    child = self.nodes[value.id]
                    found.append(_Move(child, slot, False, child.when or conditional))
                elif isinstance(value, Placed):
                    target = self.nodes[self.declared[value.key]]
                    when = value.when or conditional or target.when
                    found.append(_Move(target, slot, not value.inside, when))
                elif isinstance(value, Ran) and value.target is not None:
                    target = self.nodes[self.declared[value.target]]
                    found.append(_Move(target, slot, True, conditional or target.when))
        return found

    def entry(self, move: _Move) -> dict:
        found: dict = {"element": move.node.id}
        if move.slot is not None:
            found["slot"] = move.slot
        if move.opened:
            found["opened"] = True
        if move.when:
            found["when"] = True
        return found

    def within(self, node: Node) -> list[int]:
        """The elements that node's lines write, and the declared elements that they
        place inside it, with theirs, in the order written."""
        found: list[int] = []
        seen = {node.id}

        def walk(at: Node) -> None:
            for values in at.slots.values():
                for value in values:
                    if isinstance(value, Child):
                        inner = self.nodes[value.id]
                    elif isinstance(value, Placed) and value.inside:
                        inner = self.nodes[self.declared[value.key]]
                    else:
                        continue
                    if inner.id in seen:
                        continue
                    seen.add(inner.id)
                    found.append(inner.id)
                    walk(inner)

        walk(node)
        return found

    def opens(self, node: Node) -> Node | None:
        """The declared element that the last `open` of an `on success` reaction of
        node opens, its own or a default one."""
        target = None
        for clause, _, _ in self.c.reactions_of(node):
            if clause.outcome != "success":
                continue
            for action in clause.actions:
                if isinstance(action, Ran) and action.target is not None:
                    target = self.nodes[self.declared[action.target]]
        return target

    # Performers

    def performers(
        self, path: str, step: m.JourneyStep, stated: StepCase | None
    ) -> tuple[dict, list[Node], list[Node]]:
        """What the step names, as the plan gives it, the elements that perform it,
        and those that do what it names with other arguments, in the files' order.
        stated holds the values of the step of a journey that runs."""
        if step.word == "does":
            call = step.call
            assert call is not None
            decl = self.c.lookup(call.name, path)
            assert decl is not None
            target = decl.obj
            params = [name for name, _ in target.params]  # type: ignore[attr-defined]
            given = dict(zip(params, call.args, strict=False)) | dict(call.kwargs)
            word = "event" if decl.kind == "event" else "action"
            what = {
                word: call.name,
                "arguments": {k: _argument(k, v, stated) for k, v in given.items()},
            }
            if id(target) in self.covered:
                what["planned"] = self.covered[id(target)].item
            fits = {
                node.id: self.does(node, target, word, given)
                for node in self.nodes.values()
            }
            found = [self.nodes[i] for i, fit in fits.items() if fit is True]
            unfit = [self.nodes[i] for i, fit in fits.items() if fit is False]
            return what, found, unfit
        assert step.name is not None
        decl = self.c.lookup(step.name, path)
        assert decl is not None
        word = "state" if decl.kind == "state" else "host"
        found = [node for node in self.nodes.values() if self.sees(node, decl)]
        return {word: step.name}, found, []

    def does(self, node: Node, target: object, word: str, given: dict) -> bool | None:
        """True when node does what a step names with the step's arguments, False
        when it does it with other arguments only, and None when it does not."""
        found: bool | None = None
        for values in node.slots.values():
            for value in values:
                if word == "event" and isinstance(value, Sent):
                    calls = (
                        ((value.word, value.values),)
                        if isinstance(value.word, m.Call)
                        else value.branches
                    )
                    for call, written in calls:
                        if self.is_(call.name, node, target):
                            if self.fits(node, call, written, target, given):
                                return True
                            found = False
                elif word == "action" and isinstance(value, Ran):
                    if self.is_(value.name, node, target):
                        if self.ran_fits(node, value, target, given):
                            return True
                        found = False
        return found

    def is_(self, name: str, node: Node, target: object) -> bool:
        decl = self.c.lookup(name, node.file)
        return decl is not None and decl.obj is target

    def ran_fits(self, node: Node, ran: Ran, target: object, given: dict) -> bool:
        if ran.call is not None:
            return self.fits(node, ran.call, ran.values, target, given)
        if ran.value is None:
            return True
        params = [name for name, _ in target.params]  # type: ignore[attr-defined]
        return self.fits_written(
            node, dict(zip(params[:1], (ran.value,))), target, given
        )

    def fits(
        self,
        node: Node,
        call: m.Call,
        values: tuple[Value, ...],
        target: object,
        given: dict,
    ) -> bool:
        params = [name for name, _ in target.params]  # type: ignore[attr-defined]
        names = [*params[: len(call.args)], *(name for name, _ in call.kwargs)]
        return self.fits_written(
            node, dict(zip(names, values, strict=True)), target, given
        )

    def fits_written(
        self, node: Node, written: dict[str, Value], target: object, given: dict
    ) -> bool:
        # An argument that is no literal fits every element: the plan computes no
        # value.
        for name, value in given.items():
            fits = name not in written or not literal(value)
            if not fits and not self.fit(node, written[name], value):
                return False
        return True

    def fit(self, node: Node, value: Value, literal: m.Expr) -> bool:
        """Whether what an element writes can be the literal of a step: a literal that
        equals it, or any other value, except a name of a type that cannot be
        absent for `absent`."""
        if isinstance(literal, m.Absent):
            if isinstance(value, Literal):
                return False
            if isinstance(value, Name) and len(value.names) == 1:
                t = self.parameter(node, value.names[0])
                return t is None or t.optional
            return True
        if isinstance(value, Absent):
            return False
        if isinstance(value, Literal):
            return _equal(value, literal)
        return True

    def parameter(self, node: Node, name: str) -> m.TypeRef | None:
        """The type of a parameter of the declared element that a name on a line of
        node reads, or None for a name of another kind."""
        at = node
        while True:
            if name in at.lets or any(
                s.exposed and s.name == name for s in at.element.slots
            ):
                return None
            if at.parent is None:
                break
            at = self.nodes[at.parent]
        return dict(at.params).get(name)

    def sees(self, node: Node, decl: application.Decl) -> bool:
        def reads(value: Value) -> bool:
            if isinstance(value, StateRef):
                return (
                    decl.kind == "state"
                    and value.name == decl.obj.name  # type: ignore[attr-defined]
                    and os.path.realpath(value.file) == os.path.realpath(decl.file)
                )
            if isinstance(value, HostRef):
                return value.host is decl.obj
            if isinstance(value, Inserted):
                return any(reads(inner) for inner in value.values)
            return False

        return any(reads(value) for values in node.slots.values() for value in values)


def _argument(name: str, e: m.Expr, stated: StepCase | None) -> object:
    """An argument of a step as the plan gives it. A literal and any other written
    value are given as a snapshot gives a value, and a read of the response of a step
    before by the name of that step and the field."""
    if stated is None or literal(e):
        return _value(e)
    held = stated.args.get(name)
    if isinstance(held, Ref):
        return {"response": held.step, "field": held.field}
    return held


def _value(e: m.Expr) -> object:
    """A literal of a step as the plan gives it: as a snapshot gives a value."""
    if isinstance(e, m.Absent):
        return None
    if isinstance(e, m.Neg):
        inner = _value(e.expr)
        return f"-{inner}" if isinstance(inner, str) else -inner  # type: ignore[operator]
    if isinstance(e, m.Dec):
        return e.text
    return e.value  # type: ignore[union-attr]


def _equal(value: Literal, literal: m.Expr) -> bool:
    if isinstance(literal, m.Bool) or isinstance(value.value, bool):
        return isinstance(literal, m.Bool) and value.value is literal.value
    if isinstance(literal, m.Str):
        return (
            isinstance(value.value, str)
            and not value.decimal
            and value.value == literal.value
        )
    number = _value(literal)
    try:
        return Decimal(str(value.value)) == Decimal(str(number))
    except ArithmeticError:
        return False
