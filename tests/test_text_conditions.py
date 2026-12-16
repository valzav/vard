"""`starts_with(t, p)`, `ends_with(t, s)`, and `contains(t, s)`: conditions on how a
text is spelled (docs/language-reference.md §5). They read characters and not the
bytes of UTF-8, so these tests spell Russian texts, whose letters take two bytes each."""

from __future__ import annotations

from test_model_scenarios import Case, failed_lines

MODEL = """\
describe Pages

codes:
    not_permitted  blocked
    not_a_page     blocked
    not_markdown   blocked
    has_draft      blocked

entity Page:
    path: text identity
    title: text
    note: text?

state pages: set[Page]

contract wiki
    actors: user
    default deny: not_permitted
    events: add_page

event add_page(path: text, title: text) by user:
    requires:
        starts_with(path, "страницы/")  else not_a_page
        ends_with(path, ".md")  else not_markdown
        not contains(title, "черновик")  else has_draft
    ensures:
        after.pages == before.pages + {Page(path: path, title: title)}
"""
SCENARIOS = """\
describe PagesScenarios as Pages from "pages.vard"

scenario "A page under its folder is added":
    given pages == {}
    when add_page(path: "страницы/мир.md", title: "Мир") by user
    then after.pages == {Page(path: "страницы/мир.md", title: "Мир")}
    refused not_a_page if path == "другое/мир.md"
    refused not_a_page if path == "стр"
    refused not_markdown if path == "страницы/мир.txt"
    refused not_markdown if path == "страницы/мир.mdx"
    refused has_draft if title == "Мир, черновик 2"
"""


def files(*changes: tuple[str, str]) -> dict[str, str]:
    model = MODEL
    for old, new in changes:
        assert model.count(old) == 1, old
        model = model.replace(old, new)
    return {"pages.vard": model, "pages_scenarios.vard": SCENARIOS}


class Scenarios(Case):
    def test_each_condition_holds_and_fails_where_its_text_does(self):
        code, out = self.scenarios(files(), "pages_scenarios.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 1 scenarios pass; 6 of 6 lines pass", out)

    def test_a_condition_that_is_dropped_fails_its_refused_lines(self):
        for line, refused in (
            (
                '        starts_with(path, "страницы/")  else not_a_page\n',
                [
                    'refused not_a_page if path == "другое/мир.md"',
                    'refused not_a_page if path == "стр"',
                ],
            ),
            (
                '        ends_with(path, ".md")  else not_markdown\n',
                [
                    'refused not_markdown if path == "страницы/мир.txt"',
                    'refused not_markdown if path == "страницы/мир.mdx"',
                ],
            ),
            (
                '        not contains(title, "черновик")  else has_draft\n',
                ['refused has_draft if title == "Мир, черновик 2"'],
            ),
        ):
            with self.subTest(refused[0]):
                code, out = self.scenarios(files((line, "")), "pages_scenarios.vard")
                self.assertEqual(code, 1, out)
                self.assertEqual(failed_lines(out), refused)


class Checks(Case):
    def test_a_described_term_may_not_take_the_name_of_a_condition(self):
        # A call names the built-in first, so `contains(t, p)` would read the built-in
        # in a condition and the host value elsewhere.
        for line, problem in (
            ("    host contains(t: text, p: text): bool\n", "host value contains"),
            ("    action starts_with(t: text)\n", "action starts_with"),
        ):
            with self.subTest(line):
                model = MODEL.replace(
                    "state pages: set[Page]\n",
                    f"state pages: set[Page]\n\ndescribe Server:\n{line}",
                )
                code, problems = self.problems(
                    {"pages.vard": model, "pages_scenarios.vard": SCENARIOS},
                    "pages.vard",
                )
                self.assertEqual(code, 1, problems)
                self.assertIn(
                    f"{problem} takes the name of a built-in", " ".join(problems)
                )

    def test_a_condition_takes_two_texts_that_are_present(self):
        line = '        ends_with(path, ".md")  else not_markdown\n'
        for new, problem in (
            (
                "        ends_with(path, 1)  else not_markdown\n",
                "ends_with needs texts, not number",
            ),
            (
                "        ends_with(path)  else not_markdown\n",
                "ends_with takes 2 arguments, not 1",
            ),
            (
                '        ends_with(before.pages[path].note, ".md")  else not_markdown\n',
                "may be missing",
            ),
        ):
            with self.subTest(new):
                code, problems = self.problems(files((line, new)), "pages.vard")
                self.assertEqual(code, 1, problems)
                self.assertIn(problem, " ".join(problems))
