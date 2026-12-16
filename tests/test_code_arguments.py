"""The arguments of the code that a line of a contract or a requirement of an
application event reports (docs/language-reference.md §2.7 and §4.11): a refusal
carries them, each in the form that a snapshot gives a value of its type."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from vard import application, asked, check, decide, scenarios
from vard.parse import CompileError, parse_text
from vard.prepared import Prepared
from vard.schema import Schema

MODEL = """\
describe Probe

codes:
    denied                                 blocked
    held_first(item: Item)                 blocked
    item_missing                           blocked
    too_big(found: set[Item])              blocked
    over(limit: int, by: decimal(8, 2))    blocked
    named(label: text, urgent: bool)       blocked
    held(item: Item, note: text?)          blocked
    small(limit: int)                      blocked
    high(value: decimal(8, 2))             blocked
    listed(found: set[Item])               blocked
    counted(n: int, payload: json)         blocked

entity Item:
    id: int identity
    name: text
    size: int
    note: text?

state items: set[Item]

contract probe
    actors: staff
    default deny: denied
    events: go, pick, first, each, divide, both, tally, sized

event go(limit: int, price: decimal(8, 2), label: text, urgent: bool) by staff:
    let big = {i in before.items where i.size > limit}
    requires:
        count(big) == 0  else too_big(big)
        price <= 10  else over(limit, price - 10)
        label != "bad"  else named(label, urgent)

event pick(id: int, max: int) by staff:
    let item = before.items[id]
    requires:
        exists item  else item_missing
        item.size <= max  else held(item, item.note)

event first(id: int, max: int) by staff:
    let item = before.items[id]
    requires:
        exists item  else item_missing
        max > 0  else held_first(item)

event each(limit: int) by staff:
    requires:
        all i in before.items:
            i.size >= limit
        else small(limit)

event divide(a: decimal(8, 2), b: decimal(8, 2)) by staff:
    requires:
        a < 100  else high(round(a / b, 2))

event both(a: int, b: int) by staff:
    let lamp = before.items[1]
    requires:
        exists lamp  else item_missing
        a > 0  else listed({lamp})
        when b > 0:
            a > 5  else listed({i in before.items where i.size > b})

event tally(n: int, payload: json) by staff:
    requires:
        n < 0  else counted(n + 1, payload)

event sized(n: int where value > 0 else small(1)) by staff:
    requires:
        n < 100  else item_missing
