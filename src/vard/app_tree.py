"""The typed tree of an application model, which the evaluator reads (vard.app_evaluator).

`vard.prepared` gives it from a checked model. The first part is the admission of an event: its default deny, the refinements of its arguments, and its requirements, with the `let` names and the definitions that they read.

A node is immutable. A node of a value holds the value's sort, which is its type with the aliases followed. The sort says whether the value may be missing: `optional` is what the expression says where it stands, as the check of the model reads it, and a guard of another line, such as `exists x`, does not change it. A name is resolved: a node says whether it reads a parameter of the event, a `let` name of the event, a name of its scope, a record of a state, a host value, or a definition. A read of a top-level `let` holds the definition, which has one tree in the admission of an event, whatever line reads it; a read of a `let` name of an event holds the name's value in the same way. A condition is a value that is true or false and never missing.

A collection is a node that the evaluator reads for its items: a state, a filter, a list or a set that a line writes out, a list or a set field, a list parameter, or a name that stands for one of them.

A line that reports a code holds its site and the reads that other lines establish: the line says nothing while one of them is missing (docs/language-reference.md §5.3).

The second part is the check of a state that a host loads (`Loaded`): the lines of the invariants of every state and the refinements of the fields that its records store (§4.8). A line of an invariant holds only where its condition is true, so no other line establishes a read for it.

The third part is the check of the state after an event (`Transition`): the lines of `ensures`, each as what it says of the state after, the frame of every state, which holds where no line that applies states the state whole, the invariants and the refinements of stored fields on the state after, the fields of the response, and the effects with their arguments (§6, §4.13). It holds the admission of the event, which decides whether the lines apply.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from fractions import Fraction

from vard.relations import HostRead
from vard.schema import Sort
from vard.tree import Site

BOOL = Sort("bool")

# Values


@dataclass(frozen=True)
class Constant:
    """A number, a quoted text, or a truth value that the line writes."""

    value: int | Fraction | str | bool
    sort: Sort
    line: int


@dataclass(frozen=True)
class Param:
    """A parameter of the event: a value, an input or a struct, or a list."""

    name: str
    sort: Sort
    line: int


@dataclass(frozen=True)
class Local:
    """A name of the scope: a parameter of a definition, the item of `some`, `all`, a filter, or `sum`, or `value` in a refinement."""

    name: str
    sort: Sort
    line: int


@dataclass(frozen=True)
class Let:
    """A `let` name of the event, with its value. `copy` says that the name is a record field of the response that the event computes: a line reads a copy of the record, which `==` compares by its fields (§4.12)."""

    name: str
    body: Value
    sort: Sort
    line: int
    copy: bool = False


@dataclass(frozen=True)
class Record:
    """`before.s[k]` or `after.s[k]`: the record of a state under a key, which has a value for each field of the state's key. `when` says which of the two states."""

    state: str
    when: str
    key: tuple[Value, ...]
    sort: Sort
    line: int


@dataclass(frozen=True)
class Reading:
    """A read of a host value: the name that a snapshot knows the value by, the file that declares it, and the file of the line that reads it. A snapshot knows a host value by its name alone, so the lines of an event cannot read two of one name."""

    name: str
    declared: str
    file: str


@dataclass(frozen=True)
class Records:
    """Every record of a state: `before.s` or `after.s`, or the records that a host value without parameters holds, where `host` is the read of the value and `when` names the relations of it. `optional` says that the host value may give no set: the records are then missing."""

    state: str
    when: str
    sort: Sort
    line: int
    host: Reading | None = None
    optional: bool = False


@dataclass(frozen=True)
class Field:
    """A field of a record, of an input or a struct, or of a field group; or a field group that a record or a struct declares. A list or a set field is a collection.

    `filled` is on a list or a set field that a line reads as a value, as `exists` does: what refuses the read, unless the value is built and leaves the field without an item.

    `view` is on a field group that the entity or the struct of `of` declares: a view of the fields of `of`, which holds the members of the group. A field whose type is a field group, as `dims: Item.dims`, holds a field group of its own and is no view.

    `when` is on a field that refers to a record, of a struct, an input, or a field group that a list or a set holds as one value: the side of the state, before the event or after it, that holds the record or the argument that holds the list or the set. The item alone does not tell it.
    """

    of: Value
    name: str
    sort: Sort
    line: int
    filled: Refused | None = None
    view: bool = False
    when: str | None = None


