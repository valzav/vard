"""`vard check` over a project: its listed files, each of which must reach a root."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from vard import application, findings, planned, requirements
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.project import PROJECT_FILE, Project
from vard.schema import Schema


class Unchecked(Exception):
    """The project's files do not check: each problem, with its place. places
    holds the file, the line, and the message of each problem."""

    def __init__(self, places: list[tuple[str, int, str]]):
        places = list(dict.fromkeys(places))
        problems = [
            f"{file}:{line}: {message}" if file else message
            for file, line, message in places
        ]
        super().__init__("; ".join(problems))
        self.problems = problems
        self.places = places


@dataclass(frozen=True)
class Unlowered:
    """An event whose admission, or the check of the state after it, does not lower:
    the first construct of the program that stops it."""

    event: str
    part: str  # "admission" or "transition"
    error: CompileError


@dataclass
class ProjectCheck:
    files: list[str]
    ran: dict[str, tuple[str, ...]] = field(default_factory=dict)
    problems: list[application.Diagnostic] = field(default_factory=list)
    # The events that do not lower. None when a file has a problem, because no event of
    # a model that does not check is run.
    unlowered: list[Unlowered] | None = None
    # The marks `planned` of the files that parse.
    marks: list[planned.Mark] = field(default_factory=list)


def check_model(
    path: str,
    project: Project | None = None,
    contracts: dict[str, set[str]] | None = None,
) -> tuple[application._Checker, list[application.Diagnostic], findings.Findings]:
    """Check a file and what it imports, and, when its files hold a mark `planned`,
    the model without the planned declarations. When those checks find no problem, run
    the rules of its descriptions; the findings then say which ran, and which only a
    project check runs."""
    checker, diagnostics = read_model(path, project, contracts)
    found = findings.Findings({}, diagnostics)
    if not diagnostics:
        found = findings.check(checker)
    return checker, found.diagnostics, found


def read_model(
    path: str, project: Project | None, contracts: dict[str, set[str]] | None
) -> tuple[application._Checker, list[application.Diagnostic]]:
    model = application.load(path, project=project)
    load_contracts(model, contracts or {})
    diagnostics, checker = application.analyze(model)
    if not diagnostics:
        diagnostics = planned.problems(checker)
    return checker, diagnostics


def check_project(project: Project) -> ProjectCheck:
    """Check each root and each listed file on its own. When those checks find no
    problem in any file, run the rules of descriptions over the project as one model.
    Report a root with a parent, and a listed file that neither reaches a root through
    `as` nor stands in what `vard requirements` prints for a root, which is L1."""
    roots = project.root_files
    assert roots
    listed, empty = project.listed()
    result = ProjectCheck(sorted({*roots, *listed}))
    toml = os.path.normpath(os.path.join(project.folder or "", PROJECT_FILE))
    problems = [
        application.Diagnostic(toml, 1, f"{pattern} finds no .vard file")
        for pattern in empty
    ]
    missing = [root for root in roots if not os.path.isfile(root)]
    if missing:
        problems += [
            application.Diagnostic(root, 1, "no root file") for root in missing
        ]
        result.problems = problems
        return result
    real = {os.path.realpath(root) for root in roots}
    level_one = _level_one(roots, project, problems)
    contracts = contract_files(result.files, project)
    sound = True
    for path in result.files:
        try:
            checker, diagnostics = read_model(path, project, contracts)
        except CompileError as e:
            problems.append(diagnostic(e))
            sound = False
            continue
        result.marks += planned.marks([checker.model.files[checker.model.entry]])
        problems.extend(diagnostics)
        sound = sound and not diagnostics
        if os.path.realpath(path) in real:
            problems.extend(_root_parent(checker, path))
        elif level_one is not None and os.path.realpath(path) not in level_one:
            problems.extend(_unreached(checker, path, roots))
    if sound:
        found = _run_rules(result.files, project)
        result.ran = found.ran
        problems.extend(found.diagnostics)
    result.problems = list(dict.fromkeys(problems))
    if not result.problems:
        result.unlowered = unlowered(result.files, project, contracts)
    return result


def model_unlowered(model: application.Model) -> list[Unlowered]:
    """The events of the files that a check of one file read that do not lower, each
    read from the file that declares it, as over a project. The project of the file
    checked decides how each file reads its imports, as it did for the check."""
    files = list(model.files)
    return unlowered(files, model.project, contract_files(files, model.project))


def unlowered(
    files: list[str], project: Project, contracts: dict[str, set[str]]
) -> list[Unlowered]:
    """Each event of the files whose admission or transition does not lower, read
    from the file that declares it. `vard decide` runs the admission and `vard verify`
    the transition, so neither can run such an event."""
    found = []
    for path in files:
        model = application.load(path, project=project)
        load_contracts(model, contracts)
        events = model.files[model.entry].events
        if not events:
            continue
        try:
            schema = Schema(model)
        except CompileError as e:
            # A state or a type that does not lower stops every event of the file.
            found.extend(Unlowered(event.name, "admission", e) for event in events)
            continue
        prepared = Prepared(schema)
        for event in events:
            declared = schema.event(event.name)
            for part, transition in (("admission", False), ("transition", True)):
                try:
                    if transition:
                        prepared.transition(*declared)
                    else:
                        prepared.admission(*declared)
                except CompileError as e:
                    found.append(Unlowered(event.name, part, e))
                    break
    return found


def _run_rules(files: list[str], project: Project) -> findings.Findings:
    """Read every file into one model, where an element has one id, and run the rules
    over it. Each file keeps its own names. The checks of the files alone have decided
    the problems, so what this reading reports does not count: two files may give one
    name two label texts, because the names are not one name. The rules of a root
    read the names of every file here (§10.4), so the problems of those that range over
    events, which only this reading can report, do count."""
    model = one_model(files, project)
    model.listed = tuple(files)
    _, checker = application.analyze(model)
    return findings.check_project(checker, files)


def one_model(files: list[str], project: Project) -> application.Model:
    """Every file of a project and what each imports, read into one model."""
    model = application.load(files[0], project=project)
    for path in files[1:]:
        if path not in model.files:
            application.load_beside(model, path)
    return model


def checked(project: Project) -> tuple[list[str], dict[str, application._Checker]]:
    """The files of a project, and the check of each on its own, as `vard check` checks
    it, without the rules of descriptions. A file that does not
    check, and a pattern of `[project]` that finds no file, raise Unchecked: a file
    that is left out would leave what it declares out in silence."""
    roots = project.root_files
    assert roots
    listed, empty = project.listed()
    files = sorted({*roots, *listed})
    toml = os.path.normpath(os.path.join(project.folder or "", PROJECT_FILE))
    problems = [(toml, 1, f"{pattern} finds no .vard file") for pattern in empty]
    missing = [(root, 1, "no root file") for root in roots if not os.path.isfile(root)]
    if missing:
        raise Unchecked([*problems, *missing])
    contracts = contract_files(files, project)
    checkers: dict[str, application._Checker] = {}
    for path in files:
        try:
            checkers[path], diagnostics = read_model(path, project, contracts)
        except CompileError as e:
            problems.append((e.file, e.line, e.message))
            continue
        except OSError as e:
            # The system's own words, which name the file, and no place.
            problems.append(("", 0, str(e)))
            continue
        problems.extend((d.file, d.line, d.message) for d in diagnostics)
    if problems:
        raise Unchecked(problems)
    return files, checkers


def contract_files(files: list[str], project: Project) -> dict[str, set[str]]:
    """For each file with events that a contract in the files lists, the files of those
    contracts. A contract may stand in a file that refines or imports its events, and a
    check that starts from the events' file does not load it. A file that does not load,
    or whose check passes Python's recursion limit, is reported later."""
    found: dict[str, set[str]] = {}
    for path in files:
        try:
            model = application.load(path, project=project)
            _, checker = application.analyze(model)
        except CompileError:
            continue
        holders = {
            id(source.contract): file
            for file, source in model.files.items()
            if source.contract is not None
        }
        for file, source in model.files.items():
            for event in source.events:
                contract = checker.governing.get(id(event))
                if contract is not None:
                    found.setdefault(os.path.realpath(file), set()).add(
                        holders[id(contract)]
                    )
    return found


