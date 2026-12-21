"""An element under a description and under an entry `host` or `action` of one
(docs/language-reference.md §7.4): the declaration of a kind says where the kind stands,
the lines under an entry read the entry's parameters, and the element is checked as any
element is.

tests/fixtures/terms holds the example: `calls.vard` declares the kinds, and `policy.vard`
writes an element under a description, under two host functions, and under an action.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard import application, decide, findings
from vard import written as w
from vard.cli import main
from vard.parse import CompileError

TERMS = Path(__file__).parent / "fixtures/terms"
CALLS = (TERMS / "calls.vard").read_text(encoding="utf-8")
POLICY = (TERMS / "policy.vard").read_text(encoding="utf-8")

# The start of a file that refines the example's model and declares a description.
HEAD = """\
describe Policy as Gateway from "calls.vard"

describe Crm:
    > What the host reads.
"""


def line_of(text: str, fragment: str) -> int:
    return next(i for i, x in enumerate(text.splitlines(), 1) if fragment in x)


class TermElements(unittest.TestCase):
    def written(self, files: dict[str, str]) -> Path:
        """A folder that holds these files, which the test removes when it ends."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for name, text in files.items():
            Path(tmp, name).write_text(text, encoding="utf-8")
        return Path(tmp)

    def analyzed(self, policy: str, calls: str = CALLS):
        """The diagnostics and the checker of `policy.vard` beside `calls.vard`."""
        folder = self.written({"calls.vard": calls, "policy.vard": policy})
        return application.analyze(application.load(str(folder / "policy.vard")))

    def found(self, files: dict[str, str], entry: str) -> list[tuple[str, int, str]]:
        """What the rules report for a file that checks: each finding's file, line,
        and message."""
        model = application.load(str(self.written(files) / entry))
        problems, checker = application.analyze(model)
        self.assertEqual([str(d) for d in problems], [])
        ran = findings.check(checker)
        return [(Path(d.file).name, d.line, d.message) for d in ran.diagnostics]

    def clean(self, policy: str, calls: str = CALLS) -> application._Checker:
        """The checker of a model that has no problem."""
        found, checker = self.analyzed(policy, calls)
        self.assertEqual([str(d) for d in found], [])
        return checker

    def problems(self, policy: str, calls: str = CALLS):
        """Each problem of `policy.vard`, as the line and the message."""
        try:
            found, _ = self.analyzed(policy, calls)
        except CompileError as e:
            return [(e.line, e.message)]
        return [(d.line, d.message) for d in found]

    def assertAt(self, policy: str, fragment: str, message: str):
        """The only problem is `message`, at the line that holds `fragment`."""
        self.assertEqual(self.problems(policy), [(line_of(policy, fragment), message)])

    def assertClean(self, policy: str, calls: str = CALLS):
        self.assertEqual(self.problems(policy, calls), [])


class Example(TermElements):
    def test_the_example_checks_and_the_rule_of_its_kind_runs(self):
        ran = findings.check(self.clean(POLICY))
        self.assertEqual(ran.ran, {"ServiceCalls": ("value_and_fields",)})
        self.assertEqual(ran.diagnostics, [])

    def test_a_read_that_breaks_the_rule_of_its_kind_is_found_at_its_line(self):
        both = POLICY.replace(
            '            value: "found"\n',
            '            value: "found"\n            fields:\n                "a": "b"\n',
        )
        ran = findings.check(self.clean(both))
        message = "ServiceCalls value_and_fields: A read gives both a value and fields"
        self.assertEqual(
            [(d.line, d.message) for d in ran.diagnostics],
            [(line_of(both, "        read:"), message)],
        )

    def test_a_rule_of_a_description_ranges_over_these_elements(self):
        calls = CALLS.replace(
            '        value_and_fields, label "A read gives both a value and fields"\n',
            '        value_and_fields, label "A read gives both a value and fields"\n'
            "        no_value\n",
        ).replace(
            "    element service for describe:\n",
            "    requires:\n"
            "        all r: read:\n"
            "            exists r.value\n"
            "        else no_value\n\n"
            "    element service for describe:\n",
        )
        policy = POLICY.replace('            value: "voted"\n', "")
        ran = findings.check(self.clean(policy, calls))
        # The second read of the file is the one without a value.
        second = [i for i, x in enumerate(policy.splitlines(), 1) if "read:" in x][1]
        self.assertEqual(
            [(d.line, d.message) for d in ran.diagnostics],
            [(second, "ServiceCalls no_value")],
        )


