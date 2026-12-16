"""A host value or a host function that gives a list or a set of values (docs/cli.md, the snapshot of an attempt): a snapshot gives it as a list, and a line reads it as it reads any other list or set of values. `exists` and `missing` of one of an optional type tell `null` from `[]`, and a read of a function without a row for its arguments is an evaluation error. Such a value as an argument of an action is spelled as a line writes it (docs/language-reference.md §4.13). A set of records of an optional type is `null` or a table of its records."""

from __future__ import annotations

import json

from test_project import ProjectCase

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: has, opt, gone, told, kept, plain_told, set_kept, records_opt, seeded, tagged

codes:
    denied blocked
    bad blocked

entity Item:
    id: int identity

state items: set[Item]

struct Facts:
    tags: set[text]

describe Source:
    host numbers(key: int): list[int]
    host maybe(key: int): list[int]?
    host picks(key: int): set[int]
    host tags: list[text]
    host found(key: int): set[Item]?
    host seeds: set[Item]
    host facts(key: int): Facts
    action note(xs: list[int])
    action label(xs: list[text])

event has() by staff:
    requires:
        exists numbers(1)  else bad

event opt() by staff:
    requires:
        exists maybe(1)  else bad

event gone() by staff:
    requires:
        missing maybe(1)  else bad

event told() by staff:
    effects:
        note(numbers(1))

event kept(read: bool) by staff:
    requires:
        when read:
            exists numbers(1)  else bad

event plain_told() by staff:
    effects:
        label(tags)

event set_kept(read: bool) by staff:
    requires:
        when read:
            exists picks(1)  else bad

event records_opt() by staff:
    requires:
        exists found(1)  else bad

event seeded() by staff:
    requires:
        count(seeds) >= 1  else bad

event tagged() by staff:
    requires:
        "a" in facts(1).tags  else bad
"""
PROBE = (
    MODEL.replace("events: has,", "events: probe, has,")
    + "\ndescribe More:\n    action tell(n: int)\n\nevent probe(n: int) by staff:\n"
)
READERS = """\
describe Readers

contract readers
    actors: staff
    default deny: denied
    events: fill

codes:
    denied blocked
    short(n: int) blocked

entity Box:
    id: int identity
    total: int

state boxes: set[Box]

describe Source:
    host numbers(key: int): list[int]
    action tell(n: int)

event fill(n: int) by staff:
    requires:
        exists before.boxes[1]  else denied
        count(numbers(n)) > 2  else short(count(numbers(n)))
    ensures:
        after.boxes[1] == before.boxes[1] with (total: sum(v for v in numbers(n)))
    effects:
        all v in numbers(n):
            tell(v)
