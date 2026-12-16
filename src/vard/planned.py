"""The mark `planned "ITEM"` (docs/language-reference.md §10.6): the marks that the files
of a model write, and the built model, which is the model without the declarations that a
mark covers. The implementation meets the built model today, so it must check by itself."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass, replace

from vard import application
from vard import model as m
from vard.parse import CompileError

# What a problem of the built model starts with, before the checker's own message.
NOT_PLANNED = "this line is not planned, and without the planned declarations: "


@dataclass(frozen=True)
class Mark:
    """One mark as a file writes it: its place, the kind and the name of the
    declaration that it stands under, and its roadmap item."""

    file: str
    line: int
    kind: str  # describe, type, enum, entity, field, struct, state, input, let, event, element, rule
    name: str
    item: str

    def __str__(self) -> str:
        name = f'"{self.name}"' if self.kind == "rule" else self.name
        return f"{self.file}:{self.line}: {self.item} {self.kind} {name}"


def header(source: m.SourceFile) -> m.Planned | None:
    """The mark of a file's description, which covers every declaration of the file
    that takes a mark."""
    return source.describes[0].planned if source.describes else None


def declared(source: m.SourceFile) -> Iterator[tuple[str, str, object]]:
    """Each declaration of a file that takes a mark of its own, apart from the file's
    description: its kind, its name, and the declaration."""
    for alias in source.aliases:
        yield "type", alias.name, alias
    for enum in source.enums:
        yield "enum", enum.name, enum
    for shape in source.shapes:
        yield "entity" if shape.is_entity else "struct", shape.name, shape
        if shape.is_entity:
            for f in shape.fields:
                yield "field", f"{shape.name}.{f.name}", f
    for state in source.states:
        yield "state", state.name, state
    for inp in source.inputs:
        yield "input", inp.name, inp
    for define in source.defines:
        yield "let", define.name, define
    for event in source.events:
        yield "event", event.name, event
    for element in source.elements:
        yield "element", element.name, element
    for block in source.describes:
        for rule in block.prose_rules:
            yield "rule", rule.id, rule


def marks(sources: list[m.SourceFile]) -> list[Mark]:
    """The marks of these files as written, by file and line."""
    found: list[Mark] = []
    for source in sources:
        top = header(source)
        if top is not None:
            name = source.describes[0].name
            found.append(Mark(source.path, top.line, "describe", name, top.item))
        for kind, name, written in declared(source):
            mark: m.Planned | None = written.planned  # type: ignore[attr-defined]
            if mark is not None:
                found.append(Mark(source.path, mark.line, kind, name, mark.item))
    return sorted(found, key=lambda mark: (mark.file, mark.line))


def repeated(model: application.Model) -> list[application.Diagnostic]:
    """A mark under a mark names another item: one that repeats the item of the mark
    that already covers its declaration says nothing, so it is a problem."""
    found: list[application.Diagnostic] = []

    def judge(path: str, mark: m.Planned | None, above: m.Planned | None) -> None:
        if mark is not None and above is not None and mark.item == above.item:
            found.append(
                application.Diagnostic(
                    path,
                    mark.line,
                    f'the mark repeats "{mark.item}" of the mark on line {above.line}, '
                    "which covers this declaration; a mark under a mark names another "
                    "item",
                )
            )

    for path, source in model.files.items():
        top = header(source)
        for kind, _, written in declared(source):
            if kind != "field":
                judge(path, written.planned, top)  # type: ignore[attr-defined]
        for shape in source.shapes:
            for f in shape.fields:
                judge(path, f.planned, shape.planned or top)
    return found


def covered(model: application.Model) -> dict[int, m.Planned]:
    """The mark that covers each declaration that a built model leaves out whole, by the
    id of the declaration: its own mark, or else that of its file's description. A
    marked field leaves its entity in the model, so it is not among them."""
    found: dict[int, m.Planned] = {}
    for source in model.files.values():
        top = header(source)
        for kind, _, written in declared(source):
            own: m.Planned | None = written.planned  # type: ignore[attr-defined]
            mark = own or top
            if kind != "field" and mark is not None:
                found[id(written)] = mark
    return found


def built(
    checker: application._Checker,
    item: str | None = None,
    journeys: Collection[int] = (),
) -> application.Model:
    """The model without the declarations that a mark covers: each marked type, enum,
    entity, field, struct, state, input, `let`, event, declared element, and
    `rule "ID":` block, and each such declaration of a file whose description is marked.
    With them go the scenarios of a marked event, its name in `events:` of a contract's
    header, the names of marked declarations in the imports, and the journeys. A file
    that loses its last scenario of an event loses its `given` lines outside the
    scenarios too, which state the state of those scenarios alone. checker has checked
    the whole model, and its names say what each scenario, header, and import names.
    Each file says which scenarios it lost, by name, with the item of the event.

    With item, the model keeps what the marks of that item cover: it is what the
    implementation meets once that item is built, and nothing of another item.

    journeys holds the ids of the journeys that the model keeps, with the `given` lines
    of their files, which each of them states: `built_with_journeys` chooses them."""
    model = checker.model
    gone = {at: mark for at, mark in covered(model).items() if mark.item != item}

    def item_of(name: str, path: str) -> str | None:
        """The item of the marked declaration that a name denotes in a file."""
        decl = checker.lookup(name, path)
        mark = None if decl is None else gone.get(id(decl.obj))
        return None if mark is None else mark.item

    def rule_gone(rule_id: str, target: str) -> bool:
        named = [r for _, r in checker.prose_rules_of(target) if r.id == rule_id]
        return bool(named) and all(id(r) in gone for r in named)

    def imported(source: m.SourceFile, imp: m.Import) -> m.Import:
        other = checker.own[application.imported_path(source, imp)]
        names = tuple(
            (name, line)
            for name, line in imp.names
            if not (name in other.names and id(other.names[name].obj) in gone)
        )
        rules = tuple(
            (rule_id, line)
            for rule_id, line in imp.rules
            if not rule_gone(rule_id, imp.target)
        )
        return replace(imp, names=names, rules=rules)

    def shape(found: m.Shape) -> m.Shape:
        """An entity without its marked fields, and without a group that they empty."""
        fields = tuple(
            f for f in found.fields if f.planned is None or f.planned.item == item
        )
        kept = {f.name for f in fields}
        groups = tuple(
            replace(g, members=tuple(n for n in g.members if n[0] in kept))
            for g in found.groups
            if any(name in kept for name, _ in g.members)
        )
        return replace(found, fields=fields, groups=groups)

    def kept(items: list) -> list:
        return [d for d in items if id(d) not in gone]

    files: dict[str, m.SourceFile] = {}
    for path, source in model.files.items():
        contract = source.contract
        if contract is not None:
            events = tuple(e for e in contract.events if item_of(e[0], path) is None)
            contract = replace(contract, events=events)
        # Another name than `item`: a name bound in a comprehension is the function's.
        left_out = {
            s.name: of
            for s in source.scenarios
            if s.attempt is not None
            and (of := item_of(s.attempt.call.name, path)) is not None
        }
        scenarios = [s for s in source.scenarios if s.name not in left_out]
        staying = [j for j in source.journeys if id(j) in journeys]
        files[path] = replace(
            source,
            imports=[imported(source, imp) for imp in source.imports],
            contract=contract,
            aliases=kept(source.aliases),
            enums=kept(source.enums),
            shapes=[shape(s) for s in kept(source.shapes)],
            states=kept(source.states),
            inputs=kept(source.inputs),
            defines=kept(source.defines),
            events=kept(source.events),
            describes=[
                replace(block, prose_rules=tuple(kept(list(block.prose_rules))))
                for block in source.describes
            ],
            elements=kept(source.elements),
            scenarios=scenarios,
            journeys=staying,
            givens=source.givens
            if staying or any(s.attempt for s in scenarios)
            else [],
            left_out=left_out,
        )
    return replace(model, files=files, built=True)


def decided(checker: application._Checker, name: str) -> tuple[m.AppEvent, str] | None:
    """The event that a program of this name is compiled for (Schema.event), with its
    file: the first event of the name in force, in the order of the files."""
    force = application.in_force(checker)
    for path, source in checker.model.files.items():
        for event in source.events:
            if event.name == name and id(event) in force.events:
                return event, path
    return None


def model_of(model: application.Model, event: str | None = None) -> application.Model:
    """The model that a command holds against the implementation's data: the built
    model, or, for an attempt of an event that only the whole model has, the model of
    that event's item, which the implementation meets once the item is built.

    An attempt names its event in the built model when that model has an event of the
    name in force: the implementation holds that event today, whatever a planned
    declaration reads under the same name. Otherwise the whole model names the event,
    and the model of its item must give the name to that same event; one that gives it
    to no event, or to another one, is an error, so no attempt is decided by the rules
    of an event that it does not name.

    A model without a mark is returned as it is, and so is one that does not check,
    whose reader then reports it. A model whose marks are a problem, as `vard check`
    reports them, is an error."""
    if not marks(list(model.files.values())):
        return model
    diagnostics, checker = application.analyze(model)
    if diagnostics:
        return model
    wrong = problems(checker)
    if wrong:
        raise CompileError(wrong[0].file, wrong[0].line, wrong[0].message)
    without = built(checker)
    if event is None or decided(application.analyze(without)[1], event) is not None:
        return without
    found = decided(checker, event)
    mark = None if found is None else covered(model).get(id(found[0]))
    if found is None or mark is None:
        # No event of the name, or one that only planned declarations read: the
        # built model has none, and its reader says so.
        return without
    chosen, path = found
    of_item = built(checker, mark.item)
    diagnostics, item_checker = application.analyze(of_item)
    in_item = decided(item_checker, event)
    if not diagnostics and (in_item is None or in_item[0] is not chosen):
        raise CompileError(
            path,
            chosen.line,
            f'event {event} is planned for "{mark.item}", and the model of that item '
            "does not give the name to this event: a declaration of another item "
            "reads the event, or the item reads another event of the name",
        )
    return of_item


def built_checker(checker: application._Checker) -> application._Checker:
    """The check of the built model of a model that checks, which is the check itself
    for a model without a mark. `vard check` has found no problem in either."""
    if not marks(list(checker.model.files.values())):
        return checker
    return application.analyze(built(checker))[1]


def built_with_journeys(
    checker: application._Checker,
) -> tuple[application._Checker, dict[int, application.Diagnostic]]:
    """The check of the built model with the journeys of the entry file that a command
    runs against the implementation: each journey with a check
    (docs/language-reference.md §12.3) that reads no planned declaration. For a model
    without a mark, that is the check itself.

    A journey with a check that reads a planned declaration does not check without it,
    so it stays out: the second value gives, by the id of each such journey, the first
    problem of the built model that holds this journey alone. `vard check` has found no
    problem in the built model without its journeys, so each problem of that model
    comes from the journey: from a line of its own, or from a `given` line of the file,
    which every journey of the file states."""
    model = checker.model
    if not marks(list(model.files.values())):
        return checker, {}
    path = model.files[model.entry].path
    running = [j for j in model.files[model.entry].journeys if j.runs]
    out: dict[int, application.Diagnostic] = {}
    for journey in running:
        diagnostics, _ = application.analyze(built(checker, journeys={id(journey)}))
        if diagnostics:
            out[id(journey)] = min(diagnostics, key=lambda d: (d.file != path, d.line))
    staying = {id(j) for j in running} - out.keys()
    return application.analyze(built(checker, journeys=staying))[1], out


def problems(checker: application._Checker) -> list[application.Diagnostic]:
    """What the marks of a model that checks add to its problems: a mark that repeats
    the item above it, and otherwise each problem of the built model, which says that
    a declaration without a mark reads one that a mark covers."""
    model = checker.model
    if not marks(list(model.files.values())):
        return []
    found = repeated(model)
    if found:
        return found
    without = built(checker)
    diagnostics, _ = application.analyze(without)
    # The parser refuses an entity without fields, and the built model is not parsed.
    diagnostics += [
        application.Diagnostic(
            path,
            shape.line,
            f"entity {shape.name} declares no fields; mark the entity in place of "
            "each of its fields",
        )
        for path, source in without.files.items()
        for shape in source.shapes
        if not shape.fields
    ]
    return sorted(
        (replace(d, message=NOT_PLANNED + d.message) for d in diagnostics),
        key=lambda d: (d.file, d.line),
    )