class Imported(TermElements):
    """A file that imports a term or a description brings what is written under it
    (§10.5), so the rules run for the element there."""

    LIB = (
        "describe Lib\n\n"
        "rule codes:\n"
        "    no_value\n\n"
        "element note for host:\n"
        "    value: text?\n"
        "    other: text?\n"
        "    requires:\n"
        "        exists value else no_value\n\n"
        "element origin for describe:\n"
        "    known_as: text?\n"
        "    other: text?\n"
        "    requires:\n"
        "        exists known_as else no_value\n\n"
        "describe Things:\n"
        "    origin:\n"
        '        other: "x"\n'
        "    host thing: int\n"
        "        note:\n"
        '            other: "x"\n'
        "    host second: int\n"
        "        note:\n"
        '            other: "y"\n'
    )
    ORIGIN = line_of(LIB, "    origin:")
    THING = line_of(LIB, "    host thing") + 1
    SECOND = line_of(LIB, "    host second") + 1

    def test_the_file_itself_reports_each_element(self):
        self.assertEqual(
            self.found({"lib.vard": self.LIB}, "lib.vard"),
            [
                ("lib.vard", at, "Lib no_value")
                for at in (self.ORIGIN, self.THING, self.SECOND)
            ],
        )

    def test_an_imported_term_brings_its_element(self):
        use = 'from "lib.vard" import thing\n\ndescribe Use\n\nlet chosen = thing\n'
        self.assertEqual(
            self.found({"lib.vard": self.LIB, "use.vard": use}, "use.vard"),
            [("lib.vard", self.THING, "Lib no_value")],
        )

    def test_an_imported_description_brings_its_element_and_those_of_its_entries(self):
        use = (
            'from "lib.vard" import Things\n\ndescribe Use\n\n'
            "let chosen = Things.thing\n"
        )
        self.assertEqual(
            self.found({"lib.vard": self.LIB, "use.vard": use}, "use.vard"),
            [
                ("lib.vard", at, "Lib no_value")
                for at in (self.ORIGIN, self.THING, self.SECOND)
            ],
        )

    def test_a_file_that_imports_neither_brings_no_element(self):
        lib = self.LIB + "\nlet plain = 1\n"
        use = 'from "lib.vard" import plain\n\ndescribe Use\n\nlet chosen = plain\n'
        self.assertEqual(self.found({"lib.vard": lib, "use.vard": use}, "use.vard"), [])


