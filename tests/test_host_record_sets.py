"""A host value or a host function of an optional type that gives a set of records (docs/language-reference.md §4.13): a snapshot gives `null` or a table of its records, `exists` and `missing` tell no set from an empty one, also through an `if` or a `??`, and a read of the records under a guard reads none where there is no set (§5.3)."""

from __future__ import annotations

import json
import unittest

from test_project import ProjectCase

MODEL = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    nope    blocked

contract probe
    actors: user
    default deny: denied
    events: counted, none, there, every, plain, chosen

entity Item:
    id: int identity
    n: int

state items: set[Item]

describe Source:
    host found(k: int): set[Item]?
    host extra: set[Item]?

event counted(k: int) by user:
    requires:
        count(found(k) ?? {}) == 1  else bad

event none(k: int) by user:
    requires:
        count(found(k) ?? {}) == 0  else bad

event there(k: int) by user:
    requires:
        exists found(k)  else bad

event every(k: int) by user:
    requires:
        exists found(k)  else bad
        all i in found(k):
            i.n > 1
        else nope

event plain() by user:
    requires:
        missing extra or count(extra) > 0  else bad

event chosen(c: bool) by user:
    requires:
        exists (if c then found(1) else found(2))  else bad
"""

FOUND = [[1, {"1": {"n": 5}}], [2, None], [3, {}]]


def attempt(event: str, host: dict, **args: object) -> dict:
    return {
        "state": {"items": {}},
        "host": host,
        "attempt": {"actor": "user", "event": event, "args": args},
    }


class OptionalSets(ProjectCase):
    def decide(self, event: str, host: dict, **args: object) -> tuple[int, str]:
        files = {
            "root.vard": MODEL,
            "attempt.json": json.dumps(attempt(event, host, **args)),
        }
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, (out + err).strip()

    def decides(self, event: str, host: dict, **args: object) -> str:
        code, said = self.decide(event, host, **args)
        if code == 0:
            return "admitted"
        self.assertNotIn("could not decide", said)
        return said.split("refused ", 1)[1].split(" ", 1)[0]

    def test_the_model_runs(self):
        code, out, err = self.run_in({"root.vard": MODEL}, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cannot run yet", out)

    def test_no_set_counts_no_record(self):
        host = {"found": FOUND, "extra": None}
        self.assertEqual(self.decides("counted", host, k=1), "admitted")
        self.assertEqual(self.decides("counted", host, k=2), "bad")
        self.assertEqual(self.decides("counted", host, k=3), "bad")
        self.assertEqual(self.decides("none", host, k=1), "bad")
        self.assertEqual(self.decides("none", host, k=2), "admitted")
        self.assertEqual(self.decides("none", host, k=3), "admitted")

    def test_exists_tells_no_set_from_an_empty_one(self):
        host = {"found": FOUND, "extra": None}
        self.assertEqual(self.decides("there", host, k=1), "admitted")
        self.assertEqual(self.decides("there", host, k=2), "bad")
        self.assertEqual(self.decides("there", host, k=3), "admitted")

    def test_a_guarded_read_of_the_records(self):
        host = {"found": FOUND, "extra": None}
        self.assertEqual(self.decides("every", host, k=1), "admitted")
        self.assertEqual(self.decides("every", host, k=2), "bad")
        one = {"found": [[1, {"1": {"n": 1}}]], "extra": None}
        self.assertEqual(self.decides("every", one, k=1), "nope")
        self.assertEqual(self.decides("every", host, k=3), "admitted")

    def test_a_value_without_parameters(self):
        found = {"found": FOUND}
        self.assertEqual(self.decides("plain", found | {"extra": None}), "admitted")
        self.assertEqual(self.decides("plain", found | {"extra": {}}), "bad")
        one = {"extra": {"1": {"n": 1}}}
        self.assertEqual(self.decides("plain", found | one), "admitted")

    def test_exists_of_an_if(self):
        host = {"found": FOUND, "extra": None}
        self.assertEqual(self.decides("chosen", host, c=True), "admitted")
        self.assertEqual(self.decides("chosen", host, c=False), "bad")

    def test_a_row_that_the_host_forgot_is_an_evaluation_error(self):
        code, said = self.decide("there", {"found": FOUND, "extra": None}, k=4)
        self.assertEqual(code, 2, said)
        self.assertIn("an evaluation error", said)

    def test_a_scenario_states_no_set_with_absent(self):
        scenario = (
            "\ngiven found(1) == {Item(id: 1, n: 5)}\n"
            "given found(2) == absent\n"
            "given extra == absent\n\n"
            'scenario "No set":\n'
            "    when there(k: 1) by user\n"
            "    then admitted\n"
            "    refused bad if k == 2\n"
        )
        code, out, err = self.run_in(
            {"root.vard": MODEL + scenario}, ".", "scenarios", "root.vard"
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 of 1 scenarios pass", out + err)


# Each event reads an optional set of records in another place: a defining line, a comparison, a name that hides the host value, a qualified name, a `let`, a definition, a branch that never runs, an argument of an action and of a code, and an empty fallback.
PLACES = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    wrong(xs: set[Item]?)  blocked

contract probe
    actors: user
    default deny: denied
    events: replaced, same, shadowed, qualified, aliased, defined, dead, used, refused, emptied, audited

entity Item:
    id: int identity
    n: int

state items: set[Item]

describe Source:
    host found(k: int): set[Item]?
    host extra: set[Item]?
    host second: set[Item]?
    action use(xs: set[Item]?)
    action audit(xs: set[Item])

let the(k: int) = found(k)

event replaced() by user:
    ensures:
        after.items == extra?

event same() by user:
    ensures:
        before.items == extra?

event shadowed(extra: int?) by user:
    requires:
        exists extra  else bad

event qualified() by user:
    requires:
        missing Source.extra  else bad

event aliased(k: int) by user:
    let picked = found(k)
    requires:
        missing picked  else bad

event defined(k: int) by user:
    requires:
        missing the(k)  else bad

event dead() by user:
    requires:
        exists (if false then second else extra)  else bad

event used() by user:
    effects:
        use(extra)

event refused() by user:
    requires:
        false  else wrong(extra)

event emptied() by user:
    ensures:
        after.items == (extra ?? {})

event audited(k: int) by user:
    effects:
        audit(found(k) ?? {})
"""

