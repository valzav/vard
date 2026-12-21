"""Read the `.vard` files of a plugin's source (vard.installed, vard.project).

Each test installs its plugins as packages in a folder of its own on `sys.path`: a
`.dist-info` folder whose `entry_points.txt` registers
the source, beside the package whose folder holds the files. The package fails when it
is imported, so a test that passes did not import it. plugins/webui/tests reads the
source of a package of this repository.
"""

from __future__ import annotations

import importlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from vard import cli, plugin
from vard.installed import GENERATORS, SOURCE_INTERFACE, SOURCES
from vard.plugin import INTERFACE

TERMS = """\
describe Kit
    > The terms of a small interface.

element page:
    > A screen.
    title: text
"""

# The same description without the element that the project imports.
NO_PAGE = """\
describe Kit
    > The terms of a small interface.

element screen:
    > A screen.
    title: text
"""

APP = """\
from "kit/terms.vard" import page

describe App
    > An app.

page Home:
    title: "Home"
"""

FAILS = 'raise RuntimeError("Vard ran the code of a package that gives a source")\n'


GENERATES = """\
from vard.plugin import Plugin

plugin = Plugin(generate=lambda project: {})
"""


class Case(unittest.TestCase):
    """Each test has a folder of installed packages and a project's folder, which is
    the current folder and holds app.vard."""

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
        Path("app.vard").write_text(APP)

    def register(self, package: str, group: str, name: str, value: str) -> None:
        info = self.site / f"{package.replace('-', '_')}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n"
        )
        (info / "entry_points.txt").write_text(f"[{group}]\n{name} = {value}\n")
        importlib.invalidate_caches()

    def install(
        self,
        name: str = "kit",
        terms: str = TERMS,
        package: str = "",
        interface: int = SOURCE_INTERFACE,
    ) -> str:
        """Install a package that gives the source `name`, for an interface: a Python
        package that fails on import, with terms.vard in its folder. The result is the
        Python package's name."""
        package = package or f"vard-{name}"
        module = f"fake_{package.replace('-', '_')}"
        self.register(package, f"vard.sources.{interface}", name, module)
        (self.site / module).mkdir()
        (self.site / module / "__init__.py").write_text(FAILS)
        (self.site / module / "terms.vard").write_text(terms)
        self.addCleanup(sys.modules.pop, module, None)
        return module

    def check(self, *args: str) -> tuple[int, str]:
        """Run `vard check app.vard`: the exit code and the problems, each as its line
        of the output."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["check", "app.vard", *args])
        # A problem's line is indented under the count of the problems.
        problems = [
            line.strip() for line in out.getvalue().splitlines() if line[:1] == " "
        ]
        return code, "\n".join(problems)

    def problem(self, *args: str) -> str:
        code, found = self.check(*args)
        self.assertNotEqual(code, 0, found)
        return found

    def generate(self, name: str) -> tuple[int, str]:
        """Run `vard generate NAME`: the exit code and stderr. Nothing is printed."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["generate", name])
        self.assertEqual(out.getvalue(), "")
        return code, err.getvalue()


class Source(Case):
    def test_an_import_reads_a_file_of_a_named_plugin_and_runs_no_code_of_it(self):
        module = self.install()
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(self.check(), (0, ""))
        self.assertNotIn(module, sys.modules)

    def test_the_folder_that_the_command_runs_in_does_not_matter(self):
        self.install()
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("deep").mkdir()
        Path("deep/app.vard").write_text(APP)
        os.chdir("deep")
        self.assertEqual(self.check(), (0, ""))

    def test_a_plugin_that_gives_a_generator_only_takes_no_import(self):
        # The project has a folder of the plugin's name, and its imports still read it.
        self.register("vard-kit", f"{GENERATORS}.1", "kit", "fake_kit:plugin")
        (self.site / "fake_kit.py").write_text(FAILS)
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("kit").mkdir()
        Path("kit/terms.vard").write_text(TERMS)
        self.assertEqual(self.check(), (0, ""))
        self.assertNotIn("fake_kit", sys.modules)

    def test_a_source_on_a_relative_entry_of_the_path_is_one_file(self):
        # Python's path holds an empty or a relative entry when Python runs a command
        # or a module from a folder. The entry file has an absolute path here, and it
        # reaches the source's file a second time by a relative path.
        link = "\nelement link:\n    > A link.\n    title: text\n"
        module = self.install(terms=TERMS + link)
        # The folder's real path, so that a link in the path of the temporary folder
        # gives the file no second path of its own.
        relative = os.path.relpath(os.path.realpath(self.site))
        sys.path.insert(0, relative)
        self.addCleanup(sys.path.remove, relative)
        importlib.invalidate_caches()
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("app.vard").write_text(
            'from "kit/terms.vard" import page\n'
            f'from "../site/{module}/terms.vard" import link\n\n'
            "describe App\n    > An app.\n\n"
            'page Home:\n    title: "Home"\n\n'
            'link Back:\n    title: "Back"\n'
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["check", os.path.abspath("app.vard")])
        self.assertEqual(code, 0, out.getvalue())
        (files,) = [
            line for line in out.getvalue().splitlines() if line.startswith("files:")
        ]
        self.assertEqual(files.count("terms.vard"), 1, files)

    def test_a_source_of_the_command_line_replaces_the_plugin_s(self):
        self.install(terms=NO_PAGE)
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("changed").mkdir()
        Path("changed/terms.vard").write_text(TERMS)
        self.assertIn("app.vard:1: kit/terms.vard declares no page", self.problem())
        self.assertEqual(self.check("--source", "kit=changed"), (0, ""))