class WrongPlace(TermElements):
    def test_a_second_element_under_a_description(self):
        self.assertAt(
            HEAD + '    service: "crm"\n    service: "other"\n',
            '"other"',
            "Crm holds a second element; a description holds at most one",
        )

    def test_a_second_element_under_an_entry(self):
        for entry, kind, place in (
            ("host a(id: int): bool", "read", "a host entry"),
            ("action a(id: int)", "call", "an action entry"),
        ):
            with self.subTest(entry=entry):
                self.assertAt(
                    HEAD
                    + f"    {entry}\n"
                    + f'        {kind}:\n            tool: "first"\n'
                    + f'        {kind}:\n            tool: "second"\n',
                    '"second"',
                    f"a holds a second element; {place} holds at most one",
                )
        # The line of the report is the element's own line, above its slot.

    def assertAt(self, policy: str, fragment: str, message: str):
        """A second element is reported at its own line, one above its first slot."""
        if "second element" in message and "tool:" in policy:
            line = line_of(policy, fragment) - 1
            self.assertEqual(self.problems(policy), [(line, message)])
            return
        super().assertAt(policy, fragment, message)

    def test_a_kind_with_a_place_at_the_top_of_a_file(self):
        for line, message in (
            ('read Top(id: int):\n    tool: "t"\n', "read stands under a host entry"),
            ('call Top:\n    tool: "t"\n', "call stands under an action entry"),
            (
                'service Top:\n    registry_name: "x"\n',
                "service stands under a description",
            ),
        ):
            with self.subTest(line=line):
                self.assertAt(HEAD + "\n" + line, " Top", f"{message}, and not here")

    def test_a_kind_with_a_place_inside_another_element_and_in_a_slot(self):
        calls = CALLS + (
            "\n    element holder:\n"
            "        inner: read?\n"
            "        content: list[element]?  main\n"
        )
        inside = HEAD + '\nholder Top:\n    read:\n        tool: "t"\n'
        slot = HEAD + '\nholder Top:\n    inner:\n        tool: "t"\n'
        for policy, fragment in ((inside, "    read:"), (slot, "    inner:")):
            with self.subTest(fragment=fragment):
                self.assertEqual(
                    self.problems(policy, calls),
                    [
                        (
                            line_of(policy, fragment),
                            "read stands under a host entry, and not here",
                        )
                    ],
                )

    def test_a_kind_without_a_place_under_a_description_and_under_an_entry(self):
        for body, here, place in (
            ('    argument "x": 1\n', "describe", "a description"),
            ('    host a: int\n        argument "x": 1\n', "host", "a host entry"),
            ('    action a()\n        argument "x": 1\n', "action", "an action entry"),
        ):
            with self.subTest(here=here):
                self.assertAt(
                    HEAD + body,
                    "argument",
                    f"argument has no place under {place}; declare it as "
                    f"`element argument for {here}`",
                )

    def test_a_kind_of_one_place_in_another(self):
        for body, message in (
            (
                '    host a: int\n        call:\n            tool: "t"\n',
                "call stands under an action entry, and a is a host entry",
            ),
            (
                '    action a()\n        read:\n            tool: "t"\n',
                "read stands under a host entry, and a is an action entry",
            ),
            (
                '    host a: int\n        service: "crm"\n',
                "service stands under a description, and a is a host entry",
            ),
            (
                '    read:\n        tool: "t"\n',
                "read stands under a host entry, and Crm is a description",
            ),
        ):
            with self.subTest(message=message):
                fragment = body.splitlines()[
                    1 if "host a" in body or "action a" in body else 0
                ]
                self.assertEqual(
                    self.problems(HEAD + body),
                    [(line_of(HEAD + body, fragment.strip()), message)],
                )

    def test_a_line_that_names_no_kind(self):
        self.assertAt(
            HEAD + '    host a: int\n        "plain": 1\n',
            '"plain"',
            "a line under a writes its element: start it with the element's kind",
        )

    def test_the_first_description_of_a_file_takes_no_element(self):
        policy = 'describe Policy as Gateway from "calls.vard"\n\nservice: "crm"\n'
        self.assertEqual(
            self.problems(policy),
            [(3, "unsupported or invalid syntax: unexpected COLON ':'")],
        )

    def test_a_term_of_the_first_description_takes_an_element(self):
        self.assertClean(
            'describe Policy as Gateway from "calls.vard"\n\n'
            "host top(id: int): bool\n"
            "    > True for a known id.\n"
            "    read:\n"
            '        tool: "t"\n'
            "        arguments:\n"
            '            "id": id\n'
        )


