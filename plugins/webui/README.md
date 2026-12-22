# The webui plugin

The plugin `webui` gives `WebUI`, a description of the terms of an interface in a web browser: its elements, such as a page, a table, a form, and a button, and its actions. An application model writes its screens with these terms, or with a specialization of them for one application. The plugin gives the file `web_ui.vard` and no generator: `vard check` reads the file, and Vard loads no code of the plugin.

The plugin is the package `vard-webui`, in the folder `plugins/webui` of the Vard repository. [docs/plugins.md](https://github.com/valzav/vard/blob/main/docs/plugins.md) says what a plugin is, and [language-reference.md §7](https://github.com/valzav/vard/blob/main/docs/language-reference.md#7-descriptions-and-elements) says what a description is and how an interface is written with its elements.

## Use

Install the package where Vard is installed. With uv, in the project that uses both:

```sh
uv add vard vard-webui
```

Name the plugin in the project's `vard.toml`. The plugin has no setting, so its table is empty:

```toml
[plugins.webui]
```

An import then reaches the file by the plugin's name, as the first part of its path:

```vard
from "webui/web_ui.vard" import page, section

describe Screens
    > The screens of a small application.

page HomePage:
    path: "/"
    title: "Home"
    section "Welcome":
        text: "Nothing is here yet."
        content: []
```

An application that needs more than `WebUI` states specializes it in a file of its own, as [admin_ui.vard](https://github.com/valzav/vard/blob/main/examples/shop/admin_ui.vard) does for the shop example with `describe AdminUI as WebUI from "webui/web_ui.vard"`. Its screens then import the terms from that file ([language-reference.md §7.3](https://github.com/valzav/vard/blob/main/docs/language-reference.md#73-specialization)).

`--source webui=PATH` reads the folder at PATH in place of the plugin's, for a run that tries a changed copy of the file.

## What the file declares

[web_ui.vard](https://github.com/valzav/vard/blob/main/plugins/webui/src/vard_webui/web_ui.vard) is the reference of each term: the `>` lines under a term are the instruction that a coding agent follows to build it, and the slots are what an element of that kind sets.

| Kind of term | Terms |
|---|---|
| The frame of the application | `app` |
| A routed screen and its links | `page`, `link` |
| Grouping | `tabs`, `tab`, `view`, `section` |
| Records in rows | `table`, `search`, `filter` |
| Input | `form`, `field`, `fields`, `picker`, `step` |
| Buttons and confirmations | `button`, `confirm` |
| Actions | `notify`, `open`, `ask` |

The frame, `app`, is the element around every page: its title, its menu of links, and its home, the page where the application opens and where every actor of the interface starts. A model has one frame at most. Nothing places or opens the frame, so a path through the interface starts there.

Six slots are marked `variant` ([language-reference.md §7.2](https://github.com/valzav/vard/blob/main/docs/language-reference.md#72-elements-and-slots)): each chooses a form of its element, and an element states it as `true` or `false`.

| Element | Marked slots |
|---|---|
| `form` | `dialog` |
| `field` | `checkboxes`, `switch`, `select`, `url`, `badge` |

The other `bool` slots hold a value: `collapsed` of `section`, `fixed_on_edit` of `field`, and `start_empty` of `field` and of `fields`.

`WebUI` states three rules, which `vard check` runs on every model that uses its terms ([language-reference.md §9](https://github.com/valzav/vard/blob/main/docs/language-reference.md#9-rules-of-descriptions)):

| Code | A model breaks the rule when |
|---|---|
| `duplicate_path` | two pages have the same path |
| `duplicate_app` | the model has two frames of an application |
| `both_empty_behaviors` | a form names a field in both `clear_when_empty` and `skip_when_empty` |

## License

The plugin is licensed under the [Apache License 2.0](https://github.com/valzav/vard/blob/main/plugins/webui/LICENSE), as Vard is.
