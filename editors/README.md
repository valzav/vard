# Editor support

| Path | Contents |
|---|---|
| `tree-sitter-vard/` | A structural tree-sitter grammar for Vard: `grammar.js`, the indentation scanner `src/scanner.c`, the generated parser in `src/`, and corpus tests in `test/corpus/` |
| `zed/` | A Zed extension that uses the grammar: highlights, an outline, bracket pairs, and indentation for `.vard` files and for ```` ```vard ```` and ```` ```contract ```` fences in Markdown |
| `vscode/` | A VS Code extension: the `vard` language for `.vard` files with comments, bracket pairs, and indentation, and highlighting that runs the grammar and the highlight query of `zed/` |
| `npm/` | The npm package `tree-sitter-vard`: the grammar, its parser as WebAssembly, and the highlight query of `zed/`, for other tools |
| `test/` | `highlights.vard`, a sample that states the capture of its words, and `highlights.py`, which checks the highlight query against it |
| `check.sh` | The checks of all of them, which `scripts/check.sh` runs |

## What the grammar reads

The grammar reads the shape of a Vard file: lines, the indented blocks under them, `> ` instructions, comments, quoted text with its `{EXPR}` holes and escapes, numbers, names, calls, and brackets. It does not decide which constructs are valid; `src/vard/vard.lark` and `vard check` do, and the grammar accepts some text that `vard check` rejects. A continuation line, such as one after a trailing comma, is read as a block under the line it continues.

Vard's keywords are contextual: `status`, `type`, and `requires` are also field names. The grammar therefore reads every word but `if`, `then`, and `else` as an `identifier`, and `zed/languages/vard/highlights.scm` picks out keywords, declared names, fields, refusal codes, and types by their place in a line. `if COND then A else B` is a `conditional` node, so that a query can tell the `else` of an `if` from the `else` of a refusal, `COND else CODE(ARGS)`, which stands in the line. A line that starts with the `then` or the `else` of an unfinished `if` joins the line above, as the compiler joins it. After a dot, `if`, `then`, and `else` are field names. The colon is a named node, `colon`, so that a query can tell `type Money:` from a field `type: text`.

## Installing the Zed extension

In Zed, run `zed: install dev extension` and choose the `editors/zed` folder. Zed clones the repository that `repository` in `zed/extension.toml` names, checks out the commit that `rev` names, and builds the grammar from `path`. To build from your own clone, set `repository` to its `file://` URL.

## Installing the VS Code extension

In `editors/vscode`, run `npm install` once, and then:

```sh
npm run package
code --install-extension vard-0.1.0.vsix --force
```

`npm run package` runs `npm run build` first, which builds `vard.wasm` from `tree-sitter-vard` with `tree-sitter build --wasm`, copies `zed/languages/vard/highlights.scm` to `queries/`, and copies the repository's `LICENSE`; git ignores all three. The first build with `--wasm` downloads the wasi-sdk and binaryen to tree-sitter's cache. After a change to the grammar or to the highlight query, package and install the extension again, and run `Developer: Reload Window` in VS Code.

