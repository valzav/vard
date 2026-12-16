"""The cases of the evaluator of a contract: the snapshots of the engines probe (tests/scenarios/engines.md) and of small contracts for what the probe cannot hold beside its other lines, each with its answer, and the changes of the probe's contract that the check refuses.

The answers are recorded in tests/scenarios/engines.json, as the rows that the commands read: `outcome`, `contribution`, `witness`, `code_arg`, and `report_error`. A site is written as the line of its file.
"""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from unittest import mock

from vard import asked, check, evaluator
from vard import model as m
from vard.parse import CompileError, parse_file, parse_text

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "tests/scenarios/engines.md"
ANSWERS = ROOT / "tests/scenarios/engines.json"


GONE = object()  # in a case: the path holds nothing
P1 = {
    "id": "P1",
    "event": "prepare",
    "subject": "D1",
    "payload": {"operations": ["publish"], "round": 2},
}
R1 = {"id": "R1", "event": "refresh", "subject": "D1"}
U1 = {
    "id": "U1",
    "event": "publish",
    "subject": "D1",
    "payload": {"message": "m", "force": False},
}
A1 = {"id": "A1", "event": "archive", "subject": "T1"}
A2 = {"id": "A2", "event": "archive", "subject": "T2"}
BASE = {
    "config": {"K": {"strict": True, "limit": 5}},
    "Doc": {
        "D1": {
            "title": "Guide",
            "pages": 12,
            "open": True,
            "task": "T1",
            "tags": ["a", "b"],
            "sizes": [1, 2, 0, 4],
            "flags": [True],
        }
    },
    "Task": {"T1": {"kind": "chore", "notes": ["x"]}},
    "Grant": {"G1": {"about": "D1", "scopes": ["publish"], "level": 7}},
    "Review": {"V1": {"about": "D1", "verdict": "pass"}},
    "journal": ["G1", "V1", P1, R1],
    "passed": [["D1", "lint"]],
    "judged": [["D1", "clear"]],
    "attempt": {
        "actor": "agent",
        "event": "publish",
        "subject": "D1",
        "cites": ["G1", "V1", "P1"],
        "payload": {
            "message": "Guide (12)",
            "force": True,
            "labels": ["ui"],
            "copies": 2,
        },
    },
}
ARCHIVE = {"attempt": {"actor": "agent", "event": "archive", "subject": "T1"}}
COMMENT = {"attempt": {"actor": "agent", "event": "comment", "subject": "T1"}}
G2 = {"Grant.G2": {"about": "T1", "scopes": ["archive"], "level": 1}}
T2 = {"Task.T2": {"kind": "bug", "notes": []}}
L9 = {"config.K.limit": 9, "Grant.G1.level": 9}
P2 = {
    **P1,
    "payload": {"operations": ["publish"], "round": 2, "by": "ann", "done": True},
}
P3 = {**P1, "payload": {"operations": [], "round": 0, "by": "eve", "done": False}}
# Each case changes the base: a path through the snapshot, and what stands there then.
CASES = [
    {},
    {"Doc.D1.open": False},
    {"Doc.D1.open": False, "config.K.strict": False},
    {"attempt.payload.message": "Guide"},
    {"attempt.payload.force": False},
    {"Review.V1.verdict": "fail"},
    {"Review.V1.verdict": "fail", "attempt.payload.force": False},
    {"attempt.payload.labels": ["ui", "draft"]},
    {"attempt.payload.labels": GONE},
    {"Grant.G1.scopes": []},
    {"desk": {"O": {"owner": "ops"}}},
    {"desk": {"O": {"owner": "bob"}}},
    {"Doc.D1.tags": ["a"]},
    {"Doc.D1.tags": GONE, "config.K.strict": False},
    {"journal": ["G1", "V1", R1, P1, U1]},
    {"journal": ["G1", "V1", P1]},
    {"journal": ["G1", "V1", P1, A1, R1]},
    {"journal": ["G1", "V1", R1], "attempt.cites": ["G1", "V1"]},
    {
        "journal": [
            "G1",
            "V1",
            {**P1, "payload": {"operations": [], "round": 9, "by": "ann"}},
            R1,
        ]
    },
    {"Grant.G1.level": 3},
    {"Grant.G1.level": 5, "config.K.limit": 5},
    {"Doc.D1.sizes": [1, 9, 3, -2, 7]},
    {"Doc.D1.sizes": [], "Doc.D1.flags": [True, False]},
    {**T2},
    {**T2, "judged": [["T2", "clear"]]},
    {**T2, "journal": ["G1", "V1", P1, R1, A2]},
    {"attempt.payload.copies": GONE},
    {"attempt.payload.copies": 1, "passed": []},
    {"attempt.payload.copies": 5, "passed": []},
    {"judged": []},
    {"attempt.cites": []},
    {"attempt.cites": ["G1"]},
    {"Grant": GONE, "journal": ["V1", P1, R1], "attempt.cites": ["V1", "P1"]},
    {"Review": GONE, "journal": ["G1", P1, R1], "attempt.cites": ["G1", "P1"]},
    {"Grant": GONE, "Review": GONE, "journal": [P1, R1], "attempt.cites": []},
    {"attempt.actor": "host"},
    {"Doc.D1.pages": 5},
    {"Doc.D1.task": GONE},
    {"attempt.event": "banned", "attempt.payload": GONE},
    {"attempt.event": "nope", "attempt.payload": GONE},
    {"attempt.event": "refresh", "attempt.payload": GONE},
    {**ARCHIVE},
    {**ARCHIVE, **G2, "journal": ["G1", "V1", P1, R1, "G2"]},
    {**ARCHIVE, **G2, "journal": ["G1", "V1", P1, "G2"]},
    {**ARCHIVE, **G2, "journal": ["G1", "V1", P1, R1, "G2", U1]},
    {**ARCHIVE, **G2, "journal": ["G1", "V1", P1, R1, "G2", U1, A1]},
    {
        **ARCHIVE,
        **G2,
        "journal": ["G1", "V1", P1, R1, "G2", U1],
        "attempt.cites": ["G2", "U1"],
    },
    {
        **ARCHIVE,
        **G2,
        **T2,
        "attempt.subject": "T2",
        "journal": ["G1", "V1", P1, R1, "G2"],
    },
    {
        **ARCHIVE,
        **G2,
        "Doc.D1.open": False,
        "config.K.strict": False,
        "journal": ["G1", "V1", R1, "G2"],
    },
    {
        **ARCHIVE,
        **G2,
        "Doc.D1.open": False,
        "judged": [],
        "journal": ["G1", "V1", P1, R1, "G2"],
        "attempt.cites": ["G2"],
    },
    {**COMMENT},
    {**COMMENT, "Task.T1.kind": "bug"},
    {**COMMENT, "attempt.subject": "D1"},
    {**COMMENT, "attempt.actor": "host"},
    {**COMMENT, "attempt.actor": "host", "attempt.subject": "D1"},
    {**COMMENT, "journal": ["G1", "V1", P1, R1, A1]},
    {**L9},
    {**L9, "journal": ["G1", "V1", P2, R1]},
    {**L9, "journal": ["G1", "V1", P3, R1]},
    {
        **L9,
        "journal": ["G1", "V1", P3, R1],
        "Doc.D1.pages": 5,
        "attempt.payload.message": "Guide (5)",
    },
    {**L9, "Task.T1.notes": []},
    {**L9, "Doc.D1.task": GONE},
    {**L9, "journal": ["G1", "V1", R1], "attempt.cites": ["G1", "V1"]},
    {**L9, "Grant.G1.level": 0},
    {"Doc.D1.open": False, "Doc.D1.task": GONE, "Task": GONE},
    {"config.K.strict": False},
    {"Doc.D1.pages": 100, "attempt.payload.message": "Guide (100)"},
    {"Doc.D1.tags": ["pass", "b"]},
    {
        "Doc.D1.tags": ["pass", "b"],
        "Review": GONE,
        "journal": ["G1", P1, R1],
        "attempt.cites": ["G1", "P1"],
    },
    {"Review.V1.verdict": "hold"},
    {"attempt.payload.message": ""},
    {"Doc.D1.title": "", "attempt.payload.message": " (12)"},
    {"Doc.D1.title": 'Ünï ✓ "q"', "attempt.payload.message": 'Ünï ✓ "q" (12)'},
    {"Doc.D1.pages": -3, "attempt.payload.message": "Guide (-3)"},
    {**ARCHIVE, **G2, "Doc.D1.pages": 120, "journal": ["G1", "V1", P1, R1, "G2", U1]},
    {
        **ARCHIVE,
        **G2,
        "Doc.D1.pages": 120,
        "journal": ["G1", "V1", P1, R1, "G2", U1],
        "attempt.cites": ["G2", "U1"],
    },
]
REPORT = {
    "by": "summary",
    "headings": ["Outcome", "Findings"],
    "bodies": {"Outcome": "Done", "Findings": "None"},
    "statuses": [["done", "none"]],
}
REPORTS = [
    {},
    {"headings": ["Findings", "Outcome"]},
    {"headings": ["Outcome"]},
    {"headings": ["Outcome", "Findings", "More"]},
    {"headings": []},
    {"bodies": {"Outcome": "", "Findings": "None"}},
    {"bodies": {}},
    {"statuses": []},
    {"statuses": [["done", "none"], ["blocked", "closed"]]},
    {"statuses": [["done", "none"], ["done", "none"]]},
    {"statuses": [["question", "quiet"]]},
    {"statuses": [["blocked", "nope"]]},
    {"statuses": [["blocked", "other"]]},
    {"statuses": [["wait", "other"]]},
    {"statuses": [["blocked", "closed"]]},
    {
        "by": "brief",
        "headings": ["Summary"],
        "bodies": {"Summary": ""},
        "statuses": [["question", "quiet"]],
    },
    {"by": "brief"},
    {"by": "brief", "headings": ["Summary"], "statuses": []},
    {"by": "brief", "headings": ["Summary"], "statuses": [["question", "closed"]]},
]

