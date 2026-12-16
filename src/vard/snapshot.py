"""Validate a fact snapshot against a contract and turn it into input relations.

A snapshot is a mapping:

    {"<Kind>": {"<id>": {"<field>": value, ..., "about": "<id>"}, ...}, ...,
     "journal": ["<record id>", {"id": ..., "event": ..., "subject": "<id>", "payload": {...}}, ...],
     "judged": [["<id>", "<judgment>"], ...],
     "passed": [["<id>", "<check>"], ...],
     "attempt": {"actor": ..., "event": ..., "subject": "<id>", "cites": ["<id>", ...], "payload": {...}}}

A record instance names its subject with `about` when its kind declares one. The
journal lists every record and every recorded event once, oldest first.

A snapshot that checks a report holds only the report:

    {"report": {"by": "<report name>", "headings": ["<heading>", ...],
                "bodies": {"<heading>": "<text>", ...}, "statuses": [["<form>", "<code>"], ...]}}
 Every value
is checked against its declared type. A malformed snapshot is an error, never an
empty world that the program might admit.
"""

from __future__ import annotations

from vard import model as m

RESERVED = ("attempt", "judged", "passed", "journal", "report")


# A relation of a field is named by a tuple, so that no name of a kind, an event, or a field, which may hold any letters, makes two relations one.
Relation = str | tuple[str, ...]


def field_relation(kind: str, name: str) -> Relation:
    return ("field", kind, name)


def payload_relation(event: str, name: str) -> Relation:
    return ("payload", event, name)


def attempt_relation(name: str) -> Relation:
    return ("attempt_payload", name)


def column_type(base: str) -> str:
    return "number" if base == "int" else "symbol"


def columns(f: m.Field, owner: bool = True) -> list[str]:
    return (
        (["symbol"] if owner else [])
        + (["number"] if f.type.is_list else [])
        + [column_type(f.type.base)]
    )


def input_relations(contract: m.Contract) -> dict[Relation, list[str]]:
    """The relations of a snapshot, each with the kinds of its columns: `number` for an int, and `symbol` for any other value."""
    relations: dict[Relation, list[str]] = {
        "attempt": ["symbol", "symbol", "symbol"],
        "cites": ["symbol"],
        "judged": ["symbol", "symbol"],
        "passed": ["symbol", "symbol"],
        "instance": ["symbol", "symbol"],
        "journal": ["number", "symbol", "symbol", "symbol"],
        "report_of": ["symbol"],
        "report_heading": ["number", "symbol"],
        "report_body": ["symbol", "symbol"],
        "report_status": ["symbol", "symbol"],
    }
    for kind in contract.kinds.values():
        for f in kind.fields.values():
            relations[field_relation(kind.name, f.name)] = columns(f)
    for event in contract.events.values():
        for f in event.carries:
            relations[payload_relation(event.name, f.name)] = columns(f)
            relations.setdefault(attempt_relation(f.name), columns(f, owner=False))
    return relations


class SnapshotError(Exception):
    pass


def check_unicode(snapshot: object) -> None:
    """Every text of a snapshot, a key or a value, encodes as UTF-8, as the printed
    snapshot does. A JSON escape such as `\\ud800`
    gives a lone surrogate, which does not. The walk keeps its own stack, so that a
    deeply nested json value does not reach Python's recursion limit."""
    stack: list[tuple[object, str]] = [(snapshot, "")]
    while stack:
        value, where = stack.pop()
        place = where or "the snapshot"
        match value:
            case str():
                if not _encodes(value):
                    raise SnapshotError(
                        f"{place} holds an unpaired surrogate, which UTF-8 cannot "
                        "encode"
                    )
            case dict():
                for key in value:
                    if isinstance(key, str) and not _encodes(key):
                        raise SnapshotError(
                            f"{place} has a key with an unpaired surrogate, which "
                            "UTF-8 cannot encode"
                        )
                # Reversed, so that the items are checked in the snapshot's order.
                for key, item in reversed(value.items()):
                    stack.append((item, f"{where}.{key}" if where else str(key)))
            case list():
                for position in reversed(range(len(value))):
                    stack.append((value[position], f"{place}[{position}]"))


