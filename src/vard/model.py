"""Semantic model of a parsed Vard contract.

Every node keeps the source line it came from so that diagnostics and
verdicts can point back to the originating text.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SCALARS = ("text", "sha", "int", "bool")  # a contract's scalar types
INT_RANGE = range(-(2**31), 2**31)  # an `int` is a 32-bit signed number
# An application model's scalar types; `decimal` is written `decimal(p, s)`.
APP_SCALARS = frozenset({"text", "int", "bool", "date", "timestamp", "decimal", "json"})
# A model's scalar types that a contract lacks. In a contract their names are names:
# a declaration may take one, and a use that names no declaration is reported.
MODEL_ONLY_SCALARS = APP_SCALARS - set(SCALARS)
# How one layer reports a part of the shared grammar that belongs to the other.
IN_MODELS = "belongs to application models, not contracts"
IN_CONTRACTS = "belongs to contracts, not application models"
# Functions a contract calls and the attempt names it reads without declaring them.
BUILTINS = {
    "latest",
    "recorded",
    "count",
    "passes",
    "judged",
    "first",
    "find",
    "newest",
}
ATTEMPT_NAMES = {"attempt", "already_recorded"}
ANY_KIND = "Entity"  # the declared supertype of every entity and record kind


@dataclass(frozen=True)
class Type:
    base: str
    is_list: bool = False
    optional: bool = False
    values: tuple[str, ...] = ()  # a closed domain written as "a" | "b"


@dataclass(frozen=True)
class Field:
    name: str
    type: Type
    line: int
    live: bool = False


@dataclass
class Kind:
    name: str
    is_record: bool
    fields: dict[str, Field]
    line: int
    producer: str | None = None
    about: str | None = None
    is_one: bool = False  # a `one` singleton, read through its name
    optional: bool = False  # a `one name?` singleton that may be missing


@dataclass(frozen=True)
class Code:
    name: str
    form: str
    rank: int
    line: int
    params: tuple[Field, ...] = ()  # each argument a reference to the code supplies


# Expressions


@dataclass(frozen=True)
class Path:
    names: tuple[str, ...]
    line: int
    marked: bool = False  # `p?`: the enclosing comparison is false when p is missing


@dataclass(frozen=True)
class Select:
    """Fields read from a call's result, as in `check_of(pr).head`."""

    base: Expr
    names: tuple[str, ...]
    line: int
    marked: bool = False


@dataclass(frozen=True)
class Str:
    value: str
    line: int


@dataclass(frozen=True)
class Template:
    """Quoted text with `{EXPR}` holes: pieces[i] precedes parts[i], and the last
    piece follows the last part."""

    pieces: tuple[str, ...]
    parts: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class Int:
    value: int
    line: int


@dataclass(frozen=True)
class Dec:
    """A decimal literal as written, such as `0.95`: digits on both sides of the point."""

    text: str
    line: int


@dataclass(frozen=True)
class Bool:
    value: bool
    line: int


@dataclass(frozen=True)
class ListLit:
    items: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class Compare:
    op: str
    left: Expr
    right: Expr
    line: int


@dataclass(frozen=True)
class Member:
    item: Expr
    collection: Expr
    line: int
    negated: bool = False


@dataclass(frozen=True)
class IsKind:
    expr: Expr
    kind: str
    line: int
    negated: bool = False  # `is not`, application models only


@dataclass(frozen=True)
class After:
    left: Expr
    right: Expr
    line: int


@dataclass(frozen=True)
class Exists:
    path: Expr
    line: int


@dataclass(frozen=True)
class Missing:
    path: Expr
    line: int


@dataclass(frozen=True)
class Not:
    expr: Expr
    line: int


@dataclass(frozen=True)
class Logic:
    op: str  # "and" or "or"
    items: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple[Expr, ...]
    line: int
    kwargs: tuple[tuple[str, Expr], ...] = ()
    where: Expr | None = None  # only `latest(kind where ...)`


# The words that name a set of characters as an argument of a model's `made_of` (§5.2).
CHARACTER_SETS = ("letters", "digits")


