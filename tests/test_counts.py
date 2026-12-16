"""`count`, a filter, and `sum` over a list or a set of values (§5.2): a list gives each of its positions, so a value that it repeats counts at each, and a set gives each distinct item."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.schema import Schema
from vard.step import Steps

HEAD = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    short(n: int)  blocked

contract probe
    actors: staff
    default deny: denied
    events: test

struct Rule:
    weight: int

entity Item:
    id: int identity
    tags: set[text] = {}
    nums: list[int] = []
    prices: list[decimal(6, 2)] = []
    rules: list[Rule] = []

state items: set[Item]
STATE
entity Box:
    id: int identity
    n: int = 0

state boxes: set[Box]

struct Lot:
    nums: list[int] = []
    tags: set[text] = {}

describe Api:
    action tell(n: int)

let listed = [1, 2, 2]

let nothing = []

let allowed = {1, 2, 3}

let size(xs: list[int]) = count(xs)

let total(xs: list[int]) = sum(v for v in xs)

"""
ITEM = {
    "tags": ["a"],
    "nums": [3, 3, 4],
    "prices": ["1.25", "1.25"],
    "rules": [{"weight": 1}, {"weight": 1}],
}
PARAMS = "xs: list[int], ds: list[decimal(6, 2)], ts: list[text], lot: Lot"
ARGS = {
    "xs": [1, 2, 2],
    "ds": ["1.25", "1.25", "1.25"],
    "ts": ["a", "b", "b"],
    "lot": {"nums": [5, 5], "tags": ["a", "b"]},
}
RULES = """\
    invariant:
        all i in items:
            count(i.nums) <= 3  else bad
            sum(v for v in i.nums) <= 10  else denied
    transition:
        all i in after.items:
            count({v in i.nums where v > 3}) <= 1
"""


