# Rules over events: rule scenarios

Status: executable scenarios for the rules of a description that range over the events of a model, with `all e: event` (docs/language-reference.md §9.5). The base is one model, written in Vard, that declares a description with four rules over its own events, and the actions, states, and events they read: only the committer writes; nothing but `record_run` states `log`; an event by the operator states no state; and an event that asks a model also scans the request. A scenario replaces text of the base and expects exactly the findings it lists, each at the line of the event that breaks the rule. The scenarios keep every rule, and break each: through each action of a rule's `or`, through an effect under `when` and one under `all`, through a whole, a keyed, and a removing defining line, and by a missing action.

Run from the repository root:

```sh
uv run vard scenarios --mutate tests/scenarios/event-rules.md tests/scenarios/event-rules.md
```

`sites` lists the lines of the model that report the findings: line 52 is `save`, line 64 is `check`, and line 68 is `extract`.

## Base

```vard
# base: journal
describe Journal

rule codes:
    write_outside_committer
    log_regenerated
    operator_states_a_state
    model_call_without_scan

requires:
    all e: event where write_section in e.effects or rewrite_header in e.effects:
        e.actor == "committer"
    else write_outside_committer
    all e: event where log in e.states:
        e == record_run
    else log_regenerated
    all e: event where e.actor == "operator":
        not nonempty e.states
    else operator_states_a_state
    all e: event where ask in e.effects:
        scan in e.effects
    else model_call_without_scan

action write_section(path: text)
action rewrite_header(path: text)
action ask(prompt: text)
action scan(prompt: text)

codes:
    not_permitted  blocked
    page_missing   blocked

entity Entry:
    id: int identity

entity Page:
    path: text identity
    title: text

state log: set[Entry]
state pages: set[Page]

contract journal
    actors: committer, operator, runner
    default deny: not_permitted
    events: record_run, save, retitle, check, extract

event record_run(id: int) by committer:
    ensures:
        after.log == before.log + {Entry(id: id)}

event save(path: text) by committer:
    effects:
        write_section(path)

event retitle(path: text, title: text) by committer:
    requires:
        exists before.pages[path]  else page_missing
    ensures:
        after.pages[path] == before.pages[path] with (title: title)
    effects:
        rewrite_header(path)

event check(path: text) by operator:
    effects:
        scan(path)

event extract(prompt: text, paths: list[text]) by runner:
    effects:
        scan(prompt)
        ask(prompt)
```

## Scenarios

```toml
name = "The base keeps every rule"
base = "journal"
expect = []
```

```toml
name = "An event by the operator writes a section"
base = "journal"
replace = { "        scan(path)\n" = "        write_section(path)\n" }
expect = ["Journal write_outside_committer"]
sites = [64]
```

```toml
name = "An event by the runner rewrites a header, the second action of the rule"
base = "journal"
replace = { "        ask(prompt)\n" = "        ask(prompt)\n        rewrite_header(prompt)\n" }
expect = ["Journal write_outside_committer"]
sites = [68]
```

```toml
name = "An effect under when counts, since a rule reads no condition"
base = "journal"
replace = { "        scan(path)\n" = "        scan(path)\n        write_section(path) when path == \"x\"\n" }
expect = ["Journal write_outside_committer"]
sites = [64]
```

```toml
name = "An effect under all counts"
base = "journal"
replace = { "        ask(prompt)\n" = "        ask(prompt)\n        all p in paths:\n            write_section(p)\n" }
expect = ["Journal write_outside_committer"]
sites = [68]
```

```toml
name = "Another event states log whole"
base = "journal"
replace = { "event save(path: text) by committer:\n" = "event save(path: text) by committer:\n    ensures:\n        after.log == before.log\n" }
note = "A defining line states its state even when it keeps it as it was."
expect = ["Journal log_regenerated"]
sites = [52]
```

```toml
name = "An event by the operator states a page by its key"
base = "journal"
replace = { "event check(path: text) by operator:\n" = "event check(path: text) by operator:\n    ensures:\n        after.pages[path] == Page(path: path, title: \"x\")\n" }
expect = ["Journal operator_states_a_state"]
sites = [64]
```

```toml
name = "An event by the operator removes a page"
base = "journal"
replace = { "event check(path: text) by operator:\n" = "event check(path: text) by operator:\n    ensures:\n        missing after.pages[path]\n" }
expect = ["Journal operator_states_a_state"]
sites = [64]
```

```toml
name = "An event asks a model without a scan"
base = "journal"
replace = { "        scan(prompt)\n" = "" }
expect = ["Journal model_call_without_scan"]
sites = [68]
```
