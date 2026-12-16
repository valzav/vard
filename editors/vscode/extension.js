// The VS Code side of the highlighting: it gives the tokens of highlight.js to the editor.

const fs = require("node:fs");
const path = require("node:path");
const vscode = require("vscode");
const { TOKEN_TYPES, TOKEN_MODIFIERS, createHighlighter } = require("./highlight");

const legend = new vscode.SemanticTokensLegend(TOKEN_TYPES, TOKEN_MODIFIERS);

/** @param {vscode.ExtensionContext} context */
async function activate(context) {
  const highlighter = await createHighlighter(
    context.asAbsolutePath("vard.wasm"),
    fs.readFileSync(context.asAbsolutePath(path.join("queries", "highlights.scm")), "utf8"),
  );
  /** @type {vscode.DocumentSemanticTokensProvider} */
  const provider = {
    provideDocumentSemanticTokens(document) {
      const builder = new vscode.SemanticTokensBuilder(legend);
      for (const token of highlighter.tokens(document.getText())) {
        builder.push(
          new vscode.Range(token.line, token.start, token.line, token.start + token.length),
          token.type,
          token.modifiers,
        );
      }
      return builder.build();
    },
  };
  context.subscriptions.push(
    vscode.languages.registerDocumentSemanticTokensProvider({ language: "vard" }, provider, legend),
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
