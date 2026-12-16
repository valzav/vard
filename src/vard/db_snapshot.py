"""Read the state of an application model from a host's Postgres or SQLite database.

A host adapter builds the snapshots that `vard decide` and `vard verify` check from a
running implementation. This module reads the state: it runs the host's queries
and returns a snapshot of a loaded state, {"state": ...} (vard.app_snapshot), which
`vard decide --state` checks against the model's invariants.

The host's map is a TOML file with one query for each state of the model:

    [states.products]
    query = "select p.id, p.name, s.name as supplier_name, ... from products p join ..."

Each row of a query is one record of the state. It has one column for the state's
identity and one for each field that a record stores, each named as the model
names it, and no other column. A field that the host does not store is a NULL
column, such as `null as note`, so a field added to the model fails the
query's check until the host decides how to read it. The host writes the joins,
renames, and casts that its schema needs, so its database need not match the
model table for table.

Each value takes the form of a snapshot value:

- a NULL leaves the field out, as an absent optional field;
- a numeric is decimal text without an exponent, such as "25000.00";
- a date is "YYYY-MM-DD", and a timestamp with a time zone is ISO 8601 in UTC;
- an array is a list of its items, except one that psycopg reads as one text, such
  as an array of an enum: that is a text, which a field that needs a list refuses,
  so cast it in the query, such as `deal_for::text[]`;
- a boolean, an integer, and a text are kept as they are;
- a json or jsonb value takes the form of the value that psycopg decodes from it: a
  JSON array is a list whose items take these forms in turn, a JSON string,
  integer, and boolean are kept, and a JSON null that is the whole value leaves the
  field out;
- a JSON object is a table of its members, each in these forms, where the field is
  a struct, an input, or an enum whose values carry fields, or a list or a set whose
  items are structs, inputs, field groups, such enums, lists, or sets: a struct or an
  input, and an item that is a struct, an input, or a field group, is such a table,
  and a value of such an enum is a table of one entry.

Every other value is an error, so that no value reaches the snapshot inexactly.
Examples are a float, which is not exact, and a JSON number with a fraction; a
timestamp without a time zone; a NULL item of an array, and a JSON null inside a
JSON array or a JSON object; a JSON object in any other field, which has no
snapshot form; and a JSON object that names a member twice. Cast such a value in the
query where a cast gives it a form, such as `price::numeric` for a float. The
snapshot is then checked against the model, so a value that the model does not
allow, such as an enum value it does not list, is an error too, with the record and
the field that hold it.

The queries run in one read-only transaction at the repeatable-read level. The
states therefore come from one moment of the database, and the adapter never
writes. Each query is one statement, sent as a prepared statement, so a query
cannot end the transaction and write after it, as `select ...; commit; update ...`
would. The connection string is libpq's; an empty one reads the PG environment
variables, such as PGHOST and PGDATABASE, which keep a password off the command
line.

SQLite has no boolean, date, decimal, or array type, so a value of a SQLite
database takes its form from the model's type of the field that holds it:

- a bool is the INTEGER 0 or 1;
- a date, a timestamp, an enum value, and a text are TEXT, which the check of the
  snapshot reads as the model's type does;
- a decimal is TEXT in decimal notation or an INTEGER;
- a list, a set, a struct, an input, and a json value are TEXT that holds JSON, each
  item in the form of a value of the item's type: a struct or an input, and an item
  that is a struct, an input, or a field group, is a JSON object, and an item that
  is a list or a set is a JSON array;
- a value of an enum whose values carry fields is TEXT: the name of a value without
  fields, or a JSON object of one entry, which names a value and holds its fields;
- a REAL is an error, because it is not exact, and so is a BLOB.

The file opens read-only, and the queries run in one transaction, so the states come
from one moment of the database. sqlite3 runs one statement per query.
"""

from __future__ import annotations

import datetime
import decimal
import json
import math
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from typing import LiteralString, cast

import psycopg
from psycopg.types.json import set_json_loads

from vard import app_snapshot, application, planned, times, toml_reader
from vard.schema import STORED, WHOLE, Schema, Sort
from vard.snapshot import SnapshotError

Convert = Callable[[object, Sort, str], object]


def snapshot(model_path: str, map_path: str, conninfo: str = "") -> dict:
    """The snapshot of the state that the host's Postgres database holds now."""
    schema = _schema(model_path)
    return postgres_state(schema, read_map(schema, map_path), conninfo)


