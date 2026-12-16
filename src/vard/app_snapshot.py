"""Validate an application snapshot for one event and turn it into the relations
that the evaluator reads (vard.relations, vard.app_evaluator).

A snapshot is a mapping:

    {"state": {"<state>": {"<identity>": {"<field>": value, ...}, ...}, ...},
     "host": {"<host value>": value, "<host function>": [[arg, ..., value], ...]},
     "attempt": {"actor": "<actor>", "event": "<event>", "args": {"<param>": value, ...}}}

A snapshot for the check of a transition, which reads the state after the event, also
holds `after`, every record of every state after the event in the form of
`state`, and may hold `response`, the event's response, such as {"new_id": 31}. A
refused attempt has none; an admitted attempt's holds every required field. Either
break is a mismatch of the check.

The state holds every record of every state before the event, each under its
identity; two spellings of one identity, such as "1" and "1.0", are an error. A
record lists every field it stores except its identity, and leaves out an
optional field that is absent. A state whose key has several fields is instead a
list of records, each with all its fields, and two records with one key are an
error.

`host` gives each host value that the lines of the event read (Asked.hosts): in
a requirement, in a refinement of an argument's field, or through a definition
either one calls. A value without
parameters, such as `today`, is a value. A set of entities, such as
`seed_customers: set[Customer]`, holds whole records, in the form of a state. A host
function, such as
`deal_has_documents(d: Deal)`, is a list of rows, each its arguments followed by
its value, which for a set of entities is its records in that form, with one row for every argument it can take: every record of the
state that holds an entity parameter, both booleans, and every value of an enum
whose values carry no fields.
A host value or a host function whose type is a struct gives the struct as a table of
its fields, in the form of a struct argument: `[[7, {"open": true, "tags": ["a"]}]]`.
A field is a single value or a set of single values, and two equal values in the list
of a set are one value. A value or a function of an optional type gives `null` where
the host has no value.
A complete table keeps the program from reading a missing value as false. No table
can list every value of another type, such as `namespace(p: text)`, so a function
with such a parameter gives the arguments the attempt reads, and a read of an argument
without a row is an evaluation error. A snapshot may also give host values that the
event does not read.

The attempt's actor may be left out; an attempt without an actor is refused by
default deny. Its arguments are the event's parameters; an optional parameter may
be left out. An input or
struct argument is a table of fields, and a field of a struct type is a table
too:

- a complete input or struct lists every field, except an optional field that is
  absent and a field with a default, which takes the default when left out;
- a patch lists the fields it sets, and lists under "absent" the fields it sets
  to absent: a field with a default, which then takes the default, or an optional
  field. A field that is not optional and has no default is an error there.

Values: an int is an integer of 32 bits; a bool is a
boolean; a decimal is a string in decimal notation, such as "12.50", or an
integer, with no more decimal places and integer digits than its type allows; a
date is "YYYY-MM-DD"; a timestamp is an ISO 8601 date and time with an offset,
stored in UTC; an enum is one of its values, and a value that carries fields is a
table of one entry, which names the value and holds its fields as a table; a
reference to an entity is the identity of the record it refers to; and a list or a
set is a list of values. A struct
that is an item of a list or a set is a table of its fields, in the form of a struct
argument; the program holds it as one text, the same for two equal items. Every value
is checked against its declared type. A malformed snapshot is an error, never an
empty world that the program might admit.
"""

from __future__ import annotations

import collections
import datetime
import itertools
import json
import re

from vard import model as m
from vard import times
from vard.decimals import DecimalError, canonical, integer_digits, parse, places
from vard.parse import CompileError
from vard.relations import (
    HostRead,
    arg_relation,
    composite_key,
    field_relation,
    host_field_relation,
    host_given_relation,
    host_item_relation,
    host_relation,
    host_relations,
    input_relations,
    rank_relation,
    record_relations,
    response_given_relation,
    response_item_relation,
    response_relation,
    set_relation,
    state_relation,
    state_relations,
    whole_item,
)
from vard.schema import (
    OPEN_DOMAIN,
    STORED,
    WHOLE,
    FieldInfo,
    Schema,
    Sort,
    StateInfo,
)
from vard.snapshot import SnapshotError, check_unicode

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ABSENT = "absent"  # the key under which a patch lists the fields it sets to absent


