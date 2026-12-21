"""Numbers longer than Python reads from text (open items after the shared-core track):
a command reports them instead of printing a traceback. Python reads an integer of at
most `sys.get_int_max_str_digits()` digits from text; the tests set the smallest limit
that Python allows, so they do not depend on the environment."""

from __future__ import annotations

import contextlib
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

from test_project import ProjectCase

from vard import application, compare, db_snapshot, project, scenarios
from vard.parse import CompileError, parse_model_file
from vard.schema import Schema

LIMIT = 640  # the smallest limit that sys.set_int_max_str_digits takes
TOO_LONG = "9" * (LIMIT + 1)
INTEGER = f"an integer literal may have at most {LIMIT} digits"
# TOML reads a hexadecimal, octal, or binary integer of any length; this one has 651
# decimal digits.
LONG = 2**2160
SPELLINGS = (TOO_LONG, hex(LONG), oct(LONG), bin(LONG))

MODEL = """\
describe Probe

codes:
    bad  blocked

entity Item:
    id: int identity

state items: set[Item]
"""
LINE = 11  # the line that the tests add after MODEL


@contextlib.contextmanager
def digit_limit() -> Iterator[None]:
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(LIMIT)
    try:
        yield
    finally:
        sys.set_int_max_str_digits(before)


def error_of(line: str) -> tuple[int, str]:
    with digit_limit():
        try:
            parse_model_file("probe.vard", MODEL + "\n" + line + "\n")
        except CompileError as e:
            return e.line, e.message
    raise AssertionError("no compile error")


class SourceNumbers(unittest.TestCase):
    def test_a_type_parameter_longer_than_python_reads_is_reported(self):
        for written in (f"text({TOO_LONG})", f"decimal({TOO_LONG}, 2)"):
            with self.subTest(written):
                self.assertEqual(error_of(f"type Kept: {written}"), (LINE, INTEGER))
        with self.subTest("scale"):
            self.assertEqual(
                error_of(f"type Kept: decimal(15, {TOO_LONG})"), (LINE, INTEGER)
            )

    def test_a_decimal_literal_longer_than_python_reads_is_reported(self):
        # The digits on both sides of the point count, as one integer.
        longest = "0." + "0" * (LIMIT - 1)
        with digit_limit():
            parse_model_file("probe.vard", MODEL + f"\nlet kept = {longest} < 1\n")
        self.assertEqual(
            error_of(f"let kept = {longest}0 < 1"),
            (LINE, f"a decimal literal may have at most {LIMIT} digits"),
        )


class TomlNumbers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_a_scenario_fence_reports_a_number_python_cannot_read(self):
        path = self.dir / "scenarios.md"
        for written in SPELLINGS:
            # An attempt's argument: the snapshot would write it as decimal text.
            path.write_text(f"```toml\n# base: b\n[attempt.args]\nn = {written}\n```\n")
            with self.subTest(written[:2]):
                with (
                    digit_limit(),
                    self.assertRaises(scenarios.ScenarioError) as caught,
                ):
                    scenarios.load(str(path))
                self.assertIn(
                    f"{path}: invalid TOML fence: Exceeds the limit",
                    str(caught.exception),
                )

    def test_a_project_file_reports_a_number_python_cannot_read(self):
        (self.dir / "probe.vard").write_text(MODEL)
        for written in SPELLINGS:
            (self.dir / "vard.toml").write_text(f"[project]\nn = [{written}]\n")
            with self.subTest(written[:2]):
                with digit_limit(), self.assertRaises(CompileError) as caught:
                    project.find_project(str(self.dir / "probe.vard"))
                self.assertTrue(
                    caught.exception.message.startswith(
                        "vard.toml does not parse: Exceeds"
                    ),
                    caught.exception.message,
                )

    def test_a_snapshot_map_reports_a_number_python_cannot_read(self):
        (self.dir / "probe.vard").write_text(MODEL)
        schema = Schema(application.load(str(self.dir / "probe.vard")))
        path = self.dir / "map.toml"
        for written in SPELLINGS:
            path.write_text(f"[states.items]\nn = {{ m = {written} }}\n")
            with self.subTest(written[:2]):
                with (
                    digit_limit(),
                    self.assertRaises(db_snapshot.SnapshotError) as caught,
                ):
                    db_snapshot.read_map(schema, str(path))
                self.assertTrue(
                    str(caught.exception).startswith(f"{path}: Exceeds the limit")
                )

    def test_a_compare_mapping_reports_a_number_python_cannot_read(self):
        path = self.dir / "mapping.toml"
        for written in SPELLINGS:
            path.write_text(f"n = {written}\n")
            with self.subTest(written[:2]):
                with digit_limit(), self.assertRaises(compare.CompareError) as caught:
                    compare.load_mapping(str(path))
                self.assertTrue(
                    str(caught.exception).startswith(f"{path} is not TOML: Exceeds")
                )


class ScenarioNumbers(ProjectCase):
    """`vard scenarios` reports a number longer than Python reads, in the scenarios of a
    description's rules and in the snapshot of a model's event."""

    def test_a_rule_scenario_reports_a_number_python_cannot_read(self):
        for written in SPELLINGS:
            files = {
                "ui.vard": "describe UI:\n    element page:\n        title: text\n",
                "rules.md": (
                    '```vard\n# base: home\ndescribe Pages as UI from "ui.vard"\n'
                    'page Home:\n    title: "Home"\n```\n\n'
                    '```toml\nname = "Home"\nbase = "home"\nexpect = []\n'
                    f"sites = [{written}]\n```\n"
                ),
            }
            with self.subTest(written[:2]):
                with digit_limit():
                    code, out, err = self.run_in(
                        files, ".", "scenarios", "ui.vard", "rules.md"
                    )
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(
                    err.startswith(
                        "vard: rules.md: invalid TOML fence: Exceeds the limit"
                    ),
                    err,
                )

    def test_a_snapshot_decimal_longer_than_python_reads_is_read(self):
        # Zero, with more places than the limit: a decimal has no limit of size, and the value fits.
        files = {
            "probe.vard": (
                MODEL + "\ncontract probe\n    actors: staff\n    default deny: bad\n"
                "    events: test\n\nevent test(n: decimal(15, 2)) by staff:\n"
                "    requires:\n        n > 0  else bad\n"
            ),
            "cases.md": (
                '```toml\n# base: zero\n[state.items]\n[attempt]\nactor = "staff"\n'
                f'event = "test"\n[attempt.args]\nn = "0.{"0" * LIMIT}"\n```\n\n'
                '```toml\nname = "Zero"\nbase = "zero"\nexpect = "bad"\n```\n'
            ),
        }
        with digit_limit():
            code, out, err = self.run_in(
                files, ".", "scenarios", "probe.vard", "cases.md"
            )
        self.assertEqual((code, err), (0, ""), out)


if __name__ == "__main__":
    unittest.main()
