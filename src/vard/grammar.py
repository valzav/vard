"""Vard's parser: the options that Lark builds it with, the two classes that read its
tokens, and the parser table.

Building the parser from the grammar (`vard.lark`) takes most of a second, so no command
does it. The build of the package writes the built parser to a file, the parser table
(hatch_build.py calls `save`), and `load` reads it. The table names the classes of this
module, and the build runs this module before the package is installed, so this module
imports no other module of Vard.
"""

from __future__ import annotations

import hashlib
import json
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import lark
from lark import Lark, Token
from lark.indenter import Indenter
from lark.lexer import ContextualLexer
from lark.parsers.lalr_analysis import Shift

MODULE = Path(__file__)
GRAMMAR = MODULE.parent / "vard.lark"
TABLE = "vard.table"
# What gives an installation a table that it can use. The command holds only in a
# project of uv that installs Vard, as this repository is, so the message says so.
REPAIR = (
    "reinstall Vard (in the uv project that installs it, "
    "`uv sync --reinstall-package vard`)"
)


class TableError(Exception):
    """The package holds no parser table, one that cannot be read, or one that the
    build wrote from another grammar, from another text of this module, or with another
    Lark."""


class Misindented(Exception):
    """A line that ends blocks and stands at a column where no open block starts. Lark's
    `DedentError` names neither the line nor the columns."""

    def __init__(self, line: int, column: int, columns: tuple[int, ...]):
        super().__init__(line, column, columns)
        self.line = line
        self.column = column
        self.columns = columns


class _Indenter(Indenter):
    def handle_NL(self, token: Token):
        if self.paren_level == 0:
            indent_str = token.rsplit("\n", 1)[1]
            indent = indent_str.count(" ") + indent_str.count("\t") * self.tab_len
            if indent < self.indent_level[-1] and indent not in self.indent_level:
                # The token runs from the end of a line to the start of the next code
                # line, so that line is the one that dedents.
                line = (token.line or 1) + token.count("\n")
                raise Misindented(line, indent, tuple(self.indent_level))
        yield from super().handle_NL(token)

    @property
    def NL_type(self) -> str:
        return "_NL"

    @property
    def OPEN_PAREN_types(self) -> list[str]:
        return ["LPAR", "LSQB", "LBRACE"]

    @property
    def CLOSE_PAREN_types(self) -> list[str]:
        return ["RPAR", "RSQB", "RBRACE"]

    @property
    def INDENT_type(self) -> str:
        return "_INDENT"

    @property
    def DEDENT_type(self) -> str:
        return "_DEDENT"

    @property
    def tab_len(self) -> int:
        return 4


class _KeywordLexer(ContextualLexer):
    """A contextual lexer that reads a keyword as a name where the parser cannot take
    the keyword.

    LALR merges the parser states that blocks share, such as the state after a `>`
    line. The lexer's state there accepts every keyword that may follow such a line in
    any block, so after `> Tabs.` in an element, the slot `default:` would read as the
    `default` of `default deny:`. Running the parse table on a copy of the parser's
    stack tells whether this block can take the keyword."""

    def __init__(self, conf, states, always_accept=()):
        super().__init__(conf, states, always_accept)
        name = conf.terminals_by_name["NAME"].pattern.to_regexp()
        self.keywords = {
            t.name
            for t in conf.terminals
            if t.pattern.type == "str" and re.fullmatch(name, t.pattern.value)
        }

    def lex(self, lexer_state, parser_state):
        for token in super().lex(lexer_state, parser_state):
            if (
                token.type in self.keywords
                and not _shifts(parser_state, token.type)
                and _shifts(parser_state, "NAME")
            ):
                token = Token.new_borrow_pos("NAME", token.value, token)
            yield token


def _shifts(parser_state, terminal: str) -> bool:
    """Whether the parser, after the reductions that the terminal triggers, shifts it.
    LALR may reduce on a terminal that the state's context cannot take, but it never
    shifts one, so the shift alone decides."""
    states = parser_state.parse_conf.states
    stack = list(parser_state.state_stack)
    while True:
        action = states[stack[-1]].get(terminal)
        if action is None:
            return False
        kind, arg = action
        if kind is Shift:
            return True
        if arg.expansion:
            del stack[-len(arg.expansion) :]
        stack.append(states[stack[-1]][arg.origin.name][1])


def options() -> dict[str, Any]:
    """The options of Vard's parser. The build writes the table with them, and `load`
    refuses a table that was written with others."""
    return {
        "parser": "lalr",
        "postlex": _Indenter(),
        "propagate_positions": True,
        "maybe_placeholders": False,
        "start": ["start", "model_start", "expr"],
        # Lark's hook for replacing its contextual lexer.
        "_plugins": {"ContextualLexer": _KeywordLexer},
    }


def built() -> Lark:
    """The parser, built from the grammar."""
    return Lark(GRAMMAR.read_text(encoding="utf-8"), **options())


def stamp() -> dict[str, str]:
    """What a table depends on: the version of Lark, the grammar's text, and the text
    of this module, which holds the options and the two classes that the table names. A
    table is good for this installation when it carries this stamp."""
    return {
        "lark": lark.__version__,
        "grammar": hashlib.sha256(GRAMMAR.read_bytes()).hexdigest(),
        "module": hashlib.sha256(MODULE.read_bytes()).hexdigest(),
    }


def save(path: str) -> None:
    """Write the parser table: a line with its stamp, then the parser as Lark saves
    it."""
    with open(path, "wb") as f:
        f.write(json.dumps(stamp()).encode() + b"\n")
        built().save(f)


def load() -> Lark:
    """The parser, read from the package's table. A missing table, one that cannot be
    read, and one with another stamp than this installation's raise TableError."""
    table, now = files("vard") / TABLE, stamp()
    try:
        with table.open("rb") as f:
            found = json.loads(f.readline())
            if found == now:
                return Lark.load(f)
            other = _other(found, now)
    except FileNotFoundError:
        raise TableError(
            f"this installation of Vard holds no parser table: {REPAIR}"
        ) from None
    except Exception as e:  # noqa: BLE001 - a file that was cut short, or that is no table
        raise TableError(
            f"Vard's parser table {table} cannot be read ({type(e).__name__}): {REPAIR}"
        ) from None
    raise TableError(f"Vard's parser table was built {other}: {REPAIR}")


def _other(found: dict[str, str], now: dict[str, str]) -> str:
    """How the table with the stamp `found` differs from what this installation needs."""
    if found["lark"] != now["lark"]:
        return f"with Lark {found['lark']}, and Lark {now['lark']} is installed"
    if found["grammar"] != now["grammar"]:
        return f"from another grammar than {GRAMMAR}"
    return f"from another text of {MODULE}"
