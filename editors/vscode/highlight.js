// The highlighting of a Vard text, without VS Code: the extension and the test both use it.
//
// It runs the highlight query of the Zed extension, which the build copies here, so that
// both editors color a word alike. VS Code takes semantic tokens, which cannot overlap or
// span lines, so the captures are flattened: an inner node's capture covers the part of
// an outer node's capture that it holds, as in Zed.

const path = require("node:path");
const { Parser, Language, Query } = require("web-tree-sitter");

// The VS Code token type of each capture of highlights.scm. null means no token: the
// text takes the editor's default color, also inside an outer capture, as the
// expression of an interpolation inside quoted text does. The test fails for a capture
// of the query that this table lacks.
const CAPTURES = {
  boolean: { type: "boolean" },
  comment: { type: "comment" },
  constant: { type: "enumMember" },
  "constant.builtin": { type: "builtinConstant" },
  embedded: null,
  function: { type: "function" },
  keyword: { type: "keyword" },
  number: { type: "number" },
  operator: { type: "operator" },
  property: { type: "property" },
  "punctuation.bracket": null,
  "punctuation.delimiter": null,
  "punctuation.special": { type: "interpolation" },
  string: { type: "string" },
  "string.escape": { type: "escape" },
  "text.literal": { type: "instruction" },
  type: { type: "type" },
  "type.builtin": { type: "type", modifiers: ["defaultLibrary"] },
};

// The legend that the extension gives VS Code: the token types and modifiers that
// CAPTURES uses, in a fixed order.
const TOKEN_TYPES = [
  ...new Set(
    Object.values(CAPTURES)
      .filter(Boolean)
      .map((style) => style.type),
  ),
];
const TOKEN_MODIFIERS = [
  ...new Set(
    Object.values(CAPTURES)
      .filter(Boolean)
      .flatMap((style) => style.modifiers ?? []),
  ),
];

/**
 * Load the grammar and the query.
 * @param {string} wasm The grammar that `tree-sitter build --wasm` built.
 * @param {string} querySource The text of highlights.scm.
 */
async function createHighlighter(wasm, querySource) {
  await Parser.init({
    locateFile: (name) => path.join(path.dirname(require.resolve("web-tree-sitter")), name),
  });
  const language = await Language.load(wasm);
  const parser = new Parser();
  parser.setLanguage(language);
  const query = new Query(language, querySource);

  /**
   * The capture of each node that the query captures. Where several patterns capture
   * one node, the later pattern wins, as in Zed. A capture whose name starts with `_`
   * is a name inside the query, and no capture.
   * @param {string} text
   * @returns {{start: number, end: number, name: string}[]} Offsets in UTF-16 units.
   */
  function winners(text) {
    const tree = parser.parse(text);
    if (tree === null) {
      return [];
    }
    try {
      /** @type {Map<string, {start: number, end: number, name: string, pattern: number}>} */
      const found = new Map();
      for (const capture of query.captures(tree.rootNode)) {
        if (capture.name.startsWith("_")) {
          continue;
        }
        const { startIndex: start, endIndex: end } = capture.node;
        const place = `${start}:${end}`;
        const known = found.get(place);
        if (known === undefined || known.pattern <= capture.patternIndex) {
          found.set(place, { start, end, name: capture.name, pattern: capture.patternIndex });
        }
      }
      return [...found.values()].map(({ start, end, name }) => ({ start, end, name }));
    } finally {
      tree.delete();
    }
  }

  /**
   * The semantic tokens of a text, in order, none overlapping and none across a line.
   * @param {string} text
   * @returns {{line: number, start: number, length: number, type: string, modifiers: string[]}[]}
   */
  function tokens(text) {
    // Paint each UTF-16 unit with the style of the innermost capture that holds it.
    // Outer nodes are longer, so painting the longest first leaves the inner on top.
    const paint = new Array(text.length).fill(null);
    const spans = winners(text).sort((a, b) => b.end - b.start - (a.end - a.start));
    for (const { start, end, name } of spans) {
      const style = CAPTURES[name];
      if (style === undefined) {
        throw new Error(`highlights.scm captures @${name}, which CAPTURES lacks`);
      }
      paint.fill(style, start, end);
    }
    const result = [];
    let line = 0;
    let lineStart = 0;
    let at = 0;
    while (at < text.length) {
      if (text[at] === "\n") {
        line += 1;
        lineStart = at + 1;
        at += 1;
        continue;
      }
      const style = paint[at];
      let end = at + 1;
      while (end < text.length && text[end] !== "\n" && paint[end] === style) {
        end += 1;
      }
      // A carriage return ends a line too; leave it out of a token.
      const length = (text[end - 1] === "\r" ? end - 1 : end) - at;
      if (style !== null && length > 0) {
        result.push({
          line,
          start: at - lineStart,
          length,
          type: style.type,
          modifiers: style.modifiers ?? [],
        });
      }
      at = end;
    }
    return result;
  }

  return { winners, tokens };
}

module.exports = { CAPTURES, TOKEN_TYPES, TOKEN_MODIFIERS, createHighlighter };