@dataclass(frozen=True)
class Host:
    """A host value, or a host function with its arguments in the order of its parameters. `host` is the read of it. `params` holds the sort of each parameter, which says how its row holds the argument. `known` says where the snapshot lists the arguments that the function has a row for: `given` in a relation of its own, `rows` in the rows of its values, or nowhere, when the snapshot gives a row for every argument. A read of an argument without a row is an evaluation error."""

    host: Reading
    arguments: tuple[Value, ...]
    params: tuple[Sort, ...]
    known: str | None
    sort: Sort
    line: int
    # The rules of the struct that the host value gives, or of the items of its list or set (§4.6): a value that breaks one is an evaluation error of the line that reads it.
    rules: Ruled | RulesAgain | None = None


@dataclass(frozen=True)
class HostRecords:
    """The records that a host function holds for its arguments. The relations of the records stand outside every `when`, filter, and quantifier, so each argument has one value wherever the event reads it: a literal, a required parameter of the event, or a name that stands for one."""

    host: Reading
    arguments: tuple[Value, ...]
    params: tuple[Sort, ...]
    known: bool
    state: str
    sort: Sort
    line: int
    optional: bool = False


@dataclass(frozen=True)
class Definition:
    """A top-level `let`. Its body is typed once for the admission of an event, in the file that declares it, with its parameters as their declared sorts."""

    name: str
    file: str
    params: tuple[tuple[str, Sort], ...]
    body: Value


@dataclass(frozen=True)
class Call:
    """A read of a top-level `let`: with no parameters, its name alone. An argument is read where the definition reads its parameter.

    `written` is the body with each argument in the place of its parameter, as the lowering writes it for the line. The pass reads it for what the line reads and for what refuses the line; the evaluator reads the definition."""

    definition: Definition
    arguments: tuple[Value, ...]
    sort: Sort
    line: int
    written: Value


@dataclass(frozen=True)
class Build:
    """`T(patch, ..., field: value, ...)`: a record, a struct, or a field group. A field that it does not name takes the value of the last patch that sets it, and else its default. `named` holds None for a field that is stated `absent`, which then has its default, and an empty `Listed` for one that is stated `{}`. `groups` gives each field group that it names with the names of the group's fields."""

    patches: tuple[Value, ...]
    named: tuple[tuple[str, Value | None], ...]
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    sort: Sort
    line: int


@dataclass(frozen=True)
class With:
    """`base with patch, ..., field: value, ...`: the base with the fields that the patches and the names set."""

    base: Value
    patches: tuple[Value, ...]
    named: tuple[tuple[str, Value | None], ...]
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    sort: Sort
    line: int


