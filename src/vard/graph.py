"""`vard graph`: a project's files, what they declare, and the references between the
declarations that the checker resolves, as a graph that Graphify reads.

The graph has the form that Graphify's extractors return, which is also the form of the
graph that `graphify extract --no-cluster` writes: `nodes` and `edges`. So the commands
of Graphify that take `--graph` read it, and the project needs no change to Graphify.
"""

from __future__ import annotations

import os
from pathlib import Path

from vard import application, project_check
from vard import model as m
from vard import written as w
from vard.project import Project

# Graphify's words for an edge from a file to what it holds, to a file it imports, and
# to a name that an import brings, and for an edge to what a declaration refines.
CONTAINS = "contains"
IMPORTS_FROM = "imports_from"
IMPORTS = "imports"
INHERITS = "inherits"
# Vard's words for the other references between declarations.
GOVERNS = "governs"
WRITES = "writes"
RUNS = "runs"
SENDS = "sends"
PLACES = "places"
TESTS = "tests"
DESCRIBE = "describe"
# The kinds of declaration whose names share the one space of names of a file.
_NAMED = frozenset(
    {
        "type",
        "enum",
        "entity",
        "struct",
        "input",
        "state",
        "let",
        "event",
        "element",
        DESCRIBE,
        "action",
        "host",
    }
)


def graph(project: Project) -> dict:
    """The graph of a project: a node for each listed file, for each file that one of
    them imports, and for each declaration of those files. A file holds its
    declarations, a description holds its entries, and a file points at each file that
    it imports. The other edges are the references that `_References` states. Raises
    `project_check.Unchecked` when a file does not check."""
    files, _ = project_check.checked(project)
    model = project_check.one_model(files, project)
    _, checker = application.analyze(model)
    folder = os.path.realpath(project.folder or ".")
    shown = {path: _shown(path, folder) for path in model.files}
    nodes: list[dict] = []
    edges: list[dict] = []
    drawn: set[str] = set()
    for path in sorted(model.files, key=shown.__getitem__):
        source, file = model.files[path], shown[path]
        # From a folder below the project's, the model holds the root under two paths.
        if file in drawn:
            continue
        drawn.add(file)
        nodes.append(_node(_file_id(file), os.path.basename(path), file, 1))
        for kind, name, label, line, holder in _declarations(source):
            declared = _id(file, kind, name)
            nodes.append(_node(declared, label, file, line))
            held_by = _file_id(file) if holder is None else _id(file, DESCRIBE, holder)
            edges.append(_edge(held_by, declared, CONTAINS, file, line))
        # A file may name a file on several lines, and a graph without parallel edges
        # holds one of them: the first. The lines are not in order, because a parent's
        # file follows the imports.
        named: dict[str, int] = {}
        for imp in source.imports:
            target = shown[imp.target]
            named[target] = min(imp.line, named.get(target, imp.line))
        for target, line in sorted(named.items(), key=lambda found: found[1]):
            edge = _edge(_file_id(file), _file_id(target), IMPORTS_FROM, file, line)
            # Graphify answers a question about imports from the edges of this context
            # alone.
            edges.append({**edge, "context": "import"})
    return {"nodes": nodes, "edges": edges + _References(checker, shown).edges()}


