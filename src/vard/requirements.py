"""`vard requirements`: a file's requirements, as its source writes them.

A file's requirements are its chain, each name that a file of its specification imports
or reads qualified, and each declaration that a type of a printed declaration names, with
what is written under each declaration. This command prints them and judges nothing: `vard
check` judges. A file with problems still prints, unless a parent or an imported name cannot
be found, because the output would then leave out a requirement. A name read qualified that
its description lacks brings nothing: it is no requirement, and `vard check` reports it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from vard import application, planned
from vard import model as m
from vard.interface import Elements
from vard.parse import (
    INSTRUCTION,
    MARK,
    CompileError,
    join_continuations,
    mask_strings,
    strip_comment,
    text_holes,
)
from vard.project import Project, revision

Term = m.Element | m.DescribedAction | m.DescribedHost
Named = (
    Term
    | m.Alias
    | m.Enum
    | m.Shape
    | m.State
    | m.Input
    | m.AppDefine
    | m.AppEvent
    | m.UiDecl
    | m.ModelCode
)

TERM_KINDS = ("element", "action", "host")

# What a description states at its own level, besides its prose and its terms.
ENTRY = re.compile(r"(rule\s+codes\s*:|requires\s*:|on\s+(success|refused)\b)")

QUALIFIED = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\.([A-Za-z_]\w*)")

# `D.x` here names what a specialization specializes, which is no read.
SPECIALIZATION = re.compile(r"\s*element\s+\w+\s+as\s")


@dataclass
class Passage:
    """A declaration of the specification, with what brings it: the files that import
    it, the files that read it qualified, and the declarations whose types name it. For a
    description, `block` is the description, and `prose` says that only a term brings
    it."""

    file: str
    line: int
    name: str
    importers: list[str] = field(default_factory=list)
    readers: list[str] = field(default_factory=list)
    namers: list[str] = field(default_factory=list)
    block: m.Describe | None = None
    prose: bool = False


def requirements(path: str) -> str:
    """The chain's files whole, parent first, then each imported declaration."""
    model = application.load(path)
    chain, passages = _specification(model)
    parts = [
        f"== {file} (chain{_origin(model, file)}{_planned(model, file)})\n"
        + "\n".join(model.files[file].source_lines)
        for file in chain
    ]
    for passage in passages:
        lines = model.files[passage.file].source_lines
        parts.append(
            f"== {passage.file}:{passage.line} {passage.name}"
            f"{' prose' if passage.prose else ''} "
            f"({_sources(passage)}{_origin(model, passage.file)}"
            f"{_planned(model, passage.file, passage.line)})\n"
            + "\n".join(_text(lines, passage))
        )
    return "\n\n".join(part.rstrip() for part in parts) + "\n"


def printed_files(path: str, project: Project) -> set[str]:
    """The real path of each file that the requirements of a file print."""
    chain, passages = _specification(application.load(path, project=project))
    return {os.path.realpath(file) for file in (*chain, *(p.file for p in passages))}


def _specification(model: application.Model) -> tuple[list[str], list[Passage]]:
    """The chain of a model's entry, parent first, and the rest of what it prints. The
    walk reads a description that a file imports with those that its file imports, by
    calls inside one another, so a walk that passes Python's recursion limit is the
    error of a check that passes it, at the entry's first line."""
    checker = application._Checker(model)
    try:
        checker.read_names()
        entry = model.files[model.entry]
        if entry.describes:
            _refined(checker, model.entry, entry.describes[0])
        chain = list(reversed(checker.chain_files(model.entry)))
        return chain, _imported(checker, chain)
    except RecursionError:
        raise application.too_deep(model.entry) from None


def _sources(passage: Passage) -> str:
    """What brings a declaration, for its heading."""
    return "; ".join(
        f"{label} {', '.join(names)}"
        for label, names in (
            ("imported by", passage.importers),
            ("read by", passage.readers),
            ("named by", passage.namers),
        )
        if names
    )


