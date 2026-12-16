"""A text with more characters than the `text(N)` of the field or the parameter that a line gives it to is an evaluation error where it is read (docs/language-reference.md §4.4, §5.4), as a number that does not fit its `decimal(p, s)` is: a field of a record, a field of the response, a parameter of a definition, an item of a list parameter, and an argument of an effect."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: store, answer, pay, one, many

codes:
    denied blocked
    bad blocked

type Initial: text(1)

entity Box:
    id: int identity
    code: text(1)

state boxes: set[Box]

describe Sink:
    action mark(c: Initial)

let first(x: Initial) = x
let firsts(xs: list[Initial]) = count(xs)

event store(y: text) by staff:
    ensures:
        after.boxes[1] == Box(id: 1, code: y)

event answer(y: text) by staff:
    returns:
        out: Initial = y

event pay(y: text) by staff:
    effects:
        mark(y)

event one(y: text) by staff:
    requires:
        first(y) != ""  else bad

event many(ys: list[text]) by staff:
    requires:
        firsts(ys) > 0  else bad
"""

# The line of each event that reads the text: the line that gives it to its field or parameter.
SITES = {"store": 28, "answer": 32, "pay": 36, "one": 40, "many": 44}


class TextBounds(ProjectCase):
    def run_model(
        self, command: str, event: str, args: dict, extra: dict
    ) -> tuple[int, str]:
        attempt = {"actor": "staff", "event": event, "args": args}
        snapshot = {"state": {"boxes": {}}, "host": {}, "attempt": attempt} | extra
        files = {"root.vard": MODEL, "s.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "s.json")
        return code, (out + err).strip()

    def test_a_line_that_gives_a_longer_text_has_an_evaluation_error(self):
        after = {"after": {"boxes": {}}, "response": {}, "effects": []}
        for event, command in (
            ("store", "verify"),
            ("answer", "verify"),
            ("pay", "verify"),
            ("one", "decide"),
            ("many", "decide"),
        ):
            with self.subTest(event=event):
                args = {"ys": ["a", "bc"]} if event == "many" else {"y": "ab"}
                extra = after if command == "verify" else {}
                code, said = self.run_model(command, event, args, extra)
                self.assertEqual(code, 1 if command == "verify" else 2, said)
                self.assertIn(f"an evaluation error at root.vard:{SITES[event]}", said)

    def test_a_text_within_its_bound_has_none(self):
        boxes = {"boxes": {"1": {"code": "é"}}}
        cases = (
            ("store", "verify", {"after": boxes, "response": {}, "effects": []}),
            (
                "answer",
                "verify",
                {"after": {"boxes": {}}, "response": {"out": "é"}, "effects": []},
            ),
            (
                "pay",
                "verify",
                {
                    "after": {"boxes": {}},
                    "response": {},
                    "effects": ['mark("\\u00e9")'],
                },
            ),
            ("one", "decide", {}),
            ("many", "decide", {}),
        )
        for event, command, extra in cases:
            with self.subTest(event=event):
                # One code point is one character, though it takes two bytes.
                args = {"ys": ["a", "é"]} if event == "many" else {"y": "é"}
                code, said = self.run_model(command, event, args, extra)
                self.assertEqual(code, 0, said)


HEADER = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked

type Short: text(1)

let keep(s: Short) = s

"""

# Each model reads the text `y` where a bounded field or parameter takes it: the line that reads it, and the arguments of the attempt.
READS = {
    "a choice whose first part is bounded": (
        'event go(b: bool, a: Short, y: text) by staff:\n    requires:\n        keep(if b then a else y) != ""  else denied\n',
        {"b": False, "a": "a"},
    ),
    "a fallback": (
        'event go(a: Short?, y: text) by staff:\n    requires:\n        keep(a ?? y) != ""  else denied\n',
        {},
    ),
    "an item of a list of lists of a struct's field": (
        "struct Bundle:\n    xs: list[list[Short]]\n\nevent go(ys: list[list[text]]) by staff:\n    requires:\n        count(Bundle(xs: ys).xs) == 1  else denied\n",
        {},
    ),
    "a field that two values of an enum carry with two bounds": (
        'enum Plan:\n    basic:\n        code: text(1)\n    pro:\n        code: text\n\nevent go(p: Plan) by staff:\n    requires:\n        p == "pro"  else denied\n        keep(p.code) != ""  else denied\n',
        {},
    ),
    "the key of a record": (
        "entity Box:\n    code: text(1) identity\n\nstate boxes: set[Box]\n\nevent go(y: text) by staff:\n    requires:\n        missing before.boxes[y]  else denied\n",
        {},
    ),
    "a part of a composite key": (
        "entity Box:\n    code: text(1) identity\n    seq: int identity\n\nstate boxes: set[Box]\n\nevent go(y: text) by staff:\n    requires:\n        missing before.boxes[y, 1]  else denied\n",
        {},
    ),
    "an argument of a host function beside a missing one": (
        "describe Server:\n    host lookup(s: Short, n: int?): bool\n\nevent go(y: text, n: int?) by staff:\n    requires:\n        missing lookup(y, n)  else denied\n",
        {},
    ),
}


class Reads(ProjectCase):
    """Every read that gives a text to a bounded field or parameter checks the text, whatever the order of a choice or a list, and inside an item that is itself a list."""

    def decide(self, body: str, args: dict) -> tuple[int, str]:
        state = {"boxes": [] if "seq:" in body else {}} if "boxes" in body else {}
        host = {"lookup": []} if "lookup" in body else {}
        attempt = {"actor": "staff", "event": "go", "args": args}
        files = {
            "root.vard": HEADER + body,
            "s.json": json.dumps({"state": state, "host": host, "attempt": attempt}),
        }
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "s.json")
        return code, (out + err).strip()

    def test_a_longer_text_is_an_evaluation_error_at_the_line(self):
        for name, (body, args) in READS.items():
            with self.subTest(name):
                lines = (HEADER + body).splitlines()
                site = max(
                    n for n, line in enumerate(lines, 1) if "else denied" in line
                )
                for y, erred in (("ab", True), ("c", False)):
                    given = {"y": y}
                    if "ys:" in body:
                        given = {"ys": [[y]]}
                    elif "Plan" in body:
                        given = {"p": {"pro": {"code": y}}}
                    code, said = self.decide(body, args | given)
                    if erred:
                        self.assertEqual(code, 2, said)
                        self.assertIn(f"an evaluation error at root.vard:{site}", said)
                    else:
                        self.assertNotIn("evaluation error", said)

    def test_each_item_of_a_written_list_is_checked(self):
        body = "describe Sink:\n    action mark(s: Short)\n\nevent go(a: Short, y: text) by staff:\n    effects:\n        all s in [a, y]:\n            mark(s)\n"
        for y, transition, effects in (
            ("ab", "error", []),
            ("b", "conforms", ['mark("a")', 'mark("b")']),
        ):
            with self.subTest(y=y):
                attempt = {"actor": "staff", "event": "go", "args": {"a": "a", "y": y}}
                snapshot = {
                    "state": {},
                    "host": {},
                    "attempt": attempt,
                    "after": {},
                    "response": {},
                }
                files = {"root.vard": HEADER + body, "s.json": json.dumps(snapshot)}
                _code, out, err = self.run_in(
                    files, ".", "verify", "--json", "root.vard", "s.json"
                )
                said = json.loads(out)
                self.assertEqual(
                    (said["transition"], said["effects"]), (transition, effects), err
                )


if __name__ == "__main__":
    unittest.main()
