"""A plan and a graph name a file from the folder of `vard.toml` (docs/cli.md).

The formula is `vard.project.project_file`: resolve both paths, make the file
relative to the folder, and write `/` between the parts. A module that holds a copy
of it fails the test below.
"""

from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path

from vard.project import project_file

ROOT = Path(__file__).resolve().parent.parent
SOURCES = (ROOT / "src/vard", ROOT / "plugins")

# A helper that holds the formula, as a module that names files by itself writes it.
COPY = """
def file(self, path: str) -> str:
    return Path(os.path.relpath(os.path.realpath(path), self.folder)).as_posix()
"""


def resolved_relpaths(source: str) -> int:
    """How many times the source makes a resolved path relative to another:
    `os.path.relpath(os.path.realpath(...), ...)`."""
    return sum(
        isinstance(node, ast.Call)
        and _dotted(node.func) == "os.path.relpath"
        and bool(node.args)
        and isinstance(node.args[0], ast.Call)
        and _dotted(node.args[0].func) == "os.path.realpath"
        for node in ast.walk(ast.parse(source))
    )


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted(node.value)
        return None if parent is None else f"{parent}.{node.attr}"
    return None


def copies() -> dict[str, int]:
    """Each module of the compiler and of the plugins that holds the formula."""
    found = {}
    for root in SOURCES:
        for path in sorted(root.rglob("*.py")):
            count = resolved_relpaths(path.read_text(encoding="utf-8"))
            if count:
                found[path.relative_to(ROOT).as_posix()] = count
    return found


class ProjectFile(unittest.TestCase):
    def test_a_copy_of_the_formula_is_found(self) -> None:
        self.assertEqual(resolved_relpaths(COPY), 1)
        self.assertEqual(resolved_relpaths(COPY + COPY), 2)

    def test_one_module_names_a_file_from_the_project_folder(self) -> None:
        self.assertEqual(
            copies(),
            {"src/vard/project.py": 1},
            "name a file through vard.project.project_file: "
            "os.path.relpath(os.path.realpath(...), ...) is that function, and a "
            "second copy of it drifts",
        )

    def test_a_file_is_named_from_the_project_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "specs" / "ui.vard"
            target.parent.mkdir()
            target.write_text("describe UI\n", encoding="utf-8")
            link = root / "link.vard"
            link.symlink_to(target)
            below = root / "down"
            below.mkdir()
            previous = Path.cwd()
            os.chdir(below)
            try:
                for path, folder in (
                    (target, root),
                    (link, root),
                    (target, root / "specs" / ".."),
                    (Path("..") / "specs" / "ui.vard", Path("..")),
                ):
                    with self.subTest(path=path, folder=folder):
                        self.assertEqual(
                            project_file(str(path), str(folder)), "specs/ui.vard"
                        )
            finally:
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
