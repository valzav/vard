"""A struct that a host function gives (docs/language-reference.md §4.13): `vard decide`
decides an event that reads it, from a row that holds the function's arguments and then
the struct as a table of its fields.

tests/fixtures/terms holds an example of a policy, `vote_state.vard`, beside the kinds
that it writes its elements with, `calls.vard`. tests/scenarios/host_struct.vard holds an
event for each read, and host_struct.md its scenarios, whose mutation run deletes each
rule."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_model_scenarios import Case

from vard import application, asked, decide, findings, host, scenarios
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema

TERMS = Path(__file__).parent / "fixtures/terms"
CALLS = (TERMS / "calls.vard").read_text(encoding="utf-8")
VOTE = (TERMS / "vote_state.vard").read_text(encoding="utf-8")
PROBE = Path(__file__).parent / "scenarios"

# The words of the example that a snapshot names, and the same words of the copy that
# `renamed` writes.
WORDS = {
    name: name for name in ("vote_state", "status", "voters", "in_favor", "late_round")
}
OTHER_WORDS = {
    "vote_state": "poll",
    "status": "phase",
    "voters": "cast_by",
    "in_favor": "agreed",
    "late_round": "late",
}
RENAMES = (
    ("PipelineStatus", "Phase", 3),
    ("VoteState", "Poll", 2),
    ("vote_state(", "poll(", 3),
    ("    status: Phase\n", "    phase: Phase\n", 1),
    ("state.status", "state.phase", 1),
    ("    voters: set[text]\n", "    cast_by: set[text]\n", 1),
    ("state.voters", "state.cast_by", 2),
    ("    in_favor: set[text]\n", "    agreed: set[text]\n", 1),
    ("state.in_favor", "state.agreed", 1),
    ("    late_round: bool\n", "    late: bool\n", 1),
    ("state.late_round", "state.late", 1),
)


def renamed(text: str) -> str:
    """The example with its host function, its struct, the struct's fields, and its enum
    under other names."""
    for old, new, times in RENAMES:
        assert text.count(old) == times, (old, text.count(old))
        text = text.replace(old, new)
    return text


def state(
    status: str = "review",
    voters: tuple[str, ...] = (),
    in_favor: tuple[str, ...] = (),
    late_round: bool = False,
) -> dict:
    """The state of the vote on a startup, as the example's struct holds it."""
    return {
        "status": status,
        "voters": list(voters),
        "in_favor": list(in_favor),
        "late_round": late_round,
    }


FOUR = ("ann", "bob", "cid", "dee")
THREE = ("ann", "bob", "cid")
NO_ROW = object()
# The attempts on the startup 7: the event, the requester, the struct of the row, None
# for a row without a value, or NO_ROW; and the decision with its code.
ATTEMPTS = (
    ("vote_for_startup", "ann", state(), ("admitted", None)),
    ("vote_for_startup", "zoe", state(), ("refused", "not_a_voter")),
    (
        "vote_for_startup",
        "ann",
        state("watch_later"),
        ("refused", "no_vote_at_status"),
    ),
    (
        "vote_for_startup",
        "ann",
        state(voters=("ann",), in_favor=("ann",)),
        ("refused", "already_voted"),
    ),
    ("vote_for_startup", "ann", None, ("refused", "startup_missing")),
    ("vote_for_startup", "ann", NO_ROW, ("error", None)),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=FOUR, in_favor=THREE),
        ("admitted", None),
    ),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=THREE, in_favor=THREE),
        ("refused", "no_quorum"),
    ),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=FOUR, in_favor=("ann", "bob")),
        ("refused", "no_majority"),
    ),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=FOUR, in_favor=THREE, late_round=True),
        ("refused", "late_round_voter_absent"),
    ),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=("ann", "bob", "cid", "eve"), in_favor=THREE, late_round=True),
        ("admitted", None),
    ),
    (
        "move_startup_to_deal",
        "ann",
        state(voters=("ann", "bob", "cid", "zoe"), in_favor=THREE),
        ("refused", "no_quorum"),
    ),
)


