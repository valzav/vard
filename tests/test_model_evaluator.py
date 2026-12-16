"""The cases of the evaluator of a model: what it decides of an attempt, of the state after an event, and of a loaded state, and which events the pass refuses.

Each probe of tests/scenarios is a model of the constructs that no other model of the repository runs. A case gives a snapshot and states the answer: the codes and the lines of an attempt, the lines that a state after the event breaks and the effects, or the outcome of a loaded state. The cases of a probe reach every line of it that reports.
"""

from __future__ import annotations

import copy
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from typing import Any

from vard import app_evaluator, app_snapshot, application, asked
from vard import app_tree as t
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema, Sort
from vard.step import Steps
from vard.unicode import RANGES

ROOT = Path(__file__).resolve().parent.parent
LOADED = "the loaded state"  # what a refusal of the check of a loaded state names


def event_of(schema: Schema, event: str, transition: bool = False) -> asked.Asked:
    """What a command asks an event; the pass refuses an event that Vard cannot run with a CompileError."""
    return asked.event(Prepared(schema), event, transition)


def state_of(schema: Schema) -> asked.Asked:
    return asked.state(Prepared(schema))


def step_of(schema: Schema, event: str) -> asked.Stepped:
    return asked.step(Prepared(schema), event)


def admission_of(schema: Schema, event: str) -> t.Admission:
    return Prepared(schema).admission(*schema.event(event))


# The model of the constructs that no other model of the repository runs, a snapshot of it, and the cases: an event, its arguments, what the case changes in the snapshot, and what the attempt reports, each as its code and the line of the model.
PROBE = ROOT / "tests/scenarios/model_engines.vard"
DROP = object()
BASE = {
    "state": {
        "items": {"1": {"n": 2, "low": 3}, "2": {"n": 0, "low": -1, "high": 4}},
        "others": {"1": {"n": 2, "low": 3}, "2": {"n": 5, "low": -1, "high": 4}},
        "tags": {"1": {"name": "x"}, "2": {"name": "y", "weight": 3}},
        "links": {"1": {"tag": 1}, "2": {"tag": 2}, "3": {"tag": 9}},
        "decis": {"1": {"n": 1}, "2.5": {"n": 2, "rate": "3"}},
    },
    "host": {
        "ceiling": 6,
        "plus": [[2, 3], [1, 1]],
        "chosen": 1,
        "tags_of": [["ada", {"1": {"name": "x"}}]],
    },
}
# The arguments of `reports` that break nothing.
REST = {"one": {"top": 1}, "two": {"top": 2}, "xs": [2, 3]}
# The arguments of `gone` that break nothing.
GONE = {"id": 1, "d": 2, "m": "2.5", "flag": True, "p": {"n": 5}}
# The arguments of `either` that break nothing.
EITHER = {"d": 2, "flag": True, "whole": {"n": 1, "k": "1"}}
CASES: list[tuple[str, dict, dict, list[str]]] = [
    ("builds", {"a": 2}, {}, []),
    ("builds", {"a": 2}, {"attempt.actor": DROP}, ["denied 15"]),
    ("builds", {"a": 2, "b": 1}, {}, ["bad 62"]),
    ("builds", {"a": 2, "b": 9}, {}, ["odd 66"]),
    ("builds", {"a": 1}, {}, ["worse 63", "worse 64"]),
    ("builds", {"a": 2}, {"host.ceiling": 0}, ["bad 61", "bad 62"]),
    ("builds", {"a": 7}, {}, ["evaluation 64"]),
    (
        "patches",
        {"fields": {"k": 3, "note": "y"}, "patch": {"k": 3, "note": "y"}},
        {},
        [],
    ),
    ("patches", {"fields": {"k": 3, "note": "y"}, "patch": {}}, {}, ["bad 71"]),
    (
        "patches",
        {"fields": {"k": 3}, "patch": {"k": 5, "absent": ["note"]}},
        {},
        ["odd 74"],
    ),
    ("patches", {"fields": {"note": "x"}, "patch": {"note": "x"}}, {}, ["bad 71"]),
    (
        "patches",
        {"fields": {"k": 0, "note": "x"}, "patch": {"absent": ["k"]}},
        {},
        ["bad 70", "bad 71"],
    ),
    ("groups", {"id": 1, "low": 3}, {}, []),
    ("groups", {"id": 1}, {}, ["odd 84"]),
    ("groups", {"id": 2, "low": -1}, {}, ["bad 81"]),
    ("groups", {"id": 2, "low": 7}, {}, ["bad 81"]),
    ("groups", {"id": 3, "low": 3}, {}, ["bad 80"]),
    ("misses", {}, {}, []),
    ("misses", {"id": 1, "n": -5, "d": "-1.25", "t": "ab"}, {}, ["bad 88"]),
    ("misses", {"id": 2, "n": 4, "d": "0.04", "t": "b"}, {}, ["bad 89"]),
    ("misses", {"id": 3, "n": 2, "t": "zz"}, {}, ["bad 89"]),
    ("apart", {"id": 1}, {}, []),
    ("apart", {"id": 2}, {}, ["bad 100"]),
    ("apart", {"id": 1}, {"host.chosen": None}, ["odd 103"]),
    ("apart", {"id": 2}, {"host.chosen": 1}, ["bad 100"]),
    ("apart", {"id": 3}, {}, ["bad 102", "bad 98", "bad 99"]),
    ("held", {"id": 1}, {}, []),
    ("held", {"id": 2}, {}, ["worse 108"]),
    ("held", {"id": 1}, {"host.tags_of": [["ada", {}]]}, ["bad 107"]),
    (
        "held",
        {"id": 1},
        {"host.tags_of": [["ada", {"1": {"name": "x", "weight": 1}}]]},
        ["worse 108"],
    ),
    (
        "held",
        {"id": 1},
        {"host.tags_of": [["bob", {"1": {"name": "x"}}]]},
        ["evaluation 107", "evaluation 108"],
    ),
    ("texts", {"t": "ab-1"}, {}, []),
    ("texts", {"t": "a"}, {}, ["bad 112"]),
    ("texts", {"t": "a_b"}, {}, ["worse 113"]),
    ("texts", {"t": "\u1c89x"}, {}, ["worse 113"]),
    ("texts", {"t": "\u1c88\u0669"}, {}, []),
    ("fits", {"d": "1.2345", "n": 2}, {}, []),
    ("fits", {"d": "-1", "n": 2}, {}, ["bad 118"]),
    ("fits", {"d": "1234.5678", "n": 10}, {}, ["evaluation 119"]),
    (
        "fits",
        {"d": "9999.9999", "n": 1},
        {},
        ["evaluation 118", "evaluation 119", "evaluation 120", "evaluation 121"],
    ),
    ("fits", {"d": "1", "n": 0}, {}, ["evaluation 120", "evaluation 121"]),
    ("fits", {"d": "0.001", "n": 3}, {}, ["bad 118"]),
    ("refers", {"id": 1}, {}, []),
    ("refers", {"id": 2}, {}, ["worse 132"]),
    ("refers", {"id": 3}, {}, ["odd 133"]),
    ("refers", {"id": 4}, {}, ["bad 131"]),
    ("refers", {"id": 1}, {"host.chosen": None}, ["odd 133"]),
    (
        "patches",
        {
            "fields": {"k": 3, "note": "y"},
            "patch": {"k": 3, "note": "y"},
            "maybe": {"k": 0},
        },
        {},
        ["odd 76"],
    ),
    (
        "patches",
        {"fields": {"k": 3, "note": "y"}, "patch": {"k": 3, "note": "y"}, "maybe": {}},
        {},
        [],
    ),
    ("texts", {"t": "ab", "u": "12"}, {}, []),
    ("texts", {"t": "ab", "u": "1a"}, {}, ["odd 114"]),
    ("reports", {"x": 1, "y": 1, "z": 2, **REST}, {}, []),
    ("reports", {"x": 1, "y": 2, "z": 2, **REST}, {}, ["failed 142"]),
    ("reports", {"x": 1, "y": 3, "z": 2, **REST}, {}, ["bad 141"]),
    ("reports", {"x": 3, "y": 1, "z": 2, **REST}, {}, ["bad 140"]),
    ("reports", {"x": 1, "y": 1, "z": 1, **REST}, {}, ["failed 143"]),
    ("reports", {"x": 1, "y": 1, "z": 0, **REST}, {}, ["evaluation 144"]),
    (
        "reports",
        {"x": 1, "y": 1, "z": 2, **REST, "one": {"top": 100}},
        {},
        ["worse 136"],
    ),
    (
        "reports",
        {"x": 1, "y": 1, "z": 2, **REST, "two": {"top": 100}},
        {},
        ["worse 136"],
    ),
    ("reports", {"x": 1, "y": 1, "z": 2, **REST, "xs": [1]}, {}, ["odd 145"]),
    ("reports", {"x": 1, "y": 1, "z": 2, **REST, "xs": [0, 2]}, {}, ["odd 145"]),
    ("reports", {"x": 1, "y": 1, "z": 2, **REST, "xs": []}, {}, []),
    ("gone", GONE, {}, []),
    (
        "gone",
        {**GONE, "p": {}},
        {"host.plus": [[1, 1]]},
        ["evaluation 169", "evaluation 173"],
    ),
    ("gone", GONE, {"host.plus": [[1, 1]]}, ["evaluation 169", "evaluation 173"]),
    ("gone", {**GONE, "p": {"n": 0}}, {}, ["bad 169"]),
    ("gone", {**GONE, "flag": False}, {}, []),
    ("gone", {**GONE, "id": 4}, {}, ["bad 170"]),
    ("gone", {**GONE, "flag": False, "m": "1"}, {}, []),
    (
        "gone",
        {**GONE, "m": "9", "d": 0},
        {},
        ["evaluation 171", "evaluation 172", "evaluation 173"],
    ),
    (
        "gone",
        {**GONE, "d": 0},
        {},
        ["evaluation 171", "evaluation 172", "evaluation 173"],
    ),
    ("gone", {**GONE, "d": -1}, {}, ["worse 171"]),
    ("gone", {**GONE, "d": -1, "maybe": {}}, {}, ["worse 171", "worse 172"]),
    ("gone", {**GONE, "d": -1, "maybe": {"k": "3"}}, {}, ["worse 171", "worse 172"]),
    ("gone", {**GONE, "other": {"n": 1, "k": "0.5"}}, {}, []),
    ("gone", {**GONE, "other": {"n": 2, "k": "0.5"}}, {}, ["worse 173"]),
    ("gone", {**GONE, "d": 7}, {}, ["odd 174"]),
    (
        "gone",
        GONE,
        {"host.tags_of": [["ada", {"1": {"name": "y"}}]]},
        ["odd 175", "odd 176"],
    ),
    (
        "gone",
        GONE,
        {
            "host.chosen": 9,
            "host.tags_of": [["ada", {"1": {"name": "x"}, "9": {"name": "x"}}]],
        },
        ["odd 176"],
    ),
    ("gone", GONE, {"host.chosen": 2}, ["odd 176"]),
    ("gone", GONE, {"host.chosen": None}, ["odd 176"]),
    ("either", EITHER, {}, []),
    ("either", {**EITHER, "d": 0}, {}, ["evaluation 184", "evaluation 185"]),
    (
        "either",
        {**EITHER, "d": 0, "maybe": {}},
        {},
        ["evaluation 184", "evaluation 185"],
    ),
    (
        "either",
        {**EITHER, "d": 0, "maybe": {"k": "3"}},
        {},
        ["evaluation 184", "evaluation 185"],
    ),
    ("either", {**EITHER, "other": {"n": 1, "k": "1"}}, {}, []),
    ("either", {**EITHER, "other": {"n": 2, "k": "1"}}, {}, ["worse 185"]),
    (
        "either",
        {**EITHER, "d": 0, "other": {"n": 1, "k": "1"}},
        {},
        ["evaluation 184", "evaluation 185"],
    ),
    (
        "either",
        {**EITHER, "flag": False, "maybe": {"n": 1}, "other": {"n": 1, "k": "0.5"}},
        {},
        ["worse 185"],
    ),
    ("either", {**EITHER, "whole": {"n": 1, "k": "0"}}, {}, ["worse 184"]),
    ("either", {**EITHER, "d": 7}, {}, ["odd 186"]),
    ("either", {**EITHER, "d": 8}, {}, ["odd 187"]),
    ("shelves", {"n": 1, "patch": {"notes": ["a"]}}, {}, []),
    ("shelves", {"n": 1, "patch": {}}, {}, []),
    ("shelves", {"n": 2, "patch": {"notes": ["a"]}}, {}, ["odd 198"]),
    # The field group that clears the list is read, so its evaluation error counts.
    ("shelves", {"n": 7, "patch": {"notes": ["a"]}}, {}, ["evaluation 199"]),
    # So is the group that a base, a read of the group, or a group of another value gives, and not one that a later field of the line overrides.
    ("cleared", {"n": 1}, {}, []),
    ("cleared", {"n": 2}, {}, ["odd 224"]),
    ("cleared", {"n": 0}, {}, ["evaluation 225", "evaluation 226", "evaluation 227"]),
    # A definition is read with each argument in the place of its parameter: as a condition, with a literal, twice, and not at all.
    ("defined", {"t": "abc", "n": 2, "xs": [1]}, {}, []),
    ("defined", {"t": "xbc", "n": 2, "xs": [1]}, {}, ["bad 216"]),
    (
        "defined",
        {"t": "abc", "n": 4, "xs": [2]},
        {"state.items.2": DROP},
        ["worse 217"],
    ),
    ("defined", {"t": "abc", "n": 5, "xs": []}, {}, ["odd 218", "odd 219"]),
    ("defined", {"t": "abc", "n": 6, "xs": [3]}, {}, ["bad 220"]),
]


