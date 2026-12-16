"""Tests of a contract: rejected constructs, presence semantics, and snapshots."""

from __future__ import annotations

import textwrap
import unittest

from vard import asked
from vard.parse import CompileError, parse_text
from vard.snapshot import SnapshotError, to_relations

HEADER = """\
contract probe
    actors: agent
    default deny: denied
    missing citation: uncited

events:
    check(Item)

judgments:
    approved by agent

entity Item:
    owner: Box?
    label: text?
    size: int?
    tags: list[text]

record Box by agent about Item:
    labels: list[text]
"""

CODES = [
    "denied",
    "uncited",
    "eq_fails",
    "ne_fails",
    "gt_fails",
    "in_fails",
    "exists_fails",
    "and_fails",
    "some_fails",
    "judged_fails",
    "count_fails",
    "pairs_fails",
    "zero_fails",
    "capture_fails",
]

# One constraint per presence form, each with its own code. `?` makes a comparison
# false when its value is missing, and so does `exists p and`, which also guards a
# value inside a call; `when exists` keeps the scope from applying.
PROBE = """\
let tagged(box: Box, tag: text) = some(t in box.labels where t == tag)

event check(item) by agent:
    requires:
        item.label? == "a" else eq_fails
        exists item.label and item.label != "b" else ne_fails
        item.size? > 0 else gt_fails
        item.label? in item.tags else in_fails
        exists item.label else exists_fails
        exists item.label and item.label == "a" else and_fails
        exists item.owner and some(t in item.owner.labels where t == "a") else some_fails
        exists item.owner and judged(item.owner, approved) else judged_fails
        exists item.owner and count(item.owner.labels) == 2 else pairs_fails
        exists item.owner and count(item.owner.labels) < 1 else zero_fails
    when exists item.owner:
        requires:
            count(item.owner.labels) == 0 else count_fails
            all t in item.tags:
                tagged(item.owner, t)
            else capture_fails
"""

# Shared evidence and `otherwise`, compiled and executed.
SHARED = """\
# Shared

```contract
contract shared
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    denied        blocked
    uncited       blocked
    no_box        blocked
    first_fails   blocked
    other_fails   blocked
    second_fails  blocked

events:
    check(Item)

entity Item:
    owner: Box?
    label: text?

record Box by agent about Item:
    kind: text

evidence for check(item):
    box = item.owner else no_box

event check(item) by agent:
    when box.kind == "a":
        requires:
            item.label? == "x" else first_fails
    otherwise:
        requires:
            item.label? == "y" else other_fails

guard for check(item):
    requires:
        box.kind != "z" else second_fails
```
"""

MINIMAL = "event check(item) by agent:\n    requires:\n        count(item.tags) >= 0 else eq_fails\n"


def fence(source: str) -> str:
    return f"# Probe\n\n```contract\n{source}```\n"


def codes_block(codes) -> str:
    return "codes:\n" + "".join(f"    {c}  blocked\n" for c in codes) + "\n"


def probe(body: str = PROBE, codes=CODES, header: str = HEADER) -> str:
    return fence(header + "\n" + codes_block(codes) + body)


def line_of(text: str, fragment: str) -> int:
    return next(i for i, line in enumerate(text.splitlines(), 1) if fragment in line)


def compile_text(text: str):
    contract = parse_text(text, "probe.md")
    return contract, asked.contract(contract)


def attempt(subject: str = "X", cites=()) -> dict:
    return {
        "actor": "agent",
        "event": "check",
        "subject": subject,
        "cites": list(cites),
    }