class _References:
    """The references between the declarations of a model that its check resolved. Each
    comes from what the checker holds: the names of imports, the parents of
    descriptions and of specialized elements, the events of contracts, the standard
    facts of events (docs/language-reference.md §9.5), the elements as written
    (vard.written), and the attempts of scenarios. No reference comes from a name that
    an expression or a type writes, because nothing here tells such a name from a
    local name."""

    def __init__(self, checker: application._Checker, shown: dict[str, str]):
        self.checker = checker
        self.files = checker.model.files
        self.shown = shown
        # Each name of a file's one space of names, with its node.
        self.names = {
            path: {
                label: _id(shown[path], kind, name)
                for kind, name, label, _, _ in _declarations(source)
                if kind in _NAMED
            }
            for path, source in self.files.items()
        }
        self.found: list[dict] = []

    def edges(self) -> list[dict]:
        """The references, in the order of their files and lines. A graph without
        parallel edges holds one edge of a relation between two nodes: the first."""
        for path, source in self.files.items():
            self.imports(path, source)
            self.parents(path, source)
            self.contract(path, source)
            self.scenarios(path, source)
        self.events()
        self.elements()
        ordered = sorted(
            self.found,
            key=lambda e: (
                e["source_file"],
                int(e["source_location"][1:]),
                e["relation"],
                e["source"],
                e["target"],
            ),
        )
        first: dict[tuple[str, str, str], dict] = {}
        for edge in ordered:
            first.setdefault((edge["source"], edge["target"], edge["relation"]), edge)
        return list(first.values())

    def add(
        self, source: str, target: str, relation: str, path: str, line: int
    ) -> None:
        edge = _edge(source, target, relation, self.shown[path], line)
        if relation == IMPORTS:
            edge["context"] = "import"
        self.found.append(edge)

    def find(self, name: str, path: str) -> str | None:
        """The node of a name that a file holds, as an import of the name finds it: its
        declaration in the file, or a term that the file's first description takes
        from its chain, at the nearest description that declares it, which is the
        specialization where a file specializes an element (§7.3)."""
        if name in self.names[path]:
            return self.names[path][name]
        blocks = self.files[path].describes
        parent = self.checker.parent_of(path, blocks[0]) if blocks else None
        while parent is not None:
            at, block = parent
            for kind, terms in (
                ("element", block.elements),
                ("action", block.actions),
                ("host", block.hosts),
            ):
                if any(term.name == name for term in terms):
                    return _id(self.shown[at], kind, name)
            parent = self.checker.parent_of(at, block)
        return None

    def named(self, name: str, path: str) -> str:
        found = self.find(name, path)
        if found is None:
            raise LookupError(f"{path}: no declaration of {name}")
        return found

    def imported(self, name: str, path: str) -> str:
        """The node of a name that an import brings from a file: a name that the file
        holds, and otherwise a code of the file, as the checker reads the import."""
        found = self.find(name, path)
        if found is None and any(code.name == name for code in self.files[path].codes):
            return _id(self.shown[path], "code", name)
        return found or self.named(name, path)

    def of(self, name: str, path: str) -> str:
        """The node of the declaration that a name denotes in a file."""
        decl = self.checker.lookup(name, path)
        if decl is None:
            raise LookupError(f"{path}: no declaration of {name}")
        return self.named(decl.obj.name, decl.file)  # type: ignore[attr-defined]

    def imports(self, path: str, source: m.SourceFile) -> None:
        """A file imports each name that an import writes, and each rule. The parser
        writes the file of a parent as an import of the parent, on the line of the
        description; that one is the description's parent, and no import."""
        header = source.describes[0] if source.describes else None
        file = _file_id(self.shown[path])
        for imp in source.imports:
            if (
                header is not None
                and imp.path == header.parent_file
                and imp.line == header.line
            ):
                continue
            for name, line in imp.names:
                self.add(file, self.imported(name, imp.target), IMPORTS, path, line)
            for rule, line in imp.rules:
                self.add(file, self.rule(rule, imp.target), IMPORTS, path, line)

    def rule(self, rule: str, path: str) -> str:
        """The node of a `rule "ID":` of a file's specification."""
        for at, found in self.checker.prose_rules_of(path):
            if found.id == rule:
                return _id(self.shown[at], "rule", rule)
        raise LookupError(f"{path}: no rule {rule}")

    def parents(self, path: str, source: m.SourceFile) -> None:
        """A description inherits its parent, and a specialized element the element of
        its base, which is the description's base or a description that the file
        imports by name (§7.3)."""
        file = self.shown[path]
        for block in source.describes:
            parent = self.checker.parent_of(path, block)
            if parent is not None:
                self.add(
                    _id(file, DESCRIBE, block.name),
                    _id(self.shown[parent[0]], DESCRIBE, parent[1].name),
                    INHERITS,
                    path,
                    block.line,
                )
            for element in block.elements:
                if element.base is None:
                    continue
                base, name = element.base
                held = parent[0] if parent is not None and base == block.base else None
                if held is None:
                    held = next(
                        imp.target
                        for imp in source.imports
                        if any(base == imported for imported, _ in imp.names)
                    )
                self.add(
                    _id(file, "element", element.name),
                    self.named(name, held),
                    INHERITS,
                    path,
                    element.line,
                )

    def contract(self, path: str, source: m.SourceFile) -> None:
        """A contract governs each event that it lists."""
        if source.contract is None:
            return
        contract = _id(self.shown[path], "contract", source.contract.name)
        for name, line in source.contract.events:
            self.add(contract, self.of(name, path), GOVERNS, path, line)

    def scenarios(self, path: str, source: m.SourceFile) -> None:
        """A scenario tests the event that its `when` line attempts."""
        for scenario in source.scenarios:
            attempt = scenario.attempt
            if attempt is not None:
                self.add(
                    _id(self.shown[path], "scenario", scenario.name),
                    self.of(attempt.call.name, path),
                    TESTS,
                    path,
                    attempt.line,
                )

    def events(self) -> None:
        """An event writes each state that its defining lines state, and runs each
        action that its `effects:` names: the standard facts of the event."""
        nodes: dict[str, str] = {}  # the node of each key of the standard facts
        for path, source in self.files.items():
            actions = [a for block in source.describes for a in block.actions]
            for kind, declared in (
                ("state", source.states),
                ("event", source.events),
                ("action", actions),
            ):
                for d in declared:
                    key = self.checker.term_keys.get(id(d))
                    if key is not None:
                        nodes[key] = _id(self.shown[path], kind, d.name)
        facts = self.checker.facts
        for ident, key in facts.event:
            path, line = facts.places[ident]
            for relation, held in (
                (WRITES, facts.event_state),
                (RUNS, facts.event_effect),
            ):
                for event, target in held:
                    if event == ident:
                        self.add(nodes[key], nodes[target], relation, path, line)

    def elements(self) -> None:
        """An element declared at the top of a file sends each event that it or an
        element inside its lines sends, and places each declared element that such an
        element places, or names in a slot marked `reference` or after an action."""
        written = self.checker.written.nodes
        facts = self.checker.facts

        def top(ident: int) -> str:
            node = written[ident]
            while node.parent is not None:
                node = written[node.parent]
            assert node.name is not None
            return self.names[node.file][node.name]

        for node in written.values():
            for values in node.slots.values():
                for value in values:
                    if isinstance(value, w.Sent):
                        for call in _calls(value.word):
                            event = self.of(call.name, node.file)
                            self.add(top(node.id), event, SENDS, node.file, call.line)
        for key, parent in facts.placed | facts.named:
            # An element under a description or an entry is no node, so no reference
            # comes from it or from an element inside it.
            if parent not in written:
                continue
            path, line = facts.places[parent]
            self.add(top(parent), self.names[key[0]][key[1]], PLACES, path, line)


