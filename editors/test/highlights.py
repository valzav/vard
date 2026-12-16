"""Check the highlight query as Zed runs it.

    uv run python editors/test/highlights.py LIBRARY QUERY SAMPLE [SOURCE...]

LIBRARY is the grammar built with `tree-sitter build`. The check has two parts.

A line `#! WORD CAPTURE` of SAMPLE states the capture of the first WORD of the nearest
line above it that is no such line, and `#! WORD -` states that the word has none. When
several patterns capture one word, the capture of the last of them counts, as in Zed. A
capture whose name starts with `_` is a name inside the query, and no capture.

Zed runs a highlight query with a limit of 64 matches in progress (`set_match_limit(64)`
in `crates/language/src/syntax_map.rs` of Zed). Past the limit, tree-sitter drops matches,
and Zed shows their words without a color. The check runs the query on SAMPLE and on every
SOURCE once without a limit and once with Zed's, and reports each capture that the limit
drops. It runs the query over the whole file; Zed runs it over the rows it shows.
"""

from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

from tree_sitter import Language, Node, Parser, Query, QueryCursor

# Zed's limit: QueryCursorHandle::new in crates/language/src/syntax_map.rs.
ZED_MATCH_LIMIT = 64

NOT_ANY_OF = re.compile(r'\(#not-any-of\? (@[\w.]+)((?:\s+"[^"\\]*")+)\)')

Place = tuple[int, int, int]


def load(library: str) -> Language:
    """The language of a grammar that `tree-sitter build` built."""
    lib = ctypes.cdll.LoadLibrary(library)
    lib.tree_sitter_vard.restype = ctypes.c_void_p
    capsule_new = ctypes.pythonapi.PyCapsule_New
    capsule_new.restype = ctypes.py_object
    capsule_new.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p)
    capsule: object = capsule_new(lib.tree_sitter_vard(), b"tree_sitter.Language", None)
    return Language(capsule)


def as_zed_reads(query: str) -> str:
    """The query with each `#not-any-of?` written as the `#not-match?` it means.

    py-tree-sitter 0.26.1 evaluates `#not-any-of?` with two or more words as no test at
    all, and Zed evaluates it as the words say.
    """

    def rewrite(found: re.Match[str]) -> str:
        words = re.findall(r'"([^"]*)"', found.group(2))
        alternatives = "|".join(re.escape(word) for word in words)
        return f'(#not-match? {found.group(1)} "^({alternatives})$")'

    return NOT_ANY_OF.sub(rewrite, query)


def winners(query: Query, root: Node) -> dict[Place, str]:
    """The capture of each one-line node: its row, its two columns, and the name."""
    found: dict[Place, tuple[int, str]] = {}
    for pattern, groups in QueryCursor(query).matches(root):
        for name, nodes in groups.items():
            if name.startswith("_"):
                continue
            for node in nodes:
                (row, start), (end_row, end) = node.start_point, node.end_point
                if row != end_row:
                    continue
                place = (row, start, end)
                if place not in found or found[place][0] <= pattern:
                    found[place] = (pattern, name)
    return {place: name for place, (_, name) in found.items()}


def captures(query: Query, root: Node, limit: int | None) -> set[tuple[int, int, str]]:
    cursor = (
        QueryCursor(query) if limit is None else QueryCursor(query, match_limit=limit)
    )
    return {
        (node.start_byte, node.end_byte, name)
        for name, nodes in cursor.captures(root).items()
        if not name.startswith("_")
        for node in nodes
    }


def dropped(query: Query, parser: Parser, source: str) -> list[str]:
    """Each capture of SOURCE that Zed's limit drops."""
    text = Path(source).read_bytes()
    root = parser.parse(text).root_node
    lost = captures(query, root, None) - captures(query, root, ZED_MATCH_LIMIT)
    return [
        f"{source}:{text[:start].count(b'\n') + 1}: Zed's match limit drops the"
        f" capture {name} of {text[start:end].decode()!r}"
        for start, end, name in sorted(lost)
    ]


def stated(query: Query, parser: Parser, sample: str) -> tuple[int, list[str]]:
    """The number of stated captures of SAMPLE, and each that the query does not give."""
    lines = Path(sample).read_text().splitlines()
    found = winners(query, parser.parse(Path(sample).read_bytes()).root_node)
    problems = []
    checked = 0
    above = -1
    for row, line in enumerate(lines):
        if not line.lstrip().startswith("#! "):
            above = row
            continue
        word, want = line.split("#! ", 1)[1].split()
        where = re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", lines[above])
        if where is None:
            problems.append(f"{sample}:{row + 1}: the line above holds no {word}")
            continue
        # tree-sitter counts a column in bytes.
        start, end = (len(lines[above][:at].encode()) for at in where.span())
        got = found.get((above, start, end), "-")
        checked += 1
        if got != want:
            problems.append(
                f"{sample}:{above + 1}: {word} is captured as {got}, not as {want}"
            )
    if checked == 0 and not problems:
        problems.append(f"{sample}: no line states a capture")
    return checked, problems


def main(library: str, query_file: str, sample: str, *sources: str) -> int:
    language = load(library)
    query = Query(language, as_zed_reads(Path(query_file).read_text()))
    parser = Parser(language)
    checked, problems = stated(query, parser, sample)
    # dict.fromkeys keeps the order and drops the sample's second mention.
    files = list(dict.fromkeys((sample, *sources)))
    for source in files:
        problems += dropped(query, parser, source)
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"checked the captures of {checked} words of {sample}")
        print(f"Zed's match limit drops no capture in {len(files)} sources")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
