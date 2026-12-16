"""Run rule scenarios: models that keep or break the rules of descriptions.

A rule scenario file is Markdown. A ```vard fence whose first line is `# base: NAME`
is a base model, written in Vard; another ```vard fence is an example, which the
runner skips. Any ```toml fence is a scenario:

    name = "..."              what the scenario shows
    note = "..."              optional: why it is there
    base = "NAME"             the model to start from
    replace = { "a" = "b" }   optional: replace text that occurs once in the base
    expect = ["D CODE (w)"]   exactly these findings, each the description, the code,
                              and the witness, if any; [] for none
    sites = [9]               optional: exactly these lines of the model report them

The model is checked as the file `scenario.vard` beside the source file, a
description file, so that its imports read the files beside it, or as
`scenario-2.vard` and so on when a file of that name exists there. The checks of
`vard check` must find no problem in it. Its rules then run over its facts, as
`vard check` runs them (vard.findings).

`mutate` takes out in turn each rule of the descriptions (vard.rule_tree), and runs
the scenarios whose model has the same rules. A deletion that no scenario detects
shows a rule whose effect the file does not check.
"""

from __future__ import annotations

import dataclasses
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from vard import application, rule_evaluator, toml_reader
from vard.findings import named, site
from vard.parse import CompileError
from vard.rule_tree import Rule, RuleTree
from vard.scenarios import ScenarioError