def snapshot_of(event: str, args: dict, changes: dict) -> dict:
    """The snapshot of a case of the probe."""
    snap = copy.deepcopy(BASE)
    snap["attempt"] = {"actor": "staff", "event": event, "args": args}
    change(snap, changes)
    return snap


def change(snap: dict, changes: dict) -> None:
    """Set or drop the value at each path of a snapshot."""
    for path, value in changes.items():
        *parts, last = path.split(".")
        at = snap
        for part in parts:
            at = at[part]
        if value is DROP:
            del at[last]
        else:
            at[last] = value


def events_of(schema: Schema) -> list[str]:
    files = schema.model.files.values()
    events = [event for source in files for event in source.events]
    return [e.name for e in events if id(e) in schema.events_in_force]


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(PROBE)))
        cls.events = events_of(cls.schema)
        cls.programs = {event: event_of(cls.schema, event) for event in cls.events}

    def relations(self, event: str, args: dict, changes: dict) -> dict:
        """The relations of the snapshot of a case."""
        program = self.programs[event]
        decl, file = self.schema.event(event)
        snap = snapshot_of(event, args, changes)
        return app_snapshot.to_relations(self.schema, decl, file, snap, program.hosts)

    def decide(self, event: str, args: dict, changes: dict) -> dict:
        """The tables of a case."""
        program = self.programs[event]
        rows = self.relations(event, args, changes)
        return program.answer(rows, None)

    def test_each_case_is_decided_as_it_states(self):
        for event, args, changes, expected in CASES:
            with self.subTest(event, args=args, changes=changes):
                rows = self.decide(event, args, changes)["outcome"]
                said = [
                    f"{code} {site.rsplit(':', 1)[-1]}"
                    for form, code, site in rows
                    if form != "admitted"
                ]
                self.assertEqual(sorted(said), expected)

    def test_the_cases_reach_every_line_of_the_probe(self):
        reached = set()
        for event, args, changes, _ in CASES:
            tables = self.decide(event, args, changes)
            reached |= {site for _, site in tables["contribution"]}
            reached |= {site for (site,) in tables["eval_error"]}
        for event in self.events:
            units = app_evaluator.units(admission_of(self.schema, event))
            sites = {unit.site for unit in units if unit.kind == "contribution"}
            self.assertEqual(sorted(sites - reached), [], event)


TRANSITIONS = ROOT / "tests/scenarios/model_transitions.vard"


def item(n: int = 1, paths: tuple = (), notes: tuple = ()) -> dict:
    """A record of the state `items` of the probe of the transitions."""
    return {"n": n, "paths": list(paths), "notes": list(notes)}


ONE = {"1": item(1, ("a", "a", "b"))}
TWO = {"1": item(1, ("a",), ("n",)), "2": item(1, ("b",))}
FOUR = TWO | {"4": item(1, ("z",))}
SLOTS = {"1": item(), "3": item(5)}
NOTHING: dict[str, dict] = {
    "items": {},
    "children": {},
    "makers": {},
    "marks": {},
    "seals": {},
    "tallies": {},
}


def both(**states: dict) -> dict:
    """The other states of a case, which the event leaves as they are."""
    return {"was": states, "now": states}


