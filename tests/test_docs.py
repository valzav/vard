"""`vard docs`: the documents that the installed packages hold (vard.documents, docs/cli.md)."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from vard import cli, documents

ROOT = Path(__file__).resolve().parent.parent


def run() -> tuple[int, list[str], str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["docs"])
    return code, out.getvalue().splitlines(), err.getvalue()


class Docs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name)
        sys.path.insert(0, str(self.site))
        self.addCleanup(sys.path.remove, str(self.site))

    def install(self, name: str, group: str, *files: str) -> None:
        """Install a package that registers an entry point of the group and holds the
        files. Its module fails when Python runs it."""
        module = name.replace("-", "_")
        for file in (f"{module}/__init__.py", *files):
            path = self.site / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("raise RuntimeError\n" if file.endswith(".py") else "#\n")
        info = self.site / f"{module}-1.dist-info"
        info.mkdir(exist_ok=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: 1\n"
        )
        (info / "entry_points.txt").write_text(f"[{group}]\nx = {module}\n")
        (info / "RECORD").write_text(
            "".join(f"{file},,\n" for file in (f"{module}/__init__.py", *files))
        )

    def test_it_lists_the_documents_of_the_repository_first(self):
        tracked = subprocess.run(
            ["git", "ls-files", "--", "docs/*.md"],
            cwd=ROOT,
            capture_output=True,
            check=True,
            text=True,
        ).stdout.split()
        code, lines, err = run()
        self.assertEqual((code, err), (0, ""))
        own = [Path(line) for line in lines if f"{os.sep}vard{os.sep}docs" in line]
        self.assertEqual(lines[: len(own)], [str(p) for p in own])
        self.assertEqual([f"docs/{p.name}" for p in own], sorted(tracked))
        for path in own:
            with self.subTest(path.name):
                source = ROOT / "docs" / path.name
                self.assertEqual(path.read_bytes(), source.read_bytes())

    def test_the_documents_of_other_packages_follow_by_name(self):
        before = run()[1]
        self.install("vard-b", "vard.commands", "vard_b/docs/b.md", "vard_b/docs/a.md")
        self.install("vard-a", "vard.sources.1", "vard_a/docs/z.md")
        self.install("vard-c", "vard.plugins.2", "vard_c/docs/c.md")
        files = ("vard_a/docs/z.md", "vard_b/docs/a.md", "vard_b/docs/b.md")
        self.assertEqual(
            [line for line in run()[1] if line not in before],
            [str(self.site / file) for file in (*files, "vard_c/docs/c.md")],
        )

    def test_it_lists_no_other_file(self):
        before = run()[1]
        self.install(
            "vard-d",
            "vard.commands",
            "vard_d/README.md",
            "vard_d/docs/data.json",
            "vard_d/docs/deep/more.md",
            "vard_d-1.dist-info/docs/outside.md",
        )
        self.assertEqual(run()[1], before)

    def test_it_lists_no_package_without_a_command_or_a_plugin(self):
        before = run()[1]
        self.install("another", "console_scripts", "another/docs/guide.md")
        self.install("notes", "vard.sources.docs.1", "notes/docs/guide.md")
        self.assertEqual(run()[1], before)

    def test_it_lists_no_file_that_is_not_there(self):
        before = run()[1]
        self.install("vard-e", "vard.commands", "vard_e/docs/guide.md")
        (self.site / "vard_e/docs/guide.md").unlink()
        self.assertEqual(run()[1], before)

    def test_an_installation_without_documents_exits_2(self):
        with mock.patch.object(documents, "documents", return_value=[]):
            code, lines, err = run()
        self.assertEqual((code, lines), (2, []))
        self.assertIn("holds no documents; reinstall Vard", err)


if __name__ == "__main__":
    unittest.main()
