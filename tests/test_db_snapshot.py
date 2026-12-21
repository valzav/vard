"""Read a model's state from a Postgres database with `vard snapshot`
(vard.db_snapshot).

The tests start a temporary Postgres cluster and need `initdb` and `pg_ctl` on
PATH. Run them as
`nix shell nixpkgs#postgresql -c uv run python -m unittest tests.test_db_snapshot`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import LiteralString, cast

import psycopg
from fixtures import model_file
from psycopg import sql

from vard import db_snapshot
from vard.snapshot import SnapshotError

ROOT = Path(__file__).resolve().parent.parent
HAS_POSTGRES = bool(shutil.which("initdb") and shutil.which("pg_ctl"))

SHOP = """\
codes:
    not_permitted blocked, label "Admin access required"

enum Size:
    small, label "Small"
    large, label "Large"

entity Item:
    id: int identity
    name: text
    price: decimal(15, 2)
    sizes: list[Size] = []
    made: date?
    seen: timestamp?

state items: set[Item]
"""

cluster: tempfile.TemporaryDirectory | None = None


def setUpModule():
    global cluster
    if not HAS_POSTGRES:
        return
    # A short directory keeps the socket's path within the limit of a Unix socket.
    cluster = tempfile.TemporaryDirectory(prefix="vardpg", dir="/tmp")
    data = os.path.join(cluster.name, "data")
    run("initdb", "-D", data, "-A", "trust", "-U", "vard", "-E", "UTF8", "--no-sync")
    # The server's time zone is not UTC, so a snapshot must convert timestamps.
    options = f"-k {cluster.name} -c listen_addresses='' -c timezone=Asia/Tokyo -F"
    log = os.path.join(cluster.name, "log")
    run("pg_ctl", "-D", data, "-o", options, "-l", log, "-w", "start")


def tearDownModule():
    if cluster is None:
        return
    run("pg_ctl", "-D", os.path.join(cluster.name, "data"), "-m", "immediate", "stop")
    cluster.cleanup()


def run(*args: str) -> None:
    subprocess.run(args, check=True, capture_output=True)


def conninfo(dbname: str) -> str:
    assert cluster is not None
    return f"host={cluster.name} user=vard dbname={dbname}"


def database(name: str, statements: LiteralString = "") -> str:
    """A new database with `statements` run in it; its connection string."""
    with psycopg.connect(conninfo("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("drop database if exists {}").format(sql.Identifier(name)))
        conn.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    if statements:
        with psycopg.connect(conninfo(name), autocommit=True) as conn:
            conn.execute(statements)
    return conninfo(name)


def vard(
    *args: str, stdin: str = "", cwd: str | Path = ROOT
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "vard.cli", *args],
        check=False,
        input=stdin,
        capture_output=True,
        text=True,
        cwd=cwd,
    )


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class Safety(unittest.TestCase):
    """A snapshot only reads the database, and a failure to read exits 2."""

    def setUp(self):
        self.db = database("safety", "create table notes (body text not null);")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = os.path.join(tmp.name, "shop.vard")
        Path(self.model).write_text(model_file(SHOP))
        self.map = os.path.join(tmp.name, "map.toml")

    def write_map(self, query: str) -> None:
        Path(self.map).write_text(f"[states.items]\nquery = {json.dumps(query)}\n")

    def notes(self) -> int:
        with psycopg.connect(self.db) as conn:
            row = conn.execute("select count(*) from notes").fetchone()
        assert row is not None
        return row[0]

    def test_the_queries_run_read_only(self):
        self.write_map("insert into notes values ('x') returning 1 as id")
        with self.assertRaisesRegex(SnapshotError, "read-only"):
            db_snapshot.snapshot(self.model, self.map, self.db)
        self.assertEqual(self.notes(), 0)

    def test_a_query_is_one_statement_so_it_cannot_commit_and_write(self):
        # A query, then a commit that would end the read-only transaction, and a
        # write after it.
        self.write_map("select 1 as id; commit; insert into notes values ('x')")
        with self.assertRaisesRegex(SnapshotError, "multiple commands"):
            db_snapshot.snapshot(self.model, self.map, self.db)
        self.assertEqual(self.notes(), 0)

    def test_a_model_that_cannot_be_read_exits_2(self):
        self.write_map("select 1 as id")
        done = vard("snapshot", "missing.vard", "--map", self.map, "--db", self.db)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("missing.vard", done.stderr)


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class Values(unittest.TestCase):
    """Each value reaches the snapshot exactly, or the snapshot is an error."""

    @classmethod
    def setUpClass(cls):
        cls.db = database("shop", "create type size as enum ('small', 'large');")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.model = os.path.join(cls.tmp.name, "shop.vard")
        Path(cls.model).write_text(model_file(SHOP))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def read(self, query: str, states: str | None = None) -> dict:
        path = os.path.join(self.tmp.name, "map.toml")
        text = (
            states
            if states is not None
            else f"[states.items]\nquery = {json.dumps(query)}\n"
        )
        Path(path).write_text(text)
        return db_snapshot.snapshot(self.model, path, self.db)

    def items(self, row: str) -> str:
        return f"select * from (values {row}) as t(id, name, price, sizes, made, seen)"

    def test_values_take_the_snapshot_form(self):
        found = self.read(
            self.items(
                "(1, 'Tea', 12.50::numeric(15, 2), array['small', 'large'],"
                " date '2026-10-01', timestamptz '2026-10-01 09:00:00+00'),"
                " (2, 'Cup', 1e2::numeric, array[]::text[], null::date, null::timestamptz)"
            )
        )
        self.assertEqual(
            found,
            {
                "state": {
                    "items": {
                        "1": {
                            "name": "Tea",
                            "price": "12.50",
                            "sizes": ["small", "large"],
                            "made": "2026-10-01",
                            "seen": "2026-10-01T09:00:00+00:00",
                        },
                        "2": {"name": "Cup", "price": "100", "sizes": []},
                    }
                }
            },
        )

    def test_a_value_without_an_exact_snapshot_form_is_an_error(self):
        cases = {
            "a float": (
                "(1, 'Tea', 12.5::float8, array['small'], null::date, null::timestamptz)",
                "a float is not exact",
            ),
            "not a number": (
                "(1, 'Tea', 'NaN'::numeric, array['small'], null::date, null::timestamptz)",
                "NaN is not a number",
            ),
            "a timestamp without a time zone": (
                "(1, 'Tea', 1::numeric, array['small'], null::date, timestamp '2026-10-01')",
                "a timestamp without a time zone",
            ),
            "an array of an enum": (
                "(1, 'Tea', 1::numeric, array['small']::size[], null::date, null::timestamptz)",
                "items.1.sizes must be a list",
            ),
            "a NULL list item": (
                "(1, 'Tea', 1::numeric, array['small', null], null::date, null::timestamptz)",
                "a list item is NULL",
            ),
            "a value the model does not allow": (
                "(1, 'Tea', 1::numeric, array['huge'], null::date, null::timestamptz)",
                "'huge' is not a value of Size",
            ),
            "a NULL identity": (
                "(null::int, 'Tea', 1::numeric, array['small'], null::date, null::timestamptz)",
                "a NULL id",
            ),
            "an identity twice": (
                (
                    "(1, 'Tea', 1::numeric, array['small'], null::date, null::timestamptz),"
                    " (1, 'Cup', 1::numeric, array['small'], null::date, null::timestamptz)"
                ),
                "returns id 1 twice",
            ),
        }
        for name, (row, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(SnapshotError, message):
                self.read(self.items(row))

    def test_a_json_integer_longer_than_python_reads_is_an_error(self):
        # psycopg reads a json or jsonb value as it fetches the rows, before the
        # snapshot knows which record holds it, so the error names the query.
        model = os.path.join(self.tmp.name, "docs.vard")
        Path(model).write_text(
            model_file(
                "entity Doc:\n    id: int identity\n    body: json\n\n"
                "state docs: set[Doc]\n"
            )
        )
        path = os.path.join(self.tmp.name, "docs.toml")
        digits = sys.get_int_max_str_digits() + 1
        body = "[-1" + "0" * (digits - 1) + "]"
        for sql_type in ("json", "jsonb"):
            query = f"select 1 as id, '{body}'::{sql_type} as body"
            Path(path).write_text(f"[states.docs]\nquery = {json.dumps(query)}\n")
            with (
                self.subTest(sql_type),
                self.assertRaisesRegex(
                    SnapshotError,
                    f"^the query of docs: the JSON integer of {digits} digits is ",
                ),
            ):
                db_snapshot.snapshot(model, path, self.db)

    def test_a_json_string_with_a_lone_surrogate_is_an_error(self):
        # Postgres keeps the escape of a json value; the snapshot could not print it.
        model = os.path.join(self.tmp.name, "docs.vard")
        Path(model).write_text(
            model_file(
                "entity Doc:\n    id: int identity\n    body: json\n\n"
                "state docs: set[Doc]\n"
            )
        )
        path = os.path.join(self.tmp.name, "docs.toml")
        query = "select 1 as id, '\"\\ud800\"'::json as body"
        Path(path).write_text(f"[states.docs]\nquery = {json.dumps(query)}\n")
        done = vard("snapshot", model, "--map", path, "--db", self.db)
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn(
            "state.docs.1.body holds an unpaired surrogate, which UTF-8 cannot encode",
            done.stderr,
        )

    def test_the_query_names_every_stored_field_and_nothing_else(self):
        with self.assertRaisesRegex(SnapshotError, "lacks made"):
            self.read(
                "select 1 as id, 'Tea' as name, 1::numeric as price,"
                " array['small'] as sizes, null::timestamptz as seen"
            )
        with self.assertRaisesRegex(
            SnapshotError, "names colour, which items does not store"
        ):
            self.read(
                self.items(
                    "(1, 'Tea', 1::numeric, array['small'], null::date,"
                    " null::timestamptz)"
                ).replace("select *", "select *, 'red' as colour")
            )

    def test_a_state_with_a_composite_key_reads_as_a_list(self):
        model = os.path.join(self.tmp.name, "keys.vard")
        Path(model).write_text(
            model_file(
                SHOP[: SHOP.index("enum Size")]
                + "entity Membership:\n    group_id: text identity\n"
                "    member: text identity\n    note: text?\n\n"
                "state memberships: set[Membership]\n"
            )
        )
        path = os.path.join(self.tmp.name, "keys.toml")
        query = "select 'g' as group_id, m as member, null::text as note from unnest(array[{}]) as m"
        text = "[states.memberships]\nquery = {}\n"
        Path(path).write_text(text.format(json.dumps(query.format("'a', 'b'"))))
        self.assertEqual(
            db_snapshot.snapshot(model, path, self.db),
            {
                "state": {
                    "memberships": [
                        {"group_id": "g", "member": "a"},
                        {"group_id": "g", "member": "b"},
                    ]
                }
            },
        )
        Path(path).write_text(text.format(json.dumps(query.format("'a', 'a'"))))
        with self.assertRaisesRegex(SnapshotError, "is the identity"):
            db_snapshot.snapshot(model, path, self.db)

    def test_the_map_gives_a_query_for_every_state_and_only_them(self):
        with self.assertRaisesRegex(SnapshotError, "states.items must give"):
            self.read("", states="[states]\n")
        with self.assertRaisesRegex(SnapshotError, "the model has no state orders"):
            self.read("", states='[states.orders]\nquery = "select 1"\n')


SQLITE_SHOP = """\
enum Size:
    small
    large

