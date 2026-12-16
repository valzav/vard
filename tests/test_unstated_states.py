"""A state that no defining line of an event states stays unchanged (docs/language-reference.md
§6). A postcondition that reads it after the event reads the state before the event,
which `vard check` reports, and a change of it is a mismatch that names the event."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from test_application import diagnostics
from test_model_scenarios import Case, failed_lines

from vard import verify
from vard.parse import parse_model_file

HEAD = """describe Stock

codes:
    not_permitted  blocked

entity Item:
    sku: text identity
    count: int

state items: set[Item]
state kept: set[Item]

contract stock
    actors: staff
    default deny: not_permitted
    events: change

event change(sku: text) by staff:
"""


def model(ensures: str, returns: str = "", lets: str = "") -> str:
    """The model whose event `change` has these lines under `ensures:`, these
    fields under `returns:`, and these bindings under `let:`."""
    lines = HEAD
    if returns:
        lines += f"    returns:\n        {returns}\n"
    if lets:
        lines += f"    let:\n        {lets}\n"
    body = "".join(f"        {line}\n" for line in ensures.splitlines())
    return f"{lines}    ensures:\n{body}"


def message(state: str) -> str:
    return (
        f"this line reads `after.{state}`, and no defining line of change states "
        f"{state}, so the frame keeps it unchanged: state the change with a defining "
        f"line, or read `before.{state}`"
    )


def unstated(text: str, files: dict[str, str] | None = None) -> list[tuple[int, str]]:
    """The lines that read a state that no defining line states, with the message."""
    found = diagnostics({"actions.vard": text, **(files or {})})
    return [(d.line, d.message) for d in found if "no defining line" in d.message]


def line_of(text: str, part: str) -> int:
    return next(i for i, line in enumerate(text.splitlines(), 1) if part in line)


class Checks(unittest.TestCase):
    def test_a_binding_or_a_computed_field_reads_what_its_value_reads(self):
        text = model("exists item", lets="item = after.items[sku]")
        self.assertEqual(
            unstated(text), [(line_of(text, "exists item"), message("items"))]
        )
        text = model("total >= 0", returns="total: int = count(after.kept)")
        self.assertEqual(
            unstated(text), [(line_of(text, "total >= 0"), message("kept"))]
        )

    def test_a_name_that_a_line_binds_is_not_the_events_binding(self):
        # `mine` under `all` is the item, not the binding that reads after.items.
        text = model(
            "all mine in before.items:\n    mine.count >= 0",
            lets="mine = after.items[sku]",
        )
        self.assertEqual(unstated(text), [])

    def test_no_local_name_takes_a_name_of_an_event(self):
        # A program reads `before`, `after`, and `actor` before any name of the file,
        # so a local name of one would mean one thing to the check and another to it.
        def held(lines: str) -> str:
            return model("true").replace(
                "state kept: set[Item]\n", f"state kept: set[Item]\n{lines}"
            )

        def with_parameter(name: str) -> str:
            return model("true").replace(
                "change(sku: text)", f"change(sku: text, {name}: int)"
            )

        def refinement(name: str) -> str:
            return f"some({name} in kept where {name}.count == 1)"

        cases = [
            ("a parameter of an event", "after", with_parameter("after")),
            ("a parameter of an event", "actor", with_parameter("actor")),
            ("a binding", "before", model("true", lets="before = 1")),
            (
                "a response field",
                "after",
                model("after >= 0", returns="after: int = 1"),
            ),
            ("a name of `all`", "after", model("all after in before.items:\n    true")),
            ("a name of `all`", "actor", model("all actor in before.items:\n    true")),
            (
                "a name of `some`",
                "before",
                model("some(before in before.kept) or true"),
            ),
            *(
                (
                    "a parameter of a `let`",
                    name,
                    model("true") + f"\nlet low({name}: Item) = {name}.count < 1\n",
                )
                for name in ("before", "after", "actor")
            ),
            *(
                (
                    "a name of a filter in a `let`",
                    name,
                    model("true")
                    + f"\nlet low = count({{{name} in kept where {name}.count < 1}})\n",
                )
                for name in ("before", "after", "actor")
            ),
            *(
                (
                    f"a name of `some` in a refinement of {kind}",
                    name,
                    model("true") + f"\n{head}: int where {refinement(name)}\n",
                )
                for kind, head in (
                    ("a struct", "struct Detail:\n    score"),
                    ("an enum", "enum Tag:\n    marked:\n        score"),
                )
                for name in ("before", "after", "actor")
            ),
            *(
                (
                    "a name of `some` in a rule of an input",
                    name,
                    model("true")
                    + "\ninput Patch: partial Item\n    where count:\n"
                    + f"        {refinement(name)}  else not_permitted\n",
                )
                for name in ("before", "after", "actor")
            ),
            (
                "a name of `some` in a refinement of a parameter of an event",
                "before",
                model("true").replace(
                    "change(sku: text)",
                    "change(sku: text where some(before in before.kept where "
                    "before.count == 1) else not_permitted)",
                ),
            ),
            (
                "a name of `some` in a default of a field",
                "actor",
                model("true").replace(
                    "    count: int\n",
                    "    count: int\n    low: bool = some(actor in [1] where actor == 1)\n",
                ),
            ),
            *(
                (
                    "a name of `all` under `invariant:`",
                    name,
                    held(
                        f"    invariant:\n        all {name} in kept:\n"
                        f"            {name}.count >= 0\n"
                    ),
                )
                for name in ("before", "after", "actor")
            ),
        ]
        for where, name, text in cases:
            said = (
                "`actor` names the actor of an event; a local name may not take it"
                if name == "actor"
                else f"`{name}` names the state {name} an event; a local name may "
                "not take it"
            )
            with self.subTest(where=where, name=name):
                found = [d.message for d in diagnostics({"actions.vard": text})]
                self.assertEqual(found, [said])

    def test_a_parameter_of_a_continued_heading_is_reported_at_its_own_line(self):
        # The name stands on one line and its type on the next.
        heading = "change(sku: text,\n    after:\n        int)"
        text = model("true").replace("change(sku: text)", heading)
        found = [(d.line, d.message) for d in diagnostics({"actions.vard": text})]
        said = "`after` names the state after an event; a local name may not take it"
        self.assertEqual(found, [(line_of(text, "    after:"), said)])
        text = model("true") + "\nlet low(\n    actor:\n        Item) = true\n"
        found = [(d.line, d.message) for d in diagnostics({"actions.vard": text})]
        said = "`actor` names the actor of an event; a local name may not take it"
        self.assertEqual(found, [(line_of(text, "    actor:"), said)])

    def test_the_model_keeps_the_name_of_a_parameter_as_a_plain_text(self):
        # A plugin or a host gets these names, and some readers of a text take
        # nothing but a `str` itself.
        text = (
            model("true").replace("change(sku: text)", "change(sku: text,\n    n: int)")
            + "\nlet low(item: Item) = true\n\nelement view:\n"
            + "    title: text\n\nview Details(label: text):\n    title: label\n"
        )
        source = parse_model_file("actions.vard", text)
        event, define, element = source.events[0], source.defines[0], source.elements[0]
        names = [name for d in (event, define, element) for name, _ in d.params]
        self.assertEqual(names, ["sku", "n", "item", "label"])
        self.assertEqual({type(name) for name in names}, {str})
        self.assertEqual(
            event.param_lines, (line_of(text, "change("), line_of(text, "    n: int"))
        )

    def test_a_name_of_a_declared_element_may_be_a_name_of_an_event(self):
        # An element reads no state around an event, so its parameter and its
        # binding may take the three names.
        for name in ("before", "after", "actor"):
            ui = (
                "describe UI\n\nelement view:\n    title: text\n\n"
                f"view Details({name}: text):\n    title: {name}\n\n"
                f'view Other:\n    let {name} = "title"\n    title: {name}\n'
            )
            with self.subTest(name=name):
                self.assertEqual(diagnostics({"actions.vard": ui}), [])

    def test_a_state_written_qualified_is_the_same_state(self):
        for ensures in (
            "after.items == before.items\ncount(after.Stock.items) >= 0",
            "after.Stock.items == before.Stock.items\ncount(after.items) >= 0",
        ):
            with self.subTest(ensures):
                self.assertEqual(unstated(model(ensures)), [])

    def test_a_line_that_reads_a_state_that_no_line_states_is_a_problem(self):
        # The older way of stating an add, before only a defining line let a state
        # change: each line reads the state after the event, and none states it.
        text = model(
            "all i in before.items:\n"
            "    exists after.items[i.sku]\n"
            "exists after.items[sku]"
        )
        self.assertEqual(
            unstated(text),
            [
                (line_of(text, "exists after.items[i.sku]"), message("items")),
                (line_of(text, "exists after.items[sku]"), message("items")),
            ],
        )

    def test_a_defining_line_lets_the_event_read_its_state(self):
        add = "after.items[sku] == Item(sku: sku, count: 0)"
        for name, ensures in (
            ("a record", f"{add}\nall i in after.items: i.count >= 0"),
            ("the state on the right", "Item(sku: sku, count: 0) == after.items[sku]"),
            ("a record under a when", f"when exists after.items[sku]:\n    {add}"),
            (
                "the whole state",
                "after.items == before.items + {Item(sku: sku, count: 0)}",
            ),
            ("a choice", 'after.items == (if sku == "" then before.items else {})'),
            ("a removal", "missing after.items[sku]\ncount(after.items) >= 0"),
        ):
            with self.subTest(name):
                self.assertEqual(unstated(model(ensures)), [])

    def test_a_line_with_the_state_after_on_both_sides_states_neither(self):
        text = model("after.items[sku] == after.kept[sku]")
        line = line_of(text, "after.kept[sku]")
        self.assertEqual(
            unstated(text), [(line, message("items")), (line, message("kept"))]
        )

    def test_each_part_of_a_line_reads_the_state(self):
        add = "after.items[sku] == Item(sku: sku, count: 0)"
        for name, ensures, returns, part in (
            (
                "a bound on a response field",
                "total == count(after.kept)",
                "total: int",
                "total ==",
            ),
            (
                "the items of an all",
                f"{add}\nall k in after.kept:\n    k.count >= 0",
                "",
                "all k",
            ),
            (
                "the condition of a when",
                f"when count(after.kept) == 0:\n    {add}",
                "",
                "when",
            ),
        ):
            with self.subTest(name):
                text = model(ensures, returns)
                self.assertEqual(
                    unstated(text), [(line_of(text, part), message("kept"))]
                )

    def test_a_qualified_state_reads_as_its_name(self):
        data = "describe Data\n\nentity Item:\n    id: int identity\n\nstate items: set[Item]\n"
        text = (
            'from "data.vard" import Data\n\ndescribe Actions\n\n'
            "codes:\n    denied  blocked\n\n"
            "contract c\n    actors: staff\n    default deny: denied\n    events: go\n\n"
            "event go() by staff:\n    ensures:\n        LINE\n"
        )
        files = {"data.vard": data}
        stated = "after.Data.items == before.Data.items"
        self.assertEqual(unstated(text.replace("LINE", stated), files), [])
        read = text.replace("LINE", "count(after.Data.items) == 0")
        self.assertEqual(
            unstated(read, files),
            [
                (
                    line_of(read, "count("),
                    (
                        "this line reads `after.Data.items`, and no defining line of go "
                        "states Data.items, so the frame keeps it unchanged: state the "
                        "change with a defining line, or read `before.Data.items`"
                    ),
                )
            ],
        )


# An event that states the record it adds, and an event that states no line at all.
STOCK = HEAD.replace("    events: change\n", "    events: add, touch\n").replace(
    "event change(sku: text) by staff:\n",
    "event add(sku: text) by staff:\n"
    "    ensures:\n"
    "        after.items[sku] == Item(sku: sku, count: 0)\n\n"
    "event touch(sku: text) by staff:\n"
    "    requires:\n"
    '        sku != ""  else not_permitted\n',
)
SCENARIOS = """describe StockScenarios as Stock from "actions.vard"