VS Code runs no tree-sitter grammar itself, so the extension parses the text with `web-tree-sitter`, runs the highlight query, and gives VS Code the captures as semantic tokens. Where several patterns capture one node, the later pattern wins, as in Zed. A semantic token can neither overlap another nor span lines, so the extension gives each character the token of the innermost capture that holds it. `CAPTURES` in `vscode/highlight.js` names the token type of each capture. Token types that VS Code does not define, such as `instruction` for a `>` line, have TextMate scopes in `package.json` for themes that do not name them. The extension turns semantic highlighting on for Vard files, because a theme that leaves it off would show them without colors. It does not highlight ```` ```vard ```` fences in Markdown.

## Publishing the npm package

`npm/build.sh` fills the package `tree-sitter-vard` from `tree-sitter-vard/`, the highlight query of `zed/`, and the repository's `LICENSE`; git ignores what it writes. npm runs it before it packs or publishes the package.

A release is public, and npm never accepts the same version twice, so publish only on the owner's explicit instruction. The package has a version of its own, apart from the Python packages. For each release after the first, set the version in `npm/package.json` and in `tree-sitter-vard/tree-sitter.json`, run `npm install --package-lock-only` in `npm/`, and follow [Changing the grammar](#changing-the-grammar) from step 3, because `tree-sitter.json` belongs to the grammar. The test of the package fails while the two versions differ.

The owner of the package then publishes it from a clean checkout of `main`, with an npm account that has two-factor authentication:

```sh
cd editors/npm
npm login
nix shell nixpkgs#tree-sitter -c npm publish
```

## Changing the grammar

1. Edit `tree-sitter-vard/grammar.js` or `src/scanner.c`.
2. Run `tree-sitter generate` and `tree-sitter test` in `tree-sitter-vard`. Generate with tree-sitter 0.26.9: 0.26.11 drops `ſ` and the Kelvin sign `K` from negated character classes, so its parser rejects quoted text that holds them, and the corpus case "Quoted text holds any character" fails. When a change to the expected trees is intended, run `tree-sitter test --update` and read the diff of `test/corpus`.
3. Commit the grammar, then set `rev` in `zed/extension.toml` to that commit and commit again. `check.sh` fails while the grammar at `rev` differs from the working tree.
4. Merge the pull request with a merge commit, not a squash or a rebase. Zed fetches the commit that `rev` names, and a squash or a rebase leaves that commit only on the pull request's branch. Do not rebase the branch after the commit that `rev` names.
5. In Zed's extensions page, rebuild the Vard dev extension. Package and install the VS Code extension again.

A change to a query file alone needs no new `rev`, because Zed reads the queries from the extension folder; rebuild the extension to load them.

A new capture name in `zed/languages/vard/highlights.scm` needs a row in `CAPTURES` of `vscode/highlight.js`; the test of the VS Code extension fails until it has one.

## Changing the highlights

`test/highlights.vard` states the capture of a word in a line `#! WORD CAPTURE` under the line that holds the word, and `#! WORD -` for a word without a capture. When a change to `zed/languages/vard/highlights.scm` colors a word another way, add or change such a line. Where two patterns capture one word, Zed takes the capture of the later pattern, and the check does the same.

Zed runs the highlight query with a limit of 64 matches in progress. Past the limit, tree-sitter drops matches, and Zed shows their words without a color; `tree-sitter query` has no limit, so it shows every color. Tree-sitter returns captures in order, so a match in progress holds back each capture after its own. A match that has captured a word and still needs more of the line stays in progress on each line that ends sooner, to the end of the file. A pattern therefore follows these rules:

- It reads one line, or a part of one. A pattern that starts at a section and reads the lines of its block stays in progress across the block.
- It captures as late as it can. A word that a predicate needs stands at the start of the line, followed by an anchor at each step, as in `(line . (identifier) @keyword . (colon))`; a capture that only colors stands last.
- It captures no node of a line in front of a step without an anchor, and has no captured step without an anchor that a frequent node such as `identifier` matches. Inside a short node the match ends with the node, so the pattern of an interpolation captures its `{` in front of its `}`.
- It does not use an end anchor: tree-sitter versions read one after a predicate differently.

A word that the shape of its line does not decide keeps no color, or the color that the line gives most often.

## Checks

```sh
nix shell nixpkgs#tree-sitter -c editors/check.sh
```

The script needs `tree-sitter`, `node`, `npm`, `uv`, and a C compiler on PATH. It checks that the committed `grammar.json` and `node-types.json` are generated from `grammar.js`, runs the corpus tests with the committed parser, parses every tracked `.vard` file and every ```` ```contract ```` and ```` ```vard ```` fence without an error, compiles every Zed query against the grammar, and checks the `rev` of `zed/extension.toml`. `test/highlights.py` builds on the grammar that `tree-sitter build` makes and runs the highlight query with py-tree-sitter: it checks the captures that `test/highlights.vard` states, and runs the query on that file, on every tracked `.vard` file, and on every fence once without a limit and once with Zed's limit, and reports each capture that the limit drops. py-tree-sitter bundles an older tree-sitter than the commit that Zed pins, and the check runs the query over a whole file, while Zed runs it over the rows it shows. It does not check how Zed renders the highlights.

Last, the script installs the dependencies of `vscode/` with `npm ci` and runs `npm test` there. The test builds `vard.wasm`, runs the highlight query with `web-tree-sitter`, and checks that each word of `test/highlights.vard` gets the stated capture, and the token that `CAPTURES` names for that capture. It also checks that `CAPTURES` names every capture of the query and no other, and that an inner capture, such as the braces of an `{EXPR}` hole, splits the token of the quoted text around it. It does not start VS Code, so it does not check how VS Code renders the tokens. The script then runs `npm test` in `npm/`, which packs the package, installs it in an empty project, and runs the example of its README there.
