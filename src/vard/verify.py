"""Check one transition of an implementation against an application model.

A host runs its implementation of an event and records a snapshot of it: the
state before, the attempt, the state after, the response it gave, and,
optionally, the effects it performed, as calls such as `log_deal_activity(7)`
(docs/language-reference.md §6). `check` runs the check of the state after the event
on that snapshot. The transition conforms when the verdict is `conforms` and, if the
snapshot lists performed effects, they are the effects that the check reports, in
any order, since the notation gives effects no order. The result is that the
transition conforms, that it does not, or that it could not be checked: an invalid
snapshot and a model that Vard cannot run never pass.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from vard import grammar
from vard.asked import Asked
from vard.decide import Decision, DecisionError, decision, event_program
from vard.parse import CompileError
from vard.schema import effects_of
from vard.snapshot import SnapshotError, check_unicode

EXIT = {"conforms": 0, "nonconforming": 1, "error": 2}


@dataclass
class Verdict:
    result: str  # "conforms", "nonconforming", or "error": could not check
    admission: Decision | None = None
    transition: str | None = None  # the program's verdict: conforms, mismatch, error
    sites: list[str] = field(
        default_factory=list
    )  # file:line of each mismatch or error
    # The cause of a mismatch at a site, where the site's line does not say it.
    causes: dict[str, str] = field(default_factory=dict)
    effects: list[str] = field(default_factory=list)  # the effects the program reports
    performed: list[str] | None = None  # the effects the snapshot lists
    error: str | None = None

    @property
    def exit_code(self) -> int:
        return EXIT[self.result]

    def message(self) -> str:
        """One line for a person: the result and what it rests on. A line break that an identity, a message, or an effect holds is written as JSON writes it."""
        return self._said().replace("\r", "\\r").replace("\n", "\\n")

    def _said(self) -> str:
        if self.result == "error":
            return f"could not check: {self.error}"
        assert self.admission is not None
        admitted = self.admission.decision == "admitted"
        outcome = (
            "admitted" if admitted else f"not admitted ({self.admission.message()})"
        )
        if self.transition == "mismatch":
            sites = ", ".join(
                f"{s} ({self.causes[s]})" if s in self.causes else s for s in self.sites
            )
            return f"does not conform: {outcome}; mismatch at {sites}"
        if self.transition == "error":
            return f"does not conform: {outcome}; an evaluation error at {', '.join(self.sites)}"
        reported = ", ".join(self.effects) or "none"
        if self.performed is not None and sorted(self.performed) != sorted(
            self.effects
        ):
            performed = ", ".join(self.performed) or "none"
            return (
                f"does not conform: {outcome}; the host performed {performed}, "
                f"and the model reports {reported}"
            )
        return f"conforms: {outcome}; effects {reported}"

    def to_json(self) -> str:
        return json.dumps(asdict(self))


def check(model_path: str, snapshot_text: str) -> Verdict:
    try:
        return _check(model_path, snapshot_text)
    except (
        CompileError,
        SnapshotError,
        DecisionError,
        grammar.TableError,
        OSError,
    ) as e:
        return Verdict("error", error=str(e))
    except json.JSONDecodeError as e:
        return Verdict("error", error=f"the snapshot is not JSON: {e}")


def _check(model_path: str, snapshot_text: str) -> Verdict:
    if not model_path.endswith(".vard"):
        raise CompileError(
            model_path, 1, "verify checks an application model, a .vard file"
        )
    snapshot = json.loads(snapshot_text)
    if not isinstance(snapshot, dict):
        raise SnapshotError("a snapshot is an object")
    # The performed effects leave the snapshot before its relations check it.
    check_unicode(snapshot)
    # A snapshot that has the key lists the effects, even when the list is empty.
    performed = None
    if "effects" in snapshot:
        performed = snapshot.pop("effects")
        if not isinstance(performed, list) or not all(
            isinstance(e, str) for e in performed
        ):
            raise SnapshotError("effects lists the calls the host performed, as text")
    about, relations = event_program(model_path, snapshot, transition=True)
    return verdict(about, about.answer(relations, None), performed)


def verdict(
    program: Asked,
    tables: dict[str, list[tuple]],
    performed: list[str] | None,
) -> Verdict:
    """The verdict that the rows of a transition state. performed lists the effects
    that the host performed, or is None when the host did not list them."""
    rows = sorted(tables["transition"])
    verdicts = {v for v, _ in rows}
    if len(verdicts) != 1:
        raise DecisionError(f"the program selected no single verdict: {rows}")
    transition = verdicts.pop()
    effects = effects_of(program, tables)
    conforms = transition == "conforms" and (
        performed is None or sorted(performed) == sorted(effects)
    )
    return Verdict(
        "conforms" if conforms else "nonconforming",
        admission=decision(program, tables),
        transition=transition,
        sites=sorted(site for _, site in rows if site != "none"),
        causes={
            site: program.causes[site]
            for verdict, site in rows
            if verdict == "mismatch" and site in program.causes
        },
        effects=effects,
        performed=performed,
    )
