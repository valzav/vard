"""`vard snapshot`, `vard decide`, and `vard verify` on a model with planned declarations (docs/language-reference.md §10.6, docs/cli.md): each holds the
implementation's data against the built model, and an attempt of a planned event against
the model of its item.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vard.cli import main

# `Item.color` is of one item, and the tags of another.
MODEL = """describe Shop
    > A shop.

codes:
    not_permitted  blocked
    item_missing   blocked

contract shop
    actors: user
    default deny: not_permitted
    events: rename, tag

entity Item:
    id: int identity
    name: text
    color: text = "red"
        planned "ROAD-09"

entity Tag:
    planned "ROAD-07"
    id: int identity
    item: Item
    label: text

state items: set[Item]

state tags: set[Tag]
    planned "ROAD-07"

event rename(id: int, name: text) by user:
    requires:
        exists before.items[id]  else item_missing
    ensures:
        after.items[id] == before.items[id] with (name: name)

event tag(item: int, label: text) by user:
    planned "ROAD-07"
    returns:
        new_id: int
    requires:
        exists before.items[item]  else item_missing
    ensures:
        after.tags == before.tags + {Tag(id: new_id, item: before.items[item], label: label)}
"""
WHOLE = MODEL.replace('        planned "ROAD-09"\n', "").replace(
    '    planned "ROAD-07"\n', ""
)

# Two descriptions that each declare an event `go`, and a file that reads both.
GO = """describe {name}
codes:
    denied  blocked
contract {name}
    actors: user
    default deny: denied
    events: go

event go() by user:
{mark}    ensures:
        {rule}
"""
FUTURES = """
entity Future:
    planned "B"
    id: int identity

state futures: set[Future]
    planned "B"
"""
ROOT = """from "a.vard" import A
from "b.vard" import B

describe Root

element button:
    sends: event

button Current:
    sends: A.go()

button Later:
    planned "B"
    sends: B.go()
