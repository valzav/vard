# Constructs that Vard runs

An executable probe for the constructs of an event that the lowering to Datalog could not run and that Vard runs since the evaluator decides an attempt. The model is [runs.vard](runs.vard), whose events each hold the constructs of one group below. [language-reference.md §13](../../docs/language-reference.md#13-what-vard-cannot-run-yet) lists what Vard cannot run yet.

Run from the repository root:

```sh
uv run vard scenarios --mutate tests/scenarios/runs.vard tests/scenarios/runs.md
```

`--mutate` takes out each contribution of a line, each value of an argument of a code or of an effect, each effect, and each check of the state after an event in turn and reports one that no scenario detects.

## The base

The attempt tests the text `plain text` for the part `plain`.

```toml
# base: runs
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[state.cards]

[attempt]
actor = "staff"
event = "tests"

[attempt.args]
title = "plain text"
part = "plain"
flag = true
```

```toml
name = "Default deny decides an attempt without an actor"
base = "runs"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A test of a text as a value

`starts_with`, `ends_with`, `contains`, and `made_of` each give `true` or `false` where a line reads a value, and a missing value where a text that they read is missing ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). The event `tests` compares each with a `bool`.

```toml
name = "A text that contains the part, starts with it, and is of letters and spaces"
base = "runs"
expect = "admitted"
```

```toml
name = "`contains` gives true, which is not the flag"
base = "runs"
expect = "unlike"
sites = [97]
contributions = ["unlike", "not_plain"]
set = { "attempt.args" = { title = "plain text", part = "plain", flag = false } }
```

```toml
name = "`contains` gives false, which is the flag"
base = "runs"
expect = "admitted"
set = { "attempt.args" = { title = "words", part = "x", flag = false } }
```

```toml
name = "`starts_with` and `ends_with` give the same value"
base = "runs"
expect = "no_start"
sites = [98]
set = { "attempt.args" = { title = "a plain b", part = "plain", flag = true } }
```

```toml
name = "A part at the end of the text"
base = "runs"
expect = "admitted"
set = { "attempt.args" = { title = "very plain", part = "plain", flag = true } }
```

```toml
name = "`made_of` gives false for a text with a digit"
base = "runs"
expect = "not_plain"
sites = [99]
set = { "attempt.args" = { title = "plain 2", part = "plain", flag = true } }
```

A test of a text carries a missing text into its result ([language-reference.md §5.3](../../docs/language-reference.md#53-presence-in-an-application-model)). The event `tells` gives each test to a parameter of a code that may be missing.

```toml
name = "Each test of a text is an argument of the code"
base = "runs"
expect = "told"
sites = [103]
arguments = ["told(true, false, true)"]
set = { "attempt.event" = "tells", "attempt.args" = { title = "a1", part = "a", quiet = false } }
```

```toml
name = "Each test says what it finds"
base = "runs"
expect = "told"
sites = [103]
arguments = ["told(true, true, false)"]
set = { "attempt.event" = "tells", "attempt.args" = { title = "a-b", part = "b", quiet = false } }
```

```toml
name = "A test of a missing text is missing"
base = "runs"
expect = "told"
sites = [103]
arguments = ["told(absent, absent, absent)"]
set = { "attempt.event" = "tells", "attempt.args" = { part = "a", quiet = false } }
```

```toml
name = "A line that holds reports nothing"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "tells", "attempt.args" = { part = "a", quiet = true } }
```

```toml
name = "Default deny decides an attempt of tells without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "tells", "attempt.args" = { part = "a", quiet = true } }
unset = ["attempt.actor"]
```

## `in` between an `int` and a `decimal`

A whole number and a decimal are the same item where their values are equal ([language-reference.md §5.4](../../docs/language-reference.md#54-decimals)): 2 is in a list that holds 2.00. The event `members` reads a parameter, a `let` name, and a list of literals.

```toml
name = "2 is in a list of decimals that holds 2.00, and 2.00 in a list of whole numbers that holds 2"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "members", "attempt.args" = { n = 2, d = "2.00", ns = [1, 2], ds = ["2.00", "3.0"] } }
```

```toml
name = "2 is not in a list of decimals without it"
base = "runs"
expect = "no_number"
sites = [107]
set = { "attempt.event" = "members", "attempt.args" = { n = 2, d = "2.00", ns = [1, 2], ds = ["2.5"] } }
```

```toml
name = "2.00 is not in a list of whole numbers without 2"
base = "runs"
expect = "no_amount"
sites = [108]
set = { "attempt.event" = "members", "attempt.args" = { n = 2, d = "2.00", ns = [1, 3], ds = ["2.00", "3.0"] } }
```

```toml
name = "3.00 is not in the list of a `let` name without 3"
base = "runs"
expect = "not_listed"
sites = [109]
set = { "attempt.event" = "members", "attempt.args" = { n = 2, d = "3.00", ns = [1, 2, 3], ds = ["2.00", "3.0"] } }
```

```toml
name = "3 is in a list of decimal literals that holds 3.0"
base = "runs"
expect = "no_half"
sites = [110]
set = { "attempt.event" = "members", "attempt.args" = { n = 3, d = "2.00", ns = [1, 2], ds = ["2.00", "3.0"] } }
```

```toml
name = "Default deny decides an attempt of members without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "members", "attempt.args" = { n = 2, d = "2.00", ns = [1, 2], ds = ["2.00", "3.0"] } }
unset = ["attempt.actor"]
```

## Arguments by name

A call of a definition and an effect give an argument by position or as `name: value`: those by position first, then those by name in any order ([language-reference.md §2.6](../../docs/language-reference.md#26-definitions)). The event `named` gives `between` its second and third parameters by name, in the other order, and gives the action `log` both.

```toml
name = "2 is between 1 and 5, 3 times 2 is below 12, and 2 times 2 is inside"
base = "runs"
expect = "admitted"
transition = "conforms"
effects = ['log(2, "seen")']
set = { "attempt.event" = "named", "attempt.args" = { n = 2 } }
```

```toml
name = "The event states no state, so a ticket after it breaks the frame of the tickets"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "An item after it breaks the frame of the items"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf after it breaks the frame of the shelves"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A tray after it breaks the frame of the trays"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 }, "after.trays.9" = { marks = [], tags = [] } }
```

```toml
name = "A card after it breaks the frame of the cards"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 }, "after.cards.9" = { n = 1, marks = [] } }
```

```toml
name = "7 is not between 1 and 5"
base = "runs"
expect = "outside"
sites = [114]
contributions = ["outside", "not_scaled", "not_inside"]
set = { "attempt.event" = "named", "attempt.args" = { n = 7 } }
```

```toml
name = "3 times 4 is not below 12"
base = "runs"
expect = "not_scaled"
sites = [115]
set = { "attempt.event" = "named", "attempt.args" = { n = 4 } }
```

```toml
name = "2 times 3 is not inside"
base = "runs"
expect = "not_inside"
sites = [116]
set = { "attempt.event" = "named", "attempt.args" = { n = 3 } }
```

```toml
name = "Default deny decides an attempt of named without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "named", "attempt.args" = { n = 2 } }
unset = ["attempt.actor"]
```

## A number literal outside 32 bits

A number inside a line that no field and no parameter takes has no limit of size ([language-reference.md §5.4](../../docs/language-reference.md#54-decimals)). The event `wide` compares two such literals, chooses between two, and gives one where a parameter is missing.

```toml
name = "4294967295 is below 4294967296"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "wide", "attempt.args" = { n = 1 } }
```

```toml
name = "The line refuses where its second half does not hold"
base = "runs"
expect = "not_above"
sites = [122]
set = { "attempt.event" = "wide", "attempt.args" = { n = 9 } }
```

```toml
name = "The second comparison of two literals does not hold"
base = "runs"
expect = "not_below"
sites = [123]
set = { "attempt.event" = "wide", "attempt.args" = { n = 8 } }
```

```toml
name = "A choice between two literals gives the first"
base = "runs"
expect = "not_wide"
sites = [124]
set = { "attempt.event" = "wide", "attempt.args" = { n = 0 } }
```

```toml
name = "A parameter that is given stands before the literal"
base = "runs"
expect = "not_filled"
sites = [125]
set = { "attempt.event" = "wide", "attempt.args" = { n = 1, m = 0 } }
```

```toml
name = "Default deny decides an attempt of wide without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "wide", "attempt.args" = { n = 1 } }
unset = ["attempt.actor"]
```

## A text literal for a date or a timestamp

A text literal stands for a date or a timestamp where a line compares it with one, tests it with `in`, gives it after `??`, or gives it to a field or a parameter of that type ([language-reference.md §4.4](../../docs/language-reference.md#44-types)). A timestamp is a moment, so two spellings of one moment at two offsets are one value. The event `dated` reads such literals in its requirements, gives two to a code, and gives two to the record that it adds.

```toml
name = "A ticket with the date and the moment that the event writes"
base = "runs"
expect = "admitted"
transition = "conforms"
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A ticket at the same clock time of another offset is another moment"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [135]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T00:00:00Z" } }
```

```toml
name = "A second ticket that the event does not state breaks the frame of the tickets"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" }, "after.tickets.2" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "An item beside the ticket breaks the frame of the items"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the ticket breaks the frame of the shelves"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A tray beside the ticket breaks the frame of the trays"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" }, "after.trays.9" = { marks = [], tags = [] } }
```

```toml
name = "A card beside the ticket breaks the frame of the cards"
base = "runs"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" }, "after.cards.9" = { n = 1, marks = [] } }
```

```toml
name = "The date is the date of the literal"
base = "runs"
expect = "early"
sites = [129]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2025-12-31", at = "2026-11-03T09:59:59Z" } }
```

```toml
name = "The date is in the list of literals"
base = "runs"
expect = "off_day"
sites = [130]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-03-01", at = "2026-11-03T09:59:59Z" } }
```

```toml
name = "The moment is the moment of the literal, written at another offset"
base = "runs"
expect = "late"
sites = [131]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T05:00:00-05:00" } }
```

```toml
name = "A date that is given stands before the literal"
base = "runs"
expect = "unset_day"
sites = [132]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z", fallback = "2026-05-06" } }
```

```toml
name = "A code takes the date and the moment of two literals"
base = "runs"
expect = "then_at"
sites = [133]
arguments = ['then_at("2026-07-07", "2026-07-06T23:00:00+00:00")']
set = { "attempt.event" = "dated", "attempt.args" = { id = 9, due = "2026-01-01", at = "2026-11-03T09:59:59Z" } }
```

```toml
name = "Default deny decides an attempt of dated without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "dated", "attempt.args" = { id = 1, due = "2026-01-01", at = "2026-11-03T09:59:59Z" } }
unset = ["attempt.actor"]
```

## A choice between records of two sources

An `if` chooses between a record that the response holds and a stored record, and between a record before the event and the record after it ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). The event `chooses` raises `n` of every item, reads `n` of the response's item or of the stored one, and reads the peer of the item after the event or before it. Each item is the peer of the other.

```toml
# base: records
[state.tickets]

