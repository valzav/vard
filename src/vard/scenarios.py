"""Run Markdown scenario files: fact snapshots with expected admission outcomes.
`scenario` declarations in `.vard` files run through vard.model_scenarios.

A scenario file is Markdown. A ```toml fence whose first line is `# base: NAME`
is a complete snapshot (see vard.snapshot). Any other ```toml fence is a scenario
that copies a base and changes it:

    name = "..."              what the scenario shows
    note = "..."              optional: why the outcome differs from an earlier version
    base = "NAME"             the snapshot to start from
    expect = "admitted"       or a code: every selected outcome row carries it;
                              or "error": an evaluation error (an application model);
                              or "report ok", or "report " and one report error
    rule = "LAND-MERGE-01"    optional: a selected outcome row has this rule label
    sites = [12, 40]          optional: exactly these contract lines report it
    contributions = [...]     optional codes that must also contribute
    witnesses = [...]         optional values that must appear as counterexamples
    arguments = ["c(\"x\", 3)"] optional: exactly these arguments of the reported code,
                              one reference for each reporting line whose code has
                              parameters; an entity or a record is its identity, and
                              an optional parameter without a value reads absent
    set = { "ID.field" = v }  replace field values
    unset = ["ID.field"]      remove fields
    judge = [[id, j]]         add judgments
    unjudge = [[id, j]]       remove judgments
    attempt = { ... }         replace attempt fields
    journal = [...]           replace the journal
    append = [...]            add journal entries after the new records
    passed = [[id, check]]    replace the passed checks
    remove = ["ID"]           remove instances; a removed record leaves the journal
    report = { ... }          replace report fields
    [Kind.ID]                 add a new instance; a new record joins the end of the journal

For an application model, a `.vard` file, a base is an application snapshot (see
vard.app_snapshot), and the evaluator decides each attempt of the event that it
names (vard.asked). A scenario takes name, note, base, expect, sites,
contributions, witnesses, and arguments as above. Only a requirement of an event
gives arguments, and a set of records reads sorted, as in "c({3, 7})". A scenario
changes its base only with:

    set = { "PATH" = v }      put v at a dotted path, such as "state.products.7.status",
                              "attempt.args.input.check_size", or a whole record
    unset = ["PATH"]          remove the value at a dotted path, such as a record
    absent = { "host.F" = [[7]] }  give the host function F a row without a value for
                              each list of arguments, as TOML has no null; it replaces
                              a row that writes the same arguments in the same way

A scenario that also checks the state after the event checks the event's
transition and takes:

    transition = "conforms"   or "mismatch", or "error": an evaluation error of a
                              postcondition, an invariant line, or a refinement
                              of a stored field
    transition_sites = [40]   optional: exactly these lines report the mismatch or
                              the error
    effects = ["log(7)"]      optional: exactly these effects, in the order of their
                              lines; a record is its identity, and a set is sorted

A scenario that checks a loaded state instead of an attempt runs the model's
check of a loaded state on its base's `state` and `host`, takes no `expect`, and
takes:

    load = "valid"            or "mismatch", "error", or a code: the outcome
    load_sites = [163]        optional: exactly these lines report it

Its snapshot's `after` starts as a copy of `state`, with the scenario's changes
to `state` applied; `set` and `unset` then change it at paths such as
"after.products.7.status", and give the response at "response.new_id".

`mutate` takes each unit out of what a command asks in turn (vard.asked): of an
admission a contribution of a line or an argument of a code, of a contract also an
error of a report, and of the check of the state after an event the mismatches of a
line, the calls of an effect, or a value of an argument of an effect. A unit that no
scenario detects shows a line whose effect the file does not check.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path

from vard import (
    app_snapshot,
    application,
    asked,
    toml_reader,
)
from vard import model as m
from vard.asked import Asked
from vard.parse import parse_file
from vard.prepared import Prepared
from vard.schema import Schema, argument_calls, effect_groups, same_effects
from vard.snapshot import SnapshotError, to_relations

FENCE = re.compile(r"^```toml[ \t]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
MODEL_SCENARIO_KEYS = {
    "name",
    "note",
    "base",
    "expect",
    "sites",
    "contributions",
    "witnesses",
    "set",
    "unset",
    "absent",
    "transition",
    "transition_sites",
    "effects",
    "arguments",
    "load",
    "load_sites",
}
TRANSITION = " transition"  # the key of an event's transition
LOAD = " load"  # the key of the check of a loaded state
# Outcome forms that report no code; their code column is "none" or "evaluation",
# which a model may also declare as a code.
NOT_CODES = {"admitted", "valid", "mismatch", "error"}
SCENARIO_KEYS = {
    "name",
    "note",
    "base",
    "expect",
    "rule",
    "remove",
    "report",
    "sites",
    "contributions",
    "witnesses",
    "arguments",
    "set",
    "unset",
    "judge",
    "unjudge",
    "attempt",
    "journal",
    "append",
    "passed",
}


class ScenarioError(Exception):
    pass


@dataclass
class Result:
    name: str
    expect: str
    ok: bool
    outcome: list[tuple[str, ...]] = field(default_factory=list)
    transition: list[tuple[str, ...]] = field(default_factory=list)
    # The cause of a mismatch at a site, where the site's line does not say it.
    causes: dict[str, str] = field(default_factory=dict)
    effects: list[str] = field(
        default_factory=list
    )  # the check of a transition reports
    # The same effects grouped by line, as effect_groups gives them.
    effect_groups: list[list[str]] = field(default_factory=list)
    # The arguments of the reported code at each of its lines, as references to it.
    arguments: list[str] = field(default_factory=list)
    contributions: list[tuple[str, ...]] = field(default_factory=list)
    witnesses: list[tuple[str, ...]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # report errors
    problems: list[str] = field(default_factory=list)


@dataclass
class Suite:
    # What the scenarios ask: a contract under "", and each event of a model by its name.
    programs: dict[str, Asked]
    bases: dict[str, dict]
    scenarios: list[dict]
    codes: Collection[str]
    # A scenario's key in `programs` and what its answer reads: the snapshot of a contract, or the input relations of a model's snapshot.
    snapshot: Callable[[dict], tuple[str, dict]]


def load(path: str) -> tuple[dict[str, dict], list[dict]]:
    bases, scenarios = {}, []
    for body in FENCE.findall(Path(path).read_text()):
        try:
            data = toml_reader.loads(body)
        except ValueError as e:
            raise ScenarioError(f"{path}: invalid TOML fence: {e}") from None
        first = body.split("\n", 1)[0]
        if first.startswith("# base:"):
            bases[first.split(":", 1)[1].strip()] = data
        else:
            # A scenario of a loaded state expects its outcome in `load`.
            for key in ("name", "base", "load" if "load" in data else "expect"):
                if key not in data:
                    raise ScenarioError(
                        f"{path}: scenario {data.get('name', '?')!r} lacks {key}"
                    )
            scenarios.append(data)
    if not bases or not scenarios:
        raise ScenarioError(f"{path}: needs at least one base and one scenario")
    return bases, scenarios


def build(contract: m.Contract, bases: dict[str, dict], sc: dict) -> dict:
    name = sc["name"]
    if sc["base"] not in bases:
        raise ScenarioError(f"{name}: unknown base {sc['base']}")
    snap = copy.deepcopy(bases[sc["base"]])

    def tables():
        return (t for k, t in snap.items() if k != "attempt" and isinstance(t, dict))

    def owner(ident: str) -> dict:
        for table in tables():
            if ident in table:
                return table[ident]
        raise ScenarioError(f"{name}: unknown identity {ident}")

    for kind, table in sc.items():
        if kind in SCENARIO_KEYS:
            continue
        for ident, fields in table.items():
            if any(ident in t for t in tables()):
                raise ScenarioError(
                    f"{name}: {ident} already exists; change it with set"
                )
            snap.setdefault(kind, {})[ident] = fields
            declared = contract.kinds.get(kind)
            if declared is not None and declared.is_record:
                snap.setdefault("journal", []).append(ident)
    for ident in sc.get("remove", []):
        table = next((t for t in tables() if ident in t), None)
        if table is None:
            raise ScenarioError(f"{name}: cannot remove unknown identity {ident}")
        del table[ident]
        if ident in snap.get("journal", []):
            snap["journal"].remove(ident)
    for target, value in sc.get("set", {}).items():
        ident, fname = target.split(".", 1)
        owner(ident)[fname] = value
    for target in sc.get("unset", []):
        ident, fname = target.split(".", 1)
        fields = owner(ident)
        if fname not in fields:
            raise ScenarioError(f"{name}: {target} is not set in the base")
        del fields[fname]
    if "judge" in sc or "unjudge" in sc:
        judged = snap.setdefault("judged", [])
        for entry in sc.get("unjudge", []):
            if entry not in judged:
                raise ScenarioError(f"{name}: judgment {entry} is not in the base")
            judged.remove(entry)
        judged.extend(sc.get("judge", []))
    for key in ("attempt", "report"):
        if key in sc:
            if key not in snap:
                raise ScenarioError(f"{name}: the base has no {key} to change")
            snap[key].update(sc[key])
    for key in ("journal", "passed"):
        if key in sc:
            snap[key] = copy.deepcopy(sc[key])
    if "append" in sc:
        snap.setdefault("journal", []).extend(copy.deepcopy(sc["append"]))
    return snap


def evaluate(suite: Suite, sc: dict, without: object = None) -> Result:
    """What a scenario says of its snapshot; with `without`, once that unit is taken out of what it asks."""
    try:
        key, given = suite.snapshot(sc)
    except (ScenarioError, SnapshotError) as e:
        result = Result(sc["name"], sc.get("expect", sc.get("load", "")), ok=False)
        result.problems.append(f"invalid snapshot: {e}")
        return result
    about = suite.programs[key]
    return judge(suite, sc, about, about.answer(given, without))


def judge(
    suite: Suite,
    sc: dict,
    program: Asked,
    tables: dict[str, list[tuple]],
) -> Result:
    """What a scenario says of the tables that a program gives for its snapshot."""
    result = Result(sc["name"], sc.get("expect", sc.get("load", "")), ok=False)
    result.outcome = sorted(tables["outcome"])
    result.contributions = sorted(tables.get("contribution", []))
    result.witnesses = sorted(tables.get("witness", []))
    result.errors = sorted(message for message, _ in tables.get("report_error", []))
    result.transition = sorted(tables.get("transition", []))
    result.causes = {
        site: program.causes[site]
        for verdict, site in result.transition
        if verdict == "mismatch" and site in program.causes
    }
    if "effect" in tables:
        result.effect_groups = effect_groups(program, tables)
        result.effects = [call for group in result.effect_groups for call in group]
    if not any(row[0] in NOT_CODES for row in result.outcome):
        result.arguments = argument_calls(
            program, tables, [site for _, _, site in result.outcome]
        )

    if "load" in sc:
        _check_load(sc, result, suite.codes)
        result.ok = not result.problems
        return result
    expect = sc["expect"]
    if expect == "report ok":
        if result.errors:
            result.problems.append("expected no report errors")
    elif expect.startswith("report "):
        if expect.removeprefix("report ") not in result.errors:
            result.problems.append(
                f"expected the report error {expect.removeprefix('report ')!r}"
            )
    elif expect == "admitted":
        if result.outcome != [("admitted", "none", "none")]:
            result.problems.append("expected admission")
    elif expect == "error":
        if not result.outcome or any(row[0] != "error" for row in result.outcome):
            result.problems.append("expected an evaluation error")
    elif expect not in suite.codes:
        result.problems.append(f"expect names undeclared code {expect}")
    elif not result.outcome or any(
        row[0] in NOT_CODES or row[1] != expect for row in result.outcome
    ):
        result.problems.append(f"expected outcome {expect}")
    if "rule" in sc:
        labels = {
            program.sites[site].label
            for _, _, site in result.outcome
            if site in program.sites
        }
        if sc["rule"] not in labels:
            result.problems.append(f"expected an outcome row labeled {sc['rule']}")
    if "sites" in sc:
        # An admitted outcome has the site "none" and therefore no lines.
        lines = sorted(
            int(site.rsplit(":", 1)[1]) for _, _, site in result.outcome if ":" in site
        )
        if lines != sorted(sc["sites"]):
            result.problems.append(
                f"expected outcome sites {sorted(sc['sites'])}, got lines {lines}"
            )
    if "transition" in sc:
        _check_transition(sc, result)
    if "effects" in sc and not same_effects(result.effect_groups, sc["effects"]):
        result.problems.append(
            f"expected the effects {sc['effects']}, got {result.effects}"
        )
    if "arguments" in sc and result.arguments != sc["arguments"]:
        result.problems.append(
            f"expected the arguments {sc['arguments']}, got {result.arguments}"
        )
    contributed = {code for code, _ in result.contributions}
    for code in sc.get("contributions", []):
        if code not in contributed:
            result.problems.append(f"expected {code} to contribute")
    shown = {value for _, value in result.witnesses}
    for value in sc.get("witnesses", []):
        if value not in shown:
            result.problems.append(f"expected counterexample {value}")
    result.ok = not result.problems
    return result


def _check_load(sc: dict, result: Result, codes: Collection[str]) -> None:
    """The outcome of the check of a loaded state: valid, mismatch, error, or a code."""
    verdict = sc["load"]
    rows = result.outcome
    if verdict == "valid":
        if rows != [("valid", "none", "none")]:
            result.problems.append("expected a valid state")
    elif verdict in ("mismatch", "error"):
        if not rows or any(row[0] != verdict for row in rows):
            result.problems.append(f"expected the loaded state to be a {verdict}")
    elif verdict not in codes:
        result.problems.append(f"load names undeclared code {verdict}")
    elif not rows or any(row[0] in NOT_CODES or row[1] != verdict for row in rows):
        result.problems.append(f"expected the loaded state to report {verdict}")
    if "load_sites" in sc:
        lines = sorted(int(site.rsplit(":", 1)[1]) for *_, site in rows if ":" in site)
        if lines != sorted(sc["load_sites"]):
            result.problems.append(
                f"expected load sites {sorted(sc['load_sites'])}, got lines {lines}"
            )


def _check_transition(sc: dict, result: Result) -> None:
    verdict = sc["transition"]
    rows = result.transition
    if verdict not in ("conforms", "mismatch", "error"):
        result.problems.append(f"transition names no verdict: {verdict!r}")
    elif not rows or any(row[0] != verdict for row in rows):
        got = sorted({row[0] for row in rows})
        result.problems.append(f"expected the transition to be {verdict}, got {got}")
    if "transition_sites" in sc:
        lines = sorted(int(site.rsplit(":", 1)[1]) for _, site in rows if ":" in site)
        if lines != sorted(sc["transition_sites"]):
            result.problems.append(
                f"expected transition sites {sorted(sc['transition_sites'])}, got lines {lines}"
            )


def suite(source_path: str, scenarios_path: str) -> Suite:
    """A suite for a contract file, or for an application model's `.vard` file."""
    bases, scenarios = load(scenarios_path)
    if source_path.endswith(".vard"):
        return _model_suite(source_path, bases, scenarios)
    contract = parse_file(source_path)

    def snapshot(sc: dict) -> tuple[str, dict]:
        given = build(contract, bases, sc)
        to_relations(contract, given)  # the reader refuses a malformed snapshot
        return "", given

    about = asked.contract(contract)
    return Suite({"": about}, bases, scenarios, contract.codes.keys(), snapshot)