let lamp = Item(sku: "lamp", count: 3)

scenario "A touch changes nothing":
    given items == {lamp}
    when touch(sku: "desk") by staff
    then after.items == {lamp, Item(sku: "desk", count: 0)}

scenario "An add changes only its record":
    given items == {lamp, Item(sku: "desk", count: 1)}
    when add(sku: "lamp") by staff
    then after.items == {Item(sku: "lamp", count: 0), Item(sku: "desk", count: 2)}
"""
DECLARATION = line_of(STOCK, "state items:")
CAUSE = "the state `items` changed, and no defining line of touch states it"


class Verdicts(Case):
    def test_a_mismatch_of_a_state_that_no_line_states_names_the_event(self):
        files = {"actions.vard": STOCK, "actions_scenarios.vard": SCENARIOS}
        code, out = self.scenarios(files, "actions_scenarios.vard")
        self.assertEqual(code, 1, out)
        self.assertEqual(
            failed_lines(out),
            [
                'then after.items == {lamp, Item(sku: "desk", count: 0)}',
                'then after.items == {Item(sku: "lamp", count: 0), Item(sku: "desk", count: 2)}',
            ],
        )
        site = f"actions.vard:{DECLARATION}"
        self.assertIn(f"failed: mismatch at {site} ({CAUSE})\n", out)
        # The event states the state, so its frame says nothing more.
        self.assertIn(f"failed: mismatch at {site}\n", out)

    def test_a_markdown_scenario_names_the_cause(self):
        suite = """\
