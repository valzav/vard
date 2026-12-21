"""An enum whose values carry fields: a value is one value, which a line compares with the name of a value, reads a field of under a test of its value, compares with another value, and builds (§4.5)."""

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.plugin import Problem, Project
from vard.schema import Schema
from vard.step import Steps

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked
    odd(p: Plan) blocked

enum Plan:
    free
    paid:
        seats: int
        tier: int = 1

entity Account:
    id: int identity
    plan: Plan

state accounts: set[Account]
    invariant:
        all a in accounts:
            a.plan == "free" or (a.plan == "paid" and a.plan.seats > 0)

host fits(p: Plan): bool

event go(id: int, n: int, p: Plan) by staff:
    returns:
        got: Plan = Plan.paid(seats: n)
    requires:
        exists before.accounts[id]  else bad
        @REQUIRES@  else bad
    ensures:
        after.accounts[id] == before.accounts[id] with (plan: @PLAN@)
"""
PAID = {"plan": {"paid": {"seats": 2}}}


def model(requires: str = "true", plan: str = "Plan.paid(seats: n)") -> str:
    return MODEL.replace("@REQUIRES@", requires).replace("@PLAN@", plan)


def snapshot(account: dict | None = None, p: object = "free") -> dict:
    return {
        "state": {"accounts": {"1": account or PAID}},
        "host": {"fits": [["free", True], [{"paid": {"seats": 2}}, False]]},
        "attempt": {
            "actor": "staff",
            "event": "go",
            "args": {"id": 1, "n": 3, "p": p},
        },
    }


class Carrying(ProjectCase):
    def vard(self, files: dict[str, str], *argv: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", *argv)
        return code, out + err

    def test_a_line_compares_reads_and_builds_a_value_with_fields(self):
        for line, admitted in (
            ('before.accounts[id].plan == "paid"', True),
            ('"free" != before.accounts[id].plan', True),
            ('before.accounts[id].plan in {"paid"}', True),
            (
                'before.accounts[id].plan == "paid" and before.accounts[id].plan.tier == 1',
                True,
            ),
            ("before.accounts[id].plan == Plan.paid(seats: 2)", True),
            ("before.accounts[id].plan != Plan.paid(seats: 2, tier: 2)", True),
            ('p == "free" and p != before.accounts[id].plan', True),
            ("fits(p) and not fits(before.accounts[id].plan)", True),
            ('before.accounts[id].plan == "free"', False),
            ("before.accounts[id].plan == Plan.paid(seats: 3)", False),
        ):
            with self.subTest(line=line):
                files = {"m.vard": model(line), "a.json": json.dumps(snapshot())}
                code, said = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)

    def test_a_snapshot_gives_a_value_with_fields_as_a_table_of_one_entry(self):
        for p, said in (
            ("paid", "'paid' carries fields"),
            ({"free": {}}, "'free' is not a value of Plan that carries fields"),
            ({"paid": {"seats": 1}, "free": {}}, "an object of one member"),
            ({"paid": {}}, "seats is required"),
        ):
            with self.subTest(p=p):
                files = {"m.vard": model(), "a.json": json.dumps(snapshot(p=p))}
                code, found = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 2, found)
                self.assertIn(said, found)

    def test_a_loaded_state_is_checked_against_the_fields_of_its_values(self):
        for seats, holds in ((2, True), (0, False)):
            with self.subTest(seats=seats):
                state = {
                    "state": snapshot({"plan": {"paid": {"seats": seats}}})["state"],
                    "host": {},
                }
                files = {"m.vard": model(), "s.json": json.dumps(state)}
                code, said = self.vard(files, "decide", "m.vard", "s.json", "--state")
                self.assertEqual(code, 0 if holds else 2, said)

    def test_the_state_after_and_the_response_hold_a_value_with_fields(self):
        for after, got, conforms in (
            ({"paid": {"seats": 3, "tier": 1}}, {"paid": {"seats": 3}}, True),
            ({"paid": {"seats": 2}}, {"paid": {"seats": 3}}, False),
            ({"paid": {"seats": 3}}, "free", False),
        ):
            with self.subTest(after=after, got=got):
                found = snapshot() | {
                    "after": {"accounts": {"1": {"plan": after}}},
                    "response": {"got": got},
                }
                files = {"m.vard": model(), "t.json": json.dumps(found)}
                code, said = self.vard(files, "verify", "m.vard", "t.json")
                self.assertEqual(code, 0 if conforms else 1, said)

    def test_the_model_step_gives_a_value_with_fields(self):
        plan = 'if p == "free" then Plan.paid(seats: n, tier: 2) else "free"'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "m.vard")
            path.write_text(model(plan=plan))
            found = Steps(Schema(application.load(str(path)))).step(snapshot())
        self.assertIsNone(found.problem)
        after = {"plan": {"paid": {"seats": 3, "tier": 2}}}
        self.assertEqual(found.after, {"accounts": {"1": after}})

    def test_what_a_text_of_a_value_cannot_hold_stops_every_event(self):
        for old, new, said in (
            (
                "        tier: int = 1\n",
                "        tier: int = 1\n        holder: Account?\n",
                "the enum Plan, with the fields of Plan.paid, whose field holder refers to a record, does not lower yet",
            ),
            (
                "        tier: int = 1\n",
                '        tier: int = length("ab")\n',
                "the enum Plan, with the fields of Plan.paid, whose field tier has a default that is not a literal value, does not lower yet",
            ),
        ):
            with self.subTest(new=new):
                _, found = self.vard(
                    {"m.vard": model().replace(old, new)}, "check", "m.vard"
                )
                self.assertIn(said, found)

    def test_check_lists_no_stop_for_a_value_with_fields_as_an_argument_of_a_code(self):
        # The line spells the value as a call of an effect does (§4.13); tests/test_code_spelling.py checks what it gives.
        text = MODEL.replace(
            "        @REQUIRES@  else bad\n", '        p == "free"  else odd(p)\n'
        )
        _, said = self.vard(
            {"m.vard": text.replace("@PLAN@", '"free"')}, "check", "m.vard"
        )
        self.assertIn("problems: 0", said)
        self.assertNotIn("Events that Vard cannot run yet", said)

    def test_a_field_that_two_values_carry_with_two_types_stops_the_event(self):
        text = model('p == "paid" and p.tier > 0').replace(
            "        tier: int = 1\n",
            "        tier: int = 1\n    gift:\n        tier: text\n",
        )
        _, said = self.vard({"m.vard": text}, "check", "m.vard")
        self.assertIn(
            "reading tier, which values of Plan carry with two types, does not lower yet",
            said,
        )

    def test_in_on_names_beside_values_matches_each_item_by_its_own_rule(self):
        # A name matches by the value alone, a built value by the value and its fields; the account's plan is `paid` with 2 seats.
        plan = "before.accounts[id].plan"
        for line, admitted in (
            (f'{plan} in {{"free", Plan.paid(seats: 2)}}', True),
            (f'{plan} in {{"paid", Plan.paid(seats: 9)}}', True),
            (f'{plan} in ["free", Plan.paid(seats: 2)]', True),
            (f'{plan} in {{"free", Plan.paid(seats: 3)}}', False),
            (f'{plan} not in {{"free", Plan.paid(seats: 3)}}', True),
            (f'{plan} not in {{"paid", Plan.paid(seats: 3)}}', False),
            (f'{plan} not in {{"free", Plan.paid(seats: 2)}}', False),
            ('p in {"free", Plan.paid(seats: 1)}', True),
            ('p in {"paid", Plan.paid(seats: 1)}', False),
        ):
            with self.subTest(line=line):
                files = {"m.vard": model(line), "a.json": json.dumps(snapshot())}
                code, said = self.vard(files, "check", "m.vard")
                self.assertNotIn("does not lower yet", said)
                code, said = self.vard(files, "decide", "m.vard", "a.json")
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)


class CarriedStruct(ProjectCase):
    """A struct that a value carries is read as an item of a list holds it (§13.1)."""

    def test_a_carried_struct_compares_with_a_structure_field_by_field(self):
        model = "describe Probe\ncodes:\n    bad blocked\ncontract probe\n    actors: staff\n    default deny: bad\n    events: go\nstruct Sub:\n    n: int\nenum Pick:\n    none\n    one:\n        sub: Sub\nevent go(p: Pick, s: Sub) by staff:\n    requires:\n        @LINE@  else bad\n"
        for line, n, admitted in (
            ('p == "one" and p.sub == Sub(n: 1)', 1, True),
            ('p == "one" and p.sub == Sub(n: 1)', 2, False),
            ('p == "one" and p.sub != s', 1, False),
            ('p == "one" and p.sub != s', 2, True),
        ):
            args = {"p": {"one": {"sub": {"n": n}}}, "s": {"n": 1}}
            snap = {
                "state": {},
                "host": {},
                "attempt": {"actor": "staff", "event": "go", "args": args},
            }
            files = {
                "m.vard": model.replace("@LINE@", line),
                "a.json": json.dumps(snap),
            }
            with self.subTest(line, n=n):
                code, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertNotIn("cannot run yet", out + err)
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)


PROBE = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

enum Plan:
    free
    paid:
        n: int

describe Feed:
    host k: int

event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:
    requires:
        @LINE@  else bad
"""