def on_attempt(model: Path, event: str, requester: str, rows: list, words=WORDS):
    """The decision of an attempt on the startup 7, from the rows of the host
    function, whose struct holds the example's fields under `words`."""
    args: dict = {"agent": "gateway", "requester": requester, "startup": 7}
    if event == "vote_for_startup":
        args["in_favor"] = True
    table = [
        [key, {words.get(name, name): held for name, held in value.items()}]
        if isinstance(value, dict)
        else [key, value]
        for key, value in rows
    ]
    snapshot = {
        "state": {},
        "host": {words["vote_state"]: table},
        "attempt": {"actor": "agent", "event": event, "args": args},
    }
    return decide.decide(str(model), json.dumps(snapshot))


def outcomes(model: Path, words=WORDS) -> list[tuple[str, str | None]]:
    found = []
    for event, requester, held, _ in ATTEMPTS:
        rows = [] if held is NO_ROW else [[7, held]]
        decision = on_attempt(model, event, requester, rows, words)
        found.append((decision.decision, decision.code))
    return found


class Example(unittest.TestCase):
    def test_the_example_checks_and_both_events_lower(self):
        model = application.load(str(TERMS / "vote_state.vard"))
        found, checker = application.analyze(model)
        self.assertEqual([str(d) for d in found], [])
        self.assertEqual(findings.check(checker).diagnostics, [])
        schema = Schema(model)
        for event in ("vote_for_startup", "move_startup_to_deal"):
            for transition in (False, True):
                with self.subTest(event=event, transition=transition):
                    program = asked.event(Prepared(schema), event, transition)
                    self.assertEqual(list(program.hosts), ["vote_state"])

    def test_the_twelve_attempts_are_decided(self):
        expected = [decision for *_, decision in ATTEMPTS]
        self.assertEqual(outcomes(TERMS / "vote_state.vard"), expected)

    def test_a_refusal_names_the_line_that_reports_it(self):
        found = on_attempt(
            TERMS / "vote_state.vard", "vote_for_startup", "ann", [[7, None]]
        )
        line = VOTE.splitlines().index("        exists state  else startup_missing") + 1
        self.assertEqual(found.sites, [f"{TERMS / 'vote_state.vard'}:{line}"])

    def test_a_copy_under_other_names_decides_the_same(self):
        # Vard's source holds no name of the example: the copy shares none of the names
        # that a snapshot gives, and `vard decide` decides it as it decides the example.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "calls.vard").write_text(CALLS, encoding="utf-8")
            Path(tmp, "poll.vard").write_text(renamed(VOTE), encoding="utf-8")
            found = outcomes(Path(tmp, "poll.vard"), OTHER_WORDS)
        self.assertEqual(found, [decision for *_, decision in ATTEMPTS])

    def test_a_host_reads_that_both_events_lower(self):
        events = host.read(str(TERMS / "vote_state.vard")).events
        self.assertEqual(
            [(event.name, event.stopped) for event in events],
            [("vote_for_startup", None), ("move_startup_to_deal", None)],
        )


class Snapshots(unittest.TestCase):
    """A row that the snapshot refuses is an error, never a struct that a rule reads."""

    def error(self, rows: list) -> str | None:
        found = on_attempt(TERMS / "vote_state.vard", "vote_for_startup", "ann", rows)
        self.assertEqual(found.decision, "error")
        return found.error

    def changed(self, **fields: object) -> list:
        return [[7, state() | fields]]

    def test_a_value_of_the_wrong_type(self):
        self.assertEqual(
            self.error(self.changed(late_round="no")),
            "host.vote_state[0].late_round must be a boolean",
        )

    def test_a_value_that_is_no_value_of_the_enum(self):
        self.assertEqual(
            self.error(self.changed(status="open")),
            "host.vote_state[0].status: 'open' is not a value of PipelineStatus",
        )

    def test_a_required_field_that_is_missing(self):
        held = state()
        del held["voters"]
        self.assertEqual(
            self.error([[7, held]]), "host.vote_state[0].voters is required"
        )

    def test_a_field_that_the_struct_does_not_have(self):
        self.assertEqual(
            self.error(self.changed(extra=1)), "host.vote_state[0] has no field extra"
        )

    def test_a_set_that_is_no_list(self):
        self.assertEqual(
            self.error(self.changed(voters="ann")),
            "host.vote_state[0].voters must be a list",
        )

    def test_an_item_of_the_wrong_type(self):
        self.assertEqual(
            self.error(self.changed(voters=["ann", 7])),
            "host.vote_state[0].voters[1] must be a string",
        )

    def test_a_value_that_is_no_table(self):
        self.assertEqual(
            self.error([[7, 7]]),
            "host.vote_state[0]: the value must be a table of the fields of VoteState",
        )

    def test_a_second_row_of_the_same_arguments(self):
        self.assertEqual(
            self.error([[7, state()], [7, None]]),
            "host.vote_state[1] repeats the arguments of host.vote_state[0]",
        )