class Counts(ProjectCase):
    def run_on(
        self, body: str, snapshot: dict, *argv: str, state: str = ""
    ) -> tuple[int, str]:
        text = HEAD.replace("STATE\n", state) + body
        files = {"model.vard": text, "snapshot.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", *argv, "model.vard", "snapshot.json")
        return code, (out + err).strip()

    def snapshot(self, args: dict | None = None, **more: object) -> dict:
        return {
            "state": {"items": {"1": ITEM}, "boxes": {"1": {"n": 0}}},
            "host": {},
            "attempt": {
                "actor": "staff",
                "event": "test",
                "args": ARGS if args is None else args,
            },
            **more,
        }

    def holds(self, line: str, args: dict | None = None) -> bool:
        """Whether the line of `requires` holds for the attempt."""
        body = (
            f"event test({PARAMS}) by staff:\n    requires:\n        {line}  else bad\n"
        )
        code, said = self.run_on(body, self.snapshot(args), "decide")
        self.assertIn(code, (0, 2), said)
        self.assertNotIn("could not decide", said)
        return code == 0

    def refused(self, line: str) -> str:
        body = (
            f"event test({PARAMS}) by staff:\n    requires:\n        {line}  else bad\n"
        )
        code, said = self.run_on(body, self.snapshot(), "decide")
        self.assertEqual(code, 2, said)
        return said

    def after(self, n: int) -> dict:
        return {"items": {"1": ITEM}, "boxes": {"1": {"n": n}}}

    def test_a_list_counts_each_position_and_a_set_each_distinct_item(self):
        for line in (
            "count(xs) == 3",
            "count(set(xs)) == 2",
            "count(ts) == 3",
            "count(set(ts)) == 2",
            "count(listed) == 3",
            "count(set(listed)) == 2",
            "count(allowed) == 3",
            "count([1, 2, 2]) == 3",
            "count({1, 2, 2}) == 2",
            "count([]) == 0",
            "size(xs) == 3",
            "size([4, 4]) == 2",
            "count(lot.nums) == 2",
            "count(lot.tags) == 2",
            "min(count(xs), 2) + count(ts) == 5",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))

    def test_a_sum_adds_a_repeated_value_of_a_list_at_each_position(self):
        for line in (
            "sum(v for v in xs) == 5",
            "sum(v for v in set(xs)) == 3",
            "sum(d for d in ds) == 3.75",
            "sum(d for d in set(ds)) == 1.25",
            "sum(v * 2 for v in listed) == 10",
            "sum(v for v in allowed) == 6",
            "sum(v for v in [2, 2]) == 4",
            "sum(v for v in {2, 2}) == 2",
            "sum(v for v in lot.nums) == 10",
            "total(xs) == 5",
            "sum(v for v in []) == 0",
            "sum(v + 1 for v in {}) == 0",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))

    def test_a_filter_of_a_list_keeps_the_positions_that_pass(self):
        for line in (
            "count({v in xs where v > 1}) == 2",
            "count({v in set(xs) where v > 1}) == 1",
            "{v in xs where v > 1} == [2, 2]",
            "{v in xs where v > 5} == []",
            "sum(v for v in {w in xs where w > 1}) == 4",
            'count({t in ts where t != "a"}) == 2',
            'count({t in lot.tags where t != "a"}) == 1',
            "count({v in allowed where v > 1}) == 2",
            "count({v in {w in xs where w > 0} where v > 1}) == 2",
            "some(v in {w in xs where w > 1} where v == 2)",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_the_fields_of_a_stored_record(self):
        guarded = "exists before.items[1] and "
        for line in (
            "count(before.items[1].nums) == 3",
            "count(set(before.items[1].nums)) == 2",
            "count(before.items[1].tags) == 1",
            "count(before.items[1].rules) == 2",
            "sum(r.weight for r in before.items[1].rules) == 2",
            "sum(v for v in before.items[1].nums) == 10",
            "sum(p for p in before.items[1].prices) == 2.50",
            "count({v in before.items[1].nums where v == 3}) == 2",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(guarded + line))
                self.assertFalse(self.holds(guarded + "!=".join(line.rsplit("==", 1))))
        for line in (
            "sum(count(i.nums) + count(i.tags) for i in before.items) == 4",
            "count({i in before.items where sum(v for v in i.nums) == 10}) == 1",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_an_argument_of_a_code_carries_a_count_and_a_sum(self):
        body = (
            "event test(xs: list[int]) by staff:\n    requires:\n"
            "        count(xs) > 3  else short(count(xs))\n"
            "        sum(v for v in xs) > 9  else short(sum(v for v in xs))\n"
            "        sum(v for v in xs) < 100  else short(sum(v for v in xs))\n"
        )
        snapshot = self.snapshot({"xs": [1, 2, 2]})
        code, said = self.run_on(body, snapshot, "decide", "--json")
        self.assertEqual(code, 2, said)
        answer = json.loads(said.splitlines()[0])
        values = [given["values"] for given in answer["arguments"]]
        self.assertEqual(values, [{"n": 3}, {"n": 5}])
        # A code takes an `int`, and a sum beyond 32 bits is no value of it.
        wide = self.snapshot({"xs": [2147483647, 1, 1, 1]})
        code, said = self.run_on(body, wide, "decide")
        self.assertEqual((code, "an evaluation error" in said), (2, True), said)

    def test_a_sum_with_a_division_by_zero_is_an_evaluation_error(self):
        said = self.refused("sum(1 / (v - 1) for v in xs) > 0")
        self.assertIn("an evaluation error at model.vard", said)

    def test_an_effect_under_a_filter_of_a_list_is_reported_for_each_position(self):
        body = (
            "event test(xs: list[int]) by staff:\n    requires:\n        true  else bad\n"
            "    effects:\n        all v in {w in xs where w > 1}:\n            tell(v)\n"
            "        tell(count({w in xs where w > 1}))\n"
        )
        told = ["tell(2)", "tell(2)", "tell(2)"]
        snapshot = self.snapshot(
            {"xs": [1, 2, 2]}, after=self.after(0), response={}, effects=told
        )
        code, said = self.run_on(body, snapshot, "verify")
        self.assertEqual(code, 0, said)
        snapshot["effects"] = told[:2]
        code, said = self.run_on(body, snapshot, "verify")
        self.assertEqual(code, 1, said)
        self.assertIn("the model reports tell(2), tell(2), tell(2)", said)

    def test_a_defining_line_gives_a_field_a_count_and_a_sum(self):
        body = (
            "event test(xs: list[int]) by staff:\n    requires:\n"
            "        exists before.boxes[1]  else bad\n    ensures:\n"
            "        after.boxes[1] == before.boxes[1] with (n: count(xs) + sum(v for v in xs))\n"
        )
        for xs, n, code, word in (
            ([3, 3, 4], 13, 0, "conforms"),
            ([3, 3, 4], 12, 1, "mismatch"),
            # 3 and the sum are beyond the 32 bits of the field.
            ([2147483647, 1], 0, 1, "an evaluation error"),
        ):
            with self.subTest(xs=xs, n=n):
                snapshot = self.snapshot({"xs": xs}, after=self.after(n), response={})
                got, said = self.run_on(body, snapshot, "verify")
                self.assertEqual(got, code, said)
                self.assertIn(word, said)
        # The model step gives the state after from the same line.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.vard")
            path.write_text(HEAD.replace("STATE\n", "") + body)
            steps = Steps(Schema(application.load(str(path))))
            found = steps.step(self.snapshot({"xs": [3, 3, 4]}))
        self.assertEqual(found.problem, None)
        self.assertEqual(found.after, self.after(13))

    def test_a_line_of_ensures_reads_a_list_of_the_response(self):
        body = (
            "event test() by staff:\n    returns:\n        rows: list[Rule]\n"
            "    requires:\n        true  else bad\n    ensures:\n"
            "        count(rows) == 3\n        sum(r.weight for r in rows) == 6\n"
            "        count({r in rows where r.weight == 2}) == 3\n"
        )
        rows = [{"weight": 2}, {"weight": 2}, {"weight": 2}]
        snapshot = self.snapshot({}, after=self.after(0), response={"rows": rows})
        code, said = self.run_on(body, snapshot, "verify")
        self.assertEqual(code, 0, said)
        snapshot["response"] = {"rows": rows[:2]}
        code, said = self.run_on(body, snapshot, "verify")
        self.assertEqual(code, 1, said)
        self.assertIn("mismatch at model.vard", said)

    def test_an_invariant_and_a_line_of_transition_read_a_list_field(self):
        body = "event test() by staff:\n    requires:\n        true  else bad\n"
        state = {"items": {"1": ITEM}, "boxes": {}}
        code, said = self.run_on(
            body, {"state": state}, "decide", "--state", state=RULES
        )
        self.assertEqual(code, 0, said)
        long = {"items": {"1": ITEM | {"nums": [1, 1, 1, 1]}}, "boxes": {}}
        code, said = self.run_on(
            body, {"state": long}, "decide", "--state", state=RULES
        )
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad", said)
        heavy = {"items": {"1": ITEM | {"nums": [4, 4, 3]}}, "boxes": {}}
        code, said = self.run_on(
            body, {"state": heavy}, "decide", "--state", state=RULES
        )
        self.assertEqual(code, 2, said)
        self.assertIn("refused denied", said)
        # 4 stands at two positions of the list after the event. The event changes no record, so the frame holds, and the line of `transition:` alone answers.
        attempt = {"actor": "staff", "event": "test", "args": {}}
        twice = {"items": {"1": ITEM | {"nums": [4, 4, 2]}}, "boxes": {}}
        snapshot = {"state": twice, "after": twice, "attempt": attempt, "response": {}}
        code, said = self.run_on(body, snapshot, "verify", state=RULES)
        self.assertEqual(code, 1, said)
        text = HEAD.replace("STATE\n", RULES)
        line = 1 + text.splitlines().index(RULES.splitlines()[-1])
        self.assertIn(f"mismatch at model.vard:{line}", said)
        snapshot["state"] = snapshot["after"] = state
        code, said = self.run_on(body, snapshot, "verify", state=RULES)
        self.assertEqual(code, 0, said)

    def test_a_missing_collection_gives_a_missing_count_and_sum(self):
        """No record stands at key 9, so its fields are missing, and a count or a sum of one is missing too (§5.3)."""
        for line in (
            "(count(before.items[9].nums) ?? 99) == 99",
            "(count(before.items[9].tags) ?? 99) == 99",
            "(count(set(before.items[9].nums)) ?? 99) == 99",
            "(sum(v for v in before.items[9].nums) ?? 99) == 99",
            "(sum(v for v in set(before.items[9].nums)) ?? 99) == 99",
            "(sum(1 for t in before.items[9].tags) ?? 99) == 99",
            # An empty list that is there has a sum.
            "sum(v for v in lot.nums) == 0",
        ):
            with self.subTest(line):
                args = ARGS | {"lot": {"nums": [], "tags": []}}
                self.assertTrue(self.holds(line, args))
        # A patch that does not set the list gives none, and one that sets it to `[]` gives an empty one.
        for line in ("sum(v for v in p.nums)", "count(p.nums)"):
            with self.subTest(line):
                body = (
                    "input Patch: partial Item[nums]\n\n"
                    "event test(p: Patch) by staff:\n    requires:\n"
                    f"        ({line} ?? 99) == 99  else bad\n"
                )
                code, said = self.run_on(body, self.snapshot({"p": {}}), "decide")
                self.assertEqual(code, 0, said)
                empty = self.snapshot({"p": {"nums": []}})
                code, said = self.run_on(body, empty, "decide")
                self.assertEqual((code, "refused bad" in said), (2, True), said)

    def test_a_list_of_records_counts_its_positions(self):
        body = (
            "event test(found: list[Item]) by staff:\n    requires:\n"
            "        count(found) == 2  else bad\n"
        )
        code, said = self.run_on(body, self.snapshot({"found": [1, 1]}), "decide")
        self.assertEqual(code, 0, said)
        code, said = self.run_on(body, self.snapshot({"found": [1]}), "decide")
        self.assertEqual((code, "refused bad" in said), (2, True), said)

    def test_a_list_of_the_response_is_no_set_of_values(self):
        """The response holds each item of such a list at its position, so no line reads two equal items as one."""
        for line, reader in (
            ("count(set(rows)) == 1", "`set` of"),
            ("sum(r.weight for r in set(rows)) == 2", "`set` of"),
            ("count({p in peers where p in rows}) == 1", "`in` on"),
            ("some(p in peers where p in rows)", "`in` on"),
        ):
            with self.subTest(line):
                body = (
                    "event test(peers: list[Rule]) by staff:\n    returns:\n"
                    "        rows: list[Rule]\n    requires:\n        true  else bad\n"
                    f"    ensures:\n        {line}\n"
                )
                rows = [{"weight": 2}, {"weight": 2}]
                snapshot = self.snapshot(
                    {"peers": rows[:1]}, after=self.after(0), response={"rows": rows}
                )
                code, said = self.run_on(body, snapshot, "verify")
                self.assertEqual(code, 2, said)
                self.assertIn(
                    f"{reader} a list that the host chooses for the response does not lower yet",
                    said,
                )

    def test_a_sum_over_an_empty_list_that_a_name_or_a_filter_holds_is_zero(self):
        for line in (
            "sum(v for v in nothing) == 0",
            "sum(v for v in {w in [] where true}) == 0",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_what_stays_refused_says_so(self):
        for line, said in (
            (
                "exists {v in xs where v > 0}",
                "a filter of a set as a value does not lower yet",
            ),
        ):
            with self.subTest(line):
                self.assertIn(said, self.refused(line))


LISTED = """\
describe Probe
codes:
    denied  blocked
    bad     blocked
contract probe
    actors: staff
    default deny: denied
    events: go
entity Item:
    id: int identity
state items: set[Item]
{definition}
event go(flag: bool, found: list[Item]) by staff:
    requires:
        {line}  else bad
"""


class Passed(ProjectCase):
    """A list or a set that a line passes to a definition is read through its items, as the run reads it, whatever the body asks of it."""

    def test_vard_check_lists_an_event_that_passes_a_list_that_the_run_refuses(self):
        for definition, line in (
            ("let there(v: list[Item]?) = exists v", "there(found)"),
            (
                "let there(f: bool, v: list[Item]?) = exists (if f then v else v)",
                "there(flag, found)",
            ),
            ("let there(v: list[Item]?) = exists (v ?? v)", "there(found)"),
        ):
            with self.subTest(definition):
                text = LISTED.format(definition=definition, line=line)
                code, out, err = self.run_in({"m.vard": text}, ".", "check", "m.vard")
                self.assertEqual(code, 0, out + err)
                self.assertIn(
                    "go, admission: a collection of records does not lower yet",
                    out + err,
                )
