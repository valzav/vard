# The tables plugin

The plugin `tables` writes the PostgreSQL tables of the states of a Vard application model: one `CREATE TABLE` statement for each state, in the model's order. The statements apply to an empty database. They are the schema that the model states, and never a migration: a migration tool compares them with a database and writes the change. The same model gives the same text, byte for byte, whatever the path of its file.

The plugin is the package `vard-tables`, in the folder `plugins/tables` of the Vard repository. [docs/generators.md](../../docs/generators.md) says what a generator is, and [docs/cli.md](../../docs/cli.md#vard-generate) describes `vard generate`, the command that runs it.

## Use

Install the package where Vard is installed, from the same commit of the repository. With uv, a project names both in its `pyproject.toml`:

```toml
[project]
dependencies = ["vard", "vard-tables"]

[tool.uv.sources]
vard = { git = "https://github.com/valzav/vard.git", rev = "COMMIT" }
vard-tables = { git = "https://github.com/valzav/vard.git", rev = "COMMIT", subdirectory = "plugins/tables" }
```

Name the plugin in the project's `vard.toml`, with the model's file and the file that takes the tables. Both paths are relative to the folder of `vard.toml`, both are required, and the table takes no other key:

```toml
[plugins.tables]
model = "model.vard"
out = "schema.sql"
```

```sh
uv run vard generate tables
```

The command writes the file only when the model has a schema, so a model with a problem leaves the file as it was. The plugin needs no Postgres server.

## The mapping

```vard
describe Journal

enum Kind:
    started
    call

entity Line:
    seq: int identity
    at: timestamp
    kind: Kind
    agent: text(64)?

state lines: set[Line]
    invariant:
        all l in lines:
            when l.kind == "call":
                exists l.agent
```

```sql
CREATE TABLE "lines" (
    "seq" integer NOT NULL,
    "at" timestamp with time zone NOT NULL,
    "kind" text NOT NULL CHECK ("kind" IN (
        'started',
        'call'
    )),
    "agent" varchar(64),
    PRIMARY KEY ("seq")
);
```

- **A state** that owns an entity's records, `state NAME: set[T]`, is one table, named as the state. An entity that no state holds has no table.
- **A field** is one column, named as the field, in the order of the entity's fields. A field of a field group is a column as any other field is.
- **The identity** is the primary key. A key of several fields is the primary key of their columns, in the fields' order. `identity` says nothing about who chooses the value, so the column has no sequence and no default.
- **`T?`** is a column that admits `NULL`. Every other column is `NOT NULL`.
- **A name** stands in double quotes, so the table and its columns have exactly the model's names. Without the quotes, PostgreSQL would fold a name to lower case and refuse a word of SQL, such as `order`. A query writes such a name in double quotes too.

| Type of the field | Column |
|---|---|
| `text` | `text` |
| `text(N)` | `varchar(N)` |
| `int` | `integer`, which has the range of the model's `int` |
| `bool` | `boolean` |
| `decimal(p, s)` | `numeric(p, s)` |
| `date` | `date` |
| `timestamp` | `timestamp with time zone`: `vard snapshot` refuses a timestamp without a time zone |
| An enum | `text`, with a `CHECK` that lists the enum's values, one on each line |
| An entity | The column type of that entity's identity, and where that identity refers to a record of another entity, of the identity of that record |

- **An enum** is not a PostgreSQL enum type. PostgreSQL cannot remove a value of an enum type, and it replaces a `CHECK` as it replaces any constraint. A change of the enum's values therefore changes one constraint, and PostgreSQL then checks the table's rows against it. The column orders its values as text, not in the enum's order.
- **A reference to an entity** is not a foreign key. The model admits a reference that names no record, unless an invariant refuses it ([language-reference.md §4.8](../../docs/language-reference.md#48-states-and-invariants)), so the table admits it too.
- **PostgreSQL fits a written value to its column** where it can: it cuts the spaces at the end of a text that is longer than its `varchar`, and it rounds a `numeric` to its scale and a timestamp to the microsecond. The value that it stores then is a value of the field's type. An application that must refuse the written value checks it before it writes.

## Reading the tables back

The tables state what a record holds, and nothing more. An invariant, a refinement, and a stored default are not in them: `vard decide --state` checks the invariants and the refinements on the state that [vard snapshot](../../docs/cli.md#vard-snapshot) reads, and the application gives a default when it writes a record. A table's columns are the fields of its state's records, each named as the model names it, so `select *` is the state's query in the map:

```toml
[states.lines]
query = "select * from lines"
```

```sh
uv run vard generate tables
uv run vard snapshot model.vard --map state.toml > state.json
uv run vard decide model.vard state.json --state
```

A state named as a relation of PostgreSQL's own catalog, such as `pg_class`, needs its schema in the query, as in `select * from public.pg_class`: PostgreSQL looks a name up in its catalog first.

A column holds some values that a snapshot does not ([Application snapshots](../../docs/cli.md#application-snapshots)), and `vard snapshot` refuses a state that holds one: the `NaN` of a `numeric`, the `infinity` of a date or of a timestamp, and a date or a timestamp before the year 1 or after the year 9999.

## What has no table or column

What has no table or column is an error on stderr, with its file and line, and the command then writes nothing and exits 2, so that no part of a model is left out of its schema in silence. The plugin reports every such field of the model at once:

| In the model | Why it has no table or column |
|---|---|
| A `json` field | A JSON object does not read back with `vard snapshot`, and a column would hold a JSON `null` beside `NULL`. |
| A `list[T]` or a `set[T]` field | A PostgreSQL array admits `NULL` items, which a list and a set of the model do not hold, and repeated items, which a set does not hold. |
| A struct field, and a field whose type is a field group | PostgreSQL has no plain column type for a value with fields. |
| A `live` field | The host refreshes the value from its source, and the model does not name that source. |
| A reference to an entity that no state holds, or that several states hold | The reference has no one identity to take its type from. |
| A reference to an entity whose identities lead in a circle, as an `A` that a `B` keys and a `B` that an `A` keys, or to an entity that such an `A` keys | No value keys its records. |
| An identity of one `bool` field, or of one field whose identities end in a `bool` | A snapshot names a record by its identity as text, so it holds no state that one `bool` keys. A key of several fields may hold a `bool`. |
| A state or a field whose name is longer than 63 bytes | PostgreSQL keeps 63 bytes of a name and drops the rest. |
| A model without a state | An empty schema would tell a migration tool to drop every table. |
| `state NAME: list[T]`, and an enum whose values carry fields | The plugin reads the model as `vard snapshot` does, and that command reads neither. |

The plugin does not check what PostgreSQL itself refuses, with its own message, when the statements are applied:

- a bound outside PostgreSQL's range: `text(0)` and `decimal(2000, 2)` are types of the model;
- a field named as a system column of PostgreSQL, such as `ctid` or `xmin`;
- a state named as the index that PostgreSQL makes for another state's primary key, such as `items_pkey` beside `items`.
