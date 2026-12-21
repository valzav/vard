"""`vard cases`, `vard journeys`, and `vard graph` write one kind of answer: the plan
as JSON, to OUTPUT or to stdout, and exit 2 when a file does not check or OUTPUT
cannot be written.

That writing is `vard.cli._write_plan`. A command that holds a copy of it, catching
`project_check.Unchecked` and calling `json.dumps` itself, fails the test below.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parent.parent / "src/vard/cli.py"

# Two commands that each hold the writer, reduced to the two parts that make it the
# writer: the check that fails, and the JSON that is written.
COPIES = """
def _cases(output):
    try:
        found = cases.plan(project.listing_project())
    except project_check.Unchecked as e:
        return 2
    return json.dumps(found, indent=2, ensure_ascii=False) + "\\n"

def _journeys(output):
    try:
        found = journeys.plan(project.listing_project())
    except project_check.Unchecked as e:
        return 2
    return json.dumps(found, indent=2, ensure_ascii=False) + "\\n"
"""


def plan_writers(source: str) -> list[str]:
    """The functions that both catch an unchecked project and write JSON."""
    return [
        node.name
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and _writes_a_plan(node)
    ]


def _writes_a_plan(fn: ast.FunctionDef) -> bool:
    unchecked = dumps = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Attribute) and node.attr == "Unchecked":
            unchecked = True
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "dumps"
        ):
            dumps = True
    return unchecked and dumps


class PlanWriter(unittest.TestCase):
    def test_a_copy_of_the_writer_is_found(self) -> None:
        self.assertEqual(plan_writers(COPIES), ["_cases", "_journeys"])

    def test_one_function_writes_a_plan(self) -> None:
        self.assertEqual(
            plan_writers(CLI.read_text(encoding="utf-8")),
            ["_write_plan"],
            "write the plan through vard.cli._write_plan: a command that catches "
            "project_check.Unchecked and calls json.dumps holds its own copy of the "
            "writer",
        )


if __name__ == "__main__":
    unittest.main()
