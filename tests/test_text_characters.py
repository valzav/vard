"""`length(t)` and `made_of(t, ...)`: the characters of a text (docs/language-reference.md §5.2). A character is one Unicode code point and no byte of UTF-8, so these tests spell texts whose characters take two, three, and four bytes each."""

from __future__ import annotations

import json
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

from test_model_scenarios import Case, failed_lines

from vard import app_evaluator, decide, texts
from vard.unicode import RANGES

MODEL = """\
describe Directory

codes:
    not_permitted    blocked
    slug_length      blocked
    slug_characters  blocked
    name_length      blocked
    name_characters  blocked

entity Company:
    slug: text identity
    name: text
    note: text?

state companies: set[Company]

contract directory
    actors: administrator
    default deny: not_permitted
    events: add_company

event add_company(slug: text, name: text) by administrator:
    requires:
        length(slug) >= 1 and length(slug) <= 8  else slug_length
        made_of(slug, "abcdefghijklmnopqrstuvwxyz", "0123456789-")  else slug_characters
        length(name) <= 6  else name_length
        made_of(name, letters, digits, " .,-'’&!")  else name_characters
    ensures:
        after.companies == before.companies + {Company(slug: slug, name: name)}
"""
REFUSED = {
    "slug_length": ['slug == ""', 'slug == "lumen-works"'],
    "slug_characters": [
        'slug == "Lumen"',
        'slug == "lu_men"',
        'slug == "lu men"',
        'slug == "lumén"',
        'slug == "лумен"',
        'slug == "٣٤"',
    ],
    # Seven letters of two bytes each.
    "name_length": ['name == "яяяяяяя"'],
    "name_characters": [
        'name == "Lu@men"',
        'name == "Lu/men"',
        'name == "Lu(1)"',
        'name == "Lu_men"',
        'name == "Lu 🚀"',
    ],
}
# Each of these is admitted. The slug has eight characters. The names have six
# characters at most: six letters of two bytes each, letters of three bytes, a letter
# with a mark that combines with it, digits of another script, and each of the
# characters that the rule lists.
ADMITTED = {
    "slug": ["lumen-99", "a", "42"],
    "name": [
        "яяяяяя",
        "桜商店",
        "नया",
        "น้ำ",
        "Lu ٣٤",
        "L, M.",
        "D'Or!",
        "D’Or",
        "A & B",
        "A-B",
        "a  b",
        "",
    ],
}


def scenarios() -> str:
    lines = [
        'describe DirectoryScenarios as Directory from "directory.vard"',
        "",
        'scenario "A company is added":',
        "    given companies == {}",
        '    when add_company(slug: "lumen-9", name: "Lumen") by administrator',
        '    then after.companies == {Company(slug: "lumen-9", name: "Lumen")}',
    ]
    for code, cases in REFUSED.items():
        lines += [f"    refused {code} if {case}" for case in cases]
    for parameter, values in ADMITTED.items():
        for i, value in enumerate(values, 1):
            slug = value if parameter == "slug" else "lumen-9"
            name = value if parameter == "name" else "Lumen"
            lines += [
                "",
                f'scenario "A {parameter} that is admitted, {i}":',
                "    given companies == {}",
                f'    when add_company(slug: "{slug}", name: "{name}") by administrator',
                "    then admitted",
            ]
    return "\n".join(lines) + "\n"


SCENARIOS = scenarios()
COUNT = 1 + sum(len(values) for values in ADMITTED.values())
LINES = COUNT + sum(len(cases) for cases in REFUSED.values())


def files(*changes: tuple[str, str]) -> dict[str, str]:
    model = MODEL
    for old, new in changes:
        assert model.count(old) == 1, old
        model = model.replace(old, new)
    return {"directory.vard": model, "directory_scenarios.vard": SCENARIOS}