entity Item:
    id: int identity
    name: text
    price: decimal(15, 2)
    sizes: list[Size] = []
    active: bool
    made: date?
    seen: timestamp?

state items: set[Item]
"""
COLUMNS = "id, name, price, sizes, active, made, seen"
ROWS = (
    "(1, 'Lamp', '12.50', '[\"small\", \"large\"]', 1, '2026-11-01', "
    "'2026-11-01T09:00:00Z'), (2, 'Desk', 30, '[]', 0, null, null)"
)


class Sqlite(unittest.TestCase):
    """Read a model's state from a SQLite file with `vard snapshot --sqlite`: each value
    takes its form from the type of the field that holds it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.model = os.path.join(tmp.name, "shop.vard")
        Path(self.model).write_text(model_file(SQLITE_SHOP))
        self.map = os.path.join(tmp.name, "map.toml")
        self.db = os.path.join(tmp.name, "shop.db")

    def database(self, rows: str = ROWS, columns: str = COLUMNS) -> None:
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                # price and seen have no type, so a REAL or an INTEGER stays one.
                "create table items (id integer primary key, name text, price, "
                "sizes text, active integer, made text, seen)"
            )
            conn.execute(f"insert into items ({columns}) values {rows}")
        conn.close()

    def write_map(self, query: str = f"select {COLUMNS} from items") -> None:
        Path(self.map).write_text(f"[states.items]\nquery = {json.dumps(query)}\n")

    def snapshot(self) -> dict:
        return db_snapshot.sqlite_snapshot(self.model, self.map, self.db)

    def count(self) -> int:
        with sqlite3.connect(self.db) as conn:
            row = conn.execute("select count(*) from items").fetchone()
        conn.close()
        return row[0]

    def test_each_value_takes_the_form_of_its_fields_type(self):
        self.database()
        self.write_map()
        self.assertEqual(
            self.snapshot(),
            {
                "state": {
                    "items": {
                        "1": {
                            "name": "Lamp",
                            "price": "12.50",
                            "sizes": ["small", "large"],
                            "active": True,
                            "made": "2026-11-01",
                            "seen": "2026-11-01T09:00:00Z",
                        },
                        "2": {
                            "name": "Desk",
                            "price": 30,
                            "sizes": [],
                            "active": False,
                        },
                    }
                }
            },
        )

    def test_a_value_without_an_exact_form_is_an_error(self):
        for row, message in (
            ("(1, 'Lamp', 12.5, '[]', 1, null, null)", "a REAL is not exact"),
            ("(1, 'Lamp', '1', '[]', 2, null, null)", "a bool is the INTEGER 0 or 1"),
            ("(1, 'Lamp', '1', '[\"small\"', 1, null, null)", "the TEXT is not JSON"),
            ("(1, 'Lamp', '1', '\"small\"', 1, null, null)", "a list is a JSON array"),
            ("(1, 'Lamp', '1', '[]', 1, null, 1762000000)", "strftime"),
            ("(1, 'Lamp', '1', '[\"tiny\"]', 1, null, null)", "tiny"),
        ):
            with self.subTest(message):
                if os.path.exists(self.db):
                    os.remove(self.db)
                self.database(row)
                self.write_map()
                with self.assertRaisesRegex(SnapshotError, message):
                    self.snapshot()

    def test_the_file_opens_read_only(self):
        self.database()
        self.write_map("insert into items (id) values (9) returning id")
        with self.assertRaisesRegex(
            SnapshotError, "the query of items: not authorized"
        ):
            self.snapshot()
        self.assertEqual(self.count(), 2)

    def test_a_query_cannot_attach_another_file(self):
        self.database()
        other = os.path.join(self.dir, "other.db")
        self.write_map(f"attach database '{other}' as aux")
        with self.assertRaisesRegex(SnapshotError, "not authorized"):
            self.snapshot()
        self.assertFalse(os.path.exists(other))

    def test_a_query_reads_a_full_text_index(self):
        self.database()
        with sqlite3.connect(self.db) as conn:
            conn.execute("create virtual table search using fts5(name)")
            conn.execute("insert into search select name from items")
        conn.close()
        self.write_map(
            f"select {COLUMNS} from items "
            "where name in (select name from search where search match 'lamp')"
        )
        self.assertEqual(list(self.snapshot()["state"]["items"]), ["1"])

    def test_a_query_cannot_run_a_pragma(self):
        self.database()
        self.write_map("pragma user_version")
        with self.assertRaisesRegex(SnapshotError, "not authorized"):
            self.snapshot()

    def json_snapshot(self, body: str, parts: str) -> dict:
        Path(self.model).write_text(
            model_file(
                "entity Doc:\n    id: int identity\n    body: json\n"
                "    parts: list[json] = []\n\nstate docs: set[Doc]\n"
            )
        )
        with sqlite3.connect(self.db) as conn:
            conn.execute("create table docs (id integer primary key, body, parts)")
            conn.execute("insert into docs values (1, ?, ?)", (body, parts))
        conn.close()
        query = "select id, body, parts from docs"
        Path(self.map).write_text(f"[states.docs]\nquery = {json.dumps(query)}\n")
        return db_snapshot.sqlite_snapshot(self.model, self.map, self.db)

    def test_a_json_value_keeps_its_numbers_and_items_exactly(self):
        found = self.json_snapshot(
            '{"n": 1.5, "m": 12345678901234567890}', '[{"a": 1}, [2], "x"]'
        )
        self.assertEqual(
            found["state"]["docs"]["1"],
            {
                "body": {"n": 1.5, "m": 12345678901234567890},
                "parts": [{"a": 1}, [2], "x"],
            },
        )

    def test_a_json_number_that_a_float_cannot_hold_is_an_error(self):
        for body in (
            '{"n": 9007199254740993.0}',
            '{"n": 1e400}',
            '{"n": NaN}',
            '{"n": 1e9999999999999999999}',
            '{"n": 1e-9999999999999999999}',
        ):
            with self.subTest(body):
                if os.path.exists(self.db):
                    os.remove(self.db)
                with self.assertRaisesRegex(SnapshotError, "docs.1.body|is not"):
                    self.json_snapshot(body, "[]")

    def test_a_json_integer_longer_than_python_reads_is_an_error(self):
        digits = sys.get_int_max_str_digits() + 1
        with self.assertRaisesRegex(SnapshotError, f"integer of {digits} digits"):
            self.json_snapshot('{"n": -1' + "0" * (digits - 1) + "}", "[]")

    def test_a_json_string_with_a_lone_surrogate_is_an_error(self):
        with self.assertRaisesRegex(
            SnapshotError, r"^state\.docs\.1\.body\[0\] holds an unpaired surrogate"
        ):
            self.json_snapshot('["\\ud800"]', "[]")

    def test_a_query_is_one_statement(self):
        self.database()
        self.write_map("select 1 as id; delete from items")
        with self.assertRaisesRegex(SnapshotError, "one statement"):
            self.snapshot()
        self.assertEqual(self.count(), 2)

    def test_the_command_prints_the_snapshot_and_exits_2_without_a_file(self):
        self.database()
        self.write_map()
        done = vard("snapshot", self.model, "--map", self.map, "--sqlite", self.db)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), self.snapshot())
        missing = os.path.join(self.dir, "none.db")
        done = vard("snapshot", self.model, "--map", self.map, "--sqlite", missing)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("no such database file", done.stderr)
        both = ("--sqlite", self.db, "--db", "host=x")
        done = vard("snapshot", self.model, "--map", self.map, *both)
        self.assertEqual(done.returncode, 2)
        self.assertIn("not allowed with argument", done.stderr)


