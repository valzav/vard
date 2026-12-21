"""`vard compare --inputs` on a schema that Pydantic prints: `$ref` into `$defs`,
`names = "as_written"`, and `[[structs]]` and `[[enums]]` entries.

fixtures/pydantic/schemas.json is what Pydantic 2 printed, with
`model_json_schema(mode="validation")`, for these models:

    class MentionKind(str, Enum):
        person = "person"
        place = "place"

    class Span(BaseModel):
        start: int
        end: int

    class Mention(BaseModel):
        surface_text: str = Field(max_length=200)
        kind: MentionKind
        note: str | None = None
        span: Span
        tags: list[str] = []
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from vard import application, compare

SCHEMAS = json.loads(
    (Path(__file__).parent / "fixtures/pydantic/schemas.json").read_text()
)
MODEL = """\
describe Probe

enum MentionKind:
    person
    place

entity Mention:
    id: int identity
    surface_text: text(200)
    kind: MentionKind
    note: text?
    tags: list[text] = []

state mentions: set[Mention]

input MentionFields: Mention[-id]

struct Span:
    start: int
    end: int
"""
MAPPING = {
    "names": "as_written",
    "inputs": [
        {
            "schema": "app/models.py#Mention",
            "input": "MentionFields",
            "out_of_scope": ["span"],
        }
    ],
    "structs": [
        {"schema": "app/models.py#Span", "struct": "Span"},
        {"schema": "app/models.py#Mention", "at": "span", "struct": "Span"},
    ],
    "enums": [{"schema": "app/models.py#Mention", "at": "kind", "enum": "MentionKind"}],
}


class Pydantic(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.write(MODEL)

    def write(self, text: str) -> None:
        path = Path(self.dir.name, "probe.vard")
        path.write_text(text)
        self.model = application.load(str(path))

    def differences(
        self, mapping: dict = MAPPING, schemas: dict = SCHEMAS
    ) -> list[str]:
        report = compare.compare(self.model, mapping, schemas=schemas)
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def mention(self) -> tuple[dict, dict]:
        schemas = copy.deepcopy(SCHEMAS)
        return schemas, schemas["app/models.py"]["Mention"]

    def test_the_schema_that_pydantic_prints_matches(self) -> None:
        self.assertEqual(self.differences(), [])

    def test_an_enum_through_its_ref_is_compared(self) -> None:
        schemas, mention = self.mention()
        mention["$defs"]["MentionKind"]["enum"] = ["person", "city"]
        found = (
            "the schema accepts ['city', 'person']; MentionKind has ['person', 'place']"
        )
        self.assertEqual(
            self.differences(schemas=schemas),
            [f"MentionFields.kind: {found}", f"MentionKind.values: {found}"],
        )

    def test_a_ref_beside_other_keys_and_under_null(self) -> None:
        schemas, mention = self.mention()
        mention["properties"]["kind"] = {
            "$ref": "#/$defs/MentionKind",
            "default": "person",
        }
        mention["required"].remove("kind")
        self.write(
            MODEL.replace(
                "    kind: MentionKind\n", '    kind: MentionKind = "person"\n'
            )
        )
        self.assertEqual(self.differences(schemas=schemas), [])
        mention["properties"]["kind"] = {
            "anyOf": [{"$ref": "#/$defs/MentionKind"}, {"type": "null"}],
            "default": None,
        }
        self.write(MODEL.replace("    kind: MentionKind\n", "    kind: MentionKind?\n"))
        self.assertEqual(self.differences(schemas=schemas), [])

    def test_the_items_of_a_list_through_a_ref(self) -> None:
        schemas, mention = self.mention()
        mention["properties"]["tags"]["items"] = {"$ref": "#/$defs/MentionKind"}
        self.write(
            MODEL.replace("tags: list[text] = []", "tags: list[MentionKind] = []")
        )
        self.assertEqual(self.differences(schemas=schemas), [])
        mention["$defs"]["MentionKind"]["enum"] = ["person"]
        self.assertIn(
            "MentionFields.tags: the schema accepts ['person']; MentionKind has "
            "['person', 'place']",
            self.differences(schemas=schemas),
        )

    def test_a_ref_that_the_schema_does_not_hold(self) -> None:
        for ref, message in (
            ("#/$defs/Nothing", "refers to #/$defs/Nothing, which it does not hold"),
            ("other.json#/x", "refers to other.json#/x, outside its schema"),
            ("#/$defs/Loop", "refers to #/$defs/Loop through itself"),
        ):
            with self.subTest(ref=ref):
                schemas, mention = self.mention()
                mention["$defs"]["Loop"] = {"$ref": "#/$defs/Loop"}
                mention["properties"]["kind"] = {"$ref": ref}
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(schemas=schemas)
                self.assertEqual(
                    str(caught.exception), f"app/models.py#Mention {message}"
                )

    def test_names_as_written_or_in_camel_case(self) -> None:
        camel = {**MAPPING, "names": "camel_case"}
        self.assertEqual(
            self.differences(camel),
            [
                (
                    "MentionFields.surface_text (surfaceText): the schema has no property "
                    "surfaceText"
                ),
                "MentionFields.surface_text: the input has no field for this property",
            ],
        )
        without = {k: v for k, v in MAPPING.items() if k != "names"}
        self.assertEqual(self.differences(without), self.differences(camel))
        renamed = copy.deepcopy(MAPPING)
        renamed["inputs"][0]["properties"] = {"note": "remark"}
        schemas, mention = self.mention()
        mention["properties"]["remark"] = mention["properties"].pop("note")
        self.assertEqual(self.differences(renamed, schemas), [])

    def test_a_struct_is_compared_field_by_field(self) -> None:
        schemas = copy.deepcopy(SCHEMAS)
        span = schemas["app/models.py"]["Span"]
        span["properties"]["end"] = {"type": "string"}
        span["required"] = ["start"]
        self.assertEqual(
            self.differences(schemas=schemas),
            [
                "Span.end: the schema may omit it; the input requires it",
                'Span.end: the schema is {"type": "string"}; the field\'s type is int',
            ],
        )

    def test_a_struct_field_with_a_default_or_absent_may_be_omitted(self) -> None:
        schemas = copy.deepcopy(SCHEMAS)
        span = schemas["app/models.py"]["Span"]
        span["properties"]["end"] = {
            "anyOf": [{"type": "integer"}, {"type": "null"}],
            "default": None,
        }
        span["properties"]["start"]["default"] = 0
        span["required"] = []
        self.write(
            MODEL.replace(
                "    start: int\n    end: int\n", "    start: int = 0\n    end: int?\n"
            )
        )
        mapping = {"structs": [{"schema": "app/models.py#Span", "struct": "Span"}]}
        self.assertEqual(self.differences(mapping, schemas), [])

    def test_an_entry_names_a_declaration_of_its_kind(self) -> None:
        for table, key, name, message in (
            ("structs", "struct", "Mention", "sees no struct Mention"),
            ("structs", "struct", "MentionFields", "sees no struct MentionFields"),
            ("enums", "enum", "Span", "sees no enum Span"),
            ("inputs", "input", "Span", "sees no input Span"),
        ):
            with self.subTest(table=table, name=name):
                mapping = {table: [{"schema": "app/models.py#Span", key: name}]}
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(mapping)
                self.assertIn(message, str(caught.exception))

    def test_mapping_errors(self) -> None:
        for mapping, message in (
            ({"names": "snake"}, "names is camel_case, the default, or as_written"),
            ({"structs": {}}, "the mapping's structs must be an array of tables"),
            (
                {"structs": [{"schema": "a#B", "struct": "Span", "params": []}]},
                "[[structs]] entry 1 has unknown keys ['params']",
            ),
            ({"enums": [{"schema": "a#B"}]}, "[[enums]] entry 1 needs an enum"),
            ({"structs": [{"schema": "a#B"}]}, "[[structs]] entry 1 needs a struct"),
        ):
            with self.subTest(message=message):
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(mapping)
                self.assertIn(message, str(caught.exception))

    def test_an_enum_entry_on_a_schema_that_is_no_enum(self) -> None:
        mapping = {"enums": [{"schema": "app/models.py#Span", "enum": "MentionKind"}]}
        (found,) = self.differences(mapping)
        self.assertTrue(found.startswith("MentionKind.values: the schema is {"), found)
        self.assertTrue(found.endswith("; the field's type is MentionKind"), found)

    def test_a_struct_entry_on_a_schema_that_is_no_object(self) -> None:
        mapping = {
            "structs": [
                {"schema": "app/models.py#Mention", "at": "kind", "struct": "Span"}
            ]
        }
        with self.assertRaises(compare.CompareError) as caught:
            self.differences(mapping)
        self.assertEqual(
            str(caught.exception), "app/models.py#Mention at kind is no object"
        )


# What Pydantic 2 prints for models that put a constraint or a null beside a `$ref`, a
# Literal of one value, and a field whose column the database renames.
EDGES = {
    "RefNullJson": {
        "$defs": {"NoValue": {"type": "null"}},
        "properties": {
            "payload": {
                "anyOf": [
                    {"additionalProperties": True, "type": "object"},
                    {"$ref": "#/$defs/NoValue"},
                ]
            }
        },
        "required": ["payload"],
        "type": "object",
    },
    "OptionalConstrained": {
        "$defs": {"MaybeText": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
        "properties": {
            "value": {"$ref": "#/$defs/MaybeText", "default": None, "maxLength": 5}
        },
        "type": "object",
    },
    "RestrictedEnum": {
        "$defs": {"LongKind": {"enum": ["a", "bb"], "type": "string"}},
        "properties": {"kind": {"$ref": "#/$defs/LongKind", "maxLength": 1}},
        "required": ["kind"],
        "type": "object",
    },
    "Single": {
        "properties": {"kind": {"const": "only", "type": "string"}},
        "required": ["kind"],
        "type": "object",
    },
    "NestedLimits": {
        "$defs": {
            "MaybeShort": {
                "anyOf": [{"maxLength": 3, "type": "string"}, {"type": "null"}]
            }
        },
        "properties": {
            "value": {"$ref": "#/$defs/MaybeShort", "default": None, "maxLength": 5}
        },
        "type": "object",
    },
    "NestedNullJson": {
        "$defs": {
            "MaybeObject": {
                "anyOf": [
                    {"additionalProperties": True, "type": "object"},
                    {"type": "null"},
                ]
            }
        },
        "properties": {
            "payload": {"anyOf": [{"$ref": "#/$defs/MaybeObject"}, {"type": "boolean"}]}
        },
        "required": ["payload"],
        "type": "object",
    },
    "UnicodePattern": {
        "$defs": {"Letters": {"enum": ["a", "b"], "type": "string"}},
        "properties": {"kind": {"$ref": "#/$defs/Letters", "pattern": "^\\p{L}+$"}},
        "required": ["kind"],
        "type": "object",
    },
    "RecursiveString": {
        "$defs": {
            "SelfString": {
                "anyOf": [{"type": "string"}, {"$ref": "#/$defs/SelfString"}]
            }
        },
        "properties": {"value": {"$ref": "#/$defs/SelfString"}},
        "required": ["value"],
        "type": "object",
    },
    "Expanded": {
        "$defs": {"Kind": {"enum": ["a", "bb"], "type": "string"}},
        "properties": {"kind": {"$ref": "#/$defs/Kind", "enum": ["a", "bb", "c"]}},
        "required": ["kind"],
        "type": "object",
    },
    "ConstAlias": {
        "$defs": {"OnlyA": {"const": "a", "type": "string"}},
        "properties": {"kind": {"$ref": "#/$defs/OnlyA", "enum": ["a", "bb"]}},
        "required": ["kind"],
        "type": "object",
    },
    "Named": {
        "properties": {"given_name": {"type": "string"}},
        "required": ["given_name"],
        "type": "object",
    },
}
EDGE_MODEL = """\
describe Edges

