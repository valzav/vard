"""What the installed packages register for Vard: a plugin's generator, and the folder of
a plugin's `.vard` files, its source.

A package registers each as an entry point, which is metadata of the package, so Vard
reads what a package gives without importing the package. The entry point's name is the
plugin's name. Its group ends in the number of the interface that the package was
written for, and each kind has numbers of its own: `vard.plugins.N` for a generator,
whose entry point names a `vard.plugin.Plugin`, and `vard.sources.N` for a source, whose
entry point names the top-level Python package whose folder holds the `.vard` files. One
package provides a plugin, with a generator, a source, or both. docs/plugins.md says this
for the author of a source, and docs/generators.md for the author of a generator.
"""

from __future__ import annotations

import os
import sys
from importlib import metadata

from vard.parse import CompileError

# The number of the interface of a source: what Vard promises a plugin that gives one. A
# change that breaks such a plugin raises it. vard.plugin numbers the interface of a
# generator.
SOURCE_INTERFACE = 1

GENERATORS = "vard.plugins"
SOURCES = "vard.sources"


def entry(kind: str, number: int, name: str, file: str) -> metadata.EntryPoint | None:
    """The entry point that an installed package registers under a plugin's name for a
    kind, a generator or a source, and for an interface of that kind, or None when no
    package does. One package provides a plugin: when one registers the name for the
    kind, a second that registers the name, for either kind and any interface, is a
    problem at `file`, the project's `vard.toml`."""
    found = _registered(name)
    if all(_kind(e) != kind for e in found):
        return None
    packages = sorted({package(e) for e in found})
    if len(packages) > 1:
        raise CompileError(
            file,
            1,
            f"the packages {' and '.join(packages)} each provide a plugin named "
            f"{name}; uninstall all but one",
        )
    wanted = (e for e in found if _kind(e) == kind and interface(e) == number)
    return next(wanted, None)


def other(kind: str, number: int, name: str) -> metadata.EntryPoint | None:
    """An entry point that registers a plugin's name for a kind and for another
    interface than `number`, if one does: the one of the lowest interface."""
    others = [e for e in _registered(name) if _kind(e) == kind]
    return min(
        (e for e in others if interface(e) != number), key=interface, default=None
    )


def source(name: str, file: str) -> str | None:
    """The folder of the `.vard` files that plugin `name` gives, or None when no
    installed package registers a source under the name for this interface. The folder
    is the first package of the registered name in the folders of Python's path, as it
    is for an import. Vard looks for it in those folders itself, so it imports nothing
    and asks nothing of Python's import system. The folder's path is absolute, whatever
    the form of the path's entry, so that one file has one path in a model."""
    found = entry(SOURCES, SOURCE_INTERFACE, name, file)
    if found is None:
        return None
    # A value with a dot or a separator names no top-level package.
    if found.value.isidentifier():
        for folder in sys.path:
            package_folder = os.path.join(folder or os.curdir, found.value)
            if os.path.isfile(os.path.join(package_folder, "__init__.py")):
                return os.path.abspath(package_folder)
    raise CompileError(
        file,
        1,
        f"plugin {name} of package {package(found)} registers its source as "
        f"{found.value}, and no folder of Python's path holds a package of that "
        "name: a folder with an __init__.py",
    )


def provided(name: str) -> bool:
    """Whether an installed package registers plugin `name`, as a generator or as a
    source, for any interface."""
    return bool(_registered(name))


def package(found: metadata.EntryPoint) -> str:
    return found.dist.name if found.dist is not None else found.value


def interface(found: metadata.EntryPoint) -> int:
    """The number of the interface that an entry point of a plugin is registered for."""
    return int(found.group.rpartition(".")[2])


def _kind(found: metadata.EntryPoint) -> str:
    return found.group.rpartition(".")[0]


def _registered(name: str) -> list[metadata.EntryPoint]:
    """Every entry point that registers a plugin's name, for any interface."""
    return [found for found in plugins() if found.name == name]


def plugins() -> list[metadata.EntryPoint]:
    """Every entry point that registers a plugin, for any interface. A group of another
    name, such as `vard.plugins.docs.1`, registers no plugin."""
    return [
        found
        for found in metadata.entry_points()
        if _kind(found) in (GENERATORS, SOURCES)
        and found.group.rpartition(".")[2].isascii()
        and found.group.rpartition(".")[2].isdecimal()
    ]
