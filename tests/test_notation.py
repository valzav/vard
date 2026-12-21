"""The notation number of a project, and the other lines of a retired form
(docs/language-reference.md §10.4, src/vard/notation.md)."""

from __future__ import annotations

import unittest

from test_project import ProjectCase

from vard import notation
from vard.notation import CHANGES, NOTATION, problem, read_changes

APP = "describe App\n\nentity Item:\n    id: int identity\n"


def toml(line: str = f"notation = {NOTATION}\n") -> str:
    return f'[project]\n{line}roots = ["app.vard"]\nfiles = ["*.vard"]\n'


class TheList(unittest.TestCase):
    def test_the_sections_are_numbered_from_1_and_the_last_is_the_notation(self):
        self.assertEqual(list(CHANGES), list(range(1, NOTATION + 1)))
        self.assertEqual(NOTATION, max(CHANGES))
        self.assertTrue(all(CHANGES.values()))

    def test_the_introduction_belongs_to_no_number(self):
        self.assertEqual(
            read_changes("# Changes\n\nIntro.\n\n## 1\n\nFirst.\n\n## 2\n\nSecond.\n"),
            {1: "First.", 2: "Second."},
        )

    def test_a_section_out_of_order_is_refused(self):
        for text in (
            "## 2\n\nx\n",
            "## 1\n\nx\n\n## 3\n\ny\n",
            "## one\n\nx\n",
            "# Only\n",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_changes(text)


SAMPLE = {1: "- first", 2: "- second", 3: "- third\n\n- fourth"}


class TheProblem(unittest.TestCase):
    def test_the_current_number_says_nothing(self):
        self.assertIsNone(problem(3, 3, SAMPLE))

    def test_a_lower_number_lists_the_sections_after_it(self):
        found = problem(1, 3, SAMPLE)
        assert found is not None
        self.assertIn("written in notation 1, and this Vard reads notation 3", found)
        self.assertIn("then set `notation = 3`", found)
        self.assertNotIn("first", found)
        self.assertIn(
            "      notation 2:\n        - second\n      notation 3:\n"
            "        - third\n\n        - fourth",
            found,
        )

    def test_no_number_lists_every_section(self):
        found = problem(None, 3, SAMPLE)
        assert found is not None
        self.assertIn("[project] names no notation", found)
        self.assertIn("add `notation = 3`", found)
        for number in (1, 2, 3):
            self.assertIn(f"notation {number}:", found)

    def test_a_higher_number_says_this_vard_is_older(self):
        self.assertEqual(
            problem(4, 3, SAMPLE),
            "the project's files are written in notation 4, and this Vard reads "
            "notation 3, an older one: take a Vard that reads notation 4",
        )


class InAProject(ProjectCase):
    def test_check_prints_the_notation_first(self):
        for argv in (("check",), ("check", "app.vard")):
            with self.subTest(argv=argv):
                code, out, _ = self.run_in(
                    {"vard.toml": toml(), "app.vard": APP}, ".", *argv
                )
                self.assertEqual(code, 0, out)
                self.assertEqual(out.splitlines()[0], f"notation: {NOTATION}")

    def test_a_project_without_the_key_is_a_problem_that_lists_the_changes(self):
        for argv in (("check",), ("check", "app.vard"), ("scenarios",), ("cases",)):
            with self.subTest(argv=argv):
                code, out, err = self.run_in(
                    {"vard.toml": toml(""), "app.vard": APP}, ".", *argv
                )
                self.assertNotEqual(code, 0)
                self.assertIn("vard.toml:1: [project] names no notation", out + err)
                self.assertIn(f"add `notation = {NOTATION}`", out + err)
                self.assertIn(CHANGES[1].splitlines()[0], out + err)

    def test_another_number_is_a_problem(self):
        code, out, _ = self.run_in(
            {"vard.toml": toml(f"notation = {NOTATION + 1}\n"), "app.vard": APP},
            ".",
            "check",
        )
        self.assertEqual(code, 1)
        self.assertIn(f"this Vard reads notation {NOTATION}, an older one", out)

    def test_the_number_is_a_whole_number_from_1(self):
        for value in ('"1"', "0", "-1", "true", "1.0", "[1]"):
            with self.subTest(value=value):
                code, out, _ = self.run_in(
                    {"vard.toml": toml(f"notation = {value}\n"), "app.vard": APP},
                    ".",
                    "check",
                )
                self.assertEqual(code, 1)
                self.assertIn("notation of [project] is a whole number from 1", out)

    def test_a_file_without_a_project_table_needs_no_number(self):
        for files in (
            {"app.vard": APP},
            {"vard.toml": '[sources]\nhq = "../hq"\n', "app.vard": APP},
        ):
            with self.subTest(files=list(files)):
                code, out, _ = self.run_in(files, ".", "check", "app.vard")
                self.assertEqual(code, 0, out)

    def test_the_notation_is_printed_for_a_contract_too(self):
        contract = (
            "```contract\ncontract c\n    actors: a\n    default deny: no\n\n"
            "codes:\n    no blocked\n```\n"
        )
        _, out, _ = self.run_in({"c.md": contract}, ".", "check", "c.md")
        self.assertEqual(out.splitlines()[0], f"notation: {NOTATION}")

    def test_a_contract_in_a_project_meets_its_notation(self):
        contract = (
            "```contract\ncontract c\n    actors: a\n    default deny: no\n\n"
            "codes:\n    no blocked\n```\n"
        )
        for line in ("", f"notation = {NOTATION + 1}\n"):
            files = {"vard.toml": toml(line), "app.vard": APP, "c.md": contract}
            with self.subTest(line=line):
                code, out, _ = self.run_in(files, ".", "check", "c.md")
                self.assertEqual(code, 1, out)
                self.assertIn("   vard.toml:1: ", out)
                code, out, _ = self.run_in(
                    {**files, "s.json": "{}"}, ".", "decide", "c.md", "s.json", "--json"
                )
                self.assertIn('"decision": "error"', out)
                self.assertIn("vard.toml:1: ", out)

    def test_the_module_reads_the_list_beside_it(self):
        self.assertEqual(notation.CHANGES_FILE.name, "notation.md")
        self.assertTrue(notation.CHANGES_FILE.is_file())


MODEL = """\
describe Pages

codes:
    not_permitted  blocked

entity Page:
    path: text identity
    title: text
    n: int

state pages: set[Page]

contract wiki
    actors: user
    default deny: not_permitted
    events: bump, retitle, third

event bump(path: text) by user:
    ensures:
        after.pages[path] == before.pages[path] with n: 1

event retitle(path: text) by user:
    > keep the title with care
    ensures:
        # with x
        after.pages[path] == before.pages[path] with (title: "a with b
            and with c")

event third(path: text) by user:
    ensures:
        after.pages[path] == before.pages[path] with n: 3
"""


class OtherLinesOfARetiredForm(ProjectCase):
    def problem(self, files: dict[str, str], name: str) -> str:
        code, out, _ = self.run_in(files, ".", "check", name)
        self.assertEqual(code, 1, out)
        return out.splitlines()[2].strip()

    def test_a_bare_with_names_the_other_lines_that_hold_one(self):
        self.assertEqual(
            self.problem({"app.vard": MODEL}, "app.vard"),
            "app.vard:20: the items of a `with` stand in parentheses, as in "
            "`r with (patch, field: value)`; 1 more line of this file holds the same "
            "form: 31",
        )

    def test_lines_are_listed_in_order_and_joined_as_a_sentence(self):
        model = MODEL.replace("with (title:", "with title:").replace(
            '"a with b\n            and with c")', '"x"'
        )
        model += "\n    # with y\n"
        found = self.problem({"app.vard": model}, "app.vard")
        self.assertTrue(
            found.endswith("; 2 more lines of this file hold the same form: 26 and 30"),
            found,
        )
        model += "event fourth(path: text) by user:\n    ensures:\n"
        model += "        after.pages[path] == before.pages[path] with n: 4\n"
        found = self.problem(
            {
                "app.vard": model.replace(
                    "bump, retitle, third", "bump, retitle, third, fourth"
                )
            },
            "app.vard",
        )
        self.assertTrue(found.endswith("hold the same form: 26, 30, and 35"), found)

    def test_a_name_with_is_no_operator(self):
        model = (
            "describe App\nstruct R:\n    n: int\n    with: int\n"
            "let old = R(n: 1, with: 2)\n"
            "let altered = old with n: old.with\n"
            "let again = old with n: 3\n"
            "describe UI:\n    element box:\n        with: text?\n"
            'box Example:\n    with: "text"\n'
            "let with = 1\nlet read = old. with\nlet same = with == old.n and true\n"
        )
        self.assertEqual(
            self.problem({"app.vard": model}, "app.vard"),
            "app.vard:6: the items of a `with` stand in parentheses, as in "
            "`r with (patch, field: value)`; 1 more line of this file holds the same "
            "form: 7",
        )

    def test_an_operand_named_as_a_keyword_or_on_the_line_before(self):
        head = "describe App\nstruct R:\n    n: int\nlet base = R(n: 1)\n"
        for tail, listed in (
            (
                (
                    "let state = base\nlet first = state with n: 2\n"
                    "let second = state with n: 3\n"
                ),
                ("; 1 more line of this file holds the same form: 7"),
            ),
            (
                "let first = base with n: 2\nlet second = (base\n    with n: 3)\n",
                "; 1 more line of this file holds the same form: 7",
            ),
            (
                (
                    "let first = base with n: 2\ndescribe UI:\n    element box:\n"
                    "        label: label?\nbox with when true:\n    > A box.\n"
                ),
                "",
            ),
        ):
            with self.subTest(tail=tail):
                found = self.problem({"app.vard": head + tail}, "app.vard")
                self.assertTrue(
                    found.endswith("`r with (patch, field: value)`" + listed), found
                )

    def test_a_form_on_one_line_names_no_other(self):
        model = MODEL.replace("with n: 1", "with (n: 1)")
        found = self.problem({"app.vard": model}, "app.vard")
        self.assertTrue(found.endswith("as in `r with (patch, field: value)`"), found)

    def test_an_import_of_a_file(self):
        found = self.problem(
            {
                "app.vard": 'describe App\n\nimport "a.vard"\n# import "c.vard"\nimport "b.vard"\n'
            },
            "app.vard",
        )
        self.assertTrue(
            found.startswith("app.vard:3: an import names what it adds"), found
        )
        self.assertTrue(
            found.endswith("1 more line of this file holds the same form: 5")
        )

    def test_a_parent_without_its_file(self):
        found = self.problem(
            {"app.vard": "describe App as Base:\n\ndescribe More as Base:\n"},
            "app.vard",
        )
        self.assertTrue(found.startswith("app.vard:1: `as Base` names the file"), found)
        self.assertTrue(
            found.endswith("1 more line of this file holds the same form: 3")
        )

    def test_an_arrow_in_a_contract_names_the_lines_of_its_fences_only(self):
        contract = (
            "# A contract\n\nProse with x <- y here.\n\n```contract\ncontract c\n"
            "    actors: a\n    x <- 1\n```\n\nMore prose, a <- b.\n\n```contract\n"
            "    y <- 2\n```\n"
        )
        found = self.problem({"c.md": contract}, "c.md")
        self.assertEqual(
            found,
            "c.md:8: retired statement syntax; use declarative sections; 1 more line of "
            "this file holds the same form: 14",
        )


if __name__ == "__main__":
    unittest.main()