"""

ITEMS = {"1": {"name": "a"}}
RENAME = {"event": "rename", "args": {"id": 1, "name": "b"}, "actor": "user"}
TAG = {"event": "tag", "args": {"item": 1, "label": "x"}, "actor": "user"}
BUILT = {"state": {"items": ITEMS}, "attempt": RENAME}


TABLES = {
    "version": "7",
    "dialect": "postgresql",
    "tables": {
        "public.items": {
            "name": "items",
            "schema": "",
            "columns": {
                "id": {
                    "type": "integer",
                    "notNull": True,
                    "identity": {"type": "always"},
                },
                "name": {"type": "text", "notNull": True},
            },
        }
    },
    "enums": {},
}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.write("app.vard", MODEL)

    def write(self, name: str, content: str | dict) -> None:
        text = content if isinstance(content, str) else json.dumps(content)
        (self.folder / name).write_text(text)

    def run_vard(self, *argv: str) -> tuple[int, str]:
        """The exit code, and what the command prints on both streams."""
        out = io.StringIO()
        before = os.getcwd()
        os.chdir(self.folder)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    code = main(list(argv))
                except SystemExit as e:
                    code = int(e.code or 0)
        finally:
            os.chdir(before)
        return code, out.getvalue()

    def given(self, command: str, snapshot: dict, *more: str) -> tuple[int, str]:
        self.write("snapshot.json", snapshot)
        return self.run_vard(command, "app.vard", "snapshot.json", *more)


class Decide(Case):
    def test_an_attempt_of_a_built_event_needs_no_planned_state_or_field(self):
        self.assertEqual(self.given("decide", BUILT), (0, ""))
        # Without the marks, the snapshot must hold every field and every state.
        self.write("app.vard", WHOLE)
        code, out = self.given("decide", BUILT)
        self.assertEqual(code, 2, out)
        self.assertIn("state.items.1.color is required", out)
        colored = {"items": {"1": {"name": "a", "color": "red"}}}
        code, out = self.given("decide", {"state": colored, "attempt": RENAME})
        self.assertEqual(code, 2, out)
        self.assertIn("tags", out)

    def test_a_snapshot_of_a_built_event_holds_no_planned_state_or_field(self):
        for state in (
            {"items": ITEMS, "tags": {}},
            {"items": {"1": {"name": "a", "color": "blue"}}},
        ):
            with self.subTest(state):
                code, out = self.given("decide", {"state": state, "attempt": RENAME})
                self.assertEqual(code, 2, out)

    def test_an_attempt_of_a_planned_event_reads_the_model_of_its_item(self):
        # The tags are of the event's item, and the color of an item is of another.
        state = {"items": ITEMS, "tags": {}}
        self.assertEqual(
            self.given("decide", {"state": state, "attempt": TAG}), (0, "")
        )
        code, out = self.given("decide", {"state": {"items": ITEMS}, "attempt": TAG})
        self.assertEqual(code, 2, out)
        self.assertIn("tags", out)
        colored = {"items": {"1": {"name": "a", "color": "blue"}}, "tags": {}}
        code, out = self.given("decide", {"state": colored, "attempt": TAG})
        self.assertEqual(code, 2, out)
        self.assertIn("color", out)

    def test_an_item_that_reads_another_item_cannot_be_decided(self):
        other = 'entity Tag:\n    planned "ROAD-07"\n'
        self.write("app.vard", MODEL.replace(other, other.replace("07", "08")))
        state = {"items": ITEMS, "tags": {}}
        code, out = self.given("decide", {"state": state, "attempt": TAG})
        self.assertEqual(code, 2, out)
        self.assertIn("could not decide", out)
        self.assertIn("Tag", out)
        # An attempt of a built event is decided as before.
        self.assertEqual(self.given("decide", BUILT), (0, ""))

    def test_the_item_is_that_of_the_event_that_the_program_decides(self):
        # Two descriptions declare `go`. The program is that of the first, which is
        # built, so the snapshot holds no state of the item of the second.
        self.write("a.vard", GO.format(name="A", mark="", rule="true"))
        planned_go = GO.format(
            name="B", mark='    planned "B"\n', rule="after.futures == before.futures"
        )
        self.write("b.vard", planned_go + FUTURES)
        self.write("app.vard", ROOT)
        attempt = {"event": "go", "args": {}, "actor": "user"}
        self.assertEqual(
            self.given("decide", {"state": {}, "attempt": attempt}), (0, "")
        )
        code, out = self.given("verify", {"state": {}, "attempt": attempt, "after": {}})
        self.assertEqual(code, 0, out)

    def test_an_attempt_names_its_event_in_the_built_model(self):
        # `A.go` refuses every attempt, and only a planned button sends it, so the
        # built model reads `B.go` alone under the name, as the model without the
        # planned button does. `A.go` is built, or planned for another item.
        attempt = {"state": {}, "attempt": {"event": "go", "args": {}, "actor": "user"}}
        refuses = "    requires:\n        false else denied\n"
        later = '\nbutton Later:\n    planned "B"\n    sends: A.go()\n'
        root = (
            'from "a.vard" import A\nfrom "b.vard" import B\n\ndescribe Root\n\n'
            "element button:\n    sends: event\n\nbutton Current:\n"
            "    sends: B.go()\n" + later
        )
        self.write("b.vard", GO.format(name="B", mark="", rule="true"))
        for mark in ("", '    planned "A"\n'):
            with self.subTest(mark):
                a = GO.format(name="A", mark=mark + refuses, rule="true")
                self.write("a.vard", a)
                self.write("app.vard", root)
                self.assertEqual(self.given("decide", attempt), (0, ""))
                code, out = self.given("verify", {**attempt, "after": {}})
                self.assertEqual(code, 0, out)
                # The same model without the planned button, and without the mark.
                self.write("a.vard", a.replace(mark, "") if mark else a)
                self.write("app.vard", root.replace(later, ""))
                self.assertEqual(self.given("decide", attempt), (0, ""))

    def test_an_event_that_only_another_item_reads_is_not_decided(self):
        # `go` is planned for one item, and only a button of another item sends it,
        # so the model of the event's item does not hold the event.
        self.write("a.vard", GO.format(name="A", mark='    planned "A"\n', rule="true"))
        self.write(
            "app.vard",
            'from "a.vard" import A\n\ndescribe Root\n\nelement button:\n'
            '    sends: event\n\nbutton Later:\n    planned "B"\n    sends: A.go()\n',
        )
        self.assertEqual(self.run_vard("check", "app.vard")[0], 0)
        attempt = {"event": "go", "args": {}, "actor": "user"}
        code, out = self.given("decide", {"state": {}, "attempt": attempt})
        self.assertEqual(code, 2, out)
        self.assertIn('event go is planned for "A"', out)
        self.assertIn("does not give the name to this event", out)

    def test_a_loaded_state_is_that_of_the_built_model(self):
        self.assertEqual(
            self.given("decide", {"state": {"items": ITEMS}}, "--state"), (0, "")
        )
        code, out = self.given(
            "decide", {"state": {"items": ITEMS, "tags": {}}}, "--state"
        )
        self.assertEqual(code, 2, out)
        self.assertIn("tags", out)


class Verify(Case):
    def test_a_transition_of_a_built_event_conforms(self):
        after = {"items": {"1": {"name": "b"}}}
        code, out = self.given("verify", {**BUILT, "after": after})
        self.assertEqual(code, 0, out)
        self.assertIn("conforms", out)
        code, out = self.given("verify", {**BUILT, "after": {"items": ITEMS}})
        self.assertEqual(code, 1, out)

    def test_a_transition_of_a_planned_event_reads_the_model_of_its_item(self):
        state = {"items": ITEMS, "tags": {}}
        after = {"items": ITEMS, "tags": {"7": {"item": 1, "label": "x"}}}
        snapshot = {
            "state": state,
            "attempt": TAG,
            "after": after,
            "response": {"new_id": 7},
        }
        code, out = self.given("verify", snapshot)
        self.assertEqual(code, 0, out)
        code, out = self.given("verify", {**snapshot, "after": state})
        self.assertEqual(code, 1, out)


class Snapshot(Case):
    def setUp(self):
        super().setUp()
        # Closed here: a connection that is left open warns on stderr when it is freed.
        with contextlib.closing(sqlite3.connect(self.folder / "shop.db")) as conn:
            conn.execute("create table items (id integer primary key, name text)")
            conn.execute("insert into items values (1, 'a')")
            conn.commit()
        self.write("map.toml", '[states.items]\nquery = "select id, name from items"\n')

    def snapshot(self) -> tuple[int, str]:
        return self.run_vard(
            "snapshot", "app.vard", "--map", "map.toml", "--sqlite", "shop.db"
        )

    def test_the_map_reads_the_states_and_the_fields_of_the_built_model(self):
        code, out = self.snapshot()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"state": {"items": ITEMS}})

    def test_a_query_of_a_planned_state_or_field_is_outside_the_model(self):
        items = '[states.items]\nquery = "select id, name from items"\n'
        for text, word in (
            (items + '\n[states.tags]\nquery = "select 1"\n', "tags"),
            (items.replace("id, name", "id, name, 'red' as color"), "color"),
        ):
            with self.subTest(word):
                self.write("map.toml", text)
                code, out = self.snapshot()
                self.assertEqual(code, 2, out)
                self.assertIn(word, out)


class Compare(Case):
    def compare(self) -> tuple[int, str]:
        self.write("tables.json", TABLES)
        self.write("map.toml", '[tables.Item]\ntable = "items"\n')
        return self.run_vard(
            "compare", "app.vard", "--tables", "tables.json", "--map", "map.toml"
        )

    def test_a_table_lacks_the_column_of_a_planned_field(self):
        code, out = self.compare()
        self.assertEqual(code, 0, out)
        self.assertIn("differences: 0;", out)
        # Without the mark, the missing column is a difference.
        self.write("app.vard", WHOLE)
        code, out = self.compare()
        self.assertEqual(code, 1, out)
        self.assertIn("color", out)

    def test_a_built_model_that_vard_check_refuses_is_not_compared(self):
        # The entity keeps no field in the built model, which `vard check` reports.
        self.write(
            "app.vard",
            'describe Data\n\nentity E:\n    value: int\n        planned "P"\n\n'
            "input I: E\n",
        )
        schema = {"type": "object", "properties": {}}
        self.write("inputs.json", {"schema.py": {"I": schema}})
        self.write("map.toml", '[[inputs]]\ninput = "I"\nschema = "schema.py#I"\n')
        code, out = self.run_vard(
            "compare", "app.vard", "--inputs", "inputs.json", "--map", "map.toml"
        )
        self.assertEqual(code, 2, out)
        self.assertIn("entity E declares no fields", out)

    def test_a_mapping_names_no_planned_entity(self):
        self.write("tables.json", TABLES)
        self.write("map.toml", '[tables.Tag]\ntable = "items"\n')
        code, out = self.run_vard(
            "compare", "app.vard", "--tables", "tables.json", "--map", "map.toml"
        )
        self.assertEqual(code, 2, out)
        self.assertIn("sees no entity Tag", out)


if __name__ == "__main__":
    unittest.main()
