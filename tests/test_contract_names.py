"""Vard runs a contract whose names hold `__`, and one where two events carry one name with types of two kinds that no block reads together (docs/language-reference.md §2.7). The lowering to Datalog refused both; the evaluator reads a snapshot by its names, so they need no rule."""

from __future__ import annotations

import json

from test_project import ProjectCase

CONTRACT = """\
# Probe

```contract
contract names
    actors: agent
    default deny: denied
    missing citation: uncited

codes:
    denied     blocked
    uncited    blocked
    low        blocked
    short      blocked
    odd        blocked

entity a__b:
    c: int

entity a:
    b__c: text

events:
    add__one(a__b)  carries n: int
    add(a)  carries n: text

event add__one(x) by agent:
    requires:
        attempt.payload.n > 1  else low
        x.c > 0  else odd

event add(y) by agent:
    requires:
        attempt.payload.n != ""  else short
        y.b__c != "x"  else odd
```
"""

# The kind a__b with the field c, and the kind a with the field b__c: two names that a relation of `kind__field` would make one.
WORLD = {"a__b": {"x1": {"c": 3}}, "a": {"y1": {"b__c": "y"}}}


class ContractNames(ProjectCase):
    def decide(self, world: dict, event: str, subject: str, n: object) -> str:
        attempt = {"actor": "agent", "event": event, "subject": subject}
        snapshot = {**world, "attempt": {**attempt, "payload": {"n": n}}}
        files = {"c.md": CONTRACT, "s.json": json.dumps(snapshot)}
        _, out, err = self.run_in(files, ".", "decide", "c.md", "s.json", "--json")
        self.assertEqual(err.count("could not decide"), 0, err)
        return json.loads(out)["code"] or "admitted"

    def test_check_accepts_the_contract(self):
        code, out, err = self.run_in({"c.md": CONTRACT}, ".", "check", "c.md")
        self.assertEqual((code, err), (0, ""), out)

    def test_each_event_reads_its_own_kind_of_n(self):
        self.assertEqual(self.decide(WORLD, "add__one", "x1", 2), "admitted")
        self.assertEqual(self.decide(WORLD, "add__one", "x1", 1), "low")
        self.assertEqual(self.decide(WORLD, "add", "y1", "hi"), "admitted")
        self.assertEqual(self.decide(WORLD, "add", "y1", ""), "short")

    def test_a_field_whose_name_holds_two_underscores_is_its_own(self):
        broken = {"a__b": {"x1": {"c": 0}}, "a": {"y1": {"b__c": "x"}}}
        self.assertEqual(self.decide(broken, "add__one", "x1", 2), "odd")
        self.assertEqual(self.decide(broken, "add", "y1", "hi"), "odd")
        self.assertEqual(self.decide(WORLD, "add", "y1", "hi"), "admitted")

    def test_a_block_of_both_events_cannot_read_n(self):
        both = CONTRACT.replace(
            "event add(y) by agent:",
            "group both: add__one, add\n\nevent both(z) by agent:\n    requires:\n        attempt.payload.n != 0  else short\n\nevent add(y) by agent:",
        )
        code, out, _ = self.run_in({"c.md": both}, ".", "check", "c.md")
        self.assertEqual(code, 1, out)
        self.assertIn("carries `n` as", out)

    def test_a_block_of_both_events_cannot_read_n_through_a_top_level_let(self):
        both = CONTRACT.replace(
            "event add(y) by agent:",
            "let positive = attempt.payload.n == 1\n\ngroup both: add__one, add\n\nevent both(z) by agent:\n    requires:\n        positive  else short\n\nevent add(y) by agent:",
        )
        code, out, _ = self.run_in({"c.md": both}, ".", "check", "c.md")
        self.assertEqual(code, 1, out)
        self.assertIn("`positive` reads `attempt.payload.n`: `add` carries `n` as", out)

    def test_an_event_that_carries_one_name_twice_is_refused(self):
        twice = CONTRACT.replace("carries n: text", "carries n: text, n: int")
        code, out, _ = self.run_in({"c.md": twice}, ".", "check", "c.md")
        self.assertEqual(code, 1, out)
        self.assertIn("event add carries `n` twice", out)
