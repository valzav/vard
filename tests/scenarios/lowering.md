# Lowering probe

An executable probe for the constructs of contracts. The contract below uses these constructs: singletons, unions and `is`, the journal (`latest`, `recorded`, `after`, `already_recorded`), attempt metadata and payload, text templates, list literals, `not`, `missing`, `no`, quantifiers over a kind, entity identity, `let` lines and a `let:` block, `outcomes:` with `otherwise`, citations, `let` with parameters and `or`, `passes`, and blocks for groups, `any`, several events, two actors of one event, and `never`. The scenarios after it run the contract.

Run from the repository root:

```sh
uv run vard scenarios --mutate tests/scenarios/lowering.md tests/scenarios/lowering.md
```

## Contract

A change merges under an approval. Its ticket closes after the change merged. A note may concern a change or a ticket. The host notes only tickets, and the agent's chore question does not apply to it.

```contract
contract lowering
    actors: agent, host
    default deny: denied rule "PROBE-DENY"
    missing citation: uncited

codes:
    denied           blocked
    uncited          blocked
    no_approval      blocked
    not_open         blocked
    bad_message      blocked
    not_squash       blocked
    labelled         blocked
    out_of_scope     blocked
    wrong_session    blocked
    lax              blocked
    stale            blocked
    unprepared       blocked
    once             blocked
    unmerged_ticket  blocked
    closed_change    blocked
    green_draft      wait
    red_draft        blocked
    chore_note       question
    open_bug         blocked
    change_note      blocked

type Target: Change | Ticket

one settings:
    mode: "strict" | "loose"

one session?:
    owner: text

entity Change:
    title: text
    number: int
    state: "open" | "draft" | "merged" | "closed"
    ticket: Ticket?
    reviewers: list[text]

entity Ticket:
    kind: "bug" | "chore"

record Approval by host about Target:
    scopes: list[text]

events:
    merge(Change)  operation "merge"  carries message: text, squash: bool, labels: list[text]
    close(Ticket)  operation "close"
    note(Target)
    prepare(Change)  carries operations: list[text]
    refresh(Change)
    forbidden(Change)

group outward: merge, close

checks:
    tests_green on Change

let classified(subject: Entity, state: text) = (subject is Change and subject.state == state) or some(c: Change where c.ticket? == subject and c.state == state)
let green(subject: Entity, state: text) = (subject is Change and subject.state == state and passes(subject, tests_green)) or some(c: Change where c.ticket? == subject and c.state == state and passes(c, tests_green))

evidence for outward(x):
    approval = latest(Approval, about: x)  else no_approval

never:
    rule "PROBE-NEVER"
    forbidden

event merge(c) by agent:
    rule "PROBE-MERGE"
    let prep = latest(prepare, about: c)
    requires:
        c.state in ["open", "draft"]  else not_open
        attempt.payload.message == "{c.title} (#{c.number})"  else bad_message
        attempt.payload.squash == true  else not_squash
        "release" not in attempt.payload.labels  else labelled
        attempt.operation in approval.scopes  else out_of_scope
        missing session or session.owner == "ops"  else wrong_session
        settings.mode == "strict" or count(c.reviewers) > 1  else lax
        latest(refresh) after latest(outward)  else stale
        "merge" in prep.operations?  else unprepared
        not already_recorded  else once
    when exists prep:
        citations:
            prep

event close(t) by agent:
    rule "PROBE-CLOSE"
    let:
        merged = latest(merge where it.subject.ticket == t)
    requires:
        some(c: Change where c.ticket? == t and c.state == "merged")  else unmerged_ticket
        not recorded(outward, about: t)  else once
    when exists merged:
        citations:
            merged

guard for merge(x), close(x):
    rule "PROBE-CLASSIFY"
    outcomes:
        classified(x, "closed")  => closed_change
    when classified(x, "draft"):
        outcomes:
            green(x, "draft")  => green_draft
            otherwise  => red_draft

event note(x) by agent:
    rule "PROBE-NOTE"
    let last = latest(outward, about: x)
    when x is Ticket and x.kind == "chore":
        outcomes:
            chore_note
    when exists last:
        citations:
            last

event note(x) by host:
    rule "PROBE-HOST-NOTE"
    requires:
        x is Ticket  else change_note

guard for any(x):
    rule "PROBE-ANY"
    when attempt.event != note:
        requires:
            not some(t: Ticket where t.kind == "bug" and not recorded(close, about: t))  else open_bug
```

## Base snapshot

