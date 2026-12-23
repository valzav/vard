# Vard

Vard is a notation for formal rules that sit beside prose. A Vard contract states who may record which event, under which conditions, with which evidence, and with which refusal code, so that a checker can explain why an attempt is admitted or refused. A Vard application model states an application's data, the rules that hold on it, the events that change it, and the screens that send those events.

Vard is a specification language, not a programming language. It states rules for people and coding agents; source code implements them. When a rule needs a computation that Vard lacks, the rule stays prose, or the specification declares the computation as a `host` function that the implementation supplies.

The compiler checks a specification, and its evaluator decides attempts and checks states by it. The `vard` command has these subcommands:

- `vard check` checks a contract, a `.vard` file and the files it refines or imports, or every file of a project: names, sorts, presence, decimal places, codes, labels, descriptions, and interface elements. When a model has no problem, it runs the rules of its descriptions and lists the events that Vard cannot run yet.
- `vard scenarios` runs fact-snapshot scenarios and the journeys that state a check, and with `--mutate` checks that the scenarios detect the deletion of each tested part of a rule.
- `vard decide` decides one attempt for an agent hook or another write path, and fails closed.
- `vard verify` checks one transition of an implementation against an application model.
- `vard snapshot` reads an application model's state from a Postgres database or a SQLite file.
- `vard drive` runs a model's scenarios, and its journeys with a check, against an implementation and checks each transition. With `--cases`, it runs the cases of the interface, each through a command of the project that performs it, and then the journeys with a check, each step through the element that `vard journeys` names for it.
- `vard cases` prints the cases that a project's interface and scenarios state, for a runner that performs them on the implemented interface.
- `vard journeys` prints, for each step of each journey of a project, the element of the interface that performs it and the elements that a person leaves and enters on the way to it.
- `vard generate` runs the generator of a plugin that the project names, and writes its files. The plugin `tables` of this repository writes the PostgreSQL tables of an application model's states.
- `vard compare` compares an application model with an implementation's database tables, from a Drizzle snapshot, and with the JSON Schemas of its inputs.
- `vard requirements` prints what a `.vard` file must meet, for an agent to read before it implements or refines the file: the file's chain whole, then what it imports, reads, and names.
- `vard graph` prints a project's files, what they declare, and the references between the declarations as a graph that [Graphify](https://graphify.com) reads, for navigation.
- `vard docs` prints the paths of the documents that the installation holds, such as the language reference.

