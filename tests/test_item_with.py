"""`with` on a struct, an input, or a field group that a list or a set holds as an item, and on a struct that a field of such an item holds (docs/language-reference.md §4.9): the value reads each field that `with` does not set from the item, and a field that refers to a record names the record on the side of the item, also through `if`, `??`, a definition, or a field of a value that holds the item."""

from __future__ import annotations

import json

from test_project import ProjectCase

MODEL = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: user
    default deny: denied
    events: go, keep

entity Product:
    id: int identity
    price: int

struct Pick:
    item: Product
    n: int = 1

input Edit: partial Pick[n]

struct Line:
    item: Product
    qty: int
    note: text?
    pick: Pick?
    picks: list[Pick] = []

struct Noted:
    qty: int
    edit: Edit

struct Wrap:
    sub: Line

entity Order:
    id: int identity
    item: Product
    qty: int
    lines: list[Line] = []
    tags: set[Line] = {}

state products: set[Product]
state orders: set[Order]

let bumped(l: Line) = l with (qty: 9)
let bumped_price(l: Line) = (l with (qty: 9)).item.price
let total(x: Line, y: Order) = (x with (qty: 1)).item.price + (y with (qty: 1)).item.price
let pair(x: Line, y: Line) = (x with (qty: 1)).item.price + (y with (qty: 1)).item.price

event go(c: bool, ls: list[Line], k: Line, ns: list[Noted], m: Noted?) by user:
    requires:
LINES
event keep(c: bool, k: Line, opt: Line?) by user:
    requires:
        exists before.products[1]  else bad
    ensures:
        after.products[1] == before.products[1] with (price: 9)
        after.orders == before.orders