def _text(lines: list[str], passage: Passage) -> list[str]:
    """What a passage prints: a description brought only by a term as prose, one named
    by an import as written with what its level states, and any other declaration as
    written."""
    block = passage.block
    if block is None:
        return written_under(lines, passage.line)
    if passage.prose:
        return prose_under(lines, block)
    text = written_under(lines, passage.line)
    end = passage.line + len(text)
    # `describe NAME` prints its header, and what its level states stands in its body.
    for line in _entry_lines(lines, block):
        if line >= end:
            text = [*text, "", *written_under(lines, line)]
    return text


def _origin(model: application.Model, file: str) -> str:
    """The note in a heading for a file of another project, with what was read."""
    if not model.project.external(file):
        return ""
    return f"; external, {revision(file)}"


def _planned(model: application.Model, file: str, line: int | None = None) -> str:
    """The note in a heading for the mark `planned` of a file's description. Without
    line, the heading is that of the file, which a chain prints whole. With line, it is
    that of a declaration of the file, and the note stands only where the mark covers
    the declaration and stands outside its text: a declaration with a mark of its own
    prints that mark, and a code or a term of a description takes none."""
    source = model.files[file]
    mark = planned.header(source)
    if mark is None:
        return ""
    if line is not None and not any(
        written.line == line and written.planned is None  # type: ignore[attr-defined]
        for kind, _, written in planned.declared(source)
        if kind != "field"
    ):
        return ""
    return f'; planned "{mark.item}"'


def _refined(
    checker: application._Checker, file: str, block: m.Describe
) -> list[tuple[str, m.Describe]]:
    """The description and those it refines, nearest first. A walk that stops short
    would leave out a requirement, so it is an error."""
    walk = [(file, block), *checker.parents_of(file, block)]
    last_file, last = walk[-1]
    if last.base is not None:
        raise CompileError(
            last_file, last.line, f"{last.base} is not a parent of {last.name}"
        )
    return walk


def _imported(checker: application._Checker, chain: list[str]) -> list[Passage]:
    """Each declaration that the specification brings, once, leaving out what the chain's
    files already print. A description named anywhere prints whole, and a term inside
    one that prints whole does not print again."""
    found: dict[tuple[str, int], Passage] = {}

    def add(step: application.ImportStep, at: str, line: int, name: str) -> Passage:
        passage = found.setdefault((at, line), Passage(at, line, name))
        if step.importer not in passage.importers:
            passage.importers.append(step.importer)
        return passage

    held_rules: set[tuple[str, int]] = set()
    named: set[tuple[str, int]] = set()
    for step in checker.import_steps(chain[-1]):
        source = checker.model.files[step.target]
        tops = _top_level(source, step.name)
        if not tops and not step.blocks:
            raise CompileError(
                step.importer, step.line, f"{step.path} declares no {step.name}"
            )
        for line in tops:
            if step.target not in chain:
                add(step, step.target, line, step.name)
        for at, block in step.blocks:
            _refined(checker, at, block)
            held_rules.update((at, rule.line) for rule in block.prose_rules)
            if at in chain:
                continue
            passage = add(step, at, block.line, block.name)
            passage.block = block
            if step.names_description:
                named.add((at, block.line))
            else:
                passage.prose = True
        if not step.names_description:
            for block in source.describes:
                for at, held in reversed(_refined(checker, step.target, block)):
                    for term in (*held.elements, *held.actions, *held.hosts):
                        if term.name == step.name and at not in chain:
                            add(step, at, term.line, step.name)
    for place in named:
        found[place].prose = False
    _bring_read_and_named(checker, chain, found)
    for at, line in named:
        end = line + len(written_under(checker.model.files[at].source_lines, line))
        for place in [p for p in found if p[0] == at and line < p[1] < end]:
            del found[place]
    seen: set[str] = set()
    for step in checker.import_steps(chain[-1]):
        if _names_event(checker, step):
            _walks_found(checker, step.target, seen)
    for imported in checker.rule_imports(chain[-1]):
        _walks_found(checker, imported.target, seen)
        rules = checker.prose_rules_of(imported.target)
        if not any(rule.id == imported.id for _, rule in rules):
            raise CompileError(
                imported.importer,
                imported.line,
                f'{imported.path} has no rule "{imported.id}"',
            )
    for importer, at, rule in checker.named_rules(chain[-1]):
        if at not in chain and (at, rule.line) not in held_rules:
            passage = found.setdefault(
                (at, rule.line), Passage(at, rule.line, f'rule "{rule.id}"')
            )
            if importer not in passage.importers:
                passage.importers.append(importer)
    return list(found.values())


