"""A chain of `let` names that read one another, longer than Python's limit of nested
calls: `vard check` reports a check that passes the limit as one problem, finds the
declarations in force through a chain of any length, and a program that does not lower
a chain says so."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from test_project import ProjectCase

from vard import application, asked, host, project, project_check
from vard.notation import NOTATION
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema

# A chain of this many names passes the limit wherever one name costs one call.
SIZE = sys.getrecursionlimit()
DEEP = (
    f"probe.vard:1: checking this file passes Python's limit of {SIZE} nested calls: "
    "a line reads a `let` name through too many others, a type nests too deep, or a "
    "file imports a description through too many others"
)
STOP = (
    f"lowering it passes Python's limit of {SIZE} nested calls: a line reads a `let` "
    "name through too many others, the rules of a structure read host values of "
    "other structures through too many others, or a line nests too deep"
)
READ = (
    f"reading it passes Python's limit of {SIZE} nested calls: a line reads a `let` "
    "name through too many others, or nests too deep"
)


EVENT = """\
describe Probe
contract probe
    actors: staff
    default deny: denied
    events: go
codes:
    denied blocked
entity Box:
    id: int identity
    n: int
state boxes: set[Box]
    invariant:
        all b in boxes:
            b.n <= LIMIT
event go(k: int) by staff:
    requires:
        k == a0  else denied
