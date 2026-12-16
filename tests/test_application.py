"""Checker tests for application models: `.vard` files and their imports."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import application
from vard import model as m
from vard.parse import CompileError
from vard.schema import Schema

SHOP = Path(__file__).parent.parent / "examples/shop"

MODEL = """\
describe Shop

codes:
    denied     blocked, label "Not permitted"
    missing    blocked
    negative   blocked
    interns    blocked

type Money: decimal(15, 2)

enum Status:
    open,   label "Open"
    closed, label "Closed"

entity Order:
    > Orders that customers place.
    id: int identity
        > The database generates it, "by a sequence"; `create` receives it.
    status: Status = "open"
    total: Money where value >= 0  else negative
    group terms:
        fee: Money?, label "Fee"
        note: text?
    updated_at: timestamp

state orders: set[Order]
    invariant:
        all o in orders:
            when o.status == "closed":
                o.terms == Order.terms()

let open_orders(s: Status), label "Open orders" = {o in orders where o.status == s}
    > Read from the cache, # not from the table, and replace it with
    >
    > the table's rows when the cache is cold.
"""

ACTIONS = """\
describe ShopActions as Shop from "model.vard"

contract shop
    actors: staff, intern is staff
    default deny: denied

describe Server:
    > The server. It runs each event in one transaction.
    host now: timestamp
        > The current time, "from the clock".
    host has_lines(o: Order): bool
    action log(o: Order)

input OrderPatch: partial Order[status, total]

event update_order(id: int, patch: OrderPatch) by staff:
    > Lock the order's row for the transaction.
    let:
        order = before.orders[id]
    requires:
        exists order  else missing
        nonempty patch  else missing
    ensures:
        after.orders[id] == order with (patch,
            updated_at: now)
    effects:
        log(order) when order.status == "open"

event create_order(total: Money) by staff:
    returns:
        new_id: int
    ensures:
        after.orders[new_id] == Order(id: new_id, updated_at: now, total: total)

event delete_order(id: int) by staff:
    requires:
        actor is not intern  else interns
        exists before.orders[id]  else missing
        not has_lines(before.orders[id])  else missing
    ensures:
        after.orders == {o in before.orders where o.id != id}
"""


# The events of ACTIONS for a file that imports it and holds the contract itself.
LISTED_ELSEWHERE = ACTIONS.replace(
    "contract shop\n    actors: staff, intern is staff\n    default deny: denied\n\n",
    "",
)


def diagnostics(
    files: dict[str, str], entry: str = "actions.vard"
) -> list[application.Diagnostic]:
    """Diagnostics for a model made of these files, checked from `entry`."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(model_file(text))
        try:
            model = application.load(str(Path(tmp, entry)))
        except CompileError as e:
            return [application.Diagnostic(e.file, e.line, e.message)]
        return application.check(model)


def problems(files: dict[str, str], entry: str = "actions.vard") -> list[str]:
    return [d.message for d in diagnostics(files, entry)]


def edited(model: str = MODEL, actions: str = ACTIONS, **more: str) -> dict[str, str]:
    return {"model.vard": model, "actions.vard": actions, **more}


class ApplicationTest(unittest.TestCase):
    def assertClean(self, files: dict[str, str], entry: str = "actions.vard"):
        self.assertEqual(problems(files, entry), [])

    def assertProblem(
        self, files: dict[str, str], fragment: str, entry: str = "actions.vard"
    ):
        found = problems(files, entry)
        self.assertTrue(
            any(fragment in p for p in found), f"{fragment!r} not in {found}"
        )

    def assertAt(self, files: dict[str, str], text: str, fragment: str):
        """A problem containing fragment is reported on the line of actions.vard
        that contains text."""
        lines = files["actions.vard"].splitlines()
        line = next(i for i, x in enumerate(lines, 1) if text in x)
        found = [(d.line, d.message) for d in diagnostics(files)]
        self.assertTrue(
            any(at == line and fragment in p for at, p in found),
            f"{fragment!r} not on line {line}: {found}",
        )

    def change(self, old: str, new: str, file: str = "actions.vard") -> dict[str, str]:
        files = edited()
        self.assertEqual(files[file].count(old), 1, old)
        files[file] = files[file].replace(old, new)
        return files


class Shop(ApplicationTest):
    def test_shop_files_check_clean(self):
        # Each entry loads the files of its import chain: actions.vard reads model.vard,
        # which reads app.vard; ui.vard reads actions.vard and admin_ui.vard, which reads
        # web_ui.vard of the plugin webui, which the shop's vard.toml names.
        counts = {
            "app.vard": 1,
            "model.vard": 2,
            "actions.vard": 3,
            "admin_ui.vard": 2,
            "ui.vard": 6,
        }
        self.assertEqual(sorted(counts), sorted(p.name for p in SHOP.glob("*.vard")))
        for entry, count in counts.items():
            model = application.load(str(SHOP / entry))
            self.assertEqual([str(d) for d in application.check(model)], [], entry)
            self.assertEqual(len(model.files), count, entry)
        ui = application.load(str(SHOP / "ui.vard")).files[str(SHOP / "ui.vard")]
        self.assertEqual(len(ui.elements), 11)


# Two files whose declared elements name each other, with the kind that they are of.
LINKED = {
    "kit.vard": "describe Kit\n\nelement screen:\n    title: text\n"
    "    next: screen?  reference\n",
    "a.vard": 'from "kit.vard" import screen\nfrom "b.vard" import Second\n\n'
    "describe A\n\ntype Size: int\n\nlet limit = 3\n\n"
    'screen First:\n    title: "First"\n    next: Second\n',
    "b.vard": 'from "kit.vard" import screen\nfrom "a.vard" import First\n\n'
    'describe B\n\nscreen Second:\n    title: "Second"\n    next: First\n',
}


class FileDescriptions(ApplicationTest):
    """A file starts with its description, and `as` refines a parent
    (docs/language-reference.md §10 and §7). These fixtures are written by hand: the
    fixture helper would add the description they are about."""

    def found(self, files: dict[str, str], entry: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            try:
                model = application.load(str(Path(tmp, entry)))
            except CompileError as e:
                return [f"{e.line}: {e.message}"]
            return [f"{d.line}: {d.message}" for d in application.check(model)]

    def assertFound(self, files: dict[str, str], entry: str, fragment: str):
        found = self.found(files, entry)
        self.assertTrue(any(fragment in p for p in found), found)

    def test_a_file_starts_with_its_description(self):
        self.assertFound(
            {"a.vard": "type Money: text\n"}, "a.vard", "1: a file starts with its"
        )
        self.assertEqual(self.found({"a.vard": "describe A\n"}, "a.vard"), [])

    def test_only_the_first_description_takes_a_parent(self):
        files = {
            "a.vard": "describe A\n",
            "z.vard": "describe Z\n",
            "b.vard": 'describe B as A from "a.vard"\n\ndescribe C as Z from "z.vard":\n    > More.\n',
        }
        self.assertFound(files, "b.vard", "3: C takes no parent")
        files["plain.vard"] = (
            'describe B as A from "a.vard"\n\ndescribe C:\n    > More.\n'
        )
        self.assertEqual(self.found(files, "plain.vard"), [])

    def test_a_file_of_imports_needs_no_description(self):
        files = {
            "a.vard": "describe A\n\nlet n = 1\n",
            "b.vard": 'from "a.vard" import n\n',
        }
        self.assertEqual(self.found(files, "b.vard"), ["1: n is imported and not used"])

    def test_imports_stand_above_or_below_the_header(self):
        for text in (
            'from "t.vard" import m\n\ndescribe A\n\nlet n = 1 + m\n',
            'describe A\n\nfrom "t.vard" import m\n\nlet n = 1 + m\n',
        ):
            with self.subTest(text=text):
                files = {"t.vard": "describe T\n\nlet m = 1\n", "a.vard": text}
                self.assertEqual(self.found(files, "a.vard"), [])

    def test_a_header_holds_prose_and_the_rest_of_the_file(self):
        text = (
            "describe A\n    > What this file is about.\n\n"
            "host now: timestamp\n\naction go()\n\nrule codes:\n    bad\n\n"
            "element page:\n    title: text  main\n\n"
            "requires:\n    all p: page:\n        exists p.title\n    else bad\n\n"
            "type Money: text\n\nlet later = now\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.vard")
            path.write_text(text)
            model = application.load(str(path))
            self.assertEqual(application.check(model), [])
        block = model.files[str(path)].describes[0]
        self.assertEqual([h.name for h in block.hosts], ["now"])
        self.assertEqual([a.name for a in block.actions], ["go"])
        self.assertEqual([e.name for e in block.elements], ["page"])
        self.assertEqual([c.name for c in block.codes], ["bad"])
        self.assertEqual(len(block.requires), 1)

    def test_a_description_may_hold_only_prose(self):
        for text in ("describe A:\n    > Prose.\n", "describe A\n    > Prose.\n"):
            with self.subTest(text=text):
                self.assertEqual(self.found({"a.vard": text}, "a.vard"), [])

    def test_a_block_opens_with_a_colon_and_something_under_it(self):
        self.assertFound(
            {"a.vard": "describe A:\n\nlet n = 1\n"},
            "a.vard",
            "opens an indented block",
        )

    def test_only_the_first_description_opens_without_a_colon(self):
        self.assertFound(
            {"a.vard": "describe A\n\ndescribe B\n"},
            "a.vard",
            "write `describe B:` with an indented block",
        )

    def test_a_second_description_reads_flat(self):
        text = (
            "describe A\n\ndescribe Server:\n    host now: timestamp\n\n"
            "let later = now\n"
        )
        self.assertEqual(self.found({"a.vard": text}, "a.vard"), [])

    def test_entries_need_a_header(self):
        self.assertFound(
            {"a.vard": "describe A:\n    > Prose.\n\nhost now: timestamp\n"},
            "a.vard",
            "4: `host` belongs to a description",
        )

    def test_rule_codes_outside_a_description(self):
        self.assertFound(
            {"a.vard": "describe A:\n    > Prose.\n\nrule codes:\n    bad\n"},
            "a.vard",
            "`rule codes:` belongs to a description",
        )

    def test_an_element_cannot_take_a_word_that_starts_a_line(self):
        self.assertFound(
            {"a.vard": "describe A\n\nelement host:\n    title: text  main\n"},
            "a.vard",
            "`host` starts a line of a description",
        )

    def test_as_opens_the_names_of_the_whole_chain(self):
        files = {
            "app.vard": "describe App\n    > Prose.\n\ncodes:\n    bad  blocked\n\nlet a = 1\n",
            "model.vard": 'describe Model as App from "app.vard"\n\nlet m = a + 1\n',
            "use.vard": (
                'describe Use as Model from "model.vard"\n\nlet u = a + m\n\n'
                "contract c\n    actors: staff\n    default deny: bad\n    events: e\n\n"
                "event e() by staff:\n    requires:\n        u > 0  else bad\n"
            ),
        }
        self.assertEqual(self.found(files, "use.vard"), [])

    def test_an_import_does_not_open_a_chain(self):
        files = {
            "app.vard": "describe App\n\nlet a = 1\n",
            "model.vard": 'describe Model as App from "app.vard"\n\nlet m = 1\n',
            "use.vard": 'from "model.vard" import m\n\ndescribe Use\n\nlet u = a + m\n',
        }
        self.assertFound(files, "use.vard", "a")
        self.assertNotEqual(self.found(files, "use.vard"), [])

    def test_a_parent_is_named_once(self):
        files = {
            "app.vard": "describe App\n",
            "use.vard": 'from "app.vard" import App\n\ndescribe Use as App from "app.vard"\n',
        }
        self.assertFound(files, "use.vard", "App is named twice")

    def test_another_description_of_the_parent_s_name_is_an_error(self):
        a, b = "describe Parent\n\nlet n = 1\n", "describe Parent\n\nlet m = 1\n"
        for text in (
            'from "b.vard" import Parent\n\ndescribe Use as Parent from "a.vard"\n',
            'describe Use as Parent from "a.vard"\n\ndescribe Parent:\n    > Here.\n',
        ):
            with self.subTest(text=text):
                files = {"a.vard": a, "b.vard": b, "use.vard": text}
                self.assertFound(files, "use.vard", "Parent is")

    def test_from_chooses_the_file_of_the_parent(self):
        files = {
            "a.vard": "describe Parent\n\nlet n = 1\n",
            "use.vard": 'describe Use as Parent from "a.vard"\n\nlet u = n\n',
        }
        self.assertEqual(self.found(files, "use.vard"), [])

    def test_a_parent_must_be_a_description_of_its_file(self):
        files = {
            "app.vard": "describe App\n",
            "use.vard": 'describe Use as Nope from "app.vard"\n',
        }
        self.assertFound(files, "use.vard", "app.vard declares no Nope")

    def test_a_missing_parent_file_is_reported(self):
        self.assertFound(
            {"use.vard": 'describe Use as App from "app.vard"\n'},
            "use.vard",
            "no file app.vard",
        )

    def test_a_chain_cannot_lead_back(self):
        files = {
            "a.vard": 'describe A as B from "b.vard"\n',
            "b.vard": 'describe B as A from "a.vard"\n',
        }
        self.assertFound(files, "a.vard", "import cycle")

    def test_two_files_import_each_others_declared_elements(self):
        for entry in ("a.vard", "b.vard"):
            with self.subTest(entry=entry):
                self.assertEqual(self.found(LINKED, entry), [])

    def test_three_files_import_declared_elements_in_a_cycle(self):
        files = {
            **LINKED,
            "b.vard": LINKED["b.vard"]
            .replace('"a.vard" import First', '"c.vard" import Third')
            .replace("next: First", "next: Third"),
            "c.vard": LINKED["b.vard"]
            .replace("describe B", "describe C")
            .replace("screen Second", "screen Third")
            .replace('"Second"', '"Third"'),
        }
        for entry in ("a.vard", "b.vard", "c.vard"):
            with self.subTest(entry=entry):
                self.assertEqual(self.found(files, entry), [])

    def test_a_cycle_brings_declared_elements_only(self):
        # The same problem from either file, at the import that brings the other name.
        for name, said in (
            ("limit", "limit"),
            ("Size", "Size"),
            ("A", "A"),
            ('rule "A-1"', 'rule "A-1"'),
        ):
            files = {
                **LINKED,
                "b.vard": LINKED["b.vard"].replace(
                    "import First", f"import First, {name}"
                ),
            }
            for entry in ("a.vard", "b.vard"):
                with self.subTest(name=name, entry=entry):
                    self.assertEqual(
                        self.found(files, entry),
                        [
                            (
                                "2: import cycle through a.vard: two files may import "
                                f"each other's declared elements only, and {said} is none"
                            )
                        ],
                    )

    def test_a_cycle_through_a_parent_is_an_error(self):
        files = {
            **LINKED,
            "b.vard": LINKED["b.vard"].replace(
                "describe B", 'describe B as A from "a.vard"'
            ),
        }
        self.assertFound(
            files,
            "a.vard",
            "import cycle through a.vard: two files may import each other's declared "
            "elements only, and A is none",
        )

    def test_a_cycle_through_a_parent_whose_name_an_element_has_is_an_error(self):
        # The name of the parent is also the name of a declared element of its file.
        # The import still brings the description, so the cycle is reported.
        files = {
            "kit.vard": LINKED["kit.vard"],
            "a.vard": 'from "kit.vard" import screen\n\ndescribe A as B from "b.vard"\n\n'
            'screen A:\n    title: "A"\n',
            "b.vard": 'from "kit.vard" import screen\n\ndescribe B as A from "a.vard"\n\n'
            'screen B:\n    title: "B"\n',
        }
        for entry in ("a.vard", "b.vard"):
            with self.subTest(entry=entry):
                self.assertEqual(
                    self.found(files, entry),
                    [
                        (
                            "3: import cycle through b.vard: two files may import each "
                            "other's declared elements only, and B is none"
                        )
                    ],
                )

    def test_a_cycle_brings_no_name_that_is_also_another_declaration(self):
        # `Second` is a declared element of b.vard and also a type of it.
        files = {
            **LINKED,
            "b.vard": LINKED["b.vard"].replace(
                "describe B\n", "describe B\n\ntype Second: int\n"
            ),
        }
        self.assertFound(
            files,
            "a.vard",
            "import cycle through b.vard: two files may import each other's declared "
            "elements only, and Second is none",
        )

    def test_a_file_cannot_import_from_itself(self):
        files = {
            "kit.vard": LINKED["kit.vard"],
            "a.vard": LINKED["a.vard"]
            .replace('"b.vard" import Second', '"a.vard" import First')
            .replace("next: Second", "next: First"),
        }
        self.assertEqual(
            self.found(files, "a.vard"), ["2: import cycle through a.vard"]
        )

    def test_two_files_give_one_code_the_same_text(self):
        files = {
            "a.vard": 'describe A\n\ncodes:\n    denied  blocked, label "Not permitted"\n',
            "b.vard": 'from "a.vard" import A\n\ndescribe B\n\ncodes:\n'
            '    denied  blocked, label "Not permitted"\n',
        }
        self.assertEqual(self.found(files, "b.vard"), [])
        files["b.vard"] = files["b.vard"].replace("Not permitted", "Refused")
        self.assertEqual(
            self.found(files, "b.vard"),
            ["6: label denied already has a text, on line 4 of a.vard"],
        )

    def test_a_file_cannot_redeclare_a_name_of_its_chain(self):
        files = {
            "app.vard": "describe App\n\nlet a = 1\n",
            "use.vard": 'describe Use as App from "app.vard"\n\nlet a = 2\n',
        }
        self.assertFound(files, "use.vard", "a is supplied by both this file and App")

    def test_an_import_cannot_clash_with_a_name_of_the_chain(self):
        files = {
            "app.vard": "describe App\n\nlet a = 1\n",
            "other.vard": "describe Other\n\nlet a = 2\n",
            "use.vard": 'from "other.vard" import a\n\ndescribe Use as App from "app.vard"\n',
        }
        self.assertFound(files, "use.vard", "a is supplied by both")

    def test_a_specialization_keeps_its_name_under_as(self):
        files = {
            "web.vard": "describe Web\n\nelement page:\n    title: text  main\n",
            "admin.vard": (
                'describe Admin as Web from "web.vard"\n\n'
                "element page as Web.page:\n    hint: text?\n\n"
                'page Home "Home":\n    hint: "x"\n'
            ),
        }
        self.assertEqual(self.found(files, "admin.vard"), [])

    def test_as_on_a_second_description_opens_only_its_words(self):
        files = {
            "t.vard": (
                "describe T\n\ndescribe Server:\n    host now: timestamp\n\nlet a = 1\n"
            ),
            "use.vard": 'describe Use as Server from "t.vard"\n\nlet u = now\n',
        }
        self.assertEqual(self.found(files, "use.vard"), [])
        files["use.vard"] = 'describe Use as Server from "t.vard"\n\nlet u = a\n'
        self.assertNotEqual(self.found(files, "use.vard"), [])


CODES_PARENT = "describe Codes\n\ncodes:\n    low  blocked\n"


class Specification(ApplicationTest):
    """An import adds names and nothing else; a chain and its names make up a file's
    specification (docs/language-reference.md §10)."""

    OTHER = (
        "describe Other\n\ncodes:\n    far  blocked\n\n"
        "type Money: int\n\n"
        "entity Near:\n    id: int identity\n\n"
        "entity Far:\n    id: int identity\n\n"
        "state nears: set[Near]\n    invariant:\n        count(fars) >= 0\n\n"
        "state fars: set[Far]\n\n"
        "entity Lone:\n    id: int identity\n\n"
        "state lones: set[Lone]\n"
    )
    USE = (
        "{imports}\n\ndescribe Use\n\ncontract c\n    actors: staff\n    default deny: no\n"
        "    events: e\n\ncodes:\n    no  blocked\n\n"
        "event e(m: Money) by staff:\n    requires:\n        m > 0  else no\n"
    )

    def schema(self, imports: str):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "other.vard").write_text(self.OTHER)
            path = Path(tmp, "use.vard")
            path.write_text(self.USE.format(imports=imports))
            return Schema(application.load(str(path)))

    def test_an_import_brings_no_states_or_codes(self):
        schema = self.schema('from "other.vard" import Money')
        self.assertEqual(list(schema.states), [])
        self.assertEqual([c.name for c in schema.codes], ["no"])

    USE_NEARS = (
        'from "other.vard" import nears\n\ndescribe Use\n\ncontract c\n'
        "    actors: staff\n    default deny: no\n    events: e\n\n"
        "codes:\n    no  blocked\n\n"
        "event e(i: int) by staff:\n    requires:\n        exists before.nears[i]  else no\n"
    )

    def test_a_named_state_brings_what_its_rules_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "other.vard").write_text(self.OTHER)
            path = Path(tmp, "use.vard")
            path.write_text(self.USE_NEARS)
            schema = Schema(application.load(str(path)))
        self.assertEqual(set(schema.states), {"nears", "fars"})
        self.assertIsNone(schema.c.lookup("fars", schema.entry))

    def test_a_chain_brings_its_states_and_codes_parent_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "other.vard").write_text(self.OTHER)
            path = Path(tmp, "use.vard")
            path.write_text(
                'describe Use as Other from "other.vard"\n\ncodes:\n    no  blocked\n'
            )
            schema = Schema(application.load(str(path)))
        self.assertEqual(set(schema.states), {"nears", "fars", "lones"})
        self.assertEqual([c.name for c in schema.codes], ["far", "no"])

    def test_an_imported_file_may_hold_another_contract(self):
        files = {
            "a.vard": (
                "describe A\n\ncontract a\n    actors: admin\n    default deny: nope\n"
                "    events: go\n\ncodes:\n    nope  blocked\n\ntype Money: int\n\n"
                "event go() by admin:\n    requires:\n        actor is admin  else nope\n"
            ),
            "b.vard": (
                'from "a.vard" import Money\n\ndescribe B\n\ncontract b\n    actors: staff\n'
                "    default deny: no\n    events: e\n\ncodes:\n    no  blocked\n\n"
                "event e(m: Money) by staff:\n    requires:\n"
                "        actor is staff  else no\n"
            ),
        }
        self.assertClean(files, "b.vard")

    ITEMS = (
        'describe Items as Codes from "codes.vard"\n\n'
        "entity Limit:\n    id: int identity\n\n"
        "state limits: set[Limit]\n\n"
        "entity Item:\n    id: int identity\n"
        "    group sizes:\n        high: int where count(limits) >= 0 else low\n\n"
        "input Sized: Item[high]\n\ninput Resized: Sized\n"
    )
    USE_ITEMS = (
        'from "items.vard" import {name}\n\ndescribe Use as Codes from "codes.vard"\n\ncontract c\n'
        "    actors: staff\n    default deny: no\n    events: e\n\n"
        "codes:\n    no  blocked\n\n"
        "event e(p: {type}) by staff:\n    requires:\n        actor is staff  else no\n"
    )

    def test_a_named_input_brings_what_its_source_reads(self):
        # Each route to the refinement of `high`, which reads the state limits.
        for name, type in (
            ("Sized", "Sized"),
            ("Resized", "Resized"),
            ("Item", "Item.sizes"),
        ):
            with self.subTest(type=type), tempfile.TemporaryDirectory() as tmp:
                # The code of the refinement stands in the chain of the event's file.
                Path(tmp, "codes.vard").write_text(CODES_PARENT)
                Path(tmp, "items.vard").write_text(self.ITEMS)
                path = Path(tmp, "use.vard")
                path.write_text(self.USE_ITEMS.format(name=name, type=type))
                schema = Schema(application.load(str(path)))
                self.assertEqual(set(schema.states), {"limits"})

    def test_a_contract_brings_an_event_it_imports(self):
        files = {
            "a.vard": (
                "describe A\n\ncodes:\n    nope  blocked\n\n"
                "entity Item:\n    id: int identity\n\nstate items: set[Item]\n\n"
                "event go(i: int) by staff:\n    requires:\n"
                "        exists before.items[i]  else nope\n"
            ),
            "b.vard": (
                'from "a.vard" import go\n\ndescribe B\n\ncontract b\n    actors: staff\n'
                "    default deny: no\n    events: go\n\ncodes:\n    no  blocked\n"
            ),
        }
        self.assertClean(files, "b.vard")
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            schema = Schema(application.load(str(Path(tmp, "b.vard"))))
            self.assertEqual(schema.event("go")[0].name, "go")
            self.assertEqual(set(schema.states), {"items"})
            self.assertEqual({c.name for c in schema.codes}, {"nope", "no"})

    def test_a_qualified_read_uses_the_file_s_description(self):
        files = {
            "t.vard": "describe T\n\ntype Money: int\n\nlet n = 1\n",
            "u.vard": 'from "t.vard" import T\n\ndescribe U\n\nlet m = T.n + 1\n',
        }
        self.assertClean(files, "u.vard")
        files["u.vard"] = 'from "t.vard" import T\n\ndescribe U\n\nlet m = T.gone\n'
        self.assertProblem(files, "T declares no gone", "u.vard")


