"""Compare an application model with an existing database and its input
schemas: `vard compare`.

The tables come from a Drizzle snapshot, the JSON file that `drizzle-kit generate`
writes to the `meta` folder of its migrations (version 7, PostgreSQL). The input
schemas come from a JSON object that maps each module path to the JSON Schema of
each schema it exports, as an input of a request: Zod's `z.toJSONSchema` with
`io: "input"`, or Pydantic's `model_json_schema(mode="validation")`. A mapping file
in TOML ties the model to both:

    names = "as_written"                         optional: a field's property is
                                                 named as the field is, not in
                                                 camelCase
    [tables.Order]                               one section per entity
    table = "orders"
    columns = { product = "product_id" }         a field stored under another name
    references = { customer_name = "customer_id" }  a name that stands for a reference
                                                 to an entity outside the model; a
                                                 list names several columns
    out_of_scope = ["sort_position"]           columns the model leaves out

    [[inputs]]                                   one entry per schema and input
    schema = "src/schemas/orders.ts#orderUpdateInput"
    input = "OrderPatch"
    at = "data"                                  the property that holds the fields
    params = ["id"]                              properties for the event's other
                                                 parameters
    out_of_scope = ["internalNote"]                 properties the model leaves out
    properties = { customer_name = "customerId" }  a field's property, where the
                                                 column's name in camelCase is not it
    [[structs]]                                  as an input, with struct = "Span"
                                                 and no params
    [[enums]]                                    schema, enum = "Kind", and at

The mapping names each entity and input as the model's entry file sees it, and a
type name resolves in the scope of the file that wrote it.

For each stored field the table comparison checks the column's type, whether it
may be null, and its default. A column that the database supplies must be an
identity; an identity may also be chosen by a client or the host. A field that
`references` lists is compared by presence only, and only when it names one
column. A `live` field that `references` does not list is not stored, so it is
skipped. A column that no field, `references` entry, or `out_of_scope` entry
covers is reported.

For each field of an input the schema comparison checks that the schema has its
property, that the schema requires the property exactly when the input cannot
omit the field (a struct's field can be omitted when it may be absent or has a
default), that it accepts null exactly when the field may be absent, that a
list's items accept null exactly when they may be absent, and the property's
type, with a text's length limit and an enum's values. A field
that `references` lists is compared by presence only. A property that no field,
`params` entry, or `out_of_scope` entry covers is reported. Conditions that a
JSON Schema cannot hold, such as Zod refinements, are not compared. A struct is
compared as an input is, and an enum's schema must accept its values. A `$ref` to a
place in the same exported schema, as Pydantic writes for every enum and nested
model, is followed wherever the comparison reads a schema.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation

from vard import application, toml_reader
from vard import model as m

MAPPING_KEYS = {"table", "columns", "references", "out_of_scope"}
INPUT_KEYS = {"schema", "input", "at", "params", "out_of_scope", "properties"}
STRUCT_KEYS = {"schema", "struct", "at", "out_of_scope", "properties"}
ENUM_KEYS = {"schema", "enum", "at"}
# How a field's property is named, when the entry's properties do not name it.
NAMES = {"camel_case", "as_written"}
# The JSON Schema types that hold each scalar type of the notation.
SCHEMA_TYPES = {
    "text": {"string"},
    "decimal": {"string", "number"},
    "int": {"integer"},
    "bool": {"boolean"},
    "date": {"string"},
    "timestamp": {"string"},
}
# The column types that hold each scalar type of the notation.
SCALARS = {
    "int": {"integer", "bigint", "smallint"},
    "bool": {"boolean"},
    "date": {"date"},
    "timestamp": {"timestamp with time zone"},
    "json": {"jsonb", "json"},
}


class CompareError(Exception):
    """The comparison cannot run: an unreadable or malformed input, or a model
    that `vard check` rejects."""


@dataclass(frozen=True)
class Difference:
    subject: str  # the entity or the input
    name: str  # the field, or the column or property that no field covers
    message: str


@dataclass
class Section:
    """One entity against its table, or one input against a schema."""

    subject: str  # the entity or the input
    against: str  # "table orders", or "schema MODULE#EXPORT, at PATH"
    differences: list[Difference] = field(default_factory=list)


@dataclass
class Report:
    sections: list[Section] = field(default_factory=list)
    out_of_scope: int = 0  # columns the mapping leaves out
    properties_out_of_scope: int = 0

    @property
    def differences(self) -> list[Difference]:
        return [d for section in self.sections for d in section.differences]


def load_json(path: str) -> dict:
    """A JSON file whose top is an object, as both a snapshot and a schemas file are."""
    try:
        with open(path, "rb") as f:
            data = json.load(f)
    except OSError as e:
        raise CompareError(f"cannot read {path}: {e.strerror}") from e
    except ValueError as e:
        raise CompareError(f"{path} is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise CompareError(f"{path} holds no JSON object")
    return data


def load_mapping(path: str) -> object:
    try:
        with open(path, "rb") as f:
            return toml_reader.load(f)
    except OSError as e:
        raise CompareError(f"cannot read {path}: {e.strerror}") from e
    except ValueError as e:
        raise CompareError(f"{path} is not TOML: {e}") from e


def compare(
    model: application.Model,
    mapping: object,
    snapshot: object | None = None,
    schemas: object | None = None,
) -> Report:
    """Compare the model with a Drizzle snapshot's tables, with input schemas, or
    with both."""
    problems, checker = application.analyze(model)
    if problems:
        raise CompareError(
            f"vard check reports {len(problems)} problems in {model.entry}; fix them first"
        )
    sections, entries, names = _mapping(mapping)
    entities = {}
    for entity, section in sections.items():
        decl = checker.lookup(entity, model.entry)
        if decl is None or not isinstance(decl.obj, m.Shape) or not decl.obj.is_entity:
            raise CompareError(f"{model.entry} sees no entity {entity}")
        entities[entity] = decl.obj
    report = Report()
    if snapshot is not None:
        tables, enums = _snapshot(snapshot)
        for entity, section in sections.items():
            table = _table(tables, section["table"], entity)
            found = Section(entity, f"table {section['table']}")
            report.sections.append(found)
            _Entity(
                checker, enums, report, found, entities[entity], table, section
            ).compare()
    if schemas is not None:
        if not isinstance(schemas, dict) or not all(
            isinstance(v, dict) for v in schemas.values()
        ):
            raise CompareError(
                "the schemas file must map module paths to their exported schemas"
            )
        for entry in entries:
            kind = next(k for k in ("input", "struct", "enum") if k in entry)
            decl = checker.lookup(entry[kind], model.entry)
            obj = decl.obj if decl is not None else None
            if not (
                (kind == "input" and isinstance(obj, m.Input))
                or (kind == "struct" and isinstance(obj, m.Shape) and not obj.is_entity)
                or (kind == "enum" and isinstance(obj, m.Enum))
            ):
                raise CompareError(f"{model.entry} sees no {kind} {entry[kind]}")
            target, doc = _schema_at(schemas, entry)
            shown = entry["schema"] + (f", at {entry['at']}" if "at" in entry else "")
            found = Section(entry[kind], f"schema {shown}")
            report.sections.append(found)
            if isinstance(obj, m.Enum):
                problem = _enum_problem(obj, target)
                if problem is not None:
                    found.differences.append(Difference(obj.name, "values", problem))
                continue
            if not isinstance(target.get("properties"), dict):
                raise CompareError(
                    f"{entry['schema']} at {entry.get('at') or 'its top'} is no object"
                )
            fields = (
                checker.input_fields(obj)
                if isinstance(obj, m.Input)
                else {
                    f.name: replace(f.type, optional=True)
                    if f.default is not None
                    else f.type
                    for f in obj.fields  # type: ignore[union-attr]
                }
            )
            _Fields(
                checker,
                report,
                found,
                entry[kind],
                fields,
                checker.shape_of(obj),
                target,
                doc,
                entry,
                sections,
                names,
            ).compare()
    return report


def _mapping(mapping: object) -> tuple[dict[str, dict], list[dict], str]:
    """The entity sections, the input, struct, and enum entries of a mapping, each
    checked, and how a field's property is named."""
    if not isinstance(mapping, dict):
        raise CompareError("the mapping is not a TOML table")
    unknown = mapping.keys() - {"tables", "inputs", "structs", "enums", "names"}
    if unknown:
        raise CompareError(f"the mapping has unknown keys {sorted(unknown)}")
    tables = mapping.get("tables", {})
    if not isinstance(tables, dict):
        raise CompareError("the mapping's tables must be a table of entities")
    names = mapping.get("names", "camel_case")
    if not isinstance(names, str) or names not in NAMES:
        raise CompareError(
            "the mapping's names is camel_case, the default, or as_written"
        )
    sections = {entity: _section(entity, section) for entity, section in tables.items()}
    entries = []
    for table, kind, keys in (
        ("inputs", "input", INPUT_KEYS),
        ("structs", "struct", STRUCT_KEYS),
        ("enums", "enum", ENUM_KEYS),
    ):
        listed = mapping.get(table, [])
        if not isinstance(listed, list):
            raise CompareError(f"the mapping's {table} must be an array of tables")
        entries.extend(
            _schema_entry(f"[[{table}]] entry {i + 1}", entry, kind, keys)
            for i, entry in enumerate(listed)
        )
    return sections, entries, names