"""


def chain(size: int, link: str = "{}", last: str = "1") -> str:
    """Names that each read the name below, against the order of the lines."""
    names = "".join(f"let a{i} = {link.format(f'a{i + 1}')}\n" for i in range(size))
    return f"{names}let a{size} = {last}\n"


def along(size: int) -> str:
    """Names that each read the name above, in the order of the lines."""
    names = "".join(f"let a{i} = a{i + 1}\n" for i in range(size - 1, -1, -1))
    return f"let a{size} = 1\n{names}"


def imports(size: int) -> dict[str, str]:
    """Files that each import the description of the next, and a root that imports the
    description of the first."""
    files = {
        f"part-{i}.vard": f'from "part-{i + 1}.vard" import D{i + 1}\ndescribe D{i}\n'
        for i in range(size - 1)
    }
    files[f"part-{size - 1}.vard"] = f"describe D{size - 1}\n"
    files["root.vard"] = 'from "part-0.vard" import D0\ndescribe Root\n'
    return files


class LetChains(ProjectCase):
    def test_a_check_that_passes_the_limit_is_one_problem(self):
        # Each model reads through its chain by calls inside one another: the type of
        # a name that stands below, the decimal places of a name that a field takes,
        # and a list type that holds the list type of the name above.
        box = "struct Box:\n    n: int\nlet box = Box(n: a0)\n"
        lists = "".join(
            f"let a{i} = [a{i + 1}, a{i + 1}]\n" for i in range(SIZE - 1, -1, -1)
        )
        for name, lets in (
            ("a name below", chain(SIZE)),
            ("decimal places", along(SIZE) + box),
            ("a type in a type", f"let a{SIZE} = 1\n{lists}"),
        ):
            with self.subTest(name):
                files = {"probe.vard": "describe Probe\n" + lets}
                code, out, err = self.run_in(files, ".", "check", "probe.vard")
                self.assertEqual((code, err), (1, ""), out)
                self.assertEqual(out.splitlines()[-2:], ["problems: 1", f"   {DEEP}"])

    def test_a_check_of_another_file_that_passes_the_limit_names_that_file(self):
        files = {
            "lib.vard": "describe Lib\n" + chain(SIZE),
            "probe.vard": 'from "lib.vard" import a0\n' + EVENT.replace("LIMIT", "1"),
        }
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (1, ""), out)
        deep = DEEP.replace("probe.vard", "lib.vard")
        self.assertEqual(out.splitlines()[-2:], ["problems: 1", f"   {deep}"])

    def test_a_walk_of_imported_descriptions_that_passes_the_limit_is_one_problem(
        self,
    ):
        # The loader reads the chain from a list. The check, and the requirements of
        # the root that a project reads, walk each description that a file imports with
        # those that its file imports, by calls inside one another.
        toml = (
            f'[project]\nnotation = {NOTATION}\nroots = ["root.vard"]\n'
            'files = ["root.vard"]\n'
        )
        files = {"vard.toml": toml, **imports(SIZE)}
        deep = DEEP.replace("probe.vard", "root.vard")
        for command in (("check",), ("check", "root.vard")):
            with self.subTest(command=command):
                code, out, err = self.run_in(files, ".", *command)
                self.assertEqual((code, err), (1, ""), out)
                self.assertEqual(out.splitlines()[-2:], ["problems: 1", f"   {deep}"])
        code, out, err = self.run_in(files, ".", "requirements", "root.vard")
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(err, f"vard: {deep}\n")

    def test_a_project_reads_a_check_that_passes_the_limit_as_a_problem(self):
        # The files of a project are read for their contracts before each is checked.
        toml = (
            f'[project]\nnotation = {NOTATION}\nroots = ["probe.vard"]\n'
            'files = ["probe.vard"]\n'
        )
        files = {"vard.toml": toml, "probe.vard": "describe Probe\n" + chain(SIZE)}
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, files)
            os.chdir(tmp)
            try:
                with self.assertRaises(project_check.Unchecked) as unchecked:
                    project_check.checked(project.listing_project())
            finally:
                os.chdir(before)
        self.assertEqual(unchecked.exception.problems, [DEEP])

    def test_a_rule_scenario_reads_a_check_that_passes_the_limit_as_a_problem(self):
        scenario = (
            "```vard\n# base: probe\ndescribe Probe\n" + chain(SIZE) + "```\n"
            '```toml\nname = "deep"\nbase = "probe"\nexpect = []\n```\n'
        )
        files = {"ui.vard": "describe UI\n", "deep.md": scenario}
        code, out, err = self.run_in(files, ".", "scenarios", "ui.vard", "deep.md")
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn("FAIL  deep", out)
        self.assertIn(DEEP.replace("probe.vard", "scenario.vard"), out)
        self.assertIn("0 of 1 scenarios pass", out)

    def test_a_chain_of_another_file_is_in_force(self):
        # The event reads the first name of a chain that another file holds. The
        # declarations in force are found through every name of the chain.
        files = {
            "lib.vard": "describe Lib\n" + along(SIZE),
            "probe.vard": 'from "lib.vard" import a0\n' + EVENT.replace("LIMIT", "1"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, files)
            model = application.load(str(Path(tmp, "probe.vard")))
            self.assertEqual(application.check(model), [])
            schema = Schema(model)
            with self.assertRaises(CompileError) as stop:
                asked.event(Prepared(schema), "go")
        self.assertEqual(stop.exception.message, f"event go: {STOP}")
        self.assertEqual(stop.exception.line, 16)

    def test_the_states_in_force_keep_the_order_of_the_names(self):
        # The states of another file are in force in the order in which the lines
        # name them: what a called definition reads comes before what the arguments
        # of the call read.
        lib = (
            "describe Lib\n"
            "entity Box:\n    id: int identity\n"
            "state second: set[Box]\nstate first: set[Box]\nstate third: set[Box]\n"
            "let f(n: int) = count(first) + n\n"
        )
        line = "f(count(before.second)) + count(before.third) > k"
        files = {
            "lib.vard": lib,
            "probe.vard": 'from "lib.vard" import f, second, third\n'
            + EVENT.replace("LIMIT", "1").replace("k == a0", line),
        }
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, files)
            model = application.load(str(Path(tmp, "probe.vard")))
            self.assertEqual(application.check(model), [])
            force = application.in_force(Schema(model).c)
        states = [state.name for state in force.states.values()]
        self.assertEqual(states, ["boxes", "first", "second", "third"])

    def test_an_event_that_reads_a_chain_too_long_to_lower_is_listed(self):
        files = {"probe.vard": EVENT.replace("LIMIT", "1") + along(SIZE)}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("problems: 0", out)
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        self.assertEqual(listed, [f"   probe.vard:15: go, admission: {STOP}"])
        for transition in (False, True):
            with self.subTest(transition=transition):
                code, said = self.asks(files, "probe.vard", "go", transition)
                self.assertEqual(code, 2, said)
                self.assertIn(f"probe.vard:15: event go: {STOP}", said)

    def test_a_state_that_reads_a_chain_too_long_to_lower_says_so(self):
        # The invariant reads the chain of another file, whose check has read the
        # type of each name before.
        probe = EVENT.replace("LIMIT", "a0").replace("k == a0", "k == 1")
        files = {
            "lib.vard": "describe Lib\n" + along(SIZE),
            "probe.vard": 'from "lib.vard" import a0\n' + probe,
        }
        code, said = self.asks(files, "probe.vard")
        self.assertEqual(code, 2, said)
        self.assertIn(f"probe.vard:1: the loaded state: {STOP}", said)

    def test_a_shorter_chain_lowers(self):
        # A tenth of the limit: the lowering reads each name by a few calls.
        files = {"probe.vard": EVENT.replace("LIMIT", "a0") + chain(SIZE // 10)}
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("cannot run yet", out)
        for event, transition in (("go", False), ("go", True), (None, False)):
            with self.subTest(event=event, transition=transition):
                # The attempt has no actor, and the state lacks its states: what is said is of the snapshot.
                _, said = self.asks(files, "probe.vard", event, transition)
                self.assertNotIn("nested calls", said)
                self.assertNotIn("lower", said)

    def test_a_host_reads_a_check_that_passes_the_limit_as_a_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "probe.vard"))
            Path(path).write_text("describe Probe\n" + chain(SIZE))
            with self.assertRaises(host.Unchecked) as unchecked:
                host.read(path)
        found = [(p.line, p.message) for p in unchecked.exception.problems]
        self.assertEqual(found, [(1, DEEP.split(":1: ")[1])])

    def test_a_host_reads_an_event_that_passes_the_limit_as_a_problem(self):
        # The file checks, and `vard check` lists the event with the events that do not
        # lower.
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp, "probe.vard"))
            Path(path).write_text(EVENT.replace("LIMIT", "1") + along(SIZE))
            with self.assertRaises(host.Unchecked) as unchecked:
                host.read(path)
        found = [(p.file, p.line, p.message) for p in unchecked.exception.problems]
        self.assertEqual(found, [(path, 15, f"event go: {READ}")])
