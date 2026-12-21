"""`vard.toml`, named sources, and files outside a project (docs/language-reference.md §10)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from vard import project, project_check
from vard.cli import main
from vard.notation import NOTATION

HQ = 'describe HQ\n    > HQ prose.\n\n    rule "PROC-05":\n        > Fifth text.\n'
TOML = '[sources]\nhq = "../hq"\n'
USES = 'from "hq/hq.vard" import HQ\n\ndescribe App\n'


class ProjectCase(unittest.TestCase):
    def run_in(
        self, files: dict[str, str], cwd: str, *argv: str
    ) -> tuple[int, str, str]:
        """Write files under a new folder, and run the command from cwd inside it."""
        out, err = io.StringIO(), io.StringIO()
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, files)
            os.chdir(Path(tmp, cwd))
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        code = main(list(argv))
                    except SystemExit as e:
                        code = int(e.code or 0)
            finally:
                os.chdir(before)
        return code, out.getvalue(), err.getvalue()

    def asks(
        self,
        files: dict[str, str],
        entry: str,
        event: str | None = None,
        transition: bool = False,
    ) -> tuple[int, str]:
        """Ask an event of a model about an attempt without an actor or, without an event, the model about an empty state: the exit code and what `vard decide` or `vard verify` prints. An event or a state that cannot be run exits 2 with the line that stops it."""
        if event is None:
            snapshot: dict = {"state": {}}
            command = ["decide", entry, "s.json", "--state"]
        else:
            snapshot = {"attempt": {"event": event}}
            command = ["verify" if transition else "decide", entry, "s.json"]
        files = {**files, "s.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", *command)
        return code, out + err

    def write(self, tmp: str, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = Path(tmp, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)


class Sources(ProjectCase):
    def layout(self) -> dict[str, str]:
        return {"app/vard.toml": TOML, "app/app.vard": USES, "hq/hq.vard": HQ}

    def checks_clean(self, files: dict[str, str], cwd: str = "app") -> None:
        code, out, err = self.run_in(files, cwd, "check", "app.vard")
        self.assertEqual((code, err), (0, ""), out)

    def test_the_first_part_of_a_path_names_a_source(self):
        self.checks_clean(self.layout())
        code, out, _ = self.run_in(self.layout(), "app", "requirements", "app.vard")
        self.assertEqual(code, 0)
        self.assertIn("HQ prose.", out)

    def test_a_relative_path_works_beside_a_source(self):
        files = self.layout()
        files["app/app.vard"] = 'from "../hq/hq.vard" import HQ\n\ndescribe App\n'
        self.checks_clean(files)
        files["app/vard.toml"] = ""
        self.checks_clean(files)
        del files["app/vard.toml"]
        self.checks_clean(files)

    def test_a_path_that_names_no_source_stays_relative(self):
        files = {
            "app/vard.toml": TOML,
            "app/app.vard": 'from "sub/words.vard" import Words\n\ndescribe App\n',
            "app/sub/words.vard": "describe Words\n",
        }
        self.checks_clean(files)

    def test_one_file_reached_by_both_forms_is_one_file(self):
        files = self.layout()
        files["app/app.vard"] = (
            'from "hq/hq.vard" import HQ\nfrom "../hq/hq.vard" import rule "PROC-05"\n\n'
            "describe App\n"
        )
        self.checks_clean(files)
        code, out, _ = self.run_in(files, "app", "requirements", "app.vard")
        self.assertEqual((code, out.count("Fifth text.")), (0, 1))

    def test_a_file_that_both_readings_find_is_an_error(self):
        files = self.layout()
        files["app/hq/hq.vard"] = "describe Local\n"
        code, out, _ = self.run_in(files, "app", "check", "app.vard")
        self.assertEqual(code, 1)
        self.assertIn("hq/hq.vard names source hq and a file beside app.vard", out)
        files["app/app.vard"] = 'from "./hq/hq.vard" import Local\n\ndescribe App\n'
        self.checks_clean(files)

    def test_a_source_does_not_fall_back_to_a_local_file(self):
        files = {
            "app/vard.toml": TOML,
            "app/app.vard": 'from "hq/only.vard" import Local\n\ndescribe App\n',
            "app/hq/only.vard": "describe Local\n",
            "hq/hq.vard": HQ,
        }
        code, out, _ = self.run_in(files, "app", "check", "app.vard")
        self.assertEqual(code, 1)
        self.assertIn("no file hq/only.vard in source hq", out)

    def test_what_cannot_be_found_says_what_would_fix_it(self):
        no_folder = {"app/vard.toml": TOML, "app/app.vard": USES}
        code, out, _ = self.run_in(no_folder, "app", "check", "app.vard")
        self.assertEqual(code, 1)
        self.assertIn("no folder ../hq for source hq, which vard.toml sets", out)
        self.assertIn("--source hq=PATH", out)
        no_neighbor = {
            "app/vard.toml": "",
            "app/app.vard": 'from "../hq/hq.vard" import HQ\n\ndescribe App\n',
        }
        code, out, _ = self.run_in(no_neighbor, "app", "check", "app.vard")
        self.assertEqual(code, 1)
        self.assertIn("no file ../hq/hq.vard, which is outside this project", out)
        code, out, err = self.run_in(no_folder, "app", "requirements", "app.vard")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no folder ../hq", err)

    def test_the_command_line_replaces_a_folder(self):
        files = {"app/vard.toml": TOML, "app/app.vard": USES, "other/hq/hq.vard": HQ}
        code, out, err = self.run_in(
            files, "app", "check", "app.vard", "--source", "hq=../other/hq"
        )
        self.assertEqual((code, err), (0, ""), out)
        del files["app/vard.toml"]
        code, out, err = self.run_in(
            files, "app", "check", "app.vard", "--source", "hq=../other/hq"
        )
        self.assertEqual((code, err), (0, ""), out)

    def test_a_source_of_the_command_line_ends_with_the_run(self):
        files = {"app/app.vard": USES, "other/hq/hq.vard": HQ}
        self.run_in(files, "app", "check", "app.vard", "--source", "hq=../other/hq")
        code, _, _ = self.run_in(files, "app", "check", "app.vard")
        self.assertEqual(code, 1)

    def test_a_malformed_source_argument_exits_2(self):
        for text in ("hq", "=x", "hq=", "a/b=x", "..=x"):
            with self.subTest(text):
                code, _, err = self.run_in(
                    self.layout(), "app", "check", "app.vard", "--source", text
                )
                self.assertEqual(code, 2)
                self.assertIn("expected NAME=PATH", err)

    def test_a_header_names_its_plugin_as_toml_reads_it(self):
        names = (
            "tables",
            "acme.tables",
            'a"b',
            "a\\b",
            "a\tb",
            "a\x7fb",
            "acme.\U00010400",
        )
        for name in names:
            with self.subTest(name):
                read = tomllib.loads(project.plugin_header(name) + "\n")
                self.assertEqual(read, {"plugins": {name: {}}})

    def test_a_project_file_or_a_source_file_that_cannot_be_read_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, {"app.vard": "describe App\n", "vard.toml": ""})
            toml, app = Path(tmp, "vard.toml"), Path(tmp, "app.vard")
            for prepare, fragment in (
                (
                    lambda: app.write_bytes(b"describe App\n    > caf\xe9\n"),
                    "app.vard:2: the file does not read as text",
                ),
                (
                    lambda: toml.chmod(0),
                    "vard.toml:1: cannot read the file: Permission denied",
                ),
            ):
                prepare()
                out = io.StringIO()
                with self.subTest(fragment), contextlib.redirect_stdout(out):
                    code = main(["check", str(app)])
                    self.assertEqual(code, 1)
                    self.assertIn(fragment, out.getvalue())

    def test_a_malformed_project_file_is_an_error(self):
        for text, fragment in (
            ("[sources\n", "vard.toml does not parse"),
            ('[other]\nx = "y"\n', "vard.toml has no section other"),
            ('sources = "x"\n', "[sources] of vard.toml is a table"),
            ('[sources]\n"a/b" = "x"\n', "a source's name is one word"),
            ("[sources]\nhq = 1\n", "source hq is the path of a folder"),
            ("plugins = 3\n", "[plugins] of vard.toml is a table"),
            (
                '[plugins]\nkit = "on"\n',
                "[plugins.kit] is a table: the settings of plugin kit",
            ),
        ):
            with self.subTest(fragment):
                files = self.layout()
                files["app/vard.toml"] = text
                code, out, _ = self.run_in(files, "app", "check", "app.vard")
                self.assertEqual(code, 1)
                self.assertIn(fragment, out)

    def test_the_nearest_project_file_above_the_entry_counts(self):
        files = self.layout()
        files["vard.toml"] = '[sources]\nhq = "elsewhere"\n'
        files["app/sub/deep.vard"] = 'from "hq/hq.vard" import HQ\n\ndescribe Deep\n'
        code, out, err = self.run_in(files, "app/sub", "check", "deep.vard")
        self.assertEqual((code, err), (0, ""), out)

    def test_the_entrys_project_decides_inside_a_source(self):
        files = self.layout()
        files["hq/vard.toml"] = '[sources]\nshared = "nowhere"\n'
        files["hq/hq.vard"] = 'from "shared/s.vard" import Shared\n\n' + HQ
        files["shared/s.vard"] = "describe Shared\n"
        files["app/vard.toml"] = TOML + 'shared = "../shared"\n'
        self.checks_clean(files)

    def test_a_parent_may_come_from_a_source(self):
        files = self.layout()
        files["app/app.vard"] = 'describe App as HQ from "hq/hq.vard"\n'
        self.checks_clean(files)

    def test_an_absolute_entry_path_keeps_one_key_for_a_file(self):
        out, before = io.StringIO(), os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            files = self.layout()
            files["app/app.vard"] = (
                'from "hq/hq.vard" import HQ\nfrom "../hq/hq.vard" import rule "PROC-05"\n\n'
                "describe App\n"
            )
            self.write(tmp, files)
            with contextlib.redirect_stdout(out):
                code = main(["check", str(Path(tmp, "app/app.vard"))])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(os.getcwd(), before)


@unittest.skipUnless(shutil.which("git"), "git is not on PATH")
class Revisions(unittest.TestCase):
    write = Sources.write
    layout = Sources.layout

    def repository(self, folder: Path) -> str:
        def git(*args: str) -> str:
            done = subprocess.run(
                [
                    "git",
                    "-C",
                    str(folder),
                    "-c",
                    "user.name=t",
                    "-c",
                    "user.email=t@t",
                    *args,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return done.stdout.strip()

        git("init", "-q")
        git("add", ".")
        git("commit", "-q", "-m", "first")
        return git("rev-parse", "--short=12", "HEAD")

    def headings(self, tmp: str, *argv: str) -> str:
        out = io.StringIO()
        before = os.getcwd()
        os.chdir(Path(tmp, "app"))
        try:
            with contextlib.redirect_stdout(out):
                code = main(["requirements", "app.vard", *argv])
        finally:
            os.chdir(before)
        self.assertEqual(code, 0)
        return "\n".join(x for x in out.getvalue().splitlines() if x.startswith("== "))

    def test_a_source_prints_as_external_with_its_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, self.layout())
            head = self.repository(Path(tmp, "hq"))
            self.assertEqual(
                self.headings(tmp),
                "== app.vard (chain)\n"
                "== ../hq/hq.vard:1 HQ (imported by app.vard; external, "
                f"revision {head})",
            )
            Path(tmp, "hq/hq.vard").write_text(HQ + "\n# Edited.\n")
            self.assertIn(f"revision {head} modified)", self.headings(tmp))

    def test_a_file_that_git_does_not_hold_is_marked_as_differing(self):
        for name, setup in (
            ("ignored", ("policy.vard\n", ".gitignore")),
            ("untracked", ("", "other.txt")),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                files = self.layout()
                files["app/app.vard"] = (
                    'from "hq/policy.vard" import Policy\n\ndescribe App\n'
                )
                files[f"hq/{setup[1]}"] = setup[0]
                self.write(tmp, files)
                head = self.repository(Path(tmp, "hq"))
                Path(tmp, "hq/policy.vard").write_text("describe Policy\n")
                self.assertIn(f"revision {head} modified)", self.headings(tmp))

    def test_a_relative_path_outside_the_project_prints_as_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = self.layout()
            files["app/app.vard"] = 'from "../hq/hq.vard" import HQ\n\ndescribe App\n'
            self.write(tmp, files)
            head = self.repository(Path(tmp, "hq"))
            self.assertIn(f"external, revision {head})", self.headings(tmp))

    def test_a_relative_path_outside_the_repository_prints_as_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = {
                "app/app.vard": 'from "../hq/hq.vard" import HQ\n\ndescribe App\n',
                "hq/hq.vard": HQ,
            }
            self.write(tmp, files)
            self.repository(Path(tmp, "app"))
            head = self.repository(Path(tmp, "hq"))
            self.assertIn(f"external, revision {head})", self.headings(tmp))

    def test_a_folder_without_a_repository_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, self.layout())
            self.assertIn("external, no git revision)", self.headings(tmp))

    def test_a_parent_from_a_source_prints_as_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = self.layout()
            files["app/app.vard"] = 'describe App as HQ from "hq/hq.vard"\n'
            self.write(tmp, files)
            self.assertIn(
                "== ../hq/hq.vard (chain; external, no git revision)",
                self.headings(tmp),
            )

    def test_a_file_of_the_project_prints_no_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = {
                "app/vard.toml": "",
                "app/app.vard": 'from "words.vard" import Words\n\ndescribe App\n',
                "app/words.vard": "describe Words\n",
            }
            self.write(tmp, files)
            self.assertNotIn("external", self.headings(tmp))


UNLOWERED = """describe Shop