FENCE = re.compile(r"^```(vard|toml)[ \t]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
KEYS = {"name", "note", "base", "replace", "expect", "sites"}
ENTRY = "scenario.vard"


def is_rule_file(path: str) -> bool:
    """Whether a scenario file holds rule scenarios: a base is a Vard model."""
    try:
        text = Path(path).read_text()
    except OSError as e:
        raise CompileError(path, 1, f"cannot read the file: {e.strerror}") from None
    fences = FENCE.findall(text)
    return any(kind == "vard" and _base(body) is not None for kind, body in fences)


def _base(body: str) -> str | None:
    """The name of the base that a ```vard fence holds, or None for an example."""
    first = body.split("\n", 1)[0]
    return first.split(":", 1)[1].strip() if first.startswith("# base:") else None


@dataclass
class Prepared:
    """A scenario's model, checked: the trees of its rules, its facts, and its rules by
    number; or the problems that keep it from running."""

    scenario: dict
    entry: str = ""
    trees: list[RuleTree] = field(default_factory=list)
    relations: dict[str, list[tuple]] = field(default_factory=dict)
    rules: dict[int, Rule] = field(default_factory=dict)
    places: dict[int, tuple[str, int]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


@dataclass
class Result:
    name: str
    ok: bool
    expect: list[str]
    found: list[str] = field(default_factory=list)
    sites: list[int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def load(path: str) -> tuple[dict[str, str], list[dict]]:
    bases: dict[str, str] = {}
    scenarios: list[dict] = []
    for kind, body in FENCE.findall(Path(path).read_text()):
        if kind == "vard":
            name = _base(body)
            if name is not None:
                bases[name] = body
            continue
        try:
            data = toml_reader.loads(body)
        except ValueError as e:
            raise ScenarioError(f"{path}: invalid TOML fence: {e}") from None
        for key in ("name", "base", "expect"):
            if key not in data:
                raise ScenarioError(
                    f"{path}: scenario {data.get('name', '?')!r} lacks {key}"
                )
        unknown = sorted(set(data) - KEYS)
        if unknown:
            raise ScenarioError(f"{path}: scenario {data['name']!r} has {unknown}")
        scenarios.append(data)
    if not bases or not scenarios:
        raise ScenarioError(f"{path}: needs at least one base and one scenario")
    return bases, scenarios


def prepare(source: str, bases: dict[str, str], sc: dict) -> Prepared:
    """Check a scenario's model beside the source file."""
    prepared = Prepared(sc)
    text = bases.get(sc["base"])
    if text is None:
        prepared.problems.append(f"no base {sc['base']!r}")
        return prepared
    for old, new in sc.get("replace", {}).items():
        if text.count(old) != 1:
            prepared.problems.append(
                f"replace: {old!r} occurs {text.count(old)} times in the base, not once"
            )
            return prepared
        text = text.replace(old, new)
    entry = _entry(source)
    prepared.entry = entry
    try:
        model = application.load(entry, text)
        diagnostics, checker = application.analyze(model)
    except CompileError as e:
        prepared.problems.append(str(e))
        return prepared
    if diagnostics:
        prepared.problems.extend(str(d) for d in diagnostics)
        return prepared
    bound = application.rule_run(checker)
    prepared.trees = bound.trees
    prepared.relations = bound.relations
    prepared.rules = {r.number: r for r in bound.rules}
    prepared.places = bound.places
    return prepared


def _entry(source: str) -> str:
    """A file name beside source that no file has, so that no import reaches it."""
    folder = os.path.dirname(source)
    entry, count = os.path.join(folder, ENTRY), 1
    while os.path.exists(entry):
        count += 1
        entry = os.path.join(folder, f"scenario-{count}.vard")
    return os.path.normpath(entry)


def suite(source: str, path: str) -> list[Prepared]:
    """Check each scenario's model in turn."""
    bases, scenarios = load(path)
    return [prepare(source, bases, sc) for sc in scenarios]


def evaluate(p: Prepared, without: int | None = None) -> Result:
    """Find where a scenario's rules do not hold over its facts; with `without`, once the rule of that number is taken out."""
    sc = p.scenario
    result = Result(sc["name"], False, list(sc["expect"]), problems=list(p.problems))
    if result.problems:
        return result
    rows = rule_evaluator.findings(p.trees, p.relations, without)
    for number, element, witness in sorted(rows):
        rule = p.rules[number]
        result.found.append(named(rule, witness, p.places))
        file, line = site(rule, element, p.places)
        if file == p.entry:
            result.sites.append(line)
    result.found.sort()
    result.sites = sorted(set(result.sites))
    if result.found != sorted(result.expect):
        result.problems.append(f"expected {sorted(result.expect)}")
    if "sites" in sc and result.sites != sorted(sc["sites"]):
        result.problems.append(
            f"expected sites {sorted(sc['sites'])}, not {result.sites}"
        )
    result.ok = not result.problems
    return result


def run_all(prepared: list[Prepared]) -> list[Result]:
    """Evaluate every scenario; the results keep the file's order."""
    return [evaluate(p) for p in prepared]


def stated(p: Prepared) -> tuple:
    """What the rules of a scenario say, whatever line states them: two scenarios whose rules say the same are run as one group, and a mutation takes a rule out of all of them."""
    return tuple(
        (
            # The rule without its line and the place of its description: its number, its description, its code, and what a finding shows.
            dataclasses.replace(tree.rule, line=0, place=("", 0)),
            *(_said(getattr(tree, f.name)) for f in dataclasses.fields(tree)[1:]),
        )
        for tree in p.trees
    )


def _said(value: object) -> object:
    """A part of a tree with the kind of each node, so that `and` and `or` of the same conditions say two things."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = dataclasses.fields(value)
        return (type(value).__name__, *(_said(getattr(value, f.name)) for f in fields))
    if isinstance(value, tuple):
        return tuple(_said(item) for item in value)
    return value


def programs(prepared: list[Prepared]) -> dict[tuple, list[Prepared]]:
    """The scenarios that can run, by what their rules say."""
    groups: dict[tuple, list[Prepared]] = {}
    for p in prepared:
        if not p.problems:
            groups.setdefault(stated(p), []).append(p)
    return groups


def deletable(group: list[Prepared]) -> list[int]:
    """What a mutation run takes out of the rules of a group, one at a time: each rule, by its number."""
    return sorted({number for p in group for number in p.rules})


def mutate(prepared: list[Prepared]) -> list[str]:
    """Return the rules that no scenario detects: every scenario of the rule's group passes without the rule."""
    groups = list(programs(prepared).values())

    found = []
    for group in groups:
        for number in deletable(group):
            if all(evaluate(p, number).ok for p in group):
                rule = group[0].rules[number]
                # The file of the rule's description, which a scenario may import.
                found.append(
                    f"{rule.place[0]}:{rule.line}: {rule.description} {rule.code}"
                )
    return found
