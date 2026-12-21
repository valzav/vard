"""Readers that read a type through its aliases, or an element's kind through the kinds
that it specializes, by calls inside one another: `vard.plugin` reports an element or a
type whose reading passes Python's limit of nested calls as a `Problem`, and `vard.host`
as one problem of an `Unchecked`."""

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path

from test_let_chains import SIZE
from test_plugin_interface import THINGS, Case, named

from vard import host, plugin

# A field of this many nested lists checks: the check of an entity's field passes up to
# 988 lists with a limit of 1000 (2026-12-02). A generator that reads its type from
# inside this many calls of its own passes the limit: 900 and 200 are more than 1000.
DEPTH = SIZE - 100
CALLS = 200
ELEMENT = (
    f"reading this element passes Python's limit of {SIZE} nested calls: it "
    "specializes another through too many others, or reads a type that nests too deep "
    "through its aliases"
)
FIELD = (
    f"reading the type of this field passes Python's limit of {SIZE} nested calls: "
    "it nests too deep through its aliases"
)


def lists(depth: int) -> str:
    """The aliases T0 to T{depth}: each a list of the next, and the last an int."""
    return f"\ntype T{depth}: int\n" + "".join(
        f"type T{i}: list[T{i + 1}]\n" for i in range(depth - 1, -1, -1)
    )


def within(calls: int, read: Callable[[], object]) -> object:
    """Call read from inside `calls` calls of one another, as a generator may."""
    return read() if calls == 0 else within(calls - 1, read)


class Hosts(unittest.TestCase):
    def read(self, files: dict[str, str]) -> tuple[str, list[tuple[str, int, str]]]:
        """The problems of the root of the files, as a host reads it."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                Path(tmp, name).write_text(text)
            root = str(Path(tmp, "root.vard"))
            with self.assertRaises(host.Unchecked) as raised:
                host.read(root)
        return root, [(p.file, p.line, p.message) for p in raised.exception.problems]

    def test_a_host_whose_type_nests_past_the_limit_is_a_problem(self):
        # The check does not read the items of a host's set.
        root, found = self.read(
            {"root.vard": "describe Root:\n    host result: set[T0]\n" + lists(SIZE)}
        )
        message = (
            f"host result: reading it passes Python's limit of {SIZE} nested calls: "
            "a type that it reads nests too deep through its aliases"
        )
        self.assertEqual(found, [(root, 2, message)])

    def test_an_element_whose_slot_reads_such_a_host_is_a_problem(self):
        # The check does not read the items of a host's set, also where a slot of a
        # collection reads it.
        root, found = self.read(
            {
                "root.vard": "describe UI\nelement panel for describe:\n"
                "    items: collection\n\ndescribe Root:\n"
                "    host values: set[T0]\n    panel:\n        items: values\n"
                + lists(SIZE)
            }
        )
        self.assertEqual(found, [(root, 7, ELEMENT)])

    def test_an_element_that_specializes_too_many_others_is_a_problem(self):
        # Files that each describe an element that specializes the element of the
        # next, and a root that writes the element of the first.
        files = {
            f"part-{i}.vard": f'describe D{i} as D{i + 1} from "part-{i + 1}.vard"\n'
            f"element page as D{i + 1}.page:\n    > The page of the next.\n"
            for i in range(SIZE - 1)
        }
        files[f"part-{SIZE - 1}.vard"] = (
            f"describe D{SIZE - 1}\nelement page for describe:\n    caption: text?\n"
        )
        files["root.vard"] = (
            'from "part-0.vard" import page\ndescribe Root:\n    page:\n'
            '        caption: "Root"\n'
        )
        root, found = self.read(files)
        self.assertEqual(found, [(root, 3, ELEMENT)])


class Generators(Case):
    def test_a_type_read_from_inside_calls_of_the_generator(self):
        things = THINGS.replace(
            "    weight: int?\n\nstate", "    weight: int?\n    marks: T0 = []\n\nstate"
        )
        self.assertIn("    marks: T0 = []\n", things)
        line = things.splitlines().index("    marks: T0 = []") + 1
        project = self.project(things=things + lists(DEPTH))
        ui = project.interface()
        (rows,) = named(ui, "ThingsTable").slots["rows"]
        assert isinstance(rows, plugin.StateValue) and rows.record is not None
        marks = next(f for f in rows.record.fields if f.name == "marks")
        model = project.model("things.vard")
        held = next(f for s in model.states for f in s.fields if f.name == "marks")
        for read in (lambda: ui.type(marks), lambda: model.type(held)):
            self.assertIsInstance(read(), plugin.Type)
            with self.assertRaises(plugin.Problem) as raised:
                within(CALLS, read)
            e = raised.exception
            self.assertEqual((e.file, e.line, e.message), ("things.vard", line, FIELD))


if __name__ == "__main__":
    unittest.main()
