"""A list or a set of values that a line builds (docs/language-reference.md §5.2): one that it writes out with an item that it computes, one that `+` joins of two, and one that `if` or `??` chooses. A line reads it as it reads any other list or set of values."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

HEAD = """\
describe Built

contract built
    actors: staff
    default deny: denied
    events: go, fill

codes:
    denied blocked
    bad blocked
    short(n: int) blocked

entity Box:
    id: int identity
    total: int

state boxes: set[Box]

entity Shelf:
    id: int identity
    tags: set[text]
    nums: list[int]

state shelves: set[Shelf]

let both(a: list[int], b: list[int]) = count(a + b)
let pick(f: bool, a: list[int], b: list[int]) = if f then a else b
let there(v: list[int]?) = exists v
let pair = [1, 2]
let more = pair + [3]

struct Row:
    a: int

describe Source:
    host rows: list[Row]
    host maybe(key: int): list[int]?
    host marks: set[text]
    action tell(n: int)

event fill(x: int, xs: list[int], ys: list[int]) by staff:
    requires:
        exists before.boxes[1]  else denied
        count(xs + ys) > 2  else short(count(xs + [x]))
    ensures:
        after.boxes[1] == before.boxes[1] with (total: sum(v for v in xs + ys + [x]))
    effects:
        all v in xs + ys:
            tell(v)
        all v in (if x == 1 then [x, x] else maybe(x) ?? ys):
            tell(v * 10)

event go(x: int, flag: bool, xs: list[int], ys: list[int], d: decimal(6, 2), name: text) by staff:
    requires:
        exists before.shelves[1]  else denied
