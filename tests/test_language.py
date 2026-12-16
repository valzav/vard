"""Checker tests for the language decisions of 2026-10-29.

Presence guards and `?`, optional singletons, named arguments,
`otherwise` scopes and lines, `=>` outcome lines, and `evidence for`.
"""

from __future__ import annotations

import unittest

from vard.check import check
from vard.parse import CompileError, parse_text

HEADER = """\
contract lang
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked                    blocked
    other                      blocked
    flagged(feature: Feature)  blocked
    unnoted(tag: text?)        blocked

one settings:
    mode: text?
    region: text

one session?:
    owner: text

type Subject: Feature | Review

entity Feature:
    note: text
    proof: Proof?
    tag: text?

record Proof by spec about Feature:
    valid: bool
    level: int?

record Review by spec about Feature:
    verdict: text

events:
    ready(Feature)
    shipped(Feature)  carries reason: text?, count: int
    archived(Review)

group release: ready, shipped

let proved(f: Feature) = exists f.proof and f.proof.valid

let tagged(f: Feature, tag: text) = exists f.tag and f.tag == tag
"""


def problems(source: str) -> list[str]:
    """Messages for a contract made of the header plus `source`."""
    text = f"# Test\n\n```contract\n{HEADER}\n{source}```\n"
    try:
        return [d.message for d in check(parse_text(text, "lang.md")).diagnostics]
    except CompileError as e:
        return [e.message]


def ready(body: str) -> str:
    return "event ready(feature) by spec:\n" + body


def requires(*lines: str) -> str:
    return ready("    requires:\n" + "".join(f"        {line}\n" for line in lines))


class LanguageTest(unittest.TestCase):
    def assertClean(self, source: str):
        self.assertEqual(problems(source), [], source)

    def assertProblem(self, source: str, fragment: str):
        found = problems(source)
        self.assertTrue(
            any(fragment in p for p in found), f"{fragment!r} not in {found}"
        )

    def test_header_checks_clean(self):
        self.assertClean("")


class Prose(LanguageTest):
    def test_a_contract_fence_holds_no_prose(self):
        clean = "entity order:\n    id: text\n"
        self.assertEqual(problems(clean), [])
        found = problems("entity order:\n    > P.\n    id: text\n")
        self.assertEqual(
            found, ["`>` lines belong to application models, not contracts"]
        )


class Presence(LanguageTest):
    def test_optional_reads_need_a_guard_or_marker(self):
        self.assertProblem(
            requires('feature.tag == "x" else blocked'), "`feature.tag` may be missing"
        )
        self.assertClean(requires('feature.tag? == "x" else blocked'))
        self.assertProblem(
            requires('feature.tag? != "x" else blocked'),
            "`?` cannot mark an operand of `!=`",
        )

    def test_marker_on_a_value_that_is_never_missing(self):
        self.assertProblem(
            requires('feature.note? == "x" else blocked'), "which is never missing"
        )

    def test_guard_forms(self):
        self.assertClean(
            ready(
                '    when exists feature.tag:\n        requires:\n            feature.tag == "x" else blocked\n'
            )
        )
        self.assertClean(
            requires('exists feature.tag and feature.tag == "x" else blocked')
        )
        self.assertClean(
            requires('missing feature.tag or feature.tag != "x" else blocked')
        )
        self.assertClean(
            requires('feature.tag? == "x" and feature.tag != "y" else blocked')
        )

    def test_one_marker_covers_the_whole_path_and_a_guard_covers_only_its_prefix(self):
        self.assertClean(requires("feature.proof.level? > 0 else blocked"))
        self.assertProblem(
            requires("exists feature.proof and feature.proof.level > 0 else blocked"),
            "`feature.proof.level` may be missing",
        )

    def test_evidence_is_present_and_a_selection_binding_is_not(self):
        self.assertClean(
            ready(
                "    evidence:\n        proof = feature.proof else blocked\n    requires:\n        proof.valid else blocked\n"
            )
        )
        binding = "    let:\n        review = latest(Review, about: feature)\n"
        self.assertProblem(
            ready(
                binding + '    requires:\n        review.verdict == "ok" else blocked\n'
            ),
            "`review` may be missing",
        )
        self.assertClean(
            ready(
                binding
                + '    when exists review:\n        requires:\n            review.verdict == "ok" else blocked\n'
            )
        )

    def test_optional_singletons(self):
        self.assertProblem(
            requires('session.owner == "a" else blocked'), "`session` may be missing"
        )
        self.assertClean(requires('session.owner? == "a" else blocked'))
        self.assertClean(requires("exists session else blocked"))
        self.assertClean(requires('settings.region == "eu" else blocked'))
        self.assertProblem(
            requires('settings.mode == "a" else blocked'),
            "`settings.mode` may be missing",
        )

    def test_markers_belong_to_conditions(self):
        self.assertProblem(
            ready("    let:\n        tag = feature.tag?\n"),
            "`?` is not allowed in a binding",
        )
        self.assertClean(requires('feature.note == "x" else unnoted(feature.tag)'))
        self.assertProblem(
            requires('feature.note == "x" else unnoted(feature.tag?)'),
            "`?` only applies inside a condition",
        )
        self.assertProblem(
            requires("feature.proof?.valid else blocked"),
            "`?` goes at the end of the path",
        )

    def test_kind_refinement_in_let_bodies(self):
        self.assertClean(
            'let tagged_feature(s: Subject) = s is Feature and s.tag? == "y"\n'
        )
        self.assertProblem(
            'let tagged_feature(s: Subject) = s is Feature and s.tag == "y"\n',
            "`s.tag` may be missing",
        )

    def test_payload_fields(self):
        guard = "guard for shipped(feature):\n    requires:\n        {}\n"
        self.assertProblem(
            guard.format('attempt.payload.reason == "x" else blocked'),
            "`attempt.payload.reason` may be missing",
        )
        self.assertClean(guard.format('attempt.payload.reason? == "x" else blocked'))
        self.assertClean(guard.format("attempt.payload.count > 0 else blocked"))

    def test_events_do_not_carry_subject(self):
        self.assertProblem(
            "events:\n    noted(Feature)  carries subject: text\n",
            "event noted carries `subject`",
        )

    def test_after_and_unknown_fields(self):
        self.assertClean("let recent = latest(ready) after latest(shipped)\n")
        self.assertProblem(
            requires('feature.colour == "x" else blocked'),
            "Feature has no field colour",
        )


