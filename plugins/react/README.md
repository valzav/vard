# The react plugin

The plugin `react` writes the React code of an interface that is written with `WebUI`: a module for each page and for each other declared element, the routes of the pages, and the types that the application's own code is written to. The same project gives the same files, byte for byte. When the interface holds what the plugin does not map, the command writes no file and names each such place.

The plugin is the package `vard-react`, in the folder `plugins/react` of the Vard repository. [docs/generators.md](https://github.com/valzav/vard/blob/main/docs/generators.md) says what a generator is, and [docs/cli.md](https://github.com/valzav/vard/blob/main/docs/cli.md#vard-generate) describes `vard generate`, the command that runs it.

The tests of this folder compile the generated code in TypeScript's strict mode, and no browser runs it there. The test of the npm package [`vard`](https://github.com/valzav/vard/tree/main/packages/vard) runs the code of one example, [tests/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/example), in a browser: it opens the page, submits the form, and reads the table. The code of the other examples was compiled, and never run.

## Contents

- [Use](#use)
- [What the command writes](#what-the-command-writes)
- [What the application writes](#what-the-application-writes)
- [How an element becomes code](#how-an-element-becomes-code)
- [What the plugin maps](#what-the-plugin-maps)
- [What the plugin reports](#what-the-plugin-reports)
- [What the code never holds](#what-the-code-never-holds)
- [The tests](#the-tests)

## Use

Install the package where Vard is installed, with the plugin `webui`, which gives `WebUI`. With uv, in the project that uses them:

```sh
uv add vard vard-react vard-webui
```

Name the plugin in the project's `vard.toml`, beside `[project]`, which lists the files of the interface. The four settings are required, and the table takes no other key:

```toml
[project]
notation = 1
roots = ["installation.vard"]
files = ["installation.vard", "installation_ui.vard"]

[plugins.webui]

[plugins.react]
out = "src/generated"
parts = "@/parts"
actions = "@/actions"
connection = "@/connection"
```

- **`out`** is the folder that takes the generated files. Its path is relative to the folder of `vard.toml`.
- **`parts`**, **`actions`**, and **`connection`** are the paths that the generated imports write for the application's modules. The plugin writes them into the code as they are, so they are what the application's bundler and TypeScript resolve: an alias, as here, or a path relative to `out`.

Then run the generator from the project's folder, or from a folder below it:

```sh
uv run vard generate react
```

The generated code is written for React 19.3 and React Router 8.5 in data mode, in TypeScript. The tests compile it against `@types/react` 19.3.0 and `react-router` 8.5.1.

## What the command writes

The command reads the elements that the files of `[project]` write. For the interface of [tests/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/example), it writes the nine files of [tests/expected](https://github.com/valzav/vard/tree/main/plugins/react/tests/expected). For the interface of [tests/registry/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/registry/example), a page with a parameter, tabs, tables whose rows have buttons, and forms that a row opens, it writes the sixteen files of [tests/registry/expected](https://github.com/valzav/vard/tree/main/plugins/react/tests/registry/expected). For [tests/both/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/both/example), one application from the two files of screens under two roots, whose pages open each other inside the frame of the application, it writes the twenty files of [tests/both/expected](https://github.com/valzav/vard/tree/main/plugins/react/tests/both/expected).

| File | Contents |
|---|---|
| `routes.ts` | `routes`: each page's path, with a function that loads the page's module on demand. Each route sets `caseSensitive`, so React Router tells two paths apart by the case of their letters, as Vard does. The application gives them to React Router's `createBrowserRouter`. `paths`: for each page, a function that gives the page's path from its parameters, as `paths.TenantPage({ tenant })`. The path starts with `/`, however the page writes it, so it leads to the page from any page. It writes a parameter with `encodeURIComponent`. Four values of a parameter have no part of a path that leads to their page, and the function throws an error for them: the empty text, `.`, `..`, and a text that holds `%2F`, which React Router reads as `/`. A model that keeps such values out of what a page's path names never meets the error: `addressable` in the example of two roots keeps out the empty text and a text that starts with `.`. With the frame of the application, `app`, `routes` holds one route without a path, which loads the frame's module, and the pages' routes are its children, so every page stands inside the frame. When no page has the path `/`, the frame's route also has an index route, whose loader redirects `/` to the path of the frame's `home`. |
| `tenants-page.tsx` | The module of a page: its `loader`, which starts every read of the page at once, and its `Component`. A page that reads no state has a loader that loads nothing. The loader of a page with parameters reads them from the route, and stops with an error when the route gives none. |
| `admin-app.tsx` | The module of the frame: its `Component`, which renders the frame's part with React Router's `<Outlet />` inside, where the page that the router shows stands. |
| `tenants-table.tsx`, `add-tenant-form.tsx` | The module of each other declared element: one component, named as the element. |
| `model.ts` | The model that the elements read: the type of each entity or struct and of each input, the descriptor of each field that an element shows, fills, or sorts by, and a function that gives the key of a record. With them, the types of a label, a field, an input, and a sort key. |
| `events.ts` | Each event that an element sends, with the types of its arguments, its response, and its refusals. The codes that those events can report, with their messages. The types of a refusal and of an outcome, and `refusal(code, arguments)`, which makes a refusal with the code's message. The arguments hold a value under the name of each parameter of the code, of the type that `Codes` gives it: a parameter of type `set[Operation]` takes the records, and not their identities alone. |
| `connection.ts` | The types of the application's connection to its server: `Reads`, with a read for each state and each value of the host that a page shows, and `Send`. A read resolves to `Loaded<Value>` and does not reject. `Pages` holds the parameters of each page that takes parameters. `Beside` is what goes beside an event: those parameters, and what the sending part holds for the event. |
| `parts.ts` | The props of each part that the interface uses. |
| `actions.ts` | The type of each action of the application that the interface runs. |

A file's name is the declared element's name in kebab-case. The first line of a declared element's module names the file that declares the element, with its kind and its name. The first line of each other file names the files that write the interface's elements, and the files that declare what the file holds: the records and inputs of `model.ts`, the events and codes of `events.ts`, the states, the values of the host, and the events of `connection.ts`, the kinds of `parts.ts`, and the actions of `actions.ts`. A file that a source gives is not named.

## What the application writes

The generated code imports three things that the application writes. Each is typed by a generated file, so TypeScript reports a part, an action, or a connection that does not fit the interface.

- **A component for each part**, in a file of its own, named as the part in kebab-case below the folder of `parts`: `Button` is `parts/button`. It takes the props that `parts.ts` describes, as `ButtonProps`.
- **A function for each action**, in a file of its own, named as the action below the folder of `actions`: `notify` is `actions/notify`. It has the type that `actions.ts` gives, as `Notify`.
- **The connection**, the module that `connection` names. It exports `reads`, a `Reads`, and `send`, a `Send`.

The parts carry what the generated code does not:

- A part that takes `rows` shows the rows in the order of `order`. The generated code does not sort, because Vard does not say how two texts compare.
- A part whose slot part holds a confirmation, as `Button` with `ButtonConfirm`, provides its action to its children, and the slot part makes accepting the confirmation run it.
- A part that takes `Field` parts as children, as a table does for its columns, renders them for its header and for each record, inside a provider of the record.
- A part that takes `sends` and `input` keeps the draft of its inputs, provides it to the `Field` parts inside it, and calls `sends({ draft }, held)` when the person submits. It calls `onSuccess` or `onRefused` with the outcome. `sends` answers `null` when a required argument is missing, and sends no event then. A part that takes `sends` and no input, as a button, calls `sends(held)`.
- `held` is what a part holds for its event and no argument carries, as the value of a secret's input or a credential that the part made. Its type is `unknown`. The generated function passes it to `send` beside the event and never reads it, and the connection knows what each event's part holds. A part that holds nothing calls `sends` without it.
- A part with `values` fills its inputs from them when it opens, and edits; without them it creates. A part with `skipWhenEmpty` leaves a listed field out of the draft while the field is empty.
- `Tabs` keeps the selected tab in the query of the page's address, under the name that `query` gives, and shows the `Tab` whose `name` it holds, or the one that `default` names.
- A slot part whose `children` is a function, as `TableRowButtons`, calls it for each record.
- A part that takes the path of a page, as `Link` with `to`, renders React Router's link to it.
- A part that takes `onClose` calls it when it closes.
- The part of the frame, `App` of the example, takes the path of its home as `home`, and as its children the part of its menu and the page that the router shows. It lays them out: the generated code says what the frame holds, and not where it stands.

## How an element becomes code

A slot's type in the description decides where the slot goes. The plugin knows nothing of how an element looks or behaves.

- **A slot with a value becomes a prop,** named as the slot in camelCase. A text stands in the markup. A list, a label, and a sort key are constants outside the component. A second constant that would take a name takes it with a number, as `help2`.
- **A text with insertions stands in the markup as a template,** where the names that it reads are in scope: `` title={`Change ${m.person}`} ``. A list that reads a name stands in the markup too. An insertion of a text or of a whole number is the value. An insertion of a record of an entity is the record's identity as a text, `${Member_key(m)}`, and an insertion of a list or a set is its items with a comma and a space between them: `${awaiting.map(Operation_key).join(", ")}`. The items stand in the order in which the connection gives them.
- **A `bool` slot without the mark `variant` becomes a prop:** `fixedOnEdit` for `true`, and `fixedOnEdit={false}` for `false`.
- **The name of an element before its colon becomes the prop `name`:** `tab people "People"` is `<Tab name="people" title="People">`.
- **A slot that holds elements becomes nested parts.** The elements of the main slot are the part's children. The elements of another slot stand in a slot part, named by the kind and the slot, as `TableToolbar`. The children stand in the order of the description's slots. A slot that the element does not set gives no part.
- **A slot part whose lines read the item that the kind exposes takes a function of the item:** `<TableRowButtons>{(row: Member) => ...}</TableRowButtons>`. The item is in scope in the lines of that slot only.
- **A line of the main slot names a field of the item by a path.** No markup binds the item for the elements of the main slot, so a table's column written as `row.contact` is the column of the field `contact`, `<Field of={Member_contact} />`, as the bare name `contact` gives. A model that declares a kind of element with the name of a field needs this form, because a line reads the bare name as the kind. A line of the main slot reads the item in no other way. An item that a kind exposes is the element's own in its lines, so an element that gives no records for it reads no item of an element around it. The slot that gives the item, and a slot marked `subject`, are read before the element has an item: their lines read the names around the element, as `vard check` reads them.
- **A `bool` slot marked `variant` chooses the part.** The part is named by the kind in PascalCase, followed by each marked slot that the element sets to `true`, in the description's order: a `form` with `dialog: true` is `FormDialog`. An element that writes `dialog: false` gets the plain part.
- **A slot of type `event` becomes a function** of the component, named as the slot; a second one in a component is `sends2`. It takes one object with the patch that the kind exposes, as `{ draft }`, where the kind exposes one; then the item that its arguments read, as `row`; and then `held`. It sends the event with what goes beside it, `{ page, held }` or, on a page without parameters, `{ held }`, and reloads the page's data with React Router's `useRevalidator` when the event is admitted. An optional argument that the draft leaves out is sent as `null`.
- **Two events of one name take one entry in `events.ts`,** as one event of each of two roots, where the two have the same parameters, the same response, and the same codes. Each element sends the name, and the generated code does not say which root's event an element sends: the connection tells them apart by what goes beside the event, as the page's parameters. Two events of one name that differ are reported, with what differs and the two places. The same holds for two codes of one name, which take one entry in `Codes` and one message: they have the same parameters and the same label, or they are reported. A record counts by its name there, and two entities or structs of one name from two files are reported as before.
- **A reaction becomes a handler** beside that function: `onSuccess` for `on success`, and `onRefused` for the clauses of a refusal. The handler of a refusal chooses by the code. An element's own `on refused CODE(names):` runs for its code, and its names read the code's arguments, as `refusal.arguments.awaiting`. The default `on refused` of the element's description runs for every other code:

  ```tsx
  onRefused={(refusal) => { if (refusal.code === "token_awaits_outcome") { notify({ id: null, text: `Operations ${refusal.arguments.awaiting.map(Operation_key).join(", ")} await their outcome` }); } else { notify(refusal.message); } }}
  ```

  An element with no clause of its own for a refusal keeps the handler `(refusal) => notify(refusal.message)`. Where the description gives no default reaction, the handler runs for the element's codes and for no other. A second clause of one code on one element is reported: the first one runs. A clause that names an argument `refusal` reads that argument by the name, so `refusal.message` is a field of the argument there. In every other reaction to a refusal, `refusal` is the refusal, also where a name around the element is `refusal`, as an item that a kind exposes.
- **A slot of type `collection` takes a state or a value of the host.** The component of the declared element takes it as a prop, and the page passes it from its loader. When the kind exposes an item of a state's records, as a table exposes `row`, the part also takes a function from a record to its key as a text, as `rowKey`. A value of the host is a list or a set of texts, of whole numbers, or of records. A list of records takes the part's type parameter, as a state does.
- **A page's parameters come from its path.** `/tenants/{tenant}` is the route `/tenants/:tenant`. The loader gives them as `page`, each read of the page takes them, and each declared element below the page takes them as the prop `page`. A page without parameters has none of this.
- **A parameter of another declared element is a prop** of its component, as `m` of `form ChangePersonForm(m: Member)`.
- **The frame of the application stands around every page.** Its module exports `Component`, as a page's does, and renders the frame's part with its slots and `<Outlet />`, where React Router shows the page of the address. The frame reads nothing, so it has no loader.
- **A page opens by its path.** `open` with a page calls React Router's `navigate` with the page's path: `navigate(paths.TenantPage({ tenant: row.tenant }))`. A slot marked `reference` that names a page, as `to` of `link`, gives the part the path as a text: `<Link title="Tenants" to={paths.TenantsPage()} />`.
- **`open` with a declared element** makes the component of the enclosing declared element keep which element is open, with its arguments, in component state, as `{ element: "ChangePersonForm", m: row }`, and write it. The opened element's component takes `onClose`.
- **A part's props are the slots that some element of the interface sets.** A prop is required when its slot's type is not written `T?` and every element of the part sets it.

The plugin knows five words of `WebUI`, the description that the file `webui/web_ui.vard` gives: the kind `page`, its slot `path`, the action `open`, the kind `app`, and its slot `home`. An interface is written with the kinds of `WebUI`, with their specializations, or with the kinds that a description that refines `WebUI` declares for itself, as `secret_field` of the example. The same rules serve them all.

## What the plugin maps

These are the first two layers of the plugin. They map what the two examples use:

- a text, with or without insertions, where each insertion is a name in scope that reads a text, a whole number, a record of an entity that one field keys, or a list or a set of these;
- a name in scope, and a field of its value, as `m.person`: a parameter of the declared element or of its page, and the item that a kind exposes to the lines of a slot;
- a field of the subject or of the draft, and a sort key;
- a state that holds the records of an entity, and a value of the host, as the value of a `collection` slot;
- a label with its id, its text, or both, and a text alone as a label;
- `true` or `false` on a `bool` slot;
- an input that takes fields of one entity or struct;
- a list of fields in a slot of type `list[data_ref]`;
- elements in a slot, a declared element without parameters that a line places, and the name of an element before its colon;
- `open` with a declared element that is no page, with its arguments, each a name in scope;
- `open` with a page, and a page in a slot marked `reference`, with the page's arguments, each a name in scope or a text;
- an action of the application with no value, or with `absent`, a label, a text in scope, a text with insertions, or `refusal.message`;
- an event of an element whose kind exposes the draft of one input, or exposes no draft, whose arguments are fields of the draft, names in scope, and texts;
- `on success`, the default `on refused` of a description, without a code, and an element's own `on refused` with a code;
- one frame of the application, `app`, without parameters, which reads no state and no value of the host, with a home without parameters.

A field of a record, a parameter of an event or of a code, and a field of a response are a `text` without a bound, an `int`, an entity, a struct, or a list or a set of these, each also with `?`. A field of a record is also an enum whose values carry no fields. In the generated types, `text` is `string`, `int` is `number`, `T?` is `T | null`, a list or a set is a `readonly` array, and an enum is one of its values, each a text: `"pending" | "done"`. A record with a field of an enum can so stand in a table, in an event, and in a code. A parameter of an event or of a code, and a field of a response, are no enum yet. A line reads a field of a value that is never missing: a field of a parameter of type `T?` is reported. A field that an element shows or fills is a `text` or an `int`: a column or a field of a form of an enum is reported, and so is an input that takes a field of an enum, or of a list or a set of an enum's values. An enum with a value that carries fields is reported wherever it stands. A parameter of a page is a `text`, and its path gives it as a whole part, between two `/`. A parameter of an action is a `text`, a `text?`, or a `label`.

A declared element stands on one page where that page takes parameters, and one page reads a state or a value of the host that a page with parameters reads.

## What the plugin reports

Everything else is a place that the command reports, as `vard check` reports a problem, and the command then writes no file:

```text
vard: ui.vard:77: slot enabled of form is of type condition?, which the generator does not map yet
```

Among them are a field of another type, an argument of a declared element that a line places, a `let`, a `when`, an insertion of another form, a condition, a number, a slot marked `reference` that holds no page, an element's own `on refused` without a code, an action of a reaction of another form, as `ask` with a block or `resend`, an `if`, an argument of another form, a name that is not in scope where the generator writes its value, as a table's `row` in its `on_row` or in a text of a column, and an element whose kind is not one of `WebUI`, a specialization of one, or a kind of a description that refines `WebUI`. An element of another description is one place, whatever its lines hold.

A `let`, a parameter, and a `when` on an element's own line are reported at the line of the element, and a `when` on a slot's line at the first line that sets the slot under `when`. An action of a reaction is reported at the line of its clause, or at the line of its value where Vard gives that line.

Two names that derive to one name are reported too: two declared elements whose modules take one file, two kinds or slots that take one part, two slots or two reactions that give a part one prop, a slot `children` of a part that also holds elements, and a slot part whose lines read the item in one element and not in another. So is a name that the generated code cannot take: a word of the language, as a parameter `default`; a value of the language that the code reads, as a state `Promise`; for a type, a type of the language, as an input `Partial`; the prop that React keeps for itself, a slot `key`; a name that a generated file keeps for a type of its own, as an entity `Events`; and a name that a generated component keeps for itself, as a page's parameter `params` or a parameter `element` of an element that a line opens. Two pages whose paths React Router reads as one path are reported: paths that differ only by a first or a last `/`, as `/health` and `/health/`, or by the name of a parameter, as `/orders/{id}` and `/orders/{number}`.

A declared element that one line opens and another line places is reported: an opened element takes `onClose`, and a placed one does not.

A frame of another form is reported: a frame that a line writes inside another element, a second frame, a frame with parameters, a frame that reads a state or a value of the host, and a home with parameters.

## What the code never holds

- A page imports each part from that part's own file, and never through an index file. An application replaces a part by replacing its file.
- Each page is a module of its own, which the routes load on demand, and every import path is a literal.
- Each page has one loader, which starts all the page's reads at once. No component requests data.
- No file has `useEffect`.
- Each declared element is a component at the top of a module of its own. No component is defined inside a component.
- A constant value of a slot stands outside the component.
- No condition stands before markup with `&&`.

## The tests

[tests/test_react.py](https://github.com/valzav/vard/blob/main/plugins/react/tests/test_react.py) runs the command on [tests/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/example), on [tests/registry/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/registry/example), and on [tests/both/example](https://github.com/valzav/vard/tree/main/plugins/react/tests/both/example), and compares each file with the expected files beside each. It runs the command twice for the same bytes, and runs it on copies of the [shop](https://github.com/valzav/vard/tree/main/examples/shop) and of the [project of the fixtures](https://github.com/valzav/vard/tree/main/tests/fixtures/crm) of the repository, whose interfaces the plugin does not map, and on changed copies of the three examples.

It compiles the generated files of each example in TypeScript's strict mode against the stand-ins of [tests/app](https://github.com/valzav/vard/tree/main/plugins/react/tests/app), [tests/registry/app](https://github.com/valzav/vard/tree/main/plugins/react/tests/registry/app), and [tests/both/app](https://github.com/valzav/vard/tree/main/plugins/react/tests/both/app), which declare each part, each action, and the connection with the generated types and no code. In copies of the generated files, it checks that the compiler reports each planted error. For the first example: an argument that the event does not take, an event that the model does not have, a required argument that may be missing, and a slot that the part does not have. For the second: a declared element without the page's parameters, a form opened without its argument, a read without the page's parameters, an event without what goes beside it, a number where the event takes a text, a text where the event takes a whole number, an optional argument that may be undefined, values with no field of the input, a field that the row does not have, a tab without its name, options that are no list of texts, and a field to skip that the input does not have. For the third: a page opened without its parameter, a link to a page that the interface does not have, and a link without the page that it opens.

The compiler, React's types, and React Router are the packages that [tests/typescript/package.json](https://github.com/valzav/vard/blob/main/plugins/react/tests/typescript/package.json) pins. Install them before the tests, which needs the network once:

```sh
npm ci --prefix plugins/react/tests/typescript
```

`scripts/check.sh` runs that command, and fails when a test is skipped.
