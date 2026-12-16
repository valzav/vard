"""Expressions read one way in contracts, models, and rules (core review of
2026-11-08: decisions 1.5, 3.2, 3.12, 2.8, and 2.10)."""

from __future__ import annotations

import unittest

from test_application import edited
from test_application import problems as model_problems
from test_contracts import probe
from test_language import problems as contract_problems
from test_language import requires
from test_rules import ADMIN, SCREENS, WEB, analyzed, changed

from vard import application
from vard.check import check
from vard.parse import CompileError, parse_text


def model_invariant(condition: str) -> dict[str, str]:
    """The test model with condition in place of the invariant of `orders`."""
    files = edited()
    files["model.vard"] = changed(
        files["model.vard"], "o.terms == Order.terms()", condition
    )
    return files


def probe_problems(line: str) -> list[str]:
    """Problems of the compiler probe's contract with line as its requirement."""
    text = probe(f"event check(item) by agent:\n    requires:\n        {line}\n")
    try:
        return [d.message for d in check(parse_text(text, "probe.md")).diagnostics]
    except CompileError as e:
        return [e.message]


def text_problems(source: str) -> list[str]:
    """Problems of a model of one file, held in memory."""
    try:
        model = application.load("/nonexistent/probe.vard", text=source)
    except CompileError as e:
        return [e.message]
    return [d.message for d in application.check(model)]


def rule_problems(test: unittest.TestCase, rule: str) -> list[str]:
    """Problems of WebUI with rule as the rule of its form."""
    web = changed(
        WEB,
        "            all f in clear_when_empty:\n"
        "                f not in skip_when_empty\n",
        rule,
    )
    try:
        _, diagnostics, _ = analyzed(
            test, SCREENS, "admin.vard", **{"web.vard": web, "admin.vard": ADMIN}
        )
    except CompileError as e:
        return [e.message]
    return [d.message for d in diagnostics]


class MixedLogic(unittest.TestCase):
    """1.5: an `and` and an `or` in one expression need parentheses (§2.11)."""

    MIXED = "needs parentheses"

    def test_a_contract(self):
        for line in (
            'feature.note == "a" or feature.note == "b" and feature.note == "c"',
            'feature.note == "a" and feature.note == "b" or feature.note == "c"',
            'feature.note == "a"\n            or feature.note == "b" and feature.note == "c"',
        ):
            with self.subTest(line):
                found = contract_problems(requires(f"{line} else blocked"))
                self.assertTrue(any(self.MIXED in p for p in found), found)
        for line in (
            'feature.note == "a" or (feature.note == "b" and feature.note == "c")',
            '(feature.note == "a" or feature.note == "b") and feature.note == "c"',
            'feature.note == "a" or feature.note == "b" or feature.note == "c"',
        ):
            with self.subTest(line):
                self.assertEqual(
                    contract_problems(requires(f"{line} else blocked")), []
                )

    def test_a_model(self):
        found = model_problems(
            model_invariant(
                'o.status == "open" or o.status == "closed" and o.total > 0'
            )
        )
        self.assertTrue(any(self.MIXED in p for p in found), found)
        self.assertEqual(
            model_problems(
                model_invariant(
                    'o.status == "open" or (o.status == "closed" and o.total > 0)'
                )
            ),
            [],
        )

    def test_a_rule(self):
        line = (
            "            all f in clear_when_empty:\n"
            "                f not in skip_when_empty or f in skip_when_empty and f in skip_when_empty\n"
        )
        found = rule_problems(self, line)
        self.assertTrue(any(self.MIXED in p for p in found), found)


class NoQuantifier(unittest.TestCase):
    """3.12: `no(...)` is gone; `not some(...)` says the same."""

    def test_a_contract(self):
        line = 'some(t in feature.note where t == "a")'
        self.assertNotEqual(
            contract_problems(
                requires(f"{line.replace('some', 'no', 1)} else blocked")
            ),
            [],
        )

    def test_a_model(self):
        no = "no(p in orders where p.total < 0)"
        self.assertNotEqual(model_problems(model_invariant(no)), [])
        self.assertEqual(
            model_problems(model_invariant(f"not {no.replace('no', 'some', 1)}")), []
        )

    def test_a_rule(self):
        line = "                no(e: field where e.of == f)\n"
        rule = "            all f in clear_when_empty:\n" + line
        self.assertNotEqual(rule_problems(self, rule), [])
        not_some = rule.replace("no(", "not some(")
        self.assertEqual(rule_problems(self, not_some), [])


