// Packs the package, installs it in an empty project beside web-tree-sitter, and runs the
// example of README.md there, so that the test reads only what npm would publish.

const assert = require("node:assert");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const root = path.join(__dirname, "..");

test("the packed package runs the example of its README", (t) => {
  const project = fs.mkdtempSync(path.join(os.tmpdir(), "tree-sitter-vard-"));
  t.after(() => fs.rmSync(project, { recursive: true }));

  // npm pack runs prepack, which builds the package.
  execFileSync("npm", ["pack", "--silent", "--pack-destination", project], { cwd: root });
  const [archive] = fs.readdirSync(project);
  const modules = path.join(project, "node_modules");
  const installed = path.join(modules, "tree-sitter-vard");
  fs.mkdirSync(installed, { recursive: true });
  execFileSync("tar", ["xzf", path.join(project, archive), "-C", installed, "--strip-components=1"]);
  fs.cpSync(path.join(root, "node_modules", "web-tree-sitter"), path.join(modules, "web-tree-sitter"), {
    recursive: true,
  });

  const manifest = JSON.parse(fs.readFileSync(path.join(installed, "package.json"), "utf8"));
  const config = JSON.parse(fs.readFileSync(path.join(installed, "tree-sitter.json"), "utf8"));
  assert.strictEqual(manifest.version, config.metadata.version);
  assert.ok(fs.existsSync(path.join(installed, config.grammars[0].highlights)));
  assert.ok(fs.existsSync(path.join(installed, "LICENSE")));

  const [, example] = fs.readFileSync(path.join(installed, "README.md"), "utf8").match(/```js\n(.*?)```/s);
  fs.writeFileSync(path.join(project, "example.js"), example);
  const output = execFileSync("node", ["example.js"], { cwd: project, encoding: "utf8" });
  assert.match(output, /^keyword type$/m);
  assert.match(output, /^number 12$/m);
});