class Rejections(unittest.TestCase):
    def assertRejected(self, text: str, line: int, fragment: str):
        with self.assertRaises(CompileError) as caught:
            compile_text(text)
        self.assertEqual(caught.exception.line, line, caught.exception)
        self.assertIn(fragment, caught.exception.message)

    def test_errors_report_file_lines(self):
        # A syntax error, a static problem, and a lowering limit each name their file line.
        for line, fragment in (
            ("use x = item.owner else eq_fails", "retired statement syntax"),
            ('ghost.label == "a" else eq_fails', "`ghost` is not in scope"),
            (
                "attempt.subject == item else eq_fails",
                "`attempt.subject` is not supported by the Datalog lowering yet",
            ),
        ):
            text = probe(
                f"event check(item) by agent:\n    requires:\n        {line}\n"
            )
            with self.subTest(line=line):
                self.assertRejected(text, line_of(text, line), fragment)

    def test_unsupported_constructs(self):
        source = (
            "event check(item) by agent:\n    ensures:\n        exists item.label\n"
        )
        text = probe(source)
        self.assertRejected(
            text,
            line_of(text, "    ensures:"),
            "a contract has no `ensures:`: no state follows an attempt for its lines to check; remove the section",
        )

    def test_undeclared_code(self):
        text = probe(
            "event check(item) by agent:\n    requires:\n        exists item.label else nope\n"
        )
        self.assertRejected(text, line_of(text, "else nope"), "undeclared code nope")

    def test_unknown_field_and_name(self):
        for expr, fragment in (
            ('item.colour == "a"', "Item has no field colour"),
            ('other.label == "a"', "`other` is not in scope"),
        ):
            text = probe(
                f"event check(item) by agent:\n    requires:\n        {expr} else eq_fails\n"
            )
            with self.subTest(expr=expr):
                self.assertRejected(text, line_of(text, expr), fragment)

    def test_cyclic_bindings(self):
        body = textwrap.dedent("""\
            event check(item) by agent:
                evidence:
                    a = b.owner else denied
                    b = a.owner else denied
            """)
        with self.assertRaises(CompileError) as caught:
            compile_text(probe(body))
        self.assertIn("cyclic binding dependency", caught.exception.message)

    def test_duplicate_and_shadowing_bindings(self):
        for body, fragment in (
            (
                "event check(item) by agent:\n    evidence:\n        box = item.owner else denied\n        box = item.owner else denied\n",
                "duplicate or shadowed binding box",
            ),
            (
                "event check(item) by agent:\n    evidence:\n        item = item.owner else denied\n",
                "duplicate or shadowed binding item",
            ),
        ):
            with (
                self.subTest(fragment=fragment),
                self.assertRaises(CompileError) as caught,
            ):
                compile_text(probe(body))
            self.assertIn(fragment, caught.exception.message)

    def test_evidence_must_bind_a_record(self):
        body = "event check(item) by agent:\n    evidence:\n        x = item.label else denied\n"
        with self.assertRaises(CompileError) as caught:
            compile_text(probe(body))
        self.assertIn("evidence must bind a record", caught.exception.message)

    def test_undeclared_judgment(self):
        body = "event check(item) by agent:\n    requires:\n        judged(item, liked) else eq_fails\n"
        with self.assertRaises(CompileError) as caught:
            compile_text(probe(body))
        self.assertIn("undeclared judgment liked", caught.exception.message)

    def test_define_arguments_and_recursion(self):
        for define, call, fragment in (
            (
                "let tagged(box: Box, tag: text) = some(t in box.labels where t == tag)",
                'tagged(item, "a")',
                "tagged expects Box for box, not Item",
            ),
            (
                "let tagged(box: Box, tag: text) = tagged(box, tag)",
                'exists item.owner and tagged(item.owner, "a")',
                "let tagged depends on itself",
            ),
        ):
            body = f"{define}\n\nevent check(item) by agent:\n    requires:\n        {call} else eq_fails\n"
            with (
                self.subTest(fragment=fragment),
                self.assertRaises(CompileError) as caught,
            ):
                compile_text(probe(body))
            self.assertIn(fragment, caught.exception.message)


