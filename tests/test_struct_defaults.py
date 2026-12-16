"""A field that holds a struct and has a default (docs/language-reference.md §4.4): a value that a constructor builds without the field, or with the field stated `absent`, holds the default, which a line reads whole, field by field, and in a comparison. The default reads a state that it names alone as the state that the line is judged on."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

HEAD = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: user
    default deny: denied
    events: {events}

entity Item:
    id: int identity
    n: int

state items: set[Item]
    invariant:
        Msg().pair.num != 3

struct Pair:
    num: int
    den: int = 1

struct Msg:
    pair: Pair = Pair(num: count(items))
    note: text?

"""

# Each line reads the default of pair, which counts the records of the state: w is that count where each line holds.
LINES = {
    "num": "Msg().pair.num == w",
    "inner": "Msg().pair.den == 1",
    "whole": "Msg() == Msg(pair: Pair(num: w))",
    "field": "Msg().pair == Pair(num: w, den: 1)",
    "with": '(Msg() with (note: "x")).pair.num == w',
    "absent": "Msg(pair: absent).pair.num == w",
    "differ": 'Msg(note: "y") != Msg(note: "y", pair: Pair(num: w + 1))',
    "exists": "exists Msg().pair",
}

# `later` adds a record to the one of the state before, and `more` two: in `ensures` the default counts the records of the state before, and in the invariant of the state after those of that state.
AFTER = """\
event later(n: int) by user:
    ensures:
        after.items[9] == Item(id: 9, n: 0)
        Msg().pair.num == n

event more() by user:
    ensures:
        after.items[8] == Item(id: 8, n: 0)
        after.items[9] == Item(id: 9, n: 0)
"""


def model() -> str:
    events = "".join(
        f"event {name}(w: int) by user:\n    requires:\n        {line}  else bad\n\n"
        for name, line in LINES.items()
    )
    names = ", ".join([*LINES, "later", "more"])
    return HEAD.format(events=names) + events + AFTER


ONE = {"items": {"1": {"n": 1}}}


