"""Read `WebUI` from the plugin `webui`, as a project that names the plugin does.

tests/test_plugin_sources.py of the repository checks how Vard finds the source of a
plugin, and tests/scenarios/ui-rules.md runs the rules of `WebUI` on the shop example,
which takes `WebUI` from this plugin.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard import cli

SCREENS = """\
from "webui/web_ui.vard" import page, table, button, open

describe Screens
    > The screens of a small application.

entity Item:
    id: int identity
    name: text

state items: set[Item]

page ItemsPage:
    path: "/items"
    title: "Items"
    ItemsTable

table ItemsTable:
    rows: items
    columns:
        name
    order: [name]
    toolbar: button "Home", on_click open HomePage

page HomePage:
    path: "/"
    title: "Home"
    content: []
"""


class Case(unittest.TestCase):
    """Each test runs in a new folder, which is the project's and holds screens.vard."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        Path("screens.vard").write_text(SCREENS)

    def check(self) -> tuple[int, list[str]]:
        """Run `vard check screens.vard`: the exit code and the problems."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["check", "screens.vard"])
        # A problem's line is indented under the count of the problems.
        return code, [
            line.strip() for line in out.getvalue().splitlines() if line[:1] == " "
        ]


class WebUI(Case):
    def test_a_project_that_names_the_plugin_writes_its_screens_with_webui(self):
        Path("vard.toml").write_text("[plugins.webui]\n")
        self.assertEqual(self.check(), (0, []))

    def test_a_project_that_does_not_name_the_plugin_is_told_to(self):
        code, problems = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(
            problems,
            [
                (
                    "screens.vard:1: no file webui/web_ui.vard; the installed plugin "
                    "webui has this file: add [plugins.webui] to the project's "
                    "vard.toml to turn the plugin on"
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
