"""The relations that a snapshot of an application model fills: their names and their columns.

The reader of a snapshot (vard.app_snapshot) fills them, and the evaluator reads them (vard.app_evaluator). A relation holds the actor of the attempt, the records of a state, the order of those records, a field of them, an argument of the attempt, a host value, or a field of the response. A model with no state has no relation of a state. A model with a value that no relation holds yet, such as a response field or an argument of a kind that does not lower, is refused here; a stored field of a struct or an input type is one value of the relation of the field.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from vard import model as m
from vard.parse import CompileError
from vard.schema import SCALAR_KINDS, STORED, WHOLE, FieldInfo, Schema, Sort, StateInfo


@dataclass(frozen=True)
class HostRead:
    """A host value that an application program reads, and the first construct of
    the program that reads it, which a snapshot without the value names."""

    host: m.DescribedHost
    reader: str


# Relation names join their parts with `?`, which a Vard name cannot contain, so two
# different parts never give one name.


def composite_key(parts: list[str]) -> str:
    """One text for the values of a composite key, as text: each with its length in
    bytes, so two different keys never give one text."""
    return "".join(f"{len(p.encode())}:{p}" for p in parts)


def whole_item(plain: object) -> str:
    """One text for an item of a list or a set that is a struct, an input, a field
    group, a list, or a set, and for such a value inside one, so that two equal ones
    give one text."""
    return json.dumps(plain, ensure_ascii=False, separators=(",", ":"))


def state_relation(state: str, when: str = "before") -> str:
    """The identities of a state's records, before or after the event."""
    return f"{when}?{state}"


def rank_relation(state: str, when: str = "before") -> str:
    """The rank of each record of a state whose identity is not an int, in the
    order of the identities' values, so that a fold over its records has one
    order whatever the snapshot's order; an int identity is its own rank."""
    return f"rank?{when}?{state}"


def field_relation(state: str, name: str, when: str = "before") -> str:
    return f"{when}?{state}?{name}"


def arg_relation(*path: str) -> str:
    """The relation of an argument or of a field of one, by its path: for an input
    or struct value, the nullary relation that holds when the attempt gives it."""
    return "arg?" + "?".join(path)


def set_relation(*path: str) -> str:
    """The fields that a patch argument sets, to a value or to absent."""
    return "set?" + "?".join(path)


def host_relation(name: str) -> str:
    """A host value: its arguments, if it has parameters, and its value."""
    return f"host?{name}"


def host_field_relation(name: str, field: str) -> str:
    """A field of the struct that a host value gives: its arguments, if it has
    parameters, and the field's value, or one item of a set field."""
    return f"host?{name}?{field}"


def host_item_relation(name: str) -> str:
    """One item of the list or the set that a host value gives: its arguments, if it has parameters, the position of the item in a list, and the item."""
    return f"host_item?{name}"


def host_given_relation(name: str) -> str:
    """The arguments that a host function has a row for, where the rows of its values
    cannot show them: a row of a function that holds records may hold no record, and
    a row of a function of an optional type may hold no value (Schema.given_apart)."""
    return f"host_given?{name}"


def response_given_relation(name: str) -> str:
    """Whether the response holds a list or a set of records, whose rows cannot show
    an empty one."""
    return f"given?response?{name}"


def response_item_relation(name: str, field: str) -> str:
    """A field of each structure of a list in the response: its position, its value."""
    return f"response?{name}?{field}"


def response_relation(name: str) -> str:
    """The value of a field of the response that the host gave."""
    return f"response?{name}"