def _schema_entry(where: str, entry: object, kind: str, keys: set[str]) -> dict:
    if not isinstance(entry, dict):
        raise CompareError(f"{where} is not a table")
    unknown = entry.keys() - keys
    if unknown:
        raise CompareError(f"{where} has unknown keys {sorted(unknown)}")
    schema = entry.get("schema")
    if not isinstance(schema, str) or "#" not in schema:
        raise CompareError(f"{where} needs a schema written MODULE#EXPORT")
    if not isinstance(entry.get(kind), str):
        raise CompareError(
            f"{where} needs {'an' if kind[0] in 'aeiou' else 'a'} {kind}"
        )
    if not isinstance(entry.get("at", ""), str):
        raise CompareError(f"{where}: at must be a property path")
    for key in ("params", "out_of_scope"):
        names = entry.get(key, [])
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise CompareError(f"{where}: {key} must list property names")
    properties = entry.get("properties", {})
    if not isinstance(properties, dict) or not all(
        isinstance(n, str) for n in properties.values()
    ):
        raise CompareError(f"{where}: properties must map fields to property names")
    return entry


class _Document:
    """An exported schema, whose `$ref` pointers into itself, such as
    `#/$defs/MentionKind`, a comparison follows: Pydantic writes every enum and every
    nested model that way."""

    def __init__(self, name: str, root: dict):
        self.name = name
        self.root = root

    def resolve(self, schema: dict, seen: tuple[str, ...] = ()) -> dict:
        """schema with its `$ref` replaced by the schema it points to, whose keys the
        other keys beside `$ref` add to or replace."""
        ref = schema.get("$ref")
        if ref is None:
            return schema
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise CompareError(f"{self.name} refers to {ref}, outside its schema")
        if ref in seen:
            raise CompareError(f"{self.name} refers to {ref} through itself")
        target: object = self.root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                raise CompareError(
                    f"{self.name} refers to {ref}, which it does not hold"
                )
            target = target[part]
        if not isinstance(target, dict):
            raise CompareError(f"{self.name} refers to {ref}, which is no schema")
        resolved = self.resolve(target, (*seen, ref))
        beside = {k: v for k, v in schema.items() if k != "$ref"}
        for key in ("anyOf", "oneOf"):
            # Both hold for the value, and one would take the place of the other.
            if key in resolved and key in beside:
                raise CompareError(
                    f"{self.name} holds the key {key} beside its reference to {ref}, "
                    "which holds that key too; the comparison cannot read the two "
                    "together"
                )
        return _both(resolved, beside)

    def unwrap(self, schema: dict) -> tuple[dict, bool]:
        """A property's schema, its `$ref` followed, without its null option, and
        whether it accepts null. The options of an `anyOf` or a `oneOf` count with
        those of each option that is itself one, as a nullable `$ref` among other
        options is, each option's `$ref` followed."""
        ref = schema.get("$ref")
        seen = (ref,) if isinstance(ref, str) else ()
        schema = self.resolve(schema)
        for key in ("anyOf", "oneOf"):
            options = schema.get(key)
            if isinstance(options, list):
                schema = {**schema, key: self.options(options, key, seen)}
        found, nullable = _unwrap(schema)
        return self.resolve(found), nullable

    def options(self, options: list, key: str, seen: tuple[str, ...] = ()) -> list:
        """The options of a union, each `$ref` followed. In an `anyOf`, an option
        that is itself an `anyOf` is spread into its options, each under the keys
        beside them, an option that refers back to a union being spread adds nothing
        to it, as `SelfString = str | SelfString` accepts only texts, and one option
        twice is one option. A `oneOf` keeps its options as they are, because a value
        of two of them is none of its values: an option that is itself a `oneOf` is
        one option, and an option that it holds twice accepts no value, which no
        field states, so it stops the comparison."""
        found = []
        for option in options:
            if not isinstance(option, dict):
                found.append(option)
                continue
            ref = option.get("$ref")
            if isinstance(ref, str) and ref in seen:
                continue
            option = self.resolve(option)
            inner = option.get(key) if key == "anyOf" else None
            if isinstance(inner, list):
                beside = {k: v for k, v in option.items() if k != key}
                within = (*seen, ref) if isinstance(ref, str) else seen
                found.extend(
                    _both(o, beside) if isinstance(o, dict) else o
                    for o in self.options(inner, key, within)
                )
            else:
                found.append(option)
        unique: dict[str, object] = {}
        for option in found:
            shown = json.dumps(option, sort_keys=True)
            if key == "oneOf" and shown in unique:
                raise CompareError(
                    f"{self.name} holds the option {shown} twice in a oneOf, which "
                    "accepts no value of that option"
                )
            unique.setdefault(shown, option)
        return list(unique.values())


