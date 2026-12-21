# Generators

A generator is a part of a plugin that reads a project's checked specification and writes files from it, such as the tables of a database. `vard generate` runs it ([cli.md](cli.md#vard-generate)). A plugin may give a generator, a source, or both, and [plugins.md](plugins.md) says how a plugin gives a source and how a project uses one. This document says how a project uses a generator, and how to write one.

## Contents

- [Using a generator](#using-a-generator)
- [Writing a plugin](#writing-a-plugin)
- [What a generator reads](#what-a-generator-reads)
- [What a generator reports](#what-a-generator-reports)
- [What Vard promises](#what-vard-promises)
- [The interface number](#the-interface-number)
- [The plugins of this repository](#the-plugins-of-this-repository)

## Using a generator

A project uses a generator in three steps:

1. **Install the plugin's package** in the environment that runs `vard`.
2. **Name the plugin** under `[plugins]` of the project's `vard.toml`. The plugin's table holds its settings, and the plugin's own document says which settings it takes.
3. **Run** `vard generate NAME` in the project's folder or below it.

A project that generates commits `vard.generated.json`, the list of the files that each generator wrote last, and keeps `.vard/` out of git: Vard moves a file there that a generator no longer writes ([cli.md](cli.md#vard-generate)).

```toml
[plugins.tables]
model = "model.vard"
out = "schema.sql"
```

```sh
uv run vard generate tables
```

A generator is code, and `vard generate` runs it with the rights of the person who runs the command. Vard loads a plugin's code only when the project's `vard.toml` names the plugin and `vard generate` asks for it. A package that is installed therefore runs no code in a project that does not name its plugin, and no other command of Vard loads a plugin's code. Vard never finds a plugin as a file beside a `.vard` file, so checking a specification never runs code that came with it.

## Writing a plugin

A plugin that generates is one object, a `Plugin`, that the package registers as an entry point of the group `vard.plugins.2`. The last part of the group is the [interface number](#the-interface-number) that the plugin was written for. The entry point's name is the plugin's name, in `[plugins]` and on the command line. A package may register several plugins.

```toml
[project]
name = "vard-states"
version = "0.1.0"
dependencies = ["vard"]

[project.entry-points."vard.plugins.2"]
states = "vard_states:plugin"
```

```python
from vard.plugin import Plugin, Problem, Project


def generate(project: Project) -> dict[str, str]:
    file = project.settings.get("model")
    if not isinstance(file, str):
        raise Problem(project.file, 1, "model of [plugins.states] is a path")
    names = [state.name for state in project.model(file).states]
    return {"states.txt": "".join(f"{name}\n" for name in names)}


plugin = Plugin(generate=generate)
```

A generator is a function that takes the project and gives the text of each file that it writes, by the file's path. The path is relative to the folder of `vard.toml`. A generator writes no file itself: Vard writes the files, and only when the generator reports no problem.

`vard.plugin` is the one module of Vard that a plugin imports, so a plugin that generates depends on `vard`. A plugin that gives a source only imports nothing. Every other module of `vard` may change without notice.

## What a generator reads

`vard.plugin` holds everything that a plugin reads. In interface 2, that is what a generator of database tables needs, and what a generator of an interface's code needs.

| Name | Contents |
|---|---|
| `Project` | The project that names the plugin. `settings` is the plugin's table of `[plugins]`, as TOML gives it. `file` is the path of `vard.toml`, which is the place of a problem of the settings. `model(FILE)` gives the checked model of a file, whose path is relative to the folder of `vard.toml`. `interface()` gives the checked interface of the project ([The interface of a project](#the-interface-of-a-project)). |
| `Model` | A checked application model, read as [vard snapshot](cli.md#vard-snapshot) reads it. `file` is the model's entry file. `states` are its states, in the model's order. `type(FIELD)` gives the type of a field's values. `identity(FIELD)`, for a field whose type is an entity, gives the field by which its values refer to a record: the identity of that entity. It is a problem at the field when no single state holds the records of that entity, and when the key has several fields. Two files may each declare an entity of one name, and the declaration tells the entity. |
| `State` | A state that owns an entity's records: its `name`, the `file` and `line` that declare it, the `fields` of a record, in the entity's order, and its `key`, the fields that key a record. A state of another type, which an interface may read, has no fields and no key. |
| `Field` | A field of an entity's or a struct's records: its `name`, the `file` and `line` that declare it, and whether it is an `identity` field and a `live` field. |
| `Type` | A type with its aliases followed. `kind` is `text`, `int`, `bool`, `date`, `timestamp`, `decimal`, `json`, `enum`, `entity`, `struct`, `group`, `input`, `list`, or `set`. For a type of another kind, which only an interface gives, `kind` is the type's own word, as `label`. `optional` says that the type is written `T?`. `name` is the name of an enum, an entity, a struct, an input, or a field group. `values` are an enum's values, and `carrying` those of them that carry fields; the fields themselves are not given. `precision` and `scale` are a decimal's. `length` is the `N` of `text(N)`. An interface also gives `item`, the type of the items of a list or a set, and `record`, the `Record` of an entity or a struct. An alias that holds itself, as `type Tree: list[Tree]`, gives its items once: `item` of that `item` is `None`. A model gives neither. |

A model is read as `vard snapshot` reads it, so a state is a `set[T]` of an entity's records. A file that does not check, a state that is a list, and an enum whose values carry fields are each a problem, which the model or the type reports for the generator.

### The interface of a project

`Project.interface()` gives an `Interface`: the elements that the files of `[project]` write, as [vard cases](cli.md#vard-cases) reads them, with what they read of the model. A project without `[project]` is a `Problem`. Each file is checked on its own, and files that do not check are an `Unmapped` that holds each of their problems.

| Name | Contents |
|---|---|
| `Interface` | `files` are the files of `[project]`. `elements` holds every element in the order written, a declared element before the elements that its lines write, and `declared` the declared ones. It holds no element that stands under a description or under an entry of one ([language reference §7.4](language-reference.md#74-an-element-under-a-description-or-an-entry)): such an element is no element of an interface. `type(FIELD)` gives the type of a field's values, and `label(FIELD)` the text of its display label, if the model gives it one: on the field's declaration, or on a line of the interface, as a text alone in the `label` slot of an element that shows the field. Vard keeps one text for a label's id, which is the name of the entity or struct and the name of the field. So where another file of the project declares an entity of the same name and gives that field a label there, a text that a line of the interface gives is not read, and `label(FIELD)` gives `None` for a field whose own declaration has no label. `base(DESCRIPTION)` gives the description that a description refines, as `WebUI` for `describe AdminUI as WebUI from "webui/web_ui.vard"`, and `None` for a description that refines none. `path(FILE)` gives a file's path from the folder of `vard.toml`, with `/` between its parts. `source(FILE)` gives the path that an import writes for a file that a source gives, as `webui/web_ui.vard`, and `None` for a file that no source gives. |
| `Element` | One element, with the `file` and `line` that write it and its `id` in the model. `kind` is its kind. `name` and `parameters` are those of a declared element. `parent` is the element whose lines write it, and `slot` the slot of the parent that holds it; an element that a reaction writes has a parent and no slot. `when` says that its line, or its declaration, stands under `when`, and `lets` holds the names of its `let` lines. `called` is the name before the colon of an element whose main value follows the colon, as `overview` in `tab overview "Overview": OverviewTab`. `slots` holds the values of each slot that the element sets, in the order written; `lines` the line that first sets each; `conditional` the slots that a line sets under `when`; and `conditioned` the first such line of each. `through` and `reactions` are described below. |
| `Kind` | A kind of element: its `name`, the `description` and `line` that declare it, its `base`, the kind that it specializes, if it specializes one, and its `root`, the kind at the end of the bases. `slots` holds its slots, with those of its base, in the description's order, and `exposes` the names that it exposes. Two elements of one kind have the same `Kind`. |
| `Description` | A description: its `name`, and the `file` and `line` that declare it. |
| `Slot` | A slot of a kind: its `name`, the `line` that declares it, its `type`, and its marks `main`, `subject`, `reference`, and `variant`. |
| `SlotType` | The type of a slot, or of an exposed name, as the description writes it. `name` is the type's own word, as `text`, `label`, `value`, `event`, `action`, `collection`, `input`, or the name of a kind; `list` for `list[T]`, `item` for `item of SLOT`, and `or` for a choice. It is empty for a type that the description gives in words. `optional` says `T?`, and `partial` says `partial T`. `item` is the type of a list's items, `options` are the types that `or` joins, and `of` is the SLOT of `item of SLOT`. `elements` says that a slot of the type holds elements. |
| `Exposed` | A name that a kind exposes to the lines of its elements: its `name`, its `type`, and `subject`, which says that the lines read the fields of its value by their names alone. |
| `Reaction` | An `on success` or `on refused` clause that an element follows, with the `file` and `line` that write it: its `outcome`, the `code` of `on refused CODE`, the `names` that bind the code's arguments, and its `actions` in order. `default` says that the clause is a default reaction of a description. |
| `Record` | An entity or a struct: its `name`, the `file` and `line` that declare it, `entity`, which says which it is, its `fields`, and its `key`, the fields that key a record of an entity. |
| `Input` | An input: its `name`, the `file` and `line` that declare it, `partial`, which says that it is a patch, its `record`, the entity or struct whose fields it takes, and those `fields`, in the input's order. An input whose fields are not all fields of one entity or struct has no record and no fields. |
| `Event` | An event: its `name`, the `file` and `line` that declare it, its `parameters`, the fields of its response in `returns`, and `codes`, each code that it can report, in the order of the codes' names. |
| `Code` | A code: its `name`, the `file` and `line` that declare it, the text of its `label`, if it has one, and its `parameters`. |
| `Action` | An action of a description: its `name`, the `description` and `line` that declare it, and its `parameters`. |
| `Parameter` | A parameter of an event, an action, a code, or a declared element, or a field of an event's response: its `name` and its `type`, a `Type`. |
| `Host` | A value of the host: a `host` entry of a description that takes no parameters. Its `name`, the `description` and `line` that declare it, and its `type`, a `Type`. |

A value of a slot is one of these:

| Name | The value |
|---|---|
| `Text` | A quoted text without an insertion, in `value`. |
| `InsertedText` | A quoted text with insertions: `pieces[i]` precedes `values[i]`, and the last piece follows the last value, so `pieces` holds one text more than `values`. Each value is a value of this table, as a `NameValue` for `{row.id}`. A text with an insertion of a form that Vard does not give a plugin, as a call, is an `Unread`. |
| `Number` | A number, in `value`, as the model writes it. |
| `Flag` | `true` or `false`, in `value`. |
| `Absent` | `absent`. |
| `FieldValue` | A field of the element's subject: the `field`, and the `record` that declares it. |
| `StateValue` | A state: the `state`, and the `record` whose records it holds, when it is a set or a list of an entity's or a struct's records. |
| `HostValue` | A value of the host, in `host`, a `Host`. An interface reads it as it reads a state. |
| `NameValue` | A name in scope inside the element, or a field of its value, as `row.id`, in `names`: a parameter, a `let`, a name that the element or one around it exposes, or a name of a reaction, as `refusal.message`. |
| `LabelValue` | A display label: its `id`, if it has one, and its `text`, if the model gives the id a text, on this line or elsewhere. A text alone has the id that its line keeps for it ([language reference, section 8.4](language-reference.md#84-labels)): the line's own id where the text is the whole value of the element's `label` slot, and no id elsewhere. A text with insertions is a label without an id, and it is an `InsertedText`, also in a slot or a parameter of type `label`. |
| `SortKey` | One sort key: the `field`, a `FieldValue`, and `descending`. |
| `Sent` | An event that a slot of type `event` sends: the `event`, and its `arguments`, each under its parameter's name, in the order written. |
| `Ran` | An action: the `action`, and the `value` after its name, if it has one. When the value names a declared element, `target` is that element, `value` is `None`, and `arguments` holds the element's arguments, each under its parameter's name. |
| `InputValue` | An input, in `input`. |
| `Child` | An element that the lines of the slot write, in `element`. |
| `Placed` | A declared element that a line names, in `element`, with its `arguments`. `inside` is false in a slot marked `reference`, whose element is shown elsewhere. `when` says that the line stands under `when`. |
| `Unread` | A value of a form that Vard does not give a plugin, as a condition, an `if`, or a call: the `line` that writes it, and `text`, the text of that line without the space around it. |

A generator reports an `Unread` that it meets as a place that it cannot map. The line is in the element's file, or, for an action of a reaction, in the reaction's file.

An element's `through` is the description through which its file reads its kind: the one that gives the file the kind's name, or, for a kind that the file does not name, the one that declares the kind. Its `reactions` holds the element's own clauses, and after them each default reaction of that description that the element takes ([language reference, section 8.5](language-reference.md#85-sending-events)): one for an outcome, and for a refusal a code, that no clause of the element handles. A reaction follows the outcome of the element's event, so an element that sends no event takes none. An action of a reaction is a `Ran`, or an `Unread` for an action of another form, as one under `when` or one that takes a block.

## What a generator reports

A generator maps a part of the project to its files, or it reports the part. It never leaves a part out in silence: a file that lacks a part of the specification, without a word, would pass as the whole.

- **`Problem(FILE, LINE, MESSAGE)`** is one place that the generator cannot read or map. A generator raises it for a single place, such as a setting that is missing.
- **`Unmapped(PROBLEMS)`** holds each place that the generator cannot map. A generator that collects the problems of a whole project raises it once, so that one run shows every place.

`vard generate` prints each place as `vard: FILE:LINE: MESSAGE` on stderr, writes no file, and exits 2. Any other exception of a plugin is a defect of the plugin, and Python prints it with its traceback.

## What Vard promises

- **Only a named plugin runs.** Vard loads the plugin that `vard generate` names, and only when `[plugins]` of the project's `vard.toml` names it.
- **A checked model.** `Project.model` gives a model whose files parse and whose static checks find no problem, or it raises a `Problem`. It does not run the rules of descriptions, which `vard check` runs.
- **A checked interface.** `Project.interface` gives the elements of files that parse and that each check with no problem on their own, as `vard check FILE` checks one file, or it raises `Problem` or `Unmapped`. It does not run what `vard check` runs for a project as a whole: the checks of the project's roots, as the one that each file reaches one of them, and the rules of descriptions.
- **A problem for a read that passes Python's limit.** `Interface` reads the kind of an element through the kinds that it specializes, and `Interface.type` and `Model.type` read a type through its aliases, by calls inside one another. An element whose kind specializes others through more kinds than Python's limit of nested calls allows, or whose slot reads a host or the response of an event whose set nests too deep through its aliases, is a `Problem` at the element's line, which `Project.interface` raises: `reading this element passes Python's limit of 1000 nested calls`. A type whose reading passes the limit is a `Problem` at the field's line: `reading the type of this field passes Python's limit of 1000 nested calls`. The check of a model reads the type of a field first, so such a type passes the limit only where a generator reads it from inside many calls of its own.
- **All the files or none, for a reported problem.** When the generator raises `Problem` or `Unmapped`, Vard writes no file, and the files of an earlier run stay as they were.
- **The same bytes.** Vard writes a file's text as UTF-8, with the line ends that the text holds, on every machine. It makes the folders that a file's path needs.
- **A message for a plugin that cannot run.** Vard reports, at `vard.toml`, a plugin that `[plugins]` does not name, a plugin that no installed package provides or that two provide, a plugin of another interface number, an entry point that is no `Plugin`, and a plugin without a generator.
- **No file is removed.** Vard keeps the list of the files that the generator wrote last, in `vard.generated.json` beside `vard.toml`. A file of that list that the generator no longer gives is moved to `.vard/backup`, and Vard moves no other file. A generator that renames a file therefore leaves no file of the old name among the generated files, unless the list of another plugin names that file, or a person put a link or a folder in its place ([cli.md](cli.md#vard-generate)). Vard refuses a generator that gives the path of the list as one of its files, under any spelling that the file system takes for the list's file, and then writes nothing.

Vard does not undo a write: when a file cannot be written or moved, the files that Vard wrote or moved before it stay so.

A generator makes its own promise: the same project gives the same files. A generator therefore takes no time, no random value, and no fact of the machine into its files.

## The interface number

A generator's interface has a number, `vard.plugin.INTERFACE`, now 2. It covers the module `vard.plugin` and what this document promises a generator. A change that breaks a generator raises it, and this document then says what changed and how to rewrite a plugin. A source has [a number of its own](plugins.md#the-interface-number), and neither number raises the other. A change of the notation is no change of an interface: the [notation number](language-reference.md#104-vardtoml) counts it.

An addition does not raise the number: a new name of `vard.plugin`, and a new attribute of a value that `vard.plugin` gives. A plugin reads an attribute by its name. The number and the order of a value's attributes are no promise, so a plugin does not unpack a value as a tuple.

A plugin states the number that it was written for in the name of its entry point's group. Vard reads the group from the package's metadata, so it knows a plugin's number before it loads any of the plugin's code. `vard generate` refuses a generator whose number is not that of the installed Vard, with a message that names both numbers, and it does not load that plugin. A source of another number in the same package does not stop the generator. A package that supports two interfaces registers the plugin in the group of each.

### Interface 2

The module that a generator imports is `vard.plugin`, and the package that a plugin with a generator depends on is `vard`. Under interface 1, another package held the module. No value that the module gives changed.

To rewrite a plugin of interface 1, import `vard.plugin`, name `vard` as the package that the plugin depends on, and register the plugin in the group `vard.plugins.2`.

### Interface 1

The first interface.

## The plugins of this repository

Each plugin is a package of its own, in a folder of `plugins/`, and its code reads Vard through `vard.plugin` only, as a plugin of another repository does.

- [tables](../plugins/tables/README.md) writes the PostgreSQL tables of an application model's states.
- [react](../plugins/react/README.md) writes the React code of an interface that is written with `WebUI`, the description that the plugin [webui](../plugins/webui/README.md) gives.