enum LongKind:
    a
    bb

enum One:
    only

struct Opaque:
    payload: json

struct Maybe:
    value: text(5)?

entity Person:
    id: int identity
    given_name: text

input PersonFields: Person[-id]
"""


class PydanticEdges(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.write(EDGE_MODEL)

    def write(self, text: str) -> None:
        path = Path(self.dir.name, "edges.vard")
        path.write_text(text)
        self.model = application.load(str(path))

    def differences(self, mapping: dict) -> list[str]:
        report = compare.compare(self.model, mapping, schemas={"m.py": EDGES})
        return [f"{d.subject}.{d.name}: {d.message}" for d in report.differences]

    def test_a_null_behind_a_ref_is_null(self) -> None:
        mapping = {"structs": [{"schema": "m.py#RefNullJson", "struct": "Opaque"}]}
        self.assertEqual(
            self.differences(mapping),
            ["Opaque.payload: the schema accepts null; the field cannot be absent"],
        )

    def test_a_limit_beside_a_ref_holds_for_its_option(self) -> None:
        mapping = {
            "structs": [{"schema": "m.py#OptionalConstrained", "struct": "Maybe"}]
        }
        self.assertEqual(self.differences(mapping), [])
        self.write(EDGE_MODEL.replace("value: text(5)?", "value: text?"))
        self.assertEqual(
            self.differences(mapping),
            [
                "Maybe.value: the schema allows at most 5 characters; the field has no limit"
            ],
        )

    def test_a_limit_beside_an_enum_narrows_its_values(self) -> None:
        mapping = {
            "enums": [
                {"schema": "m.py#RestrictedEnum", "at": "kind", "enum": "LongKind"}
            ]
        }
        self.assertEqual(
            self.differences(mapping),
            ["LongKind.values: the schema accepts ['a']; LongKind has ['a', 'bb']"],
        )

    def test_a_literal_of_one_value_is_an_enum_of_one(self) -> None:
        mapping = {"enums": [{"schema": "m.py#Single", "at": "kind", "enum": "One"}]}
        self.assertEqual(self.differences(mapping), [])

    def test_as_written_names_the_field_whatever_its_column(self) -> None:
        mapping = {
            "names": "as_written",
            "tables": {
                "Person": {"table": "people", "columns": {"given_name": "full_name"}}
            },
            "inputs": [{"schema": "m.py#Named", "input": "PersonFields"}],
        }
        self.assertEqual(self.differences(mapping), [])

    def test_two_limits_on_one_value_hold_both(self) -> None:
        mapping = {"structs": [{"schema": "m.py#NestedLimits", "struct": "Maybe"}]}
        self.write(EDGE_MODEL.replace("value: text(5)?", "value: text(3)?"))
        self.assertEqual(self.differences(mapping), [])
        self.write(EDGE_MODEL)
        self.assertEqual(
            self.differences(mapping),
            [
                "Maybe.value: the schema allows at most 3 characters; the field at most 5"
            ],
        )

    def test_a_null_inside_a_union_inside_a_union(self) -> None:
        mapping = {"structs": [{"schema": "m.py#NestedNullJson", "struct": "Opaque"}]}
        self.assertEqual(
            self.differences(mapping),
            ["Opaque.payload: the schema accepts null; the field cannot be absent"],
        )

    def test_a_pattern_that_python_cannot_read_stops_the_comparison(self) -> None:
        self.write(
            EDGE_MODEL.replace("enum One:", "enum Letters:\n    a\n    b\n\nenum One:")
        )
        mapping = {
            "enums": [
                {"schema": "m.py#UnicodePattern", "at": "kind", "enum": "Letters"}
            ]
        }
        with self.assertRaises(compare.CompareError) as caught:
            self.differences(mapping)
        self.assertIn("is no pattern that Python reads", str(caught.exception))

    def test_a_union_that_refers_to_itself(self) -> None:
        mapping = {"structs": [{"schema": "m.py#RecursiveString", "struct": "Text"}]}
        self.write(EDGE_MODEL + "\nstruct Text:\n    value: text\n")
        self.assertEqual(self.differences(mapping), [])

    def test_values_beside_an_enum_narrow_it(self) -> None:
        for schema, message in (
            ("m.py#Expanded", []),
            (
                "m.py#ConstAlias",
                ["LongKind.values: the schema accepts ['a']; LongKind has ['a', 'bb']"],
            ),
        ):
            with self.subTest(schema=schema):
                mapping = {
                    "enums": [{"schema": schema, "at": "kind", "enum": "LongKind"}]
                }
                self.assertEqual(self.differences(mapping), message)

    def test_names_that_are_no_text(self) -> None:
        for names in ([], {}, 1):
            with self.subTest(names=names), self.assertRaises(compare.CompareError):
                self.differences({"names": names})


class Unions(unittest.TestCase):
    """What a schema with several options accepts: a `oneOf` accepts a value of one
    option only, a key beside the options holds for each, and a `type` may list
    several types."""

    MODEL = """\