# A record more in every state after an attempt of an actor that no event admits; the one of `tallies` breaks the invariant of its state.
MOVED = {
    "now": {
        "children": {"9": {"item": 9}},
        "makers": {"m": {"n": 1}},
        "marks": {"m": {}},
        "seals": {"x": {}},
        "tallies": {"9": {"n": 5}},
    },
    "attempt": {"actor": "guest"},
}
CHILD = both(children={"2": {"item": 7}})
SPARE = both(children={"2": {"item": 7, "spare": 7}})
POINTS = both(children={"2": {"item": 3}})
SEVEN = {"7": item(2, ("p",))}
MARKED = {"marks": {"a": {}}}
NOTED = {"1": item(1, (), ("n",))}
# A case of the probe: the event, its arguments, the state before, the state after, the host values and the response, the lines that the state after breaks, the lines with an evaluation error, and the calls of the effects.
AFTER_CASES: list[
    tuple[str, dict, dict, dict, dict, list[int], list[int], list[str]]
] = [
    (
        "lists",
        {"id": 1, "w": {"paths": ["w", "w"]}},
        ONE,
        ONE,
        {},
        [],
        [],
        [
            "38 notify(a)",
            "38 notify(a)",
            "38 notify(b)",
            "40 notify(w)",
            "40 notify(w)",
            "42 notify(w)",
            "42 notify(w)",
            "44 notify(k)",
            "44 notify(k)",
            "46 notify(h)",
            "46 notify(h)",
        ],
    ),
    # No state holds the item 2, and the list of the argument is empty.
    (
        "lists",
        {"id": 2, "w": {"paths": []}},
        ONE,
        ONE,
        {},
        [],
        [],
        ["44 notify(k)", "44 notify(k)", "46 notify(h)", "46 notify(h)"],
    ),
    ("reads", {"id": 1}, ONE, ONE, {}, [], [], ["53 notify(a)"] * 2 + ["53 notify(b)"]),
    # No line of the event states the record that changes.
    (
        "reads",
        {"id": 1},
        ONE,
        {"1": item(2, ("a", "a", "b"))},
        {},
        [24],
        [],
        ["53 notify(a)"] * 2 + ["53 notify(b)"],
    ),
    (
        "builds",
        {"id": 1, "flag": True},
        TWO,
        TWO | {"1": item(2, ("a",), ("n",)), "5": item(1, (), ("n",))},
        {},
        [],
        [],
        [],
    ),
    (
        "builds",
        {"id": 1, "flag": False},
        FOUR,
        FOUR | {"1": item(2, ("b",)), "3": item(3, ("z",)), "5": item(1, (), ("n",))},
        {},
        [],
        [],
        [],
    ),
    # The items of a list of the record after differ from those that the line gives.
    (
        "builds",
        {"id": 1, "flag": True},
        TWO,
        TWO | {"1": item(2, ("b",), ("n",)), "5": item(1, (), ("x",))},
        {},
        [60, 61],
        [],
        [],
    ),
    (
        "builds",
        {"id": 1, "flag": False},
        FOUR,
        FOUR | {"1": item(2, ("b",), ("n",)), "3": item(3, ("y",)), "5": item()},
        {},
        [60, 61, 63],
        [],
        [],
    ),
    ("moves", {"id": 1}, {"1": item(7)}, {"1": item(7), "7": item()}, {}, [], [], []),
    ("moves", {"id": 1}, {}, {}, {}, [], [], []),
    (
        "moves",
        {"id": 1},
        {"1": item(7)},
        {"1": item(7), "7": item(2)},
        {},
        [68],
        [],
        [],
    ),
    (
        "slots",
        {"d": 1, "e": 2},
        SLOTS,
        {"1": item(), "2": item(2)},
        {"host": {"slot": [[1, 2], [2, 3]]}},
        [],
        [],
        [],
    ),
    (
        "slots",
        {"d": 1, "e": 2},
        SLOTS,
        SLOTS,
        {"host": {"slot": [[1, 2], [2, 3]]}},
        [74, 75],
        [],
        [],
    ),
    # The host has no row for the key of a line, which is an evaluation error of the line.
    (
        "slots",
        {"d": 1, "e": 2},
        SLOTS,
        SLOTS,
        {"host": {"slot": [[2, 3]]}},
        [75],
        [74],
        [],
    ),
    (
        "slots",
        {"d": 1, "e": 2},
        SLOTS,
        SLOTS,
        {"host": {"slot": [[1, 2]]}},
        [74],
        [75],
        [],
    ),
    ("slots", {"d": 1, "e": 2}, SLOTS, SLOTS, {"host": {"slot": []}}, [], [74, 75], []),
    # Each branch of an `if` builds the record, and one of them gives it the items of a list.
    (
        "either",
        {"flag": True},
        NOTED,
        NOTED | {"6": item(1, (), ("n",))},
        {},
        [],
        [],
        [],
    ),
    ("either", {"flag": False}, NOTED, NOTED | {"6": item()}, {}, [], [], []),
    ("either", {"flag": True}, NOTED, NOTED | {"6": item()}, {}, [81], [], []),
    (
        "either",
        {"flag": False},
        NOTED,
        NOTED | {"6": item(1, (), ("n",))},
        {},
        [81],
        [],
        [],
    ),
    # The effects read the items of a list that the host chose, each at its position.
    (
        "chooses",
        {},
        {},
        {},
        {
            "response": {
                "rows": [{"name": "x"}, {"name": "x"}, {"name": "y"}],
                "total": 3,
            }
        },
        [],
        [],
        ["92 notify(x)", "92 notify(x)", "92 notify(y)"]
        + ["94 notify(x)", "94 notify(x)", "94 notify(y)"],
    ),
    ("chooses", {}, {}, {}, {"response": {"rows": [], "total": 0}}, [], [], []),
    # A reference that names no record gives the line no record, with a list field or without one, and `??` then gives the record of its right side.
    ("adopts", {}, {}, {"7": item()}, CHILD, [130], [], []),
    ("adopts", {}, SEVEN, SEVEN, CHILD, [], [], []),
    ("adopts", {}, SEVEN, {"7": item(2, ("q",))}, CHILD, [130], [], []),
    ("renames", {}, {}, {"8": item(4)}, CHILD, [], [], []),
    ("renames", {}, {}, {"8": item(4, ("p",))}, CHILD, [136], [], []),
    ("renames", {}, SEVEN, SEVEN | {"8": item(2, ("p",))}, SPARE, [], [], []),
    # The set of an argument is read where the effect lacks another argument, so its evaluation error counts.
    ("tells", {"d": 0}, {"1": item()}, {"1": item()}, POINTS, [], [141], []),
    ("tells", {"d": 1}, {"1": item()}, {"1": item()}, POINTS, [], [], []),
    ("tells", {"d": 1}, SLOTS, SLOTS, POINTS, [], [], ["141 tell(3, 1|3)"]),
    # A record after the event whose identity refers to a record reads that record after the event.
    (
        "stamps",
        {},
        {},
        {},
        {
            "was": {"makers": {"a": {"n": 1}}, **MARKED},
            "now": {"makers": {"a": {"n": 7}}, **MARKED},
        },
        [],
        [],
        ["151 tally(7)"],
    ),
    (
        "stamps",
        {},
        {},
        {},
        both(makers={"a": {"n": 1}}, **MARKED),
        [145, 148],
        [],
        ["151 tally(1)"],
    ),
    (
        "stamps",
        {},
        {},
        {},
        {
            "was": {"makers": {"a": {"n": 1}}, **MARKED},
            "now": {"makers": {"a": {"n": 7}}},
        },
        [146],
        [],
        [],
    ),
    # A definition compares two filters of the set that its argument gives.
    ("compares", {}, {"1": item(1)}, {"1": item(1)}, {}, [], [], []),
    ("compares", {}, {"1": item(0)}, {"1": item(0)}, {}, [155], [], []),
    # A host value that names a record holds its identity, also where no state holds the record.
    (
        "takes",
        {},
        {},
        {},
        {"now": {"seals": {"s": {}}}, "host": {"current": "s"}},
        [],
        [],
        [],
    ),
    (
        "takes",
        {},
        {},
        {},
        both(seals={"s": {}}) | {"host": {"current": "s"}},
        [],
        [],
        [],
    ),
    ("takes", {}, {}, {}, {"host": {"current": "s"}}, [159], [], []),
    # A record that the response holds is compared field by field, also with a record that a host value names and no state holds.
    (
        "holds",
        {},
        {},
        {},
        {"host": {"current": "s"}, "response": {"got": {"code": "s"}}},
        [],
        [],
        [],
    ),
    (
        "holds",
        {},
        {},
        {},
        {"host": {"current": "s"}, "response": {"got": {"code": "t"}}},
        [169],
        [],
        [],
    ),
    (
        "holds",
        {},
        {},
        {},
        {"host": {"current": "s"}, "response": {}},
        [167, 169],
        [],
        [],
    ),
    # A default that names a state alone reads the state after the event in an invariant on the state after.
    ("counts", {}, {}, {}, {"now": {"tallies": {"1": {"n": 1}}}}, [], [], []),
    ("counts", {}, {}, {}, {"now": {"tallies": {"1": {"n": 2}}}}, [185, 189], [], []),
    # What a line gives a field group is read where the record that it patches is missing.
    ("falls", {"k": 0}, {}, {"1": item()}, {}, [], [193], []),
    ("falls", {"k": 1}, {}, {"1": item()}, {}, [], [], []),
    ("falls", {"k": 1}, {}, {"1": item(2)}, {}, [193], [], []),
    # What stands before a patch that may leave a list is read whatever the patch sets, and a patch may be absent.
    (
        "patches",
        {"p": {"notes": ["x"]}, "k": 0},
        {},
        {"1": item(1, (), ("x",))},
        {},
        [],
        [199],
        [],
    ),
    (
        "patches",
        {"p": {"notes": ["x"]}, "k": 1},
        {},
        {"1": item(1, (), ("x",))},
        {},
        [],
        [],
        [],
    ),
    ("patches", {"k": 1}, {}, {"1": item()}, {}, [], [], []),
    ("patches", {"k": 1}, {}, {"1": NOTED["1"]}, {}, [199], [], []),
    # A set that a line writes out has a value for each of its members.
    ("names", {}, SLOTS, SLOTS, {}, [], [], ["176 tell(1, 1|3)"]),
    # The value of a field of the response is read where the response lacks the field.
    (
        "matches",
        {"d": 0},
        {"1": item()},
        {"1": item()},
        {"response": {}},
        [163],
        [163],
        [],
    ),
    (
        "matches",
        {"d": 0},
        {"1": item()},
        {"1": item()},
        {"response": {"matched": {}}},
        [],
        [163],
        [],
    ),
    (
        "matches",
        {"d": 1},
        {"1": item()},
        {"1": item()},
        {"response": {"matched": {"1": item()}}},
        [],
        [],
        [],
    ),
    (
        "matches",
        {"d": 1},
        {"1": item()},
        {"1": item()},
        {"response": {}},
        [163],
        [],
        [],
    ),
]


def line_of(site: str) -> int:
    return int(site.rsplit(":", 1)[-1])


def said(tables: dict) -> list[str]:
    """Each effect of a run as its line, its action, and its arguments, the items of a set between bars."""
    given: dict[tuple, dict[str, list[str]]] = {}
    for site, item, position, value in tables["effect_arg"]:
        given.setdefault((site, item), {}).setdefault(str(position), []).append(value)
    calls = []
    for site, item, action in tables["effect"]:
        values = given.get((site, item), {})
        shown = ["|".join(sorted(values[p])) for p in sorted(values)]
        calls.append(f"{line_of(site)} {action}({', '.join(shown)})")
    return calls


class Transitions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(TRANSITIONS)))
        cls.programs = {
            event: event_of(cls.schema, event, True) for event in events_of(cls.schema)
        }

    def relations(self, event: str, args: dict, before: dict, after: dict, more: dict):
        """The relations of the snapshot of a case. `was` and `now` of `more` hold the other states before and after the event."""
        decl, file = self.schema.event(event)
        more = dict(more)
        snap = {
            "state": {**NOTHING, "items": before, **more.pop("was", {})},
            "after": {**NOTHING, "items": after, **more.pop("now", {})},
            **more,
        }
        snap["attempt"] = {"actor": "staff", "args": args, **snap.get("attempt", {})}
        snap["attempt"]["event"] = event
        hosts = self.programs[event].hosts
        return app_snapshot.to_relations(self.schema, decl, file, snap, hosts, True)

    def check(self, event: str, *case) -> dict:
        """The tables of a case."""
        program = self.programs[event]
        rows = self.relations(event, *case)
        return program.answer(rows, None)

    def test_each_case_is_checked_as_it_states(self):
        for event, args, was, now, more, broken, errors, calls in AFTER_CASES:
            with self.subTest(event, args=args, now=now, more=more):
                tables = self.check(event, args, was, now, more)
                self.assertEqual(
                    sorted(line_of(site) for (site,) in tables["mismatch"]), broken
                )
                self.assertEqual(
                    sorted(line_of(site) for (site,) in tables["post_error"]), errors
                )
                self.assertEqual(sorted(said(tables)), sorted(calls))

    def moved(self, event: str) -> tuple[dict, dict, dict, dict]:
        """A case of an attempt that is not admitted and that leaves a record more in every state. Its arguments and its host values are those of the first case of the event."""
        _, args, _, _, more, *_ = next(c for c in AFTER_CASES if c[0] == event)
        host = {"host": more["host"]} if "host" in more else {}
        return args, {}, {"9": item()}, host | MOVED

    def cases(self) -> list[tuple]:
        """Every case of the probe: the event, its arguments, the state before, the state after, and what else the snapshot holds."""
        cases = [(event, *case[:4]) for event, *case in AFTER_CASES]
        cases += [(event, *self.moved(event)) for event in self.programs]
        cases.append(("chooses", {}, {}, {}, {"response": {}}))
        return cases

    def reached(self) -> dict[str, set[str]]:
        """The sites of each event that a case reaches: a line that the state after breaks, or an effect."""
        found: dict[str, set[str]] = {event: set() for event in self.programs}
        for event, *case in self.cases():
            tables = self.check(event, *case)
            found[event] |= {site for (site,) in tables["mismatch"]}
            found[event] |= {site for site, _, _ in tables["effect"]}
        return found

    def test_the_cases_reach_every_line_of_each_event(self):
        reached = self.reached()
        for event, program in self.programs.items():
            kinds = ("mismatch", "effect")
            stated = {unit.site for unit in program.units if unit.kind in kinds}
            self.assertTrue(stated, event)
            self.assertEqual(sorted(stated - reached[event]), [], event)

    def test_an_attempt_that_is_not_admitted_keeps_the_frame_of_every_state(self):
        # No line of an event applies to an attempt that is not admitted, so each state is under its frame, also one that a line of the event states whole.
        for event in self.programs:
            with self.subTest(event):
                tables = self.check(event, *self.moved(event))
                self.assertEqual([code for _, code, _ in tables["outcome"]], ["denied"])
                broken = sorted(line_of(site) for (site,) in tables["mismatch"])
                self.assertEqual(broken, [24, 101, 107, 112, 117, 182, 185])

    def test_a_response_without_a_field_that_it_must_hold_is_a_mismatch(self):
        tables = self.check("chooses", {}, {}, {}, {"response": {}})
        found = [line_of(site) for (site,) in tables["mismatch"]]
        self.assertEqual(sorted(found), [88, 89])


