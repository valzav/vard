"""The commands that installed packages add to `vard` (vard.command, docs/cli.md).

Each test installs its packages in a folder of its own on `sys.path`: a `.dist-info`
folder whose `entry_points.txt` registers the command, beside the module that holds it.
"""

from __future__ import annotations

import importlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from vard import cli, command

COUNTS = """\
from vard import application
from vard.command import Command


def configure(parser):
    parser.description = "Count the files of a model."
    parser.add_argument("model")
    parser.add_argument("--exit", type=int, default=0)


def run(args):
    model = application.load(args.model)
    print(len(model.files), "files")
    return args.exit


command = Command(configure, run)
"""

FAILS = 'raise RuntimeError("Vard ran the code of a package")\n'

APP = "describe App\n    > An app.\n"
TERMS = "describe Kit\n\nelement page:\n    title: text\n"


class Case(unittest.TestCase):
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

    def install(self, name: str, source: str, package: str = "vard-more") -> str:
        """Install a package that registers command `name` as the object `command` of a
        module with this source. The result is the module's name."""
        module = f"fake_{package.replace('-', '_')}"
        info = self.site / f"{package.replace('-', '_')}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n"
        )
        (info / "entry_points.txt").write_text(
            f"[{command.GROUP}]\n{name} = {module}:command\n"
        )
        (self.site / f"{module}.py").write_text(source)
        importlib.invalidate_caches()
        self.addCleanup(sys.modules.pop, module, None)
        return module

    def vard(self, *argv: str) -> tuple[int | str | None, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


class AddedCommand(Case):
    def test_a_command_of_a_package_runs_with_its_arguments_and_its_exit_code(self):
        self.install("count", COUNTS)
        code, out, err = self.vard("count", "app.vard", "--exit", "1")
        self.assertEqual((code, out, err), (1, "1 files\n", ""))

    def test_the_command_line_of_the_process_reaches_it(self):
        self.install("count", COUNTS)
        out = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["vard", "count", "app.vard"]),
            redirect_stdout(out),
        ):
            self.assertEqual(cli.main(), 0)

    def test_it_takes_the_option_of_every_command(self):
        self.install("count", COUNTS)
        Path("../hq").mkdir()
        Path("../hq/terms.vard").write_text(TERMS)
        Path("app.vard").write_text(f'from "hq/terms.vard" import page\n\n{APP}')
        self.assertEqual(self.vard("count", "app.vard")[0], 2)
        self.assertEqual(
            self.vard("count", "app.vard", "--source", "hq=../hq"),
            (0, "2 files\n", ""),
        )

    def test_two_dashes_before_a_command_change_nothing(self):
        self.install("count", COUNTS)
        self.assertEqual(self.vard("--", "count", "app.vard"), (0, "1 files\n", ""))
        with mock.patch.object(command, "registered", side_effect=RuntimeError):
            self.assertEqual(self.vard("--", "check", "app.vard")[0], 0)

    def test_a_second_pair_of_dashes_is_no_command(self):
        module = self.install("count", FAILS)
        code, _, err = self.vard("--", "--", "count")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice: '--'", err)
        self.assertNotIn(module, sys.modules)

    def test_an_optional_argument_called_source_keeps_its_default(self):
        self.install(
            "echo",
            "from vard.command import Command\n\n"
            "def configure(parser):\n"
            "    parser.add_argument('source', nargs='?', default='none')\n\n"
            "def run(args):\n"
            "    print(args.source)\n"
            "    return 0\n\n"
            "command = Command(configure, run)\n",
        )
        Path("../hq").mkdir()
        self.assertEqual(self.vard("echo"), (0, "none\n", ""))
        self.assertEqual(
            self.vard("echo", "here", "--source", "hq=../hq"), (0, "here\n", "")
        )

    def test_an_argument_may_have_any_name(self):
        for name in ("command", "source", "sources", "vard_sources", "contract"):
            source = (
                "from vard.command import Command\n\n"
                "def run(args):\n"
                f"    print(args.{name})\n"
                "    return 3\n\n"
                f"command = Command(lambda p: p.add_argument('{name}'), run)\n"
            )
            self.install("echo", source, package=f"vard-{name}")
            with self.subTest(name):
                for given in ("decide", "check"):
                    self.assertEqual(self.vard("echo", given), (3, f"{given}\n", ""))
            shutil.rmtree(self.site / f"vard_{name}-1.0.dist-info")

    def test_a_file_that_does_not_parse_is_reported_as_for_any_command(self):
        self.install("count", COUNTS)
        Path("app.vard").write_text("describe App\n\nevent (:\n")
        code, out, err = self.vard("count", "app.vard")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("vard: app.vard:3: "), err)

    def test_its_help_is_its_own(self):
        self.install("count", COUNTS)
        code, out, _ = self.vard("count", "--help")
        self.assertEqual(code, 0)
        self.assertIn("Count the files of a model.", out)

    def test_the_help_lists_it_and_runs_no_code_of_the_package(self):
        module = self.install("count", FAILS)
        code, out, _ = self.vard("--help")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"count +a command of the package vard-more")
        self.assertNotIn(module, sys.modules)

    def test_an_unknown_command_is_a_usage_error_that_names_the_added_one(self):
        module = self.install("count", FAILS)
        code, _, err = self.vard("cuont")
        self.assertEqual(code, 2)
        self.assertIn("count", err)
        self.assertNotIn(module, sys.modules)


class CommandsOfVard(Case):
    def test_a_package_does_not_replace_a_command_of_vard(self):
        module = self.install("check", FAILS)
        code, out, _ = self.vard("check", "app.vard")
        self.assertEqual(code, 0, out)
        _, out, _ = self.vard("--help")
        self.assertNotIn("vard-more", out)
        self.assertNotIn(module, sys.modules)

    def test_the_settings_of_vard_drive_are_read_by_that_command_alone(self):
        # `vard drive` reads and checks `[drive]` (vard.settings, vard.project).
        Path("vard.toml").write_text('[drive]\nload = 1\nanother = "word"\n')
        self.assertEqual(self.vard("check", "app.vard")[0], 0)

    def test_a_command_of_vard_reads_nothing_of_the_other_packages(self):
        for argv in (("check", "app.vard"), ("decide", "app.vard", "none.json")):
            with (
                self.subTest(argv),
                mock.patch.object(command, "registered", side_effect=RuntimeError),
            ):
                self.vard(*argv)


class NoCommand(Case):
    def problem(self, name: str) -> str:
        code, out, err = self.vard(name)
        self.assertEqual((code, out), (2, ""))
        return err

    def test_a_package_that_fails_is_named(self):
        self.install("count", FAILS)
        self.assertEqual(
            self.problem("count"),
            "vard: the command count of package vard-more cannot be loaded: "
            "RuntimeError: Vard ran the code of a package\n",
        )

    def test_another_object_is_no_command(self):
        self.install("count", "command = print\n")
        self.assertEqual(
            self.problem("count"),
            "vard: the command count of package vard-more is no vard.command.Command\n",
        )

    def test_two_packages_with_one_command_stop_that_command_only(self):
        self.install("count", COUNTS)
        self.install("count", COUNTS, package="vard-other")
        self.assertEqual(
            self.problem("count"),
            "vard: more than one entry point registers the command count, of "
            "vard-more and vard-other; keep one of them installed\n",
        )
        self.assertEqual(self.vard("check", "app.vard")[0], 0)
        _, out, _ = self.vard("--help")
        self.assertIn("vard-more and vard-other", " ".join(out.split()))


if __name__ == "__main__":
    unittest.main()
