"""Types (core review of 2026-11-08, shared-core track, step 5): one grammar rule states
a type, in a contract and in an application model. `text`, `int`, `bool`, a name,
`list[T]`, and `T?` are the shared core; `sha` and a domain `"a" | "b"` belong to a
contract; `text(N)`, `decimal(p, s)`, `date`, `timestamp`, `json`, `set[T]`, and a
qualified name belong to a model (docs/language-reference.md §2.3 and §4.4)."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_application import ApplicationTest, diagnostics, edited

from vard import model as m
from vard.check import check
from vard.parse import CompileError, parse_text

# The fence opens on line 3, so the source's first line is line 4.
SOURCE = """\
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked
    stale(seen: {code})  blocked

events:
    ready(Feature) carries tag: {carried}

entity Feature:
    note: {field}

type Kept: {alias}
"""

# The line of each place that writes a type in SOURCE.
PLACES = {"code": 11, "carried": 14, "field": 17, "alias": 19}
# A field and an alias may bound a text's length; elsewhere `text(N)` does not parse.
STORED = ("field", "alias")


def contract_of(source: str) -> m.Contract:
    return parse_text(f"# Probe\n\n```contract\n{source}```\n", "probe.md")


def source_with(place: str, written: str, declared: str = "") -> str:
    types = dict.fromkeys(PLACES, "text") | {place: written}
    return SOURCE.format(**types) + declared


def error_in(place: str, written: str, declared: str = "") -> tuple[int, str]:
    try:
        contract_of(source_with(place, written, declared))
    except CompileError as e:
        return e.line, e.message
    raise AssertionError("no compile error")


# Each word of types with the form it writes, and the message for a use of it alone.
WORDS = {"list": "list[T]", "set": "set[T]", "decimal": "decimal(p, s)"}


def word_message(word: str) -> str:
    return (
        f"`{word}` is a word of types, as in `{WORDS[word]}`: name the kind otherwise"
    )


def words_as_types():
    """Each word of types, written as a type alone, optional, and in a list."""
    for word in WORDS:
        for written in (word, f"{word}?", f"list[{word}]"):
            yield word, written


def problems_in(place: str, written: str, declared: str = "") -> list[tuple[int, str]]:
    contract = contract_of(source_with(place, written, declared))
    return [(d.line, d.message) for d in check(contract).diagnostics]


class ContractTypes(unittest.TestCase):
    def test_a_contract_reads_the_shared_core_and_its_own_types(self):
        contract = contract_of(
            "contract probe\n    actors: spec\n    default deny: blocked\n"
            "    missing citation: blocked\n\n"
            "codes:\n    blocked  blocked\n\nevents:\n    ready(Feature)\n\n"
            'type Stage: "draft" | "final"\n\n'
            "entity Feature:\n"
            "    title: text\n    count: int?\n    done: bool\n    parent: Feature?\n"
            "    tags: list[text]\n    others: list[Feature]\n"
            '    head: sha  live\n    state: "open" | "closed"\n'
            '    modes: list["fast" | "slow"]\n    stages: list[Stage]\n'
        )
        fields = {n: f.type for n, f in contract.kinds["Feature"].fields.items()}
        self.assertEqual(
            fields,
            {
                "title": m.Type("text"),
                "count": m.Type("int", optional=True),
                "done": m.Type("bool"),
                "parent": m.Type("Feature", optional=True),
                "tags": m.Type("text", is_list=True),
                "others": m.Type("Feature", is_list=True),
                "head": m.Type("sha"),
                "state": m.Type("text", values=("open", "closed")),
                "modes": m.Type("text", is_list=True, values=("fast", "slow")),
                "stages": m.Type("text", is_list=True, values=("draft", "final")),
            },
        )
        self.assertEqual([d.message for d in check(contract).diagnostics], [])

    def test_a_contract_reports_the_parts_of_a_model_type(self):
        models = "belongs to application models, not contracts"
        for written, message, places in (
            ("text(32)", f"`text(32)` {models}", STORED),
            ("text(32)?", f"`text(32)` {models}", STORED),
            ("decimal(15, 2)", f"`decimal(15, 2)` {models}", PLACES),
            ("set[text]", f"`set[T]` {models}; a contract writes `list[T]`", PLACES),
            ("Data.Item", f"a qualified name such as `Data.Item` {models}", PLACES),
            ("list[list[text]]", f"a list of lists {models}", PLACES),
            ("list[text?]", f"a list of values that may be missing {models}", PLACES),
        ):
            for place in places:
                with self.subTest(written=written, place=place):
                    self.assertEqual(error_in(place, written), (PLACES[place], message))

    def test_a_contract_reports_a_model_scalar_that_names_no_declaration(self):
        models = "belongs to application models, not contracts"
        for written, name in (
            ("date", "date"),
            ("timestamp?", "timestamp"),
            ("json", "json"),
            ("list[date]", "date"),
        ):
            for place, line in PLACES.items():
                if written.endswith("?") and place == "alias":
                    continue  # an alias takes no `?`
                with self.subTest(written=written, place=place):
                    self.assertEqual(
                        problems_in(place, written), [(line, f"`{name}` {models}")]
                    )

    def test_a_contract_may_declare_a_name_of_a_model_scalar(self):
        for declared in (
            "\ntype date: text\n",
            "\nentity timestamp:\n    at: int\n",
            '\ntype json: "a" | "b"\n',
        ):
            name = declared.split()[1].rstrip(":")
            for place in PLACES:
                with self.subTest(declared=declared, place=place):
                    self.assertEqual(problems_in(place, name, declared), [])

    def test_a_contract_reports_a_word_of_types_where_a_type_uses_it(self):
        # The declaration of the word, after the use, does not change the report.
        for declared in ("", "\ntype {}: text\n"):
            for word, written in words_as_types():
                for place, line in PLACES.items():
                    if written.endswith("?") and place == "alias":
                        continue  # an alias takes no `?`
                    with self.subTest(declared=declared, written=written, place=place):
                        self.assertEqual(
                            error_in(place, written, declared.format(word)),
                            (line, word_message(word)),
                        )

    def test_a_list_stays_present(self):
        message = "optional lists are not supported; an absent list is empty"
        for place, line in PLACES.items():
            with self.subTest(place=place):
                self.assertEqual(error_in(place, "list[text]?"), (line, message))


# Each place that writes a type in a model: its file, the text that changes,
# and the text with `{}` where the type goes.
MODEL_PLACES = {
    "field": ("model.vard", "    note: text?\n", "    note: {}\n"),
    "alias": (
        "model.vard",
        "type Money: decimal(15, 2)\n",
        "type Money: decimal(15, 2)\ntype Kept: {}\n",
    ),
    "struct": (
        "model.vard",
        "\nentity Order:\n",
        "\nstruct Kept:\n    x: {}\n\nentity Order:\n",
    ),
    "code": (
        "model.vard",
        "    interns    blocked\n",
        "    interns    blocked\n    stale(x: {})  blocked\n",
    ),
    "param": (
        "actions.vard",
        "create_order(total: Money)",
        "create_order(total: Money, x: {})",
    ),
    "host": (
        "actions.vard",
        "    host has_lines",
        "    host kept: {}\n    host has_lines",
    ),
}


class ModelTypes(ApplicationTest):
    def found(
        self, place: str, written: str, declared: str = ""
    ) -> list[tuple[str, int, str]]:
        """The diagnostics with the type written in place, and declared at the end of
        model.vard."""
        file, old, new = MODEL_PLACES[place]
        files = edited()
        self.assertEqual(files[file].count(old), 1, old)
        files[file] = files[file].replace(old, new.format(written))
        files["model.vard"] += "\n" + declared
        return [(Path(d.file).name, d.line, d.message) for d in diagnostics(files)]

    def line_of(self, place: str) -> int:
        file, old, new = MODEL_PLACES[place]
        text = edited()[file].replace(old, new.format("@"))
        return next(i for i, x in enumerate(text.splitlines(), 1) if "@" in x)

    def test_a_model_reports_the_parts_of_a_contract_type(self):
        contracts = "belongs to contracts, not application models"
        sha = f"`sha` {contracts}; a model writes `text`"
        domain = f'a domain such as `"a" | "b"` {contracts}; a model declares an `enum`'
        for written, message in (
            ("sha", sha),
            ("sha?", sha),
            ("list[sha]", sha),
            ('"a" | "b"', domain),
            ('"a" | "b"?', domain),
            ('list["a" | "b"]', domain),
        ):
            for place, (file, _, _) in MODEL_PLACES.items():
                if written.endswith("?") and place == "alias":
                    continue  # an alias takes no `?`
                with self.subTest(written=written, place=place):
                    self.assertEqual(
                        self.found(place, written),
                        [(file, self.line_of(place), message)],
                    )

    def test_a_model_may_declare_a_type_named_sha(self):
        for declared in ("type sha: text\n", "struct sha:\n    at: int\n"):
            for place in MODEL_PLACES:
                with self.subTest(declared=declared, place=place):
                    found = self.found(place, "sha", declared)
                    self.assertEqual(found, [])

    def test_a_model_reports_a_word_of_types_where_a_type_uses_it(self):
        for word, written in words_as_types():
            for place, (file, _, _) in MODEL_PLACES.items():
                if written.endswith("?") and place == "alias":
                    continue  # an alias takes no `?`
                with self.subTest(written=written, place=place):
                    self.assertEqual(
                        self.found(place, written),
                        [(file, self.line_of(place), word_message(word))],
                    )

    def test_a_model_reports_a_declaration_named_a_word_of_types(self):
        for word in WORDS:
            for declared in (
                f"type {word}: text\n",
                f"struct {word}:\n    at: int\n",
                f"enum {word}:\n    a\n",
                f"entity {word}:\n    id: int identity\n",
                f"input {word}: partial Order\n",
            ):
                with self.subTest(declared=declared):
                    files = edited()
                    files["model.vard"] += "\n" + declared
                    line = (
                        files["model.vard"].splitlines().index(declared.split("\n")[0])
                    )
                    found = [(d.line, d.message) for d in diagnostics(files)]
                    self.assertEqual(found, [(line + 1, word_message(word))])

    def test_a_model_reports_a_domain_written_as_a_slot_type(self):
        cards = "describe Cards:\n    element card:\n        mode: {}\n"
        domain = (
            'a domain such as `"a" | "b"` belongs to contracts, not application '
            "models; a model declares an `enum`"
        )
        for written in ('"a" | "b"', '"a" | "b"?'):
            with self.subTest(written):
                files = edited(**{"cards.vard": cards.format(written)})
                found = [(d.line, d.message) for d in diagnostics(files, "cards.vard")]
                self.assertEqual(found, [(3, domain)])
        # One quoted text describes the slot's value in place of a type.
        files = edited(**{"cards.vard": cards.format('"The mode of the card"')})
        self.assertEqual(diagnostics(files, "cards.vard"), [])

    def test_a_model_reads_the_shared_core_and_its_own_types(self):
        for written in ("text", "int", "bool", "Order", "list[text]", "Status"):
            for place in MODEL_PLACES:
                with self.subTest(written=written, place=place):
                    self.assertEqual(self.found(place, written), [])


if __name__ == "__main__":
    unittest.main()