@dataclass(frozen=True)
class Convert:
    """A value as a value of an enum."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Fit:
    """A number that is given to a `decimal(p, s)`, or a text that is given to a `text(N)`: one with more than p - s integer digits, or with more than N characters, is an evaluation error where it is read (§4.4, §5.4)."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Bounded:
    """A number that is given to an `int` field or parameter: one beyond 32 bits is an evaluation error where it is read (§4.4). `sort` is the sort of the number itself, which every other reading of the value sees: arithmetic gives a decimal."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Arith:
    """`+`, `-`, `*`, `/`, `min`, or `max` of two numbers, exactly. A division by zero is an error value."""

    op: str
    left: Value
    right: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Negate:
    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Round:
    """A number rounded to a count of decimal places, a half away from zero."""

    of: Value
    places: int
    sort: Sort
    line: int


@dataclass(frozen=True)
class If:
    """`if C then A else B`. A branch that is None is `absent`."""

    condition: Value
    then: Value | None
    otherwise: Value | None
    sort: Sort
    line: int


@dataclass(frozen=True)
class Coalesce:
    """`a ?? b`: b where a is missing. Of a collection whose right side is `[]` or `{}`, `right` is None."""

    left: Value
    right: Value | None
    sort: Sort
    line: int


@dataclass(frozen=True)
class Length:
    """The number of the characters of a text."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Count:
    """The number of the items of a collection: of a list, its positions, so a value that it repeats counts at each; of a set, its distinct items. Missing where the collection is."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Sum:
    """`sum(expr for var in items)`: the exact total over each position of a list and each distinct item of a set. It is 0 over no item, and missing where the collection or the value of an item is."""

    var: str
    items: Value
    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Distinct:
    """`set(xs)`, or a set that a line writes out: the distinct items of a collection, and none where the collection is missing. Under the range of an `all` of the effects, a list of values that it holds does not keep its positions. Two records of one identity are one where they are equal, and an evaluation error where a field of them differs (§5.1)."""

    items: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class AsItem:
    """A struct, an input, a field group, a list, or a set (`sort`) as an item of a list or a set that a line writes out: the one text that a relation holds such an item in, as a snapshot gives an item of a list field. It is missing where the value is."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Carried:
    """The fields that a value of an enum carries, as the one text of a struct of the name `Enum.value` (`sort`), whose fields a line reads. It is missing where the value carries none, or is missing."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Tag:
    """The value of an enum without the fields that it carries: what `x == "name"` compares with the name."""

    of: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Variant:
    """`Enum.value(field: ...)`: a value of an enum (`sort`) with the fields that `fields`, a struct of the name `Enum.value`, gives."""

    value: str
    fields: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Joined:
    """`xs + ys` on two lists or two sets: the items of xs, then those of ys. It is missing where one of the two is. Of two sets of records, an identity that both give is an evaluation error (§5.1)."""

    left: Value
    right: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Filter:
    """`{var in items where C}`."""

    var: str
    items: Value
    where: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Refused:
    """A value that the pass could not build, in the place of an argument of a definition, of a field that a constructor names, or of a default: the lowering refuses it only where it is read, with this file, line, and message."""

    file: str
    line: int
    message: str


@dataclass(frozen=True)
class Listed:
    """A list or a set that the line writes out."""

    items: tuple[Value, ...]
    sort: Sort
    line: int


# Conditions. A condition that reads a missing value is false.


@dataclass(frozen=True)
class Compare:
    """`==`, `!=`, `<`, `<=`, `>`, or `>=` on two values. Two records of two states, and two structures, are equal where their fields are."""

    op: str
    left: Value
    right: Value


@dataclass(frozen=True)
class Present:
    """`exists p`: the value is there."""

    value: Value


@dataclass(frozen=True)
class Not:
    condition: Value


@dataclass(frozen=True)
class All:
    """`and`. Every operand is read, so an evaluation error of one counts whatever the others say."""

    conditions: tuple[Value, ...]


@dataclass(frozen=True)
class Any:
    """`or`, which reads every operand as `and` does."""

    conditions: tuple[Value, ...]


@dataclass(frozen=True)
class Empty:
    """`items == {}`, which holds where the collection is there and has no item; negated, `items != {}`, which holds where it is there and has one."""

    items: Value
    negated: bool
    line: int


@dataclass(frozen=True)
class Chosen:
    """A field of the response that the host chooses, which only a line that binds an admitted attempt reads: a value, or a record, of which `state` names the form."""

    name: str
    sort: Sort
    state: str | None
    line: int


@dataclass(frozen=True)
class ChosenRecords:
    """The records of a field of the response that holds a set of records."""

    name: str
    state: str
    sort: Sort
    line: int


@dataclass(frozen=True)
class ChosenItems:
    """The items of a list of structures that the host chooses for the response, one for each position."""

    name: str
    sort: Sort
    line: int


@dataclass(frozen=True)
class SameSets:
    """`a == b` on two sets of records of one state, which holds where the two hold the same records, each with the same fields; negated, `a != b`. Only a line that binds the state after the event reads it."""

    left: Value
    right: Value
    negated: bool
    line: int


@dataclass(frozen=True)
class SameItems:
    """`a == b` on two lists or on two sets whose items are no records: two lists hold the same items in the same order, and two sets hold the same items; negated, `a != b`. Neither holds where the value that holds one of the two is missing."""

    left: Value
    right: Value
    negated: bool
    ordered: bool
    line: int


@dataclass(frozen=True)
class In:
    """`item in items`, or `item not in items`, which holds where the item is there and is none of them. Where a written list names values of an enum with fields beside values that it builds, `named` is the name of the item's value, and `by_name` says which items of the list it compares with that name in place of the item (§4.5)."""

    item: Value
    items: Value
    negated: bool
    line: int
    named: Value | None = None
    by_name: tuple[bool, ...] = ()


