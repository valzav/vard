"""Run a plugin's generator with `vard generate` (vard.engine, vard.plugin).

Each test installs its plugins as packages in a folder of its own on `sys.path`: a
`.dist-info` folder whose `entry_points.txt` registers the plugin, beside the module
that holds it. Vard then finds a plugin as it finds one of any installed package.
plugins/tables/tests runs the generator of a package of this repository.
"""

from __future__ import annotations

import ast
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from vard import cli, engine
from vard.plugin import INTERFACE

ROOT = Path(__file__).resolve().parent.parent

MODEL = """\
describe Fixture

entity Item:
    id: int identity

state items: set[Item]
state more: set[Item]
"""

# Writes one file that the settings name and one in folders that are not there yet.
WRITES = """\
from vard.plugin import Plugin


def generate(project):
    states = project.model(project.settings["model"]).states
    names = "".join(state.name + "\\n" for state in states)
    return {project.settings["out"]: names, "deep/er/two.txt": "two\\n"}


plugin = Plugin(generate=generate)
"""

# Writes through a path with `..` after a link, and beside it.
THROUGH_A_LINK = """\
from vard.plugin import Plugin

plugin = Plugin(
    generate=lambda project: {"linked/../one.txt": "one\\n", "one.txt": "other\\n"}
)
"""

UNMAPPED = """\
from vard.plugin import Plugin, Problem, Unmapped


def generate(project):
    raise Unmapped([Problem("a.vard", 3, "first"), Problem("b.vard", 5, "second")])


plugin = Plugin(generate=generate)
"""

ONE_PROBLEM = """\
from vard.plugin import Plugin, Problem


def generate(project):
    raise Problem(project.file, 1, "the settings name no model")


plugin = Plugin(generate=generate)
"""

# A plugin of a later interface reads a name that this interface does not have.
ANOTHER_INTERFACE = "from vard.plugin import a_name_of_a_later_interface\n"

NO_GENERATOR = """\
from vard.plugin import Plugin

plugin = Plugin()
"""

NO_PLUGIN = "plugin = {}\n"

# Fails with an error that is no problem of the project.
BROKEN = """\
from vard.plugin import Plugin


def generate(project):
    raise OSError("cannot read the template")


plugin = Plugin(generate=generate)
"""


# Writes each file that the settings list, with the file's path as its text, and
# reports a problem when the settings ask for one.
LISTED = """\
from vard.plugin import Plugin, Problem


def generate(project):
    if project.settings.get("fail"):
        raise Problem(project.file, 1, "asked to fail")
    return {path: path + "\\n" for path in project.settings["files"]}


plugin = Plugin(generate=generate)
"""


class Case(unittest.TestCase):
    """Each test has a folder of installed packages and a project's folder, which is
    the current folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name, "site")
        self.site.mkdir()
        sys.path.insert(0, str(self.site))
        self.addCleanup(sys.path.remove, str(self.site))
        self.addCleanup(os.chdir, os.getcwd())
        project = Path(tmp.name, "project")
        project.mkdir()
        os.chdir(project)

    def install(
        self, name: str, source: str, package: str = "", interface: int = INTERFACE
    ) -> str:
        """Install a package that registers plugin `name`, for an interface, as the
        object `plugin` of a module with this source. The result is the module's
        name."""
        package = package or f"vard-{name}"
        folder = package.replace("-", "_")
        module = f"fake_{folder}"
        info = self.site / f"{folder}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n"
        )
        (info / "entry_points.txt").write_text(
            f"[vard.plugins.{interface}]\n{name} = {module}:plugin\n"
        )
        (self.site / f"{module}.py").write_text(source)
        importlib.invalidate_caches()
        self.addCleanup(sys.modules.pop, module, None)
        return module

    def generate(self, name: str) -> tuple[int, str]:
        """Run `vard generate NAME`: the exit code and stderr. Nothing is printed."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["generate", name])
        self.assertEqual(out.getvalue(), "")
        return code, err.getvalue()

    def refused(self, name: str) -> str:
        """The message of a run that writes no file."""
        code, err = self.generate(name)
        self.assertEqual(code, 2, err)
        written = [path for path in Path().rglob("*") if path.name != "vard.toml"]
        self.assertEqual(written, [])
        return err