BOXES = """\
struct Ref:
    rule_id: text
    weight: decimal(6, 2)?
    extra: json?

entity Part:
    id: int identity
    n: int
    note: text?
    group size:
        w: int
        h: int

state parts: set[Part]

input Patch: partial Part[n, note]

entity Box:
    id: int identity
    rules: list[Ref]
    rows: list[list[int]]
    marks: set[set[text]]
    patches: list[Patch]
    sizes: list[Part.size]
    counts: list[int]
    meta: json?

state boxes: set[Box]
"""
BOX_COLUMNS = "id, rules, rows, marks, patches, sizes, counts, meta"
# The items of each field of a box, as JSON, in the order of BOX_COLUMNS after id.
WHOLE = {
    "rules": '[{"rule_id": "a", "weight": "1.50", "extra": {"k": [1]}}, {"rule_id": "b", "weight": 2}]',
    "rows": "[[1, 2], []]",
    "marks": '[["a", "b"], []]',
    "patches": '[{"n": 1, "absent": ["note"]}, {"note": "x"}]',
    "sizes": '[{"w": 1, "h": 2}]',
    "counts": "[1]",
}
EMPTY = dict.fromkeys(WHOLE, "[]")
# A value of a field that both readers refuse, with what the error says.
REFUSED = (
    ("rules", '["a"]', "rules\\[0\\] must be a table"),
    ("rules", '[{"rule_id": "a", "other": 1}]', "rules\\[0\\] has no field other"),
    ("rules", '[{"weight": 1}]', "rules\\[0\\].rule_id is required"),
    ("rows", '[["a"]]', "rows\\[0\\]\\[0\\] must be an integer"),
    ("rows", "[1]", "rows\\[0\\] must be a list"),
    ("patches", '[{"absent": ["n"]}]', "patches\\[0\\].n cannot be absent"),
    ("counts", "[{}]", "no snapshot form"),
)


