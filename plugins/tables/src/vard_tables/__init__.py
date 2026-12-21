"""Write the PostgreSQL tables of an application model's states (`vard generate tables`).

The plugin's table of `vard.toml` names the model's file and the file to write:

    [plugins.tables]
    model = "model.vard"
    out = "schema.sql"

A state that owns an entity's records becomes one table, named as the state. Each
field of the entity becomes a column, named as the field, in the fields' order. The
fields of a record's key are the primary key. A column admits NULL only where its
field's type is `T?`.

A column takes the PostgreSQL type that holds the values of its field's type:

- `text` is text, and `text(N)` is varchar(N);
- `int` is integer, which has the range of the model's int;
- `bool` is boolean, `date` is date, and `decimal(p, s)` is numeric(p, s);
- `timestamp` is timestamp with time zone, because `vard snapshot` refuses a
  timestamp without a zone;
- an enum is text with a CHECK that lists the enum's values, so that a change of the
  values changes one constraint and no type;
- a reference to an entity has the type of that entity's identity, and where that
  identity refers to a record of another entity, of the identity of that record. It
  is not a foreign key: the model admits a reference that names no record, unless
  an invariant refuses it.

PostgreSQL holds some values of such a column that a snapshot does not, such as a
text with a line break and the NaN of a numeric; README.md lists them.

The tables state what a record holds, and nothing more. An invariant, a refinement,
and a stored default are not in them. `vard decide --state` checks the first two on
the state that `vard snapshot` reads, and `select * from TABLE` is the query of a
table's state: the table's columns are the record's fields, each named as the model
names it.

What has no table or column is a problem with its place in the model, and the model
then has no schema, so that no part of it is left out in silence: a `json` value, a
list, a set, a struct, a field group read as one value, a `live` field, whose source
the model does not name, and a name longer than PostgreSQL keeps. So is what a
snapshot does not read back, an identity of one bool, and what no value keys, a
reference to an entity whose identities lead back to it. The model is read as
`vard snapshot` reads it, so a state that is a list and an enum whose values carry
fields are problems too.

What PostgreSQL itself refuses when the statements are applied is not checked here:
it reports that with its own message.
"""

from __future__ import annotations

from vard.plugin import (
    Field,
    Model,
    Plugin,
    Problem,
    Project,
    State,
    Type,
    Unmapped,
)

# PostgreSQL keeps this many bytes of a name and drops the rest (NAMEDATALEN - 1).
NAME_BYTES = 63
SCALARS = {
    "text": "text",
    "int": "integer",
    "bool": "boolean",
    "date": "date",
    "timestamp": "timestamp with time zone",
}
NO_COLUMN = {
    "json": "a json value",
    "list": "a list",
    "set": "a set",
    "struct": "a struct",
    "group": "a field group",
    "input": "an input",
}
SETTINGS = {
    "model": "the path of the model's file",
    "out": "the path of the file that takes the tables",
}


def generate(project: Project) -> dict[str, str]:
    """The file of the tables of the model that the project's settings name."""
    for key in project.settings:
        if key not in SETTINGS:
            raise Problem(project.file, 1, f"[plugins.tables] has no key {key}")
    model, out = (_setting(project, key) for key in SETTINGS)
    return {out: ddl(project.model(model))}


def _setting(project: Project, key: str) -> str:
    value = project.settings.get(key)
    if not isinstance(value, str) or not value:
        raise Problem(project.file, 1, f"{key} of [plugins.tables] is {SETTINGS[key]}")
    return value


def ddl(model: Model) -> str:
    """The CREATE TABLE statement of each state of a model, in the model's order."""
    problems: list[Problem] = []
    statements = [_table(model, state, problems) for state in model.states]
    if not statements:
        problems.append(Problem(model.file, 1, "the model holds no state, so no table"))
    if problems:
        raise Unmapped(problems)
    return "\n".join(statements)


def _table(model: Model, state: State, problems: list[Problem]) -> str:
    if _too_long(state.name):
        problems.append(Problem(state.file, state.line, _long_name(state.name)))
    lines = []
    for f in state.fields:
        try:
            lines.append(_column(model, f, alone=len(state.key) == 1))
        except Problem as e:
            problems.append(e)
    key = ", ".join(_quoted(f.name) for f in state.key)
    lines.append(f"PRIMARY KEY ({key})")
    body = ",\n".join(f"    {line}" for line in lines)
    return f"CREATE TABLE {_quoted(state.name)} (\n{body}\n);\n"


def _column(model: Model, f: Field, alone: bool) -> str:
    """The definition of a field's column; `alone` says that a key has one field."""
    if _too_long(f.name):
        raise Problem(f.file, f.line, _long_name(f.name))
    if f.live:
        raise Problem(
            f.file,
            f.line,
            f"{f.name} is live, and the model does not name the source of its "
            "value, so it has no column",
        )
    held = model.type(f)
    keyed = _keyed(model, f, held) if held.kind == "entity" else held
    if f.identity and alone and keyed.kind == "bool":
        # A snapshot names such a record by its identity as text.
        raise Problem(
            f.file, f.line, f"{f.name}: a snapshot holds no state that one bool keys"
        )
    kind, values = _type(model, f, held)
    column = f"{_quoted(f.name)} {kind}"
    if not held.optional:
        column += " NOT NULL"
    if values:
        # One value on each line, so that a change of the enum changes its own lines.
        listed = ",\n".join(f"        {_text(value)}" for value in values)
        column += f" CHECK ({_quoted(f.name)} IN (\n{listed}\n    ))"
    return column


def _type(model: Model, f: Field, held: Type) -> tuple[str, tuple[str, ...]]:
    """The column type of the values of a type that the field `f` holds or refers
    to, and the values of an enum's column."""
    match held.kind:
        case "text":
            return ("text" if held.length is None else f"varchar({held.length})"), ()
        case "decimal":
            return f"numeric({held.precision}, {held.scale})", ()
        case "enum":
            return "text", held.values
        case "entity":
            return _type(model, f, _keyed(model, f, held))
        case kind if kind in SCALARS:
            return SCALARS[kind], ()
    raise Problem(f.file, f.line, f"{f.name}: {NO_COLUMN[held.kind]} has no column")


def _keyed(model: Model, f: Field, held: Type) -> Type:
    """The type of the value that a reference of the field `f` holds: an identity
    that refers to a record of another entity holds the identity of that record."""
    identity = model.identity(f)
    seen = {identity}
    while (target := model.type(identity)).kind == "entity":
        try:
            identity = model.identity(identity)
        except Problem as further:
            # The place is the field whose column has no type.
            raise Problem(f.file, f.line, f"{f.name}: {further.message}") from None
        if identity in seen:
            raise Problem(
                f.file,
                f.line,
                f"{f.name}: the identities from {held.name} lead in a circle, so no "
                "value keys its records",
            )
        seen.add(identity)
    return target


def _too_long(name: str) -> bool:
    return len(name.encode()) > NAME_BYTES


def _long_name(name: str) -> str:
    return (
        f"PostgreSQL keeps {NAME_BYTES} bytes of a name, and {name} has "
        f"{len(name.encode())}"
    )


def _quoted(name: str) -> str:
    """A name as PostgreSQL reads it exactly: unquoted, it would fold to lower case,
    and a word such as `order` would not be a name. A Vard name holds no quote."""
    return f'"{name}"'


def _text(value: str) -> str:
    """A text as an SQL literal."""
    return "'" + value.replace("'", "''") + "'"


plugin = Plugin(generate=generate)