def _bring_read_and_named(
    checker: application._Checker,
    chain: list[str],
    found: dict[tuple[str, int], Passage],
) -> None:
    """Add what a file of the specification reads qualified, and each declaration that a
    type of a printed declaration names, however far those types lead."""
    homes = _homes(checker)
    # Each declaration to walk: the file that declares it, the description that named it,
    # and the file that reads it. A specialization applies as `vard check` applies it to a
    # line of that file.
    todo: list[tuple[Named, str, str | None, str]] = []
    steps = checker.import_steps(chain[-1])
    for step in steps:
        if step.names_description:
            for at, block in step.blocks:
                if at not in chain:
                    todo.extend(
                        (term, at, None, at)
                        for term in _terms_printed(checker, at, block)
                    )
        else:
            # An import supplies a declaration, else a code of that name: a local
            # declaration in the other namespace does not hide it.
            supplied = checker.own[step.target]
            decl = checker.lookup(step.name, step.importer)
            if step.name in supplied.names:
                if decl is not None and decl.kind != "block":
                    todo.append((decl.obj, decl.file, None, step.importer))  # type: ignore[arg-type]
            elif step.name in supplied.codes:
                todo.append(
                    (supplied.codes[step.name], step.target, None, step.importer)
                )
    files = [*chain, *(at for step in steps for at, _ in step.blocks)]
    for file in dict.fromkeys(files):
        for head, name in _qualified_reads(checker, file):
            decl = checker.lookup(f"{head}.{name}", file)
            if decl is None:
                # A field of a local name that the description shares, or a name that
                # the description lacks, which `vard check` reports: either reads nothing
                # of the description.
                continue
            declared: Named = decl.obj  # type: ignore[assignment]
            if decl.kind in TERM_KINDS:
                todo.append((declared, decl.file, head, file))
                places = [(homes[id(w)], w) for w in _lineage(checker, declared)]
            else:
                todo.append((declared, decl.file, None, file))
                places = [(decl.file, declared)]
            for at, held in places:
                if at not in chain:
                    passage = found.setdefault(
                        (at, held.line), Passage(at, held.line, name)
                    )
                    if file not in passage.readers:
                        passage.readers.append(file)
    elements = Elements(checker)
    walked: set[tuple[int, str | None, str]] = set()
    while todo:
        written, file, via, reader = todo.pop()
        if (id(written), via, reader) in walked:
            continue
        walked.add((id(written), via, reader))
        checker.scope = checker.scopes[reader]
        # What this declaration specializes is its own text, and another declaration may
        # share its name, so places decide. A term copied into a child keeps its place.
        own = {(homes.get(id(w), file), w.line) for w in _lineage(checker, written)}
        for named, at, next_via in _named_by(checker, elements, written, file, via):
            todo.append((named, at, next_via, reader))
            for declared in _lineage(checker, named):
                home = homes.get(id(declared), at)
                if home in chain or (home, declared.line) in own:
                    continue
                passage = found.setdefault(
                    (home, declared.line), Passage(home, declared.line, declared.name)
                )
                if written.name not in passage.namers:
                    passage.namers.append(written.name)


def _terms_printed(
    checker: application._Checker, file: str, block: m.Describe
) -> list[Term]:
    """The terms that a description prints: those it holds in its block. A file's header
    prints none of its body."""
    lines = checker.model.files[file].source_lines
    end = block.line + len(written_under(lines, block.line))
    terms = (*block.elements, *block.actions, *block.hosts)
    return [term for term in terms if block.line < term.line < end]


def _homes(checker: application._Checker) -> dict[int, str]:
    """The file that declares each term, by the id of the term. An inherited element
    stands in the file that wrote it, and a specialization in its own."""
    homes: dict[int, str] = {}
    for path, source in checker.model.files.items():
        for block in source.describes:
            own = {element.name for element in block.elements}
            for term in (*block.elements, *block.actions, *block.hosts):
                homes[id(term)] = path
            for element in checker.words.get(id(block), block).elements:
                if element.name in own:
                    homes[id(element)] = path
    return homes


