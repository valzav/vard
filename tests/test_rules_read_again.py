"""A line of the rules of a structure, or a refinement of a field of a struct or of a value of an enum, that reads a value that gives that structure, as a host value of it (docs/language-reference.md §4.6): the value that the line reads holds the rules too, and a line that reads it while its own rules are checked reads it without checking it again."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

HEAD = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    small   blocked

contract probe
    actors: user
    default deny: denied
    events: go

"""

# The rule holds for p where p.x is at least floor.x, and for floor itself.
LINE = """\
struct Point:
    x: int
    requires:
        x != floor.x or x == 0  else small

describe Source:
    host floor: Point
    host p: Point

event go() by user:
    requires:
        p.x < 100  else bad
"""

REFINED = """\
struct Point:
    x: int where value >= floor.x else small

describe Source:
    host floor: Point
    host p: Point

event go() by user:
    requires:
        p.x < 100  else bad
"""

ARGUMENT = """\
struct Point:
    x: int
    requires:
        x >= floor.x  else small

describe Source:
    host floor: Point

event go(q: Point) by user:
    requires:
        q.x < 100  else bad
"""

ENUM = """\
enum Plan:
    free
    paid:
        seats: int where value >= least or base == "free" else small

describe Source:
    host least: int
    host base: Plan
    host plan: Plan

event go() by user:
    requires:
        plan != "free"  else bad
"""