[state.trays]

[state.shelves]

[state.items.1]
n = 5
peer = 2

[state.items.2]
n = 10
peer = 1

[state.cards]

[attempt]
actor = "staff"
event = "chooses"

[attempt.args]
id = 1
fresh = true
want = 6
far = 11

[response.item]
id = 1
n = 6
peer = 2

[after.tickets]

[after.trays]

[after.cards]

[after.shelves]

[after.items.1]
n = 6
peer = 2

[after.items.2]
n = 11
peer = 1
```

```toml
name = "The item of the response, and the peer of the item after the event"
base = "records"
expect = "admitted"
transition = "conforms"
```

```toml
name = "The stored item, and the peer of the item before the event"
base = "records"
expect = "admitted"
transition = "conforms"
set = { "attempt.args" = { id = 1, fresh = false, want = 5, far = 10 } }
```

```toml
name = "The item of the response holds another number"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [145]
set = { "response.item.n" = 7 }
```

```toml
name = "The stored item holds another number than the response's"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [145]
set = { "attempt.args" = { id = 1, fresh = false, want = 6, far = 10 } }
```

```toml
name = "The peer after the event holds another number than the peer before"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [146]
set = { "attempt.args.far" = 10 }
```

```toml
name = "The peer before the event holds another number than the peer after"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [146]
set = { "attempt.args" = { id = 1, fresh = false, want = 5, far = 11 } }
```

```toml
name = "An item that the event does not raise"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [144]
set = { "attempt.args" = { id = 1, fresh = false, want = 5, far = 10 }, "after.items.2.n" = 10 }
```

```toml
name = "A response without the item"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [139]
set = { "attempt.args" = { id = 1, fresh = false, want = 5, far = 10 } }
unset = ["response.item"]
```

```toml
name = "A third item that the event does not state breaks the frame of the items"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.items.3" = { n = 1, peer = 1 } }
```

```toml
name = "A ticket beside the items breaks the frame of the tickets"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A shelf beside the items breaks the frame of the shelves"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A tray beside the items breaks the frame of the trays"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.trays.9" = { marks = [], tags = [] } }
```

```toml
name = "A card beside the items breaks the frame of the cards"
base = "records"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.9" = { n = 1, marks = [] } }
```

```toml
name = "No item has the key"
base = "records"
expect = "no_item"
sites = [141]
set = { "attempt.args.id" = 3 }
unset = ["after", "response"]
```

```toml
name = "Default deny decides an attempt of chooses without an actor"
base = "records"
expect = "denied"
sites = [63]
unset = ["attempt.actor", "after", "response"]
```

## A list or a set of values as a value

A `let` names a set of values that a line writes out, and a call gives one to a parameter. `==` and `!=` compare two lists, which are equal where they hold the same items in the same order, and two sets of values, which are equal where they hold the same items ([language-reference.md §5.1](../../docs/language-reference.md#51-sorts)). The event `gathers` reads the set `allowed`, gives a set to the definition `among`, compares two lists that its attempt gives, compares one with a list that the line writes, and compares the set of the items of one with a set that the line writes.

```toml
name = "2.0 is in the set of a `let` name and in the set that the call gives"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 3], ys = [1, 3] } }
```

```toml
name = "3.5 is in the set of the `let` name and not in the set that the call gives"
base = "runs"
expect = "not_among"
sites = [151]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "3.5", xs = [1, 3], ys = [1, 3] } }
```

```toml
name = "4.5 is not in the set of the `let` name"
base = "runs"
expect = "not_allowed"
sites = [150]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "4.5", xs = [1, 3], ys = [1, 3] } }
```

```toml
name = "Two lists of the same items in another order are two lists"
base = "runs"
expect = "not_same"
sites = [152]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 3], ys = [3, 1] } }
```

```toml
name = "A list is the list that the line writes"
base = "runs"
expect = "turned"
sites = [153]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [3, 1], ys = [3, 1] } }
```

```toml
name = "The set of a list's items has no order and holds each item once"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [3, 1, 3], ys = [3, 1, 3] } }
```

```toml
name = "A list that repeats an item is itself, and its set holds the item once"
base = "runs"
expect = "admitted"
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 3, 3], ys = [1, 3, 3] } }
```

```toml
name = "A list is not a longer list that starts with it"
base = "runs"
expect = "not_same"
sites = [152]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 3], ys = [1, 3, 3] } }
```

```toml
name = "The set of a list with another item is another set"
base = "runs"
expect = "not_set"
sites = [154]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 2], ys = [1, 2] } }
```

```toml
name = "Default deny decides an attempt of gathers without an actor"
base = "runs"
expect = "denied"
sites = [63]
set = { "attempt.event" = "gathers", "attempt.args" = { n = "2.0", xs = [1, 3], ys = [1, 3] } }
unset = ["attempt.actor"]
```

## A number that a line computes where an `int` is read

A whole number that a line computes names a record by its key and is an argument of a host function ([language-reference.md §5.4](../../docs/language-reference.md#54-decimals)). The event `computes` reads the item `n + 1`, the item whose key a choice between a product and a rounded decimal gives, and the host function `known` of `n + 1`.

```toml
# base: computed
[state.tickets]

[state.trays]

[state.shelves]

[state.items.6]
n = 1
peer = 6

[host]
known = [[5, true], [6, true]]

[state.cards]

[attempt]
actor = "staff"
event = "computes"

[attempt.args]
n = 5
d = "6.0"
flag = false
```

```toml
name = "A sum and a rounded decimal name an item, and a sum is the argument of a host function"
base = "computed"
expect = "admitted"
```

```toml
name = "A sum that is the key of no item names none"
base = "computed"
expect = "no_next"
sites = [161]
set = { "attempt.args.n" = 4 }
```

```toml
name = "A product that is the key of no item names none"
base = "computed"
expect = "no_other"
sites = [162]
set = { "attempt.args.flag" = true }
```

```toml
name = "A product names the item whose key it is"
base = "computed"
expect = "admitted"
set = { "attempt.args.flag" = true, "attempt.args.n" = 3, "host.known" = [[4, true]], "state.items" = { 4 = { n = 1, peer = 4 }, 6 = { n = 1, peer = 6 } } }
```

```toml
name = "A decimal that rounds to the key of no item names none"
base = "computed"
expect = "no_other"
sites = [162]
set = { "attempt.args.d" = "6.5" }
```

```toml
name = "The host function answers for the sum"
base = "computed"
expect = "not_known"
sites = [163]
set = { "host.known" = [[5, true], [6, false]] }
```

```toml
name = "A sum beyond 32 bits as a key is an evaluation error"
base = "computed"
expect = "error"
# The key at 161 errs on its own: the call at 163 errs too, so both sites are stated.
sites = [161, 163]
set = { "attempt.args.n" = 2147483647 }
```

```toml
name = "A host function without a row for the sum is an evaluation error"
base = "computed"
expect = "error"
set = { "host.known" = [[5, true]] }
```

```toml
name = "Default deny decides an attempt of computes without an actor"
base = "computed"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## `count`, a filter, and `sum` over a list or a set of values