def _lineage(checker: application._Checker, named: Named) -> list[Named]:
    """A declaration with what it specializes, the base first: a child takes what its base
    writes. Only an element specializes."""
    found = [named]
    while (base := checker.specializes.get(id(found[-1]))) is not None:
        found.append(base)
    return found[::-1]


def _named_by(
    checker: application._Checker,
    elements: Elements,
    named: Named,
    file: str,
    via: str | None,
) -> Iterator[tuple[Named, str, str | None]]:
    """Each declaration that a type of this one names, with its file and the description
    that names it. A type's name resolves in the file that wrote the type."""
    for declared in _lineage(checker, named):
        for written in _types_of(declared, file):
            kinds = elements.kinds(written, via)
            for leaf in _leaves(written):
                decl = _type_decl(checker, leaf)
                if decl is None:
                    continue
                if kinds and kinds.implicit is not None and decl.obj is kinds.bases[0]:
                    yield kinds.implicit, decl.file, kinds.via
                else:
                    yield decl.obj, decl.file, None  # type: ignore[misc]


def _type_decl(
    checker: application._Checker, leaf: m.TypeRef
) -> application.Decl | None:
    """The declaration of a named type in the specification. `Shape.group` and `Enum.value`
    name their owner. A name that nothing declares is for `vard check` to report; a name of
    the core stands in no file that prints."""
    decl = checker.lookup(leaf.name, leaf.file)
    if decl is None and "." in leaf.name:
        decl = checker.lookup(leaf.name.split(".")[0], leaf.file)
    if decl is None or decl.kind == "block" or decl.file not in checker.model.files:
        return None
    return decl


def _types_of(named: Named, file: str) -> list[m.TypeRef]:
    """The types a declaration writes. An input's source is a name, in the input's file.
    A `let`, an event, an element, an action, or a host may take parameters."""
    match named:
        case m.Alias(type=t) | m.State(type=t):
            return [t]
        case m.Shape(fields=fields):
            return [f.type for f in fields]
        case m.Enum(values=values):
            shapes = [v.shape for v in values if v.shape is not None]
            return [f.type for shape in shapes for f in shape.fields]
        case m.Input(source=source, line=line):
            return [m.TypeRef(source, line, file=file)]
        case m.AppEvent(params=params, returns=returns):
            return [*(t for _, t in params), *(r.type for r in returns)]
        case m.Element(slots=slots):
            return [slot.type for slot in slots]
        case m.DescribedHost(params=params, type=t):
            return [*(p for _, p in params or ()), t]
        case m.AppDefine(params=params) | m.UiDecl(params=params):
            return [t for _, t in params]
        case m.DescribedAction(params=params):
            return [t for _, t in params or ()]
        case m.ModelCode(params=params):
            return [t for _, t in params]
    return []


def _leaves(written: m.TypeRef) -> Iterator[m.TypeRef]:
    """The named types inside a type, through `list`, `name`, and `or`. `item of SLOT`
    and a quoted description name no type."""
    if written.description is not None or written.slot is not None:
        return
    if written.options:
        for option in written.options:
            yield from _leaves(option)
    elif written.item is not None:
        yield from _leaves(written.item)
    else:
        yield written


def _qualified_reads(
    checker: application._Checker, file: str
) -> Iterator[tuple[str, str]]:
    """Each `D.x` that a file writes, where D is a description the file can name. Prose
    and comments read nothing, and an insertion in a quoted text does."""
    heads = checker.scopes[file].namespaces
    source = checker.model.files[file]
    # `breaks STATE.NAME` reads the state: `Data.items` of `Data.items.NAME`, and
    # nothing of a description where the state has the name of one.
    breaks = {b.line: b.state for event in source.events for b in event.breaks}
    joined, _ = join_continuations(source.source_lines)
    for number, text in enumerate(joined, 1):
        if number in breaks:
            head, _, rest = breaks[number].partition(".")
            if rest and head in heads:
                yield head, rest
            continue
        if (
            INSTRUCTION.match(text)
            or re.match(r"\s*from\s+\"", text)
            or SPECIALIZATION.match(text)
        ):
            continue
        for piece in _code_in(strip_comment(text)):
            for match in QUALIFIED.finditer(piece):
                if match[1] in heads:
                    yield match[1], match[2]


