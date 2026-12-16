"""A field of a struct, an input, or a field group that a list or a set holds as an item, where the field refers to a record (docs/language-reference.md §13.1): it names the record of the one state that holds its entity, on the side of the record or the argument that holds the list, as a field of a record does."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from test_project import ProjectCase

from vard import application
from vard.schema import Schema
from vard.step import Steps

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

struct Line:
    item: Product
    qty: int
    spare: Product?
    pick: Pick?
    picks: list[Pick] = []

struct Wrap:
    sub: Line

entity Order:
    id: int identity
    lines: list[Line] = []
    tags: set[Line] = {}
    group dims:
        boxed: list[Line] = []

state products: set[Product]
state orders: set[Order]

let has_price(ls: list[Line], p: int) = some(l in ls where l.item.price == p)
let line_price(l: Line, p: int) = l.item.price == p
let any_price(ls: list[Line], p: int) = has_price(ls, p)
let near(l: Line, ys: list[Line]) = some(y in ys where l.item.price < y.item.price)
let below(xs: list[Line], ys: list[Line]) = some(x in xs where some(y in ys where x.item.price < y.item.price))

describe Source:
    host given: list[Line]
    host owner: Order

event go(c: bool, ls: list[Line], k: Line) by user:
    requires:
LINES
event keep(c: bool, k: Line) by user:
    requires:
        exists before.products[1]  else bad
    ensures:
        after.products[1] == before.products[1] with (price: 9)
        after.orders == before.orders
LINES"""

PRODUCTS = {"1": {"price": 5}, "2": {"price": 6}}
LINE = {"item": 1, "qty": 2, "pick": {"item": 1}, "picks": [{"item": 1}]}
ORDERS = {
    "1": {"lines": [LINE, {"item": 2, "qty": 1}], "tags": [LINE], "boxed": [LINE]}
}
ARGS = {"c": True, "ls": [{"item": 2, "qty": 3}], "k": {"item": 1, "qty": 1}}


