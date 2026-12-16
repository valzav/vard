"""A list or a set of records that a line writes out, and `+`, `if`, and `??` that give a list or a set of records (docs/language-reference.md §5.1): a record stands where its side holds it, `+` errs on an identity that both sides give, a set that a line writes out holds two equal records of one identity as one and errs where they differ, and a list keeps both."""

from __future__ import annotations

import json

from test_project import ProjectCase

MODEL = """\
describe Probe

codes:
    denied  blocked
    bad     blocked
    noted(xs: set[Item])  blocked

contract probe
    actors: user
    default deny: denied
    events: go, put, act, pick, join

entity Item:
    id: int identity
    n: int

state items: set[Item]

describe Source:
    host found: set[Item]
    host maybe: set[Item]?
    host one: Item
    host score(i: Item): int
    action use(xs: set[Item])

event go(c: bool) by user:
    requires:
LINES
event put(c: bool) by user:
    ensures:
        after.items == before.items + (if c then found else {})
event act(c: bool) by user:
    requires:
        exists before.items[2]  else bad
    effects:
        all i in found:
            use({i, before.items[2]})
event pick(c: bool) by user:
    returns:
        picked: Item
    requires:
        exists before.items[2]  else bad
    ensures:
        count({picked, before.items[2]}) == 1
event join(c: bool) by user:
    requires:
        exists before.items[1] and exists before.items[2]  else bad
    ensures:
        after.items == {before.items[2]} + (if c then {before.items[1]} else {}) + (if false then found else {})
"""

STATE = {"1": {"n": 1}, "2": {"n": 2}}
HOST = {"found": {"3": {"n": 7}}, "maybe": None, "one": 1, "score": []}


def snapshot(event: str, host: dict, c: bool = True, **more: object) -> dict:
    found = {
        "state": {"items": STATE},
        "host": HOST | host,
        "attempt": {"actor": "user", "event": event, "args": {"c": c}},
    }
    return found | more


