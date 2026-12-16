/**
 * A structural tree-sitter grammar for Vard, for editors.
 *
 * It reads the shape of a Vard file: lines, the indented blocks under them, `> `
 * instructions, comments, quoted text with its `{EXPR}` holes, numbers, names,
 * calls, brackets, and `if … then … else …`. It does not decide which constructs are
 * valid; the Lark grammar in src/vard/vard.lark and `vard check` do. Other keywords are
 * plain names here: Vard's keywords are contextual, so the editor queries pick them out
 * by position.
 */

module.exports = grammar({
  name: 'vard',

  // The scanner emits zero-width tokens at the end of a line: _newline ends a line,
  // and _indent and _dedent open and close the block under it. _continuation joins
  // the next line to an unfinished `if` when that line starts with its `then` or its
  // `else`, and _operand_continuation when it starts with `and` or `or`. The scanner also reads the expression inside a hole of quoted text, whose
  // braces nest.
  externals: $ => [
    $._newline, $._indent, $._dedent, $.interpolation_content, $._continuation,
    $._operand_continuation, $._error_sentinel,
  ],

  // A newline is whitespace wherever the scanner does not end a line with it, such
  // as inside brackets and inside quoted text.
  extras: $ => [/[ \t\f\r\n]/, $.comment],

  word: $ => $.identifier,

  // After `if`, a line may go on as a conditional or as a line whose `if` stands alone,
  // as in `refused CODE if COND`. The parser tries both, and keeps the conditional
  // when both read the line.
  conflicts: $ => [[$.conditional, $.line]],

  rules: {
    source_file: $ => repeat($._statement),

    _statement: $ => choice($.line, $.instruction),

    // A line ends at a newline, or takes the lines indented under it as its block.
    // A continuation line, such as one after a trailing comma, is read as a block; a
    // line that starts with the `then` or the `else` of an unfinished `if` joins the
    // line above, as src/vard/parse.py joins it.
    //
    // `if`, `then`, and `else` stand alone in a line outside a conditional: in a line
    // of a scenario, as `then EXPR` and `refused CODE if COND`, and in a refusal,
    // `COND else CODE`, which may start a line after the block of an `all`.
    //
    // A conditional is not closed by the end of a line, because a newline is whitespace
    // inside brackets. So that one does not take the lines after `refused CODE if COND`,
    // each line weighs 2, and a conditional 1 and 2 more for each line it joins: of two
    // readings, the one with more lines wins, and on the same lines the conditional.
    line: $ => prec.dynamic(2, seq(
      repeat1(choice($._item, 'if', 'then', 'else')),
      choice($._newline, $.block),
    )),

    block: $ => seq($._indent, repeat1($._statement), $._dedent),

    // `>` alone, or followed by a space or tab and text, at the start of a line.
    instruction: $ => seq(token(prec(1, />(?:[ \t][^\n]*)?/)), $._newline),

    _item: $ => choice(
      $.identifier,
      $.conditional,
      $.call,
      $.string,
      $.integer,
      $.decimal,
      $.parenthesized,
      $.list,
      $.braces,
      $._operator,
    ),

    // `if COND then A else B`. B takes every item up to the end of the line or of its
    // brackets, or up to the next `else`, which is a refusal. An `if` in B is itself a
    // conditional, as in `else if`. A conditional weighs 1, and 2 more for each line it
    // joins by its `then` or `else` (see `line`).
    conditional: $ => prec.right(choice(
      prec.dynamic(1, seq('if', $._branch, 'then', $._branch, 'else', $._branch)),
      prec.dynamic(3, seq('if', $._branch, $._continuation, 'then', $._branch, 'else', $._branch)),
      prec.dynamic(3, seq('if', $._branch, 'then', $._branch, $._continuation, 'else', $._branch)),
      prec.dynamic(5, seq('if', $._branch, $._continuation, 'then', $._branch, $._continuation, 'else', $._branch)),
    )),

    _branch: $ => prec.right(repeat1(choice($._item, $._joined_operand))),

    // A line of a condition or a branch that starts with `and` or `or` and joins the
    // line above. It weighs 2, as a line does.
    _joined_operand: $ => prec.dynamic(2, seq($._operand_continuation, $.identifier)),

    // A name directly followed by an opening parenthesis.
    call: $ => seq(
      field('function', $.identifier),
      alias(token.immediate('('), '('),
      repeat($._item),
      ')',
    ),

    parenthesized: $ => seq('(', repeat($._item), ')'),
    list: $ => seq('[', repeat($._item), ']'),
    braces: $ => seq('{', repeat($._item), '}'),

    _operator: $ => choice(
      '==', '!=', '>=', '<=', '>', '<', '=>', '=', '??', '?',
      '+', '-', '*', '/', '|', ',', $.dot, $.colon, $._field_named_keyword,
    ),

    // A field named `if`, `then`, or `else` after a dot, as Vard allows.
    _field_named_keyword: $ => prec(1, seq($.dot, alias(choice('if', 'then', 'else'), $.identifier))),

    // Named, so that editor queries can tell `type Money:` from a field `type: text`,
    // and `Kit.page Home:` from `page Home:`: a query anchor skips anonymous nodes but
    // not named ones.
    colon: _ => ':',
    dot: _ => '.',

    identifier: _ => /[A-Za-z_][A-Za-z0-9_]*/,

    // Digits on both sides of the point.
    decimal: _ => /[0-9]+\.[0-9]+/,
    integer: _ => /[0-9]+/,

    // Quoted text may span lines. `{EXPR}` inserts a value; `{{`, `}}`, and a
    // backslash before any character escape.
    string: $ => seq(
      '"',
      repeat(choice($.string_content, $.escape_sequence, $.interpolation)),
      token.immediate('"'),
    ),
    string_content: _ => token.immediate(prec(1, /[^"\\{}]+/)),
    escape_sequence: _ => token.immediate(prec(2, choice(/\\(.|\n)/, '{{', '}}'))),
    interpolation: $ => seq(
      alias(token.immediate('{'), '{'),
      optional($.interpolation_content),
      alias(token.immediate('}'), '}'),
    ),

    comment: _ => token(seq('#', /[^\n]*/)),
  },
});