class Contracts(ApplicationTest):
    """A contract states its default deny and its events (docs/language-reference.md §10)."""

    HEADER = (
        "contract shop\n    actors: staff, intern is staff\n    default deny: denied\n"
    )
    EVENTS = "    events: update_order, create_order, delete_order\n\n"

    def contract(self, text: str) -> dict[str, str]:
        files = edited(actions=LISTED_ELSEWHERE)
        files["actions.vard"] = files["actions.vard"].replace(
            'as Shop from "model.vard"\n\n', f'as Shop from "model.vard"\n\n{text}', 1
        )
        return files

    def test_an_event_must_be_in_the_contract(self):
        self.assertAt(
            self.contract(self.HEADER + "    events: update_order, create_order\n\n"),
            "event delete_order",
            "event delete_order is in no contract",
        )

    def test_an_event_needs_a_contract(self):
        self.assertAt(
            edited(actions=LISTED_ELSEWHERE),
            "event delete_order",
            "event delete_order is in no contract",
        )

    def test_a_contract_lists_events(self):
        # Written directly: the fixture helper would fill in the missing line.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "shop.vard")
            path.write_text(
                "describe Shop\n" + self.HEADER + "\ncodes:\n    denied  blocked\n"
            )
            found = application.check(application.load(str(path)))
        self.assertEqual([d.message for d in found], ["contract shop lists no events"])

    def test_a_contract_has_a_default_deny(self):
        self.assertProblem(
            self.contract(
                "contract shop\n    actors: staff, intern is staff\n" + self.EVENTS
            ),
            "contract shop has no default deny",
        )

    def test_a_listed_name_is_an_event(self):
        for name in ("orders", "nothing"):
            with self.subTest(name=name):
                listed = self.EVENTS.replace("delete_order", f"delete_order, {name}")
                self.assertProblem(
                    self.contract(self.HEADER + listed), f"{name} is not an event"
                )

    def test_an_event_is_listed_once(self):
        listed = self.EVENTS.replace("delete_order", "delete_order, create_order")
        self.assertProblem(
            self.contract(self.HEADER + listed),
            "contract shop lists create_order twice",
        )

    def test_a_contract_reads_events_from_its_imports(self):
        files = edited(actions=LISTED_ELSEWHERE)
        files["all.vard"] = (
            'describe All as ShopActions from "actions.vard"\n\n'
            + self.HEADER
            + self.EVENTS
        )
        self.assertClean(files, "all.vard")

    def test_one_check_loads_one_contract(self):
        files = edited()
        files["all.vard"] = (
            'describe All as ShopActions from "actions.vard"\n\n'
            "contract other\n    actors: staff\n    default deny: denied\n"
            "    events: delete_order\n"
        )
        self.assertProblem(files, "a second contract on this file's chain", "all.vard")

    def test_an_import_brings_no_contract(self):
        files = edited()
        files["all.vard"] = (
            'describe All\nfrom "actions.vard" import delete_order\n\n'
            "contract other\n    actors: staff\n    default deny: denied\n"
            "    events: delete_order\n"
        )
        self.assertProblem(
            files, "delete_order is already in contract shop", "all.vard"
        )

    def test_each_line_of_a_contract_appears_once(self):
        for line in (
            "    events: update_order\n",
            "    actors: intern\n",
            "    default deny: denied\n",
        ):
            with self.subTest(line=line):
                self.assertProblem(
                    self.contract(self.HEADER + line + self.EVENTS), "has two `"
                )

    def test_a_file_without_events_needs_no_contract(self):
        files = {"model.vard": MODEL}
        self.assertClean(files, "model.vard")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "model.vard")
            path.write_text(model_file(MODEL))
            schema = Schema(application.load(str(path)))
            self.assertIn("orders", schema.states)

    def test_model_is_a_free_name(self):
        files = edited()
        files["actions.vard"] += "\nlet model = 1\n"
        self.assertClean(files)


class Names(ApplicationTest):
    def test_base_model_is_clean(self):
        self.assertClean(edited())

    def test_codes(self):
        self.assertProblem(
            self.change(
                "else missing\n        nonempty", "else mising\n        nonempty"
            ),
            "undeclared code mising",
        )
        self.assertProblem(
            self.change("default deny: denied", "default deny: deny"),
            "undeclared code deny",
        )
        self.assertProblem(
            self.change("else negative", "else negativ", "model.vard"),
            "undeclared code negativ",
        )

    def test_fields(self):
        self.assertProblem(
            self.change("log(order) when order.status", "log(order) when order.state"),
            "Order has no field state",
        )
        self.assertProblem(
            self.change("updated_at: now)", "updated: now)"),
            "Order has no field updated",
        )
        self.assertProblem(
            self.change("Order[status, total]", "Order[status, totl]"),
            "Order has no field totl",
        )
        self.assertProblem(
            self.change(
                "o.terms == Order.terms()",
                "o.terms == Order.terms(fe: 1)",
                "model.vard",
            ),
            "Order.terms has no field fe",
        )

    def test_enum_values(self):
        self.assertProblem(
            self.change(
                'status: Status = "open"', 'status: Status = "opened"', "model.vard"
            ),
            '"opened" is not a value of Status',
        )
        self.assertProblem(
            self.change(
                'when o.status == "closed"', 'when o.status == "close"', "model.vard"
            ),
            '"close" is not a value of Status',
        )
        self.assertProblem(
            self.change('order.status == "open"', 'order.status == "opn"'),
            '"opn" is not a value of Status',
        )
        self.assertProblem(
            self.change('order.status == "open"', 'order.status in {"opn"}'),
            '"opn" is not a value of Status',
        )

    def test_enum_values_are_bare_names_or_quoted_text(self):
        self.assertProblem(
            self.change('open,   label "Open"', '"open", label "Open"', "model.vard"),
            "an enum value that is a name is written bare: open",
        )
        # A value that is not a name is quoted, and compares as text.
        files = self.change(
            'closed, label "Closed"',
            'closed, label "Closed"\n    "on.hold"',
            "model.vard",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            'log(order) when order.status == "open"',
            'log(order) when order.status == "on.hold"',
        )
        self.assertClean(files)

    def test_a_bare_enum_value_in_an_expression_is_reported_with_a_hint(self):
        self.assertProblem(
            self.change('o.status == "closed"', "o.status == closed", "model.vard"),
            '`closed` is not in scope; it is a value of Status: write "closed"',
            "model.vard",
        )

    def test_alias_cycle(self):
        files = self.change(
            "type Money: decimal(15, 2)",
            "type Money: Cash\ntype Cash: Money",
            "model.vard",
        )
        self.assertProblem(files, "type Money refers to itself through Cash")
        self.assertProblem(files, "type Cash refers to itself through Money")

    def test_types_and_actors(self):
        self.assertProblem(
            self.change("updated_at: timestamp", "updated_at: timestmp", "model.vard"),
            "undeclared type timestmp",
        )
        self.assertProblem(
            self.change(
                "event delete_order(id: int) by staff",
                "event delete_order(id: int) by staf",
            ),
            "actor staf of delete_order is not declared in its contract",
        )
        self.assertProblem(
            self.change("actor is not intern", "actor is not intrn"),
            "undeclared actor or kind intrn",
        )
        self.assertProblem(
            self.change("intern is staff", "intern is staf"),
            "kind of undeclared actor staf",
        )

    def test_an_actor_is_not_a_kind_of_itself(self):
        # The lowering of an event follows an actor's kinds, and would follow a cycle
        # forever.
        for old, new, message in (
            ("intern is staff", "intern is intern", "actor intern is a kind of itself"),
            (
                "staff, intern is staff",
                "staff is intern, intern is staff",
                "actor staff is a kind of itself through intern",
            ),
        ):
            with self.subTest(new):
                files = self.change(old, new)
                lines = files["actions.vard"].splitlines()
                line = next(i for i, text in enumerate(lines, 1) if new in text)
                found = [(d.line, d.message) for d in diagnostics(files)]
                self.assertEqual(found, [(line, message)])

    def test_calls_and_effects(self):
        self.assertProblem(
            self.change("not has_lines(before.orders[id])", "not has_lines()"),
            "has_lines takes 1 argument, not 0",
        )
        self.assertProblem(
            self.change("log(order) when", "logs(order) when"),
            "logs is not a described action",
        )
        self.assertProblem(
            self.change("log(order) when", "log() when"), "log takes 1 argument, not 0"
        )
        self.assertProblem(
            self.change("nonempty patch  else", "log(order)  else"),
            "log is an action; list it in effects:",
        )
        self.assertProblem(
            self.change("not has_lines(", "not had_lines("),
            "undeclared function had_lines",
        )

    def test_named_arguments(self):
        self.assertClean(
            self.change(
                "not has_lines(before.orders[id])",
                "not has_lines(o: before.orders[id])",
            )
        )
        self.assertClean(self.change("log(order) when", "log(o: order) when"))
        self.assertProblem(
            self.change(
                "not has_lines(before.orders[id])",
                "not has_lines(p: before.orders[id])",
            ),
            "has_lines has no parameter p",
        )
        self.assertProblem(
            self.change(
                "not has_lines(before.orders[id])",
                "not has_lines(before.orders[id], o: before.orders[id])",
            ),
            "has_lines receives o twice",
        )
        self.assertProblem(
            self.change("log(order) when", "log(p: order) when"),
            "log needs every parameter; missing o",
        )
        self.assertProblem(
            self.change(
                'log(order) when order.status == "open"',
                "log(order) when count(s: before.orders) > 0",
            ),
            "count has no parameter s",
        )

    def test_scope_and_sections(self):
        self.assertProblem(
            self.change("nonempty patch", "nonempty pach"), "`pach` is not in scope"
        )
        self.assertProblem(
            self.change("after.orders == {o", "after.order == {o"),
            "after.order: order is not a state",
        )
        self.assertProblem(
            self.change(
                "        order = before.orders[id]", "        patch = before.orders[id]"
            ),
            "binding patch shadows",
        )
        self.assertProblem(
            self.change(
                "            updated_at: now)",
                "            updated_at: now)  else missing",
            ),
            "a postcondition names no code",
        )

    def test_input_cycle(self):
        files = self.change(
            "input OrderPatch: partial Order[status, total]",
            "input OrderPatch: partial Other\ninput Other: OrderPatch",
        )
        self.assertProblem(files, "input OrderPatch projects itself through")

    def test_duplicates_and_groups(self):
        self.assertProblem(
            self.change(
                "    group terms:",
                "    group note:",
                "model.vard",
            ),
            "group note has the name of a field of Order",
        )
        self.assertProblem(
            self.change(
                "    updated_at: timestamp", "    total: timestamp", "model.vard"
            ),
            "Order declares field total twice",
        )
        self.assertProblem(
            self.change(
                "    interns    blocked", "    missing    blocked", "model.vard"
            ),
            "duplicate code missing",
        )
        self.assertProblem(
            self.change("let open_orders", "let orders", "model.vard"),
            "orders is declared twice",
        )

    def test_group_paths(self):
        files = self.change(
            'log(order) when order.status == "open"',
            "log(order) when exists order.terms.note and exists order.note",
        )
        self.assertClean(files)
        self.assertProblem(
            self.change(
                'log(order) when order.status == "open"',
                "log(order) when exists order.terms.total",
            ),
            "Order.terms has no field total",
        )


class Types(ApplicationTest):
    def test_conditions(self):
        self.assertProblem(
            self.change("exists order  else missing", "order.total  else missing"),
            "a condition must be bool, not number",
        )
        self.assertProblem(
            self.change("where value >= 0", "where value", "model.vard"),
            "a condition must be bool, not number",
        )

    def test_arithmetic(self):
        self.assertProblem(
            self.change("updated_at: now)", "updated_at: now + 1)"),
            "`+` needs numbers, not timestamp",
        )
        self.assertProblem(
            self.change("updated_at: now)", "updated_at: -now)"),
            "`-` needs numbers, not timestamp",
        )
        self.assertClean(
            self.change("where value >= 0", "where -value <= 0", "model.vard")
        )
        self.assertProblem(
            self.change(
                "= {o in orders where o.status == s}",
                "= sum(o.status for o in orders)",
                "model.vard",
            ),
            "sum needs numbers, not Status",
        )

    def test_comparisons(self):
        self.assertProblem(
            self.change("o.id != id", "o.id != o.status"),
            "cannot compare number with Status",
        )
        self.assertProblem(
            self.change(
                'when o.status == "closed"', 'when o.status > "closed"', "model.vard"
            ),
            "`>` compares numbers, dates, or timestamps, not Status",
        )
        self.assertProblem(
            self.change(
                'when o.status == "closed"', "when o.status in orders", "model.vard"
            ),
            "`in` needs an item of set[Order], not Status",
        )

    def test_choices(self):
        self.assertProblem(
            self.change("updated_at: now)", "updated_at: now ?? now)"),
            "the left side of `??` is never missing",
        )
        self.assertClean(
            self.change(
                'log(order) when order.status == "open"',
                'log(order) when (before.orders[0].status ?? "open") == "open"',
            )
        )
        self.assertProblem(
            self.change(
                "updated_at: now)", "updated_at: if exists order then now else 1)"
            ),
            "the branches of `if` differ: timestamp and number",
        )

    def test_field_values(self):
        self.assertProblem(
            self.change("updated_at: now)", "updated_at: 1)"),
            "Order.updated_at is timestamp, not number",
        )
        self.assertProblem(
            self.change("updated_at: now)", "updated_at: absent)"),
            "Order.updated_at cannot be absent",
        )
        # A patch may omit the total of an order, and does not set it to absent.
        self.assertProblem(
            self.change("order with (patch,", "order with (OrderPatch(total: absent),"),
            "OrderPatch.total cannot be absent: it is not optional and has no default",
        )
        self.assertProblem(
            self.change(
                "order with (patch,", "order with (OrderPatch(total: order.fee),"
            ),
            "OrderPatch.total is not optional and has no default, but `order.fee` "
            "may be missing",
        )
        # A status has a default, which `absent` gives.
        self.assertClean(
            self.change("order with (patch,", "order with (OrderPatch(status: absent),")
        )
        self.assertProblem(
            self.change('status: Status = "open"', "status: Status = 1", "model.vard"),
            "Order.status is Status, not number",
        )
        self.assertClean(
            self.change(
                "o.terms == Order.terms()",
                "o.terms == Order.terms(fee: absent)",
                "model.vard",
            )
        )

    def test_patches(self):
        self.assertProblem(
            self.change("order with (patch", "order with (order"),
            "a patch of Order must be an input, not Order",
        )
        self.assertProblem(
            self.change("order with (patch", "order.terms with (patch"),
            "Order.terms has no field status",
        )
        files = self.change("id: int, patch: OrderPatch", "id: int, patch: OtherPatch")
        files["actions.vard"] += (
            "struct Other:\n    id: int\n\ninput OtherPatch: partial Other\n"
        )
        self.assertProblem(files, "input OtherPatch projects Other, not Order")
        self.assertProblem(
            self.change("nonempty patch", "nonempty id"),
            "nonempty needs a patch, not number",
        )

    def test_calls(self):
        self.assertProblem(
            self.change("not has_lines(before.orders[id])", "not has_lines(id)"),
            "parameter o of has_lines is Order, not number",
        )
        self.assertProblem(
            self.change("log(order) when", "log(id) when"),
            "parameter o of log is Order, not number",
        )
        self.assertProblem(
            self.change("log(order) when", "log(o: id) when"),
            "parameter o of log is Order, not number",
        )
        self.assertProblem(
            self.change(
                'log(order) when order.status == "open"',
                "log(order) when count(order) > 0",
            ),
            "count needs a collection, not Order",
        )
        self.assertProblem(
            self.change(
                'log(order) when order.status == "open"',
                'log(order) when count(open_orders("opn")) > 0',
            ),
            '"opn" is not a value of Status',
        )

    def test_definition_results(self):
        # The result type of a definition in another file is its body's type.
        self.assertProblem(
            self.change(
                'log(order) when order.status == "open"',
                'log(order) when open_orders("open") > 0',
            ),
            "cannot compare set[Order] with number",
        )
        # A problem in a definition's body is reported once, in its own file.
        files = self.change("o.status == s}", "o.status == 1}", "model.vard")
        files["actions.vard"] = files["actions.vard"].replace(
            'when order.status == "open"', 'when count(open_orders("open")) > 0'
        )
        found = diagnostics(files)
        self.assertEqual(
            [(Path(d.file).name, d.message) for d in found],
            [("model.vard", "cannot compare Status with number")],
        )

    def test_collections(self):
        self.assertProblem(
            self.change(
                "after.orders == {o in before.orders where o.id != id}",
                "after.orders == before.orders + {id}",
            ),
            "`+` joins collections of one sort, not set[Order] and set[number]",
        )
        self.assertProblem(
            self.change(
                "log(order) when", "log(order) when count({order, id}) > 0 and"
            ),
            "the items of a set differ: Order and number",
        )
        # A list without an item takes the sort of the list that it is joined with.
        self.assertProblem(
            self.change(
                "log(order) when",
                'log(order) when count([1] + ([] + ["bad"])) > 0 and',
            ),
            "`+` joins collections of one sort, not list[number] and list[text]",
        )
        # So does a choice between a list without an item and a list.
        self.assertProblem(
            self.change(
                "log(order) when",
                'log(order) when count([1] + (if id > 0 then [] else ["bad"])) > 0 and',
            ),
            "`+` joins collections of one sort, not list[number] and list[text]",
        )
        # A text among the items of a set of enum values names a value of the enum.
        self.assertProblem(
            self.change(
                "log(order) when",
                'log(order) when count({order.status, "opn"}) > 0 and',
            ),
            '"opn" is not a value of Status',
        )

    def test_continuation_lines(self):
        # A problem on a continuation line is reported at that line.
        files = self.change(
            "            updated_at: now)", "            updated_at: 1)"
        )
        line = ACTIONS.splitlines().index("            updated_at: now)") + 1
        found = [d for d in diagnostics(files) if "updated_at" in d.message]
        self.assertEqual([d.line for d in found], [line])


class EventStates(ApplicationTest):
    """Inside an event a state is written before.s or after.s, and outside events a
    state is named alone (§4.8)."""

    EVENT = """
event probe(id: int where exists before.orders[value] else missing) by staff:
    returns:
        listed: int = count(before.orders)
    let:
        found = before.orders[id]
    requires:
        exists before.orders[id]  else missing
    ensures:
        after.orders == before.orders
    effects:
        log(before.orders[id])
"""

    def found(self, old: str, new: str) -> tuple[int, list[str]]:
        """The line of actions.vard where old became new, and the problems on it."""
        files = edited()
        self.assertEqual(self.EVENT.count(old), 1, old)
        files["actions.vard"] += self.EVENT.replace(old, new)
        lines = files["actions.vard"].splitlines()
        line = next(i for i, x in enumerate(lines, 1) if new in x)
        return line, [d.message for d in diagnostics(files) if d.line == line]

    def test_an_event_writes_before_or_after(self):
        # The model's invariant and its top-level let name orders alone.
        files = edited()
        files["actions.vard"] += self.EVENT
        self.assertClean(files)

    def test_a_state_named_alone_inside_an_event_is_an_error(self):
        message = "`orders` is a state: inside an event, write before.orders"
        for old, new, expected in (
            ("exists before.orders[value]", "exists orders[value]", message),
            *(
                (
                    old,
                    old.replace("before.orders", "orders"),
                    f"{message} or after.orders",
                )
                for old in (
                    "count(before.orders)",
                    "found = before.orders[id]",
                    "exists before.orders[id]  else",
                    "== before.orders",
                    "log(before.orders[id])",
                )
            ),
        ):
            with self.subTest(new):
                self.assertIn(expected, self.found(old, new)[1])

    DATA = "describe Data\n\nentity Item:\n    id: int identity\n\nstate items: set[Item]\n"
    QUALIFIED = (
        "codes:\n    denied  blocked\n\n"
        "contract c\n    actors: staff\n    default deny: denied\n\n"
        "let none = count(Data.items) == 0\n\n"
        "event go() by staff:\n    requires:\n        READ  else denied\n"
        "    ensures:\n        after.Data.items == before.Data.items\n"
    )
    # Data.items reads the state of an imported description, of the description that
    # the file refines, and of the file's own description.
    IMPORTED = 'from "data.vard" import Data\n\ndescribe Actions\n\n'
    HEADERS = (
        ("imported", IMPORTED),
        ("refined", 'describe Actions as Data from "data.vard"\n\n'),
        ("own", DATA + "\n"),
    )

    def qualified(self, actions: str, read: str) -> list[tuple[int, str]]:
        """The problems of actions.vard with READ replaced, beside data.vard."""
        files = {"data.vard": self.DATA, "actions.vard": actions.replace("READ", read)}
        return [(d.line, d.message) for d in diagnostics(files)]

    def test_an_event_writes_a_qualified_state_with_before_or_after(self):
        message = (
            "`Data.items` is a state: inside an event, write "
            "before.Data.items or after.Data.items"
        )
        for name, header in self.HEADERS:
            actions = header + self.QUALIFIED
            with self.subTest(name):
                # A top-level let names the state Data.items alone.
                read = "count(before.Data.items) == 0"
                self.assertEqual(self.qualified(actions, read), [])
                self.assertEqual(self.qualified(actions, "none"), [])
                line = actions.splitlines().index("        READ  else denied") + 1
                self.assertEqual(
                    self.qualified(actions, "count(Data.items) == 0"),
                    [(line, message)],
                )

    def test_a_qualified_state_an_event_reads_is_in_force(self):
        # The event's lines are the only ones that read the state.
        actions = self.IMPORTED + self.QUALIFIED.replace(
            "let none = count(Data.items) == 0\n\n", ""
        ).replace("READ", "count(before.Data.items) == 0")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "data.vard").write_text(model_file(self.DATA))
            Path(tmp, "actions.vard").write_text(model_file(actions))
            schema = Schema(application.load(str(Path(tmp, "actions.vard"))))
        self.assertEqual(set(schema.states), {"items"})

    def test_a_refinement_reads_no_state_after_the_event(self):
        _, found = self.found(
            "exists before.orders[value]", "exists after.orders[value]"
        )
        self.assertEqual(
            found, ["a parameter's refinement reads no state after the event"]
        )