class Scope(TermElements):
    BODY = HEAD + (
        "    host a(startup: int): bool\n"
        "        read:\n"
        '            tool: "t"\n'
        "            arguments:\n"
        '                "id": startup\n'
        "    host b(person: text): bool\n"
    )

    def test_a_line_reads_a_parameter_of_its_own_entry(self):
        self.assertClean(self.BODY)

    def test_a_parameter_of_another_entry_is_not_in_scope(self):
        other = self.BODY.replace('"id": startup', '"id": person')
        self.assertAt(other, '"id": person', "`person` is not in scope")

    def test_a_name_that_nothing_declares_is_not_in_scope(self):
        unknown = self.BODY.replace('"id": startup', '"id": nonsense')
        self.assertAt(unknown, '"id": nonsense', "`nonsense` is not in scope")

    def test_an_element_under_a_description_reads_no_parameter(self):
        self.assertAt(
            HEAD + "    service: startup\n    host a(startup: int): bool\n",
            "service: startup",
            "`startup` is not in scope",
        )

    LOOKUP = CALLS + (
        "\n    element lookup for host:\n"
        "        result: name[int]\n"
        "        again: name[int]\n"
    )

    def test_each_entry_declares_its_own_names(self):
        lines = "        lookup:\n            result: found\n            again: other\n"
        policy = HEAD + f"    host one: int\n{lines}    host two: int\n{lines}"
        self.assertClean(policy, self.LOOKUP)

    def test_one_element_declares_a_name_once(self):
        policy = HEAD + (
            "    host one: int\n"
            "        lookup:\n"
            "            result: found\n"
            "            again: found\n"
        )
        self.assertEqual(
            self.problems(policy, self.LOOKUP),
            [(line_of(policy, "again: found"), "one declares found twice")],
        )

    def test_a_local_name_of_an_element_does_not_reuse_a_top_level_let(self):
        policy = HEAD.replace("describe Crm:", 'let key = "top"\n\ndescribe Crm:') + (
            "    host a: int\n"
            "        read:\n"
            '            let key = "local"\n'
            "            tool: key\n"
        )
        self.assertAt(
            policy,
            'let key = "local"',
            "key names a top-level `let`; a local name may not reuse it",
        )

    def test_a_parameter_that_an_element_reads_does_not_reuse_a_top_level_let(self):
        policy = HEAD.replace("describe Crm:", 'let key = "top"\n\ndescribe Crm:') + (
            "    host a(key: text): int\n        read:\n            tool: key\n"
        )
        self.assertAt(
            policy,
            "host a(key: text)",
            "key names a top-level `let`; a local name may not reuse it",
        )

    def test_a_name_of_an_element_may_be_a_name_of_an_event(self):
        # An element reads no state around an event, so `before` is a name as any
        # other there: a parameter that an element reads, and a name of the element.
        for name in ("before", "after", "actor"):
            policy = HEAD + (
                f"    host a({name}: text): int\n"
                f"        read:\n            tool: {name}\n"
                "    host b: int\n"
                "        read:\n"
                f'            let {name} = "local"\n'
                f"            tool: {name}\n"
            )
            with self.subTest(name=name):
                self.assertClean(policy)

    def test_a_parameter_of_an_entry_without_an_element_is_as_before(self):
        self.assertClean(
            HEAD.replace("describe Crm:", 'let key = "top"\n\ndescribe Crm:')
            + "    host a(key: text): int\n"
        )

    def test_a_host_value_without_parameters_takes_an_element(self):
        self.assertClean(
            HEAD + '    host a: int\n        read:\n            tool: "t"\n'
        )

    def test_an_action_with_several_parameters_gives_each_to_its_element(self):
        self.assertClean(
            HEAD
            + "    action a(startup: int, status: text)\n"
            + "        call:\n"
            + '            tool: "t"\n'
            + "            arguments:\n"
            + '                "id": startup\n'
            + '                "data.status": status\n'
        )


