"""An evaluation error of a transition beats a mismatch, and an event with one has no effects (docs/language-reference.md §5.4, §6): what `vard verify` answers where the response leaves out a computed field whose value is in error, and where a loop of `effects:` reads an item in error."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: total, pay_all, pay_one, pick, patch, build

codes:
    denied blocked

describe Sink:
    action pay(n: decimal(9, 2))

event total(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    returns:
        result: decimal(9, 2) = round(d / z, 2)

event pay_all(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    effects:
        all n in [round(d / z, 2)]:
            pay(n)

entity Box:
    id: int identity
    n: decimal(9, 2)

state boxes: set[Box]

event pick(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    returns:
        out: Box = if d / z > 0 then before.boxes[1] else before.boxes[1]
    requires:
        exists before.boxes[1] else denied

event patch(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    returns:
        out: Box? = before.boxes[1] with (n: round(d / z, 2))

event build(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    returns:
        out: Box = Box(id: 1, n: round(d / z, 2))

event pay_one(d: decimal(4, 1), z: decimal(4, 1)) by staff:
    returns:
        result: decimal(9, 2) = round(d / z, 2)
    effects:
        pay(1)
"""

SCENARIO = """\
```toml
# base: one
state = { boxes = {} }
host = {}
attempt = { actor = "staff", event = "pay_one", args = { d = "1.5", z = "@Z@" } }
```

```toml
name = "The effects of the attempt"
base = "one"
expect = "admitted"
transition = "@TRANSITION@"
effects = @EFFECTS@
```
"""


class Verify(ProjectCase):
    def verify(
        self, event: str, z: str, response: dict, state: dict | None = None
    ) -> tuple[int, dict]:
        attempt = {"actor": "staff", "event": event, "args": {"d": "1.5", "z": z}}
        held = state or {"boxes": {}}
        snapshot = {"state": held, "host": {}, "attempt": attempt}
        full = snapshot | {"after": held, "response": response, "effects": []}
        files = {"root.vard": MODEL, "attempt.json": json.dumps(full)}
        code, out, err = self.run_in(
            files, ".", "verify", "--json", "root.vard", "attempt.json"
        )
        return code, json.loads(out) if out.strip() else {"stderr": err}

    def test_a_response_without_a_computed_field_in_error_is_an_error(self):
        code, said = self.verify("total", "0", {})
        self.assertEqual(code, 1, said)
        self.assertEqual(
            (said["transition"], said["sites"]), ("error", ["root.vard:16"])
        )
        # Without the error the field that the response leaves out is a mismatch.
        code, said = self.verify("total", "2", {})
        self.assertEqual(code, 1, said)
        self.assertEqual(said["transition"], "mismatch")
        code, said = self.verify("total", "2", {"result": "0.75"})
        self.assertEqual(code, 0, said)

    def test_a_response_without_a_computed_record_in_error_is_an_error(self):
        # The error is in the choice of the record, or in a field that the line builds.
        boxes = {"boxes": {"1": {"n": "2.00"}}}
        given = {"out": {"id": 1, "n": "2.00"}}
        for event in ("pick", "patch", "build"):
            with self.subTest(event=event):
                for response in ({}, given):
                    code, said = self.verify(event, "0", response, boxes)
                    self.assertEqual((code, said["transition"]), (1, "error"), said)
                code, said = self.verify(event, "2", {}, boxes)
                self.assertEqual(said["transition"], "mismatch", said)
        # Without record 1, `patch` owes no record, and the field that its line builds is read all the same.
        for response in ({}, given):
            code, said = self.verify("patch", "0", response)
            self.assertEqual((code, said["transition"]), (1, "error"), said)
        code, said = self.verify("patch", "2", {})
        self.assertEqual((code, said["transition"]), (0, "conforms"), said)

    def test_an_event_with_an_evaluation_error_has_no_effects(self):
        code, said = self.verify("pay_all", "0", {})
        self.assertEqual(code, 1, said)
        self.assertEqual((said["transition"], said["effects"]), ("error", []))
        code, said = self.verify("pay_all", "2", {})
        self.assertEqual(
            (said["transition"], said["effects"]), ("conforms", ["pay(0.75)"])
        )

    def test_a_scenario_reads_no_effects_of_a_transition_in_error(self):
        # The error is in the response, and the effect does not read it.
        for z, transition, effects, passes in (
            ("0", "error", '["pay(1)"]', False),
            ("0", "error", "[]", True),
            ("2", "mismatch", '["pay(1)"]', True),
        ):
            with self.subTest(z=z, effects=effects):
                text = SCENARIO.replace("@Z@", z).replace("@TRANSITION@", transition)
                files = {"root.vard": MODEL, "s.md": text.replace("@EFFECTS@", effects)}
                code, out, err = self.run_in(
                    files, ".", "scenarios", "root.vard", "s.md"
                )
                self.assertEqual(code == 0, passes, out + err)


if __name__ == "__main__":
    unittest.main()