"""

# A rule that gives one argument: its line and the argument's position.
RULE = re.compile(r".*:(?P<line>\d+): argument (?P<position>\d+)$")

ITEMS = {
    "1": {"name": "Lamp", "size": 3},
    "2": {"name": "Desk", "size": 9, "note": "heavy"},
    "10": {"name": "Sofa", "size": 12},
}


def line_of(fragment: str, source: str = MODEL) -> int:
    return next(i for i, line in enumerate(source.splitlines(), 1) if fragment in line)


class Arguments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = str(Path(cls.tmp.name, "probe.vard"))
        Path(cls.path).write_text(MODEL)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def decide(self, event: str, args: dict, items: dict | None = None):
        attempt = {"actor": "staff", "event": event, "args": args}
        state = {"items": ITEMS if items is None else items}
        snapshot = {"state": state, "attempt": attempt}
        return decide.decide(self.path, json.dumps(snapshot))

    def refused(self, event: str, args: dict, items: dict | None = None):
        """The code of a refusal and the values of its arguments, by line."""
        d = self.decide(event, args, items)
        self.assertEqual(d.decision, "refused", d.error)
        self.assertEqual([a["site"] for a in d.arguments], d.sites)
        lines = [int(a["site"].rsplit(":", 1)[1]) for a in d.arguments]
        return d.code, dict(zip(lines, [a["values"] for a in d.arguments]))

    def test_a_set_of_records_gives_the_identity_of_each_in_order(self):
        args = {"limit": 5, "price": "3", "label": "ok", "urgent": False}
        self.assertEqual(
            self.refused("go", args),
            ("too_big", {line_of("else too_big"): {"found": [2, 10]}}),
        )

    def test_a_value_takes_the_form_that_a_snapshot_gives_its_type(self):
        args = {"limit": 20, "price": "12.50", "label": "ok", "urgent": False}
        self.assertEqual(
            self.refused("go", args),
            ("over", {line_of("else over"): {"limit": 20, "by": "2.5"}}),
        )
        args = {"limit": 20, "price": "3", "label": "bad", "urgent": True}
        self.assertEqual(
            self.refused("go", args),
            ("named", {line_of("else named"): {"label": "bad", "urgent": True}}),
        )

    def test_a_value_takes_the_form_of_its_parameter_not_of_its_computation(self):
        # A computed int is decimal text in the program, and a json value is its
        # canonical text.
        self.assertEqual(
            self.refused("tally", {"n": 10, "payload": {"b": [1, "x"], "a": None}}),
            (
                "counted",
                {
                    line_of("else counted"): {
                        "n": 11,
                        "payload": {"a": None, "b": [1, "x"]},
                    }
                },
            ),
        )

    def test_a_refinement_s_code_gives_no_arguments(self):
        d = self.decide("sized", {"n": 0})
        self.assertEqual((d.code, d.arguments), ("small", []))
        self.assertNotIn("arguments", d.message())

    def test_a_record_is_its_identity_and_an_optional_value_may_be_missing(self):
        at = line_of("else held(")
        self.assertEqual(
            self.refused("pick", {"id": 2, "max": 5}),
            ("held", {at: {"item": 2, "note": "heavy"}}),
        )
        self.assertEqual(
            self.refused("pick", {"id": 10, "max": 5}),
            ("held", {at: {"item": 10, "note": None}}),
        )

    def test_an_all_block_gives_its_arguments_once(self):
        # Two items fail, and the block reports at the line of its `all`.
        self.assertEqual(
            self.refused("each", {"limit": 10}),
            ("small", {line_of("all i in before.items"): {"limit": 10}}),
        )

    def test_each_reporting_line_gives_its_own_arguments(self):
        first, second = line_of("else listed({lamp})"), line_of("where i.size > b")
        self.assertEqual(
            self.refused("both", {"a": 0, "b": 5}),
            ("listed", {first: {"found": [1]}, second: {"found": [2, 10]}}),
        )
        self.assertEqual(
            self.refused("both", {"a": 3, "b": 5}),
            ("listed", {second: {"found": [2, 10]}}),
        )

    def test_an_admitted_attempt_and_a_code_without_parameters_give_none(self):
        admitted = self.decide("each", {"limit": 1})
        self.assertEqual((admitted.decision, admitted.arguments), ("admitted", []))
        missing = self.decide("pick", {"id": 7, "max": 5})
        self.assertEqual((missing.code, missing.arguments), ("item_missing", []))

    def test_a_line_contributes_nothing_while_a_read_of_its_arguments_is_missing(self):
        # `held_first` ranks above `item_missing`, and its condition does not read the
        # item; it reports only where its argument has a value.
        self.assertEqual(
            self.refused("first", {"id": 2, "max": 0}),
            ("held_first", {line_of("else held_first"): {"item": 2}}),
        )
        d = self.decide("first", {"id": 7, "max": 0})
        self.assertEqual((d.code, d.arguments), ("item_missing", []))

    def test_an_error_in_an_argument_is_an_error_only_where_its_line_fails(self):
        self.assertTrue(self.decide("divide", {"a": "9", "b": "0"}).admitted)
        erred = self.decide("divide", {"a": "200", "b": "0"})
        self.assertEqual(erred.decision, "error")
        self.assertIn(f"probe.vard:{line_of('else high')}", erred.error or "")
        self.assertEqual(
            self.refused("divide", {"a": "200", "b": "3"}),
            ("high", {line_of("else high"): {"value": "66.67"}}),
        )

    def test_the_message_names_the_arguments(self):
        args = {"limit": 5, "price": "3", "label": "ok", "urgent": False}
        self.assertTrue(
            self.decide("go", args).message().endswith("; arguments: found = [2, 10]")
        )
        d = self.decide("pick", {"id": 10, "max": 5})
        self.assertTrue(d.message().endswith("; arguments: item = 10, note = null"))


class Lowering(unittest.TestCase):
    def schema(self, source: str, tmp: str) -> Schema:
        path = Path(tmp, "probe.vard")
        path.write_text(source)
        return Schema(application.load(str(path)))

    def test_a_mutation_run_takes_out_each_argument_of_an_admission(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = asked.event(Prepared(self.schema(MODEL, tmp)), "go")
        units = [unit for unit in program.units if unit.kind == "argument"]
        # One unit for the set, and one for each of the four values.
        self.assertEqual(len(units), 5)
        self.assertFalse(any("code arguments" in note for note in program.notes))

    def test_a_set_of_values_and_a_patch_are_each_one_argument(self):
        source = """\
