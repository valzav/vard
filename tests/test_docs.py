"""`vard docs`: the documents that the installed packages hold (vard.documents, docs/cli.md)."""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from vard import cli, documents

DOCS = Path(__file__).parent.parent / "docs"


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
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: 1\n"
        )
        (info / "entry_points.txt").write_text(f"[{group}]\nx = {module}\n")
        (info / "RECORD").write_text(
            "".join(f"{file},,\n" for file in (f"{module}/__init__.py", *files))
        )

    def test_it_lists_each_document_of_the_repository(self):
        code, lines, err = run()
        self.assertEqual((code, err), (0, ""))
        listed = {Path(line).name: Path(line) for line in lines}
        self.assertEqual(sorted(listed), sorted(p.name for p in DOCS.glob("*.md")))
        for name, path in listed.items():
            with self.subTest(name):
                self.assertEqual(path.read_bytes(), (DOCS / name).read_bytes())

    def test_the_documents_of_other_packages_follow(self):
        self.install("vard-b", "vard.commands", "vard_b/docs/b.md", "vard_b/docs/a.md")
        self.install("vard-a", "vard.sources.1", "vard_a/docs/z.md")
        own = documents.documents()[:-3]
        self.assertEqual([p.parent.parent.name for p in own], ["vard"] * len(own))
        site = [str(self.site / f) for f in ("vard_a/docs/z.md", "vard_b/docs/a.md")]
        self.assertEqual(
            run()[1][len(own) :], [*site, str(self.site / "vard_b/docs/b.md")]
        )

    def test_it_lists_no_other_file_and_no_other_package(self):
        before = run()[1]
        self.install(
            "vard-c", "vard.commands", "vard_c/README.md", "vard_c/docs/data.json"
        )
        self.install("another", "console_scripts", "another/docs/guide.md")
        self.assertEqual(run()[1], before)

    def test_an_installation_without_documents_exits_2(self):
        with mock.patch.object(documents, "documents", return_value=[]):
            code, lines, err = run()
        self.assertEqual((code, lines), (2, []))
        self.assertIn("holds no documents; reinstall Vard", err)


if __name__ == "__main__":
    unittest.main()
