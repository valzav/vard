// Packs the package, installs it beside a running application, and has `vard drive --cases`
// perform the application's cases through it. The application is the React example of
// plugins/react, with the parts, the server, and the scenarios of test/app. Each copy of it
// with one fault must fail, so a pass is not a pass of a package that checks nothing.

import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

const root = join(import.meta.dirname, "..");
const repository = join(root, "..", "..");
let scratch;

before(async () => {
  scratch = await mkdtemp(join(tmpdir(), "vard-package-"));
  const app = join(scratch, "app");
  await cp(join(root, "test", "app"), app, { recursive: true });
  const example = join(repository, "plugins", "react", "tests", "example");
  for (const name of ["gateway_ui.vard", "installation.vard", "installation_ui.vard"]) {
    await cp(join(example, name), join(app, "specs", name));
  }

  const modules = join(scratch, "node_modules");
  await mkdir(join(modules, "vard"), { recursive: true });
  for (const name of await readdir(join(root, "node_modules"))) {
    await symlink(join(root, "node_modules", name), join(modules, name));
  }
  await succeeds("npm", ["pack", "--silent", "--pack-destination", scratch], root);
  const archive = (await readdir(scratch)).find((name) => name.endsWith(".tgz"));
  await succeeds("tar", ["xzf", join(scratch, archive), "-C", join(modules, "vard"), "--strip-components=1"], scratch);

  await succeeds(...vard("generate", "react"), app);
  await succeeds("node", [join(modules, "typescript", "bin", "tsc"), "--project", app], app);
});

after(() => rm(scratch, { recursive: true }));

test("the package holds its license", async () => {
  await readFile(join(scratch, "node_modules", "vard", "LICENSE"));
});

test("the application performs every case", { concurrency: true }, async () => {
  const { code, output } = await drive("app");
  assert.equal(code, 0, output);
  assert.match(output, /^1 of 1 scenarios pass; 5 of 5 cases pass$/m);
});

test("the implementation meets the scenarios without the interface", async () => {
  const { code, output } = await drive("app", []);
  assert.equal(code, 0, output);
});

test("the example of the README is the command that the application uses, and its types hold", async () => {
  const command = await readFile(join(scratch, "app", "perform.mjs"), "utf8");
  const [, example] = (await readFile(join(root, "README.md"), "utf8")).match(/```js\n(.*?)```/s);
  assert.equal(example, command.slice(command.indexOf("import")));
  await succeeds(
    "node",
    [
      join(scratch, "node_modules", "typescript", "bin", "tsc"),
      ...["--ignoreConfig", "--noEmit", "--strict", "--allowJs", "--checkJs", "--target", "es2023"],
      ...["--module", "nodenext", "--types", "node", "perform.mjs"],
    ],
    join(scratch, "app"),
  );
});

test("a case that the package does not support is not performed", { concurrency: true }, async (t) => {
  const app = join(scratch, "app");
  const planned = await run(...vard("cases"), app);
  assert.equal(planned.code, 0, planned.output);
  const plan = JSON.parse(planned.output);
  const element = (elements, kind) => elements.find((each) => each.kind === `WebUI.${kind}`);
  const changes = {
    "a view of another state": ({ given }) => (given.shown = {}),
    "a path that starts at no page": ({ elements }) => (element(elements, "page").kind = "WebUI.view"),
    "the kind `UiKit.table`, only those of WebUI": ({ elements }) => (element(elements, "table").kind = "UiKit.table"),
    "an element or a slot under `when`": ({ elements }) => (element(elements, "form").when = true),
    "a page with parameters": ({ given }) => (given.path[0].parameters = { tenant: { runner: true } }),
    "a page whose `path` is not a plain text": ({ elements }) => (element(elements, "page").slots.path = { written: "" }),
    "a button of a row": ({ elements }) => (elements.find((each) => each.slot === "toolbar").slot = "row_buttons"),
    "a confirmation": ({ elements }) => (elements.find((each) => each.slot === "toolbar").slots.confirm = { element: 4 }),
    "an event that a button sends": ({ given }) => given.path.pop(),
    "a form that is not a dialog": ({ elements }) => delete element(elements, "form").slots.dialog,
    "a form that edits a record": ({ elements }) => (element(elements, "form").slots.values = { name: "c" }),
    "the slot `switch` of a field in a form": ({ elements }) => (elements.at(-1).slots.switch = true),
    "of type date": ({ elements }) => (element(elements, "form").slots.input[0].fields[0].type = "date"),
    "a collapsed section": ({ elements }) => (element(elements, "section").slots.collapsed = true),
    "a tabs on the page of a case": ({ elements }) => (element(elements, "section").kind = "WebUI.tabs"),
    "a table with pages": ({ elements }) => (element(elements, "table").slots.page_size = 20),
    "a table after a case that states no state after": ({ given }) => delete given.after,
    "a table after an event with a response": ({ given }) => (given.response = { id: "1" }),
    "a table whose rows are not a state": ({ elements }) => (element(elements, "table").slots.rows = { name: "x" }),
    "a table without records after the event": ({ given }) => (given.after.tenants = {}),
    "the slot `badge` of a column": ({ elements }) => (element(elements, "field").slots.badge = true),
  };
  await Promise.all(
    Object.entries(changes).map(([message, change]) =>
      t.test(message, async () => {
        const changed = structuredClone({ elements: plan.elements, case: plan.cases[0] });
        change({ elements: changed.elements, given: changed.case });
        const { code, output } = await run("node", ["perform.mjs"], app, { APP_URL: "http://localhost" }, JSON.stringify(changed));
        assert.equal(code, 1, output);
        assert.ok(output.includes(message), output);
        assert.equal(output.trim().split("\n").length, 1, output);
      }),
    ),
  );
});