def build_model(bases: dict[str, dict], sc: dict) -> dict:
    """The application snapshot of a scenario: its base with set and unset applied."""
    name = sc["name"]
    unknown = set(sc) - MODEL_SCENARIO_KEYS
    if unknown:
        raise ScenarioError(f"{name}: unknown keys {', '.join(sorted(unknown))}")
    if sc["base"] not in bases:
        raise ScenarioError(f"{name}: unknown base {sc['base']}")
    snap = copy.deepcopy(bases[sc["base"]])

    def table_at(path: list[str], create: bool) -> dict:
        table = snap
        for part in path:
            if part not in table and create:
                table[part] = {}
            table = table.get(part) if isinstance(table, dict) else None
            if not isinstance(table, dict):
                raise ScenarioError(f"{name}: {'.'.join(path)} is not a table")
        return table

    def change(after: bool) -> None:
        for target, value in sc.get("set", {}).items():
            if target.startswith("after.") == after:
                *path, last = target.split(".")
                table_at(path, create=True)[last] = copy.deepcopy(value)
        for target in sc.get("unset", []):
            if target.startswith("after.") == after:
                *path, last = target.split(".")
                table = table_at(path, create=False)
                if last not in table:
                    raise ScenarioError(f"{name}: {target} is not in the base")
                del table[last]

    change(after=False)
    for target, rows in sc.get("absent", {}).items():
        *path, last = target.split(".")
        listed = isinstance(rows, list) and all(isinstance(r, list) for r in rows)
        if path != ["host"] or not listed:
            raise ScenarioError(
                f'{name}: absent takes "host.FUNCTION" and a list of its arguments '
                "for each row without a value"
            )
        hosts = table_at(path, create=True)
        kept = [row for row in hosts.get(last, []) if row[:-1] not in rows]
        hosts[last] = [*kept, *([*arguments, None] for arguments in rows)]
    if "transition" in sc:
        if "after" not in snap:
            snap["after"] = copy.deepcopy(snap.get("state"))
        change(after=True)
    elif any(
        k.startswith("after.") for k in [*sc.get("set", {}), *sc.get("unset", [])]
    ):
        raise ScenarioError(f"{name}: only a scenario with `transition` changes after")
    for key in ("transition_sites", "effects"):
        if key in sc and "transition" not in sc:
            raise ScenarioError(f"{name}: only a scenario with `transition` has {key}")
    if "load_sites" in sc and "load" not in sc:
        raise ScenarioError(f"{name}: only a scenario with `load` has load_sites")
    if "load" in sc and ({"expect", "transition", "arguments"} & set(sc)):
        raise ScenarioError(
            f"{name}: a scenario with `load` checks a loaded state, not an attempt"
        )
    return snap