class RecordItems(ProjectCase):
    def run_line(
        self, line: str, host: dict | None = None, c: bool = True, command="decide"
    ) -> tuple[int, str]:
        if "  else " not in line:
            line += "  else bad"
        model = MODEL.replace("LINES", f"        {line}\n")
        snap = snapshot("go", host or {}, c)
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        args = ["root.vard"] if command == "check" else ["root.vard", "attempt.json"]
        code, out, err = self.run_in(files, ".", command, *args)
        return code, (out + err).strip()

    def decides(self, line: str, host: dict | None = None, c: bool = True) -> str:
        code, said = self.run_line(line, host, c)
        if code == 0:
            return "admitted"
        if "an evaluation error" in said:
            return "error"
        self.assertNotIn("could not decide", said)
        return said.split("refused ", 1)[1].split(" ", 1)[0]

    def test_plus_errs_on_an_identity_that_both_sides_give(self):
        line = "count(before.items + found) == 3"
        for found, decided in (
            ({"3": {"n": 7}}, "admitted"),
            ({"3": {"n": 7}, "4": {"n": 8}}, "bad"),
            # `+` never replaces a record, also where the two are equal.
            ({"2": {"n": 2}}, "error"),
            ({"2": {"n": 9}}, "error"),
        ):
            with self.subTest(found=found):
                self.assertEqual(self.decides(line, {"found": found}), decided)

    def test_a_written_set_holds_equal_records_of_one_identity_as_one(self):
        guard = "exists before.items[2] and "
        for line in (
            "some(x in found where count({x, before.items[2]}) == 1)",
            "some(x in found where count(set([x, before.items[2]])) == 1)",
        ):
            for found, decided in (
                ({"2": {"n": 2}}, "admitted"),
                # Two records of one identity whose fields differ: Vard chooses neither.
                ({"2": {"n": 3}}, "error"),
                ({"3": {"n": 2}}, "bad"),
            ):
                with self.subTest(line, found=found):
                    held = self.decides(guard + line, {"found": found})
                    self.assertEqual(held, decided)

    def test_a_written_list_keeps_two_records_of_one_identity(self):
        guard = "exists before.items[2] and "
        for line in (
            "some(x in found where count([x, before.items[2]]) == 2)",
            "some(x in found where some(y in [x, before.items[2]] where y.n == 3))",
        ):
            with self.subTest(line):
                held = self.decides(guard + line, {"found": {"2": {"n": 3}}})
                self.assertEqual(held, "admitted")

    def test_a_record_that_a_host_value_names_is_the_record_of_its_state(self):
        guard = "exists before.items[2] and "
        line = "sum(i.n for i in [one, before.items[2], one]) == 4"
        self.assertEqual(self.decides(guard + line), "admitted")
        self.assertEqual(self.decides(guard + line, {"one": 2}), "bad")
        line = "count({one, before.items[1]}) == 1"
        self.assertEqual(self.decides("exists before.items[1] and " + line), "admitted")

    def test_if_and_coalesce_give_the_records_of_a_side(self):
        for line, host, c, decided in (
            ("count(if c then before.items else found) == 2", {}, True, "admitted"),
            ("count(if c then before.items else found) == 2", {}, False, "bad"),
            ("count(maybe ?? before.items) == 2", {}, True, "admitted"),
            ("count(maybe ?? before.items) == 2", {"maybe": {}}, True, "bad"),
            ("count(absent ?? before.items) == 2", {}, True, "admitted"),
            (
                "count(maybe ?? absent) == 1",
                {"maybe": {"4": {"n": 6}}},
                True,
                "admitted",
            ),
            ("count({i in maybe ?? found where i.n > 5}) == 1", {}, True, "admitted"),
            ("some(i in before.items + found where i.n == 7)", {}, True, "admitted"),
            ("some(i in before.items + found where i.n == 8)", {}, True, "bad"),
        ):
            with self.subTest(line, host=host, c=c):
                self.assertEqual(self.decides(line, host, c), decided)

    def test_all_over_a_choice_of_records(self):
        line = "all i in maybe ?? before.items:\n            i.n < 5\n        else  bad"
        self.assertEqual(self.decides(line), "admitted")
        self.assertEqual(self.decides(line, {"maybe": {"4": {"n": 6}}}), "bad")

    def test_a_code_reports_the_identities_of_joined_records(self):
        code, said = self.run_line("count(found) > 9  else noted(before.items + found)")
        self.assertEqual(code, 2, said)
        self.assertIn("refused noted", said)
        self.assertIn("xs = [1, 2, 3]", said)
        code, said = self.run_line("count(found) > 9  else noted(maybe ?? found)")
        self.assertIn("xs = [3]", said)

    def test_a_record_of_two_sources_is_no_argument_of_a_host_function(self):
        line = "some(i in before.items + found where score(i) > 0)"
        _, said = self.run_line(line, command="check")
        message = "a choice between records of two sources as an argument of score does not lower yet"
        self.assertIn(message, said)
        line = "some(i in if c then before.items else before.items where score(i) > 0)"
        _, said = self.run_line(line, command="check")
        self.assertNotIn("does not lower", said)
        # A side that holds no record gives no record a place: the records stand where the host value holds them alone.
        line = "some(i in found + {} where score(i) > 0)"
        _, said = self.run_line(line, command="check")
        self.assertIn("a record of a host value as an argument of score", said)
        line = "some(i in if c then before.items + found else {} where score(i) > 0)"
        _, said = self.run_line(line, command="check")
        self.assertIn(message, said)

    def test_a_snapshot_gives_the_host_value_of_each_side(self):
        line = "count(if c then before.items else found) == 2"
        snap = snapshot("go", {}, True)
        del snap["host"]["found"]
        model = MODEL.replace("LINES", f"        {line}  else bad\n")
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", "decide", "root.vard", "attempt.json")
        self.assertEqual(code, 2, out + err)
        self.assertIn("found", out + err)

    def test_what_stays_refused(self):
        guard = "exists before.items[1] and exists before.items[2] and "
        for line, message in (
            ("count({Item(id: 1, n: 2)}) == 1", "a record that a line builds"),
            (
                "count(before.items + {Item(id: 9, n: 2)}) == 3",
                "a record that a line builds",
            ),
            (
                guard + "count([before.items[1] with (n: 4)]) == 1",
                "a record that a line builds",
            ),
            (
                guard + "[before.items[1]] == [before.items[2]]",
                "a list as a value does not lower yet",
            ),
        ):
            with self.subTest(line):
                code, said = self.run_line(line, command="check")
                self.assertEqual(code, 0, said)
                self.assertIn("root.vard:28: go, admission: " + message, said)
                code, said = self.run_line(line)
                self.assertEqual(code, 2, said)
                self.assertIn(message, said)

    def test_a_defining_line_joins_the_records_of_a_choice(self):
        after = {"items": {**STATE, "3": {"n": 7}}}
        for c, after_items, conforms in (
            (True, after, True),
            (True, {"items": STATE}, False),
            (False, {"items": STATE}, True),
        ):
            with self.subTest(c=c, after=after_items):
                snap = snapshot("put", {}, c, after=after_items, effects=[])
                model = MODEL.replace("LINES", "        true  else bad\n")
                files = {"root.vard": model, "attempt.json": json.dumps(snap)}
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0 if conforms else 1, out + err)

    def verify(self, event: str, host: dict, **more: object) -> tuple[int, str]:
        model = MODEL.replace("LINES", "        true  else bad\n")
        snap = snapshot(event, host, True, after={"items": STATE}, **more)
        files = {"root.vard": model, "attempt.json": json.dumps(snap)}
        code, out, err = self.run_in(files, ".", "verify", "root.vard", "attempt.json")
        return code, out + err

    def test_in_on_a_written_set_errs_where_two_records_of_one_identity_differ(self):
        line = "exists before.items[2] and some(x in found where x in {x, before.items[2]})"
        self.assertEqual(self.decides(line, {"found": {"2": {"n": 2}}}), "admitted")
        self.assertEqual(self.decides(line, {"found": {"2": {"n": 9}}}), "error")

    def test_an_argument_that_writes_out_a_set_of_records_holds_each_record_once(self):
        for one, spelled in ((2, "xs = [2]"), (1, "xs = [1]")):
            line = "count(found) > 9  else noted({one, one})"
            with self.subTest(one=one):
                code, said = self.run_line(line, {"one": one})
                self.assertIn(spelled, said)
        code, said = self.verify("act", {"found": {"2": {"n": 2}}})
        self.assertEqual(code, 0, said)
        code, said = self.verify("act", {"found": {"2": {"n": 3}}})
        self.assertEqual(code, 1, said)
        lines = MODEL.replace("LINES", "        true  else bad\n").splitlines()
        site = lines.index("            use({i, before.items[2]})") + 1
        self.assertIn(f"an evaluation error at root.vard:{site}", said)

    def test_a_record_of_the_response_is_compared_with_a_stored_one_by_its_fields(self):
        for n, result in ((2, 0), (3, 1)):
            with self.subTest(n=n):
                code, said = self.verify(
                    "pick", {}, response={"picked": {"id": 2, "n": n}}, effects=[]
                )
                self.assertNotIn("Error", said)
                self.assertEqual(code, result, said)

    def test_a_side_that_holds_no_record_gives_no_record_a_place(self):
        for line, decided in (
            ("count(absent ?? {}) == 0", "admitted"),
            ("count(maybe ?? {}) == 0", "admitted"),
            ("count(if c then {before.items[1]} else {}) == 1", "admitted"),
            ("count(found) > 9  else noted(if c then {} else {})", "noted"),
            ("count(found) > 9  else noted(absent ?? {})", "noted"),
        ):
            with self.subTest(line):
                guard = "exists before.items[1] and " if "items[1]" in line else ""
                self.assertEqual(self.decides(guard + line), decided)

    def test_a_record_that_a_host_value_names_and_its_state_does_not_hold_is_missing(
        self,
    ):
        for line in ("count([one]) == 1", "some(i in [one] where i.id == 9)"):
            with self.subTest(line):
                self.assertEqual(self.decides(line, {"one": 9}), "bad")
                self.assertEqual(
                    self.decides(line, {"one": 1}),
                    "admitted" if "count" in line else "bad",
                )

    def test_records_of_two_states_and_lists_of_records_as_items_stay_refused(self):
        two = MODEL.replace(
            "state items: set[Item]\n",
            "state items: set[Item]\nstate stocks: set[Item]\n",
        )
        for model, line, message in (
            (
                two,
                "exists before.items[1] and exists before.stocks[1] and sum(x.n for x in [before.items[1], before.stocks[1]]) == 3",
                "records of two states in a list or a set that a line writes out or joins do not lower yet",
            ),
            (
                two,
                "some(x in if c then before.items else before.stocks where x.n == 1)",
                "records of two states in a list or a set that a line writes out or joins do not lower yet",
            ),
            (
                MODEL,
                "some(x in found where [[x]] == [[x]])",
                "a list or a set of records as an item of a list or a set that a line writes out does not lower yet",
            ),
            (
                MODEL,
                "some(x in found where count({[x], [x]}) == 1)",
                "a list or a set of records as an item of a list or a set that a line writes out does not lower yet",
            ),
        ):
            with self.subTest(line):
                files = {
                    "root.vard": model.replace("LINES", f"        {line}  else bad\n")
                }
                code, out, err = self.run_in(files, ".", "check", "root.vard")
                self.assertEqual(code, 0, out + err)
                site = 29 if model is two else 28
                self.assertIn(f"root.vard:{site}: go, admission: {message}", out + err)

    def test_a_defining_line_reads_a_side_that_holds_no_record(self):
        for c, conforms in ((True, True), (False, False)):
            with self.subTest(c=c):
                model = MODEL.replace("LINES", "        true  else bad\n")
                snap = snapshot("join", {}, c, after={"items": STATE}, effects=[])
                files = {"root.vard": model, "attempt.json": json.dumps(snap)}
                code, out, err = self.run_in(
                    files, ".", "verify", "root.vard", "attempt.json"
                )
                self.assertEqual(code, 0 if conforms else 1, out + err)

    def test_a_record_of_the_response_with_a_set_of_records_stays_refused(self):
        model = MODEL.replace(
            "    n: int\n", "    n: int\n    refs: set[Tag] = {}\n"
        ).replace(
            "state items: set[Item]\n",
            "entity Tag:\n    id: int identity\nstate tags: set[Tag]\nstate items: set[Item]\n",
        )
        files = {"root.vard": model.replace("LINES", "        true  else bad\n")}
        code, out, err = self.run_in(files, ".", "check", "root.vard")
        self.assertEqual(code, 0, out + err)
        self.assertIn(
            "pick, transition: a collection of records does not lower yet", out + err
        )
