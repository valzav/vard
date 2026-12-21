"""The command `vard`: `vard check`, `vard scenarios`, `vard decide`, `vard verify`,
`vard snapshot`, `vard drive`, `vard cases`, `vard journeys`, `vard generate`,
`vard compare`, `vard requirements`, `vard graph`, and `vard docs`, and the commands that
installed packages add (vard.command)."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import sys
from pathlib import Path
from typing import Protocol

from vard import (
    application,
    cases,
    command,
    compare,
    db_snapshot,
    decide,
    documents,
    drive,
    engine,
    grammar,
    graph,
    journeys,
    model_scenarios,
    notation,
    planned,
    plugin,
    project,
    project_check,
    requirements,
    rule_scenarios,
    scenarios,
    verify,
)
from vard.check import check, datalog_labels
from vard.parse import CompileError, parse_file
from vard.snapshot import SnapshotError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vard")
    commands = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    # The sources stay out of the parsed arguments, whose names belong to an added
    # command.
    sources: dict[str, str] = {}

    class ReadSource(argparse.Action):
        def __call__(self, _parser, _namespace, values, _option=None) -> None:
            sources.update([values])  # type: ignore[list-item]

    common.add_argument(
        "--source",
        action=ReadSource,
        dest=argparse.SUPPRESS,
        default=argparse.SUPPRESS,
        type=_source,
        metavar="NAME=PATH",
        help="read source NAME from this folder instead of the one that vard.toml gives",
    )

    def add_command(*names: str, **options: object) -> argparse.ArgumentParser:
        return commands.add_parser(*names, parents=[common], **options)  # type: ignore[arg-type]

    chk = add_command(
        "check",
        help="check a contract's names, scopes, and labels, or an application model's names",
    )
    chk.add_argument(
        "contract",
        nargs="?",
        help="Markdown file with contract fences, or a .vard application model file; "
        "without one, the files that [project] of vard.toml lists, with the rules of "
        "descriptions run over them as one model",
    )
    chk.add_argument(
        "--compare",
        metavar="DATALOG",
        help="require every refusal label of this Datalog contract to appear here",
    )
    chk.add_argument(
        "--json",
        action="store_true",
        help="print only the problems, as one JSON array; the other lines go to stderr",
    )
    scen = add_command(
        "scenarios",
        help="run scenarios against a contract or an application model",
    )
    scen.add_argument(
        "contract",
        nargs="?",
        help="a .vard file with scenarios; or, before a Markdown scenario file, a Markdown "
        "file with contract fences or a .vard application model file; without one, the "
        "files with scenarios that [project] of vard.toml lists",
    )
    scen.add_argument(
        "scenarios", nargs="?", help="Markdown file with TOML snapshot fences"
    )
    scen.add_argument(
        "--mutate",
        action="store_true",
        help="also delete each contribution rule and require a scenario to fail",
    )
    scen.add_argument(
        "--json",
        action="store_true",
        help="print the results of the scenarios and the journeys of .vard files as "
        "one JSON object",
    )
    dec = add_command(
        "decide",
        help="decide one attempt: exit 0 admits it, exit 2 refuses it or reports an error",
    )
    dec.add_argument(
        "contract",
        help="Markdown file with contract fences, or a .vard application model file",
    )
    dec.add_argument(
        "snapshot", nargs="?", default="-", help="JSON snapshot file, or - for stdin"
    )
    dec.add_argument(
        "--json", action="store_true", help="also print the decision as JSON on stdout"
    )
    dec.add_argument(
        "--state",
        action="store_true",
        help="decide whether the host may load the snapshot's state, not an attempt",
    )
    ver = add_command(
        "verify",
        help="check one transition of an implementation: exit 0 when it conforms, "
        "1 when it does not, 2 when it could not be checked",
    )
    ver.add_argument("model", help=".vard application model file")
    ver.add_argument(
        "snapshot",
        nargs="?",
        default="-",
        help="JSON snapshot of the transition, or - for stdin",
    )
    ver.add_argument(
        "--json", action="store_true", help="also print the verdict as JSON on stdout"
    )
    snap = add_command(
        "snapshot",
        help="print the snapshot of the state that a host's Postgres or SQLite "
        "database holds",
    )
    snap.add_argument("model", help=".vard application model file")
    snap.add_argument(
        "--map",
        required=True,
        metavar="MAP",
        help="TOML file that gives the query of each state of the model",
    )
    source = snap.add_mutually_exclusive_group()
    source.add_argument(
        "--db",
        default="",
        metavar="CONNINFO",
        help="libpq connection string; empty reads the PG environment variables",
    )
    source.add_argument(
        "--sqlite",
        metavar="FILE",
        help="SQLite database file, opened read-only, in place of Postgres",
    )
    drv = add_command(
        "drive",
        help="run a model's scenarios, and its journeys with a check, against the "
        "project's implementation: exit 0 when each conforms, 1 when one does not, 2 "
        "when one could not be checked",
    )
    drv.add_argument(
        "file",
        nargs="?",
        help="a .vard file with scenarios or journeys; without one, the files with "
        "either that [project] of vard.toml lists",
    )
    drv.add_argument(
        "--cases",
        action="store_true",
        help="run the cases of the project's interface, each through its element, with "
        "the perform command of [drive]",
    )
    cs = add_command(
        "cases",
        help="print the cases that the project's interface and scenarios state",
    )
    cs.add_argument("-o", "--output", help="write the plan here instead of stdout")
    jo = add_command(
        "journeys",
        help="print the plan of each journey of the project against its interface",
    )
    jo.add_argument("-o", "--output", help="write the plan here instead of stdout")
    gen = add_command(
        "generate",
        help="write the files of a plugin's generator for the project",
    )
    gen.add_argument("plugin", help="a plugin that [plugins] of vard.toml names")
    cmp = add_command(
        "compare",
        help="compare an application model with database tables and input schemas",
    )
    cmp.add_argument("model", help=".vard application model file")
    cmp.add_argument(
        "--tables",
        metavar="SNAPSHOT",
        help="Drizzle snapshot JSON, from the meta folder of drizzle-kit's migrations",
    )
    cmp.add_argument(
        "--inputs",
        metavar="SCHEMAS",
        help="JSON object: each module path to the JSON Schemas of its Zod inputs",
    )
    cmp.add_argument(
        "--map",
        required=True,
        metavar="MAPPING",
        help="TOML file that maps the model's entities and inputs to the tables and schemas",
    )
    req = add_command(
        "requirements",
        help="print a file's requirements: its chain whole, then what it imports, reads, and names",
    )
    req.add_argument("model", help=".vard application model file")
    gr = add_command(
        "graph",
        help="print the project's files, what they declare, and the references between "
        "the declarations, as a graph that Graphify reads",
    )
    gr.add_argument("-o", "--output", help="write the graph here instead of stdout")
    add_command(
        "docs",
        help="print the path of each document of the installed Vard, such as the "
        "language reference",
    )
    given = sys.argv[1:] if argv is None else argv
    # argparse passes over one `--` before the command.
    words = given[1:] if given[:1] == ["--"] else given
    asked = words[0] if words else None
    added: command.Command | None = None
    # A command of Vard reads nothing of the other packages: `vard decide` must decide
    # whatever is installed beside it.
    if asked not in commands.choices:
        for name, entries in command.registered().items():
            if name in commands.choices:
                continue
            made = add_command(
                name, help=f"a command of the package {command.packages(entries)}"
            )
            if name == asked:
                try:
                    added = command.load(name, entries)
                except command.CommandError as e:
                    print(f"vard: {e}", file=sys.stderr)
                    return 2
                added.configure(made)
    args = parser.parse_args(given)
    # An added command names its arguments as it likes, `command` too, so only a command
    # of Vard is told by its name.
    own = args.command if added is None else None
    contract: str | None = args.contract if own == "check" else ""
    if contract is None and args.compare:
        chk.error("--compare needs a contract")
    project.use_sources(sources)
    if own == "decide":
        return _decide(args.contract, args.snapshot, args.json, args.state)
    if own == "verify":
        return _verify(args.model, args.snapshot, args.json)
    try:
        if added is not None:
            return added.run(args)
        if own == "check":
            return _check(args.contract, args.compare, args.json)
        if own == "compare":
            return _compare(args.model, args.tables, args.inputs, args.map)
        if own == "requirements":
            return _requirements(args.model)
        if own == "drive":
            return _drive(args.file, args.cases)
        if own == "cases":
            return _cases(args.output)
        if own == "journeys":
            return _journeys(args.output)
        if own == "graph":
            return _graph(args.output)
        if own == "generate":
            return _generate(args.plugin)
        if own == "docs":
            return _docs()
        if own == "snapshot":
            if args.sqlite is not None:
                found = db_snapshot.sqlite_snapshot(args.model, args.map, args.sqlite)
            else:
                found = db_snapshot.snapshot(args.model, args.map, args.db)
            print(json.dumps(found, indent=2, ensure_ascii=False))
            return 0
        if args.scenarios is not None:
            if args.json:
                scen.error(
                    "--json reports the scenarios and the journeys of .vard files"
                )
            return _scenarios(args.contract, args.scenarios, args.mutate)
        if args.mutate:
            scen.error("--mutate needs a Markdown scenario file")
        return _model_scenarios(args.contract, args.json)
    except (
        CompileError,
        scenarios.ScenarioError,
        compare.CompareError,
        SnapshotError,
        grammar.TableError,
    ) as e:
        print(f"vard: {e}", file=sys.stderr)
        return 2


def _source(text: str) -> tuple[str, str]:
    name, equals, path = text.partition("=")
    if not equals or not path or not project.valid_name(name):
        raise argparse.ArgumentTypeError(f"expected NAME=PATH, not {text!r}")
    return name, path


def _decide(contract: str, snapshot: str, as_json: bool, state: bool) -> int:
    """Exit 0 only for an admitted attempt, or with `state` a valid state; every
    refusal and every failure exits 2."""
    try:
        text = sys.stdin.read() if snapshot == "-" else Path(snapshot).read_text()
        decision = decide.decide(contract, text, state)
    # A crash would exit 1, which hosts such as Claude Code do not treat as a block.
    except Exception as e:  # noqa: BLE001 - a failure to decide must refuse, never admit
        decision = decide.Decision("error", error=f"{type(e).__name__}: {e}")
    if as_json:
        print(decision.to_json())
    if not decision.admitted:
        print(f"vard: {decision.message()}", file=sys.stderr)
    return 0 if decision.admitted else 2


def _verify(model: str, snapshot: str, as_json: bool) -> int:
    """Exit 0 when the transition conforms, 1 when it does not, and 2 when it could
    not be checked, so a test tells a wrong implementation from a broken harness."""
    try:
        text = sys.stdin.read() if snapshot == "-" else Path(snapshot).read_text()
        verdict = verify.check(model, text)
    except Exception as e:  # noqa: BLE001 - a check that fails must never pass
        verdict = verify.Verdict("error", error=f"{type(e).__name__}: {e}")
    if as_json:
        print(verdict.to_json())
    print(f"vard: {verdict.message()}", file=sys.stderr)
    return verdict.exit_code


class Report(Protocol):
    """What `vard check` does with the problems of a source and its marks `planned`."""

    def __call__(
        self,
        problems: list[application.Diagnostic],
        marks: list[planned.Mark] | None = None,
    ) -> None: ...


def _check(path: str | None, compare: str | None, as_json: bool) -> int:
    """Print the notation, counts, the marks `planned`, and problems; exit 1 when there
    is any problem. With `--json`, stdout holds one JSON object, with the problems and
    the marks, and every other line goes to stderr as it reads without `--json`."""
    found: list[application.Diagnostic] = []
    marked: list[planned.Mark] = []

    def report(
        problems: list[application.Diagnostic], marks: list[planned.Mark] | None = None
    ) -> None:
        found.extend(problems)
        marked.extend(marks or ())
        if as_json:
            return
        if marks:
            print(f"planned: {len(marks)}")
            for mark in marks:
                print(f"   {mark}")
        print(f"problems: {len(problems)}")
        for problem in problems:
            print(f"   {problem}")

    with (
        contextlib.redirect_stdout(sys.stderr) if as_json else contextlib.nullcontext()
    ):
        _check_source(path, compare, report)
    if as_json:
        result = {
            "problems": [_problem(d) for d in found],
            "planned": [dataclasses.asdict(mark) for mark in marked],
        }
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if found else 0


def _problem(d: application.Diagnostic) -> dict[str, object]:
    """A problem as `vard check --json` prints it. `FILE:LINE: MESSAGE` is its line in
    the text output."""
    item: dict[str, object] = {"file": d.file, "line": d.line, "message": d.message}
    if d.description is not None:
        item["description"] = d.description
        item["code"] = d.code
    return item


def _check_source(path: str | None, compare: str | None, report: Report) -> None:
    print(f"notation: {notation.NOTATION}")
    if path is None:
        return _check_project(report)
    if path.endswith(".vard"):
        return _check_model(path, report)
    try:
        contract = parse_file(path)
    except CompileError as e:
        return report([project_check.diagnostic(e)])
    result = check(contract)
    kinds = contract.kinds.values()
    blocks = contract.blocks
    print(
        f"declared: codes {len(contract.codes)} events {len(contract.events)} "
        f"groups {len(contract.groups)} records {sum(k.is_record for k in kinds)} "
        f"entities {sum(not k.is_record and not k.is_one for k in kinds)} "
        f"checks {len(contract.checks)} judgments {len(contract.judgments)} "
        f"defines {len(contract.defines)}"
    )
    print(
        f"blocks: event {sum(b.kind == 'event' for b in blocks)} "
        f"guard {sum(b.kind == 'guard' for b in blocks)} never {len(contract.nevers)} "
        f"report {len(contract.reports)} "
        f"rule IDs {len(result.rule_ids)}"
    )
    problems = [
        application.Diagnostic(d.file, d.line, d.text) for d in result.diagnostics
    ]
    if compare:
        labels = datalog_labels(compare)
        only_here, only_there = (
            sorted(result.rule_ids - labels),
            sorted(labels - result.rule_ids),
        )
        print(
            f"rule IDs only here: {only_here} only in the Datalog version: {only_there}"
        )
        if only_there:
            message = f"Datalog rule IDs missing here: {only_there}"
            problems.append(application.Diagnostic(path, 1, message))
    report(problems)


def _check_project(report: Report) -> None:
    """Check the files that the current project lists."""
    try:
        found = project_check.check_project(project.listing_project())
    except CompileError as e:
        return report([project_check.diagnostic(e)])
    print(f"files: {', '.join(found.files)}")
    shown = [f"{d} {', '.join(names)}" for d, names in found.ran.items()]
    print(f"rules run: {'; '.join(shown) or 'none'}")
    report(found.problems, found.marks)
    _print_unlowered(found.unlowered)


def _print_unlowered(unlowered: list[project_check.Unlowered] | None) -> None:
    """The events that Vard cannot run yet. This does not change the exit code: the model is
    sound, and its prose and scenarios still say what the event does."""
    if not unlowered:
        return
    print(
        "\nEvents that Vard cannot run yet, at the line that stops each; `vard decide` needs the "
        "admission and `vard verify` the transition:"
    )
    for u in unlowered:
        message = u.error.message.removeprefix(f"event {u.event}: ")
        print(f"   {u.error.file}:{u.error.line}: {u.event}, {u.part}: {message}")


def _check_model(path: str, report: Report) -> None:
    """Check an application model: the file and every file it imports."""
    try:
        checker, diagnostics, found = project_check.check_model(path)
    except CompileError as e:
        return report([project_check.diagnostic(e)])
    model = checker.model
    files = model.files.values()

    def count(name: str) -> int:
        return sum(len(getattr(f, name)) for f in files)

    words = sum(
        len(b.elements) + len(b.actions) + len(b.hosts)
        for f in files
        for b in f.describes
    )
    print(f"files: {', '.join(model.files)}")
    print(
        f"declared: codes {count('codes')} types "
        f"{count('aliases') + count('enums') + count('shapes')} inputs {count('inputs')} "
        f"states {count('states')} defines {count('defines')} events {count('events')} "
        f"described terms {words}"
    )
    shown = [f"{d} {', '.join(names)}" for d, names in found.ran.items()]
    print(f"rules run: {'; '.join(shown) or 'none'}")
    if found.deferred:
        waiting = [f"{d} {', '.join(names)}" for d, names in found.deferred.items()]
        print(f"rules for a project check: {'; '.join(waiting)}")
    report(diagnostics, planned.marks(list(files)))
    if not diagnostics:
        _print_unlowered(project_check.model_unlowered(model))


def _requirements(model: str) -> int:
    """Exit 0 and print the requirements; every failure to read them exits 2."""
    try:
        print(requirements.requirements(model), end="")
    except OSError as e:
        print(f"vard: cannot read {model}: {e.strerror}", file=sys.stderr)
        return 2
    return 0


def _docs() -> int:
    """Exit 0 and print the path of each document, one a line; exit 2 when the
    installation holds none."""
    found = documents.documents()
    if not found:
        print(
            f"vard: the installed package vard holds no documents; {grammar.REPAIR}",
            file=sys.stderr,
        )
        return 2
    for path in found:
        print(path)
    return 0


def _model_scenarios(path: str | None, as_json: bool = False) -> int:
    """Run the scenarios and the journeys of one .vard file, or of the project's listed
    files: exit 0 when every line of a scenario passes and no journey fails, 1 when a
    line or a journey fails, and 2 when a file could not be run. A journey that is not
    run does not change the exit code."""
    run = None
    if path is None:
        run = model_scenarios.run_project(project.listing_project())
        results = run.files
    elif path.endswith(".vard"):
        results = [model_scenarios.run_file(path)]
    else:
        print(f"vard: {path} is not a .vard file; a Markdown file names its source")
        return 2
    passed, failed = model_scenarios.PASSED, model_scenarios.FAILED
    lines = [line for r in results for s in r.scenarios for line in s.lines]
    journeys = [j for r in results for j in r.journeys]
    good = sum(line.status == passed for line in lines)
    if as_json:
        found = _scenarios_json(results, run.unstated if run is not None else None)
        print(json.dumps(found, indent=2, ensure_ascii=False))
    else:
        scenario_count = sum(len(r.scenarios) for r in results)
        marks = {passed: "PASS", failed: "FAIL", model_scenarios.NOT_RUN: "SKIP"}
        for r in results:
            print(r.path)
            for problem in r.problems:
                print(f"   {problem}")
            for s in r.scenarios:
                print(f"{'PASS' if s.ok else 'FAIL'}  {s.name}")
                for line in s.lines:
                    if line.status != passed:
                        print(f"      {r.path}:{line.line}: {line.text}")
                        print(f"          {line.status}: {line.detail}")
            for j in r.journeys:
                print(f"{marks[j.result]}  {j.title}")
                if j.reason:
                    print(f"      {r.path}:{j.line}: not run: {j.reason}")
                for line in j.lines:
                    if line.status != passed:
                        print(f"      {r.path}:{line.line}: {line.text}")
                        print(f"          {line.status}: {line.detail}")
                if j.idle:
                    verb = "takes" if j.idle == 1 else "take"
                    print(
                        f"      {j.idle} of {j.steps} steps {verb} no part in the run"
                    )
        print(
            f"\n{sum(s.ok for r in results for s in r.scenarios)} of {scenario_count} "
            f"scenarios pass; {good} of {len(lines)} lines pass"
        )
        if journeys:
            ran = [j for j in journeys if j.result != model_scenarios.NOT_RUN]
            print(
                f"{sum(j.result == passed for j in ran)} of {len(ran)} journeys pass; "
                f"{len(journeys) - len(ran)} not run"
            )
        if run is not None:
            _print_unstated(run.unstated)
    if any(r.problems for r in results):
        return 2
    if good != len(lines) or any(j.result == failed for j in journeys):
        return 1
    return 0


def _scenarios_json(
    results: list[model_scenarios.FileResult],
    unstated: list[model_scenarios.UnstatedEvent] | None,
) -> dict:
    """The results of the scenarios and the journeys of .vard files, for a program
    (docs/cli.md, `vard scenarios --json`). An entry lists each line that did not pass."""

    def failures(lines) -> list[dict]:
        found = []
        for line in lines:
            if line.status == model_scenarios.PASSED:
                continue
            entry = {"line": line.line, "text": line.text, "status": line.status}
            if line.detail:
                entry["detail"] = line.detail
            if getattr(line, "sites", None):
                entry["sites"] = line.sites
            found.append(entry)
        return found

    scenarios_found = []
    journeys = []
    for r in results:
        for s in r.scenarios:
            scenarios_found.append(
                {
                    "name": s.name,
                    "file": r.path,
                    "line": s.line,
                    "result": model_scenarios.PASSED
                    if s.ok
                    else model_scenarios.FAILED,
                    "lines": failures(s.lines),
                }
            )
        for j in r.journeys:
            entry: dict = {"title": j.title, "file": r.path, "line": j.line}
            if j.story is not None:
                entry["story"] = j.story
            if j.milestone is not None:
                entry["milestone"] = j.milestone
            entry["result"] = j.result
            if j.reason:
                entry["reason"] = j.reason
            else:
                entry["steps"] = j.steps
                entry["no_part"] = j.idle
                entry["lines"] = failures(j.lines)
            journeys.append(entry)
    found: dict = {
        "problems": [problem for r in results for problem in r.problems],
        "scenarios": scenarios_found,
        "journeys": journeys,
    }
    if unstated is not None:
        found["unstated"] = [
            {"file": e.path, "line": e.line, "event": e.name} for e in unstated
        ]
    return found


def _print_unstated(unstated: list[model_scenarios.UnstatedEvent] | None) -> None:
    """The events whose result the run did not check. This does not change the exit code,
    because a project that adopts Vard gradually has events with no scenario."""
    if unstated is None:
        print(
            "\nThe events whose result no scenario states are not listed, because a file "
            "above did not run."
        )
    elif unstated:
        print(
            "\nEvents with `ensures` where no scenario has a `then` line other than "
            "`then admitted`:"
        )
        for event in unstated:
            print(f"   {event.path}:{event.line}: {event.name}")


def _rule_scenarios(source: str, scenario_file: str, mutate: bool) -> int:
    """Rule scenarios: models beside a description file, and the findings of its
    rules on each (vard.rule_scenarios)."""
    prepared = rule_scenarios.suite(source, scenario_file)
    results = rule_scenarios.run_all(prepared)
    width = max(len(r.name) for r in results)
    for r in results:
        expect = ", ".join(r.expect) or "no finding"
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<{width}}  {expect}")
        if not r.ok:
            for problem in r.problems:
                print(f"      {problem}")
            print(f"      found {r.found} at lines {r.sites}")
    passed = sum(r.ok for r in results)
    print(f"\n{passed} of {len(results)} scenarios pass")
    if passed != len(results):
        return 1
    if not mutate:
        return 0
    survivors = rule_scenarios.mutate(prepared)
    groups = rule_scenarios.programs(prepared)
    total = sum(len(rule_scenarios.deletable(group)) for group in groups.values())
    print(f"{total - len(survivors)} of {total} rule deletions detected")
    for line in survivors:
        print(f"      undetected: {line}")
    return 1 if survivors else 0


def _scenarios(contract: str, scenario_file: str, mutate: bool) -> int:
    if rule_scenarios.is_rule_file(scenario_file):
        return _rule_scenarios(contract, scenario_file, mutate)
    suite = scenarios.suite(contract, scenario_file)
    for program in suite.programs.values():
        for note in program.notes:
            print(f"note: {note}")
    results = scenarios.run(suite)
    width = max(len(r.name) for r in results)
    for r in results:
        verdict = f", then {r.transition[0][0]}" if r.transition else ""
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<{width}}  {r.expect}{verdict}")
        if not r.ok:
            for problem in r.problems:
                print(f"      {problem}")
            print(f"      outcome {r.outcome}")
            print(f"      contributions {r.contributions}")
            if r.arguments:
                print(f"      arguments {r.arguments}")
            if r.transition:
                print(f"      transition {r.transition}")
                for site, cause in r.causes.items():
                    print(f"      mismatch at {site}: {cause}")
                print(f"      effects {r.effects}")
            if r.errors:
                print(f"      report errors {r.errors}")
    passed = sum(r.ok for r in results)
    print(f"\n{passed} of {len(results)} scenarios pass")
    if passed != len(results):
        return 1
    if not mutate:
        return 0
    survivors = scenarios.mutate(suite)
    total = sum(len(scenarios.deletable(p)) for p in suite.programs.values())
    print(f"{total - len(survivors)} of {total} rule deletions detected")
    for line in survivors:
        print(f"      undetected: {line}")
    return 1 if survivors else 0


def _compare(
    model_file: str, tables: str | None, inputs: str | None, mapping: str
) -> int:
    """Exit 0 when the tables and schemas match the model, and 1 when they differ."""
    if tables is None and inputs is None:
        raise compare.CompareError("give --tables, --inputs, or both")
    try:
        # The tables and the schemas are those of the built model (§10.6).
        model = planned.model_of(application.load(model_file))
    except OSError as e:
        raise compare.CompareError(f"cannot read {model_file}: {e.strerror}") from e
    report = compare.compare(
        model,
        compare.load_mapping(mapping),
        snapshot=compare.load_json(tables) if tables is not None else None,
        schemas=compare.load_json(inputs) if inputs is not None else None,
    )
    for section in report.sections:
        print(f"{section.subject}: {section.against}")
        for d in section.differences:
            print(f"   {d.name}: {d.message}")
    print(
        f"differences: {len(report.differences)}; "
        f"columns out of scope: {report.out_of_scope}; "
        f"properties out of scope: {report.properties_out_of_scope}"
    )
    return 1 if report.differences else 0


def _cases(output: str | None) -> int:
    """Print the plan of the project's interface cases: exit 2 when a file does not
    check, and otherwise 0, also when the plan lists events or codes without a case."""
    try:
        found = cases.plan(project.listing_project())
    except project_check.Unchecked as e:
        for problem in e.problems:
            print(f"vard: {problem}", file=sys.stderr)
        return 2
    text = json.dumps(found, indent=2, ensure_ascii=False) + "\n"
    if output:
        try:
            Path(output).write_text(text)
        except OSError as e:
            print(f"vard: {output}: {e.strerror}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(text)
    listed = _without_a_case(found["uncovered"])
    if listed:
        print(f"vard: {listed}; `uncovered` gives each reason", file=sys.stderr)
    return 0


def _journeys(output: str | None) -> int:
    """Print the plan of the project's journeys: exit 2 when a file does not check,
    and otherwise 0, also when a step has no way."""
    try:
        found = journeys.plan(project.listing_project())
    except project_check.Unchecked as e:
        for problem in e.problems:
            print(f"vard: {problem}", file=sys.stderr)
        return 2
    text = json.dumps(found, indent=2, ensure_ascii=False) + "\n"
    if output:
        try:
            Path(output).write_text(text)
        except OSError as e:
            print(f"vard: {output}: {e.strerror}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(text)
    steps = [step for journey in found["journeys"] for step in journey["steps"]]
    unserved = sum("unserved" in step for step in steps)
    elsewhere = sum("elsewhere" in step for step in steps)
    if unserved or elsewhere:
        print(
            f"vard: {unserved} of {len(steps)} steps without a way, "
            f"{elsewhere} elsewhere; `unserved` gives each reason",
            file=sys.stderr,
        )
    return 0


def _graph(output: str | None) -> int:
    """Print the graph of the project's files, what they declare, and the references
    between the declarations: exit 2 when a file does not check, and otherwise 0."""
    try:
        found = graph.graph(project.listing_project())
    except project_check.Unchecked as e:
        for problem in e.problems:
            print(f"vard: {problem}", file=sys.stderr)
        return 2
    text = json.dumps(found, indent=2, ensure_ascii=False) + "\n"
    if not output:
        sys.stdout.write(text)
        return 0
    try:
        Path(output).write_text(text)
    except OSError as e:
        print(f"vard: {output}: {e.strerror}", file=sys.stderr)
        return 2
    return 0


def _without_a_case(uncovered: list[dict]) -> str:
    """How many events and codes a plan lists without a case, or an empty text."""
    events = sum("code" not in entry for entry in uncovered)
    codes = len(uncovered) - events
    without = []
    if events == 1:
        without.append("1 event that an element sends has no case")
    elif events:
        without.append(f"{events} events that elements send have no case")
    if codes == 1:
        without.append("1 code has no refused case")
    elif codes:
        without.append(f"{codes} codes have no refused case")
    return ", and ".join(without)


def _generate(name: str) -> int:
    """Write the files of a plugin's generator: exit 2, with no file written, when the
    generator reports a place that it cannot read or map."""
    try:
        made = engine.generate(name)
    except plugin.Problem as e:
        print(f"vard: {e}", file=sys.stderr)
        return 2
    except plugin.Unmapped as e:
        for problem in e.problems:
            print(f"vard: {problem}", file=sys.stderr)
        return 2

    def moved(path: str, kept: str) -> None:
        print(
            f"vard: plugin {name} no longer writes {path}; moved it to {kept}",
            file=sys.stderr,
        )

    try:
        engine.publish(made, moved)
    except engine.Unwritten as e:
        print(f"vard: {e}", file=sys.stderr)
        return 2
    return 0


def _drive(path: str | None, cases_of_interface: bool = False) -> int:
    """Run the scenarios and the journeys with a check of one .vard file, or of the
    project's listed files, against the project's implementation: exit 0 when every
    line passes, is known to fail, or is planned, 1 when one fails or passes
    unexpectedly, and 2 when a file or a line could not be checked. A line of a journey
    is a `does` step of an event, or the heading of a journey that is not run.
    With `--cases`, run the cases of the project's interface in place of the scenarios'
    lines."""
    if cases_of_interface and path is not None:
        print("vard: --cases runs the cases of the project, and takes no file")
        return 2
    if path is not None and not path.endswith(".vard"):
        print(f"vard: {path} is not a .vard file")
        return 2
    run = None
    try:
        if cases_of_interface:
            run = drive.run_cases(project.listing_project())
            results = run.files
        elif path is None:
            results = drive.run_project(project.listing_project())
        else:
            results = [drive.run_file(path)]
    except (CompileError, SnapshotError, grammar.TableError):
        raise  # `main` reports these, with exit 2
    # A crash would exit 1, which says that the implementation and the model differ.
    except Exception as e:  # noqa: BLE001 - a run that fails must never pass
        print(f"vard: could not check: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    passed, failed, not_run = (
        model_scenarios.PASSED,
        model_scenarios.FAILED,
        model_scenarios.NOT_RUN,
    )

    def mark(scenario: drive.ScenarioResult | drive.JourneyResult) -> str:
        """A scenario passes when each of its lines does, and so does a journey.
        Otherwise a line that could not be checked outweighs one that failed or passed
        unexpectedly, which outweighs one that is known to fail, which outweighs one
        that is planned, and a scenario that was not run has none of them."""
        found = {line.status for line in scenario.lines}
        if found == {passed}:
            return "PASS"
        if drive.NOT_CHECKED in found:
            return "ERROR"
        if failed in found or drive.UNEXPECTED in found:
            return "FAIL"
        if drive.KNOWN in found:
            return "KNOWN"
        return "PLAN" if drive.PLANNED in found else "SKIP"

    if run is not None:
        for problem in run.problems:
            print(f"vard: {problem}", file=sys.stderr)
        if run.problems:
            return 2
    for r in results:
        print(r.path)
        for problem in r.problems:
            print(f"   {problem}")
        for s in r.scenarios:
            print(f"{mark(s):<5}  {s.name}")
            for line in s.lines:
                if line.status != passed:
                    if isinstance(line, drive.CaseResult):
                        print(f"      {line.through}")
                    print(f"      {r.path}:{line.line}: {line.text}")
                    print(f"          {line.status}: {line.detail}")
        for j in r.journeys:
            print(f"{mark(j):<5}  {j.title}")
            unpassed = [line for line in j.lines if line.status != passed]
            cited = [
                f'{word} "{text}"'
                for word, text in (("story", j.story), ("milestone", j.milestone))
                if text is not None
            ]
            if unpassed and cited:
                print(f"      {', '.join(cited)}")
            for line in unpassed:
                if isinstance(line, drive.CaseResult) and line.through:
                    print(f"      {line.through}")
                print(f"      {r.path}:{line.line}: {line.text}")
                print(f"          {line.status}: {line.detail}")
    shown = (drive.KNOWN, drive.PLANNED, drive.UNEXPECTED, drive.NOT_CHECKED, not_run)

    def counted(found: list, kind: str, unit: str) -> dict[str, int]:
        """Print how many of these scenarios or journeys pass, and how many of their
        lines have each status; give the count of each status."""
        lines = [line for one in found for line in one.lines]
        count = {
            status: sum(line.status == status for line in lines)
            for status in (passed, failed, *shown)
        }
        summary = (
            f"{sum(mark(one) == 'PASS' for one in found)} of {len(found)} {kind} pass; "
            f"{count[passed]} of {len(lines)} {unit} pass"
        )
        for status in shown:
            if count[status]:
                summary += f"; {count[status]} {status}"
        print(summary)
        return count

    print()
    scenarios_found = [s for r in results for s in r.scenarios]
    journeys = [j for r in results for j in r.journeys]
    counts = []
    # A run that holds journeys and no scenario counts the journeys alone.
    if scenarios_found or not journeys:
        unit = "lines" if run is None else "cases"
        counts.append(counted(scenarios_found, "scenarios", unit))
    if journeys:
        counts.append(counted(journeys, "journeys", "lines"))
    if run is not None:
        _print_unreached(run)
    if any(r.problems for r in results) or any(c[drive.NOT_CHECKED] for c in counts):
        return 2
    return 1 if any(c[failed] or c[drive.UNEXPECTED] for c in counts) else 0


def _print_unreached(run: drive.CasesRun) -> None:
    """What a run of the interface's cases did not reach: the codes that no `refused`
    line reaches through an element, and the plan's events and codes without a case.
    Neither changes the exit code: the project decides by writing a line or not."""
    if run.unreached:
        print("\nCodes that no `refused` line reaches through the element:")
        for entry in run.unreached:
            print(
                f"   {entry.place}: {entry.element}, {entry.slot} {entry.event}: "
                f"{', '.join(entry.codes)}"
            )
    listed = _without_a_case(run.uncovered)
    if listed:
        print(f"\n{listed}; `vard cases` gives each reason")


if __name__ == "__main__":
    sys.exit(main())
