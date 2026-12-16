// The external scanner of the Vard grammar: line ends, indentation, the lines that
// continue an unfinished `if`, and the expressions inside the holes of quoted text.
//
// Every token it emits is zero-width at the end of a line, so the scanner runs again
// at the same place after each one: a line inside a block first gets _newline, and
// then one _dedent for each block it closes. The newline, the indentation, and any
// comment lines are left to the lexer, which reads them as extras.

#include "tree_sitter/array.h"
#include "tree_sitter/parser.h"

#include <stdint.h>
#include <string.h>

enum TokenType {
  NEWLINE,
  INDENT,
  DEDENT,
  INTERPOLATION_CONTENT,
  CONTINUATION,
  OPERAND_CONTINUATION,
  ERROR_SENTINEL,
};

// A tab counts as 4 columns, as in the Lark parser (src/vard/parse.py, _Indenter).
#define TAB_WIDTH 4

typedef struct {
  Array(uint16_t) indents;
} Scanner;

static void skip(TSLexer *lexer) { lexer->advance(lexer, true); }

static void advance(TSLexer *lexer) { lexer->advance(lexer, false); }

// The expression of a hole, after its `{` and up to its closing `}`, read as
// _split_text in src/vard/parse.py reads it: a backslash escapes the next character,
// an escaped quote opens or closes quoted text, and outside quoted text braces nest.
// An unescaped quote ends the quoted text the hole stands in, which leaves the hole
// unclosed.
static bool scan_interpolation_content(TSLexer *lexer) {
  bool quoted = false;
  bool consumed = false;
  uint32_t depth = 0;
  while (!lexer->eof(lexer)) {
    int32_t c = lexer->lookahead;
    if (c == '\\') {
      advance(lexer);
      if (lexer->eof(lexer)) break;
      if (lexer->lookahead == '"') quoted = !quoted;
    } else if (c == '"') {
      break;
    } else if (!quoted && c == '{') {
      depth++;
    } else if (!quoted && c == '}') {
      if (depth == 0) break;
      depth--;
    }
    advance(lexer);
    consumed = true;
  }
  if (!consumed) return false;
  lexer->mark_end(lexer);
  lexer->result_symbol = INTERPOLATION_CONTENT;
  return true;
}

// Whether the lexer stands at `word` followed by a space or a tab. It advances the
// lexer, so the caller marks the end of its token first.
static bool at_word(TSLexer *lexer, const char *word) {
  for (const char *c = word; *c; c++) {
    if (lexer->lookahead != *c) return false;
    advance(lexer);
  }
  return lexer->lookahead == ' ' || lexer->lookahead == '\t';
}

void *tree_sitter_vard_external_scanner_create(void) {
  Scanner *scanner = ts_calloc(1, sizeof(Scanner));
  array_init(&scanner->indents);
  array_push(&scanner->indents, 0);
  return scanner;
}

void tree_sitter_vard_external_scanner_destroy(void *payload) {
  Scanner *scanner = (Scanner *)payload;
  array_delete(&scanner->indents);
  ts_free(scanner);
}

unsigned tree_sitter_vard_external_scanner_serialize(void *payload, char *buffer) {
  Scanner *scanner = (Scanner *)payload;
  // The first level is always 0 and is not stored.
  unsigned size = 0;
  for (uint32_t i = 1; i < scanner->indents.size; i++) {
    if (size + sizeof(uint16_t) > TREE_SITTER_SERIALIZATION_BUFFER_SIZE) break;
    memcpy(buffer + size, &scanner->indents.contents[i], sizeof(uint16_t));
    size += sizeof(uint16_t);
  }
  return size;
}

void tree_sitter_vard_external_scanner_deserialize(void *payload, const char *buffer, unsigned length) {
  Scanner *scanner = (Scanner *)payload;
  array_clear(&scanner->indents);
  array_push(&scanner->indents, 0);
  for (unsigned i = 0; i + sizeof(uint16_t) <= length; i += sizeof(uint16_t)) {
    uint16_t indent;
    memcpy(&indent, buffer + i, sizeof(uint16_t));
    array_push(&scanner->indents, indent);
  }
}