class AsAnyElement(TermElements):
    def test_a_value_of_the_wrong_type(self):
        self.assertAt(
            HEAD + "    host a: int\n        read:\n            tool: 5\n",
            "tool: 5",
            "slot tool is text, not number",
        )

    def test_a_required_slot_left_unset(self):
        self.assertAt(
            HEAD + '    host a: int\n        read:\n            value: "v"\n',
            "read:",
            "read leaves slot tool unset; only a slot of type T? or bool may stay unset",
        )

    def test_a_condition_and_local_names_are_taken_as_in_any_element(self):
        # Vard sets no limit of its own here: the host reads them and decides.
        policy = HEAD + (
            "    host a(startup: int, flagged: bool): bool\n"
            "        read:\n"
            "            let key = startup\n"
            '            tool: "t"\n'
            "            arguments:\n"
            '                "id": key\n'
            '                "mark": 1 when flagged\n'
        )
        nodes = self.clean(policy).served.nodes.values()
        read = next(n for n in nodes if n.element.name == "read")
        self.assertEqual(read.lets, ("key",))
        marked = [n.line for n in nodes if n.when]
        self.assertEqual(marked, [line_of(policy, '"mark"')])


class Specialization(TermElements):
    CHILD = (
        'from "calls.vard" import ServiceCalls\n\n'
        'describe Policy as Gateway from "calls.vard"\n\n'
        "element read as ServiceCalls.read:\n"
        "    cached: bool\n\n"
    )

    def test_a_specialization_stands_where_its_base_stands(self):
        self.assertClean(
            self.CHILD
            + "describe Crm:\n"
            + "    host a: int\n"
            + "        read:\n"
            + '            tool: "t"\n'
            + "            cached: true\n"
        )

    def test_a_specialization_is_reported_in_another_place(self):
        policy = self.CHILD + 'read Top:\n    tool: "t"\n'
        self.assertEqual(
            self.problems(policy),
            [
                (
                    line_of(policy, "read Top"),
                    "read stands under a host entry, and not here",
                )
            ],
        )

    def test_a_specialization_states_no_place_of_its_own(self):
        policy = self.CHILD.replace(
            "element read as ServiceCalls.read:",
            "element read as ServiceCalls.read for host:",
        )
        found = self.problems(policy)
        self.assertEqual(len(found), 1)
        self.assertIn("unsupported or invalid syntax", found[0][1])


class Refinement(TermElements):
    """A file that refines a model cannot give an element to a description or to a
    term of the model, because it cannot declare either again (§7.3)."""

    PARENT = CALLS + (
        "\nhost top(id: int): bool\n\ndescribe Hosts:\n    host flag(id: int): bool\n"
    )

    def test_a_description_of_the_model_written_again_with_an_element(self):
        policy = (
            HEAD.replace("describe Crm:", "describe Hosts:") + '    service: "crm"\n'
        )
        self.assertEqual(
            self.problems(policy, self.PARENT),
            [(1, "Hosts is supplied by both this file and Gateway")],
        )

    def test_a_term_of_the_model_written_again_with_an_element(self):
        policy = HEAD + (
            '    host flag(id: int): bool\n        read:\n            tool: "t"\n'
        )
        self.assertEqual(
            self.problems(policy, self.PARENT),
            [(1, "flag is supplied by both this file and Gateway")],
        )

    def test_a_term_of_the_models_first_description_written_again_with_an_element(self):
        policy = (
            'describe Policy as Gateway from "calls.vard"\n\n'
            'host top(id: int): bool\n    read:\n        tool: "t"\n'
        )
        self.assertEqual(
            self.problems(policy, self.PARENT), [(3, "Gateway declares top")]
        )


