"""The name of a host value in a program and in a snapshot: its declared name, also
where a line reads it through the name of its description, as `Source.valid(name)`
(docs/cli.md, "Application snapshots"). Two host values of one name have no snapshot
that tells them apart."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import application, asked
from vard.prepared import Prepared
from vard.schema import Schema

HOSTS = """\
describe Shared

entity Item:
    id: int identity
    name: text

struct Report:
    open: bool
    tags: set[text]

describe Source:
    host valid(name: text): bool
    host report(id: int): Report
    host found(file: text): set[Item]
    host now: int
    host open: bool
    host clock: Report
    host stock: set[Item]
    host limit: int?
    host name: text
"""
MODEL = """\
describe Model
from "hosts.vard" import Source, Item

codes:
    denied    blocked
    taken     blocked
    invalid   blocked
    closed    blocked
    untagged  blocked

contract Rules
    actors: staff
    default deny: denied
    events: add, close, load

state items: set[Item]
    invariant:
        all i in items:
            Source.valid(i.name)

event add(id: int, name: text) by staff:
    requires:
        missing before.items[id]  else taken
        Source.valid(name)  else invalid
    ensures:
        after.items == before.items + {Item(id: id, name: name)}

event close(id: int) by staff:
    requires:
        Source.report(id).open  else closed
        "a" in Source.report(id).tags  else untagged
    ensures:
        after.items == before.items

event load(file: text) by staff:
    ensures:
        after.items == Source.found(file)
"""
SCENARIOS = """\
describe Scenarios as Model from "model.vard"
from "hosts.vard" import Source, Item

let a = Item(id: 1, name: "a")

scenario "An item with a valid name is added":
    given items == {}
    given Source.valid("a") == true
    when add(id: 1, name: "a") by staff
    then after.items == {a}
    refused invalid if Source.valid("a") == false
