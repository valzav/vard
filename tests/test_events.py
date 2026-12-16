"""An application event: its snapshots, its admission, and the check of the state after it."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked, scenarios
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema, effects_of
from vard.snapshot import SnapshotError

ROOT = Path(__file__).resolve().parent.parent
SHOP = str(ROOT / "examples/shop/actions.vard")
SCENARIOS = str(ROOT / "examples/shop/scenarios.md")
BASES, _ = scenarios.load(SCENARIOS)

# A requirement that reads a value another line establishes, in a positive
# condition: while the item is missing, only the line that establishes it reports.
PROBE = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied        blocked
    missing_item  blocked
    wrong_state   blocked

entity Item:
    id: int identity
    state: text

state items: set[Item]

event touch(id: int) by staff:
    let item = before.items[id]
    requires:
        exists item  else missing_item
        item.state == "open"  else wrong_state
"""


class Snapshots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(SHOP))
        cls.event, cls.file = cls.schema.event("create_order")

    def relations(self, snap: dict) -> dict:
        return app_snapshot.to_relations(self.schema, self.event, self.file, snap, {})

    def base(self) -> dict:
        return copy.deepcopy(BASES["open_product"])

    def rejects(self, change, message: str) -> None:
        snap = self.base()
        change(snap)
        with self.assertRaisesRegex(SnapshotError, message):
            self.relations(snap)

    def test_the_base_lowers_with_canonical_decimals_and_defaults(self):
        rows = self.relations(self.base())
        self.assertEqual(rows["arg?input?amount"], [("100",)])
        self.assertEqual(rows["arg?input?currency"], [("USD",)])
        self.assertEqual(rows["arg?input?fx_rate"], [("1",)])
        self.assertEqual(rows["before?products?tax_pct"], [(7, "10")])
        self.assertEqual(rows["before?products?categories"], [(7, 0, "books")])
        self.assertEqual(
            rows["before?products?created_at"], [(7, "2026-09-01T09:00:00+00:00")]
        )
        self.assertEqual(rows["attempt_actor"], [("staff",)])
        self.assertEqual(rows["before?products?retire_date"], [])

    def test_a_text_holds_a_tab_a_line_break_and_the_character_zero(self):
        snap = self.base()
        snap["state"]["products"]["7"]["name"] = "a\tb\r\nc\0d"
        rows = self.relations(snap)
        self.assertEqual(rows["before?products?name"], [(7, "a\tb\r\nc\0d")])

    def test_decimals_must_fit_their_type(self):
        def amount(value):
            return lambda s: s["attempt"]["args"]["input"].update(amount=value)

        self.rejects(amount("1.005"), "more than 2 decimal places")
        self.rejects(amount("10000000000000.00"), "more than 13 integer digits")
        self.rejects(amount(1.5), "decimal string")
        self.rejects(amount("1e3"), "not a decimal number")
        self.rejects(amount(True), "decimal string")

    def test_arguments_must_match_the_parameters(self):
        args = lambda s: s["attempt"]["args"]
        self.rejects(lambda s: args(s)["input"].pop("customer_name"), "is required")
        self.rejects(
            lambda s: args(s)["input"].update(nickname="A"), "no field nickname"
        )
        self.rejects(lambda s: args(s).update(new_id=5), "no parameter new_id")
        self.rejects(lambda s: args(s).pop("product_id"), "product_id is required")
        self.rejects(lambda s: args(s).update(product_id=2**31), "32 bits")
        self.rejects(
            lambda s: args(s)["input"].update(customer_type="agency"),
            "not a value of CustomerType",
        )
        self.rejects(
            lambda s: args(s)["input"].update(order_date="2026-02-30"),
            "not a date",
        )
        self.rejects(
            lambda s: args(s)["input"].update(order_date="20261031"),
            "YYYY-MM-DD",
        )
        self.rejects(
            lambda s: args(s).update(overrides={"tax_pct": "1", "absent": ["tax_pct"]}),
            "both set and absent",
        )
        self.rejects(
            lambda s: args(s).update(overrides={"absent": ["tax_mode"]}),
            "no field tax_mode",
        )

    def test_a_transition_snapshot_holds_the_state_after_and_the_identities(self):
        def transition(snap: dict) -> dict:
            return app_snapshot.to_relations(
                self.schema, self.event, self.file, snap, {}, transition=True
            )

        snap = self.base()
        with self.assertRaisesRegex(SnapshotError, "`after`"):
            transition(snap)
        snap["after"] = copy.deepcopy(snap["state"])
        with self.assertRaisesRegex(SnapshotError, "a snapshot has no after"):
            self.relations(snap)
        snap["response"] = {"new_id": 30}
        rows = transition(snap)
        self.assertEqual(rows["response?new_id"], [(30,)])
        self.assertEqual(rows["after?products?tax_pct"], [(7, "10")])
        snap["after"]["products"]["7"]["tax_pct"] = "10.005"
        with self.assertRaisesRegex(SnapshotError, "after.products.7.tax_pct"):
            transition(snap)
        snap["after"] = copy.deepcopy(snap["state"])
        snap["response"] = {"product_id": 7}
        with self.assertRaisesRegex(SnapshotError, "returns no product_id"):
            transition(snap)

    def test_the_attempt_names_the_programs_event_and_a_declared_actor(self):
        self.rejects(
            lambda s: s["attempt"].update(event="delete_product"), "create_order"
        )
        self.rejects(
            lambda s: s["attempt"].update(actor="admin"), "not a declared actor"
        )

    def test_records_store_every_field_with_its_type(self):
        product = lambda s: s["state"]["products"]["7"]
        self.rejects(lambda s: product(s).pop("status"), "status is required")
        self.rejects(lambda s: product(s).update(name="x" * 256), "longer than 255")
        self.rejects(
            lambda s: product(s).update(created_at="2026-09-01T09:00:00"), "offset"
        )
        self.rejects(lambda s: product(s).update(categories="books"), "must be a list")
        self.rejects(
            lambda s: s["state"]["products"].update({"07": product(s)}),
            "integer identity",
        )
        self.rejects(lambda s: s["state"].pop("orders"), "every state")
        self.rejects(lambda s: s["state"].update(customers={}), "no customers")


class LayerTwoSnapshots(unittest.TestCase):
    """Host tables and nested structures, on the `shop` base."""

    @classmethod
    def setUpClass(cls):
        cls.schema = Schema(application.load(SHOP))

    def relations(self, snap: dict) -> dict:
        name = snap["attempt"]["event"]
        event, file = self.schema.event(name)
        hosts = asked.event(Prepared(self.schema), name).hosts
        return app_snapshot.to_relations(self.schema, event, file, snap, hosts)

    def base(self, attempt: dict | None = None) -> dict:
        snap = copy.deepcopy(BASES["shop"])
        if attempt is not None:
            snap["attempt"] = attempt
        return snap

    def rejects(self, snap: dict, message: str) -> None:
        with self.assertRaisesRegex(SnapshotError, message):
            self.relations(snap)

    def test_a_host_function_needs_one_row_for_every_argument(self):
        rows = self.relations(self.base())
        self.assertEqual(sorted(rows["host?has_reviews"]), [(7, "false"), (8, "false")])
        snap = self.base()
        snap["host"]["has_reviews"] = [[7, False]]
        self.rejects(snap, r"gives no value for \[8\]")
        snap["host"]["has_reviews"] = [[7, False], [8, False], [8, True]]
        self.rejects(snap, "repeats the arguments")
        snap["host"]["has_reviews"] = [[7, False], [8, False], [9, False]]
        self.rejects(snap, "not an argument it takes")
        snap["host"]["has_reviews"] = [[7, "no"], [8, False]]
        self.rejects(snap, "must be a boolean")
        del snap["host"]["has_reviews"]
        self.rejects(snap, "required: event delete_product reads it")
        snap["host"]["clock"] = "noon"
        self.rejects(snap, "declares no such value")

    def test_an_event_that_reads_no_host_value_needs_none(self):
        attempt = {
            "actor": "staff",
            "event": "update_product",
            "args": {"id": 7, "patch": {}},
        }
        snap = self.base(attempt)
        del snap["host"]
        self.assertEqual(self.relations(snap)["set?patch"], [])

    def test_a_patch_lists_every_field_it_sets(self):
        patch = {"featured": True, "absent": ["note"]}
        attempt = {
            "actor": "staff",
            "event": "update_product",
            "args": {"id": 7, "patch": patch},
        }
        rows = self.relations(self.base(attempt))
        self.assertEqual(sorted(rows["set?patch"]), [("featured",), ("note",)])
        self.assertEqual(rows["arg?patch?featured"], [("true",)])
        self.assertEqual(rows["arg?patch?note"], [])

    def test_a_struct_argument_nests_its_struct_fields(self):
        defaults = {"tax_mode": "inclusive", "tax_pct": "3.00"}
        offer = {
            "supplier_name": "C",
            "product_name": "P",
            "supplier_closed": False,
            "defaults": defaults,
        }
        args = {"offer": offer, "input": {}, "acknowledge_duplicate": False}
        attempt = {"actor": "staff", "event": "create_product", "args": args}
        rows = self.relations(self.base(attempt))
        self.assertEqual(rows["arg?offer"], [()])
        self.assertEqual(rows["arg?offer?defaults"], [()])
        self.assertEqual(rows["arg?offer?defaults?tax_pct"], [("3",)])
        defaults["tax_pct"] = "3.005"
        self.rejects(self.base(attempt), "more than 2 decimal places")
        defaults["tax_pct"] = "3"
        defaults["rate"] = "1"
        self.rejects(self.base(attempt), "no field rate")
        del defaults["rate"]
        del offer["product_name"]
        self.rejects(self.base(attempt), "product_name is required")


class Lowering(unittest.TestCase):
    def test_every_shop_event_lowers_and_an_unknown_one_is_an_error(self):
        schema = Schema(application.load(SHOP))
        for event in [e.name for f in schema.model.files.values() for e in f.events]:
            with self.subTest(event):
                asked.event(Prepared(schema), event)
                about = asked.event(Prepared(schema), event, transition=True)
                # A mutation run takes a unit out of the check of the state after.
                kinds = {unit.kind for unit in about.units}
                self.assertLessEqual(kinds, {"mismatch", "effect", "effect_arg"})
                self.assertIn("mismatch", kinds)
        with self.assertRaisesRegex(CompileError, "no event nowhere"):
            asked.event(Prepared(schema), "nowhere")


class Execution(unittest.TestCase):
    def test_shop_scenarios(self):
        suite = scenarios.suite(SHOP, SCENARIOS)
        for result in scenarios.run(suite):
            with self.subTest(result.name):
                self.assertTrue(result.ok, result.problems)

    def test_a_line_reading_an_established_value_waits_for_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(PROBE))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "touch")
            event, file = schema.event("touch")

            def decide(items: dict) -> list[str]:
                snap = {
                    "state": {"items": items},
                    "attempt": {"actor": "staff", "event": "touch", "args": {"id": 1}},
                }
                rows = app_snapshot.to_relations(
                    schema, event, file, snap, program.hosts
                )
                return sorted(
                    code for code, _ in program.answer(rows, None)["contribution"]
                )

            self.assertEqual(decide({}), ["missing_item"])
            self.assertEqual(decide({"1": {"state": "closed"}}), ["wrong_state"])
            self.assertEqual(decide({"1": {"state": "open"}}), [])