STATES = ROOT / "tests/scenarios/model_states.vard"
LOADED_BASE = {
    "state": {
        "owners": {"1": {"n": 1}},
        "items": {
            "1": {"qty": 2, "price": "1.00", "owner": 1, "tags": ["ab"]},
            "2": {"qty": 4, "tags": []},
        },
        "parts": {"a-1": {"cost": "2.00"}},
        "spares": {"b-1": {}},
        "makers": {"acme": {}},
        "badges": {"acme": {}},
    },
    "host": {"ceiling": 5},
}
# What a case changes in the snapshot, and the rows of the outcome that the check gives, each as its form, its code, and the line of the model.
LOADED_CASES: list[tuple[dict, list[str]]] = [
    ({}, ["valid none none"]),
    ({"state.items.1.qty": 0}, ["error evaluation 24", "error evaluation 33"]),
    ({"state.items.1.qty": 1}, ["error evaluation 35"]),
    ({"state.items.1.qty": 3}, ["blocked odd 36"]),
    ({"state.items.1.qty": 12}, ["blocked low 24", "blocked low 38"]),
    ({"state.items.2.price": "-1.00"}, ["mismatch none 25"]),
    ({"state.items.2.owner": 7}, ["blocked worse 26"]),
    ({"state.owners.1.n": 0}, ["blocked worse 26"]),
    ({"state.owners.0": {"n": 1}}, ["blocked odd 15"]),
    ({"host.ceiling": 2, "state.items.1.qty": 3}, ["mismatch none 32"]),
    (
        {
            "state.items.3": {"qty": 5, "tags": []},
            "state.items.4": {"qty": 5, "tags": []},
        },
        ["blocked late 31"],
    ),
    ({"state.items.1.tags": ["a", "abc"]}, ["mismatch none 42"]),
    ({"state.items.1": DROP}, ["valid none none"]),
    ({"state.items.2.qty": 11}, ["blocked worse 34"]),
    # Two states hold the records of `Part`, and each has the refinement of `cost` for its own records.
    ({"state.parts.a-1.cost": "-1.00"}, ["mismatch none 46"]),
    ({"state.spares.b-1.cost": "-1.00"}, ["mismatch none 46"]),
    # The identity of a badge refers to a maker, and no state holds the maker `ghost`.
    ({"state.badges.ghost": {}}, ["blocked low 57"]),
]


class States(unittest.TestCase):
    """The check of a loaded state: the invariants and the refinements of stored fields."""

    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(STATES)))
        cls.program = state_of(cls.schema)

    def relations(self, changes: dict) -> dict:
        snap = copy.deepcopy(LOADED_BASE)
        change(snap, changes)
        return app_snapshot.state_to_relations(self.schema, snap, self.program.hosts)

    def test_each_case_is_checked_as_it_states(self):
        reached = set()
        for changes, expected in LOADED_CASES:
            with self.subTest(changes=changes):
                program = self.program
                tables = program.answer(self.relations(changes), None)
                said = [
                    f"{form} {code} {site.rsplit(':', 1)[-1]}"
                    for form, code, site in tables["outcome"]
                ]
                self.assertEqual(sorted(said), expected)
                reached |= {site for _, site in tables["broken"]}
        # The cases break every line that a record can break.
        units = {unit.site for unit in self.program.units}
        self.assertEqual(sorted(units - reached), [])


# A model whose loaded state the pass refuses or not by what stands in the two marked places: a line of the invariant of the state `items`, and a field of `Item` with a refinement.
LOADED_MODEL = """describe LoadedProbe

codes:
    bad blocked
    failed(n: int) blocked

entity Item:
    id: int identity
    n: int = 1
    owner: Item?
    tags: set[text]
    marks: list[int]
    group terms:
        low: int?
{field}
state items: set[Item]
    invariant:
{lines}
entity Tag:
    id: int identity
    n: int
    labels: set[text]

state tags: set[Tag]
state more: set[Tag]

struct Pair:
    n: int
    k: int = 2

struct Lot:
    n: int = 1
    xs: list[int] = []
    ts: set[text] = {}

struct Outer:
    inner: Pair?
    n: int = 1

struct Nest:
    inner: Pair

struct Maybe:
    d: decimal(8, 2)?
    ref: Item?
    tag: Item?

struct Money:
    d: decimal(50, 2)

describe Source:
    host seed: set[Item]
    host seeds_of(n: int): set[Item]
    host top: int
    host rate(d: decimal(8, 2)): int
    host lot: Lot
    host one: Item
    host pickeds: set[Tag]

let positive(n: int) = n > 0

let large = 2147483648

let key(k: int) = exists items[k]

let outer(k: int) = key(k)

let cnt(s: set[Item]) = count(s)

let among(i: Item, s: set[Item]) = i in s

let cmp(a: Pair, b: Pair) = a == b

let wide(k: decimal(8, 0)) = exists items[k]

let starts(v: text) = starts_with(v, "a")

let size(xs: list[int]) = count(xs)

let made(k: int) = Pair(n: if exists items[k] then 1 else 2)

let both(s: set[Item]) = some(i in s where i in s)

let flagged(f: bool) = if f then true else false

let giant = 170141183460469231731687303715884105728

let roomy(d: decimal(50, 2)) = d > 0

let keep(a: int, b: int) = a
"""
# Lines of the invariant, each in a model of its own.
LOADED_LINES = [
    "exists items[2147483648]",
    "seed == seed",
    "seed != {}",
    "count(seed) > 0",
    "some(x in Lot(n: 1).xs)",
    "exists items[1] and some(x in (items[1] with (n: 2)).tags)",
    "exists items[1] and some(x in items[1].marks)",
    "exists Lot(n: 1).xs",
    "exists Outer(inner: Pair(n: 1)).inner",
    "Outer(inner: Pair(n: 1)).n > 0",
    "Nest(inner: Pair(n: 1)).inner.n > 0",
    "one in items",
    "one in seed",
    "one.n > 0",
    "exists items[1] and one == items[1]",
    "exists more[1] and more[1] in tags",
    "exists more[1] and exists tags[1] and more[1] == tags[1]",
    "some(i in seeds_of(1) where i in seeds_of(1))",
    "Lot(n: 1).ts == Lot(n: 2).ts",
    "2147483648 > 2147483649",
    "Pair(n: 1) == Pair(n: 2)",
    "key(2147483648)",
    "key(large)",
    "outer(1)",
    "outer(2147483648)",
    "cnt(seed) > 0",
    "cnt(items) > 0",
    "cnt(seeds_of(1)) > 0",
    "cnt({i in seed where i.n > 0}) > 0",
    "some(i in items where among(i, items))",
    "some(i in seed where among(i, items))",
    "some(i in seed where among(i, seed))",
    "cmp(Pair(n: 1), Pair(n: 2))",
    "sum(r.n for r in seed) > 0",
    "sum(i.n for i in {j in seed where j in items}) > 0",
    "some(i in seed where i == one)",
    "some(i in seed where some(j in seed where i == j))",
    "exists items[1] and exists items[2] and some(i in seed where i == items[1])",
    "exists items[1] and exists items[2] and (if top > 0 then items[1] else items[2]).n > 0",
    "exists items[1] and exists items[2] and (if top > 0 then items[1] else items[2]) in items",
    "exists items[1] and exists items[2] and (if top > 0 then items[1] else items[2]) == items[1]",
    "count(lot.ts) > 0",
    "some(x in lot.xs)",
    "top > 0",
    "rate(1.5) > 0",
    'contains("a", "a") == (top > 0)',
    "top < 170141183460469231731687303715884105728.5",
    "top + 170141183460469231731687303715884105728 > 0",
    "sum(170141183460469231731687303715884105728 for r in items) > 0",
    "Money(d: 170141183460469231731687303715884105728).d > 0",
    "(if top > 0 then 2147483648 else top) > 0",
    'starts("abc")',
    'starts("abc") == (top > 0)',
    "made(2147483648).n > 0",
    "made(2147483648).k > 0",
    "both(seeds_of(1))",
    "both(seed)",
    "(Maybe().d ?? 2147483648) > 0",
    "Maybe() == Maybe()",
    "flagged(top > 0)",
    "roomy(giant)",
    "exists (if exists items[2147483648] then absent else absent)",
    'some(t in pickeds where "a" in t.labels)',
    'exists tags[1] and "a" in tags[1].labels',
    "wide(2)",
    "exists items[top / 2]",
    "keep(1, count(seed)) == 1",
    "positive(n: 1)",
    "top > 0  else failed(2147483648)",
    "top > 0  else failed(large)",
    "some(i in seed where exists i.owner and i.owner in items)",
    "some(i in seed where exists i.owner and i.owner in seed)",
    "some(i in items where exists i.owner and i.owner.n > 0)",
    "seeds_of(2147483648) == {}",
    "all i in seed:\n            i in items",
    "all i in seed:\n            i in seed",
    "all i in seeds_of(1) where i in seeds_of(1):\n            i.n > 0",
    "all x in [1, 2]:\n            x < 2147483648",
    "all i in items:\n            i.n < 2147483648\n            some(x in i.marks where x > i.n)\n            exists i.terms.low",
    "all i in items where exists i.owner:\n            i.owner in items\n            i.owner.n > 0\n            i.owner == i",
    "when exists items[2147483648]:\n            top > 0",
]
# Fields with a refinement, each in a model of its own.
LOADED_FIELDS = [
    "extra: int where value < 2147483648",
    "extra: int where key(value)",
    "extra: int where exists items[value]",
    "extra: set[text] where count(value) < 3",
    "extra: list[int] where count(value) < 3",
    "extra: Item? where value.n > 0",
    "extra: Item? where value in seed",
    "extra: Item? where value in items",
    "extra: decimal(8, 2) where value < 170141183460469231731687303715884105728.5",
    "extra: int where value < top",
    "extra: int where rate(1.5) > value",
    "extra: Pair where value.n > 0",
    "extra: text where starts(value)",
    "extra: int where count(seeds_of(value)) > 0",
    "extra: int where value > 0  else failed(2147483648)",
    "extra: Item? where exists value.owner and value.owner.n > 0",
    "extra: int where some(i in items where i.n == value)",
    "extra: int where made(value).n > 0",
]
# What the pass says of the models that it refuses, without the words that name the loaded state.
LOADED_SAID = {
    "2147483648 does not fit the 32 bits of an int",
    "`==` on two sets lowers only in `ensures`",
    "a number that may have decimal places as the key of an int does not lower yet",
    "a refinement of the list extra does not lower yet",
    "a refinement of the set extra does not lower yet",
    "a value that is always absent does not lower",
    "no single state holds Tag records",
    "a refinement of the struct extra does not lower yet",
}