HEADER = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

enum Stage:
    draft
    final

entity Item:
    id: int identity
    tags: set[text]

state items: set[Item]

struct Inner:
    n: int

"""
CONTRACT = """
contract probe
    actors: user
    default deny: denied
    events: test

"""


def compiled(tmp: str, declared: str, body: str, transition: bool = False):
    """The program of the event `test`, whose requirements are `body`."""
    lines = "".join(f"        {line}\n" for line in body.splitlines())
    event = (
        f"event test(id: int, who: text, given: Held) by user:\n    requires:\n{lines}"
    )
    path = Path(tmp, "probe.vard")
    path.write_text(HEADER + declared + CONTRACT + event, encoding="utf-8")
    schema = Schema(application.load(str(path)))
    return asked.event(Prepared(schema), "test", transition)


HELD = """\
struct Held:
    open: bool
    tags: set[text]

describe Source:
    host held(id: int): Held
    host maybe(id: int): Held?
    host whole(id: int): set[text]
"""


class OtherSources(unittest.TestCase):
    """The reads of a set field of a struct that a host function gives, of a struct argument, and of a stored record, and of a set that a host function gives whole."""

    def stops(self, body: str) -> str:
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaises(CompileError) as raised,
        ):
            compiled(tmp, HELD, body)
        return raised.exception.message

    def lowers(self, body: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            compiled(tmp, HELD, body)

    def test_the_struct_that_a_host_function_gives(self):
        self.lowers("count(held(id).tags) >= 1  else bad")
        self.lowers("count({t in held(id).tags where t != who}) >= 1  else bad")

    def test_a_struct_argument(self):
        self.lowers("who in given.tags  else bad")
        self.lowers("count(given.tags) >= 1  else bad")
        self.lowers("count({t in given.tags where t != who}) >= 1  else bad")

    def test_a_stored_field(self):
        guard_line = "exists before.items[id]  else bad\n"
        self.lowers(guard_line + "who in before.items[id].tags  else bad")
        self.lowers(guard_line + "count(before.items[id].tags) >= 1  else bad")
        filtered = "count({t in before.items[id].tags where t != who}) >= 1  else bad"
        self.lowers(guard_line + filtered)

    def test_a_set_that_a_host_function_gives_whole(self):
        for body in ("who in whole(id)  else bad", "count(whole(id)) >= 1  else bad"):
            self.lowers(body)


class Stops(unittest.TestCase):
    """What stops the lowering of an event that reads a struct from a host function,
    at the line of the read."""

    def stops(self, fields: str, rules: str = "") -> str:
        declared = (
            f"struct Held:\n    open: bool\n{fields}{rules}\n"
            "describe Source:\n    host held(id: int): Held\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CompileError) as raised:
                compiled(tmp, declared, "held(id).open  else bad")
            text = Path(tmp, "probe.vard").read_text(encoding="utf-8")
        read = text.splitlines().index("        held(id).open  else bad") + 1
        self.assertEqual(raised.exception.line, read)
        return raised.exception.message

    def test_a_field_of_a_list_or_a_set_of_records(self):
        for field, kind in (
            ("items: set[Item]", "a set of records"),
            ("items: list[Item]", "a list of records"),
        ):
            with self.subTest(field=field):
                name = field.split(":")[0]
                self.assertEqual(
                    self.stops(f"    {field}\n"),
                    f"event test: held gives Held, whose field {name} is {kind}, "
                    "which does not lower yet",
                )


STRUCTURES = """\
describe Probe

