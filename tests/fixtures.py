"""Fixtures for tests whose model files gain their events test by test."""

from __future__ import annotations

import dataclasses
import itertools
import re

_CONTRACT = re.compile(r"^contract \w+\n(?:    .*\n)+", re.MULTILINE)
_NAMES = itertools.count(1)


def model_file(source: str) -> str:
    """The source as a model file: it opens with a description and its contract's
    `events:` line names the events it declares. Each addition takes the place of a
    blank line, so that the lines a test cites below it stay where they are. A source
    with no events has no contract."""
    if source.lstrip().startswith(("{", "[")):  # not a model: JSON or a mapping
        return source
    return _described(_with_events(source))


def _with_events(source: str) -> str:
    header = _CONTRACT.search(source)
    if header is None or "    events:" in header.group():
        return source
    events = dict.fromkeys(re.findall(r"^event (\w+)", source, re.MULTILINE))
    before, rest = source[: header.start()], source[header.end() :]
    if not events:
        return before + "\n" * header.group().count("\n") + rest
    listing = f"    events: {', '.join(events)}\n"
    return before + header.group() + listing + rest.removeprefix("\n")


def _described(source: str) -> str:
    for line in source.splitlines():
        if not line.strip() or line.startswith(("#", "import ", "from ")):
            continue
        if line.startswith("describe "):
            return source
        return f"describe Fixture{next(_NAMES)}\n" + source.replace("\n\n", "\n", 1)
    return source


def tree_nodes(tree: object) -> list:
    """Every node that a tree holds, each once: a value that two lines read is one node, so the count is the size of what the evaluator reads."""
    found: dict[int, object] = {}
    waiting = [tree]
    while waiting:
        node = waiting.pop()
        if isinstance(node, (tuple, list)):
            waiting.extend(node)
        elif dataclasses.is_dataclass(node) and id(node) not in found:
            found[id(node)] = node
            waiting.extend(getattr(node, f.name) for f in dataclasses.fields(node))
    return list(found.values())