LINES"""

PRODUCTS = {"1": {"price": 5}, "2": {"price": 6}}
LINE = {
    "item": 1,
    "qty": 2,
    "note": "x",
    "pick": {"item": 1, "n": 3},
    "picks": [{"item": 1}],
}
ORDERS = {
    "1": {"item": 1, "qty": 4, "lines": [LINE, {"item": 2, "qty": 1}], "tags": [LINE]}
}
ARGS = {
    "c": True,
    "ls": [{"item": 2, "qty": 3}],
    "k": {"item": 1, "qty": 1},
    "ns": [{"qty": 1, "edit": {"n": 4}}],
}


class ItemWith(ProjectCase):
    def run_model(
        self, event: str, line: str, snap: dict, lowers: bool = True
    ) -> tuple[int, str]:
        command = "decide" if event == "go" else "verify"
        for held in (
            "before.orders[1]",
            "after.orders[1]",
            "before.products[1]",
            "before.products[2]",
        ):
            if held in line:
                line = f"exists {held} and ({line})"
        if event == "go":
            line += "  else bad"
        lines = f"        {line}\n"
        model = MODEL.replace(
            "LINES", lines if event == "go" else "        true  else bad\n", 1
        )
        model = model.replace("LINES", lines if event == "keep" else "")
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        said = (out + err).strip()
        if lowers:
            self.assertNotIn("does not lower", said)
        return code, said

    def decides(self, line: str) -> str:
        snap = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "attempt": {"actor": "user", "event": "go", "args": ARGS},
        }
        code, said = self.run_model("go", line, snap)
        if code == 0:
            return "admitted"
        if "refused " not in said:
            return said
        return said.split("refused ", 1)[1].split(" ", 1)[0]

    def test_with_on_an_item_keeps_the_fields_that_it_does_not_set(self):
        for line, decided in (
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).qty == 9)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).qty == 2)",
                "bad",
            ),
            (
                'some(l in before.orders[1].lines where ((l with (qty: 9)).note ?? "y") == "x")',
                "admitted",
            ),
            (
                'some(l in before.orders[1].lines where ((l with (note: absent)).note ?? "y") == "x")',
                "bad",
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).pick.n? == 3)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).pick.n? == 1)",
                "bad",
            ),
            (
                "some(l in before.orders[1].lines where count((l with (qty: 9)).picks) == 1)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where count((l with (qty: 9)).picks) == 2)",
                "bad",
            ),
            (
                "some(l in before.orders[1].tags where (l with (qty: 9)).qty == 9)",
                "admitted",
            ),
            ("some(l in ls where (l with (qty: 9)).qty == 9)", "admitted"),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_with_on_an_item_compares_with_another_value(self):
        for line, decided in (
            (
                "some(l in before.orders[1].lines where (l with (qty: 2)) == l)",
                "admitted",
            ),
            ("some(l in before.orders[1].lines where (l with (qty: 3)) == l)", "bad"),
            (
                "some(l in before.orders[1].lines where (l with (qty: 1)) == Line(item: before.products[2], qty: 1))",
                "admitted",
            ),
            (
                "some(l in ls where (l with (qty: 1, item: before.products[1])) == k)",
                "admitted",
            ),
            (
                "some(l in ls where (l with (qty: 2, item: before.products[1])) == k)",
                "bad",
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_with_on_an_item_names_a_record_before_the_event(self):
        for line, decided in (
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).item.price == 6)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).item.price == 7)",
                "bad",
            ),
            (
                "not some(l in ls where not ((l with (qty: 9)).item.price == 6))",
                "admitted",
            ),
            ("not some(l in ls where not ((l with (qty: 9)).item.price == 5))", "bad"),
            (
                "some(l in before.orders[1].lines where (l with (qty: 9)).pick.item.price? == 5)",
                "admitted",
            ),
            (
                "not some(l in ls where not ((l with (item: before.products[1])).item.price == 5))",
                "admitted",
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_with_on_a_choice_a_definition_or_a_field_that_holds_the_item(self):
        for line, decided in (
            (
                "not some(l in before.orders[1].lines where not (((if c then k else l) with (qty: 9)).item.price == 5))",
                "admitted",
            ),
            (
                "not some(l in before.orders[1].lines where not (((if c then l else k) with (qty: 9)).item.price == 5))",
                "bad",
            ),
            (
                "some(l in before.orders[1].lines where ((l.pick ?? Pick(item: before.products[2])) with (n: 4)).item.price == 6)",
                "admitted",
            ),
            (
                "not some(l in before.orders[1].lines where not (((l.pick ?? Pick(item: before.products[2])) with (n: 4)).item.price == 5))",
                "bad",
            ),
            (
                "some(l in before.orders[1].lines where ((l.pick ?? Pick(item: before.products[2])) with (n: 4)).n == 4)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where bumped(l).item.price == 6)",
                "admitted",
            ),
            ("some(l in before.orders[1].lines where bumped(l).qty == 2)", "bad"),
            (
                "some(l in before.orders[1].lines where (Wrap(sub: l).sub with (qty: 9)).item.price == 6)",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where (Wrap(sub: l).sub with (qty: 9)).item.price == 7)",
                "bad",
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_with_on_an_item_after_the_event_names_a_record_after_it(self):
        snap = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "attempt": {
                "actor": "user",
                "event": "keep",
                "args": {"c": True, "k": {"item": 1, "qty": 1}},
            },
            "after": {
                "products": {"1": {"price": 9}, "2": {"price": 6}},
                "orders": ORDERS,
            },
            "response": {},
            "effects": [],
        }
        for line, result in (
            (
                "some(l in after.orders[1].lines where (l with (qty: 4)).item.price == 9)",
                0,
            ),
            (
                "some(l in after.orders[1].lines where (l with (qty: 4)).item.price == 5)",
                1,
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 4)).item.price == 5)",
                0,
            ),
            (
                "some(l in before.orders[1].lines where (l with (qty: 4)).item.price == 9)",
                1,
            ),
            ("some(l in after.orders[1].lines where bumped(l).item.price == 9)", 0),
            ("some(l in after.orders[1].lines where bumped(l).item.price == 5)", 1),
            # A struct that a field of the item holds, which `with` keeps, stands where the item does.
            (
                "some(l in after.orders[1].lines where (l with (qty: 4)).pick.item.price? == 9)",
                0,
            ),
            (
                "some(l in after.orders[1].lines where (l with (qty: 4)).pick.item.price? == 5)",
                1,
            ),
            # `with` on a struct that a field of the item holds, a list field that `with` keeps, and a choice of the item and a value of `with` on it.
            (
                "some(l in after.orders[1].lines where (l.pick with (n: 4)).item.price? == 9)",
                0,
            ),
            (
                "some(l in after.orders[1].lines where (l.pick with (n: 4)).item.price? == 5)",
                1,
            ),
            (
                "some(l in after.orders[1].lines where some(p in (l with (qty: 4)).picks where p.item.price == 9))",
                0,
            ),
            (
                "some(l in after.orders[1].lines where (if c then l else (l with (qty: 4))).item.price == 9)",
                0,
            ),
            # The item on the right of `??`, behind a missing argument, both before the event.
            (
                "some(l in before.orders[1].lines where (opt ?? (l with (qty: 4))).pick.item.price? == 5)",
                0,
            ),
            (
                "some(l in before.orders[1].lines where (opt ?? (l with (qty: 4))).pick.item.price? == 9)",
                1,
            ),
            # A record of a state holds its own side, beside an argument of the event in a definition and beside another record in a choice.
            ("total(k, after.orders[1]) == 14", 0),
            ("total(k, after.orders[1]) == 18", 1),
            (
                "((if c then after.orders[1] else before.orders[1]) with (qty: 5)).item.price == 9",
                0,
            ),
            # A definition that reads the record in its body reads it on the side of the item that the line gives it.
            ("some(l in after.orders[1].lines where bumped_price(l) == 9)", 0),
            ("some(l in after.orders[1].lines where bumped_price(l) == 5)", 1),
            ("some(l in before.orders[1].lines where bumped_price(l) == 5)", 0),
            # A record of a state that one way names stands where its state does, beside an item after the event in the other way.
            (
                "some(l in after.orders[1].lines where (if c then (l with (qty: 4)) else (l with (item: before.products[2]))).item.price == 9)",
                0,
            ),
            (
                "some(l in after.orders[1].lines where (if c then (l with (item: before.products[2])) else (l with (qty: 4))).item.price == 6)",
                0,
            ),
        ):
            with self.subTest(line):
                code, said = self.run_model("keep", line, snap)
                self.assertEqual(code, result, said)

    def test_with_on_an_item_of_no_one_side_stays_refused(self):
        go = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "attempt": {"actor": "user", "event": "go", "args": ARGS},
        }
        keep = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "attempt": {
                "actor": "user",
                "event": "keep",
                "args": {"c": True, "k": {"item": 1, "qty": 1}},
            },
            "after": {"products": PRODUCTS, "orders": ORDERS},
            "response": {},
            "effects": [],
        }
        for event, snap, line in (
            # A list that a line writes out gives its item no side.
            (
                "go",
                go,
                "not some(l in [k] where not ((l with (qty: 9)).item.price == 5))",
            ),
            (
                "go",
                go,
                "some(l in [k] where (l with (qty: 9)).pick.item.price? == 5)",
            ),
            (
                "go",
                go,
                "some(l in [k] where (l.pick with (n: 4)).item.price? == 5)",
            ),
            # An item after the event behind an argument before it.
            (
                "keep",
                keep,
                "some(l in after.orders[1].lines where (opt ?? (l with (qty: 4))).pick.item.price? == 9)",
            ),
            # An item after the event in one way, and an argument before it in the other.
            (
                "keep",
                keep,
                "some(l in after.orders[1].lines where ((if c then l else k) with (qty: 4)).item.price == 5)",
            ),
        ):
            with self.subTest(line):
                code, said = self.run_model(event, line, snap, lowers=False)
                self.assertEqual(code, 2, said)
                self.assertIn("reading item of a struct does not lower yet", said)

    def test_with_on_an_item_gives_the_patch_that_a_field_of_the_item_holds(self):
        # `with` that does not set the field takes the patch from the item, and one that sets it gives its own.
        for line, answer in (
            ("some(x in ns where (x with (qty: 2)).edit.n? == 4)", "admitted"),
            ("some(x in ns where (x with (qty: 2)).edit.n? == 5)", "bad"),
            ("some(x in ns where nonempty (x with (qty: 2)).edit)", "admitted"),
            ("some(x in ns where nonempty (m ?? (x with (qty: 2))).edit)", "admitted"),
            ("some(x in ns where nonempty (x with (edit: Edit())).edit)", "bad"),
            (
                "some(x in ns where (x with (edit: Edit(n: 5))).edit.n? == 5)",
                "admitted",
            ),
            ("some(x in ns where (x with (qty: 2)).edit == x.edit)", "admitted"),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), answer)

    def test_with_on_an_item_stops_where_its_records_cannot_be_read(self):
        keep = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "attempt": {
                "actor": "user",
                "event": "keep",
                "args": {"c": True, "k": {"item": 1, "qty": 1}},
            },
            "after": {"products": PRODUCTS, "orders": ORDERS},
            "response": {},
            "effects": [],
        }
        for event, snap, line, message in (
            # One call of a definition reads records by identity on one side only.
            (
                "keep",
                keep,
                "some(l in after.orders[1].tags where pair(k, l) == 14)",
                "reading records through pair on two sides of the event",
            ),
        ):
            with self.subTest(line):
                code, said = self.run_model(event, line, snap, lowers=False)
                self.assertEqual(code, 2, said)
                self.assertIn(f"{message} does not lower yet", said)