def to_relations(
    schema: Schema,
    event: m.AppEvent,
    file: str,
    snapshot: dict,
    hosts: dict[str, HostRead],
    transition: bool = False,
) -> dict[str, list[tuple]]:
    """The input relations of a run of `event`; `hosts` are the host values that the
    run reads (its Asked.hosts), which the snapshot must give. The snapshot of a
    transition also holds the state after the event."""
    check_unicode(snapshot)
    relations: dict[str, list[tuple]] = {
        name: [] for name in input_relations(schema, event, file, transition)
    }
    relations.update({name: [] for name in host_relations(schema, hosts, file)})
    required = {"state", "attempt", "after"} if transition else {"state", "attempt"}
    if not isinstance(snapshot, dict) or not required <= set(snapshot):
        raise SnapshotError(
            f"a snapshot holds {', '.join(f'`{k}`' for k in sorted(required))}"
        )
    known = required | {"host", "response"} if transition else required | {"host"}
    unknown = set(snapshot) - known
    if unknown:
        raise SnapshotError(f"a snapshot has no {', '.join(sorted(unknown))}")
    records = _state(schema, snapshot["state"], relations)
    if transition:
        _state(schema, snapshot["after"], relations, "after")
        _response(schema, event, snapshot.get("response", {}), relations)
    _hosts(schema, hosts, file, snapshot.get("host", {}), records, relations)
    _attempt(schema, event, file, snapshot["attempt"], relations)
    return relations


def state_to_relations(
    schema: Schema, snapshot: dict, hosts: dict[str, HostRead]
) -> dict[str, list[tuple]]:
    """The input relations of the check of a loaded state (vard.asked.state):
    the snapshot holds `state`, every record of every state, and `host`, the host
    values that the invariants read."""
    check_unicode(snapshot)
    relations: dict[str, list[tuple]] = {name: [] for name in state_relations(schema)}
    relations.update({name: [] for name in host_relations(schema, hosts, schema.entry)})
    if not isinstance(snapshot, dict) or "state" not in snapshot:
        raise SnapshotError("a snapshot of a loaded state holds `state`")
    unknown = set(snapshot) - {"state", "host"}
    if unknown:
        raise SnapshotError(
            f"a snapshot of a loaded state has no {', '.join(sorted(unknown))}"
        )
    records = _state(schema, snapshot["state"], relations)
    _hosts(schema, hosts, schema.entry, snapshot.get("host", {}), records, relations)
    return relations