@dataclass(frozen=True)
class Characters:
    """`letters` or `digits` as an argument of `made_of` in an application model: a
    set of characters that Unicode defines. It is no read of a name."""

    name: str
    line: int


@dataclass(frozen=True)
class Quant:
    """`some(...)` over a list or over all entities of a kind."""

    var: str
    collection: Expr | None
    of_kind: str | None
    where: Expr | None
    line: int


# Expressions of application models; contracts reject them.


@dataclass(frozen=True)
class Arith:
    op: str  # "+", "-", "*", or "/"
    left: Expr
    right: Expr
    line: int


@dataclass(frozen=True)
class Neg:
    expr: Expr
    line: int


@dataclass(frozen=True)
class Coalesce:
    """`a ?? b`: b when a is missing."""

    left: Expr
    right: Expr
    line: int


@dataclass(frozen=True)
class If:
    condition: Expr
    then: Expr
    otherwise: Expr
    line: int


@dataclass(frozen=True)
class Absent:
    line: int


@dataclass(frozen=True)
class Nonempty:
    """`nonempty p`: the patch p sets at least one field."""

    expr: Expr
    line: int


@dataclass(frozen=True)
class Index:
    """`s[id]`: the record of s with that identity. A composite key is a Keys."""

    base: Expr
    key: Expr
    line: int


@dataclass(frozen=True)
class Keys:
    """The values of `s[a, b]`, in the order of the entity's identity fields."""

    items: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class SetLit:
    items: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class SetFilter:
    """`{var in collection where condition}`."""

    var: str
    collection: Expr
    where: Expr
    line: int


@dataclass(frozen=True)
class With:
    """`base with patch, field: value, ...`."""

    base: Expr
    patches: tuple[Expr, ...]
    fields: tuple[tuple[str, Expr], ...]
    line: int


@dataclass(frozen=True)
class Sum:
    """`sum(expr for var in collection)`."""

    expr: Expr
    var: str
    collection: Expr
    line: int


@dataclass(frozen=True)
class Admitted:
    """`EVENT(arguments) admitted`."""

    attempt: Expr
    line: int


@dataclass(frozen=True)
class Contributes:
    """`EVENT(arguments) contributes CODE`."""

    attempt: Expr
    code: str
    line: int


@dataclass(frozen=True)
class May:
    """`actor may EVENT`."""

    actor: Expr
    event: Expr
    line: int


APPLICATION_EXPRS = (
    Arith,
    Neg,
    Coalesce,
    If,
    Absent,
    Nonempty,
    Index,
    Keys,
    SetLit,
    SetFilter,
    With,
    Sum,
    Admitted,
    Contributes,
    May,
)

Expr = (
    Path
    | Select
    | Str
    | Template
    | Int
    | Dec
    | Bool
    | ListLit
    | Compare
    | Member
    | IsKind
    | After
    | Exists
    | Missing
    | Not
    | Logic
    | Call
    | Characters
    | Quant
    | Arith
    | Neg
    | Coalesce
    | If
    | Absent
    | Nonempty
    | Index
    | Keys
    | SetLit
    | SetFilter
    | With
    | Sum
    | Admitted
    | Contributes
    | May
)


# Blocks


@dataclass(frozen=True)
class CodeRef:
    name: str
    args: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class Evidence:
    name: str
    expr: Expr
    code: CodeRef | None  # None is reported by the checker
    line: int


@dataclass(frozen=True)
class Binding:
    name: str
    expr: Expr
    line: int


@dataclass(frozen=True)
class Require:
    expr: Expr
    code: CodeRef
    line: int


@dataclass(frozen=True)
class RequireAll:
    var: str
    collection: Expr | None
    of_kind: str | None
    where: Expr | None
    predicates: tuple[Expr, ...]
    code: CodeRef
    line: int


@dataclass(frozen=True)
class RequireWhen:
    condition: Expr
    constraints: tuple[Require | RequireAll | RequireWhen, ...]
    line: int


Constraint = Require | RequireAll | RequireWhen


@dataclass(frozen=True)
class Outcome:
    """`condition => CODE`, a bare `CODE`, or `otherwise => CODE`."""

    code: CodeRef
    condition: Expr | None
    line: int
    otherwise: bool = False