"""
HOST = {
    "numbers": [[1, [1, 1, 2]], [2, []]],
    "picks": [[1, [5, 5, 6]]],
    "tags": ["a", "b", "a"],
}


def attempt(event: str, host: dict, **args: object) -> dict:
    return {
        "state": {"items": {"1": {}}},
        "host": host,
        "attempt": {"actor": "staff", "event": event, "args": args},
    }


class HostCollections(ProjectCase):
    def decide(self, event: str, host: dict, **args: object) -> tuple[int, str]:
        snapshot = json.dumps(attempt(event, host, **args))
        files = {"root.vard": MODEL, "attempt.json": snapshot}
        code, _, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        return code, err

    def probe(
        self, body: str, snapshot: dict, command: str = "decide"
    ) -> tuple[int, str]:
        files = {"root.vard": PROBE + body, "attempt.json": json.dumps(snapshot)}
        code, out, err = self.run_in(files, ".", command, "root.vard", "attempt.json")
        return code, (out + err).strip()

    def holds(self, line: str, host: dict | None = None) -> bool:
        """Whether the line of `requires` holds for an attempt with `n` 1."""
        body = f"    requires:\n        {line}  else bad\n"
        snapshot = attempt("probe", HOST if host is None else host, n=1)
        code, said = self.probe(body, snapshot)
        self.assertIn(code, (0, 2), said)
        self.assertNotIn("could not decide", said)
        return code == 0

    def test_an_action_spells_the_list_that_a_host_value_gives(self):
        code, out, err = self.run_in({"root.vard": MODEL}, ".", "check", "root.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("Events that Vard cannot run yet", out)
        for event, effect in (
            ("told", "note([1, 1, 2])"),
            ("plain_told", 'label(["a", "b", "a"])'),
        ):
            with self.subTest(event):
                snapshot = attempt(event, HOST)
                snapshot |= {
                    "after": snapshot["state"],
                    "response": {},
                    "effects": [effect],
                }
                files = {"root.vard": MODEL, "t.json": json.dumps(snapshot)}
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "t.json", "--json"
                )
                found = json.loads(out)
                self.assertEqual((code, found["effects"]), (0, [effect]), err)

    def test_the_admission_of_an_event_that_only_passes_the_value_on_still_runs(self):
        code, err = self.decide("told", {})
        self.assertEqual((code, err), (0, ""))

    def test_exists_and_missing_tell_a_list_that_is_given_from_one_that_is_not(self):
        cases = (
            ("has", {"numbers": [[1, [5]]]}, {}, ""),
            # An empty list is a value.
            ("has", {"numbers": [[1, []]]}, {}, ""),
            ("opt", {"maybe": [[1, []]]}, {}, ""),
            ("opt", {"maybe": [[1, None]]}, {}, "refused bad"),
            ("gone", {"maybe": [[1, None]]}, {}, ""),
            ("gone", {"maybe": [[1, [2]]]}, {}, "refused bad"),
            ("kept", {"numbers": []}, {"read": False}, ""),
            ("set_kept", {"picks": []}, {"read": False}, ""),
            ("set_kept", {"picks": [[1, [5, 5]]]}, {"read": True}, ""),
            # No row gives the value for the argument 1.
            ("has", {"numbers": []}, {}, "an evaluation error at root.vard:33"),
            ("has", {"numbers": [[2, [5]]]}, {}, "an evaluation error at root.vard:33"),
            ("gone", {"maybe": []}, {}, "an evaluation error at root.vard:41"),
            (
                "kept",
                {"numbers": []},
                {"read": True},
                "an evaluation error at root.vard:50",
            ),
        )
        for event, host, args, word in cases:
            with self.subTest(event=event, host=host):
                code, err = self.decide(event, host, **args)
                self.assertEqual(code, 2 if word else 0, err)
                self.assertIn(word, err)

    def test_a_line_reads_a_host_list_by_its_positions_and_a_host_set_by_its_items(
        self,
    ):
        for line in (
            "count(numbers(n)) == 3",
            "count(set(numbers(n))) == 2",
            "sum(v for v in numbers(n)) == 4",
            "sum(v for v in set(numbers(n))) == 3",
            "count({v in numbers(n) where v == 1}) == 2",
            "numbers(n) == [1, 1, 2]",
            "numbers(n + 1) == []",
            "count(numbers(2)) == 0",
            "sum(v for v in numbers(2)) == 0",
            # A snapshot gives a set as a list, and an item that it repeats is one item.
            "count(picks(n)) == 2",
            "sum(v for v in picks(n)) == 11",
            "picks(n) == {5, 6}",
            "count(tags) == 3",
            "count(set(tags)) == 2",
            'count({t in tags where t == "a"}) == 2',
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))
                self.assertFalse(self.holds("!=".join(line.rsplit("==", 1))))
        for line in (
            "1 in numbers(n)",
            "3 not in numbers(n)",
            "5 in picks(n)",
            '"a" in tags',
            'some(t in tags where t == "b")',
            "some(v in numbers(n) where v == n + 1)",
            "set(numbers(n)) == {1, 2}",
            "exists numbers(n) and count(numbers(n)) > 2",
        ):
            with self.subTest(line):
                self.assertTrue(self.holds(line))

    def test_an_effect_a_code_and_a_defining_line_read_a_host_list(self):
        def run(command: str, numbers: list, total: int = 0) -> tuple[int, str]:
            snapshot = {
                "state": {"boxes": {"1": {"total": 0}}},
                "host": {"numbers": [[1, numbers]]},
                "attempt": {"actor": "staff", "event": "fill", "args": {"n": 1}},
            }
            if command == "verify":
                snapshot |= {"after": {"boxes": {"1": {"total": total}}}}
                snapshot |= {"response": {}, "effects": [f"tell({v})" for v in numbers]}
            files = {"root.vard": READERS, "attempt.json": json.dumps(snapshot)}
            code, out, err = self.run_in(
                files, ".", command, "root.vard", "attempt.json"
            )
            return code, (out + err).strip()

        code, said = run("decide", [1, 1])
        self.assertEqual(code, 2, said)
        self.assertIn("refused short (blocked): root.vard:25; arguments: n = 2", said)
        code, said = run("verify", [1, 1, 2], 4)
        self.assertEqual(code, 0, said)
        self.assertIn("effects tell(1), tell(1), tell(2)", said)
        # The sum of the defining line adds the value at each position.
        code, said = run("verify", [1, 1, 2], 3)
        self.assertEqual(code, 1, said)
        self.assertIn("mismatch at root.vard:27", said)

    def test_a_choice_between_two_such_values_is_there_where_the_one_that_it_takes_is(
        self,
    ):
        there = "\nlet there(v: list[int]?) = exists v\n"
        host = HOST | {"maybe": [[1, [1]], [2, None]]}
        for line, holds in (
            ("exists (if n == 1 then maybe(1) else maybe(2))", True),
            ("exists (if n == 2 then maybe(1) else maybe(2))", False),
            ("exists (maybe(2) ?? maybe(1))", True),
            ("exists (maybe(2) ?? maybe(2))", False),
            ("there(if n == 1 then maybe(1) else absent)", True),
            ("there(if n == 2 then maybe(1) else absent)", False),
            ("(count(if n == 1 then maybe(1) else numbers(1)) ?? 0) == 1", True),
            ("count(maybe(2) ?? numbers(1)) == 3", True),
        ):
            with self.subTest(line):
                body = f"    requires:\n        {line}  else bad\n{there}"
                code, said = self.probe(body, attempt("probe", host, n=1))
                self.assertEqual(code, 0 if holds else 2, said)
                self.assertIn("" if holds else "refused bad", said)

    def test_a_test_of_a_list_that_a_line_builds_is_listed(self):
        """`exists` and `missing` read a list or a set that a line names or chooses: `vard check` lists an event that tests another one."""
        for line, message in (
            ("exists (maybe(1) ?? [])", "a list as a value"),
            ("missing set(maybe(1))", "the call of set as a value"),
        ):
            with self.subTest(line):
                body = f"    requires:\n        {line}  else bad\n"
                stops = f"probe, admission: {message} does not lower yet"
                files = {"root.vard": PROBE + body}
                code, out, err = self.run_in(files, ".", "check", "root.vard")
                self.assertEqual((code, err), (0, ""), out)
                self.assertIn(stops, out)
                host = HOST | {"maybe": [[1, [1]], [2, None]]}
                code, said = self.probe(body, attempt("probe", host, n=1))
                self.assertEqual(code, 2, said)
                self.assertIn(f"{message} does not lower yet", said)
        # A definition that tests a choice between two sets of records runs: the pass reads the choice through its records.
        rows = "\nlet rows(v: set[Item]) = exists v\n"
        line = "rows(if n == 1 then before.items else before.items)"
        body = f"    requires:\n        {line}  else bad\n{rows}"
        _, out, _ = self.run_in({"root.vard": PROBE + body}, ".", "check", "root.vard")
        self.assertNotIn("does not lower", out)
        self.assertEqual(self.probe(body, attempt("probe", HOST, n=1))[0], 0)
        # A list of records that the host gives is a value first, and keeps the message of its list.
        listed = "\ndescribe Rows:\n    host rows_of(n: int): list[Item]?\n"
        listed += "\nlet listed(v: list[Item]?) = exists v\n"
        body = f"    requires:\n        listed(rows_of(n))  else bad\n{listed}"
        _, out, _ = self.run_in({"root.vard": PROBE + body}, ".", "check", "root.vard")
        said = "probe, admission: the list that rows_of gives does not lower yet"
        self.assertIn(said, out)
        # A definition that takes one such value and tests whether it is there runs.
        there = "\nlet there(v: list[int]?) = exists v\n"
        body = f"    requires:\n        there(maybe(n))  else bad\n{there}"
        host = HOST | {"maybe": [[1, []], [2, None]]}
        self.assertEqual(self.probe(body, attempt("probe", host, n=1))[0], 0)
        code, said = self.probe(body, attempt("probe", host, n=2))
        self.assertIn("refused bad", said)

    def test_an_effect_reads_each_position_of_a_host_list(self):
        body = (
            "    requires:\n        n == 1  else bad\n"
            "    effects:\n        all v in numbers(n):\n            tell(v)\n"
            "        tell(count(tags))\n"
        )
        snapshot = attempt("probe", HOST, n=1) | {
            "after": {"items": {"1": {}}},
            "response": {},
            "effects": ["tell(1)", "tell(1)", "tell(2)", "tell(3)"],
        }
        code, said = self.probe(body, snapshot, "verify")
        self.assertEqual(code, 0, said)
        snapshot["effects"] = ["tell(1)", "tell(2)", "tell(3)"]
        code, said = self.probe(body, snapshot, "verify")
        self.assertEqual(code, 1, said)
        self.assertIn("the model reports tell(1), tell(1), tell(2), tell(3)", said)

    def test_a_snapshot_gives_such_a_value_as_a_list(self):
        for host, said in (
            ({"tags": None}, "host.tags is null, but tags always has a value"),
            ({"tags": "a"}, "host.tags must be a list"),
            ({"tags": ["a", 1]}, "host.tags[1] must be a string"),
            ({"numbers": [[1, 5]]}, "host.numbers[0][1] must be a list"),
            ({"numbers": [[1, ["x"]]]}, "host.numbers[0][1][0] must be an integer"),
            ({"numbers": [[1, None]]}, "numbers always has a value"),
            ({"numbers": [[1, [2147483648]]]}, "does not fit the 32 bits of an int"),
            ({"picks": [[1, {"5": {}}]]}, "host.picks[0][1] must be a list"),
        ):
            with self.subTest(host=host):
                body = "    requires:\n        count(tags) + count(numbers(n)) + count(picks(n)) > 0  else bad\n"
                code, err = self.probe(body, attempt("probe", HOST | host, n=1))
                self.assertEqual(code, 2, err)
                self.assertIn("could not decide", err)
                self.assertIn(said, err)

    def test_an_optional_set_of_records_is_read_as_it_was(self):
        code, err = self.decide("records_opt", {"found": [[1, None]]})
        self.assertEqual(code, 2)
        self.assertIn("refused bad", err)
        # A set that the host gives is a table of its records, in the form of a state.
        code, err = self.decide("records_opt", {"found": [[1, {}]]})
        self.assertEqual((code, err), (0, ""))
        code, err = self.decide("records_opt", {"found": [[2, {}]]})
        self.assertEqual(code, 2)
        self.assertIn("an evaluation error", err)

    def test_a_set_of_records_and_a_set_field_of_a_struct_still_lower(self):
        code, err = self.decide("seeded", {"seeds": {"7": {}}})
        self.assertEqual((code, err), (0, ""))
        code, err = self.decide("seeded", {"seeds": {}})
        self.assertEqual(code, 2)
        self.assertIn("refused bad", err)
        code, err = self.decide("tagged", {"facts": [[1, {"tags": ["a", "b"]}]]})
        self.assertEqual((code, err), (0, ""))
        code, err = self.decide("tagged", {"facts": [[1, {"tags": ["b"]}]]})
        self.assertEqual(code, 2)
        self.assertIn("refused bad", err)