class Scenarios(Case):
    def test_each_rule_holds_and_fails_where_its_text_does(self):
        code, out = self.scenarios(files(), "directory_scenarios.vard")
        self.assertEqual(code, 0, out)
        self.assertIn(
            f"{COUNT} of {COUNT} scenarios pass; {LINES} of {LINES} lines pass", out
        )

    def test_a_rule_that_is_dropped_fails_its_refused_lines(self):
        for line in MODEL.splitlines(keepends=True):
            code = line.split("else ")[-1].strip()
            if code not in REFUSED:
                continue
            with self.subTest(code):
                found, out = self.scenarios(
                    files((line, "")), "directory_scenarios.vard"
                )
                self.assertEqual(found, 1, out)
                self.assertEqual(
                    failed_lines(out), [f"refused {code} if {c}" for c in REFUSED[code]]
                )

    def test_a_length_counts_characters_and_not_bytes(self):
        # Six letters take twelve bytes: a length in bytes refuses the name.
        scenario = """\
describe DirectoryScenarios as Directory from "directory.vard"

scenario "Six letters of two bytes each":
    given companies == {}
    when add_company(slug: "a", name: "яяяяяя") by administrator
    then admitted
    refused name_length if name == "яяяяяяя"
"""
        code, out = self.scenarios(
            {"directory.vard": MODEL, "directory_scenarios.vard": scenario},
            "directory_scenarios.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 2 of 2 lines pass", out)

    def test_a_length_is_a_number_that_a_rule_computes_with(self):
        line = "        length(name) <= 6  else name_length\n"
        new = "        length(name) + length(slug) <= 13  else name_length\n"
        scenario = """\
describe DirectoryScenarios as Directory from "directory.vard"

scenario "The two lengths are added":
    given companies == {}
    when add_company(slug: "abcdefg", name: "яяяяяя") by administrator
    then admitted
    refused name_length if slug == "abcdefgh"
    refused name_length if name == "яяяяяяя"
"""
        code, out = self.scenarios(
            {**files((line, new)), "directory_scenarios.vard": scenario},
            "directory_scenarios.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 3 of 3 lines pass", out)

    def test_a_refinement_and_a_let_read_the_characters_of_a_text(self):
        model = MODEL.replace(
            "contract directory\n",
            'let plain(t: text) = made_of(t, letters, " ") and length(t) >= 2\n\n'
            "contract directory\n",
        ).replace(
            "event add_company(slug: text, name: text) by administrator:\n    requires:\n",
            "event add_company(\n"
            '    slug: text where not made_of(value, digits) or value == "" '
            "else slug_characters,\n"
            "    name: text\n"
            ") by administrator:\n    requires:\n"
            "        plain(name)  else name_characters\n",
        )
        scenario = """\
describe DirectoryScenarios as Directory from "directory.vard"

scenario "A refinement and a definition":
    given companies == {}
    when add_company(slug: "a1", name: "Lu men") by administrator
    then admitted
    refused slug_characters if slug == "42"
    refused name_characters if name == "L"
    refused name_characters if name == "Lu-men"
"""
        code, out = self.scenarios(
            {"directory.vard": model, "directory_scenarios.vard": scenario},
            "directory_scenarios.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 4 of 4 lines pass", out)

    def test_a_text_with_the_character_zero_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "directory.vard")
            path.write_text(MODEL)
            for where, state, args, code in (
                ("a name", {}, {"slug": "a", "name": "a\0!"}, "name_characters"),
                ("a slug", {}, {"slug": "a\0!", "name": "a"}, "slug_characters"),
                (
                    "a field of the state",
                    {"b": {"name": "b\0"}},
                    {"slug": "a", "name": "a"},
                    None,
                ),
                (
                    "a key of the state",
                    {"b\0": {"name": "b"}},
                    {"slug": "a", "name": "a"},
                    None,
                ),
            ):
                with self.subTest(where):
                    attempt = {"event": "add_company", "actor": "administrator"}
                    snapshot = {
                        "state": {"companies": state},
                        "attempt": {**attempt, "args": args},
                    }
                    found = decide.decide(str(path), json.dumps(snapshot))
                    self.assertIsNone(found.error)
                    self.assertEqual(found.code, code, found)


