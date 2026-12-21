"""The parser table of the package against the parser that Lark builds from the grammar.

The build of the package writes the table (hatch_build.py), and every command reads its parser from it (vard.grammar). The first test reads each tracked source with both parsers and compares what `vard.parse` gives: the model, or the file, the line, and the message of the error. It reads each source whole and cut in half, so that both parsers also report a source that does not parse. The other tests check that `vard.grammar.load` refuses a table that the installation cannot use, and that a command reports such a table as its other errors.
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vard import grammar, parse
from vard.cli import main
from vard.parse import CompileError

ROOT = Path(__file__).resolve().parent.parent
FENCE = re.compile(r"^```vard[ \t]*\n(.*?)^```", re.DOTALL | re.MULTILINE)


def tracked(pattern: str) -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", pattern],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return [ROOT / name for name in sorted(listed.split("\0")) if name]


def sources() -> list[tuple[str, bool, str]]:
    """Each tracked source as its name, whether it is a model, and its text: every `.vard` file, every `vard` fence of a Markdown file, and every Markdown file with a `contract` fence."""
    found = [
        (str(path.relative_to(ROOT)), True, path.read_text(encoding="utf-8"))
        for path in tracked("*.vard")
    ]
    for path in tracked("*.md"):
        name, text = str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")
        if parse.parse_fences(text):
            found.append((name, False, text))
        for fence in FENCE.finditer(text):
            line = text.count("\n", 0, fence.start()) + 1
            found.append((f"{name}:{line}.vard", True, fence.group(1)))
    return found


def read(name: str, model: bool, text: str):
    """What `vard.parse` gives for a source: its model, or the place and the message of the error."""
    try:
        if model:
            return parse.parse_model_file(name, text)
        return parse.parse_text(text, name)
    except CompileError as e:
        return e.file, e.line, e.message


@unittest.skipUnless(shutil.which("git"), "git is not on PATH")
class SameParse(unittest.TestCase):
    def test_the_table_reads_each_source_as_the_built_parser_does(self):
        built = grammar.built()
        errors = 0
        for name, model, whole in sources():
            for part, text in ("whole", whole), ("half", whole[: len(whole) // 2]):
                with self.subTest(name, part=part):
                    loaded = read(name, model, text)
                    with mock.patch.object(parse, "_parser", lambda: built):
                        self.assertEqual(loaded, read(name, model, text))
                    errors += isinstance(loaded, tuple)
        # The half of a source seldom parses, so the errors are compared too.
        self.assertGreater(errors, 0)


def header() -> bytes:
    """The first line of the package's table: its stamp."""
    with (grammar.files("vard") / grammar.TABLE).open("rb") as f:
        return f.readline()


class Refused(unittest.TestCase):
    def refused(self) -> str:
        with self.assertRaises(grammar.TableError) as raised:
            grammar.load()
        self.assertTrue(str(raised.exception).endswith(f": {grammar.REPAIR}"))
        return str(raised.exception)

    def test_a_table_of_another_lark_is_refused(self):
        with mock.patch.object(grammar.lark, "__version__", "0.0.0"):
            message = self.refused()
        self.assertIn("and Lark 0.0.0 is installed", message)

    def other(self, name: str) -> str:
        """The message of a load after one more line in the file that `name` names."""
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp, getattr(grammar, name).name)
            other.write_bytes(getattr(grammar, name).read_bytes() + b"\n")
            with mock.patch.object(grammar, name, other):
                message = self.refused()
        self.assertIn(str(other), message)
        return message

    def test_a_table_of_another_grammar_is_refused(self):
        self.assertIn("from another grammar than", self.other("GRAMMAR"))

    def test_a_table_of_another_text_of_the_module_is_refused(self):
        # The options and the two classes that the table names stand in the module.
        self.assertIn("from another text of", self.other("MODULE"))

    def test_an_installation_without_a_table_is_refused(self):
        with mock.patch.object(grammar, "TABLE", "no.table"):
            message = self.refused()
        self.assertIn("holds no parser table", message)

    def test_a_table_that_was_cut_short_is_refused(self):
        for name, table in (
            ("empty", b""),
            ("no parser", header()),
            ("no stamp", b"{}\n"),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, grammar.TABLE).write_bytes(table)
                with mock.patch.object(grammar, "files", lambda _: Path(tmp)):
                    message = self.refused()
                self.assertIn(f"{Path(tmp, grammar.TABLE)} cannot be read", message)


class Reported(unittest.TestCase):
    """A command reads the table at its first parse, so a table that it cannot use is an error that the command reports, and no crash of Python at its start: a crash exits 1, which a host does not read as a refusal of `vard decide`."""

    def run_with(self, table: bytes | None, *argv: str) -> tuple[int, str, str]:
        """The exit code and the two outputs of a command on a model in a file of its own, in an installation whose table holds `table`, or that has none."""
        out, err = io.StringIO(), io.StringIO()
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(grammar, "files", lambda _: Path(tmp)),
            mock.patch.object(parse, "_parser", grammar.load),
            contextlib.redirect_stderr(err),
            contextlib.redirect_stdout(out),
        ):
            if table is not None:
                Path(tmp, grammar.TABLE).write_bytes(table)
            model, snapshot = Path(tmp, "model.vard"), Path(tmp, "state.json")
            model.write_text("describe Model\n")
            snapshot.write_text("{}")
            code = main([name.format(model=model, snapshot=snapshot) for name in argv])
        return code, out.getvalue(), err.getvalue()

    def test_check_reports_the_table(self):
        # With --json the line of the notation goes to stderr before the error, and stdout stays empty.
        code, out, err = self.run_with(None, "check", "{model}", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(
            err.splitlines()[-1],
            f"vard: this installation of Vard holds no parser table: {grammar.REPAIR}",
        )

    def test_check_reports_a_table_that_was_cut_short(self):
        for name, table in ("empty", b""), ("no parser", header()):
            with self.subTest(name):
                code, out, err = self.run_with(table, "check", "{model}", "--json")
                self.assertEqual((code, out), (2, ""))
                self.assertRegex(
                    err, r"\nvard: Vard's parser table \S+ cannot be read "
                )

    def test_decide_refuses_and_blames_the_table(self):
        for name, table in ("none", None), ("empty", b""):
            with self.subTest(name):
                code, _, err = self.run_with(
                    table, "decide", "{model}", "{snapshot}", "--state"
                )
                self.assertEqual(code, 2)
                self.assertRegex(err, "^vard: refused: could not decide: (this|Vard's)")
                self.assertIn("parser table", err)
                self.assertNotIn("snapshot", err)

    def test_verify_does_not_pass(self):
        # It reports the table as its other failures to check, not as a crash that it caught.
        code, _, err = self.run_with(None, "verify", "{model}", "{snapshot}")
        self.assertEqual(code, 2)
        self.assertIn("this installation of Vard holds no parser table", err)
        self.assertNotIn("TableError", err)

    def test_drive_does_not_pass(self):
        code, _, err = self.run_with(None, "drive", "{model}")
        self.assertEqual(code, 2)
        self.assertIn("this installation of Vard holds no parser table", err)
        self.assertNotIn("TableError", err)


if __name__ == "__main__":
    unittest.main()
