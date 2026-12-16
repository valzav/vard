"""The constructs that `vard check` refuses, each with the message and the line of its refusal, and the neighbours that it accepts."""

from __future__ import annotations

import unittest

from test_project import ProjectCase

CONTRACT = "```contract\ncontract t\n    actors: u\n    default deny: no\n    missing citation: no\ncodes:\n    no blocked\n    bad blocked\nentity Item:\n    title: text\n"
MODEL = "describe Probe\ncodes:\n    denied blocked\n    bad blocked\ncontract probe\n    actors: staff\n    default deny: denied\n    events: go\n"

# Each contract case: what it shows, the lines after the header, and the problems that `vard check` reports.
CONTRACTS = [
    (
        "A block reads a payload field that one of its events does not carry (\u00a72.11).",
        "events:\n    one(Item) carries n: int\n    two(Item) carries m: int\ngroup both: one, two\nevent both(x) by u:\n    requires:\n        attempt.payload.n > 0 else bad\n",
        [
            "c.md:17: event both(x) by u: `two` carries no `n`: read `attempt.payload.n` in a block whose events all carry it"
        ],
    ),
    (
        "Two events of a block carry the field with types of two kinds (\u00a72.11).",
        "events:\n    one(Item) carries n: int\n    two(Item) carries n: text\ngroup both: one, two\nevent both(x) by u:\n    requires:\n        attempt.payload.n == 1 else bad\n",
        [
            "c.md:17: event both(x) by u: `one` carries `n` as int and `two` as text: read `attempt.payload.n` in a block whose events carry it with types of one kind"
        ],
    ),
    (
        "Two events of a block carry the field as `int` and `int?`, which are of one kind.",
        "events:\n    one(Item) carries n: int\n    two(Item) carries n: int?\ngroup both: one, two\nevent both(x) by u:\n    requires:\n        exists attempt.payload.n else bad\n",
        [],
    ),
    (
        "A contract's block has no `ensures:`, which is reported at the section (\u00a72.7).",
        "events:\n    one(Item)\nevent one(x) by u:\n    ensures:\n        true\n",
        [
            "c.md:14: event one(x) by u: a contract has no `ensures:`: no state follows an attempt for its lines to check; remove the section"
        ],
    ),
    (
        "Two finite domains are of one kind.",
        'events:\n    one(Item) carries n: "a" | "b"\n    two(Item) carries n: "c"\ngroup both: one, two\nevent both(x) by u:\n    requires:\n        attempt.payload.n == "a" else bad\n',
        [],
    ),
    (
        "`int` beside `int?` is of one kind.",
        "events:\n    one(Item) carries n: int\n    two(Item) carries n: int?\ngroup both: one, two\nevent both(x) by u:\n    requires:\n        attempt.payload.n? == 1 else bad\n",
        [],
    ),
    (
        "No event of the block carries the field.",
        "events:\n    one(Item)\nevent one(x) by u:\n    requires:\n        attempt.payload.zz == 1 else bad\n",
        ["c.md:15: event one(x) by u: no event of this block carries `zz`"],
    ),
    (
        "Shared evidence reads the payload as the blocks of its events do (\u00a72.11).",
        "events:\n    one(Item) carries n: int\n    two(Item)\ngroup both: one, two\nevidence for both(x):\n    r = attempt.payload.n else no\nevent both(x) by u:\n    requires:\n        true else no\n",
        [
            "c.md:16: evidence for both(x): `two` carries no `n`: read `attempt.payload.n` in a block whose events all carry it"
        ],
    ),
]
# Each model case: what it shows, the lines after the header, the other files, and the problems that `vard check` reports.
MODELS = [
    (
        "A state is a set (\u00a74.8).",
        "entity Item:\n    id: int identity\nstate items: list[Item]\nevent go() by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:11: state items is a list; a state is a set of records: write `set[Item]`"
        ],
    ),
    (
        "A list state through an alias names no item that the file may not write.",
        'from "lists.vard" import Items\nstate items: Items\nevent go() by staff:\n    requires:\n        true else bad\n',
        {
            "lists.vard": "describe Lists\nentity Item:\n    id: int identity\ntype Items: list[Item]\n"
        },
        [
            "m.vard:10: state items is a list; a state is a set of records: give it a set type in place of Items"
        ],
    ),
    (
        "A stored field holds no patch (\u00a74.9).",
        "entity Item:\n    id: int identity\n    n: int = 0\ninput ItemPatch: partial Item[n]\nstruct W:\n    p: ItemPatch\nentity Box:\n    id: int identity\n    w: W\nstate items: set[Item]\nstate boxes: set[Box]\nevent go(p: ItemPatch) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:17: field Box.w stores a patch: a patch states a change, and a stored field holds a value; give the field a struct or a complete input"
        ],
    ),
    (
        "An input that projects a patch is a patch (\u00a74.9).",
        "entity Item:\n    id: int identity\n    n: int = 0\nstate items: set[Item]\ninput P1: partial Item[n]\ninput P2: P1[n]\nentity Box:\n    id: int identity\n    p: P2\nstate boxes: set[Box]\nevent go() by staff:\n    requires:\n        true else bad\n",
        {},
        [
            "m.vard:17: field Box.p stores a patch: a patch states a change, and a stored field holds a value; give the field a struct or a complete input"
        ],
    ),
    (
        "A reference names an entity that no state holds (\u00a74.4).",
        "entity Item:\n    id: int identity\nentity Box:\n    id: int identity\n    item: Item\nstate boxes: set[Box]\ndescribe H:\n    host picked: Item\n    host extra: set[Item]\nevent go() by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:13: field Box.item refers to a record of Item, and no state holds Item records: a reference points into one state"
        ],
    ),
    (
        "A reference names an entity that two states hold (\u00a74.4).",
        "entity Item:\n    id: int identity\nentity Box:\n    id: int identity\n    item: Item\nstate a: set[Item]\nstate b: set[Item]\nstate boxes: set[Box]\nevent go() by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:13: field Box.item refers to a record of Item, and the states a and b hold Item records: a reference points into one state"
        ],
    ),
    (
        "A state of a loaded file that the specification does not hold does not count (\u00a74.4).",
        'from "data.vard" import Extra\ndescribe H:\n    host chosen: Extra?\nevent go() by staff:\n    requires:\n        exists chosen else bad\n',
        {
            "data.vard": "describe Data\nentity Extra:\n    id: int identity\nstate extras: set[Extra]\n"
        },
        [
            "m.vard:11: host value chosen refers to a record of Extra, and no state holds Extra records: a reference points into one state"
        ],
    ),
    (
        "Only the states that the specification holds count (\u00a74.4).",
        'from "data.vard" import Extra, extras\nfrom "other.vard" import marker\ndescribe H:\n    host chosen: Extra?\nevent go() by staff:\n    requires:\n        marker and exists before.extras[1] and exists chosen else bad\n',
        {
            "data.vard": "describe Data\nentity Extra:\n    id: int identity\nstate extras: set[Extra]\n",
            "other.vard": 'describe Other\nfrom "data.vard" import Extra\nlet marker = true\nstate archive: set[Extra]\n',
        },
        [],
    ),
    (
        "A reference through an alias is reported at the field's line.",
        'from "data.vard" import Ref\nstruct Holder:\n    record: Ref\nevent go() by staff:\n    requires:\n        true else bad\n',
        {
            "data.vard": "describe Data\n\nentity Extra:\n    id: int identity\n\ntype Ref: Extra\n"
        },
        [
            "m.vard:11: field Holder.record refers to a record of Extra, and no state holds Extra records: a reference points into one state"
        ],
    ),
    (
        "Two states of one name in force (\u00a74.8).",
        'from "a.vard" import has_a\nentity Thing:\n    id: int identity\nstate items: set[Thing]\nevent go() by staff:\n    requires:\n        has_a  else bad\n',
        {
            "a.vard": "describe A\nentity Item:\n    id: int identity\nstate items: set[Item]\nlet has_a = count(items) > 0\n"
        },
        [
            "m.vard:12: a state named items is also declared in a.vard, line 4, and the specification holds both: a snapshot knows a state by its name; rename one of them"
        ],
    ),
    (
        "Two host values of one name in force (\u00a74.13).",
        'from "a.vard" import has_a\ndescribe H:\n    host flag: bool\nevent go() by staff:\n    requires:\n        has_a and flag  else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host flag: bool\nlet has_a = flag\n"},
        [
            "m.vard:11: a host value named flag is also declared in a.vard, line 3, and the specification holds both: a snapshot knows a host value by its name; rename one of them"
        ],
    ),
    (
        "A host value and a host function of one name in force (\u00a74.13).",
        'from "a.vard" import has_a\ndescribe H:\n    host f: bool\nevent go() by staff:\n    requires:\n        has_a and f else bad\n',
        {
            "a.vard": "describe A\ndescribe HA:\n    host f(x: int): bool\nlet has_a = f(1)\n"
        },
        [
            "a.vard:3: a host value named f is declared in m.vard, line 11, and the specification reads both: a snapshot knows a host value and a host function by its name; rename one of them"
        ],
    ),
    (
        "A parameter that shadows a host value does not read it (\u00a74.13).",
        'from "a.vard" import has_a\ndescribe H:\n    host flag: bool\nevent go(flag: bool) by staff:\n    requires:\n        has_a and flag else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host flag: bool\nlet has_a = flag\n"},
        [],
    ),
    (
        "A value without fields begins with `{` beside values with fields (\u00a74.5).",
        'enum Plan:\n    "{{x}}"\n    free\n    paid:\n        seats: int\nevent go(p: Plan) by staff:\n    requires:\n        p == "free"  else bad\n',
        {},
        [
            "m.vard:10: value {x} of Plan begins with {, as the text of a value with fields does; rename it"
        ],
    ),
    (
        "A value without fields begins with spaces and `{` (\u00a74.5).",
        'enum Plan:\n    " {{x}}"\n    paid:\n        seats: int\nevent go(p: Plan) by staff:\n    requires:\n        true else bad\n',
        {},
        [
            "m.vard:10: value  {x} of Plan begins with {, as the text of a value with fields does; rename it"
        ],
    ),
    (
        "A field that an input sets refines its type without a code (\u00a74.6).",
        "entity Item:\n    id: int identity\n    n: int where value > 0\ninput ItemIn: Item[n]\nstate items: set[Item]\nevent go(i: ItemIn) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:11: Item.n refines its type without a code, and input ItemIn sets it: add `else CODE` to the refinement"
        ],
    ),
    (
        "A field of a struct argument refines its type without a code (\u00a74.6).",
        "struct Dims:\n    w: int where value > 0\n    h: int where value > 0  else bad\nevent go(d: Dims) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:10: this field refines its type without a code, and the argument d of event go holds it: add `else CODE` to the refinement, with a code that this file declares or imports and that the chain of event go declares",
        ],
    ),
    (
        "A field of a struct that an item of a list argument is refines its type without a code (\u00a74.6).",
        "struct Dims:\n    w: int where value > 0\nevent go(ds: list[Dims]) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:10: this field refines its type without a code, and the argument ds of event go holds it: add `else CODE` to the refinement, with a code that this file declares or imports and that the chain of event go declares",
        ],
    ),
    (
        "A field of a struct that a field of a struct argument holds refines its type without a code (\u00a74.6).",
        "struct Inner:\n    n: int where value > 0\nstruct Outer:\n    i: Inner\nevent go(o: Outer) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:10: this field refines its type without a code, and the argument o of event go holds it: add `else CODE` to the refinement, with a code that this file declares or imports and that the chain of event go declares",
        ],
    ),
    (
        "A field of a value of an enum argument refines its type without a code (\u00a74.6).",
        "enum Plan:\n    free\n    paid:\n        seats: int where value > 0\nevent go(p: Plan) by staff:\n    requires:\n        true  else bad\n",
        {},
        [
            "m.vard:12: this field refines its type without a code, and the argument p of event go holds it: add `else CODE` to the refinement, with a code that this file declares or imports and that the chain of event go declares",
        ],
    ),
    (
        "A struct that only a stored field holds keeps a refinement without a code.",
        "struct Dims:\n    w: int where value > 0\nentity Box:\n    id: int identity\n    dims: Dims\nstate boxes: set[Box]\nevent go(id: int) by staff:\n    requires:\n        true  else bad\n",
        {},
        [],
    ),
    (
        "Two host functions of one name that the specification reads (\u00a74.13).",
        'from "a.vard" import HA\ndescribe H:\n    host f(x: int): bool\nevent go() by staff:\n    requires:\n        f(1) and HA.f(2)  else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host f(x: int): bool\n"},
        [
            "m.vard:11: a host function named f is also declared in a.vard, line 3, and the specification reads both: a snapshot knows a host function by its name; rename one of them",
        ],
    ),
    (
        "Two host functions of one name, of which the specification reads one.",
        'from "a.vard" import HA\ndescribe H:\n    host f(x: int): bool\nevent go() by staff:\n    requires:\n        f(1)  else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host f(x: int): bool\n"},
        [],
    ),
    (
        "The shape of a group that a qualified name builds gives the defaults that read a host function (\u00a74.13).",
        'from "a.vard" import A\ndescribe H:\n    host f(x: int): int\nevent go() by staff:\n    requires:\n        A.Box.terms().n > 0 and f(1) == 1  else bad\n',
        {
            "a.vard": "describe A\ndescribe HA:\n    host f(x: int): int\nstruct Box:\n    group terms:\n        n: int = HA.f(1)\n"
        },
        [
            "m.vard:11: a host function named f is also declared in a.vard, line 3, and the specification reads both: a snapshot knows a host function by its name; rename one of them",
        ],
    ),
    (
        "The name of a loop stands for its items, not in the collection that gives them (\u00a74.13).",
        'from "a.vard" import HA\ndescribe H:\n    host xs: list[int]\nevent go() by staff:\n    requires:\n        all xs in xs:\n            HA.xs(xs)\n        else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host xs(n: int): bool\n"},
        [
            "a.vard:3: a host value named xs is declared in m.vard, line 11, and the specification reads both: a snapshot knows a host value and a host function by its name; rename one of them",
        ],
    ),
    (
        "A struct's rules read its fields, not a host function of their name.",
        'from "a.vard" import HA\ndescribe H:\n    host ready(n: int): bool\nstruct In:\n    ready: bool\n    requires:\n        ready  else bad\nevent go(d: In, n: int) by staff:\n    requires:\n        HA.ready(n)  else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host ready(n: int): bool\n"},
        [],
    ),
    (
        "A refinement names its value `value`, not a host function of that name (\u00a74.6).",
        'from "a.vard" import HA\ndescribe H:\n    host value(n: int): bool\nstruct S:\n    n: int where value > 0  else bad\ninput P: S[n]\n    where n:\n        value < 9  else bad\nevent go(s: S, p: P, k: int where value > 0  else bad) by staff:\n    requires:\n        HA.value(s.n)  else bad\n',
        {"a.vard": "describe A\ndescribe HA:\n    host value(n: int): bool\n"},
        [],
    ),
    (
        "An element's parameters and `let` names are its own, not host functions of their names.",
        'from "a.vard" import HA\ndescribe UI:\n    element page:\n        sends: event\n    element button:\n        sends: event\n        label: text\ndescribe H:\n    host ready(n: int): bool\nevent go(n: int) by staff:\n    requires:\n        HA.ready(n)  else bad\npage P(ready: int):\n    sends: go(ready)\nbutton B:\n    let ready = 1\n    label: "x {ready}"\n    sends: go(ready)\n',
        {"a.vard": "describe A\ndescribe HA:\n    host ready(n: int): bool\n"},
        [],
    ),
    (
        "An element that calls a host function of a `let` name's name reads it.",
        'from "a.vard" import HA\ndescribe UI:\n    element button:\n        sends: event\n        label: text\ndescribe H:\n    host ready(n: int): bool\nevent go(n: int) by staff:\n    requires:\n        HA.ready(n)  else bad\nbutton B:\n    let ready = 1\n    label: "x {ready(ready)}"\n    sends: go(ready)\n',
        {"a.vard": "describe A\ndescribe HA:\n    host ready(n: int): bool\n"},
        [
            "m.vard:15: a host function named ready is also declared in a.vard, line 3, and the specification reads both: a snapshot knows a host function by its name; rename one of them",
        ],
    ),
    (
        "An input that leaves out a field of a group holds no refinement of that field (\u00a74.9).",
        "struct Dims:\n    x: int where value > 0\nentity Box:\n    id: int identity\n    group size:\n        w: Dims\n        h: int\ninput Both: Box[size]\ninput One: Both[-w]\nevent go(p: One) by staff:\n    requires:\n        true  else bad\n",
        {},
        [],
    ),
    (
        "`round` takes its places as a literal (\u00a75.2).",
        "event go(x: decimal(4, 2), k: int) by staff:\n    requires:\n        round(x, k) == 1 and round(x, -1) == 1 and round(x, 1.5) == 1 and round(x, 1) == 1  else bad\n",
        {},
        [
            "m.vard:11: round takes its places as a whole number literal of zero or more, as `round(x, 2)`"
        ],
    ),
    (
        "An event's lines write no insertion (\u00a71.5).",
        'event go(s: text) by staff:\n    requires:\n        "hi {s}" == "hi"  else bad\n',
        {},
        [
            "m.vard:11: a quoted text with an insertion stands in an interface, not in a line of an event or a state"
        ],
    ),
    (
        "A top-level `let` that an event reads writes no insertion (\u00a71.5).",
        'let greet(s: text) = "hi {s}"\nevent go(s: text) by staff:\n    requires:\n        greet(s) == "hi a" else bad\n',
        {},
        [
            "m.vard:12: greet holds a quoted text with an insertion, which stands in an interface; a line of an event or a state does not read it"
        ],
    ),
    (
        "A state's lines write no insertion (\u00a71.5).",
        'entity Item:\n    id: int identity\n    name: text\nstate items: set[Item]\n    invariant:\n        all i in items:\n            "hi {i.name}" == "hi a"\nevent go() by staff:\n    requires:\n        true else bad\n',
        {},
        [
            "m.vard:15: a quoted text with an insertion stands in an interface, not in a line of an event or a state"
        ],
    ),
    (
        "A refinement writes no insertion (\u00a71.5).",
        'entity Item:\n    id: int identity\n    name: text where "{value}" == "a" else bad\nstate items: set[Item]\nevent go() by staff:\n    requires:\n        true else bad\n',
        {},
        [
            "m.vard:11: a quoted text with an insertion stands in an interface, not in a line of an event or a state"
        ],
    ),
    (
        "An event's lines judge no attempt (\u00a78.6).",
        "event go() by staff:\n    requires:\n        go() admitted  else bad\n",
        {},
        [
            "m.vard:11: `admitted` judges an attempt for an interface; a line of an event or a state does not use it"
        ],
    ),
    (
        "A top-level `let` that an event reads judges no attempt (\u00a78.6).",
        "let can_go = go() admitted\nevent go() by staff:\n    requires:\n        can_go else bad\n",
        {},
        [
            "m.vard:12: can_go holds `admitted`, which stands in an interface; a line of an event or a state does not read it"
        ],
    ),
    (
        "A state's lines judge no attempt (\u00a74.8).",
        "entity Item:\n    id: int identity\nstate items: set[Item]\n    invariant:\n        go() admitted\nevent go() by staff:\n    requires:\n        true else bad\n",
        {},
        [
            "m.vard:13: `admitted` judges an attempt for an interface; a line of an event or a state does not use it"
        ],
    ),
    (
        "`actor may` of the event of the line (\u00a78.6).",
        "entity Item:\n    id: int identity\nstate items: set[Item]\nevent go() by staff:\n    requires:\n        not (actor may go)  else bad\n",
        {},
        [
            "m.vard:14: `actor may go` reads the constraints of go, which ask `actor may` of go, the event of this line: it would hold only where it does not"
        ],
    ),
    (
        "`actor may` of the event of the line through an event's `let` (\u00a78.6).",
        "event go() by staff:\n    let ok = actor may go\n    requires:\n        not ok else bad\n",
        {},
        [
            "m.vard:10: `actor may go` reads the constraints of go, which ask `actor may` of go, the event of this line: it would hold only where it does not"
        ],
    ),
    (
        "`actor may` of the event of the line through a top-level `let` (\u00a78.6).",
        "let ok = actor may go\nevent go() by staff:\n    requires:\n        not ok else bad\n",
        {},
        [
            "m.vard:12: `actor may go` reads the constraints of go, which ask `actor may` of go, the event of this line: it would hold only where it does not"
        ],
    ),
    (
        "A constraint that reads a host value is no constraint that `actor may` reads (\u00a78.6).",
        "describe H:\n    host flag: bool\nevent go() by staff:\n    requires:\n        flag and actor may go else bad\n",
        {},
        ["m.vard:13: go, admission: `may` as a condition does not lower yet"],
    ),
    (
        "A constraint that reads a parameter is no constraint that `actor may` reads (\u00a78.6).",
        "entity Item:\n    id: int identity\nstate items: set[Item]\nevent go(n: int) by staff:\n    requires:\n        n > 0 and actor may go  else bad\n",
        {},
        ["m.vard:14: go, admission: `may` as a condition does not lower yet"],
    ),
    (
        "In an event, `actor may` with arguments offers `actor may` without them.",
        "event go() by staff:\n    requires:\n        actor may go(1) else bad\n",
        {},
        [
            "m.vard:11: `actor may go` judges the actor alone and takes no arguments: write `actor may go`"
        ],
    ),
    (
        "A read through a field that the line gives a record that it builds (\u00a74.4).",
        "entity Thing:\n    id: int identity\n    n: int\nstruct Holder:\n    ref: Thing?\nstate things: set[Thing]\nevent go() by staff:\n    let h = Holder(ref: before.things[1])\n    let g = Holder(ref: Thing(id: 1, n: 4))\n    requires:\n        h.ref.n? == 4  else bad\n        g.ref.n? == 4  else bad\n        Holder(ref: Thing(id: 1, n: 4)).ref.n? == 4  else bad\n",
        {},
        [
            "m.vard:20: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly",
            "m.vard:21: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly",
        ],
    ),
    (
        "A read through a field that a `let` gives a built record (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nevent go() by staff:\n    let b = Item(id: 1, n: 3)\n    requires:\n        Holder(ref: b).ref.n? == 3 else bad\n",
        {},
        [
            "m.vard:18: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A read through a field of a nested value (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nstruct Wrap:\n    inner: Holder\nevent go() by staff:\n    requires:\n        Wrap(inner: Holder(ref: Item(id: 1, n: 3))).inner.ref.n? == 3 else bad\n",
        {},
        [
            "m.vard:19: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A read through a field that a patch gives (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\ninput P: partial Holder\nevent go() by staff:\n    requires:\n        (Holder() with (P(ref: Item(id: 1, n: 3)))).ref.n? == 3 else bad\n",
        {},
        [
            "m.vard:18: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A read through a `let` that names the field (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nevent go() by staff:\n    let g = Holder(ref: Item(id: 1, n: 3))\n    let r = g.ref\n    requires:\n        r.n? == 3 else bad\n",
        {},
        [
            "m.vard:19: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A read through a field that one branch of a choice gives a built record (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nevent go(c: bool) by staff:\n    requires:\n        (if c then Holder(ref: Item(id: 1, n: 3)) else Holder()).ref.n? == 3 else bad\n",
        {},
        [
            "m.vard:17: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A read through a field that a top-level `let` gives (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nlet wrap = Holder(ref: Item(id: 1, n: 3))\nevent go() by staff:\n    requires:\n        wrap.ref.n? == 3 else bad\n",
        {},
        [
            "m.vard:18: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A host function takes records of the state before the event (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\nevent go(i: Item, c: bool) by staff:\n    requires:\n        score(i) > 0  else bad\n    ensures:\n        after.items[i.id] == i with (n: 1)\n        score(after.items[i.id]) > 0\n        score(if c then after.items[i.id] else i) > 0\n        score(chosen) > 0\n",
        {},
        [
            "m.vard:21: parameter i of score is not optional, but `after.items[i.id]` may be missing",
            "m.vard:21: a record after the event as an argument of score: the host gives score for the records of the state before the event only",
            "m.vard:22: parameter i of score is not optional, but `after.items[i.id]` may be missing",
            "m.vard:22: a choice between records of two sources as an argument of score: the host gives score for the records of the state before the event only",
            "m.vard:23: a record of a host value as an argument of score: the host gives score for the records of the state before the event only",
        ],
    ),
    (
        "A host function takes no item of the state after the event (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nevent go() by staff:\n    requires:\n        exists before.items[1] else bad\n    ensures:\n        after.items[1] == before.items[1] with (n: 1)\n        all a in after.items:\n            score(a) > 0\n",
        {},
        [
            "m.vard:23: a record after the event as an argument of score: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A host function takes no choice by `??` between two sources (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nevent go() by staff:\n    requires:\n        exists before.items[1] and score(maybe_chosen ?? before.items[1]) > 0 else bad\n",
        {},
        [
            "m.vard:19: a choice between records of two sources as an argument of score: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A host function takes no record of a qualified host value (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nevent go() by staff:\n    requires:\n        score(H.chosen) > 0 else bad\n",
        {},
        [
            "m.vard:19: a record of a host value as an argument of score: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A host function takes no record of a host value through a definition (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nlet rate(i: Item) = score(i)\nevent go() by staff:\n    requires:\n        rate(chosen) > 0 else bad\n",
        {},
        [
            "m.vard:20: a record of a host value as an argument of score, which rate passes to it: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A definition reads its names in its own file (\u00a74.13).",
        'from "data.vard" import Data, Item\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\nevent go() by staff:\n    requires:\n        exists Data.pick(0) and score(Data.pick(0)) > 0 else bad\n',
        {
            "data.vard": "describe Data\nentity Item:\n    id: int identity\nstate items: set[Item]\nlet chosen = items[1]\nlet pick(dummy: int) = chosen\n"
        },
        [],
    ),
    (
        "A patch that names the field gives it in place of the value before (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item\ndescribe H:\n    host score(i: Item): int\n    host current: Item\ninput P: partial Holder[ref]\nevent go() by staff:\n    requires:\n        exists before.items[1] else bad\n        score((Holder(ref: current) with (P(ref: before.items[1]))).ref) > 0 else bad\n",
        {},
        [],
    ),
    (
        "`with` that gives another field gives no record to the field read through (\u00a74.4).",
        "entity Thing:\n    id: int identity\n    n: int\nentity Holder:\n    id: int identity\n    n: int\n    ref: Thing\nstate things: set[Thing]\nstate holders: set[Holder]\ndescribe H:\n    host chosen: Holder\nevent go() by staff:\n    requires:\n        (chosen with (n: 1)).ref.n == 3 else bad\n",
        {},
        [],
    ),
    (
        "A read through a chain of `let`s that names the field (\u00a74.4).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\nstruct Holder:\n    ref: Item?\nevent go() by staff:\n    let g = Holder(ref: Item(id: 1, n: 3))\n    let r = g.ref\n    let r2 = r\n    requires:\n        r2.n? == 3 else bad\n",
        {},
        [
            "m.vard:20: a read through `ref`, which the line gives a record that it builds: a field that refers to a record points into its state; give it a record of the state, or read the record that the line gives directly"
        ],
    ),
    (
        "A loop of a definition stands for its items, not for a parameter of its name (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nlet any_ok(x: Item) = some(x in items where score(x) > 0)\nevent go() by staff:\n    requires:\n        any_ok(chosen) else bad\n",
        {},
        [],
    ),
    (
        "A loop of a definition over a parameter takes the items of the argument (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\ndescribe E:\n    host extra: set[Item]\nlet any_ok(xs: set[Item]) = some(x in xs where score(x) > 0)\nevent go() by staff:\n    requires:\n        any_ok(extra) else bad\n",
        {},
        [
            "m.vard:22: a record of a host value as an argument of score, which any_ok passes to it: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A loop of a definition over a host value is reported at the definition alone (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\ndescribe E:\n    host extra: set[Item]\nlet any_ok(k: int) = some(x in extra where score(x) > k)\nevent go() by staff:\n    requires:\n        any_ok(1) else bad\n",
        {},
        [
            "m.vard:19: a record of a host value as an argument of score: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "An invariant passes no host record to a host function through a definition (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nlet rate(i: Item) = score(i)\nentity Other:\n    id: int identity\nstate others: set[Other]\n    invariant:\n        rate(chosen) > 0\nevent go() by staff:\n    requires:\n        true else bad\n",
        {},
        [
            "m.vard:22: a record of a host value as an argument of score, which rate passes to it: the host gives score for the records of the state before the event only"
        ],
    ),
    (
        "A host function's record of an entity that no state holds (\u00a74.4).",
        "entity Loose:\n    id: int identity\ndescribe H:\n    host f(x: int): Loose\nevent go() by staff:\n    requires:\n        exists f(1) else bad\n",
        {},
        [
            "m.vard:12: host function f refers to a record of Loose, and no state holds Loose records: a reference points into one state"
        ],
    ),
    (
        "A field of an enum value that refers to an entity that no state holds (\u00a74.4).",
        'entity Loose:\n    id: int identity\nenum E:\n    a\n    b:\n        ref: Loose\nevent go(e: E) by staff:\n    requires:\n        e == "a" else bad\n',
        {},
        [
            "m.vard:14: field E.b.ref refers to a record of Loose, and no state holds Loose records: a reference points into one state"
        ],
    ),
    (
        "A qualified top-level `let` that an event reads writes no insertion (\u00a71.5).",
        'from "a.vard" import A\nevent go() by staff:\n    requires:\n        A.hi == "hello 1" else bad\n',
        {"a.vard": 'describe A\nlet hi = "hello {1}"\n'},
        [
            "m.vard:12: A.hi holds a quoted text with an insertion, which stands in an interface; a line of an event or a state does not read it"
        ],
    ),
    (
        "A loop whose name is the name of what it ranges over reads that outside the loop (\u00a74.13).",
        "entity Item:\n    id: int identity\n    n: int\nstate items: set[Item]\ndescribe H:\n    host score(i: Item): int\n    host chosen: Item\n    host maybe_chosen: Item?\nlet f(x: set[Item]) = some(x in x where score(x) > 0)\nevent go() by staff:\n    requires:\n        f(before.items) else bad\n",
        {},
        [],
    ),
    (
        "A field of a value of an enum that nothing names refers to an entity that no state holds (\u00a74.4).",
        "entity Loose:\n    id: int identity\nenum E:\n    a\n    b:\n        ref: Loose\nevent go() by staff:\n    requires:\n        true else bad\n",
        {},
        [
            "m.vard:14: field E.b.ref refers to a record of Loose, and no state holds Loose records: a reference points into one state"
        ],
    ),
    (
        "A code's parameter refers to no record with a key of several fields (\u00a74.6).",
        "codes:\n    gone(m: Member) blocked\nentity Member:\n    g: int identity\n    u: int identity\nstate members: set[Member]\nevent go() by staff:\n    requires:\n        true  else bad\n",
        {},
        ["m.vard:10: a value cannot refer to Member, whose key has several fields"],
    ),
    (
        "A line gives a field group of an input and one of its fields (\u00a74.9).",
        "entity Box:\n    id: int identity\n    group size:\n        w: int\n        h: int\ninput BP: partial Box[-id]\nstate boxes: set[Box]\nevent go(id: int) by staff:\n    requires:\n        BP(size: Box.size(w: 1, h: 2), w: 3) == BP(w: 3)  else bad\n",
        {},
        [
            "m.vard:18: w is a field of the group size, which this line gives too: give w once, in size or on its own"
        ],
    ),
]


class Refusals(ProjectCase):
    def problems(self, files: dict[str, str], entry: str) -> list[str]:
        code, out, err = self.run_in(files, ".", "check", entry)
        self.assertEqual(err, "")
        said = [line.strip() for line in out.splitlines() if line.startswith("   ")]
        self.assertEqual(code, 1 if "problems: 0" not in out else 0, out)
        return said

    def test_each_contract_case(self):
        for shows, body, said in CONTRACTS:
            with self.subTest(shows):
                files = {"c.md": CONTRACT + body + "```\n"}
                self.assertEqual(self.problems(files, "c.md"), said)

    def test_each_model_case(self):
        for shows, body, other, said in MODELS:
            with self.subTest(shows):
                files = {"m.vard": MODEL + body, **other}
                self.assertEqual(self.problems(files, "m.vard"), said)


if __name__ == "__main__":
    unittest.main()
