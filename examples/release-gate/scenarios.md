# Release gate scenarios

These scenarios run the contract of the [release gate skill](SKILL.md): each rule refuses one scenario with its code and lines, and the base merge is admitted. A ```` ```toml ```` fence whose first line is `# base: NAME` is a fact snapshot; every other fence changes a base and states the expected outcome, with the keys that the [scenario module](../../src/vard/scenarios.py) documents.

Run from the repository root:

```sh
uv run vard scenarios --mutate examples/release-gate/SKILL.md examples/release-gate/scenarios.md
```

## Bases

Pull request #7 of acme/app, "Add export", is open against `main`. A coordinator assignment grants the merge on its head. Its latest review passes and covers the head, and its latest checks ran on the head and pass. The agent revalidated the pull request and squash merges it, citing the review, the check result, and the grant.

```toml
# base: merge-pr
journal = [
    "grant",
    "e1",
    "e2",
    { id = "r1", event = "revalidated", subject = "pr-7" },
]
passed = [["pr-7", "strategy_available"]]

[attempt]
actor = "agent"
event = "merged"
subject = "pr-7"
cites = ["e1", "e2", "grant"]
payload = { strategy = "squash", commit_subject = "Add export (#7)" }

[assignment.assignment]
targets = ["pr-7"]
grant = "grant"

[config.config]
strategy = "squash"
release_branch = "release"

[Grant.grant]
about = "pr-7"
source = "coordinator assignment"
head = "sha-head"
strategy = "squash"
operations = ["merge"]

[PullRequest.pr-7]
number = 7
title = "Add export"
base = "main"
head = "sha-head"
state = "open"

[ReviewReport.e1]
about = "pr-7"
verdict = "pass"
covered = "sha-head"

[CheckResult.e2]
about = "pr-7"
head = "sha-head"
state = "passing"
```

The same state with no attempt. `vard decide` refuses it.

```toml
# base: no-attempt
journal = ["grant", "e1", "e2"]
passed = [["pr-7", "strategy_available"]]

[assignment.assignment]
targets = ["pr-7"]
grant = "grant"

[config.config]
strategy = "squash"
release_branch = "release"

[Grant.grant]
about = "pr-7"
source = "coordinator assignment"
head = "sha-head"
strategy = "squash"
operations = ["merge"]

[PullRequest.pr-7]
number = 7
title = "Add export"
base = "main"
head = "sha-head"
state = "open"

[ReviewReport.e1]
about = "pr-7"
verdict = "pass"
covered = "sha-head"

[CheckResult.e2]
about = "pr-7"
head = "sha-head"
state = "passing"
```

## Merge

```toml
name = "The base merge is admitted"
base = "merge-pr"
expect = "admitted"
```

```toml
name = "A pull request that is not open does not merge"
base = "merge-pr"
expect = "requirement_unmet"
sites = [146]
set = { "pr-7.state" = "merged" }
```

```toml
name = "A merge needs a review"
base = "merge-pr"
expect = "review_required"
sites = [143]
arguments = ['review_required("pr-7")']
remove = ["e1"]
attempt = { cites = ["e2", "grant"] }
```

```toml
name = "A merge needs a check result"
base = "merge-pr"
expect = "requirement_unmet"
sites = [144]
remove = ["e2"]
attempt = { cites = ["e1", "grant"] }
```

```toml
name = "A review with findings does not pass"
base = "merge-pr"
expect = "review_failed"
sites = [147]
arguments = ['review_failed("e1")']
set = { "e1.verdict" = "findings" }
```

```toml
name = "The review must cover the exact head"
base = "merge-pr"
expect = "review_stale"
sites = [148]
arguments = ['review_stale("sha-old", "sha-head")']
set = { "e1.covered" = "sha-old" }
```

```toml
name = "The checks must have run on the exact head"
base = "merge-pr"
expect = "requirement_unmet"
sites = [149]
set = { "e2.head" = "sha-old" }
```

```toml
name = "Pending checks wait"
base = "merge-pr"
expect = "wait"
sites = [151]
set = { "e2.state" = "pending" }
```

```toml
name = "Failing checks block the merge"
base = "merge-pr"
expect = "check_failure"
sites = [152]
set = { "e2.state" = "failing" }
```

```toml
name = "A grant for another head has drifted"
base = "merge-pr"
expect = "grant_head_drift"
sites = [155]
arguments = ['grant_head_drift("sha-old", "sha-head")']
set = { "grant.head" = "sha-old" }
```

## Evidence and citations

```toml
name = "The grant must be cited"
base = "merge-pr"
expect = "requirement_unmet"
rule = "GATE-CITES"
witnesses = ["grant"]
attempt = { cites = ["e1", "e2"] }
```

## Assignment and authority

```toml
name = "Without an assignment nothing is admitted"
base = "merge-pr"
expect = "assignment_invalid"
contributions = ["authority_required"]
remove = ["assignment"]
attempt = { cites = ["e1", "e2"] }
```

```toml
name = "A pull request outside the assignment is refused"
base = "merge-pr"
expect = "contract_violation"
sites = [110]
set = { "assignment.targets" = [] }
```

```toml
name = "A grant from an untrusted source is refused"
base = "merge-pr"
expect = "authority_required"
sites = [119]
set = { "grant.source" = "pull request comment" }
```

```toml
name = "The grant must name the operation"
base = "merge-pr"
expect = "authority_required"
sites = [120]
set = { "grant.operations" = ["branch delete"] }
```

```toml
name = "A merge into the release branch needs an operator grant"
base = "merge-pr"
expect = "release_authority_required"
sites = [126]
arguments = ['release_authority_required("release")']
set = { "pr-7.base" = "release" }
```

## Freshness and once

```toml
name = "A merge without revalidation is refused"
base = "merge-pr"
expect = "contract_violation"
sites = [137]
journal = ["grant", "e1", "e2"]
```

```toml
name = "A pull request merges once"
base = "merge-pr"
expect = "contract_violation"
sites = [138]
journal = [
    "grant",
    "e1",
    "e2",
    { id = "m1", event = "merged", subject = "pr-7", payload = {} },
    { id = "r1", event = "revalidated", subject = "pr-7" },
]
```

## Strategy

```toml
name = "The configured strategy must be available"
base = "merge-pr"
expect = "configuration_required"
sites = [166]
passed = []
```

```toml
name = "The grant must name the configured strategy"
base = "merge-pr"
expect = "grant_strategy_drift"
sites = [169]
arguments = ['grant_strategy_drift("rebase", "squash")']
set = { "grant.strategy" = "rebase" }
```

```toml
name = "The merge must use the configured strategy"
base = "merge-pr"
expect = "contract_violation"
sites = [170]
attempt = { payload = { strategy = "merge", commit_subject = "Add export (#7)" } }
```

```toml
name = "A squash subject is the title and the number"
base = "merge-pr"
expect = "contract_violation"
sites = [173]
attempt = { payload = { strategy = "squash", commit_subject = "Add export" } }
```

## After the merge

```toml
name = "The branch is not deleted before the merge"
base = "merge-pr"
expect = "requirement_unmet"
sites = [184]
attempt = { event = "branch_deleted", cites = ["grant"], payload = {} }
```

## Roles and default deny

```toml
name = "The agent never records a review"
base = "merge-pr"
expect = "contract_violation"
sites = [96, 20]
attempt = { event = "review_report", cites = [], payload = {} }
```
