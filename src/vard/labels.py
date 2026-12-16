"""Display labels (docs/language-reference.md §5, §8.4): their ids, their texts, and the
values of type `label`.

A label has an id and optional text. A declaration gives a field, an enum value, a
top-level `let`, or a code an id and may give it a text; an interface line may give a
text to its own id or to an id it names. Each id has at most one text, which two lines
may both give. A value of type `label` reads as a label, not as an expression: an id, an
id followed by its text, a text alone, or `if C then LABEL else LABEL`. A text alone
keeps the line's own id only as the whole value of an element's `label` slot; elsewhere
it has no id.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from vard import model as m

if TYPE_CHECKING:
    from vard.application import _Checker


# The declarations whose names read values.
VALUES = {"state", "define", "host"}


def written(names: tuple[str, ...]) -> str:
    return ".".join(names)


class Labels:
    def __init__(self, checker: _Checker):
        self.c = checker
        # The file and line that give each id its text, and the text.
        self.texts: dict[str, tuple[str, int]] = {}
        self.said: dict[str, str] = {}
        self.keeps = True  # whether a line that is read gives an id its text

    @contextmanager
    def without_texts(self) -> Iterator[None]:
        """Read lines that give no id its text: those of an element under a description
        or an entry, which only the host reads (§7.4). Such a line keeps its text as
        its own value."""
        saved, self.keeps = self.keeps, False
        try:
            yield
        finally:
            self.keeps = saved

    def declarations(self, source: m.SourceFile) -> None:
        """The texts that the declarations of a file give their ids."""
        found: list[tuple[str, int, str]] = []
        for shape in source.shapes:
            for f in shape.fields:
                if f.label is not None:
                    found.append((f"{shape.name}.{f.name}", f.line, f.label))
        for enum in source.enums:
            for value in enum.values:
                if value.label is not None:
                    found.append((f"{enum.name}.{value.name}", value.line, value.label))
        for define in source.defines:
            if define.label is not None:
                found.append((define.name, define.line, define.label))
        for code in source.codes:
            if code.message is not None:
                found.append((code.name, code.line, code.message))
        for ident, line, said in sorted(found, key=lambda x: x[1]):
            self.text(ident, line, said)

    def text(self, ident: str, line: int, said: str) -> None:
        """Record that a line of the file being checked gives an id its text."""
        if self.c.quiet or not self.keeps:
            return
        if ident not in self.texts:
            self.texts[ident] = (self.c.file, line)
            self.said[ident] = said
            return
        file, first = self.texts[ident]
        if (file, first) == (self.c.file, line):
            return  # the same line, read again for another typing of a clause
        if self.said[ident] == said:
            return  # the same text again: the id still has one text
        where = ""
        if file != self.c.file:
            where = f" of {os.path.relpath(file, os.path.dirname(self.c.file))}"
        self.c.report(line, f"label {ident} already has a text, on line {first}{where}")

    def read(
        self, word: object, env: dict, own: str | None = None, events: bool = False
    ) -> m.TypeRef | None:
        """A value of type label; returns its type. own is the id that a text alone
        keeps, if any."""
        line: int = getattr(word, "line", 0)
        label = m.TypeRef("label", line)
        match word:
            case m.Str(value=said):
                if own is not None:
                    self.text(own, line, said)
                return label
            case m.Path(names=(_,), marked=False):
                return label  # an id: of a top-level `let`, of a code, or a free one
            case m.Path(names=names, marked=False):
                t, _ = self.qualified(names, line, env, events)
                return t
            case m.If(condition=c, then=a, otherwise=b):
                self.c.condition(c, env, events)
                for branch in (a, b):
                    t = self.read(branch, env, events=events)
                    if not self.c.fits(branch, t, label):
                        return t
                return label
        return self.c.expr(word, env, events)

    def item(self, item: m.UiItem, env: dict, own: str | None) -> m.TypeRef | None:
        """A label as a slot value: one word, or an id followed by its text."""
        if len(item) == 2 and isinstance(item[1], m.Str):
            ident = self.ident(item[0], env)
            if ident is not None:
                self.text(ident, item[1].line, item[1].value)
            return m.TypeRef("label", item[1].line)
        return self.read(item[0], env, own)

    def ident(self, word: object, env: dict) -> str | None:
        """The id that a text follows; reports a word that is no id."""
        line: int = getattr(word, "line", 0)
        match word:
            case m.Path(names=(name,), marked=False):
                return name
            case m.Path(names=names, marked=False):
                if self.value(names[0], env):
                    self.c.report(
                        line, f"a text follows an id, not the value {written(names)}"
                    )
                    return None
                _, ident = self.qualified(names, line, env)
                return ident
        self.c.report(line, "a text follows an id, written as a name")
        return None

    def value(self, head: str, env: dict) -> bool:
        """Whether a dotted name with this first name reads a value: a local name, a
        state, a top-level `let`, or a host value."""
        if head in env:
            return True
        decl = self.c.lookup(head)
        return decl is not None and decl.kind in VALUES

    def qualified(
        self, names: tuple[str, ...], line: int, env: dict, events: bool = False
    ) -> tuple[m.TypeRef | None, str | None]:
        """A dotted name in a label: an id that names a field, an enum value, or a name
        a declared element declares; `CODE.message`, a code's label; or, when its first
        name is a value in scope, a value. Returns its type, and its id if it is one."""
        head, label = names[0], m.TypeRef("label", line)
        if self.value(head, env):
            return self.c.expr(m.Path(names, line), env, events), None
        decl = self.c.lookup(head)
        ident = written(names)
        if decl is not None and decl.kind in ("type", "ui"):
            obj, name = decl.obj, names[-1]
            if len(names) != 2:
                self.c.report(line, f"{ident} is no label id: write {head}.NAME")
                return None, None
            if isinstance(obj, m.Enum):
                if all(v.name != name for v in obj.values):
                    self.c.report(line, f"{head} has no value {name}")
                return label, ident
            if isinstance(obj, m.Shape):
                if all(f.name != name for f in obj.fields):
                    self.c.report(line, f"{head} has no field {name}")
                return label, ident
            if decl.kind == "ui":
                # None: the element's reading passed the recursion limit, as reported.
                declared = self.c.ui_names(decl)
                if declared is not None and name not in declared:
                    self.c.report(line, f"{head} declares no {name}")
                return label, ident
            self.c.report(
                line,
                f"{ident} is no label id: {head} is not an enum, an entity, or a struct",
            )
            return None, None
        if decl is None and head in self.c.scope.codes:
            if names[1:] != ("message",):
                self.c.report(line, f"{head} is a code; its label is {head}.message")
                return None, None
            return label, head
        self.c.report(line, f"`{head}` is not in scope, and {ident} is no label id")
        return None, None