describe Forms

codes:
    denied                      blocked
    names(found: set[text])     blocked
    shaped(patch: ItemPatch)    blocked

entity Item:
    id: int identity
    size: int

input ItemPatch: partial Item[size]

state items: set[Item]

contract forms
    actors: staff
    default deny: denied
    events: tag, patch

event tag(a: int) by staff:
    requires:
        a > 0  else names({"x", "y"})

event patch(id: int, p: ItemPatch) by staff:
    requires:
        id > 0  else shaped(p)
"""
        # A reference spells each such argument as a call of an effect does (§4.13), so a mutation run takes each out as one unit.
        with tempfile.TemporaryDirectory() as tmp:
            schema = self.schema(source, tmp)
            for event in ("tag", "patch"):
                with self.subTest(event):
                    program = asked.event(Prepared(schema), event)
                    units = [u for u in program.units if u.kind == "argument"]
                    self.assertEqual(len(units), 1)

    def test_arguments_on_a_refinement_and_on_an_invariant_are_noted(self):
        source = """\
describe Sized

codes:
    denied           blocked
    small(n: int)    blocked

entity Item:
    id: int identity
    size: int where value >= 0 else small(0)

state items: set[Item]
    invariant:
        count(items) < 9  else small(9)

contract sized
    actors: staff
    default deny: denied
    events: sized

event sized(n: int where value > 0 else small(1)) by staff:
    requires:
        n < 9  else small(n)
