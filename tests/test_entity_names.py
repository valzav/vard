"""Two files may each declare an entity of one name. A reference names its entity by
the declaration, so it finds the state that holds that entity, and takes that
entity's identity: in the decision of an event, in a loaded snapshot, in the scenario
runner, and in `vard snapshot`."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import db_snapshot

DATA = "describe Data\n\nentity Item:\n    id: text identity\n    n: int\n"
OWN = "state items: set[Item]"
BOTH = OWN + "\n\nstate data_items: set[Data.Item]"
HEAD = """\
describe Probe

from "data.vard" import Data

contract probe
    actors: staff
    default deny: denied
    events: EVENTS

codes:
    denied blocked
    bad blocked

describe Host:
    host weight(item: Data.Item): int
    action note(item: Data.Item)
    action mark(item: Item)

entity Item:
    id: int identity
    n: int

STATES

entity Carrier:
    id: int identity
    target: Data.Item
    own: Item

state carriers: set[Carrier]

event go(id: int) by staff:
    requires:
        exists before.carriers[id]  else bad
        before.carriers[id].target.n > 0  else bad
        before.carriers[id].own.n > 1  else bad
"""
# The model whose one state of an Item holds the Item of this file.
ONE = HEAD.replace("EVENTS", "go").replace("STATES", OWN)
MODEL = (
    HEAD.replace("EVENTS", "go, take, pick, move").replace("STATES", BOTH)
    + """
event take(key: text) by staff:
    let:
        item = before.data_items[key]
    requires:
        exists item  else bad
        item.n > 0  else bad
        weight(item) > 0  else bad
    effects:
        note(item)

event pick(key: int) by staff:
    let:
        item = before.items[key]
    requires:
        exists item  else bad
        item.n > 0  else bad
    effects:
        mark(item)

event move(id: int, to: text) by staff:
    requires:
        exists before.carriers[id]  else bad
        exists before.data_items[to]  else bad
    ensures:
        after.carriers[id] == before.carriers[id] with (target: before.data_items[to])

let plan = Data.Item(id: "plan", n: 2)
let spare = Data.Item(id: "spare", n: 1)
let lamp = Item(id: 7, n: 3)

scenario "A carrier reads a field of each of its two items":
    given data_items == {plan}
    given items == {lamp}
    given carriers == {Carrier(id: 1, target: plan, own: lamp)}
    when go(id: 1) by staff
    then admitted
    refused bad if id == 2
    refused bad if data_items == {plan with (n: 0)}
    refused bad if items == {lamp with (n: 1)}

scenario "A host function and an action take an item of the other file":
    given data_items == {plan}
    given items == {lamp}
    given carriers == {}
    given weight(plan) == 4
    when take(key: "plan") by staff
    effects note(plan)
    refused bad if weight(plan) == 0

scenario "An action takes an item of this file":
    given data_items == {plan}
    given items == {lamp}
    given carriers == {}
    when pick(key: 7) by staff
    effects mark(lamp)

scenario "A carrier takes another item of the other file":
    given data_items == {plan, spare}
    given items == {lamp}
    given carriers == {Carrier(id: 1, target: plan, own: lamp)}
    when move(id: 1, to: "spare") by staff
    then after.carriers == {Carrier(id: 1, target: spare, own: lamp)}
    refused bad if to == "none"
"""
)
STATE = {
    "items": {"7": {"n": 3}},
    "data_items": {"plan": {"n": 2}},
    "carriers": {"1": {"target": "plan", "own": 7}},
}
MAP = """\
[states.items]
query = "select id, n from items"

[states.data_items]
query = "select id, n from data_items"

[states.carriers]
query = "select id, target, own from carriers"
"""


class EntityNames(ProjectCase):
    def check(self, model: str) -> str:
        files = {"probe.vard": model, "data.vard": DATA}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        return out

    def decide(self, state: dict) -> tuple[int, str]:
        attempt = {"actor": "staff", "event": "go", "args": {"id": 1}}
        files = {
            "probe.vard": MODEL,
            "data.vard": DATA,
            "attempt.json": json.dumps({"state": state, "attempt": attempt}),
        }
        code, _, err = self.run_in(files, ".", "decide", "probe.vard", "attempt.json")
        return code, err

    def test_a_state_of_another_entity_of_the_name_holds_no_record(self):
        # `items` holds the Item of this file, so no state holds a Data.Item.
        # `vard check` refuses a field that refers to an entity that no state holds (§4.13).
        files = {"probe.vard": ONE, "data.vard": DATA}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn(
            "probe.vard:27: field Carrier.target refers to a record of Item, and no state holds Item records",
            out,
        )

    def test_each_event_lowers_where_each_entity_has_its_state(self):
        self.assertNotIn("cannot run yet", self.check(MODEL))

    def test_the_scenarios_read_each_entity_in_its_own_state(self):
        files = {"probe.vard": MODEL, "data.vard": DATA}
        code, out, err = self.run_in(files, ".", "scenarios", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("4 of 4 scenarios pass; 9 of 9 lines pass", out)

    def test_a_reference_takes_the_identity_of_its_own_entity(self):
        self.assertEqual(self.decide(STATE), (0, ""))
        # The Item of this file has an integer identity, and a Data.Item a text.
        carrier = {"target": 7, "own": 7}
        code, err = self.decide({**STATE, "carriers": {"1": carrier}})
        self.assertEqual(code, 2)
        self.assertIn("state.carriers.1.target must be a string", err)
        carrier = {"target": "plan", "own": "plan"}
        code, err = self.decide({**STATE, "carriers": {"1": carrier}})
        self.assertEqual(code, 2)
        self.assertIn("state.carriers.1.own must be the integer identity", err)

    def test_a_database_gives_each_reference_as_its_own_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "probe.vard").write_text(MODEL)
            Path(tmp, "data.vard").write_text(DATA)
            Path(tmp, "map.toml").write_text(MAP)
            db = str(Path(tmp, "probe.db"))
            with sqlite3.connect(db) as conn:
                conn.execute("create table items (id integer primary key, n integer)")
                conn.execute("create table data_items (id text primary key, n integer)")
                conn.execute(
                    "create table carriers (id integer primary key, target text, "
                    "own integer)"
                )
                conn.execute("insert into items values (7, 3)")
                conn.execute("insert into data_items values ('plan', 2)")
                conn.execute("insert into carriers values (1, 'plan', 7)")
            conn.close()
            found = db_snapshot.sqlite_snapshot(
                str(Path(tmp, "probe.vard")), str(Path(tmp, "map.toml")), db
            )
        self.assertEqual(found, {"state": STATE})


if __name__ == "__main__":
    unittest.main()
