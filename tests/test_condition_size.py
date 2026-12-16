"""`and` over operands that each hold in several ways lowers each such operand to one
helper, so the program of a condition grows by the same rules with each operand. The
condition decides as before, also under the variables of `all`, and an error value in
an operand stays an evaluation error."""

from __future__ import annotations

import itertools
import tempfile
import unittest
from pathlib import Path

from fixtures import tree_nodes

from vard import app_snapshot, application, asked
from vard.prepared import Prepared
from vard.schema import Schema

HEADER = """\
describe Probe
contract probe
    actors: staff
    default deny: denied
    events: go
codes:
    denied blocked
    bad blocked
"""
BOXES = (
    HEADER
    + """\
entity Box:
    id: int identity
    p: int
    q: int
    r: int
    s: int
state boxes: set[Box]
event go() by staff:
    requires:
        all b in before.boxes:
            (b.p > 0 or b.q > 0) and (b.r > 0 or b.s > 0)
        else bad
"""
)
RATIO = (
    HEADER
    + """\
event go(a: int, b: int, c: bool, d: bool, e: bool) by staff:
    requires:
        (a / b > 1 or c) and (d or e)  else bad
"""
)


def pairs(size: int) -> str:
    """A model whose event requires `size` operands of `and`, each one a disjunction
    of two host values."""
    hosts = "".join(
        f"    host a{i}: text?\n    host b{i}: text?\n" for i in range(size)
    )
    line = " and ".join(f"(missing a{i} or missing b{i})" for i in range(size))
    event = f"event go() by staff:\n    requires:\n        {line}  else bad\n"
    return f"{HEADER}describe Environment:\n{hosts}{event}"


def compiled(source: str, transition: bool = False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(source)
        schema = Schema(application.load(str(path)))
        program = asked.event(Prepared(schema), "go", transition=transition)
        return schema, program, *schema.event("go")


def tree(source: str, transition: bool = False) -> list:
    """The nodes of the tree of the event, each once."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(source)
        prepared = Prepared(Schema(application.load(str(path))))
        declared = prepared.schema.event("go")
        if transition:
            return tree_nodes(prepared.transition(*declared))
        return tree_nodes(prepared.admission(*declared))


def decide(source: str, state: dict, host: dict, args: dict) -> list[str]:
    """The codes of the outcome of one attempt."""
    schema, program, event, file = compiled(source)
    attempt = {"actor": "staff", "event": "go", "args": args}
    snap = {"state": state, "host": host, "attempt": attempt}
    rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
    found = program.answer(rows, None)
    return sorted(code for _, code, *_ in found["outcome"])


class ConditionSize(unittest.TestCase):
    def test_each_operand_adds_the_same_rules(self):
        for transition in (False, True):
            sizes = [len(tree(pairs(n), transition)) for n in range(2, 9)]
            growth = {b - a for a, b in itertools.pairwise(sizes)}
            self.assertEqual(len(growth), 1, sizes)

    def test_the_operands_decide_together(self):
        size = 5
        source = pairs(size)
        unset = {f"{x}{i}": None for i in range(size) for x in "ab"}

        def given(*names: str) -> list[str]:
            return decide(source, {}, unset | dict.fromkeys(names, "v"), {})

        self.assertEqual(given(), ["none"])
        self.assertEqual(given(*(f"a{i}" for i in range(size))), ["none"])
        self.assertEqual(given("a0", "b1", "a2", "b3", "a4"), ["none"])
        self.assertEqual(given("a0", "b0"), ["bad"])
        self.assertEqual(given("a3", "b3", "a4"), ["bad"])
        self.assertEqual(given("a4", "b4"), ["bad"])

    def test_the_operands_hold_for_each_record_of_all(self):
        def given(*boxes: tuple[int, int, int, int]) -> list[str]:
            records = {
                str(i): dict(zip("pqrs", box, strict=True))
                for i, box in enumerate(boxes, 1)
            }
            return decide(BOXES, {"boxes": records}, {}, {})

        self.assertEqual(given(), ["none"])
        self.assertEqual(given((1, 0, 0, 1), (0, 1, 1, 0)), ["none"])
        # Each record needs both operands itself: one of another record does not count.
        self.assertEqual(given((1, 0, 0, 0), (0, 0, 0, 1)), ["bad"])
        self.assertEqual(given((1, 1, 1, 1), (0, 0, 1, 1)), ["bad"])
        self.assertEqual(given((1, 1, 1, 1), (1, 1, 0, 0)), ["bad"])

    def test_an_error_value_in_an_operand_is_an_evaluation_error(self):
        def given(b: int, c: bool, d: bool, e: bool) -> list[str]:
            return decide(RATIO, {}, {}, {"a": 6, "b": b, "c": c, "d": d, "e": e})

        self.assertEqual(given(2, False, True, False), ["none"])
        self.assertEqual(given(6, False, True, True), ["bad"])
        self.assertEqual(given(6, True, False, False), ["bad"])
        # `and` and `or` do not short-circuit: the division counts in each case.
        self.assertEqual(given(0, True, True, False), ["evaluation"])
        self.assertEqual(given(0, False, False, False), ["evaluation"])


if __name__ == "__main__":
    unittest.main()