"""
BOX = {"total": 0}
SHELF = {"tags": ["a", "b"], "nums": [1, 1, 2]}
HOST = {
    "maybe": [[1, [7]], [2, None]],
    "marks": ["a", "c"],
    "rows": [{"a": 1}, {"a": 1}],
}
ARGS = {"x": 1, "flag": True, "xs": [1, 2], "ys": [2], "d": "1.50", "name": "a"}


def snapshot(event: str, **args: object) -> dict:
    return {
        "state": {"boxes": {"1": BOX}, "shelves": {"1": SHELF}},
        "host": HOST,
        "attempt": {"actor": "staff", "event": event, "args": args},
    }


class BuiltCollections(ProjectCase):
    def go(self, line: str, command: str = "decide", **args) -> tuple[int, str]:
        model = HEAD + f"        {line}  else bad\n"
        given = json.dumps(snapshot("go", **ARGS | args))
        files = {"root.vard": model, "attempt.json": given}
        arguments = (
            ["root.vard"] if command == "check" else ["root.vard", "attempt.json"]
        )
        code, out, err = self.run_in(files, ".", command, *arguments)
        return code, (out + err).strip()

    def holds(self, line: str, **args) -> bool:
        code, said = self.go(line, **args)
        self.assertIn(code, (0, 2), said)
        self.assertNotIn("could not decide", said)
        return code == 0

    def fill(self, command: str, x: int, xs: list, ys: list, **more) -> tuple[int, str]:
        given = snapshot("fill", x=x, xs=xs, ys=ys) | more
        files = {"root.vard": HEAD, "attempt.json": json.dumps(given)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def after(self, total: int) -> dict:
        return {"boxes": {"1": {"total": total}}, "shelves": {"1": SHELF}}

    def test_a_line_reads_a_list_or_a_set_that_a_line_builds(self):
        for line in (
            # A list that a line writes out counts each item, and a set a value once.
            "count([x, 1]) == 2",
            "count({x, 1}) == 1",
            "count({x, x, x + 1}) == 2",
            "count({v in [x, x + 1, x] where v == 1}) == 2",
            "[x, x + 1] == xs",
            "{x + 1, x} == set(xs)",
            "[d, x] == [1.5, 1.0]",
            "{d, x} == {1, 1.50}",
            # A whole number and a decimal of one value are one value.
            "count({d, 1.5, x}) == 2",
            "count([d, 1.5, 1.50]) == 3",
            "count({x, 1.0}) == 1",
            "count({flag, true}) == 1",
            # `+` on two lists keeps each position of both.
            "count(xs + ys) == 3",
            "count(xs + ys + xs) == 5",
            "sum(v for v in xs + [1]) == 4",
            "sum(v for v in (xs + ys) + [10]) == 15",
            "xs + ys == [1, 2, 2]",
            "count([] + xs) == 2",
            "count(xs + []) == 2",
            "count([] + []) == 0",
            "count({v in xs + ys where v == 2}) == 2",
            "count(xs + before.shelves[1].nums) == 5",
            "count(before.shelves[1].nums + before.shelves[1].nums) == 6",
            "count(xs + [d]) == 3",
            "both(xs, ys) == 3",
            "both([x], maybe(1) ?? []) == 2",
            "count(more) == 3",
            "sum(v for v in more + more) == 12",
            # `+` on two sets holds a value of both once.
            "count(set(xs) + set(ys)) == 2",
            "set(xs + ys) == {1, 2}",
            'count(before.shelves[1].tags + {"z"}) == 3',
            'before.shelves[1].tags + {"z"} == {"a", "b", "z"}',
            'count(marks + {"a", "z"}) == 3',
            "count(set(before.shelves[1].nums + [2, 3])) == 3",
            "count(set(xs) + {}) == 2",
            # `if` reads the list or the set of the branch that it takes.
            "count(if flag then xs else ys) == 2",
            "count(if x == 2 then xs else ys) == 1",
            "count(if flag then {x} else {x, 2}) == 1",
            "count(if flag then set(xs) else {}) == 2",
            "count(if flag then [x] else [d]) == 1",
            "count(pick(flag, xs, ys)) == 2",
            "sum(v for v in pick(x == 2, xs, ys + [x])) == 3",
            "(count(if x == 2 then [x] else absent) ?? 9) == 9",
            # `??` reads its right side where its left side is missing.
            "count(maybe(1) ?? xs) == 1",
            "count(maybe(2) ?? xs) == 2",
            "count(maybe(2) ?? [x, x, x]) == 3",
            "both([x], maybe(2) ?? ys) == 2",
            "count((maybe(2) ?? []) + xs) == 2",
            # A list without an item takes the sort of the items of the list that it is joined with.
            "sum(v for v in ([] + []) + [x]) == 1",
            "sum(v for v in [x] + ([] + [])) == 1",
            # A join with a list that the host does not give is missing.
            "(count(maybe(2) + xs) ?? 9) == 9",
            "(count(maybe(1) + xs) ?? 9) == 3",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))
        for line in (
            "x in [x + 1, 1]",
            "x in {x, 5}",
            "x + 2 not in [x + 1, 1]",
            "d in [d, 1]",
            "x in [1.0 * x]",
            'name in {"b", name}',
            "some(v in xs + ys where v == 2)",
            "some(v in [d * 2, x] where v == 3)",
            "x in (if flag then xs else ys)",
            "x not in (if x == 2 then xs else ys)",
            "2 not in (if x == 2 then xs else [5])",
            '"a" in (before.shelves[1].tags + marks)',
            '"c" in (before.shelves[1].tags + marks)',
            '"a" in (if flag then marks else before.shelves[1].tags)',
            "1.5 in xs + [d]",
            "count([10 / x, 1]) == 2",
            "count(rows) == 2",
            # A list of structs is joined and chosen as a list of values is.
            "count(rows + rows) == 4",
            "count(if flag then rows else rows) == 2",
            "sum(r.a for r in rows + rows) == 4",
            # A choice between two lists that the host may give is there where the one that it takes is.
            "exists (if flag then maybe(1) else maybe(2))",
            "missing (if x == 2 then maybe(1) else maybe(2))",
            "exists (maybe(2) ?? maybe(1))",
            "missing (maybe(2) ?? maybe(2))",
            "there(maybe(2) ?? maybe(1))",
            "exists (maybe(2) ?? xs)",
            # Each distinct item of the list that `??` takes.
            "x in (maybe(2) ?? [x, 5])",
            "7 in (maybe(1) ?? [x])",
            "x not in (maybe(1) ?? [x])",
            "some(k in ([] + []) + [x] where k in [1])",
            # A definition that tests its parameter reads the list that the line passes through its items.
            "there(xs + ys)",
            "there([x, 1])",
            "there(maybe(1) + xs)",
            "not there(maybe(2) + xs)",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_a_list_that_is_never_missing_is_there_where_it_is_empty(self):
        for line in (
            "exists (if flag then xs else maybe(2))",
            "exists (maybe(2) ?? xs)",
            "there(maybe(2) ?? xs)",
            "there(if flag then xs else maybe(2))",
            "count(maybe(2) ?? xs) == 0",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line, xs=[]))
        self.assertFalse(self.holds("missing (if flag then xs else maybe(2))", xs=[]))

    def test_an_item_that_a_line_cannot_compute_is_an_evaluation_error(self):
        code, said = self.go("count([10 / (x - 1), 1]) == 2")
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error at root.vard:56", said)

    def test_a_code_a_defining_line_and_an_effect_read_a_join(self):
        code, said = self.fill("decide", 5, [1], [1])
        self.assertEqual(code, 2, said)
        self.assertIn("refused short (blocked): root.vard:44; arguments: n = 2", said)
        # The join keeps a value that both lists hold at each position: an effect for each, and the sum adds each.
        told = ["tell(1)", "tell(2)", "tell(2)", "tell(10)", "tell(10)"]
        after = {"after": self.after(6), "response": {}}
        code, said = self.fill("verify", 1, [1, 2], [2], **after, effects=told)
        self.assertEqual(code, 0, said)
        code, said = self.fill("verify", 1, [1, 2], [2], **after, effects=told[1:])
        self.assertEqual(code, 1, said)
        self.assertIn("the model reports tell(1), tell(2), tell(2), tell(10)", said)
        wrong = {"after": self.after(4), "response": {}}
        code, said = self.fill("verify", 1, [1, 2], [2], **wrong, effects=told)
        self.assertEqual(code, 1, said)
        self.assertIn("mismatch at root.vard:46", said)
        # The second `all` reads the list that `??` chooses where the host gives none.
        told = ["tell(2)", "tell(2)", "tell(2)", "tell(20)", "tell(20)"]
        after = {"after": self.after(8), "response": {}}
        code, said = self.fill("verify", 2, [2], [2, 2], **after, effects=told)
        self.assertEqual(code, 0, said)

    def test_what_stays_refused_is_listed(self):
        """`vard check` lists the event at the line, and `vard decide` stops there."""
        for line, message in (
            ("exists (maybe(2) + xs)", "arithmetic on a list does not lower"),
            ("exists [x, 1]", "a list as a value does not lower yet"),
            ("exists (maybe(1) ?? [])", "a list as a value does not lower yet"),
            ("exists (if flag then [x] else maybe(2))", "a list as a value"),
        ):
            with self.subTest(line):
                code, said = self.go(line, "check")
                self.assertEqual(code, 0, said)
                self.assertIn("problems: 0", said)
                self.assertIn(f"root.vard:56: go, admission: {message}", said)
                code, said = self.go(line)
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)

    def test_a_list_of_lists_and_a_list_that_is_always_missing(self):
        """A list or a set that a line writes out holds lists or sets as items, and one that is always missing holds no item."""
        for line, holds in (
            ("count([xs, ys]) == 2", True),
            ("count({xs, [1, 2]}) == 1", True),
            ("count({xs, [2, 1]}) == 2", True),
            ("[xs, ys] == [[1, 2], [2]]", True),
            ("[xs, ys] == [[1, 2], [2, 2]]", False),
            ("(count(if false then xs else absent) ?? 0) == 0", True),
            ("(count(if false then xs else absent) ?? 7) == 7", True),
            ("missing (if false then xs else absent)", True),
            ("exists (if false then xs else absent)", False),
            # What only a definition reads of the list that a line passes.
            ("there(if false then xs else absent)", False),
            ("count(absent ?? [x]) == 1", True),
            ("count(absent ?? [x, x]) == 1", False),
            # `absent ?? b` is b wherever a line reads it.
            ("(absent ?? xs) == [1, 2]", True),
            ("(absent ?? x) == 1", True),
            ("(absent ?? x) == 2", False),
            ("sum(v for v in (if false then xs else absent) ?? [5]) == 5", True),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)

    def test_a_collection_of_empty_lists_alone_holds_no_item(self):
        for line in (
            "sum(v for v in [] + []) == 0",
            "sum(v for v in {} + {}) == 0",
            "sum(v for v in (if flag then [] else [])) == 0",
            "not some(v in [] + [] where v > 0)",
            "not some(v in [] + [] where exists before.shelves[v])",
            "count({v in [] + [] where v > 0}) == 0",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_a_choice_with_an_empty_list_takes_the_sort_of_the_other_side(self):
        code, said = self.go(
            'sum(v for v in [1] + (if flag then [] else ["7"])) == 8',
            "check",
        )
        self.assertEqual(code, 1, said)
        self.assertIn(
            "`+` joins collections of one sort, not list[number] and list[text]", said
        )

    def test_a_choice_of_an_empty_collection_and_absent_keeps_the_collection(self):
        for line, message in (
            ("count(if flag then [] else absent) == 0", "may be missing"),
            ("1 not in (if flag then [] else absent)", "may be missing"),
            ("((if flag then {} else absent) ?? [1, 1]) == [1, 1]", "differ"),
            ("((if flag then [] else absent) ?? 1) == 1", "differ"),
        ):
            with self.subTest(line):
                code, said = self.go(line, "check")
                self.assertEqual(code, 1, said)
                self.assertIn(message, said)
        # A guarded read of such a choice runs.
        line = "s? == [1]"
        model = HEAD.replace(
            "name: text) by staff:\n",
            "name: text) by staff:\n    let s = if flag then [] else absent\n",
        )
        files = {"root.vard": model + f"        {line}  else bad\n"}
        code, out, err = self.run_in(files, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("does not lower yet", out + err)


MISSING = """\
describe Missing