# Changes of the probe's contract that the check refuses, each a list of pairs: a text of the contract, and the text that stands in its place.
REFUSALS = {
    "== of two types": [
        ("d.open == true  else closed", "d.pages == d.title  else closed")
    ],
    "> of texts": [("d.open == true  else closed", 'd.title > "a"  else closed')],
    "a call as a value": [('"{d.title} ({d.pages})"', '"{judged(d, clear)}"')],
    "a list as a value": [
        (
            'attempt.payload.message == "{d.title} ({d.pages})"',
            'attempt.payload.message == ["a"]',
        )
    ],
    "a payload that not every event carries": [
        (
            "about_doc(x, false) == config.strict  => disagrees",
            'attempt.payload.message == "a"  => disagrees',
        )
    ],
    "a payload list as one value": [
        ('"draft" not in attempt.payload.labels', 'attempt.payload.labels == "draft"')
    ],
    "attempt.subject": [
        ("attempt.operation in grant.scopes", "attempt.subject in grant.scopes")
    ],
    "a field that the event does not carry": [
        ("prep.round in [1, 2, 3]", "prep.nope in [1, 2, 3]")
    ],
    "a field of an entry of a group": [
        ("when exists any:", 'when exists any and any.message == "a":')
    ],
    "a field of a union": [
        ("x is Task  else doc_comment", 'x.kind == "bug"  else doc_comment')
    ],
    "a list as one value": [
        ("d.open == true  else closed", 'd.tags == "a"  else closed')
    ],
    "a payload that is no list": [
        (
            '"draft" not in attempt.payload.labels',
            '"draft" not in attempt.payload.message',
        )
    ],
    "the count of an entity": [
        (
            "config.strict == false or count(d.tags) >= 2",
            "config.strict == false or count(d) >= 2",
        )
    ],
    "the count of a text": [
        (
            "config.strict == false or count(d.tags) >= 2",
            "config.strict == false or count(d.title) >= 2",
        )
    ],
    "a number compared with a condition": [
        (
            'attempt.payload.force == (review.verdict == "pass")',
            'd.pages == (review.verdict == "pass")',
        )
    ],
    "a condition compared by <": [
        (
            'attempt.payload.force == (review.verdict == "pass")',
            'attempt.payload.force < (review.verdict == "pass")',
        )
    ],
    "judged of a text": [
        ("not judged(d, clear)  => unjudged", "not judged(d.title, clear)  => unjudged")
    ],
    "a text as a condition": [("ready  else idle", "t.kind  else idle")],
    "a quoted text as a condition": [("ready  else idle", '"a"  else idle')],
    "an item that shadows a name": [
        (
            "some(d: Doc where d.task? == t)  else plain",
            "some(t: Doc where t.open == true)  else plain",
        )
    ],
    "an argument of another kind": [
        ("let level = level_of(grant)", "let level = level_of(d)")
    ],
    "a field of a text argument": [
        (
            "let ready = recorded(refresh)",
            'let ready = recorded(refresh)\nlet odd(s: text) = s.kind == "a"',
        ),
        ("ready  else idle", 'odd("a")  else idle'),
    ],
    "a list as an argument of a code": [
        (
            "    c_holds                                               blocked",
            "    c_holds(tags: list[text])                             blocked",
        ),
        ("else c_holds", "else c_holds(d.tags)"),
    ],
    "an ensures section": [
        (
            "    citations:\n        review\n",
            "    citations:\n        review\n    ensures:\n        d.open == false\n",
        )
    ],
    "a let that reads itself": [
        ("let ready = recorded(refresh)", "let ready = ready or recorded(refresh)")
    ],
    "a problem of the check": [("ready  else idle", "nope == 1  else idle")],
    "a citation of a truth value": [
        ("    citations:\n        review\n", "    citations:\n        d.open\n")
    ],
    "a kind test of a number": [
        ("d.open == true  else closed", "d.pages is Doc  else closed")
    ],
    "a truth value after an entry": [
        ("latest(refresh) after latest(outward)", "d.open after latest(outward)")
    ],
    "an entry after a number": [
        ("latest(refresh) after latest(outward)", "latest(refresh) after d.pages")
    ],
    "what is recorded about a truth value": [
        (
            "not recorded(outward, about: t)",
            "not recorded(outward, about: config.strict)",
        )
    ],
    "the latest about a number": [
        ("let prep = latest(prepare, about: d)", "let prep = latest(prepare, about: 7)")
    ],
    "a number beyond 32 bits": [("d.pages < 100", "d.pages < 2147483648")],
    "evidence that binds an entity": [
        (
            "    evidence:\n        review =",
            "    evidence:\n        owner = d.task  else unprepared\n        review =",
        )
    ],
    "an argument of another form than its parameter": [
        ("else low_level(level, config.strict)", "else low_level(level, count(d.tags))")
    ],
}


