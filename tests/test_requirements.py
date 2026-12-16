"""`vard requirements`: a file's chain and what it imports (docs/language-reference.md §10)."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

from vard.cli import main

SHOP = Path(__file__).parent.parent / "examples/shop"


class Requirements(unittest.TestCase):
    def run_on(self, files: dict[str, str], entry: str) -> tuple[int, str, str]:
        """The exit code, stdout, and stderr, run from the folder of the files, so that
        the paths in the output are the names of the files."""
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            os.chdir(tmp)
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = main(["requirements", entry])
            finally:
                os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def printed(self, files: dict[str, str], entry: str) -> str:
        code, out, err = self.run_on(files, entry)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_chain_is_printed_whole_and_parent_first(self):
        files = {
            "top.vard": "# About the top.\ndescribe Top\n    > Top prose.\n",
            "mid.vard": 'describe Mid as Top from "top.vard"\n\nlet n = 1\n',
            "low.vard": 'describe Low as Mid from "mid.vard"\n\nlet m = n\n',
        }
        self.assertEqual(
            self.printed(files, "low.vard"),
            "== top.vard (chain)\n# About the top.\ndescribe Top\n    > Top prose.\n\n"
            '== mid.vard (chain)\ndescribe Mid as Top from "top.vard"\n\nlet n = 1\n\n'
            '== low.vard (chain)\ndescribe Low as Mid from "mid.vard"\n\nlet m = n\n',
        )

    def test_an_imported_name_prints_what_is_written_under_it(self):
        other = (
            "describe Other\n\n"
            "# Above the declaration.\n"
            "state items: set[int]\n"
            "    invariant:\n\n"
            "        # A comment inside.\n"
            "        count(items) > 0\n"
            "    # A comment after it.\n\n"
            "state others: set[int]\n"
        )
        files = {
            "other.vard": other,
            "use.vard": 'describe Use\n\nfrom "other.vard" import items\n',
        }
        self.assertEqual(
            self.printed(files, "use.vard"),
            '== use.vard (chain)\ndescribe Use\n\nfrom "other.vard" import items\n\n'
            "== other.vard:4 items (imported by use.vard)\n"
            "state items: set[int]\n"
            "    invariant:\n\n"
            "        # A comment inside.\n"
            "        count(items) > 0\n",
        )

    def test_an_imported_entity_prints_its_prose_and_refinements(self):
        other = (
            "describe Other\n\n"
            "entity Item:\n"
            "    > Prose under it.\n"
            "    id: int identity\n"
            "    size: int where size > 0 else too_small\n\n"
            "let n = 1\n"
        )
        files = {
            "other.vard": other,
            "use.vard": 'describe Use\n\nfrom "other.vard" import Item\n',
        }
        self.assertIn(
            "== other.vard:3 Item (imported by use.vard)\n"
            "entity Item:\n"
            "    > Prose under it.\n"
            "    id: int identity\n"
            "    size: int where size > 0 else too_small\n",
            self.printed(files, "use.vard"),
        )

    def test_a_text_that_spans_lines_stays_with_its_declaration(self):
        other = 'describe Other\n\nlet t = "first\nsecond"\n\nlet u = 1\n'
        files = {
            "other.vard": other,
            "use.vard": 'describe Use\n\nfrom "other.vard" import t\n',
        }
        self.assertIn(
            '(imported by use.vard)\nlet t = "first\nsecond"\n',
            self.printed(files, "use.vard"),
        )

    def test_a_parents_import_is_printed_for_its_descendants(self):
        files = {
            "other.vard": "describe Other\n\nlet n = 1\n",
            "top.vard": 'describe Top\n\nfrom "other.vard" import n\n\nlet a = n\n',
            "low.vard": 'describe Low as Top from "top.vard"\n',
        }
        self.assertIn(
            "== other.vard:3 n (imported by top.vard)\nlet n = 1\n",
            self.printed(files, "low.vard"),
        )

    def test_a_declaration_imported_twice_prints_once_with_both_files(self):
        files = {
            "other.vard": "describe Other\n\nlet n = 1\n",
            "top.vard": 'describe Top\n\nfrom "other.vard" import n\n\nlet a = n\n',
            "low.vard": (
                'describe Low as Top from "top.vard"\n\n'
                'from "other.vard" import n\n\nlet b = n\n'
            ),
        }
        out = self.printed(files, "low.vard")
        self.assertEqual(out.count("let n = 1"), 1)
        self.assertIn("== other.vard:3 n (imported by top.vard, low.vard)\n", out)

    def test_a_name_of_the_chain_is_not_printed_again(self):
        files = {
            "top.vard": "describe Top\n\nlet n = 1\n",
            "low.vard": 'describe Low as Top from "top.vard"\n\nlet a = n\n',
        }
        out = self.printed(files, "low.vard")
        self.assertEqual(out.count("describe Top"), 1)
        self.assertNotIn("imported by", out)

    def test_a_header_prints_its_prose_and_not_the_files_body(self):
        files = {
            "rules.vard": "describe Rules\n    > Every order has a customer.\n\nlet n = 1\n",
            "root.vard": 'describe Root\n\nfrom "rules.vard" import Rules\n',
        }
        out = self.printed(files, "root.vard")
        self.assertIn(
            "== rules.vard:1 Rules (imported by root.vard)\n"
            "describe Rules\n    > Every order has a customer.\n",
            out,
        )
        self.assertNotIn("let n", out)

    WEB = (
        "describe Web:\n"
        "    > Web prose.\n"
        "    element page:\n"
        "        > A page.\n"
        "        title: text\n"
        "    element link:\n"
        "        to: text\n"
    )
    ADMIN = (
        'describe Admin as Web from "web.vard":\n'
        "    > Admin prose.\n"
        "    element page as Web.page:\n"
        "        > An admin page.\n"
    )

    def test_a_specialized_word_prints_the_element_and_the_specialization(self):
        files = {
            "web.vard": self.WEB,
            "admin.vard": self.ADMIN,
            "use.vard": (
                'from "admin.vard" import page\n\ndescribe Use\n\npage Home:\n'
                '    title: "Home"\n'
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertIn(
            "== web.vard:3 page (imported by use.vard)\n"
            "    element page:\n        > A page.\n        title: text\n\n"
            "== admin.vard:3 page (imported by use.vard)\n"
            "    element page as Web.page:\n        > An admin page.\n",
            out,
        )

    def test_an_inherited_word_prints_from_the_file_that_declares_it(self):
        files = {
            "web.vard": self.WEB,
            "admin.vard": self.ADMIN,
            "use.vard": 'from "admin.vard" import link\n\ndescribe Use\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn(
            "== web.vard:6 link (imported by use.vard)\n    element link:\n", out
        )
        # What takes the word binds too, as prose: its rules run for this import.
        self.assertIn("== admin.vard:1 Admin prose (imported by use.vard)\n", out)
        self.assertNotIn("An admin page.", out)

    def test_an_imported_description_prints_its_parents_too(self):
        files = {
            "web.vard": self.WEB,
            "admin.vard": self.ADMIN,
            "use.vard": 'from "admin.vard" import Admin\n\ndescribe Use\n',
        }
        out = self.printed(files, "use.vard")
        self.assertLess(
            out.index("== web.vard:1 Web "),
            out.index("== admin.vard:1 Admin "),
        )
        self.assertIn("Web prose.", out)
        self.assertIn("Admin prose.", out)

    def test_an_imported_second_description_prints_the_first_too(self):
        files = {
            "top.vard": "describe Top\n    > Top prose.\n",
            "rules.vard": (
                'describe Rules as Top from "top.vard"\n    > Enclosing prose.\n\n'
                "describe More:\n    > Inner prose.\n"
            ),
            "root.vard": 'describe Root\n\nfrom "rules.vard" import More\n',
        }
        out = self.printed(files, "root.vard")
        self.assertLess(out.index("Top prose."), out.index("Enclosing prose."))
        self.assertLess(out.index("Enclosing prose."), out.index("Inner prose."))
        self.assertIn("== rules.vard:1 Rules (imported by root.vard)\n", out)
        self.assertIn("== rules.vard:4 More (imported by root.vard)\n", out)

    def test_a_second_description_among_the_parents_prints_its_first_too(self):
        files = {
            "base.vard": (
                "describe Base\n    > Base prose.\n\n"
                "describe Partial:\n    > Partial prose.\n"
            ),
            "rules.vard": (
                'describe Rules as Partial from "base.vard"\n    > Rules prose.\n\n'
                "describe More:\n    > More prose.\n"
            ),
            "root.vard": 'describe Root\n\nfrom "rules.vard" import More\n',
        }
        out = self.printed(files, "root.vard")
        at = [out.index(f"{n} prose.") for n in ("Base", "Partial", "Rules", "More")]
        self.assertEqual(at, sorted(at))

    def test_a_nested_import_prints_what_the_description_imports(self):
        files = {
            "retention.vard": "describe Retention\n    > Retention prose.\n",
            "policies.vard": (
                'from "retention.vard" import Retention\n\n'
                "describe Policies\n    > Policies prose.\n"
            ),
            "app.vard": 'from "policies.vard" import Policies\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn("== policies.vard:3 Policies (imported by app.vard)\n", out)
        self.assertIn(
            "== retention.vard:1 Retention (imported by policies.vard)\n"
            "describe Retention\n    > Retention prose.\n",
            out,
        )

    def test_a_nested_import_counts_a_parents_import_and_a_word(self):
        files = {
            "deep.vard": "describe Deep\n    > Deep prose.\n",
            "top.vard": 'from "deep.vard" import Deep\n\ndescribe Top\n',
            "words.vard": (
                'describe Words as Top from "top.vard"\n\n'
                "describe Kit:\n    element box:\n        title: text main\n"
            ),
            "app.vard": 'from "words.vard" import box\n\ndescribe App\n',
        }
        self.assertIn("Deep prose.", self.printed(files, "app.vard"))

    def test_a_file_that_only_names_an_entity_brings_no_description(self):
        files = {
            "deep.vard": "describe Deep\n    > Deep prose.\n",
            "model.vard": (
                'from "deep.vard" import Deep\n\ndescribe Model\n    > Model prose.\n\n'
                "let n = 1\n"
            ),
            "app.vard": 'from "model.vard" import n\n\ndescribe App\n\nlet m = n\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn("let n = 1", out)
        self.assertNotIn("Model prose.", out)
        self.assertNotIn("Deep prose.", out)

    def test_an_imported_first_description_prints_the_second_ones(self):
        files = {
            "two.vard": (
                "describe First\n    > First prose.\n\n"
                "describe Second:\n    > Second prose.\n\n"
                "describe Third:\n    > Third prose.\n"
            ),
            "app.vard": 'from "two.vard" import First\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        at = [out.index(f"{n} prose.") for n in ("First", "Second", "Third")]
        self.assertEqual(at, sorted(at))
        self.assertIn("== two.vard:4 Second (imported by app.vard)\n", out)

    def test_a_word_prints_the_prose_of_its_description(self):
        words = (
            "describe Words:\n    > Words prose.\n    # A comment.\n\n"
            "    > More prose.\n\n"
            "    element page:\n        > Page prose.\n        title: text main\n\n"
            "    element other:\n        > Other prose.\n        title: text main\n\n"
            '    rule "WORD-RULE":\n        > Rule prose.\n'
        )
        files = {
            "words.vard": words,
            "app.vard": 'from "words.vard" import page\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            "== words.vard:1 Words prose (imported by app.vard)\n"
            "describe Words:\n    > Words prose.\n\n    > More prose.\n\n"
            '    rule "WORD-RULE":\n        > Rule prose.\n\n'
            "== words.vard:7 page (imported by app.vard)\n"
            "    element page:\n        > Page prose.\n        title: text main\n",
            out,
        )
        self.assertNotIn("Other prose.", out)

    def test_a_description_named_by_any_import_prints_whole(self):
        words = "describe Words:\n    > Words prose.\n\n    action go()\n"
        for imports in (
            'from "words.vard" import go\nfrom "words.vard" import Words\n',
            'from "words.vard" import Words\nfrom "words.vard" import go\n',
        ):
            with self.subTest(imports):
                files = {"words.vard": words, "app.vard": imports + "\ndescribe App\n"}
                out = self.printed(files, "app.vard")
                self.assertIn(
                    "== words.vard:1 Words (imported by app.vard)\n"
                    "describe Words:\n    > Words prose.\n\n    action go()\n",
                    out,
                )

    def test_a_word_of_a_second_description_prints_the_first_too(self):
        files = {
            "rules.vard": (
                "describe Rules\n    > Enclosing prose.\n\n"
                "describe Server:\n    > Server prose.\n"
                "    host now: text\n"
            ),
            "root.vard": 'describe Root\n\nfrom "rules.vard" import now\n',
        }
        out = self.printed(files, "root.vard")
        self.assertLess(out.index("Enclosing prose."), out.index("Server prose."))
        self.assertLess(out.index("Server prose."), out.index("host now: text"))

    def test_an_imported_event_prints_the_rule_it_cites(self):
        events = 'describe Events as Crm from "crm.vard"\n\nevent move(id: int) by user:\n    rule "CRM-PIPELINE"\n'
        files = {
            "crm.vard": 'describe Crm\n    > Crm prose.\n\n    rule "CRM-PIPELINE":\n        > Four stages.\n',
            "events.vard": events,
            "app.vard": 'from "events.vard" import move\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            '== crm.vard:4 rule "CRM-PIPELINE" (imported by app.vard)\n'
            '    rule "CRM-PIPELINE":\n        > Four stages.\n',
            out,
        )
        self.assertNotIn("Crm prose.", out)

    HQ = (
        "describe HQ\n    > HQ prose.\n\n"
        '    rule "PROC-05":\n        > Fifth text.\n\n'
        '    rule "PROC-06":\n        > Sixth text.\n'
    )

    def test_an_imported_rule_prints_its_text_alone(self):
        files = {
            "hq.vard": self.HQ,
            "app.vard": 'from "hq.vard" import rule "PROC-05"\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            '== hq.vard:4 rule "PROC-05" (imported by app.vard)\n'
            '    rule "PROC-05":\n        > Fifth text.\n',
            out,
        )
        self.assertNotIn("Sixth text.", out)
        self.assertNotIn("HQ prose.", out)

    def test_a_rule_imported_by_a_parent_or_a_nested_file_prints(self):
        for name, files in (
            (
                "a parent",
                {
                    "top.vard": 'from "hq.vard" import rule "PROC-05"\n\ndescribe Top\n',
                    "app.vard": 'describe App as Top from "top.vard"\n',
                },
            ),
            (
                "a nested file",
                {
                    "mid.vard": 'from "hq.vard" import rule "PROC-05"\n\ndescribe Mid\n',
                    "app.vard": 'from "mid.vard" import Mid\n\ndescribe App\n',
                },
            ),
        ):
            with self.subTest(name):
                out = self.printed({"hq.vard": self.HQ, **files}, "app.vard")
                self.assertEqual(out.count("Fifth text."), 1)

    def test_an_imported_rule_that_its_description_prints_does_not_print_twice(self):
        files = {
            "hq.vard": self.HQ,
            "app.vard": ('from "hq.vard" import HQ, rule "PROC-05"\n\ndescribe App\n'),
        }
        self.assertEqual(self.printed(files, "app.vard").count("Fifth text."), 1)

    def test_an_imported_rule_that_does_not_exist_exits_2(self):
        files = {
            "hq.vard": self.HQ,
            "app.vard": 'from "hq.vard" import rule "PROC-99"\n\ndescribe App\n',
        }
        code, out, err = self.run_on(files, "app.vard")
        self.assertEqual((code, out), (2, ""))
        self.assertIn('hq.vard has no rule "PROC-99"', err)

    def test_an_imported_rule_from_a_file_with_a_missing_parent_exits_2(self):
        files = {
            "base.vard": "describe Base\n",
            "hq.vard": 'describe HQ as Gone from "base.vard"\n    rule "PROC-05":\n        > Fifth text.\n',
            "app.vard": 'from "hq.vard" import rule "PROC-05"\n\ndescribe App\n',
        }
        code, out, err = self.run_on(files, "app.vard")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Gone is not a parent of HQ", err)

    def test_a_missing_parent_behind_a_named_rule_exits_2(self):
        policy = (
            'describe Policy as Gone from "base.vard"\n'
            '    rule "PROC-05":\n        > Fifth text.\n'
        )
        for name, files in (
            (
                "a rule imported through another file",
                {
                    "base.vard": "describe Base\n",
                    "policy.vard": policy,
                    "mid.vard": 'from "policy.vard" import rule "PROC-05"\n\ndescribe Mid\n',
                    "app.vard": 'from "mid.vard" import rule "PROC-05"\n\ndescribe App\n',
                },
            ),
            (
                "a rule that an imported event cites",
                {
                    "base.vard": "describe Base\n",
                    "policy.vard": (
                        policy + '\nevent go(id: int) by user:\n    rule "PROC-05"\n'
                    ),
                    "app.vard": 'from "policy.vard" import go\n\ndescribe App\n',
                },
            ),
        ):
            with self.subTest(name):
                code, out, err = self.run_on(files, "app.vard")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("Gone is not a parent of Policy", err)

    def test_a_cited_rule_that_a_description_prints_does_not_print_twice(self):
        events = 'describe Events as Crm from "crm.vard"\n\nevent move(id: int) by user:\n    rule "CRM-PIPELINE"\n'
        files = {
            "crm.vard": 'describe Crm\n    rule "CRM-PIPELINE":\n        > Four stages.\n',
            "events.vard": events,
            "app.vard": (
                'from "events.vard" import move\nfrom "crm.vard" import Crm\n\n'
                "describe App\n"
            ),
        }
        self.assertEqual(self.printed(files, "app.vard").count("Four stages."), 1)

    def test_a_file_that_check_rejects_still_prints(self):
        files = {
            "other.vard": "describe Other\n\nlet n = 1\n",
            "use.vard": 'describe Use\n\nfrom "other.vard" import n\n\nlet a = nope\n',
        }
        self.assertIn("let n = 1", self.printed(files, "use.vard"))

    def test_what_cannot_be_read_exits_2(self):
        for files, entry, message in (
            ({}, "gone.vard", "gone.vard:1: cannot read the file"),
            ({"a.vard": "describe A\n\n???\n"}, "a.vard", "a.vard:3"),
            (
                {"a.vard": 'describe A as B from "b.vard"\n'},
                "a.vard",
                "no file b.vard",
            ),
            (
                {"a.vard": 'describe A as B from "c.vard"\n', "c.vard": "describe C\n"},
                "a.vard",
                "B is not a parent of A",
            ),
            (
                {
                    "b.vard": "describe B\n",
                    "a.vard": 'describe A\n\nfrom "b.vard" import gone\n',
                },
                "a.vard",
                "b.vard declares no gone",
            ),
        ):
            with self.subTest(message):
                code, out, err = self.run_on(files, entry)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)

    def test_a_rule_prints_with_its_imported_description(self):
        rule = 'rule "CRM-PIPELINE":\n        > Four stages.\n'
        for name, crm, block in (
            (
                "a header",
                f"describe Crm\n    > Prose.\n\n    {rule}\nlet n = 1\n",
                f"describe Crm\n    > Prose.\n\n    {rule}",
            ),
            (
                "a block",
                f"describe Crm:\n    {rule}\nlet n = 1\n",
                f"describe Crm:\n    {rule}",
            ),
        ):
            with self.subTest(name):
                files = {
                    "crm.vard": crm,
                    "app.vard": 'from "crm.vard" import Crm\n\ndescribe App\n',
                }
                self.assertEqual(
                    self.printed(files, "app.vard"),
                    "== app.vard (chain)\n"
                    'from "crm.vard" import Crm\n\ndescribe App\n\n'
                    f"== crm.vard:1 Crm (imported by app.vard)\n{block}",
                )

    def test_a_parents_rule_prints_through_an_imported_description(self):
        files = {
            "top.vard": 'describe Top\n    rule "TOP-RULE":\n        > Top text.\n',
            "crm.vard": 'describe Crm as Top from "top.vard"\n',
            "app.vard": 'from "crm.vard" import Crm\n\ndescribe App\n',
        }
        out = self.printed(files, "app.vard")
        self.assertIn(
            "== top.vard:1 Top (imported by app.vard)\n"
            'describe Top\n    rule "TOP-RULE":\n        > Top text.\n',
            out,
        )

    # What a slot or a parameter names, and what a file reads qualified.

    KIT = (
        "describe Kit:\n"
        "    rule codes:\n"
        '        no_note, label "A cell needs a note"\n\n'
        "    element cell:\n"
        "        > CELL TEXT.\n"
        "        title: text  main\n"
        "        note: text?\n"
        "        requires:\n"
        "            exists note  else no_note\n\n"
        "    element grid:\n"
        "        > GRID TEXT.\n"
        "        cells: list[cell]  main\n"
    )
    KIT_HEADER = (
        "describe KitHeader\n"
        "    > KIT TEXT.\n\n"
        "element cell:\n"
        "    > CELL TEXT.\n"
        "    title: text  main\n\n"
        "element grid:\n"
        "    > GRID TEXT.\n"
        "    cells: list[cell]  main\n\n"
        "element other:\n"
        "    > OTHER TEXT.\n"
        "    title: text  main\n"
    )
    USE_GRID = 'from "kit.vard" import grid\n\ndescribe Use\n\ngrid Home:\n    "One"\n'

    def test_a_slot_brings_the_term_it_names_and_names_its_holder(self):
        out = self.printed(
            {"kit.vard": self.KIT, "use.vard": self.USE_GRID}, "use.vard"
        )
        self.assertIn("== kit.vard:12 grid (imported by use.vard)\n", out)
        self.assertIn(
            "== kit.vard:5 cell (named by grid)\n"
            "    element cell:\n"
            "        > CELL TEXT.\n",
            out,
        )

    def test_a_qualified_read_brings_the_term_and_what_it_names(self):
        files = {
            "kit.vard": self.KIT_HEADER,
            "use.vard": (
                'from "kit.vard" import KitHeader\n\ndescribe Use\n\n'
                'KitHeader.grid Home:\n    "One"\n'
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertIn("== kit.vard:8 grid (read by use.vard)\n", out)
        self.assertIn("== kit.vard:4 cell (named by grid)\n", out)
        self.assertNotIn("OTHER TEXT.", out)

    def test_a_qualified_read_in_a_slot_type_is_a_read(self):
        files = {
            "kit.vard": self.KIT_HEADER,
            "use.vard": (
                'from "kit.vard" import KitHeader\n\n'
                "describe Use:\n"
                "    element shelf:\n"
                "        items: list[KitHeader.other]  main\n"
            ),
        }
        self.assertIn(
            "== kit.vard:12 other (read by use.vard)\n", self.printed(files, "use.vard")
        )

    def test_a_qualified_read_inside_a_quoted_insertion_is_a_read(self):
        files = {
            "kit.vard": "describe Kit\n\nlet n = 1\n\nlet m = 2\n",
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\n'
                'let t = "n is {Kit.n}, not Kit.m"\n'
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertIn("== kit.vard:3 n (read by use.vard)\nlet n = 1\n", out)
        self.assertNotIn("let m", out)

    def test_an_escaped_brace_or_a_literal_reads_nothing(self):
        files = {
            "kit.vard": "describe Kit\n\nlet n = 1\n",
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\n'
                'let t = "{{Kit.nope}} and Kit.nope and \\\\{{Kit.nope}}"\n'
            ),
        }
        self.assertNotIn("let n", self.printed(files, "use.vard"))

    def test_a_hole_inside_a_text_that_a_hole_quotes_is_a_read(self):
        files = {
            "kit.vard": "describe Kit\n\nlet n = 1\n",
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\n'
                'let t = "a {\\"b {Kit.n}\\"}"\n'
            ),
        }
        self.assertIn(
            "== kit.vard:3 n (read by use.vard)\n", self.printed(files, "use.vard")
        )

    def test_prose_a_comment_and_another_head_read_nothing(self):
        files = {
            "kit.vard": "describe Kit\n\nlet n = 1\n",
            "use.vard": (
                'from "kit.vard" import Kit\n\n'
                "describe Use\n"
                "    > Kit.n in prose.\n\n"
                "# Kit.n in a comment.\n"
                "let x = Other.n\n"
            ),
        }
        self.assertNotIn("let n", self.printed(files, "use.vard"))

    def test_a_qualified_read_of_a_name_that_is_not_a_term(self):
        files = {
            "kit.vard": (
                "describe Kit\n\nstate things: set[text]\n"
                "    invariant:\n        count(things) >= 0\n\nlet unread = 1\n"
            ),
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\n'
                "let n = count(Kit.things)\n"
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertIn(
            "== kit.vard:3 things (read by use.vard)\n"
            "state things: set[text]\n"
            "    invariant:\n"
            "        count(things) >= 0\n",
            out,
        )
        self.assertNotIn("let unread", out)

    def test_a_qualified_read_of_an_unknown_name_brings_nothing(self):
        # The command judges nothing: `vard check` reports the unknown name.
        files = {
            "kit.vard": "describe Kit\n\nlet n = 1\n",
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\nlet x = Kit.nope\n'
            ),
        }
        code, out, err = self.run_on(files, "use.vard")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("let x = Kit.nope", out)
        self.assertNotIn("let n", out)

    def test_a_field_of_a_local_name_that_a_description_shares_is_no_unknown_name(self):
        # Where a parameter, a binding, or a name that a filter binds takes the name of
        # a description, `Kit.id` reads a field of it, so it is no unknown name of Kit.
        # A read that names something of Kit still brings it, as `Kit.n` does: the
        # requirements may hold more than the file reads, never less.
        kit = (
            "describe Kit\n\nentity Row:\n    id: int identity\n    n: int\n\n"
            "let n = 1\n\nlet m = 2\n"
        )
        use = (
            'from "kit.vard" import Kit\n\ndescribe Use\n\n'
            "let a(Kit: Kit.Row) = Kit.n > 0\n"
            "    and Kit.id > 0\n\n"
            "let b(rows: set[Kit.Row]) = {Kit in rows where Kit.id > 0}\n\n"
            "event e(Kit: Kit.Row) by staff:\n"
            "    requires:\n"
            "        Kit.id > 0  else bad\n\n"
            "let c = 1\n"
        )
        out = self.printed({"kit.vard": kit, "use.vard": use}, "use.vard")
        self.assertIn("== kit.vard:3 Row (read by use.vard)\n", out)
        self.assertIn("== kit.vard:7 n (read by use.vard)\n", out)
        self.assertNotIn("let m", out)

    def test_a_read_of_a_description_beside_a_local_name_of_its_name_is_kept(self):
        # Each `Kit.x` here reads Kit, where a name of a parameter, a filter, a response
        # field, or an element's `let` is Kit in another place of the same line or
        # declaration.
        lets = "describe Kit\n\nlet x = 1\n"
        contract = (
            "codes:\n    bad  blocked\n\n"
            "contract C\n    actors: staff\n    default deny: bad\n    events: e\n\n"
        )
        cases = {
            "a second read on the line": (
                lets,
                (
                    "struct Row:\n    x: int\n\n"
                    "let f(rows: set[Row]) = Kit.x + sum(Kit.x for Kit in rows)\n"
                ),
            ),
            "the collection of a sum": (
                "describe Kit\n\nlet x = {1}\n",
                "let f = sum(Kit for Kit in Kit.x)\n",
            ),
            "a refinement of a parameter": (
                lets,
                contract + "event e(Kit: int where value > Kit.x else bad) by staff:\n"
                "    requires:\n        Kit > 0  else bad\n",
            ),
            "a requirement beside a response field": (
                lets,
                contract + "event e() by staff:\n    returns:\n        Kit: int = 1\n"
                "    requires:\n        Kit.x > 0  else bad\n",
            ),
            "the condition of an element": (
                lets,
                (
                    "element note:\n    n: int  main\n\n"
                    "note A when Kit.x > 0:\n    let Kit = 1\n    n: Kit\n"
                ),
            ),
            "an element kind": (
                "describe Kit\n\nelement x:\n    n: int  main\n",
                (
                    "element box:\n    children: list[element]  main\n\n"
                    "box A(Kit: int):\n    Kit.x: 1\n"
                ),
            ),
        }
        for case, (kit, body) in cases.items():
            with self.subTest(case):
                use = f'describe Use\n\nfrom "kit.vard" import Kit\n\n{body}'
                out = self.printed({"kit.vard": kit, "use.vard": use}, "use.vard")
                self.assertIn("== kit.vard:3 x (read by use.vard)\n", out)

    def test_an_entry_parameter_that_a_description_shares_reads_no_description(self):
        files = {
            "data.vard": "describe Data\n\nentity Row:\n    id: int identity\n",
            "use.vard": (
                'from "data.vard" import Data\n\ndescribe Use\n\n'
                "element note for host:\n    source: int  main\n\n"
                "host ready(Data: Data.Row): bool\n    note: Data.id\n"
            ),
        }
        self.assertIn(
            "== data.vard:3 Row (read by use.vard)\n", self.printed(files, "use.vard")
        )

    def test_the_walk_continues_through_a_chain_of_slots(self):
        kit = (
            "describe Kit:\n"
            "    element a:\n        > A TEXT.\n        items: list[b]?\n"
            "    element b:\n        > B TEXT.\n        item: c\n"
            "    element c:\n        > C TEXT.\n        title: text  main\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import a\n\ndescribe Use\n\nlet n = a\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn("== kit.vard:5 b (named by a)\n", out)
        self.assertIn("== kit.vard:8 c (named by b)\n", out)

    def test_two_terms_that_hold_each_other_print_once(self):
        kit = (
            "describe Kit:\n"
            "    element a:\n        > A TEXT.\n        items: list[b]?\n"
            "    element b:\n        > B TEXT.\n        items: list[a]?\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import a\n\ndescribe Use\n\nlet n = a\n',
        }
        out = self.printed(files, "use.vard")
        self.assertEqual(out.count("A TEXT."), 1)
        self.assertEqual(out.count("B TEXT."), 1)
        self.assertIn("== kit.vard:2 a (imported by use.vard; named by b)\n", out)
        self.assertIn("== kit.vard:5 b (named by a)\n", out)

    def test_a_term_that_holds_itself_does_not_name_itself(self):
        kit = (
            "describe Kit:\n"
            "    element a:\n        > A TEXT.\n        items: list[a]?\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import a\n\ndescribe Use\n\nlet n = a\n',
        }
        self.assertIn(
            "== kit.vard:2 a (imported by use.vard)\n", self.printed(files, "use.vard")
        )

    def test_a_term_also_imported_by_name_prints_once_with_both_sources(self):
        files = {
            "kit.vard": self.KIT,
            "use.vard": (
                'from "kit.vard" import grid, cell\n\ndescribe Use\n\n'
                'grid Home:\n    cell "One"\n'
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertEqual(out.count("CELL TEXT."), 1)
        self.assertIn("== kit.vard:5 cell (imported by use.vard; named by grid)\n", out)

    def test_a_term_inside_a_description_printed_whole_does_not_print_again(self):
        files = {
            "kit.vard": self.KIT,
            "use.vard": (
                'from "kit.vard" import Kit\n\ndescribe Use\n\n'
                'Kit.grid Home:\n    "One"\n'
            ),
        }
        out = self.printed(files, "use.vard")
        self.assertEqual(out.count("GRID TEXT."), 1)
        self.assertEqual(out.count("CELL TEXT."), 1)
        self.assertNotIn("read by", out)

    def test_a_slot_of_type_element_brings_no_term(self):
        kit = (
            "describe Kit:\n"
            "    element box:\n        > BOX TEXT.\n        content: list[element]  main\n"
            "    element cell:\n        > CELL TEXT.\n        title: text  main\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import box\n\ndescribe Use\n\nlet n = box\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn("BOX TEXT.", out)
        self.assertNotIn("CELL TEXT.", out)

    def test_a_slot_names_a_type_that_is_no_term(self):
        kit = (
            "describe Kit:\n"
            "    element box:\n        kind: Size  main\n\n"
            "enum Size:\n    small\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import box\n\ndescribe Use\n\nlet n = box\n',
        }
        self.assertIn(
            "== kit.vard:5 Size (named by box)\nenum Size:\n    small\n",
            self.printed(files, "use.vard"),
        )

    DATA = (
        "describe Data\n    > DATA PROSE.\n\n"
        "enum Stage:\n    > STAGE PROSE.\n    open\n\n"
        "entity Customer:\n    id: text identity\n    stage: Stage\n\n"
        "state customers: set[Customer]\n    > STATE PROSE.\n\n"
        "input Fields: Customer[stage]\n    > INPUT PROSE.\n"
    )

    def test_a_state_prints_what_its_type_names_however_far(self):
        out = self.printed(
            {
                "data.vard": self.DATA,
                "use.vard": 'from "data.vard" import customers\n\ndescribe Use\n',
            },
            "use.vard",
        )
        self.assertIn("customers (imported by use.vard)", out)
        self.assertIn("STATE PROSE.", out)
        self.assertIn("== data.vard:8 Customer (named by customers)\n", out)
        self.assertIn("== data.vard:4 Stage (named by Customer)\n", out)
        self.assertIn("STAGE PROSE.", out)

    def test_a_name_that_is_no_term_still_brings_no_description(self):
        out = self.printed(
            {
                "data.vard": self.DATA,
                "use.vard": 'from "data.vard" import customers\n\ndescribe Use\n',
            },
            "use.vard",
        )
        self.assertNotIn("DATA PROSE.", out)
        self.assertNotIn("describe Data", out)

    def test_each_kind_of_declaration_names_its_types(self):
        for text, named in (
            ("type Alias: Target\n", "Target"),
            ("input Alias: Target[id]\n", "Target"),
            ("input Alias: Target.grouped\n", "Target"),
            ("let alias(x: Target) = x\n", "Target"),
            ("state alias: list[Target?]\n", "Target"),
            ("state alias: Target.one\n", "Target"),
            (
                "enum Alias:\n    one:\n        target: Target\n",
                "Target",
            ),
            (
                "entity Alias:\n    id: int identity\n    target: Target\n",
                "Target",
            ),
            (
                "struct Alias:\n    group grouped:\n        target: Target\n",
                "Target",
            ),
            ("event alias(t: Target) by staff:\n    > Go.\n", "Target"),
            (
                "event alias() by staff:\n    returns:\n        t: Target\n",
                "Target",
            ),
        ):
            with self.subTest(text=text):
                name = text.split("(")[0].split(":")[0].split()[1]
                files = {
                    "kinds.vard": (
                        "describe Kinds\n\n"
                        "entity Target:\n    id: int identity\n"
                        "    group grouped:\n        code: int\n\n" + text
                    ),
                    "use.vard": f'from "kinds.vard" import {name}\n\ndescribe Use\n',
                }
                self.assertIn(
                    f"== kinds.vard:3 {named} (named by {name})\n",
                    self.printed(files, "use.vard"),
                )

    def test_a_term_names_a_type_through_each_place_it_writes_one(self):
        for term in (
            "action alias(t: Target)",
            "host alias: Target",
            "host alias(t: Target): int",
        ):
            with self.subTest(term=term):
                files = {
                    "kinds.vard": (
                        f"describe Kinds:\n    {term}\n\nstruct Target:\n    n: int\n"
                    ),
                    "use.vard": 'from "kinds.vard" import alias\n\ndescribe Use\n',
                }
                self.assertIn(
                    "Target (named by alias)", self.printed(files, "use.vard")
                )

    def test_an_interface_element_names_the_types_of_its_parameters(self):
        files = {
            "kit.vard": "describe Kit:\n    element page:\n        title: text  main\n",
            "kinds.vard": (
                'from "kit.vard" import page\n\ndescribe Kinds\n\n'
                "struct Target:\n    n: int\n\n"
                'page alias(t: Target) "Title":\n    title: "x"\n'
            ),
            "use.vard": 'from "kinds.vard" import alias\n\ndescribe Use\n',
        }
        self.assertIn("Target (named by alias)", self.printed(files, "use.vard"))

    def test_a_type_resolves_in_the_file_that_wrote_it(self):
        files = {
            "types.vard": "describe Types\n\nstruct Target:\n    n: int\n",
            "data.vard": 'from "types.vard" import Target\n\ndescribe Data\n\n'
            "state s: Target\n",
            "use.vard": 'from "data.vard" import s\n\ndescribe Use\n',
        }
        self.assertIn(
            "== types.vard:3 Target (named by s)\nstruct Target:\n    n: int\n",
            self.printed(files, "use.vard"),
        )

    def test_a_description_printed_whole_names_the_types_of_its_terms(self):
        files = {
            "kit.vard": (
                "describe Kit:\n    host h: Target\n\nstruct Target:\n    n: int\n"
            ),
            "use.vard": 'from "kit.vard" import Kit\n\ndescribe Use\n',
        }
        self.assertIn("Target (named by h)", self.printed(files, "use.vard"))

    def test_a_header_does_not_name_the_types_of_its_body(self):
        files = {
            "kit.vard": (
                "describe Kit\n    > Prose.\n\naction a(t: Target)\n\n"
                "struct Target:\n    n: int\n"
            ),
            "use.vard": 'from "kit.vard" import Kit\n\ndescribe Use\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn("Prose.", out)
        self.assertNotIn("Target", out)

    def test_a_qualified_read_of_a_state_follows_its_type(self):
        files = {
            "data.vard": self.DATA,
            "use.vard": 'from "data.vard" import Data\n\ndescribe Use\n\n'
            "let n = Data.customers\n",
        }
        self.assertIn("Customer (named by customers)", self.printed(files, "use.vard"))

    def test_a_declaration_names_another_of_its_own_name(self):
        files = {
            "data.vard": (
                "describe Data\n\nentity Customer:\n    > ENTITY PROSE.\n"
                "    id: int identity\n"
            ),
            "forms.vard": (
                'from "data.vard" import Data\n\ndescribe Forms\n\n'
                "input Customer: Data.Customer[id]\n"
            ),
            "use.vard": 'from "forms.vard" import Customer\n\ndescribe Use\n',
        }
        self.assertEqual(self.run_on(files, "use.vard")[0], 0)
        out = self.printed(files, "use.vard")
        self.assertIn("== data.vard:3 Customer (named by Customer)\n", out)
        self.assertIn("ENTITY PROSE.", out)

    def test_types_that_name_each_other_print_once(self):
        files = {
            "data.vard": (
                "describe Data\n\n"
                "struct A:\n    b: B?\n    me: A?\n\n"
                "struct B:\n    a: A?\n"
            ),
            "use.vard": 'from "data.vard" import A\n\ndescribe Use\n',
        }
        out = self.printed(files, "use.vard")
        self.assertEqual(out.count("struct A:"), 1)
        self.assertEqual(out.count("struct B:"), 1)

    def test_a_type_of_the_chain_is_not_printed_again(self):
        files = {
            "data.vard": "describe Data\n\nstruct T:\n    n: int\n\nstate s: T\n",
            "use.vard": 'from "data.vard" import s\n\ndescribe Use\n\nstruct Own:\n'
            "    n: int\n",
        }
        out = self.printed(files, "use.vard")
        self.assertEqual(out.count("struct Own:"), 1)

    def test_a_name_that_nothing_declares_and_a_core_type_print_nothing(self):
        files = {
            "data.vard": ("describe Data\n\nstate s: Missing\n\nstate t: refusal\n"),
            "use.vard": 'from "data.vard" import s, t\n\ndescribe Use\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn("state s: Missing", out)
        self.assertIn("state t: refusal", out)
        self.assertNotIn("named by", out)

    def test_prose_prints_under_the_name_it_belongs_to(self):
        for decl, name, prose in (
            ("type Alias: text\n    > P.\n", "Alias", "P."),
            ("enum Alias:\n    > P.\n    one\n        > Q.\n", "Alias", "Q."),
            ("input Alias: T[n]\n    > P.\n", "Alias", "P."),
            ("state alias: T\n    > P.\n", "alias", "P."),
        ):
            with self.subTest(decl=decl):
                files = {
                    "data.vard": "describe Data\n\nentity T:\n    n: int identity\n\n"
                    + decl,
                    "use.vard": f'from "data.vard" import {name}\n\ndescribe Use\n',
                }
                self.assertIn(prose, self.printed(files, "use.vard"))

    def test_a_parameter_a_result_and_each_option_name_terms(self):
        kit = (
            "describe Kit:\n"
            "    element yes:\n        > YES TEXT.\n        title: text  main\n"
            "    element no:\n        > NO TEXT.\n        title: text  main\n"
            "    element res:\n        > RES TEXT.\n        title: text  main\n"
            "    element arg:\n        > ARG TEXT.\n        title: text  main\n"
            "    action ask(question: yes or no)\n"
            "    host pick(of: arg): res\n"
        )
        files = {
            "kit.vard": kit,
            "ask.vard": 'from "kit.vard" import ask\n\ndescribe Use\n\nlet n = ask\n',
            "pick.vard": 'from "kit.vard" import pick\n\ndescribe Use\n\nlet n = pick\n',
        }
        out = self.printed(files, "ask.vard")
        self.assertIn("== kit.vard:2 yes (named by ask)\n", out)
        self.assertIn("== kit.vard:5 no (named by ask)\n", out)
        self.assertNotIn("ARG TEXT.", out)
        out = self.printed(files, "pick.vard")
        self.assertIn("== kit.vard:11 arg (named by pick)\n", out)
        self.assertIn("== kit.vard:8 res (named by pick)\n", out)
        self.assertNotIn("YES TEXT.", out)

    def test_an_exposed_name_and_a_name_type_name_terms(self):
        kit = (
            "describe Kit:\n"
            "    element cell:\n        > CELL TEXT.\n        title: text  main\n"
            "    element row:\n        > ROW TEXT.\n        title: text  main\n"
            "    element box:\n"
            "        name: name[cell]  main\n"
            "        exposes current: row\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import box\n\ndescribe Use\n\nlet n = box\n',
        }
        out = self.printed(files, "use.vard")
        self.assertIn("== kit.vard:2 cell (named by box)\n", out)
        self.assertIn("== kit.vard:5 row (named by box)\n", out)

    def test_a_reference_slot_names_a_term(self):
        kit = (
            "describe Kit:\n"
            "    element link:\n        title: text  main\n        to: page  reference\n"
            "    element page:\n        > PAGE TEXT.\n        title: text  main\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import link\n\ndescribe Use\n\nlet n = link\n',
        }
        self.assertIn(
            "== kit.vard:5 page (named by link)\n", self.printed(files, "use.vard")
        )

    # A slot that a parent writes, for a term that a child specializes: what prints is
    # what `vard check` makes of a line there.

    SPEC_WEB = (
        "describe Web\n"
        "    > WEB TEXT.\n\n"
        "element link:\n"
        "    > LINK TEXT.\n"
        "    title: text  main\n\n"
        "element page:\n"
        "    > PAGE TEXT.\n"
        "    links: list[link]  main\n"
    )
    SPEC_ADMIN = (
        'describe Admin as Web from "web.vard"\n'
        "    > ADMIN TEXT.\n\n"
        "rule codes:\n"
        '    no_note, label "An admin link needs a note"\n\n'
        "element link as Web.link:\n"
        "    > ADMIN LINK TEXT.\n"
        "    note: text?\n"
        "    requires:\n"
        "        exists note  else no_note\n"
    )

    def spec_printed(self, use: str) -> str:
        files = {
            "web.vard": self.SPEC_WEB,
            "admin.vard": self.SPEC_ADMIN,
            "use.vard": use,
        }
        return self.printed(files, "use.vard")

    def test_a_bare_term_brings_the_base_that_a_line_makes(self):
        out = self.spec_printed(
            'from "admin.vard" import page\n\ndescribe Use\n\npage Home:\n    "One"\n'
        )
        self.assertIn("== web.vard:4 link (named by page)\n", out)
        self.assertNotIn("ADMIN LINK TEXT.", out)

    def test_a_term_read_through_a_description_brings_its_specialization(self):
        out = self.spec_printed(
            'from "admin.vard" import Admin\n\ndescribe Use\n\n'
            'Admin.page Home:\n    "One"\n'
        )
        self.assertIn("== web.vard:4 link (named by page)\n", out)
        self.assertIn("== admin.vard:7 link (named by page)\n", out)

    def test_a_term_the_file_names_prints_with_its_specialization_once(self):
        out = self.spec_printed(
            'from "admin.vard" import page, link\n\ndescribe Use\n\n'
            'page Home:\n    "One"\n    link "Two"\n'
        )
        self.assertEqual(out.count("ADMIN LINK TEXT."), 1)
        self.assertIn(
            "== admin.vard:7 link (imported by use.vard; named by page)\n", out
        )

    def test_a_specialization_read_qualified_prints_with_its_base(self):
        out = self.spec_printed(
            'from "admin.vard" import page, Admin\n\ndescribe Use\n\n'
            'page Home:\n    Admin.link "One"\n'
        )
        self.assertIn("== web.vard:4 link (read by use.vard; named by page)\n", out)
        self.assertIn("== admin.vard:7 link (read by use.vard)\n", out)

    def test_a_specializations_base_is_not_a_read(self):
        out = self.spec_printed('from "admin.vard" import Admin\n\ndescribe Use\n')
        self.assertNotIn("LINK TEXT.", out)

    # What a description states at its own level.

    def test_a_term_prints_what_its_description_states_at_its_level(self):
        words = (
            "describe Words:\n"
            "    > Words prose.\n\n"
            "    rule codes:\n"
            '        no_title, label "A box needs a title"\n\n'
            "    requires:\n"
            "        all b: box:\n"
            "            exists b.title\n"
            "        else no_title\n\n"
            "    on refused: notify refusal.message\n\n"
            '    rule "WORD-RULE":\n'
            "        > Rule prose.\n\n"
            "    action notify(message: text)\n\n"
            "    element box:\n"
            "        title: text?\n"
            "        requires:\n"
            "            exists title  else no_title\n\n"
            "    element other:\n"
            "        > Other prose.\n"
            "        title: text  main\n"
        )
        files = {
            "words.vard": words,
            "use.vard": 'from "words.vard" import box\n\ndescribe Use\n\nlet n = box\n',
        }
        self.assertIn(
            "== words.vard:1 Words prose (imported by use.vard)\n"
            "describe Words:\n"
            "    > Words prose.\n\n"
            "    rule codes:\n"
            '        no_title, label "A box needs a title"\n\n'
            "    requires:\n"
            "        all b: box:\n"
            "            exists b.title\n"
            "        else no_title\n\n"
            "    on refused: notify refusal.message\n\n"
            '    rule "WORD-RULE":\n'
            "        > Rule prose.\n\n",
            self.printed(files, "use.vard"),
        )

    def test_a_header_prints_what_its_body_states_at_its_level(self):
        kit = (
            "describe Kit\n"
            "    > Kit prose.\n\n"
            "rule codes:\n"
            '    no_title, label "A box needs a title"\n\n'
            "on refused: notify refusal.message\n\n"
            "let unread = 1\n\n"
            "action notify(message: text)\n\n"
            "element box:\n"
            "    title: text?\n"
            "    requires:\n"
            "        exists title  else no_title\n"
        )
        expected = (
            "describe Kit\n"
            "    > Kit prose.\n\n"
            "rule codes:\n"
            '    no_title, label "A box needs a title"\n\n'
            "on refused: notify refusal.message\n"
        )
        for use, heading in (
            ('from "kit.vard" import Kit\n\ndescribe Use\n', "Kit"),
            (
                'from "kit.vard" import box\n\ndescribe Use\n\nlet n = box\n',
                "Kit prose",
            ),
        ):
            with self.subTest(heading):
                files = {"kit.vard": kit, "use.vard": use}
                out = self.printed(files, "use.vard")
                self.assertIn(
                    f"== kit.vard:1 {heading} (imported by use.vard)\n{expected}", out
                )
                self.assertNotIn("let unread", out)

    def test_a_description_entry_may_hold_the_spaces_the_grammar_allows(self):
        kit = (
            "describe Kit\n"
            "    > Kit prose.\n\n"
            "rule  codes :\n"
            '    no_title, label "A box needs a title"\n\n'
            "requires :\n"
            "    all b: box:\n"
            "        exists b.title\n"
            "    else no_title\n\n"
            "on  refused : notify refusal.message\n\n"
            "action notify(message: text)\n\n"
            "element box:\n"
            "    title: text?\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import Kit\n\ndescribe Use\n',
        }
        code, out, err = self.run_on(files, "use.vard")
        self.assertEqual((code, err), (0, ""))
        for text in ("rule  codes :", "requires :", "on  refused :"):
            self.assertIn(text, out)

    def test_an_event_requires_is_not_a_description_entry(self):
        kit = (
            "describe Kit\n\n"
            "event go(n: int) by user:\n"
            "    requires:\n"
            "        n > 0  else bad\n"
        )
        files = {
            "kit.vard": kit,
            "use.vard": 'from "kit.vard" import Kit\n\ndescribe Use\n',
        }
        self.assertNotIn("requires:", self.printed(files, "use.vard"))

    def test_the_shop_interface_prints_what_its_descriptions_state(self):
        code, out, err = self.run_on({}, str(SHOP / "ui.vard"))
        self.assertEqual((code, err), (0, ""))
        for text in (
            "A field is in both clear_when_empty and skip_when_empty",
            "else duplicate_path",
            "on refused: notify refusal.message",
            "A form that reviews changes needs the initial record in values",
        ):
            self.assertIn(text, out)

    def test_the_shop_interface(self):
        code, out, err = self.run_on({}, str(SHOP / "ui.vard"))
        self.assertEqual((code, err), (0, ""))
        headings = [line for line in out.splitlines() if line.startswith("== ")]
        chain = [str(SHOP / f"{n}.vard") for n in ("app", "model", "actions", "ui")]
        self.assertEqual(headings[:4], [f"== {path} (chain)" for path in chain])
        names = [heading.split()[2] for heading in headings[4:]]
        self.assertEqual(
            list(dict.fromkeys(names)),
            [
                "WebUI",
                "AdminUI",
                "page",
                "tabs",
                "tab",
                "view",
                "section",
                "table",
                "form",
                "field",
                "fields",
                "button",
                "picker",
                "notify",
                "open",
                "ask",
                "confirm",
                "link",
                "step",
                "search",
                "filter",
            ],
        )