class Problems(Case):
    def test_a_plugin_that_the_project_does_not_name_is_reported(self):
        self.install()
        for toml in (None, "[plugins.other]\n"):
            if toml is not None:
                Path("vard.toml").write_text(toml)
            with self.subTest(toml):
                self.assertEqual(
                    self.problem(),
                    "app.vard:1: no file kit/terms.vard; the installed plugin kit has "
                    "this file: add [plugins.kit] to the project's vard.toml to turn "
                    "the plugin on",
                )

    def test_a_named_plugin_that_no_package_provides_is_reported(self):
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.problem(),
            "app.vard:1: no file kit/terms.vard; [plugins] names plugin kit, and no "
            "installed package provides it: install the plugin's package where vard "
            "is installed",
        )

    def test_a_file_that_the_source_does_not_hold_is_reported(self):
        module = self.install()
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("app.vard").write_text(APP.replace("terms.vard", "other.vard"))
        folder = os.path.relpath(self.site / module)
        self.assertEqual(
            self.problem(),
            f"app.vard:1: no file kit/other.vard in source kit, at {folder}",
        )

    def test_a_source_under_sources_and_from_a_plugin_is_reported(self):
        self.install()
        Path("vard.toml").write_text('[sources]\nkit = "../kit"\n\n[plugins.kit]\n')
        stated = (
            "vard.toml:1: [sources] names source kit, and plugin kit gives a source "
            "of that name; remove one of the two from vard.toml"
        )
        self.assertEqual(self.problem(), stated)
        # The file states the source twice whatever a run reads in its place.
        Path("changed").mkdir()
        self.assertEqual(self.problem("--source", "kit=changed"), stated)

    def test_a_plugin_whose_name_is_no_source_s_name_gives_no_source(self):
        # A path that starts with `.` or `..` is relative whatever a plugin is named.
        for name in (".", "..", "a/b"):
            self.install(name=name, package=f"vard-{len(name)}{name.count('.')}")
            Path("vard.toml").write_text(f'[plugins."{name}"]\n')
            with self.subTest(name):
                self.assertEqual(
                    self.problem(),
                    f"vard.toml:1: plugin {name} gives a source, and a source's name "
                    f"is one word, unlike {name!r}",
                )

    def test_a_source_for_another_interface_is_reported_at_the_import(self):
        module = self.install(interface=SOURCE_INTERFACE + 1)
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.problem(),
            f"app.vard:1: no file kit/terms.vard; plugin kit of package vard-kit gives "
            f"its source for source interface {SOURCE_INTERFACE + 1}, and this vard has "
            f"source interface {SOURCE_INTERFACE}: install the package's version for "
            f"interface {SOURCE_INTERFACE}",
        )
        self.assertNotIn(module, sys.modules)

    def test_a_missing_file_under_the_name_of_a_generator_is_reported(self):
        self.register("vard-kit", f"{GENERATORS}.1", "kit", "fake_kit:plugin")
        (self.site / "fake_kit.py").write_text(FAILS)
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.problem(),
            "app.vard:1: no file kit/terms.vard; plugin kit gives no source, so the "
            "path names a file beside app.vard",
        )
        self.assertNotIn("fake_kit", sys.modules)

    def test_an_import_hook_of_an_installed_package_is_not_asked(self):
        # The package's folder is not on Python's path: only the hook finds it, as
        # the hook of an editable install does.
        hidden = self.site.parent / "hidden" / "hooked_kit"
        hidden.mkdir(parents=True)
        (hidden / "__init__.py").write_text(FAILS)
        (hidden / "terms.vard").write_text(TERMS)
        asked: list[str] = []

        class Hook:
            @staticmethod
            def find_spec(name: str, path: object = None, target: object = None):
                asked.append(name)
                if name != "hooked_kit":
                    return None
                return importlib.util.spec_from_file_location(
                    name,
                    hidden / "__init__.py",
                    submodule_search_locations=[str(hidden)],
                )

        sys.meta_path.insert(0, Hook)
        self.addCleanup(sys.meta_path.remove, Hook)
        self.assertIsNotNone(importlib.util.find_spec("hooked_kit"))
        asked.clear()
        self.register(
            "vard-kit", f"vard.sources.{SOURCE_INTERFACE}", "kit", "hooked_kit"
        )
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.problem(),
            "vard.toml:1: plugin kit of package vard-kit registers its source as "
            "hooked_kit, and no folder of Python's path holds a package of that "
            "name: a folder with an __init__.py",
        )
        self.assertNotIn("hooked_kit", asked)

    def test_two_packages_that_give_one_source_are_reported(self):
        self.install(package="first-package")
        self.install(package="second-package")
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.problem(),
            "vard.toml:1: the packages first-package and second-package each provide "
            "a plugin named kit; uninstall all but one",
        )

    def test_one_package_provides_a_source_whatever_else_registers_its_name(self):
        # The second package gives a source for another interface only, or a generator.
        # Its version for this interface would be a second provider, so no message
        # advises it.
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.install(package="first-package")
        for group in (
            f"{SOURCES}.{SOURCE_INTERFACE + 1}",
            f"{GENERATORS}.1",
            f"{GENERATORS}.2",
        ):
            self.register("second-package", group, "kit", "fake_other:plugin")
            with self.subTest(group):
                self.assertEqual(
                    self.problem(),
                    "vard.toml:1: the packages first-package and second-package each "
                    "provide a plugin named kit; uninstall all but one",
                )
            shutil.rmtree(self.site / "second_package-1.0.dist-info")

    def test_one_package_gives_a_source_and_a_generator_of_any_number(self):
        module = self.install(package="vard-kit")
        with (self.site / "vard_kit-1.0.dist-info/entry_points.txt").open("a") as f:
            f.write(f"\n[{GENERATORS}.7]\nkit = fake_generator:plugin\n")
        importlib.invalidate_caches()
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(self.check(), (0, ""))
        self.assertNotIn(module, sys.modules)

    def test_two_generators_of_one_name_are_no_problem_of_a_check(self):
        for package in ("first-package", "second-package"):
            self.register(package, f"{GENERATORS}.1", "kit", "fake_kit:plugin")
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("kit").mkdir()
        Path("kit/terms.vard").write_text(TERMS)
        self.assertEqual(self.check(), (0, ""))

    def test_a_group_of_another_name_registers_no_plugin(self):
        self.install()
        for group in (
            f"vard.plugins.docs.{INTERFACE}",
            "vard.sources.x",
            "vard.plugins",
        ):
            self.register(f"other-{len(group)}", group, "kit", "fake_other:plugin")
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(self.check(), (0, ""))
        self.assertEqual(
            self.generate("kit"),
            (2, "vard: vard.toml:1: plugin kit has no generator\n"),
        )

    def test_a_source_that_names_no_package_on_the_path_is_reported(self):
        # Python imports a package to find a module inside it, so Vard does not look.
        module = self.install(name="other")
        (self.site / "no_init").mkdir()
        (self.site / "no_init" / "terms.vard").write_text(TERMS)
        values = (f"{module}.inner", "no_such_package", f"{module}:plugin", "no_init")
        for value in values:
            self.register(
                f"vard-{len(value)}", f"vard.sources.{SOURCE_INTERFACE}", "kit", value
            )
            Path("vard.toml").write_text("[plugins.kit]\n")
            with self.subTest(value):
                self.assertEqual(
                    self.problem(),
                    f"vard.toml:1: plugin kit of package vard-{len(value)} registers "
                    f"its source as {value}, and no folder of Python's path holds a "
                    "package of that name: a folder with an __init__.py",
                )
                self.assertNotIn(module, sys.modules)
            for info in self.site.glob(f"vard_{len(value)}-*.dist-info"):
                for file in info.iterdir():
                    file.unlink()
                info.rmdir()

    def test_a_source_for_another_interface_leaves_the_generator_to_run(self):
        # One package: a generator for this interface, and a source for the next.
        info = self.site / "vard_kit-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: vard-kit\n")
        (info / "entry_points.txt").write_text(
            f"[vard.plugins.{INTERFACE}]\nkit = fake_kit:plugin\n\n"
            f"[vard.sources.{SOURCE_INTERFACE + 1}]\nkit = fake_terms\n"
        )
        (self.site / "fake_kit.py").write_text(GENERATES)
        self.addCleanup(sys.modules.pop, "fake_kit", None)
        importlib.invalidate_caches()
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(self.generate("kit"), (0, ""))

    def test_a_generator_and_a_source_of_two_packages_are_reported(self):
        # One package provides a plugin, whatever it gives.
        self.install(package="second-package")
        self.register(
            "first-package", f"vard.plugins.{INTERFACE}", "kit", "fake_kit:plugin"
        )
        (self.site / "fake_kit.py").write_text(GENERATES)
        Path("vard.toml").write_text("[plugins.kit]\n")
        stated = (
            "vard.toml:1: the packages first-package and second-package each provide "
            "a plugin named kit; uninstall all but one"
        )
        self.assertEqual(self.problem(), stated)
        self.assertEqual(self.generate("kit"), (2, f"vard: {stated}\n"))
        self.assertNotIn("fake_kit", sys.modules)

    def test_two_generators_of_one_name_leave_a_file_to_check(self):
        # Only `vard generate` needs to know which of the two to run.
        for package in ("first-package", "second-package"):
            module = f"fake_{package.replace('-', '_')}"
            self.register(
                package, f"vard.plugins.{INTERFACE}", "kit", f"{module}:plugin"
            )
            (self.site / f"{module}.py").write_text(GENERATES)
        Path("vard.toml").write_text("[plugins.kit]\n")
        Path("kit").mkdir()
        Path("kit/terms.vard").write_text(TERMS)
        self.assertEqual(self.check(), (0, ""))
        stated = (
            "vard: vard.toml:1: the packages first-package and second-package each "
            "provide a plugin named kit; uninstall all but one\n"
        )
        self.assertEqual(self.generate("kit"), (2, stated))

    def test_a_plugin_with_a_source_for_another_interface_has_no_generator(self):
        self.install(interface=SOURCE_INTERFACE + 1)
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.generate("kit"),
            (2, "vard: vard.toml:1: plugin kit has no generator\n"),
        )

    def test_one_package_provides_a_plugin_whatever_the_interface(self):
        # The second package registers the name for another interface only. Its version
        # for this one would be a second provider, so no message advises it.
        stated = (
            "vard.toml:1: the packages first-package and second-package each provide "
            "a plugin named kit; uninstall all but one"
        )
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.install(package="first-package")
        self.install(package="second-package", interface=SOURCE_INTERFACE + 1)
        self.assertEqual(self.problem(), stated)
        for info in self.site.glob("*.dist-info"):
            shutil.rmtree(info)
        for package, number in (("first", INTERFACE), ("second", INTERFACE + 1)):
            group = f"vard.plugins.{number}"
            self.register(f"{package}-package", group, "kit", "fake_kit:plugin")
        self.assertEqual(self.generate("kit"), (2, f"vard: {stated}\n"))

    def test_a_generator_s_number_says_nothing_of_a_source_s(self):
        # A generator of a later number, and the source of the same package still reads.
        module = self.install(package="vard-kit")
        with (self.site / "vard_kit-1.0.dist-info/entry_points.txt").open("a") as f:
            f.write(f"\n[vard.plugins.{INTERFACE + 1}]\nkit = fake_generator:plugin\n")
        (self.site / "fake_generator.py").write_text(GENERATES)
        self.addCleanup(sys.modules.pop, "fake_generator", None)
        importlib.invalidate_caches()
        Path("vard.toml").write_text("[plugins.kit]\n")
        with mock.patch.object(plugin, "INTERFACE", INTERFACE + 1):
            self.assertEqual(self.check(), (0, ""))
            self.assertEqual(self.generate("kit"), (0, ""))
        self.assertEqual(self.generate("kit")[0], 2)
        self.assertNotIn(module, sys.modules)

    def test_a_plugin_that_gives_a_source_only_has_no_generator(self):
        module = self.install()
        Path("vard.toml").write_text("[plugins.kit]\n")
        self.assertEqual(
            self.generate("kit"),
            (2, "vard: vard.toml:1: plugin kit has no generator\n"),
        )
        self.assertNotIn(module, sys.modules)


if __name__ == "__main__":
    unittest.main()
