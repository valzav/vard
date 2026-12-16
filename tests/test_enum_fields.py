"""Enum values that carry fields: the syntax, the rule that only a test of a value
reads its fields, how a value is built, and what does not take such an enum."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import application, asked
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema

BASE = """\
contract probe
    actors: staff
    default deny: not_permitted

codes:
    not_permitted blocked
    refused blocked

enum Kind:
    person
    team

enum Status:
    open
    closed

enum Matcher:
    any
    one_of:
        kinds: set[Kind]
    named, label "Named":
        name: text(20) where value != "" else refused
        note: text?
        size: int = 1

enum Other:
    any
    named:
        name: int

struct Holder:
    matcher: Matcher
    maybe: Matcher?

entity Item:
    id: int identity
    status: Status

state items: set[Item]
"""


def problems(extra: str = "", base: str = BASE) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        path.write_text(model_file(base + extra))
        return [d.message for d in application.check(application.load(str(path)))]


class Declaring(unittest.TestCase):
    def test_a_model_with_fields_on_enum_values_checks(self):
        self.assertEqual(problems(), [])

    def test_a_quoted_value_carries_no_fields(self):
        with self.assertRaises(CompileError):
            problems('\nenum Bad:\n    "a b":\n        x: int\n')

    def test_a_value_needs_at_least_one_field_in_its_block(self):
        with self.assertRaises(CompileError):
            problems("\nenum Bad:\n    a:\n")

    def test_the_fields_of_a_value_check_as_the_fields_of_a_struct(self):
        found = problems("\nenum Bad:\n    a:\n        x: int\n        x: nothing\n")
        self.assertIn("Bad.a declares field x twice", found)
        self.assertTrue(any("nothing" in p for p in found), found)

    def test_a_field_of_a_value_is_no_key_live_or_labelled(self):
        found = problems(
            "\nenum Bad:\n    a:\n"
            "        x: int identity\n"
            "        y: int live\n"
            '        z: int, label "Z"\n'
        )
        for word, name in (("identity", "x"), ("live", "y"), ("label", "z")):
            self.assertIn(
                f"Bad.a.{name}: a field of an enum value takes no {word}", found
            )

    def test_a_key_field_cannot_hold_an_enum_with_fields(self):
        found = problems("\nentity Bad:\n    m: Matcher identity\n")
        self.assertIn("identity field Bad.m cannot hold Matcher", found)

    def test_a_key_field_may_hold_an_enum_without_fields(self):
        self.assertEqual(problems("\nentity Fine:\n    s: Status identity\n"), [])


class Reading(unittest.TestCase):
    def accepts(self, body: str) -> None:
        self.assertEqual(
            problems(f"\nlet f(m: Matcher, k: Kind, h: Holder) = {body}\n"), []
        )

    def refuses(self, body: str, fragment: str) -> None:
        found = problems(f"\nlet f(m: Matcher, k: Kind, h: Holder) = {body}\n")
        self.assertTrue(any(fragment in p for p in found), found)

    def test_a_test_with_and_reads_the_field(self):
        self.accepts('m == "one_of" and k in m.kinds')

    def test_the_test_may_stand_on_either_side(self):
        self.accepts('"one_of" == m and k in m.kinds')

    def test_the_value_any_or_a_test_reads_the_field(self):
        self.accepts('m == "any" or (m == "one_of" and k in m.kinds)')

    def test_an_implication_reads_the_field(self):
        self.accepts('m != "one_of" or k in m.kinds')
        self.accepts('not (m == "one_of") or k in m.kinds')

    def test_the_then_branch_of_a_test_reads_the_field(self):
        self.accepts('if m == "one_of" then k in m.kinds else false')

    def test_a_read_without_a_test_is_an_error(self):
        self.refuses("k in m.kinds", '`m.kinds` needs a test first: `m == "one_of"`')

    def test_a_fallback_without_a_test_is_an_error(self):
        self.refuses('(m.name ?? "x") != ""', "`m.name` needs a test first")

    def test_exists_without_a_test_is_an_error(self):
        self.refuses("exists m.name", "`m.name` needs a test first")

    def test_a_marked_read_without_a_test_is_an_error(self):
        self.refuses('m.name? == "x"', "`m.name` needs a test first")

    def test_a_test_of_another_value_reads_nothing(self):
        self.refuses('m == "any" and k in m.kinds', "needs a test first")

    def test_the_else_branch_reads_nothing(self):
        self.refuses('if m == "any" then false else k in m.kinds', "needs a test first")

    def test_a_list_of_values_reads_nothing(self):
        self.refuses('m in ["named", "one_of"] and k in m.kinds', "needs a test first")

    def test_either_of_two_values_reads_nothing(self):
        self.refuses(
            '(m == "named" or m == "one_of") and k in m.kinds', "needs a test first"
        )

    def test_a_test_of_one_value_reads_nothing_of_another(self):
        self.refuses('m == "named" and k in m.kinds', "needs a test first")

    def test_a_lookup_is_tested_by_its_key(self):
        found = problems(
            "\nentity Stored:\n    id: int identity\n    m: Matcher\n"
            "\nstate stored: set[Stored]\n"
            "\nlet f(i: int, k: Kind) = exists stored[i]"
            ' and stored[i].m == "one_of" and k in stored[i].m.kinds\n'
            "\nlet g(i: int, j: int, k: Kind) = exists stored[i] and exists stored[j]"
            ' and stored[i].m == "one_of" and k in stored[j].m.kinds\n'
        )
        self.assertEqual(len(found), 1, found)
        self.assertIn("`stored[j].m.kinds` needs a test first", found[0])

    def test_a_nested_value_is_tested_at_each_level(self):
        extra = (
            "\nenum Outer:\n    plain\n    wrapped:\n        inner: Matcher\n"
            "\nlet f(o: Outer, k: Kind) ="
            ' o == "wrapped" and o.inner == "one_of" and k in o.inner.kinds\n'
        )
        self.assertEqual(problems(extra), [])
        found = problems(
            "\nenum Outer:\n    plain\n    wrapped:\n        inner: Matcher\n"
            '\nlet f(o: Outer, k: Kind) = o == "wrapped" and k in o.inner.kinds\n'
        )
        self.assertTrue(any("`o.inner.kinds` needs a test" in p for p in found), found)

    def test_the_tested_value_gives_a_field_shared_by_name_its_type(self):
        found = problems(
            "\nenum Pair:\n    a:\n        x: int\n    b:\n        x: text\n"
            '\nlet f(p: Pair) = (p == "a" and p.x > 0) or (p == "b" and p.x == "y")\n'
        )
        self.assertEqual(found, [])

    def test_a_decimal_field_keeps_its_places(self):
        found = problems(
            "\nenum Pay:\n    none\n    some:\n        amount: decimal(5, 2)\n"
            "\nstruct Out:\n    whole: decimal(5, 0)\n"
            '\nlet f(p: Pay) = if p == "some" then Out(whole: p.amount) else Out(whole: 0)\n'
        )
        self.assertTrue(any("2 decimal places" in p for p in found), found)

    def test_a_field_no_value_has_is_an_error(self):
        self.refuses('m == "one_of" and m.nothing', "Matcher has no field nothing")

    def test_an_enum_without_fields_has_no_fields(self):
        found = problems('\nlet f(s: Status) = s == "open" and s.nothing\n')
        self.assertIn("Status has no field nothing", found)

    def test_an_optional_field_under_a_test_still_needs_presence(self):
        self.refuses('m == "named" and m.note == "x"', "`m.note` may be missing")
        self.accepts('m == "named" and exists m.note and m.note == "x"')

    def test_a_field_of_a_struct_is_tested_by_its_path(self):
        self.accepts('h.matcher == "one_of" and k in h.matcher.kinds')
        self.refuses('h.matcher == "one_of" and k in h.maybe.kinds', "needs a test")

    def test_an_optional_value_is_tested_when_present(self):
        self.accepts(
            'exists h.maybe and h.maybe == "one_of" and k in h.maybe.kinds',
        )
        self.accepts('h.maybe? == "one_of" and k in h.maybe.kinds')

    def test_a_requirement_line_tests_for_the_lines_beside_it(self):
        found = problems(
            "\nevent go(m: Matcher, k: Kind) by staff:\n"
            "    requires:\n"
            '        m == "one_of"  else refused\n'
            "        k in m.kinds  else refused\n"
        )
        self.assertEqual(found, [])

    def test_a_binding_keeps_its_test(self):
        found = problems(
            "\nevent go(h: Holder, k: Kind) by staff:\n"
            "    let m = h.matcher\n"
            "    requires:\n"
            '        m == "one_of"  else refused\n'
            "        k in h.matcher.kinds  else refused\n"
            "        k in m.kinds  else refused\n"
        )
        self.assertEqual(found, [])

    def test_a_quantifier_where_tests_each_item(self):
        found = problems(
            "\nlet f(ms: set[Matcher], k: Kind) ="
            ' not some(m in ms where m == "one_of" and k in m.kinds)\n'
            "\nevent go(ms: set[Matcher], k: Kind) by staff:\n"
            "    requires:\n"
            '        all m in ms where m == "one_of":\n'
            "            k in m.kinds\n"
            "        else refused\n"
        )
        self.assertEqual(found, [])

    def test_a_test_outside_says_nothing_of_a_name_bound_inside(self):
        found = problems(
            "\nlet f(n: Matcher, ms: set[Matcher], k: Kind) ="
            ' n == "one_of" and some(n in ms where k in n.kinds)\n'
        )
        self.assertTrue(any("needs a test first" in p for p in found), found)

    def test_a_definitions_test_does_not_reach_its_argument(self):
        found = problems(
            '\nlet is_list(m: Matcher) = m == "one_of"'
            "\nlet f(m: Matcher, k: Kind) = is_list(m) and k in m.kinds\n"
        )
        self.assertTrue(any("needs a test first" in p for p in found), found)


class Building(unittest.TestCase):
    def built(self, value: str) -> list[str]:
        return problems(
            f"\nlet f(k: Kind) = {value}\n"
            "\nevent go(k: Kind) by staff:\n    requires:\n"
            '        f(k) == "any"  else refused\n'
        )

    def test_a_value_with_fields_is_built_by_name(self):
        self.assertEqual(self.built("Matcher.one_of(kinds: {k})"), [])

    def test_a_field_with_a_default_or_optional_may_be_left_out(self):
        self.assertEqual(self.built('Matcher.named(name: "a")'), [])

    def test_a_required_field_must_be_given(self):
        self.assertIn(
            "Matcher.one_of needs the field kinds", self.built("Matcher.one_of()")
        )

    def test_a_field_is_named(self):
        self.assertIn(
            "Matcher.one_of names each field it is given",
            self.built("Matcher.one_of({k})"),
        )

    def test_a_field_is_checked_against_its_type(self):
        found = self.built("Matcher.one_of(kinds: 1)")
        self.assertTrue(any("Matcher.one_of.kinds" in p for p in found), found)

    def test_an_unknown_field_is_an_error(self):
        found = self.built("Matcher.one_of(kinds: {k}, nothing: 1)")
        self.assertIn("Matcher.one_of has no field nothing", found)

    def test_an_unknown_value_is_an_error(self):
        self.assertIn("Matcher has no value nothing", self.built("Matcher.nothing()"))

    def test_a_value_without_fields_is_written_as_text(self):
        self.assertIn(
            'Matcher.any carries no fields: write "any"', self.built("Matcher.any()")
        )

    def test_two_enums_may_share_a_value_name(self):
        self.assertEqual(self.built("Other.named(name: 1)"), [])
        self.assertEqual(self.built('Matcher.named(name: "a")'), [])

    def fields(self, value: str) -> list[str]:
        return problems(f"\nstruct Box:\n    m: Matcher = {value}\n")

    def test_a_text_stands_only_for_a_value_without_fields(self):
        self.assertEqual(self.fields('"any"'), [])
        self.assertIn(
            '"one_of" carries fields: write Matcher.one_of(...)',
            self.fields('"one_of"'),
        )

    def test_a_text_in_a_choice_stands_for_the_value(self):
        for body in ('if true then "one_of" else m', 'h.maybe ?? "one_of"'):
            found = problems(f"\nlet f(m: Matcher, h: Holder) = {body}\n")
            self.assertIn('"one_of" carries fields: write Matcher.one_of(...)', found)
        found = problems('\nlet f(m: Matcher) = if true then "any" else m\n')
        self.assertEqual(found, [])

    def test_a_value_built_across_files_reads_its_fields_types_where_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "kinds.vard").write_text(model_file("enum Hidden:\n    a\n"))
            (Path(tmp) / "m.vard").write_text(
                model_file(
                    model_file(
                        'from "kinds.vard" import Hidden\n'
                        "enum Holds:\n    plain\n    full:\n        h: Hidden\n"
                    )
                )
            )
            (Path(tmp) / "use.vard").write_text(
                model_file(
                    model_file(
                        'from "m.vard" import Holds\n'
                        'let f(x: Holds) = x == "full" and x.h == "a"\n'
                        'let g(x: Holds) = x == Holds.full(h: "a")\n'
                    )
                )
            )
            model = application.load(str(Path(tmp) / "use.vard"))
            self.assertEqual([d.message for d in application.check(model)], [])

    def test_a_built_value_compares_with_a_value_of_its_enum(self):
        found = problems(
            "\nlet f(m: Matcher, k: Kind) = m == Matcher.one_of(kinds: {k})\n"
        )
        self.assertEqual(found, [])

    def test_a_built_value_does_not_compare_with_another_enum(self):
        found = problems('\nlet f(o: Other) = o == Matcher.named(name: "a")\n')
        self.assertIn("cannot compare Other with Matcher", found)


class NotTaken(unittest.TestCase):
    def test_with_does_not_update_an_enum_value(self):
        found = problems(
            '\nlet f(m: Matcher, k: Kind) = if m == "one_of" then m with (kinds: {k}) else m\n'
        )
        self.assertIn("`with` does not update Matcher", found)

    def test_a_conversion_does_not_take_an_enum_with_fields(self):
        found = problems("\nlet f(m: Matcher) = Other(m)\n")
        self.assertIn("Other(x) cannot convert Matcher: its values carry fields", found)
        self.assertIn("Other(x) cannot convert Other: its values carry fields", found)

    def test_a_conversion_of_enums_without_fields_is_unchanged(self):
        self.assertEqual(problems("\nlet f(s: Status) = Status(s)\n"), [])

    def test_a_bare_value_name_hints_how_to_write_it(self):
        found = problems("\nlet f(m: Matcher) = m == one_of\n")
        self.assertTrue(any("write Matcher.one_of(...)" in p for p in found), found)


class Lowering(unittest.TestCase):
    """The refinement of a field of Matcher.named holds wherever a value of the enum is (§4.6), so a parameter, a stored field, and a value that a definition builds lower. tests/test_rules_everywhere.py says what a parameter, a stored value, a host value, the response, and a value that a line builds answer."""

    def lowers(self, extra: str, event: str = "go") -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(BASE + extra))
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), event)

    def test_a_parameter_lowers(self):
        self.lowers(
            '\nevent go(m: Matcher) by staff:\n    requires:\n        m == "any"  else refused\n'
        )

    def test_a_stored_field_lowers(self):
        self.lowers(
            "\nentity Bad:\n    id: int identity\n    m: Matcher\n"
            "\nstate bads: set[Bad]\n"
            "\nevent go() by staff:\n    requires:\n        count(before.items) > 0  else refused\n"
        )

    def test_a_built_value_lowers(self):
        self.lowers(
            "\nlet f(k: Kind) = Matcher.one_of(kinds: {k})\n"
            '\nevent go(k: Kind) by staff:\n    requires:\n        f(k) == "any"  else refused\n'
        )


if __name__ == "__main__":
    unittest.main()