def postgres_state(schema: Schema, queries: dict[str, str], conninfo: str = "") -> dict:
    """The snapshot of the state that the queries read from a Postgres database."""
    try:
        with psycopg.connect(conninfo) as conn:
            conn.read_only = True
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            # psycopg reads json and jsonb values as it fetches the rows.
            set_json_loads(_pg_json, conn)
            with conn.transaction():
                results = {}
                for name, query in queries.items():
                    # The host wrote the query; it is not built from data. A
                    # prepared statement holds one statement only.
                    cur = conn.execute(cast(LiteralString, query), prepare=True)
                    if cur.description is None:
                        raise SnapshotError(f"the query of {name} returns no rows")
                    columns = [c.name for c in cur.description]
                    try:
                        rows = cur.fetchall()
                    except SnapshotError as e:
                        raise SnapshotError(f"the query of {name}: {e}") from None
                    results[name] = (columns, rows)
    except psycopg.Error as e:
        raise SnapshotError(f"the database: {e}") from None
    return to_snapshot(schema, results, _pg_value)


def sqlite_snapshot(model_path: str, map_path: str, path: str) -> dict:
    """The snapshot of the state that the host's SQLite database file holds now."""
    schema = _schema(model_path)
    return sqlite_state(schema, read_map(schema, map_path), path)


def sqlite_state(schema: Schema, queries: dict[str, str], path: str) -> dict:
    """The snapshot of the state that the queries read from a SQLite database file."""
    if not Path(path).is_file():
        raise SnapshotError(f"{path}: no such database file")
    try:
        # mode=ro opens the file read-only; without a transaction of its own,
        # sqlite3 starts none, so BEGIN holds one moment for every query.
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            # mode=ro covers only this file: ATTACH would create another one.
            conn.set_authorizer(_reads_only)
            conn.execute("BEGIN")
            results = {}
            for name, query in queries.items():
                try:
                    cur = conn.execute(query)
                except sqlite3.Error as e:
                    raise SnapshotError(f"the query of {name}: {e}") from None
                if cur.description is None:
                    raise SnapshotError(f"the query of {name} returns no rows")
                columns = [c[0] for c in cur.description]
                results[name] = (columns, cur.fetchall())
            conn.execute("ROLLBACK")
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise SnapshotError(f"the database: {e}") from None
    return to_snapshot(schema, results, _sqlite_value)


def _schema(model_path: str) -> Schema:
    try:
        # The implementation holds the states and the fields of the built model
        # (docs/language-reference.md §10.6).
        return Schema(planned.model_of(application.load(model_path)))
    except OSError as e:
        raise SnapshotError(f"{model_path}: {e.strerror}") from None


def read_map(schema: Schema, path: str, shared: bool = False) -> dict[str, str]:
    """The query of each state of the model, from the host's map. A shared map serves
    several models, so it may name a state that this model does not hold."""
    try:
        with open(path, "rb") as f:
            mapping = toml_reader.load(f)
    except (OSError, ValueError) as e:
        raise SnapshotError(f"{path}: {e}") from None
    unknown = set(mapping) - {"states"}
    if unknown:
        raise SnapshotError(f"{path} has no {', '.join(sorted(unknown))}")
    states = mapping.get("states", {})
    if not isinstance(states, dict):
        raise SnapshotError(f"{path}: states must be a table")
    unknown = set(states) - set(schema.states)
    if unknown and not shared:
        raise SnapshotError(
            f"{path}: the model has no state {', '.join(sorted(unknown))}"
        )
    queries = {}
    for name in schema.states:
        entry = states.get(name)
        if not isinstance(entry, dict) or set(entry) != {"query"}:
            raise SnapshotError(
                f"{path}: states.{name} must give the state's query, and only it; "
                "a snapshot holds every state"
            )
        if not isinstance(entry["query"], str):
            raise SnapshotError(f"{path}: states.{name}.query must be text")
        queries[name] = entry["query"]
    return queries