def box_map(directory: str, query: str) -> str:
    path = os.path.join(directory, "map.toml")
    states = {
        "parts": "select 1 as id, 1 as n, null as note, 1 as w, 1 as h where false"
    }
    states["boxes"] = query
    Path(path).write_text(
        "".join(f"[states.{s}]\nquery = {json.dumps(q)}\n" for s, q in states.items())
    )
    return path


def boxes_of(fields: dict[str, str]) -> dict:
    return {"1": {name: json.loads(text) for name, text in fields.items()}}


class SqliteWholeItems(unittest.TestCase):
    """An item of a list or a set that is a struct, an input, a field group, a list,
    or a set is a JSON object or array of a SQLite file, and the check of the snapshot
    reads its fields and its items."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.model = os.path.join(tmp.name, "boxes.vard")
        Path(self.model).write_text(model_file(BOXES))
        self.db = os.path.join(tmp.name, "boxes.db")
        self.map = box_map(tmp.name, f"select {BOX_COLUMNS} from boxes")

    def snapshot(self, fields: dict[str, str]) -> dict:
        if os.path.exists(self.db):
            os.remove(self.db)
        with sqlite3.connect(self.db) as conn:
            conn.execute(f"create table boxes ({BOX_COLUMNS})")
            conn.execute(
                f"insert into boxes ({BOX_COLUMNS}) values (1, ?, ?, ?, ?, ?, ?, null)",
                [fields[name] for name in WHOLE],
            )
        conn.close()
        return db_snapshot.sqlite_snapshot(self.model, self.map, self.db)

    def test_an_item_is_a_table_or_a_list(self):
        found = self.snapshot(WHOLE)
        self.assertEqual(found["state"]["boxes"], boxes_of(WHOLE))
        self.assertEqual(found["state"]["parts"], {})

    def test_a_json_field_inside_an_item_keeps_a_fraction_and_a_null(self):
        rules = '[{"rule_id": "a", "extra": {"k": [1.5, null]}}]'
        found = self.snapshot(EMPTY | {"rules": rules})
        self.assertEqual(found["state"]["boxes"]["1"]["rules"], json.loads(rules))

    def test_a_value_inside_an_item_that_the_model_does_not_allow_is_an_error(self):
        cases = (
            *REFUSED,
            ("rules", '[{"rule_id": "a", "weight": 1.5}]', "weight must be a decimal"),
            ("rules", '[{"rule_id": null}]', "rule_id must be a string"),
            ("rules", '[{"rule_id": "a", "extra": null}]', "extra is null"),
            ("rules", '[{"rule_id": "a", "rule_id": "b"}]', "names 'rule_id' twice"),
            ("rules", "[null]", "rules\\[0\\]: the item has no snapshot form"),
            ("counts", "[[1]]", "counts\\[0\\]: the item has no snapshot form"),
            ("rules", "[1.5]", "rules\\[0\\]: a JSON number with a fraction"),
            ("rows", "[[1.5]]", "rows\\[0\\]\\[0\\] must be an integer"),
            ("rows", "[[null]]", "rows\\[0\\]\\[0\\] must be an integer"),
        )
        for name, text, message in cases:
            with (
                self.subTest(text),
                self.assertRaisesRegex(SnapshotError, "^state.boxes.1.*" + message),
            ):
                self.snapshot(EMPTY | {name: text})

    def test_the_command_prints_the_items(self):
        self.snapshot(WHOLE)
        done = vard("snapshot", self.model, "--map", self.map, "--sqlite", self.db)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["state"]["boxes"], boxes_of(WHOLE))


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class PostgresWholeItems(unittest.TestCase):
    """An item of a list or a set that is a struct, an input, or a field group is an
    object of a json or jsonb value, and one that is a list or a set is an array of
    such a value or of a Postgres array."""

    @classmethod
    def setUpClass(cls):
        cls.db = database("boxes")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.model = os.path.join(cls.tmp.name, "boxes.vard")
        Path(cls.model).write_text(model_file(BOXES))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def snapshot(self, fields: dict[str, str], **written: str) -> dict:
        """The snapshot of one box whose fields hold these JSON texts as jsonb values;
        `written` gives a column as the query writes it."""
        columns = {name: f"'{value}'::jsonb" for name, value in fields.items()}
        columns |= {"meta": "null::jsonb"} | written
        query = "select 1 as id, " + ", ".join(
            f"{value} as {name}" for name, value in columns.items()
        )
        return db_snapshot.snapshot(self.model, box_map(self.tmp.name, query), self.db)

    def test_an_item_is_a_table_or_a_list(self):
        found = self.snapshot(WHOLE)
        self.assertEqual(found["state"]["boxes"], boxes_of(WHOLE))

    def test_a_query_builds_an_item_from_columns(self):
        built = (
            "(select jsonb_agg(jsonb_strip_nulls(jsonb_build_object("
            "'rule_id', r.id, 'weight', r.weight::text))) from (values "
            "('a', 1.50::numeric), ('b', null)) as r(id, weight))"
        )
        found = self.snapshot(EMPTY, rules=built)
        self.assertEqual(
            found["state"]["boxes"]["1"]["rules"],
            [{"rule_id": "a", "weight": "1.50"}, {"rule_id": "b"}],
        )

    def test_a_list_of_lists_reads_from_an_array_of_two_dimensions(self):
        found = self.snapshot(EMPTY, rows="array[[1, 2], [3, 4]]")
        self.assertEqual(found["state"]["boxes"]["1"]["rows"], [[1, 2], [3, 4]])

    def test_a_json_value_reads_as_a_jsonb_value_does(self):
        query = "select 1 as id, " + ", ".join(
            f"'{value}'::json as {name}" for name, value in WHOLE.items()
        )
        path = box_map(self.tmp.name, query + ", null::json as meta")
        found = db_snapshot.snapshot(self.model, path, self.db)
        self.assertEqual(found["state"]["boxes"], boxes_of(WHOLE))

    def test_a_value_inside_an_item_without_an_exact_form_is_an_error(self):
        cases = (
            *REFUSED,
            ("rules", '[{"rule_id": "a", "weight": 1.5}]', "weight: a float is not"),
            ("rules", '[{"rule_id": null}]', "rules\\[0\\].rule_id is a JSON null"),
            ("rules", '[{"rule_id": "a", "extra": {"k": null}}]', "extra.k is a JSON"),
            ("rules", '[{"rule_id": "a", "extra": {"k": 1.5}}]', "a float is not"),
            ("rules", "[null]", "a list item is NULL"),
            ("counts", "[[1]]", "counts\\[0\\] must be an integer"),
            ("rows", "[[1.5]]", "rows\\[0\\]\\[0\\]: a float is not exact"),
            ("rows", "[[null]]", "rows\\[0\\]: a list item is NULL"),
        )
        for name, text, message in cases:
            with (
                self.subTest(text),
                self.assertRaisesRegex(SnapshotError, "^state.boxes.1.*" + message),
            ):
                self.snapshot(EMPTY | {name: text})

    def test_an_object_that_names_a_member_twice_is_an_error(self):
        query = "select 1 as id, " + ", ".join(
            f"'{value}'::json as {name}"
            for name, value in (
                EMPTY | {"rules": '[{"rule_id": "a", "rule_id": "b"}]'}
            ).items()
        )
        path = box_map(self.tmp.name, query + ", null::json as meta")
        with self.assertRaisesRegex(
            SnapshotError, "^the query of boxes: the JSON object names 'rule_id' twice"
        ):
            db_snapshot.snapshot(self.model, path, self.db)

    def test_an_object_in_a_json_field_still_has_no_form(self):
        with self.assertRaisesRegex(SnapshotError, "meta: .* has no snapshot form"):
            self.snapshot(EMPTY, meta="""'{"a": 1}'::jsonb""")


# A record that stores a struct and an input, and the struct and the input as the
# snapshot gives them: a table of their fields, each field with a default left out.
STORED_MODEL = """\
struct Size:
    w: int
    h: int = 1
    d: decimal(4, 1) = 0
    tags: list[text] = []