@dataclass
class Body:
    evidence: list[Evidence] = field(default_factory=list)
    bindings: list[Binding] = field(default_factory=list)
    requires: list[Constraint] = field(default_factory=list)
    outcomes: list[Outcome] = field(default_factory=list)
    citations: list[Expr] = field(default_factory=list)
    # The line of an `ensures:` section, which a contract does not hold (§2.7).
    ensures: int | None = None
    whens: list[When] = field(default_factory=list)
    otherwise: Otherwise | None = None


@dataclass
class When:
    condition: Expr
    body: Body
    line: int


@dataclass
class Otherwise:
    """Applies when no sibling `when` scope applies."""

    body: Body
    line: int


@dataclass(frozen=True)
class Target:
    name: str  # an event, a group, or `any`
    param: str | None
    line: int


@dataclass
class Block:
    kind: str  # "event" or "guard"
    targets: tuple[Target, ...]
    actor: str | None
    body: Body
    line: int
    label: str | None = None
    label_line: int | None = None


@dataclass(frozen=True)
class EvidenceFor:
    """Evidence shared by every block whose events these targets all cover."""

    targets: tuple[Target, ...]
    evidence: tuple[Evidence, ...]
    line: int
    label: str | None = None
    label_line: int | None = None


@dataclass(frozen=True)
class Never:
    events: tuple[tuple[str, int], ...]
    line: int
    label: str | None = None
    label_line: int | None = None


@dataclass(frozen=True)
class Report:
    name: str
    line: int
    sections: tuple[str, ...] = ()
    empty: str | None = None
    statuses: tuple[str, ...] = ()
    label: str | None = None
    label_line: int | None = None


@dataclass(frozen=True)
class Define:
    name: str
    params: tuple[tuple[str, str], ...]
    expr: Expr
    line: int


@dataclass(frozen=True)
class EventDecl:
    name: str
    subject: str
    line: int
    operation: str | None = None
    carries: tuple[Field, ...] = ()


@dataclass(frozen=True)
class Group:
    name: str
    members: tuple[tuple[str, int], ...]
    line: int


@dataclass(frozen=True)
class Union:
    name: str
    kinds: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class ContractAlias:
    """`type NAME: TYPE` in a contract, for a type that is not a union of kinds."""

    name: str
    type: Type
    line: int


@dataclass(frozen=True)
class CheckDecl:
    name: str
    subject: str
    line: int


@dataclass(frozen=True)
class Judgment:
    name: str
    actor: str
    line: int


@dataclass(frozen=True)
class HeaderClause:
    code: str
    line: int
    label: str | None = None


@dataclass
class Contract:
    """One unit: every `contract` fence of one source file."""

    file: str
    name: str | None = None
    line: int = 0
    actors: list[str] = field(default_factory=list)
    default_deny: HeaderClause | None = None
    missing_citation: HeaderClause | None = None
    codes: dict[str, Code] = field(default_factory=dict)
    kinds: dict[str, Kind] = field(default_factory=dict)
    unions: dict[str, Union] = field(default_factory=dict)
    aliases: dict[str, ContractAlias] = field(default_factory=dict)
    events: dict[str, EventDecl] = field(default_factory=dict)
    groups: dict[str, Group] = field(default_factory=dict)
    checks: dict[str, CheckDecl] = field(default_factory=dict)
    judgments: dict[str, Judgment] = field(default_factory=dict)
    defines: dict[str, Define] = field(default_factory=dict)
    blocks: list[Block] = field(default_factory=list)
    evidence_for: list[EvidenceFor] = field(default_factory=list)
    nevers: list[Never] = field(default_factory=list)
    reports: list[Report] = field(default_factory=list)
    source_lines: list[str] = field(
        default_factory=list
    )  # the whole file, for diagnostics


# Application models (docs/language-reference.md §4): `.vard` files read whole


