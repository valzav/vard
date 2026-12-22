# tree-sitter-vard

A [tree-sitter](https://tree-sitter.github.io/tree-sitter/) grammar for [Vard](https://github.com/valzav/vard), a notation for formal rules that sit beside prose. It is for editors and for tools that highlight or navigate `.vard` files.

The grammar reads the shape of a file: lines, the indented blocks under them, instructions, comments, quoted text, numbers, names, calls, and brackets. It does not decide whether a file is valid Vard. The command `vard check` does, from the Python package [`vard`](https://pypi.org/project/vard/).

## Contents

| Path | Contents |
|---|---|
| `tree-sitter-vard.wasm` | The parser for [web-tree-sitter](https://www.npmjs.com/package/web-tree-sitter) |
| `queries/highlights.scm` | The highlight query. Its capture names are those of the Zed editor, such as `text.literal` and `string.escape` |
| `grammar.js`, `src/`, `tree-sitter.json` | The grammar and the generated C parser, from which `tree-sitter build` makes a native library |

The package has no Node.js binding: `require("tree-sitter-vard")` loads nothing.

## Use

```sh
npm install tree-sitter-vard web-tree-sitter
```

```js
const fs = require("node:fs");
const { Language, Parser, Query } = require("web-tree-sitter");

async function main() {
  await Parser.init();
  const vard = await Language.load(require.resolve("tree-sitter-vard/tree-sitter-vard.wasm"));
  const parser = new Parser();
  parser.setLanguage(vard);
  const tree = parser.parse('type Money: decimal(12, 2)\n');

  const highlights = fs.readFileSync(require.resolve("tree-sitter-vard/queries/highlights.scm"), "utf8");
  for (const { name, node } of new Query(vard, highlights).captures(tree.rootNode)) {
    console.log(name, node.text);
  }
}

main();
```

## Source

The repository keeps the grammar in [editors/tree-sitter-vard](https://github.com/valzav/vard/tree/main/editors/tree-sitter-vard) and its documentation in [editors/README.md](https://github.com/valzav/vard/blob/main/editors/README.md).

## License

[Apache License 2.0](https://github.com/valzav/vard/blob/main/LICENSE)