class ItemRecords(ProjectCase):
    def run_model(
        self, event: str, line: str, snap: dict, command: str
    ) -> tuple[int, str]:
        for held in ("before.orders[1]", "after.orders[1]", "before.products[2]"):
            if held in line:
                line = f"exists {held} and ({line})"
        if event == "go" and "  else " not in line:
            line += "  else bad"
        lines = f"        {line}\n"
        model = MODEL.replace(
            "LINES", lines if event == "go" else "        true  else bad\n", 1
        )
        model = model.replace("LINES", lines if event == "keep" else "")
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def decides(self, line: str, products: dict | None = None) -> str:
        snap = {
            "state": {"products": products or PRODUCTS, "orders": ORDERS},
            "host": {"given": [LINE], "owner": 1},
            "attempt": {"actor": "user", "event": "go", "args": ARGS},
        }
        code, said = self.run_model("go", line, snap, "decide")
        self.assertNotIn("does not lower", said)
        if code == 0:
            return "admitted"
        if "an evaluation error" in said:
            return "error"
        return said.split("refused ", 1)[1].split(" ", 1)[0]

    def test_a_field_of_an_item_of_a_stored_list_names_a_record_before_the_event(self):
        for line, decided in (
            (
                "not some(l in before.orders[1].lines where not (l.item.price >= 5))",
                "admitted",
            ),
            (
                "not some(l in before.orders[1].lines where not (l.item.price == 5))",
                "bad",
            ),
            (
                "sum(l.item.price * l.qty for l in before.orders[1].lines) == 16",
                "admitted",
            ),
            (
                "some(l in before.orders[1].lines where l.item == before.products[2])",
                "admitted",
            ),
            ("some(l in before.orders[1].tags where l.item.price == 5)", "admitted"),
            (
                "not some(l in before.orders[1].lines where not (missing l.spare))",
                "admitted",
            ),
            (
                "not some(l in before.orders[1].lines where not (exists l.item))",
                "admitted",
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_a_record_that_the_state_does_not_hold_is_missing(self):
        line = "some(l in before.orders[1].lines where missing l.item)"
        self.assertEqual(self.decides(line, {"1": {"price": 5}}), "admitted")
        self.assertEqual(self.decides(line), "bad")

    def test_a_field_of_an_item_of_an_argument_names_a_record_before_the_event(self):
        for line, decided in (
            ("not some(l in ls where not (l.item.price == 6))", "admitted"),
            ("not some(l in ls where not (l.item == before.products[2]))", "admitted"),
            ("not some(l in ls where not (l.item.price == 5))", "bad"),
            # A join or a choice of lists whose items stand before the event.
            (
                "sum(l.item.price for l in ls + before.orders[1].lines) == 17",
                "admitted",
            ),
            (
                "sum(l.item.price for l in (if c then ls else before.orders[1].lines)) == 6",
                "admitted",
            ),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decided)

    def test_a_constructor_that_gives_the_item_to_a_field_keeps_its_side(self):
        # A choice of an item and an argument, both before the event, reads the record before it.
        line = "not some(l in before.orders[1].lines where not ((if c then Wrap(sub: l) else Wrap(sub: k)).sub.item.price >= 5))"
        self.assertEqual(self.decides(line), "admitted")
        line = "some(l in before.orders[1].lines where (if c then Wrap(sub: l) else Wrap(sub: k)).sub.item.price == 6)"
        self.assertEqual(self.decides(line), "admitted")
        line = "some(l in before.orders[1].lines where (if c then Wrap(sub: k) else Wrap(sub: l)).sub.item.price == 6)"
        self.assertEqual(self.decides(line), "bad")
        line = "not some(l in before.orders[1].lines where not (Wrap(sub: l).sub.item.price >= 5))"
        self.assertEqual(self.decides(line), "admitted")
        line = "not some(l in before.orders[1].lines where not ((if c then Wrap(sub: l) else Wrap(sub: l)).sub.item.price >= 5))"
        self.assertEqual(self.decides(line), "admitted")

    def test_a_field_of_an_item_after_the_event_names_a_record_after_it(self):
        snap = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "host": {"given": [LINE], "owner": 1},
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
            ("some(l in after.orders[1].lines where l.item.price == 9)", 0),
            ("some(l in before.orders[1].lines where l.item.price == 5)", 0),
            ("some(l in after.orders[1].lines where l.item.price == 5)", 1),
            ("some(l in before.orders[1].lines where l.item.price == 9)", 1),
            (
                "sum(l.item.price for l in after.orders[1].lines + after.orders[1].lines) == 30",
                0,
            ),
            # A struct and a list of structs that a field of the item holds stand where the item does.
            (
                "some(l in after.orders[1].lines where exists l.pick and l.pick.item.price == 9)",
                0,
            ),
            (
                "some(l in after.orders[1].lines where some(k in l.picks where k.item.price == 9))",
                0,
            ),
            (
                "some(l in after.orders[1].lines where some(k in l.picks where k.item.price == 5))",
                1,
            ),
            # A list that a choice or a join gives beside a list written without an item, and a list of a field group of the record.
            (
                "some(l in (if c then after.orders[1].lines else []) where l.item.price == 9)",
                0,
            ),
            ("some(l in after.orders[1].lines + [] where l.item.price == 5)", 1),
            ("some(l in after.orders[1].dims.boxed where l.item.price == 9)", 0),
            ("some(l in before.orders[1].dims.boxed where l.item.price == 9)", 1),
            # A definition reads a record that an item of its argument names on the side of the item.
            ("has_price(after.orders[1].lines, 9)", 0),
            ("has_price(after.orders[1].lines, 5)", 1),
            ("has_price(before.orders[1].lines, 5)", 0),
            ("has_price(before.orders[1].lines, 9)", 1),
            ("any_price(after.orders[1].lines, 9)", 0),
            ("any_price(after.orders[1].lines, 5)", 1),
            ("some(l in after.orders[1].lines where line_price(l, 9))", 0),
            ("some(l in after.orders[1].lines where line_price(l, 5))", 1),
            (
                "has_price(before.orders[1].lines, 5) and has_price(after.orders[1].lines, 9)",
                0,
            ),
        ):
            with self.subTest(line):
                code, said = self.run_model("keep", line, snap, "verify")
                self.assertNotIn("does not lower", said)
                self.assertEqual(code, result, said)
        # A join of lists before and after the event gives its items no one side.
        line = "some(l in before.orders[1].lines + after.orders[1].lines where l.item.price == 9)"
        code, said = self.run_model("keep", line, snap, "verify")
        self.assertEqual(code, 2, said)
        self.assertIn("reading item of a struct does not lower yet", said)
        # One call of a definition reads one side.
        line = "below(before.orders[1].lines, after.orders[1].lines)"
        code, said = self.run_model("keep", line, snap, "verify")
        self.assertEqual(code, 2, said)
        self.assertIn(
            "reading records through below on two sides of the event does not lower yet",
            said,
        )
        # An argument of the event names its record before the event.
        for line, result in (("line_price(k, 5)", 0), ("line_price(k, 9)", 1)):
            with self.subTest(line):
                code, said = self.run_model("keep", line, snap, "verify")
                self.assertEqual(code, result, said)
        code, said = self.run_model(
            "keep", "near(k, after.orders[1].lines)", snap, "verify"
        )
        self.assertEqual(code, 2, said)
        self.assertIn(
            "reading records through near on two sides of the event does not lower yet",
            said,
        )

    def test_a_definition_reads_a_record_that_an_item_of_an_argument_names_before_the_event(
        self,
    ):
        for line, decision in (
            ("has_price(ls, 6)", "admitted"),
            ("has_price(ls, 5)", "bad"),
            ("some(l in ls where line_price(l, 6))", "admitted"),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decision)

    def test_a_record_that_a_host_value_names_holds_its_list_before_the_event(self):
        for line, decision in (
            (
                "exists owner and some(l in owner.lines where l.item.price == 5)",
                "admitted",
            ),
            ("exists owner and some(l in owner.lines where l.item.price == 9)", "bad"),
        ):
            with self.subTest(line):
                self.assertEqual(self.decides(line), decision)

    def test_an_item_of_a_host_value_names_its_record_before_the_event(self):
        # The event raises the price of product 1 from 5 to 9; a host value names its records before the event, as `owner.lines` does.
        snap = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "host": {"given": [LINE], "owner": 1},
            "attempt": {
                "actor": "user",
                "event": "keep",
                "args": {"c": False, "k": {"item": 1, "qty": 1}},
            },
            "after": {
                "products": {"1": {"price": 9}, "2": {"price": 6}},
                "orders": ORDERS,
            },
            "response": {},
            "effects": [],
        }
        for line, result in (
            ("some(l in given where l.item.price == 5)", 0),
            ("some(l in given where l.item.price == 9)", 1),
            ("some(l in given where some(p in l.picks where p.item.price == 5))", 0),
            ("some(l in given where some(p in l.picks where p.item.price == 9))", 1),
            ("has_price(given, 5)", 0),
            ("has_price(given, 9)", 1),
            ("some(l in given + before.orders[1].lines where l.item.price == 9)", 1),
            ("some(l in (if c then [] else given) where l.item.price == 5)", 0),
            ("has_price(before.orders[1].lines, 5) and has_price(given, 5)", 0),
        ):
            with self.subTest(line):
                code, said = self.run_model("keep", line, snap, "verify")
                self.assertNotIn("does not lower", said)
                self.assertNotIn("evaluation error", said)
                self.assertEqual(code, result, said)
        # A join with a list after the event gives its items no one side.
        for line, message in (
            (
                "some(l in given + after.orders[1].lines where l.item.price == 9)",
                "reading item of a struct does not lower yet",
            ),
            (
                "below(given, after.orders[1].lines)",
                "reading records through below on two sides of the event does not lower yet",
            ),
        ):
            with self.subTest(line):
                code, said = self.run_model("keep", line, snap, "verify")
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)

    def test_a_rule_of_an_item_reads_the_records_of_a_list_of_its_own(self):
        # The rule of Line reads the products that its picks name, on the side of the line.
        model = MODEL.replace(
            "    picks: list[Pick] = []\n",
            "    picks: list[Pick] = []\n    requires:\n        not some(p in picks where not (p.item.price >= 5))  else bad\n",
        )
        model = model.replace("LINES", "        true  else bad\n", 1).replace(
            "LINES", ""
        )
        args = {**ARGS, "ls": [{"item": 2, "qty": 3, "picks": [{"item": 1}]}]}
        for price, result in ((5, 0), (4, 2)):
            snap = {
                "state": {
                    "products": {"1": {"price": price}, "2": {"price": 6}},
                    "orders": {},
                },
                "host": {"given": [], "owner": 1},
                "attempt": {"actor": "user", "event": "go", "args": args},
            }
            files = {"root.vard": model, "attempt.json": json.dumps(snap)}
            with self.subTest("before", price=price):
                code, out, err = self.run_in(
                    files, ".", "decide", "root.vard", "attempt.json"
                )
                self.assertNotIn("does not lower", out + err)
                self.assertEqual(code, result, out + err)
        for before, after, result in ((5, 4, 1), (4, 9, 0)):
            snap = {
                "state": {
                    "products": {"1": {"price": before}, "2": {"price": 6}},
                    "orders": ORDERS,
                },
                "host": {"given": [], "owner": 1},
                "attempt": {
                    "actor": "user",
                    "event": "keep",
                    "args": {"c": True, "k": {"item": 2, "qty": 1}},
                },
                "after": {
                    "products": {"1": {"price": after}, "2": {"price": 6}},
                    "orders": ORDERS,
                },
                "response": {},
                "effects": [],
            }
            model_after = model.replace("with (price: 9)", f"with (price: {after})")
            files = {"root.vard": model_after, "attempt.json": json.dumps(snap)}
            with self.subTest("after", before=before, after=after):
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "attempt.json"
                )
                self.assertNotIn("does not lower", out + err)
                self.assertEqual(code, result, out + err)

    def test_an_item_with_no_side_stays_refused(self):
        snap = {
            "state": {"products": PRODUCTS, "orders": ORDERS},
            "host": {"given": [LINE], "owner": 1},
            "attempt": {"actor": "user", "event": "go", "args": ARGS},
        }
        for line in ("not some(l in [k] where not (l.item.price == 5))",):
            with self.subTest(line):
                code, said = self.run_model("go", line, snap, "decide")
                self.assertEqual(code, 2, said)
                self.assertIn("does not lower yet", said)

    def test_an_invariant_reads_a_record_that_an_item_names(self):
        model = MODEL.replace(
            "state orders: set[Order]\n",
            "state orders: set[Order]\n    invariant:\n        all o in orders:\n            all l in o.lines:\n                l.item.price > 4  else bad\n",
        )
        model = model.replace("LINES", "        true  else bad\n", 1)
        model = model.replace("LINES", "")
        for price, result in ((5, 0), (4, 2)):
            snap = {
                "state": {
                    "products": {"1": {"price": price}, "2": {"price": 6}},
                    "orders": ORDERS,
                },
                "host": {"given": [LINE], "owner": 1},
            }
            files = {"root.vard": model, "attempt.json": json.dumps(snap)}
            with self.subTest(price):
                code, out, err = self.run_in(
                    files, ".", "decide", "--state", "root.vard", "attempt.json"
                )
                said = out + err
                self.assertNotIn("does not lower", said)
                self.assertEqual(code, result, said)
                self.assertEqual("refused bad" in said, price == 4, said)


