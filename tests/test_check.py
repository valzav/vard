"""`vard check` regressions: declarative scope, retired syntax, labels, and source locations.

Ported from the retired partial lint's tests; each assertion keeps its original meaning.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard.cli import main

EVENT_BODY = "    requires:\n        valid(feature) else blocked"
CONTRACT = """# Example

```contract
contract example
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

entity Feature:
    valid: bool
    note: text
    proof: Proof?

record Proof by spec about Feature:
    valid: bool

events:
    ready(Feature)
    forbidden(Feature)

let valid(feature: Feature) = feature.valid

event ready(feature) by spec:
    requires:
        valid(feature) else blocked

guard for ready(feature):
    requires:
        feature.valid else blocked

never:
    forbidden

report spec:
    sections: "Result"
    empty section: "none"
    status: "blocked"
```
"""
BLOCKS = (
    "event ready(feature) by spec:",
    "guard for ready(feature):",
    "never:",
    "report spec:",
)


class CheckTest(unittest.TestCase):
    def check(self, source: str, comparison: str | None = None):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "contract.md"
            path.write_text(source)
            argv = ["check", str(path)]
            if comparison is not None:
                other = Path(directory) / "datalog.md"
                other.write_text(comparison)
                argv += ["--compare", str(other)]
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(argv)
        return code, out.getvalue(), path

    def test_unlabeled_blocks_and_shared_labels(self):
        code, out, _ = self.check(CONTRACT)
        self.assertEqual(code, 0, out)
        self.assertIn("rule IDs 0", out)
        source = CONTRACT.replace(
            "default deny: blocked", 'default deny: blocked rule "TEST-DENY"'
        )
        for header in BLOCKS:
            source = source.replace(header, header + '\n    rule "TEST-SHARED"')
        code, out, _ = self.check(source)
        self.assertEqual(code, 0, out)
        self.assertIn("rule IDs 2", out)

    def test_never_checks_first_event_with_or_without_label(self):
        for label in ("", '    rule "TEST-NEVER"\n'):
            with self.subTest(label=label):
                source = CONTRACT.replace(
                    "never:\n    forbidden", "never:\n" + label + "    unknown_event"
                )
                code, out, path = self.check(source)
                number = source.splitlines().index("    unknown_event") + 1
                self.assertEqual(code, 1)
                self.assertIn(f"{path}:{number}: never", out)
                self.assertIn("undeclared event unknown_event", out)

    def test_labels_must_be_first(self):
        for header in BLOCKS:
            with self.subTest(header=header):
                lines = CONTRACT.splitlines()
                lines.insert(lines.index(header) + 2, '    rule "TEST-LATE"')
                code, out, _ = self.check("\n".join(lines) + "\n")
                self.assertEqual(code, 1)
                self.assertIn("rule label must be the first body line", out)

    def test_multiple_nested_and_malformed_labels(self):
        for body in (
            '    rule "TEST-FIRST"\n    rule "TEST-SECOND"',
            '    when true:\n        rule "TEST-NESTED"',
            '    rule "bad-id"',
            '    rule "BAD_ID"',
            '    rule ""',
            "    rule TEST-BARE",
        ):
            with self.subTest(body=body):
                code, out, _ = self.check(
                    CONTRACT.replace(EVENT_BODY, body + "\n" + EVENT_BODY)
                )
                self.assertEqual(code, 1, out)
                self.assertRegex(out, "rule label must|invalid rule ID|expected rule")
        for clause in ("default deny", "missing citation"):
            source = CONTRACT.replace(
                f"{clause}: blocked", f'{clause}: blocked rule "bad-id"'
            )
            code, out, _ = self.check(source)
            self.assertEqual(code, 1, out)

    def test_comments_can_precede_label(self):
        body = '    # comment\n\n    rule "TEST-EVENT" # reference\n' + EVENT_BODY
        code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
        self.assertEqual(code, 0, out)

    def test_source_locations_across_fences_and_string_masking(self):
        source = (
            CONTRACT
            + """
