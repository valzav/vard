# vard for JavaScript

**This package is not published on npm yet.** [Install](#install) says how to use it from a checkout of this repository.

The package performs the interface cases of a [Vard](https://github.com/valzav/vard) specification on a running web application, in a browser. A Vard specification states an application's events and the screens that send them. From it, `vard drive --cases` makes one case for each way in which a scenario goes through the interface: open this page, press this button, fill this form, submit it, and the event is admitted or refused. This package makes the gestures and checks what the page then shows, and Vard checks the state that the application stored.

The package finds buttons, inputs, and tables by the texts that a person reads, so the application needs no test ids.

This first version performs one shape of case: [a form in a dialog](#what-it-performs). It reports every other case as not checked, and never as passed.

## Install

The package runs beside the command `vard`, which is a Python package. It brings no command of its own.

Pack it in a checkout of this repository. The command writes the file `vard-0.1.0.tgz` into `packages/vard`:

```sh
cd packages/vard
npm pack
```

Then install that file in your project:

```sh
npm install --save-dev PATH/TO/vard-0.1.0.tgz playwright
npx playwright install chromium
uv add --dev vard vard-webui
```

The tests run the package on Node 24 with Playwright 1.65.2 and Chromium, against the `vard` command of the same commit of this repository. The commands of `vard` whose output it reads may still change.

## Use

Write the project's perform command. This one is for an application that signs a person in with a cookie and takes each event at `/api/EVENT`:

```js
import { perform } from "vard";

const url = process.env.APP_URL ?? "http://localhost:3000";

await perform({
  url,
  async signIn(page, actor) {
    await page.context().addCookies([{ name: "actor", value: actor, url }]);
  },
  async answer(response, event) {
    if (new URL(response.url()).pathname !== `/api/${event}`) return null;
    const body = await response.json();
    return response.ok() ? { response: body } : { refused: body.code };
  },
  texts: { "Tenant.tenant": "Name" },
  timeout: 5000,
});
```

- **`url`** is the address of the running application. The package does not start the application.
- **`signIn(page, actor)`** makes the browser act as the actor. The package does not call it for a case without an actor.
- **`answer(response, event)`** reads a response that the page got after the form was submitted. It returns `null` for a response to another request. For the event, it returns the implementation's answer, in the form that the [send command of `vard drive`](https://github.com/valzav/vard/blob/main/docs/cli.md#one-attempt) prints.
- **`texts`**, optional, gives the texts that the interface shows where the specification gives none, or where the interface shows another: the label of a field under `Entity.field`, and the text of a refusal under its code.
- **`timeout`**, optional, is how long the package waits for each thing that the page must show, in milliseconds. Without it, Playwright's default holds.

Name the command in `vard.toml`, beside the other settings of [`[drive]`](https://github.com/valzav/vard/blob/main/docs/cli.md#vard-drive):

```toml
[drive]
perform = ["node", "scripts/perform.mjs"]
```

Start the application, and run the cases:

```sh
uv run vard drive --cases
```

[test/app](https://github.com/valzav/vard/tree/main/packages/vard/test/app) is a whole application with its settings, whose interface `vard-react` generates.

## What it performs

The interface is described with `WebUI`, of the plugin `vard-webui`. A case opens a page by its path, presses the buttons that lead to a form, fills the form, and submits it.

| Element | What the page must hold |
|---|---|
| `button` | A button whose accessible name is the title. |
| `form` with `dialog: true` | A dialog whose accessible name is the form's title, with a button named as `submit`. |
| A field of type `text` or `int` in the form | An input whose label is the field's label. |
| `table` | An HTML `<table>` whose first row holds the labels of the columns. |

Then it checks the page:

- **After an admitted case**, the dialog closes, and each table of the page shows exactly the records of the state after the event. The order of the rows is not checked.
- **After a refused case**, the page shows the text of the refusal. When an element reacts to the code in another way, give the text that it shows in `texts`.
- **A form that stops the attempt**, because the browser finds an input invalid or the form marks one with `aria-invalid="true"`, gives the answer `"stopped": true`. Vard then checks that the model refuses the attempt and that the state did not change.

What the page does not show as the case states is a problem, and the case fails with it:

```text
failed: the page does not show the refusal "The installation already has this tenant"
```

## What it does not support yet

`vard drive` reports such a case as `not checked`, with the line of the specification and the reason, and exits with 2:

- a button in a row, a button that sends an event, and a confirmation
- a form that is not a dialog, and a form that edits a record
- a field with a value of another type, such as an enum, a decimal, or a date, or shown as a switch, a select, or checkboxes
- tabs, a collapsed section, and a page or another element with parameters
- an element under `when`
- a table with pages, a table without records after the event, and a table after an event with a response
- a step of a journey on a page with a table, and a view of another state
- a description of an interface other than `WebUI`