class Checks(Case):
    def problem(self, old: str, new: str) -> str:
        code, problems = self.problems(files((old, new)), "directory.vard")
        self.assertEqual(code, 1, problems)
        return " ".join(problems)

    def test_the_model_checks(self):
        self.assertEqual(self.problems(files(), "directory.vard"), (0, []))

    def test_a_length_takes_one_text_that_is_present(self):
        line = "        length(name) <= 6  else name_length\n"
        for new, problem in (
            ("length(6) <= 6", "length needs a text, not number"),
            ("length(name, slug) <= 6", "length takes 1 argument, not 2"),
            ("length(before.companies[slug].note) <= 6", "may be missing"),
            ('length(name) == "6"', "cannot compare number with text"),
        ):
            with self.subTest(new):
                found = self.problem(line, f"        {new}  else name_length\n")
                self.assertIn(problem, found)

    def test_made_of_takes_a_text_and_sets_of_characters(self):
        line = '        made_of(name, letters, digits, " .,-\'’&!")  else name_characters\n'
        for new, problem in (
            (
                "made_of(name)",
                "made_of takes a text and at least one set of characters, not 1 argument",
            ),
            (
                "made_of(name, 6)",
                "made_of needs texts, `letters`, or `digits`, not number",
            ),
            (
                "made_of(6, letters)",
                "made_of needs texts, `letters`, or `digits`, not number",
            ),
            ("made_of(name, with: letters)", "made_of has no parameter with"),
            ('made_of(before.companies[slug].note, "a")', "may be missing"),
        ):
            with self.subTest(new):
                found = self.problem(line, f"        {new}  else name_characters\n")
                self.assertIn(problem, found)

    def test_a_word_of_a_set_that_also_names_a_value_is_reported(self):
        found = self.problem(
            "event add_company(slug: text, name: text) by administrator:\n",
            "event add_company(slug: text, name: text, digits: text) by administrator:\n",
        )
        self.assertIn(
            "`digits` in made_of is a set of characters, and digits also names a value "
            "here; rename the value",
            found,
        )

    def test_an_insertion_of_a_quoted_text_reads_the_words_as_sets_too(self):
        contract = "contract directory\n"
        shown = 'let shown(name: text) = "{if made_of(name, letters) then 1 else 0}"\n'
        found = self.problems(
            files((contract, f"{shown}\n{contract}")), "directory.vard"
        )
        self.assertEqual(found, (0, []))
        named = shown.replace("name: text", "name: text, letters: text")
        code, problems = self.problems(
            files((contract, f"{named}\n{contract}")), "directory.vard"
        )
        self.assertEqual(code, 1, problems)
        self.assertIn("`letters` in made_of is a set of characters", " ".join(problems))

    def test_outside_made_of_the_words_are_ordinary_names(self):
        changes = (
            (
                "event add_company(slug: text, name: text) by administrator:\n",
                "event add_company(slug: text, name: text, letters: text) by administrator:\n",
            ),
            (
                '        made_of(name, letters, digits, " .,-\'’&!")  else name_characters\n',
                "        contains(letters, name)  else name_characters\n",
            ),
        )
        self.assertEqual(self.problems(files(*changes), "directory.vard"), (0, []))
        # The first argument of made_of is a text, so there the word is a name too.
        first = (
            changes[0],
            (changes[1][0], changes[1][1].replace("contains", "made_of")),
        )
        self.assertEqual(self.problems(files(*first), "directory.vard"), (0, []))

    def test_no_declaration_takes_the_name_of_either_function(self):
        for new, problem in (
            ("let length(t: text) = 1\n", "length"),
            ("let made_of(t: text) = true\n", "made_of"),
            (
                "struct length:\n    n: int\n",
                "struct length takes the name of a built-in",
            ),
            (
                "describe Server:\n    host made_of(t: text): bool\n",
                "host value made_of takes the name of a built-in",
            ),
        ):
            with self.subTest(new):
                found = self.problem(
                    "contract directory\n", f"{new}\ncontract directory\n"
                )
                self.assertIn(problem, found)


PROBE = """\
describe Probe

codes:
    not_permitted  blocked
    other_length   blocked
    not_made_of    blocked

entity Note:
    text: text identity

state notes: set[Note]

contract probe
    actors: administrator
    default deny: not_permitted
    events: read

event read(given: text, count: int) by administrator:
    requires:
        length(given) == count  else other_length
        made_of(given{sets})  else not_made_of
    ensures:
        after.notes == before.notes
"""