def attempt(**args: object) -> dict:
    given = {"b": False, "n": 3, "p": {"paid": {"n": 3}}, "ps": [{"paid": {"n": 3}}]}
    return {
        "state": {},
        "host": {"k": 3},
        "attempt": {"actor": "staff", "event": "go", "args": given | args},
    }


class Probes(ProjectCase):
    """What a first review found."""

    def decide(self, line: str, model: str = PROBE, **args: object) -> tuple[int, str]:
        files = {
            "m.vard": model.replace("@LINE@", line),
            "a.json": json.dumps(attempt(**args)),
        }
        code, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
        return code, out + err

    def check(self, model: str) -> str:
        code, out, err = self.run_in({"m.vard": model}, ".", "check", "m.vard")
        self.assertEqual(code, 0, out + err)
        return out

    def test_a_name_is_compared_with_a_value_through_a_choice_and_a_written_list(self):
        for line, admitted in (
            ('(if b then "free" else p) == "paid"', True),
            ('(if not b then p else "free") == "paid"', True),
            ('p == (if false then "free" else "paid")', True),
            ('p == ((if not b then "paid" else absent) ?? "free")', True),
            ('"paid" in [p]', True),
            ('"paid" not in [p]', False),
            ('"paid" in ps', True),
        ):
            with self.subTest(line):
                code, said = self.decide(line)
                self.assertEqual(code, 0 if admitted else 2, said)
                self.assertNotIn("could not decide", said)

    def test_a_computed_name_is_read_where_the_collection_is_empty(self):
        line = '(if 1 / n > 0 then "paid" else "free") not in ps'
        code, said = self.decide(line, n=0, ps=[])
        self.assertEqual(code, 2, said)
        self.assertIn("evaluation error", said)

    def test_a_constructor_reads_each_field_that_it_gives(self):
        code, said = self.decide("Plan.paid(n: k) == p")
        self.assertEqual(code, 0, said)

    def test_what_a_value_cannot_hold_stops_every_event(self):
        # A refinement of a field of a value holds wherever the value is (§4.6, tests/test_rules_everywhere.py).
        for change, message in (
            (
                ("        n: int\n", "        n: int\n    back:\n        p: Plan\n"),
                "the recursive enum Plan does not lower yet",
            ),
        ):
            with self.subTest(message):
                said = self.check(PROBE.replace(*change).replace("@LINE@", "true"))
                self.assertIn(message, said)

    def test_a_plugin_gets_a_problem_for_a_list_of_lists_of_such_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.vard"
            path.write_text(
                "describe Probe\n\nenum Plan:\n    free\n    paid:\n        n: int\n\n"
                "entity Box:\n    id: int identity\n    v: list[list[Plan]]\n\n"
                "state boxes: set[Box]\n"
            )
            found = Project(str(Path(tmp) / "vard.toml"), {}).model(str(path))
            with self.assertRaisesRegex(Problem, "the enum Plan, with fields"):
                found.type(found.states[0].fields[1])