def _schema_at(schemas: dict, entry: dict) -> tuple[dict, _Document]:
    """The schema that an entry compares, at its path, and the document it stands in."""
    module, export = entry["schema"].rsplit("#", 1)
    schema = schemas.get(module, {}).get(export)
    if not isinstance(schema, dict):
        raise CompareError(f"the schemas file has no {entry['schema']}")
    doc = _Document(entry["schema"], schema)
    path = entry.get("at", "")
    for name in path.split(".") if path else []:
        schema = doc.unwrap(schema)[0].get("properties", {}).get(name)
        if not isinstance(schema, dict):
            raise CompareError(f"{entry['schema']} has no property {path}")
    return doc.unwrap(schema)[0], doc


def _unwrap(schema: dict) -> tuple[dict, bool]:
    """A property's schema without its null option, and whether it accepts null. A
    key beside the options, such as a `maxLength` beside a `$ref`, holds for the
    option that is left, and a null option accepts null only when the keys beside the
    options do, and an `enum` or a `const` of its own does: a null option that keeps
    null out accepts no value, and is no option. A `oneOf` with two options that
    accept null accepts no null. A `type` that lists one type is that type."""
    for key in ("anyOf", "oneOf"):
        options = schema.get(key)
        if isinstance(options, list):
            rest, nulls = [], 0
            for option in options:
                if isinstance(option, dict) and option.get("type") == "null":
                    own = {k: v for k, v in option.items() if k != "type"}
                    nulls += _admits_null(own)
                else:
                    rest.append(option)
            beside = {k: v for k, v in schema.items() if k != key}
            nullable = (nulls == 1 if key == "oneOf" else nulls > 0) and _admits_null(
                beside
            )
            beside = _one_type(beside)[0]
            if len(rest) == 1 and isinstance(rest[0], dict):
                return _both(rest[0], beside), nullable
            return {**beside, key: rest}, nullable
    found, listed = _one_type(schema)
    beside = {k: v for k, v in schema.items() if k != "type"}
    return found, listed and _admits_null(beside)


