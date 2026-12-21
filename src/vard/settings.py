"""`[drive]` of a project's `vard.toml`: what `vard drive` runs the implementation with
(docs/cli.md). The other commands leave the table unread, so `vard drive` alone reports
a problem of it."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from vard.parse import CompileError
from vard.project import PROJECT_FILE, Project, as_entry


@dataclass(frozen=True)
class Drive:
    """`[drive]` of `vard.toml`: how the state is read, the commands of the project,
    each a program and its arguments, and under codes the implementation's text for a
    refusal code whose text is not its name. The state is read either by the state map,
    from a Postgres database or from the SQLite file that holds it, if one does, or by
    read, a command of the project that prints it. perform is the command that performs
    a case of the interface, for `vard drive --cases`, if the project has one. failing
    holds the marks of the lines that the implementation is known to fail. folder is
    the folder of `vard.toml`, in which the commands run. The paths have the form of the
    entry's."""

    folder: str
    map: str | None
    load: tuple[str, ...]
    send: tuple[str, ...]
    sqlite: str | None = None
    codes: dict[str, str] = field(default_factory=dict)
    perform: tuple[str, ...] | None = None
    read: tuple[str, ...] | None = None
    failing: tuple[Mark, ...] = ()


@dataclass(frozen=True)
class Mark:
    """A table of `[[drive.failing]]`: a line that the implementation is known to fail,
    named by its file, its scenario, and, for a `refused` or a `never` line, the line's
    text as written, without its indentation, with the reason. A mark without a line names the
    scenario's `when` line. file has the form of the entry's."""

    file: str
    scenario: str
    line: str | None
    reason: str


def drive(project: Project) -> Drive | None:
    """The settings of a project, or None when its `vard.toml` has no `[drive]`. A table
    that does not read is a CompileError at the file's line 1."""
    if project.drive is None or project.folder is None:
        return None
    shown = os.path.normpath(os.path.join(project.folder, PROJECT_FILE))
    table = _check(shown, project.drive)

    def path(written: str) -> str:
        folder = os.path.abspath(project.folder or "")
        return as_entry(project.entry, os.path.join(folder, written))

    return Drive(
        project.folder,
        path(table["map"]) if "map" in table else None,
        tuple(table["load"]),
        tuple(table["send"]),
        path(table["sqlite"]) if "sqlite" in table else None,
        dict(table.get("codes", {})),
        tuple(table["perform"]) if "perform" in table else None,
        tuple(table["read"]) if "read" in table else None,
        tuple(
            Mark(path(mark.file), mark.scenario, mark.line, mark.reason)
            for mark in _failing(shown, table)
        ),
    )


def _check(path: str, table: object) -> dict:
    if not isinstance(table, dict):
        raise CompileError(path, 1, f"[drive] of {PROJECT_FILE} is a table")
    for key in table:
        if key not in (
            "map",
            "read",
            "load",
            "send",
            "perform",
            "sqlite",
            "codes",
            "failing",
        ):
            raise CompileError(path, 1, f"[drive] has no key {key}")
    # The state is read by the map, from its database, or by a command of the project.
    if "map" in table and "read" in table:
        raise CompileError(
            path, 1, "[drive] reads the state by map or by read, not both"
        )
    if "read" in table and "sqlite" in table:
        raise CompileError(path, 1, "sqlite of [drive] is the database that map reads")
    if "read" not in table and not isinstance(table.get("map"), str):
        raise CompileError(
            path,
            1,
            "map of [drive] is the path of the state map, or read is a command that "
            "prints the state",
        )
    for name in ("load", "send", "perform", "read"):
        if name in ("perform", "read") and name not in table:
            continue
        command = table.get(name)
        if (
            not isinstance(command, list)
            or not command
            or not all(isinstance(part, str) for part in command)
        ):
            raise CompileError(
                path, 1, f"{name} of [drive] is a command: a program and its arguments"
            )
    if "sqlite" in table and not isinstance(table["sqlite"], str):
        raise CompileError(path, 1, "sqlite of [drive] is the path of a database file")
    codes = table.get("codes", {})
    if not isinstance(codes, dict) or not all(
        isinstance(text, str) for text in codes.values()
    ):
        raise CompileError(
            path, 1, "[drive.codes] gives the implementation's text for a code"
        )
    return table


def _failing(path: str, table: dict) -> list[Mark]:
    """The marks of `[[drive.failing]]` in the file at path. Each mark's file is
    relative to the folder of `vard.toml`."""
    failing = table.get("failing", [])
    shape = (
        "each [[drive.failing]] marks a line that the implementation is known to "
        "fail, with file, scenario, reason, and, for a refused or never line, line"
    )
    if not isinstance(failing, list):
        raise CompileError(path, 1, shape)
    found: list[Mark] = []
    for number, mark in enumerate(failing, 1):
        if not isinstance(mark, dict):
            raise CompileError(path, 1, shape)
        for key in mark:
            if key not in ("file", "scenario", "line", "reason"):
                raise CompileError(path, 1, f"[[drive.failing]] has no key {key}")
        for key in ("file", "scenario", "line", "reason"):
            value = mark.get(key)
            if value is None and key != "line":
                raise CompileError(
                    path, 1, f"mark {number} of [[drive.failing]] has no {key}"
                )
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise CompileError(
                    path,
                    1,
                    f"{key} of mark {number} of [[drive.failing]] is a text that is "
                    "not empty",
                )
        made = Mark(
            os.path.normpath(mark["file"]),
            mark["scenario"],
            mark.get("line"),
            mark["reason"],
        )
        if any(
            (made.file, made.scenario, made.line)
            == (other.file, other.scenario, other.line)
            for other in found
        ):
            raise CompileError(
                path, 1, f"mark {number} of [[drive.failing]] names a marked line again"
            )
        found.append(made)
    return found
