# A struct that a host function gives

An executable probe for an application event that reads a struct from a host function ([language-reference.md §4.13](../../docs/language-reference.md#413-host-values-and-actions)). The model is [host_struct.vard](host_struct.vard). Each event reads the struct in some of these ways: `exists` and `missing` of the function's value, a field of a single value, `in` a set field, `count` of a set field and of a filter of one, `in` a filter, `some`, `all`, and a comparison with `{}`. The scenarios give each event a row that holds, a row that breaks each line, a row without a value, and no row.

Run from the repository root:

```sh
uv run vard scenarios --mutate tests/scenarios/host_struct.vard tests/scenarios/host_struct.md
```

`--mutate` deletes each tested rule of each event in turn and reports a deletion that no scenario detects.

## The base

`report` gives the report 7. `summary` gives the reports 7 and 8, and `next_of` gives 8 for 7. `defaults` has no parameters, so it is one struct. It leaves out `grade`, which takes its default, 5.

```toml
# base: reports
[state]

[host]
report = [[7, {stage = "final", open = false, grade = 4, tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]]
summary = [[7, {stage = "final", open = true, tags = [], numbers = [], stages = []}], [8, {stage = "draft", open = true, tags = [], numbers = [], stages = []}]]
defaults = {stage = "draft", open = false, tags = [], numbers = [], stages = []}
next_of = [[7, 8]]

[attempt]
actor = "user"
event = "presence"

[attempt.args]
id = 7
```

## `exists` and `missing` of the function's value

```toml
name = "A report that the host has is there"
base = "reports"
expect = "admitted"
```

```toml
name = "Default deny decides an attempt without an actor"
base = "reports"
expect = "not_permitted"
sites = [43]
unset = ["attempt.actor"]
```

```toml
name = "A row without a value is no report"
base = "reports"
expect = "no_report"
sites = [71]
absent = { "host.report" = [[7]] }
```

```toml
name = "A read without a row is an evaluation error"
base = "reports"
expect = "error"
set = { "host.report" = [] }
```

```toml
name = "A row of another argument is no row of this one"
base = "reports"
expect = "error"
absent = { "host.report" = [[8]] }
set = { "host.report" = [] }
```

```toml
name = "A report that the host does not have is missing"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "absence" }
absent = { "host.report" = [[7]] }
```

```toml
name = "A report that the host has is not missing"
base = "reports"
expect = "has_report"
sites = [75]
set = { "attempt.event" = "absence" }
```

```toml
name = "Default deny precedes the report"
base = "reports"
expect = "not_permitted"
contributions = ["has_report"]
set = { "attempt.event" = "absence" }
unset = ["attempt.actor"]
```

```toml
name = "`missing` of a read without a row is an evaluation error"
base = "reports"
expect = "error"
set = { "attempt.event" = "absence", "host.report" = [] }
```

## A field of a single value, and `in` a set field

The attempt names the report 7, the tag `z`, the number 1, and the stage `final`.

```toml
name = "Every line of fields holds"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" } }
```

```toml
name = "Default deny decides fields without an actor"
base = "reports"
expect = "not_permitted"
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" } }
unset = ["attempt.actor"]
```

```toml
name = "Without the report, only the line that needs it reports"
base = "reports"
expect = "no_report"
sites = [80]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" } }
absent = { "host.report" = [[7]] }
```

```toml
name = "fields without a row is an evaluation error"
base = "reports"
expect = "error"
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [] }
```

```toml
name = "A bool field is a condition"
base = "reports"
expect = "still_open"
sites = [81]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "final", open = true, grade = 4, tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "An int field compares"
base = "reports"
expect = "low_grade"
sites = [82]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "final", open = false, grade = 2, tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "A field left out takes its default"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "final", open = false, tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "An enum field stands before `in` with a list of literals"
base = "reports"
expect = "wrong_stage"
sites = [83]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "draft", open = false, grade = 4, tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "An optional field that the row gives is read"
base = "reports"
expect = "bad_note"
sites = [85]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "final", open = false, grade = 4, note = "bad", tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "An optional field with another value passes"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "final" }, "host.report" = [[7, {stage = "final", open = false, grade = 4, note = "fine", tags = ["a", "b"], numbers = [1, 2], stages = ["final", "review"]}]] }
```

```toml
name = "A text is in a set of texts"
base = "reports"
expect = "listed"
sites = [86]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "a", n = 1, stage = "final" } }
```

```toml
name = "An int is not in a set of ints"
base = "reports"
expect = "no_number"
sites = [87]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 9, stage = "final" } }
```

```toml
name = "An enum value is not in a set of an enum"
base = "reports"
expect = "no_stage"
sites = [88]
set = { "attempt.event" = "fields", "attempt.args" = { id = 7, tag = "z", n = 1, stage = "draft" } }
```

## `count`, a filter, `some`, `all`, and `{}`

```toml
name = "Every line of sets holds"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "sets" }
```

```toml
name = "Default deny decides sets without an actor"
base = "reports"
expect = "not_permitted"
set = { "attempt.event" = "sets" }
unset = ["attempt.actor"]
```

```toml
name = "Without the report, no count is taken"
base = "reports"
expect = "no_report"
sites = [94]
set = { "attempt.event" = "sets" }
absent = { "host.report" = [[7]] }
```

```toml
name = "sets without a row is an evaluation error"
base = "reports"
expect = "error"
set = { "attempt.event" = "sets", "host.report" = [] }
```

```toml
name = "`count` of a set field"
base = "reports"
expect = "few_tags"
sites = [95]
contributions = ["few_marked", "none_marked"]
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["a"], numbers = [1], stages = []}]] }
```

```toml
name = "Two equal values in a set's list are one value"
base = "reports"
expect = "few_tags"
sites = [95]
note = "Counted apart, the two values would meet the line"
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["a", "a"], numbers = [1], stages = []}]] }
```

```toml
name = "`count` of a filter leaves out what the filter leaves out"
base = "reports"
expect = "few_marked"
sites = [96]
contributions = ["unmarked"]
note = "Three tags, of which the filter keeps one"
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["b", "y", "z"], numbers = [1], stages = []}]] }
```

```toml
name = "A value is not in a filter that leaves it out"
base = "reports"
expect = "unmarked"
sites = [97]
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["b", "c", "y"], numbers = [1], stages = []}]] }
```

```toml
name = "`some` finds no item"
base = "reports"
expect = "none_marked"
sites = [98]
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["a", "c"], numbers = [1], stages = []}]] }
```

```toml
name = "`all` reports an item that breaks its line"
base = "reports"
expect = "banned"
sites = [99]
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["a", "b", "x"], numbers = [1], stages = []}]] }
```

```toml
name = "A set field without an item is `{}`"
base = "reports"
expect = "no_numbers"
sites = [102]
set = { "attempt.event" = "sets", "host.report" = [[7, {stage = "final", open = false, tags = ["a", "b"], numbers = [], stages = []}]] }
```

## A required struct, a value without parameters, and an argument that another function gives

`summary` gives a required struct, so a line reads its field with no `exists` before it. `summary(next_of(id))` takes the value of `next_of` as its argument. The scenario under [The transition](#the-transition) also checks the transition of `others`.

```toml
name = "Every line of others holds"
base = "reports"
expect = "admitted"
set = { "attempt.event" = "others" }
```

```toml
name = "Default deny decides others without an actor"
base = "reports"
expect = "not_permitted"
set = { "attempt.event" = "others" }
unset = ["attempt.actor"]
```

```toml
name = "A field of a required struct"
base = "reports"
expect = "closed"
sites = [106]
set = { "attempt.event" = "others", "host.summary" = [[7, {stage = "final", open = false, tags = [], numbers = [], stages = []}], [8, {stage = "draft", open = true, tags = [], numbers = [], stages = []}]] }
```

```toml
name = "A field of a value without parameters"
base = "reports"
expect = "low_default"
sites = [107]
set = { "attempt.event" = "others", "host.defaults" = {stage = "draft", open = false, grade = 0, tags = [], numbers = [], stages = []} }
```

```toml
name = "The row of the argument that another function gives"
base = "reports"
expect = "other_report"
sites = [108]
set = { "attempt.event" = "others", "host.summary" = [[7, {stage = "final", open = true, tags = [], numbers = [], stages = []}], [8, {stage = "draft", open = false, tags = [], numbers = [], stages = []}]] }
```

```toml
name = "A required struct without a row is an evaluation error"
base = "reports"
expect = "error"
set = { "attempt.event" = "others", "host.summary" = [[8, {stage = "draft", open = true, tags = [], numbers = [], stages = []}]] }
```

```toml
name = "The row of the other argument is needed too"
base = "reports"
expect = "error"
set = { "attempt.event" = "others", "host.summary" = [[7, {stage = "final", open = true, tags = [], numbers = [], stages = []}]] }
```

## The transition

```toml
name = "The check of the transition reads the struct and reports the effect"
base = "reports"
expect = "admitted"
transition = "conforms"
effects = ["log(7)"]
set = { "attempt.event" = "others" }
```

## A struct whose fields hold structures and lists

The event `nested` reads a struct whose fields hold a list of numbers, a struct, a set and a list of structs, a field group of another struct, and a field group of its own. A snapshot gives each structure as a table of its fields and each list or set as a list.

```toml
# base: bundles
[state]

[host]
bundle = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]]

[attempt]
actor = "user"
event = "nested"

[attempt.args]
id = 7
n = 2
```

```toml
name = "A bundle whose fields hold every fact is admitted"
base = "bundles"
expect = "admitted"
transition = "conforms"
effects = ["keep(Bundle(xs: [1, 2], at: Point(x: 3, y: 0), points: {Point(x: 1, y: 0), Point(x: 2, y: 5)}, path: [Point(x: 1, y: 2)], size: Box.dims(w: 2, h: 3), lo: 1, hi: 4))"]
```

```toml
name = "Default deny decides an attempt of nested without an actor"
base = "bundles"
expect = "not_permitted"
sites = [43]
unset = ["attempt.actor"]
```

```toml
name = "A list field of one number"
base = "bundles"
expect = "few_numbers"
sites = [141]
set = { "host.bundle" = [[7, {xs = [2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A number that the list field does not hold"
base = "bundles"
expect = "unlisted"
sites = [142]
set = { "host.bundle" = [[7, {xs = [1, 3], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A field of the struct that a field holds"
base = "bundles"
expect = "far_point"
sites = [143]
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 12}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A set field of structs without a flat point"
base = "bundles"
expect = "no_flat_point"
sites = [144]
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A list field of structs with a point that goes back"
base = "bundles"
expect = "backwards"
sites = [145]
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}, {x = 5, y = 1}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A field group of another struct"
base = "bundles"
expect = "no_width"
sites = [148]
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 0, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A field group of the struct itself"
base = "bundles"
expect = "bad_span"
sites = [149]
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 5, hi = 4}]] }
```

```toml
name = "A struct in a field that breaks its rule is an evaluation error"
base = "bundles"
expect = "error"
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = -1}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = 1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

```toml
name = "A struct in a list field that breaks its rule is an evaluation error"
base = "bundles"
expect = "error"
set = { "host.bundle" = [[7, {xs = [1, 2], at = {x = 3}, points = [{x = 1}, {x = 2, y = 5}], path = [{x = -1, y = 2}], size = {w = 2, h = 3}, lo = 1, hi = 4}]] }
```

## A host function that gives an input

The event `inputs` reads an input that sets every field of a struct, which a host function gives: its fields, a field group of the struct, and a comparison with another row. A snapshot gives the input as a table of its fields, with the fields of a field group one by one, as it gives an input argument.

```toml
# base: inputs
[state]

[host]
counted = [[7, {count = 1, tags = ["a"], w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]]

[attempt]
actor = "user"
event = "inputs"

[attempt.args]
id = 7
other = 8
```

```toml
name = "An input whose fields hold every fact is admitted"
base = "inputs"
expect = "admitted"
transition = "conforms"
```

```toml
name = "Default deny decides an attempt of inputs without an actor"
base = "inputs"
expect = "not_permitted"
sites = [43]
unset = ["attempt.actor"]
```

```toml
name = "A count of none"
base = "inputs"
expect = "too_few"
sites = [170]
set = { "host.counted" = [[7, {count = 0, tags = ["a"], w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "A note that the input gives"
base = "inputs"
expect = "has_note"
sites = [171]
set = { "host.counted" = [[7, {count = 1, tags = ["a"], w = 2, h = 1, note = "x"}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "A field of the field group"
base = "inputs"
expect = "too_narrow"
sites = [172]
set = { "host.counted" = [[7, {count = 1, tags = ["a"], w = 1, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "The same fields as the other row"
base = "inputs"
expect = "same_fields"
sites = [173]
set = { "host.counted" = [[7, {count = 9, w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "A set field without the tag"
base = "inputs"
expect = "untagged_fields"
sites = [174]
set = { "host.counted" = [[7, {count = 1, tags = [], w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "A set field with a default that the snapshot leaves out"
base = "inputs"
expect = "untagged_fields"
sites = [174]
set = { "host.counted" = [[7, {count = 1, w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

```toml
name = "An input that breaks a refinement of its struct is an evaluation error"
base = "inputs"
expect = "error"
set = { "host.counted" = [[7, {count = -1, tags = ["a"], w = 2, h = 1}], [8, {count = 9, w = 2, h = 1}]] }
```

## Structures, lists, and sets as arguments

`near` takes a struct, `total` a list, and `known` a set ([language-reference.md §4.13](../../docs/language-reference.md#413-host-values-and-actions)). The row of an argument holds it as the attempt gives an argument of its type: the set of a row in any order, and a struct with a field at its default or without it, are one argument. `near(p with (y: 1))` reads the row of a struct that the line builds.

```toml
# base: shapes
[state]

[host]
near = [[{x = 1, tags = ["b", "a"]}, true], [{x = 1, y = 1, tags = ["a", "b"]}, true]]
total = [[[1, 2], 3], [[2, 1], 4]]
known = [[["a", "b"], true]]

[attempt]
actor = "user"
event = "arguments"

[attempt.args]
p = {x = 1, y = 0, tags = ["a", "b"]}
xs = [1, 2]
ts = ["b", "a", "a"]
```

```toml
name = "Every line of arguments holds"
base = "shapes"
expect = "admitted"
```

```toml
name = "Default deny decides arguments without an actor"
base = "shapes"
expect = "not_permitted"
unset = ["attempt.actor"]
```

```toml
name = "The row of a struct argument"
base = "shapes"
expect = "closed"
sites = [188]
set = { "host.near" = [[{x = 1, tags = ["a", "b"]}, false], [{x = 1, y = 1, tags = ["a", "b"]}, true]] }
```

```toml
name = "The row of a struct that the line builds"
base = "shapes"
expect = "listed"
sites = [189]
set = { "host.near" = [[{x = 1, tags = ["a", "b"]}, true], [{x = 1, y = 1, tags = ["a", "b"]}, false]] }
```

```toml
name = "The row of a list argument, in its order"
base = "shapes"
expect = "low_default"
sites = [190]
set = { "attempt.args.xs" = [2, 1] }
```

```toml
name = "The row of a set argument"
base = "shapes"
expect = "other_report"
sites = [191]
set = { "host.known" = [[["a", "b"], false]] }
```

```toml
name = "A struct argument without a row is an evaluation error"
base = "shapes"
expect = "error"
set = { "attempt.args.p" = {x = 2} }
```

```toml
name = "A set argument without a row is an evaluation error"
base = "shapes"
expect = "error"
set = { "attempt.args.ts" = ["a"] }
```