def _one_type(schema: dict) -> tuple[dict, bool]:
    """schema with a `type` that lists types without the null of the list, a list of
    one type as that type, and whether the list held null."""
    kind = schema.get("type")
    if not isinstance(kind, list):
        return schema, False
    rest = [k for k in kind if k != "null"]
    return dict(schema, type=rest[0] if len(rest) == 1 else rest), len(rest) < len(kind)


def _admits_null(beside: dict) -> bool:
    """Whether the keys beside a schema's options let null through: a `type`, an
    `enum`, or a `const` beside them holds for the value of every option."""
    kind = beside.get("type")
    if kind is not None and "null" not in (kind if isinstance(kind, list) else [kind]):
        return False
    values = beside.get("enum")
    if isinstance(values, list) and None not in values:
        return False
    return "const" not in beside or beside["const"] is None


# The limits that hold together when two schemas both bound one value: the stricter
# of each pair holds.
_TIGHTER = {"maxLength": min, "maxItems": min, "minLength": max, "minItems": max}


def _both(schema: dict, beside: dict) -> dict:
    """schema with the keys beside it, which apply to the same value: a type of both
    is a type that both accept, a limit of both is the stricter one, a pattern of
    both keeps both patterns, and the values of both are those that both accept."""
    found = {**schema, **beside}
    if "type" in schema and "type" in beside:
        found["type"] = _common_types(schema["type"], beside["type"])
    for key, stricter in _TIGHTER.items():
        a, b = schema.get(key), beside.get(key)
        if isinstance(a, int) and isinstance(b, int):
            found[key] = stricter(a, b)
    a, b = schema.get("pattern"), beside.get("pattern")
    if a is not None and b is not None and a != b:
        found["pattern"] = [*_patterns(a), *_patterns(b)]
    a, b = schema.get("enum"), beside.get("enum")
    if isinstance(a, list) and isinstance(b, list):
        found["enum"] = [v for v in a if v in b]
    if "const" in schema and "const" in beside and schema["const"] != beside["const"]:
        found["enum"] = []
    return found