class Generate(Case):
    def test_a_named_plugin_writes_its_files_in_the_folder_of_vard_toml(self):
        self.install("lister", WRITES)
        Path("vard.toml").write_text(
            '[plugins.lister]\nmodel = "specs/model.vard"\nout = "states.txt"\n'
        )
        Path("specs").mkdir()
        Path("specs/model.vard").write_text(MODEL)
        # The paths of the settings and of the files do not depend on the folder that
        # the command runs in.
        os.chdir("specs")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(Path("../states.txt").read_text(), "items\nmore\n")
        self.assertEqual(Path("../deep/er/two.txt").read_text(), "two\n")
        self.assertEqual(sorted(os.listdir()), ["model.vard"])

    def test_a_problem_names_its_file_from_the_folder_that_the_command_runs_in(self):
        self.install("lister", WRITES)
        Path("vard.toml").write_text(
            '[plugins.lister]\nmodel = "specs/model.vard"\nout = "states.txt"\n'
        )
        Path("specs").mkdir()
        Path("specs/model.vard").write_text(MODEL + "state lost: set[Missing]\n")
        os.chdir("specs")
        code, err = self.generate("lister")
        self.assertEqual(code, 2)
        self.assertEqual(
            err,
            "vard: model.vard:8: the model does not check: undeclared type Missing\n",
        )

    def test_a_plugin_that_vard_toml_does_not_name_is_not_loaded(self):
        named = self.install("lister", WRITES)
        other = self.install("other", WRITES)
        Path("vard.toml").write_text(
            '[plugins.lister]\nmodel = "model.vard"\nout = "states.txt"\n'
        )
        Path("model.vard").write_text(MODEL)
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertIn(named, sys.modules)
        self.assertNotIn(other, sys.modules)
        code, err = self.generate("other")
        self.assertEqual(code, 2)
        self.assertEqual(
            err,
            "vard: vard.toml:1: [plugins] does not name plugin other; add "
            "[plugins.other] to turn it on\n",
        )
        self.assertNotIn(other, sys.modules)

    def test_a_named_plugin_that_no_package_provides_is_reported(self):
        Path("vard.toml").write_text("[plugins.absent]\n")
        self.assertEqual(
            self.refused("absent"),
            "vard: vard.toml:1: no installed package provides plugin absent; install "
            "the plugin's package where vard is installed\n",
        )

    def test_a_plugin_for_another_interface_is_reported_and_not_loaded(self):
        module = self.install("newer", ANOTHER_INTERFACE, interface=INTERFACE + 1)
        Path("vard.toml").write_text("[plugins.newer]\n")
        self.assertEqual(
            self.refused("newer"),
            "vard: vard.toml:1: plugin newer of package vard-newer is written for "
            f"interface {INTERFACE + 1} of vard.plugin, and this vard has interface "
            f"{INTERFACE}; install the package's version for interface {INTERFACE}\n",
        )
        self.assertNotIn(module, sys.modules)

    def test_a_path_keeps_its_links_and_two_paths_stay_two_files(self):
        self.install("linker", THROUGH_A_LINK)
        Path("vard.toml").write_text("[plugins.linker]\n")
        Path("other/child").mkdir(parents=True)
        os.symlink(os.path.join("other", "child"), "linked")
        self.assertEqual(self.generate("linker"), (0, ""))
        self.assertEqual(Path("other/one.txt").read_text(), "one\n")
        self.assertEqual(Path("one.txt").read_text(), "other\n")

    def test_a_plugin_without_a_generator_is_reported(self):
        self.install("words", NO_GENERATOR)
        Path("vard.toml").write_text("[plugins.words]\n")
        self.assertEqual(
            self.refused("words"), "vard: vard.toml:1: plugin words has no generator\n"
        )

    def test_an_entry_point_that_is_no_plugin_is_reported(self):
        self.install("thing", NO_PLUGIN)
        Path("vard.toml").write_text("[plugins.thing]\n")
        self.assertEqual(
            self.refused("thing"),
            "vard: vard.toml:1: plugin thing of package vard-thing is no "
            "vard.plugin.Plugin\n",
        )

    def test_two_packages_that_provide_one_name_are_reported(self):
        first = self.install("twice", WRITES, "first-package")
        second = self.install("twice", WRITES, "second-package")
        Path("vard.toml").write_text("[plugins.twice]\n")
        self.assertEqual(
            self.refused("twice"),
            "vard: vard.toml:1: the packages first-package and second-package each "
            "provide a plugin named twice; uninstall all but one\n",
        )
        self.assertNotIn(first, sys.modules)
        self.assertNotIn(second, sys.modules)

    def test_a_name_with_a_dot_is_named_as_toml_reads_it(self):
        Path("vard.toml").write_text("[plugins.acme.tables]\n")
        self.assertEqual(
            self.refused("acme.tables"),
            "vard: vard.toml:1: [plugins] does not name plugin acme.tables; add "
            '[plugins."acme.tables"] to turn it on\n',
        )

    def test_a_vard_toml_that_cannot_be_read_is_reported(self):
        Path("vard.toml").write_text("[plugins.lister]\n")
        os.chmod("vard.toml", 0)
        self.addCleanup(os.chmod, os.path.abspath("vard.toml"), 0o600)
        code, err = self.generate("lister")
        self.assertEqual(
            (code, err),
            (2, "vard: vard.toml:1: cannot read the file: Permission denied\n"),
        )

    def test_a_folder_without_a_project_is_reported(self):
        self.assertEqual(
            self.refused("lister"),
            "vard: vard.toml:1: no vard.toml here or above; a project names plugin "
            "lister under [plugins] of its vard.toml\n",
        )


