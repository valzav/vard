# The vard command

`vard` checks Vard sources, runs scenarios, decides attempts for hooks, checks an implementation's transitions, reads a model's state from a host's database, prints what a file must meet, and prints where its documents are. [language-reference.md](language-reference.md) describes the language that these commands read. An installed package can add commands of its own ([Commands of other packages](#commands-of-other-packages)).

## Contents

- [Prerequisites](#prerequisites)
- [Common option](#common-option)
- [Exit codes](#exit-codes)
- [vard check](#vard-check)
- [vard scenarios](#vard-scenarios)
- [vard decide](#vard-decide)
- [vard verify](#vard-verify)
- [vard snapshot](#vard-snapshot)
- [vard requirements](#vard-requirements)
- [vard docs](#vard-docs)
- [Commands of other packages](#commands-of-other-packages)
- [Snapshot formats](#snapshot-formats)
- [Markdown scenario files](#markdown-scenario-files)

## Prerequisites

| Tool | Needed for |
|---|---|
| Python 3.13 or later, and [uv](https://docs.astral.sh/uv/) | Every command. |
| A Postgres server | `vard snapshot` without `--sqlite`, which reads from it. Python's `sqlite3` reads a SQLite file. |

When `uv` installs the package, it builds the parser table: the parser of the grammar `src/vard/vard.lark`, which each command that parses a file reads from the package, and none builds. `uv` builds the table again when the grammar, `src/vard/grammar.py`, or `hatch_build.py` changes. The build needs no compiler. A command reads the table when it first parses a file. One that finds no table, a table that it cannot read, or a table that was built from another grammar, from another text of `src/vard/grammar.py`, or with another version of Lark, parses nothing: it exits 2 and prints on stderr a message that says to reinstall Vard. The message names `uv sync --reinstall-package vard`, which does that in a uv project that installs Vard, as this repository is; an installation that another tool made is reinstalled with that tool. For `vard decide`, that is a refusal. Run every command through `uv` from the repository root:

```sh
uv run vard check examples/shop/ui.vard
```

## Common option

Every command takes `--source NAME=PATH`, which reads the import source NAME from PATH for this run, in place of the folder that `[sources]` of `vard.toml` or a plugin of `[plugins]` gives, or as a source that `vard.toml` does not name. Repeat it for several sources. The language reference describes [sources](language-reference.md#104-vardtoml).

```sh
uv run vard check spec/ui.vard --source ui=../ui-terms
```

Every command except `vard docs`, which reads no file of a project, reads the nearest `vard.toml` above the file that it reads, or above the current folder when it takes no file. A `vard.toml` that does not parse, a section or a key that it does not know, and a `[project]` whose `notation` is missing or is not the notation that this Vard reads stop the command with exit 2; `vard check` reports them as a problem, with exit 1 ([language-reference.md §10.4](language-reference.md#104-vardtoml)).

## Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `check` | No problem. | A problem, or a file that does not parse or cannot be read. | A usage error. |
| `scenarios` | Every line or scenario passes and no journey fails, and with `--mutate` every deletion is detected. | A line, a scenario, or a journey fails, a scenario's snapshot is invalid, such as one with an unknown base, or a deletion is not detected. | A file does not check, parse, or run, a scenario fence lacks `name`, `base`, or its expectation, or a `.vard` file holds no scenario and no journey with a check. |
| `decide` | The attempt is admitted, or with `--state` the state is valid. | | Refused, a mismatch, an evaluation error, or any failure to decide. |
| `verify` | The transition conforms. | It does not conform. | It could not be checked. |
| `snapshot` | The snapshot is printed. | | The state could not be read. |
| `requirements` | The requirements are printed. | | A file, a parent, an imported name, or an imported rule cannot be found, a file does not parse, or the walk of the imported descriptions passes Python's limit of nested calls. |
| `docs` | The paths are printed. | | The installation holds no documents. |

A command that parses a file also exits 2, whatever the table says of that code, when the installation holds no parser table that it can use ([Prerequisites](#prerequisites)).

## vard check

```text
vard check [FILE] [--compare DATALOG] [--json]
```

Checks a source without running it.

- **A Markdown file** with ```` ```contract ```` fences: parses its contract and checks declared names, actors, codes, rule labels, section order, lexical scope, binding cycles, presence guards and `?`, call arguments, field names, `evidence for` visibility, groups, and `otherwise` placement. A file without contract fences is a problem.
- **A `.vard` file**: loads the file and every file it refines or imports, and checks names, imports and their visibility, sorts of expressions, presence, decimal places, codes, actors, contracts, rule IDs and citations, descriptions and their specializations, interface elements, labels, outcome clauses, and scenarios. When these checks find no problem, it runs the rules of the descriptions that the file's specification brings, and lists the events of the files it read that Vard cannot run yet, as below. A rule of a root of the project that names a term of another listed file runs only in a check of the project; the line `rules for a project check:` lists each such rule ([language-reference.md §9.5](language-reference.md#95-rules-over-events)).
- **No file**: reads `[project]` of the nearest `vard.toml` above the current folder, checks each root and each listed file on its own, and reports a listed file that reaches none of the roots, a root with a parent, a missing root, and a pattern that finds no file. When no listed file has a problem, it runs the rules of descriptions over the listed files as one model. A missing `vard.toml` or `[project]` is a problem.

When a `.vard` file or a project has no problem, `vard check` then reads each event of the files that the file read, or of the listed files, from the file that declares it: its admission, which `vard decide` runs, and the check of its transition, which `vard verify` runs. It lists each event that Vard cannot run yet, at the line of the construct that stops it; [language-reference.md §13](language-reference.md#13-what-vard-cannot-run-yet) lists those constructs, and the line says of each that it does not lower yet. A state or a type that Vard cannot run stops the admission of every event of its file, and each of those events is listed at the line of that state or type:

```text
Events that Vard cannot run yet, at the line that stops each; `vard decide` needs the admission and `vard verify` the transition:
   spec/actions.vard:28: list_items, transition: the response field found: a set value does not lower yet
```

The list does not change the exit code, because the model is sound and its prose still states what the event does.

The parser, and the reader of an element, read what nests inside one another, as a block inside a block, an element inside an element, or the names of an element that a value of another reads, by calls inside one another. So `vard check` reports a file whose parse passes Python's recursion limit as one problem at the file's first line, `parsing this file passes Python's limit of 1000 nested calls`, and an element whose reading passes it as one problem at the element's line, `reading this element passes Python's limit of 1000 nested calls`. The checker reads a `let` name where a line reads it, a type inside a type, and a description that a file imports with those that its file imports, by calls inside one another too. So `vard check` reports a file whose check passes the limit as one problem at the first line of the file that it was checking, and no other problem of the files: `checking this file passes Python's limit of 1000 nested calls`. A line that reads a `let` name through about 250 others that stand below it passes the limit, for one, and so do files that each import the description of the next, through about 990 files. The loader reads the files that a file imports from a list, and not by calls inside one another, so a chain of imports passes no limit when it loads. `vard requirements` walks those descriptions too, and stops with the same problem as its error. Vard reads the body of a `let` where a line reads it, by calls inside one another. So Vard cannot run an event, or the check of a loaded state, whose lines read a `let` name through more names than the limit allows: `lowering it passes Python's limit of 1000 nested calls`. `vard check` lists such an event with the events that Vard cannot run yet. The limit is 1000 nested calls unless the program that runs Vard sets another.

`--compare DATALOG` applies to a contract. It reads the rule IDs that `refuse("code", "ID")` facts name in the ```` ```prolog ```` fences of the Markdown file DATALOG, prints the IDs found only in either file, and reports each ID of DATALOG that the contract lacks as a problem.

The first line names the notation that this Vard reads, so that a recorded run says which notation it checked. A project whose `[project]` names no notation, or another one, is a problem; [language-reference.md §10.4](language-reference.md#104-vardtoml) says what it prints.

Output, for a model:

```text
notation: 1
files: plugins/webui/src/vard_webui/web_ui.vard, examples/shop/admin_ui.vard, examples/shop/app.vard, examples/shop/model.vard, examples/shop/actions.vard, examples/shop/ui.vard
declared: codes 18 types 12 inputs 6 states 2 defines 10 events 8 described terms 33
rules run: WebUI both_empty_behaviors, duplicate_path, duplicate_app; AdminUI review_needs_values, review_needs_editor
problems: 0
```

A model whose files hold a mark `planned` ([language-reference.md §10.6](language-reference.md#106-planned-declarations)) prints the marks before `problems:`, by file and line. Each line names the place of the mark, its roadmap item, and the declaration that it stands under:

```text
planned: 3
   specs/actions.vard:51: ROAD-07 event add_note
   specs/data.vard:26: ROAD-09 field Customer.tier
   specs/data.vard:38: ROAD-07 rule "CRM-NOTES"
problems: 0
```

A check of a file lists the marks of every file that it read, and a check of the project those of the listed files. Without a mark, the line `planned:` is not printed. When the whole model has no problem, `vard check` also checks the model without the declarations that a mark covers. A problem of that model reads `FILE:LINE: this line is not planned, and without the planned declarations: MESSAGE`: the line has no mark and reads a declaration that has one.

For a project, the output has the same lines without `declared:`. For a contract, the lines after the notation count declarations and blocks:

```text
notation: 1
declared: codes 13 events 4 groups 1 records 3 entities 1 checks 1 judgments 0 defines 4
blocks: event 3 guard 5 never 1 report 0 rule IDs 10
problems: 0
```

Each problem is one indented line, `FILE:LINE: message`. The problem of a notation is followed by the sections of the list that it prints. The problem of a retired form, such as a `with` without parentheses, names the file's other lines that hold the same form, so one run shows them all; a later run shows the next problem of another kind. A finding of a description's rule reads `FILE:LINE: DESCRIPTION CODE (WITNESS): message`. `vard check` evaluates no constraint and proves no equivalence: it checks a source, and the commands below run it.

`--json` prints one JSON object on stdout, and nothing else: `{"problems": [...], "planned": [...]}`. `problems` holds the problems, and is empty when there is none. Each problem is an object with `file`, `line`, and `message`, and `FILE:LINE: MESSAGE` is its line in the output without `--json`. A finding of a description's rule also has `description` and `code`, the description and the code of its rule, with which its message begins. `planned` holds the marks `planned` in the order of the text output, and is empty for a contract and for a model without a mark. Each mark is an object with `file`, `line`, `kind`, `name`, and `item`. `kind` is `describe`, `type`, `enum`, `entity`, `field`, `struct`, `state`, `input`, `let`, `event`, `element`, or `rule`. `name` is the name of the declaration, `ENTITY.FIELD` for a field, and the ID for a rule. Every other line of the output, from the notation to the events that Vard cannot run yet, goes to stderr as it reads without `--json`. An empty `problems` therefore means only that the check found no problem: an event that Vard cannot run yet, and a rule that only a check of the project runs, are not problems, and stderr lists them. A file that does not parse or cannot be read, and a `vard.toml` that is not valid, are one problem each, as without `--json`. The exit codes do not change: a usage error, and an installation without a parser table that it can use ([Prerequisites](#prerequisites)), exit 2 and print nothing on stdout.

```sh
cd tests/fixtures/crm && uv run vard check specs/ui.vard --json
```

Where the board of `specs/ui.vard` groups by a field that no table shows, the command prints:

```json
{
  "problems": [
    {
      "file": "specs/ui.vard",
      "line": 55,
      "message": "CrmScreens board_field_not_in_table: The field that a board groups by is not a column of a table",
      "description": "CrmScreens",
      "code": "board_field_not_in_table"
    }
  ],
  "planned": []
}
```

## vard scenarios

```text
vard scenarios [FILE.vard] [--json]
vard scenarios SOURCE SCENARIOS.md [--mutate]
```

Runs scenarios, and the journeys that have a check.

- **`FILE.vard`**: runs the file's `scenario` declarations ([language reference §11](language-reference.md#11-scenarios)) and its journeys ([language reference §12.3](language-reference.md#123-a-journey-that-runs)).
- **No file**: runs the scenarios and the journeys of the files that `[project]` of `vard.toml` lists. It then lists each event of the listed files that has `ensures` and no scenario with a `then` line other than `then admitted`. The list does not change the exit code; it is not made when a file does not run.
- **`SOURCE SCENARIOS.md`**: runs a [Markdown scenario file](#markdown-scenario-files) against SOURCE, a Markdown contract, a `.vard` model, or, for rule scenarios, a description's `.vard` file.

`--mutate` applies to a Markdown scenario file. After every scenario passes, it takes each tested part of the source out in turn and requires a scenario to fail. A part is every contribution of one line of a contract, one contribution of a line of an event or of a line that a loaded state can break, one value of an argument of a code, one error of a report, the mismatches of one line of a transition, the calls of one effect, one value of an argument of an effect, or one rule of a description. A deletion that no scenario detects shows a part whose effect the suite does not check.

```sh
uv run vard scenarios tests/fixtures/crm/specs/actions_scenarios.vard
cd tests/fixtures/crm && uv run vard scenarios
uv run vard scenarios examples/release-gate/SKILL.md examples/release-gate/scenarios.md
uv run vard scenarios --mutate examples/shop/actions.vard examples/shop/scenarios.md
uv run vard scenarios --mutate examples/shop/admin_ui.vard tests/scenarios/ui-rules.md
```

For `.vard` scenarios, the output names each file, `PASS` or `FAIL` for each scenario, and for each line that does not pass its `FILE:LINE`, its text, its status, and why. The journeys of the file follow its scenarios ([Journeys](#journeys)). The counts follow, `N of M scenarios pass; K of L lines pass`, then the counts of the journeys, and without a file the list of events above follows them. For a Markdown file, the output is one `PASS` or `FAIL` line per scenario with its expectation, the details of each failure, and `N of M scenarios pass`; `--mutate` adds `N of M rule deletions detected` and each undetected part, as its file and line and what was taken out there.

### Journeys

A journey with a check runs against the model: each `does` step of an event is one attempt on the state that the steps before left, and each check compares one value with what the model holds ([language reference §12.3](language-reference.md#123-a-journey-that-runs)). The command runs the model alone, and no code of the implementation.

The output gives each journey of a file a mark and its title:

- **`PASS`**: the model admits every step, each state and each response conforms, and every check passes.
- **`FAIL`**: a step or a check fails. The exit code is 1.
- **`SKIP`**: the journey is not run. The line under it gives the reason: the journey has no check, or one of its events has no state that the model can give. Such a journey never counts as passed, and it does not change the exit code. Without a file, the command gives each journey of the listed files, also of a file that holds nothing that runs.

Under a journey that fails, the output gives each step and each check that did not pass, as it gives the lines of a scenario. This is the second journey of [tests/fixtures/crm](../tests/fixtures/crm), after its last step is changed to move a customer `"c7"` that no step added:

```text
FAIL  A user adds the first customer and moves it to the demo
      specs/journeys.vard:23: does move_customer(id: "c7", stage: "demo"):
          failed: refused customer_missing at specs/actions.vard:39
      specs/journeys.vard:24: then after.customers["c7"].stage == "demo"
          not run: its step failed
      1 of 4 steps takes no part in the run
```

- **A step that fails** names what the model made of the attempt: `refused CODE` with the line that refused, the lines that the state or the response does not conform to, the lines that give no state, or an evaluation error. The start of a journey fails at its first `given` line when the model does not hold the state that the journey starts with.
- **A check that fails** gives the value that the model holds.
- **`not run`** marks the checks of a step that failed, and each step and check after it: no state follows a step that fails. After a check that fails, the run goes on.
- **The last line** counts the steps that take no part in the run: a `sees` step without a value, an `elsewhere` step without a block, and a `does` step of an action. It stands under a journey that ran and has such a step, so that a journey that passes says how many of its steps the model ran.

After the counts of the scenarios, one line counts the journeys: `N of M journeys pass; K not run`. M counts the journeys that ran.

### The results as JSON

`--json` prints one JSON object on stdout, and nothing else, for `.vard` files. The exit code is the same.

- **`problems`**: the problems of the files that did not run, each a text that starts with `FILE:LINE:`. It is empty when every file ran.
- **`scenarios`**: one entry for each scenario, with `name`, `file`, `line`, `result`, which is `passed` or `failed`, and `lines`.
- **`journeys`**: one entry for each journey, also one that is not run. It has `title`, `file`, `line`, `story` and `milestone` where the journey cites one, and `result`, which is `passed`, `failed`, or `not run`. A journey that is not run has `reason`. A journey that ran has `steps`, the number of its steps, `no_part`, the number of them that take no part in the run, and `lines`.
- **`unstated`**: without a file, the events with `ensures` whose result no scenario states, each with `file`, `line`, and `event`. The key is missing when a file did not run.

`lines` holds each line that did not pass, and is empty for a scenario or a journey that passes. A line has `line`, `text`, `status`, which is `failed` or `not run`, and `detail`, the reason. A step of a journey that fails also has `sites`, the lines of the model that the reason names, each as `FILE:LINE`, where the reason names one. This is the entry of the journey above:

```json
{
  "title": "A user adds the first customer and moves it to the demo",
  "file": "specs/journeys.vard",
  "line": 13,
  "story": "F2",
  "milestone": "sales/first-demo",
  "result": "failed",
  "steps": 4,
  "no_part": 1,
  "lines": [
    {
      "line": 23,
      "text": "does move_customer(id: \"c7\", stage: \"demo\"):",
      "status": "failed",
      "detail": "refused customer_missing at specs/actions.vard:39",
      "sites": ["specs/actions.vard:39"]
    },
    {
      "line": 24,
      "text": "then after.customers[\"c7\"].stage == \"demo\"",
      "status": "not run",
      "detail": "its step failed"
    }
  ]
}
```

## vard decide

```text
vard decide FILE [SNAPSHOT] [--json] [--state]
```

Decides one attempt, for a hook in front of an outward action. SNAPSHOT is a JSON file, or `-` or nothing for stdin. FILE is a Markdown contract, whose snapshot is a [contract snapshot](#contract-snapshots), or a `.vard` model, whose snapshot is an [application snapshot](#application-snapshots); the command decides the event that the attempt names.

- **Exit 0, no output**: the attempt is admitted.
- **Exit 2**: the attempt is refused, or the command could not decide. One line on stderr names the code and its form, the rule labels, the reporting lines, any counterexamples, and the arguments of the code, or the reason why the command could not decide. A line break that an identity or a reason holds is written `\n` or `\r`, so the message stays one line. An invalid snapshot, a source that Vard cannot run, an evaluation error, and a crash all refuse.
- **`--json`**: also prints the decision as one JSON object on stdout, with `decision` (`admitted`, `refused`, `mismatch`, or `error`), `form`, `code`, `rules`, `sites`, `witnesses`, `arguments`, and `error`.
- **`arguments`**: for a refusal, one entry for each reporting line whose code has parameters, in the order of `sites`. In a contract, every line that reports a code gives one. In a `.vard` model, a `requires` line and an `all` block give one, and a line of a refinement or of a struct's rule gives none ([language-reference.md §13](language-reference.md#13-what-vard-cannot-run-yet)). An entry holds the line under `site`, and under `values` the value of each parameter by its name, in the form that a [snapshot](#snapshot-formats) gives a value of its type. An entity or a record is its identity, a set is a sorted list, and an optional parameter without a value is `null`, also a set of records that the host does not give, where an empty set is `[]`. A struct, an input, or a field group is an object of its fields, without the fields that have no value; a patch lists under `absent` the fields that it clears, and gives a cleared field that has a default its default, as a call spells it; a value of an enum with fields is an object of one member; a list keeps its order; and a set of values other than records lists each item once, in the order in which a call spells the set ([language-reference.md §4.13](language-reference.md#413-host-values-and-actions)).
- **`--state`**: for a `.vard` model, decides whether the host may load the snapshot's state, which holds only `state` and `host`. It exits 0 only when the state keeps every invariant, every refinement of a stored field, and every line of a structure, and every refinement of a field of a value of an enum, that a stored field holds, and 2 for a broken line's code, a mismatch, or an error. With `--json`, a valid state's `decision` is `admitted`, and a state that breaks a line without a code is `mismatch`.

```sh
uv run vard decide examples/release-gate/SKILL.md attempt.json
uv run vard decide examples/shop/actions.vard attempt.json --json
```

```text
vard: refused review_failed (blocked): GATE-MERGE-01 at examples/release-gate/SKILL.md:147; arguments: review = "r1"
vard: refused requirement_unmet (blocked): GATE-CITES at examples/release-gate/SKILL.md:21; counterexamples: k1
vard: refused duplicate_name (question): examples/shop/actions.vard:112; arguments: existing = [7]
```

For the first refusal, `--json` prints `"arguments": [{"site": "examples/release-gate/SKILL.md:147", "values": {"review": "r1"}}]`, and for the last `"arguments": [{"site": "examples/shop/actions.vard:112", "values": {"existing": [7]}}]`.

The exit codes match hooks that block on exit 2 and pass stderr to the agent, such as Claude Code's `PreToolUse` hooks, which do not block on any other non-zero exit. A hook should therefore exit 2 itself when `vard` cannot start, for example with `|| exit 2`. Leave `--json` off in such a hook, where JSON on stdout that does not match the hook's schema is an error.

The caller supplies the snapshot. Building one from live state, and mapping a tool call to an attempt, belong to a host adapter; [vard snapshot](#vard-snapshot) builds the snapshot of a loaded state from a database.

A `.vard` model may mark a declaration as planned ([language-reference.md §10.6](language-reference.md#106-planned-declarations)). The command then reads the snapshot against what the implementation holds:

- **An attempt of an event of the built model** is decided on the built model, the model without the planned declarations. The snapshot holds no planned state and no planned field, and one that holds either is invalid, as one with a state or a field that the model lacks.
- **An attempt of an event that the built model lacks**, a planned event, is decided on the model of its item: the built model with the declarations that the marks of that item cover. The snapshot then holds the states and the fields of that item, and none of another item. When the model of the item does not check, because a declaration of the item reads one of another item, the command cannot decide.
- **`--state`** decides a state of the built model.

An attempt names its event in the built model first. Two descriptions may each declare an event of one name, and FILE reads an event only where one of its declarations names it. So a planned element that sends one of two such events changes nothing for an attempt of the other: the command decides as it does for FILE without its planned declarations. When the built model has no event of the name, the whole model names the planned event, and the model of its item must give the name to that same event. The command cannot decide when it does not: when only a declaration of another item reads the event, or when the item reads another event of the name.

A model whose marks `vard check` reports as a problem is not decided.

## vard verify

```text
vard verify MODEL [SNAPSHOT] [--json]
```

Checks one transition of an implementation against a `.vard` model. The host runs its implementation of an event and writes a [transition snapshot](#transition-snapshots): the state before, the attempt, the state after, the response, and optionally the effects it performed. SNAPSHOT is a JSON file, or `-` or nothing for stdin. `vard verify` runs the check of the event's transition on it.

- **Exit 0**: the transition conforms. The state after meets the postconditions, the frame, the invariants, the lines of `transition:` but those of a section that the event names with `breaks`, and the response fields, and the performed effects, if the snapshot lists them, are the effects the model reports, in any order. A refused attempt conforms when the state after equals the state before, the response holds no field, and the host performed no effect; the stderr line then names the refusal.
- **Exit 1**: the transition does not conform. The stderr line names the mismatching lines, the evaluation error, or the performed and reported effects. A state that changed where no defining line of the event states it is a mismatch at the state's declaration, and the line says so and names the event.
- **Exit 2**: the transition could not be checked: an invalid snapshot, a model that Vard cannot run, or a crash.
- **`--json`**: also prints the verdict as one JSON object on stdout, with `result` (`conforms`, `nonconforming`, or `error`), `admission`, the decision of the attempt as `vard decide --json` prints it, or `null` when the transition could not be checked, `transition`, `sites`, `causes`, `effects`, `performed`, and `error`. `causes` maps a site of a mismatch to its cause, where the site's line does not say it. `effects` is empty where `transition` is `error`: an event with an evaluation error is not recorded, so it has no effects ([§5.4](language-reference.md#54-decimals)). The `effects` of a scenario that `vard scenarios` runs are read the same way.

```sh
uv run vard verify examples/shop/actions.vard run.json
```

```text
vard: conforms: admitted; effects none
vard: does not conform: admitted; the host performed log_activity(1), and the model reports none
```

A conformance test runs `vard verify` instead of restating the postconditions, so it tells a wrong implementation (exit 1) from a broken harness (exit 2).

On a model with planned declarations, the command reads the snapshot as [vard decide](#vard-decide) does: a transition of an event without the mark is checked on the built model, and one of a planned event on the model of its item. A transition of a planned event that conforms exits 0, as any other does.

## vard snapshot

```text
vard snapshot MODEL --map MAP [--db CONNINFO | --sqlite FILE]
```

Reads the state of a `.vard` model from a Postgres database, or from a SQLite file, and prints it on stdout as the JSON snapshot of a loaded state, `{"state": ...}`, for `vard decide --state`.

- **MAP** is a TOML file with one SQL query for each state of the model: `[states.NAME]` with `query` and no other key. A map that names a state that the model lacks is an error.
- **CONNINFO** is a libpq connection string. Without it, libpq reads the PG environment variables, such as `PGHOST` and `PGDATABASE`, which keep a password off the command line.
- **FILE**, after `--sqlite`, is a SQLite database file, which the command reads in place of Postgres.

```toml
[states.products]
query = "select p.id, p.name, s.name as supplier_name, p.status, ... from products p join suppliers s on ..."

[states.orders]
query = "select o.id, o.product_id as product, ... from orders o"
```

Each row of a query is one record of the state. It has one column for the identity, or one for each field of a key of several fields, and one for each field that a record stores, each named as the model names it, and no other column. A state whose key has several fields prints as a list of records, as an [application snapshot](#application-snapshots) holds it. A field that the host does not store is a NULL column, such as `null as note`, so a field added to the model fails the query's check until the host decides how to read it. The host writes the joins, renames, and casts that its schema needs.

Each value takes the form of a snapshot value:

- a NULL leaves the field out, as an absent optional field;
- a numeric is decimal text without an exponent, such as `"25000.00"`;
- a date is `YYYY-MM-DD`, and a timestamp with a time zone is ISO 8601 in UTC;
- an array is a list of its items, except one that the driver reads as one text, such as an array of a database enum: that is a text, which a field that needs a list refuses, so cast it in the query, such as `tags::text[]`;
- a boolean, an integer, and a text are kept as they are;
- a `json` or `jsonb` value takes the form of the value that the driver decodes from it: a JSON array is a list whose items take these forms in turn, a JSON string, integer, and boolean are kept, and a JSON `null` that is the whole value leaves the field out;
- a JSON object is a table of its members, each in these forms, where the field is a struct, an input, or an enum whose values carry fields, or a list or a set whose items are structs, inputs, field groups, lists, sets, or values of such an enum. A value of such an enum is a JSON object of one member, as the snapshot holds it, or the JSON string of a value without fields. A struct, an input, and an item that is a struct, an input, or a field group, is such a table, as an [application snapshot](#application-snapshots) holds it, and an item that is a list or a set is a JSON array or an array of the database. A decimal inside such an item is a JSON string or a JSON integer, and an absent field is left out, so a query that builds the object casts a numeric to text and drops each `null`, such as `jsonb_strip_nulls(jsonb_build_object('rule', rule_id, 'weight', weight::text))`.

Every other value is an error, so that no value reaches the snapshot inexactly:

- a float, and a JSON number with a fraction;
- a timestamp without a time zone;
- a NULL item of an array that the driver reads as a list, and a JSON `null` inside a JSON array or a JSON object;
- a JSON object in any other field than a struct, an input, an enum whose values carry fields, or a list or a set of such items;
- a JSON object of a `json` value that names a member twice;
- a JSON integer longer than Python reads;
- a JSON string that escapes an unpaired surrogate, such as `"\ud800"`, which UTF-8 cannot encode.

Cast such a value in the query where a cast gives it a form, such as `price::numeric` for a float. Outside a struct, an input, an enum whose values carry fields, and a list or a set of such items, the Postgres reader gives a JSON object no form, so a `json` field that holds one cannot be read from Postgres, though a SQLite file can give one. The snapshot is then checked against the model, so a value that the model does not allow is an error too, with the record and the field that hold it.

The queries run in one read-only transaction at the repeatable-read level, so the states come from one moment of the database. Each query is one prepared statement, so it cannot end the transaction and write after it. The command never writes.

SQLite has no boolean, date, decimal, or array type, so a value read with `--sqlite` takes its form from the model's type of the field that holds it:

- a bool is the INTEGER 0 or 1;
- a date, a timestamp, an enum value, and a text are TEXT, a value of an enum that carries fields a JSON object of one member, such as `'{"paid": {"seats": 3}}'`, which the check of the snapshot reads as the model's type does; the printed snapshot keeps a timestamp's text as the file holds it, and a command that reads the snapshot drops the digits of a second's fraction after the sixth ([Application snapshots](#application-snapshots));
- a decimal is TEXT in decimal notation, such as `'12.50'`, or an INTEGER;
- a list, a set, a struct, an input, and a `json` value are TEXT that holds JSON, such as `'["small", "large"]'`; a struct, an input, and an item that is a struct, an input, or a field group, is a JSON object of its fields, an item that is a value of an enum whose values carry fields is a JSON object of one member or the JSON string of a value without fields, and one that is a list or a set is a JSON array, and the check of the snapshot reads the values inside each as an [application snapshot](#application-snapshots) gives them; an item of a list or a set that is a JSON `null` is an error, and so is an array or an object as an item of any other type, except in a list of `json`, and a JSON number that a float does not hold exactly, such as `9007199254740993.0`, is an error, and so is an integer longer than Python reads, which is 4300 digits unless `PYTHONINTMAXSTRDIGITS` sets another limit, and a string that escapes an unpaired surrogate;
- a REAL is an error, because it is not exact, and so is a BLOB.

A timestamp that the database stores as a number of seconds is converted in the query, such as `strftime('%Y-%m-%dT%H:%M:%SZ', created_at, 'unixepoch') as created_at`. The file opens read-only, and the queries run in one transaction, so the states come from one moment of the file. Each query is one statement, and it may only read: a statement that writes, attaches another file, or runs a pragma is refused. A query may read an FTS5 full-text table, which itself runs the read-only `PRAGMA data_version`.

```sh
uv run vard snapshot examples/shop/actions.vard --map state.toml > state.json
uv run vard decide examples/shop/actions.vard state.json --state
```

The command reads the states of the built model, the model without the declarations that a mark `planned` covers ([language-reference.md §10.6](language-reference.md#106-planned-declarations)): the database holds no table of a planned state and no column of a planned field. So the map gives no query of a planned state, and no query names a column of a planned field; a map that does is an error, as one that names a state or a column that the model lacks. The change that builds a declaration removes its mark and adds its query or its column to the map.

## vard requirements

```text
vard requirements FILE
```

Prints what a `.vard` file must meet, as the source writes it, so that an agent reads it before it implements or refines the file: each file of the file's chain whole, parent first, then each declaration that its specification imports or reads qualified, and each declaration that a type of a printed declaration names, however far those types lead. The language reference defines [the specification and requirements](language-reference.md#105-specification-and-requirements).

```sh
uv run vard requirements examples/shop/ui.vard
```

Each part starts with a heading line:

```text
== examples/shop/actions.vard (chain)
== plugins/webui/src/vard_webui/web_ui.vard:4 WebUI prose (imported by examples/shop/ui.vard; external, revision 6b1259291aba)
== plugins/webui/src/vard_webui/web_ui.vard:150 confirm (named by ask, button, field; external, revision 6b1259291aba)
```

A heading names the file and line of the declaration, `prose` for a description printed without its terms, and what brings it: `imported by` the files that import it, `read by` the files that read it qualified, and `named by` the declarations whose types name it. A file in a source or outside the project adds `external` and its repository's revision, marked `modified` when the file differs from it, or `no git revision`.

A declaration prints its mark `planned` as its source writes it ([language-reference.md §10.6](language-reference.md#106-planned-declarations)). A heading ends with `planned "ITEM"` where the mark of a file's description covers what the heading prints: the file itself, as in `(chain; planned "ROAD-07")`, or a declaration of the file that has no mark of its own, as in `(imported by specs/ui.vard; planned "ROAD-07")`. A code and a term of a description take no mark, so their headings name none.

A description printed without its terms keeps its mark, its `>` lines, its `rule "ID":` blocks, the element under it ([language-reference.md §7.4](language-reference.md#74-an-element-under-a-description-or-an-entry)), and what it states at its own level, such as `requires:`.

The command judges nothing: it prints also for a file that `vard check` rejects. A qualified read `D.x` that names nothing of the description `D` brings nothing, whether it reads a field of a local name `D` or a name that `D` lacks, which `vard check` reports.

## vard docs

```text
vard docs
```

Prints the path of each document that the installation holds, one path on a line, so that an agent in a project that uses Vard reads the documents of the version that it runs. The documents of Vard come first: the [agent guide](agent-guide.md), this document, the [language reference](language-reference.md), and [plugins.md](plugins.md). The documents of each other installed package that registers a command or a plugin follow.

A link between two documents of one package works in the installation. A link to another file, such as an example, works only in the repository of the package.

## Commands of other packages

An installed Python package can add commands to `vard`. Install it in the environment that runs `vard`. `vard --help` then lists each command with the name of its package, and `vard NAME --help` describes it. A command of a package takes [`--source`](#common-option), as every command does, and its own document says what its exit codes mean.

A package changes no command of Vard:

- The name of a command of Vard stays Vard's. A command that a package registers under such a name is not listed and does not run.
- A command of Vard reads nothing of the packages that add commands, except `vard docs`, which reads the names of their installed files. `vard decide` therefore decides in the same way whatever is installed beside it.
- The code of a package runs only when one of its commands is asked for. `vard --help` reads the names from the packages' metadata.

The command exits 2, with a message that names the package, when its code cannot be loaded, when it is not a `Command`, and when two packages register its name.

### Adding a command

A package registers a command as an entry point of the group `vard.commands`. The entry point's name is the command's name, and its value names a `Command` of the module `vard.command`.

```toml
[project]
name = "vard-count"
version = "0.1.0"
dependencies = ["vard==0.1.0"]

[project.entry-points."vard.commands"]
count = "vard_count:command"
```

```python
from vard import application
from vard.command import Command


def configure(parser):
    parser.description = "Print how many files a model has."
    parser.add_argument("model")


def run(args):
    print(len(application.load(args.model).files))
    return 0


command = Command(configure, run)
```

`configure` adds the description and the arguments of the command to its parser, which is an `argparse.ArgumentParser`. `run` gets the parsed arguments and returns the exit code. When `run` raises an error of a file that Vard cannot read as a specification, such as `vard.parse.CompileError`, `vard` prints its message and exits 2, as it does for its own commands.

`vard docs` lists the documents of the package: the Markdown files directly in the folder `docs` of its Python package, such as `vard_count/docs/guide.md`. It finds them in the package's record of its installed files. The record of an editable install does not name a file that lies beside the modules, so keep the documents outside the Python package and have the build add them. With Hatchling, this does so for a wheel and for an editable install, and `uv sync` then installs the package again when a document changes:

```toml
[tool.hatch.build.targets.wheel.force-include]
"docs/guide.md" = "vard_count/docs/guide.md"

[tool.uv]
cache-keys = [{ file = "pyproject.toml" }, { file = "docs/*.md" }]
```

Vard promises only what this section says. The other modules that a command imports, such as `vard.application` above, can change with every version, so a package that adds a command names the exact version of `vard` that it was written for. A plugin that gives a source has promises of its own ([plugins.md](plugins.md#what-vard-promises)).

## Snapshot formats

A snapshot is the complete input of one evaluation. A valid snapshot holds everything the host has for the attempt, so absence in it is authoritative. Every value is checked against its declared type, and a malformed snapshot is an error, never an empty world that a check might admit. Every text of a snapshot, a key or a value, is text that UTF-8 encodes: a JSON escape of an unpaired surrogate, such as `"\ud800"`, is an error at its place.

### Contract snapshots

A contract snapshot maps each kind to its instances by identity, and holds the journal, the passed checks, the judgments, and the attempt:

```json
{
  "assignment": {"a1": {"targets": ["pr7"], "grant": "g1"}},
  "config": {"c1": {"strategy": "squash", "release_branch": "release"}},
  "PullRequest": {"pr7": {"number": 7, "title": "Add search", "base": "main", "head": "abc123", "state": "open"}},
  "Grant": {"g1": {"about": "pr7", "source": "operator message", "strategy": "squash", "operations": ["merge"]}},
  "ReviewReport": {"r1": {"about": "pr7", "verdict": "pass", "covered": "abc123"}},
  "CheckResult": {"k1": {"about": "pr7", "head": "abc123", "state": "passing"}},
  "journal": ["g1", "r1", "k1", {"id": "v1", "event": "revalidated", "subject": "pr7"}],
  "passed": [["pr7", "strategy_available"]],
  "judged": [],
  "attempt": {"actor": "agent", "event": "merged", "subject": "pr7", "cites": ["g1", "r1", "k1"],
              "payload": {"strategy": "squash", "commit_subject": "Add search (#7)"}}
}
```

- A singleton is a kind with one instance; a `one NAME?` singleton may have none.
- A record names its subject with `about` when its kind declares one.
- The journal lists every record and every recorded event once, oldest first. A recorded event is `{"id", "event", "subject", "payload"}`.
- `passed` lists `[identity, check]` pairs, and `judged` lists `[identity, judgment]` pairs.
- `attempt` names the actor, the event, the subject, the records it cites, and its payload.

A snapshot that checks a report holds only `{"report": {"by": NAME, "headings": [...], "bodies": {...}, "statuses": [[FORM, CODE], ...]}}`. Only a [Markdown scenario file](#markdown-scenario-files) checks one; `vard decide` needs an attempt.

### Application snapshots

An application snapshot holds every record of every state before the event, the host values the event reads, and the attempt:

```json
{
  "state": {
    "products": {
      "1": {"name": "Lamp", "supplier_name": "Acme", "status": "draft", "categories": [], "featured": false,
            "tax_mode": "exclusive", "created_at": "2026-11-01T09:00:00Z", "updated_at": "2026-11-01T09:00:00Z"}
    },
    "orders": {}
  },
  "host": {"now": "2026-11-05T10:00:00Z"},
  "attempt": {"actor": "staff", "event": "update_product", "args": {"id": 1, "patch": {"note": "Bright"}}}
}
```

- **State.** Each record stands under its identity and lists every field it stores except the identity, leaving out an absent optional field. A stored field that holds a struct or a complete input is a table of its fields, as an argument of that type is: a field with a default may be left out and takes the default. A state whose key has several fields is a list of records, each with all its fields. Two records with one identity, such as `1` and `1.0`, are an error.
- **Host.** A snapshot names a host value by its declared name, also where a line reads it through the name of its description: for `Source.valid(name)`, the snapshot gives `valid`, and for `Source.now`, `now`. Two host values of one name, of two descriptions, have no snapshot that tells them apart, so Vard cannot run a check that reads both: the check of the transition of an event reads its own lines and every invariant. A host value without parameters is a value. A set of entities holds whole records, in the form of a state. A host function is a list of rows, each its arguments followed by its value, with one row for every argument it can take: every record of the state for an entity parameter, both booleans, and every value of an enum whose values carry no fields. A function with a parameter of another type, such as `text`, an enum whose values carry fields, a struct, or a list, gives the rows the attempt reads, with each argument in the form of an argument of the event of its type; a read without a row is an evaluation error. A value or a function of an optional type, `T?`, gives `null` where the host has no value: the value itself is `null`, or a row is its arguments followed by `null`. A value or a function whose type is not optional refuses `null`. A value or a function that gives a list or a set of values gives it as a list, so a row is `[7, [1, 1, 2]]`: the items of a list stand in its order, and two equal values in the list of a set are one value. A value or a function that gives a struct, or an input that sets every field ([language-reference.md §4.13](language-reference.md#413-host-values-and-actions)), gives it as a table of its fields, in the form of a struct or an input argument, so a row is `[7, {"open": true, "tags": ["a", "b"]}]`: an absent optional field is left out, a field with a default may be left out, and two equal values in the list of a set are one value. A value of the wrong type, a value that its enum does not have, a required field that is missing, and a field that the struct does not have are errors, each with the function, the row, and the field, as in `host.report[0].open must be a boolean`.
- **Attempt.** `actor` may be left out, and an attempt without an actor is refused by default deny. `args` holds the event's parameters; an optional parameter may be left out. A complete input or struct lists every field, except an absent optional field and a field with a default, which takes the default. A snapshot gives a field its default only where the default is a literal, or a list or a set of literals, as `[1, 2]`: it lists a field with another default, and otherwise stops with `attempt.args.b.named: its default does not lower yet; give the value`. A field that holds a struct, an input, or a field group is a table of its fields, as `"dims": {"w": 2, "h": 3}`. An input that holds a field group of its record gives the fields of the group as its own, as `"w": 2, "h": 3`, and no member for the group. A patch lists the fields it sets, and lists under `"absent"` the fields it sets to absent: an optional field, or a field with a default, which then takes the default. A field that is not optional and has no default under `"absent"` is an error, as `attempt.args.patch.amount cannot be absent: it is not optional and has no default` ([language-reference.md §4.9](language-reference.md#49-inputs-and-patches)).
- **Values.** An `int` is an integer that fits a 32-bit signed number. A decimal is a string in decimal notation, such as `"12.50"`, or an integer, with no more places and integer digits than its type allows. A date is `"YYYY-MM-DD"`, and a timestamp is ISO 8601 in its extended form with `Z` or an offset, as the language reference states ([language-reference.md §4.4](language-reference.md#44-types)). A timestamp that leaves the years 0001 to 9999 at the offset of UTC is an error. A timestamp is exact to the microsecond: the digits of a second's fraction after the sixth are dropped, so two moments that differ only there are one value. An enum is one of its values. A value of an enum whose values carry fields ([language-reference.md §4.5](language-reference.md#45-enums)) is the name of a value without fields, as `"free"`, or a table of one entry, which names a value with fields and holds them in the form of a struct, as `{"paid": {"seats": 3}}`. A field with a default that the table leaves out takes the default, and two values are equal when their names and their fields are. A text holds any character, a tab, a line break, and the character U+0000 too. A reference to an entity is the identity of its record. An identity that refers to a record of another entity is the identity of that record, as a reference and as the name under which a record stands in a state: for a `Badge` whose identity is an `Owner` with an `int` identity, both are the integer of the owner. A table names a record by text, so the badge of the owner 7 stands in its state as `"badges": {"7": {}}`, and a record refers to it as `"badge": 7`. A list or a set is a list of values: the items of a list stand in its order, and two equal values in the list of a set are one item. A struct, an input, or a field group that is an item of a list or a set is a table of its fields, in the form of a struct or input argument, and two such items are equal when each field is. A list or a set that is such an item is a list of its items: two lists are equal when their items are, in order, and two sets when they hold the same items. A `json` value is any JSON value except `null`, and two values are equal whatever the order of their keys.

A snapshot of a loaded state, for `vard decide --state`, holds only `state` and `host`.

### Transition snapshots

A transition snapshot, for `vard verify`, is an application snapshot that also holds:

- `after`: every record of every state after the event, in the form of `state`;
- `response`: the event's response, such as `{"new_id": 31}`. A refused attempt has none, and an admitted attempt's holds every required field. A record lists every field it stores, its identity too, as in `{"item": {"id": 1, "n": 0}}`, and a set of records takes the form of a state, so `{}` gives an empty set and an omitted field gives none. A set of records whose key has several fields is a list of them, as such a state is, so `[]` gives an empty set. A list of structs is a list of tables, each with the struct's fields;
- `effects`, optionally: the calls the host performed, such as `["log_activity(1)"]`, where a record is its identity, a set is sorted, and a text stands in double quotes, as in `notify_supplier("Bolt Games")`: the calls are compared as the model spells them. A struct, an input, a field group, a list, a set of values, and a value of an enum with fields are spelled as a line writes them, as in `ship(Span(lo: 1, hi: 2.5))` ([language-reference.md §4.13](language-reference.md#413-host-values-and-actions)).

## Markdown scenario files

A Markdown scenario file holds snapshots and expected outcomes. This form runs the contracts of skills, which have no `.vard` file, and supports exact outcome lines, contributions, witnesses, arguments, and `--mutate`. [examples/release-gate/scenarios.md](../examples/release-gate/scenarios.md) runs the release gate, and [examples/shop/scenarios.md](../examples/shop/scenarios.md) the shop's events.

A ```` ```toml ```` fence whose first line is `# base: NAME` is a complete snapshot, in TOML. Any other ```` ```toml ```` fence is a scenario that copies a base and changes it:

```toml
name = "A review that does not pass refuses the merge"
note = "The verdict is findings"    # optional: a remark, which the run does not read
base = "merging"
expect = "review_failed"            # "admitted", a code, "error" for a model, or for a report "report ok" or "report " and one report error
rule = "GATE-MERGE-01"              # optional: a reported line carries this label
sites = [147]                       # optional: exactly these lines report the outcome
contributions = ["requirement_unmet"]   # optional: codes that must also contribute
witnesses = ["k1"]                  # optional: values that must appear as counterexamples
arguments = ['review_failed("r1")'] # optional: exactly the arguments of the reported code
set = { "r1.verdict" = "findings" } # replace field values
```

`arguments` holds one reference to the reported code for each reporting line whose code has parameters, in which an entity or a record is its identity, a set is sorted, as in `["duplicate_name({7})"]`, and an optional parameter without a value reads `absent`.

For a contract, a scenario changes its base with `set`, `unset`, `judge`, `unjudge`, `attempt`, `journal`, `append`, `passed`, `remove`, `report`, and `[Kind.ID]` tables that add instances. For a `.vard` model, a base is an application snapshot, and a scenario changes it with `set` and `unset` at dotted paths, such as `"state.products.1.status"` or `"attempt.args.patch.note"`. TOML has no `null`, so `absent` gives a host function a row without a value: `absent = { "host.owner_of" = [["a"]] }` lists the arguments of each such row, which replaces a row that writes the same arguments in the same way; a row that writes them in another way, as `"1.0"` for `"1.00"`, stays, and the snapshot then reports the two rows. It takes the keys of the example above except `rule`. A scenario that also checks the state after the event takes `transition` (`"conforms"`, `"mismatch"`, or `"error"`), `transition_sites`, and `effects`; its `after` is the base's `after`, or, when the base has none, a copy of the state before with the scenario's changes to `state`; `set` and `unset` change it at paths such as `"after.products.7.status"` and give the response at paths such as `"response.new_id"`. Only a scenario with `transition` changes `after`. A scenario that checks a loaded state takes `load` (`"valid"`, `"mismatch"`, `"error"`, or a code) and `load_sites` instead of `expect`.

A rule-scenario file checks the rules of descriptions. A ```` ```vard ```` fence whose first line is `# base: NAME` is a base model, checked as a file beside the description's file so that its imports read the files there. A scenario fence takes `name`, `note`, `base`, `replace` (text that occurs once in the base, and its replacement), `expect` (the exact findings, each `DESCRIPTION CODE (WITNESS)`), and `sites`. [tests/scenarios/ui-rules.md](../tests/scenarios/ui-rules.md) runs the rules of the shop's interface descriptions this way.

The modules [`snapshot.py`](../src/vard/snapshot.py), [`app_snapshot.py`](../src/vard/app_snapshot.py), [`scenarios.py`](../src/vard/scenarios.py), and [`rule_scenarios.py`](../src/vard/rule_scenarios.py) document every key.