contract missing
    actors: staff
    default deny: denied
    events: keep, told, empty

codes:
    denied blocked
    bad blocked

entity Box:
    id: int identity
    total: int

state boxes: set[Box]
    invariant:
        all b in boxes:
            b.total <= 5

describe Feed:
    action tell(n: int)

event keep(id: int) by staff:
    requires:
        exists before.boxes[id]  else bad
    ensures:
        after.boxes[id] == before.boxes[id] with (total: 5)
        count([after.boxes[id].total, 1]) == 2
        count({after.boxes[id].total, 1}) == 1
        7 not in [after.boxes[id].total, 1]
        7 not in {after.boxes[id].total, 1}
        all v in [after.boxes[id].total, 1]:
            v <= 5

event told(id: int) by staff:
    requires:
        exists before.boxes[id]  else bad
    ensures:
        after.boxes[id] == before.boxes[id]
    effects:
        all v in [after.boxes[id].total]:
            tell(1)
        all v in {after.boxes[id].total}:
            tell(2)

event empty(id: int, f: bool) by staff:
    let s = if f then {} else absent
    requires:
        exists before.boxes[id]  else denied
        not f  else denied
    ensures:
        after.boxes[id] == before.boxes[id] with (total: if s? == {} then 1 else 9)
"""


EACH_MISSING = """\
describe EachMiss
codes:
    denied blocked
    bad blocked