`count` and `sum` read each position of a list, so a value that the list repeats counts at each, and each distinct item of a set. A filter of a list is a list of the items that it keeps, in their order ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). The event `counts` reads a list parameter, the set `allowed` that a `let` names, and a list and a set field of a struct argument.

```toml
# base: counted
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[state.cards]

[attempt]
actor = "staff"
event = "counts"

[attempt.args]
n = "2.5"
xs = [2, 2, 1]

[attempt.args.b]
sizes = [1, 1, 2]
tags = ["a"]
```

```toml
name = "A list counts a value at each of its positions, and a set counts it once"
base = "counted"
expect = "admitted"
```

```toml
name = "A filter of a list keeps the positions whose values pass"
base = "counted"
expect = "too_few"
sites = [171]
set = { "attempt.args.xs" = [2, 1, 1] }
```

```toml
name = "A sum over a list adds a repeated value at each position, and a code carries the sum and the count"
base = "counted"
expect = "heavy"
sites = [172]
arguments = ["heavy(12, 3)"]
set = { "attempt.args.xs" = [5, 5, 2] }
```

```toml
name = "A filter of a set that a let names keeps the items above the parameter"
base = "counted"
expect = "not_one"
sites = [173]
set = { "attempt.args.n" = "1.0" }
```

```toml
name = "A sum over a set that a let names adds a product of each item"
base = "counted"
expect = "too_much"
sites = [174]
set = { "attempt.args.n" = "3.0" }
```

```toml
name = "A list field of a struct argument counts its repeats, and its set counts them once"
base = "counted"
expect = "repeated"
sites = [175]
set = { "attempt.args.b.sizes" = [1, 1, 1] }
```

```toml
name = "A set field of a struct argument counts its items"
base = "counted"
expect = "admitted"
set = { "attempt.args.b.sizes" = [1, 1, 1], "attempt.args.b.tags" = ["a", "b"] }
```

```toml
name = "A sum beyond 32 bits that a code takes as an int is an evaluation error"
base = "counted"
expect = "error"
set = { "attempt.args.xs" = [2147483647, 2] }
```

```toml
name = "Default deny decides an attempt of counts without an actor"
base = "counted"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A host value that gives a list or a set of values

A snapshot gives a host value that is a list or a set of values as a list, and a host function gives one in each of its rows, after the arguments ([cli.md](../../docs/cli.md#application-snapshots)). A line reads it as it reads any other list or set of values: each position of a list, and each distinct item of a set. The event `feeds` reads a list that a function gives, a set that a value gives, and a list of an optional type.

```toml
# base: fed
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[host]
sizes = [[1, [2, 2]], [2, [3]]]
marks = ["a", "b", "a"]
extra = [[1, [4]]]

[state.cards]

[attempt]
actor = "staff"
event = "feeds"

[attempt.args]
n = 1
mark = "a"
```

```toml
name = "A list that a host function gives counts a value at each of its positions"
base = "fed"
expect = "admitted"
```

```toml
name = "A list of one item is too short"
base = "fed"
expect = "too_short"
sites = [184]
set = { "host.sizes" = [[1, [2]], [2, [3]]] }
```

```toml
name = "An empty list that a host function gives is a list without an item"
base = "fed"
expect = "too_short"
sites = [184]
set = { "host.sizes" = [[1, []], [2, [3]]] }
```

```toml
name = "A sum over a host list adds a repeated value at each position, and a code carries the sum and the count"
base = "fed"
expect = "heavy"
sites = [185]
arguments = ["heavy(12, 3)"]
set = { "host.sizes" = [[1, [5, 5, 2]], [2, [3]]] }
```

```toml
name = "A set that a host value gives holds no other mark"
base = "fed"
expect = "no_mark"
sites = [186]
set = { "attempt.args.mark" = "c" }
```

```toml
name = "A filter of a host list keeps each position whose value the list of another argument holds"
base = "fed"
expect = "shared"
sites = [187]
set = { "host.sizes" = [[1, [2, 2]], [2, [2]]] }
```

```toml
name = "A list of an optional type that the host gives with two items is not single"
base = "fed"
expect = "not_single"
sites = [188]
set = { "host.extra" = [[1, [4, 4]]] }
```

```toml
name = "An empty list of an optional type is there, and it holds no item"
base = "fed"
expect = "not_single"
sites = [188]
set = { "host.extra" = [[1, []]] }
```

```toml
name = "A list of an optional type that the host does not give is missing"
base = "fed"
expect = "admitted"
absent = { "host.extra" = [[1]] }
```

```toml
name = "A host function without a row for an argument that a filter reads is an evaluation error"
base = "fed"
expect = "error"
set = { "host.sizes" = [[1, [2, 2]]] }
```

```toml
name = "Default deny decides an attempt of feeds without an actor"
base = "fed"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A list or a set of values that a line builds

A line writes out a list or a set with an item that it computes, joins two lists or two sets with `+`, and chooses one of two with `if` or with `??` ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). Each of them is a list or a set of values, and a line reads it as it reads any other: the event `builds` tests membership, counts, sums, and compares. The list that `+` gives holds the items of its left side and then those of its right side, so a value that both hold counts twice, and the set that it gives holds a value of both once. `??` reads its right side only where its left side is missing: an empty list is a value.

```toml
# base: built
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[host]
extra = [[2, [7, 7]]]

[state.cards]

[attempt]
actor = "staff"
event = "builds"

[attempt.args]
n = 2
flag = true
xs = [2, 3]
ys = [3]
```

```toml
name = "A list and a set with items that the line computes, a join, and a choice are read as values"
base = "built"
expect = "admitted"
```

```toml
name = "A list that a line writes out holds the value that it computes for each item"
base = "built"
expect = "not_built"
sites = [192]
set = { "attempt.args.n" = 3, "host.extra" = [[3, [7, 7]]] }
```

```toml
name = "A set that a line writes out counts each value that its items compute, where no two compute one"
base = "built"
expect = "not_distinct"
sites = [193]
set = { "attempt.args.n" = 9, "host.extra" = [[9, [7, 7]]] }
```

```toml
name = "A join of two lists counts a value that both hold at each position, and a code carries its sum and its count"
base = "built"
expect = "heavy"
sites = [194]
arguments = ["heavy(11, 4)"]
set = { "attempt.args.ys" = [3, 3] }
```

```toml
name = "A join of two sets counts a value that only its left side holds"
base = "built"
expect = "not_united"
sites = [195]
set = { "attempt.args.xs" = [2, 3, 4], "attempt.args.ys" = [] }
```

```toml
name = "A join of two sets holds a value that only its right side holds, and `if` reads the list after `else`"
base = "built"
expect = "admitted"
set = { "attempt.args.xs" = [3, 3], "attempt.args.ys" = [2], "attempt.args.flag" = false }
```

```toml
name = "An `if` whose condition does not hold reads the list after `else`"
base = "built"
expect = "not_chosen"
sites = [196]
set = { "attempt.args.flag" = false }
```

```toml
name = "`??` reads its left side where the host gives the list"
base = "built"
expect = "not_fallback"
sites = [197]
set = { "host.extra" = [[2, [5]]] }
```

```toml
name = "An empty list is a value, so `??` does not read its right side"
base = "built"
expect = "not_fallback"
sites = [197]
set = { "host.extra" = [[2, []]] }
```

```toml
name = "`??` reads the list that the line writes out where the host gives none"
base = "built"
expect = "admitted"
absent = { "host.extra" = [[2]] }
```

```toml
name = "Default deny decides an attempt of builds without an actor"
base = "built"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A field of a struct that is an item of a list or a set

A line reads a field of a struct that a list or a set holds as an item, under `sum`, `some`, `all`, and a filter: a value, a field that may be missing, the items of a list or a set field, and a field of a struct that the item holds ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). The list is a parameter, a host value, or a join of the two.

```toml
# base: read
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[host]
held = [{ qty = 2, price = "1.00" }]