const faults = [
  {
    name: "a button without its title",
    file: "src/parts/button.tsx",
    from: "{title}",
    to: "New",
    problem: 'the page has no button "Add tenant" that can be pressed',
  },
  {
    name: "an input without its label",
    file: "src/parts/field.tsx",
    from: "htmlFor={of.name}",
    to: "",
    problem: 'the form "Add tenant" has no input "Name" that can be filled',
  },
  {
    name: "a submit button that sends nothing",
    file: "src/parts/form-dialog.tsx",
    from: "const outcome = await sends({ draft });",
    to: "const outcome = draft ? null : await sends({ draft });",
    problem: 'pressing "Add" of the form "Add tenant" sends no add_tenant',
  },
  {
    name: "a dialog that stays open",
    file: "src/parts/form-dialog.tsx",
    from: "      onClose();\n",
    to: "",
    problem: 'the form "Add tenant" stays open after its event succeeded',
  },
  {
    name: "a table that does not refresh",
    file: "src/parts/table.tsx",
    from: "export function Table<Row>({ rows, rowKey",
    to: 'import { useState } from "react";\n\nexport function Table<Row>({ rows: current, rowKey',
    then: ["  const parts =", "  const [rows] = useState(current);\n  const parts ="],
    problem: 'the table with the columns "Name" shows ["[\\"alpha\\"]"], and not ["[\\"alpha\\"]","[\\"beta\\"]"]',
  },
  {
    name: "a refusal that the page does not show",
    file: "src/actions/notify.ts",
    from: "textOf(message)",
    to: 'textOf(message) && "Done"',
    problem: 'the page does not show the refusal "The installation already has this tenant"',
  },
  {
    name: "an interface whose text the project does not state",
    file: "perform.mjs",
    from: 'texts: { "Tenant.tenant": "Name" },',
    to: "",
    problem: "the specification gives `Tenant.tenant` no text",
    code: 2,
  },
  {
    name: "a server that adds the tenant for anyone",
    file: "server.js",
    from: 'actor !== "administrator"',
    to: "false",
    problem: "the implementation accepted the attempt",
  },
  {
    name: "a form that sends another name",
    file: "src/connection.ts",
    from: "JSON.stringify(arguments_)",
    to: 'JSON.stringify({ tenant: `${arguments_.tenant}!` })',
    problem: "does not conform",
  },
];

// Each copy builds and runs alone, so they run beside each other.
test("a fault of the application fails its case", { concurrency: true }, async (t) => {
  await Promise.all(
    faults.map((fault, index) =>
      t.test(fault.name, async () => {
        const name = `fault-${index}`;
        const file = join(scratch, name, fault.file);
        await cp(join(scratch, "app"), join(scratch, name), {
          recursive: true,
          filter: (source) => !/[/\\](dist|tenants\.db.*)$/.test(source),
        });
        let text = await readFile(file, "utf8");
        for (const [from, to] of [[fault.from, fault.to], ...(fault.then ? [fault.then] : [])]) {
          assert.ok(text.includes(from), `${fault.file} does not hold ${from}`);
          text = text.replace(from, to);
        }
        await writeFile(file, text);
        const { code, output } = await drive(name);
        assert.equal(code, fault.code ?? 1, output);
        assert.ok(output.includes(fault.problem), output);
      }),
    ),
  );
});

/** Builds and serves the application of a folder, and runs `vard drive` against it. */
async function drive(name, options = ["--cases"]) {
  const app = join(scratch, name);
  await succeeds("node", [join(scratch, "node_modules", "vite", "bin", "vite.js"), "build", "--logLevel", "warn"], app);
  const server = spawn("node", ["server.js"], { cwd: app, stdio: ["ignore", "pipe", "inherit"] });
  try {
    const [url] = await once(server.stdout.setEncoding("utf8"), "data");
    return await run(...vard("drive", ...options), app, { APP_URL: url.trim() });
  } finally {
    server.kill();
  }
}

function vard(...arguments_) {
  return ["uv", ["run", "--quiet", "--project", repository, "vard", ...arguments_]];
}

function run(command, arguments_, cwd, environment = {}, input = "") {
  return new Promise((resolve) => {
    const child = execFile(command, arguments_, { cwd, env: { ...process.env, ...environment } }, (error, stdout, stderr) => {
      resolve({ code: error ? error.code : 0, output: stdout + stderr });
    });
    child.stdin.end(input);
  });
}

async function succeeds(command, arguments_, cwd) {
  const { code, output } = await run(command, arguments_, cwd);
  assert.equal(code, 0, `${command} ${arguments_.join(" ")}\n${output}`);
}
