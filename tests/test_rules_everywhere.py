"""The rules of a struct and the refinements of its fields hold wherever the value is (§4.6, decision 5 of §13.2): a value that a field of a stored record holds, as an invariant; a value that a host value gives, where breaking one is an evaluation error; the response; and each item of a list or a set that an attempt gives, which is refused with the code of the line."""

import json
import unittest

from test_project import ProjectCase

MODEL = "describe Probe\n\ncodes:\n    bad blocked\n    low blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go, put, look, take\n\nstruct Range:\n    lo: int\n    hi: int\n    requires:\n        lo <= hi  else low\n\nstruct Wrap:\n    r: Range\n    rs: list[Range]\n    n: int where value > 0 else bad\n\nstruct Tight:\n    k: int where value > 0\n\nstruct Bag:\n    rs: list[Range]\n\ndescribe H:\n    host lim: Range\n    host lims: list[Range]\n    host lim_of(k: int): Range\n\nentity Box:\n    id: int identity\n    range: Range?\n    ranges: list[Range] = []\n    wraps: list[Wrap] = []\n    tights: list[Tight] = []\n\nstate boxes: set[Box]\n\nevent go(rs: list[Range], bag: Bag) by staff:\n    requires:\n        true  else bad\n\nevent put() by staff:\n    ensures:\n        after.boxes[1] == Box(id: 1, range: Range(lo: 2, hi: 1))\n\nevent look(k: int) by staff:\n    requires:\n        lim.lo >= 0 and count(lims) >= 0 and lim_of(k).lo >= 0  else bad\n\nevent take() by staff:\n    returns:\n        out: list[Range]\n"

# Two lines of a struct, the second of which reads what the first establishes, and a refinement of an optional field.
WAITS = 'describe Probe\n\ncodes:\n    bad blocked\n    low blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n\nstruct Noted:\n    note: text?\n    k: int? where value > 0 else low\n    requires:\n        exists note  else bad\n        note != "x"  else low\n\nentity Box:\n    id: int identity\n    notes: list[Noted] = []\n\nstate boxes: set[Box]\n\nevent go() by staff:\n    ensures:\n        after.boxes[1] == Box(id: 1)\n'

# The fields of a record of `boxes` that a snapshot gives, beside the ones that a case gives.
EMPTY = {"ranges": [], "wraps": [], "tights": []}
RANGE = 16  # `lo <= hi  else low`
WRAP_N = 21  # `n: int where value > 0 else bad`
TIGHT_K = 24  # `k: int where value > 0`, without a code
READS = 53  # the line of `look` that reads the host values


def box(**fields) -> dict:
    return {"1": {**EMPTY, **fields}}


class Probe(ProjectCase):
    """Runs a command of vard on a model and a snapshot, and gives its JSON answer with the exit code."""

    def run_vard(
        self, command: str, snapshot: dict, *flags: str, model: str = MODEL
    ) -> dict:
        files = {"m.vard": model, "s.json": json.dumps(snapshot)}
        code, out, err = self.run_in(
            files, ".", command, "m.vard", "s.json", "--json", *flags
        )
        # A summary line goes to stderr where the answer is not a pass, and the answer to stdout.
        self.assertTrue(err == "" or err.startswith("vard: "), err)
        found = json.loads(out)
        found["exit"] = code
        return found

    def state(self, boxes: dict, model: str = MODEL) -> dict:
        return self.run_vard(
            "decide", {"state": {"boxes": boxes}, "host": {}}, "--state", model=model
        )

    def attempt(self, event: str, args: dict, host: dict | None = None) -> dict:
        snapshot = {
            "state": {"boxes": {}},
            "host": host or {},
            "attempt": {"actor": "staff", "event": event, "args": args},
        }
        return self.run_vard("decide", snapshot)


