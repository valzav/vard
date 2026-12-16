"""The commands that installed packages add to `vard`.

A package registers a command as an entry point of the group `vard.commands`: the entry
point's name is the command's name, and its value names a `Command`. The name is metadata
of the package, so `vard --help` lists the command without running the package's code.
Vard loads a `Command` only when its command is asked for, and it reads the group only
when the command line asks for no command of its own, so no package changes what a command
of Vard does or stops it. docs/cli.md says this for a command's author.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from importlib import metadata

from vard import installed

GROUP = "vard.commands"


@dataclass(frozen=True)
class Command:
    """One command. configure adds its arguments, and its description, to the parser of
    the command, which already has the options that every command takes. run gets the
    arguments and gives the exit code."""

    configure: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], int]


class CommandError(Exception):
    """A command of an installed package that cannot run."""


def registered() -> dict[str, list[metadata.EntryPoint]]:
    """The entry points that register each command, by the command's name: one, or more
    where several packages register one name."""
    found: dict[str, list[metadata.EntryPoint]] = {}
    for entry in metadata.entry_points(group=GROUP):
        found.setdefault(entry.name, []).append(entry)
    return {
        name: sorted(found[name], key=lambda e: (installed.package(e), e.value))
        for name in sorted(found)
    }


def packages(entries: list[metadata.EntryPoint]) -> str:
    """The packages that register a command, as a message names them."""
    return " and ".join(sorted({installed.package(entry) for entry in entries}))


def load(name: str, entries: list[metadata.EntryPoint]) -> Command:
    """The command that the entry points of a name register. This runs the code of the
    package."""
    if len(entries) > 1:
        raise CommandError(
            f"more than one entry point registers the command {name}, of "
            f"{packages(entries)}; keep one of them installed"
        )
    (entry,) = entries
    try:
        made = entry.load()
    except Exception as e:
        raise CommandError(
            f"the command {name} of package {packages(entries)} cannot be loaded: "
            f"{type(e).__name__}: {e}"
        ) from e
    if not isinstance(made, Command):
        raise CommandError(
            f"the command {name} of package {packages(entries)} is no "
            "vard.command.Command"
        )
    return made