def input_relations(
    schema: Schema, event: m.AppEvent, file: str, transition: bool = False
) -> dict[str, list[str]]:
    """The relations a snapshot fills for an attempt of `event`, with their columns;
    a check of a transition also reads the state after the event and the response."""
    relations: dict[str, list[str]] = {"attempt_actor": ["symbol"]}
    for when in ("before", "after") if transition else ("before",):
        relations.update(state_relations(schema, when))
    if transition:
        for r in event.returns:
            sort = schema.sort(r.type)
            if sort.kind == "list":
                relations.update(_response_list(schema, r, sort, file))
                continue
            held = schema.response_state(r.type, file)
            if held is not None:
                source = response_relation(r.name)
                relations.update(record_relations(schema, held, source))
                if sort.kind == "set":
                    relations[response_given_relation(r.name)] = []
                continue
            if sort.kind == "set":
                raise CompileError(
                    file,
                    r.line,
                    f"the response field {r.name}: a set of values other than records "
                    "does not lower yet",
                )
            if sort.kind in ("struct", "input", "group"):
                raise CompileError(
                    file,
                    r.line,
                    f"the response field {r.name}: a {sort.kind} value does not lower yet",
                )
            column = schema.column(sort, r.type.file or file, r.line)
            relations[response_relation(r.name)] = [column]
    for name, t in event.params:
        sort = schema.sort(t)
        if sort.kind in ("input", "struct"):
            _structure_relations(
                schema, (name,), sort, t.file or file, t.line, relations
            )
        elif sort.kind == "set" and sort.item and sort.item.kind == "entity":
            message = f"parameter {name}: a set of records as an argument"
            raise CompileError(file, t.line, f"{message} does not lower yet")
        elif sort.kind in SCALAR_KINDS or sort.kind in ("enum", "list", "set"):
            relations[arg_relation(name)] = _value_columns(schema, sort, file, t.line)
        else:
            raise CompileError(
                file,
                t.line,
                f"parameter {name}: a {sort.kind} argument does not lower yet",
            )
    return relations


def _response_list(
    schema: Schema, r: m.Returned, sort: Sort, file: str
) -> dict[str, list[str]]:
    """The relations of a list of structures that the host chooses to return."""
    item = sort.item
    where = r.type.file or file
    if r.value is not None or item is None or item.kind != "struct":
        raise CompileError(
            file,
            r.line,
            f"the response field {r.name}: only a required list of structures that "
            "the host chooses lowers yet",
        )
    relations: dict[str, list[str]] = {
        response_given_relation(r.name): [],
        response_relation(r.name): ["number"],
    }
    for f in schema.fields(item, where, r.line).values():
        if f.sort.kind not in (*SCALAR_KINDS, "enum", "list", "set"):
            raise CompileError(
                f.file,
                f.decl.line,
                f"the response field {r.name}: a {f.sort.kind} in its items "
                "does not lower yet",
            )
        relations[response_item_relation(r.name, f.name)] = [
            "number",
            *_value_columns(schema, f.sort, f.file, f.decl.line),
        ]
    return relations


def state_relations(schema: Schema, when: str = "before") -> dict[str, list[str]]:
    """The relations of every record of every state, before or after the event,
    with their columns."""
    relations: dict[str, list[str]] = {}
    for state in schema.states.values():
        relations.update(record_relations(schema, state, when))
    return relations


def record_relations(
    schema: Schema, state: StateInfo, when: str
) -> dict[str, list[str]]:
    """The relations of a set of records of a state's entity, with their columns."""
    key_col = schema.key_column(state)
    relations = {state_relation(state.name, when): [key_col]}
    if key_col != "number":
        relations[rank_relation(state.name, when)] = [key_col, "number"]
    for f in schema.stored(state).values():
        if f.sort.kind in STORED:
            # A stored struct is one value, as an item of a list is.
            holder = "a stored field that holds"
            schema.carried(f.sort, holder, f.file, f.decl.line, frozenset())
            schema.kept(f, holder)
            columns = ["symbol"]
        else:
            columns = _value_columns(schema, f.sort, f.file, f.decl.line)
        relations[field_relation(state.name, f.name, when)] = [key_col, *columns]
    return relations


