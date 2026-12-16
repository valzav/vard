"""The documents that the installed packages hold: `vard docs`.

An agent in a project that uses Vard has the installed packages and no clone of Vard, so a
package holds its documents: the Markdown files in the folder `docs` of its Python package.
The record of a package's installed files names them, and Vard reads that record and runs no
code of the package. docs/cli.md says this for a package's author.
"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path

from vard import command, installed

OWN = "vard"


def documents() -> list[Path]:
    """The path of each document: those of Vard, then those of each other package that
    registers a command or a plugin, by the package's name."""
    packages = {
        found.dist.name: found.dist
        for found in (*metadata.entry_points(group=command.GROUP), *installed.plugins())
        if found.dist is not None
    }
    packages.pop(OWN, None)
    others = [packages[name] for name in sorted(packages)]
    return [
        path
        for package in (metadata.distribution(OWN), *others)
        for path in _of(package)
    ]


def _of(package: metadata.Distribution) -> list[Path]:
    """The documents of one package. The folder of its metadata is no Python package, and
    a file inside an archive on Python's path has no path that a reader can open."""
    paths = [
        Path(str(package.locate_file(file)))
        for file in package.files or []
        if len(file.parts) == 3
        and file.parts[0].isidentifier()
        and file.parts[1] == "docs"
        and file.suffix == ".md"
    ]
    return sorted(path for path in paths if path.is_file())