class Snapshots(unittest.TestCase):
    def setUp(self):
        self.contract, _ = compile_text(probe())

    def relations(self, snapshot):
        return to_relations(self.contract, snapshot)

    def test_a_text_holds_a_tab_a_line_break_and_the_character_zero(self):
        text = "a\tb\r\nc\0d"
        snapshot = {
            "Item": {"X": {"tags": [text], "label": text}},
            "attempt": attempt(),
        }
        held = [
            v for rows in self.relations(snapshot).values() for r in rows for v in r
        ]
        self.assertEqual(held.count(text), 2)

    def test_rejected_snapshots(self):
        good = {"Item": {"X": {"tags": []}}, "attempt": attempt()}
        self.relations(good)
        boxed = {
            "Item": {"X": {"tags": [], "owner": "B"}},
            "Box": {"B": {"about": "X"}},
            "journal": ["B"],
            "attempt": attempt(cites=["B"]),
        }
        self.relations(boxed)
        for snapshot, fragment in (
            (
                {"Item": {"X": {"tags": [], "size": "3"}}, "attempt": attempt()},
                "must be an integer",
            ),
            (
                {"Item": {"X": {"tags": [], "size": True}}, "attempt": attempt()},
                "must be an integer",
            ),
            (
                {"Item": {"X": {"tags": [], "size": 2**31}}, "attempt": attempt()},
                "Item X.size: 2147483648 does not fit the 32 bits of an int",
            ),
            (
                {
                    "Item": {"X": {"tags": [], "size": -(2**31) - 1}},
                    "attempt": attempt(),
                },
                "Item X.size: -2147483649 does not fit the 32 bits of an int",
            ),
            (
                {"Item": {"X": {"tags": [], "owner": "nowhere"}}, "attempt": attempt()},
                "unknown identity",
            ),
            (
                {
                    "Item": {"X": {"tags": [], "owner": "Y"}, "Y": {"tags": []}},
                    "attempt": attempt(),
                },
                "must refer to a Box",
            ),
            (
                {"Item": {"X": {"tags": [], "colour": "red"}}, "attempt": attempt()},
                "undeclared fields",
            ),
            ({"Gadget": {"X": {}}, "attempt": attempt()}, "undeclared kind"),
            (
                {"Item": {"X": {"tags": []}}, "attempt": attempt(cites=["X"])},
                "not a known record",
            ),
            ({"Item": {"X": {"tags": []}}}, "no attempt"),
            (
                {"Item": {"X": {"tags": []}}, "Box": {"X": {}}, "attempt": attempt()},
                "is used by",
            ),
            (boxed | {"Box": {"B": {}}}, "Box B lacks about"),
            (boxed | {"Box": {"B": {"about": "B"}}}, "must refer to a Item"),
            (boxed | {"journal": []}, "records ['B'] are not in the journal"),
            (boxed | {"journal": ["B", "B"]}, "journal lists B twice"),
            (boxed | {"journal": ["X"]}, "journal entry X is not a known record"),
            (
                boxed
                | {"journal": ["B", {"id": "E", "event": "gone", "subject": "X"}]},
                "records undeclared event gone",
            ),
            (
                boxed
                | {"journal": ["B", {"id": "B", "event": "check", "subject": "X"}]},
                "reuses the identity of a Box",
            ),
            (
                boxed
                | {"journal": ["B", {"id": "E", "event": "check", "subject": "B"}]},
                "must refer to a Item, not a Box",
            ),
            (
                boxed
                | {
                    "journal": [
                        "B",
                        {
                            "id": "E",
                            "event": "check",
                            "subject": "X",
                            "payload": {"x": 1},
                        },
                    ]
                },
                "undeclared fields ['x']",
            ),
            (
                good | {"attempt": attempt() | {"payload": {"x": 1}}},
                "check carries no ['x']",
            ),
            (good | {"passed": [["X", "fast"]]}, "undeclared check fast"),
        ):
            with (
                self.subTest(fragment=fragment),
                self.assertRaises(SnapshotError) as caught,
            ):
                self.relations(snapshot)
            self.assertIn(fragment, str(caught.exception))

    def test_singletons(self):
        header = (
            HEADER
            + "\none settings:\n    mode: text\n\none session?:\n    owner: text\n"
        )
        contract, _ = compile_text(probe(MINIMAL, header=header))
        base = {"Item": {"X": {"tags": []}}, "attempt": attempt()}
        settings = {"settings": {"S": {"mode": "a"}}}
        to_relations(contract, base | settings)
        to_relations(contract, base | settings | {"session": {"T": {"owner": "o"}}})
        for snapshot, fragment in (
            (base, "required singleton settings is missing"),
            (
                base | {"settings": {"S": {"mode": "a"}, "U": {"mode": "b"}}},
                "has 2 instances",
            ),
        ):
            with (
                self.subTest(fragment=fragment),
                self.assertRaises(SnapshotError) as caught,
            ):
                to_relations(contract, snapshot)
            self.assertIn(fragment, str(caught.exception))

    def test_required_field(self):
        contract, _ = compile_text(
            probe(MINIMAL, header=HEADER.replace("label: text?", "label: text"))
        )
        with self.assertRaises(SnapshotError) as caught:
            to_relations(contract, {"Item": {"X": {"tags": []}}, "attempt": attempt()})
        self.assertIn("lacks required field label", str(caught.exception))