def host_relations(
    schema: Schema, hosts: dict[str, HostRead], file: str
) -> dict[str, list[str]]:
    """The relations of the host values a program reads, with their columns."""
    relations: dict[str, list[str]] = {}
    for name, read in hosts.items():
        host = read.host
        if schema.holds_records(host):
            state = schema.record_state(host, file)
            arguments = schema.host_arguments(host, file)
            rows = record_relations(schema, state, host_relation(name))
            for relation, columns in rows.items():
                relations[relation] = [*arguments, *columns]
            if host.params is not None:
                relations[host_given_relation(name)] = arguments
            if schema.sort(host.type).optional:
                # The host may give no set, which no row of a record can say.
                relations[host_relation(name)] = arguments
        elif schema.host_struct(host) is not None:
            arguments = schema.host_arguments(host, file)
            relations[host_relation(name)] = arguments
            for f in schema.struct_fields(host, file).values():
                holder = "a field of a host value that holds"
                if f.sort.kind in (*STORED, "group", "list", "set"):
                    # A structure that a field holds, itself or as an item, is one value, as a stored one is. A reader of a snapshot fills a field that the value leaves out with its default, so each default inside it is a literal value.
                    schema.carried(f.sort, holder, f.file, f.decl.line, frozenset())
                    schema.kept_sort(f.sort, holder, f.file, f.decl.line, frozenset())
                if f.sort.kind in (*STORED, "group"):
                    if f.decl.default is not None:
                        # The reader of a snapshot does not fill a structure with a default, as it does not for a stored one.
                        message = f"the default of {f.name}, a field of a host value that holds a structure, does not lower yet"
                        raise CompileError(f.file, f.decl.line, message)
                    columns = ["symbol"]
                else:
                    columns = _value_columns(schema, f.sort, f.file, f.decl.line)
                relations[host_field_relation(name, f.name)] = [*arguments, *columns]
            if schema.given_apart(host, file):
                relations[host_given_relation(name)] = arguments
        elif schema.host_values(host):
            # The relation of the value says that the host gives one, which the rows of its items cannot say of an empty one.
            arguments = schema.host_arguments(host, file)
            relations[host_relation(name)] = arguments
            columns = _value_columns(
                schema, schema.sort(host.type), host.type.file or file, host.line
            )
            relations[host_item_relation(name)] = [*arguments, *columns]
            if schema.given_apart(host, file):
                relations[host_given_relation(name)] = arguments
        else:
            relations[host_relation(name)] = _host_columns(schema, host, file)
            if schema.given_apart(host, file):
                relations[host_given_relation(name)] = schema.host_arguments(host, file)
    return relations


def nested(f: FieldInfo, around: frozenset[tuple[str, str]]) -> bool:
    """Whether a field holds a structure nested in its argument: a struct, an input, or a field group. A structure that contains itself has no finite set of relations and does not lower yet. A structure is known by its name and the file that declares it, as two files may declare one name."""
    if f.sort.kind not in ("input", "struct", "group"):
        return False
    if (f.sort.name, f.sort.file) in around:
        raise CompileError(
            f.file,
            f.decl.line,
            f"the recursive structure {f.sort.name} does not lower yet",
        )
    return True


def _structure_relations(
    schema: Schema,
    path: tuple[str, ...],
    sort: Sort,
    file: str,
    line: int,
    relations: dict[str, list[str]],
    around: frozenset[tuple[str, str]] = frozenset(),
) -> None:
    """The relations of an input or struct argument at a path: its presence, which
    holds even for an empty patch; the fields a patch sets; and its fields."""
    relations[arg_relation(*path)] = []
    if sort.partial:
        relations[set_relation(*path)] = ["symbol"]
    around = around | {(sort.name, sort.file)}
    for f in schema.fields(sort, file, line).values():
        if nested(f, around):
            where = f.decl.type.file or f.file
            _structure_relations(
                schema, (*path, f.name), f.sort, where, f.decl.line, relations, around
            )
        else:
            relations[arg_relation(*path, f.name)] = _value_columns(
                schema, f.sort, f.file, f.decl.line
            )


def _host_columns(schema: Schema, host: m.DescribedHost, file: str) -> list[str]:
    """The columns of a host value's relation: its arguments, then its value."""
    origin = host.type.file or file
    return [
        *schema.host_arguments(host, file),
        *_value_columns(schema, schema.sort(host.type), origin, host.line),
    ]


def _value_columns(schema: Schema, sort: Sort, file: str, line: int) -> list[str]:
    if sort.kind in ("list", "set") and sort.item and sort.item.kind in WHOLE:
        # Such an item is one value in its column.
        holder = f"a {sort.kind} whose items hold"
        schema.carried(sort.item, holder, file, line, frozenset())
    if sort.kind == "list" and sort.item is not None:
        return ["number", schema.column(sort.item, file, line)]
    if sort.kind == "set" and sort.item is not None:
        return [schema.column(sort.item, file, line)]
    if sort.kind in ("set", "list", "struct", "input", "group"):
        raise CompileError(file, line, f"a {sort.kind} value does not lower yet")
    return [schema.column(sort, file, line)]
