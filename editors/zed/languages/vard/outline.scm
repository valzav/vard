; A declaration: a keyword that starts a line, followed by the declared name.
(line
  .
  (identifier) @context
  .
  [(identifier) @name
   (call function: (identifier) @name)]
  (#any-of? @context
    "contract" "entity" "struct" "enum" "type" "state" "input" "let" "event" "describe"
    "element" "action" "host" "record" "one" "group" "report")) @item

; An interface element at the top level of a file, such as `page DealsPage:`: an
; element kind, a name, and the element's block.
(source_file
  (line
    .
    (identifier) @context
    .
    [(identifier) @name
     (call function: (identifier) @name)]
    (block)
    (#not-any-of? @context
      "contract" "entity" "struct" "enum" "type" "state" "input" "let" "event" "describe"
      "element" "action" "host" "record" "one" "group" "report"
      "guard" "evidence" "rule" "on" "default" "missing" "from")) @item)

; An interface element whose kind a description qualifies, such as `Kit.page Home:`.
(source_file
  (line
    .
    (identifier) @context
    .
    (dot) @context
    .
    (identifier) @context
    .
    [(identifier) @name
     (call function: (identifier) @name)]
    (block)) @item)
