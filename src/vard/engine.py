"""Run a plugin's generator for the project of the current folder (`vard generate`).

A project turns a plugin on by naming it in `[plugins]` of its `vard.toml`. The engine
loads the named plugin only, so a package that is installed runs no code in a project
that does not name its plugin. vard.plugin holds what a plugin reads, and
docs/generators.md says what the engine promises a plugin's author.

The engine writes the generator's files, and it keeps the list of the files that each
plugin's generator wrote last, in `vard.generated.json` beside `vard.toml`. A file of that
list that a later run does not write is moved to the project's backup folder. The
engine removes no file, and it moves no file that is not in the list.
"""

from __future__ import annotations

import contextlib
import json
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from vard import installed, plugin, project
from vard.parse import CompileError

# The list of the files that each plugin's generator wrote last, beside `vard.toml`.
LISTING = "vard.generated.json"
# Where a file goes that a plugin's generator no longer writes, from the same folder.
BACKUP = os.path.join(".vard", "backup")


@dataclass(frozen=True)
class Generated:
    """What a plugin's generator gave for a project: the text of each file by the
    path that the generator gave, which is relative to folder, the folder of the
    project's `vard.toml`."""

    plugin: str
    folder: str
    files: Mapping[str, str]

    def path(self, given: str) -> str:
        """A path of the generator, from the current folder. It is joined as the
        generator gives it: the system reads its `..` and its links, and two paths
        stay two files."""
        return os.path.join(self.folder, given)


class Unwritten(Exception):
    """A file that the engine could not write or move, with the reason."""

    def __init__(self, path: str, reason: str):
        super().__init__(f"{path}: {reason}")


def generate(name: str) -> Generated:
    """What the generator of plugin `name` gives for the project of the current
    folder. The generator's `Problem` and `Unmapped` pass through, and a plugin that
    cannot run is a CompileError at the project's `vard.toml`."""
    found = project.nearest_project()
    if found is None:
        raise CompileError(
            project.PROJECT_FILE,
            1,
            f"no vard.toml here or above; a project names plugin {name} under "
            "[plugins] of its vard.toml",
        )
    file = found.entry
    if name not in found.plugins:
        raise CompileError(
            file,
            1,
            f"[plugins] does not name plugin {name}; add "
            f"{project.plugin_header(name)} to turn it on",
        )
    made = _load(name, file)
    if made.generate is None:
        raise CompileError(file, 1, f"plugin {name} has no generator")
    files = made.generate(plugin.Project(file, found.plugins[name]))
    return Generated(name, os.path.dirname(file), dict(files))


def publish(made: Generated, moved: Callable[[str, str], None]) -> None:
    """Write the files of a run. First, each file that the plugin's last run wrote
    and this run does not write goes to the backup folder, and `moved` is told its
    path and its new path. The list of the plugin's files is written last, so a run
    that stops at a file leaves the list of the run before it. A file that cannot be
    moved or written is `Unwritten`, and so is a file of the run whose path is the
    list's own, before anything is moved or written. A list that cannot be read is a
    CompileError."""
    listing = os.path.join(made.folder, LISTING)
    for given in made.files:
        # The list is written last, over a file that the run wrote under its path.
        if _same_file(made.path(given), listing):
            raise Unwritten(
                made.path(given),
                f"plugin {made.plugin} writes this file, and Vard keeps the list of "
                "the generated files in it; nothing was written",
            )
    listed = _listed(listing)
    # The files go first: on a system that does not tell `a.txt` from `A.txt`, a file
    # that this run wrote under a new spelling would be the one that is moved.
    for source, target in _stale(made, listed):
        # Two paths of the list can be one file, as two spellings are on a system
        # that does not tell `a.txt` from `A.txt`. The first move took it.
        if not os.path.lexists(source):
            continue
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(source, target)
        except OSError as e:
            raise Unwritten(
                source,
                f"cannot move it to {target}: {e.strerror or e}; move the file away "
                "yourself, and run again",
            ) from None
        moved(source, target)
    for given, text in made.files.items():
        _write(made.path(given), text)
    _record(listing, {**listed, made.plugin: sorted(made.files)})


def _same_file(path: str, listing: str) -> bool:
    """Whether a path of a generator is the file of the list: one path after the
    system has read their `..` and their links, one file under two names, or, while
    the list is not written yet, a spelling of its name that the file system of its
    folder does not tell from it, as `Vard.Generated.json` is on a system that does
    not tell `a.txt` from `A.txt`."""
    real, kept = os.path.realpath(path), os.path.realpath(listing)
    if real == kept:
        return True
    with contextlib.suppress(OSError):
        return os.path.samefile(path, listing)
    # One of the two is not there, so the system cannot be asked about them. It can
    # be asked about the folders, and about two spellings of the project's file.
    home = os.path.dirname(kept)
    entry = os.path.join(home, project.PROJECT_FILE)
    with contextlib.suppress(OSError):
        return (
            os.path.basename(real).casefold() == os.path.basename(kept).casefold()
            and os.path.samefile(os.path.dirname(real), home)
            and os.path.samefile(
                entry, os.path.join(home, project.PROJECT_FILE.swapcase())
            )
        )
    return False