class Presence(ApplicationTest):
    """A value that may be missing is read only where its presence is established."""

    def invariant(self, condition: str) -> dict[str, str]:
        return self.change("o.terms == Order.terms()", condition, "model.vard")

    def test_condition_guards(self):
        self.assertProblem(self.invariant("o.fee > 0"), "`o.fee` may be missing")
        self.assertClean(self.invariant("exists o.fee and o.fee > 0"))
        self.assertClean(self.invariant("missing o.fee or o.fee > 0"))
        self.assertClean(self.invariant("o.fee? > 0"))
        self.assertClean(
            self.change(
                'when o.status == "closed":\n                o.terms == Order.terms()',
                "when exists o.fee:\n                o.fee > 0",
                "model.vard",
            )
        )
        self.assertProblem(
            self.invariant("o.fee > 0 or exists o.fee"), "`o.fee` may be missing"
        )

    def test_a_requirement_guards_the_rest_of_its_event(self):
        files = self.change("exists order  else missing", "id > 0  else missing")
        self.assertAt(files, "after.orders[id] == order", "`order` may be missing")
        self.assertAt(
            files,
            "log(order) when",
            "parameter o of log is not optional, but `order` may be missing",
        )
        self.assertAt(
            self.change("        exists before.orders[id]  else missing\n", ""),
            "not has_lines(before.orders[id])",
            "parameter o of has_lines is not optional, but `before.orders[id]` may be missing",
        )

    def test_a_when_scope_guards_its_requirements(self):
        self.assertClean(
            self.change(
                "nonempty patch  else missing",
                "nonempty patch  else missing\n"
                "        when exists patch.total:\n"
                "            patch.total > 0  else negative",
            )
        )
        self.assertProblem(
            self.change(
                "nonempty patch  else missing",
                "nonempty patch  else missing\n        patch.total > 0  else negative",
            ),
            "`patch.total` may be missing",
        )

    def test_postconditions_keep_the_records_they_look_up(self):
        # A line that reads a state after the event changes nothing (§6).
        self.assertClean(
            self.change(
                "            updated_at: now)\n",
                "            updated_at: now)\n"
                "        count(after.orders) == count(before.orders)\n",
            )
        )
        # An `if` is its two branches, and a branch with the state after the event
        # on both sides states nothing.
        for line in (
            "after.orders == (if id > 0 then after.orders else after.orders)",
            "(if id > 0 then after.orders else after.orders) == after.orders",
        ):
            with self.subTest(line):
                self.assertClean(
                    self.change(
                        "            updated_at: now)\n",
                        f"            updated_at: now)\n        {line}\n",
                    )
                )
        # A line that reads a record after the event reads one that the frame keeps.
        read = "after.orders[id].updated_at == now"
        self.assertClean(
            self.change(
                "            updated_at: now)\n",
                f"            updated_at: now)\n        {read}\n",
            )
        )
        # A line that states the whole state, or removes a record, may drop it.
        for line in (
            "before.orders == after.orders",
            "missing after.orders[id]",
            "after.orders == (if id > 0 then after.orders else before.orders)",
        ):
            with self.subTest(line):
                files = self.change(
                    "            updated_at: now)\n",
                    f"            updated_at: now)\n        {read}\n        {line}\n",
                )
                self.assertAt(files, read, "`after.orders[id]` may be missing")

    def test_a_defining_line_does_not_read_the_record_it_states(self):
        # `after.s[k] == X` adds the record or replaces it (§6), with the state on
        # either side, so the state before need not hold it.
        record = "Order(id: new_id, updated_at: now, total: total)"
        for line in (
            f"after.orders[new_id] == {record}",
            f"{record} == after.orders[new_id]",
        ):
            with self.subTest(line):
                self.assertClean(self.change(f"after.orders[new_id] == {record}", line))
        # Any other line reads the record. `?` goes at the end of a path or a field,
        # so a lookup is not offered it.
        for line, message in (
            (
                "after.orders[new_id].total == total",
                (
                    "`after.orders[new_id]` may be missing: guard it with `when exists`, "
                    "`exists ... and`, `missing ... or`, or `?`"
                ),
            ),
            (
                "after.orders[new_id] == after.orders[0]",
                (
                    "`after.orders[new_id]` may be missing: guard it with `when exists`, "
                    "`exists ... and`, or `missing ... or`"
                ),
            ),
        ):
            with self.subTest(line):
                files = self.change(
                    "after.orders[new_id] == Order(id: new_id, updated_at: now, total: total)",
                    line,
                )
                self.assertAt(files, line, message)

    def test_the_condition_of_an_if_and_of_an_effect(self):
        self.assertProblem(
            self.invariant('(if o.status == "open" then o.fee else 0) >= 0'),
            "`o.fee` may be missing",
        )
        self.assertClean(self.invariant("(if exists o.fee then o.fee else 0) >= 0"))
        files = edited()
        files["actions.vard"] += (
            "\nevent ping(id: int) by staff:\n    effects:\n"
            "        log(before.orders[id]) when exists before.orders[id]\n"
        )
        self.assertClean(files)
        files["actions.vard"] = files["actions.vard"].replace(
            " when exists before.orders[id]\n", "\n"
        )
        self.assertAt(
            files,
            "log(before.orders[id])",
            "parameter o of log is not optional, but `before.orders[id]` may be missing",
        )

    def test_a_name_a_filter_binds_is_not_guarded_by_the_scope_around_it(self):
        line = (
            'count({{{0} in before.orders where {0}.note == "a"}}) == 0  else missing'
        )
        event = (
            "event e(order: Order) by staff:\n    requires:\n"
            "        exists order.note  else missing\n        " + line + "\n"
        )
        for var in ("order", "other"):
            with self.subTest(var=var):
                self.assertProblem(
                    self.event(event.format(var)), f"`{var}.note` may be missing"
                )

    def test_a_filter_s_variable_keeps_guards_that_only_spell_its_name(self):
        host = "    host named(key: text): Order?\n    action log(o: Order)\n"
        for guarded, var in (
            ('named(key: "i")', "i"),  # in a quoted text
            ('named(key: "i")', "j"),
            ("find(id: 1)", "id"),  # the name of an argument
            ("find(id: 1)", "j"),
        ):
            files = self.event(
                "event e(k: int) by staff:\n    requires:\n"
                f"        exists {guarded}  else missing\n"
                f"        count({{{var} in before.orders where {guarded}.total > 0}}) == 0"
                "  else missing\n"
            )
            files = {
                name: text.replace("    action log(o: Order)\n", host)
                for name, text in files.items()
            }
            with self.subTest(guarded=guarded, var=var):
                self.assertClean(files)

    def test_a_refinement_reads_a_present_value(self):
        self.assertClean(
            self.change(
                'fee: Money?, label "Fee"',
                'fee: Money? where value >= 0  else negative, label "Fee"',
                "model.vard",
            )
        )

    def test_field_values_and_collection_items(self):
        self.assertAt(
            self.change("with (patch,", "with (patch, total: order.fee,"),
            "after.orders[id] == order",
            "Order.total is not optional and has no default, but `order.fee` may be missing",
        )
        self.assertClean(self.change("with (patch,", "with (patch, fee: order.fee,"))
        self.assertAt(
            self.change(
                "actor is not intern  else interns",
                "count({before.orders[id + 1]}) > 0  else interns",
            ),
            "count({before.orders[id + 1]})",
            "`before.orders[...]` may be missing",
        )

    def test_the_marker(self):
        self.assertProblem(
            self.invariant("o.total? >= 0"),
            "`?` marks `o.total`, which is never missing",
        )
        files = self.change(
            "order = before.orders[id]",
            "order = before.orders[id]\n        fee = order.fee?",
        )
        self.assertAt(files, "fee = order.fee?", "`?` only applies inside a condition")
        # A line may establish presence by its own marker.
        self.assertClean(
            self.change(
                "exists order  else missing", 'order.status? == "open"  else missing'
            )
        )
        # A marker inside a call or arithmetic is an error; `exists` guards the read.
        self.assertProblem(
            self.event(
                "event e() by staff:\n    requires:\n"
                "        count(xs?) > 0  else missing\n"
            ),
            "`?` marks only an operand of",
        )
        self.assertClean(
            self.event(
                "event e() by staff:\n    requires:\n"
                "        exists xs and count(xs) > 0  else missing\n"
                "        count(xs) > 1  else missing\n"
            )
        )
        self.assertProblem(
            self.event(
                "event e() by staff:\n    requires:\n"
                "        count(xs) > 1  else missing\n"
            ),
            "`xs` may be missing",
        )

    def event(self, text: str) -> dict[str, str]:
        """The base model with one more event, a host that may find no order, and a host
        value that may be missing."""
        files = self.change(
            "    action log(o: Order)\n",
            "    action log(o: Order)\n    host find(id: int): Order?\n"
            "    host xs: set[Order]?\n",
        )
        files["actions.vard"] += "\n" + text
        return files

    def test_guards_name_their_call_or_lookup_exactly(self):
        found = "event e(id: int) by staff:\n    requires:\n        exists {}  else missing\n    effects:\n        log({})\n"
        self.assertClean(self.event(found.format("find(id: 1)", "find(id: 1)")))
        self.assertProblem(
            self.event(found.format("find(id: 1)", "find(id: 2)")),
            "`find(id: 2)` may be missing",
        )
        self.assertClean(
            self.event(found.format("before.orders[1]", "before.orders[1]"))
        )

    def test_a_binding_that_reads_after_keeps_the_frame(self):
        files = self.change(
            "order = before.orders[id]",
            "order = before.orders[id]\n        remaining = after.orders",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            "            updated_at: now)\n",
            "            updated_at: now)\n        count(remaining) > 0\n",
        )
        self.assertClean(files)

    def test_values_built_from_a_missing_part(self):
        self.assertProblem(
            self.event(
                "event e(id: int, patch: OrderPatch?) by staff:\n    requires:\n"
                "        exists before.orders[id]  else missing\n    effects:\n"
                "        log(before.orders[id] with (patch))\n"
            ),
            "parameter o of log is not optional, but `patch` may be missing",
        )
        self.assertProblem(
            self.event(
                "event e(patch: OrderPatch?) by staff:\n    effects:\n"
                "        log(Order(patch, id: 1))\n"
            ),
            "parameter o of log is not optional, but `patch` may be missing",
        )
        # An `absent` branch behind a guard has no read to name: the report names the `if`.
        choice = "if exists patch then patch else absent"
        named = "`if ... then patch else absent` may be missing"
        for line in (
            f"    effects:\n        log(Order({choice}, id: 1))\n",
            (
                "    requires:\n        exists before.orders[1]  else missing\n"
                f"    effects:\n        log(before.orders[1] with ({choice}))\n"
            ),
            f"    requires:\n        Order({choice}) == Order(id: 1)  else missing\n",
        ):
            self.assertProblem(
                self.event("event e(patch: OrderPatch?) by staff:\n" + line), named
            )
        self.assertProblem(
            self.event(
                "event e() by staff:\n    requires:\n"
                "        count(before.orders + xs) > 0  else missing\n"
            ),
            "`xs` may be missing",
        )
        self.assertProblem(
            self.invariant("sum(x.fee for x in orders) >= 0"), "`x.fee` may be missing"
        )
        self.assertProblem(
            self.event(
                "event e() by staff:\n    requires:\n"
                "        sum(o.total for o in xs) > 0  else missing\n"
            ),
            "`xs` may be missing",
        )

    def test_an_item_cannot_be_absent(self):
        self.assertProblem(
            self.event(
                "event e(id: int) by staff:\n    requires:\n"
                "        count({absent}) > 0  else missing\n"
            ),
            "an item of a set cannot be absent",
        )

    def test_an_alias_cannot_be_optional(self):
        self.assertProblem(
            self.change(
                "type Money: decimal(15, 2)",
                "type Money: decimal(15, 2)\ntype MaybeMoney: Money?",
                "model.vard",
            ),
            "type MaybeMoney cannot be optional; write `?` where it is used",
        )

    def test_bindings_guard_in_any_order(self):
        files = self.change(
            "order = before.orders[id]",
            "alias = order\n        order = before.orders[id]",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            "exists order  else missing", "exists alias  else missing"
        )
        self.assertClean(files)


WAITING = """\
describe Waiting

codes:
    denied         blocked
    missing        blocked
    wrong(n: int)  blocked

contract waiting
    actors: staff
    default deny: denied
    events: move

entity Ref:
    id: int identity
    n: int
    on: bool

state refs: set[Ref]

enum Choice:
    first:
        n: int?
        size: int
    second:
        n: int?
        size: int

struct Pair:
    low: int?
    high: int?
    left: Ref
    right: Ref
    width: int
    depth: int
    tags: list[text] = []
RULES
describe Source:
    host pair_of(id: int): Pair
    host near: Ref
    host next: Ref
    host floor: int
    host roof: int

let near_n = near.n
let next_n = next.n
let there(v: int) = exists v
let ground = floor
let level = Source.floor
let base = ground

event move(x: int, y: int, z: int, pair: Pair, p: Choice, q: Choice, names: list[text]) by staff:
    let given = pair_of(x)
    let wide = pair.width
    let narrow = whole.width
    let whole = pair
    let shallow = pair.low
    let which = p
    let doubled = pair.width * 2
    let left_n = pair.left.n + 0
    let right_n = pair.right.n + 0
    let a = before.refs[x]
    let b = before.refs[y]
    let c = before.refs[z]
    requires:
LINES
"""


def waiting_problems(lines: list[str], rules: list[str] | None = None) -> list[str]:
    """The problems of the model WAITING with these requirements of the event, and
    these rules of the struct, each as `LINE TEXT: message`, where LINE TEXT is the
    line that the problem stands on."""
    text = WAITING.replace("LINES\n", "".join(f"        {x}\n" for x in lines))
    section = "    requires:\n" + "".join(f"        {x}\n" for x in rules or [])
    text = text.replace("RULES\n", section if rules else "")
    source = text.splitlines()
    return [
        f"{source[d.line - 1].strip()}: {d.message}"
        for d in diagnostics({"waiting.vard": text}, "waiting.vard")
    ]


def always(read: str) -> str:
    """The problem of `exists` on a read that is never missing."""
    return f"`exists {read}` always holds: `{read}` is never missing"


class WaitingRequirements(ApplicationTest):
    """The unconditional requirements of a scope do not wait for one another (§5.3):
    each would report nothing while the values are missing, and the attempt would
    pass."""

    def found(self, lines: list[str], rules: list[str] | None = None) -> list[str]:
        return waiting_problems(lines, rules)

    def number(self, lines: list[str], line: str) -> int:
        text = WAITING.replace("LINES\n", "".join(f"        {x}\n" for x in lines))
        return text.replace("RULES\n", "").splitlines().index(f"        {line}") + 1

    WAIT = (
        " wait for one another: each reads as present a value that another of them "
        "establishes, so none reports while the values are missing. State what "
        "establishes a value in a line of its own, such as `exists X  else CODE`"
    )

    def test_two_lines_that_each_read_what_the_other_establishes(self):
        lines = [
            "exists a and b.n == 1  else missing",
            "exists b and a.n == 1  else missing",
        ]
        second = self.number(lines, lines[1])
        self.assertEqual(
            self.found(lines),
            [
                f"{lines[0]}: this requirement and the requirement at line {second}"
                + self.WAIT
            ],
        )

    def test_a_circle_of_three_lines_is_one_problem(self):
        lines = [
            "x > 0  else denied",
            "exists a and not b.on  else missing",
            "exists b and not c.on  else missing",
            "exists c and not a.on  else missing",
        ]
        second, third = (self.number(lines, x) for x in lines[2:])
        self.assertEqual(
            self.found(lines),
            [
                f"{lines[1]}: this requirement and the requirements at lines "
                f"{second} and {third}" + self.WAIT
            ],
        )

    def test_the_lines_under_a_when_are_a_scope_of_their_own(self):
        lines = [
            "when x > 0:",
            "    exists a and b.n == 1  else missing",
            "    exists b and a.n == 1  else missing",
        ]
        (problem,) = self.found(lines)
        self.assertTrue(problem.startswith(f"{lines[1].strip()}: this requirement"))
        # A line under a `when` waits for a line above the `when`, which waits for
        # no line under it.
        self.assertEqual(
            self.found(
                [
                    "exists a  else missing",
                    "when a.on:",
                    "    exists b and a.n == 1  else missing",
                    "    b.n == a.n  else missing",
                ]
            ),
            [],
        )

    def test_the_arguments_of_a_code_wait_as_its_condition_does(self):
        lines = [
            "exists a and x != y  else wrong(b.n)",
            "exists b and x != y  else wrong(a.n)",
        ]
        (problem,) = self.found(lines)
        self.assertTrue(problem.startswith(f"{lines[0]}: this requirement"))

    def test_the_rules_of_a_struct_do_not_wait_for_one_another(self):
        rules = [
            "exists low and high > 0  else missing",
            "exists high and low > 0  else missing",
        ]
        (problem,) = self.found(["x > 0  else denied"], rules)
        self.assertTrue(problem.startswith(f"{rules[0]}: this requirement"))
        self.assertEqual(
            self.found(
                ["x > 0  else denied"],
                [
                    "exists low  else missing",
                    "exists high  else missing",
                    "low < high  else missing",
                ],
            ),
            [],
        )

    def test_a_line_waits_for_no_value_that_is_never_missing(self):
        # A lookup establishes its key, and the other line reads that key. A
        # parameter that is not optional is never missing, so neither line waits.
        self.assertEqual(
            self.found(
                [
                    "exists before.refs[x] and y > 0  else missing",
                    "exists before.refs[y] and x > 0  else missing",
                ]
            ),
            [],
        )

    def test_a_line_waits_for_a_required_reference(self):
        # A required reference is never missing, but the state may not hold the record
        # that it names, and `exists` then does not hold.
        rules = [
            "exists left and right.n == 1  else missing",
            "exists right and left.n == 1  else missing",
        ]
        (problem,) = self.found(["x > 0  else denied"], rules)
        self.assertTrue(problem.startswith(f"{rules[0]}: this requirement"))
        self.assertTrue(problem.endswith(self.WAIT))

    def test_a_line_waits_for_a_field_read_through_a_required_reference(self):
        # The fields are required, but both are missing while the state does not
        # hold the record that the reference names.
        rules = [
            "exists left.n and left.on  else missing",
            "exists left.on and left.n == 1  else missing",
        ]
        (problem,) = self.found(["x > 0  else denied"], rules)
        self.assertTrue(problem.startswith(f"{rules[0]}: this requirement"))
        self.assertTrue(problem.endswith(self.WAIT))

    def test_a_line_waits_for_a_field_of_what_a_host_function_gives(self):
        # The host may give no struct for the argument, and its required fields are
        # then missing. The same fields of a parameter are never missing.
        of_a_host = [
            "exists given.width and given.depth > 0  else missing",
            "exists given.depth and given.width > 0  else missing",
        ]
        (problem,) = self.found(of_a_host)
        self.assertTrue(problem.startswith(f"{of_a_host[0]}: this requirement"))
        of_a_parameter = [
            "exists pair.width and pair.depth > 0  else missing",
            "exists pair.depth and pair.width > 0  else missing",
        ]
        self.assertEqual(
            self.found(of_a_parameter),
            [
                f"{of_a_parameter[0]}: {always('pair.width')}",
                f"{of_a_parameter[1]}: {always('pair.depth')}",
            ],
        )

    def test_a_line_waits_for_a_name_that_let_binds_to_a_computation(self):
        # The name has a required type, and is missing when the record that its
        # expression reads through a reference is.
        in_the_event = [
            "exists left_n and right_n == 1  else missing",
            "exists right_n and left_n == 1  else missing",
        ]
        (problem,) = self.found(in_the_event)
        self.assertTrue(problem.startswith(f"{in_the_event[0]}: this requirement"))
        in_the_file = [
            "exists near_n and next_n == 1  else missing",
            "exists next_n and near_n == 1  else missing",
        ]
        (problem,) = self.found(in_the_file)
        self.assertTrue(problem.startswith(f"{in_the_file[0]}: this requirement"))

    def test_a_line_waits_for_no_host_value_of_a_required_type(self):
        # The host states each host value, as it states each parameter.
        lines = [
            "exists floor and roof == 1  else missing",
            "exists roof and floor == 1  else missing",
        ]
        self.assertEqual(
            self.found(lines),
            [f"{lines[0]}: {always('floor')}", f"{lines[1]}: {always('roof')}"],
        )
        # A host value read through its description is the same value.
        qualified = [
            "exists Source.floor and Source.roof == 1  else missing",
            "exists Source.roof and Source.floor == 1  else missing",
        ]
        self.assertEqual(
            self.found(qualified),
            [
                f"{qualified[0]}: {always('Source.floor')}",
                f"{qualified[1]}: {always('Source.roof')}",
            ],
        )

    def test_a_line_waits_for_a_value_that_only_the_scope_around_lets_it_read(self):
        # Only under the `when` does `p` have the field `n`, which may be missing.
        lines = [
            'when p == "first" and q == "first":',
            "    exists p.n and q.n > 0  else missing",
            "    exists q.n and p.n > 0  else missing",
        ]
        at = self.number(lines, lines[2])
        first = lines[1].strip()
        self.assertEqual(
            self.found(lines),
            [f"{first}: this requirement and the requirement at line {at}{self.WAIT}"],
        )

    def test_a_line_waits_for_no_line_for_what_the_scope_around_establishes(self):
        # Under `when exists a:`, `a` is present, so the second line reports while
        # `b` is missing, and the first line waits for it alone.
        under_a_when = [
            "when exists a:",
            "    exists a and b.n == 1  else missing",
            "    exists b and a.n == 1  else missing",
        ]
        # A line above the `when` reports while `a` is missing.
        under_a_line = [
            "exists a  else missing",
            "when x > 0:",
            "    exists a and b.n == 1  else missing",
            "    exists b and a.n == 1  else missing",
        ]
        for lines in (under_a_when, under_a_line):
            with self.subTest(lines=lines):
                self.assertEqual(self.found(lines), [])

    def test_lines_that_wait_in_a_row_are_no_circle(self):
        cases = [
            # Each value has a line of its own, and the others read both.
            [
                "exists a  else missing",
                "exists b  else missing",
                "a.n == 1 and b.n == 1  else missing",
                "x != y  else wrong(a.n)",
            ],
            # The second line waits for the first, and the third for both.
            [
                "exists a  else missing",
                "exists before.refs[a.n] and not a.on  else missing",
                "not before.refs[a.n].on  else missing",
            ],
            # Two lines establish one record, and neither waits for the other.
            [
                "exists a  else missing",
                "exists before.refs[a.n]  else missing",
                "exists before.refs[a.n] and a.on  else missing",
            ],
        ]
        for lines in cases:
            with self.subTest(lines=lines):
                self.assertEqual(self.found(lines), [])