def _model_suite(path: str, bases: dict[str, dict], scenarios: list[dict]) -> Suite:
    schema = Schema(application.load(path))

    def event_of(sc: dict) -> tuple[str, dict]:
        snap = build_model(bases, sc)
        attempt = snap.get("attempt")
        event = attempt.get("event") if isinstance(attempt, dict) else None
        if not isinstance(event, str):
            raise ScenarioError(f"{sc['name']}: the attempt names no event")
        return event, snap

    def key_of(sc: dict, event: str) -> str:
        return event + TRANSITION if "transition" in sc else event

    prepared = Prepared(schema)
    programs: dict[str, Asked] = {}
    for sc in scenarios:
        if "load" in sc:
            if LOAD not in programs:
                programs[LOAD] = asked.state(prepared)
            continue
        try:
            event = event_of(sc)[0]
        except ScenarioError:
            continue  # evaluate reports the scenario as invalid
        key = key_of(sc, event)
        if key not in programs:
            programs[key] = asked.event(prepared, event, "transition" in sc)

    def snapshot(sc: dict) -> tuple[str, dict[str, list[tuple]]]:
        if "load" in sc:
            # The check of a loaded state reads the base's state and host values.
            snap = build_model(bases, sc)
            loaded = {"state": snap.get("state"), "host": snap.get("host", {})}
            hosts = programs[LOAD].hosts
            return LOAD, app_snapshot.state_to_relations(schema, loaded, hosts)
        event, snap = event_of(sc)
        decl, file = schema.event(event)
        key = key_of(sc, event)
        hosts = programs[key].hosts
        relations = app_snapshot.to_relations(
            schema, decl, file, snap, hosts, transition="transition" in sc
        )
        return key, relations

    return Suite(programs, bases, scenarios, schema.ranks.keys(), snapshot)


def run(s: Suite) -> list[Result]:
    """Evaluate every scenario; the results keep the file's order."""
    return [evaluate(s, sc) for sc in s.scenarios]


def deletable(program: Asked) -> list:
    """What a mutation run takes out of what a command asks, one at a time."""
    return list(program.units)


def mutate(s: Suite) -> list[str]:
    """Return the units that no scenario detects, each as its site and its kind."""
    keys = []
    for sc in s.scenarios:
        try:
            keys.append(s.snapshot(sc)[0])
        except (ScenarioError, SnapshotError):
            keys.append(None)

    def survives(key: str, unit: object) -> bool:
        """Whether every scenario of the key passes without the unit; stops at the first that fails."""
        own = [sc for sc, k in zip(s.scenarios, keys) if k == key]
        return all(evaluate(s, sc, unit).ok for sc in own)

    return [
        asked.said(unit)
        for key, program in s.programs.items()
        for unit in deletable(program)
        if survives(key, unit)
    ]
