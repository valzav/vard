"""A field of a struct or an input that is an item of a list or a set (docs/language-reference.md §5.2): a line reads it under `all`, `some`, a filter, and `sum`, whatever holds the list or the set."""

from __future__ import annotations

import json
from unittest import mock

from test_project import ProjectCase

HEAD = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: go, fill

codes:
    denied blocked
    bad blocked
    low(n: int) blocked

enum Kind:
    small,  label "Small"
    big,  label "Big"

struct Sub:
    a: int
    b: text?

struct Line:
    qty: int
    price: decimal(6, 2)
    note: text?
    kind: Kind = "small"
    tags: list[text] = []
    marks: set[int] = {}
    due: date?
    sub: Sub?
    subs: list[Sub] = []
    item: Item?
    ok: bool = true
    at: timestamp?
    data: json?
    patch: ItemPatch?
    group dims:
        w: int = 1
        h: int = 2
        ys: list[int] = []

struct Bag:
    lines: list[Line]
    name: text

entity Item:
    id: int identity
    n: int
    lines: list[Line]
    group size:
        w: int
        h: int?
        xs: list[int] = []

state items: set[Item]

entity Box:
    id: int identity
    total: int

state boxes: set[Box]

input ItemPatch: partial Item[n]

input ItemIn: Item[n]

input LineCut: Line[-h]

let total(xs: list[Line]) = sum(x.qty * x.price for x in xs)
let big(x: Line) = x.qty > 2
let tagged(x: Line) = exists x.tags
let untagged(x: Line) = missing x.tags
let same(x: Line) = x
let same_size(z: Item.size) = z

describe Source:
    host rows: list[Sub]
    host got(key: int): list[Line]?
    host pack: set[Sub]
    action tell(n: int)

event fill(ls: list[Line]) by staff:
    requires:
        exists before.boxes[1]  else denied
        sum(l.qty for l in ls) > 3  else low(sum(l.qty for l in ls))
        all l in ls:
            l.qty > 1
        else bad
    ensures:
        after.boxes[1] == before.boxes[1] with (total: sum(l.qty for l in ls))
    effects:
        all l in ls:
            tell(l.qty)
            all s in l.subs:
                tell(s.a * 10)

event go(x: int, ls: list[Line], bag: Bag, ps: list[ItemPatch], ins: list[ItemIn], zs: list[Item.size], cuts: list[LineCut], other: json, one: Line?) by staff:
    requires:
        exists before.items[1]  else denied