bool tree_sitter_vard_external_scanner_scan(void *payload, TSLexer *lexer, const bool *valid_symbols) {
  Scanner *scanner = (Scanner *)payload;
  // During error recovery every symbol is valid, including the sentinel that the
  // grammar never uses.
  bool error_recovery = valid_symbols[ERROR_SENTINEL];
  // The parser asks for _continuation and _operand_continuation only inside an
  // unfinished `if`, where a line cannot end.
  bool in_if = (valid_symbols[CONTINUATION] || valid_symbols[OPERAND_CONTINUATION]) &&
               !valid_symbols[NEWLINE] && !valid_symbols[INDENT] && !error_recovery;

  if (valid_symbols[INTERPOLATION_CONTENT] && !error_recovery) {
    return scan_interpolation_content(lexer);
  }

  lexer->mark_end(lexer);

  bool found_end_of_line = false;
  uint32_t indent = 0;
  // The indentation of the first comment line before the next line of code. A
  // comment at a block's indentation keeps the block open until the next code line.
  int32_t first_comment_indent = -1;

  for (;;) {
    if (lexer->lookahead == '\n') {
      found_end_of_line = true;
      indent = 0;
      skip(lexer);
    } else if (lexer->lookahead == ' ') {
      indent++;
      skip(lexer);
    } else if (lexer->lookahead == '\t') {
      indent += TAB_WIDTH;
      skip(lexer);
    } else if (lexer->lookahead == '\r' || lexer->lookahead == '\f') {
      indent = 0;
      skip(lexer);
    } else if (lexer->eof(lexer)) {
      found_end_of_line = true;
      indent = 0;
      break;
    } else if (lexer->lookahead == '#') {
      // A comment after code on the same line: the lexer reads it, and the scanner
      // runs again at the end of the line.
      if (!found_end_of_line) return false;
      // Inside an `if`, the lexer reads a comment line as a comment, and the scanner
      // runs again after it.
      if (in_if) return false;
      if (first_comment_indent == -1) first_comment_indent = (int32_t)indent;
      while (lexer->lookahead != '\n' && !lexer->eof(lexer)) skip(lexer);
    } else {
      break;
    }
  }

  if (!found_end_of_line) return false;

  // Inside an `if`, a line that starts with `then`, `else`, `and`, or `or` continues
  // the line above, whatever its indentation, as join_continuations in
  // src/vard/parse.py joins it.
  if (in_if && !lexer->eof(lexer)) {
    lexer->mark_end(lexer);
    bool keyword = false;
    bool operand = false;
    switch (lexer->lookahead) {
      case 't': keyword = at_word(lexer, "then"); break;
      case 'e': keyword = at_word(lexer, "else"); break;
      case 'a': operand = at_word(lexer, "and"); break;
      case 'o': operand = at_word(lexer, "or"); break;
    }
    if (keyword && valid_symbols[CONTINUATION]) {
      lexer->result_symbol = CONTINUATION;
      return true;
    }
    if (operand && valid_symbols[OPERAND_CONTINUATION]) {
      lexer->result_symbol = OPERAND_CONTINUATION;
      return true;
    }
    return false;
  }

  uint16_t current = *array_back(&scanner->indents);

  if (valid_symbols[INDENT] && indent > current) {
    array_push(&scanner->indents, (uint16_t)indent);
    lexer->result_symbol = INDENT;
    return true;
  }

  if (valid_symbols[DEDENT] && indent < current && scanner->indents.size > 1 &&
      first_comment_indent < (int32_t)current) {
    array_pop(&scanner->indents);
    lexer->result_symbol = DEDENT;
    return true;
  }

  if (valid_symbols[NEWLINE] && !error_recovery) {
    lexer->result_symbol = NEWLINE;
    return true;
  }

  return false;
}