class Characters(unittest.TestCase):
    """What `length` and `made_of` say of one text, as `vard decide` answers."""

    def code(self, text: str, count: int, sets: str) -> str | None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(PROBE.replace("{sets}", sets))
            attempt = {
                "event": "read",
                "actor": "administrator",
                "args": {"given": text, "count": count},
            }
            snapshot = {"state": {"notes": {}}, "attempt": attempt}
            found = decide.decide(str(path), json.dumps(snapshot))
        self.assertIn(found.decision, ("admitted", "refused"), found)
        return found.code

    def test_the_table_is_that_of_this_unicode(self):
        # Only a Python of the table's Unicode can write the table or judge it. Python
        # 3.13, which .python-version names, must be one, so a table that nothing judges
        # fails there. Every other Python reads the same table, so it decides the same.
        judge = sys.version_info[:2] == (3, 13)
        if not judge and unicodedata.unidata_version != texts.UNICODE:
            with self.assertRaisesRegex(ValueError, "run a Python of that version"):
                texts.module()
            return
        written = Path(texts.__file__).with_name("unicode.py")
        self.assertEqual(written.read_text(), texts.module())
        wrong = [
            f"U+{point:04X}"
            for point in range(sys.maxunicode + 1)
            for word in RANGES
            if app_evaluator.within(RANGES[word], chr(point))
            != texts.holds(word, chr(point))
        ]
        self.assertEqual(wrong, [])

    def test_a_length_counts_code_points(self):
        for text in ("", "a", "мир", "桜商店", "🚀", "\u00e9", "e\u0301", "a🚀я桜"):
            with self.subTest(text):
                # The text is made of its own characters, so only the length decides.
                itself = f', "{text}"'
                self.assertIsNone(self.code(text, len(text), itself))
                wrong = len(text.encode()) + 1
                self.assertEqual(self.code(text, wrong, itself), "other_length")

    def test_a_text_is_made_of_the_characters_of_its_sets(self):
        for text, sets, expected in (
            ("", ', ""', True),
            ("", ', letters, digits, "abc"', True),
            ("abc", ', "cba"', True),
            ("abd", ', "cba"', False),
            ("a-z", ', "a-z"', True),
            ("b", ', "a-z"', False),
            ("мир", ", letters", True),
            ("мир", ", digits", False),
            ("мир 42", ', letters, digits, " "', True),
            ("мир 42", ', letters, " "', False),
            # A letter and the mark that combines with it.
            ("e\u0301", ", letters", True),
            ("٣٤", ", digits", True),
            # A superscript is a number, and no decimal digit.
            ("²", ", digits", False),
            # A Roman numeral is a letter number, category Nl.
            ("Ⅳ", ", letters, digits", False),
            ("🚀", ', letters, digits, " .,-"', False),
            ("🚀", ', "🚀"', True),
            # A letter and a digit beyond the first plane of Unicode.
            ("\U00010400", ", letters", True),
            ("\U00010400", ", digits", False),
            ("\U0001d7ce", ", digits", True),
            ("\U0001d7ce", ", letters", False),
            ("O’Neil", ', letters, "’"', True),
            ("O’Neil", ', letters, "\'"', False),
        ):
            with self.subTest(text=text, sets=sets):
                found = self.code(text, len(text), sets)
                self.assertEqual(found, None if expected else "not_made_of")

    def test_the_character_zero_is_one_character_of_no_set(self):
        # The length holds, so only `made_of` refuses; with another count the length refuses first.
        self.assertEqual(self.code("a\0b", 3, ", letters"), "not_made_of")
        self.assertEqual(self.code("a\0b", 1, ", letters"), "other_length")