[state.cards]

[attempt]
actor = "staff"
event = "reads"

[attempt.args]
n = 4
rows = [{ qty = 2, price = "1.50", note = "n", part = { a = 7 } }, { qty = 3, price = "2.00", marks = [4, 4, 6], parts = [{ a = 1 }, { a = 1 }] }]
```

```toml
name = "A line reads a value, a missing field, a struct, and the items of a list and of a set of each item"
base = "read"
expect = "admitted"
```

```toml
name = "A sum reads a field of each item, and a code carries it"
base = "read"
expect = "few"
sites = [216]
arguments = ["few(5)"]
set = { "attempt.args.n" = 5 }
```

```toml
name = "A sum multiplies two fields of each item"
base = "read"
expect = "not_priced"
sites = [217]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.00", note = "n", part = { a = 7 } }, { qty = 3, price = "2.00", marks = [4, 4, 6], parts = [{ a = 1 }, { a = 1 }] }] }
```

```toml
name = "A field that an item leaves out is missing"
base = "read"
expect = "no_note"
sites = [218]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.50", note = "n", part = { a = 7 } }, { qty = 3, note = "m", price = "2.00", marks = [4, 4, 6], parts = [{ a = 1 }, { a = 1 }] }] }
```

```toml
name = "A line reads a field of the struct that a field of an item holds"
base = "read"
expect = "not_parted"
sites = [219]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.50", note = "n", part = { a = 0 } }, { qty = 3, price = "2.00", marks = [4, 4, 6], parts = [{ a = 1 }, { a = 1 }] }] }
```

```toml
name = "A sum over the list field of an item reads two equal structs at their positions"
base = "read"
expect = "not_summed"
sites = [222]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.50", note = "n", part = { a = 7 } }, { qty = 3, price = "2.00", marks = [4, 4, 6], parts = [{ a = 2 }, { a = 2 }] }] }
```

```toml
name = "`in` reads the set field of each item"
base = "read"
expect = "not_marked"
sites = [223]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.50", note = "n", part = { a = 7 } }, { qty = 3, price = "2.00", marks = [5], parts = [{ a = 1 }, { a = 1 }] }] }
```

```toml
name = "A set field that an item leaves out is the empty set of its default, and each item that holds the value counts"
base = "read"
expect = "not_marked"
sites = [223]
set = { "attempt.args.rows" = [{ qty = 2, price = "1.50", note = "n", marks = [4], part = { a = 7 } }, { qty = 3, price = "2.00", marks = [4, 4, 6], parts = [{ a = 1 }, { a = 1 }] }] }
```

```toml
name = "A sum reads a field of the items of a join of a host list and a parameter"
base = "read"
expect = "not_held"
sites = [224]
set = { "host.held" = [{ qty = 3, price = "1.00" }] }
```

```toml
name = "Default deny decides an attempt of reads without an actor"
base = "read"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A set parameter, and a list or a set that `with` gives a field