"""
VALID = 'from "hosts.vard" import Source, Item'
REQUIRED = "        Source.valid(name)  else invalid\n"
FILES = {"hosts.vard": HOSTS, "model.vard": MODEL}


def attempt(event: str, args: dict, host: dict, **more: dict) -> dict:
    return {
        "state": {"items": {}},
        "host": host,
        "attempt": {"actor": "staff", "event": event, "args": args},
        **more,
    }


ADD = {"id": 1, "name": "a"}


class Case(ProjectCase):
    def vard(self, snapshot: dict | None, *argv: str, files: dict | None = None):
        files = dict(FILES if files is None else files)
        if snapshot is not None:
            files["snapshot.json"] = json.dumps(snapshot)
        return self.run_in(files, ".", *argv)

    def decide(self, snapshot: dict, *options: str, files: dict | None = None):
        argv = ("decide", *options, "model.vard", "snapshot.json")
        return self.vard(snapshot, *argv, files=files)


class OneName(Case):
    def test_a_call_through_a_description_reads_the_rows_of_the_declared_name(self):
        code, _, err = self.decide(attempt("add", ADD, {"valid": [["a", True]]}))
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.decide(attempt("add", ADD, {"valid": [["a", False]]}))
        self.assertEqual(code, 2)
        self.assertIn("refused invalid (blocked)", err)

    def test_a_snapshot_names_no_description(self):
        code, _, err = self.decide(attempt("add", ADD, {"Source.valid": [["a", True]]}))
        self.assertEqual(code, 2)
        self.assertIn("host has no Source.valid", err)

    def test_an_invariant_reads_the_rows_of_the_declared_name(self):
        state = {"state": {"items": {"1": {"name": "a"}}}}
        code, _, err = self.decide(
            {**state, "host": {"valid": [["a", True]]}}, "--state"
        )
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.decide(
            {**state, "host": {"valid": [["a", False]]}}, "--state"
        )
        self.assertEqual(code, 2)
        self.assertIn("model.vard:19", err)

    def test_a_transition_reads_the_rows_of_the_declared_name(self):
        after = {"items": {"1": {"name": "a"}}}
        snapshot = attempt("add", ADD, {"valid": [["a", True]]}, after=after)
        code, _, err = self.vard(snapshot, "verify", "model.vard", "snapshot.json")
        self.assertEqual((code, err), (0, "vard: conforms: admitted; effects none\n"))

    def test_a_struct_through_a_description(self):
        def report(tags: list) -> dict:
            return {"report": [[7, {"open": True, "tags": tags}]]}

        code, _, err = self.decide(attempt("close", {"id": 7}, report(["a"])))
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.decide(attempt("close", {"id": 7}, report(["b"])))
        self.assertEqual(code, 2)
        self.assertIn("refused untagged (blocked)", err)

    def test_a_set_of_records_through_a_description(self):
        def loaded(name: str) -> dict:
            host = {"valid": [["b", True]], "found": [["f", {"2": {"name": "b"}}]]}
            after = {"items": {"2": {"name": name}}}
            return attempt("load", {"file": "f"}, host, after=after)

        code, _, err = self.vard(loaded("b"), "verify", "model.vard", "snapshot.json")
        self.assertEqual((code, err), (0, "vard: conforms: admitted; effects none\n"))
        code, _, _ = self.vard(loaded("c"), "verify", "model.vard", "snapshot.json")
        self.assertEqual(code, 1)

    def test_a_scenario_states_a_row_through_a_description(self):
        files = {**FILES, "scenarios.vard": SCENARIOS}
        code, out, err = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("1 of 1 scenarios pass; 2 of 2 lines pass", out)

    def test_a_scenario_states_a_row_once_under_either_name(self):
        scenarios = SCENARIOS.replace(
            "import Source, Item", "import Source, Item, valid"
        )
        scenarios = scenarios.replace(
            "    when add", '    given valid("a") == false\n    when add'
        )
        files = {**FILES, "scenarios.vard": scenarios}
        code, out, _ = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual(code, 2, out)
        self.assertIn("scenarios.vard:9: this line states what line 8 states", out)


class OneTable(unittest.TestCase):
    def test_a_program_reads_one_table_under_either_name(self):
        model = MODEL.replace(VALID, VALID + ", valid")
        model = model.replace(REQUIRED, REQUIRED + '        valid("b")  else invalid\n')
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "hosts.vard").write_text(HOSTS)
            Path(tmp, "model.vard").write_text(model)
            schema = Schema(application.load(str(Path(tmp, "model.vard"))))
            program = asked.event(Prepared(schema), "add")
        self.assertEqual(list(program.hosts), ["valid"])


OTHER = """\
describe Other:
    host valid(name: text): bool
    host found: bool