def _listed(listing: str) -> dict[str, list[str]]:
    """The files that each plugin's generator wrote last, by the plugin's name. A
    project that no run wrote for has no list."""
    try:
        with open(listing, encoding="utf-8") as f:
            found = json.load(f, object_pairs_hook=_joined)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise CompileError(listing, 1, f"cannot read the file: {e.strerror}") from None
    except ValueError:
        found = None
    if not (
        isinstance(found, dict)
        and all(isinstance(paths, list) for paths in found.values())
        and all(isinstance(path, str) for paths in found.values() for path in paths)
    ):
        raise CompileError(
            listing,
            1,
            "the file is no list of generated files; repair it, or delete it and "
            "run again, which leaves the files of earlier runs where they are",
        )
    return found


def _joined(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """An object of the list. A name that stands twice counts once, with the paths
    of both: a merge of two branches can leave a plugin's name twice, and each time
    with files that a run wrote. A value that is no list stays, whichever comes
    first, so that the file is refused as no list of generated files."""
    found: dict[str, object] = {}
    for name, paths in pairs:
        if name not in found:
            found[name] = paths
            continue
        before = found[name]
        if isinstance(before, list) and isinstance(paths, list):
            found[name] = [*before, *paths]
        elif isinstance(before, list):
            found[name] = paths
    return found


def _record(listing: str, listed: dict[str, list[str]]) -> None:
    """Write the list, whole or not at all: a new file beside it takes the text and
    then takes the list's place, so a run that fails here leaves the list of the run
    before it. The new file's name holds this process's number, and the file is
    made only where no file has that name."""
    listed = {name: sorted(set(paths)) for name, paths in listed.items()}
    text = json.dumps(listed, indent=2, sort_keys=True) + "\n"
    scratch = f"{listing}.{os.getpid()}.new"
    try:
        made = open(scratch, "x", encoding="utf-8", newline="\n")  # noqa: SIM115
    except OSError as e:
        raise Unwritten(scratch, e.strerror or str(e)) from None
    try:
        with made:
            made.write(text)
        os.replace(scratch, listing)
    except BaseException as e:
        # The file is this run's own, and it is no part of the project. It goes
        # also when the run is interrupted, as by Ctrl-C.
        with contextlib.suppress(OSError):
            os.remove(scratch)
        if isinstance(e, OSError):
            raise Unwritten(listing, e.strerror or str(e)) from None
        raise


def _stale(made: Generated, listed: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Each file that the plugin's last run wrote and this run does not write, with
    the path that it takes in the backup folder. Two paths are one file when they
    are one path after the system has read their `..` and their links. A file that
    the list of another plugin names is that plugin's. A path that holds no plain
    file now is left out: someone removed the file, or put a folder or a link
    there."""
    written = {os.path.realpath(made.path(given)) for given in made.files}
    others = {
        os.path.realpath(made.path(given))
        for name, paths in listed.items()
        if name != made.plugin
        for given in paths
    }
    found: dict[str, tuple[str, str]] = {}
    for given in listed.get(made.plugin, []):
        path = made.path(given)
        real = os.path.realpath(path)
        if real in written or real in others or real in found:
            continue
        try:
            plain = stat.S_ISREG(os.lstat(path).st_mode)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            reason = e.strerror or str(e)
            raise Unwritten(
                path, f"cannot tell whether the file is there: {reason}"
            ) from None
        if plain:
            found[real] = (path, _backup(made.folder, path))
    return list(found.values())


def _backup(folder: str, path: str) -> str:
    """Where a file goes in the backup folder: under its path from the project's
    folder. A file outside the project's folder has no such path, and goes under its
    whole path, in `outside`."""
    home = os.path.realpath(folder)
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    inside = os.path.relpath(real, home)
    if inside == os.pardir or inside.startswith(os.pardir + os.sep):
        inside = os.path.join("outside", os.path.splitdrive(real)[1].lstrip(os.sep))
    return os.path.join(folder, BACKUP, inside)


def _write(path: str, text: str) -> None:
    """Write a file, with the folders that its path needs. The same text gives the
    same bytes on every machine."""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError as e:
        # The error itself does not always name the file.
        raise Unwritten(path, e.strerror or str(e)) from None


def _load(name: str, file: str) -> plugin.Plugin:
    """The plugin whose generator the installed packages register under a name, for
    the interface that this Vard has. The plugin's number is read before its code is
    loaded (vard.installed)."""
    entry = installed.entry(installed.GENERATORS, plugin.INTERFACE, name, file)
    if entry is None:
        other = installed.other(installed.GENERATORS, plugin.INTERFACE, name)
        if other is not None:
            raise CompileError(
                file,
                1,
                f"plugin {name} of package {installed.package(other)} is written for "
                f"interface {installed.interface(other)} of vard.plugin, and this vard "
                f"has interface {plugin.INTERFACE}; install the package's version "
                f"for interface {plugin.INTERFACE}",
            )
        # A plugin that gives a source only is installed, and generates nothing.
        if installed.provided(name):
            raise CompileError(file, 1, f"plugin {name} has no generator")
        raise CompileError(
            file,
            1,
            f"no installed package provides plugin {name}; install the plugin's "
            "package where vard is installed",
        )
    made = entry.load()
    if not isinstance(made, plugin.Plugin):
        raise CompileError(
            file,
            1,
            f"plugin {name} of package {installed.package(entry)} is no "
            "vard.plugin.Plugin",
        )
    return made
