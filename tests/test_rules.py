"""The rules of descriptions and the standard facts they read (docs/language-reference.md
§9)."""

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from fixtures import model_file
from test_application import ACTIONS, MODEL, SHOP

from vard import application, findings, rule_evaluator
from vard.cli import main
from vard.parse import CompileError

WEB = """\
describe WebUI:
    rule codes:
        both_empty_behaviors, label "A field is in both clear_when_empty and skip_when_empty"
    element page:
        content: list[element]  main
    element link:
        title: text  main
        to: page  reference
    element confirm:
        title: text  main
    action open(target: page or form)
    action ask(question: confirm)
    element section:
        content: list[element]  main
    element field:
        of: value  main
        writes: data_ref?
    element form:
        input: list[input]
        values: value?
        sends: event
        clear_when_empty: list[data_ref]?
        skip_when_empty: list[data_ref]?
        content: list[element]  main
        exposes draft: partial input  subject
        requires:
            all f in clear_when_empty:
                f not in skip_when_empty
            else both_empty_behaviors
"""

ADMIN = """\
describe AdminUI as WebUI from "web.vard":
    rule codes:
        review_needs_values
        review_needs_editor, label "A field that the form reviews has no editor in it"
    element form as WebUI.form:
        review_changes: list[data_ref]?
        requires:
            when nonempty review_changes:
                exists values else review_needs_values
            all f in review_changes:
                some(e: field where e.writes == f or (missing e.writes and e.of == f))
            else review_needs_editor
"""

OPS = """\
describe OpsUI as AdminUI from "admin.vard":
    element form as AdminUI.form:
        audited: bool
"""

SCREENS = """\
from "actions.vard" import update_order, OrderPatch

describe Screens as AdminUI from "admin.vard"

page Orders:
    section:
        EditOrder(1)

form EditOrder(id: int):
    input: OrderPatch
    field status
    field total:
        writes: if id > 0 then total else status
    clear_when_empty: [status, decimal fields of OrderPatch]
    skip_when_empty: every field of OrderPatch
    sends: update_order(id, draft)
"""

PLACES = """\
from "actions.vard" import update_order, OrderPatch

describe Screens as AdminUI from "admin.vard"

page Orders:
    link "Edit", to Editor
    link "Help":
        to:
            section:
                EditOrder(3)
    EditOrder(1)

page Editor:
    EditOrder(2)

form EditOrder(id: int):
    input: OrderPatch
    field status
    sends: update_order(id, draft)
    on success:
        open Orders
        ask:
            title: "Saved"
"""

REVIEW = """\
from "actions.vard" import update_order, OrderPatch
from "model.vard" import Order

describe Screens as AdminUI from "admin.vard"

form ReviewOrder(o: Order):
    input: OrderPatch
    values: o
    field status
    review_changes: [status]
    sends: update_order(o.id, draft)
"""


# A description with rules of its own, and pages that keep them.
PAGES_UI = """\
describe UI:
    rule codes:
        duplicate_path, label "Two pages have the same path"
        duplicate_title
        no_pages
    requires:
        all p: page:
            not some(q: page where q != p and q.path == p.path)
        else duplicate_path
        all p: page where exists p.title:
            not some(q: page where q != p and q.title == p.title)
        else duplicate_title
        some(p: page) else no_pages
    element page:
        path: text
        title: text?
        content: list[element]  main
"""

PAGES = """\
describe Pages as UI from "ui.vard"

page Orders:
    path: "/orders"
    content: []

page Order(id: int):
    path: "/orders/{id}"
    content: []

page NewOrder:
    path: "/orders/new"
    content: []
"""


def analyzed(
    test: unittest.TestCase, screens: str, entry: str = "screens.vard", **more
):
    """The model, diagnostics, and checker of a model with the shop model and these
    descriptions, checked from entry, in a folder that the test removes when it ends."""
    files = {
        "model.vard": MODEL,
        "actions.vard": ACTIONS,
        "web.vard": WEB,
        "admin.vard": ADMIN,
        "screens.vard": screens,
        **more,
    }
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp)
    for name, text in files.items():
        Path(tmp, name).write_text(model_file(text))
    model = application.load(str(Path(tmp, entry)))
    diagnostics, checker = application.analyze(model)
    return model, diagnostics, checker


def line_of(text: str, fragment: str) -> int:
    return next(i for i, x in enumerate(text.splitlines(), 1) if fragment in x)