PROBE_HEADER = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

"""
ITEMS = """\
entity Item:
    id: int identity
    amount: int = 1

state items: set[Item]

"""


class Probes(unittest.TestCase):
    """Small models for cases the shop model does not reach."""

    def decide(
        self,
        source: str,
        args: dict,
        items: dict | None = None,
        hosts: dict | None = None,
        extra: dict[str, str] | None = None,
    ) -> list:
        """Compile the event `test` of a probe model, with `extra` files beside it,
        and decide one attempt; returns the outcome codes."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (extra or {}).items():
                (Path(tmp) / name).write_text(model_file(text))
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(source))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            event, file = schema.event("test")
            snap = {
                "state": {"items": {} if items is None else items},
                "attempt": {"actor": "staff", "event": "test", "args": args},
            }
            if hosts is not None:
                snap["host"] = hosts
            rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
            tables = program.answer(rows, None)
            return sorted(code for _, code, _ in tables["outcome"])

    def test_an_omitted_optional_input_is_missing_and_an_empty_patch_is_present(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input P: partial Item[amount]

event test(p: P?) by staff:
    requires:
        exists p  else bad
"""
        )
        self.assertEqual(self.decide(source, {}), ["bad"])
        self.assertEqual(self.decide(source, {"p": {}}), ["none"])

    def test_a_whole_decimal_default_fits_an_int_field(self):
        source = (
            PROBE_HEADER
            + """\
entity Item:
    id: int identity
    amount: int = 1.0
    price: decimal(5, 2) = 0.50

state items: set[Item]

input I: Item[amount, price]

event test(i: I) by staff:
    requires:
        exists i.amount and i.amount == 1 and exists i.price and i.price == 0.5  else bad
"""
        )
        self.assertEqual(self.decide(source, {"i": {}}), ["none"])
        self.assertEqual(self.decide(source, {"i": {"amount": 2}}), ["bad"])

    def test_a_patch_does_not_set_a_required_field_to_absent(self):
        source = (
            PROBE_HEADER
            + """\
entity Item:
    id: int identity
    name: text
    note: text?

state items: set[Item]

input P: partial Item[name, note]

event test(p: P) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {"p": {"absent": ["note"]}}), ["none"])
        self.assertEqual(self.decide(source, {"p": {}}), ["none"])
        with self.assertRaisesRegex(
            SnapshotError,
            r"attempt\.args\.p\.name cannot be absent: it is not optional and has "
            "no default",
        ):
            self.decide(source, {"p": {"absent": ["name"]}})

    def test_an_input_that_projects_a_patch_is_a_patch(self):
        source = (
            PROBE_HEADER
            + """\
entity Item:
    id: int identity
    n: int
    note: text?

state items: set[Item]

input P: partial Item[n, note]
input Q: P

event test(id: int, q: Q) by staff:
    let:
        item = before.items[id]
        t = item with (q)
    requires:
        exists item  else denied
        t.n == 4  else bad
"""
        )
        items = {"1": {"n": 4}}
        # The input omits a field, which keeps its value, as under the patch itself.
        self.assertEqual(self.decide(source, {"id": 1, "q": {}}, items), ["none"])
        self.assertEqual(self.decide(source, {"id": 1, "q": {"n": 5}}, items), ["bad"])
        cleared = {"id": 1, "q": {"absent": ["note"]}}
        self.assertEqual(self.decide(source, cleared, items), ["none"])
        with self.assertRaisesRegex(SnapshotError, r"q\.n cannot be absent"):
            self.decide(source, {"id": 1, "q": {"absent": ["n"]}}, items)

    def test_a_patch_field_set_to_absent_takes_its_default(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input P: partial Item[amount]
    where amount:
        value > 5  else bad

event test(p: P) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {"p": {"absent": ["amount"]}}), ["bad"])
        self.assertEqual(self.decide(source, {"p": {}}), ["none"])
        self.assertEqual(self.decide(source, {"p": {"amount": 6}}), ["none"])

    def test_an_input_that_projects_a_field_out_drops_its_refinements(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input Base: Item[amount]
    where amount:
        value > 5  else bad
input Child: Base[-amount]

event test(p: Child) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {"p": {}}), ["none"])

    def test_relation_names_of_parameters_and_fields_do_not_collide(self):
        # With `__` as the separator, a__amount and a.amount shared one relation.
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input P: Item[amount]

event test(a: P, a__amount: P, a__b: int) by staff:
    requires:
        a.amount? == 1  else bad
"""
        )
        args = {"a": {"amount": 1}, "a__amount": {"amount": 2}, "a__b": 3}
        self.assertEqual(self.decide(source, args), ["none"])
        args["a"] = {"amount": 2}
        self.assertEqual(self.decide(source, args), ["bad"])

    def test_a_line_that_reads_a_missing_product_contributes_nothing(self):
        # The product is missing, so the count of its orders and the host read
        # wait for it; only the line that establishes it reports.
        schema = Schema(application.load(SHOP))
        program = asked.event(Prepared(schema), "delete_product")
        event, file = schema.event("delete_product")
        snap = copy.deepcopy(BASES["shop"])
        snap["attempt"]["args"]["id"] = 9
        rows = app_snapshot.to_relations(schema, event, file, snap, program.hosts)
        tables = program.answer(rows, None)
        self.assertEqual(
            sorted(c for c, _ in tables["contribution"]), ["product_missing"]
        )

    def test_a_count_over_a_filter_with_negation_and_a_host_value(self):
        source = (
            PROBE_HEADER
            + """\
entity Item:
    id: int identity
    open: bool

state items: set[Item]

describe Host:
    host locked(i: Item): bool

let blocked(i: Item) = locked(i)
let stuck = {i in items where not i.open and not blocked(i)}

event test(id: int) by staff:
    requires:
        count(stuck) == 0  else bad
"""
        )
        items = {"1": {"open": True}, "2": {"open": False}}

        def decide(locked: list) -> list:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "probe.vard"
                path.write_text(model_file(source))
                schema = Schema(application.load(str(path)))
                program = asked.event(Prepared(schema), "test")
                event, file = schema.event("test")
                snap = {
                    "state": {"items": items},
                    "host": {"locked": locked},
                    "attempt": {"actor": "staff", "event": "test", "args": {"id": 1}},
                }
                rows = app_snapshot.to_relations(
                    schema, event, file, snap, program.hosts
                )
                tables = program.answer(rows, None)
                return sorted(code for _, code, _ in tables["outcome"])

        # Item 2 is not open; it is stuck unless the host has locked it.
        self.assertEqual(decide([[1, False], [2, True]]), ["none"])
        self.assertEqual(decide([[1, False], [2, False]]), ["bad"])
        self.assertEqual(decide([[1, True], [2, False]]), ["bad"])

    def test_a_binding_named_like_a_state_is_counted_as_bound(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test() by staff:
    let items = {i in before.items where i.amount == 99}
    requires:
        count(items) == 0  else bad
"""
        )
        self.assertEqual(self.decide(source, {}, {"1": {"amount": 1}}), ["none"])

    def test_a_definition_does_not_see_the_events_names(self):
        # In the definition, `items` is the state, not the event's parameter.
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
let large = {i in items where i.amount > 5}

event test(items: int) by staff:
    requires:
        count(large) == 0  else bad
"""
        )
        self.assertEqual(
            self.decide(source, {"items": 0}, {"1": {"amount": 9}}), ["bad"]
        )
        self.assertEqual(
            self.decide(source, {"items": 0}, {"1": {"amount": 1}}), ["none"]
        )

    def test_a_definition_takes_arguments_by_name_in_any_order(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
let between(low: int, high: int, n: int) = low <= n and n <= high

let scaled(n: int, by: int) = n * by

let inside(n: int) = between(n: n, high: 5, low: 1)

event test(n: int) by staff:
    requires:
        between(1, n: n, high: 5)  else bad
        inside(n: scaled(by: 3, n: n)) or n > 4  else worse
"""
        ).replace("    bad     blocked\n", "    bad     blocked\n    worse   blocked\n")
        # 1 is between 1 and 5, and so is 3 times 1.
        self.assertEqual(self.decide(source, {"n": 1}), ["none"])
        # 3 times 2 is not.
        self.assertEqual(self.decide(source, {"n": 2}), ["worse"])
        self.assertEqual(self.decide(source, {"n": 5}), ["none"])
        self.assertEqual(self.decide(source, {"n": 7}), ["bad"])
        # An argument by position stands before those by name (§2.6).
        for call, name in (
            ("between(n: n, 1, high: 5)", "between"),
            ("inside(n: scaled(by: 3, n))", "scaled"),
        ):
            with self.subTest(call):
                changed = source.replace("between(1, n: n, high: 5)", call).replace(
                    "inside(n: scaled(by: 3, n: n))", call
                )
                with self.assertRaisesRegex(
                    CompileError,
                    f"an argument of {name} by position stands after one by name",
                ):
                    self.decide(changed, {"n": 1})

    def test_a_count_of_a_definitions_parameter_inside_a_filter(self):
        # count(xs) inside the filter runs per item of the outer count.
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
let empty(xs: set[Item]) = count({i in xs where count(xs) > 1}) == 0

event test() by staff:
    requires:
        empty(before.items)  else bad
"""
        )
        two = {"1": {"amount": 1}, "2": {"amount": 2}}
        self.assertEqual(self.decide(source, {}, two), ["bad"])
        self.assertEqual(self.decide(source, {}, {"1": {"amount": 1}}), ["none"])

    def test_an_error_value_that_a_requirement_needs_is_an_evaluation_error(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        x / y > 1  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": 5, "y": 0}), ["evaluation"])
        self.assertEqual(self.decide(source, {"x": 5, "y": 2}), ["none"])
        self.assertEqual(self.decide(source, {"x": 1, "y": 2}), ["bad"])

    def test_an_error_beats_a_refusal(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        x > 100  else bad
        x / y > 1  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": 5, "y": 0}), ["evaluation"])

    def test_an_untaken_branch_and_an_unused_fallback_do_not_err(self):
        branch = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        (if y == 0 then 0 else x / y) > 1  else bad
"""
        )
        self.assertEqual(self.decide(branch, {"x": 5, "y": 0}), ["bad"])
        self.assertEqual(self.decide(branch, {"x": 5, "y": 2}), ["none"])
        fallback = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int, given: int?) by staff:
    requires:
        (given ?? x / y) > 1  else bad
"""
        )
        self.assertEqual(self.decide(fallback, {"x": 5, "y": 0, "given": 5}), ["none"])
        self.assertEqual(self.decide(fallback, {"x": 5, "y": 0}), ["evaluation"])

    def test_a_when_that_does_not_apply_does_not_err(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        when y != 0:
            x / y > 1  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": 5, "y": 0}), ["none"])
        self.assertEqual(self.decide(source, {"x": 1, "y": 2}), ["bad"])

    def test_and_and_or_do_not_short_circuit(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        x > 0 or x / y > 1  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": 1, "y": 0}), ["evaluation"])
        self.assertEqual(self.decide(source, {"x": 1, "y": 2}), ["none"])

    def test_a_false_operand_of_and_does_not_hide_an_error(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(x: int, y: int) by staff:
    requires:
        false and x / y > 0  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": 1, "y": 0}), ["evaluation"])
        self.assertEqual(self.decide(source, {"x": 1, "y": 1}), ["bad"])

    def test_a_decimal_literal_lowers_exactly(self):
        source = (
            PROBE_HEADER
            + """\