def _table(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise SnapshotError(f"{where} must be a table")
    return value


def _state(
    schema: Schema, state, relations: dict[str, list[tuple]], when: str = "before"
) -> dict[str, list]:
    """Add the records' rows, before or after the event; return the identities of
    each state's records."""
    top = "state" if when == "before" else "after"
    state = _table(state, top)
    unknown = set(state) - set(schema.states)
    if unknown:
        raise SnapshotError(f"{top} has no {', '.join(sorted(unknown))}")
    records: dict[str, list] = {}
    for name, info in schema.states.items():
        if name not in state:
            raise SnapshotError(f"{top} lacks {name}; a snapshot holds every state")
        records[name] = _set_of_records(
            schema, info, state[name], f"{top}.{name}", when, relations
        )
    return records


def _set_of_records(
    schema: Schema,
    info: StateInfo,
    table,
    top: str,
    when: str,
    relations: dict[str, list[tuple]],
) -> list:
    """Add the rows of a set of records of a state's entity; return their identities."""
    name = info.name
    stored = schema.stored(info)
    seen: dict[object, str] = {}
    for ident, record, where in _records(table, info, top):
        key = _key(schema, info, ident, record, where)
        if key in seen:
            raise SnapshotError(f"{where} is the identity of {seen[key]} again")
        seen[key] = where
        relations[state_relation(name, when)].append((key,))
        unknown = set(record) - set(stored)
        if unknown:
            raise SnapshotError(f"{where} has no field {', '.join(sorted(unknown))}")
        for field, fi in stored.items():
            here = f"{where}.{field}"
            if field not in record:
                if fi.sort.optional:
                    continue
                raise SnapshotError(f"{here} is required")
            rows = relations[field_relation(name, field, when)]
            _rows(schema, fi, record[field], here, rows, (key,))
    if schema.key_column(info) != "number":
        # A fold reads the records in the order of their identities' values.
        # An identity that is not an int is text, as the program holds it.
        texts = [str(k) for k in seen]
        keys = (
            sorted(texts, key=parse)
            if schema.key_sort(info).kind == "decimal"
            else sorted(texts)
        )
        for rank, key in enumerate(keys):
            relations[rank_relation(name, when)].append((key, rank))
    return list(seen)


def _records(table, info: StateInfo, where: str):
    """A state's records as (name, fields, location): a table under their identities,
    or a list when the key has several fields, each of which the record holds."""
    if not info.composite:
        for ident, record in _table(table, where).items():
            here = f"{where}.{ident}"
            yield ident, _table(record, here), here
        return
    if not isinstance(table, list):
        raise SnapshotError(f"{where} must be a list: its key has several fields")
    for position, record in enumerate(table):
        here = f"{where}[{position}]"
        yield str(position), _table(record, here), here


def _key(schema: Schema, info: StateInfo, ident: str, record: dict, where: str):
    """The value that keys a record in the program."""
    if not info.composite:
        field = schema.key_field(info)
        limit = schema.c.bound(field.type, field.max_length)
        return _within(_identity(schema.sort(field.type), ident, where), limit, where)
    stored = schema.stored(info)
    parts = []
    for f in info.keys:
        if f.name not in record:
            raise SnapshotError(f"{where}.{f.name} is required")
        rows: list = []
        _rows(schema, stored[f.name], record[f.name], f"{where}.{f.name}", rows, ())
        parts.append(str(rows[0][0]))
    return composite_key(parts)


def _response(
    schema: Schema, event: m.AppEvent, table, relations: dict[str, list[tuple]]
) -> None:
    """Add the fields of the response that the host gave."""
    fields = {r.name: r for r in event.returns}
    for name, value in _table(table, "response").items():
        if name not in fields:
            raise SnapshotError(f"response.{name}: {event.name} returns no {name}")
        t = fields[name].type
        where = f"response.{name}"
        sort = schema.sort(t)
        if sort.kind == "list":
            _response_list(schema, name, t, sort, value, where, relations)
            continue
        info = schema.response_state(t, schema.entry)
        if info is not None:
            table = value if sort.kind == "set" else _as_table(info, value, where)
            source = response_relation(name)
            _set_of_records(schema, info, table, where, source, relations)
            if sort.kind == "set":
                relations[response_given_relation(name)].append(())
            continue
        found = _value(schema, sort, schema.c.bound(t), value, where)
        relations[response_relation(name)].append((found,))


def response_rows(
    schema: Schema, event: m.AppEvent, name: str, value
) -> dict[str, set[tuple]]:
    """The rows that a program reads for one field of a response. A relation is a set
    of rows, so two values that give the same rows are one value for a program,
    whatever their spelling and however often they write a member of a set."""
    relations: dict[str, list[tuple]] = collections.defaultdict(list)
    _response(schema, event, {name: value}, relations)
    return {relation: set(rows) for relation, rows in relations.items()}


def _as_table(info: StateInfo, record, where: str):
    """One record, written with every field it stores and its identity, in the form
    of a state that holds only it."""
    record = _table(record, where)
    if info.composite:
        return [record]
    key = info.identity.name
    if key not in record:
        raise SnapshotError(f"{where}.{key} is required")
    fields = {f: v for f, v in record.items() if f != key}
    ident = record[key]
    if isinstance(ident, bool) or not isinstance(ident, (int, str)):
        raise SnapshotError(f"{where}.{key} must be a number or a text")
    return {str(ident): fields}


def _response_list(
    schema: Schema,
    name: str,
    t: m.TypeRef,
    sort: Sort,
    value,
    where: str,
    relations: dict[str, list[tuple]],
) -> None:
    """Add a list of structures: that the response holds it, and each item's fields."""
    if not isinstance(value, list):
        raise SnapshotError(f"{where} must be a list")
    assert sort.item is not None
    relations[response_given_relation(name)].append(())
    fields = schema.fields(sort.item, t.file or schema.entry, 0)
    for pos, item in enumerate(value):
        here = f"{where}[{pos}]"
        table = _table(item, here)
        unknown = set(table) - set(fields)
        if unknown:
            raise SnapshotError(f"{here} has no field {', '.join(sorted(unknown))}")
        relations[response_relation(name)].append((pos,))
        for field, info in fields.items():
            if field not in table:
                if info.sort.optional:
                    continue
                raise SnapshotError(f"{here}.{field} is required")
            rows = relations[response_item_relation(name, field)]
            _rows(schema, info, table[field], f"{here}.{field}", rows, (pos,))


def _identity(sort: Sort, ident: str, where: str):
    if sort.kind == "int":
        try:
            value = int(ident)
        except ValueError:
            raise SnapshotError(f"{where}: the identity must be an integer") from None
        if str(value) != ident or value not in m.INT_RANGE:
            raise SnapshotError(f"{where}: {ident} is not an integer identity")
        return value
    return _scalar(sort, ident, where)


def _rows(
    schema: Schema, info: FieldInfo, value, where: str, rows: list, owner: tuple
) -> None:
    """Add the rows of a field's value: one, or one per item of a list or a set."""
    if info.sort.kind in ("list", "set"):
        _items(schema, info.decl.type, info.sort, value, where, rows, owner)
    elif info.sort.kind in (*STORED, "group"):
        # A stored struct, and a structure that a host value's struct holds, is one text, as an item of a list is.
        plain = _part(schema, info.decl.type, None, value, where)
        rows.append((*owner, whole_item(plain)))
    else:
        rows.append(
            (*owner, _value(schema, info.sort, _limit(schema, info), value, where))
        )


def _items(
    schema: Schema, of: m.TypeRef, sort: Sort, value, where: str, rows: list, owner
) -> None:
    """Add a row for each item of a list or a set of type `of`: a list holds each item with its position."""
    if not isinstance(value, list):
        raise SnapshotError(f"{where} must be a list")
    limit = schema.c.item_bound(of)
    for pos, item in enumerate(value):
        found = _item(schema, of, limit, item, f"{where}[{pos}]")
        rows.append((*owner, pos, found) if sort.kind == "list" else (*owner, found))


def _item(schema: Schema, of: m.TypeRef, limit: int | None, value, where: str):
    """An item of a list or a set of type `of`, as the program holds it. A struct, an
    input, a field group, a list, or a set is one text, so that two equal items
    compare equal: the program carries and compares such an item, and reads its
    fields and items from that text."""
    t = _item_type(schema, of)
    sort = schema.sort(t)
    if sort.kind not in WHOLE:
        return _value(schema, sort, limit, value, where)
    plain = _part(schema, t, None, value, where)
    return whole_item(plain)


def _argument(schema: Schema, sort: Sort, t: m.TypeRef, value, where: str):
    """An argument of a host function, as its relations hold it: a structure, a list, or a set is one text, as an item of a list is."""
    if sort.kind in WHOLE:
        return whole_item(_part(schema, t, None, value, where))
    return _value(schema, sort, schema.c.bound(t), value, where)


def _item_type(schema: Schema, of: m.TypeRef) -> m.TypeRef:
    """The type of the items of a list or a set type, through aliases."""
    base, _ = schema.c.unalias(of)
    assert base is not None and base.item is not None
    return base.item


def _part(schema: Schema, t: m.TypeRef, own: int | None, value, where: str):
    """A value of type t inside an item that is one text: a struct, an input, or a
    field group by its fields, a list by its items, a set by its items in one order,
    each once, and any other value as the program would hold it. `own` is the
    `text(N)` that the value's field writes."""
    sort = schema.sort(t)
    if sort.kind in ("struct", "input", "group"):
        return _plain(schema, sort, value, where)
    if sort.kind == "entity":
        return _reference(schema, sort, value, where)
    if sort.kind not in ("list", "set"):
        found = _value(schema, sort, schema.c.bound(t, own), value, where)
        # An `int` and a decimal are one sort of number, so an integer takes the
        # text of the decimal that equals it.
        return str(found) if sort.kind == "int" else found
    if not isinstance(value, list):
        raise SnapshotError(f"{where} must be a list")
    inner = _item_type(schema, t)
    items = [
        _part(schema, inner, None, item, f"{where}[{pos}]")
        for pos, item in enumerate(value)
    ]
    if sort.kind == "set":
        texts = {json.dumps(item, ensure_ascii=False): item for item in items}
        items = [texts[text] for text in sorted(texts)]
    return items


def _plain(schema: Schema, sort: Sort, value, where: str) -> dict:
    """The fields of a struct, an input, or a field group in their declared order,
    each value as `_part` gives it. A field left out takes its default; an optional
    field that is absent is left out. A patch holds the fields that it sets, and
    under `absent` the fields that it clears."""
    table = _table(value, where)
    fields = schema.fields(sort, sort.file or schema.entry, 0)
    absent = _absent(schema, sort, table, fields, where)
    plain: dict = {}
    cleared = []
    for name, info in fields.items():
        here = f"{where}.{name}"
        if name in table:
            stated = [table[name]]
        elif name in absent and info.decl.default is not None:
            stated = [_default(info.decl.default, here)]
        elif name in absent:
            cleared.append(name)
            continue
        elif sort.partial:
            continue
        else:
            stated = _stated(table, name, info, here)
        for found in stated:
            plain[name] = _part(
                schema, info.decl.type, info.decl.max_length, found, here
            )
    if cleared:
        plain[ABSENT] = cleared
    return plain


def _absent(
    schema: Schema, sort: Sort, table: dict, fields: dict[str, FieldInfo], where: str
) -> list[str]:
    """Check the names that a table of an input, a struct, or a field group gives,
    and return the fields that a patch sets to absent: none for any other value."""
    absent = table.get(ABSENT, []) if sort.partial else []
    if not isinstance(absent, list) or not all(isinstance(a, str) for a in absent):
        raise SnapshotError(f"{where}.{ABSENT} must list field names")
    given = set(table) - {ABSENT} if sort.partial else set(table)
    unknown = (given | set(absent)) - set(fields)
    if unknown:
        raise SnapshotError(f"{where} has no field {', '.join(sorted(unknown))}")
    for name in absent:
        if name in table:
            raise SnapshotError(f"{where}.{name} is both set and absent")
        decl = fields[name].decl
        if decl.default is None and not schema.sort(decl.type).optional:
            # A patch clears only a field that a record may lack (§4.9).
            raise SnapshotError(
                f"{where}.{name} cannot be absent: it is not optional and has no "
                "default"
            )
    return absent


def _structure(
    schema: Schema,
    path: tuple[str, ...],
    sort: Sort,
    file: str,
    line: int,
    table,
    where: str,
    relations: dict[str, list[tuple]],
) -> None:
    """Check an input or struct argument at a path and add its rows: its presence,
    the fields a patch sets, and its fields, with the structures nested in it."""
    table = _table(table, where)
    fields = schema.fields(sort, file, line)
    patch = sort.partial
    absent = _absent(schema, sort, table, fields, where)
    given = set(table) - {ABSENT} if patch else set(table)
    relations[arg_relation(*path)].append(())
    if patch:
        for name in sorted(given | set(absent)):
            relations[set_relation(*path)].append((name,))
    for name, info in fields.items():
        here = f"{where}.{name}"
        if name in table:
            value = table[name]
        elif patch and name in absent and info.decl.default is not None:
            value = _default(info.decl.default, here)
        elif patch:
            continue
        else:
            stated = _stated(table, name, info, here)
            if not stated:
                continue
            value = stated[0]
        if info.sort.kind in ("input", "struct", "group"):
            nested = info.decl.type.file or info.file
            inner = (*path, name)
            _structure(
                schema, inner, info.sort, nested, info.decl.line, value, here, relations
            )
        else:
            rows = relations[arg_relation(*path, name)]
            _rows(schema, info, value, here, rows, ())


def _stated(table: dict, name: str, info: FieldInfo, where: str) -> list:
    """The value of a field of a complete input or struct, as a list of one: a field
    left out takes its default. No value for an optional field that is absent."""
    if name in table:
        return [table[name]]
    if info.decl.default is not None:
        return [_default(info.decl.default, where)]
    if info.sort.optional:
        return []
    raise SnapshotError(f"{where} is required")


def _default(default: m.Expr, where: str):
    match default:
        case m.Str(value=v) | m.Int(value=v) | m.Bool(value=v):
            return v
        case m.Neg(expr=m.Int(value=v)):
            return -v
        case m.Dec(text=text):
            return _number(parse(text), where)
        case m.Neg(expr=m.Dec(text=text)):
            return _number(-parse(text), where)
        case m.ListLit(items=items) | m.SetLit(items=items):
            return [_default(item, f"{where}[{n}]") for n, item in enumerate(items)]
    raise SnapshotError(f"{where}: its default does not lower yet; give the value")


def _number(value, where: str):
    """A default's number as a snapshot value: an integer when it is whole, so that
    an `int` field takes `1.0`, else canonical decimal text."""
    if value.denominator == 1:
        return value.numerator
    return canonical(value)


def _limit(schema: Schema, info: FieldInfo) -> int | None:
    """The length bound of a field's text values: its own `text(N)`, else its type alias's."""
    return schema.c.bound(info.decl.type, info.decl.max_length)


def _within(found, limit: int | None, where: str):
    if limit is not None and isinstance(found, str) and len(found) > limit:
        raise SnapshotError(f"{where} is longer than {limit} characters")
    return found


def scalar_value(schema: Schema, sort: Sort, value, where: str):
    """A value of a type that holds one value, as the program holds it."""
    return _value(schema, sort, None, value, where)


def _value(schema: Schema, sort: Sort, limit: int | None, value, where: str):
    if sort.kind == "entity":
        return _reference(schema, sort, value, where)
    if sort.kind in ("set", "list", "struct", "input", "group"):
        raise SnapshotError(f"{where}: a {sort.kind} value does not lower yet")
    if sort.carrying:
        return _carrying(schema, sort, value, where)
    return _within(_scalar(sort, value, where), limit, where)


def _carrying(schema: Schema, sort: Sort, value, where: str):
    """A value of an enum whose values carry fields: the name of a value without fields, or an object whose one member names a value with fields and holds its fields, as one text."""
    if isinstance(value, str):
        if value in sort.carrying:
            raise SnapshotError(
                f'{where}: {value!r} carries fields; write {{"{value}": {{...}}}}'
            )
        return _scalar(sort, value, where)
    if not isinstance(value, dict) or len(value) != 1:
        raise SnapshotError(
            f"{where} must be the name of a value of {sort.name}, or an object of one member that names a value with fields"
        )
    ((name, fields),) = value.items()
    if name not in sort.carrying:
        raise SnapshotError(
            f"{where}: {name!r} is not a value of {sort.name} that carries fields"
        )
    held = _plain(schema, schema.variant(sort, name), fields, f"{where}.{name}")
    return whole_item({name: held})


def _reference(schema: Schema, sort: Sort, value, where: str):
    """A reference to a record of an entity: the value that the record's identity
    holds."""
    try:
        identity = schema.held_identity(schema.identity_of(sort, where, 0), where, 0)
    except CompileError as e:
        raise SnapshotError(f"{where}: {e}") from None
    target = schema.sort(identity.type)
    if target.kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SnapshotError(
                f"{where} must be the integer identity of a {sort.name}"
            )
        if value not in m.INT_RANGE:
            raise SnapshotError(f"{where}: {value} does not fit the 32 bits of an int")
        return value
    bound = schema.c.bound(identity.type, identity.max_length)
    return _within(_scalar(target, value, where), bound, where)


def _scalar(sort: Sort, value, where: str):
    match sort.kind:
        case "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SnapshotError(f"{where} must be an integer")
            if value not in m.INT_RANGE:
                raise SnapshotError(
                    f"{where}: {value} does not fit the 32 bits of an int"
                )
            return value
        case "bool":
            if not isinstance(value, bool):
                raise SnapshotError(f"{where} must be a boolean")
            return "true" if value else "false"
        case "decimal":
            return _decimal(sort, value, where)
        case "date":
            if isinstance(value, datetime.date) and not isinstance(
                value, datetime.datetime
            ):
                return value.isoformat()
            if not isinstance(value, str) or not DATE.fullmatch(value):
                raise SnapshotError(f"{where} must be a date YYYY-MM-DD")
            try:
                return datetime.date.fromisoformat(value).isoformat()
            except ValueError:
                raise SnapshotError(f"{where}: {value} is not a date") from None
        case "timestamp":
            if isinstance(value, str):
                moment = times.timestamp(value)
                if moment is None:
                    raise SnapshotError(
                        f"{where}: {value} is not an ISO 8601 timestamp with an offset"
                    )
                value = moment
            if not isinstance(value, datetime.datetime) or value.tzinfo is None:
                raise SnapshotError(f"{where} must be a timestamp with an offset")
            try:
                return value.astimezone(datetime.UTC).isoformat()
            except OverflowError:
                raise SnapshotError(
                    f"{where}: {value.isoformat()} {times.BEYOND}"
                ) from None
        case "json":
            return _json(value, where)
    if not isinstance(value, str):
        raise SnapshotError(f"{where} must be a string")
    if sort.kind == "enum" and value not in sort.values:
        raise SnapshotError(f"{where}: {value!r} is not a value of {sort.name}")
    return value


def _json(value, where: str) -> str:
    """One text for a JSON value, whatever the order of its keys, so that two equal
    values compare equal. It escapes every tab and line break. A null at the top is
    an error, as it is for every other type: a snapshot leaves a missing value out."""
    if value is None:
        raise SnapshotError(f"{where} is null; a missing value is left out")
    try:
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as e:
        raise SnapshotError(f"{where} is not a JSON value: {e}") from None


def _decimal(sort: Sort, value, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise SnapshotError(
            f'{where} must be a decimal string such as "12.50", or an integer'
        )
    try:
        number = parse(value) if isinstance(value, str) else parse(str(value))
    except DecimalError as e:
        raise SnapshotError(f"{where}: {e}") from None
    assert sort.precision is not None and sort.scale is not None
    count = places(number)
    if count is None or count > sort.scale:
        raise SnapshotError(
            f"{where}: {value} has more than {sort.scale} decimal places"
        )
    if integer_digits(number) > sort.precision - sort.scale:
        digits = sort.precision - sort.scale
        raise SnapshotError(f"{where}: {value} has more than {digits} integer digits")
    return canonical(number)


def _hosts(
    schema: Schema,
    read: dict[str, HostRead],
    file: str,
    hosts,
    records: dict[str, list],
    relations: dict[str, list[tuple]],
) -> None:
    """Add the rows of the host values that the program reads. A host function's table
    has one row for every argument it can take; with a parameter whose values no snapshot
    can list, it has the rows an attempt reads, and the program reports a read without
    one."""
    hosts = _table(hosts, "host")
    declared = schema.declared_hosts()
    for name in hosts:
        if name not in declared:
            raise SnapshotError(f"host has no {name}: the model declares no such value")
    for name, reading in read.items():
        host = reading.host
        where = f"host.{name}"
        if name not in hosts:
            raise SnapshotError(f"{where} is required: {reading.reader} reads it")
        records_held = schema.holds_records(host)
        sort = schema.sort(host.type)
        if records_held and host.params is None:
            if hosts[name] is None:
                if sort.optional:
                    continue
                raise SnapshotError(f"{where} is null, but {name} always has a value")
            info = schema.record_state(host, file)
            _set_of_records(
                schema, info, hosts[name], where, host_relation(name), relations
            )
            if sort.optional:
                relations[host_relation(name)].append(())
            continue
        if host.params is None:
            # A value of an optional type may be null: the host has no value.
            if hosts[name] is None:
                if sort.optional:
                    continue
                raise SnapshotError(f"{where} is null, but {name} always has a value")
            if schema.host_struct(host) is not None:
                _struct_of_row(
                    schema, host, name, file, (), hosts[name], where, relations
                )
                continue
            if schema.host_values(host):
                _collection_of_row(
                    schema, host, name, (), hosts[name], where, relations
                )
                continue
            rows = relations[host_relation(name)]
            limit = schema.c.bound(host.type)
            rows.append((_value(schema, sort, limit, hosts[name], where),))
            continue
        origin = host.type.file or file
        params = [schema.sort(t) for _, t in host.params]
        domains: list[list | None] = []
        for p in params:
            domain = schema.domain(p, origin, host.line)
            if domain == "bool":
                domains.append(["true", "false"])
            elif domain == "enum":
                domains.append(list(p.values))
            elif domain == OPEN_DOMAIN:
                domains.append(None)
            else:
                domains.append(records[domain])
        table = hosts[name]
        if not isinstance(table, list):
            raise SnapshotError(
                f"{where} must list rows: the arguments, then the value"
            )
        seen: dict[tuple, int] = {}
        for i, row in enumerate(table):
            here = f"{where}[{i}]"
            if not isinstance(row, list) or len(row) != len(params) + 1:
                raise SnapshotError(
                    f"{here} must list {len(params)} arguments and the value"
                )
            args = tuple(
                _argument(schema, p, t, a, here)
                for p, (_, t), a in zip(params, host.params, row)
            )
            if args in seen:
                raise SnapshotError(
                    f"{here} repeats the arguments of {where}[{seen[args]}]"
                )
            if not all(d is None or a in d for a, d in zip(args, domains)):
                raise SnapshotError(f"{here}: {list(args)} is not an argument it takes")
            seen[args] = i
            if records_held:
                if row[-1] is None and sort.optional:
                    # The host has no set for the arguments.
                    relations[host_given_relation(name)].append(args)
                    continue
                if row[-1] is None:
                    raise SnapshotError(
                        f"{here}: the value is null, but {name} always has a value"
                    )
                _records_of_row(
                    schema, host, name, file, args, row[-1], here, relations
                )
                if sort.optional:
                    relations[host_relation(name)].append(args)
                continue
            given = relations.get(host_given_relation(name))
            if given is not None:
                given.append(args)
            # A function of an optional type has no value for a row whose value is
            # null.
            if row[-1] is None:
                if sort.optional:
                    continue
                raise SnapshotError(
                    f"{here}: the value is null, but {name} always has a value"
                )
            if schema.host_struct(host) is not None:
                _struct_of_row(schema, host, name, file, args, row[-1], here, relations)
                continue
            if schema.host_values(host):
                held = f"{here}[{len(params)}]"
                _collection_of_row(schema, host, name, args, row[-1], held, relations)
                continue
            relations[host_relation(name)].append(
                (
                    *args,
                    _value(schema, sort, schema.c.bound(host.type), row[-1], here),
                )
            )
        closed = [d for d in domains if d is not None]
        if len(closed) == len(domains):
            for args in itertools.product(*closed):
                if args not in seen:
                    raise SnapshotError(f"{where} gives no value for {list(args)}")


def _collection_of_row(
    schema: Schema,
    host: m.DescribedHost,
    name: str,
    args: tuple,
    value,
    where: str,
    relations: dict[str, list[tuple]],
) -> None:
    """Add the list or the set of values that a host value gives for one row, after its arguments: that the row gives it, and each of its items."""
    rows = relations[host_item_relation(name)]
    _items(schema, host.type, schema.sort(host.type), value, where, rows, args)
    relations[host_relation(name)].append(args)


def _struct_of_row(
    schema: Schema,
    host: m.DescribedHost,
    name: str,
    file: str,
    args: tuple,
    table,
    where: str,
    relations: dict[str, list[tuple]],
) -> None:
    """Add the struct that a host value gives for one row, after its arguments: that
    the row gives it, and each of its fields, read as a field of a complete struct
    argument is."""
    if not isinstance(table, dict):
        struct = schema.sort(host.type).name
        raise SnapshotError(
            f"{where}: the value must be a table of the fields of {struct}"
        )
    fields = schema.struct_fields(host, file)
    unknown = set(table) - set(fields)
    if unknown:
        raise SnapshotError(f"{where} has no field {', '.join(sorted(unknown))}")
    relations[host_relation(name)].append(args)
    for field, info in fields.items():
        here = f"{where}.{field}"
        for value in _stated(table, field, info, here):
            rows = relations[host_field_relation(name, field)]
            _rows(schema, info, value, here, rows, args)


def _records_of_row(
    schema: Schema,
    host: m.DescribedHost,
    name: str,
    file: str,
    args: tuple,
    table,
    where: str,
    relations: dict[str, list[tuple]],
) -> None:
    """Add the records that a host function holds for one row, after its arguments."""
    info = schema.record_state(host, file)
    source = host_relation(name)
    rows: dict[str, list[tuple]] = {
        relation: [] for relation in record_relations(schema, info, source)
    }
    _set_of_records(schema, info, table, where, source, rows)
    for relation, found in rows.items():
        relations[relation].extend((*args, *row) for row in found)
    relations[host_given_relation(name)].append(args)


def _attempt(
    schema: Schema,
    event: m.AppEvent,
    file: str,
    attempt,
    relations: dict[str, list[tuple]],
) -> None:
    attempt = _table(attempt, "attempt")
    unknown = set(attempt) - {"actor", "event", "args"}
    if unknown:
        raise SnapshotError(f"attempt has no {', '.join(sorted(unknown))}")
    if attempt.get("event") != event.name:
        raise SnapshotError(
            f"attempt.event must be {event.name}, the event that is run"
        )
    if "actor" in attempt:
        actor = attempt["actor"]
        if actor not in schema.parents_of(event):
            raise SnapshotError(f"attempt.actor: {actor!r} is not a declared actor")
        relations["attempt_actor"].append((actor,))
    args = _table(attempt.get("args", {}), "attempt.args")
    params = dict(event.params)
    for name in args:
        if name not in params:
            raise SnapshotError(f"{event.name} has no parameter {name}")
    for name, t in params.items():
        where = f"attempt.args.{name}"
        sort = schema.sort(t)
        if name not in args:
            if sort.optional:
                continue
            raise SnapshotError(f"{where} is required")
        value = args[name]
        if sort.kind in ("input", "struct"):
            _structure(
                schema, (name,), sort, t.file or file, t.line, value, where, relations
            )
        elif sort.kind in ("list", "set"):
            _items(schema, t, sort, value, where, relations[arg_relation(name)], ())
        else:
            relations[arg_relation(name)].append(
                (_value(schema, sort, schema.c.bound(t), value, where),)
            )