GROUPS = """\
describe Probe

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: user
    default deny: denied
    events: go

entity Tag:
    id: int identity
state tags: set[Tag]

entity Doc:
    id: int identity
    group meta:
        owner: Tag?
        n: int = 0
state docs: set[Doc]

entity Holder:
    id: int identity
    metas: list[Doc.meta]
state holders: set[Holder]

struct Flag:
    ok: bool

let found(g: Doc.meta) = exists Doc(id: 9, meta: g).owner

event go(ms: list[Doc.meta]) by user:
    requires:
        exists before.docs[1] and exists before.holders[1]  else bad
@REQUIRES@
    ensures:
        missing after.tags[1]
        after.holders == before.holders
        all m in ms:
            after.docs[m.n] == Doc(id: m.n, meta: m)
        all d in before.docs:
            after.docs[d.id] == d
@ENSURES@
"""


GROUP_STATE = {
    "tags": {"1": {}},
    "docs": {"1": {"n": 1}},
    "holders": {"1": {"metas": [{"owner": 1, "n": 5}]}},
}
GROUP_AFTER = {
    "tags": {},
    "docs": {"1": {"n": 1}, "2": {"owner": 1, "n": 2}, "3": {"n": 3}},
    "holders": {"1": {"metas": [{"owner": 1, "n": 5}]}},
}
GROUP_ARGS = {"ms": [{"owner": 1, "n": 2}, {"n": 3}]}


