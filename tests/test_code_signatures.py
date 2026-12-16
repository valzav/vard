"""Code signatures (core review of 2026-11-08, shared-core track, step 2): a code
declares its parameters in `codes:`, in a contract and in an application model, and
every reference to it and every `on refused CODE(names)` is read against them
(docs/language-reference.md §2.2, §4.2, and §8.5)."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from test_application import (
    ACTIONS,
    MODEL,
    ApplicationTest,
    edited,
)
from test_application import (
    problems as model_problems,
)

from vard import model as m
from vard.check import check
from vard.cli import main
from vard.parse import CompileError, parse_model_file, parse_text

HEADER = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

type Head: sha
type Target: Feature | Review

codes:
    blocked                            blocked
    stale(covered: Head, head: sha)    blocked
    noted(tag: text?)                  blocked
    targeted(target: Target)           blocked
    anything(item: Entity)             blocked
    stated(state: "open" | "closed")   blocked
    worded(word: text)                 blocked
    listed(heads: list[sha])           blocked

entity Feature:
    head: sha
    seen: sha?
    tag: text?
    state: "open" | "closed"
    wide: "open" | "closed" | "gone"
    heads: list[sha]

record Review by spec about Feature:
    covered: sha

events:
    ready(Feature)
"""


def text_of(source: str, header: str = HEADER) -> str:
    return f"# Probe\n\n```contract\n{header}\n{source}```\n"


def problems(source: str, header: str = HEADER) -> list[str]:
    contract = parse_text(text_of(source, header), "probe.md")
    return [d.message for d in check(contract).diagnostics]


def error_of(header: str) -> str:
    try:
        parse_text(text_of("", header), "probe.md")
    except CompileError as e:
        return e.message
    raise AssertionError("no compile error")


def requires(line: str) -> str:
    return f"event ready(feature) by spec:\n    requires:\n        {line}\n"


