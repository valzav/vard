"""The command `vard`: `vard check`, `vard scenarios`, `vard decide`, `vard verify`,
`vard snapshot`, `vard requirements`, and `vard docs`, and the commands that installed
packages add (vard.command)."""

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
    command,
    db_snapshot,
    decide,
    documents,
    grammar,
    model_scenarios,
    notation,
    planned,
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
    req = add_command(
        "requirements",
        help="print a file's requirements: its chain whole, then what it imports, reads, and names",
    )
    req.add_argument("model", help=".vard application model file")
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
        if own == "requirements":
            return _requirements(args.model)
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


if __name__ == "__main__":
    sys.exit(main())