class StateRefusals(unittest.TestCase):
    """The checks of a loaded state that the pass refuses, each with what it says."""

    def said(self, line: str = "true", field: str = "") -> str | None:
        """What the pass says of the loaded state of the model with this line and this field, or None where it gives a tree."""
        text = LOADED_MODEL.replace("{lines}", f"        {line}\n")
        text = text.replace("{field}", f"    {field}\n" if field else "")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(text)
            schema = Schema(application.load(str(path)))
            try:
                state_of(schema)
            except CompileError as refused:
                return refused.message.removeprefix(f"{LOADED}: ")
        return None

    def test_the_pass_refuses_each_loaded_state_that_vard_cannot_check(self):
        said = [self.said(line=line) for line in LOADED_LINES]
        said += [self.said(field=field) for field in LOADED_FIELDS]
        self.assertEqual({message for message in said if message}, LOADED_SAID)
        # The other 85 models have a tree, among them the five with a number beyond 127 bits and the eleven that read `in` between records of two sources or of two states.
        self.assertEqual(said.count(None), 85)

    def test_the_first_state_that_no_relation_holds_refuses_the_tree(self):
        # Of two states that the pass cannot hold, the first refuses the model, though the pass meets what refuses the second one before.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(TWO_REFUSED)
            schema = Schema(application.load(str(path)))
            for lower in (state_of, lambda s: event_of(s, "trial")):
                with self.assertRaises(CompileError) as refused:
                    lower(schema)
                self.assertIn(
                    "a stored field that holds Metrics, whose field weight has a default that is not a literal value, does not lower yet",
                    str(refused.exception),
                )


TWO_REFUSED = """describe Store

codes:
    denied blocked

contract store
    actors: staff
    default deny: denied
    events: trial

struct Metrics:
    weight: int = 1 + 0

enum Choice:
    any
    one:
        code: int

entity Item:
    id: int identity
    detail: Metrics

entity Class:
    name: text identity
    choice: Choice

state items: set[Item]
state classes: set[Class]

event trial() by staff:
    requires:
        true  else denied
"""


MODEL = """describe Probe

codes:
    denied blocked
    bad blocked

contract probe
    actors: staff
    default deny: denied
    events: trial

entity Item:
    id: int identity
    n: int
    opt: int?

state items: set[Item]

struct Pair:
    n: int

input PairPatch: partial Pair[n]

struct Lot:
    xs: list[int]

event trial(n: int?, flag: bool, d: date, p: Pair?, patch: PairPatch?, lot: Lot?) by staff:
    requires:
        (if false then d == "2025-01-01" else true) == true  else bad
        (n ?? 0) == 0  else bad
        ((if flag then 1 else absent) ?? 0) == 0  else bad
        ((if flag then n else 1) ?? 0) == 0  else bad
        ((if flag then 1 else n) ?? 0) == 0  else bad
        ((n + 1) ?? 0) == 0  else bad
        (p.n ?? 0) == 0  else bad
        (sum(r.opt for r in before.items) ?? 0) == 0  else bad
        exists before.items[1]  else bad
        exists Pair(patch, n: 1)  else bad
        exists (before.items[1] with (n: 1))  else bad
        count(before.items) == 0  else bad
        sum(r.n for r in before.items) == 0  else bad
        Pair(n: 1) == Pair(n: 1)  else bad
        some(x in (lot.xs ?? []))  else bad
"""


class Tree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(MODEL)
            schema = Schema(application.load(str(path)))
            event_of(schema, "trial")  # the pass refuses no line of the model
            lines: Any = admission_of(schema, "trial").lines
            cls.conditions: Any = [line.condition for line in lines]

    def test_a_value_may_be_missing_where_the_expression_says(self):
        """The presence that the check of the model gives each of these expressions, none of which a guard of another line reaches."""
        _, whole, *rest = self.conditions
        self.assertFalse(t.sort_of(whole.left).optional)  # n ?? 0
        # The left of each `??`, then what each `exists` asks for.
        read = [c.value if isinstance(c, t.Present) else c.left.left for c in rest[:9]]
        self.assertEqual([t.sort_of(node).optional for node in read], [True] * 9)
        # A count and a sum of the records of a state, and a structure that the line builds whole.
        present = [t.sort_of(c.left).optional for c in rest[9:12]]
        self.assertEqual(present, [False] * 3)
        # The items of `xs ?? []`.
        self.assertFalse(t.sort_of(rest[12].items).optional)

    def test_a_branch_under_a_condition_that_never_holds_is_not_built(self):
        chosen = self.conditions[0].left
        self.assertIsInstance(chosen, t.If)
        self.assertIsNone(chosen.then)


REFUSALS = ROOT / "tests/scenarios/model_refusals.vard"
# What the pass says of the events of that model that it refuses, without the name of the event.
SAID = {
    "2147483648 does not fit the 32 bits of an int",
    "Bare(...) gives the required field m no value",
    "Bare(...) gives the required field xs no value",
    "Pair(...) gives the required field n no value",
    "`==` on two lists does not lower yet",
    "`==` on two sets lowers only in `ensures`",
    "`in` on a structure does not lower yet",
    "`with` on a input does not lower",
    "a collection of records does not lower yet",
    "a number that may have decimal places as the key of an int does not lower yet",
    "a value that is always absent does not lower",
    "no single state holds Tag records",
    "only a transition program reads after",
    "reading the list marks does not lower yet",
    "reading the list xs does not lower yet",
    "reading the set tags does not lower yet",
    "reading the set ts does not lower yet",
    "reading w.terms does not lower yet",
}
FIRST = """describe First:
    host firsts: set[Twin]
    host limit: int
    host box: Box

struct Box:
    tags: set[text]

entity Twin:
    id: int identity
    n: int
"""
SECOND = """describe Probe

from "first.vard" import First

codes:
    denied blocked
    bad blocked
    over(n: int, m: int) blocked

contract probe
    actors: staff
    default deny: denied
    events: trial

entity Twin:
    id: int identity
    k: int

struct Box:
    tags: set[text]

struct Both:
    a: int
    b: int

entity Item:
    id: int identity

state items: set[Item]

describe Second:
    host seconds: set[Twin]
    host limit: int
    host box: Box

let keep(a: int, b: int) = a

event trial() by staff:
    requires:
"""
BOTH = """        count(seconds) == 0  else bad
        count(First.firsts) == 0  else bad
"""


class Refusals(unittest.TestCase):
    """The events that the pass refuses, each with what it says."""

    def test_the_pass_refuses_each_event_that_vard_cannot_run(self):
        schema = Schema(application.load(str(REFUSALS)))
        said = set()
        for event in events_of(schema):
            try:
                event_of(schema, event)
            except CompileError as refused:
                said.add(refused.message.removeprefix(f"event {event}: "))
        self.assertEqual(said, SAID)

    def said(self, lines: str, lets: str = "") -> str | None:
        """What the pass says of an event with these lines, and these `let` names, in a model of two files, or None where it gives a tree."""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "first.vard").write_text(FIRST)
            path = Path(tmp, "probe.vard")
            head = SECOND.replace("    requires:\n", lets + "    requires:\n")
            path.write_text(head + lines)
            try:
                event_of(Schema(application.load(str(path))), "trial")
            except CompileError as refused:
                return refused.message
        return None

    def test_two_entities_of_one_name_that_no_state_holds_are_refused(self):
        self.assertIn("a program cannot tell them apart", self.said(BOTH) or "")

    def test_an_argument_that_no_line_reads_claims_no_entity(self):
        # An argument is read where the definition reads its parameter, and `keep` does not read its second one.
        unread = "        keep(1, count(First.firsts)) == 1  else bad\n"
        seconds = "        count(seconds) == 0  else bad\n"
        self.assertIsNone(self.said(unread + seconds))
        read = "        keep(count(First.firsts), 1) == 1  else bad\n"
        self.assertIn("cannot tell them apart", self.said(read + seconds) or "")
        # Neither does a field that a constructor names and no line reads.
        both = "Both(a: count(First.firsts), b: count(seconds))"
        self.assertIsNone(self.said(f"        {both}.b == 0  else bad\n"))
        self.assertIn("apart", self.said(f"        {both} == {both}  else bad\n") or "")

    def test_a_line_is_refused_by_the_first_of_its_operands(self):
        two = "count(seconds) == count(First.firsts)"
        large = "exists before.items[2147483648]"
        said = self.said(f"        {two} and {large}  else bad\n") or ""
        self.assertIn("a program cannot tell them apart", said)
        said = self.said(f"        {large} and {two}  else bad\n") or ""
        self.assertIn("does not fit", said)

    def test_vard_check_refuses_two_host_values_of_one_name_that_are_read(self):
        # A snapshot knows a host value by its name, so the check refuses a second one of the name in force, wherever a line reads it.
        first = "        First.limit > 0  else bad\n"
        said = self.said(first + "        true  else over(limit, 1)\n") or ""
        self.assertIn("a host value named limit is also declared in", said)
        boxes = "        count(First.box.tags) >= 0  else bad\n"
        said = self.said(boxes + "        count(box.tags) >= 0  else bad\n") or ""
        self.assertIn("a host value named box is also declared in", said)
        self.assertIsNone(self.said(first))

    def test_what_a_field_of_a_built_value_reads_is_read_where_a_line_reads_it(self):
        # What a constructor gives a field is read where a line reads the field, so the operands of that value are refused in their order there.
        two = (
            "count(seconds) == count(First.firsts) and exists before.items[2147483648]"
        )
        line = f"        Both(a: if {two} then 1 else 2, b: 1).a == 1  else bad\n"
        self.assertIn("a program cannot tell them apart", self.said(line) or "")
        # A field that no line reads is not written, and neither is a `let` name that only such a field reads: the first line that reads the name reads its records.
        lines = (
            "        count(seconds) == 0  else bad\n"
            "        Both(a: x, b: 1).b == 1  else bad\n"
            "        x + 170141183460469231731687303715884105728 > 0  else bad\n"
        )
        said = self.said(lines, "    let x = count(First.firsts)\n") or ""
        self.assertIn("a program cannot tell them apart", said)

    def test_a_second_entity_of_a_name_is_refused_where_its_records_are_read(self):
        seconds = "        count(seconds) == 0  else bad\n"
        large = "170141183460469231731687303715884105728"
        line = f"        count(First.firsts) + {large} > 0  else bad\n"
        said = self.said(seconds + line) or ""
        self.assertIn("a program cannot tell them apart", said)
        code = "over(count(First.firsts), 2147483648)"
        said = self.said(f"{seconds}        true  else {code}\n") or ""
        self.assertIn("a program cannot tell them apart", said)

    def test_a_line_that_reads_the_state_after_is_refused_in_the_admission_alone(self):
        schema = Schema(application.load(str(REFUSALS)))
        with self.assertRaises(CompileError):
            event_of(schema, "after")
        event_of(schema, "after", True)