# What the probe cannot hold beside its other lines: the head of a small contract, and
# for each case the lines after it with the snapshots whose answers are recorded.
SMALL = """contract small
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    denied        blocked
    uncited       blocked
    no_grant      blocked
    low           blocked
    failed        blocked
    said(m: text)  blocked

entity Doc:
    open: bool

record Grant by agent about Doc:
    level: int
    about: text?

record Review by agent about Doc:
    verdict: text

events:
    publish(Doc)
    archive(Doc)
"""
DOC = {"Doc": {"D1": {"open": True}}}
GRANT = {"Grant": {"G1": {"about": "D1", "level": 5}}}
REVIEW = {"Review": {"V1": {"about": "D1", "verdict": "fail"}}}


def attempt(event: str = "publish", cites: tuple[str, ...] = ()) -> dict:
    given = {"actor": "agent", "event": event, "subject": "D1", "cites": list(cites)}
    return {"attempt": given}


TWO_DECLARATIONS = """
evidence for publish(d):
    x = latest(Grant, about: d)  else no_grant
evidence for archive(d):
    x = latest(Grant, about: d)  else no_grant

event publish(d) by agent:
    requires:
        d.open  else low
event archive(d) by agent:
    requires:
        d.open  else low
"""
EXTRA = {
    "shared evidence of the name of the subject": (
        """
evidence for publish(d):
    grant = latest(Grant, about: d)  else no_grant

event publish(grant) by agent:
    requires:
        grant.level > 0  else low
""",
        [
            {**DOC, **GRANT, "journal": ["G1"], **attempt(cites=("G1",))},
            {**DOC, **attempt()},
        ],
    ),
    "a field of the name about": (
        """
event publish(d) by agent:
    let grant = latest(Grant, about: d)
    requires:
        missing grant.about  else low
""",
        [{**DOC, **GRANT, "journal": ["G1"], **attempt()}],
    ),
    "a name of two declarations of evidence, bound in a guard for both": (
        TWO_DECLARATIONS
        + """
guard for publish(d), archive(d):
    let x = latest(Review, about: d)
    requires:
        x.verdict? == "pass"  else failed
""",
        [
            {**DOC, **GRANT, "journal": ["G1"], **attempt(cites=("G1",))},
            {**DOC, **REVIEW, "journal": ["V1"], **attempt("archive")},
            {
                **DOC,
                **GRANT,
                **REVIEW,
                "journal": ["G1", "V1"],
                **attempt("archive", ("G1",)),
            },
        ],
    ),
    "a name of two declarations of evidence, the subject of a guard for both": (
        TWO_DECLARATIONS
        + """
guard for publish(x), archive(x):
    requires:
        x is Doc  else failed
""",
        [{**DOC, **GRANT, "journal": ["G1"], **attempt(cites=("G1",))}],
    ),
    "an outcome that never holds": (
        """
event publish(d) by agent:
    outcomes:
        d.open in []  => said("never")
        otherwise  => failed
""",
        [{**DOC, **attempt()}],
    ),
}