An installed Python package can add commands of its own to `vard` ([docs/cli.md](https://github.com/valzav/vard/blob/main/docs/cli.md#commands-of-other-packages)).

## Example

Part of a rule from [examples/release-gate](https://github.com/valzav/vard/blob/main/examples/release-gate/SKILL.md): merge a pull request only when its latest review passes and covers its exact head.

```text
event merged(pr) by agent:
    rule "GATE-MERGE-01"
    evidence:
        review = review_of(pr)  else review_required(pr)
    requires:
        review.verdict == "pass"  else review_failed(review)
        review.covered == pr.head  else review_stale(review.covered, pr.head)
```

## The core and descriptions

An application model has two kinds of declarations. The core of Vard defines what its own constructs mean: events, admission, codes, state, presence, and sorts. A description declares terms whose meaning only the host knows: interface elements, host actions, and host values. Vard checks each use of a term against the types that the description declares, and runs the rules that the description states about its terms; what a term does is up to the implementation. A model can therefore replace one description with another, such as the elements of another kind of interface, and keep its data and events.

The word `describe` does not mark the boundary. Every `.vard` file has a header, `describe NAME`, which comes first or after the file's imports, and the file's body holds both core declarations and terms; a `describe NAME:` block holds terms inside a file. The kind of declaration decides the side:

- The core: codes, types, enums, entities, structs, states, inputs, definitions, the contract header, events, scenarios, and journeys.
- Terms: `element KIND:`, `action`, and `host` entries, and a description's `rule codes:`, its rules in `requires:`, and its `on success:` and `on refused:` reactions.

The mechanism itself belongs to the core. A description adds names, not syntax: the grammar alone decides how every line splits, and a description's rules are written in the core's expressions and read only standard facts about the model as written. Vard knows which slots a `page` has and what types they take, not what a page is.

Terms are not only interface elements. In [actions.vard](https://github.com/valzav/vard/blob/main/examples/shop/actions.vard), `describe Server:` declares `host today: date` and `action notify_supplier(supplier_name: text)`; events read `today` in expressions and name `notify_supplier` in `effects:`.

A contract has no descriptions: a `describe` inside a `contract` fence is a syntax error, and a contract declares what the host observes in its own `checks:` section. The [language reference](https://github.com/valzav/vard/blob/main/docs/language-reference.md) states descriptions in [§7](https://github.com/valzav/vard/blob/main/docs/language-reference.md#7-descriptions-and-elements), host values and actions in [§4.13](https://github.com/valzav/vard/blob/main/docs/language-reference.md#413-host-values-and-actions), and the rules of descriptions in [§9](https://github.com/valzav/vard/blob/main/docs/language-reference.md#9-rules-of-descriptions).

## Install

Vard needs Python 3.13 or later. `vard snapshot` needs a Postgres server unless it reads a SQLite file, and so does `vard drive` unless `[drive]` of `vard.toml` names a SQLite file or a command of the project that reads the state.

With [uv](https://docs.astral.sh/uv/), add Vard to the project that uses it:

```sh
uv add vard
uv run vard --help
```

Or run it from a checkout of this repository, which also holds the examples:

```sh
git clone https://github.com/valzav/vard.git
cd vard
uv sync
uv run vard check examples/shop/ui.vard
```

## Documentation

- [Language reference](https://github.com/valzav/vard/blob/main/docs/language-reference.md): syntax and semantics.
- [Commands](https://github.com/valzav/vard/blob/main/docs/cli.md): every `vard` command, its options, and its exit codes.
- [Plugins](https://github.com/valzav/vard/blob/main/docs/plugins.md): how a project uses a plugin, which gives it a source of `.vard` files, and how to write one.
- [Generators](https://github.com/valzav/vard/blob/main/docs/generators.md): how a project uses a plugin's generator, which writes files from the specification, and how to write one.
- [The module for a host](https://github.com/valzav/vard/blob/main/docs/host.md): what the program that serves a model reads of a file.
- [Guide for coding agents](https://github.com/valzav/vard/blob/main/docs/agent-guide.md): what to run, in which order, what each failure asks for, and what to report, in a project that uses Vard.
- [Examples](https://github.com/valzav/vard/blob/main/examples/README.md): a skill contract and an application model, with scenarios.
- [Notation changes](https://github.com/valzav/vard/blob/main/src/vard/notation.md): what each breaking change of the notation changed, and how to rewrite a file.
- [Interface cases in a browser](https://github.com/valzav/vard/blob/main/packages/vard/README.md): a JavaScript package that performs the cases of `vard drive --cases` on a web application.
- [Editor support](https://github.com/valzav/vard/blob/main/editors/README.md): a tree-sitter grammar and a Zed extension.
- [AGENTS.md](https://github.com/valzav/vard/blob/main/AGENTS.md): how to work on Vard itself, for people and coding agents.

## Status

Vard is in early development, and its syntax may still change. Each breaking change raises the notation number that a project's `vard.toml` names; [notation.md](https://github.com/valzav/vard/blob/main/src/vard/notation.md) says what each one changed and how to rewrite a file.

`vard drive`, `vard cases`, `vard journeys`, `vard generate`, `vard compare`, and `vard graph` are not settled: a version may change them without notice.

Vard itself generates no application code. It writes only the plan of an interface's cases, with `vard cases`, the plan of a project's journeys, with `vard journeys`, and the graph of a project's declarations, with `vard graph`. A generator is a plugin, which `vard generate` runs. Two plugins of this repository hold one: [tables](https://github.com/valzav/vard/blob/main/plugins/tables/README.md) writes the PostgreSQL tables of a model's states, and [react](https://github.com/valzav/vard/blob/main/plugins/react/README.md) writes the React code of an interface that is written with `WebUI`. A third, [webui](https://github.com/valzav/vard/blob/main/plugins/webui/README.md), generates nothing: it gives `WebUI`, a description of the terms of an interface in a web browser, to the projects that name it.

## License

Vard is licensed under the [Apache License 2.0](https://github.com/valzav/vard/blob/main/LICENSE).