class Presence(unittest.TestCase):
    """`?`, `exists`, and `when exists`."""

    def contributions(self, snapshot) -> set[str]:
        contract, program = compile_text(probe())
        to_relations(contract, snapshot)  # the reader refuses a malformed snapshot
        tables = program.answer(snapshot, None)
        return {code for code, _ in tables["contribution"]}

    def test_missing_values_fail_every_marked_or_guarded_comparison(self):
        # No label, size, or owner; one tag, so only the missing label can fail `in`.
        got = self.contributions({"Item": {"X": {"tags": ["a"]}}, "attempt": attempt()})
        failing = {
            "eq_fails",
            "ne_fails",
            "gt_fails",
            "in_fails",
            "exists_fails",
            "and_fails",
        }
        # The missing owner fails its some, judged, and both counts, even `< 1`, which a
        # missing list counted as empty would pass. The guarded scope does not apply.
        owner = {"some_fails", "judged_fails", "pairs_fails", "zero_fails"}
        self.assertEqual(got, failing | owner)

    def test_present_values(self):
        snapshot = {
            "Item": {"X": {"label": "a", "size": 1, "tags": ["a", "a"], "owner": "B"}},
            "Box": {"B": {"about": "X", "labels": []}},
            "journal": ["B"],
            "judged": [["B", "approved"]],
            "attempt": attempt(),
        }
        # An empty owner list fails some, the pair count, and tagged.
        got = self.contributions(snapshot)
        self.assertEqual(got, {"some_fails", "pairs_fails", "capture_fails"})
        # Two equal labels count twice through the owner reference: a list position
        # left unnamed inside the aggregate would merge them.
        snapshot["Box"]["B"]["labels"] = ["a", "a"]
        self.assertEqual(self.contributions(snapshot), {"count_fails", "zero_fails"})

    def test_define_variable_is_not_captured(self):
        snapshot = {
            "Item": {"X": {"label": "a", "size": 1, "tags": ["a", "b"], "owner": "B"}},
            "Box": {"B": {"about": "X", "labels": ["a"]}},
            "journal": ["B"],
            "judged": [["B", "approved"]],
            "attempt": attempt(),
        }
        # Tag b is not among the owner's labels; `some(t ... where t == t)` would hide that.
        self.assertIn("capture_fails", self.contributions(snapshot))


