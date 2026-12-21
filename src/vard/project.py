"""A project: its `vard.toml`, the sources it names, and what lies outside it.

The nearest `vard.toml` above a model's entry file marks the project. Its `[sources]`
table names folders, usually other repositories, that an import reaches by the first
part of its path, so that the location of a checkout stands in one place. Its
`[project]` table names the notation that the project's files are written in, the root
file, and the files of the project's specification.
Its `[drive]` table names what `vard drive` runs the project's implementation with.
`vard drive` reads and checks the table (vard.settings), and no other command does.
Its `[plugins]` table names the plugins that the project turns on, each with its
settings. A plugin that gives a source adds it to the project's sources, under the
plugin's name (vard.installed).
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
from dataclasses import dataclass, field
from functools import cached_property

from vard import installed, notation, toml_reader
from vard import model as m
from vard.parse import CompileError

PROJECT_FILE = "vard.toml"

# The folders that `--source NAME=PATH` gives. They replace those of `vard.toml`.
_overrides: dict[str, str] = {}


def use_sources(sources: dict[str, str]) -> None:
    """Set the sources of the command line for the models that this run loads."""
    _overrides.clear()
    _overrides.update(sources)


@dataclass
class Project:
    """folder is the folder of `vard.toml`, if any. sources maps a name to its folder.
    root_files and patterns are those of `[project]`; patterns are relative to folder.
    drive is what the file gives under `drive`, unread, or None. plugins maps the name of
    each plugin of `[plugins]` to its settings."""

    entry: str
    folder: str | None = None
    sources: dict[str, str] = field(default_factory=dict)
    origins: dict[str, str] = field(default_factory=dict)  # how each source was set
    root_files: tuple[str, ...] = ()
    patterns: list[str] = field(default_factory=list)
    drive: object = None
    plugins: dict[str, dict] = field(default_factory=dict)

    @cached_property
    def boundary(self) -> str | None:
        """The folder of `vard.toml`, or of the entry file's repository without one.
        Without either, no file counts as outside. Asked only when a file needs it,
        because asking git takes a process."""
        return self.folder if self.folder is not None else _repository(self.entry)

    def resolve(self, importer: str, imp: m.Import) -> str:
        """The file that an import's path names. A path that starts with `.` or `..` is
        relative to the importing file, and so is one whose first part names no source.
        A file that both readings find is an error, so that adding a source or a folder
        never changes what an import means without a signal."""
        beside = os.path.normpath(os.path.join(os.path.dirname(importer), imp.path))
        head, slash, rest = imp.path.partition("/")
        if not slash or head not in self.sources:
            return beside
        target = os.path.normpath(os.path.join(self.sources[head], rest))
        if (
            os.path.isfile(beside)
            and os.path.isfile(target)
            and not os.path.samefile(beside, target)
        ):
            raise CompileError(
                importer,
                imp.line,
                f"{imp.path} names source {head} and a file beside {importer}; rename "
                f"the folder, or write ./{imp.path} for the file beside it",
            )
        return target

    def missing(self, importer: str, written: str, target: str) -> str:
        """The problem of an import whose file is not there, with what would fix it."""
        head, slash, _ = written.partition("/")
        if slash and head in self.sources:
            folder, origin = self.sources[head], self.origins[head]
            if not os.path.isdir(folder):
                return (
                    f"no folder {folder} for source {head}, which {origin} sets; "
                    f"check it out there, or give --source {head}=PATH"
                )
            return f"no file {written} in source {head}, at {folder}"
        hint = self._plugin(importer, written) if slash else None
        if hint is not None:
            return f"no file {written}; {hint}"
        if self.outside(target):
            return (
                f"no file {written}, which is outside this project; check out its "
                f"repository there, or name its folder under [sources] in {PROJECT_FILE}"
            )
        return f"no file {written}"

    def _plugin(self, importer: str, written: str) -> str | None:
        """What to do when the first part of a missing import's path is the name of a
        plugin, if it is: of one that the project names and that gives this Vard no
        source, or of one that the project does not name and whose source holds the
        file."""
        head, _, rest = written.partition("/")
        if not valid_name(head):
            return None
        if head in self.plugins:
            # A named plugin that gives a source for this Vard is among the sources.
            other = installed.other(installed.SOURCES, installed.SOURCE_INTERFACE, head)
            if other is not None:
                return (
                    f"plugin {head} of package {installed.package(other)} gives its "
                    f"source for source interface {installed.interface(other)}, and "
                    f"this vard has source interface {installed.SOURCE_INTERFACE}: "
                    "install the package's version for interface "
                    f"{installed.SOURCE_INTERFACE}"
                )
            if installed.provided(head):
                return (
                    f"plugin {head} gives no source, so the path names a file "
                    f"beside {importer}"
                )
            return (
                f"[plugins] names plugin {head}, and no installed package provides "
                "it: install the plugin's package where vard is installed"
            )
        try:
            folder = installed.source(head, PROJECT_FILE)
        except CompileError:
            return None
        if folder is None or not os.path.isfile(os.path.join(folder, rest)):
            return None
        return (
            f"the installed plugin {head} has this file: add {plugin_header(head)} "
            f"to the project's {PROJECT_FILE} to turn the plugin on"
        )

    def outside(self, file: str) -> bool:
        boundary = self.boundary
        return boundary is not None and not _within(file, boundary)

    def external(self, file: str) -> bool:
        """Whether a file belongs to another project: it is in a source or outside."""
        return self.outside(file) or any(
            _within(file, folder) for folder in self.sources.values()
        )

    def listed(self) -> tuple[list[str], list[str]]:
        """The `.vard` files that the patterns of `[project]` find, and each pattern that
        finds none, so that a mistyped pattern does not pass as an empty folder."""
        found: set[str] = set()
        empty: list[str] = []
        for pattern in self.patterns:
            matches = {
                os.path.normpath(os.path.join(self.folder or "", match))
                for match in glob.glob(pattern, root_dir=self.folder, recursive=True)
                if match.endswith(".vard")
                and os.path.isfile(os.path.join(self.folder or "", match))
            }
            if not matches:
                empty.append(pattern)
            found |= matches
        return sorted(found), empty


def find_project(entry: str) -> Project:
    """The project of an entry file: its nearest `vard.toml`, and the command line's
    sources. Without a `vard.toml`, the entry file's repository bounds the project."""
    found = _nearest(os.path.dirname(os.path.abspath(entry)))
    folder = os.path.dirname(found)
    sources: dict[str, str] = {}
    origins: dict[str, str] = {}
    root_files: tuple[str, ...] = ()
    patterns: list[str] = []
    drive: object = None
    plugins: dict[str, dict] = {}
    if found:
        shown = as_entry(entry, found)
        data = _read(shown)
        drive = data.get("drive")
        plugins = data.get("plugins", {})
        for name, path in data.get("sources", {}).items():
            sources[name] = as_entry(entry, os.path.join(folder, path))
            origins[name] = shown
        for name in plugins:
            given = installed.source(name, shown)
            if given is None:
                continue
            # A source's name is the first part of an import's path, and a path
            # that starts with `.` or `..` is relative whatever a plugin is named.
            if not valid_name(name):
                raise CompileError(
                    shown,
                    1,
                    f"plugin {name} gives a source, and a source's name is one word, "
                    f"unlike {name!r}",
                )
            if name in sources:
                raise CompileError(
                    shown,
                    1,
                    f"[sources] names source {name}, and plugin {name} gives a "
                    f"source of that name; remove one of the two from {PROJECT_FILE}",
                )
            sources[name] = as_entry(entry, given)
            origins[name] = f"plugin {name} of {shown}"
        if "project" in data:
            root_files = tuple(
                as_entry(entry, os.path.join(folder, root))
                for root in data["project"]["roots"]
            )
            patterns = data["project"]["files"]
    for name, path in _overrides.items():
        sources[name] = as_entry(entry, os.path.abspath(path))
        origins[name] = "--source"
    return Project(
        entry,
        as_entry(entry, folder) if found else None,
        sources,
        origins,
        root_files,
        patterns,
        drive,
        plugins,
    )


