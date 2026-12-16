"""Decide one attempted event against a contract, failing closed.

The command `vard decide` reads one fact snapshot that holds one attempt (see
vard.snapshot) and returns admitted, refused, or error. For an application model (a `.vard` file),
the snapshot is an application snapshot (see vard.app_snapshot), and the command
decides the admission of the event that the attempt names; a refusal there
carries the arguments of its code (docs/language-reference.md §4.11). With
`state`, the snapshot holds a state that the host loads, and the command decides
whether it keeps the model's invariants. Every failure to decide is an error, and
an error never admits: an invalid snapshot, a contract or model that Vard cannot
run, and an evaluation error (docs/language-reference.md §5) all refuse the attempt.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from vard import (
    app_snapshot,
    application,
    asked,
    grammar,
    planned,
)
from vard.asked import Asked
from vard.parse import CompileError, parse_file
from vard.prepared import Prepared
from vard.schema import Schema, arguments_of
from vard.snapshot import SnapshotError, check_unicode, to_relations


class DecisionError(Exception):
    """The program's result does not describe one decision."""


@dataclass
class Decision:
    decision: str  # "admitted", "refused", "mismatch" (a loaded state), or "error"
    form: str | None = None
    code: str | None = None
    rules: list[str] = field(default_factory=list)  # labels of the reporting sites
    sites: list[str] = field(default_factory=list)  # file:line of the reporting sites
    witnesses: list[str] = field(default_factory=list)  # counterexamples at those sites
    # The arguments of the code at each reporting requirement of an application event
    # whose code has parameters: the site, and under `values` each parameter's value
    # by name.
    arguments: list[dict] = field(default_factory=list)
    error: str | None = None

    @property
    def admitted(self) -> bool:
        return self.decision == "admitted"

    def message(self) -> str:
        """One line for a person or an agent: what refused the attempt, and where. A line break that an identity or a message holds is written as JSON writes it."""
        return self._said().replace("\r", "\\r").replace("\n", "\\n")

    def _said(self) -> str:
        if self.decision == "admitted":
            return "admitted"
        if self.decision == "error":
            return f"refused: could not decide: {self.error}"
        if self.decision == "mismatch":
            where = ", ".join(self.sites)
            return f"refused: the state breaks lines that name no code, at {where}"
        where = ", ".join(self.sites)
        text = f"refused {self.code} ({self.form}): "
        text += f"{', '.join(self.rules)} at {where}" if self.rules else where
        if self.witnesses:
            text += f"; counterexamples: {', '.join(self.witnesses)}"
        if self.arguments:
            shown = [
                ", ".join(
                    f"{name} = {json.dumps(value)}"
                    for name, value in entry["values"].items()
                )
                for entry in self.arguments
            ]
            text += f"; arguments: {'; '.join(shown)}"
        return text

    def to_json(self) -> str:
        return json.dumps(asdict(self))


def decide(contract_path: str, snapshot_text: str, state: bool = False) -> Decision:
    try:
        return _decide(contract_path, snapshot_text, state)
    except (
        CompileError,
        SnapshotError,
        DecisionError,
        grammar.TableError,
        OSError,
    ) as e:
        return Decision("error", error=str(e))
    except json.JSONDecodeError as e:
        return Decision("error", error=f"the snapshot is not JSON: {e}")


def _decide(contract_path: str, snapshot_text: str, state: bool) -> Decision:
    if state:
        if not contract_path.endswith(".vard"):
            raise CompileError(
                contract_path, 1, "a loaded state is checked against a .vard model"
            )
        # The implementation holds the built model's states (§10.6).
        model = planned.model_of(application.load(contract_path))
        schema = Schema(model)
        about = asked.state(Prepared(schema))
        snapshot = json.loads(snapshot_text)
        given = app_snapshot.state_to_relations(schema, snapshot, about.hosts)
    elif contract_path.endswith(".vard"):
        snapshot = _attempt(snapshot_text)
        about, given = event_program(contract_path, snapshot, transition=False)
    else:
        contract = parse_file(contract_path)
        about = asked.contract(contract)
        given = _attempt(snapshot_text)
        to_relations(contract, given)  # the reader refuses a malformed snapshot
    return decision(about, about.answer(given, None))


def _attempt(snapshot_text: str) -> dict:
    snapshot = json.loads(snapshot_text)
    if not isinstance(snapshot, dict) or "attempt" not in snapshot:
        raise SnapshotError("a decision needs one attempt; the snapshot has none")
    return snapshot


def event_program(
    model_path: str, snapshot: dict, transition: bool
) -> tuple[Asked, dict[str, list[tuple]]]:
    """What a command asks the event that an application snapshot's attempt names, and
    the snapshot's relations; with `transition`, the check of the state after."""
    # The attempt's event chooses the program before the relations read the snapshot.
    check_unicode(snapshot)
    attempt = snapshot.get("attempt")
    event = attempt.get("event") if isinstance(attempt, dict) else None
    # The snapshot holds what the implementation holds: the states and the fields of
    # the built model, or, for an attempt of a planned event, of the model of its item
    # (docs/language-reference.md §10.6).
    model = application.load(model_path)
    if isinstance(event, str):
        model = planned.model_of(model, event)
    schema = Schema(model)
    if not isinstance(event, str):
        raise SnapshotError("the attempt names no event")
    about = asked.event(Prepared(schema), event, transition)
    decl, file = schema.event(event)
    relations = app_snapshot.to_relations(
        schema, decl, file, snapshot, about.hosts, transition
    )
    return about, relations


def decision(program: Asked, tables: dict[str, list[tuple]]) -> Decision:
    """The decision that a program's outcome rows state."""
    outcome = sorted(tables["outcome"])
    # A loaded state that keeps every invariant may be loaded, as an admitted
    # attempt may be recorded.
    if outcome in ([("admitted", "none", "none")], [("valid", "none", "none")]):
        return Decision("admitted")
    if not outcome:
        raise DecisionError("the program selected no outcome")
    if any(form == "error" for form, _, _ in outcome):
        sites = sorted(site for form, _, site in outcome if form == "error")
        return Decision(
            "error", sites=sites, error=f"an evaluation error at {', '.join(sites)}"
        )
    if any(form == "mismatch" for form, _, _ in outcome):
        sites = sorted(site for form, _, site in outcome if form == "mismatch")
        return Decision("mismatch", sites=sites)
    forms, codes = {form for form, _, _ in outcome}, {code for _, code, _ in outcome}
    if len(forms) != 1 or len(codes) != 1:
        raise DecisionError(f"the program selected conflicting outcomes {outcome}")
    sites = [site for _, _, site in outcome]
    labels = {program.sites[s].label for s in sites if s in program.sites}
    shown = sorted(
        {value for site, value in tables.get("witness", []) if site in sites}
    )
    return Decision(
        "refused",
        form=forms.pop(),
        code=codes.pop(),
        rules=sorted(label for label in labels if label),
        sites=sites,
        witnesses=shown,
        arguments=arguments_of(program, tables, sites),
    )