@dataclass(frozen=True)
class TypeRef:
    """A type as written: a name, `list[T]`, `set[T]`, `decimal(p, s)`, `A or B`, or a description."""

    name: str  # a scalar, a declared name, `Shape.group`, "list", "set", "decimal", or "or"
    line: int
    item: TypeRef | None = None  # the element type of a list or a set
    optional: bool = False
    options: tuple[TypeRef, ...] = ()  # the alternatives of `A or B`
    description: str | None = None  # a quoted description written in place of a type
    partial: bool = False  # `partial T`, a patch of T: only a slot type
    slot: str | None = None  # `item of SLOT`: the slot whose items the value is
    file: str = ""  # the file that wrote it; its names resolve in that file's scope
    precision: int | None = None  # the p of `decimal(p, s)`: its digits in all
    scale: int | None = None  # the s of `decimal(p, s)`: its decimal places


@dataclass(frozen=True)
class Planned:
    """`planned "ITEM"`, the first line under a declaration: the implementation does not
    meet the declaration yet, and the roadmap item ITEM will build it."""

    item: str
    line: int


@dataclass(frozen=True)
class AppField:
    name: str
    type: TypeRef
    line: int
    group: str | None = None  # the field group that declares it in place
    default: Expr | None = None
    refinement: Expr | None = None  # `where condition`, reading `value`
    refusal: CodeRef | None = None
    label: str | None = None  # the text of its display label
    identity: bool = False  # `identity`: part of the record's key
    max_length: int | None = None  # `text(N)`
    live: bool = False  # the host refreshes it from its source; nothing stores it
    planned: Planned | None = None


@dataclass(frozen=True)
class FieldGroup:
    name: str
    members: tuple[tuple[str, int], ...]
    line: int


@dataclass(frozen=True)
class Shape:
    """An `entity` or a `struct`."""

    name: str
    is_entity: bool
    fields: tuple[AppField, ...]
    groups: tuple[FieldGroup, ...]
    line: int
    requires: tuple[Constraint, ...] = ()  # a struct's rules, which read its fields
    planned: Planned | None = None


@dataclass(frozen=True)
class EnumValue:
    name: str
    line: int
    label: str | None = None  # the text of its display label
    shape: Shape | None = None  # the fields it carries, under the name `Enum.value`


@dataclass(frozen=True)
class Enum:
    name: str
    values: tuple[EnumValue, ...]
    line: int
    planned: Planned | None = None

    @property
    def carries(self) -> bool:
        """Whether a value of the enum may carry fields."""
        return any(v.shape is not None for v in self.values)


@dataclass(frozen=True)
class Alias:
    name: str
    type: TypeRef
    line: int
    max_length: int | None = None  # `text(N)`: every use of the alias is bounded
    planned: Planned | None = None


@dataclass(frozen=True)
class Cond:
    """One condition of an invariant, of `transition:`, or of `ensures:`; only an
    invariant may name a code."""

    expr: Expr
    code: CodeRef | None
    line: int


@dataclass(frozen=True)
class CondAll:
    var: str
    collection: Expr
    where: Expr | None
    conds: tuple[Cond | CondAll | CondWhen, ...]
    code: CodeRef | None
    line: int


@dataclass(frozen=True)
class CondWhen:
    condition: Expr
    conds: tuple[Cond | CondAll | CondWhen, ...]
    line: int


@dataclass(frozen=True)
class Transition:
    """A section `transition:` of a state (§4.8): what every transition keeps, in lines
    that read the state before and the state after an event. An event may break the
    lines of a section with a name, and says so with `breaks`."""

    name: str | None
    conds: tuple[Cond | CondAll | CondWhen, ...]
    line: int


@dataclass(frozen=True)
class State:
    name: str
    type: TypeRef
    invariant: tuple[Cond | CondAll | CondWhen, ...]
    line: int
    planned: Planned | None = None
    transitions: tuple[Transition, ...] = ()

    def kept(self, broken: frozenset[str] = frozenset()) -> tuple:
        """The lines of `transition:` that an event keeps: every line but those of the
        sections that the event breaks, which `broken` names."""
        return tuple(
            c for t in self.transitions if t.name not in broken for c in t.conds
        )


@dataclass(frozen=True)
class Input:
    name: str
    partial: bool
    source: str  # a shape, `Shape.group`, or another input
    projection: tuple[tuple[str, int], ...] | None  # the listed fields, if any
    excludes: bool  # `[-a, -b]` lists the fields left out
    refinements: tuple[tuple[tuple[tuple[str, int], ...], tuple[Require, ...]], ...]
    line: int
    planned: Planned | None = None