class ContractSignatures(unittest.TestCase):
    def test_a_code_declares_typed_parameters(self):
        codes = parse_text(text_of(""), "probe.md").codes
        self.assertEqual(
            [(p.name, p.type) for p in codes["stale"].params],
            [("covered", m.Type("sha")), ("head", m.Type("sha"))],
        )
        self.assertEqual(codes["blocked"].params, ())

    def test_every_argument_fits_its_parameter(self):
        for line in (
            "feature.head == feature.head  else stale(feature.head, feature.head)",
            "feature.head == feature.head  else noted(feature.tag)",
            "feature.head == feature.head  else targeted(feature)",
            "feature.head == feature.head  else anything(feature)",
            "feature.head == feature.head  else stated(feature.state)",
            "feature.head == feature.head  else worded(feature.state)",
            "feature.head == feature.head  else listed(feature.heads)",
        ):
            with self.subTest(line):
                self.assertEqual(problems(requires(line)), [])

    def test_a_reference_supplies_one_argument_for_each_parameter(self):
        for code, message in (
            ("stale(feature.head)", "stale takes 2 arguments, not 1"),
            ("stale", "stale takes 2 arguments, not 0"),
            ("blocked(feature)", "blocked takes 0 arguments, not 1"),
            ("noted(feature.tag, feature.tag)", "noted takes 1 argument, not 2"),
        ):
            with self.subTest(code):
                found = problems(requires(f"feature.head == feature.head  else {code}"))
                self.assertEqual(found, [message])

    def test_an_argument_of_another_type_is_reported(self):
        for code, message in (
            (
                "stale(feature.tag, feature.head)",
                "parameter covered of stale is sha, not text?",
            ),
            (
                "stated(feature.wide)",
                (
                    'parameter state of stated is "open" | "closed", not '
                    '"open" | "closed" | "gone"'
                ),
            ),
            (
                "stated(feature.tag)",
                'parameter state of stated is "open" | "closed", not text?',
            ),
            ("listed(feature.head)", "parameter heads of listed is list[sha], not sha"),
            (
                "targeted(feature.head)",
                "parameter target of targeted is Target, not sha",
            ),
            ("worded(feature)", "parameter word of worded is text, not Feature"),
        ):
            with self.subTest(code):
                found = problems(requires(f"feature.head == feature.head  else {code}"))
                self.assertEqual(found, [message])

    def test_a_condition_is_a_truth_value(self):
        header = HEADER.replace(
            "    worded(word: text)                 blocked\n",
            "    worded(word: text)                 blocked\n"
            "    flagged(flag: bool)                blocked\n",
        )
        for argument in (
            "feature.head == feature.head",
            "exists feature.tag",
            "not exists feature.tag",
            'feature.state in ["open"]',
            "already_recorded",
        ):
            with self.subTest(argument):
                self.assertEqual(
                    problems(requires(f"exists feature.tag else worded({argument})")),
                    ["parameter word of worded is text, not bool"],
                )
                self.assertEqual(
                    problems(
                        requires(f"exists feature.tag else flagged({argument})"), header
                    ),
                    [],
                )

    def test_only_an_optional_parameter_takes_a_missing_value(self):
        self.assertEqual(
            problems(
                requires(
                    "feature.head == feature.head  else stale(feature.seen, feature.head)"
                )
            ),
            [
                (
                    "parameter covered of stale is not optional, but `feature.seen` may be "
                    "missing"
                )
            ],
        )
        guarded = (
            "event ready(feature) by spec:\n    when exists feature.seen:\n"
            "        requires:\n"
            "            feature.seen == feature.head  else stale(feature.seen, feature.head)\n"
        )
        self.assertEqual(problems(guarded), [])

    def test_a_header_code_takes_no_parameters(self):
        header = HEADER.replace("    default deny: blocked", "    default deny: stale")
        self.assertEqual(
            problems("", header),
            ["stale takes arguments, but the contract reports it here with none"],
        )

    def test_a_parameter_is_declared_once_and_its_type_is_declared(self):
        self.assertEqual(
            error_of(
                HEADER.replace("noted(tag: text?)", "noted(tag: text?, tag: sha)")
            ),
            "code noted declares parameter tag twice",
        )
        self.assertEqual(
            problems("", HEADER.replace("noted(tag: text?)", "noted(tag: Missing)")),
            ["noted.tag: type Missing is not declared"],
        )

    def test_a_contract_code_has_no_label_and_no_instructions(self):
        line = "    noted(tag: text?)                  blocked"
        self.assertEqual(
            error_of(HEADER.replace(line, line + ', label "Noted"')),
            "a code's label belongs to application models, not contracts",
        )
        self.assertEqual(
            error_of(HEADER.replace(line, line + "\n        > Shown to people.")),
            "`>` lines belong to application models, not contracts",
        )

    def test_a_type_of_kinds_fits_one_that_has_all_its_kinds(self):
        # Two aliases of one kind, and a union with more kinds, take the same values.
        header = HEADER.replace(
            "type Target: Feature | Review",
            "type Target: Feature | Review\ntype Original: Feature\ntype Copy: Original",
        ).replace("    head: sha\n", "    head: sha\n    original: Original\n", 1)
        for param in ("Copy", "Feature", "Target", "Entity"):
            with self.subTest(param):
                changed = header.replace(
                    "targeted(target: Target)", f"targeted(target: {param})"
                )
                found = problems(
                    requires(
                        "feature.head == feature.head  else targeted(feature.original)"
                    ),
                    changed,
                )
                self.assertEqual(found, [])
        found = problems(
            requires("feature.head == feature.head  else targeted(target)"),
            HEADER.replace("targeted(target: Target)", "targeted(target: Feature)"),
        )
        self.assertNotIn("parameter target of targeted is Feature, not Target", found)
        review = (
            "event ready(feature) by spec:\n    evidence:\n"
            "        review = latest(Review, about: feature)  else blocked\n"
            "    requires:\n        feature.head == feature.head  else targeted(review)\n"
        )
        self.assertEqual(
            problems(
                review,
                HEADER.replace("targeted(target: Target)", "targeted(target: Feature)"),
            ),
            ["parameter target of targeted is Feature, not Review"],
        )

    def test_a_payload_field_a_selected_record_and_a_literal_have_types(self):
        header = HEADER.replace(
            "    ready(Feature)\n", "    ready(Feature)  carries n: int\n"
        )
        record = HEADER.replace("worded(word: text)", "worded(word: int?)")
        for code, message, written in (
            (
                "stated(attempt.payload.n)",
                'parameter state of stated is "open" | "closed", not int',
                header,
            ),
            (
                "worded(latest(Review))",
                "parameter word of worded is int?, not Review",
                record,
            ),
            (
                'listed("abc")',
                'parameter heads of listed is list[sha], not "abc"',
                HEADER,
            ),
            (
                'stated("gone")',
                'parameter state of stated is "open" | "closed", not "gone"',
                HEADER,
            ),
            ("worded([1, 2])", "parameter word of worded is text, not a list", HEADER),
            (
                "listed([1])",
                "parameter heads of listed is list[sha], not list[int]",
                HEADER,
            ),
            ("worded(1)", "parameter word of worded is text, not int", HEADER),
        ):
            with self.subTest(code):
                found = problems(
                    requires(f"feature.head == feature.head  else {code}"), written
                )
                self.assertEqual(found, [message])
        for code in (
            'stale("abc", "def")',
            'stated("open")',
            'listed(["abc"])',
            "listed([])",
        ):
            with self.subTest(code):
                found = problems(requires(f"feature.head == feature.head  else {code}"))
                self.assertEqual(found, [])

    def test_an_outcome_s_code_reads_what_its_condition_guards(self):
        body = "event ready(feature) by spec:\n    outcomes:\n        {}\n"
        self.assertEqual(
            problems(
                body.format("exists feature.seen  => stale(feature.seen, feature.head)")
            ),
            [],
        )
        self.assertEqual(
            problems(
                body.format(
                    "feature.head == feature.head  => stale(feature.seen, feature.head)"
                )
            ),
            [
                "parameter covered of stale is not optional, but `feature.seen` may be missing"
            ],
        )

    def test_an_evidence_code_reads_its_evidence_as_missing(self):
        body = (
            "event ready(feature) by spec:\n    evidence:\n"
            "        review = latest(Review, about: feature)  else {}\n"
            "    let:\n        covered = review.covered\n"
        )
        header = HEADER.replace("targeted(target: Target)", "targeted(target: Review)")
        for code, point in (
            ("targeted(review)", "review"),
            ("stale(covered, feature.head)", "covered"),
        ):
            with self.subTest(code):
                self.assertIn(
                    f"`{point}` may be missing",
                    " ".join(problems(body.format(code), header)),
                )
        self.assertEqual(problems(body.format("anything(feature)"), header), [])

    def test_a_list_of_a_domain_shows_as_a_list(self):
        header = HEADER.replace(
            "type Head: sha", 'type Head: sha\ntype State: "open" | "closed"'
        ).replace("listed(heads: list[sha])", "listed(heads: list[State])")
        self.assertEqual(
            problems(
                requires("feature.head == feature.head  else listed(feature.state)"),
                header,
            ),
            [
                (
                    'parameter heads of listed is list["open" | "closed"], not '
                    '"open" | "closed"'
                )
            ],
        )

    def test_a_parameter_may_be_named_display_label(self):
        header = HEADER.replace("noted(tag: text?)", "noted(display_label: text?)")
        self.assertEqual(problems("", header), [])

    def test_a_text_s_holes_and_a_list_s_items_are_read(self):
        header = HEADER.replace(
            "    worded(word: text)",
            "    maybe(word: text?)                 blocked\n    worded(word: text)",
        )
        for code in ('worded("tag {feature.tag}")', "listed([feature.seen])"):
            with self.subTest(code):
                found = problems(
                    requires(f"feature.head == feature.head  else {code}"), header
                )
                self.assertEqual(len(found), 1, found)
                self.assertRegex(
                    found[0], r"is not optional, but `feature\.(tag|seen)`"
                )
        for code in (
            'maybe("tag {feature.tag}")',
            "listed([])",
            "listed([feature.head])",
        ):
            with self.subTest(code):
                found = problems(
                    requires(f"feature.head == feature.head  else {code}"), header
                )
                self.assertEqual(found, [])
        guarded = (
            "event ready(feature) by spec:\n    when exists feature.tag:\n"
            "        requires:\n"
            '            feature.head == feature.head  else worded("tag {feature.tag}")\n'
        )
        self.assertEqual(problems(guarded, header), [])

    def test_an_evidence_code_reads_shared_and_outer_evidence_as_missing(self):
        header = HEADER.replace("targeted(target: Target)", "targeted(target: Review)")
        shared = (
            "evidence for ready(feature):\n"
            "    review = latest(Review, about: feature)  else blocked\n\n"
        )
        own = "        note = latest(Review, about: feature)  else {}\n"
        for name, source in (
            (
                "shared",
                shared
                + "event ready(feature) by spec:\n    evidence:\n"
                + own.format("targeted(review)"),
            ),
            (
                "bound from shared",
                shared
                + "event ready(feature) by spec:\n    evidence:\n"
                + own.format("targeted(again)")
                + "    let again = review\n",
            ),
            (
                "outer",
                "event ready(feature) by spec:\n    evidence:\n"
                "        review = latest(Review, about: feature)  else blocked\n"
                "    when feature.head == feature.head:\n        evidence:\n"
                "    " + own.format("targeted(review)"),
            ),
        ):
            with self.subTest(name):
                found = problems(source, header)
                self.assertEqual(len(found), 1, found)
                self.assertIn("may be missing", found[0])
        guarded = (
            shared + "event ready(feature) by spec:\n    when exists review:\n"
            "        evidence:\n    " + own.format("targeted(review)")
        )
        self.assertEqual(problems(guarded, header), [])