class Marker(unittest.TestCase):
    """3.2: `p?` marks only an operand of `==`, `in`, `<`, `<=`, `>`, `>=`, or `is`,
    outside `not` (§2.12)."""

    ELSEWHERE = "`?` marks only an operand of"
    NOT = "`?` cannot stand under `not`"
    ABSENCE = "`?` has no meaning under `exists`, `missing`, or `after`"

    def assertFound(self, found: list[str], fragment: str):
        self.assertTrue(
            any(fragment in p for p in found), f"{fragment!r} not in {found}"
        )

    def test_a_contract(self):
        for line in (
            'item.label? == "a"',
            "item.size? > 0",
            "item.size? >= 0",
            "item.size? < 2",
            "item.size? <= 2",
            "item.label? in item.tags",
            '"a" in item.owner.labels?',
            'item.label? == "a" or item.size? > 0',
        ):
            with self.subTest(line):
                self.assertEqual(probe_problems(f"{line} else eq_fails"), [])
        for line, fragment in (
            (
                'item.label? != "b"',
                "`?` cannot mark an operand of `!=`; write `exists item.label and ...` or `missing item.label or ...`",
            ),
            ("item.label? not in item.tags", "`?` cannot mark an operand of `not in`"),
            ('not (item.label? == "a")', self.NOT),
            ('not item.label? == "a"', self.NOT),
            ("not some(t in item.tags where item.label? == t)", self.NOT),
            (
                "judged(item.owner?, approved)",
                f"{self.ELSEWHERE} `==`, `in`, `<`, `<=`, `>`, `>=`, or `is`; guard `item.owner` with `exists` instead",
            ),
            ("count(item.owner.labels?) == 2", self.ELSEWHERE),
            ('some(t in item.owner.labels? where t == "a")', self.ELSEWHERE),
            ('"{item.label?}" == "a"', self.ELSEWHERE),
            ("exists item.owner?", self.ABSENCE),
        ):
            with self.subTest(line):
                self.assertFound(probe_problems(f"{line} else eq_fails"), fragment)
        found = probe_problems(
            'all t in item.owner.labels?:\n            t == "a"\n        else eq_fails'
        )
        self.assertFound(found, self.ELSEWHERE)

    def test_a_model(self):
        for line in (
            "o.fee? > 0",
            "o.fee? in {o.total}",
            'o.note? == "x" or o.fee? <= 0',
        ):
            with self.subTest(line):
                self.assertEqual(model_problems(model_invariant(line)), [])
        for line, fragment in (
            ("o.fee? != 0", "`?` cannot mark an operand of `!=`"),
            ("o.fee? not in {o.total}", "`?` cannot mark an operand of `not in`"),
            ("not (o.fee? > 0)", self.NOT),
            ("o.fee? + 1 > 0", self.ELSEWHERE),
            ("round(o.fee?, 0) > 0", self.ELSEWHERE),
            ("(if o.fee? > 0 then o.fee? else 0) > 0", self.ELSEWHERE),
            ("missing o.fee?", self.ABSENCE),
        ):
            with self.subTest(line):
                self.assertFound(model_problems(model_invariant(line)), fragment)

    def test_a_marker_inside_an_operand_guards_nothing(self):
        # §5.3 no longer lets a marker inside a call or arithmetic establish its read.
        found = model_problems(model_invariant("o.fee? + 1 > 0 and o.fee > 0"))
        self.assertFound(found, "`o.fee` may be missing")

    def test_a_binding_holds_no_marker_under_not(self):
        source = (
            "describe Probe\ncodes:\n    denied blocked\ncontract c\n"
            "    actors: staff\n    default deny: denied\n    events: test\n"
            "let allowed(x: int?) = {value}\n"
            "event test(x: int?) by staff:\n    requires:\n        allowed(x) else denied\n"
        )
        for value in (
            "not (x? == 0)",
            "true and not (x? == 0)",
            "if true then not (x? == 0) else false",
        ):
            with self.subTest(value):
                self.assertTrue(
                    any(
                        self.NOT in p for p in text_problems(source.format(value=value))
                    ),
                    text_problems(source.format(value=value)),
                )
        local = source.replace("let allowed(x: int?) = {value}\n", "").replace(
            "    requires:\n        allowed(x) else denied\n",
            "    let allowed = not (x? == 0)\n    requires:\n        allowed else denied\n",
        )
        self.assertTrue(
            any(self.NOT in p for p in text_problems(local)), text_problems(local)
        )

    def test_is_not_takes_no_marker(self):
        files = edited()
        files["actions.vard"] = changed(
            files["actions.vard"], "actor is not intern", "actor? is not intern"
        )
        self.assertFound(
            model_problems(files), "`?` cannot mark an operand of `is not`"
        )
        files["actions.vard"] = changed(
            files["actions.vard"], "actor? is not intern", "not actor? is intern"
        )
        self.assertFound(model_problems(files), self.NOT)