@dataclass(frozen=True)
class AppDefine:
    name: str
    params: tuple[tuple[str, TypeRef], ...]
    expr: Expr
    line: int
    label: str | None = None  # the text of its display label
    planned: Planned | None = None
    param_lines: tuple[int, ...] = ()  # the line of each parameter's name


@dataclass(frozen=True)
class Effect:
    call: Expr  # a call of a described action
    when: Expr | None
    line: int


@dataclass(frozen=True)
class EffectAll:
    """`all x in S [where C]:` in `effects:`: its effects once for each item."""

    var: str
    collection: Expr
    where: Expr | None
    effects: tuple[Effect | EffectAll, ...]
    line: int


@dataclass(frozen=True)
class Returned:
    """A field of an event's response. Without a value, the host chooses it."""

    name: str
    type: TypeRef
    value: Expr | None
    line: int

    @property
    def repeats(self) -> bool:
        """Its value is the name it has: a parameter that the response repeats."""
        return isinstance(self.value, Path) and self.value.names == (self.name,)


@dataclass(frozen=True)
class Breaks:
    """`breaks STATE.NAME` in an event (§4.11): the event may break the lines of the
    section `transition NAME:` of that state."""

    state: str  # as written: qualified by a description or not
    name: str
    line: int


@dataclass(frozen=True)
class AppEvent:
    name: str
    params: tuple[tuple[str, TypeRef], ...]
    actor: str
    bindings: tuple[Binding, ...]
    requires: tuple[Constraint, ...]
    ensures: tuple[Cond | CondAll | CondWhen, ...]
    effects: tuple[Effect | EffectAll, ...]
    line: int
    returns: tuple[Returned, ...] = ()
    # The refinements of parameters, by parameter: `value` names the argument.
    refinements: tuple[tuple[str, Require], ...] = ()
    label: str | None = None  # the rule that `rule "ID"` cites
    label_line: int | None = None
    planned: Planned | None = None
    breaks: tuple[Breaks, ...] = ()
    param_lines: tuple[int, ...] = ()  # the line of each parameter's name


@dataclass(frozen=True)
class Slot:
    name: str
    type: TypeRef
    line: int
    main: bool = False
    exposed: bool = False
    subject: bool = False
    reference: bool = False  # names an element shown elsewhere, not one inside
    # Chooses a form of its element: each element states it as `true` or `false`.
    variant: bool = False


@dataclass(frozen=True)
class Element:
    name: str
    slots: tuple[Slot, ...]
    line: int
    base: tuple[str, str] | None = None  # `as BASE.NAME`: the description and element
    # The element's rules: `requires:` lines that every element of its kind satisfies.
    requires: tuple[Constraint, ...] = ()
    # `for describe`, `for host`, or `for action`: where an element of the kind stands.
    place: str | None = None


@dataclass(frozen=True)
class DescribedCode:
    """A code that a description's rules report, with its message."""

    name: str
    message: str | None
    line: int


@dataclass(frozen=True)
class DescribedRule:
    """`rule "ID":`, a requirement in prose with an ID that a citation can name."""

    id: str
    line: int
    planned: Planned | None = None


@dataclass(frozen=True)
class DescribedAction:
    name: str
    params: tuple[tuple[str, TypeRef], ...]
    line: int
    served: tuple[UiLine, ...] = ()  # the element lines under the entry


@dataclass(frozen=True)
class DescribedHost:
    name: str
    params: (
        tuple[tuple[str, TypeRef], ...] | None
    )  # None for a host value without parameters
    type: TypeRef
    line: int
    served: tuple[UiLine, ...] = ()  # the element lines under the entry


@dataclass(frozen=True)
class Reaction:
    """A describe block's default `on success:` or `on refused [CODE(names)]:` clause."""

    outcome: str  # "success" or "refused"
    code: str | None  # the CODE of `on refused CODE`
    names: tuple[str, ...]  # the names that bind the code's witnesses
    actions: tuple[Call, ...]  # each action with the value written after its name
    line: int