"""
# A model whose event reads `Source.valid` and whose invariant reads `Other.valid`.
NAMESAKE = MODEL.replace(VALID, VALID + '\nfrom "other.vard" import Other')
TWO = NAMESAKE.replace(
    "            Source.valid(i.name)", "            Other.valid(i.name)"
)
TWO_FILES = {"hosts.vard": HOSTS, "other.vard": OTHER, "model.vard": TWO}
ADDED = {"items": {"1": {"name": "a"}}}
TWO_READ = (
    "other.vard:2: a host function named valid is also declared in hosts.vard, line 12, "
    "and the specification reads both: a snapshot knows a host function by its name; "
    "rename one of them"
)


class TwoOfOneName(Case):
    def test_vard_check_refuses_two_host_functions_that_the_specification_reads(self):
        # The requirement of `add` reads `Source.valid`, and the invariant `Other.valid`.
        code, out, _ = self.vard(None, "check", "model.vard", files=TWO_FILES)
        self.assertEqual(code, 1, out)
        self.assertIn(TWO_READ, out)

    def test_a_host_value_that_no_line_reads_changes_nothing(self):
        files = {**TWO_FILES, "model.vard": NAMESAKE}
        snapshot = attempt("add", ADD, {"valid": [["a", True]]}, after=ADDED)
        argv = ("verify", "model.vard", "snapshot.json")
        code, _, err = self.vard(snapshot, *argv, files=files)
        self.assertEqual((code, err), (0, "vard: conforms: admitted; effects none\n"))

    def test_a_scenario_states_one_host_value_of_a_name(self):
        scenarios = SCENARIOS.replace(
            "import Source, Item", 'import Source, Item\nfrom "other.vard" import Other'
        )
        scenarios = scenarios.replace(
            "    when add", '    given Other.valid("b") == false\n    when add'
        )
        files = {**TWO_FILES, "model.vard": NAMESAKE, "scenarios.vard": scenarios}
        code, out, _ = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual(code, 2, out)
        self.assertIn(
            "scenarios.vard:10: this line and line 9 state two host values named valid; "
            "a snapshot cannot tell them apart",
            out,
        )

    def test_vard_check_refuses_a_host_function_that_a_scenario_states_beside_its_namesake(
        self,
    ):
        # The scenario states `Other.valid`, and the event reads `Source.valid`.
        scenarios = SCENARIOS.replace(
            "import Source, Item", 'import Source, Item\nfrom "other.vard" import Other'
        ).replace("Source.valid(", "Other.valid(")
        files = {**TWO_FILES, "model.vard": NAMESAKE, "scenarios.vard": scenarios}
        code, out, _ = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual(code, 2, out)
        self.assertIn(TWO_READ, out)

    def test_a_scenario_states_a_value_and_a_function_of_one_name_apart(self):
        scenarios = SCENARIOS.replace(
            "import Source, Item",
            'import Source, Item\nfrom "other.vard" import found',
        ).replace(
            "    when add",
            '    given found == true\n    given Source.found("f") == {a}\n    when add',
        )
        files = {**TWO_FILES, "model.vard": NAMESAKE, "scenarios.vard": scenarios}
        code, out, _ = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual(code, 2, out)
        self.assertIn(
            "scenarios.vard:11: this line and line 10 state two host values named found",
            out,
        )


# A model whose lines read host values without parameters through `Source`.
VALUES = """\
describe Model
from "hosts.vard" import Source, Item

codes:
    denied    blocked
    late      blocked
    closed    blocked
    untagged  blocked
    unknown   blocked
    over      blocked

contract Rules
    actors: staff
    default deny: denied
    events: stamp, tag, take, cap, bound

state items: set[Item]
    invariant:
        count(items) <= Source.now

event stamp(at: int) by staff:
    requires:
        at <= Source.now  else late
        Source.open  else closed
    ensures:
        after.items == before.items

event tag() by staff:
    requires:
        Source.clock.open  else closed
        "a" in Source.clock.tags  else untagged
    ensures:
        after.items == before.items

event take(id: int) by staff:
    returns:
        found: set[Item] = Source.stock
    requires:
        some(i in Source.stock where i.id == id)  else unknown
        count(Source.stock) <= Source.now  else over
    ensures:
        after.items == Source.stock

event cap(n: int) by staff:
    requires:
        n <= (Source.limit ?? 0)  else over
    ensures:
        after.items == before.items

event bound() by staff:
    requires:
        exists Source.limit  else unknown
    ensures:
        after.items == before.items
"""
VALUE_FILES = {"hosts.vard": HOSTS, "model.vard": VALUES}
VALUE_EVENTS = ("stamp", "tag", "take", "cap", "bound")
# The same model with each host value imported and read by its name.
BARE = VALUES.replace(VALID, VALID + ", now, open, clock, stock, limit").replace(
    "Source.", ""
)
VALUE_SCENARIOS = """\
describe Scenarios as Model from "model.vard"
from "hosts.vard" import Source

scenario "An attempt before the time of the host is admitted":
    given items == {}
    given Source.now == 5
    given Source.open == true
    when stamp(at: 3) by staff
    then admitted
    refused late if Source.now == 2
    refused closed if Source.open == false