def changed(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


class Facts(unittest.TestCase):
    def setUp(self):
        _, diagnostics, checker = analyzed(self, SCREENS)
        self.assertEqual([str(d) for d in diagnostics], [])
        self.facts = checker.facts
        self.at = {(k, line): e for e, k, line in self.facts.element}

    def element(self, kind: str, fragment: str) -> int:
        return self.at[(kind, line_of(SCREENS, fragment))]

    def test_elements_carry_kinds_qualified_by_the_first_description(self):
        # AdminUI inherits page without specializing it, so the page stays WebUI's.
        self.assertEqual(
            sorted((k, line) for _, k, line in self.facts.element),
            sorted(
                [
                    ("WebUI.page", line_of(SCREENS, "page Orders")),
                    ("WebUI.section", line_of(SCREENS, "section:")),
                    ("AdminUI.form", line_of(SCREENS, "form EditOrder")),
                    ("WebUI.field", line_of(SCREENS, "field status")),
                    ("WebUI.field", line_of(SCREENS, "field total")),
                ]
            ),
        )

    def test_inside_holds_written_lines_and_placed_elements(self):
        page = self.element("WebUI.page", "page Orders")
        section = self.element("WebUI.section", "section:")
        form = self.element("AdminUI.form", "form EditOrder")
        status = self.element("WebUI.field", "field status")
        total = self.element("WebUI.field", "field total")
        self.assertEqual(
            set(self.facts.relations({e[0] for e in self.facts.element})["inside"]),
            # EditOrder(1) on a line of the section places the form there.
            {(section, page), (form, section), (status, form), (total, form)},
        )

    def test_a_reference_and_an_action_place_nothing(self):
        _, diagnostics, checker = analyzed(self, PLACES)
        self.assertEqual([str(d) for d in diagnostics], [])
        facts = checker.facts
        at = {line: e for e, _, line in facts.element}

        def element(fragment: str) -> int:
            return at[line_of(PLACES, fragment)]

        orders, editor = element("page Orders"), element("page Editor")
        link, form = element('link "Edit"'), element("form EditOrder")
        help_link, help_page = element('link "Help"'), element("to:")
        section, status = element("section:"), element("field status")
        confirm = element("ask:")
        # The pages that the links and `open` name, declared or written in the slot,
        # and the confirmation that `ask` shows, are shown elsewhere; the form is
        # inside both pages that place it.
        self.assertEqual(
            set(facts.relations({e[0] for e in facts.element})["inside"]),
            {
                (link, orders),
                (help_link, orders),
                (section, help_page),
                (form, section),
                (form, orders),
                (form, editor),
                (status, form),
            },
        )
        self.assertIn(confirm, {e for e, _, _ in facts.element})

    def test_specializes(self):
        self.assertEqual(self.facts.specializes, {("AdminUI.form", "WebUI.form")})

    def test_data_ref_values_are_fields_qualified_by_their_entity(self):
        form = self.element("AdminUI.form", "form EditOrder")
        status = self.element("WebUI.field", "field status")
        total = self.element("WebUI.field", "field total")
        self.assertEqual(
            self.facts.slot_value,
            {
                # `decimal fields of OrderPatch` holds total, a Money, and not status.
                (form, "clear_when_empty", "Order.status"),
                (form, "clear_when_empty", "Order.total"),
                (form, "skip_when_empty", "Order.status"),
                (form, "skip_when_empty", "Order.total"),
                # Both branches of an `if`.
                (total, "writes", "Order.total"),
                (total, "writes", "Order.status"),
                # A value slot whose value names a field holds that field.
                (status, "of", "Order.status"),
                (total, "of", "Order.total"),
            },
        )

    def test_text_values_are_quoted_with_their_insertions_emptied(self):
        ui = changed(
            PAGES_UI, "        path: text\n", "        path: text\n        tag: text?\n"
        )
        pages = (
            'describe Pages as UI from "ui.vard"\n\n'
            'page Order(id: int, n: int):\n    path: "/orders/{id}/{n + 1}"\n'
            '    title: "Order {{draft}}"\n    content: []\n\n'
            'page Tabbed(name: text):\n    path: "/a\tb \\"c\\" \\\\ d"\n    tag: name\n'
            "    content: []\n"
        )
        _, diagnostics, checker = analyzed(self, pages, **{"ui.vard": ui})
        self.assertEqual([str(d) for d in diagnostics], [])
        at = {line: e for e, _, line in checker.facts.element}
        order = at[line_of(pages, "page Order")]
        tabbed = at[line_of(pages, "page Tabbed")]
        # tag holds a value that is no quoted text, which is no fact.
        self.assertEqual(
            checker.facts.slot_value,
            {
                (order, "path", '"/orders/{}/{}"'),
                # A brace written {{ }} stays doubled, unlike an insertion.
                (order, "title", '"Order {{draft}}"'),
                # A tab is escaped, so that the facts file keeps its columns.
                (tabbed, "path", '"/a\\tb \\"c\\" \\\\ d"'),
            },
        )

    def test_a_title_after_the_kind_is_a_text_fact(self):
        _, diagnostics, checker = analyzed(self, PLACES)
        self.assertEqual([str(d) for d in diagnostics], [])
        at = {line: e for e, _, line in checker.facts.element}
        link = at[line_of(PLACES, 'link "Edit"')]
        confirm = at[line_of(PLACES, "ask:")]
        self.assertIn((link, "title", '"Edit"'), checker.facts.slot_value)
        self.assertIn((confirm, "title", '"Saved"'), checker.facts.slot_value)

    def test_slot_set_holds_set_slots_and_lists_with_an_item(self):
        page = self.element("WebUI.page", "page Orders")
        section = self.element("WebUI.section", "section:")
        form = self.element("AdminUI.form", "form EditOrder")
        status = self.element("WebUI.field", "field status")
        total = self.element("WebUI.field", "field total")
        self.assertEqual(
            self.facts.slot_set,
            {
                # Lines of elements fill the main slot of the element that holds them.
                (page, "content"),
                (section, "content"),
                (form, "content"),
                (form, "input"),
                (form, "clear_when_empty"),
                (form, "skip_when_empty"),
                (form, "sends"),
                (status, "of"),
                (total, "of"),
                (total, "writes"),
            },
        )
        _, _, checker = analyzed(
            self, changed(SCREENS, "[status, decimal fields of OrderPatch]", "[]")
        )
        # An empty list holds no item, so the slot is not set.
        self.assertNotIn((form, "clear_when_empty"), checker.facts.slot_set)

    def test_places_name_file_and_line(self):
        form = self.element("AdminUI.form", "form EditOrder")
        file, line = self.facts.places[form]
        self.assertEqual(Path(file).name, "screens.vard")
        self.assertEqual(line, line_of(SCREENS, "form EditOrder"))


class Checks(unittest.TestCase):
    """The checks of rules and codes, on the description alone."""

    def problems(self, web: str = WEB, admin: str = ADMIN) -> list[str]:
        _, diagnostics, _ = analyzed(
            self, SCREENS, "admin.vard", **{"web.vard": web, "admin.vard": admin}
        )
        return [d.message for d in diagnostics]

    def test_descriptions_with_rules_check_clean(self):
        self.assertEqual(self.problems(), [])

    def test_rule_lines_are_checked(self):
        rule = "                f not in skip_when_empty\n"
        cases = [
            (
                "all f in clear_when_empty:",
                "all f in clear_when_emty:",
                "element form has no slot clear_when_emty",
            ),
            (
                "else both_empty_behaviors",
                "else nope",
                "nope is not a code of WebUI or its bases",
            ),
            (
                "else both_empty_behaviors",
                "else both_empty_behaviors(f)",
                "a rule's code takes no arguments;",
            ),
            (
                rule,
                "                f not in draft\n",
                "a rule reads the slots of an element, not the exposed name draft",
            ),
            (rule, "                f < f\n", "a rule cannot use this comparison yet"),
            (
                rule,
                "                exists clear_when_empty\n",
                "slot clear_when_empty holds a list, which is never missing; write `nonempty clear_when_empty`",
            ),
            (
                rule,
                "                nonempty values\n",
                "`nonempty` takes a slot that holds a list; values holds one value",
            ),
            (
                rule,
                "                input in skip_when_empty\n",
                "`in` in a rule compares fields; input holds no one field",
            ),
            (
                rule,
                "                f in input\n",
                "`in` in a rule takes a slot of fields; input holds none",
            ),
            (
                "all f in clear_when_empty:",
                "all f in input:",
                "`all` in a rule takes a slot of fields; input holds none",
            ),
            (
                "all f in clear_when_empty:",
                "all f: Order:",
                "Order is not an element of this description",
            ),
            (
                rule,
                "                f not in values.x\n",
                "values is no element that the rule binds",
            ),
            (
                rule,
                "                some(e in clear_when_empty)\n",
                "`some` in a rule ranges over a kind of element",
            ),
            (
                rule,
                "                some(e: field where e.nope == f)\n",
                "element field has no slot nope",
            ),
            (
                rule,
                "                some(e: form where e.draft == f)\n",
                "a rule reads the slots of an element, not the exposed name draft",
            ),
            (
                rule,
                "                some(e: field where e == f)\n",
                "or two texts, not an element and a field",
            ),
            (
                rule,
                "                some(e: field where e in skip_when_empty)\n",
                "e is an element, not a field; `in` compares fields",
            ),
            (
                rule,
                "                exists f\n",
                "f is no slot; a rule reads its slots",
            ),
            (
                rule,
                "                some(e: field where e.of == input)\n",
                "compares elements, fields, or texts; input holds no one field or text",
            ),
        ]
        for old, new, fragment in cases:
            with self.subTest(new=new):
                found = self.problems(web=changed(WEB, old, new))
                self.assertTrue(any(fragment in p for p in found), found)

    def test_rules_of_a_description_are_checked(self):
        rule = "            not some(q: page where q != p and q.path == p.path)\n"
        outside = "        some(p: page) else no_pages\n"
        cases = [
            (
                rule,
                "            exists path\n",
                "a description's rule has no slot path;",
            ),
            (
                outside,
                "        nonempty content else no_pages\n",
                "a description's rule has no slot content;",
            ),
            (
                "        all p: page:\n            not some(",
                "        all p in content:\n            not some(",
                "a description's rule has no slot content;",
            ),
            (
                rule,
                "            not some(q: page where q == p.path)\n",
                "or two texts, not an element and a text",
            ),
            (
                outside,
                "        some(p: nope) else no_pages\n",
                "nope is not an element of this description",
            ),
            (
                outside,
                "        some(p: page) else nope\n",
                "nope is not a code of UI or its bases",
            ),
        ]
        for old, new, fragment in cases:
            with self.subTest(new=new):
                ui = changed(PAGES_UI, old, new)
                _, diagnostics, _ = analyzed(self, PAGES, **{"ui.vard": ui})
                found = [d.message for d in diagnostics]
                self.assertTrue(any(fragment in p for p in found), found)

    def test_a_text_compares_with_a_text_only(self):
        ui = changed(
            PAGES_UI,
            "        title: text?\n",
            "        title: text?\n        of: data_ref?\n",
        )
        ui = changed(
            ui,
            "            not some(q: page where q != p and q.path == p.path)\n",
            "            not some(q: page where q.of == p.path)\n",
        )
        _, diagnostics, _ = analyzed(self, PAGES, **{"ui.vard": ui})
        self.assertIn(
            "`==` in a rule compares two elements, two fields, or two texts, not a "
            "field and a text",
            [d.message for d in diagnostics],
        )

    def test_codes_are_declared_once(self):
        found = self.problems(
            web=changed(
                WEB,
                "        both_empty_behaviors, label",
                "        both_empty_behaviors\n        both_empty_behaviors, label",
            )
        )
        self.assertIn(
            "WebUI declares code both_empty_behaviors twice; first on line 3", found
        )
        found = self.problems(
            admin=changed(
                ADMIN,
                "        review_needs_values\n",
                "        review_needs_values\n        both_empty_behaviors\n",
            )
        )
        self.assertIn("WebUI declares code both_empty_behaviors", found)

    def test_a_child_rule_may_report_a_base_code(self):
        admin = changed(
            ADMIN,
            "exists values else review_needs_values",
            "exists values else both_empty_behaviors",
        )
        self.assertEqual(self.problems(admin=admin), [])

    def test_requires_is_not_a_slot_name(self):
        with self.assertRaises(CompileError):
            self.problems(
                web=changed(WEB, "        values: value?\n", "        requires: bool\n")
            )

    def test_a_description_writes_its_codes_in_rule_codes(self):
        # In a description's block, `codes:` parses as an element line, and no element
        # kind has that name, so the checker reports it.
        found = self.problems(web=changed(WEB, "    rule codes:\n", "    codes:\n"))
        self.assertTrue(any("go in `rule codes:`" in p for p in found), found)

    def test_rule_codes_stand_directly_in_a_description(self):
        element = changed(
            WEB,
            "    element page:\n",
            "    element page:\n        rule codes:\n            late\n",
        )
        with self.assertRaisesRegex(CompileError, "directly in a `describe` block"):
            self.problems(web=element)

    def test_rule_stays_a_free_name(self):
        web = changed(
            WEB,
            "        values: value?\n",
            "        values: value?\n        rule: text?\n",
        )
        self.assertEqual(self.problems(web=web), [])


class Library(unittest.TestCase):
    def test_kinds_through_specialization_and_elements_at_any_depth(self):
        facts = rule_evaluator._Facts(
            {
                "element": [(1, "C.form", 1), (2, "A.page", 2), (3, "A.field", 3)],
                "slot_value": [],
                "slot_set": [],
                "inside": [(2, 1), (3, 2)],
                "specializes": [("C.form", "B.form"), ("B.form", "A.form")],
                "event": [],
                "event_actor": [],
                "event_effect": [],
                "event_state": [],
            }
        )
        self.assertEqual(
            {kind: sorted(found) for kind, found in facts.of_kind.items()},
            {
                "A.form": [1],
                "B.form": [1],
                "C.form": [1],
                "A.page": [2],
                "A.field": [3],
            },
        )
        self.assertEqual(facts.around, {2: {1}, 3: {1, 2}})


# An element that places itself, and two that place each other: an element is then inside itself.
ITSELF = """describe UI
rule codes:
    clash
element box:
    content: list[element] main
    requires:
        some(b: box) else clash
        not some(b: box) else clash
box Root:
    Root
"""
EACH_OTHER = """describe UI
rule codes:
    clash
element folder:
    content: list[element] main
    requires:
        some(f: folder) else clash
element panel:
    content: list[element] main
folder Outer:
    Inner
panel Inner:
    Outer
"""


class Around(unittest.TestCase):
    def findings_of(self, text: str) -> set[str]:
        """The codes of the findings of a model."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "model.vard")
            path.write_text(text)
            diagnostics, checker = application.analyze(application.load(str(path)))
            self.assertEqual([str(d) for d in diagnostics], [])
            return findings.check(checker).codes

    def test_an_element_that_holds_itself_is_among_the_elements_around_it(self):
        self.assertEqual(self.findings_of(ITSELF), {"clash"})
        self.assertEqual(self.findings_of(EACH_OTHER), set())

    def test_a_slot_that_is_unset_holds_no_field_of_a_list(self):
        # `e.writes in LIST` holds for no field whose `writes` is unset, and for one whose `writes` names a field of the list.
        rule = (
            "            some(e: field where e.writes in review_changes)"
            "  else review_needs_values\n"
        )
        kept = "            else review_needs_editor\n"
        admin = changed(ADMIN, kept, kept + rule)
        written = changed(
            REVIEW, "    field status\n", "    field status:\n        writes: status\n"
        )
        for screens, codes in ((REVIEW, {"review_needs_values"}), (written, set())):
            with self.subTest(codes=codes):
                _, problems, checker = analyzed(self, screens, **{"admin.vard": admin})
                self.assertEqual([str(d) for d in problems], [])
                self.assertEqual(findings.check(checker).codes, codes)


class Rules(unittest.TestCase):
    def findings(self, screens: str, **more: str) -> findings.Findings:
        _, diagnostics, checker = analyzed(self, screens, **more)
        self.assertEqual([str(d) for d in diagnostics], [])
        return findings.check(checker)

    def reported(self, found: findings.Findings) -> list[tuple[str, int, str]]:
        return [(Path(d.file).name, d.line, d.message) for d in found.diagnostics]

    def test_a_field_in_both_lists_is_reported_at_its_form(self):
        found = self.findings(SCREENS)
        self.assertEqual(
            found.ran,
            {
                "WebUI": ("both_empty_behaviors",),
                "AdminUI": ("review_needs_values", "review_needs_editor"),
            },
        )
        line = line_of(SCREENS, "form EditOrder")
        label = "A field is in both clear_when_empty and skip_when_empty"
        self.assertEqual(
            self.reported(found),
            [
                (
                    "screens.vard",
                    line,
                    f"WebUI both_empty_behaviors (Order.status): {label}",
                ),
                (
                    "screens.vard",
                    line,
                    f"WebUI both_empty_behaviors (Order.total): {label}",
                ),
            ],
        )

    def test_separate_lists_pass(self):
        screens = changed(
            SCREENS, "skip_when_empty: every field of OrderPatch", "skip_when_empty: []"
        )
        self.assertEqual(self.findings(screens).diagnostics, [])

    def test_a_base_rule_reaches_a_form_specialized_twice(self):
        screens = changed(
            SCREENS, 'as AdminUI from "admin.vard"', 'as OpsUI from "ops.vard"'
        )
        found = self.findings(screens, **{"ops.vard": OPS})
        self.assertEqual(len(found.diagnostics), 2)

    def test_a_specialization_adds_its_rule(self):
        line = line_of(REVIEW, "form ReviewOrder")
        self.assertEqual(self.findings(REVIEW).diagnostics, [])
        found = self.findings(changed(REVIEW, "    values: o\n", ""))
        # A code without a message, and a line outside an `all`, report no witness.
        self.assertEqual(
            self.reported(found),
            [("screens.vard", line, "AdminUI review_needs_values")],
        )
        found = self.findings(
            changed(
                REVIEW,
                "    values: o\n    field status\n    review_changes: [status]\n",
                "    field status\n",
            )
        )
        self.assertEqual(found.diagnostics, [], "the when scope does not apply")

    def test_conditions_lower_with_their_meaning(self):
        """Each condition, on a form with values, status in clear_when_empty, and
        nothing in skip_when_empty: whether its line reports."""
        form = (
            "form ReviewOrder(o: Order):\n"
            "    input: OrderPatch\n"
            "    values: o\n"
            "    field status\n"
            "    clear_when_empty: [status]\n"
            "    sends: update_order(o.id, draft)\n"
        )
        screens = changed(REVIEW, REVIEW[REVIEW.index("form ReviewOrder") :], form)
        cases = [
            ("exists values", False),
            ("missing values", True),
            ("not exists values", True),
            ("nonempty clear_when_empty", False),
            ("nonempty skip_when_empty", True),
            ("exists values and nonempty skip_when_empty", True),
            ("nonempty skip_when_empty or exists values", False),
            ("not (missing values or nonempty skip_when_empty)", False),
        ]
        for condition, reports in cases:
            with self.subTest(condition=condition):
                admin = changed(
                    ADMIN,
                    "            when nonempty review_changes:\n                exists values else review_needs_values\n",
                    f"            {condition} else review_needs_values\n",
                )
                found = self.findings(screens, **{"admin.vard": admin})
                self.assertEqual(bool(found.diagnostics), reports, found.diagnostics)

    def test_where_limits_the_items_of_all(self):
        # total is in clear_when_empty and not in skip_when_empty; `where` leaves it out.
        screens = changed(
            SCREENS,
            "skip_when_empty: every field of OrderPatch",
            "skip_when_empty: [status]",
        )
        web = changed(WEB, "f not in skip_when_empty\n", "f in skip_when_empty\n")
        found = self.findings(screens, **{"web.vard": web})
        self.assertEqual(
            [d.message.split(":")[0] for d in found.diagnostics],
            ["WebUI both_empty_behaviors (Order.total)"],
        )
        web = changed(
            web,
            "all f in clear_when_empty:",
            "all f in clear_when_empty where f in skip_when_empty:",
        )
        self.assertEqual(self.findings(screens, **{"web.vard": web}).diagnostics, [])

    def test_a_title_after_a_declared_name_sets_the_title_slot(self):
        # The title of `page Home "Home":` sets the slot as `title: "Home"` does.
        ui = (
            "describe UI:\n"
            "    rule codes:\n"
            "        title_required\n"
            "    element page:\n"
            "        title: text?\n"
            "        content: list[element]  main\n"
            "        requires:\n"
            "            exists title else title_required\n"
        )
        home = 'describe Pages as UI from "ui.vard"\n\npage Home "Home":\n    content: []\n'
        found = self.findings(home, **{"ui.vard": ui})
        self.assertEqual(found.diagnostics, [])
        found = self.findings(changed(home, ' "Home":', ":"), **{"ui.vard": ui})
        self.assertEqual(
            self.reported(found), [("screens.vard", 3, "UI title_required")]
        )
        _, diagnostics, _ = analyzed(
            self,
            changed(home, "    content: []\n", '    title: "Home"\n    content: []\n'),
            **{"ui.vard": ui},
        )
        self.assertEqual(
            [d.message for d in diagnostics], ["page sets title twice; first on line 3"]
        )

    def test_rules_keep_to_their_own_description(self):
        # Two files each declare a description named UI; a's rule is not b's.
        a = (
            "describe UI:\n"
            "    rule codes:\n"
            "        title_required\n"
            "    element page:\n"
            "        title: text?\n"
            "        content: list[element]  main\n"
            "        requires:\n"
            "            exists title else title_required\n"
        )
        b = "describe UI:\n    element page:\n        title: text?\n        content: list[element]  main\n"
        other = 'describe Other as UI from "b.vard"\n\npage Other:\n    content: []\n'
        home = 'describe HomeFile as UI from "a.vard"\n\npage Home:\n    content: []\n'
        found = self.findings(home, **{"a.vard": a, "b.vard": b, "other.vard": other})
        self.assertEqual(
            self.reported(found), [("screens.vard", 3, "UI title_required")]
        )

    def test_a_description_binds_only_a_file_that_uses_it(self):
        ui = (
            "describe UI\n\nrule codes:\n    no_pages\n\n"
            "element page:\n    title: text?\n    content: list[element]  main\n\n"
            "requires:\n    some(p: page)  else no_pages\n"
        )
        other = (
            'from "ui.vard" import page\n\ndescribe Other\n\nlet n = 1\n\n'
            "page Lost:\n    content: []\n"
        )
        unused = 'from "other.vard" import n\n\ndescribe Use\n\nlet m = n + 1\n'
        found = self.findings(unused, **{"ui.vard": ui, "other.vard": other})
        # other.vard uses UI, but this file names only n: UI's rule does not run here.
        self.assertEqual(found.ran, {})
        self.assertEqual(found.diagnostics, [])
        used = 'from "ui.vard" import page\n\ndescribe Use\n\npage Home:\n    content: []\n'
        found = self.findings(used, **{"ui.vard": ui})
        self.assertEqual(found.ran, {"UI": ("no_pages",)})
        self.assertEqual(found.diagnostics, [])

    def test_a_name_a_parent_imports_binds_its_descendants(self):
        ui = (
            "describe UI\n\nrule codes:\n    no_pages\n\n"
            "element page:\n    title: text?\n    content: list[element]  main\n\n"
            "requires:\n    some(p: page)  else no_pages\n"
        )
        root = (
            'from "ui.vard" import page\n\ndescribe Root\n\n'
            "page Home:\n    content: []\n"
        )
        child = 'describe Child as Root from "root.vard"\n\nlet n = 1\n'
        found = self.findings(child, **{"ui.vard": ui, "root.vard": root})
        self.assertEqual(found.ran, {"UI": ("no_pages",)})

    UI = (
        "describe UI\n\nrule codes:\n    title_required\n\n"
        "action go(target: page)\n\n"
        "element page:\n    title: text?\n    next: page?  reference\n"
        "    on_open: list[action]?\n    content: list[element]  main\n"
        "    requires:\n        exists title else title_required\n"
    )

    def test_what_a_named_element_names_is_checked(self):
        # A names B without placing it; Home, here, names A alone.
        pages = (
            'describe Pages as UI from "ui.vard"\n\npage B:\n    content: []\n\n{a}\n'
        )
        home = (
            'from "ui.vard" import page\nfrom "pages.vard" import A\n\ndescribe Home\n\n'
            'page Start:\n    title: "Start"\n    next: A\n    content: []\n'
        )
        for a in (
            'page A:\n    title: "A"\n    next: B\n    content: []',
            'page A:\n    title: "A"\n    on_open: go B\n    content: []',
        ):
            with self.subTest(a=a):
                found = self.findings(
                    home, **{"ui.vard": self.UI, "pages.vard": pages.format(a=a)}
                )
                self.assertEqual(
                    self.reported(found), [("pages.vard", 3, "UI title_required")]
                )

    def test_an_element_written_in_a_reference_slot_is_checked(self):
        pages = (
            'describe Pages as UI from "ui.vard"\n\n'
            'page A:\n    title: "A"\n    next:\n        content: []\n'
            "    content: []\n"
        )
        home = (
            'from "ui.vard" import page\nfrom "pages.vard" import A\n\ndescribe Home\n\n'
            'page Start:\n    title: "Start"\n    next: A\n    content: []\n'
        )
        found = self.findings(home, **{"ui.vard": self.UI, "pages.vard": pages})
        self.assertEqual(self.reported(found), [("pages.vard", 5, "UI title_required")])

    def test_shop_ui_passes_and_a_conflict_in_it_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in [*SHOP.glob("*.vard"), SHOP / "vard.toml"]:
                shutil.copy(path, tmp)
            ui = Path(tmp, "ui.vard")
            model = application.load(str(ui))
            diagnostics, checker = application.analyze(model)
            self.assertEqual([str(d) for d in diagnostics], [])
            found = findings.check(checker)
            self.assertEqual(
                found.ran,
                {
                    "WebUI": (
                        "both_empty_behaviors",
                        "duplicate_path",
                        "duplicate_app",
                    ),
                    "AdminUI": ("review_needs_values", "review_needs_editor"),
                },
            )
            self.assertEqual(found.diagnostics, [])
            text = ui.read_text()
            # The clear_when_empty line of NewProductForm, with the line after it.
            old = '    clear_when_empty: [stock, note]\n    submit: "Add product"\n'
            new = (
                "    clear_when_empty: [stock, note]\n"
                "    skip_when_empty: [note]\n"
                '    submit: "Add product"\n'
            )
            ui.write_text(changed(text, old, new))
            model = application.load(str(ui))
            diagnostics, checker = application.analyze(model)
            self.assertEqual([str(d) for d in diagnostics], [])
            found = findings.check(checker)
            self.assertEqual(
                [(d.line, d.message) for d in found.diagnostics],
                [
                    (
                        line_of(text, "form NewProductForm"),
                        (
                            "WebUI both_empty_behaviors (Product.note): A field "
                            "is in both clear_when_empty and skip_when_empty"
                        ),
                    )
                ],
            )


class DescriptionRules(unittest.TestCase):
    """The rules of a description itself, over the elements of the whole model."""

    def reported(self, pages: str, ui: str = PAGES_UI) -> list[tuple[str, int, str]]:
        _, diagnostics, checker = analyzed(self, pages, **{"ui.vard": ui})
        self.assertEqual([str(d) for d in diagnostics], [])
        found = findings.check(checker)
        return [(Path(d.file).name, d.line, d.message) for d in found.diagnostics]

    def test_distinct_paths_pass(self):
        _, _, checker = analyzed(self, PAGES, **{"ui.vard": PAGES_UI})
        found = findings.check(checker)
        self.assertEqual(found.diagnostics, [])
        self.assertEqual(
            found.ran, {"UI": ("duplicate_path", "duplicate_title", "no_pages")}
        )

    def test_a_shared_path_is_reported_at_each_page(self):
        pages = changed(PAGES, '"/orders/new"', '"/orders"')
        message = "UI duplicate_path: Two pages have the same path"
        self.assertEqual(
            self.reported(pages),
            [
                ("screens.vard", line_of(PAGES, "page Orders"), message),
                ("screens.vard", line_of(PAGES, "page NewOrder"), message),
            ],
        )

    def test_insertions_compare_emptied(self):
        copy = (
            'page Copy(orderId: int):\n    path: "/orders/{orderId}"\n    content: []\n'
        )
        pages = PAGES + "\n" + copy
        self.assertEqual(
            [line for _, line, _ in self.reported(pages)],
            [line_of(pages, "page Order("), line_of(pages, "page Copy")],
        )
        # A brace is no insertion.
        self.assertEqual(
            self.reported(changed(PAGES, '"/orders/new"', '"/orders/{{}}"')), []
        )

    def test_an_unset_text_is_no_text_and_an_empty_one_is(self):
        # Pages without titles share none; two empty titles are one text.
        pages = changed(PAGES, '"/orders"\n', '"/orders"\n    title: ""\n')
        self.assertEqual(self.reported(pages), [])
        pages = changed(pages, '"/orders/new"\n', '"/orders/new"\n    title: ""\n')
        self.assertEqual(
            [(line, m) for _, line, m in self.reported(pages)],
            [
                (line_of(pages, "page Orders"), "UI duplicate_title"),
                (line_of(pages, "page NewOrder"), "UI duplicate_title"),
            ],
        )

    def test_a_line_outside_all_reports_at_the_description(self):
        self.assertEqual(
            self.reported('describe Empty as UI from "ui.vard"\n'),
            [("ui.vard", 1, "UI no_pages")],
        )

    def test_elements_compare_as_themselves(self):
        ui = changed(
            PAGES_UI,
            "        some(p: page) else no_pages\n",
            "        all p: page:\n"
            "            some(q: page where q == p)\n"
            "            some(q: page where q != p)\n"
            "        else no_pages\n",
        )
        self.assertEqual(self.reported(PAGES, ui), [])
        single = PAGES[: PAGES.index("page Order(")]
        self.assertEqual(
            self.reported(single, ui),
            [("screens.vard", line_of(single, "page Orders"), "UI no_pages")],
        )

    def test_a_placed_element_is_one_element(self):
        # EditOrder is inside two pages; no other form shares its title.
        web = changed(
            WEB,
            "    element page:\n",
            "        same_title\n    requires:\n        all f: form:\n"
            "            not some(g: form where g != f and g.title == f.title)\n"
            "        else same_title\n    element page:\n",
        )
        web = changed(
            web,
            "        sends: event\n",
            "        sends: event\n        title: text?\n",
        )
        places = changed(
            PLACES, "    field status\n", '    title: "Edit"\n    field status\n'
        )
        _, diagnostics, checker = analyzed(self, places, **{"web.vard": web})
        self.assertEqual([str(d) for d in diagnostics], [])
        found = findings.check(checker)
        self.assertEqual(found.diagnostics, [])
        self.assertIn("same_title", found.ran["WebUI"])


class Nested(unittest.TestCase):
    """Rules over the elements written inside an element."""

    def reported(self, screens: str, **more: str) -> list[tuple[int, str]]:
        _, diagnostics, checker = analyzed(self, screens, **more)
        self.assertEqual([str(d) for d in diagnostics], [])
        return [(d.line, d.message) for d in findings.check(checker).diagnostics]

    def web(self, rule: str) -> dict[str, str]:
        """WebUI with one more code and a rule on its form."""
        web = changed(
            WEB, "    element page:\n", "        needs_writes\n    element page:\n"
        )
        return {"web.vard": web + rule}

    def test_every_reviewed_field_needs_an_editor(self):
        self.assertEqual(self.reported(REVIEW), [])
        screens = changed(
            REVIEW, "review_changes: [status]", "review_changes: [status, total]"
        )
        self.assertEqual(
            self.reported(screens),
            [
                (
                    line_of(REVIEW, "form ReviewOrder"),
                    (
                        "AdminUI review_needs_editor (Order.total): A field that the form "
                        "reviews has no editor in it"
                    ),
                )
            ],
        )

    def test_an_editor_counts_at_any_depth_and_under_when(self):
        screens = changed(
            REVIEW,
            "    field status\n",
            "    section:\n        field status when o.id > 0\n",
        )
        self.assertEqual(self.reported(screens), [])

    def test_writes_names_the_field_that_an_editor_edits(self):
        screens = changed(
            REVIEW, "    field status\n", "    field total:\n        writes: status\n"
        )
        self.assertEqual(self.reported(screens), [])
        screens = changed(
            screens, "review_changes: [status]", "review_changes: [total]"
        )
        self.assertEqual(
            [m for _, m in self.reported(screens)],
            [
                (
                    "AdminUI review_needs_editor (Order.total): A field that the form "
                    "reviews has no editor in it"
                )
            ],
        )

    def test_an_editor_outside_the_form_does_not_count(self):
        screens = changed(
            REVIEW, "review_changes: [status]", "review_changes: [status, total]"
        )
        screens += "\npage OrderPage(o: Order):\n    field o.total\n"
        self.assertEqual(
            [m.split(":")[0] for _, m in self.reported(screens)],
            ["AdminUI review_needs_editor (Order.total)"],
        )

    def test_all_over_a_kind_skips_other_kinds(self):
        # The section around the field has no writes slot, and is no field.
        rule = "            all e: field:\n                exists e.writes\n            else needs_writes\n"
        screens = changed(
            REVIEW,
            "    field status\n",
            "    section:\n        field status:\n            writes: status\n",
        )
        found = [
            m
            for _, m in self.reported(screens, **self.web(rule))
            if "needs_writes" in m
        ]
        self.assertEqual(found, [])

    def test_a_slot_that_holds_either_field_equals_itself(self):
        # The total field writes `if id > 0 then total else status`: either field, but
        # one at a time, so the slot is never unequal to itself.
        rule = (
            "            not some(e: field where exists e.writes and e.writes != e.writes)"
            " else needs_writes\n"
        )
        found = [
            m
            for _, m in self.reported(SCREENS, **self.web(rule))
            if "needs_writes" in m
        ]
        self.assertEqual(found, [])
        rule = "            all e: field:\n                e.writes == e.writes\n            else needs_writes\n"
        found = [
            m
            for _, m in self.reported(SCREENS, **self.web(rule))
            if "needs_writes" in m
        ]
        # Only the status field, whose writes is unset, fails.
        self.assertEqual(
            found,
            [f"WebUI needs_writes (field at line {line_of(SCREENS, 'field status')})"],
        )

    def test_a_slot_reads_one_field_inside_not_as_outside_it(self):
        # The total field writes total or status and shows total: with total chosen,
        # both parts hold, as they would for a field that writes total alone.
        rule = (
            "            all e: field where exists e.writes:\n"
            "                e.writes == e.of and not (e.writes != e.of)\n"
            "            else needs_writes\n"
        )
        found = [
            m
            for _, m in self.reported(SCREENS, **self.web(rule))
            if "needs_writes" in m
        ]
        self.assertEqual(found, [])
        # No choice makes the total field write status and show it.
        rule = rule.replace("e.writes == e.of", "e.writes != e.of")
        found = [
            m
            for _, m in self.reported(SCREENS, **self.web(rule))
            if "needs_writes" in m
        ]
        self.assertEqual(
            found,
            [f"WebUI needs_writes (field at line {line_of(SCREENS, 'field total')})"],
        )

    def test_all_over_elements_reports_the_failing_element(self):
        rule = "            all e: field:\n                exists e.writes\n            else needs_writes\n"
        found = self.reported(SCREENS, **self.web(rule))
        status = line_of(SCREENS, "field status")
        self.assertIn(
            (
                line_of(SCREENS, "form EditOrder"),
                f"WebUI needs_writes (field at line {status})",
            ),
            found,
        )
        self.assertEqual(len([m for _, m in found if "needs_writes" in m]), 1)

    def test_not_some_and_comparisons_of_unset_slots(self):
        cases = [
            # The status field has no writes.
            (
                "            not some(e: field where missing e.writes) else needs_writes\n",
                SCREENS,
                "",
            ),
            # An unset slot fails the guard that `!=` needs.
            (
                "            all e: field:\n                exists e.writes and e.writes != e.of\n            else needs_writes\n",
                SCREENS,
                "field status",
            ),
            # A field that writes its own field is not unequal to it.
            (
                "            all e: field:\n                exists e.writes and e.writes != e.of\n            else needs_writes\n",
                changed(
                    SCREENS,
                    "    field status\n",
                    "    field status:\n        writes: status\n",
                ),
                "field status",
            ),
            (
                "            all e: field:\n                e.of in clear_when_empty\n            else needs_writes\n",
                changed(SCREENS, "[status, decimal fields of OrderPatch]", "[status]"),
                "field total",
            ),
        ]
        for rule, screens, failing in cases:
            with self.subTest(rule=rule):
                found = [
                    m
                    for _, m in self.reported(screens, **self.web(rule))
                    if "needs_writes" in m
                ]
                witness = (
                    f" (field at line {line_of(SCREENS, failing)})" if failing else ""
                )
                self.assertEqual(found, [f"WebUI needs_writes{witness}"])
        rule = "            all e: field:\n                e.of in clear_when_empty\n            else needs_writes\n"
        found = [
            m
            for _, m in self.reported(SCREENS, **self.web(rule))
            if "needs_writes" in m
        ]
        self.assertEqual(found, [])


class Running(unittest.TestCase):
    def test_a_model_without_elements_runs_its_rules(self):
        # A description's line outside `all` could fail on a model without elements.
        _, diagnostics, checker = analyzed(self, SCREENS, "admin.vard")
        self.assertEqual([str(d) for d in diagnostics], [])
        found = findings.check(checker)
        self.assertEqual(
            (found.ran, found.diagnostics),
            (
                {
                    "WebUI": ("both_empty_behaviors",),
                    "AdminUI": ("review_needs_values", "review_needs_editor"),
                },
                [],
            ),
        )

    def check(self, path: Path) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["check", str(path)])
        return code, out.getvalue()

    def test_check_skips_the_rules_of_a_model_with_problems(self):
        model, _, _ = analyzed(self, changed(SCREENS, "field status", "field nothing"))
        code, out = self.check(Path(model.entry))
        self.assertEqual(code, 1)
        self.assertIn("rules run: none\n", out)

    def test_check_reports_findings_and_the_rules_that_ran(self):
        model, _, _ = analyzed(self, SCREENS)
        code, out = self.check(Path(model.entry))
        self.assertEqual(code, 1)
        self.assertIn(
            "rules run: WebUI both_empty_behaviors; AdminUI review_needs_values, "
            "review_needs_editor\n"
            "problems: 2\n",
            out,
        )

    WORDS = (
        "describe Words:\n    element page:\n        title: text main\n\n"
        "    rule codes:\n        no_pages\n\n"
        "    requires:\n        not some(p: page)  else no_pages\n"
    )

    def checked(self, files: dict[str, str], entry: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            for file, text in files.items():
                Path(tmp, file).write_text(text)
            return self.check(Path(tmp, entry))

    def test_a_root_rule_ranges_over_an_imported_word(self):
        words = self.WORDS.replace(
            "    rule codes:\n        no_pages\n\n"
            "    requires:\n        not some(p: page)  else no_pages\n",
            "",
        )
        root = (
            'from "words.vard" import page\n\ndescribe App\n\n'
            "rule codes:\n    too_many\n\n"
            "requires:\n"
            "    all p: page:\n        not some(q: page where q != p)\n    else too_many\n\n"
            'page Home:\n    title: "Home"\n'
        )
        code, out = self.checked({"words.vard": words, "app.vard": root}, "app.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("rules run: App too_many\n", out)
        code, out = self.checked(
            {
                "words.vard": words,
                "app.vard": root + '\npage Other:\n    title: "Other"\n',
            },
            "app.vard",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("too_many", out.split("problems:")[1])

    def test_a_rule_cannot_range_over_a_word_that_its_file_does_not_import(self):
        root = (
            'from "words.vard" import Words\n\ndescribe App\n\n'
            "rule codes:\n    bad\n\nrequires:\n    not some(p: page)  else bad\n"
        )
        code, out = self.checked(
            {"words.vard": self.WORDS, "app.vard": root}, "app.vard"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("page is not an element of this description", out)

    def test_an_imported_descriptions_rules_read_its_specialized_word(self):
        files = {
            "root.vard": "describe Root\n    > Root prose.\n",
            "words.vard": self.WORDS,
            "mod.vard": (
                'from "words.vard" import Words\n\n'
                'describe Mod as Root from "root.vard"\n\n'
                "element page as Words.page:\n    > A project page.\n    wide: bool\n\n"
                'page Home:\n    title: "Home"\n'
            ),
        }
        code, out = self.checked(files, "mod.vard")
        self.assertEqual(code, 1, out)
        self.assertIn("rules run: Words no_pages\n", out)
        self.assertIn("problems: 1\n", out)
        self.assertIn("no_pages", out.split("problems:")[1])

    def test_a_rule_reads_an_element_that_a_nested_import_names(self):
        words = (
            "describe Words:\n    element box:\n        title: text main\n\n"
            "    element link:\n        to: element reference\n\n"
            "    rule codes:\n        bad\n\n"
            "    requires:\n        not some(b: box)  else bad\n"
        )
        files = {
            "words.vard": words,
            "deep.vard": (
                'from "words.vard" import box\n\ndescribe Deep\n\n'
                'box Home:\n    title: "x"\n'
            ),
            "mid.vard": (
                'from "words.vard" import link\nfrom "deep.vard" import Home\n\n'
                "describe Mid\n\nlink L:\n    to: Home\n"
            ),
            "app.vard": 'from "mid.vard" import Mid\n\ndescribe App\n',
        }
        with tempfile.TemporaryDirectory() as tmp:
            for file, text in files.items():
                Path(tmp, file).write_text(text)
            for entry in ("mid.vard", "app.vard"):
                with self.subTest(entry):
                    code, out = self.check(Path(tmp, entry))
                    self.assertEqual(code, 1, out)
                    self.assertIn("rules run: Words bad\n", out)

    def test_a_description_that_an_import_brings_runs_its_rules(self):
        rules = (
            ":\n    element box:\n        title: text main\n\n"
            "    rule codes:\n        bad\n\n"
            "    requires:\n        not some(b: box)  else bad\n"
        )
        for name, files, expected in (
            (
                "a nested import",
                {
                    "deep.vard": "describe Deep" + rules,
                    "mid.vard": 'from "deep.vard" import Deep\n\ndescribe Mid\n',
                    "app.vard": 'from "mid.vard" import Mid\n\ndescribe App\n',
                },
                "rules run: Deep bad\n",
            ),
            (
                "a second description of an imported file",
                {
                    "two.vard": "describe First\n\ndescribe Second" + rules,
                    "app.vard": 'from "two.vard" import First\n\ndescribe App\n',
                },
                "rules run: Second bad\n",
            ),
            (
                "an entity of a file",
                {
                    "two.vard": "describe First\n\nlet n = 1\n\ndescribe Second"
                    + rules,
                    "app.vard": (
                        'from "two.vard" import n\n\ndescribe App\n\nlet m = n\n'
                    ),
                },
                "rules run: none\n",
            ),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                for file, text in files.items():
                    Path(tmp, file).write_text(text)
                _, out = self.check(Path(tmp, "app.vard"))
                self.assertIn(expected, out)


if __name__ == "__main__":
    unittest.main()