class RecordedApart(TermElements):
    def test_these_elements_stand_apart_from_the_elements_of_an_interface(self):
        calls = CALLS + "\n    element panel:\n        title: text  main\n"
        policy = POLICY + '\npanel Home:\n    title: "Home"\n'
        checker = self.clean(policy, calls)
        # The elements as written (vard.written) hold the elements of the interface alone.
        self.assertEqual(
            [n.element.name for n in checker.written.nodes.values()], ["panel"]
        )
        kinds = sorted(n.element.name for n in checker.served.nodes.values())
        self.assertEqual(
            kinds,
            ["argument"] * 6 + ["call", "read", "read", "service"],
        )

    # An element under an entry that sends an event, names a declared element in a
    # `reference` slot, runs an action on it, and places it.
    PROJECT = (
        "describe Model\n\n"
        "codes:\n    denied blocked\n\n"
        "contract c\n    actors: agent\n    default deny: denied\n    events: go\n\n"
        "event go(id: int) by agent:\n    requires:\n        id > 0 else denied\n\n"
        "element card:\n    title: text main\n\n"
        "action open(target: card)\n\n"
        "element note for host:\n"
        "    content: list[element]?\n"
        "    sends: event?\n"
        "    to: card?  reference\n"
        "    then: list[action]?\n\n"
        "host ready(id: int): bool\n"
        "    note:\n"
        "        sends: go(id)\n"
        "        to: Home\n"
        "        then: open Home\n"
        "        content:\n"
        "            Home\n"
        "            card:\n"
        '                title: "Inner"\n\n'
        'card Home:\n    title: "Home"\n'
    )

    def printed(self, command: str) -> dict:
        """What a command of the project prints, as JSON."""
        toml = (
            '[project]\nnotation = 1\nroots = ["model.vard"]\nfiles = ["model.vard"]\n'
        )
        folder = self.written({"model.vard": self.PROJECT, "vard.toml": toml})
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(folder)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = main([command])
        finally:
            os.chdir(before)
        self.assertEqual((code, err.getvalue()), (0, ""))
        return json.loads(out.getvalue())

    # A kind for a host entry whose main slot is a label, and a field with an id.
    LABELLED = (
        "describe Model\n\n"
        "entity Row:\n    id: int identity\n    name: text\n\n"
        "state rows: set[Row]\n\n"
        "element note for host:\n    caption: label  main\n\n"
        "element table:\n    rows: collection  subject\n    columns: list[data_ref]\n\n"
        "element heading:\n    label: label  main\n\n"
    )

    def labelled(self, lines: str) -> application._Checker:
        folder = self.written({"model.vard": self.LABELLED + lines})
        found, checker = application.analyze(
            application.load(str(folder / "model.vard"))
        )
        self.assertEqual([str(d) for d in found], [])
        return checker

    def test_a_label_under_a_term_gives_its_id_no_text(self):
        checker = self.labelled(
            "host ready: bool\n"
            "    note:\n"
            '        caption: Row.id "Host only"\n\n'
            "table Home:\n    rows: rows\n    columns: [id, name]\n"
        )
        # No interface reads the text: the id has none.
        self.assertEqual(checker.labels.said, {})
        self.assertEqual(checker.labels.texts, {})
        # The line keeps the text as its own value.
        (node,) = checker.served.nodes.values()
        (value,) = node.slots["caption"]
        assert isinstance(value, w.Label)
        self.assertEqual((value.ident, value.text), ("Row.id", "Host only"))

    def test_a_label_under_a_term_takes_no_part_in_one_text_for_an_id(self):
        # Two terms and a line of the interface give one id three texts.
        checker = self.labelled(
            "host ready: bool\n"
            "    note:\n"
            '        caption: Row.name "For the host"\n\n'
            "host done: bool\n"
            "    note:\n"
            '        caption: Row.name "For the host, again"\n\n'
            'heading Top:\n    label: Row.name "Name"\n'
        )
        self.assertEqual(checker.labels.said, {"Row.name": "Name"})

    def test_a_label_under_a_term_reads_an_id_that_has_its_text(self):
        checker = self.labelled(
            'heading Top:\n    label: Row.name "Name"\n\n'
            "host ready: bool\n"
            "    note:\n"
            "        caption: Row.name\n"
        )
        (node,) = checker.served.nodes.values()
        (value,) = node.slots["caption"]
        assert isinstance(value, w.Label)
        self.assertEqual((value.ident, value.text), ("Row.name", None))
        self.assertEqual(checker.labels.said, {"Row.name": "Name"})

    def test_each_description_and_entry_names_its_element(self):
        checker = self.clean(POLICY)
        source = next(
            s for p, s in checker.model.files.items() if p.endswith("policy.vard")
        )
        crm = next(d for d in source.describes if d.name == "Crm")
        file = next(p for p in checker.model.files if p.endswith("policy.vard"))
        held = {
            holder.name: checker.served.nodes[checker.served.under[file, holder.line]]
            for holder in (crm, *crm.hosts, *crm.actions)
        }
        self.assertEqual(
            {name: node.element.name for name, node in held.items()},
            {
                "Crm": "service",
                "startup_exists": "read",
                "has_voted": "read",
                "cast_vote": "call",
            },
        )
        self.assertEqual(held["Crm"].line, line_of(POLICY, 'service: "crm"'))

    def test_the_graph_has_no_reference_from_such_an_element(self):
        graph = self.printed("graph")
        self.assertEqual(
            {edge["relation"] for edge in graph["edges"]}, {"contains", "governs"}
        )

    def test_the_cases_list_no_such_element_and_none_inside_it(self):
        plan = self.printed("cases")
        self.assertEqual([e["name"] for e in plan["elements"]], ["Home"])
        self.assertEqual(plan["cases"], [])


