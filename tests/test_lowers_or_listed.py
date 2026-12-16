"""What passes `vard check` lowers or is listed (core review of 2026-11-08: decisions 3.4
and 2.6): a field, an event parameter, and a response field take no optional list or
set, and `vard check FILE` lists the events that do not lower."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file
from test_project import UNLOWERED, ProjectCase

from vard import application

HEAD = """\
describe Probe

codes:
    bad  blocked

entity Item:
    id: int identity

state items: set[Item]

contract probe
    actors: staff
    default deny: bad
"""


def problems(text: str) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "probe.vard")
        path.write_text(model_file(HEAD + text))
        return [d.message for d in application.check(application.load(str(path)))]


class OptionalCollections(unittest.TestCase):
    def test_a_field_takes_no_optional_list_or_set(self):
        for written, kind, default in (
            ("list[text]?", "list", "[]"),
            ("set[text]?", "set", "{}"),
            ("Tags?", "list", "[]"),
        ):
            message = (
                f"field Pair.tags cannot be an optional {kind}: a {kind} is never "
                f"missing, only empty; give it the default `= {default}`"
            )
            with self.subTest(written=written):
                self.assertEqual(
                    problems(
                        f"type Tags: list[text]\n\nstruct Pair:\n    tags: {written}\n"
                    ),
                    [message],
                )

    def test_an_event_parameter_takes_no_optional_list_or_set(self):
        for written, kind in (("list[text]?", "list"), ("set[Item]?", "set")):
            message = (
                f"parameter xs of test cannot be an optional {kind}: a {kind} is "
                "never missing, only empty"
            )
            with self.subTest(written=written):
                self.assertEqual(
                    problems(
                        f"\nevent test(xs: {written}) by staff:\n"
                        "    requires:\n        true  else bad\n"
                    ),
                    [message],
                )

    def test_a_response_field_takes_no_optional_list(self):
        message = (
            "response field found cannot be an optional list: a list is never "
            "missing, only empty"
        )
        self.assertEqual(
            problems(
                "\nevent test() by staff:\n    returns:\n        found: list[text]?\n"
                "    requires:\n        true  else bad\n"
            ),
            [message],
        )

    def test_a_default_stands_for_an_omitted_list_or_set(self):
        self.assertEqual(
            problems(
                "struct Pair:\n    tags: list[text] = []\n    kinds: set[text] = {}\n"
            ),
            [],
        )


class CheckListsUnlowered(ProjectCase):
    """`vard check FILE` lists the events that do not lower, as `vard check` over a
    project does, and keeps its exit code."""

    def check(self, files: dict[str, str], path: str) -> tuple[int, str]:
        code, out, err = self.run_in(files, ".", "check", path)
        self.assertEqual(err, "")
        return code, out

    def listed(self, out: str) -> list[str]:
        return out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]

    def test_a_file_lists_its_events_that_do_not_lower(self):
        code, out = self.check({"shop.vard": UNLOWERED}, "shop.vard")
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.listed(out),
            [
                "   shop.vard:23: gate, admission: a list as a value does not lower yet",
                "   shop.vard:30: close, transition: a list as a value does not lower yet",
            ],
        )

    def test_a_file_lists_the_events_of_the_files_it_reads(self):
        front = 'describe Front as Shop from "shop.vard"\n    > The front.\n'
        code, out = self.check(
            {"shop.vard": UNLOWERED, "front.vard": front}, "front.vard"
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.listed(out),
            [
                "   shop.vard:23: gate, admission: a list as a value does not lower yet",
                "   shop.vard:30: close, transition: a list as a value does not lower yet",
            ],
        )

    def test_a_number_of_any_size_is_run(self):
        # The lowering held a number of at most 127 bits, and listed an event with a larger one.
        big = str(2**127)
        for written in (f"{big}.0 > 0", f"{big} + 0.5 != 0", f"-{big} + 0.5 != 0"):
            with self.subTest(written):
                model = model_file(
                    HEAD
                    + "\nevent test() by staff:\n    requires:\n"
                    + f"        {written}  else bad\n"
                )
                code, out = self.check({"probe.vard": model}, "probe.vard")
                self.assertEqual(code, 0, out)
                self.assertNotIn("cannot run yet", out)

    def test_a_file_whose_events_lower_lists_none(self):
        model = UNLOWERED.split("\nevent gate")[0].replace(
            "events: keep, gate, close", "events: keep"
        )
        code, out = self.check({"shop.vard": model}, "shop.vard")
        self.assertEqual(code, 0, out)
        self.assertNotIn("cannot run yet", out)

    def test_a_file_with_a_problem_lists_none(self):
        model = UNLOWERED.replace("n: int\n", "n: Unknown\n")
        code, out = self.check({"shop.vard": model}, "shop.vard")
        self.assertEqual(code, 1, out)
        self.assertNotIn("cannot run yet", out)


if __name__ == "__main__":
    unittest.main()