def to_snapshot(
    schema: Schema,
    results: dict[str, tuple[list[str], list[tuple]]],
    convert: Convert,
) -> dict:
    """The snapshot of the rows that each state's query returned, checked against
    the model. `convert` gives a database value the form of a snapshot value of a
    field's sort."""
    state = {}
    for name, (columns, rows) in results.items():
        info = schema.states[name]
        sorts = {f: fi.sort for f, fi in schema.stored(info).items()}
        if not info.composite:
            sorts[info.identity.name] = schema.sort(info.identity.type)
        if len(set(columns)) != len(columns):
            raise SnapshotError(f"the query of {name} names a column twice")
        expected = set(schema.field_names(info))
        if set(columns) != expected:
            missing = sorted(expected - set(columns))
            extra = sorted(set(columns) - expected)
            parts = [f"lacks {', '.join(missing)}"] if missing else []
            parts += (
                [f"names {', '.join(extra)}, which {name} does not store"]
                if extra
                else []
            )
            raise SnapshotError(f"the query of {name} {'; '.join(parts)}")
        records: dict[str, dict] = {}
        listed: list[dict] = []
        for position, row in enumerate(rows):
            values = dict(zip(columns, row, strict=True))
            if info.composite:
                where = f"state.{name}[{position}]"
                listed.append(_record(values, sorts, convert, where))
                continue
            identity = info.identity.name
            key = values.pop(identity)
            if key is None:
                raise SnapshotError(f"the query of {name} returns a NULL {identity}")
            ident = str(convert(key, sorts[identity], f"state.{name}.{identity}"))
            if ident in records:
                raise SnapshotError(
                    f"the query of {name} returns {identity} {ident} twice"
                )
            records[ident] = _record(values, sorts, convert, f"state.{name}.{ident}")
        # A key of several fields has no one name, so its records are a list.
        state[name] = listed if info.composite else records
    found = {"state": state}
    # The host values of the check are not read here; `vard decide --state` asks for
    # the ones it reads.
    app_snapshot.state_to_relations(schema, found, {})
    return found


def _record(values: dict, sorts: dict, convert: Convert, where: str) -> dict:
    """A row's values in the form of a snapshot record; NULL is an absent field."""
    return {
        column: convert(value, sorts[column], f"{where}.{column}")
        for column, value in values.items()
        if value is not None
    }


def _pg_value(value, sort: Sort, where: str):
    """A Postgres value in the form of a snapshot value: psycopg reads each column
    as a Python value of its type, so the value alone decides the form. Only a JSON
    object needs the sort: a snapshot holds a table as a stored struct or input, as a
    value of an enum whose values carry fields, as an item of a list or a set, and
    inside such a value."""
    tables = (
        sort.kind in STORED
        or bool(sort.carrying)
        or (
            sort.kind in ("list", "set")
            and sort.item is not None
            and (sort.item.kind in WHOLE or bool(sort.item.carrying))
        )
    )
    return _value(value, where, tables)


def _value(value, where: str, tables: bool = False):
    """A Postgres value in the form of a snapshot value. `tables` says that the
    field's items may be tables."""
    match value:
        case bool() | int() | str():
            return value
        case decimal.Decimal():
            if not value.is_finite():
                raise SnapshotError(f"{where}: {value} is not a number")
            return format(value, "f")
        case datetime.datetime():
            if value.tzinfo is None:
                raise SnapshotError(
                    f"{where}: a timestamp without a time zone; "
                    "give it one in the query, such as AT TIME ZONE 'UTC'"
                )
            try:
                return value.astimezone(datetime.UTC).isoformat()
            except OverflowError:
                raise SnapshotError(
                    f"{where}: {value.isoformat()} {times.BEYOND}"
                ) from None
        case datetime.date():
            return value.isoformat()
        case list():
            if any(item is None for item in value):
                raise SnapshotError(f"{where}: a list item is NULL")
            return [
                _value(item, f"{where}[{i}]", tables) for i, item in enumerate(value)
            ]
        case dict() if tables:
            for key, member in value.items():
                if member is None:
                    raise SnapshotError(
                        f"{where}.{key} is a JSON null; leave an absent field out"
                    )
            return {
                key: _value(member, f"{where}.{key}", tables)
                for key, member in value.items()
            }
        case float():
            raise SnapshotError(
                f"{where}: a float is not exact; cast it to numeric in the query"
            )
    raise SnapshotError(
        f"{where}: the database value {value!r} has no snapshot form; "
        "cast it in the query"
    )


# The actions of a statement that only reads; the authorizer refuses every other.
_READS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
    sqlite3.SQLITE_TRANSACTION,
}