codes:
    denied  blocked

entity Item:
    id: int identity
    n: int

state items: set[Item]

contract shop
    actors: staff
    default deny: denied
    events: keep, gate, close

event keep() by staff:
    ensures:
        after.items == before.items

event gate(x: int) by staff:
    requires:
        exists [x]  else denied
    ensures:
        after.items == before.items

event close(x: int) by staff:
    ensures:
        after.items == before.items
        exists [x]
"""


class UnloweredEvents(ProjectCase):
    """`vard check` over a project lists the events that do not lower, at the line that
    stops each, and keeps its exit code."""

    def check(self, model: str) -> tuple[int, str]:
        files = {
            "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["shop.vard"]\nfiles = ["shop.vard"]\n',
            "shop.vard": model,
        }
        code, out, err = self.run_in(files, ".", "check")
        self.assertEqual(err, "")
        return code, out

    def test_each_event_that_does_not_lower_is_listed_once(self):
        code, out = self.check(UNLOWERED)
        self.assertEqual(code, 0, out)
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        self.assertEqual(
            listed,
            [
                "   shop.vard:23: gate, admission: a list as a value does not lower yet",
                "   shop.vard:30: close, transition: a list as a value does not lower yet",
            ],
        )

    def test_a_state_that_does_not_lower_stops_every_event(self):
        model = (
            "describe Shop\n\ncodes:\n    denied  blocked\n\nentity Item:\n"
            "    id: int identity\n\nstate items: Item\n\ncontract shop\n"
            "    actors: staff\n    default deny: denied\n    events: keep, drop\n\n"
            "event keep() by staff:\n    requires:\n        true else denied\n\n"
            "event drop() by staff:\n    requires:\n        true else denied\n"
        )
        code, out = self.check(model)
        self.assertEqual(code, 0, out)
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        message = "state items: only a set[T] state lowers yet"
        self.assertEqual(
            listed,
            [
                f"   shop.vard:9: keep, admission: {message}",
                f"   shop.vard:9: drop, admission: {message}",
            ],
        )

    def test_a_project_whose_events_lower_lists_none(self):
        code, out = self.check(
            UNLOWERED.split("\nevent gate")[0].replace(
                "events: keep, gate, close", "events: keep"
            )
        )
        self.assertEqual(code, 0, out)
        self.assertNotIn("cannot run yet", out)

    def test_a_project_with_a_problem_lists_none(self):
        code, out = self.check(UNLOWERED.replace("n: int\n", "n: Unknown\n"))
        self.assertEqual(code, 1, out)
        self.assertNotIn("cannot run yet", out)


if __name__ == "__main__":
    unittest.main()


ROOT = "describe Root\n    > Root prose.\n"
LISTING = f'[project]\nnotation = {NOTATION}\nroots = ["spec/root.vard"]\nfiles = ["spec/**/*.vard"]\n'
TWO_ROOTS = (
    f"[project]\nnotation = {NOTATION}\n"
    'roots = ["spec/root.vard", "spec/other.vard"]\nfiles = ["spec/**/*.vard"]\n'
)


CONTRACT = """
contract shop
    actors: staff
    default deny: denied
    events: go

