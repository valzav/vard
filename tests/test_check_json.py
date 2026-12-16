"""`vard check --json`: stdout holds one JSON object, with the problems and the marks `planned`, and each problem's place and message match its line of the text output (docs/cli.md, vard check)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from vard.cli import main
from vard.notation import NOTATION

ROOT = Path(__file__).resolve().parent.parent
CRM = ROOT / "tests/fixtures/crm"
GATE = ROOT / "examples/release-gate/SKILL.md"
RULE = "board_field_not_in_table"


def run(cwd: Path, *argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    before = os.getcwd()
    os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as e:
                code = int(e.code or 0)
    finally:
        os.chdir(before)
    return code, out.getvalue(), err.getvalue()


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new))


# The rules of the CRM's interface run in a check of a file and of the project.
class CheckJson(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crm = Path(tmp.name, "crm")
        shutil.copytree(CRM, self.crm)

    def check(self, *argv: str, cwd: Path | None = None) -> tuple[int, list[dict]]:
        """Run `vard check --json`, then the same check without it, and require that the
        two agree: one exit code, and the problems of the text output, line by line."""
        place = cwd or self.crm
        code, out, err = run(place, "check", *argv, "--json")
        found = json.loads(out)
        self.assertEqual(list(found), ["problems", "planned"])
        problems, self.planned = found["problems"], found["planned"]
        self.assertIsInstance(problems, list)
        self.assertTrue(err.startswith("notation: "), err)
        self.assertNotIn("problems:", err)
        text_code, text, _ = run(place, "check", *argv)
        self.assertEqual(code, text_code)
        listed = text.split(f"problems: {len(problems)}\n", 1)[1]
        shown = "".join(
            f"   {p['file']}:{p['line']}: {p['message']}\n" for p in problems
        )
        self.assertEqual(listed[: len(shown)], shown)
        marks = "".join(
            f"   {p['file']}:{p['line']}: {p['item']} {p['kind']} "
            + (f'"{p["name"]}"\n' if p["kind"] == "rule" else f"{p['name']}\n")
            for p in self.planned
        )
        if marks:
            self.assertIn(f"planned: {len(self.planned)}\n{marks}problems: ", text)
        else:
            self.assertNotIn("planned:", text)
        self.assertEqual(code, 1 if problems else 0)
        return code, problems

    def test_a_project_without_a_problem_prints_no_problem(self):
        code, out, err = run(self.crm, "check", "--json")
        self.assertEqual((code, json.loads(out)["problems"]), (0, []))
        self.assertIn(f"rules run: CrmScreens {RULE}\n", err)
        self.check()

    def test_a_file_without_a_problem_prints_no_problem(self):
        self.assertEqual(self.check("specs/actions.vard"), (0, []))

    def test_a_contract_without_a_problem_prints_no_problem_and_no_mark(self):
        self.assertEqual(self.check(str(GATE)), (0, []))
        self.assertEqual(self.planned, [])

    def undeclare_a_code(self) -> None:
        replace(
            self.crm / "specs/actions.vard",
            "    customer_missing  ",
            "    customer_gone  ",
        )

    def test_a_file_with_a_problem(self):
        self.undeclare_a_code()
        code, problems = self.check("specs/actions.vard")
        self.assertEqual(code, 1)
        self.assertTrue(problems)
        for problem in problems:
            self.assertEqual(set(problem), {"file", "line", "message"})
            self.assertEqual(problem["file"], "specs/actions.vard")
            self.assertIn("customer_missing", problem["message"])

    def test_a_project_with_a_problem(self):
        self.undeclare_a_code()
        code, problems = self.check()
        self.assertEqual(code, 1)
        self.assertIn("specs/actions.vard", {p["file"] for p in problems})

    def test_a_contract_with_a_problem(self):
        contract = self.crm / "contract.md"
        contract.write_text(
            GATE.read_text().replace("else review_failed(review)", "else gone", 1)
        )
        code, problems = self.check("contract.md")
        self.assertEqual(code, 1)
        self.assertEqual({p["file"] for p in problems}, {"contract.md"})
        self.assertTrue(all("gone" in p["message"] for p in problems), problems)

    def test_a_finding_of_a_rule_carries_its_description_and_code(self):
        replace(self.crm / "specs/ui.vard", "by: stage", "by: id")
        # Its scenario changes the text that the line above removed.
        (self.crm / "specs/ui_scenarios.vard").unlink()
        for argv in (("specs/ui.vard",), ()):
            with self.subTest(argv=argv):
                code, problems = self.check(*argv)
                self.assertEqual(code, 1)
                (finding,) = problems
                self.assertEqual(finding["description"], "CrmScreens")
                self.assertEqual(finding["code"], RULE)
                self.assertEqual(finding["file"], "specs/ui.vard")
                self.assertTrue(finding["message"].startswith(f"CrmScreens {RULE}"))

    def test_a_file_that_does_not_parse_is_one_problem(self):
        (self.crm / "specs/broken.vard").write_text("describe Broken\n\nevent (:\n")
        code, problems = self.check("specs/broken.vard")
        self.assertEqual(code, 1)
        (problem,) = problems
        self.assertEqual(problem["file"], "specs/broken.vard")

    def test_a_vard_toml_that_is_not_valid_is_one_problem(self):
        replace(
            self.crm / "vard.toml",
            f"notation = {NOTATION}",
            f"notation = {NOTATION + 1}",
        )
        for argv in (("specs/actions.vard",), ()):
            with self.subTest(argv=argv):
                code, problems = self.check(*argv)
                self.assertEqual(code, 1)
                (problem,) = problems
                self.assertEqual(Path(problem["file"]).name, "vard.toml")

    def test_a_usage_error_prints_nothing_on_stdout(self):
        code, out, _ = run(self.crm, "check", "--json", "--compare", "x.md")
        self.assertEqual((code, out), (2, ""))


if __name__ == "__main__":
    unittest.main()
