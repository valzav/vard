# Vard language reference

Vard is a notation for formal rules that sit beside prose. A Vard source states who may record which event, under which conditions, with which evidence, and with which refusal code, and, for an application, what state exists, what holds on it, and what each event changes. The `vard` compiler checks a source and decides attempts by it, so that a checker can explain why an attempt is admitted or refused. This document describes the language. [cli.md](cli.md) describes the commands.

Vard is a specification language. It states rules for people and coding agents; source code implements them. When a rule needs a computation the notation lacks, state the rule in prose, or declare the computation as a host value that the implementation supplies.

## Contents

1. [Sources and lexical structure](#1-sources-and-lexical-structure)
2. [Contracts](#2-contracts)
3. [Evaluating a contract attempt](#3-evaluating-a-contract-attempt)
4. [Application models](#4-application-models)
5. [Application expressions](#5-application-expressions)
6. [Transitions and the frame rule](#6-transitions-and-the-frame-rule)
7. [Descriptions and elements](#7-descriptions-and-elements)
8. [Interfaces](#8-interfaces)
9. [Rules of descriptions](#9-rules-of-descriptions)
10. [Files, imports, and projects](#10-files-imports-and-projects)
11. [Scenarios](#11-scenarios)
12. [Journeys](#12-journeys)
13. [What Vard cannot run yet](#13-what-vard-cannot-run-yet)

## 1. Sources and lexical structure

### 1.1 Two carriers

Vard has two kinds of source:

- **A contract** governs the events of a workflow, such as an agent skill. It is written in ```` ```contract ```` fences inside a Markdown file, usually the skill's `SKILL.md`, so that the prose and the rules stay together. All `contract` fences of one file, taken in order, form one contract. [release-gate/SKILL.md](../examples/release-gate/SKILL.md) is a complete example.
- **An application model** describes an application's data, rules, events, and interface. It is written in `.vard` files. A check loads the named file and every file it refines or imports. [examples/shop](../examples/shop) is a complete example: [app.vard](../examples/shop/app.vard), [model.vard](../examples/shop/model.vard), [actions.vard](../examples/shop/actions.vard), [admin_ui.vard](../examples/shop/admin_ui.vard), and [ui.vard](../examples/shop/ui.vard), with [web_ui.vard](../plugins/webui/src/vard_webui/web_ui.vard) of the plugin `webui`, which the example's `vard.toml` names.

Both carriers share one expression syntax and one parser. In both, and in the rules of a description, an expression that mixes `and` and `or` needs parentheses around one of them, as in `a or (b and c)`. Definitions are independent of source order: a name may be read before the line that declares it.

### 1.2 Lines and indentation

- Indentation groups declarations and their contents. The examples use four spaces per level.
- `#` outside a quoted text and outside a `>` line starts a comment, which runs to the end of the line. The parser drops comments; `vard requirements` prints them as the source writes them.
- A line continues the previous one when it starts with `and` or `or`, when it starts with the `then` or `else` of an unfinished `if`, when the previous line ends with `,` or the `=` of a definition, or when a quoted text or a bracket is still open. A line that ends with `with` does not continue: a `with` that spans lines opens its parenthesis on its own line, as `x with (`.

```vard
describe Pricing

let sale_price(price: int, discount: int) =
    if discount > 0
    then price - discount
    else price
```

### 1.3 Instructions

In a `.vard` file, a line that starts with `>` is an instruction: prose for the coding agent that implements the declaration it is indented under. Under a description, `>` lines state what the description requires. Consecutive `>` lines form one instruction, which may contain backticks and quotes.

```vard
describe Catalog

entity Product:
    > A product of the catalog.
    id: int identity
        > The database generates it; `create_product` returns it as `new_id`.
```

`>` lines stand first in the indented body of a declaration that has a line of its own, including an element and each line inside it that has a block. In an event they follow its `rule "ID"` line ([§1.6](#16-rule-labels)) and its `breaks` lines ([§4.11](#411-events)). In a journey they follow its `story` line and its `milestone` line ([§12](#12-journeys)). No other line stands before them but the mark `planned "ITEM"` ([§10.6](#106-planned-declarations)). A section such as `requires:` or `ensures:`, an import, a line inside a declaration such as `actors:`, and a parameter in parentheses hold none. An instruction must not restate or contradict a rule: a rule that a checker can verify belongs in Vard. One instruction may state what the notation could: a `rule "ID":` block with the mark `planned` states what a declaration will do once its roadmap item is built ([§10.6](#106-planned-declarations)). `vard check` verifies only where an instruction stands. Contracts do not take `>` lines; a skill's prose stays in the Markdown around the fences.

### 1.4 Names and literals

- A name matches `[A-Za-z_][A-Za-z0-9_]*`.
- An integer is digits, such as `20`. A decimal has digits on both sides of the point, such as `0.95`; `.5` and `1.` are not numbers.
- `true` and `false` are booleans.
- Quoted text is written in double quotes. A backslash escapes the next character.
- `[a, b]` is a list literal. In an application model, `{a, b}` is a set literal and `{}` the empty set.

### 1.5 Templates

Quoted text in an expression is a template: `{EXPR}` inserts the value of EXPR. `{{` and `}}` write a brace. Quoted text inside a hole escapes its quotes, as in `"{if paid then \"yes\" else \"no\"}"`, and is itself a template. The release gate requires a squash merge's subject to be `"{pr.title} (#{pr.number})"`.

A line of an event or of a state, and a refinement, write no insertion: [§8.4](#84-labels) says how an interface shows a value, and no rule says how such a line spells a decimal, a date, a struct, or a set, or what the insertion of a missing value gives. `vard check` refuses a quoted text with an insertion there, and in a top-level `let` that such a line reads; an interface keeps it.

Quoted text outside an expression is constant: a rule label, a code's message, an enum value, the text that a declaration or a line gives a display label's id, an import path, or a report section. A single `{` there is an error.

### 1.6 Rule labels

A rule label is a stable ID for an external requirement. It matches `[A-Z]+(-[A-Z0-9]+)+`, such as `GATE-MERGE-01`. It is written `rule "ID"`:

- on the first line of a contract's `event`, `guard`, `never`, `report`, or `evidence for` block;
- after the code of a contract header's `default deny:` and `missing citation:`;
- on the first line of an application event, or on the line after its mark `planned` ([§10.6](#106-planned-declarations)), where it cites a rule that a description declares ([§10.3](#103-rule-ids-and-citations)).

Several blocks may carry the same label. A refusal reports the labels of the lines that contributed its code.

## 2. Contracts

A contract states which actor may record which event, and what an attempt must satisfy. This section uses the release gate in [release-gate/SKILL.md](../examples/release-gate/SKILL.md), which merges one reviewed pull request.

### 2.1 The header

```contract
contract release_gate
    actors: agent, reviewer, operator, host
    default deny: contract_violation rule "GATE-CARD"
    missing citation: requirement_unmet rule "GATE-CITES"
```

- `actors:` lists the actors that event blocks name in `by`.
- `default deny:` names the code that an attempt contributes when no event block admits its actor, and when a `never` matches.
- `missing citation:` names the code that an attempt contributes when it does not cite a record that it must cite ([§2.7](#27-event-blocks)). A contract in a skill requires it.

Each line appears once, in any order, and each is required. An application model writes its contract with the same header ([§4.3](#43-the-contract-of-a-model)): `actors:` and `default deny:` are common to both. `>` lines, an actor's kind such as `trainee is staff`, and an `events:` line belong to a model's header, and a contract reports them; a contract declares its events in an `events:` block ([§2.4](#24-events-and-the-journal)). An actor is declared once.

### 2.2 Codes and precedence

```contract
codes:
    assignment_invalid                          blocked
    contract_violation                          blocked
    review_required(pr: PullRequest)            blocked
    review_failed(review: ReviewReport)         blocked
    review_stale(covered: sha, head: sha)       blocked
    wait                                        wait
    check_failure                               blocked
    authority_required                          blocked
    grant_head_drift(granted: sha?, head: sha)  blocked
    requirement_unmet                           blocked
```

`codes:` lists every code a contract may report, each with its form:

- `blocked`: the attempt is refused.
- `question`: the attempt needs an answer from someone before it can proceed.
- `wait`: the attempt stays pending and records no success.

A code may declare parameters after its name, as `review_stale(covered: sha, head: sha)` does. A parameter's type is written as a field's type, and `T?` takes a value that may be missing. A reference to the code supplies one argument for each parameter, by position, as `else review_stale(review.covered, pr.head)` does. A code without parameters takes no arguments, so the codes of `default deny:` and `missing citation:` declare none. An argument that is a condition is a truth value, of type `bool`. `vard check` reports a reference with another number of arguments, an argument of another type where the contract states the argument's type, and an argument that may be missing for a parameter without `?`.

A contract's code has no label and no `>` lines. They show a code to people, which a code of an application model does ([§4.2](#42-codes)).

The order of `codes:` is the owner's priority. An attempt collects every contribution; the first code in this list among them is the reported outcome, with every line that contributed it.

### 2.3 Singletons, entities, and records

```contract
one assignment?:
    targets: list[PullRequest]
    grant: Grant?

entity PullRequest:
    number: int
    title: text
    base: text
    head: sha  live
    state: "open" | "merged" | "closed"  live

record ReviewReport by reviewer about PullRequest:
    verdict: "pass" | "findings"
    covered: sha

record CheckResult by agent about PullRequest:
    head: sha
    state: "passing" | "pending" | "failing"

record Grant by host about PullRequest:
    source: text
    head: sha?
    operations: list[text]
```

- `one NAME:` declares a singleton that the snapshot supplies once. `one NAME?:` declares one that may be missing.
- `entity NAME:` declares a kind of value with identity, which the snapshot supplies. An entity reference compares by identity. `entity NAME` without a colon declares one without fields.
- `record NAME by ACTOR about KIND:` declares an evidence record: who produces it and what it is about. A field typed with a record kind holds an exact record reference.
- `type NAME: TYPE` names a type, as in a model ([§4.4](#44-types)): `type Sha: sha`, `type State: "open" | "closed"`, or a union of kinds, `type Target: Change | Ticket`. An alias of a kind is a union of that one kind. `x is Change` tests which kind a value has. An alias takes no `?`; a use adds its own marks, as `Sha?` or `list[Sha]`. `list`, `set`, and `decimal` are words of types, and `Entity` names every entity and record kind, so no kind or type takes any of these names. A type that writes a word of types alone, as `value: set`, is reported.

A type is `text`, `int`, `bool`, `sha`, a declared kind, an alias, a finite domain written `"a" | "b"`, `list[T]`, or any of these followed by `?` for an optional value. A `sha` is an opaque revision identifier, such as a commit: it compares only for equality, with another `sha` or with a text. A list is never missing, only empty. A list holds no list, and no value that may be missing, as `list[T?]` would.

An application model writes types with the same rule ([§4.4](#44-types)): `text`, `int`, `bool`, a declared name, `list[T]`, and `T?` are common to both. `sha` and a finite domain belong to a contract, and a model reports them. `text(N)`, `decimal(p, s)`, `date`, `timestamp`, `json`, `set[T]`, and a qualified name such as `Data.Item` belong to a model, and a contract reports them. In a contract, `date`, `timestamp`, and `json` are names: a kind or a type may take one, and a contract reports a use of one only when it declares none.

`live` marks a value that the host refreshes from its source before evaluation. Evaluation itself never fetches anything.

An application model writes entities and fields with the same lines ([§4.6](#46-entities-and-structs)): `entity NAME:` with fields, a field's `name: type`, and `live` are common to both. A field's `identity`, default, refinement, display label, and `>` lines, and an entity's `>` lines and field groups, belong to a model, and a contract reports them in an entity, a record, and a singleton. A field is declared once.

### 2.4 Events and the journal

```contract
events:
    merged(PullRequest)  operation "merge"  carries strategy: text?, commit_subject: text?
    branch_deleted(PullRequest)  operation "merge"
    revalidated(PullRequest)
    review_report(PullRequest)

group mutation: merged, branch_deleted
```

- An event signature names the event and the kind of its subject.
- `operation "NAME"` names the outward operation at the host boundary that the event performs. Admission is not completion: the host observes an operation's success separately.
- `carries` lists the payload fields that the event records. An event must not carry a field named `subject`.
- `group NAME: a, b` names a set of events declared elsewhere. `group NAME:` inside `events:` declares its events in place. Groups do not nest, and a group takes no name of an event.

A group can be the target of a block, as in `guard for mutation(x)`, and a set of events in an expression, as in `latest(mutation)`.

One journal orders every record and recorded event of a snapshot. `latest`, `recorded`, `after`, and `already_recorded` read that order ([§2.11](#211-contract-expressions)).

### 2.5 Checks and judgments

```contract
checks:
    strategy_available on PullRequest

judgments:
    clear by reviewer
```

`checks:` declares host observations of a kind, which `passes(pr, strategy_available)` reads. `judgments:` declares judgments that an actor records, which `judged(x, clear)` reads. Declaring either executes nothing: the snapshot supplies which checks passed and which judgments exist.

### 2.6 Definitions

```contract
let review_of(pr: PullRequest) = latest(ReviewReport, about: pr)
let check_of(pr: PullRequest) = latest(CheckResult, about: pr)
let trusted(g: Grant) = g.source in ["operator message", "coordinator assignment"]
let fresh = latest(revalidated) after latest(mutation)
```

- `let NAME(params) = expr` names a computed value or condition. A `let` without parameters is read by its bare name, `fresh`, never `fresh()`. A `let:` block holds one `NAME = expr` line per name. A `let` is not evidence.
- A `let` may hold a value that may be missing, as `review_of` holds the result of `latest`, or a path through an optional field. Its readers guard it as they guard `latest` ([§2.12](#212-missing-values-and-the--marker)).
- A parameter is written `NAME: TYPE`, with one rule for a contract and a model ([§4.10](#410-definitions)). In a contract, the type is a name: a kind, a union, a scalar type, or an alias that does not name a list. A contract reports a list, `?`, or a domain in a parameter, and a parameter type that names no declaration. A contract's parameter is always present, so a call guards an argument that may be missing.
- A `let`'s display label and `>` lines belong to a model, and a contract reports them.

Every call supplies every parameter, by position or as `name: value`; positional arguments come first. Leaving a parameter out is an error.

Dependencies between definitions and local names must be acyclic. A top-level `let` must not take the name of another declaration or of a built-in, and a local name must not reuse the name of a top-level `let`. A host value or an action of a description must not take the name of a built-in function either, such as `count` or `contains`, and in an application model neither may an entity, a struct, an input, or an enum, which a call builds: a call names the built-in first. A contract builds no record by a call, so its kinds may take these names. In an application model, `before` and `after` name the states around an event ([§4.8](#48-states-and-invariants)), and `actor` names the actor of an event ([§4.11](#411-events)). Vard reads the three words in the event and in each declaration that the event reads. So no local name takes one of the three in an event, in a state, in a top-level `let`, or in an entity, a struct, an input, or an enum: no parameter, no binding, no response field, and no name that `all`, `some`, a filter, or `sum` binds. An element and a rule of a description read no state around an event, so a local name of one may take these names.

### 2.7 Event blocks

An event block admits an actor to record an event, under constraints:

```contract
event merged(pr) by agent:
    rule "GATE-MERGE-01"
    evidence:
        review = review_of(pr)  else review_required(pr)
        check = check_of(pr)  else requirement_unmet
    requires:
        pr.state == "open"  else requirement_unmet
        review.verdict == "pass"  else review_failed(review)
        review.covered == pr.head  else review_stale(review.covered, pr.head)
        check.head == pr.head  else requirement_unmet
    outcomes:
        check.state == "pending"  => wait
        check.state == "failing"  => check_failure
    when exists grant.head:
        requires:
            grant.head == pr.head  else grant_head_drift(grant.head, pr.head)
```

A block applies only to attempts by its actor. Several blocks may admit different actors to one event, each under its own constraints, and the constraints of several blocks for one actor add up. A constraint on every actor belongs in a guard ([§2.9](#29-guards-and-prohibitions)).

A block holds these sections, each at most once and in this order:

| Section | Meaning |
|---|---|
| `evidence:` | Required record bindings, `name = expr else CODE`. A missing record contributes the code; a present record must be cited. |
| `let` | Local names for values: several `let NAME = expr` lines, or one `let:` block. They carry no existence or citation obligation. |
| `requires:` | Preconditions, `condition else CODE`. A false condition contributes its code. |
| `outcomes:` | Direct contributions, `condition => CODE`. A bare `CODE` applies whenever its scope applies. `otherwise => CODE`, last, applies when no other line of the section holds. |
| `citations:` | Records the attempt must cite, one expression per line. |

After the sections come `when CONDITION:` scopes, each holding the same sections, and then at most one `otherwise:` scope, which applies when none of the `when` scopes applies. Every `when` whose condition holds applies; there is no first match. Any other order of sections is a syntax error. A contract's block has no `ensures:` section, which an event of an application model has ([§4.11](#411-events)): no state follows an attempt for its lines to check, and `vard check` refuses the section at its line.

A `requires:` section may also hold:

- `when CONDITION:` with constraints under it, which apply only while the condition holds;
- `all x in LIST [where FILTER]:` or `all x: KIND [where FILTER]:` with conditions under it, followed by `else CODE` at the level of `all`. Every selected item must satisfy every condition; an empty selection satisfies it. The failing items are reported as witnesses.

Names that a block binds are visible throughout the block and its nested scopes, before and after their line. A binding never shadows another, and a nested binding is not visible to its parent or siblings. When required evidence is missing, only the constraints that depend on it are suppressed; the others still run.

A line that reports a code reports the code's arguments with it, as `grant_head_drift(grant.head, pr.head)` does, and the code's parameters state their types ([§2.2](#22-codes-and-precedence)). An argument may read a value that is missing only for a parameter with `?`, as `granted: sha?` is, and such an argument then has no value. An argument that is a condition, as in `high_number(pr.number > 100)`, is a truth value: true where the condition holds, and false elsewhere. A constraint or an outcome depends on the evidence that the arguments of its code read, directly or through a local name, as on the evidence that its condition reads: it is suppressed while that evidence is missing. The code of an evidence reads every evidence of its scope as a value that may be missing, also inside a condition, so `missing review` as its argument is true where the review is missing. The arguments of the code of an `all` read the names around the `all`, not its item.

### 2.8 Shared evidence

```contract
evidence for mutation(x):
    rule "GATE-AUTH-01"
    grant = assignment.grant  else authority_required
```

`evidence for TARGETS:` states evidence once for its target events and groups. Every block whose events the targets cover can read its names; a block for other events, or for `any`, cannot. The evidence is required for every attempt of those events, a missing record contributes its code once, and the record must be cited once. Its expressions read the subject, the singletons, and the top-level definitions, but no name that a block binds. A block must not bind a shared name again.

### 2.9 Guards and prohibitions

```contract
guard for mutation(x):
    rule "GATE-AUTH-01"
    requires:
        trusted(grant)  else authority_required
        attempt.operation in grant.operations  else authority_required

never:
    rule "GATE-ROLE-01"
    review_report
```

- `guard for TARGETS:` adds constraints to the events its targets name. A target is an event, a group, or `any`, each optionally with a subject binding, as in `guard for any(x)`. Every matching guard applies. A guard grants no permission.
- `never:` lists events that no actor may record. A match contributes the default-deny code at the prohibition's line.

Constraints over one subject are additive. Share definitions when several guards need one condition.

### 2.10 Reports

```contract
report summary:
    rule "GATE-REPORT"
    sections: "Outcome", "Findings"
    empty section: "None"
    status: "done" | "blocked"
```

A report block states the sections of a skill's report, in order, the marker of an empty section, and the outcome forms the report may state. A report checker validates a report snapshot against it: section names and order, the empty marker, and one outcome whose code has the stated form.

### 2.11 Contract expressions

Expressions use field access, literals, templates, `and`, `or`, `not`, comparison (`==`, `!=`, `<`, `<=`, `>`, `>=`), and membership (`in`, `not in`). An expression that mixes `and` and `or` needs parentheses. The built-in forms are:

| Form | Meaning |
|---|---|
| `exists e`, `missing e` | Whether a value is present. |
| `x is KIND` | Whether a value is of a kind of a union. |
| `latest(KIND, about: s)` | The latest record or recorded event of a kind or group, optionally about a subject. `latest(KIND where it.FIELD == v)` selects by a condition on `it`. |
| `recorded(EVENT, about: s)` | Whether the journal holds an entry of the event or group. Without `about:`, it concerns any subject. |
| `a after b` | Whether journal entry `a` comes after `b`. A missing event never happened: true when `a` exists and `b` is missing, false when `a` is missing. |
| `already_recorded` | Whether the journal already holds the attempted event for its subject. |
| `count(list)` | The number of items of a list. |
| `some(x in LIST where C)` | Whether some item satisfies C; `not some(...)` says that none does. `x: KIND` ranges over every known value of a kind. |
| `passes(s, CHECK)` | Whether the snapshot records that the check passed for `s`. |
| `judged(s, JUDGMENT)` | Whether the snapshot holds the judgment for `s`. |
| `attempt.actor`, `attempt.event`, `attempt.operation` | The attempt's actor, event, and the event's operation. |
| `attempt.payload.NAME` | A field that the attempted event carries. |

A recorded event's subject reads as `latest(merged).subject`, and its carried fields by name, as in `latest(prepared).operations`.

`attempt.payload.NAME` reads in a block whose events all carry NAME with types of one kind. Two finite domains are of one kind, as are `int` and `int?`, and NAME may be missing there where an event carries it with `?`. `vard check` refuses a read of NAME in a block where an event does not carry it, or where two events carry it with types of two kinds, as `int` and `text`. A top-level `let` reads the payload of the block that calls it, so `vard check` refuses such a read in the `let`, or in a `let` that it calls, at the line of the call.

### 2.12 Missing values and the `?` marker

A condition may read a value that may be missing only where its presence is established. A value may be missing when its path crosses an optional field or an optional singleton, or when it is the result of `latest`, or of a `let` or a local name that holds such a value. Presence is established:

- inside `when exists p:`;
- by `exists p and ...` in the same conjunction, or by `missing p or ...` in the same disjunction;
- by an `evidence` binding;
- by a condition with `p?` that holds.

Any other read is an error that names its line.

`p?` stands only as an operand of `==`, `in`, `<`, `<=`, `>`, `>=`, or `is`, and there means `exists p and` that comparison: `x in assignment.targets?` means `exists assignment.targets and x in assignment.targets`. The marker goes at the end of the path and covers every optional part of it. A `?` anywhere else is an error: with `!=`, `not in`, or `is not`, anywhere under `not`, and inside a call, the list of a quantifier or an `all`, or arithmetic. There a reader could not tell whether a missing value passes, so the guard is written out, as `exists p and p != x` or `missing p or p != x`. A `?` on a value that is never missing is an error.

## 3. Evaluating a contract attempt

A contract is evaluated against one snapshot: every record, recorded event, judgment, check result, singleton, and the attempt. A valid snapshot is complete, so absence in it is authoritative. A malformed or incomplete snapshot is rejected and admits nothing.

1. Determine the applicable event blocks, guards, and prohibitions. An event block applies when it names the attempted event and the attempt's actor; a guard or a prohibition applies when its targets cover the attempted event. When no event block applies, the attempt contributes the default-deny code; the applicable guards and prohibitions still run.
2. Resolve local names and required evidence by dependency, and evaluate every scope that applies and every constraint whose dependencies are available.
3. Collect failed requirements, missing evidence, direct outcomes, and prohibition contributions, each with its line, its witnesses, and the arguments of its code.
4. Collect the records the attempt must cite, by record identity, and contribute the missing-citation code for each omission.
5. With no contribution, admit the attempt. Otherwise report the contributed code that ranks first in `codes:`, with all its lines and labels.

Admission is not execution: an admitted attempt still needs the host to perform its operation. Textual order schedules nothing.

## 4. Application models

An application model states an application's data, the rules that hold on it, the events that change it, and the interface that sends those events. This section uses the shop in [examples/shop](../examples/shop).

### 4.1 A model file

A `.vard` file starts with its description, which may follow imports:

```vard
describe ShopModel as Shop from "app.vard"
    > The data of products and orders, and the rules that hold on it after every event.
```

`describe NAME` without a colon is the file's header: everything after it without indent is its body. `as PARENT from "FILE"` refines PARENT, the description of that name in FILE ([§10.1](#101-chains)). The rest of the file holds imports and declarations: codes, types, enums, entities, structs, states, inputs, definitions, a contract, events, `describe NAME:` blocks, the entries of the file's own description ([§7.1](#71-entries-of-a-description)), declared elements ([§8.1](#81-writing-elements)), shared `given` lines, and scenarios ([§11](#11-scenarios)).

### 4.2 Codes

```vard
describe ShopCodes

entity Product:
    id: int identity

codes:
    not_permitted                           blocked,  label "Staff access required"
    product_missing                         blocked,  label "Product not found"
    duplicate_name(existing: set[Product])  question, label "A product with this name already exists"
```

A code of an application model has a form and may declare parameters, as in a contract ([§2.2](#22-codes-and-precedence)). A parameter's type is written as a model's field type ([§4.4](#44-types)). A reference to the code supplies its arguments as a call does: one for each parameter, of the parameter's type, and a value that may be missing only for a parameter with `?`. A code has an optional message after `, label`, for an interface to show, and may carry `>` lines. Codes rank in the order of `codes:`, a parent's codes before its child's.

### 4.3 The contract of a model

```text
contract shop
    actors: staff, trainee is staff
    default deny: not_permitted
    events: create_product, update_product, delete_product
```

- `actors:` declares the actors. `trainee is staff` declares an actor that is a kind of another: a block `by staff` admits trainees too, and `actor is not trainee else CODE` refuses them in one rule.
- `default deny:` names the code of an attempt without a permitted actor, including an attempt without an actor.
- `events:` lists the events the contract governs.

Each line appears once, in any order, and `actors:`, `default deny:`, and `events:` are required. The header is a contract's header ([§2.1](#21-the-header)) that may also hold `>` lines, kinds of actors, and `events:`. `missing citation:` belongs to a contract, and a model reports it. Each listed name must be an event that the file can read, and each event of the files that a check loads must be listed by one contract. A file's chain holds at most one contract. A file without events needs none.

### 4.4 Types

| Type | Values |
|---|---|
| `text`, `text(N)` | Text; `text(N)` holds at most N characters, and a line that gives it a longer text has an evaluation error ([§5.4](#54-decimals)). |
| `int` | An integer that fits a 32-bit signed number. A number beyond 32 bits that a line gives to an `int` field or parameter is an evaluation error ([§5.4](#54-decimals)). For an integer beyond 32 bits, such as a file size or a time in nanoseconds, write `decimal(19, 0)`, which holds any signed 64-bit integer exactly; an unsigned one needs `decimal(20, 0)`. |
| `bool` | `true` or `false`. |
| `decimal(p, s)` | An exact decimal with at most `p` digits, `s` of them after the point. |
| `date` | A date, written as text: `"2026-11-03"`. |
| `timestamp` | A date and time with an offset, written as text: `"2026-11-03T10:00:00Z"`. It is spelled in the extended form of ISO 8601: the date, `T` or a space, the hour and the minute, the second and a fraction of it after `.` or `,` where given, and `Z` or an offset of hours, as `+02`, of hours and minutes, as `+02:00` or `+0200`, or of hours, minutes, and whole seconds, each below 60, as `"2026-11-03T12:00+02:00"`. A fraction of an hour or of a minute, hour 24, and the basic form of the date and the time without `-` and `:` are not timestamps. It is exact to the microsecond: the digits of a second's fraction after the sixth are dropped. Two texts that name one moment at two offsets are one value. A timestamp lies within the years 0001 to 9999 at the offset of UTC. |
| `json` | An opaque JSON value that the host keeps and passes on. |
| `list[T]`, `set[T]` | An ordered list, or a set keyed by its items' identity. |
| `T?` | A value of T that may be absent. |

A contract writes types with the same rule ([§2.3](#23-singletons-entities-and-records)). `text`, `int`, `bool`, a declared name, `list[T]`, and `T?` are common to both; the other rows of the table and a qualified name belong to a model, and a contract reports them. A contract's `sha` and its finite domains, such as `"a" | "b"`, belong to a contract, and a model reports them: a model writes `text` for a revision and declares an enum ([§4.5](#45-enums)) for a closed set of values. In a model, `sha` is a name: a type may take it, and a model reports a use of `sha` only when it declares none.

`type Money: decimal(15, 2)` names a type, as `type` does in a contract ([§2.3](#23-singletons-entities-and-records)). A union of kinds, `A | B`, is a type only in a contract: a model's reference points into one state, so `type Target: Product | Order` is an error. For the same reason, a field that refers to a record, also a field of an enum value, and a host value or the result of a host function of one record ([§4.13](#413-host-values-and-actions)), name an entity that exactly one state of the specification holds ([§10.5](#105-specification-and-requirements)): `vard check` refuses one whose entity no state holds, or two states hold. A host value that is a set of records, and a response field of a record or of a set of records ([§4.12](#412-responses)), hold their records whole and need no state. An alias names a type without `?`, so a field such as `fee: Money?` shows where a value may be missing. A text alias may bound its length, as in `type Sku: text(32)`; the bound holds wherever the alias is used. Only the type of an alias or of a field writes `text(N)`, and the bound stands before `?`, as in `text(255)?`. `list`, `set`, and `decimal` are words of types, so no entity, struct, enum, input, or type takes any of these names, and a type that writes one alone, as `value: set`, is reported.

A list or a set is never missing, only empty, as in a contract. A field, an event parameter, and a response field never mark one with `?`, directly or through an alias, because an omitted list and an empty one would read alike. A field that an input may omit takes a default instead, as `tags: list[text] = []` or `kinds: set[text] = {}`, and a host that has no list for a parameter passes `[]`. When an absent list must mean something other than an empty one, such as "do not filter" against "match nothing", the model adds a separate flag or states the rule in prose. A slot of an interface element may still be `list[T]?` ([§7.2](#72-elements-and-slots)). A host value or a host function may give a list or a set of an optional type, as `host extra(n: int): list[int]?` ([§4.13](#413-host-values-and-actions)): the host then has a list or has none, and `exists` tells an empty list from none.

A `json` value has no fields or items: a rule tests its presence and compares it with another `json`. Two values are equal when they are equal whatever the order of their keys.

A record that a field of a struct, an input, a field group, or an entity refers to stands in its state, which a stored value keeps as the record's identity. A line therefore reads no field through such a field of a value that a constructor or `with` builds, where the line gives the field a record that it builds or takes from a host value, as `Holder(id: 1, ref: Thing(id: 1, n: 4)).ref.n`: such a read could find the record of the state or the record that the line gives, and `vard check` refuses it. The line reads the record that it gives directly, as `Thing(id: 1, n: 4).n`. A read through such a field that the line gives a record of a state reads that record.

### 4.5 Enums

```vard
describe Statuses

enum ProductStatus:
    draft,         label "Draft"
    on_sale,       label "On sale"
    sold_out,      label "Sold out"
    discontinued,  label "Discontinued"
```

An enum owns stable stored values, their display labels, and their order. A value that is a name is written bare; any other value is quoted, as in `"acl.grant"`. An expression writes an enum value as text, as in `status == "draft"`: a bare `draft` there would read as a name. An enum orders by declaration.

`T(x)` converts `x`, a value of another enum, to the enum `T`. Every value of `x`'s enum must be a value of `T`.

A value that is a name may carry fields, in a block under it. A value of such an enum has the fields of its own value only, and a field reads only where a test of that value holds:

```vard
describe Matching

enum Kind:
    book
    game

enum Match:
    any
    one_of:
        kinds: set[Kind]

let accepts(m: Match, k: Kind) = m == "any" or (m == "one_of" and k in m.kinds)
```

`Match.one_of(kinds: {k})` builds a value that carries fields; it names every field it gives and gives every required field. A value without fields stays a text, `"any"`. Such an enum is never a field of a key, a sort key, a side of `T(x)`, or the base of `with`. Its values without fields do not begin with `{`, as a snapshot spells a value with fields as the text of a JSON object ([cli.md](cli.md#vard-snapshot)), and `vard check` refuses such a value. An enum whose values carry no fields may have one. `x == "one_of"` and `x in {"any", "one_of"}` compare the value of `x` alone, whatever fields it carries, and `"one_of" in ms`, of a collection `ms` of such values, holds where an item is that value; `==` between two values of the enum compares their values and their fields. A list of names and built values matches each item by its own rule: `x in {"any", Match.one_of(kinds: {k})}` holds where `x` is `any`, whatever its fields, or where `x` is `one_of` with these fields; `not in` holds where neither does.

A field of a value may have a refinement, as `seats: int where value > 0 else few`, which holds wherever a value of the enum is that value ([§4.6](#46-entities-and-structs)).

### 4.6 Entities and structs

```vard
describe Products

type Money: decimal(15, 2)
type Percent: decimal(5, 2)

codes:
    tax_out_of_range  blocked

entity Product:
    id: int identity
    name: text(255), label "Name"
    supplier_name: text live, label "Supplier"
    featured: bool = false, label "Featured"
    tax_pct: Percent? where value >= 0 and value < 100  else tax_out_of_range, label "Tax %"
    price: Money?, label "Price"
```

A contract writes entities and fields with the same lines ([§2.3](#23-singletons-entities-and-records)), with `live` and without the other parts below; an entity without fields belongs to a contract, whose entities take their identity from the snapshot, and a model reports it. A field is `name: type`, followed, in this order, by these optional parts:

- `identity`, which makes the field part of the record's key;
- `live`, which marks a value the host refreshes from its source;
- `= value`, the stored default that a new record takes when its input omits the field;
- `where CONDITION else CODE`, a refinement, in which `value` names the field's value;
- `, label "text"`, the field's display label.

A refinement of a stored field holds for every record of its state, as an invariant does. Its code is what an attempt reports for an argument that breaks it, and what the host reports for loaded data that breaks it. A computed field that no input sets may refine its type without a code, as `gross_amount: Money where value >= 0` does in [model.vard](../examples/shop/model.vard). A field that an input sets names the code that an attempt reports for an argument that breaks it: `vard check` refuses a refinement without a code of such a field, at the line of the field. So does a field of a struct, an input, a field group, or a value of an enum that an argument of an event is or holds, at any depth, also through the items of a list or a set argument: `vard check` refuses a refinement without a code of such a field, at its line. A struct that only a stored field holds keeps a refinement without a code, which the check of a state reports as a mismatch.

A field marked `identity` is part of its record's key; it says nothing about who chooses the value. An entity may mark several fields, which form a composite key:

```vard
describe Groups

entity Membership:
    group_id: text identity
    member: text identity

state memberships: set[Membership]

let is_member(g: text, m: text) = exists memberships[g, m]
```

`memberships[g, m]` gives one value per key field, in declaration order. A key field is neither optional nor a collection nor a struct. No value may refer to a record with a composite key, so a field, a parameter, a parameter of a code, a list, and a host value of one record hold no such record. A response field of a record or of a set of records, and a host value that is a set of records, hold the records whole rather than refer to them, so they may hold such records ([§4.12](#412-responses), [§4.13](#413-host-values-and-actions)).

A `struct` is a value shape without identity. It may end with `requires:`, whose lines read its fields by name and name a code:

```vard
describe Ranges

codes:
    bad_range  blocked

struct Range:
    low: int
    high: int
    requires:
        low <= high  else bad_range
```

The lines of a struct, and the refinements of the fields of a struct, an input, a field group, or a value of an enum ([§4.5](#45-enums)), hold wherever such a value is, at any depth of the structures, lists, and sets that hold it. The refinements of the fields of a value of an enum hold where the value is that value:

- **An argument of the event**, or an item of a list or a set that an argument gives, that breaks a line is refused with its code.
- **A value that a stored field holds** keeps the lines as an invariant does ([§4.8](#48-states-and-invariants)): the check of a loaded state reports the code of a broken line, and a mismatch at a broken line without a code, and the check of the state after an event reports a mismatch at each broken line ([§6](#6-transitions-and-the-frame-rule)). A line reads the state that holds the value: the state before the event, or the state after it.
- **A value that a host value or a host function gives** and that breaks a line is an evaluation error at the line that reads it: the host gave a value that its type does not allow, so no rule decides the attempt.
- **A value of the response** that breaks a line is a mismatch at that line in the check of the state after the event.

A value that a line builds, as `Cap(n: 0)` or `Plan.paid(seats: 0)`, holds the lines where it lands in one of these places: a postcondition that stores it is checked with the state after the event, and a response field that gives it with the response. A built value that a line only reads or compares is in none of them and holds no line.

A line reads as present what the other lines establish, and the lines do not wait for one another in a circle ([§5.3](#53-presence-in-an-application-model)). A line that waits for a field that is missing does not hold or break.

A line may read a value of its own structure, as `x >= floor.x` with `host floor: Point` in the rules of `Point`. The value that it reads holds the lines too, wherever the line reads it. While the lines are checked on that value, a read of the value by one of them reads it without checking it again, so `floor` holds the lines where each line holds with `floor` as the value. A value that several lines read is checked once. A check whose values read others through more of them than Python's limit of nested calls lets the run decide nothing, and the command names the line that reads the first value.

### 4.7 Field groups

```vard
describe Orders

type Percent: decimal(5, 2)

enum TaxMode:
    inclusive
    exclusive

entity Order:
    id: int identity
    group terms:
        tax_mode: TaxMode?
        tax_pct: Percent?
        discount_pct: Percent?
    is_overridden: bool = false
```

`group NAME:` inside an entity declares its fields in place. The fields stay the entity's own: `o.tax_pct` and `o.terms.tax_pct` read one stored field, so field names are unique across the entity. The group is also a value and a type: `o.terms` reads its fields as one value of type `Order.terms`, `Order.terms(tax_pct: 5.00)` builds one, and `Order.terms()` has every field absent. A group serves the data only. A screen's layout belongs to the interface's description, as the shop's `section "Dates":` does in [ui.vard](../examples/shop/ui.vard).

### 4.8 States and invariants

```vard
describe Store

entity Product:
    id: int identity

entity Order:
    id: int identity
    product: Product

state products: set[Product]

state orders: set[Order]
    invariant:
        all o in orders:
            o.product in products
```

`state NAME: set[T]` owns the records of an entity, keyed by identity, as a database table is; the plugin `tables` writes that table for PostgreSQL ([plugins/tables](../plugins/tables/README.md)). A state is a set: `vard check` refuses a `list[T]` state, as no rule says where a record that a keyed line `after.s[k] == ...` adds stands in a list. A snapshot and a program know a state by its name alone ([cli.md](cli.md#application-snapshots)), so `vard check` refuses two states of one name that the specification holds ([§10.5](#105-specification-and-requirements)), in one file or in two. `s[id]` looks a record up by identity. Inside an event, a state is written `before.s` or `after.s`: a state named alone is an error in the refinements of the event's parameters, `returns:`, `let`, `requires:`, `ensures:`, and `effects:`. A state that a file reads qualified, as `Data.items` ([§10.2](#102-imports)), is written `before.Data.items` or `after.Data.items` there. Outside events, an invariant, a top-level `let`, and an interface name a state alone, and have no `before` or `after`. An invariant reads the state that it checks, and a top-level `let` that an event reads reads the state before the event. The lines of `transition:` write `before.s` and `after.s`, as an event does. A scenario's `given` and `refused` lines may name a state alone or write `before.s` ([§11](#11-scenarios)).

`invariant:` under a state states conditions that hold before and after every transition: plain conditions, `when CONDITION:`, and `all x in SET [where FILTER]:` blocks. A line may end with `else CODE`, and an `all` block may take `else CODE` at its level; a line takes its own code, else the code of the `all` around it. Without a code, a broken line is an implementation mismatch. With one, the code is what the host reports when data it loads from outside breaks the line.

A line holds only where its condition is true, so a line that reads a missing value is broken: while `o.product` names no record of `products`, both `o.product in products` and a line that reads `o.product.tax_mode` are broken.

`transition:` under a state, after its `invariant:`, states what every transition keeps. An invariant reads one state. A line of `transition:` reads two: the state before an event and the state after it.

```vard
describe Desk

enum Status:
    open
    closed

entity Ticket:
    id: int identity
    status: Status
    replies: int

state tickets: set[Ticket]
    transition:
        all t in before.tickets where exists after.tickets[t.id]:
            when t.status == "closed":
                after.tickets[t.id].status == "closed"
            after.tickets[t.id].replies >= t.replies
```

These lines say that a closed ticket is not opened again, and that the count of a ticket's replies never falls. They bind every event of every model that holds the state, also an event that is written later. So the condition stands once, and not as a `requires` line in each event. Only the lines of a section with a name admit an exception, which the event states, as described below.

- **Forms.** A line has the forms of a line of an invariant: a plain condition, `when CONDITION:`, and `all x in SET [where FILTER]:`. It names no code. It holds only where its condition is true, as a line of an invariant does.
- **What a line reads.** A line writes a state as `before.s` or `after.s`, and a state named alone is an error. It may read every state that its file names. It reads nothing of the event: no parameter, no `actor`, and no field of the response. So it judges no attempt either: `actor may EVENT`, `EVENT(arguments) admitted`, and `EVENT(arguments) contributes CODE` ([§8.6](#86-conditions-on-attempts)) are errors in a line. A line binds no name `before`, `after`, or `actor` ([§2.6](#26-definitions)). A top-level `let` that a line reads reads the state before the event.
- **No line states a state.** A line only checks, also one that has the form of a defining line ([§6](#6-transitions-and-the-frame-rule)): `after.s[k] == X` in `transition:` reads the record at `k` and compares it with `X`.
- **A record may be gone.** An event may remove any record, so `before.s[k]` establishes no `after.s[k]` ([§5.3](#53-presence-in-an-application-model)). A line says what holds when the record is gone. Above, `where exists after.tickets[t.id]` binds only a ticket that stays. `after.tickets[t.id].status? == "closed"` would also require that the ticket stays.
- **Which attempts.** The lines bind an admitted attempt. A refused attempt leaves the state as it was, and no line is read on it.

**A section with a name.** `transition NAME:` is a section whose lines an event may break. A state holds at most one `transition:` without a name and any count of sections with a name, in any order after its `invariant:`. A name is the section's alone under its state. The lines of a section with a name are lines of `transition:` in every respect but one: an event that writes `breaks STATE.NAME` ([§4.11](#411-events)) does not keep them. They bind every other event. No event breaks the lines of the section without a name.

```vard
describe Desk

codes:
    not_permitted   blocked
    ticket_missing  blocked

contract desk
    actors: agent
    default deny: not_permitted
    events: reopen

enum Status:
    open
    closed

entity Ticket:
    id: int identity
    status: Status
    replies: int

state tickets: set[Ticket]
    transition:
        all t in before.tickets where exists after.tickets[t.id]:
            after.tickets[t.id].replies >= t.replies
    transition closed_stays_closed:
        all t in before.tickets where exists after.tickets[t.id]:
            when t.status == "closed":
                after.tickets[t.id].status == "closed"

event reopen(id: int) by agent:
    breaks tickets.closed_stays_closed
    requires:
        exists before.tickets[id]  else ticket_missing
    ensures:
        after.tickets[id] == before.tickets[id] with (status: "open")
```

`reopen` opens a closed ticket again, which the section `closed_stays_closed` forbids every other event. It still keeps the line of the replies. The exception stands in the event, because a state's file does not read the events of the files that refine it; a reader finds the events that break a section by the section's name. For an event that names a section, the check of a transition reads no line of that section. It does not show that the event breaks a line: an event may name a section whose lines it keeps.

A line of `transition:` refuses no attempt. The check of a transition reports a broken line as a mismatch ([§6](#6-transitions-and-the-frame-rule)). An event whose own lines admit a transition that breaks a line contradicts the model: a scenario that states the state after such an attempt fails at the line. A scenario that states only the outcome of the attempt, as `then admitted`, judges no state after it.

### 4.9 Inputs and patches

```vard
describe ProductInputs

entity Product:
    id: int identity
    name: text
    stock: int?
    note: text?

input ProductFields: Product[stock, note]
input ProductPatch: partial ProductFields
input NewProduct: Product[-id]
```

- `input NAME: T[a, b]` projects the listed fields of an entity, a struct, or a field group; `T[-a]` projects every field except the listed ones. A projection inherits each field's type, default, and refinement.
- `partial T` is a patch: it sets the fields it lists and omits the rest. It sets a field to a value, or to `absent` where the field is optional or has a default. A patch never sets to `absent` a field that is not optional and has no default, so `r with (p)` keeps a value in each such field of `r`. `vard check` reports a constructor that names such a field with `absent`, or with a value that may be missing ([§5.3](#53-presence-in-an-application-model)), and a snapshot whose patch lists such a field under `"absent"` is an error, as one whose complete input lacks the field is ([cli.md](cli.md#application-snapshots)). An input that projects a patch is a patch, with or without the word `partial`: after `input ProductPatch: partial ProductFields`, `input NotePatch: ProductPatch[note]` is one. A patch states a change and holds no value, so an entity's field does not store one, directly or in a struct or a complete input that the field stores: `vard check` refuses such a field. A list or a set of patches may be stored, as a snapshot gives each item as a JSON object whose `"absent"` names the fields that the item sets to `absent`.
- A complete input replaces its writable projection; a field it omits becomes absent, or takes its default.
- `T(x)` builds an input `T` from a record or a patch `x` ([§5.2](#52-operators-and-forms)), and `T(x, name: value)` also names a field. A record gives each field of `T` that it has as `T(f: x.f)` names it, so the field takes the value as a field that the line names, and a field that holds no value is `absent`, which takes the default; a patch, which is an input of the record that `T` projects, gives the fields that it sets. A patch that `T(x)` builds sets each field that `x` gives or the line names, and it is missing where `x` is. A complete input that it builds is missing where `x` is, and where a field that is neither optional nor with a default has no value, as `NewProduct(p)` where the patch `p` gives no `name`; `exists NewProduct(p)` tests it.
- An input that names a field group of its record ([§4.7](#47-field-groups)) holds the fields of the group one by one, and the group as a view of them: `input CratePatch: partial Box[size]`, where the group `size` of `Box` holds `w` and `h`, holds `w` and `h` as `partial Box[w, h]` does, and `c.size` reads them as one value of type `Box.size`, as a record's group does. `partial Box[w, h]` holds no group `size`. An input that leaves out a field of the group by name, as `Box[-h]`, holds the group with the other fields. A field whose type is a field group, as `dims: Box.size` of a struct, holds a group of its own and is no such view.
- A line that builds an input and gives it a field group gives each field of the group that the input holds the field of the group's value, as a line that names each field would: `BP(size: v)` is `BP(w: v.w, h: v.h)`, so a field of `v` that is missing gives its field the default or leaves it `absent`, and `BP(size: absent)` is `BP(w: absent, h: absent)`. `vard check` refuses each of these where `BP(w: ...)` would be refused, as `size: absent` where `w` may not be `absent`. It refuses a choice of `absent` and a value, as `size: if c then absent else v`: give the fields one by one, as `w: if c then absent else v.w`.
- A line that builds an input gives a field group of its record ([§4.7](#47-field-groups)) or a field of the group, not both, as a field takes one value: for `input BP: partial Box[-id]`, where the group `size` of `Box` holds `w` and `h`, `vard check` refuses `BP(size: Box.size(w: 1, h: 2), w: 3)`.

An input may add refinements that only it imposes:

```vard
describe OrderOverrides

type Percent: decimal(5, 2)

codes:
    percent_negative  blocked
    tax_out_of_range  blocked

entity Order:
    id: int identity
    tax_pct: Percent?
    discount_pct: Percent?

input Overrides: partial Order[tax_pct, discount_pct]
    where tax_pct, discount_pct:
        value >= 0  else percent_negative
    where tax_pct:
        value < 100  else tax_out_of_range
```

Each condition refines each listed field, which `value` names.

### 4.10 Definitions

```vard
describe Derived

entity Product:
    id: int identity

entity Order:
    id: int identity
    product: Product

state products: set[Product]
state orders: set[Order]

let orders_of(p: Product) = {o in orders where o.product == p}
let order_count(p: Product), label "Orders" = count(orders_of(p))
```

A top-level `let` takes typed parameters, or none, written with the rule of [§2.6](#26-definitions). A model's parameter takes a type of [§4.4](#44-types), such as `fee: Money?` or `kinds: list[Kind]`. A display label follows the parameters as `, label "text"`. A definition's result has the sort of its body. The rules of [§2.6](#26-definitions) for names and parentheses apply.

### 4.11 Events

```vard
describe Catalog

codes:
    not_permitted    blocked
    product_missing  blocked
    empty_update     blocked

entity Product:
    id: int identity
    note: text?

state products: set[Product]

input ProductPatch: partial Product[note]

contract catalog
    actors: staff
    default deny: not_permitted
    events: update_product

event update_product(id: int, patch: ProductPatch) by staff:
    requires:
        exists before.products[id]  else product_missing
        nonempty patch  else empty_update
    ensures:
        after.products[id] == before.products[id] with (patch)
```

An event's header names its typed parameters and its actor. Its body holds, in this order:

1. `rule "ID"`, which cites a rule of the specification ([§10.3](#103-rule-ids-and-citations)).
2. `breaks STATE.NAME` lines, one for each section `transition NAME:` of a state whose lines the event may break ([§4.8](#48-states-and-invariants)). STATE is the state as the event's file reads it: `Data.items` where the file reads the state qualified. A line names a section that the state has, and names it once.
3. `>` instructions.
4. `returns:`, the fields of the event's response.
5. `let` lines or a `let:` block. A `let` name of an event reads another wherever their lines stand, as long as no name depends on itself ([§2.6](#26-definitions)).
6. `requires:`, the preconditions, as in a contract: `condition else CODE`, `when`, and `all ... else CODE`.
7. `ensures:`, the postconditions on the state after the event ([§6](#6-transitions-and-the-frame-rule)). A postcondition names no code.
8. `effects:`, the actions outside the model that an admitted event performs ([§4.13](#413-host-values-and-actions)).

A parameter may take a refinement, as a field does: `limit: int where value <= 100 else too_many`. `value` names the argument, and the refinement reads nothing else of the event; a rule across parameters is a `requires` line. A refinement may read the state before the event, as `id: int where exists before.products[value] else product_missing` does, but no state after it. A refinement applies only to an argument that the attempt gives.

`actor is KIND` and `actor is not KIND` test the actor's kind in a requirement, as `delete_product` does in [actions.vard](../examples/shop/actions.vard).

A `requires` line that fails reports its code with the code's arguments ([§4.2](#42-codes)), which an interface binds ([§8.5](#85-sending-events)). The line spells an argument that is a struct, an input, a field group, a list or a set of values other than records, or a value of an enum with fields as a call of an effect does ([§4.13](#413-host-values-and-actions)), as `wide(Dims(w: 12, h: 4))`. They are computed where the line fails, so an error value in an argument is an evaluation error only there. An argument reads as present what the other lines of its scope establish ([§5.3](#53-presence-in-an-application-model)), as the line's condition does. While such a value is missing, the line reports nothing, and the line that establishes the value reports. The arguments of the code of an `all` read the event's names, not the item's, and are computed once, whichever items fail. A rule that names the failing items therefore passes a set, as `duplicate_name(same_name)` does in [actions.vard](../examples/shop/actions.vard).

### 4.12 Responses

```vard
describe Responses

codes:
    not_permitted  blocked
    missing_item   blocked

entity Item:
    sku: text identity
    count: int

state items: set[Item]

contract stock
    actors: staff
    default deny: not_permitted
    events: restock, low_stock

event restock(sku: text, extra: int) by staff:
    returns:
        total: int = before.items[sku].count + extra
        new_id: int
    requires:
        exists before.items[sku]  else missing_item
    ensures:
        after.items[sku] == before.items[sku] with (count: total)

event low_stock(limit: int) by staff:
    returns:
        found: set[Item] = {i in before.items where i.count < limit}
```

`returns:` lists the fields of the event's response. A field with a value is computed by the model. A field without one is chosen by the host after admission, such as a generated identity, and `ensures` lines constrain it. A value reads the event's parameters, its `let` names, and the fields the host chooses. `ensures`, `effects`, and an interface element's `on success` read every response field by name; a `requires` line reads none, because a refused attempt has no response. For the same reason it reads no `let` name whose expression reads a field that the host chooses, itself or through another `let` name.

A response field of a record, or of a set of records, holds the records whole: each is a copy with every field it stores, not a reference to a stored record. No state need hold the entity of such a field. `item: Item = before.items[id] with (n: 0)` returns the record that the event writes, and `customer == after.customers[id]` checks every field of a record that the host returns.

A response field takes a name of its own: no parameter, `let` name, or other field has it. The one exception is a field whose value is the parameter of its name, such as `id: int = id`, which echoes the argument in the response. Any other value under a parameter's name, such as `id: int = id + 1`, is an error.

A read is an event with `returns:` and no `ensures:`, as `low_stock` is. `by` and `requires:` state who may read and when, and `returns:` states the value that the read gives. No defining line states a state, so the frame rule keeps every state unchanged ([§6](#6-transitions-and-the-frame-rule)): the check of a transition checks the response, and that the state after the event equals the state before. A model needs no other construct for a query.

### 4.13 Host values and actions

A `describe NAME:` block declares terms whose meaning only the host knows. A checker knows their names and types and checks each use, never what they do:

```vard
describe ShopServer

entity Product:
    id: int identity

describe Server:
    > The shop's server. It runs each event in one database transaction.

    host today: date
        > The current UTC date, from the server's clock.

    host has_reviews(p: Product): bool
        > True when at least one customer review belongs to the product.

    action log_activity(p: Product)
        > Adds an entry that describes the event to the product's activity log.
```

- `host NAME: type` declares a value the host supplies; `host NAME(params): type` declares a host function. A host value without parameters takes no parentheses, as a `let` without them does: `host now(): timestamp` is an error.
- `action NAME(params)` declares something the host does.
- An entry may hold one element that says how the host serves it ([§7.4](#74-an-element-under-a-description-or-an-entry)).

A second `describe` in a file is flat for names: `today` reads bare in the file. A host value that is a set of entities, such as `host seed_products: set[Product]`, holds whole records, as a state does. No state need hold the entity: a host value may give records that the host derives and no state stores, such as the lines of a listing.

A snapshot gives a host value by its name alone ([cli.md](cli.md#application-snapshots)), so `vard check` refuses two host values of one name that the specification reads, as a host value of one description and one of another that an event and an invariant read, two host functions of one name that it reads, and a host value and a host function of one name that it reads. A host value of one record refers to it in its state ([§4.4](#44-types)).

A snapshot gives the rows of a host function for the records of the state before the event. A record as its argument is therefore one of that state: `vard check` refuses a record after the event, a record of a host value or of the response, a choice between records of two of these sources, as `if c then after.items[id] else before.items[id]`, and a record that a field of such a value refers to, also where a field of a value that the line builds, a `let` name, or a definition carries it to the argument.

A host function may take a struct, an input, a field group, a list, or a set, as `host near(p: Point): bool` and `host total(xs: list[int]): int`. A snapshot gives each such argument in a row of the function as it gives an argument of the event of that type, and a scenario writes it as a line writes the value, as `given near(Point(x: 1)) == true` and, for a field group, `given fits(Box.size(w: 2, h: 3)) == true`. Two equal values are one argument: a number or a time in any spelling, a set in any order, and a struct that gives a field its default or leaves it out. An argument of a host function may be any value that the event computes, as `count(found(k + 1))` or `found(x)` for the variable of a quantifier, also for a function that holds records. Where an argument is missing, the call reads no row, and what it gives is missing ([§5.3](#53-presence-in-an-application-model)).

A host value or a host function of an optional type, such as `host owner_of(sku: text): text?`, may have no value: `exists owner_of(sku)` tests it, as for any value that may be missing ([§5.3](#53-presence-in-an-application-model)). A scenario states that the host has no value with `absent`, and a snapshot with `null` ([cli.md](cli.md#application-snapshots)). For a function, the row of those arguments holds it in place of a value. A read of an argument that has no row at all is still an evaluation error, so a row that the host forgot is not read as no value. A host value of an optional type that gives a set of records, such as `host found(k: int): set[Item]?`, gives no set or a set that may be empty: `exists found(k)` tells them apart, `count(found(k) ?? {})` counts no record where there is no set, and a read of its records, as `all i in found(k):`, needs a guard, as a read of any value that may be missing does. Where there is no set, `after.items == extra?` and `before.items == extra?` hold for no state, and `after.items == (extra ?? {})` states an empty state. An argument of an action or of a code that has no set has no value: a call spells it `absent`, as `use(absent)`, and an empty set `{}`.

A host function may give a struct, so that one read gives a rule all its facts about one thing:

```vard
describe Stockroom

codes:
    not_permitted  blocked
    unknown_item   blocked
    item_recalled  blocked
    too_few        blocked

struct Stock:
    on_hand: int
    recalled: bool
    holds: set[text]
        > The orders that hold a piece of the item.

describe Warehouse:
    host stock(sku: text): Stock?
        > What the warehouse holds of an item, and nothing for an item that it does not know.

contract counter
    actors: clerk
    default deny: not_permitted
    events: sell

event sell(sku: text, order: text) by clerk:
    let item = stock(sku)
    requires:
        exists item  else unknown_item
        not item.recalled  else item_recalled
        order in item.holds or item.on_hand > count(item.holds)  else too_few
```

An event reads such a struct as it reads a struct argument: `exists` and `missing` test the value, and a field of a single value reads as any value does. A set field takes `in`, `some`, `all`, a comparison with `{}`, a filter, and `count`, and a list field takes `in`, `some`, `all`, a filter, and `count`. A field that holds a struct, an input, or a field group reads its fields as a field of a struct argument does, and a field group that the struct declares reads as a field group of a record does, as `item.dims.w`. [§13.1](#131-what-the-evaluator-does-not-run-yet) lists the fields that Vard cannot run yet. The rules of the struct hold on the value that the function gives ([§4.6](#46-entities-and-structs)). A host value without parameters may give a struct too. A host value may also give an input that sets every field, as `host fields(id: int): ItemFields`: an event reads its fields, and the field groups of its record, as it reads those of an input argument, and the refinements of the record's fields hold on it.

A snapshot gives the struct in the row of the function's arguments, as a table of its fields ([cli.md](cli.md#application-snapshots)), and a scenario writes it with the struct's constructor, as `given stock("a1") == Stock(on_hand: 2, recalled: false, holds: {})` does, and an input with the input's constructor.

`effects:` calls actions, one per line, and `when CONDITION` at the end of a line limits one:

```text
    effects:
        log_activity(product) when status != product.status
        reprice_orders(orders_of(product)) when retired(product.status) != retired(status)
```

`all x in S [where C]:` calls the actions of its lines once for each item of `S` that meets `C`, as `all` does in `requires:` and `ensures:`. Its lines are effects, each with an optional `when`, or another `all`:

```text
    effects:
        all f in before.feeds where f.active:
            rebuild_feed(f)
```

A refused event performs no effects. The check of a transition reports the effects of an admitted attempt with their arguments, where a record is its identity and a set of records the identities of its records; it does not check that the host performed them.

A call spells each argument in the shape in which a line writes the value, and quotes a text as JSON does:

- a number in its shortest form, as `5` and `2.5`, and a `bool` as `true` or `false`;
- a text, a date, a timestamp, and a value of an enum without fields in double quotes, as `"free"`, with `"` and `\` escaped by a backslash and each character outside ASCII written `\uXXXX`, as JSON writes a text, so `"é"` is spelled `"\u00e9"`, and a `json` value as its JSON text with the keys sorted and no spaces, in double quotes, as `"{\"a\":1}"`;
- a record as its identity;
- a struct, an input, or a field group as its constructor, with its fields in their declared order and the fields without a value left out, as `Span(lo: 1, hi: 2.5)` and `Order.terms(tax_pct: 5)`. A patch spells an optional field that it clears as `absent`, as `BoxPatch(note: absent)`, and a field with a default that it clears as that default, which the field then takes ([§4.9](#49-inputs-and-patches));
- a value of an enum with fields as its constructor, as `Plan.paid(seats: 3)`;
- a list as its items in order, as `[3, 1, 3]`;
- a set as its items, each once, in the order of their values for numbers, of their texts for texts and values of an enum without fields, and of their spelled text for any other value, as `{1, 2}` and `{Span(lo: 1, hi: 9), Span(lo: 2, hi: 1)}`.

An effect under `all` is reported once for each item, and a value that a list repeats is an item of its own at each of its positions, as `all p in ["x", "x"]:` calls twice. Their order among each other is not stated: the items of a set have none that an implementation must keep.

### 4.14 Display labels

A display label names something for people to read; it is unrelated to a rule label. It has an id and optional text. The id is qualified: `Product.name` for a field, `ProductStatus.draft` for an enum value, and the name itself for a top-level `let` or a code. A field of an input or a group keeps its entity field's id. Text follows `, label` after the main part of a declaration: on an enum value, a field, a definition, or a code, whose message is the text of its label. Each id has at most one text. Two lines may give an id the same text, and two different texts for one id are an error. An id is one id in every file that a check reads together, so two files that each give a code of one name a text are tied by that text: when one of the two texts changes, the other changes with it, or one of the codes takes another name. Vard does not say how an interface turns an id into text: it may show the text, look the id up, or translate it.

## 5. Application expressions

### 5.1 Sorts

Every value has a sort: `bool`; a number, which is any `int` or `decimal` type; `text`; `date`; `timestamp`; `json`; an enum; an entity or struct; a field group; an input; or a set or list of one sort. `vard check` checks expressions by these rules:

- A condition is a `bool`: a `requires`, `ensures`, or `invariant` line, a `when` or `where` condition, a refinement, an operand of `and`, `or`, or `not`, and the test of an `if`.
- `+`, `-`, `*`, `/`, unary `-`, `round`, `min`, `max`, and `sum` take numbers. `+` also joins two sets or two lists of one sort. The list that it gives holds the items of the left list and then those of the right one, so `count` and `sum` read a value that both hold at each of its positions. The set that it gives holds a value of both once. Where one of the two is missing, so is what `+` gives.
- `length` takes a text and gives an `int`. `starts_with`, `ends_with`, `contains`, and `made_of` take texts and give a `bool`.
- `==` and `!=` compare two values of one sort. Two lists are equal where they hold the same items in the same order, and two sets where they hold the same items. Two items that are structs, inputs, or field groups are equal where each field is missing in both or holds one value in both, a field that refers to a record by the identity of that record, and two items that are lists or sets are equal as two lists or two sets are. Two items that are patches ([§4.9](#49-inputs-and-patches)) are equal where they set the same fields, each to the same value or each to `absent`: a patch that omits a field is no patch that sets it to `absent`. Two records compare field by field, the identity among the fields, wherever `==` stands: records of states, a record that a response holds, and a record or structure that `with` or a constructor builds. Two structs and two inputs compare field by field too, and two patches as two items that are patches do. A field that holds a struct, an input, or a field group compares as two such values do. A field that is a list or a set is equal in both where the two lists or the two sets are. Two records of one state in one snapshot are equal exactly when their identities are, so `o.product == p` asks whether they are one record. Across snapshots, `after.orders[id] == before.orders[id]` asks whether the record kept every field; whether a record of `after` is the record of `before` compares identities, as `after.orders[id].product.id == pid` does. A `let` called with a record of `after` compares that record's fields wherever its body compares the parameter with a record. A text literal compares with an enum when it is one of the enum's values, and with a date or a timestamp when it spells one. `<`, `<=`, `>`, and `>=` compare numbers, dates, or timestamps. `x in s` needs a collection whose items have `x`'s sort. `in` on records compares identities, as a set keys its records by identity ([§4.4](#44-types)): a record is in a set that holds its identity, also where the two come from two sources, as a state and a host value, the states before and after the event, or the two branches of a choice, and the set holds that identity with other fields. `before.items[id] in after.items` asks whether the record is still there, whatever its fields now hold.
- The branches of an `if`, the two sides of `??`, and the items of a set or list have one sort. A text literal on one side of an `if` or a `??` stands for a value of the other side's enum, date, timestamp, or display label, and the choice has that sort; a quoted text with insertions stands for a display label so too. A sort is known in levels: that of `[]` knows one, a list, that of `[[]]` knows two, a list of lists, and that of `[1]` knows every level, so it is known in full. Of the two sides of an `if` or a `??`, and of two lists or two sets that `+` joins, the one whose sort knows more levels gives the result its sort, as `if c then [[]] else []` is a list of lists. Among the items of a set or list that a line writes out, the first item that is no quoted text and whose sort knows the most levels gives the items their sort, as `[[]]` does in `[[], [[]], [{}]]`, which then does not check; where no item that is no quoted text has a known sort, the first item whose sort is known gives it, a quoted text included. A value of a description, as `refusal.code`, whose sort is not known, gives no sort, to these items or to a choice. A text literal among the items stands for a value of that sort, as does one on the left of `in` before such a set or list, and a quoted text with insertions stands for a display label only. A text literal among the items of a list or set that is a value, and not the right side of `in`, names no value of an enum that carries fields (§4.5).
- A field value, a field default, and an argument have the sort that the field or parameter declares.

### 5.2 Operators and forms

| Form | Meaning |
|---|---|
| `a + b`, `a - b`, `a * b`, `a / b`, `-a` | Exact arithmetic on numbers ([§5.4](#54-decimals)). |
| `round(x, n)` | `x` rounded to `n` places, half away from zero. `n` is a whole number literal of zero or more, as in `round(x, 2)`, and `vard check` refuses another `n`, as `round(x, k)` or `round(x, -1)`. |
| `min(a, b)`, `max(a, b)` | The smaller or larger number. |
| `sum(e for x in S)` | The sum of `e` over the items of `S`; `0` over no items. A value that a list repeats is an item at each of its positions, and an item of a set is one item. |
| `count(S)` | The number of items of a set, or of positions of a list, which counts a value that it repeats at each. |
| `set(xs)` | The set of the items of a list or set. |
| `a ?? b` | `a`, or `b` when `a` is missing. |
| `if C then A else B` | A conditional value. |
| `absent` | The value of a field that is not present. |
| `exists e`, `missing e` | Whether a value is present. |
| `nonempty p` | Whether a patch sets at least one field. |
| `s[k]`, `s[k1, k2]` | The record of a state with that key, or missing. |
| `{x}`, `{}`, `s + {x}` | A one-item set, the empty set, and a set with one more record. |
| `{x in S where C}` | The items of a set that satisfy a condition. Of a list, the list of the items that satisfy it, each at its position and in their order. |
| `some(x in S where C)` | Whether some item satisfies C; `not some(...)` says that none does. |
| `T(p, field: value, ...)` | A constructor of a record, a struct, or a field group. |
| `r with (p, field: value)` | `r` with the fields that a patch sets and the named fields replaced. |
| `T(x)` | For an input `T`, a value built from the fields of a record or patch `x`; for an enum `T`, a conversion. |
| `changed(p, r)` | The patch of the fields that `p` sets to a value other than `r`'s. |
| `starts_with(t, p)`, `ends_with(t, s)`, `contains(t, s)` | Whether the text `t` starts with `p`, ends with `s`, or contains `s`, letter for letter. Each is a condition, and a `bool` where a line reads a value, as in `flagged == contains(title, "draft")`. |
| `length(t)` | The number of the characters of the text `t`. |
| `made_of(t, s, ...)` | Whether every character of the text `t` is of one of the sets after it. A set is a text, which gives its characters, or the word `letters` or `digits`. It is a condition, and a `bool` where a line reads a value. |

A constructor gives each field the value it names, else the value a later patch sets, else the field's default, else `absent` when the field is optional. [actions.vard](../examples/shop/actions.vard) builds a product this way:

```text
        product = Product(input,
            id: new_id,
            name: offer.product_name,
            created_at: now,
            updated_at: now)
```

`r with (p)` sets the fields `p` lists and keeps `r`'s value for each other field, so setting a field to `absent` clears it. For a field with a default, `absent` means the default. A field that is not optional and has no default is never cleared: no patch sets it to `absent` ([§4.9](#49-inputs-and-patches)).

The items of a `with` stand in parentheses, one item as well as several, so nothing after them reads as one of them: `{a with (n: 5), b}` is a set of two records, `with_amounts(o with (patch, updated_at: now))` passes one argument, and `before.items[id] with (tag: "x") == after.items[id]` compares two records.

`+` on two sets never replaces a record: an identity in both is an evaluation error, also where the two records are equal. A set of records that a line writes out, as `{a, b}`, or that `set(...)` gives of a list of records, holds two records of one identity as one record where they are equal, and is an evaluation error where a field of them differs: Vard chooses neither, as a defining line that states one identity with two different records holds for no state. A list of records holds each record at its position, so two records of one identity are two items of it. Whether a set is empty needs no record's fields, so `s == {}` and `s != {}` read in a requirement as well as in `ensures`.

A character of a text is one Unicode code point. `length("мир")` is 3, though the text takes six bytes of UTF-8, and a letter that is written as a base letter and a combining mark is two characters. The bound of `text(N)` counts the same way ([§4.4](#44-types)). A text is read as it is given: no form changes its case or normalizes it, so a text compares letter for letter, and `é` as one character is not `é` as two.

`made_of(t, s, ...)` holds when every character of `t` is of at least one of the sets that follow it. It takes one set or more. It holds of the empty text, so `length(t) >= 1` or `t != ""` says that a text holds a character. A set is one of these:

- A text, which gives each of its characters. `made_of(code, "0123456789-")` admits the ten digits and the hyphen. The order of the characters does not matter, and nothing in the text is a range: `"a-z"` gives three characters.
- The word `letters`: every letter of any script, and every mark that combines with a letter. These are Unicode's general categories L and M, so a text in Hindi or Thai is made of letters, as one in Latin or Cyrillic is.
- The word `digits`: every decimal digit of any script, Unicode's general category Nd.

Vard holds the letters and the digits of Unicode 15.1. After the text of `made_of`, the bare words `letters` and `digits` always name these sets. `vard check` reports one that also names a value there, such as a parameter `digits`. Elsewhere the two words are ordinary names.

`made_of` says which characters a text holds, and not where one stands: `starts_with`, `ends_with`, and `contains` say that. A slug of lowercase Latin letters, digits, and single hyphens between them, and a name in any language, read:

```vard
describe Naming

let slug_shaped(slug: text) = length(slug) >= 1 and length(slug) <= 64 and made_of(slug, "abcdefghijklmnopqrstuvwxyz0123456789-") and not starts_with(slug, "-") and not ends_with(slug, "-") and not contains(slug, "--")
let name_shaped(name: text) = length(name) >= 1 and length(name) <= 256 and made_of(name, letters, digits, " .,-'&!") and not starts_with(name, " ") and not ends_with(name, " ")
```

### 5.3 Presence in an application model

In an application model, a value may also be missing when it is a lookup `s[id]`, an optional field, input field, or parameter, a field of a value that may be missing, or a value computed from one.

- These reads need the value present: an operand of a comparison or of `in`, a condition itself, the operand of `nonempty`, and the collection of a quantifier, a filter, or an `all`. Where the collection of an `all` is missing, each condition and each defining line under the `all` is broken, and an `all` of `effects:` calls no action. The record that a defining line `after.s[k] == X` states is not a read: the line adds the record or replaces it ([§6](#6-transitions-and-the-frame-rule)). Its key `k` is a read: without it, the line states no record, so a key that may be missing needs a guard, such as `when exists k:` around the line. A lookup that is known to exist, as `requires: exists before.s[k]` makes `before.s[k]`, establishes its key too.
- These carry a missing value into their result: arithmetic, `+` on collections, the built-in functions, `sum`, `if`, `with` and its patches, and the patches of a constructor. `??` replaces a missing value.
- A value that may be missing goes only to an optional field, a field with a default, or an optional parameter. A field that the constructor of a patch names counts as its record declares it, though the patch may omit it ([§4.9](#49-inputs-and-patches)). An item of a set or list literal must be present.

Besides the guards of [§2.12](#212-missing-values-and-the--marker), these establish presence:

- **An unconditional requirement.** A `requires:` line that is a condition, not a `when` or an `all`, establishes what its condition establishes for the other lines of its scope and the scopes nested in it. At the top of an event, it also establishes it for the event's `let` names, `ensures:`, and `effects:`. `exists before.products[id] else product_missing` lets the rest of the event read the product. A line that reads as present a value that may be missing, and that another line of its scope establishes, waits for that line: while the value is missing, it reports nothing, and the other line fails and reports its code. Only a parameter of the event, a host value, or, in a rule of a struct, a field of the struct, or a field read from one of them, is never missing, and only when its type and the type of each name that it extends is required and is no reference to a record. Every other read may be missing: a value of an optional type, the record that a reference names, because the state may not hold it, a field read through such a value, the record of a lookup, and what a host function gives. A `let` name whose expression is one read is missing when that read is. `vard check` takes every other `let` name as a value that may be missing, whatever its type, because its expression may read one. A line waits for no line of its scope for a value that the scope around it establishes. The lines of a scope therefore do not wait for one another in a circle, as `exists a and b.n == 1  else CODE` and `exists b and a.n == 1  else CODE` do: while both values are missing, neither would report, and the attempt would pass. `vard check` reports such lines. State what establishes a value in a line of its own, as `exists a  else CODE`. The rules of a struct ([§4.6](#46-entities-and-structs)) follow the same rule.
- **A condition that limits a value.** In `if C then A else B`, `A` reads as present what `C` establishes. The arguments of an effect read what its `when` establishes, and the lines of an `all` read what its `where` establishes.
- **A test of an enum value**, which establishes the fields that value carries ([§4.5](#45-enums)).
- **A refinement**, which reads `value` as present.
- **A binding.** A guard on a local name also guards the read it names: with `let product = before.products[id]`, `exists product` establishes `before.products[id]`.
- **A kept record.** When no postcondition states a state whole or removes one of its records with `missing after.s[k]` ([§6](#6-transitions-and-the-frame-rule)), `after.s[id]` is present wherever `before.s[id]` is. This holds in the lines of an event. A line of `transition:` binds every event, and an event may remove the record, so there `before.s[id]` establishes no `after.s[id]` ([§4.8](#48-states-and-invariants)).

The variable of a filter, `sum`, `some`, or `all` is a new name: what the scope around it establishes does not hold of it.

`exists p` always holds, and `missing p` never holds, where `p` is never missing, as the paragraph on an unconditional requirement defines it. `vard check` reports such a line of an event and such a rule of a struct. It reads `p` without what the scope around establishes of the presence of `p` or of a name that `p` extends: with an optional parameter `low`, `exists low` under `when exists low:` gets no report. A test of an enum value stays in force, because it says which fields the value carries ([§4.5](#45-enums)): under `when p == "one":`, `exists p.n` gets the report where the value `one` carries a required field `n`. A `let` name whose expression is one read answers as that read does where the `let` stands, in an event and in a file: with `let wide = pair.width` for a parameter `pair` and a required field `width`, `exists wide` gets the report, also where the line stands under `some(pair in pairs where ...)`. Any other `let` name gets none, whatever its expression reads. A list or a set is never missing, only empty ([§4.4](#44-types)): with a parameter `names: list[text]`, `exists names` always holds, and `count(names) > 0` asks whether the list holds an item. `vard check` reports neither for the variable of a filter, `sum`, `some`, or `all`, nor for a parameter of a definition, which may take a value that is missing. It reports neither in an interface element, which checks no presence ([§8.2](#82-names-inside-an-element)).

### 5.4 Decimals

Numbers are exact base-ten values, and arithmetic on them is exact: `0.1 + 0.2 == 0.3` holds, and `/` gives the exact quotient, also of two `int` values, so `7 / 2` is `3.5`. `round(2.345, 2)` is `2.35`, and `round(-2.345, 2)` is `-2.35`. Nothing rounds implicitly: `round(x, s)` states where rounding happens.

A number given to a field, a default, or a parameter of type `decimal(p, s)` has at most `s` decimal places, and a number given to an `int` has none. A number literal given to `decimal(p, s)` fits its `p - s` integer digits. `vard check` computes a value's decimal places from its parts:

- An integer literal and an `int` value have none; a decimal literal has the places of its value, so `0.950` has 2; a `decimal(p, s)` value has `s`.
- `+`, `-`, `min`, `max`, `??`, and `if` keep the larger count; `*` adds the counts; a set, a list, and a `sum` keep the largest count of their items, and so does a name that `all`, `some`, a filter, a `sum`, or an `all` of `effects:` binds to each item of a collection, or that an element exposes as `item of` a slot, as `n` under `all n in [i, d]:` with `i: int` and `d: decimal(4, 1)` has 1. An empty set or list has none, so `if c then [] else [i, d]` has 1. A `let` and a definition read their names where they stand: `let original = i` keeps the places of the parameter `i` under `all i in [i, d]:`.
- Dividing by a power of ten that is written as a number, as in `x / 100` or `x / 100.0`, adds that many places; any other division has no fixed count, a division by a name that holds `10` or by `0.1` too.
- `round(x, n)` has at most `n`.

A comparison is not limited, and `vard check` does not check the integer digits of a computed value.

Four cases are evaluation errors, not refusals: a division by zero, a value with more than `p - s` integer digits given to a field or parameter of type `decimal(p, s)`, a number beyond 32 bits given to a field or parameter of type `int`, and a text with more than N characters given to a field or parameter of type `text(N)` ([§4.4](#44-types)). A field of the response is such a field: the value that the event computes for it is given to it, whether the response holds the field or not. A number or a text that a line gives as an item of a list or a set field, or of a list or a set parameter of a definition, also inside an item that is itself a list or a set, is given to the type of those items, so the last three cases hold for it too, and a number with more decimal places than that type holds is an evaluation error as well: `vard check` does not compute the decimal places of such an item yet. The definition reads its parameter where its body reads it, so the error counts there, as that of a single argument. A number inside a line that no field and no parameter takes has no limit of size: `4294967296 > n` compares the two numbers. A whole number and a decimal of one value are the same number, so `2 in xs` holds where the list `xs` of decimals holds `2.00`. A requirement needs a value when it applies, and `and` and `or` do not short-circuit: an error in any operand of a requirement that applies is an error. An evaluation error beats every refusal, and the event that needed the value is not recorded.

## 6. Transitions and the frame rule

`before` and `after` are immutable snapshots of the application state. `ensures:` states what an admitted event's resulting state satisfies; all postconditions apply together. A postcondition has the forms of a requirement, `when CONDITION:` and `all x in S [where C]:`, without codes.

Only a defining line lets a state change:

- `after.s == X`, or `X == after.s`, states the whole state.
- `after.s[k] == X`, or `X == after.s[k]`, states one record.
- `missing after.s[k]` removes one record.

A line with the state after the event on both sides, as `after.items[id] == after.kept[id]`, states neither. Every other postcondition, and the condition of each `when` and `all`, reads the state after the event and lets nothing change, so adding a check never weakens a specification. A condition such as `after.products[id].stock > 0` checks the record that the defining lines leave. A value that the host chooses comes through a response field without a value: with `returns:` holding `stock: int`, the lines `stock > 0` and `after.items[id] == before.items[id] with (stock: stock)` let the host choose the stock.

The frame rule keeps everything else unchanged:

- A state that no defining line states stays unchanged. An event without `ensures:` therefore changes no state, and with `returns:` it is a read ([§4.12](#412-responses)). A postcondition that reads `after.s`, where no defining line of the event states `s`, reads the state before the event and holds only where that state already meets it. `vard check` reports such a line as a problem: state the change with a defining line, or read `before.s`.
- When defining lines state a state only through `after.s[k]` and `missing after.s[k]`, an applicable `after.s[k] == X` adds the record `X` when the state before holds none under `k`, and replaces the record when it does. `X` has the key `k`: a line whose record has another key holds for no state. `requires: missing before.s[k]` admits an add only, and `exists before.s[k]` admits an update only. Every record that no applicable line states or removes stays unchanged, no record under another key is added, and a list keeps its order. Two applicable lines that state one key with different records hold for no state. A record stated only under a `when` that does not hold stays unchanged too.
- Once a defining line states the state itself, as `after.products == before.products + {product}` does, it must fully state what remains. A state holds one record under a key, so such a line that states one key with two different records holds for no state. Under a `when`, it states what remains where the `when` holds, and where no such line applies, the state stays unchanged. `after.products == (if C then A else B)` reads as a `when C:` block that states `after.products == A` and a `when not C:` block that states `after.products == B`.

[actions.vard](../examples/shop/actions.vard) uses both forms:

```text
event update_product(id: int, patch: ProductPatch) by staff:
    ...
    ensures:
        after.products[id] == before.products[id] with (patch, updated_at: now)

event delete_product(id: int) by staff:
    ...
    ensures:
        after.products == {p in before.products where p.id != id}
```

A refused attempt preserves the state, and so does an attempt whose admission is an evaluation error. Everything an event's postconditions state is one transition, which commits together; changes that must commit together belong in one event, and the host contract states how it makes the commit atomic.

The check of a transition compares a candidate state after the event, supplied by the host, against the postconditions, the frame, the invariants, the refinements of stored fields, the lines of the structures that stored fields and the response hold ([§4.6](#46-entities-and-structs)), the lines of `transition:` ([§4.8](#48-states-and-invariants)), and the response fields. Its verdict is that the state conforms, a mismatch at each line the state breaks, or an evaluation error, which beats a mismatch. A change that the frame forbids is a mismatch at the declaration of the state. When no defining line of the event states that state, the verdict says so and names the event. For an attempt that is not admitted, it checks that the candidate equals the state before. Invariants are read on the candidate state, whatever the attempt's outcome. The lines of `transition:` are read on an admitted attempt only, and without the lines of a section that the event names with `breaks`. The check reads a supplied state; it never constructs or commits one.

The check of a loaded state reads every invariant, every stored refinement, and every line of a structure that a stored field holds ([§4.6](#46-entities-and-structs)) on a state that the host loads, such as from a seed file. Its outcome is an evaluation error, else the mismatches of broken lines without a code, else the highest-ranked code of a broken line, else that the state is valid. The host loads the state only when it is valid.

None of these checks shows that an event keeps the invariants or the lines of `transition:`: each judges a state that it is given.

## 7. Descriptions and elements

The core of Vard defines the meaning of its own constructs: events, admission, codes, state, presence, and sorts. A `describe NAME:` block declares terms outside the core whose meaning only the host knows: elements, host actions, and host values. A checker verifies each use of a term against its declared types, and runs the rules the description states about its own terms ([§9](#9-rules-of-descriptions)). A model can therefore replace one description, such as the elements of one kind of interface, with another, and keep its data model and events.

### 7.1 Entries of a description

A `describe` block holds, after its `>` lines:

- `element KIND:`, an element with typed slots, followed by its rules;
- `action NAME(params)`, something the host does. An event's `effects:` may name any action ([§4.13](#413-host-values-and-actions)); an interface passes an action one value, so it runs only an action with at most one parameter ([§8.1](#81-writing-elements));
- `host NAME: type` or `host NAME(params): type`, a value the host supplies;
- `rule codes:`, the codes its rules report;
- `on success:` and `on refused [CODE]:`, default reactions to the outcome of an element's event ([§8.5](#85-sending-events));
- `requires:`, the description's own rules ([§9.2](#92-rules-of-a-description));
- `rule "ID":` blocks ([§10.3](#103-rule-ids-and-citations));
- one element of its own, and one under each `host` or `action` entry ([§7.4](#74-an-element-under-a-description-or-an-entry)).

A description's name starts with a capital letter. An entry without slots has no trailing colon.

### 7.2 Elements and slots

From [web_ui.vard](../plugins/webui/src/vard_webui/web_ui.vard):

```vard
describe Tables

element table:
    > Records in rows, with one column per field.
    rows: collection  subject
    columns: list[field]  main
    order: list[order]
    page_size: int?
    on_row: action?
    exposes row: item of rows

element field:
    > One field: an input inside a form, a displayed value elsewhere, under its label.
    of: value  main
    label: label?
    switch: bool  variant
```

- `slot: type` declares a slot. An element must set every slot that is neither `T?` nor `bool`, and `vard check` reports a slot that it leaves unset. `T?` marks a slot that an element may leave unset, and a `bool` slot that a line does not set is false. An empty list, `[]`, sets a list slot. A description's rules can require a `T?` slot ([§9](#9-rules-of-descriptions)).
- `main` marks the slot that takes a value written without its slot name.
- `subject` after a slot or an exposed name marks what the element's bare names read ([§8.2](#82-names-inside-an-element)). An element marks at most one.
- `reference` after a slot that holds elements marks a slot that names an element shown elsewhere, as `to: page  reference` does for the page a link opens.
- `variant` after a slot of type `bool` marks a slot that chooses a form of its element, as `switch: bool  variant` does for a field that is an on-off switch. An element states a marked slot as `true` or `false` ([§8.1](#81-writing-elements)), so the source alone says which form each element has. A `bool` slot without the mark holds a value, as `collapsed: bool` does for a section. Only a slot whose type is written `bool` takes the mark: `vard check` reports the mark after any other type, also after `bool?` and after a declared type whose definition is `bool`.
- `exposes name: type` declares a name that the element makes visible to the lines inside it. `exposes` may give a quoted description in place of a type, for a value that no type names.

A slot type is one of:

| Slot type | Holds |
|---|---|
| `text`, `int`, `bool` | A value of that type. |
| `value` | Any value. |
| `condition` | A condition, evaluated while the interface runs. |
| `data_ref` | The name of a field of the subject. |
| `collection` | A set or list. |
| `input` | An input of the model. |
| `event`, `action` | An event the element sends, or an action it runs. |
| `label` | A display label ([§8.4](#84-labels)). |
| `order` | One sort key ([§8.3](#83-field-lists-and-sort-keys)). |
| `element` | Any element. |
| a term of the description, or a model type | That term or a value of that type. |
| `list[T]`, `T?`, `A or B` | A list, an optional value, or either type. |
| `partial T` | A patch of T. |
| `name[T]`, `name` | A name for a value of type T, or of unknown type. |
| `item of SLOT` | One item of the collection that slot SLOT of the same element holds. |

A `name[T]` slot declares a name: later lines of the enclosing element read it, and lines outside read it qualified by the declared element's name, as `OfferPicker.offer` does in [ui.vard](../examples/shop/ui.vard).

No element takes the name of a core slot type, or the names `element`, `action`, `host`, `on`, `rule`, `requires`, `given`, or `let`. No slot takes the name of a word that starts an expression, such as `exists`, `missing`, or `if`, or the name `refused`, `requires`, or `let`, and no action or host value takes the name `let`.

### 7.3 Specialization

`describe NAME as PARENT from "FILE"` refines PARENT: the child takes PARENT's terms and prose, adds its own, and removes nothing. A description declares no term its base has. `element NAME as BASE.NAME:` specializes an inherited element instead. From [admin_ui.vard](../examples/shop/admin_ui.vard):

```text
describe AdminUI as WebUI from "webui/web_ui.vard"

element page as WebUI.page:
    > An editable page opens in view mode, and any staff member can switch it to edit mode.
    editable: bool
    exposes editing: bool
```

A specialization keeps every slot, exposed name, `main`, `subject`, and instruction of the element. It may add `>` lines, exposed names, and slots that are optional or of type `bool`, and may mark a `bool` slot that it adds `variant`; it cannot remove a slot or change a slot's type, `main`, `subject`, or `variant`. A child keeps every obligation of its base and may add more. Because a child adds only optional or `bool` slots, an element that sets every slot its base requires also sets every slot the child requires; the child's rules may still reject the model ([§9.1](#91-rules-of-an-element)). BASE is the description's base, or a description that the file imports by name.

Where the child is in scope, the element's name denotes the specialization. A slot of an element kind holds that element or a specialization of it. Two descriptions that each declare an element of one name declare two kinds.

A child's default reaction replaces its base's reaction with the same outcome and code; the base's other reactions still apply. [§8.5](#85-sending-events) says which default reactions an element takes.

### 7.4 An element under a description or an entry

A description, and an entry `host` or `action` of one, may hold one element. The element says something about its holder that only the host reads, such as how the host answers a host function. The core gives it no meaning.

```vard
describe Served

describe Sources:
    element system for describe:
        > The system that serves every term of a description.
        known_as: text  main

    element pair:
        title: text
        of: value  main

    element lookup for host:
        > How the host answers a host function.
        endpoint: text
        passes: list[pair]?

    element request for action:
        > How the host performs an action.
        endpoint: text
        passes: list[pair]?

describe Warehouse:
    > What the host reads from the warehouse system, and what it asks that system to do.
    system: "warehouse"

    host in_stock(sku: text, amount: int): bool
        > True when the warehouse holds this amount of the item.
        lookup:
            endpoint: "stock.available"
            passes:
                "sku": sku
                "atLeast": amount

    action reserve(sku: text, amount: int)
        request:
            endpoint: "stock.reserve"
            passes:
                "sku": sku
                "hold.amount": amount
```

- `for describe`, `for host`, or `for action` after a kind's name says where an element of the kind stands: under a description, under a `host` entry, or under an `action` entry. An element of such a kind stands nowhere else: `vard check` reports one at the top of a file, inside another element, or in a slot. A kind without these words has no place under a description or an entry, and `vard check` reports an element of one kind in the place of another.
- The element is written as a line inside an element writes one without a name ([§8.1](#81-writing-elements)): its kind, then a colon with its main value or with a block of lines. It follows the `>` lines of its holder. In the block of a description, a line that starts with none of the words of an entry ([§7.1](#71-entries-of-a-description)) is the description's element.
- A description holds at most one element, and so does an entry. The kinds that a model declares for one place are therefore alternatives.
- The lines of an element under an entry, and of each element inside it, read the entry's parameters by name, beside the names of the model ([§8.2](#82-names-inside-an-element)). An element under a description, or under a host value without parameters, reads the names of the model. A parameter of an entry that holds an element does not reuse the name of a top-level `let`, and neither does a `let` name of the element, as no local name does.
- The element is checked as any element is: each slot's value against the slot's type, a required slot that it leaves unset, and the rules of its kind ([§9.1](#91-rules-of-an-element)). A description's rule `all e: KIND:` ranges over these elements too ([§9.2](#92-rules-of-a-description)). A file that imports a term brings the term's element, and a file that imports a description brings the description's element and the element of each of its entries ([§10.5](#105-specification-and-requirements)), so the rules run for these elements in that file too. The element takes `when` and `let` as any element does. The core gives them no meaning here, and a host that serves a term always refuses them.
- A specialization stands where its base stands, and states no place of its own.
- Only the declaration of a description or of an entry holds its element. A file declares no name that its chain has ([§10.1](#101-chains)), so a file that refines a model gives no element to a description or to a term of the model.
- The first description of a file, which has no colon, takes no element. A term of it, which stands at the top of the file, takes one as any entry does.
- These elements are no elements of an interface ([§8](#8-interfaces)): `vard cases` and `vard graph` do not list them ([cli.md](cli.md#vard-cases)). A line of such an element that writes an id and its text keeps the text as its own value, and gives the id no text ([§4.14](#414-display-labels)): an interface reads none from it, and it takes no part in the rule that an id has at most one text.
- A name that such an element reads brings nothing into a specification ([§10.5](#105-specification-and-requirements)): a state that only the element names is not in the snapshot or the frame of an event that reads the term.

## 8. Interfaces

An interface is written with the elements of a description. [ui.vard](../examples/shop/ui.vard) writes the shop's staff screens with the elements of `AdminUI`.

### 8.1 Writing elements

`KIND NAME(params) "Title":` declares an element, with the parameters and the title optional. A line inside an element may write an element without a name, as `section "Supplier":` does. Its block takes its `>` lines first, then may take `let` lines or a `let:` block. Then each line is `slot: value`, or an item of the main slot. `when CONDITION` at the end of a line keeps the line only while the condition holds.

```text
page ProductsPage:
    path: "/products"
    title: "Products"
    links: "add a product", to NewProductPage
    ProductsTable

table ProductsTable:
    rows: products
    columns:
        name
        status
        price
        stock, label stock_short "In stock"
    search: name, placeholder "Search products…", max_length 200
    order: [created_at desc, id desc]
    page_size: 20
    on_row: open ProductPage(row.id)
```

- A line in a slot that holds elements writes one element: `field stock` writes a `field`, and `ProductsTable` places a declared one. When the slot holds elements of one kind, a line may leave out the kind, so `name` in the `columns:` block above is `field name`. A kind whose main slot holds elements of the kind itself, as `of: value or list[argument]  main` of an element `argument` does, reads a value in that slot as an `argument` inside it. `vard check` reports the value when it would be the main value of that inner element as well, because the reading would have no end. A quoted text that the inner element takes as its title is no such value. A line that places a declared element holds only its name, its arguments, and `when`.
- A short element fits on one line: its main value after the kind or after the block's colon, then `slot value` items after commas, as in `section "Supplier": field supplier_name`. A comma outside brackets always starts a slot item of the element before it.
- A list value is written in brackets, `[stock, note]`, or as a block, one item per line. One value without brackets is a list of one. A slot of type `collection` or `value` holds one value, so a list in brackets there is that one value.
- A quoted text after the kind fills the element's `title` slot.
- A name alone on a line is never a slot: it places an element or gives an item of the main slot. On a line of its own, a `bool` or `condition` slot is written with its value, as `editable: true` on a page. After a comma, such a slot written by its name alone holds, as `switch` does in `field product.featured, switch`.
- A slot marked `variant` ([§7.2](#72-elements-and-slots)) takes the word `true` or `false`, or stands by its name alone after a comma. `vard check` reports any other value, such as `dialog: creating`, and reports `when` on the slot's line. `when` on the line of an element keeps or drops the element, so an element under `when` still states its marked slots.
- In a slot item after a comma, and after an action's name, the value may stand in parentheses, as in `label (if creating then A else B)`. Parentheses there hold one value: a second value or a named argument is an error. A slot item `slot(value)` means what the line `slot: value` means, so `order([created_at desc])` sets the sort keys as `order: [created_at desc]` does.
- A slot whose type is a described element takes that element's slots without its kind, as `confirm:` does on a button.

Where an import binds a description's name ([§10.2](#102-imports)), a kind is written qualified: `AdminUI.page OrderPage(id: int):` and `AdminUI.field o.amount`.

A declared element that a line places in a slot is inside the element that holds the line. An element that a `reference` slot or an action's argument names, as in `open ProductPage(row.id)`, is shown elsewhere and is not inside it.

### 8.2 Names inside an element

A line reads the element's parameters, the element's `let` names, the names that the element and every enclosing element expose, the names that earlier lines declare with a `name[T]` slot, and the names of the model. A `let` there does not reuse a name in scope. A `let` name of an element reads another wherever their lines stand, as long as no name depends on itself ([§2.6](#26-definitions)).

A bare name that names nothing in scope reads a field of the subject of the nearest enclosing element that marks one. The subject of a collection is each of its items. `WebUI` marks a table's rows, a form's draft, and a view's `of`, so `columns: [name, status]` in a table of products names `Product.name` and `Product.status`.

Every name in scope except the names of the model comes before a field of the subject, because the element's declaration shows it. The shop's `ProductOrdersTable(product: Product, ...)` lists orders, whose field `product` has the parameter's name, and its lines read the parameter. A bare name that names both a name of the model, its own or imported, and a field of the subject is an error. Write a path to the field, such as `row.name` in a table, or rename one of the two, so that a new declaration or a new field does not change what a line reads.

A checker verifies the sorts of slot values and the arguments of the events, actions, and declared elements that a line names, but not presence: an element does not send an event while an argument for a required parameter is missing.

### 8.3 Field lists and sort keys

A value of type `list[data_ref]` holds field names, `every field of INPUT`, and `TYPE fields of INPUT`, as in `[fx_rate, every field of Overrides]` and `decimal fields of TermsInput`. Several types join with `and`: `text and decimal fields of ProductPatch`. INPUT names an input whose fields the subject holds.

An `order` value is one sort key: a field name, ascending, or followed by `desc`. A slot of type `list[order]` takes several, the first deciding first. Each field must have an ordered sort: a number, a date, a timestamp, a text, or an enum.

### 8.4 Labels

An element's label is its `label` slot. A value of type `label` reads as a label, not an expression: an id, an id followed by its text, a text alone, or `if C then LABEL else LABEL`. A bare name there is an id, never a field of the subject. A qualified id names what it qualifies: `Product.name` a field, `TaxMode.exclusive` an enum value, and `OfferPicker.offer` a declared name. An expression writes the value itself as text, as `"exclusive"`, so `tax_mode == TaxMode.exclusive` is an error that says so. `CODE.message` is a code's label. A dotted name whose first name is a value in scope, such as `refusal.message`, reads that value.

A text alone may hold insertions, as `notify "Operations {awaiting} await their outcome"`. A text with insertions has no id, also as the whole value of the `label` slot. The text that follows an id holds no insertion.

A text or a label that an interface shows writes each inserted value: a text as it is, a whole number in digits, a record of an entity with one identity field as the value of that field, and a list or a set as its items, with a comma and a space between them. A set states no order of its items. So the text above shows `Operations 12, 15 await their outcome` where `awaiting` holds the operations 12 and 15. `vard check` does not limit the type of an inserted value, and this reference does not state how a value of another type shows.

A line's own id is the id of the field or top-level `let` that its main value names. A text alone keeps the line's own id only as the whole value of the `label` slot; elsewhere it has no id. A line without a label uses its own id.

### 8.5 Sending events

A `sends` slot names the one event an element sends, with its arguments; an `if` may choose between two. Changes that must commit together belong in one event ([§6](#6-transitions-and-the-frame-rule)). A sequence of events that commit separately is stated in a `>` line, as the shop's `TermsTab` states the second event it sends. These core constructs tie elements to the rules:

- `on success:` holds the actions that run after the event succeeds. Its lines read the event's response fields, as `open ProductPage(new_id)` does.
- `on refused CODE(names):` holds the actions that run when CODE is the reported code. Its names bind the code's arguments by position, one name for each parameter, and take the parameters' types. A `requires` line gives their values where it fails ([§4.11](#411-events)). `on refused CODE:` binds none. A bare `on refused:` runs for every code that no CODE clause of the element handles.
- Inside `on refused`, `refusal.code` is the reported code and `refusal.message` its label, and `resend with (NAME: value, ...)` sends the refused event again with the named arguments changed.

A reaction is one action, a list of actions in brackets, or a block with one action per line; they run in order.

An element takes the default reactions of the description through which its file reads the element's kind ([§7.1](#71-entries-of-a-description)). A clause of the element comes first: a default reaction runs only for an outcome that no clause of the element handles, and for a refusal, only for a code that no clause of the element handles. `AdminUI` declares `on refused: notify refusal.message`, and [ui.vard](../examples/shop/ui.vard) imports its kinds from [admin_ui.vard](../examples/shop/admin_ui.vard). So each of its elements shows the message of a refusal that no clause of the element handles. This holds also for a `button`, which `AdminUI` takes from `WebUI` unchanged.

```text
form NewProductForm:
    let offer = OfferPicker.offer
    input: ProductPatch
    OfferPicker
    field stock
    field note
    submit: "Add product"
    enabled: exists offer
    sends: create_product(offer, draft, acknowledge_duplicate: false)
    on refused duplicate_name(existing):
        ask:
            title: "A product with this name already exists"
            accept: "Add anyway"
            on_accept: resend with (acknowledge_duplicate: true)
    on success: [notify "Product added", open ProductPage(new_id)]
```

An event can report the codes of its `requires` lines, of the refinements of its parameters and of the fields their types keep, of the rules of a struct parameter, and the model's default-deny code. `vard check` rejects a CODE clause that no event of the element can report, and names that do not match the code's parameters one for one.

### 8.6 Conditions on attempts

These conditions evaluate a hypothetical attempt by the current actor against the current state, and record nothing:

- `actor may EVENT` holds when the event's `by` and each of its constraints that reads only `actor` admit the current actor. It judges the actor alone, so the event takes no arguments here. [ui.vard](../examples/shop/ui.vard) shows a danger zone only `when editing and actor may delete_product`.
- `EVENT(arguments) admitted` holds when that attempt would be admitted.
- `EVENT(arguments) contributes CODE` holds when that attempt would fail a line with CODE, whichever code it would report.

`EVENT(arguments) admitted` and `EVENT(arguments) contributes CODE` judge an attempt for an interface, and a line of an event or of a state, or a refinement, does not use them: `vard check` refuses them there, and in a top-level `let` that such a line reads, where no rule says which state the attempt is judged against. An event's lines may read `actor may EVENT`, except where the constraints of EVENT that read only `actor` ask `actor may` of the event of the line, directly, through a `let`, or through the constraints of other events, as `not (actor may e1)` in `e1`: such a condition would hold only where it does not, and `vard check` refuses it.

[ui.vard](../examples/shop/ui.vard) disables the tax-mode editor while the attempt with the other tax mode contributes `tax_mode_frozen`:

```text
form TermsTab(product: Product):
    let switched = TermsInput(tax_mode: if product.tax_mode == "exclusive" then "inclusive" else "exclusive")
    ...
        field tax_mode:
            disabled: update_terms(product.id, switched) contributes tax_mode_frozen
```

In a comma item, an attempt condition stands in parentheses after its slot ([§8.1](#81-writing-elements)), as in `field status, disabled(update_order(id, draft) contributes missing)`.

`refused CODE` keeps one meaning: CODE is the reported code, as in `on refused CODE` and in a scenario's `refused CODE if CHANGE`.

## 9. Rules of descriptions

A description may state rules about its own terms. `vard check` reads them over standard facts about the model's elements and events, when the model's other checks find no problem.

### 9.1 Rules of an element

An element's rules follow its slots as `requires:`, with the grammar of an event's `requires:`. Every element of that kind, specializations included, must satisfy them. From [web_ui.vard](../plugins/webui/src/vard_webui/web_ui.vard):

```text
element form:
    ...
    clear_when_empty: list[data_ref]?
    skip_when_empty: list[data_ref]?
    requires:
        all f in clear_when_empty:
            f not in skip_when_empty
        else both_empty_behaviors
```

A false line reports its CODE at the element's line, and the failing item of an `all` is the finding's witness. A specialization satisfies its base's rules too, and may add rules.

### 9.2 Rules of a description

A description's own rules are a `requires:` section of the description. They range over the whole model. From [web_ui.vard](../plugins/webui/src/vard_webui/web_ui.vard):

```text
requires:
    all p: page:
        not some(q: page where q != p and q.path == p.path)
    else duplicate_path
```

`all p: KIND:` holds for every element of KIND in the model, in any file and at any depth, specializations included; a false line reports at the failing element's line. Any other line holds for the model as a whole and reports at the line of the `describe`. A description's rules run once; a description based on it does not run them again.

### 9.3 What a rule reads

- A rule reads the slots of its element by name, and `e.SLOT` reads a slot of an element that `all` or `some` binds.
- `some(e: KIND where C)` and `all e: KIND:` range over the elements of KIND inside the rule's element at any depth: written on its lines, or a declared element that one of its lines places, with everything inside that. An element that a `reference` slot or an action's argument names is not inside it.
- A `data_ref` slot, and a `value` slot whose value names a field, as `field stock` does, hold that field. A `list[data_ref]` slot holds fields, and an unset list is empty.
- `exists s` and `missing s` test whether a slot that holds one value is set; `nonempty s` tests whether a list slot holds an item.
- `==` and `!=` compare two fields, two texts, or two elements the rule binds. Two elements are equal when they are one element, so a declared element placed twice is one. A rule compares no field with a text or an element. `==` with an unset slot is false. `!=` with a `T?` slot needs the slot guarded, as `exists s and s != x`, `missing s or s != x`, `when exists s:`, or `where exists s`, because it would be false for an unset slot too.
- A text compares as written, with each insertion emptied: `"/products/{id}"` equals `"/products/{productId}"`.
- A slot written `if C then F else G` holds F or G; the condition holds when some choice makes it hold.
- `a in s` and `a not in s` test a field against a slot of fields. `and`, `or`, and `not` combine conditions.

A rule reads source facts, the model as written, not the values an application holds when it runs: it evaluates no `when` and no condition slot, so a field under `when editing` counts as written. A requirement that depends on a runtime condition is an instruction in `>` lines. A rule cannot read an exposed name or a value's fields.

### 9.4 Rule codes

A description declares the codes of its rules once in `rule codes:`, one per line as `NAME` or `NAME, label "message"`:

```text
rule codes:
    both_empty_behaviors, label "A field is in both clear_when_empty and skip_when_empty"
    duplicate_path, label "Two pages have the same path"
```

A rule code has no form and takes no arguments, because a finding is no outcome of an attempt. A rule reports a code of its own description or of a base, and a description declares no code of its base. A rule that must name the failing element writes `all e: KIND: not C` rather than `not some(e: KIND where C)`. `vard check` reports each finding at the element's line, with the description, the code, the witness, and the message.

### 9.5 Rules over events

A description's own rules may range over the events of the model with `all e: event`. Such a rule states what no event of any file may do, which a scenario of one event cannot. From a wiki's root:

```text
rule codes:
    write_outside_committer
    log_regenerated

requires:
    all e: event where Vault.write_section in e.effects:
        e.actor == "committer"
    else write_outside_committer
    all e: event where Vault.log in e.states:
        e == Vault.record_run
    else log_regenerated
```

`all e: event [where C]: ... else CODE` holds for every event that the chains of the files whose specification brings the description declare. An event that such a file imports or reads from another file stays out: the check of the file that declares it, and a check of the project, which reads every listed file, cover it. It stands in a description's own `requires:`, outside any other `all`. A false line reports CODE at the line of the event. Its conditions read four facts of the event, which come from its declaration as written:

- `e.actor == "ACTOR"` and `e.actor != "ACTOR"` test the actor that the event names after `by`.
- `X in e.effects` and `X not in e.effects` test whether the event's `effects:` names the action X, under any `when` and inside any `all`.
- `X in e.states` and `X not in e.states` test whether a defining line of the event states the state X ([§6](#6-transitions-and-the-frame-rule)), whole, by one record, or by the removal of one. `nonempty e.states` tests whether a defining line states any state.
- `e == EVENT` and `e != EVENT` test whether the event is the event that EVENT names. Inside the rule, `e` is the bound event, never a declaration of that name.

`and`, `or`, and `not` combine them. A rule over events evaluates no condition of the event and reads no state that it only reads. An action, a state, or an event is one declaration, so two of one name in two files are two.

A rule names what the file of its description sees ([§10.2](#102-imports)). A rule of a root of the project may also name `D.NAME`, a name of any file that `[project]` lists, qualified by that file's first description, as `Vault.write_section` names `write_section` of the file whose first description is `Vault`. A root cannot import from a file that refines it, so this is the one place where it reads such a name. Only a check of the project reads every listed file: a check of one file runs no rule of a root that names another file this way, and lists it under `rules for a project check` ([cli.md](cli.md#vard-check)). A name that the project's files do not declare is a problem of the project check.

## 10. Files, imports, and projects

A name enters a file in one of four ways. The table says how the name reads in the file and which obligations come with it, and the sections below give the details.

| The name | How it reads in the file | Obligations that come with it |
|---|---|---|
| Declared in the file, at the top or in a `describe NAME:` block | Bare: `today` ([§4.13](#413-host-values-and-actions)) | Everything the file states |
| An imported term | Bare: `page` ([§10.2](#102-imports)) | What is written under its declaration; for a term of a description, such as an element, also what that description states ([§10.5](#105-specification-and-requirements)) |
| An imported description | Its name binds, and what it holds reads qualified: `AdminUI.page`; for a file's first description, every name of its file | What the description states, even when the file never writes its name ([§10.5](#105-specification-and-requirements)) |
| A parent through `as` | Bare, with the names of the parent's own chain ([§10.1](#101-chains)) | Everything the parent owes |

### 10.1 Chains

`describe NAME as PARENT from "FILE"` makes a file a child of PARENT, the description of that name in FILE. A specification is progressive: it may start as prose, as [app.vard](../examples/shop/app.vard) does, and each child makes it more formal. A description has one parent, so the walk to the top, the file's chain, is unique. Only a file's first description may write `as`.

Only `from` after `as` names PARENT's file. An import of a description binds its name, as any import does ([§10.2](#102-imports)), and makes it no parent; importing PARENT as well is an error. `as` opens PARENT's names in the file unqualified, with those of PARENT's own chain: every name of its file when PARENT is that file's first description, and otherwise the terms of PARENT alone. A file must not declare a name that its chain has, except a specialization.

### 10.2 Imports

`from "FILE" import A, B` adds those names to the file, and nothing else. An imported name that the file never writes is an error, except a description's name: importing a description binds what it states, so a file may import a file of prose alone.

- Importing a description binds its name, so what it holds reads qualified: `AdminUI.page`. For a file's first description, every name of its file reads qualified this way.
- A name is visible only in a file that declares it, imports it, or refines a description that holds it. An import does not pass a name on. The one exception is a rule over events of a root of the project, which reads the names of every listed file in a check of the project ([§9.5](#95-rules-over-events)).
- A name that two imports both supply is an error; import each description and read the name qualified instead.
- A name written in a declaration resolves in the file that declares it, so an imported entity's field types keep their meaning wherever it is used.
- An import cycle is an error, with one exception: two files may import each other's declared elements ([§8](#8-interfaces)), as a list that opens a page and the page that names the list. A cycle that brings any other name stays an error: a description, also as a parent, a kind of element, a type, a state, a top-level `let`, an event, or a rule. A name that the imported file gives a declared element and also one of these brings that one too, so it stays an error. So does a file that imports from itself.
- A path is relative to the importing file, unless its first part names a source ([§10.4](#104-vardtoml)).

Choose `as` when a file's rules bind the importing file whole, and an import when the file needs some names.

### 10.3 Rule IDs and citations

`rule "ID":` names a requirement in prose, so that a citation in another file can name it. It stands under its description and holds `>` lines:

```vard
describe Store
    > A store.

    rule "STORE-STOCK":
        > Stock never goes below zero.
```

- An ID names one rule of a specification, so a second declaration of it is an error.
- An event cites a rule with `rule "ID"` on its first body line. The citation must name a rule of the specification of the event's file. A refusal from the event's own lines reports the cited ID; a refusal from default deny or from a type's rules does not.
- `from "FILE" import rule "ID"` brings one rule, without the description's other text, as in `from "policy.vard" import Policy, rule "POL-RETAIN"`. The rule then counts as a rule of the importing file's specification.

Nothing runs a `rule "ID":` block: it is prose with a stable name, unlike the `requires:` rules of [§9](#9-rules-of-descriptions).

### 10.4 vard.toml

The nearest `vard.toml` above the file that a command reads configures the project. It takes only the sections `[sources]`, `[project]`, `[drive]`, and `[plugins]`.

`[sources]` names folders, relative to `vard.toml`, that import paths may start with, so that the location of another checkout stands in one place:

```toml
[sources]
ui = "../ui-terms"
```

With that table, `from "ui/admin_ui.vard" import AdminUI` reads `../ui-terms/admin_ui.vard`. A path that starts with `.` or `..` is always relative, and so is one whose first part names no source. A path whose first part names a source never falls back to a local file; when a file exists at both readings, the import is an error, and `./ui/admin_ui.vard` selects the local file. `--source NAME=PATH` on a command gives another folder for one run.

A plugin that `[plugins]` names may give a source of the plugin's name: the folder of the `.vard` files that the plugin's package holds ([plugins.md](plugins.md#giving-a-source)). `from "webui/web_ui.vard" import page` reads `web_ui.vard` of the plugin `webui`, and [admin_ui.vard](../examples/shop/admin_ui.vard) names its parent so. A source that `[sources]` names and a named plugin gives too is a problem at `vard.toml`, and `--source` replaces a plugin's folder as it replaces a folder of `[sources]`.

A file is external when it lies in a source or outside the project: outside the folder of `vard.toml`, or, without a `vard.toml`, outside the git repository of the file that the command reads. An external file binds as any other. `vard requirements` marks it `external` with the revision of its repository, or `no git revision`. Vard neither fetches a source nor pins its revision.

`[project]` names the notation that the project's files are written in, the project's root files, and, as path patterns, its files; `**` crosses folders:

```toml
[project]
notation = 1
roots = ["spec/app.vard"]
files = ["spec/**/*.vard"]
```

`notation`, `roots`, a list of at least one path, and `files`, a list of at least one pattern, are required, and `[project]` takes no other key. A root is the top of a specification. Most projects have one. A project names more than one when its files stand on more than one specification, as the screens of one application that send the events of two policies: each root is the top of a chain of its own. The notation number names a state of the language: a change of Vard raises it when the change makes a valid file invalid or changes what a valid file means. [The list of changes](../src/vard/notation.md) gives each number a section: what changed, and how to rewrite a file. Every command that reads a file under the project's `vard.toml`, a model's file or a contract's Markdown file, compares the two numbers. Equal numbers say nothing. A project without `notation`, or with a lower number, is one problem, at `vard.toml`, that prints the sections after the project's number. A higher number says that this Vard is older than the project's notation. The number is no compatibility: Vard reads only the notation it names, and the number buys a message that names the cause when a project and Vard part. A `vard.toml` without `[project]`, and a file with no `vard.toml` above it, need no number.

`vard check`, `vard scenarios`, and `vard drive` without a file, and `vard cases` and `vard graph`, read this list ([cli.md](cli.md#vard-check)). Each listed file must reach one of the roots through `as`, or be printed by `vard requirements` for one of them; a check reports any other listed file, a root that has a parent, a missing root, and a pattern that finds no `.vard` file. When no listed file has a problem, the rules of descriptions run over the listed files as one model: a description's rule ranges over the elements and events of the files whose specification brings it, and a rule of a root reads the names of every listed file ([§9.5](#95-rules-over-events)).

`[drive]` names what `vard drive` runs the project's implementation with: the state map, or in its place the project's command that reads the state, the project's command that loads a state, its command that sends an attempt, its command that performs a case of the interface, if it has one, the SQLite file that holds the state, if one does, and the implementation's text for a refusal code ([cli.md](cli.md#vard-drive)). `vard drive` checks the table, and no other command reads it.

`[plugins]` names the plugins that the project turns on. A plugin is an installed package that adds a generator to Vard, a source, or both ([plugins.md](plugins.md), [generators.md](generators.md)). `vard generate` runs the generator of a plugin that this table names ([cli.md](cli.md#vard-generate)), and an import reaches the source of one by the plugin's name. Each plugin has a table of its own, which holds the plugin's settings and may be empty; a plugin with a generator says which settings it takes, and it checks them when its generator runs:

```toml
[plugins.tables]
model = "spec/app.vard"
out = "db/schema.sql"
```

A path of a plugin's settings is relative to the folder of `vard.toml`. No other command loads a plugin's code. A plugin's table changes how a file checks in one way: it adds the plugin's source, if the plugin gives one.

### 10.5 Specification and requirements

The specification of a file is its chain, each name that a file of the chain imports, and what those names bring: what is written under each declaration, and for a description or a described term, what the description's file imports, followed in the same way. A child owes what its parent owes. Nothing else of a loaded file counts: its other states are not in the snapshot or the frame, its codes do not rank, and its description's rules do not run.

A file's requirements are its specification printed as the source writes it, with each declaration that a type of a printed declaration names, however far those types lead. `vard requirements FILE` prints them, so that an agent reads everything a file must meet before it implements or refines it ([cli.md](cli.md#vard-requirements)).

The rules of a description run when the specification brings it: when the description is on the chain, or when a file of the specification names it or one of its terms.

### 10.6 Planned declarations

A specification may state what the implementation does not do yet. `planned "ITEM"` under a declaration says that the implementation does not meet the declaration yet, and names the roadmap item that will build it. ITEM is a text that is not empty, on the line of the mark. Vard reads no roadmap, so it checks nothing else of the text.

```vard
describe Store
    > A store.

    rule "STORE-ARCHIVED-NAME":
        planned "ROAD-12"
        > `add_product` will refuse a name that an archived product has.

codes:
    not_permitted  blocked

contract store
    actors: staff
    default deny: not_permitted
    events: add_product, archive_product

entity Product:
    id: int identity
    name: text
    archived: bool = false
        planned "ROAD-12"
        > An archived product is not sold.

state products: set[Product]

event add_product(name: text) by staff:
    returns:
        new_id: int
    ensures:
        after.products == before.products + {Product(id: new_id, name: name)}

event archive_product(id: int) by staff:
    planned "ROAD-12"
    > Takes the product out of the sale.
    requires:
        exists before.products[id]  else not_permitted
    ensures:
        after.products[id] == before.products[id] with (archived: true)
```

The mark is the first line under its declaration, before an event's `rule "ID"` line and before the `>` lines. These declarations take it:

- the first description of a file, written `describe NAME` without a colon;
- a `type`, an `enum`, an `entity`, a `struct`, a `state`, an `input`, and a top-level `let`;
- a field of an entity;
- an event;
- a declared element ([§8](#8-interfaces));
- a `rule "ID":` block.

No other line takes the mark: not a code, an enum's value, a field of a struct, a group of fields, an entry of a description, `describe NAME:` with a colon, a line inside an element, a scenario, a `given` line, a journey, or an import. A contract takes none. `planned` stays a name everywhere else: a field or an enum's value may have the name, because a colon or the end of the line follows it there. One line gives way: the first line under a declared element is the mark when it starts with `planned`, and a line of an element that reads `planned "TEXT"` and nothing more is a mark out of its place wherever it stands.

A mark covers its declaration and what stands under it. The mark of an entity covers its fields, and the mark of a file's description covers every declaration of the file that takes a mark. A mark may stand under a mark when it names another item, and the nearest mark then names the item of its declaration: a file of `ROAD-07` may hold an event of `ROAD-09`. A mark that repeats the item of the mark that covers its declaration is a problem.

**The built model.** The model without the declarations that a mark covers is the built model: what the implementation meets today. With a marked declaration go each scenario whose attempt names a marked event, the name of a marked event in `events:` of a contract's header, and the name of a marked declaration or of a marked rule in an import. The journeys go too: a journey takes no mark, and it may take a step that is planned ([§12](#12-journeys)). A file that then holds no scenario of an event loses its `given` lines outside the declarations too, which state the state of its scenarios and of its journeys alone ([§11](#11-scenarios)).

`vard drive` runs a journey with a check against the implementation ([§12.3](#123-a-journey-that-runs)). For that run alone, the built model keeps each such journey that checks there, with the `given` lines outside the declarations of its file. A journey that reads a declaration that a mark covers, in a line of its own or in one of those `given` lines, does not check there: it stays out, and `vard drive` does not run it.

The built model must check by itself. `vard check` checks the whole model, and then, when it finds no problem there, the built model. A problem of the built model starts with `this line is not planned, and without the planned declarations:`. So a declaration without a mark reads nothing that a mark covers:

- an event without a mark reads no marked field or state, and takes no marked input;
- a state without a mark holds no marked entity, and an input without a mark projects none;
- an element without a mark sends no marked event;
- an event without a mark cites no marked rule;
- a scenario of an event without a mark states no marked state, and neither does a `given` line outside the scenarios of a file that holds such a scenario.

A marked declaration may read any other declaration, marked or not, of any item. Vard knows no order of the items. The rules of descriptions ([§9](#9-rules-of-descriptions)) run over the whole model, and not over the built model.

Three consequences follow from the list of declarations that take the mark:

- A line without a mark that builds a record states no marked field. Such a line checks in both models only when the marked field has a default or an optional type, as `archived` above has.
- An entity without a mark keeps a field without a mark. When each of its fields is planned, the mark stands under the entity.
- A code, a host value, an action, and an element kind of a description take no mark, so the types that they write name no marked declaration.
- A file that holds only what one item will build marks its description, and needs no other mark.

**A change of a built declaration.** A mark covers a whole declaration, so a declaration without a mark states only what the implementation does today. A requirement that will change such a declaration, as a new refusal of a built event or a new line of a built page, is a `rule "ID":` block with the mark. Its `>` lines state what the declaration will do, as `STORE-ARCHIVED-NAME` does above. The change that builds the item states the requirement in the declaration and removes the block.

**What the commands do.** Each command reads the model that its work needs:

- `vard check` lists the marks of the files that it reads, and `vard requirements` prints a mark with its declaration ([cli.md](cli.md#vard-check)).
- `vard scenarios`, `vard graph`, and `vard generate` read the whole model, as for a file without a mark: `vard scenarios` runs the scenarios of a planned event and a journey with a step of one, and `vard generate` gives a generator a planned declaration as any other.
- `vard drive` runs a scenario of an event without a mark on the built model, so the implementation needs no planned state, field, or event. It runs a scenario of a planned event on the model of its item, the built model with what the marks of that item cover. A line of such a scenario that fails or cannot be checked is `planned` and passes the run, and one that passes fails the run. It runs a journey with a check on the built model, and gives a journey that reads a planned declaration the status `planned` without running it ([cli.md, Planned events](cli.md#planned-events)).
- `vard cases` and `vard drive --cases` read the built model: a planned element is no element of the plan, and a planned event has no case. `vard drive --cases` runs a journey with a check as `vard drive` does, and a planned element performs no step of it.
- `vard journeys` reads the whole model, and says which elements and which steps a mark covers.
- `vard snapshot` and `vard compare` read the built model: a state map gives no query of a planned state and no column of a planned field, and a table or a schema has none ([cli.md](cli.md#vard-snapshot)).
- `vard decide` and `vard verify` read a snapshot of an event of the built model against the built model, and one of a planned event against the model of its item. `vard decide --state` decides a state of the built model ([cli.md](cli.md#vard-decide)).

**A mark that outlives its item.** The change that builds a declaration removes its mark. `vard drive` tells when a planned event is built and still marked: a line of its scenarios passes. Nothing tells it of a planned entity, field, state, element, or rule: the list of `vard check` shows the marks that remain.

## 11. Scenarios

A `scenario` declaration in a `.vard` file states one correct case of an event, then one line for each deviation from it. A scenario adds no obligation: a passing scenario is a special case of the rules it exercises. A scenario usually stands in a file of its own, a child through `as` of the file it exercises, with top-level `let` lines that name its records:

```vard
describe ShopActionScenarios as ShopActions from "actions.vard"
    > Scenarios for the events in actions.vard.

let lamp = Product(id: 1, name: "Lamp", supplier_name: "Acme", created_at: "2026-11-01T09:00:00Z", updated_at: "2026-11-01T09:00:00Z")
let desk = Product(id: 2, name: "Desk", supplier_name: "Acme", created_at: "2026-11-01T09:00:00Z", updated_at: "2026-11-01T09:00:00Z")

scenario "Changing a product's note changes only that product":
    given products == {lamp, desk}
    given orders == {}
    given now == "2026-11-05T10:00:00Z"
    when update_product(id: 1, patch: ProductPatch(note: "Bright")) by staff
    then after.products[1] == lamp with (note: "Bright", updated_at: "2026-11-05T10:00:00Z")
    never after.products[2].note == "Bright"
    refused product_missing if id == 9
    refused empty_update if patch == ProductPatch()
    refused not_permitted if missing actor

scenario "A trainee cannot delete a product":
    given products == {lamp}
    given orders == {}
    given has_reviews(lamp) == false
    when delete_product(id: 1) by staff
    then after.products == {}
    effects notify_supplier("Acme")
    refused trainee_cannot_delete if actor is trainee
    refused product_has_reviews if has_reviews(lamp) == true
```

Each line holds an ordinary expression. A line states a value at a path, `PATH == VALUE`, or `missing PATH`. A value is written, not computed: a literal, a `let` without parameters, a record, an input, `with`, a set, or a list. A path to a record that the state does not hold is an error.

| Line | Meaning |
|---|---|
| `given PATH == VALUE` | The state before, a host value, or a row of a host function, as in `given has_reviews(lamp) == false`. It names a state, by its name or through the name of its description as `given D.STATE == {}`, or writes `before.STATE`, and otherwise reads as `requires` reads. Both names of a state name one path, so `vard check` reports the second of two lines of one scenario that state `items` and `D.items`. For a host value or a function of an optional type, `absent` states that the host has no value, as `given owner_of("a") == absent` does for those arguments. A function that gives a struct takes the struct's constructor as its value ([§4.13](#413-host-values-and-actions)). A line may name a host value or a function through its description, as `given Source.now == 5` and `given Source.valid("a") == true`; it states what `given now == 5` and `given valid("a") == true` state. A snapshot knows a host value by its declared name, so the lines of one scenario state one host value of a name, and where the event reads a host value of that name, it is the one that the lines state. |
| `when EVENT(arguments) by ACTOR` | The attempt. Without `by`, it has no actor. |
| `then PATH == VALUE` | The correct result: the event is admitted, and the state after conforms with this change. Reads as `ensures` reads, so it writes `after.STATE` and response fields by name. |
| `then admitted` | Admission alone, for an event whose transition Vard cannot run yet. |
| `effects CALL, ...` | Exactly the event's effects, in the order of its lines. The calls of one line under `all`, one for each item, stand together in any order. `effects none` states that it has none. |
| `never PATH == VALUE` | One more change to the state after the correct result, which must then be a mismatch. It writes `after.STATE`: a response field takes no `never` line. |
| `refused CODE if CHANGE` | One change to an argument, the state, a host value, or the actor, after which the attempt must be refused with CODE. A change of the actor is `actor is KIND`, or `missing actor`. |

- A state that no `given` names is empty. A host value that the event reads and no `given` names fails the correct case: `given seed_products == {}` states that it holds no record.
- A `given` line outside every scenario, at the top level of the file, is stated by every scenario of an event in the file, before the scenario's own `given` lines. A scenario's own line on the same path replaces it: `given has_reviews(lamp) == true` in a scenario replaces a shared row of `has_reviews` for `lamp`. The arguments of a row compare as the model holds them, so `owner_of(1.0)` and `owner_of(1.00)` name one row, and so do two offsets of one time, a struct that leaves a field out and one that gives the field its default, and a set in any order. `absent` and the text `"absent"` name two rows. A scenario's line replaces the file's line in either spelling, and `vard check` reports the second of two lines of one scenario that state one row. A journey that runs states such a line in the same way ([§12.3](#123-a-journey-that-runs)). A file with such a line, no scenario of an event, and no journey that runs is an error.
- A record in a state lists every field it stores, except an optional field and a field with a default.
- Several `then` lines state one result, so the lines of the state pass or fail together; a line of a response field fails alone.
- A response field that the event requires must be stated.
- A deviation from a correct case that fails is not run, since it would pass or fail for the wrong reason.
- In a `refused` line, a name that a parameter of the event and a state both have is the argument, and `before.STATE` names the state.
- A scenario may name an event that its file imports. The event runs with its own contract, codes, and states.

A scenario of the rules of descriptions has no attempt:

```vard
describe ShopScreenScenarios as ShopScreens from "ui.vard"
    > Scenarios for the rules of the interface descriptions.

scenario "The screens keep the interface rules":
    then no findings
    reports duplicate_path if "path: \"/products/new\"" becomes "path: \"/products\""
```

`then no findings` states that the rules report nothing on the model as written. `reports CODE if "OLD" becomes "NEW"` states that they report CODE when the text changes. OLD must occur exactly once in the files of the chain, outside the scenarios; the edit stays in memory, and the edited model must pass the checks of `vard check`.

`vard check` reads the scenarios of the files it reads, and `vard scenarios` runs them ([cli.md](cli.md#vard-scenarios)). `vard drive` runs each scenario of an event against the project's implementation ([cli.md](cli.md#vard-drive)). `vard cases` prints, for each element that sends an event, the case of each scenario of that event and the refused cases of that case, for a runner that performs them on the implemented interface ([cli.md](cli.md#vard-cases)). A `refused` line whose state the element cannot act on gives a case in which the interface shows the scenario's state ([cli.md](cli.md#cases)). `vard drive --cases` runs the cases that a state of a scenario leads to against the project's implementation, each through a command of the project that performs it on the interface ([cli.md](cli.md#the-cases-of-the-interface)), and then the journeys with a check, each step through that command ([§12.3](#123-a-journey-that-runs)). A Markdown scenario file, with TOML snapshots, runs the contract of a skill and supports mutation tests; [cli.md](cli.md#markdown-scenario-files) describes that form.

## 12. Journeys

A `journey` declaration in a `.vard` file states the order in which one actor takes the steps of the product toward one outcome, with the steps that no interface of the project serves. It is a part of the specification, and it adds no obligation. A journey with a check runs against the model, which then admits each of its steps after the steps before it ([§12.3](#123-a-journey-that-runs)). A journey without a check is not run: Vard does not check that a step of it is admitted after the steps before it, so such a journey may state an order that the model refuses. A journey names an element of the interface only where its actor starts and where a block `at` places its steps, so that one journey can judge two interfaces of the same model. [vard journeys](cli.md#vard-journeys) prints, for each step, the element that performs it and the way of a person to that element. A journey usually stands in a file of its own, a child through `as` of the file of the screens, so that it reads the names of the model and of the interface:

```vard
describe ShopJourneys as ShopScreens from "ui.vard"
    > The paths of the staff through the shop's screens.

journey "A new product takes its first order" by staff from ProductsPage:
    story "F4"
    milestone "sales/first-order"
    > Starts with a supplier's offer that no product holds yet.
    does create_product(acknowledge_duplicate: false)
    does update_terms
    elsewhere "agrees on the price with a customer"
    does create_order
    sees orders
```

The heading names the journey's title, its actor, and, after `from`, the declared element where the actor starts, if the journey names one. `from` takes no arguments: a parameter of the element is the reader's to choose. Each step has the journey's actor, unless it ends with `by ACTOR`, as a step of another actor does. `>` lines stand before the steps.

A journey may cite what it serves in its first lines, before the `>` lines. `story "ID"` names the story that the journey serves, and `milestone "MAP/ID"` names a milestone of a customer journey map. A journey has at most one line of each, and `story` stands before `milestone`. Several journeys may cite one story. Each text is not empty and inserts no value. Vard reads no file of stories and no map, so it checks nothing else of a text: [vard journeys](cli.md#vard-journeys) prints both, for a program that compares them with the stories and the maps of the project. `story` and `milestone` stay names everywhere else.

| Step | Meaning |
|---|---|
| `does NAME` | The actor does an event or an action that the model names. Vard resolves which. |
| `does NAME(arguments)` | The same, with the arguments that tell the step from another step of the same name. |
| `sees NAME` | The actor looks at a state, or at a host value that takes no parameters. |
| `elsewhere "TEXT"` | The actor does what TEXT says outside every interface of the project, as in a file, in another tool, or in a conversation. |

- A name of a step, the start, and the place of a block may read qualified, as `D.NAME` for a term of a description D that the file imports ([§10.2](#102-imports)).
- An argument of a step is a literal: a text, a number, `true`, `false`, or `absent`. It names a parameter by position or by name, and a step may leave a parameter out. A journey that runs gives every parameter, and writes an argument as a scenario does ([§12.3](#123-a-journey-that-runs)). `vard check` checks it as it checks the argument of any call: its sort, a value of an enum, the form of a date or a timestamp, and the digits of a decimal ([§5.4](#54-decimals)). As for any call, it does not check the length that `text(N)` bounds or the range of an `int`.
- The actor of the heading and the actor of each `by` are actors that the contract of the file's chain declares.
- A journey has at least one step. `vard check` reports a name that is not what the step's word takes, a `from` or an `at` that names no declared element, and a second journey of the same title in a file.

A journey ends with the outcome that its title names, so its last step reaches that outcome. A journey that would go on after the outcome is two journeys. A journey holds no persona, no emotion, and no frequency of the path. A step that the product has and the model has no term for, as signing in, is no `elsewhere` step, because it does not leave the product. It stands as a `#` comment, and the missing term is a finding for the model.

### 12.1 The place of a step

A step names what the actor does, and not where. Where two elements do what a step names, [vard journeys](cli.md#the-way) takes the one that is nearest to where the step before left the actor. A block `at ELEMENT:` says where instead: the steps under it happen at the declared element that it names.

```vard
describe ShopPlaces as ShopScreens from "ui.vard"
    > The paths of the staff that name a page.

journey "The staff changes the terms of a product" by staff from ProductsPage:
    sees products
    at ProductPage:
        does update_terms
        elsewhere "tells the supplier the new terms"
    sees products
```

- `at` names a declared element, as `from` does, and takes no arguments: a parameter of the element is the reader's to choose.
- A block holds at least one step, of any of the three kinds, also a step of another actor. A block holds no block and no `>` line.
- For each `does` or `sees` step of the block, the plan brings the step's actor to the element, takes the element nearest to it that does what the step names, and does not let the way leave it. Such a step that nothing at the element does has no way, also when an element elsewhere does it. An `elsewhere` step of a block moves no one.
- After a block, the actor stays where the block's last step left them, and the next step is free again.
- A journey with a block judges a second interface only when that interface declares an element of the same name. So name a place only where the step's name and its arguments do not say which element is meant.

### 12.2 A journey over two roots

A file has one chain ([§10.1](#101-chains)), and a journey may take steps of two roots of a project, as the rules of an installation and the rules of one tenant. The file of the journey stands on the chain of one root's interface, imports the first description of the other root's file, and reads that root's names qualified. Two events of one name then stay apart: the plain name is the event of the file's chain, and the qualified name the other root's.

```text
from "installation.vard" import Installation
from "installation_ui.vard" import TenantsPage

describe AdminJourneys as TenantScreens from "tenant_ui.vard"
    > The administrator's journeys through both parts of the web UI.

journey "The administrator sets up a tenant" by administrator from TenantsPage:
    does Installation.change_setting
    does Installation.add_tenant
    at TenantPage:
        does change_setting
```

The actors of a journey are those of its file's chain, so the file stands on the chain whose contract declares every actor that the journey names.

### 12.3 A journey that runs

A journey with a check runs against the model. A check is a `then` line under a `does` step, or a `sees` step with a value. [vard scenarios](cli.md#vard-scenarios) runs each such journey beside the scenarios. The journey starts with the state that its `given` lines state. Each `does` step of an event is one attempt on the state that the steps before left. Each check compares one value with what the model holds. So a journey that passes states an order of steps that the model admits, with the values of one case.

```vard
describe ShopRuns as ShopScreens from "ui.vard"
    > A journey of the staff that the model runs.

let lamp = Product(id: 1, name: "Lamp", supplier_name: "Acme", created_at: "2026-11-01T09:00:00Z", updated_at: "2026-11-01T09:00:00Z")

journey "The staff takes an order and withdraws it" by staff from ProductsPage:
    story "F7"
    > Starts with one product and no order.
    given products == {lamp}
    given now == "2026-11-05T10:00:00Z"
    does create_order(product_id: 1, input: OrderInput(customer_type: "business", customer_name: "Bolt Ltd", amount: 120, order_date: "2026-11-05"), overrides: Overrides()) as placed:
        given new_id == 7
        then after.orders[7].customer_name == "Bolt Ltd"
        then after.orders[7].gross_amount == 120
    sees products == {lamp}
    elsewhere "hears from the customer that the order was a mistake"
    does delete_order(id: placed.new_id):
        then after.orders == {}
```

Each line states a value as a line of a scenario does ([§11](#11-scenarios)): `PATH == VALUE` or `missing PATH`, with a value that is written, not computed. A line names a state or a host value as a step does: by its name, or qualified, as `given D.STATE == {}` and `then after.D.STATE == {}` do for a state of a description D that the file imports ([§10.2](#102-imports)).

| Line | Where it stands | Meaning |
|---|---|---|
| `given STATE == VALUE` | Before the first step | The state that the journey starts with. |
| `given HOST == VALUE`, `given HOST(arguments) == VALUE` | Before the first step | A host value, or a row of a host function, at the start. |
| `does EVENT(arguments) as NAME` | A step | The attempt. `as NAME` names the response of the step, and stands before `by ACTOR`. A step may leave it out. A colon after the step opens its block. |
| `given FIELD == VALUE` | Under a `does` step, before its `then` lines | What the host chooses for the field FIELD of the response of this step. |
| `then PATH == VALUE`, `then missing PATH` | Under a `does` step | A check after this step. PATH is `after.STATE`, a record or a field under it, or a field of the response of this step by its name. |
| `sees NAME == VALUE` | A step | A check: the state NAME as the steps before left it, or the host value NAME as it holds now, equals VALUE. |
| `given HOST == VALUE`, `given HOST(arguments) == VALUE` | Under `elsewhere "TEXT":` | A host value, or a row of a host function, that the outside step changes, from the next step on. |

- **The start.** The `given` lines of a journey stand after its `>` lines and before its first step. A state that no `given` line names is empty. A `let` line and a `given` line outside every declaration mean for a journey that runs what they mean for a scenario: the journey states the file's `given` lines before its own, and its own line on the same path replaces the file's.
- **Only a step changes the state.** No `given` line states a state after the first step. A block under `elsewhere` states host values only: a change of a state that no event states is a finding about the model.
- **The arguments.** A `does` step of an event gives every parameter of the event, as the `when` line of a scenario does. An argument is a written value, or `NAME.FIELD`: a field of the response of a step before it, which `as NAME` names.
- **The name of a response.** A name of `as` is a name of the journey alone. Two steps of a journey take two names, a step takes no name that the file reads otherwise, and a line reads the name only after its step.
- **The host's choice.** A step states each field of the response that the host chooses, as `given new_id == 7` does, unless the field is optional. `vard check` reports a field that no line states, with the line to write. A field that the event computes takes no `given` line: a `then` line checks it.
- **The checks.** A `then` line compares one path with one value, and each line passes or fails alone. So the `then` lines of a step need not state every change of the step, while those of a scenario state the whole result. A `then` line may read any field of a record, its identity too. `sees NAME == VALUE` names a state, or a host value that takes no parameters. A check compares two values as the model holds them: two spellings of one number or of one time are one value, and a set holds a member once however often a line writes it.
- **A row of a host function.** The arguments of a row compare as the model holds them, so `owner_of(1.0)` and `owner_of(1.00)` name one row. An argument that is a record is its identity, which compares the same way. For a journey, the `given` lines of the file state each row once, and so do the `given` lines of the journey before its first step and the lines of one block: `vard check` reports the second line, as it does for a scenario ([§11](#11-scenarios)). A journey's own line replaces the file's line of the row, and a line of a block replaces the row that the lines before the block state.
- **A state is never missing.** A state is a set, which is only empty ([§4.4](#44-types)). `vard check` reports `then missing after.STATE` and `sees STATE == absent`: `== {}` states that the state holds no record.
- **The steps that the model does not run.** A `does` step of an action takes no `as` and no block: the model runs no action, and an action gives no response. A `sees` step takes no block. A block under `elsewhere` takes no `then` line. A block holds at least one line.
- **One model.** A journey that runs is a run of one model. Each of its steps names an event, a state, or a host value of the file's chain, and a `given` line that states a state names a state of the chain, among the file's `given` lines too, which the journey states. `vard check` reports a name of another root ([§12.2](#122-a-journey-over-two-roots)) in such a journey.
- **The host values.** A `given` line states a host value that an event of the model reads, also one of a description that the file imports, as a line of a scenario does. A snapshot holds a host value under its declared name, so the lines of a journey state one host value of a name. A step whose event reads another host value of that name fails, and so does the start when an invariant reads one.
- **A journey without a check** holds none of these lines. `vard check` reports a `given` line, a name of `as`, and a block of `given` lines in it, so that no journey looks as if the model ran it.

The run of a journey takes its lines in their order:

1. **The start.** The model must hold the state that the `given` lines state: the state keeps every invariant, as a state that `vard decide --state` admits ([cli.md](cli.md#vard-decide)). Another state fails the journey at its first `given` line, or at its heading when it has none.
2. **A `does` step of an event** is one attempt, with the actor of the step, on the state that the steps before left and with the host values that hold now. For an attempt that the model admits, the state after it is the state that the event's defining lines state and the frame rule keeps ([§6](#6-transitions-and-the-frame-rule)). The check of a transition judges that state with the response, as it judges the state that a scenario states. The step fails when the model refuses the attempt, when the state or the response does not conform, when the lines of the event give no state, and when a line gives an evaluation error. The report names the code and the lines of the model. Each `then` line of a step that does not fail is then compared.
3. **`sees NAME == VALUE`** is compared.
4. **A block under `elsewhere`** replaces the host values that it states, for the steps after it. A line that states a row of a host function replaces that row, and the function keeps its other rows.
5. **`sees NAME`, `elsewhere` without a block, and a `does` step of an action** take no part in the run. The report counts them, so that a journey that passes says how many of its steps the model ran.

After a step that fails, the run of the journey ends, because no state follows: the steps and the checks after it are not run. After a check that fails, the run goes on: the state is the model's, so the steps and the checks after it are still judged.

A journey has one of three results:

- `passed`: the model admits every step, each state and each response conforms, and every check passes.
- `failed`: a step or a check fails.
- `not run`: the journey has no check, or one of its events has no state that the model can give. Such an event is one whose transition Vard cannot run yet ([§13](#13-what-vard-cannot-run-yet)), one with a defining line that reads the state after the event in what it states, or one that computes a field of the response that holds records or a list. A journey that is not run never counts as passed.

A run of `vard scenarios` reads the model alone. It says that the model admits the steps in this order with these values, and nothing about the implementation or the interface.

`vard drive` runs the same journeys against the implementation: one load of the state that the journey starts with, and then each `does` step of an event as one attempt on the state that the steps before left there ([cli.md, The steps of a journey](cli.md#the-steps-of-a-journey)). That run judges each transition by the model's rules and does not compare the checks, because the implementation may choose other values than the journey wrote. `vard drive --cases` runs them through the interface: the project's perform command performs each `does` step of an event through the element that the plan of `vard journeys` names for it on the built model, and a journey with a step that the interface cannot perform is not run ([cli.md, A journey through the interface](cli.md#a-journey-through-the-interface)).

## 13. What Vard cannot run yet

Vard decides a contract, the admission of one application event, the check of the state after it, and the check of a loaded state. A construct that it cannot run yet is an error at its line, never a passing check, and the message says that the construct does not lower yet.

An `int` is a 32-bit number: a snapshot rejects an `int` outside that range. Vard rejects a number literal outside it where a line writes it as the key of a record whose identity is an `int`, or as an argument of type `int` of a host function, of a code, or of an effect; any other number beyond 32 bits that a field or a parameter of type `int` takes is an evaluation error ([§5.4](#54-decimals)), and so is one that a line computes for such a key or such an argument. A refusal carries the arguments of a code in a contract ([§2.7](#27-event-blocks)) and on a `requires` line of an application event ([§4.11](#411-events)). On a refinement, a rule of a struct, and an invariant of an application model, a contribution carries its code and its line, and no arguments. A model's effects are reported, not performed, and its elements, those of an interface and those under descriptions and entries ([§7.4](#74-an-element-under-a-description-or-an-entry)), are read only as the facts that the rules of descriptions read; its events are read also as the facts that rules over events read ([§9.5](#95-rules-over-events)).

Each construct that Vard cannot run yet has a meaning that this reference states; the evaluator does not run it yet ([§13.1](#131-what-the-evaluator-does-not-run-yet)).

### 13.1 What the evaluator does not run yet

Vard runs every construct in [§2](#2-contracts) except these:

- a list as an argument of a code;

Vard also cannot run a contract with an `int` or a `bool` where a line reads an entity, a record, or a recorded entry: on a line of `citations:`, before `is`, on a side of `after`, and as the value of `about:`. The rules of [§2.3](#23-singletons-entities-and-records), [§2.7](#27-event-blocks), and [§2.11](#211-contract-expressions) do not allow it there, and `vard check` does not report it yet, so what is missing is a check, and no work on the evaluator.

`vard check` accepts these application constructs and lists the events that they stop ([cli.md](cli.md#vard-check)), and a command that must run such an event reports the construct at its line:

- of an enum whose values carry fields ([§4.5](#45-enums)): a read of a field that two values carry with two types; a value that carries a field that refers to a record, a patch, or a field whose default is not a literal value, an enum whose values hold the enum itself through their fields, and an enum of a value whose name begins with `{` and spells no value with fields, each of which stops every event that reads the enum; and what stops a line that reads the fields of an item of a list or a set (below), which Vard reads the fields of a value as, such as `exists p.xs` of a list field, while a struct that a value carries compares with a structure field by field, as `p.sub == Sub(n: 1)` does;
- a recursive struct as the type, at any depth, of a stored field or of a parameter, and `==` and `!=` on a value of it that a line builds, as `Node(child: Node()) == Node()`; Vard runs a read of such a value, as `exists Node(child: Node()).child`;
- a stored field of a struct or an input type whose struct or input, or a struct, an input, or a field group in its fields or in their items, has a field, or a list or a set of items, that refers to a record, or a field whose default is not a literal value, and a stored field of a struct or an input type with a default: Vard holds such a field as one value, as it holds an item of a list, and that value keeps no state for a record that it refers to, so the field stops every event and the check of a loaded state; a refinement of a stored field of a struct or an input type, as `dims: Dims where value.w > 0` or `dims: Dims where value in ds`; `in` on a struct or an input, as `before.boxes[id].dims in ds` with `ds: list[Dims]`; `exists` and `missing` of a list or a set field of a stored struct or input, as `exists r.dims.tags`; and a refinement of a list or a set;
- of a struct, an input, or a field group that is an item of a list or a set: a read of a field that refers to a record, as `l.item`, where neither a record of a state, an argument of the event, nor a host value holds the list or the set, as a field of the response, a list or a set that a line writes out, a choice between records before and after the event, or a join or a choice of lists, one before the event and one after it, or a choice by `if` or `??` that gives a field the item in one way and a structure of the other side in another, as `(if c then Wrap(sub: l) else Wrap(sub: s)).sub.item` with `l` an item after the event and `s` an argument, does, and a call of a definition whose arguments name records by their identity alone on both sides of the event, as `near(k, after.orders[1].lines)` for an argument `k` of the event; Vard reads `l.item` under `all l in order.lines:` as the record of the one state that holds its entity, before the event or after it as the record `order` is, before the event for an item of an argument, and for an item of a host value on the side of the state that the line reads, as for a record that a host value names: before the event in a line of an event, as `l.o` under `some(l in hk where ...)` for `host hk: list[Link]`, and after it in an invariant that a check of the state after the event reads, through `+`, `if`, and `??` of lists whose items stand on one side, as `ls + before.orders[1].lines` and `if c then after.orders[1].lines else []`, through `if` and `??` of values that give a field items and structures of one side, also where such a structure is a value of `with` that sets a field that may hold a record, or takes a patch or a field group of an argument, where what it sets stands on the side of the item, as `(if c then r else (r with (owner: x))).owner` for `x` a record of a state on the side of `r`, where a field that `with` states `absent`, or gives a value that may be missing, as a field of a patch that does not set it, takes its default, which names its records on the side of the item too, or that sets a list or a set of values that name no record, such as numbers or values of an enum whose values carry no fields, or an empty list or set, from either side, as `(if c then r else (r with (xs: [1]))).owner`, or that sets a list or a set that the line writes out with records, or with structures or lists that name records, on the side of the item, or a join or a choice of such lists, a set of one, or the records of a state on the side of the item and a filter of them, as `(if c then r else (r with (os: [x, r.owner]))).owner`, `(if c then r else (r with (oset: {x}))).owner`, `(if c then r else (r with (os: if d then [x] else []))).owner`, and `(if c then r else (r with (oset: {o in before.owners where o.id == 2}))).owner` for `r` an item before the event, or a list or a set of structures that may name records that an argument, a host value, an item, a record of a state, or a field group of an item or of a record holds on the side of the item, or a join, a choice, a set, or a filter of such lists, as `(if c then r else (r with (lks: r.lks))).owner` and `(if c then r else (r with (lks: ls))).owner` for an argument `ls` and `r` an item before the event, or that sets a field group that another item gives, with such lists in its fields included, or a structure that a constructor builds, with records on the side of the item, the defaults of the fields that the constructor leaves out or gives a value that may be missing included, as `(if c then r else (r with (meta: q.meta))).owner` for `q` another item beside `r` and `(if c then r else (r with (link: Link(o: x)))).owner`, through a field group of a record, as `after.orders[1].dims.lines`, through a record that a host value names by its identity, on that side too, as `owner.lines` for `host owner: Order`, in a rule of the struct, on the side where the struct stands, as `p.item` under `some(p in picks where ...)`, and in the body of a definition on the side of the items that its arguments give, as `has_price(after.orders[1].lines, 9)`; a read of a list or a set field whose items are records, as `count(r.refs)`. Vard reads every other field of such an item, as `r.version` under `all r in entry.rules:`: a value, the items of a list or a set field, and the fields of a struct that a field holds. It reads a field of a patch that is such an item, as `p.n` under `some(p in ps where ...)`, as it reads a field of a patch argument: whether the patch sets the field, as `exists p.n` and `exists p.xs`, and the value that it sets, also through `if`, `??`, and a definition, as `exists (if c then p else q).xs`, and also for an item of a list of patches that a list holds, as `p` under `some(ms in h.nested where some(p in ms where ...))`, and for a patch that a field of such an item holds, as `q.change.n` and `exists q.change.xs` for a field `change` of a patch type, where a field of the patch that refers to a record names it on the side of the item; it reads the value that such a patch sets also through a value that `with` builds on the item, as `(q with (flag: true)).change.n`, and whether it sets a list field there, where `with` keeps the patch of the item, as `exists (q with (flag: true)).change.xs`, though not a field that refers to a record through a choice that takes the patch from items or arguments on two sides of the event. It compares such a patch with a patch that is no item, by `==`, `!=`, `in`, and `changed`, also through a choice by `if` or `??`, as it compares two patch arguments: by the fields that each sets, a field that it sets to `absent` among them, and by the value of each, as `some(x in ps where x == p)`, `some(x in ps where (if c then x else p) == p)`, `some(w in ws where w == w0)`, and `some(w in ws where not nonempty changed(wp, w))`, with `p` and `w0` arguments and `w` an item whose field holds a patch. It reads such a patch in `nonempty`, on either side of `changed`, in a constructor, and in `with`, and such an input that sets every field as the record of `changed`, in a constructor, and in `with`, as it reads an argument: by the fields that it sets, as `some(x in ps where nonempty x)`, `some(x in ps where (r with (x)).n == 2)`, `some(x in qs where nonempty changed(x.change, p))`, and `some(x in ins where exists Box(x, id: 2).ref)`. It reads a field through the name of the field group that the item's type declares, as `r.dims.w`, compares that group with another, as `r.dims == q.dims` and `r.dims in [q.dims]`, and gives a constructor or `with` a field group that is an item as the value of a field group that the type declares, as `Item(id: 1, dims: g)` for `g` an item of a list of `Item.dims`, where a field of the group that refers to a record names it on the side of the argument or the record that holds the list, also in the body of a definition, though not where another way of the value gives a field group of a patch, as `Doc(id: 9, meta: p.meta ?? m)` for an item `p` of a list of patches, where an argument, a record of a state, or a host value holds the list or the set; and `exists` and `missing` of a list or a set field of the item, which the item holds wherever it is there, as `exists r.xs`, also in the body of a definition, and of such a field of an item that `if`, `??`, or a definition gives, an item in each of its ways, as `exists (if c then r else s).xs` with `r` and `s` items, which is there wherever the value is. Vard runs such a read of a patch where a way gives a patch that is no item, as `exists (if c then p else q).xs` for an argument `q` and `exists (if c then p else changed(q, r)).xs`, and reads whether the patch that the choice takes sets the field. Vard also runs such a read of an item that is no patch where a way gives a structure that is no item, as `exists (if c then r else Row(a: 1)).xs`, `exists (opt ?? r).xs` for an argument `opt`, and a value that `with` builds on an item: a list or a set field of such a structure is there wherever the structure is (§4.4). Vard does not run such a read of a field group where a way gives a field group of a structure that is no item, as `exists (if c then r.g else p.g).ys` for an item `p` of a list of patches, an argument `p`, or a host value `p`, also where a `let` of the event or a field of a constructor holds that group, in the body of a definition that such a choice is given to, and in a rule of a struct that holds a patch in a field.; and a field group of an input that leaves out a field of the group, or of an item of a list of the response. Vard runs `with` on such an item that is a struct or a field group, and on a struct that a field of the item holds, also through `if`, `??`, a definition, or a field of a value that holds such an item, as `l with (qty: 1)` and `(w.sub ?? k.sub) with (a: 9)`: the value takes each field that `with` does not set from the item, and a field that refers to a record names the record on the side of the item, as a field of the item does. Vard reads the items of a list or a set that is an item, as `count(r)` and `2 in r` under `all r in rows:`, whatever holds the list or the set of it, compares such an item with a list or a set that is no item, as `m == [1, 2]`, and gives it to a definition and to an effect, as `same(m, k)`. Vard holds an item that is a struct, an input, a field group, a list, or a set as one value: it carries the item and compares it with another item, as `r in other.rules` does, and with a structure that is no item field by field, as `l.sub == Sub(a: 7)` does, and it reads a choice by `if` or `??` between two items, or between an item and a structure, as `(if c then l else k).qty` and `(l.sub ?? s).a`, also where the choice gives a field, as `(if c then Wrap(sub: l) else Wrap(sub: s))`, and a snapshot gives the item as a table of its fields or as a list of its items. Vard cannot run a list or a set when a struct, an input, or a field group in its items, in their fields, or in the items of those holds itself, and a stored field of such a list or set stops every event;
- an event parameter that is a record, a set of records, or a field group, and a read of the records of a list of records that an event reads, as `some(r in rs where r.n > 0)`, where Vard runs `count(rs)`; and a read of a list or a set field whose items are records, of a stored record or of a struct, as `count(before.boxes[1].refs)` and `before.boxes[1] with (refs: before.boxes[2].refs)`;
- a read of a host value that gives a struct whose field is a list or a set of records, or whose field is a struct, an input, or a field group that has a default, that holds itself, or that holds, in its fields or in their items, a field that refers to a record, a patch, or a field whose default is not a literal value, as does a list or a set field of such structures. Vard holds a structure in a field of such a struct as one value, as it holds a stored one, so `in` on it does not run, as on a stored one; and `exists` and `missing` of a list or a set field of the struct, or of a structure in it, as `exists stock(sku).holds`, do not run;
- a read of a host value that gives a list of records, as `host found(key: int): list[Item]`: `exists` and `missing` of it stop, as a read of its items does;
- `==` on two sets of records in a line of `transition:` ([§4.8](#48-states-and-invariants)), neither of them the literal `{}`, as `after.s == before.s`, which stops the check of the state after every event that the line binds: every event of the model, but one that names the line's section with `breaks`;
- `absent` that a line writes anywhere but as the value of a field in a constructor or a `with`, as one branch of an `if`, and as one side of `??`: as an argument of a definition, of a host function, of a code, or of an effect, as in `total(n, absent)`, and as the value of a response field; and a value other than a list or a set that is always absent, as `if c then absent else absent` and `if false then x else absent`;
- a record that a constructor or `with` builds as the value of a field that refers to a record, as `Holder(id: 1, ref: Thing(id: 1, n: 4))`, also as the default of such a field, which stores the identity of the record ([§4.4](#44-types)); Vard runs a record of a state there, as `ref: before.things[1]`. `vard check` refuses a read through such a field before the line stores it ([§4.4](#44-types));
- `==` on two sets of records, neither of them the literal `{}`, in a `requires:` line, and in an `invariant:`, where it stops the check of the state after every event of the model and the check of a loaded state. In `ensures` Vard runs it where the line itself writes both sets and they hold the records of one state, as `before.items == {i in before.items where i.n >= 0}`, and where a side is a host value, as `before.items == extra`: it does not run it on the sets of two states that hold one entity, on a set that `set(...)` gives, as `set(before.items) == before.items`, on a set that a `let` of the event names, on a set that a definition takes as a parameter, on a set of records that a `let` of the model names or gives, as `before.items == kept` with `let kept = {i in items where i.n >= 0}`, on a set that a definition compares by the name of a state alone, as `let all_pos(k: int) = items == {i in items where i.n >= k}`, or on a field that is a set of records, as `before.boxes[1].refs == before.items`;
- in an event, `actor may E`, but where it reads the event that holds it, which `vard check` refuses ([§8.6](#86-conditions-on-attempts));
- the rules of a structure, or of a value of an enum with fields, in a field of a record that a value holds whole, as a host value that is a set of records or a response field of a record or of a set of records does ([§4.12](#412-responses), [§4.13](#413-host-values-and-actions)): such a read or such a response field stops the event;
- a read of a host value that gives a patch, as `host change: ItemPatch` where `input ItemPatch: partial Item[n, note]`;
- a qualified read of a name that is no call and no constructor, other than a described term, as `Data.k` of a `let` without parameters and `before.Data.items`;
- `==` where a side is a struct, an input, a field group, a record that the response holds, or a record that `with` or a constructor builds, and a field of it is a list or a set of records, as `picked == before.boxes[1]` and `before.boxes[1].misc == before.boxes[2].misc` with `refs: set[Tag]`;
- a record that a constructor or `with` builds as an item of a list or a set that a line writes out, or of a side of `+`, `if`, or `??` that gives a list or a set of records, as `count({Item(id: 1, n: 5)})` and `count(before.items + {Item(id: 9, n: 1)})`, anywhere but a set of records as an argument of a code or of an effect and the value of a state in a defining line, as `after.items == before.items + {Item(id: 1, n: 5)}`. Vard runs a list or a set that a line writes out of records that it reads, as `[before.items[1], one]`, and `+`, `if`, and `??` that give a list or a set of records, as `count(before.items + found)` and `all i in found ?? before.items:`; it does not run `==` and `!=` on a list or a set of records that a line writes out, as `[before.items[1]] == [before.items[2]]`; records of two states in one such list, set, or side, as `[before.items[1], before.stocks[1]]` where two states hold `Item`; and a list or a set of records as an item of a list or a set that a line writes out, as `[[x]]`, whose items would hold their records by their identities alone;
- `set(...)` of a list that the host chooses for the response, `in` on such a list, `==` between such a list and another list, `+`, `if`, and `??` that take one, and such a list as the value of a field in a constructor or a `with`: the response holds each item at its position, so Vard reads no two equal items of it as one;
- `exists` and `missing` of a filter, of `set(...)`, of a list or a set that a line writes out, of `+` on two lists or two sets, of a list or a set field of a value that may be missing, as `exists before.items[id].labels`, but for such a value that `if` or `??` gives of items of a list or a set and `absent`, as `exists (if c then r else absent).xs`, which runs as the item does above, of a list or a set field of a patch, which the patch may not set, as `exists p.xs` and `exists changed(p, r).xs`, and of an `if` or a `??` that takes one of these, `[]`, `{}`, or a list or a set field. A definition that tests its parameter runs each of these, as `there(xs + ys)` with `let there(v: list[int]?) = exists v`;
- a number that may have decimal places by the computation of [§5.4](#54-decimals), as the key of a record whose identity is an `int`: `before.items[n / 2]`, `before.items[d]` with `d: decimal(4, 1)`, or `before.items[k]` under `some(k in {1, 1.5} where ...)` or `some(k in [i, d] where ...)`. `vard check` reports no such key, and Vard runs a key that has no decimal places, as `before.items[n + 1]` and `before.items[round(d, 0)]`. A key whose decimal places that computation does not tell stops an event too;
- a parameter of a host function that is a list or a set of records, or a struct, an input, a list, or a set that holds a record, a patch, or a field whose default is not a literal value;
- an argument of a host function that is a field group of an input that leaves out some fields of the group, as `f(p.size)` for `input Width: Box[-h]`;
- a response field that holds a struct, an input, a field group, or a set of values other than records, and a list other than a required list of structs that the host chooses, whose fields are values, enums, or lists or sets; and a read of a list or a set that an item of such a list holds, also through a value that `with`, `if`, or `??` builds on the item, as `==` on such an item is where a field of it is a list or a set;
- a computed response field of a set of records other than `{}`, a state, a filter, a host value's records, or a field of the response;
- `in` on a record or a structure that a line builds, or that `with` changes, as `Item(id: 1, n: 9) in before.items` or `(before.items[1] with (n: 9)) in before.items`;
- a choice between two records that a state or a host value holds, of an entity that no state holds or that two states hold, or whose key has several fields; Vard runs a choice between two records that a constructor builds, as `if c then Item(id: 1, n: 3) else Item(id: 1, n: 4)`; an argument of an effect that is a record of an entity that no state holds or that two states hold, as `ping(x)` of a record `x` of a host value and `ping(before.items1[1])`; and a host value that is a set of records, and a response field of a record or of a set of records, of an entity that two states hold, which hold the records whole ([§4.12](#412-responses), [§4.13](#413-host-values-and-actions));
- in `ensures`, a line `after.s == ...` beside a defining line `after.s[k] == ...` of the same state ([§6](#6-transitions-and-the-frame-rule)); Vard runs `missing after.s[k]`, a comparison of two records of the state after, as `after.s[1] == after.s[k]`, and every other postcondition beside either;
- a postcondition on a whole state, `after.s == ...`, under `all`;
- an `if` or a `??` that chooses between a record that `with` or a constructor builds and a record that neither builds.