def nearest_project() -> Project | None:
    """The project of the current folder, if a `vard.toml` is there or above. Its entry
    is that `vard.toml`."""
    found = _nearest(os.getcwd())
    return find_project(os.path.relpath(found)) if found else None


def listing_project() -> Project:
    """The project of the current folder, which must name its root files and its files."""
    found = nearest_project()
    if found is None:
        raise CompileError(
            PROJECT_FILE, 1, "no vard.toml here or above; give a file to check"
        )
    if not found.root_files:
        raise CompileError(
            found.entry,
            1,
            "no [project] with roots and files; add it, or give a file to check",
        )
    return found


def _nearest(folder: str) -> str:
    """The nearest `vard.toml` at or above an absolute folder, or an empty string."""
    while True:
        found = os.path.join(folder, PROJECT_FILE)
        if os.path.isfile(found):
            return found
        parent = os.path.dirname(folder)
        if parent == folder:
            return ""
        folder = parent


def _read(path: str) -> dict[str, dict]:
    """The tables of a `vard.toml`, checked. A file that cannot be read is a problem at
    its line 1, as a source file that cannot be read is."""
    try:
        with open(path, "rb") as f:
            data = toml_reader.load(f)
    except OSError as e:
        raise CompileError(path, 1, f"cannot read the file: {e.strerror}") from None
    except ValueError as e:
        raise CompileError(path, 1, f"{PROJECT_FILE} does not parse: {e}") from e
    for key in data:
        if key not in ("sources", "project", "drive", "plugins"):
            raise CompileError(path, 1, f"{PROJECT_FILE} has no section {key}")
    sources = data.get("sources", {})
    if not isinstance(sources, dict):
        raise CompileError(path, 1, f"[sources] of {PROJECT_FILE} is a table")
    for name, folder in sources.items():
        if not valid_name(name):
            raise CompileError(path, 1, f"a source's name is one word, unlike {name!r}")
        if not isinstance(folder, str):
            raise CompileError(path, 1, f"source {name} is the path of a folder")
    if "project" in data:
        _read_project(path, data["project"])
    plugins = data.get("plugins", {})
    if not isinstance(plugins, dict):
        raise CompileError(path, 1, f"[plugins] of {PROJECT_FILE} is a table")
    for name, settings in plugins.items():
        if not isinstance(settings, dict):
            raise CompileError(
                path,
                1,
                f"{plugin_header(name)} is a table: the settings of plugin {name}",
            )
    return data