class NeverMissing(ApplicationTest):
    """`exists` and `missing` on a value that is never missing ask nothing (§5.3)."""

    def found(self, lines: list[str], rules: list[str] | None = None) -> list[str]:
        return waiting_problems(lines, rules)

    def test_exists_on_a_value_that_is_never_missing_is_a_problem(self):
        # A parameter, a host value, and a field read from one, of a required type
        # that is no record (§5.3).
        # A host value is one under its own name and through its description.
        for read in (
            "x",
            "pair",
            "pair.width",
            "pair.tags",
            "names",
            "floor",
            "Source.floor",
            # A `let` name of one such read, of the event and of the file, a field
            # read from the name, and a `let` name of one such read.
            "wide",
            "whole",
            "whole.width",
            "narrow",
            "ground",
            "level",
            "base",
        ):
            with self.subTest(read=read):
                line = f"exists {read}  else missing"
                self.assertEqual(self.found([line]), [f"{line}: {always(read)}"])
        never = "`missing x` never holds: `x` is never missing"
        for line, problem in (
            ("missing x  else missing", never),
            ("not exists x  else missing", always("x")),
            ("y > 0 and exists names  else missing", always("names")),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.found([line]), [f"{line}: {problem}"])
        # The guards that a line stands under do not change what it reports.
        under = ["when y > 0:", "    exists x  else missing"]
        self.assertEqual(self.found(under), [f"{under[1].strip()}: {always('x')}"])

    def test_exists_on_a_value_that_may_be_missing_is_no_problem(self):
        for read in (
            # An optional value, and a value under an enum value.
            "pair.low",
            # The record that a reference names, and a field read through it.
            "pair.left",
            "pair.left.n",
            "near",
            "near.n",
            # The record of a lookup, and a field of it.
            "before.refs[x]",
            "a",
            "a.n",
            # What a host function gives.
            "given",
            "given.width",
            "given.tags",
            # A name that `let` binds, in the event and in the file, to a computation,
            # or to one read that may be missing, and a field read from the name.
            "left_n",
            "doubled",
            "near_n",
            "shallow",
            "whole.low",
            "whole.left",
            "whole.left.n",
        ):
            with self.subTest(read=read):
                self.assertEqual(self.found([f"exists {read}  else missing"]), [])
        for lines in (
            # A value that the scope around establishes may be missing without it.
            ["when exists pair.low:", "    exists pair.low and x > 0  else missing"],
            [
                "exists pair.low  else missing",
                "exists pair.low and x > 0  else wrong(x)",
            ],
            # What the scope establishes of a read holds of the `let` name of the read.
            ["when exists pair.low:", "    exists whole.low and x > 0  else missing"],
            ["when exists shallow:", "    exists shallow and x > 0  else missing"],
            [
                "exists pair.low  else missing",
                "exists shallow and x > 0  else wrong(x)",
            ],
            # The variable of `some` is no parameter of the event, also when a
            # parameter has its spelling.
            ["some(i in names where exists i)  else missing"],
            ["some(i in before.refs where exists i.n)  else missing"],
            ["some(x in names where exists x)  else missing"],
            # A parameter of a definition may hold a value that is missing.
            ["there(pair.left.n)  else missing"],
        ):
            with self.subTest(lines=lines):
                self.assertEqual(self.found(lines), [])

    def test_a_test_of_an_enum_value_says_which_fields_the_value_has(self):
        # A field of an enum value has a type only under a test of the value, so the
        # report keeps that test, and drops only what the scope establishes of the
        # presence of the read. Each value of `Choice` has the fields `n` and `size`.
        test = 'when p == "first":'
        required = "exists p.size  else missing"
        self.assertEqual(
            self.found([test, f"    {required}"]),
            [f"{required}: {always('p.size')}"],
        )
        for lines in (
            [test, "    exists p.n  else missing"],
            ['when p == "first" and exists p.n:', "    exists p.n  else missing"],
        ):
            with self.subTest(lines=lines):
                self.assertEqual(self.found(lines), [])
        # The test holds of a `let` name of the read, as of the read.
        named = 'when which == "first":'
        required = "exists which.size  else missing"
        self.assertEqual(
            self.found([named, f"    {required}"]),
            [f"{required}: {always('which.size')}"],
        )
        self.assertEqual(self.found([named, "    exists which.n  else missing"]), [])

    SHADOWED = """\
describe Probe

codes:
    denied  blocked

contract probe
    actors: staff
    default deny: denied
    events: test

"""

    def test_a_let_name_answers_as_its_read_does_where_the_let_stands(self):
        # `a` stands for the parameter `x`, also where `some` binds another `x`, which
        # is an item of the list and may be missing.
        line = "some(x in xs where exists a)  else denied"
        event = (
            "event test(x: int, xs: list[int?]) by staff:\n"
            "    let a = x\n"
            "    requires:\n"
            f"        {line}\n"
        )
        found = diagnostics({"probe.vard": self.SHADOWED + event}, "probe.vard")
        self.assertEqual([d.message for d in found], [always("a")])
        # The variable of `some` may take the spelling of the `let` name.
        own = event.replace("some(x in xs", "some(a in xs")
        self.assertEqual(
            diagnostics({"probe.vard": self.SHADOWED + own}, "probe.vard"), []
        )
        # A response field that the host chooses is no value that the attempt gives.
        chosen = (
            "event test(x: int) by staff:\n"
            "    returns:\n"
            "        new_id: int\n"
            "    let same = new_id\n"
            "    ensures:\n"
            "        exists same\n"
        )
        self.assertEqual(
            diagnostics({"probe.vard": self.SHADOWED + chosen}, "probe.vard"), []
        )

    CHOICE = """\
enum Choice:
    first:
        n: int
        size: int
        only: int
    second:
        n: int?
        size: int

"""

    def test_a_let_name_of_an_enum_field_answers_under_the_test_at_the_let(self):
        # An unconditional requirement establishes the test for the `let` names of
        # the event, so `n_of` is the field of the value `first`.
        event = (
            "event test(p: Choice) by staff:\n"
            "    let n_of = p.n\n"
            "    requires:\n"
            '        p == "FIRST"  else denied\n'
            "        exists n_of  else denied\n"
        )
        for value, expected in (("first", [always("n_of")]), ("second", [])):
            with self.subTest(value=value):
                text = self.SHADOWED + self.CHOICE + event.replace("FIRST", value)
                found = diagnostics({"probe.vard": text}, "probe.vard")
                self.assertEqual([d.message for d in found], expected)

    def test_a_field_of_a_let_name_of_an_enum_field(self):
        # `box` is a struct under the test that the event establishes, so a field read
        # from the name has its type.
        model = (
            "struct Box:\n    width: int\n    depth: int?\n\n"
            "enum Kind:\n    first:\n        box: Box\n"
            "    second:\n        box: Box?\n\n"
            "event test(p: Kind) by staff:\n"
            "    let box = p.box\n"
            "    requires:\n"
            '        p == "first"  else denied\n'
            "        exists box.width  else denied\n"
            "        exists box.depth  else denied\n"
        )
        found = diagnostics({"probe.vard": self.SHADOWED + model}, "probe.vard")
        self.assertEqual([d.message for d in found], [always("box.width")])

    def test_a_long_chain_of_let_names_of_a_file(self):
        # Each name reads the name above it, and the last answers as the host value.
        names = "".join(f"let n{i} = n{i - 1}\n" for i in range(1, 400))
        model = (
            "describe Hosts:\n    host floor: int\n\n"
            f"let n0 = floor\n{names}\n"
            "event test(x: int) by staff:\n"
            "    requires:\n"
            "        exists n399  else denied\n"
        )
        found = diagnostics({"probe.vard": self.SHADOWED + model}, "probe.vard")
        self.assertEqual([d.message for d in found], [always("n399")])

    def test_a_long_chain_of_let_names_against_the_order_of_the_lines(self):
        # Each name reads the name below it. The definitions above the chain read
        # its names from the end of the chain on, which gives each name its type.
        warm = "".join(f"let warm{i} = n{i} + 0\n" for i in range(400))
        names = "".join(f"let n{i} = n{i - 1}\n" for i in range(399, 0, -1))
        head = f"describe Hosts:\n    host floor: int\n\n{warm}{names}let n0 = floor\n"
        for line, expected in (
            ("x == 0", []),
            ("exists n399", [always("n399")]),
            ("exists warm399", []),
        ):
            with self.subTest(line=line):
                model = (
                    head + "event test(x: int) by staff:\n"
                    "    requires:\n"
                    f"        {line}  else denied\n"
                )
                found = diagnostics({"probe.vard": self.SHADOWED + model}, "probe.vard")
                self.assertEqual([d.message for d in found], expected)

    def test_let_names_of_a_file_that_read_one_another(self):
        # The names are reported as a cycle, and none of them gets an answer.
        size = sys.getrecursionlimit()
        names = "".join(f"let n{i} = n{(i + 1) % size}\n" for i in range(size))
        model = (
            f"{names}let outside = n0\n"
            "event test(x: int) by staff:\n"
            "    requires:\n"
            "        exists n0  else denied\n"
            "        exists outside  else denied\n"
        )
        found = diagnostics({"probe.vard": self.SHADOWED + model}, "probe.vard")
        self.assertEqual(len(found), 1, [d.message for d in found])
        self.assertIn("let n0 depends on itself through n1, n2", found[0].message)

    def test_a_test_of_a_rebound_name_says_nothing_of_a_let_name(self):
        # `a` is the parameter `x`. The test stands on the item `x` of the list, so it
        # says nothing of the fields of `a`, whichever values carry the field.
        for field in ("n", "only"):
            with self.subTest(field=field):
                event = (
                    "event test(x: Choice, xs: list[Choice]) by staff:\n"
                    "    let a = x\n"
                    "    requires:\n"
                    f'        some(x in xs where x == "first" and exists a.{field})'
                    "  else denied\n"
                )
                text = self.SHADOWED + self.CHOICE + event
                self.assertEqual(diagnostics({"probe.vard": text}, "probe.vard"), [])
        # A test of the name itself holds of it, with another variable around.
        line = 'some(i in xs where a == "first" and exists a.size)  else denied'
        event = (
            "event test(x: Choice, xs: list[Choice]) by staff:\n"
            "    let a = x\n"
            "    requires:\n"
            f"        {line}\n"
        )
        text = self.SHADOWED + self.CHOICE + event
        found = diagnostics({"probe.vard": text}, "probe.vard")
        self.assertEqual([d.message for d in found], [always("a.size")])

    def test_a_let_name_of_another_file_is_read_in_its_file(self):
        # `ground` reads the host value `floor`, which the file of the event does not
        # import.
        source = (
            "describe Source\n\n"
            "describe Hosts:\n    host floor: int\n    host soft: int?\n\n"
            "let ground = floor\nlet shallow = soft\n"
        )
        event = (
            'from "source.vard" import ground, shallow\n\n'
            "event test(x: int) by staff:\n"
            "    requires:\n"
            "        exists ground  else denied\n"
            "        exists shallow  else denied\n"
        )
        files = {"source.vard": source, "probe.vard": self.SHADOWED + event}
        found = diagnostics(files, "probe.vard")
        self.assertEqual([d.message for d in found], [always("ground")])

    def test_a_name_that_a_line_binds_is_no_parameter_of_its_spelling(self):
        # `a` stands for the optional parameter `x`, also where `some` binds another
        # `x`, which is an item of the list.
        aliased = (
            "event test(x: int?, xs: list[int]) by staff:\n"
            "    let a = x\n"
            "    requires:\n"
            "        some(x in xs where exists a)  else denied\n"
        )
        # A refinement reads `value`, which is no parameter, whatever one is named.
        refined = (
            "event test(value: int, x: int? where exists value else denied) by staff:\n"
            "    requires:\n"
            "        value > 0  else denied\n"
        )
        for event in (aliased, refined):
            with self.subTest(event=event):
                files = {"probe.vard": self.SHADOWED + event}
                self.assertEqual(diagnostics(files, "probe.vard"), [])

    def test_exists_on_a_field_in_a_rule_of_its_struct(self):
        # A field of a required type that is no record is never missing in a rule of
        # its struct.
        for read in ("width", "tags"):
            with self.subTest(read=read):
                rule = f"exists {read}  else missing"
                self.assertEqual(
                    self.found(["x > 0  else denied"], [rule]),
                    [f"{rule}: {always(read)}"],
                )
        for read in ("low", "left", "left.n"):
            with self.subTest(read=read):
                rule = f"exists {read}  else missing"
                self.assertEqual(self.found(["x > 0  else denied"], [rule]), [])


class DecimalPlaces(ApplicationTest):
    """A number given to a field or a parameter keeps no more decimal places than
    its type does, and an integer literal fits its integer digits."""

    def total(self, value: str) -> dict[str, str]:
        return self.change("with (patch,", f"with (patch, total: {value},")

    def test_arithmetic_counts_decimal_places(self):
        line = "after.orders[id] == order"
        self.assertAt(
            self.total("order.total * order.total"),
            line,
            "Order.total is decimal(15, 2), but the value has 4 decimal places: "
            "round it with `round(..., 2)`",
        )
        self.assertAt(
            self.total("order.total / 100"), line, "the value has 4 decimal places"
        )
        self.assertAt(
            self.total("order.total / 3"),
            line,
            "a division gives no fixed number of decimal places",
        )
        self.assertAt(
            self.total("if exists order.fee then order.fee else order.total / 3"),
            line,
            "a division gives no fixed number of decimal places",
        )
        self.assertClean(self.total("round(order.total * order.total, 2)"))
        self.assertClean(self.total("round(order.total / 3, 2) + 1"))
        self.assertClean(self.total("order.total - (order.fee ?? 0)"))

    def test_an_int_keeps_no_decimal_places(self):
        self.assertAt(
            self.change("with (patch,", "with (patch, id: order.total,"),
            "after.orders[id] == order",
            "Order.id is int, but the value has 2 decimal places: "
            "round it with `round(..., 0)`",
        )

    def test_definitions_bindings_and_parameters(self):
        model = MODEL + "\nlet third(x: Money) = x / 3\n"
        files = edited(
            model,
            ACTIONS.replace("with (patch,", "with (patch, total: third(order.total),"),
        )
        self.assertProblem(files, "Order.total is decimal(15, 2), but a division")
        files = self.change(
            "order = before.orders[id]",
            "order = before.orders[id]\n        share = order.total / 3",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            "with (patch,", "with (patch, total: share,"
        )
        self.assertProblem(files, "Order.total is decimal(15, 2), but a division")
        files = edited(model)
        files["actions.vard"] = files["actions.vard"].replace(
            'log(order) when order.status == "open"',
            "log(order) when third(order.total / 3) > 0",
        )
        self.assertAt(
            files,
            "log(order) when",
            "parameter x of third is decimal(15, 2), but a division",
        )

    def test_bindings_in_any_order_and_collection_items(self):
        def bind(*lines: str) -> dict[str, str]:
            files = self.change(
                "order = before.orders[id]",
                "order = before.orders[id]\n        " + "\n        ".join(lines),
            )
            files["actions.vard"] = files["actions.vard"].replace(
                "with (patch,", "with (patch, total: share,"
            )
            return files

        division = "Order.total is decimal(15, 2), but a division"
        self.assertProblem(bind("share = part", "part = order.total / 3"), division)
        # A binding that depends on itself has no known decimal places.
        found = problems(bind("share = part", "part = share"))
        self.assertFalse(any("decimal places" in p for p in found), found)
        self.assertAt(
            self.total("sum(x for x in [order.total, order.total * order.total])"),
            "after.orders[id] == order",
            "the value has 4 decimal places",
        )

    def test_comparisons_are_not_checked(self):
        self.assertClean(
            self.change("o.terms == Order.terms()", "o.total / 3 > 0", "model.vard")
        )

    def test_a_decimal_literal_counts_the_places_of_its_value(self):
        line = "after.orders[id] == order"
        self.assertAt(
            self.total("order.total + 0.125"), line, "the value has 3 decimal places"
        )
        self.assertAt(
            self.total("order.total * 0.5"), line, "the value has 3 decimal places"
        )
        # Places count in the value: 1.00 is 1, with none.
        self.assertClean(self.total("order.total * 1.00"))
        self.assertClean(self.total("order.total + 0.5"))

    def test_a_decimal_literal_fits_its_digits(self):
        for value in ("10.5", "-10.5"):
            self.assertProblem(
                self.change(
                    'fee: Money?, label "Fee"',
                    f'fee: decimal(3, 2)? = {value}, label "Fee"',
                    "model.vard",
                ),
                f"{value} does not fit Order.fee, which is decimal(3, 2)",
            )
        for value in ("9.99", "0.05"):
            self.assertClean(
                self.change(
                    'fee: Money?, label "Fee"',
                    f'fee: decimal(3, 2)? = {value}, label "Fee"',
                    "model.vard",
                )
            )

    def test_a_guard_matches_a_read_with_a_decimal_argument(self):
        files = self.change(
            "    host has_lines(o: Order): bool\n",
            "    host has_lines(o: Order): bool\n    host fee_for(rate: Money): Money?\n",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            "        nonempty patch  else missing\n",
            "        nonempty patch  else missing\n"
            "        exists fee_for(0.5) and fee_for(0.50) > 0  else missing\n",
        )
        self.assertClean(files)

    def test_max_counts_places_as_min_does(self):
        line = "after.orders[id] == order"
        self.assertClean(self.total("max(order.total, 0)"))
        self.assertAt(
            self.total("max(order.total, 0.125)"),
            line,
            "the value has 3 decimal places",
        )
        self.assertProblem(
            self.total("max(order.total)"), "max takes 2 arguments, not 1"
        )

    def test_an_integer_literal_fits_its_digits(self):
        self.assertProblem(
            self.change(
                'fee: Money?, label "Fee"',
                'fee: decimal(3, 2)? = 10, label "Fee"',
                "model.vard",
            ),
            "10 does not fit Order.fee, which is decimal(3, 2)",
        )
        self.assertClean(
            self.change(
                'fee: Money?, label "Fee"',
                'fee: decimal(3, 2)? = 9, label "Fee"',
                "model.vard",
            )
        )


