"""Run `vard decide` as a hook would, and `vard verify` as a host's test would: a
subprocess with a JSON snapshot and an exit code."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import scenarios

ROOT = Path(__file__).resolve().parent.parent
GATE = "examples/release-gate/SKILL.md"
BASES, _ = scenarios.load(str(ROOT / "examples/release-gate/scenarios.md"))
SHOP = "examples/shop/actions.vard"
SHOP_BASES, SHOP_SCENARIOS = scenarios.load(str(ROOT / "examples/shop/scenarios.md"))


def line_of(fragment: str) -> int:
    lines = (ROOT / GATE).read_text().splitlines()
    return next(i for i, line in enumerate(lines, 1) if fragment in line)


def decide(*args: str, stdin: str = "", path: str | None = None):
    return vard("decide", *args, stdin=stdin, path=path)


def vard(command: str, *args: str, stdin: str = "", path: str | None = None):
    env = dict(os.environ)
    if path is not None:
        env["PATH"] = path
    return subprocess.run(
        [sys.executable, "-m", "vard.cli", command, *args],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=env,
        check=False,
    )


def merge_pr() -> dict:
    return copy.deepcopy(BASES["merge-pr"])


def shop(name: str, transition: bool = True) -> dict:
    """The snapshot of a shop scenario; without `transition`, only its attempt."""
    sc = next(s for s in SHOP_SCENARIOS if s["name"] == name)
    snapshot = scenarios.build_model(SHOP_BASES, sc)
    if not transition:
        snapshot.pop("after", None)
        snapshot.pop("response", None)
    return snapshot


def shop_line(event: str, fragment: str) -> str:
    """The site of the first line of a shop event that holds a fragment."""
    lines = (ROOT / SHOP).read_text().splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith(f"event {event}(")
    )
    found = next(
        i for i, line in enumerate(lines[start:], start + 1) if fragment in line
    )
    return f"{SHOP}:{found}"


ON_SALE = (
    "Putting a product on sale sets its status, its launch date, and the update time"
)
ORDERED = "A new order copies the product's terms and stores the amounts they fix"


class Decide(unittest.TestCase):
    def test_an_admitted_attempt_exits_zero_silently(self):
        result = decide(GATE, stdin=json.dumps(merge_pr()))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_a_refusal_exits_two_and_names_its_rule_and_line(self):
        snapshot = merge_pr()
        snapshot["attempt"]["payload"]["commit_subject"] = "Add export"
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(snapshot, f)
        try:
            result = decide(GATE, f.name, "--json")
        finally:
            os.unlink(f.name)
        site = f"{GATE}:{line_of('attempt.payload.commit_subject?')}"
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            f"vard: refused contract_violation (blocked): GATE-STRATEGY-01 at {site}\n",
        )
        self.assertEqual(
            json.loads(result.stdout),
            {
                "decision": "refused",
                "form": "blocked",
                "code": "contract_violation",
                "rules": ["GATE-STRATEGY-01"],
                "sites": [site],
                "witnesses": [],
                "arguments": [],
                "error": None,
            },
        )

    def test_a_refusal_names_its_counterexamples(self):
        snapshot = merge_pr()
        snapshot["attempt"]["cites"] = ["e1", "e2"]
        result = decide(GATE, stdin=json.dumps(snapshot))
        self.assertEqual(result.returncode, 2)
        self.assertIn("refused requirement_unmet (blocked): GATE-CITES", result.stderr)
        self.assertIn("counterexamples: grant", result.stderr)

    def test_a_line_break_of_an_identity_keeps_the_message_on_one_line(self):
        snapshot = merge_pr()
        snapshot["attempt"]["cites"] = ["e1", "e2"]
        snapshot["Grant"] = {"grant\nline": snapshot["Grant"]["grant"]}
        snapshot["assignment"]["assignment"]["grant"] = "grant\nline"
        snapshot["journal"] = [
            "grant\nline" if name == "grant" else name for name in snapshot["journal"]
        ]
        result = decide(GATE, "--json", stdin=json.dumps(snapshot))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["witnesses"], ["grant\nline"])
        self.assertEqual(result.stderr.count("\n"), 1)
        self.assertTrue(result.stderr.endswith("counterexamples: grant\\nline\n"))

    def test_a_refusal_names_the_arguments_of_its_code(self):
        snapshot = merge_pr()
        snapshot["ReviewReport"]["e1"]["covered"] = "sha-old"
        result = decide(GATE, "--json", stdin=json.dumps(snapshot))
        site = f"{GATE}:{line_of('else review_stale')}"
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            f"vard: refused review_stale (blocked): GATE-MERGE-01 at {site}; "
            'arguments: covered = "sha-old", head = "sha-head"\n',
        )
        self.assertEqual(
            json.loads(result.stdout)["arguments"],
            [{"site": site, "values": {"covered": "sha-old", "head": "sha-head"}}],
        )

    def test_every_failure_to_decide_exits_two(self):
        cases = (
            ("not JSON", (GATE,), "{", None, "the snapshot is not JSON"),
            (
                "no attempt",
                (GATE,),
                json.dumps(BASES["no-attempt"]),
                None,
                "a decision needs one attempt",
            ),
            (
                "invalid snapshot",
                (GATE,),
                json.dumps({**merge_pr(), "config": {}}),
                None,
                "required singleton config is missing",
            ),
            ("missing file", (GATE, "missing.json"), "", None, "FileNotFoundError"),
            ("no contract", ("README.md",), "{}", None, "no contract blocks"),
        )
        for name, args, stdin, path, fragment in cases:
            with self.subTest(name):
                result = decide(*args, stdin=stdin, path=path)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("refused: could not decide", result.stderr)
                self.assertIn(fragment, result.stderr)


class DecideModel(unittest.TestCase):
    """`vard decide` on an application model decides the event that the attempt names."""

    def test_an_admitted_attempt_exits_zero_silently(self):
        result = decide(SHOP, stdin=json.dumps(shop(ON_SALE, transition=False)))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_a_refusal_exits_two_and_names_its_code_and_line(self):
        snapshot = shop(ON_SALE, transition=False)
        snapshot["attempt"]["args"]["id"] = 99
        result = decide(SHOP, "--json", stdin=json.dumps(snapshot))
        site = shop_line("change_status", "else product_missing")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr, f"vard: refused product_missing (blocked): {site}\n"
        )
        decision = json.loads(result.stdout)
        self.assertEqual(
            (decision["decision"], decision["code"], decision["sites"]),
            ("refused", "product_missing", [site]),
        )

    def test_a_refusal_names_the_arguments_of_its_code(self):
        name = "A second product with an existing name needs an acknowledgment"
        result = decide(SHOP, "--json", stdin=json.dumps(shop(name, transition=False)))
        site = shop_line("create_product", "else duplicate_name")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            f"vard: refused duplicate_name (question): {site}; arguments: existing = [7]\n",
        )
        self.assertEqual(
            json.loads(result.stdout)["arguments"],
            [{"site": site, "values": {"existing": [7]}}],
        )

    def test_a_refusal_names_the_rule_that_its_event_cites(self):
        source = """\