BRACED = """\
describe Probe

codes:
    bad blocked

contract probe
    actors: staff
    default deny: bad
    events: first, second

enum Bad:
    "{{a}}"
    paid:
        n: int

event first(p: Bad) by staff:
    requires:
        Bad.paid(n: 1) == "paid"  else bad

event second(q: Bad) by staff:
    requires:
        q == "paid"  else bad
"""


class AfterReview(ProjectCase):
    """What later reviews found."""

    decide = Probes.decide
    check = Probes.check

    def decide_let(self, let: str, line: str, **args: object) -> tuple[int, str]:
        model = PROBE.replace("    requires:", f"    let x = {let}\n    requires:")
        return self.decide(line, model, **args)

    def test_a_name_before_a_value_keeps_the_sort_of_the_enum(self):
        for let, line, admitted in (
            ('if b then "free" else p', 'x == "paid"', True),
            ('if b then "free" else p', 'x != "paid"', False),
            ('if b then "free" else p', 'x in {"paid"}', True),
            ('if b then "free" else p', '"paid" in [x]', True),
            ('if b then "free" else p', 'x == "paid" and x.n == 3', True),
            ('if b then "free" else Plan.paid(n: 3)', 'x == "paid"', True),
            ('["free", p]', '"paid" in x', True),
            ('{"free", p}', '"paid" in x', True),
            ("n", 'some(y in ["free", p] where y == "paid" and y.n == 3)', True),
            ("n", '"paid" in (["free", p] + ps)', True),
        ):
            with self.subTest(let=let, line=line):
                code, said = self.decide_let(let, line)
                self.assertEqual(code, 0 if admitted else 2, said)
                self.assertNotIn("could not decide", said)

    def test_a_missing_built_item_makes_the_list_missing_though_a_name_matches(self):
        # A written list of an item that is missing is missing (§5.3), also where a name of the list matches.
        model = PROBE.split("describe Feed:")[0] + (
            "entity Account:\n    id: int identity\n    plan: Plan\n\n"
            "state accounts: set[Account]\n\n"
            "event go(p: Plan) by staff:\n    requires:\n"
            "        exists before.accounts[1]  else bad\n    ensures:\n"
            "        after.accounts[1] == before.accounts[1] with (plan: p)\n"
            '        p in {"paid", after.accounts[1].plan}\n'
        )
        before = {"accounts": {"1": {"plan": {"paid": {"n": 1}}}}}
        attempt = {"actor": "staff", "event": "go", "args": {"p": {"paid": {"n": 3}}}}
        for after, exit, said in (
            ({}, 1, "mismatch at m.vard:26, m.vard:27\n"),
            ({"1": {"plan": {"paid": {"n": 3}}}}, 0, "conforms"),
        ):
            with self.subTest(after=after):
                snapshot = {"state": before, "host": {}, "attempt": attempt}
                snapshot |= {"after": {"accounts": after}, "response": {}}
                files = {"m.vard": model, "v.json": json.dumps(snapshot)}
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.assertEqual(code, exit, out + err)
                self.assertIn(said, out + err)

    def test_names_beside_values_through_a_let_match_each_item_by_its_own_rule(self):
        # The choice gives a value of Plan; a name of the list matches it by the value alone, and `p` by the value and its fields. `p` is `paid` with n 3.
        for let, line, b, admitted in (
            ('if b then "free" else p', 'x in {"paid", p}', False, True),
            ('if b then "free" else p', 'x in {"paid", p}', True, False),
            ('if b then "free" else p', 'x in {"free", Plan.paid(n: 4)}', False, False),
            ('if b then "free" else p', 'x in {"free", Plan.paid(n: 4)}', True, True),
            (
                'if b then "free" else p',
                'x not in {"free", Plan.paid(n: 4)}',
                False,
                True,
            ),
        ):
            with self.subTest(let=let, line=line, b=b):
                code, said = self.decide_let(let, line, b=b)
                self.assertEqual(code, 0 if admitted else 2, said)
                self.assertNotIn("could not decide", said)
                if not admitted:
                    self.assertIn("refused bad", said)
        code, said = self.decide('(if b then "free" else p) in {"paid", p}', PROBE)
        self.assertEqual(code, 0, said)

    def test_a_name_given_as_a_value_of_the_enum_reads_its_fields(self):
        head = PROBE.split("event go(")[0]
        seats = 'let seats_of(x: Plan) = if x == "paid" then x.n else 0\n\n'
        for event, admitted in (
            (
                'event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:\n    requires:\n        seats_of("free") == 0  else bad\n',
                True,
            ),
            (
                'event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:\n    requires:\n        seats_of(if b then "free" else "free") == 1  else bad\n',
                False,
            ),
            (
                'event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:\n    let x = if false then p else "free"\n    requires:\n        x == "free" or (x == "paid" and x.n > 0)  else bad\n',
                True,
            ),
            (
                'event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:\n    returns:\n        out: Plan = "free"\n    requires:\n        true  else bad\n    ensures:\n        out == "free" or (out == "paid" and out.n > 0)\n',
                True,
            ),
        ):
            with self.subTest(event):
                model = head + seats + event
                out = self.check(model)
                self.assertNotIn("go, ", out)
                code, said = self.decide("", model)
                self.assertEqual(code, 0 if admitted else 2, said)
                self.assertNotIn("could not decide", said)

    def test_vard_verify_reads_the_fields_of_a_response_that_is_a_name_of_the_enum(
        self,
    ):
        # The test above runs the response only through `vard decide`, which reads no line of `ensures:`.
        head = PROBE.split("event go(")[0]
        event = 'event go(b: bool, n: int, p: Plan, ps: list[Plan]) by staff:\n    returns:\n        out: Plan = "free"\n    requires:\n        true  else bad\n    ensures:\n        @ENSURES@\n'
        snapshot = attempt() | {"after": {}, "response": {"out": "free"}}
        for ensures, verdict in (
            ('out == "free" or (out == "paid" and out.n > 0)', 0),
            ('out == "paid" and out.n > 0', 1),
        ):
            with self.subTest(ensures):
                files = {
                    "m.vard": head + event.replace("@ENSURES@", ensures),
                    "s.json": json.dumps(snapshot),
                }
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "s.json")
                self.assertEqual(code, verdict, out + err)

    def test_a_value_built_by_a_qualified_name_takes_the_enum_that_the_name_names(self):
        # The value once took an enum of the same name in the file that builds it.
        files = {
            "First.vard": "describe First\nenum Plan:\n    free\n    paid:\n        n: int\n",
            "Twin.vard": "describe Twin\nenum Plan:\n    free\n    paid:\n        n: int\n",
            "typo.vard": 'describe Probe\nfrom "First.vard" import First\nfrom "Twin.vard" import Twin\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nevent go() by staff:\n    let a = First.Plan.paid(n: 3)\n    requires:\n        a != "typo"  else bad\n',
            "twins.vard": 'describe Probe\nfrom "First.vard" import First\nfrom "Twin.vard" import Twin\ncodes:\n    bad blocked\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\nevent go() by staff:\n    let a = First.Plan.paid(n: 3)\n    let b = Twin.Plan.paid(n: 3)\n    requires:\n        a == b  else bad\n',
        }
        for model, problem in (
            ("typo.vard", 'typo.vard:13: "typo" is not a value of Plan'),
            ("twins.vard", "twins.vard:14: cannot compare Plan with Plan"),
        ):
            with self.subTest(model):
                code, out, err = self.run_in(files, ".", "check", model)
                self.assertEqual(code, 1, out + err)
                self.assertIn(problem, out)

    def test_a_value_of_an_enum_of_a_description_is_built_by_its_qualified_name(self):
        defs = "describe Defs\n\nstruct Sub:\n    n: int\n\nenum Plan:\n    free\n    paid:\n        seats: int\n"
        head = 'describe Probe\nfrom "defs.vard" import Defs\ncodes:\n    bad blocked\ncontract probe\n    actors: staff\n    default deny: bad\n    events: go\n'
        for event, args in (
            (
                "event go() by staff:\n    let x = Defs.Sub(n: 3)\n    requires:\n        x.n == 3  else bad\n",
                {},
            ),
            (
                'event go() by staff:\n    let x = Defs.Plan.paid(seats: 3)\n    requires:\n        x == "paid" and x.seats == 3  else bad\n',
                {},
            ),
            (
                "event go(p: Defs.Plan) by staff:\n    requires:\n        p == Defs.Plan.paid(seats: 3)  else bad\n",
                {"p": {"paid": {"seats": 3}}},
            ),
        ):
            with self.subTest(event):
                snapshot = {
                    "state": {},
                    "host": {},
                    "attempt": {"actor": "staff", "event": "go", "args": args},
                }
                files = {
                    "defs.vard": defs,
                    "m.vard": head + event,
                    "a.json": json.dumps(snapshot),
                }
                code, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("go, ", out)
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.assertEqual(code, 0, out + err)

    def test_a_name_beside_a_value_in_a_branch_that_never_runs_matches_by_its_rule(
        self,
    ):
        for line, admitted in (('x in {"paid", p}', False), ('x in {"free", p}', True)):
            with self.subTest(line=line):
                code, said = self.decide_let('if false then p else "free"', line)
                self.assertEqual(code, 0 if admitted else 2, said)
                if not admitted:
                    self.assertIn("refused bad", said)

    def test_a_computed_number_of_the_response_keeps_its_own_sort_where_a_line_reads_it(
        self,
    ):
        """Round 3: only a field whose type is an enum whose values carry fields takes a name as a value; a number beyond its field is an evaluation error at the line of the field, whichever line reads it (§5.4)."""
        head = "describe Probe\ncodes:\n    bad blocked\ndescribe Server:\n    action ping()\ncontract probe\n    actors: staff\n    default deny: bad\n    events: go\n"
        for reads, response in (
            ("    ensures:\n        out > 0\n", {"out": 0}),
            ("    effects:\n        ping() when out > 0\n", {"out": 0}),
            ("", {"out": 0}),
        ):
            model = (
                head
                + "event go(a: int) by staff:\n    returns:\n        out: int = a + 1\n    requires:\n        true  else bad\n"
                + reads
            )
            snap = {
                "state": {},
                "host": {},
                "attempt": {"actor": "staff", "event": "go", "args": {"a": 2147483647}},
                "after": {},
                "response": response,
            }
            files = {"m.vard": model, "s.json": json.dumps(snap)}
            with self.subTest(reads):
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "s.json")
                self.assertEqual(code, 1, out + err)
                self.assertIn("an evaluation error at m.vard:12", out + err)

    def test_a_braced_name_is_reported_at_its_line(self):
        # `vard check` refuses a value without fields whose text begins with `{` beside values with fields (§4.5).
        code, out, err = self.run_in({"m.vard": BRACED}, ".", "check", "m.vard")
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn(
            "m.vard:12: value {a} of Bad begins with {, as the text of a value with fields does; rename it",
            out,
        )


if __name__ == "__main__":
    unittest.main()