def _common_types(a: object, b: object) -> object:
    """The types that two `type` keys both accept: one type, or a list of them, which
    is empty when no value has a type of both. An integer is a number."""
    first = a if isinstance(a, list) else [a]
    second = b if isinstance(b, list) else [b]

    def within(kind: object, types: list) -> bool:
        return kind in types or (kind == "integer" and "number" in types)

    found = [kind for kind in first if within(kind, second)]
    found += [kind for kind in second if within(kind, first) and kind not in found]
    return found[0] if len(found) == 1 else found


def _several(schema: dict) -> bool:
    """Whether a schema still holds a union: more options are left than one beside
    null, or an option of a `oneOf` is itself a union."""
    return "anyOf" in schema or "oneOf" in schema


def _patterns(pattern: object) -> list:
    if pattern is None:
        return []
    return list(pattern) if isinstance(pattern, list) else [pattern]


def _camel(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(part[:1].upper() + part[1:] for part in rest)


def _snapshot(snapshot: object) -> tuple[dict, dict[str, list[str]]]:
    """The tables and the enum values of a snapshot, checked for the parts the
    comparison reads."""

    def bad(why: str) -> CompareError:
        return CompareError(f"not a Drizzle snapshot: {why}")

    if not isinstance(snapshot, dict):
        raise bad("its top level is not an object")
    tables = snapshot.get("tables")
    if not isinstance(tables, dict):
        raise bad("it has no tables object")
    for key, table in tables.items():
        if not (
            isinstance(table, dict)
            and isinstance(table.get("name"), str)
            and isinstance(table.get("columns"), dict)
        ):
            raise bad(f"table {key} needs a name and columns")
        for name, column in table["columns"].items():
            if not (
                isinstance(column, dict)
                and isinstance(column.get("type"), str)
                and isinstance(column.get("notNull"), bool)
            ):
                raise bad(f"column {key}.{name} needs a type and notNull")
    enums = snapshot.get("enums", {})
    if not isinstance(enums, dict):
        raise bad("its enums are not an object")
    values: dict[str, list[str]] = {}
    for key, enum in enums.items():
        if not (
            isinstance(enum, dict)
            and isinstance(enum.get("name"), str)
            and isinstance(enum.get("values"), list)
        ):
            raise bad(f"enum {key} needs a name and values")
        values[f"{enum.get('schema') or 'public'}.{enum['name']}"] = enum["values"]
    return tables, values


def _section(entity: str, section: object) -> dict:
    """One entity's mapping, checked for the shape of each key."""
    if not isinstance(section, dict) or not isinstance(section.get("table"), str):
        raise CompareError(f"[{entity}] needs a table")
    unknown = section.keys() - MAPPING_KEYS
    if unknown:
        raise CompareError(f"[{entity}] has unknown keys {sorted(unknown)}")
    columns = section.get("columns", {})
    if not isinstance(columns, dict) or not all(
        isinstance(c, str) for c in columns.values()
    ):
        raise CompareError(f"[{entity}] columns must map fields to column names")
    references = section.get("references", {})
    if not isinstance(references, dict) or not all(
        isinstance(c, str)
        or (isinstance(c, list) and c and all(isinstance(x, str) for x in c))
        for c in references.values()
    ):
        raise CompareError(
            f"[{entity}] references must map fields to a column name or a list of them"
        )
    out = section.get("out_of_scope", [])
    if not isinstance(out, list) or not all(isinstance(c, str) for c in out):
        raise CompareError(f"[{entity}] out_of_scope must list column names")
    return section


def _table(tables: dict, name: str, entity: str) -> dict:
    found = [t for t in tables.values() if t["name"] == name]
    if len(found) != 1:
        where = "no" if not found else "more than one"
        raise CompareError(f"[{entity}] the snapshot has {where} table {name}")
    return found[0]


class _Entity:
    def __init__(self, checker, enums, report, found, shape, table, section):
        self.c = checker  # resolves a type name in the scope of its file
        self.enums: dict[str, list[str]] = enums
        self.report: Report = report
        self.found: Section = found
        self.shape: m.Shape = shape
        self.columns: dict[str, dict] = table["columns"]
        self.renamed: dict[str, str] = section.get("columns", {})
        self.references: dict[str, list[str]] = {
            name: [c] if isinstance(c, str) else c
            for name, c in section.get("references", {}).items()
        }
        self.out_of_scope: list[str] = section.get("out_of_scope", [])
        fields = {f.name for f in shape.fields}
        for key, entries in (
            ("columns", self.renamed),
            ("references", self.references),
        ):
            for name, columns in entries.items():
                if name not in fields:
                    raise CompareError(f"[{shape.name}] {key}: no field {name}")
                for column in [columns] if isinstance(columns, str) else columns:
                    self.column(column)
        for column in self.out_of_scope:
            self.column(column)

    def column(self, name: str) -> dict:
        if name not in self.columns:
            raise CompareError(f"[{self.shape.name}] the table has no column {name}")
        return self.columns[name]

    def differ(self, name: str, message: str) -> None:
        self.found.differences.append(Difference(self.shape.name, name, message))

    def compare(self) -> None:
        covered = set(self.out_of_scope)
        self.report.out_of_scope += len(self.out_of_scope)
        for f in self.shape.fields:
            if f.name in self.references:
                columns = self.references[f.name]
                covered.update(columns)
                if len(columns) == 1:
                    self.presence(f, f.name, self.columns[columns[0]])
                continue
            if f.live:
                continue
            column = self.renamed.get(f.name, f.name)
            if column not in self.columns:
                self.differ(f.name, f"the table has no column {column}")
                continue
            covered.add(column)
            name = f.name if column == f.name else f"{f.name} ({column})"
            self.stored(f, name, self.columns[column])
        for column in self.columns:
            if column not in covered:
                self.differ(column, "no field stores this column")

    def stored(self, f: m.AppField, name: str, column: dict) -> None:
        expected = self.column_type(f.type, self.c.bound(f.type, f.max_length))
        if expected is None:
            self.differ(
                name,
                f"no rule compares a field of type {self.written(f)} with a column",
            )
        elif not self.fits(expected, column):
            self.differ(
                name,
                f"the column's type is {self.shown_type(column)}; "
                f"the field's is {self.written(f)}",
            )
        self.presence(f, name, column)
        self.default(f, name, column)
        if "identity" in column and not f.identity:
            self.differ(
                name, "the database supplies the column; the field is no identity"
            )

    def presence(self, f: m.AppField, name: str, column: dict) -> None:
        if f.type.optional and column["notNull"]:
            self.differ(name, "the field may be absent; the column is not null")
        elif not f.type.optional and not column["notNull"]:
            self.differ(name, "the field is required; the column may be null")

    def named(self, t: m.TypeRef) -> tuple[m.TypeRef, object | None]:
        return _named(self.c, t)

    def column_type(self, t: m.TypeRef, max_length: int | None) -> object:
        """What a column of type t holds: a set of column types, an enum, or a list
        of either. None when the comparison has no rule for the type."""
        t, obj = self.named(t)
        if isinstance(obj, m.Enum):
            return None if obj.carries else obj
        if isinstance(obj, m.Shape):
            ident = next((g for g in obj.fields if g.identity), None)
            if ident is None:
                return None
            return self.column_type(
                ident.type, self.c.bound(ident.type, ident.max_length)
            )
        if obj is not None:
            return None
        if t.name == "text":
            return {f"varchar({max_length})"} if max_length else {"text"}
        if t.name == "decimal":
            return {f"numeric({t.precision}, {t.scale})"}
        if t.name in SCALARS:
            return SCALARS[t.name]
        if t.name == "list" and t.item is not None:
            inner = self.column_type(t.item, self.c.bound(t.item))
            return None if inner is None else ("list", inner)
        return None

    def fits(self, expected: object, column: dict) -> bool:
        kind: str = column["type"]
        if isinstance(expected, tuple):
            if not kind.endswith("[]"):
                return False
            return self.fits(expected[1], dict(column, type=kind[:-2]))
        if isinstance(expected, m.Enum):
            values = self.enums.get(f"{column.get('typeSchema') or 'public'}.{kind}")
            return values == [v.name for v in expected.values]
        assert isinstance(expected, set)
        return kind in expected

    def shown_type(self, column: dict) -> str:
        kind: str = column["type"]
        schema = column.get("typeSchema") or "public"
        values = self.enums.get(f"{schema}.{kind.removesuffix('[]')}")
        return f"{kind} {values}" if values is not None else kind

    def written(self, f: m.AppField) -> str:
        t, obj = self.named(f.type)
        if isinstance(obj, m.Enum):
            return f"{obj.name} {[v.name for v in obj.values]}"
        if t.name == "decimal":
            return f"decimal({t.precision}, {t.scale})"
        if t.name == "list" and t.item is not None:
            return f"list[{t.item.name}]"
        limit = self.c.bound(f.type, f.max_length)
        return f"text({limit})" if limit else t.name

    def default(self, f: m.AppField, name: str, column: dict) -> None:
        if "identity" in column:
            return
        has = "default" in column
        if f.default is None and has:
            self.differ(
                name,
                f"the column defaults to {column['default']}; the field has no default",
            )
        elif f.default is not None and not has:
            self.differ(name, "the field has a default; the column has none")
        elif f.default is not None and not _same_default(f.default, column["default"]):
            self.differ(
                name,
                f"the column defaults to {column['default']}; "
                f"the field to {_shown(f.default)}",
            )


def _named(checker, t: m.TypeRef) -> tuple[m.TypeRef, object | None]:
    """The type t names through aliases, and the enum or shape it declares,
    resolved in the scope of the file that wrote each name."""
    found, decl = checker.unalias(t)
    if found is None:  # an alias cycle, which `vard check` reports
        raise CompareError(f"the alias {t.name} names itself")
    return found, decl.obj if decl is not None and decl.kind == "type" else None


class _Fields:
    """One input or struct against the object schema that holds its fields."""

    def __init__(
        self,
        checker,
        report: Report,
        found: Section,
        subject: str,
        fields: dict[str, m.TypeRef],
        shape: m.Shape | None,
        schema: dict,
        doc: _Document,
        entry: dict,
        sections: dict[str, dict],
        naming: str,
    ):
        self.c = checker
        self.report = report
        self.found = found
        self.name = subject
        self.doc = doc
        # Each field's type; `?` marks a field that the schema may omit.
        self.fields = fields
        self.declared: dict[str, m.AppField] = (
            {f.name: f for f in shape.fields} if shape is not None else {}
        )
        section = sections.get(shape.name, {}) if shape is not None else {}
        renamed: dict[str, str] = section.get("columns", {})
        references: dict[str, object] = section.get("references", {})
        self.references = set(references)
        self.props: dict[str, dict] = schema["properties"]
        self.required = set(schema.get("required", []))
        overrides: dict[str, str] = entry.get("properties", {})
        for name in overrides:
            if name not in self.fields:
                raise CompareError(f"{self.name} has no field {name}")
        self.names: dict[str, str] = {}
        for name in self.fields:
            column = renamed.get(name)
            reference = references.get(name)
            if column is None and isinstance(reference, str):
                column = reference
            self.names[name] = overrides.get(name) or (
                name if naming == "as_written" else _camel(column or name)
            )
        self.other = [*entry.get("params", []), *entry.get("out_of_scope", [])]
        for prop in self.other:
            if prop not in self.props:
                raise CompareError(f"{entry['schema']} has no property {prop}")
        self.report.properties_out_of_scope += len(entry.get("out_of_scope", []))

    def differ(self, name: str, message: str) -> None:
        self.found.differences.append(Difference(self.name, name, message))

    def compare(self) -> None:
        covered = set(self.other)
        for name, t in self.fields.items():
            prop = self.names[name]
            label = name if prop == name else f"{name} ({prop})"
            if prop not in self.props:
                self.differ(label, f"the schema has no property {prop}")
                continue
            covered.add(prop)
            schema, nullable = self.doc.unwrap(self.props[prop])
            if prop in self.required and t.optional:
                self.differ(label, "the schema requires it; the input may omit it")
            elif prop not in self.required and not t.optional:
                self.differ(label, "the schema may omit it; the input requires it")
            declared = self.declared.get(name)
            absent = declared is not None and declared.type.optional
            if nullable and not absent:
                self.differ(
                    label, "the schema accepts null; the field cannot be absent"
                )
            elif absent and not nullable:
                self.differ(label, "the schema rejects null; the field may be absent")
            if name in self.references:
                continue
            limit = (
                self.c.bound(declared.type, declared.max_length)
                if declared is not None
                else None
            )
            problem = self.problem(t, limit, schema)
            if problem is not None:
                self.differ(label, problem)
        for prop in self.props:
            if prop not in covered:
                self.differ(prop, "the input has no field for this property")

    def problem(self, t: m.TypeRef, limit: int | None, schema: dict) -> str | None:
        """How a property's schema differs from a field's type, if it does."""
        t, obj = _named(self.c, t)
        kind = schema.get("type")
        shown = json.dumps(schema, sort_keys=True)
        if t.name != "json" and _several(schema):
            # A key beside the options, such as a `type`, does not say what they accept.
            return (
                f"no rule compares this field with a schema of several options: {shown}"
            )
        if isinstance(obj, m.Enum):
            return _enum_problem(obj, schema)
        if isinstance(obj, m.Shape):
            ident = next((f for f in obj.fields if f.identity), None)
            if ident is None:
                return f"no rule compares a field of type {obj.name} with a schema"
            limit = self.c.bound(ident.type, ident.max_length)
            return self.problem(ident.type, limit, schema)
        if t.name == "list" and t.item is not None:
            items = schema.get("items")
            if kind != "array" or not isinstance(items, dict):
                return f"the schema is {shown}; the field's type is list[{t.item.name}]"
            item, nullable = self.doc.unwrap(items)
            if nullable and not t.item.optional:
                return "the schema accepts a null item; no item can be absent"
            if t.item.optional and not nullable:
                return "the schema rejects a null item; an item may be absent"
            return self.problem(t.item, self.c.bound(t.item), item)
        if t.name == "json":
            # A record of any keys, or a schema that says nothing of its value.
            if kind in ("object", None):
                return None
            return f"the schema is {shown}; the field's type is json"
        if t.name not in SCHEMA_TYPES:
            return f"no rule compares a field of type {t.name} with a schema"
        # A `type` that lists several types accepts a value of each.
        kinds = kind if isinstance(kind, list) else [kind]
        if not kinds or not all(
            isinstance(k, str) and k in SCHEMA_TYPES[t.name] for k in kinds
        ):
            return f"the schema is {shown}; the field's type is {t.name}"
        if t.name == "text":
            most = schema.get("maxLength")
            if most is not None and limit is None:
                return f"the schema allows at most {most} characters; the field has no limit"
            if most is None and limit is not None:
                return (
                    f"the schema has no length limit; the field allows at most {limit}"
                )
            if most != limit:
                return f"the schema allows at most {most} characters; the field at most {limit}"
        return None


def _enum_problem(enum: m.Enum, schema: dict) -> str | None:
    """How a schema differs from an enum's values, if it does. The schema accepts the
    texts of its `enum` that equal its `const`, if it has one, and that its length
    limits and its pattern let through."""
    if enum.carries:
        return f"no rule compares a field of type {enum.name} with a schema"
    values = schema.get("enum")
    if "const" in schema:
        listed = values if isinstance(values, list) else [schema["const"]]
        values = [v for v in listed if v == schema["const"]]
    declared = [v.name for v in enum.values]
    if schema.get("type") != "string" or not isinstance(values, list):
        shown = json.dumps(schema, sort_keys=True)
        return f"the schema is {shown}; the field's type is {enum.name}"
    accepted = [v for v in values if _accepts(schema, v)]
    if set(accepted) != set(declared):
        return (
            f"the schema accepts {sorted(map(str, accepted))}; {enum.name} has "
            f"{sorted(declared)}"
        )
    return None


def _accepts(schema: dict, value: object) -> bool:
    """Whether a string schema's length limits and pattern let a text through; a
    length counts characters, as JSON Schema counts them."""
    if not isinstance(value, str):
        return False
    most, least = schema.get("maxLength"), schema.get("minLength")
    if isinstance(most, int) and len(value) > most:
        return False
    if isinstance(least, int) and len(value) < least:
        return False
    for pattern in _patterns(schema.get("pattern")):
        if not isinstance(pattern, str):
            continue
        try:
            if re.search(pattern, value) is None:
                return False
        except re.error as e:
            raise CompareError(
                f"the schema's pattern {pattern!r} is no pattern that Python reads: {e}"
            ) from e
    return True


def _literal(e: m.Expr) -> object:
    match e:
        case m.Str(value=v) | m.Bool(value=v):
            return v
        case m.Int(value=v):
            return Decimal(v)
        case m.Neg(expr=m.Int(value=v)):
            return -Decimal(v)
        case m.Dec(text=text):
            return Decimal(text)
        case m.Neg(expr=m.Dec(text=text)):
            return -Decimal(text)
    return None


def _same_default(e: m.Expr, default: object) -> bool:
    """Whether a field's default equals a column's, as a snapshot writes it: a JSON
    boolean or number, or SQL text such as 'draft' or '1'."""
    value = _literal(e)
    if value is None:
        return False
    if isinstance(value, bool) or isinstance(default, bool):
        return value is default
    if isinstance(default, (int, float)):
        text = str(default)
    elif isinstance(default, str):
        quoted = len(default) > 1 and default[0] == default[-1] == "'"
        text = default[1:-1] if quoted else default
    else:
        return False
    if isinstance(value, Decimal):
        try:
            return Decimal(text) == value
        except InvalidOperation:
            return False
    return value == text


def _shown(e: m.Expr) -> str:
    value = _literal(e)
    if value is None:
        return "an expression"
    if isinstance(value, bool):
        return str(value).lower()
    return f'"{value}"' if isinstance(value, str) else str(value)