entity Part:
    id: int identity
    n: int
    note: text?

input PartIn: Part[n, note]

entity Box:
    id: int identity
    size: Size
    part: PartIn?

state boxes: set[Box]
state parts: set[Part]
"""
STORED_BOX = {"size": {"w": 2, "d": "1.5", "tags": ["a"]}, "part": {"n": 3}}
STORED_SNAPSHOT = {"boxes": {"1": STORED_BOX}, "parts": {}}


class StoredStructs(unittest.TestCase):
    """A stored field that holds a struct or an input is a JSON object: TEXT that
    holds one in a SQLite file, and a json or jsonb value of Postgres."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.model = os.path.join(tmp.name, "boxes.vard")
        Path(self.model).write_text(model_file(STORED_MODEL))

    def mapped(self, boxes: str) -> str:
        path = os.path.join(self.dir, "map.toml")
        parts = "select 1 as id, 1 as n, null as note where false"
        Path(path).write_text(
            f"[states.boxes]\nquery = {json.dumps(boxes)}\n"
            f"[states.parts]\nquery = {json.dumps(parts)}\n"
        )
        return path

    def sqlite(self, size: str, part: str | None) -> dict:
        db = os.path.join(self.dir, "boxes.db")
        if os.path.exists(db):
            os.remove(db)
        with sqlite3.connect(db) as conn:
            conn.execute("create table boxes (id integer, size text, part text)")
            conn.execute("insert into boxes values (1, ?, ?)", [size, part])
        conn.close()
        path = self.mapped("select id, size, part from boxes")
        return db_snapshot.sqlite_snapshot(self.model, path, db)

    def test_a_sqlite_file_gives_a_struct_as_a_json_object(self):
        found = self.sqlite(json.dumps(STORED_BOX["size"]), '{"n": 3}')
        self.assertEqual(found["state"], STORED_SNAPSHOT)

    def test_a_sqlite_file_gives_an_absent_optional_input_as_null(self):
        found = self.sqlite('{"w": 2}', None)
        self.assertEqual(found["state"]["boxes"], {"1": {"size": {"w": 2}}})

    def test_a_struct_that_is_no_object_or_does_not_fit_is_an_error(self):
        for size, message in (
            ("[2]", "state.boxes.1.size: a struct is a JSON object"),
            ('{"w": 2, "q": 1}', "size has no field q"),
            ('{"w": 2.5}', "a JSON number with a fraction|must be an integer"),
            ('{"h": 2}', "size.w is required"),
        ):
            with (
                self.subTest(size=size),
                self.assertRaisesRegex(SnapshotError, message),
            ):
                self.sqlite(size, None)

    @unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
    def test_postgres_gives_a_struct_as_a_jsonb_object(self):
        db = database("stored")
        size = json.dumps(STORED_BOX["size"])
        query = f"select 1 as id, '{size}'::jsonb as size, '{{\"n\": 3}}'::json as part"
        found = db_snapshot.snapshot(self.model, self.mapped(query), db)
        self.assertEqual(found["state"], STORED_SNAPSHOT)
        query = "select 1 as id, '{\"w\": 1.5}'::jsonb as size, null::jsonb as part"
        with self.assertRaisesRegex(SnapshotError, "a float is not exact"):
            db_snapshot.snapshot(self.model, self.mapped(query), db)