class GroupItems(ProjectCase):
    """A field group that is an item, given to a constructor or `with` as the value of a field group: a field that refers to a record names it on the side of the argument or the record that holds the list."""

    def files(self, requires: str = "", ensures: str = "") -> dict[str, str]:
        model = GROUPS.replace("@REQUIRES@", requires).replace("@ENSURES@", ensures)
        attempt = {"actor": "user", "event": "go", "args": GROUP_ARGS}
        given = {"state": GROUP_STATE, "host": {}, "attempt": attempt}
        checked = dict(given, after=GROUP_AFTER, response={}, effects=[])
        return {
            "m.vard": model,
            "g.json": json.dumps(given),
            "v.json": json.dumps(checked),
        }

    def test_the_record_is_on_the_side_of_what_holds_the_list(self):
        for line, admitted in (
            ("some(m in ms where exists (before.docs[1] with (meta: m)).owner)", True),
            ("some(m in ms where missing (before.docs[1] with (meta: m)).owner)", True),
            (
                "not some(m in ms where missing (before.docs[1] with (meta: m)).owner)",
                False,
            ),
        ):
            files = self.files(requires=f"        {line}  else bad\n")
            with self.subTest(line):
                code, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("cannot run yet", out + err)
                code, out, err = self.run_in(files, ".", "decide", "m.vard", "g.json")
                self.assertEqual(code, 0 if admitted else 2, out + err)
        held = "exists after.holders[1] and exists before.holders[1] and"
        for line, conforms in (
            (
                "count({m in ms where exists (after.docs[1] with (meta: m)).owner}) == 1",
                True,
            ),
            (
                "count({m in ms where exists (after.docs[1] with (meta: m)).owner}) == 0",
                False,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where exists Doc(id: 9, meta: m).owner}}) == 0",
                True,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where exists Doc(id: 9, meta: m).owner}}) == 1",
                False,
            ),
            (
                f"{held} count({{m in before.holders[1].metas where exists (after.docs[1] with (meta: m)).owner}}) == 1",
                True,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where exists (before.docs[1] with (meta: m)).owner}}) == 0",
                True,
            ),
            # In the body of a definition and in a field that a constructor gives, as on the line.
            (
                f"{held} count({{m in after.holders[1].metas where found(m)}}) == 0",
                True,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where found(m)}}) == 1",
                False,
            ),
            (
                f"{held} count({{m in before.holders[1].metas where found(m)}}) == 1",
                True,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where Flag(ok: exists (before.docs[1] with (meta: m)).owner).ok}}) == 0",
                True,
            ),
            (
                f"{held} count({{m in after.holders[1].metas where Flag(ok: exists (before.docs[1] with (meta: m)).owner).ok}}) == 1",
                False,
            ),
        ):
            files = self.files(ensures=f"        {line}\n")
            with self.subTest(line):
                code, out, err = self.run_in(files, ".", "check", "m.vard")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("cannot run yet", out + err)
                code, out, err = self.run_in(files, ".", "verify", "m.vard", "v.json")
                self.assertEqual(code, 0 if conforms else 1, out + err)

    def test_a_group_of_a_patch_that_an_item_gives_stays_refused(self):
        # A patch may leave out a field that the group requires, and the record would lose it.
        model = self.files()["m.vard"].replace(
            "event go(ms: list[Doc.meta])",
            "input P: partial Doc[meta]\n\nevent go(ms: list[Doc.meta], ps: list[P])",
        )
        message = "giving meta a field group of a patch does not lower yet"
        for line in (
            "some(p in ps where some(m in ms where Doc(id: 9, meta: p.meta ?? m).n == 0))",
            "some(p in ps where some(m in ms where (before.docs[1] with (meta: p.meta ?? m)).n == 0))",
        ):
            with self.subTest(line):
                lines = model.replace(
                    "  else bad\n", f"  else bad\n        {line}  else bad\n", 1
                )
                _, out, err = self.run_in({"m.vard": lines}, ".", "check", "m.vard")
                self.assertIn(f"go, admission: {message}", out + err)

    def test_the_refusal_names_the_file_of_the_definition(self):
        defs = """\
describe Defs

entity Item:
    id: int identity
    group size:
        w: int
        h: int
state items: set[Item]
input ItemPatch: partial Item[size]
let make(d: Item.size) = Item(id: 2, size: d).w
"""
        root = """\
describe Probe as Defs from "defs.vard"

contract probe
    actors: staff
    default deny: denied
    events: go

codes:
    denied blocked
    bad blocked

event go(c: bool, zs: list[Item.size], p: ItemPatch) by staff:
    requires:
        some(z in zs where exists p.size and make(if c then z else p.size) == 5)  else bad
"""
        files = {"defs.vard": defs, "root.vard": root}
        _, out, err = self.run_in(files, ".", "check", "root.vard")
        message = "giving size a field group of a patch does not lower yet"
        self.assertIn(f"defs.vard:10: go, admission: {message}", out + err)

    def test_the_model_step_builds_records_of_group_items(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder, "m.vard")
        path.write_text(self.files()["m.vard"])
        given = json.loads(self.files()["g.json"])
        after = Steps(Schema(application.load(str(path)))).step(given).after
        assert after is not None
        self.assertEqual(after["docs"], GROUP_AFTER["docs"])