class Arguments(LanguageTest):
    def test_every_parameter_is_supplied(self):
        self.assertClean(requires('tagged(feature, tag: "x") else blocked'))
        self.assertProblem(
            requires("tagged(feature) else blocked"),
            "`tagged` needs every parameter; missing `tag`",
        )
        self.assertProblem(
            requires("proved(feature, extra: 1) else blocked"),
            "`proved` has no parameter `extra`",
        )
        self.assertProblem(
            requires("proved(feature, f: feature) else blocked"),
            "`proved` receives `f` twice",
        )

    def test_underscore_is_removed(self):
        self.assertProblem(
            requires("tagged(feature, _) else blocked"), "`_` is removed"
        )

    def test_builtin_arguments(self):
        self.assertClean(requires("exists latest(Review, about: feature) else blocked"))
        self.assertProblem(
            requires("exists latest(Review, of: feature) else blocked"),
            "`latest` has no argument `of`",
        )
        self.assertProblem(
            requires("exists latest(Review, about=feature) else blocked"),
            "unsupported or invalid syntax",
        )


class Otherwise(LanguageTest):
    def test_scope_completes_its_sibling_whens(self):
        body = '    when feature.tag? == "a":\n        requires:\n            feature.note == "x" else blocked\n    otherwise:\n        requires:\n            feature.note == "y" else blocked\n'
        self.assertClean(ready(body))
        self.assertProblem(
            ready(
                '    otherwise:\n        requires:\n            feature.note == "y" else blocked\n'
            ),
            "`otherwise` must follow",
        )
        twice = (
            body
            + '    otherwise:\n        requires:\n            feature.note == "z" else blocked\n'
        )
        self.assertProblem(ready(twice), "`otherwise` must follow")

    def test_line_completes_its_sibling_conditions(self):
        self.assertClean(
            ready(
                '    outcomes:\n        feature.tag? == "a"  => other\n        otherwise  => blocked\n'
            )
        )
        self.assertProblem(
            ready("    outcomes:\n        otherwise  => blocked\n"),
            "needs at least one conditional line",
        )
        late = '    outcomes:\n        otherwise  => blocked\n        feature.tag? == "a"  => other\n'
        self.assertProblem(ready(late), "must be the last line of its section")

    def test_bare_codes_and_conditions_with_calls(self):
        self.assertClean(ready("    outcomes:\n        other\n"))
        self.assertClean(ready("    outcomes:\n        flagged(feature)\n"))
        self.assertClean(ready("    outcomes:\n        proved(feature)  => other\n"))


