"""`==` and `!=` on two lists and on two sets whose items are structs, inputs, field groups, lists, or sets (docs/language-reference.md §5.1): in a requirement, in a line of `ensures`, and in an invariant, with what stays refused."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go, put

codes:
    denied blocked
    bad blocked

enum Color:
    red
    blue

struct In:
    a: int

struct Sub:
    a: int
    d: decimal(4, 2)?
    at: timestamp?
    data: json?
    c: Color = "red"
    inner: In?
    tags: set[text] = {}
    xs: list[int] = []

entity Item:
    id: int identity
    subs: list[Sub]
    bag: set[Sub]
    rows: list[list[int]]
    group size:
        w: int
        h: decimal(4, 1)

state items: set[Item]
@INVARIANT@
input ItemIn: Item[rows]

struct Box:
    subs: list[Sub]

describe Source:
    host held: list[Sub]
    host pool(n: int): set[Sub]?

let same(a: list[Sub], b: list[Sub]) = a == b

let alike(a: list[In], b: list[In]) = a == b

event go(n: int, ls: list[Sub], ms: list[Sub], ss: set[Sub], ts: set[Sub], rs: list[list[int]], ds: list[list[decimal(3, 1)]], pp: set[set[int]], qq: set[set[int]], gs: list[Item.size], hs: list[Item.size], ins: list[ItemIn], jns: set[ItemIn], box: Box) by staff:
    requires:
        exists before.items[1] and exists before.items[2]  else denied
        @GO@  else bad

event put(ls: list[Sub], ms: list[Sub], xs: list[Sub], bs: set[Sub], fs: list[In]) by staff:
    returns:
        chosen: list[In]
    requires:
        exists before.items[1]  else denied
    ensures:
        after.items[1] == before.items[1] with (subs: xs, bag: bs)
        @PUT@
"""
# Two spellings of one struct: a decimal with a zero more, a moment in another zone, the keys of a JSON value in another order, a set field in another order with an item twice.
A = {
    "a": 1,
    "d": "1.50",
    "at": "2026-01-01T00:00:00Z",
    "data": {"k": 1, "j": [1, 2]},
    "inner": {"a": 3},
    "tags": ["a", "b"],
    "xs": [1, 1],
}
A2 = {
    "xs": [1, 1],
    "tags": ["b", "a", "a"],
    "inner": {"a": 3},
    "data": {"j": [1, 2], "k": 1},
    "at": "2026-01-01T01:00:00+01:00",
    "d": "1.5",
    "c": "red",
    "a": 1,
}
# A struct that leaves its defaults out, and the same struct with them.
B = {"a": 2}
B2 = {"a": 2, "c": "red", "tags": [], "xs": []}
C = {"a": 2, "xs": [1]}
ARGS = {
    "n": 1,
    "ls": [A, B],
    "ms": [A2, B2],
    "ss": [A, B, A2],
    "ts": [B2, A2],
    "rs": [[1, 2], [1, 2], []],
    "ds": [["1.0", 2], [1, "2.0"], []],
    "pp": [[1, 2], [3]],
    "qq": [[3, 3], [2, 1], [1, 2, 2]],
    "gs": [{"w": 1, "h": "2.0"}],
    "hs": [{"h": 2, "w": 1}],
    "ins": [{"rows": [[1]]}, {"rows": [[1]]}],
    "jns": [{"rows": [[1]]}, {"rows": [[1]]}],
    "box": {"subs": [A2, B]},
}
ONE = {"subs": [A, B], "bag": [B, A], "rows": [[1, 2], [1, 2], []], "w": 1, "h": 2}
TWO = {"subs": [B, A], "bag": [A2, B2, C], "rows": [[1, 2]], "w": 1, "h": 2}
STATE = {"items": {"1": ONE, "2": TWO}}
HOST = {"held": [A2, B2], "pool": [[1, [A, B]], [2, None], [3, [A]]]}


def model(go: str = "true", put: str = "true", invariant: str = "") -> str:
    """The model with a requirement of `go`, a line of `ensures` of `put`, and an invariant of the items."""
    found = MODEL.replace("@GO@", go).replace("@PUT@", put)
    return found.replace("@INVARIANT@", invariant)


