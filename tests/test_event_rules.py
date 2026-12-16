"""Rules of descriptions that range over events, `all e: event`
(docs/language-reference.md §9 and §10.4), and their scenario file."""

from __future__ import annotations

import unittest
from pathlib import Path

from test_project import ProjectCase

from vard import rule_scenarios
from vard.notation import NOTATION

ROOT = Path(__file__).parent.parent
EVENT_RULES = ROOT / "tests/scenarios/event-rules.md"

WIKI = """\
describe Wiki

rule codes:
    write_outside_committer
    log_regenerated

requires:
    all e: event where Vault.write_section in e.effects:
        e.actor == "committer"
    else write_outside_committer
    all e: event where Vault.log in e.states:
        e == Vault.record_run
    else log_regenerated

codes:
    not_permitted  blocked
"""
VAULT = """\
describe Vault as Wiki from "wiki.vard"

action write_section(path: text)

entity Entry:
    id: int identity

state log: set[Entry]

contract vault
    actors: committer, connector
    default deny: not_permitted
    events: record_run, save

event record_run(id: int) by committer:
    ensures:
        after.log == before.log + {Entry(id: id)}

event save(path: text) by committer:
    effects:
        write_section(path)
"""
PULL = """\
describe Pull as Wiki from "wiki.vard"

from "vault.vard" import write_section

contract pull
    actors: connector
    default deny: not_permitted
    events: pull

event pull(path: text) by connector:
    effects:
        write_section(path)
"""
TOML = f'[project]\nnotation = {NOTATION}\nroots = ["wiki.vard"]\nfiles = ["*.vard"]\n'


def project(**changes: str) -> dict[str, str]:
    files = {"vard.toml": TOML, "wiki.vard": WIKI, "vault.vard": VAULT}
    files.update(changes)
    return files


class InAProject(ProjectCase):
    def test_the_root_reads_the_names_of_each_listed_file(self):
        code, out, _ = self.run_in(project(), ".", "check")
        self.assertEqual(code, 0, out)
        self.assertIn("rules run: Wiki write_outside_committer, log_regenerated", out)

    def test_each_root_of_several_reads_the_names_of_each_listed_file(self):
        roots = TOML.replace('["wiki.vard"]', '["other.vard", "wiki.vard"]')
        files = project(**{"vard.toml": roots, "other.vard": "describe Other\n"})
        code, out, _ = self.run_in(files, ".", "check")
        self.assertEqual(code, 0, out)
        self.assertIn("rules run: Wiki write_outside_committer, log_regenerated", out)

    def test_a_finding_stands_at_the_event_that_breaks_the_rule(self):
        code, out, _ = self.run_in(project(**{"pull.vard": PULL}), ".", "check")
        self.assertEqual(code, 1, out)
        self.assertIn("   pull.vard:10: Wiki write_outside_committer\n", out)

    def test_a_second_event_that_states_the_state(self):
        vault = VAULT.replace(
            "event save(path: text) by committer:\n",
            "event save(path: text) by committer:\n    ensures:\n"
            "        after.log == {}\n",
        )
        code, out, _ = self.run_in(project(**{"vault.vard": vault}), ".", "check")
        self.assertEqual(code, 1, out)
        self.assertIn("   vault.vard:19: Wiki log_regenerated\n", out)

    def test_a_check_of_one_file_leaves_the_rules_to_the_project(self):
        for name in ("wiki.vard", "vault.vard"):
            with self.subTest(name=name):
                code, out, _ = self.run_in(
                    project(**{"pull.vard": PULL}), ".", "check", name
                )
                self.assertEqual(code, 0, out)
                self.assertIn(
                    "rules for a project check: Wiki write_outside_committer, "
                    "log_regenerated\n",
                    out,
                )

    def test_a_name_that_no_listed_file_declares_is_a_problem(self):
        for written, shown in (
            ("Vault.write_sectoin", "Vault.write_sectoin"),
            ("Vualt.write_section", "Vualt.write_section"),
        ):
            with self.subTest(written=written):
                wiki = WIKI.replace("Vault.write_section in", f"{written} in")
                code, out, _ = self.run_in(project(**{"wiki.vard": wiki}), ".", "check")
                self.assertEqual(code, 1, out)
                self.assertIn(
                    f"wiki.vard:8: {shown} is no declaration that this rule sees", out
                )
                self.assertIn("rules run: Wiki log_regenerated\n", out)

    def test_a_name_of_another_kind_is_a_problem(self):
        wiki = WIKI.replace("Vault.write_section in", "Vault.log in")
        code, out, _ = self.run_in(project(**{"wiki.vard": wiki}), ".", "check")
        self.assertEqual(code, 1, out)
        self.assertIn("wiki.vard:8: Vault.log is no action; this names an action", out)

    def test_only_the_root_reads_the_names_of_other_files(self):
        other = (
            'describe Other as Wiki from "wiki.vard"\n\nrule codes:\n    bad\n\n'
            "requires:\n    all e: event where Vault.write_section in e.effects:\n"
            '        e.actor == "committer"\n    else bad\n'
        )
        for argv in (("check",), ("check", "other.vard")):
            with self.subTest(argv=argv):
                code, out, _ = self.run_in(project(**{"other.vard": other}), ".", *argv)
                self.assertEqual(code, 1, out)
                self.assertIn(
                    "other.vard:7: Vault.write_section is no declaration that this "
                    "rule sees",
                    out,
                )

    def test_a_file_without_a_project_reads_its_own_names_only(self):
        files = {"wiki.vard": WIKI}
        code, out, _ = self.run_in(files, ".", "check", "wiki.vard")
        self.assertEqual(code, 1, out)
        self.assertIn("wiki.vard:8: Vault.write_section is no declaration", out)

    def test_two_listed_files_with_one_first_description(self):
        twin = 'describe Vault as Wiki from "wiki.vard"\n'
        code, out, _ = self.run_in(project(**{"twin.vard": twin}), ".", "check")
        self.assertEqual(code, 1, out)
        self.assertIn("Vault is the first description of both", out)