describe Unions

enum Kind:
    a
    bb

struct Text:
    value: text

struct MaybeText:
    value: text?

struct Amount:
    value: decimal(10, 2)

struct Kinded:
    value: Kind

struct MaybeKinded:
    value: Kind?

struct Count:
    value: int

struct Texts:
    value: list[text]

struct Any:
    value: json
"""

    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = Path(self.dir.name, "unions.vard")
        path.write_text(self.MODEL)
        self.model = application.load(str(path))

    def differences(
        self, struct: str, value: dict, other: dict | None = None
    ) -> list[str]:
        """The differences of a struct from a schema whose property `value` has
        this schema. The schema requires the property when the struct's field
        cannot be omitted. The schema's property `other` is out of scope."""
        schema = {
            "properties": {"value": value, "other": other or {"type": "string"}},
            "required": [] if struct.startswith("Maybe") else ["value"],
        }
        entry = {"schema": "m.py#S", "struct": struct, "out_of_scope": ["other"]}
        report = compare.compare(
            self.model, {"structs": [entry]}, schemas={"m.py": {"S": schema}}
        )
        return [d.message for d in report.differences]

    def test_an_option_twice_in_a_one_of_stops_the_comparison(self) -> None:
        text, null = {"type": "string"}, {"type": "null"}
        for struct, options in (
            ("Text", [text, text]),
            ("Text", [text, {"$ref": "#/properties/other"}]),
            ("MaybeText", [text, null, null]),
        ):
            with self.subTest(options=options):
                with self.assertRaises(compare.CompareError) as caught:
                    self.differences(struct, {"oneOf": options})
                self.assertRegex(
                    str(caught.exception),
                    r"^m\.py#S holds the option \{\"type\": \"(string|null)\"\} twice "
                    r"in a oneOf, which accepts no value of that option$",
                )
        # One option twice is one option in an anyOf, and a oneOf of two options
        # that no value fits both is read as before.
        self.assertEqual(self.differences("Text", {"anyOf": [text, text]}), [])
        self.assertEqual(self.differences("MaybeText", {"oneOf": [text, null]}), [])

    def test_a_key_beside_the_options_decides_whether_null_passes(self) -> None:
        text, null = {"type": "string"}, {"type": "null"}
        rejects = "the schema rejects null; the field may be absent"
        accepts = "the schema accepts null; the field cannot be absent"
        for struct, value, found in (
            ("Text", {"type": "string", "anyOf": [text, null]}, []),
            ("MaybeText", {"type": "string", "anyOf": [text, null]}, [rejects]),
            ("Text", {"type": ["string", "null"], "anyOf": [text, null]}, [accepts]),
            ("MaybeText", {"type": ["string", "null"], "oneOf": [text, null]}, []),
            ("Kinded", {"enum": ["a", "bb"], "anyOf": [text, null]}, []),
            ("MaybeKinded", {"enum": ["a", "bb", None], "anyOf": [text, null]}, []),
            ("MaybeKinded", {"enum": ["a", "bb"], "anyOf": [text, null]}, [rejects]),
            ("Kinded", {"type": ["string", "null"], "enum": ["a", "bb"]}, []),
            (
                "Kinded",
                {"type": ["string", "null"], "enum": ["a", "bb", None]},
                [accepts],
            ),
            ("Text", {"const": "only", "anyOf": [text, null]}, []),
            ("Text", {"const": None, "anyOf": [text, null]}, [accepts]),
            ("MaybeText", {"default": None, "anyOf": [text, null]}, []),
        ):
            with self.subTest(struct=struct, value=value):
                self.assertEqual(self.differences(struct, value), found)

    def test_a_one_of_keeps_its_options_as_they_stand(self) -> None:
        text, null = {"type": "string"}, {"type": "null"}
        noted = {"type": "null", "description": "none"}
        rejects = ["the schema rejects null; the field may be absent"]
        # A null that two options accept is no value of the oneOf.
        self.assertEqual(
            self.differences("MaybeText", {"oneOf": [text, null, noted]}), rejects
        )
        self.assertEqual(self.differences("Text", {"oneOf": [text, null, noted]}), [])
        self.assertEqual(
            self.differences("MaybeText", {"anyOf": [text, null, noted]}), []
        )
        # A null option that keeps null out is no option.
        never = {"type": "null", "enum": ["no null"]}
        accepts = ["the schema accepts null; the field cannot be absent"]
        for struct, value, found in (
            ("Text", {"oneOf": [text, never, noted]}, accepts),
            ("MaybeText", {"oneOf": [text, never, noted]}, []),
            ("Text", {"oneOf": [text, never]}, []),
            ("Text", {"anyOf": [text, never]}, []),
            ("MaybeText", {"anyOf": [text, never]}, rejects),
            ("MaybeText", {"anyOf": [text, {"type": "null", "const": 1}]}, rejects),
            ("MaybeText", {"anyOf": [text, {"type": "null", "const": None}]}, []),
            ("MaybeText", {"anyOf": [text, {"type": "null", "enum": [None]}]}, []),
        ):
            with self.subTest(struct=struct, value=value):
                self.assertEqual(self.differences(struct, value), found)
        # An option that is itself a oneOf is one option, and none of its own.
        nested = {"oneOf": [{"oneOf": [text, {"type": "integer"}]}, null]}
        self.assertEqual(
            self.differences("MaybeText", nested), [self.several(nested, 1)]
        )

    def several(self, value: dict, left: int | None = None) -> str:
        """The difference of a field from a schema of several options: the schema
        without its null option, which is the last one when left options are given."""
        if left is not None:
            (key,) = (k for k in ("anyOf", "oneOf") if k in value)
            (option,) = value[key][:left]
            value = {**option, **{k: v for k, v in value.items() if k != key}}
        shown = json.dumps(value, sort_keys=True)
        return f"no rule compares this field with a schema of several options: {shown}"

    def test_a_union_of_several_options_is_not_read_through_a_key_beside_it(
        self,
    ) -> None:
        text, integer = {"type": "string"}, {"type": "integer"}
        for struct, value in (
            ("Text", {"anyOf": [text, integer]}),
            ("Text", {"type": "string", "anyOf": [text, integer]}),
            # Every text fits both options, so the schema accepts no value.
            ("Text", {"type": "string", "oneOf": [text, {**text, "title": "t"}]}),
            (
                "Text",
                {"type": "string", "oneOf": [{"oneOf": [text, integer]}, integer]},
            ),
            ("Kinded", {"enum": ["a", "bb"], "type": "string", "anyOf": [{}, text]}),
            ("Texts", {"type": "array", "items": text, "anyOf": [{}, text]}),
        ):
            with self.subTest(struct=struct, value=value):
                self.assertEqual(self.differences(struct, value), [self.several(value)])
        # A json field takes a value of any form.
        self.assertEqual(self.differences("Any", {"anyOf": [text, integer]}), [])

    def test_two_types_of_one_value_are_the_types_that_both_accept(self) -> None:
        null, integer = {"type": "null"}, {"type": "integer"}

        def differs(shown: str, name: str) -> list[str]:
            return [f"the schema is {shown}; the field's type is {name}"]

        for struct, value, found in (
            # No text is an integer, so the schema accepts no value.
            (
                "Text",
                {"type": "string", "anyOf": [integer, null]},
                differs('{"type": []}', "text"),
            ),
            ("Count", {"type": "number", "anyOf": [integer, null]}, []),
            ("Count", {"type": "integer", "anyOf": [{"type": "number"}, null]}, []),
            ("Count", {"type": ["integer", "string"], "anyOf": [integer, null]}, []),
            (
                "Text",
                {"$ref": "#/properties/other", "type": "integer"},
                differs('{"type": []}', "text"),
            ),
        ):
            with self.subTest(struct=struct, value=value):
                self.assertEqual(self.differences(struct, value), found)

    def test_a_union_beside_a_reference_to_a_union_stops_the_comparison(self) -> None:
        text, null = {"type": "string"}, {"type": "null"}
        several = [{"type": "integer"}, {"type": "boolean"}]
        for key in ("anyOf", "oneOf"):
            with (
                self.subTest(key=key),
                self.assertRaises(compare.CompareError) as caught,
            ):
                self.differences(
                    "Text", {"$ref": "#/properties/other", key: [text]}, {key: several}
                )
            self.assertEqual(
                str(caught.exception),
                f"m.py#S holds the key {key} beside its reference to "
                "#/properties/other, which holds that key too; the comparison cannot "
                "read the two together",
            )
        # Two unions of two kinds stay both, and a key that is no union holds for
        # the option of the union that the reference points to.
        value = {"$ref": "#/properties/other", "oneOf": [text]}
        (found,) = self.differences("Text", value, {"anyOf": several})
        self.assertIn("no rule compares this field with a schema of several", found)
        value = {"$ref": "#/properties/other", "maxLength": 5}
        self.assertEqual(
            self.differences("MaybeText", value, {"anyOf": [text, null]}),
            ["the schema allows at most 5 characters; the field has no limit"],
        )

    def test_a_type_that_lists_several_types(self) -> None:
        def differs(shown: str, name: str) -> list[str]:
            return [f"the schema is {shown}; the field's type is {name}"]

        several = '{"type": ["string", "integer"]}'
        for struct, value, found in (
            ("Text", {"type": ["string"]}, []),
            ("Text", {"type": ["string", "integer"]}, differs(several, "text")),
            (
                "MaybeText",
                {"type": ["string", "integer", "null"]},
                differs(several, "text"),
            ),
            ("MaybeText", {"type": ["string", "null"]}, []),
            ("Amount", {"type": ["string", "number"]}, []),
            ("Text", {"type": []}, differs('{"type": []}', "text")),
            (
                "Text",
                {"type": [["string"], "integer"]},
                differs('{"type": [["string"], "integer"]}', "text"),
            ),
            (
                "Kinded",
                {"type": ["string", "integer"], "enum": ["a", "bb"]},
                differs('{"enum": ["a", "bb"], "type": ["string", "integer"]}', "Kind"),
            ),
        ):
            with self.subTest(struct=struct, value=value):
                self.assertEqual(self.differences(struct, value), found)


if __name__ == "__main__":
    unittest.main()
