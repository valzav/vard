"""One way to name a parent's file (docs/language-reference.md §10.1): only
`describe NAME as PARENT from "FILE"` names it. An import of a description binds its
name, as any import does, and makes it no parent."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from vard import application
from vard.parse import CompileError

APP = "describe App\n\nlet a = 1\n"
NAMES_ITS_FILE = (
    '`as App` names the file of the parent: write `describe Use as App from "FILE"`'
)


def found(files: dict[str, str], entry: str) -> list[str]:
    """The problems of a model of these files, checked from entry. The files are
    written by hand: the fixture helper would add a description of its own."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text)
        try:
            model = application.load(str(Path(tmp, entry)))
        except CompileError as e:
            return [f"{e.line}: {e.message}"]
        return [f"{d.line}: {d.message}" for d in application.check(model)]


class OneParentForm(unittest.TestCase):
    def test_an_import_of_a_description_makes_it_no_parent(self):
        files = {
            "app.vard": APP,
            "use.vard": 'from "app.vard" import App\n\ndescribe Use as App\n\nlet u = a\n',
        }
        self.assertEqual(found(files, "use.vard"), [f"3: {NAMES_ITS_FILE}"])

    def test_as_without_from_is_an_error_in_a_block_too(self):
        files = {"app.vard": APP, "use.vard": "describe Use as App:\n    > Prose.\n"}
        self.assertEqual(found(files, "use.vard"), [f"1: {NAMES_ITS_FILE}"])

    def test_a_qualified_parent_gets_no_hint_to_add_from(self):
        files = {"app.vard": APP, "use.vard": "describe Use as Space.App\n"}
        self.assertEqual(
            found(files, "use.vard"),
            ["1: unsupported or invalid syntax: unexpected DOT '.'"],
        )

    def test_from_names_the_parent(self):
        files = {
            "app.vard": APP,
            "use.vard": 'describe Use as App from "app.vard"\n\nlet u = a\n',
        }
        self.assertEqual(found(files, "use.vard"), [])

    def test_an_imported_description_reads_qualified(self):
        files = {
            "app.vard": APP,
            "use.vard": 'from "app.vard" import App\n\ndescribe Use\n\nlet u = App.a\n',
        }
        self.assertEqual(found(files, "use.vard"), [])
        files["use.vard"] = files["use.vard"].replace("App.a", "a")
        self.assertEqual(found(files, "use.vard"), ["5: `a` is not in scope"])


class ParentName(unittest.TestCase):
    """A file declares no name that its chain has (§10.1), the parent's own name
    included, whether the parent is its file's first description or a second one."""

    RIVAL = (
        'describe Child as Parent from "base.vard"\n\ndescribe Parent:\n    > Local.\n'
    )
    TAKEN = "1: Parent is supplied by both this file and Parent"

    def test_a_description_of_the_file_cannot_take_a_header_parent_s_name(self):
        files = {
            "base.vard": "describe Parent\n    > Parent.\n",
            "child.vard": self.RIVAL,
        }
        self.assertIn(self.TAKEN, found(files, "child.vard"))

    def test_a_description_of_the_file_cannot_take_a_second_parent_s_name(self):
        base = (
            "describe Base\n\ndescribe Parent:\n    > Parent.\n"
            "    element card:\n        title: text?\n"
        )
        files = {"base.vard": base, "child.vard": self.RIVAL}
        self.assertIn(self.TAKEN, found(files, "child.vard"))
        files["child.vard"] = 'describe Child as Parent from "base.vard"\n'
        self.assertEqual(found(files, "child.vard"), [])


if __name__ == "__main__":
    unittest.main()