"""
ONE = {"qty": 2, "price": "1.50", "note": "n", "sub": {"a": 7}, "item": 1}
TWO = {
    "qty": 3,
    "price": "2.00",
    "kind": "big",
    "tags": ["t", "t"],
    "marks": [5, 5, 6],
    "due": "2026-01-02",
    "subs": [{"a": 1, "b": "x"}, {"a": 1}],
    "item": 9,
    "ok": False,
    "at": "2026-01-02T03:04:05Z",
    "data": {"k": [1, 2], "j": None},
    "patch": {"n": 1},
    "w": 3,
}
STATE = {
    "items": {"1": {"n": 4, "w": 1, "xs": [], "lines": [TWO, ONE, ONE]}},
    "boxes": {"1": {"total": 0}},
}
HOST = {
    "rows": [{"a": 1}, {"a": 1, "b": "q"}],
    "got": [[1, [ONE]], [2, None]],
    "pack": [{"a": 1}, {"a": 1}, {"a": 2}],
}
ARGS = {
    "x": 1,
    "other": {"j": None, "k": [1, 2]},
    "ls": [ONE, TWO],
    "bag": {"lines": [TWO], "name": "b"},
    "ps": [{"n": 1}, {}],
    "ins": [{"n": 1}, {"n": 2}],
    "zs": [{"w": 5}, {"w": 6, "h": 7, "xs": [4, 4]}],
    "cuts": [{"qty": 1, "price": "1.00", "w": 2}],
}
# The line of `go` that a test adds.
LINE = len(HEAD.splitlines()) + 1


class ItemFields(ProjectCase):
    def go(self, line: str, command: str = "decide") -> tuple[int, str]:
        model = HEAD + f"        {line}  else bad\n"
        attempt = {"actor": "staff", "event": "go", "args": ARGS}
        given = json.dumps({"state": STATE, "host": HOST, "attempt": attempt})
        files = {"root.vard": model, "attempt.json": given}
        arguments = (
            ["root.vard"] if command == "check" else ["root.vard", "attempt.json"]
        )
        code, out, err = self.run_in(files, ".", command, *arguments)
        return code, (out + err).strip()

    def holds(self, line: str) -> bool:
        code, said = self.go(line)
        self.assertIn(code, (0, 2), said)
        self.assertNotIn("could not decide", said)
        return code == 0

    def fill(self, command: str, ls: list, **more) -> tuple[int, str]:
        attempt = {"actor": "staff", "event": "fill", "args": {"ls": ls}}
        given = {"state": STATE, "host": {}, "attempt": attempt} | more
        files = {"root.vard": HEAD, "attempt.json": json.dumps(given)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def test_a_line_reads_a_field_of_an_item(self):
        for line in (
            # A list parameter of structs, with a field that the item leaves to its default.
            "sum(l.qty for l in ls) == 5",
            "sum(l.qty * l.price for l in ls) == 9",
            "sum(l.price for l in ls) == 3.5",
            "total(ls) == 9",
            "count({l in ls where big(l)}) == 1",
            'count({l in ls where l.kind == "small"}) == 1',
            "count({l in ls where l.ok}) == 1",
            "count({l in ls where missing l.note}) == 1",
            "count({l in ls where l.price * 2 == l.qty + 1}) == 2",
            # A list field of a struct argument, a field of a stored record, and a host value.
            "total(bag.lines) == 6",
            "sum(l.qty for l in bag.lines) == 3",
            "sum(l.qty for l in before.items[1].lines) == 7",
            "count({l in before.items[1].lines where l.qty == 2}) == 2",
            "sum(r.a for r in rows) == 2",
            "count({r in rows where exists r.b}) == 1",
            "(sum(l.qty for l in got(1)) ?? 0) == 2",
            "(sum(l.qty for l in got(2)) ?? 0) == 0",
            # A set of structs holds an item that two of its values state once.
            "count({s in pack where s.a == 1}) == 1",
            "sum(s.a for s in pack) == 3",
            # An input that is no patch, and a field group.
            "sum(i.n for i in ins) == 3",
            "sum(z.w for z in zs) == 11",
            "count({z in zs where exists z.h and z.h == 7}) == 1",
            "count({z in zs where 4 in z.xs}) == 1",
            "sum(sum(v for v in z.xs) for z in zs) == 8",
            # A field of a date, compared with one of another item.
            'count({l in ls where exists l.due and l.due == "2026-01-02"}) == 1',
            # A moment, whatever offset writes it, and a JSON value, whatever the order of its keys.
            'count({l in ls where exists l.at and l.at == "2026-01-02T04:04:05+01:00"}) == 1',
            "count({l in ls where exists l.data and l.data == other}) == 1",
            # A list that a line builds of lists of structs.
            "sum(l.qty for l in ls + bag.lines) == 8",
            "sum(l.qty for l in (if x == 1 then ls else bag.lines)) == 5",
            "sum(l.qty for l in got(2) ?? bag.lines) == 3",
            "sum(l.qty for l in {m in ls where m.qty > 2}) == 3",
            "count(set(ls + ls)) == 2",
            # The items of a list of an item, and the fields of a struct of one.
            "sum(sum(s.a for s in l.subs) for l in ls) == 2",
            "count({l in ls where count(l.tags) == 2}) == 1",
            "count({l in ls where count(set(l.tags)) == 1}) == 1",
            "count({l in ls where count(l.marks) == 2}) == 1",
            "count({l in ls where 6 in l.marks}) == 1",
            'count({l in ls where l.tags == ["t", "t"]}) == 1',
            "count({l in ls where exists l.sub and l.sub.a == 7}) == 1",
            # A list of structs of an item, compared with another list.
            "count({l in ls where l.subs == []}) == 1",
            "count({l in ls where some(m in bag.lines where m.subs == l.subs)}) == 1",
            "count({l in ls where exists l.sub and missing l.sub.b}) == 1",
            # A struct that a field of an item holds, beside a value that a constructor builds.
            "count({l in ls where exists l.sub and l.sub == Sub(a: 7)}) == 1",
            # A choice between two items, and between structs that fields of items hold.
            "count({l in ls where some(k in bag.lines where (if x == 1 then l else k).qty == 3)}) == 1",
            "count({l in ls where some(k in bag.lines where (if x == 2 then l else k).qty == 3)}) == 2",
            "count({l in ls where some(k in bag.lines where (if x == 1 then l else k) == k)}) == 1",
            "count({l in ls where (if x == 1 then l else l) in bag.lines}) == 1",
            # A choice between an item and a structure that is no item, and a field group of an item, compare field by field with each item.
            "count({l in ls where some(s in l.subs where (if x == 1 then s else Sub(a: 9)) in l.subs)}) == 1",
            "count({l in ls where some(s in l.subs where (if x == 2 then s else Sub(a: 1)) in l.subs)}) == 1",
            'count({l in ls where some(s in l.subs where (if x == 2 then s else Sub(a: 1, b: "y")) in l.subs)}) == 0',
            "count({l in ls where some(s in l.subs where (if x == 2 then s else Sub(a: 9)) not in l.subs)}) == 1",
            "count({z in zs where (if x == 2 then z else Item.size(w: 5)) in zs}) == 2",
            "count({z in zs where (if x == 2 then z else Item.size(w: 7)) in zs}) == 0",
            "count({z in zs where (if x == 2 then z else Item.size(w: 6, h: 7, xs: [4, 4])) in zs}) == 2",
            "count({z in zs where (if x == 2 then z else Item.size(w: 9)) in [z]}) == 0",
            "count({i in ins where exists ItemIn(n: 2) and (if x == 2 then i else ItemIn(n: 2)) in ins}) == 2",
            "count({i in ins where exists ItemIn(n: 3) and (if x == 2 then i else ItemIn(n: 3)) in ins}) == 0",
            "count({z in zs where (if x == 1 then z else Item.size(w: 9)) in [z]}) == 2",
            # A field group that is an item, as the value of a field group of a constructor or of `with`.
            "count({z in zs where (before.items[1] with (size: z)).w == 5}) == 1",
            "count({z in zs where exists (before.items[1] with (size: z)).h}) == 1",
            "count({z in zs where (before.items[1] with (size: z)).xs == [4, 4]}) == 1",
            "count({z in zs where (before.items[1] with (size: z)).xs == []}) == 1",
            "count({z in zs where Item(id: 2, n: 1, lines: [], size: z).size == z}) == 2",
            "count({z in zs where Item(id: 2, n: 1, lines: [], size: same_size(z)).w == 6}) == 1",
            "count({z in zs where Item(id: 2, n: 1, lines: [], size: if x == 2 then z else Item.size(w: 1)).w == 1}) == 2",
            "count({l in ls where Line(qty: 1, price: 1, dims: l.dims).w == 1}) == 1",
            "count({l in ls where some(k in bag.lines where (l with (dims: k.dims)).w == 3)}) == 2",
            "count({l in ls where l.dims in [Line.dims(w: 1, h: 2)]}) == 1",
            "count({l in ls where some(k in bag.lines where l.dims in [k.dims])}) == 1",
            "count({l in ls where (if x == 1 then l.dims else Line.dims(w: 9)) in [Line.dims(w: 1, h: 2)]}) == 1",
            "count({l in ls where some(k in bag.lines where ((l.sub ?? k.sub).a ?? 0) == 7)}) == 1",
            # A field that refers to a record: the record is missing where its state does not hold it.
            "count({l in ls where exists l.item}) == 1",
            "count({l in ls where exists l.item and l.item.n == 4}) == 1",
            "count({l in before.items[1].lines where exists l.item}) == 2",
            "sum(l.item.n ?? 0 for l in bag.lines + ls) == 4",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))
        for line, holds in (
            ('some(l in ls where exists l.note and l.note == "n")', True),
            (
                "some(l in ls where some(s in l.subs where s.a == 1 and exists s.b))",
                True,
            ),
            # An item, and a struct that a field of an item holds, compare as one value.
            ("some(l in ls where l in bag.lines)", True),
            ("some(l in ls where some(s in l.subs where s in rows))", True),
            ("some(l in ls where exists l.sub and l.sub in rows)", False),
            ("some(l in ls where l.qty > 3)", False),
            (
                "some(l in ls where exists l.due and some(k in bag.lines where exists k.due and k.due >= l.due))",
                True,
            ),
            (
                "some(l in ls where exists l.due and some(k in bag.lines where exists k.due and k.due > l.due))",
                False,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)

    def test_an_evaluation_error_under_an_item_is_one_of_the_line(self):
        code, said = self.go("some(l in ls where l.qty / (l.qty - 2) > 0)")
        self.assertEqual(code, 2, said)
        self.assertIn(f"an evaluation error at root.vard:{LINE}", said)
        # A structure that `in` compares with each item, also where no item is there.
        built = "Item.size(w: round(1 / (x - 1), 0))"
        for items in ("zs", "{k in zs where k.w > 9}"):
            code, said = self.go(
                f"some(z in zs where (if x == 2 then z else {built}) in {items})"
            )
            self.assertEqual(code, 2, said)
            self.assertIn(f"an evaluation error at root.vard:{LINE}", said)

    def test_a_code_a_defining_line_and_an_effect_read_a_field_of_an_item(self):
        code, said = self.fill("decide", [ONE])
        self.assertEqual(code, 2, said)
        self.assertIn("refused low (blocked)", said)
        self.assertIn("arguments: n = 2", said)
        code, said = self.fill("decide", [TWO, ONE | {"qty": 1}])
        self.assertEqual(code, 2, said)
        self.assertIn("refused bad (blocked)", said)
        after = STATE | {"boxes": {"1": {"total": 5}}}
        told = ["tell(2)", "tell(3)", "tell(10)", "tell(10)"]
        more = {"after": after, "response": {}, "effects": told}
        code, said = self.fill("verify", [ONE, TWO], **more)
        self.assertEqual(code, 0, said)
        # Each struct of the list of an item gives an effect, also two equal ones.
        code, said = self.fill("verify", [ONE, TWO], **more | {"effects": told[:3]})
        self.assertEqual(code, 1, said)
        self.assertIn("the model reports tell(2), tell(3), tell(10), tell(10)", said)
        wrong = STATE | {"boxes": {"1": {"total": 4}}}
        code, said = self.fill("verify", [ONE, TWO], **more | {"after": wrong})
        self.assertEqual(code, 1, said)
        self.assertIn("mismatch at root.vard:", said)

    def test_a_line_reads_a_field_group_and_the_presence_of_a_list_field_of_an_item(
        self,
    ):
        # TWO gives dims.w 3, ONE leaves dims to its defaults; every item that is no patch holds its list and set fields.
        for line, holds in (
            ("count({l in ls where l.dims.w == 3}) == 1", True),
            ("count({l in ls where l.dims.h == 2}) == 2", True),
            ("count({l in ls where l.dims.w == 1}) == 1", True),
            ("count({l in before.items[1].lines where l.dims.w == 3}) == 1", True),
            ("count({l in bag.lines where l.dims.w == 3}) == 1", True),
            (
                "some(l in ls where some(k in before.items[1].lines where l.dims == k.dims and l.qty == k.qty))",
                True,
            ),
            ("some(l in ls where some(k in ls where l.dims != k.dims))", True),
            ("count({l in ls where exists l.tags and exists l.marks}) == 2", True),
            ("count({l in ls where missing l.tags}) == 0", True),
            ("count({l in before.items[1].lines where exists l.subs}) == 3", True),
            ("count({z in zs where exists z.xs}) == 2", True),
            # A list field of the item's field group is the item's own field.
            ("count({l in ls where exists l.dims.ys}) == 2", True),
            ("some(l in ls where missing l.dims.ys)", False),
            # ONE leaves tags to its default, the empty list, which is there.
            ("count({l in ls where tagged(l)}) == 2", True),
            ("some(l in ls where untagged(l))", False),
            ("count({l in ls where l.dims.w == 2}) == 1", False),
            ("some(l in ls where missing l.marks)", False),
            (
                "some(l in ls where some(k in before.items[1].lines where l.dims == k.dims and l.qty != k.qty))",
                False,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)
                _, said = self.go(line, "check")
                self.assertNotIn("cannot run yet", said)
        # TWO gives tags and leaves marks to the default; a structure beside the item, which leaves tags to the default, holds them too; `one` is missing.
        for line, holds in (
            ("count({l in ls where exists (if x == 1 then l else l).tags}) == 2", True),
            ("some(l in ls where missing (if x == 2 then l else l).marks)", False),
            (
                "some(l in ls where some(k in ls where missing (if x == 1 then l else k).tags))",
                False,
            ),
            (
                "count({l in ls where exists ((if x == 9 then l else absent) ?? l).marks}) == 2",
                True,
            ),
            (
                "some(l in ls where some(k in ls where missing ((if x == 1 then l else absent) ?? k).tags))",
                False,
            ),
            ("count({l in ls where exists same(l).tags}) == 2", True),
            # `in` on a choice between an item and a structure whose type holds a patch reads the patch by the fields that it sets, as `==` does.
            (
                "some(l in ls where (if x == 1 then l else Line(qty: 9, price: 9)) in ls)",
                True,
            ),
            (
                "some(l in ls where (if x == 2 then l else Line(qty: 9, price: 9)) in ls)",
                False,
            ),
            ("some(l in ls where (one ?? l) in ls)", True),
            ("some(l in ls where missing same(l).tags)", False),
            (
                "count({l in ls where exists (if x == 1 then l else l).dims.ys}) == 2",
                True,
            ),
            ("count({z in zs where exists (if x == 1 then z else z).xs}) == 2", True),
            ("some(z in zs where missing same_size(z).xs)", False),
            (
                "count({l in bag.lines where exists (if x == 1 then l else l).subs}) == 1",
                True,
            ),
            (
                "count({l in before.items[1].lines where exists ((if x == 9 then l else absent) ?? l).subs}) == 3",
                True,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)
                _, said = self.go(line, "check")
                self.assertNotIn("cannot run yet", said)
        # A list field of a structure that is no item is there wherever the structure is (§4.4), so a choice between it and an item holds the field wherever the choice is.
        for line, holds in (
            ("some(l in ls where exists (one ?? l).tags)", True),
            ("some(l in ls where missing (one ?? l).tags)", False),
            ("count({l in ls where count((one ?? l).tags) == 0}) == 1", True),
            (
                "some(l in ls where exists (if x == 1 then l else Line(qty: 1, price: 1)).tags)",
                True,
            ),
            (
                'count({l in ls where (if x == 1 then l else Line(qty: 1, price: 1, tags: ["u"])).tags == ["t", "t"]}) == 1',
                True,
            ),
            (
                'count({l in ls where (if x == 2 then l else Line(qty: 1, price: 1, tags: ["u"])).tags == ["u"]}) == 2',
                True,
            ),
            (
                "some(l in ls where tagged(if x == 1 then l else Line(qty: 1, price: 1)))",
                True,
            ),
            (
                "some(l in ls where untagged(if x == 2 then l else Line(qty: 1, price: 1)))",
                False,
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), holds)

    def test_a_patch_that_a_field_of_an_item_holds_runs(self):
        # Vard reads the fields of the patch (tests/test_patch_items.py).
        for line, admitted in (
            ("some(l in ls where exists l.patch.n and l.patch.n == 1)", True),
            ("some(l in ls where exists l.patch.n and l.patch.n == 2)", False),
            ("count({l in before.items[1].lines where missing l.patch.n}) == 2", True),
        ):
            with self.subTest(line):
                self.assertEqual(self.holds(line), admitted)

    def test_in_reads_the_patch_that_a_field_of_a_structure_holds(self):
        # `one` is `TWO` but for its patch, which `in` reads as `==` does.
        line = "some(l in ls where (one ?? l) in ls)"
        for patch, holds in (({"n": 1}, True), ({"n": 2}, False), ({}, False)):
            with (
                self.subTest(patch=patch),
                mock.patch.dict(ARGS, one=dict(TWO, patch=patch)),
            ):
                self.assertEqual(self.holds(line), holds)

    def test_what_stays_refused_is_listed(self):
        """`vard check` lists the event at the line, and `vard decide` stops there."""
        for line, message in (
            # `in` on a structure that a line builds.
            ("some(l in ls where Line(qty: 1, price: 1) in ls)", "`in` on a structure"),
            # A field group of an input that leaves out a field of the group.
            ("some(c in cuts where c.dims.w == 2)", "reading dims of a input"),
            # A value that `with` builds of an item, also through a choice (tests/test_item_with.py).
            ("some(l in ls where (l with (qty: 1)).qty == 1)", None),
            (
                "some(l in ls where ((if x == 1 then l else l) with (qty: 1)).qty == 1)",
                None,
            ),
            (
                "some(l in ls where some(k in ls where exists k.sub and ((l.sub ?? k.sub) with (a: 1)).a == 1))",
                None,
            ),
            # A field group item given to `with`.
            (
                'some(l in ls where (Bag(lines: [], name: l.note ?? "n") with (name: "m")).name == "m")',
                None,
            ),
        ):
            if message is None:
                # A constructor that holds no item is no item, and `with` on an item runs.
                with self.subTest(line):
                    self.assertTrue(self.holds(line))
                continue
            with self.subTest(line):
                code, said = self.go(line, "check")
                self.assertEqual(code, 0, said)
                self.assertIn("problems: 0", said)
                stops = f"root.vard:{LINE}: go, admission: {message} does not lower yet"
                self.assertIn(stops, said)
                code, said = self.go(line)
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)


SMALL = """\
describe Small

