"""The typed tree that the check gives, which the evaluator reads (vard.evaluator).

A node is immutable. A node of a value holds the value's type. A name is resolved: a node says whether it reads a name of its scope, a singleton, the attempt, a field of a record, or a field that a recorded event carries. A call of a `let` stands as the body of the definition with the arguments in place, so the tree holds no call.

The tree of a Markdown contract is the first form, and `vard.check` gives it. A line that reports a code holds its site and the evidence that it reads: the line says nothing while one of them is missing (docs/language-reference.md §3).
"""

from __future__ import annotations

from dataclasses import dataclass

from vard import model as m

LITERAL = "literal"  # the type of a quoted text: comparable with text and sha
EVENT = "event:"  # the prefix of the type of a recorded entry of an event
GROUP = "group:"  # the prefix of the type of a recorded entry of a group's events


# Values. `type.optional` says whether the value may be missing in some snapshot. It does not count a guard: a value that a line reads only where it is present still says that it may be missing. A name that `is` narrows to another kind than its own says so too: as a value of that kind it is missing where the entity is of another kind, and so is a field that is read through it.


@dataclass(frozen=True)
class Literal:
    """A quoted text, a number, a truth value, or the name of an event or a group."""

    value: str | int | bool
    type: m.Type


@dataclass(frozen=True)
class Text:
    """A quoted text with insertions: its parts joined."""

    parts: tuple[Value, ...]
    type: m.Type


@dataclass(frozen=True)
class Name:
    """A name of the scope: the subject, an evidence, a binding, the item of `all` or `some`, or `it`."""

    name: str
    type: m.Type


@dataclass(frozen=True)
class One:
    """The instance of a singleton kind."""

    kind: str
    type: m.Type


@dataclass(frozen=True)
class Attempted:
    """`attempt.event`, `attempt.actor`, or `attempt.operation`."""

    part: str
    type: m.Type


@dataclass(frozen=True)
class Payload:
    """`attempt.payload.NAME`: one value, or a list under `Elements`."""

    name: str
    type: m.Type


@dataclass(frozen=True)
class Field:
    """A field of an entity or a record of kind `owner`: one value, or a list under `Elements`."""

    of: Value
    owner: str
    name: str
    type: m.Type


@dataclass(frozen=True)
class Carried:
    """A field that a recorded entry of `event` carries: one value, or a list under `Elements`."""

    of: Value
    event: str
    name: str
    type: m.Type


@dataclass(frozen=True)
class Subject:
    """The subject of a recorded entry."""

    of: Value
    type: m.Type


@dataclass(frozen=True)
class Count:
    """The number of a list's elements; missing while the list's owner is."""

    of: Elements
    type: m.Type


@dataclass(frozen=True)
class Latest:
    """The entry recorded last among those of `kinds`, about a subject where `about` names one, for which `where` holds with the entry as `it`."""

    kinds: tuple[str, ...]
    about: Value | None
    where: Condition | None
    type: m.Type


Value = (
    Literal
    | Text
    | Name
    | One
    | Attempted
    | Payload
    | Field
    | Carried
    | Subject
    | Count
    | Latest
)


# Lists


@dataclass(frozen=True)
class Elements:
    """The elements of a list; `type` is the type of one element."""

    of: Payload | Field | Carried
    type: m.Type


@dataclass(frozen=True)
class Instances:
    """Every entity and record that is of a kind."""

    kind: str
    type: m.Type


Items = Elements | Instances


# Conditions. A condition that reads a missing value is false.


@dataclass(frozen=True)
class Compare:
    op: str
    left: Value
    right: Value


@dataclass(frozen=True)
class Agrees:
    """A truth value compared with a condition: with `equal`, both hold or neither does."""

    value: Value
    condition: Condition
    equal: bool


@dataclass(frozen=True)
class Among:
    """`item in [a, b]`."""

    item: Value
    options: tuple[Value, ...]


@dataclass(frozen=True)
class Within:
    """`item in LIST`."""

    item: Value
    items: Elements


@dataclass(frozen=True)
class Present:
    value: Value


@dataclass(frozen=True)
class Not:
    condition: Condition


@dataclass(frozen=True)
class All:
    conditions: tuple[Condition, ...]


@dataclass(frozen=True)
class Any:
    conditions: tuple[Condition, ...]


@dataclass(frozen=True)
class IsA:
    value: Value
    kind: str


@dataclass(frozen=True)
class After:
    """The left entry was recorded, and the right one was not or was recorded earlier."""

    left: Value
    right: Value


@dataclass(frozen=True)
class Some:
    """`where` holds for an item of `items`, which the scope knows as `var`; without `where`, there is an item."""

    var: str
    items: Items
    where: Condition | None


@dataclass(frozen=True)
class Judged:
    value: Value
    judgment: str


@dataclass(frozen=True)
class Passed:
    value: Value
    check: str


@dataclass(frozen=True)
class Recorded:
    """An entry of `kinds` is recorded, about a subject where `about` names one."""

    kinds: tuple[str, ...]
    about: Value | None


@dataclass(frozen=True)
class AlreadyRecorded:
    """The attempted event is recorded for the attempt's subject."""