codes:
    denied  blocked
"""
EVENT = """describe Actions

event go(id: int) by staff:
    > Go.
"""


def child(name: str, parent: str = "Root", path: str = "root.vard") -> str:
    return f'describe {name} as {parent} from "{path}"\n'


class ProjectFiles(ProjectCase):
    def check(self, files: dict[str, str], cwd: str = ".") -> tuple[int, str]:
        code, out, err = self.run_in(files, cwd, "check")
        self.assertEqual(err, "")
        return code, out

    def test_every_listed_file_reaches_the_root(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/orders.vard": child("Orders"),
                "spec/deep/refunds.vard": child("Refunds", "Orders", "../orders.vard"),
            }
        )
        self.assertEqual(code, 0, out)
        self.assertIn("spec/deep/refunds.vard", out)
        self.assertIn("problems: 0", out)

    def test_a_file_without_a_parent_is_reported(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/lost.vard": "describe Lost\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn(
            "spec/lost.vard:1: does not reach the root spec/root.vard through as: "
            "it has no parent",
            out,
        )

    def test_a_project_takes_more_than_one_root(self):
        code, out = self.check(
            {
                "vard.toml": TWO_ROOTS,
                "spec/root.vard": ROOT,
                "spec/orders.vard": child("Orders"),
                "spec/other.vard": "describe Other\n",
                "spec/deep/refunds.vard": child("Refunds", "Other", "../other.vard"),
            }
        )
        self.assertEqual(code, 0, out)
        self.assertIn(
            "files: spec/deep/refunds.vard, spec/orders.vard, spec/other.vard, "
            "spec/root.vard",
            out,
        )
        self.assertIn("problems: 0", out)

    def test_a_file_that_reaches_none_of_the_roots_is_reported(self):
        code, out = self.check(
            {
                "vard.toml": TWO_ROOTS,
                "spec/root.vard": ROOT,
                "spec/other.vard": "describe Other\n",
                "spec/lost.vard": "describe Lost\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn(
            "spec/lost.vard:1: reaches none of the roots spec/root.vard, "
            "spec/other.vard through as: it has no parent; write as, or leave the file "
            "out of files in [project]",
            out,
        )
        self.assertIn("problems: 1", out)

    def test_no_root_of_several_has_a_parent(self):
        code, out = self.check(
            {
                "vard.toml": TWO_ROOTS,
                "spec/root.vard": ROOT,
                "spec/other.vard": child("Other"),
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("spec/other.vard:1: the root has the parent Root", out)

    def test_each_missing_root_is_reported(self):
        code, out = self.check({"vard.toml": TWO_ROOTS, "spec/orders.vard": ROOT})
        self.assertEqual(code, 1)
        self.assertIn("spec/root.vard:1: no root file", out)
        self.assertIn("spec/other.vard:1: no root file", out)

    def test_a_chain_that_ends_elsewhere_is_reported(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/other.vard": "describe Other\n",
                "spec/lost.vard": child("Lost", "Other", "other.vard"),
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("its chain ends at spec/other.vard", out)
        self.assertIn("problems: 2", out)

    def test_a_parent_in_a_source_does_not_reach_the_root(self):
        code, out = self.check(
            {
                "app/vard.toml": TOML + LISTING,
                "app/spec/root.vard": ROOT,
                "app/spec/lost.vard": child("Lost", "HQ", "hq/hq.vard"),
                "hq/hq.vard": HQ,
            },
            "app",
        )
        self.assertEqual(code, 1)
        self.assertIn("its chain ends at ../hq/hq.vard", out)

    def test_two_listed_files_import_each_others_declared_elements(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/kit.vard": child("Kit") + "\nelement screen:\n    title: text\n"
            "    next: screen?  reference\n",
            "spec/a.vard": 'from "kit.vard" import screen\nfrom "b.vard" import Second\n\n'
            + child("A")
            + '\nscreen First:\n    title: "First"\n    next: Second\n',
            "spec/b.vard": 'from "kit.vard" import screen\nfrom "a.vard" import First\n\n'
            + child("B")
            + '\nscreen Second:\n    title: "Second"\n    next: First\n',
        }
        code, out = self.check(files)
        self.assertEqual(code, 0, out)
        self.assertIn("problems: 0", out)
        # A command that follows imports ends on such a pair of files too.
        for argv in (("requirements", "spec/a.vard"), ("graph",), ("cases",)):
            with self.subTest(argv=argv):
                code, out, err = self.run_in(files, ".", *argv)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Second", out)

    def test_a_file_the_root_imports_belongs_to_the_root(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'from "policies.vard" import Policies\n\n' + ROOT,
                "spec/policies.vard": "describe Policies\n    > Prose.\n",
            }
        )
        self.assertEqual(code, 0, out)

    def test_a_file_that_the_root_brings_at_any_depth_is_in_level_one(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'from "policies.vard" import Policies\n\n' + ROOT,
                "spec/policies.vard": 'from "retention.vard" import Retention\n\n'
                "describe Policies\n",
                "spec/retention.vard": 'from "deep.vard" import Deep\n\n'
                "describe Retention\n",
                "spec/deep.vard": "describe Deep\n",
            }
        )
        self.assertEqual(code, 0, out)

    def test_a_file_that_the_root_does_not_bring_is_reported(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'from "shapes.vard" import Order\n\n'
            + ROOT
            + "\nstate orders: set[Order]\n",
            "spec/shapes.vard": 'from "other.vard" import Other\n\n'
            "describe Shapes\n\nentity Order:\n    id: int identity\n"
            "\nentity Kept:\n    id: int identity\n    other: Other\n",
            "spec/other.vard": "describe Other2\n\nstruct Other:\n    n: int\n",
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("spec/other.vard:1: does not reach the root", out)
        self.assertNotIn("spec/shapes.vard:3: does not reach", out)

    def test_a_file_that_a_type_names_is_in_level_one(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'from "shapes.vard" import Order\n\n'
                + ROOT
                + "\nstate orders: set[Order]\n",
                "spec/shapes.vard": 'from "other.vard" import Other\n\n'
                "describe Shapes\n\nentity Order:\n    id: int identity\n"
                "    other: Other\n",
                "spec/other.vard": "describe Other2\n\nstruct Other:\n    n: int\n",
            }
        )
        self.assertEqual(code, 0, out)

    def test_a_file_that_a_type_of_the_same_name_names_is_in_level_one(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'from "forms.vard" import Customer\n\n'
                + ROOT
                + "\nlet fields(c: Customer) = 1\n",
                "spec/forms.vard": 'from "data.vard" import Data\n\ndescribe Forms\n\n'
                "input Customer: Data.Customer[id]\n",
                "spec/data.vard": "describe Data\n\nentity Customer:\n"
                "    id: int identity\n",
            }
        )
        self.assertEqual(code, 0, out)

    def test_a_root_with_a_parent_is_reported(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'describe Root as Words from "words.vard"\n    > Root.\n',
            "spec/words.vard": "describe Words\n",
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("spec/root.vard:1: the root has the parent Words", out)
        self.assertNotIn("does not reach", out)

    def test_a_root_with_a_parent_that_no_pattern_finds_is_reported(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'describe Root as Words from "../words.vard"\n',
                "words.vard": "describe Words\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("spec/root.vard:1: the root has the parent Words", out)

    def test_a_root_that_cannot_be_walked_reports_why_and_no_other_file(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": 'from "a.vard" import nope\n\n' + ROOT,
                "spec/a.vard": "describe A\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("spec/root.vard:1: a.vard declares no nope", out)
        self.assertNotIn("does not reach", out)

    def test_a_file_outside_the_patterns_does_not_count(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "words/words.vard": "describe Words\n",
            }
        )
        self.assertEqual(code, 0, out)
        self.assertNotIn("words.vard", out)

    def test_each_listed_file_is_checked(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/orders.vard": child("Orders")
                + "\nentity Order:\n    id: Missing\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("spec/orders.vard:", out)
        self.assertIn("Missing", out)

    def test_a_problem_two_files_share_prints_once(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT + "\nentity Order:\n    id: Missing\n",
                "spec/orders.vard": child("Orders"),
                "spec/refunds.vard": child("Refunds"),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(out.count("Missing"), 1, out)

    def test_a_file_that_does_not_load_is_reported_with_the_others(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/broken.vard": 'from "gone.vard" import Gone\n\ndescribe Broken\n',
                "spec/lost.vard": "describe Lost\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("no file gone.vard", out)
        self.assertIn("spec/lost.vard:1: does not reach", out)

    def test_a_missing_root_and_an_empty_pattern_are_reported(self):
        code, out = self.check({"vard.toml": LISTING, "spec/a.vard": "describe A\n"})
        self.assertEqual(code, 1)
        self.assertIn("spec/root.vard:1: no root file", out)
        code, out = self.check(
            {
                "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["root.vard"]\nfiles = ["spce/*.vard"]\n',
                "root.vard": ROOT,
            }
        )
        self.assertEqual(code, 1)
        self.assertIn("spce/*.vard finds no .vard file", out)

    def test_the_root_is_checked_without_a_pattern_that_finds_it(self):
        code, out = self.check(
            {
                "vard.toml": f'[project]\nnotation = {NOTATION}\nroots = ["root.vard"]\nfiles = ["spec/*.vard"]\n',
                "root.vard": ROOT,
                "spec/a.vard": child("A", "Root", "../root.vard"),
            }
        )
        self.assertEqual(code, 0, out)
        self.assertIn("root.vard", out)

    def test_the_project_is_found_from_a_folder_below_it(self):
        code, out = self.check(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/lost.vard": "describe Lost\n",
            },
            "spec",
        )
        self.assertEqual(code, 1)
        self.assertIn("lost.vard:1: does not reach the root root.vard", out)

    def test_the_listing_project_decides_for_a_nested_vard_toml(self):
        code, out = self.check(
            {
                "app/vard.toml": TOML + LISTING,
                "app/spec/root.vard": ROOT,
                "app/spec/sub/vard.toml": '[sources]\nhq = "nowhere"\n',
                "app/spec/sub/uses.vard": 'from "hq/hq.vard" import HQ\n\n'
                + child("Uses", "Root", "../root.vard"),
                "hq/hq.vard": HQ,
            },
            "app",
        )
        self.assertEqual(code, 0, out)

    def test_a_source_on_the_command_line_counts(self):
        files = {
            "app/vard.toml": TOML + LISTING,
            "app/spec/root.vard": 'from "hq/hq.vard" import HQ\n\n' + ROOT,
            "other/hq.vard": HQ,
        }
        code, out, _ = self.run_in(files, "app", "check", "--source", "hq=../other")
        self.assertEqual(code, 0, out)

    def test_a_project_without_a_listing_says_what_to_add(self):
        code, out = self.check({"vard.toml": TOML})
        self.assertEqual(code, 1)
        self.assertIn("vard.toml:1: no [project] with roots and files", out)
        code, out = self.check({"a.vard": ROOT})
        self.assertEqual(code, 1)
        self.assertIn("no vard.toml here or above", out)

    def test_a_contract_in_the_root_covers_the_events_it_imports(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'from "actions.vard" import go\n\n' + ROOT + CONTRACT,
            "spec/actions.vard": EVENT,
        }
        code, out = self.check(files)
        self.assertEqual(code, 0, out)

    def test_a_contract_in_a_child_covers_its_parents_events(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/actions.vard": EVENT.replace("describe Actions\n", child("Actions")),
            "spec/app.vard": child("App", "Actions", "actions.vard") + CONTRACT,
        }
        code, out = self.check(files)
        self.assertEqual(code, 0, out)

    def test_an_event_that_no_listed_contract_names_is_reported(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/actions.vard": EVENT.replace("describe Actions\n", child("Actions")),
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("event go is in no contract", out)

    def test_a_contract_outside_the_patterns_does_not_count(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/actions.vard": EVENT.replace("describe Actions\n", child("Actions")),
            "other/app.vard": child("App", "Actions", "../spec/actions.vard")
            + CONTRACT,
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("event go is in no contract", out)

    def test_a_contract_elsewhere_still_lets_the_events_file_run_its_rules(self):
        words = (
            "describe Actions:\n"
            "    rule codes:\n"
            "        no_title\n"
            "    element page:\n"
            "        title: text?\n"
            "        requires:\n"
            "            exists title else no_title\n\n"
            "page home:\n    > Home.\n"
        )
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'from "actions.vard" import go\n\n' + ROOT + CONTRACT,
            "spec/actions.vard": EVENT.replace("describe Actions\n", words),
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("no_title", out)
        self.assertIn("rules run: Actions no_title", out)

    def test_an_event_reads_the_actors_of_a_contract_elsewhere(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'from "actions.vard" import go\n\n'
            + ROOT
            + CONTRACT.replace("actors: staff", "actors: staff, intern is staff"),
            "spec/actions.vard": "describe Actions\n\ncodes:\n    interns  blocked\n\n"
            "event go(id: int) by staff:\n    requires:\n"
            "        actor is not intern  else interns\n",
        }
        code, out = self.check(files)
        self.assertEqual(code, 0, out)

    def test_an_actor_that_no_contract_declares_is_still_reported(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": 'from "actions.vard" import go\n\n' + ROOT + CONTRACT,
            "spec/actions.vard": "describe Actions\n\ncodes:\n    interns  blocked\n\n"
            "event go(id: int) by staff:\n    requires:\n"
            "        actor is not intern  else interns\n",
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("undeclared actor or kind intern", out)

    def test_an_event_in_two_contracts_is_reported(self):
        actions = EVENT.replace("describe Actions\n", child("Actions"))
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/actions.vard": actions,
            "spec/one.vard": child("One", "Actions", "actions.vard") + CONTRACT,
            "spec/two.vard": child("Two", "Actions", "actions.vard")
            + CONTRACT.replace("contract shop", "contract other"),
        }
        code, out = self.check(files)
        self.assertEqual(code, 1)
        self.assertIn("go is already in contract", out)

    def test_a_file_that_loads_a_governed_event_passes(self):
        files = {
            "vard.toml": LISTING,
            "spec/root.vard": ROOT,
            "spec/actions.vard": EVENT.replace("describe Actions\n", child("Actions")),
            "spec/app.vard": child("App", "Actions", "actions.vard") + CONTRACT,
            "spec/reader.vard": child("Reader", "Actions", "actions.vard"),
        }
        code, out = self.check(files)
        self.assertEqual(code, 0, out)

    def test_a_contract_file_adds_nothing_to_the_specification(self):
        files = {
            "root.vard": 'from "actions.vard" import Actions, go\n\n'
            + ROOT
            + CONTRACT
            + "\nActions.page home:\n    > Home.\n",
            "actions.vard": EVENT.replace(
                "describe Actions\n",
                "describe Actions:\n"
                "    rule codes:\n"
                "        no_title\n"
                "    element page:\n"
                "        title: text?\n"
                "        requires:\n"
                "            exists title else no_title\n",
            ),
        }
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, files)
            os.chdir(tmp)
            try:
                _, alone, found = project_check.check_model("root.vard")
                _, beside, _ = project_check.check_model(
                    "actions.vard",
                    contracts={os.path.realpath("actions.vard"): {"root.vard"}},
                )
            finally:
                os.chdir(before)
        self.assertIn("no_title", " ".join(str(d) for d in alone), found.ran)
        self.assertEqual([str(d) for d in beside], [])

    def test_a_named_file_is_checked_alone(self):
        code, out, _ = self.run_in(
            {
                "vard.toml": LISTING,
                "spec/root.vard": ROOT,
                "spec/lost.vard": "describe Lost\n",
            },
            ".",
            "check",
            "spec/lost.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("problems: 0", out)

    def test_compare_needs_a_contract(self):
        code, _, err = self.run_in({}, ".", "check", "--compare", "x.md")
        self.assertEqual(code, 2)
        self.assertIn("--compare needs a contract", err)

    def test_a_malformed_project_is_an_error(self):
        for text, expected in (
            ('project = "x"\n', "[project] of vard.toml is a table"),
            ('[project]\nfiles = ["*.vard"]\n', "roots of [project]"),
            (
                f'[project]\nnotation = {NOTATION}\nroots = "a.vard"\nfiles = ["*.vard"]\n',
                "roots of [project] is a list of the paths of the root files",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = []\nfiles = ["*.vard"]\n',
                "roots of [project]",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = [1]\nfiles = ["*.vard"]\n',
                "roots of [project]",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroot = "a.vard"\nfiles = ["*.vard"]\n',
                (
                    "[project] has no key root: roots names the root files, as a list "
                    'of paths; write `roots = ["FILE"]`'
                ),
            ),
            (
                f'[project]\nnotation = {NOTATION + 1}\nroot = "a.vard"\nfiles = ["*.vard"]\n',
                f"notation {NOTATION + 1}, and this Vard reads notation {NOTATION}",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\n',
                "files of [project]",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\nfiles = []\n',
                "files of [project]",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\nfiles = [1]\n',
                "files of [project]",
            ),
            (
                f'[project]\nnotation = {NOTATION}\nroots = ["a.vard"]\nfiles = ["*.vard"]\nother = 1\n',
                "[project] has no key other",
            ),
        ):
            with self.subTest(text):
                code, out = self.check({"vard.toml": text})
                self.assertEqual(code, 1)
                self.assertIn(expected, out)


# One project whose root rule compares pages, for the rules that run over a project.
TERMS = """describe Terms:
    element page:
        path: text?
        title: text?
    element nav:
        items: list[page]