@dataclass(frozen=True)
class Describe:
    name: str
    elements: tuple[Element, ...]
    actions: tuple[DescribedAction, ...]
    hosts: tuple[DescribedHost, ...]
    line: int
    reactions: tuple[Reaction, ...] = ()
    base: str | None = None  # the description after `as`
    parent_file: str | None = None  # the FILE of `as NAME from "FILE"`
    codes: tuple[DescribedCode, ...] = ()
    # The description's rules: `requires:` lines over the elements of the whole model.
    requires: tuple[Constraint, ...] = ()
    prose_rules: tuple[DescribedRule, ...] = ()
    served: tuple[UiLine, ...] = ()  # the element lines of the description itself
    # The mark of a file's first description, which covers the declarations of the file.
    planned: Planned | None = None


@dataclass(frozen=True)
class UiWord:
    """A word of an element line that is not a value: `and` or `with`."""

    word: str
    line: int


# One comma-separated item of an element line: values, `name: value` pairs, and words.
UiItem = tuple[object, ...]


@dataclass(frozen=True)
class UiList:
    """A list value in an element line, `[a, b]`: each item is a value, followed by
    words where the slot's element takes them."""

    items: tuple[UiItem, ...]
    line: int


def field_of(base: Expr, name: str, line: int) -> Expr:
    """The read of the field `name` of `base`, as the parser gives `base.name`."""
    match base:
        case Path(names=names):
            return Path((*names, name), line)
        case Select(base=inner, names=names):
            return Select(inner, (*names, name), line)
    return Select(base, (name,), line)


def ui_list(lit: ListLit) -> UiList:
    """A list literal as the list value of an element line. Each item is shaped as the
    line's own items: a value with its words, or `name: value`."""
    items = tuple(
        item if isinstance(item, tuple) and item[:1] != ("kwarg",) else (item,)
        for item in lit.items
    )
    return UiList(items, lit.line)


@dataclass(frozen=True)
class UiLine:
    """A line inside an element. Its shape is `items [when C] [: tail [when C]]`, with
    an optional block; the vocabulary decides which words are slots or elements."""

    items: tuple[UiItem, ...]
    when: Expr | None
    tail: tuple[UiItem, ...] | None  # after the colon, if anything follows it there
    tail_when: Expr | None
    block: tuple[object, ...]  # UiLine, UiReaction, Reaction, or ("bindings", ...)
    colon: bool
    line: int


@dataclass(frozen=True)
class UiReaction:
    """An element's `on success:` or `on refused [CODE(names)]:` clause with a block."""

    outcome: str
    code: str | None
    names: tuple[str, ...]
    block: tuple[object, ...]
    line: int


@dataclass(frozen=True)
class UiDecl:
    """A named element declared at the top of a file: `KIND NAME(params) "Title":`."""

    kind: str
    name: str
    params: tuple[tuple[str, TypeRef], ...]
    title: str | None
    when: Expr | None
    body: tuple[object, ...]
    line: int
    planned: Planned | None = None


@dataclass(frozen=True)
class Import:
    path: str
    line: int
    names: tuple[tuple[str, int], ...]  # `from FILE import A, B`, each with its line
    rules: tuple[tuple[str, int], ...] = ()  # `import rule "ID"`, each with its line
    target: str = ""  # the file that the path names, which loading the model decides


@dataclass(frozen=True)
class ModelCode:
    name: str
    form: str
    message: str | None
    line: int
    params: tuple[tuple[str, TypeRef], ...] = ()  # each argument a reference supplies


@dataclass(frozen=True)
class AppContract:
    name: str
    actors: tuple[
        tuple[str, str | None, int], ...
    ]  # name, the actor it is a kind of, line
    default_deny: HeaderClause | None
    events: tuple[tuple[str, int], ...]  # name, line
    line: int


@dataclass(frozen=True)
class ScenarioAttempt:
    """`when EVENT(arguments) by ACTOR`; without `by`, the attempt has no actor."""

    call: Call
    actor: str | None
    line: int


@dataclass(frozen=True)
class ScenarioEffects:
    """`effects CALL, ...`: exactly these effects; `effects none` lists none."""

    calls: tuple[Expr, ...]
    line: int