@dataclass(frozen=True)
class Holds:
    """A truth value that is true."""

    value: Value


@dataclass(frozen=True)
class Fixed:
    """`true` or `false`."""

    value: bool


Condition = (
    Compare
    | Agrees
    | Among
    | Within
    | Present
    | Not
    | All
    | Any
    | IsA
    | After
    | Some
    | Judged
    | Passed
    | Recorded
    | AlreadyRecorded
    | Holds
    | Fixed
)

# The condition that no reading satisfies: `x in []`, and what is built of it.
NEVER = Any(())


# The lines of a contract


@dataclass(frozen=True)
class Site:
    """Where a contract reports a code: the line, what stands there, and the label of its block."""

    file: str
    line: int
    block: str
    construct: str
    code: str
    label: str | None = None

    @property
    def id(self) -> str:
        return f"{self.file}:{self.line}"


@dataclass(frozen=True)
class Reported:
    """The code that a line reports at its site, with the arguments of the code. `forms` gives for each argument the name of its parameter and how its value reads: `int`, `bool`, or `text`."""

    site: Site
    arguments: tuple[Value | Condition, ...] = ()
    forms: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Evidence:
    """A record that the attempt needs and must cite: its line reports while the record is missing. `reads` names the evidence that the line reads, as in every line below."""

    name: str
    value: Value
    reads: tuple[str, ...]
    reported: Reported


@dataclass(frozen=True)
class Binding:
    """A local name, whose value may be missing."""

    name: str
    value: Value
    reads: tuple[str, ...]


@dataclass(frozen=True)
class Require:
    """Reports while the condition does not hold."""

    condition: Condition
    reads: tuple[str, ...]
    reported: Reported


@dataclass(frozen=True)
class RequireAll:
    """Reports while an item for which `where` holds breaks `condition`; each such item is a witness."""

    var: str
    items: Items
    where: Condition | None
    condition: Condition
    reads: tuple[str, ...]
    reported: Reported


@dataclass(frozen=True)
class Outcome:
    """Reports while the condition holds. An `otherwise` outcome holds the denial of the conditions of the outcomes beside it, and a bare code a condition that always holds."""

    condition: Condition
    reads: tuple[str, ...]
    reported: Reported


@dataclass(frozen=True)
class Cite:
    """A record that the attempt must cite."""

    value: Value
    reads: tuple[str, ...]


@dataclass(frozen=True)
class When:
    """A scope that applies while its condition holds: a `when` section, or the `when` of a requirement."""

    condition: Condition
    reads: tuple[str, ...]
    body: Body


@dataclass(frozen=True)
class Otherwise:
    """The scope that applies while no `when` beside it does."""

    reads: tuple[str, ...]
    body: Body


@dataclass(frozen=True)
class Body:
    """The lines of one scope. The bindings stand in the order of their dependencies."""

    bindings: tuple[Evidence | Binding, ...] = ()
    requires: tuple[Require | RequireAll | When, ...] = ()
    outcomes: tuple[Outcome, ...] = ()
    cites: tuple[Cite, ...] = ()
    whens: tuple[When, ...] = ()
    otherwise: Otherwise | None = None


@dataclass(frozen=True)
class Shared:
    """An `evidence for` declaration: evidence that is bound once for an attempt of its events."""

    events: tuple[str, ...]
    subject: str | None
    bindings: tuple[Evidence, ...]


@dataclass(frozen=True)
class Block:
    """An event block or a guard. `events` is None for `any`; `actor` is the actor of an event block, which grants its events to the actor. `shared` gives each name of shared evidence that the block may read, which is the evidence of each declaration that covers all its events, with the place of the declaration in `Contract.shared`."""

    events: tuple[str, ...] | None
    actor: str | None
    grants: bool
    subject: str | None
    shared: tuple[tuple[str, int], ...]
    body: Body


@dataclass(frozen=True)
class Never:
    events: tuple[str, ...]
    reported: Reported


@dataclass(frozen=True)
class Report:
    """The form of a report: the headings in their order, the text of an empty section, and the forms of its status line."""

    name: str
    sections: tuple[str, ...]
    empty: str | None
    statuses: tuple[str, ...]
    site: Site


@dataclass(frozen=True)
class Contract:
    """A checked contract. `codes` gives each code with its form and its rank; `entities` names the kinds that `Entity` stands for; `records` names the record kinds; `unions` and `operations` are pairs of a name and what it stands for. `sites` and `with_arguments` stand in the order in which the tree is built, which is the `evidence for` declarations, the blocks, the prohibitions, the two header clauses, and the reports, each in the order of the file. Of two lines on one line of the file the later one counts."""

    file: str
    codes: tuple[tuple[str, str, int], ...]
    entities: frozenset[str]
    records: frozenset[str]
    unions: tuple[tuple[str, tuple[str, ...]], ...]
    operations: tuple[tuple[str, str], ...]
    shared: tuple[Shared, ...]
    blocks: tuple[Block, ...]
    nevers: tuple[Never, ...]
    deny: Reported
    cite: Reported
    reports: tuple[Report, ...]
    sites: tuple[Site, ...]
    with_arguments: tuple[Reported, ...]