class Groups(unittest.TestCase):
    def membership(self, events: str) -> list[tuple[str, str]]:
        contract, _ = compile_text(probe("", ["denied", "uncited"], HEADER + events))
        return sorted(
            (group.name, event)
            for group in contract.groups.values()
            for event, _ in group.members
        )

    def test_both_forms_state_the_same_membership(self):
        listed = (
            "events:\n    done(Item)\n    undone(Item)\n\ngroup ends: done, undone\n"
        )
        in_place = (
            "events:\n    group ends:\n        done(Item)\n        undone(Item)\n"
        )
        self.assertEqual(self.membership(listed), self.membership(in_place))
        self.assertEqual(len(self.membership(in_place)), 2)

    def test_a_block_of_a_group_binds_its_events_in_both_forms(self):
        # The evaluator reports the line of the group's block for an event of the group, and for no other event.
        block = (
            "guard for ends(x):\n    requires:\n        exists x.label else no_label\n"
        )
        codes = ["denied", "uncited", "no_label"]
        for events in (
            "events:\n    done(Item)\n    undone(Item)\n\ngroup ends: done, undone\n",
            "events:\n    group ends:\n        done(Item)\n        undone(Item)\n",
        ):
            text = probe(block, codes, HEADER + events)
            contract, program = compile_text(text)
            for event, reported in (("done", 1), ("undone", 1), ("check", 0)):
                with self.subTest(events=events, event=event):
                    snapshot = {
                        "Item": {"X": {}},
                        "attempt": attempt() | {"event": event},
                    }
                    to_relations(contract, snapshot)
                    found = program.answer(snapshot, None)["contribution"]
                    self.assertEqual(
                        [code for code, _ in found].count("no_label"), reported
                    )


class SharedEvidenceAndOtherwise(unittest.TestCase):
    def run_shared(self, items, boxes, cites=("B",)) -> list[tuple[str, int]]:
        contract = parse_text(SHARED, "shared.md")
        program = asked.contract(contract)
        boxes = {ident: {"about": "X"} | fields for ident, fields in boxes.items()}
        snapshot = {
            "Item": items,
            "Box": boxes,
            "journal": list(boxes),
            "attempt": attempt(cites=cites),
        }
        to_relations(contract, snapshot)  # the reader refuses a malformed snapshot
        tables = program.answer(snapshot, None)
        return sorted(
            (code, int(site.rsplit(":", 1)[1])) for code, site in tables["contribution"]
        )

    def test_missing_shared_evidence_is_reported_once_and_skips_otherwise(self):
        got = self.run_shared({"X": {}}, {}, cites=())
        line = line_of(SHARED, "box = item.owner")
        # The `when` cannot be evaluated without the box, so `otherwise` must not apply.
        self.assertEqual(got, [("no_box", line)])

    def test_otherwise_applies_when_no_sibling_when_holds(self):
        when, other = line_of(SHARED, 'label? == "x"'), line_of(SHARED, 'label? == "y"')
        self.assertEqual(
            self.run_shared({"X": {"owner": "B", "label": "x"}}, {"B": {"kind": "a"}}),
            [],
        )
        self.assertEqual(
            self.run_shared({"X": {"owner": "B", "label": "y"}}, {"B": {"kind": "a"}}),
            [("first_fails", when)],
        )
        self.assertEqual(
            self.run_shared({"X": {"owner": "B", "label": "x"}}, {"B": {"kind": "b"}}),
            [("other_fails", other)],
        )
        self.assertEqual(
            self.run_shared({"X": {"owner": "B", "label": "y"}}, {"B": {"kind": "b"}}),
            [],
        )

    def test_guards_read_shared_evidence_and_it_must_be_cited(self):
        got = self.run_shared({"X": {"owner": "B", "label": "y"}}, {"B": {"kind": "z"}})
        self.assertEqual([code for code, _ in got], ["second_fails"])
        got = self.run_shared(
            {"X": {"owner": "B", "label": "x"}}, {"B": {"kind": "a"}}, cites=()
        )
        self.assertEqual([code for code, _ in got], ["uncited"])


if __name__ == "__main__":
    unittest.main()