def plugin_header(name: str) -> str:
    """The header of a plugin's table in `vard.toml`. A name that is no bare key of TOML
    stands in quotes, so that a dot in it starts no table of its own."""
    if re.fullmatch(r"[A-Za-z0-9_-]+", name):
        return f"[plugins.{name}]"
    # A quote, a backslash, and a control character are written by their numbers.
    quoted = "".join(
        f"\\u{ord(c):04x}" if c in '"\\' or ord(c) < 0x20 or ord(c) == 0x7F else c
        for c in name
    )
    return f'[plugins."{quoted}"]'


def _read_project(path: str, table: object) -> None:
    if not isinstance(table, dict):
        raise CompileError(path, 1, f"[project] of {PROJECT_FILE} is a table")
    for key in table:
        if key == "root":
            # A project of another notation, or of none, gets the problem of its
            # notation first.
            _read_notation(path, table)
            raise CompileError(
                path,
                1,
                "[project] has no key root: roots names the root files, as a list of "
                'paths; write `roots = ["FILE"]`',
            )
        if key not in ("notation", "roots", "files"):
            raise CompileError(path, 1, f"[project] has no key {key}")
    roots = table.get("roots")
    if (
        not isinstance(roots, list)
        or not roots
        or not all(isinstance(root, str) for root in roots)
    ):
        raise CompileError(
            path, 1, "roots of [project] is a list of the paths of the root files"
        )
    files = table.get("files")
    if (
        not isinstance(files, list)
        or not files
        or not all(isinstance(pattern, str) for pattern in files)
    ):
        raise CompileError(path, 1, "files of [project] is a list of path patterns")
    _read_notation(path, table)


def _read_notation(path: str, table: dict) -> None:
    """Report a `[project]` whose notation is no number, or is not the notation that
    this Vard reads."""
    written = table.get("notation")
    if written is not None and (
        not isinstance(written, int) or isinstance(written, bool) or written < 1
    ):
        raise CompileError(
            path,
            1,
            "notation of [project] is a whole number from 1: the notation that the "
            "project's files are written in",
        )
    found = notation.problem(written)
    if found is not None:
        raise CompileError(path, 1, found)


def valid_name(name: str) -> bool:
    """A source's name is the first part of an import's path."""
    return bool(name) and "/" not in name and name not in (".", "..")


def as_entry(entry: str, path: str) -> str:
    """A path in the form of the entry's, so that one file has one key in a model."""
    if os.path.isabs(entry):
        return os.path.normpath(path)
    return os.path.relpath(os.path.abspath(path))


def project_file(path: str, folder: str) -> str:
    """A file as a plan or a graph names it: from the folder of `vard.toml`, with `/`
    between its parts.

    Both paths are resolved, so the same files give the same text from whichever
    folder the command runs in, and a link is the file that it names."""
    relative = os.path.relpath(os.path.realpath(path), os.path.realpath(folder))
    return relative.replace(os.sep, "/")


def _within(file: str, folder: str) -> bool:
    relative = os.path.relpath(os.path.abspath(file), os.path.abspath(folder))
    return relative != ".." and not relative.startswith(".." + os.sep)


def _git(folder: str, *args: str) -> str | None:
    """A git command's output in a folder; None where git cannot answer."""
    try:
        done = subprocess.run(
            ["git", "-C", folder or ".", *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _repository(entry: str) -> str | None:
    if not entry:
        return None
    top = _git(os.path.dirname(entry), "rev-parse", "--show-toplevel")
    return as_entry(entry, top) if top else None


def revision(file: str) -> str:
    """The revision of a file's repository, marked when the file differs from it."""
    folder = os.path.dirname(file)
    head = _git(folder, "rev-parse", "--short=12", "HEAD")
    if head is None:
        return "no git revision"
    # An ignored file is not in the revision either, and plain status leaves it out.
    changed = _git(
        folder, "status", "--porcelain", "--ignored", "--", os.path.basename(file)
    )
    return f"revision {head}{' modified' if changed else ''}"