@dataclass(frozen=True)
class Some:
    """`where` holds for an item of `items`, which the scope knows as `var`; without `where`, there is an item."""

    var: str
    items: Value
    where: Value | None
    line: int


@dataclass(frozen=True)
class Changed:
    """`changed(p, r)`: the patch of the fields that the patch `p` sets to a value other than the value of the record `r` (§5.2). It has the sort of `p`, and is missing where `p` or `r` is."""

    patch: Value
    record: Value
    sort: Sort
    line: int


@dataclass(frozen=True)
class Nonempty:
    """A patch sets a field."""

    patch: Value
    line: int


@dataclass(frozen=True)
class ActorIs:
    """The actor of the attempt is of a kind."""

    kind: str
    line: int


@dataclass(frozen=True)
class TextTest:
    """`starts_with`, `ends_with`, or `contains` on two texts. As a value it is missing where one of the texts is (§5.3)."""

    test: str
    text: Value
    part: Value
    line: int
    sort: Sort = BOOL


@dataclass(frozen=True)
class MadeOf:
    """Every character of a text is of one of the sets: `letters` or `digits` of Unicode, or the characters of a listed text."""

    text: Value
    sets: tuple[str, ...]
    listed: tuple[Value, ...]
    line: int
    sort: Sort = BOOL


Value = (
    Constant
    | Param
    | Local
    | Let
    | Record
    | Records
    | Field
    | Host
    | HostRecords
    | Call
    | Build
    | With
    | Convert
    | Fit
    | Bounded
    | Arith
    | Negate
    | Round
    | Changed
    | If
    | Coalesce
    | Distinct
    | AsItem
    | Carried
    | Tag
    | Variant
    | Joined
    | Length
    | Count
    | Sum
    | Filter
    | Listed
    | Refused
    | Compare
    | Present
    | Not
    | All
    | Any
    | Empty
    | Chosen
    | ChosenRecords
    | ChosenItems
    | SameSets
    | SameItems
    | In
    | Some
    | Nonempty
    | ActorIs
    | TextTest
    | MadeOf
)

# The name under which the check of a field of the response reads the value that the response holds. No model can write it.
GIVEN = "the given value"


def sort_of(node: Value) -> Sort:
    """The sort of a value; a condition is a bool."""
    return getattr(node, "sort", BOOL)


# What the evaluator knows of the model's declarations


@dataclass(frozen=True)
class Stored:
    """A field of a shape, an input, or a field group: its sort and its default. `default` is None for a field without one, and for a list or a set whose default is written as `[]` or `{}`; any other default of a list or a set, a name that holds an empty one included, is its value."""

    name: str
    sort: Sort
    default: Value | None
    # The default as a line reads it that stands on the state after an event: a state that it names alone is then the state after.
    after: Value | None = None
    # Neither optional nor with a default, so a complete input without a value of it is missing (§4.9).
    required: bool = False


def named(sort: Sort) -> tuple[str, str]:
    """An entity, a struct, an input, or a field group as its name and the file that declares it. Two files may each declare one of a name, and a sort of one name is equal to a sort of the other."""
    return sort.name, sort.file


@dataclass(frozen=True)
class Shape:
    """The fields of an entity, a struct, an input, or a field group."""

    sort: Sort
    fields: tuple[Stored, ...]


@dataclass(frozen=True)
class State:
    """A state, or the form of the records of an entity that no state holds: the names of the fields of its key, whether its relations hold a key as a number, and the names of the fields that a record stores, which are all but a key of one field."""

    name: str
    keys: tuple[str, ...]
    number: bool
    stored: tuple[str, ...]


# The lines of an event's admission


@dataclass(frozen=True)
class Spelling:
    """How a call spells a value of an argument of an effect, as a line writes the value (docs/cli.md, transition snapshots). `kind` is `number`, `bool`, `text`, `json`, `struct`, `enum`, `list`, or `set`. A struct, an input, or a field group names its type and its fields in their declared order, and a patch spells a field that it clears as `absent`; an enum names the fields of each value that carries some; a list or a set spells its items. A record is its identity, a number or a text. A number names its kind, `int` or `decimal`, as a snapshot gives the one as a number and the other as a text."""

    kind: str
    name: str = ""
    fields: tuple[tuple[str, Spelling], ...] = ()
    variants: tuple[tuple[str, tuple[tuple[str, Spelling], ...]], ...] = ()
    item: Spelling | None = None
    # Of a struct: a patch, whose value lists under `absent` the fields that it clears. Another structure may have a field named `absent`.
    partial: bool = False