type Price: decimal(5, 2)

entity Item:
    id: int identity
    amount: int = 1

state items: set[Item]

event test(p: Price) by staff:
    requires:
        p * 3 >= 0.3 and p + 0.1 != 0.3 and -0.05 < p  else bad
"""
        )
        # 0.1 * 3 is exactly 0.3, and 0.2 + 0.1 is exactly 0.3.
        self.assertEqual(self.decide(source, {"p": "0.1"}), ["none"])
        self.assertEqual(self.decide(source, {"p": "0.2"}), ["bad"])
        self.assertEqual(self.decide(source, {"p": "0.09"}), ["bad"])
        self.assertEqual(self.decide(source, {"p": "-0.06"}), ["bad"])

    def test_max_lowers_exactly(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
type Price: decimal(5, 2)

event test(p: Price) by staff:
    requires:
        max(p, 0.5) == 0.5  else bad
"""
        )
        self.assertEqual(self.decide(source, {"p": "0.2"}), ["none"])
        self.assertEqual(self.decide(source, {"p": "0.5"}), ["none"])
        self.assertEqual(self.decide(source, {"p": "0.7"}), ["bad"])

    def test_a_parameter_refinement_refuses_with_its_code(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(n: int where value > 0 else bad, m: int? where value < 5 else bad) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(self.decide(source, {"n": 1}), ["none"])
        self.assertEqual(self.decide(source, {"n": 0}), ["bad"])
        self.assertEqual(self.decide(source, {"n": 1, "m": 7}), ["bad"])
        self.assertEqual(self.decide(source, {"n": 1, "m": 2}), ["none"])

    def test_a_parameter_refinement_applies_only_to_a_given_argument(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
let zero = 0

event test(n: int? where value >= 0 and 1 / zero > 0 else bad) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(self.decide(source, {}), ["none"])
        self.assertEqual(self.decide(source, {"n": 1}), ["evaluation"])

    def test_a_parameter_refinement_keeps_the_names_a_filter_binds(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(i: int where count({i in before.items where i.amount > value}) == 0 else bad) by staff:
    requires:
        true  else denied
"""
        )
        items = {"1": {"amount": 1}, "2": {"amount": 2}}
        self.assertEqual(self.decide(source, {"i": 1}, items=items), ["bad"])
        self.assertEqual(self.decide(source, {"i": 2}, items=items), ["none"])

    RANGE = """\
struct Range:
    low: int
    high: int?
    requires:
        missing high or low <= high  else bad

"""

    def test_a_struct_argument_that_breaks_a_rule_is_refused(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + self.RANGE
            + """\
event test(r: Range, s: Range?) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(self.decide(source, {"r": {"low": 1, "high": 2}}), ["none"])
        self.assertEqual(self.decide(source, {"r": {"low": 3, "high": 2}}), ["bad"])
        self.assertEqual(self.decide(source, {"r": {"low": 3}}), ["none"])
        both = {"r": {"low": 1}, "s": {"low": 5, "high": 1}}
        self.assertEqual(self.decide(source, both), ["bad"])
        nested = (
            PROBE_HEADER
            + ITEMS
            + self.RANGE
            + """\
struct Outer:
    r: Range

event test(o: Outer) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(
            self.decide(nested, {"o": {"r": {"low": 1, "high": 2}}}), ["none"]
        )
        self.assertEqual(
            self.decide(nested, {"o": {"r": {"low": 3, "high": 2}}}), ["bad"]
        )
        self.assertEqual(self.decide(nested, {"o": {"r": {"low": 3}}}), ["none"])
        deeper = nested.replace(
            "struct Outer:\n    r: Range\n",
            "struct Mid:\n    r: Range?\nstruct Outer:\n    m: Mid\n",
        ).replace("o: Outer", "o: Outer, i: Mid?")
        self.assertEqual(
            self.decide(deeper, {"o": {"m": {"r": {"low": 3, "high": 2}}}}), ["bad"]
        )
        self.assertEqual(self.decide(deeper, {"o": {"m": {}}}), ["none"])
        self.assertEqual(
            self.decide(deeper, {"o": {"m": {}}, "i": {"r": {"low": 3, "high": 2}}}),
            ["bad"],
        )

    def test_a_struct_rule_resolves_its_names_in_the_struct_s_file(self):
        types = """\
codes:
    bad  blocked

let limit = 10

struct Range:
    high: int
    requires:
        high <= limit  else bad
"""
        source = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

from "types.vard" import Range

entity Item:
    id: int identity

state items: set[Item]

let limit = 100

event test(r: Range) by staff:
    requires:
        true  else denied
"""
        extra = {"types.vard": types}
        self.assertEqual(self.decide(source, {"r": {"high": 50}}, extra=extra), ["bad"])
        self.assertEqual(self.decide(source, {"r": {"high": 5}}, extra=extra), ["none"])

    def test_a_struct_rule_keeps_the_names_a_filter_binds(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
struct Picked:
    i: Item
    requires:
        count({i in items where i.amount > 1}) == 0  else bad

struct Plain:
    i: int
    requires:
        count({i in items where i.amount > 0}) >= 0  else bad

event test(p: Picked, q: Plain?) by staff:
    requires:
        true  else denied
"""
        )
        items = {"1": {"amount": 1}, "2": {"amount": 2}}
        self.assertEqual(self.decide(source, {"p": {"i": 1}}, items=items), ["bad"])
        self.assertEqual(self.decide(source, {"p": {"i": 2}}, items=items), ["bad"])
        small = {"1": {"amount": 1}}
        self.assertEqual(self.decide(source, {"p": {"i": 1}}, items=small), ["none"])

    def test_a_struct_rule_reads_as_present_what_another_establishes(self):
        source = (
            PROBE_HEADER.replace(
                "bad     blocked", "bad     blocked\n    gone    blocked"
            )
            + ITEMS
            + """\
struct S:
    n: int?
    requires:
        exists n  else gone
        n > 0  else bad

event test(s: S) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(self.decide(source, {"s": {}}), ["gone"])
        self.assertEqual(self.decide(source, {"s": {"n": 0}}), ["bad"])
        self.assertEqual(self.decide(source, {"s": {"n": 1}}), ["none"])

    def test_a_variable_a_filter_binds_reads_no_value_of_its_name(self):
        header = (
            PROBE_HEADER.replace(
                "bad     blocked", "bad     blocked\n    gone    blocked"
            )
            + ITEMS
        )
        items = {"1": {"amount": 1}}

        # An event writes the state before.items, and a struct's rule, outside every
        # event, names it alone.
        def line(var: str, read: str, state: str) -> str:
            return f"count({{{var} in {state} where {read}}}) == 0  else bad"

        # Each second line breaks whether or not `i` is given, and `bad` has the
        # higher precedence.
        for var, read in (
            ("i", "i.amount > 0"),
            ("j", "j.amount > 0"),
            ("i", "before.items[i.id].amount? > 0"),
            ("j", "before.items[j.id].amount? > 0"),
        ):
            event = f"""\
event test(i: int?) by staff:
    requires:
        exists i  else gone
        {line(var, read, "before.items")}
"""
            with self.subTest(event=read):
                self.assertEqual(self.decide(header + event, {}, items=items), ["bad"])
        for var, read in (("i", "i.amount > 0"), ("j", "j.amount > 0")):
            struct = f"""\
struct S:
    i: int?
    requires:
        exists i  else gone
        {line(var, read, "items")}

event test(s: S) by staff:
    requires:
        true  else denied
"""
            with self.subTest(struct=read):
                self.assertEqual(
                    self.decide(header + struct, {"s": {}}, items=items), ["bad"]
                )

    def test_the_rules_of_an_omitted_struct_compute_nothing(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
let zero = 0

struct R:
    n: int
    requires:
        n >= 0 and 1 / zero > 0  else bad

event test(r: R?) by staff:
    requires:
        true  else denied
"""
        )
        self.assertEqual(self.decide(source, {}), ["none"])
        self.assertEqual(self.decide(source, {"r": {"n": 1}}), ["evaluation"])

    def test_an_enum_conversion_keeps_the_value(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
enum Outcome:
    done
    failed

enum Status:
    proposed
    done
    failed

event test(o: Outcome) by staff:
    requires:
        Status(o) == "done"  else bad
"""
        )
        self.assertEqual(self.decide(source, {"o": "done"}), ["none"])
        self.assertEqual(self.decide(source, {"o": "failed"}), ["bad"])

    def test_a_set_of_a_collection_counts_its_items(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test() by staff:
    requires:
        count(set({i in before.items where i.amount > 1})) == 2  else bad
"""
        )
        two = {"1": {"amount": 2}, "2": {"amount": 3}, "3": {"amount": 1}}
        self.assertEqual(self.decide(source, {}, items=two), ["none"])
        self.assertEqual(self.decide(source, {}, items={"1": {"amount": 2}}), ["bad"])

    def test_a_text_alias_bounds_an_argument(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
type Name: text(3)

event test(n: Name) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {"n": "abc"}), ["none"])
        with self.assertRaisesRegex(SnapshotError, "longer than 3 characters"):
            self.decide(source, {"n": "abcd"})

    KEYED = """\
type Key: text(3)

entity Item:
    id: Key identity

state items: set[Item]

"""

    def test_a_text_alias_bounds_a_stored_identity_and_a_reference(self):
        source = (
            PROBE_HEADER
            + self.KEYED
            + """\
struct Ref:
    x: Item

event test(r: Ref?) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {}, items={"abc": {}}), ["none"])
        with self.assertRaisesRegex(SnapshotError, "abcd is longer than 3 characters"):
            self.decide(source, {}, items={"abcd": {}})
        given = {"r": {"x": "abc"}}
        self.assertEqual(self.decide(source, given, items={"abc": {}}), ["none"])
        with self.assertRaisesRegex(SnapshotError, "x is longer than 3 characters"):
            self.decide(source, {"r": {"x": "abcd"}}, items={"abc": {}})

    def test_a_text_alias_bounds_the_items_of_a_list_alias(self):
        source = (
            PROBE_HEADER
            + """\
type Name: text(3)
type Names: list[Name]

entity Item:
    id: int identity
    names: Names

state items: set[Item]

event test(xs: Names) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(self.decide(source, {"xs": ["abc"]}), ["none"])
        with self.assertRaisesRegex(SnapshotError, r"xs\[0\] is longer than 3"):
            self.decide(source, {"xs": ["abcd"]})
        good, long = {"1": {"names": ["abc"]}}, {"1": {"names": ["abcd"]}}
        self.assertEqual(self.decide(source, {"xs": []}, items=good), ["none"])
        with self.assertRaisesRegex(SnapshotError, r"names\[0\] is longer than 3"):
            self.decide(source, {"xs": []}, items=long)

    def test_a_value_given_to_a_decimal_parameter_must_fit_its_digits(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
type Small: decimal(1, 0)

let positive(x: Small) = x > 0

event test(n: int) by staff:
    requires:
        positive(n * 10)  else bad
"""
        )
        # 10 has two integer digits; Small has one.
        self.assertEqual(self.decide(source, {"n": 1}), ["evaluation"])
        self.assertEqual(self.decide(source, {"n": 0}), ["bad"])

    def test_a_literal_given_through_a_name_must_fit_the_parameter_too(self):
        # The checker sees only `n`, not the literal it names.
        through_binding = (
            PROBE_HEADER
            + ITEMS
            + """\
type Small: decimal(1, 0)

let positive(x: Small) = x > 0

event test() by staff:
    let n = {n}
    requires:
        positive(n)  else bad
"""
        )
        self.assertEqual(
            self.decide(through_binding.replace("{n}", "10"), {}), ["evaluation"]
        )
        self.assertEqual(self.decide(through_binding.replace("{n}", "9"), {}), ["none"])
        forwarded = (
            PROBE_HEADER
            + ITEMS
            + """\
type Small: decimal(1, 0)

let positive(x: Small) = x > 0
let forwarded(n: int) = positive(n)

event test() by staff:
    requires:
        forwarded(10)  else bad
"""
        )
        self.assertEqual(self.decide(forwarded, {}), ["evaluation"])

    def test_a_patched_record_compares_with_a_record_by_its_fields(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input P: partial Item[amount]

event test(id: int, p: P) by staff:
    let d = before.items[id]
    requires:
        exists d  else bad
        (d with (p)) == d  else bad
"""
        )
        items = {"1": {"amount": 5}}
        for patch, codes in (
            ({}, ["none"]),
            ({"amount": 5}, ["none"]),
            ({"amount": 6}, ["bad"]),
        ):
            with self.subTest(patch):
                args = {"id": 1, "p": patch}
                self.assertEqual(self.decide(source, args, items), codes)

    def test_constructs_that_would_give_an_invalid_program_are_compile_errors(self):
        cases = {
            "a number that may have decimal places as the key of an int": """\
event test(id: int) by staff:
    requires:
        exists before.items[id / 2]  else bad
""",
        }
        for message, body in cases.items():
            with self.subTest(message), self.assertRaisesRegex(CompileError, message):
                self.decide(PROBE_HEADER + ITEMS + body, {"id": 1, "p": {}})

    def test_a_refinement_of_an_arguments_reference_reads_the_state_before(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
struct Ref:
    item: Item where value in items  else bad

event test(r: Ref) by staff:
    requires:
        true  else bad
"""
        )
        items = {"1": {"amount": 1}}
        self.assertEqual(self.decide(source, {"r": {"item": 1}}, items), ["none"])
        self.assertEqual(self.decide(source, {"r": {"item": 9}}, items), ["bad"])

    def test_an_optional_structure_compares_with_a_required_one_of_its_type(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
struct Terms:
    a: int?

event test(x: Terms?, y: Terms) by staff:
    requires:
        exists x and x == y  else bad
"""
        )
        self.assertEqual(self.decide(source, {"x": {"a": 1}, "y": {"a": 1}}), ["none"])
        self.assertEqual(self.decide(source, {"x": {"a": 2}, "y": {"a": 1}}), ["bad"])
        self.assertEqual(self.decide(source, {"y": {"a": 1}}), ["bad"])

    def test_a_record_with_a_patch_reads_the_patch_where_it_sets_a_field(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
input P: partial Item[amount]

event test(id: int, p: P) by staff:
    let:
        item = before.items[id]
        t = item with (p)
    requires:
        exists item  else denied
        t.amount == 1  else bad
"""
        )
        items = {"1": {"amount": 7}}
        # The patch sets the field, keeps it, or sets it to absent, which is its default.
        self.assertEqual(
            self.decide(source, {"id": 1, "p": {"amount": 1}}, items), ["none"]
        )
        self.assertEqual(self.decide(source, {"id": 1, "p": {}}, items), ["bad"])
        self.assertEqual(
            self.decide(source, {"id": 1, "p": {"absent": ["amount"]}}, items), ["none"]
        )
        # Without the record there is no patched record, and only `exists item` reports.
        self.assertEqual(
            self.decide(source, {"id": 2, "p": {"amount": 1}}, items), ["denied"]
        )

    def test_counting_a_parameter_that_is_no_list_is_a_compile_error(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
event test(items: int) by staff:
    requires:
        count(items) == 0  else bad
"""
        )
        with self.assertRaisesRegex(
            CompileError, "counting the parameter items|the model does not check"
        ):
            self.decide(source, {"items": 1})

    def test_a_host_value_that_a_refinement_reads_is_declared(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
describe Host:
    host minimum: int

input P: Item[amount]
    where amount:
        value >= minimum  else bad

event test(p: P) by staff:
    requires:
        true  else bad
"""
        )
        self.assertEqual(
            self.decide(source, {"p": {"amount": 1}}, hosts={"minimum": 2}), ["bad"]
        )
        self.assertEqual(
            self.decide(source, {"p": {"amount": 3}}, hosts={"minimum": 2}), ["none"]
        )

    def test_named_host_arguments_bind_to_their_parameters(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
describe Host:
    host allowed(flag: bool): bool

event test() by staff:
    requires:
        allowed(flag: true)  else bad
"""
        )
        table = {"allowed": [[True, True], [False, False]]}
        self.assertEqual(self.decide(source, {}, hosts=table), ["none"])
        table = {"allowed": [[True, False], [False, True]]}
        self.assertEqual(self.decide(source, {}, hosts=table), ["bad"])

    def test_a_host_value_read_in_an_imported_definition(self):
        helper = """\
describe Host:
    host allowed: bool

let permitted = allowed
"""
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
from "helper.vard" import permitted

event test() by staff:
    requires:
        permitted  else bad
"""
        )
        extra = {"helper.vard": helper}
        self.assertEqual(
            self.decide(source, {}, hosts={"allowed": False}, extra=extra), ["bad"]
        )
        self.assertEqual(
            self.decide(source, {}, hosts={"allowed": True}, extra=extra), ["none"]
        )

    def test_a_parameter_hides_a_host_value_of_the_same_name(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
describe Host:
    host enabled: bool

event test(enabled: bool) by staff:
    requires:
        enabled  else bad
"""
        )
        self.assertEqual(self.decide(source, {"enabled": True}), ["none"])
        self.assertEqual(self.decide(source, {"enabled": False}), ["bad"])

    def test_a_recursive_struct_argument_is_a_compile_error(self):
        source = (
            PROBE_HEADER
            + ITEMS
            + """\
struct Node:
    child: Node?

event test(p: Node) by staff:
    requires:
        exists p.child  else bad
"""
        )
        with self.assertRaisesRegex(CompileError, "recursive structure Node"):
            self.decide(source, {"p": {}})

    def test_two_spellings_of_one_identity_are_rejected(self):
        source = (
            PROBE_HEADER
            + """\
entity Item:
    id: decimal(3, 1) identity
    status: text

state items: set[Item]

event test(id: decimal(3, 1)) by staff:
    let item = before.items[id]
    requires:
        exists item  else bad
"""
        )
        items = {"1": {"status": "closed"}, "1.0": {"status": "open"}}
        with self.assertRaisesRegex(SnapshotError, "identity of state.items.1 again"):
            self.decide(source, {"id": "1"}, items)


TRANSITIONS: str = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

entity Item:
    id: int identity
    amount: int = 1
    note: text?
    price: decimal(5, 2)?
    tags: list[text] = []

entity Log:
    id: int identity
    entry: text

state items: set[Item]
state logs: set[Log]

input P: partial Item[amount, note, tags]
input New: Item[amount, note]

event test(id: int, p: P) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (p)

event make(input: New) by staff:
    returns:
        new_id: int
    ensures:
        after.items == before.items + {Item(input, id: new_id)}

event drop(id: int) by staff:
    ensures:
        after.items == {x in before.items where x.id != id}

event price(id: int, d: decimal(5, 2)) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (price: round(1 / d, 2))
"""


RECORDS = {
    "1": {"amount": 5, "note": "a", "tags": ["x"]},
    "2": {"amount": 2, "tags": []},
}
LOG_RECORDS = {"9": {"entry": "kept"}}


class Transitions(unittest.TestCase):
    """The check of the state after an event, on a small model with two states."""

    def check(
        self,
        event: str,
        args: dict,
        after: dict | None = None,
        response: dict | None = None,
        source: str = TRANSITIONS,
    ) -> tuple[list[str], list[tuple[str, int]]]:
        """Decide an attempt and check the state after it; return the outcome codes
        and the verdict rows, each with the line of its site."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(source))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), event, transition=True)
            decl, file = schema.event(event)
            state = {
                "items": copy.deepcopy(RECORDS),
                "logs": copy.deepcopy(LOG_RECORDS),
            }
            snap = {
                "state": state,
                "after": copy.deepcopy(state) if after is None else after,
                "attempt": {"actor": "staff", "event": event, "args": args},
            }
            if response is not None:
                snap["response"] = response
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            verdict = sorted(
                (v, int(site.rsplit(":", 1)[1]) if ":" in site else 0)
                for v, site in tables["transition"]
            )
            return sorted(code for _, code, _ in tables["outcome"]), verdict

    def after(self, items: dict | None = None, logs: dict | None = None) -> dict:
        return {
            "items": copy.deepcopy(RECORDS if items is None else items),
            "logs": copy.deepcopy(LOG_RECORDS if logs is None else logs),
        }

    def line(self, text: str) -> int:
        return TRANSITIONS.splitlines().index(text) + 1

    def test_a_record_postcondition_checks_every_field_both_ways(self):
        post = self.line("        after.items[id] == before.items[id] with (p)")
        set_note = {"id": 1, "p": {"note": "b"}}
        changed = {**RECORDS, "1": {**RECORDS["1"], "note": "b"}}
        self.assertEqual(
            self.check("test", set_note, self.after(changed)),
            (["none"], [("conforms", 0)]),
        )
        # A wrong value, a value that should be absent, and one that should be there.
        wrong = {**RECORDS, "1": {**RECORDS["1"], "note": "c"}}
        cleared = {**RECORDS, "1": {"amount": 5, "tags": ["x"]}}
        for after in (wrong, cleared, RECORDS):
            self.assertEqual(
                self.check("test", set_note, self.after(after))[1], [("mismatch", post)]
            )
        clear = {"id": 1, "p": {"absent": ["note"]}}
        self.assertEqual(
            self.check("test", clear, self.after(cleared))[1], [("conforms", 0)]
        )
        self.assertEqual(
            self.check("test", clear, self.after())[1], [("mismatch", post)]
        )
        # A record the postcondition constrains must stay.
        gone = {"2": RECORDS["2"]}
        self.assertEqual(
            self.check("test", {"id": 1, "p": {}}, self.after(gone))[1],
            [("mismatch", post)],
        )

    def test_a_patched_list_compares_its_items_and_their_order(self):
        post = self.line("        after.items[id] == before.items[id] with (p)")
        args = {"id": 1, "p": {"tags": ["y", "x"]}}
        new = {**RECORDS, "1": {**RECORDS["1"], "tags": ["y", "x"]}}
        swapped = {**RECORDS, "1": {**RECORDS["1"], "tags": ["x", "y"]}}
        self.assertEqual(
            self.check("test", args, self.after(new))[1], [("conforms", 0)]
        )
        self.assertEqual(
            self.check("test", args, self.after(swapped))[1], [("mismatch", post)]
        )

    def test_the_frame_keeps_every_record_no_postcondition_constrains(self):
        items_line = self.line("state items: set[Item]")
        logs_line = self.line("state logs: set[Log]")
        args = {"id": 1, "p": {}}
        other = {**RECORDS, "2": {"amount": 3, "tags": []}}
        added = {**RECORDS, "3": {"amount": 1, "tags": []}}
        self.assertEqual(
            self.check("test", args, self.after(other))[1], [("mismatch", items_line)]
        )
        self.assertEqual(
            self.check("test", args, self.after(added))[1], [("mismatch", items_line)]
        )
        self.assertEqual(
            self.check("test", args, self.after(logs={}))[1], [("mismatch", logs_line)]
        )
        self.assertEqual(
            self.check("test", args, self.after(logs={"9": {"entry": "new"}}))[1],
            [("mismatch", logs_line)],
        )

    def test_a_refused_attempt_must_leave_every_state_unchanged(self):
        items_line = self.line("state items: set[Item]")
        refused = {"id": 7, "p": {"note": "b"}}
        self.assertEqual(self.check("test", refused), (["bad"], [("conforms", 0)]))
        changed = {**RECORDS, "1": {**RECORDS["1"], "note": "b"}}
        self.assertEqual(
            self.check("test", refused, self.after(changed))[1],
            [("mismatch", items_line)],
        )
        # A state that a postcondition constrains whole keeps its frame too.
        self.assertEqual(
            self.check(
                "drop",
                {"id": 1},
                self.after(),
                source=TRANSITIONS.replace(
                    "event drop(id: int) by staff:\n",
                    "event drop(id: int) by staff:\n    requires:\n        false  else bad\n",
                ),
            )[1],
            [("conforms", 0)],
        )

    def test_a_new_record_takes_its_constructor_values_and_defaults(self):
        post = self.line(
            "        after.items == before.items + {Item(input, id: new_id)}"
        )
        made = {**RECORDS, "3": {"amount": 1, "tags": []}}
        args = {"input": {}}
        self.assertEqual(
            self.check("make", args, self.after(made), {"new_id": 3})[1],
            [("conforms", 0)],
        )
        noted = {**RECORDS, "3": {"amount": 4, "note": "n", "tags": []}}
        self.assertEqual(
            self.check(
                "make",
                {"input": {"amount": 4, "note": "n"}},
                self.after(noted),
                {"new_id": 3},
            )[1],
            [("conforms", 0)],
        )
        # A record at another identity, a missing one, and a changed old one.
        elsewhere = {**RECORDS, "4": {"amount": 1, "tags": []}}
        changed = {**made, "2": {"amount": 9, "tags": []}}
        for after in (elsewhere, RECORDS, changed):
            self.assertEqual(
                self.check("make", args, self.after(after), {"new_id": 3})[1],
                [("mismatch", post)],
            )

    def test_adding_a_taken_identity_is_an_error_and_lacking_one_a_mismatch(self):
        post = self.line(
            "        after.items == before.items + {Item(input, id: new_id)}"
        )
        field = self.line("        new_id: int")
        self.assertEqual(
            self.check("make", {"input": {}}, self.after(), {"new_id": 2})[1],
            [("error", post)],
        )
        self.assertEqual(
            self.check("make", {"input": {}}, self.after())[1], [("mismatch", field)]
        )

    def test_a_filtered_set_removes_exactly_the_records_it_leaves_out(self):
        post = self.line("        after.items == {x in before.items where x.id != id}")
        kept = {"2": RECORDS["2"]}
        self.assertEqual(
            self.check("drop", {"id": 1}, self.after(kept))[1], [("conforms", 0)]
        )
        for after in (RECORDS, {}, {"2": {"amount": 8, "tags": []}}):
            self.assertEqual(
                self.check("drop", {"id": 1}, self.after(after))[1],
                [("mismatch", post)],
            )

    def test_an_error_value_in_a_postcondition_is_an_evaluation_error(self):
        post = self.line(
            "        after.items[id] == before.items[id] with (price: round(1 / d, 2))"
        )
        priced = {**RECORDS, "1": {**RECORDS["1"], "price": "0.25"}}
        self.assertEqual(
            self.check("price", {"id": 1, "d": "4"}, self.after(priced))[1],
            [("conforms", 0)],
        )
        self.assertEqual(
            self.check("price", {"id": 1, "d": "0"}, self.after())[1],
            [("error", post)],
        )

    def test_a_constructor_without_a_required_field_is_a_compile_error(self):
        source = TRANSITIONS.replace(
            "{Item(input, id: new_id)}",
            "{Item(input, id: new_id)}\n        after.logs == before.logs + {Log(id: new_id)}",
        )
        with self.assertRaisesRegex(
            CompileError, "gives the required field entry no value"
        ):
            self.check("make", {"input": {}}, response={"new_id": 3}, source=source)


ONE_STATE = (
    PROBE_HEADER
    + """\
entity Item:
    id: int identity
    n: int = 1
    price: decimal(5, 2)

state items: set[Item]

"""
)


# A record and a struct with a list and a set that may have no item, and an event
# whose line asks about them.
EMPTY_COLLECTIONS = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked
    payload(xs: list[text])  blocked

action emit(xs: list[text])

struct Parts:
    n: int
    tags: list[text] = []
    kinds: set[text] = {}

entity Item:
    id: int identity
    n: int = 1
    tags: list[text] = []

state items: set[Item]

"""
EMPTY_ASKED = """\
event test(id: int, flag: bool) by staff:
    let built = Item(id: id)
    let cleared = Item(id: id, tags: absent)
    let made = Parts(n: 0)
    let emptied = Parts(n: 0, kinds: {})
    let either = if flag then Item(id: id) else Item(id: id, n: 2)
    let maybe = if flag then Item(id: id) else absent
    let maybe_made = if flag then Parts(n: 0) else absent
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: if ASKED then 1 else 2)
"""


class TransitionValues(unittest.TestCase):
    """Values in postconditions: branches, defaults, and decimals."""

    def verdict(
        self, body: str, args: dict, before: dict, after: dict, state: str = ONE_STATE
    ) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(state + body))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test", transition=True)
            decl, file = schema.event("test")
            snap = {
                "state": {"items": before},
                "after": {"items": after},
                "attempt": {"actor": "staff", "event": "test", "args": args},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            return sorted(v for v, _ in tables["transition"])

    def test_a_record_branch_that_is_not_taken_computes_nothing(self):
        body = """\
event test(id: int, flag: bool) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == (if flag then before.items[id] with (price: round(1 / 1, 2))
            else before.items[id] with (price: round(1 / 0, 2)))
"""
        before = {"1": {"n": 1, "price": "5"}}
        after = {"1": {"n": 1, "price": "1"}}
        args = {"id": 1, "flag": True}
        self.assertEqual(self.verdict(body, args, before, after), ["conforms"])
        args = {"id": 1, "flag": False}
        self.assertEqual(self.verdict(body, args, before, after), ["error"])

    def test_a_record_stands_under_an_identity_that_its_line_computes(self):
        # The lowering wrote such a key as a text where the relation holds a number,
        # and Soufflé refused the program.
        before = {"1": {"n": 1, "price": "5"}}
        added = {"n": 7, "price": "5"}
        for identity in ("count(before.items) + 1", "half + 1", "round(half / 0.5, 0)"):
            body = f"""\
event test(half: int) by staff:
    requires:
        half == 1  else bad
    ensures:
        after.items == before.items + {{Item(id: {identity}, n: 7, price: 5)}}
"""
            with self.subTest(identity=identity):
                self.assertEqual(
                    self.verdict(body, {"half": 1}, before, before | {"2": added}),
                    ["conforms"],
                )
                self.assertEqual(
                    self.verdict(body, {"half": 1}, before, before | {"3": added}),
                    ["mismatch"],
                )
                self.assertEqual(
                    self.verdict(body, {"half": 1}, before, before), ["mismatch"]
                )

    def test_absent_gives_a_field_with_a_default_its_default(self):
        body = """\
event test(id: int, m: int?) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: m)
"""
        before = {"1": {"n": 5, "price": "5"}}
        reset = {"1": {"n": 1, "price": "5"}}
        self.assertEqual(self.verdict(body, {"id": 1}, before, reset), ["conforms"])
        self.assertEqual(
            self.verdict(
                body, {"id": 1, "m": 7}, before, {"1": {"n": 7, "price": "5"}}
            ),
            ["conforms"],
        )
        cleared = body.replace("with (n: m)", "with (n: absent)")
        self.assertEqual(self.verdict(cleared, {"id": 1}, before, reset), ["conforms"])

    def test_a_list_or_a_set_without_an_item_is_there_where_its_record_is(self):
        # A list or a set is never missing, only empty (§4.4).
        before = {"1": {"n": 5, "tags": []}}
        # What a line asks, and whether it holds with the flag and without.
        asked = {
            "exists built.tags": (True, True),
            "missing built.tags": (False, False),
            "exists cleared.tags": (True, True),
            "exists made.tags": (True, True),
            "exists made.kinds": (True, True),
            "missing made.kinds": (False, False),
            "exists emptied.kinds": (True, True),
            "exists either.tags": (True, True),
            "exists maybe.tags": (True, False),
            "missing maybe.tags": (False, True),
            "exists maybe_made.kinds": (True, False),
            "exists (if flag then built.tags else cleared.tags)": (True, True),
            "exists (if flag then made.kinds else emptied.kinds)": (True, True),
            "exists (maybe.tags ?? built.tags)": (True, True),
            "exists (if flag then maybe.tags else absent)": (True, False),
            # The value of such a list or set is one without an item.
            "built.tags == cleared.tags": (True, True),
            "built.tags != cleared.tags": (False, False),
            "made.kinds == emptied.kinds": (True, True),
            "made.kinds != emptied.kinds": (False, False),
            "either.tags == []": (True, True),
            "count(made.kinds) == 0": (True, True),
            'count(Parts(n: 0, kinds: {"a"}).kinds) == 0': (False, False),
        }
        for line, holds in asked.items():
            for flag, held in zip((True, False), holds):
                with self.subTest(line=line, flag=flag):
                    args = {"id": 1, "flag": flag}
                    source = EMPTY_ASKED.replace("ASKED", line)
                    for n in (1, 2):
                        after = {"1": {"n": n, "tags": []}}
                        verdict = self.verdict(
                            source, args, before, after, EMPTY_COLLECTIONS
                        )
                        conforms = verdict == ["conforms"]
                        self.assertEqual(conforms, held == (n == 1), verdict)

    def test_a_list_field_of_a_built_record_is_an_argument_of_a_code(self):
        # A code spells such a list as a call of an effect does (§4.13); tests/test_code_spelling.py checks what it gives.
        source = EMPTY_ASKED.replace("ASKED", "true").replace(
            "    ensures:\n", "        false  else payload(built.tags)\n    ensures:\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(EMPTY_COLLECTIONS + source))
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), "test", transition=True)

    def test_a_default_lowers_as_an_expression_where_it_is_needed(self):
        body = """\
event test(id: int, m: int?) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: m)
"""
        source = body.replace("with (n: m)", "with (n: 2)")
        before = {"1": {"n": 5, "price": "5"}}
        state = ONE_STATE.replace("    n: int = 1\n", "    n: int = -1\n")
        self.assertEqual(
            self.verdict(
                source, {"id": 1}, before, {"1": {"n": 2, "price": "5"}}, state
            ),
            ["conforms"],
        )
        self.assertEqual(
            self.verdict(
                body, {"id": 1}, before, {"1": {"n": -1, "price": "5"}}, state
            ),
            ["conforms"],
        )

    def test_an_integer_given_to_a_decimal_field_is_a_decimal(self):
        body = """\
event test(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (price: 0)
"""
        before = {"1": {"n": 1, "price": "5"}}
        after = {"1": {"n": 1, "price": "0.00"}}
        self.assertEqual(self.verdict(body, {"id": 1}, before, after), ["conforms"])

    def test_a_structure_keeps_the_side_of_the_record_it_holds(self):
        state = (
            PROBE_HEADER
            + """\
describe Host:
    host ok(i: Item): bool

struct Holder:
    item: Item

entity Item:
    id: int identity
    label: text

state items: set[Item]

"""
        )
        body = """\
event test(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (label: if exists after.items[id]
            then Holder(item: after.items[id]).item.label else "missing")
"""
        before = {"1": {"label": "red"}}
        args = {"id": 1}
        self.assertEqual(
            self.verdict(body, args, before, {"1": {"label": "blue"}}, state),
            ["conforms"],
        )
        host = body.replace(
            "Holder(item: after.items[id]).item.label",
            'if ok(Holder(item: after.items[id]).item) then "blue" else "red"',
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(state + host))
            # `vard check` refuses a record after the event as an argument of a host function.
            with self.assertRaisesRegex(CompileError, "a record after the event"):
                Schema(application.load(str(path)))

    def test_constructs_the_check_cannot_lower_are_compile_errors(self):
        cases = {
            "a structure as an argument of score": ONE_STATE
            + """\
describe Host:
    host score(i: Item): int

event test(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (n: score(before.items[id] with (n: 1)))
""",
        }
        for message, source in cases.items():
            with self.subTest(message), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "probe.vard"
                path.write_text(model_file(source))
                schema = Schema(application.load(str(path)))
                with self.assertRaisesRegex(CompileError, message):
                    asked.event(Prepared(schema), "test", transition=True)


INVARIANTS: str = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

entity Box:
    id: int identity
    label: text

entity Item:
    id: int identity
    box: Box where value.label != "void"
    kind: text
    size: int where value > 0
    note: text? where value != "x"
    price: decimal(5, 2)?
    group terms:
        a: int?
        b: text?

state boxes: set[Box]

state items: set[Item]
    invariant:
        all i in items where i.kind == "boxed":
            i.box in boxes
            i.box.label != "void"
        all i in items:
            i.box not in {b in boxes where b.label == "banned"}
            when i.kind == "plain":
                i.terms == Item.terms()
            when i.kind == "pair":
                i.terms == Item.terms(a: 1, b: "one")
            when i.kind == "other":
                i.terms != Item.terms()
            when exists i.price:
                1 / i.price > 0

event touch(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id]
"""

BOXES = {"1": {"label": "red"}, "2": {"label": "banned"}}
ITEMS_OK = {
    "5": {"box": 1, "kind": "boxed", "size": 1, "note": "n"},
    "6": {"box": 1, "kind": "plain", "size": 2},
    "7": {"box": 1, "kind": "pair", "size": 3, "a": 1, "b": "one", "price": "2"},
}


class Invariants(unittest.TestCase):
    """The check of the state after an event against the invariants and the
    refinements of the stored fields, which hold whatever the attempt's outcome."""

    def verdict(
        self, items: dict, boxes: dict = BOXES, id: int = 5, after: dict | None = None
    ) -> list:
        """Touch an item of a state that the event keeps, unless `after` gives the
        state after; return the verdict rows, each with the line of its site."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(INVARIANTS))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "touch", transition=True)
            decl, file = schema.event("touch")
            state = {"boxes": boxes, "items": items}
            snap = {
                "state": state,
                "after": copy.deepcopy(state if after is None else after),
                "attempt": {"actor": "staff", "event": "touch", "args": {"id": id}},
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            return sorted(
                (v, int(site.rsplit(":", 1)[1]) if ":" in site else 0)
                for v, site in tables["transition"]
            )

    def line(self, text: str) -> int:
        return INVARIANTS.splitlines().index(text) + 1

    def items(self, **changes: dict) -> dict:
        items = copy.deepcopy(ITEMS_OK)
        for key, fields in changes.items():
            items[key.removeprefix("i")].update(fields)
        return items

    def test_a_state_that_keeps_every_line_conforms(self):
        self.assertEqual(self.verdict(ITEMS_OK), [("conforms", 0)])

    def test_a_line_that_reads_a_missing_record_is_broken(self):
        refinement = self.line('    box: Box where value.label != "void"')
        member = self.line("            i.box in boxes")
        label = self.line('            i.box.label != "void"')
        banned = self.line(
            '            i.box not in {b in boxes where b.label == "banned"}'
        )
        # A reference that names no record is missing, so `not in` is broken too.
        self.assertEqual(
            self.verdict(self.items(i5={"box": 9})),
            [
                ("mismatch", refinement),
                ("mismatch", member),
                ("mismatch", label),
                ("mismatch", banned),
            ],
        )
        # The `where` of an `all` limits its lines: item 6 is not boxed.
        self.assertEqual(
            self.verdict(self.items(i6={"box": 9})),
            [("mismatch", refinement), ("mismatch", banned)],
        )

    def test_a_refinement_reads_the_record_its_reference_names_after_the_event(self):
        frame = self.line("state boxes: set[Box]")
        refinement = self.line('    box: Box where value.label != "void"')
        label = self.line('            i.box.label != "void"')
        after = {"boxes": {**BOXES, "1": {"label": "void"}}, "items": ITEMS_OK}
        self.assertEqual(
            self.verdict(ITEMS_OK, after=after),
            sorted(
                [("mismatch", frame), ("mismatch", refinement), ("mismatch", label)]
            ),
        )

    def test_not_in_holds_where_the_record_is_none_of_the_sets(self):
        banned = self.line(
            '            i.box not in {b in boxes where b.label == "banned"}'
        )
        self.assertEqual(
            self.verdict(self.items(i7={"box": 2})), [("mismatch", banned)]
        )

    def test_structures_are_equal_where_every_field_is(self):
        plain = self.line("                i.terms == Item.terms()")
        pair = self.line('                i.terms == Item.terms(a: 1, b: "one")')
        self.assertEqual(
            self.verdict(self.items(i6={"b": "two"})), [("mismatch", plain)]
        )
        no_b = self.items()
        del no_b["7"]["b"]
        for items in (no_b, self.items(i7={"a": 2})):
            self.assertEqual(self.verdict(items), [("mismatch", pair)])
        other = self.line("                i.terms != Item.terms()")
        self.assertEqual(
            self.verdict(self.items(i6={"kind": "other"})), [("mismatch", other)]
        )
        self.assertEqual(
            self.verdict(self.items(i6={"kind": "other", "a": 3})), [("conforms", 0)]
        )

    def test_a_stored_field_keeps_its_refinement_where_it_has_a_value(self):
        size = self.line("    size: int where value > 0")
        note = self.line('    note: text? where value != "x"')
        self.assertEqual(
            self.verdict(self.items(i5={"size": 0, "note": "x"})),
            [("mismatch", size), ("mismatch", note)],
        )
        no_note = self.items()
        del no_note["5"]["note"]
        self.assertEqual(self.verdict(no_note), [("conforms", 0)])

    def test_an_error_value_that_a_line_needs_is_an_evaluation_error(self):
        price = self.line("                1 / i.price > 0")
        self.assertEqual(
            self.verdict(self.items(i7={"price": "0"})), [("error", price)]
        )
        self.assertEqual(
            self.verdict(self.items(i7={"price": "-1"})), [("mismatch", price)]
        )

    def test_a_refused_attempt_is_checked_too(self):
        size = self.line("    size: int where value > 0")
        self.assertEqual(
            self.verdict(self.items(i6={"size": 0}), id=99), [("mismatch", size)]
        )

    def test_invariants_the_check_cannot_lower_are_compile_errors(self):
        cases = {
            "`in` on a structure": INVARIANTS.replace(
                "            i.box in boxes\n",
                '            Box(id: 1, label: "red") in boxes\n',
            ),
            "a record after the event as an argument of ok": INVARIANTS.replace(
                "state boxes: set[Box]\n",
                "describe Host:\n    host ok(b: Box): bool\n\n"
                "state boxes: set[Box]\n    invariant:\n"
                "        all b in boxes:\n            not ok(b)\n",
            ),
            "a refinement of the list tags": INVARIANTS.replace(
                "    kind: text\n",
                "    kind: text\n    tags: list[text] where count(value) > 0\n",
            ),
        }
        for message, source in cases.items():
            with self.subTest(message), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "probe.vard"
                path.write_text(model_file(source))
                schema = Schema(application.load(str(path)))
                with self.assertRaisesRegex(CompileError, message):
                    asked.event(Prepared(schema), "touch", transition=True)


EFFECTS: str = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

describe Host:
    action touch(i: Item)
    action touch_all(items: set[Item])
    action say(words: text)
    action weigh(amount: decimal(5, 2))

entity Item:
    id: int identity
    kind: text

state items: set[Item]

event test(id: int, words: text, d: decimal(5, 2), loud: bool) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id]
    effects:
        touch(before.items[id])
        say(words) when loud
        touch_all({x in before.items where x.kind == "a"})
        touch_all({after.items[id]})
        weigh(round(1 / d, 2))

event make() by staff:
    returns:
        new_id: int
    ensures:
        after.items == before.items + {Item(id: new_id, kind: "a")}
    effects:
        touch_all({Item(id: new_id, kind: "a")})
"""

EFFECT_ITEMS = {"2": {"kind": "a"}, "10": {"kind": "a"}, "3": {"kind": "b"}}


RESPONSES: str = (
    PROBE_HEADER
    + """\
enum Outcome:
    applied
    unchanged

entity Item:
    id: int identity
    amount: decimal(5, 2) = 1

state items: set[Item]

let zero = 0

event test(id: int, by: decimal(5, 2)) by staff:
    returns:
        id: int = id
        target: int = id
        total: decimal(5, 2) = before.items[id].amount + by
        outcome: Outcome = if by == 0 then "unchanged" else "applied"
        token: text
        note: text?
    let:
        record = before.items[id]
    requires:
        exists record  else bad
    ensures:
        after.items[id] == record with (amount: total)
    effects:
        touch(token)

event risky(id: int) by staff:
    returns:
        ratio: decimal(5, 2) = round(1 / zero, 2)

event listed(id: int) by staff:
    returns:
        tokens: set[text]

describe Host:
    action touch(token: text)
"""
)


GOOD_RESPONSE = {
    "id": 1,
    "target": 1,
    "total": "1.50",
    "outcome": "applied",
    "token": "t",
}
RESPONSE_ARGS = {"id": 1, "by": "0.50"}


class Responses(unittest.TestCase):
    """The response of an event in the transition program."""

    def check(self, event: str, args: dict, response: dict | None, after: str = "1.50"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(RESPONSES))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), event, transition=True)
            decl, file = schema.event(event)
            snap: dict = {
                "state": {"items": {"1": {"amount": "1.00"}}},
                "after": {"items": {"1": {"amount": after}}},
                "attempt": {"actor": "staff", "event": event, "args": args},
            }
            if response is not None:
                snap["response"] = response
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            verdict = sorted(
                (v, int(site.rsplit(":", 1)[1]) if ":" in site else 0)
                for v, site in tables["transition"]
            )
            return verdict, effects_of(program, tables)

    def line(self, text: str) -> int:
        return RESPONSES.splitlines().index(text) + 1

    def test_a_response_that_matches_conforms_and_effects_read_it(self):
        self.assertEqual(
            self.check("test", RESPONSE_ARGS, GOOD_RESPONSE),
            ([("conforms", 0)], ['touch("t")']),
        )

    def test_a_computed_field_compares_by_value(self):
        same = {**GOOD_RESPONSE, "total": "1.5"}
        self.assertEqual(self.check("test", RESPONSE_ARGS, same)[0], [("conforms", 0)])

    def test_a_wrong_computed_field_is_a_mismatch_at_its_line(self):
        for name, wrong, text in (
            ("id", 2, "        id: int = id"),
            ("target", 2, "        target: int = id"),
            (
                "total",
                "1.75",
                "        total: decimal(5, 2) = before.items[id].amount + by",
            ),
            (
                "outcome",
                "unchanged",
                '        outcome: Outcome = if by == 0 then "unchanged" else "applied"',
            ),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    self.check("test", RESPONSE_ARGS, {**GOOD_RESPONSE, name: wrong})[
                        0
                    ],
                    [("mismatch", self.line(text))],
                )

    def test_a_required_field_that_is_missing_is_a_mismatch_at_its_line(self):
        for name, text in (
            ("target", "        target: int = id"),
            ("token", "        token: text"),
        ):
            given = {k: v for k, v in GOOD_RESPONSE.items() if k != name}
            with self.subTest(name=name):
                self.assertIn(
                    ("mismatch", self.line(text)),
                    self.check("test", RESPONSE_ARGS, given)[0],
                )

    def test_an_optional_chosen_field_may_be_left_out_or_given(self):
        given = {**GOOD_RESPONSE, "note": "n"}
        self.assertEqual(self.check("test", RESPONSE_ARGS, given)[0], [("conforms", 0)])

    def test_a_refused_attempt_has_no_response(self):
        refused = {"id": 9, "by": "0.50"}
        after = "1.00"
        self.assertEqual(self.check("test", refused, None, after)[0], [("conforms", 0)])
        self.assertEqual(
            self.check("test", refused, {"token": "t"}, after)[0],
            [("mismatch", self.line("        token: text"))],
        )

    def test_a_field_that_a_postcondition_reads_is_read_by_its_value(self):
        wrong = self.check("test", RESPONSE_ARGS, GOOD_RESPONSE, after="1.75")[0]
        self.assertEqual(
            wrong,
            [
                (
                    "mismatch",
                    self.line("        after.items[id] == record with (amount: total)"),
                )
            ],
        )

    def test_an_error_value_in_a_computed_field_is_an_error_of_the_check(self):
        self.assertEqual(
            self.check("risky", {"id": 1}, {"ratio": "1.00"}, "1.00")[0],
            [("error", self.line("        ratio: decimal(5, 2) = round(1 / zero, 2)"))],
        )

    def test_a_requirement_reaching_a_chosen_field_through_a_binding_does_not_check(
        self,
    ):
        hidden = (
            "\nevent hidden(id: int) by staff:\n    returns:\n        token: text\n"
            '    let:\n        same = token\n    requires:\n        same != ""  else bad\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(RESPONSES + hidden))
            with self.assertRaisesRegex(
                CompileError,
                "the model does not check: `same` reads token, a field of the response",
            ):
                Schema(application.load(str(path)))

    def test_a_set_field_does_not_lower_yet(self):
        with self.assertRaisesRegex(
            CompileError,
            "the response field tokens: a set of values other than records does not "
            "lower yet",
        ):
            self.check("listed", {"id": 1}, None, "1.00")

    def test_a_snapshot_names_only_fields_of_the_response(self):
        with self.assertRaisesRegex(SnapshotError, "test returns no extra"):
            self.check("test", RESPONSE_ARGS, {**GOOD_RESPONSE, "extra": 1})


class Effects(unittest.TestCase):
    """The effects that a transition program reports for an admitted attempt."""

    def run_event(
        self,
        event: str,
        args: dict,
        before: dict = EFFECT_ITEMS,
        after: dict | None = None,
        response: dict | None = None,
        source: str = EFFECTS,
    ) -> tuple[list[str], list[str]]:
        """Return the effects and the verdicts of one attempt."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(source))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), event, transition=True)
            decl, file = schema.event(event)
            snap = {
                "state": {"items": before},
                "after": {"items": before if after is None else after},
                "attempt": {"actor": "staff", "event": event, "args": args},
            }
            if response is not None:
                snap["response"] = response
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            verdicts = sorted({v for v, _ in tables["transition"]})
            return effects_of(program, tables), verdicts

    def args(self, **changes) -> dict:
        return {"id": 2, "words": 'He said "hi"', "d": "4", "loud": True, **changes}

    def test_an_admitted_attempt_reports_its_effects_in_the_order_of_their_lines(self):
        self.assertEqual(
            self.run_event("test", self.args()),
            (
                [
                    "touch(2)",
                    'say("He said \\"hi\\"")',
                    "touch_all({2, 10})",
                    "touch_all({2})",
                    "weigh(0.25)",
                ],
                ["conforms"],
            ),
        )

    def test_an_effect_whose_condition_fails_is_not_reported(self):
        effects, _ = self.run_event("test", self.args(loud=False))
        self.assertNotIn('say("He said \\"hi\\"")', effects)

    def test_a_refused_attempt_reports_no_effect(self):
        self.assertEqual(self.run_event("test", self.args(id=99)), ([], ["conforms"]))

    def test_a_set_that_a_collection_gives_may_be_empty(self):
        effects, _ = self.run_event(
            "test", self.args(), before={"3": {"kind": "b"}}, after={"3": {"kind": "b"}}
        )
        self.assertEqual(effects, [])  # the attempt is refused: item 2 is missing
        effects, _ = self.run_event(
            "test", self.args(id=3), before={"3": {"kind": "b"}}
        )
        self.assertIn("touch_all({})", effects)

    def test_an_effect_whose_argument_has_no_value_is_not_reported(self):
        after = {k: v for k, v in EFFECT_ITEMS.items() if k != "2"}
        effects, verdicts = self.run_event("test", self.args(), after=after)
        self.assertNotIn("touch_all({2})", effects)
        self.assertEqual(verdicts, ["mismatch"])
        self.assertEqual(
            self.run_event("make", {}, response={"new_id": 5}),
            (["touch_all({5})"], ["mismatch"]),
        )
        self.assertEqual(self.run_event("make", {}), ([], ["mismatch"]))

    def test_an_optional_parameter_without_a_value_reads_absent(self):
        source = model_file(
            PROBE_HEADER
            + ITEMS
            + """\
describe Host:
    action note(id: int, text1: text?, text2: text?)

event test(id: int, a: text?, b: text?) by staff:
    requires:
        id > 0  else bad
    effects:
        note(id, a, b)
"""
        )

        def effects(args: dict) -> list[str]:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "probe.vard"
                path.write_text(source)
                schema = Schema(application.load(str(path)))
                program = asked.event(Prepared(schema), "test", transition=True)
                decl, file = schema.event("test")
                snap = {
                    "state": {"items": {}},
                    "after": {"items": {}},
                    "attempt": {"actor": "staff", "event": "test", "args": args},
                }
                rows = app_snapshot.to_relations(
                    schema, decl, file, snap, program.hosts, transition=True
                )
                tables = program.answer(rows, None)
                return effects_of(program, tables)

        self.assertEqual(effects({"id": 1, "a": "x", "b": "y"}), ['note(1, "x", "y")'])
        self.assertEqual(effects({"id": 1, "a": "x"}), ['note(1, "x", absent)'])
        self.assertEqual(effects({"id": 1, "b": "y"}), ['note(1, absent, "y")'])
        self.assertEqual(effects({"id": 1}), ["note(1, absent, absent)"])
        self.assertEqual(effects({"id": 0}), [])

    def test_an_error_value_that_an_effect_needs_is_an_evaluation_error(self):
        _, verdicts = self.run_event("test", self.args(d="0"))
        self.assertEqual(verdicts, ["error"])

    def test_a_number_given_to_a_decimal_parameter_is_exact_decimal_text(self):
        source = EFFECTS.replace(
            "    action weigh(amount: decimal(5, 2))\n",
            "    action weigh(amount: decimal(5, 2))\n    action big(n: decimal(15, 2))\n",
        ).replace(
            '        touch_all({Item(id: new_id, kind: "a")})\n',
            '        touch_all({Item(id: new_id, kind: "a")})\n        big(3000000000)\n',
        )
        self.assertEqual(
            self.run_event("make", {}, response={"new_id": 5}, source=source),
            (["touch_all({5})", "big(3000000000)"], ["mismatch"]),
        )

    def test_an_int_parameter_takes_a_computed_int_and_a_literal_that_fits(self):
        source = EFFECTS.replace(
            "    action weigh(amount: decimal(5, 2))\n",
            "    action weigh(amount: decimal(5, 2))\n    action tally(n: int)\n",
        ).replace(
            '        touch_all({Item(id: new_id, kind: "a")})\n',
            '        touch_all({Item(id: new_id, kind: "a")})\n'
            "        tally(1 + 1)\n        tally(round(7 / 2, 0))\n",
        )
        self.assertEqual(
            self.run_event("make", {}, response={"new_id": 5}, source=source),
            (["touch_all({5})", "tally(2)", "tally(4)"], ["mismatch"]),
        )
        too_large = source.replace("tally(1 + 1)", "tally(2147483648)")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(too_large))
            schema = Schema(application.load(str(path)))
            with self.assertRaisesRegex(CompileError, "2147483648 does not fit"):
                asked.event(Prepared(schema), "make", transition=True)

    def test_only_a_transition_scenario_expects_effects_and_sites(self):
        base = {"b": {"state": {"items": {}}, "attempt": {"actor": "staff"}}}
        for key, value in (("effects", []), ("transition_sites", [1])):
            sc = {"name": "n", "base": "b", "expect": "admitted", key: value}
            with (
                self.subTest(key),
                self.assertRaisesRegex(
                    scenarios.ScenarioError,
                    f"only a scenario with `transition` has {key}",
                ),
            ):
                scenarios.build_model(base, sc)

    def test_an_effect_takes_arguments_by_name_in_any_order(self):
        source = EFFECTS.replace(
            "    action say(words: text)\n",
            "    action say(words: text)\n"
            "    action note(i: Item, words: text, amount: decimal(5, 2))\n",
        ).replace(
            "        say(words) when loud\n",
            "        say(words: words) when loud\n"
            "        note(before.items[id], amount: d, words: words)\n",
        )
        effects, verdicts = self.run_event("test", self.args(), source=source)
        self.assertEqual(verdicts, ["conforms"])
        said = 'say("He said \\"hi\\"")'
        self.assertEqual(effects[1:3], [said, 'note(2, "He said \\"hi\\"", 4)'])


LOADED: str = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied     blocked
    duplicate  blocked
    too_small  question
    no_owner   blocked
    bad_id     blocked
    none       blocked

describe Host:
    host trusted(i: Item): bool

entity Item:
    id: int identity where value > 0  else bad_id
    name: text
    size: int where value > 0  else too_small
    owner: text?
    weight: decimal(5, 2)?

state items: set[Item]
    invariant:
        all i in items:
            count({j in items where j.name == i.name}) == 1  else duplicate
        all i in items where trusted(i):
            exists i.owner
        all i in items:
            when exists i.weight:
                1 / i.weight > 0
        all i in items:
            missing i.owner or i.owner != "nobody"
        else no_owner

event test() by staff:
    requires:
        true  else denied
"""


class LoadedState(unittest.TestCase):
    """The check of a state that the host loads, against the invariants and the
    refinements of stored fields: valid, a code, a mismatch, or an error."""

    def outcome(self, items: dict, trusted: list | None = None) -> list:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(LOADED))
            schema = Schema(application.load(str(path)))
            program = asked.state(Prepared(schema))
            if trusted is None:
                trusted = [[int(k), False] for k in items]
            snap = {"state": {"items": items}, "host": {"trusted": trusted}}
            rows = app_snapshot.state_to_relations(schema, snap, program.hosts)
            tables = program.answer(rows, None)
            return sorted(
                (form, code, int(site.rsplit(":", 1)[1]) if ":" in site else 0)
                for form, code, site in tables["outcome"]
            )

    def line(self, text: str) -> int:
        return LOADED.splitlines().index(text) + 1

    def test_a_state_that_keeps_every_line_is_valid(self):
        items = {"1": {"name": "a", "size": 1}, "2": {"name": "b", "size": 2}}
        self.assertEqual(self.outcome(items), [("valid", "none", 0)])

    def test_a_broken_line_reports_its_code_and_the_first_code_wins(self):
        duplicate = self.line(
            "            count({j in items where j.name == i.name}) == 1  else duplicate"
        )
        size = self.line("    size: int where value > 0  else too_small")
        twins = {"1": {"name": "a", "size": 1}, "2": {"name": "a", "size": 2}}
        self.assertEqual(self.outcome(twins), [("blocked", "duplicate", duplicate)])
        small = {"1": {"name": "a", "size": 0}}
        self.assertEqual(self.outcome(small), [("question", "too_small", size)])
        both = {"1": {"name": "a", "size": 0}, "2": {"name": "a", "size": 2}}
        self.assertEqual(self.outcome(both), [("blocked", "duplicate", duplicate)])

    def test_a_line_takes_the_code_of_the_all_around_it(self):
        owner = self.line('            missing i.owner or i.owner != "nobody"')
        items = {"1": {"name": "a", "size": 1, "owner": "nobody"}}
        self.assertEqual(self.outcome(items), [("blocked", "no_owner", owner)])

    def test_a_line_without_a_code_is_a_mismatch_which_beats_a_code(self):
        exists = self.line("            exists i.owner")
        items = {"1": {"name": "a", "size": 0}}
        self.assertEqual(
            self.outcome(items, trusted=[[1, True]]), [("mismatch", "none", exists)]
        )

    def test_an_error_value_that_a_line_needs_beats_everything(self):
        weight = self.line("                1 / i.weight > 0")
        items = {"1": {"name": "a", "size": 0, "weight": "0"}}
        self.assertEqual(
            self.outcome(items, trusted=[[1, True]]), [("error", "evaluation", weight)]
        )

    def test_an_identity_keeps_its_refinement(self):
        identity = self.line("    id: int identity where value > 0  else bad_id")
        items = {"-1": {"name": "a", "size": 1}}
        self.assertEqual(
            self.outcome(items, trusted=[[-1, False]]),
            [("blocked", "bad_id", identity)],
        )

    def test_a_code_named_like_an_outcome_word_is_not_a_mismatch(self):
        exists = self.line("            exists i.owner")
        scenario = """\
```toml
# base: b
[state.items.1]
name = "a"
size = 1

[host]
trusted = [[1, true]]
```

```toml
name = "A mismatch does not report the code none"
base = "b"
load = "none"
```

```toml
name = "The mismatch at the owner line"
base = "b"
load = "mismatch"
load_sites = [EXISTS]
```
""".replace("EXISTS", str(exists))
        with tempfile.TemporaryDirectory() as tmp:
            model, cases = Path(tmp) / "probe.vard", Path(tmp) / "probe.md"
            model.write_text(model_file(LOADED))
            cases.write_text(model_file(scenario))
            results = scenarios.run(scenarios.suite(str(model), str(cases)))
        self.assertEqual([r.ok for r in results], [False, True])
        self.assertIn("expected the loaded state to report none", results[0].problems)

    def test_a_loaded_state_snapshot_holds_only_the_state_and_host_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(LOADED))
            schema = Schema(application.load(str(path)))
            program = asked.state(Prepared(schema))
            for snap, message in (
                ({"host": {}}, "holds `state`"),
                ({"state": {"items": {}}, "attempt": {}}, "has no attempt"),
            ):
                with (
                    self.subTest(message),
                    self.assertRaisesRegex(SnapshotError, message),
                ):
                    app_snapshot.state_to_relations(schema, snap, program.hosts)


SUMS: str = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied     blocked
    too_much   blocked
    unpriced   blocked
    over_cap   blocked

entity Box:
    id: int identity
    cap: decimal(5, 2)

entity Item:
    id: int identity
    box: Box
    amount: decimal(5, 2)
    price: decimal(5, 2)?

entity Tag:
    id: text identity
    weight: int

state boxes: set[Box]
state items: set[Item]
    invariant:
        all i in items:
            sum(j.amount for j in {j in items where j.box == i.box}) <= i.box.cap  else over_cap
state tags: set[Tag]

let load(b: Box) = sum(i.amount for i in {i in items where i.box == b})

event test(id: int, d: decimal(5, 2)) by staff:
    let box = before.boxes[id]
    requires:
        exists box  else denied
        load(box) + d <= box.cap  else too_much
        (sum(i.price for i in before.items) ?? -1) >= 0  else unpriced
        sum(t.weight for t in before.tags) < 10  else too_much
        sum(1 / i.amount for i in before.items) >= 0  else too_much
    ensures:
        after.boxes[id] == box with (cap: load(box))
"""

BOXES_ONE = {"1": {"cap": "10"}}


class Sums(unittest.TestCase):
    """`sum` folds the values of a collection's records exactly (§5.4)."""

    def program(self, transition: bool = False, state: bool = False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "probe.vard"
        path.write_text(model_file(SUMS))
        schema = Schema(application.load(str(path)))
        if state:
            return schema, asked.state(Prepared(schema))
        return schema, asked.event(Prepared(schema), "test", transition)

    def decide(self, items: dict, d: str = "1", tags: dict | None = None) -> list:
        schema, program = self.program()
        decl, file = schema.event("test")
        snap = {
            "state": {"boxes": BOXES_ONE, "items": items, "tags": tags or {}},
            "attempt": {"actor": "staff", "event": "test", "args": {"id": 1, "d": d}},
        }
        rows = app_snapshot.to_relations(schema, decl, file, snap, program.hosts)
        tables = program.answer(rows, None)
        return sorted(code for _, code, _ in tables["outcome"])

    def item(self, amount: str, price: str | None = "1", box: int = 1) -> dict:
        record = {"box": box, "amount": amount}
        if price is not None:
            record["price"] = price
        return record

    def test_a_sum_over_no_records_is_zero(self):
        self.assertEqual(self.decide({}, d="10"), ["none"])

    def test_a_sum_adds_every_record_exactly_even_with_equal_values(self):
        exact = {"2": self.item("0.1"), "3": self.item("0.2")}
        self.assertEqual(self.decide(exact, d="9.7"), ["none"])
        self.assertEqual(self.decide(exact, d="9.71"), ["too_much"])
        equal = {"2": self.item("5"), "3": self.item("5")}
        self.assertEqual(self.decide(equal, d="0"), ["none"])
        self.assertEqual(self.decide(equal, d="0.01"), ["too_much"])

    def test_a_sum_reads_only_the_records_of_its_collection(self):
        other = {"2": self.item("9"), "3": self.item("99", box=9)}
        self.assertEqual(self.decide(other), ["none"])

    def test_a_missing_value_makes_the_sum_missing(self):
        unpriced = {"2": self.item("1", price=None), "3": self.item("1")}
        self.assertEqual(self.decide(unpriced), ["unpriced"])

    def test_records_with_text_identities_are_summed_too(self):
        tags = {"a": {"weight": 4}, "b": {"weight": 5}}
        self.assertEqual(self.decide({}, tags=tags), ["none"])
        tags["c"] = {"weight": 1}
        self.assertEqual(self.decide({}, tags=tags), ["too_much"])

    def test_an_error_value_of_a_record_is_an_evaluation_error(self):
        self.assertEqual(self.decide({"2": self.item("0")}), ["evaluation"])

    def test_a_sum_in_an_invariant_and_a_postcondition(self):
        schema, program = self.program(state=True)
        for amounts, code in ((("4", "6"), "none"), (("4", "6.01"), "over_cap")):
            items = {str(i): self.item(a) for i, a in enumerate(amounts, 2)}
            snap = {"state": {"boxes": BOXES_ONE, "items": items, "tags": {}}}
            rows = app_snapshot.state_to_relations(schema, snap, program.hosts)
            tables = program.answer(rows, None)
            self.assertEqual({c for _, c, _ in tables["outcome"]}, {code})
        schema, program = self.program(transition=True)
        decl, file = schema.event("test")
        items = {"2": self.item("4"), "3": self.item("5")}
        state = {"boxes": BOXES_ONE, "items": items, "tags": {}}
        for cap, verdict in (("9", "conforms"), ("10", "mismatch")):
            after = {**state, "boxes": {"1": {"cap": cap}}}
            snap = {
                "state": state,
                "after": after,
                "attempt": {
                    "actor": "staff",
                    "event": "test",
                    "args": {"id": 1, "d": "1"},
                },
            }
            rows = app_snapshot.to_relations(
                schema, decl, file, snap, program.hosts, transition=True
            )
            tables = program.answer(rows, None)
            self.assertEqual(sorted({v for v, _ in tables["transition"]}), [verdict])

    def test_a_sum_holds_every_running_total(self):
        source = (
            PROBE_HEADER
            + """\
entity Big:
    id: decimal(3, 1) identity
    amount: decimal(39, 0)?

state bigs: set[Big]

event test() by staff:
    requires:
        (sum(b.amount for b in before.bigs) ?? -1) != 0  else bad
"""
        )
        e38 = str(10**38)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(source))
            schema = Schema(application.load(str(path)))
            program = asked.event(Prepared(schema), "test")
            decl, file = schema.event("test")

            def decide(bigs: dict) -> list:
                snap = {
                    "state": {"bigs": bigs},
                    "attempt": {"actor": "staff", "event": "test", "args": {}},
                }
                rows = app_snapshot.to_relations(
                    schema, decl, file, snap, program.hosts
                )
                tables = program.answer(rows, None)
                return sorted(code for _, code, _ in tables["outcome"])

            # The sum is 10^38 in whatever order the snapshot lists the records: no
            # running total, here 2 * 10^38 in the order 1, 10, 2, is beyond a number
            # that the evaluator holds.
            ordered = {
                "1": {"amount": e38},
                "2": {"amount": "-" + e38},
                "10": {"amount": e38},
            }
            listed = {k: ordered[k] for k in ("1", "10", "2")}
            self.assertEqual(decide(ordered), ["none"])
            self.assertEqual(decide(listed), ["none"])
            # A record without a value leaves the sum missing, whatever the total of
            # the others is, and a number has no limit of size: the total of the first
            # two is beyond 127 bits.
            gap = {"1": {"amount": e38}, "2": {"amount": e38}, "3": {}}
            self.assertEqual(decide(gap), ["none"])


if __name__ == "__main__":
    unittest.main()
