"""Run the rules of a model's descriptions (vard.rule_tree) over its standard facts
(vard.facts), and report their findings at the elements' lines."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from vard import application, rule_evaluator
from vard.rule_tree import Rule


@dataclass
class Findings:
    """The codes whose rules ran, by description, and the problems that the rules
    and the runner report."""

    ran: dict[str, tuple[str, ...]]
    diagnostics: list[application.Diagnostic]
    codes: set[str] = field(default_factory=set)  # the codes of the findings
    # The codes of the rules that only a project check runs, by description.
    deferred: dict[str, tuple[str, ...]] = field(default_factory=dict)


def check(checker: application._Checker) -> Findings:
    """Run the rules that checker read over the facts it stated; a model without
    rules runs none. A model without elements still runs them, since a line of a
    description outside `all` holds for the model as a whole. A rule of a root of the
    project that names a term of another file of the project waits for a project check."""
    found = _report(checker, [application.rule_run(checker)])
    places = application.brought_places(checker, checker.model.entry)
    for deferral in checker.rules.deferred:
        if deferral.place in places:
            codes = found.deferred.get(deferral.description, ())
            if deferral.code not in codes:
                found.deferred[deferral.description] = (*codes, deferral.code)
    return found


def check_project(checker: application._Checker, files: list[str]) -> Findings:
    """Run the rules that bind any of files, whose checker has read them all, each over
    the elements and events of the files whose specification brings its description.
    The problems of the rules over events count here, since only this reading resolves
    the names of the project's files."""
    found = _report(checker, application.project_rule_runs(checker, files))
    found.diagnostics.extend(
        application.Diagnostic(file, line, message)
        for file, line, message in dict.fromkeys(checker.rules.surfaced)
    )
    found.diagnostics.sort(key=lambda d: (d.file, d.line, d.message))
    return found


def _report(checker: application._Checker, runs: list[application.RuleRun]) -> Findings:
    """The findings of each run of rules, in the order of their places."""
    found = Findings({}, [])
    for bound in runs:
        _run_rules(checker, bound, found)
    found.diagnostics.sort(key=lambda d: (d.file, d.line, d.message))
    return found


def _run_rules(
    checker: application._Checker, bound: application.RuleRun, found: Findings
) -> None:
    rules = bound.rules
    if not rules:
        return
    rows = rule_evaluator.findings(bound.trees, bound.relations)
    for rule in rules:
        codes = found.ran.get(rule.description, ())
        if rule.code not in codes:
            found.ran[rule.description] = (*codes, rule.code)
    by_number = {r.number: r for r in rules}
    for number, element, witness in sorted(rows):
        rule = by_number[number]
        found.codes.add(rule.code)
        file, line = site(rule, element, checker.facts.places)
        message = named(rule, witness, checker.facts.places)
        if rule.message:
            message += f": {rule.message}"
        found.diagnostics.append(
            application.Diagnostic(file, line, message, rule.description, rule.code)
        )


def site(
    rule: Rule, element: int, places: dict[int, tuple[str, int]]
) -> tuple[str, int]:
    """The file and line of a finding: its element's, or the description's for a
    rule of a description that holds for no element (element 0)."""
    return rule.place if element == 0 else places[element]


def named(rule: Rule, witness: str, places: dict[int, tuple[str, int]]) -> str:
    """A finding without its message: the description, the code, and the witness,
    a field or an element shown by its kind and line. A field shows the name its file
    writes, without the number that tells two declarations of that name apart."""
    text = f"{rule.description} {rule.code}"
    if rule.witness_kind is not None:
        text += f" ({rule.witness_kind} at line {places[int(witness)][1]})"
    elif witness:
        text += f" ({re.sub(r'#[0-9]+', '', witness)})"
    return text