class EnumValue(unittest.TestCase):
    """2.8: an expression writes an enum value as text; `Status.closed` names its
    label (§8.4)."""

    def test_an_expression_names_no_enum_value(self):
        message = (
            'an expression writes this value of Status as `"closed"`; '
            "`Status.closed` names its label"
        )
        self.assertEqual(
            model_problems(model_invariant("o.status == Status.closed")), [message]
        )
        self.assertEqual(
            model_problems(model_invariant("o.status == Status.shut")),
            ["Status has no value shut"],
        )
        self.assertEqual(model_problems(model_invariant('o.status == "closed"')), [])

    def test_a_field_of_the_subject_named_as_an_enum_is_written_as_a_path(self):
        # Decision 1.4: a bare name that names both a declaration and a field of the
        # subject is a problem; a path to the field reads the field.
        source = (
            "describe Probe\nenum status:\n    plain\n    named:\n        name: text\n"
            "struct Holder:\n    status: status\n"
            "element panel:\n    of: value subject\n    check: bool\n"
            "panel Main(h: Holder):\n    of: h\n"
            '    check: status == "named" and status.name == "x"\n'
        )
        self.assertIn(
            "`status` names a type and a field of Holder; write the field as a path, as "
            "h.status, or rename one of the two",
            text_problems(source),
        )
        explicit = source.replace("check: status", "check: h.status").replace(
            "and status.name", "and h.status.name"
        )
        self.assertEqual(text_problems(explicit), [])


class UnsetSlot(unittest.TestCase):
    """2.10: in a rule, `!=` with a slot that may be unset needs `exists` (§9.3)."""

    UNSET = "`!=` reads `writes`, which may be unset"

    def test_not_equal_needs_exists(self):
        all_fields = "            all f in clear_when_empty:\n"
        for line in (
            "some(e: field where e.writes != f)",
            "some(e: field where not (e.writes != f))",
        ):
            with self.subTest(line):
                found = rule_problems(self, f"{all_fields}                {line}\n")
                self.assertTrue(
                    any(
                        "`!=` reads `e.writes`, which may be unset" in p for p in found
                    ),
                    found,
                )
        for line in (
            "some(e: field where e.writes == f)",
            "some(e: field where exists e.writes and e.writes != f)",
            "some(e: field where missing e.writes or e.writes != f)",
            "some(e: field where e.of != f)",
        ):
            with self.subTest(line):
                rule = f"{all_fields}                {line}\n"
                self.assertEqual(rule_problems(self, rule), [])

    FIELD = (
        "describe UI:\n    rule codes:\n        bad\n    element field:\n"
        "        title: text?\n        other: text\n        requires:\n"
    )

    def test_a_when_and_a_where_are_checked_too(self):
        when = (
            "            when title != other:\n                exists title else bad\n"
        )
        where = (
            "            all e: field where e.title != e.other:\n"
            "                exists e.title\n            else bad\n"
        )
        for rule in (when, where):
            with self.subTest(rule):
                found = text_problems(self.FIELD + rule)
                self.assertTrue(any("`!=` reads" in p for p in found), found)

    def test_a_guard_names_one_element(self):
        for var in ("e", "f"):
            rule = (
                "            some(e: field where exists e.title and "
                f"some({var}: field where {var}.title != {var}.other)) else bad\n"
            )
            with self.subTest(var):
                found = text_problems(self.FIELD + rule)
                self.assertTrue(
                    any(f"`!=` reads `{var}.title`" in p for p in found), found
                )
        rule = (
            "            all e: field where exists e.title:\n"
            "                some(e: field where e.title != e.other)\n            else bad\n"
        )
        found = text_problems(self.FIELD + rule)
        self.assertTrue(any("`!=` reads `e.title`" in p for p in found), found)

    def test_a_when_or_a_where_guards_the_slot(self):
        found = rule_problems(
            self, "            all e: field:\n                e.writes != e.of\n"
        )
        self.assertTrue(any("`!=` reads `e.writes`" in p for p in found), found)
        found = rule_problems(
            self, "            all e: field:\n                values != e.of\n"
        )
        self.assertTrue(any("`!=` reads `values`" in p for p in found), found)
        where = (
            "            all e: field where exists e.writes:\n"
            "                e.writes != e.of\n"
        )
        when = (
            "            when exists values:\n"
            "                all e: field:\n"
            "                    values != e.of\n"
            "                else both_empty_behaviors\n"
            "            all f in clear_when_empty:\n"
            "                f not in skip_when_empty\n"
        )
        for rule in (where, when):
            with self.subTest(rule):
                self.assertEqual(rule_problems(self, rule), [])


if __name__ == "__main__":
    unittest.main()