def _calls(word: object) -> list[m.Call]:
    """The calls of what a slot of type `event` holds: a call, or an `if` between two."""
    if isinstance(word, m.Call):
        return [word]
    if isinstance(word, m.If):
        return [*_calls(word.then), *_calls(word.otherwise)]
    return []


def _declarations(
    source: m.SourceFile,
) -> list[tuple[str, str, str, int, str | None]]:
    """Each declaration of a file, in the order of its lines: its kind, its name in its
    id, its label, its line, and the description that holds it, if one does. A check of
    the file reports a second declaration of a name of one kind, so a kind and a name
    identify a declaration of a file that checks. Two names are qualified, because the
    name alone does not: a code of `rule codes:` by its description, which declares its
    own codes, and an element declared at the top of a file by its own kind, which a
    description names, so that `code Thing:` may stand beside a code `Thing`."""
    found: list[tuple[str, str, str, int, str | None]] = []
    for kind, items in (
        ("code", source.codes),
        ("type", source.aliases),
        ("enum", source.enums),
        ("input", source.inputs),
        ("state", source.states),
        ("let", source.defines),
        ("event", source.events),
        ("scenario", source.scenarios),
    ):
        found.extend((kind, d.name, d.name, d.line, None) for d in items)
    found.extend(
        ("entity" if s.is_entity else "struct", s.name, s.name, s.line, None)
        for s in source.shapes
    )
    found.extend(("journey", j.title, j.title, j.line, None) for j in source.journeys)
    found.extend(
        ("element", f"{e.kind}.{e.name}", e.name, e.line, None) for e in source.elements
    )
    if source.contract is not None:
        contract = source.contract
        found.append(("contract", contract.name, contract.name, contract.line, None))
    for block in source.describes:
        found.append((DESCRIBE, block.name, block.name, block.line, None))
        for kind, entries in (
            ("element", block.elements),
            ("action", block.actions),
            ("host", block.hosts),
        ):
            found.extend((kind, d.name, d.name, d.line, block.name) for d in entries)
        found.extend(
            ("rule-code", f"{block.name}.{c.name}", c.name, c.line, block.name)
            for c in block.codes
        )
        found.extend(
            ("rule", r.id, r.id, r.line, block.name) for r in block.prose_rules
        )
    return sorted(found, key=lambda d: d[3])


def _shown(path: str, folder: str) -> str:
    """A file as the graph names it: relative to the project's folder, so that the same
    files give the same graph from whichever folder of the project the command runs."""
    return Path(os.path.relpath(os.path.realpath(path), folder)).as_posix()


def _file_id(file: str) -> str:
    """The id of a file: its path, with `#` written `%23` and `%` written `%25`, so
    that only the id of a declaration holds `#`, after its file."""
    return file.replace("%", "%25").replace("#", "%23")


def _id(file: str, kind: str, name: str) -> str:
    return f"{_file_id(file)}#{kind}.{name}"


def _node(node: str, label: str, file: str, line: int) -> dict:
    return {
        "id": node,
        "label": label,
        "file_type": "code",
        "source_file": file,
        "source_location": f"L{line}",
    }


def _edge(source: str, target: str, relation: str, file: str, line: int) -> dict:
    return {
        "source": source,
        "target": target,
        "relation": relation,
        # Read from the source, as Graphify marks what its extractors read and do not
        # infer.
        "confidence": "EXTRACTED",
        "source_file": file,
        "source_location": f"L{line}",
    }