codes:
    denied  blocked
    wrong   blocked

contract probe
    actors: user
    default deny: denied
    events: go

struct Point:
    x: int

struct Box:
    group dims:
        point: Point
        h: int

struct Outer:
    size: Box.dims
    tag: int

describe Store:
    host box: Box
    host outer: Outer

event go() by user:
    requires:
        @LINE@  else wrong
"""


class Structures(unittest.TestCase):
    """A field group that a host value's struct declares, or that a field of it holds, is read through a view and through `with` as its fields are."""

    def decide(self, line: str, point: int) -> tuple[str, str | None]:
        snapshot = {
            "state": {},
            "host": {
                "box": {"point": {"x": point}, "h": 3},
                "outer": {"size": {"point": {"x": point}, "h": 3}, "tag": 2},
            },
            "attempt": {"actor": "user", "event": "go"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(STRUCTURES.replace("@LINE@", line), encoding="utf-8")
            found = decide.decide(str(path), json.dumps(snapshot))
        self.assertIsNone(found.error)
        return found.decision, found.code

    def test_a_struct_in_a_field_group(self):
        for line in (
            "box.dims.point.x == 1",
            "(box with (h: 4)).dims.point.x == 1",
            "(outer with (tag: 1)).size.point.x == 1",
        ):
            with self.subTest(line):
                self.assertEqual(self.decide(line, 1), ("admitted", None))
                self.assertEqual(self.decide(line, 2), ("refused", "wrong"))


class Patch(unittest.TestCase):
    def test_a_host_value_that_gives_a_patch_stops_the_event(self):
        declared = (
            "struct Held:\n    open: bool\n    n: int\n\n"
            "input HeldPatch: partial Held[open, n]\n\n"
            "describe Source:\n    host held(id: int): HeldPatch\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CompileError) as raised:
                compiled(
                    tmp, declared, "exists held(id).open and held(id).open  else bad"
                )
            lines = Path(tmp, "probe.vard").read_text(encoding="utf-8").splitlines()
        # The relations of the value stop at its declaration.
        self.assertEqual(
            lines[raised.exception.line - 1], "    host held(id: int): HeldPatch"
        )
        self.assertEqual(raised.exception.message, "a input value does not lower yet")


class Defaults(unittest.TestCase):
    """A reader of a snapshot fills a field that a host value leaves out with its default, so the event stops at the field whose default it cannot fill."""

    def stops(self, declared: str) -> tuple[CompileError, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CompileError) as raised:
                compiled(tmp, declared, "held(id).open  else bad")
            text = Path(tmp, "probe.vard").read_text(encoding="utf-8")
        return raised.exception, text.splitlines()

    def test_the_default_of_a_field_that_holds_a_structure(self):
        declared = (
            "struct Point:\n    x: int\n\n"
            "struct Held:\n    open: bool\n    at: Point = Point(x: 1)\n\n"
            "describe Source:\n    host held(id: int): Held\n"
        )
        error, lines = self.stops(declared)
        self.assertEqual(lines[error.line - 1], "    at: Point = Point(x: 1)")
        self.assertEqual(
            error.message,
            "the default of at, a field of a host value that holds a structure, does not lower yet",
        )

    def test_a_default_of_an_item_that_is_not_a_literal_value(self):
        declared = (
            "struct Point:\n    x: int = 1 + 2\n\n"
            "struct Held:\n    open: bool\n    path: list[Point]\n\n"
            "describe Source:\n    host held(id: int): Held\n"
        )
        error, lines = self.stops(declared)
        self.assertEqual(lines[error.line - 1], "    x: int = 1 + 2")
        self.assertEqual(
            error.message,
            "a field of a host value that holds Point, whose field x has a default that is not a literal value, does not lower yet",
        )


class Parameters(unittest.TestCase):
    """What stops an event that reads a host function whose parameter holds a record, a patch, or a default that is not a literal value, at the declaration of the function."""

    def stops(self, declared: str, call: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(CompileError) as raised:
                compiled(tmp, declared, f"{call}  else bad")
            text = Path(tmp, "probe.vard").read_text(encoding="utf-8").splitlines()
        host = next(i for i, line in enumerate(text, 1) if "host near(" in line)
        return raised.exception.line - host, raised.exception.message

    def test_a_parameter_that_holds_a_record_or_a_patch(self):
        for param, call, message in (
            (
                "xs: set[Item]",
                "near(before.items)",
                "a set of records as a parameter of a host value does not lower yet",
            ),
            (
                "r: Ref",
                "near(Ref())",
                "a parameter of a host value that holds Ref, whose field item refers to a record, does not lower yet",
            ),
            (
                "p: Later",
                "near(Later())",
                "a parameter of a host value that holds Later, whose field n has a default that is not a literal value, does not lower yet",
            ),
            (
                "p: Patch",
                "near(Patch(open: true))",
                "a parameter of a host value that holds a patch does not lower yet",
            ),
        ):
            with self.subTest(param=param):
                declared = (
                    "struct Held:\n    open: bool\n\n"
                    "struct Ref:\n    item: Item?\n\n"
                    "struct Later:\n    n: int = 1 + 1\n\n"
                    "input Patch: partial Held[open]\n\n"
                    f"describe Source:\n    host near({param}): bool\n"
                )
                at, said = self.stops(declared, call)
                self.assertEqual(said, message)
                self.assertLessEqual(at, 0)


class Missing(unittest.TestCase):
    """The count of a set field of a struct that the host does not have is missing, as
    the field is (§5.3): it is not the count of no items."""

    def decide(self, body: str, value: dict | None) -> tuple[str, str | None]:
        held = {"open": True, "tags": ["a"]}
        snapshot = {
            "state": {"items": {}},
            "host": {"maybe": [[7, value]]},
            "attempt": {
                "actor": "user",
                "event": "test",
                "args": {"id": 7, "who": "ann", "given": held},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            compiled(tmp, HELD, body)
            found = decide.decide(str(Path(tmp, "probe.vard")), json.dumps(snapshot))
        return found.decision, found.code

    def test_the_count_of_a_set_field(self):
        # The checker asks for a guard around a filter of such a field, so only the
        # count of the field itself reaches the lowering without one.
        held = {"open": True, "tags": ["a"]}
        missing = "missing count(maybe(id).tags)  else bad"
        self.assertEqual(self.decide(missing, None), ("admitted", None))
        self.assertEqual(self.decide(missing, held), ("refused", "bad"))
        other = "(count(maybe(id).tags) ?? 5) == 5  else bad"
        self.assertEqual(self.decide(other, None), ("admitted", None))
        self.assertEqual(self.decide(other, held), ("refused", "bad"))


class Reference(unittest.TestCase):
    def decide(self, who: str) -> tuple[str, str | None]:
        declared = (
            "struct Held:\n    open: bool\n    item: Item\n\n"
            "describe Source:\n    host held(id: int): Held\n"
        )
        held = {"open": True, "item": 1}
        snapshot = {
            "state": {"items": {"1": {"tags": ["ann"]}}},
            "host": {"held": [[7, held]]},
            "attempt": {
                "actor": "user",
                "event": "test",
                "args": {"id": 7, "who": who, "given": held},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            compiled(tmp, declared, "who in held(id).item.tags  else bad")
            found = decide.decide(str(Path(tmp, "probe.vard")), json.dumps(snapshot))
        return found.decision, found.code

    def test_a_field_that_refers_to_a_record_reads_the_record(self):
        self.assertEqual(self.decide("ann"), ("admitted", None))
        self.assertEqual(self.decide("bob"), ("refused", "bad"))


class Probe(unittest.TestCase):
    def test_scenarios(self):
        suite = scenarios.suite(
            str(PROBE / "host_struct.vard"), str(PROBE / "host_struct.md")
        )
        for result in scenarios.run(suite):
            with self.subTest(result.name):
                self.assertTrue(result.ok, result.problems)

    def test_absent_takes_the_rows_of_a_host_function(self):
        bases, _ = scenarios.load(str(PROBE / "host_struct.md"))
        for absent in ({"state.report": [[7]]}, {"host.report": [7]}):
            scenario = {"name": "x", "base": "reports", "expect": "admitted"}
            with self.subTest(absent=absent):
                with self.assertRaises(scenarios.ScenarioError) as raised:
                    scenarios.build_model(bases, scenario | {"absent": absent})
                self.assertIn("absent takes", str(raised.exception))


SCENARIO = """\
describe Reports

codes:
    denied     blocked
    no_report  blocked
    untagged   blocked

contract reports
    actors: user
    default deny: denied
    events: file

struct Report:
    open: bool
    tags: set[text]

describe Source:
    host report(id: int): Report?
    host newest: Report?

event file(id: int) by user:
    let r = report(id)
    requires:
        exists r  else no_report
        "a" in r.tags  else untagged
        missing newest  else no_report

scenario "A scenario states a row with the struct's constructor":
    given report(7) == Report(open: true, tags: {"a", "b"})
    given newest == absent
    when file(id: 7) by user
    then admitted
    refused no_report if report(7) == absent
    refused untagged if report(7) == Report(open: true, tags: {})
    refused no_report if newest == Report(open: false, tags: {})
"""


ARGUMENTS = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    nope    blocked

contract probe
    actors: user
    default deny: denied
    events: go, go2

struct Point:
    x: int
    y: int = 0
    tags: set[text] = {}

describe Source:
    host near(p: Point): bool
    host total(xs: list[int]): int
    host known(ts: set[text]): bool

event go(p: Point, xs: list[int]) by user:
    requires:
        near(p)  else bad
        total(xs) == 3  else nope

event go2(ts: set[text]) by user:
    requires:
        known(ts) and near(Point(x: 1))  else bad

scenario "Structures and lists as arguments":
    given near(Point(x: 1)) == true
    given near(Point(x: 2, tags: {"b", "a"})) == false
    given total([1, 2]) == 3
    given known({"a", "b"}) == true
    when go(p: Point(x: 1), xs: [1, 2]) by user
    then admitted
    refused bad if p == Point(x: 2, tags: {"a", "b"})
    refused bad if p == Point(x: 2, y: 0, tags: {"b", "a"})

scenario "A set argument":
    given known({"b", "a"}) == true
    given near(Point(x: 1, y: 0)) == true
    when go2(ts: {"a", "b"}) by user
    then admitted
"""

COMPUTED = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    nope    blocked

contract probe
    actors: user
    default deny: denied
    events: go

entity Item:
    id: int identity
    n: int

state items: set[Item]

describe Source:
    host found(k: int): set[Item]

event go(ks: list[int], k: int?) by user:
    requires:
        all x in ks:
            count(found(x)) == 1
        else bad
        count(found(k ?? 9)) == 0  else nope
        all i in found(2):
            i.n == 6
        else bad
        sum(i.n for i in found((k ?? 0) + 1)) == 5  else nope
scenario "An argument that the event computes":
    given found(1) == {Item(id: 1, n: 5)}
    given found(2) == {Item(id: 2, n: 6)}
    given found(9) == {}
    when go(ks: [1, 2], k: absent) by user
    then admitted
    refused bad if found(2) == {}
    refused nope if k == 1
    refused nope if found(1) == {Item(id: 1, n: 4)}
"""


class Scenario(Case):
    def test_a_row_with_a_struct_and_a_row_without_a_value(self):
        code, out = self.scenarios({"reports.vard": SCENARIO}, "reports.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 lines pass", out)

    def test_an_input_with_its_constructor(self):
        source = """\
describe Boxes

codes:
    denied  blocked
    small   blocked

contract boxes
    actors: user
    default deny: denied
    events: check, place

struct Box:
    n: int
    group size:
        w: int
        h: int

input BoxFields: Box[n, size]

describe Source:
    host box(id: int): BoxFields

event check(id: int) by user:
    requires:
        box(id).size.w > 1  else small

event place(b: BoxFields) by user:
    requires:
        b.w > 1  else small

scenario "The host gives the fields of a box, and its field group one by one":
    given box(1) == BoxFields(n: 1, w: 2, h: 3)
    when check(id: 1) by user
    then admitted
    refused small if box(1) == BoxFields(n: 1, size: Box.size(w: 1, h: 3))

scenario "An argument gives the field group with its constructor":
    when place(b: BoxFields(n: 1, size: Box.size(w: 2, h: 3))) by user
    then admitted
    refused small if b == BoxFields(n: 1, w: 1, h: 3)
"""
        code, out = self.scenarios({"boxes.vard": source}, "boxes.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 lines pass", out)
        both = source.replace(
            "size: Box.size(w: 2, h: 3)", "w: 2, size: Box.size(w: 2, h: 3)"
        )
        code, out = self.scenarios({"boxes.vard": both}, "boxes.vard")
        self.assertNotEqual(code, 0, out)

    def test_a_group_of_an_input_gives_each_of_its_fields(self):
        """`absent` for the group gives `absent` to each field, a field that the group's value leaves out is `absent`, and a positional patch gives the fields of its group before a projection or a named field reads them (§4.9, §5.2)."""
        source = """\
describe Probe

codes:
    denied  blocked
    wrong   blocked

contract test
    actors: user
    default deny: denied
    events: whole, cleared, projected, overridden

struct Box:
    group size:
        w: int = 2
        h: int?

input BoxFields: Box[size]
input BoxPatch: partial Box[size]
input WidthPatch: BoxPatch[w]

event whole(b: BoxFields) by user:
    requires:
        (b.w ?? 0) == 2 and missing b.h  else wrong

event cleared(p: BoxPatch) by user:
    requires:
        p == BoxPatch(w: 3, h: absent)  else wrong

event projected(p: WidthPatch) by user:
    requires:
        p == WidthPatch(w: 3)  else wrong

event overridden(p: BoxPatch) by user:
    requires:
        p == BoxPatch(w: 4, h: 5)  else wrong

scenario "An absent group":
    when whole(b: BoxFields(size: absent)) by user
    then admitted

scenario "A field that the group's value leaves out":
    when cleared(p: BoxPatch(size: Box.size(w: 3))) by user
    then admitted

scenario "A projection of a patch that gives a group":
    when projected(p: WidthPatch(BoxPatch(size: Box.size(w: 3, h: 5)))) by user
    then admitted

scenario "A named field after a patch that gives a group":
    when overridden(p: BoxPatch(BoxPatch(size: Box.size(w: 3, h: 5)), w: 4)) by user
    then admitted
"""
        code, out = self.scenarios({"probe.vard": source}, "probe.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("4 of 4 scenarios pass", out)

    def test_a_field_group_with_its_constructor(self):
        source = """\
describe Sizes

codes:
    denied  blocked
    small   blocked

contract sizes
    actors: user
    default deny: denied
    events: check

struct Inner:
    group dims:
        w: int
        h: int

struct Outer:
    size: Inner.dims

describe Source:
    host item: Outer

event check() by user:
    requires:
        item.size.w > 0  else small

scenario "The host gives the dimensions with the field group's constructor":
    given item == Outer(size: Inner.dims(w: 2, h: 3))
    when check() by user
    then admitted
    refused small if item == Outer(size: Inner.dims(w: 0, h: 3))
"""
        code, out = self.scenarios({"sizes.vard": source}, "sizes.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 lines pass", out)
        lacking = source.replace("Inner.dims(w: 2, h: 3)", "Inner.dims(w: 2)")
        code, out = self.scenarios({"sizes.vard": lacking}, "sizes.vard")
        self.assertIn("this Inner.dims lacks h", out)

    def test_structures_lists_and_sets_as_arguments(self):
        # A set in another order and a struct that gives a field its default are the argument of the row (§4.13).
        code, out = self.scenarios({"probe.vard": ARGUMENTS}, "probe.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 2 scenarios pass; 4 of 4 lines pass", out)

    def test_an_argument_of_a_function_of_records_that_the_event_computes(self):
        # The variable of a quantifier and a sum over an optional parameter give the arguments of each call.
        code, out = self.scenarios({"probe.vard": COMPUTED}, "probe.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 4 of 4 lines pass", out)


if __name__ == "__main__":
    unittest.main()