class Rules(Probe):
    def test_the_model_checks_and_every_event_lowers(self):
        code, out, err = self.run_in({"m.vard": MODEL}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("cannot run yet", out)

    def test_a_stored_value_keeps_the_rules_as_an_invariant(self):
        for name, boxes, decision, code, site in (
            (
                "valid",
                box(range={"lo": 1, "hi": 2}, ranges=[{"lo": 1, "hi": 1}]),
                "admitted",
                None,
                None,
            ),
            ("a struct field", box(range={"lo": 2, "hi": 1}), "refused", "low", RANGE),
            (
                "an item of a list",
                box(ranges=[{"lo": 1, "hi": 1}, {"lo": 5, "hi": 1}]),
                "refused",
                "low",
                RANGE,
            ),
            (
                "an item of a list in an item",
                box(
                    wraps=[
                        {"r": {"lo": 1, "hi": 2}, "rs": [{"lo": 3, "hi": 1}], "n": 1}
                    ]
                ),
                "refused",
                "low",
                RANGE,
            ),
            (
                "a struct in an item",
                box(wraps=[{"r": {"lo": 3, "hi": 2}, "rs": [], "n": 1}]),
                "refused",
                "low",
                RANGE,
            ),
            (
                "a refinement of a field of an item",
                box(wraps=[{"r": {"lo": 1, "hi": 2}, "rs": [], "n": 0}]),
                "refused",
                "bad",
                WRAP_N,
            ),
            (
                "a refinement without a code",
                box(tights=[{"k": 0}]),
                "mismatch",
                None,
                TIGHT_K,
            ),
        ):
            with self.subTest(name):
                found = self.state(boxes)
                self.assertEqual(
                    (found["decision"], found["code"]), (decision, code), found
                )
                self.assertEqual(
                    found["sites"], [] if site is None else [f"m.vard:{site}"]
                )

    def test_a_line_waits_for_what_another_line_establishes(self):
        for notes, decision, code, site in (
            ([{}], "refused", "bad", 16),
            ([{"note": "x"}], "refused", "low", 17),
            ([{"note": "y", "k": 0}], "refused", "low", 14),
            ([{"note": "y"}], "admitted", None, None),
        ):
            with self.subTest(notes):
                found = self.state({"1": {"notes": notes}}, WAITS)
                self.assertEqual(
                    (found["decision"], found["code"]), (decision, code), found
                )
                self.assertEqual(
                    found["sites"], [] if site is None else [f"m.vard:{site}"]
                )

    def test_the_state_after_an_event_keeps_the_rules(self):
        snapshot = {
            "state": {"boxes": {}},
            "host": {},
            "attempt": {"actor": "staff", "event": "put", "args": {}},
            "after": {"boxes": box(range={"lo": 2, "hi": 1})},
            "response": {},
            "effects": [],
        }
        found = self.run_vard("verify", snapshot)
        self.assertEqual(found["exit"], 1, found)
        self.assertEqual(found["sites"], [f"m.vard:{RANGE}"])

    def test_an_item_that_an_attempt_gives_is_refused_with_the_code(self):
        for name, args, decision in (
            ("valid", {"rs": [{"lo": 1, "hi": 2}], "bag": {"rs": []}}, "admitted"),
            (
                "an item of a list parameter",
                {"rs": [{"lo": 3, "hi": 2}], "bag": {"rs": []}},
                "refused",
            ),
            (
                "an item of a list field of a struct argument",
                {"rs": [], "bag": {"rs": [{"lo": 3, "hi": 2}]}},
                "refused",
            ),
        ):
            with self.subTest(name):
                found = self.attempt("go", args)
                self.assertEqual(found["decision"], decision, found)
                if decision == "refused":
                    self.assertEqual(
                        (found["code"], found["sites"]), ("low", [f"m.vard:{RANGE}"])
                    )

    def test_a_host_value_that_breaks_a_rule_is_an_evaluation_error(self):
        valid = {
            "lim": {"lo": 1, "hi": 2},
            "lims": [{"lo": 1, "hi": 2}],
            "lim_of": [[1, {"lo": 1, "hi": 2}]],
        }
        for name, change in (
            ("valid", {}),
            ("a host value", {"lim": {"lo": 3, "hi": 2}}),
            ("an item of a host list", {"lims": [{"lo": 3, "hi": 2}]}),
            ("what a host function gives", {"lim_of": [[1, {"lo": 3, "hi": 2}]]}),
        ):
            with self.subTest(name):
                found = self.attempt("look", {"k": 1}, {**valid, **change})
                if not change:
                    self.assertEqual(found["decision"], "admitted", found)
                    continue
                self.assertEqual(
                    (found["decision"], found["sites"]),
                    ("error", [f"m.vard:{READS}"]),
                    found,
                )

    def test_the_response_keeps_the_rules(self):
        for items, conforms in (
            ([{"lo": 1, "hi": 2}], True),
            ([{"lo": 1, "hi": 2}, {"lo": 4, "hi": 2}], False),
        ):
            with self.subTest(items):
                snapshot = {
                    "state": {"boxes": {}},
                    "host": {},
                    "attempt": {"actor": "staff", "event": "take", "args": {}},
                    "after": {"boxes": {}},
                    "response": {"out": items},
                    "effects": [],
                }
                found = self.run_vard("verify", snapshot)
                self.assertEqual(found["exit"], 0 if conforms else 1, found)
                self.assertEqual(
                    found["sites"], [] if conforms else [f"m.vard:{RANGE}"]
                )


# A struct whose line reads a state, stored in a record that the event writes, and a struct whose lines read its list and set fields.
READS_STATE = """\
describe Probe

codes:
    bad blocked
    over blocked

contract p
    actors: staff
    default deny: bad
    events: shrink, grow, shrink_out, grow_out

entity Item:
    id: int identity

state items: set[Item]

struct Cap:
    n: int
    requires:
        n <= count(items)  else over

entity Box:
    id: int identity
    cap: Cap

state boxes: set[Box]

event shrink() by staff:
    ensures:
        after.items == {i in before.items where i.id == 1}
        after.boxes[1] == Box(id: 1, cap: Cap(n: 2))

event grow() by staff:
    ensures:
        after.items == before.items + {Item(id: 2)}
        after.boxes[1] == Box(id: 1, cap: Cap(n: 2))
event shrink_out() by staff:
    returns:
        out: list[Cap]
    ensures:
        after.items == {i in before.items where i.id == 1}

event grow_out() by staff:
    returns:
        out: list[Cap]
    ensures:
        after.items == before.items + {Item(id: 2)}
"""
CAP = 20  # `n <= count(items)  else over`
COUNTS = """\
describe Probe

codes:
    bad blocked
    empty blocked
    few blocked

contract p
    actors: staff
    default deny: bad
    events: go, take

struct Bag:
    xs: list[int]
    ys: set[int]
    requires:
        count(xs) > 0  else empty
        some(y in ys where y > 1)  else few

entity Box:
    id: int identity
    bag: Bag

state boxes: set[Box]

event go(bags: list[Bag]) by staff:
    requires:
        true  else bad

event take() by staff:
    returns:
        out: list[Bag]
"""
EMPTIED, FEWER = 17, 18


class States(Probe):
    def test_a_line_reads_the_state_after_the_event(self):
        # The state after the event holds the record, so the line counts the items after it.
        for event, before, after, transition in (
            ("shrink", {"1": {}, "2": {}}, {"1": {}}, "mismatch"),
            ("grow", {"1": {}}, {"1": {}, "2": {}}, "conforms"),
        ):
            with self.subTest(event):
                snapshot = {
                    "state": {"items": before, "boxes": {}},
                    "host": {},
                    "attempt": {"actor": "staff", "event": event, "args": {}},
                    "after": {"items": after, "boxes": {"1": {"cap": {"n": 2}}}},
                    "response": {},
                    "effects": [],
                }
                found = self.run_vard("verify", snapshot, model=READS_STATE)
                self.assertEqual(found["transition"], transition, found)
                sites = [f"m.vard:{CAP}"] if transition == "mismatch" else []
                self.assertEqual(found["sites"], sites)
                # The same struct in the response reads the state after the event too.
                snapshot["after"]["boxes"] = {}
                snapshot["attempt"]["event"] = f"{event}_out"
                snapshot["response"] = {"out": [{"n": 2}]}
                found = self.run_vard("verify", snapshot, model=READS_STATE)
                self.assertEqual(found["transition"], transition, found)
                self.assertEqual(found["sites"], sites)

    def test_a_line_reads_the_list_and_set_fields_of_its_struct(self):
        for xs, ys, code, site in (
            ([], [2], "empty", EMPTIED),
            ([1], [1, 1], "few", FEWER),
            ([1, 1], [2, 0], None, None),
        ):
            bag = {"xs": xs, "ys": ys}
            with self.subTest(bag):
                stored = self.state({"1": {"bag": bag}}, COUNTS)
                snapshot = {
                    "state": {"boxes": {}},
                    "host": {},
                    "attempt": {
                        "actor": "staff",
                        "event": "go",
                        "args": {"bags": [bag]},
                    },
                }
                given = self.run_vard("decide", snapshot, model=COUNTS)
                for found in (stored, given):
                    self.assertEqual(found["code"], code, found)
                    self.assertEqual(
                        found["sites"], [] if site is None else [f"m.vard:{site}"]
                    )
                response = {
                    "state": {"boxes": {}},
                    "host": {},
                    "attempt": {"actor": "staff", "event": "take", "args": {}},
                    "after": {"boxes": {}},
                    "response": {"out": [bag]},
                    "effects": [],
                }
                found = self.run_vard("verify", response, model=COUNTS)
                self.assertEqual(
                    found["sites"], [] if site is None else [f"m.vard:{site}"], found
                )


# Records that a host value and a response field hold whole, with a field that holds a struct with rules.
WHOLE = "describe Probe\n\ncodes:\n    bad blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: ret, read\n\nstruct Range:\n    n: int\n    requires:\n        n > 0 else bad\n\nentity Box:\n    id: int identity\n    range: Range\n\ndescribe Source:\n    host found: set[Box]\n\nevent ret() by staff:\n    returns:\n        picked: Box\n\nevent read() by staff:\n    requires:\n        some(b in found where b.range.n == 0) else bad\n"


class Stops(ProjectCase):
    """Where the rules of a structure do not run yet, the event stops at the line that reads the value, and no rule is skipped (§13.1)."""

    def stops(self, model: str) -> list[str]:
        code, out, err = self.run_in({"m.vard": model}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        return [line.strip() for line in listed if line.strip()]

    def test_records_held_whole(self):
        self.assertEqual(
            self.stops(WHOLE),
            [
                "m.vard:25: ret, transition: the response field picked holds Box records whole, whose field range holds a value with rules, which does not lower yet",
                "m.vard:29: read, admission: found gives Box records whole, whose field range holds a value with rules, which does not lower yet",
            ],
        )


# An enum whose value `paid` carries a field with a refinement, in each place that a value of it can be.
ENUM = 'describe Probe\n\ncodes:\n    bad blocked\n    few blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go, gos, look, one, put, make\n\nenum Plan:\n    free\n    paid:\n        seats: int where value > 0 else few\n        note: text?\n\nstruct Sub:\n    plan: Plan\n\nentity Box:\n    id: int identity\n    plan: Plan\n\nstate boxes: set[Box]\n\ndescribe H:\n    host held: Plan\n\nevent go(p: Plan, s: Sub) by staff:\n    requires:\n        true  else bad\n\nevent gos(ps: list[Plan]) by staff:\n    requires:\n        true  else bad\n\nevent look() by staff:\n    requires:\n        held != "free"  else bad\n\nevent one() by staff:\n    returns:\n        got: Plan\n\nevent put() by staff:\n    ensures:\n        after.boxes[1] == Box(id: 1, plan: Plan.paid(seats: 0))\n\nevent make() by staff:\n    let p = Plan.paid(seats: 0)\n    requires:\n        p == "paid"  else bad\n'
SEATS = 15  # `seats: int where value > 0 else few`
HELD = 40  # the line of `look` that reads the host value
PAID = {"paid": {"seats": 0}}


class Enums(Probe):
    """The refinement of a field of a value of an enum holds where the value is that value, wherever it is (§4.6)."""

    def attempt(self, event: str, args: dict, host: dict | None = None) -> dict:
        snapshot = {
            "state": {"boxes": {}},
            "host": host or {},
            "attempt": {"actor": "staff", "event": event, "args": args},
        }
        return self.run_vard("decide", snapshot, model=ENUM)

    def test_the_model_checks_and_every_event_lowers(self):
        code, out, err = self.run_in({"m.vard": ENUM}, ".", "check", "m.vard")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("cannot run yet", out)

    def test_an_argument_that_breaks_the_refinement_is_refused(self):
        for name, event, args in (
            ("a parameter", "go", {"p": PAID, "s": {"plan": "free"}}),
            ("a field of a struct argument", "go", {"p": "free", "s": {"plan": PAID}}),
            ("an item of a list parameter", "gos", {"ps": ["free", PAID]}),
        ):
            with self.subTest(name):
                found = self.attempt(event, args)
                self.assertEqual(
                    (found["decision"], found["code"], found["sites"]),
                    ("refused", "few", [f"m.vard:{SEATS}"]),
                )
        for args in (
            {"p": "free", "s": {"plan": "free"}},
            {"p": {"paid": {"seats": 2}}, "s": {"plan": {"paid": {"seats": 1}}}},
        ):
            with self.subTest(args):
                self.assertEqual(self.attempt("go", args)["decision"], "admitted")

    def test_a_stored_value_keeps_the_refinement(self):
        valid = self.state(
            {"1": {"plan": {"paid": {"seats": 1}}}, "2": {"plan": "free"}}, ENUM
        )
        self.assertEqual(valid["decision"], "admitted", valid)
        found = self.state({"1": {"plan": PAID}}, ENUM)
        self.assertEqual(
            (found["decision"], found["code"], found["sites"]),
            ("refused", "few", [f"m.vard:{SEATS}"]),
        )
        snapshot = {
            "state": {"boxes": {}},
            "host": {},
            "attempt": {"actor": "staff", "event": "put", "args": {}},
            "after": {"boxes": {"1": {"plan": PAID}}},
            "response": {},
            "effects": [],
        }
        found = self.run_vard("verify", snapshot, model=ENUM)
        self.assertEqual(
            (found["transition"], found["sites"]),
            ("mismatch", [f"m.vard:{SEATS}"]),
            found,
        )

    def test_a_host_value_that_breaks_the_refinement_is_an_evaluation_error(self):
        self.assertEqual(
            self.attempt("look", {}, {"held": {"paid": {"seats": 3}}})["decision"],
            "admitted",
        )
        found = self.attempt("look", {}, {"held": PAID})
        self.assertEqual(
            (found["decision"], found["sites"]), ("error", [f"m.vard:{HELD}"]), found
        )

    def test_a_built_value_that_a_line_only_reads_holds_no_refinement(self):
        # It lands in no place of §4.6; `put` stores one and gives a mismatch above.
        self.assertEqual(self.attempt("make", {})["decision"], "admitted")

    def test_the_response_keeps_the_refinement(self):
        for got, sites in (
            ("free", []),
            ({"paid": {"seats": 1}}, []),
            (PAID, [f"m.vard:{SEATS}"]),
        ):
            with self.subTest(got):
                snapshot = {
                    "state": {"boxes": {}},
                    "host": {},
                    "attempt": {"actor": "staff", "event": "one", "args": {}},
                    "after": {"boxes": {}},
                    "response": {"got": got},
                    "effects": [],
                }
                found = self.run_vard("verify", snapshot, model=ENUM)
                transition = "mismatch" if sites else "conforms"
                self.assertEqual(
                    (found["transition"], found["sites"]), (transition, sites), found
                )


class Reported(Probe):
    """The codes that an event can report include those of the rules of every value that its arguments hold (§4.6, §7): of the items of a list, of the structures in fields, and of the fields of the values of an enum."""

    def test_a_code_outside_the_chain_is_reported(self):
        files = {
            "library.vard": "describe Library\n\ncodes:\n    too_few blocked\n\nenum Plan:\n    free\n    paid:\n        seats: int where value > 0 else too_few\n",
            "m.vard": 'describe Probe\nfrom "library.vard" import Plan\n\ncodes:\n    bad blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n\nevent go(ps: list[Plan]) by staff:\n    requires:\n        true  else bad\n',
        }
        code, out, _ = self.run_in(files, ".", "check", "m.vard")
        self.assertEqual(code, 1, out)
        self.assertIn(
            "m.vard:12: go can report too_few, which is outside its chain", out
        )

    def test_an_interface_reacts_to_the_code_of_an_item_or_an_enum_value(self):
        code, out, _ = self.run_in(
            {
                "m.vard": 'describe Probe:\n    action notify(message: text)\n    element button:\n        sends: event\n\ncodes:\n    bad blocked\n    few blocked\n    low blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n\nenum Plan:\n    free\n    paid:\n        seats: int where value > 0 else few\n\nstruct Span:\n    lo: int where value >= 0 else low\n\nevent go(p: Plan, xs: list[Span]) by staff:\n    requires:\n        true  else bad\n\nbutton Go:\n    sends: go(Plan.paid(seats: 0), [])\n    on refused few: notify("Not enough")\n    on refused low: notify("Too low")\n'
            },
            ".",
            "check",
            "m.vard",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("problems: 0", out)

    def test_a_record_that_an_argument_refers_to_reports_no_code(self):
        # An attempt gives the identity of a record, and no field of it.
        files = {
            "lib.vard": "describe Lib\n\ncodes:\n    too_few blocked\n\nenum Plan:\n    free\n    paid:\n        seats: int where value > 0 else too_few\n\nentity Box:\n    id: int identity\n    plan: Plan\n",
            "m.vard": 'describe Main\nfrom "lib.vard" import Box\n\ncodes:\n    bad blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n\nstate boxes: set[Box]\n\nstruct Sub:\n    b: Box\n\nevent go(s: Sub, c: Box) by staff:\n    requires:\n        s.b in before.boxes  else bad\n',
        }
        code, out, _ = self.run_in(files, ".", "check", "m.vard")
        self.assertEqual(code, 0, out)

    def test_a_struct_of_the_name_of_another_file_s_struct_reports_its_codes(self):
        files = {
            "a.vard": "describe A\n\ncodes:\n    bad_a blocked\n\nstruct S:\n    n: int where value > 0 else bad_a\n",
            "m.vard": 'describe B\nfrom "a.vard" import A\n\ncodes:\n    bad blocked\n\ncontract p\n    actors: staff\n    default deny: bad\n    events: go\n\nstruct S:\n    inner: A.S\n\nevent go(xs: list[S]) by staff:\n    requires:\n        true  else bad\n',
        }
        code, out, _ = self.run_in(files, ".", "check", "m.vard")
        self.assertEqual(code, 1, out)
        self.assertIn("go can report bad_a, which is outside its chain", out)


if __name__ == "__main__":
    unittest.main()