Prose between fragments.

```contract
guard for ready(feature):
    requires:
        ghost.valid else blocked
        feature.note == "else not_a_code" else missing_code
```
"""
        )
        code, out, path = self.check(source)
        self.assertEqual(code, 1)
        for name in ("ghost", "missing_code"):
            number = next(
                i for i, line in enumerate(source.splitlines(), 1) if name in line
            )
            self.assertIn(f"{path}:{number}: guard for ready(feature)", out)
        self.assertNotIn("undeclared code not_a_code", out)

    def test_diagnostic_label_and_datalog_comparison(self):
        comparison = '```prolog\nrefuse("ready", "TEST-CHECK") :- true.\n```\n'
        code, out, _ = self.check(CONTRACT, comparison)
        self.assertEqual(code, 1)
        self.assertIn("Datalog rule IDs missing here", out)
        source = CONTRACT.replace(EVENT_BODY, '    rule "TEST-CHECK"\n' + EVENT_BODY)
        code, out, _ = self.check(source, comparison)
        self.assertEqual(code, 0, out)
        code, out, _ = self.check(
            source.replace("valid(feature) else", "ghost.valid else")
        )
        self.assertIn('[rule "TEST-CHECK"]', out)

    def test_names_are_visible_across_sections_in_a_fixed_order(self):
        evidence = "    evidence:\n        proof = feature.proof else blocked"
        bindings = "    let:\n        ok = proof.valid"
        constraint = "    requires:\n        ok else blocked"
        body = f"{evidence}\n{bindings}\n{constraint}"
        code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
        self.assertEqual(code, 0, out)
        for order in (
            (constraint, evidence),
            (evidence, constraint, bindings),
            (evidence, evidence),
        ):
            with self.subTest(order=order):
                code, out, _ = self.check(
                    CONTRACT.replace(EVENT_BODY, "\n".join(order))
                )
                self.assertEqual(code, 1)
                self.assertIn("sections appear at most once, in this order", out)

    def test_bindings_are_lexical_not_shared_between_guards(self):
        source = CONTRACT.replace(
            EVENT_BODY, "    evidence:\n        proof = feature.proof else blocked"
        )
        source = source.replace(
            "        feature.valid else blocked", "        proof.valid else blocked"
        )
        code, out, _ = self.check(source)
        self.assertEqual(code, 1)
        self.assertIn("`proof` is not in scope", out)

    def test_conditional_binding_does_not_escape(self):
        body = """    requires:
        proof.valid else blocked
    when feature.valid:
        evidence:
            proof = feature.proof else blocked
        requires:
            proof.valid else blocked"""
        code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
        self.assertEqual(code, 1)
        self.assertEqual(out.count("`proof` is not in scope"), 1)

    def test_binding_cycles_duplicates_and_missing_fallback(self):
        for body, diagnostic in (
            (
                "    let:\n        a = b\n        b = a",
                "cyclic binding dependency",
            ),
            (
                "    let:\n        a = feature\n        a = feature",
                "duplicate or shadowed binding",
            ),
            (
                "    evidence:\n        proof = feature.proof",
                "evidence needs a missing-record code",
            ),
        ):
            with self.subTest(body=body):
                code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
                self.assertEqual(code, 1)
                self.assertIn(diagnostic, out)

    def test_universal_iterator_scope(self):
        body = """    requires:
        all other: Feature where other.valid:
            valid(other)
        else blocked"""
        code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
        self.assertEqual(code, 0, out)
        code, out, _ = self.check(
            CONTRACT.replace(EVENT_BODY, body + "\n        other.valid else blocked")
        )
        self.assertEqual(code, 1)
        self.assertIn("`other` is not in scope", out)

    def test_outcomes_validate_codes_and_wait_form(self):
        for body, diagnostic in (
            (
                "    outcomes:\n        feature.valid => absent",
                "undeclared code absent",
            ),
            ("    outcomes:\n        feature.valid => wait", "wait lacks form wait"),
            (
                "    outcomes:\n        absent when feature.valid",
                "`CODE when condition` is retired",
            ),
        ):
            code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
            self.assertEqual(code, 1)
            self.assertIn(diagnostic, out)

    def test_subjectless_guard_checks_target(self):
        source = CONTRACT.replace(
            "guard for ready(feature):\n    requires:\n        feature.valid else blocked",
            "guard for ready:\n    requires:\n        true else blocked",
        )
        code, out, _ = self.check(source)
        self.assertEqual(code, 0, out)
        code, out, _ = self.check(source.replace("guard for ready:", "guard for typo:"))
        self.assertEqual(code, 1)
        self.assertIn("guard for undeclared typo", out)

    def test_retired_syntax_is_rejected(self):
        for statement in (
            "use proof = feature.proof else blocked",
            "require feature.valid else blocked",
            "if true:",
            "match feature.valid:",
            "apply old(feature)",
            "set x = true else blocked",
            "ensures:\n        feature.note += feature.note",
            "ensures:\n        feature.note <- feature.note",
            "ensures:\n        feature.note -= feature.note",
        ):
            with self.subTest(statement=statement):
                code, out, _ = self.check(
                    CONTRACT.replace(EVENT_BODY, "    " + statement)
                )
                self.assertEqual(code, 1)
                self.assertIn("retired statement syntax", out)

    def test_unsupported_fence_is_not_success(self):
        code, out, _ = self.check(CONTRACT.replace("```contract", "```vard-experiment"))
        self.assertEqual(code, 1)
        self.assertIn("no contract blocks", out)

    def test_exact_reference_and_representable_claim_checks_remain(self):
        body = "    let:\n        proof = latest(Proof, about: feature)"
        code, out, _ = self.check(CONTRACT.replace(EVENT_BODY, body))
        self.assertEqual(code, 1)
        self.assertIn("bind the referenced record instead", out)
        source = CONTRACT.replace(
            "valid: bool\n\nevents:", 'valid: bool\n    source: "trusted"\n\nevents:'
        )
        body = (
            "    evidence:\n        proof = feature.proof else blocked\n"
            '    requires:\n        proof.source in ["trusted"] else blocked'
        )
        code, out, _ = self.check(source.replace(EVENT_BODY, body))
        self.assertEqual(code, 1)
        self.assertIn("claims it should refuse are not representable", out)


class UnreadableFile(unittest.TestCase):
    """A file that cannot be read is one problem at its line 1, as a file that does not
    parse is, not a crash."""

    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(list(argv))
        return code, out.getvalue()

    def test_check_reports_a_file_that_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "folder.vard")
            folder.mkdir()
            cases = {
                str(Path(tmp, "gone.vard")): "No such file or directory",
                str(Path(tmp, "gone.md")): "No such file or directory",
                str(folder): "Is a directory",
            }
            for path, why in cases.items():
                with self.subTest(path):
                    problem = f"{path}:1: cannot read the file: {why}"
                    code, out = self.run_main("check", path)
                    self.assertEqual((code, out.count("problems: 1\n")), (1, 1), out)
                    self.assertIn(f"   {problem}\n", out)
                    code, out = self.run_main("check", path, "--json")
                    self.assertEqual(code, 1)
                    self.assertEqual(
                        json.loads(out),
                        {
                            "problems": [
                                {
                                    "file": path,
                                    "line": 1,
                                    "message": problem.split(": ", 1)[1],
                                }
                            ],
                            "planned": [],
                        },
                    )

    def test_another_command_exits_2_with_the_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "gone.vard"))
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = main(["requirements", path])
            self.assertEqual(code, 2)
            self.assertEqual(
                err.getvalue(),
                f"vard: {path}:1: cannot read the file: No such file or directory\n",
            )


if __name__ == "__main__":
    unittest.main()