"""
RULES_ROOT = """from "terms.vard" import page

describe Root:
    rule codes:
        duplicate_path, label "Two pages have the same path"
    requires:
        all p: page:
            not some(q: page where q != p and q.path == p.path)
        else duplicate_path
"""
DUPLICATE = "Root duplicate_path: Two pages have the same path"


def sibling(name: str, body: str = "") -> str:
    return f'from "terms.vard" import page\n\n{child(name)}\n{body}'


def page(name: str, path: str = "/settings") -> str:
    return f'page {name}:\n    path: "{path}"\n'


class ProjectRules(ProjectCase):
    def check(self, files: dict[str, str]) -> tuple[int, list[str]]:
        """The exit code and the problems that `vard check` prints, in order."""
        whole = {
            "vard.toml": LISTING,
            "spec/terms.vard": TERMS,
            "spec/root.vard": RULES_ROOT,
            **files,
        }
        code, out, err = self.run_in(whole, ".", "check")
        self.assertEqual(err, "")
        self.out = out
        return code, [line.strip() for line in out.splitlines() if line[:3] == "   "]

    FIELD_TERMS = """describe Terms:
    element panel:
        of: value?  subject
        content: list[element]  main
    element shown:
        value: value  main
    element picked:
        field: data_ref  main
"""
    LISTING_TERMS = """describe Terms:
    rule codes:
        listed
    element panel:
        of: value?  subject
        content: list[element]  main
    element chosen:
        fields: list[data_ref]  main
        requires:
            all f in fields:
                f not in fields
            else listed