def _code_in(text: str) -> Iterator[str]:
    """The code of a line: what stands outside its quoted texts, and each `{EXPR}` hole
    inside them, with the holes of a text that a hole quotes."""
    yield mask_strings(text)
    for quoted in re.findall(r'"(?:[^"\\\n]|\\.)*"', text):
        for hole in text_holes(quoted):
            yield from _code_in(hole)


def _names_event(checker: application._Checker, step: application.ImportStep) -> bool:
    return any(e.name == step.name for e in checker.model.files[step.target].events)


def _walks_found(checker: application._Checker, file: str, seen: set[str]) -> None:
    """A rule that an import names resolves in the specification of the imported file,
    so each walk up in that specification must reach the top, at any depth."""
    if file in seen:
        return
    seen.add(file)
    for block in checker.model.files[file].describes[:1]:
        _refined(checker, file, block)
    steps, rules = checker.import_walk(file)
    for step in steps:
        for at, block in step.blocks:
            _refined(checker, at, block)
        if _names_event(checker, step):
            _walks_found(checker, step.target, seen)
    for imported in rules:
        _walks_found(checker, imported.target, seen)


def _top_level(source: m.SourceFile, name: str) -> list[int]:
    return [
        item.line
        for items in (
            source.aliases,
            source.enums,
            source.shapes,
            source.states,
            source.inputs,
            source.defines,
            source.events,
            source.elements,
            source.codes,
        )
        for item in items
        if item.name == name
    ]


def written_under(lines: list[str], line: int) -> list[str]:
    """The declaration on 1-based `line` and the more indented lines under it. A comment
    or a blank line stays when more of the declaration follows it."""
    joined, _ = join_continuations(lines)
    indent = _indent(lines[line - 1])
    end = line
    for at in range(line, len(lines)):
        code = strip_comment(joined[at])
        if not code.strip():
            if lines[at].strip() and not joined[at]:  # continues the line before it
                end = at + 1
            continue
        if _indent(code) <= indent:
            break
        end = at + 1
    return lines[line - 1 : end]


def _entry_lines(lines: list[str], block: m.Describe) -> list[int]:
    """The lines of what a description states at its own level: `rule codes:`, `requires:`,
    `on success:`, and `on refused:`. A `describe NAME:` holds them indented, and for
    `describe NAME` they stand in the file's body, without indent."""
    joined, _ = join_continuations(lines)
    if strip_comment(joined[block.line - 1]).rstrip().endswith(":"):
        start = block.line
        end = block.line - 1 + len(written_under(lines, block.line))
        codes = [strip_comment(joined[at]) for at in range(start, end)]
        indent = min((_indent(c) for c in codes if c.strip()), default=0)
    else:
        start, end, indent = block.line, len(lines), 0
    found = []
    for at in range(start, end):
        code = strip_comment(joined[at])
        if code.strip() and _indent(code) == indent and ENTRY.match(code.strip()):
            found.append(at + 1)
    return found


def prose_under(lines: list[str], block: m.Describe) -> list[str]:
    """A description's line, its `>` lines, its `rule "ID":` blocks, the element under it,
    and what it states at its own level, without its terms: what a term brings from the
    description that holds it."""
    last = block.line
    for at in range(block.line, len(lines)):
        code = strip_comment(lines[at]).strip()
        # The mark `planned` stands on one line, before the `>` lines.
        if code.startswith(">") or MARK.match(code):
            last = at + 1
        elif code:
            break
    text = [
        line
        for line in lines[block.line - 1 : last]
        if not line.strip().startswith("#")
    ]
    rules = [rule.line for rule in block.prose_rules]
    served = [line.line for line in block.served]
    for line in sorted({*rules, *served, *_entry_lines(lines, block)}):
        text += ["", *written_under(lines, line)]
    return text


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip())