"""


def programs(model: str, events: tuple = VALUE_EVENTS) -> dict[str, list[str]]:
    """The host values that the transition of each event reads, and those that the check of a state reads, in the order of the reads."""
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "hosts.vard").write_text(HOSTS)
        Path(tmp, "model.vard").write_text(model)
        schema = Schema(application.load(str(Path(tmp, "model.vard"))))
        found = {event: asked.event(Prepared(schema), event, True) for event in events}
        found["state"] = asked.state(Prepared(schema))
    return {name: list(about.hosts) for name, about in found.items()}


# A model whose lines give the name of the description to a name of their own, of a
# record with a field `name`, as the host value `Source.name` has.
LOCALS = """\
describe Model
from "hosts.vard" import Source, Item

codes:
    denied   blocked
    unnamed  blocked
    unknown  blocked
    closed   blocked

contract Rules
    actors: staff
    default deny: denied
    events: each, one, open

state items: set[Item]

event each() by staff:
    requires:
        all Source in before.items:
            Source.name != ""
        else unnamed
    ensures:
        after.items == before.items

event one(id: int) by staff:
    let Source = before.items[id]
    requires:
        exists Source  else unknown
        Source.name != ""  else unnamed
    ensures:
        after.items == before.items

event open() by staff:
    requires:
        Source.open  else closed
    ensures:
        after.items == before.items