contract small
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Sub:
    a: int

struct Wrap:
    sub: Sub

struct Row:
    group dims:
        w: int

let pick(w: Wrap) = if true then w else w
let pick_g(g: Row.dims) = if true then g else g

describe Out:
    action log_sub(s: Sub)
    action log_xs(xs: list[int])
    action ping(n: int)

event go(ws: list[Wrap], mat: list[list[int]], gs: list[Row.dims]) by staff:
    requires:
        @LINE@  else bad
    effects:
        @EFFECT@
"""


class ItemsAsValues(ProjectCase):
    """What a review found: an item that a line gives on as a value."""

    def check(self, line: str = "true", effect: str = "ping(1)") -> str:
        model = SMALL.replace("@LINE@", line).replace("@EFFECT@", effect)
        code, out, err = self.run_in({"m.vard": model}, ".", "check", "m.vard")
        self.assertEqual(code, 0, out + err)
        return out + err

    def test_an_effect_takes_an_item_as_its_argument(self):
        # The call spells the item as a line writes it (tests/test_effect_spelling.py).
        for effect in (
            "all w in ws:\n            log_sub(w.sub)",
            "all w in ws:\n            log_sub(if true then w.sub else w.sub)",
        ):
            with self.subTest(effect):
                said = self.check(effect=effect)
                self.assertNotIn("does not lower yet", said)
        # A list that is an item of a list gives its items (tests/test_list_items.py).
        said = self.check(effect="all xs in mat:\n            log_xs(xs)")
        self.assertNotIn("does not lower yet", said)

    def test_with_runs_on_an_item_through_a_definition_or_a_field_of_a_choice(self):
        attempt = {
            "actor": "staff",
            "event": "go",
            "args": {"ws": [{"sub": {"a": 1}}], "mat": [], "gs": []},
        }
        for line, code in (
            ("some(w in ws where (pick(w) with (sub: w.sub)).sub.a == 1)", 0),
            ("some(w in ws where (pick(w) with (sub: w.sub)).sub.a == 2)", 2),
            (
                "some(w in ws where ((if true then Wrap(sub: w.sub) else Wrap(sub: w.sub)).sub with (a: 2)).a == 2)",
                0,
            ),
            (
                "some(w in ws where ((if true then Wrap(sub: w.sub) else Wrap(sub: w.sub)).sub with (a: 2)).a == 1)",
                2,
            ),
        ):
            with self.subTest(line):
                self.assertNotIn("does not lower yet", self.check(line))
                model = SMALL.replace("@LINE@", line).replace("@EFFECT@", "ping(1)")
                files = {
                    "m.vard": model,
                    "a.json": json.dumps({"state": {}, "attempt": attempt}),
                }
                found, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.assertEqual(found, code, out + err)
                if code:
                    self.assertIn("refused bad", out + err)
        # A field group that is an item gives a constructor the fields of its group, also through a definition.
        attempt["args"] = {"ws": [], "mat": [], "gs": [{"w": 4}]}
        for line, code in (
            ("some(g in gs where Row(dims: pick_g(g)).w == 4)", 0),
            ("some(g in gs where Row(dims: pick_g(g)).w == 5)", 2),
        ):
            with self.subTest(line):
                self.assertNotIn("does not lower yet", self.check(line))
                model = SMALL.replace("@LINE@", line).replace("@EFFECT@", "ping(1)")
                files = {
                    "m.vard": model,
                    "a.json": json.dumps({"state": {}, "attempt": attempt}),
                }
                found, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.assertEqual(found, code, out + err)

    def test_an_item_that_is_a_list_compares_with_another_list(self):
        said = self.check("some(m in mat where m == [1, 2])")
        self.assertNotIn("does not lower yet", said)


WAYS = """\
describe Ways