AFTER_REFUSALS = ROOT / "tests/scenarios/model_transition_refusals.vard"
# Each event of the probe of the refusals of a transition, with the line and the message that refuse it, or None where the pass gives a tree.
AFTER_SAID: dict[str, tuple[int, str] | None] = {
    "whole_list": (49, "the list rows reads through its items"),
    "whole_set": (55, "the set found reads as a set of records"),
    "two_states": (59, "`==` compares two sets of one state"),
    "two_states_given": (63, "no single state holds Note records"),
    "no_set": (
        67,
        "the response field found: a set of records that is not a state, a filter, or a host value's records does not lower yet",
    ),
    "second_whole": (73, "a second postcondition on items does not lower yet"),
    "second_record": (79, "a second postcondition on items does not lower yet"),
    "other_set": (83, "the set does not hold records of notes"),
    "optional_branch": None,
    "coalesced": None,
    "compare_ids": None,
    "fallback": None,
    "first": (
        147,
        "the response field result: a set of values other than records does not lower yet",
    ),
    "key_order": (151, "Combo(...) gives the required field b no value"),
    "no_key": None,
    "list_line": None,
    "branch_order": (166, "Bag(...) gives the required field tags no value"),
    "field_order": (170, "Thing(...) gives the required field n no value"),
}


TWIN_CATALOG = """describe Catalog:
    host foreign_rows: set[Twin]

entity Twin:
    id: int identity
    n: int
"""
TWIN_ENTRY = """describe Probe

from "catalog.vard" import Catalog

codes:
    denied  blocked

contract probe
    actors: staff
    default deny: denied
    events: run

entity Twin:
    id: int identity
    flag: bool

event run() by staff:
    returns:
        got: Twin
    ensures:
        count(Catalog.foreign_rows) == 0
"""


# Events whose argument of a host function is a record after the event, or a choice between records of two sources, which `vard check` refuses beside the probe of the refusals of a transition.
HOST_AFTER = """\
event sides(id: int, flag: bool) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((if flag then Pair(item: after.items[id]) else Pair(item: before.items[id])).item) then 1 else 2) else 3)

event by_name(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok(Pair(item: after.items[id]).item) then 1 else 2) else 3)

event by_group(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok(Item(id: 9, meta: Item.meta(peer: after.items[id])).meta.peer) then 1 else 2) else 3)

event by_base(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((Pair(item: after.items[id]) with (n: 2)).item) then 1 else 2) else 3)

event by_choice(id: int, flag: bool) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((if flag then Pair(item: after.items[id]) else Pair(item: after.items[id], n: 2)).item) then 1 else 2) else 3)

event by_default(id: int, p: PairIn) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((Pair(p) with (item: after.items[id])).item) then 1 else 2) else 3)

event by_patch(id: int, p: PairPatch) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((Pair(item: after.items[id]) with (p)).item) then 1 else 2) else 3)

event by_whole(id: int, p: PairIn) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok((Pair(item: after.items[id]) with (p)).item) then 1 else 2) else 3)

event by_let(id: int) by staff:
    let made = Pair(item: after.items[id])
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok(made.item) then 1 else 2) else 3)

event by_call(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if exists after.items[id] then (if ok(wrap(after.items[id]).item) then 1 else 2) else 3)

event nested() by staff:
    ensures:
        after.things[1] == Thing(id: 1, n: 0)
        fine(Maybe(item: Maybe(item: after.things[1]).item).item)

event by_definition() by staff:
    ensures:
        after.things[1] == Thing(id: 1, n: 0)
        fine(hold(hold(after.things[1]).item).item)

event by_boxed() by staff:
    ensures:
        after.things == before.things
        fine((Maybe() with (item: Box(id: 1, meta: Box.meta(peer: after.things[1])).meta.peer)).item)
"""


