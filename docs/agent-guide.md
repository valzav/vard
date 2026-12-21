# Working in a project that uses Vard

This guide is for a coding agent in a project whose specification is written in Vard: an agent that changes the specification, or implements it. It says what to run, in which order, what each failure asks of the agent, and what a report must say. [language-reference.md](language-reference.md) states the language, and [cli.md](cli.md) states every command, its options, and its exit codes. [AGENTS.md](../AGENTS.md) says how to work on Vard itself, which this guide does not cover.

`vard docs` prints the paths of these documents in the installed version of Vard. Read them there, and not on the web, where they can describe another version.

The examples run in [tests/fixtures/crm](../tests/fixtures/crm), a small project: its `vard.toml` lists the files of its specification in `specs/` and names, in `[drive]`, the commands of [drive/crm.py](../tests/fixtures/crm/drive/crm.py), which implement its events. Every command runs from the folder of `vard.toml`. The examples write `vard`; run it as your installation does, such as `uv run vard` in a clone of Vard.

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

A declaration that the implementation does not meet yet carries the mark `planned "ITEM"`, which names the roadmap item that will build it ([language-reference.md §10.6](language-reference.md#106-planned-declarations)). A change that only specifies an item marks each declaration that it adds, or the description of a file that holds nothing else. It changes no declaration without a mark: it states a change of a built event or page as a `rule "ID":` block with the mark. `vard check` lists the marks, and reports a line without a mark that reads a marked declaration. The change that builds an item removes its marks, and gives the state map of `vard snapshot` and of `vard drive` the query of each state and the column of each field that it built: while a declaration is planned, the commands that read the implementation's data read none of it.

`vard check` and `vard scenarios` judge the specification alone. They run no code of the implementation, so after a change of the specification, run the loop below to learn whether the implementation still meets it.

## Implementing an event

1. Read what the file must meet:

   ```sh
   vard requirements specs/actions.vard
   ```

   The `>` lines in the output are instructions to follow, and the rest is what the code must meet. A declaration with the mark `planned "ITEM"`, or under a heading that ends with it, is the work of that roadmap item. An agent of another item does not implement it, and does not report it as missing. The agent that builds the item implements what its marks cover, and removes those marks in the same change.
2. Write the code.
3. Run the implementation against the specification, in one of two ways:

   - **`vard drive`** runs the project's scenarios, and its journeys with a check, against the implementation, through the commands that `[drive]` of `vard.toml` names, and checks each transition ([cli.md, vard drive](cli.md#vard-drive)):

     ```sh
     vard drive
     ```

     `vard drive --cases` runs the cases of the interface, each through a command of the project that performs it, and then the journeys with a check, each step through that command.
   - **`vard verify`** checks one transition that the implementation made, which a test of the project writes as a [transition snapshot](cli.md#transition-snapshots):

     ```sh
     vard verify specs/actions.vard move.json
     ```

     Exit 0 means that the transition conforms, 1 that it does not, and 2 that it could not be checked. A test that runs `vard verify` tells a wrong implementation from a broken test.

A line that fails shows a difference between the implementation and the specification. Fix the code, or, when the specification is wrong, change the specification by the loop above. `[[drive.failing]]` of `vard.toml` names the lines that the implementation is known to fail, each with the item that will fix it ([cli.md, Lines known to fail](cli.md#lines-known-to-fail)). Add a mark only when the project decides to defer the fix, never to hide a line that the task should fix.

## Other commands

A project may also run the commands below. The project's own instructions say when. A plugin's document says what its generator needs ([cli.md, Prerequisites](cli.md#prerequisites)).

- **`vard decide FILE SNAPSHOT`** decides one attempt, as a hook in front of an action does, or a test of the project ([cli.md, vard decide](cli.md#vard-decide)).
- **`vard generate PLUGIN`** writes the files of a plugin that `[plugins]` of `vard.toml` names, such as the tables of the model's states ([cli.md, vard generate](cli.md#vard-generate)).
- **`vard compare`** compares the model with the database tables and the JSON Schemas of the implementation, through a mapping file ([cli.md, vard compare](cli.md#vard-compare)).

An installed package can add commands of its own, which its own document describes ([cli.md, Commands of other packages](cli.md#commands-of-other-packages)).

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

### The runs of the implementation

| You see | It means | Change | Report |
|---|---|---|---|
| `vard drive`: a line with the status `failed`, and exit 1 | The implementation and the model differ in that line. | The code. The specification only when it states the rule wrongly. An entry of `[[drive.failing]]` only when the project decides to defer the fix. | An entry that you add, with its item. |
| `vard drive`: a line with the status `not checked`, and exit 2 | The run could not judge the line: a command of `[drive]` failed or did not start, its answer is no answer, the state could not be read, the state read after a load is not the state loaded, or the run crashed. | What the reason names: a command of `[drive]`, the state map, or the implementation where it failed under a command. For a `never` line whose change cannot be made, the line of the scenario. | Each such line that stays. |
| `vard drive`: a line with the status `not run` | The correct case of its scenario did not pass. | Nothing for this line. Repair the correct case. | Each such line that stays. |
| `vard drive`: under a journey, a `does` step with the status `failed`, and exit 1 | The implementation and the model differ at that step, on the state that the implementation's own steps before left. Every scenario of the step's event may still pass: each of them loads its own state. No entry of `[[drive.failing]]` holds a step of a journey. | The code. The specification only when it states the rule wrongly. When the step follows a block under `elsewhere`, the send command of `[drive]`, which must arrange the host values that it gets. | Nothing. |
| `vard drive`: under a journey with the mark `FAIL` or `ERROR`, a `does` step with the status `not run` | A step before it did not pass, so the implementation holds no state that the journey describes. | Nothing for this step. Repair the step that did not pass. | Each such step that stays. |
| `vard drive`: a journey with the mark `PLAN` or `SKIP` | No failure: the exit code does not change. The journey was not run against the implementation. It reads a planned declaration, the transition of one of its events is one that Vard cannot run yet, or it has no `does` step of an event. The lines under the journey give the reason. Under the mark `SKIP`, each `does` step of an event has the status `not run`, the first one too, and no step failed. | Nothing. | Each such journey. |
| `vard drive`: a line with the status `passed unexpectedly`, and exit 1 | The implementation meets a line that a mark gives as failing: an entry of `[[drive.failing]]`, or the mark `planned` of the line's event. | Remove the entry, or the marks `planned` of the item. | The marks that you removed. |
| `vard drive`: a line with the status `known to fail` or `planned`, or a scenario with the mark `SKIP` | No failure: the exit code does not change. A mark holds the line, or Vard cannot run the transition of the scenario's event yet. | Nothing. | Each such line and scenario. |
| `vard drive`: exit 2 with a problem of a file or of the project, and not for a line | A file or the project did not run: a file does not check or holds no scenario of an event and no journey with a check, the project has no `[drive]`, or an entry of `[[drive.failing]]` names no line or more than one. | `vard.toml`, or what `vard check` reports. | The files that did not run, when they stay so. |
| `vard drive --cases`: a case with the status `failed` and a text that the perform command gave | The interface did not perform the case, as when the page has no button for it. | The code of the interface. The specification of the interface only when it states the element wrongly. | Nothing. |
| `vard drive --cases`: under a journey, a `does` step with the status `failed`, and exit 1 | The interface did not perform the step, when one of the reasons is a text that the perform command gave or is `the interface stopped the attempt before it sent it`. Otherwise the implementation and the model differ at that step, on the state that the steps before left through the interface. A reason that starts with `the model does not admit the attempt` says that the model refuses the step's attempt on that state, by the line that the reason names. An interface that stopped such an attempt did what the model asks. | The code of the interface when the interface did not perform the step, and otherwise the code. For an attempt that the model does not admit, the journey or the rule at the line that the reason names. When the step follows a block under `elsewhere`, the perform command of `[drive]`, which must arrange the host values of its case. | Nothing. |
| `vard drive --cases`: under a journey, a `does` step with `not run: the plan of `vard journeys` gives this step no element` or `not run: the element of this step gives the attempt no case` | No failure: the exit code does not change. The interface cannot perform the step as a case, so the journey is not run through the interface. The reason follows the text. With a reason that depends on the values of the attempt or on the state, such as a record that the state does not hold, the steps before it were performed and judged. | Nothing, unless the task is that the interface serves the journey. Then the specification of the interface, which must hold an element that sends the step's event on a way that the actor can take, or the journey, as when an argument names a record by an identity that the journey chose in place of `NAME.FIELD`. | Each such journey, with the step and the reason. |
| `vard drive --cases`: after the counts, the list of the codes that no `refused` line reaches through an element | No failure. No case shows how the element answers the listed codes. | Nothing, unless the task asks for the `refused` line of a code. | The list. |
| `vard verify`: an answer that starts with `does not conform`, and exit 1 | The transition that the implementation made does not meet the model at the lines that the answer names. | The code. The specification only when it states the rule wrongly. | Nothing. |
| `vard verify`: an answer that starts with `could not check`, and exit 2 | No verdict: the snapshot is invalid, the model does not check or is one that Vard cannot run, or the run crashed. | What the reason names: the test that writes the snapshot, or what `vard check` reports. Nothing, when the event is one that `vard check` lists as one that Vard cannot run yet. | The transition, as not checked. |
| `vard decide`: an answer that starts with `refused CODE`, and exit 2 | The model refuses the attempt, at the line that the answer names. | Nothing in the specification, unless the rule states the wrong thing. In a hook in front of your own action, meet the rule that refused the action, or do not make the action. | The code and the line, when you stop. |
| `vard decide`: an answer that starts with `refused: could not decide`, and exit 2 | No rule refused the attempt. The exit code is that of a refusal, so a hook still blocks the action. | What the reason names: the snapshot, the adapter or the test that builds it, what `vard check` reports, a line of the model that gives an evaluation error, or a host value that breaks a line of its struct ([§4.6](language-reference.md#46-entities-and-structs)) at the line that reads it. | The reason. |
| `vard decide --state`: an answer that starts with `refused: the state breaks lines that name no code`, and exit 2 | The state of the snapshot breaks an invariant, a refinement of a stored field, or a line of a structure that a stored field holds, at the lines that the answer names. The host may not load that state. | The data, or the code that wrote it. The line of the model only when it states the wrong thing. | The lines that the answer names. |
| `vard compare`: a line of a difference, and exit 1 | The model and a table or a schema of the implementation differ. | The side that is wrong: the table or the schema, the model, or the mapping. An `out_of_scope` entry only for a column or a property that the model leaves out on purpose. | The side you changed. |
| `vard compare`: exit 2 | Nothing was compared: a file is missing or cannot be read, the model does not check, the mapping names what the model, the tables, or the schemas do not hold, or a schema holds what the comparison cannot read, such as a `oneOf` with one option twice. | What the message names: the path, the mapping, the file of the tables or of the schemas, or what `vard check` reports. | Nothing. |

### The commands that write or print, and every command

| You see | It means | Change | Report |
|---|---|---|---|
| `vard snapshot` or `vard requirements`: exit 2 | The command gave no output to rely on: a file does not check or is not found, or the state could not be read. | What `vard check` reports. For `vard snapshot`, the state map or the connection to the database. | Nothing. |
| `vard cases`, `vard journeys`, or `vard graph`: exit 2 | The command gave no output to rely on: a file does not check or is not found, or the folder has no project. | What `vard check` reports. | Nothing. |
| `vard cases`, `vard journeys`, or `vard graph` with `-o`: `vard: OUTPUT:` with a reason of the file system, such as `Is a directory`, and exit 2 | The specification checks, and the command could not write OUTPUT. | The path that `-o` names, its folder, or its permissions. | Nothing. |
| `vard generate`: an error with a file and a line of the project, and exit 2 | The generator cannot read or map that place. It wrote no file. | The specification at that place, to a form that the plugin's document states. Do not write a generated file by hand: the next run writes over it. | The place, when the specification is right and the plugin does not read it. |
| `vard generate`: an error at `vard.toml` or at `vard.generated.json`, and exit 2 | The plugin cannot run, the list of the generated files cannot be read, or the plugin's generator gives the path of the list as one of its files. It wrote no file. | `vard.toml`, the installed packages, the list, which you repair or delete, or the setting of the plugin that names the path. | The plugin, when no setting of it names the path. |
| `vard generate`: an error with the path of a file that could not be written or moved, and exit 2 | Writing stopped at that file. The files that the command wrote or moved before it stay, and the list of the generated files is that of the run before. | The file system: the path, its folder, or its permissions. Then run the command again, which finishes the work. | That the generated files are not whole, when it stays so. |
| `vard docs`: exit 2 | The installation of Vard holds no documents. | The environment: reinstall Vard, as the message says. | Nothing. |
| Any command: a message that names Vard's parser table and ends with `reinstall Vard` and a command of `uv` in parentheses, and exit 2 | The installation of Vard cannot parse a file: its parser table is missing, cannot be read, or was built from another grammar, from another text of Vard's module `grammar.py`, or with another version of Lark. The command judged nothing. | The environment: reinstall Vard with the tool that installed it. In a uv project that installs Vard, that is the command that the message names. Then run the command again. | Never that the command passed. |
| Any command: a message that names a command and the package or the packages that register it, and exit 2 | An installed package adds the command to `vard`, and the command cannot run: its code fails when Vard loads it, or two packages register its name. The command judged nothing. | The environment: install the version of the package that fits the installed Vard, or uninstall one of the two packages. Then run the command again. | Never that the command passed. |
| Any command: a Python traceback, a message that names the wrong place, or a message that offers a fix that its place refuses | A defect of Vard. | Nothing in the project that hides it. | The command, its input, and its output, so that the person can report the defect to Vard. |

## Done, and the report

A change of the specification is done when `vard check` of the project prints `problems: 0` and `vard scenarios` passes every scenario and fails no journey. An implementation is done when `vard drive` exits 0, `vard drive --cases` exits 0 when the project has a `perform` command, and the project's own tests pass. A project without `[drive]` runs `vard verify` in its tests instead, and each transition that they check must conform.

Exit 0 of `vard drive` lets a line that `[[drive.failing]]` marks fail, with the status `known to fail`. A mark excuses nothing else. A marked line that passes has the status `passed unexpectedly` and makes the run exit 1: remove its mark. A marked line that could not be checked makes the run exit 2, as any such line does.

Exit 0 of `vard drive` also lets a line of a scenario of a planned event fail or stay unchecked, with the status `planned` ([cli.md, Planned events](cli.md#planned-events)). Such a line that passes has the status `passed unexpectedly` and makes the run exit 1: the event is built, so remove the marks `planned` of its item.

Keep the checks of the specification apart from the runs of the implementation in the report. `vard check`, `vard scenarios`, and `vard requirements` run no code of the implementation: a passing scenario shows that the specification holds in that case, not that the code does, and a passing journey shows that the model admits its steps in their order, not that the implementation or the interface does. Only `vard drive` runs the implementation, and `vard verify` judges a transition that the implementation made. A journey that passes `vard drive` shows that the implementation takes its steps in their order; the run does not compare the values of the journey's checks. They show that the implementation meets the specification in the cases that ran, not in every case.

The report states each command that was run, with its exit code and the counts it prints, such as `5 of 5 scenarios pass; 13 of 13 lines pass` and `2 of 2 journeys pass; 3 of 3 lines pass`. It also states what was not run or not checked:

- each command of the loops above that was not run, and why;
- each scenario and each journey marked `SKIP`, each journey marked `PLAN`, and each line marked `not checked`, `not run`, `known to fail`, or `planned` by `vard drive`;
- the events that `vard check` lists as ones that Vard cannot run yet, which `vard drive` skips and `vard verify` cannot check;
- the events that `vard scenarios` lists after its counts, whose result no scenario states;
- the number of journeys that `vard scenarios` counts as `not run`, and each of them that the task changed;
- the codes that `vard drive --cases` lists after its counts, which no `refused` line reaches through an element, and the events and codes that it lists without a case;
- the rules that `rules for a project check:` lists, when only a file was checked.