class CoreAdditions(ApplicationTest):
    """`max N` on a text alias, refinements of event parameters, the rules of a
    struct, enum conversion, and `set(xs)`."""

    def test_a_text_alias_bounds_its_length(self):
        self.assertClean(
            self.change("type Money:", "type Code: text(8)\ntype Money:", "model.vard")
        )

    def test_a_parameter_refinement_is_a_requirement_with_a_code(self):
        self.assertClean(
            self.change(
                "event create_order(total: Money)",
                "event create_order(total: Money where value > 0 else negative)",
            )
        )
        self.assertProblem(
            self.change(
                "event create_order(total: Money)",
                "event create_order(total: Money where value > 0)",
            ),
            "a refinement of the parameter total names a code: else CODE",
        )
        # As a field's refinement does, it reads `value`, not the event's names.
        self.assertProblem(
            self.change(
                "event create_order(total: Money)",
                "event create_order(total: Money where total > 0 else negative)",
            ),
            "`total` is not in scope",
        )
        self.assertProblem(
            self.change(
                "event create_order(total: Money)",
                'event create_order(total: Money where value == "x" else negative)',
            ),
            "cannot compare",
        )
        self.assertProblem(
            self.change(
                "event create_order(total: Money)",
                "event create_order(total: Money where value > 0 else nope)",
            ),
            "undeclared code nope",
        )

    def response(self, section: str) -> dict[str, str]:
        return self.change(
            "    returns:\n        new_id: int\n", "    returns:\n" + section
        )

    def test_a_response_field_is_computed_or_chosen(self):
        self.assertClean(
            self.response(
                "        new_id: int\n"
                "        shown: Money = total\n"
                '        state: Status = "open"\n'
                "        note: text?\n"
                "        total: Money = total\n"
            )
        )
        for section, fragment in (
            ("        total: Money\n", "response field total shadows"),
            ("        total: Money = total + 1\n", "response field total shadows"),
            ("        a: int\n        a: int\n", "response field a shadows"),
            ("        actor: int\n", "response field actor shadows"),
            ("        open_orders: int\n", "names a top-level `let`"),
            ("        orders: int\n", "takes the name of a state"),
            ("        a: Nope\n", "Nope"),
            ("        a: Status = total\n", "response field a"),
            ('        a: Status = "gone"\n', "gone"),
            ("        a: Money = other\n", "`other` is not in scope"),
        ):
            with self.subTest(section=section):
                self.assertProblem(
                    self.response("        new_id: int\n" + section), fragment
                )

    def test_a_response_field_does_not_take_a_host_value_s_name(self):
        files = self.response("        new_id: int\n        find: int\n")
        files = {
            name: text.replace(
                "    action log(o: Order)\n",
                "    action log(o: Order)\n    host find(id: int): Order?\n",
            )
            for name, text in files.items()
        }
        self.assertProblem(files, "response field find takes the name of a host")

    def test_a_requirement_does_not_read_the_response(self):
        for section in ("        new_id: int\n", "        new_id: int = 1\n"):
            files = self.response(section)
            files["actions.vard"] = files["actions.vard"].replace(
                "    ensures:\n        after.orders[new_id] == Order(id: new_id, updated_at: now, total: total)\n",
                "    requires:\n        new_id > 0  else negative\n"
                "    ensures:\n        after.orders[new_id] == Order(id: new_id, updated_at: now, total: total)\n",
            )
            with self.subTest(section=section):
                self.assertProblem(
                    files,
                    "`new_id` is not in scope; it is a field of the response, "
                    "which exists only after admission",
                )

    def test_a_binding_reads_a_chosen_field_and_not_a_computed_one(self):
        files = self.change(
            "    returns:\n        new_id: int\n",
            "    returns:\n        new_id: int\n    let:\n        same = new_id\n",
        )
        self.assertClean(files)
        files = self.change(
            "    returns:\n        new_id: int\n",
            "    returns:\n        new_id: int = 1\n    let:\n        same = new_id\n",
        )
        self.assertProblem(files, "`new_id` is not in scope")

    def test_a_requirement_reads_no_chosen_field_through_a_binding(self):
        ensures = "    ensures:\n        after.orders[new_id] == Order(id: new_id, updated_at: now, total: total)\n"
        for bindings, line, name in (
            ("        same = new_id\n", "same > 0", "same"),
            ("        next = new_id + 1\n", "next > 0", "next"),
            ("        same = new_id\n        next = same + 1\n", "next > 0", "next"),
            (
                "        same = new_id\n",
                "when same > 0:\n            total > 0",
                "same",
            ),
            ("        found = before.orders[new_id]\n", "missing found", "found"),
        ):
            files = self.change(
                "    returns:\n        new_id: int\n" + ensures,
                "    returns:\n        new_id: int\n    let:\n"
                + bindings
                + f"    requires:\n        {line}  else negative\n"
                + ensures,
            )
            with self.subTest(bindings=bindings, line=line):
                problem = (
                    f"`{name}` reads new_id, a field of the response, "
                    "which exists only after admission"
                )
                self.assertEqual(problems(files), [problem])
        # The bindings stand in any order.
        files = self.change(
            "    returns:\n        new_id: int\n" + ensures,
            "    returns:\n        new_id: int\n    let:\n"
            "        next = same + 1\n        same = new_id\n"
            "    requires:\n        next > 0  else negative\n" + ensures,
        )
        self.assertProblem(files, "`next` reads new_id, a field of the response")
        # A binding that reads a chosen field stays for the lines after admission, and
        # a requirement reads a binding that reads none.
        files = self.change(
            "    returns:\n        new_id: int\n" + ensures,
            "    returns:\n        new_id: int\n    let:\n"
            "        same = new_id\n        more = total + 1\n"
            "    requires:\n        more > 0  else negative\n"
            "    ensures:\n        after.orders[same] == Order(id: same, updated_at: now, total: total)\n",
        )
        self.assertClean(files)

    def ordered(self, lines: list[str], requirement: str) -> dict[str, str]:
        """update_order with more bindings, in the order given, and one more requirement."""
        files = self.change(
            "        order = before.orders[id]\n",
            "        order = before.orders[id]\n"
            + "".join(f"        {line}\n" for line in lines),
        )
        files["actions.vard"] = files["actions.vard"].replace(
            "        nonempty patch  else missing\n",
            "        nonempty patch  else missing\n"
            f"        {requirement}  else missing\n",
        )
        return files

    def test_a_binding_reads_a_binding_wherever_their_lines_stand(self):
        unguarded = (
            "`its` may be missing: guard it with `when exists`, `exists ... and`, "
            "`missing ... or`, or `?`"
        )
        for lines, requirement, expected in (
            (["first = id + 1", "second = first + 1"], "second > 0", []),
            (["a = id + 1", "b = a + 1", "c = b + 1"], "c > 0", []),
            (
                ['word = "a"', "more = word + 1"],
                "id > 0",
                ["`+` needs numbers, not text"],
            ),
            (
                ['word = "a"', "same = word == id"],
                "same",
                ["cannot compare text with number"],
            ),
            (
                ["other = before.orders[id + 1]", "its = other.total"],
                "its > 0",
                [unguarded],
            ),
        ):
            for order in (lines, lines[::-1]):
                with self.subTest(order=order):
                    self.assertEqual(
                        problems(self.ordered(order, requirement)), expected
                    )

    def test_a_binding_does_not_depend_on_itself(self):
        for lines, problem in (
            (["a = a + 1"], "binding a depends on itself"),
            (["a = b + 1", "b = a + 1"], "binding a depends on itself through b"),
            (
                ["a = b + 1", "b = c + 1", "c = a + 1"],
                "binding a depends on itself through b, c",
            ),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(problems(self.ordered(lines, "id > 0")), [problem])
        # A binding that reads a cycle stands on none.
        self.assertEqual(
            problems(self.ordered(["a = b", "b = a", "c = a"], "id > 0")),
            ["binding a depends on itself through b"],
        )

    STRUCT = (
        "struct Range:\n    low: int\n    high: int?\n    requires:\n"
        "        missing high or low <= high  else negative\n\n"
    )

    def test_a_struct_rule_reads_the_struct_s_fields(self):
        self.assertClean(
            self.change("entity Order:", self.STRUCT + "entity Order:", "model.vard")
        )
        for old, new, fragment in (
            ("missing high or low <= high", "low <= high", "`high` may be missing"),
            ("missing high or low <= high", "low <= top", "`top` is not in scope"),
            ("else negative", "else nope", "undeclared code nope"),
            (
                "        missing high or low <= high  else negative\n",
                "        when low > 0:\n            low < 10  else negative\n",
                "a rule of Range is one condition with a code",
            ),
        ):
            with self.subTest(new=new):
                struct = self.STRUCT.replace(old, new)
                self.assertProblem(
                    self.change(
                        "entity Order:", struct + "entity Order:", "model.vard"
                    ),
                    fragment,
                    "model.vard",
                )

    ENUMS = "enum Outcome:\n    open\n\nenum Wide:\n    open\n    closed\n    held\n\n"

    def test_an_enum_converts_a_value_of_another_enum(self):
        files = self.change("entity Order:", self.ENUMS + "entity Order:", "model.vard")
        files["actions.vard"] = files["actions.vard"].replace(
            'log(order) when order.status == "open"',
            'log(order) when Wide(order.status) == "held" or Status(Outcome("open")) == order.status',
        )
        # A text is not an enum value, even one that names a value.
        self.assertProblem(files, "Outcome(x) converts an enum value, not text")
        files["actions.vard"] = files["actions.vard"].replace(
            ' or Status(Outcome("open")) == order.status', ""
        )
        self.assertClean(files)
        files["actions.vard"] = files["actions.vard"].replace(
            'Wide(order.status) == "held"', 'Outcome(order.status) == "open"'
        )
        self.assertProblem(files, "Status has values that Outcome lacks: closed")
        files["actions.vard"] = files["actions.vard"].replace(
            'Outcome(order.status) == "open"', 'Outcome(order.total) == "open"'
        )
        self.assertProblem(files, "Outcome(x) converts an enum value, not")

    def test_set_takes_a_list(self):
        self.assertClean(
            self.change(
                "nonempty patch  else missing",
                "count(set([order.total, order.total])) == 1  else missing",
            )
        )
        self.assertProblem(
            self.change(
                "nonempty patch  else missing",
                "count(set(order.total)) == 1  else missing",
            ),
            "set needs a list, not",
        )


class Imports(ApplicationTest):
    def test_missing_file_and_cycle(self):
        self.assertProblem(
            self.change('as Shop from "model.vard"', 'as Shop from "modl.vard"'),
            "no file modl.vard",
        )
        cycle = edited(model='from "actions.vard" import create_order\n' + MODEL)
        self.assertProblem(cycle, "import cycle")

    def test_from_import_and_visibility(self):
        chain = 'describe ShopActions as Shop from "model.vard"'
        listed = self.change(
            chain, 'from "model.vard" import Order, orders\n\ndescribe ShopActions'
        )
        self.assertProblem(listed, "undeclared code missing")
        self.assertProblem(
            self.change(chain, 'from "model.vard" import Ordr\n\ndescribe ShopActions'),
            "model.vard declares no Ordr",
        )
        # A name is visible only in the file that declares it, or names it in an import.
        files = edited(
            actions=ACTIONS.replace(
                chain, 'from "middle.vard" import Order\n\ndescribe A'
            )
        )
        files["middle.vard"] = (
            'from "model.vard" import Order\n\ndescribe M\n\nstruct S:\n    o: Order\n'
        )
        self.assertProblem(files, "middle.vard declares no Order")

    def test_an_unused_import_is_an_error(self):
        files = edited(actions='from "other.vard" import extra\n' + ACTIONS)
        files["other.vard"] = "describe Other\n\nlet extra = 1\n"
        self.assertProblem(files, "extra is imported and not used")

    def test_importing_a_description_uses_it(self):
        rules = "describe Rules\n    > Every order has a customer.\n"
        root = 'describe Root\n\nfrom "rules.vard" import Rules\n'
        self.assertClean({"rules.vard": rules, "root.vard": root}, "root.vard")

    def test_importing_a_second_description_uses_it(self):
        rules = "describe Rules\n\ndescribe More:\n    > Every order has a customer.\n"
        root = 'describe Root\n\nfrom "rules.vard" import More\n'
        self.assertClean({"rules.vard": rules, "root.vard": root}, "root.vard")

    def test_importing_a_word_of_a_description_does_not_use_it(self):
        web = "describe Web\n\ndescribe Words:\n    element page:\n        x: bool\n"
        root = 'describe Root\n\nfrom "web.vard" import page\n'
        self.assertProblem(
            {"web.vard": web, "root.vard": root},
            "page is imported and not used",
            "root.vard",
        )

    def test_an_insertion_uses_a_name_and_prose_does_not(self):
        used = 'from "other.vard" import extra\n\ndescribe U\n\nlet t = "{extra}"\n'
        prose = 'from "other.vard" import extra\n\ndescribe U\n    > Mentions extra.\n'
        other = "describe Other\n\nlet extra = 1\n"
        self.assertClean({"other.vard": other, "u.vard": used}, "u.vard")
        self.assertProblem(
            {"other.vard": other, "u.vard": prose},
            "extra is imported and not used",
            "u.vard",
        )

    def test_a_code_outside_the_chain_is_an_error(self):
        files = {
            "types.vard": (
                "describe Types\n\ncodes:\n    bad  blocked\n\n"
                "struct Range:\n    high: int\n    requires:\n        high > 0  else bad\n"
            ),
            "use.vard": (
                'from "types.vard" import Range\n\ndescribe Use\n\n'
                "contract c\n    actors: staff\n    default deny: no\n    events: e\n\n"
                "codes:\n    no  blocked\n\n"
                "event e(r: Range) by staff:\n    requires:\n        r.high > 1  else no\n"
            ),
        }
        self.assertProblem(
            files, "e can report bad, which is outside its chain", "use.vard"
        )

    def test_import_of_a_whole_file_is_retired(self):
        self.assertProblem(
            {"base.vard": "describe B\n", "use.vard": 'import "base.vard"\n'},
            "an import names what it adds",
            "use.vard",
        )

    def test_two_imports_supplying_one_name(self):
        files = edited(actions='from "other.vard" import Order\n' + ACTIONS)
        files["other.vard"] = "struct Order:\n    id: int\n"
        self.assertProblem(files, "Order is supplied by both")

    def test_two_imports_supplying_one_code(self):
        files = edited(actions='from "other.vard" import missing\n' + ACTIONS)
        files["other.vard"] = "codes:\n    missing  question\n"
        self.assertProblem(
            files, "code missing is supplied by both Shop and other.vard"
        )

    def test_an_import_has_no_alias(self):
        files = {
            "base.vard": "struct Address:\n    street: text\n",
            "use.vard": 'from "base.vard" import b as c\n',
        }
        self.assertProblem(files, "unsupported or invalid syntax", "use.vard")

    def test_block_namespace(self):
        files = edited()
        files["words.vard"] = (
            'describe Words as Shop from "model.vard"\n\ndescribe Server:\n    host now: timestamp\n'
            "    action log(o: Order)\n"
        )
        files["touch.vard"] = (
            'describe Touch as Shop from "model.vard"\nfrom "words.vard" import Server\n\n'
            "contract touch\n    actors: staff\n    default deny: denied\n\n"
            "event touch(id: int) by staff:\n"
            "    requires:\n        exists before.orders[id]  else missing\n"
            "    ensures:\n"
            "        after.orders[id] == before.orders[id] with (updated_at: Server.now)\n"
            "    effects:\n        Server.log(before.orders[id])\n"
        )
        self.assertClean(files, "touch.vard")
        files["touch.vard"] = files["touch.vard"].replace("Server.now", "Server.nw")
        self.assertProblem(files, "Server declares no nw", "touch.vard")
        files["touch.vard"] = files["touch.vard"].replace("Server.nw", "now")
        self.assertProblem(files, "`now` is not in scope", "touch.vard")


UI = """\
describe ShopUI as Shop from "model.vard"

codes:
    taken(other: Order)  blocked, label "Already taken"

describe UI:
    > The admin app.
    on refused: notify refusal.message
    on refused taken(other): [notify "Taken", open other]
    on success: notify "Saved"
    action notify(message: label)
        > A toast.
    action open(target: Order)
    element card:
        > A card.
        title: label?
        draft: partial input
    element list:
        rows: collection  subject
        by: data_ref  main
        cards: list[card]
        exposes row: "an item of rows"
"""


class Interface(ApplicationTest):
    def test_ui_block_is_clean(self):
        self.assertClean(edited(**{"ui.vard": UI}), "ui.vard")

    def ui(self, old: str, new: str) -> dict[str, str]:
        self.assertEqual(UI.count(old), 1, old)
        return edited(**{"ui.vard": UI.replace(old, new)})

    def test_refusal_has_a_code_and_a_message(self):
        self.assertProblem(
            self.ui("notify refusal.message", "notify refusal.text"),
            "refusal has no field text",
            "ui.vard",
        )

    def test_refusal_is_only_in_scope_on_refused(self):
        self.assertProblem(
            self.ui('notify "Saved"', "notify refusal.message"),
            "`refusal` is not in scope",
            "ui.vard",
        )

    def test_a_label_parameter_takes_a_quoted_text_not_another_value(self):
        self.assertProblem(
            self.ui('notify "Saved"', "notify 3"),
            "parameter message of notify is label, not number",
            "ui.vard",
        )

    def test_a_clause_runs_actions_of_its_block(self):
        self.assertProblem(
            self.ui('notify "Saved"', 'toast "Saved"'),
            "toast is not an action of UI",
            "ui.vard",
        )

    def test_a_clause_names_a_declared_code(self):
        self.assertProblem(
            self.ui("on refused taken(other)", "on refused takn(other)"),
            "undeclared code takn",
            "ui.vard",
        )

    def test_one_clause_per_outcome_and_code(self):
        self.assertProblem(
            self.ui(
                'on success: notify "Saved"',
                'on success: notify "Saved"\n    on success: notify "Done"',
            ),
            "UI declares `on success` twice",
            "ui.vard",
        )

    def test_a_patch_needs_a_record_or_an_input(self):
        self.assertProblem(
            self.ui("draft: partial input", "draft: partial text"),
            "partial text: a patch needs a record or an input",
            "ui.vard",
        )

    def test_an_element_marks_at_most_one_subject(self):
        self.assertProblem(
            self.ui(
                'exposes row: "an item of rows"',
                'exposes row: "an item of rows"  subject',
            ),
            "element list marks a second subject",
            "ui.vard",
        )

    def test_only_a_slot_that_holds_elements_is_a_reference(self):
        self.assertProblem(
            self.ui("title: label?", "title: label?  reference"),
            "slot title holds no element; only a slot that names an element is a "
            "reference",
            "ui.vard",
        )
        self.assertClean(
            self.ui("cards: list[card]", "cards: list[card]  reference"), "ui.vard"
        )

    def test_an_element_does_not_take_a_core_slot_type_name(self):
        self.assertProblem(
            self.ui("element card:", "element value:"),
            "element value has the name of a core slot type",
            "ui.vard",
        )

    def test_a_field_name_slot_is_a_data_ref(self):
        self.assertProblem(
            self.ui("by: data_ref  main", "by: field  main"),
            "undeclared type field",
            "ui.vard",
        )

    def test_a_parameter_is_not_an_identity(self):
        self.assertProblem(
            self.change(
                "let open_orders(s: Status)",
                "let open_orders(s: Status identity)",
                "model.vard",
            ),
            "unexpected IDENTITY",
            "model.vard",
        )
        self.assertProblem(
            self.change(
                "create_order(total: Money)", "create_order(total: Money identity)"
            ),
            "unexpected IDENTITY",
        )

    def test_label_is_a_slot_type_not_a_field_type(self):
        self.assertProblem(
            self.change("note: text?", "note: label?", "model.vard"),
            "undeclared type label",
            "model.vard",
        )

    PROSE = """\
describe Everything
    > P.

type Money: decimal(10, 2)
    > P.

enum Status:
    > P.
    open, label "Open"
        > P.
    closed:
        > P.
        reason: text

entity Order:
    > P.
    id: int identity
        > P.
    group in_place:
        > P.
        note: text

struct Pair:
    > P.
    a: int

state orders: set[Order]
    > P.
    invariant:
        all o in orders:
            o.id > 0

state plain: int
    > P.

input New: Order[note]
    > P.

input Refined: Order[note]
    > P.
    where note:
        value != "" else denied

codes:
    > P.
    denied  blocked
        > P.

contract shop
    > P.
    actors: staff
    default deny: denied
    events: go

let one = 1
    > P.

event go() by staff:
    > P.
    returns:
        id: int
            > P.

scenario "holds prose":
    > P.
    when go() by staff
    then admitted

describe Kit:
    > P.
    rule codes:
        > P.
        bad, label "Bad"
            > P.
    element box:
        > P.
        title: text  main
            > P.
        exposes row: int
            > P.
    action act()
        > P.
    host val: int
        > P.
    on success: act
        > P.
    on refused: act
        > P.
"""

    def test_every_declaration_holds_prose(self):
        self.assertEqual(problems({"model.vard": self.PROSE}, "model.vard"), [])

    def test_what_declares_no_name_of_its_own_holds_no_prose(self):
        for old, new in (
            (
                "describe Everything\n",
                'from "other.vard" import Other\n    > P.\n\ndescribe Everything\n',
            ),
            ("    invariant:\n", "    invariant:\n        > P.\n"),
            ("    returns:\n", "    returns:\n        > P.\n"),
            ("    where note:\n", "    where note:\n        > P.\n"),
            ("    actors: staff\n", "    actors: staff\n        > P.\n"),
            ("    default deny: denied\n", "    default deny: denied\n        > P.\n"),
            ("    events: go\n", "    events: go\n        > P.\n"),
        ):
            with self.subTest(new=new):
                files = {
                    "model.vard": self.PROSE.replace(old, new),
                    "other.vard": "describe Other\n",
                }
                found = diagnostics(files, "model.vard")
                self.assertEqual(len(found), 1, found)
                self.assertIn("hold none", found[0].message)

    def test_a_section_of_an_event_holds_no_prose(self):
        for section in ("requires", "ensures", "effects"):
            with self.subTest(section=section):
                model = (
                    "describe M\n\nevent go() by staff:\n"
                    f"    {section}:\n        > P.\n"
                )
                found = diagnostics({"model.vard": model}, "model.vard")
                self.assertEqual(len(found), 1, found)
                self.assertIn("hold none", found[0].message)

    def test_a_misplaced_instruction_is_reported_on_its_line(self):
        for old, new in (
            (
                "updated_at: timestamp\n",
                "updated_at: timestamp\n    > Set on every write.\n",
            ),
            ("state orders", "> The orders.\nstate orders"),
        ):
            with self.subTest(new=new):
                files = self.change(old, new, "model.vard")
                found = diagnostics(files, "model.vard")
                self.assertEqual(len(found), 1, found)
                self.assertIn(
                    "instruction stands first in the indented body", found[0].message
                )
                line = files["model.vard"].splitlines()[found[0].line - 1]
                self.assertTrue(line.lstrip().startswith(">"), line)


KIT = """\
describe Kit as ShopActions from "actions.vard":
    action notify(message: label)
    action open(target: page)
    element page:
        title: text?
        content: list[element]  main
    element section:
        title: text?
        content: list[element]  main
    element field:
        of: value  main
        label: label?
        help: label?
        read_only: bool
        disabled: condition?
        writes: data_ref?
        sends: event?
    element search:
        by: data_ref  main
        placeholder: text?
    element table:
        rows: collection  subject
        columns: list[field]  main
        search: search?
        order: list[order]?
        on_row: action?
        exposes row: item of rows
    element picker:
        steps: list[step]  main
    element step:
        name: name[item of options]  main
        label: label?
        options: collection
        option_disabled: condition?
        exposes option: item of options
    element form:
        input: list[input]
        enabled: condition?
        sends: event
        clear_when_empty: list[data_ref]?
        content: list[element]  main
        exposes draft: partial input  subject
"""

SCREENS = """\
describe Screens as Kit from "kit.vard"

page OrdersPage:
    title: "Orders"
    OrdersTable

table OrdersTable:
    rows: orders
    columns:
        id
        status, read_only
        total, label "Total"
    search: status, placeholder "Find"

form EditOrder(id: int):
    input: OrderPatch
    enabled: id > 0 and id != 7
    section "Main":
        field status
        field total, read_only
    sends: update_order(id, draft)
    on refused negative: notify "Negative"
    on success: [notify "Saved", open OrdersPage]
"""


class Screens(ApplicationTest):
    def screens(self, old: str = "", new: str = "") -> dict[str, str]:
        if old:
            self.assertEqual(SCREENS.count(old), 1, old)
        text = SCREENS.replace(old, new) if old else SCREENS
        return edited(**{"kit.vard": KIT, "screens.vard": text})

    def test_screens_are_clean(self):
        self.assertClean(self.screens(), "screens.vard")

    def test_names_are_checked(self):
        for old, new, fragment in (
            (
                "table OrdersTable:",
                "tabel OrdersTable:",
                "tabel is not a described element",
            ),
            ("        field status", "        status", "a line here names its element"),
            (
                'placeholder "Find"',
                'placehold "Find"',
                "element search has no slot placehold",
            ),
            (
                "field total, read_only",
                "field total, readonly",
                "element field has no slot readonly",
            ),
            (
                "update_order(id, draft)",
                "updat_order(id, draft)",
                "updat_order is not an event",
            ),
            ('notify "Saved"', 'toast "Saved"', "toast is not a described action"),
            (
                "    OrdersTable\n",
                "    OrdersTable(1)\n",
                "OrdersTable takes 0 arguments, not 1",
            ),
            ("input: OrderPatch", "input: Order", "Order is not an input"),
            ("on refused negative:", "on refused negativ:", "undeclared code negativ"),
            ("search: status,", "search: field status,", "field is not search here"),
            (
                'title: "Orders"',
                'title: "Orders"\n    title: "Again"',
                "page sets title twice",
            ),
            (
                'title: "Orders"',
                "title",
                "a slot on a line of its own takes a colon, as `title: VALUE`",
            ),
        ):
            with self.subTest(new=new):
                self.assertProblem(self.screens(old, new), fragment, "screens.vard")

    def test_a_slot_does_not_take_a_word_that_starts_an_expression(self):
        files = self.screens()
        files["kit.vard"] = KIT.replace("read_only: bool", "exists: bool")
        self.assertProblem(
            files, "slot exists takes a word that starts an expression", "kit.vard"
        )

    def test_a_slot_set_after_a_comma_is_set_once(self):
        self.assertProblem(
            self.screens(
                'placeholder "Find"', 'placeholder "Find", placeholder "Again"'
            ),
            "search sets placeholder twice",
            "screens.vard",
        )

    def test_a_line_that_places_a_declared_element_holds_only_its_name(self):
        for new in (
            "    OrdersTable, bogus\n",
            "    OrdersTable:\n        rows: orders\n",
        ):
            with self.subTest(new=new):
                self.assertProblem(
                    self.screens("    OrdersTable\n", new),
                    "a line that places OrdersTable holds only its name and arguments",
                    "screens.vard",
                )

    def test_slot_types_resolve_where_the_vocabulary_declares_them(self):
        files = self.screens()
        files["table.vard"] = (
            'from "model.vard" import orders\nfrom "kit.vard" import table\n\n'
            "table T:\n    rows: orders\n    columns: [id, status]\n"
        )
        self.assertClean(files, "table.vard")

    def test_a_slot_name_after_a_comma_belongs_to_the_element_before_it(self):
        self.assertProblem(
            self.screens("status, read_only", "status, label"),
            "slot label of field needs a value",
            "screens.vard",
        )


SCOPES = """\
describe Screens as Kit from "kit.vard"

describe Data:
    host statuses: list[Status]

page OrderPage(id: int, tab: text?):
    let order = orders[id]
    title: "Order {order.id} {tab}"
    OrderForm(order)

form OrderForm(order: Order):
    input: OrderPatch
    enabled: nonempty changed(draft, order)
    field status
    field order.updated_at, read_only
    sends: update_order(order.id, changed(draft, order))
    on success: open OrderPage(order.id, absent)

form NewOrder:
    input: OrderPatch
    OrderPicker
    sends: create_order(OrderPicker.order.total)
    on success: open OrderPage(new_id, absent)

table OrderTable:
    rows: orders
    columns: [id, total]
    on_row: open OrderPage(row.id, absent)

picker OrderPicker:
    status, options statuses
    order, options open_orders(status):
        option_disabled: option.total > 100
"""


class Scopes(ApplicationTest):
    """Inside an element, names come from its parameters, its `let` lines, the names
    it and its enclosing elements expose or declare, and the subject's fields; slot
    values and arguments have the sorts their declarations give."""

    def scopes(self, old: str = "", new: str = "", kit: str = KIT) -> dict[str, str]:
        if old:
            self.assertEqual(SCOPES.count(old), 1, old)
        text = SCOPES.replace(old, new) if old else SCOPES
        return edited(**{"kit.vard": kit, "scopes.vard": text})

    def assertCases(self, cases):
        for old, new, fragment in cases:
            with self.subTest(new=new):
                self.assertProblem(self.scopes(old, new), fragment, "scopes.vard")

    def test_scopes_are_clean(self):
        self.assertClean(self.scopes(), "scopes.vard")

    def test_a_bare_name_reads_a_field_of_the_subject(self):
        self.assertCases(
            [
                (
                    "field status",
                    "field stats",
                    "`stats` is not in scope or a field of OrderPatch",
                ),
                (
                    "columns: [id, total]",
                    "columns: [id, totl]",
                    "`totl` is not in scope or a field of Order",
                ),
            ]
        )

    def test_names_in_scope(self):
        self.assertCases(
            [
                ("{tab}", "{tabb}", "`tabb` is not in scope"),
                (
                    "open OrderPage(new_id, absent)",
                    "open OrderPage(old_id, absent)",
                    "`old_id` is not in scope or a field of OrderPatch",
                ),
                ("(row.id,", "(row.idd,", "Order has no field idd"),
                ("option.total", "option.totl", "Order has no field totl"),
            ]
        )

    def test_a_let_does_not_shadow_a_name_in_scope(self):
        self.assertCases(
            [
                (
                    (
                        "let order = orders[id]\n"
                        '    title: "Order {order.id} {tab}"\n    OrderForm(order)'
                    ),
                    "let id = orders[id]\n    OrderForm(id)",
                    "let id shadows a name in scope",
                )
            ]
        )

    def page(self, lets: list[str], title: str) -> list[str]:
        """The problems of the page with these `let` lines and this title."""
        old = '    let order = orders[id]\n    title: "Order {order.id} {tab}"\n'
        new = "".join(f"    {line}\n" for line in lets) + f"    title: {title}\n"
        return problems(self.scopes(old, new), "scopes.vard")

    def form(self, lets: list[str], enabled: str) -> list[str]:
        """The problems of the form with these `let` lines and this condition."""
        old = "    input: OrderPatch\n    enabled: nonempty changed(draft, order)\n"
        new = "".join(f"    {line}\n" for line in lets) + (
            f"    input: OrderPatch\n    enabled: {enabled}\n"
        )
        return problems(self.scopes(old, new), "scopes.vard")

    def test_a_let_reads_a_let_wherever_their_lines_stand(self):
        order = "let order = orders[id]"
        cases = [
            ([order, "let total = order.total"], '"Order {order.id} {total}"', []),
            (
                [order, "let total = order.totl"],
                '"Order {order.id} {total}"',
                ["Order has no field totl"],
            ),
            (
                [order, "let total = order.total", "let twice = total + total"],
                '"Order {order.id} {twice}"',
                [],
            ),
            (
                [order, "let total = order.total", "let late = total == tab"],
                '"Order {order.id} {late}"',
                ["cannot compare number with text"],
            ),
        ]
        for lets, title, expected in cases:
            for lines in (lets, lets[::-1]):
                with self.subTest(lines=lines):
                    self.assertEqual(self.page(lines, title), expected)
        block = ["let:", "    total = order.total", "    order = orders[id]"]
        self.assertEqual(self.page(block, '"Order {order.id} {total}"'), [])

    def test_a_let_name_comes_before_a_field_of_the_subject_in_another_let(self):
        # The draft has a field `total`, and the `let` of that name comes before it.
        lets = ['let total = "all"', "let shown = total"]
        for lines in (lets, lets[::-1]):
            with self.subTest(lines=lines):
                self.assertEqual(self.form(lines, 'shown == "all"'), [])
                self.assertEqual(
                    self.form(lines, "shown > 0"), ["cannot compare text with number"]
                )

    def test_a_let_name_comes_before_a_name_of_the_model_in_another_let(self):
        # `statuses` is a host value of the file, and the `let` of that name comes
        # before it.
        lets = ["let statuses = 5", "let shown = statuses"]
        for lines in (lets, lets[::-1]):
            with self.subTest(lines=lines):
                self.assertEqual(self.form(lines, "shown == 5"), [])
                self.assertEqual(
                    self.form(lines, 'shown == "x"'),
                    ["cannot compare number with text"],
                )

    def test_a_let_named_as_a_built_in_function_calls_the_function(self):
        # A call is no read of a name, so the `let` reads no `let`, itself included.
        order = "let order = orders[id]"
        for lets in (
            [order, 'let count = count(open_orders("open"))'],
            [order, "let n = count(orders)", "let count = n + 1"],
        ):
            with self.subTest(lets=lets):
                self.assertEqual(self.page(lets, '"Order {order.id} {count}"'), [])

    def test_a_let_does_not_depend_on_itself(self):
        order = "let order = orders[id]"
        title = '"Order {order.id} {tab}"'
        cases = [
            ([order, "let a = a"], ["let a depends on itself"]),
            ([order, "let a = b", "let b = a"], ["let a depends on itself through b"]),
            (
                [order, "let a = b", "let b = c", "let c = a"],
                ["let a depends on itself through b, c"],
            ),
            # A `let` that reads a cycle has no known type, and no problem of its own.
            (
                [order, "let shown = a.name", "let a = b", "let b = a"],
                ["let a depends on itself through b"],
            ),
        ]
        for lets, expected in cases:
            with self.subTest(lets=lets):
                self.assertEqual(self.page(lets, title), expected)
        # A `let` that takes the name of a field of the draft reads itself there.
        self.assertEqual(
            self.form(["let total = total"], "nonempty changed(draft, order)"),
            ["let total depends on itself"],
        )

    def test_slot_values_have_their_sorts(self):
        self.assertCases(
            [
                (
                    'title: "Order {order.id} {tab}"',
                    "title: order",
                    "slot title is text, not Order",
                ),
                ("rows: orders", "rows: 3", "slot rows holds a collection, not number"),
                (
                    "enabled: nonempty changed(draft, order)",
                    "enabled: order",
                    "a condition must be bool, not Order",
                ),
            ]
        )

    def test_arguments_have_their_sorts(self):
        self.assertCases(
            [
                (
                    "update_order(order.id,",
                    "update_order(order,",
                    "parameter id of update_order is number, not Order",
                ),
                (
                    "    OrderForm(order)\n",
                    "    OrderForm(id)\n",
                    "parameter order of OrderForm is Order, not number",
                ),
                (
                    "open OrderPage(row.id, absent)",
                    "open OrderPage(row, absent)",
                    "parameter id of OrderPage is number, not Order",
                ),
                (
                    "    OrderForm(order)\n",
                    "    OrderForm\n",
                    "OrderForm takes 1 argument, not 0",
                ),
            ]
        )

    def test_the_host_supplies_an_identity(self):
        self.assertCases(
            [
                (
                    "create_order(OrderPicker.order.total)",
                    "create_order(OrderPicker.order.total, 1)",
                    "create_order takes 1 argument, not 2",
                )
            ]
        )

    def test_presence_is_not_checked(self):
        self.assertClean(
            self.scopes(
                "form OrderForm(order: Order)", "form OrderForm(order: Order?)"
            ),
            "scopes.vard",
        )

    def test_a_picker_step_declares_a_name(self):
        self.assertCases(
            [
                (
                    "OrderPicker.order.total",
                    "OrderPicker.ordr.total",
                    "OrderPicker declares no ordr",
                ),
                (
                    "options open_orders(status)",
                    "options open_orders(order)",
                    "`order` is not in scope",
                ),
                (
                    "order, options open_orders(status)",
                    "status, options open_orders(status)",
                    "OrderPicker declares status twice",
                ),
            ]
        )

    def test_a_step_names_an_item_of_its_options(self):
        self.assertCases(
            [
                (
                    "status, options statuses",
                    "status, options orders",
                    "parameter s of open_orders is Status, not Order",
                )
            ]
        )

    def test_item_of_names_a_slot_that_holds_a_collection(self):
        for old, new, fragment in (
            (
                "exposes option: item of options",
                "exposes option: item of optons",
                "element step has no slot optons",
            ),
            (
                "name: name[item of options]",
                "name: name[item of option_disabled]",
                "slot option_disabled of step holds no collection",
            ),
        ):
            with self.subTest(new=new):
                self.assertEqual(KIT.count(old), 1, old)
                files = self.scopes(kit=KIT.replace(old, new))
                self.assertProblem(files, fragment, "scopes.vard")

    def test_changed_and_building_an_input(self):
        self.assertClean(
            self.scopes(
                "update_order(order.id, changed(draft, order))",
                'update_order(order.id, OrderPatch(status: "open"))',
            ),
            "scopes.vard",
        )
        self.assertCases(
            [
                (
                    "enabled: nonempty changed(draft, order)",
                    "enabled: nonempty changed(order, draft)",
                    "changed needs a patch, not Order",
                ),
                (
                    "update_order(order.id, changed(draft, order))",
                    "update_order(order.id, OrderPatch(3))",
                    "OrderPatch(x) builds input OrderPatch from a record or a patch, not number",
                ),
            ]
        )


class Lists(ApplicationTest):
    """A list value is `[a, b]` or a block with one item per line; a comma outside
    brackets always starts a slot item of the element before it."""

    def screens(self, old: str, new: str) -> dict[str, str]:
        self.assertEqual(SCREENS.count(old), 1, old)
        return edited(**{"kit.vard": KIT, "screens.vard": SCREENS.replace(old, new)})

    COLUMNS = '    columns:\n        id\n        status, read_only\n        total, label "Total"\n'

    def test_a_list_in_brackets_or_one_value(self):
        for columns in (
            "    columns: [id, status, total]\n",
            "    columns: total\n",
            '    columns: total, label "Total"\n',
        ):
            with self.subTest(columns=columns):
                self.assertClean(self.screens(self.COLUMNS, columns), "screens.vard")

    def test_a_comma_after_one_value_starts_a_slot_item(self):
        self.assertProblem(
            self.screens(self.COLUMNS, "    columns: id, status\n"),
            "element field has no slot status; write a list as [a, b] or as a block",
            "screens.vard",
        )
        self.assertProblem(
            self.screens(
                "    input: OrderPatch\n", "    input: OrderPatch, OrderPatch\n"
            ),
            "slot input takes one value; write a list as [a, b] or as a block",
            "screens.vard",
        )

    def test_a_list_stands_alone(self):
        for old, new, problem in (
            (
                self.COLUMNS,
                "    columns: [id], status\n",
                "a list takes no slot items after its `]`",
            ),
            (
                self.COLUMNS,
                "    columns: [id] desc\n",
                "a list takes no words after its `]`",
            ),
            (
                '    search: status, placeholder "Find"\n',
                "    search: [status]\n",
                "slot search holds one value, not a list",
            ),
        ):
            with self.subTest(new=new):
                self.assertProblem(self.screens(old, new), problem, "screens.vard")

    def test_a_block_holds_one_item_per_line(self):
        block = "    input:\n        OrderPatch\n"
        self.assertClean(self.screens("    input: OrderPatch\n", block), "screens.vard")
        self.assertProblem(
            self.screens(
                "    input: OrderPatch\n", block + "        OrderPatch, OrderPatch\n"
            ),
            "a list item takes one line, with no comma or colon",
            "screens.vard",
        )

    def test_several_actions_are_a_list(self):
        self.assertProblem(
            self.screens(
                '    on success: [notify "Saved", open OrdersPage]\n',
                '    on success: notify "Saved", open OrdersPage\n',
            ),
            "several actions are written as a list, `[a, b]`, or as a block",
            "screens.vard",
        )

    def test_words_follow_a_list_item_only_in_a_slot_value(self):
        self.assertProblem(
            edited(model=MODEL + "let ordered = [total desc]\n"),
            "a list item here is a value: words and `name: value` follow",
        )


class Labels(ApplicationTest):
    """A display label's text follows `, label` in a declaration, and a line's label
    is its element's `label` slot; `as` gives neither."""

    def test_a_code_keeps_its_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(model_file(MODEL))
            (source,) = application.load(str(Path(tmp, "model.vard"))).files.values()
        self.assertEqual(source.codes[0].message, "Not permitted")

    def test_an_enum_value_keeps_its_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(model_file(MODEL))
            (source,) = application.load(str(Path(tmp, "model.vard"))).files.values()
        self.assertEqual(
            [(v.name, v.label) for v in source.enums[0].values],
            [("open", "Open"), ("closed", "Closed")],
        )

    def test_as_gives_no_label(self):
        for old, new in (
            ('open,   label "Open"', 'open as "Open"'),
            ('fee: Money?, label "Fee"', 'fee as "Fee": Money?'),
            ("let open_orders(s: Status), label", "let open_orders(s: Status) as"),
            (
                'denied     blocked, label "Not permitted"',
                'denied  blocked  "Not permitted"',
            ),
        ):
            with self.subTest(new=new):
                self.assertProblem(
                    self.change(old, new, "model.vard"), "unsupported or invalid syntax"
                )

    def test_a_line_takes_its_label_as_a_slot(self):
        screens = SCREENS.replace('total, label "Total"', 'total as "Total"')
        self.assertNotEqual(screens, SCREENS)
        files = edited(**{"kit.vard": KIT, "screens.vard": screens})
        self.assertProblem(files, "element field takes one main value", "screens.vard")


FIELDS = """\
describe Screens as Kit from "kit.vard"

describe Data:
    host statuses: list[Status]
    host current: Order

input NotePatch: partial Order[note]

table OrderTable:
    rows: orders
    columns:
        id, label "Number"
        status, label (if row.status == "open" then Status.open else Status.closed)
        total, label order_total "Amount"
        fee, label Order.fee
    search: status
    order: [updated_at desc, id]
    on_row: notify open_orders

form EditOrder(id: int):
    input: OrderPatch
    field status, help "Open or closed"
    field total:
        help: if id > 0 then "Positive" else order_total
        writes: if id > 0 then total else status
    clear_when_empty: [status, every field of OrderPatch, decimal fields of OrderPatch]
    sends: update_order(id, draft)
    on refused negative: notify negative.message
    on success: notify "Saved"

picker OrderPicker:
    status, label "Status", options statuses
    order, label OrderPicker.status, options open_orders(status)
"""


class FieldsAndLabels(ApplicationTest):
    """A `data_ref` value, a list of fields, and a sort key name fields of the subject;
    a label names an id, gives an id its text, or reads a value of type label, and
    each id has at most one text (docs/language-reference.md §5, §7)."""

    def fields(self, old: str = "", new: str = "") -> dict[str, str]:
        if old:
            self.assertEqual(FIELDS.count(old), 1, old)
        text = FIELDS.replace(old, new) if old else FIELDS
        return edited(**{"kit.vard": KIT, "fields.vard": text})

    def assertCases(self, cases):
        for old, new, fragment in cases:
            with self.subTest(new=new):
                self.assertProblem(self.fields(old, new), fragment, "fields.vard")

    def assertCleanCases(self, cases):
        for old, new in cases:
            with self.subTest(new=new):
                self.assertClean(self.fields(old, new), "fields.vard")

    def test_fields_are_clean(self):
        self.assertClean(self.fields(), "fields.vard")

    def test_a_data_ref_names_a_field_of_the_subject(self):
        self.assertCases(
            [
                ("search: status", "search: statu", "Order has no field statu"),
                (
                    "search: status",
                    "search: row.status",
                    "slot by takes the name of a field of the subject",
                ),
                (
                    "else status\n",
                    "else statuss\n",
                    "OrderPatch has no field statuss",
                ),
                (
                    "writes: if id > 0",
                    "writes: if id",
                    "a condition must be bool, not number",
                ),
                (
                    "    on success: notify",
                    "    field note, writes note\n    on success: notify",
                    "OrderPatch has no field note",
                ),
            ]
        )

    def test_a_list_of_fields(self):
        self.assertCases(
            [
                (
                    "every field of OrderPatch,",
                    "every field of Order,",
                    "Order is not an input",
                ),
                (
                    "every field of OrderPatch,",
                    "every field of NotePatch,",
                    "OrderPatch has no field note of NotePatch",
                ),
                (
                    "decimal fields of OrderPatch",
                    "money fields of OrderPatch",
                    "money is not a core type",
                ),
                (
                    "every field of OrderPatch,",
                    "each field of OrderPatch,",
                    "slot clear_when_empty takes a field name, `every field of INPUT`",
                ),
            ]
        )
        self.assertCleanCases([("decimal fields of", "text and decimal fields of")])

    def test_a_sort_key_is_an_ordered_field(self):
        self.assertCases(
            [
                (
                    "order: [updated_at desc, id]",
                    "order: [updated_at down, id]",
                    "a sort key is a field name, followed by `desc` or nothing",
                ),
                (
                    "order: [updated_at desc, id]",
                    "order: [updated_at desc, idd]",
                    "Order has no field idd",
                ),
                (
                    "order: [updated_at desc, id]",
                    "order: terms",
                    "sort key terms is Order.terms; a sort key is a number",
                ),
            ]
        )
        self.assertCleanCases([("order: [updated_at desc, id]", "order: status desc")])

    def carrying(self, old: str, new: str) -> dict[str, str]:
        """The fields model with a value of Status that carries a field."""
        closed = 'closed, label "Closed"\n'
        self.assertEqual(MODEL.count(closed), 1)
        model = MODEL.replace(closed, closed[:-1] + ":\n        reason: text\n")
        self.assertEqual(FIELDS.count(old), 1, old)
        text = FIELDS.replace(old, new)
        return edited(model=model, **{"kit.vard": KIT, "fields.vard": text})

    def test_a_sort_key_is_no_enum_that_carries_fields(self):
        self.assertProblem(
            self.carrying("order: [updated_at desc, id]", "order: status desc"),
            "sort key status is Status; a sort key is a number",
            "fields.vard",
        )

    def test_an_element_reads_a_field_of_an_enum_value_without_a_test(self):
        files = self.carrying(
            'field status, help "Open or closed"', "field status, help status.reason"
        )
        self.assertNotIn("needs a test first", " ".join(problems(files, "fields.vard")))

    def test_an_element_knows_no_sort_for_a_field_of_several_values(self):
        for first, second in (("bool", "text"), ("text", "bool")):
            with self.subTest(first=first):
                model = MODEL.replace(
                    '    open,   label "Open"\n',
                    f'    open, label "Open":\n        reason: {first}\n',
                ).replace(
                    '    closed, label "Closed"\n',
                    f'    closed, label "Closed":\n        reason: {second}\n',
                )
                self.assertEqual(model.count("reason:"), 2)
                text = FIELDS.replace(
                    'field status, help "Open or closed"',
                    "field status, read_only status.reason",
                )
                files = edited(model=model, **{"kit.vard": KIT, "fields.vard": text})
                found = problems(files, "fields.vard")
                self.assertFalse(
                    [p for p in found if "read_only" in p or "slot" in p], found
                )

    def test_a_qualified_id_names_what_it_qualifies(self):
        self.assertCases(
            [
                ("label Order.fee", "label Order.fees", "Order has no field fees"),
                (
                    "then Status.open",
                    "then Status.opened",
                    "Status has no value opened",
                ),
                (
                    "label OrderPicker.status",
                    "label OrderPicker.stat",
                    "OrderPicker declares no stat",
                ),
                (
                    "label Order.fee",
                    "label OrderPatch.fee",
                    "OrderPatch.fee is no label id: OrderPatch is not an enum",
                ),
                (
                    "label Order.fee",
                    "label Orders.fee",
                    "`Orders` is not in scope, and Orders.fee is no label id",
                ),
                (
                    "notify negative.message",
                    "notify negative.text",
                    "negative is a code; its label is negative.message",
                ),
            ]
        )

    def test_a_label_reads_values_of_type_label(self):
        self.assertCases(
            [
                ("then Status.open", "then 3", "slot label is label, not number"),
                (
                    'help "Open or closed"',
                    "help draft.status",
                    "slot help is label, not Status",
                ),
                (
                    'notify "Saved"',
                    "notify draft.status",
                    "parameter message of notify is label, not Status",
                ),
                (
                    'label "Number"',
                    'label row.id "Number"',
                    "a text follows an id, not the value row.id",
                ),
                (
                    'label "Number"',
                    'label current.fee "Number"',
                    "a text follows an id, not the value current.fee",
                ),
                (
                    "on_row: notify open_orders",
                    "on_row: notify open_orders now",
                    "notify takes one value; a word follows it",
                ),
            ]
        )
        # A bare name is an id, even one that names nothing else.
        self.assertCleanCases([('notify "Saved"', "notify order_saved")])

    def test_a_text_with_insertions_is_a_label_without_an_id(self):
        self.assertCleanCases(
            [
                ('notify "Saved"', 'notify "Saved as {draft.status}"'),
                ('help "Open or closed"', 'help "Open or {draft.status}"'),
                ('label "Number"', 'label "Number {row.id}"'),
            ]
        )
        # An id's text is a text without insertions.
        self.assertCases(
            [
                (
                    'label "Number"',
                    'label order_number "Number {row.id}"',
                    (
                        "slot label takes a label: an id, an id and its text, a text, or "
                        "`if`"
                    ),
                ),
            ]
        )

    def test_an_id_has_at_most_one_text(self):
        self.assertCases(
            [
                (
                    "fee, label Order.fee",
                    'fee, label "Charge"',
                    "label Order.fee already has a text, on line 22 of model.vard",
                ),
                (
                    "fee, label Order.fee",
                    'row.fee, label "Charge"',
                    "label Order.fee already has a text",
                ),
                (
                    "status, label (if",
                    'status, label Status.open "Opened"\n        status, label (if',
                    "label Status.open already has a text",
                ),
                (
                    'id, label "Number"',
                    'open_orders(status), label "Open"',
                    "label open_orders already has a text",
                ),
                (
                    'id, label "Number"',
                    'id, label order_total "Number"',
                    "label order_total already has a text, on line 12",
                ),
                (
                    "label OrderPicker.status,",
                    'label OrderPicker.status "Again",',
                    "label OrderPicker.status already has a text",
                ),
                (
                    "fee, label Order.fee",
                    'current.fee, label "Charge"',
                    "label Order.fee already has a text",
                ),
                (
                    "    field status, help",
                    '    field orders[id].fee, label "Charge"\n    field status, help',
                    "label Order.fee already has a text",
                ),
                (
                    "on_row: notify open_orders",
                    'on_row: notify Status.open "Again"',
                    "label Status.open already has a text",
                ),
            ]
        )
        self.assertCleanCases(
            [("on_row: notify open_orders", 'on_row: notify order_opened "Opened"')]
        )

    def test_two_lines_give_an_id_the_same_text(self):
        self.assertCleanCases(
            [
                ("fee, label Order.fee", 'fee, label "Fee"'),
                (
                    "status, label (if",
                    'status, label Status.open "Open"\n        status, label (if',
                ),
                ('id, label "Number"', 'open_orders(status), label "Open orders"'),
            ]
        )

    def test_a_text_alone_keeps_the_line_id_only_in_the_label_slot(self):
        self.assertCleanCases(
            [
                ("fee, label Order.fee", 'fee, help "Charged once"'),
                (
                    "fee, label Order.fee",
                    'fee, label (if row.status == "open" then "Fee" else "Charge")',
                ),
            ]
        )

    def test_an_effect_reads_a_label_argument_as_a_label(self):
        files = self.change(
            "    action log(o: Order)\n",
            "    action log(o: Order)\n    action note(message: label)\n",
        )
        files["actions.vard"] = files["actions.vard"].replace(
            '        log(order) when order.status == "open"\n',
            '        log(order) when order.status == "open"\n        note(order_updated)\n',
        )
        self.assertClean(files)


OUTCOMES = """\
describe Screens as Kit from "kit.vard"

contract shop
    actors: staff, intern is staff
    default deny: denied
    events: update_order, create_order, delete_order, close_order, cap_order

codes:
    unrelated                       blocked
    too_big                         blocked
    open_orders(orders: set[Order])  blocked

input Limit: partial Order[total]
    where total:
        value < 1000  else too_big

event close_order(id: int) by staff:
    let:
        open = {o in before.orders where o.status == "open"}
    requires:
        count(open) == 0  else open_orders(open)
    ensures:
        after.orders == before.orders

event cap_order(id: int, limit: Limit) by staff:
    ensures:
        after.orders == before.orders

form EditOrder(id: int):
    input: OrderPatch
    enabled: actor may update_order and not update_order(id, draft) contributes negative
    field status:
        disabled: update_order(id, OrderPatch(status: "closed")) contributes missing
    sends: if id > 0 then update_order(id, draft) else close_order(id)
    on refused open_orders(open_ones):
        notify "Close them first" when count(open_ones) > 1
        resend with (id: 2)
    on refused denied: notify "Not allowed"
    on success: notify "Saved"

form CapOrder(id: int):
    input: Limit
    enabled: create_order(3) admitted
    field total
    sends: cap_order(id, draft)
    on refused too_big: notify "Too big"
"""


class Outcomes(ApplicationTest):
    """`on refused CODE` names a code that the element's events can report and binds
    its witnesses, and `resend` stands inside `on refused` (docs/language-reference.md
    §8.5)."""

    def outcomes(self, *pairs: tuple[str, str]) -> dict[str, str]:
        text = OUTCOMES
        for old, new in pairs:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        return edited(
            actions=LISTED_ELSEWHERE, **{"kit.vard": KIT, "outcomes.vard": text}
        )

    def assertCases(self, cases):
        for old, new, fragment in cases:
            with self.subTest(new=new):
                files = self.outcomes((old, new))
                self.assertProblem(files, fragment, "outcomes.vard")

    def test_outcomes_are_clean(self):
        self.assertClean(self.outcomes(), "outcomes.vard")

    def test_on_refused_names_a_code_an_event_can_report(self):
        self.assertCases(
            [
                (
                    "on refused open_orders(open_ones):",
                    "on refused unrelated:",
                    "none of update_order, close_order can report unrelated",
                ),
                (
                    "on refused too_big:",
                    "on refused missing:",
                    "cap_order cannot report missing",
                ),
                ("on refused too_big:", "on refused gone:", "undeclared code gone"),
            ]
        )

    def test_on_refused_binds_the_arguments_of_its_code(self):
        self.assertCases(
            [
                (
                    "on refused open_orders(open_ones):",
                    "on refused open_orders(open_ones, more):",
                    "open_orders has 1 parameter; `on refused` binds 2",
                ),
                (
                    "on refused open_orders(open_ones):",
                    "on refused negative(open_ones):",
                    "negative has 0 parameters; `on refused` binds 1",
                ),
                (
                    "when count(open_ones) > 1",
                    "when open_ones",
                    "a condition must be bool, not set[Order]",
                ),
            ]
        )

    def test_a_clause_follows_the_element_s_own_sends(self):
        self.assertCases(
            [
                (
                    '    on success: notify "Saved"',
                    '    section "Done":\n        on success: notify "Saved"',
                    "`on success` follows the outcome of sends; section sends no event",
                )
            ]
        )

    def test_resend_changes_parameters_of_the_refused_event(self):
        self.assertCases(
            [
                (
                    "resend with (id: 2)",
                    "resend with (ids: 2)",
                    "close_order has no parameter ids",
                ),
                (
                    "resend with (id: 2)",
                    'resend with (id: "two")',
                    "parameter id of close_order is number, not text",
                ),
                (
                    'on success: notify "Saved"',
                    "on success: resend",
                    "resend stands only inside `on refused`",
                ),
            ]
        )
        files = self.outcomes(
            (
                "sends: if id > 0 then update_order(id, draft) else close_order(id)",
                "sends: if id > 0 then create_order(3) else close_order(id)",
            ),
            ("on refused open_orders(open_ones):", "on refused:"),
            ("when count(open_ones) > 1", ""),
            ("resend with (id: 2)", "resend with (new_id: 2)"),
            ('    on refused denied: notify "Not allowed"\n', ""),
        )
        self.assertProblem(
            files,
            "create_order has no parameter new_id",
            "outcomes.vard",
        )

    def test_a_bare_clause_follows_events_with_unhandled_codes(self):
        # first reports first_bad and denied, both handled, so the bare clause follows
        # only second, whose parameter b it may resend.
        base = (
            "codes:\n    first_bad  blocked\n    second_bad blocked\n\n"
            "event first(a: int) by staff:\n    requires:\n"
            "        a > 0  else first_bad\n"
            "event second(b: int) by staff:\n    requires:\n"
            "        b > 0  else second_bad\n\n"
            "form F(go: bool):\n    input: OrderPatch\n    field status\n"
            "    sends: if go then first(1) else second(2)\n"
            '    on refused first_bad: notify "A"\n'
            '    on refused denied: notify "D"\n'
            "    on refused:\n        resend with (b: 1)\n"
        )
        head = (
            'describe Screens as Kit from "kit.vard"\n\n'
            "contract shop\n    actors: staff, intern is staff\n    default deny: denied\n"
            "    events: update_order, create_order, delete_order, first, second\n\n"
        )
        files = edited(
            actions=LISTED_ELSEWHERE, **{"kit.vard": KIT, "bare.vard": head + base}
        )
        self.assertClean(files, "bare.vard")
        files["bare.vard"] = files["bare.vard"].replace(
            '    on refused denied: notify "D"\n', ""
        )
        self.assertProblem(files, "first has no parameter b", "bare.vard")

    def test_a_parameter_s_codes_come_from_the_fields_it_keeps(self):
        self.assertCases(
            [
                (
                    "input Limit: partial Order[total]",
                    "input Limit: partial Order[status]",
                    "cap_order cannot report too_big",
                ),
            ]
        )
        files = self.outcomes(
            ("on refused too_big:", "on refused negative:"),
            (
                "input Limit: partial Order[total]",
                "input Limit: partial Order[status]",
            ),
            ("    where total:\n        value < 1000  else too_big\n", ""),
        )
        self.assertProblem(files, "cap_order cannot report negative", "outcomes.vard")

    def test_a_struct_parameter_s_rules_and_a_parameter_s_refinement_report_codes(self):
        struct = (
            "struct Cap:\n    most: int\n    requires:\n"
            "        most < 1000  else unrelated\n\n"
            "event cap_order(id: int, limit: Limit) by staff:"
        )
        files = self.outcomes(
            ("event cap_order(id: int, limit: Limit) by staff:", struct),
            ("on refused too_big:", "on refused unrelated:"),
        )
        self.assertProblem(files, "cap_order cannot report unrelated", "outcomes.vard")
        files = self.outcomes(
            ("event cap_order(id: int, limit: Limit) by staff:", struct),
            (
                "event cap_order(id: int, limit: Limit)",
                "event cap_order(id: int, limit: Limit, cap: Cap?)",
            ),
            ("sends: cap_order(id, draft)", "sends: cap_order(id, draft, absent)"),
            ("on refused too_big:", "on refused unrelated:"),
        )
        self.assertClean(files, "outcomes.vard")
        files = self.outcomes(
            (
                "event cap_order(id: int, limit: Limit)",
                "event cap_order(id: int where value > 0 else unrelated, limit: Limit)",
            ),
            ("on refused too_big:", "on refused unrelated:"),
        )
        self.assertClean(files, "outcomes.vard")

    def test_a_reference_to_a_code_supplies_its_parameters(self):
        self.assertCases(
            [
                (
                    "else open_orders(open)",
                    "else open_orders(id)",
                    "parameter orders of open_orders is set[Order], not number",
                ),
                (
                    "else open_orders(open)",
                    "else open_orders",
                    "open_orders takes 1 argument, not 0",
                ),
                (
                    "else open_orders(open)",
                    "else open_orders(open, id)",
                    "open_orders takes 1 argument, not 2",
                ),
            ]
        )

    def test_resend_keeps_decimal_places(self):
        self.assertCases(
            [
                (
                    "resend with (id: 2)",
                    "resend with (id: 1 / 2)",
                    "parameter id of close_order is int, but a division gives no fixed",
                )
            ]
        )

    def test_an_attempt_fits_a_one_line_slot_item(self):
        one_line = (
            '    field status:\n        disabled: update_order(id, OrderPatch(status: "closed")) contributes missing',
            "    field status, disabled(update_order(id, draft) contributes missing)",
        )
        self.assertClean(self.outcomes(one_line), "outcomes.vard")


class Lets(ApplicationTest):
    """`let` names a value at the top level, in an event, and first in an element."""

    VALUE = 'let open_count = count(open_orders("open"))\n'

    def test_a_value_is_read_without_parentheses(self):
        clean = edited(model=MODEL + self.VALUE)
        clean["actions.vard"] = clean["actions.vard"].replace(
            "        nonempty patch  else missing\n",
            "        nonempty patch  else missing\n        open_count >= 0  else missing\n",
        )
        self.assertClean(clean)
        called = edited(model=MODEL + self.VALUE)
        called["actions.vard"] = clean["actions.vard"].replace(
            "open_count >= 0", "open_count() >= 0"
        )
        self.assertProblem(
            called, "`open_count` takes no parameters: write `open_count`"
        )
        bare = edited(model=MODEL + self.VALUE)
        bare["actions.vard"] = clean["actions.vard"].replace(
            "open_count >= 0", "count(open_orders) >= 0"
        )
        self.assertProblem(
            bare, "`open_orders` takes parameters: call it as open_orders(...)"
        )

    def test_a_value_keeps_its_decimal_places(self):
        model = (
            MODEL.replace(
                "updated_at: timestamp\n",
                "updated_at: timestamp\n    rate: decimal(10, 2)\n",
            )
            + "let third = 1 / 3\n"
        )
        self.assertEqual(MODEL.count("updated_at: timestamp\n"), 1)
        files = edited(model=model)
        files["actions.vard"] = files["actions.vard"].replace(
            "            updated_at: now)\n",
            "            updated_at: now,\n            rate: third)\n",
        )
        self.assertProblem(
            files, "rate is decimal(10, 2), but a division gives no fixed number"
        )

    def test_a_let_does_not_take_a_built_in_name(self):
        for name in ("before", "count", "actor"):
            with self.subTest(name=name):
                self.assertProblem(
                    edited(model=MODEL + f"let {name} = 1\n"),
                    f"let {name} takes the name of a built-in",
                )

    def test_a_type_that_a_call_builds_does_not_take_a_built_in_name(self):
        # A call names the built-in first: `count(...)` beside an entity `count` read
        # the built-in in the check and the entity in the lowering.
        for declaration, problem in (
            ("entity count:\n    id: int identity\n", "entity count"),
            ("struct min:\n    a: int\n", "struct min"),
            ("input round: Order[status]\n", "input round"),
            ('enum contains:\n    a, label "A"\n', "enum contains"),
        ):
            with self.subTest(problem):
                self.assertProblem(
                    edited(model=MODEL + "\n" + declaration),
                    f"{problem} takes the name of a built-in",
                )

    def test_a_let_does_not_depend_on_itself(self):
        # The lowering writes a `let`'s body where a line reads it, so `vard check` ended
        # in a RecursionError for a cycle.
        for lets, problem in (
            ("let f(n: int) = f(n)\n", "let f depends on itself"),
            (
                "let f(n: int) = g(n)\nlet g(n: int) = f(n) + 1\n",
                "let f depends on itself through g",
            ),
            (
                "let f = g\nlet g = h\nlet h = f\n",
                "let f depends on itself through g, h",
            ),
            # A `let` that the file's description qualifies is the same `let`.
            ("let f(n: int) = Shop.f(n)\n", "let f depends on itself"),
            ("let f = Shop.f\n", "let f depends on itself"),
            # A call names a declaration, also where a parameter has the name of the
            # description; a filter's name holds for its condition, not its collection.
            ("let f(Shop: int) = Shop.f(Shop)\n", "let f depends on itself"),
            ("let f = {Shop in Shop.f where true}\n", "let f depends on itself"),
        ):
            with self.subTest(lets=lets):
                found = problems(edited(model=MODEL + lets))
                self.assertEqual(
                    [p for p in found if "depends on itself" in p], [problem]
                )

    def test_a_cycle_longer_than_the_recursion_limit_is_reported(self):
        # Inferring a type followed the cycle, so a long one ended in a RecursionError
        # before the cycle was found.
        size = sys.getrecursionlimit()
        lets = "".join(f"let f{i} = f{(i + 1) % size}\n" for i in range(size))
        found = problems(edited(model=MODEL + lets))
        cycles = [p for p in found if "depends on itself" in p]
        self.assertEqual(len(cycles), 1, cycles)
        self.assertTrue(cycles[0].startswith("let f0 depends on itself through f1, f2"))

    def test_a_let_that_reads_a_cycle_is_not_on_it(self):
        found = problems(
            edited(model=MODEL + "let f(n: int) = f(n)\nlet g(n: int) = f(n) + 1\n")
        )
        self.assertEqual(
            [p for p in found if "depends on itself" in p], ["let f depends on itself"]
        )

    def test_a_local_name_does_not_reuse_a_top_level_let(self):
        self.assertProblem(
            self.change(
                "        order = before.orders[id]\n",
                "        order = before.orders[id]\n        open_orders = order\n",
            ),
            "open_orders names a top-level `let`; a local name may not reuse it",
        )

    def screens(self, old: str, new: str) -> dict[str, str]:
        self.assertEqual(SCREENS.count(old), 1, old)
        return edited(**{"kit.vard": KIT, "screens.vard": SCREENS.replace(old, new)})

    def test_an_element_block_names_its_values_first(self):
        head = "form EditOrder(id: int):\n"
        self.assertClean(
            self.screens(head, head + "    let shown = id\n"), "screens.vard"
        )
        self.assertProblem(
            self.screens(
                "    input: OrderPatch\n", "    input: OrderPatch\n    let shown = id\n"
            ),
            "`let` comes first in a block, before its other lines",
            "screens.vard",
        )
        self.assertProblem(
            self.screens(head, head + "    let a = id\n    let:\n        b = id\n"),
            "several `let` lines or one `let:` block, not both",
            "screens.vard",
        )

    def test_let_is_a_core_word(self):
        for old, new in (
            ("    element section:\n", "    element let:\n"),
            ("        read_only: bool\n", "        let: bool\n"),
        ):
            with self.subTest(new=new):
                self.assertEqual(KIT.count(old), 1, old)
                files = edited(**{"kit.vard": KIT.replace(old, new)})
                self.assertProblem(
                    files,
                    "`let` is a core keyword; a described name cannot take it",
                    "kit.vard",
                )


TITLE = 'let open_orders(s: Status), label "Open orders" = {o in orders where o.status == s}'


class QuotedText(ApplicationTest):
    def title(self, text: str) -> dict[str, str]:
        return self.change(
            TITLE, f"{TITLE}\nlet title(o: Order) = {text}", "model.vard"
        )

    def test_a_hole_inserts_a_checked_value(self):
        self.assertClean(self.title('"Order {o.id} is {o.status}"'), "model.vard")
        self.assertProblem(
            self.title('"Order {o.nme}"'), "Order has no field nme", "model.vard"
        )

    def test_doubled_braces_write_a_brace(self):
        self.assertClean(self.title('"{{o.id}}"'), "model.vard")
        self.assertProblem(
            self.title('"{{o.id}} }"'), "a lone } in quoted text", "model.vard"
        )
        self.assertProblem(
            self.title('"{o.id"'), "an unclosed { in quoted text", "model.vard"
        )

    def test_a_value_of_a_description_leaves_the_sort_to_a_quoted_text_or_a_list(self):
        for action, call, problem in (
            (
                "take_ints(xs: list[int])",
                'take_ints(["hello", refusal.code])',
                "parameter xs of take_ints is list[number], not list[text]",
            ),
            (
                "check_bool(ok: bool)",
                'check_bool(some(x in ["hello", refusal.code] where x + 1 > 0))',
                "`+` needs numbers, not text",
            ),
            (
                "take_int(n: int)",
                'take_int(if true then "hello" else refusal.code)',
                "parameter n of take_int is number, not text",
            ),
            (
                "take_int(n: int)",
                "take_int(if true then [] else refusal.code)",
                "parameter n of take_int is number, not list",
            ),
        ):
            with self.subTest(call):
                source = f"describe UI\naction {action}\non refused: {call}\n"
                self.assertEqual(problems({"ui.vard": source}, "ui.vard"), [problem])

    def test_a_hole_may_hold_quoted_text(self):
        self.assertClean(
            self.title('"{if o.id > 0 then \\"yes\\" else \\"no\\"}"'), "model.vard"
        )
        self.assertClean(
            self.title('"{if o.id > 0 then \\"a}}\\" else \\"b\\"} done"'), "model.vard"
        )
        self.assertProblem(
            self.title('"{if o.id > 0 then \\"a}\\" else \\"b\\"}"'),
            "a lone } in quoted text",
            "model.vard",
        )

    def test_a_declaration_takes_constant_text(self):
        self.assertProblem(
            self.change('"Not permitted"', '"Not {permitted}"', "model.vard"),
            "{permitted} inserts a value only in an expression",
            "model.vard",
        )
        self.assertProblem(
            self.change('label "Open"', 'label "Open {unknown}"', "model.vard"),
            "{unknown} inserts a value only in an expression",
            "model.vard",
        )
        self.assertClean(
            self.change('"Not permitted"', '"Not {{permitted}}"', "model.vard"),
            "model.vard",
        )


WEB = """\
codes:
    taken  blocked, label "Already taken"

describe WebUI:
    > A web interface.
    on refused: notify refusal.message
    on refused taken: notify "Taken"
    on success: notify "Done"
    host now: timestamp
    action notify(message: label)
    element page:
        path: text
        content: list[element]  main
    element field:
        of: value  main
        label: label?
    element picker:
        steps: list[field]  main
"""

ADMIN = """\
describe AdminUI as WebUI from "web.vard":
    > Admin components.
    on refused: notify "Refused"
    element page as WebUI.page:
        > Editable.
        editable: bool
        exposes editing: bool
    element field as WebUI.field:
        hint: text?
    element badge:
        of: value  main
    action log(message: text)
"""

PAGES = """\
from "model.vard" import Order

describe Pages as AdminUI from "admin.vard"

page Home(o: Order):
    path: "/"
    editable: true
    badge o.status
    field o.total, hint "Total" when editing
    picker:
        field o.status, hint "Status"
        o.id, hint "Id"
"""


class Inheritance(ApplicationTest):
    def files(self, file: str = "", old: str = "", new: str = "") -> dict[str, str]:
        texts = {"web.vard": WEB, "admin.vard": ADMIN, "pages.vard": PAGES}
        if file:
            self.assertEqual(texts[file].count(old), 1, old)
            texts[file] = texts[file].replace(old, new)
        return edited(**texts)

    def test_child_has_its_base_words_and_its_own(self):
        self.assertClean(self.files(), "pages.vard")

    def test_specialized_slots_apply_where_a_line_names_no_kind(self):
        # The picker's steps are fields of WebUI, but a step line without a kind takes
        # the field that the file sees, AdminUI's, with its hint.
        self.assertProblem(
            self.files("pages.vard", 'o.id, hint "Id"', 'o.id, size "Id"'),
            "element field has no slot size",
            "pages.vard",
        )

    def test_base_alone_lacks_the_child_words(self):
        files = self.files(
            "pages.vard", 'as AdminUI from "admin.vard"', 'as WebUI from "web.vard"'
        )
        # Without AdminUI's page, `editable` is not a slot, so the line is an element.
        found = problems(files, "pages.vard")
        self.assertTrue(any("a line here names its element" in p for p in found), found)
        self.assertTrue(any("no slot hint" in p for p in found), found)

    def test_child_namespace_holds_inherited_words(self):
        files = self.files()
        files["touch.vard"] = (
            'describe Pages as Shop from "model.vard"\nfrom "admin.vard" import AdminUI\n\n'
            "contract touch\n    actors: staff\n    default deny: denied\n\n"
            "event touch(id: int) by staff:\n"
            "    requires:\n        exists before.orders[id]  else missing\n"
            "    ensures:\n"
            "        after.orders[id] == before.orders[id] with (updated_at: AdminUI.now)\n"
            '    effects:\n        AdminUI.log("touched")\n'
        )
        self.assertClean(files, "touch.vard")

    def test_qualified_kinds(self):
        # `from FILE import NAME` binds a description's name, so its element kinds read
        # NAME.kind: at the top of a file, on a line inside an element, and as the kind
        # of a declared element that a slot of a base kind holds.
        files = self.files()
        files["pages.vard"] = (
            'describe Pages as Shop from "model.vard"\nfrom "admin.vard" import AdminUI\n\n'
            "AdminUI.field StatusField(o: Order):\n"
            "    of: o.status\n\n"
            "AdminUI.page Home(o: Order):\n"
            '    path: "/"\n'
            "    editable: true\n"
            "    AdminUI.badge o.status\n"
            '    AdminUI.field o.total, hint "Total" when editing\n'
            "    AdminUI.picker:\n"
            "        StatusField(o)\n"
        )
        self.assertClean(files, "pages.vard")
        files["pages.vard"] = files["pages.vard"].replace(
            "AdminUI.page", "AdminUI.pager"
        )
        self.assertProblem(
            files, "AdminUI.pager is not a described element", "pages.vard"
        )
        unbound = self.files()
        unbound["pages.vard"] = PAGES.replace("page Home", "AdminUI.page Home")
        unbound["pages.vard"] = unbound["pages.vard"].replace(
            'as AdminUI from "admin.vard"', 'as WebUI from "web.vard"'
        )
        self.assertProblem(
            unbound, "AdminUI.page is not a described element", "pages.vard"
        )

    def test_qualified_kinds_keep_their_identity(self):
        # OtherUI's field shares a name with WebUI's but is another element, so a
        # picker of WebUI fields rejects it, inline and placed.
        files = self.files()
        files["other.vard"] = (
            "describe OtherUI:\n    element field:\n        of: value  main\n"
            "        size: int?\n"
        )
        head = (
            'describe Pages as Shop from "model.vard"\nfrom "admin.vard" import AdminUI\n'
            'from "other.vard" import OtherUI\n\n'
            "OtherUI.field Size(o: Order):\n    of: o.status\n\n"
            'AdminUI.page Home(o: Order):\n    path: "/"\n    AdminUI.picker:\n'
        )
        files["pages.vard"] = head + "        OtherUI.field o.status\n"
        self.assertProblem(files, "OtherUI.field is not WebUI.field here", "pages.vard")
        files["pages.vard"] = head + "        Size(o)\n"
        self.assertProblem(
            files, "Size is a OtherUI.field, not WebUI.field", "pages.vard"
        )
        files["pages.vard"] = head + '        AdminUI.field o.status, hint "Status"\n'
        self.assertClean(files, "pages.vard")

    def test_a_line_without_a_kind_takes_the_naming_description_word(self):
        # A step without a kind inside AdminUI.picker is AdminUI's field, with its hint,
        # though the file sees AdminUI only by name; a bare `field` that names another
        # description's element does not replace it.
        files = self.files()
        files["other.vard"] = (
            "describe OtherUI:\n    element field:\n        of: value  main\n"
        )
        files["pages.vard"] = (
            'describe Pages as Shop from "model.vard"\nfrom "admin.vard" import AdminUI\n\n'
            'AdminUI.page Home(o: Order):\n    path: "/"\n    AdminUI.picker:\n'
            '        o.status, hint "Status"\n'
        )
        self.assertClean(files, "pages.vard")
        files["pages.vard"] = (
            'describe Pages as Shop from "model.vard"\nfrom "other.vard" import field\nfrom "admin.vard" import AdminUI\n\n'
            'AdminUI.page Home(o: Order):\n    path: "/"\n    AdminUI.picker:\n'
            '        o.status, hint "Status"\n    field o.total\n'
        )
        self.assertClean(files, "pages.vard")

    def test_child_default_clause_replaces_the_base_clause_with_its_header(self):
        files = self.files()
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(model_file(text))
            model = application.load(str(Path(tmp, "admin.vard")))
            checker = application._Checker(model)
            checker.run()
            block = model.files[str(Path(tmp, "admin.vard"))].describes[0]
            words = checker.words[id(block)]
        clauses = [(r.outcome, r.code, r.actions[0].args[0]) for r in words.reactions]
        self.assertEqual(
            [(outcome, code) for outcome, code, _ in clauses],
            [("refused", "taken"), ("success", None), ("refused", None)],
        )
        self.assertIsInstance(clauses[-1][2], m.Str)

    def test_chain_of_bases(self):
        files = self.files()
        files["more.vard"] = (
            'describe MoreUI as AdminUI from "admin.vard":\n'
            "    element field as AdminUI.field:\n"
            "        wide: bool\n"
        )
        files["pages.vard"] = PAGES.replace(
            'as AdminUI from "admin.vard"', 'as MoreUI from "more.vard"'
        )
        files["pages.vard"] += '    field o.total, hint "Total", wide\n'
        self.assertClean(files, "pages.vard")
        files["more.vard"] = files["more.vard"].replace("AdminUI.field", "WebUI.field")
        self.assertProblem(
            files,
            "element field specializes an element of WebUI; the base of MoreUI is AdminUI",
            "pages.vard",
        )

    def test_rules_of_inheritance(self):
        cases = [
            (
                "element badge:",
                "element picker:",
                (
                    "WebUI declares picker; specialize it with "
                    "`element picker as WebUI.picker:`"
                ),
            ),
            ("hint: text?", "label: text?", "WebUI.field declares label"),
            ("hint: text?", "size: int", "make size optional or bool"),
            ("hint: text?", "hint: text?  main", "adds no main slot"),
            ("hint: text?", "hint: value?  subject", "adds no subject"),
            (
                "field as WebUI.field",
                "field as Other.field",
                (
                    "element field specializes an element of Other; the base of "
                    "AdminUI is WebUI"
                ),
            ),
            (
                "field as WebUI.field",
                "fld as WebUI.field",
                "keeps its element's name: `element field as WebUI.field:`",
            ),
            ("field as WebUI.field", "none as WebUI.none", "declares no element none"),
            ("action log(message: text)", "action notify(m: text)", "declares notify"),
            ("AdminUI as WebUI", "AdminUI as Nowhere", "Nowhere is not a description"),
            ("AdminUI as WebUI", "admin as WebUI", "capital letter, unlike admin"),
        ]
        for old, new, fragment in cases:
            with self.subTest(fragment):
                files = self.files("admin.vard", old, new)
                self.assertProblem(files, fragment, "admin.vard")

    def test_own_name_cannot_hide_an_inherited_word(self):
        files = self.files()
        files["admin.vard"] += "\nentity notify:\n    id: int identity\n"
        self.assertProblem(
            files, "notify is also a term that AdminUI takes from WebUI", "admin.vard"
        )

    SPECIALIZED = "element page as WebUI.page:\n    > A project page.\n    wide: bool\n"

    def imported_base(self, text: str, header: str) -> dict[str, str]:
        """A project file with its parent in the project and its words imported."""
        files = self.files()
        files["root.vard"] = "describe Root\n    > Root prose.\n"
        files["mod.vard"] = f'from "web.vard" import WebUI\n\n{header}\n\n{text}'
        return files

    def test_a_specialization_may_name_an_imported_description(self):
        for header in ('describe Mod as Root from "root.vard"', "describe Mod"):
            with self.subTest(header):
                files = self.imported_base(self.SPECIALIZED, header)
                self.assertClean(files, "mod.vard")

    def test_a_specialized_word_is_taken_by_a_child(self):
        files = self.imported_base(self.SPECIALIZED, "describe Mod")
        files["low.vard"] = (
            'describe Low as Mod from "mod.vard"\n\n'
            "element page as Mod.page:\n    > Lower.\n"
        )
        self.assertClean(files, "low.vard")

    def test_a_specialization_of_an_imported_description_keeps_the_rules(self):
        header = 'describe Mod as Root from "root.vard"'
        for text, fragment in (
            (
                "element page as WebUI.page:\n    size: int\n",
                "make size optional or bool",
            ),
            (
                "element other as WebUI.page:\n    wide: bool\n",
                "keeps its element's name",
            ),
            (
                "element none as WebUI.none:\n    wide: bool\n",
                "declares no element none",
            ),
            (
                "element page as Nowhere.page:\n    wide: bool\n",
                "the base of Mod is Root, and no import names Nowhere",
            ),
        ):
            with self.subTest(fragment):
                files = self.imported_base(text, header)
                self.assertProblem(files, fragment, "mod.vard")

    def test_a_parents_word_is_not_specialized_through_an_import(self):
        files = self.files()
        files["more.vard"] = (
            'from "web.vard" import WebUI\n\n'
            'describe More as AdminUI from "admin.vard"\n\n'
            "element field as WebUI.field:\n    wide: bool\n"
        )
        self.assertProblem(
            files,
            "AdminUI already holds field; specialize it with "
            "`element field as AdminUI.field:`",
            "more.vard",
        )

    def test_a_second_description_of_the_same_file_is_no_imported_base(self):
        files = {
            "one.vard": (
                "describe One\n\ndescribe Words:\n    element page:\n        x: bool\n\n"
                "describe Other:\n    element page as Words.page:\n        y: bool\n"
            )
        }
        self.assertProblem(files, "Other has no base for element page", "one.vard")

    def test_a_specialization_needs_a_base(self):
        files = self.files()
        files["plain.vard"] = (
            "describe Plain:\n    element c as WebUI.page:\n        x: bool\n"
        )
        self.assertIn(
            "Plain has no base for element c to specialize",
            problems(files, "plain.vard"),
        )

    def test_specialization_may_add_only_instructions(self):
        self.assertClean(
            self.files(
                "admin.vard",
                "    element badge:",
                "    element picker as WebUI.picker:\n        > Steps in a row.\n"
                "    element badge:",
            ),
            "pages.vard",
        )


class ProseRules(ApplicationTest):
    """`rule "ID":` blocks and the citations of application events (§1.6, §10)."""

    RULE = 'rule "CRM-PIPELINE":\n        > Each customer is in one of four stages.\n'
    EVENTS = (
        "codes:\n    denied  blocked\n\n"
        "contract crm\n    actors: user\n    default deny: denied\n"
        "    events: move\n\n"
    )

    def event(self, first_line: str = 'rule "CRM-PIPELINE"') -> str:
        return f"event move(id: int) by user:\n    {first_line}\n"

    def header(self, name: str = "Crm", parent: str = "") -> str:
        return f"describe {name}{parent}\n    > Prose.\n\n    {self.RULE}\n"

    def test_both_forms_of_a_description_hold_a_rule(self):
        for words in (self.header(), f"describe Crm:\n    {self.RULE}\n"):
            files = {"crm.vard": words + self.EVENTS + self.event()}
            self.assertClean(files, "crm.vard")

    def test_a_rule_stands_among_the_entries_of_a_block(self):
        block = (
            "describe Crm:\n    > Prose.\n\n    element box:\n        title: text main\n\n"
            f"    {self.RULE}\n    action go()\n"
        )
        self.assertClean({"crm.vard": block}, "crm.vard")

    def test_a_child_cites_a_rule_of_its_chain(self):
        files = {
            "top.vard": self.header("Top"),
            "mid.vard": 'describe Mid as Top from "top.vard"\n',
            "low.vard": 'describe Low as Mid from "mid.vard"\n\n'
            + self.EVENTS
            + self.event(),
        }
        self.assertClean(files, "low.vard")

    def test_a_file_cites_a_rule_of_an_imported_description(self):
        for words, name in (
            (self.header(), "Crm"),
            # A parent's rule, and the rule of the first description that holds a second.
            (self.header("Top") + "describe Crm:\n    > Prose.\n", "Crm"),
        ):
            files = {
                "crm.vard": words,
                "app.vard": f'from "crm.vard" import {name}\n\ndescribe App\n\n'
                + self.EVENTS
                + self.event(),
            }
            self.assertClean(files, "app.vard")

    def test_an_imported_event_cites_in_its_own_file(self):
        files = {
            "crm.vard": self.header(),
            "events.vard": 'describe Events as Crm from "crm.vard"\n\n' + self.event(),
            "app.vard": 'from "events.vard" import move\n\ndescribe App\n\n'
            + self.EVENTS,
        }
        self.assertClean(files, "app.vard")

    def test_an_imported_event_cannot_cite_an_id_its_file_declares_twice(self):
        files = {
            "crm.vard": f"describe Crm:\n    {self.RULE}\n    {self.RULE}\n",
            "events.vard": 'describe Events as Crm from "crm.vard"\n\n' + self.event(),
            "app.vard": 'from "events.vard" import move\n\ndescribe App\n\n'
            + self.EVENTS,
        }
        found = [
            (Path(d.file).name, d.line)
            for d in diagnostics(files, "app.vard")
            if "declares twice" in d.message
        ]
        self.assertEqual(found, [("events.vard", 4)])

    HQ = (
        'describe HQ\n    rule "PROC-05":\n        > Fifth.\n\n'
        '    rule "PROC-06":\n        > Sixth.\n'
    )

    def cites_proc(self, imports: str) -> dict[str, str]:
        return {
            "hq.vard": self.HQ,
            "app.vard": f"{imports}\n\ndescribe App\n\n"
            + self.EVENTS
            + self.event('rule "PROC-05"'),
        }

    def test_a_file_cites_a_rule_that_it_imports(self):
        self.assertClean(
            self.cites_proc('from "hq.vard" import rule "PROC-05"'), "app.vard"
        )

    def test_importing_one_rule_does_not_bring_another(self):
        self.assertProblem(
            self.cites_proc('from "hq.vard" import rule "PROC-06"'),
            'move cites rule "PROC-05", which is no rule of the specification',
            "app.vard",
        )

    def test_an_import_may_mix_names_and_rules(self):
        files = {
            "hq.vard": self.HQ + "\nlet n = 1\n",
            "app.vard": 'from "hq.vard" import n, rule "PROC-05"\n\ndescribe App\n\n'
            "let m = n\n",
        }
        self.assertClean(files, "app.vard")

    def test_an_imported_rule_must_be_one_rule_of_the_file(self):
        twice = f"describe HQ:\n    {self.RULE}\n    {self.RULE}\n"
        for name, target, rule_id, fragment in (
            ("unknown", self.HQ, "PROC-99", 'hq.vard has no rule "PROC-99"'),
            ("invalid", self.HQ, "proc", "invalid rule ID 'proc'"),
            (
                "twice",
                twice,
                "CRM-PIPELINE",
                'hq.vard declares rule "CRM-PIPELINE" twice',
            ),
        ):
            with self.subTest(name):
                files = {
                    "hq.vard": target,
                    "app.vard": f'from "hq.vard" import rule "{rule_id}"\n\ndescribe App\n',
                }
                self.assertProblem(files, fragment, "app.vard")

    def test_an_imported_rule_is_found_through_the_files_chain(self):
        files = {
            "hq.vard": self.HQ,
            "more.vard": 'describe More as HQ from "hq.vard"\n',
            "app.vard": 'from "more.vard" import rule "PROC-05"\n\ndescribe App\n',
        }
        self.assertClean(files, "app.vard")

    def test_an_imported_rule_counts_as_a_declaration(self):
        files = {
            "hq.vard": self.HQ,
            "app.vard": 'from "hq.vard" import rule "PROC-05"\n\ndescribe App\n'
            '    rule "PROC-05":\n        > Mine.\n',
        }
        self.assertProblem(files, 'rule "PROC-05" is declared twice', "app.vard")

    def test_a_citation_of_an_unknown_id_is_a_problem(self):
        files = {
            "crm.vard": self.header() + self.EVENTS + self.event('rule "CRM-OTHER"')
        }
        self.assertProblem(
            files,
            'move cites rule "CRM-OTHER", which is no rule of the specification',
            "crm.vard",
        )

    def test_a_word_brings_the_rules_of_its_description(self):
        words = (
            "describe Words:\n    element page:\n        title: text main\n\n"
            f"    {self.RULE}\n"
        )
        files = {
            "words.vard": words,
            "app.vard": 'from "words.vard" import page\n\ndescribe App\n\n'
            + self.EVENTS
            + self.event()
            + '\npage Home:\n    title: "Home"\n',
        }
        self.assertClean(files, "app.vard")

    def test_a_nested_import_brings_a_rule(self):
        files = {
            "crm.vard": self.header(),
            "policies.vard": 'from "crm.vard" import Crm\n\ndescribe Policies\n',
            "app.vard": 'from "policies.vard" import Policies\n\ndescribe App\n\n'
            + self.EVENTS
            + self.event(),
        }
        self.assertClean(files, "app.vard")

    def test_a_rule_of_a_description_that_an_entity_does_not_bring_cannot_be_cited(
        self,
    ):
        files = {
            "crm.vard": self.header() + "let n = 1\n",
            "app.vard": 'from "crm.vard" import n\n\ndescribe App\n\nlet m = n\n\n'
            + self.EVENTS
            + self.event(),
        }
        self.assertProblem(files, "which is no rule of the specification", "app.vard")

    def test_a_rule_that_an_imported_event_cites_counts_as_a_declaration(self):
        files = {
            "crm.vard": self.header(),
            "events.vard": 'describe Events as Crm from "crm.vard"\n\n' + self.event(),
            "app.vard": 'from "events.vard" import move\n\ndescribe App\n'
            f"    {self.RULE}\n" + self.EVENTS,
        }
        self.assertProblem(files, 'rule "CRM-PIPELINE" is declared twice', "app.vard")

    def test_an_id_declared_twice_is_a_problem(self):
        twice = {
            "in one description": {
                "crm.vard": f"describe Crm:\n    {self.RULE}\n    {self.RULE}\n"
            },
            "in two descriptions of a file": {
                "crm.vard": self.header() + f"describe More:\n    {self.RULE}\n"
            },
            "across a chain": {
                "top.vard": self.header("Top"),
                "crm.vard": self.header("Crm", ' as Top from "top.vard"'),
            },
            "in an imported description": {
                "other.vard": self.header("Other"),
                "crm.vard": 'from "other.vard" import Other\n\n' + self.header(),
            },
            "through a nested import": {
                "deep.vard": self.header("Deep"),
                "other.vard": 'from "deep.vard" import Deep\n\ndescribe Other\n',
                "crm.vard": 'from "other.vard" import Other\n\n' + self.header(),
            },
        }
        for name, files in twice.items():
            with self.subTest(name):
                self.assertProblem(
                    files, 'rule "CRM-PIPELINE" is declared twice', "crm.vard"
                )

    def test_a_duplicate_is_reported_at_the_later_declaration(self):
        files = {
            "top.vard": self.header("Top"),
            "crm.vard": self.header("Crm", ' as Top from "top.vard"'),
        }
        found = [d for d in diagnostics(files, "crm.vard") if "twice" in d.message]
        self.assertEqual(
            [(Path(d.file).name, d.line) for d in found], [("crm.vard", 4)]
        )
        self.assertIn("first at", found[0].message)
        self.assertIn("top.vard:4", found[0].message)

    def test_one_declaration_reached_twice_is_no_duplicate(self):
        files = {
            "top.vard": self.header("Top"),
            "crm.vard": 'describe Crm as Top from "top.vard"\n',
            "other.vard": 'describe Other as Top from "top.vard"\n',
            "app.vard": (
                'from "crm.vard" import Crm\nfrom "other.vard" import Other\n'
                'from "top.vard" import Top\n\ndescribe App\n'
            ),
        }
        self.assertClean(files, "app.vard")

    def test_an_id_follows_the_label_pattern(self):
        for rule_id in ("crm-pipeline", "CRM", "CRM-", "CRM_PIPELINE"):
            with self.subTest(rule_id):
                block = f'describe Crm:\n    rule "{rule_id}":\n        > Text.\n'
                self.assertProblem(
                    {"crm.vard": block}, f"invalid rule ID {rule_id!r}", "crm.vard"
                )
                cited = self.header() + self.EVENTS + self.event(f'rule "{rule_id}"')
                self.assertProblem(
                    {"crm.vard": cited}, f"invalid rule ID {rule_id!r}", "crm.vard"
                )

    def test_a_citation_comes_first_and_a_rule_stands_under_a_description(self):
        for name, text, fragment in (
            (
                "after prose",
                self.header()
                + self.EVENTS
                + 'event move(id: int) by user:\n    > Prose.\n    rule "CRM-PIPELINE"\n',
                "rule label must be the first body line",
            ),
            (
                "at the top of a file",
                f"describe Crm\n\n{self.RULE}".replace("\n        >", "\n    >"),
                "stands under `describe` and holds `>` lines",
            ),
            (
                "with no prose",
                'describe Crm\n    rule "CRM-PIPELINE":\n\nlet x = 1\n',
                "stands under `describe` and holds `>` lines",
            ),
            (
                "with a colon in an event",
                self.header() + self.EVENTS + self.event('rule "CRM-PIPELINE":'),
                "stands under `describe` and holds `>` lines",
            ),
            (
                "with requires under it",
                (
                    'describe Crm\n    rule "CRM-PIPELINE":\n        > Text.\n'
                    "        requires:\n            1 == 1  else x\n"
                ),
                "requires",
            ),
        ):
            with self.subTest(name):
                self.assertProblem({"crm.vard": text}, fragment, "crm.vard")


class Parsing(unittest.TestCase):
    def test_application_syntax_in_a_contract_is_reported(self):
        from vard.check import check
        from vard.parse import parse_text

        text = (
            "```contract\ncontract c\n    actors: a\n    default deny: no\n    missing citation: no\n\n"
            "codes:\n    no  blocked\n\nentity Thing:\n    size: int\n\nevents:\n    go(Thing)\n\n"
            "event go(t) by a:\n    requires:\n        t.size + 1 > 2 else no\n```\n"
        )
        messages = [d.message for d in check(parse_text(text, "c.md")).diagnostics]
        self.assertIn(
            "arithmetic belongs to application models, not contracts", messages
        )
        text = text.replace("t.size + 1 > 2", "t.size > 1.5")
        messages = [d.message for d in check(parse_text(text, "c.md")).diagnostics]
        self.assertIn(
            "a decimal number belongs to application models, not contracts", messages
        )

    def test_instructions_and_labels_are_kept_out_of_the_rules(self):
        from vard.parse import parse_model_file

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(model_file(MODEL))
            source = parse_model_file(str(Path(tmp, "model.vard")))
        fields = {f.name: f for f in source.shapes[0].fields}
        self.assertEqual(fields["fee"].label, "Fee")
        self.assertIsNone(fields["total"].label)
        self.assertEqual(source.defines[0].label, "Open orders")
        self.assertEqual(source.defines[0].name, "open_orders")

    def test_a_template_keeps_its_pieces_and_parts(self):
        from vard import model as m
        from vard.parse import parse_model_file

        text = MODEL + 'let t(o: Order) = "{{a}} {o.id}, {o.status}"\n'
        text += 'let p = "plain {{x}}"\n'
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(model_file(text))
            source = parse_model_file(str(Path(tmp, "model.vard")))
        defines = {d.name: d.expr for d in source.defines}
        template = defines["t"]
        assert isinstance(template, m.Template)
        self.assertEqual(template.pieces, ("{a} ", ", ", ""))
        self.assertEqual(len(template.parts), 2)
        plain = defines["p"]
        assert isinstance(plain, m.Str)
        self.assertEqual(plain.value, "plain {x}")

    def test_response_fields_and_subjects_are_kept(self):
        from vard.parse import parse_model_file

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(model_file(MODEL))
            Path(tmp, "actions.vard").write_text(model_file(ACTIONS))
            Path(tmp, "ui.vard").write_text(model_file(UI))
            actions = parse_model_file(str(Path(tmp, "actions.vard")))
            ui = parse_model_file(str(Path(tmp, "ui.vard")))
        events = {e.name: e for e in actions.events}
        self.assertEqual([r.name for r in events["create_order"].returns], ["new_id"])
        self.assertEqual([n for n, _ in events["create_order"].params], ["total"])
        self.assertEqual(events["update_order"].returns, ())
        slots = {s.name: s for s in ui.describes[1].elements[1].slots}
        self.assertTrue(slots["rows"].subject)
        self.assertTrue(slots["by"].main)
        self.assertFalse(slots["by"].subject)

    def parsed(self, text: str):
        from vard.parse import parse_model_file

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "model.vard").write_text(text)
            return parse_model_file(str(Path(tmp, "model.vard")))

    def test_a_keyword_that_the_block_cannot_take_reads_as_a_name(self):
        # The parser state after a `>` line, or after the block of `>` lines under a
        # field, is one state for every block, and its keywords once leaked into
        # the names that may follow it.
        source = self.parsed(
            "describe Words\n\n"
            "entity Tab:\n    > A tab.\n    on: int identity\n"
            "    when: text\n        > When it opens.\n    host: text\n\n"
            "describe UI:\n    element tabs:\n        > Tabs.\n        default: text\n"
            "        where: text\n"
        )
        fields = [f.name for f in source.shapes[0].fields]
        self.assertEqual(fields, ["on", "when", "host"])
        slots = [s.name for s in source.describes[1].elements[0].slots]
        self.assertEqual(slots, ["default", "where"])

    def test_a_keyword_that_the_block_takes_stays_a_keyword(self):
        source = self.parsed(
            "describe Words\n\nentity Tab:\n    > A tab.\n    id: int identity\n"
            "    group extra:\n        note: text?\n"
        )
        self.assertEqual([g.name for g in source.shapes[0].groups], ["extra"])


if __name__ == "__main__":
    unittest.main()