SPELLED = "spelled"


@dataclass(frozen=True)
class Argument:
    """An argument of the code that a line reports, or of an effect: the name of the parameter, how its values print (`int`, `decimal`, `bool`, `json`, `text`, or `spelled`), and whether it is a set. `values` holds one value, or for a set one for each item that the line writes out. `records` holds instead the collection of records whose identities are the values. An argument of an effect that is a struct, an input, a field group, a list, a set of values other than records, or a value of an enum with fields is `spelled`: `whole` holds its value, or of a list or a set its items, of the sort `sort`, which a call spells by `spelling`."""

    name: str
    form: str
    many: bool
    values: tuple[Value, ...]
    records: Value | None = None
    sort: Sort | None = None
    whole: Value | None = None
    spelling: Spelling | None = None


@dataclass(frozen=True)
class Refinement:
    """A refinement of an argument, or of a field of an input or a struct argument, at a path through the arguments. It reports while the argument is given and breaks the condition, which reads it as `value`. An argument that refers to a record is a record of `state`."""

    site: Site
    path: tuple[str, ...]
    sort: Sort
    state: str | None
    condition: Value


@dataclass(frozen=True)
class Require:
    """A requirement, or a rule of a struct argument: it reports while the condition does not hold. `reads` holds the reads that other lines establish."""

    site: Site
    reads: tuple[Value, ...]
    condition: Value
    arguments: tuple[Argument, ...] = ()


@dataclass(frozen=True)
class RequireAll:
    """`all var in items [where C]: p, ... else CODE`: it reports while an item for which `where` holds breaks a predicate. The arguments of the code read the names of the event, and not the item."""

    site: Site
    reads: tuple[Value, ...]
    var: str
    items: Value
    where: Value | None
    predicates: tuple[Value, ...]
    arguments: tuple[Argument, ...] = ()


@dataclass(frozen=True)
class When:
    """`when C:`: its lines apply while the condition holds. Its site reports no code: an evaluation error of the condition is one at that site."""

    site: Site
    reads: tuple[Value, ...]
    condition: Value
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Ruled:
    """The rules that hold on every value of a struct, an input, a field group, or an enum whose values carry fields, wherever the value is (§4.6). `fields` names each field with its sort, which `lines` read by name: each line of the struct's `requires:` with the reads that the other lines establish, so that it says nothing while one of them is missing. `refined` holds the refinement of a field, which reads the field as `value` and holds where the field is absent. `parts` holds the rules of a structure that a field holds, and of each item of a list or a set field. Of an enum, `variants` holds the rules of the fields of each value that has some, which hold where the value is that value; the other members are empty."""

    sort: Sort
    fields: tuple[tuple[str, Sort], ...]
    lines: tuple[tuple[tuple[Value, ...], Holds], ...]
    refined: tuple[tuple[str, Holds], ...]
    parts: tuple[tuple[str, Ruled | RulesAgain], ...]
    variants: tuple[tuple[str, Ruled | RulesAgain], ...] = ()


@dataclass(frozen=True, eq=False)
class RulesAgain:
    """The rules of a structure that a line of those rules reads again, as a host value of the structure does (§4.6). `book` holds the rules once the pass has given them, under `key`; the lines are those of the rules that read the value, so they hold no unit of their own."""

    key: tuple
    book: dict = field(repr=False)

    @property
    def rules(self) -> Ruled:
        return self.book[self.key]


def ruled_lines(ruled: Ruled) -> Iterator[Holds]:
    """Every line of the rules of a value, in the order of the tree."""
    yield from (line for _, line in ruled.lines)
    yield from (line for _, line in ruled.refined)
    for _, part in (*ruled.parts, *ruled.variants):
        if isinstance(part, Ruled):
            yield from ruled_lines(part)


