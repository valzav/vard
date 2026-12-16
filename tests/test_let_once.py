"""A `let` name of an event is lowered once for the places that read it, so the
program of an event that checks its steps in order grows by the same rules with each
step. An error value of the name stays an evaluation error at each place that reads
it, and only where that place applies."""

from __future__ import annotations

import itertools
import tempfile
import unittest
from pathlib import Path

from fixtures import tree_nodes

from vard import app_snapshot, app_tree, application, asked
from vard.prepared import Prepared
from vard.schema import Schema

RATIO = """\
describe Probe
contract probe
    actors: staff
    default deny: denied
    events: go
codes:
    denied blocked
    low blocked
    lower blocked
event go(a: int, b: int, c: bool, d: bool) by staff:
    let:
        ratio = a / b
    requires:
        when c:
            ratio > 1  else low
            when d:
                ratio > 2  else lower
"""
# The lines of RATIO that read `ratio`.
OUTER, INNER = 15, 17


def steps(size: int) -> str:
    """A model whose event checks `size` steps in order. Step i passes when at most
    one of a_i and b_i is set, and applies only when every step before it passed:
    its condition is a `let` that reads the `let` of the step before."""
    hosts = "".join(
        f"    host a{i}: text?\n    host b{i}: text?\n" for i in range(size)
    )
    codes = "".join(f"    both_set_{i} blocked\n" for i in range(size))
    lets, lines, indent = "", "", " " * 8
    for i in range(size):
        step = f"(missing a{i} or missing b{i})"
        lets += f"        through_{i} = {step if i == 0 else f'through_{i - 1} and {step}'}\n"
        lines += f"{indent}missing a{i} or missing b{i}  else both_set_{i}\n"
        if i + 1 < size:
            lines += f"{indent}when through_{i}:\n"
            indent += " " * 4
    return (
        "describe Probe\n"
        f"describe Environment:\n{hosts}"
        "contract probe\n    actors: staff\n    default deny: denied\n    events: boot\n"
        f"codes:\n    denied blocked\n{codes}"
        f"event boot() by staff:\n    let:\n{lets}    requires:\n{lines}"
    )


def compiled(source: str, event: str, transition: bool = False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(source)
        schema = Schema(application.load(str(path)))
        program = asked.event(Prepared(schema), event, transition=transition)
        return schema, program, *schema.event(event)


def tree(source: str, event: str, transition: bool = False) -> list:
    """The nodes of the tree of an event, each once."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(source)
        prepared = Prepared(Schema(application.load(str(path))))
        declared = prepared.schema.event(event)
        if transition:
            return tree_nodes(prepared.transition(*declared))
        return tree_nodes(prepared.admission(*declared))


def outcomes(source: str, name: str, host: dict, args: dict) -> list[tuple]:
    """The outcome rows of one attempt: the form, the code, and the line of a site."""
    schema, program, event, file = compiled(source, name)
    attempt = {"actor": "staff", "event": name, "args": args}
    snap = {"state": {}, "host": host, "attempt": attempt}
    rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
    found = program.answer(rows, None)
    return sorted(
        (form, code, int(site.rpartition(":")[2]) if ":" in site else 0)
        for form, code, site, *_ in found["outcome"]
    )


class LetOnce(unittest.TestCase):
    def test_each_step_of_a_chain_adds_the_same_rules(self):
        for transition in (False, True):
            sizes = [len(tree(steps(n), "boot", transition)) for n in range(2, 9)]
            growth = {b - a for a, b in itertools.pairwise(sizes)}
            self.assertEqual(len(growth), 1, sizes)

    def test_a_chain_decides_as_its_steps_state(self):
        size = 6
        source = steps(size)
        unset = {f"{x}{i}": None for i in range(size) for x in "ab"}

        def decide(*both: int) -> list[str]:
            host = unset | {f"{x}{i}": "v" for i in both for x in "ab"}
            return [code for _, code, _ in outcomes(source, "boot", host, {})]

        self.assertEqual(decide(), ["none"])
        self.assertEqual(decide(0), ["both_set_0"])
        self.assertEqual(decide(3), ["both_set_3"])
        # A step after the first that fails does not apply.
        self.assertEqual(decide(3, 4, 5), ["both_set_3"])
        self.assertEqual(decide(size - 1), [f"both_set_{size - 1}"])
        # One value of a step alone passes the step.
        self.assertEqual(
            [c for _, c, _ in outcomes(source, "boot", unset | {"a2": "v"}, {})],
            ["none"],
        )

    def test_an_error_value_is_an_error_at_each_place_that_reads_the_name(self):
        def decide(b: int, c: bool, d: bool) -> list[tuple]:
            return outcomes(RATIO, "go", {}, {"a": 6, "b": b, "c": c, "d": d})

        error = "error", "evaluation"
        self.assertEqual(decide(0, True, True), [(*error, OUTER), (*error, INNER)])
        # The inner line does not apply, so the name is no error there.
        self.assertEqual(decide(0, True, False), [(*error, OUTER)])
        self.assertEqual(decide(0, False, True), [("admitted", "none", 0)])
        self.assertEqual(decide(2, True, True), [("admitted", "none", 0)])
        self.assertEqual(decide(3, True, True), [("blocked", "lower", INNER)])
        self.assertEqual(decide(6, True, True), [("blocked", "low", OUTER)])

    def test_a_name_read_again_keeps_one_computation(self):
        divisions = [
            node
            for node in tree(RATIO, "go")
            if isinstance(node, app_tree.Arith) and node.op == "/"
        ]
        self.assertEqual(len(divisions), 1)


if __name__ == "__main__":
    unittest.main()
