"""Write the PostgreSQL tables of a model's states with `vard generate tables`.

tests/test_db_snapshot.py of the repository applies the tables to a Postgres database
and reads them back.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard import cli

EVERY = """\
type Money: decimal(15, 2)
type Sku: text(32)

enum Status:
    draft
    "on sale"
    "it's"

entity Supplier:
    code: Sku identity
    name: text

entity Product:
    id: int identity
    name: text(255)
    sku: Sku
    note: text?
    price: Money
    discount: decimal(5, 2)?
    featured: bool = false
    made: date?
    seen: timestamp
    status: Status
    was: Status?
    supplier: Supplier?
    group terms:
        tax_pct: decimal(5, 2)? where value >= 0
        net: bool

entity Membership:
    group_id: text identity
    member: int identity
    since: date

state suppliers: set[Supplier]

state products: set[Product]
    invariant:
        all p in products:
            p.id >= 1

state memberships: set[Membership]
"""

TABLES = """\
CREATE TABLE "suppliers" (
    "code" varchar(32) NOT NULL,
    "name" text NOT NULL,
    PRIMARY KEY ("code")
);

CREATE TABLE "products" (
    "id" integer NOT NULL,
    "name" varchar(255) NOT NULL,
    "sku" varchar(32) NOT NULL,
    "note" text,
    "price" numeric(15, 2) NOT NULL,
    "discount" numeric(5, 2),
    "featured" boolean NOT NULL,
    "made" date,
    "seen" timestamp with time zone NOT NULL,
    "status" text NOT NULL CHECK ("status" IN (
        'draft',
        'on sale',
        'it''s'
    )),
    "was" text CHECK ("was" IN (
        'draft',
        'on sale',
        'it''s'
    )),
    "supplier" varchar(32),
    "tax_pct" numeric(5, 2),
    "net" boolean NOT NULL,
    PRIMARY KEY ("id")
);

CREATE TABLE "memberships" (
    "group_id" text NOT NULL,
    "member" integer NOT NULL,
    "since" date NOT NULL,
    PRIMARY KEY ("group_id", "member")
);
"""

LONG = "a_name_that_is_longer_than_the_sixty_three_bytes_that_postgres_keeps"

UNMAPPED = f"""\
struct Range:
    low: int
    high: int

entity Other:
    id: int identity

entity Thing:
    id: int identity
    meta: json
    tags: list[text] = []
    kinds: set[text] = {{}}
    range: Range
    supplier_name: text live
    other: Other
    {LONG}: int
    name: text

state things: set[Thing]
state others: set[Other]
"""


def described(source: str) -> str:
    """The source as a model file: it opens with a description, which takes the place
    of the first blank line, so that the lines a test cites below it stay where they
    are."""
    return "describe Fixture\n" + source.replace("\n\n", "\n", 1)


class Case(unittest.TestCase):
    """Each test runs in a new folder, which is the project's."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)

    def model(self, source: str, name: str = "model.vard") -> str:
        Path(name).write_text(described(source))
        return name

    def tables(
        self, model: str = "model.vard", out: str = "tables.sql", settings: str = ""
    ) -> tuple[int, str, str]:
        """Run the generator for a project whose settings name the model and the file
        to write: the exit code, the text of that file, which is empty when the file
        is not there, and stderr. Other settings replace these when given."""
        settings = settings or f'model = "{model}"\nout = "{out}"\n'
        Path("vard.toml").write_text(f"[plugins.tables]\n{settings}")
        printed, err = io.StringIO(), io.StringIO()
        with redirect_stdout(printed), redirect_stderr(err):
            code = cli.main(["generate", "tables"])
        self.assertEqual(printed.getvalue(), "")
        written = Path(out).read_text() if os.path.isfile(out) else ""
        return code, written, err.getvalue()

    def problems(self, source: str) -> list[str]:
        """The problems of a model that has no schema, each without its file."""
        path = self.model(source)
        code, out, err = self.tables(path)
        self.assertEqual((code, out), (2, ""), err)
        return [line.removeprefix(f"vard: {path}:") for line in err.splitlines()]