class Requirement(ProjectCase):
    def go(self, line: str, command: str = "decide") -> tuple[int, str]:
        attempt = {"actor": "staff", "event": "go", "args": ARGS}
        snap = {"state": STATE, "host": HOST, "attempt": attempt}
        files = {"root.vard": model(line), "attempt.json": json.dumps(snap)}
        extra = () if command == "check" else ("attempt.json",)
        code, out, err = self.run_in(files, ".", command, "root.vard", *extra)
        return code, (out + err).strip()

    def holds(self, line: str) -> bool:
        code, said = self.go(line)
        if code:
            self.assertIn("refused bad (blocked)", said)
        return not code

    def test_two_lists_and_two_sets_compare_their_items(self):
        for line, holds in (
            # Two parameters: the items in two spellings.
            ("ls @ ms", True),
            ("ss @ ts", True),
            # A field of a record of a state.
            ("ls @ before.items[1].subs", True),
            ("ls @ before.items[2].subs", False),
            ("ss @ before.items[1].bag", True),
            ("ss @ before.items[2].bag", False),
            ("before.items[1].bag @ before.items[2].bag", False),
            ("before.items[1].subs @ before.items[2].subs", False),
            ("set(before.items[1].subs) @ set(before.items[2].subs)", True),
            # A host value, a host function that may give no set, and a field of a struct.
            ("ls @ held", True),
            ("held @ before.items[2].subs", False),
            ("ss @ (pool(1) ?? {})", True),
            ("ss @ (pool(3) ?? {})", False),
            ("ss @ (pool(2) ?? ss)", True),
            ("ls @ box.subs", True),
            # A definition, a join, a filter, and a choice.
            ("same(ls, ms)", True),
            ("same(ls, before.items[2].subs)", False),
            ("ls + ms @ ms + ls", True),
            ("ls + [] @ ms", True),
            ("ls + ms @ ms", False),
            ("{l in ls where l.a == 1} @ {m in ms where m.a < 2}", True),
            ("{l in ls where l.a == 1} @ ms", False),
            ("(if n == 1 then ls else ms) @ ms", True),
            # Lists of lists and sets of sets: a number is the number that it writes.
            ("rs @ before.items[1].rows", True),
            ("rs @ before.items[2].rows", False),
            ("rs @ ds", True),
            ("set(rs) @ set(before.items[2].rows + [])", False),
            ("pp @ qq", True),
            # Field groups and inputs as items.
            ("gs @ hs", True),
            ("set(ins) @ jns", True),
            ("ins @ ins + []", True),
        ):
            with self.subTest(line):
                # `@` stands for the comparison of the line, which each of the two operators takes.
                self.assertEqual(self.holds(line.replace("@", "==")), holds)
                if "@" in line:
                    self.assertEqual(self.holds(line.replace("@", "!=")), not holds)

    def test_a_set_holds_two_equal_structs_once(self):
        for line in ("count(ss) == 2", "count(qq) == 2", "count(jns) == 1"):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_a_written_list_or_set_holds_structures_lists_and_sets(self):
        """A list or a set that a line writes out holds a struct, an input, a field group, a list, or a set as the item that a snapshot gives: a struct by its fields with their defaults, a set once, and a number of an `int` and of a decimal as one value."""
        for line, holds in (
            ("{s in ss where s.a == 2} == {Sub(a: 2)}", True),
            (
                '{s in ss where s.a == 2} == {Sub(a: 2, c: "red", tags: {}, xs: [])}',
                True,
            ),
            ("{s in ss where s.a == 2} == {Sub(a: 2, xs: [1])}", False),
            ('count({Sub(a: 2), Sub(a: 2, c: "red")}) == 1', True),
            ("count({Sub(a: 2), Sub(a: 2, xs: [1])}) == 2", True),
            ("count([Sub(a: 2), Sub(a: 2)]) == 2", True),
            ("count({Sub(a: 2, d: 1.5), Sub(a: 2, d: 1.50)}) == 1", True),
            (
                'count({Sub(a: 5, at: "2026-01-01T01:00:00+01:00"), Sub(a: 5, at: "2026-01-01T00:00:00Z")}) == 1',
                True,
            ),
            ("[[Sub(a: 2)]] == [[Sub(a: 2, xs: [])]]", True),
            ("some(x in [Sub(a: 2)] where x in ls)", True),
            ("some(x in [Sub(a: 3)] where x in ls)", False),
            ("same(ls, [Sub(a: 2)])", False),
            ("alike([In(a: 3)], [In(a: 3)])", True),
            ("[box, box] == [box, box]", True),
            ("count({box, box}) == 1", True),
            ("rs == [[1, 2], [1, 2], []]", True),
            ("rs == [[1, 2], []]", False),
            ("ds == [[1, 2], [1, 2.0], []]", True),
            ("ds == [[1, 2.5], [1, 2], []]", False),
            ("pp == {{2, 1}, {3}}", True),
            ("pp == {{1, 2, 2}, {3, 3}}", True),
            ("qq == {{3}, {1, 2}}", True),
            ("count({[1, 2], [1, 2.0], [2, 1]}) == 2", True),
            ("count({{1, 2}, {2, 1}}) == 1", True),
            ("count([rs, rs]) == 2", True),
            ("count({rs, rs}) == 1", True),
            ("exists before.items[1] and gs == [before.items[1].size]", True),
            (
                "exists before.items[1] and exists before.items[2] and gs == [before.items[1].size, before.items[2].size]",
                False,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)

    def test_the_check_reports_a_list_beside_a_set_and_two_types_of_item(self):
        for written, message in (
            ("ls == ss", "cannot compare list[Sub] with set[Sub]"),
            ("ls == gs", "cannot compare list[Sub] with list[Item.size]"),
        ):
            with self.subTest(written):
                code, said = self.go(written, "check")
                self.assertEqual(code, 1, said)
                self.assertIn(message, said)


class After(ProjectCase):
    def put(self, line: str, after: dict, chosen: list) -> tuple[int, str]:
        args = {"ls": [A, B], "ms": [A2, B2], "xs": after["subs"], "bs": after["bag"]}
        args["fs"] = [{"a": 1}]
        snap = {
            "state": {"items": {"1": ONE}},
            "after": {"items": {"1": ONE | after}},
            "response": {"chosen": chosen},
            "effects": [],
            "host": {},
            "attempt": {"actor": "staff", "event": "put", "args": args},
        }
        files = {"root.vard": model(put=line), "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_line_of_ensures_compares_the_lists_and_sets_after_the_event(self):
        kept = {"subs": [A, B], "bag": [B, A]}
        for line, after, conforms in (
            ("after.items[1].subs == before.items[1].subs", kept, True),
            ("after.items[1].subs == ls", {"subs": [B, A], "bag": [A]}, False),
            ("after.items[1].subs == ms", {"subs": [A2, B2], "bag": [A]}, True),
            ("after.items[1].bag == set(ls)", {"subs": [], "bag": [B2, A2]}, True),
            ("after.items[1].bag == set(ls)", {"subs": [], "bag": [B]}, False),
            ("after.items[1].bag != set(ms)", kept, False),
        ):
            with self.subTest(line, after=after):
                code, said = self.put(line, after, [])
                self.assertEqual(code, 0 if conforms else 1, said)
                self.assertIn(
                    "conforms" if conforms else "mismatch at root.vard:", said
                )

    def test_a_list_that_the_host_chooses_for_the_response_does_not_compare(self):
        refused = "on a list that the host chooses for the response does not lower yet"
        for line in ("chosen == fs", "chosen != fs", "alike(chosen, fs)"):
            message = f"`{'!=' if '!=' in line else '=='}` {refused}"
            with self.subTest(line):
                code, said = self.put(line, {"subs": [], "bag": []}, [{"a": 1}])
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)
                files = {"root.vard": model(put=line)}
                code, out, err = self.run_in(files, ".", "check", "root.vard")
                self.assertEqual(code, 0, out + err)
                self.assertIn(f"put, transition: {message}", out)


class Loaded(ProjectCase):
    def test_an_invariant_compares_two_lists_of_structs(self):
        for line, holds in (
            ("i.subs != [] and i.bag != {}", True),
            ("(i.subs == i.subs and i.bag == set(i.subs + i.subs)) or i.id == 2", True),
            ("set(i.subs) == i.bag", False),
            ("i.rows != i.rows", False),
        ):
            invariant = f"    invariant:\n        all i in items:\n            {line}\n"
            files = {
                "root.vard": model(invariant=invariant),
                "state.json": json.dumps({"state": STATE, "host": HOST}),
            }
            with self.subTest(line):
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "state.json", "--state"
                )
                self.assertEqual(code, 0 if holds else 2, out + err)
                if not holds:
                    self.assertIn("the state breaks lines", out + err)

    def test_an_invariant_stops_at_what_a_structure_that_in_compares_holds(self):
        # `in` reads each field of the structure that it compares, as `==` does, so a field that Vard cannot run stops the line.
        inner = "Sub(a: if Sub(a: 1) in i.subs then 1 else 2)"
        line = f"some(r in i.subs where (if i.id == 1 then r else {inner}) in i.subs)"
        invariant = f"    invariant:\n        all i in items:\n            {line}\n"
        files = {
            "root.vard": model(invariant=invariant),
            "state.json": json.dumps({"state": {"items": {"1": ONE}}, "host": HOST}),
        }
        code, out, err = self.run_in(files, ".", "check", "root.vard")
        self.assertIn("`in` on a structure does not lower yet", out + err)
        code, out, err = self.run_in(
            files, ".", "decide", "root.vard", "state.json", "--state"
        )
        self.assertEqual(code, 2, out + err)
        self.assertIn("`in` on a structure does not lower yet", out + err)