SIGNED = MODEL.replace(
    "    interns    blocked\n",
    "    interns    blocked\n"
    '    taken(order: Order, at: timestamp?)  blocked, label "Taken"\n'
    "        > Someone else holds the order.\n",
)
REFERS = ACTIONS.replace(
    "        nonempty patch  else missing\n",
    "        nonempty patch  else missing\n"
    '        order.status == "open"  else taken(order, now)\n',
)


class ModelSignatures(ApplicationTest):
    def changed(self, old: str, new: str, model: str = SIGNED) -> dict[str, str]:
        self.assertEqual(REFERS.count(old), 1, old)
        return edited(model=model, actions=REFERS.replace(old, new))

    def test_a_model_code_declares_parameters_with_a_label_and_instructions(self):
        self.assertClean(edited(model=SIGNED, actions=REFERS))

    def test_a_reference_supplies_its_parameters_as_a_call_does(self):
        for new, message in (
            ("else taken(order)", "taken takes 2 arguments, not 1"),
            ("else taken(id, now)", "parameter order of taken is Order, not number"),
            (
                "else taken(before.orders[id + 1], now)",
                (
                    "parameter order of taken is not optional, but `before.orders[...]` "
                    "may be missing"
                ),
            ),
        ):
            with self.subTest(new):
                self.assertProblem(self.changed("else taken(order, now)", new), message)
        self.assertClean(
            self.changed("else taken(order, now)", "else taken(order, absent)")
        )
        required = SIGNED.replace("at: timestamp?", "at: timestamp")
        self.assertProblem(
            self.changed(
                "else taken(order, now)", "else taken(order, absent)", required
            ),
            "parameter at of taken cannot be absent: it is not optional",
        )

    def test_a_default_deny_code_takes_no_parameters(self):
        self.assertProblem(
            self.changed("    default deny: denied", "    default deny: taken"),
            "taken takes arguments, but the contract reports it here with none",
        )

    def test_a_parameter_type_is_declared(self):
        self.assertProblem(
            edited(
                model=SIGNED.replace("order: Order,", "order: Ordr,"), actions=REFERS
            ),
            "undeclared type Ordr",
            "model.vard",
        )

    def test_a_code_s_label_is_not_a_parameter(self):
        model = SIGNED.replace("taken(order: Order,", "taken(display_label: Order,")
        taken = next(
            c for c in parse_model_file("model.vard", model).codes if c.name == "taken"
        )
        self.assertEqual(taken.message, "Taken")
        self.assertEqual([name for name, _ in taken.params], ["display_label", "at"])

    def test_a_clause_reads_the_code_its_events_report(self):
        files = {
            "events.vard": (
                "describe Events\n\ncodes:\n    denied  blocked\n"
                "    conflict(value: text)  blocked\n\n"
                "contract model\n    actors: spec\n    default deny: denied\n"
                "    events: save\n\n"
                "event save(value: text) by spec:\n    requires:\n"
                "        false  else conflict(value)\n"
            ),
            "codes.vard": "describe Codes\n\ncodes:\n    conflict(value: int)  blocked\n",
            "ui.vard": (
                'from "events.vard" import save\nfrom "codes.vard" import conflict\n'
                "describe UI\n    > The interface.\n\n"
                "element button:\n    sends: event\n\naction show(value: int)\n\n"
                'button Save:\n    sends: save("abc")\n'
                "    on refused conflict(value): show(value)\n"
            ),
        }
        found = model_problems(files, "ui.vard")
        self.assertEqual(len(found), 1, found)
        self.assertRegex(
            found[0],
            r"save reports the conflict of .*events\.vard, not the conflict of .*codes\.vard",
        )
        files["ui.vard"] = (
            files["ui.vard"]
            .replace(
                'from "codes.vard" import conflict',
                'from "events.vard" import conflict',
            )
            .replace("action show(value: int)", "action show(value: text)")
        )
        self.assertClean(files, "ui.vard")

    def test_a_clause_reads_the_default_code_of_the_governing_contract(self):
        files = {
            "events.vard": (
                "describe Events\n\nevent save(value: text) by spec:\n"
                "    ensures:\n        true\n"
            ),
            "contract.vard": (
                'from "events.vard" import save\ndescribe Rules\n\n'
                "codes:\n    denied  blocked\n\n"
                "contract model\n    actors: spec\n    default deny: denied\n"
                "    events: save\n"
            ),
            "ui.vard": (
                'from "contract.vard" import Rules\nfrom "events.vard" import save\n'
                "describe UI\n\ncodes:\n    denied(value: int)  blocked\n\n"
                "element button:\n    sends: event\n\naction show(value: int)\n\n"
                'button Save:\n    sends: save("abc")\n'
                "    on refused denied(value): show(value)\n"
            ),
        }
        found = model_problems(files, "ui.vard")
        self.assertEqual(len(found), 1, found)
        self.assertRegex(
            found[0],
            r"save reports the denied of .*contract\.vard, not the denied of .*ui\.vard",
        )