class Mapping(Case):
    """A state is a table, a field a column, the key the primary key, and `T?` a
    column that admits NULL."""

    def test_each_type_takes_its_column_type(self):
        self.assertEqual(self.tables(self.model(EVERY)), (0, TABLES, ""))

    def test_the_same_model_gives_the_same_text_whatever_its_path(self):
        os.mkdir("other")
        there = self.model(EVERY, os.path.join("other", "renamed.vard"))
        self.assertEqual(self.tables(there), (0, TABLES, ""))

    def test_the_file_is_written_in_a_folder_that_is_made_for_it(self):
        target = os.path.join("db", "made", "schema.sql")
        self.assertEqual(self.tables(self.model(EVERY), target), (0, TABLES, ""))

    def test_a_table_holds_the_states_that_the_model_states(self):
        # An entity that no state holds has no records, and so no table.
        source = "entity A:\n    id: int identity\n\nentity B:\n    id: int identity\n"
        code, out, _ = self.tables(self.model(source + "\nstate items: set[A]\n"))
        self.assertEqual(code, 0)
        self.assertEqual(out.count("CREATE TABLE"), 1)
        self.assertIn('CREATE TABLE "items"', out)

    def test_a_name_keeps_its_case_and_may_be_a_word_of_sql(self):
        source = (
            "entity Order:\n    id: int identity\n    createdAt: timestamp\n"
            "    select: text\n\nstate order: set[Order]\n"
        )
        code, out, _ = self.tables(self.model(source))
        self.assertEqual(code, 0)
        self.assertIn('CREATE TABLE "order"', out)
        self.assertIn('"createdAt" timestamp with time zone NOT NULL', out)
        self.assertIn('"select" text NOT NULL', out)

    def test_a_reference_takes_the_type_of_the_identity_it_names(self):
        # A's records are keyed by a B, and B's by a bounded text.
        source = (
            "entity B:\n    code: text(8) identity\n\n"
            "entity A:\n    id: B identity\n    b: B?\n\n"
            "state bs: set[B]\nstate as_: set[A]\n"
        )
        code, out, err = self.tables(self.model(source))
        self.assertEqual(code, 0, err)
        self.assertIn('    "id" varchar(8) NOT NULL,\n    "b" varchar(8),', out)

    def test_a_reference_names_its_own_entity_among_those_of_one_name(self):
        # Two files each declare an Item, and a state holds the second.
        Path("a.vard").write_text("describe A\n\nentity Item:\n    id: int identity\n")
        Path("b.vard").write_text(
            "describe B\n\nentity Item:\n    code: text(8) identity\n"
        )
        Path("model.vard").write_text(
            'from "a.vard" import A\nfrom "b.vard" import B\n\ndescribe Main\n\n'
            "entity Holder:\n    id: int identity\n    item: B.Item\n\n"
            "state items: set[B.Item]\nstate holders: set[Holder]\n"
        )
        code, out, err = self.tables()
        self.assertEqual(code, 0, err)
        self.assertIn('    "item" varchar(8) NOT NULL,', out)

    def test_a_key_of_several_fields_may_hold_a_bool(self):
        source = (
            "entity A:\n    flag: bool identity\n    day: date identity\n\n"
            "state items: set[A]\n"
        )
        code, out, err = self.tables(self.model(source))
        self.assertEqual(code, 0, err)
        self.assertIn('"flag" boolean NOT NULL', out)
        self.assertIn('PRIMARY KEY ("flag", "day")', out)