"""
    SAME_VALUE = """from "terms.vard" import shown, picked

describe Root:
    rule codes:
        same_value
        same_field
    requires:
        all p: shown:
            not some(q: shown where q != p and q.value == p.value)
        else same_value
        all p: picked:
            not some(q: picked where q != p and q.field == p.field)
        else same_field
"""
    THING = "entity Thing:\n    title: text\n"

    def fields(
        self,
        body: str,
        words: str,
        root: str = SAME_VALUE,
        terms: str = FIELD_TERMS,
        shared: bool = False,
    ) -> tuple[int, list[str]]:
        """Two siblings with one body, each declaring Thing unless shared.vard does."""
        imports = f'from "terms.vard" import {words}\n'
        files = {"spec/terms.vard": terms, "spec/root.vard": root}
        if shared:
            imports += 'from "shared.vard" import Thing\n'
            files["spec/shared.vard"] = f"{child('Shared')}\n{self.THING}"
        for name in "AB":
            own = "" if shared else self.THING
            files[f"spec/{name.lower()}.vard"] = (
                f"{imports}\n{child(name)}\n{own}\n{body}"
            )
        return self.check(files)

    def test_siblings_declaring_one_entity_name_hold_two_fields(self):
        bodies = {
            "a bare name": ("    of: t\n    shown title\n", "panel, shown"),
            "a path": ("    shown t.title\n", "panel, shown"),
            "a field reference": ("    of: t\n    picked title\n", "panel, picked"),
        }
        for name, (lines, words) in bodies.items():
            with self.subTest(name):
                body = f"panel P(t: Thing):\n{lines}"
                self.assertEqual(self.fields(body, words), (0, []))

    def test_siblings_importing_one_entity_hold_one_field(self):
        body = "panel P(t: Thing):\n    of: t\n    shown title\n"
        code, problems = self.fields(body, "panel, shown", shared=True)
        self.assertEqual(code, 1)
        self.assertEqual(
            [p.split(": ", 1)[0] for p in problems], ["spec/a.vard:9", "spec/b.vard:9"]
        )

    def test_witness_shows_the_name_a_file_writes(self):
        root = """from "terms.vard" import chosen