class TransitionRefusals(unittest.TestCase):
    def test_the_pass_refuses_each_transition_that_vard_cannot_check(self):
        schema = Schema(application.load(str(AFTER_REFUSALS)))
        said: dict[str, tuple[int, str] | None] = {}
        for event in events_of(schema):
            try:
                event_of(schema, event, True)
            except CompileError as refused:
                message = refused.message.removeprefix(f"event {event}: ")
                said[event] = (refused.line, message)
            else:
                said[event] = None
        self.assertEqual(said, AFTER_SAID)

    def test_vard_check_refuses_a_host_argument_of_another_source(self):
        # A host function has a value for the records of the state before the event alone (§4.13), so the check refuses another record as its argument, through a choice, a field that a line gives, a `let` name, or a definition.
        names = [
            line.split("(")[0].removeprefix("event ")
            for line in HOST_AFTER.splitlines()
            if line.startswith("event ")
        ]
        text = AFTER_REFUSALS.read_text().replace(
            ", field_order", ", field_order, " + ", ".join(names)
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(text + "\n" + HOST_AFTER)
            said = [d.message for d in application.check(application.load(str(path)))]
        after = "a record after the event as an argument of {}: the host gives {} for the records of the state before the event only"
        choice = "a choice between records of two sources as an argument of ok: the host gives ok for the records of the state before the event only"
        ok, fine = after.format("ok", "ok"), after.format("fine", "fine")
        self.assertEqual(
            said, [choice, ok, ok, ok, ok, ok, choice, ok, ok, fine, fine, fine]
        )

    def test_a_response_claims_the_entity_of_a_record_that_no_state_holds(self):
        # A line reads the records of one entity of the name, and the response holds a record of another one.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "catalog.vard").write_text(TWIN_CATALOG)
            path = Path(tmp, "probe.vard")
            path.write_text(TWIN_ENTRY)
            schema = Schema(application.load(str(path)))
            with self.assertRaises(CompileError) as refused:
                event_of(schema, "run", True)
        self.assertIn("a program cannot tell them apart", refused.exception.message)
        self.assertEqual(refused.exception.line, 19)


STEPS_PROBE = ROOT / "tests/scenarios/model_steps.vard"
# Each event of the probe of the model steps, with the line and the message that say why it has no step, or None where it has one.
STEP_SAID: dict[str, tuple[int, str] | None] = {
    "a_record": (
        27,
        "the response field got: a model step does not give a computed field that holds records yet",
    ),
    "a_set": (
        33,
        "the response field found: a model step does not give a computed field that holds records yet",
    ),
    "a_list": (
        37,
        "the response field pairs: only a required list of structures that the host chooses lowers yet",
    ),
    "a_struct": (41, "the response field pair: a struct value does not lower yet"),
    "a_value": None,
    "in_record": (
        51,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "in_key": (
        57,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "above": (
        64,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "above_all": (
        69,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "in_whole": (
        73,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "in_gone": (
        77,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "admitted_after": (
        84,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "no_line": None,
    "unread_field": None,
    "unread_argument": None,
    "in_code": None,
    "shared": (
        108,
        "what the line states of items reads the state after the event, so the state before does not determine the state after; a model step gives none",
    ),
    "never_above": None,
    "beyond": None,
}


class StepRefusals(unittest.TestCase):
    def test_the_pass_gives_a_step_to_each_event_that_has_one(self):
        schema = Schema(application.load(str(STEPS_PROBE)))
        said: dict[str, tuple[int, str] | None] = {}
        for event in events_of(schema):
            try:
                step_of(schema, event)
            except CompileError as refused:
                message = refused.message.removeprefix(f"event {event}: ")
                said[event] = (refused.line, message)
            else:
                said[event] = None
        self.assertEqual(said, STEP_SAID)


# Models of one event, `go`, whose invariant reads a default on the state after the event, and what Vard says of each: the line and the message of the refusal, or what a run says of a state after that holds the owner 1.
SIDES_HEAD = """describe Sides
codes:
    denied  blocked
contract p
    actors: staff
    default deny: denied
    events: go
entity Owner:
    id: int identity
    ok: bool
    tags: list[text] = []
"""
SIDES_EVENT = """event go() by staff:
    ensures:
        after.owners[1] == Owner(id: 1, ok: true)
"""
SIDES: dict[str, tuple[str, tuple[int, str] | str]] = {
    # The default of a field that refers to a record names a record after the event.
    "a default": (
        """struct Box:
    owner: Owner = owners[1]
state owners: set[Owner]
    invariant:
        Box().owner in owners
""",
        "conforms",
    ),
    "a default that reads a default": (
        """struct Inner:
    owner: Owner = owners[1]
struct Outer:
    owner: Owner = Inner().owner
state owners: set[Owner]
    invariant:
        Outer().owner in owners
""",
        "conforms",
    ),
    "a default beside a field that a line gives": (
        """entity Item:
    id: int identity
    owner: Owner = owners[1]
state owners: set[Owner]
state items: set[Item]
    invariant:
        Item(id: 1, owner: owners[1]).owner.ok
""",
        "conforms",
    ),
    # A value that a constructor builds stands on the state that its line stands on.
    "a constructor beside a patched record": (
        """state owners: set[Owner]
    invariant:
        (if exists owners[1] then owners[1] with (ok: true) else Owner(id: 1, ok: true)).ok
""",
        "conforms",
    ),
    "a default that chooses a field of a value that it builds": (
        """struct Inner:
    owner: Owner = owners[1]
struct Outer:
    owner: Owner = if exists owners[1] then Inner().owner else owners[2]
state owners: set[Owner]
    invariant:
        Outer().owner.ok
""",
        "conforms",
    ),
    "a default that reads a definition": (
        """struct Inner:
    owner: Owner = owners[1]
let chosen = Inner().owner
struct Outer:
    owner: Owner = chosen
state owners: set[Owner]
    invariant:
        Outer().owner in owners
""",
        "conforms",
    ),
    "a default that gives a field of a value that it builds to a host function": (
        """state owners: set[Owner]
describe Server:
    host check_o(o: Owner): bool
struct Inner:
    owner: Owner = owners[1]
struct Outer:
    ok: bool = check_o(Inner().owner)
entity Item:
    id: int identity
state items: set[Item]
    invariant:
        Outer().ok
""",
        (18, "a record after the event as an argument of check_o does not lower yet"),
    ),
    "a default as an argument of a host function": (
        """entity Item:
    id: int identity
    owner: Owner = owners[1]
state owners: set[Owner]
state items: set[Item]
    invariant:
        check_o(Item(id: 1).owner)
describe Server:
    host check_o(o: Owner): bool
""",
        (18, "a record after the event as an argument of check_o does not lower yet"),
    ),
    "a default that is refused on the state after": (
        """state owners: set[Owner]
describe Server:
    host check_o(o: Owner): bool
struct Box:
    ok: bool = exists owners[1] and check_o(owners[1])
entity Item:
    id: int identity
state items: set[Item]
    invariant:
        Box().ok
""",
        (16, "a record after the event as an argument of check_o does not lower yet"),
    ),
}
# A host value that names a record of an entity that two states hold, stated as a record: refused at the line that states it.
TWO_STATES = """describe Sides
codes:
    denied  blocked
contract p
    actors: staff
    default deny: denied
    events: go
entity Item:
    id: int identity
    n: int
state items: set[Item]
state other: set[Item]
describe Server:
    host cur: Item
event go() by staff:
    ensures:
        after.other[1] == cur
        exists before.items[2147483648]
"""
# A record of the response that a line reads through a field of a record that it builds is a reference to it, and no copy.
THROUGH = (
    SIDES_HEAD
    + """entity Item:
    id: int identity
    owner: Owner
state owners: set[Owner]
state items: set[Item]
event go() by staff:
    returns:
        out: Owner
    requires:
        exists before.owners[1]  else denied
    ensures:
        Item(id: 1, owner: out).owner == before.owners[1]
"""
)


# A definition whose body binds the name that the line around its call binds: each reads its own.
CAPTURED = """describe Captured
codes:
    denied  blocked
contract p
    actors: staff
    default deny: denied
    events: go
entity Item:
    id: int identity
    n: int
    tags: list[text]
state items: set[Item]
let matching(y: Item) = {x in items where x.n == y.n}
let tags_for(y: Item) = (if some(x in items where x.id != y.id and x.n == y.n) then items[1] else y).tags
describe Server:
    action ping(a: int, b: int)
    action tell(a: int, t: text)
event go() by staff:
    requires:
        exists before.items[1]  else denied
    effects:
        all x in before.items:
            all z in matching(x):
                ping(x.id, z.id)
        all x in before.items:
            all t in tags_for(x) ?? []:
                tell(x.id, t)
"""


# A record field of the response that the event computes: a line reads a copy of the record, which `==` compares by its fields.
COPIED = """describe Copied
codes:
    denied  blocked
contract p
    actors: staff
    default deny: denied
    events: go
entity Seal:
    code: text identity
state seals: set[Seal]
describe Source:
    host current: Seal
event go() by staff:
    returns:
        RETURNED
    ensures:
        after.seals["s"] == Seal(code: "s")
        exists after.seals["s"] and LINE
"""
# A field that no snapshot gives a value, and what a line builds on it: such a value refuses no line, as it gives no record.
GONE_VALUES = """describe Gone
codes:
    denied  blocked
contract p
    actors: staff
    default deny: denied
    events: go
entity Owner:
    id: int identity
entity Item:
    id: int identity
    owner: Owner?
entity Bag:
    id: int identity
    tags: set[text]
state owners: set[Owner]
state items: set[Item]
state bags: set[Bag]
describe Source:
    host ok(o: Owner?): bool
struct Slot:
    item: Item?
    owner: Owner?
    bag: Bag?
struct Holder:
    owner: Owner? = Slot().owner
event go(flag: bool) by staff:
    let b = Slot().item
    let g = Slot().bag
    ensures:
        after.owners == before.owners
        after.items == before.items
        LINE
"""
GONE_LINES = [
    "exists Holder(owner: after.owners[1]).owner",
    "when exists g:\n            after.bags == {g}",
    "when exists g:\n            after.bags == {g with (id: 1)}",
    "when exists b and exists before.items[1]:\n            exists (if flag then (before.items[1] with (owner: after.owners[1])) else (b with (owner: before.owners[1]))).owner",
]


class Sides(unittest.TestCase):
    def said(self, text: str, snapshot: dict | None = None) -> tuple[int, str] | str:
        """What Vard says of the event `go` of a model: the line and the message of the refusal, or the answer of a run."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.vard")
            path.write_text(text)
            try:
                schema = Schema(application.load(str(path)))
                decl, file = schema.event("go")
                program = event_of(schema, "go", True)
            except CompileError as refused:
                return refused.line, refused.message.removeprefix("event go: ")
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot or {}, program.hosts, True
            )
            tables = program.answer(rows, None)
            return tables["transition"][0][0]

    def test_a_default_reads_the_state_that_its_line_stands_on(self):
        owner = {"ok": True, "tags": []}
        snapshot = {
            "state": {"owners": {}, "items": {}},
            "after": {"owners": {"1": owner}, "items": {}},
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        for name, (body, said) in SIDES.items():
            with self.subTest(name):
                text = SIDES_HEAD + body + SIDES_EVENT
                given = snapshot if isinstance(said, str) else None
                if given is not None and "state items" not in body:
                    given = {k: v for k, v in snapshot.items()}
                    given["state"] = {"owners": {}}
                    given["after"] = {"owners": {"1": owner}}
                self.assertEqual(self.said(text, given), said)

    def test_a_definition_reads_its_own_names_under_an_all_of_the_effects(self):
        state = {
            "items": {
                "1": {"n": 10, "tags": ["a"]},
                "2": {"n": 10, "tags": ["b"]},
                "3": {"n": 20, "tags": ["c"]},
            }
        }
        snapshot = {
            "state": state,
            "after": state,
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.vard")
            path.write_text(CAPTURED)
            schema = Schema(application.load(str(path)))
            decl, file = schema.event("go")
            program = event_of(schema, "go", True)
            rows = app_snapshot.to_relations(
                schema, decl, file, snapshot, program.hosts, True
            )
            tables = program.answer(rows, None)
        calls = sorted(c.split(" ", 1)[1] for c in said(tables))
        pings = ["ping(1, 1)", "ping(1, 2)", "ping(2, 1)", "ping(2, 2)", "ping(3, 3)"]
        self.assertEqual(calls, [*pings, "tell(1, a)", "tell(2, a)", "tell(3, c)"])

    def test_a_record_field_of_the_response_that_the_event_computes_is_a_copy(self):
        snapshot = {
            "state": {"seals": {}},
            "after": {"seals": {"s": {}}},
            "host": {"current": "s"},
            "response": {"out": {"code": "s"}},
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        cases = [
            (
                'out: Seal? = after.seals["s"]',
                "exists out and out == current",
                "conforms",
            ),
            (
                'out: Seal? = after.seals["s"]',
                "exists out and out != current",
                "mismatch",
            ),
            ("out: Seal = current", 'out == after.seals["s"]', "conforms"),
        ]
        for returned, line, said in cases:
            with self.subTest(returned, line=line):
                text = COPIED.replace("RETURNED", returned).replace("LINE", line)
                self.assertEqual(self.said(text, snapshot), said)

    def test_a_value_that_no_snapshot_gives_refuses_no_line(self):
        attempt = {"actor": "staff", "event": "go", "args": {"flag": True}}
        state = {"owners": {"1": {}}, "items": {"1": {"owner": 1}}, "bags": {}}
        snapshot = {
            "state": state,
            "after": state,
            "host": {"ok": [[1, True]]},
            "attempt": attempt,
        }
        for line in GONE_LINES:
            with self.subTest(line):
                text = GONE_VALUES.replace("LINE", line)
                given = dict(snapshot)
                if "ok(" not in line:
                    del given["host"]
                self.assertEqual(self.said(text, given), "conforms")

    def test_a_default_that_names_a_host_value_stands_before_the_event(self):
        # The default of the built value names a host value, whatever state the invariant is read on.
        body = """describe Server:
    host current: Owner
    host check_o(o: Owner): bool
struct Inner:
    owner: Owner = current
struct Outer:
    owner: Owner = Inner().owner
state owners: set[Owner]
    invariant:
        check_o(Outer().owner)
"""
        owner = {"ok": True, "tags": []}
        snapshot = {
            "state": {"owners": {"1": owner}},
            "after": {"owners": {"1": owner}},
            "host": {"current": 1, "check_o": [[1, True]]},
            "attempt": {"actor": "staff", "event": "go", "args": {}},
        }
        text = SIDES_HEAD + body + SIDES_EVENT
        self.assertEqual(self.said(text, snapshot), "conforms")

    def test_vard_check_refuses_a_host_record_of_two_states(self):
        # A reference points into one state (§4.4), and two hold Item records.
        line, message = self.said(TWO_STATES)
        self.assertEqual(line, 14)
        self.assertIn("host value cur refers to a record of Item", message)

    def test_a_record_of_the_response_through_a_field_is_a_reference(self):
        owner = {"ok": True, "tags": ["t"]}
        state = {"owners": {"1": owner}, "items": {}}
        snapshot = {
            "state": state,
            "after": state,
            "attempt": {"actor": "staff", "event": "go", "args": {}},
            "response": {"out": {"id": 1, **owner}},
        }
        self.assertEqual(self.said(THROUGH, snapshot), "conforms")
        other = {"out": {"id": 1, "ok": False, "tags": ["t"]}}
        self.assertEqual(self.said(THROUGH, snapshot | {"response": other}), "mismatch")


INTS = ROOT / "tests/scenarios/model_ints.vard"
MOST = 2147483647  # the largest number of an `int`
# The cases of a number that is given to an `int` (docs/language-reference.md §5.4): the event, its arguments, the state after the event where the case checks one, the answer, and the line of the evaluation error where the number is beyond 32 bits.
INT_CASES: list[tuple[str, dict, dict | None, tuple, int | None]] = [
    ("to_parameter", {"value": MOST}, None, ("error", "evaluation"), 30),
    ("to_parameter", {"value": 5}, None, ("admitted", "none"), None),
    ("to_field", {"value": MOST}, {"items": {"1": {"n": 1}}}, ("error",), 36),
    ("to_field", {"value": 5}, {"items": {"1": {"n": 6}}}, ("conforms",), None),
    ("to_code", {"value": MOST}, None, ("error", "evaluation"), 40),
    ("to_code", {"value": 5}, None, ("blocked", "counted"), None),
    ("to_default", {"value": 2}, {"wides": {"2": {"n": 1}}}, ("error",), 46),
    ("written", {}, None, ("error", "evaluation"), 50),
    # A number that a line computes as the key of a record: the record, no record, and a number beyond 32 bits.
    ("nested", {"value": 0}, None, ("admitted", "none"), None),
    ("nested", {"value": 5}, None, ("blocked", "bad"), None),
    ("nested", {"value": MOST}, None, ("error", "evaluation"), 64),
    ("keyed", {"value": 1}, None, ("admitted", "none"), None),
    ("keyed", {"value": 2}, None, ("blocked", "bad"), None),
    ("summed", {"value": -1}, None, ("admitted", "none"), None),
    ("summed", {"value": MOST}, None, ("error", "evaluation"), 80),
]


class Ints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(str(INTS)))

    def run_case(self, event: str, args: dict, after: dict | None) -> dict:
        """The tables of a case."""
        decl, file = self.schema.event(event)
        checked = after is not None
        program = event_of(self.schema, event, checked)
        state = {"items": {"1": {"n": 1}}, "wides": {}}
        snap: dict = {
            "state": state,
            "attempt": {"event": event, "actor": "staff", "args": args},
        }
        if after is not None:
            snap |= {"after": state | after, "response": {}}
        rows = app_snapshot.to_relations(
            self.schema, decl, file, snap, program.hosts, checked
        )
        return program.answer(rows, None)

    def test_a_number_beyond_32_bits_that_is_given_to_an_int_is_an_evaluation_error(
        self,
    ):
        for event, args, after, said, line in INT_CASES:
            with self.subTest(event, args=args):
                tables = self.run_case(event, args, after)
                table = "outcome" if after is None else "transition"
                self.assertEqual([row[: len(said)] for row in tables[table]], [said])
                errors = tables["eval_error" if after is None else "post_error"]
                self.assertEqual(
                    [line_of(site) for (site,) in errors],
                    [] if line is None else [line],
                )

    def test_a_key_that_may_have_decimal_places_is_refused(self):
        # A whole number that a line computes is the key of a record, and a number that may have decimal places is none.
        refused = "a number that may have decimal places as the key of an int does not lower yet"
        for event, said in (
            ("nested", None),
            ("keyed", None),
            ("chosen", None),
            ("halved", refused),
        ):
            with self.subTest(event):
                try:
                    event_of(self.schema, event)
                except CompileError as stopped:
                    self.assertEqual(stopped.message, f"event {event}: {said}")
                else:
                    self.assertIsNone(said)

    def test_a_model_step_has_the_evaluation_error(self):
        asked = {
            "state": {"items": {"1": {"n": 1}}, "wides": {}},
            "attempt": {"event": "to_field", "actor": "staff", "args": {"value": MOST}},
            "response": {},
        }
        found = Steps(self.schema).step(asked)
        self.assertIsNone(found.after)


REACHED = ROOT / "tests/scenarios/model_reached.vard"
ONE_ITEM = {"items": {"1": {"n": 1, "tags": [], "paths": []}}}
NO_ITEM: dict = {"items": {}}
WITH_PATHS = {"items": {"2": {"n": 1, "tags": [], "paths": ["a"]}}}
VALUED = {"a": False, "b": True, "c": False, "s": "12"}
# The cases of the probe: the event, its arguments, the state, the response, and what Vard says of the state after the event, which is the state before: the answer, and the line of a mismatch or of an evaluation error.
REACHED_CASES: list[tuple[str, dict, dict, dict, tuple[str, int | None]]] = [
    # A list field that a complete input gives a value that a constructor builds.
    ("whole", {"w": {"n": 1, "paths": ["a"]}}, WITH_PATHS, {}, ("conforms", None)),
    ("whole", {"w": {"n": 1, "paths": []}}, WITH_PATHS, {}, ("mismatch", 56)),
    # A set field of what `??` gives, where its left side builds a value on a patch that is absent.
    ("cleared", {}, NO_ITEM, {}, ("conforms", None)),
    ("cleared", {"p": {"n": 3}}, NO_ITEM, {}, ("conforms", None)),
    # An optional field of the response that the event computes, and that the response lacks.
    ("lacks", {}, ONE_ITEM, {}, ("mismatch", 37)),
    ("lacks", {}, ONE_ITEM, {"total": 1}, ("conforms", None)),
    ("lacks", {}, NO_ITEM, {}, ("conforms", None)),
    # An evaluation error of the `where` of an `all` of the effects, and of the `when` of an effect.
    ("ranged", {"d": 0}, ONE_ITEM, {}, ("error", 41)),
    ("ranged", {"d": 1}, ONE_ITEM, {}, ("conforms", None)),
    ("told", {"d": 0}, NO_ITEM, {}, ("error", 46)),
    ("told", {"d": 1}, NO_ITEM, {}, ("conforms", None)),
    # The refinement of a field of an item of a list in the response.
    ("rowed", {}, NO_ITEM, {"rows": [{"name": "x", "n": 0}]}, ("error", 16)),
    ("rowed", {}, NO_ITEM, {"rows": [{"name": "x", "n": 20}]}, ("mismatch", 16)),
    ("rowed", {}, NO_ITEM, {"rows": [{"name": "x", "n": 2}]}, ("conforms", None)),
    # A condition that a line reads as a value: `not`, `== {}`, `actor is`, and `made_of` through a definition.
    ("valued", VALUED, NO_ITEM, {}, ("conforms", None)),
    ("valued", VALUED | {"a": True}, NO_ITEM, {}, ("mismatch", 62)),
    ("valued", VALUED, ONE_ITEM, {}, ("mismatch", 63)),
    ("valued", VALUED | {"c": True}, NO_ITEM, {}, ("mismatch", 64)),
    ("valued", VALUED | {"s": "x"}, NO_ITEM, {}, ("mismatch", 65)),
]


class Reached(unittest.TestCase):
    def test_each_case_is_checked_as_it_states(self):
        schema = Schema(application.load(str(REACHED)))
        for event, args, state, response, said in REACHED_CASES:
            with self.subTest(event, args=args, response=response):
                decl, file = schema.event(event)
                program = event_of(schema, event, True)
                snapshot = {
                    "state": state,
                    "after": state,
                    "attempt": {"event": event, "actor": "staff", "args": args},
                    "response": response,
                }
                rows = app_snapshot.to_relations(
                    schema, decl, file, snapshot, program.hosts, True
                )
                found = sorted(program.answer(rows, None)["transition"])
                lines = [line_of(site) for _, site in found if site != "none"]
                answer = (found[0][0], lines[0] if lines else None)
                self.assertEqual((answer, len(found)), (said, 1))


class Arithmetic(unittest.TestCase):
    def test_a_number_has_no_limit_of_a_representation(self):
        large = Fraction(10**30)
        self.assertEqual(app_evaluator._arith("*", large, large), 10**60)
        self.assertEqual(app_evaluator._round(Fraction(1), 39), 1)

    def test_a_half_rounds_away_from_zero(self):
        for value, count, rounded in (
            ("2.345", 2, "2.35"),
            ("-2.345", 2, "-2.35"),
            ("2.344", 2, "2.34"),
            ("2/3", 2, "0.67"),
            ("0.5", 0, "1"),
            ("-0.5", 0, "-1"),
            ("-1.5", 0, "-2"),
            ("-0.4", 0, "0"),
        ):
            with self.subTest(value=value, count=count):
                found = app_evaluator._round(Fraction(value), count)
                self.assertEqual(found, Fraction(rounded))

    def test_a_number_fits_a_decimal_without_integer_digits(self):
        sort = Sort("decimal", precision=2, scale=2)
        self.assertTrue(app_evaluator._fits(Fraction("0.99"), sort))
        self.assertTrue(app_evaluator._fits(Fraction("-0.99"), sort))
        self.assertFalse(app_evaluator._fits(Fraction(5), sort))
        self.assertFalse(app_evaluator._fits(Fraction("1.50"), sort))
        self.assertFalse(app_evaluator._fits(Fraction("0.999"), sort))

    def test_a_fraction_that_repeats_is_exact(self):
        third = app_evaluator._arith("/", Fraction(1), Fraction(3))
        self.assertEqual(app_evaluator._arith("*", third, Fraction(3)), 1)
        self.assertEqual(
            app_evaluator._arith("+", third, Fraction(-2, 3)), Fraction(-1, 3)
        )
        self.assertEqual(app_evaluator._round(Fraction(-2, 3), 2), Fraction("-0.67"))
        self.assertEqual(app_evaluator._round(Fraction(2, 7), 3), Fraction("0.286"))

    def test_min_and_max_of_two_negative_numbers(self):
        a, b = Fraction(-1), Fraction("-2.345")
        self.assertEqual(app_evaluator._arith("min", a, b), b)
        self.assertEqual(app_evaluator._arith("max", a, b), a)
        self.assertEqual(app_evaluator._arith("min", b, a), b)


class UnicodeOfTheEvaluator(unittest.TestCase):
    def test_a_letter_that_a_later_unicode_adds_is_no_letter(self):
        # U+1C89 is a letter since Unicode 16.0, and the notation reads Unicode 15.1.
        self.assertFalse(app_evaluator.within(RANGES["letters"], "\u1c89"))
        self.assertTrue(app_evaluator.within(RANGES["letters"], "\u1c88"))
        self.assertTrue(app_evaluator.within(RANGES["digits"], "\u0669"))
        self.assertFalse(app_evaluator.within(RANGES["digits"], "a"))


if __name__ == "__main__":
    unittest.main()