An event parameter that is a set of values holds each item once, however often a snapshot writes it ([cli.md](../../docs/cli.md#vard-decide)). A line reads it as it reads a set field, and an effect under `all` is performed for each item. A defining line gives a set field the items of a join, and a list field its items at their positions ([language-reference.md §6](../../docs/language-reference.md#6-transitions-and-the-frame-rule)).

```toml
# base: give
[state.tickets]

[state.trays]

[state.items]

[state.shelves.1]
tags = ["a"]
marks = [4]

[state.cards]

[attempt]
actor = "staff"
event = "gives"

[attempt.args]
id = 1
n = 5
tags = ["b", "c", "b"]
```

```toml
name = "The set field takes the items of the parameter, the list field the two that the line adds, and each item of the set gives an effect"
base = "give"
expect = "admitted"
transition = "conforms"
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] } }
```

```toml
name = "A shelf that the state does not hold"
base = "give"
expect = "no_shelf"
sites = [235]
set = { "attempt.args.id" = 2 }
```

```toml
name = "A set holds an item once, however often the snapshot writes it"
base = "give"
expect = "not_tagged"
sites = [236]
set = { "attempt.args.tags" = ["b", "b"] }
```

```toml
name = "`not in` reads the list field of the record"
base = "give"
expect = "not_counted"
sites = [237]
set = { "attempt.args.n" = 4 }
```

```toml
name = "A set field without an item of the parameter is another set"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [239]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b"], marks = [4, 5, 5] } }
```

```toml
name = "A set field with an item more is another set"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [239]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c", "d"], marks = [4, 5, 5] } }
```

```toml
name = "A list field holds an item that the line adds twice at two positions"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [239]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5] } }
```

```toml
name = "A list field in another order is another list"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [239]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [5, 4, 5] } }
```

```toml
name = "A second shelf that the event does not state breaks the frame of the shelves"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] }, "state.shelves.2" = { tags = [], marks = [] }, "after.shelves.2" = { tags = ["x"], marks = [] } }
```

```toml
name = "A ticket beside the shelf breaks the frame of the tickets"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the shelf breaks the frame of the trays"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] }, "after.trays.9" = { marks = [], tags = [] } }
```

```toml
name = "A card beside the shelf breaks the frame of the cards"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] }, "after.cards.9" = { n = 1, marks = [] } }
```

```toml
name = "An item beside the shelf breaks the frame of the items"
base = "give"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
effects = ['log(1, "b")', 'log(1, "c")']
set = { "after.shelves.1" = { tags = ["a", "b", "c"], marks = [4, 5, 5] }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "Default deny decides an attempt of gives without an actor"
base = "give"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## `==` on two lists and on two sets of structs or of lists

Two lists are equal where they hold the same items in the same order, and two sets where they hold the same items ([language-reference.md §5.1](../../docs/language-reference.md#51-sorts)). An item that is a struct is equal to another field by field, where a field that a snapshot leaves out has its default, a decimal is the number that it writes, and a set field holds each item once. An item that is a list is equal to another item by item. The lists and sets are parameters, a host value, and a filter.

```toml
# base: compare
[state.tickets]

[state.trays]

[state.shelves]

[state.items]

[host]
held = [{ qty = 2, price = "1.00" }, { qty = 1, price = "2.50", parts = [{ a = 1 }], marks = [1, 2] }]

[state.cards]

[attempt]
actor = "staff"
event = "compares"

[attempt.args]
n = 0
rows = [{ qty = 2, price = "1.0", parts = [], marks = [] }, { marks = [2, 1, 1], parts = [{ a = 1 }], price = "2.5", qty = 1 }]
more = [{ qty = 1, price = "2.50", parts = [{ a = 1 }], marks = [1, 2] }, { qty = 2, price = "1.00" }]
parts = [{ a = 1 }, { a = 2, b = "x" }, { a = 1 }]
grid = [[1, 2], []]
other = [["1.0", 2], []]
```

```toml
name = "Two lists of structs with equal items in the same order, two sets of structs, and two lists of lists are equal"
base = "compare"
expect = "admitted"
```

```toml
name = "The same structs in another order are another list"
base = "compare"
expect = "not_equal"
sites = [252]
set = { "host.held" = [{ qty = 1, price = "2.50", parts = [{ a = 1 }], marks = [1, 2] }, { qty = 2, price = "1.00" }] }
```

```toml
name = "A list with one struct less is another list"
base = "compare"
expect = "not_equal"
sites = [252]
set = { "host.held" = [{ qty = 2, price = "1.00" }] }
```

```toml
name = "A struct whose list field holds another item is another struct"
base = "compare"
expect = "not_equal"
sites = [252]
set = { "host.held" = [{ qty = 2, price = "1.00" }, { qty = 1, price = "2.50", parts = [{ a = 1, b = "y" }], marks = [1, 2] }] }
```

```toml
name = "`!=` does not hold for two lists of equal structs"
base = "compare"
expect = "not_other"
sites = [253]
set = { "attempt.args.more" = [{ qty = 2, price = "1.00" }, { qty = 1, price = "2.50", parts = [{ a = 1 }], marks = [1, 2] }] }
```

```toml
name = "A set of structs without one of its items is another set"
base = "compare"
expect = "not_both"
sites = [254]
set = { "attempt.args.n" = 1 }
```

```toml
name = "A list of lists with another number is another list"
base = "compare"
expect = "not_grid"
sites = [255]
set = { "attempt.args.other" = [["1.0", "2.5"], []] }
```

```toml
name = "A list of lists in another order is another list"
base = "compare"
expect = "not_grid"
sites = [255]
set = { "attempt.args.other" = [[], [1, 2]] }
```

```toml
name = "Default deny decides an attempt of compares without an actor"
base = "compare"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A struct or a record with a list or a set field under `==`, and the items of such a field of a value that a line builds

Two structs and two records are equal field by field, a list field as two lists are and a set field as two sets are ([language-reference.md §5.1](../../docs/language-reference.md#51-sorts)). A line reads the items of a list or a set field of a record that `with` builds, the field that `with` gives as the one that it leaves, and of a choice between a struct and one that a constructor builds.

```toml
# base: match
[state.tickets]

[state.trays]

[state.items]

[state.shelves.1]
tags = ["a", "b"]
marks = [1, 2]

[state.cards]

[attempt]
actor = "staff"
event = "matches"

[attempt.args]
id = 1
n = 2
flag = true
lot = { sizes = [3, 4], tags = ["x", "y", "x"] }
other = { tags = ["y", "x"], sizes = [3, 4] }
marks = [1, 2]
```

```toml
name = "Two structs with equal list and set fields are equal, a record is the one that with builds with the same list, and a line reads the items of the fields of the built values"
base = "match"
expect = "admitted"
```

```toml
name = "A struct whose list field holds its items in another order is another struct"
base = "match"
expect = "not_same_row"
sites = [267]
set = { "attempt.args.other" = { tags = ["y", "x"], sizes = [4, 3] } }
```

```toml
name = "A struct whose set field holds one item more is another struct"
base = "match"
expect = "not_same_row"
sites = [267]
set = { "attempt.args.other" = { tags = ["y", "x", "z"], sizes = [3, 4] } }
```

```toml
name = "A record is not the record that with builds with the items of its list in another order"
base = "match"
expect = "not_shelf"
sites = [268]
set = { "attempt.args.marks" = [2, 1] }
```

```toml
name = "A number that the list that with gives does not hold is not in the field of the built record"
base = "match"
expect = "not_given"
sites = [269]
set = { "attempt.args.n" = 3 }
```

```toml
name = "The built record holds the items of a set field that with leaves"
base = "match"
expect = "not_left"
sites = [270]
set = { "state.shelves.1.tags" = ["a"] }
```

```toml
name = "The struct that a constructor builds holds the default of its list field, a list without an item"
base = "match"
expect = "not_picked"
sites = [271]
set = { "attempt.args.flag" = false }
```

```toml
name = "No shelf of the identity refuses matches"
base = "match"
expect = "no_shelf"
sites = [266]
set = { "attempt.args.id" = 9 }
```

```toml
name = "Default deny decides an attempt of matches without an actor"
base = "match"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A struct, an input, or a field group that a field of a struct holds

Two structs are equal field by field, a field that holds a struct, an input, or a field group as two such values are ([language-reference.md §5.1](../../docs/language-reference.md#51-sorts)). A line reads a field of a struct that a field holds, where `with` or `if` gives the outer struct, and a constructor gives a field that holds a field group.

```toml
# base: nest
[state.tickets]

[state.trays]

[state.items]

[state.shelves]

[state.cards]

[attempt]
actor = "staff"
event = "nests"

[attempt.args]
flag = true
a = { n = 1, part = { a = 1 } }
b = { n = 1, part = { a = 1 } }
c = { k = 1, size = { w = 2, h = 3 } }
d = { k = 1, size = { w = 2, h = 3 } }
```

```toml
name = "Two structs with equal structs in a field are equal, a line reads the struct of a built and of a chosen struct, and a constructor gives a field group"
base = "nest"
expect = "admitted"
```

```toml
name = "The struct that with builds holds the struct of its base in the field that with leaves"
base = "nest"
expect = "not_inner"
sites = [296]
set = { "attempt.args.b" = { n = 1, part = { a = 2 } } }
```

```toml
name = "The chosen struct holds the struct of the first branch, which is not the struct that the constructor builds"
base = "nest"
expect = "not_chosen_part"
sites = [297]
set = { "attempt.args.a" = { n = 1, part = { a = 2 } }, "attempt.args.b" = { n = 1, part = { a = 2 } } }
```

```toml
name = "The chosen struct holds the struct of the second branch where the condition does not hold, and an optional field that it gives is no struct that leaves it"
base = "nest"
expect = "not_chosen_part"
sites = [297]
set = { "attempt.args.flag" = false, "attempt.args.b" = { n = 1, part = { a = 1, b = "x" } } }
```

```toml
name = "Two structs whose structs differ in an optional field are not equal"
base = "nest"
expect = "not_same_nest"
sites = [298]
set = { "attempt.args.flag" = false, "attempt.args.a" = { n = 1, part = { a = 1, b = "x" } } }
```

```toml
name = "Two field groups whose members differ are not equal"
base = "nest"
expect = "not_sized"
sites = [299]
set = { "attempt.args.d" = { k = 1, size = { w = 2, h = 4 } } }
```

```toml
name = "The struct that a constructor builds with the field group of another struct is not a struct with another number"
base = "nest"
expect = "not_crate"
sites = [300]
set = { "attempt.args.c" = { k = 2, size = { w = 2, h = 3 } } }
```

```toml
name = "Default deny decides an attempt of nests without an actor"
base = "nest"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A default of a list or a set field with items

A field of a list or a set may have a default with items ([language-reference.md §4.6](../../docs/language-reference.md#46-entities-and-structs)). An argument that leaves the field out, a constructor that leaves it out or gives it `absent`, `with` on such a constructor, and a new record of a state take the default; a set default holds a repeated item once.

```toml
# base: fill
[state.tickets]

[state.trays.1]
marks = [1]
tags = []

[state.items]

[state.shelves]

[state.cards]

[attempt]
actor = "staff"
event = "fills"

[attempt.args]
id = 2
k = 7
p = {}
q = {}
r = {}
```

```toml
name = "An argument and a constructor that leave a list or a set field out take its default, and a new record takes the defaults of its fields"
base = "fill"
expect = "admitted"
transition = "conforms"
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] } }
```

```toml
name = "A new record whose list field holds one item of the default does not conform"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [329]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7], tags = ["a", "b"] } }
```

```toml
name = "A third tray that the event does not state breaks the frame of the trays"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] }, "after.trays.3" = { marks = [], tags = [] } }
```

```toml
name = "A card beside the trays breaks the frame of the cards"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] }, "after.cards.9" = { n = 1, marks = [] } }
```

```toml
name = "A ticket beside the trays breaks the frame of the tickets"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "An item beside the trays breaks the frame of the items"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the trays breaks the frame of the shelves"
base = "fill"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.trays.1" = { marks = [1], tags = [] }, "after.trays.2" = { marks = [7, 7], tags = ["a", "b"] }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "An argument that gives a list field holds the items that it gives"
base = "fill"
expect = "no_default"
sites = [323]
set = { "attempt.args.p" = { sizes = [3, 2] } }
```

```toml
name = "An argument that gives a set field holds the items that it gives"
base = "fill"
expect = "no_default"
sites = [323]
set = { "attempt.args.p" = { names = ["x"] } }
```

```toml
name = "Two items of the set default and the sum of the list default are not 6"
base = "fill"
expect = "not_defaulted"
sites = [324]
set = { "attempt.args.k" = 6 }
```

```toml
name = "A constructor that gives a list field absent holds its default, and not the items that an argument gives"
base = "fill"
expect = "not_cleared"
sites = [325]
set = { "attempt.args.r" = { sizes = [2] } }
```

```toml
name = "The struct that with builds on a constructor keeps the default, and not the items that an argument gives"
base = "fill"
expect = "not_kept_items"
sites = [326]
set = { "attempt.args.q" = { sizes = [4] } }
```

```toml
name = "An identity that a record holds is taken"
base = "fill"
expect = "taken"
sites = [327]
set = { "attempt.args.id" = 1 }
```

```toml
name = "Default deny decides an attempt of fills without an actor"
base = "fill"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A patch that a line computes or chooses

`changed(p, r)` gives the patch of the fields that `p` sets to a value other than the value of `r` ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)), and `if` chooses a patch. `nonempty` tests such a patch, `with` applies it, and `!=` compares two such patches. A field that `p` sets to `absent` differs from a field of `r` that holds a value, and a list field differs where its items do.

```toml
# base: patch
[state.tickets]

[state.trays]

[state.items]

[state.shelves]

[state.cards.1]
n = 1
note = "a"
marks = [1]

[attempt]
actor = "staff"
event = "patches"

[attempt.args]
id = 1
flag = true
p = { n = 1, note = "b" }
q = { absent = ["note"] }
```

```toml
name = "A patch that changes the note is applied, and differs from one that clears it"
base = "patch"
expect = "admitted"
transition = "conforms"
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] } }
```

```toml
name = "The record after the event keeps the note that the changed patch sets"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [356]
set = { "after.cards.1" = { n = 1, note = "a", marks = [1] } }
```

```toml
name = "The patch that if chooses clears the note"
base = "patch"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.flag" = false, "after.cards.1" = { n = 1, marks = [1] } }
```

```toml
name = "A card that is not there is refused"
base = "patch"
expect = "no_card"
sites = [351]
set = { "attempt.args.id" = 2 }
```

```toml
name = "A patch that sets each field to the value that the card holds changes nothing"
base = "patch"
expect = "unchanged"
sites = [352]
set = { "attempt.args.p" = { n = 1, note = "a", marks = [1] } }
```

```toml
name = "A patch that clears a note that the card does not hold changes nothing"
base = "patch"
expect = "unchanged"
sites = [352]
set = { "state.cards.1" = { n = 1, marks = [1] }, "attempt.args.p" = { absent = ["note"] }, "attempt.args.q" = { n = 2 } }
```

```toml
name = "A list in another order changes the field"
base = "patch"
expect = "admitted"
set = { "state.cards.1" = { n = 1, note = "a", marks = [1, 2] }, "attempt.args.p" = { marks = [2, 1] } }
```

```toml
name = "The patch that if chooses sets no field"
base = "patch"
expect = "no_pick"
sites = [353]
set = { "attempt.args.flag" = false, "attempt.args.q" = {} }
```

```toml
name = "Two patches that change the same field to the same value are one change"
base = "patch"
expect = "same_change"
sites = [354]
set = { "attempt.args.q" = { n = 1, note = "b", marks = [1] } }
```

```toml
name = "A second card breaks the frame of the cards"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] }, "after.cards.2" = { n = 1, marks = [] } }
```

```toml
name = "A ticket beside the card breaks the frame of the tickets"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the card breaks the frame of the trays"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] }, "after.trays.1" = { marks = [], tags = [] } }
```

```toml
name = "An item beside the card breaks the frame of the items"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the card breaks the frame of the shelves"
base = "patch"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.cards.1" = { n = 1, note = "b", marks = [1] }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "Default deny decides an attempt of patches without an actor"
base = "patch"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A constructor of an input