CARRYING_MODEL = """\
enum Plan:
    free
    paid:
        seats: int

entity Account:
    id: int identity
    plan: Plan

state accounts: set[Account]
"""


class CarryingEnums(unittest.TestCase):
    """A value of an enum whose values carry fields: a value without fields is its name, and a value with fields is a JSON object of one member, TEXT that holds one in a SQLite file, and a json or jsonb value of Postgres."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.model = os.path.join(tmp.name, "accounts.vard")
        Path(self.model).write_text(model_file(CARRYING_MODEL))

    def mapped(self, query: str) -> str:
        path = os.path.join(self.dir, "map.toml")
        Path(path).write_text(f"[states.accounts]\nquery = {json.dumps(query)}\n")
        return path

    def sqlite(self, *plans: str) -> dict:
        db = os.path.join(self.dir, "accounts.db")
        if os.path.exists(db):
            os.remove(db)
        with sqlite3.connect(db) as conn:
            conn.execute("create table accounts (id integer, plan text)")
            for n, plan in enumerate(plans, 1):
                conn.execute("insert into accounts values (?, ?)", [n, plan])
        conn.close()
        path = self.mapped("select id, plan from accounts")
        return db_snapshot.sqlite_snapshot(self.model, path, db)

    def test_a_sqlite_file_gives_a_name_or_a_json_object(self):
        found = self.sqlite("free", '{"paid": {"seats": 2}}')
        self.assertEqual(
            found["state"]["accounts"],
            {"1": {"plan": "free"}, "2": {"plan": {"paid": {"seats": 2}}}},
        )

    def test_json_whitespace_before_the_object_is_allowed(self):
        found = self.sqlite('  {"paid": {"seats": 2}}')
        self.assertEqual(
            found["state"]["accounts"]["1"]["plan"], {"paid": {"seats": 2}}
        )

    def test_a_list_of_values_with_fields_is_a_json_array(self):
        Path(self.model).write_text(
            model_file(CARRYING_MODEL.replace("plan: Plan", "plan: list[Plan]"))
        )
        found = self.sqlite('["free", {"paid": {"seats": 2}}]')
        self.assertEqual(
            found["state"]["accounts"]["1"]["plan"], ["free", {"paid": {"seats": 2}}]
        )

    def test_a_value_that_names_no_value_with_fields_is_an_error(self):
        for plan, message in (
            ("paid", "'paid' carries fields"),
            ('{"free": {}}', "'free' is not a value of Plan that carries fields"),
            ('{"paid": {"seats": 2}, "free": {}}', "an object of one member"),
            ('{"paid": {"n": 2}}', "has no field n"),
        ):
            with (
                self.subTest(plan=plan),
                self.assertRaisesRegex(SnapshotError, message),
            ):
                self.sqlite(plan)

    @unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
    def test_postgres_gives_a_name_or_a_jsonb_object(self):
        db = database("carrying")
        query = """select 1 as id, '"free"'::jsonb as plan union all select 2, '{"paid": {"seats": 2}}'::jsonb"""
        found = db_snapshot.snapshot(self.model, self.mapped(query), db)
        self.assertEqual(
            found["state"]["accounts"],
            {"1": {"plan": "free"}, "2": {"plan": {"paid": {"seats": 2}}}},
        )

    @unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
    def test_postgres_gives_a_list_of_values_with_fields(self):
        Path(self.model).write_text(
            model_file(CARRYING_MODEL.replace("plan: Plan", "plan: list[Plan]"))
        )
        db = database("carrying_list")
        query = """select 1 as id, '["free", {"paid": {"seats": 2}}]'::jsonb as plan"""
        found = db_snapshot.snapshot(self.model, self.mapped(query), db)
        self.assertEqual(
            found["state"]["accounts"]["1"]["plan"], ["free", {"paid": {"seats": 2}}]
        )


NOTES = """\
describe Notes

codes:
    not_permitted  blocked
    note_missing   blocked

contract notes
    actors: staff
    default deny: not_permitted
    events: reprice

entity Note:
    id: int identity
    title: text
    price: decimal(15, 2)
    seen: timestamp

state notes: set[Note]

event reprice(id: int, price: decimal(15, 2)) by staff:
    requires:
        exists before.notes[id]  else note_missing
    ensures:
        after.notes[id] == before.notes[id] with (price: price)

let first = Note(id: 1, title: "First", price: 12.50, seen: "2026-11-01T09:00:00Z")
let second = Note(id: 2, title: "Second", price: 3.00, seen: "2026-11-02T09:00:00Z")

scenario "Repricing a note changes only its price":
    given notes == {first, second}
    when reprice(id: 1, price: 20.00) by staff
    then after.notes[1] == first with (price: 20.00)
    never after.notes[2].price == 9.99
    refused note_missing if id == 9
"""


# The two commands of `[drive]`, over the database that the PG environment variables name.
NOTES_COMMANDS = """\
import json
import sys

import psycopg

given = json.load(sys.stdin)
with psycopg.connect("") as conn:
    if sys.argv[1] == "load":
        conn.execute("drop table if exists notes")
        conn.execute(
            "create table notes (id int primary key, title text not null, "
            "price numeric(15, 2) not null, seen timestamptz not null)"
        )
        for ident, note in given["state"]["notes"].items():
            conn.execute(
                "insert into notes values (%s, %s, %s, %s)",
                (int(ident), note["title"], note["price"], note["seen"]),
            )
    else:
        args = given["attempt"]["args"]
        done = conn.execute(
            "update notes set price = %s where id = %s", (args["price"], args["id"])
        )
        answer = {"response": {}} if done.rowcount else {"refused": "note_missing"}
        json.dump(answer, sys.stdout)
