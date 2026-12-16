# Examples

Each example is a Vard specification with its scenarios. The unit tests and `scripts/check.sh` run all of them, so they stay in step with the compiler.

Run the commands from the repository root.

| Example | What it shows |
|---|---|
| [release-gate](release-gate/SKILL.md) | A skill contract: an agent skill whose prose sits beside `contract` blocks that state which merge attempts a checker refuses, with rule IDs, evidence, citations, and a journal of records |
| [shop](shop/) | An application model of products and orders: exact decimals, entities, states and their invariants, eight events with requirements, postconditions, and effects, host values, and the staff screens that send the events, with descriptions that carry their own rules |

## release-gate

[SKILL.md](release-gate/SKILL.md) is the skill; its `contract` blocks form one contract. [scenarios.md](release-gate/scenarios.md) holds fact snapshots and the outcome each one must have.

```sh
uv run vard check examples/release-gate/SKILL.md
uv run vard scenarios examples/release-gate/SKILL.md examples/release-gate/scenarios.md
```

`vard check` reports `problems: 0`, and `vard scenarios` reports every scenario as passing. With `--mutate`, `vard scenarios` also takes each tested part of a rule out in turn and reports whether a scenario detects the deletion.

`vard decide` decides one attempt, as an agent hook would. It reads a snapshot in JSON, exits 0 when the attempt is admitted, and exits 2 when it is refused or cannot be decided.

## shop

The files form one chain through `as`: [app.vard](shop/app.vard) says what the specification is about, [model.vard](shop/model.vard) holds the data and its rules, [actions.vard](shop/actions.vard) the events, and [ui.vard](shop/ui.vard) the screens. [web_ui.vard](../plugins/webui/src/vard_webui/web_ui.vard) of the plugin `webui`, which the example's [vard.toml](shop/vard.toml) names, and [admin_ui.vard](shop/admin_ui.vard) describe the interface elements that the screens use. [scenarios.md](shop/scenarios.md) runs the events.

```sh
uv run vard check examples/shop/ui.vard
uv run vard scenarios examples/shop/actions.vard examples/shop/scenarios.md
```

`vard check` checks the whole chain and runs the rules of the interface descriptions. `vard scenarios` runs every scenario: admission, transitions, and loaded states.

`vard verify` checks one transition of an implementation against the model, with its response and the effects it performed. `vard snapshot` reads the model's state from a Postgres database or a SQLite file, and `vard decide --state` checks that state against the invariants. [docs/cli.md](../docs/cli.md) describes every command.
