"""`vard compare`: an application model against a Drizzle snapshot and input schemas."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from fixtures import model_file

from vard import application, compare
from vard.cli import main

MODEL = """\
codes:
    denied  blocked

type Money: decimal(15, 2)

enum Status:
    open
    closed

entity Customer:
    id: int identity

entity Order:
    id: int identity
    status: Status = "open"
    total: Money
    fee: Money?
    code: text(20)
    note: text?
    tags: list[Status]
    paid: bool = false
    rate: decimal(20, 8) = 1
    customer: Customer
    customer_name: text live
    owner_name: text?
    placed_at: timestamp
    quantity: int = 0

input OrderInput: Order[status, total, fee, code, note, tags, paid, customer, owner_name]
input OrderPatch: partial OrderInput

# A reference points into the one state that holds its entity.
state customers: set[Customer]
"""


def column(kind: str, not_null: bool = False, **more) -> dict:
    return {"type": kind, "notNull": not_null, **more}


ORDERS = {
    "id": column("integer", True, identity={"type": "always"}),
    "status": column("order_status", True, typeSchema="public", default="'open'"),
    "total": column("numeric(15, 2)", True),
    "fee": column("numeric(15, 2)"),
    "code": column("varchar(20)", True),
    "note": column("text"),
    "tags": column("order_status[]", True, typeSchema="public"),
    "paid": column("boolean", True, default=False),
    "rate": column("numeric(20, 8)", True, default="'1'"),
    "customer_id": column("integer", True),
    "owner_id": column("integer"),
    "placed_at": column("timestamp with time zone", True),
    "quantity": column(
        "integer", True, default=0
    ),  # a JSON number, as Drizzle writes it
    "position": column("double precision"),
}

SNAPSHOT = {
    "version": "7",
    "dialect": "postgresql",
    "tables": {
        "public.orders": {"name": "orders", "schema": "", "columns": ORDERS},
    },
    "enums": {
        "public.order_status": {
            "name": "order_status",
            "schema": "public",
            "values": ["open", "closed"],
        },
    },
}

MAPPING = {
    "tables": {
        "Order": {
            "table": "orders",
            "columns": {"customer": "customer_id"},
            "references": {"owner_name": "owner_id"},
            "out_of_scope": ["position"],
        },
    },
}

DECIMAL = {"type": "string", "pattern": "^\\d+(\\.\\d+)?$"}
STATUS = {"type": "string", "enum": ["open", "closed"]}


def nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


# The fields of OrderInput, as Zod's z.toJSONSchema writes them.
ORDER_FIELDS = {
    "status": STATUS,
    "total": DECIMAL,
    "fee": nullable(DECIMAL),
    "code": {"type": "string", "maxLength": 20},
    "note": nullable({"type": "string"}),
    "tags": {"type": "array", "items": STATUS},
    "paid": {"type": "boolean"},
    "customerId": {"type": "integer", "exclusiveMinimum": 0},
    "ownerId": nullable({"type": "integer"}),
}

SCHEMAS = {
    "src/orders.ts": {
        "orderCreate": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "source": {"type": "string"},
                **ORDER_FIELDS,
            },
            "required": ["id", "total", "code", "tags", "customerId"],
            "additionalProperties": False,
        },
        "orderUpdate": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "data": {"type": "object", "properties": ORDER_FIELDS},
            },
            "required": ["id", "data"],
        },
    },
}

CREATE = {
    "schema": "src/orders.ts#orderCreate",
    "input": "OrderInput",
    "params": ["id"],
    "out_of_scope": ["source"],
}
UPDATE = {"schema": "src/orders.ts#orderUpdate", "input": "OrderPatch", "at": "data"}


class CompareTables(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(model_file(MODEL))
        self.model = application.load(str(path))
        self.assertEqual(application.check(self.model), [])

    def differences(self, snapshot=None, mapping=None) -> list[str]:
        report = compare.compare(
            self.model,
            MAPPING if mapping is None else mapping,
            snapshot=SNAPSHOT if snapshot is None else snapshot,
        )
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def changed(self, name: str, **fields) -> dict:
        snapshot = copy.deepcopy(SNAPSHOT)
        snapshot["tables"]["public.orders"]["columns"][name].update(fields)
        return snapshot

    def test_no_rule_compares_an_enum_that_carries_fields(self) -> None:
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(
            model_file(
                MODEL.replace("    closed\n", "    closed:\n        why: text\n")
            )
        )
        self.model = application.load(str(path))
        self.assertIn(
            "Order.status: no rule compares a field of type "
            "Status ['open', 'closed'] with a column",
            self.differences(),
        )

    def test_matching_tables(self) -> None:
        report = compare.compare(self.model, MAPPING, snapshot=SNAPSHOT)
        self.assertEqual(report.differences, [])
        self.assertEqual(
            [(s.subject, s.against) for s in report.sections],
            [("Order", "table orders")],
        )
        self.assertEqual(report.out_of_scope, 1)

    def test_types(self) -> None:
        cases = {
            "total": ("numeric(15, 4)", "decimal(15, 2)"),
            "code": ("varchar(40)", "text(20)"),
            "note": ("varchar(20)", "text"),
            "paid": ("text", "bool"),
            "placed_at": ("timestamp", "timestamp"),
            "tags": ("order_status", "list[Status]"),  # its values are shown too
        }
        shown = {"tags": "order_status ['open', 'closed']"}
        for name, (kind, field) in cases.items():
            with self.subTest(name):
                self.assertEqual(
                    self.differences(self.changed(name, type=kind)),
                    [
                        (
                            f"Order.{name}: the column's type is "
                            f"{shown.get(name, kind)}; the field's is {field}"
                        )
                    ],
                )

    def test_enum_values_and_their_order(self) -> None:
        snapshot = copy.deepcopy(SNAPSHOT)
        snapshot["enums"]["public.order_status"]["values"] = ["closed", "open"]
        found = self.differences(snapshot)
        self.assertEqual(len(found), 2)
        self.assertIn(
            "Order.status: the column's type is order_status ['closed', 'open']; "
            "the field's is Status ['open', 'closed']",
            found,
        )

    def test_a_reference_compares_the_referenced_identity(self) -> None:
        self.assertEqual(
            self.differences(self.changed("customer_id", type="text")),
            [
                (
                    "Order.customer (customer_id): the column's type is text; "
                    "the field's is Customer"
                )
            ],
        )

    def test_presence(self) -> None:
        self.assertEqual(
            self.differences(self.changed("fee", notNull=True)),
            ["Order.fee: the field may be absent; the column is not null"],
        )
        self.assertEqual(
            self.differences(self.changed("total", notNull=False)),
            ["Order.total: the field is required; the column may be null"],
        )

    def test_defaults(self) -> None:
        self.assertEqual(
            self.differences(self.changed("placed_at", default="now()")),
            ["Order.placed_at: the column defaults to now(); the field has no default"],
        )
        snapshot = copy.deepcopy(SNAPSHOT)
        del snapshot["tables"]["public.orders"]["columns"]["paid"]["default"]
        self.assertEqual(
            self.differences(snapshot),
            ["Order.paid: the field has a default; the column has none"],
        )
        self.assertEqual(
            self.differences(self.changed("rate", default="'1.5'")),
            ["Order.rate: the column defaults to '1.5'; the field to 1"],
        )
        self.assertEqual(
            self.differences(self.changed("status", default="'closed'")),
            ["Order.status: the column defaults to 'closed'; the field to \"open\""],
        )
        self.assertEqual(
            self.differences(self.changed("quantity", default=1)),
            ["Order.quantity: the column defaults to 1; the field to 0"],
        )

    def test_a_column_the_database_supplies_is_an_identity(self) -> None:
        snapshot = copy.deepcopy(SNAPSHOT)
        columns = snapshot["tables"]["public.orders"]["columns"]
        columns["quantity"]["identity"] = {"type": "always"}
        self.assertEqual(
            self.differences(snapshot),
            [
                "Order.quantity: the database supplies the column; the field is no identity"
            ],
        )

    def test_an_identity_may_be_a_column_the_database_does_not_supply(self) -> None:
        snapshot = copy.deepcopy(SNAPSHOT)
        del snapshot["tables"]["public.orders"]["columns"]["id"]["identity"]
        self.assertEqual(self.differences(snapshot), [])

    def test_columns_and_fields_without_a_counterpart(self) -> None:
        snapshot = copy.deepcopy(SNAPSHOT)
        columns = snapshot["tables"]["public.orders"]["columns"]
        columns["extra"] = column("text")
        del columns["note"]
        self.assertEqual(
            self.differences(snapshot),
            [
                "Order.note: the table has no column note",
                "Order.extra: no field stores this column",
            ],
        )

    def test_a_reference_compares_presence_only(self) -> None:
        self.assertEqual(self.differences(self.changed("owner_id", type="text")), [])
        self.assertEqual(
            self.differences(self.changed("owner_id", notNull=True)),
            ["Order.owner_name: the field may be absent; the column is not null"],
        )

    def test_a_live_field_is_not_stored(self) -> None:
        """customer_name has no column, and test_matching_tables reports nothing for it.
        Listed in references, it is compared by the presence of its column."""
        mapping = copy.deepcopy(MAPPING)
        mapping["tables"]["Order"]["references"]["customer_name"] = "owner_id"
        self.assertEqual(
            self.differences(mapping=mapping),
            ["Order.customer_name: the field is required; the column may be null"],
        )

    def test_snapshot_errors(self) -> None:
        bad_column = copy.deepcopy(SNAPSHOT)
        del bad_column["tables"]["public.orders"]["columns"]["note"]["notNull"]
        cases = [
            ([], "its top level is not an object"),
            ({"version": "7"}, "it has no tables object"),
            (bad_column, "column public.orders.note needs a type and notNull"),
            (dict(SNAPSHOT, enums=[]), "its enums are not an object"),
        ]
        for snapshot, why in cases:
            with self.subTest(why):
                with self.assertRaises(compare.CompareError) as caught:
                    compare.compare(self.model, MAPPING, snapshot=snapshot)
                self.assertEqual(
                    str(caught.exception), f"not a Drizzle snapshot: {why}"
                )

    def test_a_text_alias_bounds_the_column(self) -> None:
        root = Path(self.dir.name)
        (root / "shop.vard").write_text(
            model_file(
                MODEL.replace(
                    "type Money:", "type Code: text(20)\ntype Money:"
                ).replace("    code: text(20)\n", "    code: Code\n")
            )
        )
        self.model = application.load(str(root / "shop.vard"))
        self.assertEqual(application.check(self.model), [])
        self.assertEqual(self.differences(), [])
        self.assertEqual(
            self.differences(self.changed("code", type="varchar(40)")),
            ["Order.code: the column's type is varchar(40); the field's is text(20)"],
        )

    def test_a_text_alias_bounds_the_items_of_an_array_column(self) -> None:
        root = Path(self.dir.name)
        (root / "shop.vard").write_text(
            model_file(
                MODEL.replace("type Money:", "type Tag: text(3)\ntype Money:").replace(
                    "tags: list[Status]", "tags: list[Tag]"
                )
            )
        )
        self.model = application.load(str(root / "shop.vard"))
        self.assertEqual(
            self.differences(self.changed("tags", type="varchar(3)[]", typeSchema="")),
            [],
        )
        self.assertEqual(
            self.differences(self.changed("tags", type="text[]", typeSchema="")),
            ["Order.tags: the column's type is text[]; the field's is list[Tag]"],
        )

    def test_imported_types_resolve_in_their_files_scope(self) -> None:
        """main.vard names its own Amount text; Order, imported from parts.vard, reads
        the Amount that parts.vard declares."""
        root = Path(self.dir.name)
        (root / "parts.vard").write_text(
            model_file(
                "type Amount: decimal(15, 2)\n\n"
                "entity Order:\n    id: int identity\n    total: Amount\n"
            )
        )
        (root / "main.vard").write_text(
            model_file(
                'from "parts.vard" import Order\n\n'
                "codes:\n    denied  blocked\n\n"
                "type Amount: text\n\n"
                "entity Note:\n    id: int identity\n    body: Amount\n\n"
                "state orders: set[Order]\n"
            )
        )
        model = application.load(str(root / "main.vard"))
        self.assertEqual(application.check(model), [])
        columns = {
            "id": column("integer", True, identity={"type": "always"}),
            "total": column("numeric(15, 2)", True),
        }
        snapshot = {"tables": {"public.orders": {"name": "orders", "columns": columns}}}
        mapping = {"tables": {"Order": {"table": "orders"}}}
        report = compare.compare(model, mapping, snapshot=snapshot)
        self.assertEqual(report.differences, [])
        columns["total"] = column("text", True)
        report = compare.compare(model, mapping, snapshot=snapshot)
        self.assertEqual(
            [d.message for d in report.differences],
            ["the column's type is text; the field's is decimal(15, 2)"],
        )

    def test_mapping_errors(self) -> None:
        cases = [
            (
                {"Shipment": {"table": "orders"}},
                f"{self.model.entry} sees no entity Shipment",
            ),
            ({"Order": {}}, "[Order] needs a table"),
            ({"Order": {"table": "carts"}}, "[Order] the snapshot has no table carts"),
            (
                {"Order": {"table": "orders", "keys": []}},
                "[Order] has unknown keys ['keys']",
            ),
            (
                {"Order": {"table": "orders", "references": {"owner": "owner_id"}}},
                "[Order] references: no field owner",
            ),
            (
                {"Order": {"table": "orders", "references": "owner_id"}},
                "[Order] references must map fields to a column name or a list of them",
            ),
            (
                {"Order": {"table": "orders", "columns": {"customer": 1}}},
                "[Order] columns must map fields to column names",
            ),
            (
                {"Order": {"table": "orders", "out_of_scope": "position"}},
                "[Order] out_of_scope must list column names",
            ),
            (
                {"Order": {"table": "orders", "out_of_scope": ["gone"]}},
                "[Order] the table has no column gone",
            ),
        ]
        for tables, message in cases:
            with self.subTest(message):
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(mapping={"tables": tables})
                self.assertEqual(str(caught.exception), message)
        for mapping, message in [
            ([], "the mapping is not a TOML table"),
            ({"Order": {}}, "the mapping has unknown keys ['Order']"),
            ({"tables": []}, "the mapping's tables must be a table of entities"),
            ({"inputs": {}}, "the mapping's inputs must be an array of tables"),
        ]:
            with self.subTest(message):
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(mapping=mapping)
                self.assertEqual(str(caught.exception), message)


class CompareInputs(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(model_file(MODEL))
        self.model = application.load(str(path))

    def differences(self, schemas=None, *entries: dict) -> list[str]:
        mapping: dict[str, object] = {
            "tables": {"Order": dict(MAPPING["tables"]["Order"])},
            "inputs": list(entries or [CREATE]),
        }
        report = compare.compare(
            self.model, mapping, schemas=SCHEMAS if schemas is None else schemas
        )
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def test_no_rule_compares_an_enum_that_carries_fields(self) -> None:
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(
            model_file(
                MODEL.replace("    closed\n", "    closed:\n        why: text\n")
            )
        )
        self.model = application.load(str(path))
        found = " ".join(self.differences())
        self.assertIn("no rule compares a field of type Status with a schema", found)

    def changed(self, prop: str, schema: dict | None, required=None) -> dict:
        schemas = copy.deepcopy(SCHEMAS)
        create = schemas["src/orders.ts"]["orderCreate"]
        if schema is None:
            del create["properties"][prop]
        else:
            create["properties"][prop] = schema
        if required is not None:
            create["required"] = required
        return schemas

    def test_matching_schemas(self) -> None:
        mapping = dict(MAPPING, inputs=[CREATE, UPDATE])
        report = compare.compare(self.model, mapping, schemas=SCHEMAS)
        self.assertEqual(report.differences, [])
        self.assertEqual(
            [(s.subject, s.against) for s in report.sections],
            [
                ("OrderInput", "schema src/orders.ts#orderCreate"),
                ("OrderPatch", "schema src/orders.ts#orderUpdate, at data"),
            ],
        )
        self.assertEqual(report.properties_out_of_scope, 1)

    def test_required_properties(self) -> None:
        required = ["id", "code", "tags", "customerId", "paid"]
        self.assertEqual(
            self.differences(self.changed("total", DECIMAL, required)),
            [
                "OrderInput.total: the schema may omit it; the input requires it",
                "OrderInput.paid: the schema requires it; the input may omit it",
            ],
        )

    def test_null(self) -> None:
        self.assertEqual(
            self.differences(self.changed("total", nullable(DECIMAL))),
            ["OrderInput.total: the schema accepts null; the field cannot be absent"],
        )
        self.assertEqual(
            self.differences(self.changed("fee", DECIMAL)),
            ["OrderInput.fee: the schema rejects null; the field may be absent"],
        )

    def test_null_items(self) -> None:
        nullable_items = self.changed(
            "tags", {"type": "array", "items": nullable(STATUS)}
        )
        self.assertEqual(
            self.differences(nullable_items),
            ["OrderInput.tags: the schema accepts a null item; no item can be absent"],
        )
        path = Path(self.dir.name) / "shop.vard"
        path.write_text(
            model_file(MODEL.replace("tags: list[Status]", "tags: list[Status?]"))
        )
        self.model = application.load(str(path))
        self.assertEqual(self.differences(nullable_items), [])
        self.assertEqual(
            self.differences(),
            ["OrderInput.tags: the schema rejects a null item; an item may be absent"],
        )

    def test_types(self) -> None:
        cases = [
            (
                "total",
                {"type": "boolean"},
                'the schema is {"type": "boolean"}; the field\'s type is decimal',
            ),
            (
                "status",
                {"type": "string", "enum": ["open"]},
                "the schema accepts ['open']; Status has ['closed', 'open']",
            ),
            (
                "tags",
                {"type": "array", "items": {"type": "string"}},
                'the schema is {"type": "string"}; the field\'s type is Status',
            ),
            (
                "code",
                {"type": "string", "maxLength": 40},
                "the schema allows at most 40 characters; the field at most 20",
            ),
            (
                "code",
                {"type": "string"},
                "the schema has no length limit; the field allows at most 20",
            ),
            (
                "note",
                nullable({"type": "string", "maxLength": 5000}),
                "the schema allows at most 5000 characters; the field has no limit",
            ),
            (
                "customerId",
                {"type": "string"},
                'the schema is {"type": "string"}; the field\'s type is int',
            ),
        ]
        names = {"customerId": "customer (customerId)"}
        for prop, schema, message in cases:
            with self.subTest(message):
                self.assertEqual(
                    self.differences(self.changed(prop, schema)),
                    [f"OrderInput.{names.get(prop, prop)}: {message}"],
                )

    def test_a_reference_compares_presence_only(self) -> None:
        self.assertEqual(
            self.differences(self.changed("ownerId", nullable({"type": "string"}))), []
        )

    def test_a_text_alias_bounds_the_items_of_a_list(self) -> None:
        root = Path(self.dir.name)
        (root / "shop.vard").write_text(
            model_file(
                MODEL.replace("type Money:", "type Tag: text(3)\ntype Money:").replace(
                    "tags: list[Status]", "tags: list[Tag]"
                )
            )
        )
        self.model = application.load(str(root / "shop.vard"))
        bounded = {"type": "array", "items": {"type": "string", "maxLength": 3}}
        self.assertEqual(self.differences(self.changed("tags", bounded)), [])
        self.assertEqual(
            self.differences(
                self.changed("tags", {"type": "array", "items": {"type": "string"}})
            ),
            [
                "OrderInput.tags: the schema has no length limit; the field allows at most 3"
            ],
        )

    def test_properties_without_a_counterpart(self) -> None:
        schemas = self.changed("note", None)
        schemas["src/orders.ts"]["orderCreate"]["properties"]["extra"] = DECIMAL
        self.assertEqual(
            self.differences(schemas),
            [
                "OrderInput.note: the schema has no property note",
                "OrderInput.extra: the input has no field for this property",
            ],
        )

    def test_a_property_name_from_the_mapping(self) -> None:
        schemas = copy.deepcopy(SCHEMAS)
        create = schemas["src/orders.ts"]["orderCreate"]
        create["properties"]["buyerId"] = create["properties"].pop("customerId")
        create["required"] = ["id", "total", "code", "tags", "buyerId"]
        entry = dict(CREATE, properties={"customer": "buyerId"})
        self.assertEqual(self.differences(schemas, entry), [])

    def test_mapping_errors(self) -> None:
        cases = [
            (
                dict(CREATE, input="Missing"),
                f"{self.model.entry} sees no input Missing",
            ),
            (
                dict(CREATE, schema="src/orders.ts#gone"),
                "the schemas file has no src/orders.ts#gone",
            ),
            (
                dict(UPDATE, at="data.lines"),
                "src/orders.ts#orderUpdate has no property data.lines",
            ),
            (
                dict(CREATE, params=["zzz"]),
                "src/orders.ts#orderCreate has no property zzz",
            ),
            (dict(CREATE, properties={"zz": "x"}), "OrderInput has no field zz"),
            (
                dict(CREATE, schema="orderCreate"),
                "[[inputs]] entry 1 needs a schema written MODULE#EXPORT",
            ),
            (dict(CREATE, extra=1), "[[inputs]] entry 1 has unknown keys ['extra']"),
        ]
        for entry, message in cases:
            with self.subTest(message):
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(SCHEMAS, entry)
                self.assertEqual(str(caught.exception), message)
        with self.assertRaises(compare.CompareError) as caught:
            self.differences([], CREATE)  # type: ignore[arg-type]
        self.assertEqual(
            str(caught.exception),
            "the schemas file must map module paths to their exported schemas",
        )


class Command(unittest.TestCase):
    def run_vard(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(["compare", *args])
        return code, out.getvalue()

    def test_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "shop.vard"
            model.write_text(model_file(MODEL))
            tables = Path(tmp) / "snapshot.json"
            tables.write_text(json.dumps(SNAPSHOT))
            mapping = Path(tmp) / "map.toml"
            mapping.write_text(
                '[tables.Order]\ntable = "orders"\nout_of_scope = ["position"]\n'
                'columns = { customer = "customer_id" }\n'
                'references = { owner_name = "owner_id" }\n'
            )
            code, out = self.run_vard(
                str(model), "--tables", str(tables), "--map", str(mapping)
            )
            self.assertEqual(
                (code, out.splitlines()[-1]),
                (
                    0,
                    (
                        "differences: 0; columns out of scope: 1; "
                        "properties out of scope: 0"
                    ),
                ),
            )
            tables.write_text(json.dumps(self.with_type("total", "numeric(15, 4)")))
            code, _ = self.run_vard(
                str(model), "--tables", str(tables), "--map", str(mapping)
            )
            self.assertEqual(code, 1)
            mapping.write_text('[tables.Order]\ntable = "carts"\n')
            code, _ = self.run_vard(
                str(model), "--tables", str(tables), "--map", str(mapping)
            )
            self.assertEqual(code, 2)

    def test_every_failure_to_compare_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "shop.vard").write_text(model_file(MODEL))
            (root / "broken.vard").write_text(
                model_file(MODEL.replace("total: Money", "total: Cash"))
            )
            (root / "snapshot.json").write_text(json.dumps(SNAPSHOT))
            (root / "array.json").write_text("[]")
            (root / "null.json").write_text("null")
            (root / "text.json").write_text("not json")
            (root / "map.toml").write_text('[tables.Order]\ntable = "orders"\n')
            (root / "bad.toml").write_text("[Order\n")
            cases = {
                "a missing model": ("gone.vard", "snapshot.json", "map.toml"),
                "a model with problems": ("broken.vard", "snapshot.json", "map.toml"),
                "a missing snapshot": ("shop.vard", "gone.json", "map.toml"),
                "a snapshot that is an array": ("shop.vard", "array.json", "map.toml"),
                "a snapshot that is null": ("shop.vard", "null.json", "map.toml"),
                "a snapshot that is not JSON": ("shop.vard", "text.json", "map.toml"),
                "a missing mapping": ("shop.vard", "snapshot.json", "gone.toml"),
                "a mapping that is not TOML": (
                    "shop.vard",
                    "snapshot.json",
                    "bad.toml",
                ),
            }
            for case, (model, tables, mapping) in cases.items():
                with self.subTest(case):
                    code, _ = self.run_vard(
                        str(root / model),
                        "--tables",
                        str(root / tables),
                        "--map",
                        str(root / mapping),
                    )
                    self.assertEqual(code, 2)
            for inputs in ("null.json", "array.json"):
                with self.subTest(f"inputs in {inputs}"):
                    code, _ = self.run_vard(
                        str(root / "shop.vard"),
                        "--inputs",
                        str(root / inputs),
                        "--map",
                        str(root / "map.toml"),
                    )
                    self.assertEqual(code, 2)
            with self.subTest("neither tables nor inputs"):
                code, _ = self.run_vard(
                    str(root / "shop.vard"), "--map", str(root / "map.toml")
                )
                self.assertEqual(code, 2)

    def test_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "shop.vard").write_text(model_file(MODEL))
            (root / "schemas.json").write_text(json.dumps(SCHEMAS))
            (root / "map.toml").write_text(
                '[tables.Order]\ntable = "orders"\n'
                'columns = { customer = "customer_id" }\n'
                'references = { owner_name = "owner_id" }\n'
                "[[inputs]]\n"
                'schema = "src/orders.ts#orderCreate"\ninput = "OrderInput"\n'
                'params = ["id"]\nout_of_scope = ["source"]\n'
            )
            code, out = self.run_vard(
                str(root / "shop.vard"),
                "--inputs",
                str(root / "schemas.json"),
                "--map",
                str(root / "map.toml"),
            )
            self.assertEqual(
                (code, out.splitlines()),
                (
                    0,
                    [
                        "OrderInput: schema src/orders.ts#orderCreate",
                        (
                            "differences: 0; columns out of scope: 0; "
                            "properties out of scope: 1"
                        ),
                    ],
                ),
            )

    def with_type(self, name: str, kind: str) -> dict:
        snapshot = copy.deepcopy(SNAPSHOT)
        snapshot["tables"]["public.orders"]["columns"][name]["type"] = kind
        return snapshot


if __name__ == "__main__":
    unittest.main()