def _reads_only(action: int, name: str | None, value: str | None, *_) -> int:
    if action in _READS:
        return sqlite3.SQLITE_OK
    # FTS5 asks `PRAGMA data_version` whether the file changed; the pragma only reads.
    if action == sqlite3.SQLITE_PRAGMA and name == "data_version" and value is None:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def exact_json(text: str, where: str):
    """The value of JSON text, whose numbers keep their exact values, and whose
    objects name each key once: a parser would keep only the last of two."""

    def number(written: str) -> float:
        found = float(written)
        try:
            exact = decimal.Decimal(repr(found)) == decimal.Decimal(written)
        except decimal.InvalidOperation:
            # The exponent is beyond what a decimal holds, and so beyond a float.
            exact = False
        if not math.isfinite(found) or not exact:
            raise SnapshotError(f"{where}: the JSON number {written} is not exact")
        return found

    def integer(written: str) -> int:
        try:
            return _json_integer(written)
        except SnapshotError as e:
            raise SnapshotError(f"{where}: {e}") from None

    def constant(written: str):
        raise SnapshotError(f"{where}: {written} is not a JSON number")

    def unique(pairs: list[tuple[str, object]]) -> dict:
        try:
            return _unique(pairs)
        except SnapshotError as e:
            raise SnapshotError(f"{where}: {e}") from None

    try:
        return json.loads(
            text,
            parse_float=number,
            parse_int=integer,
            parse_constant=constant,
            object_pairs_hook=unique,
        )
    except json.JSONDecodeError as e:
        raise SnapshotError(f"{where}: the TEXT is not JSON: {e}") from None


def _sqlite_value(value, sort: Sort, where: str):
    """A SQLite value in the form of a snapshot value of the sort of its field."""
    match value:
        case float():
            raise SnapshotError(
                f"{where}: a REAL is not exact; store the value as TEXT or INTEGER"
            )
        case bytes():
            raise SnapshotError(f"{where}: a BLOB has no snapshot form")
    if sort.kind in ("list", "set", "json", *STORED):
        if not isinstance(value, str):
            raise SnapshotError(f"{where}: a {sort.kind} is TEXT that holds JSON")
        found = exact_json(value, where)
        if sort.kind == "json":
            return found
        if sort.kind in STORED:
            if not isinstance(found, dict):
                raise SnapshotError(f"{where}: a {sort.kind} is a JSON object")
            # The check of the snapshot reads its fields.
            return found
        if not isinstance(found, list):
            raise SnapshotError(f"{where}: a {sort.kind} is a JSON array")
        assert sort.item is not None
        return [
            _json_item(item, sort.item, f"{where}[{i}]") for i, item in enumerate(found)
        ]
    if sort.carrying and isinstance(value, str) and value.lstrip().startswith("{"):
        # A value of an enum that carries fields is TEXT that holds a JSON object; one without fields is its name.
        return exact_json(value, where)
    if sort.kind == "bool":
        if not isinstance(value, int) or value not in (0, 1):
            raise SnapshotError(f"{where}: a bool is the INTEGER 0 or 1")
        return value == 1
    if sort.kind in ("date", "timestamp") and not isinstance(value, str):
        raise SnapshotError(
            f"{where}: a {sort.kind} is ISO 8601 TEXT; convert it in the query, "
            "such as strftime('%Y-%m-%dT%H:%M:%SZ', column, 'unixepoch')"
        )
    return value


def _json_item(item, sort: Sort, where: str):
    """An item of a JSON array in the form of a snapshot value of the item's sort. An
    item that is a struct, an input, a field group, a value of an enum whose values
    carry fields, a list, or a set is the JSON object or array itself: the check of
    the snapshot reads its fields and items."""
    if sort.kind == "json":
        return item
    if isinstance(item, float):
        raise SnapshotError(f"{where}: a JSON number with a fraction is not exact")
    whole = sort.kind in WHOLE or bool(sort.carrying)
    if item is None or (isinstance(item, (list, dict)) and not whole):
        raise SnapshotError(f"{where}: the item has no snapshot form")
    if sort.kind == "bool" and not isinstance(item, bool):
        raise SnapshotError(f"{where}: a bool item is true or false")
    return item


def _pg_json(data: str | bytes):
    """A json or jsonb value, read as psycopg reads one by default, but with an error
    of the snapshot for an integer longer than Python reads, and for an object of a
    json value that names a member twice."""
    return json.loads(data, parse_int=_json_integer, object_pairs_hook=_unique)


def _unique(pairs: list[tuple[str, object]]) -> dict:
    """The members of a JSON object, each named once: a parser would keep only the
    last of two."""
    found: dict = {}
    for key, value in pairs:
        if key in found:
            raise SnapshotError(f"the JSON object names {key!r} twice")
        found[key] = value
    return found


def _json_integer(written: str) -> int:
    try:
        return int(written)
    except ValueError:
        # Python refuses to read an integer longer than this limit.
        raise SnapshotError(
            f"the JSON integer of {len(written.lstrip('-'))} digits is longer than "
            f"the {sys.get_int_max_str_digits()} digits Python reads"
        ) from None