def load_contracts(model: application.Model, contracts: dict[str, set[str]]) -> None:
    """Add the file of each contract that lists an event of the model, so that the event
    reads its contract's actors and codes, and a second contract on it is reported."""
    missing = True
    while missing:
        missing = False
        for file in list(model.files):
            for holder in sorted(contracts.get(os.path.realpath(file), ())):
                if holder not in model.files:
                    application.load_beside(model, holder)
                    missing = True


def diagnostic(e: CompileError) -> application.Diagnostic:
    """A file that does not load, or a project that does not read, as a problem."""
    return application.Diagnostic(e.file, e.line, e.message)


def _level_one(
    roots: tuple[str, ...], project: Project, problems: list[application.Diagnostic]
) -> set[str] | None:
    """The real paths of the files that the requirements of the roots print. When those
    of a root cannot be read, what the roots reach is not known, so the reason is the
    problem to report and no file counts as outside them."""
    found: set[str] = set()
    for root in roots:
        try:
            found |= requirements.printed_files(root, project)
        except CompileError as e:
            problems.append(diagnostic(e))
            return None
    return found


def _root_parent(
    checker: application._Checker, root: str
) -> list[application.Diagnostic]:
    describes = checker.model.files[root].describes
    if not describes or describes[0].base is None:
        return []
    header = describes[0]
    fix = "a root has none, so import what it needs instead"
    message = f"the root has the parent {header.base}; {fix}"
    return [application.Diagnostic(root, header.line, message)]


def _unreached(
    checker: application._Checker, path: str, roots: tuple[str, ...]
) -> list[application.Diagnostic]:
    chain = checker.chain_files(path)
    reached = {os.path.realpath(file) for file in chain}
    if any(os.path.realpath(root) in reached for root in roots):
        return []
    describes = checker.model.files[path].describes
    line = describes[0].line if describes else 1
    ends = "it has no parent" if len(chain) == 1 else f"its chain ends at {chain[-1]}"
    fix = "write as, or leave the file out of files in [project]"
    if len(roots) == 1:
        message = f"does not reach the root {roots[0]} through as: {ends}; {fix}"
    else:
        named = ", ".join(roots)
        message = f"reaches none of the roots {named} through as: {ends}; {fix}"
    return [application.Diagnostic(path, line, message)]
