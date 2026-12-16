; Vard's keywords are contextual, so the grammar reads every word but `if`, `then`, and
; `else` as an identifier, and these patterns pick keywords out by their place. A query anchor `.` skips anonymous
; nodes, such as `,`, but not the named `colon` and `dot`.
;
; Most words get one capture. Where two patterns capture one word, Zed takes the capture
; of the later pattern, and the order of the patterns relies on that in two places:
;
; - A field after a dot, as `by` in `b.by` or `before` in `draft.before.id`, is a field,
;   also when the word is a keyword elsewhere: the pattern of a field stands after the
;   patterns of keywords.
; - A code with arguments is also a call. The patterns of such a code stand after the
;   pattern of a call.
;
; Zed runs the query with a limit of 64 matches in progress; past the limit, tree-sitter
; drops matches, and their words lose their color. Each pattern therefore reads one line,
; or a part of one, and captures as late as it can: editors/README.md gives the rules, and
; editors/test/highlights.py checks that the limit drops no capture. A word that the shape
; of its line does not decide keeps no color, or the color that the line gives most often.

(comment) @comment
; An instruction is prose for the agent, not a comment, so it takes text.literal, which
; Zed's themes color apart from comments.
(instruction) @text.literal

(string) @string
(escape_sequence) @string.escape
(interpolation
  "{" @punctuation.special
  "}" @punctuation.special) @embedded

(integer) @number
(decimal) @number

; Words that are keywords wherever they stand.
["if" "then" "else"] @keyword

((identifier) @keyword
  (#any-of? @keyword
    "and" "or" "not" "in" "is" "when" "with" "where" "for" "by" "as"
    "from" "import" "exists" "missing" "some" "no" "latest" "sum" "nonempty" "refused"
    "after" "may" "admitted" "contributes" "all" "otherwise" "before" "label" "rule"))