"""
        note = "code arguments are lowered only on a requirement of an event"
        with tempfile.TemporaryDirectory() as tmp:
            schema = self.schema(source, tmp)
            event = asked.event(Prepared(schema), "sized")
            state = asked.state(Prepared(schema))
        for program in (event, state):
            self.assertEqual(sum(note in n for n in program.notes), 1, program.notes)
        self.assertEqual(
            {site.rsplit(":", 1)[1] for site in event.arguments},
            {str(line_of("else small(n)", source))},
        )
        self.assertEqual(state.arguments, {})


class Scenarios(unittest.TestCase):
    """A Markdown scenario states the arguments of the reported code."""

    def suite(self, tmp: str, expected: list[str]) -> scenarios.Suite:
        model = Path(tmp, "probe.vard")
        model.write_text(MODEL)
        base = {"state": {"items": ITEMS}, "attempt": {"actor": "staff"}}
        cases = [
            {
                "name": "Two items are too big",
                "base": "b",
                "expect": "too_big",
                "arguments": expected,
                "set": {
                    "attempt.event": "go",
                    "attempt.args": {
                        "limit": 5,
                        "price": "3",
                        "label": "ok",
                        "urgent": False,
                    },
                },
            },
            {
                "name": "A label is refused with its text and a bool",
                "base": "b",
                "expect": "named",
                "arguments": ['named("bad", true)'],
                "set": {
                    "attempt.event": "go",
                    "attempt.args": {
                        "limit": 20,
                        "price": "3",
                        "label": "bad",
                        "urgent": True,
                    },
                },
            },
            {
                "name": "An item without a note is held",
                "base": "b",
                "expect": "held",
                "arguments": ["held(10, absent)"],
                "set": {
                    "attempt.event": "pick",
                    "attempt.args": {"id": 10, "max": 5},
                },
            },
            {
                "name": "A missing item reports a code without parameters",
                "base": "b",
                "expect": "item_missing",
                "arguments": [],
                "set": {
                    "attempt.event": "pick",
                    "attempt.args": {"id": 7, "max": 5},
                },
            },
            {
                "name": "A json value is written as its text",
                "base": "b",
                "expect": "counted",
                "arguments": ['counted(11, "{\\"a\\":1}")'],
                "set": {
                    "attempt.event": "tally",
                    "attempt.args": {"n": 10, "payload": {"a": 1}},
                },
            },
        ]
        lines = ["```toml", "# base: b", _toml(base), "```"]
        for case in cases:
            lines += ["", "```toml", _toml(case), "```"]
        path = Path(tmp, "scenarios.md")
        path.write_text("\n".join(lines) + "\n")
        return scenarios.suite(str(model), str(path))

    def test_a_scenario_states_exactly_the_arguments_of_the_reported_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = scenarios.run(self.suite(tmp, ["too_big({2, 10})"]))
            self.assertEqual([r.problems for r in results], [[]] * 5)
            wrong = scenarios.run(self.suite(tmp, ["too_big({2})"]))
        self.assertEqual(
            wrong[0].problems,
            ["expected the arguments ['too_big({2})'], got ['too_big({2, 10})']"],
        )

    def test_a_scenario_of_a_loaded_state_states_no_arguments(self):
        base = {"b": {"state": {"items": {}}}}
        sc = {"name": "n", "base": "b", "load": "valid", "arguments": []}
        with self.assertRaisesRegex(
            scenarios.ScenarioError, "checks a loaded state, not an attempt"
        ):
            scenarios.build_model(base, sc)

    def test_a_mutation_run_takes_out_each_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = self.suite(tmp, ["too_big({2, 10})"])
            survivors = scenarios.mutate(suite)
        # An argument goes undetected only where no scenario states its value:
        # no scenario reports `over`, and the one of `held` has no note.
        found = [RULE.match(unit) for unit in survivors]
        over, held = line_of("else over"), line_of("else held(")
        self.assertEqual(
            sorted((int(m["line"]), int(m["position"])) for m in found if m),
            [(over, 0), (over, 1), (held, 1)],
        )


CONTRACT = """\
# Probe

