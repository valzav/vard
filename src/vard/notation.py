"""The notation number: which notation of Vard a project's files are written in.

`notation.md` beside this module holds one section for each number, `## N`, in order
from 1: what changed, and how to rewrite a file. The highest number is the notation
that this Vard reads. A change raises it when it makes a valid file invalid or changes
what a valid file means. Vard reads the current notation only: the number buys a message
that names the cause, not a way to read an older file.
"""

from __future__ import annotations

import re
from pathlib import Path

CHANGES_FILE = Path(__file__).parent / "notation.md"


def read_changes(text: str) -> dict[int, str]:
    """Each section of the list by its number. Text before the first section is the
    list's introduction and belongs to no number."""
    changes: dict[int, str] = {}
    parts = re.split(r"^## (.*)\n", text, flags=re.MULTILINE)
    for heading, body in zip(parts[1::2], parts[2::2], strict=True):
        number = len(changes) + 1
        if heading != str(number):
            raise ValueError(
                f"{CHANGES_FILE.name}: section {heading!r} is not number {number}; "
                "the sections are numbered 1, 2, and on, in order"
            )
        changes[number] = body.strip()
    if not changes:
        raise ValueError(f"{CHANGES_FILE.name} has no section")
    return changes


CHANGES = read_changes(CHANGES_FILE.read_text())
NOTATION = max(CHANGES)


def problem(
    written: int | None, current: int = NOTATION, changes: dict[int, str] = CHANGES
) -> str | None:
    """The problem of a project whose `[project]` names notation written, or names none,
    or None when it names the current one."""
    if written == current:
        return None
    if written is not None and written > current:
        return (
            f"the project's files are written in notation {written}, and this Vard reads "
            f"notation {current}, an older one: take a Vard that reads notation {written}"
        )
    if written is None:
        opening = (
            "[project] names no notation, the number of the notation that the "
            f"project's files are written in. This Vard reads notation {current}: add "
            f"`notation = {current}` once the files follow the changes below"
        )
    else:
        opening = (
            f"the project's files are written in notation {written}, and this Vard reads "
            f"notation {current}: rewrite the files by the changes below, then set "
            f"`notation = {current}`"
        )
    sections = [
        f"      notation {number}:\n{_indented(changes[number])}"
        for number in range((written or 0) + 1, current + 1)
    ]
    return f"{opening}\n" + "\n".join(sections)


def _indented(text: str) -> str:
    """A section's text under its heading in a problem, which `vard check` prints
    indented by three spaces."""
    return "\n".join(f"        {line}" if line else "" for line in text.splitlines())