((identifier) @boolean
  (#any-of? @boolean "true" "false"))

((identifier) @constant.builtin
  (#eq? @constant.builtin "absent"))

; A type: a capitalized name.
((identifier) @type
  (#match? @type "^[A-Z]"))

; A keyword that starts a line, directly followed by a name, a call, or a text: a
; declaration, a line of a scenario or of a journey, a rule label `rule "TEXT"`, the
; mark `planned "ITEM"`, a section `transition NAME:`, and a line `breaks STATE.NAME`.
; One pattern reads them all, because each pattern that starts at the first word of every
; line counts toward Zed's limit of matches in progress.
(line
  .
  (identifier) @keyword
  .
  [(identifier) (call) (string)]
  (#any-of? @keyword
    "contract" "entity" "struct" "enum" "type" "state" "input" "let" "event" "describe"
    "element" "action" "host" "record" "one" "group" "guard" "evidence"
    "report" "exposes" "rule" "on" "default"
    "scenario" "given" "never" "reports" "effects"
    "journey" "does" "sees" "elsewhere" "at" "story" "milestone"
    "planned" "transition" "breaks"))

; A section: a keyword that starts a line, directly followed by a colon.
(line
  .
  (identifier) @keyword
  .
  (colon)
  (#any-of? @keyword
    "requires" "ensures" "returns" "effects" "invariant" "transition" "evidence" "codes"
    "outcomes" "citations" "checks" "judgments" "events" "actors" "let" "never"))

; Three lines of a scenario. Their words are names elsewhere, so each pattern reads the
; whole line: `then no findings`, `effects none`, and `reports CODE if "OLD" becomes
; "NEW"`. An element of a kind `effects` with the label `none` reads as the line of a
; scenario.
;
; The last word of `then no findings`. `none` of `effects none` stands with the two-word
; keywords below.
(line
  .
  "then"
  .
  (identifier) @_no
  .
  (identifier) @keyword
  (#eq? @_no "no")
  (#eq? @keyword "findings"))

; `reports CODE if "OLD" becomes "NEW"`: `becomes` between its two texts. The pattern
; starts at the `if`: a pattern that captures the first word of a line and then needs many
; more words holds its capture on every shorter line, which counts toward Zed's limit. The
; code after `reports` stands with the code after `refused`.
(line
  "if"
  .
  (string)
  .
  (identifier) @keyword
  .
  (string)
  (#eq? @keyword "becomes"))

; The second word of a two-word keyword, such as `default deny:` or `rule codes:`, and
; `none` in a scenario's `effects none`.
(line
  .
  (identifier) @_first
  .
  (identifier) @keyword
  (#any-of? @_first "default" "rule" "missing" "on" "effects")
  (#any-of? @keyword "deny" "codes" "citation" "success" "none"))

; `label` and `rule` are keywords wherever they stand, as `after` is: a display label
; `, label "TEXT"` follows a code, an enum value, a field's type, a marker, a default, or a
; refinement, and a rule `rule "TEXT"` a code or `import`. The patterns of a field, a
; slot's type, and a field after a dot stand later and give `label` their capture.

; The words below have a color in declarations and are names elsewhere: an element of the
; interface may be of a kind `report` or `record`, take slots named `operation` or
; `about`, or hold a value named `live`. Each pattern reads them by the shape of their
; line.
;
; A marker after the type of a field or a slot: `identity` or `live` in an entity, a
; struct, a singleton, a record, or a group of fields, and `main`, `subject`,
; `reference`, or `variant` in an element. The marker follows the type directly, as in `T`, `T[...]`,
; `A or B`, `item of SLOT`, a call, or a domain `"a" | "b"`, or another marker. A field or
; a slot starts its line, `NAME:`. A type of two words, `partial T`, is not read there:
; its shape is the shape of `true and live` and of `int where live`, whose last word is a
; value. Only the marker is captured: a match that
; captures a word and then needs more words of the line stays in progress, with its
; captures, on each line that ends sooner, and the matches behind it count toward Zed's
; limit.
(line
  .
  (identifier)
  .
  (colon)
  .
  [(identifier)
   ((identifier) . (list))
   ((identifier) . (dot) . (identifier))
   ((identifier) . (identifier) . (list))
   ((identifier) . (identifier) . (identifier))
   (call)
   (string)
   ((string) (string))]
  .
  (identifier) @keyword
  (#any-of? @keyword "identity" "live" "main" "subject" "reference" "variant"))

; A marker in `exposes NAME: TYPE MARKER`, whose type may also be `partial T`.
(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  [(identifier)
   ((identifier) . (list))
   ((identifier) . (dot) . (identifier))
   ((identifier) . (identifier))
   ((identifier) . (identifier) . (list))
   ((identifier) . (identifier) . (identifier))
   (call)
   (string)
   ((string) (string))]
  .
  (identifier) @keyword
  (#any-of? @keyword "identity" "live" "main" "subject" "reference"))

(line
  .
  (identifier)
  .
  (colon)
  .
  [(identifier)
   ((identifier) . (list))
   ((identifier) . (dot) . (identifier))
   ((identifier) . (identifier) . (list))
   ((identifier) . (identifier) . (identifier))
   (call)
   (string)
   ((string) (string))]
  .
  (identifier) @_marker
  .
  (identifier) @keyword
  (#any-of? @_marker "identity" "live" "main" "subject" "reference")
  (#any-of? @keyword "identity" "live" "main" "subject" "reference" "variant"))

; `partial` in front of a type: a slot's `NAME: partial T`, and `input NAME: partial T`
; and `exposes NAME: partial T`. A value named `partial` stands alone after its colon.
(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @keyword
  .
  (identifier) @_type
  (#eq? @keyword "partial")
  (#not-any-of? @_type "where" "and" "or"))

(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @keyword
  .
  (identifier)
  (#eq? @keyword "partial"))

; `about` in `record NAME by ACTOR about KIND`, the fifth word of its line. Only the last
; word is captured, so that the pattern holds no capture on a shorter line. An element of
; a kind `record` writes its slots after commas, as in `record entry, by reviewer, about
; topic`, and its `about` takes the color too: the query does not see the commas.
(line
  .
  (identifier)
  .
  (identifier)
  .
  (identifier)
  .
  (identifier)
  .
  (identifier) @keyword
  (#eq? @keyword "about"))

; An event signature in `events:`, also in a group that `events:` declares in place:
; `operation "NAME"` and `carries` after the event and its subject. An element's slots of
; these names after a call, as in `identity(1), operation "read"`, take the color too: the
; query does not see the comma between them.
(line
  .
  (call)
  .
  (identifier) @keyword
  (#any-of? @keyword "operation" "carries"))

(line
  .
  (call)
  .
  (identifier)
  .
  (string)
  .
  (identifier) @keyword
  (#eq? @keyword "carries"))

; The core type of a slot in an element, such as `condition`, `element`, or `name[T]`,
; where the line shows that it is a type: after `partial`, as the item of `list[T]`, as
; `name` in front of brackets, after `or`, and in front of a marker. After a colon alone
; the word may be a value, as in an element's `label: value`, and keeps no color.
(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @_before
  .
  [(identifier) @type.builtin
   (list
     .
     (identifier) @type.builtin)]
  (#any-of? @_before "partial" "list")
  (#any-of? @type.builtin
    "value" "condition" "data_ref" "collection" "input" "event" "action" "label" "order"
    "element" "name"))

(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @_before
  .
  [(identifier) @type.builtin
   (list
     .
     (identifier) @type.builtin)]
  (#eq? @_before "partial")
  (#any-of? @type.builtin
    "value" "condition" "data_ref" "collection" "input" "event" "action" "label" "order"
    "element" "name"))

(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @type.builtin
  .
  (list)
  (#eq? @type.builtin "name"))

(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier)
  .
  (identifier) @_or
  .
  (identifier) @type.builtin
  (#eq? @_or "or")
  (#any-of? @type.builtin
    "value" "condition" "data_ref" "collection" "input" "event" "action" "label" "order"
    "element" "name"))

(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @type.builtin
  .
  (identifier) @_marker
  (#any-of? @_marker "main" "subject" "reference")
  (#any-of? @type.builtin
    "value" "condition" "data_ref" "collection" "input" "event" "action" "label" "order"
    "element" "name"))

; The core type of the first parameter of an action, as in `action notify(message: label)`
; or `list[T]`. The line `action NAME(...)` shows that the word is a type. Only the first
; parameter is read, with an anchor at each step: a search of the call for each colon would
; hold the capture of `action` across the call.
(line
  .
  (identifier) @_action
  .
  (call
    .
    (identifier)
    .
    (identifier)
    .
    (colon)
    .
    [(identifier) @type.builtin
     ((identifier) . (list . (identifier) @type.builtin))])
  (#eq? @_action "action")
  (#any-of? @type.builtin
    "value" "condition" "data_ref" "collection" "input" "event" "action" "label" "order"
    "element" "name"))

; `item of SLOT` in a slot of an element, `NAME: item of SLOT`, in `exposes NAME: item of
; SLOT`, and in `name[item of SLOT]`.
(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @keyword
  .
  (identifier) @_of
  (#eq? @keyword "item")
  (#eq? @_of "of"))

(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @keyword
  .
  (identifier) @_of
  (#eq? @keyword "item")
  (#eq? @_of "of"))

(line
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @_item
  .
  (identifier) @keyword
  (#eq? @_item "item")
  (#eq? @keyword "of"))

(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @_item
  .
  (identifier) @keyword
  (#eq? @_item "item")
  (#eq? @keyword "of"))

(line
  (list
    .
    (identifier) @keyword
    .
    (identifier) @_of)
  (#eq? @keyword "item")
  (#eq? @_of "of"))

(line
  (list
    .
    (identifier) @_item
    .
    (identifier) @keyword)
  (#eq? @_item "item")
  (#eq? @keyword "of"))

; The name a declaration declares.
(line
  .
  (identifier) @_keyword
  .
  (identifier) @type
  (#any-of? @_keyword "contract" "entity" "struct" "enum" "type" "input" "describe" "element" "record")
  (#not-match? @type "^[A-Z]"))

(line
  .
  (identifier) @_keyword
  .
  [(identifier) @function
   (call function: (identifier) @function)]
  (#any-of? @_keyword "event" "action" "host"))

; Where an element of a kind stands: `describe`, `host`, or `action` after `for`, in the
; declaration `element NAME for PLACE:`.
(line
  .
  (identifier) @_keyword
  .
  (identifier)
  .
  (identifier) @_for
  .
  (identifier) @keyword
  (#eq? @_keyword "element")
  (#eq? @_for "for")
  (#any-of? @keyword "describe" "host" "action"))

; A field, slot, or entry name: a word that starts a line, directly followed by a colon.
(line
  .
  (identifier) @property
  .
  (colon)
  (#not-match? @property "^[A-Z]")
  (#not-any-of? @property
    "requires" "ensures" "returns" "effects" "invariant" "transition" "evidence" "codes"
    "outcomes" "citations" "checks" "judgments" "events" "actors" "let" "never"
    "and" "or" "not" "in" "is" "when" "with" "where" "for" "by" "as"
    "from" "import" "exists" "missing" "some" "no" "latest" "sum" "nonempty" "refused"
    "after" "may" "admitted" "contributes" "all" "otherwise" "true" "false" "absent"))

; A field after a dot.
(_
  (dot)
  .
  (identifier) @property
  (#not-match? @property "^[A-Z]"))

; A refusal code: after `else`, `refused`, `contributes`, or `=>`. An `else` of a refusal
; stands in the line, and the `else` of an `if` inside its conditional.
(line
  "else"
  .
  (identifier) @constant
  (#not-match? @constant "^[A-Z]")
  (#not-any-of? @constant
    "not" "exists" "missing" "some" "no" "all" "true" "false" "absent"))

(line
  .
  (identifier) @_refused
  .
  (identifier) @constant
  (#any-of? @_refused "refused" "reports")
  (#not-match? @constant "^[A-Z]"))

(line
  .
  (identifier)
  .
  (identifier) @_refused
  .
  (identifier) @constant
  (#eq? @_refused "refused")
  (#not-match? @constant "^[A-Z]"))

(line
  .
  (call)
  .
  (identifier) @_contributes
  .
  (identifier) @constant
  (#eq? @_contributes "contributes")
  (#not-match? @constant "^[A-Z]"))

(line
  .
  (identifier)
  .
  (colon)
  .
  (call)
  .
  (identifier) @_contributes
  .
  (identifier) @constant
  (#eq? @_contributes "contributes")
  (#not-match? @constant "^[A-Z]"))

(_
  "=>"
  .
  (identifier) @constant)

; Types: a core type after a colon or as a list's first item.
(_
  (colon)
  .
  (identifier) @type.builtin
  (#any-of? @type.builtin "text" "int" "bool" "sha" "date" "timestamp" "json" "list" "set"))

(list
  .
  (identifier) @type.builtin
  (#any-of? @type.builtin "text" "int" "bool" "sha" "date" "timestamp" "json" "list" "set"))

; `event` in `all e: event`, a rule of a description over the events of a model. Elsewhere
; after a colon, `event` is a value or a name. The pattern reads the line alone, because
; such a rule may stand under `when` lines to any depth, which a query cannot follow. A
; kind that a contract names `event` therefore takes the color in `all e: event` too, and
; so does `event` in `exposes NAME: event`, where it is a type of an element. Only the
; last word is captured, so that the pattern holds no capture on a shorter line.
(line
  .
  (identifier)
  .
  (identifier)
  .
  (colon)
  .
  (identifier) @type.builtin
  (#eq? @type.builtin "event"))

(call
  function: (identifier) @type.builtin
  (#eq? @type.builtin "decimal"))

(call
  function: (identifier) @function
  (#not-any-of? @function "decimal" "some" "no" "latest" "sum")
  (#not-match? @function "^[A-Z]"))

; A code with arguments is also a call, so the patterns below capture a word that the
; pattern above captures too. They stand after it, because Zed takes the capture of the
; later pattern.
;
; A code with its arguments after the `else` of a refusal, in `on refused CODE(NAMES):`,
; and after `=>`. A call after the `else` of an `if` stays a call.
(line
  "else"
  .
  (call
    function: (identifier) @constant)
  (#not-match? @constant "^[A-Z]"))

(line
  .
  (identifier)
  .
  (identifier) @_refused
  .
  (call
    function: (identifier) @constant)
  (#eq? @_refused "refused")
  (#not-match? @constant "^[A-Z]"))

(_
  "=>"
  .
  (call
    function: (identifier) @constant))

; A declared code: a code of `codes:` in front of its form, `blocked`, `question`, or
; `wait`, and a code of `rule codes:` in front of its label. An enum's value with a label
; and an entry of an element with a label, as in `supplier, label "Supplier", options ...`,
; have the shape of a rule code and take the color too. An end anchor could tell the entry
; apart, but tree-sitter versions read an end anchor after a predicate differently. A rule code without a label is a
; name alone on its line, which does not show that it declares a code, and keeps no color.
; A code with parameters, `CODE(PARAMS) FORM`, keeps the color of a call where it is
; declared: its name is the first word of the call, and a pattern that captures it and then
; needs the form holds the capture on each line that is a call alone, which counts toward
; Zed's limit. After `else`, `=>`, and `on refused` it takes the color of a code.
(line
  .
  (identifier) @constant
  .
  (identifier) @_form
  (#any-of? @_form "blocked" "question" "wait")
  (#not-match? @constant "^[A-Z]"))

(line
  .
  (identifier) @constant
  .
  ","
  .
  (identifier) @_label
  .
  (string)
  (#eq? @_label "label")
  (#not-match? @constant "^[A-Z]"))

[
  "==" "!=" ">=" "<=" ">" "<" "=>" "=" "??" "?" "+" "-" "*" "/" "|"
] @operator

["," (dot) (colon)] @punctuation.delimiter

["(" ")" "[" "]"] @punctuation.bracket

(braces ["{" "}"] @punctuation.bracket)