Change C1, "Fix login" (#7), is open, has one reviewer, and belongs to chore ticket T1. Approval A1 for C1 allows merging. C1 was prepared for a merge and refreshed afterwards; its tests are green. The agent merges C1 with a squash and the expected message, and cites A1 and the prepare entry.

```toml
# base: merging
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
]
passed = [["C1", "tests_green"]]

[attempt]
actor = "agent"
event = "merge"
subject = "C1"
cites = ["A1", "P1"]
payload = { message = "Fix login (#7)", squash = true, labels = ["ui"] }

[settings.S]
mode = "strict"

[Change.C1]
title = "Fix login"
number = 7
state = "open"
ticket = "T1"
reviewers = ["ann"]

[Ticket.T1]
kind = "chore"

[Approval.A1]
about = "C1"
scopes = ["merge"]
```

## Merging

```toml
name = "The base merge is admitted"
base = "merging"
expect = "admitted"
```

```toml
name = "A closed change is neither open nor a draft, and the classifier reports it"
base = "merging"
expect = "not_open"
contributions = ["closed_change"]
set = { "C1.state" = "closed" }
```

```toml
name = "The message must be the title and number"
base = "merging"
expect = "bad_message"
attempt = { payload = { message = "Fix login", squash = true, labels = ["ui"] } }
```

```toml
name = "The merge must squash"
base = "merging"
expect = "not_squash"
attempt = { payload = { message = "Fix login (#7)", squash = false, labels = ["ui"] } }
```

```toml
name = "A release label blocks the merge"
base = "merging"
expect = "labelled"
attempt = { payload = { message = "Fix login (#7)", squash = true, labels = ["ui", "release"] } }
```

```toml
name = "The approval must cover the operation of the attempted event"
base = "merging"
expect = "out_of_scope"
set = { "A1.scopes" = ["close"] }
```

```toml
name = "Missing shared evidence is reported once and suppresses the constraints that read it"
base = "merging"
expect = "no_approval"
sites = [81]
set = { "A1.about" = "T1" }
```

```toml
name = "A session owned by someone else blocks the merge"
base = "merging"
expect = "wrong_session"

[session.Z]
owner = "dev"
```

```toml
name = "A session owned by ops is accepted"
base = "merging"
expect = "admitted"

[session.Z]
owner = "ops"
```

```toml
name = "Loose mode needs a second reviewer"
base = "merging"
expect = "lax"
set = { "S.mode" = "loose" }
```

```toml
name = "Loose mode with two reviewers is accepted"
base = "merging"
expect = "admitted"
set = { "S.mode" = "loose", "C1.reviewers" = ["ann", "bob"] }
```

```toml
name = "The last outward entry after the last refresh makes the merge stale"
base = "merging"
expect = "stale"
journal = [
    "A1",
    { id = "X0", event = "close", subject = "T1" },
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "X1", event = "close", subject = "T1" },
]
```

```toml
name = "A refresh after the last outward entry makes the merge fresh again"
base = "merging"
expect = "admitted"
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R0", event = "refresh", subject = "C1" },
    { id = "X1", event = "close", subject = "T1" },
    { id = "R1", event = "refresh", subject = "C1" },
]
```

```toml
name = "Without any refresh the merge is stale"
base = "merging"
expect = "stale"
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
]
```

```toml
name = "The last prepared operations must include the merge"
base = "merging"
expect = "unprepared"
attempt = { cites = ["A1", "P2"] }
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "P2", event = "prepare", subject = "C1", payload = { operations = ["close"] } },
    { id = "R1", event = "refresh", subject = "C1" },
]
```

```toml
name = "Without a prepare entry the binding is absent: the merge is unprepared and nothing more must be cited"
base = "merging"
expect = "unprepared"
attempt = { cites = ["A1"] }
journal = ["A1", { id = "R1", event = "refresh", subject = "C1" }]
```

```toml
name = "A present prepare entry must be cited"
base = "merging"
expect = "uncited"
witnesses = ["P1"]
attempt = { cites = ["A1"] }
```

```toml
name = "A change merges once"
base = "merging"
expect = "once"
journal = [
    "A1",
    { id = "M0", event = "merge", subject = "C1", payload = { message = "Fix login (#7)", squash = true } },
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
]
```

```toml
name = "A draft with green tests waits"
base = "merging"
expect = "green_draft"
set = { "C1.state" = "draft" }
```

```toml
name = "A draft without green tests is blocked by the otherwise line"
base = "merging"
expect = "red_draft"
set = { "C1.state" = "draft" }
passed = []
```

## Default deny and prohibitions

```toml
name = "A prohibited event is denied at the prohibition and by default deny"
base = "merging"
expect = "denied"
sites = [83, 18]
attempt = { event = "forbidden", payload = {} }
```

```toml
name = "An actor without a grant is denied"
base = "merging"
expect = "denied"
sites = [18]
attempt = { actor = "host" }
```

## Closing the ticket

```toml
name = "A ticket closes only after its change merged"
base = "merging"
expect = "unmerged_ticket"
set = { "A1.about" = "T1" }
attempt = { event = "close", subject = "T1", payload = {} }
```

```toml
name = "A ticket whose change merged closes"
base = "merging"
expect = "admitted"
set = { "A1.about" = "T1", "C1.state" = "merged" }
attempt = { event = "close", subject = "T1", payload = {} }
```

```toml
name = "The merge entry of the ticket's change must be cited"
base = "merging"
expect = "uncited"
witnesses = ["M0"]
set = { "A1.about" = "T1", "C1.state" = "merged" }
attempt = { event = "close", subject = "T1", payload = {} }
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "M0", event = "merge", subject = "C1", payload = { message = "Fix login (#7)", squash = true } },
]
```

```toml
name = "Only the last merge entry of the ticket's change must be cited"
base = "merging"
expect = "uncited"
witnesses = ["M1"]
set = { "A1.about" = "T1", "C1.state" = "merged" }
attempt = { event = "close", subject = "T1", payload = {}, cites = ["A1", "M0"] }
journal = [
    "A1",
    { id = "M0", event = "merge", subject = "C1", payload = { message = "Fix login (#7)", squash = true } },
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "M1", event = "merge", subject = "C1", payload = { message = "Fix login (#7)", squash = true } },
]
```

```toml
name = "The cited merge entry closes the ticket"
base = "merging"
expect = "admitted"
set = { "A1.about" = "T1", "C1.state" = "merged" }
attempt = { event = "close", subject = "T1", payload = {}, cites = ["A1", "M0"] }
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "M0", event = "merge", subject = "C1", payload = { message = "Fix login (#7)", squash = true } },
]
```

```toml
name = "The classifier reaches a ticket's change"
base = "merging"
expect = "unmerged_ticket"
contributions = ["closed_change"]
set = { "A1.about" = "T1", "C1.state" = "closed" }
attempt = { event = "close", subject = "T1", payload = {} }
```

```toml
name = "A ticket whose change is a draft with green tests contributes the wait"
base = "merging"
expect = "unmerged_ticket"
contributions = ["green_draft"]
set = { "A1.about" = "T1", "C1.state" = "draft" }
attempt = { event = "close", subject = "T1", payload = {} }
```

```toml
name = "A ticket closes once"
base = "merging"
expect = "once"
set = { "A1.about" = "T1", "C1.state" = "merged" }
attempt = { event = "close", subject = "T1", payload = {} }
journal = [
    "A1",
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "X1", event = "close", subject = "T1" },
]
```

## Notes and the guard for any event

```toml
name = "A note on a chore ticket asks a question"
base = "merging"
expect = "chore_note"
attempt = { event = "note", subject = "T1", payload = {} }
```

```toml
name = "A note on a change reads no ticket field, and the host's block does not apply to the agent"
base = "merging"
expect = "admitted"
attempt = { event = "note", subject = "C1", payload = {} }
```

```toml
name = "The host notes a chore ticket without the agent's question"
base = "merging"
expect = "admitted"
attempt = { actor = "host", event = "note", subject = "T1", payload = {} }
```

```toml
name = "The host may not note a change"
base = "merging"
expect = "change_note"
attempt = { actor = "host", event = "note", subject = "C1", payload = {} }
```

```toml
name = "An open bug blocks a merge"
base = "merging"
expect = "open_bug"
set = { "T1.kind" = "bug" }
```

```toml
name = "A closed bug does not block a merge"
base = "merging"
expect = "admitted"
set = { "T1.kind" = "bug" }
journal = [
    "A1",
    { id = "X1", event = "close", subject = "T1" },
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
]
```

```toml
name = "Notes ignore open bugs"
base = "merging"
expect = "admitted"
set = { "T1.kind" = "bug" }
attempt = { event = "note", subject = "T1", payload = {} }
```

```toml
name = "A note cites the last outward entry about its subject"
base = "merging"
expect = "uncited"
witnesses = ["X1"]
set = { "T1.kind" = "bug" }
attempt = { event = "note", subject = "T1", payload = {}, cites = ["A1", "P1", "X0"] }
journal = [
    "A1",
    { id = "X0", event = "close", subject = "T1" },
    { id = "P1", event = "prepare", subject = "C1", payload = { operations = ["merge"] } },
    { id = "R1", event = "refresh", subject = "C1" },
    { id = "X1", event = "close", subject = "T1" },
]
```