`T(x)` builds a value of the input `T` from the fields of `x`, a record or a patch, and `T(x, name: value)` gives a field besides ([language-reference.md §5.2](../../docs/language-reference.md#52-operators-and-forms)). A complete input is missing where a field that it requires has no value; a patch sets each field that `x` gives and each that the line names ([§4.9](../../docs/language-reference.md#49-inputs-and-patches)).

```toml
# base: input
[state.tickets]

[state.trays]

[state.items]

[state.shelves]

[state.cards.1]
n = 1
note = "a"
marks = [1]

[attempt]
actor = "staff"
event = "inputs"

[attempt.args]
id = 1
p = { n = 2, note = "b" }
```

```toml
name = "A patch that a constructor builds sets the fields of its patch and the field that it names"
base = "input"
expect = "admitted"
transition = "conforms"
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] } }
```

```toml
name = "The list that the constructor names replaces the list of the card"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [368]
set = { "after.cards.1" = { n = 2, note = "b", marks = [1] } }
```

```toml
name = "A patch that clears the note clears it through the constructor"
base = "input"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.p" = { n = 2, absent = ["note"] }, "after.cards.1" = { n = 2, marks = [7] } }
```

```toml
name = "A complete input without the number that it requires is missing"
base = "input"
expect = "no_fields"
sites = [365]
set = { "attempt.args.p" = { note = "b" } }
```

```toml
name = "A complete input of the card holds the note of the card"
base = "input"
expect = "same_note"
sites = [366]
set = { "attempt.args.p" = { n = 2, note = "a" } }
```

```toml
name = "A card that is not there is refused before its input is built"
base = "input"
expect = "no_card"
sites = [364]
set = { "attempt.args.id" = 2 }
```

```toml
name = "A second card breaks the frame of the cards after an input"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] }, "after.cards.2" = { n = 1, marks = [] } }
```

```toml
name = "A ticket beside the card breaks the frame of the tickets after an input"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the card breaks the frame of the trays after an input"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] }, "after.trays.1" = { marks = [], tags = [] } }
```

```toml
name = "An item beside the card breaks the frame of the items after an input"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the card breaks the frame of the shelves after an input"
base = "input"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.cards.1" = { n = 2, note = "b", marks = [7] }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "Default deny decides an attempt of inputs without an actor"
base = "input"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## A stored struct

A record stores a struct as one value: a line reads its fields, compares it with another struct, and builds a new one with `with` or the struct's constructor ([language-reference.md §4.6](../../docs/language-reference.md#46-entities-and-structs)). A snapshot gives the struct as a table of its fields, and a field with a default that the table leaves out takes the default.

```toml
# base: stored
[state.tickets]

[state.items]

[state.shelves]

[state.trays.1]
marks = []
tags = []

[state.cards.1]
n = 1
marks = []
size = { w = 2, tags = ["a"], pin = 1 }

[state.cards.2]
n = 2
marks = []
size = { w = 2, h = 2, tags = ["a"], pin = 1 }

[attempt]
actor = "staff"
event = "stores"

[attempt.args]
id = 1
other = 2
w = 3
flag = true

```

```toml
name = "A stored struct with a new width keeps its other fields"
base = "stored"
expect = "admitted"
transition = "conforms"
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } } }
```

```toml
name = "The constructor builds a stored struct with the defaults and the tags of the old one"
base = "stored"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.flag" = false, "after.cards.1" = { n = 1, marks = [], size = { w = 3, h = 1, tags = ["a", "x"] } } }
```

```toml
name = "A stored struct that keeps its old width breaks the line that writes it"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [390]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 2, tags = ["a"], pin = 1 } } }
```

```toml
name = "A stored struct that loses its pin breaks the line that writes it"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [390]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"] } } }
```

```toml
name = "A stored struct that the default height does not fill breaks the line that writes it"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [390]
set = { "attempt.args.flag" = false, "after.cards.1" = { n = 1, marks = [], size = { w = 3, h = 2, tags = ["a", "x"] } } }
```

```toml
name = "A card without a size is refused"
base = "stored"
expect = "no_size"
sites = [385]
set = { "state.cards.1" = { n = 1, marks = [] } }
```

```toml
name = "A width that is not wider than the stored one is refused"
base = "stored"
expect = "narrow"
sites = [386]
set = { "attempt.args.w" = 2 }
```

```toml
name = "A size without a pin is refused where the flag asks for one"
base = "stored"
expect = "no_pin"
sites = [387]
set = { "state.cards.1" = { n = 1, marks = [], size = { w = 2, tags = ["a"] } } }
```

```toml
name = "A size without a pin is admitted where the flag asks for none"
base = "stored"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.flag" = false, "state.cards.1" = { n = 1, marks = [], size = { w = 2, tags = ["a"] } }, "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a", "x"] } } }
```

```toml
name = "Two sizes equal by their fields are refused, with a default that one table leaves out"
base = "stored"
expect = "same_size"
sites = [388]
set = { "state.cards.2" = { n = 2, marks = [], size = { w = 2, h = 1, tags = ["a"], pin = 1 } } }
```

```toml
name = "Two sizes that differ in the order of their tags are not equal"
base = "stored"
expect = "admitted"
transition = "conforms"
set = { "state.cards.1" = { n = 1, marks = [], size = { w = 2, tags = ["a", "b"], pin = 1 } }, "state.cards.2" = { n = 2, marks = [], size = { w = 2, tags = ["b", "a"], pin = 1 } }, "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a", "b"], pin = 1 } }, "after.cards.2" = { n = 2, marks = [], size = { w = 2, tags = ["b", "a"], pin = 1 } } }
```

```toml
name = "A second card without a size does not stop the attempt"
base = "stored"
expect = "admitted"
transition = "conforms"
set = { "state.cards.2" = { n = 2, marks = [] }, "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } } }
```

```toml
name = "A size of the other card that changes breaks the frame of the cards"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } }, "after.cards.2" = { n = 2, marks = [], size = { w = 2, tags = ["a"], pin = 1 } } }
```

```toml
name = "A ticket beside the card breaks the frame of the tickets after a size"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the card breaks the frame of the trays after a size"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } }, "after.trays.2" = { marks = [], tags = [] } }
```

```toml
name = "An item beside the card breaks the frame of the items after a size"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the card breaks the frame of the shelves after a size"
base = "stored"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.cards.1" = { n = 1, marks = [], size = { w = 3, tags = ["a"], pin = 1 } }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A card that is not there is refused before its size is read"
base = "stored"
expect = "no_card"
sites = [384]
set = { "attempt.args.id" = 3 }
```

```toml
name = "Default deny decides an attempt of stores without an actor"
base = "stored"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## An enum whose values carry fields