class ReadAgain(ProjectCase):
    def decide(self, body: str, host: dict, **args: object) -> str:
        snapshot = {
            "state": {},
            "host": host,
            "attempt": {"actor": "user", "event": "go", "args": args},
        }
        files = {"root.vard": HEAD + body, "attempt.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        said = out + err
        if code == 0:
            return "admitted"
        if "could not decide" in said:
            self.assertIn("an evaluation error", said)
            return "error"
        return said.split("refused ", 1)[1].split(" ", 1)[0]

    def test_each_model_runs(self):
        for body in (LINE, REFINED, ARGUMENT, ENUM):
            with self.subTest(body=body.splitlines()[0]):
                code, out, err = self.run_in(
                    {"root.vard": HEAD + body}, ".", "check", "root.vard"
                )
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("cannot run yet", out)

    def test_a_line_of_a_struct(self):
        self.assertEqual(
            self.decide(LINE, {"floor": {"x": 0}, "p": {"x": 5}}), "admitted"
        )
        self.assertEqual(self.decide(LINE, {"floor": {"x": 0}, "p": {"x": 500}}), "bad")
        # p breaks the line.
        self.assertEqual(self.decide(LINE, {"floor": {"x": 5}, "p": {"x": 5}}), "error")
        # floor, which the line of p reads, breaks the line itself.
        self.assertEqual(self.decide(LINE, {"floor": {"x": 3}, "p": {"x": 5}}), "error")

    def test_a_refinement_of_a_field_of_a_struct(self):
        self.assertEqual(
            self.decide(REFINED, {"floor": {"x": 1}, "p": {"x": 5}}), "admitted"
        )
        self.assertEqual(
            self.decide(REFINED, {"floor": {"x": 7}, "p": {"x": 5}}), "error"
        )

    def test_an_argument_of_the_event(self):
        self.assertEqual(
            self.decide(ARGUMENT, {"floor": {"x": 1}}, q={"x": 5}), "admitted"
        )
        self.assertEqual(
            self.decide(ARGUMENT, {"floor": {"x": 7}}, q={"x": 5}), "small"
        )

    def test_a_refinement_of_a_field_of_a_value_of_an_enum(self):
        paid = {"least": 2, "plan": {"paid": {"seats": 3}}}
        self.assertEqual(self.decide(ENUM, paid | {"base": "free"}), "admitted")
        self.assertEqual(
            self.decide(ENUM, paid | {"base": {"paid": {"seats": 5}}}), "admitted"
        )
        # base, which the refinement of plan reads, breaks the refinement itself.
        self.assertEqual(
            self.decide(ENUM, paid | {"base": {"paid": {"seats": 1}}}), "error"
        )
        few = {
            "least": 2,
            "plan": {"paid": {"seats": 1}},
            "base": {"paid": {"seats": 5}},
        }
        self.assertEqual(self.decide(ENUM, few), "error")


# Each structure's rule reads the value of the other: b breaks the rule of B, and a holds the rule of A.
CYCLE = """\
struct A:
    x: int
    requires:
        x >= b.y  else small

struct B:
    y: int
    requires:
        y >= a.x + 1  else small

describe Source:
    host a: A
    host b: B

event go() by user:
    requires:
        b.y > -1000  else bad
        a.x > -1000  else bad
"""

# The rule of a point reads the point before it twice, down to the point 0.
TWICE = """\
struct Point:
    n: int
    requires:
        (if n > 0 then (prev(n - 1).n == n - 1 and prev(n - 1).n >= 0) else n == 0)  else small

describe Source:
    host prev(k: int): Point

event go(k: int) by user:
    requires:
        prev(k).n >= 0  else bad
"""

AMOUNT = """\
describe Source:
    host amount: decimal(5000, 0)

event go() by user:
    requires:
        amount > 0  else bad
"""


def at(body: str, text: str) -> int:
    """The line of the model whose text holds `text`."""
    lines = (HEAD + body).splitlines()
    return next(n for n, line in enumerate(lines, 1) if text in line)


def ring(size: int) -> str:
    """Structures whose rule each reads the value of the next one, the last one the first."""
    parts = [
        f"struct Point{i}:\n    x: int\n    requires:\n        h{(i + 1) % size}.x >= 0  else small\n\n"
        for i in range(size)
    ]
    hosts = "".join(f"    host h{i}: Point{i}\n" for i in range(size))
    event = "\nevent go() by user:\n    requires:\n        h0.x >= 0  else bad\n"
    return "".join(parts) + "describe Source:\n" + hosts + event


class Reads(ProjectCase):
    def decide(self, body: str, host: dict, **args: object) -> dict:
        snapshot = {
            "state": {},
            "host": host,
            "attempt": {"actor": "user", "event": "go", "args": args},
        }
        files = {"root.vard": HEAD + body, "attempt.json": json.dumps(snapshot)}
        _, out, _ = self.run_in(
            files, ".", "decide", "--json", "root.vard", "attempt.json"
        )
        return json.loads(out.strip().splitlines()[-1])

    def test_each_line_that_reads_a_broken_value_errs(self):
        found = self.decide(CYCLE, {"a": {"x": 5}, "b": {"y": 5}})
        lines = [at(CYCLE, "b.y > -1000"), at(CYCLE, "a.x > -1000")]
        self.assertEqual(found["sites"], [f"root.vard:{n}" for n in lines])

    def test_a_value_is_checked_once(self):
        from unittest import mock

        from vard import app_evaluator

        reads = []
        original = app_evaluator._Run.host

        def counted(run, node, env):
            reads.append(node.host.name)
            return original(run, node, env)

        for k in (12, 16):
            reads.clear()
            host = {"prev": [[i, {"n": i}] for i in range(k + 1)]}
            with mock.patch.object(app_evaluator._Run, "host", counted):
                self.assertEqual(self.decide_here(TWICE, host, k=k), "admitted")
            # The event reads prev(k), and the rule of each point above 0 reads the point before it twice: the second read takes the answer of the first.
            self.assertEqual(len(reads), 1 + 2 * k)

    def decide_here(self, body: str, host: dict, **args: object) -> str:
        """The decision of `vard decide`, run in this process."""
        import contextlib
        import io
        import tempfile
        from pathlib import Path

        from vard.cli import main

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "root.vard").write_text(HEAD + body)
            snapshot = {
                "state": {},
                "host": host,
                "attempt": {"actor": "user", "event": "go", "args": args},
            }
            Path(folder, "attempt.json").write_text(json.dumps(snapshot))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(
                    [
                        "decide",
                        "--json",
                        str(Path(folder, "root.vard")),
                        str(Path(folder, "attempt.json")),
                    ]
                )
        return json.loads(out.getvalue().strip().splitlines()[-1])["decision"]

    def test_a_value_without_rules_is_not_written_out(self):
        # A number of more digits than Python writes out as text by default.
        found = self.decide(AMOUNT, {"amount": "9" * 4301})
        self.assertEqual(found["decision"], "admitted")

    def test_a_chain_beyond_the_limit_of_nested_calls(self):
        host = {"prev": [[i, {"n": i}] for i in range(400)]}
        found = self.decide(TWICE, host, k=399)
        self.assertEqual(found["decision"], "error")
        line = at(TWICE, "prev(k).n")
        self.assertTrue(
            found["error"].startswith(
                f"root.vard:{line}: checking the rules of the value of prev passes Python's limit of"
            ),
            found["error"],
        )

    def test_a_ring_of_structures(self):
        self.assertEqual(
            self.decide(ring(3), {f"h{i}": {"x": i} for i in range(3)})["decision"],
            "admitted",
        )
        self.assertEqual(
            self.decide(ring(3), {"h0": {"x": 0}, "h1": {"x": -1}, "h2": {"x": 2}})[
                "decision"
            ],
            "error",
        )
        found = self.decide(ring(200), {f"h{i}": {"x": i} for i in range(200)})
        self.assertIn(
            "the rules of a structure read host values of other structures through too many others",
            found["error"],
        )


if __name__ == "__main__":
    unittest.main()