"""


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class Drive(unittest.TestCase):
    """`vard drive` without `sqlite` in `[drive]` reads the state from the Postgres
    database that the PG environment variables name (vard.drive)."""

    def drive(self, commands: str = NOTES_COMMANDS) -> subprocess.CompletedProcess:
        assert cluster is not None
        database("drive")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        program = json.dumps(sys.executable)
        Path(tmp.name, "vard.toml").write_text(
            f'[drive]\nmap = "state.toml"\nload = [{program}, "commands.py", "load"]\n'
            f'send = [{program}, "commands.py", "send"]\n'
        )
        Path(tmp.name, "state.toml").write_text(
            '[states.notes]\nquery = "select id, title, price, seen from notes"\n'
        )
        Path(tmp.name, "notes.vard").write_text(NOTES)
        Path(tmp.name, "commands.py").write_text(commands)
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT / "src"),
            "PGHOST": cluster.name,
            "PGUSER": "vard",
            "PGDATABASE": "drive",
        }
        return subprocess.run(
            [sys.executable, "-m", "vard.cli", "drive", "notes.vard"],
            check=False,
            capture_output=True,
            text=True,
            cwd=tmp.name,
            env=env,
        )

    def test_a_conforming_implementation_passes(self):
        # The server's time zone is not UTC, so the state read spells a moment in
        # another way than the scenario does.
        done = self.drive()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # The correct case, the `never` line, and the `refused` line.
        self.assertIn("1 of 1 scenarios pass; 3 of 3 lines pass", done.stdout)

    def test_an_implementation_with_a_fault_fails(self):
        done = self.drive(NOTES_COMMANDS.replace(" where id = %s", " where id <> %s"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("failed: does not conform: admitted; mismatch at", done.stdout)


ENTRIES = """\
enum Kind:
    note
    task

entity Person:
    name: text(8) identity

entity Entry:
    seq: int identity
    at: timestamp
    kind: Kind
    title: text(12)
    body: text?
    due: date?
    cost: decimal(6, 2)?
    done: bool
    owner: Person?

state people: set[Person]

state entries: set[Entry]
    invariant:
        all e in entries:
            e.seq >= 1
            when e.kind == "task":
                exists e.due
"""


ENTRY = "insert into entries (seq, at, kind, title, done) values"


KEYS = """\
enum Kind:
    note
    task

entity ByInt:
    id: int identity

entity ByText:
    id: text(4) identity

entity ByEnum:
    id: Kind identity

entity ByDecimal:
    id: decimal(6, 2) identity

entity ByDate:
    id: date identity

entity ByMoment:
    id: timestamp identity

entity ByRecord:
    id: ByText identity
    other: ByInt?

entity ByPair:
    flag: bool identity
    day: date identity

state ints: set[ByInt]
state texts: set[ByText]
state enums: set[ByEnum]
state decimals: set[ByDecimal]
state dates: set[ByDate]
state moments: set[ByMoment]
state pairs: set[ByPair]

state records: set[ByRecord]
    invariant:
        all r in records:
            r.id in texts
"""


# An identity that refers to a record of another entity holds the identity of that
# record: a badge is keyed by the integer of its owner, and an offer by the decimal of
# its price.
CHAINS = """\
entity Owner:
    id: int identity
    n: int

entity Badge:
    owner: Owner identity

entity Pin:
    badge: Badge identity

entity Price:
    amount: decimal(6, 2) identity

entity Offer:
    price: Price identity

entity Tag:
    id: int identity
    badge: Badge
    offer: Offer

state owners: set[Owner]
state badges: set[Badge]
state prices: set[Price]

state pins: set[Pin]
    invariant:
        all p in pins:
            p.badge in badges

state offers: set[Offer]
    invariant:
        all o in offers:
            o.price in prices

state tags: set[Tag]
    invariant:
        all t in tags:
            t.badge.owner.n > 0
            t.offer in offers