A value of such an enum is one value: a line compares it with the name of a value, which compares the value alone, reads a field that its value carries where a test of the value holds, compares it with another value by its value and its fields, and builds one with `Enum.value(...)` ([language-reference.md §4.5](../../docs/language-reference.md#45-enums)). A snapshot gives a value without fields as its name, and a value with fields as a table of one entry, which names the value and holds its fields; a field with a default that the table leaves out takes the default.

```toml
# base: plans
[state.tickets]

[state.items]

[state.shelves]

[state.trays.1]
marks = []
tags = []

[state.cards.1]
n = 1
marks = []
plan = { paid = { seats = 3, tier = 2 } }

[state.cards.2]
n = 2
marks = []
plan = { trial = { seats = 1, days = 5 } }

[state.cards.3]
n = 3
marks = []
plan = "free"

[attempt]
actor = "staff"
event = "plans"

[attempt.args]
id = 1
n = 2
p = { paid = { seats = 3, tier = 1 } }
ps = ["free", { paid = { seats = 9 } }]

```

```toml
name = "A paid plan gains the seats and keeps its tier"
base = "plans"
expect = "admitted"
transition = "conforms"
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } } }
```

```toml
name = "A trial becomes a trial of the new seats and of 14 days"
base = "plans"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.id" = 2, "after.cards.2" = { n = 2, marks = [], plan = { trial = { seats = 2, days = 14 } } } }
```

```toml
name = "A paid plan that keeps its seats breaks the line that writes it"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [418]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 3, tier = 2 } } } }
```

```toml
name = "A paid plan that becomes a trial of the same seats breaks the line that writes it"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [418]
set = { "after.cards.1" = { n = 1, marks = [], plan = { trial = { seats = 5, days = 14 } } } }
```

```toml
name = "A free plan is refused by its name"
base = "plans"
expect = "no_plan"
set = { "attempt.args.id" = 3 }
```

```toml
name = "A card without a plan is refused"
base = "plans"
expect = "no_plan"
set = { "state.cards.1" = { n = 1, marks = [] } }
```

```toml
name = "Seats beyond ten are refused"
base = "plans"
expect = "plan_full"
set = { "attempt.args.n" = 8 }
```

```toml
name = "Seats beyond ten are no matter for a trial, which carries seats too"
base = "plans"
expect = "admitted"
set = { "attempt.args.id" = 2, "attempt.args.n" = 10 }
```

```toml
name = "A frozen note is refused"
base = "plans"
expect = "plan_frozen"
set = { "state.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 3, note = "frozen" } } } }
```

```toml
name = "A set without a paid plan is refused, whatever the fields of its values"
base = "plans"
expect = "plan_kept"
set = { "attempt.args.ps" = ["free", { trial = { seats = 9, days = 1 } }] }
```

```toml
name = "A plan that the set holds is refused, with the default tier that the table leaves out"
base = "plans"
expect = "plan_kept"
set = { "attempt.args.ps" = ["free", { paid = { seats = 3 } }] }
```

```toml
name = "A plan equal to the stored one is refused"
base = "plans"
expect = "plan_kept"
set = { "attempt.args.p" = { paid = { seats = 3, tier = 2 } } }
```

```toml
name = "A plan that differs from the stored one in a field that it leaves out is admitted"
base = "plans"
expect = "admitted"
set = { "attempt.args.p" = { paid = { seats = 3, tier = 2, note = "x" } } }
```

```toml
name = "A plan of the other value with the same seats is admitted"
base = "plans"
expect = "admitted"
set = { "attempt.args.p" = { trial = { seats = 3, days = 1 } } }
```

```toml
name = "A plan of the other card that changes breaks the frame of the cards"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } }, "after.cards.2" = { n = 2, marks = [], plan = { trial = { seats = 1, days = 6 } } } }
```

```toml
name = "A ticket beside the card breaks the frame of the tickets after a plan"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the card breaks the frame of the trays after a plan"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } }, "after.trays.2" = { marks = [], tags = [] } }
```

```toml
name = "An item beside the card breaks the frame of the items after a plan"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the card breaks the frame of the shelves after a plan"
base = "plans"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.cards.1" = { n = 1, marks = [], plan = { paid = { seats = 5, tier = 2 } } }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A paid plan of other fields than the listed one is refused, though the list names a trial"
base = "plans"
expect = "plan_unlisted"
sites = [416]
set = { "state.cards.1.plan" = { paid = { seats = 4, tier = 2 } } }
```

```toml
name = "A card that is not there is refused before its plan is read"
base = "plans"
expect = "no_card"
sites = [411]
set = { "attempt.args.id" = 4 }
```

```toml
name = "Default deny decides an attempt of plans without an actor"
base = "plans"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## The rules of a struct that is an item of a list

The lines of a struct and the refinements of its fields hold wherever such a value is ([language-reference.md §4.6](../../docs/language-reference.md#46-entities-and-structs)). The event `spans` takes a list of spans and a lane that holds a list of spans, and its response holds a list of spans: an item of an argument that breaks a line is refused with the line's code, and an item of the response that breaks one is a mismatch at that line.

```toml
# base: spans
[state.tickets]

[state.items]

[state.shelves]

[state.trays]

[state.cards]

[attempt]
actor = "staff"
event = "spans"

[attempt.args]
xs = [{ lo = 1, hi = 2 }, { lo = 3, hi = 3 }]
lane = { spans = [{ lo = 0, hi = 5 }] }

[response]
out = [{ lo = 1, hi = 4 }]

[after.tickets]

[after.items]

[after.shelves]

[after.trays]

[after.cards]
```

```toml
name = "Spans that keep their rules are admitted, and so is a response of such spans"
base = "spans"
expect = "admitted"
transition = "conforms"
```

```toml
name = "An item of the list whose low end is above its high end is refused"
base = "spans"
expect = "span_backward"
sites = [424]
set = { "attempt.args.xs" = [{ lo = 1, hi = 2 }, { lo = 4, hi = 3 }] }
unset = ["after", "response"]
```

```toml
name = "An item of the list whose high end is below zero is refused by the refinement"
base = "spans"
expect = "span_negative"
sites = [422]
set = { "attempt.args.xs" = [{ lo = -2, hi = -1 }] }
unset = ["after", "response"]
```

```toml
name = "An item of the list of a struct argument that breaks a line is refused"
base = "spans"
expect = "span_backward"
sites = [424]
set = { "attempt.args.lane" = { spans = [{ lo = 0, hi = 5 }, { lo = 6, hi = 5 }] } }
unset = ["after", "response"]
```

```toml
name = "Where an item and the requirement of the event both refuse, the code that ranks first in codes: is reported"
base = "spans"
expect = "no_item"
sites = [437]
set = { "attempt.args.xs" = [], "attempt.args.lane" = { spans = [{ lo = 6, hi = 5 }] } }
unset = ["after", "response"]
```

```toml
name = "An empty list breaks the requirement of the event"
base = "spans"
expect = "no_item"
sites = [437]
set = { "attempt.args.xs" = [] }
unset = ["after", "response"]
```

```toml
name = "An item of the response whose low end is above its high end breaks the line"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [424]
set = { "response.out" = [{ lo = 1, hi = 4 }, { lo = 5, hi = 4 }] }
```

```toml
name = "An item of the response whose high end is below zero breaks the refinement"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [422]
set = { "response.out" = [{ lo = -3, hi = -1 }] }
```

```toml
name = "An item of the list of a struct argument whose high end is below zero is refused by the refinement"
base = "spans"
expect = "span_negative"
sites = [422]
set = { "attempt.args.lane" = { spans = [{ lo = -1, hi = -1 }] } }
unset = ["after", "response"]
```

```toml
name = "A response without its list breaks the response field"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [435]
unset = ["response.out"]
```

```toml
name = "A record of tickets after spans breaks the frame of the tickets"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A record of items after spans breaks the frame of the items"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A record of shelves after spans breaks the frame of the shelves"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A record of trays after spans breaks the frame of the trays"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.trays.1" = { marks = [], tags = [] } }
```

```toml
name = "A record of cards after spans breaks the frame of the cards"
base = "spans"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 1, marks = [] } }
```

```toml
name = "Default deny decides an attempt of spans without an actor"
base = "spans"
expect = "denied"
sites = [63]
unset = ["attempt.actor", "after", "response"]
```

## The refinements of the fields of a value of an enum

The refinement of a field of a value of an enum holds wherever a value of the enum is that value ([language-reference.md §4.6](../../docs/language-reference.md#46-entities-and-structs)). The event `grades` takes a grade, a list of grades, and a struct that holds a grade, and its response holds a grade: an argument that breaks the refinement is refused with its code, and a response that breaks it is a mismatch at its line.

```toml
# base: grades
[state.tickets]