"""


class ValuePrograms(unittest.TestCase):
    def test_a_name_of_the_line_hides_a_description(self):
        found = programs(LOCALS, ("each", "one", "open"))
        self.assertEqual(found["each"], [])
        self.assertEqual(found["one"], [])
        self.assertIn("open", found["open"])

    def test_a_read_through_a_description_is_the_read_of_the_name(self):
        # A value, a condition, a field and a set of a struct, a set of records in
        # `some`, in `count`, as a field of the response, and as a state after the event,
        # and a value that may be missing.
        qualified, bare = programs(VALUES), programs(BARE)
        for name, hosts in qualified.items():
            with self.subTest(name):
                self.assertEqual(hosts, bare[name])
                self.assertNotIn("Source", " ".join(hosts))
        self.assertIn("now", qualified["state"])


class Values(Case):
    def stamp(self, now: int, opened: bool = True, **more: dict) -> dict:
        host = {"now": now, "open": opened}
        return attempt("stamp", {"at": 3}, host, **more)

    def test_a_requirement_reads_a_value_through_a_description(self):
        code, _, err = self.decide(self.stamp(5), files=VALUE_FILES)
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.decide(self.stamp(2), files=VALUE_FILES)
        self.assertEqual(code, 2)
        self.assertIn("refused late (blocked)", err)
        code, _, err = self.decide(self.stamp(5, False), files=VALUE_FILES)
        self.assertEqual(code, 2)
        self.assertIn("refused closed (blocked)", err)

    def test_a_snapshot_names_the_value_by_its_declared_name(self):
        snapshot = attempt("stamp", {"at": 3}, {"Source.now": 5, "open": True})
        code, _, err = self.decide(snapshot, files=VALUE_FILES)
        self.assertEqual(code, 2)
        self.assertIn("host has no Source.now", err)

    def test_an_invariant_reads_a_value_through_a_description(self):
        state = {"state": {"items": {"1": {"name": "a"}}}}
        code, _, err = self.decide(
            {**state, "host": {"now": 1}}, "--state", files=VALUE_FILES
        )
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.decide(
            {**state, "host": {"now": 0}}, "--state", files=VALUE_FILES
        )
        self.assertEqual(code, 2)
        self.assertIn("model.vard:19", err)

    def test_a_transition_reads_records_through_a_description(self):
        def taken(name: str, found: str) -> dict:
            host = {"now": 2, "stock": {"2": {"name": "b"}}}
            after = {"items": {"2": {"name": name}}}
            response = {"found": {"2": {"name": found}}}
            return attempt("take", {"id": 2}, host, after=after, response=response)

        argv = ("verify", "model.vard", "snapshot.json")
        code, _, err = self.vard(taken("b", "b"), *argv, files=VALUE_FILES)
        self.assertEqual((code, err), (0, "vard: conforms: admitted; effects none\n"))
        code, _, err = self.vard(taken("c", "b"), *argv, files=VALUE_FILES)
        self.assertEqual(code, 1)
        self.assertIn("mismatch at model.vard:42", err)
        code, _, err = self.vard(taken("b", "c"), *argv, files=VALUE_FILES)
        self.assertEqual(code, 1)
        self.assertIn("mismatch at model.vard:37", err)

    def test_a_scenario_states_a_value_through_a_description(self):
        files = {**VALUE_FILES, "scenarios.vard": VALUE_SCENARIOS}
        code, out, err = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("1 of 1 scenarios pass; 3 of 3 lines pass", out)

    def test_a_scenario_states_a_value_once_under_either_name(self):
        scenarios = VALUE_SCENARIOS.replace(
            "import Source", "import Source, now"
        ).replace("    when stamp", "    given now == 6\n    when stamp")
        files = {**VALUE_FILES, "scenarios.vard": scenarios}
        code, out, _ = self.vard(None, "scenarios", "scenarios.vard", files=files)
        self.assertEqual(code, 2, out)
        self.assertIn("scenarios.vard:8: this line states what line 6 states", out)

    def test_a_scenario_states_a_state_of_the_name_of_a_host_value(self):
        # The state `items` and the host value `Source.items` are two paths.
        stated = {
            "host items(of: text): bool": 'given Source.items("a") == true',
            "host items: bool": "given Source.items == true",
        }
        for declared, line in stated.items():
            hosts = HOSTS + f"    {declared}\n"
            scenarios = VALUE_SCENARIOS.replace(
                "    when stamp", f"    {line}\n    when stamp"
            )
            files = {
                "hosts.vard": hosts,
                "model.vard": VALUES,
                "scenarios.vard": scenarios,
            }
            with self.subTest(declared):
                code, out, err = self.vard(
                    None, "scenarios", "scenarios.vard", files=files
                )
                self.assertEqual((code, err), (0, ""), out)

    def test_two_host_values_of_one_name_do_not_check(self):
        other = "describe Other:\n    host now: int\n"
        model = VALUES.replace(VALID, VALID + '\nfrom "other.vard" import Other')
        model = model.replace("count(items) <= Source.now", "count(items) <= Other.now")
        files = {"hosts.vard": HOSTS, "other.vard": other, "model.vard": model}
        after = {"items": {}}
        snapshot = self.stamp(5, after=after)
        argv = ("verify", "model.vard", "snapshot.json")
        code, _, err = self.vard(snapshot, *argv, files=files)
        self.assertEqual(code, 2)
        self.assertIn(
            "hosts.vard:15: the model does not check: a host value named now is also declared in other.vard, line 2",
            err,
        )


class FunctionAsValue(Case):
    """A host function that a line names without arguments."""

    def check(self, line: str) -> tuple[int, str]:
        scenarios = SCENARIOS.replace(
            '    given Source.valid("a") == true\n',
            f'{line}\n    given Source.valid("a") == true\n',
        )
        files = {**FILES, "scenarios.vard": scenarios}
        code, out, err = self.vard(None, "check", "scenarios.vard", files=files)
        return code, out + err

    def test_a_scenario_that_states_a_function_as_a_value(self):
        code, said = self.check("    given Source.valid == true")
        self.assertEqual(code, 1, said)
        self.assertIn(
            "scenarios.vard:8: `Source.valid` takes parameters: "
            "call it as Source.valid(...)",
            said,
        )
        self.assertNotIn("Traceback", said)

    def test_a_line_of_an_event_that_reads_a_function_as_a_value(self):
        model = MODEL.replace(VALID, VALID + ", valid").replace(
            REQUIRED, "        valid  else invalid\n"
        )
        code, out, err = self.vard(
            None, "check", "model.vard", files={**FILES, "model.vard": model}
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn(
            "model.vard:24: `valid` takes parameters: call it as valid(...)", out + err
        )


if __name__ == "__main__":
    unittest.main()