VALUES = """\
describe Probe

codes:
    not_permitted  blocked
    differs        blocked
    same           blocked
    found(starts: bool?, ends: bool?, made: bool?)  blocked

entity Note:
    id: int identity
    plain: bool

state notes: set[Note]

contract probe
    actors: administrator
    default deny: not_permitted
    events: read, filled, show, keep

event read(given: text, part: text, flag: bool) by administrator:
    requires:
        {line}

event filled(given: text?, part: text, flag: bool) by administrator:
    requires:
        (contains(given, part) ?? true) == flag  else differs
        (made_of(given, part, digits) ?? false) != flag  else same

event show(given: text?, part: text) by administrator:
    requires:
        false  else found(starts_with(given, part), ends_with(given, part), made_of(given, part, digits))

event keep(title: text) by administrator:
    let note = Note(id: 1, plain: made_of(title, letters))
    requires:
        note.plain  else differs
        (if contains(title, "a") then 1 else 2) == 1  else same
"""


class Values(unittest.TestCase):
    """A test of a text as a value: `true` or `false`, and missing where a text that it reads is missing (docs/language-reference.md §5.3)."""

    def decide(self, source: str, event: str, args: dict):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(source)
            attempt = {"event": event, "actor": "administrator", "args": args}
            snapshot = {"state": {"notes": {}}, "attempt": attempt}
            found = decide.decide(str(path), json.dumps(snapshot))
        self.assertIn(found.decision, ("admitted", "refused"), found)
        return found

    def code(self, line: str, given: str, part: str, flag: bool) -> str | None:
        args = {"given": given, "part": part, "flag": flag}
        return self.decide(VALUES.replace("{line}", line), "read", args).code

    def test_a_test_of_a_text_is_compared_as_a_bool(self):
        for test, given, part, holds in (
            ("contains", "a draft", "draft", True),
            ("contains", "a draft", "final", False),
            ("starts_with", "a draft", "a ", True),
            ("starts_with", "a draft", "draft", False),
            ("ends_with", "a draft", "draft", True),
            ("ends_with", "a draft", "a ", False),
        ):
            line = f"{test}(given, part) == flag  else differs"
            with self.subTest(test=test, part=part):
                self.assertIsNone(self.code(line, given, part, holds))
                self.assertEqual(self.code(line, given, part, not holds), "differs")
        line = "made_of(given, part, digits) == flag  else differs"
        self.assertIsNone(self.code(line, "a1b2", "ab", True))
        self.assertEqual(self.code(line, "a1b2", "a", True), "differs")
        self.assertIsNone(self.code(line, "a1b2", "a", False))

    def test_a_test_of_a_missing_text_is_missing(self):
        # `??` gives the value that stands for a missing one: `true` for `contains` and `false` for `made_of`.
        source = VALUES.replace("{line}", "true  else differs")

        def code(flag: bool, given: str | None) -> str | None:
            args = {"part": "a", "flag": flag} | (
                {} if given is None else {"given": given}
            )
            return self.decide(source, "filled", args).code

        self.assertIsNone(code(True, None))
        self.assertEqual(code(False, None), "differs")
        # With the text, each test says what it finds: `contains` does not hold of "b", and `made_of` does not either.
        self.assertEqual(code(True, "b"), "differs")
        self.assertEqual(code(False, "b"), "same")
        self.assertIsNone(code(True, "ab1"))
        self.assertEqual(code(True, "a1"), "same")

    def test_a_test_of_a_text_is_an_argument_of_a_code(self):
        source = VALUES.replace("{line}", "true  else differs")
        found = self.decide(source, "show", {"given": "a1", "part": "a"})
        values = {"starts": True, "ends": False, "made": True}
        self.assertEqual(found.arguments[0]["values"], values)
        found = self.decide(source, "show", {"part": "a"})
        values = {"starts": None, "ends": None, "made": None}
        self.assertEqual(found.arguments[0]["values"], values)

    def test_a_test_of_a_text_is_the_value_of_a_field_and_a_condition_of_a_choice(self):
        source = VALUES.replace("{line}", "true  else differs")
        self.assertIsNone(self.decide(source, "keep", {"title": "abc"}).code)
        self.assertEqual(self.decide(source, "keep", {"title": "a1"}).code, "differs")
        self.assertEqual(self.decide(source, "keep", {"title": "xyz"}).code, "same")


if __name__ == "__main__":
    unittest.main()