@dataclass(frozen=True)
class ItemRules:
    """The rules of a value that an attempt gives, or of each item of a list or a set that it gives: a parameter, where `path` has one name, or a field of a struct argument at a path through it, which `owner` is the sort of. Each value that breaks a line is refused with the code of the line (§4.6). A single value is a value of an enum whose values carry fields; the rules of a struct argument are lines of their own."""

    path: tuple[str, ...]
    owner: Sort | None
    sort: Sort
    rules: Ruled


Line = Refinement | Require | RequireAll | When | ItemRules


# The lines of an invariant and the refinements of stored fields


@dataclass(frozen=True)
class Holds:
    """A line of an invariant. It is broken while its condition does not hold, so also where it reads a missing value. The code of its site is the one that the line names, else the one of the `all` around it, else none."""

    site: Site
    condition: Value


@dataclass(frozen=True)
class Under:
    """`when C:` of an invariant: its lines apply while the condition holds. An evaluation error of the condition is one at its site."""

    site: Site
    condition: Value
    lines: tuple[Rule, ...]


@dataclass(frozen=True)
class Each:
    """`all var in items [where C]:` of an invariant: its lines apply to each item for which `where` holds. An evaluation error of the items or of `where` is one at its site."""

    site: Site
    var: str
    items: Value
    where: Value | None
    lines: tuple[Rule, ...]
    # The sites of the lines under an `all` whose items have no sort, as `all w in []:`, which hold for no item and so are not read; an `all` around it whose collection is missing breaks them (§5.3).
    unread: tuple[Site, ...] = ()


@dataclass(frozen=True)
class StoredRule:
    """The refinement of the identity of the records of a state (`field` is None), or of a field that they store. It is broken for each record that holds a value that breaks the condition, which reads the value as `value`. `record` is the sort of the records. `when` names the relations of the state: those before the event, or those after it."""

    site: Site
    state: str
    record: Sort
    field: str | None
    sort: Sort
    condition: Value
    when: str = "before"


# The lines of `ensures`


@dataclass(frozen=True)
class States:
    """`after.s[k] == R`, a defining line: where it applies, the state after the event holds a record under the key, with exactly the fields of the record that the line gives. A key without a value states nothing. Under `all` each item states its record alone."""

    site: Site
    state: str
    key: tuple[Value, ...]
    record: Value
    fields: tuple[tuple[str, Sort], ...]


@dataclass(frozen=True)
class Whole:
    """`after.s == X`, a defining line: where it applies, the state after the event holds exactly the records of the parts of X, which `+` joins. A part is the records that a set writes out (`records`), or a collection of stored records (`items`). A record that two parts of one `+` both give is an evaluation error. `fields` names every field of a record of the state, with its sort."""

    site: Site
    state: str
    parts: tuple[Part, ...]
    fields: tuple[tuple[str, Sort], ...]


@dataclass(frozen=True)
class Part:
    """A part of what `after.s == X` states: the records that a set writes out, or the records of a collection."""

    records: tuple[Value, ...] = ()
    items: Value | None = None


@dataclass(frozen=True)
class Removes:
    """`missing after.s[k]`, a defining line: where it applies, the frame does not keep the record under the key. The line is also a condition on the state after the event, which stands behind it at the same site."""

    site: Site
    state: str
    key: tuple[Value, ...]


@dataclass(frozen=True)
class StoredRules:
    """The rules of the structures that a field of the records of a state holds, as a value or as the items of a list or a set: each record whose field breaks a line breaks it, as an invariant (§4.6). `when` names the relations of the state."""

    state: str
    record: Sort
    field: str
    sort: Sort
    rules: Ruled
    when: str = "before"


Rule = Holds | Under | Each | StoredRule | StoredRules | States | Whole | Removes


