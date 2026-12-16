// Checks the highlighting of the VS Code extension on editors/test/highlights.vard.
//
// A line `#! WORD CAPTURE` of the sample states the capture of the first WORD of the
// nearest line above it that is no such line, and `#! WORD -` states that it has none;
// editors/test/highlights.py reads the same lines for Zed. This test checks that
// web-tree-sitter gives each word the stated capture, and that the extension gives the
// word the token that CAPTURES names for that capture.
//
// Run `npm run build` first: it writes vard.wasm and queries/highlights.scm.

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const { CAPTURES, createHighlighter } = require("../highlight");

const root = path.join(__dirname, "..");
const sample = path.join(root, "..", "test", "highlights.vard");
const querySource = fs.readFileSync(path.join(root, "queries", "highlights.scm"), "utf8");

/** Each stated word: its line, its offsets in the text, and the stated capture. */
function stated(text) {
  const lines = text.split("\n");
  const offsets = [];
  let offset = 0;
  for (const line of lines) {
    offsets.push(offset);
    offset += line.length + 1;
  }
  const found = [];
  let above = -1;
  lines.forEach((line, row) => {
    if (!line.trimStart().startsWith("#! ")) {
      above = row;
      return;
    }
    const [word, want] = line.split("#! ")[1].trim().split(/\s+/);
    const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const where = new RegExp(`(?<![\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])`, "u").exec(
      lines[above],
    );
    assert.ok(where, `highlights.vard:${row + 1}: the line above holds no ${word}`);
    found.push({
      row: above,
      column: where.index,
      start: offsets[above] + where.index,
      end: offsets[above] + where.index + word.length,
      word,
      want,
    });
  });
  return found;
}

test("highlights.vard", async (t) => {
  const highlighter = await createHighlighter(path.join(root, "vard.wasm"), querySource);
  const text = fs.readFileSync(sample, "utf8");
  const words = stated(text);
  assert.ok(words.length > 0, "highlights.vard states no capture");

  await t.test("web-tree-sitter gives each word its stated capture", () => {
    const winners = new Map(
      highlighter.winners(text).map((w) => [`${w.start}:${w.end}`, w.name]),
    );
    const wrong = words
      .map((w) => ({ ...w, got: winners.get(`${w.start}:${w.end}`) ?? "-" }))
      .filter((w) => w.got !== w.want)
      .map((w) => `highlights.vard:${w.row + 1}: ${w.word} is captured as ${w.got}, not as ${w.want}`);
    assert.deepEqual(wrong, []);
  });

  await t.test("the extension gives each word the token of its capture", () => {
    const tokens = new Map(
      highlighter.tokens(text).map((tok) => [`${tok.line}:${tok.start}:${tok.length}`, tok]),
    );
    const wrong = [];
    for (const w of words) {
      const style = w.want === "-" ? null : CAPTURES[w.want];
      const token = tokens.get(`${w.row}:${w.column}:${w.word.length}`);
      const got = token ? [token.type, ...token.modifiers].join(".") : "none";
      const want = style ? [style.type, ...(style.modifiers ?? [])].join(".") : "none";
      if (got !== want) {
        wrong.push(`highlights.vard:${w.row + 1}: ${w.word} has the token ${got}, not ${want}`);
      }
    }
    assert.deepEqual(wrong, []);
  });
});

test("CAPTURES names every capture of highlights.scm", () => {
  const names = new Set(
    [...querySource.replace(/^\s*;.*$/gm, "").matchAll(/@([\w.]+)/g)]
      .map((m) => m[1])
      .filter((name) => !name.startsWith("_")),
  );
  const missing = [...names].filter((name) => !(name in CAPTURES));
  const unused = Object.keys(CAPTURES).filter((name) => !names.has(name));
  assert.deepEqual({ missing, unused }, { missing: [], unused: [] });
});

test("an inner capture covers its part of an outer capture", async () => {
  const highlighter = await createHighlighter(path.join(root, "vard.wasm"), querySource);
  const text = 'codes:\n    missing  blocked, label "No {x} here\\n"\n';
  const lines = text.split("\n");
  const got = highlighter
    .tokens(text)
    .filter((tok) => tok.line === 1)
    .map((tok) => [lines[1].slice(tok.start, tok.start + tok.length), tok.type]);
  assert.deepEqual(got, [
    ["missing", "enumMember"],
    ["label", "keyword"],
    ['"No ', "string"],
    ["{", "interpolation"],
    ["}", "interpolation"],
    [" here", "string"],
    ["\\n", "escape"],
    ['"', "string"],
  ]);
});

test("tokens neither overlap nor cross a line", async () => {
  const highlighter = await createHighlighter(path.join(root, "vard.wasm"), querySource);
  const text = 'a:\r\n    x: "é😀{y}\\n"  # c\r\n> do it\r\n';
  const lines = text.split("\n");
  let last = { line: -1, end: 0 };
  for (const token of highlighter.tokens(text)) {
    assert.ok(token.length > 0);
    assert.ok(token.start + token.length <= lines[token.line].replace(/\r$/, "").length);
    assert.ok(token.line > last.line || token.start >= last.end, "tokens overlap");
    last = { line: token.line, end: token.start + token.length };
  }
});