"""


class GeneratedTables(unittest.TestCase):
    """A database with the tables that `vard generate tables` writes for the model in
    `source`, and a map that reads each state with `select *`."""

    source = ""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = os.path.join(tmp.name, "model.vard")
        Path(self.model).write_text(model_file(self.source))
        Path(tmp.name, "vard.toml").write_text(
            '[plugins.tables]\nmodel = "model.vard"\nout = "tables.sql"\n'
        )
        written = vard("generate", "tables", cwd=tmp.name)
        self.assertEqual(written.returncode, 0, written.stderr)
        self.db = database("tables")
        self.write(Path(tmp.name, "tables.sql").read_text())
        self.map = os.path.join(tmp.name, "map.toml")
        states = re.findall(r"^state (\w+)", self.source, re.MULTILINE)
        Path(self.map).write_text(
            "".join(
                f'[states.{state}]\nquery = "select * from {state}"\n'
                for state in states
            )
        )

    def write(self, statements: str) -> None:
        with psycopg.connect(self.db, autocommit=True) as conn:
            conn.execute(cast(LiteralString, statements))

    def snapshot(self) -> subprocess.CompletedProcess:
        return vard("snapshot", self.model, "--map", self.map, "--db", self.db)

    def decide(self) -> subprocess.CompletedProcess:
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        return vard("decide", self.model, "-", "--state", "--json", stdin=read.stdout)


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class Tables(GeneratedTables):
    """The tables that `vard generate tables` writes hold a model's records:
    `vard snapshot` reads each with `select *`, and `vard decide --state` checks the state
    (plugins/tables)."""

    source = ENTRIES

    def test_the_records_read_back_and_the_state_is_valid(self):
        self.write(
            "insert into people values ('ann');"
            "insert into entries values"
            " (1, '2026-11-10 09:00:00+00', 'note', 'Hello', null, null, null,"
            " false, null),"
            " (2, '2026-11-10 09:05:00.123456+00', 'task', 'Pay the rent', 'In cash',"
            " '2026-12-01', 1234.50, true, 'ann')"
        )
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(
            json.loads(read.stdout),
            {
                "state": {
                    "people": {"ann": {}},
                    "entries": {
                        "1": {
                            "at": "2026-11-10T09:00:00+00:00",
                            "kind": "note",
                            "title": "Hello",
                            "done": False,
                        },
                        "2": {
                            "at": "2026-11-10T09:05:00.123456+00:00",
                            "kind": "task",
                            "title": "Pay the rent",
                            "body": "In cash",
                            "due": "2026-12-01",
                            "cost": "1234.50",
                            "done": True,
                            "owner": "ann",
                        },
                    },
                }
            },
        )
        done = self.decide()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_tables_do_not_state_an_invariant_and_vard_decide_checks_it(self):
        # A task without its date is a row that the table holds.
        self.write(f"{ENTRY} (1, '2026-11-10 09:00:00+00', 'task', 'Pay', false)")
        done = self.decide()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "mismatch")

    def test_a_table_refuses_a_value_that_its_fields_type_does_not_hold(self):
        at = "'2026-11-10 09:00:00+00'"
        cases = {
            "a required field without a value": (
                f"{ENTRY} (1, {at}, 'note', null, false)",
                psycopg.errors.NotNullViolation,
            ),
            "a value that the enum does not list": (
                f"{ENTRY} (1, {at}, 'memo', 'Hello', false)",
                psycopg.errors.CheckViolation,
            ),
            "a text longer than its bound": (
                f"{ENTRY} (1, {at}, 'note', 'Pay the rents', false)",
                psycopg.errors.StringDataRightTruncation,
            ),
            "an int beyond 32 bits": (
                f"{ENTRY} (2147483648, {at}, 'note', 'Hello', false)",
                psycopg.errors.NumericValueOutOfRange,
            ),
            "a decimal with more digits than its type has": (
                (
                    "insert into entries (seq, at, kind, title, done, cost) values"
                    f" (1, {at}, 'note', 'Hello', false, 12345.00)"
                ),
                psycopg.errors.NumericValueOutOfRange,
            ),
            "a second record of one identity": (
                (
                    f"{ENTRY} (1, {at}, 'note', 'Hello', false),"
                    f" (1, {at}, 'note', 'Again', false)"
                ),
                psycopg.errors.UniqueViolation,
            ),
        }
        for name, (statement, error) in cases.items():
            with self.subTest(name), self.assertRaises(error):
                self.write(statement)

    def test_a_reference_is_no_foreign_key(self):
        # The model admits an owner that names no person: no invariant refuses it.
        self.write(
            "insert into entries (seq, at, kind, title, done, owner) values"
            " (1, '2026-11-10 09:00:00+00', 'note', 'Hello', false, 'bob')"
        )
        done = self.decide()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_column_holds_values_that_a_snapshot_refuses(self):
        at = "'2026-11-10 09:00:00+00'"
        cases = {
            "the NaN of a numeric": (
                (
                    f"insert into entries (seq, at, kind, title, done, cost) values"
                    f" (1, {at}, 'note', 'Hello', false, 'NaN')"
                ),
                "state.entries.1.cost: NaN is not a number",
            ),
            "the infinity of a date": (
                (
                    f"insert into entries (seq, at, kind, title, done, due) values"
                    f" (1, {at}, 'note', 'Hello', false, 'infinity')"
                ),
                "date too large",
            ),
            "the infinity of a timestamp": (
                f"{ENTRY} (1, 'infinity', 'note', 'Hello', false)",
                "timestamp too large",
            ),
        }
        for name, (statement, message) in cases.items():
            with self.subTest(name):
                self.write(f"delete from entries; {statement}")
                read = self.snapshot()
                self.assertEqual(read.returncode, 2, read.stdout)
                self.assertIn(message, read.stderr)

    def test_a_text_holds_a_tab_and_a_line_break(self):
        self.write(
            "insert into entries (seq, at, kind, title, done, body) values"
            " (1, '2026-11-10 09:00:00+00', 'note', 'Hello', false,"
            " E'two\\nlines\\tand a tab')"
        )
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        entry = json.loads(read.stdout)["state"]["entries"]["1"]
        self.assertEqual(entry["body"], "two\nlines\tand a tab")
        done = self.decide()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_postgres_fits_a_written_value_to_its_column(self):
        self.write(
            "insert into entries (seq, at, kind, title, done, cost) values"
            " (1, '2026-11-10 09:00:00.1234567+00', 'note', 'Pay the rent    ',"
            " false, 12.345)"
        )
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(
            json.loads(read.stdout)["state"]["entries"]["1"],
            {
                "at": "2026-11-10T09:00:00.123457+00:00",
                "kind": "note",
                "title": "Pay the rent",
                "cost": "12.35",
                "done": False,
            },
        )


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class TableKeys(GeneratedTables):
    """A state reads back from its table whatever the type of its identity."""

    source = KEYS

    def test_each_kind_of_identity_reads_back(self):
        self.write(
            "insert into ints values (1);"
            "insert into texts values ('abcd');"
            "insert into enums values ('task');"
            "insert into decimals values (12.50);"
            "insert into dates values ('2026-11-10');"
            "insert into moments values ('2026-11-10 09:00:00.5+00');"
            "insert into pairs values (true, '2026-11-10');"
            "insert into records values ('abcd', 1)"
        )
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(
            json.loads(read.stdout),
            {
                "state": {
                    "ints": {"1": {}},
                    "texts": {"abcd": {}},
                    "enums": {"task": {}},
                    "decimals": {"12.50": {}},
                    "dates": {"2026-11-10": {}},
                    "moments": {"2026-11-10T09:00:00.500000+00:00": {}},
                    "pairs": [{"flag": True, "day": "2026-11-10"}],
                    "records": {"abcd": {"other": 1}},
                }
            },
        )
        done = self.decide()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_identity_that_is_a_reference_reads_as_one(self):
        # The record's key names no record of texts, which the invariant requires.
        self.write("insert into records values ('abcd', null)")
        done = self.decide()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "mismatch")


@unittest.skipUnless(HAS_POSTGRES, "initdb and pg_ctl are not on PATH")
class TableChains(GeneratedTables):
    """A state reads back from its table where its identity refers to a record whose
    identity is not a text, and so does a reference to a record of such a state."""

    source = CHAINS

    def setUp(self):
        super().setUp()
        self.write(
            "insert into owners values (1, 5);"
            "insert into badges values (1);"
            "insert into pins values (1);"
            "insert into prices values (12.50);"
            "insert into offers values (12.50)"
        )

    def test_the_records_and_the_references_read_back(self):
        self.write("insert into tags values (10, 1, 12.50)")
        read = self.snapshot()
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(
            json.loads(read.stdout),
            {
                "state": {
                    "owners": {"1": {"n": 5}},
                    "badges": {"1": {}},
                    "prices": {"12.50": {}},
                    "pins": {"1": {}},
                    "offers": {"12.50": {}},
                    "tags": {"10": {"badge": 1, "offer": "12.50"}},
                }
            },
        )
        done = self.decide()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_reference_that_names_no_badge_breaks_the_invariant(self):
        self.write("insert into tags values (10, 2, 12.50)")
        done = self.decide()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "mismatch")

    def test_a_reference_that_names_no_offer_breaks_the_invariant(self):
        self.write("insert into tags values (10, 1, 9.00)")
        done = self.decide()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["decision"], "mismatch")