contract ways
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

struct Row:
    n: int
    xs: list[int] = []
    group g:
        ys: list[int] = []

struct Wrap:
    sub: Row

input RowPatch: partial Row[n, xs, g]

let same(p: RowPatch) = p
let there(r: Row) = exists r.xs
let wrapped(w: Wrap) = exists w.sub.xs

struct Request:
    flag: bool
    change: RowPatch
    other: RowPatch?
    row: Row
    requires:
        @RULE@  else bad

event go(x: int, rs: list[Row], ps: list[RowPatch], qs: list[Request], s: Row) by staff:
    requires:
        @LINE@  else bad
"""


OTHER_WAYS = """\
describe Ways

contract ways
    actors: staff
    default deny: bad
    events: go

codes:
    bad blocked

struct Row:
    a: int = 1
    xs: list[int] = []
    ts: set[int] = {}

host h_row: Row
host h_opt: Row?
host hs: list[Row]

event go(rs: list[Row], c: bool) by staff:
    returns:
        out: list[Row]
    requires:
        @LINE@  else bad
    ensures:
        @AFTER@
"""


class PresenceThroughWays(ProjectCase):
    """`exists` of a list field of a value that `if`, `??`, or a definition gives runs only where each way gives an item that holds every field."""

    def decides(self, found: int, code: int, said: str) -> None:
        """An answer of `vard decide` or of `vard verify`: exit 2 of `vard decide` is a refusal by the code, not a line that it could not decide or an evaluation error."""
        self.assertEqual(found, code, said)
        self.assertNotIn("could not", said)
        self.assertNotIn("evaluation error", said)
        if code == 2:
            self.assertIn("refused bad", said)

    def go(
        self,
        line: str,
        command: str,
        rule: str = "true",
        ps: list | None = None,
        change: dict | None = None,
        other: dict | None = None,
    ) -> tuple[int, str]:
        request = {"flag": True, "change": change or {}, "row": {"n": 1}}
        if other is not None:
            request["other"] = other
        args = {
            "x": 1,
            "rs": [{"n": 1}],
            "ps": [{}, {"xs": []}] if ps is None else ps,
            "qs": [request],
            "s": {"n": 2},
        }
        attempt = {"actor": "staff", "event": "go", "args": args}
        model = WAYS.replace("@LINE@", line).replace("@RULE@", rule)
        files = {
            "m.vard": model,
            "a.json": json.dumps({"state": {}, "attempt": attempt}),
        }
        arguments = ["m.vard"] if command == "check" else ["m.vard", "a.json"]
        code, out, err = self.run_in(files, ".", command, *arguments)
        return code, out + err

    def test_ways_of_items_run(self):
        for line, code in (
            ("some(r in rs where exists (if x == 1 then r else r).xs)", 0),
            ("some(r in rs where missing (if x == 1 then r else r).g.ys)", 2),
            ("some(r in rs where there(if x == 2 then r else r))", 0),
        ):
            with self.subTest(line):
                found, said = self.go(line, "decide")
                self.decides(found, code, said)

    def test_ways_of_a_patch_run(self):
        # A patch sets a list field or leaves it out, and `exists` reads which (tests/test_patch_items.py).
        for line, ps, code in (
            (
                "some(p in ps where exists (if x == 1 then p else p).xs)",
                [{}, {"xs": []}],
                0,
            ),
            ("some(p in ps where exists (if x == 1 then p else p).xs)", [{}], 2),
            ("some(p in ps where exists same(p).xs)", [{"xs": [1]}], 0),
            ("some(p in ps where exists same(p).xs)", [{"n": 1}], 2),
        ):
            with self.subTest(line, ps=ps):
                found, said = self.go(line, "decide", ps=ps)
                self.decides(found, code, said)
        for rule, change, other, code in (
            ("exists same(change).xs", {}, None, 2),
            ("exists same(change).xs", {"xs": [1]}, None, 0),
            ("exists (if flag then change else change).xs", {}, None, 2),
            ("exists (if flag then change else change).xs", {"xs": []}, None, 0),
            ("exists (other ?? change).xs", {"xs": [1]}, {}, 2),
            ("exists (other ?? change).xs", {}, {"xs": [2]}, 0),
        ):
            with self.subTest(rule, change=change, other=other):
                found, said = self.go(
                    "true", "decide", rule, change=change, other=other
                )
                self.decides(found, code, said)

    def test_a_field_group_of_a_patch_stops(self):
        # A field group of a patch holds the fields that the patch sets of it.
        line = "some(r in rs where some(p in ps where exists (if x == 2 then r.g else p.g).ys))"
        _, said = self.go(line, "check")
        self.assertIn("reading ys of a group does not lower yet", said)

    def test_ways_of_a_structure_that_is_no_item_run(self):
        # A list field of a structure that is no item, as a constructor or `with` builds it, is there wherever the structure is (§4.4).
        for line, code in (
            (
                "some(r in rs where exists (if x == 2 then Wrap(sub: r) else Wrap(sub: s)).sub.xs)",
                0,
            ),
            (
                "some(r in rs where wrapped(if x == 2 then Wrap(sub: r) else Wrap(sub: s)))",
                0,
            ),
            (
                "some(r in rs where exists (if x == 2 then r else (r with (xs: [x]))).xs)",
                0,
            ),
            (
                "some(r in rs where count((if x == 2 then r else (r with (xs: [x, x]))).xs) == 2)",
                0,
            ),
            (
                "some(r in rs where count((if x == 1 then r else (r with (xs: [x, x]))).xs) == 2)",
                2,
            ),
            (
                "some(r in rs where (if x == 2 then Wrap(sub: r) else Wrap(sub: s)).sub.n == 2)",
                0,
            ),
        ):
            with self.subTest(line):
                found, said = self.go(line, "decide")
                self.decides(found, code, said)

    def test_ways_of_a_host_value_and_of_the_response_run(self):
        # A host value and an item of the response hold a list or a set field wherever they are there, also an empty one.
        model = OTHER_WAYS
        for line, host, code in (
            (
                "some(r in rs where exists (if c then r else h_row).xs)",
                {"h_row": {"a": 1, "xs": []}},
                0,
            ),
            (
                "some(r in rs where exists (if c then r else h_row).ts)",
                {"h_row": {"a": 1}},
                0,
            ),
            (
                "some(r in rs where exists (h_opt ?? r).xs)",
                {"h_opt": {"a": 1, "xs": []}},
                0,
            ),
            (
                "some(r in rs where count((h_opt ?? r).xs) == 2)",
                {"h_opt": {"a": 1, "xs": [3, 3]}},
                0,
            ),
            ("some(r in rs where count((h_opt ?? r).xs) == 2)", {"h_opt": None}, 2),
            (
                "some(r in rs where some(h in hs where exists (if c then r else h).xs))",
                {"hs": [{"a": 1}]},
                0,
            ),
            (
                "some(r in rs where some(h in hs where exists (if c then r else h).xs))",
                {"hs": []},
                2,
            ),
        ):
            with self.subTest(line, host=host):
                attempt = {
                    "actor": "staff",
                    "event": "go",
                    "args": {"rs": [{"a": 1}], "c": False},
                }
                files = {
                    "m.vard": model.replace("@LINE@", line).replace("@AFTER@", "true"),
                    "a.json": json.dumps(
                        {"state": {}, "host": host, "attempt": attempt}
                    ),
                }
                found, out, err = self.run_in(files, ".", "decide", "m.vard", "a.json")
                self.decides(found, code, out + err)
        after = (
            "some(r in rs where some(o in out where exists (if c then r else o).xs))"
        )
        for out, code in (([{"a": 1, "xs": [], "ts": []}], 0), ([], 1)):
            with self.subTest(after, out=out):
                attempt = {
                    "actor": "staff",
                    "event": "go",
                    "args": {"rs": [{"a": 1}], "c": False},
                }
                snap = {
                    "state": {},
                    "host": {"h_row": {"a": 1}, "h_opt": None, "hs": []},
                    "attempt": attempt,
                    "after": {},
                    "response": {"out": out},
                    "effects": [],
                }
                files = {
                    "m.vard": model.replace("@LINE@", "true").replace("@AFTER@", after),
                    "v.json": json.dumps(snap),
                }
                found, said, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.decides(found, code, said + err)

    def test_a_field_group_of_a_patch_that_a_let_names_stops(self):
        # A field group of a patch holds the fields that the patch sets of it, however the line holds the group.
        model = (
            WAYS.replace(
                "event go(",
                "struct Holder:\n    part: Row.g?\n\nevent go(p_arg: RowPatch, ",
            )
            .replace("event go(", "event go(", 1)
            .replace(
                "    requires:\n        @LINE@",
                "    let:\n        pg = p_arg.g\n    requires:\n        @LINE@",
            )
        )
        for way in (
            "p_arg.g",
            "pg",
            "Holder(part: p_arg.g).part",
            "Holder(part: pg).part",
        ):
            line = f"some(r in rs where exists (if x == 2 then r.g else {way}).ys)"
            with self.subTest(way):
                files = {
                    "m.vard": model.replace("@LINE@", line).replace("@RULE@", "true")
                }
                _, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertIn("reading ys of a group does not lower yet", out + err)

    def test_a_rule_of_a_struct_stops_on_a_patch_that_a_field_holds(self):
        # The struct holds `change` as one value, and the patch in it may leave out `xs`.
        _, said = self.go(
            "true", "check", "exists (if flag then row.g else change.g).ys"
        )
        self.assertIn("reading ys of a group does not lower yet", said)
        for rule, code in (
            ("exists (if flag then row else row).xs", 0),
            ("missing (if flag then row else row).g.ys", 2),
            ("exists (if flag then row else (row with (xs: [1]))).xs", 0),
            ("(if flag then (row with (xs: [1, 1])) else row).xs == [1, 1]", 0),
            ("(if flag then row else (row with (xs: [1, 1]))).xs == [1, 1]", 2),
        ):
            with self.subTest(rule):
                found, said = self.go("true", "decide", rule)
                self.decides(found, code, said)