class Defaults(ProjectCase):
    def run_on(self, command: str, snapshot: dict) -> dict:
        files = {"root.vard": model(), "s.json": json.dumps(snapshot)}
        _, out, _ = self.run_in(files, ".", command, "--json", "root.vard", "s.json")
        return json.loads(out.strip().splitlines()[-1])

    def test_the_model_runs(self):
        code, out, err = self.run_in({"root.vard": model()}, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cannot run yet", out)

    def test_each_read_of_the_default(self):
        for name in LINES:
            for w in (0, 1, 2):
                with self.subTest(line=name, w=w):
                    attempt = {"actor": "user", "event": name, "args": {"w": w}}
                    found = self.run_on("decide", {"state": ONE, "attempt": attempt})
                    self.assertIsNone(found["error"])
                    holds = (
                        w == 1
                        or name in ("inner", "exists")
                        or (name == "differ" and w != 0)
                    )
                    self.assertEqual(
                        found["decision"], "admitted" if holds else "refused"
                    )

    def test_the_state_that_the_default_reads(self):
        after = {"items": {"1": {"n": 1}, "9": {"n": 0}}}
        for n, result in ((1, "conforms"), (2, "nonconforming")):
            with self.subTest(n=n):
                attempt = {"actor": "user", "event": "later", "args": {"n": n}}
                snapshot = {"state": ONE, "attempt": attempt, "after": after}
                self.assertEqual(self.run_on("verify", snapshot)["result"], result)
        three = {"items": {"1": {"n": 1}, "8": {"n": 0}, "9": {"n": 0}}}
        attempt = {"actor": "user", "event": "more"}
        snapshot = {"state": ONE, "attempt": attempt, "after": three}
        self.assertEqual(self.run_on("verify", snapshot)["result"], "nonconforming")

    def test_a_record_as_a_default_stops(self):
        # A field that refers to a record holds the identity of a record of its state, which a record that the default builds has not.
        text = (
            HEAD.format(events="go").replace(
                "struct Msg:",
                "struct Holder:\n    ref: Item = Item(id: 1, n: 4)\n\nstruct Msg:",
            )
            + "event go() by user:\n    requires:\n        Holder().ref.n == 4  else bad\n"
        )
        _, out, _ = self.run_in({"root.vard": text}, ".", "check", "root.vard")
        self.assertIn("a record that the default of ref builds does not lower yet", out)


SMALL = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: user
    default deny: denied
    events: {events}

"""


class Ways(ProjectCase):
    """What gives the field its default besides a constructor that leaves it out: what the default reads, the state that it reads, and a value that is missing."""

    def decide(self, text: str, command: str, snapshot: dict) -> dict:
        files = {"root.vard": text, "s.json": json.dumps(snapshot)}
        _, out, _ = self.run_in(files, ".", command, "--json", "root.vard", "s.json")
        return json.loads(out.strip().splitlines()[-1])

    def test_a_host_value_that_the_default_reads(self):
        # The snapshot gives the host value that the default reads, so the field of the default is 4 and not the default 3 of `num`.
        text = SMALL.format(events="go") + (
            "struct Pair:\n    num: int = 3\n\n"
            "struct Msg:\n    pair: Pair = Pair(num: number)\n\n"
            "describe Source:\n    host number: int\n\n"
            "event go() by user:\n    requires:\n        Msg().pair.num == 3  else bad\n"
        )
        attempt = {"actor": "user", "event": "go"}
        found = self.decide(
            text, "decide", {"state": {}, "host": {"number": 4}, "attempt": attempt}
        )
        self.assertEqual(found["code"], "bad")

    def test_the_rules_of_the_response_read_the_state_after(self):
        # The event adds the first record, so the default counts one record on the state after, which the item of the response breaks.
        text = SMALL.format(events="go") + (
            "entity Item:\n    id: int identity\n    n: int\n\nstate items: set[Item]\n\n"
            "struct Pair:\n    num: int\n\n"
            "struct Msg:\n    pair: Pair = Pair(num: count(items))\n    k: int = count(items)\n\n"
            "struct Point:\n    n: int\n    requires:\n        n >= Msg().pair.num  else bad\n        n >= Msg().k  else bad\n\n"
            "event go() by user:\n    returns:\n        points: list[Point]\n    ensures:\n        after.items[1] == Item(id: 1, n: 0)\n"
        )
        snapshot = {
            "state": {"items": {}},
            "after": {"items": {"1": {"n": 0}}},
            "attempt": {"actor": "user", "event": "go"},
        }
        for n, result in ((0, "nonconforming"), (1, "conforms")):
            with self.subTest(n=n):
                snapshot["response"] = {"points": [{"n": n}]}
                self.assertEqual(
                    self.decide(text, "verify", snapshot)["result"], result
                )

    def test_a_missing_value_leaves_the_field_to_its_default(self):
        text = SMALL.format(events="go") + (
            "struct Pair:\n    num: int\n\n"
            "struct Msg:\n    pair: Pair = Pair(num: 3)\n\n"
            "event go(c: bool) by user:\n    requires:\n"
            "        Msg(pair: if c then Pair(num: 4) else absent).pair.num == 3  else bad\n"
        )
        for c, decision in ((False, "admitted"), (True, "refused")):
            with self.subTest(c=c):
                attempt = {"actor": "user", "event": "go", "args": {"c": c}}
                found = self.decide(text, "decide", {"state": {}, "attempt": attempt})
                self.assertEqual(found["decision"], decision)

    def test_a_named_field_and_a_patch_read_the_default_alike(self):
        # The default of a field is read beside what a line gives the field, as for a field of a single value, so its evaluation error counts both ways.
        text = SMALL.format(events="named, patched") + (
            "struct Pair:\n    num: int\n\n"
            "struct Msg:\n    pair: Pair = Pair(num: round(1 / 0, 0))\n\n"
            "input Changes: partial Msg[pair]\n\n"
            "event named() by user:\n    requires:\n        Msg(pair: Pair(num: 3)).pair.num == 3  else bad\n\n"
            "event patched() by user:\n    requires:\n        Msg(Changes(pair: Pair(num: 3))).pair.num == 3  else bad\n"
        )
        for event in ("named", "patched"):
            with self.subTest(event=event):
                attempt = {"actor": "user", "event": event}
                found = self.decide(text, "decide", {"state": {}, "attempt": attempt})
                self.assertEqual(found["decision"], "error")

    def test_a_record_after_the_event_through_a_default(self):
        # In an invariant on the state after, the default names the record after the event, which a host function does not take yet.
        text = SMALL.format(events="go") + (
            "entity Item:\n    id: int identity\n    num: int\n\n"
            "state items: set[Item]\n    invariant:\n        missing Msg().pair.ref or accepts(Msg().pair.ref)\n\n"
            "describe Source:\n    host accepts(item: Item): bool\n\n"
            "struct Pair:\n    ref: Item?\n\n"
            "struct Msg:\n    pair: Pair = Pair(ref: items[1])\n\n"
            "event go() by user:\n    ensures:\n        after.items[1] == Item(id: 1, num: 1)\n"
        )
        _, out, _ = self.run_in({"root.vard": text}, ".", "check", "root.vard")
        self.assertIn(
            "a record after the event as an argument of accepts does not lower yet", out
        )

    def test_defaults_that_read_each_other(self):
        text = SMALL.format(events="go") + (
            "struct Pair:\n    num: int = Msg().pair.num\n\n"
            "struct Msg:\n    pair: Pair = Pair()\n\n"
            "event go() by user:\n    requires:\n        Msg().pair.num == 3  else bad\n"
        )
        found = self.decide(
            text, "decide", {"state": {}, "attempt": {"actor": "user", "event": "go"}}
        )
        self.assertEqual(found["decision"], "error")
        self.assertIn("root.vard:", found["error"])
        self.assertIn("passes Python's limit", found["error"])


if __name__ == "__main__":
    unittest.main()