# A second head, for what the first has no declaration for: a union, an optional reference, a list, operations, and events that carry a field.
WIDE = """contract wide
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    denied        blocked
    uncited       blocked
    bad           blocked
    note(m: text, n: int?, b: bool)  blocked

type Target: Doc | Task

entity Doc:
    open: bool
    target: Target?
    tags: list[text]

entity Task:
    kind: text

record Grant by agent about Doc:
    level: int

events:
    publish(Doc)  operation "publish"
    comment(Target)  operation "comment"
    first(Doc)  operation "first"  carries copies: int
    second(Doc)  operation "second"  carries copies: int?

let five(g: Grant) = 5
"""
PLAIN = {"Doc": {"D1": {"open": True, "tags": ["a", "b"]}}}
TASK = {"Task": {"T1": {"kind": "bug"}}}


def on(event: str, subject: str = "D1", payload: dict | None = None) -> dict:
    given = {"actor": "agent", "event": event, "subject": subject, "cites": []}
    return {"attempt": given if payload is None else {**given, "payload": payload}}


OF_WIDE = {
    "a name of an optional reference that `is` narrows": (
        """
event publish(d) by agent:
    let x = d.target
    requires:
        x.open? == true and x is Doc  else bad
""",
        [
            {**PLAIN, **on("publish")},
            {
                "Doc": {"D1": {**PLAIN["Doc"]["D1"], "target": "T1"}},
                **TASK,
                **on("publish"),
            },
            {"Doc": {"D1": {**PLAIN["Doc"]["D1"], "target": "D1"}}, **on("publish")},
        ],
    ),
    "a field that is read beside the `is` that narrows its name": (
        """
event comment(x) by agent:
    requires:
        x.open == true and x is Doc  else bad
""",
        [{**PLAIN, **TASK, **on("comment", "T1")}, {**PLAIN, **on("comment")}],
    ),
    "the operation of an event that the contract does not declare": (
        """
guard for any(x):
    requires:
        attempt.operation == "publish"  else bad
""",
        [{**PLAIN, **on("nope")}, {**PLAIN, **on("publish")}],
    ),
    "a field that one event of a guard carries as optional": (
        """
guard for first(d), second(d):
    requires:
        exists attempt.payload.copies and attempt.payload.copies == 1  else bad
""",
        [
            {**PLAIN, **on("second", payload={})},
            {**PLAIN, **on("first", payload={"copies": 1})},
        ],
    ),
    "a name that is bound from evidence": (
        """
event publish(d) by agent:
    evidence:
        grant = latest(Grant, about: d)  else note("x", b, true)
    let b = five(grant)
    requires:
        d.open  else bad
""",
        [
            {**PLAIN, **on("publish")},
            {
                **PLAIN,
                "Grant": {"G1": {"about": "D1", "level": 5}},
                "journal": ["G1"],
                "attempt": {**on("publish")["attempt"], "cites": ["G1"]},
            },
        ],
    ),
    "an `all` whose `where` never holds": (
        """
event publish(d) by agent:
    requires:
        all tag in d.tags where tag in []:
            tag == "a"
        else bad
        when d.open == true:
            all tag in d.tags where tag in []:
                tag == "b"
            else note("x", 1, true)
""",
        [{**PLAIN, **on("publish")}],
    ),
}
EXTRA |= OF_WIDE


