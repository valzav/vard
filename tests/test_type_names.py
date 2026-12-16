"""What `type` means (core review of 2026-11-08, shared-core track, step 1): `type NAME:
TYPE` names a type in a contract and in a model, and `A | B` of kinds is a form of type
that only a contract has (docs/language-reference.md §2.3 and §4.4)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from vard import application
from vard import model as m
from vard.check import check, typed
from vard.parse import CompileError, parse_text

HEADER = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

entity Feature:
    note: text

events:
    ready(Feature)
"""


def text_of(source: str) -> str:
    return f"# Probe\n\n```contract\n{HEADER}\n{source}```\n"


def contract_of(source: str) -> m.Contract:
    return parse_text(text_of(source), "probe.md")


def problems(source: str) -> list[str]:
    return [d.message for d in check(contract_of(source)).diagnostics]


def error_of(source: str) -> str:
    try:
        contract_of(source)
    except CompileError as e:
        return e.message
    raise AssertionError("no compile error")


def field_type(source: str, kind: str, name: str) -> m.Type:
    return contract_of(source).kinds[kind].fields[name].type


class ContractAliases(unittest.TestCase):
    def test_an_alias_names_a_scalar_type(self):
        source = (
            "type Sha: sha\n\nentity Commit:\n    head: Sha\n\n"
            "event ready(feature) by spec:\n    requires:\n"
            '        some(c: Commit where c.head == "abc")  else blocked\n'
        )
        self.assertEqual(field_type(source, "Commit", "head"), m.Type("sha"))
        self.assertEqual(problems(source), [])

    def test_an_alias_has_the_tree_of_its_type(self):
        body = (
            "entity Commit:\n    head: {t}\n    seen: {t}?\n    heads: list[{t}]\n\n"
            "event ready(feature) by spec:\n    requires:\n"
            '        some(c: Commit where c.head == "abc")  else blocked\n'
        )
        aliased = typed(contract_of("type Sha: sha\n" + body.format(t="Sha")))
        direct = typed(contract_of("# no alias\n" + body.format(t="sha")))
        self.assertEqual(aliased, direct)

    def test_a_use_keeps_its_own_marks(self):
        source = (
            "type Sha: sha\n\nentity Commit:\n    seen: Sha?\n    heads: list[Sha]\n"
        )
        self.assertEqual(
            field_type(source, "Commit", "seen"), m.Type("sha", optional=True)
        )
        self.assertEqual(
            field_type(source, "Commit", "heads"), m.Type("sha", is_list=True)
        )

    def test_an_alias_names_a_domain_or_a_list(self):
        source = (
            'type State: "open" | "closed"\ntype Notes: list[text]\n\n'
            "entity Ticket:\n    state: State\n    notes: Notes\n"
        )
        self.assertEqual(
            field_type(source, "Ticket", "state"),
            m.Type("text", values=("open", "closed")),
        )
        self.assertEqual(
            field_type(source, "Ticket", "notes"), m.Type("text", is_list=True)
        )

    def test_an_alias_of_an_alias(self):
        source = "type Head: Sha\ntype Sha: sha\n\nentity Commit:\n    head: Head\n"
        self.assertEqual(field_type(source, "Commit", "head"), m.Type("sha"))

    def test_a_let_parameter_takes_an_alias(self):
        source = 'type Sha: sha\n\nlet named(h: Sha) = h == "abc"\n'
        self.assertEqual(contract_of(source).defines["named"].params, (("h", "sha"),))

    def test_an_alias_of_a_kind_stands_where_a_kind_does(self):
        source = (
            "type Target: Feature\n\nrecord Note by spec about Target:\n    text: text\n\n"
            "events:\n    note(Target)\n"
        )
        self.assertEqual(problems(source), [])

    def test_an_alias_takes_no_question_mark(self):
        self.assertEqual(
            error_of("type Sha: sha?\n"),
            "type Sha cannot be optional; write `?` where it is used",
        )

    def test_a_list_alias_is_neither_listed_nor_optional(self):
        aliases = "type Notes: list[text]\n\nentity Ticket:\n"
        self.assertEqual(
            error_of(aliases + "    notes: list[Notes]\n"),
            "a list of lists belongs to application models, not contracts",
        )
        self.assertEqual(
            error_of(aliases + "    notes: Notes?\n"),
            "optional lists are not supported; an absent list is empty",
        )

    def test_an_alias_that_names_itself(self):
        self.assertEqual(
            error_of("type A: B\ntype B: A\n"), "type A refers to itself through B"
        )
        self.assertEqual(error_of("type A: A\n"), "type A refers to itself")
        self.assertEqual(
            error_of("type A: B\ntype B: C\ntype C: B\n"),
            "type B refers to itself through C",
        )

    def test_a_chain_of_aliases_takes_no_stack(self):
        # One alias more than Python's recursion limit: a resolver that took one
        # stack frame per alias would fail on this chain.
        n = sys.getrecursionlimit() + 1
        chain = ["type T0: int", *(f"type T{i}: T{i - 1}" for i in range(1, n))]
        field = f"\nentity Counter:\n    count: T{n - 1}\n"
        for order in (chain, chain[::-1]):
            with self.subTest(first=order[0]):
                source = "\n".join(order) + field
                self.assertEqual(field_type(source, "Counter", "count"), m.Type("int"))
                self.assertEqual(problems(source), [])
                typed(contract_of(source))

    def test_a_kind_alias_inside_another_alias_reads_as_written(self):
        source = (
            "type Alias: Feature\ntype Features: list[Alias]\n\n"
            "entity Bucket:\n    named: Features\n    written: list[Alias]\n"
        )
        listed = m.Type("Alias", is_list=True)
        self.assertEqual(field_type(source, "Bucket", "named"), listed)
        self.assertEqual(field_type(source, "Bucket", "written"), listed)

    def test_an_alias_of_an_undeclared_type_is_reported(self):
        for body in ("Missing", "list[Missing]"):
            with self.subTest(body):
                self.assertIn(
                    "type Revision: type Missing is not declared",
                    problems(f"type Revision: {body}\n"),
                )

    def test_list_set_and_decimal_are_words_of_types(self):
        for word, form in (
            ("list", "list[T]"),
            ("set", "set[T]"),
            ("decimal", "decimal(p, s)"),
        ):
            for source in (
                f"entity {word}\n",
                f"type {word}: text\n",
                f"type {word}: text\ntype Target: {word} | Feature\n",
                f"entity {word}\ntype Target: Feature | {word}\n",
            ):
                with self.subTest(source):
                    self.assertEqual(
                        error_of(source),
                        f"`{word}` is a word of types, as in `{form}`: "
                        "name the kind otherwise",
                    )

    def test_entity_names_every_kind(self):
        for source in (
            "entity Entity\n",
            "type Entity: int\n",
            "type Entity: Feature\n",
        ):
            with self.subTest(source):
                self.assertEqual(
                    error_of(source),
                    "`Entity` names every entity and record kind: name the kind otherwise",
                )

    def test_a_contract_gets_no_hint_meant_for_a_model(self):
        source = "entity Ticket\n\nentity Wrong:\n    type Target: Feature | Ticket\n"
        self.assertNotIn("union of kinds", error_of(source))

    def test_an_alias_takes_a_name_once(self):
        self.assertIn("Feature", error_of("type Feature: sha\n"))


class ModelUnion(unittest.TestCase):
    def test_a_model_reports_a_union_of_kinds(self):
        text = (
            "describe Shop\n\nentity Product:\n    id: int identity\n\n"
            "entity Order:\n    id: int identity\n\n"
            "type Target: Product | Order\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "shop.vard")
            path.write_text(text)
            with self.assertRaises(CompileError) as caught:
                application.load(str(path))
        self.assertEqual(caught.exception.line, 9)
        self.assertEqual(
            caught.exception.message,
            "`Product | Order` is a union of kinds, which only a contract has: a "
            "model's reference points into one state, so name one entity",
        )


if __name__ == "__main__":
    unittest.main()
