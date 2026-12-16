# Engines probe

A contract for the evaluator, which decides an attempt of a contract from the typed tree. `tests/test_evaluator.py` holds the snapshots and has the evaluator decide each, and `tests/scenarios/engines.json` holds the answers, which were recorded while a lowering to Soufflé gave the same ones. The contract has a line for each construct that the evaluator reads and that the release gate and the lowering probe leave out: the arguments of codes with each form of value, a truth value compared with a condition, `all` over a list of numbers, of truth values, and of a kind, with its witnesses, a `when` inside `requires:`, an `otherwise:` scope, reads through a call, a `let` that reads another, and two reports.

The contract states no rule of a product, and the probe has no scenarios of its own.

```contract
contract engines
    actors: agent, host
    default deny: denied rule "E-DENY"
    missing citation: uncited

codes:
    denied                                                blocked
    uncited                                               blocked
    no_grant(event: text, who: text, unreviewed: bool, verdict: text?)  blocked
    no_review(grant: Grant?, level: int?, note: text?)    blocked
    closed(open: bool, pages: int, title: text)           blocked
    bad_message                                           blocked
    not_forced                                            blocked
    labelled                                              blocked
    out_of_scope                                          blocked
    wrong_desk                                            blocked
    lax                                                   blocked
    stale                                                 blocked
    unprepared                                            blocked
    once                                                  blocked
    low_level(level: int, strict: bool)                   blocked
    bad_sizes(limit: int)                                 blocked
    bad_flags                                             blocked
    unclear                                               blocked
    untidy                                                blocked
    early                                                 blocked
    odd_round                                             blocked
    unjudged                                              wait
    disagrees                                             blocked
    idle                                                  blocked
    quiet                                                 question
    loud(first: bool)                                     question
    other(pages: int)                                     wait
    bug_open                                              blocked
    doc_comment                                           blocked
    plain                                                 blocked
    c_holds                                               blocked
    c_fixed                                               blocked
    c_less                                                blocked
    c_among                                               blocked
    c_select                                              blocked
    c_list                                                blocked
    c_agrees                                              blocked
    c_notes                                               blocked
    c_tags                                                blocked
    c_empty                                               blocked
    c_call                                                blocked
    c_any                                                 blocked
    c_pages                                               blocked
    held                                                  wait
    far                                                   question

type Target: Doc | Task

one config:
    strict: bool
    limit: int

one desk?:
    owner: text

entity Doc:
    title: text
    pages: int
    open: bool
    task: Task?
    tags: list[text]
    sizes: list[int]
    flags: list[bool]

entity Task:
    kind: "bug" | "chore"
    notes: list[text]

record Grant by host about Target:
    scopes: list[text]
    level: int

record Review by host about Doc:
    verdict: text

events:
    publish(Doc)  operation "publish"  carries message: text, force: bool, labels: list[text], copies: int?
    archive(Task)  operation "archive"
    comment(Target)
    prepare(Doc)  carries operations: list[text], round: int, by: text?, done: bool?
    refresh(Doc)
    banned(Doc)

group outward: publish, archive

checks:
    lint on Doc

judgments:
    clear by host

let about_doc(subject: Entity, wanted: bool) = (subject is Doc and subject.open == wanted) or some(d: Doc where d.task? == subject and d.open == wanted)
let level_of(g: Grant) = g.level
let ready = recorded(refresh)
let same(a: Doc, b: Doc) = a.pages == b.pages

evidence for outward(x):
    rule "E-GRANT"
    grant = latest(Grant, about: x)  else no_grant(attempt.event, attempt.actor, missing grant, "{attempt.actor} has none")

never:
    rule "E-NEVER"
    banned

event publish(d) by agent:
    rule "E-PUBLISH"
    evidence:
        review = latest(Review, about: d)  else no_review(grant, grant.level, "level {grant.level}")
    let prep = latest(prepare, about: d)
    let level = level_of(grant)
    requires:
        d.open == true  else closed(d.open, d.pages, "{d.title} has {d.pages} pages")
        attempt.payload.message == "{d.title} ({d.pages})"  else bad_message
        attempt.payload.force == (review.verdict == "pass")  else not_forced
        "draft" not in attempt.payload.labels  else labelled
        attempt.operation in grant.scopes  else out_of_scope
        missing desk or desk.owner == "ops"  else wrong_desk
        config.strict == false or count(d.tags) >= 2  else lax
        latest(refresh) after latest(outward)  else stale
        "publish" in prep.operations?  else unprepared
        not already_recorded  else once
        level >= config.limit  else low_level(level, config.strict)
        all s in d.sizes where s > 0:
            s <= config.limit
            s != 3
        else bad_sizes(config.limit)
        all f in d.flags:
            f == true
        else bad_flags
        all t: Task where t.kind == "bug":
            judged(t, clear)
        else unclear
        d.open or some(t: Task)  else c_holds
        config.strict or false  else c_fixed
        d.title in [] or d.pages < 100  else c_less
        prep.by? in ["ann", "bob"] or config.limit < 9  else c_among
        latest(prepare, about: d).round? > 0 or config.limit < 9  else c_select
        "publish" in latest(prepare, about: d).operations? or config.limit < 9  else c_list
        prep.done? == (d.pages > 10) or config.limit < 9  else c_agrees
        "x" in d.task.notes? or config.limit < 9  else c_notes
        attempt.payload.message != ""  else c_empty
        (exists latest(Grant, about: d) and level_of(latest(Grant, about: d)) > 0 and exists latest(prepare, about: d) and same(latest(prepare, about: d).subject, d)) or config.limit < 9  else c_call
        all tag in d.tags:
            tag != review.verdict
        else c_tags
        when attempt.payload.copies? > 1:
            passes(d, lint)  else untidy
            prep.round? >= attempt.payload.copies  else early
        when exists prep:
            prep.round in [1, 2, 3]  else odd_round
    outcomes:
        not judged(d, clear)  => unjudged
        review.verdict == "hold"  => held
    citations:
        review
    when exists prep:
        citations:
            prep

event archive(t) by agent:
    rule "E-ARCHIVE"
    let:
        doc = last.subject
        last = latest(publish where it.subject.task == t)
        any = latest(outward where it.subject == t)
    requires:
        ready  else idle
        some(d: Doc where d.task? == t)  else plain
        some(e: Entity where e is Doc and e.open == true) and t is Entity  else c_any
        all e: Target where e is Doc:
            judged(e, clear)
        else c_pages
        not recorded(outward, about: t)  else once
    when exists last:
        citations:
            last
    when exists any:
        outcomes:
            quiet
    when exists doc and doc.pages > 100:
        outcomes:
            far

guard for publish(x), archive(x):
    rule "E-CLASSIFY"
    outcomes:
        about_doc(x, false) == config.strict  => disagrees
    when about_doc(x, true):
        outcomes:
            x is Doc and x.pages > 10  => loud(attempt.event == publish)
            otherwise  => other(config.limit)

event comment(x) by agent:
    rule "E-COMMENT"
    let last = latest(outward, about: x)
    when x is Task and x.kind == "chore":
        outcomes:
            quiet
    otherwise:
        outcomes:
            plain

event comment(x) by host:
    rule "E-HOST"
    requires:
        x is Task  else doc_comment

guard for any(x):
    rule "E-ANY"
    when attempt.event != comment:
        requires:
            not some(t: Task where t.kind == "bug" and not recorded(archive, about: t))  else bug_open

report summary:
    rule "E-REPORT"
    sections: "Outcome", "Findings"
    empty section: "None"
    status: "done" | "blocked" | "wait"

report brief:
    rule "E-BRIEF"
    sections: "Summary"
```