ITEMS = """\
describe Probe

contract probe
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Sub:
    a: int
    d: decimal(4, 1) = 1

event go(xs: SORT, ys: SORT) by staff:
    requires:
        some(m in xs where some(k in ys where LINE))  else bad
"""


class Items(ProjectCase):
    """Two items of lists or sets that are lists or sets compare as the values that Vard holds them as, also through `if` and `??`. Before this pull request they compared so where their items are structs, inputs, field groups, lists, or sets, and stopped where their items are numbers."""

    def test_two_items_compare(self):
        for sort, line, xs, ys, admitted in (
            ("list[list[Sub]]", "m == k", [[{"a": 1, "d": "1.0"}]], [[{"a": 1}]], True),
            ("list[list[Sub]]", "m == k", [[{"a": 1}]], [[{"a": 2}]], False),
            ("list[list[Sub]]", "m != k", [[{"a": 1}]], [[{"a": 2}]], True),
            (
                "set[set[Sub]]",
                "m == k",
                [[{"a": 1}, {"a": 2}]],
                [[{"a": 2}, {"a": 1}]],
                True,
            ),
            ("list[list[int]]", "m == k", [[1, 2]], [[2, 1]], False),
            ("list[set[int]]", "m == k", [[1, 2]], [[2, 1, 1]], True),
            ("list[list[decimal(4, 1)]]", "m == k", [["1.0"]], [[1]], True),
            (
                "list[list[Sub]]",
                "(if count(xs) > 0 then m else k) == k",
                [[{"a": 1}]],
                [[{"a": 1}]],
                True,
            ),
            (
                "list[list[Sub]]",
                "(if count(xs) > 0 then m else k) != k",
                [[{"a": 1}]],
                [[{"a": 1}]],
                False,
            ),
            (
                "list[list[Sub]]",
                "m == (if count(xs) > 0 then k else m)",
                [[{"a": 1}]],
                [[{"a": 2}]],
                False,
            ),
            (
                "set[set[Sub]]",
                "((if count(xs) > 0 then m else absent) ?? k) == k",
                [[{"a": 1}]],
                [[{"a": 1}]],
                True,
            ),
        ):
            model = ITEMS.replace("SORT", sort).replace("LINE", line)
            attempt = {"actor": "staff", "event": "go", "args": {"xs": xs, "ys": ys}}
            snap = {"state": {}, "host": {}, "attempt": attempt}
            files = {"root.vard": model, "attempt.json": json.dumps(snap)}
            with self.subTest(sort=sort, line=line, xs=xs, ys=ys):
                code, out, err = self.run_in(files, ".", "check", "root.vard")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("does not lower yet", out)
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0 if admitted else 2, out + err)
                if not admitted:
                    self.assertIn("refused bad (blocked)", out + err)


if __name__ == "__main__":
    unittest.main()
