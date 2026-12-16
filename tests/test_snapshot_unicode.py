"""A lone surrogate in a snapshot: a JSON escape such as `\\ud800` gives a text that
UTF-8 cannot encode, which the printed snapshot needs. Every snapshot reports it at
its place, as an error of the snapshot, before it writes one."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from vard import decide, verify
from vard.parse import parse_text
from vard.snapshot import SnapshotError, to_relations

MODEL = """\
describe Docs

codes:
    nope  blocked

contract docs
    actors: staff
    default deny: nope
    events: rename

entity Doc:
    id: int identity
    title: text
    body: json

state docs: set[Doc]

event rename(id: int, title: text) by staff:
    requires:
        exists before.docs[id]  else nope
"""

CONTRACT = """\
# Probe

```contract
contract probe
    actors: spec
    default deny: blocked
    missing citation: blocked

codes:
    blocked  blocked

entity Feature:
    note: text

events:
    ready(Feature)
```
"""

SURROGATE = "unpaired surrogate, which UTF-8 cannot encode"


def doc(title: str = "a", body: object = 1) -> dict:
    return {"title": title, "body": body}


class AppSnapshots(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = str(Path(tmp.name, "docs.vard"))
        Path(self.model).write_text(MODEL)

    def test_a_state_reports_the_place_of_a_lone_surrogate(self):
        for docs, place in (
            ({"1": doc(title="\ud800")}, "state.docs.1.title holds an"),
            ({"1": doc(body=["\udc00"])}, "state.docs.1.body[0] holds an"),
            ({"\ud800": doc()}, "state.docs has a key with an"),
        ):
            with self.subTest(place):
                # json.dumps writes the surrogate as its escape, as a host's JSON may.
                text = json.dumps({"state": {"docs": docs}})
                decision = decide.decide(self.model, text, state=True)
                self.assertEqual(
                    (decision.decision, decision.error),
                    ("error", f"{place} {SURROGATE}"),
                )

    def test_an_attempt_reports_a_lone_surrogate(self):
        attempt = {
            "actor": "staff",
            "event": "rename",
            "args": {"id": 1, "title": "\ud800"},
        }
        text = json.dumps({"state": {"docs": {"1": doc()}}, "attempt": attempt})
        decision = decide.decide(self.model, text)
        self.assertEqual(
            (decision.decision, decision.error),
            ("error", f"attempt.args.title holds an {SURROGATE}"),
        )

    def test_an_attempt_reports_a_lone_surrogate_in_its_event(self):
        # The event chooses the program before the relations read the snapshot.
        attempt = {"actor": "staff", "event": "\ud800", "args": {"id": 1, "title": "a"}}
        text = json.dumps({"state": {"docs": {"1": doc()}}, "attempt": attempt})
        decision = decide.decide(self.model, text)
        self.assertEqual(
            (decision.decision, decision.error),
            ("error", f"attempt.event holds an {SURROGATE}"),
        )

    def test_verify_reports_a_performed_effect_with_a_lone_surrogate(self):
        attempt = {"actor": "staff", "event": "rename", "args": {"id": 1, "title": "a"}}
        state = {"docs": {"1": doc()}}
        text = json.dumps(
            {"state": state, "attempt": attempt, "after": state, "effects": ["\ud800"]}
        )
        verdict = verify.check(self.model, text)
        self.assertEqual(
            (verdict.result, verdict.error),
            ("error", f"effects[0] holds an {SURROGATE}"),
        )

    def test_a_surrogate_pair_is_one_character(self):
        text = json.dumps({"state": {"docs": {"1": doc(title="\U0001f600")}}})
        self.assertIn("\\ud83d\\ude00", text)
        decision = decide.decide(self.model, text, state=True)
        self.assertEqual((decision.decision, decision.error), ("admitted", None))

    def test_a_deeply_nested_json_value_is_checked(self):
        # As deep as Python's recursion limit, which a recursive walk would reach.
        depth = sys.getrecursionlimit()
        nested = "[" * depth + "{}" + "]" * depth
        text = '{"state": {"docs": {"1": {"title": "a", "body": %s}}}}'
        decision = decide.decide(self.model, text % nested, state=True)
        self.assertEqual((decision.decision, decision.error), ("admitted", None))
        decision = decide.decide(
            self.model, text % nested.replace("{}", '"\\ud800"'), state=True
        )
        place = "state.docs.1.body" + "[0]" * depth
        self.assertEqual(
            (decision.decision, decision.error),
            ("error", f"{place} holds an {SURROGATE}"),
        )


class ContractSnapshots(unittest.TestCase):
    def test_a_contract_snapshot_reports_the_place_of_a_lone_surrogate(self):
        contract = parse_text(CONTRACT, "probe.md")
        for snapshot, place in (
            ({"Feature": {"f": {"note": "\udc00"}}}, "Feature.f.note holds an"),
            ({"Feature": {"\ud800": {"note": "a"}}}, "Feature has a key with an"),
        ):
            with self.subTest(place):
                with self.assertRaises(SnapshotError) as caught:
                    to_relations(contract, snapshot)
                self.assertEqual(str(caught.exception), f"{place} {SURROGATE}")


if __name__ == "__main__":
    unittest.main()
