# Plugins

A plugin gives Vard a source, a generator, or both. A source is a folder of `.vard` files that a project's imports reach, such as a description of the terms of an interface. A generator writes files from a project's checked specification, and [generators.md](generators.md) says how a project uses one and how to write one. The description `WebUI` of this repository is a plugin that gives a source, and a plugin of another author works as it does. This document says how a project uses a plugin, and how to write one that gives a source. A package can also add a command of its own to `vard`, which is no plugin ([cli.md](cli.md#commands-of-other-packages)).

## Contents

- [Using a plugin](#using-a-plugin)
- [Giving a source](#giving-a-source)
- [What Vard promises](#what-vard-promises)
- [The interface number](#the-interface-number)

## Using a plugin

A plugin is an installed Python package. A project uses one in three steps:

1. **Install the plugin's package** in the environment that runs `vard`.
2. **Name the plugin** under `[plugins]` of the project's `vard.toml`:

   ```toml
   [plugins.webui]
   ```

3. **Import its files.** Write the plugin's name as the first part of an import's path:

   ```text
   describe AdminUI as WebUI from "webui/web_ui.vard"
   ```

No command runs the code of a plugin but `vard generate`, which runs the generator of the plugin that it names ([cli.md](cli.md#vard-generate)). Vard reads the files of a source as it reads any `.vard` file, and it finds their folder without importing the package. Vard never finds a plugin as a file beside a `.vard` file, so checking a specification never runs code that came with it.

The table of a plugin under `[plugins]` holds the settings of the plugin's generator, if it has one, and the plugin's own document says which settings it takes. A plugin that registers a generator, in a group `vard.plugins.N`, gives no source unless its package registers one.

## Giving a source

A plugin gives a source when its package registers the folder of its `.vard` files as an entry point of the group `vard.sources.1`. The entry point's name is the plugin's name. Its value is the top-level Python package whose folder holds the files. The last part of the group is the [number of a source's interface](#the-interface-number).

```toml
[project]
name = "vard-kit"
version = "0.1.0"
dependencies = ["vard"]

[project.entry-points."vard.sources.1"]
kit = "vard_kit"
```

A project that names the plugin under `[plugins]` has a source of the plugin's name ([language-reference.md §10.2](language-reference.md#102-imports)). `from "kit/terms.vard" import page` then reads `terms.vard` in the folder of the package `vard_kit`, and a longer path reads a file in a folder below it. [The webui plugin](../plugins/webui/README.md) is such a package.

- **Vard does not import the package.** It reads the entry point from the package's metadata, and it looks in each folder of Python's path, `sys.path`, for a folder of the package's name with an `__init__.py`. It takes the first, as an import does. A value that names a module inside a package is a problem, and so is a package without an `__init__.py`.
- **Vard asks nothing of Python's import system for the folder.** Some build tools make an editable install findable through an import hook of their own and not through the path. Vard does not ask such a hook, so it reports that install as a source whose package is in no folder of the path. Install the package in the usual way, or as an editable install that adds its folder to the path, as uv does for a package that hatchling builds.
- **The package's build puts the `.vard` files in the wheel.** A build tool that packs only Python files leaves the source empty.
- **A source's files are written in the notation that Vard reads.** Vard reads them as it reads a project's own files, so a change of the notation that breaks a file of the source needs a new version of the package.
- **One name gives one source.** A plugin's source and a folder under `[sources]` of the same name are a problem at `vard.toml`, whatever a run reads in their place. In a project that names the source once, `--source NAME=PATH` reads the folder at PATH in place of the plugin's, as it replaces a folder of `[sources]`.
- **A plugin's name is a source's name.** It is the first part of an import's path, so it holds no `/` and is neither `.` nor `..`: a path that starts with `.` or `..` stays relative to the importing file. A named plugin of another name that gives a source is a problem at `vard.toml`.

One package provides a plugin that gives a source. When a package registers a source, a second package that registers the same name is a problem at `vard.toml`, whatever the interfaces that the two are written for, and also when the second registers the name for a generator, in a group `vard.plugins.N`. A group of another name, such as `vard.sources.docs.1`, registers no plugin.

## What Vard promises

- **No package is imported for a source.** Vard finds the folder of a plugin's source from the package's metadata and the folders of Python's path, and every command reads the files as it reads any `.vard` file. A project that does not name the plugin has no source of its name. Vard reads the metadata with Python's `importlib.metadata`, as every tool that takes plugins does. What an installed package makes Python itself run, at startup or as a hook of Python's import system or of its metadata, runs in every Python program of the environment and is outside Vard: install only packages that you trust.
- **A message for a source that is not there.** At an import whose file is missing and whose path starts with a plugin's name, Vard says to name the plugin under `[plugins]` when an installed plugin of that name has the file. For a plugin that `[plugins]` names, it says to install the plugin's package when no installed package provides the plugin, it names both interface numbers when the package gives its source for another one, and it says that the path names a file beside the importing file when the plugin gives no source. Vard reports, at `vard.toml`, a plugin with a source that two packages provide, a source that `[sources]` names too, a source of a plugin whose name is no source's name, and a source whose package is in no folder of Python's path.

## The interface number

What Vard promises a plugin in this document has a number, the interface number of a source: `vard.installed.SOURCE_INTERFACE`, now 1. It covers how a plugin registers its folder, and how an import reaches a file there. A change that breaks a plugin raises the number, and this document then says what changed and how to rewrite a plugin. A generator has [a number of its own](generators.md#the-interface-number), and neither number raises the other. A change of the notation is no change of this interface: the [notation number](language-reference.md#104-vardtoml) counts it.

A plugin states the number that it was written for in the name of its entry point's group, `vard.sources.1`. Vard reads the group from the package's metadata, so it knows a plugin's number without loading any of the plugin's code. A source of another number is no source for this Vard: an import that needs it gets a message that names both numbers. A package that supports two interfaces registers the plugin in the group of each.

### Interface 1

The first interface.