entity Item:
    id: int identity
    n: int
entity Box:
    id: int identity
    n: int
state items: set[Item]
state boxes: set[Box]
contract c
    actors: staff
    default deny: denied
    events: p_rules, p_states_const, p_states_key, p_err
event p_rules(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: 5)
        all v in [after.items[id].n, 1]:
            not (v == 1)
            not (v > 10)
            when v > 0:
                v > 10
            missing v
            before.items[id].n == 1
            v == 0 or before.items[id].n == 1
            all w in [1, 2]:
                w > 0
event p_states_const(id: int) by staff:
    requires:
        exists before.items[id]  else bad
        exists before.boxes[1]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: 5)
        all v in [after.items[id].n, 1]:
            after.boxes[1] == before.boxes[1] with (n: 9)
event p_states_key(id: int) by staff:
    requires:
        exists before.items[id]  else bad
        exists before.boxes[1]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: 5)
        all v in [after.items[id].n, 1]:
            after.boxes[v] == before.boxes[1] with (id: v, n: 9)
event p_err(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: 5)
        all v in [after.items[id].n, 1] where v == 999:
            1 / 0 == 1
"""

EACH_MISSING_STATE = """\
describe InvEachMiss
codes:
    denied blocked
    bad blocked
    orphan question
entity Product:
    id: int identity
    price: int
    nums: list[int]