class Requirements(unittest.TestCase):
    FILES: ClassVar[dict[str, str]] = {
        "defs.vard": (
            "describe Data\n\nentity Product:\n    id: int identity\n\n"
            "codes:\n    conflict(existing: set[Product])  blocked\n"
        ),
        "probe.vard": (
            'from "defs.vard" import conflict\ndescribe Probe\n\n'
            "describe UI:\n    action notify(message: text)\n"
            '    on refused conflict(items): notify "Taken"\n'
        ),
    }
    PRODUCT = "== defs.vard:3 Product (named by conflict)\nentity Product:\n"

    def printed(self, files: dict[str, str]) -> str:
        out = io.StringIO()
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            os.chdir(tmp)
            try:
                with contextlib.redirect_stdout(out):
                    code = main(["requirements", "probe.vard"])
            finally:
                os.chdir(before)
        self.assertEqual(code, 0)
        return out.getvalue()

    def test_an_imported_code_brings_the_types_of_its_parameters(self):
        self.assertIn(self.PRODUCT, self.printed(self.FILES))

    def test_a_local_type_of_the_code_s_name_does_not_hide_it(self):
        files = dict(self.FILES)
        files["probe.vard"] = files["probe.vard"].replace(
            "describe Probe\n", "describe Probe\n\ntype conflict: int\n"
        )
        self.assertIn(self.PRODUCT, self.printed(files))


if __name__ == "__main__":
    unittest.main()
