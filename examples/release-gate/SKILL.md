---
name: release-gate
description: >
  Merge one reviewed pull request: check that a passing review covers its exact head, that its checks
  pass on that head, and that an authority grant covers the merge, then merge it with the configured
  strategy and delete its branch.
---

# Release gate

This skill merges one pull request that someone has already reviewed. The prose says how to do it; the `contract` blocks state what a checker refuses. Each block, taken in order, forms one contract, and `vard decide` decides an attempt by it.

## Inputs

The coordinator assigns one pull request and supplies a grant: the authority to perform named operations on it. A grant comes from an operator message or from a coordinator assignment. The repository configuration names the merge strategy and the release branch.

```contract
contract release_gate
    actors: agent, reviewer, operator, host
    default deny: contract_violation rule "GATE-CARD"
    missing citation: requirement_unmet rule "GATE-CITES"

type Strategy: "squash" | "merge" | "rebase"

one assignment?:
    targets: list[PullRequest]
    grant: Grant?

one config:
    strategy: Strategy?
    release_branch: text?

record Grant by host about PullRequest:     # the host records the supplied authority claim
    source: text
    head: sha?
    strategy: Strategy?
    operations: list[text]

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

events:
    merged(PullRequest)  operation "merge"  carries strategy: text?, commit_subject: text?
    branch_deleted(PullRequest)  operation "merge"
    revalidated(PullRequest)
    review_report(PullRequest)

group mutation: merged, branch_deleted

checks:
    strategy_available on PullRequest
```

```contract
let review_of(pr: PullRequest) = latest(ReviewReport, about: pr)
let check_of(pr: PullRequest) = latest(CheckResult, about: pr)

let trusted(g: Grant) = g.source in ["operator message", "coordinator assignment"]
let fresh = latest(revalidated) after latest(mutation)
```

```contract
codes:
    assignment_invalid                                               blocked
    contract_violation                                               blocked
    review_required(pr: PullRequest)                                 blocked
    review_failed(review: ReviewReport)                              blocked
    review_stale(covered: sha, head: sha)                            blocked
    wait                                                             wait
    check_failure                                                    blocked
    authority_required                                               blocked
    release_authority_required(branch: text?)                        blocked
    grant_head_drift(granted: sha?, head: sha)                       blocked
    grant_strategy_drift(granted: Strategy?, configured: Strategy?)  blocked
    configuration_required                                           blocked
    requirement_unmet                                                blocked
```

## Roles

The agent never writes a review of its own work. A review comes from the reviewer.

```contract
never:
    rule "GATE-ROLE-01"
    review_report
```

## Authority

Every operation needs the assignment, and every operation that changes the repository needs a trusted grant that names it. Cite the grant with the operation. A merge into the release branch needs a grant from an operator message.

```contract
guard for any(x):
    rule "GATE-ASSIGN-01"
    requires:
        exists assignment  else assignment_invalid
        x in assignment.targets?  else contract_violation

evidence for mutation(x):
    rule "GATE-AUTH-01"
    grant = assignment.grant  else authority_required

guard for mutation(x):
    rule "GATE-AUTH-01"
    requires:
        trusted(grant)  else authority_required
        attempt.operation in grant.operations  else authority_required

guard for mutation(x):
    rule "GATE-RELEASE-01"
    when x.base == config.release_branch?:
        requires:
            grant.source == "operator message"  else release_authority_required(config.release_branch)
```

## Merge

Before a change to the repository, read the pull request's state again and record that you did. Merge only an open pull request whose latest review passes and covers its exact head, and whose latest checks ran on that head and pass. Wait while the checks are pending. Cite the review and the check result with the merge. When the grant names a head, it must be the pull request's head. Merge each pull request once.

```contract
guard for mutation(x):
    rule "GATE-FRESH-01"
    requires:
        fresh  else contract_violation
        not already_recorded  else contract_violation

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

## Strategy

Merge with the configured strategy; when the configuration names none, any available strategy is allowed. A squash merge's commit subject is the pull request's title followed by its number.

```contract
guard for merged(pr):
    rule "GATE-STRATEGY-01"
    requires:
        passes(pr, strategy_available)  else configuration_required
    when exists config.strategy:
        requires:
            grant.strategy? == config.strategy  else grant_strategy_drift(grant.strategy, config.strategy)
            attempt.payload.strategy? == config.strategy  else contract_violation
    when config.strategy? == "squash":
        requires:
            attempt.payload.commit_subject? == "{pr.title} (#{pr.number})"  else contract_violation
```

## After the merge

Delete the pull request's branch only after the merge. Revalidation is bookkeeping and changes nothing outside.

```contract
event branch_deleted(pr) by agent:
    rule "GATE-BRANCH-01"
    requires:
        recorded(merged, about: pr)  else requirement_unmet

event revalidated(pr) by agent:
    rule "GATE-CARD"
```
