# Working in a project that uses Vard

This guide is for a coding agent in a project whose specification is written in Vard: an agent that changes the specification, or implements it. It says what to run, in which order, what each failure asks of the agent, and what a report must say. [language-reference.md](language-reference.md) states the language, and [cli.md](cli.md) states every command, its options, and its exit codes. [AGENTS.md](../AGENTS.md) says how to work on Vard itself, which this guide does not cover.

`vard docs` prints the paths of these documents in the installed version of Vard. Read them there, and not on the web, where they can describe another version.

The examples run in [tests/fixtures/crm](../tests/fixtures/crm), a small project: its `vard.toml` lists the files of its specification in `specs/`. Every command runs from the folder of `vard.toml`. The examples write `vard`; run it as your installation does, such as `uv run vard` in a clone of Vard.

## Where a rule goes

A rule of the specification goes to one of four places. Choose the first that fits.

1. **The notation**, when a checker can verify the rule: who may record an event, what the event requires, what it changes, what a state keeps, and what a screen sends. In `specs/actions.vard`, `exists before.customers[id]  else customer_missing` states that an update of a missing customer is refused.
2. **A `>` line**, when the rule needs judgment, or states how to build something, and no checker can verify it: a library to use, a file to start from, a behavior that a person judges. In `specs/data.vard`, `> Keep the customers in React state, and persist every change to browser localStorage.` A `>` line must not restate or contradict a rule that the notation states ([language-reference.md §1.3](language-reference.md#13-instructions)).
3. **A `host` entry**, when a rule needs a value or a computation that only the implementation has. The specification declares its name and type, and a `>` line under it says what it is. In `specs/data.vard`, `host seed_customers: set[Customer]` is the file of sample customers, and `reset_customers` reads it ([language-reference.md §4.13](language-reference.md#413-host-values-and-actions)).
4. **The code**, for how the implementation meets the specification. A specification states what must hold, not how.

When the notation cannot state a rule, write the rule as a `>` line or declare a `host` entry. Do not approximate the rule with a construct that states something else: a checker then verifies the wrong rule.

## Changing the specification

1. Read what the file must meet before you change it:

   ```sh
   vard requirements specs/actions.vard
   ```

   It prints each file of the file's chain whole, parent first, then each declaration that the file's specification imports or reads qualified, and each declaration that the type of a printed declaration names ([cli.md, vard requirements](cli.md#vard-requirements)).
2. Change the file.
3. Check the file, and then the project:

   ```sh
   vard check specs/actions.vard
   vard check
   ```

   Repeat until both print `problems: 0`. A rule of a root of the project may name a declaration of any listed file as `D.NAME`, without an import. A check of one file does not run such a rule: the line `rules for a project check:` lists it, and `vard check` without a file runs it ([language-reference.md §9.5](language-reference.md#95-rules-over-events)).
4. Run the scenarios:

   ```sh
   vard scenarios
   ```

   An event whose behavior changed needs a scenario that states its correct case and a line for each deviation, such as a `refused` line for each code that the event can report ([language-reference.md §11](language-reference.md#11-scenarios)). Without a file, `vard scenarios` lists each event that has `ensures` and no scenario with a `then` line other than `then admitted`.

   The command also runs each journey that states a check, one step after the other on the model ([language-reference.md §12.3](language-reference.md#123-a-journey-that-runs)). A journey without a check is marked `SKIP`: the model did not run it, and nothing says that the model admits its steps in their order.

A declaration that the implementation does not meet yet carries the mark `planned "ITEM"`, which names the roadmap item that will build it ([language-reference.md §10.6](language-reference.md#106-planned-declarations)). A change that only specifies an item marks each declaration that it adds, or the description of a file that holds nothing else. It changes no declaration without a mark: it states a change of a built event or page as a `rule "ID":` block with the mark. `vard check` lists the marks, and reports a line without a mark that reads a marked declaration. The change that builds an item removes its marks, and gives the state map of `vard snapshot` the query of each state and the column of each field that it built: while a declaration is planned, the command reads none of it.

`vard check` and `vard scenarios` judge the specification alone. They run no code of the implementation, so after a change of the specification, run the loop below to learn whether the implementation still meets it.

## Implementing an event

1. Read what the file must meet:

   ```sh
   vard requirements specs/actions.vard
   ```

   The `>` lines in the output are instructions to follow, and the rest is what the code must meet. A declaration with the mark `planned "ITEM"`, or under a heading that ends with it, is the work of that roadmap item. An agent of another item does not implement it, and does not report it as missing. The agent that builds the item implements what its marks cover, and removes those marks in the same change.
2. Write the code.
3. Check the implementation against the specification. `vard verify` checks one transition that the implementation made, which a test of the project writes as a [transition snapshot](cli.md#transition-snapshots):

   ```sh
   vard verify specs/actions.vard move.json
   ```

   Exit 0 means that the transition conforms, 1 that it does not, and 2 that it could not be checked. A test that runs `vard verify` tells a wrong implementation from a broken test.

A transition that does not conform shows a difference between the implementation and the specification. Fix the code, or, when the specification is wrong, change the specification by the loop above.

## Other commands

A project may also run `vard decide FILE SNAPSHOT`, which decides one attempt, as a hook in front of an action does, or a test of the project ([cli.md, vard decide](cli.md#vard-decide)). An installed package can add commands of its own, which its own document describes ([cli.md, Commands of other packages](cli.md#commands-of-other-packages)). The project's own instructions say when to run either.

## What each failure asks of you

Find the row by what the command printed. The column **Change** names the side that is wrong, and the column **Report** names what the person must hear beside the report of [Done, and the report](#done-and-the-report). "The specification" means a change by the loop of [Changing the specification](#changing-the-specification). Where the project has a process for a change of the specification, that process says who makes the change and who agrees to it.

Three rules hold for every row:

- **A run that could not judge is no verdict.** It shows neither that the implementation meets the specification nor that it does not. Repair what stopped the run, and run again.
- **Change the side that is wrong, not the side that is easier to change.** A scenario, an invariant, or a mark that changes only to make a command pass hides the difference that the command found.
- **Ask the person when a row names two sides and the task does not say which is wrong.**

### The checks of the specification

These commands run no code of the implementation, so no row here asks for a change of the code.

| You see | It means | Change | Report |
|---|---|---|---|
| `vard check`: a line `FILE:LINE: message`, and exit 1 | The file breaks a rule of the notation at that line, or does not parse. | The specification, at that line. | Nothing, once the check prints `problems: 0`. |
| `vard check`: a line `FILE:LINE: DESCRIPTION CODE (WITNESS): message`, and exit 1 | A declaration breaks a rule that the description states. | The declaration that the line names. The rule only when the task is to change the rule. | Nothing, once the check prints `problems: 0`. |
| `vard check`: the list `Events that Vard cannot run yet` | No failure: the exit code does not change. Nothing judges the listed part of each event. `vard decide` cannot decide an event whose admission is listed, and `vard verify` cannot check one whose transition is listed. | Nothing. Do not rewrite a rule with a construct that states something else to make Vard run the event. | Each listed event. |
| `vard check`: the line `rules for a project check:` | No failure. The rules that it lists did not run in the check of one file. | Nothing. Run `vard check` without a file. | The rules, when only a file was checked. |
| `vard scenarios`: a line with the status `failed`, and exit 1 | The scenario and the model differ. Both are the specification. | The side that states the rule wrongly: the line of the scenario, or the line of the model that the reason names. | Which side you changed, and why. |
| `vard scenarios`: a reason that ends with "`then admitted` checks admission alone" | Vard cannot run the transition of the event yet, so nothing checks the lines that state its result. The lines may be right. | Nothing by this answer alone, and never the event to make Vard run it. `then admitted` in place of the lines that state the result only when the person agrees: the scenario then states no result. | The event, and that no scenario checks its result. |
| `vard scenarios`: a line with the status `not run` | An earlier line of its scenario did not pass, so this line would pass or fail for the wrong reason. Under a journey, a step before the line failed, so no state follows. | Nothing for this line. Repair the line that has the status `failed`. | Nothing. |
| `vard scenarios`: under a journey, a `does` step with the status `failed`, and exit 1 | The model does not take the step after the steps before it. It refuses the attempt with the code that the reason names, or the lines of the event give no state that conforms. The journey and the model differ. Both are the specification. | The side that states the rule wrongly: the journey, in the order of its steps, its arguments, or its `given` lines, or the line of the model that the reason names. | Which side you changed, and why. |
| `vard scenarios`: under a journey, a `then` line or a `sees` step with the status `failed`, and exit 1 | The model admits the steps before the line, and holds another value than the line states. The reason gives the value that the model holds. | The side that states the value wrongly: the line of the journey, or the event that gave the value. | Which side you changed, and why. |
| `vard scenarios`: under a journey, a `given` line or the heading with the status `failed`, and exit 1 | The model does not hold the state that the journey starts with: the state breaks the invariant or the refinement that the reason names. | The `given` lines of the journey or of its file. The invariant only when the task is to change it. | Nothing, once the journey runs. |
| `vard scenarios`: a journey with the mark `SKIP` | No failure: the exit code does not change. The model did not run the journey, so the journey does not count as passed. The line under it gives the reason: the journey has no check, or one of its events has no state that the model can give. | A `then` line under a step or a value of a `sees` step, when the task is that the model runs the journey. Never the event to make the journey run. | The journey, when the task changed it or one of its events. |
| `vard scenarios`: exit 2 | A file was not judged: it does not check, parse, or run, or it holds no scenario and no journey with a check. | What `vard check` of the file reports. | The file, when it stays so. |
| `vard scenarios`: after the counts, the list of the events with `ensures` whose result no scenario states | No failure. No scenario states the result of the listed events. | A scenario for each listed event whose behavior the task changed. | Each other listed event. |
| `vard scenarios --mutate`: a line that starts with `undetected:`, and exit 1 | Every scenario passes, and none fails when the part that the line names is taken out of its line: the scenarios do not check its effect. | The scenarios: a scenario or a line that fails without the part. Not the rule. | Each part that stays undetected. |

### The checks of the implementation

| You see | It means | Change | Report |
|---|---|---|---|
| `vard verify`: an answer that starts with `does not conform`, and exit 1 | The transition that the implementation made does not meet the model at the lines that the answer names. | The code. The specification only when it states the rule wrongly. | Nothing. |
| `vard verify`: an answer that starts with `could not check`, and exit 2 | No verdict: the snapshot is invalid, the model does not check or is one that Vard cannot run, or the run crashed. | What the reason names: the test that writes the snapshot, or what `vard check` reports. Nothing, when the event is one that `vard check` lists as one that Vard cannot run yet. | The transition, as not checked. |
| `vard decide`: an answer that starts with `refused CODE`, and exit 2 | The model refuses the attempt, at the line that the answer names. | Nothing in the specification, unless the rule states the wrong thing. In a hook in front of your own action, meet the rule that refused the action, or do not make the action. | The code and the line, when you stop. |
| `vard decide`: an answer that starts with `refused: could not decide`, and exit 2 | No rule refused the attempt. The exit code is that of a refusal, so a hook still blocks the action. | What the reason names: the snapshot, the adapter or the test that builds it, what `vard check` reports, a line of the model that gives an evaluation error, or a host value that breaks a line of its struct ([§4.6](language-reference.md#46-entities-and-structs)) at the line that reads it. | The reason. |
| `vard decide --state`: an answer that starts with `refused: the state breaks lines that name no code`, and exit 2 | The state of the snapshot breaks an invariant, a refinement of a stored field, or a line of a structure that a stored field holds, at the lines that the answer names. The host may not load that state. | The data, or the code that wrote it. The line of the model only when it states the wrong thing. | The lines that the answer names. |

### The commands that print, and every command

| You see | It means | Change | Report |
|---|---|---|---|
| `vard snapshot` or `vard requirements`: exit 2 | The command gave no output to rely on: a file does not check or is not found, or the state could not be read. | What `vard check` reports. For `vard snapshot`, the state map or the connection to the database. | Nothing. |
| `vard docs`: exit 2 | The installation of Vard holds no documents. | The environment: reinstall Vard, as the message says. | Nothing. |
| Any command: a message that names Vard's parser table and ends with `reinstall Vard` and a command of `uv` in parentheses, and exit 2 | The installation of Vard cannot parse a file: its parser table is missing, cannot be read, or was built from another grammar, from another text of Vard's module `grammar.py`, or with another version of Lark. The command judged nothing. | The environment: reinstall Vard with the tool that installed it. In a uv project that installs Vard, that is the command that the message names. Then run the command again. | Never that the command passed. |
| Any command: a message that names a command and the package or the packages that register it, and exit 2 | An installed package adds the command to `vard`, and the command cannot run: its code fails when Vard loads it, or two packages register its name. The command judged nothing. | The environment: install the version of the package that fits the installed Vard, or uninstall one of the two packages. Then run the command again. | Never that the command passed. |
| Any command: a Python traceback, a message that names the wrong place, or a message that offers a fix that its place refuses | A defect of Vard. | Nothing in the project that hides it. | The command, its input, and its output, so that the person can report the defect to Vard. |

## Done, and the report

A change of the specification is done when `vard check` of the project prints `problems: 0` and `vard scenarios` passes every scenario and fails no journey. An implementation is done when the project's own tests pass and each transition that they check with `vard verify` conforms.

Keep the checks of the specification apart from the checks of the implementation in the report. `vard check`, `vard scenarios`, and `vard requirements` run no code of the implementation: a passing scenario shows that the specification holds in that case, not that the code does, and a passing journey shows that the model admits its steps in their order, not that the implementation or the interface does. `vard verify` judges a transition that the implementation made. It shows that the implementation meets the specification in that case, not in every case.

The report states each command that was run, with its exit code and the counts it prints, such as `5 of 5 scenarios pass; 13 of 13 lines pass` and `2 of 2 journeys pass; 3 of 3 lines pass`. It also states what was not run or not checked:

- each command of the loops above that was not run, and why;
- the events that `vard check` lists as ones that Vard cannot run yet, which `vard verify` cannot check;
- the events that `vard scenarios` lists after its counts, whose result no scenario states;
- the number of journeys that `vard scenarios` counts as `not run`, and each of them that the task changed;
- the rules that `rules for a project check:` lists, when only a file was checked.
