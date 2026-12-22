# The vard command

`vard` checks Vard sources, runs scenarios, decides attempts for hooks, checks an implementation's transitions, reads a model's state from a host's database, runs a model's scenarios against an implementation, prints the cases that a project's interface and scenarios state, prints the plan of a project's journeys on its interface, writes the files of a plugin's generator, compares a model with a host's database tables and JSON Schemas, prints what a file must meet, prints a project's files and what they declare as a graph, and prints where its documents are. [language-reference.md](language-reference.md) describes the language that these commands read. An installed package can add commands of its own ([Commands of other packages](#commands-of-other-packages)).

`vard drive`, `vard cases`, `vard journeys`, `vard generate`, `vard compare`, and `vard graph` are not settled: a version may change them without notice.

## Contents

- [Prerequisites](#prerequisites)
- [Common option](#common-option)
- [Exit codes](#exit-codes)
- [vard check](#vard-check)
- [vard scenarios](#vard-scenarios)
- [vard decide](#vard-decide)
- [vard verify](#vard-verify)
- [vard snapshot](#vard-snapshot)
- [vard drive](#vard-drive)
- [vard cases](#vard-cases)
- [vard journeys](#vard-journeys)
- [vard generate](#vard-generate)
- [vard compare](#vard-compare)
- [vard requirements](#vard-requirements)
- [vard graph](#vard-graph)
- [vard docs](#vard-docs)
- [Commands of other packages](#commands-of-other-packages)
- [Snapshot formats](#snapshot-formats)
- [Markdown scenario files](#markdown-scenario-files)

## Prerequisites

| Tool | Needed for |
|---|---|
| Python 3.13 or later, and [uv](https://docs.astral.sh/uv/) | Every command. |
| A Postgres server | `vard snapshot` without `--sqlite`, and `vard drive` with `map` and without `sqlite` in `[drive]`, which read from it. Python's `sqlite3` reads a SQLite file, and a `read` command of `[drive]` needs no database. |

When `uv` installs the package, it builds the parser table: the parser of the grammar `src/vard/vard.lark`, which each command that parses a file reads from the package, and none builds. `uv` builds the table again when the grammar, `src/vard/grammar.py`, or `hatch_build.py` changes. The build needs no compiler. A command reads the table when it first parses a file. One that finds no table, a table that it cannot read, or a table that was built from another grammar, from another text of `src/vard/grammar.py`, or with another version of Lark, parses nothing: it exits 2 and prints on stderr a message that says to reinstall Vard. The message names `uv sync --reinstall-package vard`, which does that in a uv project that installs Vard, as this repository is; an installation that another tool made is reinstalled with that tool. For `vard decide`, that is a refusal. Run every command through `uv` from the repository root:

```sh
uv run vard check examples/shop/ui.vard
```

`vard generate` needs what its plugin needs, and the plugin's document says what that is.

`-o OUTPUT`, in `vard cases`, `vard journeys`, and `vard graph`, may also be written `--output OUTPUT`.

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
| `drive` | Every line passes, is known to fail, or is planned, or with `--cases` every case that runs. | A line or a case fails: the implementation and the model differ, or the interface did not perform a case; or a line or a case that `[[drive.failing]]` marks passes; or a line of a scenario of a planned event passes. | A line, a case, or a file could not be checked, the folder has no project, the project has no `[drive]`, a mark of `[[drive.failing]]` names no line or more than one, a line of a scenario of a planned event, or a file that the run of the project does not run, or with `--cases` the project has no perform command, or neither a case nor a journey with a check; or a usage error, such as `--cases` with a file. |
| `cases` | The plan is printed or written, also when it lists events or codes without a case. | | A file does not check, a pattern of `[project]` finds no file, a state of a file with a scenario of an event is one that Vard cannot run yet, the folder has no project, or a file could not be written. |
| `journeys` | The plan is printed or written, also when a step has no way. | | A file does not check, a pattern of `[project]` finds no file, the folder has no project, or a file could not be written. |
| `generate` | The files of the plugin's generator are written. | | The generator reports a place that it cannot read or map, the folder has no project, `[plugins]` does not name the plugin, the plugin cannot run, or a file could not be written. |
| `compare` | Everything matches. | A difference. | The comparison could not run. |
| `requirements` | The requirements are printed. | | A file, a parent, an imported name, or an imported rule cannot be found, a file does not parse, or the walk of the imported descriptions passes Python's limit of nested calls. |
| `graph` | The graph is printed or written. | | A file does not check, a pattern of `[project]` finds no file, the folder has no project, or a file could not be written. |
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

## vard drive

```text
vard drive [FILE.vard]
vard drive --cases
```

Runs the scenarios of a model against the project's implementation. For each scenario of an event ([language reference §11](language-reference.md#11-scenarios)), the implementation performs the attempts that the scenario states, on the states that it states, and the check of the event's transition judges what the implementation did, as [vard verify](#vard-verify) judges one transition. The command also runs each journey with a check as one chain of attempts on the state that the implementation carries from step to step ([The steps of a journey](#the-steps-of-a-journey)).

- **`FILE.vard`**: runs the file's scenarios of events and its journeys with a check.
- **No file**: runs those of every file that `[project]` of `vard.toml` lists.
- **`--cases`**: runs the cases of the project's interface, each through its element, and then each journey with a check, each step through its element. [The cases of the interface](#the-cases-of-the-interface) and [A journey through the interface](#a-journey-through-the-interface) describe this run.

`[drive]` of `vard.toml` names what the project supplies, with each path relative to the folder of `vard.toml`. `vard drive` reads and checks the table. Every other command leaves it unread, so `vard check` reports no problem of it:

```toml
[drive]
map = "maps/state.toml"
load = ["node", "scripts/drive.mjs", "load"]
send = ["node", "scripts/drive.mjs", "send"]
perform = ["node", "scripts/perform.mjs"]
sqlite = "drive.db"

[drive.codes]
customer_missing = "NOT_FOUND"
not_permitted = "FORBIDDEN"

[[drive.failing]]
file = "specs/actions_scenarios.vard"
scenario = "Moving a customer changes only its stage"
line = 'refused customer_missing if id == "missing"'
reason = "ROAD-06"
```

- **`map`** is the state map of [vard snapshot](#vard-snapshot). One map serves every file of the project, so it may give the query of a state that a file's scenarios do not reach.
- **`read`**, in place of `map` and `sqlite`, is the project's command that prints the state, for an implementation whose state is not a database that a map can query, such as a folder of files. It gets `{}` on stdin and prints the snapshot of a loaded state, `{"state": ...}`, as `vard snapshot` prints it. Vard checks the state against the model as it checks a state that a map reads, and drops a state that a file's model does not hold. As in a map's database, each JSON number of the output must be exact, and each object names a key once. A text of the snapshot holds any character, a tab and a line break too. A quoted text of a scenario holds no line break, because it ends on its line ([language-reference.md §1.4](language-reference.md#14-names-and-literals)). So a field that holds a whole file, whose text a scenario states, holds it escaped: a tab as `\t`, a line break as `\n`, and a backslash as `\\`. The load command unescapes each such text before it writes the file, and the read command escapes the text that it reads, so the state read equals the state loaded. The model and its scenarios then state the escaped text; in a scenario's quoted text, a backslash escapes the next character, so an escaped line break is written `\\n`. A digest of the file does not work: a load command cannot write a file from its digest. `[drive]` needs one of `map` and `read`; both, `read` with `sqlite`, and a key other than those here are errors.
- **`load`** and **`send`** are the project's two commands, each a program and its arguments. Vard runs a command without a shell, in the folder of `vard.toml`, with the environment of `vard drive`. A command reads one JSON document on stdin.
- **`perform`**, optional, is the project's command that performs a case of the interface. Only `vard drive --cases` runs it. For a web application, the npm package in [packages/vard](../packages/vard/README.md) gives a command for the cases that it supports.
- **`sqlite`** names the SQLite file that holds the state, which the map reads. With a map and without `sqlite`, the state is read from Postgres through the PG environment variables, as `vard snapshot` reads it without `--db`. `[drive]` takes no connection string, so `vard.toml` holds no password.
- **`[drive.codes]`** gives the implementation's text for a refusal code. The text of a code that the table does not name is the code's own name. Several codes may have one text.
- **`[[drive.failing]]`** marks a line that the implementation is known to fail, one table for each line: `file`, relative to the folder of `vard.toml`, `scenario`, the scenario's name, `line` for a `refused` or a `never` line, and `reason`, such as the item of the project's roadmap that will fix it. [Lines known to fail](#lines-known-to-fail) describes how a run finds and holds them.

The command starts neither the implementation nor its database, and it holds no credentials: the send command, or with `--cases` the perform command, chooses those of an attempt's actor.

The read command must stand apart from the code under test. With a map, Vard reads the store itself. With a read command, the project reports its own state, and a read command that uses the implementation's own parser shares the parser's defects: a record that the parser drops is missing from both the state and the report, and no scenario sees it. Vard cannot enforce the separation.

### One attempt

An attempt runs in four steps:

1. **Load.** The load command gets `{"state": ..., "host": ...}`: a state and host values, as the snapshot of a loaded state that `vard decide --state` takes. It makes the implementation hold exactly this state, and it arranges each host value that it can arrange: for `given has_reviews(lamp) == true`, it writes a review of that product. It exits 0 when the state is loaded.
2. **Read.** Vard reads the state with the map, or with the read command. The state read must equal the state that was loaded, compared as the model's values, so that two spellings of one moment are equal. This step makes the run a run of the scenario: after a load that drops a record, no line can pass on another state.
3. **Send.** The send command gets `{"state": ..., "host": ..., "attempt": ...}`, the [application snapshot](#application-snapshots) of the attempt. It performs the attempt, and prints its answer on stdout as one JSON object. An attempt without an actor is sent without credentials.
4. **Check.** Vard reads the state again and runs the check of the event's transition, as `vard verify` does. When the answer lists the effects that the implementation performed, they must be the effects that the model reports for the attempt, in any order.

The answer of the send command holds exactly one of `response` and `refused`, and no key other than those below; an answer with another key is not an answer, and its line is not checked:

- **`"response": {...}`**: the implementation accepted the attempt. The value has the form of the `response` of a [transition snapshot](#transition-snapshots), and is `{}` for an event that returns nothing.
- **`"refused": "TEXT"`**: the implementation refused the attempt. TEXT is the implementation's own word for the refusal.
- **`"host": {...}`**, optional: host values as the implementation had them. Each replaces the scenario's value as a scenario's own `given` line replaces a shared one: a value by its name, and a row of a host function that the event reads by its arguments, compared as the model's values. A row whose value is `null` states that a function of an optional type had no value for those arguments, as in a snapshot.
- **`"effects": [...]`**, optional: the calls that the implementation performed, in the form of the `effects` of a [transition snapshot](#transition-snapshots), such as `["log_activity(1)"]`. An answer without the key states nothing about the effects, and they are not compared. `[]` states that the implementation performed none, as a refused attempt must.

`host` is for a value that the server chooses. The project either holds the value still, as a send command does that sets the clock to the `now` it was given, or reports it, as one does that takes `now` from the `created_at` of a new record. A reported value must be of a host value that the model declares. Vard checks the form of one that the event reads, as it checks a snapshot's, and does not check that the implementation had it.

### The lines of a scenario

Three kinds of lines run against the implementation, as `vard scenarios` runs them against the model. The `then` lines and an `effects` line are not compared, and the counts of the output leave them out: the model's rules judge the state, the response, and the effects that were observed.

- **The correct case**, at the `when` line, is one attempt. It passes when the model admits the attempt on the state read and the host values, the implementation accepted it, and the transition conforms, with the effects that the answer lists. The `then` lines are not compared: the implementation may choose other values than the scenario wrote, such as a new record's identity, so the model's rules judge the transition that was observed. `vard scenarios` checks the `then` lines against the model.
- **A `refused CODE if CHANGE` line** is one more attempt, with its own load. It passes when the model refuses the attempt with CODE, the implementation refused it with the text of CODE, and the transition conforms, which means that the state did not change and that the answer lists no effect.
- **A `never` line** is a control of the check: it shows that the run can fail. Vard makes the line's change to the state that the implementation left after the correct case, gives that state to the load command, and reads it back with the map or the read command. The state read must equal the changed state, so a map or a read command that does not read the change, such as one that reads a field as a constant, fails here. The check of the correct case's transition with that state must then report a mismatch.

A `refused` or a `never` line is not run when the correct case of its scenario did not pass, since it would pass or fail for the wrong reason.

Two limits follow from how a `never` line runs. A line that changes a record of the correct result, or a field of one, cannot be applied when the implementation chose the record's identity: the state after the event holds that record under another identity. A line that adds a record, or states a whole state, has no such limit. A changed state that the database refuses to hold fails the load. Each such line is a line that could not be checked.

```sh
cd tests/fixtures/crm && uv run vard drive specs/actions_scenarios.vard
```

Against an implementation that moves every customer, not only the one that the attempt names, the command prints:

```text
specs/actions_scenarios.vard
PASS   Creating a customer adds one record under the new id
PASS   Editing a customer replaces its fields
PASS   Deleting a customer removes only that record
FAIL   Moving a customer changes only its stage
      specs/actions_scenarios.vard:30: when move_customer(id: "c1", stage: "proposal") by user
          failed: does not conform: admitted; mismatch at specs/data.vard:26
      specs/actions_scenarios.vard:32: never after.customers["c1"].name == "Ada King"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:33: never after.customers["c2"].stage == "closed"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:34: refused customer_missing if id == "missing"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:35: refused not_permitted if missing actor
          not run: the correct case did not pass
PASS   Resetting the data replaces the customers with the seed

4 of 5 scenarios pass; 8 of 13 lines pass; 4 not run
```

The output names each file and marks each scenario, and shows each line that did not pass with its status and why. The last line counts the scenarios and the lines that pass, and the lines that were not checked or not run.

- **`PASS`**: the correct case and every `refused` and `never` line of the scenario pass.
- **`FAIL`**: a line has the status `failed`, which means that the implementation and the model differ, or the status `passed unexpectedly` ([Lines known to fail](#lines-known-to-fail)).
- **`ERROR`**: a line has the status `not checked`. A command failed or did not start, the answer is not an answer, the state could not be read, the state read after a load is not the state loaded, a value of the answer has no snapshot form, a `never` line's change cannot be made, or the run crashes. It outweighs `FAIL`.
- **`KNOWN`**: one or more lines have the status `known to fail`, and each other line passes or was not run ([Lines known to fail](#lines-known-to-fail)).
- **`PLAN`**: one or more lines have the status `planned`, and each other line passes or was not run ([Planned events](#planned-events)).
- **`SKIP`**: the scenario was not run, because the transition of its event is one that Vard cannot run yet ([language reference §13](language-reference.md#13-what-vard-cannot-run-yet)), so nothing can check it.

The exit code is 2 when a line could not be checked, even when another line fails. It is also 2 when a file does not check, the file given holds no scenario of an event and no journey with a check, no listed file holds either, the project has no `[drive]`, or a mark of `[[drive.failing]]` names no line, more than one, or a file that the run of the project does not run; a run of the project skips a listed file without either. It is 1 when a line fails or passes unexpectedly. A scenario or a journey that was not run does not change the exit code, and neither does a line that is known to fail or planned.

[tests/fixtures/crm](../tests/fixtures/crm) is a project with `[drive]`: [drive/crm.py](../tests/fixtures/crm/drive/crm.py) implements its events over SQLite and holds its commands.

### The steps of a journey

A journey with a check ([language reference §12.3](language-reference.md#123-a-journey-that-runs)) runs after the scenarios of its file, as one chain of attempts. [vard scenarios](#journeys) runs the same journeys against the model alone. Here the implementation carries the state from step to step, so the run shows what no scenario of one event can: that the implementation takes each step on the state that its own steps before left.

1. **Load, once.** The load command gets the state and the host values that the `given` lines before the first step state, and Vard reads the state back, as in the first two steps of [one attempt](#one-attempt). Nothing is loaded after that.
2. **Each `does` step of an event** is one attempt. The send command gets the state as Vard last read it, the host values that hold at the step, and the attempt. Vard reads the state again and checks the transition. The state read after a step is the state before the next step.

Three things follow from a run without a load between the steps:

- **An argument `NAME.FIELD`** is the value that the implementation answered at the step with `as NAME`, and not the value that the journey states for that response. A journey that adds a record and then moves it moves the record under the identity that the implementation chose.
- **A block under `elsewhere`** changes host values from the next step on, and no load arranges them. The send command of each later step gets them in `host`, and it arranges each one that it can arrange before it performs the attempt, as the load command does. When it does not, the implementation acts on another value than the model reads, and the step fails wherever the transition depends on the value. A value that the answer reports in `host` holds for the check of its own step alone.
- **The checks are not compared.** A `then` line, the value of a `sees` step, and a `given` line under a `does` step state values that the journey chose, such as the identity of a new record, and the implementation may choose others. The model's rules judge each transition that was observed, and `vard scenarios` checks the journey's own values against the model.

A step passes as the correct case of a scenario does: the model admits the attempt on the state read and the host values, the implementation accepted it, and the transition conforms. A `sees` step, a `does` step of an action, and an `elsewhere` step are not run, and the counts leave them out. After a step that did not pass, each later step of the journey is not run: it would run on a state that the journey does not describe.

```sh
cd tests/fixtures/crm && uv run vard drive specs/journeys.vard
```

Against an implementation whose move finds a customer only under an identity as short as a scenario writes one, every scenario of an event passes, because each loads its customers under `c1` and `c2`. The journey moves the customer that the implementation added, and the command prints:

```text
specs/journeys.vard
FAIL   A user adds the first customer and moves it to the demo
      story "F2", milestone "sales/first-demo"
      specs/journeys.vard:23: does move_customer(id: created.new_id, stage: "demo"):
          failed: the implementation refused the attempt with NOT_FOUND; does not conform: admitted; mismatch at specs/actions.vard:41
PASS   A user starts again from the seed

1 of 2 journeys pass; 2 of 3 lines pass
```

The output marks each journey as it marks a scenario. Under a journey that did not pass, it gives the journey's `story` and `milestone`, when the journey cites them, and then each line that did not pass. A line of a journey is a `does` step of an event, or the heading of a journey that is not run. The run counts the journeys and their lines on a line of their own, after the count of the scenarios. A journey without a check is not listed.

- **`PASS`**: each `does` step of an event passes.
- **`FAIL`** and **`ERROR`**: a step has the status `failed` or `not checked`, as a line of a scenario has.
- **`SKIP`**: the journey was not run. The transition of one of its events is one that Vard cannot run yet ([language reference §13](language-reference.md#13-what-vard-cannot-run-yet)), or the journey has no `does` step of an event, so the implementation performs nothing of it.
- **`PLAN`**: the journey reads a planned declaration, so it is not run ([Planned events](#planned-events)).

No mark of `[[drive.failing]]` names a step of a journey: a step that fails makes the run exit 1 until the implementation or the specification changes. `vard drive --cases` runs the same journeys through the interface ([A journey through the interface](#a-journey-through-the-interface)).

### Lines known to fail

A project that adopts `vard drive` while its implementation still misses its model in known places marks those lines in `[[drive.failing]]`. The run then passes while those lines fail, and fails when anything else changes:

```toml
[[drive.failing]]
file = "specs/actions_scenarios.vard"
scenario = "Moving a customer changes only its stage"
reason = "ROAD-06"
```

A mark names a line of a scenario that the run runs: the `when` line of the correct case, a `refused` line, or a `never` line. No mark names a step of a journey. A mark without `line` names the scenario's `when` line. A mark with `line` names the scenario's `refused` or `never` line whose text, without its indentation, is `line`, character for character, trailing spaces too. A TOML literal string, in single quotes, holds the double quotes of a line without escapes, as `line = 'refused customer_missing if id == "missing"'`. A line added or removed elsewhere in the file leaves the mark on its line. The `then` lines and an `effects` line are not run, and the effects are compared as part of the correct case, so a scenario whose effects the implementation misses marks its `when` line. The run judges a marked line as it judges any other, and the mark changes only what the result means:

- **A marked line that fails** has the status `known to fail`, with the reason before why it failed. It does not change the exit code.
- **A marked line that passes** has the status `passed unexpectedly`, and the exit code is 1. A mark never outlives the fix: the change that makes the implementation meet the line removes the mark.
- **A marked line that could not be checked, or was not run**, keeps its status. A mark states that the implementation and the model differ, and such a line shows neither. A mark may name a line of a scenario whose transition Vard cannot run yet; the line is held once it runs.

A mark hides no other line: an unmarked line of the same scenario runs and counts as usual. When the correct case of a scenario is known to fail, its `refused` and `never` lines are not run, as after any correct case that did not pass, so a mark on the `when` line holds the whole scenario. These lines do not change the exit code.

With the mark above, against the implementation that moves every customer, the command prints:

```text
specs/actions_scenarios.vard
PASS   Creating a customer adds one record under the new id
PASS   Editing a customer replaces its fields
PASS   Deleting a customer removes only that record
KNOWN  Moving a customer changes only its stage
      specs/actions_scenarios.vard:30: when move_customer(id: "c1", stage: "proposal") by user
          known to fail: ROAD-06; does not conform: admitted; mismatch at specs/data.vard:26
      specs/actions_scenarios.vard:32: never after.customers["c1"].name == "Ada King"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:33: never after.customers["c2"].stage == "closed"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:34: refused customer_missing if id == "missing"
          not run: the correct case did not pass
      specs/actions_scenarios.vard:35: refused not_permitted if missing actor
          not run: the correct case did not pass
PASS   Resetting the data replaces the customers with the seed

4 of 5 scenarios pass; 8 of 13 lines pass; 1 known to fail; 4 not run
```

The command exits 0. Against the implementation as written, the line passes, and the command prints `passed unexpectedly: [[drive.failing]] gives it as known to fail, for ROAD-06; remove the mark` and exits 1.

Before a file runs, each of its marks must name exactly one line. A mark whose scenario is no scenario of an event of the file, a mark whose `line` reads as no `refused` or `never` line of the scenario, and a mark whose `line` reads as two or more, are problems of the file, which then does not run: a mark that named the wrong line could hold a failure that it does not state. The exit code is 2. A mark of a file that the run of the project does not run is a problem of the run, with exit code 2. A run of one file holds and checks only the marks of that file. `vard scenarios` does not read `[[drive.failing]]`: the model must still pass every line.

### Planned events

A model may mark a declaration with `planned "ITEM"`: the implementation does not meet it yet ([language-reference.md §10.6](language-reference.md#106-planned-declarations)). The run then judges the implementation by what it holds today, and needs no change of the project's commands or of its map.

- **A scenario of an event without the mark** runs on the built model, the model without the planned declarations. The state map gives no query of a planned state and no column of a planned field, the load command gets neither, and the check of the transition reads neither. A map whose query names a column of a planned field leaves each line unchecked, as a column that the model lacks does: the change that builds the field removes its mark.
- **A scenario of a planned event** runs on the model of its item: the built model with the declarations that the marks of that item cover. That is what the implementation meets once the item is built, whatever other items are still planned. The mark changes what a result means, as a mark of `[[drive.failing]]` does:
  - **A line that fails, or that could not be checked,** has the status `planned`, with the item before the reason. It does not change the exit code. An implementation that lacks an event often cannot answer the attempt at all, so a line that could not be checked counts as planned here, and not as an error.
  - **A line that passes** has the status `passed unexpectedly`, and the exit code is 1: the implementation meets the line, so the change that built the event must remove its mark.
  - **A line that was not run** keeps its status, as the `refused` lines of a scenario whose correct case is planned.
- **A journey with a check** runs on the built model when it reads no planned declaration. A journey that reads one, in a line of its own or in a `given` line of its file, is not run: its heading has the status `planned`, with the line that reads the declaration. It does not change the exit code, and it never passes unexpectedly. Once the item is built and its marks are removed, the journey runs.
- **When the model of the item cannot run,** the `when` line of each scenario of its events is `planned` with the reason. A map that gives no query of a planned state is one reason. Another is an item whose declarations read those of another item, so that its model does not check by itself.

With a planned event `add_reminder` and its state `reminders`, which the map does not read, the command prints:

```text
specs/actions_scenarios.vard
PASS   Creating a customer adds one record under the new id
PASS   Editing a customer replaces its fields
PASS   Deleting a customer removes only that record
PASS   Moving a customer changes only its stage
PASS   Resetting the data replaces the customers with the seed
PLAN   Adding a reminder keeps it with its customer
      specs/actions_scenarios.vard:47: when add_reminder(input: ReminderFields(customer: ada, body: "Call back")) by user
          planned: ROAD-07; drive/state.toml: states.reminders must give the state's query, and only it; a snapshot holds every state

5 of 6 scenarios pass; 13 of 14 lines pass; 1 planned
```

The command exits 0. Once the implementation holds reminders and the map reads them, the line passes, and the command prints `passed unexpectedly: its event is planned for "ROAD-07", and the implementation meets this line; remove the mark `planned`` and exits 1.

A mark of `[[drive.failing]]` that names a line of a scenario of a planned event is a problem of the file, which then does not run: the mark `planned` already holds those lines. With `--cases`, the run reports it when the file has a case, as it does each other problem of a mark ([The cases of the interface](#the-cases-of-the-interface)): the run without the option reports it in every file.

Only a planned event has lines that a run can see pass. A mark of an entity, a field, a state, an element, or a rule that outlives its item shows in no run: the list of [vard check](#vard-check) shows the marks that remain.

With `--cases`, the run reads the built model alone, as [vard cases](#vard-cases) does: a planned element is no element of the plan, and a planned event has no case.

### The cases of the interface

With `--cases`, the command runs the cases of the plan that [vard cases](#vard-cases) prints, in place of the lines of the scenarios. Each case goes through its element: the project's perform command performs the case on the implemented interface, as a command does that opens the page in a browser and makes the gesture. The option takes no file, because the plan is the plan of the project. The project needs `perform` in `[drive]`, and a plan with a case or a listed file with a journey that has a check. After the cases, the command runs each such journey ([A journey through the interface](#a-journey-through-the-interface)).

A case runs when a state of a scenario leads to its outcome:

- **An admitted case** runs as the correct case of its scenario runs.
- **A refused case that a `refused` line gives**, which is a case with `deviation`, runs as that line runs, with the state, the host values, and the arguments of the line. It is not run when the admitted case of the same element and scenario did not pass.
- **Such a case with `shown`** runs from a view of another state than the one that the attempt meets, as [below](#a-view-of-another-state).
- **A refused case that answers with a code** is not run: no line states a state that leads to the code.

The `never` lines are not run with `--cases`. They are controls of the check of a transition, and the run without the option runs them.

A case at a line that `[[drive.failing]]` marks is held as the line is: a case that fails is known to fail, and one that passes passed unexpectedly. Each mark of a file with a case must name exactly one line, as without the option, and the file does not run otherwise. A mark may name a `never` line, which has no case, and a mark of a file without a case is not checked; the run without the option checks both.

A case runs in the four steps of [one attempt](#one-attempt), with the perform command in place of the send command. The perform command gets `{"elements": [...], "case": {...}}` on stdin: the elements of the plan, and the one case, as the plan holds them. It opens the interface on the state that was loaded, makes the gesture that the case's path states, and prints its answer as one JSON object. The answer has the keys of the send command's answer, and one more:

- **`response`** or **`refused`**: what the interface did with the attempt. The command reads it from the implementation's answer when the interface sent the attempt, and from the refusal that the interface shows when its own check stopped the attempt.
- **`host`** and **`effects`**, optional, as the send command gives them.
- **`"problems": [...]`**, optional: each way in which the interface did not perform the case, as text, such as `"the table still shows Ada Lovelace"`. The case fails with these texts, beside what the check of the attempt finds. An answer with a problem may hold neither `response` nor `refused`, as when the page has no such button. Such an answer holds no `host` and no `effects`. The case then fails with the problems alone, and no transition is judged.
- **`"stopped": true`**, in place of `response` and `refused`: the interface's own check stopped the attempt, so the interface sent no event and no implementation answered it. A form that the browser does not submit while a required field is empty stops the attempt of `refused name_not_addressable if tenant == ""`, and shows no code. Vard then judges the transition as a refusal: the model must refuse the attempt with the line's code, and the state read must be the state before, but no text of a code is compared. In an admitted case, the answer fails the case. Such an answer holds no `host` and no `effects`; it may hold `problems`. The perform command decides when the interface stopped an attempt, because Vard knows no check of a form.

Vard judges the attempt and the transition, as for a line of a scenario. The perform command judges the interface, because Vard knows no gesture and no page: whether each view shows the state after an admitted case, and whether the page shows the refusal of a refused case, is the command's to check and to list in `problems`. The command exits with another code than 0 only for what it could not do for its own reasons, such as a browser that did not start. The case is then not checked.

```sh
cd tests/fixtures/crm && uv run vard drive --cases
```

Against the implementation that moves every customer, the command prints:

```text
specs/actions_scenarios.vard
PASS   Creating a customer adds one record under the new id
PASS   Editing a customer replaces its fields
PASS   Deleting a customer removes only that record
FAIL   Moving a customer changes only its stage
      specs/ui.vard:55: PipelineBoard, on_drop
      specs/actions_scenarios.vard:30: when move_customer(id: "c1", stage: "proposal") by user
          failed: does not conform: admitted; mismatch at specs/data.vard:26
      specs/ui.vard:55: PipelineBoard, on_drop
      specs/actions_scenarios.vard:35: refused not_permitted if missing actor
          not run: the correct case did not pass
PASS   Resetting the data replaces the customers with the seed
specs/journeys.vard
PASS   A user adds the first customer and moves it to the demo
PASS   A user starts again from the seed

4 of 5 scenarios pass; 5 of 7 cases pass; 1 not run
2 of 2 journeys pass; 3 of 3 lines pass

Codes that no `refused` line reaches through the element:
   specs/ui.vard:20: button, sends reset_customers: not_permitted
   specs/ui.vard:35: button, sends delete_customer: not_permitted
   specs/ui.vard:40: NewCustomerForm, sends create_customer: not_permitted
   specs/ui.vard:47: EditCustomerForm, sends update_customer: customer_missing, not_permitted
   specs/ui.vard:55: PipelineBoard, on_drop move_customer: customer_missing
```

The output has the form of the run without the option. It marks each scenario by the cases that it gives, and shows each case that did not pass with its element and the slot that sends, before the line of the scenario. After the files, one line counts the scenarios and their cases. The journeys with a check follow the scenarios of their file, and the next line counts them ([A journey through the interface](#a-journey-through-the-interface)). Both journeys pass here: each holds one customer, so a move of every customer moves that one alone.

After the counts, the output lists, for each element and event, the codes that have a refused case in the plan and that no `refused` line reaches through the element. A code is reached when a case of a `refused` line with that code stands in the plan, whether it passes or not. A code with parameters has no refused case, so no line reaches it, and it stands in the next count and not in this list. When the plan lists events or codes without a case, the output gives their numbers, and `vard cases` gives each reason. Neither the list nor the numbers change the exit code: the project decides by writing a line or not.

The perform command of [tests/fixtures/crm](../tests/fixtures/crm) stands for an interface, which the project does not implement: it sends the attempt that the case's element must send. For a case with `shown`, it first stores the case's state. It holds the host values of each case before it sends the attempt, as the project's send command does.

### A view of another state

A case with `shown` is the case of a `refused` line whose state the element cannot act on, as when another user removed the customer of a row ([Cases](#cases)). The interface shows one state, and the implementation holds another when the attempt arrives. The case runs in these steps:

1. Vard loads the state and the host values of `shown`, and reads the state back, as for any case.
2. The perform command opens the interface, which shows that state. It then stores the case's `state` and `host`, as the load command does, and makes the gesture.
3. Vard reads the state, and the check of the transition judges the transition from the case's `state`, as the case states it: Vard cannot read the state while the command runs. The model must refuse the attempt with the line's code, the answer must be `refused` with the text of the code, and the state read must be the case's `state`, because a refused attempt preserves the state.

A perform command that stores no state fails the case: the implementation then accepts the attempt, or the state read is not the case's `state`. What the interface shows after such a refusal, the perform command judges as the project's specification states it.

### A journey through the interface

With `--cases`, the command also runs each journey with a check of the listed files, after the cases. The run is the chain of [The steps of a journey](#the-steps-of-a-journey), with the perform command in place of the send command: Vard loads the state once, loads nothing between the steps, gives an argument `NAME.FIELD` the value that the implementation answered, and does not compare the journey's checks. Each `does` step of an event goes through the element that the plan of [vard journeys](#vard-journeys) names for it.

- **The plan is the plan of the built model.** `vard journeys` reads the whole model, and the implementation meets the built model ([Planned events](#planned-events)). The run therefore reads the plan of the journey against the elements of the plan of `vard cases`, which holds no planned element. A step that only a planned element performs has no element in this run.
- **The perform command gets one case for each step**, in the form of the case of a scenario: `{"elements": [...], "case": {...}}`. Vard builds the case when the step runs, for the step's element and the step's attempt, on the state that it read after the step before. The case has `journey` in place of `scenario`, with the `title`, the `file`, and the `line` of the journey. It has `state`, the state that Vard read before the step, in the form in which every case holds its state, so that a key that the path names is a key of that state. It has `host`, the host values at the step, `path`, the elements from a start of the interface to the step's element with the values that make the element send the attempt, `sends`, and `"outcome": "admitted"`. It has no `response` and no `after`, as the case of a scenario with `then admitted` has none.
- **Each step opens the interface anew.** The path of the case starts at a start of the interface, as the path of every case does. The perform command does not take the way from the step before, which `vard journeys` gives as `leaves` and `enters`.
- **The perform command loads nothing.** It performs the case on the state that the implementation holds. A block under `elsewhere` gives its host values to the steps after it, and they reach the implementation through the case's `host` alone, so the perform command arranges them before it makes the gesture.
- **A `sees` step is not performed.** Neither is a `does` step of an action or an `elsewhere` step, and the counts leave all three out. The perform command judges what each view shows after a step, and lists what is wrong in `problems`.

A step passes as an admitted case does. It fails with the texts of `problems`, beside what the check of the transition finds, and it fails when the answer is `"stopped": true`. After a step that did not pass, each later step of the journey is not run.

A journey whose step the interface cannot perform as a case is not run through the interface. The step has the status `not run` with one of two reasons, the journey has the mark `SKIP` unless a step before failed or could not be checked, and the exit code does not change:

- **`the plan of `vard journeys` gives this step no element`**, with the reason that the plan of the built model gives under `unserved`.
- **`the element of this step gives the attempt no case`**, with the reason as `vard cases` gives it for an event without a case ([Uncovered](#uncovered)).

Vard finds a step without an element, and an element that sends the event only by a slot that chooses its event with `if` or that it sets under `when`, before the load. No step of the journey is then performed, and each other `does` step of an event has `not run: a step of its journey was not run`. Every other reason depends on the values of the attempt or on the state that the implementation holds, as `the state before holds no record c1 of customers` for a button of a row, so Vard finds it when the step runs. The steps before it were then performed and judged, and each later step is not run.

Against the implementation whose move finds a customer only under an identity as short as a scenario writes one ([The steps of a journey](#the-steps-of-a-journey)), every case passes, and the command prints after the scenarios:

```text
specs/journeys.vard
FAIL   A user adds the first customer and moves it to the demo
      story "F2", milestone "sales/first-demo"
      specs/ui.vard:55: PipelineBoard, on_drop
      specs/journeys.vard:23: does move_customer(id: created.new_id, stage: "demo"):
          failed: the implementation refused the attempt with NOT_FOUND; does not conform: admitted; mismatch at specs/actions.vard:41
PASS   A user starts again from the seed

5 of 5 scenarios pass; 7 of 7 cases pass
1 of 2 journeys pass; 2 of 3 lines pass
```

The output shows each step that did not pass with its element before the line of the step, and with the slot that sent the attempt when the element sent one. The journeys of a file follow its scenarios, and the journeys are counted on a line of their own, as without the option.

## vard cases

```text
vard cases [-o OUTPUT]
```

Prints the plan of the interface cases that the project states, as JSON on stdout, or writes it to OUTPUT. A case is one scenario of an event ([language reference §11](language-reference.md#11-scenarios)) that is performed through one element that sends the event ([§8.5](language-reference.md#85-sending-events)): the scenario's state, the element, the values that make the element send the scenario's attempt, and the outcome. An admitted case has the result that the scenario states. A refused case has a code that the event can report. A runner in the project performs each case on the implemented interface, with a driver for each kind of element. [vard drive --cases](#the-cases-of-the-interface) runs the cases that a state of a scenario leads to against the implementation, through a command of the project. Vard writes no code of the project, and it knows no gesture: only the host knows the meaning of an element ([§7](language-reference.md#7-descriptions-and-elements)).

The command reads every file that `[project]` of `vard.toml` lists, because the interface and the scenarios stand in different files. It checks each file as [vard check](#vard-check) checks it, without the rules of descriptions, so it needs no database. It takes each scenario as written and runs none: [vard scenarios](#vard-scenarios) checks the scenarios against the model. The same files give the same text, from whichever folder of the project the command runs.

The command reads a file's scenarios of events as `vard scenarios` reads them, with the schema that gives each state its snapshot form. So Vard must be able to run the states of a file with a scenario of an event ([language reference §13](language-reference.md#13-what-vard-cannot-run-yet)): a state that is a list gives no plan, and the command names it.

A file that does not check, and a pattern of `[project]` that finds no file, give no plan: a file that is left out would leave its cases out in silence. With `-o`, the command writes OUTPUT only when it has a plan, so a problem leaves OUTPUT as it was.

The plan does not hold the actions of `on success` and `on refused` clauses, and it has no refused case for a code with parameters.

The plan is the plan of the built model, the model without the declarations that a mark `planned` covers ([language-reference.md §10.6](language-reference.md#106-planned-declarations)): a runner performs a case on the interface that the implementation has today. So a planned element is no element of the plan, a planned event has no case, and `uncovered` does not list it.

The plan has three parts: `elements`, `cases`, and `uncovered`.

### Elements

`elements` holds every element of the files, each once, in the order that the files are read. An element under a description or under an entry of one ([language reference §7.4](language-reference.md#74-an-element-under-a-description-or-an-entry)) is no element of an interface, and the plan does not hold it. An element has:

- **`id`**: a number, by which a case names the element. It stays the same only while the files stay the same.
- **`kind`**: the element's kind with the description that first holds it, as `UiKit.table`. **`specializes`** lists the kinds that this kind specializes, the nearest first.
- **`name`** and **`parameters`**: those of a declared element.
- **`file`** and **`line`**. A file is named from the folder of `vard.toml`.
- **`inside`** and **`slot`**: the element whose lines write this one, and the slot of that element that holds it. A declared element has neither: a line that places or opens it names it in a slot's value. An element that a clause writes has `inside` and no `slot`.
- **`when`**: true for an element whose line or declaration stands under `when`. **`conditional`** lists the slots that a line sets under `when`.
- **`slots`**: each slot that the element sets, with its value. A slot of a list type holds a list, which is empty for a slot that is set to `[]`.

| Value of a slot | In the plan |
|---|---|
| A quoted text without an insertion, a number, `true`, or `false` | The JSON value. A decimal number is a text, as a snapshot writes a decimal. |
| A field of the subject | `{"field": NAME, "of": ENTITY, "label": TEXT, "type": TYPE}`. `of` is the entity or struct that declares the field, and `label` its display label, if it has one. `"optional": true` marks a type `T?`. `values` lists the values of an enum, each with its label. |
| A state, also one that the file reads qualified, as `Data.items` | `{"state": NAME}` |
| A parameter, a `let`, or a name that an element exposes, or a field of its value | `{"name": "row.id"}` |
| An event | `{"event": NAME, "arguments": {...}}`, with each argument under its parameter's name. |
| An action | `{"action": NAME}`, with `value`, or with `element` when the value names a declared element, and `arguments` when the action passes it arguments. |
| An input | `{"input": NAME, "fields": [...]}`, with each field as in the second row. |
| An element | `{"element": ID}`. For a declared element that the line names, `arguments` holds its arguments, `"reference": true` marks a slot marked `reference`, and `"when": true` a line under `when`. |
| Any other value | `{"written": TEXT, "line": N}`: the line that writes it. |

The last row holds what the plan does not resolve, such as a condition, a label, a sort key, a text with an insertion, and an `if`, so that no slot is left out.

### Cases

`cases` holds one admitted case for each slot of type `event`, and each scenario of its event that fits the element. After each admitted case stand its refused cases. This is the admitted case of the button "Delete" in [tests/fixtures/crm](../tests/fixtures/crm), with its records shortened:

```json
{
  "scenario": {"name": "Deleting a customer removes only that record", "file": "specs/actions_scenarios.vard", "line": 21},
  "state": {"customers": {"c1": {"name": "Ada Lovelace"}, "c2": {"name": "Grace Hopper"}}},
  "host": {},
  "path": [
    {"element": 1},
    {"element": 2, "slot": "content"},
    {"element": 3, "slot": "items"},
    {"element": 6, "slot": "content", "with": {"row": {"state": "customers", "key": "c1"}}},
    {"element": 9, "slot": "row_buttons"}
  ],
  "sends": {"slot": "sends", "event": "delete_customer", "arguments": {"id": "c1"}, "actor": "user"},
  "outcome": "admitted",
  "response": {},
  "after": {"customers": {"c2": {"name": "Grace Hopper"}}}
}
```

- **`scenario`**: its name, its file, and its line.
- **`state`** and **`host`**: the state before and the host values, as the snapshot of a loaded state holds them ([Application snapshots](#application-snapshots)), and as [vard drive](#vard-drive) gives them to the load command.
- **`path`**: the elements from the start of the path to the element that sends, in order. Each step after the first has `slot`, the slot of the element before it that holds it. `"opened": true` marks a declared element that the action of that slot opens, or that a slot marked `reference` names: it is shown elsewhere. `with` gives each name that the element exposes the value that the gesture sets. `parameters` gives each parameter of a declared element its value. Either value is `{"value": V}`, or `{"state": S, "key": K}` for the record K of state S. A parameter may also hold `{"runner": true}`: its value is the runner's, as [below](#a-parameter-that-the-runner-chooses). A name in `with` may also hold `{"fields": {...}}`, the fields of an input that the gesture fills, as [below](#a-field-of-the-draft).
- **`sends`**: the slot, and the attempt that the element must send: the event, the arguments, and the actor.
- **`outcome`**: `admitted` or `refused`. An admitted case has `response`, the response fields that the scenario states, and `after`, the state after. A scenario that states `then admitted` states no result, so its case has neither. A refused case has `refusal`, and no result: a refused attempt preserves the state.

A path starts at a declared element that no line places or opens, or at a declared element whose parameters no argument of the event decides. Where several lines place or open a declared element, the path takes the first in the files' order, unless a later one gives a path that starts where the runner chooses no value. So a path from the frame of an application, which nothing opens, comes before a path from a page whose parameters the runner chooses.

A scenario fits an element when the element can send the scenario's attempt. The command reads each argument of the event as the element writes it:

- A literal must equal the scenario's value, as values of the parameter's type: `1` equals `1.00` for a decimal.
- A name that an element exposes, or that the declared element takes as a parameter, takes the scenario's value.
- The identity of such a name's record, as `row.id`, selects the record with that identity in the state before. The name is an item of a slot that names a state, or a parameter whose type is an entity, and the key has one field. The state is the declaration that the element reads: a scenario whose file holds another state of the same name does not fit.
- A field of an input that an element exposes, as `draft.tenant` of a form whose kind exposes `draft: partial input`, takes the scenario's value. The name then holds `{"fields": {...}}`: each field that an argument names, with its value. A field that the scenario states as `absent` holds `null`, and the gesture leaves the input empty. A field of the input that no argument names has no value in the case, and the gesture leaves it as the form shows it. A field of such a field, as `draft.address.city`, has no case. Each argument is read by its own form, so an event may take a field of the draft beside the identity of a parameter, as `set_token(a.agent, draft.service)`. An event that takes the draft whole and a field of it, as `put(draft, draft.name)`, has no case.
- A parameter's value passes to the line that places or opens the declared element, and the line's argument is read by the same rules. Where several lines place or open the element, the first in the files' order whose path can be found is taken.

An admitted case has one refused case for each code that its event can report ([language reference §8.5](language-reference.md#85-sending-events)). The refused case has the scenario, the state, the path, and the attempt of the admitted case. The runner answers the attempt with the code, and the interface must show the refusal. The command does not decide whether a state leads to the code. This is the first refused case of the button "Delete", without the parts that it shares with the case above:

```json
{
  "outcome": "refused",
  "refusal": {"code": "customer_missing", "message": "Customer not found", "at": []}
}
```

- **`refusal`**: the code, and `message`, the code's label, if it has one. `at` lists each place whose rule reports the code: `{"parameter": P}` for a rule of parameter P, and `{"parameter": P, "field": F}` for a rule of field F that P keeps. It is empty for a code that only a `requires` line or the default deny reports.

An admitted case has one more refused case for each `refused` line of its scenario that the element can perform. The case has the state, the host values, and the arguments that the line's change gives, and so the path's values that make the element send them. It has `refusal`, and `deviation`:

- **`deviation`**: the `line` of the `refused` line, and what it changes: `"changed"` is `argument`, `state`, `host`, or `actor`. For an argument, `argument` names it. A change of the actor leaves the gesture as it is, and `sends` then has the line's actor, or none.

#### A field of the draft

This is the admitted case of the form `AddTenantForm` of the react plugin's [example](../plugins/react/tests/example), which sends `add_tenant(draft.tenant)`, with a scenario that adds the tenant `beta` to a state that holds `alpha`:

```json
{
  "scenario": {"name": "The administrator adds a tenant, once", "file": "installation_scenarios.vard", "line": 6},
  "state": {"tenants": {"alpha": {}}},
  "host": {},
  "path": [
    {"element": 1},
    {"element": 5, "slot": "content"},
    {"element": 7, "slot": "toolbar"},
    {"element": 8, "slot": "on_click", "opened": true, "with": {"draft": {"fields": {"tenant": "beta"}}}}
  ],
  "sends": {"slot": "sends", "event": "add_tenant", "arguments": {"tenant": "beta"}, "actor": "administrator"},
  "outcome": "admitted",
  "response": {},
  "after": {"tenants": {"alpha": {}, "beta": {}}}
}
```

The perform command opens the form through the button of the table's toolbar, types `beta` into the input of `tenant`, and submits the form. A `refused` line that changes the argument, as `refused tenant_on_list if tenant == "alpha"`, gives a case whose draft holds `{"tenant": "alpha"}`. A line that empties a required field, as `refused name_not_addressable if tenant == ""`, gives a case whose draft holds `{"tenant": ""}`, which the form itself may stop: its perform command then answers [`"stopped": true`](#the-cases-of-the-interface).

A value that the element sends beside its event, and not as an argument, as the value of a secret's input, stands in no case: no scenario states it. The plan's `elements` holds the element of such an input, and the perform command gives it a value of its own.

#### A parameter that the runner chooses

A declared element may take a parameter that no argument of the event decides. The page of a tenant, `page TenantPage(tenant: text)`, reads one tenant's state, and its row buttons send that tenant's events with the row's identity, as `remove_person(row.person)`: the tenant goes beside the event, and a scenario of the tenant's rules names no tenant. The path of such a case starts at the element, and each of its parameters holds `{"runner": true}`. This is the first step of the case of the button "Remove" in [tests/fixtures/sites](../tests/fixtures/sites), whose page of a site takes the site:

```json
{"element": 1, "parameters": {"site": {"runner": true}}}
```

The perform command opens the element with a value of its own for each such parameter, such as the site or the tenant that its test set up, and loads the case's state as that site's or that tenant's. The line that opens the element elsewhere, as `open SitePage(row.site)` in a row of the sites, is not on the path. The rule holds for any declared element, as a form whose event reads none of its parameter. An element whose arguments decide some of its parameters and not all has no case.

#### A view of another state of a row

A `refused` line may change the state so that the element cannot perform the attempt: `refused customer_missing if before.customers == {grace}` states a state without the record `c1`, so the table has no row for the button "Delete". The element then sends the attempt only from a view of another state, and the scenario's own state is one that it can send it from. Such a line gives a refused case with `shown`:

```json
{
  "state": {"customers": {"c2": {"name": "Grace Hopper"}}},
  "host": {},
  "shown": {
    "state": {"customers": {"c1": {"name": "Ada Lovelace"}, "c2": {"name": "Grace Hopper"}}},
    "host": {}
  },
  "outcome": "refused",
  "refusal": {"code": "customer_missing", "message": "Customer not found", "at": []},
  "deviation": {"line": 26, "changed": "state"}
}
```

- **`shown`**: the state and the host values of the scenario, which the interface shows when the gesture begins. `state` and `host` are then the line's: what the implementation holds when the attempt arrives. The path and the attempt are those of the admitted case, so the path's records are records of `shown`.

Any other `refused` line that the element cannot perform adds no case, by the rules above for a scenario that fits: `refused customer_missing if id == "missing"` names a record that the state does not hold, so the table has no row for it, and the line states no state on which the table has one. A line that leaves out an argument that the element writes, as `refused CODE if missing n` does, adds no case either: the plan has no form for a name without a value. Only a field of an input takes the value `null` for an argument that the line leaves out. The command does not know whether an element checks its values before it sends an event. The driver of the element's kind knows it.

A `refused` line is taken as written, as a scenario is. For a code that the event cannot report, `refusal` holds the code as the scenario's file declares it, and `at` is empty. `changed` says what the line names, also when the line gives the value that the correct case has.

### Uncovered

`uncovered` holds every event that an element sends and that has no case, with the element, the slot, the event, the file, the line, and the reason. An entry with `code` names a code that the event can report and that has no refused case: a code with parameters, because the plan has no values for them. The reasons of an event are:

- No scenario states an attempt of the event.
- An argument has another form than the five above, such as a call of a function, a `let`, a field of a record that is not the identity, or a field of a field of an input.
- Two arguments give one name two values, as an event that takes the draft whole and a field of it.
- The scenario states no value for an argument that the element writes, other than a field of an input, or the element writes no argument that the scenario states. The plan has no form for a name without a value.
- A literal differs from the scenario's value, or the state before holds no record with the identity. When the scenarios of the event have different reasons, the entry gives each.
- The event's arguments decide some parameters of a declared element on the path and not all, no line places or opens a declared element whose parameters the arguments decide, or only a line inside the element does.
- The element, an element on the path, the line that sets the slot, or the line that sets the collection of a name stands under `when`, or `if` chooses the event. The plan covers no condition.

The command exits 0 also when `uncovered` holds an entry, and it then prints the number of events and the number of codes on stderr. The runner decides what an event or a code without a case means for the project.

## vard journeys

```text
vard journeys [-o OUTPUT]
```

Prints the plan of each journey that the project states ([language reference §12](language-reference.md#12-journeys)) against the project's interface, as JSON on stdout, or writes it to OUTPUT. For each step, the plan names the element that performs it, and how a person comes to that element from where the step before left them: the elements that the person leaves, and those that the person enters. The agent that changes the interface files reads the plans before and after a change, and compares two layouts on the same journey. Vard knows no gesture, so the plan counts no unit: a reader counts the pages, the tabs, the forms, and the fields from the kinds of the elements.

The command reads every file that `[project]` of `vard.toml` lists, and checks each as [vard cases](#vard-cases) checks it, without the rules of descriptions. It reads no scenario, so it needs no database. A file that does not check, and a pattern of `[project]` that finds no file, give no plan. With `-o`, the command writes OUTPUT only when it has a plan.

The command exits 0 also when a step has no way, and it then prints the number of such steps and of the steps `elsewhere` on stderr. No length of a way fails a journey: the plan compares, and the reader judges.

The plan reads the whole model, with the declarations that a mark `planned` covers ([language-reference.md §10.6](language-reference.md#106-planned-declarations)): a session that designs a roadmap item reads the plan of a journey before any code exists. So `elements` holds a planned element too, which the plan of `vard cases` leaves out. A planned declared element, and each element inside it, has `"planned": ITEM`, with the item of the mark that covers it.

The plan has two parts: `elements`, as `vard cases` prints them ([Elements](#elements)), and `journeys`, one entry for each journey in the order that the files are read. A journey has its `title`, its `file` and `line`, its `actor`, `story` and `milestone` where it cites one, `start` if it names one, and `steps`. `story` and `milestone` hold the texts of the journey's lines `story` and `milestone`, as `"story": "F2"` and `"milestone": "sales/first-demo"`: Vard reads no file of stories and no map, so a program that reads the plan compares them. `start` holds the element, and `parameters`, each parameter of the element with `{"runner": true}`: its value is the reader's to choose.

This is the plan of the first journey in [tests/fixtures/crm](../tests/fixtures/crm), with its elements left out:

```json
{
  "title": "A user adds a customer and moves it to the demo",
  "file": "specs/journeys.vard",
  "line": 4,
  "actor": "user",
  "start": {"element": 1},
  "steps": [
    {
      "line": 6,
      "actor": "user",
      "does": {"event": "create_customer", "arguments": {}},
      "element": 11,
      "leaves": [],
      "enters": [
        {"element": 2, "slot": "content"},
        {"element": 3, "slot": "items"},
        {"element": 6, "slot": "content"},
        {"element": 7, "slot": "toolbar"},
        {"element": 11, "slot": "on_click", "opened": true}
      ],
      "within": [12],
      "place": [1, 2, 3, 6, 7, 11],
      "also": []
    },
    {
      "line": 7,
      "actor": "user",
      "sees": {"state": "customers"},
      "element": 6,
      "leaves": [11, 7],
      "enters": [],
      "within": [7, 8, 9, 10],
      "place": [1, 2, 3, 6],
      "also": [15]
    },
    {
      "line": 8,
      "actor": "user",
      "does": {"event": "move_customer", "arguments": {"stage": "demo"}},
      "element": 15,
      "leaves": [6, 3],
      "enters": [{"element": 4, "slot": "items"}, {"element": 15, "slot": "content"}],
      "within": [16, 17],
      "place": [1, 2, 4, 15],
      "also": []
    },
    {"line": 9, "actor": "user", "elsewhere": "calls the customer to agree on a date"}
  ]
}
```

The journey starts at `Workspace` (1). The first step enters its tabs (2), the tab Customers (3), `CustomerTable` (6), the button "Add customer" of the table's toolbar (7), and `NewCustomerForm` (11), which the button opens, and `within` holds the form's fields (12). The second step leaves the form and the button, and stands at the table, which reads `customers`; `also` names `PipelineBoard` (15), which reads them too. The third step leaves the table and its tab, and enters the tab Pipeline (4) and the board, whose `on_drop` sends `move_customer` with the column's stage, which fits `"demo"`.

A step has its `line` and its `actor`. A step of a block `at` has `at`, which holds the block's element, and `parameters` as `start` has them. A step that names its response has `as`, the name ([language reference §12.3](language-reference.md#123-a-journey-that-runs)). The plan says where a step happens, and not what the step must give: it prints no `given` line, no `then` line, and no value of a `sees` step. A step has one of:

- **`does`**: the event or the action, as `{"event": NAME, "arguments": {...}}` or `{"action": NAME, "arguments": {...}}`, with the step's arguments by their parameters' names. A literal and every other written value is given as a [snapshot](#snapshot-formats) gives a value of the parameter's type, and a read of the response of a step before as `{"response": NAME, "field": FIELD}`. For a planned event it also has `"planned": ITEM`.
- **`sees`**: `{"state": NAME}` or `{"host": NAME}`.
- **`elsewhere`**: the step's text. The step leaves the trail as it was, and has nothing else.

A step `does` or `sees` that an element performs has:

- **`element`**: the element that performs the step. An element performs `does EVENT` when a slot of type `event` sends EVENT, also through an `if` between two events, `does ACTION` when a slot runs ACTION, and `sees NAME` when a slot holds the state or the host value itself, or a text that inserts it. The plan reads no `let` and no other expression of a slot, and no text that also inserts such an expression, as `{1 + 1}` or a call, so a table whose rows a `let` gives does not perform `sees` of the state that the `let` reads. A literal argument of the step must fit what the element writes for the parameter: a literal must equal it, `absent` fits `absent`, and a parameter of a declared element whose type is not optional does not fit `absent`. Any other value fits, and an argument of the step that is no literal fits every element.
- **`leaves`**: the elements of the actor's trail that the person leaves, the last first.
- **`enters`**: the elements that the person enters, in order, to the element. Each has `slot`, the slot of the element before it that holds it, places it, or opens it. `"opened": true` marks a declared element that a slot opens or references: it is shown elsewhere. `"when": true` marks an element that stands under `when`, or that a line under `when` sets: the plan passes a condition, and the reader judges it.
- **`within`**: the elements that the element's lines write, and the declared elements that they place inside it, as the fields of a form or the confirmation of a button.
- **`place`**: the actor's trail after the step, from its start.
- **`also`**: the other elements that perform the step.

A step that no element performs, or that no way reaches, has **`unserved`** in their place, with the reason, and `also` lists the elements that perform it, if some do. So has a step of a block that nothing at the block's element performs, or whose element no way reaches.

### The way

Each actor has a trail: the elements from where it starts to where its last step left it. The journey's actor starts at the element that `from` names, and an actor without a start has no trail before its first step.

- A way from a trail leaves the trail's last elements, none or more, but never its start. It then enters elements, each a child of the element before it, which its lines write, or a declared element that a slot of it places, opens, or references.
- A way without a trail starts by entering a declared element that no line places or opens, as the frame of an application, `app` of `WebUI`.
- Of all the ways to all the elements that perform the step, the plan takes the one that enters the fewest elements, then the one that leaves the fewest, then the first in the files' order. The other elements are in `also`.
- After the step, the trail ends at the element that performs it, followed by the declared element that an `on success` reaction of the element opens, its own or a default one ([language reference §8.5](language-reference.md#85-sending-events)). Where several actions of the reaction open one, the last is taken. A person whom no reaction moves stays at the element: whether a dialog closes is the meaning of its kind, which only the host knows.
- A step of another actor moves only that actor's trail.

A step `does` or `sees` of a block `at ELEMENT:` ([language reference §12.1](language-reference.md#121-the-place-of-a-step)) happens at that element. A step `elsewhere` of a block leaves the trail as it was, as any such step does:

- Where the actor's trail does not hold ELEMENT, the way first goes to it, as to an element that performs a step.
- Of the elements that perform the step, the plan takes the one that the fewest moves from ELEMENT reach, then the first in the files' order, wherever in ELEMENT the actor stands. A move is one that a way makes, or the step from an element of the actor's trail, from ELEMENT on, to the next, as to a page that a reaction opened. The way to the element then enters the fewest elements, and then leaves the fewest.
- The way leaves the trail's last elements down to ELEMENT, and never ELEMENT itself. It enters no element that the trail holds up to ELEMENT, so a link back to where the person came from does not serve a step of the block. Where the trail holds ELEMENT more than once, as after a reaction that opens it again, ELEMENT is where the trail first holds it. Where a reaction opened an element that the trail holds up to ELEMENT, the actor stands outside ELEMENT: the way first leaves that element and what follows it, and no step from it counts as a move.
- A way from ELEMENT may enter a declared element that a slot opens or references, as a form or another page: Vard does not know which of them stands in ELEMENT's place. The step's `enters` shows it.
- After the block, the trail stays where the block's last step left it.

The plan does not say that a step is admitted after the steps before it, and it runs nothing: it reads the interface files as written.

## vard generate

```text
vard generate PLUGIN
```

Runs the generator of a plugin for the project of the current folder, and writes the generator's files. A plugin is an installed Python package that adds a generator to Vard, a source, or both; [generators.md](generators.md) says how to write a generator, and [plugins.md](plugins.md) how to give a source. A project turns a plugin on by naming it under `[plugins]` of its `vard.toml`, in a table that holds the plugin's settings ([language-reference.md §10.4](language-reference.md#104-vardtoml)). The command takes the plugin's name and, as every command does, [`--source`](#common-option). It takes no option of the plugin: what the plugin reads and writes stands in `vard.toml`, so every run of the project asks for the same files.

```toml
[plugins.tables]
model = "model.vard"
out = "schema.sql"
```

```sh
uv run vard generate tables
```

The paths of a plugin's settings and of the files that it writes are relative to the folder of `vard.toml`, whatever folder the command runs in. The command makes the folders that a file's path needs. It writes a file's text as UTF-8, with the line ends that the text holds. It prints nothing on stdout, and on stderr only an error or the note of a moved file.

The command keeps the list of the files that each plugin's generator wrote last, in `vard.generated.json` beside `vard.toml`. Commit that file with the generated files. A file of a plugin's list that a run of the plugin no longer writes is moved to the folder `.vard/backup`, under its path from the folder of `vard.toml`. The command notes each move on stderr, and still exits 0:

```text
vard: plugin tables no longer writes db/old.sql; moved it to .vard/backup/db/old.sql
```

- **The command removes no file.** A newer copy replaces an older copy of the same path in `.vard/backup`. Keep `.vard/` out of git.
- **It moves no file that is not in the plugin's list.** A file that no run writes and no list names stays where it is, also in a folder of generated files: a file that a person wrote, or one that a run wrote before the list existed. A file that the list of another plugin names is that plugin's, and stays too.
- **It writes over a file at a path of the run, with no copy,** as it always did. A change that a person makes in a generated file is lost with the next run, and so is a file that a person kept at a path that a generator starts to write. A moved file keeps a person's change.
- **A path of the list that holds no plain file is forgotten:** a person removed the file, or put a folder or a link there.
- **Two paths are one file when they are one path after their `..` and their links are read.** A path that differs only in the case of its letters is another path: the file of the old spelling is moved, and the new one is written. Two such paths of one list are one file on a disk that does not tell the case of letters apart, and the file is moved once.
- **A file outside the folder of `vard.toml`** goes under `.vard/backup/outside`, with its whole path. A file on another file system than the project's cannot be moved there: the command stops, and says to move the file away.
- **A plugin's name that stands twice in the list counts once,** with the files of both. A merge of two branches can leave the list so, with no conflict. A name whose value is no list of paths, also one of two, makes the file no list of generated files: the command stops and says to repair or delete it.
- **A run that is interrupted leaves the list of the run before it,** and no file of its own beside the list.
- **Run one `vard generate` of a project at a time.** Two runs at once each write the whole list, and the later one drops what the other added.

The command loads the plugin that it names, and only when `[plugins]` names it. A package that is installed runs no code in a project that does not name its plugin, and no other command loads a plugin's code: a command that reads a file of a plugin's source loads none.

A generator reports a place of the project that it cannot read or map as an error on stderr, with the place's file and line. The command then writes no file and exits 2, so that no part of the project is left out of the generated files in silence, and the files of an earlier run stay as they were. A file that cannot be written or moved is an error with the file's path, with exit 2; the files that the command wrote or moved before it stay so, and the list stays as the run before left it, so the next run finishes the work. The list is written to a new file beside it, which then takes its place, so the list is never left half written. A list that cannot be read, as after a merge that left both sides in it, is an error at `vard.generated.json`, and the command then writes and moves nothing: repair the file, or delete it, which leaves the files of earlier runs where they are. A generator that gives the path of the list as one of its files is an error with that path, and the command then writes and moves nothing, because the list would take the place of the generator's file. A path is the list's when it is the same file after the system has read its `..` and its links, and when it is another spelling of the list's name on a file system that does not tell `a.txt` from `A.txt`.

A plugin that cannot run is one error at `vard.toml`, with exit 2:

- the folder has no `vard.toml`, here or above, or the file cannot be read;
- `[plugins]` does not name the plugin;
- no installed package provides the plugin, or a second package registers its name, as a generator or as a source, for any interface;
- the plugin is written for another interface of `vard.plugin` than the installed Vard has ([generators.md](generators.md#the-interface-number)), in which case the command loads none of its code;
- the package's entry point is no `Plugin`;
- the plugin has no generator, as a plugin that gives a source only.

The repository of Vard holds two plugins with a generator. `tables` writes the PostgreSQL tables of an application model's states, and [its document](../plugins/tables/README.md) says how the tables follow from the model. `react` writes the React code of an interface that is written with `WebUI`, and [its document](../plugins/react/README.md) says how an element becomes code. The third plugin, [webui](../plugins/webui/README.md), gives a source and no generator.

## vard compare

```text
vard compare MODEL [--tables SNAPSHOT] [--inputs SCHEMAS] --map MAPPING
```

Compares a `.vard` model's entities with database tables, its inputs, structs, and enums with JSON Schemas, or both. Give `--tables`, `--inputs`, or both.

- **SNAPSHOT** is a Drizzle snapshot: the JSON file that `drizzle-kit generate` writes to the `meta` folder of its migrations (version 7, PostgreSQL).
- **SCHEMAS** is a JSON object that maps each module path to the JSON Schemas of what it exports, as inputs of a request: the Zod schemas of a module (`z.toJSONSchema` with `io: "input"`), or the Pydantic models of a Python module (`model_json_schema(mode="validation")`).
- **MAPPING** is a TOML file that ties the model to both.

```toml
names = "as_written"                             # optional: camel_case, the default, or as_written, which names a field's property as the field

[tables.Order]                                   # one section per entity
table = "orders"
columns = { product = "product_id" }             # a field stored under another name
references = { customer_name = "customer_id" }   # a field that stands for a reference outside the model, by a column or a list of columns
out_of_scope = ["sort_position"]                 # columns the model leaves out

[[inputs]]                                       # one entry per schema and input
schema = "src/schemas/orders.ts#orderUpdateInput"
input = "OrderPatch"
at = "data"                                      # the property that holds the fields
params = ["id"]                                  # properties for the event's other parameters
out_of_scope = ["internalNote"]                  # properties the model leaves out
properties = { order_date = "orderedOn" }        # a property whose name is not the field's

[[structs]]                                      # one entry per schema and struct
schema = "app/models.py#Mention"
at = "span"                                      # optional, as for an input
struct = "Span"                                  # out_of_scope and properties as for an input

[[enums]]                                        # one entry per schema and enum
schema = "app/models.py#Mention"
at = "kind"
enum = "MentionKind"
```

The mapping names each entity, input, struct, and enum as the model's file sees it. A field's property is its column's name in camelCase, unless `names = "as_written"` keeps the field's own name, as a Pydantic model writes it, or the entry's `properties` names it. A schema's `$ref` to a place in the same exported schema, as Pydantic writes `#/$defs/MentionKind` for every enum and nested model, is followed wherever the comparison reads a schema, `at` and each option of `anyOf` and of `oneOf` included, and a key beside it, such as `maxLength`, holds for the schema it points to, with the stricter of two limits and, of two `type` keys, the types that both accept. In an `anyOf`, an option that is itself an `anyOf` counts with its options, so a null inside it accepts null, an option that refers back to a union being read adds nothing to it, and one option twice is one option. A `oneOf` accepts a value of exactly one of its options, so its options are read as they stand: an option that is itself a `oneOf` is one option, and two null options accept no null. A key beside the options holds for every option, so a null option accepts null only when a `type`, an `enum`, or a `const` beside the options accepts it. A null option that keeps null out by an `enum` or a `const` of its own accepts no value, and is no option. A `type` that lists several types accepts a value of each, and a `null` in the list accepts null. The comparison reads a union of one option beside null. A union that keeps several options is not read option by option: for a field of another type than `json` it is reported as a difference, whatever stands beside the options, and a `json` field takes it as a value of any form. A `$ref` outside the exported schema, to a place it does not hold, or to itself stops the comparison, and so does a `oneOf` that holds one option twice, which accepts no value of that option, an `anyOf` or a `oneOf` beside a `$ref` to a schema that holds the same key, because both hold for the value, and a pattern beside an enum's values that Python's regular expressions cannot read, such as `\p{L}`. The pattern of a text field's property is not compared.

- **Tables**: for each stored field, the column's type, whether it may be null, and its default. A column that the database supplies must be an identity. A field that `references` lists is compared by presence only, and only when it names one column; a list of columns covers those columns. A `live` field that `references` does not list is not stored, so it is skipped. A column that no field, `references` entry, or `out_of_scope` entry covers is reported.
- **Inputs and structs**: for each field of an input or a struct, that the schema has its property, requires it exactly when the field cannot be omitted, accepts null exactly when the field may be absent, for a list accepts a null item exactly when an item may be absent, and has its type, with a text's length limit and an enum's values. A struct's field may be omitted when it may be absent or has a default. A field that the entity's `references` lists is compared by presence only. A property that no field, `params` entry, or `out_of_scope` entry covers is reported. Conditions that a JSON Schema cannot hold, such as refinements, are not compared. An enum whose values carry fields is reported as not compared, and so is a field whose type is a struct; an entry of its own compares the struct.
- **Enums**: that the schema is a string schema that accepts the enum's values, in any order. A `const` of one text, as Pydantic writes `Literal["only"]`, accepts that value. A length limit, a pattern, an `enum`, or a `const` beside the values, as one beside an enum's `$ref`, narrows the values the schema accepts.

The output lists each compared entity, input, struct, and enum with what it was compared against, with each of its differences indented below it, and ends with `differences: N; columns out of scope: X; properties out of scope: Y`. The command exits 2 when it cannot compare, for example because a file is missing or `vard check` reports problems in the model.

The command compares the built model, the model without the declarations that a mark `planned` covers ([language-reference.md §10.6](language-reference.md#106-planned-declarations)): a table has no column of a planned field, and a schema has no property of one. The mapping names no planned entity, input, struct, or enum, and one that does names what the model does not see.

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

## vard graph

```text
vard graph [-o OUTPUT]
```

Prints the project's files, what they declare, and the references between the declarations as a graph, as JSON on stdout, or writes it to OUTPUT. [Graphify](https://graphify.com) reads the graph, so that a person or an agent can ask where a name is declared, what a file holds, which events change a state, and which elements send an event. The graph has the form that Graphify's extractors return, `nodes` and `edges`, which is also the form of the graph that `graphify extract --no-cluster` writes. Vard does not run Graphify, and Graphify needs no change to read the graph.

The command reads every file that `[project]` of `vard.toml` lists, and every file that one of them imports. It checks each listed file as [vard check](#vard-check) checks it, without the rules of descriptions, so it needs no database. The same files give the same text, from whichever folder of the project the command runs.

A file that does not check, and a pattern of `[project]` that finds no file, give no graph: a file that is left out would leave its declarations out in silence. With `-o`, the command writes OUTPUT only when it has a graph, so a problem leaves OUTPUT as it was.

The graph holds the references that the check of the project resolves by itself: [References](#references) lists them. It does not hold a name that an expression or a type writes: no edge says which state an event only reads, which code it reports, which type a field or a parameter has, or which host value or top-level `let` a line reads. It also has no edge from an event to the rule that it cites, and none from an element to an action that it runs. An element under a description or under an entry of one ([language reference §7.4](language-reference.md#74-an-element-under-a-description-or-an-entry)) is no node, and no reference comes from it.

### Nodes

The graph has a node for each file and for each declaration of a file.

| Node | `id` | `label` |
|---|---|---|
| A file | Its path from the folder of `vard.toml`: `specs/actions.vard`. In the `id`, `#` is written `%23` and `%` is written `%25`, so that only the `id` of a declaration holds `#`. | Its name: `actions.vard` |
| A declaration | Its file's `id`, `#`, its kind, `.`, and its name: `specs/actions.vard#event.create_customer` | Its name: `create_customer` |

A declaration's kind is the word that declares it. Two kinds of declaration qualify the name, because the name alone does not identify the declaration in its file:

| Kind | Declaration |
|---|---|
| `describe` | A description. |
| `element`, `action`, `host` | A term of a description ([language reference §7.1](language-reference.md#71-entries-of-a-description)): `specs/ui_kit.vard#element.form`. |
| `element` | An element declared at the top of a file, as `form NewCustomerForm:` ([§8.1](language-reference.md#81-writing-elements)). Its own kind qualifies its name: `specs/ui.vard#element.form.NewCustomerForm`. |
| `rule-code` | A code of `rule codes:` ([§9.4](language-reference.md#94-rule-codes)). Its description qualifies its name, because each description declares its own codes: `specs/ui.vard#rule-code.CrmScreens.board_field_not_in_table`. |
| `rule` | A `rule "ID":` block; its name is the ID ([§10.3](language-reference.md#103-rule-ids-and-citations)). |
| `code` | A code of `codes:`. |
| `contract` | The file's contract. |
| `type`, `enum`, `entity`, `struct`, `input`, `state`, `let`, `event` | A declaration at the top of a file that starts with this word. |
| `scenario` | A scenario; its name is its text. |

Each node also has `source_file`, the path of its file, `source_location`, the line of the declaration as `L19`, or `L1` for a file, and `file_type`, which Graphify requires and which is `code`.

### Edges

These edges say what holds what, and which file names which:

| `relation` | From | To | `source_location` |
|---|---|---|---|
| `contains` | A file | Each declaration of the file outside its descriptions, and each description | The line of the declaration |
| `contains` | A description | Each of its terms, rule codes, and `rule "ID":` blocks | The line of the entry |
| `imports_from` | A file | Each file that it names after `from`: the file of an import, and the file of its parent | The first line that names the file |

A file that names another on several lines has one `imports_from` edge to it. Each edge has `source_file`, the path of the file that states it, and `confidence`, which is `EXTRACTED`, Graphify's mark for what is read from the source and not inferred. An `imports_from` edge also has `context`, which is `import`, as Graphify's own edges of that relation have: Graphify answers a question about imports from the edges of that context.

### References

These edges are the references between declarations. Each comes from what the check holds, and none from a guess:

| `relation` | From | To | `source_location` |
|---|---|---|---|
| `imports` | A file | Each name or code that an import writes, and each rule of `import rule "ID"` ([language reference §10.2](language-reference.md#102-imports)). A term that the imported file takes from its chain is the nearest declaration up that chain, which is the specialization where a file specializes the element. | The line of the name |
| `inherits` | A description | Its parent, after `as` ([§10.1](language-reference.md#101-chains)) | The line of the description |
| `inherits` | An element that specializes another | The element of its base ([§7.3](language-reference.md#73-specialization)) | The line of the element |
| `governs` | A contract | Each event that its `events:` lists | The line of the event's name |
| `writes` | An event | Each state that a defining line of the event states ([§9.5](language-reference.md#95-rules-over-events)) | The line of the event |
| `runs` | An event | Each action that its `effects:` names, under any condition | The line of the event |
| `sends` | An element declared at the top of a file | Each event that it sends, or that an element inside its lines sends ([§8.5](language-reference.md#85-sending-events)) | The line of the call |
| `places` | An element declared at the top of a file | Each declared element that it or an element inside its lines places, or names in a slot marked `reference` or after an action | The line of the element whose lines place or name it |
| `tests` | A scenario | The event that its `when` line attempts ([§11](language-reference.md#11-scenarios)) | The line of the attempt |

The parent of a description is no import: the file has an `imports_from` edge to the parent's file, and the description an `inherits` edge to the parent. An `imports` edge has `context`, which is `import`, as an `imports_from` edge has. The graph holds one edge of a relation between two nodes: the first. An element without a name has no node, so what it sends and places belongs to the declared element around it.

`imports` and `inherits` are Graphify's own words. The other relations are Vard's.

### Reading the graph with Graphify

Write the graph to a folder of its own, and name the file with `--graph` in the commands of Graphify that take it. `graphify-out/graph.json` is where Graphify keeps the graph of the project's code, so writing there replaces that graph. Graphify writes a `cache` folder beside the graph that it reads.

```sh
mkdir -p vard-graph
uv run vard graph -o vard-graph/graph.json
graphify explain create_customer --graph vard-graph/graph.json
graphify path PipelineBoard customers --graph vard-graph/graph.json
graphify query "which files import actions.vard" --graph vard-graph/graph.json
```

## vard docs

```text
vard docs
```

Prints the path of each document that the installation holds, one path on a line, so that an agent in a project that uses Vard reads the documents of the version that it runs. The documents of Vard come first: the [agent guide](agent-guide.md), this document, [generators.md](generators.md), [host.md](host.md), the [language reference](language-reference.md), and [plugins.md](plugins.md). The documents of each other installed package that registers a command or a plugin follow.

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

Vard promises only what this section says. The other modules that a command imports, such as `vard.application` above, can change with every version, so a package that adds a command names the exact version of `vard` that it was written for. A plugin that gives a source has promises of its own ([plugins.md](plugins.md#what-vard-promises)), and so has one with a generator ([generators.md](generators.md#what-vard-promises)).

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
