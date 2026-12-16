"""A record of a state that a file imports lowers with the fields of its entity, which
another file declares and the file does not import: a name resolves in the file that
declares it, and an imported name that the file never writes is an error
(docs/language-reference.md §10.2). The lowering therefore reads a type's fields in the
file that declares it, never by its name in the file of the line."""

from __future__ import annotations

import unittest

from test_model_scenarios import Case, failed_lines

TOML = """[project]
notation = 1
roots = ["specs/root.vard"]
files = ["specs/**/*.vard"]
"""

ROOT = """describe Root
    > The root.
"""

STORE = """describe Store as Root from "root.vard"
    > Declares the entity and its state.

entity Page:
    path: text identity
    text: text

state pages: set[Page]
"""

EDIT = """from "store.vard" import pages

describe Edit as Root from "root.vard"
    > Rewrites a page that another file declares.

codes:
    page_missing  blocked

contract edit
    actors: committer
    default deny: page_missing
    events: rewrite

event rewrite(path: text, new_text: text) by committer:
    let:
        page = before.pages[path]
    requires:
        exists page  else page_missing
    ensures:
        after.pages[path] == page with (text: new_text)
"""

SCENARIOS = """from "store.vard" import Page, pages

describe EditScenarios as Edit from "edit.vard"
    > Scenarios of the edit.

let home = Page(path: "home.md", text: "Old.")

scenario "A rewrite replaces the text":
    given pages == {home}
    when rewrite(path: "home.md", new_text: "New.") by committer
    then after.pages == {home with (text: "New.")}
"""


def project(edit: str = EDIT) -> dict[str, str]:
    return {
        "vard.toml": TOML,
        "specs/root.vard": ROOT,
        "specs/store.vard": STORE,
        "specs/edit.vard": edit,
        "specs/edit_scenarios.vard": SCENARIOS,
    }


class ImportedRecords(Case):
    def test_the_event_checks_and_lowers(self):
        self.assertEqual(self.problems(project()), (0, []))
        self.assertNotIn("cannot run yet", self.out)

    def test_its_scenario_passes(self):
        code, out = self.scenarios(project())
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 1 of 1 lines pass", out)

    def test_a_wrong_rewrite_fails_its_scenario(self):
        wrong = EDIT.replace("page with (text: new_text)", 'page with (text: "Other.")')
        code, out = self.scenarios(project(wrong))
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out), ['then after.pages == {home with (text: "New.")}']
        )

    def test_a_type_of_the_same_name_in_the_file_of_the_line_is_not_read(self):
        # The file of the event declares its own Page, with other fields; the record of
        # the imported state keeps the fields of the Page that the state holds. The
        # scenarios' file would see both Pages, so this project has none.
        own = EDIT.replace("codes:\n", "struct Page:\n    title: text\n\ncodes:\n")
        files = project(own)
        del files["specs/edit_scenarios.vard"]
        self.assertEqual(self.problems(files), (0, []))
        self.assertNotIn("cannot run yet", self.out)


if __name__ == "__main__":
    unittest.main()