```contract
contract probe
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    boxed(box: Box)                        blocked
    no_box(item: Item, tag: text?)         blocked
    oversized(size: int, limit: int)       blocked
    flagged(urgent: bool, label: text?)    blocked
    tagged(item: Item)                     blocked
    held(box: Box)                         blocked
    denied                                 blocked
    uncited                                blocked

entity Item:
    label: text?
    size: int
    urgent: bool
    tags: list[text]

record Box by agent about Item:
    limit: int

events:
    check(Item)

event check(item) by agent:
    evidence:
        box = latest(Box, about: item)  else no_box(item, item.label)
    requires:
        item.size > 0  else boxed(box)
        item.size <= box.limit  else oversized(item.size, box.limit)
        not item.urgent  else flagged(item.urgent, item.label)
        all t in item.tags:
            t != "bad"
        else tagged(item)
    outcomes:
        item.label? == "hold"  => held(box)
```
"""


class ContractArguments(unittest.TestCase):
    """A refusal of a contract carries the arguments of its code."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = str(Path(cls.tmp.name, "probe.md"))
        Path(cls.path).write_text(CONTRACT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def decide(self, item: dict | None = None, box: bool = True):
        fields = {"label": "x", "size": 3, "urgent": False, "tags": ["a"]}
        fields |= item or {}
        fields = {k: v for k, v in fields.items() if v is not None}
        cites = ["b1"] if box else []
        snapshot = {
            "Item": {"i1": fields},
            "Box": {"b1": {"about": "i1", "limit": 5}} if box else {},
            "journal": cites,
            "passed": [],
            "judged": [],
            "attempt": {
                "actor": "agent",
                "event": "check",
                "subject": "i1",
                "cites": cites,
                "payload": {},
            },
        }
        return decide.decide(self.path, json.dumps(snapshot))

    def refused(self, fragment: str, item: dict | None = None, box: bool = True):
        """The code of a refusal and the values of its one reporting line, which
        holds the fragment."""
        d = self.decide(item, box)
        self.assertEqual(d.decision, "refused", d.error)
        site = f"{self.path}:{line_of(fragment, CONTRACT)}"
        self.assertEqual([a["site"] for a in d.arguments], [site])
        return d.code, d.arguments[0]["values"]

    def test_a_requirement_gives_numbers_booleans_and_text(self):
        self.assertTrue(self.decide().admitted)
        self.assertEqual(
            self.refused("else oversized", {"size": 9}),
            ("oversized", {"size": 9, "limit": 5}),
        )
        self.assertEqual(
            self.refused("else flagged", {"urgent": True}),
            ("flagged", {"urgent": True, "label": "x"}),
        )

    def test_an_optional_parameter_without_a_value_is_null(self):
        self.assertEqual(
            self.refused("else flagged", {"urgent": True, "label": None}),
            ("flagged", {"urgent": True, "label": None}),
        )

    def test_an_evidence_code_gives_its_arguments_while_the_evidence_is_missing(self):
        self.assertEqual(
            self.refused("else no_box", box=False),
            ("no_box", {"item": "i1", "tag": "x"}),
        )
        self.assertEqual(
            self.refused("else no_box", {"label": None}, box=False),
            ("no_box", {"item": "i1", "tag": None}),
        )

    def test_a_record_is_its_identity(self):
        self.assertEqual(
            self.refused("else boxed", {"size": 0}), ("boxed", {"box": "b1"})
        )

    def test_a_text_holds_a_tab_a_line_break_and_the_character_zero(self):
        text = "a\tb\r\nc\0d"
        self.assertEqual(
            self.refused("else flagged", {"urgent": True, "label": text}),
            ("flagged", {"urgent": True, "label": text}),
        )

    def test_a_quoted_text_of_the_source_holds_a_tab(self):
        source = CONTRACT.replace(
            "flagged(item.urgent, item.label)", 'flagged(item.urgent, "a\tb")'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.md")
            path.write_text(source)
            snapshot = {
                "Item": {"i1": {"size": 3, "urgent": True, "tags": []}},
                "Box": {"b1": {"about": "i1", "limit": 5}},
                "journal": ["b1"],
                "attempt": {
                    "actor": "agent",
                    "event": "check",
                    "subject": "i1",
                    "cites": ["b1"],
                },
            }
            d = decide.decide(str(path), json.dumps(snapshot))
        self.assertEqual(d.code, "flagged", d.error)
        self.assertEqual(d.arguments[0]["values"], {"urgent": True, "label": "a\tb"})

    def test_a_line_is_suppressed_while_evidence_that_its_arguments_read_is_missing(
        self,
    ):
        # `boxed` ranks first and its condition does not read the box; without the
        # box it reports nothing, and the evidence's own code reports.
        self.assertEqual(
            self.refused("else no_box", {"size": 0}, box=False),
            ("no_box", {"item": "i1", "tag": "x"}),
        )

    def test_an_all_block_gives_its_arguments_beside_its_witnesses(self):
        d = self.decide({"tags": ["a", "bad"]})
        self.assertEqual(
            (d.code, d.witnesses, [a["values"] for a in d.arguments]),
            ("tagged", ["bad"], [{"item": "i1"}]),
        )
        self.assertTrue(
            d.message().endswith('; counterexamples: bad; arguments: item = "i1"')
        )

    def test_an_outcome_gives_its_arguments(self):
        self.assertEqual(
            self.refused("=> held", {"label": "hold"}), ("held", {"box": "b1"})
        )

    def test_a_mutation_run_takes_out_each_argument_and_a_contract_notes_nothing(self):
        program = asked.contract(parse_text(CONTRACT, "probe.md"))
        units = [unit for unit in program.units if unit.kind == "argument"]
        self.assertEqual(len(units), 9)
        self.assertEqual(program.notes, [])

    def test_a_list_as_an_argument_does_not_lower(self):
        source = CONTRACT.replace(
            "    held(box: Box)                         blocked\n",
            "    held(box: Box)                         blocked\n"
            "    listed(tags: list[text])               blocked\n",
        ).replace(
            "        not item.urgent  else flagged(item.urgent, item.label)\n",
            "        not item.urgent  else listed(item.tags)\n",
        )
        with self.assertRaisesRegex(
            CompileError, "a list as an argument of a code is not supported"
        ) as raised:
            check.typed(parse_text(source, "probe.md"))
        self.assertEqual(raised.exception.line, line_of("else listed", source))


BINDINGS = """\
# Probe

```contract
contract probe
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    positive(flag: bool)    blocked
    noted(note: text)       blocked
    no_box                  blocked
    denied                  blocked
    uncited                 blocked

entity Item:
    size: int

record Box by agent about Item:
    note: text

events:
    measure(Item)
    read(Item)

event measure(item) by agent:
    requires:
        item.size < 0  else positive(item.size > 5)

event read(item) by agent:
    evidence:
        box = latest(Box, about: item)  else no_box
    let note = box.note
    let copy = note
    requires:
        item.size < 0  else noted(copy)
```
"""


class ContractArgumentForms(unittest.TestCase):
    """A truth value as an argument, and an argument that a local binding names."""

    def decide(self, source: str, event: str, size: int, box: bool = True):
        cites = ["b1"] if box else []
        snapshot = {
            "Item": {"i1": {"size": size}},
            "Box": {"b1": {"about": "i1", "note": "n1"}} if box else {},
            "journal": cites,
            "attempt": {
                "actor": "agent",
                "event": event,
                "subject": "i1",
                "cites": cites,
                "payload": {},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.md")
            path.write_text(source)
            d = decide.decide(str(path), json.dumps(snapshot))
        return d.code, [a["values"] for a in d.arguments], d.error

    def test_a_truth_value_is_true_where_its_condition_holds_and_false_elsewhere(self):
        self.assertEqual(
            self.decide(BINDINGS, "measure", 9), ("positive", [{"flag": True}], None)
        )
        self.assertEqual(
            self.decide(BINDINGS, "measure", 3), ("positive", [{"flag": False}], None)
        )

    def test_a_line_depends_on_the_evidence_that_a_binding_of_its_arguments_reads(
        self,
    ):
        # `noted` ranks above `no_box`. Its argument reads the box through two local
        # bindings, so without the box it reports nothing.
        self.assertEqual(
            self.decide(BINDINGS, "read", 3), ("noted", [{"note": "n1"}], None)
        )
        self.assertEqual(
            self.decide(BINDINGS, "read", 3, box=False), ("no_box", [], None)
        )

    def test_a_truth_value_goes_only_to_a_bool_parameter(self):
        source = BINDINGS.replace("positive(flag: bool) ", "positive(flag: int)  ")
        with self.assertRaisesRegex(
            CompileError, "parameter flag of positive is int, not bool"
        ) as raised:
            check.typed(parse_text(source, "probe.md"))
        self.assertEqual(raised.exception.line, line_of("else positive", source))


EVIDENCE = """\
# Probe

```contract
contract probe
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    absent(flag: bool)                  blocked
    unnoted(note: text?, gone: bool)    blocked
    counted(n: text)                    blocked
    denied                              blocked
    uncited                             blocked

entity Item:
    size: int
    tags: list[text]

record Box by agent about Item:
    note: text

events:
    own(Item)
    shared(Item)

evidence for shared(x):
    box = latest(Box, about: x)  else absent(missing box)

event own(item) by agent:
    evidence:
        box = latest(Box, about: item)  else unnoted(box.note, missing box)

event shared(item) by agent:
    requires:
        item.size > 0  else denied
```
"""


class EvidenceCodeArguments(unittest.TestCase):
    """The code of an evidence reads the evidence of its scope as values that may be
    missing, also inside a condition."""

    def decide(self, event: str):
        snapshot = {
            "Item": {"i1": {"size": 1, "tags": []}},
            "Box": {},
            "journal": [],
            "attempt": {
                "actor": "agent",
                "event": event,
                "subject": "i1",
                "cites": [],
                "payload": {},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.md")
            path.write_text(EVIDENCE)
            d = decide.decide(str(path), json.dumps(snapshot))
        return d.code, [a["values"] for a in d.arguments], d.error

    def test_a_truth_value_about_the_missing_evidence_holds(self):
        self.assertEqual(
            self.decide("own"), ("unnoted", [{"note": None, "gone": True}], None)
        )

    def test_shared_evidence_gives_the_same(self):
        self.assertEqual(self.decide("shared"), ("absent", [{"flag": True}], None))

    def test_a_condition_written_as_a_bare_name_is_a_truth_value(self):
        source = EVIDENCE.replace(
            "    counted(n: text)                    blocked\n",
            "    counted(n: text)                    blocked\n"
            "    repeated(seen: bool)                blocked\n",
        ).replace(
            "        item.size > 0  else denied\n",
            "        item.size > 5  else repeated(already_recorded)\n",
        )
        snapshot = {
            "Item": {"i1": {"size": 1, "tags": []}},
            "Box": {"b1": {"about": "i1", "note": "n"}},
            "journal": ["b1"],
            "attempt": {
                "actor": "agent",
                "event": "shared",
                "subject": "i1",
                "cites": ["b1"],
                "payload": {},
            },
        }
        recorded = {"id": "v1", "event": "shared", "subject": "i1", "payload": {}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.md")
            path.write_text(source)
            first = decide.decide(str(path), json.dumps(snapshot))
            snapshot["journal"].append(recorded)
            again = decide.decide(str(path), json.dumps(snapshot))
        for decision, seen in ((first, False), (again, True)):
            self.assertEqual(
                (decision.code, [a["values"] for a in decision.arguments]),
                ("repeated", [{"seen": seen}]),
                decision.error,
            )

    def test_a_number_goes_only_to_an_int_parameter(self):
        # The checker does not state the type of `count(...)`, so the lowering does.
        source = EVIDENCE.replace(
            "        item.size > 0  else denied\n",
            "        item.size > 0  else counted(count(item.tags))\n",
        )
        with self.assertRaisesRegex(
            CompileError, "parameter n of counted is text, not int"
        ) as raised:
            check.typed(parse_text(source, "probe.md"))
        self.assertEqual(raised.exception.line, line_of("else counted", source))


def _toml(value: dict) -> str:
    """A mapping as TOML lines, with nested mappings as inline tables."""

    def inline(v) -> str:
        if isinstance(v, dict):
            return "{ " + ", ".join(f'"{k}" = {inline(x)}' for k, x in v.items()) + " }"
        if isinstance(v, list):
            return "[" + ", ".join(inline(x) for x in v) + "]"
        if isinstance(v, bool):
            return "true" if v else "false"
        return json.dumps(v)

    return "\n".join(f"{k} = {inline(v)}" for k, v in value.items())


if __name__ == "__main__":
    unittest.main()
