# The module for a host

A host is the program that serves a model: it answers the model's host functions and performs its actions. The Python module `vard.host` gives a host what a file says about that work: the descriptions that the file declares, the `host` and `action` entries of each, the fields of a struct that an entry gives, and the element under each description and entry ([language reference, section 7.4](language-reference.md#74-an-element-under-a-description-or-an-entry)). It also gives the events that the file declares, each with the host functions that a check of the event reads and the actions that its effects run. Vard gives such an element no meaning. Vard calls no tool and reads no service: the host does, and a file that checks is no proof that the host can serve it.

## Contents

- [Reading a file](#reading-a-file)
- [What a file gives](#what-a-file-gives)
- [The fields of a struct](#the-fields-of-a-struct)
- [An element and its values](#an-element-and-its-values)
- [The reads and the runs of an event](#the-reads-and-the-runs-of-an-event)
- [What the module leaves to the host](#what-the-module-leaves-to-the-host)
- [What Vard promises](#what-vard-promises)

## Reading a file

```python
from vard import host

file = host.read("warehouse.vard")
```

`read(PATH)` loads the file and what it imports, and checks them as `vard check PATH` does ([cli.md](cli.md#vard-check)). The rules of the model's descriptions run too, so a host never reads an element that breaks the rule of its kind.

A file with a problem raises `host.Unchecked`. Its `problems` holds each problem that `vard check PATH` reports, as a `Problem` with `file`, `line`, and `message`:

- a file that cannot be read or does not parse;
- a problem of the checks, such as an element under an entry that its kind does not allow there;
- a finding of a rule.

An event that checks and that Vard cannot run yet is no problem: `vard check` lists it apart, and the file reads.

One problem of `read` is no problem of `vard check`. `read` reads what the lines of an event read, and the body of a `let` name where a line reads it, by calls inside one another ([The reads and the runs of an event](#the-reads-and-the-runs-of-an-event)). So an event whose lines read a `let` name through more names than Python's limit of nested calls allows raises `Unchecked` with one problem at the event's line: `event go: reading it passes Python's limit of 1000 nested calls`. Names that each read the name above, as `let a0 = a1`, pass the limit at about 990 names. `vard check` reports no problem of such a file. The reading that says whether Vard can run the event passes the limit at about 245 such names, so `vard check` lists the event with the events that Vard cannot run yet ([cli.md](cli.md#vard-check)).

Two more problems of `read` are no problems of `vard check`. `read` reads a type through its aliases, and the kind of an element through the kinds that it specializes, by calls inside one another, as `vard.plugin` reads them, while `vard check` does not read the items of a host's result that is a set. So a host whose result nests lists through about 990 aliases, as `host result: set[T0]` with `type T0: list[T1]`, `type T1: list[T2]`, and so on, raises `Unchecked` with one problem at the host's line: `host result: reading it passes Python's limit of 1000 nested calls`. An element under a description whose kind specializes another through about 990 files, each describing the element of the next, or whose slot reads such a host, raises one problem at the element's line: `reading this element passes Python's limit of 1000 nested calls`. `vard check` reports no problem of either file.

## What a file gives

| Class | What it holds |
|---|---|
| `File` | `path` is the path that `read` took. `descriptions` holds the descriptions that the file itself declares, and `events` the events that it declares, both in the order written. A description or an event of a file that it refines or imports is read from that file. |
| `Description` | `name`, and `file` and `line`, the place that declares it. `prose` holds its `>` lines. `element` is the element under the description, or `None`. `entries` holds its `host` and `action` entries in the order written. The entries of a file's first description stand at the top of the file. |
| `Entry` | `kind` is `host` or `action`. `name`, and `file` and `line`, the place that declares it. `parameters` holds each parameter as a `Parameter` of `vard.plugin`, with its `name` and its `type`; a host value without parameters has none. `type` is the type of a host's value as a `Type` of `vard.plugin`, and `None` for an action. `fields` holds the fields of the struct that a `host` entry gives, in the order written, and nothing for an entry of another type ([The fields of a struct](#the-fields-of-a-struct)). `prose` holds its `>` lines. `element` is the element under the entry, or `None`. |
| `Field` | A field of the struct that a `host` entry gives. `name`, and `file` and `line`, the place that declares it. `type` is the field's type as a `Type` of `vard.plugin`. `item` is the type of an item of a set or a list, and `None` for a field of another type. `prose` holds its `>` lines. |

`prose` holds each `>` line without its mark and the space around it. Prose that the file wraps over several lines comes as those lines.

For this file:

```vard
describe Served

describe Sources:
    element system for describe:
        > The system that serves every term of a description.
        known_as: text  main

    element pair:
        title: text
        of: value  main

    element lookup for host:
        > How the host answers a host function.
        endpoint: text
        passes: list[pair]?

    element request for action:
        > How the host performs an action.
        endpoint: text
        passes: list[pair]?

describe Warehouse:
    > What the host reads from the warehouse system, and what it asks that system to do.
    system: "warehouse"

    host in_stock(sku: text, amount: int): bool
        > True when the warehouse holds this amount of the item.
        lookup:
            endpoint: "stock.available"
            passes:
                "sku": sku
                "atLeast": amount + 1

    action reserve(sku: text, amount: int)
        request:
            endpoint: "stock.reserve"
            passes:
                "sku": sku
                "note": "held"

codes:
    not_permitted  blocked
    out_of_stock   blocked

contract counter
    actors: clerk
    default deny: not_permitted
    events: sell

event sell(sku: text, amount: int, gift: bool) by clerk:
    requires:
        in_stock(sku, amount)  else out_of_stock
    effects:
        reserve(sku, amount) when not gift
```

`read` gives three descriptions: `Served`, `Sources`, and `Warehouse`. The first two hold no element and no entry. `Warehouse` holds this:

```python
warehouse = file.descriptions[2]
warehouse.prose  # ("What the host reads from the warehouse system, and what it asks that system to do.",)
warehouse.element.kind.name  # "system"
warehouse.element.slots["known_as"]  # (Text("warehouse"),)

in_stock, reserve = warehouse.entries
in_stock.kind, in_stock.name  # "host", "in_stock"
[
    (p.name, p.type.kind) for p in in_stock.parameters
]  # [("sku", "text"), ("amount", "int")]
in_stock.type.kind  # "bool"
in_stock.prose  # ("True when the warehouse holds this amount of the item.",)

lookup = in_stock.element
lookup.kind.name  # "lookup"
lookup.slots["endpoint"]  # (Text("stock.available"),)
first, second = lookup.slots["passes"]  # two Child values, one for each line
first.element.slots  # {"title": (Text("sku"),), "of": (NameValue(("sku",)),)}
second.element.slots["of"]  # (Unread(32, '"atLeast": amount + 1'),)

reserve.kind, reserve.type  # "action", None
```

And it gives one event:

```python
(sell,) = file.events
sell.name, sell.stopped  # "sell", None
[
    (p.name, p.type.kind) for p in sell.parameters
]  # [("sku", "text"), ("amount", "int"), ("gift", "bool")]

(read,) = sell.reads
read.entry is in_stock  # True
read.arguments  # (("sku", NameValue(("sku",))), ("amount", NameValue(("amount",))))
read.line  # 52

(run,) = sell.runs
run.entry is reserve  # True
run.arguments  # (("sku", NameValue(("sku",))), ("amount", NameValue(("amount",))))
run.conditional  # True
```

## The fields of a struct

A host function may give a struct, so that one read gives a rule all its facts about one thing ([language reference, section 4.13](language-reference.md#413-host-values-and-actions)). `fields` of such an entry holds the fields of that struct, so that a host can build the struct from what it reads:

```vard
describe Stockroom

struct Stock:
    on_hand: int
    note: text(80)?
    holds: set[text]
        > The orders that hold a piece of the item.

describe Warehouse:
    host stock(sku: text): Stock?
        > What the warehouse holds of an item, and nothing for an item that it does not know.
    host today: date
```

```python
stock, today = file.descriptions[1].entries
stock.type.kind, stock.type.name, stock.type.optional  # "struct", "Stock", True
[field.name for field in stock.fields]  # ["on_hand", "note", "holds"]
today.fields  # ()

on_hand, note, holds = stock.fields
on_hand.type.kind, on_hand.item  # "int", None
note.type.kind, note.type.optional, note.type.length  # "text", True, 80
holds.type.kind, holds.item.kind  # "set", "text"
holds.prose  # ("The orders that hold a piece of the item.",)
holds.line  # 6
```

`item` of the field is the same as `item` of the field's `type`. A field's `file` is the file that declares the struct, which may be another file than the entry's.

A snapshot gives such a struct as a table of these fields, after the arguments of the function ([cli.md](cli.md#application-snapshots)): a set as a list, and an optional field that the host has no value for left out. A struct with a field that is neither a single value nor a set of single values stops each event that reads the function, and `stopped` of the event says so ([language reference, section 13](language-reference.md#13-what-vard-cannot-run-yet)).

## An element and its values

`element` is an `Element` as `vard.plugin` gives one to a generator, and a slot's value is one of the value classes of `vard.plugin` ([generators.md](generators.md#the-interface-of-a-project)). So Vard gives an element in one way. A host imports those classes from `vard.plugin`.

Of an `Element`, a host reads:

- `kind`: the element's kind, with its `name`, the `description` that declares it, and its `slots` as declared;
- `slots`: the values of each slot that the element sets, by the slot's name, in the order written;
- `file` and `line`, the place that writes the element, and `lines`, the line that first sets each slot;
- `when`, `lets`, and `conditional`: whether the element's line stands under `when`, the names of its `let` lines, and the slots that a line sets under `when`.

The values that the lines of an element give:

| Value | What it is |
|---|---|
| `Text`, `Number`, `Flag` | A literal: a quoted text without an insertion, a number as its text, or `true` or `false`. Its `value` holds it. |
| `Absent` | The literal `absent`. |
| `NameValue` | A name in scope inside the element: a parameter of the entry, or a `let` name of the element. `names` holds the name, and after it the fields that the line reads of it, as `("order", "id")` for `order.id`. |
| `Child` | An element that the lines of the slot write, in `element`. A slot that holds a list gives one for each line. |
| `InsertedText` | A quoted text with insertions: `pieces[i]` precedes `values[i]`, and the last piece follows the last value. Each value is a value of this table. |
| `HostValue` | A value of the host, a `host` entry without parameters, in `host`: its `name`, the `description` and `line` that declare it, and its `type`. |
| `Unread` | A value of any other form, as an arithmetic expression, a condition, an `if`, or a text with an insertion that is no name: the `line` that writes it and `text`, the text of that line without the space around it. |

A kind may declare a slot of any type that an element of an interface takes, such as `data_ref`, `event`, or `label`. Such a slot gives the value that `vard.plugin` gives for it. A declared element of the interface that a slot names is an `Unread`: the module reads the elements under descriptions and entries, and no element of the interface.

## The reads and the runs of an event

| Class | What it holds |
|---|---|
| `Event` | `name`, and `file` and `line`, the place that declares it. `parameters` holds each parameter as a `Parameter` of `vard.plugin`. `reads` holds the reads of the event and `runs` its runs, both in the order written. `stopped` is `None`, or says why `vard decide` cannot decide the event. |
| `Read` | One read of a host function or a host value. `entry` is the `Entry` that is read. `arguments` holds each argument under its parameter's name, as a pair of the name and the value, in the order written; a host value has none. `file` and `line` are the place that writes the read. |
| `Run` | One action that a line of `effects:` runs. `entry` is the `Entry` of the action, and `arguments`, `file`, and `line` are as those of a read. `conditional` says that the line stands under `when` or `all`, so the event does not run the action every time. |
| `Stopped` | `file`, `line`, and `message`: the place and the message with which `vard check` lists an event whose admission Vard cannot run yet ([cli.md](cli.md#vard-check)). |

The entry of a read or a run may stand in another file, as a host function of the model that the file refines. It comes with its element, as an entry of the file itself does.

**Which reads an event has.** The reads are those that the admission of the event evaluates, which is what `vard decide` decides:

- the `requires:` lines of the event, with the conditions of `when` and `all`, and the arguments of the code of such a line;
- the refinements of the event's parameters;
- for a parameter that is an input or a struct, the refinements of the fields that it keeps, those that an input adds to them, and the rules of a struct. An input takes the refinements of the fields of the struct or the entity that it projects, and not the rules of the struct;
- each `let` of the event that such a line reads, at the line of the `let`, once;
- each top-level `let` that such a line calls or names, at the line of that `let`.

**A name is read where a line reads it.** A `let` of the event that no such line reads gives no read. An argument of a top-level `let` is read where the body reads its parameter, at the line that writes the argument, and it gives no read where the body does not read the parameter. A `let` of the event reads the names of the event, also where the line that reads it binds one of them anew, as `all` does.

**A line that builds a record.** A constructor and a `with` build a record. Of such a line the reads are those of every value that the line gives the record, and of each default that a field can take there: the default of each field of the constructor's entity, struct, or group, and of each field that the `with` names. `vard decide` reads such a record field by field, so for such a line it can read fewer host values than the module gives. It reads no other.

**What is not read.** Three kinds of lines are not read for an admission, so a host function that only they call gives no read: the `ensures:` lines, the arguments of the effects, and the arguments of a code that stands on a refinement or on a rule of a struct, which `vard decide` does not give.

**What an argument is.** An argument of a read or a run is a value of `vard.plugin`, as a slot's value is:

| Value | What it is |
|---|---|
| `Text`, `Number`, `Flag`, `Absent` | A literal. |
| `NameValue` | A parameter of the event, by its name. `names` holds the name, and after it the fields that the line reads of it, as `("offer", "name")` for `offer.name`. A `let` of the event that passes a parameter on gives the parameter, and so does a parameter of a top-level `let` that takes one. A field of a struct or an input that a rule of its type reads gives the argument's field. |
| `Unread` | Any other value, as an arithmetic expression, a record of a state, or a name that `all`, `some`, a filter, or `sum` binds: the `line` of the call and `text`, the text of that line. |

**An event that Vard cannot run yet.** The module finds the reads by reading the event's lines itself, apart from the evaluator. So an event that checks and that Vard cannot run yet gives its reads and its runs as any event does, and `stopped` says what stops it. Tests of Vard hold the module to the evaluator: for each event of the models of this repository that Vard runs, and for each form that this section names, the host values of the reads are those that the evaluator reads, and for a line that builds a record they hold each of those.

## What the module leaves to the host

- **Vard sets no limit on what a value computes.** A value that is neither a literal nor a name comes as an `Unread`, with its text. An element takes `when` and `let` as any element does, and they show in `when`, `lets`, and `conditional`. A host that cannot serve one of these refuses the file. A host serves a term always, so it has no use for a condition there.
- **The module decides no attempt.** `vard.decide.decide` decides whether an event is admitted, from a snapshot that the host builds ([cli.md](cli.md#vard-decide)).
- **The module reads one file.** A host that serves a file and the model that the file refines reads each of them. A read or a run gives the entry that it names, wherever that entry stands.
- **A read is no call.** The module says which host functions a check can read and with which arguments. The host gets each value, gives it to `vard.decide` in a snapshot, and performs the actions of an event that is admitted.

## What Vard promises

The module has no interface number. A host pins the commit of Vard that it reads with, and reads the module of that commit. `vard.plugin` numbers its interface for plugins ([generators.md](generators.md#the-interface-number)); that number says nothing about `vard.host`.