@dataclass(frozen=True)
class Admission:
    """The admission of an event. `kinds` gives each actor with the actors that it is a kind of, itself among them; `codes` each code with its form, in the order of precedence. The default deny reports at `deny` while the actor of the attempt is no `actor`. `hosts` names the host values that the lines read, each with the first construct that reads it. `holders` gives each entity that one state holds, as its name and the file that declares it, with that state. `sites` stands in the order in which the lines stand; of two lines on one line of a file the later one counts."""

    event: str
    file: str
    actor: str
    kinds: tuple[tuple[str, tuple[str, ...]], ...]
    codes: tuple[tuple[str, str], ...]
    deny: Site
    lines: tuple[Line, ...]
    hosts: tuple[tuple[str, HostRead], ...]
    states: tuple[State, ...]
    shapes: tuple[Shape, ...]
    holders: tuple[tuple[tuple[str, str], str], ...]
    sites: tuple[Site, ...]
    # What the lines say beside an answer: the arguments of a code that a contribution carries none of.
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Loaded:
    """The check of a state that a host loads: the invariants of every state and the refinements of the fields that its records store. `codes` gives each code with its form and its rank; `hosts` names the host values that the lines read, each with the first line that reads it. The other fields are those of an admission."""

    file: str
    codes: tuple[tuple[str, str, int], ...]
    lines: tuple[Rule, ...]
    hosts: tuple[tuple[str, HostRead], ...]
    states: tuple[State, ...]
    shapes: tuple[Shape, ...]
    holders: tuple[tuple[tuple[str, str], str], ...]
    sites: tuple[Site, ...]
    # What the lines say beside an answer: the arguments of a code that a contribution carries none of.
    notes: tuple[str, ...] = ()


# The effects of an event


@dataclass(frozen=True)
class Effect:
    """An effect: the action of an admitted attempt, where `when` holds and every required argument has a value. `arguments` holds each argument as an argument of a code is held; `optional` says for each whether its parameter may have no value."""

    site: Site
    action: str
    when: Value | None
    arguments: tuple[Argument, ...]
    optional: tuple[bool, ...]


@dataclass(frozen=True)
class EffectEach:
    """`all var in items [where C]:` of the effects: its effects are reported once for each item for which `where` holds. A value that a list repeats is an item of its own."""

    site: Site
    var: str
    items: Value
    where: Value | None
    effects: tuple[Effect | EffectEach, ...]


@dataclass(frozen=True)
class Returned:
    """A field of the response, checked at its line. `form` says what the field holds: a `value`, a `record`, a set of `records`, or a `list` of structures; `state` names the form of the records. The response of an attempt that is not admitted holds no field. The response of an admitted attempt holds a required field, an optional field whose value the event computes where `present` holds, and for a computed field what `same` says of the given value: it reads a value or a record as `GIVEN`, and a set of records as the records of the response (`ChosenRecords`); a record field holds one record at most. `rules` holds the rules of the structure that a value field holds, or of each item of a list (§4.6): a value that breaks one is a mismatch at the line of the rule."""

    site: Site
    name: str
    form: str
    sort: Sort
    state: str | None
    present: Value | None
    same: Value | None
    rules: Ruled | None
    # The value that the event computes for a field that holds one value, which a model step gives the response.
    value: Value | None = None


@dataclass(frozen=True)
class Frame:
    """The frame of a state, at the declaration of the state: a record that no applicable defining line states or removes stays as it was."""

    site: Site
    state: str


@dataclass(frozen=True)
class Transition:
    """The check of the state after an event (§6). `admission` decides the attempt, with the state after in reach of its lines. `ensures` holds the postconditions, which bind an admitted attempt, `returns` the fields of the response, `frames` the frame of every state, `after` the invariants and the refinements of stored fields on the state after the event, `keeps` the lines of `transition:` that the event does not break, which bind an admitted attempt, and `effects` the effects of an admitted attempt. `causes` says for the site of a frame why it reports, where no defining line of the event states the state. The other fields are those of an admission."""

    admission: Admission
    ensures: tuple[Rule, ...]
    returns: tuple[Returned, ...]
    frames: tuple[Frame, ...]
    after: tuple[Rule, ...]
    keeps: tuple[Rule, ...]
    effects: tuple[Effect | EffectEach, ...]
    causes: tuple[tuple[str, str], ...]
    hosts: tuple[tuple[str, HostRead], ...]
    states: tuple[State, ...]
    shapes: tuple[Shape, ...]
    holders: tuple[tuple[tuple[str, str], str], ...]
    sites: tuple[Site, ...]
    # What the lines say beside an answer: the arguments of a code that a contribution carries none of.
    notes: tuple[str, ...] = ()
    # The sites of the lines that state the state after: an evaluation error at one of them leaves a model step without a state.
    defining: tuple[str, ...] = ()