def _encodes(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def conforms(contract: m.Contract, kind: m.Kind, declared: str) -> bool:
    """Whether an instance of `kind` may stand where `declared` is expected."""
    if kind.name == declared:
        return True
    if declared == m.ANY_KIND:
        return not kind.is_one
    union = contract.unions.get(declared)
    return union is not None and kind.name in union.kinds


def to_relations(contract: m.Contract, snapshot: dict) -> dict[Relation, list[tuple]]:
    check_unicode(snapshot)
    relations = {name: [] for name in input_relations(contract)}
    if "report" in snapshot:
        if snapshot.keys() != {"report"}:
            raise SnapshotError("a snapshot that checks a report holds only the report")
        _report(contract, snapshot["report"], relations)
        return relations
    kind_of = _identify(contract, snapshot)
    _singletons(contract, snapshot)
    subjects: dict[str, str] = {}  # record identity -> the identity it is about
    for kind_name, instances in snapshot.items():
        if kind_name in RESERVED:
            continue
        kind = contract.kinds[kind_name]
        for ident, fields in instances.items():
            relations["instance"].append((ident, kind.name))
            about = _instance(contract, kind, ident, fields, kind_of, relations)
            if kind.is_record:
                # A record of a kind without `about` is its own subject.
                subjects[ident] = about if about is not None else ident
    journal = snapshot.get("journal", [])
    entries = _journal(contract, journal, kind_of, subjects, relations)
    _judgments(contract, snapshot.get("judged", []), kind_of, relations)
    _passed(contract, snapshot.get("passed", []), kind_of, relations)
    _attempt(contract, snapshot.get("attempt"), kind_of, entries, relations)
    return relations


def _identify(contract: m.Contract, snapshot: dict) -> dict[str, m.Kind]:
    kind_of = {}
    for key, instances in snapshot.items():
        if key in RESERVED:
            continue
        if key not in contract.kinds:
            raise SnapshotError(f"undeclared kind {key}")
        if not isinstance(instances, dict):
            raise SnapshotError(f"{key} must map identities to fields")
        for ident in instances:
            if ident in kind_of:
                raise SnapshotError(
                    f"identity {ident} is used by {kind_of[ident].name} and {key}"
                )
            kind_of[ident] = contract.kinds[key]
    return kind_of


def _singletons(contract: m.Contract, snapshot: dict) -> None:
    """A snapshot holds at most one of each singleton, and exactly one unless it is `one name?`."""
    for kind in contract.kinds.values():
        if not kind.is_one:
            continue
        count = len(snapshot.get(kind.name, {}))
        if count > 1:
            raise SnapshotError(f"singleton {kind.name} has {count} instances")
        if count == 0 and not kind.optional:
            raise SnapshotError(f"required singleton {kind.name} is missing")


def _instance(
    contract: m.Contract, kind: m.Kind, ident: str, fields: dict, kind_of, relations
) -> str | None:
    """Add an instance's field values; return the identity a record is about."""
    where = f"{kind.name} {ident}"
    if not isinstance(fields, dict):
        raise SnapshotError(f"{where} must map fields to values")
    about = fields.get("about")
    if kind.is_record and kind.about:
        if about is None:
            raise SnapshotError(f"{where} lacks about")
        _scalar(contract, kind.about, about, f"{where}.about", kind_of)
    elif about is not None:
        raise SnapshotError(f"{where} takes no about")
    values = {k: v for k, v in fields.items() if k != "about"}
    _fields(contract, kind.fields, values, where, ident, kind_of, relations, kind.name)
    return about


def _fields(
    contract: m.Contract,
    declared: dict[str, m.Field],
    values: dict,
    where: str,
    ident: str,
    kind_of,
    relations,
    kind: str | None = None,
    event: str | None = None,
) -> None:
    """Check field values and add them to their field or payload relations."""
    unknown = values.keys() - declared.keys()
    if unknown:
        raise SnapshotError(f"{where} has undeclared fields {sorted(unknown)}")
    for f in declared.values():
        if kind is not None:
            relation = relations[field_relation(kind, f.name)]
        else:
            assert event is not None
            relation = relations[payload_relation(event, f.name)]
        if f.name not in values:
            if not (f.type.optional or f.type.is_list):
                raise SnapshotError(f"{where} lacks required field {f.name}")
            continue  # an absent optional field, or an empty list
        value = values[f.name]
        if f.type.is_list:
            if not isinstance(value, list):
                raise SnapshotError(f"{where}.{f.name} must be a list")
            for pos, item in enumerate(value):
                scalar = _scalar(
                    contract, f.type.base, item, f"{where}.{f.name}[{pos}]", kind_of
                )
                relation.append((ident, pos, scalar))
        else:
            scalar = _scalar(contract, f.type.base, value, f"{where}.{f.name}", kind_of)
            relation.append((ident, scalar))


def _scalar(contract: m.Contract, base: str, value, where: str, kind_of):
    if base == "bool":
        if not isinstance(value, bool):
            raise SnapshotError(f"{where} must be a boolean")
        return "true" if value else "false"
    if base == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SnapshotError(f"{where} must be an integer")
        if value not in m.INT_RANGE:
            raise SnapshotError(f"{where}: {value} does not fit the 32 bits of an int")
        return value
    if not isinstance(value, str):
        raise SnapshotError(f"{where} must be a string")
    if base in m.SCALARS:
        return value
    if value not in kind_of:
        raise SnapshotError(f"{where} refers to unknown identity {value}")
    if not conforms(contract, kind_of[value], base):
        raise SnapshotError(
            f"{where} must refer to a {base}, not a {kind_of[value].name}"
        )
    return value


def _journal(contract: m.Contract, journal, kind_of, subjects, relations) -> set[str]:
    """Add journal positions; return the identities of recorded event entries."""
    if not isinstance(journal, list):
        raise SnapshotError("journal must be a list")
    seen: set[str] = set()
    entries: set[str] = set()
    for pos, item in enumerate(journal, 1):
        if isinstance(item, str):
            kind = kind_of.get(item)
            if kind is None or not kind.is_record:
                raise SnapshotError(f"journal entry {item} is not a known record")
            if item in seen:
                raise SnapshotError(f"journal lists {item} twice")
            seen.add(item)
            relations["journal"].append((pos, kind.name, subjects[item], item))
            continue
        ident = _event_entry(contract, item, kind_of, relations)
        if ident in seen:
            raise SnapshotError(f"journal lists {ident} twice")
        seen.add(ident)
        entries.add(ident)
        relations["journal"].append((pos, item["event"], item["subject"], ident))
    unlisted = sorted(i for i, k in kind_of.items() if k.is_record and i not in seen)
    if unlisted:
        raise SnapshotError(f"records {unlisted} are not in the journal")
    return entries


def _event_entry(contract: m.Contract, item, kind_of, relations) -> str:
    if not isinstance(item, dict):
        raise SnapshotError(
            f"journal entry {item!r} must be a record id or an event entry"
        )
    unknown = item.keys() - {"id", "event", "subject", "payload"}
    if unknown:
        raise SnapshotError(f"journal entry has undeclared keys {sorted(unknown)}")
    ident, event, subject = (item.get(k) for k in ("id", "event", "subject"))
    if not all(isinstance(v, str) for v in (ident, event, subject)):
        raise SnapshotError("an event entry needs id, event, and subject strings")
    assert (
        isinstance(ident, str) and isinstance(event, str) and isinstance(subject, str)
    )
    if ident in kind_of:
        raise SnapshotError(
            f"event entry {ident} reuses the identity of a {kind_of[ident].name}"
        )
    declared = contract.events.get(event)
    if declared is None:
        raise SnapshotError(f"journal entry {ident} records undeclared event {event}")
    _scalar(contract, declared.subject, subject, f"{ident}.subject", kind_of)
    carried = {f.name: f for f in declared.carries}
    payload = item.get("payload", {})
    if not isinstance(payload, dict):
        raise SnapshotError(f"{ident}.payload must map fields to values")
    _fields(
        contract,
        carried,
        payload,
        f"{event} entry {ident}",
        ident,
        kind_of,
        relations,
        event=event,
    )
    return ident


def _judgments(contract: m.Contract, judged, kind_of, relations) -> None:
    for entry in judged:
        if not (isinstance(entry, list) and len(entry) == 2):
            raise SnapshotError(f"judgment {entry!r} must be [subject, judgment]")
        subject, judgment = entry
        if subject not in kind_of:
            raise SnapshotError(f"judgment {judgment} names unknown subject {subject}")
        if judgment not in contract.judgments:
            raise SnapshotError(f"undeclared judgment {judgment}")
        relations["judged"].append((subject, judgment))


def _passed(contract: m.Contract, passed, kind_of, relations) -> None:
    for entry in passed:
        if not (isinstance(entry, list) and len(entry) == 2):
            raise SnapshotError(f"passed check {entry!r} must be [subject, check]")
        subject, name = entry
        check = contract.checks.get(name)
        if check is None:
            raise SnapshotError(f"undeclared check {name}")
        if subject not in kind_of or not conforms(
            contract, kind_of[subject], check.subject
        ):
            raise SnapshotError(
                f"check {name} needs a {check.subject} subject, not {subject}"
            )
        relations["passed"].append((subject, name))


def _attempt(contract: m.Contract, attempt, kind_of, entries, relations) -> None:
    if not isinstance(attempt, dict):
        raise SnapshotError("snapshot has no attempt")
    unknown = attempt.keys() - {"actor", "event", "subject", "cites", "payload"}
    if unknown:
        raise SnapshotError(f"attempt has undeclared fields {sorted(unknown)}")
    actor, event, subject = (attempt.get(k) for k in ("actor", "event", "subject"))
    if not (
        isinstance(actor, str) and isinstance(event, str) and isinstance(subject, str)
    ):
        raise SnapshotError("attempt needs actor, event, and subject strings")
    if subject not in kind_of:
        raise SnapshotError(f"attempt subject {subject} is unknown")
    declared = contract.events.get(event)
    payload = attempt.get("payload", {})
    if not isinstance(payload, dict):
        raise SnapshotError("attempt payload must map fields to values")
    # An undeclared event is a valid attempt: default deny refuses it.
    if declared:
        if not conforms(contract, kind_of[subject], declared.subject):
            raise SnapshotError(
                f"{event} needs a {declared.subject} subject, not {kind_of[subject].name}"
            )
        _attempt_payload(contract, declared, payload, kind_of, relations)
    elif payload:
        raise SnapshotError(f"undeclared event {event} carries no fields")
    relations["attempt"].append((actor, event, subject))
    for cited in attempt.get("cites", []):
        recorded = cited in kind_of and kind_of[cited].is_record
        if not (recorded or cited in entries):
            raise SnapshotError(
                f"citation {cited} is not a known record or event entry"
            )
        relations["cites"].append((cited,))


def _attempt_payload(
    contract, declared: m.EventDecl, payload: dict, kind_of, relations
) -> None:
    carried = {f.name: f for f in declared.carries}
    unknown = payload.keys() - carried.keys()
    if unknown:
        raise SnapshotError(f"{declared.name} carries no {sorted(unknown)}")
    for f in carried.values():
        relation = relations[attempt_relation(f.name)]
        if f.name not in payload:
            if not (f.type.optional or f.type.is_list):
                raise SnapshotError(f"attempt lacks required field {f.name}")
            continue
        value = payload[f.name]
        where = f"attempt.payload.{f.name}"
        if f.type.is_list:
            if not isinstance(value, list):
                raise SnapshotError(f"{where} must be a list")
            for pos, item in enumerate(value):
                relation.append(
                    (
                        pos,
                        _scalar(
                            contract, f.type.base, item, f"{where}[{pos}]", kind_of
                        ),
                    )
                )
        else:
            relation.append((_scalar(contract, f.type.base, value, where, kind_of),))


def _report(contract: m.Contract, report, relations) -> None:
    if not isinstance(report, dict):
        raise SnapshotError("report must map by, headings, bodies, and statuses")
    unknown = report.keys() - {"by", "headings", "bodies", "statuses"}
    if unknown:
        raise SnapshotError(f"report has undeclared keys {sorted(unknown)}")
    by = report.get("by")
    if by not in {r.name for r in contract.reports}:
        raise SnapshotError(f"report by {by!r} is not declared")
    headings, bodies = report.get("headings", []), report.get("bodies", {})
    statuses = report.get("statuses", [])
    texts = (
        [*headings, *bodies.keys(), *bodies.values()]
        if isinstance(bodies, dict)
        else None
    )
    if not isinstance(headings, list) or texts is None:
        raise SnapshotError("report headings must be a list and bodies a mapping")
    pairs = all(isinstance(p, list) and len(p) == 2 for p in statuses)
    if not (isinstance(statuses, list) and pairs):
        raise SnapshotError("report statuses must be [form, code] pairs")
    for text in [*texts, *(t for p in statuses for t in p)]:
        _scalar(contract, "text", text, "report", {})
    relations["report_of"].append((by,))
    relations["report_heading"] += [(pos, h) for pos, h in enumerate(headings, 1)]
    relations["report_body"] += list(bodies.items())
    relations["report_status"] += [tuple(p) for p in statuses]