describe Probe
    rule "PROBE-RULE":
        > Positive only.

codes:
    denied  blocked
    bad     blocked

contract probe
    actors: staff
    default deny: denied
    events: go

event go(n: int) by staff:
    rule "PROBE-RULE"
    requires:
        n > 0  else bad
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(source)
            attempt = {"event": "go", "actor": "staff", "args": {"n": 0}}
            snapshot = {"state": {}, "attempt": attempt}
            result = decide(str(path), "--json", stdin=json.dumps(snapshot))
            self.assertEqual(result.returncode, 2, result.stderr)
            decision = json.loads(result.stdout)
            self.assertEqual(
                (decision["code"], decision["rules"]), ("bad", ["PROBE-RULE"])
            )
            # Default deny is the contract's, so the event's citation does not label it.
            attempt.pop("actor")
            result = decide(str(path), "--json", stdin=json.dumps(snapshot))
            decision = json.loads(result.stdout)
            self.assertEqual((decision["code"], decision["rules"]), ("denied", []))

    def test_a_citation_does_not_label_the_rules_of_a_parameters_type(self):
        source = """\
describe Probe
    rule "PROBE-RULE":
        > Positive only.

codes:
    denied  blocked
    typed   blocked
    own     blocked
    bad     blocked

struct Payload:
    n: int where value > 0  else typed

contract probe
    actors: staff
    default deny: denied
    events: go

event go(p: Payload, m: int where value > 0 else own) by staff:
    rule "PROBE-RULE"
    requires:
        m != 5  else bad
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "probe.vard")
            path.write_text(source)
            for n, m, code, rules in (
                (0, 1, "typed", []),
                (1, 0, "own", ["PROBE-RULE"]),
                (1, 5, "bad", ["PROBE-RULE"]),
            ):
                with self.subTest(code):
                    attempt = {
                        "event": "go",
                        "actor": "staff",
                        "args": {"p": {"n": n}, "m": m},
                    }
                    result = decide(
                        str(path),
                        "--json",
                        stdin=json.dumps({"state": {}, "attempt": attempt}),
                    )
                    decision = json.loads(result.stdout)
                    self.assertEqual(
                        (decision["code"], decision["rules"]), (code, rules)
                    )

    def test_an_evaluation_error_refuses(self):
        source = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

event test(d: decimal(5, 2)) by staff:
    requires:
        1 / d > 0  else bad
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "probe.vard")
            Path(path).write_text(model_file(source))
            snapshot = {
                "state": {},
                "attempt": {"actor": "staff", "event": "test", "args": {"d": "0"}},
            }
            result = decide(path, stdin=json.dumps(snapshot))
        self.assertEqual(result.returncode, 2)
        self.assertIn("could not decide: an evaluation error at", result.stderr)

    def test_every_failure_to_decide_exits_two(self):
        attempt = shop(ON_SALE, transition=False)
        cases = (
            ("no event", {**attempt, "attempt": {"actor": "staff"}}, "names no event"),
            (
                "unknown event",
                {**attempt, "attempt": {**attempt["attempt"], "event": "nope"}},
                "declares no event nope",
            ),
            ("a state after", shop(ON_SALE), "a snapshot has no after"),
            ("no state", {"attempt": attempt["attempt"]}, "a snapshot holds"),
        )
        for name, snapshot, fragment in cases:
            with self.subTest(name):
                result = decide(SHOP, stdin=json.dumps(snapshot))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("refused: could not decide", result.stderr)
                self.assertIn(fragment, result.stderr)


class DecideLoadedState(unittest.TestCase):
    """`vard decide --state` decides whether the host may load a state."""

    def loaded(self, **order: str) -> dict:
        base = copy.deepcopy(SHOP_BASES["shop"])
        base["state"]["orders"]["22"].update(order)
        return {"state": base["state"], "host": base["host"]}

    def test_a_valid_state_exits_zero_silently(self):
        result = decide(SHOP, "-", "--state", stdin=json.dumps(self.loaded()))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_a_broken_line_with_a_code_refuses_with_it(self):
        snapshot = self.loaded(amount="0", gross_amount="0", net_amount="0")
        result = decide(SHOP, "-", "--state", stdin=json.dumps(snapshot))
        model = "examples/shop/model.vard"
        lines = (ROOT / model).read_text().splitlines()
        line = next(
            i for i, text in enumerate(lines, 1) if "amount: Money where" in text
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            f"vard: refused amount_not_positive (blocked): {model}:{line}\n",
        )

    def test_a_broken_line_without_a_code_refuses_as_a_mismatch(self):
        snapshot = self.loaded(amount="0")
        result = decide(SHOP, "-", "--state", "--json", stdin=json.dumps(snapshot))
        self.assertEqual(result.returncode, 2)
        self.assertIn(
            "refused: the state breaks lines that name no code", result.stderr
        )
        self.assertEqual(json.loads(result.stdout)["decision"], "mismatch")

    def test_every_failure_to_decide_exits_two(self):
        for name, args, snapshot, fragment in (
            (
                "an attempt",
                (SHOP,),
                {**self.loaded(), "attempt": {}},
                "has no attempt",
            ),
            ("no state", (SHOP,), {"host": {}}, "holds `state`"),
            ("a contract", (GATE,), self.loaded(), "against a .vard model"),
        ):
            with self.subTest(name):
                result = decide(*args, "-", "--state", stdin=json.dumps(snapshot))
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("refused: could not decide", result.stderr)
                self.assertIn(fragment, result.stderr)


class Verify(unittest.TestCase):
    """`vard verify` checks one transition: 0 conforms, 1 does not, 2 cannot check."""

    def verify(self, snapshot: dict, *args: str, path: str | None = None):
        return vard("verify", SHOP, *args, stdin=json.dumps(snapshot), path=path)

    def test_a_conforming_transition_exits_zero(self):
        result = self.verify(shop(ON_SALE), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stderr, "vard: conforms: admitted; effects log_activity(8)\n"
        )
        verdict = json.loads(result.stdout)
        self.assertEqual(
            (verdict["result"], verdict["transition"], verdict["effects"]),
            ("conforms", "conforms", ["log_activity(8)"]),
        )
        self.assertEqual(verdict["admission"]["decision"], "admitted")

    def test_performed_effects_must_be_the_reported_ones_in_any_order(self):
        snapshot = shop(ORDERED)
        snapshot["effects"] = ["reprice_orders({30})", "log_activity(7)"]
        self.assertEqual(self.verify(snapshot).returncode, 0)
        snapshot["effects"] = ["log_activity(7)"]
        result = self.verify(snapshot)
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "the host performed log_activity(7), and the model reports "
            "log_activity(7), reprice_orders({30})",
            result.stderr,
        )

    def test_a_line_break_in_an_effect_stays_on_the_one_line(self):
        snapshot = shop(ORDERED)
        snapshot["effects"] = ["log_activity(7)", 'note("a\r\nb")']
        result = self.verify(snapshot)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        self.assertIn('note("a\\r\\nb")', result.stderr)

    def test_a_mismatch_and_an_evaluation_error_do_not_conform(self):
        result = self.verify(
            shop("A status change whose update time stays is a mismatch")
        )
        site = shop_line("change_status", "after.products[id] ==")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            result.stderr, f"vard: does not conform: admitted; mismatch at {site}\n"
        )
        result = self.verify(
            shop("An identity that an order already has is an evaluation error")
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("an evaluation error at", result.stderr)

    def test_a_refused_attempt_that_changes_nothing_conforms(self):
        result = self.verify(shop("A refused attempt changes nothing"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "conforms: not admitted (refused trainee_cannot_delete", result.stderr
        )

    def test_every_failure_to_check_exits_two(self):
        cases = (
            ("no state after", shop(ON_SALE, transition=False), None, "holds `after`"),
            (
                "effects as values",
                {**shop(ON_SALE), "effects": [1]},
                None,
                "effects lists the calls",
            ),
            (
                "effects as null",
                {**shop(ON_SALE), "effects": None},
                None,
                "effects lists the calls",
            ),
        )
        for name, snapshot, path, fragment in cases:
            with self.subTest(name):
                result = self.verify(snapshot, path=path)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("vard: could not check:", result.stderr)
                self.assertIn(fragment, result.stderr)
        result = vard("verify", GATE, stdin=json.dumps(merge_pr()))
        self.assertEqual(result.returncode, 2)
        self.assertIn("verify checks an application model", result.stderr)


if __name__ == "__main__":
    unittest.main()