ALONE = """\
describe Journal

rule codes:
    wrong

requires:
{rule}

action write_section(path: text)

codes:
    not_permitted  blocked

entity Page:
    path: text identity

state pages: set[Page]

contract journal
    actors: committer, operator
    default deny: not_permitted
    events: save

event save(path: text) by committer:
    effects:
        write_section(path)
"""


class TheForms(ProjectCase):
    def check(self, rule: str) -> tuple[int, str]:
        code, out, _ = self.run_in(
            {"journal.vard": ALONE.format(rule=rule)}, ".", "check", "journal.vard"
        )
        return code, out

    def test_each_form_holds_on_the_base(self):
        for rule in (
            '    all e: event:\n        e.actor == "committer"\n    else wrong',
            '    all e: event:\n        e.actor != "operator"\n    else wrong',
            (
                "    all e: event where write_section in e.effects:\n"
                "        e == save\n    else wrong"
            ),
            "    all e: event:\n        e != save or nonempty e.effects\n    else wrong",
            "    all e: event:\n        pages not in e.states\n    else wrong",
            "    all e: event:\n        not nonempty e.states\n    else wrong",
            (
                '    all e: event where e.actor == "operator":\n        e == save\n'
                "    else wrong"
            ),
        ):
            with self.subTest(rule=rule):
                code, out = self.check(rule)
                self.assertEqual(code, 0, out)
                self.assertIn("rules run: Journal wrong\n", out)

    def test_each_form_fails_where_it_does_not_hold(self):
        for rule in (
            '    all e: event:\n        e.actor == "operator"\n    else wrong',
            "    all e: event:\n        e != save\n    else wrong",
            "    all e: event:\n        write_section not in e.effects\n    else wrong",
            "    all e: event:\n        nonempty e.states\n    else wrong",
        ):
            with self.subTest(rule=rule):
                code, out = self.check(rule)
                self.assertEqual(code, 1, out)
                self.assertIn("   journal.vard:26: Journal wrong\n", out)

    def test_the_forms_that_a_rule_over_events_does_not_take(self):
        for rule, message in (
            (
                '    all e: event:\n        e.title == "x"\n    else wrong',
                "an event has `actor`, `effects`, and `states`, not title",
            ),
            (
                "    all e: event:\n        exists e.actor\n    else wrong",
                'a rule over events tests `e.actor == "ACTOR"`',
            ),
            (
                "    all e: event:\n        save in e.actor\n    else wrong",
                "a rule over events tests membership in `e.effects` or `e.states`",
            ),
            (
                "    all e: event:\n        pages in e.effects\n    else wrong",
                "pages is no action; this names an action",
            ),
            (
                "    all e: event:\n        e == pages\n    else wrong",
                "pages is no event; this names an event",
            ),
        ):
            with self.subTest(rule=rule):
                code, out = self.check(rule)
                self.assertEqual(code, 1, out)
                self.assertIn(message, out)

    def test_a_bound_name_is_the_event(self):
        code, out = self.check("    all e: event:\n        e == e\n    else wrong")
        self.assertEqual(code, 0, out)
        code, out = self.check("    all e: event:\n        e != e\n    else wrong")
        self.assertIn("   journal.vard:26: Journal wrong\n", out)
        code, out = self.check(
            "    all e: event:\n        e in e.effects\n    else wrong"
        )
        self.assertEqual(code, 1, out)
        self.assertIn("e is the event that `all` binds here; this names an action", out)

    def test_an_event_of_another_file_is_checked_in_its_own(self):
        lib = ALONE.format(
            rule='    all e: event:\n        e.actor == "operator"\n    else wrong'
        )
        for client in (
            (
                'from "journal.vard" import Journal, save\ndescribe Client\n'
                'scenario "Save":\n    when save(path: "x") by committer\n'
                "    then admitted\n"
            ),
            (
                'from "journal.vard" import Journal\ndescribe Client\n'
                "element button:\n    sends: event\nbutton Save:\n"
                '    sends: Journal.save(path: "x")\n'
            ),
        ):
            with self.subTest(client=client):
                files = {"journal.vard": lib, "client.vard": client}
                code, out, _ = self.run_in(files, ".", "check", "client.vard")
                self.assertEqual(code, 0, out)
                self.assertIn("rules run: Journal wrong\n", out)
                code, out, _ = self.run_in(files, ".", "check", "journal.vard")
                self.assertEqual(code, 1, out)
                self.assertIn("   journal.vard:26: Journal wrong\n", out)

    def test_an_imported_event_brings_no_description(self):
        lib = (
            "describe Lib\nrule codes:\n    no_page\nrequires:\n"
            "    some(p: page) else no_page\nelement page:\n    title: text?\n"
            "codes:\n    denied blocked\ncontract c\n    actors: staff\n"
            "    default deny: denied\n    events: save\n"
            "event save() by staff:\n    requires:\n        true else denied\n"
        )
        client = (
            'from "lib.vard" import save\ndescribe Client\nscenario "Save":\n'
            "    when save() by staff\n    then admitted\n"
        )
        code, out, _ = self.run_in(
            {"lib.vard": lib, "client.vard": client}, ".", "check", "client.vard"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("rules run: none\n", out)

    def test_an_all_over_events_stands_in_a_descriptions_own_rules(self):
        files = {
            "ui.vard": (
                "describe UI:\n    rule codes:\n        wrong\n    element page:\n"
                "        title: text?\n        requires:\n            all e: event:\n"
                '                e.actor == "x"\n            else wrong\n'
            )
        }
        code, out, _ = self.run_in(files, ".", "check", "ui.vard")
        self.assertEqual(code, 1, out)
        self.assertIn("`all e: event` stands in a description's own `requires:`", out)


class TheScenarioFile(unittest.TestCase):
    def test_its_scenarios_pass_and_detect_each_deletion(self):
        prepared = rule_scenarios.suite(str(EVENT_RULES), str(EVENT_RULES))
        results = rule_scenarios.run_all(prepared)
        self.assertEqual([r.name for r in results if not r.ok], [])
        self.assertEqual(rule_scenarios.mutate(prepared), [])


if __name__ == "__main__":
    unittest.main()