class Decide(unittest.TestCase):
    """`vard decide` decides the example's event from host rows, as before."""

    def decide(self, model: Path, voted: list) -> decide.Decision:
        snapshot = {
            "state": {},
            "host": {"startup_exists": [[7, True]], "has_voted": voted},
            "attempt": {
                "actor": "agent",
                "event": "vote_for_startup",
                "args": {
                    "agent": "a",
                    "requester": "ann",
                    "startup": 7,
                    "in_favor": True,
                },
            },
        }
        return decide.decide(str(model), json.dumps(snapshot))

    def outcomes(self, model: Path) -> tuple[tuple[str, str | None], ...]:
        found = [
            self.decide(model, [[7, "ann", False]]),
            self.decide(model, [[7, "ann", True]]),
            self.decide(model, []),
        ]
        return tuple((d.decision, d.code) for d in found)

    EXPECTED = (("admitted", None), ("refused", "already_voted"), ("error", None))

    def test_admitted_refused_and_an_error_for_a_read_without_a_row(self):
        self.assertEqual(self.outcomes(TERMS / "policy.vard"), self.EXPECTED)

    def test_a_state_that_only_an_element_names_is_not_in_force(self):
        # The element is the host's alone, so the decision asks no state for it.
        data = "describe Data\n\nentity Row:\n    id: int identity\n\nstate rows: set[Row]\n"
        root = (
            'from "data.vard" import rows\n\n'
            "describe Root\n\n"
            "codes:\n    denied blocked\n\n"
            "element note for host:\n    source: value main\n\n"
            "host ready: bool\n    note: rows\n\n"
            "contract test\n    actors: agent\n    default deny: denied\n    events: go\n\n"
            "event go() by agent:\n    requires:\n        ready else denied\n"
        )
        snapshot = {
            "state": {},
            "host": {"ready": True},
            "attempt": {"actor": "agent", "event": "go", "args": {}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("data.vard", data), ("root.vard", root)):
                Path(tmp, name).write_text(text, encoding="utf-8")
            found = decide.decide(str(Path(tmp, "root.vard")), json.dumps(snapshot))
        self.assertEqual(
            (found.decision, found.code, found.error), ("admitted", None, None)
        )

    def test_a_copy_with_every_kind_and_slot_renamed_gives_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("calls.vard", CALLS), ("policy.vard", POLICY)):
                Path(tmp, name).write_text(renamed(text), encoding="utf-8")
            model = application.load(str(Path(tmp, "policy.vard")))
            found, checker = application.analyze(model)
            self.assertEqual([str(d) for d in found], [])
            ran = findings.check(checker)
            self.assertEqual(ran.ran, {"ServiceCalls": ("value_and_fields",)})
            self.assertEqual(ran.diagnostics, [])
            self.assertEqual(self.outcomes(Path(tmp, "policy.vard")), self.EXPECTED)


