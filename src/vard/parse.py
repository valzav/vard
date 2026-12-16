"""Extract `contract` fences from Markdown and parse them into the model."""

from __future__ import annotations

import functools
import re
import sys
from collections.abc import Callable, Collection
from dataclasses import dataclass, fields, is_dataclass, replace
from pathlib import Path as FilePath
from typing import Any, NamedTuple, Self

from lark import Discard, Lark, Token, Transformer, v_args
from lark.exceptions import UnexpectedInput, VisitError

from vard import grammar
from vard import model as m

FENCE = re.compile(r"^```contract[ \t]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
FORMS = ("blocked", "question", "wait")
RETIRED = re.compile(
    r"^(use|with|cite|require|refuse|wait if|set|if|match|case|apply)\b|^else:|.*(?:\+=|-=|<-)"
)


class CompileError(Exception):
    def __init__(self, file: str, line: int, message: str):
        super().__init__(f"{file}:{line}: {message}")
        self.file = file
        self.line = line
        self.message = message


def too_deep(file: str) -> CompileError:
    """The error for a file whose parse passes Python's recursion limit, at its first
    line: the parser reads what nests inside one another by calls inside one another."""
    return CompileError(
        file,
        1,
        "parsing this file passes Python's limit of "
        f"{sys.getrecursionlimit()} nested calls: a line nests too many blocks, "
        "brackets, or quoted texts inside one another",
    )


def _cause(e: VisitError) -> BaseException:
    """What a transformer raised. A quoted text's `{...}` is parsed inside the
    transformer of its line, so Lark may wrap the error more than once."""
    cause: BaseException = e
    while isinstance(cause, VisitError):
        cause = cause.orig_exc
    return cause


@functools.cache
def _parser() -> Lark:
    """The parser, read from the package's table at the first parse. So a table that
    the installation cannot use (vard.grammar.TableError) is an error of the command
    that parses, which reports it as its other errors, and not of starting Python."""
    return grammar.load()


@dataclass(frozen=True)
class _CodeParam:
    name: str
    type: Any  # an m.Type in a contract, an m.TypeRef in an application model
    line: int


class _CodeLine(NamedTuple):
    """A line of `codes:` as written, before its carrier reads it."""

    name: str
    params: tuple[_CodeParam, ...]
    form: str
    label: str | None
    notes: bool  # whether `>` lines stand under it
    line: int


_NOTES = ("notes",)  # `>` lines under a code line

LIST_OF_LISTS = f"a list of lists {m.IN_MODELS}"
LIST_PARAM = f"a list parameter {m.IN_MODELS}"
# The words of types, with the form each one writes. The grammar reads each as a word
# in a type, so no kind or type can take one; `Entity` is checked apart.
_TYPE_WORDS = {"list": "list[T]", "set": "set[T]", "decimal": "decimal(p, s)"}


def _integer(token: str, line: int) -> int:
    """An integer that the source writes; Python reads one of at most this many digits
    from text."""
    limit = sys.get_int_max_str_digits()
    if limit and len(token) > limit:
        raise _Fail(line, f"an integer literal may have at most {limit} digits")
    return int(token)


def _type_word(word: str) -> str:
    return f"`{word}` is a word of types, as in `{_TYPE_WORDS[word]}`: name the kind otherwise"


@dataclass(frozen=True)
class _Header:
    """A contract header as written, before its carrier reads it."""

    name: str
    line: int
    notes: int | None  # the line of its first `>` line
    actors: tuple[
        tuple[str, str | None, int], ...
    ]  # name, the actor it is a kind of, line
    default_deny: m.HeaderClause | None
    missing_citation: m.HeaderClause | None
    events: tuple[tuple[str, int], ...]  # name, line


@dataclass(frozen=True)
class _Field:
    """A field as written, before its carrier reads it (`_contract_field`,
    `_app_field`)."""

    name: str
    type: (
        Any  # an m.Type in a contract; an m.TypeRef, or one with its bound, in a model
    )
    line: int
    identity: bool
    live: bool
    default: Any
    where: tuple | None  # the refinement and its code
    label: str | None
    notes: bool  # whether `>` lines stand under it
    planned: m.Planned | None = None  # the mark under it


@dataclass(frozen=True)
class _Group:
    """`group NAME:` and its fields, inside an entity or a struct."""

    name: str
    line: int
    fields: tuple[_Field, ...]


@dataclass(frozen=True)
class _Entity:
    """An entity as written, before its carrier reads it (`_contract_kind`,
    `_app_entity`)."""

    name: str
    line: int
    notes: int | None  # the line of its first `>` line
    lines: tuple[_Field | _Group, ...]
    empty: bool  # without a field or a group, as `entity NAME` is
    planned: m.Planned | None = None  # the mark under it


_HEADER_WORDS = {
    "actors": "actors",
    "default_deny": "default deny",
    "missing_citation": "missing citation",
    "events": "events",
}


class _Named(str):
    """The name of a parameter while its declaration is read, with the line where it
    stands: a heading may continue over lines. The model keeps the name as a plain
    text and the line beside it (`_plain`)."""

    line: int

    def __new__(cls, name: str, line: int = 0) -> Self:
        self = super().__new__(cls, name)
        self.line = line
        return self


def _plain(params: tuple) -> tuple[tuple, tuple[int, ...]]:
    """The parameters with each name as a plain text, and the line of each name."""
    return (
        tuple((str(p[0]), *p[1:]) for p in params),
        tuple(getattr(p[0], "line", 0) for p in params),
    )


class _Fail(Exception):
    def __init__(self, line: int, message: str):
        self.line = line
        self.message = message


def strip_comment(line: str, inside: bool = False) -> str:
    """Drop a # comment, ignoring # inside a string; `inside` starts within one."""
    escaped = False
    for i, ch in enumerate(line):
        if escaped:
            escaped = False
        elif ch == "\\" and inside:
            escaped = True
        elif ch == '"':
            inside = not inside
        elif ch == "#" and not inside:
            return line[:i].rstrip()
    return line.rstrip()


INSTRUCTION = re.compile(r"[\t ]*>(?:[\t ]|$)")
# The NAME terminal of vard.lark: an enum value that matches it is written bare.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def mask_strings(text: str) -> str:
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', text)


def _open_string(text: str) -> bool:
    """True when a string opened on this text is still open at its end."""
    return mask_strings(text).count('"') % 2 == 1


Starts = dict[int, list[tuple[int, int]]]


def join_continuations(lines: list[str]) -> tuple[list[str], Starts]:
    """Join each line that continues the previous one, keeping line numbers.

    A line continues the previous code line when it starts with `and` or `or`; with
    the `then` or the `else` of an unfinished `if`; when the previous line ends with
    `,` or a definition's `=`; or when a string is still open at the end of the
    previous line. A line that ends with `with` does not continue, so `with` may end a
    list of names; the parenthesized items of a `with` continue within their brackets. The joined line is left empty so that every later
    line keeps its number. The second result maps the number of a line that took
    continuations to the column at which each of its physical lines starts, with
    that line's number, so that a position can be traced to its physical line.
    A `> ` instruction line is left as it is.
    """
    out = list(lines)
    starts: Starts = {}
    last = None
    for i, raw in enumerate(lines):
        if INSTRUCTION.match(raw):
            # An instruction is prose: it neither continues a line nor is continued.
            last = None
            continue
        if last is not None and _open_string(strip_comment(out[last])):
            prefix, rest = out[last].rstrip(), strip_comment(raw, inside=True)
        else:
            code = strip_comment(raw)
            if not code.strip():
                continue
            if last is None or not _continues(strip_comment(out[last]), code):
                last = i
                continue
            prefix, rest = strip_comment(out[last]), code
        out[last] = prefix + " " + rest.strip()
        segments = starts.setdefault(last + 1, [(1, last + 1)])
        segments.append((len(prefix) + 2, i + 1))
        out[i] = ""
    return out, starts


def _continues(previous: str, current: str) -> bool:
    previous = mask_strings(previous).rstrip()
    current = current.strip()
    if current.startswith(("and ", "or ")):
        return True
    if current.startswith(("then ", "else ")) and _open_ifs(previous):
        return True
    if previous.endswith(","):
        return True
    return previous.endswith("=") and not previous.endswith(("==", "!=", "<=", ">="))


def _open_ifs(text: str) -> bool:
    return len(re.findall(r"\bif\b", text)) > len(re.findall(r"\belse\b", text))


def _split_text(token, line: int) -> tuple[list[str], list[str]]:
    """The literal pieces of a quoted text and the sources of its `{EXPR}` holes.
    `{{` and `}}` write a brace; a backslash escapes the next character."""
    body = str(token)[1:-1]
    pieces, holes, current, i = [], [], [], 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            current.append(body[i + 1])
            i += 2
        elif body.startswith("{{", i) or body.startswith("}}", i):
            current.append(ch)
            i += 2
        elif ch == "}":
            raise _Fail(line, "a lone } in quoted text: write }} for a brace")
        elif ch == "{":
            # The hole is an expression written inside the text: decode the text's
            # escapes, and skip braces inside the hole's own quoted text.
            source, depth, quoted, j = [], 1, False, i + 1
            while j < len(body):
                c = body[j]
                if c == "\\" and j + 1 < len(body):
                    c = body[j + 1]
                    quoted = not quoted if c == '"' else quoted
                    j += 1
                elif not quoted and c in "{}":
                    depth += 1 if c == "{" else -1
                    if not depth:
                        break
                source.append(c)
                j += 1
            if depth:
                raise _Fail(line, "an unclosed { in quoted text: write {{ for a brace")
            pieces.append("".join(current))
            holes.append("".join(source))
            current, i = [], j + 1
        else:
            current.append(ch)
            i += 1
    pieces.append("".join(current))
    return pieces, holes


def text_holes(text: str) -> list[str]:
    """The sources of the `{EXPR}` holes of a quoted text with its quotes. The parser
    reports a malformed text, so here it holds no hole."""
    try:
        return _split_text(text, 0)[1]
    except _Fail:
        return []


def _constant(token, line: int) -> str:
    """A quoted text outside an expression, which inserts no value."""
    pieces, holes = _split_text(token, line)
    if holes:
        raise _Fail(
            line,
            f"{{{holes[0]}}} inserts a value only in an expression; "
            "write {{ and }} for braces",
        )
    return pieces[0]


@dataclass(frozen=True)
class _Cited:
    """A line `story "ID"` or `milestone "MAP/ID"` of a journey: its word and its text."""

    word: str
    text: str


def _cited(word: str, names: str, token, line: int) -> _Cited:
    """The line of a journey that cites, under word, what names says."""
    text = _constant(token, line)
    if not text.strip():
        raise _Fail(line, f"`{word}` names {names} in its text; it is empty")
    return _Cited(word, text)


@dataclass(frozen=True)
class _Stated:
    """A line `given` or `then` of a journey: its word and its expression."""

    word: str
    expr: m.Expr
    line: int


@dataclass(frozen=True)
class _Block:
    """The lines of the block under a step of a journey."""

    lines: tuple[_Stated, ...]


@dataclass(frozen=True)
class _As:
    """The name that `as` gives the response of a `does` step of a journey."""

    name: str


def _label(item) -> bool:
    return isinstance(item, tuple) and item[0] == "label"


def _mark(items: list) -> m.Planned | None:
    """Take the mark `planned "ITEM"` out of the items of its declaration, if they
    hold one."""
    for at, item in enumerate(items):
        if isinstance(item, m.Planned):
            del items[at]
            return item
    return None


def _display_label(item) -> bool:
    return isinstance(item, tuple) and item[:1] == ("display_label",)


def _slot_lists(items: list) -> tuple:
    """The items of an element line. A comma starts a slot item, where `slot([a, b])`
    is the list in brackets that `slot: [a, b]` writes."""
    found = [items[0]]
    for item in items[1:]:
        head = item[0] if item else None
        if (
            isinstance(head, m.Call)
            and len(head.args) == 1
            and isinstance(head.args[0], m.ListLit)
            and not head.kwargs
        ):
            if len(item) > 1:
                raise _Fail(head.line, "a list takes no words after its `]`")
            item = (m.Path((head.name,), head.line), m.ui_list(head.args[0]))
        found.append(item)
    return tuple(found)


def _names_characters(item) -> bool:
    """Whether an argument is the bare word of a set of characters."""
    return (
        isinstance(item, m.Path)
        and len(item.names) == 1
        and item.names[0] in m.CHARACTER_SETS
        and not item.marked
    )


def _is_kwarg(item) -> bool:
    return isinstance(item, tuple) and item[0] == "kwarg"


def _rules(items: list) -> tuple:
    """The constraints of an element's `requires:` section, if it has one."""
    found = [i for i in items if isinstance(i, tuple) and i[:1] == ("requires",)]
    return tuple(found[0][1]) if found else ()


def _where(items: list):
    """Pop a leading `where` clause from items, if present."""
    if items and isinstance(items[0], tuple) and items[0][0] == "where":
        return items.pop(0)[1]
    return None


@v_args(meta=True)
class _ToModel(Transformer):
    """Turn one fence's parse tree into model objects with file line numbers."""

    def __init__(
        self,
        offset: int,
        starts: Starts | None = None,
        file: str = "",
        model: bool = False,
    ):
        super().__init__()
        self.offset = offset
        self.starts = starts or {}
        self.file = file  # recorded on each application type
        # Whether the tree is an application model's, whose types are m.TypeRef; a
        # contract's types are m.Type. Each reports the parts of a type that belong to
        # the other layer.
        self.model = model
        # The parenthesized expressions by id; holding them keeps their ids unique.
        self.enclosed: dict[int, object] = {}

    def at(self, meta) -> int:
        return self.physical(meta.line, meta.column)

    def tok(self, token: Token) -> int:
        assert token.line is not None and token.column is not None
        return self.physical(token.line, token.column)

    def physical(self, line: int, column: int) -> int:
        """The file line of a position in the joined text."""
        found = line
        for start, number in self.starts.get(line, ()):
            if start <= column:
                found = number
        return found + self.offset

    # Declarations

    def start(self, meta, items):
        return items

    def contract(self, meta, items):
        """A contract header, in either carrier. Each line appears once; the carrier
        reports the lines of the other (`_contract_header`, `_app_contract`)."""
        name, *lines = items
        notes = None
        found: dict[str, Any] = {}
        for tag, value, line in lines:
            if tag == "notes":
                notes = line
            elif tag in found:
                word = _HEADER_WORDS[tag]
                raise _Fail(line, f"contract {name} has two `{word}:` lines")
            else:
                found[tag] = value
        return (
            "contract",
            _Header(
                str(name),
                self.at(meta),
                notes,
                found.get("actors", ()),
                found.get("default_deny"),
                found.get("missing_citation"),
                found.get("events", ()),
            ),
        )

    def header_notes(self, meta, items):
        return ("notes", None, self.at(meta))

    def actors(self, meta, items):
        return ("actors", tuple(items), self.at(meta))

    def actor_decl(self, meta, items):
        parent = str(items[1]) if len(items) > 1 else None
        return (str(items[0]), parent, self.at(meta))

    def inline_label(self, meta, items):
        return _constant(items[0], self.at(meta))

    def default_deny(self, meta, items):
        label = items[1] if len(items) > 1 else None
        clause = m.HeaderClause(str(items[0]), self.at(meta), label)
        return ("default_deny", clause, clause.line)

    def missing_citation(self, meta, items):
        label = items[1] if len(items) > 1 else None
        clause = m.HeaderClause(str(items[0]), self.at(meta), label)
        return ("missing_citation", clause, clause.line)

    def contract_events(self, meta, items):
        # A name on a continued line is at that line.
        return ("events", tuple((str(n), self.tok(n)) for n in items), self.at(meta))

    def codes(self, meta, lines: list[_CodeLine]):
        """A contract's codes: a label and `>` lines are shown to people, which an
        application model's code is for."""
        for code in lines:
            if code.label is not None:
                raise _Fail(
                    code.line,
                    "a code's label belongs to application models, not contracts",
                )
            if code.notes:
                raise _Fail(
                    code.line, "`>` lines belong to application models, not contracts"
                )
        return ("codes", lines)

    def code_line(self, meta, items):
        name, *rest = items
        params = tuple(r for r in rest if isinstance(r, _CodeParam))
        form = next(str(r) for r in rest if isinstance(r, Token))
        label = next((r[1] for r in rest if _display_label(r)), None)
        notes = _NOTES in rest
        line = self.at(meta)
        if form not in FORMS:
            raise _Fail(line, f"code {name} has unknown form {form!r}")
        seen: set[str] = set()
        for p in params:
            if p.name in seen:
                raise _Fail(p.line, f"code {name} declares parameter {p.name} twice")
            seen.add(p.name)
        return _CodeLine(str(name), params, form, label, notes, line)

    def code_param(self, meta, items):
        return _CodeParam(str(items[0]), items[1], self.at(meta))

    def code_notes(self, meta, items):
        return _NOTES

    def one(self, meta, items):
        name, *rest = items
        optional = (
            bool(rest) and isinstance(rest[0], Token) and rest[0].type == "OPTIONAL"
        )
        fields = _contract_fields(rest[1:] if optional else rest)
        kind = m.Kind(
            str(name), False, fields, self.at(meta), is_one=True, optional=optional
        )
        return ("kind", kind)

    def record(self, meta, items):
        name, producer, about, *lines = items
        line = self.at(meta)
        kind = m.Kind(
            str(name), True, _contract_fields(lines), line, str(producer), str(about)
        )
        return ("kind", kind)

    def entity(self, meta, items):
        """An entity in either carrier: the carrier reads it (`_contract_kind`,
        `_app_entity`)."""
        mark = _mark(items)
        name, *lines = items
        notes = next((x[1] for x in lines if _shape_notes(x)), None)
        body = tuple(x for x in lines if isinstance(x, _Field | _Group))
        entity = _Entity(str(name), self.at(meta), notes, body, not body, mark)
        return ("entity", entity)

    def shape_notes(self, meta, items):
        return ("shape_notes", self.at(meta))

    def field(self, meta, items):
        """A field in either carrier: the carrier reads it (`_contract_field`,
        `_app_field`)."""
        name, type_, *rest = items
        tokens = {r.type for r in rest if isinstance(r, Token)}
        tagged = {r[0]: r for r in rest if isinstance(r, tuple)}
        where = tagged.get("where")
        return _Field(
            str(name),
            type_,
            self.at(meta),
            identity="IDENTITY" in tokens,
            live="LIVE" in tokens,
            default=tagged["default"][1] if "default" in tagged else None,
            where=(where[1], where[2]) if where else None,
            label=tagged["display_label"][1] if "display_label" in tagged else None,
            notes="notes" in tagged,
            planned=tagged["notes"][1] if "notes" in tagged else None,
        )

    def group_word(self, meta, items):
        return "group"

    def planned(self, meta, items):
        line = self.at(meta)
        text: Token = items[0]
        assert text.end_line is not None and text.end_column is not None
        # The last character of the text, which the column after it follows.
        if self.physical(text.end_line, text.end_column - 1) != line:
            raise _Fail(line, "the mark `planned` and its text stand on one line")
        item = _constant(text, line)
        if not item.strip():
            raise _Fail(
                line, "`planned` names the roadmap item in its text; it is empty"
            )
        return m.Planned(item, line)

    def planned_word(self, meta, items):
        """The name `planned` of a field or of an enum value."""
        return Token("NAME", "planned")

    def field_notes(self, meta, items):
        return ("notes", _mark(items))

    # Types (docs/language-reference.md §2.3, §4.4)

    def named_type(self, meta, items):
        name, optional = str(items[0]), len(items) > 1
        if self.model:
            return self.type_ref(name, meta, optional=optional)
        if "." in name:
            raise _Fail(
                self.at(meta), f"a qualified name such as `{name}` {m.IN_MODELS}"
            )
        return m.Type(name, optional=optional)

    def list_of(self, meta, items):
        item, optional = items[0], len(items) > 1
        if self.model:
            return self.type_ref("list", meta, item=item, optional=optional)
        line = self.at(meta)
        if optional:
            raise _Fail(
                line, "optional lists are not supported; an absent list is empty"
            )
        if item.is_list:
            raise _Fail(line, LIST_OF_LISTS)
        if item.optional:
            raise _Fail(line, f"a list of values that may be missing {m.IN_MODELS}")
        return replace(item, is_list=True)

    def set_of(self, meta, items):
        if not self.model:
            raise _Fail(
                self.at(meta), f"`set[T]` {m.IN_MODELS}; a contract writes `list[T]`"
            )
        return self.type_ref("set", meta, item=items[0], optional=len(items) > 1)

    def decimal_type(self, meta, items):
        if not self.model:
            raise _Fail(
                self.at(meta), f"`decimal({items[0]}, {items[1]})` {m.IN_MODELS}"
            )
        return self.type_ref(
            "decimal",
            meta,
            optional=len(items) > 2,
            precision=_integer(items[0], self.at(meta)),
            scale=_integer(items[1], self.at(meta)),
        )

    def bounded_text(self, meta, items):
        """`text(N)`: the type and its length bound."""
        name, limit, *optional = items
        if str(name) != "text":
            raise _Fail(self.at(meta), f"only text takes a length, as `text({limit})`")
        if not self.model:
            raise _Fail(self.at(meta), f"`text({limit})` {m.IN_MODELS}")
        bound = _integer(limit, self.at(meta))
        return (self.type_ref("text", meta, optional=bool(optional)), bound)

    def value_type(self, meta, items):
        optional = items[-1].type == "OPTIONAL"
        values = tuple(_constant(t, self.at(meta)) for t in items if t.type == "STRING")
        if self.model:
            written = " | ".join(f'"{v}"' for v in values)
            raise _Fail(
                self.at(meta),
                f"a domain such as `{written}` {m.IN_CONTRACTS}; a model declares an "
                "`enum`",
            )
        return m.Type("text", optional=optional, values=values)

    def kind_union(self, meta, items):
        return tuple(str(t) for t in items)

    def contract_type(self, meta, items):
        name, body = str(items[0]), items[1]
        line = self.at(meta)
        if isinstance(body, tuple):
            return ("union", m.Union(name, body, line))
        if body.optional:
            raise _Fail(
                line, f"type {name} cannot be optional; write `?` where it is used"
            )
        return ("alias", m.ContractAlias(name, body, line))

    def events(self, meta, lines):
        return ("events", lines)

    def event_group(self, meta, items):
        sigs = tuple(items[1:])
        members = tuple((sig.name, sig.line) for sig in sigs)
        return m.Group(str(items[0]), members, self.at(meta)), sigs

    def operation(self, meta, items):
        return ("operation", _constant(items[0], self.at(meta)))

    def carries(self, meta, items):
        return ("carries", tuple(items))

    def carried(self, meta, items):
        return m.Field(str(items[0]), items[1], self.at(meta))

    def event_sig(self, meta, items):
        extra = dict(items[2:])
        name, subject = str(items[0]), str(items[1])
        line = self.at(meta)
        return m.EventDecl(
            name, subject, line, extra.get("operation"), extra.get("carries", ())
        )

    def member_name(self, meta, items):
        return (str(items[0]), self.tok(items[0]))

    def group(self, meta, items):
        return ("group", m.Group(str(items[0]), tuple(items[1:]), self.at(meta)))

    def checks(self, meta, lines):
        return ("checks", lines)

    def check_line(self, meta, items):
        return m.CheckDecl(str(items[0]), str(items[1]), self.at(meta))

    def judgments(self, meta, lines):
        return ("judgments", lines)

    def judgment_line(self, meta, items):
        return m.Judgment(str(items[0]), str(items[1]), self.at(meta))

    def params(self, meta, items):
        return tuple(items)

    def param(self, meta, items):
        """A parameter of a `let` or an interface element. A model keeps its type; a
        contract's parameter names its type, which a list, `?`, and a domain do not."""
        name, t = str(items[0]), items[1]
        if self.model:
            return (_Named(name, self.tok(items[0])), t)
        line = self.at(meta)
        if t.is_list:
            raise _Fail(line, LIST_PARAM)
        if t.optional:
            raise _Fail(line, f"a parameter that may be missing {m.IN_MODELS}")
        if t.values:
            raise _Fail(
                line,
                "a parameter of a contract's `let` names its type: declare the domain "
                "with `type NAME: ...` and name it",
            )
        return (name, t.base)

    def let_decl(self, meta, entries):
        return ("lets", entries)

    def let_entry(self, meta, items):
        """A top-level `let` in either carrier. A label and `>` lines are shown to
        people, which an application model's `let` is for."""
        name, *rest = items
        line = self.at(meta)
        label = next((r[1] for r in rest if _display_label(r)), None)
        notes = next((r for r in rest if _tagged_as(r, "notes")), None)
        rest = [r for r in rest if not _display_label(r) and r is not notes]
        params = rest[0] if len(rest) > 1 else ()
        mark = notes[1] if notes else None
        if self.model:
            params, lines = _plain(params)
            return m.AppDefine(str(name), params, rest[-1], line, label, mark, lines)
        if mark is not None:
            raise _Fail(mark.line, CONTRACT_MARK)
        if label is not None:
            raise _Fail(
                line, "a `let`'s label belongs to application models, not contracts"
            )
        if notes:
            raise _Fail(line, "`>` lines belong to application models, not contracts")
        return m.Define(str(name), params, rest[-1], line)

    def let_notes(self, meta, items):
        return ("notes", _mark(items))

    # Blocks

    def label(self, meta, items):
        return ("label", _constant(items[0], self.at(meta)), self.at(meta))

    def body(self, meta, items):
        label = items.pop(0) if items and _label(items[0]) else None
        return (label, self._body(items))

    def scope_body(self, meta, items):
        return self._body(items)

    def _body(self, items):
        body = m.Body()
        for kind, value in items:
            if kind == "otherwise":
                body.otherwise = value
            elif kind == "ensures":
                body.ensures = value
            else:
                getattr(body, kind).extend(value)
        return body

    def otherwise(self, meta, items):
        return ("otherwise", m.Otherwise(items[0], self.at(meta)))

    def evidence_for(self, meta, items):
        targets = tuple(i for i in items if isinstance(i, m.Target))
        label = next((i for i in items if _label(i)), None)
        evidence = tuple(i for i in items if isinstance(i, m.Evidence))
        text, line = (label[1], label[2]) if label else (None, None)
        return (
            "evidence_for",
            m.EvidenceFor(targets, evidence, self.at(meta), text, line),
        )

    def target(self, meta, items):
        param = str(items[1]) if len(items) > 1 else None
        return m.Target(str(items[0]), param, self.at(meta))

    def event_block(self, meta, items):
        event, param, actor, (label, body) = items
        target = m.Target(str(event), str(param), self.at(meta))
        return ("block", self._block("event", (target,), str(actor), body, meta, label))

    def guard_block(self, meta, items):
        *targets, (label, body) = items
        return ("block", self._block("guard", tuple(targets), None, body, meta, label))

    def _block(self, kind, targets, actor, body, meta, label):
        text, line = (label[1], label[2]) if label else (None, None)
        return m.Block(kind, targets, actor, body, self.at(meta), text, line)

    def when(self, meta, items):
        return ("whens", [m.When(items[0], items[1], self.at(meta))])

    def never(self, meta, items):
        label = items.pop(0) if items and _label(items[0]) else None
        text, line = (label[1], label[2]) if label else (None, None)
        return ("never", m.Never(tuple(items), self.at(meta), text, line))

    def report(self, meta, items):
        name, *rest = items
        label = rest.pop(0) if rest and _label(rest[0]) else None
        parts = dict(rest)
        text, line = (label[1], label[2]) if label else (None, None)
        report = m.Report(
            str(name),
            self.at(meta),
            parts.get("sections", ()),
            parts.get("empty"),
            parts.get("statuses", ()),
            text,
            line,
        )
        return ("report", report)

    def report_sections(self, meta, items):
        return ("sections", tuple(_constant(t, self.at(meta)) for t in items))

    def report_empty(self, meta, items):
        return ("empty", _constant(items[0], self.at(meta)))

    def report_status(self, meta, items):
        return ("statuses", tuple(_constant(t, self.at(meta)) for t in items))

    def evidence(self, meta, lines):
        return ("evidence", lines)

    def evidence_line(self, meta, items):
        code = items[2] if len(items) > 2 else None
        return m.Evidence(str(items[0]), items[1], code, self.at(meta))

    def lets(self, meta, items):
        # `let` lines give bindings; a `let:` block gives one list of them.
        return ("bindings", items[0] if isinstance(items[0], list) else items)

    def let_line(self, meta, items):
        return m.Binding(str(items[0]), items[1], self.at(meta))

    def let_block(self, meta, lines):
        return lines

    def binding_line(self, meta, items):
        return m.Binding(str(items[0]), items[1], self.at(meta))

    def requires(self, meta, constraints):
        return ("requires", constraints)

    def require(self, meta, items):
        return m.Require(items[0], items[1], self.at(meta))

    def require_all(self, meta, items):
        var, (range_kind, source), *rest = items
        where = _where(rest)
        *predicates, code = rest
        collection = source if range_kind == "in" else None
        of_kind = source if range_kind == "kind" else None
        line = self.at(meta)
        return m.RequireAll(
            str(var), collection, of_kind, where, tuple(predicates), code, line
        )

    def require_when(self, meta, items):
        return m.RequireWhen(items[0], tuple(items[1:]), self.at(meta))

    def predicate(self, meta, items):
        return items[0]

    def outcomes(self, meta, lines):
        return ("outcomes", lines)

    def outcome_when(self, meta, items):
        return m.Outcome(items[1], items[0], self.at(meta))

    def outcome_bare(self, meta, items):
        match items[0]:
            case m.Path(names=(name,), marked=False):
                code = m.CodeRef(name, (), self.at(meta))
            case m.Call(name=name, args=args, kwargs=(), where=None):
                code = m.CodeRef(name, args, self.at(meta))
            case _:
                raise _Fail(
                    self.at(meta),
                    "an outcome line is `condition => CODE` or a bare CODE",
                )
        return m.Outcome(code, None, self.at(meta))

    def outcome_otherwise(self, meta, items):
        return m.Outcome(items[0], None, self.at(meta), otherwise=True)

    def citations(self, meta, items):
        return ("citations", items)

    def ensures(self, meta, items):
        return ("ensures", self.at(meta))

    def code_ref(self, meta, items):
        return m.CodeRef(str(items[0]), tuple(items[1:]), self.at(meta))

    # Expressions

    def where_clause(self, meta, items):
        return ("where", items[0])

    def range_in(self, meta, items):
        return ("in", items[0])

    def range_kind(self, meta, items):
        return ("kind", str(items[0]))

    def name(self, meta, items):
        if str(items[0]) == "_":
            raise _Fail(
                self.at(meta),
                "`_` is removed: a call supplies a value for every parameter",
            )
        return m.Path((str(items[0]),), self.at(meta))

    def marked(self, meta, items):
        base = items[0]
        if not isinstance(base, m.Path | m.Select):
            raise _Fail(
                self.at(meta), "`?` goes at the end of a path, as in `grant.head?`"
            )
        return replace(base, marked=True)

    def field_access(self, meta, items):
        base, name = items[0], str(items[1])
        if getattr(base, "marked", False):
            raise _Fail(
                self.at(meta), "`?` goes at the end of the path, as in `a.b.c?`"
            )
        match base:
            case m.Path(names=names):
                return m.Path(names + (name,), base.line)
            case m.Select(base=inner, names=names):
                return m.Select(inner, names + (name,), base.line)
        return m.Select(base, (name,), self.at(meta))

    def string(self, meta, items):
        line = self.at(meta)
        pieces, holes = _split_text(items[0], line)
        if not holes:
            return m.Str(pieces[0], line)
        parts = []
        for source in holes:
            try:
                tree = _parser().parse(source, start="expr")
            except UnexpectedInput:
                raise _Fail(
                    line, f"invalid expression in quoted text: {{{source}}}"
                ) from None
            try:
                # An insertion is an expression of the same layer as its text.
                inner = _ToModel(line - 1, file=self.file, model=self.model)
                parts.append(inner.transform(tree))
            except VisitError as e:
                # A problem inside the hole, such as quoted text nested in it.
                raise e.orig_exc if isinstance(e.orig_exc, _Fail) else e
        return m.Template(tuple(pieces), tuple(parts), line)

    def int(self, meta, items):
        return m.Int(_integer(items[0], self.at(meta)), self.at(meta))

    def decimal(self, meta, items):
        text = str(items[0])
        limit = sys.get_int_max_str_digits()
        # The decimal library reads the digits on both sides of the point as one integer.
        if limit and len(text) - 1 > limit:
            raise _Fail(
                self.at(meta), f"a decimal literal may have at most {limit} digits"
            )
        return m.Dec(text, self.at(meta))

    def true(self, meta, items):
        return m.Bool(True, self.at(meta))

    def false(self, meta, items):
        return m.Bool(False, self.at(meta))

    def list_lit(self, meta, items):
        return m.ListLit(tuple(items), self.at(meta))

    def paren(self, meta, items):
        self.enclosed[id(items[0])] = items[0]
        return items[0]

    def or_(self, meta, items):
        return self._logic("or", items, meta)

    def and_(self, meta, items):
        return self._logic("and", items, meta)

    def _logic(self, op, items, meta):
        flat = []
        for item in items:
            if (
                isinstance(item, m.Logic)
                and item.op != op
                and id(item) not in self.enclosed
            ):
                raise _Fail(self.at(meta), MIXED_LOGIC)
            nested = isinstance(item, m.Logic) and item.op == op
            flat.extend(item.items if nested else [item])
        return m.Logic(op, tuple(flat), self.at(meta))

    def not_(self, meta, items):
        return m.Not(items[0], self.at(meta))

    def compare(self, meta, items):
        left, op, right = items
        return m.Compare(str(op), left, right, self.at(meta))

    def member(self, meta, items):
        return m.Member(items[0], items[1], self.at(meta))

    def not_member(self, meta, items):
        return m.Member(items[0], items[1], self.at(meta), negated=True)

    def is_kind(self, meta, items):
        return m.IsKind(items[0], str(items[1]), self.at(meta))

    def is_not_kind(self, meta, items):
        return m.IsKind(items[0], str(items[1]), self.at(meta), negated=True)

    def after(self, meta, items):
        return m.After(items[0], items[1], self.at(meta))

    def exists(self, meta, items):
        return m.Exists(items[0], self.at(meta))

    def missing(self, meta, items):
        return m.Missing(items[0], self.at(meta))

    def kwarg(self, meta, items):
        return ("kwarg", str(items[0]), items[1])

    def arguments(self, name: str, args: list, line: int) -> tuple[tuple, tuple]:
        """The arguments of a call: those by position, which come first (§2.6), and those by name."""
        named = [_is_kwarg(a) for a in args]
        if sorted(named) != named:
            raise _Fail(
                line,
                f"an argument of {name} by position stands after one by name: "
                "write the arguments by position first",
            )
        positional = tuple(a for a in args if not _is_kwarg(a))
        return positional, tuple((a[1], a[2]) for a in args if _is_kwarg(a))

    def call(self, meta, items):
        name, *args = items
        positional, kwargs = self.arguments(str(name), args, self.at(meta))
        if self.model and name == "made_of":
            # After the text, `letters` and `digits` name sets of characters (§5.2).
            positional = positional[:1] + tuple(
                m.Characters(a.names[0], a.line) if _names_characters(a) else a
                for a in positional[1:]
            )
        return m.Call(str(name), positional, self.at(meta), kwargs)

    def latest(self, meta, items):
        name, *rest = items
        where = _where(rest)
        kwargs = tuple((a[1], a[2]) for a in rest)
        kind = m.Path((str(name),), self.tok(name))
        return m.Call("latest", (kind,), self.at(meta), kwargs, where)

    def some_(self, meta, items):
        var, (range_kind, source), *rest = items
        where = _where(rest)
        collection = source if range_kind == "in" else None
        of_kind = source if range_kind == "kind" else None
        return m.Quant(str(var), collection, of_kind, where, self.at(meta))

    # Application expressions

    def if_(self, meta, items):
        return m.If(items[0], items[1], items[2], self.at(meta))

    def with_(self, meta, items):
        base, *rest = items
        patches = tuple(i for i in rest if not _is_kwarg(i))
        fields = tuple((i[1], i[2]) for i in rest if _is_kwarg(i))
        return m.With(base, patches, fields, self.at(meta))

    def coalesce(self, meta, items):
        return m.Coalesce(items[0], items[1], self.at(meta))

    def _arith(self, op, items, meta):
        left, *_, right = items  # a kept MINUS token sits between the operands
        return m.Arith(op, left, right, self.at(meta))

    def add(self, meta, items):
        return self._arith("+", items, meta)

    def sub(self, meta, items):
        return self._arith("-", items, meta)

    def mul(self, meta, items):
        return self._arith("*", items, meta)

    def div(self, meta, items):
        return self._arith("/", items, meta)

    def neg(self, meta, items):
        return m.Neg(items[-1], self.at(meta))

    def index(self, meta, items):
        base, *keys = items
        line = self.at(meta)
        return m.Index(
            base, keys[0] if len(keys) == 1 else m.Keys(tuple(keys), line), line
        )

    def apply(self, meta, items):
        base, *args = items
        if not isinstance(base, m.Path) or base.marked:
            raise _Fail(self.at(meta), "only a declared name can be called")
        name = ".".join(base.names)
        positional, kwargs = self.arguments(name, args, self.at(meta))
        return m.Call(name, positional, self.at(meta), kwargs)

    def absent(self, meta, items):
        return m.Absent(self.at(meta))

    def nonempty(self, meta, items):
        return m.Nonempty(items[0], self.at(meta))

    def set_lit(self, meta, items):
        return m.SetLit(tuple(items), self.at(meta))

    def set_filter(self, meta, items):
        return m.SetFilter(str(items[0]), items[1], items[2], self.at(meta))

    def sum_(self, meta, items):
        return m.Sum(items[0], str(items[1]), items[2], self.at(meta))

    # Scenarios

    def scenario(self, meta, items):
        name, *lines = items
        parts: dict[str, list] = {}
        for tag, value in lines:
            parts.setdefault(tag, []).append(value)
        effects = parts.get("effects", [])
        if len(effects) > 1:
            raise _Fail(effects[1].line, "a scenario has one `effects` line")
        return (
            "scenario",
            m.Scenario(
                _constant(name, self.tok(name)),
                self.at(meta),
                tuple(parts.get("given", ())),
                next(iter(parts.get("attempt", ())), None),
                tuple(parts.get("then", ())),
                next(iter(parts.get("admitted", ())), None),
                next(iter(effects), None),
                tuple(parts.get("never", ())),
                tuple(parts.get("refused", ())),
                next(iter(parts.get("clean", ())), None),
                tuple(parts.get("reports", ())),
            ),
        )

    def scenario_given(self, meta, items):
        return ("given", items[0])

    def file_given(self, meta, items):
        return ("given", items[0])

    def scenario_attempt(self, meta, items):
        event, *args = items
        actor = str(args.pop()) if args and isinstance(args[-1], Token) else None
        call = self.call(meta, [event, *args])
        return ("attempt", m.ScenarioAttempt(call, actor, self.at(meta)))

    def scenario_admitted(self, meta, items):
        return ("admitted", self.at(meta))

    def scenario_then(self, meta, items):
        return ("then", items[0])

    def scenario_effects(self, meta, items):
        return ("effects", m.ScenarioEffects(tuple(items), self.at(meta)))

    def scenario_never(self, meta, items):
        return ("never", items[0])

    def scenario_refused(self, meta, items):
        return ("refused", m.ScenarioRefusal(str(items[0]), items[1], self.at(meta)))

    def scenario_clean(self, meta, items):
        return ("clean", self.at(meta))

    def scenario_reports(self, meta, items):
        code, old, new = items
        line = self.at(meta)
        report = m.ScenarioReport(
            str(code), _constant(old, line), _constant(new, line), line
        )
        return ("reports", report)

    # Journeys

    def journey(self, meta, items):
        title, actor, *rest = items
        start = rest.pop(0) if rest and isinstance(rest[0], str) else None
        cited: dict[str, str] = {}
        while rest and isinstance(rest[0], _Cited):
            line = rest.pop(0)
            cited[line.word] = line.text
        given: list[m.Expr] = []
        steps: list[m.JourneyStep] = []
        for item in rest:
            if isinstance(item, _Stated):
                if steps:
                    raise _Fail(
                        item.line,
                        "a `given` line of a journey stands before its first step: "
                        "after it, only a step changes the state",
                    )
                given.append(item.expr)
            else:
                steps.extend(item if isinstance(item, tuple) else (item,))
        if not steps:
            raise _Fail(self.at(meta), "a journey has at least one step")
        journey = m.Journey(
            _constant(title, self.tok(title)),
            str(actor),
            self.at(meta),
            start,
            tuple(steps),
            cited.get("story"),
            cited.get("milestone"),
            tuple(given),
        )
        return ("journey", journey)

    def journey_story(self, meta, items):
        return _cited(
            "story", "the story that the journey serves", items[0], self.at(meta)
        )

    def journey_milestone(self, meta, items):
        return _cited("milestone", "the milestone of a map", items[0], self.at(meta))

    def journey_at(self, meta, items):
        """The steps of a block, each with the place that the block names."""
        name, *steps = items
        place = m.JourneyPlace(name, self.at(meta))
        if not steps:
            raise _Fail(place.line, "a block `at` holds at least one step")
        for item in steps:
            if isinstance(item, tuple):
                raise _Fail(item[0].at.line, "a block `at` holds no block")
        return tuple(replace(step, at=place) for step in steps)

    def journey_name(self, meta, items):
        return ".".join(str(item) for item in items)

    def journey_does(self, meta, items):
        name, *args = items
        line = self.at(meta)
        given, then = self.journey_lines(args, line)
        actor = str(args.pop()) if args and isinstance(args[-1], Token) else None
        named = args.pop().name if args and isinstance(args[-1], _As) else None
        call = self.call(meta, [name, *args])
        return m.JourneyStep(
            "does", line, call=call, actor=actor, named=named, given=given, then=then
        )

    def journey_as(self, meta, items):
        return _As(str(items[0]))

    def journey_sees(self, meta, items):
        name, *rest = items
        actor = str(rest.pop()) if rest and isinstance(rest[-1], Token) else None
        value = rest[0] if rest else None
        return m.JourneyStep(
            "sees", self.at(meta), name=str(name), actor=actor, value=value
        )

    def journey_elsewhere(self, meta, items):
        text, *rest = items
        line = self.at(meta)
        block = rest[-1].lines if rest and isinstance(rest[-1], _Block) else ()
        for stated in block:
            if stated.word == "then":
                raise _Fail(
                    stated.line,
                    "an `elsewhere` step takes no `then` line: the model runs nothing "
                    "there; state with `given` the host value that the step changes",
                )
        given, _ = self.journey_lines(rest, line)
        actor = str(rest[0]) if rest else None
        return m.JourneyStep(
            "elsewhere", line, text=_constant(text, line), actor=actor, given=given
        )

    def journey_lines(self, items: list, line: int) -> tuple[tuple, tuple]:
        """Take the block of a step from the end of its items, and give its `given`
        lines and its `then` lines."""
        if not items or not isinstance(items[-1], _Block):
            return (), ()
        lines = items.pop().lines
        if not lines:
            raise _Fail(line, "a block under a step holds at least one line")
        given: list[m.Expr] = []
        then: list[m.Expr] = []
        for stated in lines:
            if stated.word == "then":
                then.append(stated.expr)
            elif then:
                raise _Fail(
                    stated.line,
                    "the `given` lines of a step stand before its `then` lines",
                )
            else:
                given.append(stated.expr)
        return tuple(given), tuple(then)

    def journey_block(self, meta, items):
        return _Block(tuple(items))

    def journey_given(self, meta, items):
        return _Stated("given", items[0], self.at(meta))

    def journey_then(self, meta, items):
        return _Stated("then", items[0], self.at(meta))

    # Application declarations

    def model_start(self, meta, items):
        return items

    def imported_rule(self, meta, items):
        return ("imported_rule", _constant(items[0], self.at(meta)), self.at(meta))

    def import_from(self, meta, items):
        path, *rest = items
        names = tuple((str(t), self.tok(t)) for t in rest if isinstance(t, Token))
        rules = tuple(i[1:] for i in rest if not isinstance(i, Token))
        return (
            "import",
            m.Import(_constant(path, self.at(meta)), self.at(meta), names, rules),
        )

    def model_codes(self, meta, lines: list[_CodeLine]):
        return (
            "codes",
            [
                m.ModelCode(
                    c.name,
                    c.form,
                    c.label,
                    c.line,
                    tuple((p.name, p.type) for p in c.params),
                )
                for c in lines
            ],
        )

    def type_name(self, meta, items):
        return ".".join(str(t) for t in items)

    def slot_type(self, meta, items):
        if len(items) == 1:
            return items[0]
        return self.type_ref("or", meta, options=tuple(items))

    def described_type(self, meta, items):
        return self.type_ref("", meta, description=_constant(items[0], self.at(meta)))

    def name_type(self, meta, items):
        return self.type_ref("name", meta, item=items[0] if items else None)

    def item_type(self, meta, items):
        return self.type_ref("item", meta, slot=str(items[0]))

    def type_ref(self, name: str, meta, **rest) -> m.TypeRef:
        return m.TypeRef(name, self.at(meta), file=self.file, **rest)

    def type_alias(self, meta, items):
        mark = _mark(items)
        name, type_ = items
        type_, limit = type_ if isinstance(type_, tuple) else (type_, None)
        return ("alias", m.Alias(str(name), type_, self.at(meta), limit, mark))

    def enum(self, meta, items):
        mark = _mark(items)
        name = str(items[0])
        if len(items) == 1:
            raise _Fail(self.at(meta), f"enum {name} declares no values")
        values = tuple(
            replace(v, shape=replace(v.shape, name=f"{name}.{v.name}"))
            if v.shape is not None
            else v
            for v in items[1:]
        )
        return ("enum", m.Enum(name, values, self.at(meta), mark))

    def enum_value(self, meta, items):
        line = self.at(meta)
        label = items[1][1] if len(items) > 1 else None
        token = items[0]
        if token.type == "NAME":
            return m.EnumValue(str(token), line, label)
        value = _constant(token, line)
        if _NAME.fullmatch(value):
            raise _Fail(line, f"an enum value that is a name is written bare: {value}")
        return m.EnumValue(value, line, label)

    def enum_value_fields(self, meta, items):
        line = self.at(meta)
        name, *rest = items
        label = next((r[1] for r in rest if _display_label(r)), None)
        fields = _unmarked(tuple(_app_field(r) for r in rest if isinstance(r, _Field)))
        if not fields:
            raise _Fail(
                line,
                f"enum value {name} declares no fields; a value without fields "
                "takes no colon",
            )
        return m.EnumValue(
            str(name), line, label, m.Shape(str(name), False, fields, (), line)
        )

    def field_default(self, meta, items):
        return ("default", items[0])

    def field_where(self, meta, items):
        return ("where", items[0], items[1] if len(items) > 1 else None)

    def instruction(self, meta, items):
        """No check reads a `> ` line, so it leaves no item in its declaration."""
        return Discard

    def decl_label(self, meta, items):
        return ("display_label", _constant(items[0], self.at(meta)))

    def group_in_place(self, meta, items):
        name, *fields = items
        return _Group(str(name), self.at(meta), tuple(fields))

    def struct(self, meta, items):
        mark = _mark(items)
        name, *lines = items
        fields, groups = _app_lines(lines)
        _unmarked(fields)
        if not fields:
            raise _Fail(self.at(meta), f"struct {name} declares no fields")
        requires = next((tuple(x[1]) for x in lines if _tagged_as(x, "requires")), ())
        shape = m.Shape(str(name), False, fields, groups, self.at(meta), requires, mark)
        return ("shape", shape)

    def cond(self, meta, items):
        return m.Cond(items[0], items[1] if len(items) > 1 else None, self.at(meta))

    def cond_all(self, meta, items):
        var, (range_kind, source), *rest = items
        if range_kind != "in":
            raise _Fail(
                self.at(meta),
                "an application `all` ranges over a collection: `all x in s:`",
            )
        where = _where(rest)
        code = rest.pop() if rest and isinstance(rest[-1], m.CodeRef) else None
        return m.CondAll(str(var), source, where, tuple(rest), code, self.at(meta))

    def cond_when(self, meta, items):
        return m.CondWhen(items[0], tuple(items[1:]), self.at(meta))

    def invariant(self, meta, items):
        return ("invariant", tuple(items))

    def transition(self, meta, items):
        name = str(items.pop(0)) if isinstance(items[0], Token) else None
        return m.Transition(name, tuple(items), self.at(meta))

    def state(self, meta, items):
        mark = _mark(items)
        name, type_, *rules = items
        invariant = rules.pop(0)[1] if rules and isinstance(rules[0], tuple) else ()
        state = m.State(str(name), type_, invariant, self.at(meta), mark, tuple(rules))
        return ("state", state)

    def proj_item(self, meta, items):
        return (len(items) > 1, str(items[-1]), self.tok(items[-1]))

    def projection(self, meta, items):
        return ("projection", tuple(items))

    def input_where(self, meta, items):
        names = tuple((str(t), self.tok(t)) for t in items if isinstance(t, Token))
        return (names, tuple(i for i in items if isinstance(i, m.Require)))

    def input_decl(self, meta, items):
        mark = _mark(items)
        name, *rest = items
        partial = (
            bool(rest) and isinstance(rest[0], Token) and rest[0].type == "PARTIAL"
        )
        if partial:
            rest = rest[1:]
        source, *rest = rest
        projection, excludes = None, False
        if rest and isinstance(rest[0], tuple) and rest[0][0] == "projection":
            listed = rest.pop(0)[1]
            excludes = all(minus for minus, _, _ in listed)
            if any(minus for minus, _, _ in listed) and not excludes:
                raise _Fail(
                    self.at(meta),
                    "a projection lists fields or excludes them, not both",
                )
            projection = tuple((n, line) for _, n, line in listed)
        refinements = tuple(rest)
        return (
            "input",
            m.Input(
                str(name),
                partial,
                source,
                projection,
                excludes,
                refinements,
                self.at(meta),
                mark,
            ),
        )

    def eparam(self, meta, items):
        name, t, *rest = items
        line = self.at(meta)
        name = _Named(name, self.tok(name))
        if not rest:
            return (name, t, None)
        _, expr, code = rest[0]
        if code is None:
            raise _Fail(
                line, f"a refinement of the parameter {name} names a code: else CODE"
            )
        return (name, t, m.Require(expr, code, line))

    def eparams(self, meta, items):
        return tuple(items)

    def slot_param(self, meta, items):
        return (str(items[0]), items[1])

    def slot_params(self, meta, items):
        return tuple(items)

    def returns(self, meta, items):
        return ("returns", tuple(items))

    def returned(self, meta, items):
        name, t, *rest = items
        return m.Returned(str(name), t, rest[0] if rest else None, self.at(meta))

    def app_ensures(self, meta, items):
        return ("ensures", tuple(items))

    def effects(self, meta, items):
        return ("effects", tuple(items))

    def effect_line(self, meta, items):
        return m.Effect(items[0], items[1] if len(items) > 1 else None, self.at(meta))

    def effect_all(self, meta, items):
        var, (range_kind, source), *rest = items
        if range_kind != "in":
            raise _Fail(
                self.at(meta),
                "an application `all` ranges over a collection: `all x in s:`",
            )
        where = _where(rest)
        return m.EffectAll(str(var), source, where, tuple(rest), self.at(meta))

    def app_event(self, meta, items):
        mark = _mark(items)
        name, *rest = items
        params = () if isinstance(rest[0], Token) else rest.pop(0)
        params, lines = _plain(params)
        actor, *sections = rest
        label = sections.pop(0) if sections and _label(sections[0]) else None
        breaks = tuple(s for s in sections if isinstance(s, m.Breaks))
        found = dict(s for s in sections if not isinstance(s, m.Breaks))
        return (
            "event",
            m.AppEvent(
                str(name),
                tuple((n, t) for n, t, _ in params),
                str(actor),
                tuple(found.get("bindings", ())),
                tuple(found.get("requires", ())),
                tuple(found.get("ensures", ())),
                tuple(found.get("effects", ())),
                self.at(meta),
                tuple(found.get("returns", ())),
                tuple((n, r) for n, _, r in params if r is not None),
                label[1] if label else None,
                label[2] if label else None,
                mark,
                breaks,
                lines,
            ),
        )

    def breaks(self, meta, items):
        *state, name = (str(t) for t in items)
        return m.Breaks(".".join(state), name, self.at(meta))

    def partial_type(self, meta, items):
        return replace(items[1], partial=True)

    def action_use(self, meta, items):
        return m.Call(str(items[0]), tuple(items[1:]), self.at(meta))

    def refused_code(self, meta, items):
        return (str(items[0]), tuple(str(t) for t in items[1:]))

    def on_success(self, meta, items):
        return m.Reaction("success", None, (), tuple(items), self.at(meta))

    def on_refused(self, meta, items):
        code, names = (None, ())
        if items and isinstance(items[0], tuple):
            code, names = items.pop(0)
        return m.Reaction("refused", code, names, tuple(items), self.at(meta))

    # Interface elements

    def ui_decl(self, meta, items):
        kind, name, *rest = items
        params = next(
            (
                r
                for r in rest
                if isinstance(r, tuple) and r[:1] != ("when",) and r[:1] != ("block",)
            ),
            (),
        )
        title = next(
            (_constant(r, self.at(meta)) for r in rest if isinstance(r, Token)), None
        )
        when = next(
            (r[1] for r in rest if isinstance(r, tuple) and r[:1] == ("when",)), None
        )
        _, body, mark = rest[-1]
        line = self.at(meta)
        params, _ = _plain(params)
        decl = m.UiDecl(str(kind), str(name), params, title, when, body, line, mark)
        return ("element", decl)

    def ui_top_block(self, meta, items):
        mark = _mark(items)
        return (*self.ui_block(meta, items), mark)

    def ui_block(self, meta, items):
        lets = [i for i in items if isinstance(i, m.Binding | list)]
        if lets:
            first = lets[0][0] if isinstance(lets[0], list) else lets[0]
            if items[: len(lets)] != lets:
                raise _Fail(first.line, LET_FIRST)
            if len(lets) > 1 and any(isinstance(i, list) for i in lets):
                raise _Fail(first.line, LET_FORMS)
        bindings = [b for i in lets for b in (i if isinstance(i, list) else [i])]
        head = (("bindings", tuple(bindings)),) if bindings else ()
        return ("block", head + tuple(items[len(lets) :]))

    def ui_when(self, meta, items):
        return ("when", items[0])

    def ui_line(self, meta, items, colon: bool):
        found = {"when": None, "tail": None, "block": ()}
        heads = items[0]
        for item in items[1:]:
            found[item[0]] = item[1]
        tail, tail_when = found["tail"] or (None, None)
        return m.UiLine(
            heads, found["when"], tail, tail_when, found["block"], colon, self.at(meta)
        )

    def ui_plain(self, meta, items):
        line = self.ui_line(meta, items, colon=False)
        if _reads_as_mark(line):
            raise _Fail(line.line, MISPLACED_MARK)
        return line

    def ui_tailed(self, meta, items):
        return self.ui_line(meta, items, colon=True)

    def ui_blocked(self, meta, items):
        return self.ui_line(meta, items, colon=True)

    def ui_tail(self, meta, items):
        when = items[1][1] if len(items) > 1 else None
        return ("tail", (items[0], when))

    def ui_items(self, meta, items):
        return _slot_lists(items)

    def ui_titems(self, meta, items):
        return _slot_lists(items)

    def ui_item(self, meta, items):
        return self._ui_item(meta, items)

    def ui_titem(self, meta, items):
        return self._ui_item(meta, items)

    def _ui_item(self, meta, items):
        """An item of an element line; a list that heads it becomes its value."""
        words = tuple(self.ui_word(meta, [i]) for i in items)
        head = items[0]
        if not isinstance(head, m.ListLit):
            return words
        if len(items) > 1:
            raise _Fail(self.at(meta), "a list takes no words after its `]`")
        return (m.ui_list(head),)

    def worded(self, meta, items):
        return tuple(self.ui_word(meta, [i]) for i in items)

    def ui_word(self, meta, items):
        word = items[0]
        if not isinstance(word, Token):
            return word
        return m.UiWord(str(word), self.at(meta))  # `and` or `with`

    def ui_on_refused(self, meta, items):
        code, names = (None, ())
        if isinstance(items[0], tuple) and items[0][:1] != ("block",):
            code, names = items.pop(0)
        return m.UiReaction("refused", code, names, items[0][1], self.at(meta))

    def ui_on_success(self, meta, items):
        return m.UiReaction("success", None, (), items[0][1], self.at(meta))

    def may(self, meta, items):
        return m.May(items[0], items[1], self.at(meta))

    def admitted(self, meta, items):
        return m.Admitted(self.call(meta, items), self.at(meta))

    def contributes(self, meta, items):
        *call, code = items
        return m.Contributes(self.call(meta, call), str(code), self.at(meta))

    def slot(self, meta, items):
        marks = {str(t) for t in items[2:]}
        return m.Slot(
            str(items[0]),
            items[1],
            self.at(meta),
            main="main" in marks,
            subject="subject" in marks,
            reference="reference" in marks,
            variant="variant" in marks,
        )

    def exposes(self, meta, items):
        subject = len(items) > 2
        return m.Slot(
            str(items[0]), items[1], self.at(meta), exposed=True, subject=subject
        )

    def element_place(self, meta, items):
        return ("place", str(items[-1]))

    def element(self, meta, items):
        slots = tuple(i for i in items[1:] if isinstance(i, m.Slot))
        place = next(
            (i[1] for i in items[1:] if isinstance(i, tuple) and i[:1] == ("place",)),
            None,
        )
        return m.Element(
            str(items[0]), slots, self.at(meta), None, _rules(items), place
        )

    def specialization(self, meta, items):
        name, block, base, *rest = items
        slots = tuple(i for i in rest if isinstance(i, m.Slot))
        return m.Element(
            str(name), slots, self.at(meta), (str(block), str(base)), _rules(rest)
        )

    def rule_codes(self, meta, lines):
        return ("rule_codes", tuple(lines))

    def rule_code_line(self, meta, items):
        message = items[1][1] if len(items) > 1 else None
        return m.DescribedCode(str(items[0]), message, self.at(meta))

    def described_action(self, meta, items):
        name, *rest = items
        params = next((r for r in rest if isinstance(r, tuple)), ())
        return m.DescribedAction(str(name), params, self.at(meta), _served(rest))

    def described_host(self, meta, items):
        name, *rest = items
        type_ = next(r for r in rest if isinstance(r, m.TypeRef))
        params = next((r for r in rest if isinstance(r, tuple)), None)
        return m.DescribedHost(str(name), params, type_, self.at(meta), _served(rest))

    def rule_block(self, meta, items):
        mark, line = _mark(items), self.at(meta)
        return m.DescribedRule(_constant(items[0], line), line, mark)

    def describe_parent(self, meta, items):
        return ("parent", str(items[0]), _constant(items[1], self.at(meta)))

    def describe(self, meta, items):
        name, *entries = items
        return ("describe", self._description(str(name), entries, self.at(meta)))

    def file_header(self, meta, items):
        mark = _mark(items)
        name, *entries = items
        block = self._description(str(name), entries, self.at(meta))
        return ("header", replace(block, planned=mark))

    def _description(self, name: str, entries: list, line: int) -> m.Describe:
        parent = None
        if entries and isinstance(entries[0], tuple) and entries[0][0] == "parent":
            parent = entries.pop(0)
        return _with_entries(
            m.Describe(
                name,
                (),
                (),
                (),
                line,
                base=parent[1] if parent else None,
                parent_file=parent[2] if parent else None,
            ),
            entries,
        )


def _with_entries(block: m.Describe, entries: list) -> m.Describe:
    """The description with these entries added."""
    return replace(
        block,
        elements=(
            *block.elements,
            *(e for e in entries if isinstance(e, m.Element)),
        ),
        actions=(
            *block.actions,
            *(e for e in entries if isinstance(e, m.DescribedAction)),
        ),
        hosts=(
            *block.hosts,
            *(e for e in entries if isinstance(e, m.DescribedHost)),
        ),
        reactions=(
            *block.reactions,
            *(e for e in entries if isinstance(e, m.Reaction)),
        ),
        codes=(*block.codes, *_tagged(entries, "rule_codes")),
        requires=(*block.requires, *_tagged(entries, "requires")),
        prose_rules=(
            *block.prose_rules,
            *(e for e in entries if isinstance(e, m.DescribedRule)),
        ),
        served=(*block.served, *_served(entries)),
    )


def _served(items: list) -> tuple[m.UiLine, ...]:
    """The element lines under a description or under an entry of one."""
    return tuple(i for i in items if isinstance(i, m.UiLine))


def _tagged(entries: list, tag: str) -> list:
    return [x for e in entries if isinstance(e, tuple) and e[0] == tag for x in e[1]]


_ENTRY_WORDS = {
    m.Element: "element",
    m.DescribedAction: "action",
    m.DescribedHost: "host",
    m.Reaction: "on",
}
_ENTRY_TAGS = {"rule_codes": "rule codes:", "requires": "requires:"}


def _is_entry(item: Any) -> bool:
    return isinstance(item, tuple(_ENTRY_WORDS)) or (
        isinstance(item, tuple) and item[0] in _ENTRY_TAGS
    )


def _entry_word(item: Any) -> str:
    if isinstance(item, tuple):
        return _ENTRY_TAGS[item[0]]
    return _ENTRY_WORDS[type(item)]


def _line_of(item: Any) -> int:
    """The line of a top-level item, which a section's first line stands for."""
    if isinstance(item, tuple):
        return _line_of(item[-1])
    if isinstance(item, list):
        return _line_of(item[0])
    return item.line


def _assemble_description(items: list, path: str) -> list:
    """The file's items with the entries of a file header moved into its description.
    A file starts with its description: its first declaration other than imports."""
    declarations = [i for i in items if not (isinstance(i, tuple) and i[0] == "import")]
    if not declarations:
        return items
    first = declarations[0]
    if not (isinstance(first, tuple) and first[0] in ("header", "describe")):
        raise CompileError(
            path,
            _line_of(first),
            "a file starts with its description: write `describe NAME` before this line",
        )
    for item in declarations[1:]:
        if isinstance(item, tuple) and item[0] == "header":
            raise CompileError(
                path,
                item[1].line,
                f"only a file's first description opens without a colon: write "
                f"`describe {item[1].name}:` with an indented block",
            )
    entries = [i for i in declarations if _is_entry(i)]
    if entries and first[0] != "header":
        raise CompileError(
            path,
            _line_of(entries[0]),
            f"`{_entry_word(entries[0])}` belongs to a description: indent it under a "
            "`describe` block, or open the file with `describe NAME` and no colon",
        )
    kept = [i for i in items if not _is_entry(i)]
    if first[0] == "header":
        at = kept.index(first)
        kept[at] = ("describe", _with_entries(first[1], entries))
    return kept


def _add_parents(source: m.SourceFile) -> None:
    """`describe X as Y from "FILE"` imports Y from FILE, and names Y once. Only a
    file's first description takes a parent, so that a file has one chain."""
    for block in source.describes[1:]:
        if block.base is not None:
            raise CompileError(
                source.path,
                block.line,
                f"{block.name} takes no parent: `as` belongs to a file's first "
                "description, so give it a file of its own or import what it needs",
            )
    for block in source.describes:
        if block.parent_file is None:
            continue
        for imp in source.imports:
            if block.base in {n for n, _ in imp.names}:
                raise CompileError(
                    source.path,
                    block.line,
                    f"{block.base} is named twice: by `from` after `as` and by an "
                    "import; keep one",
                )
        assert block.base is not None
        source.imports.append(
            m.Import(block.parent_file, block.line, names=((block.base, block.line),))
        )


def parse_fences(text: str) -> list[tuple[str, int]]:
    """Return each contract fence body with the file line of its first line."""
    return [
        (match.group(1), text.count("\n", 0, match.start(1)) + 1)
        for match in FENCE.finditer(text)
    ]


def parse_file(path: str) -> m.Contract:
    """A contract file. One that stands in a project meets the project's notation
    number, as a model's file does (docs/language-reference.md §10.4)."""
    from vard.project import find_project  # vard.project imports this module

    find_project(path)
    return parse_text(read_source(path), path)


def read_source(path: str) -> str:
    """The text of a source file. A file that cannot be read, such as one that does not
    exist or a folder, is a problem at its line 1, as a file that does not parse is."""
    try:
        return FilePath(path).read_text()
    except OSError as e:
        raise CompileError(path, 1, f"cannot read the file: {e.strerror}") from None


def parse_text(text: str, file: str) -> m.Contract:
    """The contract of a Markdown file's `contract` fences. The parse reads what nests
    inside one another by calls inside one another, so a file that nests past Python's
    recursion limit is an error at its first line."""
    try:
        return _parse_text(text, file)
    except RecursionError:
        raise too_deep(file) from None


def _parse_text(text: str, file: str) -> m.Contract:
    fences = parse_fences(text)
    if not fences and file.endswith(".vard"):
        raise CompileError(
            file,
            1,
            "an application model: `vard check` reads it, and nothing compiles or runs it",
        )
    if not fences:
        raise CompileError(file, 1, "unsupported source: no contract blocks")
    contract = m.Contract(file=file, source_lines=text.splitlines())
    fenced = _vard_lines(
        contract.source_lines,
        [range(start, start + len(body.splitlines())) for body, start in fences],
    )
    _reject_arrows(fenced, file)
    for body, start in fences:
        offset = start - 1
        joined, starts = join_continuations(body.splitlines())
        source = "\n".join(joined) + "\n"
        try:
            tree = _parser().parse(source, start="start")
            items = _ToModel(offset, starts).transform(tree)
        except UnexpectedInput as e:
            # An unexpected end of input has no position; blame the fence's last line.
            line = (e.line if e.line > 0 else body.count("\n")) + offset
            mark = _misplaced_mark(e, contract.source_lines, line)
            if mark is not None:
                raise CompileError(file, mark, CONTRACT_MARK) from None
            message = _describe(e, contract.source_lines, line, fenced)
            deeper = _over_indented(e, joined, line - offset)
            if deeper is not None and (deeper[2] or message.startswith(GENERIC)):
                bad, before, refused = deeper
                raise CompileError(
                    file, bad + offset, _deeper(before + offset, refused)
                ) from None
            raise CompileError(file, line, message) from None
        except grammar.Misindented as e:
            raise CompileError(file, e.line + offset, _misindented(e)) from None
        except VisitError as e:
            cause = _cause(e)
            if isinstance(cause, _Fail):
                raise CompileError(file, cause.line, cause.message) from None
            if isinstance(cause, RecursionError):
                raise too_deep(file) from None
            raise
        _plain_lists(items, file)
        for item in items:
            if item[0] == "entity":
                item = ("kind", _contract_kind(item[1], file))
            _add(contract, item, file)
    _aliases(contract, file)
    _values(contract, file)
    return contract


def _reject_arrows(code: _Code, file: str) -> None:
    """Report the retired `<-` assignment, which would otherwise read as `< -`, at the
    first line that holds it."""
    found = [n for n in code.text if _arrow(code, n)]
    if found:
        message = "retired statement syntax; use declarative sections"
        raise CompileError(file, found[0], _same_form(message, code, found[0], _arrow))


@dataclass
class _Code:
    """The Vard text of each line, by its number: without its comment and the contents
    of its strings, and stripped; an instruction line has none. carried holds, for a
    line that starts inside an open bracket, the Vard text of the line before it, which
    that line continues."""

    text: dict[int, str]
    carried: dict[int, str]


def _vard_lines(lines: list[str], spans: list[range]) -> _Code:
    """The Vard text of the lines of the spans. A string or a bracket that a line leaves
    open continues on the next line of its span."""
    code = _Code({}, {})
    for span in spans:
        inside, depth, previous = False, 0, ""
        for number in span:
            line = lines[number - 1]
            if not inside and INSTRUCTION.match(line):
                code.text[number] = ""
                continue
            if depth > 0:
                code.carried[number] = previous
            kept: list[str] = []
            escaped = False
            for ch in line:
                if inside:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == '"':
                        inside = False
                        kept.append(ch)
                    continue
                if ch == "#":
                    break
                if ch == '"':
                    inside = True
                elif ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth = max(depth - 1, 0)
                kept.append(ch)
            code.text[number] = "".join(kept).strip()
            if code.text[number]:
                previous = code.text[number]
    return code


def _arrow(code: _Code, n: int) -> bool:
    return "<-" in code.text[n]


# The words after which a name stands as an operand, and none of which starts an item
# of `with`: a `with` beside one of them is a name, as in `x == with and y`.
_OPERATOR_WORDS = {
    "and",
    "or",
    "not",
    "in",
    "is",
    "if",
    "then",
    "else",
    "when",
    "where",
    "by",
    "exists",
    "missing",
    "nonempty",
    "let",
}


def _bare_with(code: _Code, n: int) -> bool:
    """`with` after an operand and without its opening parenthesis after it, the form
    of `r with patch`. A `with` is a name when an operator word, an operator, or a dot
    stands before it, or when a punctuation mark or an operator word follows it: a
    field, a slot, a `let`, an argument, or a declared element. A `with` that opens a
    line inside a bracket takes its operand from the line before."""
    text = code.text[n]
    for found in re.finditer(r"\bwith\b", text):
        before = text[: found.start()].rstrip() or code.carried.get(n, "")
        after = text[found.end() :].lstrip()
        if after.startswith(("(", ":", "=", ",", ")", "]", "}", ".")):
            continue
        following = re.match(r"\w+", after)
        if following is not None and following.group() in _OPERATOR_WORDS:
            continue
        word = re.search(r"\w+$", before)
        if word is not None and word.group() not in _OPERATOR_WORDS:
            return True
        if word is None and before.endswith((")", "]", "}", '"')):
            return True
    return False


def _quoted_import(code: _Code, n: int) -> bool:
    return re.match(r'import\s+"', code.text[n]) is not None


def _parent_without_file(code: _Code, n: int) -> bool:
    return re.match(r"describe\s+\w+\s+as\s+\w+\s*:?$", code.text[n]) is not None


def _same_form(
    message: str, code: _Code, line: int, test: Callable[[_Code, int], bool]
) -> str:
    """The problem of a retired form at line, with the other lines of the file that hold
    the same form by the same test of their text, so that one run shows them all."""
    others = [n for n in code.text if n != line and test(code, n)]
    if not others:
        return message
    shown = [str(n) for n in others]
    listed = (
        shown[0]
        if len(shown) == 1
        else f"{shown[0]} and {shown[1]}"
        if len(shown) == 2
        else f"{', '.join(shown[:-1])}, and {shown[-1]}"
    )
    lines_hold = (
        "line of this file holds" if len(others) == 1 else "lines of this file hold"
    )
    return f"{message}; {len(others)} more {lines_hold} the same form: {listed}"


def parse_model_file(path: str, text: str | None = None) -> m.SourceFile:
    """Parse one `.vard` file of an application model; imports are not followed.
    text, when given, is the file's text, which then need not exist on disk. A file
    that nests past Python's recursion limit is an error at its first line."""
    try:
        return _parse_model_file(path, text)
    except RecursionError:
        raise too_deep(path) from None


def _parse_model_file(path: str, text: str | None) -> m.SourceFile:
    if text is None:
        try:
            text = read_source(path)
        except UnicodeDecodeError as e:
            line = e.object[: e.start].count(b"\n") + 1
            raise CompileError(
                path, line, f"the file does not read as text: {e}"
            ) from None
    source = m.SourceFile(path, text.splitlines())
    codes = _vard_lines(source.source_lines, [range(1, len(source.source_lines) + 1)])
    _reject_arrows(codes, path)
    lines, starts = join_continuations(text.splitlines())
    joined = "\n".join(lines) + "\n"
    try:
        items = _ToModel(0, starts, path, model=True).transform(
            _parser().parse(joined, start="model_start")
        )
    except UnexpectedInput as e:
        line = e.line if e.line > 0 else len(source.source_lines)
        misplaced = _misplaced_instruction(e, source.source_lines, line)
        if misplaced is not None:
            in_journey = _in_journey(lines, misplaced)
            message = JOURNEY_INSTRUCTION if in_journey else MISPLACED_INSTRUCTION
            raise CompileError(path, misplaced, message) from None
        misplaced = _misplaced_mark(e, source.source_lines, line)
        if misplaced is not None:
            token = getattr(e, "token", None)
            alone = token is not None and token.type in ENDS
            message = MARK_ALONE if alone else MISPLACED_MARK
            raise CompileError(path, misplaced, message) from None
        deeper = _over_indented(e, lines, line)
        if deeper is not None and deeper[2]:
            raise CompileError(path, deeper[0], _deeper(deeper[1], deeper[2])) from None
        union = _model_union(source.source_lines, line)
        if union is not None:
            raise CompileError(path, line, union) from None
        message = _describe(e, source.source_lines, line, codes)
        if deeper is not None and message.startswith(GENERIC):
            raise CompileError(path, deeper[0], _deeper(deeper[1], deeper[2])) from None
        raise CompileError(path, line, message) from None
    except grammar.Misindented as e:
        raise CompileError(path, e.line, _misindented(e)) from None
    except VisitError as e:
        cause = _cause(e)
        if isinstance(cause, _Fail):
            raise CompileError(path, cause.line, cause.message) from None
        if isinstance(cause, RecursionError):
            raise too_deep(path) from None
        raise
    _plain_lists(items, path)
    for tag, *rest in _assemble_description(items, path):
        typed = ("alias", "enum", "shape", "entity", "input")
        if tag in typed and rest[0].name in _TYPE_WORDS:
            raise CompileError(path, rest[0].line, _type_word(rest[0].name))
        match tag:
            case "contract":
                if source.contract is not None:
                    raise CompileError(path, rest[0].line, "duplicate contract")
                source.contract = _app_contract(rest[0], path)
            case "entity":
                source.shapes.append(_app_entity(rest[0], path))
            case "codes":
                source.codes.extend(rest[0])
            case "lets":
                source.defines.extend(rest[0])
            case _:
                table = "aliases" if tag == "alias" else f"{tag}s"
                getattr(source, table).append(rest[0])
    _add_parents(source)
    return source


MISPLACED_INSTRUCTION = (
    "a `> ` instruction stands first in the indented body of a declaration that has a "
    "line of its own; an import, a section such as `requires:`, and a line inside a "
    "declaration hold none"
)


# A journey's citations stand before its `>` lines, so "first" would send the line
# above them, where the parse refuses it. Its `given` lines stand after them.
JOURNEY_INSTRUCTION = (
    "a `> ` instruction of a journey stands after its `story` and `milestone` lines "
    "and before its `given` lines and its first step"
)


MISPLACED_MARK = (
    '`planned "ITEM"` is the first line under the declaration that it marks: the '
    "first description of a file, a type, an enum, an entity, a field of an entity, "
    "a struct, a state, an input, a `let`, an event, a declared element, or a `rule "
    '"ID":` block; no other line takes the mark'
)
# For a first line under a declaration that starts with the word and is no mark.
AFTER_PLANNED = (
    "`planned` at the start of the first line under a declaration is the mark "
    '`planned "ITEM"`, which names its roadmap item as a text; a line of an element '
    "that starts with the name `planned` stands after another line"
)
# For a mark in its place whose declaration ends after it.
MARK_ALONE = (
    "the mark stands alone under its declaration, which needs its own lines: write "
    "them after the mark"
)
ENDS = ("_DEDENT", "$END")
CONTRACT_MARK = "the mark `planned` belongs to application models, not contracts"
# A whole line that reads as the mark.
MARK = re.compile(r'\s*planned\s+"(?:[^"\\\n]|\\.)*"\s*$')


def _misplaced_instruction(error: UnexpectedInput, lines: list[str], line: int):
    """The line of the instruction that caused a parse error, if one did: the
    error's own line, or the next line when an unexpected indent starts it."""
    return _misplaced(error, lines, line, lambda text: bool(INSTRUCTION.match(text)))


def _in_journey(lines: list[str], line: int) -> bool:
    """Whether a line stands in a journey: under its heading, at any depth. The lines
    are the joined ones, so a title that continues on the next line is one heading.
    A journey is a declaration of the file, so its heading has no indent: an indented
    line that starts with `journey` is an element of a kind of that name."""
    if not lines[line - 1][:1].isspace():
        return False
    for above in reversed(lines[: line - 1]):
        code = strip_comment(above)
        if code.strip() and not code[:1].isspace():
            return re.match(r'journey\s+"', code) is not None
    return False


def _misplaced_mark(error: UnexpectedInput, lines: list[str], line: int):
    """The line of the mark `planned "ITEM"` that caused a parse error, if one did."""
    return _misplaced(
        error, lines, line, lambda text: bool(MARK.match(strip_comment(text)))
    )


def _misplaced(
    error: UnexpectedInput, lines: list[str], line: int, reads: Callable[[str], bool]
) -> int | None:
    if not 0 < line <= len(lines):
        return None
    token = getattr(error, "token", None)
    if token is None or token.type != "_INDENT":
        return line if reads(lines[line - 1]) else None
    # The parser took the line before and refused the indent after it, so the cause
    # can only be the indented line.
    if line < len(lines) and reads(lines[line]):
        return line + 1
    return None


def _misindented(error: grammar.Misindented) -> str:
    """The problem of a line that ends blocks at a column where none of them starts."""
    *rest, last = error.columns
    columns = f"{', '.join(map(str, rest))}{',' if len(rest) > 1 else ''} and {last}"
    return (
        f"this line is indented to column {error.column}, where no open block starts; "
        f"the open blocks start at columns {columns}"
    )


GENERIC = "unsupported or invalid syntax"


def _deeper(before: int, refused: bool) -> str:
    # The message names no line that the place takes: what a block of prose and
    # marks takes differs between a model and a contract, and between declarations.
    under = "which takes no indented line" if refused else "which takes no such line"
    return f"this line is indented deeper than line {before}, {under}"


# What a block takes that holds only prose and marks.
PROSE_ONLY = {"INSTRUCTION", "PLANNED", "_NL"}


def _over_indented(
    error: UnexpectedInput, lines: list[str], line: int
) -> tuple[int, int, bool] | None:
    """The line that a parse failed on for its indent, the first line of the code line
    before it, and whether the parser refused the indent itself. Otherwise the parser
    took the indent under the line before, which takes at most `>` lines and marks
    there, and then refused the line. `lines` are the joined lines of the text that was
    parsed, and `line` is the error's line among them."""

    def code(number: int) -> str:
        return strip_comment(lines[number - 1]).strip()

    def lead(number: int) -> str:
        raw = lines[number - 1]
        return raw[: len(raw) - len(raw.lstrip())]

    def width(number: int) -> int:
        # As the indenter counts it (grammar._Indenter.tab_len).
        return lead(number).count(" ") + 4 * lead(number).count("\t")

    def first(number: int) -> int:
        """The first line of the code line that ends at line `number`: a line that
        closes a bracket continues the line that opened it. A `>` line is prose."""
        depth = 0
        for n in range(number, 0, -1):
            raw = lines[n - 1]
            text = "" if INSTRUCTION.match(raw) else mask_strings(strip_comment(raw))
            depth += sum(map(text.count, ")]}")) - sum(map(text.count, "([{"))
            if depth <= 0:
                return n
        return 1

    if not 0 < line <= len(lines):
        return None
    token = getattr(error, "token", None)
    if token is None:
        return None
    if token.type == "_INDENT":
        # The indent takes the place of the newline at the end of the line before.
        after = next((n for n in range(line + 1, len(lines) + 1) if code(n)), None)
        if after is None or not code(line):
            return None
        before = first(line)
        return (after, before, True) if width(after) > width(before) else None
    last = _last_token(error)
    if last is None or last.type != "_INDENT" or token.column != len(lead(line)) + 1:
        return None
    if not set(getattr(error, "expected", ())) <= PROSE_ONLY:
        return None
    end = next((n for n in range(line - 1, 0, -1) if code(n)), None)
    if end is None:
        return None
    before = first(end)
    return (line, before, False) if width(line) > width(before) else None


def _model_union(lines: list[str], line: int) -> str | None:
    """The message for a model's `type X: A | B` of kinds, when the error's line is one."""
    text = strip_comment(lines[line - 1]).strip() if 0 < line <= len(lines) else ""
    union = re.match(r"type\s+\w+\s*:\s*(\w+(\s*\|\s*\w+)+)$", text)
    if union is None:
        return None
    return (
        f"`{union.group(1)}` is a union of kinds, which only a contract has: a "
        "model's reference points into one state, so name one entity"
    )


SECTION_ORDER = (
    "sections appear at most once, in this order: evidence, let, requires, "
    "outcomes, citations, ensures, then `when` scopes and one `otherwise:`"
)
LET_FIRST = "`let` comes first in a block, before its other lines"
# For `codes:` inside a block. In a description's block the line parses as an element
# line, so the checker says this where no element kind has the name (vard.interface).
RULE_CODES = (
    "the codes of a description's rules go in `rule codes:`; `codes:` at the "
    "top of a file holds refusal codes, each with its form"
)
WITH_ITEMS = (
    "the items of a `with` stand in parentheses, as in `r with (patch, field: value)`"
)
MIXED_LOGIC = (
    "an expression that mixes `and` and `or` needs parentheses around one of them, "
    "as in `a or (b and c)`"
)
LET_FORMS = "a block holds several `let` lines or one `let:` block, not both"
# A line `story "ID"` or `milestone "MAP/ID"`, where the parse cannot take it.
CITES = re.compile(r'(story|milestone)\s+"(?:[^"\\\n]|\\.)*"')
JOURNEY_CITES = (
    "`story` and `milestone` are lines of a journey: its first lines, `story` before "
    "`milestone`, at most one of each"
)


def _last_token(error: UnexpectedInput) -> Token | None:
    """The token that the parser shifted last before it failed, if one stands on top
    of its stack."""
    parser = getattr(error, "interactive_parser", None)
    stack = parser.parser_state.value_stack if parser is not None else ()
    last = stack[-1] if stack else None
    return last if isinstance(last, Token) else None


def _after_with(error: UnexpectedInput) -> bool:
    """Whether the parser failed on the token after the operator `with`, which takes
    its items in parentheses."""
    last = _last_token(error)
    return last is not None and last.type == "WITH"


def _after_type_word(error: UnexpectedInput) -> str | None:
    """The word of types that the parser read last, when it failed on the token after
    it: a use such as `value: set` names a kind or type that the word stands for."""
    last = _last_token(error)
    if last is None or last.type == "NAME" or last.value not in _TYPE_WORDS:
        return None
    return last.value


def _describe(error: UnexpectedInput, lines: list[str], line: int, code: _Code) -> str:
    """The problem of a parse that failed at line. code holds the Vard text of the
    file's lines, where a retired form's other lines are sought."""

    def same_form(message: str, test: Callable[[_Code, int], bool]) -> str:
        return _same_form(message, code, line, test)

    text = strip_comment(lines[line - 1]).strip() if 0 < line <= len(lines) else ""
    previous = next(
        (
            strip_comment(t).strip()
            for t in reversed(lines[: line - 1])
            if strip_comment(t).strip()
        ),
        "",
    )
    current = lines[line - 1] if 0 < line <= len(lines) else ""
    last = _last_token(error)
    if last is not None and last.type == "PLANNED":
        return AFTER_PLANNED
    if re.match(r'import\s+"', text):
        return same_form(
            'an import names what it adds: write `from "FILE" import NAME`, or '
            '`describe NAME as PARENT from "FILE"` to refine a description',
            _quoted_import,
        )
    if parent := re.match(r"describe\s+(\w+)\s+as\s+(\w+)\s*:?$", text):
        name, base = parent.groups()
        return same_form(
            f"`as {base}` names the file of the parent: write "
            f'`describe {name} as {base} from "FILE"`',
            _parent_without_file,
        )
    if re.match(r"describe\b.*:$", previous) and not current[:1].isspace():
        return (
            "`describe NAME:` opens an indented block; a file's first description "
            "may write `describe NAME` and no colon, with the rest of the file as its body"
        )
    if re.match(r"otherwise\s*=>", previous):
        return "`otherwise => CODE` must be the last line of its section"
    if re.match(r"otherwise\b", text):
        return "`otherwise` must follow the `when` scopes or conditional lines it completes, once"
    if re.match(r"let\s+\w+\s*\(\s*\)", text):
        return "a `let` without parameters takes no parentheses: write `let NAME = ...`"
    if re.match(r"host\s+\w+\s*\(\s*\)", text):
        return "a host value without parameters takes no parentheses: write `host NAME: type`"
    token = getattr(error, "token", None)
    kind = getattr(token, "type", None)
    if _after_with(error):
        return same_form(WITH_ITEMS, _bare_with)
    if word := _after_type_word(error):
        return _type_word(word)
    let_header = kind == "COLON" and re.match(r"let\s*:", text)
    if (kind == "LET" or let_header) and _after_let(lines, line):
        return LET_FORMS
    if kind == "LET" or re.match(
        r"(evidence|requires|outcomes|citations|ensures|when)\b.*:$", text
    ):
        return SECTION_ORDER
    if kind == "COMMA" and re.match(r"on\s+(success|refused)\b", text):
        return "several actions are written as a list, `[a, b]`, or as a block"
    if re.match(r"\w+(\(.*\))?\s+when\s", mask_strings(text)):
        return "outcome lines are written `condition => CODE`; `CODE when condition` is retired"
    if re.fullmatch(r"codes\s*:", text) and lines[line - 1][0].isspace():
        return RULE_CODES
    if re.match(r"rule\s+codes\b", text):
        return (
            "write `rule codes:` directly in a `describe` block, or at the top of a "
            "file that opens with `describe NAME`"
        )
    if re.match(r"rule\b", text):
        if re.fullmatch(r'rule\s+"[^"\n]*"\s*:', text):
            return (
                'a `rule "ID":` block stands under `describe` and holds `>` lines; an '
                'event cites a rule with `rule "ID"`, without a colon, on its first '
                "body line"
            )
        if re.fullmatch(r'rule\s+"[^"\n]*"', text):
            return "rule label must be the first body line"
        return "expected rule followed by a quoted ID"
    # An unexpected indent is reported at the line that it follows, and that line may
    # be a citation in its place.
    if CITES.fullmatch(text) and kind != "_INDENT":
        return JOURNEY_CITES
    if RETIRED.match(mask_strings(text)):
        return "retired statement syntax; use declarative sections"
    if token is not None:
        if token.type == "$END":
            return f"{GENERIC}: unexpected end of fence"
        return f"{GENERIC}: unexpected {token.type} {str(token)!r}"
    char = getattr(error, "char", "?")
    return f"{GENERIC}: unexpected character {char!r}"


def _after_let(lines: list[str], line: int) -> bool:
    """Whether the nearest earlier line at line's indentation is a `let` line."""
    current = lines[line - 1]
    indent = len(current) - len(current.lstrip())
    for text in reversed(lines[: line - 1]):
        bare = strip_comment(text)
        if not bare.strip():
            continue
        depth = len(bare) - len(bare.lstrip())
        if depth < indent:
            return False
        if depth == indent:
            return bool(re.match(r"let\b", bare.strip()))
    return False


def _add(contract: m.Contract, item, file: str) -> None:
    tag, *rest = item

    def unique(table: dict, name: str, line: int, what: str) -> None:
        if name in table:
            raise CompileError(file, line, f"duplicate {what} {name}")

    match tag:
        case "contract":
            header = rest[0]
            if contract.name is not None:
                raise CompileError(file, header.line, "duplicate contract header")
            _contract_header(header, file)
            contract.name, contract.line = header.name, header.line
            contract.actors = [name for name, _, _ in header.actors]
            contract.default_deny = header.default_deny
            contract.missing_citation = header.missing_citation
        case "codes":
            for code in rest[0]:
                unique(contract.codes, code.name, code.line, "code")
                params = tuple(m.Field(p.name, p.type, p.line) for p in code.params)
                rank = len(contract.codes) + 1
                contract.codes[code.name] = m.Code(
                    code.name, code.form, rank, code.line, params
                )
        case "kind" | "union" | "alias":
            decl = rest[0]
            if decl.name in _TYPE_WORDS:
                raise CompileError(file, decl.line, _type_word(decl.name))
            if decl.name == m.ANY_KIND:
                raise CompileError(
                    file,
                    decl.line,
                    f"`{m.ANY_KIND}` names every entity and record kind: "
                    "name the kind otherwise",
                )
            taken = contract.kinds | contract.unions | contract.aliases
            unique(taken, decl.name, decl.line, "kind" if tag == "kind" else "type")
            tables = {
                "kind": contract.kinds,
                "union": contract.unions,
                "alias": contract.aliases,
            }
            tables[tag][decl.name] = decl
        case "events":
            for line in rest[0]:
                group, sigs = line if isinstance(line, tuple) else (None, (line,))
                if group is not None:
                    unique(contract.groups, group.name, group.line, "group")
                    contract.groups[group.name] = group
                for decl in sigs:
                    unique(contract.events, decl.name, decl.line, "event")
                    contract.events[decl.name] = decl
        case "checks" | "judgments":
            table = getattr(contract, tag)
            for decl in rest[0]:
                unique(table, decl.name, decl.line, tag.rstrip("s"))
                table[decl.name] = decl
        case "group":
            decl = rest[0]
            unique(contract.groups, decl.name, decl.line, tag)
            contract.groups[decl.name] = decl
        case "lets":
            for decl in rest[0]:
                unique(contract.defines, decl.name, decl.line, "let")
                contract.defines[decl.name] = decl
        case "block":
            contract.blocks.append(rest[0])
        case "evidence_for":
            contract.evidence_for.append(rest[0])
        case "never":
            contract.nevers.append(rest[0])
        case "report":
            contract.reports.append(rest[0])


def _tagged_as(item: Any, tag: str) -> bool:
    return isinstance(item, tuple) and bool(item) and item[0] == tag


def _shape_notes(item: Any) -> bool:
    return _tagged_as(item, "shape_notes")


def _contract_field(f: _Field) -> m.Field:
    """A contract's field: a name, a type, and `live`. The other parts of a field
    belong to an application model's."""
    if f.planned is not None:
        raise _Fail(f.planned.line, CONTRACT_MARK)
    for used, part in (
        (f.identity, "a field's `identity`"),
        (f.default is not None, "a field's default"),
        (f.where is not None, "a field's refinement"),
        (f.label is not None, "a field's label"),
        (f.notes, "`>` lines"),
    ):
        if used:
            verb = "belong" if part == "`>` lines" else "belongs"
            raise _Fail(f.line, f"{part} {verb} to application models, not contracts")
    return m.Field(f.name, f.type, f.line, live=f.live)


def _contract_fields(lines: list) -> dict[str, m.Field]:
    """The fields of a contract's entity, record, or singleton. `>` lines and groups
    belong to an application model's entity."""
    fields: dict[str, m.Field] = {}
    for line in lines:
        if _shape_notes(line):
            raise _Fail(
                line[1], "`>` lines belong to application models, not contracts"
            )
        if isinstance(line, _Group):
            raise _Fail(
                line.line,
                "a group of fields belongs to application models, not contracts",
            )
        f = _contract_field(line)
        if f.name in fields:
            raise _Fail(f.line, f"duplicate field {f.name}")
        fields[f.name] = f
    return fields


def _contract_kind(entity: _Entity, file: str) -> m.Kind:
    if entity.planned is not None:
        raise CompileError(file, entity.planned.line, CONTRACT_MARK)
    notes = () if entity.notes is None else (("shape_notes", entity.notes),)
    try:
        fields = _contract_fields([*notes, *entity.lines])
    except _Fail as e:
        raise CompileError(file, e.line, e.message) from None
    return m.Kind(entity.name, False, fields, entity.line)


def _app_field(f: _Field) -> m.AppField:
    type_, limit = f.type if isinstance(f.type, tuple) else (f.type, None)
    refinement, refusal = f.where if f.where else (None, None)
    return m.AppField(
        f.name,
        type_,
        f.line,
        None,
        f.default,
        refinement,
        refusal,
        f.label,
        identity=f.identity,
        max_length=limit,
        live=f.live,
        planned=f.planned,
    )


def _reads_as_mark(line: m.UiLine) -> bool:
    """Whether a line inside an element is written as the mark is, `planned "ITEM"`.
    Only the first line under a declared element is the mark, so the line is misplaced."""
    if line.when is not None or len(line.items) != 1 or len(line.items[0]) != 2:
        return False
    word, text = line.items[0]
    named = isinstance(word, m.Path) and word.names == ("planned",)
    return named and isinstance(text, m.Str | m.Template)


def _unmarked(fields: tuple[m.AppField, ...]) -> tuple[m.AppField, ...]:
    """The fields of a struct or of an enum's value, none of which takes the mark."""
    for f in fields:
        if f.planned is not None:
            raise _Fail(f.planned.line, MISPLACED_MARK)
    return fields


def _app_lines(lines: list) -> tuple[tuple[m.AppField, ...], tuple[m.FieldGroup, ...]]:
    """The fields and groups of an application model's entity or struct; a group's
    fields stay the shape's own."""
    fields: list[m.AppField] = []
    groups: list[m.FieldGroup] = []
    for line in lines:
        if isinstance(line, _Group) and not line.fields:
            raise _Fail(line.line, f"group {line.name} declares no fields")
        if isinstance(line, _Group):
            members = tuple((f.name, f.line) for f in line.fields)
            groups.append(m.FieldGroup(line.name, members, line.line))
            fields.extend(replace(_app_field(f), group=line.name) for f in line.fields)
        elif isinstance(line, _Field):
            fields.append(_app_field(line))
    return tuple(fields), tuple(groups)


def _app_entity(entity: _Entity, path: str) -> m.Shape:
    """An application model's entity declares its fields, and its key among them."""
    if entity.empty:
        raise CompileError(
            path,
            entity.line,
            "an entity without fields belongs to contracts, not application models",
        )
    try:
        fields, groups = _app_lines(list(entity.lines))
    except _Fail as e:
        raise CompileError(path, e.line, e.message) from None
    return m.Shape(entity.name, True, fields, groups, entity.line, (), entity.planned)


def _contract_header(header: _Header, file: str) -> None:
    """A contract's header holds the shared lines and `missing citation:`; `>` lines,
    an actor's kind, and `events:` belong to an application model's."""
    if header.notes is not None:
        raise CompileError(
            file, header.notes, "`>` lines belong to application models, not contracts"
        )
    declared: set[str] = set()
    for name, parent, line in header.actors:
        if parent is not None:
            raise CompileError(
                file,
                line,
                f"`{name} is {parent}`: an actor's kind belongs to application "
                "models, not contracts",
            )
        if name in declared:
            raise CompileError(file, line, f"duplicate actor {name}")
        declared.add(name)
    if header.events:
        raise CompileError(
            file,
            header.events[0][1],
            "a header's `events:` line belongs to application models, not contracts; "
            "a contract declares its events in an `events:` block",
        )


def _app_contract(header: _Header, path: str) -> m.AppContract:
    """An application model's contract: the shared lines, `>` lines, an actor's kind,
    and `events:`. `missing citation:` belongs to a contract's header."""
    if header.missing_citation is not None:
        raise CompileError(
            path,
            header.missing_citation.line,
            "`missing citation:` belongs to contracts, not application models",
        )
    return m.AppContract(
        header.name, header.actors, header.default_deny, header.events, header.line
    )


def _aliases(contract: m.Contract, file: str) -> None:
    """Write each alias's type where a type names the alias. An alias of a kind or a
    union becomes a union of kinds, as `type Target: Change | Ticket` is; it stays as
    written wherever a type names it, in another alias's type too."""
    aliases = contract.aliases
    resolved: dict[str, m.Type] = {}

    def use(target: m.Type, written: m.Type, line: int) -> m.Type:
        """The type that a use of an alias writes: the alias's type with the use's marks."""
        if target.is_list and written.is_list:
            raise CompileError(file, line, LIST_OF_LISTS)
        if target.is_list and written.optional:
            raise CompileError(
                file, line, "optional lists are not supported; an absent list is empty"
            )
        is_list = target.is_list or written.is_list
        return replace(target, is_list=is_list, optional=written.optional)

    def unfold(start: str, done: dict[str, m.Type], stop: Collection[str]) -> m.Type:
        """The type alias `start` writes, found by following its chain of aliases to a
        type whose base is no alias or is in `stop`, then adding each use's marks on
        the way back. It loops rather than recurses, so a chain of any length fits
        Python's stack."""
        chain: list[str] = []
        name = start
        while name not in done:
            if name in chain:
                through = "" if chain[-1] == name else f" through {chain[-1]}"
                alias = aliases[name]
                raise CompileError(
                    file, alias.line, f"type {name} refers to itself{through}"
                )
            t = aliases[name].type
            if t.base not in aliases or t.base in stop or t.values:
                done[name] = t
                break
            chain.append(name)
            name = t.base
        for name in reversed(chain):
            alias = aliases[name]
            done[name] = use(done[alias.type.base], alias.type, alias.line)
        return done[start]

    for name in aliases:
        unfold(name, resolved, ())
    for name, t in resolved.items():
        plain = not (t.is_list or t.values)
        if plain and t.base in contract.unions:
            members = contract.unions[t.base].kinds
        elif plain and t.base in contract.kinds:
            members = (t.base,)
        else:
            continue
        contract.unions[name] = m.Union(name, members, aliases[name].line)

    expanded: dict[str, m.Type] = {}
    unions = contract.unions
    written = {n: unfold(n, expanded, unions) for n in aliases if n not in unions}
    if not written:
        return

    def field(f: m.Field) -> m.Field:
        t = None if f.type.values else written.get(f.type.base)
        return f if t is None else replace(f, type=use(t, f.type, f.line))

    def param(name: str, type_name: str, line: int) -> tuple[str, str]:
        t = written.get(type_name)
        if t is None:
            return name, type_name
        if t.is_list:
            raise CompileError(file, line, LIST_PARAM)
        return name, t.base

    for kind in contract.kinds.values():
        kind.fields = {n: field(f) for n, f in kind.fields.items()}
    for name, event in contract.events.items():
        carries = tuple(field(f) for f in event.carries)
        contract.events[name] = replace(event, carries=carries)
    for name, define in contract.defines.items():
        params = tuple(param(p, t, define.line) for p, t in define.params)
        contract.defines[name] = replace(define, params=params)
    for name, code in contract.codes.items():
        contract.codes[name] = replace(code, params=tuple(map(field, code.params)))


def _values(contract: m.Contract, file: str) -> None:
    """Resolve top-level `let` names: a local name may not reuse one, and a `let`
    without parameters is read by its bare name, which becomes a call here."""
    parts = (
        contract.blocks,
        contract.defines,
        contract.evidence_for,
    )
    taken = _taken(contract)
    for define in contract.defines.values():
        if define.name in taken:
            raise CompileError(
                file,
                define.line,
                f"let {define.name} takes the name of {taken[define.name]}",
            )
    for name, line in local_names(parts):
        if name in contract.defines:
            raise CompileError(
                file,
                line,
                f"{name} names a top-level `let`; a local name may not reuse it",
            )
    values = {name for name, d in contract.defines.items() if not d.params}
    if not values:
        return

    def visit(node):
        match node:
            case m.Call(name=name) if name in values:
                raise CompileError(
                    file, node.line, f"`{name}` takes no parameters: write `{name}`"
                )
            case m.Path(names=(head,), marked=True) if head in values:
                raise CompileError(
                    file,
                    node.line,
                    "`?` goes at the end of a path, as in `grant.head?`",
                )
            case m.Path(names=(head,)) if head in values:
                return m.Call(head, (), node.line)
            case m.Path(names=(head, *rest)) if head in values:
                call = m.Call(head, (), node.line)
                return m.Select(call, tuple(rest), node.line, node.marked)
        return None

    contract.blocks = _rewrite(contract.blocks, visit)
    contract.defines = _rewrite(contract.defines, visit)
    contract.evidence_for = _rewrite(contract.evidence_for, visit)


def _taken(contract: m.Contract) -> dict[str, str]:
    """The names a contract's expressions read other than its top-level `let`s,
    each with what it names."""
    taken = {name: "a built-in" for name in m.BUILTINS | m.ATTEMPT_NAMES | {"it"}}
    for kind in contract.kinds.values():
        taken[kind.name] = "a singleton" if kind.is_one else "a kind"
    tables = (
        (contract.unions, "a kind"),
        (contract.aliases, "a type"),
        (contract.events, "an event"),
        (contract.groups, "a group"),
        (contract.checks, "a check"),
        (contract.judgments, "a judgment"),
        (contract.codes, "a code"),
    )
    for table, what in tables:
        taken.update(dict.fromkeys(table, what))
    return taken


def _plain_lists(node: Any, file: str) -> None:
    """Reject a list whose items carry words or `name: value` outside an element's
    slot value, where `[created_at desc]` is the only place words follow an item."""
    match node:
        case m.ListLit(items=items, line=line):
            for item in items:
                if isinstance(item, tuple):
                    raise CompileError(
                        file,
                        line,
                        "a list item here is a value: words and `name: value` follow "
                        "an item only in an element's slot value",
                    )
    if isinstance(node, list | tuple):
        children = list(node)
    elif isinstance(node, dict):
        children = list(node.values())
    elif is_dataclass(node) and not isinstance(node, type):
        children = [getattr(node, f.name) for f in fields(node)]
    else:
        return
    for child in children:
        _plain_lists(child, file)


def _rewrite(node: Any, visit: Callable[[Any], Any]) -> Any:
    """node with each part that visit replaces replaced, outermost first."""
    replaced = visit(node)
    if replaced is not None:
        return replaced
    if isinstance(node, list):
        return [_rewrite(x, visit) for x in node]
    if isinstance(node, tuple):
        return tuple(_rewrite(x, visit) for x in node)
    if isinstance(node, dict):
        return {k: _rewrite(v, visit) for k, v in node.items()}
    if is_dataclass(node) and not isinstance(node, type):
        return replace(
            node,
            **{f.name: _rewrite(getattr(node, f.name), visit) for f in fields(node)},
        )
    return node


def local_names(node) -> list[tuple[str, int]]:
    """The names that node binds locally, with their lines: bindings, evidence,
    block subjects, parameters, and quantified variables."""
    found: list[tuple[str, int]] = []
    match node:
        case (
            m.Binding(name=name, line=line)
            | m.Evidence(name=name, line=line)
            | m.Returned(name=name, line=line)
        ):
            found.append((name, line))
        case m.Target(param=str() as name, line=line):
            found.append((name, line))
        case (
            m.AppDefine(params=params, line=line, param_lines=lines)
            | m.AppEvent(params=params, line=line, param_lines=lines)
        ):
            # A heading may continue over lines, and a parameter stands at its own.
            at = lines if len(lines) == len(params) else (0,) * len(params)
            found.extend((p[0], own or line) for p, own in zip(params, at, strict=True))
        case m.Define(params=params, line=line) | m.UiDecl(params=params, line=line):
            found.extend((name, line) for name, _ in params)
    var = getattr(node, "var", None)
    if isinstance(var, str):
        found.append((var, node.line))
    if isinstance(node, list | tuple):
        children = list(node)
    elif isinstance(node, dict):
        children = list(node.values())
    elif is_dataclass(node) and not isinstance(node, type):
        children = [getattr(node, f.name) for f in fields(node)]
    else:
        children = []
    for child in children:
        found.extend(local_names(child))
    return found