[state.items]

[state.shelves]

[state.trays]

[state.cards]

[attempt]
actor = "staff"
event = "grades"

[attempt.args]
g = { ranked = { rank = 2 } }
gs = ["none", { ranked = { rank = 1 } }]
w = { grade = "none" }

[response]
out = { ranked = { rank = 3 } }

[after.tickets]

[after.items]

[after.shelves]

[after.trays]

[after.cards]
```

```toml
name = "Grades that keep the refinement are admitted, and so is a response of such a grade"
base = "grades"
expect = "admitted"
transition = "conforms"
```

```toml
name = "A value without fields keeps the refinement"
base = "grades"
expect = "admitted"
transition = "conforms"
set = { "attempt.args.g" = "none", "response.out" = "none" }
```

```toml
name = "A grade argument whose rank is below one is refused"
base = "grades"
expect = "grade_low"
sites = [442]
set = { "attempt.args.g" = { ranked = { rank = 0 } } }
unset = ["after", "response"]
```

```toml
name = "An item of the list of grades whose rank is below one is refused"
base = "grades"
expect = "grade_low"
sites = [442]
set = { "attempt.args.gs" = ["none", { ranked = { rank = 0 } }] }
unset = ["after", "response"]
```

```toml
name = "A grade in a struct argument whose rank is below one is refused"
base = "grades"
expect = "grade_low"
sites = [442]
set = { "attempt.args.w" = { grade = { ranked = { rank = 0 } } } }
unset = ["after", "response"]
```

```toml
name = "An empty list of grades breaks the requirement of the event"
base = "grades"
expect = "no_item"
sites = [454]
set = { "attempt.args.gs" = [] }
unset = ["after", "response"]
```

```toml
name = "A response grade whose rank is below one breaks the refinement"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [442]
set = { "response.out" = { ranked = { rank = 0 } } }
```

```toml
name = "A response without its grade breaks the response field"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [452]
unset = ["response.out"]
```

```toml
name = "A record of tickets after grades breaks the frame of the tickets"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
set = { "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A record of items after grades breaks the frame of the items"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
set = { "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A record of shelves after grades breaks the frame of the shelves"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
set = { "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A record of trays after grades breaks the frame of the trays"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
set = { "after.trays.1" = { marks = [], tags = [] } }
```

```toml
name = "A record of cards after grades breaks the frame of the cards"
base = "grades"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
set = { "after.cards.1" = { n = 1, marks = [] } }
```

```toml
name = "Default deny decides an attempt of grades without an actor"
base = "grades"
expect = "denied"
sites = [63]
unset = ["attempt.actor", "after", "response"]
```

## Effect arguments that a call spells

A call spells an argument of an effect that is a struct, an input, a field group, a list, a set of values, or a value of an enum with fields as a line writes it ([language-reference.md §4.13](../../docs/language-reference.md#413-host-values-and-actions)): the fields of a structure in their declared order without those that have no value, a field that a patch clears as `absent`, a list in its order, and a set sorted. The event `mails` gives the action `post` a struct, a value of `Plan`, a list, and a set of decimals, and the action `fix` a patch, a field group, and a set of structs. With `loud` it calls each again with values that its lines build.

```toml
# base: mails
[state.tickets]

[state.trays]

[state.items]

[state.shelves]

[state.cards.1]
n = 3
marks = []

[attempt]
actor = "staff"
event = "mails"

[attempt.args]
id = 1
s = { w = 2, h = 4, tags = ["y", "x"], pin = 5 }
p = { trial = { seats = 2, days = 7 } }
xs = [3, 1, 3]
ds = ["2.5", "10", "2.50"]
c = { n = 4, absent = ["note"] }
parts = [{ a = 2 }, { a = 1, b = "z" }]
loud = false
```

```toml
name = "Each call spells the values that the attempt gives"
base = "mails"
expect = "admitted"
transition = "conforms"
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } } }
```

```toml
name = "Each loud call spells the values that its line builds"
base = "mails"
expect = "admitted"
transition = "conforms"
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'post(Size(w: 1, h: 1, tags: ["b", "a"]), Plan.paid(seats: 3, tier: 1), [], {})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})', 'fix(CardPatch(note: absent), Box.size(w: 1, h: 1), {})']
set = { "attempt.args.loud" = true, "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } } }
```

```toml
name = "A card that changes breaks the frame of the cards after the calls"
base = "mails"
expect = "admitted"
transition = "mismatch"
transition_sites = [338]
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } }, "after.cards.1.n" = 4 }
```

```toml
name = "A ticket beside the card breaks the frame of the tickets after the calls"
base = "mails"
expect = "admitted"
transition = "mismatch"
transition_sites = [86]
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } }, "after.tickets.1" = { due = "2026-12-31", at = "2027-01-01T05:00:00Z" } }
```

```toml
name = "A tray beside the card breaks the frame of the trays after the calls"
base = "mails"
expect = "admitted"
transition = "mismatch"
transition_sites = [307]
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } }, "after.trays.2" = { marks = [], tags = [] } }
```

```toml
name = "An item beside the card breaks the frame of the items after the calls"
base = "mails"
expect = "admitted"
transition = "mismatch"
transition_sites = [93]
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } }, "after.items.1" = { n = 1, peer = 1 } }
```

```toml
name = "A shelf beside the card breaks the frame of the shelves after the calls"
base = "mails"
expect = "admitted"
transition = "mismatch"
transition_sites = [231]
effects = ['post(Size(w: 2, h: 4, tags: ["y", "x"], pin: 5), Plan.trial(seats: 2, days: 7), [3, 1, 3], {2.5, 10})', 'fix(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "after" = { tickets = {}, trays = {}, items = {}, shelves = {}, cards = { 1 = { n = 3, marks = [] } } }, "after.shelves.1" = { tags = [], marks = [] } }
```

```toml
name = "A card that is not there is refused, and no action is called"
base = "mails"
expect = "no_card"
sites = [462]
set = { "attempt.args.id" = 4 }
```

```toml
name = "Default deny decides an attempt of mails without an actor"
base = "mails"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```

## Code arguments that a reference spells

A reference to a code spells an argument that is a struct, an input, a field group, a list, a set of values, or a value of an enum with fields as a call of an effect does ([language-reference.md §4.13](../../docs/language-reference.md#413-host-values-and-actions)), and `vard decide` gives it in the form that a snapshot gives a value of its type. The event `coded` refuses each argument that breaks one of its lines with a code that takes the arguments as they are, or as its line builds them.

```toml
# base: coded
[state.tickets]

[state.trays]

[state.items]

[state.shelves]

[state.cards]

[attempt]
actor = "staff"
event = "coded"

[attempt.args]
s = { w = 2, h = 4, tags = ["y", "x"], pin = 5 }
xs = [3, 1]
ds = ["2.5", "10", "2.50"]
p = "free"
c = { n = 4, absent = ["note"] }
parts = [{ a = 2 }]
```

```toml
name = "An attempt that breaks no line of coded is admitted"
base = "coded"
expect = "admitted"
```

```toml
name = "A struct argument of a code is spelled with its fields in their declared order"
base = "coded"
expect = "sized"
sites = [477]
arguments = ['sized(Size(w: 12, h: 4, tags: ["y", "x"], pin: 5))']
set = { "attempt.args.s.w" = 12 }
```

```toml
name = "A list argument keeps its order, and a set of decimals is sorted with each value once"
base = "coded"
expect = "listed"
sites = [478]
arguments = ["listed([3, 1, 3], {2.5, 10})"]
set = { "attempt.args.xs" = [3, 1, 3] }
```

```toml
name = "A value of an enum with fields, and a list that the line builds of such values, are spelled with their defaults"
base = "coded"
expect = "plans"
sites = [479]
arguments = ["plans(Plan.trial(seats: 2, days: 7), [Plan.trial(seats: 2, days: 7), Plan.paid(seats: 1, tier: 1)])"]
set = { "attempt.args.p" = { trial = { seats = 2, days = 7 } } }
```

```toml
name = "A patch spells a field that it clears as absent, and a set of structs is sorted"
base = "coded"
expect = "patched"
sites = [480]
arguments = ['patched(CardPatch(n: 4, note: absent), Box.size(w: 2, h: 3), {Part(a: 1, b: "z"), Part(a: 2)})']
set = { "attempt.args.parts" = [{ a = 2 }, { a = 1, b = "z" }] }
```

```toml
name = "Default deny decides an attempt of coded without an actor"
base = "coded"
expect = "denied"
sites = [63]
unset = ["attempt.actor"]
```