entity Order:
    id: int identity
    product: Product
state products: set[Product]
state orders: set[Order]
    invariant:
        all o in orders:
            exists o.product  else orphan
            all v in [o.product.price, 1]:
                not (v == 1)  else bad
                when v > 0:
                    v > 10  else bad
                missing v  else bad
                v == 0 or o.id == 1  else bad
            all v in o.product.nums:
                not (v == 1)  else bad
contract c
    actors: staff
    default deny: denied
    events: noop
event noop() by staff:
    ensures:
        after.products == before.products
        after.orders == before.orders
"""


class Probes(ProjectCase):
    """What a review found."""

    def verify(self, event: str, *flags: str) -> tuple[int, str]:
        given = {
            "state": {"boxes": {"1": {"total": 1}}},
            "after": {"boxes": {}},
            "response": {},
            "effects": [],
            "host": {},
            "attempt": {"actor": "staff", "event": event, "args": {"id": 1}},
        }
        files = {"root.vard": MISSING, "attempt.json": json.dumps(given)}
        code, out, err = self.run_in(
            files, ".", "verify", "root.vard", "attempt.json", *flags
        )
        return code, (out + err).strip()

    def test_a_written_list_or_set_of_an_item_that_is_missing_is_missing(self):
        # The implementation leaves the record out: each line that reads it mismatches, the list as the set.
        code, said = self.verify("keep")
        self.assertEqual(code, 1, said)
        self.assertIn(
            "mismatch at root.vard:28, root.vard:29, root.vard:30, root.vard:31, root.vard:32, root.vard:34",
            said,
        )
        # An `all` over such a list calls no action, as over such a set.
        code, said = self.verify("told", "--json")
        self.assertEqual(json.loads(said.splitlines()[0])["effects"], [], said)


class AllOverMissing(ProjectCase):
    """An `all` over a missing collection once read its lines with a missing item."""

    def verify(self, event: str, box: int) -> dict:
        given = {
            "state": {"items": {"1": {"n": 1}}, "boxes": {"1": {"n": 1}}},
            "after": {"items": {}, "boxes": {"1": {"n": box}}},
            "response": {},
            "effects": [],
            "host": {},
            "attempt": {"actor": "staff", "event": event, "args": {"id": 1}},
        }
        files = {"root.vard": EACH_MISSING, "attempt.json": json.dumps(given)}
        code, out, err = self.run_in(
            files, ".", "verify", "root.vard", "attempt.json", "--json"
        )
        self.assertEqual(code, 1, out + err)
        return json.loads(out.splitlines()[0])

    def test_each_line_under_an_all_over_a_missing_collection_is_broken(self):
        # The implementation leaves out the item that the list reads, so each line under the `all` is broken, and none is read with a missing item.
        found = self.verify("p_rules", 1)
        self.assertEqual(found["transition"], "mismatch")
        self.assertEqual(
            found["sites"], [f"root.vard:{n}" for n in (21, 23, 24, 26, 27, 28, 29, 31)]
        )
        for event, sites in (
            ("p_states_const", [37, 39]),
            ("p_states_key", [45, 47]),
            ("p_err", [52, 54]),
        ):
            with self.subTest(event):
                found = self.verify(event, 1)
                self.assertEqual(found["transition"], "mismatch")
                self.assertEqual(found["sites"], [f"root.vard:{n}" for n in sites])

    def test_each_line_of_an_invariant_under_an_all_over_a_missing_collection_is_broken(
        self,
    ):
        snapshot = {
            "state": {"products": {}, "orders": {"1": {"product": 99}}},
            "host": {},
        }
        files = {"root.vard": EACH_MISSING_STATE, "state.json": json.dumps(snapshot)}
        code, out, err = self.run_in(
            files, ".", "decide", "--state", "root.vard", "state.json"
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn(
            "refused bad (blocked): root.vard:19, root.vard:21, root.vard:22, root.vard:23, root.vard:25",
            out + err,
        )


class AllOverMissingAndEmpty(ProjectCase):
    """An `all` over a missing collection breaks the lines under an `all` over a written collection without items too, as it breaks them under one that is empty when the event runs."""

    def run_model(self, model: str, snapshot: dict, *argv: str) -> tuple[int, str]:
        files = {"m.vard": model, "s.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", *argv)
        return code, (out + err).strip()

    def test_the_lines_under_an_all_over_a_written_empty_collection_are_broken(self):
        model, snapshot = (
            "describe Probe\ncodes:\n    denied blocked\n    bad blocked\nentity Product:\n    id: int identity\n    price: int\nentity Order:\n    id: int identity\n    product: Product\n    empty_nums: list[int]\nstate products: set[Product]\nstate orders: set[Order]\n    invariant:\n        all o in orders:\n            all v in [o.product.price, 1]:\n                all w in @INNER@:\n                    o.id > 0  else bad\ncontract c\n    actors: staff\n    default deny: denied\n    events: noop\nevent noop() by staff:\n    ensures:\n        after.products == before.products\n        after.orders == before.orders\n",
            {
                "state": {
                    "products": {},
                    "orders": {"1": {"product": 99, "empty_nums": []}},
                },
                "host": {},
            },
        )
        for inner in ("[]", "{}", "[] + []", "o.empty_nums"):
            with self.subTest(inner):
                code, said = self.run_model(
                    model.replace("@INNER@", inner),
                    snapshot,
                    "decide",
                    "--state",
                    "m.vard",
                    "s.json",
                )
                self.assertEqual(code, 2, said)
                self.assertIn("refused bad (blocked): m.vard:18", said)
        model, snapshot = (
            "describe Probe\ncodes:\n    denied blocked\nentity Product:\n    id: int identity\n    price: int\nentity Order:\n    id: int identity\n    product: Product\n    empty_nums: list[int]\nentity Box:\n    id: int identity\n    n: int\nstate products: set[Product]\nstate orders: set[Order]\nstate boxes: set[Box]\ncontract c\n    actors: staff\n    default deny: denied\n    events: go\nevent go() by staff:\n    requires:\n        exists before.orders[1]  else denied\n        exists before.boxes[1]  else denied\n    ensures:\n        all v in [before.orders[1].product.price, 1]:\n            all w in @INNER@:\n                after.boxes[1] == before.boxes[1] with (n: 9)\n",
            {
                "state": {
                    "products": {},
                    "orders": {"1": {"product": 99, "empty_nums": []}},
                    "boxes": {"1": {"n": 1}},
                },
                "after": {
                    "products": {},
                    "orders": {"1": {"product": 99, "empty_nums": []}},
                    "boxes": {"1": {"n": 1}},
                },
                "response": {},
                "effects": [],
                "host": {},
                "attempt": {"actor": "staff", "event": "go", "args": {}},
            },
        )
        for inner in ("[]", "{}", "before.orders[1].empty_nums"):
            with self.subTest(inner):
                code, said = self.run_model(
                    model.replace("@INNER@", inner),
                    snapshot,
                    "verify",
                    "m.vard",
                    "s.json",
                )
                self.assertEqual(code, 1, said)
                self.assertIn("mismatch at m.vard:28", said)
        model, snapshot = (
            "describe Probe\ncodes:\n    denied blocked\nentity Product:\n    id: int identity\n    price: int\nentity Order:\n    id: int identity\n    product: Product\n    empty_nums: list[int]\nstate products: set[Product]\nstate orders: set[Order]\n    transition:\n        all o in after.orders:\n            all v in [o.product.price, 1]:\n                all w in @INNER@:\n                    o.id > 0\ncontract c\n    actors: staff\n    default deny: denied\n    events: drop\nevent drop() by staff:\n    requires:\n        exists before.products[1]  else denied\n    ensures:\n        missing after.products[1]\n",
            {
                "state": {
                    "products": {"1": {"price": 5}},
                    "orders": {"1": {"product": 1, "empty_nums": []}},
                },
                "after": {
                    "products": {},
                    "orders": {"1": {"product": 1, "empty_nums": []}},
                },
                "response": {},
                "effects": [],
                "host": {},
                "attempt": {"actor": "staff", "event": "drop", "args": {}},
            },
        )
        for inner in ("[]", "o.empty_nums"):
            with self.subTest(inner):
                code, said = self.run_model(
                    model.replace("@INNER@", inner),
                    snapshot,
                    "verify",
                    "m.vard",
                    "s.json",
                )
                self.assertEqual(code, 1, said)
                self.assertIn("mismatch at m.vard:17", said)

    def test_a_code_with_arguments_under_an_all_over_a_written_empty_collection_is_noted(
        self,
    ):
        # The note that code arguments are not lowered stands for a line that the pass does not read too.
        model = (
            "describe Probe\ncodes:\n    denied blocked\n    bad(n: int) blocked\n"
            "entity Product:\n    id: int identity\n    price: int\n"
            "entity Order:\n    id: int identity\n    product: Product\n    empty_nums: list[int]\n"
            "state products: set[Product]\nstate orders: set[Order]\n    invariant:\n"
            "        all o in orders:\n            all v in [o.product.price, 1]:\n"
            "                all w in @INNER@:\n                    o.id > 0  else bad(o.id)\n"
            "contract c\n    actors: staff\n    default deny: denied\n    events: noop\n"
            "event noop() by staff:\n    requires:\n        true  else denied\n"
            "    ensures:\n        after.products == before.products\n        after.orders == before.orders\n"
        )
        scenario = (
            "# Probe\n\n```toml\n# base: b\n[state.products]\n[state.orders.1]\nproduct = 99\nempty_nums = []\n"
            '[after.products]\n[after.orders.1]\nproduct = 99\nempty_nums = []\n[attempt]\nactor = "staff"\nevent = "noop"\n```\n\n'
            '```toml\nname = "broken"\nbase = "b"\nexpect = "admitted"\ntransition = "mismatch"\ntransition_sites = [18]\n```\n'
        )
        for inner in ("[]", "o.empty_nums"):
            with self.subTest(inner):
                code, out, err = self.run_in(
                    {"m.vard": model.replace("@INNER@", inner), "s.md": scenario},
                    ".",
                    "scenarios",
                    "m.vard",
                    "s.md",
                )
                self.assertEqual(code, 0, out + err)
                self.assertIn(
                    "note: m.vard: code arguments are lowered only on a requirement of an event",
                    out + err,
                )


if __name__ == "__main__":
    unittest.main()
