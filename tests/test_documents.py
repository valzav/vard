"""Every example of the documents in docs/ and plugins/ checks.

editors/check.sh parses every fence with the tree-sitter grammar, which checks the shape of a line only. These tests run `vard check` on the fences, so a fence that names an undeclared code, type, or definition fails here.

A `vard` fence is checked as a file of its own, in a copy of examples/shop: a fence that imports `app.vard`, `actions.vard`, or `ui.vard` reads the shop's files. The `contract` fences of a document are excerpts of one contract, and `vard check` reads them together. A fragment that is not meant to check stands in a `text` fence.

The guide for coding agents holds tables that say what each failure asks of the agent. The last tests check that each command of `vard` and each status of a line that they list has a row there. They find a new command by themselves; a new status must be added to their list.
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from vard import drive, model_scenarios
from vard.cli import main
from vard.parse import parse_fences

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "examples/shop"
FENCE = re.compile(r"^```vard[ \t]*\n(.*?)^```", re.DOTALL | re.MULTILINE)
GUIDE = ROOT / "docs/agent-guide.md"
FAILURES = "What each failure asks of you"
# The statuses that a row names, after its command: "a line with the status `A` or `B`".
STATUSES = re.compile(
    r"`vard (\w+)`: a line with the status ((?:`[^`]+`)(?: or `[^`]+`)*)"
)


def documents() -> list[Path]:
    """The tracked Markdown files under docs/ and plugins/, at any depth. Git names them, so an untracked file, such as a plan in the ignored docs/.local, is not checked."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "docs/*.md", "plugins/*.md"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return [ROOT / name for name in sorted(listed.split("\0")) if name]


def check(path: Path) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(["check", str(path)])
    return code, out.getvalue()


@unittest.skipUnless(shutil.which("git"), "git is not on PATH")
class Documents(unittest.TestCase):
    # The rules of a description that a fence declares or imports run too.
    def test_every_vard_fence_checks_beside_the_shop(self):
        fences = [
            (document, text.count("\n", 0, found.start()) + 1, found.group(1))
            for document in documents()
            for text in [document.read_text(encoding="utf-8")]
            for found in FENCE.finditer(text)
        ]
        self.assertTrue(fences, "no vard fence was found in docs/ or plugins/")
        with tempfile.TemporaryDirectory() as tmp:
            shop = Path(tmp, "shop")
            shutil.copytree(SHOP, shop)
            for document, line, source in fences:
                relative = document.relative_to(ROOT)
                place = f"{relative}:{line}"
                with self.subTest(place):
                    stem = re.sub(r"\W", "_", str(relative.with_suffix("")))
                    path = shop / f"{stem}_{line}.vard"
                    path.write_text(source, encoding="utf-8")
                    code, out = check(path)
                    self.assertEqual(code, 0, f"the fence at {place}:\n{out}")

    def test_the_contract_fences_of_each_document_check_as_one_contract(self):
        # The compiler's own reading of a fence decides which documents hold a contract.
        contracts = [
            d for d in documents() if parse_fences(d.read_text(encoding="utf-8"))
        ]
        self.assertTrue(contracts, "no contract fence was found in docs/")
        for document in contracts:
            with self.subTest(str(document.relative_to(ROOT))):
                code, out = check(document)
                self.assertEqual(code, 0, out)


def section(path: Path, heading: str) -> str:
    """The text of a document under `## heading`, up to the next heading of that level."""
    text = path.read_text(encoding="utf-8")
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def failures() -> list[str]:
    """What the agent sees, for each row of the guide's tables of failures: the first cell."""
    cells = [
        line.split("|")[1].strip()
        for line in section(GUIDE, FAILURES).splitlines()
        if line.startswith("| ")
    ]
    return [cell for cell in cells if cell != "You see"]


def commands() -> list[str]:
    """The commands that `vard` takes, as its usage line names them. An installed package may add some of them, but the environment of the tests holds none that does."""
    out = io.StringIO()
    with redirect_stdout(out), contextlib.suppress(SystemExit):
        main(["--help"])
    found = re.search(r"\{([\w,-]+)\}", out.getvalue())
    assert found, out.getvalue()
    return found.group(1).split(",")


class FailureTable(unittest.TestCase):
    """AGENTS.md asks for a row for each new kind of failure. A row counts for a status only where its first cell names it in the words of STATUSES, so a row that names the word for another reason does not stand in for it."""

    def test_each_status_of_a_line_has_a_row(self):
        listed = {
            "scenarios": [model_scenarios.FAILED, model_scenarios.NOT_RUN],
            "drive": [
                model_scenarios.FAILED,
                model_scenarios.NOT_RUN,
                drive.NOT_CHECKED,
                drive.KNOWN,
                drive.PLANNED,
                drive.UNEXPECTED,
            ],
        }
        named = {
            (command, status)
            for cell in failures()
            for command, statuses in STATUSES.findall(cell)
            for status in re.findall(r"`([^`]+)`", statuses)
        }
        for command, statuses in listed.items():
            for status in statuses:
                with self.subTest(command=command, status=status):
                    self.assertIn((command, status), named)

    def test_each_command_has_a_row(self):
        names = commands()
        self.assertIn("check", names)
        seen = " ".join(failures())
        for command in names:
            with self.subTest(command):
                self.assertIn(f"`vard {command}`", seen)


if __name__ == "__main__":
    unittest.main()