class Unmapped(Case):
    """What has no table or column is reported with its place, and the model then
    has no schema."""

    def test_each_problem_is_reported_with_its_line(self):
        self.assertEqual(
            self.problems(UNMAPPED),
            [
                "10: meta: a json value has no column",
                "11: tags: a list has no column",
                "12: kinds: a set has no column",
                "13: range: a struct has no column",
                (
                    "14: supplier_name is live, and the model does not name the source "
                    "of its value, so it has no column"
                ),
                f"16: PostgreSQL keeps 63 bytes of a name, and {LONG} has {len(LONG)}",
            ],
        )

    def test_each_reference_names_its_own_entity_where_states_hold_two_of_a_name(self):
        Path("a.vard").write_text("describe A\n\nentity Item:\n    id: int identity\n")
        Path("b.vard").write_text(
            "describe B\n\nentity Item:\n    code: text identity\n"
        )
        Path("model.vard").write_text(
            'from "a.vard" import A\nfrom "b.vard" import B\n\ndescribe Main\n\n'
            "entity Holder:\n    id: int identity\n    first: A.Item\n"
            "    second: B.Item\n\n"
            "state firsts: set[A.Item]\nstate seconds: set[B.Item]\n"
            "state holders: set[Holder]\n"
        )
        code, out, err = self.tables()
        self.assertEqual(code, 0, err)
        self.assertIn('    "first" integer NOT NULL,\n    "second" text NOT NULL,', out)

    def test_a_name_of_63_bytes_is_kept(self):
        name = LONG[:63]
        source = f"entity A:\n    id: int identity\n    {name}: int\n\nstate {name}: set[A]\n"
        code, out, _ = self.tables(self.model(source))
        self.assertEqual(code, 0)
        self.assertIn(f'CREATE TABLE "{name}"', out)
        self.assertIn(f'"{name}" integer NOT NULL', out)

    def test_a_state_with_a_longer_name_is_reported(self):
        source = f"entity A:\n    id: int identity\n\nstate {LONG}: set[A]\n"
        self.assertEqual(
            self.problems(source),
            [f"4: PostgreSQL keeps 63 bytes of a name, and {LONG} has {len(LONG)}"],
        )

    def test_a_field_group_read_as_a_value_has_no_column(self):
        source = (
            "entity Order:\n    id: int identity\n    group terms:\n        net: bool\n\n"
            "entity Copy:\n    id: int identity\n    terms: Order.terms\n\n"
            "state orders: set[Order]\nstate copies: set[Copy]\n"
        )
        self.assertEqual(
            self.problems(source), ["8: terms: a field group has no column"]
        )

    def test_a_reference_to_an_entity_that_a_reference_keys_takes_the_last_type(self):
        # An identity that refers to a record holds the identity of that record.
        source = (
            "entity B:\n    id: decimal(6, 2) identity\n\n"
            "entity A:\n    id: B identity\n\n"
            "entity C:\n    id: int identity\n    a: A?\n\n"
            "state bs: set[B]\nstate as_: set[A]\nstate cs: set[C]\n"
        )
        code, out, err = self.tables(self.model(source))
        self.assertEqual(code, 0, err)
        self.assertIn('"id" integer NOT NULL,\n    "a" numeric(6, 2),', out)

    def test_identities_that_refer_to_each_other_are_reported(self):
        source = (
            "entity A:\n    id: B identity\n\nentity B:\n    id: A identity\n\n"
            "state as_: set[A]\nstate bs: set[B]\n"
        )
        self.assertEqual(
            self.problems(source),
            [
                (
                    "3: id: the identities from B lead in a circle, so no value keys "
                    "its records"
                ),
                (
                    "5: id: the identities from A lead in a circle, so no value keys "
                    "its records"
                ),
            ],
        )

    def test_an_identity_of_one_bool_is_reported(self):
        source = "entity A:\n    on: bool identity\n\nstate items: set[A]\n"
        self.assertEqual(
            self.problems(source),
            ["3: on: a snapshot holds no state that one bool keys"],
        )

    def test_a_bool_at_the_end_of_a_chain_of_identities_is_reported_at_each_key(self):
        source = (
            "entity A:\n    on: bool identity\n\n"
            "entity B:\n    a: A identity\n\n"
            "entity C:\n    b: B identity\n\n"
            "state as_: set[A]\nstate bs: set[B]\nstate cs: set[C]\n"
        )
        said = "a snapshot holds no state that one bool keys"
        self.assertEqual(
            self.problems(source), [f"3: on: {said}", f"5: a: {said}", f"8: b: {said}"]
        )

    def test_an_identity_may_refer_to_a_decimal_key(self):
        source = (
            "entity B:\n    id: decimal(6, 2) identity\n\n"
            "entity A:\n    id: B identity\n\n"
            "entity C:\n    id: B identity\n    n: int identity\n    b: B?\n\n"
            "state bs: set[B]\nstate as_: set[A]\nstate cs: set[C]\n"
        )
        code, out, err = self.tables(self.model(source))
        self.assertEqual(code, 0, err)
        self.assertIn('CREATE TABLE "as_" (\n    "id" numeric(6, 2) NOT NULL,', out)
        self.assertIn('"id" numeric(6, 2) NOT NULL,\n    "n" integer NOT NULL', out)
        self.assertIn('"b" numeric(6, 2),', out)

    def test_a_file_that_is_not_text_is_reported_at_its_line(self):
        text = "describe Fixture\n# \xff\nentity A:\n    id: int identity\n"
        Path("model.vard").write_bytes(text.encode("latin-1"))
        code, out, err = self.tables()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("vard: model.vard:2: the file does not read as text", err)

    def test_a_model_without_a_state_has_no_table(self):
        self.assertEqual(
            self.problems("entity A:\n    id: int identity\n"),
            ["1: the model holds no state, so no table"],
        )

    def test_an_enum_whose_values_carry_fields_is_reported(self):
        source = (
            "enum Match:\n    any\n    one_of:\n        kinds: set[text]\n\n"
            "entity A:\n    id: int identity\n    match: Match\n\nstate items: set[A]\n"
        )
        self.assertEqual(
            self.problems(source),
            ["8: the enum Match, with fields, does not lower yet"],
        )

    def test_a_model_that_does_not_check_is_reported(self):
        source = (
            "entity A:\n    id: int identity\n    b: Missing\n\nstate items: set[A]\n"
        )
        (problem,) = self.problems(source)
        self.assertIn("the model does not check: undeclared type Missing", problem)

    def test_a_missing_file_is_reported(self):
        code, out, err = self.tables("missing.vard")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(
            err,
            "vard: missing.vard:1: cannot read the file: No such file or directory\n",
        )

    def test_a_vard_toml_of_the_model_that_cannot_be_read_is_reported(self):
        # The model lies in a project of its own, below the project of the settings.
        os.mkdir("nested")
        there = self.model(EVERY, os.path.join("nested", "model.vard"))
        inner = os.path.join("nested", "vard.toml")
        Path(inner).write_text("")
        os.chmod(inner, 0)
        self.addCleanup(os.chmod, os.path.abspath(inner), 0o600)
        code, out, err = self.tables(there)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(
            err, "vard: nested/vard.toml:1: cannot read the file: Permission denied\n"
        )

    def test_an_output_file_that_cannot_be_written_is_reported(self):
        os.mkdir("schema.sql")
        code, out, err = self.tables(self.model(EVERY), "schema.sql")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "vard: schema.sql: Is a directory\n")

    def test_a_model_with_a_problem_leaves_the_output_file_as_it_was(self):
        Path("schema.sql").write_text(TABLES)
        code, out, _ = self.tables(self.model(UNMAPPED), "schema.sql")
        self.assertEqual((code, out), (2, TABLES))


class Settings(Case):
    """The plugin's table of `vard.toml` names the model's file and the file to write.
    A problem of the settings is reported at `vard.toml`, and no file is written."""

    def problem(self, settings: str) -> str:
        self.model(EVERY)
        code, out, err = self.tables(settings=settings)
        self.assertEqual((code, out), (2, ""), err)
        return err

    def test_the_settings_name_the_model(self):
        self.assertEqual(
            self.problem('out = "tables.sql"\n'),
            "vard: vard.toml:1: model of [plugins.tables] is the path of the model's "
            "file\n",
        )

    def test_the_settings_name_the_file_to_write(self):
        self.assertEqual(
            self.problem('model = "model.vard"\nout = 3\n'),
            "vard: vard.toml:1: out of [plugins.tables] is the path of the file that "
            "takes the tables\n",
        )

    def test_a_setting_that_the_plugin_does_not_have_is_reported(self):
        self.assertEqual(
            self.problem('model = "model.vard"\nout = "tables.sql"\noutput = "x"\n'),
            "vard: vard.toml:1: [plugins.tables] has no key output\n",
        )


if __name__ == "__main__":
    unittest.main()