```toml
# base: touch
[state.kept]
[state.items.lamp]
count = 3
[attempt]
actor = "staff"
event = "touch"
[attempt.args]
sku = "desk"
```

```toml
name = "A touch that removes a record"
base = "touch"
expect = "admitted"
transition = "conforms"
unset = ["after.items.lamp"]
```
"""
        code, out, err = self.run_in(
            {"actions.vard": STOCK, "touch.md": suite},
            ".",
            "scenarios",
            "actions.vard",
            "touch.md",
        )
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"mismatch at actions.vard:{DECLARATION}: {CAUSE}", out)

    def test_vard_verify_names_the_cause(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "actions.vard"))
            Path(path).write_text(STOCK)
            # A record of a state with one key field sits under its key.
            lamp = {"count": 3}
            snapshot = {
                "state": {"items": {"lamp": lamp}, "kept": {}},
                "host": {},
                "attempt": {"actor": "staff", "event": "touch", "args": {"sku": "d"}},
                "after": {"items": {}, "kept": {}},
                "response": {},
            }
            result = verify.check(path, json.dumps(snapshot))
        site = f"{path}:{DECLARATION}"
        self.assertEqual(result.result, "nonconforming")
        self.assertEqual(
            result.message(),
            f"does not conform: admitted; mismatch at {site} ({CAUSE})",
        )
        self.assertEqual(json.loads(result.to_json())["causes"], {site: CAUSE})


if __name__ == "__main__":
    unittest.main()