# Every kind and every slot of the example under another name. `title` stays: it is
# Vard's own word for the slot that a quoted text fills (§8.1).
RENAMES = (
    (r"\bservice(?=:| for )", "origin"),
    (r"\bargument\b", "param"),
    (r"\bplace\b", "spot"),
    (r"\bread(?=:| for )", "fetch"),
    (r"\bcall(?=:| for )", "invoke"),
    (r"\bregistry_name\b", "known_as"),
    (r"\bof(?=:)", "holds"),
    (r"\btool(?=:)", "via"),
    (r"\barguments(?=:)", "inputs"),
    (r"\bvalue(?=: )", "result"),
    (r"\bfields(?=:)", "parts"),
    (r"exists value and nonempty fields", "exists result and nonempty parts"),
)
OLD = re.compile(
    r"^\s*(?:element )?(service|argument|place|read|call|registry_name|of|tool|"
    r"arguments|value|fields)\b[^\n]*:",
    re.MULTILINE,
)


def renamed(text: str) -> str:
    for old, new in RENAMES:
        text = re.sub(old, new, text)
    assert not OLD.search(text), OLD.search(text)
    return text


class Requirements(unittest.TestCase):
    def printed(self, entry: str, *names: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        os.chdir(TERMS)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["requirements", entry, *names])
        finally:
            os.chdir(before)
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue()

    def test_an_imported_term_prints_its_element_under_it(self):
        other = (
            "describe Other\n\n"
            "element lookup for host:\n"
            "    endpoint: text\n\n"
            "describe Things:\n"
            "    > What the host reads.\n"
            "    host thing(id: int): bool\n"
            "        > True for a known id.\n"
            "        lookup:\n"
            '            endpoint: "things.get"\n\n'
            "    host unused: int\n"
            "        lookup:\n"
            '            endpoint: "things.unused"\n'
        )
        use = 'describe Use\n\nfrom "other.vard" import thing\n'
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("other.vard", other), ("use.vard", use)):
                Path(tmp, name).write_text(text, encoding="utf-8")
            os.chdir(tmp)
            try:
                with redirect_stdout(out), redirect_stderr(err):
                    code = main(["requirements", "use.vard"])
            finally:
                os.chdir(before)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn(
            "    host thing(id: int): bool\n"
            "        > True for a known id.\n"
            "        lookup:\n"
            '            endpoint: "things.get"\n',
            out.getvalue(),
        )
        self.assertNotIn("unused", out.getvalue())

    def test_a_description_that_only_a_term_brings_prints_its_element(self):
        # What the description states at its own level holds for its terms, so the
        # passage that a term brings keeps the element under the description.
        other = (
            "describe Other\n\n"
            "element system for describe:\n"
            "    name: text  main\n"
            "    region: text?\n\n"
            "describe Things:\n"
            "    > What the host reads.\n"
            "    system:\n"
            '        name: "crm"\n'
            '        region: "eu"\n'
            "    host thing(id: int): bool\n\n"
            "    host unused: int\n"
        )
        use = 'describe Use\n\nfrom "other.vard" import thing\n'
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("other.vard", other), ("use.vard", use)):
                Path(tmp, name).write_text(text, encoding="utf-8")
            os.chdir(tmp)
            try:
                with redirect_stdout(out), redirect_stderr(err):
                    code = main(["requirements", "use.vard"])
            finally:
                os.chdir(before)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn(
            "== other.vard:7 Things prose (imported by use.vard)\n"
            "describe Things:\n"
            "    > What the host reads.\n\n"
            "    system:\n"
            '        name: "crm"\n'
            '        region: "eu"\n\n',
            out.getvalue(),
        )
        self.assertNotIn("unused", out.getvalue())

    def test_a_file_prints_each_element_with_its_description_and_its_terms(self):
        printed = self.printed("policy.vard")
        for lines in (
            '    service: "crm"\n',
            '        read:\n            tool: "crm.startup_voted"\n',
            '        call:\n            tool: "crm.startup_vote"\n',
        ):
            with self.subTest(lines=lines):
                self.assertIn(lines, printed)


if __name__ == "__main__":
    unittest.main()