def small(name: str) -> m.Contract:
    head = WIDE if name in OF_WIDE else SMALL
    return parse_text(f"```contract\n{head}{EXTRA[name][0]}```\n", f"{name}.md")


def changed(base: dict, changes: dict) -> dict:
    made = copy.deepcopy(base)
    for path, value in changes.items():
        *owners, last = path.split(".")
        at = made
        for key in owners:
            at = at.setdefault(key, {})
        if value is GONE:
            at.pop(last, None)
        else:
            at[last] = copy.deepcopy(value)
    return made


def answer(contract: m.Contract, given: dict) -> dict[str, list[list[str]]]:
    """The rows that the commands read for a snapshot, with each site as its line."""
    tables = asked.contract(contract).answer(copy.deepcopy(given), None)
    file = contract.file + ":"
    return {
        name: sorted([str(x).replace(file, "") for x in row] for row in rows)
        for name, rows in tables.items()
    }


def recorded() -> dict:
    return json.loads(ANSWERS.read_text(encoding="utf-8"))


class Units(unittest.TestCase):
    def test_an_outcome_that_never_holds_has_no_contribution_to_take_out(self):
        tree = check.typed(small("an outcome that never holds"))
        (never,) = [s.id for s in tree.sites if s.code == "said"]
        kinds = [unit.kind for unit in evaluator.units(tree) if unit.site == never]
        self.assertEqual(kinds, ["argument"])

    def test_an_all_whose_where_never_holds_has_no_contribution_to_take_out(self):
        tree = check.typed(small("an `all` whose `where` never holds"))
        units = evaluator.units(tree)
        for site in tree.sites:
            if site.code in ("bad", "note"):
                found = [
                    (unit.kind, unit.part) for unit in units if unit.site == site.id
                ]
                arguments = [("argument", n) for n in range(3)]
                self.assertEqual(found, arguments if site.code == "note" else [])


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = parse_file(str(PROBE))
        cls.tree = check.typed(cls.contract)
        cls.snapshots = [changed(BASE, case) for case in CASES]
        cls.snapshots += [{"report": changed(REPORT, case)} for case in REPORTS]

    def test_each_case_has_its_recorded_answer(self):
        answers = recorded()["probe"]
        self.assertEqual(len(answers), len(self.snapshots))
        for n, (given, said) in enumerate(zip(self.snapshots, answers)):
            with self.subTest(n):
                self.assertEqual(answer(self.contract, given), said)

    def test_the_cases_reach_everything_that_the_contract_reports(self):
        reached = set()
        for given in self.snapshots:
            verdict = evaluator.decide(self.tree, given)
            reached |= {
                evaluator.Unit("contribution", s) for _, s in verdict.contributions
            }
            reached |= {
                evaluator.Unit("argument", s, p) for s, p, _ in verdict.arguments
            }
            reached |= {evaluator.Unit("error", s, text) for text, s in verdict.errors}
        units = evaluator.units(self.tree)
        self.assertEqual([unit for unit in units if unit not in reached], [])

    def test_a_value_that_is_missing_has_a_type_that_says_so(self):
        read = evaluator._Run.value
        wrong = []

        def value(run, node, env):
            found = read(run, node, env)
            if found is None and not node.type.optional:
                wrong.append(node)
            return found

        trees = [(self.tree, self.snapshots[: len(CASES)])]
        trees += [(check.typed(small(name)), EXTRA[name][1]) for name in EXTRA]
        with mock.patch.object(evaluator._Run, "value", value):
            for tree, snapshots in trees:
                for given in snapshots:
                    evaluator.decide(tree, given)
        self.assertEqual(wrong, [])

    def test_the_check_refuses_each_changed_contract(self):
        source = PROBE.read_text(encoding="utf-8")
        for name, changes in REFUSALS.items():
            with self.subTest(name):
                text = source
                for old, new in changes:
                    self.assertIn(old, text)
                    text = text.replace(old, new, 1)
                with self.assertRaises(CompileError):
                    check.typed(parse_text(text, str(PROBE)))


class Small(unittest.TestCase):
    def test_each_snapshot_of_a_small_contract_has_its_recorded_answer(self):
        answers = recorded()["small"]
        self.assertEqual(sorted(answers), sorted(EXTRA))
        for name, (_, snapshots) in EXTRA.items():
            contract = small(name)
            self.assertEqual(len(answers[name]), len(snapshots), name)
            for n, (given, said) in enumerate(zip(snapshots, answers[name])):
                with self.subTest(name, n=n):
                    self.assertEqual(answer(contract, given), said)


if __name__ == "__main__":
    unittest.main()