describe Root:
    rule codes:
        empty
    requires:
        all p: chosen:
            nonempty p.fields
        else empty
"""
        body = "panel P(t: Thing):\n    of: t\n    chosen:\n        fields: [title]\n"
        code, problems = self.fields(
            body, "panel, chosen", root=root, terms=self.LISTING_TERMS
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            problems,
            [
                "spec/a.vard:10: Terms listed (Thing.title)",
                "spec/b.vard:10: Terms listed (Thing.title)",
            ],
        )

    def test_a_root_rule_compares_the_elements_of_sibling_files(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("SettingsA")),
                "spec/b.vard": sibling("B", page("SettingsB")),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"spec/a.vard:5: {DUPLICATE}", f"spec/b.vard:5: {DUPLICATE}"]
        )
        self.assertIn("rules run: Root duplicate_path\n", self.out)

    def test_siblings_with_different_paths_pass(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("SettingsA", "/a")),
                "spec/b.vard": sibling("B", page("SettingsB", "/b")),
            }
        )
        self.assertEqual((code, problems), (0, []))

    def test_two_siblings_that_declare_one_name_declare_two_elements(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("Settings")),
                "spec/b.vard": sibling("B", page("Settings")),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"spec/a.vard:5: {DUPLICATE}", f"spec/b.vard:5: {DUPLICATE}"]
        )

    def test_two_siblings_that_place_one_element_compare_it_with_nothing(self):
        nav = (
            'from "terms.vard" import nav\nfrom "shared.vard" import Home\n\n'
            "{}\nnav N:\n    items:\n        Home\n"
        )
        code, problems = self.check(
            {
                "spec/shared.vard": sibling("Shared", page("Home")),
                "spec/a.vard": nav.format(child("A")),
                "spec/b.vard": nav.format(child("B")),
            }
        )
        self.assertEqual((code, problems), (0, []), self.out)

    def test_an_element_that_two_siblings_place_is_reported_once(self):
        term = TERMS.replace(
            "        title: text?\n",
            "        title: text?\n        requires:\n"
            "            exists title else no_title\n",
        ).replace(
            "describe Terms:\n",
            'describe Terms:\n    rule codes:\n        no_title, label "No title"\n',
        )
        nav = (
            'from "terms.vard" import nav\nfrom "shared.vard" import Home\n\n'
            "{}\nnav N:\n    items:\n        Home\n"
        )
        code, problems = self.check(
            {
                "spec/terms.vard": term,
                "spec/shared.vard": sibling("Shared", page("Home")),
                "spec/a.vard": nav.format(child("A")),
                "spec/b.vard": nav.format(child("B")),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(problems, ["spec/shared.vard:5: Terms no_title: No title"])

    def test_a_specialization_in_a_sibling_counts(self):
        special = (
            'from "terms.vard" import Terms\n\n'
            'describe {} as Root from "root.vard":\n'
            "    element page as Terms.page:\n        > Its own.\n\n"
        )
        code, problems = self.check(
            {
                "spec/a.vard": special.format("A") + page("SettingsA"),
                "spec/b.vard": special.format("B") + page("SettingsB"),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"spec/a.vard:7: {DUPLICATE}", f"spec/b.vard:7: {DUPLICATE}"]
        )

    def test_a_rule_does_not_bind_a_file_that_does_not_bring_its_description(self):
        titled = (
            'from "terms.vard" import page\n\n'
            'describe A as Root from "root.vard":\n'
            '    rule codes:\n        no_title, label "No title"\n'
            "    requires:\n        all p: page:\n            exists p.title\n"
            "        else no_title\n"
        )
        code, problems = self.check(
            {
                "spec/a.vard": titled,
                "spec/b.vard": sibling("B", page("Untitled")),
            }
        )
        self.assertEqual((code, problems), (0, []), self.out)
        self.assertIn("A no_title", self.out)

    def test_a_rule_binds_a_file_that_brings_its_description_by_a_term(self):
        titled = (
            'describe A as Root from "root.vard":\n'
            '    rule codes:\n        no_title, label "No title"\n'
            "    element marked:\n        title: text?\n"
            "    requires:\n        all p: marked:\n            exists p.title\n"
            "        else no_title\n"
        )
        code, problems = self.check(
            {
                "spec/a.vard": titled,
                "spec/b.vard": 'from "a.vard" import marked\n\n'
                + child("B")
                + "\nmarked Untitled:\n    > No title.\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(problems, ["spec/b.vard:5: A no_title: No title"])

    def test_a_line_outside_all_reads_the_whole_project(self):
        root = (
            'from "terms.vard" import page\n\n'
            'describe Root:\n    rule codes:\n        no_pages, label "No pages"\n'
            "    requires:\n        some(p: page) else no_pages\n"
        )
        code, problems = self.check(
            {
                "spec/root.vard": root,
                "spec/a.vard": sibling("A", page("Home")),
                "spec/b.vard": child("B"),
            }
        )
        self.assertEqual((code, problems), (0, []), self.out)
        code, problems = self.check({"spec/root.vard": root, "spec/b.vard": child("B")})
        self.assertEqual(code, 1)
        self.assertEqual(problems, ["spec/root.vard:3: Root no_pages: No pages"])

    def test_a_file_still_cannot_read_a_siblings_name(self):
        code, problems = self.check(
            {
                "spec/a.vard": 'from "terms.vard" import nav\n\n'
                + child("A")
                + "\nnav N:\n    items: [Other]\n",
                "spec/b.vard": sibling("B", page("Other")),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("spec/a.vard:6", problems[0])
        self.assertIn("rules run: none", self.out)

    def test_a_problem_in_any_file_stops_the_rules_of_the_project(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("SettingsA")),
                "spec/b.vard": sibling("B", page("SettingsB")),
                "spec/broken.vard": child("Broken") + "\nnope Thing:\n    > Nothing.\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("spec/broken.vard", problems[0])
        self.assertIn("rules run: none", self.out)

    def test_a_file_that_does_not_parse_stops_the_rules_of_the_project(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("SettingsA")),
                "spec/b.vard": sibling("B", page("SettingsB")),
                "spec/broken.vard": "describe\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("spec/broken.vard", problems[0])
        self.assertIn("rules run: none", self.out)

    def test_a_file_that_does_not_reach_the_root_does_not_stop_the_rules(self):
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("SettingsA")),
                "spec/b.vard": sibling("B", page("SettingsB")),
                "spec/lost.vard": "describe Lost\n",
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(problems), 3, problems)
        self.assertIn(f"spec/a.vard:5: {DUPLICATE}", problems)
        self.assertIn(f"spec/b.vard:5: {DUPLICATE}", problems)
        self.assertIn("does not reach the root", " ".join(problems))

    def test_siblings_may_give_one_code_two_label_texts(self):
        codes = '\ncodes:\n    late  blocked, label "{}"\n'
        code, problems = self.check(
            {
                "spec/a.vard": sibling("A", page("A1", "/a") + codes.format("One")),
                "spec/b.vard": sibling("B", page("B1", "/b") + codes.format("Two")),
            }
        )
        self.assertEqual((code, problems), (0, []), self.out)

    def test_two_siblings_may_have_one_description_name(self):
        same = 'from "../terms.vard" import page\n\ndescribe K as Root from "../root.vard"\n\n'
        code, problems = self.check(
            {
                "spec/x/k.vard": same + page("P"),
                "spec/y/k.vard": same + page("Q"),
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(
            problems, [f"spec/x/k.vard:5: {DUPLICATE}", f"spec/y/k.vard:5: {DUPLICATE}"]
        )

    def test_a_named_file_runs_its_rules_alone(self):
        whole = {
            "vard.toml": LISTING,
            "spec/terms.vard": TERMS,
            "spec/root.vard": RULES_ROOT,
            "spec/a.vard": sibling("A", page("SettingsA")),
            "spec/b.vard": sibling("B", page("SettingsB")),
        }
        code, out, _ = self.run_in(whole, ".", "check", "spec/a.vard")
        self.assertEqual(code, 0, out)
        self.assertIn("problems: 0", out)