@dataclass(frozen=True)
class ScenarioRefusal:
    """`refused CODE if CHANGE`."""

    code: str
    change: Expr
    line: int


@dataclass(frozen=True)
class ScenarioReport:
    """`reports CODE if "OLD" becomes "NEW"`."""

    code: str
    old: str
    new: str
    line: int


@dataclass(frozen=True)
class Scenario:
    """One correct case and the deviations from it: of an event, or of the rules of
    descriptions."""

    name: str
    line: int
    given: tuple[Expr, ...] = ()
    attempt: ScenarioAttempt | None = None
    then: tuple[Expr, ...] = ()
    admitted: int | None = None  # the line of `then admitted`
    effects: ScenarioEffects | None = None
    never: tuple[Expr, ...] = ()
    refused: tuple[ScenarioRefusal, ...] = ()
    clean: int | None = None  # the line of `then no findings`
    reports: tuple[ScenarioReport, ...] = ()


@dataclass(frozen=True)
class JourneyPlace:
    """The declared element that a block `at` of a journey names, and the block's line."""

    name: str
    line: int


@dataclass(frozen=True)
class JourneyStep:
    """One step of a journey. word is `does`, `sees`, or `elsewhere`. A `does` step has
    call, the event or the action with its arguments; a `sees` step has name, the state
    or the host value; an `elsewhere` step has text. actor is the actor that `by` names,
    or None for the journey's actor. at is the place of the block `at` that holds the
    step, or None for a step outside every block.

    The other fields hold what a step of a journey that runs states. named is the name
    that `as` gives the response of a `does` step. value is what a `sees` step compares
    its state or host value with. given holds the `given` lines of the step's block:
    under `does`, what the host chooses for the response, and under `elsewhere`, the
    host values that the outside step changes. then holds the `then` lines of a `does`
    step."""

    word: str
    line: int
    call: Call | None = None
    name: str | None = None
    text: str | None = None
    actor: str | None = None
    at: JourneyPlace | None = None
    named: str | None = None
    value: Expr | None = None
    given: tuple[Expr, ...] = ()
    then: tuple[Expr, ...] = ()

    @property
    def checks(self) -> bool:
        """Whether the step states a check: a `then` line, or a value to see."""
        return bool(self.then) or self.value is not None


@dataclass(frozen=True)
class Journey:
    """The ordered steps of one actor through the product, those of its blocks `at` in
    their place. start is the declared element that `from` names, if the journey names
    one. story and milestone are the texts of the lines `story` and `milestone`, for a
    journey that cites one: Vard reads neither a file of stories nor a map. given holds
    the `given` lines before the first step: the state and the host values that a
    journey that runs starts with."""

    title: str
    actor: str
    line: int
    start: str | None = None
    steps: tuple[JourneyStep, ...] = ()
    story: str | None = None
    milestone: str | None = None
    given: tuple[Expr, ...] = ()

    @property
    def runs(self) -> bool:
        """Whether the model runs the journey: a journey with a check runs."""
        return any(step.checks for step in self.steps)


@dataclass
class SourceFile:
    """One `.vard` file of an application model."""

    path: str
    source_lines: list[str] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    contract: AppContract | None = None
    codes: list[ModelCode] = field(default_factory=list)
    aliases: list[Alias] = field(default_factory=list)
    enums: list[Enum] = field(default_factory=list)
    shapes: list[Shape] = field(default_factory=list)
    states: list[State] = field(default_factory=list)
    inputs: list[Input] = field(default_factory=list)
    defines: list[AppDefine] = field(default_factory=list)
    events: list[AppEvent] = field(default_factory=list)
    describes: list[Describe] = field(default_factory=list)
    elements: list[UiDecl] = field(default_factory=list)
    scenarios: list[Scenario] = field(default_factory=list)
    journeys: list[Journey] = field(default_factory=list)
    # The `given` lines outside the scenarios, which every scenario of an event states.
    givens: list[Expr] = field(default_factory=list)
    # In a built model (vard.planned): the scenarios of planned events that the file
    # lost, by name, each with the roadmap item of its event.
    left_out: dict[str, str] = field(default_factory=dict)