class Problems(Case):
    """A generator that reports a place writes no file."""

    def test_each_place_that_a_generator_reports_is_printed(self):
        self.install("strict", UNMAPPED)
        Path("vard.toml").write_text("[plugins.strict]\n")
        self.assertEqual(
            self.refused("strict"), "vard: a.vard:3: first\nvard: b.vard:5: second\n"
        )

    def test_a_generator_may_report_one_place(self):
        self.install("strict", ONE_PROBLEM)
        Path("vard.toml").write_text("[plugins.strict]\n")
        self.assertEqual(
            self.refused("strict"), "vard: vard.toml:1: the settings name no model\n"
        )

    def test_a_model_that_does_not_check_is_reported(self):
        self.install("lister", WRITES)
        Path("vard.toml").write_text(
            '[plugins.lister]\nmodel = "model.vard"\nout = "states.txt"\n'
        )
        Path("model.vard").write_text(MODEL + "state lost: set[Missing]\n")
        code, err = self.generate("lister")
        self.assertEqual(code, 2)
        self.assertEqual(
            err,
            "vard: model.vard:8: the model does not check: undeclared type Missing\n",
        )
        self.assertFalse(os.path.exists("states.txt"))
        self.assertFalse(os.path.exists("deep"))

    def test_an_error_of_a_plugin_that_is_no_problem_is_not_caught(self):
        self.install("broken", BROKEN)
        Path("vard.toml").write_text("[plugins.broken]\n")
        with self.assertRaisesRegex(OSError, "cannot read the template"):
            self.generate("broken")