ONE = {"1": {"n": 4}}


class Places(ProjectCase):
    def run_on(
        self, command: str, event: str, host: dict, args: dict | None = None, **more
    ) -> dict:
        snapshot = attempt(event, host, **(args or {})) | more
        files = {"root.vard": PLACES, "s.json": json.dumps(snapshot)}
        _, out, _ = self.run_in(files, ".", command, "--json", "root.vard", "s.json")
        return json.loads(out.strip().splitlines()[-1])

    def decides(self, event: str, host: dict, **args: object) -> str:
        found = self.run_on("decide", event, host, args=args)
        self.assertIsNone(found["error"])
        return found["code"] or found["decision"]

    def test_the_model_runs(self):
        code, out, err = self.run_in({"root.vard": PLACES}, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cannot run yet", out)

    def test_a_defining_line_holds_for_no_set(self):
        before = {"state": {"items": ONE}}
        for extra, after, result in (
            (None, {}, "nonconforming"),
            (None, ONE, "nonconforming"),
            ({}, {}, "conforms"),
            (ONE, ONE, "conforms"),
        ):
            with self.subTest(extra=extra, after=after):
                found = self.run_on(
                    "verify",
                    "replaced",
                    {"extra": extra},
                    after={"items": after},
                    **before,
                )
                self.assertEqual(found["result"], result)

    def test_the_model_step_gives_no_state_for_no_set(self):
        import tempfile
        from pathlib import Path

        from vard import application
        from vard.schema import Schema
        from vard.step import Steps

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "root.vard")
            path.write_text(PLACES)
            steps = Steps(Schema(application.load(str(path))))
            snapshot = attempt("replaced", {"extra": None})
            snapshot["state"] = {"items": ONE}
            found = steps.step(snapshot)
        self.assertIsNone(found.after)
        self.assertIsNotNone(found.problem)

    def test_a_comparison_with_no_set(self):
        for extra, result in ((None, "nonconforming"), ({}, "conforms")):
            with self.subTest(extra=extra):
                found = self.run_on(
                    "verify", "same", {"extra": extra}, after={"items": {}}
                )
                self.assertEqual(found["result"], result)

    def test_a_parameter_hides_the_host_value(self):
        self.assertEqual(self.decides("shadowed", {"extra": None}, extra=1), "admitted")
        self.assertEqual(self.decides("shadowed", {"extra": {}}), "bad")

    def test_a_name_that_stands_for_the_set(self):
        absent = {"found": [[1, None], [2, {}]], "extra": None}
        given = {"found": [[1, None], [2, {}]], "extra": {}}
        self.assertEqual(self.decides("qualified", absent), "admitted")
        self.assertEqual(self.decides("qualified", given), "bad")
        for event in ("aliased", "defined"):
            with self.subTest(event=event):
                self.assertEqual(self.decides(event, absent, k=1), "admitted")
                self.assertEqual(self.decides(event, absent, k=2), "bad")

    def test_a_branch_that_never_runs_is_not_read(self):
        self.assertEqual(self.decides("dead", {"extra": {}}), "admitted")
        self.assertEqual(self.decides("dead", {"extra": None}), "bad")

    def test_no_set_as_an_argument(self):
        for extra, call, value in ((None, "use(absent)", None), ({}, "use({})", [])):
            with self.subTest(extra=extra):
                found = self.run_on(
                    "verify", "used", {"extra": extra}, after={"items": {}}
                )
                self.assertEqual(found["effects"], [call])
                refused = self.run_on("decide", "refused", {"extra": extra})
                self.assertEqual(refused["arguments"][0]["values"], {"xs": value})

    def test_an_empty_fallback_as_a_set_of_records(self):
        state = {"state": {"items": ONE}}
        found = self.run_on(
            "verify", "emptied", {"extra": None}, after={"items": {}}, **state
        )
        self.assertEqual(found["result"], "conforms")
        found = self.run_on(
            "verify", "emptied", {"extra": None}, after={"items": ONE}, **state
        )
        self.assertEqual(found["result"], "nonconforming")
        host = {"found": [[1, None], [2, {"3": {"n": 1}}]]}
        for k, call in ((1, "audit({})"), (2, "audit({3})")):
            with self.subTest(k=k):
                found = self.run_on(
                    "verify", "audited", host, args={"k": k}, after={"items": {}}
                )
                self.assertEqual(found["effects"], [call])


if __name__ == "__main__":
    unittest.main()