class SharedEvidence(LanguageTest):
    SHARED = "evidence for ready(feature):\n    proof = feature.proof else blocked\n\n"

    def test_covered_blocks_see_shared_names(self):
        self.assertClean(self.SHARED + requires("proof.valid else blocked"))
        uses = "guard for {}:\n    requires:\n        proof.valid else blocked\n"
        self.assertProblem(
            self.SHARED + uses.format("shipped(feature)"), "`proof` is not in scope"
        )
        self.assertProblem(
            self.SHARED + uses.format("release(feature)"), "`proof` is not in scope"
        )
        group = (
            "evidence for release(feature):\n    proof = feature.proof else blocked\n\n"
        )
        self.assertClean(
            group
            + uses.format("shipped(feature)")
            + "\n"
            + requires("proof.valid else blocked")
        )

    def test_shared_evidence_rules(self):
        self.assertProblem(
            self.SHARED
            + ready("    evidence:\n        proof = feature.proof else blocked\n"),
            "duplicate or shadowed binding proof",
        )
        self.assertProblem(
            "evidence for ready(feature):\n    proof = feature.proof\n",
            "evidence needs a missing-record code",
        )
        self.assertProblem(
            "evidence for ready(feature), shipped(f):\n    proof = feature.proof else blocked\n",
            "must name the same subject",
        )
        self.assertProblem(
            "evidence for typo(feature):\n    proof = feature.proof else blocked\n",
            "evidence for undeclared typo",
        )
        twice = (
            self.SHARED
            + "evidence for release(feature):\n    proof = feature.proof else blocked\n"
        )
        self.assertProblem(twice, "shared evidence proof is declared twice")


class EventGroups(LanguageTest):
    STAGING = "events:\n    group staging:\n        staged(Feature)\n        unstaged(Feature)\n\n"

    def test_group_declared_in_place(self):
        guard = "guard for {}(feature):\n    requires:\n        exists latest({}) else blocked\n\n"
        self.assertClean(
            self.STAGING
            + guard.format("staging", "staged")
            + guard.format("unstaged", "staging")
            + "group moved: staged, shipped\n"
        )

    def test_group_rules(self):
        self.assertProblem(
            "group ready: ready, shipped\n", "group ready has the name of an event"
        )
        self.assertProblem(
            "events:\n    group ready:\n        staged(Feature)\n",
            "group ready has the name of an event",
        )
        self.assertProblem(
            "events:\n    group again:\n        ready(Feature)\n",
            "duplicate event ready",
        )
        self.assertProblem(
            "events:\n    group release:\n        staged(Feature)\n",
            "duplicate group release",
        )
        self.assertProblem(
            "events:\n    group outer:\n        group inner:\n            staged(Feature)\n",
            "unsupported or invalid syntax",
        )


class Lets(LanguageTest):
    """`let` names a value: at the top level with or without parameters, or in a body."""

    def test_both_forms_at_the_top_and_in_a_body(self):
        self.assertClean(
            "let shipped_last = latest(shipped) after latest(ready)\n"
            "let:\n"
            '    noted(f: Feature) = f.note != ""\n'
            "    proved_note(f: Feature) = proved(f) and noted(f)\n\n"
            + ready(
                "    let:\n"
                "        note = feature.note\n"
                "        good = proved_note(feature)\n"
                "    requires:\n"
                '        good and note != "" and shipped_last  else blocked\n'
            )
            + ready(
                "    let good = proved(feature)\n    let bad = not good\n"
                "    requires:\n        good and not bad  else blocked\n"
            )
        )

    def test_a_value_is_read_without_parentheses(self):
        value = "let shipped_last = latest(shipped) after latest(ready)\n"
        self.assertProblem(
            value + requires("shipped_last()  else blocked"),
            "`shipped_last` takes no parameters: write `shipped_last`",
        )
        self.assertProblem(
            "let shipped_last() = latest(shipped) after latest(ready)\n",
            "a `let` without parameters takes no parentheses",
        )

    def test_a_local_name_does_not_reuse_a_top_level_let(self):
        self.assertProblem(
            ready(
                '    let proved = feature.note\n    requires:\n        proved != ""  else blocked\n'
            ),
            "proved names a top-level `let`; a local name may not reuse it",
        )
        self.assertProblem(
            requires('some(proved in [feature] where proved.note != "")  else blocked'),
            "proved names a top-level `let`",
        )

    def test_a_let_does_not_take_a_built_in_or_declared_name(self):
        for name, what in (
            ("already_recorded", "a built-in"),
            ("latest", "a built-in"),
            ("settings", "a singleton"),
            ("ready", "an event"),
            ("release", "a group"),
            ("Feature", "a kind"),
            ("blocked", "a code"),
        ):
            with self.subTest(name=name):
                self.assertProblem(
                    f"let {name} = true\n", f"let {name} takes the name of {what}"
                )

    def test_local_names_take_one_form_in_their_place(self):
        self.assertProblem(
            ready("    let a = feature.note\n    let:\n        b = feature.note\n"),
            "several `let` lines or one `let:` block, not both",
        )
        self.assertProblem(
            ready(
                "    requires:\n        proved(feature)  else blocked\n    let a = feature.note\n"
            ),
            "sections appear at most once, in this order: evidence, let, requires",
        )


if __name__ == "__main__":
    unittest.main()