class EarlierRuns(Case):
    """Vard keeps the list of the files that each plugin's generator wrote last, and
    moves a file of that list that a run no longer writes to the backup folder. It
    removes no file, and it moves no file that is not in the list."""

    def setUp(self):
        super().setUp()
        self.install("lister", LISTED)

    def settings(self, *files: str, fail: bool = False, **others: list[str]) -> None:
        """Write the vard.toml: the files of plugin lister, and of other plugins."""
        plugins = {"lister": list(files), **others}
        text = "".join(
            f"[plugins.{name}]\nfiles = {json.dumps(paths)}\n"
            for name, paths in plugins.items()
        )
        Path("vard.toml").write_text(text + ("fail = true\n" if fail else ""))

    def listed(self) -> object:
        return json.loads(Path("vard.generated.json").read_text())

    def tree(self) -> list[str]:
        """Every file of the project, but its vard.toml."""
        return sorted(
            path.as_posix()
            for path in Path().rglob("*")
            if path.is_file() and path.name != "vard.toml"
        )

    def test_a_run_lists_the_files_that_each_plugin_wrote(self):
        self.install("second", LISTED)
        self.settings("b.txt", "deep/a.txt", second=["c.txt"])
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.listed(), {"lister": ["b.txt", "deep/a.txt"]})
        self.assertEqual(self.generate("second"), (0, ""))
        self.assertEqual(
            self.listed(), {"lister": ["b.txt", "deep/a.txt"], "second": ["c.txt"]}
        )
        # The same run gives the same bytes.
        before = Path("vard.generated.json").read_bytes()
        self.assertEqual(self.generate("second"), (0, ""))
        self.assertEqual(Path("vard.generated.json").read_bytes(), before)
        self.assertEqual(
            before,
            b'{\n  "lister": [\n    "b.txt",\n    "deep/a.txt"\n  ],\n'
            b'  "second": [\n    "c.txt"\n  ]\n}\n',
        )

    def test_a_file_that_the_plugin_no_longer_writes_moves_to_the_backup_folder(self):
        self.settings("a.txt", "deep/b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt")
        self.assertEqual(
            self.generate("lister"),
            (
                0,
                (
                    "vard: plugin lister no longer writes deep/b.txt; moved it to "
                    ".vard/backup/deep/b.txt\n"
                ),
            ),
        )
        self.assertEqual(
            self.tree(), [".vard/backup/deep/b.txt", "a.txt", "vard.generated.json"]
        )
        self.assertEqual(Path(".vard/backup/deep/b.txt").read_text(), "deep/b.txt\n")
        self.assertEqual(self.listed(), {"lister": ["a.txt"]})
        # The next run has nothing to move.
        self.assertEqual(self.generate("lister"), (0, ""))

    def test_a_file_that_no_run_wrote_stays(self):
        # One file is older than the list, one is written by hand beside a generated
        # file, and one is a file of another plugin.
        self.install("second", LISTED)
        Path("deep").mkdir()
        Path("deep/old.txt").write_text("of an earlier vard\n")
        self.settings("deep/a.txt", "deep/b.txt", second=["deep/c.txt"])
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.generate("second"), (0, ""))
        Path("deep/mine.txt").write_text("by hand\n")
        self.settings("deep/a.txt", second=["deep/c.txt"])
        code, err = self.generate("lister")
        self.assertEqual(code, 0)
        self.assertIn("no longer writes deep/b.txt", err)
        self.assertEqual(
            self.tree(),
            [
                ".vard/backup/deep/b.txt",
                "deep/a.txt",
                "deep/c.txt",
                "deep/mine.txt",
                "deep/old.txt",
                "vard.generated.json",
            ],
        )

    def test_a_file_that_is_written_again_is_replaced_with_no_copy(self):
        self.settings("a.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        Path("a.txt").write_text("changed by hand\n")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(Path("a.txt").read_text(), "a.txt\n")
        self.assertEqual(self.tree(), ["a.txt", "vard.generated.json"])

    def test_a_moved_file_keeps_what_a_person_changed_in_it(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        Path("b.txt").write_text("changed by hand\n")
        self.settings("a.txt")
        self.assertEqual(self.generate("lister")[0], 0)
        self.assertEqual(Path(".vard/backup/b.txt").read_text(), "changed by hand\n")

    def test_a_newer_copy_replaces_an_older_one(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt")
        self.assertEqual(self.generate("lister")[0], 0)
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        Path("b.txt").write_text("the second\n")
        self.settings("a.txt")
        self.assertEqual(self.generate("lister")[0], 0)
        self.assertEqual(Path(".vard/backup/b.txt").read_text(), "the second\n")
        self.assertEqual(
            self.tree(), [".vard/backup/b.txt", "a.txt", "vard.generated.json"]
        )

    def test_a_run_that_reports_a_problem_moves_nothing(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt", fail=True)
        self.assertEqual(
            self.generate("lister"), (2, "vard: vard.toml:1: asked to fail\n")
        )
        self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])
        self.assertEqual(self.listed(), {"lister": ["a.txt", "b.txt"]})

    def test_a_list_that_cannot_be_read_stops_the_run(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt", "c.txt")
        message = (
            "vard: vard.generated.json:1: the file is no list of generated files; "
            "repair it, or delete it and run again, which leaves the files of "
            "earlier runs where they are\n"
        )
        for text in (
            "<<<<<<< HEAD\n",
            "[]\n",
            '{"lister": "a.txt"}\n',
            '{"lister": [1]}\n',
            # A name that stands twice, once with a value that is no list.
            '{"lister": "a.txt", "lister": ["b.txt"]}\n',
            '{"lister": ["b.txt"], "lister": "a.txt"}\n',
            "\xff\n",
        ):
            with self.subTest(text=text):
                Path("vard.generated.json").write_text(text, encoding="latin-1")
                self.assertEqual(self.generate("lister"), (2, message))
                self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])
        # Without the list, the run knows no file of an earlier run.
        os.remove("vard.generated.json")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(
            self.tree(), ["a.txt", "b.txt", "c.txt", "vard.generated.json"]
        )
        self.assertEqual(self.listed(), {"lister": ["a.txt", "c.txt"]})

    def no_list(self, path: str) -> tuple[int, str]:
        """What a run answers whose generator gives the path of the list."""
        message = (
            f"vard: {path}: plugin lister writes this file, and Vard keeps the list "
            "of the generated files in it; nothing was written\n"
        )
        return 2, message

    def test_a_generator_cannot_write_the_file_of_the_list(self):
        # A first run, which has no list yet, writes neither file.
        self.settings("a.txt", "vard.generated.json")
        self.assertEqual(self.generate("lister"), self.no_list("vard.generated.json"))
        self.assertEqual(self.tree(), [])
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        before = Path("vard.generated.json").read_bytes()
        # A later run moves no file and keeps the list, whatever spells the path.
        for path in ("vard.generated.json", "deep/../vard.generated.json"):
            with self.subTest(path=path):
                self.settings("a.txt", "c.txt", path)
                self.assertEqual(self.generate("lister"), self.no_list(path))
                self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])
                self.assertEqual(Path("vard.generated.json").read_bytes(), before)

    def test_another_spelling_of_the_list_is_the_list_where_the_system_says_so(self):
        spelled = "Vard.Generated.JSON"
        self.settings("a.txt", spelled)
        # Whether this file system takes two spellings of a name for one file.
        if not os.path.exists("VARD.TOML"):
            self.assertEqual(self.generate("lister"), (0, ""))
            self.assertEqual(
                self.tree(), sorted([spelled, "a.txt", "vard.generated.json"])
            )
            self.assertEqual(Path(spelled).read_text(), spelled + "\n")
            return
        # A first run has no list to ask the system about.
        self.assertEqual(self.generate("lister"), self.no_list(spelled))
        self.assertEqual(self.tree(), [])
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        before = Path("vard.generated.json").read_bytes()
        self.settings("a.txt", spelled)
        self.assertEqual(self.generate("lister"), self.no_list(spelled))
        self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])
        self.assertEqual(Path("vard.generated.json").read_bytes(), before)

    def test_a_listed_file_that_is_gone_is_forgotten(self):
        self.settings("a.txt", "b.txt", "c.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        # A person removed one file, and put a folder in the place of another.
        os.remove("b.txt")
        os.remove("c.txt")
        Path("c.txt").mkdir()
        Path("c.txt/kept.txt").write_text("by hand\n")
        self.settings("a.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(
            self.tree(), ["a.txt", "c.txt/kept.txt", "vard.generated.json"]
        )
        self.assertEqual(self.listed(), {"lister": ["a.txt"]})

    def test_another_spelling_of_a_written_path_is_no_other_file(self):
        Path("deep").mkdir()
        self.settings("deep/../a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt", "./b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])
        self.assertEqual(self.listed(), {"lister": ["./b.txt", "a.txt"]})

    def test_a_file_outside_the_project_keeps_its_whole_path(self):
        Path("project").mkdir()
        os.chdir("project")
        self.settings("../out/a.txt", "in.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("in.txt")
        outside = os.path.realpath("../out/a.txt").lstrip(os.sep)
        kept = os.path.join(".vard", "backup", "outside", outside)
        self.assertEqual(
            self.generate("lister"),
            (
                0,
                (
                    "vard: plugin lister no longer writes ../out/a.txt; moved it to "
                    f"{kept}\n"
                ),
            ),
        )
        self.assertEqual(Path(kept).read_text(), "../out/a.txt\n")
        self.assertFalse(os.path.exists("../out/a.txt"))

    def test_the_paths_of_a_move_start_at_the_folder_that_the_command_runs_in(self):
        self.settings("deep/a.txt", "deep/b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("deep/a.txt")
        os.chdir("deep")
        self.assertEqual(
            self.generate("lister"),
            (
                0,
                (
                    "vard: plugin lister no longer writes ../deep/b.txt; moved it to "
                    "../.vard/backup/deep/b.txt\n"
                ),
            ),
        )
        self.assertEqual(Path("../.vard/backup/deep/b.txt").read_text(), "deep/b.txt\n")

    def test_a_file_that_cannot_be_moved_stops_the_run(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        # The backup folder cannot be made where a file has its name.
        Path(".vard").write_text("no folder\n")
        self.settings("a.txt", "c.txt")
        code, err = self.generate("lister")
        self.assertEqual(code, 2)
        self.assertTrue(
            err.startswith("vard: b.txt: cannot move it to .vard/backup/b.txt: "), err
        )
        self.assertTrue(
            err.endswith("; move the file away yourself, and run again\n"), err
        )
        self.assertEqual(
            self.tree(), [".vard", "a.txt", "b.txt", "vard.generated.json"]
        )
        self.assertEqual(self.listed(), {"lister": ["a.txt", "b.txt"]})

    def test_a_file_that_another_plugins_list_names_stays(self):
        self.install("second", LISTED)
        self.settings("a.txt", "shared.txt", second=["shared.txt"])
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.generate("second"), (0, ""))
        self.settings("a.txt", second=["shared.txt"])
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.tree(), ["a.txt", "shared.txt", "vard.generated.json"])
        self.assertEqual(self.listed(), {"lister": ["a.txt"], "second": ["shared.txt"]})

    def test_a_link_in_the_place_of_a_listed_file_stays(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        # A person put a link to a file of their own in the place of a generated one.
        Path("mine").mkdir()
        Path("mine/b.txt").write_text("by hand\n")
        os.remove("b.txt")
        os.symlink(os.path.join("mine", "b.txt"), "b.txt")
        self.settings("a.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertTrue(os.path.islink("b.txt"))
        self.assertEqual(Path("b.txt").read_text(), "by hand\n")
        self.assertFalse(os.path.exists(".vard"))
        self.assertEqual(self.listed(), {"lister": ["a.txt"]})

    def test_a_listed_file_that_cannot_be_seen_stops_the_run(self):
        self.settings("a.txt", "deep/b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("a.txt", "c.txt")
        os.chmod("deep", 0)
        self.addCleanup(os.chmod, os.path.abspath("deep"), 0o700)
        self.assertEqual(
            self.generate("lister"),
            (
                2,
                (
                    "vard: deep/b.txt: cannot tell whether the file is there: Permission "
                    "denied\n"
                ),
            ),
        )
        self.assertFalse(os.path.exists("c.txt"))
        self.assertEqual(self.listed(), {"lister": ["a.txt", "deep/b.txt"]})
        # With the folder open again, the next run finishes the work.
        os.chmod("deep", 0o700)
        self.assertEqual(self.generate("lister")[0], 0)
        self.assertEqual(
            self.tree(),
            [".vard/backup/deep/b.txt", "a.txt", "c.txt", "vard.generated.json"],
        )

    def test_a_list_that_cannot_be_put_in_its_place_stays_as_it_was(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        before = Path("vard.generated.json").read_bytes()
        self.settings("a.txt")
        replace = os.replace

        def full(source, target):
            if os.path.basename(target) == engine.LISTING:
                raise OSError(28, "No space left on device")
            replace(source, target)

        with unittest.mock.patch.object(engine.os, "replace", full):
            code, err = self.generate("lister")
        self.assertEqual(code, 2)
        self.assertEqual(
            err.splitlines()[-1],
            "vard: vard.generated.json: No space left on device",
        )
        self.assertEqual(Path("vard.generated.json").read_bytes(), before)
        # The file that held the new list is gone, and b.txt was moved before it.
        self.assertEqual(
            self.tree(), [".vard/backup/b.txt", "a.txt", "vard.generated.json"]
        )
        # The next run has the list of the run before, and writes its own.
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.listed(), {"lister": ["a.txt"]})

    def test_a_run_that_is_interrupted_leaves_no_file_of_its_own(self):
        self.settings("a.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        before = Path("vard.generated.json").read_bytes()
        self.settings("a.txt", "b.txt")
        replace = os.replace

        def interrupted(source, target):
            if os.path.basename(target) == engine.LISTING:
                raise KeyboardInterrupt
            replace(source, target)

        with (
            unittest.mock.patch.object(engine.os, "replace", interrupted),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.generate("lister")
        # The list of the run before stays, and no file held the new list.
        self.assertEqual(Path("vard.generated.json").read_bytes(), before)
        self.assertEqual(self.tree(), ["a.txt", "b.txt", "vard.generated.json"])

    def test_two_spellings_of_one_file_in_the_list_are_moved_once(self):
        # On a system that does not tell `name.txt` from `Name.txt`, the two paths
        # are one file, which the first move takes. A system that tells them apart
        # has no file of the second name, and passes anyway.
        self.settings("name.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        Path("vard.generated.json").write_text('{"lister": ["Name.txt", "name.txt"]}\n')
        self.settings("c.txt")
        code, err = self.generate("lister")
        self.assertEqual(code, 0)
        self.assertEqual(err.count("no longer writes"), 1)
        self.assertEqual(
            sorted(os.listdir()), [".vard", "c.txt", "vard.generated.json", "vard.toml"]
        )
        (kept,) = os.listdir(".vard/backup")
        self.assertEqual(kept.lower(), "name.txt")
        self.assertEqual(Path(".vard/backup", kept).read_text(), "name.txt\n")
        self.assertEqual(self.listed(), {"lister": ["c.txt"]})

    def test_a_file_beside_the_list_stays(self):
        # The list is written to a new file first, which takes no name that a file
        # of the project has.
        Path("vard.generated.json.new").write_text("by hand\n")
        self.settings("a.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(self.generate("lister"), (0, ""))
        self.assertEqual(Path("vard.generated.json.new").read_text(), "by hand\n")
        self.assertEqual(
            self.tree(), ["a.txt", "vard.generated.json", "vard.generated.json.new"]
        )

    def test_a_name_that_a_merge_left_twice_counts_once(self):
        self.settings("a.txt", "b.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        # Git merges two branches into such a list with no conflict.
        Path("vard.generated.json").write_text(
            '{\n  "lister": [\n    "a.txt"\n  ],\n  "lister": [\n    "b.txt"\n  ]\n}\n'
        )
        self.settings("c.txt")
        code, err = self.generate("lister")
        self.assertEqual(code, 0)
        self.assertIn("no longer writes a.txt", err)
        self.assertIn("no longer writes b.txt", err)
        self.assertEqual(
            self.tree(),
            [
                ".vard/backup/a.txt",
                ".vard/backup/b.txt",
                "c.txt",
                "vard.generated.json",
            ],
        )
        self.assertEqual(self.listed(), {"lister": ["c.txt"]})

    def test_a_file_written_under_another_case_takes_its_new_name(self):
        # A system that does not tell `name.txt` from `Name.txt` shows what the
        # order of the steps is for: there, a file that the run wrote first would
        # be the file that is moved. A system that tells them apart passes anyway.
        self.settings("name.txt")
        self.assertEqual(self.generate("lister"), (0, ""))
        self.settings("Name.txt")
        self.assertEqual(
            self.generate("lister"),
            (
                0,
                (
                    "vard: plugin lister no longer writes name.txt; moved it to "
                    ".vard/backup/name.txt\n"
                ),
            ),
        )
        self.assertEqual(
            sorted(os.listdir()),
            [".vard", "Name.txt", "vard.generated.json", "vard.toml"],
        )
        self.assertEqual(Path("Name.txt").read_text(), "Name.txt\n")
        self.assertEqual(Path(".vard/backup/name.txt").read_text(), "name.txt\n")


class Section(Case):
    """`[plugins]` of `vard.toml` holds a table of settings for each plugin."""

    def test_plugins_is_a_table(self):
        Path("vard.toml").write_text("plugins = 3\n")
        self.assertEqual(
            self.refused("lister"),
            "vard: vard.toml:1: [plugins] of vard.toml is a table\n",
        )

    def test_the_settings_of_a_plugin_are_a_table(self):
        Path("vard.toml").write_text('[plugins]\nlister = "on"\n')
        self.assertEqual(
            self.refused("lister"),
            "vard: vard.toml:1: [plugins.lister] is a table: the settings of plugin "
            "lister\n",
        )


class Boundary(unittest.TestCase):
    """A plugin of this repository reads Vard through `vard.plugin` only, as a plugin
    of another repository does."""

    def test_a_plugin_imports_nothing_of_vard_but_the_plugin_interface(self):
        sources = sorted(ROOT.glob("plugins/*/src/**/*.py"))
        self.assertTrue(sources, "no plugin source was found in plugins/")
        for source in sources:
            imported: list[str] = []
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    imported += [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    module = node.module or ""
                    imported += [f"{module}.{alias.name}" for alias in node.names]
            beyond = [
                name
                for name in imported
                if name.split(".")[0] == "vard"
                and name.split(".")[:2] != ["vard", "plugin"]
            ]
            with self.subTest(str(source.relative_to(ROOT))):
                self.assertEqual(beyond, [])


if __name__ == "__main__":
    unittest.main()
